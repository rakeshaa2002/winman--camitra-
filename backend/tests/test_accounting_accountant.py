"""The pages of the accountant (brief, F1, F3, F7, F8): vouchers, bulk entry, currency adjustments, transaction locking."""
import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounting import demo, home, ledger
from apps.accounting.access import Access
from apps.accounting.books import Books, balance
from apps.accounting.models import BankLine, BookEvent, Document, PeriodLock
from test_accounting_books import checks
from test_accounting_steps import Desk, people  # noqa: F401
from test_accounting_steps import journal as texts

END = dt.date(2026, 12, 31)


@pytest.fixture
def desk(firm, people):  # noqa: F811
    return Desk(people["partner"], demo.load(firm, "kaveri"))


def books(desk):
    desk.book.refresh_from_db()
    return Books(desk.book)


def of(b, key):
    return {k: D(v) for k, v in texts(b, key).items()}


def voucher(desk, k, lines, status=200, ok=(), **s):
    return desk.post("voucher", {"do": "save", "ok": list(ok), "s": {"k": k, "acc": "bank", "date": "2026-12-31", "lines": lines, **s}}, status)


def party(b, name):
    return next(p for p in b.parties.values() if p.name.startswith(name))


def open_bills(b, p, kinds):
    return [d for d in Document.objects.filter(book=b.book, party=p, kind__in=kinds).order_by("due", "id") if balance(d) > 0]


def test_a_payment_to_one_vendor_takes_the_oldest_bill_first(desk):
    b = books(desk)
    p = max((p for p in b.parties.values() if p.kind == "v" and p.currency == "INR"), key=lambda p: len(open_bills(b, p, ("bill", "opbill"))))
    bills = open_bills(b, p, ("bill", "opbill"))
    amount = balance(bills[0]) + 500
    s = {"k": "F5", "acc": "bank", "date": "2026-12-31", "lines": [{"acc": f"p:{p.key}", "dr": str(amount)}]}
    got = desk.post("voucher", {"do": "draw", "s": s})
    assert got["title"] == "Payment Voucher" and got["lines"][0]["text"] == p.name and "to pay" in got["lines"][0]["small"]
    assert got["bills"]["rows"][0]["key"] == bills[0].key and D(got["bills"]["rows"][0]["amt"]) == balance(bills[0])
    assert len(got["lines"]) == 2  # the next line is there at once
    r = voucher(desk, "F5", s["lines"])
    b = books(desk)
    doc = b.document(r["key"])
    assert r["page"] == "payments" and doc.kind == "payment" and doc.number == got["no"] and r["toast"] == f"Payment {doc.number} saved"
    assert balance(b.document(bills[0].key)) == 0
    assert of(b, doc.key) == {"Accounts Payable": amount if len(bills) > 1 else amount - 500, b.acc("bank").name: -amount, **({} if len(bills) > 1 else {b.acc("vendadv").name: D(500)})}
    checks(b)
    assert any(x["v"][1] == doc.number for x in desk.get("voucher?k=F5&date=2026-12-31")["day"]["rows"])


def test_against_bills_can_be_changed(desk):
    b = books(desk)
    p = next(p for p in b.parties.values() if p.kind == "c" and p.currency == "INR" and len(open_bills(b, p, ("invoice", "opinv"))) >= 2)
    first, second = open_bills(b, p, ("invoice", "opinv"))[:2]
    line = [{"acc": f"p:{p.key}", "dr": "1000"}]
    r = voucher(desk, "F6", line, al={second.key: "1000"}, al_of=p.key)
    b = books(desk)
    assert r["page"] == "receipts" and [(a["to"], a["amt"]) for a in b.as_dict(b.document(r["key"]))["alloc"]] == [(second.key, D(1000))]
    drawn = desk.post("voucher", {"do": "draw", "s": {"k": "F6", "acc": "bank", "date": "2026-12-31", "lines": line, "al": {second.key: "2000"}, "al_of": p.key}})["bills"]
    assert drawn["over"] and "1,000.00 more" in drawn["text"]
    assert "more than" in voucher(desk, "F6", line, 400, al={second.key: "2000"}, al_of=p.key)["detail"]
    other = desk.post("voucher", {"do": "draw", "s": {"k": "F6", "acc": "bank", "date": "2026-12-31", "lines": line, "al": {second.key: "1000"}, "al_of": "somebody"}})["bills"]
    assert other["rows"][0]["amt"] == "1000" and first.key == other["rows"][0]["key"]


def test_vouchers_with_more_lines_are_journals_with_their_type(desk):
    b = books(desk)
    vendor = party(b, "Chennai")
    r = voucher(desk, "F5", [{"acc": f"p:{vendor.key}", "dr": "1000"}, {"acc": "office", "dr": "250.50"}, {"acc": "", "dr": ""}], text="Two at once")
    r2 = voucher(desk, "F6", [{"acc": "intinc", "dr": "90"}], acc="cash")
    r3 = voucher(desk, "F4", [{"acc": "cash", "dr": "5000"}])
    r4 = voucher(desk, "F7", [{"acc": "dep", "dr": "100"}, {"acc": "office", "cr": "100"}])
    b = books(desk)
    kinds = [b.document(x["key"]).data["vt"] for x in (r, r2, r3, r4)]
    assert kinds == ["Payment", "Receipt", "Contra", "Journal"] and b.document(r["key"]).kind == "journal"
    assert of(b, r["key"]) == {"Accounts Payable": D(1000), b.acc("office").name: D("250.50"), b.acc("bank").name: D("-1250.50")}
    assert of(b, r2["key"]) == {b.acc("intinc").name: D(-90), b.acc("cash").name: D(90)}
    assert of(b, r3["key"]) == {b.acc("cash").name: D(5000), b.acc("bank").name: D(-5000)}
    checks(b)
    rows = {x["v"][1]: x["v"] for x in desk.get("voucher?date=2026-12-31")["day"]["rows"]}
    assert rows[b.document(r3["key"]).number][0] == "Contra" and rows[b.document(r["key"]).number][3] == "1,250.50"


def test_what_a_voucher_refuses(desk):
    no = lambda *a, **k: voucher(desk, *a, status=400, **k)["detail"]  # noqa: E731
    b = books(desk)
    assert "Choose a ledger" in no("F5", [])
    assert "not equal" in no("F7", [{"acc": "dep", "dr": "100"}, {"acc": "office", "cr": "90"}])
    assert "no cash or bank" in no("F7", [{"acc": "dep", "dr": "100"}, {"acc": "cash", "cr": "100"}])
    assert "cash and bank accounts only" in no("F4", [{"acc": "office", "dr": "100"}])
    assert "both sides" in no("F4", [{"acc": "bank", "dr": "100"}])
    assert "Line 1: choose" in no("F5", [{"acc": "", "dr": "100"}])
    assert "Line 2: type" in no("F5", [{"acc": "office", "dr": "100"}, {"acc": "dep"}])
    assert "customer or the vendor" in no("F5", [{"acc": "ap", "dr": "100"}])
    assert "stock comes from the items" in no("F7", [{"acc": "stock", "dr": "100"}, {"acc": "office", "cr": "100"}])
    assert "less than nothing" in no("F5", [{"acc": "office", "dr": "-100"}])
    foreign = next(p for p in b.parties.values() if p.currency != "INR")
    assert foreign.currency in no("F5" if foreign.kind == "v" else "F6", [{"acc": f"p:{foreign.key}", "dr": "100"}])
    assert "locked" in no("F5", [{"acc": "office", "dr": "100"}], date="2026-04-10")
    assert voucher(desk, "F5", [{"acc": "office", "dr": "100"}], date="2027-01-05")["ask"]["code"] == "A later date"


def test_ledgers_behind_a_voucher(desk):
    pick = lambda k: desk.get(f"pick/ledger?of={k}&date=2026-12-31")["items"]  # noqa: E731
    assert {r[3] for r in pick("F4")} <= {"Cash", "Bank", "Credit Card", "Payment Clearing"}
    assert not {r[3] for r in pick("F7")} & {"Cash", "Bank", "Stock", "Accounts Payable"}
    groups = [r[3] for r in pick("F5")]
    assert groups.index("Sundry Creditors") < groups.index("Sundry Debtors")


def test_an_article_enters_and_somebody_else_approves(desk, people):  # noqa: F811
    low = Desk(people["article"], desk.book)
    r = voucher(low, "F5", [{"acc": "office", "dr": "100"}])
    b = books(desk)
    assert b.document(r["key"]).status == "Pending Approval" and "waits for approval" in r["toast"] and of(b, r["key"]) == {}
    desk.act("journals", r["key"], "Approve")
    assert of(books(desk), r["key"])


ROWS = [{"date": "2026-12-15", "acc": "office", "amt": "840", "via": "cash", "notes": "Files and pens"}, {"date": "2026-12-16", "acc": "travel", "amt": "1180", "gst": "18", "via": "bank", "notes": "Taxi"}, {"date": "2026-12-16", "via": "cash"}]


def test_bulk_entry_saves_all_or_nothing(desk):
    n = Document.objects.filter(book=desk.book, kind="expense").count()
    bad = [*ROWS, {"date": "2026-12-17", "acc": "", "amt": "50", "via": "cash"}, {"date": "2026-04-02", "acc": "office", "amt": "50", "via": "cash"}]
    d = desk.post("bulk-entry", {"do": "draw", "rows": bad})
    assert [bool(r["bad"]) for r in d["rows"]] == [False, False, False, True, True] and "locked" in d["rows"][4]["bad"] and d["total"] == "2,120.00"
    said = desk.post("bulk-entry", {"do": "save", "rows": bad}, 400)["detail"]
    assert "Line 4: the expense account is missing" in said and "Line 5: Purchases is locked" in said
    assert Document.objects.filter(book=desk.book, kind="expense").count() == n
    assert desk.post("bulk-entry", {"do": "save", "rows": ROWS})["toast"] == "2 expenses saved"
    b = books(desk)
    a, t = Document.objects.filter(book=b.book, kind="expense").order_by("-id")[:2][::-1]
    assert of(b, a.key) == {b.acc("office").name: D(840), b.acc("cash").name: D(-840)}
    assert of(b, t.key) == {b.acc("travel").name: D(1000), "Input CGST": D(90), "Input SGST": D(90), b.acc("bank").name: D(-1180)}
    checks(b)


def test_paste_from_excel(desk):
    b = books(desk)
    office, travel = b.acc("office").name, b.acc("travel").name
    got = desk.post("bulk-entry", {"do": "paste", "text": f"15-12-2026\t{office}\t1,840.50\tFiles and pens\r\n16/12/26\t{travel.upper()}\t320\tAuto\n17-12-2026\tPost office\t150\tCourier"})
    assert [(r["date"], r["acc"], r["amt"], r["via"]) for r in got["rows"]] == [("2026-12-15", "office", "1840.5", "cash"), ("2026-12-16", "travel", "320", "cash"), ("2026-12-17", "", "150", "cash")]
    assert got["rows"][0]["notes"] == "Files and pens" and "not found: Post office" in got["rows"][2]["notes"] and "In 1" in got["toast"]
    v = party(b, "Chennai")
    got = desk.post("bulk-entry", {"do": "paste", "text": f"Amount\tDate\tTax\tVendor\tExpense Account\tPaid Through\tNarration\n500\t15 Dec 2026\tGST18\t{v.name}\t{office}\t{b.acc('bank').name}\tx"})
    assert got["rows"] == [{"date": "2026-12-15", "acc": "office", "amt": "500", "gst": "18", "via": "bank", "party": v.key, "notes": "x"}]


def test_bank_lines_in_one_table(desk):
    got = desk.get("bulk-entry/bank")
    assert got["cols"][4:] == ["Account", "Party", "Tax", "Narration"] and len(got["rows"]) == BankLine.objects.filter(book=desk.book, account__key="bank", state="un").count()
    out = [r for r in got["rows"] if not r["in"]][:2]
    into = next(r for r in got["rows"] if r["in"])
    rows = [{"key": out[0]["key"], "acc": "office", "notes": "Booked in the table"}, {"key": out[1]["key"]}, {"key": into["key"], "acc": "intinc"}]
    assert desk.post("bulk-entry/bank", {"rows": [*rows, {"key": out[1]["key"], "acc": "ap"}]}, 400)["detail"].startswith("Line 4: ")
    assert BankLine.objects.get(book=desk.book, key=out[0]["key"]).state == "un"
    assert desk.post("bulk-entry/bank", {"rows": rows})["toast"] == "2 bank lines booked"
    b = books(desk)
    l = BankLine.objects.get(book=b.book, key=out[0]["key"])
    assert l.state == "Categorized" and of(b, l.matches.get().document.key) == {b.acc("office").name: -l.amount, b.acc("bank").name: l.amount}
    checks(b)


def test_currency_adjustment_and_its_turn_back(desk):
    b = books(desk)
    foreign = [d for d in Document.objects.filter(book=b.book, kind__in=("invoice", "bill")).exclude(currency="INR") if balance(d) > 0]
    if not foreign:  # nothing of the demo is open at the end: an invoice is made
        p = next(p for p in b.parties.values() if p.currency == "USD" and p.kind == "c")
        desk.form("invoices", f"party={p.key}", **{"Invoice Date": "2026-12-20", "Exchange Rate": "84"}).line(0, item="CH").line(0, qty="1").line(0, rate="1000")
        desk.save("Save and Send", ok=["Credit limit", "Not enough stock"])
        b = books(desk)
        foreign = [d for d in Document.objects.filter(book=b.book, kind="invoice").exclude(currency="INR") if balance(d) > 0]
    d = foreign[0]
    assert desk.get("fx")["rows"][0]["v"][1] == d.number
    w = desk.post("fx", {})["win"]
    assert [f["l"] for f in w["fields"]] == ["Currency", "Date of Adjustment", "Exchange Rate", "Notes"] and w["yes"] == "Continue"
    v, gain = {"c": d.currency, "d": "2026-12-30", "r": str(d.fx + 2), "n": "Month end"}, sum((balance(x) * (d.fx + 2 - x.fx) * (1 if x.kind == "invoice" else -1) for x in foreign if x.currency == d.currency), D(0))
    ask = desk.post("fx", {"v": v})["ask"]
    assert d.number in ask["text"] and ask["code"] == "fx"
    ar = ledger.balance(b, "ar", dt.date(2026, 12, 30))
    desk.post("fx", {"v": v, "ok": ["fx"]})
    b = books(desk)
    checks(b)
    assert ledger.balance(b, "ar", dt.date(2026, 12, 30)) - ar == gain.quantize(D("0.01")) and ledger.balance(b, "ar", END) == ledger.balance(Books(desk.book), "ar", END)
    made, back = Document.objects.filter(book=b.book, kind="journal").order_by("id")[Document.objects.filter(book=b.book, kind="journal").count() - 2:]
    assert made.date == dt.date(2026, 12, 30) and back.date == END and "already" in desk.post("fx", {"v": v}, 400)["detail"]
    desk.act("journals", back.key, "Void", {"r": "Wrong rate"})
    b = books(desk)
    assert b.document(made.key).status == b.document(back.key).status == "Void"
    checks(b)
    assert desk.post("fx", {"v": {**v, "r": str(d.fx)}}, 400) if len(foreign) == 1 else True


def lock(desk, do, part="Sales", v=None, status=200, **x):
    return desk.post("locking", {"do": do, "part": part, "v": v, **x}, status)


def test_locking_and_unlocking(desk, people):  # noqa: F811
    PeriodLock.objects.filter(book=desk.book).delete()
    boss, low = Desk(people["manager"], desk.book), Desk(people["article"], desk.book)
    assert [p["name"] for p in desk.get("locking")["parts"]] == ["Sales", "Purchases", "Banking", "Accounts"]
    assert lock(boss, "Lock")["win"]["title"] == "Lock - Sales"
    v = {"d": "2026-11-30", "r": "GSTR-3B filed"}
    assert "Only Partner and Manager" in lock(low, "Lock", v=v, status=403)["detail"]
    assert "reason" in lock(boss, "Lock", v={"d": "2026-11-30"}, status=400)["detail"]
    got = lock(boss, "Lock", v=v, ok=["drafts"])
    assert got == {"toast": "Locked"}
    f = desk.form("invoices", "party=c1", **{"Invoice Date": "2026-11-15"}).line(0, item="IN").line(0, qty="1")
    assert "locked up to 30-Nov-2026" in f.save("Save and Send", 400, ok=["Credit limit"])["detail"]
    assert "Only the Partner" in lock(boss, "Unlock", v={"r": "x"}, status=403)["detail"]
    assert "Only the Partner" in lock(boss, "Edit", v={"d": "2026-10-31", "r": "x"}, status=403)["detail"]
    lock(desk, "Unlock Partially", v={"f": "2026-11-10", "t": "2026-11-20", "r": "One bill is missing"})
    assert desk.get("locking")["parts"][0]["lock"]["open"] == "Open from 10-Nov-2026 to 20-Nov-2026"
    f.save("Save and Send", ok=["Credit limit", "Not enough stock"])
    lock(desk, "Disable Partial Unlock")
    f = desk.form("invoices", "party=c1", **{"Invoice Date": "2026-11-15"}).line(0, item="IN").line(0, qty="1")
    f.save("Save and Send", 400, ok=["Credit limit"])
    lock(desk, "Unlock", v={"r": "The client sent more bills"})
    f.save("Save and Send", ok=["Credit limit", "Not enough stock"])
    said = list(BookEvent.objects.filter(book=desk.book, action__in=("lock", "unlock")).order_by("id").values_list("action", "why", "exception"))
    assert said == [("lock", "GSTR-3B filed", False), ("unlock", "One bill is missing", True), ("lock", "", False), ("unlock", "The client sent more bills", True)]
    b = books(desk)
    assert any("Sales unlocked" in t and go == "locking" for t, go in home.notes(b, Access(people["partner"], b.book)))
    assert not any(go == "locking" for t, go in home.notes(b, Access(people["manager"], b.book)))


def test_all_parts_at_once_and_negative_stock(desk):
    PeriodLock.objects.filter(book=desk.book).delete()
    lock(desk, "switch")
    got = desk.get("locking")
    assert got["all"] and [p["name"] for p in got["parts"]] == ["All Transactions"]
    b = books(desk)
    item = next(i for i in b.items.values() if i.track)
    have = item.moves.values_list("qty", flat=True)
    f = desk.form("invoices", "party=c1", **{"Invoice Date": "2026-12-31"}).line(0, item=item.key).line(0, qty=str(sum(have) + 5))
    f.save("Save and Send", ok=["Credit limit", "Not enough stock"])
    v = {"d": "2026-12-31", "r": "Year half"}
    assert "Stock is negative" in lock(desk, "Lock", "All Transactions", v, 400, ok=["drafts"])["detail"]
    lock(desk, "negative")
    lock(desk, "Lock", "All Transactions", v, ok=["drafts"])
    assert PeriodLock.objects.filter(book=desk.book, date=END).count() == 4 and desk.get("locking")["parts"][0]["lock"]["date"] == "31-Dec-2026"
    assert "after today" in lock(desk, "Lock", "All Transactions", {"d": "2027-01-31", "r": "x"}, 400)["detail"]


def test_one_press_opens_a_window_and_then_saves_once(desk):
    """The browser keeps one token from the click to the end, through the window and the question."""
    PeriodLock.objects.filter(book=desk.book).delete()
    x = {"token": "press-1"}
    assert lock(desk, "Lock", **x)["win"]
    v = {"d": "2026-11-30", "r": "Filed"}
    assert lock(desk, "Lock", v=v, ok=["drafts"], **x) == lock(desk, "Lock", v=v, ok=["drafts"], **x) == {"toast": "Locked"}
    assert BookEvent.objects.filter(book=desk.book, action="lock").count() == 1
