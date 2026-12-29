"""
The purchases of the books as an Excel workbook, and back: B2B, B2B-RC and Dr notes-B2B, with a sheet of help.

What comes back is typed into the sheets for purchases (typed.py) by the program instead of by hand, so it is looked over there
like everything else, and only then goes into the books.
"""
from __future__ import annotations

import datetime as dt
import io

from apps.core.exceptions import BusinessRuleError
from apps.imports.models import StagedImport

from ..models import GstInwardDocument, GstRegistration
from ..periods import Period
from . import sheets, typed
from .workbook import AMOUNTS, HELP, HOW, LISTS, MARK, READY, WIDTH, _put, put_help

TITLES = {typed.B2B: "B2B", typed.B2B_RC: "B2B-RC", typed.NOTES: "Dr notes-B2B"}
ABOUT = {typed.B2B: "Purchases on which the supplier charged the tax", typed.B2B_RC: "Purchases on which the client pays the tax (reverse charge)", typed.NOTES: "Debit and credit notes of suppliers"}
FROM = 4  # the first row under the headings


def _columns(imp: StagedImport, sheet: str) -> list[dict]:
    from .service import columns_of  # late: that module takes this one in
    return columns_of(imp, sheet)


def _unsaved(reg: GstRegistration, period: Period) -> StagedImport:
    return StagedImport(firm=reg.firm, client=reg.client, registration=reg, kind=typed.KIND, form="BOOKS", period_type=period.type, period_start=period.start, period_end=period.end)


def _lines(reg, period) -> dict[str, list[dict]]:
    out = {sheet: [] for sheet in TITLES}
    held = GstInwardDocument.objects.filter(registration=reg, source=GstInwardDocument.BOOKS, period_start__gte=period.start, period_end__lte=period.end, doc_kind__in=("INV", "CN", "DN"))
    for d in held.prefetch_related("lines").order_by("doc_date", "doc_no", "id"):
        sheet = typed.NOTES if d.doc_kind != "INV" else typed.B2B_RC if d.reverse_charge else typed.B2B
        head = {"doc_kind": d.doc_kind, "counterparty_gstin": d.supplier_gstin, "counterparty_name": d.supplier_name, "doc_no": d.doc_no, "doc_date": d.doc_date, "reverse_charge": "yes" if d.reverse_charge else "no", "place_of_supply": d.place_of_supply, "invoice_value": d.invoice_value}
        out[sheet] += [{**head, "gst_rate": x.gst_rate, **{a: getattr(x, a) for a in x.AMOUNTS}} for x in d.lines.all()]
    return out


def export(reg: GstRegistration, period: Period, data: bool = True) -> tuple[str, bytes]:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    imp, book, lists = _unsaved(reg, period), Workbook(), {}
    held = _lines(reg, period) if data else dict.fromkeys(TITLES, ())
    book.remove(book.active)
    for sheet, title in TITLES.items():
        page, columns = book.create_sheet(title), _columns(imp, sheet)
        _put(page, 1, 1, ABOUT[sheet], bold=True)
        for i, c in enumerate(columns, 1):
            cell = _put(page, FROM - 1, i, c["label"], bold=True)
            cell.fill, cell.alignment = PatternFill("solid", fgColor="FFE8EEF4"), Alignment(wrap_text=True, vertical="top")
            page.column_dimensions[sheets.letters(i - 1)].width = 30 if c["name"] == "counterparty_name" else WIDTH.get(c["kind"], 14)
        for n, line in enumerate(held[sheet], FROM):
            for i, c in enumerate(columns, 1):
                value = _said(c, line.get(c["name"]))
                if value is None:
                    continue
                cell = _put(page, n, i, value)
                if isinstance(value, dt.date):
                    cell.number_format = "DD-MM-YYYY"
                elif c["kind"] == "amount":
                    cell.number_format = "#,##0.00"
        for i, c in enumerate(columns, 1):
            if c["options"]:
                said = tuple(float(o["value"]) if c["kind"] == "rate" else o["label"] for o in c["options"])
                at = sheets.letters(lists.setdefault(said, len(lists)))
                v = DataValidation(type="list", formula1=f"'{LISTS}'!${at}$1:${at}${len(said)}", allow_blank=True, showErrorMessage=False)
                v.add(f"{sheets.letters(i - 1)}{FROM}:{sheets.letters(i - 1)}{FROM + max(len(held[sheet]), READY)}")
                page.add_data_validation(v)
        page.freeze_panes = f"A{FROM}"
    put_help(book.create_sheet(HELP), (*HOW[:-1], "A bill dated in another month is reported when the file comes back, not taken in.", "To bring the file back: the Excel icon of GSTR-2B, 'Paste from Excel - Overwrite'. Every line is shown before anything is replaced."))
    choices, mark = book.create_sheet(LISTS), book.create_sheet(MARK)
    for said, at in lists.items():
        for n, value in enumerate(said, 1):
            _put(choices, n, at + 1, value)
    for name, value in (("Form", "BOOKS"), ("GSTIN", reg.gstin), ("From", period.start.isoformat()), ("To", period.end.isoformat())):
        mark.append([name, value])
    choices.sheet_state = mark.sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    return f"Purchases {reg.gstin} {period.label}{'' if data else ' - format'}.xlsx".replace("/", "-"), out.getvalue()


def _said(c: dict, value):
    if value in (None, ""):
        return None
    if c["kind"] in AMOUNTS:
        return float(value)
    if c["options"]:
        return next((o["label"] for o in c["options"] if o["value"] == value), str(value))
    return value


def read(imp: StagedImport, name: str, raw: bytes, after: dict[str, int]) -> list[dict]:
    """What has to be typed: [{key, column, value}]. after: how many lines each sheet has already."""
    book = sheets.read_sheets(name, raw)
    about = {r[0]: r[1] for r in book.get(MARK, []) if len(r) > 1}
    if about.get("GSTIN") and about["GSTIN"] != imp.registration.gstin:
        raise BusinessRuleError(f"This workbook was made for {about['GSTIN']}, not for {imp.registration.gstin}.")
    of = {sheets.plain(said): sheet for sheet, title in TITLES.items() for said in (title, typed.SHEETS[sheet])}
    out, found = [], False
    for title, rows in book.items():
        sheet = of.get(sheets.plain(title))
        if sheet is None:
            continue
        names = {sheets.plain(c["label"]): c["name"] for c in _columns(imp, sheet)}
        at = sheets.find_headings(rows, names.__contains__)
        if at is None:
            if any(any(r) for r in rows[FROM - 1:]):
                raise BusinessRuleError(f"Sheet '{title}': the row with the headings was not found. Use the headings of 'Without data'.")
            found = True
            continue
        found, n = True, after.get(sheet, 0)
        heads = [names.get(sheets.plain(h)) for h in sheets.headings(rows[at])]
        for line, row in enumerate(rows[at + 1:], at + 2):
            cells = {h: text for h, text in zip(heads, row, strict=False) if h and text != ""}
            if cells:
                n += 1
                out += [{"key": f"{sheet}:{n}", "column": h, "value": text, "where": f"Sheet '{title}', row {line}"} for h, text in cells.items()]
    if not found:
        raise BusinessRuleError(f"{name}: it has none of the sheets {', '.join(TITLES.values())}. Take 'Export format - Without data' and fill that in.")
    if not out:
        raise BusinessRuleError(f"{name}: nothing is entered in it.")
    return out
