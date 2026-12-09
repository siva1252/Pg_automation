from django.contrib import admin

from .models import AutomationSettings, DailyReportLog, MessageTemplate, ReminderStep


@admin.register(AutomationSettings)
class AutomationSettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not AutomationSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MessageTemplate)
class MessageTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "key", "updated_at")
    readonly_fields = ("updated_at",)
    fieldsets = (
        (None, {"fields": ("name", "key", "body", "options"),
                "description": "Placeholders: {tenant_name} {room_number} {pg_name} {rent_amount} {due_date} "
                               "{month} {promised_date} {max_promise_date}. Options: "
                               '[{"id": "PAID", "title": "Already Paid"}, {"id": "MORE_TIME", '
                               '"title": "Need More Time"}]'}),
        ("Future: Meta Cloud API", {"fields": ("meta_template_name", "meta_template_language"),
                                    "classes": ("collapse",)}),
        (None, {"fields": ("updated_at",)}),
    )


@admin.register(ReminderStep)
class ReminderStepAdmin(admin.ModelAdmin):
    list_display = ("name", "trigger", "offset_days", "send_time", "template", "is_active")
    list_filter = ("trigger", "is_active")
    list_editable = ("is_active",)


@admin.register(DailyReportLog)
class DailyReportLogAdmin(admin.ModelAdmin):
    list_display = ("report_date", "sent_at", "recipients")
