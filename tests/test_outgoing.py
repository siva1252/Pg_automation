from datetime import timedelta

from django.test import override_settings
from django.utils import timezone

from apps.core.models import AdminNotification
from apps.reminders.models import AutomationSettings, ReminderStep
from apps.reminders.scheduler import dispatch_due_reminders
from apps.rentals.models import RentStatus
from integrations.whatsapp.models import MessageType, OutboundMessage, OutboundStatus
from integrations.whatsapp.providers.base import SendOutcome
from integrations.whatsapp.services import whatsapp_service as svc

from .helpers import BaseCase, FakeProvider


class OutgoingTests(BaseCase):
    def _reminder(self, **kw):
        step = ReminderStep.objects.get(name="On due date")
        defaults = dict(to_phone=self.tenant.phone, message_type=MessageType.REMINDER, tenant=self.tenant,
                        rent_record=self.record, reminder_step=step, idempotency_key=f"rem:{self.record.pk}:{step.pk}")
        defaults.update(kw)
        msg, _ = svc.enqueue(**defaults)
        return msg

    def test_send_test_message(self):
        msg, created = svc.enqueue(to_phone="9999911111", message_type=MessageType.TEST, body="hello")
        self.assertTrue(created)
        self.assertEqual(msg.to_phone, "919999911111")
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SENT)
        msg.refresh_from_db()
        self.assertEqual(msg.provider_message_id, "MSG1")
        self.assertIsNotNone(msg.sent_at)
        # Accepted by the server is NOT delivered.
        self.assertIsNone(msg.delivered_at)

    def test_rent_reminder_rendered_from_template_at_send_time(self):
        msg = self._reminder()
        self.record.amount = 9000  # changed after queueing: the message uses the current value
        self.record.save()
        svc.process_outbound(msg.pk, self.provider)
        text = self.provider.sent[0][1]
        self.assertIn("Hi Ravi Kumar", text)
        self.assertIn("Room: 101", text)
        self.assertIn("₹9,000", text)
        self.assertIn(f"Due Date: {self.today:%d-%m-%Y}", text)
        self.assertIn("1. Already Paid", text)
        self.assertIn("2. Need More Time", text)

    def test_manual_message(self):
        msg, _ = svc.enqueue(to_phone=self.tenant.phone, message_type=MessageType.MANUAL, body="Water off at 3pm",
                             tenant=self.tenant)
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SENT)

    def test_manual_message_skipped_without_consent(self):
        self.tenant.whatsapp_consent = False
        self.tenant.save()
        msg, _ = svc.enqueue(to_phone=self.tenant.phone, message_type=MessageType.MANUAL, body="hi",
                             tenant=self.tenant)
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)
        self.assertEqual(self.provider.sent, [])

    @override_settings(WHATSAPP_MAX_RETRIES=2)
    def test_disconnected_provider_retries_then_fails(self):
        provider = FakeProvider(SendOutcome.FAILED_RETRYABLE, "WhatsApp is not connected.")
        msg = self._reminder()
        self.assertEqual(svc.process_outbound(msg.pk, provider), OutboundStatus.PENDING)
        msg.refresh_from_db()
        self.assertEqual(msg.retry_count, 1)
        self.assertGreater(msg.next_attempt_at, timezone.now())
        # Not due yet: a second immediate attempt cannot claim it.
        self.assertIsNone(svc.process_outbound(msg.pk, provider))
        for _ in range(2):
            OutboundMessage.objects.filter(pk=msg.pk).update(next_attempt_at=timezone.now())
            status = svc.process_outbound(msg.pk, provider)
        self.assertEqual(status, OutboundStatus.FAILED)

    def test_permanent_failure(self):
        provider = FakeProvider(SendOutcome.FAILED_PERMANENT, "Number is not registered on WhatsApp.")
        msg, _ = svc.enqueue(to_phone="911234567890", message_type=MessageType.TEST, body="x")
        self.assertEqual(svc.process_outbound(msg.pk, provider), OutboundStatus.FAILED)

    def test_uncertain_result_is_not_retried(self):
        provider = FakeProvider(SendOutcome.UNCERTAIN, "context deadline exceeded")
        msg = self._reminder()
        self.assertEqual(svc.process_outbound(msg.pk, provider), OutboundStatus.UNCERTAIN)
        OutboundMessage.objects.filter(pk=msg.pk).update(next_attempt_at=timezone.now())
        self.assertIsNone(svc.process_outbound(msg.pk, provider))
        self.assertEqual(len(provider.sent), 1)
        self.assertTrue(AdminNotification.objects.filter(title__icontains="needs review").exists())

    def test_provider_exception_is_uncertain(self):
        self.provider.raise_exc = RuntimeError("boom")
        msg = self._reminder()
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.UNCERTAIN)

    def test_same_message_processed_twice_sends_once(self):
        msg = self._reminder()
        svc.process_outbound(msg.pk, self.provider)
        svc.process_outbound(msg.pk, self.provider)
        self.assertEqual(len(self.provider.sent), 1)

    def test_idempotency_key_prevents_duplicate_rows(self):
        a = self._reminder()
        b = self._reminder()
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(OutboundMessage.objects.count(), 1)
        self.dispatch.assert_not_called()  # on_commit never fires inside a TestCase transaction

    def test_receipts_update_status_without_downgrade(self):
        msg, _ = svc.enqueue(to_phone="919999911111", message_type=MessageType.TEST, body="x")
        svc.process_outbound(msg.pk, self.provider)
        svc.apply_status_update(["MSG1"], OutboundStatus.READ, timezone.now())
        svc.apply_status_update(["MSG1"], OutboundStatus.DELIVERED, timezone.now())
        msg.refresh_from_db()
        self.assertEqual(msg.status, OutboundStatus.READ)
        self.assertIsNotNone(msg.delivered_at)

    def test_worker_crash_mid_send_becomes_uncertain(self):
        msg = self._reminder()
        OutboundMessage.objects.filter(pk=msg.pk).update(status=OutboundStatus.PROCESSING,
                                                         processing_started_at=timezone.now())
        self.assertEqual(svc.recover_stale_processing(), 1)
        msg.refresh_from_db()
        self.assertEqual(msg.status, OutboundStatus.UNCERTAIN)

    def test_admin_resend_and_mark_sent(self):
        provider = FakeProvider(SendOutcome.UNCERTAIN, "timeout")
        msg = self._reminder()
        svc.process_outbound(msg.pk, provider)
        msg.refresh_from_db()
        svc.mark_uncertain_as_sent(msg, None)
        msg.refresh_from_db()
        self.assertEqual(msg.status, OutboundStatus.SENT)


class EligibilityTests(BaseCase):
    def _queued_due_reminder(self):
        step = ReminderStep.objects.get(name="On due date")
        msg, _ = svc.enqueue(to_phone=self.tenant.phone, message_type=MessageType.REMINDER, tenant=self.tenant,
                             rent_record=self.record, reminder_step=step, idempotency_key="k1")
        return msg

    def test_paid_record_is_skipped(self):
        msg = self._queued_due_reminder()
        self.record.status = RentStatus.PAID
        self.record.save()
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)
        self.assertEqual(self.provider.sent, [])

    def test_excluded_or_disabled_tenant_is_skipped(self):
        for field, value in (("excluded_from_reminders", True), ("automation_enabled", False),
                             ("is_active", False), ("whatsapp_consent", False)):
            msg = self._queued_due_reminder()
            setattr(self.tenant, field, value)
            self.tenant.save()
            self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED, field)
            msg.delete()
            self.tenant.refresh_from_db()
            setattr(self.tenant, field, not value)
            self.tenant.save()

    def test_paused_automation_holds_then_resumes(self):
        msg = self._queued_due_reminder()
        cfg = AutomationSettings.load()
        cfg.automation_paused = True
        cfg.save()
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.PENDING)
        cfg.automation_paused = False
        cfg.save()
        OutboundMessage.objects.filter(pk=msg.pk).update(next_attempt_at=timezone.now())
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SENT)

    def test_disabled_automation_skips(self):
        msg = self._queued_due_reminder()
        cfg = AutomationSettings.load()
        cfg.automation_enabled = False
        cfg.save()
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)

    @override_settings(WHATSAPP_MAX_BACKLOG_HOURS=12)
    def test_old_backlog_is_not_sent_blindly(self):
        msg = self._queued_due_reminder()
        OutboundMessage.objects.filter(pk=msg.pk).update(scheduled_for=timezone.now() - timedelta(hours=13))
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)

    def test_deactivated_step_is_skipped(self):
        msg = self._queued_due_reminder()
        ReminderStep.objects.filter(pk=msg.reminder_step_id).update(is_active=False)
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)

    def test_claimed_paid_suppresses_due_reminders(self):
        msg = self._queued_due_reminder()
        self.record.status = RentStatus.TENANT_CLAIMS_PAID
        self.record.save()
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)


class SchedulerTests(BaseCase):
    def _at(self, day, hh, mm=1):
        from datetime import datetime, time
        return timezone.make_aware(datetime.combine(day, time(hh, mm)))

    def test_due_day_reminder_queued_once(self):
        now = self._at(self.today, 10, 5)
        self.assertEqual(dispatch_due_reminders(now), 1)
        self.assertEqual(dispatch_due_reminders(now), 0)  # duplicate beat / Celery run
        msg = OutboundMessage.objects.get()
        self.assertEqual(msg.message_type, MessageType.REMINDER)
        self.assertEqual(msg.reminder_step.name, "On due date")

    def test_nothing_before_send_time(self):
        self.assertEqual(dispatch_due_reminders(self._at(self.today, 9, 0)), 0)

    def test_missed_steps_outside_window_are_not_fired(self):
        # 3 days later at 11:05: the "+3 overdue" step is due; the older "on due date" step is long past its window.
        dispatch_due_reminders(self._at(self.days(3), 11, 5))
        names = list(OutboundMessage.objects.values_list("reminder_step__name", flat=True))
        self.assertEqual(names, ["3 days overdue"])
        self.assertEqual(OutboundMessage.objects.get().message_type, MessageType.FOLLOW_UP)

    def test_no_consent_no_reminder(self):
        self.tenant.whatsapp_consent = False
        self.tenant.save()
        self.assertEqual(dispatch_due_reminders(self._at(self.today, 10, 5)), 0)

    def test_paused_or_disabled_creates_nothing(self):
        cfg = AutomationSettings.load()
        cfg.automation_paused = True
        cfg.save()
        self.assertEqual(dispatch_due_reminders(self._at(self.today, 10, 5)), 0)

    def test_promised_date_followups(self):
        self.record.status = RentStatus.PAYMENT_PROMISED
        self.record.promised_date = self.days(2)
        self.record.save()
        self.assertEqual(dispatch_due_reminders(self._at(self.today, 10, 5)), 0)  # due-date steps don't apply
        self.assertEqual(dispatch_due_reminders(self._at(self.days(2), 10, 5)), 1)
        self.assertEqual(dispatch_due_reminders(self._at(self.days(3), 11, 5)), 1)
        types = set(OutboundMessage.objects.values_list("message_type", flat=True))
        self.assertEqual(types, {MessageType.PROMISE_REMINDER})

    def test_changed_promise_skips_old_followup(self):
        self.record.status = RentStatus.PAYMENT_PROMISED
        self.record.promised_date = self.today
        self.record.save()
        dispatch_due_reminders(self._at(self.today, 10, 5))
        msg = OutboundMessage.objects.get()
        self.record.promised_date = self.days(5)
        self.record.save()
        OutboundMessage.objects.filter(pk=msg.pk).update(scheduled_for=timezone.now())
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)
