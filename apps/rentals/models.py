from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.services import normalize_phone


class PG(models.Model):
    """The PG this installation manages. One installation = one PG (see PG.load)."""

    name = models.CharField(max_length=150)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=20, blank=True, help_text="Contact number shown to tenants.")
    upi_id = models.CharField(max_length=100, blank=True, help_text="UPI ID tenants pay to, e.g. owner@upi.")
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "PG"
        verbose_name_plural = "PGs"

    @classmethod
    def load(cls) -> "PG":
        pg = cls.objects.order_by("pk").first()
        return pg or cls.objects.create(name=settings.PG_NAME)

    def __str__(self):
        return self.name


class RoomType(models.TextChoices):
    SINGLE = "SINGLE", "Single"
    DOUBLE = "DOUBLE", "Double"
    HALL = "HALL", "Hall"


# Single and Double have a fixed bed count; a Hall's beds are set by the admin.
FIXED_BEDS = {RoomType.SINGLE: 1, RoomType.DOUBLE: 2}


def type_for_beds(beds: int) -> str:
    return RoomType.SINGLE if beds <= 1 else RoomType.DOUBLE if beds == 2 else RoomType.HALL


class Room(models.Model):
    pg = models.ForeignKey(PG, on_delete=models.CASCADE, related_name="rooms", blank=True)
    number = models.CharField(max_length=20)
    # Left empty, it is worked out from the bed count on save (1 = Single, 2 = Double, more = Hall).
    room_type = models.CharField(max_length=10, choices=RoomType.choices, blank=True)
    capacity = models.PositiveSmallIntegerField(default=1)
    rent_per_bed = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                       help_text="Usual monthly rent for one bed; pre-fills new tenants.")

    floor = models.CharField(max_length=30, blank=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        unique_together = ("pg", "number")
        ordering = ["number"]

    def save(self, *args, **kwargs):
        if not self.pg_id:
            self.pg = PG.load()
        if not self.room_type:
            self.room_type = type_for_beds(self.capacity)
        if self.room_type in FIXED_BEDS:
            self.capacity = FIXED_BEDS[self.room_type]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Room {self.number}"


class Tenant(models.Model):
    name = models.CharField(max_length=150)
    phone = models.CharField(
        max_length=20, unique=True,
        help_text="WhatsApp number. Stored as digits with country code, e.g. 919876543210.",
    )
    email = models.EmailField(blank=True)
    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="tenants")
    monthly_rent = models.DecimalField(max_digits=10, decimal_places=2)
    due_day = models.PositiveSmallIntegerField(default=5, help_text="Day of month the rent is due (1-28).")
    joined_on = models.DateField(default=timezone.localdate)
    is_active = models.BooleanField(default=True)

    # Consent: no automated WhatsApp message is sent without it.
    whatsapp_consent = models.BooleanField(
        default=False, help_text="Tenant agreed to receive rent messages on WhatsApp."
    )
    consent_recorded_at = models.DateTimeField(null=True, blank=True)
    # Per-tenant switches
    automation_enabled = models.BooleanField(default=True, help_text="Allow automated reminders for this tenant.")
    excluded_from_reminders = models.BooleanField(
        default=False, help_text="Hard exclusion, e.g. tenant pays in advance or asked not to be contacted."
    )
    # Admin's stop switch: no reminders AND no automatic replies. Their messages are still saved,
    # and the admin is alerted, so nothing is missed.
    messages_stopped = models.BooleanField(
        default=False, help_text="Stop all WhatsApp messages to this tenant (reminders and automatic replies)."
    )
    messages_stopped_at = models.DateTimeField(null=True, blank=True)
    # Temporary pause: no reminders before this date, then they restart on their own
    # (e.g. "skip this month" = the 1st of next month). Automatic replies still work.
    reminders_paused_until = models.DateField(
        null=True, blank=True, help_text="No reminders before this date; they restart automatically on it."
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        self.phone = normalize_phone(self.phone)
        if self.whatsapp_consent and not self.consent_recorded_at:
            self.consent_recorded_at = timezone.now()
        if not self.whatsapp_consent:
            self.consent_recorded_at = None
        if self.messages_stopped and not self.messages_stopped_at:
            self.messages_stopped_at = timezone.now()
        if not self.messages_stopped:
            self.messages_stopped_at = None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.room})"


class RentStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    NO_RESPONSE = "NO_RESPONSE", "No Response"
    TENANT_CLAIMS_PAID = "TENANT_CLAIMS_PAID", "Tenant Claims Paid"
    PAYMENT_PROMISED = "PAYMENT_PROMISED", "Payment Promised"
    PAID = "PAID", "Paid (verified)"


class PaymentMethod(models.TextChoices):
    UPI = "UPI", "UPI"
    CASH = "CASH", "Cash"
    BANK = "BANK", "Bank transfer"
    CARD = "CARD", "Card"
    OTHER = "OTHER", "Other"


# Statuses where the record is still "open" and the tenant can respond.
OPEN_STATUSES = [
    RentStatus.PENDING, RentStatus.NO_RESPONSE, RentStatus.TENANT_CLAIMS_PAID, RentStatus.PAYMENT_PROMISED,
]


class RentRecord(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="rent_records")
    period = models.DateField(help_text="First day of the month this rent is for.")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    due_date = models.DateField()
    status = models.CharField(max_length=30, choices=RentStatus.choices, default=RentStatus.PENDING, db_index=True)

    promised_date = models.DateField(null=True, blank=True)
    tenant_responded_at = models.DateTimeField(null=True, blank=True)

    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_remarks = models.TextField(blank=True)

    # Filled when the admin records the payment.
    paid_on = models.DateField(null=True, blank=True)
    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices, blank=True)
    payment_reference = models.CharField(max_length=100, blank=True, help_text="UPI / bank reference number.")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("tenant", "period")
        ordering = ["-period", "tenant__name"]

    def __str__(self):
        return f"{self.tenant.name} {self.period:%b %Y} [{self.get_status_display()}]"

    @property
    def is_paid(self):
        return self.status == RentStatus.PAID


class RentStatusHistory(models.Model):
    """Immutable history of every status change of a rent record."""

    class Source(models.TextChoices):
        ADMIN = "ADMIN"
        TENANT_WHATSAPP = "TENANT_WHATSAPP", "Tenant (WhatsApp)"
        SYSTEM = "SYSTEM"

    rent_record = models.ForeignKey(RentRecord, on_delete=models.CASCADE, related_name="history")
    from_status = models.CharField(max_length=30, choices=RentStatus.choices, blank=True)
    to_status = models.CharField(max_length=30, choices=RentStatus.choices)
    source = models.CharField(max_length=20, choices=Source.choices)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    note = models.TextField(blank=True)
    inbound_message = models.ForeignKey(
        "whatsapp.InboundMessage", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Rent status history"
