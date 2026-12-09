"""Admin-facing operations shared by the dashboard views and the REST API."""
from datetime import timedelta

import segno
from django.conf import settings
from django.utils import timezone

from apps.core.services import audit
from apps.rentals.models import RentRecord, Tenant
from apps.reminders.models import AutomationSettings

from .. import bus
from ..models import ConnectionStatus, MessageType, WhatsAppConnection
from .whatsapp_service import enqueue, stats

WORKER_STALE_AFTER = timedelta(seconds=35)


class ControlError(Exception):
    pass


def connection_snapshot() -> dict:
    conn = WhatsAppConnection.load()
    worker_online = bool(conn.last_heartbeat_at and timezone.now() - conn.last_heartbeat_at < WORKER_STALE_AFTER)
    status = conn.status if worker_online or settings.WHATSAPP_PROVIDER != "neonize" else ConnectionStatus.WORKER_OFFLINE
    qr_available = False
    if status == ConnectionStatus.AWAITING_QR:
        try:
            qr_available = bool(bus.get_qr())
        except Exception:  # noqa: BLE001
            pass
    s = stats()
    cfg = AutomationSettings.load()
    return {
        "provider": conn.provider or settings.WHATSAPP_PROVIDER,
        "status": status,
        "status_label": ConnectionStatus(status).label,
        "desired_state": conn.desired_state,
        "worker_online": worker_online,
        "phone_number": conn.phone_number,
        "push_name": conn.push_name,
        "has_session": conn.has_session,
        "last_connected_at": conn.last_connected_at,
        "last_disconnected_at": conn.last_disconnected_at,
        "last_heartbeat_at": conn.last_heartbeat_at,
        "last_error": conn.last_error,
        "ban_expires_at": conn.ban_expires_at,
        "qr_available": qr_available,
        "automation_enabled": cfg.automation_enabled,
        "automation_paused": cfg.automation_paused,
        "sent": s["sent"], "received": s["received"], "failed": s["failed"], "uncertain": s["uncertain"],
        "pending": s["pending"],
        "last_outgoing_at": s["last_outgoing"].sent_at if s["last_outgoing"] else None,
        "last_incoming_at": s["last_incoming"].received_at if s["last_incoming"] else None,
        "last_incoming_text": s["last_incoming"].text[:80] if s["last_incoming"] else "",
    }


def qr_svg() -> str | None:
    code = bus.get_qr()
    if not code:
        return None
    return segno.make_qr(code, error="m").svg_inline(scale=6, border=2)


def send_command(command: str, user) -> None:
    if settings.WHATSAPP_PROVIDER != "neonize":
        raise ControlError("Connection controls apply to the Neonize provider only.")
    try:
        bus.push_control(command)
    except Exception as exc:  # noqa: BLE001
        raise ControlError(f"Could not reach the WhatsApp worker queue (Redis): {exc}") from exc
    audit(f"whatsapp.{command}_requested", actor=user)


def send_test_message(phone: str, text: str, user):
    msg, _ = enqueue(to_phone=phone, message_type=MessageType.TEST, body=text, created_by=user)
    return msg


def send_manual_message(tenant: Tenant, text: str, user, record: RentRecord | None = None):
    if not tenant.whatsapp_consent:
        raise ControlError(f"{tenant.name} has not consented to WhatsApp messages.")
    if not tenant.is_active:
        raise ControlError(f"{tenant.name} is inactive.")
    msg, _ = enqueue(to_phone=tenant.phone, message_type=MessageType.MANUAL, body=text, tenant=tenant,
                     rent_record=record, created_by=user)
    return msg


def set_automation(action: str, user) -> AutomationSettings:
    cfg = AutomationSettings.load()
    if action == "enable":
        cfg.automation_enabled, cfg.automation_paused = True, False
    elif action == "disable":
        cfg.automation_enabled = False
    elif action == "pause":
        cfg.automation_paused = True
    elif action == "resume":
        cfg.automation_paused = False
    else:
        raise ControlError(f"Unknown action {action}")
    cfg.save()
    audit(f"automation.{action}", cfg, actor=user)
    return cfg
