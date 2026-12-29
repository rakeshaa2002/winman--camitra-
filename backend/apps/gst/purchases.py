"""
Purchases typed into their table: a new one in the empty row at its end, other figures in a row of the books, a row taken out.

A row is written as soon as it is complete, and matched with GSTR-2B again. One that is not complete yet is not kept: it comes
back with what is filled in by itself and with what is still missing. A row of GSTR-2B is never changed here.
"""
from __future__ import annotations

import re
from decimal import Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

from . import entries, lists, matching, preferences, reconcile
from . import gstin as gst_number
from .models import GstInwardDocument, GstReconRow, GstSupplier
from .periods import MONTH, Period
from .reconcile import AMOUNTS, BOOKS, P_NOTES, P_RC

MOST = 2000  # rows at once: more is a file, and is imported
NEEDED = {"supplier_gstin": "GSTIN", "doc_no": "Invoice No.", "doc_date": "Invoice Date", "taxable_value": "Taxable value"}
OF_NOTES = {"doc_no": "Note No.", "doc_date": "Note Date", "invoice_value": "Note Value"}
HEAD = {"supplier_name": "counterparty_name", "supplier_gstin": "counterparty_gstin", "doc_no": "doc_no", "doc_date": "doc_date", "doc_kind": "doc_kind", "invoice_value": "invoice_value", "place_of_supply": "place_of_supply", "supply_type": "supply_type"}
LINE = ("gst_rate", *AMOUNTS)
TYPED = (*HEAD, *LINE)
SAID = ("availability", "remarks")  # what is said about a purchase: kept with it until there is a row of the reconciliation
READ = (*TYPED, *SAID)
NOTE_KIND = {"C": "CN", "D": "DN"}  # how DD-22 stores them, and how a document does
NEW = re.compile(r"new\d{1,5}")


def note_kinds() -> list[tuple[str, str]]:
    return [(NOTE_KIND[v], label) for v, label in lists.pairs(lists.NOTE) if v in NOTE_KIND]


def supplier_list(reg) -> list[dict]:
    """DD-13. Choosing one fills the GSTIN; the state of supply is where the client receives the goods."""
    state = lists.said(lists.STATE, reg.state_code)
    return [{"value": name, "label": name, "note": gstin, "fills": {"supplier_name": name, "supplier_gstin": gstin, "place_of_supply": state}} for name, gstin in GstSupplier.objects.filter(client=reg.client_id).exclude(gstin="").order_by("name").values_list("name", "gstin")]


def _label(name: str, table: str) -> str:
    return (OF_NOTES if table == P_NOTES else {}).get(name) or NEEDED.get(name) or {"availability": "ITC Availability", "remarks": "Remarks", "doc_kind": "Type of document", "supplier_name": "Supplier Name", "place_of_supply": "State of supply", "invoice_value": "Invoice Value", "supply_type": "Supply Type", "gst_rate": "Tax Rate(%)"}.get(name) or matching.NAMES[name]


def _read(name: str, value, table: str, on) -> str:
    """A cell as it was typed or pasted -> as it is kept."""
    from .intake import sheets
    said, label = " ".join(entries.writable(value).split()), _label(name, table)
    if not said:
        return ""
    try:
        if name == "doc_date":
            return sheets.day(said).isoformat()
        if name == "gst_rate" or name in AMOUNTS or name == "invoice_value":
            n = sheets.number(said.rstrip("%"))
            if n is None:
                return ""
            if name == "gst_rate":
                if n not in lists.rates(on):
                    raise ValueError(f"'{said}' is not in the list")
            elif n < 0 and table != P_NOTES:
                raise ValueError("less than nothing. A credit note is entered in Credit / Debit notes")
            n = abs(n)  # a credit note is shown with a minus, and kept without
            return f"{n:f}"
        if name == "place_of_supply":
            code = lists.stored(lists.STATE, said)
        elif name == "supply_type":
            code = lists.stored(lists.NOTE_SUPPLY, said)
        elif name == "availability":
            code = lists.stored(lists.ITC, said)
        elif name == "remarks" and len(said) > reconcile.REMARK:
            raise ValueError(f"at most {reconcile.REMARK} characters")
        elif name == "doc_kind":
            code = next((v for v, text in note_kinds() if said.lower() in (v.lower(), text.lower())), None)
        else:
            return said.replace(" ", "").upper() if name == "supplier_gstin" else said.upper() if name == "doc_no" else said
        if code is None:
            raise ValueError(f"'{said}' is not in the list")
        return code
    except ValueError as exc:
        raise BusinessRuleError(f"{label}: {exc}.{' Choose from the list.' if 'is not in the list' in str(exc) else ''}", code="not_in_list" if "is not in the list" in str(exc) else "invalid") from None


def _shown(cells: dict) -> dict:
    """As the cells of the table have them."""
    out = dict(cells)
    if out.get("place_of_supply"):
        out["place_of_supply"] = lists.said(lists.STATE, out["place_of_supply"])
    return out


def _filled(reg, cells: dict, table: str) -> dict:
    """What a new row says by itself: the supplier of the GSTIN, or the GSTIN of the supplier, the state, the other half of the tax."""
    out = dict(cells)
    of = GstSupplier.objects.filter(client=reg.client_id)
    if out.get("supplier_gstin") and not out.get("supplier_name"):
        out["supplier_name"] = of.filter(gstin=out["supplier_gstin"]).values_list("name", flat=True).first() or ""
    elif out.get("supplier_name") and not out.get("supplier_gstin"):
        found = list(of.filter(name__iexact=out["supplier_name"]).exclude(gstin="").values_list("gstin", flat=True)[:2])
        out["supplier_gstin"] = found[0] if len(found) == 1 else ""
    if out.get("supplier_gstin") and not out.get("place_of_supply"):
        out["place_of_supply"] = reg.state_code
    if table == P_NOTES:
        out.setdefault("supply_type", "R")
    if preferences.fills() and preferences.on(preferences.AUTO_TAX, reg.firm_id, reg.client_id):
        rate, value = out.get("gst_rate"), out.get("taxable_value")
        if rate and value and not any(out.get(h) for h in ("igst", "cgst", "sgst")) and not gst_number.problem(out.get("supplier_gstin", "")):
            out |= _tax(out)
        for one, other in (("cgst", "sgst"), ("sgst", "cgst")):
            if out.get(one) and not out.get(other):
                out[other] = out[one]
    return {k: v for k, v in out.items() if v not in (None, "")}


def _tax(cells: dict) -> dict:
    """The tax at the rate that was typed: in halves where the supplier is in the state the supply is in."""
    cent = Decimal("0.01")
    whole = Decimal(cells["taxable_value"]) * Decimal(cells["gst_rate"]) / 100
    if gst_number.state_of(cells["supplier_gstin"]) == cells.get("place_of_supply"):
        half = (whole / 2).quantize(cent)
        return {"cgst": f"{half:f}", "sgst": f"{half:f}"} if half else {}
    return {"igst": f"{whole.quantize(cent):f}"} if whole.quantize(cent) else {}


def _missing(cells: dict, table: str) -> list[str]:
    names = [*(["doc_kind"] if table == P_NOTES else []), *NEEDED]
    return [n for n in names if not cells.get(n)]


def _month_of(reg, period: Period, day) -> Period:
    """The books are kept by month. A purchase dated before the quarter is in its last month, as one that was booked late."""
    if period.type == MONTH:
        return period
    return Period.containing(MONTH, day if period.start <= day <= period.end else period.end)


def _open(reg, period: Period):
    lock = reconcile.lock_of(reg, period)
    if lock:
        raise BusinessRuleError(lock["reason"], code="locked", details={"lock": lock})


def _new(reg, period: Period, table: str, cells: dict) -> GstInwardDocument:
    from apps.imports.models import StagedItem

    from .intake.targets import NEW as NOT_THERE
    from .intake.targets import Documents, Unit
    day = entries._day(cells["doc_date"], _label("doc_date", table))
    if day > period.end:
        raise BusinessRuleError(f"{_label('doc_date', table)}: later than {period.label}, whose purchases these are.")
    held = {HEAD[k]: v for k, v in cells.items() if k in HEAD} | {k: v for k, v in cells.items() if k in LINE}
    held |= {"doc_kind": cells.get("doc_kind") or "INV", "reverse_charge": "yes" if table == P_RC else "no"}
    unit, month = Unit(BOOKS, (), [StagedItem(data={"cells": held})]), _month_of(reg, period, day)
    books = Documents(reg, GstInwardDocument.BOOKS, month)
    books.examine(unit)
    books.compare(unit)
    if unit.state != NOT_THERE:
        raise BusinessRuleError(f"{unit.row.doc_no} of {unit.row.doc_date:%d-%m-%Y} of this supplier is in the purchases of {month.label} already.", code="twice")
    books.write_all([unit])
    audit_event(unit.row, "gst_purchase", f"Typed into the purchases of {month.label}: {unit.row.doc_no} of {unit.row.supplier_name or unit.row.supplier_gstin}"[:1000])
    return unit.row


def _say(doc: GstInwardDocument, cells: dict):
    """The answer about its credit and the note, with the purchase itself: work() takes both over into the row it is matched in."""
    if said := {n: cells[n] for n in SAID if n in cells}:
        GstInwardDocument.objects.filter(pk=doc.pk).update(**said)


def _changed(doc: GstInwardDocument, cells: dict, table: str) -> dict:
    """The whole purchase with other cells, as reconcile.correct_purchase() takes it."""
    lines = [{f: getattr(x, f) for f in LINE} for x in doc.lines.all()]
    of_line = {k: v for k, v in cells.items() if k in LINE}
    if of_line and len(lines) > 1:
        raise BusinessRuleError(f"{doc.doc_no} has more than one rate, so its amounts are the sum of several lines. Change them with 'Correct the purchase'.", code="more_rates")
    head = {"doc_kind": doc.doc_kind, "counterparty_gstin": doc.supplier_gstin, "counterparty_name": doc.supplier_name, "doc_no": doc.doc_no, "doc_date": doc.doc_date.isoformat(), "place_of_supply": doc.place_of_supply,
            "reverse_charge": "yes" if doc.reverse_charge else "no", "invoice_value": f"{doc.invoice_value:f}", "supply_type": doc.supply_type}
    head |= {HEAD[k]: v for k, v in cells.items() if k in HEAD}
    was = sum(sum((x[h] for h in AMOUNTS), start=0) for x in lines)
    if of_line and "invoice_value" not in cells and was == doc.invoice_value:
        head["invoice_value"] = ""  # it was the sum, and stays the sum
    return {**head, "lines": [{**(lines[0] if lines else {}), **of_line}] if of_line or not lines else lines}


def trial(reg, period: Period, table: str, rows) -> dict:
    """The same for new rows, without writing anything: what is filled in by itself, and what is still missing."""
    out = {}
    for x in rows if isinstance(rows, list) else []:
        key, cells = str(x.get("key") or ""), x.get("cells") or {}
        fine = {"ok": False, "problem": "", "field": "", "missing": [], "cells": {k: str(v) for k, v in cells.items()}}
        try:
            read = _filled(reg, {n: _read(n, v, table, period.end) for n, v in cells.items() if n in READ}, table)
            out[key] = {**fine, "ok": not _missing(read, table), "missing": _missing(read, table), "cells": _shown(read)}
        except BusinessRuleError as exc:
            out[key] = {**fine, "problem": str(exc), "field": _named(str(exc), table)}
    return out


def _named(text: str, table: str) -> str:
    """The column a message is about: it begins with its heading."""
    return next((n for n in READ if text.startswith(_label(n, table))), "")


class _Nothing(Exception):
    """Not one row could be taken, so nothing is replaced either."""


def put(reg, period: Period, table: str, rows, replace: bool = False) -> tuple[dict, list[str], list[int]]:
    """rows: [{key, cells}] or [{key, drop: true}]. key: new<n> for a row that is not there yet, else the row, or d<number of the
    purchase> while nothing has been reconciled. Returns {key: {ok, problem, field, missing, cells}}, what should be known about
    it, and the documents that were written. replace: these new rows are all there is; a purchase that is there already keeps its answer."""
    try:
        return _put(reg, period, table, rows, replace)
    except _Nothing as exc:
        return exc.args[0], [], []


def _put(reg, period, table, rows, replace):
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise BusinessRuleError("'rows' is a list of {key, cells}.")
    if len(rows) > MOST:
        raise BusinessRuleError(f"{len(rows)} rows: up to {MOST} are taken at once. Import more of them as a file.")
    if table not in reconcile.TABLES:
        raise BusinessRuleError(f"There is no table '{table}'.", status_code=404)
    out, touched, written = {}, set(), []
    with transaction.atomic(), preferences.importing(reg.firm_id, len(rows)):
        recon = reconcile.find(reg, period)
        if recon:
            recon.registration = reg
            recon = reconcile._hold(recon)
        else:
            _open(reg, period)
        for x in rows:
            key = str(x.get("key") or "")
            try:
                with transaction.atomic():
                    out[key], doc, month = _one(reg, period, recon, table, key, x, replace)
            except BusinessRuleError as exc:
                out[key] = {"ok": False, "problem": str(exc), "field": _named(str(exc), table), "missing": [], "cells": {k: str(v) for k, v in (x.get("cells") or {}).items()}}
                continue
            if month is not None:
                touched.add(month)
            if doc is not None:
                written.append(doc)
        if replace:
            if not written:
                raise _Nothing(out)
            for doc in _books_of(reg, period, table):
                if doc.pk not in written:
                    touched.add(reconcile.correct_document(reg, doc, None, recon, recon.rows.filter(document=doc).first() if recon else None))
        told = [t for month in sorted(touched, key=lambda p: p.start) for t in reconcile.documents_changed(reg, GstInwardDocument.BOOKS, month)]
        if recon and any(not (recon.period_start <= m.start and m.end <= recon.period_end) for m in touched):
            told += reconcile.work(recon)
    return out, list(dict.fromkeys(told)), written


def _books_of(reg, period: Period, table: str) -> list[GstInwardDocument]:
    """The purchases of one table."""
    docs = GstInwardDocument.objects.filter(registration=reg, source=GstInwardDocument.BOOKS, period_start__gte=period.start, period_end__lte=period.end)
    if table == P_NOTES:
        return list(docs.filter(doc_kind__in=matching.NOTES))
    return list(docs.exclude(doc_kind__in=matching.NOTES).filter(reverse_charge=table == P_RC))


def _same(reg, period, table, cells) -> GstInwardDocument | None:
    day = entries._day(cells["doc_date"], _label("doc_date", table))
    return GstInwardDocument.objects.filter(registration=reg, source=GstInwardDocument.BOOKS, period_start__gte=period.start, period_end__lte=period.end, doc_kind=cells.get("doc_kind") or "INV", supplier_gstin=cells["supplier_gstin"], doc_no=cells["doc_no"], doc_date=day).first()


def _with_another_rate(doc: GstInwardDocument, cells: dict) -> dict | None:
    """The same number with another rate is one more line of the invoice. None: it is not."""
    lines = [{f: getattr(x, f) for f in LINE} for x in doc.lines.all()]
    rate = cells.get("gst_rate")
    if not rate or any(x["gst_rate"] is None or x["gst_rate"] == Decimal(rate) for x in lines):
        return None
    head = _changed(doc, {}, "")
    if doc.invoice_value == sum(sum((x[h] for h in AMOUNTS), start=0) for x in lines):
        head["invoice_value"] = ""
    return {**head, "lines": [*lines, {k: v for k, v in cells.items() if k in LINE}]}


def _one(reg, period, recon, table, key, x, replace) -> tuple[dict, int | None, Period | None]:
    fine = {"ok": True, "problem": "", "field": "", "missing": [], "cells": {}}
    if NEW.fullmatch(key):
        cells = x.get("cells")
        cells = {n: _read(n, v, table, period.end) for n, v in cells.items() if n in READ} if isinstance(cells, dict) else {}
        if not any(cells.values()):
            return fine, None, None
        cells = _filled(reg, cells, table)
        wrong = _missing(cells, table)
        if wrong:
            return {**fine, "ok": False, "missing": wrong, "cells": _shown(cells)}, None, None
        there = _same(reg, period, table, cells)
        if there is not None:
            more = _with_another_rate(there, cells)
            if more is None and replace and there.lines.count() < 2:
                more = _changed(there, cells, table)
            if more is not None:
                reconcile.correct_document(reg, there, more, recon, recon.rows.filter(document=there).first() if recon else None)
                _say(there, cells)
                return fine, there.pk, there.period
        doc = _new(reg, period, table, cells)
        _say(doc, cells)
        return fine, doc.pk, doc.period
    doc, row = _there(reg, period, recon, key)
    if x.get("drop"):
        month = doc.period
        reconcile.correct_document(reg, doc, None, recon, row)
        return fine, None, month
    cells = x.get("cells")
    if not isinstance(cells, dict) or not cells or set(cells) - set(TYPED if row else READ):
        raise BusinessRuleError("There is nothing to change in this row.")
    cells = {n: _read(n, v, table, doc.period_end) for n, v in cells.items()}
    for n in _missing({**dict.fromkeys(NEEDED, "x"), "doc_kind": "x", **cells}, table):
        raise BusinessRuleError(f"{_label(n, table)} is missing. A purchase that is not in the books is deleted, not emptied.")
    if set(cells) - set(SAID):
        reconcile.correct_document(reg, doc, _changed(doc, cells, table), recon, row)
    _say(doc, cells)
    return fine, doc.pk, doc.period


def _there(reg, period, recon, key: str) -> tuple[GstInwardDocument, GstReconRow | None]:
    gone = BusinessRuleError("This purchase is not in the books any more. Open the table again.", status_code=404)
    if key.startswith("d") and key[1:].isdigit():
        doc = GstInwardDocument.objects.filter(registration=reg, source=GstInwardDocument.BOOKS, pk=int(key[1:]), period_start__gte=period.start, period_end__lte=period.end).first()
        if doc is None:
            raise gone
        return doc, recon.rows.filter(document=doc).first() if recon else None
    if not key.isdigit() or recon is None:
        raise gone
    row = recon.rows.select_related("document").filter(pk=int(key)).first()
    if row is None:
        raise gone
    if row.origin != BOOKS or row.document is None:
        raise BusinessRuleError("This row is from GSTR-2B: it is as the supplier reported it. Answer it in 'ITC Availability'.", code="portal")
    return row.document, row

