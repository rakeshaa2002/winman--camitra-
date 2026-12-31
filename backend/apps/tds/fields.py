"""Reading what a person typed: amounts, dates, PAN and TAN. Everything that comes in through a screen or a file goes through here."""
from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_CEILING, Decimal, InvalidOperation

from apps.core.exceptions import BusinessRuleError
from apps.core.validators import is_valid_pan, is_valid_tan

DAY_FIRST = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})$")
PLAIN = re.compile(r"^(\d{2})(\d{2})(\d{4})$")
WORDS = re.compile(r"^(\d{1,2})[-/. ]*([A-Za-z]{3})[A-Za-z]*[-/., ]*(\d{4}|\d{2})$")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def amount(value, name: str = "Amount", *, empty=Decimal(0)) -> Decimal | None:
    """1,25,000.50 or 125000.5; blank: what "empty" says."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return empty
    try:
        n = Decimal(str(value).replace(",", "").replace("₹", "").strip())
    except InvalidOperation:
        raise BusinessRuleError(f"{name}: '{str(value)[:30]}' is not an amount.") from None
    if not n.is_finite():
        raise BusinessRuleError(f"{name}: '{str(value)[:30]}' is not an amount.")
    if n < 0:
        raise BusinessRuleError(f"{name} cannot be below zero.")
    n = n.quantize(Decimal("0.01"))
    if len(n.as_tuple().digits) > 17:
        raise BusinessRuleError(f"{name} is too large.")
    return n


def rate(value, name: str = "Rate") -> Decimal | None:
    n = amount(str(value).replace("%", "") if value is not None else None, name, empty=None)
    if n is None:
        return None
    if n > 100:
        raise BusinessRuleError(f"{name} cannot be over 100%.")
    return Decimal(str(value).replace("%", "").replace(",", "").strip()).quantize(Decimal("0.0001"))


def date(value, name: str = "Date", *, needed: bool = False) -> dt.date | None:
    """2026-05-10, 10-05-2026, 10/05/26, 10052026, 10-May-2026 or 10 may 26: the day comes first, as it is written in India."""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = str(value or "").strip()
    if not text:
        if needed:
            raise BusinessRuleError(f"{name} is missing.")
        return None
    try:
        if len(text) >= 10 and text[4] == "-":
            return dt.date.fromisoformat(text[:10])
        if w := WORDS.match(text):
            d, mo, y = int(w[1]), MONTHS.index(w[2].lower()) + 1, int(w[3])
        else:
            m = DAY_FIRST.match(text) or PLAIN.match(text)
            d, mo, y = (int(x) for x in m.groups())
        return dt.date(y + 2000 if y < 100 else y, mo, d)
    except (AttributeError, ValueError):
        raise BusinessRuleError(f"{name}: '{text[:30]}' is not a date. Write it like 10-05-2026.") from None


def pan(value, name: str = "PAN") -> str:
    text = str(value or "").strip().upper()
    if text and not is_valid_pan(text):
        raise BusinessRuleError(f"{name} must be 5 letters, 4 digits, 1 letter (like ABCPK1234L).", code="pan")
    return text


def is_pan(value) -> bool:
    return is_valid_pan(str(value or ""))


def rupees_up(value: Decimal) -> Decimal:
    """Whole rupees, a part of one counted as one."""
    return value.quantize(Decimal(1), rounding=ROUND_CEILING)


def tan(value) -> str:
    text = str(value or "").strip().upper()
    if not is_valid_tan(text):
        raise BusinessRuleError("TAN must be 4 letters, 5 digits, 1 letter (like BLRD12345E).", code="tan")
    return text


def yes(value) -> bool:
    return value is True or str(value or "").strip().lower() in ("y", "yes", "true", "1", "on")


def text(value, most: int, name: str) -> str:
    out = " ".join(str(value or "").split())
    if len(out) > most:
        raise BusinessRuleError(f"{name} can have {most} characters at most.")
    return out
