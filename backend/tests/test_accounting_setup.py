"""Setting up the books of a client (brief, K1), and every page of books that are still empty."""
import datetime as dt

import pytest
from rest_framework.test import APIClient

from apps.accounting.models import Account, AcMember, Book
from apps.accounting.spec import spec
from apps.core import statuses
from apps.core.models import Client, Firm, User
from apps.gst.gstin import check_character

pytestmark = pytest.mark.django_db
PAN = "AAAFT1234K"


def gstin(state="29", pan=PAN):
    return (g := f"{state}{pan}1Z") + check_character(g)


@pytest.fixture
def office():
    f = Firm.objects.create(name="New and Co")
    people = {r: User.objects.create_user(f"{r}@new.test", password="x", firm=f, role=r) for r in ("partner", "reviewer", "preparer")}
    c = Client.objects.create(firm=f, name="Tunga Traders", pan=PAN, assessee_status=statuses.FIRM, date_of_birth=dt.date(2020, 1, 1), address="1 Main Road, Mysuru")
    return {"firm": f, "client": c, **people}


def api(user):
    a = APIClient()
    a.force_authenticate(user)
    return a


def values(**x):
    state = next(s for s in spec("lists")["state"]["v"] if s.startswith("29")) if isinstance(spec("lists")["state"], dict) else next(s for s in spec("lists")["state"] if s.startswith("29"))
    return {"start": "2026-04-01", "btype": "Partnership Firm", "state": state, "gst": "Yes", "gstin": gstin(), "tds": "No", **x}


def make(office, who="partner", status=200, ok=(), modules=("Inventory", "Fixed Assets"), **x):
    r = api(office[who]).post("/api/accounting/new", {"client": office["client"].pk, "v": values(**x), "modules": list(modules), "ok": list(ok)}, format="json")
    assert r.status_code == status, r.content[:400]
    return r.json()


def test_the_client_record_fills_the_first_step(office):
    d = api(office["partner"]).get(f"/api/accounting/new?client={office['client'].pk}").json()
    v = {f["key"]: f["v"] for part in d["fields"] for f in part}
    assert v["btype"] == "Partnership Firm" and v["addr"] == "1 Main Road, Mysuru" and v["start"] == "2026-04-01"
    assert [c[1] for c in d["clients"]] == ["Tunga Traders"] and len(d["modules"]) == 12


def test_the_books_are_made_with_the_ready_chart(office):
    a = make(office)
    book = Book.objects.get(client=office["client"])
    assert a["client"] == office["client"].pk and len(a["first"]) == 5
    assert Account.objects.filter(book=book).count() == len(spec("accounts"))
    on = set(Account.objects.filter(book=book, active=True).values_list("key", flat=True))
    assert {"partcap", "partcur"} <= on and not {"capital", "owner", "drawings"} & on
    assert book.settings["modules"] == {m[0]: m[0] in ("Inventory", "Fixed Assets") for m in spec("modules")}
    assert "has books already" in make(office, status=400)["detail"]


@pytest.mark.parametrize("wrong, said", [({"gstin": gstin()[:-1] + "#"}, "GSTIN"), ({"gstin": gstin(pan="AAAFT1234L")}, "PAN of the client"), ({"gstin": gstin("27")}, "state"), ({"btype": "Shop"}, "business type"),
                                         ({"composition": True}, "composition"), ({"tds": "Yes", "tan": "12"}, "TAN"), ({"start": ""}, "start date")])
def test_wrong_answers_are_refused(office, wrong, said):
    assert said in make(office, status=400, **wrong)["detail"]
    assert not Book.objects.exists()


def test_another_first_day_is_asked(office):
    assert make(office, start="2026-07-01")["ask"]["code"] == "start"
    make(office, start="2026-07-01", ok=["start"])


def test_who_may_set_up(office):
    make(office, who="preparer", status=403)
    other = Firm.objects.create(name="Other")
    o = {**office, "partner": User.objects.create_user("o@new.test", password="x", firm=other, role="partner")}
    make(o, status=404)
    AcMember.objects.create(user=office["reviewer"], book=None, role="Senior")
    make(office, who="reviewer")


def test_every_page_of_empty_books_opens(office):
    make(office, modules=[m[0] for m in spec("modules")])
    a, at = api(office["partner"]), f"/api/accounting/{office['client'].pk}/"
    urls = ["frame", "home", "bank", "bank/rules", "fx", "locking", "gst", "tds", "yearend", "documents", "weekly", "reports", "voucher", *(f"final?tab={t}" for t in ("bs", "pl", "cf", "notes", "map")),
            *(f"list/{p}" for p in spec("pages")), *(f"form/{p}" for p in spec("pages") if p not in ("eway", "boe"))]
    groups = a.get(at + "reports").json()
    keys = [r[1] for _, l in groups["groups"] for r in l]
    assert len(keys) > 60
    bad = {}
    for u in [*urls, *(f"reports/{k}" for k in keys)]:
        r = a.get(at + u)
        if r.status_code != 200:
            bad[u] = (r.status_code, r.content[:160])
    menu = a.get(at + "settings").json()
    for name in [x for _, l in menu["groups"] for x in l]:
        r = a.get(at + "settings", {"page": name})
        if r.status_code != 200:
            bad["settings " + str(name)] = (r.status_code, r.content[:160])
    assert not bad, "\n".join(f"{k}: {v}" for k, v in bad.items())


def test_the_demo_clients_are_added_with_one_button(office):
    """Once each, by a person who may set up books, and a demo client that was taken away can come back."""
    from apps.accounting import demo
    a = api(office["partner"])
    assert a.get("/api/accounting").data["demos"] == 2
    r = api(office["preparer"])
    assert r.get("/api/accounting").data["demos"] == 0 and r.post("/api/accounting/demo").status_code == 403 and not Book.objects.exists()
    made = a.post("/api/accounting/demo", {}, format="json")
    assert made.status_code == 200 and len(made.data["made"]) == 2, made.content
    page = a.get("/api/accounting").data
    assert page["demos"] == 0 and len(page["rows"]) == 2 and all(x["demo"] for x in page["rows"])
    assert a.post("/api/accounting/demo", {}, format="json").data["made"] == [] and Book.objects.count() == 2
    demo.remove(Book.objects.get(demo="nandi"))
    assert a.get("/api/accounting").data["demos"] == 1
    assert len(a.post("/api/accounting/demo", {}, format="json").data["made"]) == 1
    assert not Book.objects.exclude(firm=office["firm"]).exists() and Client.objects.filter(pk=office["client"].pk).exists()
