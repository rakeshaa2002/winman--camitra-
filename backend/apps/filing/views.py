"""ITR Info, the lists of errors and warnings, challans, filing and what comes after it. No arithmetic here."""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from apps.computation import forms, services
from apps.computation.views import get_computation
from apps.core.exceptions import BusinessRuleError
from apps.core.views import require_firm

from . import alerts, chain, challans, checks, info, postfiling
from .models import Alert, Challan

UPLOADS = [MultiPartParser, FormParser, JSONParser]


@api_view(["GET", "PUT"])
def itr_info(request, pk):
    """The form's questions beyond the computation. PUT {"answers": {key: value}} with the ones that changed."""
    comp = get_computation(request, pk)
    if request.method == "PUT" and request.data.get("confirm_carried"):
        info.confirm_carried(comp)
    elif request.method == "PUT":
        changes = request.data.get("answers")
        if not isinstance(changes, dict):
            raise BusinessRuleError("Send answers: {key: value}.")
        info.save(comp, forms.decision(comp).form, changes)
    return Response(info.payload(comp, forms.decision(comp).form))


@api_view(["GET"])
def checks_csv(request, pk):
    comp, which = get_computation(request, pk), request.query_params.get("list")
    if which not in ("errors", "warnings"):
        raise BusinessRuleError("Choose the list: errors or warnings.")
    out = HttpResponse("\ufeff" + checks.as_csv(which, services.recalculate(comp)["checks"]), content_type="text/csv; charset=utf-8")
    out["Content-Disposition"] = f'attachment; filename="{which}-{comp.ay}-{comp.pk}.csv"'
    return out


# ---------------------------------------------------------------- challans
@api_view(["GET", "POST"])
def challan_list(request, pk):
    comp = get_computation(request, pk)
    if request.method == "POST":
        made = challans.prepare(comp, request.data.get("kind", ""), request.data.get("quarter") or "", request.data.get("demand_id"))
        return Response(challans.payload(made), status=status.HTTP_201_CREATED)
    return Response([challans.payload(c) for c in comp.challans.exclude(status="cancelled").select_related("demand", "computation__client")])


def _challan(request, pk, challan_id):
    comp = get_computation(request, pk)
    return comp, get_object_or_404(Challan.objects.select_related("demand", "computation__client"), pk=challan_id, computation=comp)


@api_view(["POST"])
def challan_paid(request, pk, challan_id):
    comp, challan = _challan(request, pk, challan_id)
    return Response(challans.payload(challans.record_paid(comp, challan, request.data, request.user)))


@api_view(["POST"])
def challan_crn(request, pk, challan_id):
    return Response(challans.payload(challans.set_crn(_challan(request, pk, challan_id)[1], request.data.get("crn"))))


@api_view(["POST"])
def challan_cancel(request, pk, challan_id):
    return Response(challans.payload(challans.cancel(_challan(request, pk, challan_id)[1])))


# ---------------------------------------------------------------- filing
@api_view(["GET", "POST"])
@parser_classes(UPLOADS)
def filing(request, pk):
    """GET: where the return stands. POST: it is filed; {verification, filed_on, ack_no, verified_on, file, as_it_stands}."""
    comp = get_computation(request, pk)
    if request.method == "POST":
        d = request.data
        chain.file_return(comp, request.user, d.get("verification") or "", services.parse_date(d.get("filed_on"), "Date of filing"), d.get("ack_no") or "",
                          services.parse_date(d.get("verified_on"), "Date of verification"), request.FILES.get("file"), d.get("as_it_stands") in (True, "true"))
    return Response(chain.payload(comp))


@api_view(["GET", "POST"])
def ereturn(request, pk):
    """GET: is anything holding the e-return back? POST {verification, aadhaar}: the file for the portal."""
    comp = get_computation(request, pk)
    if request.method == "POST":
        return Response(chain.make_ereturn(comp, request.data.get("verification") or "", request.data.get("aadhaar") or ""))
    found = services.recalculate(comp)
    held = [i["message"] for i in services.blockers_of(found["issues"])] + [f"{e['item']}: {e['error']}" for e in found["checks"]["errors"] if e["issue_id"] is None]
    return Response({"ready": not held, "blockers": held})


@api_view(["POST"])
@parser_classes(UPLOADS)
def acknowledgement(request, pk):
    """What came back later: {ack_no} and / or the PDF as file."""
    comp = get_computation(request, pk)
    if request.data.get("ack_no"):
        services.record_acknowledgement(comp, request.data["ack_no"])
    if request.FILES.get("file"):
        chain.store_acknowledgement(comp, request.FILES["file"])
    return Response(chain.payload(comp))


# ---------------------------------------------------------------- after filing
@api_view(["GET"])
def post_filing(request):
    q = request.query_params
    return Response(postfiling.queue(require_firm(request), q.get("show") or "all", q.get("ay") or ""))


@api_view(["POST"])
def filing_status(request, pk):
    comp = get_computation(request, pk)
    postfiling.add_status(comp, request.data.get("state", ""), services.parse_date(request.data.get("on"), "Date of the status"), request.data.get("note") or "")
    return Response(chain.payload(comp))


@api_view(["POST"])
@parser_classes(UPLOADS)
def intimation(request, pk):
    """{kind, dated, result: nil | refund | demand, amount, parts, reference, demand_reference, respond_by, note, file}. In a form, the parts are part_<key>."""
    comp, data = get_computation(request, pk), {k: request.data[k] for k in request.data if k != "file"}
    data.setdefault("parts", {k[5:]: v for k, v in data.items() if k.startswith("part_") and v})
    postfiling.record_intimation(comp, data, request.FILES.get("file"))
    return Response(chain.payload(comp), status=status.HTTP_201_CREATED)


@api_view(["POST"])
def close(request, pk):
    comp = get_computation(request, pk)
    new = postfiling.close(comp, request.data.get("route", ""), request.data.get("reason", ""), request.user, request.data.get("start_return") is True)
    return Response({**chain.payload(comp), "new_computation_id": new.id if new else None})


@api_view(["POST"])
def reopen(request, pk):
    comp = get_computation(request, pk)
    postfiling.reopen(comp, request.user)
    return Response(chain.payload(comp))


@api_view(["PUT"])
def remarks(request, pk):
    comp = get_computation(request, pk)
    postfiling.set_remarks(comp, request.data.get("remarks"))
    return Response(chain.payload(comp))


@api_view(["GET"])
def alert_list(request):
    waiting = Alert.objects.filter(firm=require_firm(request), computation__isnull=False, seen_at__isnull=True).select_related("computation__client")
    return Response([alerts.payload(a) for a in waiting])


@api_view(["POST"])
def alert_seen(request, alert_id):
    alert = get_object_or_404(Alert.objects.select_related("computation__client"), pk=alert_id, firm=require_firm(request), computation__isnull=False)
    alerts.seen(alert, request.user)
    return Response(status=status.HTTP_204_NO_CONTENT)
