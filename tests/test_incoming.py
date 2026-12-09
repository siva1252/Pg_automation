from datetime import timedelta
from unittest import mock

from django.core import mail
from django.utils import timezone

from apps.core.models import AdminNotification
from apps.reminders.models import ReminderStep
from apps.rentals.models import RentStatus, RentStatusHistory
from integrations.whatsapp.models import (ConversationState, InboundMessage, InboundStatus, MessageType,
                                          OutboundMessage, OutboundStatus)
from integrations.whatsapp.services import message_parser as mp
from integrations.whatsapp.services import whatsapp_service as svc

from .helpers import BaseCase


def replies():
    return list(OutboundMessage.objects.filter(message_type=MessageType.AUTO_REPLY)
                .values_list("context__template", flat=True).order_by("pk"))


class ParserTests(BaseCase):
    def test_paid_variants(self):
        for t in ["1", "Already Paid", "paid", " PAID ", "1. Already Paid", "paid 👍"]:
            self.assertEqual(mp.parse_reply(t).intent, mp.PAID, t)

    def test_more_time_variants(self):
        for t in ["2", "Need More Time", "need more time.", "2) Need more time"]:
            self.assertEqual(mp.parse_reply(t).intent, mp.MORE_TIME, t)

    def test_not_paid_is_not_paid(self):
        for t in ["not paid", "I haven't paid", "12", "paid?? no", "hello"]:
            self.assertEqual(mp.parse_reply(t).intent, mp.UNKNOWN, t)

    def test_button_ids(self):
        self.assertEqual(mp.parse_reply("", "PAID").intent, mp.PAID)
        self.assertEqual(mp.parse_reply("", "MORE_TIME").intent, mp.MORE_TIME)

    def test_dates(self):
        p = mp.parse_reply("15-12-2026")
        self.assertEqual((p.intent, str(p.date)), (mp.DATE, "2026-12-15"))
        self.assertEqual(mp.parse_reply("31-02-2026").date_error, "invalid")
        self.assertEqual(mp.parse_reply("15/12/2026").intent, mp.DATE)


class IncomingTests(BaseCase):
    def test_reply_1_marks_tenant_claims_paid_not_paid(self):
        step = ReminderStep.objects.get(name="3 days overdue")
        pending, _ = svc.enqueue(to_phone=self.tenant.phone, message_type=MessageType.FOLLOW_UP, tenant=self.tenant,
                                 rent_record=self.record, reminder_step=step, idempotency_key="later")
        inbound = self.run_inbound("1")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.TENANT_CLAIMS_PAID)   # never PAID automatically
        self.assertIsNotNone(self.record.tenant_responded_at)
        self.assertEqual(inbound.processing_status, InboundStatus.PROCESSED)
        self.assertEqual(inbound.rent_record, self.record)
        h = RentStatusHistory.objects.get(rent_record=self.record)
        self.assertEqual((h.to_status, h.source, h.inbound_message_id),
                         (RentStatus.TENANT_CLAIMS_PAID, "TENANT_WHATSAPP", inbound.pk))
        self.assertTrue(AdminNotification.objects.filter(level="ACTION").exists())
        self.assertEqual(len(mail.outbox), 1)
        html = mail.outbox[0].alternatives[0][0]
        for part in ["Ravi Kumar", "Room 101", "+919876543210", "Verify payment", f"/rent/{self.record.pk}",
                     "NOT marked Paid", "\u201c1\u201d"]:
            self.assertIn(part, html)
        self.assertEqual(replies(), ["claim_ack"])
        pending.refresh_from_db()
        self.assertEqual(pending.status, OutboundStatus.CANCELLED)   # reminders suppressed until review

    def test_reply_2_then_valid_date(self):
        self.run_inbound("2", msg_id="A")
        self.assertTrue(ConversationState.objects.filter(tenant=self.tenant).exists())
        self.assertEqual(replies(), ["ask_promise_date"])
        promised = self.days(4)
        self.run_inbound(promised.strftime("%d-%m-%Y"), msg_id="B")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PAYMENT_PROMISED)
        self.assertEqual(self.record.promised_date, promised)
        self.assertFalse(ConversationState.objects.exists())
        self.assertEqual(replies(), ["ask_promise_date", "promise_ack"])

    def test_past_or_invalid_or_far_date_rejected(self):
        self.run_inbound("2", msg_id="A")
        for i, text in enumerate([self.days(-1).strftime("%d-%m-%Y"), "31-02-2027", "tomorrow",
                                  self.days(400).strftime("%d-%m-%Y")]):
            self.run_inbound(text, msg_id=f"D{i}")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)
        self.assertIsNone(self.record.promised_date)
        self.assertEqual(replies().count("invalid_date"), 4)
        self.assertTrue(ConversationState.objects.exists())   # still waiting for a valid date

    def test_expired_conversation_needs_option_2_again(self):
        self.run_inbound("2", msg_id="A")
        ConversationState.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        self.run_inbound(self.days(3).strftime("%d-%m-%Y"), msg_id="B")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)
        self.assertEqual(replies()[-1], "invalid_response")

    def test_invalid_response_changes_nothing(self):
        inbound = self.run_inbound("what is my balance?")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)
        self.assertIsNone(self.record.promised_date)
        self.assertEqual(replies(), ["invalid_response"])
        self.assertEqual(inbound.processing_status, InboundStatus.PROCESSED)
        self.assertTrue(InboundMessage.objects.filter(text="what is my balance?").exists())

    def test_repeated_invalid_replies_are_rate_limited(self):
        for i in range(4):
            self.run_inbound(f"hello {i}", msg_id=f"H{i}")
        self.assertEqual(replies(), ["invalid_response"])

    def test_unknown_sender(self):
        inbound = self.run_inbound("1", phone="911112223334")
        self.assertEqual(inbound.processing_status, InboundStatus.UNKNOWN_SENDER)
        self.assertIsNone(inbound.tenant)
        self.assertEqual(replies(), [])
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)

    def test_duplicate_event_processed_once(self):
        first = self.run_inbound("1", msg_id="SAME")
        second = self.run_inbound("1", msg_id="SAME")
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(InboundMessage.objects.count(), 1)
        self.assertEqual(RentStatusHistory.objects.count(), 1)

    def test_reprocessing_same_inbound_is_noop(self):
        from integrations.whatsapp.services.incoming_message_service import handle_inbound
        inbound = self.run_inbound("1")
        handle_inbound(inbound.pk)
        self.assertEqual(OutboundMessage.objects.filter(message_type=MessageType.AUTO_REPLY).count(), 1)

    def test_self_and_group_messages_ignored(self):
        from integrations.whatsapp.services.incoming_message_service import record_incoming
        self.assertIsNone(record_incoming(self.incoming("1", is_from_me=True)))
        self.assertIsNone(record_incoming(self.incoming("1", msg_id="G", is_group=True)))
        self.assertEqual(InboundMessage.objects.count(), 0)

    def test_stop_removes_consent(self):
        self.run_inbound("STOP")
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.whatsapp_consent)
        self.assertEqual(replies(), ["opt_out_ack"])

    def test_paid_with_no_open_record(self):
        self.record.status = RentStatus.PAID
        self.record.save()
        self.run_inbound("1")
        self.assertEqual(replies(), ["no_pending_rent"])

    def test_processing_error_is_saved_as_failed(self):
        with mock.patch("integrations.whatsapp.services.incoming_message_service._process",
                        side_effect=RuntimeError("db down")):
            inbound = self.run_inbound("1")
        self.assertEqual(inbound.processing_status, InboundStatus.FAILED)
        self.assertIn("db down", inbound.processing_note)
