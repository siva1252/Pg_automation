"""Reminder options as a WhatsApp poll, what each choice does, the admin's stop switch,
and the daily "please reply" message. No real WAHA or WhatsApp is contacted."""
from datetime import datetime, time, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import timezone

from apps.core.models import AdminNotification
from apps.rentals import services as rent
from apps.rentals.models import RentStatus
from apps.reminders.defaults import PAYMENT_OPTIONS
from apps.reminders.eligibility import DAILY_FOLLOWUP
from apps.reminders.models import AutomationSettings
from apps.reminders.scheduler import dispatch_due_reminders
from integrations.whatsapp.models import InboundStatus, MessageType, OutboundMessage, OutboundStatus
from integrations.whatsapp.providers.base import SendOutcome
from integrations.whatsapp.providers.waha_provider import WahaClient, WahaProvider, split_poll_question
from integrations.whatsapp.services import control
from integrations.whatsapp.services import whatsapp_service as svc
from integrations.whatsapp.services.waha_webhook import handle_event

from .helpers import BaseCase
from .test_waha import WAHA, http_response

IST = ZoneInfo("Asia/Kolkata")


def auto_replies(tenant):
    return list(OutboundMessage.objects.filter(tenant=tenant, message_type=MessageType.AUTO_REPLY)
                .order_by("pk").values_list("context__template", flat=True))


# ---------------------------------------------------------------------- sending the poll
@override_settings(**WAHA)
class PollSendTests(BaseCase):
    def waha(self, *responses):
        client = WahaClient()
        client.check_number = mock.Mock(return_value=(True, "919876543210@c.us"))
        client.http.post = mock.Mock(side_effect=list(responses))
        return WahaProvider(client)

    def test_question_split(self):
        self.assertEqual(split_poll_question("Hi\n\nRent due.\n\nPlease update your payment status:"),
                         ("Hi\n\nRent due.", "Please update your payment status:"))
        self.assertEqual(split_poll_question("Just a note."), ("Just a note.", "Please choose an option:"))

    def test_text_then_poll_and_poll_id_kept(self):
        p = self.waha(http_response(201, {"id": "true_9@c.us_TEXT1"}), http_response(201, {"id": "true_9@c.us_POLL1"}))
        r = p.send_interactive_message("9876543210", "Rent due.\n\nPlease update your payment status:",
                                       PAYMENT_OPTIONS)
        self.assertEqual((r.outcome, r.provider_message_id), (SendOutcome.SENT, "POLL1"))
        text_call, poll_call = p.client.http.post.call_args_list
        self.assertTrue(text_call.args[0].endswith("/api/sendText"))
        self.assertEqual(text_call.kwargs["json"]["text"], "Rent due.")
        self.assertTrue(poll_call.args[0].endswith("/api/sendPoll"))
        self.assertEqual(poll_call.kwargs["json"]["poll"], {
            "name": "Please update your payment status:", "options": ["Already Paid", "Need More Time", "Send a Message"],
            "multipleAnswers": False})

    def test_poll_fails_after_text_sends_numbered_fallback(self):
        p = self.waha(http_response(201, {"id": "TEXT1"}), http_response(400, {"message": "bad poll"}),
                      http_response(201, {"id": "TEXT2"}))
        r = p.send_interactive_message("9876543210", "Rent due.\n\nPlease update your payment status:",
                                       PAYMENT_OPTIONS)
        self.assertEqual(r.outcome, SendOutcome.SENT)   # never retried: the text already went out
        fallback = p.client.http.post.call_args_list[2].kwargs["json"]["text"]
        self.assertIn("1. Already Paid", fallback)
        self.assertIn("2. Need More Time", fallback)
        self.assertIn("3. Send a Message", fallback)

    def test_nothing_sent_if_text_fails(self):
        p = self.waha(http_response(422, {"message": "Session status is not as expected"}))
        r = p.send_interactive_message("9876543210", "Rent due.\nChoose:", PAYMENT_OPTIONS)
        self.assertEqual(r.outcome, SendOutcome.FAILED_RETRYABLE)
        self.assertEqual(p.client.http.post.call_count, 1)


# ---------------------------------------------------------------------- votes coming back
@override_settings(**WAHA)
class PollVoteTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.poll = OutboundMessage.objects.create(
            tenant=self.tenant, rent_record=self.record, to_phone=self.tenant.phone, body="Rent due",
            options=PAYMENT_OPTIONS, message_type=MessageType.REMINDER, provider="waha", provider_message_id="POLL1",
            status=OutboundStatus.SENT, scheduled_for=timezone.now(), next_attempt_at=timezone.now())
        patcher = mock.patch("integrations.whatsapp.tasks.process_inbound_message.delay",
                             side_effect=lambda pk: __import__(
                                 "integrations.whatsapp.services.incoming_message_service",
                                 fromlist=["x"]).handle_inbound(pk))
        patcher.start()
        self.addCleanup(patcher.stop)

    def vote(self, *options, vote_id="false_111@lid_V1", poll_id="true_111@lid_POLL1", event="poll.vote"):
        return handle_event({"event": event, "session": "default", "payload": {
            "vote": {"id": vote_id, "from": "111@lid", "fromMe": False, "selectedOptions": list(options),
                     "timestamp": 1765000000},
            "poll": {"id": poll_id, "from": "me", "fromMe": True}}})

    def test_already_paid_vote(self):
        self.assertIn("stored vote", self.vote("Already Paid"))
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.TENANT_CLAIMS_PAID)   # never Paid
        self.assertEqual(auto_replies(self.tenant), ["claim_ack"])
        self.assertTrue(AdminNotification.objects.filter(link=f"/rent/{self.record.pk}", level="ACTION").exists())

    def test_need_more_time_vote_alerts_admin_and_asks_date(self):
        self.vote("Need More Time")
        self.assertEqual(auto_replies(self.tenant), ["ask_promise_date"])
        self.assertTrue(AdminNotification.objects.filter(title__contains="needs more time").exists())
        self.assertEqual(self.run_inbound(self.days(3).strftime("%d-%m-%Y"), msg_id="IN-date").intent, "DATE")
        self.record.refresh_from_db()
        self.assertEqual((self.record.status, self.record.promised_date), (RentStatus.PAYMENT_PROMISED, self.days(3)))

    def test_changed_vote_is_a_new_reply_and_duplicates_ignored(self):
        self.vote("Need More Time", vote_id="false_111@lid_V1")
        self.assertIn("duplicate", self.vote("Need More Time", vote_id="false_111@lid_V1"))
        self.vote("Already Paid", vote_id="false_111@lid_V2")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.TENANT_CLAIMS_PAID)

    def test_ignored_votes(self):
        self.assertEqual(self.vote(), "ignored: vote removed")
        self.assertEqual(self.vote("Already Paid", poll_id="true_111@lid_OTHER"), "ignored: vote on an unknown poll")
        self.assertEqual(self.vote("Something else"), "ignored: unknown option")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)

    def test_send_a_message_vote_then_any_text_goes_to_admin(self):
        self.vote("Send a Message")
        self.assertEqual(auto_replies(self.tenant), ["ask_message"])
        inbound = self.run_inbound("Water is not coming in room 101", msg_id="IN-msg")
        self.assertEqual((inbound.intent, inbound.processing_status), ("MESSAGE", InboundStatus.PROCESSED))
        self.assertEqual(auto_replies(self.tenant), ["ask_message", "message_ack"])
        note = AdminNotification.objects.get(title="Message from Ravi Kumar")
        self.assertIn("Water is not coming", note.body)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)   # a message never changes the rent

    def test_unreadable_vote_asks_to_type(self):
        self.vote(event="poll.vote.failed")
        self.assertEqual(auto_replies(self.tenant), ["vote_unreadable"])
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)


# ---------------------------------------------------------------------- admin stop switch
class StopSwitchTests(BaseCase):
    def stop(self):
        self.tenant.messages_stopped = True
        self.tenant.save()

    def test_stopped_tenant_gets_no_reply_but_admin_is_alerted(self):
        self.stop()
        inbound = self.run_inbound("1")
        self.assertEqual(inbound.processing_status, InboundStatus.IGNORED)
        self.assertEqual(auto_replies(self.tenant), [])
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.PENDING)
        self.assertTrue(AdminNotification.objects.filter(link=f"/tenants/{self.tenant.pk}").exists())

    def test_queued_reply_is_not_sent_after_stop(self):
        self.run_inbound("2")
        msg = OutboundMessage.objects.get(message_type=MessageType.AUTO_REPLY)
        self.stop()
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)
        self.assertEqual(self.provider.sent, [])

    def test_no_reminders_or_manual_messages(self):
        self.stop()
        with mock.patch("django.utils.timezone.now",
                        return_value=datetime.combine(self.today, time(10, 5), tzinfo=IST)):
            self.assertEqual(dispatch_due_reminders(), 0)
        with self.assertRaises(control.ControlError):
            control.send_manual_message(self.tenant, "hello", None)

    def test_stop_time_recorded(self):
        self.stop()
        self.assertIsNotNone(self.tenant.messages_stopped_at)
        self.tenant.messages_stopped = False
        self.tenant.save()
        self.assertIsNone(self.tenant.messages_stopped_at)


# ---------------------------------------------------------------------- admin says "not received"
class PauseRemindersTests(BaseCase):
    """"Skip this month" / "pause until a date": no reminders before the date, then they restart by themselves."""

    def at(self, day):
        return mock.patch("django.utils.timezone.now", return_value=datetime.combine(day, time(10, 5), tzinfo=IST))

    def test_no_reminder_while_paused(self):
        self.tenant.reminders_paused_until = self.today + timedelta(days=1)
        self.tenant.save()
        with self.at(self.today):
            self.assertEqual(dispatch_due_reminders(), 0)

    def test_reminders_restart_on_the_date(self):
        self.tenant.reminders_paused_until = self.today
        self.tenant.save()
        with self.at(self.today):
            self.assertGreater(dispatch_due_reminders(), 0)

    def test_queued_reminder_skipped_if_paused_later(self):
        with self.at(self.today):
            self.assertGreater(dispatch_due_reminders(), 0)
        msg = OutboundMessage.objects.filter(tenant=self.tenant).exclude(message_type=MessageType.AUTO_REPLY).first()
        self.tenant.reminders_paused_until = self.today + timedelta(days=20)
        self.tenant.save()
        with self.at(self.today):
            self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SKIPPED)
        self.assertEqual(self.provider.sent, [])

    def test_paused_tenant_still_gets_replies_and_manual_messages(self):
        self.tenant.reminders_paused_until = self.today + timedelta(days=5)
        self.tenant.save()
        self.run_inbound("1")
        self.assertTrue(auto_replies(self.tenant))
        control.send_manual_message(self.tenant, "hello", None)


class ClaimRejectedTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user("owner", password="x", is_staff=True)
        self.run_inbound("1")

    def test_tenant_told_payment_not_received(self):
        rent.admin_keep_pending(self.record, self.admin, "Not in bank")
        msg = OutboundMessage.objects.get(context__template="claim_rejected")
        self.assertEqual(msg.message_type, MessageType.MANUAL)
        self.assertIn("not received", msg.body)
        self.assertEqual([o["id"] for o in msg.options], ["PAID", "MORE_TIME", "MESSAGE"])

    def test_not_sent_when_messages_stopped(self):
        self.tenant.messages_stopped = True
        self.tenant.save()
        rent.admin_keep_pending(self.record, self.admin, "Not in bank")
        self.assertFalse(OutboundMessage.objects.filter(context__template="claim_rejected").exists())

    def test_reset_of_a_promise_sends_nothing(self):
        rent.admin_set_promise(self.record, self.admin, self.days(2))
        rent.admin_keep_pending(self.record, self.admin)
        self.assertFalse(OutboundMessage.objects.filter(context__template="claim_rejected").exists())


# ---------------------------------------------------------------------- daily "please reply"
class DailyFollowupTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.clock = datetime.combine(self.today, time(11, 5), tzinfo=IST)
        patcher = mock.patch("django.utils.timezone.now", side_effect=lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.record.status = RentStatus.NO_RESPONSE
        self.record.due_date = self.today - timedelta(days=20)   # no regular reminder step falls on these days
        self.record.save()

    def nudges(self):
        return OutboundMessage.objects.filter(context__kind=DAILY_FOLLOWUP)

    def next_day(self):
        self.clock += timedelta(days=1)

    def test_sent_once_a_day_with_options(self):
        self.assertEqual(dispatch_due_reminders(), 1)
        self.assertEqual(dispatch_due_reminders(), 0)
        msg = self.nudges().get()
        self.assertEqual(svc.process_outbound(msg.pk, self.provider), OutboundStatus.SENT)
        self.assertIn("Please reply", self.provider.sent[0][1])
        self.assertIn("1. Already Paid", self.provider.sent[0][1])
        self.next_day()
        self.assertEqual(dispatch_due_reminders(), 1)

    def test_not_before_the_time(self):
        self.clock = self.clock.replace(hour=10)
        self.assertEqual(dispatch_due_reminders(), 0)

    def test_skipped_if_tenant_wrote_recently(self):
        self.run_inbound("hello?")
        self.assertEqual(dispatch_due_reminders(), 0)

    def test_skipped_if_they_answer_before_it_goes_out(self):
        dispatch_due_reminders()
        self.run_inbound("1")   # "Already Paid" cancels what is still queued for this month
        nudge = self.nudges().get()
        svc.process_outbound(nudge.pk, self.provider)
        nudge.refresh_from_db()
        self.assertEqual(nudge.status, OutboundStatus.CANCELLED)
        self.assertEqual(self.provider.sent, [])

    def test_stops_after_max_days(self):
        cfg = AutomationSettings.load()
        cfg.daily_followup_max_days = 2
        cfg.save()
        for _ in range(4):
            dispatch_due_reminders()
            self.next_day()
        self.assertEqual(self.nudges().count(), 2)

    def test_can_be_turned_off(self):
        cfg = AutomationSettings.load()
        cfg.daily_followup_enabled = False
        cfg.save()
        self.assertEqual(dispatch_due_reminders(), 0)


# ---------------------------------------------------------------------- option 3 by text
class SendAMessageTests(BaseCase):
    def test_typed_3_then_message(self):
        self.assertEqual(self.run_inbound("3").intent, "MESSAGE")
        self.run_inbound("I will be out of town, can I pay on 20th?", msg_id="IN2")
        self.assertEqual(auto_replies(self.tenant), ["ask_message", "message_ack"])
        self.assertTrue(AdminNotification.objects.filter(title__startswith="Message from", level="ACTION").exists())
        # The next free text is back to normal handling (not forwarded again).
        self.run_inbound("hello", msg_id="IN3")
        self.assertEqual(auto_replies(self.tenant)[-1], "invalid_response")

    def test_photo_is_forwarded_too(self):
        self.run_inbound("3")
        self.run_inbound("", msg_id="IN2")
        note = AdminNotification.objects.get(title__startswith="Message from")
        self.assertIn("photo", note.body)

    def test_choosing_an_option_instead_still_works(self):
        self.run_inbound("3")
        self.run_inbound("1", msg_id="IN2")
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.TENANT_CLAIMS_PAID)
        self.assertFalse(AdminNotification.objects.filter(title__startswith="Message from").exists())

    def test_works_without_open_rent(self):
        self.record.delete()
        self.run_inbound("3")
        self.run_inbound("Need a new key", msg_id="IN2")
        self.assertTrue(AdminNotification.objects.filter(title__startswith="Message from").exists())
