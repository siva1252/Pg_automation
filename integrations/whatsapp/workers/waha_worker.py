"""WhatsApp worker for the WAHA provider.

WAHA (a Docker container) holds the WhatsApp connection. This worker:
- keeps the WAHA session configured (webhook URL + HMAC secret) and started when the admin wants it
- mirrors WAHA's session status, linked number and pairing QR into the dashboard
- runs admin commands (connect / disconnect / reconnect / logout)
- sends queued messages one at a time, rate limited (shared base loop)

Incoming messages and delivery/read receipts do NOT pass through here: WAHA posts them to
the Django webhook (/api/whatsapp/webhook/waha/), so they are handled even if this worker is down.
"""
from __future__ import annotations

import logging
import time

from django.utils import timezone

from apps.core.services import audit, notify_admin

from .. import bus
from ..models import ConnectionStatus
from ..providers.waha_provider import WahaError, WahaProvider
from .base import BaseWhatsAppWorker

logger = logging.getLogger("whatsapp.worker")

POLL_FAST, POLL_SLOW = 3, 10          # seconds between WAHA status checks (fast while pairing/starting)
QR_GIVE_UP_SECONDS = 180              # stop showing QR codes if nobody scans within this time
BACKOFF_START, BACKOFF_MAX = 10, 300  # auto-start retries when WAHA is down or the session stopped


class WahaWorker(BaseWhatsAppWorker):
    provider_name = "waha"

    def __init__(self, provider: WahaProvider | None = None):
        super().__init__()
        self._provider = provider or WahaProvider()
        self.status = ConnectionStatus.DISCONNECTED
        self.pairing_since: float | None = None
        self.next_poll = 0.0
        self.next_autostart = 0.0
        self.backoff = BACKOFF_START
        self.configured = False
        self.reachable = True

    @property
    def provider(self):
        return self._provider

    @property
    def client(self):
        return self._provider.client

    def is_connected(self) -> bool:
        return self.status == ConnectionStatus.CONNECTED

    # ------------------------------------------------------------------ WAHA status
    def _configure(self) -> None:
        """Create the session or refresh its webhook settings (cheap, idempotent)."""
        self.client.ensure_session()
        self.configured = True

    def poll(self) -> None:
        conn = self._conn()
        info = self.provider.get_connection_status()
        now = timezone.now()
        fields = {"last_heartbeat_at": now}

        if info.status == "ERROR" and info.detail.startswith("WAHA not reachable"):
            if self.reachable:
                logger.warning("%s", info.detail)
                notify_admin("WAHA is not reachable",
                             f"The WhatsApp worker cannot reach WAHA ({info.detail}). Messages stay queued. "
                             "Check that the WAHA Docker container is running.",
                             level="WARNING", link="/whatsapp", email=False)
            self.reachable = False
            self.configured = False
            self.status = ConnectionStatus.ERROR
            self._set(status=ConnectionStatus.ERROR, last_error=info.detail, **fields)
            return
        if not self.reachable:
            logger.info("WAHA is reachable again")
            self.reachable = True
        if not self.configured:
            try:
                self._configure()
            except WahaError as exc:
                logger.warning("Could not configure WAHA session: %s", exc)

        status = ConnectionStatus(info.status) if info.status in ConnectionStatus.values else ConnectionStatus.ERROR
        previous = conn.status

        # Linked device removed from the phone (or session broke) without the admin asking to pair.
        if (previous == ConnectionStatus.CONNECTED and status in (ConnectionStatus.AWAITING_QR, ConnectionStatus.ERROR)
                and self.pairing_since is None):
            self._safe(self.client.stop)
            bus.clear_qr()
            self.status = ConnectionStatus.LOGGED_OUT
            self._set(status=ConnectionStatus.LOGGED_OUT, desired_state="DISCONNECTED", has_session=False,
                      phone_number="", last_disconnected_at=now,
                      last_error=f"WhatsApp session ended (WAHA status {info.detail}). Scan a new QR code.", **fields)
            audit("whatsapp.logged_out", actor_type="whatsapp_worker")
            notify_admin("WhatsApp was logged out",
                         "The linked device was removed or the session became invalid. Open the WhatsApp page and "
                         "press Connect to scan a new QR code.", level="WARNING", link="/whatsapp")
            return

        # WAHA marks the session FAILED once its QR codes run out (about 2 minutes, nobody scanned).
        # That is "QR expired", not an error: stop the session and wait for the admin.
        qr_ran_out = (status == ConnectionStatus.ERROR and not info.phone_number
                      and (self.pairing_since is not None or not conn.has_session))
        if status == ConnectionStatus.AWAITING_QR or qr_ran_out:
            if self.pairing_since is None:
                self.pairing_since = time.monotonic()
            if qr_ran_out or time.monotonic() - self.pairing_since > QR_GIVE_UP_SECONDS:
                self._safe(self.client.stop)
                bus.clear_qr()
                self.pairing_since = None
                self.status = ConnectionStatus.DISCONNECTED
                self._set(status=ConnectionStatus.DISCONNECTED, desired_state="DISCONNECTED",
                          last_error="QR code expired before it was scanned. Press Connect to try again.", **fields)
                return
            try:
                qr = self.client.qr_value()
                if qr:
                    bus.set_qr(qr)  # short TTL in Redis only; never logged or stored in the DB
            except WahaError as exc:
                logger.warning("Could not fetch QR: %s", exc)
        else:
            bus.clear_qr()

        if status == ConnectionStatus.CONNECTED:
            fields.update(phone_number=info.phone_number, push_name=info.push_name[:120], has_session=True,
                          last_error="")
            if previous != ConnectionStatus.CONNECTED:
                fields["last_connected_at"] = now
                self.pairing_since = None
                self.backoff = BACKOFF_START
                audit("whatsapp.connected", actor_type="whatsapp_worker")
        elif previous == ConnectionStatus.CONNECTED:
            fields["last_disconnected_at"] = now
            audit("whatsapp.disconnected", actor_type="whatsapp_worker")
        if status == ConnectionStatus.ERROR and info.detail:
            fields["last_error"] = f"WAHA session status: {info.detail}"

        # Don't overwrite a state that needs the admin (logged out) with a plain "disconnected".
        if not (previous == ConnectionStatus.LOGGED_OUT and status == ConnectionStatus.DISCONNECTED):
            fields["status"] = status
        self.status = status
        self._set(**fields)
        self._maybe_autostart(conn, status)

    def _maybe_autostart(self, conn, status) -> None:
        """Bring a stopped session back (e.g. after the WAHA container restarted).

        Only for a device that was already linked: pairing a new phone always needs the admin.
        """
        if (conn.desired_state != "CONNECTED" or not conn.has_session
                or status not in (ConnectionStatus.DISCONNECTED, ConnectionStatus.ERROR)
                or time.monotonic() < self.next_autostart):
            return
        logger.info("Session is %s; starting it again (next retry in %ss)", status, self.backoff)
        self.next_autostart = time.monotonic() + self.backoff
        self.backoff = min(self.backoff * 2, BACKOFF_MAX)
        try:
            if status == ConnectionStatus.ERROR:
                self.client.restart()
            else:
                self.client.start()
        except WahaError as exc:
            logger.warning("Auto-start failed: %s", exc)

    def _safe(self, fn) -> bool:
        try:
            fn()
            return True
        except WahaError as exc:
            logger.warning("WAHA call failed: %s", exc)
            return False

    # ------------------------------------------------------------------ base hooks
    def startup(self):
        try:
            self._configure()
        except WahaError as exc:
            logger.warning("WAHA not ready at startup: %s", exc)
        self.poll()
        if self.status != ConnectionStatus.CONNECTED and not self._conn().has_session:
            logger.info("No WhatsApp linked yet. Press 'Connect' in the dashboard to show a QR code.")

    def heartbeat(self):
        if time.monotonic() >= self.next_poll:
            self.poll()
            self.next_poll = time.monotonic() + POLL_SLOW
        else:
            self._set(last_heartbeat_at=timezone.now())

    def supervise(self):
        fast = self.status in (ConnectionStatus.AWAITING_QR, ConnectionStatus.CONNECTING) or self.pairing_since
        if fast and time.monotonic() >= self.next_poll:
            self.poll()
            self.next_poll = time.monotonic() + POLL_FAST

    def handle_command(self, cmd: str):
        try:
            if cmd == "connect":
                self._set(desired_state="CONNECTED", last_error="")
                self._configure()
                session = self.client.get_session() or {}
                state = session.get("status")
                if state == "FAILED":
                    self.client.restart()
                elif state in (None, "STOPPED"):
                    self.client.start()
                self.pairing_since = None if (session.get("me")) else time.monotonic()
                self._set(status=ConnectionStatus.CONNECTING)
            elif cmd == "disconnect":
                self._set(desired_state="DISCONNECTED")
                self.client.stop()
                bus.clear_qr()
                self.pairing_since = None
                self._set(status=ConnectionStatus.DISCONNECTED, last_disconnected_at=timezone.now())
            elif cmd == "reconnect":
                self._set(desired_state="CONNECTED", last_error="")
                self._configure()
                self.client.restart()
                self._set(status=ConnectionStatus.CONNECTING)
            elif cmd == "logout":
                self._safe(self.client.logout)
                self._safe(self.client.stop)
                bus.clear_qr()
                self.pairing_since = None
                self._set(status=ConnectionStatus.LOGGED_OUT, has_session=False, phone_number="", push_name="",
                          desired_state="DISCONNECTED", last_disconnected_at=timezone.now())
                self.status = ConnectionStatus.LOGGED_OUT
                return
        except WahaError as exc:
            logger.warning("Command %s failed: %s", cmd, exc)
            self._set(last_error=f"{cmd.capitalize()} failed: {exc}")
        self.next_poll = 0.0  # refresh the status right away
