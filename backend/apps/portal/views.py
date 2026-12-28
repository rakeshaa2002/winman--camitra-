from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.core.views import ay_param, require_firm
from apps.imports.views import import_json

from . import services, vault
from .connector import connector
from .models import CredentialUse, PendingRequest, PortalCredential


def _client(request, client_id) -> Client:
    return get_object_or_404(Client, pk=client_id, firm=require_firm(request))


@api_view(["GET", "PUT", "DELETE"])
def credential(request, client_id):
    """Whether a login is saved, and every use of it. The password goes in here and never comes out."""
    client = _client(request, client_id)
    if request.method == "PUT":
        vault.save(client, str(request.data.get("username") or client.pan), str(request.data.get("password") or ""))
    cred = PortalCredential.objects.filter(client=client).select_related("updated_by").first()
    if request.method == "DELETE" and cred:
        cred.delete()
        cred = None
    uses = CredentialUse.objects.filter(client=client).select_related("user")[:50]
    return Response({
        "saved": cred is not None, "username": cred.username if cred else "", "saved_at": cred.updated_at if cred else None,
        "saved_by": cred.updated_by.username if cred and cred.updated_by_id else "", "can_store": vault.ready(), "connected": connector() is not None,
        "uses": [{"user": u.user.username if u.user_id else "Scheduled check", "purpose": u.purpose, "at": u.timestamp} for u in uses]})


@transaction.non_atomic_requests  # the log of the password's use has to stay even if the session fails
@api_view(["POST"])
def download(request, client_id):
    client = _client(request, client_id)
    got = services.download(client, ay_param(request), request.user, request.data.get("wanted") or [])
    return Response({**got, "imports": [import_json(i) for i in got["imports"]]}, status=status.HTTP_201_CREATED)


def _request_json(r: PendingRequest) -> dict:
    return {"id": r.id, "source": r.source, "source_label": r.get_source_display(), "client": {"id": r.client_id, "name": r.client.name, "pan": r.client.pan}, "ay": r.ay,
            "submitted_at": r.submitted_at, "status": r.status, "status_label": r.get_status_display(), "by_hand": r.by_hand, "reference": r.reference,
            "checked_at": r.checked_at, "note": r.note, "import_id": r.staged_id, "seen": r.seen}


@api_view(["GET", "POST"])
def pending(request):
    """GET: open requests and those that have arrived. POST {source, client_id, ay}: keep track of one placed on the portal by hand."""
    firm = require_firm(request)
    if request.method == "POST":
        services.ask(_client(request, request.data.get("client_id") or 0), ay_param(request), request.data.get("source") or "", request.data.get("reference") or "", by_hand=True)
    qs = PendingRequest.objects.filter(firm=firm, tds_return=None).select_related("client")
    if request.query_params.get("client"):
        qs = qs.filter(client_id=request.query_params["client"])
    return Response({"requests": [_request_json(r) for r in qs.exclude(status="cancelled")[:200]], "arrived": PendingRequest.objects.filter(firm=firm, status="ready", seen=False, tds_return=None).count()})


@api_view(["PATCH"])
def pending_one(request, pk):
    req = get_object_or_404(PendingRequest, pk=pk, firm=require_firm(request), tds_return=None)
    if request.data.get("status") == "cancelled":
        if req.status != "waiting":
            raise BusinessRuleError("Only a request that is still waiting can be cancelled.")
        req.status = "cancelled"
    if "seen" in request.data:
        req.seen = bool(request.data["seen"])
    req.save()
    return Response(_request_json(req))
