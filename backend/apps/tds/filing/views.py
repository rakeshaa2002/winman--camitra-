"""Filing, the status at the department, what is asked for at TRACES, the defaults, and the correction, over HTTP."""
from __future__ import annotations

import json

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, audit_event
from apps.gst.reading import reading
from apps.gst.views import reply
from apps.imports.staging import Unreadable
from apps.portal.models import OF_TDS, PendingRequest

from .. import fields, law, reports, rights
from ..check_views import _sent, _upload
from ..correct import base, page as corrections
from ..models import NEW_LAW, QUARTERLY, STATUSES, TdsDefault, TdsReturn
from ..views import _ret, _tan
from . import asked, justify, receipt, review, service, status_list

RIGHT = {"ask": "PREPARE", "take_back": "PREPARE", "approve": "REVIEW", "send_back": "REVIEW", "uploaded": "FILE", "verified": "FILE", "undo": "FILE"}


def _whole(request) -> bool:
    """The whole PANs were asked for, and may be seen."""
    if not fields.yes(request.query_params.get("full")):
        return False
    rights.need(request, "PAN")
    return True


def _day(data, name: str, label: str):
    return fields.date(data.get(name), label)


# ---------------------------------------------------------------- the five steps

@api_view(["GET", "POST"])
def filing(request, ret_id: int):
    """GET: the page. POST {do, note, how, step}: ask, approve, send_back, take_back, uploaded, verified, undo."""
    if request.method == "GET":
        ret = _ret(request, ret_id)
        with reading():
            limit = base.time_limit(ret, clock.today()) if ret.locked else None
            return reply({**service.page(ret, request.user), "requests": asked.of_return(ret), "can_ask_for": [{"value": k, "label": v} for k, v in OF_TDS], "limit": limit, "no_correction": base.cannot(ret, clock.today()) if ret.locked else "",
                          "defaults": ret.defaults.filter(settled="").count()})
    do = str(request.data.get("do") or "")
    if do not in RIGHT:
        _ret(request, ret_id)
        raise BusinessRuleError("Say what was done.")
    ret, note = _ret(request, ret_id, RIGHT[do]), request.data.get("note") or ""
    with transaction.atomic():
        if do == "ask":
            review.ask(ret, request.user, note)
        elif do == "approve":
            review.approve(ret, request.user, note)
        elif do == "send_back":
            review.send_back(ret, request.user, note)
        elif do == "take_back":
            review.take_back(ret, request.user)
        elif do == "undo":
            service.undo(ret, str(request.data.get("step") or ""))
        else:
            service.step(ret, do.upper(), str(request.data.get("how") or ""))
    return reply({"status": ret.status})


@api_view(["GET"])
def package(request, ret_id: int):
    """The ZIP for the portal. It has every PAN of the return in it."""
    ret = _ret(request, ret_id, "FILE")
    rights.need(request, "PAN")
    name, raw = service.package(ret)
    audit_event(ret, "downloaded", f"The file for the portal: {name}")
    return _sent(name, "application/zip", raw)


@api_view(["POST"])
def the_receipt(request, ret_id: int):
    """The acknowledgement. Without save=1 it only says what is in it. {token_no, ack_no, filed_on, elsewhere, go_on}"""
    ret = _ret(request, ret_id, "FILE")
    given = _upload(request) if request.FILES.get("file") else None
    said, why = receipt.read(*given) if given else ({}, "")
    if not fields.yes(request.data.get("save")):
        if given is None:
            raise BusinessRuleError("Choose the acknowledgement.")
        return reply({"found": {k: said[k] for k in ("token_no", "ack_no", "filed_on") if k in said}, "why": why, "tan": masked_tan(said), "form": said.get("form", ""), "quarter": said.get("quarter"), "fy": said.get("fy", "")})
    service.filed(ret, request.data, given, said)
    return reply({"status": ret.status, "token_no": ret.token_no}, status=status.HTTP_201_CREATED)


def masked_tan(said: dict) -> str:
    return rights.masked(said["tan"]) if said.get("tan") else ""


@api_view(["POST"])
def the_status(request, ret_id: int):
    """{status, on, note}: what TRACES says about this return, entered by hand."""
    ret = _ret(request, ret_id, "PREPARE")
    with transaction.atomic():
        service.said_by_department(ret, str(request.data.get("status") or ""), _day(request.data, "on", "Date"), request.data.get("note") or "")
    return reply({"status": ret.status})


@api_view(["POST"])
def again(request, ret_id: int):
    """A rejected return is filed anew."""
    return reply({"id": service.again(_ret(request, ret_id, "PREPARE")).pk}, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- all returns of the firm

@api_view(["GET", "POST"])
def statuses(request):
    """GET ?fy=&purpose=&quarter=&status=&search=, ?as=xlsx: the file. POST: the list of TRACES; without save=1 it only says what it would change."""
    if request.method == "GET":
        firm, given = rights.need(request), request.query_params
        with reading():
            if given.get("as"):
                return _sent(*reports.as_file(status_list.paper(firm, given), given["as"]))
            years = sorted(set(TdsReturn.objects.filter(firm=firm, locked=True).order_by().values_list("fy", flat=True)), reverse=True)
            return reply({**status_list.overview(firm, given), "years": years, "statuses": [{"value": k, "label": v} for k, v in STATUSES if k not in ("DRAFT", "REVIEW", "READY")] + [{"value": status_list.LOOK, "label": "Time to look"}],
                          "forms": [{"value": p, "label": " / ".join(dict.fromkeys(f.number for f in law.forms() if f.purpose == p))} for p, _ in QUARTERLY],
                          "shown": status_list.SHOWN, "links": law.links(NEW_LAW), "can": rights.of(request.user)})
    firm = rights.need(request, "PREPARE")
    name, raw = _upload(request)
    tan = _tan(request, request.data["tan"], "PREPARE") if str(request.data.get("tan") or "").isdecimal() else None
    fy, save = str(request.data.get("fy") or ""), fields.yes(request.data.get("save"))
    try:
        with reading():
            lines = (status_list.take if save else status_list.read)(firm, name, raw, fy, tan.pk if tan else None)
    except Unreadable as exc:
        raise BusinessRuleError(str(exc), code="unreadable") from exc
    count = {k: sum(1 for x in lines if x.action == k) for k in ("change", "same", "none")}
    return reply({"lines": [x.as_json() for x in lines[:status_list.SHOWN]], "total": len(lines), "count": count, "saved": save}, status=status.HTTP_201_CREATED if save else status.HTTP_200_OK)


# ---------------------------------------------------------------- what is asked for at TRACES

@api_view(["POST"])
def requests(request, ret_id: int):
    """{source, reference, on}: the user has asked for it on TRACES."""
    p = asked.ask(_ret(request, ret_id, "PREPARE"), str(request.data.get("source") or ""), request.data.get("reference") or "", request.data.get("on"))
    return reply(asked.as_json(p), status=status.HTTP_201_CREATED)


@api_view(["PATCH"])
def one_request(request, pk: int):
    p = get_object_or_404(PendingRequest.objects.exclude(tds_return=None), pk=pk, firm=rights.need(request, "PREPARE"))
    return reply(asked.as_json(asked.change(p, request.data)))


@api_view(["GET"])
def the_proof(request, ret_id: int):
    """?challan=: another one. ?full=1: the whole PANs, to be copied."""
    ret, full = _ret(request, ret_id), _whole(request)
    given = request.query_params.get("challan") or ""
    if full:
        audit_event(ret, "revealed", "PANs shown in full, for the proof that TRACES asks for")
    with reading():
        return reply(asked.proof(ret, int(given) if given.isdecimal() else None, full))


# ---------------------------------------------------------------- the defaults

def _lines(data) -> list:
    """With a file beside them the lines come as text."""
    given = data.get("lines")
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError:
            given = None
    if not isinstance(given, list):
        raise BusinessRuleError("The lines of the report are missing.")
    return given


def _pay_as(ret: TdsReturn) -> dict | None:
    """The type of payment to choose for a demand."""
    given = law.param("demand_minor_head", clock.today(), ret.firm_id)
    return None if given is None else {"value": str(int(given)), "label": law.code_name("MINOR", ret.law, str(int(given)))}


@api_view(["GET", "POST"])
def defaults(request, ret_id: int):
    """GET: what the department found wrong. POST with a report and without save=1: what is in it. With save=1 {lines, net}: these are the defaults."""
    if request.method == "GET":
        ret = _ret(request, ret_id)
        with reading():
            return reply({**justify.page(ret), "links": law.links(ret.law), "pay_as": _pay_as(ret), "can": rights.of(request.user)})
    ret = _ret(request, ret_id, "PREPARE")
    given = _upload(request) if request.FILES.get("file") else None
    if fields.yes(request.data.get("save")):
        justify.save(ret, _lines(request.data), given, request.data.get("net") or None)
        return reply({"status": ret.status}, status=status.HTTP_201_CREATED)
    if given is None:
        raise BusinessRuleError("Choose the report.")
    try:
        said = justify.read(*given)
    except Unreadable as exc:
        raise BusinessRuleError(str(exc), code="unreadable") from exc
    with reading():
        words = law.of_year(ret.fy).words
        return reply({"lines": [{**x, "label": justify.label(x["kind"], words)} for x in justify.proposed(ret, said)], "net": said.net})


@api_view(["PATCH"])
def one_default(request, pk: int):
    """{note}: how it was settled. Empty: it is open again."""
    x = get_object_or_404(TdsDefault, pk=pk, ret__firm=rights.need(request, "PREPARE"))
    justify.settle(x, request.data.get("note") or "")
    return reply({"settled": x.settled})


# ---------------------------------------------------------------- the correction

@api_view(["POST", "DELETE"])
def correction(request, ret_id: int):
    """POST the consolidated file {password, go_on}: a correction of this return. DELETE: this correction is not wanted after all."""
    ret = _ret(request, ret_id, "PREPARE")
    if request.method == "DELETE":
        prev, said = base.discard(ret)
        return reply({"id": prev.pk, "said": said})
    name, raw = _upload(request)
    new = base.start(ret, name, raw, clock.today(), password=str(request.data.get("password") or ""), go_on=fields.yes(request.data.get("go_on")))
    return reply({"id": new.pk}, status=status.HTTP_201_CREATED)


@api_view(["GET", "POST"])
def changes(request, ret_id: int):
    """GET: side by side, what was filed and what it is now. POST {kind, key}: this one is again as it was filed; {differs_too}: older differences go along."""
    if request.method == "POST":
        ret = _ret(request, ret_id, "PREPARE")
        if "differs_too" in request.data:
            corrections.differs_too(ret, request.data["differs_too"])
        else:
            base.take_back(ret, str(request.data.get("kind") or ""), str(request.data.get("key") or ""))
        return reply({"ok": True})
    ret, full = _ret(request, ret_id), _whole(request)
    if full:
        audit_event(ret, "revealed", "PANs shown in full, on the changes of a correction")
    with reading():
        return reply(corrections.page(ret, full))
