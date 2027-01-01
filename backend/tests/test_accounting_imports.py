"""Import from Excel (brief, C10 and K4): every kind with its own sample file, duplicates, errors, undo, rights."""
import datetime as dt
import io
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook

from apps.accounting import ledger
from apps.accounting.books import Books
from apps.accounting.models import Account, Book, Document, Entry, ImportBatch, Item, Party, Simple
from apps.accounting.spec import spec
from tests.test_accounting_setup import api, make, office  # noqa: F401

pytestmark = pytest.mark.django_db
ORDER = ["Chart of Accounts", "Customers", "Vendors", "Contact Persons", "Items", "Price Lists", "Opening Balances", "Composite Items", "Item Groups", "Invoices", "Bills", "Payments Received", "Payments Made", "Credit Notes", "Vendor Credits", "Expenses", "Manual Journals",
         "Quotes", "Sales Orders", "Delivery Challans", "Retainer Invoices", "Purchase Orders", "Recurring Invoices", "Recurring Bills", "Recurring Expenses", "Adjustments", "Transfer Orders", "Projects", "Project Tasks", "Timesheet", "Fixed Assets", "Budgets", "Bills of Entry"]


class Seat:
    def __init__(self, office, who="partner"):
        self.api, self.office, self.at = api(office[who]), office, f"/api/accounting/{office['client'].pk}/import"

    @property
    def b(self):
        return Books(Book.objects.get(client=self.office["client"]))

    def post(self, status=200, **x):
        r = self.api.post(self.at, x, format="json")
        assert r.status_code == status, r.content[:600]
        return r.json()

    def read(self, what, data, name="file.xlsx", status=200, **x):
        r = self.api.post(self.at, {"do": "read", "what": what, "file": SimpleUploadedFile(name, data), **x}, format="multipart")
        assert r.status_code == status, r.content[:600]
        return r.json()

    def look(self, what, data, maps=None, name="file.xlsx", at=None, **x):
        m = self.read(what, data, name, **x)
        self.key = {"what": what, "batch": m["batch"]}
        self.seen = self.post(do="preview", at={**m["at"], **(at or {})}, how=m["how"], dec=m["dec"], maps=maps or {}, **self.key)
        return self.seen

    def take(self, ok=(), **x):
        if not self.seen["ready"]:
            pytest.fail(f"{self.key['what']}: {[r['why'] for r in self.seen['rows'][:3]]} {self.seen['notes']}")
        a = self.post(do="take", ok=list(ok), **self.key, **x)
        for _ in range(3):
            if "ask" not in a:
                return a
            a = self.post(do="take", ok=[*ok, a["ask"]["code"]], **self.key, **x)
            ok = [*ok, a["ask"]["code"]] if "ask" in a else ok
        return a

    def sample(self, what):
        return self.api.get(self.at, {"what": what, "sample": "XLSX"}).content


@pytest.fixture
def seat(office):  # noqa: F811
    make(office, modules=[m[0] for m in spec("modules")])
    b = Book.objects.get(client=office["client"])
    b.settings = {**b.settings, "godowns": ["Main store", "Showroom"]}
    b.save()
    return Seat(office)


def book(rows):
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    f = io.BytesIO()
    wb.save(f)
    return f.getvalue()


def balances(s, on="2026-07-31"):
    return {k: v for k, v in ledger.balances(s.b, dt.date.fromisoformat(on)).items() if v}


def equal(s):
    assert not sum(l.debit - l.credit for e in Entry.objects.filter(book=s.b.book, live=True).prefetch_related("lines") for l in e.lines.all())


def test_every_sample_goes_in_and_comes_out_again(seat):
    assert set(ORDER) | {"Trial Balance"} == set(spec("imports"))
    batches, bad = [], {}
    for what in ORDER:
        data = seat.sample(what)
        if what == "Bills of Entry":  # needs the bill of an import
            seat.look("Bills", book([["Date", "Bill Number", "Vendor Name", "Item", "Quantity", "Rate"], ["20-05-2026", "TM-55", "Timber Mart", "Work Chair", 2, 42000]]))
            batches.append(seat.take()["batch"])
        p = seat.look(what, data)
        if p["bad"] or not p["ready"]:
            bad[what] = (p["rows"][:1], p["notes"])
            continue
        batches.append(seat.take()["batch"])
        again = seat.look(what, data)
        if again["ready"] and what != "Opening Balances":  # the same balances once more change nothing
            bad[what + " again"] = again["rows"][:1]
    assert not bad, "\n".join(f"{k}: {v}" for k, v in bad.items())
    equal(seat)
    for n in reversed(batches):
        a = seat.post(do="undo", id=n)
        seat.post(do="undo", id=n, ok=[a["ask"]["code"]])
    equal(seat)
    assert balances(seat) == {}
    assert not Document.objects.filter(book=seat.b.book).exclude(status="Void").exclude(kind="open").exists()
    assert not Party.objects.filter(book=seat.b.book, active=True).exists() and not Item.objects.filter(book=seat.b.book, active=True).exists()
    for what in ORDER[:5]:  # and once more: what was undone may come again
        seat.look(what, seat.sample(what))
        seat.take()
    assert Party.objects.filter(book=seat.b.book, active=True).count() == 2


MASTERS = ("Chart of Accounts", "Customers", "Vendors", "Items")


def masters(seat):
    for what in MASTERS:
        seat.look(what, seat.sample(what))
        seat.take()


HEAD = ["Invoice Number", "Date", "Customer Name", "Item", "Quantity", "Rate", "Tax Rate %", "Total"]


def test_lines_of_one_number_are_one_invoice(seat):
    masters(seat)
    p = seat.look("Invoices", book([HEAD, ["A-1", "15-04-2026", "Hills Hotel", "Work Chair", 2, 6200, 18, 20532], [None, None, None, "Work Chair", 1, 5000, "18%", None], ["A-2", "16-04-2026", "hills hotel", "Work Chair", 1, 100, 0.18, 999], ["A-3", "17-04-2026", "Nobody", "Work Chair", 1, 1, 18, None],
                                     ["A-4", "99-04-2026", "Hills Hotel", "Work Chair", 1, 1, 18, None], ["A-5", "17-04-2026", "Hills Hotel", "Work Chair", 1, 1, 17, None]]))
    assert (p["ready"], p["check"], p["bad"]) == (2, 1, 3)
    why = " ".join(r["why"] for r in p["rows"])
    assert "Nobody is not there" in why and "is no date" in why and "17% was no rate" in why and "The total in the file is 999.00" in why
    assert not Document.objects.filter(book=seat.b.book, kind="invoice").exists(), "a preview saves nothing"
    a = seat.take()
    assert a["left"] == 3
    d = Document.objects.get(book=seat.b.book, number="A-1")
    assert d.total == D(20532) and d.lines.count() == 2 and d.status == "Sent" and str(d.due) == "2026-05-15"
    equal(seat)


def test_the_lines_with_errors_as_a_file(seat):
    masters(seat)
    seat.look("Invoices", book([HEAD, ["A-3", "17-04-2026", "Nobody", "Work Chair", 1, 1, 18, None]]))
    rows = [[c.value for c in r] for r in load_workbook(io.BytesIO(seat.api.get(seat.at, {"what": "Invoices", "errors": seat.key["batch"]}).content)).active]
    assert any("Nobody" in [str(c) for c in r] for r in rows) and any("is not there" in str(c) for r in rows for c in r)


def test_overwrite_changes_the_invoice_and_undo_brings_the_old_one_back(seat):
    masters(seat)
    rows = lambda rate: book([HEAD[:-1], ["A-1", "15-04-2026", "Hills Hotel", "Work Chair", 2, rate, 18]])  # noqa: E731
    seat.look("Invoices", rows(100))
    seat.take()
    assert seat.look("Invoices", rows(200))["old"] == 1
    assert seat.look("Invoices", rows(200), same="Overwrite")["ready"] == 1
    n = seat.take()["batch"]
    d = lambda: Document.objects.get(book=seat.b.book, number="A-1")  # noqa: E731
    assert d().total == 472
    seat.post(do="undo", id=n, ok=["undo"])
    assert d().total == 236 and d().status == "Sent"
    equal(seat)


def test_undo_is_refused_when_something_stands_on_it(seat):
    masters(seat)
    seat.look("Invoices", book([HEAD[:-1], ["A-1", "15-04-2026", "Hills Hotel", "Work Chair", 2, 100, 18]]))
    n = seat.take()["batch"]
    seat.look("Payments Received", book([["Date", "Payment Number", "Customer Name", "Amount Received", "Deposit To", "Invoice Number"], ["20-04-2026", "R-1", "Hills Hotel", 236, "Petty Cash", "A-1"]]))
    pay = seat.take()["batch"]
    assert "settled by R-1" in seat.post(do="undo", id=n, ok=["undo"], status=400)["detail"]
    first = ImportBatch.objects.filter(book=seat.b.book, what="Customers").last().pk
    assert "stands in other entries" in seat.post(do="undo", id=first, ok=["undo"], status=400)["detail"]
    seat.post(do="undo", id=pay, ok=["undo"])
    seat.post(do="undo", id=n, ok=["undo"])
    assert balances(seat, "2026-07-31").get("ar") is None


def test_two_payments_cannot_take_more_than_is_due(seat):
    masters(seat)
    seat.look("Invoices", book([HEAD[:-1], ["A-1", "15-04-2026", "Hills Hotel", "Work Chair", 2, 100, 18]]))
    seat.take()
    head = ["Date", "Payment Number", "Customer Name", "Amount Received", "Deposit To", "Invoice Number", "Amount Applied"]
    p = seat.look("Payments Received", book([head, ["20-04-2026", "R-1", "Hills Hotel", 200, "Petty Cash", "A-1", 200], ["21-04-2026", "R-2", "Hills Hotel", 200, "Petty Cash", "A-1", 200]]))
    assert p["ready"] == 1 and p["bad"] == 1


TB = [["Trial Balance of Tunga Traders"], ["as on 31-3-2026"], ["Particulars", "Debit", "Credit"], ["Capital Account"], ["Partners Capital", None, 300000], ["Current Assets"], ["Cash", 50000], ["Deccan Bank", 150000], ["Sundry Debtors"], ["Debtors of the shop", 100000],
      ["Sales Accounts"], ["Sales", None, 900000], ["Indirect Expenses"], ["Shop rent", 240000], ["Salaries", 660000], ["Grand Total", 1200000, 1200000]]


def test_a_trial_balance_makes_one_journal(office):  # noqa: F811
    make(office, start="2025-04-01")
    s = Seat(office)
    p = s.look("Trial Balance", book(TB))
    v = {m["key"]: m["v"] for m in p["maps"]}
    assert v["Cash"] == "cash" and v["Sales"] == "sales" and v["Shop rent"] == "rent" and v["Debtors of the shop"] == "ar" and v["Deccan Bank"] == "new:Bank", v
    assert "Grand Total" not in v and "Capital Account" not in v
    p = s.look("Trial Balance", book(TB), maps={"Deccan Bank": "new:Bank", "Partners Capital": "partcap"})
    assert p["bad"] == 0 and p["notes"][0][0] == "ok"
    s.take()
    b = s.b
    pl = ledger.balances(b, dt.date(2026, 3, 31))
    assert pl["partcap"] == -300000 and pl["ar"] == 100000 and sum(pl.values()) == 0
    bank = Account.objects.get(book=b.book, name="Deccan Bank")
    assert bank.type == "Bank" and pl[bank.key] == 150000
    d = Document.objects.get(book=b.book, kind="journal")
    assert d.data["tb"] == 1 and d.date == dt.date(2026, 3, 31) and d.total == 1200000
    assert ledger.brought(b)
    TB2 = [*TB[:-2], ["Salaries", 650000], ["Grand Total", 1190000, 1200000]]
    s.look("Trial Balance", book(TB2), maps={"Deccan Bank": bank.key}, same="Overwrite")
    a = s.take()
    assert ledger.balances(s.b, dt.date(2026, 3, 31))["suspense"] == 10000
    s.post(do="undo", id=a["batch"], ok=["undo"])
    assert Document.objects.get(pk=d.pk).status == "Published" and ledger.balances(s.b, dt.date(2026, 3, 31))["salary"] == 660000


def test_opening_balances_with_open_bills(seat):
    rows = [["Ledger", "Debit", "Credit", "Party", "Bill Number", "Bill Date"], ["Petty Cash", 1000], ["Accounts Receivable", 11800, None, "Hills Hotel", "OLD-1", "10-03-2026"], ["Accounts Payable", None, 5000, "Timber Mart", "T-9", "12-03-2026"], ["Sales", None, 5]]
    p = seat.look("Opening Balances", book(rows))
    assert p["ready"] == 3 and p["bad"] == 1 and "no opening balance" in p["rows"][0]["why"]
    n = seat.take()["batch"]
    assert balances(seat) == {"cash": 1000, "ar": 11800, "ap": -5000, "obo": -7800}
    seat.post(do="undo", id=n, ok=["undo"])
    assert balances(seat) == {}


def test_who_may_import(seat, office):  # noqa: F811
    seat.api.force_authenticate(office["preparer"])
    masters(seat)
    seat.look("Invoices", book([HEAD[:-1], ["A-1", "15-04-2026", "Hills Hotel", "Work Chair", 2, 100, 18]]))
    n = seat.take()["batch"]
    assert Document.objects.get(book=seat.b.book, kind="invoice").status == "Pending Approval"
    seat.post(do="undo", id=n, ok=["undo"], status=403)
    assert seat.read("Invoices", b"%PDF-1", "x.pdf", status=400)["detail"].startswith("This kind of file")
    assert not Simple.objects.filter(book=seat.b.book, page="imports").exists()
