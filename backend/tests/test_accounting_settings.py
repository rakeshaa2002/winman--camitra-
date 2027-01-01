"""The settings of the accounting module (brief, Part J) and what each of them changes; the rights tests of P10 call the server directly."""
import datetime as dt
import io
import json
from decimal import Decimal as D

import pytest
from rest_framework.test import APIClient

from apps.accounting import demo, rules, settings as pages, zipped
from apps.accounting.books import Books
from apps.accounting.models import AcMember, AcRole, Book, BookEvent, Document, NumberSeries, PeriodLock, Sent
from apps.accounting.spec import spec
from apps.core.models import User
from test_accounting_books import checks
from test_accounting_steps import Desk, desk, people  # noqa: F401

pytestmark = pytest.mark.django_db


def press(desk, page, do, key="", v=None, status=200, **x):  # noqa: F811
    return desk.post("settings", {"page": page, "do": do, "key": key, "v": v, **x}, status)


def block(got, kind, n=0):
    return [b for b in got["blocks"] if b["b"] == kind][n]


def values(got):
    """What the screen would send back when nothing was changed."""
    v = {}
    for b in got["blocks"]:
        if b["b"] == "fields" and not b.get("fixed"):
            v.update({f["key"]: f["rows"] if f["k"] == "grid" else f["v"] for f in b["rows"] if f["k"] not in ("show", "grey")})
        if b["b"] == "modules":
            v.update({m["key"]: m["v"] for m in b["rows"]})
        if b["b"] == "grid":
            v[b["key"]] = [{"key": r["key"], "v": r["v"]} for r in b["rows"]]
        if b["b"] == "template":
            v["template"] = b["v"]
        if b["b"] == "roles":
            v.update(role=b["sel"], parts=b["parts"], more=[x for x, on in b["more"] if on], ticks=[x for x, on in b["ticks"] if on])
    return v


def test_every_page_opens_and_saves_what_it_shows(desk):  # noqa: F811
    """Each page of J1 is there, has something on it, and a Save without a change changes nothing in the books."""
    before = {k: v for k, v in Book.objects.get(pk=desk.book.pk).settings.items()}
    first = desk.get("settings")
    names = [n for _, l in first["groups"] for n in l]
    assert set(n for _, l in spec("settings") for n in l) <= set(names)
    for n in names:
        got = desk.get(f"settings?page={n}")
        if got.get("go"):
            continue
        assert got["page"] == n and got["blocks"], n
        if got["save"] and n != "Roles":
            r = press(desk, n, "Save", v=values(got))
            assert "toast" in r, (n, r)
    after = Book.objects.get(pk=desk.book.pk).settings
    assert {k for k in before if str(before[k]).replace("'", "") != str(after.get(k)).replace("'", "")} <= {"modules", "final_format"}, {k: (before[k], after.get(k)) for k in before if before[k] != after.get(k)}
    checks(Books(Book.objects.get(pk=desk.book.pk)))


def change(desk, page, **v):  # noqa: F811
    return press(desk, page, "Save", v={**values(desk.get(f"settings?page={page}")), **v}, ok=["costing", "modules"])


def test_preferences_work(desk):  # noqa: F811
    change(desk, "General", discount="I don't give discounts", salesperson="off", shipping=False, round="No rounding", **{"module:Quotes": False})
    f = desk.form("invoices").got["form"]
    assert "Discount" not in [c["c"] for c in f["table"]["cols"]]
    assert "Salesperson" not in json.dumps(f["sections"])
    assert not {"Discount", "Shipping Charges"} & {r["text"] for r in f["totals"]["rows"]}
    assert "quotes" not in json.dumps(desk.get("frame")["nav"])
    change(desk, "Invoices", edit_sent=False, customer_notes="Come again", terms_text="Pay in 30 days")
    sent = Document.objects.filter(book=desk.book, kind="invoice", status="Sent").first()
    assert "credit note" in desk.get(f"form/invoices?key={sent.key}", 400)["detail"].lower()
    change(desk, "Items", stock_stop="Stop")
    change(desk, "Accountant", journal_twice=True, locked="Ask for the reason")
    assert BookEvent.objects.filter(book=desk.book, action="settings").count() >= 4


def test_wrong_settings_are_refused(desk):  # noqa: F811
    for page, v, text in (("Invoices", {"upi": "no upi"}, "UPI"), ("Invoices", {"tell:invoices": "nobody"}, "mail"), ("Organisation Profile", {"name": ""}, "Name"), ("Organisation Profile", {"tan": "X1"}, "TAN"), ("Organisation Profile", {"state": "07"}, "state"),
                          ("GST Settings", {"gstin": "29ZZZZZ1111A1Z0"}, "PAN"), ("GST Settings", {"composition": True, "comprate": "3"}, "1, 5 or 6"), ("Branding", {"colour": "red"}, "colour"), ("Branding", {"logo": "data:text/html;base64,AAAA"}, "PNG")):
        r = press(desk, page, "Save", v={**values(desk.get(f"settings?page={page}")), **v}, status=400)
        assert text.lower() in r["detail"].lower(), (page, v, r)


def test_opening_balances(desk):  # noqa: F811
    PeriodLock.objects.filter(book=desk.book).delete()
    got = desk.get("settings?page=Opening Balances")
    assert block(got, "ok")
    rows = block(got, "grid")["rows"]
    cash = next(r for r in rows if r["v"][0] == "Petty Cash")
    assert cash["v"][2] == "25000"
    v = values(got)
    next(r for r in v["rows"] if r["key"] == cash["key"])["v"][2] = "26000"
    assert "1,000.00" in press(desk, "Opening Balances", "Save", v=v)["toast"]
    got = desk.get("settings?page=Opening Balances")
    assert "1,000.00" in block(got, "warn")["t"]
    checks(Books(Book.objects.get(pk=desk.book.pk)))
    v = values(got)
    next(r for r in v["rows"] if r["key"] == cash["key"])["v"][3] = "5"
    assert "not both" in press(desk, "Opening Balances", "Save", v=v, status=400)["detail"]


def test_number_series(desk):  # noqa: F811
    got = desk.get("settings?page=Transaction Number Series")
    v = values(got)
    row = next(r for r in v["rows"] if r["key"] == "invoice")
    row["v"][1:3] = ["KAVERI/2026-27/", "0100"]
    assert "GST allows 16" in press(desk, "Transaction Number Series", "Save", v=v, status=400)["detail"]
    row["v"][1:3] = ["KV/26-27/", "100"]
    press(desk, "Transaction Number Series", "Save", v=v)
    assert desk.form("invoices").got["form"]["num"] and "KV/26-27/100" in json.dumps(desk.got)
    row["v"][1:3] = ["KI/26-27/", "022"]
    assert "used already" in press(desk, "Transaction Number Series", "Save", v=v, status=400)["detail"]
    assert NumberSeries.objects.filter(book=desk.book, kind="invoice").count() >= 1


def test_branch_godown_tag_and_own_field(desk):  # noqa: F811
    assert press(desk, "Branches and GSTINs", "New Branch")["win"]["fields"]
    press(desk, "Branches and GSTINs", "New Branch", v={"n": "Mysuru", "g": "", "s": "29", "a": "Devaraja Urs Road"})
    assert "Mysuru" in [r["v"][0] for r in block(desk.get("settings?page=Branches and GSTINs"), "table")["rows"]]
    assert "Mysuru" in Book.objects.get(pk=desk.book.pk).settings["cost_centres"]
    tags = values(desk.get("settings?page=Cost Centres (Reporting Tags)"))
    tags["rows"] = [r for r in tags["rows"] if r["key"] != "Whitefield"]
    assert "stands in entries" in press(desk, "Cost Centres (Reporting Tags)", "Save", v=tags, status=400)["detail"]
    press(desk, "Custom Fields", "New Custom Field", "customers", v={"n": "Birthday", "t": "Date", "o": "", "m": False})
    assert "Birthday" in json.dumps(desk.get("form/customers")["form"])
    press(desk, "Custom Fields", "switch field", "customers:0")
    assert "Birthday" not in json.dumps(desk.get("form/customers")["form"])


def test_template_changes_the_paper(desk):  # noqa: F811
    got = desk.get("settings?page=Invoice Templates")
    t = block(got, "template")
    look = {**t["v"], "title": "INVOICE", "off": ["HSN/SAC", "Logo", "Amount in words", "UPI QR code"], "names": {"Bill To": "Buyer"}, "colour": "#8A1C1C", "size": "A5"}
    p = press(desk, "Invoice Templates", "Preview", v=look)["paper"]
    assert p["title"] == "INVOICE" and "HSN/SAC" not in [c["c"] for c in p["cols"]] and not p["words"] and p["who"][0]["t"] == "Buyer" and p["look"]["size"] == "A5" and p["hsn"] and p["stub"] and "PAN" in json.dumps(p["orglines"])
    assert all(len(r["v"]) == len(p["cols"]) for r in p["rows"] if "v" in r)
    x = Document.objects.filter(book=desk.book, kind="invoice", status="Sent").first()
    assert desk.get(f"print?of=invoices/{x.key}")["papers"][0]["blocks"][0]["title"] == "TAX INVOICE"  # a preview saves nothing
    press(desk, "Invoice Templates", "Save", v={"template": look})
    got = desk.get(f"print?of=invoices/{x.key}&copies=Original for Recipient|Duplicate for Transporter")["papers"]
    assert [p["blocks"][0]["copy"] for p in got] == ["Original for Recipient", "Duplicate for Transporter"] and got[0]["blocks"][0]["title"] == "INVOICE"


def test_ready_rules_for_the_firm_and_for_one_client(desk):  # noqa: F811
    name = "Large bill or new vendor"
    row = lambda: next(r for r in block(desk.get("settings?page=Ready Rules"), "table")["rows"] if r["key"] == name)  # noqa: E731
    assert row()["sw"] and row()["v"][4] == "All clients"
    press(desk, "Ready Rules", "Different for this client", name)
    press(desk, "Ready Rules", "Change the number", name, v={"n": "50000"})
    press(desk, "Ready Rules", "switch rule", name)
    assert not row()["sw"] and row()["v"][3] == "50,000" and row()["v"][4] == "This client"
    press(desk, "Ready Rules", "Same as the firm", name)
    assert row()["sw"] and row()["v"][3] == "1,00,000"


def test_workflow_rule_in_four_steps(desk):  # noqa: F811
    first = press(desk, "Workflow Rules", "New Workflow Rule")["win"]
    v = {f["key"]: f["v"] for f in first["fields"]} | {"n": "Big expense", "m": "Invoice", "t": "Event Based"}
    second = press(desk, "Workflow Rules", "New Workflow Rule", v=v)["win"]
    v = {f["key"]: f["v"] for f in second["fields"]} | {"e": "Created", "f0": "Total", "c0": "is more than", "v0": "1000", "a0": "Email alert", "x0": "boss@example.com"}
    assert press(desk, "Workflow Rules", "New Workflow Rule", v=v)["toast"] == "Rule saved"
    c = next(p for p in Books(desk.book).parties.values() if p.name.startswith("Atlas"))
    desk.form("invoices", **{"Customer Name": c.key}).line(0, item="desk") if "desk" in Books(desk.book).items else desk.form("invoices", **{"Customer Name": c.key}).line(0, item=next(i.key for i in Books(desk.book).items.values() if not i.track))
    desk.line(0, qty="3", rate="9000")
    desk.save("Save and Print", ok=["Not enough stock", "Credit limit"])
    assert Sent.objects.filter(book=desk.book, to="boss@example.com", state="Ready").exists()  # made ready, never sent


def test_mails_wait_for_a_person(desk):  # noqa: F811
    b = Books(Book.objects.get(pk=desk.book.pk))
    rules.ready(b, "Test", "a@example.com", "Hello", "Text", "invoices", "i22")
    got = desk.get("settings?page=Mails")
    row = block(got, "table")["rows"][0]
    assert row["v"][4]["t"] == "Ready to send"
    assert press(desk, "Mails", "Open in the mail program", row["key"])["mailto"].startswith("mailto:a@example.com?subject=Hello")
    assert "Nothing" in json.dumps(block(desk.get("settings?page=Mails"), "table")) or not block(desk.get("settings?page=Mails"), "table")["rows"]


# ------------------------------------------------ people

def test_invite_role_and_password(desk, people):  # noqa: F811
    form = press(desk, "Users", "Invite User")["win"]
    assert form["table"]["rows"]
    r = press(desk, "Users", "Invite User", v={"n": "Asha Rao", "e": "asha@example.com", "r": "Client", "c": "Only assigned clients", "keys": [str(desk.book.pk)]})
    path = r["link"]["path"]
    assert path.startswith("/accounting/invite/")
    u = User.objects.get(email="asha@example.com")
    assert u.role == "outside" and not u.has_usable_password()
    out, url = APIClient(), "/api" + path
    assert out.get(url).json()["username"] == u.username
    assert out.post(url, {"password": "123", "again": "123"}, format="json").status_code == 400
    assert out.post(url, {"password": "River-Stone-88", "again": "River-Stone-88"}, format="json").status_code == 200
    assert out.get(url).status_code == 404  # works once
    u.refresh_from_db()
    assert u.check_password("River-Stone-88")
    # nothing of CA Mitra but these books
    out.force_authenticate(u)
    assert out.get("/api/clients").status_code == 403 and out.get(f"/api/accounting/{desk.book.client_id}/frame").status_code == 200
    press(desk, "Users", "Mark as Inactive", str(u.pk), ok=["off"])
    u.refresh_from_db()
    assert not u.is_active
    assert "never deleted" in json.dumps(press(desk, "Users", "Delete user", str(u.pk)))


def test_own_role(desk, people):  # noqa: F811
    press(desk, "Roles", "New Role", v={"n": "Sales clerk", "d": "Only invoices", "c": "Senior"})
    got = desk.get("settings?page=Roles&role=Sales clerk")
    v = values(got)
    for p in v["parts"]:
        for r in p["rows"]:
            r["on"] = [p["part"] in ("Sales", "Contacts") and c in ("View", "Create") for c in p["cols"]]
    press(desk, "Roles", "Save", v={**v, "more": [], "ticks": []})
    AcMember.objects.filter(user=people["article"]).delete()
    AcMember(user=people["article"], book=desk.book, role="Sales clerk").save()
    clerk = Desk(people["article"], desk.book)
    clerk.get("list/invoices")
    clerk.get("list/bills", 403), clerk.get("settings", 403), clerk.get("reports/pl", 403)
    x = Document.objects.filter(book=desk.book, kind="invoice", status="Sent").first()
    clerk.post(f"act/invoices/{x.key}", {"do": "Void"}, 403)
    assert "ready role" in press(desk, "Roles", "Save", v={**v, "role": "Manager"}, status=400)["detail"].lower()
    assert AcRole.objects.get(name="Sales clerk").rights["Sales"] == "vc"


def test_only_assigned_customers(desk, people):  # noqa: F811
    AcRole(firm_id=desk.book.firm_id, name="Own customers", rights={"all": "vce"}, more=[], ticks=spec("ticks")[:1]).save()
    AcMember.objects.filter(user=people["article"]).delete()
    AcMember(user=people["article"], book=desk.book, role="Own customers").save()
    b = Books(desk.book)
    mine = next(p for p in b.parties.values() if p.kind == "c" and Document.objects.filter(party=p, kind="invoice").exists())
    other = next(p for p in b.parties.values() if p.kind == "c" and p.pk != mine.pk and Document.objects.filter(party=p, kind="invoice").exists())
    name = people["article"].get_full_name() or people["article"].username
    desk.post(f"act/customers/{mine.key}", {"do": "Assign Owner", "v": {"o": name}})
    me = Desk(people["article"], desk.book)
    assert [r["id"] for r in me.get("list/customers")["rows"]] == [mine.key]
    want = set(Document.objects.filter(party=mine, kind="invoice").values_list("key", flat=True))
    got = me.get("list/invoices?view=All Invoices")
    assert set(got["ids"]) <= want and got["ids"]
    hidden = Document.objects.filter(party=other, kind="invoice").first().key
    me.get(f"record/invoices/{hidden}", 404), me.get(f"print?of=invoices/{hidden}", 404), me.get(f"record/customers/{other.key}", 404)
    me.get("reports/pl", 403), me.get("list/journals", 403)
    assert other.key not in [i[0] for i in me.get("pick/party?of=customer")["items"]]


def test_rights_called_directly(desk, people):  # noqa: F811
    """P10."""
    article, x = Desk(people["article"], desk.book), Document.objects.filter(book=desk.book, kind="invoice", status="Sent").first()
    for page in ("Organisation Profile", "Users", "Ready Rules", "Data Backup"):
        article.get(f"settings?page={page}", 403)
        article.post("settings", {"page": page, "do": "Save", "v": {}}, 403)
    article.post("locking", {"do": "Unlock", "part": "Sales", "v": {"why": "please"}}, 403)
    wait = Document.objects.filter(book=desk.book, status="Pending Approval").first()
    article.post(f"act/invoices/{wait.key}" if wait.kind == "invoice" else f"act/bills/{wait.key}", {"do": "Approve"}, 403)
    other = Book.objects.filter(firm_id=desk.book.firm_id).exclude(pk=desk.book.pk).first() or demo.load(desk.book.firm, "nandi")
    AcMember.objects.filter(user=people["article"]).delete()
    AcMember(user=people["article"], book=desk.book, role="Article").save()
    Desk(people["article"], other).get("frame", 404)  # only his clients
    AcMember.objects.filter(user=people["article"]).update(role="Client")
    client = Desk(people["article"], desk.book)
    client.get("list/invoices"), Desk(people["article"], other).get("list/invoices", 404), client.get("settings?page=Users", 403)
    AcMember.objects.filter(user=people["article"]).update(role="Timesheet staff")
    clock = Desk(people["article"], desk.book)
    clock.get("list/timesheet")
    for path in ("list/invoices", "list/bills", "reports/pl", "bank", "list/journals", "list/customers", f"record/invoices/{x.key}", "gst", "tds", "documents", "locking", "voucher", "fx"):
        clock.get(path, 403)
    assert [n["text"] for n in clock.get("frame")["nav"]] == ["Time Tracking"]


def test_approval_kinds(desk, people):  # noqa: F811
    b = Books(desk.book)
    sale = next(i.key for i in b.items.values() if not i.track)
    cust = next(p.key for p in b.parties.values() if p.kind == "c" and p.treatment.startswith("Registered"))

    def make(who, rate="1000"):
        d = Desk(who, desk.book)
        d.form("invoices", **{"Customer Name": cust}).line(0, item=sale, qty="1", rate=rate)
        button = next(x["do"] for x in d.got["form"]["buttons"] if x.get("main"))
        return Document.objects.get(book=desk.book, kind="invoice", key=d.save(button, ok=["Credit limit", "Not enough stock"])["key"])

    def kind(**k):
        v = values(desk.get("settings?page=Approvals"))
        press(desk, "Approvals", "Save", v={**v, **k})
    assert make(people["article"]).status == "Pending Approval"
    first = {f["l"]: f["key"] for f in block(desk.get("settings?page=Approvals"), "fields")["rows"]}["Approval for Sales transactions"]
    kind(**{first: "No Approval"})
    assert make(people["article"]).status == "Sent"
    kind(**{first: "Custom Approval"}, own=[{"key": "", "v": ["Sales transactions", "Amount", "is more than", "50000", "Partner"]}])
    assert make(people["article"]).status == "Sent" and make(people["article"], "60000").status == "Pending Approval"


def test_backup(desk, people):  # noqa: F811
    assert "10" in press(desk, "Data Backup", "Make a backup", v={"p": "short", "q": "short"}, status=400)["detail"]
    r = press(desk, "Data Backup", "Make a backup", v={"p": "River-Stone-88", "q": "River-Stone-88"})
    f = desk.api.post(desk.base + r["download"])
    assert f.status_code == 200
    data = f.content
    names = zipped.opened(data, "River-Stone-88")
    assert any("Trial" in n for n in names) and any(n.startswith("Lists/Invoices") for n in names)
    with pytest.raises(Exception):
        zipped.opened(data, "another-password")
    assert b"Hills and Valley" not in data
    Desk(people["article"], desk.book).post(r["download"], {}, 403)
    assert BookEvent.objects.filter(book=desk.book, text__icontains="backup").exists()


def test_daily_makes_ready_and_sends_nothing(desk):  # noqa: F811
    b = Books(Book.objects.get(pk=desk.book.pk))
    made = rules.daily(b)
    assert made and not Sent.objects.filter(book=desk.book, state="Sent", kind__in=("Reminder",)).exists()
    again = rules.daily(Books(Book.objects.get(pk=desk.book.pk)))
    assert again == 0, "the second run of a day makes nothing new"


def test_remove_the_demo_client(desk):  # noqa: F811
    assert press(desk, "Organisation Profile", "Remove the demo client")["ask"]["code"] == "gone"
    Book.objects.filter(pk=desk.book.pk).update(demo="")
    assert "demo" in press(desk, "Organisation Profile", "Remove the demo client", ok=["gone"], status=400)["detail"]
    Book.objects.filter(pk=desk.book.pk).update(demo="kaveri")
    assert press(desk, "Organisation Profile", "Remove the demo client", ok=["gone"])["go"] == "/accounting"
    assert not Book.objects.filter(pk=desk.book.pk).exists()
