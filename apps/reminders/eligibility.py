"""Business rules checked immediately before a message is sent.

Called by the WhatsApp service for every outbound message, so a reminder that
waited in a queue (e.g. while WhatsApp was disconnected) is re-validated against
the *current* rent status and configuration instead of being sent blindly.
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.rentals.models import RentStatus
from integrations.whatsapp.models import AUTOMATED_TYPES, MessageType
from integrations.whatsapp.services.whatsapp_service import Decision

from .models import AutomationSettings, ReminderStep
from .templating import context_for, render

DAILY_FOLLOWUP = "daily_followup"            # OutboundMessage.context["kind"]
DAILY_FOLLOWUP_TEMPLATE = "no_response_nudge"

STATUSES_FOR_TRIGGER = {
    ReminderStep.Trigger.DUE_DATE: {RentStatus.PENDING, RentStatus.NO_RESPONSE},
    ReminderStep.Trigger.PROMISED_DATE: {RentStatus.PAYMENT_PROMISED},
}


def tenant_block_reason(tenant) -> str:
    if tenant is None:
        return "No tenant linked."
    if not tenant.is_active:
        return "Tenant is inactive."
    if tenant.messages_stopped:
        return "Admin stopped WhatsApp messages to this tenant."
    if not tenant.whatsapp_consent:
        return "Tenant has not consented to WhatsApp messages."
    if tenant.excluded_from_reminders:
        return "Tenant is excluded from reminders."
    if not tenant.automation_enabled:
        return "Automation is disabled for this tenant."
    paused = tenant.reminders_paused_until
    if paused and timezone.localdate() < paused:
        return f"Reminders are paused until {paused:%d-%m-%Y}."
    return ""


def prepare_outbound(msg) -> Decision:
    if msg.message_type == MessageType.TEST:
        # Admin-initiated to a chosen number.
        return Decision("send", body=msg.body, options=msg.options)

    if msg.tenant is not None:
        msg.tenant.refresh_from_db()
        if msg.tenant.messages_stopped:
            # The admin's stop switch wins over everything, including replies already queued.
            return Decision("skip", "Admin stopped WhatsApp messages to this tenant.")

    if msg.message_type == MessageType.AUTO_REPLY:
        # Answering the tenant's own message.
        return Decision("send", body=msg.body, options=msg.options)

    if msg.message_type == MessageType.MANUAL:
        tenant = msg.tenant
        if tenant is not None and (not tenant.is_active or not tenant.whatsapp_consent):
            return Decision("skip", "Tenant is inactive or has not consented to WhatsApp messages.")
        return Decision("send", body=msg.body, options=msg.options)

    if msg.message_type not in AUTOMATED_TYPES:
        return Decision("skip", f"Unknown message type {msg.message_type}.")

    cfg = AutomationSettings.load()
    if not cfg.automation_enabled:
        return Decision("skip", "Automation is disabled.")
    if cfg.automation_paused:
        return Decision("hold", "Automation is paused.", hold_until=timezone.now() + timedelta(minutes=5))

    age = timezone.now() - msg.scheduled_for
    if age > timedelta(hours=settings.WHATSAPP_MAX_BACKLOG_HOURS):
        return Decision("skip", f"Too old to send ({age}); a backlog is not sent blindly.")

    reason = tenant_block_reason(msg.tenant)
    if reason:
        return Decision("skip", reason)

    record = msg.rent_record
    if record is None:
        return Decision("skip", "Rent record no longer exists.")
    record.refresh_from_db()
    if record.status == RentStatus.PAID:
        return Decision("skip", "Rent already verified as Paid.")

    if msg.context.get("kind") == DAILY_FOLLOWUP:
        if not cfg.daily_followup_enabled:
            return Decision("skip", "Daily follow-up is turned off.")
        if record.status != RentStatus.NO_RESPONSE:
            return Decision("skip", f"Rent status is now {record.get_status_display()}; tenant has responded.")
        body, options = render(DAILY_FOLLOWUP_TEMPLATE, **context_for(msg.tenant, record))
        return Decision("send", body=body, options=options)

    step = msg.reminder_step
    if step is None or not step.is_active:
        return Decision("skip", "Reminder step was removed or deactivated.")
    if record.status not in STATUSES_FOR_TRIGGER[step.trigger]:
        return Decision("skip", f"Rent status is now {record.get_status_display()}; this reminder no longer applies.")
    if step.trigger == ReminderStep.Trigger.PROMISED_DATE:
        if not record.promised_date or msg.context.get("promised_date") != record.promised_date.isoformat():
            return Decision("skip", "Tenant's promised date has changed.")

    body, options = render(step.template, **context_for(msg.tenant, record))
    return Decision("send", body=body, options=options)
