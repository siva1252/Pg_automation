import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Run the long-lived WhatsApp worker (Neonize). Run exactly ONE instance."

    def handle(self, *args, **options):
        if settings.WHATSAPP_PROVIDER != "neonize":
            raise CommandError(f"WHATSAPP_PROVIDER is '{settings.WHATSAPP_PROVIDER}'. This worker is only "
                               "needed for neonize; the Meta provider sends from Celery workers.")
        from integrations.whatsapp import bus
        if not bus.is_available():
            raise CommandError(f"Redis is not reachable at {settings.REDIS_URL}.")

        from integrations.whatsapp.workers.neonize_worker import NeonizeWorker
        sys.exit(NeonizeWorker().run())
