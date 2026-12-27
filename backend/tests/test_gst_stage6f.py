"""GST Stage 6G, Part F: the Invoice Management System (F1 to F7). The layout of the file is from other software, not from a real file."""
import datetime as dt
import importlib
import io
import json
from decimal import Decimal as D

import pytest
from django.apps import apps as installed
from django.utils import timezone
from openpyxl import load_workbook

from apps.core.models import AuditLog, Firm, User
from apps.gst import carried, ims, ims_issued, registrations
from apps.gst.models import BOOKS, DATA_ENTERED, TWOB, VALIDATED, GstImsDocument, GstInwardDocument, GstRateParam, GstReconRow, GstReturn
from apps.imports.models import StagedImport

from gst_files import upload
from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, make_reg, number_for  # noqa: F401
from test_gst_stage1 import add, cells
from test_gst_stage2 import post, show, start
from test_gst_stage3 import RAJ, S2B, doc, go, month, ok

pytestmark = pytest.mark.django_db
IN, OUT = GstImsDocument.IN, GstImsDocument.OUT
OCT, NOV, DEC = month(10), month(11), month(12)
TODAY = timezone.localdate


def url(reg, period=OCT, tail="", side=""):
    return f"/api/gst/registrations/{reg.id}/ims{tail}?on={period.end}{'&side=' + side if side else ''}"


def inv(no, tax=90, value=1000, **more):
    return {"stin": CUSTOMER, "inv_typ": "R", "srcform": "R1", "rtnprd": "102025", "inum": no, "idt": "05-10-2025", "val": value + 2 * tax, "pos": "29", "txval": value, "iamt": 0, "camt": tax, "samt": tax, "cess": 0, "srcfilstatus": "Filed", "hash": f"h-{no}", **more}


def note(no, tax=9, value=100, **more):
    row = inv(no, tax, value, **more)
    return {**{k: v for k, v in row.items() if k not in ("inum", "idt")}, "nt_num": no, "nt_dt": "20-10-2025"}


def boe(no, **more):
    return {"boenum": no, "boedt": "12-10-2025", "rtnprd": "102025", "txval": 5000, "iamt": 900, "cess": 0, "srcfilstatus": "Filed", **more}


def bring_in(api, reg, period=OCT, expect=200, **sections):
    """The file of the portal, taken in as it is."""
    imp = start(api, reg, "IMS_JSON", [upload("ims.json", {"rtin": reg.gstin, "invdata": sections})], "IMS", str(period.end), "PORTAL")
    going = show(api, imp)["going"]
    return post(api, imp, "commit", expect, overwrite=True, clear=True, confirm=going["confirm"])


def page(api, reg, period=OCT, side=IN):
    return ok(api.get(url(reg, period, side=side)))


def at(data, no) -> dict:
    return next(r for r in data["rows"] if r["cells"]["doc_no"] == no)


def say(api, reg, no, value, period=OCT, expect=200, column="action", **more):
    row = GstImsDocument.objects.get(registration=reg, side=IN, period_start=period.start, doc_no=no)
    return ok(api.patch(url(reg, period), {"changes": [{"row": row.pk, "column": column, "value": value}], **more}, format="json"), expect)


def many(api, reg, numbers, action, period=OCT, expect=200, **more):
    ids = list(GstImsDocument.objects.filter(registration=reg, side=IN, period_start=period.start, doc_no__in=numbers).values_list("pk", flat=True))
    return ok(api.post(url(reg, period, "/many"), {"rows": ids, "action": action, **more}, format="json"), expect)


def held(reg, no, period=OCT) -> GstImsDocument:
    return GstImsDocument.objects.get(registration=reg, side=IN, period_start=period.start, doc_no=no)


def file_of(api, reg, period=OCT, what="SAVE", expect=200):
    r = api.get(url(reg, period, "/file") + f"&what={what}")
    assert r.status_code == expect, getattr(r, "data", r.content)
    return json.loads(r.content) if expect == 200 else r.data


def usual(api, reg):
    return bring_in(api, reg, b2b=[inv("A-1"), inv("A-2", 50, stin=RAJ, srcfilstatus="Not Filed")], b2bdn=[note("D-1")], b2bcn=[note("C-1")], impg=[boe("7001")])


# ---------------------------------------------------------------- F1: the list

def test_f1_the_list_and_its_columns(make_reg, api):
    reg = make_reg()
    doc(reg, BOOKS, 9, "OLD", gstin=RAJ, name="Raj Traders")
    usual(api, reg)
    data = page(api, reg)
    assert [c["label"] for c in data["columns"]][:13] == ["Supplier", "GSTIN", "Document type", "Number", "Date", "Value", "Tax", "Source form", "Supplier filing status", "The books say", "Action", "Remarks", "Action date"]
    assert {c["name"] for c in data["columns"] if not c["read_only"]} == {"action", "remarks"}
    cells = at(data, "A-2")["cells"]
    assert (cells["supplier_name"], cells["supplier_gstin"], cells["doc_kind"], cells["doc_date"], cells["invoice_value"], cells["total_tax"], cells["source_form"], cells["filed"], cells["action"]) == ("Raj Traders", RAJ, "Invoice", "2025-10-05", "1100.00", "100.00", "GSTR-1 10-2025", "Not filed", "NONE")
    assert {r["cells"]["doc_kind"] for r in data["rows"]} == {"Invoice", "Debit note", "Credit note", "Bill of entry"} and at(data, "7001")["cells"]["igst"] == "900.00"
    assert data["counts"]["count"] == data["counts"]["open"] == 5 and data["counts"]["unsent"] == 0 and str(data["draft_on"]) == "2025-11-14" and str(data["answer_until"]) == "2025-11-20"
    assert not AuditLog.objects.filter(model="gst.GstImsDocument", field="action", new_value__in=("ACCEPT", "REJECT")).exists()


def test_f1_amendments_and_ecommerce_are_there_and_reverse_charge_is_not(make_reg, api):
    reg = make_reg()
    done = bring_in(api, reg, b2b=[inv("A-1"), inv("RC-1", rev="Y")], b2ba=[inv("A-9", oinum="A-0", oidt="01-09-2025")], b2bcna=[note("C-9", ont_num="C-0", ont_dt="02-09-2025")], ecom=[inv("E-1")], new_part=[{"x": 1}])
    data = page(api, reg)
    assert [r["cells"]["doc_no"] for r in data["rows"]] == ["A-1", "A-9", "E-1", "C-9"] and at(data, "E-1")["cells"]["doc_kind"] == "E-commerce document"
    assert at(data, "A-9")["cells"]["doc_kind"] == "Invoice, amended" and at(data, "A-9")["notes"] == ["Corrects A-0 of 01-09-2025."]
    said = json.dumps(show(api, done["id"]) if "id" in done else done, default=str)
    assert "reverse charge" in said.lower() and "new_part" in said


def test_f1_the_wrong_file_is_refused(make_reg, api):
    reg = make_reg()
    for raw, word in (({"rtin": number_for("29", "AABCR1234E"), "invdata": {"b2b": [inv("A-1")]}}, RAJ), ({"rtin": reg.gstin, "docdata": {}}, "Invoice Management System")):
        imp = start(api, reg, "IMS_JSON", [upload("x.json", raw)], "IMS", str(OCT.end), "PORTAL")
        assert word in json.dumps(show(api, imp), default=str)
    assert not GstImsDocument.objects.exists()


def test_f1_before_october_2024_there_is_none(make_reg, api):
    reg = make_reg()
    sept = month(9, 2024)
    data = page(api, reg, sept)
    assert data["used"] is False and "October 2024" in data["why"] and data["rows"] == []
    refused = start(api, reg, "IMS_JSON", [upload("x.json", {"rtin": reg.gstin, "invdata": {"b2b": []}})], "IMS", str(sept.end), "PORTAL", expect=400)
    assert refused["code"] == "not_in_use"
    # bills of entry came a year later
    bring_in(api, reg, month(9), b2b=[inv("A-1", rtnprd="092025", idt="05-09-2025")], impg=[boe("7001", rtnprd="092025", boedt="02-09-2025")])
    assert [r["cells"]["doc_no"] for r in page(api, reg, month(9))["rows"]] == ["A-1"]


# ---------------------------------------------------------------- F2: the answers

def test_f2_accept_reject_pending_and_no_action(make_reg, api):
    reg = make_reg()
    usual(api, reg)
    for value, stored in (("Accept", "ACCEPT"), ("REJECT", "REJECT"), ("PENDING", "PENDING"), ("NONE", "")):
        data = say(api, reg, "A-1", value)
        assert held(reg, "A-1").action == stored and at(data, "A-1")["cells"]["action"] == (stored or "NONE") and at(data, "A-1")["cells"]["acted_on"] == str(TODAY())
    assert say(api, reg, "A-1", "Perhaps", expect=400)["detail"].startswith("The answer is")
    say(api, reg, "A-1", "Reject"), say(api, reg, "A-1", "Not our order", column="remarks")
    log = ok(api.get(url(reg, tail="/log")))
    assert [(x["column"], x["old"], x["new"]) for x in log if x["what"].startswith("A-1")][-2:] == [("Action", "No action", "Reject"), ("Remarks", "", "Not our order")] and log[-1]["user"]
    assert "at most 250" in say(api, reg, "A-1", "x" * 251, column="remarks", expect=400)["detail"] and "Choose the action first" in say(api, reg, "A-2", "x", column="remarks", expect=400)["detail"]


def test_f2_a_bill_of_entry_is_never_rejected(make_reg, api):
    reg = make_reg()
    usual(api, reg)
    assert "cannot be rejected" in say(api, reg, "7001", "Reject", expect=400)["detail"] and list(at(page(api, reg), "7001")["blocked"]) == ["REJECT"]
    data = many(api, reg, ["A-1", "A-2", "7001"], "REJECT")
    assert data["told"][0] == "2 documents: rejected." and "7001" in data["told"][1] and "cannot be rejected" in data["told"][1]
    assert (held(reg, "A-1").action, held(reg, "A-2").action, held(reg, "7001").action) == ("REJECT", "REJECT", "")
    many(api, reg, ["7001"], "PENDING")
    assert held(reg, "7001").action == "PENDING"


def test_f2_one_answer_for_many(make_reg, api):
    reg = make_reg()
    usual(api, reg)
    data = many(api, reg, ["A-1", "A-2", "D-1"], "PENDING", remarks="Goods not here yet")
    assert data["counts"]["pending"] == 3 and {held(reg, n).remarks for n in ("A-1", "A-2", "D-1")} == {"Goods not here yet"}
    assert ok(api.post(url(reg, tail="/many"), {"rows": [], "action": "ACCEPT"}, format="json"), 400) and ok(api.post(url(reg, tail="/many"), {"rows": [999999], "action": "ACCEPT"}, format="json"), 404)
    assert AuditLog.objects.filter(model="gst.GstImsDocument", field="action", new_value="PENDING").count() == 3


def test_h11_a_credit_note_is_left_pending_for_one_period_only(make_reg, api):
    reg = make_reg()
    bring_in(api, reg, b2b=[inv("A-1")], b2bcn=[note("C-1")])
    many(api, reg, ["A-1", "C-1"], "PENDING")
    data = page(api, reg, NOV)
    assert data["waiting"] == 2 and data["rows"] == [] and not GstImsDocument.objects.filter(period_start=NOV.start).exists()  # looking at it changes nothing
    data = ok(api.post(url(reg, NOV, "/pending"), {}, format="json"))
    assert data["told"] == ["2 pending documents brought over."] and data["waiting"] == 0
    # the invoice goes on waiting, the credit note has to be answered now
    assert (held(reg, "A-1", NOV).action, held(reg, "C-1", NOV).action) == ("PENDING", "") and at(data, "A-1")["cells"]["pending_from"] == at(data, "C-1")["cells"]["pending_from"] == "Oct 2025"
    refused = say(api, reg, "C-1", "Pending", NOV, expect=400)
    assert "one tax period only" in refused["detail"] and "Oct 2025" in refused["detail"]
    data = many(api, reg, ["A-1", "C-1"], "PENDING", NOV)
    assert "C-1" in data["told"][1] and held(reg, "C-1", NOV).action == ""
    say(api, reg, "C-1", "Reject", NOV)
    # and once more for the invoice
    ok(api.post(url(reg, DEC, "/pending"), {}, format="json"))
    assert [r["cells"]["doc_no"] for r in page(api, reg, DEC)["rows"]] == ["A-1"] and at(page(api, reg, DEC), "A-1")["cells"]["pending_from"] == "Oct 2025"


def test_h11_also_when_the_file_of_the_next_period_has_it_as_pending(make_reg, api):
    reg = make_reg()
    bring_in(api, reg, b2bcn=[note("C-1", action="P")])
    assert held(reg, "C-1").action == "PENDING"
    bring_in(api, reg, NOV, b2bcn=[note("C-1", action="P")], b2b=[inv("N-1", rtnprd="112025", idt="03-11-2025")])
    row = held(reg, "C-1", NOV)
    assert (row.action, row.pending_times, ims.since(row)) == ("", 1, "Oct 2025") and not ims.unsent(row)
    assert "one tax period only" in say(api, reg, "C-1", "Pending", NOV, expect=400)["detail"]


def test_f2_before_october_2025_a_credit_note_cannot_wait_at_all(make_reg, api):
    reg = make_reg()
    bring_in(api, reg, month(9), b2bcn=[note("C-1", rtnprd="092025")])
    assert "cannot be left pending" in say(api, reg, "C-1", "Pending", month(9), expect=400)["detail"]
    say(api, reg, "C-1", "Accept", month(9))  # and nobody asks how much credit is given back
    assert held(reg, "C-1", month(9)).action == "ACCEPT"


def test_f2_an_invoice_waits_until_its_credit_is_lost(make_reg, api):
    reg = make_reg()
    old = {"idt": "05-03-2025", "rtnprd": "032025"}  # of 2024-25: until 30 November 2025
    bring_in(api, reg, b2b=[inv("OLD-1", **old), inv("NEW-1")])
    data = many(api, reg, ["OLD-1", "NEW-1"], "PENDING")
    assert any("30-11-2025" in n for n in at(data, "OLD-1")["notes"]) and at(data, "NEW-1")["notes"] == []
    ok(api.post(url(reg, NOV, "/pending"), {}, format="json"))
    assert (held(reg, "OLD-1", NOV).action, held(reg, "NEW-1", NOV).action) == ("", "PENDING")
    assert "s.16(4)" in say(api, reg, "OLD-1", "Pending", NOV, expect=400)["detail"]


def test_f2_an_answer_in_the_first_period_takes_it_out_of_the_later_one(make_reg, api):
    reg = make_reg()
    bring_in(api, reg, b2b=[inv("A-1"), inv("A-2")])
    many(api, reg, ["A-1", "A-2"], "PENDING"), ok(api.post(url(reg, NOV, "/pending"), {}, format="json"))
    say(api, reg, "A-1", "Accept")
    assert [r["cells"]["doc_no"] for r in page(api, reg, NOV)["rows"]] == ["A-2"]
    say(api, reg, "A-2", "Accept", NOV)
    assert "Take that answer back first" in say(api, reg, "A-2", "Reject", expect=400)["detail"] and held(reg, "A-2").action == "PENDING"


# ---------------------------------------------------------------- F3: how much credit is given back

def test_f3_accepting_a_credit_note_asks_how_much(make_reg, api):
    reg = make_reg()
    bring_in(api, reg, b2b=[inv("A-1")], b2bcn=[note("C-1"), note("C-2", 20)])
    asked = say(api, reg, "C-1", "Accept", expect=400)
    assert asked["code"] == "ask_reduction" and asked["rows"][0] | {"row": 0} == {"row": 0, "name": f"C-1 of {CUSTOMER}", "doc_no": "C-1", "party_name": CUSTOMER, "tax": {"igst": "0.00", "cgst": "9.00", "sgst": "9.00", "cess": "0.00"}, "reduce": None, "remarks": ""}
    assert held(reg, "C-1").action == ""
    one, two = held(reg, "C-1").pk, held(reg, "C-2").pk
    assert say(api, reg, "C-1", "Accept", expect=400, reduce={one: {"cgst": "4", "sgst": "4"}})["code"] == "ask_remark"
    assert "between nothing and" in say(api, reg, "C-1", "Accept", expect=400, reduce={one: {"cgst": "10", "remarks": "x"}})["detail"]
    data = say(api, reg, "C-1", "Accept", reduce={one: {"cgst": "4", "sgst": "4", "remarks": "Half of the credit was never taken"}})
    assert at(data, "C-1")["cells"]["given_back"] == "8.00" and held(reg, "C-1").remarks == "Half of the credit was never taken"
    assert "has to stay" in say(api, reg, "C-1", "", column="remarks", expect=400)["detail"]
    # of many, only the credit notes ask, and a blank is the whole tax
    asked = many(api, reg, ["A-1", "C-2"], "ACCEPT", expect=400)
    assert [r["row"] for r in asked["rows"]] == [two] and held(reg, "A-1").action == ""
    data = many(api, reg, ["A-1", "C-2"], "ACCEPT", reduce={two: {}})
    assert at(data, "C-2")["cells"]["given_back"] == "40.00" and held(reg, "A-1").action == "ACCEPT" and at(data, "A-1")["cells"]["given_back"] == ""
    say(api, reg, "C-1", "Reject")
    assert ims.reduction(held(reg, "C-1")) is None


# ---------------------------------------------------------------- F4: what the books say

def test_f4_the_books_only_propose(make_reg, api):
    reg = make_reg()
    more = {"day": DAY(2025, 10, 5)}
    doc(reg, BOOKS, 10, "A-1", **more), doc(reg, BOOKS, 10, "A-2", cgst=60, **more), doc(reg, BOOKS, 9, "LAST", cgst=30, day=DAY(2025, 9, 28))
    bring_in(api, reg, b2b=[inv("A-1"), inv("A-2"), inv("A-3"), inv("LAST", 30, idt="28-09-2025", rtnprd="092025")])
    data = page(api, reg)
    assert {r["cells"]["doc_no"]: (r["cells"]["suggested"], r["suggested"]["why"]) for r in data["rows"]} == {
        "A-1": ("Accept", "The books have it with the same figures."), "A-2": ("Review", "In the books with other amounts: Central Tax, State Tax."), "A-3": ("Review", "Not in the books."), "LAST": ("Accept", "The books have it with the same figures.")}
    assert not GstImsDocument.objects.exclude(action="").exists() and data["counts"]["open"] == 4
    # what was matched in the period before is taken already
    doc(reg, S2B, 9, "LAST", cgst=30, day=DAY(2025, 9, 28)), go(api, reg, 9)
    assert at(page(api, reg), "LAST")["cells"]["suggested"] == "Review"


# ---------------------------------------------------------------- F5: GSTR-2B

def back_then(reg, when):
    GstInwardDocument.objects.filter(registration=reg, source=S2B).update(created_at=when)


def test_f5_an_answer_after_the_draft_makes_gstr2b_out_of_date(make_reg, api):
    from test_gst_stage3 import file_2b
    reg = make_reg()
    more = {"day": DAY(2025, 10, 5)}
    doc(reg, BOOKS, 10, "A-1", **more)
    bring_in(api, reg, b2b=[inv("A-1"), inv("A-2")])

    def fetch(made):
        imp = start(api, reg, "GSTR2B_JSON", [file_2b(reg, ("A-1", 90), made=made, period="102025")], S2B, str(OCT.end), "PORTAL")
        return post(api, imp, "commit", overwrite=True, clear=True, confirm=show(api, imp)["going"]["confirm"])
    fetch("14-11-2025")
    ret = registrations.open_return(reg, "GSTR3B", OCT.end)
    assert page(api, reg)["out_of_date"] == "" and not carried.blocks(ret)
    data = say(api, reg, "A-2", "Reject")
    assert "GSTR-2B Oct 2025 is out of date" in data["out_of_date"] and "14-11-2025" in data["out_of_date"]
    assert [t for _, t in carried.blocks(ret)] == ["ITC"]
    screen = next(f for f in ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on={OCT.end}"))["forms"] if f["form"] == S2B)
    assert screen["ims"]["out_of_date"] and screen["ims"]["reject"] == 1 and go(api, reg, 10)["ims"]["out_of_date"]
    # the answers are put on the portal, it makes GSTR-2B again, and that is fetched
    ok(api.post(url(reg, tail="/sent"), {"day": str(TODAY())}, format="json"))
    fetch(f"{TODAY():%d-%m-%Y}")
    assert page(api, reg)["out_of_date"] == "" and not carried.blocks(ret)


def test_f5_the_reconciliation_shows_the_answer(make_reg, api):
    reg = make_reg()
    doc(reg, S2B, 10, "A-1", day=DAY(2025, 10, 5))
    bring_in(api, reg, b2b=[inv("A-1")])
    go(api, reg, 10)
    say(api, reg, "A-1", "Accept")
    line = GstReconRow.objects.get(origin=TWOB)
    assert (line.upstream_action, line.upstream_action_on) == ("ACCEPT", TODAY())
    assert any("Invoice Management System" in n for r in go(api, reg, 10, "twob")["rows"] for n in r["notes"])


def test_f5_after_gstr3b_nothing_is_answered(make_reg, api):
    reg = make_reg()
    usual(api, reg)
    ret = registrations.open_return(reg, "GSTR3B", OCT.end)
    GstReturn.objects.filter(pk=ret.pk).update(state=VALIDATED)
    say(api, reg, "A-1", "Accept")
    ret.refresh_from_db()
    assert ret.state == DATA_ENTERED  # what was checked is checked again
    GstReturn.objects.filter(pk=ret.pk).update(filed_on=DAY(2025, 11, 20))
    assert say(api, reg, "A-1", "Reject", expect=400)["code"] == "locked" and page(api, reg)["lock"] and not any(r["open"] for r in page(api, reg)["rows"])


# ---------------------------------------------------------------- F6: what the customers did

def issued(api, reg, no, expect=200, period=OCT, **changes):
    row = at(page(api, reg, period, OUT), no)
    return ok(api.patch(url(reg, period, "/issued"), {"changes": [{"row": row["key"], "column": c, "value": v} for c, v in changes.items()]}, format="json"), expect)


@pytest.fixture
def sold(make_reg, api):
    reg = make_reg()
    ret = registrations.open_return(reg, "GSTR1", OCT.end)
    add(api, ret, "B2B", doc_no="S-1", counterparty_gstin=CUSTOMER, doc_date="2025-10-05", gst_rate=18, taxable_value=1000)
    add(api, ret, "CDNR", doc_no="N-1", counterparty_gstin=CUSTOMER, doc_date="2025-10-20", gst_rate=18, taxable_value=100, note_type="C")
    return reg


def test_f6_the_own_documents_with_the_answers_of_the_customers(sold, api):
    data = page(api, sold, side=OUT)
    assert [(r["cells"]["doc_no"], r["cells"]["doc_kind"], r["cells"]["action"]) for r in data["rows"]] == [("S-1", "Invoice", "NONE"), ("N-1", "Credit note", "NONE")] and [c["label"] for c in data["columns"]][0] == "Customer"
    assert not GstImsDocument.objects.exists()
    data = issued(api, sold, "S-1", action="ACCEPT", acted_on="2025-11-03")
    assert at(data, "S-1")["cells"]["acted_on"] == "2025-11-03" and at(data, "S-1")["cells"]["added_back_on"] == ""
    assert "between the day of the document" in issued(api, sold, "S-1", 400, action="REJECT", acted_on="2025-10-01")["detail"]
    issued(api, sold, "S-1", action="NONE")
    assert at(page(api, sold, side=OUT), "S-1")["cells"]["action"] == "NONE"


def test_f6_a_rejected_credit_note_comes_back_in_gstr3b(sold, api):
    nov = registrations.open_return(sold, "GSTR3B", NOV.end)
    assert ims_issued.added_back(sold, NOV) == {}
    data = issued(api, sold, "N-1", action="REJECT", acted_on="2025-11-10", remarks="Goods were kept")
    assert at(data, "N-1")["cells"]["added_back_on"] == "2025-11-30" and "3.1(a)" in at(data, "N-1")["notes"][0]
    assert ims_issued.added_back(sold, NOV) == {"3.1(a)": {"value": D(100), "igst": 0, "cgst": D(9), "sgst": D(9), "cess": 0}} and ims_issued.added_back(sold, OCT) == {}
    assert "N-1" in ims_issued.note(nov) and "N-1" in ims_issued.in_comparison(nov)
    # it can be put in a later one, not in that of the note
    assert "Choose a period after" in issued(api, sold, "N-1", 400, added_back_on="2025-10-31")["detail"]
    issued(api, sold, "N-1", added_back_on="2025-12-31")
    assert ims_issued.added_back(sold, NOV) == {} and ims_issued.added_back(sold, DEC)["3.1(a)"]["cgst"] == 9
    # accepted after all: nothing is owed
    issued(api, sold, "N-1", action="ACCEPT", acted_on="2025-12-05")
    assert ims_issued.added_back(sold, DEC) == {}


def test_f6_it_is_in_the_figures_and_in_the_comparison(make_reg, api):
    reg = make_reg()
    april, may = month(4, 2026), month(5, 2026)
    first = registrations.open_return(reg, "GSTR1", april.end)
    add(api, first, "CDNR", doc_no="N-1", counterparty_gstin=CUSTOMER, doc_date="2026-04-20", gst_rate=18, taxable_value=100, note_type="C")
    add(api, registrations.open_return(reg, "GSTR1", may.end), "B2B", doc_no="S-2", counterparty_gstin=CUSTOMER, doc_date="2026-05-05", gst_rate=18, taxable_value=1000)
    ret = registrations.open_return(reg, "GSTR3B", may.end)
    form = lambda: ok(api.get(f"/api/gst/returns/{ret.pk}/forms/OUT"))  # noqa: E731
    owed = lambda: tuple(cells(form(), "3.1(a)")[c]["value"] for c in ("value", "cgst", "sgst"))  # noqa: E731
    gap = lambda: next(r for r in ok(api.get(f"/api/gst/registrations/{reg.id}/comparison?on={may.end}"))["tables"][0]["rows"] if r["key"] == "3.1(a)")  # noqa: E731
    assert owed() == ("1000.00", "90.00", "90.00") and D(gap()["difference"]["cgst"]) == 0
    issued(api, reg, "N-1", period=april, action="REJECT", acted_on="2026-05-10")
    assert owed() == ("1100.00", "99.00", "99.00") and "N-1 of" in json.dumps(form(), default=str)
    assert (D(gap()["first"]["cgst"]), D(gap()["difference"]["cgst"])) == (99, 0) and "customers rejected" in json.dumps(ok(api.get(f"/api/gst/registrations/{reg.id}/comparison?on={may.end}")), default=str)
    warned = ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on={may.end}"))
    assert "N-1" in json.dumps(warned, default=str)


def test_f6_where_the_sales_are_typed_it_says_what_to_add(sold, api):
    issued(api, sold, "N-1", action="REJECT", acted_on="2025-11-10")
    ret = registrations.open_return(sold, "GSTR3B", NOV.end)
    form = lambda: json.dumps(ok(api.get(f"/api/gst/returns/{ret.pk}/forms/OUT")), default=str)  # noqa: E731
    assert "add them to the rows above (3.1(a): Taxable value Rs 100, Central Tax Rs 9, State Tax Rs 9)" in form()


def test_f6_a_filed_gstr3b_does_not_take_it(sold, api):
    ret = registrations.open_return(sold, "GSTR3B", NOV.end)
    GstReturn.objects.filter(pk=ret.pk).update(filed_on=DAY(2025, 12, 20))
    assert "Choose a later period" in issued(api, sold, "N-1", 400, action="REJECT", acted_on="2025-11-10")["detail"]
    data = issued(api, sold, "N-1", action="REJECT", acted_on="2025-11-10", added_back_on="2025-12-31")
    assert at(data, "N-1")["cells"]["added_back_on"] == "2025-12-31"


# ---------------------------------------------------------------- F7: by file, and nothing is promised

def test_f7_the_file_for_the_portal(make_reg, api):
    reg = make_reg()
    bring_in(api, reg, b2b=[inv("A-1"), inv("A-2", action="A")], b2bcn=[note("C-1"), note("C-2"), note("C-3")], ecom=[inv("E-1")])
    assert file_of(api, reg, expect=400)["code"] == "nothing_to_send"
    many(api, reg, ["A-1", "E-1"], "REJECT", remarks="Not ours"), say(api, reg, "A-2", "NONE")
    many(api, reg, ["C-1", "C-2", "C-3"], "ACCEPT", reduce={held(reg, "C-1").pk: {}, held(reg, "C-2").pk: {"cgst": 0, "sgst": 0, "remarks": "Never taken"}, held(reg, "C-3").pk: {"cgst": 5, "sgst": 5, "remarks": "Taken in part"}})
    data = file_of(api, reg)
    assert (data["rtin"], data["reqtyp"], list(data["invdata"])) == (reg.gstin, "SAVE", ["b2b", "b2bcn"])
    assert data["invdata"]["b2b"] == [{"stin": CUSTOMER, "inv_typ": "R", "srcform": "R1", "rtnprd": "102025", "inum": "A-1", "idt": "05-10-2025", "val": 1180.0, "pos": "29", "prev_status": "N", "txval": 1000.0, "iamt": 0.0, "camt": 90.0, "samt": 90.0, "cess": 0.0, "hash": "h-A-1", "action": "R", "remarks": "Not ours"}]
    notes = {r["nt_num"]: {k: v for k, v in r.items() if k.startswith(("itc", "decl"))} for r in data["invdata"]["b2bcn"]}
    assert notes == {"C-1": {"itcRedReq": "Y"}, "C-2": {"itcRedReq": "N"}, "C-3": {"itcRedReq": "Y", "declIgst": 0.0, "declCgst": 5.0, "declSgst": 5.0, "declCess": 0.0}}
    reset = file_of(api, reg, what="RESET")
    assert reset["reqtyp"] == "RESET" and [(r["inum"], r["prev_status"], "action" in r) for r in reset["invdata"]["b2b"]] == [("A-2", "A", False)]
    shown = page(api, reg)
    assert shown["reset"] == 1 and shown["by_hand"] == 1 and any("its layout is not known" in n for n in at(shown, "E-1")["notes"])
    # it is on the portal: nothing is left to send, and taking the same file in again changes nothing
    data = ok(api.post(url(reg, tail="/sent"), {"day": str(TODAY())}, format="json"))
    assert data["counts"]["unsent"] == 0 and file_of(api, reg, expect=400) and "not come yet" in ok(api.post(url(reg, tail="/sent"), {"day": str(TODAY() + dt.timedelta(days=1))}, format="json"), 400)["detail"]


def test_f7_a_newer_file_keeps_what_was_not_sent_yet(make_reg, api):
    reg = make_reg()
    bring_in(api, reg, b2b=[inv("A-1"), inv("A-2"), inv("A-3")])
    many(api, reg, ["A-1", "A-2"], "ACCEPT")
    done = bring_in(api, reg, b2b=[inv("A-1"), inv("A-2", 95), inv("A-3", action="R", remarks="Seen on the portal")])
    data = page(api, reg)
    assert {n: at(data, n)["cells"]["action"] for n in ("A-1", "A-2", "A-3")} == {"A-1": "ACCEPT", "A-2": "NONE", "A-3": "REJECT"}  # A-2 was changed by the supplier after the answer
    assert at(data, "A-1")["unsent"] and not at(data, "A-3")["unsent"] and at(data, "A-2")["cells"]["cgst"] == "95.00"
    said = json.dumps(done, default=str) + json.dumps(show(api, max(StagedImport.objects.filter(kind="IMS_JSON").values_list("pk", flat=True))), default=str)
    assert "The supplier changed it" in said and "Answered on the portal" in said


def test_f7_no_direct_way_is_promised(make_reg, api):
    fetch = page(api, make_reg())["fetch"]
    assert "not built yet" in fetch["not_connected"] and [o["kind"] for o in fetch["offers"] if o["kind"] == "IMS_JSON"] == ["IMS_JSON"]


def test_the_page_as_a_workbook(make_reg, api):
    reg = make_reg()
    usual(api, reg), say(api, reg, "A-1", "Reject")
    r = api.get(url(reg, tail="/excel"))
    sheet = load_workbook(io.BytesIO(r.content)).active
    heads = [c.value for c in sheet[3]]
    assert sheet.max_row == 8 and "Reject" in [sheet.cell(i, heads.index("Action") + 1).value for i in range(4, 9)] and "ims" in r["Content-Disposition"].lower()


def test_looking_changes_nothing_and_strangers_see_nothing(make_reg, api):
    reg = make_reg()
    usual(api, reg)
    n = AuditLog.objects.count()
    for path in (url(reg), url(reg, side=OUT), url(reg, NOV), url(reg, tail="/log"), url(reg, tail="/excel")):
        assert api.get(path).status_code == 200
    assert AuditLog.objects.count() == n
    stranger = api_of(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Other")))
    for path in (url(reg), url(reg, tail="/log"), url(reg, tail="/excel"), url(reg, tail="/file")):
        assert stranger.get(path).status_code == 404
    for tail in ("/many", "/pending", "/sent"):
        assert stranger.post(url(reg, tail=tail), {}, format="json").status_code == 404
    assert stranger.patch(url(reg), {"changes": []}, format="json").status_code == 404 and stranger.patch(url(reg, tail="/issued"), {}, format="json").status_code == 404


# ---------------------------------------------------------------- the figures it goes by

def test_the_migration_adds_only_what_is_missing(db):
    mig = importlib.import_module("apps.gst.migrations.0015_ims")
    mine = GstRateParam.objects.filter(parameter__startswith="ims")
    before = sorted(mine.values_list("parameter", "valid_from", "value"))
    assert before == sorted((n, d, D(v)) for n, d, v, _, _ in mig.ROWS)
    GstRateParam.objects.filter(parameter="ims_note_pending_periods", valid_from=DAY(2025, 10, 1)).delete()
    GstRateParam.objects.filter(parameter="ims_draft_day").update(value=D(16))
    mig.add_rows(installed, None)
    assert GstRateParam.objects.get(parameter="ims_note_pending_periods", valid_from=DAY(2025, 10, 1)).value == 1 and GstRateParam.objects.get(parameter="ims_draft_day").value == 16 and mine.count() == 6
