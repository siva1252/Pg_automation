from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.test import override_settings
from django.utils import timezone

from apps.reminders.models import AutomationSettings, ReminderStep
from apps.reminders.reports import send_daily_report_if_due
from apps.reminders.tasks import mark_no_response
from apps.rentals import services as rent
from apps.rentals.models import RentRecord, RentStatus, RentStatusHistory
from integrations.whatsapp.models import MessageType, OutboundMessage, OutboundStatus
from integrations.whatsapp.services import whatsapp_service as svc

from .helpers import BaseCase


class RentWorkflowTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user("admin", password="x", is_staff=True)

    def test_claim_then_admin_verifies(self):
        self.run_inbound("1")
        rent.admin_mark_paid(self.record, self.admin, "UPI ref 123")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PAID)
        self.assertEqual(self.record.verified_by, self.admin)
        self.assertEqual(self.record.verification_remarks, "UPI ref 123")
        self.assertEqual(list(self.record.history.values_list("to_status", flat=True).order_by("created_at")),
                         [RentStatus.TENANT_CLAIMS_PAID, RentStatus.PAID])

    def test_admin_rejects_claim_and_reminders_resume(self):
        self.run_inbound("1")
        rent.admin_keep_pending(self.record, self.admin, "Not received")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)
        step = ReminderStep.objects.get(name="On due date")
        msg, _ = svc.enqueue(to_phone=self.tenant.phone, message_type=MessageType.REMINDER, tenant=self.tenant,
                             rent_record=self.record, reminder_step=step, idempotency_key="again")
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SENT)

    def test_only_admin_can_mark_paid(self):
        with self.assertRaises(rent.StatusChangeNotAllowed):
            rent._change(self.record, RentStatus.PAID, source=RentStatusHistory.Source.TENANT_WHATSAPP)
        with self.assertRaises(rent.StatusChangeNotAllowed):
            rent._change(self.record, RentStatus.PAID, source=RentStatusHistory.Source.SYSTEM)

    def test_paid_stops_reminders_but_not_next_month(self):
        step = ReminderStep.objects.get(name="7 days overdue")
        this_month, _ = svc.enqueue(to_phone=self.tenant.phone, message_type=MessageType.FOLLOW_UP,
                                    tenant=self.tenant, rent_record=self.record, reminder_step=step,
                                    idempotency_key="this")
        nxt_period = (self.record.period + timedelta(days=32)).replace(day=1)
        next_record = RentRecord.objects.create(tenant=self.tenant, period=nxt_period, amount=Decimal("8500"),
                                                due_date=nxt_period.replace(day=5))
        next_month, _ = svc.enqueue(to_phone=self.tenant.phone, message_type=MessageType.REMINDER,
                                    tenant=self.tenant, rent_record=next_record, reminder_step=step,
                                    idempotency_key="next")
        rent.admin_mark_paid(self.record, self.admin)
        this_month.refresh_from_db()
        next_month.refresh_from_db()
        self.assertEqual(this_month.status, OutboundStatus.CANCELLED)
        self.assertEqual(next_month.status, OutboundStatus.PENDING)
        next_record.refresh_from_db()
        self.assertEqual(next_record.status, RentStatus.PENDING)

    def test_paid_tenant_gets_no_reminders(self):
        from apps.reminders.scheduler import dispatch_due_reminders
        rent.admin_mark_paid(self.record, self.admin)
        now = timezone.make_aware(timezone.datetime.combine(self.today, timezone.datetime.min.time())) \
            + timedelta(hours=10, minutes=5)
        self.assertEqual(dispatch_due_reminders(now), 0)

    def test_promise_followup_after_date_passes(self):
        from apps.reminders.scheduler import dispatch_due_reminders
        self.run_inbound("2", msg_id="A")
        promised = self.days(1)
        self.run_inbound(promised.strftime("%d-%m-%Y"), msg_id="B")
        base = timezone.make_aware(timezone.datetime.combine(promised + timedelta(days=1),
                                                             timezone.datetime.min.time()))
        self.assertEqual(dispatch_due_reminders(base + timedelta(hours=11, minutes=5)), 1)
        msg = OutboundMessage.objects.get(message_type=MessageType.PROMISE_REMINDER)
        # Simulate the clock reaching the scheduled time.
        OutboundMessage.objects.filter(pk=msg.pk).update(scheduled_for=timezone.now(), next_attempt_at=timezone.now())
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SENT)
        self.assertIn("has passed", self.provider.sent[-1][1])

    def test_no_response_marking(self):
        step = ReminderStep.objects.get(name="On due date")
        msg, _ = svc.enqueue(to_phone=self.tenant.phone, message_type=MessageType.REMINDER, tenant=self.tenant,
                             rent_record=self.record, reminder_step=step, idempotency_key="r")
        svc.process_outbound(msg.pk, self.provider)
        self.assertEqual(mark_no_response(), 0)    # too soon
        OutboundMessage.objects.filter(pk=msg.pk).update(sent_at=timezone.now() - timedelta(hours=25))
        self.assertEqual(mark_no_response(), 1)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.NO_RESPONSE)

    def test_monthly_records_idempotent(self):
        nxt = (self.today.replace(day=1) + timedelta(days=32)).replace(day=1)
        self.assertEqual(rent.ensure_records_for_month(nxt), 1)
        self.assertEqual(rent.ensure_records_for_month(nxt), 0)
        rec = RentRecord.objects.get(period=nxt)
        self.assertEqual(rec.due_date.day, 5)

    @override_settings(ADMIN_NOTIFICATION_EMAILS=["admin@example.com"])
    def test_daily_report_sent_once_per_day(self):
        cfg = AutomationSettings.load()
        cfg.daily_report_time = timezone.datetime.min.time()
        cfg.save()
        self.assertTrue(send_daily_report_if_due())
        self.assertFalse(send_daily_report_if_due())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("[PG Rent]", mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].alternatives[0][1], "text/html")

    def test_daily_report_lists_each_tenant_by_situation(self):
        from apps.reminders.reports import build_report_data, render_report
        claimer = self.tenant
        promiser = self.make_tenant("Sita Devi", "9876500001")
        silent = self.make_tenant("Arun Rao", "9876500002")
        period = self.record.period
        RentRecord.objects.filter(pk=self.record.pk).update(status=RentStatus.TENANT_CLAIMS_PAID)
        RentRecord.objects.create(tenant=promiser, period=period, amount=7000, due_date=self.record.due_date,
                                  status=RentStatus.PAYMENT_PROMISED, promised_date=self.today + timedelta(days=3))
        RentRecord.objects.create(tenant=silent, period=period, amount=6000, due_date=self.record.due_date,
                                  status=RentStatus.NO_RESPONSE)
        data = build_report_data()
        by_key = {sec.key: [r.tenant.name for r in sec.rows] for sec in data["sections"]}
        self.assertEqual(by_key["claims"], [claimer.name])
        self.assertEqual(by_key["promised"], ["Sita Devi"])
        self.assertEqual(by_key["no_response"], ["Arun Rao"])
        subject, text, html = render_report()
        self.assertIn("1 to verify", subject)
        self.assertIn("1 promised", subject)
        self.assertIn("1 no response", subject)
        for name in [claimer.name, "Sita Devi", "Arun Rao"]:
            self.assertIn(name, html)
            self.assertIn(name, text)
        self.assertIn(f"/rent/{self.record.pk}", html)
        self.assertIn("Promised in 3 days", html)


class PhoneTests(BaseCase):
    def test_normalisation(self):
        from apps.core.services import normalize_phone
        for raw in ["+91 98765 43210", "09876543210", "9876543210", "919876543210", "0091-9876543210"]:
            self.assertEqual(normalize_phone(raw), "919876543210", raw)
        self.assertEqual(self.tenant.phone, "919876543210")
