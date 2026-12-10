"""One full rent month, end to end, on a simulated clock.

Five tenants, every path the product supports:
  Asha   replies "1" (already paid)  -> claim -> admin says "not received" -> overdue reminder -> admin records UPI
  Bala   replies "2" + a date         -> promised -> reminded on the promised date -> pays
  Chitra never replies                -> No response -> due-date reminder -> admin records a promise from a phone call
  Dev    pays cash at the office      -> admin records payment, never messaged again
  Esha   has no WhatsApp consent      -> never messaged, listed in the report for manual follow-up

Uses the real services, scheduler, reply parser, API and email rendering. Only WhatsApp itself is faked.
Run with E2E_VERBOSE=1 to print the story:  E2E_VERBOSE=1 python manage.py test tests.test_e2e_month
"""
import os
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core import mail
from rest_framework.test import APIClient

from apps.rentals import services as rent
from apps.rentals.models import RentRecord, RentStatus
from apps.reminders.models import AutomationSettings
from apps.reminders.reports import build_report_data, render_report
from apps.reminders.scheduler import dispatch_due_reminders
from apps.reminders.tasks import mark_no_response
from integrations.whatsapp.models import OutboundMessage, OutboundStatus
from integrations.whatsapp.services import whatsapp_service as svc

from .helpers import BaseCase

IST = ZoneInfo("Asia/Kolkata")
VERBOSE = bool(os.environ.get("E2E_VERBOSE"))


class FullMonthFlow(BaseCase):
    def setUp(self):
        super().setUp()
        self.clock = datetime(2027, 1, 1, 9, 0, tzinfo=IST)
        patcher = mock.patch("django.utils.timezone.now", side_effect=lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        # The base fixture's tenant isn't part of this story.
        self.record.delete()
        self.tenant.is_active = False
        self.tenant.save()

        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user("owner", password="x", is_staff=True))
        self.t = {n: self.make_tenant(n, p, due_day=5, monthly_rent=rent_amt) for n, p, rent_amt in [
            ("Asha", "9000000001", 8000), ("Bala", "9000000002", 7500), ("Chitra", "9000000003", 9000),
            ("Dev", "9000000004", 8000)]}
        self.t["Esha"] = self.make_tenant("Esha", "9000000005", due_day=5, monthly_rent=7000, whatsapp_consent=False)

    # ------------------------------------------------------------------ helpers
    def at(self, day, hh, mm=0, month=1):
        self.clock = datetime(2027, month, day, hh, mm, tzinfo=IST)
        self.log(f"\n--- {self.clock:%a %d %b %Y, %H:%M} ---")

    def log(self, msg):
        if VERBOSE:
            print(msg)

    def rec(self, name, month=1) -> RentRecord:
        return RentRecord.objects.get(tenant=self.t[name], period__month=month)

    def status(self, name):
        return self.rec(name).status

    def send_queued(self):
        """What the WhatsApp worker does: send everything due."""
        sent = []
        for mid in svc.due_message_ids(limit=100):
            msg = OutboundMessage.objects.get(pk=mid)
            before = len(self.provider.sent)
            result = svc.process_outbound(mid, self.provider)
            msg.refresh_from_db()
            who = msg.tenant.name if msg.tenant else msg.to_phone
            self.log(f"  WhatsApp -> {who:7} [{msg.get_message_type_display()}] {result}"
                     + (f": {msg.failure_reason}" if msg.failure_reason else ""))
            if result == OutboundStatus.SENT:
                # The exact text WhatsApp was asked to deliver (options included).
                text = self.provider.sent[before][1] if len(self.provider.sent) > before else msg.body
                sent.append((who, msg.message_type, text))
        return sent

    def reply(self, name, text, n):
        self.log(f"  {name} replies: {text!r}")
        phone = self.t[name].phone
        inbound = self.run_inbound(text, msg_id=f"{name}-{n}", phone=phone)
        self.log(f"    -> {inbound.processing_note}  (status: {self.rec(name).get_status_display()})")
        return inbound

    def admin(self, name, action, **body):
        r = self.api.post(f"/api/rent/{self.rec(name).pk}/{action}/", body, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.log(f"  Admin {action} for {name}: {r.json()['history'][0]['note']}")
        return r.json()

    # ------------------------------------------------------------------ the month
    def test_full_month(self):
        cfg = AutomationSettings.load()
        self.assertTrue(cfg.automation_enabled)

        # 1 Jan: the month's rent records are created for everyone.
        self.at(1, 9)
        self.assertEqual(rent.ensure_records_for_month(), 5)
        self.assertEqual(rent.ensure_records_for_month(), 0)           # idempotent
        self.assertEqual(dispatch_due_reminders(), 0)                  # nothing due yet
        self.log("  Rent records created for 5 tenants (due 05 Jan).")

        # 3 Jan 10:05: "2 days before" reminder, to consenting tenants only.
        self.at(3, 10, 5)
        self.assertEqual(dispatch_due_reminders(), 4)
        self.assertEqual(dispatch_due_reminders(), 0)                  # never queued twice
        sent = self.send_queued()
        self.assertEqual(sorted(w for w, *_ in sent), ["Asha", "Bala", "Chitra", "Dev"])   # not Esha
        body = next(b for w, _, b in sent if w == "Asha")
        for part in ["Hi Asha", "₹8,000", "05-01-2027", "1. Already Paid", "2. Need More Time"]:
            self.assertIn(part, body)

        # 3 Jan 12:00: replies come in.
        self.at(3, 12)
        mail.outbox.clear()
        self.reply("Asha", "1", 1)
        self.assertEqual(self.status("Asha"), RentStatus.TENANT_CLAIMS_PAID)      # NOT paid
        self.assertEqual(len(mail.outbox), 1)                                     # owner alerted
        self.assertIn("please verify", mail.outbox[0].subject)
        self.reply("Bala", "2", 1)
        self.assertEqual(self.status("Bala"), RentStatus.PENDING)                 # waiting for the date
        self.reply("Bala", "40-01-2027", 2)                                       # nonsense date
        self.assertEqual(self.status("Bala"), RentStatus.PENDING)
        self.reply("Bala", "10-01-2027", 3)
        self.assertEqual(self.status("Bala"), RentStatus.PAYMENT_PROMISED)
        self.assertEqual(str(self.rec("Bala").promised_date), "2027-01-10")
        acks = [m for w, m, b in self.send_queued()]
        self.assertTrue(acks and all(m == "AUTO_REPLY" for m in acks))           # every reply is answered

        # 4 Jan: Dev pays cash at the office.
        self.at(4, 11)
        self.admin("Dev", "record-payment", method="CASH", paid_on="2027-01-04")
        self.assertEqual(self.status("Dev"), RentStatus.PAID)

        # 4 Jan 11:00: 24h after the reminder, Chitra still silent -> No response.
        self.assertEqual(mark_no_response(), 1)
        self.assertEqual(self.status("Chitra"), RentStatus.NO_RESPONSE)
        self.log("  Chitra marked No response (24h without a reply).")

        # 5 Jan 10:05: due-date reminder only for those still unpaid with no answer.
        self.at(5, 10, 5)
        dispatch_due_reminders()
        sent = self.send_queued()
        self.assertEqual([w for w, *_ in sent], ["Chitra"])   # Asha claimed, Bala promised, Dev paid, Esha no consent

        # 5 Jan: the owner's daily report.
        data = build_report_data()
        groups = {s.key: [r.tenant.name for r in s.rows] for s in data["sections"]}
        self.log(f"  Daily report: {groups}")
        self.assertEqual(groups, {"claims": ["Asha"], "promised": ["Bala"], "no_response": ["Chitra"],
                                  "pending": ["Esha"], "paid": ["Dev"]})
        self.assertEqual([t.name for t in data["no_consent"]], ["Esha"])
        subject, _, html = render_report()
        self.log(f"  Report subject: {subject}")
        self.assertIn("1 to verify", subject)

        # 6 Jan: owner checks the bank. Asha's money is not there.
        self.at(6, 10)
        self.admin("Asha", "keep-pending", remarks="Not in bank yet")
        self.assertEqual(self.status("Asha"), RentStatus.PENDING)
        sent = self.send_queued()   # Asha is told the money hasn't arrived, with the options again
        self.assertEqual([(w, m) for w, m, _ in sent], [("Asha", "MANUAL")])

        # 8 Jan 11:05: "3 days overdue" follow-up to the unpaid ones.
        self.at(8, 11, 5)
        dispatch_due_reminders()
        sent = self.send_queued()
        self.assertEqual(sorted(w for w, *_ in sent), ["Asha", "Chitra"])
        self.assertTrue(all(m == "FOLLOW_UP" for _, m, _ in sent))

        # 8 Jan 18:00: Asha's UPI arrives; owner records it with the reference.
        self.at(8, 18)
        r = self.admin("Asha", "record-payment", method="UPI", reference="412345678901", paid_on="2027-01-08")
        self.assertEqual((r["status"], r["payment_method"]), ("PAID", "UPI"))

        # 10 Jan 10:05: Bala's promised date -> one promise reminder, no normal reminders.
        self.at(10, 10, 5)
        dispatch_due_reminders()
        sent = self.send_queued()
        self.assertEqual([(w, m) for w, m, _ in sent], [("Bala", "PROMISE_REMINDER")])
        self.at(10, 16)
        self.admin("Bala", "record-payment", method="BANK", paid_on="2027-01-10")

        # 11 Jan: Chitra calls the owner and promises the 15th.
        self.at(11, 9)
        self.admin("Chitra", "set-promise", promised_date="2027-01-15", remarks="Called, salary late")
        self.assertEqual(self.status("Chitra"), RentStatus.PAYMENT_PROMISED)
        self.at(11, 11, 5)
        dispatch_due_reminders()
        self.assertEqual(self.send_queued(), [])                 # 7-days-overdue skipped: she has a promise

        # 15 Jan: promise reminder to Chitra.
        self.at(15, 10, 5)
        dispatch_due_reminders()
        self.assertEqual([w for w, *_ in self.send_queued()], ["Chitra"])

        # Tenant profile numbers for Asha.
        tid = self.t["Asha"].pk
        summary = self.api.get(f"/api/tenants/{tid}/summary/").json()
        self.assertEqual((summary["months_paid"], summary["outstanding"], summary["on_time_rate"]), (1, 0, 0))
        activity = [a["to_status"] for a in self.api.get(f"/api/tenants/{tid}/activity/").json() if a["kind"] == "status"]
        self.assertEqual(activity, ["PAID", "PENDING", "TENANT_CLAIMS_PAID"])
        chat = self.api.get(f"/api/tenants/{tid}/conversation/").json()
        self.assertEqual([c["direction"] for c in chat][:3], ["out", "in", "out"])  # reminder, "1", acknowledgement
        self.log(f"  Asha's profile: {summary['months_paid']} month paid, outstanding {summary['outstanding']}, "
                 f"history {activity}")

        # Esha was never messaged at all.
        self.assertFalse(OutboundMessage.objects.filter(tenant=self.t["Esha"]).exists())

        # 1 Feb: new month, January untouched.
        self.at(1, 9, month=2)
        self.assertEqual(rent.ensure_records_for_month(), 5)
        self.assertEqual(self.rec("Asha", month=2).status, RentStatus.PENDING)
        self.assertEqual(self.rec("Asha").status, RentStatus.PAID)
        counts = self.api.get("/api/rent/counts/", {"month": "2027-01"}).json()
        self.log(f"  January final: {counts}")
        self.assertEqual(counts, {"PAID": 3, "PAYMENT_PROMISED": 1, "PENDING": 1, "ALL": 5})
