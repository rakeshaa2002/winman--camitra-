"""Lists for the tax audit (brief, I4)."""
import datetime as dt
import io
from decimal import Decimal as D

import openpyxl
import pytest
from rest_framework.test import APIClient

from apps.accounting import demo, taxaudit
from apps.accounting.access import Access
from apps.accounting.books import Books
from apps.accounting.models import Asset, Book, Document
from apps.core.models import Firm, User

pytestmark = pytest.mark.django_db
START, END = dt.date(2026, 4, 1), dt.date(2026, 12, 31)


@pytest.fixture
def kaveri():
    f = Firm.objects.create(name="Audit and Co")
    book = demo.load(f, "kaveri")
    people = {r: User.objects.create_user(f"{r}@audit.test", password="x", firm=f, role=r) for r in ("partner", "preparer")}
    api = APIClient()
    api.force_authenticate(people["partner"])
    return {"book": book, "user": people["partner"], "api": api, "url": f"/api/accounting/{book.client_id}/final", "people": people}


def lists_of(k):
    b = Books(Book.objects.get(pk=k["book"].pk))
    return {p.key: p for p in taxaudit.parts(b, Access(k["user"], b.book), START, END)}


def post(k, status=200, **x):
    r = k["api"].post(k["url"], x, format="json")
    assert r.status_code == status, r.content[:300]
    return r.json()


def test_the_page_shows_six_lists_and_excel_holds_them(kaveri):
    d = kaveri["api"].get(kaveri["url"], {"tab": "audit"}).json()

    assert [x["title"] for x in d["blocks"] if x["b"] == "table"][1:] == ["Micro and small enterprises paid after the last day", "TDS not deducted", "TDS deducted, not paid or paid late", "Depreciation by block for income tax", "Loans and deposits in cash"]
    w = post(kaveri, do="file", key="XLSX", y=d["year"])
    assert "Lists for the tax audit" in str(w)
    go = post(kaveri, do="file", key="XLSX", y=d["year"], v={"audit": True})["download"]
    r = kaveri["api"].get(kaveri["url"] + "/" + go.split("/", 1)[1])
    book = openpyxl.load_workbook(io.BytesIO(r.content if not r.streaming else b"".join(r.streaming_content)))
    assert len(book.sheetnames) == 6
    assert "audit" not in str(post(kaveri, do="file", key="PDF", y=d["year"]))


def test_cash_is_summed_by_person_and_day(kaveri):
    b = Books(Book.objects.get(pk=kaveri["book"].pk))
    till = next(k for k, x in b.accounts.items() if x.type == "Cash")
    x = Document.objects.filter(book=b.book, kind="expense", date__gte=START).exclude(status="Draft").order_by("id").first()
    Document.objects.filter(pk=x.pk).update(total=D("10000"), fx=1, data={**x.data, "via": till, "cash10": "Ravi"})
    was = [r for _, r in lists_of(kaveri)["cash"].rows if r[1] == "Ravi"]
    Document.objects.filter(pk=x.pk).update(total=D("10000.01"))
    now = [r for _, r in lists_of(kaveri)["cash"].rows if r[1] == "Ravi"]

    assert was == [] and now[0][4] == D("10000.01")


def block(k, name="Furniture and fittings 10%"):
    b = Books(Book.objects.get(pk=k["book"].pk))
    return taxaudit.worked(b, START, dt.date(2027, 3, 31)).get(name)


def asset(k, name, cost, used, **data):
    acc = k["book"].account_set.filter(type="Fixed Asset").first()
    return Asset.objects.create(book=k["book"], **{f: acc for f in ("account", "accumulated", "expense")}, key=name, name=name, status="Active", date=used, cost=D(cost), data={"block": "Furniture and fittings 10%", "bought": str(used), "use": str(used), **data})


def test_a_block_takes_half_the_rate_below_180_days(kaveri):
    Asset.objects.filter(book=kaveri["book"]).delete()
    post(kaveri, do="blocks", y="2026-27", v={"Furniture and fittings 10%": "100000"})
    asset(kaveri, "early", "20000", dt.date(2026, 10, 3))  # 180 days to 31 March, both days counted
    asset(kaveri, "late", "10000", dt.date(2026, 10, 4))
    x = block(kaveri)

    assert (x["open"], x["full"], x["half"]) == (D(100000), D(20000), D(10000))
    assert x["dep"] == D("12500.00") and x["close"] == D("117500.00")


def test_a_sale_comes_off_the_block_and_too_much_is_a_gain(kaveri):
    Asset.objects.filter(book=kaveri["book"]).delete()
    post(kaveri, do="blocks", y="2026-27", v={"Furniture and fittings 10%": "100000"})
    asset(kaveri, "kept", "10000", dt.date(2026, 5, 1))
    old = asset(kaveri, "sold", "50000", dt.date(2025, 5, 1), gone="2026-08-01", price="40000")
    x = block(kaveri)
    assert x["dep"] == D("7000.00") and not x["gain"]

    Asset.objects.filter(pk=old.pk).update(data={**old.data, "price": "150000"})
    x = block(kaveri)
    assert x["dep"] == 0 and x["gain"] == D("-40000") and x["close"] == 0


def test_the_next_year_begins_with_the_value_at_the_end(kaveri):
    Asset.objects.filter(book=kaveri["book"]).delete()
    post(kaveri, do="blocks", y="2026-27", v={"Furniture and fittings 10%": "100000"})
    b = Books(Book.objects.get(pk=kaveri["book"].pk))

    assert taxaudit.worked(b, dt.date(2027, 4, 1), dt.date(2028, 3, 31))["Furniture and fittings 10%"]["open"] == D("90000.00")


def test_an_article_cannot_change_the_values(kaveri):
    kaveri["api"].force_authenticate(kaveri["people"]["preparer"])
    r = kaveri["api"].post(kaveri["url"], {"do": "blocks", "y": "2026-27", "v": {}}, format="json")
    assert r.status_code in (403, 404)
