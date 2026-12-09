import logging
import re

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from .models import AdminNotification, AuditLog

logger = logging.getLogger(__name__)


def normalize_phone(raw: str | None, default_cc: str | None = None) -> str:
    """Return digits-only international form, e.g. '919876543210'.

    Accepts '+91 98765 43210', '09876543210', '9876543210', '919876543210'.
    Returns '' when the input has no usable digits.
    """
    if not raw:
        return ""
    digits = re.sub(r"\D", "", str(raw))
    cc = default_cc or settings.DEFAULT_COUNTRY_CODE
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = cc + digits
    return digits


def mask_phone(phone: str) -> str:
    """For logs: keep only the last 4 digits."""
    return f"***{phone[-4:]}" if phone else ""


def audit(action: str, obj=None, *, actor=None, actor_type: str = "system", **details) -> AuditLog:
    return AuditLog.objects.create(
        action=action,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        actor_type="admin" if getattr(actor, "is_authenticated", False) else actor_type,
        object_type=obj.__class__.__name__ if obj is not None else "",
        object_id=str(obj.pk) if obj is not None else "",
        details=details,
    )


def notify_admin(title: str, body: str = "", *, level=AdminNotification.Level.INFO, link: str = "",
                 email: bool = True, details: list[tuple[str, str]] | None = None,
                 action_label: str = "Open in dashboard") -> AdminNotification:
    """Create a dashboard notification and (optionally) email the admins.

    The email is HTML (plain-text fallback): the message, a details table and a button to the record.
    Email failure never breaks the calling workflow; it is logged instead.
    """
    note = AdminNotification.objects.create(title=title, body=body, level=level, link=link)
    if email and settings.ADMIN_NOTIFICATION_EMAILS:
        try:
            from apps.reminders.reports import EMAIL_COLORS, dashboard_url
            tone = {"ACTION": "warning", "WARNING": "danger"}.get(str(level), "info")
            ctx = {"title": title, "body": body, "details": details or [], "c": EMAIL_COLORS,
                   "color": EMAIL_COLORS[tone][0], "soft": EMAIL_COLORS[tone][1],
                   "url": dashboard_url(link or "/"), "action_label": action_label,
                   "level": AdminNotification.Level(level).label}
            msg = EmailMultiAlternatives(f"[PG Rent] {title}", render_to_string("emails/alert.txt", ctx),
                                         settings.DEFAULT_FROM_EMAIL, settings.ADMIN_NOTIFICATION_EMAILS)
            msg.attach_alternative(render_to_string("emails/alert.html", ctx), "text/html")
            msg.send()
        except Exception:  # noqa: BLE001 - notification email is best-effort
            logger.exception("Admin notification email failed: %s", title)
    return note
