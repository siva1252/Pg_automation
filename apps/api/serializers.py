from django.utils import timezone
from rest_framework import serializers

from apps.core.models import AdminNotification
from apps.core.services import normalize_phone
from apps.rentals.models import FIXED_BEDS, PG, PaymentMethod, RentRecord, RentStatusHistory, Room, RoomType, Tenant, type_for_beds
from apps.reminders.models import AutomationSettings, MessageTemplate, ReminderStep
from integrations.whatsapp.models import InboundMessage, OutboundMessage


class PGSerializer(serializers.ModelSerializer):
    class Meta:
        model = PG
        fields = ["id", "name", "address", "phone", "upi_id"]


class RoomSerializer(serializers.ModelSerializer):
    occupants = serializers.IntegerField(read_only=True)
    room_type_label = serializers.CharField(source="get_room_type_display", read_only=True)
    tenants = serializers.SerializerMethodField()

    class Meta:
        model = Room
        fields = ["id", "number", "room_type", "room_type_label", "floor", "capacity", "rent_per_bed", "notes",
                  "occupants", "tenants"]

    def get_tenants(self, obj):
        return [{"id": t.id, "name": t.name} for t in obj.tenants.all() if t.is_active]

    def validate_number(self, value):
        qs = Room.objects.filter(number__iexact=value.strip())
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A room with this number already exists.")
        return value.strip()

    def validate_rent_per_bed(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError("Rent can't be negative.")
        return value

    def validate(self, attrs):
        beds = attrs.get("capacity", getattr(self.instance, "capacity", 1))
        room_type = attrs.get("room_type") or getattr(self.instance, "room_type", "") or type_for_beds(beds)
        capacity = FIXED_BEDS.get(room_type) or beds
        field = "capacity" if room_type == RoomType.HALL else "room_type"
        if room_type == RoomType.HALL and capacity < 2:
            raise serializers.ValidationError({"capacity": "A hall needs at least 2 beds."})
        living = self.instance.tenants.filter(is_active=True).count() if self.instance else 0
        if capacity < living:
            raise serializers.ValidationError(
                {field: f"{living} tenants live in this room, more than {capacity} bed(s). Move someone first."})
        attrs["room_type"], attrs["capacity"] = room_type, capacity
        return attrs


class TenantSerializer(serializers.ModelSerializer):
    room_label = serializers.SerializerMethodField()
    current_record = serializers.IntegerField(read_only=True, default=None)
    current_status = serializers.CharField(read_only=True, default=None)

    class Meta:
        model = Tenant
        fields = ["id", "name", "phone", "email", "room", "room_label", "monthly_rent", "due_day", "joined_on",
                  "is_active", "whatsapp_consent", "consent_recorded_at", "automation_enabled",
                  "excluded_from_reminders", "messages_stopped", "messages_stopped_at", "reminders_paused_until",
                  "created_at",
                  "current_record", "current_status"]
        read_only_fields = ["consent_recorded_at", "messages_stopped_at", "created_at"]

    def get_room_label(self, obj):
        return f"Room {obj.room.number}"

    def validate_reminders_paused_until(self, value):
        if value and value <= timezone.localdate():
            raise serializers.ValidationError("Pick a date after today.")
        return value

    def validate_phone(self, value):
        phone = normalize_phone(value)
        if len(phone) < 11 or len(phone) > 15:
            raise serializers.ValidationError("Enter a valid mobile number (10 digits, or with country code).")
        qs = Tenant.objects.filter(phone=phone)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("Another tenant already uses this number.")
        return phone

    def validate_room(self, room):
        moving_in = not self.instance or self.instance.room_id != room.pk or not self.instance.is_active
        if moving_in and room.tenants.filter(is_active=True).exclude(pk=getattr(self.instance, "pk", None)).count() >= room.capacity:
            raise serializers.ValidationError(f"Room {room.number} is full ({room.capacity} bed{'s' if room.capacity != 1 else ''}).")
        return room

    def validate_due_day(self, value):
        if not 1 <= value <= 28:
            raise serializers.ValidationError("Due day must be between 1 and 28.")
        return value


class TenantMiniSerializer(serializers.ModelSerializer):
    room_label = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = ["id", "name", "phone", "room_label", "whatsapp_consent", "is_active"]

    def get_room_label(self, obj):
        return f"Room {obj.room.number}"


class HistorySerializer(serializers.ModelSerializer):
    changed_by = serializers.StringRelatedField()
    reply_text = serializers.CharField(source="inbound_message.text", default="", read_only=True)

    class Meta:
        model = RentStatusHistory
        fields = ["id", "from_status", "to_status", "source", "changed_by", "note", "reply_text", "created_at"]


class OutboundSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", default="", read_only=True)
    type_label = serializers.CharField(source="get_message_type_display", read_only=True)

    class Meta:
        model = OutboundMessage
        fields = ["id", "tenant", "tenant_name", "rent_record", "to_phone", "body", "message_type", "type_label",
                  "status", "scheduled_for", "sent_at", "delivered_at", "read_at", "failure_reason",
                  "retry_count", "created_at"]


class InboundSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", default="", read_only=True)

    class Meta:
        model = InboundMessage
        fields = ["id", "tenant", "tenant_name", "rent_record", "from_phone", "sender_id", "push_name", "text",
                  "intent", "processing_status", "processing_note", "received_at"]


class RentRecordSerializer(serializers.ModelSerializer):
    tenant = TenantMiniSerializer(read_only=True)
    verified_by = serializers.StringRelatedField()

    class Meta:
        model = RentRecord
        fields = ["id", "tenant", "period", "amount", "due_date", "status", "promised_date",
                  "tenant_responded_at", "verified_by", "verified_at", "verification_remarks",
                  "paid_on", "payment_method", "payment_reference", "updated_at"]
        read_only_fields = ["period", "status", "promised_date", "tenant_responded_at", "verified_by",
                            "verified_at", "verification_remarks", "paid_on", "payment_method",
                            "payment_reference", "updated_at"]


class RentRecordDetailSerializer(RentRecordSerializer):
    history = HistorySerializer(many=True, read_only=True)
    inbound = serializers.SerializerMethodField()
    outbound = serializers.SerializerMethodField()

    class Meta(RentRecordSerializer.Meta):
        fields = RentRecordSerializer.Meta.fields + ["history", "inbound", "outbound"]

    def get_inbound(self, obj):
        return InboundSerializer(obj.inbound_messages.all()[:50], many=True).data

    def get_outbound(self, obj):
        return OutboundSerializer(obj.outbound_messages.all()[:50], many=True).data


class RentActionSerializer(serializers.Serializer):
    remarks = serializers.CharField(required=False, allow_blank=True, default="")


class RecordPaymentSerializer(serializers.Serializer):
    paid_on = serializers.DateField(required=False)
    method = serializers.ChoiceField(choices=PaymentMethod.choices, required=False, allow_blank=True, default="")
    reference = serializers.CharField(required=False, allow_blank=True, default="", max_length=100)
    remarks = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_paid_on(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("The payment date can't be in the future.")
        return value


class PromiseSerializer(serializers.Serializer):
    promised_date = serializers.DateField()
    remarks = serializers.CharField(required=False, allow_blank=True, default="")


class MessageTextSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=2000)


class MessageTemplateSerializer(serializers.ModelSerializer):
    is_system = serializers.SerializerMethodField()

    class Meta:
        model = MessageTemplate
        fields = ["id", "key", "name", "body", "options", "meta_template_name", "meta_template_language",
                  "is_system", "updated_at"]

    def get_is_system(self, obj):
        from apps.reminders.defaults import TEMPLATES
        return obj.key in {t[0] for t in TEMPLATES}

    def validate_options(self, value):
        if not isinstance(value, list) or any(not isinstance(o, dict) or not o.get("id") or not o.get("title")
                                              for o in value):
            raise serializers.ValidationError('Options must be a list like [{"id": "PAID", "title": "Already Paid"}].')
        return value

    def validate_key(self, value):
        if self.instance and self.instance.key != value and self.get_is_system(self.instance):
            raise serializers.ValidationError("System template keys can't be renamed.")
        return value


class ReminderStepSerializer(serializers.ModelSerializer):
    template_name = serializers.CharField(source="template.name", read_only=True)

    class Meta:
        model = ReminderStep
        fields = ["id", "name", "trigger", "offset_days", "send_time", "template", "template_name", "is_active"]


class AutomationSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = AutomationSettings
        fields = ["automation_enabled", "automation_paused", "no_response_after_hours", "promise_max_days_ahead",
                  "conversation_timeout_hours", "daily_followup_enabled", "daily_followup_time",
                  "daily_followup_max_days", "daily_report_enabled", "daily_report_time", "updated_at"]
        read_only_fields = ["automation_enabled", "automation_paused", "updated_at"]


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdminNotification
        fields = ["id", "created_at", "level", "title", "body", "link", "is_read"]
