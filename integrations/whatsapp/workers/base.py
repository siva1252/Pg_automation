"""Shared main loop for the long-running WhatsApp worker (one per installation).

Every "worker" provider (Neonize, WAHA) sends from exactly one process, so that:
- messages go out one at a time with a minimum gap plus jitter (lower ban risk)
- a Redis lock guarantees only one sender uses the WhatsApp session
- queued rows are re-scanned from the DB, so losing Redis loses nothing

Subclasses implement the connection-specific parts: startup, supervise, heartbeat,
admin commands and shutdown.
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
from ..models import ConnectionStatus, WhatsAppConnection
from ..services import whatsapp_service

logger = logging.getLogger("whatsapp.worker")

HEARTBEAT_SECONDS = 10
SWEEP_SECONDS = 30


class BaseWhatsAppWorker:
    provider_name = ""

    def __init__(self):
        self.identity = bus.worker_identity()
        self.stop_event = threading.Event()
        self.queue: collections.deque[int] = collections.deque()
        self.queued: set[int] = set()
        self.next_send_at = 0.0

    # ------------------------------------------------------------------ hooks
    def startup(self) -> None:
        """Called once after the lock is taken."""

    def supervise(self) -> None:
        """Called on every loop turn (about once a second)."""

    def heartbeat(self) -> None:
        """Called every HEARTBEAT_SECONDS. Must refresh last_heartbeat_at."""

    def handle_command(self, cmd: str) -> None:
        """connect / disconnect / reconnect / logout from the dashboard."""

    def shutdown(self) -> None:
        """Called once when the worker stops."""

    def is_connected(self) -> bool:
        raise NotImplementedError

    @property
    def provider(self):
        raise NotImplementedError

    # ------------------------------------------------------------------ helpers
    def _conn(self) -> WhatsAppConnection:
        return WhatsAppConnection.load()

    def _set(self, **fields):
        WhatsAppConnection.load()
        WhatsAppConnection.objects.filter(pk=1).update(updated_at=timezone.now(), **fields)

    def _on_command(self, raw: str):
        try:
            cmd = json.loads(raw).get("command")
        except (ValueError, AttributeError):
            return
        logger.info("Admin command: %s", cmd)
        audit(f"whatsapp.command.{cmd}", actor_type="whatsapp_worker")
        self.handle_command(cmd)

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
        if not self.is_connected():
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

        self._set(provider=self.provider_name, last_heartbeat_at=timezone.now())
        self.startup()

        last_heartbeat = last_sweep = 0.0
        try:
            while not self.stop_event.is_set():
                close_old_connections()
                now = time.monotonic()
                if now - last_heartbeat >= HEARTBEAT_SECONDS:
                    if not bus.refresh_worker_lock(self.identity):
                        logger.error("Lost the worker lock; another worker took over. Exiting.")
                        break
                    try:
                        self.heartbeat()
                    except Exception:  # noqa: BLE001 - never let a status check kill the worker
                        logger.exception("Heartbeat failed")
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
                        self._on_command(value)
                    else:
                        self._enqueue_ids([value])

                self.supervise()
                self._send_next()
        finally:
            logger.info("WhatsApp worker shutting down")
            try:
                self.shutdown()
            finally:
                self._set(status=ConnectionStatus.WORKER_OFFLINE, last_disconnected_at=timezone.now())
                bus.clear_qr()
                bus.release_worker_lock(self.identity)
        return 0
