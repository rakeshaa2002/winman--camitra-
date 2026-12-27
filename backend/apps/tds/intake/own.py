"""
Any other Excel or CSV: the user says once which of its columns is what, and that is kept for the client.

One row is one payment. The columns of its challan can stand in the same row: rows with the same challan then share it. A list of challans
alone can be brought in too.
"""
from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.gst.intake import sheets
from apps.imports.models import LedgerMap, StagedImport
from apps.imports.staging import Reading, Unreadable

from ..models import TdsReturn
from . import columns
from .columns import NO, Col
from .run import CHALLAN, ROW, Line, item_of

SAMPLE = 3
NOT_USED = "-"
OF_CHALLAN = "c."  # before the name of a column of the challan
KEY = ("bsr", "date", "serial_no")
MOST_HEADINGS = 80


def targets(ret: TdsReturn) -> list[tuple[str, str, Col]]:
    """(name, label, column) of everything a column of the file can be."""
    rows = [(c.key, c.label, c) for c in columns.for_deductions(ret) if c.key != NO]
    return rows + [(OF_CHALLAN + c.key, f"Challan: {c.label}", c) for c in columns.for_challans(ret) if c.key not in (NO, "id")]


def purpose_of(ret: TdsReturn) -> str:
    return f"TDS_{ret.purpose}"


def saved(ret: TdsReturn) -> LedgerMap | None:
    return LedgerMap.objects.filter(client=ret.tan.client_id, purpose=purpose_of(ret)).order_by("-version").first()


def look(ret: TdsReturn, found: dict[str, list[list[str]]], sheet: str = "", head: int = 0) -> dict:
    """The sheets, the row of the headings, and a proposal for each column. head counts from 1; 0: find it."""
    filled = {k: v for k, v in found.items() if any(any(r) for r in v)}
    if not filled:
        raise Unreadable("This workbook is empty.")
    known = {**{sheets.plain(c.label): OF_CHALLAN + c.key for c in columns.for_challans(ret) if c.key not in (NO, "id")}}
    for h, c in columns.by_heading(columns.for_deductions(ret)).items():
        if c.key != NO:
            known[h] = c.key
    held = saved(ret)
    before = {sheets.plain(e["column"]): e["to"] for e in held.entries} if held else {}
    good = lambda h: sheets.plain(h) in known or sheets.plain(h) in before
    if sheet not in filled:
        score = {k: max((sum(good(h) for h in r) for r in v[:sheets.LOOK_AT]), default=0) for k, v in filled.items()}
        sheet = max(score, key=score.get)
    rows = filled[sheet]
    if not head:
        at = sheets.find_headings(rows, good, 2)
        head = (at if at is not None else _likely(rows)) + 1
    if not 1 <= head <= len(rows):
        raise BusinessRuleError("There is no such row in this sheet.")
    names = sheets.headings(rows[head - 1])[:MOST_HEADINGS]
    allowed, out, taken = {t[0] for t in targets(ret)}, [], set()
    for i, h in enumerate(names):
        p = sheets.plain(h)
        to, how = (before[p], "saved") if p in before else (known[p], "suggested") if p in known else ("", "")
        if to != NOT_USED and (to not in allowed or to in taken):
            to, how = "", ""
        taken.add(to)
        out.append({"column": h, "to": to, "how": how, "sample": [r[i] for r in rows[head:head + SAMPLE] if i < len(r)]})
    return {"file": "own", "sheet": sheet, "sheets": list(filled), "head": head, "entries": out, "rows": sum(any(r) for r in rows[head:]), "version": held.version if held else 0}


def _likely(rows: list[list[str]]) -> int:
    """No heading is known: the first row that is about as wide as the table. A title above it stands in one or two cells."""
    wide = [sum(1 for c in r if c) for r in rows[:sheets.LOOK_AT]]
    return next(i for i, n in enumerate(wide) if n and n * 2 >= max(wide))


def check(ret: TdsReturn, entries: list[dict]):
    labels = {name: label for name, label, _ in targets(ret)}
    used: dict[str, str] = {}
    for e in entries:
        to = e.get("to") or ""
        if not to:
            raise BusinessRuleError(f"Say what the column \"{e.get('column')}\" is, or \"Not used\".", code="undecided")
        if to == NOT_USED:
            continue
        if to not in labels:
            raise BusinessRuleError(f"\"{e.get('column')}\": pick a meaning from the list.")
        if to in used:
            raise BusinessRuleError(f"\"{used[to]}\" and \"{e['column']}\" are both {labels[to]}. One of them only.")
        used[to] = e["column"]
    need = ("name", "amount", "paid_on") if "amount" in used else (OF_CHALLAN + "date", OF_CHALLAN + "tax")
    lacking = [labels[k] for k in need if k not in used]
    if lacking:
        raise BusinessRuleError(f"No column is {' or '.join(lacking)}. Without {'it' if len(lacking) == 1 else 'them'} the rows cannot be taken.", code="incomplete")


@transaction.atomic
def keep(imp: StagedImport, ret: TdsReturn, entries: list[dict]) -> LedgerMap:
    """As the client's mapping: the version there is, or the next one. Kept over quarters and years."""
    held = saved(ret)
    before = {sheets.plain(e["column"]): e for e in held.entries} if held else {}
    now = {sheets.plain(e["column"]): {"column": e["column"], "to": e["to"]} for e in entries}
    new, changed = [e["column"] for k, e in now.items() if k not in before], [e["column"] for k, e in now.items() if k in before and before[k]["to"] != e["to"]]
    if held and not new and not changed:
        return held
    said = "; ".join(x for x in (f"new: {', '.join(new)}" if new and held else "", f"changed: {', '.join(changed)}" if changed else "") if x) or "First version"
    return LedgerMap.objects.create(firm=imp.firm, client=ret.tan.client, purpose=purpose_of(ret), version=held.version + 1 if held else 1, entries=[*({**before, **now}).values()], change=said[:500])


def read(ret: TdsReturn, found: dict, layout: dict) -> Reading:
    title, head = layout["sheet"], layout["head"]
    rows, place = found[title], {e["to"]: i for i, e in enumerate(layout["entries"]) if e.get("to") not in ("", NOT_USED)}
    with_rows, lines = "amount" in place, []
    challans_: OrderedDict[tuple, Line] = OrderedDict()
    for n, r in enumerate(rows[head:], head + 1):
        cells = {k: r[i].strip() if i < len(r) else "" for k, i in place.items()}
        if not any(cells.values()) or _is_total(cells, with_rows):
            continue
        c = {k.removeprefix(OF_CHALLAN): v for k, v in cells.items() if k.startswith(OF_CHALLAN) and v}
        ref = _challan(challans_, c, cells, [title, n], with_rows) if c else ""
        if with_rows:
            row = {k: v for k, v in cells.items() if not k.startswith(OF_CHALLAN)}
            lines.append(Line(f"{ROW}{len(lines) + 1}", {**row, **({"challan": ref} if ref else {})}, [title, n]))
    for x in challans_.values():
        if "tax" not in x.cells:
            x.cells["tax"] = f"{Decimal(x.more.pop('sum')):.2f}"
            x.note("The tax of the challan is the sum of its rows in the file.", name="tax")
        x.more.pop("sum", None)
    if not lines and not challans_:
        raise Unreadable("There are no rows below the headings.")
    tables = [*([CHALLAN] if challans_ else []), *([ROW] if with_rows else [])]
    where = {title: {"head": head, "columns": {k: i for k, i in place.items() if not k.startswith(OF_CHALLAN)} | {k.removeprefix(OF_CHALLAN): i for k, i in place.items() if k.startswith(OF_CHALLAN)}}} if with_rows ^ bool(challans_) else {
        title: {"head": head, "columns": {k: i for k, i in place.items() if not k.startswith(OF_CHALLAN)}}}
    return Reading(items=[item_of(x) for x in [*challans_.values(), *lines]], facts={"layout": {**layout, "tables": tables, "columns": where}})


def _is_total(cells: dict, with_rows: bool) -> bool:
    """The line with the sums at the end of a list."""
    name = (cells.get("name") or "").strip().lower()
    return with_rows and (name in ("total", "grand total") or (not name and not cells.get("pan") and not cells.get("paid_on")))


def _challan(there: OrderedDict, c: dict, cells: dict, at: list, with_rows: bool) -> str:
    key = tuple((c.get(k) or "").lstrip("0") for k in KEY)
    first = there.get(key) if with_rows and any(key) else None
    if first is None:
        first = Line(f"{CHALLAN}{len(there) + 1}", {**c, "id": str(len(there) + 1)}, at, more={"sum": "0"})
        there[key if any(key) and with_rows else (at[1],)] = first
    try:
        first.more["sum"] = str(Decimal(first.more["sum"]) + (sheets.number(cells.get("tax")) or 0))
    except ValueError:
        pass  # said with the row
    return first.cells["id"]
