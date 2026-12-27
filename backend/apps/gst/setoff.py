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


def wrong_split(tax: dict, credit: dict, used: dict) -> tuple[str, str, Decimal] | None:
    """What stands against a split that somebody chose: (what, the head it is about, the amount that is there). None: it is
    allowed. The least cash is a matter of choice; the order of the law is not."""
    have, due = {h: max(ZERO, credit[h]) for h in HEADS}, {h: max(ZERO, tax[h]) for h in HEADS}
    of = {c: sum((n for (x, _), n in used.items() if x == c), ZERO) for c in USES}
    to = {t: sum((n for (_, x), n in used.items() if x == t), ZERO) for t in HEADS}
    for (c, t), n in used.items():
        if t not in USES[c] and n:
            return "never", c, ZERO
    for c in USES:
        if of[c] > have[c]:
            return "credit", c, have[c]
    for t in HEADS:
        if to[t] > due[t]:
            return "tax", t, due[t]
    beside = used["igst", "cgst"] + used["igst", "sgst"]
    if beside and used["igst", "igst"] < min(have["igst"], due["igst"]):
        return "igst_tax_first", "igst", min(have["igst"], due["igst"])
    if of["igst"] < have["igst"] and of["cgst"] + of["sgst"] > 0:
        return "igst_credit_first", "igst", have["igst"] - of["igst"]
    return None


def interest(cash: Decimal, rate: Decimal, days: int, days_in_year: Decimal) -> Decimal:
    """s.50(1): on the part of the tax that is paid in cash. What credit paid bears none."""
    return paise(max(ZERO, cash) * rate / 100 * max(0, days) / days_in_year)
