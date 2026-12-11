"""JSON API for the React admin frontend. Admin (is_staff) users only, except login/csrf."""
from datetime import timedelta

from django.contrib.auth import authenticate, login, logout
from django.db.models import Count, OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.models import AdminNotification, AuditLog
from apps.core.services import audit
from apps.rentals import services as rent
from apps.rentals.models import OPEN_STATUSES, PG, RentRecord, RentStatus, RentStatusHistory, Room, Tenant
from apps.reminders.models import AutomationSettings, MessageTemplate, ReminderStep
from apps.reminders.templating import render
from integrations.whatsapp.models import InboundMessage, OutboundMessage, OutboundStatus
from integrations.whatsapp.services import control, whatsapp_service

from . import serializers as s


# ------------------------------------------------------------------ auth
def _user_payload(user):
    return {"id": user.pk, "username": user.username, "name": user.get_full_name() or user.username,
            "is_superuser": user.is_superuser}


@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def csrf(request):
    return Response({"detail": "ok"})


@api_view(["POST"])
@permission_classes([AllowAny])
def login_view(request):
    user = authenticate(request, username=request.data.get("username", ""),
                        password=request.data.get("password", ""))
    if user is None or not user.is_staff:
        return Response({"detail": "Username or password is incorrect."}, status=status.HTTP_400_BAD_REQUEST)
    login(request, user)
    audit("auth.login", actor=user)
    return Response(_user_payload(user))


@api_view(["POST"])
@permission_classes([AllowAny])
def logout_view(request):
    logout(request)
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
@permission_classes([AllowAny])
def me(request):
    if not (request.user.is_authenticated and request.user.is_staff):
        return Response({"detail": "Not logged in."}, status=status.HTTP_401_UNAUTHORIZED)
    return Response(_user_payload(request.user))


# ------------------------------------------------------------------ overview
@api_view(["GET"])
def overview(request):
    month = timezone.localdate().replace(day=1)
    counts = dict(RentRecord.objects.filter(period=month).values_list("status").annotate(c=Count("id")))
    month_records = RentRecord.objects.filter(period=month)
    claims = RentRecord.objects.filter(status=RentStatus.TENANT_CLAIMS_PAID).select_related(
        "tenant", "tenant__room", "tenant__room__pg")[:10]
    today = timezone.localdate()
    return Response({
        "month": month,
        "status_counts": {value: counts.get(value, 0) for value, _ in RentStatus.choices},
        "expected_amount": sum(r.amount for r in month_records),
        "collected_amount": sum(r.amount for r in month_records if r.status == RentStatus.PAID),
        "active_tenants": Tenant.objects.filter(is_active=True).count(),
        "tenants_without_consent": Tenant.objects.filter(is_active=True, whatsapp_consent=False).count(),
        "overdue": RentRecord.objects.filter(status__in=[RentStatus.PENDING, RentStatus.NO_RESPONSE],
                                             due_date__lt=today).count(),
        "promises_due": RentRecord.objects.filter(status=RentStatus.PAYMENT_PROMISED,
                                                  promised_date__lte=today).count(),
        "claims": s.RentRecordSerializer(claims, many=True).data,
        "whatsapp": control.connection_snapshot(),
    })


@api_view(["GET"])
def nav_counts(request):
    return Response({
        "claims": RentRecord.objects.filter(status=RentStatus.TENANT_CLAIMS_PAID).count(),
        "uncertain": OutboundMessage.objects.filter(status=OutboundStatus.UNCERTAIN).count(),
        "unread": AdminNotification.objects.filter(is_read=False).count(),
    })


# ------------------------------------------------------------------ properties / tenants
@api_view(["GET", "PATCH"])
def pg_details(request):
    """The one PG this installation manages."""
    pg = PG.load()
    if request.method == "PATCH":
        ser = s.PGSerializer(pg, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        audit("pg.updated", pg, actor=request.user, **{k: str(v) for k, v in ser.validated_data.items()})
    data = s.PGSerializer(pg).data
    rooms = Room.objects.annotate(occ=Count("tenants", filter=Q(tenants__is_active=True)))
    data.update(room_count=rooms.count(), bed_count=sum(r.capacity for r in rooms),
                occupied_beds=sum(min(r.occ, r.capacity) for r in rooms),
                tenant_count=Tenant.objects.filter(is_active=True).count())
    return Response(data)


class RoomViewSet(viewsets.ModelViewSet):
    serializer_class = s.RoomSerializer

    def get_queryset(self):
        return (Room.objects.prefetch_related("tenants")
                .annotate(occupants=Count("tenants", filter=Q(tenants__is_active=True)))
                .order_by("number"))

    def perform_create(self, serializer):
        audit("room.created", serializer.save(pg=PG.load()), actor=self.request.user)

    def perform_update(self, serializer):
        audit("room.updated", serializer.save(), actor=self.request.user)

    def destroy(self, request, *args, **kwargs):
        if Tenant.objects.filter(room=self.get_object()).exists():
            return Response({"detail": "Tenants (current or past) are linked to this room. Move them first."},
                            status=status.HTTP_400_BAD_REQUEST)
        return super().destroy(request, *args, **kwargs)


class TenantViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                    mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Prefer "moved out" (is_active=False): it keeps rent history. Deleting erases the tenant's rent
    records too, so only a superuser can do it; WhatsApp message logs are kept (tenant set to empty)."""

    serializer_class = s.TenantSerializer

    def get_queryset(self):
        month = timezone.localdate().replace(day=1)
        this_month = RentRecord.objects.filter(tenant=OuterRef("pk"), period=month)
        qs = Tenant.objects.select_related("room").annotate(
            current_record=Subquery(this_month.values("pk")[:1]),
            current_status=Subquery(this_month.values("status")[:1]),
        )
        p = self.request.query_params
        if p.get("q"):
            qs = qs.filter(Q(name__icontains=p["q"]) | Q(phone__icontains=p["q"]) | Q(room__number__iexact=p["q"]))
        if p.get("active") in ("true", "false"):
            qs = qs.filter(is_active=p["active"] == "true")
        if p.get("room"):
            qs = qs.filter(room_id=p["room"])
        if p.get("status"):
            qs = qs.filter(current_status=p["status"])
        return qs.order_by("name")

    @action(detail=True)
    def summary(self, request, pk=None):
        """Numbers for the tenant profile header."""
        tenant = self.get_object()
        records = list(tenant.rent_records.all())
        paid = [r for r in records if r.status == RentStatus.PAID]
        today = timezone.localdate()
        open_recs = [r for r in records if r.status in OPEN_STATUSES and r.period <= today]
        on_time = [r for r in paid if r.paid_on and r.paid_on <= r.due_date]
        last = max(paid, key=lambda r: r.paid_on or r.period, default=None)
        return Response({
            "total_paid": sum(r.amount for r in paid),
            "outstanding": sum(r.amount for r in open_recs),
            "open_months": len(open_recs),
            "months_paid": len(paid),
            "on_time_rate": round(len(on_time) * 100 / len(paid)) if paid else None,
            "last_payment": s.RentRecordSerializer(last).data if last else None,
        })

    @action(detail=True)
    def conversation(self, request, pk=None):
        """WhatsApp chat with this tenant, oldest first."""
        tenant = self.get_object()
        out = [{"direction": "out", "at": m.sent_at or m.created_at, **s.OutboundSerializer(m).data}
               for m in OutboundMessage.objects.filter(tenant=tenant).order_by("-created_at")[:150]]
        inc = [{"direction": "in", "at": m.received_at, **s.InboundSerializer(m).data}
               for m in InboundMessage.objects.filter(tenant=tenant).order_by("-received_at")[:150]]
        # On a tie (same second), the tenant's message comes before our automatic answer to it.
        items = sorted(out + inc, key=lambda x: (x["at"], x["direction"] == "out"))
        return Response(items[-200:])

    @action(detail=True, methods=["post"])
    def message(self, request, pk=None):
        ser = s.MessageTextSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        tenant = self.get_object()
        try:
            control.send_manual_message(tenant, ser.validated_data["text"], request.user,
                                        rent.current_open_record(tenant))
        except control.ControlError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"queued": True})

    @action(detail=True)
    def activity(self, request, pk=None):
        """Everything that happened: status changes on every month, plus profile changes."""
        tenant = self.get_object()
        items = [{"kind": "status", "at": h.created_at, "month": h.rent_record.period,
                  "rent_record": h.rent_record_id, **s.HistorySerializer(h).data}
                 for h in RentStatusHistory.objects.filter(rent_record__tenant=tenant)
                 .select_related("rent_record", "changed_by", "inbound_message")[:300]]
        labels = {"tenant.created": "Tenant added", "tenant.updated": "Profile updated",
                  "tenant.whatsapp_opt_out": "Opted out of WhatsApp (replied STOP)"}
        for a in AuditLog.objects.filter(object_type="Tenant", object_id=str(tenant.pk)).select_related("actor")[:100]:
            changes = ", ".join(f"{k}: {v[0]} → {v[1]}" for k, v in a.details.items() if isinstance(v, list) and len(v) == 2)
            items.append({"kind": "profile", "at": a.created_at, "id": f"a{a.pk}",
                          "title": labels.get(a.action, a.action), "note": changes,
                          "changed_by": str(a.actor) if a.actor else a.actor_type.title()})
        items.sort(key=lambda x: x["at"], reverse=True)
        return Response(items)

    def perform_create(self, serializer):
        tenant = serializer.save()
        audit("tenant.created", tenant, actor=self.request.user)
        # Create the current month's rent record right away so the tenant shows up in rent review.
        rent.ensure_records_for_month()

    def destroy(self, request, *args, **kwargs):
        if not request.user.is_superuser:
            return Response({"detail": "Only the owner account can delete a tenant. Mark them as moved out instead."},
                            status=403)
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        audit("tenant.deleted", instance, actor=self.request.user, name=instance.name, phone=instance.phone,
              rent_records=instance.rent_records.count())
        instance.delete()

    def perform_update(self, serializer):
        before = {f: getattr(serializer.instance, f)
                  for f in ("whatsapp_consent", "messages_stopped", "excluded_from_reminders",
                            "reminders_paused_until", "is_active", "monthly_rent")}
        tenant = serializer.save()
        changes = {f: [str(v), str(getattr(tenant, f))] for f, v in before.items() if getattr(tenant, f) != v}
        audit("tenant.updated", tenant, actor=self.request.user, **changes)


# ------------------------------------------------------------------ rent
class RentRecordViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                        viewsets.GenericViewSet):
    def get_serializer_class(self):
        return s.RentRecordDetailSerializer if self.action == "retrieve" else s.RentRecordSerializer

    def get_queryset(self):
        return self._filter(self.request.query_params)

    @staticmethod
    def _filter(p, by_status=True):
        qs = RentRecord.objects.select_related("tenant", "tenant__room", "verified_by")
        if by_status and p.get("status") and p["status"] != "ALL":
            qs = qs.filter(status=p["status"])
        if p.get("month"):  # YYYY-MM
            try:
                y, m = (int(x) for x in p["month"].split("-"))
                qs = qs.filter(period__year=y, period__month=m)
            except ValueError:
                pass
        if p.get("q"):
            qs = qs.filter(Q(tenant__name__icontains=p["q"]) | Q(tenant__phone__icontains=p["q"])
                           | Q(tenant__room__number__iexact=p["q"]))
        if p.get("tenant"):
            qs = qs.filter(tenant_id=p["tenant"])
        return qs.order_by("-period", "tenant__name")

    def perform_update(self, serializer):
        record = serializer.save()
        audit("rent.edited", record, actor=self.request.user, amount=str(record.amount),
              due_date=str(record.due_date))

    def _detail(self, record):
        record = self.get_queryset().get(pk=record.pk)
        return Response(s.RentRecordDetailSerializer(record).data)

    @action(detail=True, methods=["post"], url_path="record-payment")
    def record_payment(self, request, pk=None):
        ser = s.RecordPaymentSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        record = self.get_object()
        if record.status == RentStatus.PAID:
            return Response({"detail": "This rent is already recorded as paid."}, status=status.HTTP_400_BAD_REQUEST)
        return self._detail(rent.admin_mark_paid(record, request.user, d["remarks"], paid_on=d.get("paid_on"),
                                                 method=d["method"], reference=d["reference"]))

    @action(detail=True, methods=["post"], url_path="mark-paid")
    def mark_paid(self, request, pk=None):
        """Older name for record-payment, kept for compatibility."""
        return self.record_payment(request, pk)

    @action(detail=True, methods=["post"], url_path="set-promise")
    def set_promise(self, request, pk=None):
        ser = s.PromiseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            record = rent.admin_set_promise(self.get_object(), request.user, ser.validated_data["promised_date"],
                                            ser.validated_data["remarks"])
        except rent.StatusChangeNotAllowed as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return self._detail(record)

    @action(detail=False)
    def counts(self, request):
        """How many records per status, for the tabs (respects the month and search filters)."""
        qs = self._filter(self.request.query_params, by_status=False)
        rows = qs.order_by().values("status").annotate(n=Count("id"))
        data = {r["status"]: r["n"] for r in rows}
        data["ALL"] = sum(data.values())
        return Response(data)

    @action(detail=True, methods=["post"], url_path="keep-pending")
    def keep_pending(self, request, pk=None):
        ser = s.RentActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        record = self.get_object()
        if record.status == RentStatus.PAID and not request.user.is_superuser:
            return Response({"detail": "Only a superuser can reopen a verified payment."},
                            status=status.HTTP_403_FORBIDDEN)
        return self._detail(rent.admin_keep_pending(record, request.user, ser.validated_data["remarks"]))

    @action(detail=True, methods=["post"])
    def remark(self, request, pk=None):
        ser = s.RentActionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return self._detail(rent.admin_add_remark(self.get_object(), request.user, ser.validated_data["remarks"]))

    @action(detail=True, methods=["post"])
    def message(self, request, pk=None):
        ser = s.MessageTextSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        record = self.get_object()
        try:
            control.send_manual_message(record.tenant, ser.validated_data["text"], request.user, record)
        except control.ControlError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return self._detail(record)

    @action(detail=False, methods=["post"], url_path="generate-month")
    def generate_month(self, request):
        created = rent.ensure_records_for_month()
        audit("rent.month_generated", actor=request.user, created=created)
        return Response({"created": created})


# ------------------------------------------------------------------ reminders config
class MessageTemplateViewSet(viewsets.ModelViewSet):
    serializer_class = s.MessageTemplateSerializer
    queryset = MessageTemplate.objects.order_by("name")

    def destroy(self, request, *args, **kwargs):
        tpl = self.get_object()
        if s.MessageTemplateSerializer(tpl).data["is_system"]:
            return Response({"detail": "System templates are used by automatic replies and can't be deleted."},
                            status=status.HTTP_400_BAD_REQUEST)
        if ReminderStep.objects.filter(template=tpl).exists():
            return Response({"detail": "A reminder step uses this template."}, status=status.HTTP_400_BAD_REQUEST)
        return super().destroy(request, *args, **kwargs)

    @action(detail=False, methods=["post"])
    def preview(self, request):
        """Render (possibly unsaved) template text the way a tenant would see it."""
        from apps.reminders.templating import context_for
        from integrations.whatsapp.providers.base import with_numbered_options

        body = str(request.data.get("body", ""))
        options = request.data.get("options") or []
        record = RentRecord.objects.select_related("tenant", "tenant__room", "tenant__room__pg").first()
        if record:
            ctx = context_for(record.tenant, record)
            if not ctx["promised_date"]:
                ctx["promised_date"] = (record.due_date + timedelta(days=5)).strftime("%d-%m-%Y")
        else:
            ctx = context_for() | {"tenant_name": "Ravi Kumar", "room_number": "101", "pg_name": "Green PG",
                                   "rent_amount": "8,500", "due_date": "05-01-2027", "month": "January 2027",
                                   "promised_date": "10-01-2027"}
        tmp = MessageTemplate(body=body, options=options if isinstance(options, list) else [])
        try:
            text, opts = render(tmp, **ctx)
        except (ValueError, IndexError) as exc:
            return Response({"detail": f"Template error: {exc}"}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"text": with_numbered_options(text, opts)})


class ReminderStepViewSet(viewsets.ModelViewSet):
    serializer_class = s.ReminderStepSerializer
    queryset = ReminderStep.objects.select_related("template")


@api_view(["GET", "PATCH"])
def automation_settings(request):
    cfg = AutomationSettings.load()
    if request.method == "PATCH":
        ser = s.AutomationSettingsSerializer(cfg, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        audit("automation.settings_changed", cfg, actor=request.user, **{k: str(v) for k, v in
                                                                          ser.validated_data.items()})
    return Response(s.AutomationSettingsSerializer(cfg).data)


# ------------------------------------------------------------------ messages / notifications
class OutboundViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = s.OutboundSerializer

    def get_queryset(self):
        qs = OutboundMessage.objects.select_related("tenant")
        p = self.request.query_params
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        if p.get("type"):
            qs = qs.filter(message_type=p["type"])
        return qs

    @action(detail=True, methods=["post"], url_path="mark-sent")
    def mark_sent(self, request, pk=None):
        msg = get_object_or_404(OutboundMessage, pk=pk)
        if msg.status != OutboundStatus.UNCERTAIN:
            return Response({"detail": "Only uncertain messages can be marked as sent."},
                            status=status.HTTP_400_BAD_REQUEST)
        whatsapp_service.mark_uncertain_as_sent(msg, request.user)
        return Response(s.OutboundSerializer(msg).data)

    @action(detail=True, methods=["post"])
    def resend(self, request, pk=None):
        msg = get_object_or_404(OutboundMessage, pk=pk)
        if msg.status not in (OutboundStatus.UNCERTAIN, OutboundStatus.FAILED, OutboundStatus.SKIPPED):
            return Response({"detail": "Only failed, skipped or uncertain messages can be resent."},
                            status=status.HTTP_400_BAD_REQUEST)
        whatsapp_service.resend(msg, request.user)
        return Response(s.OutboundSerializer(msg).data)


class InboundViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = s.InboundSerializer

    def get_queryset(self):
        qs = InboundMessage.objects.select_related("tenant")
        if self.request.query_params.get("status"):
            qs = qs.filter(processing_status=self.request.query_params["status"])
        return qs


class NotificationViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = s.NotificationSerializer

    def get_queryset(self):
        qs = AdminNotification.objects.all()
        if self.request.query_params.get("unread") == "true":
            qs = qs.filter(is_read=False)
        return qs

    @action(detail=False, methods=["post"], url_path="mark-all-read")
    def mark_all_read(self, request):
        n = AdminNotification.objects.filter(is_read=False).update(is_read=True)
        return Response({"updated": n})

    @action(detail=True, methods=["post"], url_path="read")
    def read(self, request, pk=None):
        AdminNotification.objects.filter(pk=pk).update(is_read=True)
        return Response(status=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ daily report
@api_view(["GET"])
def report_preview(request):
    """The daily report exactly as it would be emailed now (HTML)."""
    from django.http import HttpResponse

    from apps.reminders.reports import render_report
    subject, _text, html = render_report()
    if request.query_params.get("format") == "json":
        return Response({"subject": subject, "html": html})
    return HttpResponse(html, content_type="text/html; charset=utf-8")


@api_view(["POST"])
def report_send(request):
    """Email the daily report now, to the admin addresses (or the logged-in user's email)."""
    from django.conf import settings as dj

    from apps.reminders.reports import send_report
    to = dj.ADMIN_NOTIFICATION_EMAILS or ([request.user.email] if request.user.email else [])
    if not to:
        return Response({"detail": "No admin email set. Add ADMIN_NOTIFICATION_EMAILS to .env."}, status=400)
    try:
        send_report(to)
    except Exception as exc:  # noqa: BLE001 - surface SMTP problems to the admin
        return Response({"detail": f"Email failed: {exc}"}, status=502)
    audit("report.sent_manually", None, actor=request.user, to=",".join(to))
    return Response({"sent_to": to})
