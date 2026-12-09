from django.contrib import admin

from .models import ConversationState, InboundMessage, OutboundMessage, WhatsAppConnection


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(WhatsAppConnection)
class WhatsAppConnectionAdmin(ReadOnlyAdmin):
    list_display = ("provider", "status", "desired_state", "phone_number", "last_heartbeat_at")


@admin.register(OutboundMessage)
class OutboundMessageAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "message_type", "tenant", "status", "retry_count", "sent_at")
    list_filter = ("status", "message_type", "provider")
    search_fields = ("to_phone", "tenant__name", "idempotency_key", "provider_message_id")


@admin.register(InboundMessage)
class InboundMessageAdmin(ReadOnlyAdmin):
    list_display = ("received_at", "tenant", "text", "intent", "processing_status")
    list_filter = ("processing_status", "intent")
    search_fields = ("from_phone", "tenant__name", "text")


@admin.register(ConversationState)
class ConversationStateAdmin(admin.ModelAdmin):
    list_display = ("tenant", "state", "rent_record", "expires_at")
