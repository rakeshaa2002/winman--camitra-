"""Documents: upload, attach to rows, request from the client. The 'List of documents' assembles itself."""
from __future__ import annotations

import hashlib

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

from .models import DOCUMENT_TYPES, Document, DocumentRequest, ValidationResult

TYPE_LABELS = dict(DOCUMENT_TYPES)
MAX_BYTES = 20 * 1024 * 1024
REVIEWER_CLEARS = {"OVR001"}  # a figure typed over a computed one: not cleared by the person who may have typed it


def upload_document(firm, client, ay, document_type, uploaded_file, source="staff_upload") -> Document:
    if client.firm_id != firm.id:
        raise BusinessRuleError("Client not found.", status_code=404)
    if document_type not in TYPE_LABELS:
        raise BusinessRuleError(f"Unknown document type '{document_type}'.")
    if uploaded_file is None:
        raise BusinessRuleError("Choose a file to upload.")
    if uploaded_file.size > MAX_BYTES:
        raise BusinessRuleError("The file is larger than 20 MB.")
    digest = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        digest.update(chunk)
    uploaded_file.seek(0)
    doc = Document(firm=firm, client=client, ay=ay, document_type=document_type, source=source,
                   original_name=uploaded_file.name[:255], sha256=digest.hexdigest())
    doc.file.save(uploaded_file.name, uploaded_file, save=False)
    doc.save()
    fulfil_requests(doc)
    return doc


def fulfil_requests(doc: Document):
    for req in DocumentRequest.objects.filter(client=doc.client, ay=doc.ay, document_type=doc.document_type, status="pending"):
        req.status, req.fulfilled_by = "received", doc
        req.save()


@transaction.atomic
def attach(row, document: Document):
    if document.client_id != row.computation.client_id or document.ay != row.computation.ay:
        raise BusinessRuleError("That document belongs to another client or year.")
    row.document = document
    row.save()
    return row


def documents_for_computation(comp, engine) -> list[dict]:
    """Everything attached to the computation's rows, grouped by document: the working-paper index."""
    from apps.computation.labels import Labels
    from apps.computation.models import ComputationRow
    labels = Labels(engine.rules, engine.regime)
    out: dict[int, dict] = {}
    for row in ComputationRow.objects.filter(computation=comp, document__isnull=False).select_related("document", "sheet_node", "parent_row"):
        d = row.document
        entry = out.setdefault(d.id, {"id": d.id, "type": d.document_type, "type_label": TYPE_LABELS.get(d.document_type, d.document_type),
                                      "name": d.original_name, "uploaded_at": d.created_at.isoformat(), "source": d.source, "rows": []})
        sd = engine.schedules.get(row.id)
        label = labels.of_any_row(row.sheet_node, row, sd.data if sd else None)
        if row.parent_row_id:
            block = row.parent_row
            label = f"{labels.own_name(block.sheet_node, block) or labels.of_row(block.sheet_node, block)} - {label}"
        entry["rows"].append({"row_id": row.id, "label": label})
    return sorted(out.values(), key=lambda x: (x["type_label"], x["name"]))


@transaction.atomic
def request_document(comp, user, validation_result_id=None, document_type=None, row_id=None, message="") -> DocumentRequest:
    result = None
    if validation_result_id:
        try:
            result = ValidationResult.objects.select_related("rule").get(pk=validation_result_id, computation=comp)
        except ValidationResult.DoesNotExist as exc:
            raise BusinessRuleError("That issue no longer exists.") from exc
        document_type = document_type or result.rule.document_type
        if not row_id and result.affected:
            row_id = result.affected[0].get("row_id")
        message = message or result.message
    if not document_type or document_type not in TYPE_LABELS:
        raise BusinessRuleError("Say which document to request.")
    row = None
    if row_id:
        row = comp.rows.filter(pk=row_id).select_related("sheet_node").first()
    existing = DocumentRequest.objects.filter(computation=comp, document_type=document_type, status="pending",
                                              row=row).first()
    if existing:
        return existing
    return DocumentRequest.objects.create(
        firm=comp.firm, client=comp.client, ay=comp.ay, document_type=document_type, computation=comp,
        sheet_node=row.sheet_node if row else None, row=row, validation_result=result,
        message=message or f"Please share your {TYPE_LABELS[document_type]} for AY {comp.ay}.")


@transaction.atomic
def acknowledge(comp, user, result_id, note: str) -> ValidationResult:
    """Dismisses one warning, with the reason. It stays in the list, struck through, with the name and the reason, so the
    reviewer sees what was dismissed. Errors cannot be dismissed: they must be fixed."""
    try:
        v = ValidationResult.objects.select_related("rule").get(pk=result_id, computation=comp)
    except ValidationResult.DoesNotExist as exc:
        raise BusinessRuleError("That issue no longer exists.") from exc
    if v.rule.severity == "error":
        raise BusinessRuleError("An error cannot be dismissed; correct what it is about.")
    if v.rule.code in REVIEWER_CLEARS and not getattr(user, "can_approve", False):
        raise BusinessRuleError("A figure typed over a computed one is cleared by a reviewer or partner.", status_code=403)
    if v.resolved:
        raise BusinessRuleError("The figures have changed since; there is nothing left to explain.")
    if not (note or "").strip():
        raise BusinessRuleError("Write why the warning is acceptable.")
    v.acknowledged_by, v.acknowledged_at, v.acknowledgement_note = user, timezone.now(), note.strip()
    v.save()
    audit_event(v, "acknowledge", note.strip())
    return v
