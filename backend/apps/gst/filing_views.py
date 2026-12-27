"""
The way of a return to the portal over HTTP: its steps, what is kept of them, amendments, and payments.

Nothing here runs inside one transaction for the whole call: a step that talks to the portal must leave its request and
the log of the login's use behind even if it fails, and a failed validation must leave its record behind. Each step
is one transaction of its own (lifecycle.py).
"""
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.views import require_firm

from . import amend, grid, kept, lifecycle, pay, undo
from .models import GstChallan, GstKeptFile
from .reading import reading
from .views import _day, _outcome, _reg, _ret, reply, request_json

WORKBOOK = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_FILE = 32 * 1024 * 1024


def _file(request, needed=False) -> tuple[bytes | None, str]:
    given = request.FILES.get("file")
    if given is None:
        if needed:
            raise BusinessRuleError("Attach the file.")
        return None, ""
    if given.size > MAX_FILE:
        raise BusinessRuleError("This file is too large.")
    return given.read(), given.name or ""


def _yes(value) -> bool:
    return value is True or str(value).lower() in ("true", "yes", "1", "on")


@api_view(["GET"])
def filing(request, ret_id):
    """Where the return stands, its steps, every upload with its attempts, and everything that is kept with it."""
    with reading():
        return reply(lifecycle.status(_ret(request, ret_id), request.user))


@transaction.non_atomic_requests
@api_view(["POST"])
def step(request, ret_id, step):
    """One step of the return: validate, upload, answer (what the portal said, by hand), summary, ready, back, setoff,
    undo-setoff, file, copy, capture, reset. Answers with what the step did and where the return stands now."""
    ret, d, user = _ret(request, ret_id), request.data, request.user
    done: dict = {}
    if step == "validate":
        done = lifecycle.validate_now(ret, user)
    elif step == "upload":
        got = lifecycle.upload(ret, user, _yes(d.get("understood")))
        if "waiting" in got or "done" in got:
            return _outcome(got)
        done = {"request": request_json(got["request"]), "file": kept.head(got["file"])} if "request" in got else got
    elif step == "answer":
        req = lifecycle.upload_of(ret)
        if req is None:
            raise BusinessRuleError("Nothing was uploaded yet.")
        raw, name = _file(request)
        done = {"request": request_json(lifecycle.entered_by_hand(req, user, {"reference": d.get("reference"), "status": d.get("status"), "report_asked": _yes(d.get("report_asked")), "nothing_taken": _yes(d.get("nothing_taken"))}, raw, name))}
    elif step == "summary":
        done = {"kept": lifecycle.make_summary(ret, user).id}
    elif step == "ready":
        lifecycle.mark_ready(ret, user, str(d.get("note") or ""))
    elif step == "back":
        lifecycle.send_back(ret, user, str(d.get("note") or ""))
    elif step == "setoff":
        lifecycle.set_off(ret, user, {"understood": _yes(d.get("understood")), "reference": d.get("reference")})
    elif step == "undo-setoff":
        lifecycle.undo_set_off(ret, user, str(d.get("reason") or ""))
    elif step == "file":
        lifecycle.file(ret, user, _day(d.get("filed_on"), "Filed on"), str(d.get("arn") or ""), _yes(d.get("understood")))
    elif step == "copy":
        raw, name = _file(request, needed=True)
        done = lifecycle.keep_copy(ret, user, raw, name, str(d.get("arn") or ""))
    elif step == "capture":
        raw, name = _file(request)
        done = {"kept": lifecycle.capture(ret, user, raw, name).id}
    elif step == "reset":
        done = lifecycle.reset(ret, user, {"understood": _yes(d.get("understood")), "done_on_portal": _yes(d.get("done_on_portal")), "keep": d.get("keep")})
    else:
        raise BusinessRuleError(f"'{step}' is not a step of a return.", status_code=404)
    ret.refresh_from_db()
    return reply({"done": done, "filing": lifecycle.status(ret, user)})


# ---------------------------------------------------------------- what is kept

def _kept(request, pk) -> GstKeptFile:
    return get_object_or_404(GstKeptFile.objects.select_related("registration", "ret", "created_by"), pk=pk, firm=require_firm(request))


@api_view(["GET", "POST"])
def kept_file(request, kept_id):
    """A record as a table. POST: it was shown to somebody (it is opened by itself only once)."""
    k = _kept(request, kept_id)
    if request.method == "POST":
        kept.seen(k)
    return reply(kept.as_json(k))


@api_view(["GET"])
def kept_excel(request, kept_id):
    name, raw = kept.workbook(_kept(request, kept_id))
    return HttpResponse(raw, content_type=WORKBOOK, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})


@api_view(["GET"])
def kept_original(request, kept_id):
    """The file itself: what was made for the portal, the error report as it came, the filed return."""
    name, kind, raw = kept.original(_kept(request, kept_id))
    return HttpResponse(raw, content_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition", "X-Content-Type-Options": "nosniff"})


# ---------------------------------------------------------------- rows: several at once, and amendments

@api_view(["POST"])
def delete_rows(request, ret_id, key):
    """{grid, rows: [ids]}: one confirmation for the set. What is only here is deleted and recorded; what the portal has is marked."""
    ret = _ret(request, ret_id)
    month = grid.month_of(ret, request.query_params.get("month"))
    asked = request.data.get("rows") or []
    with undo.step(ret, key, f"{len(asked)} rows deleted" if len(asked) > 1 else "Row deleted"):
        done = grid.take_away_many(ret, key, str(request.data.get("grid") or ""), asked)
    return reply({**grid.payload(ret, key, month), "steps": undo.standing(ret, key, request.user), "done": done})


@api_view(["GET"])
def originals(request, ret_id):
    """?table=&schedule=&q=: what was filed in earlier periods and can be amended in this return, and what cannot, with the
    reason."""
    q = request.query_params
    return reply(amend.candidates(_ret(request, ret_id), str(q.get("table") or ""), str(q.get("q") or ""), str(q.get("schedule") or "")))


@api_view(["POST"])
def amendment(request, ret_id):
    """{table, original: {...}}: a new amendment with every rate of the original. {from_table, to_table, ...}: a document
    filed in the wrong table, out of one and into the other in one go."""
    from . import entries
    ret, d = _ret(request, ret_id), request.data
    if d.get("from_table"):
        return reply(amend.correct(ret, d), status=status.HTTP_201_CREATED)
    ret.hold_open()
    row, warnings = amend.begin(ret, str(d.get("table") or ""), d.get("original") or {})
    return reply({"table": row.TABLE, "id": row.pk, "name": entries.said_key(row), "rates": len(row.all_lines()), "warnings": warnings}, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- payments

@api_view(["GET", "POST"])
def challans(request, reg_id):
    """?ret=: of one return. POST {draft: true, ret | on}: what a challan would be for; POST {kind, ...}: makes it."""
    reg = _reg(request, reg_id)
    if request.method == "POST":
        if request.data.get("draft"):
            return reply(pay.draft(reg, request.data))
        return reply(pay.as_json(pay.make(reg, request.user, request.data)), status=status.HTTP_201_CREATED)
    ret = _ret(request, request.query_params["ret"]) if request.query_params.get("ret") else None
    return reply(pay.listing(reg, ret))


@api_view(["GET", "POST", "DELETE"])
def challan(request, challan_id):
    """POST {cpin, bsr_code, paid_on, serial_no, paid_amount, reference}: as the portal returned it. DELETE: one not paid."""
    c = get_object_or_404(GstChallan.objects.select_related("registration", "ret", "payment", "created_by"), pk=challan_id, firm=require_firm(request))
    if request.method == "DELETE":
        pay.remove(c)
        return reply(status=status.HTTP_204_NO_CONTENT)
    if request.method == "POST":
        c = pay.paid(c, request.data)
    return reply(pay.as_json(c))
