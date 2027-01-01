"""Depreciation in the books (brief, F5): by months, from the day the asset was put to use."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from .books import year_of
from .models import Asset
from .sums import D, ZERO, r2


def month_end(d: dt.date) -> dt.date:
    return (d.replace(day=28) + dt.timedelta(4)).replace(day=1) - dt.timedelta(1)


def add_months(d: dt.date, n: int) -> dt.date:
    """The first day of the month n months later."""
    m = d.year * 12 + d.month - 1 + n
    return dt.date(m // 12, m % 12 + 1, 1)


def _months(start: dt.date, to: dt.date) -> int:
    """Whole months in use; the month of the start counts, a month counts on its last day."""
    if to < start:
        return 0
    return (to.year - start.year) * 12 + to.month - start.month + (1 if to == month_end(to) else 0)


def method(a: Asset) -> tuple[str, Decimal, str, str]:
    t = a.type.data if a.type else {}
    return a.data.get("method") or t.get("method") or "Straight Line", D(a.data.get("percent") or t.get("percent")), t.get("freq") or "Monthly", t.get("comp") or "Pro Rata"


def depreciated(a: Asset, to: dt.date) -> Decimal:
    """All depreciation up to a day."""
    if a.status in ("Draft", "Canceled"):
        return ZERO
    if a.data.get("gone"):
        to = min(to, dt.date.fromisoformat(a.data["gone"]))
    how, percent, freq, comp = method(a)
    if how.startswith("Non") or to < a.date:
        return ZERO
    start = year_of(a.date) if comp == "Non Pro Rata" else a.date
    if freq == "Yearly":  # booked once a year, on 31 March
        to = year_of(to + dt.timedelta(1)) - dt.timedelta(1)
    whole = a.cost - a.residual
    if how.startswith("Declining"):
        done, year = ZERO, start
        while year <= to and percent:
            last = year_of(year).replace(year=year_of(year).year + 1) - dt.timedelta(1)
            done += min(whole - done, r2((a.cost - done) * percent / 100 * min(12, _months(year, min(last, to))) / 12))
            year = last + dt.timedelta(1)
        return done
    return r2(whole / a.life * min(a.life, _months(start, to))) if a.life else ZERO


def between(a: Asset, start: dt.date, to: dt.date) -> Decimal:
    return depreciated(a, to) - depreciated(a, start - dt.timedelta(1))


def years(a: Asset, today: dt.date) -> list[dict]:
    """The plan: each year with opening value, depreciation, closing value and whether it is booked."""
    out, first, value = [], year_of(a.date), a.cost
    for _ in range(40):
        last = first.replace(year=first.year + 1) - dt.timedelta(1)
        d = between(a, first, last)
        if a.status == "Draft" or (not d and out):
            break
        out.append({"year": f"{first.year}-{(first.year + 1) % 100:02d}", "op": value, "dep": d, "acc": a.cost - value + d, "cl": value - d, "state": "Booked" if last <= today else "Partly booked" if first <= today else "Forecast"})
        value -= d
        first = last + dt.timedelta(1)
        if value <= a.residual:
            break
    return out
