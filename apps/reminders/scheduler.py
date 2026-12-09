"""Decides which reminders are due now and queues them (idempotently).

Celery Beat only ticks this every few minutes; *what* is due comes from the
ReminderStep rows configured in the dashboard.
"""
import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from apps.rentals.models import RentRecord, RentStatus
from integrations.whatsapp.models import MessageType
from integrations.whatsapp.services.whatsapp_service import enqueue

from .eligibility import STATUSES_FOR_TRIGGER, tenant_block_reason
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
    if not steps:
        return 0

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
    if queued:
        logger.info("Queued %s reminder(s)", queued)
    return queued
