from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.rentals.models import PG, Room, Tenant
from apps.rentals.services import ensure_records_for_month


class Command(BaseCommand):
    help = ("Create a demo PG with rooms and tenants and this month's rent records. "
            "Pass --phone with YOUR OWN number to receive the demo messages yourself.")

    def add_arguments(self, parser):
        parser.add_argument("--phone", help="Your WhatsApp number; creates a consenting demo tenant with it.")
        parser.add_argument("--due-day", type=int, default=5)

    @transaction.atomic
    def handle(self, *args, phone=None, due_day=5, **options):
        pg, _ = PG.objects.get_or_create(name="Demo PG", defaults={"address": "Demo address"})
        rooms = [Room.objects.get_or_create(pg=pg, number=n, defaults={"capacity": 2})[0]
                 for n in ("101", "102", "201")]
        # Placeholder numbers: no consent, so nothing is ever sent to them.
        samples = [("Demo Tenant A", "910000000101", rooms[0]), ("Demo Tenant B", "910000000102", rooms[1])]
        for name, number, room in samples:
            Tenant.objects.get_or_create(phone=number, defaults={
                "name": name, "room": room, "monthly_rent": Decimal("8000"), "due_day": due_day,
                "whatsapp_consent": False})
        if phone:
            tenant, created = Tenant.objects.get_or_create(phone=phone, defaults={
                "name": "Demo (you)", "room": rooms[2], "monthly_rent": Decimal("8500"), "due_day": due_day,
                "whatsapp_consent": True})
            self.stdout.write(f"{'Created' if created else 'Found'} tenant for +{tenant.phone} (consent: "
                              f"{tenant.whatsapp_consent})")
        created = ensure_records_for_month()
        self.stdout.write(self.style.SUCCESS(f"Demo data ready. Rent records created this run: {created}"))
