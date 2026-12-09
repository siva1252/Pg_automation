from django.contrib import admin

from .models import PG, RentRecord, RentStatusHistory, Room, Tenant


class RoomInline(admin.TabularInline):
    model = Room
    extra = 1


@admin.register(PG)
class PGAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active")
    inlines = [RoomInline]


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ("number", "pg", "capacity")
    list_filter = ("pg",)


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "room", "monthly_rent", "due_day", "is_active",
                    "whatsapp_consent", "automation_enabled", "excluded_from_reminders")
    list_filter = ("is_active", "whatsapp_consent", "automation_enabled", "room__pg")
    search_fields = ("name", "phone")
    readonly_fields = ("consent_recorded_at", "created_at")


class HistoryInline(admin.TabularInline):
    model = RentStatusHistory
    extra = 0
    can_delete = False
    readonly_fields = ("created_at", "from_status", "to_status", "source", "changed_by", "note")
    fields = readonly_fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(RentRecord)
class RentRecordAdmin(admin.ModelAdmin):
    """Status is read-only here on purpose: use the dashboard review page so every
    change goes through the audited service layer."""

    list_display = ("tenant", "period", "amount", "due_date", "status", "promised_date")
    list_filter = ("status", "period")
    search_fields = ("tenant__name", "tenant__phone")
    readonly_fields = ("status", "promised_date", "tenant_responded_at", "verified_by", "verified_at")
    inlines = [HistoryInline]
