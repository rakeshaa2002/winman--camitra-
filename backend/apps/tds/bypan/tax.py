"""
What is taxed in a form by PAN, at which rate, and why. The rates and limits are rows of the law (law.py), as for every other form.

  Rent          once a year: in its last month, or in that of the tenancy. The year\'s rent, if the rent of a month is over the limit
  Property      if the price or the stamp duty value of the WHOLE property reaches the limit. An instalment: what is paid. The only or the
                last payment: up to the higher of price and stamp duty value, by the shares of buyer and seller
  Contractor    once the year\'s total to this payee is over the limit, on the whole total that was not taxed yet
  Virtual asset the same, with its own limit
  Non-resident  the rate is typed, with where it comes from. None is loaded, and none is guessed

A certificate without a valid PAN is not accepted: then the higher rate counts.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from apps.core import clock
from apps.gst.periods import MONTH, Period
from apps.gst.rules import rupees

from .. import interest, law, rates
from ..models import PROPERTY, PROPERTY_NR, RENT, PanForm, PanFormRow, TdsDueDate, TdsRule
from .boxes import CERT, LAST, OTHER, PARTS

ZERO, HUNDRED, PAISE = Decimal(0), Decimal(100), Decimal("0.01")


def money(form: PanForm, key: str) -> Decimal:
    return Decimal(form.data.get(key) or 0)


def rule_of(form: PanForm, payee) -> TdsRule | None:
    return next((r for r in law.rules(form.firm_id, form.day, form.purpose) if rates.fits(r, payee)), None)


def part_of(form: PanForm, row: PanFormRow, whole: Decimal) -> Decimal:
    """The part of a figure of the whole property that goes from this payer to this payee."""
    return (whole * form.share * (row.share or ZERO) / HUNDRED / HUNDRED).quantize(PAISE)


def paid_now(form: PanForm, row: PanFormRow) -> Decimal:
    """In one payment, and nothing typed: the share of the price. Rent: the share of the year\'s rent."""
    if form.purpose == RENT or (form.purpose == PROPERTY and form.data.get("mode") != PARTS and not row.extra.get("amount_typed")):
        return part_of(form, row, money(form, "value"))
    return row.amount


def earlier(form: PanForm, row: PanFormRow, others: list[PanFormRow]) -> rates.Before:
    """What was paid to the same payee in the year before this row, in this form and in others."""
    out = rates.Before()
    for x in others:
        if x.pk != row.pk and x.deductee_id == row.deductee_id and (x.paid_on, x.pk) < (row.paid_on, row.pk or float("inf")):
            out.amount += x.amount
            out.taxed += x.taxed_on
    if row.in_year is not None:
        out.amount = max(row.in_year - row.amount, ZERO)
    return out


def _base(form: PanForm, row: PanFormRow, rule: TdsRule | None, others: list[PanFormRow]) -> tuple[Decimal | None, str]:
    """(what is taxed, in words why); None: something has to be typed first, and the words say what."""
    if form.purpose == PROPERTY_NR:
        return (row.typed_base if row.typed_base is not None else row.amount), ""
    if form.purpose == RENT:
        rent, months = money(form, "value"), int(form.data.get("months") or 0)
        if not rent or not months:
            return None, "Enter the rent of the year and the months"
        of_month = (max(rent / months, money(form, "last_month")) * form.share / HUNDRED).quantize(PAISE)
        over, note = rates.under_the_limit(rule, of_month, rates.Before())
        return (row.amount, f"rent of {form.data['months']} months") if over else (ZERO, note)
    if form.purpose == PROPERTY:
        price, stamp = money(form, "value"), money(form, "stamp")
        if not price and not stamp:
            return None, "Enter the price and the stamp duty value"
        over, note = rates.under_the_limit(rule, max(price, stamp), rates.Before())
        if not over:
            return ZERO, note
        if form.data.get("mode") == PARTS and form.data.get("part") != LAST:
            return row.amount, "on this instalment"
        before = row.before if form.data.get("mode") == PARTS else ZERO
        by_stamp, by_price = part_of(form, row, stamp) - before, row.amount if form.data.get("mode") == PARTS else max(row.amount, part_of(form, row, price))
        return (by_stamp, "on the stamp duty value, which is higher than the price" + (", less the earlier instalments" if before else "")) if by_stamp > by_price else (by_price, "")
    return rates.under_the_limit(rule, row.amount, earlier(form, row, others))


def work_out(form: PanForm, row: PanFormRow, others: list[PanFormRow]) -> None:
    """Fills taxed_on, rate, tax and why of a row. Nothing is saved here."""
    payee, rule, unit = row.deductee, rule_of(form, row.deductee), law.need("tax_unit", form.day, form.firm_id)
    row.amount = paid_now(form, row)
    said = ", table ".join(x for x in (rule.section, rule.table_ref) if x) if rule else ""
    by_hand = form.purpose == PROPERTY_NR
    if by_hand and row.typed_rate is None or (not by_hand and (rule is None or rule.rate is None)):
        row.taxed_on = row.rate = row.tax = row.surcharge = row.cess = ZERO
        row.why = "Type the rate, and where it comes from" if by_hand else "Rates for this year are not loaded. Add them under Rates and dates"
        return
    base, note = _base(form, row, rule, others)
    if base is None:
        row.taxed_on = row.rate = row.tax = row.surcharge = row.cess = ZERO
        row.why = note
        return
    more = f", {note}" if note else ""
    if by_hand:
        rate, how = row.typed_rate, "by the treaty" if row.extra.get("basis") == "B" else "by the Act"
        if not payee.has_pan:
            least = law.need("no_pan_rate", form.day, form.firm_id)
            rate, how = max(rate, least), how if rate >= least else "no valid PAN"
        why = f"{rates.percent(rate)}, {how}{more}"
    else:
        row.surcharge = row.cess = ZERO
        if not base:
            row.taxed_on = row.rate = row.tax = ZERO
            row.why = f"No tax: {note}"[:300]
            return
        if not payee.has_pan:
            rate = rates._without_pan(rule, form.day, form.firm_id, form.purpose)
            why = f"{rates.percent(rate)}, no valid PAN{more}"
        elif row.reason in (CERT, OTHER) and row.typed_rate is not None:
            rate, why = row.typed_rate, f"{rates.percent(row.typed_rate)}, {'by certificate' if row.reason == CERT else 'typed'}{more}"
        else:
            rate, why = rule.rate, f"{rates.percent(rule.rate)}{more}"
    row.taxed_on, row.rate, row.tax = base, rate, rates.whole(base * rate / HUNDRED, unit)
    if form.purpose == RENT and not payee.has_pan:
        most = part_of(form, row, money(form, "last_month"))
        if most and row.tax > most:
            row.tax, why = rates.whole(most, unit), f"{why}, but not more than the rent of the last month"
    row.why = ", ".join(x for x in (said, why) if x)[:300]


# ---------------------------------------------------------------- by when, interest and fee

def month_of(form: PanForm) -> Period:
    return Period.containing(MONTH, form.month)


def due(form: PanForm, what: str = TdsDueDate.STATEMENT) -> dt.date | None:
    return law.due(form.firm_id, what, form.purpose, month_of(form))


class _Clerk(interest.Clerk):
    """Interest of a form without a TAN. Tax and form have one last day."""

    def __init__(self, form: PanForm, today: dt.date):
        self.tan, self.purpose, self.today, self.government, self.known = form, form.purpose, today, False, {}


def totals(form: PanForm, rows: list[PanFormRow]) -> dict:
    """What has to be paid with the form on the day meant for it (today, if none is entered)."""
    day = form.filed_on or form.pay_on or clock.today()
    clerk, by_calendar = _Clerk(form, day), bool(law.param(interest.BY_CALENDAR, month_of(form).end, form.firm_id))
    late_deduction = late_payment = ZERO
    for r in rows:
        if r.total and r.deducted_on:
            counted = clerk.count(r.total, r.paid_on, r.deducted_on, day)[1 if by_calendar else 0]
            late_deduction, late_payment = late_deduction + counted.deduction, late_payment + counted.payment
    tax = sum((r.total for r in rows), ZERO)
    fee = interest.fee_for(form.firm_id, due(form), day, tax)
    owed = late_deduction + late_payment
    return {"tax": tax, "amount": sum((r.amount for r in rows), ZERO), "taxed_on": sum((r.taxed_on for r in rows), ZERO), "late_deduction": late_deduction, "late_payment": late_payment, "interest": owed,
            "fee": fee["fee"], "days_late": fee["days"], "total": tax + owed + fee["fee"], "as_on": day}
