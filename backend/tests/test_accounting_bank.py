"""Banking: the reconciliation statement of P8, the steps 9 to 12, 17 and 20 of P9, the files a bank gives, rules, payouts, cheques."""
import datetime as dt
import io
from decimal import Decimal as D

import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.accounting import demo, out, recon, statement as st
from apps.accounting.books import Books, balance
from apps.accounting.models import AcFirm, BankLine, Document, Entry, ImportBatch
from test_accounting_books import checks
from test_accounting_steps import Desk, people  # noqa: F401
from test_accounting_steps import journal as texts

END = dt.date(2026, 12, 31)


@pytest.fixture
def desk(firm, people):  # noqa: F811
    return Desk(people["partner"], demo.load(firm, "kaveri"))


def journal(b, key):
    return {k: D(v) for k, v in texts(b, key).items()}


def books(desk):
    desk.book.refresh_from_db()
    return Books(desk.book)


def do(desk, name, keys=(), v=None, status=200, acc="bank", **x):
    return desk.post(f"bank/{acc}", {"do": name, "keys": list(keys), "v": v, **x}, status)


def lines(desk, **q):
    return desk.get("bank/bank?" + "&".join(f"{k}={v}" for k, v in {"part": "Uncategorized Transactions", **q}.items()))["lines"]


def key_of(desk, text):
    return next(l["key"] for l in lines(desk) if text in l["text"])


def made(desk, text):
    l = BankLine.objects.get(book=desk.book, text__contains=text)
    return journal(books(desk), l.matches.get().document.key)


def send(desk, data: bytes, name: str, acc="bank", **x):
    r = desk.api.post(f"{desk.base}bank/{acc}/statement", {"do": "read", "file": SimpleUploadedFile(name, data), **x}, format="multipart")
    return r.status_code, r.json()


def test_reconciliation_statement_before_anything_is_booked(desk):
    b = books(desk)
    s = recon.brs(b, b.acc("bank"), END)
    said = lambda k: [(r["text"], r["amt"]) for r in s[k]]  # noqa: E731
    assert s["books"] == D("405556.00") and s["bank"] == s["stated"] == D("664687.00") and s["maybe"] == 6
    assert [r["amt"] for r in s["given"]] == [D("152220.00")] and s["given"][0]["text"] == "Cheque 000231 to Chennai Steel Works, not presented"
    assert [r["amt"] for r in s["got"]] == [D("113994.00")] and s["got"][0]["text"] == "Cheque 000192 of Meena Retail, not cleared"
    assert sorted(x for _, x in said("plus")) == [D("1480.00"), D("9440.00"), D("225000.00")]
    assert sorted(x for _, x in said("minus")) == [D("295.00"), D("590.00"), D("4130.00"), D("10000.00")]


def test_steps_9_to_12_and_17(desk):
    f = desk.form("invoices", "party=c1")  # steps 1 and 2: the receipt that is not in the bank yet
    f.line(0, item="CH").line(0, qty="10").line(1, item="IN").line(1, qty="2")
    got = f.save("Save and Send", ok=["Credit limit", "Not enough stock"])
    f = desk.form("receipts", f"inv={got['key']}")
    f.type("al", None, "al:clear")
    s = f.got["s"]
    s["v"].update({"Amount Received": "77336", "Deposit To": "bank"})
    s["al"] = {got["key"]: {"amt": "77336", "tds": "72"}}
    f.save("Save as Paid")
    steps_9_to_12(desk)
    b = books(desk)
    # 17, and what is reconciled stays
    pos = BankLine.objects.get(book=b.book, text__contains="POS OFFICE").key
    after_reconciling(desk, b, pos)


def steps_9_to_12(desk):
    page = desk.get("bank/bank?part=Uncategorized Transactions")
    assert (page["nbest"], page["nrule"], page["n"]) == (6, 4, 13)
    # 9
    assert do(desk, "Match all best matches")["toast"] == "6 lines matched"
    assert do(desk, "Book all recognized")["toast"] == "4 lines booked"
    assert len(lines(desk)) == 3
    checks(books(desk))
    assert made(desk, "CHQ RETURN CHARGES") == {"Bank Fees and Charges": D("250"), "Input CGST": D("22.50"), "Input SGST": D("22.50"), "Deccan Bank - Current 4471": D("-295")}
    assert made(desk, "SERVICE CHARGES Q3") == {"Bank Fees and Charges": D("500"), "Input CGST": D("45"), "Input SGST": D("45"), "Deccan Bank - Current 4471": D("-590")}
    assert made(desk, "ATM CASH") == {"Petty Cash": D("10000"), "Deccan Bank - Current 4471": D("-10000")}
    assert made(desk, "FD INTEREST") == {"Interest Income": D("-1480"), "Deccan Bank - Current 4471": D("1480")}
    # 10
    pos = key_of(desk, "POS OFFICE")
    form = desk.get(f"bank/bank/line/{pos}")["form"]
    form["v"].update(acc="office", gst="18")
    form = desk.post(f"bank/bank/line/{pos}", {"v": form["v"]})
    assert any("3,500.00" in (x.get("help") or "") for x in form["fields"])
    do(desk, "Save", [pos], form["v"])
    assert made(desk, "POS OFFICE") == {"Office Supplies": D("3500"), "Input CGST": D("315"), "Input SGST": D("315"), "Deccan Bank - Current 4471": D("-4130")}
    # 11
    upi = key_of(desk, "UPI CR ASHOK")
    do(desk, "Save", [upi], {"cat": "Suspense", "text": "UPI CR ASHOK K", "question": "From whom is this money?"})
    assert made(desk, "UPI CR ASHOK")["Suspense Account"] == D("-9440")
    hills = key_of(desk, "HILLS AND VALLEY")
    form = desk.get(f"bank/bank/line/{hills}")["form"]
    assert form["v"]["cat"] == "Customer Payment" and form["v"]["party"] == "c1"
    do(desk, "Save", [hills], form["v"])
    b = books(desk)
    assert balance(Document.objects.get(book=b.book, kind="invoice", number="KI/26-27/019")) == D("105400.00")
    assert lines(desk) == []
    checks(b)
    # 12
    s = desk.get("bank/bank/reconcile")
    assert s["start"] == "2026-12-01" and s["close"] == "664687" and s["ok"] and s["diff"] == "0.00", s["diff"]
    assert "Reconciled" == desk.post("bank/bank/reconcile", {"do": "Reconcile", "v": {"to": "2026-12-31", "close": "664687", "ticks": s["ticks"]}})["toast"]
    from apps.accounting.banking import in_books
    assert in_books(books(desk), b.acc("bank")) == D("703797.00")
    assert desk.get("bank/bank/reconcile")["start"] == "2027-01-01"  # right after, nothing to do yet and no error
    now = recon.brs(books(desk), b.acc("bank"), END)
    assert now["bank"] == D("664687.00") and len(now["given"]) == 1 and len(now["got"]) == 2


def after_reconciling(desk, b, pos):
    key = BankLine.objects.get(book=b.book, key=pos).matches.get().document.key
    assert "matched" in desk.act("expenses", key, "Edit", status=400)["detail"]
    assert "reconciled" in do(desk, "Uncategorize", [pos], status=400)["detail"]
    h = desk.get("bank/bank/history")["rows"]
    assert h[0]["undo"] and not h[1]["undo"]
    assert len(desk.get(f"bank/bank/history?one={h[0]['id']}")["rows"]) > 10
    assert desk.post("bank/bank/history", {"id": h[1]["id"]}, 400)
    assert desk.post("bank/bank/history", {"id": h[0]["id"]})["ask"]
    desk.post("bank/bank/history", {"id": h[0]["id"], "ok": ["undo"]})
    do(desk, "Uncategorize", [pos])
    d = Document.objects.get(book=b.book, key=key)
    assert d.status == "Void" and not Entry.objects.filter(document=d, live=True).exists() and [l["key"] for l in lines(desk)] == [pos]
    checks(books(desk))


DEMO = b"""Date,Narration,Ref No,Withdrawal,Deposit,Balance
02-01-2027,NEFT CR COASTAL OFFICES LLP,N27000211,,69040.00,
04-01-2027,UPI DR CITY CABS,U88213,640.00,,
05-01-2027,NEFT DR KARTHIK RAO,N27000388,49500.00,,
05-01-2027,LOAN EMI TL00091,L0091,18875.00,,
31-12-2026,FD INTEREST CREDIT,I00031,,1480.00,
06-01-2027,CHQ PAID 000231,000231,152220.00,,
"""


def test_step_20_import_and_undo(desk):
    code, m = send(desk, DEMO, "jan.csv")
    assert code == 200 and m["at"] == {"Date": 0, "Withdrawals": 3, "Deposits": 4, "Payee": -1, "Description": 1, "Reference Number": 2, "Dr / Cr": -1, "Balance": 5}
    body = {"batch": m["batch"], "at": m["at"], "how": m["how"], "dec": m["dec"], "keep": True}
    p = desk.post("bank/bank/statement", {"do": "preview", **body})
    assert (p["ready"], p["old"], p["bad"]) == (5, 1, 0)
    assert desk.post("bank/bank/statement", {"do": "take", "batch": m["batch"]})["toast"].startswith("5 lines imported")
    assert len(lines(desk)) == 18
    # the same file once more: nothing is new
    code, m = send(desk, DEMO, "jan.csv")
    assert m["same"] and m["kept"]
    assert desk.post("bank/bank/statement", {"do": "preview", "batch": m["batch"], "at": m["at"]})["ready"] == 0
    assert desk.post("bank/bank/statement", {"do": "take", "batch": m["batch"]}, 400)
    assert do(desk, "Undo Last Import")["ask"]["text"].startswith("jan.csv: 5 of its 5 lines")
    do(desk, "Undo Last Import", ok=["undo"])
    assert len(lines(desk)) == 13 and ImportBatch.objects.get(book=desk.book, state="undone")


def test_several_entries_for_one_line_and_open_documents(desk):
    b = books(desk)
    x = b.acc("bank")
    inv = Document.objects.get(book=b.book, kind="invoice", number="KI/26-27/022")
    bill = Document.objects.filter(book=b.book, kind="bill").exclude(status__in=("Draft", "Void")).filter(used=0).order_by("-date").first()
    left = balance(inv) - balance(bill)
    BankLine.objects.create(book=b.book, key="t1", account=x, date=END, text="NET SETTLEMENT", amount=left)
    got = desk.get("bank/bank/line/t1?more=1")
    ids = {r["id"] for r in got["open"]} | {r["id"] for r in got["possible"]}
    assert f"{inv.key}|open" in ids
    assert do(desk, "Match", ["t1"], {"picks": [f"{inv.key}|open"]}, 400)
    do(desk, "Match", ["t1"], {"picks": [f"{inv.key}|open", f"{bill.key}|open"]})
    inv.refresh_from_db(), bill.refresh_from_db()
    assert balance(inv) == balance(bill) == 0
    checks(books(desk))
    do(desk, "Unmatch", ["t1"])
    inv.refresh_from_db()
    assert balance(inv) > 0


def test_the_rest_of_a_line(desk):
    b = books(desk)
    l = next(r for r in lines(desk) if r["best"])
    line = BankLine.objects.get(book=b.book, key=l["key"])
    best = desk.get(f"bank/bank/line/{l['key']}")["best"][0]
    line.amount += D("-100") if line.amount < 0 else D("100")
    line.save()
    gap = "-100" if line.amount < 0 else "100"
    assert do(desk, "Create New Transaction", [l["key"], gap])["win"]["fields"][0]["text"] in ("Withdrawals", "Deposits")
    r = do(desk, "Create New Transaction", [l["key"], gap], {"date": "2026-12-31", "acc": "bankchg" if line.amount < 0 else "geninc", "amount": "100"})
    do(desk, "Match", [l["key"]], {"picks": [best["id"], r["pick"]]})
    checks(books(desk))


def test_split_tds_and_every_category(desk):
    b = books(desk)
    x = b.acc("bank")

    def line(key, n, text="TEST"):
        return BankLine.objects.create(book=b.book, key=key, account=x, date=END, text=text, amount=D(n))
    line("s1", -1180)
    assert "must make" in do(desk, "Save", ["s1"], {"cat": "Expense", "split": [{"acc": "travel", "amt": "1000"}]}, 400)["detail"]
    do(desk, "Save", ["s1"], {"cat": "Expense", "split": [{"acc": "travel", "amt": "590", "gst": "18"}, {"acc": "meals", "amt": "590"}]})
    l = BankLine.objects.get(book=b.book, key="s1")
    got = journal(books(desk), l.matches.get().document.key)
    assert got["Travel Expense"] == 500 and got["Meals and Entertainment"] == 590 and got[x.name] == -1180
    # the bank pays the amount after TDS: 1,000 + 180 GST - 2% of 1,000
    nandi = next(p for p in b.parties.values() if p.data.get("tds") and p.kind == "v" and p.gstin)
    line("s2", -1160)
    do(desk, "Save", ["s2"], {"cat": "Expense", "acc": "jobwork", "gst": "18", "party": nandi.key, "tds": nandi.data["tds"], "inv": "X/1"})
    got = journal(books(desk), BankLine.objects.get(book=b.book, key="s2").matches.get().document.key)
    assert got["TDS Payable"] == -20 and got["Job Work Charges"] == 1000 and got[x.name] == -1160
    for n, (cat, v, acc) in enumerate([("Owner Drawings", {}, "drawings"), ("Tax Payment (GST, TDS, Income Tax)", {"what": "TDS"}, "tdspay"), ("Employee Reimbursement", {}, "empre"), ("Card Payment", {"acc": "cash"}, "cash"), ("Vendor Advance", {"party": nandi.key}, "vendadv")]):
        line(f"o{n}", -500)
        do(desk, "Save", [f"o{n}"], {"cat": cat, **v})
        assert journal(books(desk), BankLine.objects.get(book=b.book, key=f"o{n}").matches.get().document.key)[b.acc(acc).name] == 500, cat
    for n, (cat, v, acc) in enumerate([("Owner's Contribution", {}, "owner"), ("Tax Refund", {}, "tdsrec"), ("Expense Refund", {"acc": "travel"}, "travel"), ("Deposit From Other Accounts", {"acc": "cash"}, "cash"), ("Customer Advance", {"party": "c1"}, "custadv")]):
        line(f"i{n}", 500)
        do(desk, "Save", [f"i{n}"], {"cat": cat, **v})
        assert journal(books(desk), BankLine.objects.get(book=b.book, key=f"i{n}").matches.get().document.key)[b.acc(acc).name] == -500, cat
    cn = next(d for d in Document.objects.filter(book=b.book, kind="creditnote") if balance(d) >= 100)
    line("r1", -100)
    do(desk, "Save", ["r1"], {"cat": "Credit Note Refund", "from": cn.key})
    assert do(desk, "Add Transaction", ["Interest Income", "in"])["win"]
    assert "saved" in do(desk, "Add Transaction", ["Interest Income", "in"], {"date": "2026-12-31", "amount": "50", "acc": "intinc"})["toast"]
    assert do(desk, "Add Transaction", ["Expense", "out"])["go"] == "expenses/new?via=bank"
    assert "locked" in do(desk, "Add Transaction", ["Interest Income", "in"], {"date": "2026-09-15", "amount": "50", "acc": "intinc"}, 400)["detail"]
    checks(books(desk))


def test_rules(desk, firm, people):  # noqa: F811
    got = desk.get("bank/rules")
    assert len(got["rows"]) == 4 and got["auto"]
    new = {"name": "City cabs", "apply": "Withdrawals", "match": "all", "crit": [["Description", "contains", "city cabs"], ["Amount", "<= (less than or equal)", "1000"]], "as": "Expense", "acc": "travel", "auto": True}
    assert desk.post("bank/rules", {"do": "Save", "v": {**new, "crit": []}}, 400)
    assert desk.post("bank/rules", {"do": "Save", "v": {**new, "as": "Interest Income"}}, 400)
    desk.post("bank/rules", {"do": "Save", "v": new})
    assert "already" in desk.post("bank/rules", {"do": "Save", "v": new}, 400)["detail"]
    _, m = send(desk, DEMO, "jan.csv")
    assert desk.post("bank/bank/statement", {"do": "take", "batch": m["batch"]})["toast"] == "5 lines imported, 1 booked by rules"
    at = desk.get("bank/rules")["rows"][-1]["at"]
    assert "at once" in desk.post("bank/rules", {"do": "Delete", "at": at}, 400)["detail"]
    desk.post("bank/rules", {"do": "Save", "v": {**new, "auto": False, "at": at}})
    assert desk.post("bank/rules", {"do": "Delete", "at": at})["ask"]
    desk.post("bank/rules", {"do": "Delete", "at": at, "ok": ["delete"]})
    assert len(desk.get("bank/rules")["rows"]) == 4
    article = Desk(people["article"], desk.book)
    assert article.post("bank/rules", {"do": "Save", "v": new}, 400)["detail"].startswith("Only the Partner")
    desk.book.demo = ""  # a rule for all clients stands with the firm
    desk.book.save()
    desk.post("bank/rules", {"do": "Save", "v": {**new, "firm": True}})
    assert AcFirm.objects.get(firm=firm).data["bankrules"][0]["name"] == "City cabs"


def test_a_rule_is_offered_after_three_same_bookings(desk):
    b = books(desk)
    for n in range(3):
        BankLine.objects.create(book=b.book, key=f"c{n}", account=b.acc("bank"), date=END, text=f"UPI DR TEA STALL {n}88", amount=D("-50"))
        r = do(desk, "Save", [f"c{n}"], {"cat": "Expense", "acc": "meals"})
        assert ("offer" in r) == (n == 2)


def test_article_waits_and_nobody_else_may(desk, people):  # noqa: F811
    a = Desk(people["article"], desk.book)
    k = key_of(desk, "POS OFFICE")
    assert "approval" in do(a, "Save", [k], {"cat": "Expense", "acc": "office"})["toast"]
    d = BankLine.objects.get(book=desk.book, key=k).matches.get().document
    assert d.status == "Pending Approval" and not Entry.objects.filter(document=d).exists()


SAMPLE = [["Mr Demo", "Account 1234", "", "", "", ""], ["Txn Date", "Value Date", "Description", "Ref No./Cheque No.", "Debit", "Credit", "Balance"],
          ["1 Apr 2026", "1 Apr 2026", "BY TRANSFER NEFT A", "N1", "", "1,00,000.00", "1,50,000.00"], ["02-04-2026", "02-04-2026", "TO CHEQUE", "000123", "25,000.50", "", "1,24,999.50"], ["", "", "second line", "", "", "", ""], ["Total", "", "", "", "25,000.50", "1,00,000.00", ""]]
WANT = [(dt.date(2026, 4, 1), D("100000.00"), "N1"), (dt.date(2026, 4, 2), D("-25000.50"), "000123")]


def _lines(rows):
    head, body, _ = st.table(rows)
    return st.lines(body, st.columns(head), st.DATES[0], st.DECIMALS[0])


def _short(ls):
    return [(l["date"], l["amount"], l["ref"]) for l in ls]


def _sheet():
    return out.Sheet("Statement", SAMPLE[1], [(c, n > 3) for n, c in enumerate(SAMPLE[1])], [])


@pytest.mark.django_db
def test_files_of_every_kind():
    text = "\n".join("\t".join(r) for r in SAMPLE)
    assert _short(_lines(st.read(text.encode("utf-16"), "a.txt"))) == WANT
    assert st.bank_of(SAMPLE[1]) == "State Bank of India"
    page = "<html><table>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in SAMPLE) + "</table></html>"
    got = _lines(st.read(page.encode(), "a.xls"))
    assert _short(got) == WANT and got[1]["text"] == "TO CHEQUE second line"
    import openpyxl
    wb = openpyxl.Workbook()
    for r in SAMPLE[:2]:
        wb.active.append(r)
    wb.active.append([dt.datetime(2026, 4, 1), "", "BY TRANSFER", "N1", None, 100000, 150000])
    wb.active.append([dt.datetime(2026, 4, 2), "", "TO CHEQUE", "000123", 25000.5, None, 124999.5])
    f = io.BytesIO()
    wb.save(f)
    assert _short(_lines(st.read(f.getvalue(), "a.xlsx"))) == WANT
    ofx = "OFXHEADER:100\n<OFX><STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260401120000<TRNAMT>100000.00<FITID>N1<NAME>A &amp; B<MEMO>NEFT</STMTTRN><STMTTRN><DTPOSTED>20260402<TRNAMT>-25000.50<CHECKNUM>000123<NAME>C</STMTTRN></OFX>"
    assert _short(_lines(st.read(ofx.encode(), "a.ofx"))) == WANT
    assert _short(_lines(st.read(b"!Type:Bank\nD01/04/2026\nT100,000.00\nNN1\nPA\n^\nD02/04/2026\nT-25,000.50\nN000123\nPC\n^\n", "a.qif"))) == WANT
    e = lambda n, s, d, r: f"<Ntry><Amt Ccy='INR'>{n}</Amt><CdtDbtInd>{s}</CdtDbtInd><BookgDt><Dt>{d}</Dt></BookgDt><NtryDtls><TxDtls><Refs><EndToEndId>{r}</EndToEndId></Refs><RmtInf><Ustrd>x</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>"  # noqa: E731
    camt = f'<?xml version="1.0"?><Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>{e("100000.00", "CRDT", "2026-04-01", "N1")}{e("25000.50", "DBIT", "2026-04-02", "000123")}</Stmt></BkToCstmrStmt></Document>'
    assert _short(_lines(st.read(camt.encode(), "a.xml"))) == WANT


def test_old_excel_and_pdf():
    ls = [out.Line([dt.date(2026, 4, 1), "1 Apr", "BY TRANSFER", "N1", "", D("100000.00"), D("150000.00")]), out.Line([dt.date(2026, 4, 2), "", "TO CHEQUE \u20b9", "000123", D("25000.50"), "", D("124999.50")])]
    s = out.Sheet("Statement", [], [(c, n > 3) for n, c in enumerate(SAMPLE[1])], ls)
    for kind in ("XLS", "XLSX", "CSV", "PDF"):
        got = _lines(st.read(out.file([s], kind), f"a.{kind.lower()}"))
        assert _short(got) == WANT, kind
    with pytest.raises(Exception, match="password"):
        st.read(out.file([s], "PDF", password="demo-123"), "a.pdf")
    assert _short(_lines(st.read(out.file([s], "PDF", password="demo-123"), "a.pdf", "demo-123"))) == WANT
    text = ["Opening Balance 50,000.00", "01-04-2026 BY TRANSFER N1 1,00,000.00 1,50,000.00", "02-04-2026 TO CHEQUE 25,000.50 1,24,999.50", "and more text"]
    got = _lines(st._lines(text))
    assert [(l["date"], l["amount"]) for l in got] == [w[:2] for w in WANT] and got[1]["text"].endswith("and more text")


@pytest.mark.parametrize("text,want", [("1,234.50 Dr", "-1234.50"), ("(500.00)", "-500.00"), ("500.00-", "-500.00"), ("₹ 1,00,000", "100000"), ("12.5 Cr", "12.5"), ("-", "0"), ("", "0")])
def test_amounts(text, want):
    assert st.amount(text) == D(want)


def test_one_amount_column_with_dr_and_cr():
    rows = [["Transaction Date", "Description", "Chq / Ref No.", "Amount", "Dr / Cr", "Balance"], ["01/04/2026", "A", "N1", "100000.00", "CR", ""], ["02/04/2026", "B", "000123", "25000.50", "DR", ""]]
    assert _short(_lines(rows)) == WANT


@pytest.mark.parametrize("data,name", [(b"", "a.csv"), (b"MZ\x90", "a.exe"), (b"hello", "a.pdf"), (b"PK\x03\x04broken", "a.xlsx"), (b"\xd0\xcf\x11\xe0broken", "a.xls"), (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><Document>camt.053<BkToCstmrStmt/></Document>', "a.xml")])
def test_bad_files_are_refused(data, name):
    from apps.core.exceptions import BusinessRuleError
    with pytest.raises(BusinessRuleError):
        st.read(data, name)


def test_payouts_of_a_payment_company(desk):
    data = b"Settlement Date,Gross Amount,Fee,GST on Fee,TDS,Net Payout,UTR\n30-12-2026,10000.00,200.00,36.00,0,9764.00,U1\n31-12-2026,5000.00,100.00,18.00,5.00,4877.00,U2\n"
    r = desk.api.post(f"{desk.base}bank/gate/payout", {"file": SimpleUploadedFile("p.csv", data)}, format="multipart").json()
    w = r["win"]
    assert [x["tick"] for x in w["table"]["rows"]] == [True, True]
    v = {"batch": w["do"].split(":")[1], "bank": "bank", "fee": "bankchg", "side": "IGST", "tds": "TDS Receivable", "keys": ["0", "1"]}
    assert desk.post("bank/gate/payout", {"v": v})["toast"] == "2 payouts booked"
    d = Document.objects.filter(book=desk.book, kind="journal").order_by("-id").first()
    assert journal(books(desk), d.key) == {"Deccan Bank - Current 4471": D("4877"), "Bank Fees and Charges": D("100"), "Input IGST": D("18"), "TDS Receivable": D("5"), "Payment Gateway Clearing": D("-5000")}
    r = desk.api.post(f"{desk.base}bank/gate/payout", {"file": SimpleUploadedFile("p.csv", data)}, format="multipart").json()
    assert "already" in desk.post("bank/gate/payout", {"v": {**v, "batch": r["win"]["do"].split(":")[1]}}, 400)["detail"]


def test_a_post_dated_cheque_comes_on_its_day(desk):
    f = desk.form("receipts", "party=c1")
    s = f.got["s"]
    s["v"].update({"Amount Received": "1000", "Payment Mode": "Cheque", "chq no": "000777", "chq date": "2027-01-05", "Deposit To": "bank"})
    s["al"] = {}
    got = f.save("Save as Paid")
    d = Document.objects.get(book=desk.book, key=got["key"])
    assert d.status == "Post-dated" and not Entry.objects.filter(document=d).exists()
    reg = {c["no"]: c["state"] for c in recon.cheques(books(desk))}
    assert reg["000777"] == "Post-dated"
    desk.get("frame")
    d.refresh_from_db()
    assert d.status == "Post-dated"
    desk.book.refresh_from_db()
    desk.book.today = dt.date(2027, 1, 5)
    desk.book.save()
    desk.get("frame")
    d.refresh_from_db()
    assert d.status == "Paid" and d.date == dt.date(2027, 1, 5) and Entry.objects.filter(document=d, live=True).count() == 1
    checks(books(desk))


def test_bank_account_window(desk, settings):
    settings.CAMITRA_CREDENTIAL_KEY = Fernet.generate_key().decode()  # a server without a key keeps no account number
    w = desk.post("bank", {})["win"]
    assert [f["l"] for f in w["fields"]][:3] == ["Select Account Type", "Account Name", "Account Code"]
    v = {"type": "Credit Card", "name": "Card 5500", "cur": "INR - Indian Rupee", "no": "4111111111115500", "main": False}
    go = desk.post("bank", {"v": v})["go"]
    from apps.accounting.models import Account
    x = Account.objects.get(book=desk.book, name="Card 5500")
    assert x.data["no"].startswith("enc:") and go == f"banking/{x.key}"
    row = next(r for r in desk.get("bank")["rows"] if r["key"] == x.key)
    assert row["small"].endswith("5500") and "4111" not in str(desk.get(f"bank/{x.key}?part=Overview"))
    assert do(desk, "Edit", acc=x.key, v={**v, "no": "", "ifsc": "BAD"}, status=400)
    do(desk, "Edit", acc=x.key, v={**v, "no": ""})
    x.refresh_from_db()
    assert x.data["no"].startswith("enc:")
    assert do(desk, "Delete", acc=x.key)["ask"]
    do(desk, "Delete", acc=x.key, ok=["remove"])
    assert "entries" in do(desk, "Delete", status=400)["detail"]


def test_a_cheque_presented_weeks_later_finds_its_payment(desk):
    b = books(desk)
    l = BankLine.objects.create(book=b.book, key="late", account=b.acc("bank"), date=dt.date(2027, 2, 20), text="CHQ PAID 000231", ref="000231", amount=D("-152220"))
    got = desk.get("bank/bank/line/late")["best"]
    assert len(got) == 1 and "Chennai" in str(got[0])
    l.ref = "999999"
    l.save()
    assert not desk.get("bank/bank/line/late")["best"]


def test_receipt_demo_statement_and_attached_statement(desk, settings, tmp_path):
    from apps.accounting.models import Paper
    settings.MEDIA_ROOT = tmp_path
    up = lambda **x: desk.api.post(f"{desk.base}upload", {"file": SimpleUploadedFile("r.pdf", b"%PDF-1.4 demo"), **x}, format="multipart")  # noqa: E731
    got = up().json()["files"]
    pos = key_of(desk, "POS OFFICE")
    do(desk, "Save", [pos], {"cat": "Expense", "acc": "office", "gst": "18", "files": got})
    d = BankLine.objects.get(book=desk.book, key=pos).matches.get().document
    assert Paper.objects.get(book=desk.book, key=got[0]["key"]).document_id == d.pk
    paper = up(page="reconcile", key="bank").json()["files"][0]
    assert desk.get("bank/bank/reconcile")["paper"] == [paper["key"], "r.pdf"]
    assert up(page="reconcile", key="nothing").status_code == 400
    r = desk.api.post(f"{desk.base}bank/bank/statement", {"do": "read", "demo": "1"}, format="multipart")
    assert r.status_code == 200 and r.json()["n"] == 6
    desk.book.demo = ""
    desk.book.save()
    assert desk.api.post(f"{desk.base}bank/bank/statement", {"do": "read", "demo": "1"}, format="multipart").status_code == 400


def test_a_cheque_is_printed_where_the_bank_has_its_boxes(desk):
    d = desk.get("bank/bank")
    assert "Cheque positions" in d["gear"] and "Cheque positions" not in desk.get("bank/cash")["gear"]
    rows = next(f for f in desk.post("bank/bank", {"do": "Cheque positions"})["win"]["fields"] if f["key"] == "g")["v"]
    rows[0][1] = "150"
    assert desk.post("bank/bank", {"do": "Cheque positions", "v": {"g": rows}})["toast"] == "Saved"
    x = next(x for x in Document.objects.filter(book=desk.book, kind="payment").order_by("id") if x.data.get("cheque") and x.data.get("via") == "bank")
    c = desk.post(f"act/payments/{x.key}", {"do": "Print Cheque"})["cheque"]
    assert c["at"]["d"] == [150.0, 8.0, 40.0] and len(c["digits"]) == 8 and c["digits"][4:] in ("2026", "2027")
    rows[1][1] = "199"
    assert "not on the cheque" in desk.post("bank/bank", {"do": "Cheque positions", "v": {"g": rows}}, 400)["detail"]
