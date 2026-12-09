from celery import shared_task

from .models import InboundMessage, InboundStatus
from .providers import get_provider
from .services import incoming_message_service, whatsapp_service


@shared_task
def process_inbound_message(inbound_id: int):
    return incoming_message_service.handle_inbound(inbound_id)


@shared_task
def sweep_unprocessed_inbound():
    """Fallback: anything stored by the worker but never processed (Celery was down)."""
    ids = list(InboundMessage.objects.filter(processing_status=InboundStatus.NEW).values_list("pk", flat=True)[:200])
    for pk in ids:
        incoming_message_service.handle_inbound(pk)
    return len(ids)


@shared_task
def send_outbound_message(message_id: int):
    """Used by "direct" providers (Meta Cloud API). Neonize sends from its own worker."""
    provider = get_provider()
    if provider.dispatch_mode != "direct":
        return None
    return whatsapp_service.process_outbound(message_id, provider)
