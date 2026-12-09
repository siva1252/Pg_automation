import json
import logging

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.rentals.models import RentRecord, Tenant

from . import serializers as s
from .services import control, waha_webhook

logger = logging.getLogger(__name__)


def _bad(exc):
    return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


@never_cache
@api_view(["GET"])
def connection_status(request):
    return Response(control.connection_snapshot())


@never_cache
@api_view(["GET"])
def qr_code(request):
    svg = control.qr_svg()
    if svg is None:
        return Response({"detail": "No QR code available."}, status=status.HTTP_404_NOT_FOUND)
    resp = HttpResponse(svg, content_type="image/svg+xml")
    resp["Cache-Control"] = "no-store"
    return resp


@api_view(["POST"])
def connection_control(request):
    ser = s.ControlSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        control.send_command(ser.validated_data["command"], request.user)
    except control.ControlError as exc:
        return _bad(exc)
    return Response({"detail": f"'{ser.validated_data['command']}' sent to the WhatsApp worker."},
                    status=status.HTTP_202_ACCEPTED)


@api_view(["POST"])
def test_message(request):
    ser = s.TestMessageSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    msg = control.send_test_message(ser.validated_data["phone"], ser.validated_data["text"], request.user)
    return Response({"id": msg.pk, "status": msg.status}, status=status.HTTP_202_ACCEPTED)


@api_view(["POST"])
def manual_message(request):
    ser = s.ManualMessageSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    tenant = get_object_or_404(Tenant, pk=ser.validated_data["tenant_id"])
    record = None
    if ser.validated_data.get("rent_record_id"):
        record = get_object_or_404(RentRecord, pk=ser.validated_data["rent_record_id"], tenant=tenant)
    try:
        msg = control.send_manual_message(tenant, ser.validated_data["text"], request.user, record)
    except control.ControlError as exc:
        return _bad(exc)
    return Response({"id": msg.pk, "status": msg.status}, status=status.HTTP_202_ACCEPTED)


@api_view(["POST"])
def automation(request):
    ser = s.AutomationSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    cfg = control.set_automation(ser.validated_data["action"], request.user)
    return Response({"automation_enabled": cfg.automation_enabled, "automation_paused": cfg.automation_paused})


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def meta_webhook(request):
    """Reserved URL for the future Meta Cloud API webhook (verification + events)."""
    return Response({"detail": f"Meta Cloud API webhook is not enabled. WHATSAPP_PROVIDER is "
                               f"{settings.WHATSAPP_PROVIDER}."}, status=status.HTTP_501_NOT_IMPLEMENTED)


@csrf_exempt
@require_POST
def waha_webhook_view(request):
    """Events from the WAHA container. Authenticated by HMAC, not by a login session."""
    if settings.WHATSAPP_PROVIDER != "waha":
        return JsonResponse({"detail": "WAHA is not the active provider."}, status=404)
    if not settings.WAHA_WEBHOOK_SECRET:
        logger.error("WAHA webhook called but WAHA_WEBHOOK_SECRET is not set; rejecting")
        return JsonResponse({"detail": "Webhook secret not configured."}, status=503)
    if not waha_webhook.signature_ok(request.body, request.headers.get("X-Webhook-Hmac")):
        logger.warning("WAHA webhook with a missing or wrong signature rejected")
        return JsonResponse({"detail": "Bad signature."}, status=403)
    try:
        body = json.loads(request.body)
    except ValueError:
        return JsonResponse({"detail": "Invalid JSON."}, status=400)
    note = waha_webhook.handle_event(body if isinstance(body, dict) else {})
    return JsonResponse({"ok": True, "note": note})
