"""Handle events WAHA posts to /api/whatsapp/webhook/waha/.

- message         -> InboundMessage row (unique per WhatsApp id) -> Celery parses the reply
- message.ack     -> DELIVERED / READ on our outbound message (never downgrades)
- session.status  -> handled by the worker's own polling; only logged here
- poll.vote       -> the tenant tapped an option of a reminder poll: stored like a reply
                     whose button id is that option's id (PAID, MORE_TIME, ...)
- poll.vote.failed-> WhatsApp sent a vote WAHA could not decrypt: we ask them to type it

WAHA retries a webhook when we don't answer 2xx, so everything here is idempotent.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import datetime, timezone as dt_tz

from django.conf import settings

from ..models import OutboundMessage, OutboundStatus
from ..providers.base import IncomingMessage
from .message_parser import VOTE_FAILED
from ..providers.waha_provider import ACK_STATUS, WahaProvider, short_message_id
from . import incoming_message_service, whatsapp_service

logger = logging.getLogger(__name__)


def signature_ok(raw_body: bytes, signature: str | None) -> bool:
    """HMAC-SHA512 of the raw body with WAHA_WEBHOOK_SECRET (header X-Webhook-Hmac)."""
    secret = settings.WAHA_WEBHOOK_SECRET
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


def handle_event(body: dict) -> str:
    """Process one webhook body. Returns a short note (for logs and tests)."""
    if body.get("session") and body["session"] != settings.WAHA_SESSION:
        return "ignored: other session"
    event = body.get("event")
    if event == "message":
        return _on_message(body)
    if event == "message.ack":
        return _on_ack(body.get("payload") or {})
    if event in ("poll.vote", "poll.vote.failed"):
        return _on_poll_vote(body.get("payload") or {}, failed=event == "poll.vote.failed")
    if event == "session.status":
        logger.info("WAHA session status: %s", (body.get("payload") or {}).get("status"))
        return "session status noted"
    return f"ignored: {event}"


def _on_message(body: dict) -> str:
    incoming = WahaProvider().process_incoming_message(body)
    if incoming is None:
        return "ignored"
    inbound = incoming_message_service.record_incoming(incoming)
    if inbound is None:
        return "ignored: own, group or duplicate"
    _queue(inbound.pk)
    return f"stored inbound {inbound.pk}"


def _on_poll_vote(payload: dict, *, failed: bool) -> str:
    vote, poll = payload.get("vote") or {}, payload.get("poll") or {}
    if vote.get("fromMe"):
        return "ignored: own vote"
    poll_id = short_message_id(poll.get("id"))
    # The vote's "from" is often a hidden @lid id, so we match the tenant through our own poll.
    sent = (OutboundMessage.objects.filter(provider_message_id=poll_id, tenant__isnull=False)
            .select_related("tenant").first()) if poll_id else None
    if sent is None:
        return "ignored: vote on an unknown poll"

    if failed:
        option_id, title = VOTE_FAILED, ""
    else:
        selected = [str(x) for x in vote.get("selectedOptions") or []]
        if not selected:
            return "ignored: vote removed"   # the tenant un-ticked their choice
        title = selected[-1]
        option_id = next((o.get("id", "") for o in sent.options or [] if o.get("title") == title), "")
        if not option_id:
            return "ignored: unknown option"

    ts = vote.get("timestamp")
    try:
        ts = float(ts)
        when = datetime.fromtimestamp(ts / 1000 if ts > 1e12 else ts, tz=dt_tz.utc)
    except (TypeError, ValueError):
        when = datetime.now(dt_tz.utc)
    # A tenant may change their vote: every change is its own event with its own id.
    vote_id = short_message_id(vote.get("id")) or f"{poll_id}:{ts}"
    incoming = IncomingMessage(
        provider="waha", provider_message_id=f"vote:{vote_id}:{option_id}"[:128],
        from_phone=sent.tenant.phone, sender_id=str(vote.get("from") or "")[:80],
        text=title, timestamp=when, button_reply_id=option_id,
    )
    inbound = incoming_message_service.record_incoming(incoming)
    if inbound is None:
        return "ignored: duplicate vote"
    _queue(inbound.pk)
    return f"stored vote {inbound.pk} ({option_id})"


def _queue(inbound_id: int) -> None:
    try:
        from ..tasks import process_inbound_message
        process_inbound_message.delay(inbound_id)
    except Exception:  # noqa: BLE001 - Celery/Redis down: the periodic sweep will process it
        logger.warning("Could not queue inbound %s; it will be swept later", inbound_id)


def _on_ack(payload: dict) -> str:
    if not payload.get("fromMe", True):
        return "ignored: ack for an incoming message"
    try:
        status = ACK_STATUS.get(int(payload.get("ack")))
    except (TypeError, ValueError):
        status = None
    msg_id = short_message_id(payload.get("id"))
    if not status or not msg_id:
        return "ignored: ack"
    ts = payload.get("timestamp")
    try:
        ts = float(ts)
        when = datetime.fromtimestamp(ts / 1000 if ts > 1e12 else ts, tz=dt_tz.utc)
    except (TypeError, ValueError):
        when = datetime.now(dt_tz.utc)
    n = whatsapp_service.apply_status_update([msg_id], getattr(OutboundStatus, status), when)
    return f"ack {status} -> {n} message(s)"
