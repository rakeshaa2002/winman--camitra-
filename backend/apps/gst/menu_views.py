"""
The menu "Forms" over HTTP, and what is behind it: papers (to read, as Excel, as Word), the data of the year, the yearly
checks against GSTR-2A and GSTR-2B, the tasks for forms that are filled in on the portal, and the instructions.
"""
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.views import require_firm

from . import annual_recon, entries, menu, paper, paper_files, settings, tasks, yearbook
from .filing_views import _file
from .models import GstRegistration, GstTask, GstTaskFile
from .periods import MONTH, QUARTER, YEAR, Period
from .recon_screen import of_reg
from .recon_views import WORKBOOK
from .views import _day, _outcome, _reg, reply


def _period(request) -> Period:
    """?on= any day of it, &type= MONTH (if not said), QUARTER or YEAR"""
    type_ = request.query_params.get("type") or MONTH
    if type_ not in (MONTH, QUARTER, YEAR):
        raise BusinessRuleError(f"type: {MONTH}, {QUARTER} or {YEAR}.")
    return Period.containing(type_, _day(request.query_params.get("on"), "on"))


@api_view(["GET"])
def forms_menu(request, reg_id):
    return reply(menu.of(_reg(request, reg_id), _day(request.query_params.get("on"), "on"), request.query_params.get("type") or "", request.user))


@api_view(["GET"])
def guide(request, reg_id):
    return reply(menu.guide(_reg(request, reg_id), _day(request.query_params.get("on"), "on"), request.query_params.get("type") or ""))


@api_view(["GET"])
def one_paper(request, reg_id, kind):
    """?on=&type=. &as=xlsx or docx: the file"""
    reg, period, ending = _reg(request, reg_id), _period(request), request.query_params.get("as") or ""
    if ending and ending not in paper_files.FILES:
        raise BusinessRuleError(f"as: {', '.join(paper_files.FILES)}.")
    made = paper.make(reg, kind, period)
    if not ending:
        return reply({"registration": of_reg(reg), "on": period.end, "type": period.type, **paper.as_json(made, kind)})
    content, write = paper_files.FILES[ending]
    name = entries.writable(paper_files.name_of(made, reg.gstin, ending))
    return HttpResponse(write(made), content_type=content, headers={"Content-Disposition": f'attachment; filename="{name.encode("ascii", "replace").decode()}"', "Access-Control-Expose-Headers": "Content-Disposition"})


@api_view(["GET", "PUT"])
def yearly(request, reg_id, key):
    """R2A: the books of the year against GSTR-2A; R2B: against GSTR-2B. ?on=&part=&view=. &window=1: as the window of one table shows
    it; &as=xlsx: its rows as an Excel file. PUT {scope, value}: the difference that is ignored."""
    reg, year = _reg(request, reg_id), Period.containing(YEAR, _day(request.query_params.get("on"), "on"))
    if key not in annual_recon.SOURCES or not annual_recon.there_was(key, year):
        raise BusinessRuleError("GSTR-2B did not exist in that year." if key == "R2B" else "R2A or R2B.", status_code=404)
    q = request.query_params
    if request.method == "PUT":
        scope = str(request.data.get("scope") or "")
        settings.put_shown(request.user, scope, settings.TOLERANCE, request.data.get("value"), firm=reg.firm if scope == "firm" else None, client=reg.client if scope == "client" else None)
    if q.get("as") == "xlsx":
        name, raw = annual_recon.workbook(reg, year.financial_year, key, q.get("part") or "", q.get("view") or "")
        return HttpResponse(raw, content_type=WORKBOOK, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})
    if q.get("window"):
        return reply({"registration": of_reg(reg), "on": year.end, **annual_recon.window(reg, year.financial_year, key, q.get("part") or "", q.get("view") or "")})
    return reply({"registration": of_reg(reg), "return": None, "on": year.end, "label": f"{annual_recon.SAID[annual_recon.SOURCES[key]]} Annual Reconciliation",
                  **annual_recon.payload(reg, year.financial_year, key, request.query_params.get("view") or "", request.query_params.get("part") or "")})


@transaction.non_atomic_requests
@api_view(["GET", "POST"])
def year_data(request, reg_id):
    """GET ?on=: the list. POST {form, on}: asks the portal for one of them."""
    reg = _reg(request, reg_id)
    if request.method == "GET":
        return reply({"registration": of_reg(reg), **yearbook.of_year(reg, Period.containing(YEAR, _day(request.query_params.get("on"), "on")))})
    got = yearbook.fetch(reg, str(request.data.get("form") or ""), _day(request.data.get("on"), "on"), request.user)
    if got.get("waiting"):
        return _outcome({"waiting": got["waiting"]})
    if "import" in got:
        return reply({"import": got["import"].id, "status": got["import"].status}, status=status.HTTP_202_ACCEPTED)
    return _outcome(got)


# ---------------------------------------------------------------- tasks

def _task(request, pk) -> GstTask:
    return get_object_or_404(GstTask.objects.select_related("registration__client", "firm"), pk=pk, firm=require_firm(request))


@api_view(["GET"])
def all_tasks(request):
    """Of every client. ?status=&kind="""
    return reply(tasks.of_firm(require_firm(request), request.query_params.get("status") or "", request.query_params.get("kind") or ""))


@api_view(["GET", "POST"])
def tasks_of(request, reg_id):
    """GET ?on=&type=. POST {kind, start, end or event_on, due_date, reference, note}"""
    reg: GstRegistration = _reg(request, reg_id)
    if request.method == "GET":
        return reply(tasks.of_reg(reg, _period(request)))
    return reply(tasks.as_json(tasks.save(reg, request.data)), status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
def one_task(request, task_id):
    """PATCH {status, filed_on, arn, due_date (blank: as the rules say), event_on, reference, note}"""
    task = _task(request, task_id)
    if request.method == "DELETE":
        tasks.remove(task)
        return reply(status=status.HTTP_204_NO_CONTENT)
    return reply(tasks.as_json(tasks.save(task.registration, request.data, task)))


@api_view(["POST"])
def task_files(request, task_id):
    task = _task(request, task_id)
    raw, name = _file(request, needed=True)
    tasks.attach(task, raw, name)
    return reply(tasks.as_json(task), status=status.HTTP_201_CREATED)


@api_view(["GET", "DELETE"])
def task_file(request, task_id, file_id):
    held = get_object_or_404(GstTaskFile, pk=file_id, task=_task(request, task_id))
    if request.method == "DELETE":
        held.delete()
        return reply(status=status.HTTP_204_NO_CONTENT)
    name = held.name.encode("ascii", "replace").decode().replace('"', "'")
    return HttpResponse(bytes(held.raw), content_type=held.content_type, headers={"Content-Disposition": f'inline; filename="{name}"', "X-Content-Type-Options": "nosniff", "Access-Control-Expose-Headers": "Content-Disposition"})
