import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("pg_rent")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks(["apps.rentals", "apps.reminders", "integrations.whatsapp"])
