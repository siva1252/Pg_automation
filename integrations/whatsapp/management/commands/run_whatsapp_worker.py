import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

WORKERS = {
    "neonize": "integrations.whatsapp.workers.neonize_worker.NeonizeWorker",
    "waha": "integrations.whatsapp.workers.waha_worker.WahaWorker",
}


class Command(BaseCommand):
    help = "Run the long-lived WhatsApp worker (Neonize or WAHA). Run exactly ONE instance."

    def handle(self, *args, **options):
        provider = settings.WHATSAPP_PROVIDER
        if provider not in WORKERS:
            raise CommandError(f"WHATSAPP_PROVIDER is '{provider}'. The worker is only needed for "
                               f"{' / '.join(WORKERS)}; the Meta provider sends from Celery workers.")
        from integrations.whatsapp import bus
        if not bus.is_available():
            raise CommandError(f"Redis is not reachable at {settings.REDIS_URL}.")

        from django.utils.module_loading import import_string
        self.stdout.write(f"Starting the WhatsApp worker for provider '{provider}'")
        sys.exit(import_string(WORKERS[provider])().run())
