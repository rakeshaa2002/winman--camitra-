"""Stage 7G, part H: the home page, the statement of a composition taxpayer, GSTR-4, and the formats of GSTR-9 and GSTR-9C."""
import io
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from apps.core.models import AuditLog
from apps.gst import annual_checks
from apps.gst.models import GstFigure, GstHsn, GstInward, GstReturn
from test_gst_stage0 import CUSTOMER, DAY, api, api_of, gstr1, make_reg, number_for  # noqa: F401
from test_gst_stage1 import MAHARASHTRA, add, cells, opened, type_in  # noqa: F401
from test_gst_stage3 import ok
from test_gst_stage5 import cell, nine, on_form, two_years  # noqa: F401
from test_gst_stage6g import JUNE, YEAR_24, doc, purchases  # noqa: F401
from test_gst_stage7g_tables import columns, paste

pytestmark = pytest.mark.django_db
PAN = "ABCPR1234K"  # made up


@pytest.fixture
def small(make_reg):
    return make_reg(type_="COMPOSITION", category="TRADER")


def form(api, ret, key):
    return ok(api.get(f"/api/gst/returns/{ret.id}/forms/{key}"))


def table_of(api, ret, key):
    return ok(api.get(f"/api/gst/returns/{ret.id}/schedules/{key}"))


# ---------------------------------------------------------------- H2: CMP-08

def test_h2_the_statement_is_one_table_with_the_rate_beside_the_row(small, api):
    ret = opened(small, "CMP08", DAY(2025, 10, 1))
    f = form(api, ret, "CMP")
    first = f["blocks"][0]
    assert [first["first"], first["rate_label"], *columns(f)] == ["Outward Supplies", "Rate of Tax(%)", "Taxable value", "IGST", "Central Tax", "State Tax", "Cess", "Total Tax"]
    assert [(r["label"], r.get("rate")) for r in first["rows"] if r.get("rate") not in (None, "")] == [
        ("Supplier - other than taxable supplies", "0"), ("Manufacturer / Supplier (other than below)", "1"),
        ("Supplier of food/drink for human use [6(b) of Schedule II]", "5"), ("Suppliers covered u/s 10(2A)", "6")]
    said = [r["label"] for r in first["rows"] if r.get("rate") in (None, "")]
    assert said == ["Inward Supplies", "B2B RC", "URD RC", "Import of Services", "Total Tax payable", "Interest payable", "Tax & Interest payable", "Tax & Interest paid"]
    assert f["ask_nil"]["label"] == "File Nil statement for the quarter?" and [o["label"] for o in f["ask_nil"]["options"]] == ["No", "Yes"] and f["ask_nil"]["value"] == "no"


def test_h2_yes_to_nil_locks_every_amount(small, api):
    ret = opened(small, "CMP08", DAY(2025, 10, 1))
    ok(api.post(f"/api/gst/returns/{ret.id}/options", {"nil": True}, format="json"))
    f = form(api, ret, "CMP")
    assert f["ask_nil"]["value"] == "yes" and not any(c["editable"] for b in f["blocks"] for r in b["rows"] for c in r["cells"].values())
    assert [r["label"] for r in f["blocks"][0]["rows"]][:4] == ["Supplier - other than taxable supplies", "Manufacturer / Supplier (other than below)", "Supplier of food/drink for human use [6(b) of Schedule II]", "Suppliers covered u/s 10(2A)"]
    assert "Nothing is typed" in type_in(api, ret, "CMP", expect=400, **{"out.TRADER.value": 5})["detail"]


# ---------------------------------------------------------------- H3: GSTR-4

def test_h3_the_purchases_of_gstr4_have_the_columns_of_the_brief(small, api):
    ret = opened(small, "GSTR4", DAY(2025, 4, 1))
    usual = lambda f: [c["label"] for c in f["blocks"][0]["columns"] if not c.get("extra")]  # noqa: E731
    b2b, urd = table_of(api, ret, "INW_B2B"), table_of(api, ret, "INW_URD")
    assert len(b2b["blocks"]) == 1 and usual(b2b) == ["Supplier Name", "GSTIN", "Tax Rate(%)", "Taxable value", "IGST", "Central Tax", "State Tax", "Cess", "Reverse Charge"]
    assert usual(urd) == ["Supplier Name", "PAN", "Reverse Charge", "Tax Rate(%)", "Taxable value", "IGST", "Central Tax", "State Tax", "Cess"]
    assert any("credit notes, debit notes and advances" in n for n in urd["notes"])


def test_h3_reverse_charge_of_a_purchase_decides_where_it_goes(small, api):
    ret = opened(small, "GSTR4", DAY(2025, 4, 1))
    add(api, ret, "INW_B2B", counterparty_gstin=MAHARASHTRA, gst_rate=18, taxable_value=1000, inward_kind="B2BR")
    add(api, ret, "INW_B2B", counterparty_gstin=CUSTOMER, gst_rate=18, taxable_value=500, inward_kind="B2B")
    assert {(i.counterparty_gstin, i.inward_kind) for i in GstInward.objects.all()} == {(MAHARASHTRA, "B2BR"), (CUSTOMER, "B2B")}
    rows = table_of(api, ret, "INW_B2B")["blocks"][0]["rows"]
    assert len(rows) == 2
    # and it can be changed later: the row goes with it
    row = next(r for r in rows if r["values"]["counterparty_gstin"] == CUSTOMER)
    ok(api.patch(f"/api/gst/returns/{ret.id}/schedules/INW_B2B/{row['row_id']}/{row['line_no']}", {"grid": "INW_B2B", "values": {"inward_kind": "B2BR"}}, format="json"))
    assert GstInward.objects.get(counterparty_gstin=CUSTOMER).inward_kind == "B2BR"


def test_h3_from_an_unregistered_supplier_the_answer_is_not_guessed(small, api):
    ret = opened(small, "GSTR4", DAY(2025, 4, 1))
    said = add(api, ret, "INW_URD", counterparty_name="Ravi Transport", gst_rate=5, taxable_value=1000, expect=400)["detail"]
    assert "Reverse Charge" in said and not GstInward.objects.exists()
    add(api, ret, "INW_URD", counterparty_name="Ravi Transport", counterparty_pan=PAN.lower(), gst_rate=5, taxable_value=1000, inward_kind="URD")
    add(api, ret, "INW_URD", counterparty_name="Corner Shop", gst_rate=5, taxable_value=400, inward_kind="URDN")
    held = {i.counterparty_name: i for i in GstInward.objects.all()}
    assert (held["Ravi Transport"].inward_kind, held["Ravi Transport"].counterparty_pan) == ("URD", PAN) and held["Corner Shop"].inward_kind == "URDN"
    tax = {n: sum(x.igst + x.cgst + x.sgst for x in i.lines.all()) for n, i in held.items()}
    assert tax == {"Ravi Transport": 50, "Corner Shop": 0}  # no reverse charge, no tax of his
    outward = form(api, ret, "OUT4")
    assert sum(D(cells(outward, "inward")[c]["value"] or 0) for c in ("igst", "cgst", "sgst")) == 50
    assert "PAN" in add(api, ret, "INW_URD", counterparty_name="X", counterparty_pan="ABC", gst_rate=5, taxable_value=1, inward_kind="URDN", expect=400)["detail"]


def test_h3_pasted_rows_wait_for_the_answer_too(small, api):
    ret = opened(small, "GSTR4", DAY(2025, 4, 1))
    names = ["counterparty_name", "counterparty_pan", "inward_kind", "gst_rate", "taxable_value"]
    done = paste(api, ret, "INW_URD", names, [["A", PAN, "Yes", "5", "100"], ["B", "", "", "5", "100"], ["C", "", "Perhaps", "5", "100"]])
    assert done["taken"] == 1 and [r["field"] for r in done["refused"]] == ["inward_kind", "inward_kind"]


def test_h3_an_excel_file_of_gstr4_has_a_sheet_for_each_table_of_the_form(small, api):
    ret = opened(small, "GSTR4", DAY(2025, 4, 1))
    add(api, ret, "INW_B2B", counterparty_gstin=MAHARASHTRA, gst_rate=18, taxable_value=1000, inward_kind="B2BR")
    got = api.get(f"/api/gst/registrations/{small.id}/excel?form=GSTR4&on=2026-03-31&how=filled")
    assert got.status_code == 200
    names = load_workbook(io.BytesIO(b"".join(got.streaming_content) if got.streaming else got.content)).sheetnames
    assert names[:5] == ["Index", "4A Registered", "4B Reverse charge", "4C Unregistered", "4D Import of services"], names  # one table on the screen, two in the form


# ---------------------------------------------------------------- H5: GSTR-9

def test_h5_a_table_of_gstr9_has_the_columns_of_the_brief_and_a_pink_first_row(two_years, api):
    f = form(api, nine(two_years), "B2B")
    b = f["blocks"][0]
    assert [b["first"], b["ref_label"], *columns(f)] == ["Description", "9 Ref.", "Taxable value", "IGST", "Central Tax", "State Tax", "Cess"]
    first = b["rows"][0]
    assert first["ref"] == "4B" and (first.get("pink") or first["cells"]["value"]["portal"])


def test_h5_the_hsn_summary_is_one_window_with_two_blocks(two_years, api):
    ret = nine(two_years)
    f = table_of(api, ret, "HSN")
    assert [b["title"] for b in f["blocks"]] == ["Outward Supplies", "Inward Supplies (optional)"]
    for i in (0, 1):
        assert [c["label"] for c in f["blocks"][i]["columns"] if not c.get("extra")] == ["Description", "HSN", "Unit of measurement", "Total Quantity", "Taxable Value", "Rate of Tax", "IGST", "Central Tax", "State Tax", "Cess"]
    add(api, ret, "HSN", "HSN_IN", hsn_code="9403", uqc="NOS", quantity=2, gst_rate=18, taxable_value=100)
    add(api, ret, "HSN", "HSN_OUT", hsn_code="9403", uqc="NOS", quantity=1, gst_rate=18, taxable_value=70)
    assert {(h.supplied_to, h.taxable_value) for h in GstHsn.objects.filter(ret=ret)} == {("INW", 100), ("", 70)}
    assert [len(b["rows"]) for b in table_of(api, ret, "HSN")["blocks"]] == [1, 1]


# ---------------------------------------------------------------- H6: GSTR-9C, table 5

ORDER = [("Turnover as per Audited Financial Statement for the GSTIN", "5A"), ("Additions:", ""),
         ("Revenue accounted in the earlier years but Invoice issued during CY", "5B"), ("Advance on which tax was paid but corresponding Invoice not issued in the FY", "5C"),
         ("Deemed Supply under Schedule I (without consideration)", "5D"), ("Trade Discounts not deductible for levy of GST", "5F"), ("Credit notes not admissible u/s 34", "5J"),
         ("Adjustments in turnover u/s 15 (difference due to valuation)", "5M"), ("On account of foreign exchange rate fluctuation", "5N"), ("Other Additions", "5O"), ("(named)", "5O"), ("Deductions:", ""),
         ("Credit Notes issued after the end of the FY but included in annual return", "5E"), ("Turnover from April 2017 to June 2017", "5G"), ("Revenue accounted in the CY but Invoice not issued in the CY", "5H"),
         ("Advance, tax paid in earlier years, Invoice issued in the CY", "5I"), ("Supplies to DTA units by SEZ", "5K"), ("Turnover for the period under composition scheme", "5L"),
         ("Adjustments in turnover u/s 15 (difference due to valuation)", "5M"), ("On account of foreign exchange rate fluctuation", "5N"), ("Other Deductions", "5O"), ("(named)", "5O"),
         ("Adjusted Total Turnover", "5P"), ("Total Turnover as per GSTR-9", "5Q"), ("Un-reconciled difference in Total Turnover", "5R"), ("Reasons for Un-reconciled difference in Total Turnover", "6")]


def nine_c(api, reg, year=2024):
    from test_gst_stage5 import nine_c as made
    return made(api, reg) if year == 2024 else made(api, reg, year, DAY(year + 3, 1, 20))


def itemised(api, ret):
    assert api.put(f"/api/gst/returns/{ret.id}/turnover-way", {"value": "itemised"}, format="json").status_code == 204
    return form(api, ret, "TURN")["blocks"][0]


def test_h6_table_5_has_the_rows_of_the_brief_in_its_order(two_years, api):
    b = itemised(api, nine_c(api, two_years))
    assert (b["first"], b["ref_label"], [c["label"] for c in b["columns"]]) == ("Reconciliation of Total Turnover", "9C Ref.", ["Amount"])
    assert [("(named)" if r.get("kind") == "named" else r["label"], r.get("ref") or "") for r in b["rows"]] == [x for x in ORDER if x[1] != "5G"]
    inner = {r["ref"] for r in b["rows"] if r.get("inner")}
    assert inner == {"5B", "5C", "5D", "5F", "5J", "5M", "5N", "5O", "5E", "5H", "5I", "5K", "5L"}


def test_h6_other_additions_can_be_several_things_each_with_its_name(two_years, api):
    ret = nine_c(api, two_years)
    itemised(api, ret)
    cell(api, ret, "5A", "value", 13000), cell(api, ret, "5O+", "value", 500)
    ok(api.post(f"/api/gst/returns/{ret.id}/forms/TURN", {"key": "5O+~1.value", "value": 300}, format="json"))
    assert on_form(ret, "TURN")["5P"]["value"] == 13800
    named = lambda: [e["text"] for e in annual_checks.findings(GstReturn.objects.get(pk=ret.pk))[0] if "without a name" in e["text"]]  # noqa: E731
    assert len(named()) == 1 and "300" in named()[0]
    assert api.put(f"/api/gst/returns/{ret.id}/text", {"key": "5O+~1", "text": "Sale of scrap"}, format="json").status_code in (200, 204)
    assert named() == []
    rows = [r for r in form(api, ret, "TURN")["blocks"][0]["rows"] if r.get("kind") == "named" and r["key"].startswith("5O+")]
    assert [(r["text"], r["cells"]["value"]["value"]) for r in rows] == [("Sale of scrap", "300.00"), ("", None)]  # and an empty one to go on with
    # what is not a row of the form is refused
    assert api.put(f"/api/gst/returns/{ret.id}/text", {"key": "5B~1", "text": "x"}, format="json").status_code == 400
    assert api.post(f"/api/gst/returns/{ret.id}/forms/TURN", {"key": "5B~1.value", "value": 1}, format="json").status_code in (400, 404)
    # taken out again, nothing of it is left
    ok(api.post(f"/api/gst/returns/{ret.id}/forms/TURN", {"key": "5O+~1.value", "value": None}, format="json"))
    assert api.put(f"/api/gst/returns/{ret.id}/text", {"key": "5O+~1", "text": ""}, format="json").status_code in (200, 204)
    assert on_form(ret, "TURN")["5P"]["value"] == 13500 and not GstFigure.objects.filter(ret=ret, key__startswith="5O+~").exists()
    assert [r["text"] for r in form(api, ret, "TURN")["blocks"][0]["rows"] if r.get("kind") == "named"] == ["", ""]


# ---------------------------------------------------------------- B4: a pink cell is changed on purpose, with a reason

def test_b4_a_figure_of_the_portal_is_changed_only_with_a_reason(two_years, api):
    ret = nine_c(api, two_years)
    url = f"/api/gst/returns/{ret.id}/forms/TURN"
    pink = lambda: next(r for r in form(api, ret, "TURN")["blocks"][0]["rows"] if r.get("ref") == "5Q")["cells"]["value"]  # noqa: E731
    was = pink()
    assert was["portal"] and not was["editable"]
    assert api.post(url, {"key": was["key"], "value": 5}, format="json").status_code == 400  # not by typing over it
    said = api.post(url, {"portal": was["key"], "value": 5, "reason": " "}, format="json")
    assert said.status_code == 400 and "Say why" in said.data["detail"] and pink() == was
    ok(api.post(url, {"portal": was["key"], "value": 12345, "reason": "GSTR-9 is being corrected"}, format="json"))
    now = pink()
    assert (now["value"], now["portal_value"], now["converted"], now["why"]) == ("12345.00", was["value"], True, "GSTR-9 is being corrected")
    assert AuditLog.objects.filter(new_value="GSTR-9 is being corrected").exists()
    assert api.post(f"/api/gst/returns/{ret.id}/cells", {"key": was["key"], "do": "give_back"}, format="json").status_code == 200
    assert (pink()["value"], pink()["why"]) == (was["value"], "")


# ---------------------------------------------------------------- the lists of the annual and the composition screens

def test_dd_07_and_dd_08_are_the_tick_lists_of_these_screens(two_years, make_reg, api):
    small = make_reg("27", type_="COMPOSITION", category="TRADER")
    of = lambda reg, on, type_, f: next(r["choice"] for r in ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on={on}&type={type_}"))["rows"] if r["id"].startswith(f + "|") and r["id"].endswith("*items"))  # noqa: E731
    four, nine_ = of(small, "2025-03-31", "YEAR", "GSTR4"), of(two_years, "2025-03-31", "YEAR", "GSTR9")
    said = lambda f: [c["label"] for c in f["items"]]  # noqa: E731
    assert said(four) == ["B2B - Purchases from regd. persons", "URD - Purchases from unregistered persons", "Import of Services", "Rate-wise Outward supplies"]
    assert len(said(nine_)) == 13 and said(nine_)[:3] == ["B2C - sales to unregistered persons", "B2B - sales to registered persons", "Exports - with tax payment"] and said(nine_)[-1] == "HSN-wise summary"


# ---------------------------------------------------------------- settings that do something

def _set(who, firm, key, column, value, client=None):
    from apps.gst import preferences
    preferences.put(who, firm, client, [{"key": key, "column": column, "value": value}])


def test_dd38_the_website_opens_when_the_file_is_made(gstr1, reviewer, preparer):
    from apps.gst import lifecycle
    from apps.gst.menu import LOGIN
    assert lifecycle.status(gstr1, preparer)["opens"] == ""
    _set(reviewer, gstr1.firm, "open_portal", "firm", "yes")
    assert lifecycle.status(gstr1, preparer)["opens"] == LOGIN


def test_dd39_no_keeps_only_the_user_name(gstr1, reviewer, api, settings):
    from cryptography.fernet import Fernet
    from apps.gst.models import GstCredential
    settings.CAMITRA_CREDENTIAL_KEY = Fernet.generate_key().decode()
    where, said = f"/api/gst/registrations/{gstr1.registration_id}/credentials/GST_PORTAL", {"username": "asha01", "password": "not-a-real-one"}
    assert api.put(where, said, format="json").status_code == 200 and GstCredential.objects.get().sealed_secret
    _set(reviewer, gstr1.firm, "save_password", "client", "no", gstr1.registration.client)
    assert api.put(where, said, format="json").status_code == 200
    assert GstCredential.objects.get().username == "asha01" and GstCredential.objects.get().sealed_secret == ""


# ---------------------------------------------------------------- H4: the year against GSTR-2A and GSTR-2B is the window of part G

G2 = ["Supplier Name", "GSTIN", "Invoice No.", "Invoice Date", "Invoice Value", "Tax Rate(%)", "Taxable value", "Total tax", "IGST", "Central Tax", "State Tax", "Cess", "State of supply", "ITC Availability", "IGST ITC", "Central Tax ITC", "State Tax ITC", "Cess ITC",
      "Remarks", "Mismatch Reason", "Origin"]


def year_window(api, reg, key="R2A", part="B2B", view="", code=200, **more):
    more = "".join(f"&{k}={v}" for k, v in more.items())
    return ok(api.get(f"/api/gst/registrations/{reg.id}/yearly/{key}?on=2025-03-31&part={part}&view={view}&window=1{more}"), code)


def test_h4_the_yearly_check_has_the_columns_and_buttons_of_the_monthly_window(purchases, api):
    w = year_window(api, purchases)
    assert [c["label"] for c in w["columns"]] == [*G2, "Credit taken in"] and all(c["read_only"] for c in w["columns"])
    assert [x["label"] for x in [*w["steps"], *w["views"]]] == ["Partially Matched", "2A only (Not in Books)", "Books only (Not in 2A)", "Matched", "ITC Available", "ITC not Available"]
    assert [x["label"] for x in w["others"]] == ["All 2A", "Revised Purchase register", "All Books", "ITC - Pending", "All rows"] and w["view"] == "all"
    assert [x["label"] for x in year_window(api, purchases, "R2B")["steps"]][1:3] == ["2B only (Not in Books)", "Books only (Not in 2B)"]
    labels = [c["label"] for c in year_window(api, purchases, part="NOTES")["columns"]]
    assert labels[2:7] == ["Type of document", "Note No.", "Note Date", "Note Value", "Tax Rate(%)"]


def test_h4_each_view_has_its_rows_and_a_pair_stands_together(purchases, api):
    nos = lambda key, view, part="B2B": [(r["origin"], r["cells"]["doc_no"]) for r in year_window(api, purchases, key, part, view)["rows"]]  # noqa: E731
    assert nos("R2A", "matched") == [("TWOB", "A-1"), ("BOOKS", "A-1"), ("TWOB", "LATE-9"), ("BOOKS", "LATE-9")] and nos("R2A", "all") == nos("R2A", "matched")
    assert nos("R2B", "books") == [("BOOKS", "LATE-9")] and nos("R2B", "all_books") == [("BOOKS", "A-1"), ("BOOKS", "LATE-9")] and nos("R2B", "all_2b") == [("TWOB", "A-1")]
    assert nos("R2B", "matched", "RC") == [("TWOB", "RC-1"), ("BOOKS", "RC-1")] and nos("R2A", "", "NOTES") == [("TWOB", "CN-1")]
    row = year_window(api, purchases, "R2A")["rows"][1]
    assert (str(row["month"]["on"]), row["month"]["label"]) == ("2024-06-30", "Jun 2024") and row["open"] and not row["can"]


def test_h4_what_was_answered_in_the_month_stands_in_the_year(purchases, api):
    where = f"/api/gst/registrations/{purchases.id}/reconciliation?on=2024-06-30&table=P_B2B"
    ok(api.post(where, {}, format="json"))
    rows = ok(api.get(where + "&view=all"))["rows"]
    late = next(r for r in rows if r["cells"]["doc_no"] == "LATE-9")
    ok(api.patch(where, {"changes": [{"row": late["id"], "column": "availability", "value": "PENDING"}, {"row": late["id"], "column": "remarks", "value": "asked the supplier"}], "view": "all"}, format="json"))
    w = year_window(api, purchases, "R2A", view="pending")
    assert [(r["cells"]["doc_no"], r["cells"]["availability"], r["cells"]["remarks"], r["cells"]["itc_cgst"]) for r in w["rows"]] == [("LATE-9", "PENDING", "asked the supplier", "0.00")]
    foot = {x["key"]: x["values"].get("cgst") for x in w["summary"]["rows"]}
    first = next(D(r["cells"]["cgst"]) for r in rows if r["cells"]["doc_no"] == "A-1")
    assert D(foot["per_2b"]) == 2 * first and D(foot["books"]) == first and D(foot["difference"]) == first
    assert [x["label"] for x in w["summary"]["rows"]] == ["As per 2A", "As per Books (Revised purchase register)", "ITC in Books rows^", "ITC in '2A only' rows", "Difference"]


def test_h4_the_rows_go_to_excel_and_another_table_is_refused(purchases, api):
    raw = api.get(f"/api/gst/registrations/{purchases.id}/yearly/R2A?on=2025-03-31&part=B2B&view=all&as=xlsx")
    sheet = load_workbook(io.BytesIO(raw.content)).active
    assert sheet.title == "GSTR-2A vs Books" and [c.value for c in sheet[3]][:6] == ["From", *G2[:5]] and sheet["A4"].value == "GSTR-2A" and sheet.max_row == 7
    year_window(api, purchases, part="NOT", code=404)


def test_h4_the_difference_that_is_ignored_is_set_for_the_client(purchases, api):
    d = DAY(2024, 6, 9)
    doc(purchases, "GSTR2A", YEAR_24, "T-1", day=d, cgst=90), doc(purchases, "BOOKS", JUNE, "T-1", day=d, cgst=95)
    status = lambda w: next(r["status"] for r in w["rows"] if r["cells"]["doc_no"] == "T-1")  # noqa: E731
    assert status(year_window(api, purchases)) == "PARTIALLY_MATCHED"
    where = f"/api/gst/registrations/{purchases.id}/yearly/R2A?on=2025-03-31&part=B2B&view=all&window=1"
    assert status(ok(api.put(where, {"scope": "client", "value": "20"}, format="json"))) == "MATCHED"


def test_h4_the_heading_lines_have_an_excel_and_a_download_icon(purchases, api):
    s = ok(api.get(f"/api/gst/registrations/{purchases.id}/screen?on=2025-03-31&type=YEAR"))
    for key, said in (("R2A", "Download GSTR-2A"), ("R2B", "Download GSTR-2B")):
        excel, load = s["menus"]["excel"][f"{key}|2025-03-31"], s["menus"]["download"][f"{key}|2025-03-31"]
        assert [e["label"] for e in excel] == ["Export format", "Paste from Excel - Overwrite"] and [(e["label"], e["enabled"]) for e in excel[0]["sub"]] == [("with data", True), ("Without data", False)] and [e["label"] for e in load] == [said]
    raw = api.get(f"/api/gst/registrations/{purchases.id}/yearly/R2B?on=2025-03-31&as=xlsx")
    book = load_workbook(io.BytesIO(raw.content))
    assert book.sheetnames == ["B2B", "B2B-RC", "Dr notes-B2B"] and [book[n].max_row for n in book.sheetnames] == [6, 5, 4]
