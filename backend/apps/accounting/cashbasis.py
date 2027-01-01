"""
Results on cash basis: an invoice counts when it is paid, a bill when we pay it. Every settlement takes its share of the income and
the cost that its document brought. What has no party ledger (an expense paid at once, a journal) counts on its own day.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from functools import reduce

from .books import Books
from .ledger import PL
from .models import Allocation, EntryLine
from .sums import ZERO

ON_ACCOUNT = ("invoice", "opinv", "bill", "opbill", "creditnote", "vendorcredit")


def rows(b: Books, start: dt.date, to: dt.date) -> list[tuple[dt.date, int, object]]:
    """Day, account, debit less credit."""
    lines = EntryLine.objects.filter(book=b.book, entry__live=True, account__type__in=PL)
    out = [(d, acc, dr - cr) for d, acc, dr, cr in lines.filter(date__gte=start, date__lte=to).exclude(entry__document__kind__in=ON_ACCOUNT).values_list("date", "account_id", "debit", "credit")]
    got = list(Allocation.objects.filter(book=b.book, date__gte=start, date__lte=to).select_related("source", "target"))
    docs = {d.pk: d for a in got for d in (a.source, a.target) if d is not None and d.kind in ON_ACCOUNT}
    own = defaultdict(lambda: defaultdict(lambda: ZERO))
    for doc, acc, dr, cr in lines.filter(entry__document__in=docs).values_list("entry__document_id", "account_id", "debit", "credit"):
        own[doc][acc] += dr - cr
    for a in got:
        for d, amount in ((a.target, a.amount + a.tds), (a.source, a.amount)):
            if d is not None and d.pk in docs and d.total:
                out += [(a.date, acc, v * amount / d.total) for acc, v in own[d.pk].items()]
    return out


def moved(b: Books, start: dt.date, to: dt.date) -> dict:
    """Account key: debit less credit, as ledger.moved gives it on accrual basis."""
    out = defaultdict(lambda: ZERO)
    for _, acc, v in rows(b, start, to):
        out[b.account_of[acc].key] += v
    return {k: v.quantize(ZERO.__class__("0.01")) for k, v in out.items()}


def moved_by_month(b: Books, start: dt.date, to: dt.date) -> dict:
    def put(out, r):
        out[r[0].replace(day=1)][b.account_of[r[1]].key] += r[2]
        return out
    return reduce(put, rows(b, start, to), defaultdict(lambda: defaultdict(lambda: ZERO)))
