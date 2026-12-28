"""Certificates over HTTP: the page of a return, taking files in, signing, sending, and the list of the firm."""
from __future__ import annotations

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.core.paper_pdf import CONTENT as PDF
from apps.gst.reading import reading
from apps.gst.views import reply
from apps.imports.staging import PasswordNeeded

from .. import demo, fields, law, reports, rights
from ..check_views import _sent
from ..models import NEW_LAW, QUARTERLY
from ..views import _ret
from . import firm as firm_list
from . import sending, service
from .service import MOST_BYTES, MOST_FILES, Quarter


def _ids(value) -> list:
    return [x for x in value.split(",") if x] if isinstance(value, str) else list(value or [])


def _payee(value) -> int:
    if not str(value or "").isdecimal():
        raise BusinessRuleError("Choose the payee.")
    return int(value)


@api_view(["GET", "POST"])
def of_return(request, ret_id: int):
    """GET: the page. POST files, password: what is in them and whose they are; with save=1 they are filed, and with doubts=1 the doubtful ones too."""
    if request.method == "GET":
        ret = _ret(request, ret_id)
        with reading():
            q = Quarter(ret)
            return reply({**service.page(q), "mail": sending.mail_is_set_up(), "mail_why": "" if sending.mail_is_set_up() else sending.NO_MAIL, "can": rights.of(request.user)})
    ret, given = _ret(request, ret_id, "PREPARE"), request.FILES.getlist("files") or request.FILES.getlist("file")
    if not given:
        raise BusinessRuleError("Choose the certificates.")
    if len(given) > MOST_FILES or sum(f.size for f in given) > MOST_BYTES:
        raise BusinessRuleError(f"At most {MOST_FILES} files, together not more than {MOST_BYTES // 1024 // 1024} MB. Take them in in parts.")
    q, save = Quarter(ret), fields.yes(request.data.get("save"))
    files, password = [(f.name[-200:], f.read()) for f in given], str(request.data.get("password") or "")
    try:
        found = service.take(q, files, password, fields.yes(request.data.get("doubts"))) if save else service.look(q, files, password)
    except PasswordNeeded:
        raise BusinessRuleError("This ZIP has a password. Type it. TRACES says on its page how it is made up.", code="password", status_code=409) from None
    got = {x.line.person.pk for x in found if x.line and x.action in (service.NEW, service.AGAIN, service.SAME, service.DOUBT)}
    missing = [x.person.name for x in q.lines if x.person.pk not in got and not (x.cert and x.cert.file_id) and x.state != service.NO_PAN]
    count = {a: sum(1 for x in found if x.action == a) for a in (service.NEW, service.AGAIN, service.SAME, service.DOUBT, service.NOBODY, service.BAD)}
    return reply({"files": [x.as_json() for x in found], "count": count, "missing": missing, "saved": save}, status=status.HTTP_201_CREATED if save else status.HTTP_200_OK)


@api_view(["GET"])
def to_sign(request, ret_id: int):
    """The ZIP with what is still to be signed. ?ids=1,2: only these payees."""
    ret = _ret(request, ret_id, "PREPARE")
    rights.need(request, "PAN")
    raw, n, _ = service.to_sign(Quarter(ret), _ids(request.query_params.get("ids")))
    audit_event(ret, "downloaded", f"{n} certificates to be signed")
    return _sent(demo.called(f"Form {service.form_of(ret)} to sign, {ret.fy} Q{ret.quarter}.zip", ret.tan.demo), "application/zip", raw)


@api_view(["GET", "DELETE"])
def one(request, ret_id: int, payee_id: int):
    """GET: the draft of Part B with the statement of perquisites. DELETE: takes a certificate out again that was filed wrongly."""
    if request.method == "DELETE":
        service.remove(Quarter(_ret(request, ret_id, "PREPARE")), payee_id)
        return reply({})
    ret = _ret(request, ret_id)
    rights.need(request, "PAN")
    q = Quarter(ret)
    line = q.find(payee_id)
    if q.own is None:
        raise BusinessRuleError("This certificate comes from TRACES only. No part of it is made here.", status_code=404)
    raw = q.own.made(payee_id, line.tax, draft=True)
    audit_event(ret, "downloaded", f"Draft of Part B: {line.person.name}")
    return _sent(service.called(q, line.person, "Part B, draft"), PDF, raw)


@api_view(["POST"])
def the_list(request, ret_id: int):
    """{ids}: who would get what, to be confirmed before anything is sent."""
    ret = _ret(request, ret_id, "SEND")
    with reading():
        return reply(sending.listed(Quarter(ret), _ids(request.data.get("ids"))))


@transaction.non_atomic_requests
@api_view(["POST"])
def send(request, ret_id: int):
    """{payee, mark}: sends this one certificate. The mark comes with the confirmed list and fits only what was shown there."""
    ret = _ret(request, ret_id, "SEND")
    done = sending.send_one(ret, _payee(request.data.get("payee")), str(request.data.get("mark") or ""))
    return reply({"state": done.state, "error": done.error, "to": done.to})


@api_view(["POST"])
def given(request, ret_id: int):
    """{ids, how, on}: given in another way. {undo: payee}: that was a mistake."""
    ret = _ret(request, ret_id, "SEND")
    q = Quarter(ret)
    if request.data.get("undo"):
        sending.not_given(q, _payee(request.data["undo"]))
        return reply({})
    return reply({"given": sending.by_hand(q, _ids(request.data.get("ids")), request.data.get("how"), request.data.get("on"))})


@api_view(["GET"])
def of_firm(request):
    """?fy=&purpose=&quarter=&show=&search=, ?as=xlsx or pdf: the file."""
    firm, asked = rights.need(request), request.query_params
    with reading():
        if asked.get("as"):
            return _sent(*reports.as_file(firm_list.paper(firm, asked), asked["as"]))
        return reply({**firm_list.overview(firm, asked), "years": firm_list.years(firm), "forms": [{"value": p, "label": " / ".join(dict.fromkeys(f.certificate for f in law.forms() if f.purpose == p))} for p, _ in QUARTERLY],
                      "shows": [{"value": k, "label": v} for k, v in firm_list.SHOWN_AS], "shown": firm_list.SHOWN, "links": law.links(NEW_LAW), "can": rights.of(request.user)})
