"""
GST figures by date. Every rate, limit and wait comes from here; there is none in the code.

A figure is asked for a day (value) or for a financial year (for_year). A figure can change within a year, as the limit
for B2C Large did on 1 August 2024: for_year gives the one the year began with, and changes_in says that there was a change.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_CEILING, Decimal

from django.db.models import Q

from apps.core.exceptions import BusinessRuleError

from .models import GstRateParam, GstState
from .periods import Period, start_of
from .reading import once


LAKH = 10 ** 5


def _holding(day):
    return Q(valid_from__lte=day) & (Q(valid_to=None) | Q(valid_to__gte=day))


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
    row = once(("value", parameter, option, on), lambda: GstRateParam.objects.filter(parameter=parameter, option=option, valid_from__lte=on).order_by("-valid_from").first())
    if row is None or (row.valid_to and row.valid_to < on):
        raise BusinessRuleError(f"No '{parameter}{' ' + option if option else ''}' is entered for {on:%d-%m-%Y}. Add it to the GST rate table.", code="no_rule")
    return row.value


def applies(parameter: str, on: dt.date) -> bool:
    """A rule that is in force from a date on, with no figure of its own."""
    row = once(("applies", parameter, on), lambda: GstRateParam.objects.filter(parameter=parameter, valid_from__lte=on).order_by("-valid_from").first())
    return row is not None and row.value > 0 and (row.valid_to is None or row.valid_to >= on)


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
    return list(GstRateParam.objects.filter(parameter=parameter, option=option, valid_from__gt=year.start, valid_from__lte=year.end).order_by("valid_from").values_list("valid_from", flat=True))


def options(parameter: str, on: dt.date) -> list[Decimal]:
    """A parameter that is a list: every option that holds on the day, smallest first."""
    return once(("options", parameter, on), lambda: _options(parameter, on))


def _options(parameter, on) -> list[Decimal]:
    latest = {}
    for row in GstRateParam.objects.filter(parameter=parameter, valid_from__lte=on).order_by("valid_from"):
        latest[row.option] = row
    return sorted(r.value for r in latest.values() if r.valid_to is None or r.valid_to >= on)


def states(on: dt.date) -> list[GstState]:
    return list(GstState.objects.filter(_holding(on)).order_by("code"))


def states_of_year(fy: str) -> list[GstState]:
    """Every state that existed at some time in the year: a merged territory and, for the time before, its parts."""
    year = Period.year(fy)
    return list(GstState.objects.filter(valid_from__lte=year.end).filter(Q(valid_to=None) | Q(valid_to__gte=year.start)).order_by("code", "valid_from"))


def state(code: str, on: dt.date) -> GstState:
    found = once(("state", code, on), lambda: GstState.objects.filter(_holding(on), code=code).first())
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
    for row in GstRateParam.objects.filter(parameter="b2cl_threshold", valid_from__gt=start, valid_from__lte=end).order_by("valid_from"):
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
