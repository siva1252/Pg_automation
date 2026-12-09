"""Daily admin report: every open rent record, grouped by what the admin has to do.

Sent as HTML (with a plain-text fallback). Each row links to the record in the dashboard.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError
from django.db.models import Count, Max, Q
from django.template.loader import render_to_string
from django.utils import timezone

from apps.rentals.models import OPEN_STATUSES, RentRecord, RentStatus, Tenant
from integrations.whatsapp.models import (AUTOMATED_TYPES, InboundMessage, OutboundMessage, OutboundStatus,
                                          WhatsAppConnection)
from integrations.whatsapp.services.whatsapp_service import stats

from .models import AutomationSettings, DailyReportLog

SENT_STATES = [OutboundStatus.SENT, OutboundStatus.DELIVERED, OutboundStatus.READ]

# Email palette. Email clients don't support CSS variables, so the colours live here, once,
# matching the dashboard tokens in frontend/src/styles/globals.css.
EMAIL_COLORS = {
    "accent": "#1f6f5c", "text": "#1c2430", "muted": "#5f6b7a", "border": "#e3e6eb", "bg": "#f6f7f9",
    "surface": "#ffffff",
    "warning": ("#b54708", "#fffaeb"), "info": ("#175cd3", "#eff8ff"), "danger": ("#b42318", "#fef3f2"),
    "success": ("#067647", "#ecfdf3"), "neutral": ("#5f6b7a", "#f1f3f6"),
}


def dashboard_url(path: str = "") -> str:
    return settings.FRONTEND_URL.rstrip("/") + path


@dataclass
class Row:
    record: RentRecord
    tenant: Tenant
    url: str
    days_overdue: int                     # >0 overdue, 0 due today, <0 days left
    reminders_sent: int = 0
    last_reminder_at: object = None
    last_reply: InboundMessage | None = None
    note: str = ""

    @property
    def due_text(self) -> str:
        if self.days_overdue > 0:
            return f"{self.days_overdue} day{'s' if self.days_overdue != 1 else ''} overdue"
        if self.days_overdue == 0:
            return "Due today"
        n = -self.days_overdue
        return f"Due in {n} day{'s' if n != 1 else ''}"


@dataclass
class Section:
    key: str
    title: str
    hint: str
    tone: str                              # colour key used by the email template
    rows: list = field(default_factory=list)
    short: str = ""                        # label for the summary chips

    @property
    def total(self):
        return sum(r.record.amount for r in self.rows)

    @property
    def color(self):
        return EMAIL_COLORS[self.tone][0]

    @property
    def soft(self):
        return EMAIL_COLORS[self.tone][1]


def _rows(records, today: date) -> list[Row]:
    records = list(records)
    ids = [r.pk for r in records]
    reminder_stats = {
        x["rent_record"]: x for x in OutboundMessage.objects
        .filter(rent_record_id__in=ids, message_type__in=AUTOMATED_TYPES, status__in=SENT_STATES)
        .values("rent_record").annotate(last=Max("sent_at"), n=Count("id"))
    }
    last_replies = {}
    for m in InboundMessage.objects.filter(rent_record_id__in=ids).order_by("received_at"):
        last_replies[m.rent_record_id] = m          # ordered ascending: the last one wins
    rows = []
    for r in records:
        rows.append(Row(
            record=r, tenant=r.tenant, url=dashboard_url(f"/rent/{r.pk}"),
            days_overdue=(today - r.due_date).days,
            reminders_sent=reminder_stats.get(r.pk, {}).get("n", 0),
            last_reminder_at=reminder_stats.get(r.pk, {}).get("last"),
            last_reply=last_replies.get(r.pk),
        ))
    return rows


def build_report_data(now=None) -> dict:
    now = timezone.localtime(now or timezone.now())
    today = now.date()
    month = today.replace(day=1)
    base = RentRecord.objects.select_related("tenant", "tenant__room", "tenant__room__pg", "verified_by")

    claims = Section("claims", "Says paid, waiting for your verification",
                     "The tenant replied that the rent is paid. Check the money arrived, then mark it Paid.", "warning",
                     _rows(base.filter(status=RentStatus.TENANT_CLAIMS_PAID).order_by("tenant_responded_at"), today), short="to verify")

    promised = Section("promised", "Promised to pay",
                       "The tenant asked for more time and gave a date.", "info",
                       _rows(base.filter(status=RentStatus.PAYMENT_PROMISED).order_by("promised_date"), today), short="promised")
    for row in promised.rows:
        d = (today - row.record.promised_date).days if row.record.promised_date else 0
        row.note = ("Promised date passed " + (f"{d} day{'s' if d != 1 else ''} ago" if d > 0 else "today")
                    if d >= 0 else f"Promised in {-d} day{'s' if d != -1 else ''}")

    no_response = Section("no_response", "No response",
                          "Reminders were sent but the tenant hasn't replied.", "danger",
                          _rows(base.filter(status=RentStatus.NO_RESPONSE).order_by("due_date"), today), short="no response")

    pending = Section("pending", "Pending",
                      "Rent not paid yet and no reply so far.", "neutral",
                      _rows(base.filter(status=RentStatus.PENDING, period__lte=today).order_by("due_date"), today), short="pending")

    paid = Section("paid", f"Paid and verified in {month:%B}", "Payments you have confirmed this month.", "success",
                   _rows(base.filter(status=RentStatus.PAID, period=month).order_by("-verified_at"), today), short="paid")

    no_consent = list(Tenant.objects.select_related("room", "room__pg")
                      .filter(is_active=True)
                      .filter(Q(whatsapp_consent=False) | Q(excluded_from_reminders=True) | Q(automation_enabled=False))
                      .filter(rent_records__status__in=OPEN_STATUSES).distinct().order_by("name"))

    month_records = list(RentRecord.objects.filter(period=month))
    expected = sum(r.amount for r in month_records)
    collected = sum(r.amount for r in month_records if r.status == RentStatus.PAID)
    outstanding = sum(r.amount for r in RentRecord.objects.filter(status__in=OPEN_STATUSES, period__lte=today))

    conn = WhatsAppConnection.load()
    s = stats()
    attention_msgs = list(OutboundMessage.objects.select_related("tenant")
                          .filter(status__in=[OutboundStatus.FAILED, OutboundStatus.UNCERTAIN],
                                  updated_at__gte=now - timedelta(days=7))[:10])
    cfg = AutomationSettings.load()

    sections = [claims, promised, no_response, pending, paid]
    return {
        "c": EMAIL_COLORS,
        "now": now, "today": today, "month": month,
        "sections": sections,
        "action_sections": [claims, promised, no_response, pending],
        "paid": paid,
        "no_consent": no_consent,
        "expected": expected, "collected": collected, "outstanding": outstanding,
        "collected_pct": round(collected * 100 / expected) if expected else 0,
        "whatsapp": conn, "wa_stats": s, "attention_msgs": attention_msgs,
        "automation": "Off" if not cfg.automation_enabled else ("Paused" if cfg.automation_paused else "On"),
        "dashboard_url": dashboard_url("/"),
        "messages_url": dashboard_url("/messages?status=UNCERTAIN"),
        "whatsapp_url": dashboard_url("/whatsapp"),
        "tenants_url": dashboard_url("/tenants"),
    }


def report_subject(data: dict) -> str:
    c = {s.key: len(s.rows) for s in data["sections"]}
    parts = []
    if c["claims"]:
        parts.append(f"{c['claims']} to verify")
    if c["promised"]:
        parts.append(f"{c['promised']} promised")
    if c["no_response"]:
        parts.append(f"{c['no_response']} no response")
    if c["pending"]:
        parts.append(f"{c['pending']} pending")
    summary = " · ".join(parts) or "all clear"
    return f"[PG Rent] {data['today']:%d %b}: {summary} · ₹{data['outstanding']:,.0f} outstanding"


def render_report(now=None) -> tuple[str, str, str]:
    data = build_report_data(now)
    return (report_subject(data), render_to_string("emails/daily_report.txt", data),
            render_to_string("emails/daily_report.html", data))


def send_report(recipients: list[str] | None = None, now=None) -> None:
    subject, text, html = render_report(now)
    msg = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL,
                                 recipients or settings.ADMIN_NOTIFICATION_EMAILS)
    msg.attach_alternative(html, "text/html")
    msg.send()


def send_daily_report_if_due(now=None) -> bool:
    cfg = AutomationSettings.load()
    if not cfg.daily_report_enabled or not settings.ADMIN_NOTIFICATION_EMAILS:
        return False
    now = timezone.localtime(now or timezone.now())
    if now.time() < cfg.daily_report_time:
        return False
    try:
        # Unique per day: two beat ticks / two workers can't both send it.
        log = DailyReportLog.objects.create(report_date=now.date(),
                                            recipients=",".join(settings.ADMIN_NOTIFICATION_EMAILS))
    except IntegrityError:
        return False
    try:
        send_report(now=now)
    except Exception:
        log.delete()  # allow the next tick to retry
        raise
    return True
