"""
What the department compares by itself, looked at before it does.

  comparison()    GSTR-1 against GSTR-3B (a difference brings a notice in DRC-01B, rule 88C) and GSTR-2B against GSTR-3B
                  (DRC-01C, rule 88D), for each kind of tax, with the figures as they are now: before anything is filed
  only_in_2a()    invoices a supplier declared after GSTR-2B was made. GSTR-2B of a month is a picture that never changes,
                  GSTR-2A goes on; so these are in no GSTR-2B at all and a monthly reconciliation cannot find them

From which amount on a notice is sent is for the department to say and can change. Here every difference counts that is
larger than the one that is ignored in the reconciliation.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Prefetch

from . import figures, ims_issued, reconcile, rules, settings, sums
from .matching import CREDIT_NOTE, bare
from .models import GstInwardDocument, GstInwardDocumentLine, GstReturn
from .periods import Period, year_start
from .reading import once
from .sums import HEADS, VALUES, ZERO

LIABILITY = [("3.1(a)", "Outward taxable supplies"), ("3.1(b)", "Exports / SEZ supply (zero rated)")]
CREDIT = [(reconcile.GOODS, "Import of Goods"), (reconcile.REVERSE, "Inward supplies with reverse charge"), (reconcile.ISD, "ISD credits"), (reconcile.OTHERS, "Others")]
RECLAIMED = "4(D)(1)"
ISSUED = {"DRC-01B": "GSTR-1 against GSTR-3B: the tax on sales", "DRC-01C": "GSTR-2B against GSTR-3B: the input credit"}


def _row(key: str, label: str, first: dict, second: dict, columns, note: str = "", total=False) -> dict:
    diff = {c: first.get(c, ZERO) - second.get(c, ZERO) for c in columns}
    return {"key": key, "label": label, "first": {c: first.get(c, ZERO) for c in columns}, "second": {c: second.get(c, ZERO) for c in columns}, "difference": diff, "note": note, "total": total}


def _sum(rows: list[dict], columns) -> tuple[dict, dict]:
    return tuple({c: sum((r[side][c] for r in rows), ZERO) for c in columns} for side in ("first", "second"))


def _money(of: dict, only=None) -> str:
    return ", ".join(f"{figures.NAMES[h]} Rs {rules.rupees(abs(v))}" for h, v in of.items() if h in HEADS and (only is None or only(v)))


def comparison(reg, period: Period) -> dict:
    return once(("comparison", reg.pk, period), lambda: _comparison(reg, period))


def _comparison(reg, period: Period) -> dict:
    """The period is that of GSTR-3B: a month, or the quarter under QRMP."""
    ret = reconcile.return_for(reg, period)
    thought = ret or GstReturn(firm_id=reg.firm_id, registration=reg, form="GSTR3B", period_type=period.type, period_start=period.start, period_end=period.end, financial_year=period.financial_year)
    ignored = Decimal(settings.tolerance(reg.firm_id, reg.client_id, ret).value)
    sheet = figures.Sheet(thought) if ret else None
    return {"period": period.label, "on": period.end, "return": ret.id if ret else None, "filed_on": ret.filed_on if ret else None, "ignored": ignored,
            "tables": [_liability(thought, sheet, ignored), _input_credit(reg, thought, sheet, period, ignored)]}


def _table(notice: str, title: str, first: str, second: str, rows: list, columns, ignored, notes, says) -> dict:
    a, b = _sum(rows, columns)
    total = _row("total", "Total", a, b, columns, total=True)
    off = [r["key"] for r in rows if any(abs(r["difference"][c]) > ignored for c in columns if c in HEADS)]
    more = {h: v for h, v in total["difference"].items() if h in HEADS and abs(v) > ignored}
    level, text = says(more, off)
    return {"notice": notice, "about": ISSUED[notice], "title": title, "first": first, "second": second, "columns": [{"name": c, "label": figures.NAMES[c]} for c in columns], "rows": [*rows, total], "differs": off, "level": level, "text": text, "notes": [n for n in notes if n]}


def _liability(ret: GstReturn, sheet, ignored) -> dict:
    corrected = figures.correction_of(ret)
    sources = [*figures.sales_sources(ret), *([corrected] if corrected and not figures.by_itself(ret) else [])]  # rule 88C: GSTR-1 as amended by GSTR-1A
    declared = sums.outward(sources, extra=ims_issued.added_back(ret.registration, ret.period))
    paid = figures.outward_values(sheet, figures._from_sales(ret)) if sheet else {}
    rows = [_row(key, f"{key} {label}", declared[key], paid.get(key, {}), VALUES) for key, label in LIABILITY]
    first = figures.sales_of(ret)
    notes = ["" if first else f"GSTR-1 {ret.period.label} is not opened here yet, so it counts as nothing.", f"GSTR-1 {ret.period.label} is not recorded as filed: its figures are those entered so far." if first and first.filed_on is None else "", "" if sheet else f"GSTR-3B {ret.period.label} is not opened here yet, so it counts as nothing.",
             "With IFF of the first months, if it was filed." if any(r.form == "IFF" for r in sources) else "", corrected and f"With {corrected}{'' if corrected.filed_on else ', which is not filed yet: its figures are those entered so far'}.", ims_issued.in_comparison(ret)]

    def says(more, off):
        if not more and not off:
            return "ok", "The tax declared in GSTR-1 and the tax in GSTR-3B are the same."
        if any(v > 0 for v in more.values()):
            return "error", f"GSTR-1 declares more tax than GSTR-3B: {_money(more, lambda v: v > 0)}. For such a difference the department sends a notice in DRC-01B. Correct the return that is wrong, before GSTR-3B is filed."
        if more:
            return "warning", f"GSTR-3B has more tax than GSTR-1: {_money(more)}. If a sale is missing in GSTR-1, the customer gets no credit for it."
        return "warning", f"The sum is the same, but {' and '.join(off)} differ: the tax is in the wrong row."
    return _table("DRC-01B", "Tax on sales", "GSTR-1", "GSTR-3B", rows, VALUES, ignored, notes, says)


def _input_credit(reg, ret: GstReturn, sheet, period: Period, ignored) -> dict:
    there, recon = reconcile.fetched(reg, period), reconcile.find(reg, period)
    given = available(reg, period)
    taken = {key: sheet.heads(key, figures.suggested_itc(ret).get(key)) if sheet else {} for key, _ in CREDIT}
    rows = [_row(key, f"{key} {label}", given[key], taken[key], HEADS) for key, label in CREDIT]
    again = sheet.heads(RECLAIMED) if sheet else {}
    if any(again.values()):
        rows.append(_row(RECLAIMED, "Of 'Others': reclaimed now, in GSTR-2B of an earlier month", {}, {h: -v for h, v in again.items()}, HEADS))
    notes = ["" if there else f"GSTR-2B {period.label} has not been fetched, so it counts as nothing.", "Import of services, 4(A)(2), is never in GSTR-2B and is left out.", "Credit the department says is not available is left out of the side of GSTR-2B."]
    if recon and recon.completed_at:
        n = reconcile.totals(recon)["not_in_2b_lines"]
        late = {h: sum((of[h] for of in n.values()), ZERO) for h in HEADS}
        if any(late.values()):
            notes.append(f"In the reconciliation, credit of {_money(late, bool)} is taken that is not in GSTR-2B of {period.label}: invoices only in the books, or pending ones of earlier months. Keep the reason at hand.")

    def says(more, off):
        if not there and more:
            return "warning", "GSTR-2B has not been fetched, so the credit cannot be compared."
        if not more and not off:
            return "ok", "GSTR-3B takes the credit GSTR-2B has."
        if any(v < 0 for v in more.values()):
            return "error", f"GSTR-3B takes more credit than GSTR-2B has: {_money(more, lambda v: v < 0)}. For such a difference the department sends a notice in DRC-01C. Credit without an entry in GSTR-2B is not allowed (s.16(2)(aa), rule 36(4))."
        if more:
            return "warning", f"GSTR-2B has more credit than GSTR-3B takes: {_money(more)}. That is right for rows left pending or marked No; otherwise it is credit left behind."
        return "warning", f"The sum is the same, but {' and '.join(off)} differ: the credit is in the wrong row."
    return _table("DRC-01C", "Input credit", "GSTR-2B", "GSTR-3B", rows, HEADS, ignored, notes, says)


def available(reg, period: Period) -> dict[str, dict]:
    """The credit GSTR-2B says is available, by the lines of table 4(A). Credit notes are taken off."""
    out = {key: dict.fromkeys(HEADS, ZERO) for key in reconcile.LINES}
    D = GstInwardDocument
    for d in D.objects.filter(registration=reg, source=D.S2B, period_start=period.start, period_end=period.end).exclude(itc_available="N").prefetch_related("lines"):
        for x in d.lines.all():
            for h in HEADS:
                out[reconcile.line_of(d)][h] += reconcile.sign(d) * getattr(x, h)
    return out


def warning(ret: GstReturn) -> list[dict]:
    """For the list of what to look at, and for the question before GSTR-3B is recorded as filed."""
    reg = ret.registration
    return [{"level": t["level"], "notice": t["notice"], "text": t["text"]} for t in comparison(reg, ret.period)["tables"] if t["level"] == "error" or t["level"] == "warning" and t["differs"]]


# ---------------------------------------------------------------- what GSTR-2B never showed

def _identity(d) -> tuple:
    return (d.supplier_gstin, bare(d.doc_no), year_start(d.doc_date), d.doc_kind == CREDIT_NOTE)


def only_in_2a(reg, year: Period) -> dict:
    """Documents of the GSTR-2A of a year that are in no GSTR-2B of this GSTIN."""
    D = GstInwardDocument
    of = lambda source: D.objects.filter(registration=reg, source=source)  # noqa: E731
    in_2b = {_identity(d) for d in of(D.S2B).only("supplier_gstin", "doc_no", "doc_date", "doc_kind")}
    booked = defaultdict(list)
    for d in of(D.BOOKS):
        booked[_identity(d)].append(d)
    rows, total, seen = [], dict.fromkeys(sums.VALUES, ZERO), 0
    for d in of(D.S2A).filter(period_start=year.start, period_end=year.end).exclude(doc_kind="TDS").prefetch_related(Prefetch("lines", GstInwardDocumentLine.objects.all())):
        seen += 1
        if _identity(d) in in_2b:
            continue
        amounts = {n: sum((getattr(x, n) for x in d.lines.all()), ZERO) for n in ("taxable_value", *HEADS)}
        books = booked.get(_identity(d))
        for n, column in zip(sums.VALUES, ("taxable_value", *HEADS), strict=True):
            total[n] += reconcile.sign(d) * amounts[column]
        rows.append({"id": d.id, "kind": d.get_doc_kind_display(), "supplier": d.supplier_name, "gstin": d.supplier_gstin, "no": d.doc_no, "date": d.doc_date, "filed_on": d.supplier_filed_on, "amended": d.amended, "reverse_charge": d.reverse_charge,
                     "sign": reconcile.sign(d), "value": amounts["taxable_value"], **{h: amounts[h] for h in HEADS}, "books": books[0].period.label if books else ""})
    return {"year": year.label, "on": year.end, "rows": rows, "total": total, "seen": seen, "missing": _never_fetched(reg, year), "columns": [{"name": c, "label": figures.NAMES[c]} for c in VALUES]}


def _never_fetched(reg, year: Period) -> list[str]:
    """The periods of the year whose GSTR-2B is not here: an invoice can be listed only because of that."""
    from .intake.board import due_periods
    here = reconcile.periods_fetched(reg)
    return [p.label for p in sorted(due_periods(reg, "GSTR2B")) if p.financial_year == year.financial_year and (p.start, p.end) not in here]


