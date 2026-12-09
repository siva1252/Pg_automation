"""The single entry point for outgoing WhatsApp messages.

Flow for every message:
  enqueue()  -> one OutboundMessage row (PENDING). Idempotency key = no duplicates.
  dispatch() -> Neonize: id pushed to the worker via Redis.  Meta: Celery task.
  process_outbound() (runs where the provider can send):
      claim row atomically (PENDING -> PROCESSING)
      re-check eligibility + re-render with current data   (business hook)
      send, then record SENT / FAILED / UNCERTAIN / retry.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone
from django.utils.module_loading import import_string

from apps.core.services import audit, mask_phone, notify_admin, normalize_phone

from .. import bus
from ..models import AUTOMATED_TYPES, MessageType, OutboundMessage, OutboundStatus
from ..providers import get_provider
from ..providers.base import SendOutcome, WhatsAppProvider

logger = logging.getLogger(__name__)

PREPARE_HOOK = "apps.reminders.eligibility.prepare_outbound"


@dataclass
class Decision:
    action: str                 # "send" | "skip" | "hold"
    reason: str = ""
    body: str = ""
    options: list = field(default_factory=list)
    hold_until: object = None   # datetime for "hold"


# ------------------------------------------------------------------ enqueue / dispatch
def enqueue(*, to_phone: str, message_type: str, body: str = "", options=None, tenant=None, rent_record=None,
            reminder_step=None, idempotency_key: str | None = None, created_by=None, scheduled_for=None,
            context: dict | None = None) -> tuple[OutboundMessage, bool]:
    """Create (or find, if the idempotency key already exists) an outbound message."""
    now = timezone.now()
    when = scheduled_for or now
    fields = dict(
        to_phone=normalize_phone(to_phone), body=body, options=options or [], message_type=message_type,
        tenant=tenant, rent_record=rent_record, reminder_step=reminder_step, created_by=created_by,
        provider=settings.WHATSAPP_PROVIDER, scheduled_for=when, next_attempt_at=when, context=context or {},
    )
    if idempotency_key:
        try:
            with transaction.atomic():
                msg, created = OutboundMessage.objects.get_or_create(idempotency_key=idempotency_key,
                                                                     defaults=fields)
        except IntegrityError:  # lost a race with a parallel duplicate task
            return OutboundMessage.objects.get(idempotency_key=idempotency_key), False
    else:
        msg, created = OutboundMessage.objects.create(**fields), True

    if created:
        audit("whatsapp.message_queued", msg, actor=created_by, message_type=message_type,
              to=mask_phone(msg.to_phone))
        transaction.on_commit(lambda: dispatch(msg.pk))
    return msg, created


def dispatch(message_id: int) -> None:
    provider = get_provider()
    if provider.dispatch_mode == "worker":
        try:
            bus.push_outbox(message_id)
        except Exception:  # noqa: BLE001 - the worker's DB sweep will still pick it up
            logger.warning("Redis unavailable; message %s will be picked up by the worker sweep", message_id)
    else:
        from ..tasks import send_outbound_message
        send_outbound_message.delay(message_id)


# ------------------------------------------------------------------ processing
def _prepare(msg: OutboundMessage) -> Decision:
    return import_string(PREPARE_HOOK)(msg)


def _claim(message_id: int) -> OutboundMessage | None:
    now = timezone.now()
    claimed = OutboundMessage.objects.filter(
        pk=message_id, status=OutboundStatus.PENDING, next_attempt_at__lte=now
    ).update(status=OutboundStatus.PROCESSING, processing_started_at=now)
    return OutboundMessage.objects.get(pk=message_id) if claimed else None


def process_outbound(message_id: int, provider: WhatsAppProvider) -> str | None:
    """Send one message. Safe to call twice for the same id: only one call can claim it."""
    msg = _claim(message_id)
    if msg is None:
        return None

    decision = _prepare(msg)
    if decision.action == "hold":
        msg.status = OutboundStatus.PENDING
        msg.next_attempt_at = decision.hold_until or timezone.now() + timedelta(minutes=5)
        msg.failure_reason = decision.reason
        msg.save(update_fields=["status", "next_attempt_at", "failure_reason", "updated_at"])
        return msg.status
    if decision.action == "skip":
        return _finish(msg, OutboundStatus.SKIPPED, reason=decision.reason)

    msg.body, msg.options = decision.body, decision.options
    msg.save(update_fields=["body", "options", "updated_at"])

    try:
        if msg.options:
            result = provider.send_interactive_message(msg.to_phone, msg.body, msg.options)
        else:
            result = provider.send_text_message(msg.to_phone, msg.body)
    except Exception as exc:  # noqa: BLE001 - unknown provider failure: we can't know if it went out
        logger.exception("Provider raised while sending message %s", msg.pk)
        return _finish(msg, OutboundStatus.UNCERTAIN, reason=f"Provider error: {exc}")

    msg.provider_response = result.raw or {"error": result.error}
    if result.outcome == SendOutcome.SENT:
        msg.provider_message_id = result.provider_message_id
        msg.sent_at = timezone.now()
        return _finish(msg, OutboundStatus.SENT)
    if result.outcome == SendOutcome.FAILED_PERMANENT:
        return _finish(msg, OutboundStatus.FAILED, reason=result.error)
    if result.outcome == SendOutcome.UNCERTAIN:
        return _finish(msg, OutboundStatus.UNCERTAIN, reason=result.error)

    # Confirmed not sent: controlled retry with exponential backoff.
    msg.retry_count += 1
    if msg.retry_count > settings.WHATSAPP_MAX_RETRIES:
        return _finish(msg, OutboundStatus.FAILED, reason=f"Gave up after {msg.retry_count - 1} retries: "
                                                          f"{result.error}")
    msg.status = OutboundStatus.PENDING
    msg.next_attempt_at = timezone.now() + timedelta(minutes=2 ** msg.retry_count)
    msg.failure_reason = result.error
    msg.save()
    return msg.status


def _finish(msg: OutboundMessage, status: str, reason: str = "") -> str:
    msg.status = status
    msg.failure_reason = reason
    msg.save()
    audit(f"whatsapp.message_{status.lower()}", msg, to=mask_phone(msg.to_phone), reason=reason)
    if status == OutboundStatus.UNCERTAIN:
        notify_admin(
            "WhatsApp message needs review",
            f"Message #{msg.pk} ({msg.get_message_type_display()}) to {mask_phone(msg.to_phone)} may or may "
            f"not have been sent: {reason}\nIt was NOT retried automatically to avoid a duplicate. "
            "Open Messages in the dashboard to mark it as sent or resend it.",
            level="WARNING", link="/messages?status=UNCERTAIN", email=False,
        )
    if status == OutboundStatus.FAILED and msg.message_type in AUTOMATED_TYPES | {MessageType.MANUAL}:
        notify_admin("WhatsApp message failed",
                     f"Message #{msg.pk} to {mask_phone(msg.to_phone)} failed: {reason}",
                     level="WARNING", link="/messages?status=FAILED", email=False)
    return status


# ------------------------------------------------------------------ receipts / admin actions
_RANK = {OutboundStatus.SENT: 1, OutboundStatus.DELIVERED: 2, OutboundStatus.READ: 3}


def apply_status_update(provider_message_ids: list[str], status: str, timestamp) -> int:
    """Delivery/read receipts from the provider. Never downgrades (READ stays READ)."""
    updated = 0
    for msg in OutboundMessage.objects.filter(provider_message_id__in=provider_message_ids):
        if _RANK.get(status, 0) <= _RANK.get(msg.status, 0):
            continue
        msg.status = status
        if status == OutboundStatus.DELIVERED:
            msg.delivered_at = timestamp
        elif status == OutboundStatus.READ:
            msg.read_at = timestamp
            msg.delivered_at = msg.delivered_at or timestamp
        msg.save(update_fields=["status", "delivered_at", "read_at", "updated_at"])
        updated += 1
    return updated


def cancel_pending_for_record(record, reason: str) -> int:
    n = (OutboundMessage.objects
         .filter(rent_record=record, status=OutboundStatus.PENDING, message_type__in=AUTOMATED_TYPES)
         .update(status=OutboundStatus.CANCELLED, failure_reason=reason, updated_at=timezone.now()))
    if n:
        audit("whatsapp.pending_cancelled", record, count=n, reason=reason)
    return n


def mark_uncertain_as_sent(msg: OutboundMessage, user) -> None:
    msg.status = OutboundStatus.SENT
    msg.failure_reason = "Confirmed as sent by admin."
    msg.sent_at = msg.sent_at or timezone.now()
    msg.save()
    audit("whatsapp.uncertain_confirmed_sent", msg, actor=user)


def resend(msg: OutboundMessage, user) -> None:
    """Admin explicitly asks to try again (FAILED/UNCERTAIN/SKIPPED)."""
    msg.status = OutboundStatus.PENDING
    msg.next_attempt_at = timezone.now()
    # A manual resend bypasses the backlog-age check.
    msg.scheduled_for = timezone.now()
    msg.failure_reason = ""
    msg.save()
    audit("whatsapp.resend_requested", msg, actor=user)
    dispatch(msg.pk)


def recover_stale_processing(older_than: timedelta = timedelta(0)) -> int:
    """Rows stuck in PROCESSING after a crash: we can't know if they went out -> UNCERTAIN."""
    cutoff = timezone.now() - older_than
    stale = list(OutboundMessage.objects.filter(status=OutboundStatus.PROCESSING, processing_started_at__lte=cutoff))
    for msg in stale:
        _finish(msg, OutboundStatus.UNCERTAIN, reason="Worker stopped while this message was being sent.")
    return len(stale)


def due_message_ids(limit: int = 50) -> list[int]:
    return list(OutboundMessage.objects.filter(status=OutboundStatus.PENDING, next_attempt_at__lte=timezone.now())
                .order_by("next_attempt_at").values_list("pk", flat=True)[:limit])


def stats() -> dict:
    by_status = dict(OutboundMessage.objects.values_list("status").annotate(c=Count("id")))
    from ..models import InboundMessage
    last_out = OutboundMessage.objects.exclude(sent_at=None).order_by("-sent_at").first()
    last_in = InboundMessage.objects.order_by("-received_at").first()
    sent_total = sum(by_status.get(s, 0) for s in (OutboundStatus.SENT, OutboundStatus.DELIVERED,
                                                   OutboundStatus.READ))
    return {
        "sent": sent_total,
        "pending": by_status.get(OutboundStatus.PENDING, 0) + by_status.get(OutboundStatus.PROCESSING, 0),
        "failed": by_status.get(OutboundStatus.FAILED, 0),
        "uncertain": by_status.get(OutboundStatus.UNCERTAIN, 0),
        "received": InboundMessage.objects.count(),
        "last_outgoing": last_out,
        "last_incoming": last_in,
    }
