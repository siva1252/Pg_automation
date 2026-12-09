"""Long-running WhatsApp worker for the Neonize provider.

Run exactly one:  python manage.py run_whatsapp_worker

Responsibilities
- owns the single Neonize client (a Redis lock prevents a second worker using the same session)
- reuses the saved session on start; asks for a QR only when an admin presses Connect and there is no session
- supervises the connection and reconnects with exponential backoff
- executes admin commands (connect / disconnect / reconnect / logout) received over Redis
- sends queued outbound messages, rate-limited, after re-checking eligibility
- writes a heartbeat so the dashboard can tell when the worker is down
"""
from __future__ import annotations

import collections
import json
import logging
import random
import signal
import threading
import time

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from apps.core.services import audit

from .. import bus
from ..events import neonize_events
from ..models import ConnectionStatus, WhatsAppConnection
from ..providers.neonize_provider import NeonizeProvider, has_saved_session, session_db_path
from ..services import whatsapp_service

logger = logging.getLogger("whatsapp.worker")

HEARTBEAT_SECONDS = 10
SWEEP_SECONDS = 30
BACKOFF_START, BACKOFF_MAX = 5, 300
QR_GIVE_UP_SECONDS = 90   # no fresh QR for this long while pairing -> give up until admin retries
# Statuses after which we must NOT auto-reconnect; an admin has to act.
NO_AUTO_RECONNECT = {ConnectionStatus.LOGGED_OUT, ConnectionStatus.CONFLICT, ConnectionStatus.BANNED}


class NeonizeWorker:
    def __init__(self):
        self.identity = bus.worker_identity()
        self.provider = NeonizeProvider()
        self.stop_event = threading.Event()
        self._stop_client_requested = threading.Event()
        self._all_clients = []          # keep every client referenced (see _start_client)
        self.queue: collections.deque[int] = collections.deque()
        self.queued: set[int] = set()
        self.backoff = BACKOFF_START
        self.next_connect_at = 0.0
        self.next_send_at = 0.0
        self.pairing = False
        self.last_qr_at = 0.0
        self._handlers = []

    # ------------------------------------------------------------------ helpers
    def _conn(self) -> WhatsAppConnection:
        return WhatsAppConnection.load()

    def _set(self, **fields):
        WhatsAppConnection.load()
        WhatsAppConnection.objects.filter(pk=1).update(updated_at=timezone.now(), **fields)

    def on_connected(self):
        self.backoff = BACKOFF_START

    def request_stop_client(self):
        """Called from event threads; the main loop does the actual stop."""
        self._stop_client_requested.set()

    # ------------------------------------------------------------------ client lifecycle
    def _start_client(self):
        self._stop_client_requested.clear()
        # Neonize registers a finalizer that stops the Go client for its session id when the
        # Python object is garbage-collected. Keeping old clients referenced stops a stale
        # finalizer from killing the new connection.
        client = self.provider.build_client(lambda c: neonize_events.register(c, self))
        self._all_clients.append(client)
        self._set(status=ConnectionStatus.CONNECTING, last_error="", provider="neonize")
        logger.info("Starting WhatsApp connection (saved session: %s)", has_saved_session())
        self.provider.connect()

    def _stop_client(self, status=ConnectionStatus.DISCONNECTED):
        if self.provider.is_running():
            logger.info("Stopping WhatsApp connection")
            self.provider.disconnect()
        bus.clear_qr()
        self.pairing = False
        conn = self._conn()
        if conn.status not in NO_AUTO_RECONNECT or status in NO_AUTO_RECONNECT:
            self._set(status=status, last_disconnected_at=timezone.now())

    def _logout(self):
        try:
            if self.provider.client is not None and self.provider.is_running():
                self.provider.logout()
            else:
                self.provider.disconnect()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Logout request failed (%s); removing local session anyway", exc)
        path = session_db_path()
        for p in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not delete session file %s", p.name)
        self._set(status=ConnectionStatus.LOGGED_OUT, has_session=False, phone_number="", push_name="",
                  desired_state="DISCONNECTED", last_disconnected_at=timezone.now())

    # ------------------------------------------------------------------ commands
    def _handle_command(self, raw: str):
        try:
            cmd = json.loads(raw).get("command")
        except (ValueError, AttributeError):
            return
        logger.info("Admin command: %s", cmd)
        audit(f"whatsapp.command.{cmd}", actor_type="whatsapp_worker")
        if cmd == "connect":
            self._set(desired_state="CONNECTED")
            if self._conn().status in NO_AUTO_RECONNECT:
                self._set(status=ConnectionStatus.DISCONNECTED)
            if not self.provider.is_running():
                self.backoff = BACKOFF_START
                self._start_client()
        elif cmd == "disconnect":
            self._set(desired_state="DISCONNECTED")
            self._stop_client()
        elif cmd == "reconnect":
            self._set(desired_state="CONNECTED", status=ConnectionStatus.DISCONNECTED)
            self._stop_client()
            self.backoff = BACKOFF_START
            self._start_client()
        elif cmd == "logout":
            self._logout()

    # ------------------------------------------------------------------ supervision
    def _supervise(self):
        if self._stop_client_requested.is_set():
            self._stop_client_requested.clear()
            self._stop_client(status=self._conn().status)
            return
        conn = self._conn()
        running = self.provider.is_running()
        qr_stale = self.pairing and time.monotonic() - self.last_qr_at > QR_GIVE_UP_SECONDS
        if self.pairing and (not running or qr_stale):
            # QR codes expired without a scan: stop instead of cycling QR codes forever.
            self._stop_client()
            self._set(status=ConnectionStatus.DISCONNECTED, desired_state="DISCONNECTED",
                      last_error="QR code expired before it was scanned. Press Connect to try again.")
            return
        # Auto-reconnect only with a saved session; pairing a new device always needs an admin.
        if (conn.desired_state == "CONNECTED" and not running and conn.status not in NO_AUTO_RECONNECT
                and has_saved_session() and time.monotonic() >= self.next_connect_at):
            logger.info("Connection not running; reconnecting (backoff %ss)", self.backoff)
            self.next_connect_at = time.monotonic() + self.backoff
            self.backoff = min(self.backoff * 2, BACKOFF_MAX)
            self._start_client()

    def _heartbeat(self):
        fields = {"last_heartbeat_at": timezone.now(), "has_session": has_saved_session()}
        info = self.provider.get_connection_status()
        conn = self._conn()
        if info.status == "CONNECTED":
            fields.update(status=ConnectionStatus.CONNECTED, phone_number=info.phone_number,
                          push_name=info.push_name[:120])
        elif conn.status == ConnectionStatus.CONNECTED:
            fields.update(status=ConnectionStatus.DISCONNECTED, last_disconnected_at=timezone.now())
        elif conn.status == ConnectionStatus.WORKER_OFFLINE:
            fields.update(status=ConnectionStatus.DISCONNECTED)
        self._set(**fields)

    # ------------------------------------------------------------------ outbox
    def _enqueue_ids(self, ids):
        for i in ids:
            i = int(i)
            if i not in self.queued:
                self.queued.add(i)
                self.queue.append(i)

    def _send_next(self):
        if not self.queue or time.monotonic() < self.next_send_at:
            return
        if self.provider.get_connection_status().status != "CONNECTED":
            return  # keep queued; nothing is lost or failed while disconnected
        msg_id = self.queue.popleft()
        self.queued.discard(msg_id)
        result = whatsapp_service.process_outbound(msg_id, self.provider)
        if result is not None:
            # Gap between real sends lowers the risk of WhatsApp flagging the number as a bot.
            gap = settings.WHATSAPP_SEND_MIN_INTERVAL_SECONDS + random.uniform(0, settings.WHATSAPP_SEND_JITTER_SECONDS)
            self.next_send_at = time.monotonic() + gap

    # ------------------------------------------------------------------ main loop
    def run(self) -> int:
        # A crashed worker's lock expires after LOCK_TTL_SECONDS; wait that long before giving up,
        # so a quick restart (Docker, systemd, a crash) doesn't fail.
        deadline = time.monotonic() + bus.LOCK_TTL_SECONDS + 5
        while not bus.acquire_worker_lock(self.identity):
            if time.monotonic() > deadline:
                logger.error("Another WhatsApp worker is already running (lock held). Exiting.")
                return 1
            logger.info("Waiting for the WhatsApp worker lock (another worker may still be running)...")
            time.sleep(5)
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: self.stop_event.set())

        recovered = whatsapp_service.recover_stale_processing()
        if recovered:
            logger.warning("%s message(s) were mid-send when the worker last stopped; marked UNCERTAIN", recovered)

        conn = self._conn()
        self._set(provider="neonize", has_session=has_saved_session(), status=ConnectionStatus.DISCONNECTED,
                  last_heartbeat_at=timezone.now())
        if conn.desired_state == "CONNECTED" and has_saved_session():
            self._start_client()        # session reuse: no QR needed
        elif not has_saved_session():
            logger.info("No WhatsApp session yet. Press 'Connect' in the dashboard to show a QR code.")

        last_heartbeat = last_sweep = 0.0
        try:
            while not self.stop_event.is_set():
                close_old_connections()
                now = time.monotonic()
                if now - last_heartbeat >= HEARTBEAT_SECONDS:
                    if not bus.refresh_worker_lock(self.identity):
                        logger.error("Lost the worker lock; another worker took over. Exiting.")
                        break
                    self._heartbeat()
                    last_heartbeat = now
                if now - last_sweep >= SWEEP_SECONDS:
                    self._enqueue_ids(whatsapp_service.due_message_ids())
                    last_sweep = now

                try:
                    item = bus.r().blpop([bus.CONTROL_KEY, bus.OUTBOX_KEY], timeout=1)
                except Exception:  # noqa: BLE001 - Redis blip: keep running from the DB sweep
                    logger.warning("Redis unavailable; retrying")
                    self.stop_event.wait(2)
                    item = None
                if item:
                    key, value = item
                    if key == bus.CONTROL_KEY:
                        self._handle_command(value)
                    else:
                        self._enqueue_ids([value])

                self._supervise()
                self._send_next()
        finally:
            logger.info("WhatsApp worker shutting down")
            try:
                if self.provider.is_running():
                    self.provider.disconnect()
            finally:
                self._set(status=ConnectionStatus.WORKER_OFFLINE, last_disconnected_at=timezone.now())
                bus.clear_qr()
                bus.release_worker_lock(self.identity)
        return 0
