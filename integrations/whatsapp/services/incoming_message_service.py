"""Incoming tenant messages: store -> dedupe -> match tenant -> parse -> act -> reply.

Two stages so nothing is lost if processing fails:
  record_incoming()  runs in the WhatsApp worker the moment an event arrives (fast, DB only)
  handle_inbound()   runs in Celery (with a periodic sweep as a fallback); idempotent
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.services import audit, mask_phone, notify_admin
from apps.rentals import services as rent
from apps.rentals.models import RentStatus
from apps.reminders.models import AutomationSettings
from apps.reminders.templating import render_key

from ..models import ConversationState, InboundMessage, InboundStatus, MessageType, OutboundMessage
from ..providers.base import IncomingMessage
from . import message_parser as mp
from .tenant_matcher import match_tenant
from .whatsapp_service import cancel_pending_for_record, enqueue

logger = logging.getLogger(__name__)


def record_incoming(incoming: IncomingMessage) -> InboundMessage | None:
    """Persist a provider message. Returns None for ignored or duplicate events."""
    if incoming.is_from_me:          # our own outgoing messages echo back: never process (loop guard)
        return None
    if incoming.is_group or not incoming.provider_message_id:
        return None
    tenant = match_tenant(incoming.from_phone)
    try:
        with transaction.atomic():
            return InboundMessage.objects.create(
                provider=incoming.provider, provider_message_id=incoming.provider_message_id,
                from_phone=incoming.from_phone, sender_id=incoming.sender_id, push_name=incoming.push_name[:120],
                text=incoming.text, received_at=incoming.timestamp, tenant=tenant,
                button_reply_id=incoming.button_reply_id,
            )
    except IntegrityError:
        logger.info("Duplicate inbound event %s ignored", incoming.provider_message_id)
        return None


def _reply(inbound: InboundMessage, template_key: str, record=None, suffix: str = "") -> None:
    text, options = render_key(template_key, tenant=inbound.tenant, record=record)
    enqueue(to_phone=inbound.tenant.phone, message_type=MessageType.AUTO_REPLY, body=text, options=options,
            tenant=inbound.tenant, rent_record=record, idempotency_key=f"reply:{inbound.pk}{suffix}",
            context={"template": template_key, "in_reply_to": inbound.pk})


def _recently_sent(tenant, template_key: str, minutes: int = 10) -> bool:
    """Avoid answering every message of a spammy/looping sender with the same help text."""
    return OutboundMessage.objects.filter(
        tenant=tenant, message_type=MessageType.AUTO_REPLY, context__template=template_key,
        created_at__gte=timezone.now() - timedelta(minutes=minutes),
    ).exists()


def handle_inbound(inbound_id: int) -> str:
    with transaction.atomic():
        inbound = InboundMessage.objects.select_for_update(of=("self",)).select_related("tenant").get(pk=inbound_id)
        if inbound.processing_status != InboundStatus.NEW:
            return inbound.processing_status
        try:
            with transaction.atomic():  # savepoint: a failure rolls back partial changes only
                status, intent, note = _process(inbound)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Failed to process inbound message %s", inbound_id)
            status, intent, note = InboundStatus.FAILED, "", f"Error: {exc}"
        inbound.processing_status, inbound.intent, inbound.processing_note = status, intent, note
        inbound.save()
    return status


def _process(inbound: InboundMessage) -> tuple[str, str, str]:
    tenant = inbound.tenant
    if tenant is None:
        notify_admin("WhatsApp message from unknown number",
                     f"{mask_phone(inbound.from_phone) or inbound.sender_id} ({inbound.push_name}) wrote: "
                     f"{inbound.text[:200]}", link="/replies", email=False)
        return InboundStatus.UNKNOWN_SENDER, "", "Sender is not a registered tenant; no reply sent."
    if not tenant.is_active:
        return InboundStatus.IGNORED, "", "Tenant is inactive."

    parsed = mp.parse_reply(inbound.text, inbound.button_reply_id)
    record = rent.current_open_record(tenant)
    inbound.rent_record = record

    if tenant.messages_stopped or not tenant.whatsapp_consent:
        # Admin stopped messages (or the tenant opted out): never answer, but don't miss it either.
        why = "Messages to this tenant are stopped" if tenant.messages_stopped else "Tenant has opted out"
        notify_admin(f"{tenant.name} wrote on WhatsApp (no automatic reply)",
                     f"{why}, so the bot did not answer. Their message: \u201c{inbound.text[:200]}\u201d",
                     link=f"/tenants/{tenant.pk}", action_label="Open tenant", email=False)
        return InboundStatus.IGNORED, parsed.intent, f"{why}; saved, admin alerted, no reply sent."

    if parsed.intent == mp.VOTE_FAILED:
        # WhatsApp delivered a poll vote we could not decrypt: ask them to type the number instead.
        if not _recently_sent(tenant, "vote_unreadable"):
            _reply(inbound, "vote_unreadable", record)
        return InboundStatus.PROCESSED, mp.VOTE_FAILED, "Poll vote could not be read; asked tenant to type 1 or 2."

    if parsed.intent == mp.STOP:
        tenant.whatsapp_consent = False
        tenant.save()
        audit("tenant.whatsapp_opt_out", tenant, actor_type="tenant")
        notify_admin(f"{tenant.name} opted out of WhatsApp reminders", link=f"/tenants/{tenant.pk}",
                     email=False)
        _reply(inbound, "opt_out_ack", record)
        return InboundStatus.PROCESSED, mp.STOP, "Tenant opted out; consent removed."

    state = ConversationState.objects.filter(tenant=tenant).first()
    if state and state.expires_at < timezone.now():
        state.delete()
        state = None

    if state and state.state == ConversationState.State.AWAITING_MESSAGE:
        if parsed.intent not in (mp.PAID, mp.MORE_TIME, mp.MESSAGE):
            return _forward_message(inbound, state)
        state.delete()       # they picked an option instead; handle that below
        state = None

    if state and parsed.intent in (mp.DATE, mp.UNKNOWN):
        return _handle_promise_date(inbound, parsed, state)

    if parsed.intent == mp.MESSAGE:
        hours = AutomationSettings.load().conversation_timeout_hours
        ConversationState.objects.update_or_create(
            tenant=tenant, defaults={"state": ConversationState.State.AWAITING_MESSAGE, "rent_record": record,
                                     "expires_at": timezone.now() + timedelta(hours=hours)})
        _reply(inbound, "ask_message", record)
        return InboundStatus.PROCESSED, mp.MESSAGE, "Tenant wants to send a message; asked them to type it."

    if parsed.intent == mp.PAID:
        if state:
            state.delete()
        if record is None:
            _reply(inbound, "no_pending_rent")
            return InboundStatus.PROCESSED, mp.PAID, "No open rent record."
        if record.status != RentStatus.TENANT_CLAIMS_PAID:
            record = rent.tenant_claims_paid(record, inbound=inbound)
            cancel_pending_for_record(record, "Tenant claims paid; waiting for admin verification.")
            notify_admin(
                f"{tenant.name} says rent is paid, please verify ({record.period:%b %Y})",
                f"{tenant.name} replied on WhatsApp that the {record.period:%B %Y} rent is paid. "
                "It is NOT marked Paid yet. Check that the money arrived, then mark it Paid "
                "(or keep it Pending) in the dashboard.",
                level="ACTION", link=f"/rent/{record.pk}", action_label="Verify payment",
                details=_details(record, [("Their reply", f"\u201c{inbound.text}\u201d"),
                                          ("Replied at", f"{timezone.localtime(inbound.received_at):%d %b %Y, %H:%M}"),
                                          ("Status now", "Tenant claims paid (not verified)")]),
            )
        _reply(inbound, "claim_ack", record)
        return InboundStatus.PROCESSED, mp.PAID, "Marked Tenant Claims Paid; admin notified."

    if parsed.intent == mp.MORE_TIME:
        if record is None:
            _reply(inbound, "no_pending_rent")
            return InboundStatus.PROCESSED, mp.MORE_TIME, "No open rent record."
        hours = AutomationSettings.load().conversation_timeout_hours
        ConversationState.objects.update_or_create(
            tenant=tenant, defaults={"state": ConversationState.State.AWAITING_PROMISE_DATE, "rent_record": record,
                                     "expires_at": timezone.now() + timedelta(hours=hours)})
        notify_admin(
            f"{tenant.name} needs more time to pay ({record.period:%b %Y})",
            f"{tenant.name} chose \u201cNeed More Time\u201d for the {record.period:%B %Y} rent. "
            "The bot asked them for the date they will pay; you'll get another alert when they send it.",
            link=f"/rent/{record.pk}", action_label="Open rent record", email=False,
            details=_details(record, [("Their reply", f"\u201c{inbound.text}\u201d"),
                                      ("Waiting for", "Promised payment date")]),
        )
        _reply(inbound, "ask_promise_date", record)
        return InboundStatus.PROCESSED, mp.MORE_TIME, "Asked tenant for a promised date."

    # Unsupported reply (including a date sent without first choosing option 2).
    if not _recently_sent(tenant, "invalid_response"):
        _reply(inbound, "invalid_response", record)
    return InboundStatus.PROCESSED, parsed.intent, "Unsupported reply; options explained, nothing changed."


def _forward_message(inbound, state) -> tuple[str, str, str]:
    """Whatever the tenant sends after choosing 'Send a Message' goes to the admin as is."""
    tenant, record = inbound.tenant, state.rent_record
    state.delete()
    text = inbound.text.strip() or "(no text: probably a photo or file, check the chat on WhatsApp)"
    details = [("Tenant", tenant.name), ("Room", f"Room {tenant.room.number}"), ("Phone", f"+{tenant.phone}"),
               ("Message", f"\u201c{text[:500]}\u201d"),
               ("Received", f"{timezone.localtime(inbound.received_at):%d %b %Y, %H:%M}")]
    if record is not None:
        details.append(("Rent", f"\u20b9{record.amount:,.0f} for {record.period:%B %Y} "
                                f"({record.get_status_display()})"))
    notify_admin(f"Message from {tenant.name}", f"{tenant.name} sent you a message on WhatsApp: \u201c{text[:300]}\u201d",
                 level="ACTION", link=f"/tenants/{tenant.pk}?tab=whatsapp", action_label="Open chat", details=details)
    _reply(inbound, "message_ack", record)
    return InboundStatus.PROCESSED, mp.MESSAGE, "Message passed to the admin."


def _handle_promise_date(inbound, parsed, state) -> tuple[str, str, str]:
    record = state.rent_record
    record.refresh_from_db()
    if record.status == RentStatus.PAID:
        state.delete()
        _reply(inbound, "no_pending_rent")
        return InboundStatus.PROCESSED, mp.DATE, "Rent already verified as Paid."

    max_days = AutomationSettings.load().promise_max_days_ahead
    today = timezone.localdate()
    promised = parsed.date
    if promised is None or promised < today or promised > today + timedelta(days=max_days):
        _reply(inbound, "invalid_date", record)
        why = "not a date" if promised is None else ("in the past" if promised < today else "too far ahead")
        return InboundStatus.PROCESSED, mp.DATE, f"Rejected promised date ({why}); asked again."

    record = rent.tenant_promises(record, promised, inbound=inbound)
    state.delete()
    cancel_pending_for_record(record, "Tenant promised a payment date.")
    inbound.rent_record = record
    tenant = record.tenant
    notify_admin(
        f"{tenant.name} promised to pay on {promised:%d %b %Y}",
        f"{tenant.name} asked for more time for the {record.period:%B %Y} rent and promised to pay by "
        f"{promised:%d %b %Y}. Reminders follow the promised date now.",
        link=f"/rent/{record.pk}", action_label="Open rent record",
        details=_details(record, [("Promised date", f"{promised:%A, %d %b %Y}"),
                                  ("Their reply", f"\u201c{inbound.text}\u201d"),
                                  ("Status now", "Payment promised")]),
    )
    _reply(inbound, "promise_ack", record)
    return InboundStatus.PROCESSED, mp.DATE, f"Payment promised for {promised:%d-%m-%Y}."


def _details(record, extra):
    t = record.tenant
    return [("Tenant", t.name), ("Room", f"Room {t.room.number}"), ("Phone", f"+{t.phone}"),
            ("Rent", f"\u20b9{record.amount:,.0f} for {record.period:%B %Y} (due {record.due_date:%d %b})"), *extra]
