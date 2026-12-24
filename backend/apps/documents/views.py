from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.computation import services as comp_services
from apps.computation.models import ComputationRow
from apps.computation.views import get_computation
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.core.views import require_firm

from . import services
from .models import DOCUMENT_TYPES, Document, DocumentRequest, ValidationRule


def _doc_json(d: Document):
    return {"id": d.id, "client": d.client_id, "ay": d.ay, "type": d.document_type, "type_label": d.get_document_type_display(),
            "name": d.original_name, "source": d.source, "uploaded_at": d.created_at.isoformat(),
            "uploaded_by": d.created_by.username if d.created_by else None}


@api_view(["GET", "POST"])
def documents(request):
    firm = require_firm(request)
    if request.method == "GET":
        qs = Document.objects.filter(firm=firm)
        if request.query_params.get("client"):
            qs = qs.filter(client_id=request.query_params["client"])
        if request.query_params.get("ay"):
            qs = qs.filter(ay=request.query_params["ay"])
        return Response([_doc_json(d) for d in qs.select_related("created_by")[:500]])
    client = get_object_or_404(Client, pk=request.data.get("client"), firm=firm)
    doc = services.upload_document(firm, client, request.data.get("ay") or "2026-27", request.data.get("document_type"),
                                   request.FILES.get("file"))
    if request.data.get("computation") and request.data.get("row_id"):
        comp = get_computation(request, request.data["computation"])
        row = get_object_or_404(ComputationRow, pk=request.data["row_id"], computation=comp)
        services.attach(row, doc)
    return Response(_doc_json(doc), status=status.HTTP_201_CREATED)


@api_view(["GET"])
def document_file(request, pk):
    doc = get_object_or_404(Document, pk=pk, firm=require_firm(request))
    return FileResponse(doc.file.open("rb"), filename=doc.original_name or "document")


@api_view(["GET"])
def document_types(request):
    return Response([{"value": v, "label": lbl} for v, lbl in DOCUMENT_TYPES])


@api_view(["POST"])
def attach(request, pk, row_id):
    comp = get_computation(request, pk)
    comp_services._assert_editable(comp)
    row = get_object_or_404(ComputationRow, pk=row_id, computation=comp)
    doc = get_object_or_404(Document, pk=request.data.get("document_id"), firm=comp.firm)
    services.attach(row, doc)
    return Response(comp_services.recalculate(comp))


@api_view(["GET", "POST"])
def document_requests(request, pk):
    comp = get_computation(request, pk)
    if request.method == "POST":
        services.request_document(comp, request.user, request.data.get("validation_result_id"), request.data.get("document_type"),
                                  request.data.get("row_id"), request.data.get("message", ""))
    reqs = DocumentRequest.objects.filter(computation=comp).select_related("created_by")
    return Response([{"id": r.id, "document_type": r.document_type, "label": r.get_document_type_display(), "status": r.status,
                      "message": r.message, "row_id": r.row_id, "requested_by": r.created_by.username if r.created_by else None,
                      "requested_at": r.created_at.isoformat(), "validation_result": r.validation_result_id} for r in reqs])


@api_view(["POST"])
def update_request(request, req_id):
    req = get_object_or_404(DocumentRequest, pk=req_id, firm=require_firm(request))
    new = request.data.get("status")
    if new not in ("received", "waived", "pending"):
        raise BusinessRuleError("Status must be received, waived or pending.")
    req.status = new
    req.save()
    return Response({"id": req.id, "status": req.status})


@api_view(["POST"])
def acknowledge(request, pk, result_id):
    comp = get_computation(request, pk)
    services.acknowledge(comp, request.user, result_id, request.data.get("note", ""))
    return Response(comp_services.recalculate(comp))


@api_view(["GET"])
def validation_rules(request):
    from .validation import ensure_rules
    ensure_rules()
    return Response([{"code": r.code, "severity": r.severity, "message_template": r.message_template, "description": r.description,
                      "document_type": r.document_type, "active": r.active} for r in ValidationRule.objects.all()])
