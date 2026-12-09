"""Neonize event handlers. They run on Neonize's own threads, so each handler
keeps its work short, uses its own DB connection, and never raises."""
from __future__ import annotations

import functools
import logging
import time
from datetime import datetime, timedelta, timezone as dt_tz

from django.db import close_old_connections
from django.utils import timezone

from apps.core.services import audit, notify_admin

from .. import bus
from ..models import ConnectionStatus, OutboundStatus, WhatsAppConnection
from ..services import incoming_message_service, whatsapp_service

logger = logging.getLogger(__name__)


def _safe(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        close_old_connections()
        try:
            return fn(*args, **kwargs)
        except Exception:  # noqa: BLE001 - an exception here would surface inside Go callbacks
            logger.exception("WhatsApp event handler %s failed", fn.__name__)
        finally:
            close_old_connections()
    return wrapper


def _update_connection(**fields):
    WhatsAppConnection.load()
    WhatsAppConnection.objects.filter(pk=1).update(updated_at=timezone.now(), **fields)


def register(client, worker) -> None:
    from neonize.events import (
        ConnectedEv, ConnectFailureEv, DisconnectedEv, LoggedOutEv, MessageEv, PairStatusEv, ReceiptEv,
        StreamReplacedEv, TemporaryBanEv,
    )
    from neonize.proto.Neonize_pb2 import Receipt

    provider = worker.provider

    @_safe
    def on_qr(_client, data):
        code = data.decode() if isinstance(data, (bytes, bytearray)) else str(data)
        bus.set_qr(code)  # short TTL in Redis only; never logged or stored in the DB
        _update_connection(status=ConnectionStatus.AWAITING_QR, last_error="")
        worker.pairing = True
        worker.last_qr_at = time.monotonic()

    @_safe
    def on_pair_status(_client, ev):
        if ev.Error:
            _update_connection(status=ConnectionStatus.ERROR, last_error=f"Pairing failed: {ev.Error}")
        else:
            audit("whatsapp.paired", actor_type="whatsapp_worker", phone_suffix=ev.ID.User[-4:])

    @_safe
    def on_connected(_client, _ev):
        bus.clear_qr()
        worker.pairing = False
        worker.on_connected()
        info = provider.get_connection_status()
        _update_connection(status=ConnectionStatus.CONNECTED, last_connected_at=timezone.now(), last_error="",
                           phone_number=info.phone_number, push_name=info.push_name[:120], has_session=True,
                           ban_expires_at=None)
        audit("whatsapp.connected", actor_type="whatsapp_worker")

    @_safe
    def on_disconnected(_client, _ev):
        _update_connection(status=ConnectionStatus.DISCONNECTED, last_disconnected_at=timezone.now())
        audit("whatsapp.disconnected", actor_type="whatsapp_worker")

    @_safe
    def on_logged_out(_client, ev):
        _update_connection(status=ConnectionStatus.LOGGED_OUT, has_session=False, desired_state="DISCONNECTED",
                           last_disconnected_at=timezone.now(), phone_number="",
                           last_error=f"Logged out by WhatsApp (reason {ev.Reason}).")
        worker.request_stop_client()
        notify_admin("WhatsApp was logged out",
                     "The linked device was removed or the session became invalid. Open the WhatsApp page and "
                     "scan a new QR code to reconnect.", level="WARNING", link="/whatsapp")

    @_safe
    def on_stream_replaced(_client, _ev):
        # Another client is using the same session. Stop instead of fighting over it.
        _update_connection(status=ConnectionStatus.CONFLICT, desired_state="DISCONNECTED",
                           last_error="Session opened by another client. This worker stopped its connection.")
        worker.request_stop_client()
        notify_admin("WhatsApp session in use elsewhere",
                     "Another process connected with the same WhatsApp session. Make sure only ONE WhatsApp "
                     "worker runs, then press Connect.", level="WARNING", link="/whatsapp")

    @_safe
    def on_temporary_ban(_client, ev):
        expires = timezone.now() + timedelta(seconds=ev.Expire) if ev.Expire else None
        _update_connection(status=ConnectionStatus.BANNED, ban_expires_at=expires, desired_state="DISCONNECTED",
                           last_error=f"Temporary ban (code {ev.Code}).")
        worker.request_stop_client()
        notify_admin("WhatsApp number temporarily banned",
                     f"WhatsApp restricted this number (code {ev.Code}). Automated sending stopped. "
                     "Reduce message volume and consider moving to the official Meta Cloud API.",
                     level="WARNING", link="/whatsapp")

    @_safe
    def on_connect_failure(_client, ev):
        _update_connection(status=ConnectionStatus.ERROR, last_error=f"Connect failure: {ev.Reason} {ev.Message}")

    @_safe
    def on_message(_client, ev):
        incoming = provider.process_incoming_message(ev)
        if incoming is None:
            return
        inbound = incoming_message_service.record_incoming(incoming)
        if inbound is None:
            return
        try:
            from ..tasks import process_inbound_message
            process_inbound_message.delay(inbound.pk)
        except Exception:  # noqa: BLE001 - Celery/Redis down: the periodic sweep will process it
            logger.warning("Could not queue inbound %s; it will be swept later", inbound.pk)

    receipt_map = {Receipt.ReceiptType.DELIVERED: OutboundStatus.DELIVERED,
                   Receipt.ReceiptType.READ: OutboundStatus.READ}

    @_safe
    def on_receipt(_client, ev):
        status = receipt_map.get(ev.Type)
        if status and ev.MessageIDs:
            ts = datetime.fromtimestamp(ev.Timestamp, tz=dt_tz.utc) if ev.Timestamp else timezone.now()
            whatsapp_service.apply_status_update(list(ev.MessageIDs), status, ts)

    # Keep strong references: neonize stores plain functions, and we want them alive with the worker.
    worker._handlers = [on_qr, on_pair_status, on_connected, on_disconnected, on_logged_out, on_stream_replaced,
                        on_temporary_ban, on_connect_failure, on_message, on_receipt]
    client.event.qr(on_qr)
    client.event(PairStatusEv)(on_pair_status)
    client.event(ConnectedEv)(on_connected)
    client.event(DisconnectedEv)(on_disconnected)
    client.event(LoggedOutEv)(on_logged_out)
    client.event(StreamReplacedEv)(on_stream_replaced)
    client.event(TemporaryBanEv)(on_temporary_ban)
    client.event(ConnectFailureEv)(on_connect_failure)
    client.event(MessageEv)(on_message)
    client.event(ReceiptEv)(on_receipt)
