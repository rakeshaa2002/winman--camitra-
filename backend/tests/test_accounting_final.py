"""The page Final Accounts: formats, notes, mapping, files, and the figures for the income tax return (brief, F10 and F11; step 22 of P9)."""
import datetime as dt
import io
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.accounting import demo, final
from apps.accounting.books import Books
from apps.accounting.models import Account, Book
from apps.computation.models import Computation
from apps.core.models import Firm, User

pytestmark = pytest.mark.django_db
ICAI, T3, TF = "ICAI format (firm, proprietor, trust)", "Schedule III, Division I (company)", "T form, two sides"
END = dt.date(2026, 3, 31)


class Seat:
    def __init__(self, book, user):
        self.book, self.api, self.at = book, APIClient(), f"/api/accounting/{book.client_id}/final"
        self.api.force_authenticate(user)

    def get(self, q="", status=200):
        r = self.api.get(f"{self.at}?{q}")
        assert r.status_code == status, r.content[:500]
        return r.json()

    def do(self, do, key="", status=200, **x):
        r = self.api.post(self.at, {"do": do, "key": key, **x}, format="json")
        assert r.status_code == status, r.content[:500]
        return r.json()

    def file(self, q):
        r = self.api.get(f"{self.at}/file?{q}")
        assert r.status_code == 200, r.content[:500]
        return b"".join(r.streaming_content) if r.streaming else r.content


@pytest.fixture
def seats():
    f = Firm.objects.create(name="Final and Co", address="1, Test Street, Mysuru")
    u = {r: User.objects.create_user(f"{r}@final.test", password="x", firm=f, role=r) for r in ("partner", "preparer")}
    return {n: Seat(demo.load(f, n), u["partner"]) for n in ("nandi", "kaveri")} | {"u": u}


def row(rep, text):
    return next(r for r in rep["rows"] if r["v"][0] == text or r["v"][0].startswith(text))["v"]


def test_step_22(seats):
    """The second demo client: nothing but an imported trial balance, and the accounts are ready."""
    n = seats["nandi"]
    d = n.get("tab=pl")
    assert d["format"] == ICAI and row(d["rep"], "XV.")[2] == "5,10,000.00"
    d = n.get()
    total = [r["v"][2] for r in d["rep"]["rows"] if r["v"][0] == "TOTAL"]
    assert total == ["5,36,400.00"] * 2 and not d["rep"]["red"]
    own = [D(row(d["rep"], t)[2].replace(",", "")) for t in ("Owners' / Partners' Capital Account", "Owners' / Partners' Current Account", "Reserves and surplus")]
    assert own == [310000, -420000, 510000] and sum(own) == 400000
    n.do("format", TF)
    d = n.get()
    assert d["rep"]["sides"][0]["sides"][0]["total"] == d["rep"]["sides"][0]["sides"][1]["total"] == "5,36,400.00"
    t = n.get("tab=pl")["rep"]["sides"]
    assert len(t) == 2 and "5,10,000.00" in str(t[1])
    n.do("format", "no such format", 400)


@pytest.mark.parametrize("name", ["nandi", "kaveri"])
def test_every_line_has_its_note_and_the_note_makes_the_line(seats, name):
    s = seats[name]
    for fmt in (T3, ICAI, "ICAI format (LLP)", TF):
        s.do("format", fmt)
        by = {n["n"]: n for n in s.get("tab=notes")["notes"] if n["n"]}
        for tab in ("bs", "pl"):
            for r in s.get(f"tab={tab}")["rep"]["rows"]:
                if r["v"][1] and r["v"][2]:
                    assert by[r["v"][1]]["total"][0] == r["v"][2], (fmt, r, by[r["v"][1]])
                    if r["v"][3] not in ("", "0.00"):
                        assert by[r["v"][1]]["total"][1] == r["v"][3], (fmt, r, by[r["v"][1]])


def test_text_and_tables_of_a_note_are_kept(seats):
    k = seats["kaveri"]
    first = k.get("tab=notes")["notes"][0]
    assert first["k"] == "policies" and first["check"]
    assert k.do("text", "policies")["win"]["fields"][0]["v"].startswith("1. The accounts")
    k.do("text", "policies", v={"t": "Our own policies"})
    k.do("table", "holders", v={"g": [["A. Rao", "6000", "60"], ["", "", ""]]})
    d = k.get("tab=notes")["notes"]
    assert d[0]["text"] == "Our own policies" and not d[0]["check"]
    t = next(t for n in d for t in n["tables"] if t["k"] == "holders")
    assert t["rows"] == [["A. Rao", "6000", "60"]]
    assert any(t["title"] == "Ratios" for n in d for t in n["tables"]) and any(t["title"].startswith("Ageing") for n in d for t in n["tables"])


def test_mapping(seats):
    k = seats["kaveri"]
    d = k.get("tab=map")
    assert d["rows"] and d["open"] == 0, [r for r in d["rows"] if not r["line"] or not r["itr"]]
    before = k.get()["rep"]
    k.do("map", "deposit", v={"line": "ltla"})
    assert "Long-term loans and advances" in str(k.get()["rep"]["rows"]) and "Long-term loans and advances" not in str(before["rows"])
    k.do("map", "deposit", 400, v={"line": "rev"})
    k.do("map", "deposit", 400, v={"line": "nonsense"})
    n = seats["nandi"]
    n.do("map", "sales", v={"itr": "iser"})
    assert Account.objects.get(book=n.book, key="sales").data["itr"] == "iser"


def test_last_year_is_typed(seats):
    n = seats["nandi"]
    w = n.do("prev")["win"]
    assert {"sc", "tr", "rev", "chg"} <= {f["key"] for f in w["fields"]}
    n.do("prev", status=400, v={"sc": "100000", "cash": "90000"})
    n.do("prev", v={"sc": "100000", "cash": "100000", "rev": "250000"})
    assert [r["v"][3] for r in n.get()["rep"]["rows"] if r["v"][0] == "TOTAL"] == ["1,00,000.00"] * 2
    assert row(n.get("tab=pl")["rep"], "XV.")[3] == "2,50,000.00"
    assert "sc" not in {f["key"] for f in seats["kaveri"].do("prev")["win"]["fields"]}  # there it comes from the opening balances


def test_the_files(seats):
    from pypdf import PdfReader
    n = seats["nandi"]
    n.do("sign", status=400, v={"ca": "A. Test", "mno": "123456", "udin": "26123456ABC"})
    n.do("sign", status=400, v={"ca": "A. Test", "mno": "654321", "udin": "26123456ABCDEFGHJK"})
    n.do("sign", v={"ca": "A. Test", "mno": "123456", "udin": "26123456ABCDEFGHJK", "c1": "N. Owner", "d1": "Proprietor"})
    assert "DRAFT" in n.do("file", "PDF")["win"]["note"]
    assert n.do("file", "PDF", v={"bs": True, "pl": True})["download"] == "final/file?y=2025-26&as=PDF&parts=bs,pl"
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(n.file("y=2025-26&as=PDF"))).pages)
    for t in ("Final and Co", "Chartered Accountants", "Nandi Design Studio", "5,36,400.00", "26123456ABCDEFGHJK", "N. Owner", "DRAFT", "Membership No. 123456"):
        assert t in text, t
    for s in (n, seats["kaveri"]):
        s.do("format", ICAI if s is n else T3)
        wb = load_workbook(io.BytesIO(s.file("as=XLSX")))
        assert wb.sheetnames == ["Balance Sheet", "Statement of Profit and Loss", "Cash Flow Statement", "Notes to Accounts"]
        ws = wb["Balance Sheet"]
        made = [c.value for r in ws.iter_rows() for c in r if isinstance(c.value, str) and c.value.startswith("=")]
        assert any("'Notes to Accounts'!" in v for v in made)
        assert value(wb, ws, next(r for r in ws.iter_rows() if r[0].value == "TOTAL")[2]) == (D("536400") if s is n else final_total(s))
        pl = wb["Statement of Profit and Loss"]
        net = next(r for r in pl.iter_rows() if str(r[0].value).startswith("XV."))[2]
        assert str(net.value).startswith("=") and value(wb, pl, net) == final.results(Books(Book.objects.get(pk=s.book.pk)), *span(s)).net


def span(s):
    b = Books(Book.objects.get(pk=s.book.pk))
    return final.year_of(b.today), b.today


def final_total(s):
    b = Books(Book.objects.get(pk=s.book.pk))
    return final.figures(b, b.today).assets


def value(wb, ws, c):
    """What Excel would show: the references followed to their amounts."""
    import re
    if not (isinstance(c.value, str) and c.value.startswith("=")):
        return D(str(c.value or 0)).quantize(D("0.01"))
    total = D(0)
    for sign, name, at in re.findall(r"([+-]?)(?:'([^']+)'!)?([A-Z]+\d+)", c.value[1:]):
        other = wb[name] if name else ws
        total += (-1 if sign == "-" else 1) * value(wb, other, other[at])
    return total


def test_to_the_return(seats):
    n, k = seats["nandi"], seats["kaveri"]
    assert "not over" in k.do("itr", status=400)["detail"]
    assert "Start it in Income Tax" in n.do("itr", status=400)["detail"]
    c = n.book.client
    comp = Computation.objects.create(firm=c.firm, client=c, ay="2026-27", assessee_status=c.assessee_status)
    ask = n.do("itr")["ask"]
    assert "5,10,000.00" in ask["text"] and "draft" in ask["text"]
    n.do("itr", ok=["itr"])
    r = comp.item_rows.get(code="bp.np")
    assert D(r.boxes["v"]) == D("510000") and r.source == "ACCOUNTS"
    assert "it is replaced" in n.do("itr")["ask"]["text"]
    n.do("itr", ok=["itr"])
    assert comp.item_rows.filter(code="bp.np").count() == 1
    shown = n.api.get(f"/api/computations/{comp.pk}/items")
    assert shown.status_code == 200, shown.content[:300]
    a = shown.json()["accounts"]
    left, right = (sum(D(r[2]) for r in a["rows"] if r[0] == side) for side in ("Liabilities", "Assets"))
    assert left == right == D("536400") and sum(D(r[2]) * (1 if r[0] == "Income" else -1) for r in a["rows"] if r[0] in ("Income", "Expenses")) == D("510000")


def test_an_article_looks_but_changes_nothing(seats):
    a = Seat(seats["nandi"].book, seats["u"]["preparer"])
    assert a.api.get(a.at).status_code == 200
    for what, key in (("format", TF), ("map", "sales"), ("itr", "")):
        a.do(what, key, 403, v={"line": "oi"})
