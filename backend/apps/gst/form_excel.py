"""
A form with fixed rows (the summary return, its credit and set-off, the annual forms) as an Excel workbook, and back.

The rows are always there, so nothing is staged: what comes back is shown first, figure by figure with the old one, and then
typed in as if by hand, in one step that can be undone. Only what can be typed is taken; a blank cell changes nothing.
"""
from __future__ import annotations

import datetime as dt
import io
from decimal import Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.imports.staging import Unreadable

from . import figures, forms, undo
from .intake import sheets
from .intake.workbook import MARK, _put
from .models import FORM_NAMES, GstReturn

HEAD = "#"  # in the hidden first column: the headings of a block; otherwise the row of the form
AT, SAID, FIRST = 2, 3, 4  # the columns: number of the table, what the row is, the first figure
NOTE = "Fill in the white cells and import this file in the same table. Grey: worked out, or it comes from the portal. A blank cell changes nothing; 0 enters a zero."


def _labels(block: dict) -> dict:
    """The heading of a column -> its name. The same heading twice (tax and credit side by side) gets a number."""
    names = [c["label"] for c in block["columns"]]
    return dict(zip(sheets.headings(names), (c["name"] for c in block["columns"]), strict=True))


def export(ret: GstReturn, key: str, data: bool = True) -> tuple[str, bytes]:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, PatternFill
    _, blocks = figures.form(ret, key)
    title = forms.label(ret.form, key, ret.period)
    book = Workbook()
    sheet = book.active
    sheet.title = key
    _put(sheet, 1, AT, f"{FORM_NAMES[ret.form]} {ret.period.label}, {ret.registration.gstin}: {title}", bold=True)
    _put(sheet, 2, AT, NOTE)
    grey, blue = PatternFill("solid", fgColor="FFEDEDED"), PatternFill("solid", fgColor="FFE8EEF4")
    n = 3
    for i, block in enumerate(blocks):
        n += 1
        _put(sheet, n, 1, f"{HEAD}{i}")
        for at, text in ((AT, block.get("ref_label") or "Table"), (SAID, block["title"] or "Particulars"), *enumerate(_labels(block), FIRST)):
            cell = _put(sheet, n, at, text, bold=True)
            cell.fill, cell.alignment = blue, Alignment(wrap_text=True, vertical="top")
        for row in block["rows"]:
            n += 1
            _put(sheet, n, 1, row["key"])
            _put(sheet, n, AT, row.get("ref") or "")
            _put(sheet, n, SAID, row["label"]).alignment = Alignment(wrap_text=True, vertical="top")
            for at, c in enumerate(block["columns"], FIRST):
                held = row.get("cells", {}).get(c["name"])
                cell = _put(sheet, n, at, float(held["value"]) if data and held and held["value"] is not None else None)
                cell.number_format = "#,##0.00"
                if not held or not held["editable"]:
                    cell.fill = grey
        n += 1
    sheet.column_dimensions["A"].hidden = True
    sheet.column_dimensions["B"].width, sheet.column_dimensions["C"].width = 14, 64
    for at in range(FIRST, FIRST + max((len(b["columns"]) for b in blocks), default=0)):
        sheet.column_dimensions[sheets.letters(at - 1)].width = 17
    mark = book.create_sheet(MARK)
    for name, value in (("Form", ret.form), ("GSTIN", ret.registration.gstin), ("From", ret.period_start.isoformat()), ("To", ret.period_end.isoformat()), ("Table", key)):
        mark.append([name, value])
    mark.sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    return f"{FORM_NAMES[ret.form]} {ret.registration.gstin} {ret.period.label} - {title[:60]}{'' if data else ' - format'}.xlsx".replace("/", "-"), out.getvalue()


def _refuse_another(ret: GstReturn, key: str, about: dict):
    """A file of another client or month has the same rows: it would go in without anybody noticing."""
    if not about.get("Table"):
        raise BusinessRuleError("This is not a workbook of this table. Make one with the button Excel, fill it in and import that.", code="no_such_sheet")
    said = lambda day: f"{dt.date.fromisoformat(day):%d-%m-%Y}"  # noqa: E731
    if about.get("GSTIN") != ret.registration.gstin:
        raise BusinessRuleError(f"This workbook was made for {about.get('GSTIN')}, not for {ret.registration.gstin}.", code="other_gstin")
    if (about.get("Form"), about.get("Table")) != (ret.form, key):
        raise BusinessRuleError(f"This workbook is of another table ({FORM_NAMES.get(about.get('Form'), about.get('Form'))}).", code="other_table")
    if (about.get("From"), about.get("To")) != (ret.period_start.isoformat(), ret.period_end.isoformat()):
        raise BusinessRuleError(f"This workbook was made for {said(about['From'])} to {said(about['To'])}, not for {ret.period.label}.", code="other_period")


def _same(old, new: Decimal) -> bool:
    return new == (Decimal(old) if old is not None else Decimal(0))


def read(ret: GstReturn, key: str, name: str, raw: bytes) -> dict:
    """{changes: [{key, row, column, old, new}], left: how many other figures cannot be typed}"""
    try:
        book = sheets.read_sheets(name, raw)
    except Unreadable as exc:
        raise BusinessRuleError(str(exc), code="unreadable") from exc
    _refuse_another(ret, key, {r[0]: r[1] for r in book.get(MARK, []) if len(r) > 1})
    _, blocks = figures.form(ret, key)
    changes, left, block, of = [], 0, None, {}
    for row in next(rows for title, rows in book.items() if title != MARK):
        first = row[0] if row else ""
        if first.startswith(HEAD) and first[1:].isdigit() and int(first[1:]) < len(blocks):
            block, names = blocks[int(first[1:])], _labels(blocks[int(first[1:])])
            of = {i: names[text] for i, text in enumerate(row) if i >= FIRST - 1 and text in names}
            continue
        line = next((r for r in block["rows"] if r["key"] == first), None) if block and first else None
        for i, column in of.items() if line else ():
            cell, text = line.get("cells", {}).get(column), row[i] if i < len(row) else ""
            said = f"{line['label']}, {next(c['label'] for c in block['columns'] if c['name'] == column)}"
            try:
                new = sheets.number(text)
            except ValueError as exc:
                raise BusinessRuleError(f"{said}: {exc}.", code="number") from None
            if new is None or cell is None or _same(cell["value"], new):
                continue
            if cell["editable"]:
                changes.append({"key": cell["key"], "row": line["label"], "column": said.rsplit(", ", 1)[1], "old": cell["value"], "new": f"{new:f}"})
            else:
                left += 1
    return {"changes": changes, "left": left}


@transaction.atomic
def take_in(ret: GstReturn, key: str, name: str, raw: bytes) -> dict:
    ret.hold_open()
    found = read(ret, key, name, raw)
    n = len(found["changes"])
    with undo.step(ret, key, f"Excel: {n} figure{'' if n == 1 else 's'}", figures=True):
        for change in found["changes"]:
            sheet, _ = figures.form(ret, key)  # one figure can decide what the next one may be
            figures.put(sheet, change["key"], change["new"])
    return found
