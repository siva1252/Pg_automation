from datetime import time

from django.db import models


class AutomationSettings(models.Model):
    """Singleton (pk=1). Everything here is editable from the dashboard / admin."""

    automation_enabled = models.BooleanField(
        default=False, help_text="Master switch. Off = no automated messages are created or sent."
    )
    automation_paused = models.BooleanField(
        default=False, help_text="Temporary pause. Queued automated messages wait; they are re-checked on resume."
    )
    no_response_after_hours = models.PositiveIntegerField(
        default=24, help_text="Mark a rent record 'No Response' this long after a reminder is sent without a reply."
    )
    promise_max_days_ahead = models.PositiveIntegerField(
        default=31, help_text="A promised payment date further out than this is rejected."
    )
    conversation_timeout_hours = models.PositiveIntegerField(
        default=48, help_text="How long we wait for a promised date after the tenant replies '2'."
    )
    # Daily "please reply" message for tenants who have not answered a reminder.
    daily_followup_enabled = models.BooleanField(
        default=True, help_text="Every day, remind tenants with status 'No Response' to reply."
    )
    daily_followup_time = models.TimeField(default=time(11, 0))
    daily_followup_max_days = models.PositiveIntegerField(
        default=15, help_text="Stop the daily message after this many days for the same month (0 = no limit). "
                              "Many unanswered messages raise the risk of WhatsApp restricting the number."
    )
    daily_report_enabled = models.BooleanField(default=True)
    daily_report_time = models.TimeField(default=time(9, 0))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = verbose_name_plural = "Automation settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls) -> "AutomationSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return "Automation settings"


class MessageTemplate(models.Model):
    """Message text, editable from the dashboard. Never hardcoded in the provider.

    Placeholders: {tenant_name} {room_number} {pg_name} {rent_amount} {due_date}
    {month} {promised_date} {max_promise_date}
    """

    key = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=120)
    body = models.TextField()
    # Interactive options (rendered as buttons by providers that support them,
    # as a numbered list otherwise). Format: [{"id": "PAID", "title": "Already Paid"}, ...]
    options = models.JSONField(default=list, blank=True)
    # Future Meta Cloud API: messages outside the 24h window need an approved template.
    meta_template_name = models.CharField(max_length=120, blank=True)
    meta_template_language = models.CharField(max_length=10, blank=True, default="en")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return f"{self.name} ({self.key})"


class ReminderStep(models.Model):
    class Trigger(models.TextChoices):
        DUE_DATE = "DUE_DATE", "Relative to rent due date"
        PROMISED_DATE = "PROMISED_DATE", "Relative to tenant's promised date"

    name = models.CharField(max_length=120)
    trigger = models.CharField(max_length=20, choices=Trigger.choices, default=Trigger.DUE_DATE)
    offset_days = models.IntegerField(
        help_text="Days from the trigger date. -3 = three days before, 0 = same day, 2 = two days after."
    )
    send_time = models.TimeField(default=time(10, 0))
    template = models.ForeignKey(MessageTemplate, on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["trigger", "offset_days", "send_time"]

    def __str__(self):
        sign = "+" if self.offset_days >= 0 else ""
        return f"{self.name} ({self.get_trigger_display()} {sign}{self.offset_days}d @ {self.send_time:%H:%M})"


class DailyReportLog(models.Model):
    report_date = models.DateField(unique=True)
    sent_at = models.DateTimeField(auto_now_add=True)
    recipients = models.TextField(blank=True)
