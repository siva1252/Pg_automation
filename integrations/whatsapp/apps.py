from django.apps import AppConfig


class WhatsappConfig(AppConfig):
    name = "integrations.whatsapp"
    label = "whatsapp"
    verbose_name = "WhatsApp integration"
    default_auto_field = "django.db.models.BigAutoField"
