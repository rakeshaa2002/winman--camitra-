"""
The GST side over HTTP: registrations, returns and the portal. The pages of the web app call screen_views.py for the rest.

A login goes in through credential() and never comes out. Everything that talks to the portal is outside a transaction, so
that the log of the login's use stands even if the session fails.
"""
import datetime as dt
from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.core.views import require_firm

from . import einvoice, entries, history, hsn_list, registrations, rules, services, settings, vault
from .adapters import adapter
from .models import FORM_NAMES, PORTALS, GstCredential, GstCredentialUse, GstPortalRequest, GstRegistration, GstReturn, GstSession, PortalRow
from .periods import Period, financial_year
from .reading import reading


def _exact(data):
    """Amounts go out as text, "1180.00": as a number they would lose their exactness on the way."""
    if isinstance(data, Decimal):
        return format(data, "f")
    if isinstance(data, dict):
        return {k: _exact(v) for k, v in data.items()}
    return [_exact(v) for v in data] if isinstance(data, (list, tuple)) else data


def reply(data=None, **kwargs) -> Response:
    return Response(_exact(data), **kwargs)


def _day(value, name: str) -> dt.date:
    try:
        return dt.date.fromisoformat(str(value or ""))
    except ValueError:
        raise BusinessRuleError(f"{name}: write the date as YYYY-MM-DD.") from None


def _reg(request, pk) -> GstRegistration:
    return get_object_or_404(GstRegistration.objects.select_related("client", "firm"), pk=pk, firm=require_firm(request))


def _ret(request, pk) -> GstReturn:
    return get_object_or_404(GstReturn.objects.select_related("registration", "firm"), pk=pk, firm=require_firm(request))


def _span(s, *fields) -> dict:
    return {**{f: getattr(s, f) for f in fields}, "valid_from": s.valid_from, "valid_to": s.valid_to, "source": s.source}


def reg_json(reg: GstRegistration) -> dict:
    today = timezone.localdate()
    can, why = registrations.may_use_qrmp(reg, today)
    now = reg.type_on(today)
    return {"id": reg.id, "client": reg.client_id, "gstin": reg.gstin, "state_code": reg.state_code, "trade_name": reg.trade_name, "status": reg.status, "valid_from": reg.valid_from, "valid_to": reg.valid_to,
            "einvoice_from": reg.einvoice_from, "tax_payer_type": now.tax_payer_type if now else None, "types": [_span(s, "tax_payer_type", "composition_category") for s in reg.type_spans.all()],
            "schemes": [_span(s, "scheme") for s in reg.schemes.all()], "quarterly": {"allowed": can, "why": why},
            "turnovers": [{"financial_year": t.financial_year, "measure": t.measure, "amount": t.amount, "read_at": t.read_at} for t in reg.turnovers.order_by("-financial_year")]}


def request_json(r: GstPortalRequest, history_too=False) -> dict:
    out = {"id": r.id, "gstin": r.registration.gstin, "return": r.ret_id, "what": r.what, "form": r.form, "period": r.period.label, "dataset": r.dataset, "direction": r.direction, "transport": r.transport,
           "portal": r.portal, "reference": r.reference, "submitted_at": r.submitted_at, "status": r.status, "status_label": r.get_status_display(), "poll_after": r.poll_after, "completed_at": r.completed_at,
           "outstanding": r.outstanding, "can_check_now": r.outstanding, "check": f"/api/gst/requests/{r.id}/check", "release_note": r.release_note}
    if history_too:
        out["history"] = [{"at": a.at, "user": a.user.username if a.user_id else "Scheduled check", "step": a.step, "reference": a.reference, "status": a.status, "note": a.note,
                           "error_report": a.error_report.content if a.error_report_id else None} for a in r.attempts.select_related("user", "error_report")]
    return out


def session_json(s: GstSession) -> dict:
    return {"id": s.id, "gstin": s.registration.gstin, "portal": s.portal, "state": s.state, "asked_for": s.asked_for, "picture": s.picture, "expires_at": s.expires_at, "answer": f"/api/gst/sessions/{s.id}/answer"}


def ret_json(ret: GstReturn) -> dict:
    p = ret.period
    return {"id": ret.id, "gstin": ret.registration.gstin, "form": ret.form, "form_label": FORM_NAMES[ret.form], "period": p.label, "period_type": p.type, "period_start": p.start, "period_end": p.end,
            "entered_against": p.entered_against, "financial_year": ret.financial_year, "due_date": ret.due_date, "filed_on": ret.filed_on, "arn": ret.arn}


def _outcome(result: dict) -> Response:
    """Of start() and give_code(): what was done, or who has to do what before it can go on."""
    if "waiting" in result:
        return reply({"waiting": session_json(result["waiting"])}, status=status.HTTP_202_ACCEPTED)
    show = lambda x: request_json(x) if isinstance(x, GstPortalRequest) else x  # noqa: E731
    done = result["done"]
    return reply({"done": [show(x) for x in done] if isinstance(done, list) else show(done), "failed": result.get("failed", [])})


# ---------------------------------------------------------------- registrations

@api_view(["GET", "POST"])
def client_registrations(request, client_id):
    client = get_object_or_404(Client, pk=client_id, firm=require_firm(request))
    if request.method == "POST":
        d = request.data
        reg = registrations.register(client, str(d.get("gstin") or ""), _day(d.get("valid_from"), "Registered from"), d.get("tax_payer_type") or "", d.get("composition_category") or "", str(d.get("trade_name") or ""))
        return reply(reg_json(reg), status=status.HTTP_201_CREATED)
    with reading():
        return reply([reg_json(r) for r in client.gst_registrations.prefetch_related("type_spans", "schemes")])


@api_view(["GET", "POST"])
def registration(request, reg_id):
    """POST {tax_payer_type, composition_category, valid_from} or {scheme, valid_from}: what holds from that day on.
    POST {status, last_day}: suspended, active again, or cancelled after that day."""
    reg = _reg(request, reg_id)
    if request.method == "POST" and "status" in request.data:
        registrations.set_status(reg, request.data["status"], _day(request.data["last_day"], "Last day") if request.data.get("last_day") else None)
    elif request.method == "POST":
        since = _day(request.data.get("valid_from"), "From")
        if "scheme" in request.data:
            registrations.set_scheme(reg, request.data["scheme"], since)
        else:
            registrations.set_type(reg, request.data.get("tax_payer_type") or "", since, request.data.get("composition_category") or "")
    return reply(reg_json(reg))


@api_view(["GET"])
def dues(request, reg_id):
    """What is due for the periods ending in ?from= .. ?to= (this financial year if not said)."""
    reg = _reg(request, reg_id)
    year = Period.containing("YEAR", timezone.localdate())
    q = request.query_params
    start, end = (_day(q["from"], "From") if q.get("from") else year.start), (_day(q["to"], "To") if q.get("to") else year.end)
    return reply([{"form": d.form, "form_label": FORM_NAMES[d.form], "kind": d.kind, "period": d.period.label, "period_type": d.period.type, "period_start": d.period.start, "period_end": d.period.end,
                      "entered_against": d.period.entered_against, "due_date": d.due_date, "optional": d.optional, "needed": d.needed, "note": d.note} for d in registrations.dues(reg, start, end)])


@api_view(["GET", "POST"])
def returns(request, reg_id):
    """POST {form, day}: opens the return whose period has the day."""
    reg = _reg(request, reg_id)
    if request.method == "POST":
        ret = registrations.open_return(reg, request.data.get("form") or "", _day(request.data.get("day"), "Day"))
        return reply(ret_json(ret), status=status.HTTP_201_CREATED)
    return reply([ret_json(r) for r in reg.returns.select_related("registration")])


@api_view(["GET"])
def service_cap(request, reg_id):
    return reply(history.composition_service_cap(_reg(request, reg_id), request.query_params.get("fy") or financial_year(timezone.localdate())))


# ---------------------------------------------------------------- one return

@api_view(["GET"])
def one_return(request, ret_id):
    """The return with every row and cell: its colour, what can be typed in it, and why nothing can if it is locked."""
    ret = _ret(request, ret_id)
    lock = ret.lock()
    return reply({**ret_json(ret), "lock": lock, "transport": settings.transport_for(ret.registration, ret.form, ret).as_json(),
                     "requests": [request_json(r) for r in ret.requests.select_related("registration")],
                     "rows": [entries.row_json(r, bool(lock)) for r in entries.rows(ret)], "cells": [entries.cell_json(ret, c, bool(lock)) for c in ret.cells.select_related("converted_by")]})


@api_view(["GET"])
def to_send_again(request, ret_id):
    ret = _ret(request, ret_id)
    locked = bool(ret.lock())
    return reply([entries.row_json(r, locked) for r in entries.to_send_again(ret)])


@api_view(["POST"])
def add_row(request, ret_id):
    """{table, data, anyway}"""
    ret, code = _ret(request, ret_id), str(request.data.get("table") or "")
    einvoice.fetched_first(ret, [code], bool(request.data.get("anyway")))
    row, warnings = entries.save_row(ret, code, request.data.get("data") or {})
    return reply({**entries.row_json(row), "warnings": warnings}, status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE", "POST"])
def one_row(request, ret_id, table, row_id):
    """PATCH changes it. DELETE takes it away, or marks it for deletion if the portal has it; POST takes that mark back."""
    ret = _ret(request, ret_id)
    row: PortalRow = get_object_or_404(entries.table(table), pk=row_id, ret=ret)
    warnings = []
    if request.method == "PATCH":
        about = einvoice.warning(row)
        row, warnings = entries.save_row(ret, table, request.data, row)
        warnings = [*about, *warnings]
    elif request.method == "DELETE":
        row.remove()
        if row.pk is None:
            return reply(status=status.HTTP_204_NO_CONTENT)
    else:
        row.keep_after_all()
    return reply({**entries.row_json(row), "warnings": warnings})


@api_view(["POST"])
def one_cell(request, ret_id):
    """{key, do: "convert" | "enter" | "give_back", value}"""
    ret, key, do = _ret(request, ret_id), str(request.data.get("key") or ""), request.data.get("do")
    steps = {"convert": lambda: entries.convert(ret, key), "enter": lambda: entries.enter(ret, key, request.data.get("value")), "give_back": lambda: entries.give_back(ret, key)}
    if do not in steps:
        raise BusinessRuleError("Say what to do with the cell: convert, enter or give_back.")
    return reply(entries.cell_json(ret, steps[do]()))


# ---------------------------------------------------------------- the portal

@transaction.non_atomic_requests
@api_view(["POST"])
def send(request, ret_id):
    return _outcome(services.start({"do": services.SEND, "ret": _ret(request, ret_id).id}, request.user))


@transaction.non_atomic_requests
@api_view(["POST"])
def fetch(request, ret_id):
    """{dataset}: MAIN if not said"""
    return _outcome(services.start({"do": services.FETCH, "ret": _ret(request, ret_id).id, "dataset": str(request.data.get("dataset") or "MAIN")[:20]}, request.user))


@transaction.non_atomic_requests
@api_view(["POST"])
def read_profile(request, reg_id):
    return _outcome(services.start({"do": services.PROFILE, "registration": _reg(request, reg_id).id}, request.user))


@transaction.non_atomic_requests
@api_view(["POST"])
def check(request, request_id):
    """Asks the portal now, whether or not the time it named has come."""
    req = get_object_or_404(GstPortalRequest, pk=request_id, firm=require_firm(request))
    if not req.outstanding:
        return reply({"done": request_json(req), "failed": []})
    return _outcome(services.start({"do": services.CHECK, "request": req.id}, request.user))


@transaction.non_atomic_requests
@api_view(["POST"])
def answer(request, session_id):
    """{code}: the captcha or the one-time password somebody has. It is used once and not kept."""
    session = get_object_or_404(GstSession, pk=session_id, registration__firm=require_firm(request))
    return _outcome(services.give_code(session, str(request.data.get("code") or ""), request.user))


@api_view(["GET"])
def requests(request):
    found = GstPortalRequest.objects.filter(firm=require_firm(request)).select_related("registration")
    waiting = GstSession.objects.filter(registration__firm=request.user.firm, state=GstSession.WAITING).select_related("registration")
    return reply({"requests": [request_json(r) for r in found[:200]], "sign_in": [session_json(s) for s in waiting]})


@api_view(["GET", "POST"])
def one_request(request, request_id):
    """With its whole history. POST {note}: it is not waited for any more, and why."""
    req = get_object_or_404(GstPortalRequest, pk=request_id, firm=require_firm(request))
    if request.method == "POST":
        req = services.stop_waiting(req, request.user, str(request.data.get("note") or ""))
    return reply(request_json(req, history_too=True))


@api_view(["GET", "PUT", "DELETE"])
def credential(request, reg_id, portal):
    """Whether a login is saved for this GSTIN on this portal, and every use of it. The password goes in and never comes out."""
    reg = _reg(request, reg_id)
    if portal not in dict(PORTALS):
        raise BusinessRuleError(f"'{portal}' is not a portal.", status_code=404)
    if request.method == "PUT":
        vault.save(reg, portal, str(request.data.get("username") or ""), str(request.data.get("password") or ""))
    cred = GstCredential.objects.filter(registration=reg, portal=portal).select_related("updated_by").first()
    if request.method == "DELETE" and cred:
        cred.delete()
        GstSession.objects.filter(registration=reg, state__in=(GstSession.WAITING, GstSession.OPEN)).update(state=GstSession.ENDED, sealed_state="", picture="", work=[])
        cred = None
    uses = GstCredentialUse.objects.filter(registration=reg, portal=portal).select_related("user")[:50]
    return reply({"portal": portal, "saved": cred is not None, "username": cred.username if cred else "", "saved_at": cred.updated_at if cred else None,
                     "saved_by": cred.updated_by.username if cred and cred.updated_by_id else "", "can_store": vault.ready(),
                     "uses": [{"user": u.user.username if u.user_id else "Scheduled check", "period": u.period, "purpose": u.purpose, "outcome": u.outcome, "at": u.timestamp} for u in uses]})


# ---------------------------------------------------------------- settings and tables

@api_view(["GET", "PUT"])
def transport(request):
    """PUT {scope, value, form, client, return}. GET ?registration=&form=: what holds there, and whether it works on this installation."""
    firm = require_firm(request)
    if request.method == "PUT":
        d, scope = request.data, request.data.get("scope")
        settings.put(request.user, scope, d.get("value"), d.get("form") or "", firm=firm, client=get_object_or_404(Client, pk=d.get("client") or 0, firm=firm) if scope == "client" else None,
                     ret=_ret(request, d.get("return") or 0) if scope == "return" else None)
        return reply(status=status.HTTP_204_NO_CONTENT)
    form = request.query_params.get("form") or "GSTR1"
    if form not in FORM_NAMES:
        raise BusinessRuleError(f"'{form}' is not a form.")
    reg = _reg(request, request.query_params.get("registration") or 0)
    held = settings.transport_for(reg, form)
    return reply({**held.as_json(), "not_ready": adapter(held.transport).why_not()})


@api_view(["GET"])
def hsn_codes(request):
    """?q= digits or words, ?kind=goods|services: codes of the GST network to choose from."""
    kind = request.query_params.get("kind") or ""
    return reply(hsn_list.find(request.query_params.get("q") or "", {"goods": False, "services": True}.get(kind)))


@api_view(["GET"])
def tables(request):
    """Figures and states as they hold on ?on= (today if not said)."""
    require_firm(request)
    on = _day(request.query_params["on"], "On") if request.query_params.get("on") else timezone.localdate()
    return reply({"on": on, "gst_rates": [r.normalize() for r in rules.options("gst_rate", on)], "limited_rates": [r for r in rules.options("gst_rate", on) if rules.limited_since(r, on)], "b2cl_threshold": rules.value("b2cl_threshold", on), "b2cl_label": rules.b2c_large_label(on),
                     "states": [{"code": s.code, "name": s.name, "registers": s.registers} for s in rules.states(on)]})
