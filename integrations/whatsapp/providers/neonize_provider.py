"""Neonize (whatsmeow) provider: an UNOFFICIAL WhatsApp Web multi-device client.

Risks (also in docs/WHATSAPP.md): WhatsApp may restrict or ban numbers that use
unofficial clients, especially for bulk or automated messaging. Nothing in this
code can guarantee an account is safe. Use a dedicated number for the demo.

This provider object owns a live Neonize client, so it lives ONLY inside the
WhatsApp worker process (``manage.py run_whatsapp_worker``). In every other
process, ``dispatch_mode = "worker"`` tells the service layer to hand messages
to that worker through Redis instead of sending them itself.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone as dt_tz
from pathlib import Path

from django.conf import settings

from apps.core.services import normalize_phone

from .base import ConnectionInfo, IncomingMessage, SendOutcome, SendResult, WhatsAppProvider

logger = logging.getLogger(__name__)

PHONE_SERVER = "s.whatsapp.net"
LID_SERVER = "lid"

# whatsmeow error text that means "this was never sent", so a retry cannot duplicate.
_RETRYABLE_HINTS = ("not connected", "websocket not connected", "client is nil", "not logged in",
                    "no signal session")
_PERMANENT_HINTS = ("not on whatsapp", "invalid jid", "479", "recipient not found")


def session_db_path() -> Path:
    path = Path(settings.WHATSAPP_SESSION_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path / "neonize_session.sqlite3"


def has_saved_session() -> bool:
    """True only when a device has actually been paired.

    The session DB file is created as soon as a client starts (even just to show a
    QR), so its existence is not enough: check for a stored device row.
    """
    p = session_db_path()
    if not p.exists() or p.stat().st_size == 0:
        return False
    import sqlite3

    try:
        with sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=5) as conn:
            return conn.execute("SELECT COUNT(*) FROM whatsmeow_device").fetchone()[0] > 0
    except sqlite3.Error:
        return False


class NeonizeProvider(WhatsAppProvider):
    name = "neonize"
    dispatch_mode = "worker"
    supports_interactive = False   # buttons are unreliable on non-business multi-device clients
    supports_receipts = True       # whatsmeow emits delivery/read receipts

    def __init__(self):
        self.client = None
        self._thread: threading.Thread | None = None
        self._number_cache: dict[str, bool] = {}

    # ---------------------------------------------------------------- lifecycle
    def build_client(self, register_events):
        """Create the Neonize client and let the worker attach its event handlers."""
        from neonize.client import NewClient

        self.client = NewClient(str(session_db_path()))
        register_events(self.client)
        return self.client

    def connect(self) -> None:
        """Start the blocking Neonize connection on a background thread.

        Neonize reuses the session stored in the session DB; a QR is only
        requested when no valid session exists.
        """
        if self.client is None:
            raise RuntimeError("build_client() must be called first")
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="neonize-connection", daemon=True)
        self._thread.start()

    def _run(self):
        try:
            self.client.connect()  # blocks until disconnect()/stop()
        except Exception:  # noqa: BLE001 - worker supervisor handles restarts
            logger.exception("Neonize connection thread ended with an error")

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def disconnect(self) -> None:
        if self.client is not None:
            try:
                self.client.disconnect()
            finally:
                try:
                    self.client.stop()
                except Exception:  # noqa: BLE001
                    pass
        if self._thread:
            self._thread.join(timeout=15)
        self._thread = None

    def logout(self) -> None:
        """Unlink this device from the phone and invalidate the stored session."""
        if self.client is not None and self.client.is_logged_in:
            self.client.logout()
        self.disconnect()
        self.client = None

    def get_connection_status(self) -> ConnectionInfo:
        if self.client is None or not self.is_running():
            return ConnectionInfo(status="DISCONNECTED")
        try:
            connected = self.client.is_connected() and self.client.is_logged_in
        except Exception:  # noqa: BLE001
            connected = False
        if not connected:
            return ConnectionInfo(status="CONNECTING")
        phone, name = "", ""
        try:
            me = self.client.get_me()
            phone, name = me.JID.User, me.PushName
        except Exception:  # noqa: BLE001
            pass
        return ConnectionInfo(status="CONNECTED", phone_number=phone, push_name=name)

    # ---------------------------------------------------------------- sending
    def _is_on_whatsapp(self, phone: str) -> bool | None:
        if phone in self._number_cache:
            return self._number_cache[phone]
        try:
            resp = self.client.is_on_whatsapp(phone)
            result = bool(resp and resp[0].IsIn)
        except Exception:  # noqa: BLE001 - lookup failure must not block sending
            return None
        self._number_cache[phone] = result
        return result

    def send_text_message(self, to_phone: str, text: str) -> SendResult:
        if self.client is None or not self.is_running():
            return SendResult(SendOutcome.FAILED_RETRYABLE, error="WhatsApp is not connected.")
        try:
            if not (self.client.is_connected() and self.client.is_logged_in):
                return SendResult(SendOutcome.FAILED_RETRYABLE, error="WhatsApp is not connected.")
        except Exception as exc:  # noqa: BLE001
            return SendResult(SendOutcome.FAILED_RETRYABLE, error=f"Connection check failed: {exc}")

        on_wa = self._is_on_whatsapp(to_phone)
        if on_wa is False:
            return SendResult(SendOutcome.FAILED_PERMANENT, error="Number is not registered on WhatsApp.")

        from neonize.utils.jid import build_jid

        try:
            resp = self.client.send_message(build_jid(to_phone), text)
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).lower()
            if any(h in msg for h in _PERMANENT_HINTS):
                return SendResult(SendOutcome.FAILED_PERMANENT, error=str(exc))
            if any(h in msg for h in _RETRYABLE_HINTS):
                return SendResult(SendOutcome.FAILED_RETRYABLE, error=str(exc))
            # Timeouts and unknown errors: the message may already be on its way.
            return SendResult(SendOutcome.UNCERTAIN, error=str(exc))
        return SendResult(
            SendOutcome.SENT,
            provider_message_id=resp.ID,
            raw={"id": resp.ID, "server_timestamp": resp.Timestamp},
        )

    # ---------------------------------------------------------------- incoming
    def resolve_phone(self, jid) -> str:
        """Return the phone number behind a JID, resolving hidden LIDs when needed."""
        if jid is None or not jid.User:
            return ""
        if jid.Server == PHONE_SERVER:
            return normalize_phone(jid.User)
        if jid.Server == LID_SERVER and self.client is not None:
            try:
                pn = self.client.get_pn_from_lid(jid)
                if pn and pn.User:
                    return normalize_phone(pn.User)
            except Exception:  # noqa: BLE001
                logger.warning("Could not resolve LID sender to a phone number")
        return ""

    def process_incoming_message(self, raw_event) -> IncomingMessage | None:
        info = raw_event.Info
        src = info.MessageSource
        msg = raw_event.Message

        text = (msg.conversation or msg.extendedTextMessage.text or "").strip()
        button_id = ""
        if msg.HasField("buttonsResponseMessage"):
            button_id = msg.buttonsResponseMessage.selectedButtonId
            text = text or msg.buttonsResponseMessage.selectedDisplayText
        if msg.HasField("listResponseMessage"):
            button_id = msg.listResponseMessage.singleSelectReply.selectedRowId
            text = text or msg.listResponseMessage.title

        # Prefer the phone-number JID: Sender may be a LID, SenderAlt then carries the PN.
        phone = ""
        for jid in (src.Sender, src.SenderAlt, src.Chat):
            phone = self.resolve_phone(jid)
            if phone:
                break

        ts = datetime.fromtimestamp(info.Timestamp, tz=dt_tz.utc) if info.Timestamp else datetime.now(dt_tz.utc)
        return IncomingMessage(
            provider=self.name,
            provider_message_id=info.ID,
            from_phone=phone,
            sender_id=f"{src.Sender.User}@{src.Sender.Server}",
            text=text,
            timestamp=ts,
            push_name=info.Pushname,
            button_reply_id=button_id,
            is_from_me=src.IsFromMe,
            is_group=src.IsGroup or src.Chat.Server in ("g.us", "broadcast", "newsletter"),
        )
