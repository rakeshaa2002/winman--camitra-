"""The inbox with its reader, folders with rights, step 21 of the brief, and the weekly time log."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.accounting import billread
from apps.accounting.books import Books
from apps.accounting.models import Book, Document, Paper, Simple
from test_accounting_steps import Desk, desk, people  # noqa: F401

pytestmark = pytest.mark.django_db


def pdf_of(lines, table=None):
    """A small PDF with text, made of nothing but its own syntax."""
    y, out = 800, []
    for t in lines:
        out.append(f"BT /F1 10 Tf 40 {y} Td ({t.replace('(', '[').replace(')', ']')}) Tj ET")
        y -= 16
    for r, row in enumerate(table or []):
        for c, t in enumerate(row):
            out.append(f"{40 + c * 90} {y - 4} 90 16 re S BT /F1 9 Tf {44 + c * 90} {y} Td ({t}) Tj ET")
        y -= 16
    body = "\n".join(out)
    parts = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>", "<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
             f"<</Length {len(body)}>>\nstream\n{body}\nendstream", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    data, at = "%PDF-1.4\n", []
    for n, p in enumerate(parts):
        at.append(len(data))
        data += f"{n + 1} 0 obj\n{p}\nendobj\n"
    x = len(data)
    data += f"xref\n0 {len(parts) + 1}\n0000000000 65535 f \n" + "".join(f"{a:010d} 00000 n \n" for a in at) + f"trailer<</Size {len(parts) + 1}/Root 1 0 R>>\nstartxref\n{x}\n%%EOF"
    return data.encode("latin-1")


BILL = ["Mysuru Hardware", "TAX INVOICE", "GSTIN {gstin}", "Invoice No: MH/401   Invoice Date: 30-12-2026", "Bill to: Kaveri"]
SUMS = ["Taxable Value 6,200.00", "CGST 9% 558.00", "SGST 9% 558.00", "Grand Total Rs. 7,316.00"]


def up(desk, data, name="bill.pdf", status=200, **x):  # noqa: F811
    r = desk.api.post(f"{desk.base}upload", {"file": SimpleUploadedFile(name, data), **x}, format="multipart")
    assert r.status_code == status, r.content[:300]
    return r.json()


def inbox(desk, tab="Inbox", **q):  # noqa: F811
    return desk.get("documents?" + "&".join(f"{k}={v}" for k, v in {"tab": tab, **q}.items()))


def do(desk, what, key="", v=None, status=200):  # noqa: F811
    return desk.post("documents", {"do": what, "key": key, "v": v}, status)


def test_a_bill_is_read_checked_and_saved_with_its_paper(desk):  # noqa: F811
    b = Books(desk.book)
    vendor = b.parties["v2"]
    data = pdf_of([t.format(gstin=vendor.gstin) for t in BILL] + SUMS)
    got = up(desk, data)
    assert got["files"][0]["read"] and not got["twice"]
    row = next(r for r in inbox(desk)["rows"] if r["name"] == "bill.pdf")
    assert row["state"] == "Processed" and row["read"] == [vendor.name, "No. MH/401 | 30-Dec-2026 | \u20b97,316.00"] and not row["twin"], row
    # the same content under another name is not taken again
    again = up(desk, data, "copy.pdf")
    assert not again["files"] and "is here already: bill.pdf" in again["twice"][0]
    desk.form("bills", f"scan={row['key']}")
    s = desk.got["s"]
    assert s["v"]["Vendor Name"] == "v2" and s["v"]["Bill#"] == "MH/401" and s["v"]["Bill Date"] == "2026-12-30"
    assert desk.got["form"]["paper"]["show"] == "pdf" and "Check it before you save" in desk.got["form"]["hint"]
    assert not Document.objects.filter(book=desk.book, number="MH/401").exists()  # the reader alone posts nothing
    assert "the account" in desk.got["form"]["paper"]["unsure"]  # this vendor sold only goods of the stock until now
    desk.line(0, acc="cogs")
    saved = desk.save("Save as Open")
    d = Document.objects.get(book=desk.book, number="MH/401")
    assert str(d.total) == "7316.00" and d.key == saved["key"]
    p = Paper.objects.get(book=desk.book, key=row["key"])
    assert p.document == d and p.status == "Done" and row["key"] not in [r["key"] for r in inbox(desk)["rows"]]
    assert f"bills/{d.key}" in [r.get("go") for r in inbox(desk, "All Files")["rows"]]
    assert "belongs to an entry already" in desk.get(f"form/bills?scan={row['key']}", 400)["detail"]
    # the same number again, in another file: said in the inbox and on the form
    up(desk, pdf_of([t.format(gstin=vendor.gstin) for t in BILL] + SUMS + ["second print"]), "b2.pdf")
    assert "in the books already" in next(r for r in inbox(desk)["rows"] if r["name"] == "b2.pdf")["twin"]


def test_what_is_not_sure_is_named(desk):  # noqa: F811
    b = Books(desk.book)
    r = billread.understood(b, "New Shop\nBill No. 77\nSub Total 1,000.00\nIGST 180.00\nTotal 1,500.00", [])
    assert r["party"] == "" and r["who"] == "New Shop" and r["no"] == "77" and r["gst"] == "18"
    assert {"the vendor, who is not in the books", "the date", "the amounts", "the account"} == set(r["unsure"].replace("vendor, who", "vendor; who").replace("; who", ", who").split(", ")) or all(
        x in r["unsure"] for x in ("the vendor", "the date", "the amounts", "the account"))
    item = next(i for i in b.items.values() if i.active)
    r = billread.understood(b, "x", [[["Description", "HSN", "Qty", "Rate", "GST %", "Amount"], [item.name, "9403", "2 Nos", "1,500.00", "18%", "3,000.00"], ["Freight", "9965", "1", "200", "18", "200"], ["Total", "", "", "", "", "3,200"]]])
    assert [(l.get("item"), l["qty"], l["rate"], l["gst"]) for l in r["lines"]] == [(item.key, "2", "1500", "18"), (None, "1", "200", "18")] and r["amt"] == "3200"
    photo = up(desk, b"\x89PNG\r\n\x1a\n123", "photo.png")["files"][0]
    assert not photo["read"]
    broken = up(desk, b"%PDF-1.4 broken", "broken.pdf")["files"][0]
    assert not broken["read"]
    desk.form("expenses", f"scan={photo['key']}")
    assert "Type it by hand" in desk.got["form"]["hint"] and desk.got["form"]["paper"]["show"] == "img"


def test_folders_attach_and_rights(desk, people):  # noqa: F811
    k = up(desk, b"\x89PNG\r\n\x1a\nabc", "deed.png")["files"][0]["key"]
    w = do(desk, "New Folder")["win"]
    me = people["partner"].pk
    assert [f["l"] for f in w["fields"]][:2] == ["Folder Name", "Folder Permission"]
    assert "Tick at least one" in do(desk, "New Folder", v={"n": "Deeds", "p": "Only chosen users"}, status=400)["detail"]
    do(desk, "New Folder", v={"n": "Deeds", "p": "Only chosen users", f"u{me}": True})
    assert "there already" in do(desk, "New Folder", v={"n": "deeds"}, status=400)["detail"]
    do(desk, "Move to folder", k, {"f": "Deeds"})
    assert k not in [r["key"] for r in inbox(desk)["rows"]] and [r["key"] for r in inbox(desk, "Folders", folder="Deeds")["rows"]] == [k]
    other = Desk(people["manager"], desk.book)
    assert "Deeds" not in [r["key"] for r in inbox(other, "Folders")["rows"]] and k not in [r["key"] for r in inbox(other, "All Files")["rows"]]
    other.get("documents?tab=Folders&folder=Deeds", 400)
    assert other.api.get(f"{desk.base}file/{k}").status_code == 404 and desk.api.get(f"{desk.base}file/{k}").status_code == 200
    do(other, "Move to folder", k, {"f": "Bank"}, 400)
    assert "Move them" in do(desk, "Delete Folder", "Deeds", status=400)["detail"]
    do(desk, "Edit Folder", "Deeds", {"n": "Old deeds", "p": "All users with permission"})
    assert [r["key"] for r in inbox(other, "Folders", folder="Old deeds")["rows"]] == [k]
    w = do(desk, "Attach to an entry", k)["win"]
    d = Document.objects.get(book=desk.book, key=w["table"]["rows"][0]["key"])
    assert "Tick one" in do(desk, "Attach to an entry", k, {"keys": []}, 400)["detail"]
    do(desk, "Attach to an entry", k, {"keys": [d.key]})
    assert Paper.objects.get(book=desk.book, key=k).document == d
    do(desk, "Back to the inbox", k, {}, 400)
    assert [r["v"][0] for r in inbox(desk, "All Files", q="Rent")["rows"]] == ["Rent agreement.pdf"]


def test_step_21(desk):  # noqa: F811
    desk.form("bills", "scan=d1")
    f = desk.got["s"]
    assert (f["v"]["Vendor Name"], f["v"]["Bill#"], f["v"]["Bill Date"], f["lines"][0]["item"], f["lines"][0]["qty"], f["lines"][0]["rate"]) == ("v2", "MH/358", "2026-12-29", "CH", "10", "3100")
    desk.save("Save as Open")
    assert str(Document.objects.get(book=desk.book, number="MH/358").total) == "36580.00"
    q = Document.objects.get(book=desk.book, number="QT/26-27/002")
    got = desk.act("quotes", q.key, "Create Invoice")
    desk.form("invoices", got["go"].split("?")[1])
    desk.save("Save and Print", ok=["credit", "stock", "twice"])
    q.refresh_from_db()
    assert q.status == "Invoiced"
    p = Document.objects.get(book=desk.book, number="PO/26-27/001")
    got = desk.act("purchaseorders", p.key, "Convert to Bill")
    desk.form("bills", got["go"].split("?")[1]).type("Bill#", "AP/900")
    desk.save("Save as Open", ok=["stock"])
    p.refresh_from_db()
    assert p.status == "Billed"


def test_the_week(desk, people):  # noqa: F811
    w = desk.get("weekly?week=2026-12-30&user=Asha Menon")
    assert w["said"] == "27-Dec-2026 - 02-Jan-2027" and w["days"][0] == "Sun 27" and w["sum"] == "06:30"
    me = desk.get("weekly")
    assert me["user"] == "Priya" and len(me["rows"]) == 1
    p = Simple.objects.filter(book=desk.book, page="projects").first()
    rows = [{"project": p.name, "task": "Design", "h": ["", "2:30", "1.5", "", "", "", ""]}]
    d = desk.post("weekly", {"do": "draw", "rows": rows})
    assert d["rows"][0]["h"][1:3] == ["02:30", "01:30"] and d["sum"] == "04:00" and len(d["rows"]) == 2
    assert not Simple.objects.filter(book=desk.book, page="timesheet", data__User="Priya").exists()
    assert "1:30 or 1.5" in desk.post("weekly", {"do": "draw", "rows": [{"project": p.name, "task": "Design", "h": ["abc"]}]}, 400)["detail"]
    assert "2 boxes" in desk.post("weekly", {"do": "save", "rows": d["rows"]})["toast"]
    made = Simple.objects.filter(book=desk.book, page="timesheet", data__User="Priya").order_by("date")
    assert [(str(x.date), x.data["Time"], x.status) for x in made] == [("2026-12-28", "02:30", "Unbilled"), ("2026-12-29", "01:30", "Unbilled")]
    d = desk.get("weekly")
    d["rows"][0]["h"][1], d["rows"][0]["h"][2] = "3", ""
    desk.post("weekly", {"do": "save", "rows": d["rows"]})
    assert [(x.data["Time"]) for x in made.all()] == ["03:00"]
    made.update(status="Invoiced")
    d["rows"][0]["h"][1] = "4"
    assert "On an invoice" in desk.post("weekly", {"do": "save", "rows": d["rows"]}, 400)["detail"]
    assert "more than 24" in desk.post("weekly", {"do": "save", "rows": [{"project": p.name, "task": "Meeting", "h": ["25"]}]}, 400)["detail"]
    other = Desk(people["article"], desk.book).get("weekly?user=Priya")
    assert other["user"] == "Rahul" and other["people"] == ["Rahul"]
