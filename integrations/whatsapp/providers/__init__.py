from django.conf import settings

from .base import WhatsAppProvider

_REGISTRY = {
    "neonize": "integrations.whatsapp.providers.neonize_provider.NeonizeProvider",
    "waha": "integrations.whatsapp.providers.waha_provider.WahaProvider",
    "meta": "integrations.whatsapp.providers.meta_provider.MetaCloudProvider",
}


def provider_class(name: str | None = None) -> type[WhatsAppProvider]:
    from django.utils.module_loading import import_string

    name = (name or settings.WHATSAPP_PROVIDER).lower()
    if name not in _REGISTRY:
        raise ValueError(f"Unknown WHATSAPP_PROVIDER '{name}'. Options: {', '.join(_REGISTRY)}")
    return import_string(_REGISTRY[name])


def get_provider(name: str | None = None) -> WhatsAppProvider:
    """A provider instance for *this* process. For Neonize this instance has no live
    client (only the worker has one); it is used for dispatch decisions."""
    return provider_class(name)()
