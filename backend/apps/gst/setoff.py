"""
Paying the tax: credit first, then cash, and interest on what was paid in cash too late.

Plain arithmetic, no database. Amounts are in rupees for each head: igst, cgst, sgst, cess.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .sums import HEADS, ZERO
from .tax import paise

# which credit may pay which tax. Central and state credit never pay each other; a cess is paid by a cess only
USES = {"igst": ("igst", "cgst", "sgst"), "cgst": ("cgst", "igst"), "sgst": ("sgst", "igst"), "cess": ("cess",)}


def rupee(value) -> Decimal:
    return Decimal(value).quantize(Decimal(1), ROUND_HALF_UP)


def use_credit(tax: dict, credit: dict) -> dict[tuple[str, str], Decimal]:
    """(credit, tax) -> amount. Integrated credit goes first, all of it, before any central or state credit is touched (s.49A,
    49B, rule 88A): to integrated tax, then to where the other credits fall short, so that the least cash is needed."""
    left = {h: max(ZERO, tax[h]) for h in HEADS}
    have = {h: max(ZERO, credit[h]) for h in HEADS}
    used = {(c, t): ZERO for c, taxes in USES.items() for t in taxes}

    def pay(c, t, most):
        n = max(ZERO, min(most, have[c], left[t]))
        used[c, t] += n
        have[c] -= n
        left[t] -= n
    pay("igst", "igst", left["igst"])
    for t in ("cgst", "sgst"):
        pay("igst", t, left[t] - have[t])
    for t in ("cgst", "sgst"):
        pay("igst", t, left[t])
    for c in ("cgst", "sgst", "cess"):
        for t in USES[c]:
            pay(c, t, left[t])
    return used


def interest(cash: Decimal, rate: Decimal, days: int, days_in_year: Decimal) -> Decimal:
    """s.50(1): on the part of the tax that is paid in cash. What credit paid bears none."""
    return paise(max(ZERO, cash) * rate / 100 * max(0, days) / days_in_year)
