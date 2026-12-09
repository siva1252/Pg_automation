from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.rentals.models import PG, RentRecord, Room, Tenant
from apps.reminders.models import AutomationSettings
from integrations.whatsapp.providers.base import (ConnectionInfo, IncomingMessage, SendOutcome, SendResult,
                                                  WhatsAppProvider)


class FakeProvider(WhatsAppProvider):
    """Records sends instead of talking to WhatsApp. Never sends a real message."""

    name = "neonize"
    dispatch_mode = "worker"

    def __init__(self, outcome=SendOutcome.SENT, error=""):
        self.outcome, self.error = outcome, error
        self.sent: list[tuple[str, str]] = []
        self.raise_exc = None

    def connect(self): ...

    def disconnect(self): ...

    def get_connection_status(self):
        return ConnectionInfo(status="CONNECTED", phone_number="910000000000")

    def send_text_message(self, to_phone, text):
        if self.raise_exc:
            raise self.raise_exc
        self.sent.append((to_phone, text))
        mid = f"MSG{len(self.sent)}" if self.outcome == SendOutcome.SENT else ""
        return SendResult(self.outcome, provider_message_id=mid, error=self.error)

    def process_incoming_message(self, raw_event):
        return raw_event


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   ADMIN_NOTIFICATION_EMAILS=["admin@example.com"], WHATSAPP_PROVIDER="neonize")
class BaseCase(TestCase):
    def setUp(self):
        # Hand-off to the worker goes through Redis; in tests we just record it.
        patcher = mock.patch("integrations.whatsapp.services.whatsapp_service.dispatch")
        self.dispatch = patcher.start()
        self.addCleanup(patcher.stop)

        self.today = timezone.localdate()
        cfg = AutomationSettings.load()
        cfg.automation_enabled, cfg.automation_paused = True, False
        cfg.save()

        self.pg = PG.objects.create(name="Green PG")
        self.room = Room.objects.create(pg=self.pg, number="101", capacity=4)
        self.tenant = self.make_tenant("Ravi Kumar", "9876543210")
        self.record = RentRecord.objects.create(
            tenant=self.tenant, period=self.today.replace(day=1), amount=Decimal("8500"),
            due_date=self.today,
        )
        self.provider = FakeProvider()

    def make_tenant(self, name, phone, **kw):
        defaults = dict(room=self.room, monthly_rent=Decimal("8500"), due_day=5, whatsapp_consent=True)
        defaults.update(kw)
        return Tenant.objects.create(name=name, phone=phone, **defaults)

    def incoming(self, text, phone="919876543210", msg_id="IN1", **kw):
        fields = dict(provider="neonize", provider_message_id=msg_id, from_phone=phone,
                      sender_id=f"{phone}@s.whatsapp.net", text=text, timestamp=timezone.now())
        fields.update(kw)
        return IncomingMessage(**fields)

    def run_inbound(self, text, msg_id="IN1", **kw):
        from integrations.whatsapp.services.incoming_message_service import handle_inbound, record_incoming

        inbound = record_incoming(self.incoming(text, msg_id=msg_id, **kw))
        if inbound is not None:
            handle_inbound(inbound.pk)
            inbound.refresh_from_db()
        return inbound

    def days(self, n):
        return self.today + timedelta(days=n)
