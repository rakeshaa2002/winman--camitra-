"""The payment sheet, the draft with the client's yes, the return file and the nil declaration over HTTP."""
from __future__ import annotations

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.gst.periods import financial_year
from apps.gst.reading import reading
from apps.gst.views import reply

from .. import draft, law, pay, reports, returns, rights
from ..check_views import MOST_BYTES, _upload
from ..models import TdsApproval, TdsMake, TdsPayment
from ..views import _ret, _tan
from . import service

MOST_FILES = 12


# ---------------------------------------------------------------- the payment sheet

@api_view(["GET", "POST"])
def payments(request, tan_id: int):
    """GET ?month=2026-05: the sheet. POST {month, key, crn, made_on}: this challan was made at the portal."""
    if request.method == "POST":
        tan = _tan(request, tan_id, "PREPARE")
        month = pay.month_of(request.data.get("month"))
        p = pay.generate(tan, month, request.data)
        return reply(pay.as_json(p, clock.today()), status=status.HTTP_201_CREATED)
    tan = _tan(request, tan_id)
    month = pay.month_of(request.query_params.get("month") or f"{clock.today():%Y-%m}")
    if month.start > clock.today():
        raise BusinessRuleError("This month has not begun.")
    with reading():
        fy = financial_year(month.start)
        return reply({**pay.sheet(tan, month), "months": pay.months(tan, fy), "years": returns.years(tan), "can": rights.of(request.user)})


def _payment(request, pk: int) -> TdsPayment:
    return get_object_or_404(TdsPayment.objects.select_related("tan__firm", "challan"), pk=pk, firm=rights.need(request, "PREPARE"))


@api_view(["POST", "DELETE"])
def one_payment(request, pk: int):
    """POST {date, bsr, serial_no}: it is paid. DELETE: it was never paid."""
    p = _payment(request, pk)
    if request.method == "DELETE":
        pay.forget(p)
        return reply(status=status.HTTP_204_NO_CONTENT)
    c, notes = pay.paid(p, request.data)
    return reply({"challan": c.pk, "notes": notes})


# ---------------------------------------------------------------- the draft and the client

@api_view(["GET", "POST"])
def approvals(request, ret_id: int):
    """POST {way, sent_to, sent_on, full}: keeps the draft as it is now, as the one that was sent."""
    if request.method == "GET":
        ret = _ret(request, ret_id)
        with reading():
            return reply({**draft.approvals(ret), "can": rights.of(request.user)})
    ret = _ret(request, ret_id, "PREPARE")
    full = str(request.data.get("full") or "") in ("1", "true", "True")
    if full:
        rights.need(request, "PAN")
        audit_event(ret, "revealed", "PANs of the whole return shown in full, on the draft for the client")
    with transaction.atomic():
        a = draft.sent(ret, reports.keep(ret, "draft", full), request.data, request.user)
    return reply(draft.as_json(a, a.fingerprint), status=status.HTTP_201_CREATED)


@api_view(["POST"])
def one_approval(request, pk: int):
    """{answer, answered_by, answered_on, note} and, if there is one, the file with the answer (an email, a signed page)."""
    a = get_object_or_404(TdsApproval.objects.select_related("ret__tan__firm", "ret__tan__client", "draft"), pk=pk, ret__firm=rights.need(request, "PREPARE"))
    with transaction.atomic():
        evidence = None
        if request.FILES.get("file"):
            name, raw = _upload(request)
            evidence = reports.keep_file(a.ret.tan, "OTHER", name, raw, a.ret, made_here=False, note="Answer of the client to the draft")
        a = draft.answered(a, request.data, evidence)
    return reply(draft.as_json(a, draft.mark(a.ret)))


# ---------------------------------------------------------------- the return file

@api_view(["GET", "POST"])
def the_file(request, ret_id: int):
    """GET: what the window shows. POST: makes the file; with a challan file (CSI) of the bank as "file", if there is one."""
    ret = _ret(request, ret_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "POST":
        made = service.make(ret, request.data, _upload(request) if request.FILES.get("file") else None, request.user)
        return reply(service.as_json(made), status=status.HTTP_201_CREATED)
    with reading():
        return reply({**service.window(ret), "nil_reason": ret.nil_reason, "nil_reasons": [{"value": c.code, "label": c.name} for c in law.codes("NIL", ret.law)], "links": {c.code: {"label": c.group, "url": c.name} for c in law.codes("LINK", ret.law)},
                      "locked": ret.locked, "can": rights.of(request.user)})


def _make(request, pk: int, right: str = "VIEW") -> TdsMake:
    return get_object_or_404(TdsMake.objects.select_related("ret__tan__firm", "ret__tan__client", "created_by"), pk=pk, ret__firm=rights.need(request, right))


@api_view(["GET", "POST"])
def one_make(request, pk: int):
    """GET: how far it is. POST: the results of the checking utility from the user's own computer, one or more files."""
    if request.method == "GET":
        return reply(service.as_json(_make(request, pk)))
    made = _make(request, pk, "PREPARE")
    files = request.FILES.getlist("file")
    if not files:
        raise BusinessRuleError("Choose the files that the checking utility made.")
    if len(files) > MOST_FILES or sum(f.size for f in files) > MOST_BYTES:
        raise BusinessRuleError(f"At most {MOST_FILES} files, together not more than {MOST_BYTES // 1024 // 1024} MB.")
    return reply(service.as_json(service.by_hand(made, [(f.name[-150:], f.read()) for f in files])))


@api_view(["POST", "DELETE"])
def nil(request, ret_id: int):
    """POST {reason, note}: nothing was deducted in this quarter. DELETE: takes that back."""
    ret = _ret(request, ret_id, "PREPARE")
    if request.method == "DELETE":
        returns.not_nil(ret)
    else:
        returns.declare_nil(ret, str(request.data.get("reason") or ""), request.data.get("note") or "")
    return reply({"kind": ret.kind, "nil_reason": ret.nil_reason})
