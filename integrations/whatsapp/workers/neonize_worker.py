"""Long-running WhatsApp worker for the Neonize provider.

Run exactly one:  python manage.py run_whatsapp_worker

Responsibilities (the shared queue / lock / rate limit live in workers/base.py)
- owns the single Neonize client
- reuses the saved session on start; asks for a QR only when an admin presses Connect and there is no session
- supervises the connection and reconnects with exponential backoff
- executes admin commands (connect / disconnect / reconnect / logout) received over Redis
"""
from __future__ import annotations

import logging
import threading
import time

from django.utils import timezone

from .. import bus
from ..events import neonize_events
from ..models import ConnectionStatus
from ..providers.neonize_provider import NeonizeProvider, has_saved_session, session_db_path
from .base import BaseWhatsAppWorker

logger = logging.getLogger("whatsapp.worker")

BACKOFF_START, BACKOFF_MAX = 5, 300
QR_GIVE_UP_SECONDS = 90   # no fresh QR for this long while pairing -> give up until admin retries
# Statuses after which we must NOT auto-reconnect; an admin has to act.
NO_AUTO_RECONNECT = {ConnectionStatus.LOGGED_OUT, ConnectionStatus.CONFLICT, ConnectionStatus.BANNED}


class NeonizeWorker(BaseWhatsAppWorker):
    provider_name = "neonize"

    def __init__(self):
        super().__init__()
        self._provider = NeonizeProvider()
        self._stop_client_requested = threading.Event()
        self._all_clients = []          # keep every client referenced (see _start_client)
        self.backoff = BACKOFF_START
        self.next_connect_at = 0.0
        self.pairing = False
        self.last_qr_at = 0.0
        self._handlers = []

    @property
    def provider(self):
        return self._provider

    def is_connected(self) -> bool:
        return self.provider.get_connection_status().status == "CONNECTED"

    def on_connected(self):
        self.backoff = BACKOFF_START

    def request_stop_client(self):
        """Called from event threads; the main loop does the actual stop."""
        self._stop_client_requested.set()

    def startup(self):
        conn = self._conn()
        self._set(has_session=has_saved_session(), status=ConnectionStatus.DISCONNECTED)
        if conn.desired_state == "CONNECTED" and has_saved_session():
            self._start_client()        # session reuse: no QR needed
        elif not has_saved_session():
            logger.info("No WhatsApp session yet. Press 'Connect' in the dashboard to show a QR code.")

    def shutdown(self):
        if self.provider.is_running():
            self.provider.disconnect()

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
    def handle_command(self, cmd: str):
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
    def supervise(self):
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

    def heartbeat(self):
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
