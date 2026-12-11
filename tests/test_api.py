from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import AuditLog
from apps.rentals.models import PG, RentRecord, RentStatus, Room, Tenant  # noqa: F401
from apps.reminders.models import MessageTemplate, ReminderStep
from integrations.whatsapp.models import ConnectionStatus, MessageType, OutboundMessage, OutboundStatus, WhatsAppConnection
from integrations.whatsapp.services.whatsapp_service import enqueue

from .helpers import BaseCase


class ApiCase(BaseCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user("admin", password="pw-Strong-123", is_staff=True)
        self.api = APIClient()
        self.api.force_authenticate(self.admin)


class AuthTests(ApiCase):
    def test_login_flow_with_csrf(self):
        c = APIClient(enforce_csrf_checks=True)
        self.assertEqual(c.get("/api/auth/me/").status_code, 401)
        c.get("/api/auth/csrf/")
        token = c.cookies["csrftoken"].value
        r = c.post("/api/auth/login/", {"username": "admin", "password": "pw-Strong-123"}, format="json",
                   HTTP_X_CSRFTOKEN=token)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(c.get("/api/auth/me/").json()["username"], "admin")

    def test_bad_password_and_non_staff_rejected(self):
        User.objects.create_user("tenant", password="pw-Strong-123")
        c = APIClient()
        self.assertEqual(c.post("/api/auth/login/", {"username": "admin", "password": "x"}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/auth/login/", {"username": "tenant", "password": "pw-Strong-123"},
                                format="json").status_code, 400)

    def test_everything_requires_admin(self):
        anon = APIClient()
        for url in ["/api/overview/", "/api/tenants/", "/api/rent/", "/api/templates/", "/api/reminder-steps/",
                    "/api/messages/outbound/", "/api/whatsapp/status/", "/api/whatsapp/qr.svg",
                    "/api/automation-settings/"]:
            self.assertIn(anon.get(url).status_code, (401, 403), url)
        user = APIClient()
        user.force_authenticate(User.objects.create_user("u2", password="x"))
        self.assertEqual(user.get("/api/tenants/").status_code, 403)

    def test_spa_served_for_client_routes(self):
        for path in ["/", "/rent/12", "/tenants", "/settings"]:
            r = self.client.get(path)
            self.assertIn(r.status_code, (200, 503), path)   # 503 = frontend not built yet


class TenantApiTests(ApiCase):
    def test_create_normalises_phone_and_creates_rent_record(self):
        r = self.api.post("/api/tenants/", {"name": "Asha", "phone": "+91 99887 76655", "room": self.room.pk,
                                            "monthly_rent": "7000", "due_day": 3, "whatsapp_consent": True},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        t = Tenant.objects.get(name="Asha")
        self.assertEqual(t.phone, "919988776655")
        self.assertIsNotNone(t.consent_recorded_at)
        self.assertTrue(RentRecord.objects.filter(tenant=t).exists())
        self.assertTrue(AuditLog.objects.filter(action="tenant.created").exists())

    def test_duplicate_and_invalid_phone(self):
        body = {"name": "X", "room": self.room.pk, "monthly_rent": "1", "due_day": 5}
        self.assertEqual(self.api.post("/api/tenants/", {**body, "phone": "09876543210"}, format="json").status_code, 400)
        self.assertEqual(self.api.post("/api/tenants/", {**body, "phone": "123"}, format="json").status_code, 400)
        self.assertEqual(self.api.post("/api/tenants/", {**body, "phone": "9111111111", "due_day": 31},
                                       format="json").status_code, 400)

    def test_deactivate_keeps_history(self):
        self.assertEqual(self.api.patch(f"/api/tenants/{self.tenant.pk}/", {"is_active": False}, format="json").status_code, 200)
        self.assertTrue(RentRecord.objects.filter(tenant=self.tenant).exists())

    def test_only_superuser_can_delete(self):
        r = self.api.delete(f"/api/tenants/{self.tenant.pk}/")
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Tenant.objects.filter(pk=self.tenant.pk).exists())

    def test_superuser_delete_removes_rent_but_keeps_message_log(self):
        msg = OutboundMessage.objects.create(tenant=self.tenant, to_phone=self.tenant.phone, body="hi",
                                             message_type=MessageType.MANUAL, scheduled_for=timezone.now(),
                                             next_attempt_at=timezone.now())
        self.admin.is_superuser = True
        self.admin.save()
        r = self.api.delete(f"/api/tenants/{self.tenant.pk}/")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(Tenant.objects.filter(pk=self.tenant.pk).exists())
        self.assertFalse(RentRecord.objects.filter(pk=self.record.pk).exists())
        msg.refresh_from_db()
        self.assertIsNone(msg.tenant_id)
        self.assertTrue(AuditLog.objects.filter(action="tenant.deleted", details__name="Ravi Kumar").exists())

    def test_pause_date_must_be_in_the_future(self):
        url = f"/api/tenants/{self.tenant.pk}/"
        today = timezone.localdate()
        self.assertEqual(self.api.patch(url, {"reminders_paused_until": today.isoformat()}, format="json").status_code, 400)
        r = self.api.patch(url, {"reminders_paused_until": (today + timedelta(days=10)).isoformat()}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["reminders_paused_until"], (today + timedelta(days=10)).isoformat())
        self.assertEqual(self.api.patch(url, {"reminders_paused_until": None}, format="json").status_code, 200)

    def test_search(self):
        self.assertEqual(self.api.get("/api/tenants/", {"q": "ravi"}).json()["count"], 1)
        self.assertEqual(self.api.get("/api/tenants/", {"q": "nobody"}).json()["count"], 0)


class PropertyApiTests(ApiCase):
    def test_single_pg_details(self):
        r = self.api.patch("/api/pg/", {"name": "Sai Ram PG", "upi_id": "owner@upi"}, format="json").json()
        self.assertEqual((r["name"], r["room_count"], r["tenant_count"]), ("Sai Ram PG", 1, 1))
        self.assertEqual(PG.objects.count(), 1)
        self.assertEqual(self.api.get("/api/pgs/").status_code, 404)   # no multi-PG API

    def test_rooms_attach_to_the_pg_and_guard_capacity(self):
        room = self.api.post("/api/rooms/", {"number": "1A", "capacity": 1, "floor": "1"}, format="json").json()
        self.assertEqual(Room.objects.get(pk=room["id"]).pg, self.pg)
        self.assertEqual(self.api.post("/api/rooms/", {"number": "1a", "capacity": 1}, format="json").status_code, 400)
        body = {"name": "A", "phone": "9000000001", "room": room["id"], "monthly_rent": "5000", "due_day": 5}
        self.assertEqual(self.api.post("/api/tenants/", body, format="json").status_code, 201)
        r = self.api.post("/api/tenants/", {**body, "name": "B", "phone": "9000000002"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("full", str(r.json()))
        self.assertEqual(self.api.delete(f"/api/rooms/{self.room.pk}/").status_code, 400)
        listed = {x["id"]: x for x in self.api.get("/api/rooms/").json()["results"]}
        self.assertEqual(listed[room["id"]]["tenants"][0]["name"], "A")
        self.assertEqual(listed[room["id"]]["room_type"], "SINGLE")   # worked out from 1 bed

    def test_room_types_fix_the_bed_count(self):
        single = self.api.post("/api/rooms/", {"number": "S1", "room_type": "SINGLE", "capacity": 5}, format="json").json()
        double = self.api.post("/api/rooms/", {"number": "D1", "room_type": "DOUBLE", "rent_per_bed": "6500"}, format="json").json()
        hall = self.api.post("/api/rooms/", {"number": "H1", "room_type": "HALL", "capacity": 6}, format="json").json()
        self.assertEqual((single["capacity"], single["room_type_label"]), (1, "Single"))
        self.assertEqual((double["capacity"], double["rent_per_bed"]), (2, "6500.00"))
        self.assertEqual((hall["capacity"], hall["room_type_label"]), (6, "Hall"))
        self.assertEqual(self.api.post("/api/rooms/", {"number": "H2", "room_type": "HALL", "capacity": 1},
                                       format="json").status_code, 400)

    def test_cannot_shrink_a_room_below_who_lives_there(self):
        self.make_tenant("Second", "9000000003")            # room 101 now has 2 tenants
        r = self.api.patch(f"/api/rooms/{self.room.pk}/", {"room_type": "SINGLE"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("room_type", r.json())
        self.assertEqual(self.api.patch(f"/api/rooms/{self.room.pk}/", {"room_type": "DOUBLE"}, format="json").status_code, 200)


class RentApiTests(ApiCase):
    def test_list_filters(self):
        self.assertEqual(self.api.get("/api/rent/", {"status": "PENDING"}).json()["count"], 1)
        self.assertEqual(self.api.get("/api/rent/", {"status": "PAID"}).json()["count"], 0)
        self.assertEqual(self.api.get("/api/rent/", {"status": "ALL", "month": self.today.strftime("%Y-%m")}).json()["count"], 1)

    def test_detail_and_verify_flow(self):
        from apps.core.models import AdminNotification
        self.run_inbound("1")
        self.assertTrue(AdminNotification.objects.filter(link=f"/rent/{self.record.pk}", is_read=False).exists())
        d = self.api.get(f"/api/rent/{self.record.pk}/").json()
        self.assertEqual(d["status"], RentStatus.TENANT_CLAIMS_PAID)
        self.assertEqual(len(d["history"]), 1)
        self.assertEqual(len(d["inbound"]), 1)
        r = self.api.post(f"/api/rent/{self.record.pk}/mark-paid/", {"remarks": "UPI 123"}, format="json")
        self.assertEqual(r.json()["status"], RentStatus.PAID)
        self.assertEqual(r.json()["verified_by"], "admin")
        # The "please verify" alert is handled now.
        self.assertFalse(AdminNotification.objects.filter(link=f"/rent/{self.record.pk}", is_read=False).exists())

    def test_reopen_paid_needs_superuser(self):
        self.api.post(f"/api/rent/{self.record.pk}/mark-paid/", {}, format="json")
        self.assertEqual(self.api.post(f"/api/rent/{self.record.pk}/keep-pending/", {}, format="json").status_code, 403)

    def test_status_not_editable_via_patch(self):
        r = self.api.patch(f"/api/rent/{self.record.pk}/", {"status": "PAID", "amount": "9000"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.record.refresh_from_db()
        self.assertEqual((self.record.status, str(self.record.amount)), (RentStatus.PENDING, "9000.00"))

    def test_manual_message_requires_consent(self):
        self.assertEqual(self.api.post(f"/api/rent/{self.record.pk}/message/", {"text": "hi"}, format="json").status_code, 200)
        self.tenant.whatsapp_consent = False
        self.tenant.save()
        self.assertEqual(self.api.post(f"/api/rent/{self.record.pk}/message/", {"text": "hi"}, format="json").status_code, 400)


class StatusChangeApiTests(ApiCase):
    def test_record_payment_with_details(self):
        r = self.api.post(f"/api/rent/{self.record.pk}/record-payment/",
                          {"paid_on": str(self.today), "method": "UPI", "reference": "T123", "remarks": "ok"},
                          format="json").json()
        self.assertEqual((r["status"], r["payment_method"], r["payment_reference"]), ("PAID", "UPI", "T123"))
        self.assertIn("via UPI ref T123", r["history"][0]["note"])
        self.assertEqual(self.api.post(f"/api/rent/{self.record.pk}/record-payment/", {}, format="json").status_code, 400)

    def test_future_payment_date_rejected(self):
        from datetime import timedelta
        r = self.api.post(f"/api/rent/{self.record.pk}/record-payment/",
                          {"paid_on": str(self.today + timedelta(days=2))}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_admin_promise(self):
        from datetime import timedelta
        d = self.today + timedelta(days=4)
        r = self.api.post(f"/api/rent/{self.record.pk}/set-promise/", {"promised_date": str(d)}, format="json").json()
        self.assertEqual((r["status"], r["promised_date"]), ("PAYMENT_PROMISED", str(d)))
        self.assertEqual(r["history"][0]["source"], "ADMIN")
        past = self.api.post(f"/api/rent/{self.record.pk}/set-promise/",
                             {"promised_date": str(self.today - timedelta(days=1))}, format="json")
        self.assertEqual(past.status_code, 400)

    def test_back_to_pending_clears_payment(self):
        self.api.post(f"/api/rent/{self.record.pk}/record-payment/", {"method": "CASH"}, format="json")
        self.admin.is_superuser = True
        self.admin.save()
        r = self.api.post(f"/api/rent/{self.record.pk}/keep-pending/", {}, format="json").json()
        self.assertEqual((r["status"], r["payment_method"], r["paid_on"]), ("PENDING", "", None))

    def test_counts(self):
        self.run_inbound("1")
        c = self.api.get("/api/rent/counts/", {"status": "PAID"}).json()
        self.assertEqual((c["TENANT_CLAIMS_PAID"], c["ALL"]), (1, 1))


class TenantProfileApiTests(ApiCase):
    def test_list_shows_this_month_status_and_filters(self):
        t = self.api.get("/api/tenants/").json()["results"][0]
        self.assertEqual((t["current_record"], t["current_status"], t["room_label"]), (self.record.pk, "PENDING", "Room 101"))
        self.assertEqual(self.api.get("/api/tenants/", {"status": "PAID"}).json()["count"], 0)
        self.assertEqual(self.api.get("/api/tenants/", {"q": "101"}).json()["count"], 1)

    def test_summary_conversation_activity(self):
        self.run_inbound("1")
        self.api.post(f"/api/rent/{self.record.pk}/record-payment/", {"method": "UPI"}, format="json")
        base = f"/api/tenants/{self.tenant.pk}"
        sm = self.api.get(f"{base}/summary/").json()
        self.assertEqual((sm["months_paid"], sm["outstanding"], sm["last_payment"]["payment_method"]), (1, 0, "UPI"))
        convo = self.api.get(f"{base}/conversation/").json()
        self.assertEqual(convo[0]["direction"], "in")
        self.assertEqual(convo[0]["text"], "1")
        act = self.api.get(f"{base}/activity/").json()
        self.assertEqual([a["to_status"] for a in act if a["kind"] == "status"], ["PAID", "TENANT_CLAIMS_PAID"])


    def test_message_tenant_needs_consent(self):
        url = f"/api/tenants/{self.tenant.pk}/message/"
        self.assertEqual(self.api.post(url, {"text": "Hello"}, format="json").status_code, 200)
        self.assertTrue(OutboundMessage.objects.filter(tenant=self.tenant, rent_record=self.record).exists())
        self.tenant.whatsapp_consent = False
        self.tenant.save()
        self.assertEqual(self.api.post(url, {"text": "Hello"}, format="json").status_code, 400)


class ConfigApiTests(ApiCase):
    def test_system_template_protected(self):
        tpl = MessageTemplate.objects.get(key="rent_reminder")
        self.assertEqual(self.api.delete(f"/api/templates/{tpl.pk}/").status_code, 400)
        self.assertEqual(self.api.patch(f"/api/templates/{tpl.pk}/", {"key": "renamed"}, format="json").status_code, 400)
        self.assertEqual(self.api.patch(f"/api/templates/{tpl.pk}/", {"body": "Hi {tenant_name}"}, format="json").status_code, 200)

    def test_template_options_validated(self):
        r = self.api.post("/api/templates/", {"key": "x", "name": "X", "body": "b", "options": [{"id": "A"}]}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_preview(self):
        r = self.api.post("/api/templates/preview/", {"body": "Hi {tenant_name}, ₹{rent_amount} {unknown}",
                                                     "options": [{"id": "PAID", "title": "Already Paid"}]}, format="json")
        self.assertEqual(r.json()["text"], "Hi Ravi Kumar, ₹8,500 {unknown}\n\n1. Already Paid")

    def test_reminder_steps_and_settings(self):
        tpl = MessageTemplate.objects.get(key="rent_reminder")
        r = self.api.post("/api/reminder-steps/", {"name": "14 days", "trigger": "DUE_DATE", "offset_days": 14,
                                                   "send_time": "12:00", "template": tpl.pk}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertTrue(ReminderStep.objects.filter(offset_days=14).exists())
        r = self.api.patch("/api/automation-settings/", {"promise_max_days_ahead": 10, "automation_enabled": False},
                           format="json")
        self.assertEqual(r.json()["promise_max_days_ahead"], 10)
        self.assertTrue(r.json()["automation_enabled"])   # read-only here; switched on the WhatsApp page


class MessagesApiTests(ApiCase):
    def test_outbound_actions(self):
        msg, _ = enqueue(to_phone="919999911111", message_type=MessageType.TEST, body="x")
        OutboundMessage.objects.filter(pk=msg.pk).update(status=OutboundStatus.UNCERTAIN)
        self.assertEqual(self.api.get("/api/messages/outbound/", {"status": "UNCERTAIN"}).json()["count"], 1)
        self.assertEqual(self.api.post(f"/api/messages/outbound/{msg.pk}/mark-sent/").json()["status"], "SENT")
        self.assertEqual(self.api.post(f"/api/messages/outbound/{msg.pk}/mark-sent/").status_code, 400)

    def test_overview_and_counts(self):
        self.run_inbound("1")
        d = self.api.get("/api/overview/").json()
        self.assertEqual(d["status_counts"]["TENANT_CLAIMS_PAID"], 1)
        self.assertEqual(len(d["claims"]), 1)
        self.assertEqual(self.api.get("/api/nav-counts/").json()["claims"], 1)
        notes = self.api.get("/api/notifications/", {"unread": "true"}).json()
        self.assertGreaterEqual(notes["count"], 1)
        self.api.post("/api/notifications/mark-all-read/")
        self.assertEqual(self.api.get("/api/notifications/", {"unread": "true"}).json()["count"], 0)


class WhatsAppApiTests(ApiCase):
    def test_status_shows_worker_offline_without_heartbeat(self):
        WhatsAppConnection.objects.update_or_create(pk=1, defaults={"status": ConnectionStatus.CONNECTED})
        self.assertEqual(self.api.get("/api/whatsapp/status/").json()["status"], ConnectionStatus.WORKER_OFFLINE)

    def test_control_sends_command(self):
        with mock.patch("integrations.whatsapp.bus.push_control") as push:
            r = self.api.post("/api/whatsapp/control/", {"command": "reconnect"}, format="json")
        self.assertEqual(r.status_code, 202)
        push.assert_called_once_with("reconnect")
        self.assertEqual(self.api.post("/api/whatsapp/control/", {"command": "rm -rf"}, format="json").status_code, 400)

    def test_qr_svg(self):
        with mock.patch("integrations.whatsapp.bus.get_qr", return_value="2@abc,def"):
            r = self.api.get("/api/whatsapp/qr.svg")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/svg+xml"))
        self.assertIn("no-store", r["Cache-Control"])
        # Loaded through <img>: without the SVG namespace the browser shows a broken image.
        self.assertIn(b'xmlns="http://www.w3.org/2000/svg"', r.content)

    def test_automation_switch(self):
        r = self.api.post("/api/whatsapp/automation/", {"action": "pause"}, format="json")
        self.assertTrue(r.json()["automation_paused"])

    @override_settings(WHATSAPP_PROVIDER="meta")
    def test_meta_webhook_placeholder(self):
        self.assertEqual(APIClient().get("/api/whatsapp/webhook/meta/").status_code, 501)


class ReportApiTests(ApiCase):
    def test_preview_and_send(self):
        from django.core import mail
        r = self.api.get("/api/report/preview/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Ravi Kumar", r.content.decode())
        self.assertEqual(self.api.post("/api/report/send/").json()["sent_to"], ["admin@example.com"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(APIClient().get("/api/report/preview/").status_code, 403)
