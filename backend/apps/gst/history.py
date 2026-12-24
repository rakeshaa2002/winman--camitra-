"""
What needs more than one period of a client. Each is one query, because a client has one record with every period in it.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db.models import Sum

from . import rules
from .models import COMPOSITION, GstExport, GstFigure, GstInvoice, GstLargeSale, GstNote, GstNoteUnregistered, GstRegistration, GstTurnover
from .periods import Period, financial_year, month_start, start_of, year_start
from .reading import is_reading, once
from .registrations import turnover


INVOICES, NOTES = (GstInvoice, GstLargeSale, GstExport), (GstNote, GstNoteUnregistered)  # each has one series of numbers


def used_before(reg: GstRegistration, doc_no: str, doc_date: dt.date, but_not: int | None = None, table: str = "B2B") -> list:
    """Invoices (or notes) of this GSTIN with the same number in the same financial year, in whatever period and table they
    were reported. but_not: the row itself. The portal refuses a number used twice in a year; only the whole history can say
    so before it is sent."""
    year = Period.year(financial_year(doc_date))
    group = next(group for group in (INVOICES, NOTES) if table in [m.TABLE for m in group])
    if is_reading():  # many are looked up one after the other: all numbers of the year are read once
        held = once(("numbers", reg.pk, year.start, group), lambda: _numbers(reg, year, group))
        return [r for r in held.get(doc_no, []) if not (r.TABLE == table and r.pk == but_not)]
    found = []
    for model in group:
        rows = model.objects.filter(ret__registration=reg, doc_no=doc_no, doc_date__range=(year.start, year.end)).select_related("ret")
        found += rows.exclude(pk=but_not) if model.TABLE == table else rows
    return found


def same_document(row, other) -> bool:
    """Whether two rows with one number are one document told twice on purpose: a filed row and its amendment, or the two
    halves of a correction of a document filed in the wrong table. Neither is a number used twice."""
    for a, b in ((row, other), (other, row)):
        if getattr(a, "original_no", "") and type(a) is type(b) and (a.original_no, a.original_date) == (b.doc_no, b.doc_date):
            return True
        if getattr(a, "correction", "") and a.correction == getattr(b, "correction", ""):
            return True
        if getattr(a, "correction", "") and b.pk and hasattr(b, "amended_by") and b.amended_by.filter(correction=a.correction).exists():
            return True
    return False


def _numbers(reg, year, group) -> dict[str, list]:
    held: dict[str, list] = {}
    for model in group:
        for row in model.objects.filter(ret__registration=reg, doc_date__range=(year.start, year.end)).select_related("ret"):
            held.setdefault(row.doc_no, []).append(row)
    return held


def declared_next_year(reg: GstRegistration, fy: str) -> list[GstInvoice]:
    """Invoices of this year reported in the first months of the next one: tables 10, 11 and 14 of GSTR-9."""
    year = Period.year(fy)
    after = month_start(year.end, 1)
    until = month_start(after, int(rules.for_year("next_year_months", fy)))
    return list(GstInvoice.objects.filter(ret__registration=reg, doc_date__range=(year.start, year.end), ret__period_start__gte=after, ret__period_end__lt=until).select_related("ret"))


def turnover_in_state(reg: GstRegistration, fy: str) -> tuple[Decimal | None, str]:
    """(turnover of the GSTIN in the year, where it is from): the portal's figure, or what the returns kept here add up to."""
    said = turnover(reg, fy, GstTurnover.STATE)
    if said is not None:
        return said, "portal"
    from . import sums
    year, total = Period.year(fy), None
    mine = reg.returns.filter(period_start__gte=year.start, period_end__lte=year.end)
    found = sums.turnover(mine.filter(form__in=sums.FORM_OF_SALES))
    if found is not None:
        total = found
    composition = GstFigure.objects.filter(ret__in=mine.filter(form="CMP08"), key__startswith="out.", key__endswith=".value").aggregate(s=Sum("value"))["s"]
    if composition is not None:
        total = (total or Decimal(0)) + composition
    return total, "returns" if total is not None else ""


def composition_service_cap(reg: GstRegistration, fy: str) -> dict:
    """How much in services a composition taxpayer may supply in the year: a part of LAST year's turnover in the state, or
    the fixed amount if that is more. A supplier u/s 10(2A) has no such cap."""
    start = start_of(fy)
    span = reg.type_on(max(start, reg.valid_from))
    if span is None or span.tax_payer_type != COMPOSITION or span.composition_category == "SERVICES":
        return {"cap": None, "why": "The cap is for composition taxpayers u/s 10(1) only."}
    before = financial_year(year_start(start) - dt.timedelta(days=1))
    amount, source = turnover_in_state(reg, before)
    floor = rules.for_year("composition_service_floor", fy)
    part = (amount or Decimal(0)) * rules.for_year("composition_service_percent", fy) / 100
    return {"cap": max(floor, part), "turnover": amount, "turnover_from": source, "year": before,
            "why": f"Turnover of FY {before} is not known, so only the fixed amount can be shown." if amount is None else f"The higher of {rules.for_year('composition_service_percent', fy).normalize():f}% of Rs {rules.rupees(amount)} and Rs {rules.rupees(floor)}."}
