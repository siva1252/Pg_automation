from datetime import timedelta

from django.utils import timezone

from .models import AutomationSettings, MessageTemplate


class _SafeDict(dict):
    """Leave unknown placeholders as-is instead of raising KeyError."""

    def __missing__(self, key):
        return "{" + key + "}"


def context_for(tenant=None, record=None) -> dict:
    from apps.rentals.models import PG
    pg = PG.load()
    ctx = {"pg_name": pg.name, "pg_phone": pg.phone, "upi_id": pg.upi_id}
    if tenant is not None:
        ctx.update(tenant_name=tenant.name, room_number=tenant.room.number)
    if record is not None:
        ctx.update(
            rent_amount=f"{record.amount:,.0f}",
            due_date=record.due_date.strftime("%d-%m-%Y"),
            month=record.period.strftime("%B %Y"),
            promised_date=record.promised_date.strftime("%d-%m-%Y") if record.promised_date else "",
        )
    max_days = AutomationSettings.load().promise_max_days_ahead
    ctx["max_promise_date"] = (timezone.localdate() + timedelta(days=max_days)).strftime("%d-%m-%Y")
    return ctx


def render(template: MessageTemplate | str, **ctx) -> tuple[str, list]:
    """Return (text, options). Options are appended as a numbered list so the text
    also works on providers without interactive buttons."""
    if isinstance(template, str):
        template = MessageTemplate.objects.get(key=template)
    text = template.body.format_map(_SafeDict(ctx)).strip()
    return text, list(template.options or [])


def render_key(key: str, tenant=None, record=None) -> tuple[str, list]:
    return render(key, **context_for(tenant, record))
