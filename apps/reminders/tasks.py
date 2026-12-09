from datetime import timedelta

from celery import shared_task
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.rentals.models import RentRecord, RentStatus
from apps.rentals.services import mark_no_response as _mark_no_response
from integrations.whatsapp.models import AUTOMATED_TYPES, OutboundMessage, OutboundStatus

from . import reports, scheduler
from .models import AutomationSettings


@shared_task
def dispatch_due_reminders():
    return scheduler.dispatch_due_reminders()


@shared_task(autoretry_for=(Exception,), retry_backoff=60, max_retries=3)
def send_daily_report_if_due():
    return reports.send_daily_report_if_due()


@shared_task
def mark_no_response():
    """PENDING records whose reminder went out long enough ago without a reply -> NO_RESPONSE."""
    hours = AutomationSettings.load().no_response_after_hours
    cutoff = timezone.now() - timedelta(hours=hours)
    reminded = OutboundMessage.objects.filter(
        rent_record=OuterRef("pk"), message_type__in=AUTOMATED_TYPES,
        status__in=[OutboundStatus.SENT, OutboundStatus.DELIVERED, OutboundStatus.READ], sent_at__lte=cutoff,
    )
    records = (RentRecord.objects.filter(status=RentStatus.PENDING)
               .filter(Q(tenant_responded_at__isnull=True) | Q(tenant_responded_at__lt=cutoff))
               .filter(Exists(reminded)))
    count = 0
    for record in records:
        _mark_no_response(record)
        count += 1
    return count
