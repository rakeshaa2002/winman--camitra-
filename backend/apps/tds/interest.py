"""
Interest on tax that was deducted or paid late, and the fee for a statement that is late.

Two ways of counting stand side by side, because the department does not count as people do: from date to date, a part of a month being a
month; and every calendar month that is touched. The second is never less. Which of the two is asked for is a row of the rules.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from apps.core import clock
from apps.gst.periods import MONTH, Period, day_of, month_start

from . import law, returns
from .models import CORRECTION, TCS, TdsChallanAllocation, TdsDeduction, TdsDueDate, TdsReturn
from .rights import masked

ZERO, HUNDRED, ONE = Decimal(0), Decimal(100), Decimal(1)
LATE_DEDUCTION, LATE_PAYMENT, BY_CALENDAR = "interest_late_deduction", "interest_late_payment", "interest_by_calendar_month"


def later(day: dt.date, months: int) -> dt.date:
    """The same day so many months on; the last day where the month is shorter."""
    return day_of(month_start(day, months), day.day)


def from_date_to_date(start: dt.date, end: dt.date) -> list[dt.date]:
    """The first day of each month of the delay, a part of a month being a whole one."""
    out = []
    while (first := later(start, len(out))) < end:
        out.append(first)
    return out


def calendar_months(start: dt.date, end: dt.date) -> list[dt.date]:
    """Each calendar month in which the delay fell."""
    if end <= start:
        return []
    n = (end.year - start.year) * 12 + end.month - start.month + 1
    return [start, *[month_start(start, i) for i in range(1, n)]]


@dataclass(frozen=True)
class Counted:
    payment_months: int = 0
    payment: Decimal = ZERO
    deduction_months: int = 0
    deduction: Decimal = ZERO

    @property
    def total(self) -> Decimal:
        return self.payment + self.deduction

    def as_json(self) -> dict:
        return {"payment_months": self.payment_months, "payment": self.payment, "deduction_months": self.deduction_months, "deduction": self.deduction, "total": self.total}


class Clerk:
    """Works out the interest of one TAN and one form. What the law says is looked up once for each month."""

    def __init__(self, tan, purpose: str, today: dt.date | None = None):
        self.tan, self.purpose, self.today = tan, purpose, today or clock.today()
        self.government = returns.government(tan)
        self.known: dict = {}

    def _once(self, key, make):
        if key not in self.known:
            self.known[key] = make()
        return self.known[key]

    def rate(self, parameter: str, day: dt.date) -> Decimal:
        month = month_start(day)
        return self._once((parameter, month), lambda: law.need(parameter, day, self.tan.firm_id, TCS if self.purpose == TCS else ""))

    def due(self, deducted_on: dt.date) -> dt.date | None:
        """The last day on which this tax could be paid. None: no date is loaded for this kind of deductor."""
        month = Period.containing(MONTH, deducted_on)
        return self._once(("due", month.start), lambda: law.due(self.tan.firm_id, TdsDueDate.DEPOSIT, self.purpose, month, self.government))

    def base(self, tax: Decimal, day: dt.date) -> Decimal:
        unit = self._once(("unit", month_start(day)), lambda: law.need("interest_round_tax_to", day, self.tan.firm_id))
        return (tax / unit).quantize(ONE, ROUND_DOWN) * unit

    def _sum(self, base: Decimal, parameter: str, months: list[dt.date]) -> Decimal:
        return (base * sum((self.rate(parameter, m) for m in months), ZERO) / HUNDRED).quantize(ONE, ROUND_HALF_UP)

    def count(self, tax: Decimal, deductible: dt.date, deducted: dt.date | None, paid: dt.date | None) -> tuple[Counted, Counted]:
        """(from date to date, by calendar months). deducted or paid None: not done yet, so up to today."""
        base = self.base(tax, deductible)
        until, due = deducted or self.today, self.due(deducted) if deducted else None
        late = bool(deducted and due and (paid or self.today) > due)
        out = []
        for months in (from_date_to_date, calendar_months):
            deduction = months(deductible, until)
            payment = months(deducted, paid or self.today) if late else []
            out.append(Counted(len(payment), self._sum(base, LATE_PAYMENT, payment), len(deduction), self._sum(base, LATE_DEDUCTION, deduction)))
        return out[0], out[1]


def _rows(ret: TdsReturn) -> list[TdsDeduction]:
    return list(ret.deductions.select_related("deductee", "challan").order_by("position", "id"))


def by_calendar(ret: TdsReturn) -> bool:
    return bool(law.param(BY_CALENDAR, returns.period_of(ret.fy, ret.quarter).end, ret.firm_id))


def report(ret: TdsReturn, rows: list[TdsDeduction] | None = None, today: dt.date | None = None) -> dict:
    """Each deduction with its delay, what is due by both counts, and what of it was paid with the challans."""
    rows, clerk, calendar = _rows(ret) if rows is None else rows, Clerk(ret.tan, ret.purpose, today), by_calendar(ret)
    paid = {a.challan_id: a.interest for a in TdsChallanAllocation.objects.filter(challan__tan=ret.tan, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter) if a.interest}
    names = {s["code"]: s["label"] for s in law.sections(ret.firm_id, ret.purpose, returns.start_of(ret.fy))}
    lines, no_date = [], False
    for r in rows:
        if not r.total:
            continue
        actual, department = clerk.count(r.total, r.paid_on, r.deducted_on, r.challan.date if r.challan_id else None)
        due = clerk.due(r.deducted_on) if r.deducted_on else None
        no_date = no_date or bool(r.deducted_on and due is None)
        asked = department if calendar else actual
        lines.append({"id": r.id, "name": r.deductee.name, "pan": masked(r.deductee.pan) or r.deductee.get_pan_state_display(), "code": names.get(r.code, r.code), "amount": r.amount, "paid_on": r.paid_on, "deducted_on": r.deducted_on,
                      "deposited_on": r.challan.date if r.challan_id else None, "due": due, "challan": r.challan_id, "tax": r.total, "actual": actual.as_json(), "department": department.as_json(),
                      "differs": department.total - actual.total, "asked": asked.total, "paid": ZERO, "left": asked.total})
    left = _share(lines, paid)
    total = {k: sum((x[k] for x in lines), ZERO) for k in ("tax", "asked", "differs", "left")} | {"paid": sum(paid.values(), ZERO), "too_much": left}
    for way in ("actual", "department"):
        total[way] = {k: sum((x[way][k] for x in lines), ZERO) for k in ("payment", "deduction", "total")}
    note = "No day by which tax has to be paid is loaded for a government deductor, so interest for late payment is not worked out. Add the day under Rates and dates." if no_date else ""
    return {"lines": lines, "total": total, "by": "department" if calendar else "actual", "note": note, "as_on": clerk.today, "open": sum(1 for x in lines if x["challan"] is None)}


def _share(lines: list[dict], paid: dict) -> Decimal:
    """What was paid goes to the deductions of the same challan first, then to the others in turn. Returns what is over."""
    def take(line, there: Decimal) -> Decimal:
        part = min(line["left"], there)
        line["paid"] += part
        line["left"] -= part
        return there - part
    pool = ZERO
    for challan, there in paid.items():
        for line in lines:
            if line["challan"] == challan:
                there = take(line, there)
        pool += there
    for line in lines:
        pool = take(line, pool)
    return pool


def of_challans(report_: dict) -> dict[int, dict]:
    """What is due on the deductions of each challan."""
    out: dict = {}
    for x in report_["lines"]:
        if x["challan"] and x["asked"]:
            held = out.setdefault(x["challan"], {"asked": ZERO, "left": ZERO})
            held["asked"] += x["asked"]
            held["left"] += x["left"]
    return out


def fee_for(firm_id, due: dt.date | None, day: dt.date, tax: Decimal) -> dict:
    days = max((day - due).days, 0) if due else 0
    per_day = (law.param("late_fee_per_day", due, firm_id) or ZERO) if due else ZERO
    return {"days": days, "per_day": per_day, "by_days": per_day * days, "fee": min(per_day * days, tax)}


def late_fee(ret: TdsReturn, on: dt.date | None = None, tax: Decimal | None = None) -> dict:
    """The fee for the days after the last day for the statement, never more than the tax in it. on: the day it is meant to be filed."""
    due, day = returns.due_date(ret), ret.filed_on or on or clock.today()
    tax = sum((r.total for r in _rows(ret)), ZERO) if tax is None else tax
    paid = sum((a.others for a in TdsChallanAllocation.objects.filter(challan__tan=ret.tan, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter)), ZERO)
    out = {"due": due, "on": day, "filed": bool(ret.filed_on), "days": 0, "per_day": ZERO, "by_days": ZERO, "tax": tax, "fee": ZERO, "paid": paid, "left": ZERO, "note": ""}
    if ret.kind == CORRECTION:
        return out | {"note": "The fee goes by the day on which the regular return was filed. A correction has none of its own."}
    if due is None:
        return out | {"note": "No last day for this statement is loaded. Add it under Rates and dates."}
    got = fee_for(ret.firm_id, due, day, tax)
    note = "The fee is never more than the tax in the statement." if got["fee"] < got["by_days"] else ""
    return out | got | {"left": max(got["fee"] - paid, ZERO), "note": note}
