"""Placeholder for the official Meta WhatsApp Cloud API. NOT implemented yet.

It satisfies the provider interface so the rest of the code can already rely on
it. See docs/WHATSAPP.md -> "Migrating to Meta Cloud API" for the exact steps.

When implemented (recommended library: ``pywa``, or plain ``requests``):
- dispatch_mode = "direct": Celery workers send with an HTTPS call; no long-running
  worker or QR pairing is needed. The Neonize worker is simply not started.
- connect()/disconnect(): no-ops (stateless HTTP API); status = token/phone-id health.
- send_text_message(): POST /{PHONE_NUMBER_ID}/messages, type=text. Only allowed
  inside the 24h customer-service window.
- Automated reminders: outside the 24h window Meta requires an APPROVED template:
  use MessageTemplate.meta_template_name / meta_template_language.
- send_interactive_message(): real reply buttons (ids "PAID" / "MORE_TIME"),
  which the message parser already understands.
- process_incoming_message(): parse the webhook payload (entry[].changes[].value.messages[]).
- Receipts: statuses[] in the same webhook -> sent / delivered / read / failed.
"""
from django.conf import settings

from .base import ConnectionInfo, IncomingMessage, SendResult, WhatsAppProvider

_NOT_READY = ("Meta Cloud API provider is not implemented yet. "
              "Set WHATSAPP_PROVIDER=neonize, or implement MetaCloudProvider (see docs/WHATSAPP.md).")


class MetaCloudProvider(WhatsAppProvider):
    name = "meta"
    dispatch_mode = "direct"
    supports_interactive = True
    supports_receipts = True

    REQUIRED_SETTINGS = ("META_ACCESS_TOKEN", "META_PHONE_NUMBER_ID", "META_WEBHOOK_VERIFY_TOKEN", "META_APP_SECRET")

    def missing_settings(self) -> list[str]:
        return [k for k in self.REQUIRED_SETTINGS if not getattr(settings, k, "")]

    def connect(self) -> None:
        raise NotImplementedError(_NOT_READY)

    def disconnect(self) -> None:
        raise NotImplementedError(_NOT_READY)

    def get_connection_status(self) -> ConnectionInfo:
        return ConnectionInfo(status="ERROR", detail=_NOT_READY)

    def send_text_message(self, to_phone: str, text: str) -> SendResult:
        raise NotImplementedError(_NOT_READY)

    def send_interactive_message(self, to_phone: str, text: str, options: list[dict]) -> SendResult:
        raise NotImplementedError(_NOT_READY)

    def process_incoming_message(self, raw_event) -> IncomingMessage | None:
        raise NotImplementedError(_NOT_READY)
