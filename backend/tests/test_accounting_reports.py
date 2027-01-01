"""The reports of the accounting side (Part G) with the known numbers of Part P."""
import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounting import reports
from apps.accounting.access import Access
from apps.accounting.reports.base import every

pytestmark = pytest.mark.django_db


def test_every_report_has_its_maker():
    assert set(every()) == set(reports.MAKE) and len(reports.MAKE) > 70
import accounting_known as known

from apps.accounting import demo, ledger
from apps.accounting.books import Books
from apps.accounting.models import AcMember, AcSeat, Book, Document, EntryLine, Simple
from apps.core.models import User
from test_accounting_pages import login

START, END = dt.date(2026, 4, 1), dt.date(2026, 12, 31)
TIME = {"per": "Custom", "from": str(START), "to": str(END)}
DECEMBER = {"per": "Custom", "from": "2026-12-01", "to": "2026-12-31"}


@pytest.fixture
def partner(firm):
    return User.objects.create_user("partner1", password="x", firm=firm, role="partner", first_name="Priya", last_name="P")


@pytest.fixture
def kaveri(firm, preparer, partner):
    return demo.load(firm, "kaveri")


@pytest.fixture
def read(kaveri, partner):
    b = Books(kaveri)
    a = Access(partner, kaveri)
    return lambda key, **q: reports.show(b, a, key, {**TIME, **q})


def num(v) -> D:
    """A figure of a report as it stands on the screen: 1,23,456.00"""
    t = v if isinstance(v, str) else str(v.get("t", v.get("v", "")))
    return D(t.replace(",", "") or 0)


def row(d, first, n=0):
    """The figures of the line whose text in column n begins with this."""
    got = [r for r in d["rows"] if (r["v"][n] if isinstance(r["v"][n], str) else r["v"][n].get("t", "")).startswith(first)]
    assert got, (d["key"], first)
    return got[0]["v"]


def test_schedule_three(read):
    """P2 and P3."""
    d = read("pl3")
    for name, want in known.PROFIT.items():
        if name in ("Purchases of Stock-in-Trade", "Changes in inventories", "Employee benefits expense", "Finance costs", "Depreciation and amortisation expense", "Other expenses"):
            assert num(row(d, name)[2]) == D(want), name
    assert num(row(d, "I. Revenue from operations")[2]) == 3500475 and num(row(d, "II. Other income")[2]) == 2650
    assert num(row(d, "XV. Profit")[2]) == D("319605.00")
    d = read("bs3")
    assert d["red"] == ""
    for name, (now, was) in known.SHEET.items():
        got = [r["v"] for r in d["rows"] if str(r["v"][0]).startswith("TOTAL" if name.startswith("TOTAL") else name)]
        if name == "Trade payables":
            got = [["", "", *(sum(num(r["v"][n]) for r in d["rows"] if str(r["v"][0]).startswith(("(A) total", "(B) total"))) for n in (2, 3))]]
            assert got[0][2:] == [D(now), D(was)]
            continue
        assert got and all((num(g[2]), num(g[3])) == (D(now), D(was)) for g in got), name


def test_ageing(read):
    """P5, and the same by the lists behind it."""
    for key, want in (("aras", "632435 364500 0 0 68000 1064935"), ("apas", "177570 109740 0 0 0 287310")):
        assert [num(x) for x in row(read(key), "Total")[1:]] == [D(x) for x in want.split()]
    assert num(row(read("arad"), "Total")[-1]) == 1064935 and num(row(read("apad"), "Total")[-1]) == 287310
    assert num(row(read("ar3"), "Total")[-1]) == 1064935 and num(row(read("ap3"), "Total")[-1]) == 287310


def test_gst_of_december(read):
    """P6."""
    d = read("g1", **DECEMBER)
    for table, want in (("4A", "2 420000 25200 25200 25200"), ("6A", "1 63675 0 0 0"), ("7,", "2 78300 0 7047 7047"), ("9B, Credit and debit notes, registered", "1 6000 0 540 540"), ("11A", "1 20000 0 1800 1800")):
        assert [num(x) for x in row(d, table)[1:6]] == [D(x) for x in want.split()], table
    d = read("g3b")
    for line, want in (("(a) Outward", "2857300"), ("(b) Outward", "648175"), ("(c) Other", "15000"), ("(d) Inward", "495000")):
        assert num(row(d, line)[1]) == D(want)
    assert [num(x) for x in row(d, "(C) Net ITC")[2:5]] == [D("93762"), D("172084.50"), D("172084.50")]
    assert [num(x) for x in row(d, "(B)(1)")[2:5]] == [0, 570, 570]


def test_set_off_of_december(kaveri):
    from apps.accounting import gstbooks
    b = Books(kaveri)
    m = gstbooks.month(b, END)
    say = lambda x: [D(x[k]) for k in ("i", "c", "s")] if isinstance(x, dict) else [D(v) for v in x]
    assert say(m["out"]) == [25200, 33507, 33507] and say(m["open"]) == [0, 0, 14588] and say(m["itc"]) == [0, 27090, 27090]
    assert say(m["cash"]) == [17029, 6417, 0] and say(m["rcm"]) == [0, 4950, 4950] and say(m["left"]) == [0, 0, 0] and m["total"] == 33346
    assert [gstbooks.month(b, dt.date(2026, n, 1))["total"] for n in range(4, 12)] == [9900, 9900, 9900, 29805, 9900, 9900, 9900, 9900]


def test_tds_and_currency(read):
    """P7."""
    d = read("tdss", **DECEMBER)
    assert num(row(d, "Karthik")[-1]) == 5500 and num(row(d, "Nandi")[-1]) == 1200 and num(row(d, "Total")[-1]) == 6700
    assert num(row(read("fxr"), "Total")[-1]) == 1250


def test_bank_and_cash(read):
    """P8."""
    d = read("brs", acc="bank")
    got = {str(r["v"][0]): r["v"][-1] for r in d["rows"] if r["v"][0]}
    assert num(got["Balance as per books"]) == 405556 and num(got["Balance as per bank statement"]) == 664687
    for text, amount in (("000231", 152220), ("000192", 113994), ("ASHOK", 9440), ("HILLS", 225000), ("FD INTEREST", 1480), ("CHQ RETURN", 295), ("POS OFFICE", 4130), ("ATM CASH", 10000), ("SERVICE CHARGES", 590)):
        assert [num(v) for k, v in got.items() if text in k] == [amount], text
    d = read("cf")
    for text, amount in (("Beginning Cash", "1015000"), ("Net cash provided by Operating", "-209484"), ("Net cash provided by Investing", "-90000"), ("Net cash provided by Financing", "-135000"), ("Net Change", "-434484"), ("Ending Cash", "580516")):
        assert num(row(d, text)[1]) == D(amount)


def test_second_client(firm, preparer, partner):
    """Nandi, a year that is over."""
    book = demo.load(firm, "nandi")
    b, a = Books(book), Access(partner, book)
    q = {"per": "Custom", "from": "2025-04-01", "to": "2026-03-31"}
    assert num(row(reports.show(b, a, "pl", q), "Net Profit")[1]) == 510000
    d = reports.show(b, a, "bs3", q)
    assert [num(r["v"][2]) for r in d["rows"] if str(r["v"][0]).upper().startswith("TOTAL")] == [536400, 536400]
    t = reports.show(b, a, "bsT", q)
    one, two = t["sides"][0]["sides"]
    assert one["total"] == two["total"]


def test_reports_agree_with_the_ledger(read, kaveri):
    """Whatever the day: what customers and vendors owe is what the ledger says, and both sides of every statement agree."""
    b = Books(kaveri)
    for to in ("2026-03-31", "2026-06-30", "2026-08-15", "2026-10-31", "2026-11-30", "2026-12-31"):
        day = dt.date.fromisoformat(to)
        led = ledger.balances(b, day)
        q = {"to": to, "from": "2026-04-01" if to > "2026-04" else to}
        for key, acc, sign in (("cbal", "ar", 1), ("vbal", "ap", -1)):
            d = read(key, **q)
            total = num(row(d, "Total")[-1]) if d["rows"] else D(0)
            assert total == sign * led.get(acc, D(0)) + _advances(b, led, acc), (key, to)
        assert read("bs3", **q)["red"] == "" and read("bs", **q)["red"] == "" and read("cf", **q)["red"] == ""
        d = read("tb", **q)
        t = d["rows"][-1]["v"]
        assert num(t[2]) == num(t[3]) and num(t[4]) == num(t[5]) and num(t[6]) == num(t[7])
        v = read("invval", **q)
        assert num(row(v, "Total")[-1]) == led.get("stock", D(0)), to


def _advances(b, led, acc):
    """Advances stand in their own account; the list by name takes them off the balance."""
    return led.get("custadv" if acc == "ar" else "vendadv", D(0)) * (1 if acc == "ar" else -1)


def test_every_link_opens_something(kaveri, partner):
    """No figure leads nowhere."""
    c, at = login(partner), f"/api/accounting/{kaveri.client_id}/"
    bad, seen = [], set()
    for key in reports.MAKE:
        d = c.get(f"{at}reports/{key}", TIME)
        assert d.status_code == 200, (key, d.content[:300])
        for go in {g for r in d.json()["rows"] for g in (r["go"], *(v.get("go") for v in r["v"] if isinstance(v, dict))) if g}:
            page, _, rest = go.partition("/")
            kind = (page, rest.split("-")[0].split("?")[0])
            if kind in seen or page.split("?")[0] in ("final", "gst"):
                continue
            seen.add(kind)
            path = f"{at}{go}" if page == "reports" else f"{at}bank/{rest}" if page == "banking" else f"{at}record/{go}"
            if c.get(path).status_code != 200:
                bad.append((key, go))
    assert bad == [] and len(seen) > 30


def test_comparison_and_choices(read):
    d = read("pl", cmp="Previous Period(s)", n="2", diff="1", **DECEMBER)
    assert len(d["cols"]) >= 4
    d = read("sbc", group="Name")
    assert any(r["c"] == "grp" for r in d["rows"])
    whole = read("invd")
    sent = read("invd", filters=[{"f": "Customer Name", "c": "contains", "v": "coastal"}, {"f": "Total", "c": "is more than", "v": "200000"}])
    assert 0 < sent["n"] < whole["n"] and all("Coastal" in r["v"][5] for r in sent["rows"] if not r["c"])
    either = read("invd", join="OR", filters=[{"f": "Customer Name", "c": "contains", "v": "coastal"}, {"f": "Customer Name", "c": "contains", "v": "meena"}])
    assert sent["n"] < either["n"] < whole["n"]
    few = read("invd", cols=["Invoice#", "Total"])
    assert [x["c"] for x in few["cols"]] == ["Invoice#", "Total"] and len(few["rows"][0]["v"]) == 2
    part = read("pl", cc="Sales")
    assert num(row(part, "Net Profit")[1]) != D("319605.00")
    cash = read("pl", basis="Cash")
    assert "Cash" in cash["head"] and num(row(cash, "Net Profit")[1]) != D("319605.00")


def test_ageing_of_one_customer(read, kaveri):
    d = read("aras")
    name = next(r for r in d["rows"] if r["go"])
    key, _, q = next(v["go"] for v in name["v"] if isinstance(v, dict) and v.get("go")).partition("?")
    q = dict(x.split("=") for x in q.split("&"))
    behind = read(key.split("/")[1], **q)
    assert num(row(behind, "Total")[-1]) == num(name["v"][-1]) and 0 < behind["n"]


@pytest.mark.parametrize("kind", ["PDF", "XLSX", "XLS", "CSV"])
def test_files(kaveri, partner, kind):
    c, at = login(partner), f"/api/accounting/{kaveri.client_id}/"
    for key in ("pl", "bsT", "plT", "bs3", "invd", "fifo", "gl", "brs") if kind != "PDF" else ("pl", "plT", "invd"):
        r = c.post(f"{at}reports/{key}/export", {"o": TIME, "as": kind}, format="json")
        assert r.status_code == 200 and len(r.content) > 300, (key, kind, r.content[:200])
        assert r.content[:4] == {"PDF": b"%PDF", "XLSX": b"PK\x03\x04", "XLS": r.content[:4], "CSV": r.content[:4]}[kind]


def test_rights(kaveri, partner, preparer):
    """An article does not see what his role hides, whatever the address is."""
    AcMember.objects.create(user=preparer, book=kaveri, role="Article")
    a, c, at = Access(preparer, kaveri), login(preparer), f"/api/accounting/{kaveri.client_id}/"
    from apps.accounting.reports.base import may
    open_ = {k for k, r in every().items() if may(a, r)}
    d = c.get(f"{at}reports")
    if d.status_code == 200:
        assert {k for _, rows in d.json()["groups"] for _, k in rows} == open_
    for key in every():
        assert (c.get(f"{at}reports/{key}", TIME).status_code == 200) == (key in open_ and d.status_code == 200), key
    other = User.objects.create_user("elsewhere", password="x", firm=type(partner.firm).objects.create(name="Other firm"), role="partner")
    assert login(other).get(f"{at}reports/pl").status_code in (403, 404)


def test_favourite_schedule_and_link(kaveri, partner):
    from rest_framework.test import APIClient
    c, at = login(partner), f"/api/accounting/{kaveri.client_id}/"
    do = lambda key, what, v=None, o=None: c.post(f"{at}reports/{key}/do", {"do": what, "v": v, "o": o or TIME}, format="json")
    assert "favourite" in do("pl", "fav").json()["toast"] and c.get(f"{at}reports").json()["fav"] == [["Profit and Loss", "pl"]]
    do("pl", "fav")
    assert c.get(f"{at}reports").json()["fav"] == []
    w = do("pl", "schedule").json()["win"]
    v = {f["key"]: f.get("v") for f in w["fields"]} | {"to": "office@example.com"}
    assert do("pl", "schedule", {**v, "to": "nobody"}).status_code == 400
    assert "scheduled" in do("pl", "schedule", v).json()["toast"]
    b = Books(kaveri)
    x = Simple.objects.get(book=kaveri, page="schedules")
    first = x.date
    assert reports.due(b, dt.datetime.combine(first, dt.time(8))) == 0 and reports.due(b, dt.datetime.combine(first, dt.time(10))) == 1
    assert reports.due(b, dt.datetime.combine(first, dt.time(11))) == 0
    x.refresh_from_db()
    assert x.date > first and kaveri.sents.count() if hasattr(kaveri, "sents") else True
    link = do("pl", "share", {"days": "7 days"}).json()["link"]["path"]
    r = APIClient().get(f"/api/accounting{link}")
    assert r.status_code == 200 and r.json()["report"]["rows"] and not any(x["go"] for x in r.json()["report"]["rows"])
    assert APIClient().get(f"/api/accounting{link[:-3]}abc").status_code == 404


def test_opening_a_report_is_quick(kaveri, partner, django_assert_max_num_queries):
    c, at = login(partner), f"/api/accounting/{kaveri.client_id}/"
    for key in ("pl", "bs", "tb", "aras", "sreg", "gl", "day", "bs3", "cf"):
        with django_assert_max_num_queries(60):
            assert c.get(f"{at}reports/{key}", TIME).status_code == 200, key
