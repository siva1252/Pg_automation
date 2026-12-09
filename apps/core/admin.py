from django.contrib import admin

from .models import AdminNotification, AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "actor_type", "actor", "object_type", "object_id")
    list_filter = ("action", "actor_type")
    search_fields = ("action", "object_id")
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AdminNotification)
class AdminNotificationAdmin(admin.ModelAdmin):
    list_display = ("created_at", "level", "title", "is_read")
    list_filter = ("level", "is_read")
