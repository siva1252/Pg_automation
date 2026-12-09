from django.core.management.base import BaseCommand

from apps.reminders.defaults import load_defaults
from apps.reminders.models import AutomationSettings, MessageTemplate, ReminderStep


class Command(BaseCommand):
    help = "Create default message templates, reminder steps and automation settings (idempotent)."

    def handle(self, *args, **options):
        load_defaults(MessageTemplate, ReminderStep, AutomationSettings)
        self.stdout.write(self.style.SUCCESS(
            f"Templates: {MessageTemplate.objects.count()}, reminder steps: {ReminderStep.objects.count()}"))
