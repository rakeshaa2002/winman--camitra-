"""GST and TDS from the books (brief, Part I; steps 13, 14 and 16 of P9), and what goes to the GST and the TDS module."""
import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounting import connect, gstsend, ledger
from apps.accounting.books import Books
from apps.accounting.models import Book, Document
from apps.core.models import Client
from apps.gst.gstin import check_character
from apps.gst.models import GstRegistration
from apps.gst.registrations import register
from apps.imports.models import StagedImport
from apps.tds.models import TanRegistration, TdsChallan, TdsDeduction
from test_accounting_books import checks
from test_accounting_steps import Desk, desk, journal, people, step1_2, step3, step4_5, step6, step7, step8, step15, step17_18  # noqa: F401
import test_accounting_bank as bank

pytestmark = pytest.mark.django_db
DEC = "2026-12"
START, END = dt.date(2026, 4, 1), dt.date(2026, 12, 31)


def press(desk, page, do, m=DEC, v=None, status=200, **x):  # noqa: F811
    return desk.post(page, {"do": do, "m": m, "v": v, **x}, status)


def now(desk):  # noqa: F811
    return Books(Book.objects.get(pk=desk.book.pk))


def last_journal(desk, **data):  # noqa: F811
    return Document.objects.filter(book=desk.book, kind="journal", **data).latest("id")


def test_steps_1_to_16(desk):  # noqa: F811
    """The whole list in its order; the figures of step 16 hold only when every step before did what it should."""
    step1_2(desk, desk.book)
    for step in (step3, step4_5, step6, step7, step8):
        step(desk, desk.book, now(desk))
    bank.steps_9_to_12(desk)
    # 13
    page = desk.get(f"gst?m={DEC}")
    assert page["total"] == "₹49,789.00" and not page["set"]
    got = press(desk, "gst", "setoff")
    assert got["ask"]["ask"] == "sure" and "49,789.00" in got["ask"]["text"] and "31-Dec-2026" in got["ask"]["text"]
    assert press(desk, "gst", "setoff", ok=["setoff"])["toast"].startswith("Saved")
    j = last_journal(desk, data__gstset=DEC)
    assert j.date == END and journal(now(desk), j.key) == {
        "Output CGST": "47286.00", "Output SGST": "47286.00", "Output IGST": "22050.00", "RCM CGST Payable": "4950.00", "RCM SGST Payable": "4950.00",
        "Input CGST": "-31072.50", "Input SGST": "-45660.50", "GST Payable": "-49789.00"}
    page = desk.get(f"gst?m={DEC}")
    assert page["set"] and page["pay"] and page["total"] == "₹49,789.00"
    assert "set off already" in press(desk, "gst", "setoff", status=400)["detail"]
    # 14
    assert desk.get(f"tds?m={DEC}")["chip"] == ["a", "Pay by 07-Jan-2027"]
    w = press(desk, "tds", "challan")["win"]
    assert w["fields"][0]["v"] == "₹7,500.00"
    press(desk, "tds", "challan", v={"d": "2026-12-31", "b": "bank", "c": "0510308 00042"})
    b = now(desk)
    assert not ledger.balances(b, END).get("tdspay") and journal(b, last_journal(desk, data__tdsfor=DEC).key) == {"TDS Payable": "7500.00", "Deccan Bank - Current 4471": "-7500.00"}
    assert desk.get(f"tds?m={DEC}")["chip"] == ["g", "Challan booked"]
    assert "No TDS" in press(desk, "tds", "challan", status=400)["detail"]
    # 15, 16
    step15(desk, desk.book, now(desk))
    b = now(desk)
    checks(b)
    pl = ledger.profit_and_loss(b, START, END)
    assert f"{pl['net']:.2f}" == "340337.00" and f"{ledger.balances(b, END)['stock']:.2f}" == "274390.00"
    time = "per=Custom&from=2026-04-01&to=2026-12-31"
    tb = desk.get(f"reports/tb?{time}")
    assert "75,83,092.00" in str(tb["rows"][-1])
    bs = str(desk.get(f"reports/bs?{time}")["rows"])
    assert bs.count("36,44,376.00") == 2
    step17_18(desk, desk.book, now(desk))


def test_gst_challan_with_interest(desk):  # noqa: F811
    assert "set-off entry first" in press(desk, "gst", "challan", status=400)["detail"]
    press(desk, "gst", "setoff", ok=["setoff"])
    due = Document.objects.get(book=desk.book, data__gstset=DEC).lines.get(account__key="gstpay").credit
    assert "after today" in press(desk, "gst", "challan", v={"d": "2027-01-20", "b": "bank"}, status=400)["detail"]
    assert "Choose the bank" in press(desk, "gst", "challan", v={"d": "2026-12-31", "b": "sales"}, status=400)["detail"]
    press(desk, "gst", "challan", v={"d": "2026-12-31", "b": "bank", "i": "150", "c": "26122900012345"})
    d = last_journal(desk, data__gstfor=DEC)
    assert journal(now(desk), d.key) == {"GST Payable": f"{due:.2f}", "Interest and Late Fee on GST and TDS": "150.00", "Deccan Bank - Current 4471": f"{-due - 150:.2f}"}
    after = {r[0]: r[1] for r in desk.get(f"gst?m={DEC}")["after"]}
    assert after["Challan: bank to GST Payable"] == "Done" and after["Interest and late fee"] == "₹150.00"
    assert "booked already" in press(desk, "gst", "challan", status=400)["detail"]
    checks(now(desk))


def test_the_month_list_and_a_month_that_is_set_off(desk):  # noqa: F811
    page = desk.get("gst")
    assert page["m"] == DEC and page["months"][0] == [DEC, "Dec 2026"] and page["months"][-1] == ["2026-04", "Apr 2026"]
    assert desk.get("gst?m=2026-11")["set"] and desk.get("gst?m=1999-01")["m"] == "2026-04" and desk.get("gst?m=2026-99")["m"] == DEC
    assert desk.get("tds?m=2026-11")["chip"][0] == "g"


def test_an_article_makes_the_entry_and_it_waits(desk, people):  # noqa: F811
    other = Desk(people["article"], desk.book)
    assert "approval" in press(other, "gst", "setoff", ok=["setoff"])["toast"]
    assert desk.get(f"gst?m={DEC}")["draft"] == "Pending Approval"
    assert "not approved" in press(desk, "gst", "challan", status=400)["detail"]
    assert "set off already" in press(desk, "gst", "setoff", ok=["setoff"], status=400)["detail"]


def test_a_demo_client_is_not_sent_to_gst(desk):  # noqa: F811
    got = press(desk, "gst", "send")
    assert "made up" in got["say"]["text"] and "Invoices to registered customers: 2" in got["say"]["text"]
    assert not StagedImport.objects.exists()


def real_numbers(book):
    """The demo books under made-up numbers that pass the check digit, as a client of the firm would have them."""
    fix = lambda g: g[:14] + check_character(g[:14])  # noqa: E731
    c = Client.objects.get(pk=book.client_id)
    c.pan = book.org["gstin"][2:12]
    c.save()
    book.org, book.demo = {**book.org, "gstin": fix(book.org["gstin"])}, ""
    book.save()
    for p in Books(book).parties.values():
        if p.gstin:
            p.gstin = fix(p.gstin)
            p.save()
    return register(c, book.org["gstin"], START, "REGULAR")


def test_sales_and_purchases_go_to_the_gst_module(desk, people):  # noqa: F811
    from apps.accounting import gstbooks
    from apps.gst.intake import service
    from apps.imports import staging  # noqa: F401
    real_numbers(desk.book)
    b = now(desk)
    doc, left = gstsend.sales(b, dt.date(2026, 12, 1))
    books = gstbooks.gstr1(b, dt.date(2026, 12, 1), END)
    assert not left
    b2b = sum(D(str(i["itm_det"]["txval"])) for c in doc["b2b"] for v in c["inv"] for i in v["itms"])
    assert b2b == books["4A"]["net"] + (books.get("6B") or {"net": 0})["net"]
    hsn = sum(D(str(r["txval"])) for t in doc["hsn"].values() for r in t)
    assert hsn == sum((v["net"] for k, v in books.items() if k in ("4A", "5", "6A", "6B", "6C", "7", "8")), D(0)) - sum((v["net"] for k, v in books.items() if k.startswith("9B")), D(0))
    got = press(desk, "gst", "send")
    assert got["ask"]["ask"] == "sure", got
    assert press(desk, "gst", "send", ok=["send"])["toast"].startswith("Sent")
    sent = desk.get(f"gst?m={DEC}")["sent"]
    assert len(sent) == 2 and all(x["to"].startswith("/gst/imports/") for x in sent)
    sales = StagedImport.objects.get(kind="GSTR1_JSON")
    assert sales.status == "parsed", sales.error
    assert {i.data["cells"].get("doc_no") for i in sales.items.all() if i.data["dest"] == "B2B"} == {v["inum"] for c in doc["b2b"] for v in c["inv"]}
    typed = StagedImport.objects.get(kind="BOOKS_TYPED")
    n = typed.items.count()
    assert n and not [r for r in service.payload(typed).get("rows", []) if r.get("problem")]
    press(desk, "gst", "send", ok=["send"])
    assert StagedImport.objects.filter(kind="BOOKS_TYPED").count() == 1 and typed.items.count() == n, "the same month again doubles no purchase"
    assert GstRegistration.objects.get().client_id == desk.book.client_id


def test_gstr3b_of_the_gst_module_against_the_books(desk):  # noqa: F811
    from apps.gst.registrations import open_return
    reg = real_numbers(desk.book)
    assert desk.get(f"gst?m={DEC}")["gaps"] is None
    open_return(reg, "GSTR3B", END)
    gaps = desk.get(f"gst?m={DEC}")["gaps"]
    assert gaps["off"] and any(r[0].startswith("3.1(a)") and r[3] == "0.00" and r[4] == r[2] for r in gaps["rows"])


def test_deductions_go_to_the_tds_module_once(desk):  # noqa: F811
    ask = press(desk, "tds", "send")["ask"]
    assert ask["ask"] == "sure"
    press(desk, "tds", "challan", v={"d": "2026-12-31", "b": "bank", "c": "0510308 00042"})
    page = desk.get(f"tds?m={DEC}")
    assert press(desk, "tds", "send", ok=["send"])["toast"].startswith("Sent")
    tan = TanRegistration.objects.get(client=desk.book.client)
    rows = TdsDeduction.objects.filter(ret__tan=tan)
    assert tan.demo and rows.count() == len(page["rows"]) and f"{sum(r.tax for r in rows):.2f}" == page["sum"][1].replace(",", "")
    c = TdsChallan.objects.get(tan=tan)
    assert (c.bsr, c.serial_no.lstrip("0")) == ("0510308", "42") and all(r.challan_id == c.pk for r in rows)
    assert "3" in desk.get(f"tds?m={DEC}")["sent"][0]["text"]
    press(desk, "tds", "send", ok=["send"])
    assert TdsDeduction.objects.filter(ret__tan=tan).count() == len(page["rows"]) and TdsChallan.objects.filter(tan=tan).count() == 1
    checks(now(desk))
    from apps.accounting import demo
    demo.remove(now(desk).book)
    assert not TanRegistration.objects.exists() and not Book.objects.exists()


def test_pay_by():
    assert connect.pay_by(dt.date(2027, 3, 1)) == dt.date(2027, 4, 30) and connect.pay_by(dt.date(2026, 12, 1)) == dt.date(2027, 1, 7)
