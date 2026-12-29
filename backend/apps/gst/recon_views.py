"""
GSTR-2B against the books over HTTP: matching, the decisions, the result into GSTR-3B; and the two comparisons that look
further than one reconciliation (compare.py). Reading a page never changes anything: matching again is a POST.
"""
from django.db import transaction
from django.http import HttpResponse
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError

from . import compare, purchases, recon_screen, reconcile, registrations, settings
from .intake_views import WORKBOOK
from .models import GstReconciliation
from .periods import YEAR, Period
from .reading import reading
from .views import _day, _reg, reply


def _at(request, reg_id):
    """The registration and the period of GSTR-2B that has the day ?on="""
    reg = _reg(request, reg_id)
    return reg, reconcile.period_for(reg, _day(request.query_params.get("on"), "On"))


def _begun(reg, period) -> GstReconciliation:
    recon = reconcile.find(reg, period)
    if recon is None:
        raise BusinessRuleError(f"{period.label} has not been reconciled yet.", status_code=404)
    recon.registration = reg
    return recon


def _numbers(value) -> list[int]:
    return [int(x) for x in value if str(x).isdigit()] if isinstance(value, list) else []


def _shown(request, reg, period, told=(), **more):
    d = request.data if request.method != "GET" else {}
    view = str(d.get("view") or request.query_params.get("view") or "")
    table = _table(request)
    if request.method == "GET" and table:  # once is enough: it does not change while the table is answered
        more["suppliers"] = purchases.supplier_list(reg)
    return reply({**recon_screen.payload(reg, period, view, _numbers(d.get("keep")), told, table), **more})


def _table(request) -> str:
    """?table=: which of the three tables of purchases is open"""
    return str(request.query_params.get("table") or "")


@api_view(["GET"])
def excel(request, reg_id):
    """?on=&view=: the rows of one step as an Excel file."""
    reg, period = _at(request, reg_id)
    if not _table(request):
        _begun(reg, period)
    name, raw = recon_screen.workbook(reg, period, str(request.query_params.get("view") or ""), _table(request))
    return HttpResponse(raw, content_type=WORKBOOK, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})


@api_view(["GET", "POST", "PATCH"])
def reconciliation(request, reg_id):
    """?on=&view=. POST: takes both lists in as they are now and matches them. PATCH {changes: [{row, column, value}], view, keep}, or {blank: value, view} for every row of the view without an answer."""
    reg, period = _at(request, reg_id)
    if request.method == "POST":
        _, told = reconcile.start(reg, period)
        return _shown(request, reg, period, told)
    if request.method == "PATCH":
        recon, filled = _begun(reg, period), None
        if "blank" in request.data:
            _, filled = reconcile.answer_blank(recon, str(request.data.get("view") or ""), request.data.get("blank"), _table(request))
        else:
            changes = request.data.get("changes")
            if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
                raise BusinessRuleError("'changes' is a list of {row, column, value}.")
            reconcile.answer(recon, changes)
        return _shown(request, reg, period, **({"filled": filled} if filled is not None else {}))
    return _shown(request, reg, period)


@api_view(["POST"])
def pending(request, reg_id):
    """Import pending rows from previous month: those that were left pending there after this one was opened."""
    reg, period = _at(request, reg_id)
    told = reconcile.bring_again(_begun(reg, period))
    return _shown(request, reg, period, told)


@api_view(["POST", "DELETE"])
def complete(request, reg_id):
    """POST: the result goes into GSTR-3B. DELETE: it does not count there any more."""
    reg, period = _at(request, reg_id)
    reconcile.complete(_begun(reg, period), request.method == "POST")
    return _shown(request, reg, period)


@api_view(["POST", "DELETE"])
def apart(request, reg_id, row_id):
    """POST: the two rows of this pair are different invoices. DELETE: they may be matched again."""
    reg, period = _at(request, reg_id)
    told = reconcile.tell_apart(_begun(reg, period), row_id, request.method == "POST")
    return _shown(request, reg, period, told)


@api_view(["GET", "PATCH", "DELETE"])
def purchase(request, reg_id, row_id):
    """The invoice in the books behind a row. PATCH {doc_no, doc_date, counterparty_gstin, ..., lines: [{gst_rate, taxable_value, igst, cgst, sgst, cess}]}. DELETE: takes it out of the books here."""
    reg, period = _at(request, reg_id)
    recon = _begun(reg, period)
    if request.method == "GET":
        return reply(recon_screen.purchase(recon, row_id))
    told = reconcile.correct_purchase(recon, row_id, request.data if request.method == "PATCH" else None)
    return _shown(request, reg, period, told)


@api_view(["POST"])
def typed(request, reg_id):
    """?on=&table=. {rows: [{key, cells}, {key, drop: true}], view, keep}: purchases typed into the table, typed over or taken out. What was not taken is in `typed`, with the reason. try: nothing is written, only looked at."""
    reg, period = _at(request, reg_id)
    if request.data.get("try"):
        return reply({"typed": purchases.trial(reg, period, _table(request), request.data.get("rows"))})
    out, told, written = purchases.put(reg, period, _table(request), request.data.get("rows"), bool(request.data.get("replace")))
    recon = reconcile.find(reg, period)
    made = list(recon.rows.filter(document__in=written).values_list("pk", flat=True)) if recon and written else []
    request.data["keep"] = [*_numbers(request.data.get("keep")), *made]
    return _shown(request, reg, period, told, typed=out, made=made or [f"d{pk}" for pk in written])


@api_view(["PUT"])
def tolerance(request, reg_id):
    """{scope, value}: the difference that is ignored, for the installation, the firm, this client or this return. null: the broader setting holds again."""
    reg, period = _at(request, reg_id)
    scope = str(request.data.get("scope") or "")
    with transaction.atomic():
        ret = registrations.open_return(reg, "GSTR3B", period.end) if scope == "return" else None
        if ret:
            ret.hold_open()
        settings.put_shown(request.user, scope, settings.TOLERANCE, request.data.get("value"), firm=reg.firm if scope == "firm" else None, client=reg.client if scope == "client" else None, ret=ret)
        recon = reconcile.find(reg, period)
        told = []
        if recon:
            recon.registration = reg
            told = reconcile.work(recon)
    return _shown(request, reg, period, told)


@api_view(["GET"])
def log(request, reg_id):
    return reply(recon_screen.change_log(_begun(*_at(request, reg_id))))


@api_view(["GET"])
def comparison(request, reg_id):
    """GSTR-1 against GSTR-3B, and GSTR-2B against GSTR-3B, as they are now."""
    reg, period = _at(request, reg_id)
    with reading():
        return reply({"registration": recon_screen.of_reg(reg), **compare.comparison(reg, period)})


@api_view(["GET"])
def only_in_2a(request, reg_id):
    """?on= a day of the year: invoices of GSTR-2A that are in no GSTR-2B"""
    reg = _reg(request, reg_id)
    with reading():
        return reply({"registration": recon_screen.of_reg(reg), **compare.only_in_2a(reg, Period.containing(YEAR, _day(request.query_params.get("on"), "On")))})
