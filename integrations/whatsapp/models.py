from django.conf import settings
from django.db import models


class ConnectionStatus(models.TextChoices):
    DISCONNECTED = "DISCONNECTED", "Disconnected"
    CONNECTING = "CONNECTING", "Connecting"
    AWAITING_QR = "AWAITING_QR", "Waiting for QR scan"
    CONNECTED = "CONNECTED", "Connected"
    LOGGED_OUT = "LOGGED_OUT", "Logged out (re-pair needed)"
    CONFLICT = "CONFLICT", "Session in use elsewhere"
    BANNED = "BANNED", "Temporarily banned by WhatsApp"
    ERROR = "ERROR", "Error"
    WORKER_OFFLINE = "WORKER_OFFLINE", "Worker not running"


class WhatsAppConnection(models.Model):
    """Singleton (pk=1) written by the WhatsApp worker, read by the dashboard."""

    provider = models.CharField(max_length=20, default="neonize")
    status = models.CharField(max_length=20, choices=ConnectionStatus.choices, default=ConnectionStatus.DISCONNECTED)
    # What the admin asked for. The worker reconnects automatically only when this is CONNECTED.
    desired_state = models.CharField(max_length=20, default="DISCONNECTED")
    phone_number = models.CharField(max_length=20, blank=True)
    push_name = models.CharField(max_length=120, blank=True)
    has_session = models.BooleanField(default=False)
    last_connected_at = models.DateTimeField(null=True, blank=True)
    last_disconnected_at = models.DateTimeField(null=True, blank=True)
    last_heartbeat_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    ban_expires_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls) -> "WhatsAppConnection":
        obj, _ = cls.objects.get_or_create(pk=1, defaults={"provider": settings.WHATSAPP_PROVIDER})
        return obj

    def __str__(self):
        return f"WhatsApp ({self.provider}): {self.get_status_display()}"


class MessageType(models.TextChoices):
    REMINDER = "REMINDER", "Rent reminder"
    FOLLOW_UP = "FOLLOW_UP", "Follow-up reminder"
    PROMISE_REMINDER = "PROMISE_REMINDER", "Promised-date reminder"
    AUTO_REPLY = "AUTO_REPLY", "Automatic reply"
    MANUAL = "MANUAL", "Manual admin message"
    TEST = "TEST", "Test message"


AUTOMATED_TYPES = {MessageType.REMINDER, MessageType.FOLLOW_UP, MessageType.PROMISE_REMINDER}


class OutboundStatus(models.TextChoices):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SENT = "SENT", "Sent (accepted by WhatsApp server)"
    DELIVERED = "DELIVERED", "Delivered (receipt received)"
    READ = "READ", "Read (receipt received)"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN", "Uncertain (needs review)"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"


class OutboundMessage(models.Model):
    tenant = models.ForeignKey("rentals.Tenant", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="outbound_messages")
    rent_record = models.ForeignKey("rentals.RentRecord", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="outbound_messages")
    reminder_step = models.ForeignKey("reminders.ReminderStep", null=True, blank=True, on_delete=models.SET_NULL)
    to_phone = models.CharField(max_length=20)
    body = models.TextField(blank=True)
    options = models.JSONField(default=list, blank=True)
    # What the message was created for (e.g. the promised date it follows up on).
    context = models.JSONField(default=dict, blank=True)
    message_type = models.CharField(max_length=20, choices=MessageType.choices)
    provider = models.CharField(max_length=20)
    provider_message_id = models.CharField(max_length=128, blank=True, db_index=True)
    # Unique per logical send, e.g. "rem:12:3". A duplicate Celery run cannot create a second row.
    idempotency_key = models.CharField(max_length=160, unique=True, null=True, blank=True)

    status = models.CharField(max_length=12, choices=OutboundStatus.choices, default=OutboundStatus.PENDING,
                              db_index=True)
    scheduled_for = models.DateTimeField(db_index=True)
    next_attempt_at = models.DateTimeField(db_index=True)
    processing_started_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    provider_response = models.JSONField(default=dict, blank=True)
    failure_reason = models.TextField(blank=True)
    retry_count = models.PositiveSmallIntegerField(default=0)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "next_attempt_at"])]

    def __str__(self):
        return f"{self.get_message_type_display()} -> ***{self.to_phone[-4:]} [{self.status}]"

    @property
    def is_automated(self):
        return self.message_type in AUTOMATED_TYPES


class InboundStatus(models.TextChoices):
    NEW = "NEW"
    PROCESSED = "PROCESSED"
    UNKNOWN_SENDER = "UNKNOWN_SENDER", "Unknown sender"
    IGNORED = "IGNORED"
    FAILED = "FAILED"


class InboundMessage(models.Model):
    provider = models.CharField(max_length=20)
    provider_message_id = models.CharField(max_length=128)
    from_phone = models.CharField(max_length=20, blank=True)
    sender_id = models.CharField(max_length=80, blank=True, help_text="Raw sender id (JID / LID).")
    push_name = models.CharField(max_length=120, blank=True)
    text = models.TextField(blank=True)
    button_reply_id = models.CharField(max_length=60, blank=True)
    tenant = models.ForeignKey("rentals.Tenant", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="inbound_messages")
    rent_record = models.ForeignKey("rentals.RentRecord", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="inbound_messages")
    received_at = models.DateTimeField()
    processing_status = models.CharField(max_length=20, choices=InboundStatus.choices, default=InboundStatus.NEW,
                                         db_index=True)
    intent = models.CharField(max_length=30, blank=True)
    processing_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "provider_message_id"], name="uniq_inbound_provider_msg"),
        ]

    def __str__(self):
        return f"from ***{self.from_phone[-4:]}: {self.text[:40]}"


class ConversationState(models.Model):
    """Short-lived state for multi-step replies (waiting for a promised date, or for a message to the admin)."""

    class State(models.TextChoices):
        AWAITING_PROMISE_DATE = "AWAITING_PROMISE_DATE"
        AWAITING_MESSAGE = "AWAITING_MESSAGE"

    tenant = models.OneToOneField("rentals.Tenant", on_delete=models.CASCADE, related_name="conversation")
    state = models.CharField(max_length=30, choices=State.choices)
    rent_record = models.ForeignKey("rentals.RentRecord", on_delete=models.CASCADE, null=True, blank=True)
    expires_at = models.DateTimeField()
    updated_at = models.DateTimeField(auto_now=True)
