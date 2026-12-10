"""WAHA provider: WhatsApp HTTP API, a self-hosted Docker container.

WAHA runs the WhatsApp connection in its own container (engine GOWS by default),
so a crash or restart of Django/Celery never drops the WhatsApp session.
- We send:   HTTP POST {WAHA_URL}/api/sendText  (X-Api-Key header)
             Reply options go as a WhatsApp poll (POST /api/sendPoll): a normal number
             can't send buttons, but a poll is tappable and every engine reports votes.
- We receive: WAHA POSTs events to /api/whatsapp/webhook/waha/, signed with
  HMAC-SHA512 (X-Webhook-Hmac) using WAHA_WEBHOOK_SECRET.

Like Neonize this is an UNOFFICIAL client of WhatsApp: the number can still be
restricted or banned. All the safety rules (consent, rate limit, no backlog) stay.

Sending still happens in the single WhatsApp worker (dispatch_mode = "worker"),
so messages go out one at a time with the configured gap and jitter.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone as dt_tz

import requests
from django.conf import settings

from apps.core.services import normalize_phone

from .base import ConnectionInfo, IncomingMessage, SendOutcome, SendResult, WhatsAppProvider, with_numbered_options

logger = logging.getLogger(__name__)

WEBHOOK_EVENTS = ["message", "message.ack", "session.status", "poll.vote", "poll.vote.failed"]
POLL_QUESTION = "Please choose an option:"
POLL_QUESTION_MAX = 200

# WAHA session status -> our ConnectionStatus
SESSION_STATUS = {
    "WORKING": "CONNECTED",
    "SCAN_QR_CODE": "AWAITING_QR",
    "STARTING": "CONNECTING",
    "STOPPED": "DISCONNECTED",
    "FAILED": "ERROR",
}

# message.ack values: 1 SERVER, 2 DEVICE (delivered), 3 READ, 4 PLAYED
ACK_STATUS = {2: "DELIVERED", 3: "READ", 4: "READ"}

_NOT_SENT_HINTS = ("status is not as expected", "session is not", "not working", "scan_qr", "stopped",
                   "starting", "not found session", "session not found")


class WahaError(Exception):
    """WAHA could not be reached or answered with an error."""


def chat_id_for(phone: str) -> str:
    return f"{normalize_phone(phone)}@c.us"


def phone_from_jid(jid: str | None) -> str:
    """'919876543210@c.us' / '...@s.whatsapp.net' -> '919876543210'. LIDs and groups -> ''."""
    if not jid or "@" not in jid:
        return ""
    user, server = jid.split("@", 1)
    user = user.split(":", 1)[0]  # device suffix, e.g. 9198...:12@s.whatsapp.net
    if server in ("c.us", "s.whatsapp.net") and user.isdigit():
        return normalize_phone(user)
    return ""


def short_message_id(message_id) -> str:
    """WAHA ids look like 'true_919876543210@c.us_3EB0ABCD' (WEBJS) or just '3EB0ABCD'.

    Send responses and ack events don't always use the same form, so we store and match
    on the last part, which is the WhatsApp message id itself.
    """
    if isinstance(message_id, dict):
        message_id = message_id.get("_serialized") or message_id.get("id") or ""
    message_id = str(message_id or "")
    if message_id.count("_") >= 2 and message_id.split("_", 1)[0] in ("true", "false"):
        return message_id.rsplit("_", 1)[-1]
    return message_id


class WahaClient:
    """Thin HTTP client for the WAHA REST API."""

    def __init__(self, base_url: str | None = None, api_key: str | None = None, session: str | None = None,
                 timeout: float | None = None):
        self.base_url = (base_url or settings.WAHA_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.WAHA_API_KEY
        self.session = session or settings.WAHA_SESSION
        self.timeout = timeout or settings.WAHA_TIMEOUT_SECONDS
        self.http = requests.Session()
        if self.api_key:
            self.http.headers["X-Api-Key"] = self.api_key
        self.http.headers["Accept"] = "application/json"

    def request(self, method: str, path: str, *, ok_404: bool = False, **kwargs):
        kwargs.setdefault("timeout", self.timeout)
        try:
            resp = self.http.request(method, f"{self.base_url}{path}", **kwargs)
        except requests.RequestException as exc:
            raise WahaError(f"WAHA not reachable at {self.base_url}: {exc.__class__.__name__}") from exc
        if ok_404 and resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise WahaError(f"WAHA {method} {path} -> HTTP {resp.status_code}: {resp.text[:300]}")
        if not resp.content:
            return {}
        try:
            return resp.json()
        except ValueError:
            return {"raw": resp.text[:500]}

    # ---------------------------------------------------------------- sessions
    def webhook_config(self) -> list[dict]:
        if not settings.WAHA_WEBHOOK_URL:
            return []
        hook = {"url": settings.WAHA_WEBHOOK_URL, "events": WEBHOOK_EVENTS,
                "retries": {"policy": "exponential", "delaySeconds": 2, "attempts": 6}}
        if settings.WAHA_WEBHOOK_SECRET:
            hook["hmac"] = {"key": settings.WAHA_WEBHOOK_SECRET}
        return [hook]

    def session_config(self) -> dict:
        return {"webhooks": self.webhook_config(),
                "metadata": {"app": "pg-rent-automation"},
                "ignore": {"status": True, "groups": True, "channels": True, "broadcast": True}}

    def get_session(self) -> dict | None:
        return self.request("GET", f"/api/sessions/{self.session}", ok_404=True)

    def ensure_session(self) -> dict:
        """Create the session if missing, or fix its webhook config if it changed. Does not start it.

        WAHA restarts a session when its config is updated, so we only PUT when something differs:
        otherwise every worker restart would drop a linked phone for a moment (or show a new QR).
        """
        body = {"name": self.session, "config": self.session_config()}
        existing = self.get_session()
        if existing is None:
            return self.request("POST", "/api/sessions", json={**body, "start": False})
        if self._config_matches(existing.get("config") or {}):
            return existing
        logger.info("WAHA session config changed (webhook URL, events or secret); updating it")
        return self.request("PUT", f"/api/sessions/{self.session}", json=body)

    def _config_matches(self, current: dict) -> bool:
        def hooks(cfg):
            return sorted((h.get("url"), tuple(sorted(h.get("events") or [])), (h.get("hmac") or {}).get("key"))
                          for h in cfg.get("webhooks") or [])

        wanted = self.session_config()
        return (hooks(current) == hooks(wanted)
                and {k: bool(v) for k, v in (current.get("ignore") or {}).items()} == wanted["ignore"])

    def start(self):
        return self.request("POST", f"/api/sessions/{self.session}/start")

    def stop(self):
        return self.request("POST", f"/api/sessions/{self.session}/stop")

    def restart(self):
        return self.request("POST", f"/api/sessions/{self.session}/restart")

    def logout(self):
        return self.request("POST", f"/api/sessions/{self.session}/logout")

    def qr_value(self) -> str | None:
        data = self.request("GET", f"/api/{self.session}/auth/qr", params={"format": "raw"}, ok_404=True)
        return (data or {}).get("value") or None

    # ---------------------------------------------------------------- contacts
    def check_number(self, phone: str) -> tuple[bool | None, str]:
        """(is on WhatsApp?, chatId to use). (None, '') when the lookup itself failed."""
        try:
            data = self.request("GET", "/api/contacts/check-exists",
                                params={"phone": normalize_phone(phone), "session": self.session})
        except WahaError:
            return None, ""
        exists = data.get("numberExists")
        # chatId may be a hidden @lid id; WAHA accepts it for sending, and so do we.
        return (None if exists is None else bool(exists)), data.get("chatId") or data.get("pn") or ""

    def phone_for_lid(self, lid: str) -> str:
        try:
            data = self.request("GET", f"/api/{self.session}/lids/{requests.utils.quote(lid, safe='')}",
                                ok_404=True)
        except WahaError:
            return ""
        return phone_from_jid((data or {}).get("pn"))


class WahaProvider(WhatsAppProvider):
    name = "waha"
    dispatch_mode = "worker"      # one sender process keeps the rate limit
    supports_interactive = True   # options are sent as a WhatsApp poll
    supports_receipts = True      # message.ack webhook events

    def __init__(self, client: WahaClient | None = None):
        self.client = client or WahaClient()
        self._number_cache: dict[str, tuple[bool, str]] = {}

    # ---------------------------------------------------------------- lifecycle
    def connect(self) -> None:
        self.client.ensure_session()
        self.client.start()

    def disconnect(self) -> None:
        self.client.stop()

    def get_connection_status(self) -> ConnectionInfo:
        try:
            data = self.client.get_session()
        except WahaError as exc:
            return ConnectionInfo(status="ERROR", detail=str(exc))
        if data is None:
            return ConnectionInfo(status="DISCONNECTED", detail="No WAHA session yet.")
        me = data.get("me") or {}
        return ConnectionInfo(status=SESSION_STATUS.get(data.get("status"), "ERROR"),
                              # me.id can be a hidden @lid; me.jid is "<phone>:<device>@s.whatsapp.net"
                              phone_number=phone_from_jid(me.get("id")) or phone_from_jid(me.get("jid")),
                              push_name=me.get("pushName") or "",
                              detail=data.get("status") or "")

    # ---------------------------------------------------------------- sending
    def _chat_id(self, phone: str) -> tuple[bool | None, str]:
        if phone in self._number_cache:
            return self._number_cache[phone]
        exists, chat_id = self.client.check_number(phone)
        if exists is not None:  # only cache real answers
            self._number_cache[phone] = (exists, chat_id)
        return exists, chat_id

    def _resolve_chat(self, to_phone: str) -> tuple[str, SendResult | None]:
        to_phone = normalize_phone(to_phone)
        exists, chat_id = self._chat_id(to_phone)
        if exists is False:
            return "", SendResult(SendOutcome.FAILED_PERMANENT, error="Number is not registered on WhatsApp.")
        return chat_id or chat_id_for(to_phone), None

    def send_text_message(self, to_phone: str, text: str) -> SendResult:
        chat_id, failed = self._resolve_chat(to_phone)
        if failed:
            return failed
        return self._post("/api/sendText", chat_id, {"text": text, "linkPreview": False})

    def send_interactive_message(self, to_phone: str, text: str, options: list[dict]) -> SendResult:
        """The message text, then a poll with one choice per option.

        The poll's message id is what we store, so a vote can be matched back to this
        message (and its options). If the text went out but the poll did not, the
        tenant gets the options as a numbered list instead, which they can type.
        """
        if not options:
            return self.send_text_message(to_phone, text)
        chat_id, failed = self._resolve_chat(to_phone)
        if failed:
            return failed
        intro, question = split_poll_question(text)
        first = None
        if intro:
            first = self._post("/api/sendText", chat_id, {"text": intro, "linkPreview": False})
            if first.outcome != SendOutcome.SENT:
                return first  # nothing (or nothing certain) went out: normal retry rules apply
        poll = self._post("/api/sendPoll", chat_id, {"poll": {
            "name": question, "options": [o["title"] for o in options], "multipleAnswers": False}})
        if poll.outcome == SendOutcome.SENT:
            poll.raw = {**poll.raw, "kind": "poll", "text_id": first.provider_message_id if first else ""}
            return poll
        if first is None:
            return poll
        # Text is out, poll is not: never report a failure (a retry would repeat the text).
        logger.warning("WAHA poll failed after the text was sent (%s); sending numbered options", poll.error)
        fallback = self._post("/api/sendText", chat_id, {"text": with_numbered_options(question, options),
                                                         "linkPreview": False})
        first.raw = {**first.raw, "kind": "text_fallback", "poll_error": poll.error,
                     "fallback_sent": fallback.outcome == SendOutcome.SENT}
        return first

    def _post(self, path: str, chat_id: str, fields: dict) -> SendResult:
        url = f"{self.client.base_url}{path}"
        try:
            resp = self.client.http.post(url, timeout=self.client.timeout, json={
                "session": self.client.session, "chatId": chat_id, **fields})
        except requests.ConnectionError as exc:
            # Could not even open a connection to WAHA: nothing was sent.
            return SendResult(SendOutcome.FAILED_RETRYABLE, error=f"WAHA not reachable: {exc.__class__.__name__}")
        except requests.RequestException as exc:
            # Timed out after the request went out: the message may be on its way.
            return SendResult(SendOutcome.UNCERTAIN, error=f"WAHA request failed: {exc.__class__.__name__}")

        body = resp.text[:300]
        if resp.status_code >= 500:
            return SendResult(SendOutcome.UNCERTAIN, error=f"WAHA HTTP {resp.status_code}: {body}")
        if resp.status_code >= 400:
            if resp.status_code in (401, 403):
                return SendResult(SendOutcome.FAILED_RETRYABLE, error="WAHA rejected the API key (check WAHA_API_KEY).")
            if resp.status_code == 422 or any(h in body.lower() for h in _NOT_SENT_HINTS):
                return SendResult(SendOutcome.FAILED_RETRYABLE, error=f"WhatsApp session not ready: {body}")
            return SendResult(SendOutcome.FAILED_PERMANENT, error=f"WAHA HTTP {resp.status_code}: {body}")
        try:
            data = resp.json()
        except ValueError:
            data = {}
        msg_id = short_message_id(_find_id(data))
        if not msg_id:
            # Accepted, but we can't match receipts to it. Still sent.
            logger.warning("WAHA accepted a message but returned no id")
        return SendResult(SendOutcome.SENT, provider_message_id=msg_id,
                          raw={"id": msg_id, "chat_id": chat_id, "status_code": resp.status_code})

    # ---------------------------------------------------------------- incoming
    def resolve_sender(self, payload: dict) -> str:
        """Phone number of the person who sent a 'message' payload ('' if unknown)."""
        sender = payload.get("from") or ""
        phone = phone_from_jid(sender)
        if phone:
            return phone
        # GOWS/NOWEB put the alternate (phone) JID in _data when the sender is a hidden LID.
        data = payload.get("_data") or {}
        info = data.get("Info") or data.get("info") or {}
        for key in ("SenderAlt", "RecipientAlt", "Sender", "Chat"):
            phone = phone_from_jid(info.get(key))
            if phone:
                return phone
        key = data.get("key") or {}
        for k in ("senderPn", "remoteJidAlt", "participantPn"):
            phone = phone_from_jid(key.get(k))
            if phone:
                return phone
        if sender.endswith("@lid"):
            return self.client.phone_for_lid(sender)
        return ""

    def process_incoming_message(self, raw_event) -> IncomingMessage | None:
        """raw_event: the WAHA webhook body for event 'message'."""
        payload = raw_event.get("payload") or {}
        chat = payload.get("from") or ""
        is_group = chat.endswith(("@g.us", "@newsletter", "@broadcast")) or bool(payload.get("participant"))
        ts = payload.get("timestamp")
        try:
            ts = float(ts)
            if ts > 1e12:  # milliseconds
                ts /= 1000
            when = datetime.fromtimestamp(ts, tz=dt_tz.utc)
        except (TypeError, ValueError):
            when = datetime.now(dt_tz.utc)
        from_me = bool(payload.get("fromMe"))
        return IncomingMessage(
            provider=self.name,
            provider_message_id=short_message_id(payload.get("id")),
            from_phone="" if (from_me or is_group) else self.resolve_sender(payload),
            sender_id=chat[:80],
            text=(payload.get("body") or "").strip(),
            timestamp=when,
            push_name=((payload.get("_data") or {}).get("notifyName") or
                       ((payload.get("_data") or {}).get("Info") or {}).get("PushName") or ""),
            is_from_me=from_me,
            is_group=is_group,
        )


def split_poll_question(text: str) -> tuple[str, str]:
    """('message text', 'poll question'). The last line becomes the poll question when it is
    short and asks something (e.g. "Please update your payment status:"); else a default one."""
    lines = (text or "").rstrip().splitlines()
    last = lines[-1].strip() if lines else ""
    if last and len(last) <= POLL_QUESTION_MAX and last.endswith((":", "?")):
        return "\n".join(lines[:-1]).strip(), last
    return (text or "").strip(), POLL_QUESTION


def _find_id(data) -> str:
    """The message id from a sendText response (shape differs by engine)."""
    if not isinstance(data, dict):
        return ""
    if data.get("id"):
        return data["id"]
    key = data.get("key") or {}
    if key.get("id"):
        return key["id"]
    for nested in ("_data", "message"):
        found = _find_id(data.get(nested))
        if found:
            return found
    info = data.get("Info") or {}
    return info.get("ID") or ""
