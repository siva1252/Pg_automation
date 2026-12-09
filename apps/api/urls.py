from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter(trailing_slash=True)
router.register("rooms", views.RoomViewSet, basename="room")
router.register("tenants", views.TenantViewSet, basename="tenant")
router.register("rent", views.RentRecordViewSet, basename="rent")
router.register("templates", views.MessageTemplateViewSet, basename="template")
router.register("reminder-steps", views.ReminderStepViewSet, basename="reminder-step")
router.register("messages/outbound", views.OutboundViewSet, basename="outbound")
router.register("messages/inbound", views.InboundViewSet, basename="inbound")
router.register("notifications", views.NotificationViewSet, basename="notification")

app_name = "api"

urlpatterns = [
    path("auth/csrf/", views.csrf, name="csrf"),
    path("auth/login/", views.login_view, name="login"),
    path("auth/logout/", views.logout_view, name="logout"),
    path("auth/me/", views.me, name="me"),
    path("overview/", views.overview, name="overview"),
    path("pg/", views.pg_details, name="pg"),
    path("nav-counts/", views.nav_counts, name="nav_counts"),
    path("automation-settings/", views.automation_settings, name="automation_settings"),
    path("report/preview/", views.report_preview, name="report_preview"),
    path("report/send/", views.report_send, name="report_send"),
    path("", include(router.urls)),
]
