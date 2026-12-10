"""Decides which reminders are due now and queues them (idempotently).

Celery Beat only ticks this every few minutes; *what* is due comes from the
ReminderStep rows configured in the dashboard.
"""
import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from apps.rentals.models import RentRecord, RentStatus
from integrations.whatsapp.models import AUTOMATED_TYPES, InboundMessage, MessageType, OutboundMessage, OutboundStatus
from integrations.whatsapp.services.whatsapp_service import enqueue

from .eligibility import DAILY_FOLLOWUP, STATUSES_FOR_TRIGGER, tenant_block_reason
from .models import AutomationSettings, ReminderStep

logger = logging.getLogger(__name__)


def _fire_at(base_date, step: ReminderStep) -> datetime:
    day = base_date + timedelta(days=step.offset_days)
    return timezone.make_aware(datetime.combine(day, step.send_time))


def _message_type(step: ReminderStep) -> str:
    if step.trigger == ReminderStep.Trigger.PROMISED_DATE:
        return MessageType.PROMISE_REMINDER
    return MessageType.FOLLOW_UP if step.offset_days > 0 else MessageType.REMINDER


def dispatch_due_reminders(now=None) -> int:
    cfg = AutomationSettings.load()
    if not cfg.automation_enabled or cfg.automation_paused:
        return 0
    now = now or timezone.now()
    window = timedelta(hours=settings.WHATSAPP_MAX_BACKLOG_HOURS)
    steps = list(ReminderStep.objects.filter(is_active=True).select_related("template"))

    queued = 0
    open_records = (RentRecord.objects
                    .filter(status__in=[RentStatus.PENDING, RentStatus.NO_RESPONSE, RentStatus.PAYMENT_PROMISED],
                            tenant__is_active=True)
                    .select_related("tenant", "tenant__room", "tenant__room__pg"))
    for record in open_records:
        if tenant_block_reason(record.tenant):
            continue
        for step in steps:
            if record.status not in STATUSES_FOR_TRIGGER[step.trigger]:
                continue
            if step.trigger == ReminderStep.Trigger.PROMISED_DATE:
                if not record.promised_date:
                    continue
                base, key = record.promised_date, f"prm:{record.pk}:{record.promised_date:%Y%m%d}:{step.pk}"
            else:
                base, key = record.due_date, f"rem:{record.pk}:{step.pk}"
            fire_at = _fire_at(base, step)
            # Only within the window: if the system was down for days we don't fire every missed step.
            if not (fire_at <= now <= fire_at + window):
                continue
            _, created = enqueue(
                to_phone=record.tenant.phone, message_type=_message_type(step), tenant=record.tenant,
                rent_record=record, reminder_step=step, idempotency_key=key, scheduled_for=fire_at,
                context={"promised_date": record.promised_date.isoformat() if record.promised_date else None},
            )
            queued += int(created)
    queued += dispatch_daily_followups(cfg, now)
    if queued:
        logger.info("Queued %s reminder(s)", queued)
    return queued


def dispatch_daily_followups(cfg: AutomationSettings, now) -> int:
    """Once a day, ask tenants who still haven't answered (status No Response) to reply.

    Skipped on a day the tenant already gets another reminder for that month, or wrote to us
    in the last 24 hours, and stops after ``daily_followup_max_days`` messages for the month.
    """
    if not cfg.daily_followup_enabled:
        return 0
    today = timezone.localdate(now)
    fire_at = timezone.make_aware(datetime.combine(today, cfg.daily_followup_time))
    if not (fire_at <= now <= fire_at + timedelta(hours=settings.WHATSAPP_MAX_BACKLOG_HOURS)):
        return 0
    day_start = timezone.make_aware(datetime.combine(today, datetime.min.time()))

    queued = 0
    records = (RentRecord.objects.filter(status=RentStatus.NO_RESPONSE, tenant__is_active=True)
               .select_related("tenant"))
    for record in records:
        tenant = record.tenant
        if tenant_block_reason(tenant):
            continue
        key = f"nudge:{record.pk}:{today:%Y%m%d}"
        sent_for_record = OutboundMessage.objects.filter(rent_record=record, message_type__in=AUTOMATED_TYPES)
        if sent_for_record.filter(idempotency_key=key).exists():
            continue
        if sent_for_record.filter(scheduled_for__gte=day_start, scheduled_for__lt=day_start + timedelta(days=1)) \
                .exclude(status=OutboundStatus.CANCELLED).exists():
            continue  # one message a day is enough
        if InboundMessage.objects.filter(tenant=tenant, received_at__gte=now - timedelta(hours=24)).exists():
            continue  # they are talking to us; the admin can see it in Replies
        if cfg.daily_followup_max_days and sent_for_record.filter(
                context__kind=DAILY_FOLLOWUP).count() >= cfg.daily_followup_max_days:
            continue
        _, created = enqueue(
            to_phone=tenant.phone, message_type=MessageType.FOLLOW_UP, tenant=tenant, rent_record=record,
            idempotency_key=key, scheduled_for=fire_at, context={"kind": DAILY_FOLLOWUP},
        )
        queued += int(created)
    return queued
