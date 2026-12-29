"""GST Stage 6G, Part E: purchases and the reconciliation (E1 to E4)."""
import io
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from apps.core.models import AuditLog
from apps.gst import reconcile
from apps.gst.models import BOOKS, MATCHED, PENDING, TWOB, YES, GstInwardDocument, GstReconRow, GstReturn

from test_gst_stage0 import DAY, api, api_of, make_reg  # noqa: F401
from test_gst_stage2 import post
from test_gst_stage3 import KUMAR, RAJ, S2B, a_line, both, doc, go, month, ok, rows, say, sheets, step, type_cells, url

pytestmark = pytest.mark.django_db


def of(api, reg, view, m=4):
    return ok(api.get(url(reg, m, view=view)))


def numbers(data) -> list[tuple]:
    return [(r["origin"], r["cells"]["doc_no"]) for r in data["rows"]]


def heads(data) -> list[str]:
    return [c["label"] for c in data["columns"]]


def bring(api, reg, m, expect=200, view=""):
    return ok(api.post(url(reg, m, "/pending", view), {}, format="json"), expect)


def month_of_everything(reg):
    """One of each kind, and a note on either side."""
    both(reg, 4, "M-1"), both(reg, 4, "P-1", cgst=80, books={"cgst": 90}), both(reg, 4, "R-1", rc=True, value=2000, cgst=180)
    doc(reg, S2B, 4, "T-1", cgst=50), doc(reg, S2B, 4, "T-2", cgst=20), doc(reg, BOOKS, 4, "B-1", gstin=RAJ, name="Raj Traders")
    both(reg, 4, "CN-1", kind="CN", value=100, cgst=9), doc(reg, S2B, 4, "DN-1", kind="DN", value=200, cgst=18), doc(reg, S2B, 4, "9911", kind="BOE", gstin="", name="Import of goods", cgst=0, igst=700, state="")


# ---------------------------------------------------------------- E1: one screen, and the list in Others

def test_e1_others_has_a_list(make_reg, api):
    reg = make_reg()
    month_of_everything(reg)
    data = go(api, reg)
    assert [v["label"] for v in data["steps"] + data["views"]] == ["Partially Matched", "2B only (Not in Books)", "Books only (Not in 2B)", "Matched", "ITC Available", "ITC not Available"] and data["tolerance"]["value"] == "1"
    assert [(v["key"], v["label"]) for v in data["others"]] == [("all_2b", "All 2B"), ("register", "Revised Purchase register"), ("all_books", "All Books"), ("pending", "ITC - Pending"), ("all", "All rows")]
    held = rows(reconcile.find(reg, month(4)))
    say(api, reg, 4, held[BOOKS, "B-1"].pk, "Pending"), say(api, reg, 4, held[TWOB, "T-1"].pk, "Yes")

    everything = of(api, reg, "all")
    assert len(everything["rows"]) == GstReconRow.objects.count() == 13 and next(v for v in everything["others"] if v["key"] == "all")["count"] == 9
    for at, r in enumerate(everything["rows"]):  # what belongs together stands together, GSTR-2B above
        if r["origin"] == TWOB and r["partner"]:
            assert everything["rows"][at + 1]["id"] == r["partner"]
    assert numbers(of(api, reg, "pending")) == [(BOOKS, "B-1")] and of(api, reg, "pending")["says"].startswith("Rows marked Pending")
    assert of(api, reg, "nonsense")["view"] == "partial"


def test_e1_the_revised_register_is_the_books_as_they_stand_now(make_reg, api):
    reg = make_reg()
    month_of_everything(reg)
    go(api, reg)
    held = rows(reconcile.find(reg, month(4)))
    say(api, reg, 4, held[TWOB, "T-1"].pk, "Yes"), say(api, reg, 4, held[TWOB, "T-2"].pk, "No"), say(api, reg, 4, held[BOOKS, "M-1"].pk, "No")
    body = ok(api.get(url(reg, 4, f"/rows/{held[BOOKS, 'P-1'].pk}/purchase")))["purchase"]
    ok(api.patch(url(reg, 4, f"/rows/{held[BOOKS, 'P-1'].pk}/purchase"), {**body, "lines": [{**body["lines"][0], "cgst": "80", "sgst": "80"}], "view": "register"}, format="json"))
    data = of(api, reg, "register")
    assert set(numbers(data)) == {(BOOKS, n) for n in ("M-1", "P-1", "R-1", "B-1", "CN-1")} | {(TWOB, "T-1")}  # refusing a credit does not take the purchase out of the books
    assert next(r for r in data["rows"] if r["cells"]["doc_no"] == "P-1")["cells"]["cgst"] == "80.00" and D(data["total"]["total_tax"]) == 2 * (90 + 80 + 180 + 90 - 9 + 50)
    raw = api.get(url(reg, 4, "/excel", "register"))
    page = load_workbook(io.BytesIO(raw.content)).active
    assert page.cell(1, 1).value.endswith("Revised Purchase register") and page.max_row == 3 + 6
    # a purchase of April that is still pending in May is no purchase of May
    say(api, reg, 4, held[BOOKS, "B-1"].pk, "Pending")
    doc(reg, S2B, 5, "MAY-2B"), doc(reg, BOOKS, 5, "MAY-1", gstin=KUMAR, state="27", cgst=0, igst=180)
    go(api, reg, 5)
    assert numbers(of(api, reg, "register", 5)) == [(BOOKS, "MAY-1")] and (BOOKS, "B-1") in numbers(of(api, reg, "all", 5))


# ---------------------------------------------------------------- E2: the columns

COLUMNS = ["Supplier Name", "GSTIN", "Invoice No.", "Invoice Date", "Invoice Value", "Taxable value", "Total tax", "IGST", "Central Tax", "State Tax", "Cess", "State of supply", "ITC Availability", "IGST ITC", "Central Tax ITC", "State Tax ITC", "Cess ITC", "Remarks", "Mismatch Reason",
           "Origin", "Pending row B/F from"]


def test_e2_the_columns_from_left_to_right(make_reg, api):
    reg = make_reg()
    both(reg, 4, "P-1", cgst=80, igst=5, cess=3, books={"cgst": 90}), both(reg, 4, "D-1", gstin=RAJ, books={"no": "D-001"})
    data = go(api, reg)
    assert heads(data)[:len(COLUMNS)] == COLUMNS and data["fixed"] == 3
    of_ = {(r["origin"], r["cells"]["doc_no"]): r["cells"] for r in data["rows"]}
    assert of_[TWOB, "P-1"]["total_tax"] == "168.00" and of_[BOOKS, "P-1"]["total_tax"] == "188.00"
    assert {k: (c["mismatch"], c["origin"]) for k, c in of_.items()} == {(TWOB, "P-1"): ("Tax", "2B"), (BOOKS, "P-1"): ("Tax", "Books"), (TWOB, "D-1"): ("Invoice details", "2B"), (BOOKS, "D-001"): ("Invoice details", "Books")}
    assert D(data["total"]["total_tax"]) == 188 + 188 - 20 + 12  # of the books, where both sides have it


def test_e2_a_remark_stays_with_the_document(make_reg, api):
    reg = make_reg()
    doc(reg, BOOKS, 4, "LATE", gstin=RAJ, name="Raj Traders"), doc(reg, S2B, 4, "T-1")
    go(api, reg)
    held = rows(reconcile.find(reg, month(4)))
    late, only = held[BOOKS, "LATE"], held[TWOB, "T-1"]
    before = reconcile.totals(reconcile.find(reg, month(4)))["total"]
    data = say(api, reg, 4, late.pk, "  Raj files \n on the 25th ", "remarks", view="books")
    assert data["rows"][0]["cells"]["remarks"] == "Raj files on the 25th" and data["rows"][0]["cells"]["availability"] == ""  # a note is no answer
    assert reconcile.totals(reconcile.find(reg, month(4)))["total"] == before
    assert "at most 300" in say(api, reg, 4, late.pk, "x" * 301, "remarks", expect=400)["detail"]
    assert any((x["column"], x["new"]) == ("Remarks", "Raj files on the 25th") and x["what"].startswith("LATE") and x["user"] for x in ok(api.get(url(reg, tail="/log"))))
    # it goes along with a pending row, and from there it is on its own
    say(api, reg, 4, late.pk, "Pending"), say(api, reg, 4, only.pk, "Ask for the bill", "remarks")
    doc(reg, S2B, 5, "X")
    row = next(r for r in go(api, reg, 5, "books")["rows"] if r["cells"]["doc_no"] == "LATE")
    assert row["cells"]["remarks"] == "Raj files on the 25th"
    say(api, reg, 5, row["id"], "Called on 12 June", "remarks"), go(api, reg, 5)
    assert rows(reconcile.find(reg, month(5)))[BOOKS, "LATE"].remarks == "Called on 12 June" and rows(reconcile.find(reg, month(4)))[BOOKS, "LATE"].remarks == "Raj files on the 25th"
    # what was noted on the row of GSTR-2B is on that of the books once the invoice is booked, and the pair has one note
    doc(reg, BOOKS, 4, "T-1")
    pair = go(api, reg, 4, "matched")["rows"]
    assert [(r["origin"], r["cells"]["remarks"]) for r in pair] == [(TWOB, ""), (BOOKS, "Ask for the bill")]
    assert "row of the books" in say(api, reg, 4, pair[0]["id"], "x", "remarks", expect=400)["detail"]


def test_e2_a_remark_on_what_is_gone_is_told(make_reg, api):
    reg = make_reg()
    gone = doc(reg, S2B, 4, "G-1")
    doc(reg, S2B, 4, "X")
    go(api, reg)
    say(api, reg, 4, rows(reconcile.find(reg, month(4)))[TWOB, "G-1"].pk, "Not ours?", "remarks")
    gone.delete()
    assert any("G-1" in t for t in go(api, reg)["told"]) and AuditLog.objects.filter(field__endswith=" remarks", old_value="Not ours?", new_value=None).exists()


def test_e2_a_filed_month_takes_no_remark(make_reg, api):
    reg = make_reg()
    both(reg, 4)
    go(api, reg), ok(api.post(url(reg, tail="/complete"), {}, format="json"))
    GstReturn.objects.filter(registration=reg, form="GSTR3B").update(filed_on=DAY(2025, 5, 20))
    row = rows(reconcile.find(reg, month(4)))[BOOKS, "A-1"].pk
    assert say(api, reg, 4, row, "late", "remarks", expect=400)["code"] == "locked" and bring(api, reg, 4, expect=400)["code"] == "locked"


# ---------------------------------------------------------------- E2: reverse charge has its own table

def test_e2_a_purchase_under_reverse_charge_is_not_entered_in_b2b(make_reg, api):
    reg = make_reg()
    doc(reg, S2B, 4, "RC-07", gstin=RAJ, name="Raj Traders", rc=True), doc(reg, S2B, 4, "N-1")
    imp = sheets(api, reg)
    row = lambda data: data["blocks"][0]["rows"][0]  # noqa: E731
    data = type_cells(api, imp, *a_line("B2B:1", "rc-7", RAJ))
    assert "under reverse charge" in row(data)["problem"] and "B2B-RC" in row(data)["todo"] and data["going"]["fix"] == 1
    assert "not finished" in post(api, imp, "commit", expect=400)["detail"] and not GstInwardDocument.objects.filter(source=BOOKS).exists()
    type_cells(api, imp, *[("B2B:1", c, "") for c in ("counterparty_gstin", "counterparty_name", "doc_no", "doc_date", "gst_rate", "taxable_value", "cgst", "sgst")])
    data = type_cells(api, imp, *a_line("B2BRC:1", "RC-07", RAJ), tab="B2BRC")
    assert row(data)["problem"] == ""
    # a rate and no tax: either the tax is missing, or the client pays it
    data = type_cells(api, imp, *a_line("B2B:2", "N-1", tax=""))
    assert row(data)["problem"] == "18%, but no tax on it." and "B2B-RC" in row(data)["todo"]
    assert row(type_cells(api, imp, ("B2B:2", "cgst", "90")))["problem"] == ""
    data = type_cells(api, imp, *a_line("B2BRC:2", "RC-08", RAJ, tax=""), tab="B2BRC")
    assert [r["problem"] for r in data["blocks"][0]["rows"]] == ["", ""]
    post(api, imp, "commit")
    assert {d.doc_no: d.reverse_charge for d in GstInwardDocument.objects.filter(source=BOOKS)} == {"RC-07": True, "RC-08": True, "N-1": False}
    assert rows(reconcile.start(reg, month(4))[0])[BOOKS, "RC-07"].status == MATCHED


def test_e2_the_number_of_another_year_is_another_invoice(make_reg, api):
    reg = make_reg()
    doc(reg, S2B, 4, "7", gstin=RAJ, rc=True, day=DAY(2025, 3, 30))
    data = type_cells(api, sheets(api, reg), *a_line("B2B:1", "7", RAJ))
    assert data["blocks"][0]["rows"][0]["problem"] == ""


# ---------------------------------------------------------------- E3: notes received

def test_e3_the_notes_have_a_table_of_their_own(make_reg, api):
    reg = make_reg()
    month_of_everything(reg)
    go(api, reg)
    data = of(api, reg, "notes")
    assert [h for h in heads(data) if h != "ITC Availability"] == ["Supplier Name", "GSTIN", "Type of document", "Note No.", "Note Date", "Note Value", "Taxable value", "IGST", "Central Tax", "State Tax", "Cess", "IGST ITC", "Central Tax ITC", "State Tax ITC", "Cess ITC", "Supply Type", "Remarks", "Origin"]
    assert numbers(data) == [(TWOB, "CN-1"), (BOOKS, "CN-1"), (TWOB, "DN-1")]  # no invoice, no bill of entry, whatever they are matched with
    assert [r["cells"]["doc_kind"] for r in data["rows"]] == ["Credit note", "Credit note", "Debit note"] and data["notes"]["count"] == 2 and data["notes"]["open"] == 2
    data = say(api, reg, 4, data["rows"][2]["id"], "10", "cgst", view="notes")
    assert (data["rows"][2]["cells"]["availability"], data["rows"][2]["cells"]["itc_cgst"], data["rows"][2]["cells"]["itc_sgst"]) == (YES, "10.00", "10.00") and data["notes"]["open"] == 1
    # the credit note counts with a minus, and the total of the month has both
    assert D(data["total"]["itc_cgst"]) == -9 + 10 and D(data["total"]["cgst"]) == -9 + 18
    n = reconcile.totals(reconcile.find(reg, month(4)))["lines"]["4(A)(5)"]["cgst"]
    assert n == 90 + 90 + 90 - 9 + 10


def test_e3_a_pending_note_says_where_it_comes_from(make_reg, api):
    reg = make_reg()
    doc(reg, S2B, 4, "CN-1", kind="CN", value=100, cgst=9)
    go(api, reg)
    say(api, reg, 4, rows(reconcile.find(reg, month(4)))[TWOB, "CN-1"].pk, "Pending")
    doc(reg, S2B, 5, "X")
    go(api, reg, 5)
    data = of(api, reg, "notes", 5)
    assert heads(data)[-1] == "Pending row B/F from" and data["rows"][0]["cells"]["pending_from"] == "April 2025"


# ---------------------------------------------------------------- E4: pending rows come once, and again when they are asked for

def test_e4_pending_rows_come_once_and_again_on_request(make_reg, api):
    reg = make_reg()
    for no in ("L-1", "L-2"):
        doc(reg, BOOKS, 4, no, gstin=RAJ, name="Raj Traders")
    doc(reg, S2B, 4, "X"), doc(reg, S2B, 5, "Y")
    assert "no reconciliation before" in (go(api, reg), bring(api, reg, 4, expect=400))[1]["detail"]
    april = rows(reconcile.find(reg, month(4)))
    say(api, reg, 4, april[BOOKS, "L-1"].pk, "Pending")
    first = go(api, reg, 5)
    assert first["before"] == "Apr 2025" and first["told"] == [reconcile.BROUGHT] and first["waiting"] == 0 and (BOOKS, "L-1") in rows(reconcile.find(reg, month(5)))
    # a change in April after May was opened: it is announced, and does not come by itself
    say(api, reg, 4, april[BOOKS, "L-2"].pk, "Pending")
    assert go(api, reg, 5)["told"] == [] and (BOOKS, "L-2") not in rows(reconcile.find(reg, month(5)))
    line = next(f for f in ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-05-31"))["forms"] if f["form"] == S2B)["reconcile"]
    assert of(api, reg, "pending", 5)["waiting"] == 1 == line["waiting"]
    data = bring(api, reg, 5, view="pending")
    assert data["told"] == [reconcile.BROUGHT] and data["waiting"] == 0 and data["view"] == "pending" and numbers(data) == [(BOOKS, "L-1"), (BOOKS, "L-2")] and {r["cells"]["pending_from"] for r in data["rows"]} == {"April 2025"}
    assert any("Pending rows imported from Apr 2025: 1" in x["note"] for x in ok(api.get(url(reg, 5, "/log"))))
    # nothing new: said so, and what was answered since stays
    may = rows(reconcile.find(reg, month(5)))
    say(api, reg, 5, may[BOOKS, "L-1"].pk, "Yes")
    assert bring(api, reg, 5)["told"] == ["Nothing new: every pending row of Apr 2025 is here already."] and rows(reconcile.find(reg, month(5)))[BOOKS, "L-1"].availability == YES


def test_e4_what_is_decided_in_the_first_month_goes_at_once(make_reg, api):
    """Otherwise its credit could be taken in both."""
    reg = make_reg()
    doc(reg, BOOKS, 4, "L-1", gstin=RAJ), doc(reg, S2B, 4, "X"), doc(reg, S2B, 5, "Y"), doc(reg, S2B, 6, "Z")
    go(api, reg)
    row = rows(reconcile.find(reg, month(4)))[BOOKS, "L-1"]
    say(api, reg, 4, row.pk, "Pending"), go(api, reg, 5), go(api, reg, 6)
    assert all((BOOKS, "L-1") in rows(reconcile.find(reg, month(m))) for m in (5, 6))
    say(api, reg, 4, row.pk, "Yes")
    assert not any((BOOKS, "L-1") in rows(reconcile.find(reg, month(m))) for m in (5, 6))


def test_e4_an_invoice_that_is_in_the_books_of_both_months(make_reg, api):
    """Left pending in April after May was opened, and booked in May too: asked for, it is pending here as well, and counts nowhere yet."""
    reg = make_reg()
    doc(reg, BOOKS, 4, "L-1", gstin=RAJ), doc(reg, S2B, 4, "X"), doc(reg, S2B, 5, "Y"), doc(reg, BOOKS, 5, "L-1", gstin=RAJ, day=DAY(2025, 4, 5))
    go(api, reg), go(api, reg, 5)
    say(api, reg, 4, rows(reconcile.find(reg, month(4)))[BOOKS, "L-1"].pk, "Pending")
    assert of(api, reg, "books", 5)["waiting"] == 1
    bring(api, reg, 5)
    row = rows(reconcile.find(reg, month(5)))[BOOKS, "L-1"]
    assert (row.availability, row.pending_from) == (PENDING, DAY(2025, 4, 30)) and of(api, reg, "books", 5)["waiting"] == 0
    assert (BOOKS, "L-1") in numbers(of(api, reg, "register", 5))  # it is in the books of May


def test_e4_a_stranger_cannot(make_reg, api):
    from apps.core.models import Firm, User
    reg = make_reg()
    stranger = api_of(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Other")))
    both(reg, 4), go(api, reg)
    assert stranger.post(url(reg, 4, "/pending"), {}, format="json").status_code == 404
    assert api.get(url(reg, 4, "/pending")).status_code == 405 and step(of(api, reg, "matched"), "matched")["count"] == 1
