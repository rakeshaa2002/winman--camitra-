"""
What a GSTR-3B has from the ones before it, and what the portal holds it against before it can be filed.

  negative()   tax that came out below zero in an earlier month. The portal keeps it and takes it off the tax of the next
               returns, before any credit is used. Tax with reverse charge has a balance of its own
  balances()   the two statements of the portal that follow the credit: what was reversed and may be reclaimed, and what was
               paid with reverse charge and may be taken as credit. Neither may go below zero
  blocks()     why this return cannot be filed as it is: one of the two would, it is too late for it altogether, or its
               GSTR-2B is older than an answer in the Invoice Management System (ims.py)

The balance before this return is typed, as the portal shows it. Where the return before is kept here and was checked here,
what it left is proposed.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import rules
from .models import GstCell, GstFigure, GstReturn
from .sums import HEADS, ZERO

NOTHING = dict.fromkeys(HEADS, ZERO)
# the statement: its rule, what adds to it, what takes from it, the name and where it is on the portal
STATEMENTS = {
    "reclaim": ("reclaim_ledger", ("4(B)(2)",), ("4(D)(1)",), "ITC reversed and not reclaimed yet", "Services > Ledger > Electronic Credit Reversal and Re-claimed"),
    "rcm": ("rcm_ledger", ("3.1(d)",), ("4(A)(2)", "4(A)(3)"), "Reverse-charge tax paid and not taken as credit yet", "Services > Ledger > RCM Liability/ITC Statement"),
}
BAR = "late_filing_bar_years"
BREAKUP = "On the portal, after the set-off and before filing: open the tab 'Tax Liability Breakup, As Applicable' on the payment page and click SAVE there. Without it the portal does not let GSTR-3B be filed."


# ---------------------------------------------------------------- tax below zero

def _below_zero(ret: GstReturn) -> GstReturn | None:
    """The first GSTR-3B before this one with a sale below zero typed into it. Nearly always there is none, and nothing more is read."""
    before = {"ret__registration": ret.registration_id, "ret__form": "GSTR3B", "ret__period_end__lt": ret.period_start, "key__startswith": "3.1"}
    found = [*GstFigure.objects.filter(value__lt=0, **before).order_by("ret__period_start").select_related("ret")[:1],
             *GstCell.objects.filter(portal_value__lt=0, converted_at=None, **before).order_by("ret__period_start").select_related("ret")[:1], *GstCell.objects.filter(entered_value__lt=0, **before).order_by("ret__period_start").select_related("ret")[:1]]
    return min((x.ret for x in found), key=lambda r: r.period_start, default=None)


def negative(ret: GstReturn) -> dict[str, dict]:
    """{"out", "reverse"}: what is taken off the tax of this return, by head."""
    from . import figures  # late: the set-off is made with what is here
    held = {"out": dict(NOTHING), "reverse": dict(NOTHING)}
    first = _below_zero(ret) if ret.registration_id else None
    if first is None:
        return held
    for r in ret.registration.returns.filter(form="GSTR3B", period_start__gte=first.period_start, period_end__lt=ret.period_start).order_by("period_start"):
        if not rules.applies("negative_liability", r.period_end):
            continue
        sheet = figures.Sheet(r)
        tax = figures.gross_tax(sheet)
        for what in held:
            brought = sheet.heads(NEGATIVE[what], held[what])
            held[what] = {h: max(ZERO, brought[h] - tax[what][h]) for h in HEADS}
    return held


NEGATIVE = {"out": "6.negative", "reverse": "6.negative_rc"}


# ---------------------------------------------------------------- the two statements

def _moves(sheet, given: dict, keys) -> dict:
    return {h: sum((sheet.heads(k, given.get(k))[h] for k in keys), ZERO) for h in HEADS}


def in_force(ret: GstReturn) -> list[str]:
    return [name for name, (rule, *_) in STATEMENTS.items() if rules.applies(rule, ret.period_end)]


def _left_before(ret: GstReturn) -> dict[str, dict]:
    """What the return before left, if it was checked here with its own balance known."""
    day = ret.period_start - dt.timedelta(days=1)
    before = ret.registration.returns.filter(form="GSTR3B", period_end=day).first()
    return {name: {h: Decimal(v) for h, v in of.items()} for name, of in ((before.frozen or {}).get("ledgers") or {}).items()} if before else {}


def balances(sheet) -> dict[str, dict]:
    """{name: {before, known, proposed, plus, minus, after}}, by head. known: typed, or left by the return before."""
    from . import figures
    ret, out = sheet.ret, {}
    names = in_force(ret)
    if not names:
        return out
    given, left = figures.suggested_itc(ret), _left_before(ret)
    for name in names:
        _, plus, minus, _, _ = STATEMENTS[name]
        proposed = left.get(name)
        before = sheet.heads(f"4.{name}", proposed)
        a, b = _moves(sheet, given, plus), _moves(sheet, given, minus)
        out[name] = {"before": before, "proposed": proposed, "known": proposed is not None or any(f"4.{name}.{h}" in sheet.typed for h in HEADS), "plus": a, "minus": b, "after": {h: before[h] + a[h] - b[h] for h in HEADS}}
    return out


def left_after(ret: GstReturn) -> dict:
    """For the next return: kept with this one when it is checked or filed (figures.keep_sales)."""
    from . import figures
    return {name: {h: str(v) for h, v in of["after"].items()} for name, of in balances(figures.Sheet(ret)).items() if of["known"]}


def short(name: str, of: dict) -> str:
    """Why the portal would not take it, and what to do; blank: nothing is short."""
    from . import figures
    off = {h: -v for h, v in of["after"].items() if v < 0}
    if not off:
        return ""
    by = ", ".join(f"{figures.NAMES[h]} Rs {rules.rupees(v)}" for h, v in off.items())
    _, _, _, _, where = STATEMENTS[name]
    unknown = "" if of["known"] else f" The balance before this return is not entered, so it counts as zero. If the portal shows one ({where}), enter it at the end of the ITC table."
    if name == "reclaim":
        return f"More ITC is reclaimed in 4(D)(1) than was reversed before and in 4(B)(2): {by} too much.{unknown} Otherwise reclaim less, or reverse the excess in 4(B)(2)."
    return f"More ITC with reverse charge is taken in 4(A)(2) and 4(A)(3) than tax was paid in 3.1(d): {by} too much.{unknown} Otherwise declare the tax in 3.1(d), or take less ITC."


# ---------------------------------------------------------------- what stops the filing

def _after_years(day: dt.date, years: int) -> dt.date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=day.day - 1)


def barred(ret: GstReturn, on: dt.date | None = None) -> str:
    """Why it is too late to file this return at all, or blank."""
    on = on or timezone.localdate()
    if ret.form != "GSTR3B" or ret.due_date is None or not rules.applies(BAR, on):
        return ""
    years = int(rules.value(BAR, on))
    last = _after_years(ret.due_date, years)
    return f"{ret} was due on {ret.due_date:%d-%m-%Y}. A return cannot be filed more than {years} years after its due date (s.39(11)); the last day was {last:%d-%m-%Y}. The portal does not take it any more." if on > last else ""


def blocks(ret: GstReturn) -> list[tuple[str, str]]:
    """(text, table of the return) for everything that stops a GSTR-3B from being filed."""
    from . import figures, ims
    if ret.form != "GSTR3B":
        return []
    late, old = barred(ret), ims.out_of_date(ret.registration, ret.period)
    return [*([(late, "")] if late else []), *([(old, "ITC")] if old else []), *((said, "ITC") for name, of in balances(figures.Sheet(ret)).items() if (said := short(name, of)))]


def refuse_blocked(ret: GstReturn):
    found = blocks(ret)
    if found:
        raise BusinessRuleError(found[0][0], code="blocked")


def refuse_barred(ret: GstReturn, on: dt.date):
    late = barred(ret, on)
    if late:
        raise BusinessRuleError(late, code="barred")


def reminder(ret: GstReturn) -> str:
    return BREAKUP if ret.form == "GSTR3B" and rules.applies("liability_breakup", ret.period_end) else ""

