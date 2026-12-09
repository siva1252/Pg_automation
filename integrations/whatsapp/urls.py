from django.urls import path

from . import views

app_name = "whatsapp_api"

urlpatterns = [
    path("status/", views.connection_status, name="status"),
    path("qr.svg", views.qr_code, name="qr"),
    path("control/", views.connection_control, name="control"),
    path("test-message/", views.test_message, name="test_message"),
    path("send/", views.manual_message, name="send"),
    path("automation/", views.automation, name="automation"),
    path("webhook/waha/", views.waha_webhook_view, name="waha_webhook"),
    path("webhook/meta/", views.meta_webhook, name="meta_webhook"),
]
