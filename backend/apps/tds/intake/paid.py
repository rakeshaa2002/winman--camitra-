"""
Challans from the bank: receipts as PDF, or a list of payments.

The list of a TAN has the challans of every form and year. Taken are those of a range one month wider than the quarter; every other one is
named with the reason why it is left out.
"""
from __future__ import annotations

import datetime as dt

from apps.core.exceptions import BusinessRuleError
from apps.gst.periods import month_start
from apps.imports.models import StagedImport
from apps.imports.staging import Reading, left_out

from .. import bank, deductions, fields, law
from ..models import TdsChallan, TdsReturn
from .columns import Words
from .run import CHALLAN, Line, item_of


def usual_range(ret: TdsReturn) -> tuple[dt.date, dt.date]:
    period = deductions.period_of(ret)
    return month_start(period.start, -1), month_start(period.end, 2) - dt.timedelta(days=1)


def range_of(imp: StagedImport, ret: TdsReturn) -> tuple[dt.date, dt.date]:
    said = (imp.layout or {}).get("range")
    if not said:
        return usual_range(ret)
    start, end = (fields.date(x, "The range", needed=True) for x in said)
    if end < start:
        raise BusinessRuleError("The range ends before it begins.")
    return start, end


def read(imp: StagedImport, ret: TdsReturn, name: str, raw: bytes) -> Reading:
    paid, whole = bank.read(name, raw)
    start, end = range_of(imp, ret)
    words, form = Words(ret), law.form_of_year(ret.purpose, ret.fy).number
    lines, left, seen = [], [], set()
    for x in paid:
        called = f"Challan {x.serial_no} of {x.date:%d-%m-%Y}" if x.date else f"Challan {x.serial_no}"
        figure = f"{x.total:.2f}" if x.total is not None else ""
        why = todo = ""
        if x.tan and x.tan != ret.tan.tan:
            why, todo = "SHAPE_MISMATCH", "It was paid for another TAN. Import it in a return of that TAN."
        elif x.fy and x.fy != ret.fy:
            why, todo = "SHAPE_MISMATCH", f"It was paid for {x.fy}, and this return is of {ret.fy}. Import it in a return of that year."
        elif x.date is None or not start <= x.date <= end:
            why, todo = "SHAPE_MISMATCH", f"It is outside {start:%d-%m-%Y} to {end:%d-%m-%Y}. Make the range wider if it belongs here."
        elif x.code and not words.codes.get(x.code):
            why, todo = "SHAPE_MISMATCH", f"It is for {x.code}, which is not used in Form {form}. Import it in the return of its form."
        elif x.says() and (x.bsr, x.date, x.serial_no) in seen:
            why, todo = "SHAPE_MISMATCH", "It is in the file twice. The first one is taken."
        if why:
            left.append(left_out(called, why, todo, figure))
            continue
        seen.add((x.bsr, x.date, x.serial_no))
        parts = {k: f"{v:.2f}" for k, v in x.parts.items() if v}
        line = Line(f"{CHALLAN}{len(lines) + 1}", {"id": "", "date": x.date.isoformat(), "code": words.codes.get(x.code, ""), "tax": "", **parts, "serial_no": x.serial_no, "bsr": x.bsr, "minor_head": x.minor_head}, [x.source or name, len(lines) + 1])
        if parts and sum(v for v in x.parts.values()) != (x.total if x.total is not None else sum(x.parts.values())):
            line.note(f"The parts do not add up to the total of {figure}. Look at the receipt.", "warning", "tax")
        elif not parts:
            line.cells["tax"] = figure
            line.note("The bank says only the total. It is put under tax: correct it if a part of it was interest or fee.", "warning", "tax")
        lines.append(line)
    facts = {"layout": {"tables": [CHALLAN], "range": [start.isoformat(), end.isoformat()], "file": "paid", "whole": whole, "left": left}}
    return Reading(items=[item_of(x) for x in lines], facts=facts)


def mark(imp: StagedImport, lines: list[Line], raw: bytes):
    """They come from the bank, so they agree with it: that is written on each."""
    ids = [x.record.pk for x in lines if x.record is not None and not x.errors and not x.skip]
    held = list(TdsChallan.objects.filter(pk__in=ids).prefetch_related("codes"))
    if held:
        paid, _ = bank.read(imp.original_name, raw)
        bank.put([r for r in bank.check(imp.tds_tan, held, [x for x in paid if not x.tan or x.tan == imp.tds_tan.tan], False)["rows"] if r["state"]])


__all__ = ["mark", "range_of", "read", "usual_range"]
