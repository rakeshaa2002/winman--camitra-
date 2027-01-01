"""The portals (brief, I6): a customer with a link, and our client with a login. Each refusal is asked from the server directly."""
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounting.books import Books
from apps.accounting.models import AcMember, BankLine, Book, BookEvent, Document, Entry, Paper, Party, Sent
from apps.core.models import User
from test_accounting_books import checks
from test_accounting_steps import Desk, desk, people  # noqa: F401

pytestmark = pytest.mark.django_db
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


class Guest:
    def __init__(self, path):
        self.url, self.api = "/api/accounting" + path, APIClient()

    def get(self, status=200, **q):
        r = self.api.get(self.url, q)
        assert r.status_code == status, r.content[:600]
        return json.loads(r.content)

    def do(self, status=200, **v):
        r = self.api.post(self.url, v)
        assert r.status_code == status, r.content[:600]
        return json.loads(r.content)


def party(desk, name):  # noqa: F811
    return Party.objects.get(book=desk.book, name=name)


def door(desk, name, days="30 days"):  # noqa: F811
    r = desk.act("customers", party(desk, name).key, "Configure Customer Portal", {"on": True, "m": "a@example.com", "link": True, "days": days})
    return Guest(r["link"]["path"])


def quote_of(desk):  # noqa: F811
    q = Document.objects.filter(book=desk.book, kind="quote").first()
    q.status, q.data = "Sent", {**q.data, "exp": "2099-03-31"}
    q.data.pop("made", None)
    q.save()
    return q


def test_a_customer_sees_only_the_own_documents(desk):  # noqa: F811
    d = next(x for x in Document.objects.filter(book=desk.book, kind="invoice").exclude(status__in=("Draft", "Void", "Pending Approval")).select_related("party"))
    g = door(desk, d.party.name)
    got = g.get()
    assert got["tab"] == "invoices" and d.number in json.dumps(got["rows"]) and got["party"] == d.party.name
    own = {x.number for x in Document.objects.filter(book=desk.book, party=d.party)}
    assert {r["v"][1] for r in got["rows"]} <= own
    one = g.get(doc=d.key)
    assert one["blocks"][0]["b"] == "paper" and not one["accept"]
    other = Document.objects.filter(book=desk.book, kind="invoice").exclude(party=d.party).first()
    g.get(404, doc=other.key)
    bill = Document.objects.filter(book=desk.book, kind="bill").first()
    g.get(404, doc=bill.key)
    draft = Document.objects.filter(book=desk.book, kind="invoice", party=d.party).first()
    was, draft.status = draft.status, "Draft"
    draft.save()
    g.get(404, doc=draft.key)
    draft.status = was
    draft.save()
    assert g.get(tab="statement")["blocks"][0]["title"] == "Statement of Accounts"
    # a look is written down once, with the name of the customer
    g.get(doc=d.key)
    assert BookEvent.objects.filter(book=desk.book, action="portal", text=f"Looked at {d.number}").count() == 1
    assert [d.party.name, f"Looked at {d.number}"] in [r[1:] for r in Book.objects.get(pk=desk.book.pk).settings["portal"]]
    checks(Books(Book.objects.get(pk=desk.book.pk)))


def test_the_link_dies(desk):  # noqa: F811
    name = Document.objects.filter(book=desk.book, kind="invoice").first().party.name
    old = door(desk, name)
    new = door(desk, name)
    old.get(404)
    new.get()
    Guest(new.url.removeprefix("/api/accounting") + "x").get(404)
    desk.act("customers", party(desk, name).key, "Configure Customer Portal", {"on": False})
    new.get(404)
    desk.act("customers", party(desk, name).key, "Configure Customer Portal", {"on": True})
    new.get(404)  # switched on again: the old link stays dead


def test_a_quote_is_accepted_or_declined(desk):  # noqa: F811
    q = quote_of(desk)
    g = door(desk, q.party.name)
    assert g.get(tab="quotes")["rows"] and g.get(doc=q.key)["accept"]
    q.refresh_from_db()
    assert q.status == "Customer Viewed"
    desk.post("settings", {"page": "Quotes", "do": "Save", "v": {**{f["key"]: f["v"] for b in desk.get("settings?page=Quotes")["blocks"] if b["b"] == "fields" for f in b["rows"] if f["k"] not in ("show", "grey")}, "accepted": "No"}})
    assert "declined" in g.do(do="decline", key=q.key, text="Too dear")["toast"]
    q.refresh_from_db()
    assert q.status == "Declined" and q.data["declined"] == "Too dear"
    assert not g.get(doc=q.key)["accept"]
    g.do(400, do="accept", key=q.key)
    assert any("Too dear" in f["text"] for f in desk.get(f"record/quotes/{q.key}")["flags"])
    told = Sent.objects.filter(book=desk.book, kind="Customer portal").last()
    assert told.subject.startswith(q.party.name) and told.page == "quotes" and told.key == q.key
    # accepted: the invoice is made as the settings say
    q = quote_of(desk)
    b = Book.objects.get(pk=desk.book.pk)
    b.settings = {**b.settings, "accepted": "Create draft invoices automatically"}
    b.save()
    n = Document.objects.filter(book=b, kind="invoice").count()
    g.do(do="accept", key=q.key)
    q.refresh_from_db()
    said = list(Sent.objects.filter(book=b, kind="Invoice of an accepted quote").values_list("subject", flat=True))
    assert not said, said
    assert q.status == "Invoiced" and Document.objects.filter(book=b, kind="invoice").count() == n + 1


def test_comments_and_files(desk):  # noqa: F811
    d = Document.objects.filter(book=desk.book, kind="invoice").exclude(status__in=("Draft", "Void", "Pending Approval")).first()
    g = door(desk, d.party.name)
    desk.post(f"comment/invoices/{d.key}", {"text": "Only for the office"})
    desk.post(f"comment/invoices/{d.key}", {"text": "We have sent the goods", "out": 1})
    g.do(do="comment", key=d.key, text="Thank you, and <b>when</b>?")
    said = g.get(doc=d.key)["comments"]
    assert [c["text"] for c in said] == ["We have sent the goods", "Thank you, and <b>when</b>?"] and said[1]["who"] == d.party.name
    g.do(400, do="comment", key=d.key, text="  ")
    before = Entry.objects.filter(book=desk.book).count()
    assert "have your file" in g.do(do="upload", file=SimpleUploadedFile("bill.pdf", PDF))["toast"]
    p = Paper.objects.filter(book=desk.book).latest("id")
    assert p.by == f"Portal, {d.party.name}"[:60] and p.document_id is None and Entry.objects.filter(book=desk.book).count() == before
    assert "already" in g.do(do="upload", file=SimpleUploadedFile("again.pdf", PDF))["toast"]
    g.do(400, do="upload", file=SimpleUploadedFile("bad.exe", b"MZ123"))
    g.do(400, do="upload", file=SimpleUploadedFile("not.pdf", b"MZ123456789"))
    b = Book.objects.get(pk=desk.book.pk)
    b.settings = {**b.settings, "portal_set": {"name": "Our shop", "banner": "Hello", "accept": False, "upload": False, "statement": False, "tell": False}}
    b.save()
    got = g.get()
    assert got["client"] == "Our shop" and got["banner"] == "Hello" and not {"files", "statement"} & {k for k, _ in got["tabs"]}
    g.do(400, do="upload", file=SimpleUploadedFile("c.pdf", PDF + b"2"))


@pytest.fixture
def client(desk, firm):  # noqa: F811
    u = User.objects.create_user("kiran", password="x", firm=firm, role="outside", first_name="Kiran")
    AcMember.objects.create(user=u, book=desk.book, role="Client")
    return Desk(u, desk.book)


def test_the_client_answers_a_question_on_a_bank_line(desk, client):  # noqa: F811
    x = BankLine.objects.filter(book=desk.book, state="un").select_related("account").first()
    desk.post(f"bank/{x.account.key}", {"do": "Save", "keys": [x.key], "v": {"cat": "Suspense", "text": x.text, "question": "What is this?"}})
    mine = client.get("home")["blocks"]["asked"]
    row = next(r for r in mine["rows"] if r["ask"] == "What is this?")
    assert mine["own"] and mine["send"] and not row["said"]
    assert desk.get("home")["blocks"]["asked"]["open"] >= 1
    desk.post("answer", {"id": row["id"], "text": "I am not the client"}, 400)
    client.post("answer", {"id": row["id"], "text": "A loan from my brother"})
    theirs = next(r for r in desk.get("home")["blocks"]["asked"]["rows"] if r["id"] == row["id"])
    assert theirs["said"] == "A loan from my brother" and theirs["go"]
    page, key = theirs["go"].split("/")
    assert any("A loan from my brother" in f["text"] for f in desk.get(f"record/{page}/{key}")["flags"])
    assert any("A loan from my brother" in t for t, _ in desk.get("frame")["notes"])
    checks(Books(Book.objects.get(pk=desk.book.pk)))


def test_what_the_client_enters_waits(desk, client):  # noqa: F811
    b = Books(desk.book)
    c = next(p.key for p in b.parties.values() if p.name == "Coastal Offices")
    client.form("invoices", **{"Customer Name": c}).line(0, item=next(i.key for i in b.items.values() if i.name == "Work Chair"), qty="1")
    got = client.save("Save and Send")
    assert Document.objects.get(book=desk.book, key=got["key"]).status == "Pending Approval"
    client.act("invoices", got["key"], "Approve", status=403)
    client.get("settings", 403)
    assert not Entry.objects.filter(book=desk.book, document__key=got["key"]).exists()


def test_a_report_is_shared_with_the_client(desk, client):  # noqa: F811
    desk.post("reports/pl/do", {"do": "share", "v": {"days": "7 days", "home": True}, "o": {"per": "This Year"}})
    r = client.get("home")["blocks"]["asked"]["reports"]
    assert len(r) == 1 and r[0]["go"].startswith("reports/pl?")
    client.get(r[0]["go"])
    client.post("answer", {"do": "unshare", "go": r[0]["go"]})
    assert not client.get("home")["blocks"]["asked"]["reports"]
