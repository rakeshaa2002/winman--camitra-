"""
The tables of a return as an Excel workbook, and back.

  Export format only   the headings, to be filled in
  Export data only     the rows there are, to look through or change in many places at once

One table, or every table of the return with an index in front. The sheets follow the form, which divides more finely than
the screen: B2C (others) is one line there and two sheets here. What comes back goes through the same steps as every other
import. An invoice with two rates is two rows with the same number, as on the screen.
"""
from __future__ import annotations

import datetime as dt
import io
import re
from decimal import Decimal

from apps.core.exceptions import BusinessRuleError
from apps.imports.models import StagedImport
from apps.imports.staging import Reading, Unreadable, register

from .. import entries, figures, forms, grid, lists as dropdowns, settings
from ..models import FORM_NAMES, GstItem, GstReturn, PortalRow
from ..reading import reading
from . import sheets
from .base import GstImporter, item
from .targets import YES

SHEET = {"B2B": "B2B", "B2CL": "B2CL", "EXP": "Exports", "SEZ": "SEZ and Deemed Exports", "B2C": "B2CS others", "B2CE": "B2CS e-com", "NIL": "Exempt and Non taxable", "CDNR": "Cr notes-regd. persons", "CDNUR": "Cr notes-B2CL and Exports",
         "ADVR": "Advances received", "ADVA": "Advances adjusted", "ECOT": "ECO TCS", "ECOP": "ECO 9(5)", "HSN": "HSN", "DOC": "Documents", "CHALLAN": "Delivery Challans",
         "INW_B2B": "4A Registered", "INW_B2BR": "4B Reverse charge", "INW_URD": "4C Unregistered", "INW_IMPS": "4D Import of services", "IST": "3.2 Inter-state"}
# the names the sheets had before: a workbook made then is still read
WAS = {"EXP": "EXP", "SEZ": "SEZ, DE", "NIL": "EXEMP", "CDNR": "CDNR", "CDNUR": "CDNUR", "ADVR": "AT received", "ADVA": "AT adjusted", "DOC": "DOCS", "CHALLAN": "Challans"}
# a table that is two sheets: which rows are on which, by what the note is about. A row without that is about the first of them
PARTS = {"CDNUR": (("Cr notes-B2CL", ("B2CL",)), ("Cr notes-Exports", ("EXPWP", "EXPWOP")))}
TOGETHER = {"INW_B2B": ("INW_B2B", "INW_B2BR")}  # one table on the screen, two of the form
FORMS = ("GSTR1", "IFF", "GSTR1A", "GSTR3B", "GSTR4")  # with tables of rows
INDEX, MARK, LISTS, HELP, CLICK = "Index", "About this file", "Lists", "Help", "Click Here"
HOW = ("Keep the names of the sheets and the headings. A sheet that is not needed can stay empty.", "An invoice with more than one rate of tax: the same Invoice No. again in the next row, with the other rate. The rest of that row can stay blank.",
       "Where a cell has a list, take one of the list. Another text is refused when the file comes back.", "Dates: day-month-year. Amounts: without the sign of the currency.",
       "Credit notes: the amounts without a minus sign.", "To bring the file back: the Excel icon of the same return, 'Paste from Excel - Overwrite'. Every line is shown before anything is replaced.")
AMOUNTS = ("amount", "quantity", "number", "rate")
READY = 200  # rows of an empty table that have the lists to choose from
WIDTH = {"text": 23, "date": 14, "amount": 16, "customer": 30, "supplier": 30, "gstin": 21, "state": 26, "item": 26, "hsn": 14, "choice": 30, "span": 14}
FEWEST = 2


def tables(form: str) -> list[tuple[forms.Schedule, forms.Grid]]:
    """In the order of the form."""
    of = [(s, g) for s in forms.OF_FORM.get(form, []) for g in s.grids if g.key in SHEET]
    number = lambda ref: (int(m[0]) if (m := re.match(r"\d+", ref)) else 0, ref)  # noqa: E731
    return sorted(of, key=lambda x: number(x[1].ref or x[0].ref))


def _columns(ret: GstReturn, sched, g, held) -> list[forms.Column]:
    # without the columns of amendments: an amendment is entered in its table, where everything of the original comes in with it
    return [c for c, _ in grid._columns(ret, sched, g, held, set(), every=True) if (not c.read_only or c.name == "supply_kind") and c.name not in forms.AMEND_COLUMNS]


# ---------------------------------------------------------------- out

def export(ret: GstReturn, key: str = "", data: bool = True, plain: bool = False) -> tuple[str, bytes]:
    """(name of the file, the workbook). key: one table; blank: all of them. plain: the headings and the rows of one table and
    nothing else, to be worked with elsewhere."""
    from openpyxl import Workbook
    if plain:
        return _plain(ret, key)
    there = forms.of_period(ret.form, ret.period)
    chosen = [(s, g) for s, g in tables(ret.form) if s in there and (not key or g.key in TOGETHER.get(key, (key,)))]
    if not chosen:
        raise BusinessRuleError(f"{FORM_NAMES.get(ret.form, ret.form)} has no table '{key}' for Excel.", status_code=404)
    book = Workbook()
    book.remove(book.active)
    index = book.create_sheet(INDEX) if not key else None
    with reading():
        held = settings.shown(ret.firm_id, ret.registration.client_id, ret if ret.pk else None)
        lists = _Lists(ret)
        counts = [(s, g, title, _sheet(book.create_sheet(title), ret, s, g, held, lists, data, about)) for s, g in chosen for title, about in PARTS.get(g.key, ((SHEET[g.key], ()),))]
    if index is not None:
        _index(index, ret, counts, data)
    put_help(book.create_sheet(HELP), HOW)
    lists.write(book.create_sheet(LISTS))
    mark = book.create_sheet(MARK)
    for name, value in (("Form", ret.form), ("GSTIN", ret.registration.gstin), ("From", ret.period_start.isoformat()), ("To", ret.period_end.isoformat())):
        mark.append([name, value])
    book[LISTS].sheet_state = book[MARK].sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    what = SHEET[key] if key else "all tables"
    return f"{FORM_NAMES[ret.form]} {ret.registration.gstin} {ret.period.label} - {what}{'' if data else ' - format'}.xlsx".replace("/", "-"), out.getvalue()


def _plain(ret: GstReturn, key: str) -> tuple[str, bytes]:
    from openpyxl import Workbook
    sched, g = next(((s, g) for s, g in tables(ret.form) if g.key == key), (None, None))
    if g is None:
        raise BusinessRuleError(f"{FORM_NAMES.get(ret.form, ret.form)} has no table '{key}' for Excel.", status_code=404)
    g = grid._grid(sched, key, ret) if key in TOGETHER else g
    book = Workbook()
    sheet = book.active
    sheet.title = SHEET[key]
    with reading():
        columns, lists = _columns(ret, sched, g, settings.shown(ret.firm_id, ret.registration.client_id, ret if ret.pk else None)), _Lists(ret)
        columns = [c for c in columns if not c.extra or ret.pk and grid._filled(ret, g, c.name)]
        for i, c in enumerate(columns, 1):
            _put(sheet, 1, i, c.label, bold=True)
            sheet.column_dimensions[sheets.letters(i - 1)].width = WIDTH.get(c.kind, 14)
        for n, values in enumerate(_rows(ret, g, columns), 2):
            _line(sheet, n, columns, lambda c: lists.said(g, c, values.get(c.name)))  # noqa: B023
    sheet.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return f"{FORM_NAMES[ret.form]} {ret.registration.gstin} {ret.period.label} - {SHEET[key]}, data.xlsx".replace("/", "-"), out.getvalue()


def _line(sheet, n: int, columns, of):
    """One row of figures and texts."""
    for i, c in enumerate(columns, 1):
        value = of(c)
        if value in ("", None):
            continue
        cell = _put(sheet, n, i, value)
        if isinstance(value, dt.date):
            cell.number_format = "DD-MM-YYYY"
        elif c.kind == "amount":
            cell.number_format = "#,##0.00"


def put_help(sheet, lines):
    for n, text in enumerate(lines, 1):
        _put(sheet, n, 1, text)
    sheet.column_dimensions["A"].width = 150


def _put(sheet, row: int, column: int, value, bold=False):
    """Text is written as text, whatever it begins with: '=' in the name of a customer is not a formula."""
    from openpyxl.styles import Font
    cell = sheet.cell(row=row, column=column, value=value)
    if isinstance(value, str):
        cell.data_type = "s"
    if bold:
        cell.font = Font(bold=True)
    return cell


def _sheet(sheet, ret, sched, g, held, lists, data: bool, about=()) -> int:
    """about: only the notes about these supplies."""
    from openpyxl.styles import Alignment, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    columns = _columns(ret, sched, g, held)
    title = forms.label(ret.form, sched.key, ret.period) + (f": {g.heading}" if g.heading else "")
    _put(sheet, 1, 1, f"{title}   (table {g.ref or sched.ref})", bold=True)
    note = " ".join(n for n in sched.notes if "same Invoice No." in n or "same Note No." in n or g.key.startswith("B2C") and g.key != "B2CL")
    _put(sheet, 2, 1, note)
    for i, c in enumerate(columns, 1):
        cell = _put(sheet, 3, i, c.label, bold=True)
        cell.fill, cell.alignment = PatternFill("solid", fgColor="FFE8EEF4"), Alignment(wrap_text=True, vertical="top")
        sheet.column_dimensions[sheets.letters(i - 1)].width = WIDTH.get(c.kind, 14)
    sheet.freeze_panes = "A4"
    n = 0
    if data or g.table == "NIL":
        for values in _rows(ret, g, columns):
            if about and values.get("note_on") not in about:
                continue
            n += 1
            _line(sheet, 3 + n, columns, lambda c: lists.said(g, c, values.get(c.name)) if data or c.name == "supply_kind" else None)  # noqa: B023
    for i, c in enumerate(columns, 1):
        source = lists.of(g, c)
        if source:
            v = DataValidation(type="list", formula1=source, allow_blank=True, showErrorMessage=False)
            v.add(f"{sheets.letters(i - 1)}4:{sheets.letters(i - 1)}{3 + max(n, READY)}")
            sheet.add_data_validation(v)
    return n if data else 0


def _rows(ret, g, columns) -> list[dict]:
    if g.table == "NIL":
        return [line["values"] for line in grid._exempt_rows(ret, columns, True)]
    if not ret.pk:
        return []
    if g.table == "IST":
        return figures.states_of(ret)
    model = PortalRow.tables()[g.table]
    mine = forms.rows_of(g, ret)
    mine = mine.prefetch_related("lines") if model.HAS_LINES else mine
    return [line["values"] for row in mine if not getattr(row, "is_amendment", False) for line in grid._lines_of(g, ret, row, columns, True)]


class _Lists:
    """What can be chosen, as text; on a sheet of its own for the lists in the cells."""
    def __init__(self, ret):
        self.ret, self.columns = ret, {}
        self.states = dict(dropdowns.pairs(dropdowns.STATE))
        self.items = {i.id: i.description for i in GstItem.objects.filter(client=ret.registration.client_id)}
        self.spans = {f"{p.start}|{p.end}": p.label for p in grid.spans(ret)}

    def _all(self, g, c) -> list:
        if c.kind == "state":
            return list(self.states.values())
        if c.kind == "item":
            return list(self.items.values())
        if c.kind == "span":
            return list(self.spans.values())
        if c.kind == "yesno":
            return [said for _, said in dropdowns.pairs(dropdowns.REVERSE)]
        if c.kind == "unit":
            return [said for _, said in dropdowns.pairs(dropdowns.UNIT)]
        if c.kind == "rate":
            return [float(r) for r in dropdowns.rates(self.ret.period_end)]
        return [said for _, said in forms.kinds_of(g, c)] if c.kind == "choice" else []

    def of(self, g, c) -> str:
        name = f"{g.key} {c.name}" if c.kind == "choice" else c.kind
        if name not in self.columns:
            self.columns[name] = self._all(g, c)
        values = self.columns[name]
        if not values:
            return ""
        at = sheets.letters([k for k, v in self.columns.items() if v].index(name))
        return f"'{LISTS}'!${at}$2:${at}${1 + len(values)}"

    def write(self, sheet):
        for i, (name, values) in enumerate(((k, v) for k, v in self.columns.items() if v), 1):
            _put(sheet, 1, i, name)
            for n, v in enumerate(values, 2):
                _put(sheet, n, i, v)

    def said(self, g, c, value):
        if value in ("", None):
            return None
        if c.kind == "state":
            return self.states.get(value, value)
        if c.kind == "item":
            return self.items.get(value, "")
        if c.kind == "span":
            return self.spans.get(value, value)
        if c.kind == "yesno":
            return "Yes" if value else "No"
        if c.kind == "unit":
            return dropdowns.said(dropdowns.UNIT, value)
        if c.kind == "choice":
            return dict(forms.kinds_of(g, c)).get(value, value)
        if c.kind == "date" and isinstance(value, dt.date):
            return value
        if c.kind in AMOUNTS:
            return float(value)
        return str(value)


def _index(sheet, ret, counts, data: bool):
    _put(sheet, 1, 1, f"{FORM_NAMES[ret.form]} for {ret.period.label}, {ret.registration.gstin}, {ret.registration.client.name}", bold=True)
    _put(sheet, 2, 1, "Fill in the sheets and import this file in the same return. Keep the names of the sheets and the headings." if not data else "Change the rows here and import this file in the same return. It shows what is new and what differs before anything is replaced.")
    heads = ("Table", "Sheet", "What it is for", "Rows", "Open")
    for i, h in enumerate(heads, 1):
        _put(sheet, 4, i, h, bold=True)
    at = 4
    for sched, g, title, n in counts:
        at += 1
        _put(sheet, at, 1, g.ref or sched.ref)
        _put(sheet, at, 2, title)
        cell = _put(sheet, at, len(heads), CLICK)
        cell.hyperlink, cell.style = f"#'{title}'!A1", "Hyperlink"
        _put(sheet, at, 3, forms.label(ret.form, sched.key, ret.period) + (f": {g.heading}" if g.heading else ""))
        _put(sheet, at, 4, n)
    for column, width in (("A", 16), ("B", 26), ("C", 80), ("D", 8), ("E", 14)):
        sheet.column_dimensions[column].width = width


# ---------------------------------------------------------------- and back

@register
class Workbook(GstImporter):
    kind = "GST_EXCEL"

    def read(self, imp: StagedImport, opened) -> Reading:
        part = imp.parts.first()
        with part.file.open("rb") as fh:
            book = sheets.read_sheets(part.original_name, fh.read())
        about = {r[0]: r[1] for r in book.get(MARK, []) if len(r) > 1}
        if about.get("GSTIN") and about["GSTIN"] != imp.registration.gstin:
            return Reading(status="refused", error=f"This workbook was made for {about['GSTIN']}, not for {imp.registration.gstin}.")
        wanted = imp.layout.get("tables") or []
        by_name = {sheets.plain(said): (s, g) for s, g in tables(imp.form) for said in (SHEET[g.key], WAS.get(g.key), *(title for title, _ in PARTS.get(g.key, ()))) if said}
        first = {sheets.plain(title): about[0] for parts in PARTS.values() for title, about in parts[:1]}
        going = [(title, *by_name[sheets.plain(title)]) for title in book if sheets.plain(title) in by_name and (not wanted or by_name[sheets.plain(title)][1].key in wanted)]
        if not going and len(wanted) == 1:  # a sheet of another name, for one table: the first one that has its headings
            sched, g = next((s, g) for s, g in tables(imp.form) if g.key == wanted[0])
            known = {sheets.plain(c.label) for c in g.columns}
            title = next((t for t, rows in book.items() if sheets.find_headings(rows, known.__contains__, FEWEST) is not None), None)
            going = [(title, sched, g)] if title else []
        if not going:
            raise Unreadable(f"{part.original_name}: none of its sheets is a table of {FORM_NAMES[imp.form]}. Use 'Export format only' for a workbook with the right sheets and headings.")
        records, made, sections = [], [], {}
        lists = _Back(imp)
        for title, _, g in going:
            self._sheet(imp, title, g, book[title], lists, records, made, sections, {"note_on": first[sheets.plain(title)]} if sheets.plain(title) in first else {})
        self.keep_records(imp, records)
        other = about.get("From") and (about["From"], about.get("To")) != (imp.period_start.isoformat(), imp.period_end.isoformat())
        return Reading(made, facts={"layout": {**imp.layout, "sections": sections, "tables": [g.key for _, _, g in going], "made_for": f"{about['From']} to {about['To']}" if other else ""}})

    def notice(self, imp):
        made = imp.layout.get("made_for")
        return f"This workbook was made for another period ({made}). It goes into the one you chose." if made else ""

    def _sheet(self, imp, title, g, rows, lists, records, made, sections, usual):
        """usual: what a blank cell means on this sheet."""
        columns = {sheets.plain(said): c for c in g.columns if not c.read_only or c.name == "supply_kind" for said in (c.label, *c.was)}
        columns.setdefault("month", forms.SPAN) if any(c.name == "span" for c in g.columns) else None
        at = sheets.find_headings(rows, columns.__contains__, min(FEWEST, len(columns)))
        if at is None:
            if any(any(r) for r in rows[3:]):
                raise Unreadable(f"Sheet '{title}': the row with the headings was not found. Use the headings of 'Export format only'.")
            return
        heads = sheets.headings(rows[at])
        sections[title] = heads
        amounts = [c.name for c in g.columns if c.kind == "amount"]
        same = [c.name for c in g.columns if not c.of_line and c.name != "doc_no"] if g.table in entries.WHAT else []
        first: dict[str, dict] = {}
        for row in rows[at + 1:]:
            if not any(row):
                continue
            cells, wrong = {}, {}
            for h, text in zip(heads, row, strict=False):
                c = columns.get(sheets.plain(h))
                if c is None or text == "":
                    continue
                try:
                    cells["item" if c.name == "item_id" else c.name] = lists.read(g, c, text)
                except ValueError as exc:
                    cells["item" if c.name == "item_id" else c.name] = text
                    wrong["item" if c.name == "item_id" else c.name] = f"{c.label}: {exc}."
            cells = {**usual, **cells}
            if same and cells.get("doc_no"):  # one more rate of an invoice: what is left blank is as in its first row
                before = first.setdefault(cells["doc_no"].upper(), cells)
                if cells.get("counterparty_gstin") in (None, before.get("counterparty_gstin")):
                    cells = {**{k: before[k] for k in same if k in before}, **cells}
            n = len(records) + 1
            records.append({"number": n, "section": title, "row": [row[i] if i < len(row) else "" for i in range(len(heads))], "cells": {k: v for k, v in cells.items() if k in amounts and k not in wrong}})
            if g.table == "NIL" and not any(Decimal(str(cells.get(a) or 0)) for a in amounts if a not in wrong) and not wrong:
                continue
            doc = f"{g.key}:{cells['doc_no']}:{cells.get('counterparty_gstin', '')}" if cells.get("doc_no") and "doc_no" not in wrong else f"{g.key}:R{n}"
            more = {"problem": " ".join(wrong.values()), "reason": "SHAPE_MISMATCH", "todo": "Type the right one.", "of": sorted(wrong)} if wrong else {}
            made.append(item(f"{g.key}:R{n}", g.key, cells, [n], doc=doc, **more))


class _Back:
    """Text of a cell -> the value that is kept."""
    def __init__(self, imp):
        period = GstReturn(period_type=imp.period_type, period_start=imp.period_start, period_end=imp.period_end)
        self.spans = {p.label.lower(): f"{p.start}|{p.end}" for p in grid.spans(period)}
        self.rates = {f"{r.normalize():f}" for r in dropdowns.rates(imp.period_end)} | {r.portal_code for r in dropdowns.items(dropdowns.RATE)}

    def read(self, g, c, text: str) -> str:
        said = " ".join(text.split())
        if c.kind == "rate":
            n = sheets.number(said.rstrip("%"))
            if n is not None and f"{n.normalize():f}" not in self.rates:
                raise ValueError(f"'{said}' is not in the list of rates")
            return "" if n is None else f"{n:f}"
        if c.kind == "date":
            return sheets.day(said).isoformat()
        if c.kind in AMOUNTS:
            n = sheets.number(said.rstrip("%"))
            return "" if n is None else f"{n:f}"
        if c.kind == "yesno":
            if said.lower() not in (*YES, "no", "n", "false", "0"):
                raise ValueError("Yes or No")
            return "yes" if said.lower() in YES else "no"
        if c.kind == "state":
            code = dropdowns.stored(dropdowns.STATE, said)
            if code is None:
                raise ValueError(f"'{said}' is not in the list of states")
            return code
        if c.kind == "unit":
            code = dropdowns.stored(dropdowns.UNIT, said)
            if code is None:
                raise ValueError(f"'{said}' is not in the list of units")
            return code
        if c.kind == "span":
            if said.lower() not in self.spans:
                raise ValueError(f"'{said}' is not a month of this return")
            return self.spans[said.lower()]
        if c.kind == "choice":
            found = next((v for v, label in forms.kinds_of(g, c) if said.lower() in (v.lower(), label.lower())), None)
            if found is None:
                raise ValueError(f"'{said}' is not one of the list")
            return found
        if c.kind in ("gstin", "pan"):
            return said.replace(" ", "").upper()
        return said
