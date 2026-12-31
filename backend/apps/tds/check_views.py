"""The check before filing over HTTP: the three tables, interest and late fee, the error list, the PAN check and the check with the bank."""
from __future__ import annotations

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.gst import paper as papers
from apps.gst.reading import reading
from apps.gst.views import reply
from apps.imports.staging import Unreadable

from . import bank, challans, checks, deductions, fields, findings, interest, pan_check, people, reports, rights
from .models import TdsFile
from .views import _challan, _payee, _ret

MOST_BYTES = 20 * 1024 * 1024
WITH_PANS = ("INPUT", "FVU", "CONSO", "JUSTIFICATION", "PAN", "IMPORT", "ERRORS", "CERTIFICATE", "DRAFT", "CONTROL", "STATS", "OTHER")  # to take one of these away is to see full PANs


@api_view(["GET"])
def the_check(request, ret_id: int):
    """The three tables. ?on=: the day the return is meant to be filed, for the late fee."""
    ret = _ret(request, ret_id)
    with reading():
        on = fields.date(request.query_params.get("on"), "Filing day")
        return reply({**checks.report(ret), "interest": interest.report(ret), "late_fee": interest.late_fee(ret, on), "service": pan_check.Service().ready, "pan_summary": pan_check.summary(list(people.of_return(ret))),
                      "files": [reports.file_json(f) for f in ret.files.filter(kind="REPORT").defer("content").select_related("created_by")]})


@api_view(["GET", "POST"])
def the_findings(request, ret_id: int):
    """GET: the list. POST {keys, reason}: lets warnings stand."""
    ret = _ret(request, ret_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "POST":
        keys = request.data.get("keys")
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise BusinessRuleError("Say which warnings.")
        return reply(findings.accept(ret, keys, request.data.get("reason"), request.user))
    with reading():
        return reply(findings.of(ret))


@api_view(["DELETE"])
def one_reason(request, ret_id: int, pk: int):
    return reply(findings.take_back(_ret(request, ret_id, "PREPARE"), pk))


@api_view(["POST"])
def correct_tax(request, ret_id: int):
    ret, ids = _ret(request, ret_id, "PREPARE"), request.data.get("rows")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise BusinessRuleError("Say which rows.")
    with reading():
        return reply(checks.correct_tax(ret, ids))


@api_view(["GET", "POST"])
def other_challans(request, ret_id: int, row_id: int):
    """GET: challans with room for this deduction. POST {challan}: puts it there."""
    ret = _ret(request, ret_id, "VIEW" if request.method == "GET" else "PREPARE")
    row = get_object_or_404(ret.deductions.select_related("deductee", "challan"), pk=row_id)
    if request.method == "POST":
        return reply(checks.move(ret, row, request.data.get("challan")))
    return reply({"challans": checks.other_challans(ret, row)})


# ---------------------------------------------------------------- reports and files

def _sent(name: str, kind: str, raw: bytes) -> HttpResponse:
    plain = name.encode("ascii", "replace").decode().replace('"', "'")
    return HttpResponse(raw, content_type=kind, headers={"Content-Disposition": f'attachment; filename="{plain}"', "Access-Control-Expose-Headers": "Content-Disposition", "X-Content-Type-Options": "nosniff"})


@api_view(["GET", "POST"])
def one_paper(request, ret_id: int, kind: str):
    """GET: to read; ?as=xlsx or docx: the file. POST: saves it as a version. full=1: with the whole PANs, for those who may see them."""
    ret = _ret(request, ret_id, "PREPARE" if request.method == "POST" else "VIEW")
    full = fields.yes(request.data.get("full") if request.method == "POST" else request.query_params.get("full")) and kind in reports.WITH_NUMBERS
    if full:
        rights.need(request, "PAN")
        audit_event(ret, "revealed", "PANs of the whole return shown in full, on the draft")
    if request.method == "POST":
        return reply(reports.file_json(reports.keep(ret, kind, full)), status=status.HTTP_201_CREATED)
    with reading():
        made = reports.make(ret, kind, full)
    ending = request.query_params.get("as")
    if ending:
        return _sent(*reports.as_file(made, ending))
    return reply(papers.as_json(made, kind))


@api_view(["GET"])
def one_file(request, pk: int):
    f = get_object_or_404(TdsFile, pk=pk, firm=rights.need(request))
    if f.kind in WITH_PANS or f.pan_form_id:
        rights.need(request, "PAN")
        audit_event(f, "downloaded", f"{f.get_kind_display()}: {f.name}")
    return _sent(f.name, "application/octet-stream", bytes(f.content))


def _upload(request) -> tuple[str, bytes]:
    f = request.FILES.get("file")
    if f is None:
        raise BusinessRuleError("Choose a file.")
    if f.size > MOST_BYTES:
        raise BusinessRuleError(f"The file is larger than {MOST_BYTES // 1024 // 1024} MB.")
    return f.name[-150:], f.read()


# ---------------------------------------------------------------- PANs

@api_view(["POST"])
def mark_pan(request, payee_id: int):
    """{state, name}: what the user saw on the portal. state empty: takes the result away."""
    p = _payee(request, payee_id, "PREPARE")
    with transaction.atomic():
        if not request.data.get("state"):
            pan_check.clear(p)
            kept = 0
        else:
            kept = pan_check.put(p, str(request.data["state"]), request.data.get("name") or "", pan_check.BY_HAND)
    return reply({**people.as_json(p), "kept": kept})


def _only(request, held) -> list:
    """?only: the one payee or challan that was right-clicked in the workspace; without it all of the return."""
    only = str(request.data.get("only") or "")
    return [x for x in held if not only or str(x.pk) == only]


@api_view(["POST"])
def pan_file(request, ret_id: int):
    """The result file of the portal. Without save=1 it only says what is in it."""
    ret = _ret(request, ret_id, "PREPARE")
    name, raw = _upload(request)
    try:
        lines = pan_check.read(name, raw)
    except Unreadable as exc:
        raise BusinessRuleError(str(exc), code="unreadable") from exc
    there = _only(request, people.of_return(ret))
    if not fields.yes(request.data.get("save")):
        return reply(pan_check.compare(there, lines))
    with transaction.atomic():
        reports.keep_file(ret.tan, "PAN", name, raw, ret, made_here=False)
        done = pan_check.take(there, lines, f"File {name}")
    return reply({**done, "summary": pan_check.summary(list(people.of_return(ret)))}, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def ask_service(request, ret_id: int):
    """The next few PANs that are not checked, asked of the licensed service. The page calls again until none is left."""
    ret = _ret(request, ret_id, "PREPARE")
    got = pan_check.ask_service(_only(request, people.of_return(ret)))
    return reply({**got, "summary": pan_check.summary(list(people.of_return(ret)))})


# ---------------------------------------------------------------- challans

@api_view(["POST"])
def mark_challan(request, ret_id: int, challan_id: int):
    """{state}: by hand. {take}: a list of fields, or true for all: what the bank has replaces what was typed."""
    ret, c = _ret(request, ret_id, "PREPARE"), _challan(request, challan_id, "PREPARE")
    if c.tan_id != ret.tan_id:
        raise BusinessRuleError("This challan is not one of this TAN.", status_code=404)
    deductions.open_for_change(ret)
    if "take" in request.data:
        take = request.data["take"]
        c = bank.take_over(c, take if isinstance(take, list) else None)
    else:
        c = bank.by_hand(c, str(request.data.get("state") or bank.UNCHECKED))
    return reply({"id": c.id, "check_state": c.check_state, "check_label": c.get_check_state_display(), "differs": c.check_differs})


@api_view(["POST"])
def bank_file(request, ret_id: int):
    """Challan receipts or a list of payments. Without save=1 it only says what matches."""
    ret = _ret(request, ret_id, "PREPARE")
    name, raw = _upload(request)
    try:
        paid, whole = bank.read(name, raw)
    except Unreadable as exc:
        raise BusinessRuleError(str(exc), code="unreadable") from exc
    got = bank.check(ret.tan, _only(request, challans.of_return(ret)), paid, whole)
    others = [] if request.data.get("only") else got["not_here"]  # with one challan picked, every other one of the file is "not here"
    shown = {"rows": [bank.shown(r) for r in got["rows"]], "not_here": [bank.payment(x) for x in others], "found": len(paid)}
    if not fields.yes(request.data.get("save")):
        return reply(shown)
    with transaction.atomic():
        reports.keep_file(ret.tan, "RECEIPT" if raw.startswith(b"%PDF") else "OTHER", name, raw, ret, made_here=False, note="Check with the bank")
        saved = bank.put(got["rows"])
    return reply({**shown, "saved": saved}, status=status.HTTP_201_CREATED)
