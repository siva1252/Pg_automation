from apps.core.services import normalize_phone
from apps.rentals.models import Tenant


def match_tenant(phone: str) -> Tenant | None:
    """Find the tenant for a WhatsApp sender. Exact match on the normalised number."""
    phone = normalize_phone(phone)
    if not phone:
        return None
    return Tenant.objects.select_related("room", "room__pg").filter(phone=phone).first()
