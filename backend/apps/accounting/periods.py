"""The period list that stands everywhere (brief, G3)."""
from __future__ import annotations

import datetime as dt

from .assets import add_months, month_end
from .books import day, year_of


def period(name: str, today: dt.date, start=None, to=None) -> tuple[dt.date, dt.date]:
    one = dt.timedelta(1)
    y, m = year_of(today), today.replace(day=1)
    q = add_months(y, ((today.year - y.year) * 12 + today.month - 4) // 3 * 3)
    w = today - dt.timedelta((today.weekday() + 1) % 7)
    end = lambda d: add_months(d, 12) - one  # noqa: E731
    got = {"Today": (today, today), "This Week": (w, w + dt.timedelta(6)), "This Month": (m, month_end(m)), "This Quarter": (q, add_months(q, 3) - one), "This Year": (y, end(y)), "Yesterday": (today - one, today - one),
           "Previous Week": (w - dt.timedelta(7), w - one), "Previous Month": (add_months(m, -1), m - one), "Previous Quarter": (add_months(q, -3), q - one), "Previous Year": (add_months(y, -12), y - one)}
    if name in got:
        return got[name]
    a, b = day(start) or y, day(to) or today
    return (a, b) if a <= b else (b, a)


def months(start: dt.date, to: dt.date) -> list[dt.date]:
    out, m = [], start.replace(day=1)
    while m <= to and len(out) < 120:
        out.append(m)
        m = add_months(m, 1)
    return out


def before(start: dt.date, to: dt.date, n: int = 1) -> tuple[dt.date, dt.date]:
    """The period of the same length before this one; whole months stay whole months."""
    if start.day == 1 and to == month_end(to):
        size = (to.year - start.year) * 12 + to.month - start.month + 1
        return add_months(start, -size * n), add_months(start, -size * (n - 1)) - dt.timedelta(1)
    size = (to - start).days + 1
    return start - dt.timedelta(size * n), to - dt.timedelta(size * n)


def year_before(d: dt.date, n: int = 1) -> dt.date:
    try:
        return d.replace(year=d.year - n)
    except ValueError:
        return d.replace(year=d.year - n, day=28)
