"""The firm's view of TDS and TCS over HTTP: dashboard, reminders, tasks, reports, and the TDS part of the tax audit report."""
from __future__ import annotations

from django.core.cache import cache
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, User, audit_event
from apps.filing import alerts
from apps.filing.models import Alert
from apps.gst import paper as papers
from apps.gst.reading import reading
from apps.gst.views import reply

from .. import fields, returns, rights
from ..check_views import _sent
from ..models import QUARTERLY, TanRegistration, TdsAudit
from . import audit, dashboard, registers, reminders, tasks

A_DAY = 24 * 60 * 60


def _as(made, ending: str | None, kind: str):
    """The paper itself: to read, or as a file."""
    from .. import reports
    return _sent(*reports.as_file(made, ending)) if ending else reply(papers.as_json(made, kind))


def _people(firm) -> list[dict]:
    return [{"value": u.id, "label": str(u), "reviews": rights.can(u, "REVIEW")} for u in User.objects.filter(firm=firm, is_active=True).order_by("username")]


def _client(request, pk: int, right: str = "VIEW") -> Client:
    return get_object_or_404(Client.objects.select_related("firm"), pk=pk, firm=rights.need(request, right))


@api_view(["GET"])
def the_dashboard(request):
    firm = rights.need(request)
    with reading():
        if ending := request.query_params.get("as"):
            return _as(dashboard.paper(firm, request.query_params), ending, "dashboard")
        return reply({**dashboard.overview(firm, request.query_params), "users": _people(firm), "can": rights.of(request.user)})


# ---------------------------------------------------------------- reminders

@api_view(["GET", "POST"])
def the_reminders(request):
    """
    GET: my reminders, or with all=1 everybody's. The first look of a day works them out, so that they are there without a scheduler too.
    POST: works them out again, now.
    """
    firm = rights.need(request)
    today = clock.today()
    if request.method == "POST" or cache.add(f"tds-reminders:{firm.pk}:{today}", 1, A_DAY):
        with reading():
            reminders.run(firm)
    found = reminders.waiting(firm, None if fields.yes(request.query_params.get("all")) else request.user)
    rows = [reminders.as_json(a, today) for a in found]
    rows.sort(key=lambda r: (not r["late"], r["act_by"] or today, r["id"]))
    return reply({"rows": rows, "late": sum(r["late"] for r in rows), "mail": alerts.mail_is_set_up()})


@api_view(["POST"])
def reminder_seen(request, pk: int):
    firm = rights.need(request)
    a = get_object_or_404(Alert, pk=pk, firm=firm, computation=None, subject__startswith=reminders.OURS)
    if a.to_user_id not in (None, request.user.pk) and not rights.can(request.user, "REVIEW"):
        raise BusinessRuleError("This reminder is for somebody else.", code="no_right", status_code=403)
    alerts.seen(a, request.user)
    return reply(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- tasks

@api_view(["GET", "POST", "PATCH"])
def the_tasks(request):
    """GET: the list. POST {fy, quarter, reviewer, tan, purpose}: makes them. PATCH {ids, state, note, who, due}: changes them."""
    if request.method == "POST":
        return reply(tasks.create(rights.need(request, "PREPARE"), request.data), status=status.HTTP_201_CREATED)
    if request.method == "PATCH":
        return reply({"changed": tasks.change(rights.need(request, "PREPARE"), request.data, request.user)})
    firm = rights.need(request)
    with reading():
        return reply({**tasks.listed(firm, request.query_params, request.user), "users": _people(firm), "me": request.user.pk, "forms": [{"value": k, "label": v} for k, v in QUARTERLY], "can": rights.of(request.user)})


@api_view(["GET", "PUT"])
def task_steps(request):
    """The template of the firm. PUT {steps: [...]}, or null for the usual ones."""
    if request.method == "PUT":
        tasks.save_template(rights.need(request, "REVIEW"), request.data.get("steps"))
    return reply({**tasks.template(rights.need(request)), "can": rights.of(request.user)})


# ---------------------------------------------------------------- reports

def _clients(firm) -> list[dict]:
    """The clients with a TAN, and their TANs."""
    out: dict = {}
    for t in TanRegistration.objects.filter(firm=firm, client__unsaved=False).select_related("client").order_by("client__name", "client_id", "id"):
        out.setdefault(t.client_id, {"id": t.client_id, "name": t.client.name, "tans": []})["tans"].append({"id": t.pk, "tan": rights.masked(t.tan) + (f", {t.branch}" if t.branch else "")})
    return list(out.values())


@api_view(["GET"])
def report_list(request):
    firm = rights.need(request)
    return reply({"clients": _clients(firm), "years": returns.years(), "reports": [{"value": k, "label": name, "pans": k in registers.WITH_PANS} for k, (name, _) in registers.REPORTS.items()],
                  "forms": [{"value": k, "label": v} for k, v in QUARTERLY], "can": rights.of(request.user)})


@api_view(["GET"])
def one_report(request, client_id: int, kind: str):
    """?fy=&tan=&purpose=&quarter=; as=xlsx, pdf or docx: the file; full=1: with the whole PANs, for those who may see them."""
    client = _client(request, client_id)
    full = fields.yes(request.query_params.get("full")) and kind in registers.WITH_PANS
    if full:
        rights.need(request, "PAN")
        audit_event(client, "revealed", "PANs of the deductees shown in full, in a TDS report")
    with reading():
        made = registers.make(client.firm, client, kind, request.query_params, full)
        return _as(made, request.query_params.get("as"), kind)


# ---------------------------------------------------------------- the TDS part of the tax audit report

def _audit(request, client_id: int, fy: str, right: str = "VIEW") -> TdsAudit:
    client = _client(request, client_id, right)
    if fy not in {y["fy"] for y in returns.years()} and not client.tans.filter(returns__fy=fy).exists():
        raise BusinessRuleError("Pick a year.", status_code=404)
    if not client.tans.exists():
        raise BusinessRuleError("This client has no TAN.", status_code=404)
    return audit.of(client.firm, client, fy)


@api_view(["GET"])
def audit_list(request):
    """The clients with a TAN, and how far the report of the year is."""
    firm = rights.need(request)
    years = returns.years()
    fy = request.query_params.get("fy") or years[min(1, len(years) - 1)]["fy"]  # the year that is over
    held = {x.client_id: x for x in TdsAudit.objects.filter(firm=firm, fy=fy).select_related("confirmed_by").defer("figures")}
    rows = [{**c, "state": "" if c["id"] not in held else "confirmed" if held[c["id"]].confirmed_at else "draft", "by": str(held[c["id"]].confirmed_by or "") if c["id"] in held else ""} for c in _clients(firm)]
    return reply({"rows": rows, "fy": fy, "years": years})


@api_view(["GET", "PATCH"])
def one_audit(request, client_id: int, fy: str):
    record = _audit(request, client_id, fy, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "PATCH":
        audit.change(record, request.data)
    with reading():
        if ending := request.query_params.get("as"):
            return _as(audit.paper(record), ending, "audit")
        return reply({**audit.page(record), "client_id": record.client_id, "can": rights.of(request.user)})


@api_view(["POST"])
def audit_step(request, client_id: int, fy: str, step: str):
    """confirm: keeps the figures of today. open: works on it again."""
    record = _audit(request, client_id, fy, "REVIEW")
    if step not in ("confirm", "open"):
        raise BusinessRuleError("There is no such step.", status_code=404)
    with transaction.atomic():
        record = audit.confirm(record, request.user) if step == "confirm" else audit.reopen(record)
    with reading():
        return reply({**audit.page(record), "client_id": record.client_id, "can": rights.of(request.user)})
