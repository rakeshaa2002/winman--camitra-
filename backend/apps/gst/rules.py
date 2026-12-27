"""
GST figures by date. Every rate, limit and wait comes from here; there is none in the code.

A figure is asked for a day (value) or for a financial year (for_year). A figure can change within a year, as the limit
for B2C Large did on 1 August 2024: for_year gives the one the year began with, and changes_in says that there was a change.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_CEILING, Decimal

from apps.core.exceptions import BusinessRuleError
from apps.core.reading import law

from .models import GstRateParam, GstState
from .periods import Period, start_of
from .reading import once


LAKH = 10 ** 5


def _table() -> dict[str, list[GstRateParam]]:
    """parameter -> its figures, oldest first: the whole rate table, read once."""
    def read():
        out: dict = {}
        for row in GstRateParam.objects.order_by("valid_from"):
            out.setdefault(row.parameter, []).append(row)
        return out
    return once("rate table", lambda: law("gst rate table", read))


def _states() -> list[GstState]:
    return once("states", lambda: law("gst states", lambda: list(GstState.objects.order_by("code", "valid_from"))))


def _latest(parameter: str, on: dt.date, option: str | None = None) -> GstRateParam | None:
    """The figure that began last, on the day or before; option None: whichever option it is of."""
    return next((r for r in reversed(_table().get(parameter, [])) if r.valid_from <= on and option in (None, r.option)), None)


def rupees(value) -> str:
    """12,34,567: grouped the Indian way, paise only if there are any."""
    whole, _, part = f"{Decimal(value):.2f}".partition(".")
    sign, whole = ("-", whole[1:]) if whole.startswith("-") else ("", whole)
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        head, last = head[:-2], head[-2:]
        groups.insert(0, last)
    return sign + ",".join([*groups, tail]) + (f".{part}" if part.strip("0") else "")


def value(parameter: str, on: dt.date, option: str = "") -> Decimal:
    row = _latest(parameter, on, option)
    if row is None or (row.valid_to and row.valid_to < on):
        raise BusinessRuleError(f"No '{parameter}{' ' + option if option else ''}' is entered for {on:%d-%m-%Y}. Add it to the GST rate table.", code="no_rule")
    return row.value


def applies(parameter: str, on: dt.date) -> bool:
    """A rule that is in force from a date on, with no figure of its own."""
    row = _latest(parameter, on)
    return row is not None and row.value > 0 and (row.valid_to is None or row.valid_to >= on)


def since(parameter: str) -> dt.date | None:
    """The day from which the rule table has it, or None."""
    rows = _table().get(parameter)
    return rows[0].valid_from if rows else None


def lakhs(value) -> str:
    """2,50,000 as "2.5 lakhs"; what is no round figure of lakhs is written out."""
    n = Decimal(value) / LAKH
    if n < 1 or n != round(n, 2):
        return rupees(value)
    return f"{n.normalize():f} lakh{'' if n == 1 else 's'}"


def for_year(parameter: str, fy: str, option: str = "") -> Decimal:
    return value(parameter, start_of(fy), option)


def changes_in(parameter: str, fy: str, option: str = "") -> list[dt.date]:
    """The days within the year on which it changed."""
    year = Period.year(fy)
    return [r.valid_from for r in _table().get(parameter, []) if r.option == option and year.start < r.valid_from <= year.end]


def options(parameter: str, on: dt.date) -> list[Decimal]:
    """A parameter that is a list: every option that holds on the day, smallest first."""
    latest = {}
    for row in _table().get(parameter, []):
        if row.valid_from <= on:
            latest[row.option] = row
    return sorted(r.value for r in latest.values() if r.valid_to is None or r.valid_to >= on)


def limited_since(rate: Decimal, on: dt.date) -> dt.date | None:
    """The day from which this rate is kept for a few notified items only, if that has begun."""
    return next((r.valid_from for r in _table().get("gst_rate_limited", []) if r.value == rate and r.valid_from <= on and (r.valid_to is None or r.valid_to >= on)), None)


def limited_warning(rate: Decimal, on: dt.date) -> str:
    since = limited_since(rate, on)
    return f"{rate.normalize():f}%: since {since:%d-%m-%Y} only a few notified items have this rate. It is right for a note about an older invoice. (CA to confirm the list)" if since else ""


def rate_choices(end: dt.date) -> list[dict]:
    """The rates of tax for the documents of a return. The rate goes by the day of the document, so each says from and until
    which day it can be picked, and since when it is kept for a few items only."""
    latest = {}
    for row in _table().get("gst_rate", []):
        if row.valid_from <= end:
            latest[row.option] = row
    out = []
    for r in sorted(latest.values(), key=lambda r: r.value):
        few = limited_since(r.value, end)
        out.append({"value": f"{r.value.normalize():f}", "label": f"{r.value.normalize():f}%", "since": r.valid_from, **({"until": r.valid_to} if r.valid_to else {}), **({"few_since": few} if few else {})})
    return out


def states(on: dt.date) -> list[GstState]:
    return [s for s in _states() if s.valid_from <= on and (s.valid_to is None or s.valid_to >= on)]


def states_of_year(fy: str) -> list[GstState]:
    """Every state that existed at some time in the year: a merged territory and, for the time before, its parts."""
    year = Period.year(fy)
    return [s for s in _states() if s.valid_from <= year.end and (s.valid_to is None or s.valid_to >= year.start)]


def state(code: str, on: dt.date) -> GstState:
    found = next((s for s in states(on) if s.code == code), None)
    if found is None:
        raise BusinessRuleError(f"There is no state with the code '{code}' on {on:%d-%m-%Y}.")
    return found


# ---------------------------------------------------------------- figures with a rule around them

def is_b2c_large(invoice_value: Decimal, inter_state: bool, on: dt.date) -> bool:
    """Whether a sale to a consumer is reported invoice by invoice instead of added up."""
    return inter_state and invoice_value > value("b2cl_threshold", on)


def b2c_large_limit(start: dt.date, end: dt.date) -> str:
    """The limit as a return of this period shows it: "> Rs. 1 lakh". If it changed within the period, both, with the day."""
    text = f"> Rs. {lakhs(value('b2cl_threshold', start))}"
    for row in (r for r in _table().get("b2cl_threshold", []) if start < r.valid_from <= end):
        text += f"; from {row.valid_from:%d-%m-%Y} > Rs. {lakhs(row.value)}"
    return text


def b2c_large_label(on: dt.date) -> str:
    return f"B2C (Large): inter-state invoices above Rs {rupees(value('b2cl_threshold', on))}"


def hsn_digits(turnover: Decimal, on: dt.date) -> int:
    return int(value("hsn_digits", on, "ABOVE" if turnover > value("hsn_turnover_limit", on) else "UPTO"))


def fixed_sum(cash_tax: Decimal, last_period: Period, month: Period) -> Decimal:
    """PMT-06 by the fixed-sum method: a part of the tax paid in cash with the last return, by whether that was for a quarter or a month."""
    # up to the next rupee: a challan has whole rupees, and only the full sum keeps the interest away
    return (cash_tax * value("qrmp_fixed_sum", month.start, last_period.type) / 100).quantize(Decimal(1), ROUND_CEILING)
