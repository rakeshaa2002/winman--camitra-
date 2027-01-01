"""Balances. Everything is added up from DayTotal by PostgreSQL. Debit is plus, credit is minus.

Income and expense ledgers start with zero on 1 April; the result of earlier years is part of Retained Earnings in every
report, without a closing entry (brief, H5)."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Case, F, Sum, When

from .books import HOLD, Books, year_of
from .models import Account, DayTotal, Document
from .sums import ZERO

PL = ("Income", "Cost of Goods Sold", "Expense", "Other Income", "Other Expense")


def is_pl(a: Account) -> bool:
    return a.type in PL


@dataclass
class Row:
    account: Account
    op: Decimal = ZERO
    dr: Decimal = ZERO
    cr: Decimal = ZERO

    @property
    def cl(self):
        return self.op + self.dr - self.cr


def _days(b: Books, cc: str | None):
    q = DayTotal.objects.filter(book=b.book)
    return q.filter(cost_centre=cc) if cc else q


def trial(b: Books, start: dt.date, end: dt.date, cc: str | None = None) -> list[Row]:
    year = year_of(start)
    net = F("debit") - F("credit")
    got = _days(b, cc).filter(date__lte=end).values("account_id").annotate(
        before=Sum(Case(When(date__lt=start, then=net), default=ZERO)), old=Sum(Case(When(date__lt=year, then=net), default=ZERO)),
        d=Sum(Case(When(date__gte=start, then=F("debit")), default=ZERO)), c=Sum(Case(When(date__gte=start, then=F("credit")), default=ZERO)))
    rows, kept = {}, ZERO
    for r in got:
        a = b.account_of[r["account_id"]]
        if is_pl(a):
            kept += r["old"]
            rows[a.pk] = Row(a, r["before"] - r["old"], r["d"], r["c"])
        else:
            rows[a.pk] = Row(a, r["before"], r["d"], r["c"])
    if kept:
        re = b.acc("re")
        rows.setdefault(re.pk, Row(re)).op += kept
    return [rows[a.pk] for a in sorted(b.accounts.values(), key=lambda a: (a.position, a.pk)) if a.pk in rows and (rows[a.pk].op or rows[a.pk].dr or rows[a.pk].cr)]


def moved(b: Books, start: dt.date, end: dt.date, cc: str | None = None) -> dict[str, Decimal]:
    """Debit less credit of a period, by the key of the ledger."""
    got = _days(b, cc).filter(date__range=(start, end)).values("account_id").annotate(v=Sum(F("debit") - F("credit")))
    return {b.account_of[r["account_id"]].key: r["v"] for r in got if r["v"]}


def balances(b: Books, to: dt.date, cc: str | None = None) -> dict[str, Decimal]:
    """Of every ledger on a day, by key; the result of earlier years in Retained Earnings."""
    return {r.account.key: r.cl for r in trial(b, to, to, cc)}


def balance(b: Books, key: str, to: dt.date) -> Decimal:
    return balances(b, to).get(key, ZERO)


def brought(b: Books) -> set[dt.date]:
    """The months whose figures came as an imported trial balance: there are no bills or challans behind them."""
    return {d.replace(day=1) for d in Document.objects.filter(book=b.book, kind="journal", data__tb=1).exclude(status__in=HOLD).values_list("date", flat=True)}


def profit_and_loss(b: Books, start: dt.date, end: dt.date, cc: str | None = None, move: dict | None = None) -> dict:
    m = moved(b, start, end, cc) if move is None else move

    def part(kind):
        sign = -1 if kind in ("Income", "Other Income") else 1
        return [(a, sign * m[a.key]) for a in sorted(b.accounts.values(), key=lambda a: (a.position, a.pk)) if a.type == kind and m.get(a.key)]
    inc, cogs, exp, oi, oe = (part(k) for k in PL)
    total = lambda rows: sum((v for _, v in rows), ZERO)  # noqa: E731
    gross = total(inc) - total(cogs)
    op = gross - total(exp)
    return {"inc": inc, "cogs": cogs, "exp": exp, "oi": oi, "oe": oe, "tInc": total(inc), "tCogs": total(cogs), "gross": gross, "tExp": total(exp), "op": op,
            "tOi": total(oi), "tOe": total(oe), "net": op + total(oi) - total(oe)}


def sheet(b: Books, to: dt.date, cc: str | None = None) -> tuple[dict[str, Decimal], Decimal]:
    """Balance sheet ledgers on a day, and the profit of the year so far."""
    v = {k: x for k, x in balances(b, to, cc).items() if x and not is_pl(b.accounts[k])}
    return v, profit_and_loss(b, year_of(to), to, cc)["net"]


__all__ = ["Row", "balance", "balances", "is_pl", "moved", "profit_and_loss", "sheet", "trial"]
