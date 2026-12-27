"""Stage 6G, Part D of the brief of 27 December 2026: the tables of GSTR-1."""
import importlib
import io
import json
from decimal import Decimal as D

import pytest
from django.apps import apps as installed
from openpyxl import load_workbook

from apps.core.models import Firm, User
from apps.gst import forms, hsn, screens, series, sums, whole
from apps.gst.models import DATA_ENTERED, PROCESSED, REPORT_READY, SENT, VALIDATED, WITH_ERROR, GstDocument, GstHsn, GstInvoice, GstKeptFile, GstNote, GstReturn
from apps.gst.intake.workbook import SHEET
from gst_files import upload
from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, make_reg, number_for  # noqa: F401
from test_gst_stage1 import MAHARASHTRA, add, book, filed, lines, opened  # noqa: F401
from test_gst_stage2 import excel, post, show, start
from test_gst_stage4 import OTHER, chief, file_it, sale, step, to_processed, where, with_amendments, zipped  # noqa: F401
from test_gst_stage4 import upload as answer_file
from test_gst_stage6b import line, on_screen, table, undo

pytestmark = pytest.mark.django_db
HSN_WISE = "HSN-wise summary of outward supplies"
APR, MAY, OCT, NOV = DAY(2025, 4, 1), DAY(2025, 5, 1), DAY(2025, 10, 1), DAY(2025, 11, 1)


def block(api, ret, key, n=0):
    return table(api, ret, key)["blocks"][n]


def papers(api, ret, first="A1", last=None, total=None, **more):
    """A line of Documents issued."""
    return add(api, ret, "DOC", nature="1", from_no=first, to_no=last or first, **({"total": total} if total else {}), **more)


def missing(api, ret, side, rate, item, quantity="", expect=201):
    r = api.post(f"/api/gst/returns/{ret.id}/hsn-rest", {"side": side, "gst_rate": rate, "item_id": item.id if item else "", "quantity": quantity}, format="json")
    assert r.status_code == expect, r.data
    return r.data


def problems(ret, level="error"):
    return [i["text"] for i in screens._of_sales(GstReturn.objects.get(pk=ret.pk)) if i["level"] == level]


def file_of(api, ret):
    """What an upload by hand would carry."""
    made = step(api, ret, "upload", papers=False)["done"]
    return json.loads(bytes(GstKeptFile.objects.get(pk=made["file"]["id"]).raw))


# ---------------------------------------------------------------- D1 to D8: the columns of the brief

@pytest.mark.parametrize("key, n, wanted", [
    ("B2B", 0, ["Invoice No.", "Customer Name", "GSTIN", "Invoice Date", "Invoice Value", "Tax Rate", "Taxable value", "IGST", "Central", "State", "Cess", "State of supply", "Reverse Charge", "E-com GSTIN"]),
    ("B2CL", 0, ["Invoice No.", "Customer Name", "State of supply", "Invoice Date", "Invoice Value", "Rate", "Taxable value", "IGST", "Cess"]),
    ("EXP", 0, ["Invoice No.", "Customer Name", "Invoice Date", "Invoice Value", "Port Code", "Shipping Bill No.", "Shipping Bill Date", "Rate", "Taxable value", "IGST", "Cess"]),
    ("B2C", 0, ["State of supply", "Rate", "Taxable value", "IGST", "Central", "State", "Cess", "E-com GSTIN"]),
    ("HSN", 0, ["Description", "HSN", "Unit of measurement", "Total Quantity", "Tax Rate", "Taxable Value", "IGST", "Central", "State", "Cess", "HSN status"]),
    ("HSN", 1, ["Description", "HSN", "Unit of measurement", "Total Quantity", "Tax Rate", "Taxable Value", "IGST", "Central", "State", "Cess", "HSN status"]),
    ("DOC", 0, ["Particulars", "Sl. No. From", "Sl. No. To", "Total count", "Cancelled", "Net issued"]),
])
def test_d_every_column_of_the_brief_is_there(make_reg, api, key, n, wanted):
    ret = opened(make_reg())
    there = [c["label"].lower() for b in (table(api, ret, key)["blocks"] if key == "B2C" else [block(api, ret, key, n)]) for c in b["columns"]]  # sales through an operator are a block of their own
    assert [w for w in wanted if not any(w.lower() in t for t in there)] == [], there


def test_d8_the_two_blocks_of_the_advances(make_reg, api):
    assert ["received" in b["title"].lower() or "adjusted" in b["title"].lower() for b in table(api, opened(make_reg()), "ADV")["blocks"]] == [True, True]


# ---------------------------------------------------------------- D7: the invoice of a note

def note(api, ret, no="C1", value=100, expect=201, **more):
    return add(api, ret, "CDNR", expect=expect, **{"doc_no": no, "counterparty_gstin": CUSTOMER, "doc_date": ret.period_end.isoformat(), "note_type": "C", "gst_rate": 18, "taxable_value": value, **more})


def test_d7_a_note_names_its_invoice_and_the_date_comes_by_itself(make_reg, api):
    reg = make_reg()
    first, ret = opened(reg, day=OCT), opened(reg, day=NOV)
    sale(api, first, "A1")
    done = note(api, ret, against_no="a1")
    row = GstNote.objects.get()
    assert (row.against_no, row.against_date) == ("A1", DAY(2025, 10, 3)) and done["done"]["warnings"] == []
    names = [c["name"] for c in done["blocks"][0]["columns"]]
    assert {"against_no", "against_date"} <= set(names) and not {"original_no"} & set(names)  # the link is there without a tick


@pytest.mark.parametrize("more, said", [
    ({"against_no": "Z9"}, "not among the invoices kept here"),
    ({"against_no": "A1", "counterparty_gstin": OTHER}, "Is the number right?"),
    ({"against_no": "A1", "against_date": "2025-10-04"}, "is dated 03-10-2025"),
    ({"against_no": "A1", "doc_date": "2025-10-01"}, "before Invoice A1"),
    ({"against_date": "2025-10-03"}, "without the invoice number"),
])
def test_d7_what_does_not_fit_is_said_and_not_refused(make_reg, api, more, said):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    assert any(said in w for w in note(api, ret, **more)["done"]["warnings"])


def test_d7_more_credit_than_the_invoice_had(make_reg, api):
    reg = make_reg()
    first, ret = opened(reg, day=OCT), opened(reg, day=NOV)
    sale(api, first, "A1", value=1000)
    note(api, first, "C1", 600, against_no="A1")
    assert problems(first, "warning") and not [t for t in problems(first, "warning") if "take off" in t]
    note(api, ret, "C2", 500, against_no="A1")
    assert [t for t in problems(ret, "warning") if "taxable value of Rs 1,000, but its credit notes take off Rs 1,100" in t]
    note(api, ret, "D1", 100, against_no="A1", note_type="D")
    assert not [t for t in problems(ret, "warning") if "take off" in t]


def test_d7_the_list_of_invoices_goes_by_the_customer_and_the_firm(make_reg, api):
    stranger = api_of(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Other")))
    reg = make_reg()
    first, ret = opened(reg, day=OCT), opened(reg, day=NOV)
    sale(api, first, "A1"), sale(api, first, "A2", gstin=OTHER)
    url = f"/api/gst/returns/{ret.id}/invoices?table=CDNR"
    of = lambda more="": [r["no"] for r in api.get(url + more).data["rows"]]  # noqa: E731
    assert sorted(of()) == ["A1", "A2"] and of(f"&gstin={OTHER}") == ["A2"] and of("&q=a1") == ["A1"]
    assert stranger.get(url).status_code == 404 and api.get(url.replace("CDNR", "B2C")).status_code == 400
    abroad = f"/api/gst/returns/{ret.id}/invoices?table=CDNUR&note_on="
    add(api, first, "B2CL", doc_no="L1", doc_date="2025-10-05", place_of_supply="27", gst_rate=18, taxable_value=200000)
    assert [r["no"] for r in api.get(abroad + "B2CL").data["rows"]] == ["L1"] and api.get(abroad + "EXPWP").data["rows"] == []


def test_d7_the_link_stays_here(make_reg, api):
    """The portal has not asked for it since notes were delinked from invoices: it is not in the file, and to change it later
    is no change of what was sent."""
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1"), note(api, ret, "C1")
    papers(api, ret, "A1")
    assert "against" not in json.dumps(file_of(api, ret))
    step(api, ret, "answer", reference="R1", status=PROCESSED)
    row = GstNote.objects.get()
    r = api.patch(f"/api/gst/returns/{ret.id}/schedules/CDNR/{row.id}/1", {"grid": "CDNR", "values": {"against_no": "A1"}}, format="json")
    row.refresh_from_db()
    assert r.status_code == 200 and (row.against_no, row.portal_state) == ("A1", SENT) and where(api, ret)["goes"]["nothing"]


# ---------------------------------------------------------------- D10: the HSN-wise summary

def test_h8_each_block_has_its_own_supplies(make_reg, api, book):
    """H8: one B2B invoice of 1,00,000 and one B2C sale of 40,000."""
    ret = opened(make_reg(), day=OCT)
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=10, taxable_value=100000)
    add(api, ret, "B2C", place_of_supply="29", gst_rate=18, taxable_value=40000)
    held = table(api, ret, "HSN")
    registered, others = held["blocks"]
    assert [b["title"] for b in held["blocks"]] == ["Registered Supplies", "Unregistered Supplies / Exports"] and [b["key"] for b in held["blocks"]] == ["HSN", "HSN_B2C"]
    assert [(r["values"]["taxable_value"], r["given"], r["editable"], r["can_delete"]) for r in registered["rows"]] == [("100000.00", True, [], False)] and others["rows"] == []
    assert (registered["compare"]["difference"], registered["compare"]["rest"]) == ("0.00", [])
    assert (others["compare"]["tables"], others["compare"]["summary"], others["compare"]["difference"]) == ("40000.00", "0", "40000.00")
    assert [(D(x["gst_rate"]), x["value"], x["cgst"], set(x["items"])) for x in others["compare"]["rest"]] == [(18, "40000.00", "3600.00", {book["goods"].id, book["advice"].id})]
    others = missing(api, ret, "B2C", 18, book["goods"], 4)["blocks"][1]  # what was sold at that total
    assert [(r["values"]["hsn_code"], r["values"]["taxable_value"], r["values"]["quantity"], r["values"]["cgst"]) for r in others["rows"]] == [("940320", "40000.00", "4.000", "3600.00")]
    assert others["compare"]["difference"] == "0.00" and hsn.difference(ret) == 0 and table(api, ret, "HSN")["blocks"][0]["compare"]["summary"] == "100000.00"


def test_d10_the_missing_part_is_added_to_what_is_there_and_can_be_undone(make_reg, api, book):
    ret = opened(make_reg(), day=OCT)
    add(api, ret, "B2C", place_of_supply="29", gst_rate=18, taxable_value=1000)
    missing(api, ret, "B2C", 18, book["goods"], 1)
    add(api, ret, "B2C", place_of_supply="27", gst_rate=18, taxable_value=500)
    held = missing(api, ret, "B2C", "18", book["goods"], 2)
    assert [(r["values"]["quantity"], r["values"]["taxable_value"], r["values"]["igst"], r["values"]["cgst"]) for r in held["blocks"][1]["rows"]] == [("3.000", "1500.00", "90.00", "90.00")]
    undo(api, ret, "HSN")
    assert GstHsn.objects.get().taxable_value == 1000
    assert "nothing is missing" in missing(api, ret, "B2B", 18, book["goods"], 1, expect=400)["detail"] and "Choose the goods" in missing(api, ret, "B2C", 18, None, expect=400)["detail"]
    assert any("the quantity of what was added is missing" in w for w in missing(api, ret, "B2C", 18, book["goods"])["done"]["warnings"])


def test_d10_too_much_on_one_side_does_not_make_up_for_the_other(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1", value=1000)
    add(api, ret, "HSN", "HSN_B2C", hsn_code="940320", uqc="NOS", quantity=1, gst_rate=18, taxable_value=1000, cgst=90, sgst=90)
    assert hsn.difference(ret) == 0 and [t.split(":")[0] for t in hsn.said_difference(ret)] == ["Registered Supplies", "Unregistered Supplies / Exports"]
    add(api, ret, "HSN", hsn_code="940320", uqc="NOS", quantity=1, gst_rate=5, taxable_value=1000)
    assert "not the rates: at 5% Rs 1,000 too much, at 18% Rs 1,000 is missing" in hsn.said_difference(ret)[0]


def test_d10_exempt_supplies_belong_to_their_block(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    add(api, ret, "NIL", supply_kind="INTRB2B", nil_rated=100, exempted=20, non_gst=3)
    add(api, ret, "NIL", supply_kind="INTRAB2C", exempted=7)
    assert {side: x["tables"] for side, x in hsn.compare(ret).items()} == {"B2B": 123, "B2C": 7}


def test_d10_the_status_and_the_block_on_the_upload(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1", value=1000)
    papers(api, ret)
    assert step(api, ret, "validate")["done"]["ok"]
    held = add(api, ret, "HSN", hsn_code="123456", uqc="NOS", quantity=1, gst_rate=18, taxable_value=600, cgst=54, sgst=54)
    held = add(api, ret, "HSN", hsn_code="940320", uqc="NOS", quantity=1, gst_rate=18, taxable_value=400, cgst=36, sgst=36)
    assert {r["values"]["hsn_code"]: (r["invalid"], r["values"]["hsn_status"][:5]) for r in held["blocks"][0]["rows"]} == {"123456": (True, held["blocks"][0]["rows"][0]["values"]["hsn_status"][:5]), "940320": (False, "Valid")}
    done = step(api, ret, "validate")["done"]
    assert not done["ok"] and any(e["schedule"] == "HSN" or "123456" in e["text"] for e in done["errors"])
    assert step(api, ret, "upload", expect=400)["code"] == "validation" and any("1 line is not valid (HSN 123456)" in t for t in problems(ret))
    bad = GstHsn.objects.get(hsn_code="123456")
    api.patch(f"/api/gst/returns/{ret.id}/schedules/HSN/{bad.id}/0", {"grid": "HSN", "values": {"hsn_code": "940360"}}, format="json")
    assert step(api, ret, "validate")["done"]["ok"]


def test_d10_a_wrong_code_of_the_master_blocks_too(make_reg, api, book):
    """The line is made from the invoices, so nothing is wrong in a row of the table: the goods are."""
    ret = opened(make_reg(), day=OCT)
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=1, taxable_value=1000)
    papers(api, ret)
    book["goods"].hsn_code = "123456"
    book["goods"].save()
    row = block(api, ret, "HSN")["rows"][0]
    assert row["invalid"] and "not in the list" in row["values"]["hsn_status"] and not step(api, ret, "validate")["done"]["ok"]


def test_d10_digits_unit_and_service(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    for key in ("HSN", "HSN_B2C"):  # both blocks
        assert "at least 4 digits" in add(api, ret, "HSN", key, expect=400, hsn_code="94", uqc="NOS", quantity=1, gst_rate=18, taxable_value=1)["detail"]
    assert "Unit of measurement" in add(api, ret, "HSN", expect=400, hsn_code="940320", quantity=1, gst_rate=18, taxable_value=1)["detail"]
    service = lines(add(api, ret, "HSN", hsn_code="998391", uqc="NOS", quantity=5, gst_rate=18, taxable_value=1))[0]
    assert (service["uqc"], service["quantity"], service["hsn_status"]) == ("", "0.000", "Valid")


def test_d10_one_block_before_may_2025(make_reg, api, book):
    ret = opened(make_reg(), day=APR)
    sale(api, ret, "A1", item_id=book["goods"].id, quantity=1), add(api, ret, "B2C", place_of_supply="29", gst_rate=18, taxable_value=400)
    held = table(api, ret, "HSN")["blocks"]
    assert [b["key"] for b in held] == ["HSN"] and held[0]["compare"]["difference"] == "400.00" and len(held[0]["rows"]) == 1
    add(api, ret, "HSN", "HSN_B2C", expect=400, hsn_code="940320", uqc="NOS", quantity=1, gst_rate=18, taxable_value=1)  # no such block then


def test_d10_both_blocks_are_one_sheet_in_excel(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=OCT)
    for key, value in (("HSN", 100), ("HSN_B2C", 40)):
        add(api, ret, "HSN", key, hsn_code="940320", uqc="NOS", quantity=1, gst_rate=18, taxable_value=value)
    raw = excel(api, reg, on="2025-10-31", table="HSN")
    page = load_workbook(io.BytesIO(raw))[SHEET["HSN"]]
    assert sum(1 for r in page.iter_rows(values_only=True) if "940320" in map(str, r)) == 2
    imp = start(api, reg, "GST_EXCEL", [upload("hsn.xlsx", raw)], on="2025-10-31")
    going = show(api, imp)["going"]
    assert (going["new"], going["same"], going["differs"], going["fix"]) == (0, 2, 0, 0), going


# ---------------------------------------------------------------- tables 12 and 13 in the file for the portal

def test_d10_the_lines_from_the_invoices_are_in_the_file(make_reg, api, book):
    """They were on the screen only: the portal got a summary without them."""
    ret = opened(make_reg(), day=OCT)
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=10, taxable_value=1000)
    add(api, ret, "HSN", hsn_code="940320", uqc="NOS", quantity=2, gst_rate=18, taxable_value=50, cgst=4.5, sgst=4.5)  # the same code, by hand
    add(api, ret, "HSN", "HSN_B2C", hsn_code="998391", gst_rate=18, taxable_value=40)
    papers(api, ret, cancelled=0)
    sent = file_of(api, ret)
    [one] = sent["hsn"]["hsn_b2b"]
    assert (one["hsn_sc"], one["uqc"], one["qty"], one["txval"], one["camt"]) == ("940320", "NOS", 12, 1050, 94.5) and [(x["hsn_sc"], x["uqc"], x["qty"]) for x in sent["hsn"]["hsn_b2c"]] == [("998391", "NA", 0)]
    assert sent["doc_issue"]["doc_det"][0]["docs"][0]["from"] == "A1"


def test_d10_the_summary_goes_again_whole_when_an_invoice_is_added(make_reg, api, book):
    ret = opened(make_reg(), day=OCT)
    row = dict(counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=1, taxable_value=1000)
    add(api, ret, "B2B", doc_no="A1", **row)
    papers(api, ret, "A1", "A2")
    to_processed(api, ret)
    assert where(api, ret)["goes"]["nothing"] and where(api, ret)["goes"]["tables"] == []
    add(api, ret, "B2B", doc_no="A2", **row)
    goes = where(api, ret)["goes"]
    assert goes["tables"] == [HSN_WISE] and goes["new"] == 1
    step(api, ret, "validate")
    sent = file_of(api, ret)
    assert sent["hsn"]["hsn_b2b"][0]["txval"] == 2000 and "doc_issue" not in sent and [i["inum"] for x in sent["b2b"] for i in x["inv"]] == ["A2"]
    assert where(api, ret)["history"][0]["tables"] == [HSN_WISE]


def test_d10_an_emptied_table_is_taken_away_on_the_portal(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    held = add(api, ret, "HSN", hsn_code="940320", uqc="NOS", quantity=1, gst_rate=18, taxable_value=1000, cgst=90, sgst=90)
    papers(api, ret)
    to_processed(api, ret)
    api.delete(f"/api/gst/returns/{ret.id}/schedules/HSN/{held['done']['row_id']}/0?grid=HSN")
    assert whole.now(ret)["HSN"] == [] and where(api, ret)["goes"]["tables"] == [HSN_WISE]  # marked: not there as if nothing had happened
    step(api, ret, "validate")
    assert file_of(api, ret)["hsn"] == {"flag": "D"}
    step(api, ret, "answer", reference="R2", status=PROCESSED)
    assert not GstHsn.objects.exists() and where(api, ret)["goes"]["nothing"]


def test_d10_a_refused_table_is_not_taken_for_sent(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    add(api, ret, "HSN", hsn_code="940320", uqc="NOS", quantity=1, gst_rate=18, taxable_value=1000, cgst=90, sgst=90)
    papers(api, ret)
    step(api, ret, "validate"), step(api, ret, "upload")
    step(api, ret, "answer", reference="R1", status=WITH_ERROR)
    report = {"error_report": {"hsn": [{"error_cd": "RET191350", "error_msg": "HSN is not valid"}]}}
    step(api, ret, "answer", report_asked=True)
    step(api, ret, "answer", files=answer_file("R1.zip", zipped(report)))
    assert GstReturn.objects.get(pk=ret.pk).requests.latest("id").whole.keys() == {"DOC"}  # what the portal took
    assert where(api, ret)["goes"]["tables"] == [HSN_WISE] and GstInvoice.objects.get().portal_state == SENT


# ---------------------------------------------------------------- D11: documents issued

def test_h9_no_upload_without_the_documents_from_may_2025(make_reg, api):
    """H9: a supply with no Documents issued entry blocks upload for May 2025 onwards."""
    reg = make_reg()
    april, may = opened(reg, day=APR), opened(reg, day=MAY)
    for ret in (april, may):
        sale(api, ret, f"A{ret.period_start.month}")
    assert step(api, april, "validate", papers=False)["done"]["ok"]
    refused = step(api, may, "validate", papers=False)["done"]
    assert not refused["ok"] and len(refused["errors"]) == 1 and "Documents issued: nothing is entered" in refused["errors"][0]["text"], refused["errors"]
    assert step(api, may, "upload", expect=400, papers=False)["code"] == "validation" and GstReturn.objects.get(pk=may.pk).state == DATA_ENTERED
    papers(api, may, "A5")
    assert step(api, may, "validate", papers=False)["done"]["ok"] and GstReturn.objects.get(pk=may.pk).state == VALIDATED


def test_d11_without_supplies_nothing_is_asked(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    assert problems(ret) == [] and not series.needed(ret, sums.by_schedule(ret))
    add(api, ret, "ADV", "ADVR", place_of_supply="29", gst_rate=18, taxable_value=1000)
    assert problems(ret) == []  # an advance is no supply yet
    add(api, ret, "B2C", place_of_supply="29", gst_rate=18, taxable_value=1000)
    assert any("Documents issued" in t for t in problems(ret))


def test_d11_the_total_is_worked_out(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    held = papers(api, ret, "INV/25-26/0007", "INV/25-26/0019", cancelled=3)
    row = GstDocument.objects.get()
    assert (row.total, lines(held)[0]["net"]) == (13, 10)
    url = f"/api/gst/returns/{ret.id}/schedules/DOC/{row.id}/0"
    api.patch(url, {"grid": "DOC", "values": {"to_no": "INV/25-26/0020"}}, format="json")
    assert GstDocument.objects.get().total == 14
    assert "at least one document" in add(api, ret, "DOC", expect=400, nature="5", from_no="A1", to_no="B/2/3")["detail"]


def test_d11_series_are_suggested_from_the_numbers(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    for no in ("INV/25-26/0001", "INV/25-26/0002", "INV/25-26/0005", "N-NOV"):
        sale(api, ret, no)
    note(api, ret, "CN1")
    held = table(api, ret, "DOC")["series"]
    assert [(s["nature"], s["from_no"], s["to_no"], s["total"], s["missing"]) for s in held["suggested"]] == [("1", "INV/25-26/0001", "INV/25-26/0005", 5, 2), ("1", "N-NOV", "N-NOV", 1, 0), ("5", "CN1", "CN1", 1, 0)]
    assert "Not in it: INV/25-26/0003, INV/25-26/0004" in held["suggested"][0]["text"] and held["remarks"] == []
    s = held["suggested"][0]
    held = add(api, ret, "DOC", nature=s["nature"], from_no=s["from_no"], to_no=s["to_no"], total=s["total"])["series"]
    assert [x["from_no"] for x in held["suggested"]] == ["N-NOV", "CN1"]
    assert any("2 of its numbers are neither in this return nor counted as cancelled" in r["text"] and "0003" in r["text"] for r in held["remarks"])
    assert any("N-NOV" in r["text"] and "in no series here" in r["text"] for r in held["remarks"])
    row = GstDocument.objects.get()
    held = api.patch(f"/api/gst/returns/{ret.id}/schedules/DOC/{row.id}/0", {"grid": "DOC", "values": {"cancelled": 2}}, format="json").data["series"]
    assert not any("counted as cancelled" in r["text"] for r in held["remarks"])


def test_d11_series_over_each_other_and_a_break_after_last_month(make_reg, api):
    reg = make_reg()
    first, ret = opened(reg, day=OCT), opened(reg, day=NOV)
    papers(api, first, "A1", "A10")
    papers(api, ret, "A13", "A20"), papers(api, ret, "A18", "A25")
    said = [text for _, text in series.remarks(ret)]
    assert any("have numbers in common" in t for t in said) and any("2 numbers after A10" in t for t in said), said


def test_d11_gstr1a_is_only_reminded(make_reg, api, chief):
    reg = make_reg()
    sale(api, opened(reg, day=OCT), "A1")
    file_it(api, chief, opened(reg, day=OCT))
    later = opened(reg, "GSTR1A", OCT)
    sale(api, later, "A2")
    assert problems(later) == [] and any("asks for their numbers" in t for t in problems(later, "warning"))


@pytest.mark.parametrize("some, wanted", [
    (["A1", "A2", "A4"], [("A1", "A4", 4)]),
    (["1/25-26", "2/25-26"], [("1/25-26", "2/25-26", 2)]),
    (["B/1", "A/1", "A/2"], [("A/1", "A/2", 2), ("B/1", "B/1", 1)]),
    (["099", "100"], [("099", "100", 2)]),
    (["X"], [("X", "X", None)]),
])
def test_d11_which_digits_run(some, wanted):
    assert [(a, b, s.count if s else None) for a, b, s, _ in series.found_in(some)] == wanted


# ---------------------------------------------------------------- D12: nine tick-boxes

def test_d12_a_tick_for_each_table(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=NOV)
    ticks = [c for c in next(f for f in on_screen(api, reg, NOV)["forms"] if f["form"] == "GSTR1")["choice"] if c["group"].startswith("Make Amendments")]
    assert [c["label"] for c in ticks] == ["B2B", "SEZ / Deemed Exports", "B2CL", "B2C (others)", "Credit/Debit notes - registered", "Credit/Debit notes - B2CL & Exports", "Exports", "Advances received / adjusted", "Supplies through E-commerce operator"]
    keys = [s.key for s in forms.of_period("GSTR1", ret.period) if s.key not in forms.AMEND_TICKS]
    original = lambda key: any("original" in c["name"] for b in table(api, ret, key)["blocks"] for c in b["columns"])  # noqa: E731
    for tick in forms.AMEND_TICKS:
        assert api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": [*keys, tick]}, format="json").status_code == 200
        ret.refresh_from_db()
        assert [f"AMEND_{k}" for k in keys if k not in ("NIL", "HSN", "DOC") and original(k)] == [tick]
        assert block(api, ret, tick.removeprefix("AMEND_"))["amends"]


def test_d12_the_two_windows_do_not_undo_each_other(make_reg, api):
    """Each window sends its list as it was when it was opened. The half it is not about is left alone."""
    ret = opened(make_reg(), day=OCT)
    choose = lambda part, *keys: api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": list(keys), "part": part}, format="json").data["notes"]  # noqa: E731
    now = lambda: GstReturn.objects.get(pk=ret.pk).schedules  # noqa: E731
    assert choose("items", "B2B", "B2CL", "HSN", "DOC") == [] and now() == ["B2B", "B2CL", "HSN", "DOC"]
    assert choose("amend", "AMEND_B2CL", "B2B", "HSN", "DOC") == [] and now() == ["AMEND_B2CL", "B2B", "B2CL", "HSN", "DOC"]
    assert choose("items", "B2B", "HSN", "DOC") == [] and now() == ["AMEND_B2CL", "B2B", "HSN", "DOC"]


def test_d12_the_originals_of_a_table_are_its_own(make_reg, api, chief):
    reg = make_reg()
    first = opened(reg, day=OCT)
    sale(api, first, "A1"), add(api, first, "SEZ", doc_no="S1", counterparty_gstin=MAHARASHTRA, doc_date="2025-10-09", supply_type="SEWP", gst_rate=18, taxable_value=400)
    file_it(api, chief, first)
    ret = opened(reg, day=NOV)
    with_amendments(api, ret)
    of = lambda schedule: [r["original"]["original_no"] for r in api.get(f"/api/gst/returns/{ret.id}/originals?table=B2B&schedule={schedule}").data["rows"]]  # noqa: E731
    assert of("B2B") == ["A1"] and of("SEZ") == ["S1"] and sorted(of("")) == ["A1", "S1"]


@pytest.mark.parametrize("original", [None, {}, {"original_no": "A1"}, "A1", ["A1"]])
def test_d12_an_amendment_of_nothing_is_a_message_and_no_crash(make_reg, api, original):
    ret = opened(make_reg())
    r = api.post(f"/api/gst/returns/{ret.id}/amend", {"table": "B2B", "original": original}, format="json")
    assert r.status_code == 400 and "Choose it from the list" in r.data["detail"]


def test_d12_a_tick_of_before_is_one_for_each_of_its_tables(make_reg):
    ret = opened(make_reg())
    moved = importlib.import_module("apps.gst.migrations.0013_sales_tables")
    GstReturn.objects.filter(pk=ret.pk).update(schedules=["B2B", "AMEND_9A", "AMEND_10"])
    moved.one_for_each_table(installed, None)
    ret.refresh_from_db()
    assert ret.schedules == ["B2B", "AMEND_B2B", "AMEND_SEZ", "AMEND_B2CL", "AMEND_EXP", "AMEND_B2C"]
    moved.back(installed, None)
    ret.refresh_from_db()
    assert ret.schedules == ["B2B", "AMEND_9A", "AMEND_10"]
