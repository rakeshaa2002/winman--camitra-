"""The pages do not ask the database once more for each line (brief, P12: large books)."""
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounting import store
from apps.accounting.books import Books
from test_accounting_steps import desk, people  # noqa: F401

pytestmark = pytest.mark.django_db
OWN = ["home", "list/invoices?view=All Invoices", "list/customers", "list/receipts", "list/items", "list/coa", "strip/invoices/none", "bank/bank"]


def asked(desk, path):
    with CaptureQueriesContext(connection) as q:
        r = desk.api.get(desk.base + path)
    return r.status_code, len(q)


def more(desk, n=40):
    b = Books(desk.book)
    b.quiet = True
    who = [p.key for p in b.parties.values() if p.kind == "c"][:4]
    for k in range(n):
        d = {"t": "invoice", "no": f"SP/{k:04d}", "date": b.today, "due": b.today, "party": who[k % len(who)], "status": "Sent", "pos": "29", "lines": [{"acc": "sales", "desc": "Work", "qty": 1, "rate": D(1000 + k), "gst": 18}]}
        store.put(b, d)


def test_queries_do_not_grow_with_the_books(desk):  # noqa: F811
    from apps.accounting.reports.base import every
    PAGES = [*OWN, *(f"reports/{k}" for k in every())]
    for p in PAGES:
        asked(desk, p)  # what is kept after the first call
    before = {p: asked(desk, p) for p in PAGES}
    more(desk)
    after = {p: asked(desk, p) for p in PAGES}

    assert {p for p in PAGES if before[p][0] != 200} == set()
    assert {p: (before[p][1], after[p][1]) for p in PAGES if after[p][1] > before[p][1] + 3} == {}
