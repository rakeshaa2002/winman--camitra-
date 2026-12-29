"""
What a preparer does with an import of GST data, step by step. The screens call this; the readers are in the other files.

  offers()    what can be imported into a form, by where it comes from: "Import from a file" or "Fetch what the portal holds"
  start()     takes the files in and reads them
  columns()   a register: sheet, row of the headings, what each column is
  edit()      changes cells of the staging grid. Each change is on record, with the figure before and after
  usual()     fills the four columns nobody can read out of a register, where there is one ordinary answer
  payload()   the staging grid as the screen shows it
  commit()    is the one of the staging layer (apps/imports/staging.py)
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from decimal import Decimal

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, audit_event
from apps.imports import staging
from apps.imports.models import StagedImport, StagedItem, StagedPart, StagedRecord

from .. import einvoice, entries, forms, ims, lists, reconcile, rules
from .. import gstin as gst_number
from ..models import COMPOSITION, FORM_NAMES, REGULAR, GstImsDocument, GstInwardDocument, GstRegistration
from ..periods import QUARTER, Period
from . import board as boards
from . import mapping, routing, sheets
from .base import preview
from .board import FIX, OUT, SUM, Board, period_of, return_of
from .mapping import NA
from .routing import AMOUNTS, ASKED, BOOKS, amount
from .targets import DIFFERS, GRIDS, NEW, YES, cells_of
from . import books, gstr4a, ims_json, portal_json, tally, typed, workbook  # noqa: F401  (they register themselves)

FROM_FILE, FROM_PORTAL, BY_HAND = "Import from a file", "Fetch what the portal holds", "Type them in"
SALES_KINDS = ("TALLY_SALES", "GSTR1_TALLY", "GSTR1_JSON", "GST_EXCEL")
TYPED = ("TALLY_SALES", "TALLY_PURCHASES", "GSTR1_TALLY", "GST_EXCEL", typed.KIND)  # cells can be changed; also those of a GSTR-1 file
STATEMENTS = {"GSTR2A": "GSTR2A_JSON", "GSTR2B": "GSTR2B_JSON", "IMS": "IMS_JSON"}
PORTALS_WORD = ("GSTR2B_JSON", "IMS_JSON")  # made anew by the portal, it takes the place of the one before
MOST_BYTES = 30 * 1024 * 1024
EXCEL, JSON_FILES = ".xlsx,.csv,.txt", ".json,.zip"


# ---------------------------------------------------------------- what can be imported

def offers(reg: GstRegistration, form: str, period: Period) -> list[dict]:
    """[{kind, origin, group, label, hint, accept, parts}] for one form or statement."""
    out = []

    def add(kind, origin, label, hint, accept, parts=(), several=False):
        out.append({"kind": kind, "form": form, "origin": origin, "group": BY_HAND if kind == typed.KIND else FROM_PORTAL if origin == "PORTAL" else FROM_FILE, "typed": kind == typed.KIND, "label": label, "hint": hint, "accept": accept, "several": several,
                    "on": period.end, "parts": [{"label": p.label, "on": p.start} for p in parts]})
    if form in ("GSTR1", "IFF"):
        add("TALLY_SALES", "FILE", "Tally: Sales Register (Excel)", f"Export the register with '{mapping.SETTING}' set to Yes. What each ledger is, you say once; it is kept for the client.", EXCEL)
        add("GSTR1_TALLY", "FILE", "Tally: GSTR-1 (JSON)", "From Tally's own GST module. Nothing has to be assigned.", JSON_FILES)
        add("GSTR1_JSON", "FILE", "GSTR-1 (JSON) you have", "A return prepared in another program or kept by the firm. It says what that program had, not what was filed.", JSON_FILES)
        add("GST_EXCEL", "FILE", "Excel workbook with the tables of the return", "Made with the button Excel of this return, and filled in.", EXCEL)
        add("GSTR1_JSON", "PORTAL", "GSTR-1 as the portal has it", "Every row that was uploaded or filed there, and the e-invoices it entered by itself.", JSON_FILES)
    elif form in ("GSTR1A", "GSTR3B"):  # with GSTR-3B: the one table of rows it has
        add("GST_EXCEL", "FILE", "Excel workbook with the tables of the return", "Made with the button Excel of this return, and filled in.", EXCEL)
    elif form == "GSTR4":
        add("TALLY_PURCHASES", "FILE", "Tally: Purchase Register (Excel)", f"Export the register with '{mapping.SETTING}' set to Yes. Purchases are added up for each supplier, state and rate.", EXCEL)
        add("GST_EXCEL", "FILE", "Excel workbook with the tables of the return", "Made with the button Excel of this return, and filled in.", EXCEL)
        add("GSTR4A_EXCEL", "PORTAL", "GSTR-4A of the four quarters (Excel)", "The portal makes GSTR-4A for a quarter, GSTR-4 is for the year: all four are added up.", ".xlsx,.zip", Period.each(QUARTER, period.start, period.end))
    elif form == BOOKS:
        add("TALLY_PURCHASES", "FILE", "Tally: Purchase Register (Excel)", f"Export the register with '{mapping.SETTING}' set to Yes. What each ledger is, you say once; it is kept for the client.", EXCEL)
        add("GST_EXCEL", "FILE", "Excel workbook with the sheets B2B, B2B-RC and Dr notes-B2B", "Made with the Excel icon of GSTR-2B, and filled in. Its lines are put on the sheets for typing.", EXCEL)
        add(typed.KIND, "FILE", "Sheets for B2B, B2B-RC and Dr / Cr notes-B2B", "For a client without a register to export. Type, or paste from Excel. A sheet that is not finished waits for you.", "")
    elif form == "GSTR2B":
        add("GSTR2B_JSON", "PORTAL", "GSTR-2B (JSON)", "The statement of input credit the portal made for this period, out of what suppliers filed until then. If the portal has made it anew, fetch it again: decisions already made stay.", JSON_FILES)
    elif form == "IMS":
        add("IMS_JSON", "PORTAL", "Documents in the Invoice Management System (JSON)", "On the portal: Services > Returns > IMS Dashboard > Offline > Download Json. Answers already given here stay, unless the supplier changed the document.", JSON_FILES)
    elif form == "GSTR2A":
        add("GSTR2A_JSON", "PORTAL", "GSTR-2A of the year (JSON)", "What suppliers have filed until now, also those who filed late. One file for each month; choose all of them, or a zip.", JSON_FILES, several=True)
    elif form == "GSTR9":
        add("GSTR9_JSON", "PORTAL", "GSTR-9 as the portal worked it out (JSON)", "The figures of the annual return.", JSON_FILES)
        add("GSTR9_HSN", "PORTAL", "HSN summary of GSTR-9 (JSON)", "Asked for by itself: it is a request of its own on the portal.", JSON_FILES)
    return out


def offer(reg, form: str, period: Period, kind: str, origin: str) -> dict:
    found = next((o for o in offers(reg, form, period) if (o["kind"], o["origin"]) == (kind, origin)), None)
    if found is None:
        raise BusinessRuleError(f"{FORM_NAMES.get(form, 'The purchases')}: there is no such import.")
    return found


def period_for(reg: GstRegistration, form: str, day: dt.date) -> Period:
    """The period is chosen by the preparer. It has to be one for which the form exists."""
    if form not in (*FORM_NAMES, BOOKS):
        raise BusinessRuleError("Say for which return the data is.")
    found = next((p for p in boards.due_periods(reg, form) if p.holds(day)), None)
    span = reg.type_on(max(min(day, reg.valid_to or day), reg.valid_from))
    kind = span.tax_payer_type if span else ""
    if found is None or form in (BOOKS, "GSTR2A") and kind != REGULAR:
        what = FORM_NAMES.get(form, "book of purchases for GSTR-2B")
        raise BusinessRuleError(f"There is no {what} of {reg.gstin} for {day:%B %Y}." + (" A composition taxpayer enters purchases in GSTR-4." if kind == COMPOSITION else ""), code="no_such_form")
    if form == "IMS":
        ims.refuse_unused(found)
    return found


# ---------------------------------------------------------------- taking files in

def _new(reg, form, period, kind, origin, name, **more) -> StagedImport:
    imp = StagedImport(firm=reg.firm, client=reg.client, registration=reg, kind=kind, form=form, period_type=period.type, period_start=period.start, period_end=period.end, origin=origin, original_name=name[:255], **more)
    if imp.form not in (BOOKS, *STATEMENTS):
        lock = return_of(imp).lock() if return_of(imp).pk else None
        if lock and lock["code"] == "filed":
            raise BusinessRuleError(lock["reason"], code="locked", details={"lock": lock})
    if imp.form == "IMS" and (lock := reconcile.lock_of(reg, period)):
        raise BusinessRuleError(lock["reason"], code="locked", details={"lock": lock})
    return imp


def check_size(f):
    if f.size > MOST_BYTES:
        raise BusinessRuleError(f"{f.name}: larger than {MOST_BYTES // 1024 // 1024} MB.")


def _attach(part: StagedPart, f):
    check_size(f)
    part.original_name, part.read_at, part.error = f.name[:255], timezone.now(), ""
    part.file.save(re.sub(r"[^A-Za-z0-9._-]", "_", f.name)[-120:], ContentFile(f.read()), save=False)
    part.save()


@transaction.atomic
def start(reg: GstRegistration, form: str, day: dt.date, kind: str, origin: str, files: list, parts: list[str] = (), table: str = "", anyway: bool = False) -> StagedImport:
    """parts: for each file the first day of the period it is for, where an import has several (GSTR-4A)."""
    period = period_for(reg, form, day)
    held = offer(reg, form, period, kind, origin)
    if kind == typed.KIND:
        return _sheets_of(reg, form, period, kind)
    if not files:
        raise BusinessRuleError("Choose a file.")
    if len(files) > 1 and not (held["parts"] or held["several"]):
        raise BusinessRuleError("Choose one file.")
    if form == BOOKS and kind == "GST_EXCEL":
        return _from_workbook(reg, period, files[0])
    imp = _new(reg, form, period, kind, origin, ", ".join(f.name for f in files))
    if table:
        if kind != "GST_EXCEL" or table not in GRIDS:
            raise BusinessRuleError(f"'{table}' is not a table for Excel.")
        imp.layout = {"tables": [table]}
    if kind in SALES_KINDS and origin == "FILE":
        ret = return_of(imp)
        einvoice.fetched_first(ret, ["DOC" if table in ("DOC", "CHALLAN") else table if table == "HSN" else "ECO" if table.startswith("ECO") else "B2B"], anyway)
        if anyway and einvoice.to_fetch(ret):
            imp.layout = {**imp.layout, "anyway": True}
    imp.save()
    if held["parts"]:
        by_start = {str(p["on"]): p for p in held["parts"]}
        given = dict(zip(parts, files, strict=False))
        if len(parts) != len(files) or set(given) - set(by_start) or len(given) < len(files):
            raise BusinessRuleError("Say for each file which quarter it is for, each quarter once.")
        for p in Period.each(QUARTER, period.start, period.end):
            part = StagedPart(staged=imp, label=p.label, period_type=p.type, period_start=p.start, period_end=p.end)
            if str(p.start) in given:
                _attach(part, given[str(p.start)])
            else:
                part.save()
    else:
        for f in files:
            _attach(StagedPart(staged=imp, label=f.name[:60]), f)
    staging.process(imp)
    audit_event(imp, "gst_import", f"{imp.get_kind_display()} read for {staging.IMPORTERS[kind].for_what(imp)}: {imp.original_name}"[:1000])
    return imp


def _sheets_of(reg, form, period, kind) -> StagedImport:
    """The sheets to type purchases into. Those of the month that are not finished yet are opened again, not begun anew."""
    GstRegistration.objects.select_for_update().get(pk=reg.pk)  # two at once: one of them makes it
    imp = StagedImport.objects.filter(registration=reg, kind=kind, form=form, period_start=period.start, period_end=period.end, status="parsed").first()
    if imp is None:
        imp = _new(reg, form, period, kind, "FILE", typed.LABEL)
        imp.save()
        staging.process(imp)
        audit_event(imp, "gst_import", f"Sheets opened to type in the purchases of {period.label}")
    return imp


def _from_workbook(reg, period, f) -> StagedImport:
    """The lines of a workbook on the sheets for typing. Lines that are there already, not taken into the books yet, stay."""
    check_size(f)
    imp = _sheets_of(reg, BOOKS, period, typed.KIND)
    there = list(imp.items.all())
    changes = books.read(imp, f.name, f.read(), {s: max((i.sort_order for i in there if i.data["sheet"] == s), default=0) for s in typed.SHEETS})
    _edit(imp, changes, note=f"From {f.name}"[:200])
    audit_event(imp, "gst_import", f"Purchases of {period.label} from the workbook {f.name}"[:1000])
    return imp


@transaction.atomic
def add_file(imp: StagedImport, part_id: int, f) -> StagedImport:
    """The file of a quarter that was missing. The figures are added up again; changes made before stay in the log."""
    _open_for_work(imp, ("parsed", "refused", "failed", "waiting"))
    part = imp.parts.filter(pk=part_id).first()
    if part is None:
        raise BusinessRuleError("This part is not in the import.", status_code=404)
    kept = _typed(imp)
    _attach(part, f)
    imp.status = "parsed"
    staging.process(imp)
    _type_again(imp, kept)
    audit_event(imp, "gst_import", f"File for {part.label} added: {f.name}"[:1000])
    return imp


def _open_for_work(imp: StagedImport, states=("parsed",)):
    if imp.status not in states:
        raise BusinessRuleError({"posted": "This import is in the return already.", "discarded": "This import was discarded."}.get(imp.status, f"Not now: {imp.get_status_display().lower()}. {imp.error}".strip()))


# ---------------------------------------------------------------- the columns of a register

@transaction.atomic
def columns(imp: StagedImport, changes: list[dict] = (), sheet: str = "", row: int | None = None, go: bool = False, back: bool = False) -> StagedImport:
    """changes: what columns are (mapping.decide). sheet, row: where the headings are. go: the assignment is right, take the
    invoices. back: assign again; what was typed in the grid is typed again afterwards."""
    if imp.kind not in boards.REGISTERS:
        raise BusinessRuleError("This import has no columns to assign.")
    _open_for_work(imp, ("columns", "parsed", "refused"))
    if imp.status == "parsed" and (changes or sheet or row or back):
        imp.layout = {**imp.layout, "typed": _typed(imp)}
        imp.items.all().delete()
        imp.ledger_map, imp.status = None, "columns"
        imp.save()
        audit_event(imp, "gst_columns", "The columns are assigned again.")
    if sheet or row:
        imp.layout = {**imp.layout, **({"sheet": sheet, "row_by_hand": False} if sheet else {}), **({"row": int(row), "row_by_hand": True} if row else {})}
        imp.ledger_map = None
        staging.process(imp)
        audit_event(imp, "gst_columns", f"Headings: sheet '{imp.layout.get('sheet')}', row {imp.layout.get('row')}.")
    if changes:
        before = {e["column"]: e for e in imp.layout["columns"]}
        now = mapping.decide(imp.layout["columns"], changes, imp.layout["rates"], imp.kind)
        _log(imp, [(f"column {e['column']}"[:100], _assigned(before[e["column"]], imp.kind), _assigned(e, imp.kind), "") for e in now if _assigned(e, imp.kind) != _assigned(before[e["column"]], imp.kind)])
        imp.layout = {**imp.layout, "columns": now}
        imp.save()
    if go:
        if imp.status != "columns":
            raise BusinessRuleError(imp.error or "The columns are assigned already.")
        held = mapping.keep(imp, imp.layout["columns"])
        imp.ledger_map = held
        imp.save()
        kept = imp.layout.pop("typed", {})
        staging.process(imp)
        _type_again(imp, kept)
        audit_event(imp, "gst_columns", f"Columns as in version {held.version} of the client's assignment ({held.change}).")
    return imp


def _assigned(e: dict, kind: str) -> str:
    said = dict(mapping.targets(kind)).get(e["to"], "")
    return f"{said}, {e['rate']}{'%' if e['rate'] != NA else ''}" if said and e["to"] in mapping.WITH_RATE and e["rate"] else said


def _typed(imp: StagedImport) -> dict:
    """What the preparer entered in the grid, to be entered again when the lines are made anew."""
    return {i.key: {"doc": i.data.get("doc", ""), "cells": i.data.get("typed", {}), "formulas": i.data.get("formulas", {}) if i.kind == SUM else {}, "data": i.data if i.kind == SUM else {}, "late": bool(i.data.get("late")), "dropped": i.dropped}
            for i in imp.items.all() if i.corrected or i.dropped or i.data.get("late")}


def _type_again(imp: StagedImport, kept: dict):
    if not kept:
        return
    items = {i.key: i for i in imp.items.all()}
    by_doc = defaultdict(list)
    for i in items.values():
        by_doc[i.data.get("doc")].append(i)
    touched = {}
    for key, was in kept.items():
        mine = items.get(key)
        if was["data"] and mine is None and imp.kind in boards.REGISTERS:
            StagedItem.objects.create(staged=imp, key=key, kind=SUM, label=key, data=was["data"], corrected=True, dropped=was["dropped"], sort_order=len(items))
            continue
        if was["data"] and mine is not None:
            mine.data = {**mine.data, "formulas": was["formulas"], "typed": was["cells"]}
            mine.corrected, mine.dropped = True, was["dropped"]
            touched[key] = mine
            continue
        for i in by_doc.get(was["doc"], []):
            cells = {c: v for c, v in was["cells"].items() if i is mine or c in tally.VOUCHER}
            if cells or was["late"]:
                i.data = _with(i.data, cells)
                i.data["late"] = was["late"] or bool(i.data.get("late"))
                i.corrected = i.corrected or bool(cells)
                touched[i.key] = i
        if mine is not None and was["dropped"]:
            mine.dropped = True
            touched[key] = mine
    StagedItem.objects.bulk_update(touched.values(), ["data", "corrected", "dropped"], batch_size=500)


# ---------------------------------------------------------------- changing cells

def _log(imp: StagedImport, changes: list[tuple[str, str, str, str]]):
    """[(line and column, before, after, note)]. Kept with the import, because lines are made anew when columns are assigned again."""
    user = get_current_user()
    AuditLog.objects.bulk_create([AuditLog(model=imp._meta.label, record_id=str(imp.pk), field=place[:100], old_value=old or None, new_value=new or None, action="update", note=note, user=user) for place, old, new, note in changes], batch_size=1000)


def _with(data: dict, cells: dict) -> dict:
    """The data of a line after cells were typed: a blank takes the cell away, and what was wrong with a column is over."""
    now = {k: v for k, v in {**data.get("cells", {}), **cells}.items() if v not in ("", None)}
    out = {**data, "cells": now, "typed": {**data.get("typed", {}), **cells}}
    if data.get("problem") and set(cells) & set(data.get("of", [])):
        for name in ("problem", "reason", "todo", "of"):
            out.pop(name, None)
    return out


def can_type(imp: StagedImport, item: StagedItem) -> bool:
    return item.kind == SUM or imp.kind in TYPED or imp.kind == "GSTR1_JSON" and imp.origin == "FILE"


def edit(imp: StagedImport, changes: list[dict]) -> StagedImport:
    """changes: [{key, column, value}], or {key, dropped} to leave a line out, or {key, late} to take one of an earlier period."""
    with transaction.atomic():
        return _edit(imp, changes)


def _edit(imp, changes, note="") -> StagedImport:
    _open_for_work(imp)
    needs_sums = any(str(c.get("key", "")).startswith("sum:") for c in changes)
    items = Board(imp).judge().items if needs_sums and imp.kind in boards.REGISTERS else list(imp.items.all())
    by_key, by_doc = {i.key: i for i in items}, defaultdict(list)
    for i in items:
        if i.data.get("doc"):
            by_doc[i.data["doc"]].append(i)
    reader, touched, log, sheets_ = _Reader(imp), {}, [], imp.kind == typed.KIND
    names, given = typed.suppliers(imp) if sheets_ else {}, defaultdict(set)
    for ch in changes:
        given[ch.get("key")].add(ch.get("column"))
    for ch in changes:
        item = by_key.get(ch.get("key"))
        if item is None and sheets_ and "column" in ch:  # a line begins with the first cell that is typed in it
            item = by_key[ch["key"]] = typed.new_item(imp, str(ch["key"]))
        if item is None:
            raise BusinessRuleError(f"Line '{ch.get('key')}' is not in this import any more. Open it again.", status_code=404)
        name = item.data.get("cells", {}).get("doc_no") or item.label
        for flag in ("dropped", "late"):
            if flag in ch:
                now = bool(ch[flag])
                mine = [item] if flag == "dropped" and item.kind == SUM or not item.data.get("doc") else by_doc[item.data["doc"]]
                for i in mine:
                    was = i.dropped if flag == "dropped" else bool(i.data.get("late"))
                    if was != now:
                        if flag == "dropped":
                            i.dropped = now
                        else:
                            i.data = {**i.data, "late": now}
                        touched[i.key] = i
                        log.append((f"{i.key} {flag}", "Yes" if was else "No", "Yes" if now else "No", f"{name}: {'left out' if flag == 'dropped' else 'taken although it is of an earlier period'}" if now else f"{name}: back"))
        if "column" not in ch:
            continue
        if not can_type(imp, item):
            raise BusinessRuleError("This is what the portal holds, so nothing is changed in it here. Leave the line out, or take it in and change it in the return.")
        column, value = str(ch["column"]), entries.writable(ch.get("value"))
        if item.kind == SUM:
            log += [(f"{item.key} {c}", old, new, note or name) for c, old, new in _formula(item, column, value)]
            touched[item.key] = item
            continue
        try:
            value = reader.read(item, column, value)
        except BusinessRuleError as exc:
            if "where" in ch:  # of a workbook: say which cell it is
                raise BusinessRuleError(f"{ch['where']}: {exc}") from None
            raise
        if sheets_:
            for name, now in ({column: value} | typed.follow(names, item, column, value, given[item.key])).items():
                was = str(cells_of(item).get(name, ""))
                if was != now:
                    item.data, item.corrected = _with(item.data, {name: now}), True
                    log.append((f"{item.key} {name}", was, now, note or cells_of(item).get("doc_no") or item.key))
                    touched[item.key] = item
            continue
        same = by_doc.get(item.data.get("doc"), [item]) if _of_document(imp, item, column) else [item]
        for i in same:
            old = cells_of(i).get(column, "")
            if old == value:
                continue
            log.append((f"{i.key} {column}", str(old), value, note or name))
            i.data, i.corrected = _with(i.data, {column: value}), True
            touched[i.key] = i
    new = [i for i in touched.values() if i.pk is None]
    if sheets_:
        empty = [i for i in touched.values() if not cells_of(i)]
        StagedItem.objects.filter(pk__in=[i.pk for i in empty if i.pk]).delete()
        touched = {i.key: i for i in touched.values() if cells_of(i)}
        StagedItem.objects.bulk_create([i for i in new if cells_of(i)], batch_size=500)
    else:
        for i in new:
            i.save()
    StagedItem.objects.bulk_update([i for i in touched.values() if i not in new], ["data", "corrected", "dropped"], batch_size=500)
    _log(imp, log)
    if touched:
        imp.save()
    return imp


def _of_document(imp, item, column: str) -> bool:
    """Whether a column is the same for every line of the document."""
    if imp.kind in boards.REGISTERS:
        return column in tally.VOUCHER
    grid = GRIDS.get(item.data["dest"])
    return grid is not None and any(c.name == column and not c.of_line for c in grid.columns)


def _formula(item: StagedItem, column: str, value) -> list[tuple[str, str, str]]:
    held = dict(item.data.get("formulas", {}))
    if column not in held:
        raise BusinessRuleError("Only the amounts of this row can be changed. The rest says which invoices it adds up.")
    new = " ".join(str(value if value is not None else "").split())
    if not new.startswith("="):
        try:
            n = sheets.number(new)
        except ValueError as exc:
            raise BusinessRuleError(f"{exc}. A formula begins with =.", code="formula") from None
        new = f"{n:f}" if n is not None else "0"
    going = {column: new}
    if column == "taxable_value" and new.startswith("="):  # the taxes of the same invoices go with them, where they were added up the same way
        going |= {c: new for c, f in held.items() if c != column and f == held[column]}
    out = [(c, held[c], new) for c in going if held[c] != new]
    item.data = {**item.data, "formulas": {**held, **going}}
    item.corrected = True
    return out


class _Reader:
    """What was typed in a cell -> the text that is kept."""
    def __init__(self, imp: StagedImport):
        self.imp, self.back = imp, workbook._Back(imp)
        self.kinds = {dest: {c["name"]: c for c in columns_of(imp, dest)} for dest in ({""} if imp.kind in boards.REGISTERS else typed.SHEETS if imp.kind == typed.KIND else GRIDS)}

    def read(self, item, column: str, value) -> str:
        c = self.kinds["" if self.imp.kind in boards.REGISTERS else item.data.get("sheet") or item.data["dest"]].get(column)
        if c is None or c["read_only"]:
            raise BusinessRuleError(f"'{column}' cannot be changed here.")
        text = " ".join(str(value if value is not None else "").split())
        if text == "":
            return ""
        try:
            if c["options"]:
                found = lists.stored(lists.STATE, text) if c["kind"] == "state" else next((o["value"] for o in c["options"] if text.lower() in (o["value"].lower(), o["label"].lower())), None)
                if found is None:
                    raise ValueError(f"'{text}' is not one of the list")
                return found
            kind = c["kind"]
            if kind == "rate":
                return NA if text.upper() == NA and self.imp.kind in boards.REGISTERS else f"{sheets.number(text.rstrip('%')).normalize():f}"
            if kind == "state":
                return lists.stored(lists.STATE, text) or _not_a_state(text)
            if kind in ("amount", "quantity", "number"):
                return f"{sheets.number(text):f}"
            if kind == "date":
                return sheets.day(text).isoformat()
            if kind == "yesno":
                if text.lower() not in (*YES, "no", "n"):
                    raise ValueError("Yes or No")
                return "yes" if text.lower() in YES else "no"
        except (ValueError, AttributeError) as exc:
            raise BusinessRuleError(f"{c['label']}: {exc}." if str(exc) else f"{c['label']}: '{text}' is not understood.") from None
        if kind == "gstin":
            return gst_number.normalise(text)
        return text.upper() if column == "doc_no" else text[:200]


def _not_a_state(text: str):
    raise ValueError(f"'{text}' is not a state")


@transaction.atomic
def usual(imp: StagedImport, columns_: list[str] | None = None) -> tuple[StagedImport, int]:
    """Fills the columns that are still blank with what an ordinary invoice has. Only because the preparer asked for it."""
    if imp.kind not in boards.REGISTERS:
        raise BusinessRuleError("This is for the registers only.")
    _open_for_work(imp)
    changes, sold = [], imp.kind == "TALLY_SALES"
    turned = set() if sold else typed.by_reverse_charge(imp.registration)
    for i in imp.items.all():
        if i.kind == SUM or i.dropped or i.data.get("final"):
            continue
        cells = cells_of(i)
        for column, value in routing.usual(cells, imp.registration.state_code, sold).items():
            if column == "reverse_charge" and turned and cells.get("doc_date") and typed.number_of(cells["counterparty_gstin"], cells.get("doc_no", ""), dt.date.fromisoformat(cells["doc_date"])) in turned:
                value = "yes"  # GSTR-2B says so
            if not columns_ or column in columns_:
                changes.append({"key": i.key, "column": column, "value": value})
    if changes:
        _edit(imp, changes, "The usual value, on the preparer's request")
    return imp, len(changes)


@transaction.atomic
def discard(imp: StagedImport) -> StagedImport:
    staging.discard(imp)
    audit_event(imp, "gst_import", "Discarded")
    return imp


# ---------------------------------------------------------------- the grid

NAMES = {"taxable_value": "Taxable value", "igst": "IGST", "cgst": "Central Tax", "sgst": "State Tax", "cess": "Cess", "nil_rated": "Nil Rated", "non_gst": "Non-GST", "exempted": "Other Exempted"}


def _column(name, label, kind="text", options=(), read_only=False, asked=False, hint="") -> dict:
    return {"name": name, "label": label, "kind": kind, "options": [{"value": v, "label": s} for v, s in options], "read_only": read_only, "asked": asked, "hint": hint}


def columns_of(imp: StagedImport, dest: str) -> list[dict]:
    """The columns of the lines of an import that go to one place."""
    if imp.kind in boards.REGISTERS:
        sold, rates = imp.kind == "TALLY_SALES", [NA, *(imp.layout.get("rates") or [])]
        who = "Customer" if sold else "Supplier"
        return [_column("doc_no", "Invoice No."), _column("doc_date", "Invoice Date", "date"), _column("counterparty_name", f"{who} Name"), _column("counterparty_gstin", "GSTIN", "gstin"), _column("invoice_value", "Invoice value", "amount"),
                _column("gst_rate", "Tax Rate (%)", "rate", [(r, NA if r == NA else f"{r}%") for r in rates]), *(_column(n, NAMES[n], "amount") for n in AMOUNTS[:-1]), _column("cess", "Cess", "amount", asked=True),
                _column("reverse_charge", ASKED["reverse_charge"], "yesno", [("yes", "Yes"), ("no", "No")], asked=True, hint=f"Does the {'customer' if sold else 'client'} pay the tax? The register does not say it"),
                *([_column("supply_type", ASKED["supply_type"], "choice", lists.supply_kinds(), asked=True, hint="Export, SEZ and deemed export come before the GSTIN. Without a rate of tax: nil rated, non-GST or exempted")] if sold else []),
                _column("place_of_supply", ASKED["place_of_supply"], "state", _states(imp), asked=True), *([_column("ecom_gstin", "E-com GSTIN", "gstin")] if sold else [])]
    if imp.kind == typed.KIND:
        return typed.columns(imp, dest, _column, _states(imp))
    if dest in GRIDS:
        g, out = GRIDS[dest], []
        for c in g.columns:
            if c.read_only and c.name != "supply_kind" or c.kind == "action" or c.name == "span" and imp.period_type != QUARTER or c.name == "supplied_to" and not rules.applies("hsn_by_customer", imp.period_end) and imp.form != "GSTR9":
                continue
            options = _states(imp) if c.kind == "state" else forms.kinds_of(g, c) if c.kind == "choice" else [("yes", "Yes"), ("no", "No")] if c.kind == "yesno" else _spans(imp) if c.kind == "span" else ()
            out.append(_column("item" if c.name == "item_id" else c.name, c.label, c.kind, options, read_only=c.name == "supply_kind"))
        if imp.kind == "GSTR1_JSON" and g.table in ("B2B", "EXP", "CDNR", "CDNUR"):
            out.append(_column("irn", "IRN", read_only=True))
        return out
    if imp.form == "IMS":
        yes_no = [("yes", "Yes"), ("no", "No")]
        return [_column("doc_kind", "Document", "choice", GstImsDocument.KINDS), _column("counterparty_gstin", "Supplier GSTIN", "gstin"), _column("doc_no", "No."), _column("doc_date", "Date", "date"), _column("invoice_value", "Value", "amount"), *(_column(n, NAMES[n], "amount") for n in AMOUNTS),
                _column("place_of_supply", "State of supply", "state", _states(imp)), _column("source_form", "Source form"), _column("declared_in", "Period of it"), _column("filed", "Filed by the supplier", "yesno", yes_no), _column("there", "Action on the portal", "choice", GstImsDocument.ACTIONS),
                _column("amended", "Amendment", "yesno", yes_no), _column("original_no", "Original No.")]
    if imp.form in STATEMENTS:
        return [_column("doc_kind", "Document", "choice", GstInwardDocument.KINDS), _column("counterparty_name", "Supplier"), _column("counterparty_gstin", "Supplier GSTIN", "gstin"), _column("doc_no", "No."), _column("doc_date", "Date", "date"), _column("invoice_value", "Value", "amount"),
                _column("gst_rate", "Tax Rate (%)", "rate"), *(_column(n, NAMES[n], "amount") for n in AMOUNTS), _column("place_of_supply", "State of supply", "state", _states(imp)), _column("reverse_charge", "Reverse Charge", "yesno", [("yes", "Yes"), ("no", "No")]), _column("supply_type", "Supply Type", "choice", lists.pairs(lists.NOTE_SUPPLY)),
                *([_column("itc_available", "Credit available", "choice", [("Y", "Yes"), ("N", "No"), ("T", "Temporary")]), _column("itc_reason", "Why not")] if imp.form == "GSTR2B" else []), _column("supplier_filed_on", "Filed by the supplier on", "date"),
                _column("amended", "Amendment", "yesno", [("yes", "Yes"), ("no", "No")]), _column("original_no", "Original No.")]
    return [_column("description", "Line of the form"), *(_column(n, NAMES[n], "amount") for n in AMOUNTS)]


def _states(imp) -> list[tuple[str, str]]:
    return lists.pairs(lists.STATE)


def _spans(imp) -> list[tuple[str, str]]:
    return [(v, k.title()) for k, v in workbook._Back(imp).spans.items()]


def head(imp: StagedImport) -> dict:
    """One import in a list."""
    period = period_of(imp)
    return {"id": imp.id, "kind": imp.kind, "kind_label": imp.get_kind_display(), "form": imp.form, "form_label": FORM_NAMES.get(imp.form, "Purchases in the books"), "registration": imp.registration_id, "gstin": imp.registration.gstin, "client": imp.client_id, "client_name": imp.client.name if imp.client else "",
            "period": period.label, "on": period.end, "type": period.type, "origin": imp.origin, "origin_label": typed.LABEL if imp.kind == typed.KIND else FROM_PORTAL if imp.origin == "PORTAL" else FROM_FILE, "typed": imp.kind == typed.KIND, "name": imp.original_name, "status": imp.status, "status_label": imp.get_status_display(), "error": imp.error,
            "created_at": imp.created_at, "by": imp.created_by.username if imp.created_by_id else "", "left": len(imp.exceptions), "outcome": imp.outcome, "return": imp.ret_id}


def payload(imp: StagedImport, tab: str = "", keep: list[str] = ()) -> dict:
    """keep: lines that stay in sight under this tab although they belong under another one by now, because they were just
    changed there. Otherwise a line is gone from under the cursor with the last cell that was missing."""
    out = {**head(imp), "notice": staging.IMPORTERS[imp.kind].notice(imp) if imp.status in ("parsed", "posted") else "", "exceptions": imp.exceptions, "reasons": staging.REASONS,
           "parts": [{"id": p.id, "label": p.label, "name": p.original_name, "here": p.read_at is not None, "error": p.error, "asked": p.request_id} for p in imp.parts.all()], "step": {"columns": "columns", "refused": "columns" if imp.kind in boards.REGISTERS else "stopped", "parsed": "rows", "posted": "report"}.get(imp.status, "stopped")}
    if imp.kind in boards.REGISTERS and imp.status in ("columns", "refused"):
        out["columns"] = _columns_payload(imp)
    if imp.status == "parsed":
        out.update(_rows_payload(imp, tab, set(keep)))
    out["sections"] = [{"name": s, "label": s or "Every line", "headings": h} for s, h in (imp.layout.get("sections") or {}).items()]
    return out


def _columns_payload(imp) -> dict:
    at, held = imp.layout, mapping.latest(imp.client_id, imp.kind)
    entries = at.get("columns") or []
    open_ = mapping.undecided(entries)
    return {"sheets": at.get("sheets", []), "sheet": at.get("sheet", ""), "row": at.get("row", 1), "found": at.get("found", False), "by_hand": at.get("row_by_hand", False), "preview": at.get("preview", []), "no_gstin": at.get("no_gstin", False), "setting": mapping.SETTING,
            "entries": [{**e, "sample": (at.get("samples") or {}).get(e["column"], ""), "needs_rate": e["to"] in mapping.WITH_RATE} for e in entries], "to": [{"value": v, "label": s} for v, s in mapping.targets(imp.kind)], "rates": [NA, *(at.get("rates") or [])],
            "undecided": open_, "missing": mapping.missing(entries, imp.kind) if entries else [], "saved": {"version": held.version, "change": held.change, "at": held.created_at, "by": held.created_by.username if held.created_by_id else ""} if held else None}


def _row(imp, b: Board, i: StagedItem) -> dict:
    unit, cells, sold = b.of.get(id(i)), i.worked or cells_of(i), imp.kind == "TALLY_SALES"
    wrong = i.verdict.problem or (unit.problem if unit else "")
    ask = routing.open_questions(cells, sold) if imp.kind in boards.REGISTERS and i.kind != SUM and not i.dropped and not i.verdict.final else []
    day = cells.get("doc_date", "")
    if imp.kind == typed.KIND:
        late = [f"Dated before {b.period.label}: taken as an invoice that came late."] if re.fullmatch(r"\d{4}-\d\d-\d\d", day) and day < imp.period_start.isoformat() else []
        return {"key": i.key, "kind": i.kind, "cells": cells, "formulas": None, "raw": [], "used": [], "doc": i.data.get("doc", ""), "problem": wrong, "todo": i.verdict.todo if wrong else "", "reason": i.verdict.reason, "final": False, "asked": typed.missing(i), "dropped": False, "late": False, "can_late": False, "typed": [],
                "place": i.data["sheet"], "state": unit.state if unit and not wrong else "", "changes": unit.changes if unit and unit.state == DIFFERS else [], "notes": [*late, *(unit.warnings if unit else [])], "goes_to": ""}
    return {"key": i.key, "kind": i.kind, "cells": cells, "formulas": i.data.get("formulas") or None, "raw": i.data.get("raw", []) if i.kind != SUM or imp.kind == "GSTR4A_EXCEL" else sorted({n for x in b.rows_of.get(i.key, []) for n in x.data.get("raw", [])}) if b.register else [],
            "used": sorted(getattr(i, "used", ())), "doc": i.data.get("doc", ""), "problem": wrong, "todo": i.verdict.todo if i.verdict.problem else "", "reason": i.verdict.reason, "final": i.verdict.final, "asked": ask, "dropped": i.dropped,
            "late": bool(i.data.get("late")), "can_late": bool(imp.kind in boards.REGISTERS and re.fullmatch(r"\d{4}-\d\d-\d\d", day) and day < imp.period_start.isoformat() and not i.data.get("late")), "typed": sorted({*i.data.get("typed", {})}) if i.kind != SUM else ["formulas"] if i.corrected else [],
            "place": b.place(i), "state": unit.state if unit and not wrong else "", "changes": unit.changes if unit and unit.state == DIFFERS else [], "notes": unit.warnings if unit else [], "goes_to": b.target.label(i.verdict.dest) if i.verdict.dest and i.verdict.dest in GRIDS else ""}


def _rows_payload(imp, tab: str, keep: set[str] = frozenset()) -> dict:
    b = Board(imp).judge()
    parties = defaultdict(set)
    for i in b.items:
        c = cells_of(i)
        if c.get("doc_no") and not i.dropped and imp.kind in SALES_KINDS:
            parties[c["doc_no"]].add(i.data.get("doc"))
    used = {no for no, docs in parties.items() if len(docs) > 1}
    places = defaultdict(list)
    for i in b.items:
        places[b.place(i)].append(i)
    order = [d for d in (*GRIDS, BOOKS, *STATEMENTS) if d in places] + sorted(d for d in places if d.startswith("9."))
    if any(d.startswith("9.") for d in order):
        places = {**{k: v for k, v in places.items() if not k.startswith("9.")}, "9": [i for d in order for i in places[d]]}
        order = ["9"]
    if b.typed:
        order = list(typed.SHEETS)
    name = lambda d: typed.SHEETS[d] if b.typed else "Figures of the annual return" if d == "9" else b.target.label(d)  # noqa: E731
    tabs = [{"key": FIX, "label": "To be corrected or filled in", "count": len(places.get(FIX, []))}] if places.get(FIX) else []
    tabs += [{"key": d, "label": name(d), "count": sum(1 for i in places[d] if i.kind == SUM or not (b.register and d in boards.SUMMED))} for d in order]
    tabs += [{"key": OUT, "label": "Not taken in", "count": len(places[OUT])}] if places.get(OUT) else []
    if tab and keep and all(t["key"] != tab for t in tabs):
        tabs.insert(0, {"key": tab, "label": "To be corrected or filled in" if tab == FIX else "Not taken in" if tab == OUT else name(tab), "count": 0})
    chosen = tab if any(t["key"] == tab for t in tabs) else tabs[0]["key"] if tabs else ""
    blocks = []
    mine = places.get(chosen, [])
    if keep:
        there = {id(i) for i in mine}
        mine = [i for i in b.items if id(i) in there or i.key in keep and i.kind != SUM]
    sums, lines = [i for i in mine if i.kind == SUM], [i for i in mine if i.kind != SUM]
    if sums:
        dest = sums[0].data["dest"] if chosen in (FIX, OUT) else chosen
        columns_ = [{**c, "read_only": c["name"] not in (sums[0].data.get("formulas") or {})} for c in _grid_columns(imp, dest) if c["name"] not in ("span", "item", "quantity")]
        blocks.append({"key": "sums", "title": "Added up, as it goes into the return", "editable": True, "formulas": True, "columns": columns_, "rows": [_row(imp, b, i) for i in sorted(sums, key=lambda i: i.key)], "total": _total(sums, columns_)})
    by_dest = defaultdict(list)
    if b.typed:
        by_dest[chosen] = lines
        lines = []
    for i in lines:
        by_dest["" if b.register else i.data["dest"] if chosen in (FIX, OUT) else chosen].append(i)
    for dest, those in by_dest.items():
        rows = [_row(imp, b, i) for i in those]
        for r in rows:
            if r["cells"].get("doc_no") in used:
                r["notes"] = [*r["notes"], "This number is in the file for more than one invoice."]
        blocks.append({"key": dest or "lines", "title": "The invoices that go into it" if sums and b.register else name(dest) if dest and chosen in (FIX, OUT) else "", "editable": b.typed or can_type(imp, those[0]), "formulas": False, "sheet": {"prefix": f"{dest}:", "most": typed.MOST} if b.typed else None, "columns": columns_of(imp, dest), "rows": rows, "total": _total(those, columns_of(imp, dest))})
    open_ = Counter(q for i in b.items if b.register and i.kind != SUM and not i.dropped and not i.verdict.final for q in routing.open_questions(cells_of(i), imp.kind == "TALLY_SALES"))
    going = preview(b)
    left = staging.IMPORTERS[imp.kind].more_exceptions(imp, b)
    return {"tabs": tabs, "tab": chosen, "blocks": blocks, "asked": [{"name": k, "label": ASKED[k], "count": n} for k, n in open_.items()], "going": going, "will_report": left, "by_table": _by_table(b),
            # a statement that the portal made anew takes the place of the one before
            "can_overwrite": bool(going["replaces"]), "defaults": {"overwrite": imp.kind in PORTALS_WORD, "clear": imp.kind in PORTALS_WORD}, "return": b.ret.pk if b.ret is not None else None}


def _total(items, columns_) -> dict:
    """Of the amounts, without the lines that are left out; the value of an invoice once, however many rates it has."""
    out = {}
    for c in columns_:
        if c["kind"] != "amount":
            continue
        seen, n = set(), Decimal(0)
        for i in items:
            doc = i.data.get("doc")
            if i.dropped or c["name"] == "invoice_value" and doc and doc in seen:
                continue
            seen.add(doc)
            n += amount(i.worked or cells_of(i), c["name"])
        out[c["name"]] = n
    return out


def _grid_columns(imp, dest):
    return columns_of(StagedImport(kind="GST_EXCEL", form=imp.form, period_type=imp.period_type, period_start=imp.period_start, period_end=imp.period_end, layout={}), dest)


def _by_table(b: Board) -> list[dict]:
    n = Counter((u.dest if not u.dest.startswith("9.") else "9", u.state) for u in b.ready())
    dests = dict.fromkeys(d for d, _ in n)
    return [{"dest": d, "label": "Figures of the annual return" if d == "9" else b.target.label(d), "new": n[d, NEW], "same": n[d, "SAME"], "differs": n[d, DIFFERS]} for d in dests]


def records(imp: StagedImport, section: str = "") -> dict:
    """The document as it came. Nothing here can be changed."""
    rows = StagedRecord.objects.filter(staged=imp, section=section).select_related("part")
    return {"section": section, "headings": (imp.layout.get("sections") or {}).get(section, []), "rows": [{"number": r.number, "part": r.part.label if r.part_id else "", "cells": r.data["row"]} for r in rows]}


def change_log(imp: StagedImport) -> list[dict]:
    """Every change between reading and commit: who, when, where, from what to what."""
    found = AuditLog.objects.filter(model=imp._meta.label, record_id=str(imp.pk)).filter(field__regex=r"^(\*$|column |.* )").select_related("user").order_by("timestamp", "id")
    names = NAMES | ASKED | {"doc_no": "Invoice No.", "doc_date": "Invoice Date", "counterparty_name": "Name", "counterparty_gstin": "GSTIN", "invoice_value": "Invoice value", "gst_rate": "Tax Rate", "dropped": "Left out", "late": "Taken although of an earlier period"}
    out = []
    for a in found:
        line, _, column = a.field.rpartition(" ") if a.field != "*" and not a.field.startswith("column ") else ("", "", a.field)
        out.append({"at": a.timestamp, "user": a.user.username if a.user_id else "", "line": line, "what": a.note if a.field != "*" else "", "column": "" if a.field == "*" else names.get(column, column.replace("_", " ")), "old": a.old_value or "", "new": a.new_value or "", "note": a.note if a.field == "*" else ""})
    return out


def documents(reg: GstRegistration, source: str, period: Period) -> dict:
    """Purchases of the books, GSTR-2A or GSTR-2B of one period, as they were taken in."""
    if source not in dict(GstInwardDocument.SOURCES):
        raise BusinessRuleError("source: BOOKS, GSTR2A or GSTR2B.")
    rows, total = [], dict.fromkeys(AMOUNTS, 0)
    for d in GstInwardDocument.objects.filter(registration=reg, source=source, period_start=period.start, period_end=period.end).prefetch_related("lines"):
        sign = -1 if d.doc_kind == "CN" else 1
        for x in d.lines.all():
            for n in AMOUNTS:
                total[n] += sign * getattr(x, n)
        rows.append({"id": d.id, "kind": d.get_doc_kind_display(), "supplier": d.supplier_name, "gstin": d.supplier_gstin, "no": d.doc_no, "date": d.doc_date, "value": d.invoice_value, "state": d.place_of_supply, "reverse_charge": d.reverse_charge, "amended": d.amended, "original_no": d.original_no,
                     "credit": d.get_itc_available_display() if d.itc_available else "", "why": d.itc_reason, "filed_on": d.supplier_filed_on, "lines": [{"rate": x.gst_rate, **{n: getattr(x, n) for n in AMOUNTS}} for x in d.lines.all()]})
    return {"source": source, "label": dict(GstInwardDocument.SOURCES)[source], "period": period.label, "rows": rows, "total": total, "note": "Credit notes are subtracted." + (" Which of them are in GSTR-2B is under 'Only in GSTR-2A'." if source == "GSTR2A" else "")}


def inward(reg: GstRegistration, period: Period) -> list[dict]:
    """The lists of purchases that belong to a screen: the books for a month, GSTR-2A for a year."""
    source = "GSTR2A" if period.type == "YEAR" else BOOKS
    n = GstInwardDocument.objects.filter(registration=reg, source=source, period_start=period.start, period_end=period.end).count()
    return [{"source": source, "label": dict(GstInwardDocument.SOURCES)[source], "on": period.end, "period": period.label, "count": n, "imports": offers(reg, source, period)}]
