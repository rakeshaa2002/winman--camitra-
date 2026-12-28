"""
The correction file: a first line for the file, and for each kind of correction a batch with its own header.

Which field a kind of correction says at all is in the layout, one letter for each field (facts.types): V a value, - none, H only when the
deductor changes with it, C only when the challan itself is changed. The values come from compare.py: what changed as it is now, everything else
exactly as the department has it.
"""
from __future__ import annotations

from decimal import Decimal

from apps.core import clock
from apps.core.exceptions import BusinessRuleError

from .. import returns
from ..making import writer
from ..models import CORRECTION, TdsBase, TdsReturn
from . import compare
from .compare import BH, C2, C3, C4, C5, C9, CD, FH, SD

ZERO = Decimal(0)
VALUE, NONE, WITH_HEAD, WITH_CHALLAN = "V", "-", "H", "C"


def base_of(ret: TdsReturn) -> TdsBase:
    base = TdsBase.objects.filter(ret=ret).first()
    if base is None:
        raise BusinessRuleError("This correction has no consolidated file behind it. Start it from the file of TRACES.", code="no_base", status_code=409)
    return base


def write(ret: TdsReturn, rows: list | None = None, held: list | None = None) -> writer.Made:
    regular = writer.regular(ret, rows, held)
    found = compare.of(ret, rows, held, regular)
    layout, base = writer.layout_of(ret, CORRECTION), base_of(ret).records
    made = writer.Made(layout, problems=found.problems, notes=[*regular.notes, *found.notes], changes=found)
    out = _Out(made, layout)
    out.add(FH, None, {"file_type": layout.facts["file_type"], "upload_type": "C", "made_on": f"{clock.today():%d%m%Y}", "sequence": "1", "uploader": "D", "tan": ret.tan.tan, "batches": str(len(found.batches)), "utility": writer.MADE_WITH,
                       "hash": base[FH].get("file_hash", "")}, ("file", None, ""))
    first, last = returns.regular(ret), ret.previous
    tokens = {"original_token": first.token_no if first else "", "previous_token": last.token_no if last else ""}
    for n, b in enumerate(found.batches, 1):
        challans_ = [v for kind, v, _ in b.records if kind == CD]
        paid = sum((Decimal(v.get("total") or 0) for v in challans_), ZERO)
        salaries = [v for kind, v, _ in b.records if kind == SD]
        head = {**base[BH], **b.head, **tokens, "batch": str(n), "correction_type": b.type, "updation": "0", "last_tan": ret.tan.tan, "tan": ret.tan.tan, "challans": str(len(challans_)), "deposit_total": f"{paid:.2f}", "salaries": str(len(salaries)),
                "salary_total": f"{sum((Decimal(v.get('gross') or 0) for v in salaries), ZERO):.2f}" if b.type == C4 else "", "seniors": "0", "unmatched": "", "ao_approval": base[BH].get("ao_approval") or "N"}
        out.add(BH, b.type, head, ("deductor", None, ""))
        for kind, v, place in b.records:
            out.add(kind, b.type, {**v, "batch": str(n)}, place)
    sent = {place[1] for b in found.batches if b.type in (C2, C3, C5, C9) for kind, _, place in b.records if kind == CD}
    left = [x for x in regular.totals["open"] if x["id"] in sent]
    made.totals = {**regular.totals, "open": left, "unused": sum((x["balance"] for x in left), ZERO), "types": [{"type": b.type, "label": compare.CALLED[b.type], "records": sum(1 for kind, *_ in b.records if kind in ("DD", SD)) or len(b.records)} for b in found.batches]}
    return made


class _Out:
    def __init__(self, made: writer.Made, layout):
        self.made, self.records, self.types = made, layout.records, layout.facts["types"]

    def add(self, record: str, kind: str | None, v: dict, place: tuple):
        fields = self.records[record]
        letters = self.types[kind].get(record, "") if kind else VALUE * len(fields)
        v = {**v, "line": str(len(self.made.lines) + 1), "record": record}
        says = {VALUE: True, NONE: False, WITH_HEAD: record == BH and v.get("updation") == "1", WITH_CHALLAN: v.get("updation") == "1"}
        letters = letters or VALUE * len(fields)
        self.made.lines.append("^".join("" if f[0] == "blank" or not says[letter] else v.get(f[0]) or "" for f, letter in zip(fields, letters, strict=True)))
        self.made.places.append(list(place))
