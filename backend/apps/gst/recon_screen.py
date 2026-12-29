"""
The reconciliation as the screen shows it: four steps in a fixed order, each with one kind of problem and what to do about it,
views to look the result over and a list of others; for the purchases without and with reverse charge, each a table of its own, and
for the notes of the suppliers, a table without steps.
Only reads.
"""
from __future__ import annotations

import datetime as dt
import io
from collections import Counter
from decimal import Decimal

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog

from . import ims, lists, matching, purchases, reconcile, rules, settings
from .models import (BOOKS, BOOKS_ONLY, DETAILS, FORM_NAMES, PARTLY, PENDING, REGULAR, TAX, TWOB, TWOB_ONLY, GstInwardDocument, GstInwardDocumentLine, GstReconciliation, GstReconRow)
from .periods import MONTH, Period
from .reading import reading
from .sums import HEADS, ZERO

DEFAULTS = ["A Books row with 'ITC Availability' blank is included in ITC Available.", "A GSTR-2B row with 'ITC Availability' blank is not included."]
FOOTNOTE = "^ Includes rows where 'ITC Availability' is not updated"
BLIND_SPOT = ("GSTR-2B is a picture of one day: the portal makes it once a month and it stays as it is. A supplier who files later is in GSTR-2A, which goes on changing, but never in the GSTR-2B of this month. "
              "It can be in that of a later month; if it is in none, this reconciliation cannot show it. 'Only in GSTR-2A' finds those, once GSTR-2A of the year is fetched.")
REMEDY = {TAX: "The amounts differ. If the books are wrong, correct them here and in the books. If the supplier is wrong, ask for an amendment and leave the row Pending, or take the smaller credit.",
          DETAILS: "Something that identifies the invoice differs: a typing error on one side. Correct the books, or ask the supplier for an amendment. If these are two different invoices, say so with 'Not the same invoice'."}


CREDIT = {"igst": "IGST ITC", "cgst": "Central Tax ITC", "sgst": "State Tax ITC", "cess": "Cess ITC"}
CREDIT_DEBIT = "Credit/Debit"  # printed over the three headings of a note
MISMATCH = {TAX: "Tax", DETAILS: "Invoice details"}
ORIGIN = {TWOB: "2B", BOOKS: "Books"}
FIXED = 3  # columns that stay in sight: who it is from, and the number of the document


def _count(rows, view) -> int:
    """Invoices, not lines: a pair is one."""
    return sum(1 for r in rows if reconcile._in_view(r, view) and (view not in reconcile.PAIRS or r.origin == BOOKS or not r.partner_id))


def _said_fetched(there: dict | None) -> str:
    if there is None:
        return ""
    made = f", made by the portal on {_day(there['made_on'])}" if there["made_on"] else ""
    return f"GSTR-2B fetched on {timezone.localtime(there['at']):%d-%m-%Y at %H:%M}{made}"


def _day(iso: str) -> str:
    return "-".join(reversed(str(iso).split("-")))


def waiting(reg, period: Period) -> int:
    """Pending rows of the reconciliation before this one."""
    before = GstReconciliation.objects.filter(registration=reg, period_end__lt=period.start, worked_at__isnull=False).order_by("-period_end").first()
    return before.rows.filter(availability=PENDING).count() if before else 0


def summary(reg, period: Period) -> dict:
    """For the line of GSTR-2B on the return screen. There is one button, and what it does goes by what is there."""
    there, recon = reconcile.fetched(reg, period), reconcile.find(reg, period)
    out = {"fetched": there, "fetched_said": _said_fetched(there), "action": "RECONCILE" if there else "FETCH", "label": "Reconcile" if there else "Download GSTR-2B", "waiting": 0 if recon else waiting(reg, period), "begun": recon is not None,
           "books": GstInwardDocument.objects.filter(registration=reg, source=BOOKS, period_start__gte=period.start, period_end__lte=period.end).count(), "counts": [], "completed_at": None, "open": 0, "total": None}
    if recon:
        rows = list(recon.rows.all())
        n = reconcile.totals(recon)
        later = reconcile.not_here(recon, rows)
        out["waiting"] = 0 if later and reconcile.lock_of(reg, period) else later
        out.update(counts=[{"key": key, "label": label, "count": _count(rows, key)} for key, label, _ in reconcile.STEPS], completed_at=recon.completed_at, open=n["open"], total=n["total"])
    return out


def of_reg(reg) -> dict:
    return {"id": reg.id, "gstin": reg.gstin, "trade_name": reg.trade_name, "client": reg.client_id, "client_name": reg.client.name}


# ---------------------------------------------------------------- the grid

def _tax(row) -> Decimal:
    return sum((getattr(row, h) for h in HEADS), ZERO)


def _columns(shown: dict, rows: list, view: str = "", table: str = "", with_rate: bool = False, on=None) -> list[dict]:
    """Without the taxes the settings say are not needed, unless there is an amount in one. The notes have headings of their own.
    In the window of a table (on: the last day of the period) a purchase of the books is typed over and a new one typed in; which
    cells of a row can be, the row says itself."""
    use = {h: shown[k].value == "yes" if (k := {"igst": "show_igst", "cess": "show_cess"}.get(h)) else True for h in HEADS}
    heads = [h for h in HEADS if use[h] or any(getattr(r, h) for r in rows)]
    column = lambda name, label, kind="text", options=(), read_only=True, **more: {"name": name, "label": label, "kind": kind, "options": [{"value": v, "label": s} for v, s in options], "read_only": read_only, "asked": False, "hint": "", **more}  # noqa: E731
    states = [(label, label) for _, label in lists.pairs(lists.STATE)] if on else []
    fact = lambda name, label, kind="text", options=(), **more: column(name, label, kind if on or kind in ("gstin", "date", "amount") else "text", options if on else (), not on, **more)  # noqa: E731
    who = [fact("supplier_name", "Supplier Name", "supplier"), fact("supplier_gstin", "GSTIN", "gstin")]
    taxable, taxes = fact("taxable_value", "Taxable value", "amount"), [fact(h, matching.NAMES[h], "amount") for h in heads]
    credit = [column("availability", "ITC Availability", "choice", lists.pairs(lists.ITC), False), *(column(f"itc_{h}", CREDIT[h], "amount", (), False) for h in heads)]
    remarks, origin = column("remarks", "Remarks", "text", (), False, hint="A note of your own. It stays with the document, also when it comes again next month"), column("origin", "Origin", hint="2B: from GSTR-2B. Books: from the purchases of the client")
    since = [column("pending_from", "Pending row B/F from")] if any(r.pending_from for r in rows) or not (table or view == reconcile.NOTES[0]) else []
    if view == reconcile.NOTES[0]:  # first the columns of the form; the answer, which every row needs here, stands behind them
        over = {"above": CREDIT_DEBIT}
        return [*who, fact("doc_kind", "Type of document", "choice", [(label, label) for _, label in purchases.note_kinds()]), fact("doc_no", "Note No.", **over), fact("doc_date", "Note Date", "date", **over), fact("invoice_value", "Note Value", "amount", **over), taxable, *taxes, *credit[1:],
                column("supply_type", "Supply Type", "choice", lists.pairs(lists.NOTE_SUPPLY), False), remarks, origin, credit[0], *since]
    rate = [fact("gst_rate", "Tax Rate(%)", "rate", [(f"{r.normalize():f}", f"{r.normalize():f}") for r in lists.rates(on)] if on else ())] if with_rate else []
    more = [*([] if table else [column("reverse_charge", "Reverse Charge")]), *([] if table and all(r.doc_kind == "INV" for r in rows) else [column("doc_kind", "Document")])]
    return [*who, fact("doc_no", "Invoice No."), fact("doc_date", "Invoice Date", "date"), fact("invoice_value", "Invoice Value", "amount"), *rate, taxable, column("total_tax", "Total tax", "amount", hint="Added up from the taxes beside it"), *taxes,
            fact("place_of_supply", "State of supply", "state", states), *credit, remarks, column("mismatch", "Mismatch Reason"), origin, *since, *more]


def _rates(rows: list) -> dict[int, str]:
    """The rates of each document, as far as the statement or the books have them."""
    out: dict = {}
    for of, rate in GstInwardDocumentLine.objects.filter(document__in=[r.document_id for r in rows if r.document_id], gst_rate__isnull=False).order_by("document", "gst_rate").values_list("document", "gst_rate"):
        out.setdefault(of, []).append(f"{rate.normalize():f}")
    return {of: ", ".join(dict.fromkeys(found)) for of, found in out.items()}


def _month(row) -> str:
    since = row.pending_from or (row.partner.pending_from if row.partner_id and row.partner else None)
    if since is None:
        return ""
    type_ = row.pending_from_type or row.partner.pending_from_type or MONTH
    return f"{since:%B %Y}" if type_ == MONTH else Period.containing(type_, since).label


def _notes(row, there: dict, ignored: Decimal) -> list[str]:
    out, mate = [], row.partner
    twob = row if row.origin == TWOB else mate
    if there.get(row.pk):
        out.append(there[row.pk])
    if twob is not None and twob.itc_available == "N":
        out.append(f"GSTR-2B says the credit is not available{': ' + twob.itc_reason if twob.itc_reason else ''}.")
    if row.origin == TWOB and row.amended:
        first = f" {row.original_no}" + (f" of {row.original_date:%d-%m-%Y}" if row.original_date else "") if row.original_no else ""
        out.append(f"Corrects the document{first} of an earlier GSTR-2B. If its credit was taken then, only the difference is left: type it into the ITC columns.")
    if row.status == TWOB_ONLY and row.doc_kind == matching.CREDIT_NOTE and not row.availability:
        out.append("A credit note makes the credit smaller. As long as this is blank, too much credit is taken: set it to Yes, unless it is not the client's.")
    if row.status == BOOKS_ONLY and reconcile.counts(row) and row.doc_kind != matching.CREDIT_NOTE and any(reconcile.claim(row).values()):
        out.append("The supplier has not declared it, so the credit is not allowed yet (rule 36(4)). It counts as long as this is blank or Yes: Pending brings it back next month.")
    if row.origin == BOOKS and mate is not None and reconcile.counts(row):
        taken, theirs = reconcile.claim(row), reconcile.credit(mate)
        over = [f"{matching.NAMES[h]} Rs {rules.rupees(taken[h] - theirs[h])}" for h in HEADS if taken[h] - theirs[h] > ignored]
        if over:
            out.append(f"More credit than in GSTR-2B: {', '.join(over)}. What is above it is not allowed (rule 36(4)).")
    if twob is not None and twob.upstream_action:
        out.append(f"In the Invoice Management System: {ims.DONE[twob.upstream_action].lower()}{f' on {twob.upstream_action_on:%d-%m-%Y}' if twob.upstream_action_on else ''}.")
    if row.apart:
        out.append("Told apart from a row of GSTR-2B by hand.")
    return out


def _row(row: GstReconRow, there: dict, states: dict, ignored: Decimal, rates: dict) -> dict:
    by = reconcile.decides(row) is row
    signed = lambda n: f"{reconcile.sign(row) * n:f}" if n else "0.00"  # noqa: E731
    cells = {"total_tax": signed(_tax(row)), "remarks": row.remarks, "mismatch": MISMATCH.get(row.mismatch_reason, ""), "supply_type": row.supply_type, "gst_rate": rates.get(row.document_id, ""), "origin": ORIGIN[row.origin], "doc_no": row.doc_no, "doc_date": row.doc_date.isoformat(), "supplier_name": row.supplier_name, "supplier_gstin": row.supplier_gstin, "taxable_value": signed(row.taxable_value), **{h: signed(getattr(row, h)) for h in HEADS},
             "availability": row.availability, "pending_from": _month(row), "place_of_supply": states.get(row.place_of_supply, row.place_of_supply), "reverse_charge": "Yes" if row.reverse_charge else "No", "invoice_value": f"{row.invoice_value:f}", "doc_kind": row.get_doc_kind_display() + (" (amended)" if row.amended else "")}
    typed = []
    if by and reconcile.counts(row):
        claim = reconcile.claim(row)
        cells |= {f"itc_{h}": f"{claim[h]:f}" if claim[h] else "0.00" for h in HEADS}
        typed = [f"itc_{h}" for h in HEADS if getattr(row, f"claim_{h}") is not None]
    return {"key": str(row.pk), "id": row.pk, "origin": row.origin, "kind": row.doc_kind, "cells": cells, "typed": typed, "open": by, "status": row.status, "status_label": row.get_status_display(), "reason": row.mismatch_reason, "differs": row.differs, "partner": row.partner_id, "document": row.document_id,
            "notes": _notes(row, there, ignored) if by else [], "remedy": REMEDY.get(row.mismatch_reason, ""), "can_part": row.status == PARTLY and bool({"doc_no", "doc_date", "supplier_gstin", "doc_kind"} & set(row.differs)), "apart": bool(row.apart),
            "upstream_action": row.upstream_action, "upstream_action_on": row.upstream_action_on}


def _total(rows: list, columns: list) -> dict:
    """Of the rows that carry a decision; where there are pairs that is the side of the books."""
    out = {}
    for c in columns:
        name = c["name"]
        if name == "invoice_value" or c["kind"] != "amount":
            continue
        own = [r for r in rows if reconcile.decides(r) is r]
        out[name] = sum((reconcile.claim(r)[name[4:]] if name.startswith("itc_") else reconcile.sign(r) * (_tax(r) if name == "total_tax" else getattr(r, name)) for r in own), ZERO)
    return out


# ---------------------------------------------------------------- the whole page

def payload(reg, period: Period, view: str = "", keep: list[int] = (), told: list[str] = (), table: str = "") -> dict:
    """table: only the purchases without reverse charge, only those with it, or only the notes. Blank: all of them."""
    if table and table not in TABLE_NOTES:
        raise BusinessRuleError(f"There is no table '{table}'.", status_code=404)
    with reading():
        return _payload(reg, period, view, set(keep), list(told), table)


# what stands below the rows of each of the three tables
TABLE_NOTES = {reconcile.P_B2B: "Purchases with reverse charge are not entered here but in B2B RC. An invoice that is only in GSTR-2A: download GSTR-2A of the year, then see Reports > Invoices only in GSTR-2A (not in 2B).", reconcile.P_RC: "", reconcile.P_NOTES: ""}


def _payload(reg, period, view, keep, told, table) -> dict:
    there, recon, ret = reconcile.fetched(reg, period), reconcile.find(reg, period), reconcile.return_for(reg, period)
    held = settings.tolerance(reg.firm_id, reg.client_id, ret)
    out = {"registration": of_reg(reg), "table": table, "note": TABLE_NOTES.get(table, ""), "period": period.label, "on": period.end, "type": period.type, "fetched": there, "fetched_said": _said_fetched(there),
           "action": "RECONCILE" if there else "FETCH", "action_label": "Reconcile" if there else "Download GSTR-2B", "books": _books(reg, period), "tolerance": settings.tolerance_json(held), "lock": reconcile.lock_of(reg, period), "ims": ims.counts(reg, period), "begun": recon is not None, "stale": False, "told": told,
           "return": {"id": ret.id if ret else None, "name": FORM_NAMES["GSTR3B"], "period": period.label}, "waiting": waiting(reg, period) if recon is None else 0, "compared": [{"books": b, "twob": t, "rule": r} for b, t, r in matching.COMPARED], "blind_spot": BLIND_SPOT, "fetch": _fetch(reg, period),
           "year_on": Period.containing("YEAR", period.start).end, "steps": [], "views": [], "others": [], "notes": None, "fixed": FIXED, "before": _before(reg, period), "view": "", "rows": [], "columns": [], "total": {}, "summary": None, "worked_at": None, "completed_at": None, "completed_by": ""}
    if table:
        out["spare"] = out["lock"] is None  # an empty row at the end, to type a purchase in
        out["needed"] = [n for n in (["doc_kind"] if table == reconcile.P_NOTES else []) + list(purchases.NEEDED)]
    if recon is None:
        return {**out, **_only_books(reg, period, table, ret, held)} if table else out
    recon.registration = reg
    everything = reconcile._rows(recon)
    rows = [r for r in everything if not table or reconcile.table_of(r) == table]
    whole = reconcile.totals(recon)
    n = reconcile._totals(rows) if table else whole
    open_ = Counter()
    for r in rows:
        if reconcile.decides(r) is r and not r.availability:
            open_[r.status] += 1
    steps = [{"key": key, "number": i, "label": label, "says": says, "count": _count(rows, key), "open": open_[reconcile.STATUS_OF[key]]} for i, (key, label, says) in enumerate(reconcile.STEPS, 1)]
    views = [{"key": key, "label": label, "says": says, "count": _count(rows, key), "open": 0} for key, label, says in reconcile.VIEWS]
    others = [{"key": key, "label": label, "says": says, "count": _count(rows, key), "open": 0} for key, label, says in reconcile.others_list()]
    key, label, says = reconcile.NOTES
    notes = {"key": key, "label": label, "says": says, "count": _count(rows, key), "open": sum(1 for r in reconcile.rows_of(recon, key, rows) if reconcile.decides(r) is r and not r.availability)}
    known = [*steps, *views, *others, notes]
    view = key if table == reconcile.P_NOTES else view if view in [v["key"] for v in known] else reconcile.FIRST if table else next((s["key"] for s in steps if s["count"]), "available")
    found = reconcile.rows_of(recon, view, rows)
    if keep:  # rows that were just answered stay in sight, so that the next one does not jump under the cursor
        mine = {r.pk for r in found}
        found = [r for r in rows if r.pk in mine or r.pk in keep] if view not in reconcile.PAIRS else found
    columns = _columns(settings.shown(reg.firm_id, reg.client_id, ret), rows, view, table, rules.applies("purchases_by_rate", period.start), period.end if table else None)
    states, ignored = dict(lists.pairs(lists.STATE)), Decimal(held.value)
    rates = _rates(found) if any(c["name"] == "gst_rate" for c in columns) else {}
    apart = reconcile.elsewhere(reg, [r for r in found if reconcile.decides(r) is r], period)
    brought = [r for r in rows if r.pending_from and reconcile.decides(r) is r]
    still = sum(1 for r in brought if r.availability == PENDING)
    later = reconcile.not_here(recon, everything) if out["lock"] is None else 0
    out.update(steps=steps, views=views, others=others, notes=notes, waiting=later, view=view, says=next(v["says"] for v in known if v["key"] == view), rows=_typed_over([_row(r, apart, states, ignored, rates) for r in found], found, columns, out["lock"]) if table else [_row(r, apart, states, ignored, rates) for r in found], columns=columns, total=_total(found, columns), worked_at=recon.worked_at, stale=recon.tolerance != ignored and out["lock"] is None,
               completed_at=recon.completed_at, completed_by=recon.completed_by.username if recon.completed_by_id else "", brought={"count": len(brought), "pending": still, "text": reconcile.BROUGHT if still else ""}, summary=None if table == reconcile.P_NOTES else _summary(n, columns, whole), open=whole["open"], note=TABLE_NOTES.get(table, ""))
    return out


def _typed_over(cells: list[dict], rows: list, columns: list, lock) -> list[dict]:
    """Which cells of each row can be typed in: the answers in the row that decides, and in one of the books the purchase itself."""
    names = [c["name"] for c in columns if not c["read_only"]]
    more = Counter(GstInwardDocumentLine.objects.filter(document__in=[r.document_id for r in rows if r.origin == BOOKS and r.document_id]).order_by().values_list("document", flat=True))
    notes = {v: label for v, label in purchases.note_kinds()}
    for x, r in zip(cells, rows, strict=True):
        own = r.origin == BOOKS and r.document_id
        facts = [n for n in names if n in purchases.TYPED and n != "supply_type"] if own else []
        if own and more[r.document_id] > 1:
            facts = [n for n in facts if n in purchases.HEAD]
        x["can"] = [] if lock else [*facts, *(n for n in names if x["open"] and (n not in purchases.TYPED or n == "supply_type"))]
        if r.doc_kind in notes:
            x["cells"]["doc_kind"] = notes[r.doc_kind] + (" (amended)" if r.amended else "")
    return cells


def _only_books(reg, period: Period, table: str, ret, held) -> dict:
    """The purchases as they are in the books, while there is no GSTR-2B to hold them against. An answer is kept with the purchase."""
    rows = []
    for origin, doc in reconcile._documents(reg, period):
        if origin == BOOKS:
            r = GstReconRow(origin=origin)
            reconcile._take_facts(r, doc)
            r.mate, r.availability, r.remarks = None, doc.availability, doc.remarks
            if reconcile.table_of(r) == table:
                rows.append(r)
    columns = _columns(settings.shown(reg.firm_id, reg.client_id, ret), rows, reconcile.NOTES[0] if table == reconcile.P_NOTES else "all", table, rules.applies("purchases_by_rate", period.start), period.end)
    made = [_row(r, {}, dict(lists.pairs(lists.STATE)), Decimal(held.value), _rates(rows) if any(c["name"] == "gst_rate" for c in columns) else {}) for r in rows]
    for x, r in zip(made, rows, strict=True):
        x |= {"key": f"d{r.document_id}", "id": -r.document_id, "open": False, "notes": [], "cells": {k: v for k, v in x["cells"].items() if not k.startswith("itc_")}}
    step = lambda key, label, says, **more: {"key": key, "label": label, "says": says, "count": 0, "open": 0, **more}  # noqa: E731
    key, label, says = reconcile.NOTES
    lock, names = reconcile.lock_of(reg, period), {c["name"] for c in columns}
    for x in _typed_over(made, rows, columns, lock):
        x["can"] += [n for n in ("supply_type", *purchases.SAID) if n in names and not lock]
    total = _total(rows, columns)
    return {"steps": [step(k, name, text, number=i) for i, (k, name, text) in enumerate(reconcile.STEPS, 1)], "views": [step(*v) for v in reconcile.VIEWS], "others": [step(*v) for v in reconcile.others_list()], "notes": step(key, label, says),
            "view": key if table == reconcile.P_NOTES else reconcile.FIRST, "says": "Purchases in the books. They are matched as soon as GSTR-2B is here.", "rows": made, "columns": columns,
            "total": {k: v for k, v in total.items() if not k.startswith("itc_")}}


def workbook(reg, period: Period, view: str, table: str = "") -> tuple[str, bytes]:
    """The rows of one step as an Excel file, with both lists as they are on the screen."""
    p = payload(reg, period, view, table=table)
    here = next((x["label"] for x in [*p["steps"], *p["others"], *p["views"], p["notes"]] if x["key"] == p["view"]), "")
    return f"GSTR-2B-vs-Books-{reg.gstin}-{period.end:%Y-%m}-{p['view']}.xlsx", as_file([(p, "GSTR-2B vs Books", f"GSTR-2B vs Books, {reg.gstin}, {period.label}: {here}")], "GSTR-2B")


def as_file(sheets: list[tuple[dict, str, str]], statement: str) -> bytes:
    """sheets: (rows and columns as a window of purchases has them, the name of the sheet, its heading)."""
    from openpyxl import Workbook

    from .intake.workbook import _put
    book = Workbook()
    book.remove(book.active)
    for p, title, heading in sheets:
        sheet = book.create_sheet(title)
        _put(sheet, 1, 1, heading, bold=True)
        for i, name in enumerate(["From", *(c["label"] for c in p["columns"]), "Result"], 1):
            _put(sheet, 3, i, name, bold=True)
        for at, row in enumerate(p["rows"], 4):
            _put(sheet, at, 1, statement if row["origin"] == TWOB else "Books")
            for i, c in enumerate(p["columns"], 2):
                value = row["cells"].get(c["name"]) or ""
                if value and c["kind"] == "amount":
                    _put(sheet, at, i, Decimal(value)).number_format = "#,##0.00"
                elif value and c["kind"] == "date":
                    _put(sheet, at, i, dt.date.fromisoformat(value)).number_format = "dd-mm-yyyy"
                else:
                    _put(sheet, at, i, dict((o["value"], o["label"]) for o in c["options"]).get(value, value))
            _put(sheet, at, len(p["columns"]) + 2, row["status_label"])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _before(reg, period: Period) -> str:
    """The period of the reconciliation before this one: where pending rows come from. Blank: there is none."""
    found = GstReconciliation.objects.filter(registration=reg, period_end__lt=period.start, worked_at__isnull=False).order_by("-period_end").first()
    return found.period.label if found else ""


def _fetch(reg, period: Period) -> dict:
    """How GSTR-2B is brought in, the first time and again."""
    from .intake import fetching, service
    return {"offers": service.offers(reg, "GSTR2B", period), "not_connected": fetching.why_not(reg, "GSTR2B")}


def _books(reg, period: Period) -> list[dict]:
    """The purchases of each month of the period, and how they can be brought in."""
    from .intake import service
    out, last = [], min(d for d in (timezone.localdate(), period.end, reg.valid_to) if d)
    for month in Period.each(MONTH, max(period.start, reg.valid_from), last):
        span = reg.type_on(min(month.end, last))
        if span is None or span.tax_payer_type != REGULAR:  # purchases under the composition scheme are in GSTR-4
            continue
        out.append({"period": month.label, "on": month.end, "count": GstInwardDocument.objects.filter(registration=reg, source=BOOKS, period_start=month.start, period_end=month.end).count(), "imports": service.offers(reg, BOOKS, month)})
    return out


def _summary(n: dict, columns: list, whole: dict) -> dict:
    """What stands under the rows. n: of the rows of this table; whole: of all the purchases together, which goes into GSTR-3B."""
    heads = [c["name"] for c in columns if c["name"] in HEADS]
    line = lambda key, label, of, kind="": {"key": key, "label": label, "values": {h: of[h] for h in heads} if of else {}, "kind": kind}  # noqa: E731
    return {"label": "ITC Available", "columns": [{"name": h, "label": CREDIT[h]} for h in heads], "defaults": DEFAULTS, "footnote": FOOTNOTE, "unanswered": n["unanswered_books"],
            "rows": [line("per_2b", "As per 2B", n["per_2b"]), line("register", "As per Books (Revised purchase register)", None, "heading"), line("books", "ITC in Books rows^", n["books"], "less"), line("only_2b", "ITC in '2B only' rows", n["only_2b"], "less"), line("difference", "Difference", n["difference"], "total")],
            "parts": [line(p["key"], p["label"], p["values"]) for p in n["parts"]], "total": line("total", "Net ITC Available (after reconciliation)", whole["total"]), "note": "As per 2B: the credit GSTR-2B of this period says is available. Credit notes are taken off everywhere."}


def purchase(recon: GstReconciliation, row_id: int) -> dict:
    """The invoice in the books behind a row, to be corrected, with what GSTR-2B says about it."""
    row = recon.rows.select_related("document", "partner").filter(pk=row_id, origin=BOOKS).first()
    if row is None or row.document is None:
        raise BusinessRuleError("This purchase is not in the books any more. Open the reconciliation again.", status_code=404)
    d = row.document
    of = lambda x: {"doc_kind": x.doc_kind, "counterparty_gstin": x.supplier_gstin, "counterparty_name": x.supplier_name, "doc_no": x.doc_no, "doc_date": x.doc_date.isoformat(), "place_of_supply": x.place_of_supply, "reverse_charge": x.reverse_charge, "invoice_value": f"{x.invoice_value:f}"}  # noqa: E731
    amounts = lambda x: {n: f"{getattr(x, n):f}" for n in GstReconRow.AMOUNTS}  # noqa: E731
    return {"row": row.pk, "period": d.period.label, "purchase": {**of(d), "lines": [{"gst_rate": "" if x.gst_rate is None else f"{x.gst_rate.normalize():f}", **amounts(x)} for x in d.lines.all()]}, "twob": {**of(row.partner), **amounts(row.partner)} if row.partner else None, "differs": row.differs,
            "kinds": [{"value": v, "label": s} for v, s in GstInwardDocument.KINDS if v in ("INV", "DN", "CN", "BOE")], "states": lists.options(lists.STATE), "reverse": lists.options(lists.REVERSE), "rates": [f"{r.normalize():f}" for r in lists.rates(d.doc_date)]}


NAMES = {"availability": "ITC Availability", **CREDIT, "supply_type": "Supply Type", "remarks": "Remarks", "apart": "Not the same invoice", "purchase": "Purchase in the books"}


def change_log(recon: GstReconciliation) -> list[dict]:
    """Every decision, and every correction of a purchase that was made from here."""
    out = []
    for a in AuditLog.objects.filter(model=recon._meta.label, record_id=str(recon.pk)).filter(field__regex=r"^(\*$|\d+ )").select_related("user").order_by("timestamp", "id"):
        _, _, column = a.field.partition(" ")
        said = dict(lists.pairs(lists.ITC))
        of = column.removeprefix("purchase ")
        out.append({"at": a.timestamp, "user": a.user.username if a.user_id else "", "what": a.note if a.field != "*" else "", "column": "" if a.field == "*" else NAMES.get(column) or f"Purchase: {matching.NAMES.get(of, of)}", "old": said.get(a.old_value, a.old_value) or "", "new": said.get(a.new_value, a.new_value) or "",
                    "note": a.note if a.field == "*" else "", "line": ""})
    return out
