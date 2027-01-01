"""What was open on a day, document by document. Today it is the same as the balance of each document; for an earlier day the
settlements after it do not count. Ageing, balances of parties, the split for micro and small enterprises and the forecast use it."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from .books import Books, HOLD, day
from .lists import journal_items
from .models import Allocation, Document
from .sums import ZERO, r2

DEBT = {"ar": ("invoice", "opinv"), "ap": ("bill", "opbill")}
CREDIT = {"ar": ("creditnote", "receipt"), "ap": ("vendorcredit", "payment")}


@dataclass
class Open:
    doc: Document
    party: int
    due: dt.date
    total: Decimal  # in rupees
    left: Decimal
    journal: bool = False


def _gone(x: dict, on: dt.date) -> bool:
    """Written off, or a cheque that came back, by that day."""
    w, b = x.get("wo"), x.get("bounced")
    return bool(w and day(w.get("date")) <= on or b and day(b) <= on)


def _used(b: Books, docs: list[Document], on: dt.date) -> dict[int, Decimal]:
    if on >= b.today and not any(d.date > b.today for d in docs):
        return {d.pk: d.used for d in docs}
    out: dict = defaultdict(lambda: ZERO)
    q = Allocation.objects.filter(book=b.book, date__lte=on).exclude(via__status__in=HOLD).select_related("via")
    for a in q:
        if _gone(a.via.data, on) and a.via.data.get("bounced"):
            continue
        if a.target_id:
            out[a.target_id] += a.amount + a.tds
        out[a.source_id] += a.amount
    return out


def debts(b: Books, side: str, on: dt.date, cc: str = "") -> list[Open]:
    """Invoices or bills, and journal lines of a party, with what is open on a day."""
    q = Document.objects.filter(book=b.book, kind__in=DEBT[side], date__lte=on).exclude(status__in=HOLD).order_by("date", "id")
    docs = list(q.filter(cost_centre=cc) if cc else q)
    used, out = _used(b, docs, on), []
    for d in docs:
        left = ZERO if _gone(d.data, on) else d.total - used.get(d.pk, ZERO)
        if left > 0:
            out.append(Open(d, d.party_id, d.due or d.date, r2(d.total * d.fx), r2(left * d.fx)))
    for x in journal_items(b):
        if x["k"] == side and x["amt"] > 0 and x["doc"].date <= on and not cc:
            out.append(Open(x["doc"], x["party"], x["doc"].date, x["amt"], x["amt"], True))
    return out


def credits(b: Books, side: str, on: dt.date) -> dict[int, Decimal]:
    """Money and credit notes of each party that are not used, and journal lines on its other side."""
    docs = list(Document.objects.filter(book=b.book, kind__in=CREDIT[side], date__lte=on, party__isnull=False).exclude(status__in=HOLD))
    used, out = _used(b, docs, on), defaultdict(lambda: ZERO)
    for d in docs:
        if not _gone(d.data, on):
            left = d.total - used.get(d.pk, ZERO)
            if left:
                out[d.party_id] += r2(left * d.fx)
    for x in journal_items(b):
        if x["k"] == side and x["amt"] < 0 and x["doc"].date <= on:
            out[x["party"]] -= x["amt"]
    return out


def is_small(b: Books, party: int) -> bool:
    """A micro or small enterprise of the MSMED Act."""
    p = b.party_of.get(party)
    return bool(p and (p.data.get("msme") or {}).get("type") in ("Micro", "Small"))


def total(rows: list[Open]) -> Decimal:
    return sum((x.left for x in rows), ZERO)


__all__ = ["Open", "credits", "debts", "is_small", "total"]
