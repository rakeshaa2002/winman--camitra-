"""Import from Tally (brief, K3): masters and day book as XML, the lists as Excel, both trial balances, undo, what is refused."""
import datetime as dt
import io
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from apps.accounting import ledger
from apps.accounting.books import Books
from apps.accounting.models import Account, Book, Document, Entry, Item, Party
from apps.accounting.spec import spec
from tests.test_accounting_setup import api, gstin, make, office  # noqa: F401

pytestmark = pytest.mark.django_db


def tag(name, **x):
    return "".join(f"<{k.replace('_', '.')}>{v}</{k.replace('_', '.')}>" for k, v in x.items()) if not name else f"<{name}>{tag('', **x)}</{name}>"


def ledger_(name, parent, opening=0, more="", **x):
    return f'<TALLYMESSAGE xmlns:UDF="TallyUDF"><LEDGER NAME="{name}" RESERVEDNAME=""><NAME.LIST TYPE="String"><NAME>{name}</NAME></NAME.LIST><PARENT>{parent}</PARENT><OPENINGBALANCE>{-D(str(opening)):.2f}</OPENINGBALANCE>{tag("", **x)}{more}</LEDGER></TALLYMESSAGE>'


def bill(name, on, amt):
    return f"<BILLALLOCATIONS.LIST><NAME>{name}</NAME><BILLDATE>{on}</BILLDATE><OPENINGBALANCE>{-D(str(amt)):.2f}</OPENINGBALANCE></BILLALLOCATIONS.LIST>"


def row(name, amt, bills=(), cc=()):
    """amt: plus is debit, as everywhere in our code."""
    return (f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{name}</LEDGERNAME><ISDEEMEDPOSITIVE>{'Yes' if D(str(amt)) > 0 else 'No'}</ISDEEMEDPOSITIVE><AMOUNT>{-D(str(amt)):.2f}</AMOUNT>"
            + "".join(f"<BILLALLOCATIONS.LIST><NAME>{n}</NAME><BILLTYPE>{t}</BILLTYPE><AMOUNT>{-D(str(x)):.2f}</AMOUNT></BILLALLOCATIONS.LIST>" for n, t, x in bills)
            + "".join(f"<CATEGORYALLOCATIONS.LIST><CATEGORY>Primary Cost Category</CATEGORY><COSTCENTREALLOCATIONS.LIST><NAME>{n}</NAME><AMOUNT>{-D(str(x)):.2f}</AMOUNT></COSTCENTREALLOCATIONS.LIST></CATEGORYALLOCATIONS.LIST>" for n, x in cc) + "</ALLLEDGERENTRIES.LIST>")


def goods(item, qty, rate, amt, led):
    return (f"<ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>{item}</STOCKITEMNAME><RATE>{rate}/Nos</RATE><AMOUNT>{-D(str(amt)):.2f}</AMOUNT><ACTUALQTY> {qty} Nos</ACTUALQTY><BILLEDQTY> {qty} Nos</BILLEDQTY>"
            f"<ACCOUNTINGALLOCATIONS.LIST><LEDGERNAME>{led}</LEDGERNAME><AMOUNT>{-D(str(amt)):.2f}</AMOUNT></ACCOUNTINGALLOCATIONS.LIST></ALLINVENTORYENTRIES.LIST>")


def voucher(type_, no, on, party, *rows, **x):
    return f'<TALLYMESSAGE xmlns:UDF="TallyUDF"><VOUCHER VCHTYPE="{type_}" ACTION="Create"><DATE>{on}</DATE><VOUCHERTYPENAME>{type_}</VOUCHERTYPENAME><VOUCHERNUMBER>{no}</VOUCHERNUMBER><PARTYLEDGERNAME>{party}</PARTYLEDGERNAME>{tag("", **x)}{"".join(rows)}</VOUCHER></TALLYMESSAGE>'


def xml(*parts, code="utf-16"):
    return ("<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA><REQUESTDATA>" + "".join(parts) + "</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>").encode(code)


MASTERS = xml(
    '<TALLYMESSAGE><GROUP NAME="Bangalore Debtors"><PARENT>Sundry Debtors</PARENT></GROUP></TALLYMESSAGE>',
    '<TALLYMESSAGE><VOUCHERTYPE NAME="GST Sales"><PARENT>Sales</PARENT></VOUCHERTYPE></TALLYMESSAGE>',
    '<TALLYMESSAGE><COSTCENTRE NAME="Showroom"><PARENT>&#4; Primary</PARENT></COSTCENTRE></TALLYMESSAGE>',
    '<TALLYMESSAGE><GODOWN NAME="Main Location"><PARENT/></GODOWN></TALLYMESSAGE>',
    '<TALLYMESSAGE><STOCKITEM NAME="Steel Rack"><PARENT/><BASEUNITS>Nos</BASEUNITS><OPENINGBALANCE> 10 Nos</OPENINGBALANCE><OPENINGRATE>1000.00/Nos</OPENINGRATE><OPENINGVALUE>-10000.00</OPENINGVALUE><HSNDETAILS.LIST><HSNCODE>9403</HSNCODE></HSNDETAILS.LIST>'
    "<GSTDETAILS.LIST><STATEWISEDETAILS.LIST><RATEDETAILS.LIST><GSTRATEDUTYHEAD>Integrated Tax</GSTRATEDUTYHEAD><GSTRATE> 18</GSTRATE></RATEDETAILS.LIST></STATEWISEDETAILS.LIST></GSTDETAILS.LIST></STOCKITEM></TALLYMESSAGE>",
    ledger_("Cash", "Cash-in-Hand", 20000), ledger_("Deccan Bank CA", "Bank Accounts", 100000), ledger_("Partner Capital", "Capital Account", -131800), ledger_("Profit &amp; Loss A/c", "&#4; Primary", -5000),
    ledger_("Hills Hotel", "Bangalore Debtors", 11800, bill("OLD-1", "20260310", 11800), PARTYGSTIN=gstin(pan="AAACH1234Q"), LEDSTATENAME="Karnataka", ADDRESS_LIST="<ADDRESS>12 Hill Road</ADDRESS><ADDRESS>Bengaluru</ADDRESS>"),
    ledger_("Sea Stores", "Bangalore Debtors", 0, LEDSTATENAME="Kerala"), ledger_("Early Payer", "Sundry Debtors", -2000),
    ledger_("Timber Mart", "Sundry Creditors", -3000, bill("T-9", "20260312", -3000), LEDSTATENAME="Karnataka"),
    ledger_("Sales Account", "Sales Accounts"), ledger_("Purchase Account", "Purchase Accounts"), ledger_("CGST", "Duties &amp; Taxes"), ledger_("SGST", "Duties &amp; Taxes"), ledger_("Output IGST", "Duties &amp; Taxes"),
    ledger_("Rounding Off", "Indirect Expenses"), ledger_("Office Rent", "Indirect Expenses"), ledger_("Freight Outward", "Indirect Incomes"), ledger_("Loan from Ravi", "Unsecured Loans"), ledger_("TDS Receivable", "Current Assets"), ledger_("Bank Charges", "Indirect Expenses"), ledger_("Staff Tea", "Indirect Expenses"))

DAYBOOK = xml(
    voucher("GST Sales", "S-1", "20260410", "Hills Hotel", goods("Steel Rack", 3, "1500.00", -4500, "Sales Account"), row("Hills Hotel", 5900, [("S-1", "New Ref", 5900)]), row("Freight Outward", -500), row("CGST", -450), row("SGST", -450), PLACEOFSUPPLY="Karnataka"),
    voucher("GST Sales", "S-2", "20260412", "Sea Stores", goods("Steel Rack", 1, "1499.99", "-1499.99", "Sales Account"), row("Sea Stores", 1770), row("Output IGST", -270), row("Rounding Off", "-0.01"), PLACEOFSUPPLY="Kerala"),
    voucher("Sales", "S-3", "20260413", "Cash", goods("Steel Rack", 1, "1000.00", -1000, "Sales Account"), row("Cash", 1180), row("CGST", -90), row("SGST", -90)),
    voucher("Purchase", "P-1", "20260405", "Timber Mart", goods("Steel Rack", 20, "900.00", 18000, "Purchase Account"), row("Timber Mart", -21240, [("TM-77", "New Ref", -21240)]), row("CGST", 1620), row("SGST", 1620), REFERENCE="TM-77"),
    voucher("Receipt", "R-1", "20260420", "Hills Hotel", row("Deccan Bank CA", 15700), row("Bank Charges", 100), row("TDS Receivable", 1000), row("Hills Hotel", -16800, [("OLD-1", "Agst Ref", -11800), ("S-1", "Agst Ref", -5000)]), NARRATION="NEFT"),
    voucher("Payment", "PY-1", "20260421", "Timber Mart", row("Timber Mart", 10000, [("TM-77", "Agst Ref", 10000)]), row("Deccan Bank CA", -10000)),
    voucher("Payment", "PY-2", "20260422", "Cash", row("Office Rent", 6000, cc=[("Showroom", 6000)]), row("Staff Tea", 200), row("Cash", -6200)),
    voucher("Contra", "C-1", "20260423", "Cash", row("Deccan Bank CA", 5000), row("Cash", -5000)),
    voucher("Receipt", "R-2", "20260424", "Loan from Ravi", row("Deccan Bank CA", 50000), row("Loan from Ravi", -50000)),
    voucher("Journal", "J-1", "20260425", "", row("Office Rent", 1000), row("Timber Mart", -1000)),
    voucher("Credit Note", "CN-1", "20260426", "Hills Hotel", goods("Steel Rack", 1, "1500.00", 1500, "Sales Account"), row("Hills Hotel", -1770, [("S-1", "Agst Ref", -900)]), row("CGST", 135), row("SGST", 135)),
    voucher("Debit Note", "DN-1", "20260427", "Timber Mart", goods("Steel Rack", 2, "900.00", -1800, "Purchase Account"), row("Timber Mart", 2124), row("CGST", -162), row("SGST", -162)),
    voucher("Sales", "S-4", "20260428", "Sea Stores", row("Sea Stores", 1100), row("Sales Account", -1000), row("Output IGST", -100)),  # 10% is no rate: a journal, to check
    voucher("Sales", "S-5", "20260429", "Sea Stores", row("Sea Stores", 999), row("Sales Account", -999), ISCANCELLED="Yes"),
    voucher("Sales Order", "SO-1", "20260429", "Sea Stores", row("Sea Stores", 999), row("Sales Account", -999)),
    voucher("Journal", "J-2", "20260430", "", row("Office Rent", 1000), row("Timber Mart", -999)))


class Seat:
    def __init__(self, office, who="partner"):
        self.api, self.office, self.at = api(office[who]), office, f"/api/accounting/{office['client'].pk}/tally"

    @property
    def b(self):
        return Books(Book.objects.get(client=self.office["client"]))

    def add(self, *files, status=200):
        r = self.api.post(self.at, {"do": "add", "file": [SimpleUploadedFile(n, d) for n, d in files]}, format="multipart")
        assert r.status_code == status, r.content[:500]
        return r.json()

    def post(self, status=200, **x):
        r = self.api.post(self.at, x, format="json")
        assert r.status_code == status, r.content[:500]
        return r.json()


@pytest.fixture
def seat(office):  # noqa: F811
    make(office, modules=[m[0] for m in spec("modules")])
    return Seat(office)


def told(p):
    return "\n".join(str(r) for r in p["rows"] if r["state"] != "ok") + "\n" + "\n".join(str(r) for r in p["compare"] if r["gap"])


def test_masters_and_day_book(seat):
    f = seat.add(("Master.xml", MASTERS), ("DayBook.xml", DAYBOOK))["files"]
    assert f[0][1] == "XML: 20 ledgers, 1 stock item, 1 cost centre" and f[1][1] == "XML: 16 vouchers"
    m = seat.post(do="ledgers")
    to = {x["key"]: x["v"] for x in m["maps"]}
    assert m["parties"] == [3, 1] and "Hills Hotel" not in to
    assert (to["Cash"], to["Deccan Bank CA"], to["Profit & Loss A/c"], to["CGST"], to["Output IGST"], to["Rounding Off"], to["Loan from Ravi"]) == ("cash", "new:Bank", "re", "tax:c", "oigst", "roundoff", "new:Long Term Liability")
    p = seat.post(do="check", maps={})
    assert p["equal"], told(p)
    assert dict((s[0], s[1:]) for s in p["sums"])["Vouchers"] == [16, 12, 1, 2, 1], told(p)
    assert not Document.objects.filter(book=seat.b.book).exists() and not Party.objects.filter(book=seat.b.book).exists(), "the check saves nothing"
    a = seat.post(do="take")
    assert a["equal"] and "batch" in a
    b = seat.b
    docs = {d.number: d for d in Document.objects.filter(book=b.book) if d.number}
    assert {k: docs[k].kind for k in ("S-1", "S-2", "S-3", "TM-77", "PY-1", "PY-2", "CN-1", "DN-1", "S-4", "J-1", "R-2")} == {"S-1": "invoice", "S-2": "invoice", "S-3": "receipt", "TM-77": "bill", "PY-1": "payment", "PY-2": "expense", "CN-1": "creditnote", "DN-1": "vendorcredit", "S-4": "journal", "J-1": "journal", "R-2": "journal"}
    s1 = docs["S-1"]
    assert (s1.total, s1.cgst, s1.pos, s1.inter, s1.lines.count()) == (5900, 450, "29", False, 2) and s1.party.gstin == gstin(pan="AAACH1234Q") and s1.party.data["addr"] == "12 Hill Road, Bengaluru"
    assert docs["S-2"].inter and docs["S-2"].igst == 270 and docs["S-2"].total == 1770
    assert docs["OLD-1"].used == 11800 and s1.used == 5000 + 900 and docs["TM-77"].used == 10000
    assert docs["S-4"].data["vt"] == "Sales" and Item.objects.get(book=b.book).open_qty == 10
    on = ledger.balances(b, dt.date(2026, 4, 30))
    assert on["cash"] == 20000 + 1180 - 6200 - 5000 and on["cogs"] + on["stock"] == 10000 + 18000 - 1800 and on["roundoff"] == D("-0.01")
    assert b.setting("cost_centres") == ["Showroom"] and b.setting("godowns")
    assert not sum(l.debit - l.credit for e in Entry.objects.filter(book=b.book, live=True).prefetch_related("lines") for l in e.lines.all())
    assert seat.api.get(seat.at, {"batch": a["batch"]}).json()["compare"] == a["compare"]

    seat.add(("Master.xml", MASTERS), ("DayBook.xml", DAYBOOK))  # the same files again: nothing comes twice
    p = seat.post(do="check", maps={})
    n = dict((s[0], s[1:]) for s in p["sums"])["Vouchers"]
    assert n[1:3] == [0, 0] and p["equal"], told(p)

    url = seat.at.replace("/tally", "/import")
    q = seat.api.post(url, {"do": "undo", "id": a["batch"]}, format="json").json()
    r = seat.api.post(url, {"do": "undo", "id": a["batch"], "ok": [q["ask"]["code"]]}, format="json")
    assert r.status_code == 200, r.content[:400]
    b = seat.b
    assert not {k: v for k, v in ledger.balances(b, dt.date(2026, 4, 30)).items() if v}
    assert not Party.objects.filter(book=b.book, active=True).exists() and not b.setting("cost_centres")
    assert seat.post(do="check", maps={})["equal"]
    assert seat.post(do="take")["equal"]


def excel(title, *rows):
    wb = Workbook()
    for r in [["Tunga Traders"], [title], *rows]:
        wb.active.append(list(r))
    f = io.BytesIO()
    wb.save(f)
    return f.getvalue()


def test_the_lists_of_tally_as_excel(seat):
    tb = excel("Trial Balance 1-Apr-2025 to 31-Mar-2026", ["Particulars", "Debit", "Credit"], ["Capital Account"], ["Partner Capital", None, 131800], ["Current Assets"], ["Cash-in-Hand"], ["Cash", 120000], ["Sundry Debtors"], ["Hills Hotel", 11800], ["Grand Total", 131800, 131800])
    bills = excel("Bills Receivable as on 31-Mar-2026", ["Date", "Ref. No.", "Party's Name", "Pending Amount", "Due on"], [dt.date(2026, 3, 10), "OLD-1", "Hills Hotel", 11800, dt.date(2026, 4, 9)], [None, None, "Total", 11800])
    day = excel("Day Book 1-Apr-2026 to 30-Apr-2026", ["Date", "Particulars", None, "Vch Type", "Vch No.", "Debit Amount", "Credit Amount"], [dt.date(2026, 4, 10), "Hills Hotel", None, "Sales", "S-1", 1180, None], [None, "Sales Account", "1000.00 Cr"], [None, "Output CGST", "90.00 Cr"], [None, "Output SGST", "90.00 Cr"], [None, "Chairs for the lobby"],
                [dt.date(2026, 4, 12), "Cash", None, "Receipt", "R-1", 5000, None], [None, "Hills Hotel", "5000.00 Cr"])
    f = seat.add(("tb.xlsx", tb), ("bills.xlsx", bills), ("day.xlsx", day))["files"]
    assert [x[1] for x in f] == ["Excel: Trial Balance, 3 ledgers, 31-Mar-2026", "Excel: Bills Outstanding, 1 receivable", "Excel: Day Book, 2 vouchers"]
    p = seat.post(do="check", maps={})
    assert p["equal"], told(p)
    assert all(s[5] == 0 for s in p["sums"]), told(p)
    seat.post(do="take")
    b = seat.b
    inv = Document.objects.get(book=b.book, kind="invoice")
    assert inv.total == 1180 and inv.data["notes"] == "Chairs for the lobby" and Document.objects.get(book=b.book, kind="opinv").number == "OLD-1"
    assert ledger.balances(b, dt.date(2026, 4, 30))["cash"] == 125000


def test_a_later_trial_balance_is_compared(seat):
    day = xml(voucher("Journal", "1", "20260410", "", row("Office Rent", 1000), row("Cash", -1000)))
    tb = excel("Trial Balance 1-Apr-2026 to 30-Apr-2026", ["Particulars", "Debit", "Credit"], ["Cash", None, 1000], ["Office Rent", 1100])
    seat.add(("Master.xml", xml(ledger_("Cash", "Cash-in-Hand"), ledger_("Office Rent", "Indirect Expenses"))), ("d.xml", day), ("tb.xlsx", tb))
    p = seat.post(do="check", maps={})
    assert [(r["t"], r["gap"]) for r in p["compare"] if r["gap"]] == [("Office Rent", "-100.00")]
    assert seat.post(do="take")["ask"]["title"] == "The two trial balances are not equal"
    assert seat.post(do="take", ok=["gap"])["batch"]


def test_what_is_not_taken(seat, office):  # noqa: F811
    assert "not an export of Tally" in seat.add(("a.xml", b'<!DOCTYPE x [<!ENTITY a "b">]><ENVELOPE/>'), status=400)["detail"]
    assert "no ledgers" in seat.add(("a.xml", b"<ENVELOPE></ENVELOPE>"), status=400)["detail"]
    assert "not recognised" in seat.add(("a.xlsx", excel("x", ["a", "b"], ["c", "d"])), status=400)["detail"]
    flat = excel("Day Book", ["Date", "Particulars", "Vch Type", "Vch No.", "Debit", "Credit"], [dt.date(2026, 4, 10), "Hills", "Sales", "1", 1180, None])
    assert "Alt+F1" in seat.add(("a.xlsx", flat), status=400)["detail"]
    low = Seat(office, "preparer")
    assert low.add(("Master.xml", MASTERS), status=403)
    seat.add(("Master.xml", MASTERS))
    assert seat.post(do="drop", n=0)["files"] == []
    assert seat.post(do="check", status=400)["detail"] == "Choose the files first"


def test_old_vouchers_and_chosen_accounts(seat):
    seat.add(("m.xml", xml(ledger_("Cash", "Cash-in-Hand"), ledger_("Shop Lights", "Indirect Expenses"))), ("d.xml", xml(voucher("Payment", "1", "20260310", "Cash", row("Shop Lights", 10), row("Cash", -10)), voucher("Payment", "2", "20260410", "Cash", row("Shop Lights", 10), row("Cash", -10)))))
    p = seat.post(do="check", maps={"Shop Lights": "elec"})
    assert [r["why"] for r in p["rows"] if r["state"] == "bad"] == ["Is from before the books start (01-Apr-2026)"] and p["equal"]
    seat.post(do="take")
    assert ledger.balances(seat.b, dt.date(2026, 4, 30))["elec"] == 10 and not Account.objects.filter(book=seat.b.book, name="Shop Lights").exists()


def test_gst_in_the_file_but_no_gstin_in_the_books(seat):
    book = seat.b.book
    book.org = {**book.org, "gstin": ""}
    book.save()
    seat.add(("Master.xml", MASTERS), ("DayBook.xml", DAYBOOK))
    assert any("no GSTIN" in x for t, x in seat.post(do="ledgers")["notes"] if t == "bad")
