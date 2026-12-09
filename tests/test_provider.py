from types import SimpleNamespace
from unittest import mock


from integrations.whatsapp.providers import get_provider
from integrations.whatsapp.providers.base import SendOutcome
from integrations.whatsapp.providers.meta_provider import MetaCloudProvider
from integrations.whatsapp.providers.neonize_provider import NeonizeProvider

from .helpers import BaseCase


def neonize_message(text="1", sender="919876543210", server="s.whatsapp.net", alt=None, from_me=False,
                    msg_id="3EB0ABC"):
    from neonize.proto.Neonize_pb2 import Message

    ev = Message()
    ev.Info.ID = msg_id
    ev.Info.Timestamp = 1765000000
    ev.Info.Pushname = "Ravi"
    src = ev.Info.MessageSource
    src.Sender.User, src.Sender.Server = sender, server
    src.Chat.User, src.Chat.Server = sender, server
    src.IsFromMe = from_me
    if alt:
        src.SenderAlt.User, src.SenderAlt.Server = alt, "s.whatsapp.net"
    ev.Message.conversation = text
    return ev


class NeonizeProviderTests(BaseCase):
    def test_parse_real_neonize_event(self):
        msg = NeonizeProvider().process_incoming_message(neonize_message("Already Paid"))
        self.assertEqual((msg.from_phone, msg.text, msg.provider_message_id), ("919876543210", "Already Paid",
                                                                              "3EB0ABC"))
        self.assertFalse(msg.is_from_me)

    def test_lid_sender_uses_sender_alt(self):
        msg = NeonizeProvider().process_incoming_message(
            neonize_message(sender="123456789012345", server="lid", alt="919876543210"))
        self.assertEqual(msg.from_phone, "919876543210")

    def test_self_message_flag(self):
        self.assertTrue(NeonizeProvider().process_incoming_message(neonize_message(from_me=True)).is_from_me)

    def _provider_with_client(self, **behaviour):
        p = NeonizeProvider()
        p.client = mock.Mock(is_logged_in=True)
        p.client.is_connected.return_value = True
        p.client.is_on_whatsapp.return_value = [SimpleNamespace(IsIn=behaviour.get("on_wa", True))]
        if "error" in behaviour:
            p.client.send_message.side_effect = Exception(behaviour["error"])
        else:
            p.client.send_message.return_value = SimpleNamespace(ID="WAID1", Timestamp=1)
        p.is_running = lambda: True
        return p

    def test_send_success(self):
        r = self._provider_with_client().send_text_message("919876543210", "hi")
        self.assertEqual((r.outcome, r.provider_message_id), (SendOutcome.SENT, "WAID1"))

    def test_send_error_classification(self):
        cases = {"websocket not connected": SendOutcome.FAILED_RETRYABLE,
                 "context deadline exceeded": SendOutcome.UNCERTAIN,
                 "something odd": SendOutcome.UNCERTAIN}
        for err, expected in cases.items():
            self.assertEqual(self._provider_with_client(error=err).send_text_message("91", "x").outcome, expected,
                             err)
        self.assertEqual(self._provider_with_client(on_wa=False).send_text_message("91", "x").outcome,
                         SendOutcome.FAILED_PERMANENT)

    def test_not_running_is_retryable(self):
        self.assertEqual(NeonizeProvider().send_text_message("91", "x").outcome, SendOutcome.FAILED_RETRYABLE)

    def test_provider_selection(self):
        self.assertIsInstance(get_provider("neonize"), NeonizeProvider)
        meta = get_provider("meta")
        self.assertIsInstance(meta, MetaCloudProvider)
        self.assertEqual(meta.dispatch_mode, "direct")
        with self.assertRaises(NotImplementedError):
            meta.send_text_message("91", "x")
        with self.assertRaises(ValueError):
            get_provider("pywhatkit")
