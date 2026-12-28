"""What the screen "Changes" shows: for each record that is not as the department has it, what was filed and what it is now."""
from __future__ import annotations

from apps.core import clock
from apps.core.exceptions import BusinessRuleError

from .. import fields, reports, returns
from ..making import writer
from ..models import CORRECTION, DRAFT, TdsReturn
from ..rights import masked
from . import base, compare
from .file import base_of

DID = {"changed": "Corrected", "added": "Added", "removed": "Set to nil"}


def items_of(ret: TdsReturn) -> tuple[list[dict], compare.Compared | None]:
    """A filed correction says for good what it said on the day of filing; challans and payees go on changing."""
    if ret.locked:
        kept = TdsReturn.objects.filter(pk=ret.pk).values_list("as_filed", flat=True).first() or {}
        if "changes" in kept:
            return kept["changes"], None
    found = compare.of(ret)
    return found.items, found


def page(ret: TdsReturn, full: bool = False) -> dict:
    _correction(ret)
    b, (items, found), prev = base_of(ret), items_of(ret), ret.previous
    kinds = sorted({t for x in items for t in x["types"]})
    said = lambda x: {**x, "did_label": "Taken out" if x["kind"] == "salary" and x["did"] == "removed" else DID[x["did"]], "fields": [{**f, "was": masked(f["was"]), "now": masked(f["now"])} if f["pan"] and not full else f for f in x["fields"]]}
    return {"corrects": returns.called(prev), "corrects_id": prev.pk, "token_no": prev.token_no, "file": reports.file_json(b.file), "said": b.was.get("said", []), "limit": base.time_limit(ret, clock.today()),
            "types": [{"value": t, "label": compare.CALLED[t]} for t in kinds], "items": [said(x) for x in items], "before": [said(x) for x in found.before] if found else [], "differs_too": bool(ret.answers.get("differs_too")),
            "problems": found.problems if found else [], "notes": found.notes if found else [], "full": full, "locked": ret.locked, "can_change": not ret.locked and ret.status == DRAFT, "cannot": writer.why_not(ret)}


def _correction(ret: TdsReturn):
    if ret.kind != CORRECTION:
        raise BusinessRuleError("This return is not a correction.", status_code=409)


def differs_too(ret: TdsReturn, yes) -> TdsReturn:
    """What was different already when the correction began goes along with it, or it does not."""
    from .. import deductions
    _correction(ret)
    deductions.open_for_change(ret)
    ret.answers = {**ret.answers, "differs_too": fields.yes(yes)}
    ret.save()
    return ret
