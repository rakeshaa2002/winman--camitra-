"""Settings, change log, regime option and the pipeline of the firm. No arithmetic here."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.computation import services
from apps.computation.views import get_computation
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, User
from apps.core.views import ay_param, require_firm

from . import changes, finder, pipeline, regime_option
from . import settings as practice_settings
from .models import SCOPES


def _page(value) -> int:
    return int(value) if str(value or "").isdigit() else 1


@api_view(["GET", "PUT"])
def settings_page(request):
    """GET ?scope=&client=&computation=; PUT the same in the body with key and value (null: as the broader scope says)."""
    given = request.data if request.method == "PUT" else request.query_params
    firm, scope = require_firm(request), given.get("scope") or "firm"
    if scope not in dict(SCOPES):
        raise BusinessRuleError(f"Unknown scope '{scope}'.")
    comp = get_computation(request, given.get("computation")) if scope == "return" and str(given.get("computation") or "").isdigit() else None
    client = comp.client if comp else get_object_or_404(Client, pk=given["client"], firm=firm) if scope == "client" and str(given.get("client") or "").isdigit() else None
    if scope in ("return", "client") and client is None:
        raise BusinessRuleError(f"Say which {scope} this is for.")
    if request.method == "PUT":
        if "value" not in request.data:
            raise BusinessRuleError("Send a value, or null to take the setting away here.")
        practice_settings.put(request.user, scope, request.data.get("key", ""), request.data["value"], firm, client, comp)
    out = practice_settings.payload(request.user, scope, None if scope == "installation" else firm, client, comp)
    return Response({**out, "sheet": services.recalculate(comp)} if comp and request.method == "PUT" else out)


def _asked(request) -> dict:
    q = request.query_params
    return {"by": q.get("by", ""), "since": q.get("since", ""), "until": q.get("until", ""), "after_review": q.get("after_review") == "1"}


@api_view(["GET"])
def changes_list(request, pk):
    found = changes.summary(get_computation(request, pk), request.user, **_asked(request), page=_page(request.query_params.get("page")))
    return Response({k: v for k, v in found.items() if k != "all"})


@api_view(["GET"])
def changes_csv(request, pk):
    comp = get_computation(request, pk)
    out = HttpResponse("\ufeff" + changes.as_csv(changes.summary(comp, request.user, **_asked(request))["all"]), content_type="text/csv; charset=utf-8")
    out["Content-Disposition"] = f'attachment; filename="changes-{comp.ay}-{comp.pk}.csv"'
    return out


@api_view(["PUT", "DELETE"])
def option(request, pk):
    """The form a regime rests on: {regime, form, exercised_on, ack_no, from_ay, state, withdrawn_ay}."""
    comp = get_computation(request, pk)
    regime_option.record(comp, None if request.method == "DELETE" else dict(request.data))
    return Response(services.recalculate(comp))


@api_view(["GET"])
def search(request, pk):
    return Response(finder.search(get_computation(request, pk), request.query_params.get("q", "")))


@api_view(["GET"])
def where(request):
    """?q=, with ?computation= to be able to go there, or ?ay=&status= to only read it."""
    require_firm(request)
    q, pk = request.query_params, request.query_params.get("computation", "")
    return Response(finder.where(q.get("q", "")[:80], get_computation(request, pk) if pk.isdigit() else None, q.get("ay", ""), q.get("status", "")))


@api_view(["GET"])
def reference(request):
    require_firm(request)
    return Response(finder.reference(request.query_params.get("ay", ""), request.query_params.get("status", "")))


@api_view(["GET"])
def pipeline_list(request):
    q = request.query_params
    if q.get("ay") not in (None, "", "all"):
        ay_param(request)  # refuses what is no year
    return Response(pipeline.listing(require_firm(request), **{k: q.get(k, "") for k in ("ay", "phase", "owner", "form", "min_days", "q")}, page=_page(q.get("page"))))


@api_view(["GET", "POST"])
def pipeline_one(request, pk):
    """GET the way of one return. POST one of {owner_id}, {awaiting: what the client still has to give}, {resume: true}."""
    comp = get_computation(request, pk)
    if request.method == "POST":
        if "owner_id" in request.data:
            pipeline.assign(comp, get_object_or_404(User, pk=request.data["owner_id"], firm_id=comp.firm_id))
        elif "awaiting" in request.data:
            pipeline.await_client(comp, request.data["awaiting"])
        elif request.data.get("resume"):
            pipeline.resume(comp)
        else:
            raise BusinessRuleError("Send an owner, or what the return waits for.")
    return Response(pipeline.detail(comp))
