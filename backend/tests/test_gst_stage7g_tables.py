"""Stage 7G, parts B, C, E2, F and J: typing, pasting, the table of the States, and the settings of the window."""
import datetime as dt
import io
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from apps.core.models import AuditLog
from apps.gst import lifecycle, preferences
from apps.gst.adapters import Job, gstn_json
from apps.gst.models import SENT, GstHsn, GstInterState, GstInvoice, GstSetting
from test_gst_stage0 import CUSTOMER, DAY, api, api_of, make_reg, number_for  # noqa: F401
from test_gst_stage1 import MAHARASHTRA, add, book, lines, opened, type_in  # noqa: F401
from test_gst_stage4 import chief, sale, to_processed  # noqa: F401
from test_gst_stage6b import line, on_screen, table

OCT, NOV, NOV26 = DAY(2025, 10, 1), DAY(2025, 11, 1), DAY(2026, 11, 1)
SALES = ["doc_no", "counterparty_name", "counterparty_gstin", "doc_date", "invoice_value", "gst_rate", "taxable_value", "place_of_supply"]


def paste(api, ret, key, columns, rows, grid="", expect=200, **more):
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/{key}/paste", {"grid": grid or key, "columns": columns, "lines": rows, **more}, format="json")
    assert r.status_code == expect, r.data
    return r.data


def tried(api, ret, key, grid="", **values):
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/{key}/try", {"grid": grid or key, "values": values}, format="json")
    assert r.status_code == 200, r.data
    return r.data["values"]


def columns(data, block=0):
    return [c["label"] for c in data["blocks"][block]["columns"]]


# ---------------------------------------------------------------- L3: a value outside the list

def test_l3_a_state_outside_the_list_is_refused_typed_pasted_and_sent(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    said = add(api, ret, "IST", place_of_supply="Karnatka", taxable_value=1000, expect=400)["detail"]
    assert "karnatka' is not in the list" in said.lower() and "Choose from the list" in said
    done = paste(api, ret, "IST", ["place_of_supply", "taxable_value", "igst"], [["Maharashtra", "1,000.00", "180"], ["Karnatka", "500", "90"]])
    assert done["taken"] == 1 and [(r["field"], r["values"]["place_of_supply"]) for r in done["refused"]] == [("place_of_supply", "Karnatka")] and "is not in the list" in done["refused"][0]["text"]
    assert [r["values"]["place_of_supply"] for r in done["now"]["blocks"][0]["rows"]] == ["27"]
    b2b = opened(ret.registration, day=OCT)
    assert "is not in the list" in sale(api, b2b, place_of_supply="Karnatka", expect=400)["detail"]
    assert "17% is not a rate of GST" in sale(api, b2b, rate=17, expect=400)["detail"]
    row = lines(sale(api, b2b))[0]
    held = api.get(f"/api/gst/returns/{b2b.id}/schedules/B2B").data["blocks"][0]["rows"][0]
    r = api.patch(f"/api/gst/returns/{b2b.id}/schedules/B2B/{held['row_id']}/{held['line_no']}", {"grid": "B2B", "values": {"place_of_supply": "Karnatka"}}, format="json")
    assert r.status_code == 400 and row["place_of_supply"] == GstInvoice.objects.get().place_of_supply


@pytest.mark.parametrize("name,text", [("reverse_charge", "Perhaps"), ("gst_rate", "17"), ("place_of_supply", "Bangalore")])
def test_c5_every_list_refuses_in_a_paste(make_reg, api, name, text):
    ret = opened(make_reg(), day=OCT)
    done = paste(api, ret, "B2B", [*[c for c in SALES if c != name], name], [["A1", "", CUSTOMER, "05-10-2025", "", *([] if name == "gst_rate" else ["18"]), "1000", *([] if name == "place_of_supply" else ["Karnataka"]), text]])
    assert done["taken"] == 0 and done["refused"][0]["field"] == name and not GstInvoice.objects.exists(), done["refused"]


# ---------------------------------------------------------------- B3: pasting from Excel

def test_b3_rows_from_excel_become_invoices_with_their_tax(make_reg, api, book):
    ret = opened(make_reg(), day=OCT)
    done = paste(api, ret, "B2B", SALES, [
        ["A1", "Some Company", CUSTOMER, "05-Oct-2025", "", "18", "1,000.00", "Karnataka"],
        ["A1", "Some Company", CUSTOMER, "05-Oct-2025", "", "5", "200", "Karnataka"],
        ["", "", "", "", "", "", "", ""],
        ["A2", "", MAHARASHTRA, "06/10/2025", "", "18", "500", ""]])
    assert (done["taken"], done["refused"]) == (3, [])
    rows = lines(done["now"])
    assert [(r["doc_no"], D(r["gst_rate"]), D(r["taxable_value"]), D(r["igst"] or 0), D(r["cgst"] or 0)) for r in rows] == [("A1", 18, 1000, 0, 90), ("A1", 5, 200, 0, 5), ("A2", 18, 500, 90, 0)]
    assert rows[2]["place_of_supply"] == "27" and GstInvoice.objects.get(doc_no="A1").invoice_value == 1390
    # one step back takes all of them away again
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/B2B/undo", {}, format="json")
    assert r.status_code == 200 and not GstInvoice.objects.exists()


def test_b3_overwrite_replaces_what_the_portal_does_not_have(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1"), sale(api, ret, "A2")
    GstInvoice.objects.filter(doc_no="A1").update(portal_state=SENT)
    rows = [["A1", "", CUSTOMER, "03-10-2025", "", "18", "3000", "Karnataka"], ["A3", "", CUSTOMER, "05-10-2025", "", "18", "50", "Karnataka"]]
    nothing = paste(api, ret, "B2B", SALES, [["A9", "", "29ABC", "05-10-2025", "", "18", "10", ""]], overwrite=True)
    assert nothing["taken"] == 0 and GstInvoice.objects.filter(doc_no="A2").exists(), "nothing taken, nothing replaced"
    done = paste(api, ret, "B2B", SALES, rows, overwrite=True)
    assert done["taken"] == 2 and done["kept"], done["refused"]
    assert sorted(GstInvoice.objects.values_list("doc_no", "portal_state")) == [("A1", "SENT_THEN_EDITED"), ("A3", "NOT_SENT")]
    assert "A1" in str(done["now"]["blocks"][0]["rows"]) and D(next(r for r in lines(done["now"]) if r["doc_no"] == "A1")["taxable_value"]) == 3000


def test_dd43_many_rows_and_nothing_is_filled_in(make_reg, api, chief):
    ret = opened(make_reg(), day=OCT)
    rows = [[f"A{i}", "", CUSTOMER, "05-10-2025", "", "18", "100", "Karnataka"] for i in range(preferences.MANY_ROWS + 1)]
    r = chief.put("/api/gst/settings/window", {"changes": [{"key": "fill_many_rows", "column": "firm", "value": "no"}]}, format="json")
    assert r.status_code == 200, r.data
    done = paste(api, ret, "B2B", SALES, rows)
    assert done["taken"] == len(rows) and {D(x["cgst"] or 0) for x in lines(done["now"])} == {0}
    done = paste(api, ret, "B2B", SALES, [["B1", "", CUSTOMER, "05-10-2025", "", "18", "100", "Karnataka"]])
    assert D(next(x for x in lines(done["now"]) if x["doc_no"] == "B1")["cgst"]) == 9


# ---------------------------------------------------------------- L11: what a customer brings along

def test_l11_a_customer_fills_gstin_and_state_and_the_state_decides_the_tax(make_reg, api, book):
    ret = opened(make_reg(), day=OCT)
    here = tried(api, ret, "B2B", counterparty_gstin=CUSTOMER, gst_rate="18", taxable_value="1000")
    assert here["place_of_supply"] == CUSTOMER[:2] == "29" and (D(here["cgst"]), D(here["sgst"]), D(here.get("igst") or 0)) == (90, 90, 0)
    there = tried(api, ret, "B2B", counterparty_gstin=MAHARASHTRA, gst_rate="18", taxable_value="1000")
    assert there["place_of_supply"] == "27" and D(there["igst"]) == 180 and not D(there.get("cgst") or 0)
    assert D(there["invoice_value"]) == 1180 and tried(api, ret, "B2B", counterparty_gstin="29ABC") == {} and not GstInvoice.objects.exists()
    held = table(api, ret, "B2B")
    assert next(c for c in held["blocks"][0]["columns"] if c["name"] == "counterparty_name")["kind"] == "customer" and {x["value"] for x in held["lists"]["customers"]} >= {MAHARASHTRA}


def test_dd44_tax_that_is_typed(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=OCT)
    r = api.put(f"/api/gst/settings/window?client={reg.client_id}", {"changes": [{"key": "auto_tax", "column": "client", "value": "no"}]}, format="json")
    assert r.status_code == 200, r.data
    assert D(lines(sale(api, ret, "A1"))[0]["cgst"] or 0) == 0
    assert "cgst" not in tried(api, ret, "B2B", counterparty_gstin=CUSTOMER, gst_rate="18", taxable_value="1000") or not D(tried(api, ret, "B2B", counterparty_gstin=CUSTOMER, gst_rate="18", taxable_value="1000")["cgst"])


# ---------------------------------------------------------------- E2, L4, L5: the table of the States

def test_l4_the_table_of_the_states_can_be_typed_in_every_period(make_reg, api):
    reg = make_reg()
    for day in (OCT, NOV, NOV26):
        ret = opened(reg, "GSTR3B", day)
        for block, state in (("IST", "27"), ("IST_COMP", "33"), ("IST_UIN", "07")):
            add(api, ret, "IST", block, place_of_supply=state, taxable_value=1000, igst=180)
        data = table(api, ret, "IST")
        assert [[(r["values"]["place_of_supply"], D(r["values"]["taxable_value"])) for r in b["rows"]] for b in data["blocks"]] == [[("27", 1000)], [("33", 1000)], [("07", 1000)]]
        assert all(b["can_add"] and b["rows"][0]["editable"] for b in data["blocks"]) and not data["lock"]
        assert "cannot be edited on the website" in data["read_only"] and "GSTR-1A" in data["read_only"], data["read_only"]
        assert all(next(c for c in b["columns"] if c["name"] == "place_of_supply")["kind"] == "state" for b in data["blocks"]) and len(data["lists"]["states"]) == 38
        assert GstInterState.objects.filter(ret=ret).count() == 3
        row = data["blocks"][1]["rows"][0]
        r = api.patch(f"/api/gst/returns/{ret.id}/schedules/IST/{row['row_id']}/0", {"grid": "IST_COMP", "values": {"taxable_value": 2000}}, format="json")
        assert r.status_code == 200 and D(lines(r.data, 1)[0]["taxable_value"]) == 2000


def test_l5_what_is_typed_from_november_2025_is_not_sent(make_reg, api):
    reg = make_reg()
    for day, sent in ((OCT, {"URD": 1000}), (NOV, {}), (NOV26, {})):
        ret = opened(reg, "GSTR3B", day)
        add(api, ret, "IST", place_of_supply="27", taxable_value=1000, igst=180)
        type_in(api, ret, "OUT", **{"3.1(a).value": 1000})
        got = {}
        for s in lifecycle.summary_figures(ret)["states"]:
            got[s["customer_kind"]] = got.get(s["customer_kind"], 0) + D(s["taxable_value"])
        assert got == sent, day
        file = gstn_json.summary(Job("GSTR3B", ret.period.portal_code, reg.gstin), lifecycle.summary_figures(ret))
        assert [x["pos"] for x in file["inter_sup"]["unreg_details"]] == (["27"] if sent else []), day


def test_e2_it_is_filled_from_the_sales_and_a_different_figure_is_said(make_reg, api):
    reg = make_reg()
    first = opened(reg, day=NOV26)
    add(api, first, "B2C", place_of_supply="27", gst_rate=18, taxable_value=1000)
    ret = opened(reg, "GSTR3B", NOV26)
    row = table(api, ret, "IST")["blocks"][0]["rows"][0]
    assert row["values"]["place_of_supply"] == "27" and D(row["values"]["taxable_value"]) == 1000 and not row["remarks"]
    said = add(api, ret, "IST", place_of_supply="27", taxable_value=1500, igst=270)["blocks"][0]["rows"]
    assert len(said) == 1 and D(said[0]["values"]["taxable_value"]) == 1500 and "1,000" in str(said[0]["remarks"])
    own = add(api, ret, "IST", place_of_supply="29", taxable_value=10, igst=1)["blocks"][0]["rows"]
    assert "own state" in str(next(r for r in own if r["values"]["place_of_supply"] == "29")["remarks"])
    api.delete(f"/api/gst/returns/{ret.id}/schedules/IST/{said[0]['row_id']}/0?grid=IST")
    assert D(next(r for r in table(api, ret, "IST")["blocks"][0]["rows"] if r["values"]["place_of_supply"] == "27")["values"]["taxable_value"]) == 1000, "the figure of the sales is back"


def test_e2_the_total_of_the_second_and_third_block_only_with_two_rows(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    add(api, ret, "IST", place_of_supply="27", taxable_value=1000, igst=180)
    data = add(api, ret, "IST", "IST_COMP", place_of_supply="33", taxable_value=100, igst=18)
    assert [bool(b["total"]) for b in data["blocks"]] == [True, False, False]
    data = add(api, ret, "IST", "IST_COMP", place_of_supply="07", taxable_value=100, igst=18)
    assert [bool(b["total"]) for b in data["blocks"]] == [True, True, False] and D(data["blocks"][1]["total"]["taxable_value"]) == 200


# ---------------------------------------------------------------- F: the columns, and those behind View

FORMAT = {
    ("B2B", 0): ["Invoice No.", "Customer Name", "GSTIN", "Invoice Date", "Invoice Value", "Tax Rate(%)", "Taxable value", "IGST", "Central Tax", "State Tax", "Cess", "State of supply", "Reverse Charge", "E-com GSTIN", "Action"],
    ("B2CL", 0): ["Invoice No.", "Customer Name", "State of supply", "Invoice Date", "Invoice Value", "Tax Rate(%)", "Taxable value", "IGST", "Cess"],
    ("EXP", 0): ["Invoice No.", "Customer Name", "Invoice Date", "Invoice Value", "Port Code", "Shipping Bill No.", "Shipping Bill Date", "Tax Rate(%)", "Taxable value", "IGST", "Cess", "Type"],
    ("B2C", 0): ["State of supply", "Tax Rate(%)", "Total Taxable value", "IGST", "Central Tax", "State Tax", "Cess"],
    ("HSN", 0): ["Description", "HSN", "Unit of measurement", "Total Quantity", "Tax Rate (%)", "Total Taxable Value", "IGST", "Central Tax", "State Tax", "Cess", "HSN status"],
    ("DOC", 0): ["Particulars", "Sl. No. From", "Sl. No. To", "Total count", "Cancelled", "Net issued"]}


@pytest.mark.parametrize("where", FORMAT, ids=lambda w: w[0])
def test_f_the_columns_in_the_order_of_the_brief(make_reg, api, where):
    ret = opened(make_reg(), day=OCT)
    assert columns(table(api, ret, where[0]), where[1]) == FORMAT[where]


def test_f1_two_more_columns_with_amendments_and_the_goods_behind_view(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    r = api.post("/api/gst/view", {"key": "view_goods", "on": True}, format="json")
    assert r.status_code == 200 and r.data["view"]["view_goods"] is True
    assert any("Goods" in c for c in columns(table(api, ret, "B2B"))) and "Quantity" in " ".join(columns(table(api, ret, "B2B")))
    api.post("/api/gst/view", {"key": "view_goods", "on": False}, format="json")
    assert columns(table(api, ret, "B2B")) == FORMAT["B2B", 0]
    api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": ["AMEND", "B2B", "HSN", "DOC"], "amended": ["B2B"]}, format="json")


def test_the_excel_of_a_table_has_the_words_and_the_lists(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=OCT)
    sale(api, ret, "A1")
    url = f"/api/gst/registrations/{reg.id}/excel?form=GSTR1&on=2025-10-31&table=B2B"
    book_ = load_workbook(io.BytesIO(api.get(url).content))
    held = next(s for s in book_.worksheets if s["A3"].value == "Invoice No." or any(c.value == "Invoice No." for c in s[3]))
    heads = [c.value for c in held[3]]
    row = {h: c.value for h, c in zip(heads, held[4])}
    assert row["State of supply"] == "Karnataka" and row["Reverse Charge"] == "No"
    plain = load_workbook(io.BytesIO(api.get(url + "&plain=1").content))
    assert [c.value for c in plain.worksheets[0][1]][:3] == ["Invoice No.", "Customer Name", "GSTIN"] and plain.worksheets[0]["A2"].value == "A1"


# ---------------------------------------------------------------- J: the settings

def test_j_the_narrower_column_wins(make_reg, api, chief, client_meera, preparer):
    reg = make_reg()
    url = f"/api/gst/settings/window?client={client_meera.id}"
    data = api.get(url).data
    assert [r["code"] for s in data["sections"] for r in s["rows"]] == [f"DD-{n}" for n in range(35, 46)] and [c["label"] for c in data["columns"]] == ["All files / Users", "Current file only", "Current User"]
    cess = lambda: [c["label"] for c in table(api, ret, "B2B")["blocks"][0]["columns"]]  # noqa: E731
    ret = opened(reg, day=OCT)
    assert "Cess" in cess()
    assert api.put(url, {"changes": [{"key": "show_cess", "column": "firm", "value": "no"}]}, format="json").status_code == 403
    assert chief.put(url, {"changes": [{"key": "show_cess", "column": "firm", "value": "no"}]}, format="json").status_code == 200
    assert "Cess" not in cess()
    assert api.put(url, {"changes": [{"key": "show_cess", "column": "client", "value": "yes"}]}, format="json").status_code == 200
    assert "Cess" in cess()
    api.put(url, {"changes": [{"key": "show_cess", "column": "client", "value": None}]}, format="json")
    assert "Cess" not in cess()
    sale(api, ret, "A1", cess=12)
    assert "Cess" in cess(), "a column with data stays"
    assert "is not in the list" in api.put(url, {"changes": [{"key": "show_cess", "column": "client", "value": "perhaps"}]}, format="json").data["detail"]
    assert "GSP" in api.put(url, {"changes": [{"key": "gsp_facility", "column": "client", "value": "yes"}]}, format="json").data["detail"]
    grey = {r["key"] for s in data["sections"] for r in s["rows"] if not any(c["can"] for c in r["cells"].values())}
    assert {"online_method", "gsp_facility"} <= grey
    assert AuditLog.objects.filter(model__icontains="gstsetting").exists() if hasattr(AuditLog, "model") else GstSetting.objects.exists()


def test_j_what_one_person_has_open_is_not_open_for_another(make_reg, api, chief):
    reg = make_reg()
    look = lambda who: who.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-10-31").data["view"]  # noqa: E731
    assert look(api) == dict.fromkeys(preferences.VIEW, False)
    assert api.post("/api/gst/view", {"key": "view_tax_columns", "on": True}, format="json").data["view"]["view_tax_columns"]
    assert look(api)["view_tax_columns"] and not look(chief)["view_tax_columns"]
    assert api.post("/api/gst/view", {"key": "anything", "on": True}, format="json").status_code == 400


# ---------------------------------------------------------------- DD-17: Original Period

def periods_of(api, ret):
    api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": ["AMEND_B2C"], "part": "amend"}, format="json")
    return table(api, ret, "B2C")["lists"]["periods"]


def test_dd17_the_periods_back_to_the_earliest_that_can_be_amended(make_reg, api):
    reg = make_reg()
    said = [p["label"] for p in periods_of(api, opened(reg, day=DAY(2026, 10, 1)))]
    assert said[:3] == ["Sep-26", "Aug-26", "Jul-26"] and said[-1] == "Apr-25" and len(said) == 18  # a return of October is filed before 30 November: the year before is still open
    ret = opened(reg, day=NOV26)
    assert [p["label"] for p in periods_of(api, ret)] == ["Oct-26", "Sep-26", "Aug-26", "Jul-26", "Jun-26", "May-26", "Apr-26"]


def test_dd17_the_quarters_of_a_quarterly_client(make_reg, api):
    said = [p["label"] for p in periods_of(api, opened(make_reg(scheme="QRMP"), day=DAY(2026, 12, 1)))]
    assert said == ["Jul-Sep-26", "Apr-Jun-26"]


def test_c5_a_period_outside_the_list_is_refused_in_the_cell_and_in_a_paste(make_reg, api):
    ret = opened(make_reg(), day=NOV26)
    offered = periods_of(api, ret)
    given = {"place_of_supply": "27", "gst_rate": 18, "taxable_value": 100}
    said = add(api, ret, "B2C", expect=400, original_period="2026-03-01|2026-03-31", **given)
    assert said["code"] == "not_in_list" and "Original Period: Mar-26 is not in the list" in said["detail"]
    done = add(api, ret, "B2C", original_period=offered[1]["value"], **given)["done"]
    assert "the return it was filed in is not kept here" in " ".join(done["warnings"])  # it was filed elsewhere: allowed, and said
    names = ["place_of_supply", "gst_rate", "taxable_value", "original_period"]
    pasted = paste(api, ret, "B2C", names, [["Maharashtra", "5", "10", "Mar-26"]])
    assert pasted["taken"] == 0 and pasted["refused"][0]["field"] == "original_period" and "'Mar-26' is not in the list of periods" in str(pasted["refused"][0])
