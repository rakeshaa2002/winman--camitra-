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

from . import annual, figures, forms, pasting, settings, undo
from .intake import sheets, workbook
from .intake.workbook import MARK, _put
from .models import FORM_NAMES, GstReturn

INDEX, CLICK, WHOLE, OF = "Index", "Click Here", "*", "Sheet "  # a workbook of the whole return: its first sheet, the links there, and how it is marked
ROWS = "Rows "  # in the same place: a sheet of a table to which rows are added
SHEETS = {"GSTR3B": {"OUT": "Outward and RC inward", "IST": "Inter-state details", "ITC": "ITC", "EXI": "Exempt inward", "SET": "Set off"}, "CMP08": {"CMP": "CMP-08"},
          "GSTR9": {"B2C": "B2C", "B2B": "B2B", "EXP": "Exports", "SEZ": "SEZ", "DE": "Deemed Exports", "ADV": "Advances", "RCM": "Inward reverse charge", "ECO": "E-commerce operator", "NON": "Outward - not taxable", "ITC": "ITC", "TAX": "Tax payment",
                    "DEM": "Demands and Refunds", "OTH": "Other supplies", "HSN": "HSN outward", "HSNI": "HSN inward"},
          "GSTR9C": {"TURN": "Total Turnover", "TAXT": "Taxable Turnover", "LIAB": "Tax liability", "ITCR": "ITC", "EXPN": "Expenditure-wise ITC", "PAY1": "Payable - turnover and tax", "PAY2": "Payable - ITC", "ADDL": "Additional Liability", "LATE": "Late fee"}}
HEAD = "#"  # in the hidden first column: the headings of a block; otherwise the row of the form
AT, SAID, FIRST = 2, 3, 4  # the columns: number of the table, what the row is, the first figure
NOTE = "Fill in the white cells and import this file in the same table. Grey: worked out, or it comes from the portal. A blank cell changes nothing; 0 enters a zero."


def _labels(block: dict) -> dict:
    """The heading of a column -> its name. The same heading twice (tax and credit side by side) gets a number."""
    names = [c["label"] for c in block["columns"]]
    return dict(zip(sheets.headings(names), (c["name"] for c in block["columns"]), strict=True))


def keys_of(ret: GstReturn) -> list[str]:
    """The tables of a return that have fixed rows, in the order of the screen."""
    if ret.form in annual.FORMS:
        return [s.key for s in annual.schedules(ret.form, ret.period_start) if s.kind == "FORM"]
    added = {s.key for s, _ in rows_of(ret)}
    return [k for k, _, _ in forms.fixed_of(ret.form, ret.period) if k not in added]


def rows_of(ret: GstReturn) -> list[tuple]:
    """[(schedule, table)] of the same return to which rows are added."""
    return [(s, g) for s in forms.of_period(ret.form, ret.period) for g in s.grids]


def _order(ret: GstReturn) -> list[str]:
    """Every table, in the order of the screen."""
    if ret.form in annual.FORMS:
        return [s.key for s in annual.schedules(ret.form, ret.period_start)]
    return [k for k, _, _ in forms.fixed_of(ret.form, ret.period)]


def export(ret: GstReturn, key: str = "", data: bool = True) -> tuple[str, bytes]:
    """One table, or (key blank) every table of the return on a sheet of its own, with an index in front."""
    from openpyxl import Workbook
    book, keys = Workbook(), [key] if key else keys_of(ret)
    if not keys:
        raise BusinessRuleError(f"{FORM_NAMES[ret.form]} has no table with fixed rows.", status_code=404)
    first = book.active
    names = {k: key or SHEETS[ret.form][k] for k in keys}
    added = {} if key else {s.key: (s, g) for s, g in rows_of(ret)}
    if key:
        first.title = key
        _sheet(first, ret, key, data)
    else:
        first.title = INDEX
        _put(first, 1, 1, f"{FORM_NAMES[ret.form]} for {ret.period.label}, {ret.registration.gstin}, {ret.registration.client.name}", bold=True)
        _put(first, 2, 1, NOTE)
        held, lists = settings.shown(ret.firm_id, ret.registration.client_id, ret), workbook._Lists(ret)
        for at, k in enumerate((k for k in _order(ret) if k in names or k in added), 4):
            title = SHEETS[ret.form][k]
            _put(first, at, 1, annual.said(forms.label(ret.form, k, ret.period), ret.period.financial_year))
            cell = _put(first, at, 2, CLICK)
            cell.hyperlink, cell.style = f"#'{title}'!A1", "Hyperlink"
            if k in added:
                workbook._sheet(book.create_sheet(title), ret, *added[k], held, lists, data)
            else:
                _sheet(book.create_sheet(title), ret, k, data)
        first.column_dimensions["A"].width, first.column_dimensions["B"].width = 80, 14
        workbook.put_help(book.create_sheet(workbook.HELP), (NOTE, "The index has a link to each sheet. Keep the names of the sheets and the headings.", "Where rows are added (one for each State, one for each HSN): the rows of the file take the place of those that were typed in."))
        if added:
            lists.write(book.create_sheet(workbook.LISTS))
            book[workbook.LISTS].sheet_state = "hidden"
    mark = book.create_sheet(MARK)
    for name, value in (("Form", ret.form), ("GSTIN", ret.registration.gstin), ("From", ret.period_start.isoformat()), ("To", ret.period_end.isoformat()), ("Table", key or WHOLE)):
        mark.append([name, value])
    for k in keys:
        mark.append([f"{OF}{names[k]}", k])
    for k in added:
        mark.append([f"{ROWS}{SHEETS[ret.form][k]}", k])
    mark.sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    what = forms.label(ret.form, key, ret.period)[:60] if key else "all tables"
    return f"{FORM_NAMES[ret.form]} {ret.registration.gstin} {ret.period.label} - {what}{'' if data else ' - format'}.xlsx".replace("/", "-"), out.getvalue()


def _sheet(sheet, ret: GstReturn, key: str, data: bool):
    from openpyxl.styles import Alignment, PatternFill
    _, blocks = figures.form(ret, key)
    title = forms.label(ret.form, key, ret.period)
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


def _refuse_another(ret: GstReturn, key: str, about: dict):
    """A file of another client or month has the same rows: it would go in without anybody noticing."""
    if not about.get("Table"):
        raise BusinessRuleError("This is not a workbook of this table. Make one with the button Excel, fill it in and import that.", code="no_such_sheet")
    said = lambda day: f"{dt.date.fromisoformat(day):%d-%m-%Y}"  # noqa: E731
    if about.get("GSTIN") != ret.registration.gstin:
        raise BusinessRuleError(f"This workbook was made for {about.get('GSTIN')}, not for {ret.registration.gstin}.", code="other_gstin")
    if (about.get("Form"), about.get("Table")) != (ret.form, key or WHOLE):
        raise BusinessRuleError(f"This workbook is of another table ({FORM_NAMES.get(about.get('Form'), about.get('Form'))}).", code="other_table")
    if (about.get("From"), about.get("To")) != (ret.period_start.isoformat(), ret.period_end.isoformat()):
        raise BusinessRuleError(f"This workbook was made for {said(about['From'])} to {said(about['To'])}, not for {ret.period.label}.", code="other_period")


def _same(old, new: Decimal) -> bool:
    return new == (Decimal(old) if old is not None else Decimal(0))


def read(ret: GstReturn, key: str, name: str, raw: bytes) -> dict:
    """{changes: [{table, key, row, column, old, new}], left: how many other figures cannot be typed}. key blank: all tables."""
    try:
        book = sheets.read_sheets(name, raw)
    except Unreadable as exc:
        raise BusinessRuleError(str(exc), code="unreadable") from exc
    about = {r[0]: r[1] for r in book.get(MARK, []) if len(r) > 1}
    _refuse_another(ret, key, about)
    if key:
        return _changes(ret, key, next(rows for title, rows in book.items() if title != MARK))
    out, known, added = {"changes": [], "left": 0, "rows": []}, keys_of(ret), {s.key: (s, g) for s, g in rows_of(ret)}
    for title, rows in book.items():
        of = about.get(f"{OF}{title}")
        if of in known:
            found = _changes(ret, of, rows)
            out["changes"] += [{**c, "row": f"{title}: {c['row']}"} for c in found["changes"]]
            out["left"] += found["left"]
        of = about.get(f"{ROWS}{title}")
        if of in added:
            columns, lines = _added(ret, *added[of], rows)
            if lines is not None:
                out["rows"].append({"table": of, "grid": added[of][1].key, "label": title, "columns": columns, "lines": lines})
    return out


def _added(ret, sched, g, rows) -> tuple[list[str], list | None]:
    """(names of the columns, the rows to take); None: they are the rows that are there."""
    shown = workbook._columns(ret, sched, g, settings.shown(ret.firm_id, ret.registration.client_id, ret))
    names = {sheets.plain(c.label): c.name for c in shown}
    at = sheets.find_headings(rows, names.__contains__)
    if at is None:
        return [], None
    columns = [names.get(sheets.plain(h), "") for h in sheets.headings(rows[at])]
    texts = pasting._Texts(ret)
    of = {c.name: c for c in shown}

    def kept(row):
        """The values of a row, whatever way they are written; None where a text is not understood."""
        out = {}
        for name, text in zip(columns, row, strict=False):
            if name and text:
                try:
                    out[name] = str(texts.value(g, of[name], text))
                    out[name] = pasting.said(Decimal(out[name])) if of[name].kind in workbook.AMOUNTS and out[name] else out[name]
                except ValueError:
                    return None
        return {k: v for k, v in out.items() if v not in ("", "0", "no")}

    lines = [[row[i] if i < len(row) else "" for i in range(len(columns))] for row in rows[at + 1:] if any(row)]
    there = [{c.name: pasting.said(v) for c in shown if (v := values.get(c.name)) not in (None, "") and pasting.said(v) not in ("", "0", "no")} for values in workbook._rows(ret, g, shown)]
    found = [kept(x) for x in lines]
    if found == there:
        return columns, None
    given = [{c.name: pasting.said(r.get(c.name)) for c in shown if pasting.said(r.get(c.name)) not in ("", "0", "no")} for r in figures.states_of(ret) if r["row"] is None] if g.table == "IST" else []
    return columns, [x for x, v in zip(lines, found, strict=True) if v is None or v not in given]


def _changes(ret: GstReturn, key: str, rows) -> dict:
    _, blocks = figures.form(ret, key)
    changes, left, block, of = [], 0, None, {}
    for row in rows:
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
                changes.append({"table": key, "key": cell["key"], "row": line["label"], "column": said.rsplit(", ", 1)[1], "old": cell["value"], "new": f"{new:f}"})
            else:
                left += 1
    return {"changes": changes, "left": left}


@transaction.atomic
def take_in(ret: GstReturn, key: str, name: str, raw: bytes) -> dict:
    ret.hold_open()
    found = read(ret, key, name, raw)
    for table in dict.fromkeys(c["table"] for c in found["changes"]):
        mine = [c for c in found["changes"] if c["table"] == table]
        with undo.step(ret, table, f"Excel: {len(mine)} figure{'' if len(mine) == 1 else 's'}", figures=True):
            for change in mine:
                sheet, _ = figures.form(ret, table)  # one figure can decide what the next one may be
                figures.put(sheet, change["key"], change["new"])
    found["refused"] = []
    for part in found.get("rows", []):
        with undo.step(ret, part["table"], f"Excel: {len(part['lines'])} row{'' if len(part['lines']) == 1 else 's'}"):
            if part["lines"]:
                done = pasting.paste(ret, part["table"], part["grid"], part["columns"], part["lines"], True, anyway=True)
                found["refused"] += [{"label": part["label"], "text": f"{', '.join(r['values'].values())}: {r['text']}"} for r in done["refused"]]
            else:
                for row in forms.rows_of(next(g for s, g in rows_of(ret) if g.key == part["grid"]), ret).filter(portal_state="NOT_SENT"):
                    row.remove()
    return found
