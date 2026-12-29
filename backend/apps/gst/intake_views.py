"""
Imports of GST data over HTTP: taking files in, the columns of a register, the staging grid, the commit and its report; the
tables of a return as Excel; and what was changed after it was sent.
"""
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.views import require_firm
from apps.imports import staging
from apps.imports.models import StagedImport

from . import drift, registrations
from .intake import board, books, fetching, service, workbook
from .models import GstRegistration
from .views import _day, _reg, _ret, reply, session_json

WORKBOOK = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _imp(request, pk, change=False) -> StagedImport:
    """change: two people do not change one import at the same moment."""
    if change:
        get_object_or_404(StagedImport.objects.select_for_update(of=("self",)), pk=pk, firm=require_firm(request), registration__isnull=False)
    return get_object_or_404(StagedImport.objects.select_related("registration__client", "registration__firm", "client", "created_by"), pk=pk, firm=require_firm(request), registration__isnull=False)


def _shown(imp: StagedImport, tab="", keep=(), **more):
    return reply({**service.payload(_fresh(imp), tab, keep), **more})


def _keep(request) -> list[str]:
    keep = request.data.get("keep") or []
    return [str(k) for k in keep] if isinstance(keep, list) else []


def _fresh(imp) -> StagedImport:
    return StagedImport.objects.select_related("registration__client", "registration__firm", "client", "created_by").get(pk=imp.pk)


@api_view(["POST"])
def einvoicing(request, reg_id):
    """{from}: the day e-invoicing began for this GSTIN; blank if it does not apply."""
    value = request.data.get("from")
    reg = registrations.set_einvoicing(_reg(request, reg_id), _day(value, "E-invoicing from") if value else None)
    return reply({"einvoice_from": reg.einvoice_from})


@api_view(["GET", "POST"])
def imports(request, reg_id):
    """POST {form, on, kind, origin, files, parts, table, anyway}: takes the files in and reads them."""
    reg = _reg(request, reg_id)
    if request.method == "GET":
        found = StagedImport.objects.filter(registration=reg).exclude(status="discarded").select_related("registration", "client", "created_by")
        return reply([service.head(i) for i in found[:100]])
    d = request.data
    of = d.getlist if hasattr(d, "getlist") else lambda name: d.get(name) or []
    imp = service.start(reg, str(d.get("form") or ""), _day(d.get("on"), "Period"), str(d.get("kind") or ""), str(d.get("origin") or "FILE"), request.FILES.getlist("files"), list(of("parts")), str(d.get("table") or ""), str(d.get("anyway") or "").lower() in ("true", "1", "yes"))
    return reply(service.head(imp), status=status.HTTP_201_CREATED)


@transaction.non_atomic_requests
@api_view(["POST"])
def ask(request, reg_id):
    """{form, on, kind}: asks the portal. The answer may take a while, or need somebody to sign in first."""
    d = request.data
    got = fetching.ask(_reg(request, reg_id), str(d.get("form") or ""), _day(d.get("on"), "Period"), str(d.get("kind") or ""), request.user)
    return reply({**service.head(_fresh(got["import"])), "waiting": session_json(got["waiting"]) if got["waiting"] else None}, status=status.HTTP_202_ACCEPTED)


@api_view(["GET", "PATCH", "DELETE"])
def one(request, imp_id):
    """GET ?tab=. PATCH {changes: [{key, column, value} or {key, dropped} or {key, late}], tab, keep}. DELETE: discards it."""
    if request.method == "GET":
        return _shown(_imp(request, imp_id), request.query_params.get("tab") or "")
    imp = _imp(request, imp_id, change=True)
    if request.method == "DELETE":
        service.discard(imp)
        return reply(status=status.HTTP_204_NO_CONTENT)
    changes = request.data.get("changes")
    if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
        raise BusinessRuleError("'changes' is a list of {key, column, value}.")
    return _shown(service.edit(imp, changes), str(request.data.get("tab") or ""), _keep(request))


@api_view(["POST"])
def columns(request, imp_id):
    """{changes: [{column, to, rate} or {column, agree}], sheet, row, go, back}"""
    d = request.data
    row = d.get("row")
    if row not in (None, "") and not str(row).isdigit():
        raise BusinessRuleError("Row: a number.")
    return _shown(service.columns(_imp(request, imp_id, change=True), d.get("changes") or [], str(d.get("sheet") or ""), int(row) if row not in (None, "") else None, bool(d.get("go")), bool(d.get("back"))))


@api_view(["POST"])
def usual(request, imp_id):
    """{columns, tab, keep}: fills the blank cells of the four columns that have one ordinary answer."""
    imp, n = service.usual(_imp(request, imp_id, change=True), request.data.get("columns") or None)
    return _shown(imp, str(request.data.get("tab") or ""), _keep(request), filled=n)


@api_view(["POST"])
def add_file(request, imp_id):
    """{part, file}: the file of a part that is missing."""
    f, part = request.FILES.get("file"), str(request.data.get("part") or "")
    if f is None or not part.isdigit():
        raise BusinessRuleError("Choose a file, and say which part it is.")
    return _shown(service.add_file(_imp(request, imp_id, change=True), int(part), f))


@api_view(["POST"])
def commit(request, imp_id):
    """{overwrite, clear, confirm, anyway}. Replacing or deleting needs `confirm`: the code of exactly the list that was shown."""
    options = {k: request.data.get(k) for k in ("overwrite", "clear", "confirm", "anyway")}
    return _shown(staging.commit(_imp(request, imp_id, change=True), request.user, options))


@api_view(["GET"])
def records(request, imp_id):
    """?section=: the document as it came"""
    return reply(service.records(_imp(request, imp_id), request.query_params.get("section") or ""))


@api_view(["GET"])
def log(request, imp_id):
    return reply(service.change_log(_imp(request, imp_id)))


@api_view(["GET"])
def documents(request, reg_id):
    """?source=BOOKS, GSTR2A or GSTR2B &on= a day of the period"""
    reg, q = _reg(request, reg_id), request.query_params
    source = q.get("source") or board.BOOKS
    return reply(service.documents(reg, source, service.period_for(reg, source, _day(q.get("on"), "On"))))


@api_view(["GET"])
def excel(request, reg_id):
    """?form=&on= &table= (one table; all if not said) &data=0 for the format only &plain=1: the rows of one table and nothing else"""
    reg: GstRegistration = _reg(request, reg_id)
    q = request.query_params
    period = service.period_for(reg, q.get("form") or "", _day(q.get("on"), "On"))
    if q["form"] == board.BOOKS:
        name, raw = books.export(reg, period, q.get("data") != "0")
        return HttpResponse(raw, content_type=WORKBOOK, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})
    ret = board.return_of(StagedImport(firm=reg.firm, registration=reg, form=q["form"], period_type=period.type, period_start=period.start, period_end=period.end))
    name, raw = workbook.export(ret, q.get("table") or "", q.get("data") != "0", q.get("plain") == "1")
    return HttpResponse(raw, content_type=WORKBOOK, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})


@api_view(["GET"])
def changed(request, ret_id):
    """What was changed here after it was sent, with the figure of the portal and the one that is here now."""
    return reply(drift.payload(_ret(request, ret_id)))
