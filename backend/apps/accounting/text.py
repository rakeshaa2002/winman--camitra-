"""How money, dates and words look on every page (brief, B8): 12,34,567.89 and 31-Dec-2026."""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

from .sums import D, ZERO, r2

MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def fm(v, zero: str | None = None) -> str:
    """Two decimals, Indian grouping. `zero` is shown for nothing."""
    v = r2(D(v))
    if not v and zero is not None:
        return zero
    whole, part = f"{abs(v):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    return ("-" if v < 0 else "") + (head + "," if head else "") + tail + "." + part


def rs(v) -> str:
    return "₹" + fm(v)


def cur(v, code: str | None) -> str:
    """In the currency of the document; rupees stand without a sign, as in the lists of the brief."""
    return f"{code} {fm(v)}" if code and code != "INR" else fm(v)


def share(part, whole) -> str:
    """How much `part` is of `whole`, in per cent with one decimal."""
    return str(round(100 * part / whole, 1))


def num(v) -> str:
    """A quantity or a rate, without zeros at its end."""
    v = D(v).normalize()
    return f"{v:f}" if v else "0"


def date(d) -> str:
    if not d:
        return ""
    d = d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d)[:10])
    return f"{d.day:02d}-{MON[d.month - 1]}-{d.year}"


def month(d: dt.date) -> str:
    return f"{MON[d.month - 1]} {d.year}"


def read_date(text, near: dt.date) -> dt.date | None:
    """3112, 31-12, 31122026, 31-Dec-2026 or 2026-12-31. Without a year it takes the year of the open books."""
    t = str(text or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:T.*)?", t)
    if m:
        y, mo, day = (int(x) for x in m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[^\dA-Za-z](\d{1,2}|[A-Za-z]{3,9})(?:[^\dA-Za-z](\d{4}|\d{2}))?", t) or re.fullmatch(r"(\d{2})(\d{2})(\d{4}|\d{2})?", t)
        if not m:
            return None
        day, mo = int(m[1]), m[2]
        mo = int(mo) if mo.isdigit() else next((i + 1 for i, x in enumerate(MON) if x.lower() == mo[:3].lower()), 0)
        first = near.year if near.month >= 4 else near.year - 1
        y = (2000 + int(m[3]) if len(m[3]) == 2 else int(m[3])) if m[3] else (first if mo >= 4 else first + 1)
    try:
        return dt.date(y, mo, day)
    except ValueError:
        return None


def words(v) -> str:
    """Rupees in words, with lakh and crore."""
    v = abs(r2(D(v)))
    whole, paise, out = int(v), int((v - int(v)) * 100), ""

    def two(x):
        return ONES[x] if x < 20 else TENS[x // 10] + (" " + ONES[x % 10] if x % 10 else "")

    def three(x):
        return (ONES[x // 100] + " Hundred" + (" " if x % 100 else "") if x > 99 else "") + two(x % 100)
    crore, rest = divmod(whole, 10 ** 7)
    if crore:
        out += (words(Decimal(crore)).removesuffix(" Only") if crore > 999 else three(crore)) + " Crore "
    for size, name in ((10 ** 5, "Lakh"), (1000, "Thousand")):
        n, rest = divmod(rest, size)
        if n:
            out += two(n) + f" {name} "
    out = (out + three(rest)).strip() or "Zero"
    return out + (f" and {two(paise)} Paise" if paise else "") + " Only"


def drcr(v) -> str:
    v = D(v)
    return "0.00" if not v else fm(abs(v)) + (" Dr" if v > ZERO else " Cr")
