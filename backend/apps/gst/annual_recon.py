"""
The books of a whole year against the statements of the portal, once against each:

  GSTR-2A   keeps growing: it has the suppliers who filed late as well
  GSTR-2B   stands still once a month: it has what the credit was actually claimed against

An invoice of the year that is in 2A and in no 2B is what the monthly reconciliation cannot see. Both are matched with the
engine of the monthly one (matching.py); only the period is a year. Nothing is decided or stored here.

Which documents belong to the year is asked of their own date, in the books as well as in the statements. With each comes the
credit that was taken for it in a completed monthly reconciliation, and in which.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, fields
from decimal import Decimal

from . import figures, matching, reconcile, rules, settings, yearend
from .models import BOOKS, BOOKS_ONLY, MATCHED, PARTLY, TWOB, TWOB_ONLY, GstInwardDocument, GstReconRow
from .periods import YEAR, Period
from .reading import reading
from .sums import HEADS, ZERO

SOURCES = {"R2A": GstInwardDocument.S2A, "R2B": GstInwardDocument.S2B}
COPIED = ("doc_kind", "supplier_gstin", "supplier_name", "doc_no", "doc_date", "original_no", "original_date", "amended", "place_of_supply", "reverse_charge", "invoice_value")
VIEWS = (PARTLY, TWOB_ONLY, BOOKS_ONLY, MATCHED)
SAID = {"GSTR2A": "GSTR-2A", "GSTR2B": "GSTR-2B"}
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
    itc_available: str = ""
    itc_reason: str = ""
    filed_on: object = None
    apart: tuple = ()
    taxable_value: Decimal = ZERO
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    status: str = ""
    mismatch_reason: str = ""
    differs: list = field(default_factory=list)
    mate: object = None


assert {"status", "mismatch_reason", "differs", "mate", "apart"} <= {f.name for f in fields(Row)}  # what matching.match() reads and writes


def _row(origin: str, d: GstInwardDocument) -> Row:
    out = Row(origin, d.pk, *(getattr(d, n) for n in COPIED), d.period.label, d.itc_available, d.itc_reason, d.supplier_filed_on)
    for x in d.lines.all():
        for name in matching.AMOUNTS:
            setattr(out, name, getattr(out, name) + getattr(x, name))
    return out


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


def payload(reg, fy: str, key: str, view: str = "") -> dict:
    with reading():
        return _payload(reg, fy, key, view)


def _payload(reg, fy, key, view) -> dict:
    source = SOURCES[key]
    year, name = Period.year(fy), SAID[source]
    rows, claims, held = matched(reg, fy, source), _claims(reg, year), settings.tolerance(reg.firm_id, reg.client_id)
    of = lambda r: claims.get(_key(r), (dict.fromkeys(HEADS, ZERO), []))  # noqa: E731
    lead = [r for r in rows if r.origin == BOOKS or r.mate is None]  # one for each pair: that of the books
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
                               "period": x.period, "reverse_charge": x.reverse_charge, **signed(x)} for x in pair]})
        seen.add(r.id)
    remedy = {PARTLY: "Both have it, but something differs. Rectify the books, or ask the supplier for an amendment.", MATCHED: "Both have it and agree.",
              TWOB_ONLY: f"In {name} and not in the books. If it is a purchase of the client that was forgotten, its credit can be taken in the returns of {yearend.window(fy).label}; what is not taken then is in tables 8E or 8F of GSTR-9.",
              BOOKS_ONLY: f"In the books and not in {name}: the supplier has not declared it, or under another GSTIN, number or date. Credit taken for it is not allowed (rule 36(4))."}[view]
    return {"key": key, "name": name, "fy": fy, "view": view, "remedy": remedy, "tolerance": rules.rupees(Decimal(held.value)), "tolerance_scope": held.said, "summary": summary, "rows": out[:MOST], "more": max(0, len(out) - MOST),
            "views": [{"key": v, "label": {PARTLY: "Partially Matched", TWOB_ONLY: f"{name} only", BOOKS_ONLY: "Books only", MATCHED: "Matched"}[v], "count": counts[v]} for v in VIEWS],
            "columns": [{"name": n, "label": figures.NAMES["value" if n == "taxable_value" else n]} for n in ("taxable_value", *HEADS)], "missing": _missing(reg, year, source), "none": not any(r.origin == TWOB for r in rows),
            "said": {"GSTR2A": "GSTR-2A keeps growing as suppliers file. Fetch it again shortly before the annual return is filed.", "GSTR2B": "GSTR-2B stands still: one statement for each month, those of the window after the year included."}[source]}


def _missing(reg, year: Period, source: str) -> list[str]:
    if source == GstInwardDocument.S2A:
        there = GstInwardDocument.objects.filter(registration=reg, source=source, period_type=YEAR, period_start=year.start).exists()
        return [] if there else [f"GSTR-2A of FY {year.financial_year} is not fetched."]
    from .compare import _never_fetched
    return [f"GSTR-2B {label} is not fetched." for label in _never_fetched(reg, year)]
