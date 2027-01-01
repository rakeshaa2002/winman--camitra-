"""The end of a year: the fourteen lines, closing, turning back (brief, F9; step 22 of P9)."""
import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounting import demo, ledger, store, yearend
from apps.accounting.books import Books
from apps.accounting.models import Book, BookEvent, Document, PeriodLock
from apps.core.models import Firm, User
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db
END = dt.date(2026, 3, 31)


class Seat:
    def __init__(self, book, user):
        self.book, self.api = book, APIClient()
        self.api.force_authenticate(user)

    def url(self):
        return f"/api/accounting/{self.book.client_id}/yearend"

    def get(self, status=200):
        r = self.api.get(self.url())
        assert r.status_code == status, r.content[:400]
        return r.json()

    def do(self, do, key="", status=200, **x):
        r = self.api.post(self.url(), {"do": do, "key": key, **x}, format="json")
        assert r.status_code == status, r.content[:400]
        return r.json()


@pytest.fixture
def nandi():
    f = Firm.objects.create(name="Year and Co")
    book = demo.load(f, "nandi")
    people = {r: User.objects.create_user(f"{r}@year.test", password="x", firm=f, role=r) for r in ("partner", "reviewer", "preparer")}
    return {r: Seat(book, u) for r, u in people.items()} | {"book": book}


def now(x):
    return Books(Book.objects.get(pk=x["book"].pk))


def finish(seat):
    for r in seat.get()["rows"]:
        if r["state"] == "open" and r["key"] != "lock":
            if r["hand"]:
                seat.do("done", r["key"], v={"w": "looked at"})
            else:
                seat.do("no", r["key"], v={"w": "only the final accounts are made here"})


def test_the_lines_say_what_is_open(nandi):
    d = nandi["partner"].get()

    assert d["year"] == "2025-26" and len(d["rows"]) == 14 and d["net"] == "₹5,10,000.00"
    assert d["why"] and {r["word"] for r in d["rows"]} <= {"Done", "Open"}
    assert nandi["partner"].do("no", "prov")["win"]["fields"][0]["must"]
    nandi["partner"].do("no", "prov", 400, v={"w": ""})
    nandi["partner"].do("done", "lock", 400, v={"w": "x"})
    nandi["partner"].do("no", "prov", v={"w": "nothing is due"})
    r = next(r for r in nandi["partner"].get()["rows"] if r["key"] == "prov")
    assert r["word"] == "Not needed" and "nothing is due" in r["said"]
    nandi["partner"].do("unmark", "prov")
    assert next(r for r in nandi["partner"].get()["rows"] if r["key"] == "prov")["state"] == "open"
    nandi["partner"].do("close", status=400, v=None)  # lines are open


def test_close_and_turn_back(nandi):
    p, b = nandi["partner"], now(nandi)
    before, was = ledger.balances(b, END), {l.part: l.date for l in PeriodLock.objects.filter(book=b.book)}
    finish(p)
    nandi["preparer"].do("close", status=403)
    w = p.do("close")["win"]

    caps = [x.name for x in b.accounts.values() if x.type == "Equity" and x.key not in ("re", "obo", "drawings")]
    row = lambda *r: [list(r)]  # noqa: E731
    p.do("close", status=400, v={"p": row("A", "90", caps[0], "", "")})
    v = {"p": row("Owner", "60", caps[0], "", "") + row("Partner two", "40", caps[0], "", "")}
    ask = p.do("close", v=v)["ask"]
    assert "3,06,000.00" in ask["text"] and "2,04,000.00" in ask["text"], ask
    p.do("close", v=v, ok=["close"])
    b = now(nandi)
    after = ledger.balances(b, END)
    assert after.get("re", 0) - before.get("re", 0) == D("510000") and ledger.balance(b, "re", END + dt.timedelta(1)) == before.get("re", 0)
    assert before.get(w_key(b, caps[0]), 0) - after[w_key(b, caps[0])] == D("510000")
    assert all(l.date >= END for l in PeriodLock.objects.filter(book=b.book)) and p.get()["closed"]
    assert sum(ledger.balances(b, END + dt.timedelta(1)).values()) == 0
    with pytest.raises(Exception):  # nothing more goes into the year
        store.must_be_open(b, "journal", END)
    # Transaction Locking does not open a closed year
    lock = p.url().replace("yearend", "locking")
    r = p.api.post(lock, {"do": "Unlock", "part": "Sales", "v": {"r": "x"}}, format="json")
    assert r.status_code == 400 and "closed" in r.json()["detail"], r.content
    nandi["reviewer"].do("back", status=403, why="x")
    assert p.do("back")["ask"]["ask"] == "why"
    p.do("back", why="a bill was forgotten")
    b = now(nandi)
    assert ledger.balances(b, END) == before and {l.part: l.date for l in PeriodLock.objects.filter(book=b.book)} == was
    assert Document.objects.filter(book=b.book, data__closing="2025-26", status="Void").count() == 1
    assert BookEvent.objects.filter(book=b.book, exception=True, why="a bill was forgotten").exists() and not p.get()["closed"]


def w_key(b, name):
    return next(x.key for x in b.accounts.values() if x.name == name)


def test_interest_and_pay_are_costs_before_the_share(nandi):
    b = now(nandi)
    cap = next(x.key for x in b.accounts.values() if x.type == "Equity" and x.key not in ("re", "obo", "drawings"))
    s = yearend.share(b, [{"name": "A", "ratio": "50", "acc": cap, "int": "12", "rem": "100000"}, {"name": "B", "ratio": "50", "acc": cap, "int": "", "rem": ""}], dt.date(2025, 4, 1), END)
    assert s["net"] == D("510000") and s["left"] == s["net"] - s["interest"] - D("100000") and sum(r["share"] for r in s["rows"]) == s["left"]


@pytest.mark.parametrize("profit,limit", [(-5, 300000), (100000, 300000), (600000, 540000), (1000000, 780000)])
def test_the_limit_of_the_remuneration(profit, limit):
    assert yearend.pay_limit(D(profit)) == limit
