"""
"What changed": the correction on paper for the client. For each difference what was filed, and what the correction says.
"""
from __future__ import annotations

from apps.gst.paper import TEXT, Paper, Table

from .. import law, returns
from ..models import CORRECTION, TdsReturn
from ..rights import masked
from ..making import writer
from .compare import CALLED
from .page import DID, items_of

KINDS = (("deductor", "Deductor and responsible person"), ("challan", "Challans"), ("payment", "Payments"), ("salary", "Yearly salaries"))


def changes(ret: TdsReturn, full: bool = False) -> Paper:
    from ..reports import head
    title, sub = head(ret, f"What changed, {returns.called(ret)}")
    first = returns.regular(ret)
    sub.append(f"It corrects the statement with token number {ret.previous.token_no or 'not known'}" + (f"; the regular return has {first.token_no}" if first and first.pk != ret.previous_id else "") + ".")
    all_items = items_of(ret)[0] if ret.kind == CORRECTION and not writer.why_not(ret) else []
    number = str if full else masked
    tables = []
    for kind, name in KINDS:
        items = [x for x in all_items if x["kind"] == kind]
        if not items:
            continue
        t = Table(name, [("Which", TEXT), ("What", TEXT), ("Field", TEXT), ("Filed", TEXT), ("Corrected", TEXT), ("Type", TEXT)])
        for x in items:
            for n, f in enumerate(x["fields"] or [{"label": "", "was": "", "now": "", "pan": False}]):
                show = number if f["pan"] else str
                t.add(x["where"] if not n else "", DID[x["did"]] if not n and not (x["kind"] == "salary" and x["did"] == "removed") else "Taken out" if not n else "", f["label"], show(f["was"]), show(f["now"]), ", ".join(x["types"]) if not n else "")
        tables.append(t)
    kinds = sorted({k for x in all_items for k in x["types"]})
    notes = [f"{k}: {CALLED[k]}." for k in kinds] if kinds else ["Nothing is different from the filed return."]
    form = law.form_of_year(ret.purpose, ret.fy).number
    notes.append(f"A correction replaces only what is listed here. Everything else in Form {form} stays as it was filed.")
    return Paper(title, sub, tables, notes, mark="" if ret.locked and ret.kind == CORRECTION else "DRAFT")
