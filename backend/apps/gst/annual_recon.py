"""
The books of a whole year against the statements of the portal, once against each:

  GSTR-2A   keeps growing: it has the suppliers who filed late as well
  GSTR-2B   stands still once a month: it has what the credit was actually claimed against

An invoice of the year that is in 2A and in no 2B is what the monthly reconciliation cannot see. Both are matched with the
engine of the monthly one (matching.py); only the period is a year. Nothing is decided or stored here.

Each has three parts, as the portal and the monthly reconciliation have them: B2B, B2B RC (reverse charge) and the credit and
debit notes. What is neither (imports, credit of an input service distributor) is a part of its own, shown if there is any.

Which documents belong to the year is asked of their own date, in the books as well as in the statements. With each comes the
credit that was taken for it in a completed monthly reconciliation, and in which.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, fields
from decimal import Decimal

from django.db.models import Count, Sum

from apps.core.exceptions import BusinessRuleError

from . import figures, lists, matching, reconcile, rules, settings, yearend
from .models import BOOKS, BOOKS_ONLY, MATCHED, PARTLY, TWOB, TWOB_ONLY, GstInwardDocument, GstInwardDocumentLine, GstReconRow
from .periods import YEAR, Period
from .reading import reading
from .sums import HEADS, VALUES, ZERO

SOURCES = {"R2A": GstInwardDocument.S2A, "R2B": GstInwardDocument.S2B}
COPIED = ("doc_kind", "supplier_gstin", "supplier_name", "doc_no", "doc_date", "original_no", "original_date", "amended", "place_of_supply", "reverse_charge", "invoice_value")
VIEWS = (PARTLY, TWOB_ONLY, BOOKS_ONLY, MATCHED)
SAID = {"GSTR2A": "GSTR-2A", "GSTR2B": "GSTR-2B"}
B2B, RC, NOTES, OTHER = "B2B", "RC", "NOTES", "OTHER"
PARTS = {B2B: "B2B", RC: "B2B RC", NOTES: "Credit / Debit notes", OTHER: "Imports and ISD"}
MOST = 500


@dataclass(eq=False)
class Row:
    origin: str
    id: int
    doc_kind: str
    supplier_gstin: str
    supplier_name: str
    doc_no: str
    doc_date: object
    original_no: str
    original_date: object
    amended: bool
    place_of_supply: str
    reverse_charge: bool
    invoice_value: Decimal
    period: str
    period_end: object
    itc_available: str = ""
    itc_reason: str = ""
    filed_on: object = None
    apart: tuple = ()
    rates: list = field(default_factory=list)
    taxable_value: Decimal = ZERO
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    status: str = ""
    mismatch_reason: str = ""
    differs: list = field(default_factory=list)
    mate: object = None
    pending_from: object = None
    availability: str = ""
    remarks: str = ""
    supply_type: str = ""
    taken: dict | None = None  # the credit that was taken for it, by tax
    taken_in: list = field(default_factory=list)


assert {"status", "mismatch_reason", "differs", "mate", "apart"} <= {f.name for f in fields(Row)}  # what matching.match() reads and writes


def _row(origin: str, d: GstInwardDocument) -> Row:
    out = Row(origin, d.pk, *(getattr(d, n) for n in COPIED), d.period.label, d.period_end, d.itc_available, d.itc_reason, d.supplier_filed_on)
    for x in d.lines.all():
        for name in matching.AMOUNTS:
            setattr(out, name, getattr(out, name) + getattr(x, name))
        if x.gst_rate is not None and x.gst_rate not in out.rates:
            out.rates.append(x.gst_rate)
    return out


def part_of(d) -> str:
    """Of a row here, or of a document."""
    if d.doc_kind in ("CN", "DN"):
        return NOTES
    return (RC if d.reverse_charge else B2B) if d.doc_kind == "INV" else OTHER


def _books(reg, year: Period) -> list[GstInwardDocument]:
    D = GstInwardDocument
    return list(D.objects.filter(registration=reg, source=D.BOOKS, doc_date__range=(year.start, year.end)).prefetch_related("lines"))


def _claims(reg, year: Period) -> dict[tuple, tuple[dict, list[str]]]:
    """Document -> (the credit taken for it, the months it was taken in), from the reconciliations that are completed."""
    out = defaultdict(lambda: (dict.fromkeys(HEADS, ZERO), []))
    rows = GstReconRow.objects.filter(recon__registration=reg, recon__completed_at__isnull=False, doc_date__range=(year.start, year.end)).select_related("recon")
    for r in rows:
        taken = reconcile.claim(r)
        if any(taken.values()):
            heads, months = out[_key(r)]
            reconcile._add(heads, taken)
            label = r.recon.period.label
            if label not in months:
                months.append(label)
    return out


def _key(r) -> tuple:
    return (r.doc_kind, r.supplier_gstin, matching.clean(r.doc_no), r.doc_date)


def matched(reg, fy: str, source: str) -> list[Row]:
    year = Period.year(fy)
    rows = [*(_row(TWOB, d) for d in yearend.statement_documents(reg, year, source)), *(_row(BOOKS, d) for d in _books(reg, year))]
    matching.match(rows, Decimal(settings.tolerance(reg.firm_id, reg.client_id).value))
    return rows


def payload(reg, fy: str, key: str, view: str = "", part: str = "") -> dict:
    """part: one of PARTS; blank: all of them together."""
    with reading():
        return _payload(reg, fy, key, view, part if part in PARTS else "")


def _payload(reg, fy, key, view, part) -> dict:
    source = SOURCES[key]
    year, name = Period.year(fy), SAID[source]
    rows, claims, held = matched(reg, fy, source), _claims(reg, year), settings.tolerance(reg.firm_id, reg.client_id)
    of = lambda r: claims.get(_key(r), (dict.fromkeys(HEADS, ZERO), []))  # noqa: E731
    lead = [r for r in rows if r.origin == BOOKS or r.mate is None]  # one for each pair: that of the books
    parts = {p: sum(part_of(r) == p for r in lead) for p in PARTS}
    if part:  # a pair belongs where the books have it
        lead = [r for r in lead if part_of(r) == part]
        rows = [r for r in rows if part_of(r if r.origin == BOOKS or r.mate is None else r.mate) == part]
        there = {_key(r) for r in rows}
        claims = {k: v for k, v in claims.items() if k in there}
    counts = {v: sum(r.status == v for r in lead) for v in VIEWS}
    view = view if view in VIEWS else next((v for v in VIEWS if counts[v]), PARTLY)
    signed = lambda r: {"taxable_value": reconcile.sign(r) * r.taxable_value, **reconcile.credit(r)}  # noqa: E731

    def total(some) -> dict:
        out = dict.fromkeys(("taxable_value", *HEADS), ZERO)
        for r in some:
            for n, v in signed(r).items():
                out[n] += v
        return out

    seen, taken = set(), dict.fromkeys(HEADS, ZERO)
    for heads, _ in claims.values():
        reconcile._add(taken, heads)
    theirs = [r for r in rows if r.origin == TWOB and r.itc_available != "N" and not r.reverse_charge]
    unclaimed = [r for r in theirs if not any(of(r)[0].values()) and not (r.mate and any(of(r.mate)[0].values()))]
    summary = [{"label": f"As per {name}, dated in FY {fy}", **total(r for r in rows if r.origin == TWOB)}, {"label": "As per books, dated in the year", **total(r for r in rows if r.origin == BOOKS)}]
    summary.append({"label": "Difference", "strong": True, **{n: summary[0][n] - summary[1][n] for n in ("taxable_value", *HEADS)}})
    summary += [{"label": "Credit taken for documents of the year (completed monthly reconciliations)", "taxable_value": None, **taken}, {"label": f"In {name}, available, and no credit taken for it", **total(unclaimed)}]
    out = []
    for r in (x for x in lead if x.status == view):
        pair = [x for x in (r.mate, r) if x is not None]
        heads, months = next((of(x) for x in pair if any(of(x)[0].values())), of(r))
        notes = []
        if r.origin == TWOB and source == GstInwardDocument.S2A and r.filed_on:
            notes.append(f"The supplier filed on {r.filed_on:%d-%m-%Y}.")
        if any(x.itc_available == "N" for x in pair):
            notes.append(f"{name} says the credit is not available{next((': ' + x.itc_reason for x in pair if x.itc_reason), '')}.")
        out.append({"id": f"{r.origin}{r.id}", "reason": r.mismatch_reason, "differs": r.differs, "notes": notes, "claimed": heads, "claimed_in": months,
                    "sides": [{"origin": x.origin, "of": name if x.origin == TWOB else "Books", "doc_no": x.doc_no, "doc_date": x.doc_date, "supplier": x.supplier_name, "gstin": x.supplier_gstin, "kind": dict(GstInwardDocument._meta.get_field("doc_kind").choices).get(x.doc_kind, x.doc_kind),
                               "period": x.period, "reverse_charge": x.reverse_charge, "rates": ", ".join(f"{q.normalize():f}" for q in sorted(x.rates)), **signed(x)} for x in pair]})
        seen.add(r.id)
    remedy = {PARTLY: "Both have it, but something differs. Rectify the books, or ask the supplier for an amendment.", MATCHED: "Both have it and agree.",
              TWOB_ONLY: f"In {name} and not in the books. If it is a purchase of the client that was forgotten, its credit can be taken in the returns of {yearend.window(fy).label}; what is not taken then is in tables 8E or 8F of GSTR-9.",
              BOOKS_ONLY: f"In the books and not in {name}: the supplier has not declared it, or under another GSTIN, number or date. Credit taken for it is not allowed (rule 36(4))."}[view]
    return {"key": key, "name": name, "fy": fy, "part": part, "parts": [{"key": p, "label": said, "count": parts[p]} for p, said in PARTS.items() if parts[p] or p != OTHER], "with_rate": source == GstInwardDocument.S2A,
            "view": view, "remedy": remedy, "tolerance": rules.rupees(Decimal(held.value)), "tolerance_scope": held.said, "summary": summary, "rows": out[:MOST], "more": max(0, len(out) - MOST),
            "views": [{"key": v, "label": {PARTLY: "Partially Matched", TWOB_ONLY: f"{name[-2:]} only", BOOKS_ONLY: f"Not in {name[-2:]}", MATCHED: "Matched"}[v], "count": counts[v]} for v in VIEWS],
            "columns": [{"name": n, "label": figures.NAMES["value" if n == "taxable_value" else n]} for n in ("taxable_value", *HEADS)], "missing": _missing(reg, year, source), "none": not any(r.origin == TWOB for r in rows),
            "said": {"GSTR2A": "GSTR-2A keeps growing as suppliers file. Fetch it again shortly before the annual return is filed.", "GSTR2B": "GSTR-2B stands still: one statement for each month, those of the window after the year included."}[source]}


# ---------------------------------------------------------------- as a window, with the rows, columns and buttons of the monthly one

MOST_LINES = 3000  # on the screen; the Excel file has every one
TITLES = {B2B: "B2B - Purchases from registered persons", RC: "B2B RC - Reverse Chargeable Purchases from regd. Persons", NOTES: "Credit / Debit notes - Received from Registered Suppliers", OTHER: "Imports and ISD"}
BY_STATUS = {"partial": PARTLY, "twob": TWOB_ONLY, "books": BOOKS_ONLY, "matched": MATCHED}


def _answer(reg, year: Period, rows: list[Row]):
    """Each row that decides gets what was said about its document in the months: the availability, the remark, the credit taken."""
    said, claims = {}, _claims(reg, year)
    for r in GstReconRow.objects.filter(recon__registration=reg, doc_date__range=(year.start, year.end)).exclude(origin=TWOB, partner__isnull=False).order_by("recon__period_end", "id"):
        before = said.get(_key(r), ("", "", ""))
        said[_key(r)] = (r.availability or before[0], r.remarks or before[1], r.supply_type or before[2])
    for r in rows:
        if r.origin == TWOB and r.mate is not None:
            continue
        for x in (r, r.mate):
            if x is not None and _key(x) in said and not r.availability:
                r.availability, r.remarks, r.supply_type = said[_key(x)]
            if x is not None and _key(x) in claims and r.taken is None:
                r.taken, r.taken_in = claims[_key(x)]


def _counts(r: Row) -> bool:
    """The two defaults of the monthly reconciliation: a row of the books counts until it is answered, one of the statement does not."""
    return bool(r.taken) or r.availability in (("", reconcile.YES) if r.origin == BOOKS else (reconcile.YES,))


def _credit(r: Row) -> dict:
    return r.taken or (reconcile.credit(r) if _counts(r) else dict.fromkeys(HEADS, ZERO))


def _seen_in(r: Row, view: str) -> bool:
    if view in BY_STATUS:
        return r.status == BY_STATUS[view]
    if view == "all":
        return True
    if view in ("all_2b", "all_books"):
        return r.origin == (TWOB if view == "all_2b" else BOOKS)
    if r.origin == TWOB and r.mate is not None:
        return False
    return {"available": _counts(r), "not_available": r.availability == reconcile.NO, "pending": r.availability == reconcile.PENDING, "register": r.origin == BOOKS or _counts(r)}.get(view, False)


def _line(r: Row, short: str, states: dict, notes: dict) -> dict:
    signed = lambda n: f"{reconcile.sign(r) * n:f}" if n else "0.00"  # noqa: E731
    decides = r.origin == BOOKS or r.mate is None
    cells = {"supplier_name": r.supplier_name, "supplier_gstin": r.supplier_gstin, "doc_no": r.doc_no, "doc_date": r.doc_date.isoformat(), "invoice_value": f"{r.invoice_value:f}", "gst_rate": ", ".join(f"{q.normalize():f}" for q in sorted(r.rates)),
             "taxable_value": signed(r.taxable_value), "total_tax": signed(sum((getattr(r, h) for h in HEADS), ZERO)), **{h: signed(getattr(r, h)) for h in HEADS}, "place_of_supply": states.get(r.place_of_supply, r.place_of_supply),
             "doc_kind": notes.get(r.doc_kind, dict(GstInwardDocument.KINDS).get(r.doc_kind, r.doc_kind)) + (" (amended)" if r.amended else ""), "origin": "Books" if r.origin == BOOKS else short, "mismatch": {"TAX": "Tax", "INVOICE_DETAILS": "Invoice details"}.get(r.mismatch_reason, "")}
    said = []
    if decides:
        cells |= {"availability": r.availability, "remarks": r.remarks, "supply_type": r.supply_type, "taken_in": ", ".join(r.taken_in), **{f"itc_{h}": f"{v:f}" if v else "0.00" for h, v in _credit(r).items()}}
        theirs = r if r.origin == TWOB else r.mate
        if theirs is not None and theirs.filed_on and short == "2A":
            said.append(f"The supplier filed on {theirs.filed_on:%d-%m-%Y}.")
        if theirs is not None and theirs.itc_available == "N":
            said.append(f"GSTR-{short} says the credit is not available{': ' + theirs.itc_reason if theirs.itc_reason else ''}.")
    return {"key": f"{r.origin}{r.id}", "id": r.id if r.origin == BOOKS else -r.id, "partner": None if r.mate is None else r.mate.id if r.mate.origin == BOOKS else -r.mate.id, "origin": r.origin, "cells": cells, "typed": [], "open": decides, "can": [], "status": r.status,
            "status_label": dict(GstReconRow._meta.get_field("status").choices).get(r.status, ""), "reason": r.mismatch_reason, "differs": r.differs, "notes": said, "month": {"on": r.period_end, "label": r.period} if r.origin == BOOKS else None}


def window(reg, fy: str, key: str, part: str, view: str = "", whole: bool = False) -> dict:
    """One of the three tables against the statement of the year. Nothing is answered here: what stands in the columns of the credit
    was said in the month of the purchase, and a purchase is corrected there. whole: every row, for the Excel file."""
    from .recon_screen import DEFAULTS, FOOTNOTE, _columns, _summary
    from .purchases import note_kinds
    if part not in PARTS:
        raise BusinessRuleError(f"There is no table '{part}'.", status_code=404)
    with reading():
        source, year = SOURCES[key], Period.year(fy)
        name, short, held = SAID[source], SAID[source][-2:], settings.tolerance(reg.firm_id, reg.client_id)
        rows = [r for r in matched(reg, fy, source) if part_of(r if r.origin == BOOKS or r.mate is None else r.mate) == part]
        _answer(reg, year, rows)
        lead = sorted((r for r in rows if r.origin == BOOKS or r.mate is None), key=lambda r: (r.supplier_name.lower(), r.supplier_gstin, r.doc_date, r.doc_no))
        in_order = [x for r in lead for x in ((r.mate, r) if r.mate is not None else (r,))]
        table = reconcile.P_NOTES if part == NOTES else reconcile.P_RC if part == RC else reconcile.P_B2B
        the = lambda text: text.replace("GSTR-2B", name).replace("2B", short)  # noqa: E731
        step = lambda k, label, says: {"key": k, "label": the(label), "says": says, "count": sum(_seen_in(r, k) for r in (lead if k not in ("all_2b", "all_books") else in_order)), "open": 0}  # noqa: E731
        says = {"partial": "Both have it, but something differs. Correct the books in the month of the purchase, or ask the supplier for an amendment.", "matched": "Both have it and agree.",
                "twob": f"The books have no such invoice. If it is a forgotten purchase of the client, its credit can be taken in the returns of {yearend.window(fy).label}; what is not taken then is in tables 8E or 8F of GSTR-9.",
                "books": f"{name} has no such invoice: the supplier has not declared it, or under another GSTIN, number or date. Credit taken for it is not allowed (rule 36(4)).",
                "available": "Rows whose credit is taken, as answered in the months.", "not_available": "Rows marked No in their month: the credit is not taken."}
        steps = [{**step(k, label, says[k]), "number": i} for i, (k, label, _) in enumerate(reconcile.STEPS, 1)]
        views = [step(k, label, says[k]) for k, label, _ in reconcile.VIEWS]
        others = [step(k, label, the(text)) for k, label, text in reconcile.others_list()]
        known = {x["key"]: x for x in [*steps, *views, *others]}
        view = "all" if part == NOTES or view not in known else view
        found = in_order if view == "all" else [x for r in lead if _seen_in(r, view) for x in ((r.mate, r) if r.mate is not None and view in ("partial", "matched") else (r,))] if view not in ("all_2b", "all_books") else [r for r in in_order if _seen_in(r, view)]
        with_rate = source == GstInwardDocument.S2A or rules.applies("purchases_by_rate", year.start)
        columns = [{**c, "read_only": True} for c in _columns(settings.shown(reg.firm_id, reg.client_id), rows, reconcile.NOTES[0] if part == NOTES else "all", table, with_rate)]
        for c in columns:
            if c["name"] == "origin":
                c["hint"] = f"{short}: from {name}. Books: from the purchases of the client"
            elif c["name"] == "remarks":
                c["hint"] = "Written in the month of the purchase"
        if with_rate and not any(c["name"] == "gst_rate" for c in columns):  # the notes of a month have no rate, those of the year do
            columns.insert(next(i for i, c in enumerate(columns) if c["name"] == "invoice_value") + 1, {"name": "gst_rate", "label": "Tax Rate(%)", "kind": "text", "options": [], "read_only": True, "asked": False, "hint": ""})
        columns.append({"name": "taken_in", "label": "Credit taken in", "kind": "text", "options": [], "read_only": True, "asked": False, "hint": "The completed monthly reconciliation its credit was taken in"})
        shown = found if whole else found[:MOST_LINES]
        states, notes = dict(lists.pairs(lists.STATE)), dict(note_kinds())
        total = {c["name"]: ZERO for c in columns if c["kind"] == "amount" and c["name"] != "invoice_value"}
        for r in (x for x in found if x.origin == BOOKS or x.mate is None or view == "all_2b"):
            credit = _credit(r)
            for n in total:
                total[n] += credit[n[4:]] if n.startswith("itc_") else reconcile.sign(r) * (sum((getattr(r, h) for h in HEADS), ZERO) if n == "total_tax" else getattr(r, n))
        out = {"key": key, "name": name, "short": short, "fy": fy, "part": part, "title": TITLES[part], "view": view, "says": "" if part == NOTES else known[view]["says"], "steps": steps, "views": views, "others": others, "tolerance": settings.tolerance_json(held),
               "fixed": 3, "columns": columns, "rows": [_line(r, short, states, notes) for r in shown], "more": len(found) - len(shown), "total": total, "missing": _missing(reg, year, source), "none": not any(r.origin == TWOB for r in rows), "summary": None,
               "said": {"GSTR2A": "GSTR-2A keeps growing as suppliers file. Download it again shortly before the annual return is filed.", "GSTR2B": "GSTR-2B stands still: one statement for each month, those of the window after the year included."}[source]}
        if part != NOTES:
            out["summary"] = _of_credit(rows, lead, columns, the, _summary, DEFAULTS, FOOTNOTE)
        return out


def _of_credit(rows, lead, columns, the, summary, defaults, footnote) -> dict:
    nothing = lambda: dict.fromkeys(HEADS, ZERO)  # noqa: E731
    theirs, books, only, taken, left = nothing(), nothing(), nothing(), nothing(), nothing()
    for r in rows:
        if r.origin == TWOB and reconcile.available_per_2b(r):
            reconcile._add(theirs, reconcile.credit(r))
            if not (r.mate or r).taken:
                reconcile._add(left, reconcile.credit(r))
    for r in lead:
        reconcile._add(books if r.origin == BOOKS else only, _credit(r))
        if r.taken:
            reconcile._add(taken, r.taken)
    n = {"per_2b": theirs, "books": books, "only_2b": only, "difference": {h: theirs[h] - books[h] - only[h] for h in HEADS}, "parts": [{"key": "taken", "label": "Credit taken in completed monthly reconciliations", "values": taken}, {"key": "left", "label": the("In GSTR-2B, available, and no credit taken for it"), "values": left}],
         "unanswered_books": sum(r.origin == BOOKS and not r.availability and not r.taken for r in lead)}
    out = summary(n, columns, {"total": nothing()})
    for x in out["rows"]:
        x["label"] = the(x["label"])
    return {**out, "total": None, "note": the("As per 2B: the credit GSTR-2B says is available, of the documents dated in the year. Credit notes are taken off everywhere."), "defaults": [the(x) for x in defaults], "footnote": footnote}


SHEETS = {B2B: "B2B", RC: "B2B-RC", NOTES: "Dr notes-B2B", OTHER: "Imports and ISD"}


def workbook(reg, fy: str, key: str, part: str, view: str) -> tuple[str, bytes]:
    """The rows of one view of a table; without a table: every row of every table, a sheet for each."""
    from .recon_screen import as_file
    if not part:
        name = SAID[SOURCES[key]]
        made = [(p, window(reg, fy, key, p, "all", whole=True)) for p in PARTS]
        return f"{name}-vs-Books-{reg.gstin}-FY-{fy}.xlsx", as_file([(w, SHEETS[p], f"{name} vs Books, {reg.gstin}, FY {fy}: {TITLES[p]}") for p, w in made if w["rows"] or p != OTHER], name)
    p = window(reg, fy, key, part, view, whole=True)
    here = next((x["label"] for x in [*p["steps"], *p["views"], *p["others"]] if x["key"] == p["view"]), "")
    return f"{p['name']}-vs-Books-{reg.gstin}-FY-{fy}-{part}-{p['view']}.xlsx", as_file([(p, f"{p['name']} vs Books", f"{p['name']} vs Books, {reg.gstin}, FY {fy}: {p['title']}, {here}")], p["name"])


def _missing(reg, year: Period, source: str) -> list[str]:
    if source == GstInwardDocument.S2A:
        there = GstInwardDocument.objects.filter(registration=reg, source=source, period_type=YEAR, period_start=year.start).exists()
        return [] if there else [f"GSTR-2A of FY {year.financial_year} is not fetched."]
    from .compare import _never_fetched
    return [f"GSTR-2B {label} is not fetched." for label in _never_fetched(reg, year)]


# ---------------------------------------------------------------- the lines of the annual screen

def there_was(key: str, year: Period) -> bool:
    """GSTR-2B did not exist in every year; the table of what GSTR-9 consists of knows it."""
    from . import annual
    return any(s.key == key for s in annual.schedules("GSTR9", year.start))


def lines(reg, year: Period) -> list[dict]:
    """The two reconciliations with their three parts: what the statement has of each, and what the books have. Nothing is
    matched for it: that is done when one of them is opened."""
    out, D = [], GstInwardDocument
    of_books = _by_part(D.objects.filter(registration=reg, source=D.BOOKS, doc_date__range=(year.start, year.end)))
    for key, source in SOURCES.items():
        if not there_was(key, year):
            continue
        name, missing = SAID[source], _missing(reg, year, source)
        held = _by_part(_of_statement(reg, year, source))
        fetched = any(x["count"] for x in held.values())
        rows = []
        for part, said in PARTS.items():
            mine, books = held[part], of_books[part]
            if part == OTHER and not mine["count"] and not books["count"]:
                continue
            rows.append({"part": part, "label": said, "count": mine["count"], "books": books["count"], **{v: (mine if fetched else books)[v] if (mine if fetched else books)["count"] else None for v in VALUES},
                         "note": (f"In the books: {books['count']}" if books["count"] != mine["count"] else "") if fetched else "From the books" if books["count"] else ""})
        out.append({"key": key, "label": f"{name} Annual Reconciliation", "fetched": fetched, "missing": missing[:3] + ([f"and {len(missing) - 3} more"] if len(missing) > 3 else []), "rows": rows})
    return out


def _of_statement(reg, year: Period, source: str):
    """The documents yearend.statement_documents() finds, without those that were corrected later."""
    D = GstInwardDocument
    mine = D.objects.filter(registration=reg, source=source, doc_date__range=(year.start, year.end)).exclude(doc_kind="TDS")
    if source == D.S2B:
        mine = mine.filter(period_start__gte=year.start, period_end__lte=yearend.window(year.financial_year).end)
    if not mine.filter(amended=True).exists():
        return mine
    found = list(mine.only("id", "supplier_gstin", "doc_no", "doc_date", "original_no", "original_date", "amended"))
    for d in found:
        d.origin = TWOB
    old = matching.replaced(found)
    return mine.exclude(pk__in=[d.pk for d in found if id(d) in old])


def _by_part(documents) -> dict[str, dict]:
    out = {p: {"count": 0, **dict.fromkeys(VALUES, ZERO)} for p in PARTS}
    K = _Kind
    for kind, reverse, n in documents.order_by().values_list("doc_kind", "reverse_charge").annotate(n=Count("id")):
        out[part_of(K(kind, reverse))]["count"] += n
    sums_ = GstInwardDocumentLine.objects.filter(document__in=documents.order_by().values("pk")).order_by().values("document__doc_kind", "document__reverse_charge").annotate(**{f"of_{a}": Sum(a) for a in matching.AMOUNTS})
    for x in sums_:
        k = K(x["document__doc_kind"], x["document__reverse_charge"])
        for v, a in zip(VALUES, ("taxable_value", *HEADS), strict=True):
            out[part_of(k)][v] += reconcile.sign(k) * x[f"of_{a}"]
    return out


@dataclass
class _Kind:
    doc_kind: str
    reverse_charge: bool
