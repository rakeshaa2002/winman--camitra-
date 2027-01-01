"""The step tests of the owner's brief (P9) through the server, in their order, in a fresh copy of the demo client. The figures are the
brief's; never change one to make a test pass. After each step the checks that must always be true (H6) run."""
import datetime as dt
import json
from decimal import Decimal as D

import pytest
from rest_framework.test import APIClient

from apps.accounting import demo, ledger
from apps.accounting.books import Books, balance
from apps.accounting.models import AcMember, BookEvent, Document, Entry, EntryLine
from apps.core.models import User
from test_accounting_books import checks

START, END = dt.date(2026, 4, 1), dt.date(2026, 12, 31)


class Desk:
    """One person at the screen: opens a form, types, saves."""

    def __init__(self, user, book):
        self.api, self.book, self.base = APIClient(), book, f"/api/accounting/{book.client_id}/"
        self.api.force_authenticate(user)

    def get(self, path, status=200):
        r = self.api.get(self.base + path)
        assert r.status_code == status, r.content[:400]
        return json.loads(r.content)

    def post(self, path, body=None, status=200):
        r = self.api.post(self.base + path, body or {}, format="json")
        assert r.status_code == status, r.content[:600]
        return json.loads(r.content)

    def form(self, page, q="", **v):
        self.page = page
        self.got = self.get(f"form/{page}?{q}")
        for k, x in v.items():
            self.type(k, x)
        return self

    def type(self, label, value, what=None):
        s = self.got["s"]
        s["v"][label] = value
        self.got = self.post(f"form/{self.page}/try", {"s": s, "what": [what or f"v:{label}"]})
        return self

    def line(self, n, **x):
        for k, v in x.items():
            s = self.got["s"]
            while len(s["lines"]) <= n:
                s["lines"].append({})
            s["lines"][n][k] = v
            self.got = self.post(f"form/{self.page}/try", {"s": s, "what": [f"line:{n}:{k}"]})
        return self

    def save(self, do, status=200, **x):
        return self.post(f"form/{self.page}/save", {"s": self.got["s"], "do": do, **x}, status)

    def act(self, page, key, do, v=None, status=200, **x):
        return self.post(f"act/{page}/{key}", {"do": do, "v": v, **x}, status)


@pytest.fixture
def people(firm, preparer):
    make = lambda n, role: User.objects.create_user(n, password="x-test", firm=firm, role=role, first_name=n.title())  # noqa: E731
    return {"partner": make("priya", "partner"), "manager": make("arjun", "reviewer"), "article": make("rahul", "preparer")}


@pytest.fixture
def desk(firm, people):
    return Desk(people["partner"], demo.load(firm, "kaveri"))


def journal(b, key):
    """What the document stands for in the books: account -> debit less credit."""
    out = {}
    for l in EntryLine.objects.filter(entry__document=b.document(key), entry__live=True).select_related("account"):
        out[l.account.name] = out.get(l.account.name, D(0)) + l.debit - l.credit
    return {k: f"{v:.2f}" for k, v in out.items() if v}


def figures(book, **want):
    b = Books(type(book).objects.get(pk=book.pk))
    checks(b)
    p, bal = ledger.profit_and_loss(b, START, END), ledger.balances(b, END)
    got = {"profit": p["net"], "ar": bal.get("ar"), "stock": bal.get("stock")}
    assert {k: f"{got[k]:.2f}" for k in want} == want  # noqa: E501
    return b


def key_of(book, number):
    return Document.objects.get(book=book, number=number, kind="invoice").key


def test_steps_1_to_8_15_17_18(desk):
    step1_2(desk, desk.book)
    for step in (step3, step4_5, step6, step7, step8, step15, step17_18):
        step(desk, desk.book, Books(desk.book))


def step1_2(desk, book):
    b = Books(book)
    party = {p.name: p.key for p in b.parties.values()}
    item = {i.name: i.key for i in b.items.values()}
    acc = {a.name: a.key for a in b.accounts.values()}
    # 1
    desk.form("invoices", **{"Customer Name": party["Hills and Valley Hotels"], "Invoice Date": "3112"})
    desk.line(0, item=item["Work Chair"], qty="10").line(1, item=item["Installation"], qty="2")
    got = desk.save("Save and Send")
    assert "credit limit" in json.dumps(got).lower(), got
    got = desk.save("Save and Send", ok=[got["ask"]["code"]])
    inv = got["key"]
    b = figures(book, profit="354705.00", ar="1138263.00", stock="314890.00")
    assert (b.document(inv).number, f"{b.document(inv).total:.2f}") == ("KI/26-27/027", "77408.00")
    assert journal(b, inv) == {"Accounts Receivable": "77408.00", "Sales": "-62000.00", "Service Income": "-3600.00", "Output CGST": "-5904.00", "Output SGST": "-5904.00", "Cost of Goods Sold": "30500.00", "Inventory Asset": "-30500.00"}
    # 2
    go = desk.act("invoices", inv, "Record Payment")["go"]
    desk.form("receipts", go.partition("?")[2], **{"Amount Received": "77336"})
    desk.got["s"]["al"] = {inv: {"amt": "77336", "tds": "72"}}
    got = desk.save("Save as Paid")
    assert got.get("key"), got
    b = figures(book)
    assert ledger and desk.get(f"record/invoices/{inv}")["state"] == "Paid"
    assert journal(b, got["key"]) == {"Deccan Bank - Current 4471": "77336.00", "TDS Receivable": "72.00", "Accounts Receivable": "-77408.00"}


def step3(desk, book, b):
    k = key_of(book, "KI/26-27/025")
    rec = desk.get(f"record/invoices/{k}")
    assert rec["state"] == "Pending Approval" and "Approve" in rec["next"]["do"]
    assert desk.act("invoices", k, "Approve").get("toast")
    assert desk.get(f"record/invoices/{k}")["state"] == "Sent"
    figures(book, profit="430355.00", ar="1237265.00", stock="241040.00")


def step4_5(desk, book, b):
    p = next(x.key for x in b.parties.values() if x.name == "Nandi Engineering")
    desk.form("bills", **{"Vendor Name": p, "Bill#": "NE/110", "Bill Date": "3112"})
    if desk.got["s"]["lines"][0].get("acc") != "jobwork":
        desk.line(0, acc=next(a.key for a in b.accounts.values() if a.name == "Job Work Charges"))
    desk.line(0, rate="40000")
    assert desk.got["s"]["x"]["tds"]
    got = desk.save("Save as Open")
    assert got.get("key"), got
    b = figures(book)
    assert f"{b.document(got['key']).total:.2f}" == "46400.00"
    assert journal(b, got["key"]) == {"Job Work Charges": "40000.00", "Input CGST": "3600.00", "Input SGST": "3600.00", "TDS Payable": "-800.00", "Accounts Payable": "-46400.00"}
    again = desk.form("bills", **{"Vendor Name": p, "Bill#": "NE/110", "Bill Date": "3112"}).line(0, acc="jobwork", rate="100").save("Save as Open")
    assert "ask" in again and "already" in json.dumps(again["ask"]) and got["key"] in json.dumps(again["ask"]), again


def step6(desk, book, b):
    desk.form("expenses", **{"Date": "1511", "Expense Account": "office" if "office" in b.accounts else "rent", "Amount": "100"})
    got = desk.save("Save", 400)
    assert "Purchases is locked up to 30-Nov-2026" in got["detail"]


def step7(desk, book, b):
    k = key_of(book, "KI/26-27/022")
    go = desk.act("invoices", k, "Create Credit Note")["go"]
    desk.form("creditnotes", go.partition("?")[2], **{"Credit Note Date": "3112"})
    lines = desk.got["s"]["lines"]
    cab = next(i.key for i in b.items.values() if i.name == "Storage Cabinet")
    desk.got["s"]["lines"] = [{**l, "qty": "1"} for l in lines if l.get("item") == cab]
    got = desk.save("Save as Open")
    assert got.get("key"), got
    b = figures(book)
    assert journal(b, got["key"]) == {"Accounts Receivable": "-20650.00", "Sales": "17500.00", "Output IGST": "3150.00", "Cost of Goods Sold": "-8600.00", "Inventory Asset": "8600.00"}
    assert f"{balance(b.document(k)):.2f}" == "144550.00"


def step8(desk, book, b):
    k = key_of(book, "KI/26-27/024")
    w = desk.act("invoices", k, "Void")
    assert w["win"]["fields"]
    assert desk.act("invoices", k, "Void", {w["win"]["fields"][0]["key"]: ""}, 400)
    desk.act("invoices", k, "Void", {w["win"]["fields"][0]["key"]: "Order cancelled"})
    b = figures(book, profit="350305.00", ar="1143455.00", stock="280490.00")
    assert Entry.objects.filter(document=b.document(k), live=True).count() == 0 and Entry.objects.filter(document=b.document(k)).count() >= 2
    return b


def step15(desk, book, b):
    desk.form("adjust", **{"Date": "3112", "Reason": "Damaged goods"}).line(0, item=next(i.key for i in b.items.values() if i.name == "Work Table"), nq="10")
    got = desk.save("Convert to Adjusted")
    assert got.get("key"), got
    b = figures(book)
    assert journal(b, got["key"]) == {"Stock Written Off": "7198.00", "Inventory Asset": "-6100.00", "Input CGST": "-549.00", "Input SGST": "-549.00"}


def step17_18(desk, book, b):
    from apps.accounting.models import BankMatch
    exp = [d for d in Document.objects.filter(book=book, kind="expense", date__gte=dt.date(2026, 12, 1)).exclude(status__in=("Draft", "Void"))]
    hit = {m.document_id for m in BankMatch.objects.filter(line__book=book)}
    free = next(d for d in exp if d.pk not in hit)
    bound = next((d for d in exp if d.pk in hit), None) or Document.objects.filter(pk__in=hit, date__gte=dt.date(2026, 12, 1)).first()
    if bound:
        from apps.accounting.lists import PG
        assert "matched" in desk.get(f"form/{PG[bound.kind]}?key={bound.key}", 400)["detail"]
    desk.form("expenses", f"key={free.key}", Notes="Changed")
    got = desk.save("Save")
    assert got["ask"]["ask"] == "why", got
    got = desk.save("Save", why="Wrong note")
    assert got.get("key"), got
    e = BookEvent.objects.filter(book=book, key=free.key, action="edit").last()
    assert e.exception and e.why == "Wrong note" and e.old and e.new
    figures(book)


def test_step_19_and_rights(desk, people, firm):
    """P10: each refusal is asked from the server directly."""
    book, art = desk.book, Desk(people["article"], desk.book)
    b = Books(book)
    c = next(p.key for p in b.parties.values() if p.name == "Coastal Offices")
    art.form("invoices", **{"Customer Name": c}).line(0, item=next(i.key for i in b.items.values() if i.name == "Work Chair"), qty="1")
    assert "Submit for Approval" in [x["text"] for x in art.got["form"]["buttons"]]
    got = art.save("Save and Send")
    rec = art.get(f"record/invoices/{got['key']}")
    assert rec["state"] == "Pending Approval" and not rec["next"]["do"]
    assert not Entry.objects.filter(document__key=got["key"], book=book).exists()
    assert art.act("invoices", got["key"], "Approve", status=403)
    assert "settings" not in json.dumps(art.get("frame")["nav"])
    assert desk.act("invoices", got["key"], "Approve").get("toast")
    figures(book)
    # only his clients
    other = demo.load(firm, "nandi")
    AcMember.objects.create(user=people["article"], book=book, role="Article")
    assert art.api.get(f"/api/accounting/{other.client_id}/frame").status_code == 404
    assert [r["id"] for r in json.loads(art.api.get("/api/accounting").content)["rows"]] == [book.client_id]
    # another firm
    from apps.core.models import Firm
    alien = User.objects.create_user("alien", password="x", firm=Firm.objects.create(name="Other"), role="partner")
    assert Desk(alien, book).get("frame", 404)
    # a client and the time sheet staff
    for name, role, yes, no in (("kiran", "Client", "invoices", None), ("manu", "Timesheet staff", "timesheet", "invoices")):
        u = User.objects.create_user(name, password="x", firm=firm, role="preparer")
        AcMember.objects.create(user=u, book=book, role=role)
        d = Desk(u, book)
        d.get(f"list/{yes}")
        if no:
            d.get(f"list/{no}", 403)
            d.get("home", 403)
        assert d.api.get(f"/api/accounting/{other.client_id}/frame").status_code == 404
        assert len(json.loads(d.api.get("/api/accounting").content)["rows"]) == 1


def test_the_same_press_twice_makes_one_document(desk):
    b = Books(desk.book)
    desk.form("invoices", **{"Customer Name": next(p.key for p in b.parties.values() if p.name == "Coastal Offices")}).line(0, item=next(i.key for i in b.items.values() if i.name == "Work Chair"), qty="1")
    n = Document.objects.filter(book=desk.book).count()
    one, two = desk.save("Save and Send", token="t-1"), desk.save("Save and Send", token="t-1")
    assert one == two and one.get("key") and Document.objects.filter(book=desk.book).count() == n + 1
