from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.computation.engine import Engine
from apps.computation.views import get_computation
from apps.core.ay import parse_ay
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.core.views import ay_param, require_firm

from . import ais, comparison, form16, form26as, rollover, staging  # noqa: F401  (the importers register themselves)
from .models import KINDS, Form26ASEntry, StagedImport

OPEN_TO_ALL = ("", *(k for k, _ in KINDS))  # the files of GST and TDS have screens and rights of their own

NOT_TRACES = ("This certificate was made by the employer's own software, not by TRACES. Such layouts differ, so some figures may have been read from the wrong line. "
              "Check every figure against the PDF.")


def import_json(imp: StagedImport, with_items=False) -> dict:
    out = {
        "id": imp.id, "kind": imp.kind, "kind_label": imp.get_kind_display() or "Not opened yet", "original_name": imp.original_name, "batch": imp.batch,
        "status": imp.status, "status_label": imp.get_status_display(), "error": imp.error, "ay": imp.ay, "as_of": imp.as_of,
        "client": {"id": imp.client_id, "name": imp.client.name, "pan": imp.client.pan} if imp.client_id else None,
        "employee_pan": imp.employee_pan, "tan": imp.tan, "is_traces": imp.is_traces, "ocr_used": imp.ocr_used,
        "notice": NOT_TRACES if imp.kind == "FORM16" and not imp.is_traces and imp.status in ("parsed", "unmatched") else staging.IMPORTERS[imp.kind].notice(imp) if imp.kind else "",
        "source_return_id": imp.source_return_id,
        "password_used": imp.password_used, "pages": imp.pages, "computation_id": imp.computation_id,
        "block_row_id": imp.block_row_id, "document_id": imp.document_id, "created_at": imp.created_at,
        "page_images": [{**p, "url": f"/api/imports/{imp.id}/pages/{p['page']}"} for p in imp.page_images],
        "every_item_ticked": bool(imp.kind and staging.IMPORTERS[imp.kind].ticked), "exceptions": imp.exceptions,
    }
    items = list(imp.items.all())
    out["items_total"] = len(items)
    out["items_checked"] = sum(1 for f in items if f.accepted or f.dropped)
    if with_items:
        out["reasons"] = staging.REASONS
        out["items"] = [{"key": f.key, "group": f.group, "label": f.label, "kind": f.kind, "value": f.value, "data": f.data, "extracted_text": f.extracted_text,
                         "page": f.page, "bbox": f.bbox, "confidence": str(f.confidence), "method": f.method,
                         "accepted": f.accepted, "corrected": f.corrected, "dropped": f.dropped, "enter": f.enter} for f in items]
    return out


def _get(request, pk) -> StagedImport:
    return get_object_or_404(StagedImport.objects.select_related("client"), pk=pk, firm=require_firm(request), registration=None, tds_tan=None, kind__in=OPEN_TO_ALL)


def _client(request, client_id) -> Client:
    return get_object_or_404(Client, pk=client_id, firm=require_firm(request))


def _ay(value: str) -> str:
    if value:
        try:
            parse_ay(value)
        except ValueError as exc:
            raise BusinessRuleError(str(exc)) from exc
    return value or ""


@api_view(["GET", "POST"])
def imports(request):
    """POST files (or pasted text) of any kind: what each one is, is found out from its contents unless `kind` says so."""
    firm = require_firm(request)
    if request.method == "GET":
        qs = StagedImport.objects.filter(firm=firm, registration=None, tds_tan=None, kind__in=OPEN_TO_ALL).select_related("client").prefetch_related("items")
        asked = request.query_params
        qs = qs.filter(status=asked["status"]) if asked.get("status") else qs.exclude(status="discarded")
        for param, column in (("client", "client_id"), ("kind", "kind"), ("ay", "ay")):
            if asked.get(param):
                qs = qs.filter(**{column: asked[param]})
        return Response([import_json(i) for i in qs[:300]])
    files = request.FILES.getlist("files") or request.FILES.getlist("file")
    client = _client(request, request.data["client_id"]) if request.data.get("client_id") else None
    done = staging.upload(firm, files, client, _ay(request.data.get("ay")), request.data.get("password") or "", request.data.get("kind") or "", request.data.get("text") or "")
    return Response([import_json(i) for i in done], status=status.HTTP_201_CREATED)


@api_view(["GET", "PATCH"])
def import_detail(request, pk):
    imp = _get(request, pk)
    if request.method == "PATCH":
        if "client_id" in request.data:
            imp = staging.set_client(imp, _client(request, request.data["client_id"]))
        if "ay" in request.data or "as_of" in request.data:
            imp = staging.set_details(imp, _ay(request.data.get("ay")), request.data.get("as_of") or "")
        if "items" in request.data:
            changes = request.data["items"]
            if not isinstance(changes, list):
                raise BusinessRuleError("'items' is a list of {key, value?, accepted?, dropped?, enter?}.")
            imp = staging.update_items(imp, changes)
        if request.data.get("discard"):
            imp = staging.discard(imp)
    return Response(import_json(imp, with_items=True))


@api_view(["POST"])
def import_password(request, pk):
    return Response(import_json(staging.retry_password(_get(request, pk), request.data.get("password") or ""), with_items=True))


@api_view(["POST"])
def import_commit(request, pk):
    options = {k: request.data.get(k) for k in ("block_row_id", "filing_regime")}
    return Response(import_json(staging.commit(_get(request, pk), request.user, options), with_items=True))


@api_view(["POST"])
def carry_forward(request, pk):
    """Last year's data for the return after this one: laid out for review, nothing is written yet."""
    return Response(import_json(rollover.start(get_computation(request, pk), request.user), with_items=True), status=status.HTTP_201_CREATED)


@api_view(["GET"])
def import_page(request, pk, page):
    return FileResponse(form16.page_image(_get(request, pk), int(page)), content_type="image/png")


@api_view(["GET"])
def import_file(request, pk):
    imp = _get(request, pk)
    if not imp.file:
        raise BusinessRuleError("There is no file: this comes from last year's return.", status_code=404)
    pdf = imp.original_name.lower().endswith(".pdf")
    return FileResponse(imp.file.open("rb"), content_type="application/pdf" if pdf else "application/octet-stream", filename=imp.original_name, as_attachment=not pdf)


@api_view(["GET"])
def ais_comparison(request, pk):
    """AIS against the computation, the reasons recorded so far, and the table of what is compared with what."""
    from apps.documents.validation import run_validations
    comp = get_computation(request, pk)
    engine = Engine(comp)
    result = engine.run()
    issues = {i["details"].get("category"): i for i in run_validations(comp, engine, result) if i["code"] == "AIS001" and not i["resolved"]}
    found = comparison.compare(comp, engine, result)
    for x in (found or {}).get("income", []):
        issue = issues.get(x["category"])
        x["issue_id"] = issue["id"] if issue else None
        x["reason"] = {"text": issue["acknowledgement_note"], "by": issue["acknowledged_by"]} if issue and issue["acknowledged"] else None
    return Response({"comparison": found, "mapping": comparison.mapping(), "held_back": sum(1 for i in issues.values() if not i["acknowledged"])})


def _entry_json(e: Form26ASEntry) -> dict:
    return {"id": e.id, "tan": e.tan, "deductor_name": e.deductor_name, "section": e.section,
            "amount_paid": str(e.amount_paid), "tds_deducted": str(e.tds_deducted), "tds_deposited": str(e.tds_deposited),
            "source": e.source}


@api_view(["GET", "POST"])
def entries_26as(request, client_id):
    """The TDS lines held for a client and year. POST adds one by hand; a whole statement comes through /imports."""
    client = _client(request, client_id)
    ay = ay_param(request)
    if request.method == "POST":
        form26as.save_entry(client, ay, request.data)
    qs = Form26ASEntry.objects.filter(client=client, ay=ay)
    return Response([_entry_json(e) for e in qs])


@api_view(["PATCH", "DELETE"])
def entry_26as(request, client_id, entry_id):
    client = _client(request, client_id)
    e = get_object_or_404(Form26ASEntry, pk=entry_id, client=client)
    if request.method == "DELETE":
        e.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    return Response(_entry_json(form26as.save_entry(client, e.ay, request.data, e)))
