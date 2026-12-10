"""WAHA provider, webhook and worker. No real WAHA or WhatsApp is contacted."""
import hashlib
import hmac
import json
from unittest import mock

import requests
from django.test import override_settings
from django.utils import timezone

from apps.core.models import AdminNotification
from apps.rentals.models import RentStatus
from integrations.whatsapp.models import (ConnectionStatus, InboundMessage, MessageType, OutboundMessage,
                                          OutboundStatus, WhatsAppConnection)
from integrations.whatsapp.providers import get_provider
from integrations.whatsapp.providers.base import SendOutcome
from integrations.whatsapp.providers.waha_provider import (WahaClient, WahaError, WahaProvider, phone_from_jid,
                                                           short_message_id)
from integrations.whatsapp.workers.waha_worker import WahaWorker

from .helpers import BaseCase

SECRET = "test-webhook-secret"
WAHA = dict(WHATSAPP_PROVIDER="waha", WAHA_URL="http://waha.test:3000", WAHA_API_KEY="k", WAHA_SESSION="default",
            WAHA_WEBHOOK_SECRET=SECRET, WAHA_WEBHOOK_URL="http://web/api/whatsapp/webhook/waha/")


def message_event(body="1", sender="919876543210@c.us", msg_id="false_919876543210@c.us_3EB0AAA", **payload):
    return {"event": "message", "session": "default", "engine": "GOWS",
            "payload": {"id": msg_id, "timestamp": 1765000000, "from": sender, "fromMe": False, "body": body,
                        "hasMedia": False, **payload}}


def http_response(status=201, data=None):
    r = requests.Response()
    r.status_code = status
    r._content = json.dumps(data or {}).encode()
    return r


@override_settings(**WAHA)
class WahaProviderTests(BaseCase):
    def waha(self):
        client = WahaClient()
        client.check_number = mock.Mock(return_value=(True, "919876543210@c.us"))
        client.http.post = mock.Mock(return_value=http_response(201, {
            "id": "true_919876543210@c.us_3EB0SENT", "fromMe": True}))
        return WahaProvider(client)

    def test_registered(self):
        self.assertIsInstance(get_provider(), WahaProvider)
        self.assertEqual(get_provider().dispatch_mode, "worker")

    def test_ids_and_jids(self):
        self.assertEqual(short_message_id("true_919876543210@c.us_3EB0ABC"), "3EB0ABC")
        self.assertEqual(short_message_id("false_111@lid_AAAA"), "AAAA")
        self.assertEqual(short_message_id("3EB0ABC"), "3EB0ABC")
        self.assertEqual(short_message_id({"_serialized": "true_9@c.us_X1"}), "X1")
        self.assertEqual(phone_from_jid("919876543210:12@s.whatsapp.net"), "919876543210")
        self.assertEqual(phone_from_jid("123456@lid"), "")
        self.assertEqual(phone_from_jid("1203630@g.us"), "")

    def test_send_success_and_api_key(self):
        p = self.waha()
        r = p.send_text_message("9876543210", "hello")
        self.assertEqual((r.outcome, r.provider_message_id), (SendOutcome.SENT, "3EB0SENT"))
        kwargs = p.client.http.post.call_args.kwargs
        self.assertEqual(kwargs["json"]["chatId"], "919876543210@c.us")
        self.assertEqual(kwargs["json"]["session"], "default")
        self.assertEqual(p.client.http.headers["X-Api-Key"], "k")

    def test_send_outcomes(self):
        cases = [
            (requests.ConnectionError("refused"), SendOutcome.FAILED_RETRYABLE),   # never reached WAHA
            (requests.ReadTimeout("slow"), SendOutcome.UNCERTAIN),                 # may have gone out
            (http_response(422, {"message": "Session status is not as expected"}), SendOutcome.FAILED_RETRYABLE),
            (http_response(401), SendOutcome.FAILED_RETRYABLE),
            (http_response(500, {"message": "boom"}), SendOutcome.UNCERTAIN),
            (http_response(400, {"message": "bad chatId"}), SendOutcome.FAILED_PERMANENT),
        ]
        for effect, expected in cases:
            p = self.waha()
            if isinstance(effect, Exception):
                p.client.http.post.side_effect = effect
            else:
                p.client.http.post.return_value = effect
            self.assertEqual(p.send_text_message("9876543210", "hi").outcome, expected, effect)

    def test_number_not_on_whatsapp(self):
        p = self.waha()
        p.client.check_number.return_value = (False, "")
        self.assertEqual(p.send_text_message("9876543210", "hi").outcome, SendOutcome.FAILED_PERMANENT)
        p.client.http.post.assert_not_called()

    def test_parse_message(self):
        msg = WahaProvider(WahaClient()).process_incoming_message(message_event("Already Paid"))
        self.assertEqual((msg.from_phone, msg.text, msg.provider_message_id, msg.provider),
                         ("919876543210", "Already Paid", "3EB0AAA", "waha"))
        self.assertFalse(msg.is_group or msg.is_from_me)

    def test_lid_sender_from_raw_data(self):
        ev = message_event(sender="111222333@lid", _data={"Info": {"SenderAlt": "919876543210@s.whatsapp.net"}})
        self.assertEqual(WahaProvider(WahaClient()).process_incoming_message(ev).from_phone, "919876543210")

    def test_lid_sender_via_lids_api(self):
        client = WahaClient()
        client.http.request = mock.Mock(return_value=http_response(200, {"lid": "111@lid", "pn": "919876543210@c.us"}))
        msg = WahaProvider(client).process_incoming_message(message_event(sender="111@lid"))
        self.assertEqual(msg.from_phone, "919876543210")
        self.assertIn("/api/default/lids/111%40lid", client.http.request.call_args.args[1])

    def test_group_and_own_messages_flagged(self):
        p = WahaProvider(WahaClient())
        self.assertTrue(p.process_incoming_message(message_event(sender="12036@g.us")).is_group)
        ev = message_event()
        ev["payload"]["fromMe"] = True
        self.assertTrue(p.process_incoming_message(ev).is_from_me)

    def test_status_uses_jid_when_id_is_lid(self):
        client = WahaClient()
        client.get_session = mock.Mock(return_value={"status": "WORKING", "me": {
            "id": "999@lid", "jid": "919000000001:5@s.whatsapp.net", "pushName": "Green PG"}})
        info = WahaProvider(client).get_connection_status()
        self.assertEqual((info.status, info.phone_number, info.push_name), ("CONNECTED", "919000000001", "Green PG"))

    def test_unreachable_waha(self):
        client = WahaClient()
        client.http.request = mock.Mock(side_effect=requests.ConnectionError())
        info = WahaProvider(client).get_connection_status()
        self.assertEqual(info.status, "ERROR")
        self.assertTrue(info.detail.startswith("WAHA not reachable"))

    def test_session_config_only_updated_when_changed(self):
        """WAHA restarts a session on PUT, so an unchanged config must not be re-sent."""
        client = WahaClient()
        client.get_session = mock.Mock(return_value={"status": "WORKING", "config": client.session_config()})
        client.request = mock.Mock(wraps=client.request)
        client.ensure_session()
        client.request.assert_not_called()

        stale = client.session_config()
        stale["webhooks"][0]["url"] = "http://old-host/api/whatsapp/webhook/waha/"
        client.get_session.return_value = {"status": "WORKING", "config": stale}
        client.request = mock.Mock(return_value={})
        client.ensure_session()
        self.assertEqual(client.request.call_args.args[:2], ("PUT", "/api/sessions/default"))

    def test_session_config_has_signed_webhook(self):
        cfg = WahaClient().session_config()
        hook = cfg["webhooks"][0]
        self.assertEqual(hook["url"], WAHA["WAHA_WEBHOOK_URL"])
        self.assertEqual(hook["hmac"], {"key": SECRET})
        self.assertEqual(set(hook["events"]), {"message", "message.ack", "session.status", "poll.vote",
                                               "poll.vote.failed"})


@override_settings(**WAHA)
class WahaWebhookTests(BaseCase):
    url = "/api/whatsapp/webhook/waha/"

    def post(self, body, secret=SECRET, sign=True):
        raw = json.dumps(body).encode()
        headers = {}
        if sign:
            headers["HTTP_X_WEBHOOK_HMAC"] = hmac.new(secret.encode(), raw, hashlib.sha512).hexdigest()
            headers["HTTP_X_WEBHOOK_HMAC_ALGORITHM"] = "sha512"
        # The inbound Celery task runs synchronously here.
        with mock.patch("integrations.whatsapp.tasks.process_inbound_message.delay",
                        side_effect=lambda pk: __import__(
                            "integrations.whatsapp.services.incoming_message_service",
                            fromlist=["x"]).handle_inbound(pk)):
            return self.client.post(self.url, raw, content_type="application/json", **headers)

    def test_rejects_missing_or_wrong_signature(self):
        self.assertEqual(self.post(message_event(), sign=False).status_code, 403)
        self.assertEqual(self.post(message_event(), secret="wrong").status_code, 403)
        self.assertFalse(InboundMessage.objects.exists())

    @override_settings(WAHA_WEBHOOK_SECRET="")
    def test_rejects_when_secret_not_configured(self):
        self.assertEqual(self.post(message_event()).status_code, 503)

    @override_settings(WHATSAPP_PROVIDER="neonize")
    def test_off_when_waha_not_active(self):
        self.assertEqual(self.post(message_event()).status_code, 404)

    def test_tenant_reply_paid_flow(self):
        r = self.post(message_event("1"))
        self.assertEqual(r.status_code, 200, r.content)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, RentStatus.TENANT_CLAIMS_PAID)   # never Paid
        inbound = InboundMessage.objects.get()
        self.assertEqual((inbound.provider, inbound.tenant), ("waha", self.tenant))
        self.assertTrue(OutboundMessage.objects.filter(message_type=MessageType.AUTO_REPLY).exists())
        self.assertTrue(AdminNotification.objects.filter(link=f"/rent/{self.record.pk}").exists())

    def test_retried_webhook_is_processed_once(self):
        self.post(message_event("1"))
        self.post(message_event("1"))
        self.assertEqual(InboundMessage.objects.count(), 1)
        self.assertEqual(OutboundMessage.objects.filter(message_type=MessageType.AUTO_REPLY).count(), 1)

    def test_other_session_ignored(self):
        ev = message_event()
        ev["session"] = "someone-else"
        self.assertEqual(self.post(ev).json()["note"], "ignored: other session")
        self.assertFalse(InboundMessage.objects.exists())

    def test_ack_marks_delivered_then_read(self):
        msg = OutboundMessage.objects.create(to_phone="919876543210", body="x", message_type=MessageType.REMINDER,
                                             provider="waha", provider_message_id="3EB0SENT",
                                             status=OutboundStatus.SENT, scheduled_for=timezone.now(),
                                             next_attempt_at=timezone.now())
        ack = {"event": "message.ack", "session": "default", "payload": {
            "id": "true_919876543210@c.us_3EB0SENT", "fromMe": True, "ack": 2, "ackName": "DEVICE"}}
        self.post(ack)
        msg.refresh_from_db()
        self.assertEqual(msg.status, OutboundStatus.DELIVERED)
        ack["payload"]["ack"] = 3
        self.post(ack)
        ack["payload"]["ack"] = 2      # late delivery receipt must not downgrade READ
        self.post(ack)
        msg.refresh_from_db()
        self.assertEqual(msg.status, OutboundStatus.READ)


@override_settings(**WAHA)
class WahaWorkerTests(BaseCase):
    def worker(self, session):
        client = mock.Mock()
        client.get_session.return_value = session
        client.qr_value.return_value = "2@QRDATA"
        provider = WahaProvider(client)
        return WahaWorker(provider), client

    def setUp(self):
        super().setUp()
        for name in ("set_qr", "clear_qr"):
            p = mock.patch(f"integrations.whatsapp.bus.{name}")
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def test_connected_mirrors_number(self):
        w, _ = self.worker({"status": "WORKING", "me": {"id": "919000000001@c.us", "pushName": "Green PG"}})
        w.poll()
        conn = WhatsAppConnection.load()
        self.assertEqual((conn.status, conn.phone_number, conn.has_session),
                         (ConnectionStatus.CONNECTED, "919000000001", True))
        self.assertTrue(w.is_connected())

    def test_pairing_shows_qr(self):
        w, client = self.worker({"status": "SCAN_QR_CODE", "me": None})
        w.poll()
        self.assertEqual(WhatsAppConnection.load().status, ConnectionStatus.AWAITING_QR)
        self.set_qr.assert_called_with("2@QRDATA")
        self.assertFalse(w.is_connected())

    def test_qr_not_scanned_in_time(self):
        """WAHA turns the session FAILED when its QR codes run out: show 'expired', not an error."""
        w, client = self.worker({"status": "SCAN_QR_CODE", "me": None})
        w.handle_command("connect")
        w.poll()
        client.get_session.return_value = {"status": "FAILED", "me": None}
        w.poll()
        conn = WhatsAppConnection.load()
        self.assertEqual((conn.status, conn.desired_state), (ConnectionStatus.DISCONNECTED, "DISCONNECTED"))
        self.assertIn("QR code expired", conn.last_error)
        client.stop.assert_called_once()
        self.assertIsNone(w.pairing_since)        # back to slow polling

    def test_unlinked_from_phone_needs_admin(self):
        WhatsAppConnection.objects.update_or_create(pk=1, defaults={
            "status": ConnectionStatus.CONNECTED, "desired_state": "CONNECTED", "has_session": True})
        w, client = self.worker({"status": "SCAN_QR_CODE", "me": None})
        w.poll()
        conn = WhatsAppConnection.load()
        self.assertEqual((conn.status, conn.desired_state), (ConnectionStatus.LOGGED_OUT, "DISCONNECTED"))
        client.stop.assert_called_once()          # no endless QR cycling
        self.assertTrue(AdminNotification.objects.filter(title="WhatsApp was logged out").exists())

    def test_restarts_stopped_session_of_linked_device(self):
        WhatsAppConnection.objects.update_or_create(pk=1, defaults={
            "status": ConnectionStatus.DISCONNECTED, "desired_state": "CONNECTED", "has_session": True})
        w, client = self.worker({"status": "STOPPED", "me": None})
        w.poll()
        client.start.assert_called_once()

    def test_never_auto_pairs_a_new_phone(self):
        WhatsAppConnection.objects.update_or_create(pk=1, defaults={
            "status": ConnectionStatus.DISCONNECTED, "desired_state": "CONNECTED", "has_session": False})
        w, client = self.worker({"status": "STOPPED", "me": None})
        w.poll()
        client.start.assert_not_called()

    def test_waha_down_keeps_messages_queued(self):
        client = mock.Mock()
        client.get_session.side_effect = WahaError("WAHA not reachable at http://waha.test:3000: ConnectionError")
        w = WahaWorker(WahaProvider(client))
        w.poll()
        self.assertEqual(WhatsAppConnection.load().status, ConnectionStatus.ERROR)
        self.assertFalse(w.is_connected())        # _send_next will not send while this is False

    def test_commands(self):
        w, client = self.worker({"status": "STOPPED", "me": None})
        w.handle_command("connect")
        client.ensure_session.assert_called()
        client.start.assert_called_once()
        self.assertEqual(WhatsAppConnection.load().desired_state, "CONNECTED")
        w.handle_command("disconnect")
        client.stop.assert_called()
        w.handle_command("logout")
        client.logout.assert_called_once()
        conn = WhatsAppConnection.load()
        self.assertEqual((conn.status, conn.has_session), (ConnectionStatus.LOGGED_OUT, False))

    def test_worker_sends_through_waha(self):
        from integrations.whatsapp.services import whatsapp_service as svc

        msg, _ = svc.enqueue(to_phone="9876543210", message_type=MessageType.MANUAL, body="Hello",
                             tenant=self.tenant)
        w, client = self.worker({"status": "WORKING", "me": {"id": "919000000001@c.us"}})
        client.check_number.return_value = (True, "919876543210@c.us")
        client.base_url, client.session, client.timeout = "http://waha.test:3000", "default", 5
        client.http.post.return_value = http_response(201, {"id": "true_919876543210@c.us_3EB0W"})
        w.poll()
        w._enqueue_ids([msg.pk])
        w._send_next()
        msg.refresh_from_db()
        self.assertEqual((msg.status, msg.provider_message_id), (OutboundStatus.SENT, "3EB0W"))
        self.assertEqual(client.http.post.call_args.kwargs["json"]["text"], "Hello")


class WahaApiStatusTests(BaseCase):
    @override_settings(**WAHA)
    def test_status_endpoint_reports_waha(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient

        api = APIClient()
        api.force_authenticate(get_user_model().objects.create_superuser("a", "a@x.com", "pw"))
        data = api.get("/api/whatsapp/status/").json()
        self.assertEqual(data["provider"], "waha")
        self.assertEqual(data["status"], ConnectionStatus.WORKER_OFFLINE)   # no heartbeat yet
        with mock.patch("integrations.whatsapp.bus.push_control") as push:
            self.assertEqual(api.post("/api/whatsapp/control/", {"command": "connect"}, format="json").status_code, 202)
        push.assert_called_once_with("connect")

