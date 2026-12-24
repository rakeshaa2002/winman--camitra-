"""
Periods of GST: a range of days with a type, never the number of a month.

A quarterly GSTR-1 for October to December is entered against December, October and November carry a payment and no
return, and a set-off is made "for the quarter". Only a range says all of that. Financial years are written "2024-25".
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass

from apps.core.ay import parse_ay
from apps.core.exceptions import BusinessRuleError

MONTH, QUARTER, YEAR = "MONTH", "QUARTER", "YEAR"
TYPES = [(MONTH, "Month"), (QUARTER, "Quarter"), (YEAR, "Financial year")]
MONTHS_IN_YEAR = 12
MONTHS = {MONTH: 1, QUARTER: 3, YEAR: MONTHS_IN_YEAR}
FIRST_MONTH = 4  # a financial year starts in April


def month_start(day: dt.date, later: int = 0) -> dt.date:
    """The first day of the month that is so many months later (or earlier, if negative)."""
    n = day.year * MONTHS_IN_YEAR + day.month - 1 + later
    return dt.date(n // MONTHS_IN_YEAR, n % MONTHS_IN_YEAR + 1, 1)


def day_of(month: dt.date, day: int) -> dt.date:
    """That day of the month, or the last one if the month is shorter."""
    return month.replace(day=min(day, calendar.monthrange(month.year, month.month)[1]))


def year_start(day: dt.date) -> dt.date:
    return dt.date(day.year - (day.month < FIRST_MONTH), FIRST_MONTH, 1)


def financial_year(day: dt.date) -> str:
    y = year_start(day).year
    return f"{y}-{(y + 1) % 100:02d}"


def start_of(fy: str) -> dt.date:
    try:
        return dt.date(parse_ay(fy), FIRST_MONTH, 1)
    except ValueError:
        raise BusinessRuleError(f"A financial year is written like 2024-25, not {fy!r}.") from None


@dataclass(frozen=True, order=True)
class Period:
    start: dt.date
    end: dt.date
    type: str

    @classmethod
    def containing(cls, type_: str, day: dt.date) -> Period:
        if type_ not in MONTHS:
            raise BusinessRuleError(f"'{type_}' is not a kind of period.")
        size = MONTHS[type_]
        since_april = (day.month - FIRST_MONTH) % MONTHS_IN_YEAR
        start = month_start(year_start(day), since_april // size * size)
        return cls(start, month_start(start, size) - dt.timedelta(days=1), type_)

    @classmethod
    def year(cls, fy: str) -> Period:
        return cls.containing(YEAR, start_of(fy))

    @classmethod
    def each(cls, type_: str, start: dt.date, end: dt.date):
        """Every period of this kind that has a day in the range."""
        p = cls.containing(type_, start)
        while p.start <= end:
            yield p
            p = cls.containing(type_, p.end + dt.timedelta(days=1))

    @property
    def financial_year(self) -> str:
        return financial_year(self.start)

    @property
    def month_in_quarter(self) -> int:
        """1, 2 or 3. Under QRMP the first two carry a payment and the third the return."""
        return (self.end.month - FIRST_MONTH) % MONTHS[QUARTER] + 1

    @property
    def quarter(self) -> int:
        """1 to 4, from April."""
        return (self.start.month - FIRST_MONTH) % MONTHS_IN_YEAR // MONTHS[QUARTER] + 1

    @property
    def label(self) -> str:
        if self.type == YEAR:
            return f"FY {self.financial_year}"
        return f"{self.end:%b %Y}" if self.type == MONTH else f"{self.start:%b}-{self.end:%b %Y}"

    @property
    def entered_against(self) -> str:
        """The month the portal files it under: the last one."""
        return f"{self.end:%B %Y}"

    @property
    def portal_code(self) -> str:
        return f"{self.end:%m%Y}"

    def holds(self, day: dt.date) -> bool:
        return self.start <= day <= self.end
