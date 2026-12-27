"""Bringing files into a TDS return over HTTP: the downloads, the upload, looking through it, saving it and taking it back."""
from __future__ import annotations

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.gst.reading import reading
from apps.gst.views import reply
from apps.imports.models import StagedImport

from . import rights
from .intake import book, jobs, paid, service, undo
from .views import _ret

EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _imp(request, pk, right="VIEW") -> StagedImport:
    firm = rights.need(request, right)
    return get_object_or_404(StagedImport.objects.select_related("tds_tan__client", "tds_tan__firm", "tds_ret__tan__client", "tds_ret__tan__firm", "created_by", "firm"), pk=pk, firm=firm, kind__startswith="TDS_")


def _sent(name: str, content: bytes) -> HttpResponse:
    out = HttpResponse(content, content_type=EXCEL)
    out["Content-Disposition"] = f'attachment; filename="{name}"'
    out["X-Content-Type-Options"] = "nosniff"
    return out


def _files(request) -> list[tuple[str, bytes]]:
    found = request.FILES.getlist("files") or request.FILES.getlist("file")
    if sum(f.size for f in found) > service.MOST_BYTES * 5:
        raise BusinessRuleError("These files are too large together. Bring them in in two or more goes.")
    return [(f.name.replace('"', "")[-200:], f.read()) for f in found]


def _answer(imp: StagedImport, code=status.HTTP_200_OK):
    imp = StagedImport.objects.select_related("tds_tan__client", "tds_ret", "created_by", "firm").get(pk=imp.pk)
    return reply(service.as_json(imp, full=True), status=code)


@api_view(["GET"])
def workbook(request, ret_id: int, what: str):
    """blank, mine or only. ?year=1: the data of all quarters. Without the right to see PANs they go out masked."""
    ret = _ret(request, ret_id)
    full = rights.can(request.user, "PAN")
    with reading():
        name, content = book.make(ret, what, full=full, year=what == "only" and request.query_params.get("year") == "1")
    if what != "blank" and full:
        audit_event(ret, "downloaded", f"Workbook with full PANs: {name}")
    return _sent(name, content)


@api_view(["GET", "POST"])
def of_return(request, ret_id: int):
    """GET: the imports of this return. POST files, kind, password: brings a file in. Nothing is saved in the return by this."""
    if request.method == "POST":
        ret = _ret(request, ret_id, "PREPARE")
        made = service.upload(ret.firm, request.user, _files(request), ret=ret, kind=request.data.get("kind") or "", password=request.data.get("password") or "")
        return reply({"imports": [service.as_json(_fresh(i)) for i in made]}, status=status.HTTP_201_CREATED)
    ret = _ret(request, ret_id)
    last = service.last(ret)
    start, end = paid.usual_range(ret)
    return reply({"imports": [service.as_json(i) for i in service.of_return(ret)], "last": last.pk if last else None, "range": [start, end], "salary": book.takes_salary(ret)})


def _fresh(imp: StagedImport) -> StagedImport:
    return StagedImport.objects.select_related("tds_tan__client", "tds_ret", "created_by").get(pk=imp.pk)


@api_view(["GET", "POST"])
def of_firm(request):
    """Return files of any client, many at once. ?batch= asks for those of one upload."""
    if request.method == "POST":
        firm = rights.need(request, "PREPARE")
        made = service.upload(firm, request.user, _files(request), kind="TDS_FILE", password=request.data.get("password") or "")
        return reply({"batch": made[0].batch, "imports": [service.as_json(_fresh(i)) for i in made]}, status=status.HTTP_201_CREATED)
    firm = rights.need(request)
    found = StagedImport.objects.filter(firm=firm, kind="TDS_FILE").exclude(status="discarded").select_related("tds_tan__client", "tds_ret", "created_by")
    if batch := request.query_params.get("batch"):
        found = found.filter(batch=batch)
    return reply({"imports": [{**service.as_json(i), "offers": service.offers(i)} for i in found[:service.MOST_FILES]]})


@api_view(["GET", "DELETE"])
def one(request, pk: int):
    if request.method == "DELETE":
        service.discard(_imp(request, pk, "PREPARE"))
        return reply(status=status.HTTP_204_NO_CONTENT)
    return reply(service.as_json(_imp(request, pk), full=True))


@api_view(["GET", "PATCH"])
def rows(request, pk: int):
    """GET ?table=D&show=error&page=1. PATCH {changes: [{key, cells, skip, again}]}: corrects cells, or leaves rows out."""
    if request.method == "PATCH":
        imp = _imp(request, pk, "PREPARE")
        service.edit(imp, request.user, request.data.get("changes"))
        return _answer(imp)
    q = request.query_params
    return reply(service.rows(_imp(request, pk), (q.get("table") or "D")[:1], q.get("show") or "", int(q["page"]) if q.get("page", "").isdigit() else 1))


@api_view(["POST"])
def step(request, pk: int, what: str):
    """review {mode} | save {sure} | undo | columns {sheet, head, entries} | range {from, to} | password {password} | place {move | client | new}"""
    imp, d = _imp(request, pk, "PREPARE"), request.data
    if what == "review":
        service.look(imp, request.user, d.get("mode") or "")
    elif what == "save":
        if imp.status == "parsed" and jobs.running(imp):
            raise BusinessRuleError("This file is being worked on. Wait until it is through.", code="busy", status_code=409)
        jobs.begin([imp], jobs.SAVE, request.user, {"sure": d.get("sure")})
    elif what == "undo":
        if why := undo.why_not(imp):
            raise BusinessRuleError(why, code="no_undo", status_code=409)
        jobs.begin([imp], jobs.UNDO, request.user)
    elif what == "columns":
        service.set_columns(imp, request.user, d)
    elif what == "range":
        service.set_range(imp, request.user, d.get("from"), d.get("to"))
    elif what == "password":
        service.unlock(imp, request.user, str(d.get("password") or ""))
    elif what == "place":
        service.place(imp, request.user, d)
    else:
        raise BusinessRuleError("There is no such step.", status_code=404)
    return _answer(imp)


@api_view(["POST"])
def save_many(request):
    """{imports: [ids]}: saves the return files that were looked through, one after the other in the background."""
    firm = rights.need(request, "PREPARE")
    ids = request.data.get("imports")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        raise BusinessRuleError("Say which files.")
    found = list(StagedImport.objects.filter(firm=firm, pk__in=ids, kind="TDS_FILE", status="parsed").order_by("pk"))
    if len(found) != len(set(ids)):
        raise BusinessRuleError("One of these files cannot be saved as it is. Look at the list again.")
    jobs.begin(found, jobs.SAVE, request.user, later=len(found) > 1)
    return reply({"imports": [service.as_json(_fresh(i)) for i in found]})


@api_view(["GET"])
def marked(request, pk: int):
    """The file with its wrong cells in red and the reason beside them. It has the PANs of the file in it."""
    imp = _imp(request, pk)
    rights.need(request, "PAN")
    if imp.status not in ("parsed", "posted"):
        raise BusinessRuleError("There is nothing to mark in this file.")
    name, content = book.marked(imp, service.stored(imp))
    audit_event(imp, "downloaded", f"File with the wrong cells marked: {name}")
    return _sent(name, content)
