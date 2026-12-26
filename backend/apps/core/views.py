from django.contrib.auth import authenticate
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import statuses
from .auth import tried_too_often
from .ay import parse_ay
from .exceptions import BusinessRuleError
from .models import AuditLog, Client
from .serializers import AuditLogSerializer, ClientSerializer, UserSerializer
from .services import clean_client_input


MOST = 5000  # lines of a list that is shown whole: more than a firm has, so that nothing is left out unsaid


def require_firm(request):
    if request.user.firm_id is None:
        raise BusinessRuleError("Your user is not attached to a firm.", status_code=403, code="no_firm")
    return request.user.firm


def ay_param(request, default="2026-27"):
    ay = request.query_params.get("ay") or default
    try:
        parse_ay(ay)
    except ValueError as exc:
        raise BusinessRuleError(str(exc)) from exc
    return ay


@api_view(["POST"])
@permission_classes([AllowAny])
def login(request):
    user = authenticate(username=request.data.get("username"), password=request.data.get("password"))
    if user is None:
        said = "Too many tries with this username. Wait 15 minutes, then try again." if tried_too_often(request.data.get("username")) else "Wrong username or password."
        return Response({"detail": said}, status=status.HTTP_400_BAD_REQUEST)
    token, _ = Token.objects.get_or_create(user=user)
    return Response({"token": token.key, "user": UserSerializer(user).data})


@api_view(["POST"])
def logout(request):
    Token.objects.filter(user=request.user).delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
def me(request):
    return Response(UserSerializer(request.user).data)


class ClientList(APIView):
    def get(self, request):
        firm = require_firm(request)
        qs = Client.objects.filter(firm=firm)
        q = request.query_params.get("q")
        if q:
            qs = qs.filter(name__icontains=q) | qs.filter(pan__icontains=q.upper())
        ser = ClientSerializer(qs.order_by("name")[:MOST], many=True, context={"ay": ay_param(request)})
        return Response(ser.data)

    def post(self, request):
        firm = require_firm(request)
        ser = ClientSerializer(data=request.data, context={"ay": ay_param(request)})
        ser.is_valid(raise_exception=True)
        data, warnings = clean_client_input(dict(ser.validated_data))
        if Client.objects.filter(firm=firm, pan=data["pan"]).exists():
            raise BusinessRuleError(f"A client with PAN {data['pan']} already exists.", code="duplicate_pan")
        client = Client.objects.create(firm=firm, **data)
        out = ClientSerializer(client, context={"ay": ay_param(request)}).data
        return Response({**out, "warnings": warnings}, status=status.HTTP_201_CREATED)


class ClientDetail(APIView):
    def get_object(self, request, pk):
        return get_object_or_404(Client, pk=pk, firm=require_firm(request))

    def get(self, request, pk):
        client = self.get_object(request, pk)
        return Response(ClientSerializer(client, context={"ay": ay_param(request)}).data)

    def patch(self, request, pk):
        client = self.get_object(request, pk)
        ser = ClientSerializer(client, data=request.data, partial=True, context={"ay": ay_param(request)})
        ser.is_valid(raise_exception=True)
        data, warnings = clean_client_input(dict(ser.validated_data), instance=client)
        if "pan" in data and Client.objects.filter(firm=client.firm, pan=data["pan"]).exclude(pk=client.pk).exists():
            raise BusinessRuleError(f"A client with PAN {data['pan']} already exists.", code="duplicate_pan")
        before = client.assessee_status
        for k, v in data.items():
            setattr(client, k, v)
        client.save()
        if client.assessee_status != before:
            from apps.computation.services import follow_status  # core does not know the other apps when it loads
            warnings = follow_status(client) + warnings
        out = ClientSerializer(client, context={"ay": ay_param(request)}).data
        return Response({**out, "warnings": warnings})


@api_view(["GET"])
def status_list(request):
    """Every assessee status with what the client form needs to know of it, and the heads of income in that year: `closed`
    is the reason the status cannot use the head, or ""."""
    from apps.computation import heads
    shut = heads.closed_to_each(ay_param(request))
    return Response([{"code": code, "label": s.label, "name_label": s.name, "date_label": s.born, "pan_letters": s.pan, "residences": s.residences, "hint": s.hint,
                      "heads": [{"code": head, "name": name, "closed": shut[code].get(head, "")} for head, name in heads.HEADS]}
                     for code, s in statuses.TABLE.items()])


@api_view(["GET"])
def client_audit(request, pk):
    client = get_object_or_404(Client, pk=pk, firm=require_firm(request))
    logs = AuditLog.objects.filter(model="core.Client", record_id=str(client.pk)).select_related("user")[:500]
    return Response(AuditLogSerializer(logs, many=True).data)
