"""
The Invoice Management System over HTTP. Reading a page never changes anything, and nothing is answered unless the preparer
says so: the suggestions come with the page and are sent back like any other answer.
"""
from django.db import transaction
from django.http import HttpResponse
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError

from . import ims, ims_file, ims_issued, ims_screen
from .intake_views import WORKBOOK
from .models import GstImsDocument
from .recon_views import _at, _numbers
from .views import _day, reply

IN, OUT = GstImsDocument.IN, GstImsDocument.OUT


def _side(request) -> str:
    return OUT if request.query_params.get("side") == OUT else IN


def _shown(reg, period, side=IN, told=()):
    return reply(ims_screen.payload(reg, period, side, list(told)))


def _given(request) -> dict:
    found = request.data.get("reduce") or {}
    if not isinstance(found, dict):
        raise BusinessRuleError("'reduce' is {row: {igst, cgst, sgst, cess, remarks}}.")
    return found


def _left(of: dict) -> list[str]:
    """What could not be answered so, a sentence for each reason."""
    by: dict[str, list[str]] = {}
    for x in of["left"]:
        by.setdefault(x["why"], []).append(x["name"])
    return [f"Left as {'it was' if len(n) == 1 else 'they were'}: {', '.join(n[:8])}{f' and {len(n) - 8} more' if len(n) > 8 else ''}. {why}" for why, n in by.items()]


@api_view(["GET", "PATCH"])
def ims_page(request, reg_id):
    """?on=&side=IN|OUT. PATCH {changes: [{row, column: action|remarks, value}], reduce}: the documents received."""
    reg, period = _at(request, reg_id)
    if request.method == "GET":
        return _shown(reg, period, _side(request))
    changes = request.data.get("changes")
    if not isinstance(changes, list) or not all(isinstance(c, dict) and str(c.get("row")).isdigit() for c in changes):
        raise BusinessRuleError("'changes' is a list of {row, column, value}.")
    by, notes, told = {}, [], []
    for c in changes:
        if c.get("column") == "action":
            by.setdefault(ims_screen.action_of(c.get("value")), []).append(int(c["row"]))
        elif c.get("column") == "remarks":
            notes.append((int(c["row"]), c.get("value")))
        else:
            raise BusinessRuleError("Only the action and the remarks can be changed.")
    with transaction.atomic():
        for action, ids in by.items():
            told += _left(ims.act(reg, period, ids, action, _given(request)))
        for row, text in notes:
            ims.write_remark(reg, period, row, text)
    return _shown(reg, period, IN, told)


@api_view(["POST"])
def many(request, reg_id):
    """{rows, action, remarks?, reduce?}: one answer for all of these."""
    reg, period = _at(request, reg_id)
    rows, note = _numbers(request.data.get("rows")), request.data.get("remarks")
    if not rows:
        raise BusinessRuleError("No document is chosen.")
    done = ims.act(reg, period, rows, ims_screen.action_of(request.data.get("action")), _given(request), None if note is None else str(note))
    n = done["done"]
    return _shown(reg, period, IN, [f"{n} document{'s' if n != 1 else ''}: {ims.DONE[ims_screen.action_of(request.data.get('action'))].lower()}.", *_left(done)])


@api_view(["POST"])
def pending(request, reg_id):
    """What was left pending in the period before, after this one was begun."""
    reg, period = _at(request, reg_id)
    n = ims.bring_again(reg, period)
    return _shown(reg, period, IN, [f"{n} pending document{'s' if n != 1 else ''} brought over." if n else "There is nothing more to bring over."])


@api_view(["GET"])
def file(request, reg_id):
    """?what=SAVE|RESET: the answers for the portal."""
    reg, period = _at(request, reg_id)
    name, raw = ims_file.build(reg, period, str(request.query_params.get("what") or ims_file.SAVE))
    return HttpResponse(raw, content_type="application/json", headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})


@api_view(["POST"])
def sent(request, reg_id):
    """{day}: the file was uploaded, or the answers were typed on the portal."""
    reg, period = _at(request, reg_id)
    n = ims.sent(reg, period, _day(request.data.get("day"), "On the portal since"))
    return _shown(reg, period, IN, [f"{n} answer{'s are' if n != 1 else ' is'} recorded as on the portal. Let it compute GSTR-2B again now, and fetch GSTR-2B here."])


@api_view(["PATCH"])
def issued(request, reg_id):
    """{changes: [{row, column: action|acted_on|remarks|added_back_on, value}]}: what customers did. All of a row counts together."""
    reg, period = _at(request, reg_id)
    changes = request.data.get("changes")
    if not isinstance(changes, list) or not all(isinstance(c, dict) and c.get("column") in ("action", "acted_on", "remarks", "added_back_on") for c in changes):
        raise BusinessRuleError("'changes' is a list of {row, column, value}.")
    rows: dict[str, dict] = {}
    for c in changes:
        rows.setdefault(str(c.get("row") or ""), {})[c["column"]] = ims_screen.action_of(c.get("value")) if c["column"] == "action" else c.get("value")
    with transaction.atomic():
        for row, of in rows.items():
            ims_issued.answer(reg, period, row, of)
    return _shown(reg, period, OUT)


@api_view(["GET"])
def excel(request, reg_id):
    reg, period = _at(request, reg_id)
    name, raw = ims_screen.workbook(reg, period, _side(request))
    return HttpResponse(raw, content_type=WORKBOOK, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})


@api_view(["GET"])
def log(request, reg_id):
    reg, period = _at(request, reg_id)
    return reply(ims_screen.change_log(reg, period, _side(request)))
