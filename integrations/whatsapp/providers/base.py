"""Provider-neutral WhatsApp interface.

Business code (rent, reminders, dashboard) never talks to a provider directly;
it goes through ``services.whatsapp_service``. Switching Neonize -> Meta Cloud API
means writing a provider that satisfies this interface and changing
WHATSAPP_PROVIDER. Nothing else changes.
"""
from __future__ import annotations

import abc
import enum
from dataclasses import dataclass, field
from datetime import datetime


class SendOutcome(enum.Enum):
    SENT = "SENT"                      # provider accepted the message (NOT the same as delivered)
    FAILED_RETRYABLE = "RETRYABLE"     # definitely not sent, safe to retry (e.g. not connected)
    FAILED_PERMANENT = "PERMANENT"     # definitely not sent, retrying won't help (e.g. invalid number)
    UNCERTAIN = "UNCERTAIN"            # may or may not have gone out; never auto-retried


@dataclass
class SendResult:
    outcome: SendOutcome
    provider_message_id: str = ""
    error: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class IncomingMessage:
    """A tenant message, already normalised from the provider's event format."""

    provider: str
    provider_message_id: str
    from_phone: str              # digits with country code; '' if it couldn't be resolved
    sender_id: str               # provider-native id (JID/LID or wa_id)
    text: str
    timestamp: datetime
    push_name: str = ""
    button_reply_id: str = ""    # id of a tapped interactive button, if any
    is_from_me: bool = False
    is_group: bool = False


@dataclass
class StatusUpdate:
    provider_message_ids: list[str]
    status: str                  # "DELIVERED" | "READ"
    timestamp: datetime


@dataclass
class ConnectionInfo:
    status: str
    phone_number: str = ""
    push_name: str = ""
    detail: str = ""


class WhatsAppProvider(abc.ABC):
    name: str = "base"
    # "worker": sends must happen inside the long-running worker process that owns the
    #           connection (Neonize). Other processes hand messages over via Redis.
    # "direct": any process (e.g. a Celery worker) can send with an HTTP call (Meta).
    dispatch_mode: str = "direct"
    supports_interactive: bool = False
    # Whether the provider reports delivery/read receipts.
    supports_receipts: bool = False

    @abc.abstractmethod
    def connect(self) -> None: ...

    @abc.abstractmethod
    def disconnect(self) -> None: ...

    @abc.abstractmethod
    def get_connection_status(self) -> ConnectionInfo: ...

    @abc.abstractmethod
    def send_text_message(self, to_phone: str, text: str) -> SendResult: ...

    def send_interactive_message(self, to_phone: str, text: str, options: list[dict]) -> SendResult:
        """Default: numbered text options. Providers with buttons override this."""
        return self.send_text_message(to_phone, with_numbered_options(text, options))

    @abc.abstractmethod
    def process_incoming_message(self, raw_event) -> IncomingMessage | None:
        """Convert a provider event/webhook payload into an IncomingMessage (or None to ignore)."""

    def get_message_status(self, provider_message_id: str) -> str | None:
        """Pull-style status lookup. Most providers push receipts instead; return None if unknown."""
        return None


def with_numbered_options(text: str, options: list[dict]) -> str:
    if not options:
        return text
    lines = [f"{i}. {opt['title']}" for i, opt in enumerate(options, start=1)]
    # Don't duplicate the list if the template already contains it.
    if all(line in text for line in lines):
        return text
    return text.rstrip() + "\n\n" + "\n".join(lines)
