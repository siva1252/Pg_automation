"""All rent status changes go through this module so they are validated and audited.

Rule enforced here: only an admin can set a record to PAID. A WhatsApp reply
can at most move it to TENANT_CLAIMS_PAID.
"""
import calendar
from datetime import date

from django.db import transaction
from django.utils import timezone

from apps.core.services import audit

from .models import OPEN_STATUSES, PaymentMethod, RentRecord, RentStatus, RentStatusHistory, Tenant

Source = RentStatusHistory.Source


class StatusChangeNotAllowed(Exception):
    pass


def _change(record: RentRecord, to_status: str, *, source: str, user=None, note: str = "",
            inbound=None, extra_fields: dict | None = None) -> RentRecord:
    if to_status == RentStatus.PAID and source != Source.ADMIN:
        raise StatusChangeNotAllowed("Only an admin can mark rent as Paid.")
    if record.status == RentStatus.PAID and source != Source.ADMIN:
        raise StatusChangeNotAllowed("Record is already verified as Paid.")

    with transaction.atomic():
        record = RentRecord.objects.select_for_update().get(pk=record.pk)
        from_status = record.status
        record.status = to_status
        for k, v in (extra_fields or {}).items():
            setattr(record, k, v)
        record.save()
        RentStatusHistory.objects.create(
            rent_record=record, from_status=from_status, to_status=to_status,
            source=source, changed_by=user, note=note, inbound_message=inbound,
        )
        audit("rent.status_changed", record, actor=user,
              actor_type="tenant" if source == Source.TENANT_WHATSAPP else "system",
              from_status=from_status, to_status=to_status, note=note)
    return record


def tenant_claims_paid(record, *, inbound=None):
    return _change(record, RentStatus.TENANT_CLAIMS_PAID, source=Source.TENANT_WHATSAPP, inbound=inbound,
                   note="Tenant replied 'Already Paid' on WhatsApp.",
                   extra_fields={"tenant_responded_at": timezone.now()})


def tenant_promises(record, promised: date, *, inbound=None):
    return _change(record, RentStatus.PAYMENT_PROMISED, source=Source.TENANT_WHATSAPP, inbound=inbound,
                   note=f"Tenant promised to pay by {promised:%d-%m-%Y}.",
                   extra_fields={"promised_date": promised, "tenant_responded_at": timezone.now()})


def mark_no_response(record):
    return _change(record, RentStatus.NO_RESPONSE, source=Source.SYSTEM,
                   note="Reminder sent, no reply from tenant yet.")


def admin_mark_paid(record, user, remarks: str = "", *, paid_on: date | None = None, method: str = "",
                    reference: str = ""):
    """Admin records the payment. The only way a record becomes PAID."""
    paid_on = paid_on or timezone.localdate()
    how = " ".join(x for x in [dict(PaymentMethod.choices).get(method, ""), reference and f"ref {reference}"] if x)
    note = f"Payment received on {paid_on:%d-%m-%Y}" + (f" via {how}" if how else "") + "."
    if remarks:
        note += f" {remarks}"
    record = _change(record, RentStatus.PAID, source=Source.ADMIN, user=user, note=note,
                     extra_fields={"verified_by": user, "verified_at": timezone.now(),
                                   "verification_remarks": remarks, "paid_on": paid_on,
                                   "payment_method": method, "payment_reference": reference,
                                   "promised_date": None})
    # Stop anything still queued for this month only. Future months are separate records.
    from integrations.whatsapp.services.whatsapp_service import cancel_pending_for_record
    cancel_pending_for_record(record, reason="Rent verified as Paid by admin.")
    _resolve_alerts(record)
    return record


def _resolve_alerts(record):
    """The admin has acted on this record, so its open alerts are handled."""
    from apps.core.models import AdminNotification
    AdminNotification.objects.filter(link=f"/rent/{record.pk}", is_read=False).update(is_read=True)


def admin_set_promise(record, user, promised: date, remarks: str = ""):
    """Tenant told the admin (phone / in person) when they'll pay. Reminders follow that date."""
    if record.status == RentStatus.PAID:
        raise StatusChangeNotAllowed("This rent is already paid.")
    if promised < timezone.localdate():
        raise StatusChangeNotAllowed("The promised date can't be in the past.")
    record = _change(record, RentStatus.PAYMENT_PROMISED, source=Source.ADMIN, user=user,
                     note=f"Admin recorded a promise to pay by {promised:%d-%m-%Y}." + (f" {remarks}" if remarks else ""),
                     extra_fields={"promised_date": promised})
    from integrations.whatsapp.services.whatsapp_service import cancel_pending_for_record
    cancel_pending_for_record(record, reason="Admin recorded a promised date.")
    _resolve_alerts(record)
    return record


def admin_keep_pending(record, user, remarks: str = "", *, notify_tenant: bool = True):
    """Admin rejects a payment claim (or resets a promise). Reminders resume.

    When the tenant had said "Already Paid", they are told on WhatsApp that the money
    hasn't arrived, with the options to answer again.
    """
    record.refresh_from_db(fields=["status"])
    was_claim = record.status == RentStatus.TENANT_CLAIMS_PAID
    _resolve_alerts(record)
    record = _change(record, RentStatus.PENDING, source=Source.ADMIN, user=user,
                     note=remarks or ("Admin checked: payment not received." if was_claim
                                      else "Admin set the rent back to Pending."),
                     extra_fields={"verification_remarks": remarks, "promised_date": None, "verified_by": None,
                                   "verified_at": None, "paid_on": None, "payment_method": "",
                                   "payment_reference": ""})
    if was_claim and notify_tenant:
        _send_claim_rejected(record, user)
    return record


def _send_claim_rejected(record, user):
    from integrations.whatsapp.models import MessageType
    from integrations.whatsapp.services.whatsapp_service import enqueue
    from apps.reminders.templating import render_key

    tenant = record.tenant
    if not tenant.is_active or not tenant.whatsapp_consent or tenant.messages_stopped:
        return
    text, options = render_key("claim_rejected", tenant=tenant, record=record)
    change = record.history.order_by("-pk").first()
    enqueue(to_phone=tenant.phone, message_type=MessageType.MANUAL, body=text, options=options, tenant=tenant,
            rent_record=record, created_by=user, idempotency_key=f"claim_rejected:{record.pk}:{change.pk}",
            context={"template": "claim_rejected"})


def admin_add_remark(record, user, remarks: str):
    record.verification_remarks = remarks
    record.save(update_fields=["verification_remarks", "updated_at"])
    audit("rent.remark_added", record, actor=user, remarks=remarks)
    return record


def current_open_record(tenant: Tenant) -> RentRecord | None:
    """The rent record a tenant's WhatsApp reply refers to.

    The oldest open record whose month has started: an old unpaid month is
    settled before the current one.
    """
    today = timezone.localdate()
    return (RentRecord.objects.filter(tenant=tenant, status__in=OPEN_STATUSES, period__lte=today)
            .order_by("period").first())


def due_date_for(period: date, due_day: int) -> date:
    last = calendar.monthrange(period.year, period.month)[1]
    return period.replace(day=min(max(due_day, 1), last))


def ensure_records_for_month(period: date | None = None) -> int:
    """Create this month's rent record for every active tenant. Idempotent."""
    period = (period or timezone.localdate()).replace(day=1)
    created = 0
    for tenant in Tenant.objects.filter(is_active=True):
        _, was_created = RentRecord.objects.get_or_create(
            tenant=tenant, period=period,
            defaults={"amount": tenant.monthly_rent, "due_date": due_date_for(period, tenant.due_day)},
        )
        created += int(was_created)
    return created
