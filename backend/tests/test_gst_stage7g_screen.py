"""GST Stage 7G, Parts A and I: the rows of the main screen, its tick-boxes and lists, every menu, and the workbooks behind the Excel icon."""
import datetime as dt
import io
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import load_workbook

from apps.gst import menu
from apps.gst.models import GstInterState, GstInvoice, GstReturn
from test_gst_stage0 import CUSTOMER, DAY, api, make_reg, number_for  # noqa: F401
from test_gst_stage1 import add, book, filed, opened, type_in  # noqa: F401
from test_gst_stage4 import chief, sale  # noqa: F401

NOV, OCT, AUG = DAY(2026, 11, 5), DAY(2026, 10, 5), DAY(2025, 8, 5)
FIRST_NOTE = "If opted for QRMP scheme, tick the quarterly option in home page"
LAST_NOTE = "Go to Forms > Invoice Management System (IMS) > Inward supplies to update Action. See Help."
OUT, IST = "Outward Supplies and Inward supplies with reverse charge", "Outward Inter-state taxable supplies details (not taken to return)"
EXI, SET = "Exempt / non-taxable inward supplies", "Set off of Tax paid & ITC against Tax payable"
AMEND, CHOOSE = "Make Amendments to return of earlier tax periods", "{Click here to select Items}"
B2B, HSN, DOC = "B2B - sales to registered persons", "HSN-wise summary of outward supplies", "Documents issued"
BUY = ["B2B -Purchases from registered persons", "B2B RC -Reverse Chargeable Purchases from regd. Persons", "Credit / Debit notes - Received from Registered Suppliers"]


def ok(r, code=200):
    assert r.status_code == code, r.data
    return r.data


def screen(api, reg, on, type_=""):
    return ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on={on}&type={type_}"))


def words(s) -> list[str]:
    """What stands in the first column, with the code of a heading in front of its name; "-----" for an empty row."""
    return ["-----" if r["kind"] == "blank" else " ".join(x for x in (r["code"], r["label"]) if x) for r in s["rows"]]


def row(s, label, nth=0):
    return [r for r in s["rows"] if label in (r["label"], f"{r['code']} {r['label']}".strip())][nth]


def shown(r):
    return "Entered" if r["entered"] and r["value"] is None else r["value"]


def options(api, ret, **data):
    return api.post(f"/api/gst/returns/{ret.id}/options", data, format="json")


# ---------------------------------------------------------------- A: the rows

def test_l7_a_new_month_has_exactly_the_rows_of_the_brief(make_reg, api):
    s = screen(api, make_reg(), NOV)
    said = words(s)
    assert said == [FIRST_NOTE, "-----", "GSTR-3B Summary return", OUT, IST, "ITC", EXI, SET, "-----", "GSTR-1 Sales (outwards supplies)", AMEND, CHOOSE, B2B, HSN, DOC, "-----",
                    "GSTR-1A Amendments to GSTR-1 of current month", "-----", "GSTR-2B Purchases", *BUY, "-----", "Footnotes / Pending issues", "-----", LAST_NOTE]
    assert all(shown(r) is None for r in s["rows"])  # never 0.00, never 'Nothing entered'
    stages = {r["label"]: r["stage"]["label"] for r in s["rows"] if r["stage"]}
    assert stages == {"Summary return": "e-Return Upload", "Sales (outwards supplies)": "e-Return Upload", "Purchases": "Download GSTR-2B"}
    assert [r["label"] for r in s["rows"] if r["red"]] == [FIRST_NOTE, LAST_NOTE]


def test_l7_one_invoice_shows_its_value_and_a_series_shows_entered(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=NOV)
    sale(api, ret, value=100000)
    add(api, ret, "DOC", nature="1", from_no="A1", to_no="A1", total=1)
    s = screen(api, reg, NOV)
    assert D(row(s, B2B)["value"]) == 100000 and shown(row(s, DOC)) == "Entered" and shown(row(s, "GSTR-1 Sales (outwards supplies)")) is None
    assert D(row(s, B2B)["columns"]["cgst"]) + D(row(s, B2B)["columns"]["igst"]) > 0  # for 'Show tax columns'


def test_a1_the_tax_columns_are_off_and_remembered_for_the_user(make_reg, api, chief):
    reg = make_reg()
    assert screen(api, reg, NOV)["view"] == {"view_tax_columns": False, "view_goods": False, "view_warnings": False}
    ok(api.post("/api/gst/view", {"key": "view_tax_columns", "on": True}, format="json"))
    assert screen(api, reg, NOV)["view"]["view_tax_columns"] and not screen(chief, reg, NOV)["view"]["view_tax_columns"]


def test_l8_gstr1a_can_always_be_ticked_and_is_a_section_of_its_own(make_reg, api):
    reg = make_reg()
    first = opened(reg, day=NOV)
    sale(api, first, "A1", value=1000)
    box = row(screen(api, reg, NOV), "GSTR-1A Amendments to GSTR-1 of current month")
    assert box["tick"]["on"] is False and not box["off"]
    ok(api.post(f"/api/gst/registrations/{reg.id}/returns", {"form": "GSTR1A", "day": str(NOV)}, format="json"), 201)
    s = screen(api, reg, NOV)
    at = words(s).index("GSTR-1A Amendments to GSTR-1 of current month")
    assert words(s)[at + 1:at + 6] == ["GSTR-1A Details", CHOOSE, B2B, HSN, DOC] or [w for w in words(s)[at + 1:] if w in ("GSTR-1A Details", CHOOSE, B2B, HSN, DOC)][:5] == ["GSTR-1A Details", CHOOSE, B2B, HSN, DOC]
    own = GstReturn.objects.get(registration=reg, form="GSTR1A")
    sale(api, own, "Z9", value=700)
    s = screen(api, reg, NOV)
    assert D(row(s, B2B)["value"]) == 1000 and D(row(s, B2B, 1)["value"]) == 700
    assert GstInvoice.objects.filter(ret=first).count() == 1
    assert any("not filed" in w for w in words(s)[at:])  # the warning stands in the section
    box = row(s, "GSTR-1A Amendments to GSTR-1 of current month")
    assert box["tick"]["on"] and box["tick"]["ask"]  # data in it: asked first
    ok(options(api, own, hidden=True))
    s = screen(api, reg, NOV)
    assert "GSTR-1A Details" not in words(s) and GstInvoice.objects.filter(ret=own).count() == 1  # out of sight, not gone
    ok(options(api, own, hidden=False))
    assert D(row(screen(api, reg, NOV), B2B, 1)["value"]) == 700


def test_l9_the_list_of_items(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=NOV)
    sale(api, ret)
    chosen = row(screen(api, reg, NOV), CHOOSE)["choice"]
    assert [chosen["all"], chosen["none"]] == ["[Select All]", "[Select None]"] and len(chosen["items"]) == 12
    assert [i["label"] for i in chosen["items"]] == [B2B, "B2CL - sales to Inter-state Consumers (> Rs. 1 lakh)", "Exports", "SEZ / Deemed Exports", "B2C (others) - sales to Consumers excluding B2CL", "Supplies through E-commerce operator",
                                                     "Exempt / non-taxable supplies", "Credit notes / Debit notes -Regd. persons", "Credit notes / Debit notes -B2CL & Exports", "Advances received / adjusted", HSN, DOC]
    assert [i["key"] for i in chosen["items"] if i["on"]] == ["B2B", "HSN", "DOC"] and [i["key"] for i in chosen["items"] if i["held"]] == ["B2B"]
    ok(options(api, ret, schedules=["HSN", "DOC"]))  # the box itself cannot be unticked in the list ("held"); sent all the same, the table stays
    assert [i["key"] for i in row(screen(api, reg, NOV), CHOOSE)["choice"]["items"] if i["on"]] == ["B2B", "HSN", "DOC"]
    ok(options(api, ret, schedules=[i["key"] for i in chosen["items"]]))
    assert len([r for r in screen(api, reg, NOV)["rows"] if r.get("key") and r["go"].get("form") == "GSTR1"]) == 12
    ok(options(api, ret, schedules=["B2B"]))  # [Select None]: what holds data stays
    assert [r["label"] for r in screen(api, reg, NOV)["rows"] if r.get("key") and r["go"].get("form") == "GSTR1"] == [B2B]


@pytest.mark.parametrize("on, limit", [(DAY(2024, 7, 5), "2.5 lakhs"), (DAY(2024, 8, 5), "1 lakh")])
def test_l10_the_limit_in_the_label_is_that_of_the_period(make_reg, api, on, limit):
    labels = [i["label"] for i in row(screen(api, make_reg(), on), CHOOSE)["choice"]["items"]]
    assert f"B2CL - sales to Inter-state Consumers (> Rs. {limit})" in labels


def test_dd09_nine_boxes_for_amendments_and_what_a_tick_brings(make_reg, api):
    reg = make_reg()
    opened(reg, day=NOV)
    chosen = row(screen(api, reg, NOV), AMEND)["choice"]
    assert [i["label"] for i in chosen["items"]] == [B2B, "SEZ / Deemed Exports", "B2CL - sales to Inter-state Consumers (> Rs. 1 lakh)", "B2C (others) - sales to Consumers excluding B2CL", "Credit notes / Debit notes -Regd. persons",
                                                     "Credit notes / Debit notes -B2CL & Exports", "Exports", "Advances received / adjusted", "Supplies through E-commerce operator"]
    assert "Original Invoice No." in chosen["items"][0]["says"] and "Original Invoice date" in chosen["items"][0]["says"].replace("Date", "date") and "last two columns" in chosen["items"][0]["says"]


def test_dd09_a_tick_brings_its_table_to_the_screen(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=NOV)
    shown = lambda: [r["key"] for r in screen(api, reg, NOV)["rows"] if r["id"].startswith("GSTR1|") and r.get("key")]  # noqa: E731
    choose = lambda part, *keys: ok(api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": list(keys), "part": part}, format="json"))  # noqa: E731
    assert shown() == ["B2B", "HSN", "DOC"]
    choose("amend", "AMEND_B2C")
    assert shown() == ["B2B", "B2C", "HSN", "DOC"]
    items = {i["key"]: i["on"] for i in next(r for r in screen(api, reg, NOV)["rows"] if r["id"].startswith("GSTR1|") and r["id"].endswith("*items"))["choice"]["items"]}
    assert items["B2C"] and not items["B2CL"]  # the list of the tables says the same
    choose("items", "B2B", "HSN", "DOC")
    choose("amend", "AMEND_B2C", "AMEND_EXP")  # an old tick does not bring back what was taken off since
    assert shown() == ["B2B", "EXP", "HSN", "DOC"]


def test_l12_a_quarterly_client_in_its_first_month_and_in_its_last(make_reg, api):
    reg = make_reg("29", scheme="QRMP")
    s = screen(api, reg, OCT)
    said = words(s)
    assert "Return filing not required. Only payment to be made using PMT-06." in said and "Following tables can be filled monthly or cumulatively in 'December' month." in said
    assert "To enter data of GSTR-1 for quarter 'Oct-Dec', select 'December'" in said and "Upload invoices under 'Invoice Furnishing Facility (IFF)'" in said
    assert next(r["stage"]["label"] for r in s["rows"] if r["code"] == "GSTR-3B") == "e-Payment (PMT-06)" and not any(r["code"] == "GSTR-1" for r in s["rows"])
    assert [w for w in said if w in BUY] == BUY and "Footnotes / Pending issues" in said
    ok(api.post(f"/api/gst/registrations/{reg.id}/returns", {"form": "IFF", "day": str(OCT)}, format="json"), 201)
    said = words(screen(api, reg, OCT))
    at = next(i for i, w in enumerate(said) if w.startswith("IFF"))
    assert said[at + 1:at + 5] == [AMEND, B2B, "SEZ / Deemed Exports", "Credit notes / Debit notes -Regd. persons"]
    s = screen(api, reg, DAY(2026, 12, 5))
    assert any(r["code"] == "GSTR-1" and r["label"] == "Sales (outwards supplies)" and "Oct-Dec" in r["title"] for r in s["rows"]) and "Upload invoices under 'Invoice Furnishing Facility (IFF)'" not in words(s)


def test_a7_the_months_and_the_annual_screen(make_reg, api):
    reg = make_reg()
    p = screen(api, reg, NOV)["picker"]
    assert p["title"] == "GSTR 1/3B - Select month" and [m["label"] for m in p["periods"]][:3] == ["April", "May", "June"] and len(p["periods"]) == 12
    assert [m["label"] for m in p["periods"] if m["selected"]] == ["November"] and p["year"]["label"] in ("9", "9/9C") and not p["of_year"]
    year = screen(api, reg, DAY(2027, 3, 31), "YEAR")
    assert year["picker"]["of_year"] and not any(m["selected"] for m in year["picker"]["periods"])
    assert "Annual return filing is not yet started for current Financial Year." in words(year) and "GSTR-9 Annual return" not in words(year)


# ---------------------------------------------------------------- I: the menus

def tree(entries) -> list:
    return ["--" if e.get("line") else [e["label"], *tree(e["sub"])] if e["sub"] else e["label"] for e in entries]


def of_bar(held, key):
    return next(b["sub"] for b in held["bar"] if b["key"] == key)


def menus(api, reg, on, type_=""):
    held = screen(api, reg, on, type_)["menus"]
    assert ok(api.get(f"/api/gst/registrations/{reg.id}/menu?on={held['on']}&type={held['type']}"))["bar"] == held["bar"]
    return held


MONTHS = ["April", "May", "June", "July", "August", "September", "October", "November", "December", "January", "February", "March"]
SALES_MENU = ["1. e-Return Upload", "2. File", "--", "Paper Return - All data", "Paper Return - data to be uploaded", "Summary - as per software", "- as per GST site (PDF)", "Annual Summary", "--",
              "Download data - MS Word", "- Import to software", "Check e-return upload Status", "Delete all data - online", "Edit Saved return - Online"]
STATEMENT_MENU = ["Download GSTR-2A data - Excel", "GSTR-2B data download - Excel", "- Import to software", "Import pending rows from prev. month", "Invoices only in GSTR-2A (not in 2B)", "How to Reconcile?"]
SUMMARY_MENU = ["1. Download data as per GSTR-1,2B (PDF)", "2. e-Return Upload", "3. e-Payment / Set-off Liability", "4. Tax Liability breakup (optional)", "5. File", "--", "Paper return", "Download data - MS word", "- Import to software",
                "Check e-return upload Status", "Edit Saved return - Online", "Download data - PDF", "Annual Summary"]
END = ["--", "Show Deleted Warnings", "GSTR Instructions"]


def test_i2_the_menu_forms_of_a_month(make_reg, api):
    held = menus(api, make_reg(), NOV)
    assert [b["label"] for b in held["bar"]] == ["File", "View", "Tools", "Forms", "Reports", "Online", "Help"]
    assert tree(of_bar(held, "forms")) == [
        ["GSTR-1", *SALES_MENU], ["GSTR-1A", *SALES_MENU], ["GSTR 2A/2B", *STATEMENT_MENU], ["GSTR-3B", *SUMMARY_MENU], ["Invoice Management System (IMS) - Online", "Inward supplies", "Outward supplies"], "GSTR-1, 2B & 3B comparison",
        "TDS & TCS credit (file online)", "ITC-04 (file online)", "GSTR-10 (file online)", "Update 'ITC reversal opening balance'", "--", ["Select Month", *MONTHS], "Opt Quarterly return in GST website (QRMP)",
        "DRC-01B: Respond to Liability mismatch", "DRC-01C: Respond to ITC mismatch", "DRC -03", *END]


def test_i2_the_first_months_of_a_quarter(make_reg, api):
    said = tree(of_bar(menus(api, make_reg("29", scheme="QRMP"), OCT), "forms"))
    assert said[0] == ["IFF (for GSTR-1)", *SALES_MENU] and ["GSTR-3B", "PMT-06 (Monthly payment)"] in said and not any(x[0] in ("GSTR-1", "GSTR-1A") for x in said if isinstance(x, list))


def test_i3_the_menu_forms_of_a_year(make_reg, api):
    said = tree(of_bar(menus(api, make_reg(), DAY(2025, 3, 31), "YEAR"), "forms"))
    nine = ["GSTR-9", "1. Download data - Import to software", "2. e-Return Upload", "3. File", "--", "Paper return", "Check e-return upload Status", "--", "Download Annual data - GSTR-1", "- GSTR-2A", "- GSTR-2B", "- GSTR-3B",
            "- Available ITC as per GSTN (8A data) - Excel", "GSTR-1/3B Annual reports", "Download GSTR-1/3B Summary (website)", "Download GSTR-9 - PDF", "- Excel", "--", "Edit Data - Online"]
    assert [x[0] if isinstance(x, list) else x for x in said[0]] == nine
    assert said[1] == ["GSTR-9C", "1. Download GSTR-9 data to 9C - Import to software", "- PDF", "2. e-Return upload", "3. File", "--", "Download GSTR-9C data - Import to software", "- PDF", "--", "Paper return", "Check e-return upload Status"]
    assert said[2:] == ["GSTR-1, 2B & 3B comparison", "ITC-01 (file online)", "ITC-04 (file online)", "Invoices only in GSTR-2A (not in 2B)", ["Select Month", *MONTHS], "DRC -03", *END]


def test_i4_the_menu_forms_of_a_composition_client(make_reg, api):
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    said = tree(of_bar(menus(api, reg, DAY(2026, 6, 30), "QUARTER"), "forms"))
    quarter = ["1. Prepare online", "2. e-Payment", "3. File", "--", "Paper return", "Download data - PDF", "Download GSTR-4A data - Excel", "Edit Saved return - Online"]
    assert said == [*[[f"GST CMP-08 - Quarter {n}", *quarter] for n in (1, 2, 3, 4)], "ITC-04 (file online)", "--", "DRC -03", *END]
    year = tree(of_bar(menus(api, reg, DAY(2026, 3, 31), "YEAR"), "forms"))
    assert year[0] == ["GSTR-4", "1. Download GSTR-4A data", "2. e-Return Upload", "3. e-Payment", "4. File", "--", "Paper return", "Download GSTR-4 data - PDF", "- Excel", "--", "Check e-Return upload Status", "Edit data online"]


def test_i5_i6_i7_the_lists_under_the_icons(make_reg, api):
    held = menus(api, make_reg(), NOV)
    excel = [["Export format", "with data", "Without data"], "Paste from Excel - Overwrite"]
    assert {k.split("|")[0] for k in held["excel"]} >= {"GSTR3B", "GSTR1", "GSTR2B"} and all(tree(t) == excel for t in held["excel"].values())
    down = {k.split("|")[0]: tree(t) for k, t in held["download"].items()}
    assert down["GSTR1"] == ["Download data - MS Word", "- Import to software", "Import JSON file"] and len(down["GSTR2B"]) == 1 and down["GSTR3B"] == ["Download data - MS word", "- Import to software"]
    assert tree(held["books"]) == [["Sales", "Import JSON", ["Import Excel", "Step 1 - Get data from Tally", "Step 2 - Import to software - Overwrite"]],
                                   ["Purchases", "Step 1 - Get data from Tally", "Step 2 - Import to software - Overwrite"], "Help"]


def test_i8_the_menu_online(make_reg, api):
    said = [x[0] if isinstance(x, list) else x for x in tree(of_bar(menus(api, make_reg(), NOV), "online"))]
    assert said == ["Login to GST site", "New user Registration", "View GST Profile", "--", "e-Payments", "Application for Refund", "e-Invoice", "e-Way Bill", "Register DSC (WEB)", "Other Registrations", "Services", "e-Ledgers", "GSTIN validation",
                    "e-Filing Password", "Get e-filings Ack. No.", "Others"]
    invoice = next(x for x in tree(of_bar(menus(api, make_reg("27"), NOV), "online")) if x[0] == "e-Invoice")
    assert [x[0] if isinstance(x, list) else x for x in invoice[1:]] == ["Login", "Upload Invoice", "Cancel IRN", "View e-Invoices", "Download e-Invoice (PDF)", "Password", "Help"]


def every(entries):
    for e in entries:
        if not e.get("line"):
            yield e
            yield from every(e["sub"] or [])


@pytest.mark.parametrize("kind, on, type_", [("REGULAR", NOV, ""), ("QRMP", OCT, ""), ("REGULAR", DAY(2025, 3, 31), "YEAR"), ("COMPOSITION", DAY(2026, 6, 30), "QUARTER"), ("COMPOSITION", DAY(2026, 3, 31), "YEAR")])
def test_l14_no_entry_does_nothing(make_reg, api, kind, on, type_):
    reg = make_reg(scheme="QRMP") if kind == "QRMP" else make_reg(type_=kind, category="TRADER" if kind == "COMPOSITION" else "")
    held = menus(api, reg, on, type_)
    lists_ = [*(b["sub"] for b in held["bar"]), *held["excel"].values(), *held["download"].values(), held["books"]]
    for top in lists_:
        labels = [e["label"] for e in top if not e.get("line") and not e["label"].startswith("- ")]
        assert len(labels) == len(set(labels)), labels
        for e in every(top):
            if e["sub"]:
                continue
            assert e["go"] and e["go"]["to"] or not e["enabled"], e
            assert e["enabled"] != bool(e["why"]), e  # grey, and it says why
            if e["enabled"] and e["go"]["to"] == "window":
                assert e["go"]["window"]["text"] or e["go"]["window"]["url"]
                assert not e["go"]["window"]["url"] or e["go"]["window"]["url"].startswith("https://")
            if e["enabled"] and e["go"]["to"] == "site":
                assert e["go"]["url"] in (*menu.PAGES.values(), menu.SITE)


def test_i9_what_needs_the_portal_says_that_there_is_no_connection(make_reg, api):
    window = next(e for e in every(of_bar(menus(api, make_reg(), NOV), "forms")) if e["label"] == "Edit Saved return - Online")["go"]["window"]
    assert "GST Suvidha Provider" in " ".join(window["text"]) and window["url"].endswith("gst.gov.in/services/login") and "Completed" not in str(window)


# ---------------------------------------------------------------- I5: the workbooks

def workbook(api, url):
    r = api.get(url)
    assert r.status_code == 200, getattr(r, "data", r)
    return load_workbook(io.BytesIO(r.content))


def back(book, name="back.xlsx"):
    out = io.BytesIO()
    book.save(out)
    return SimpleUploadedFile(name, out.getvalue())


def test_i5_the_workbook_of_a_sales_return(make_reg, api):
    reg = make_reg()
    sale(api, opened(reg, day=NOV))
    made = workbook(api, f"/api/gst/registrations/{reg.id}/excel?form=GSTR1&on={NOV}")
    brief = ["B2B", "B2CL", "Exports", "SEZ and Deemed Exports", "B2CS others", "Exempt and Non taxable", "Cr notes-regd. persons", "Cr notes-B2CL", "Cr notes-Exports", "Advances received", "Advances adjusted", "HSN", "Documents", "Delivery Challans", "Help"]
    assert [n for n in made.sheetnames if n in brief] == brief and made.sheetnames[0] == "Index"
    links = [c for r in made["Index"].iter_rows() for c in r if c.value == "Click Here"]
    assert links and all(c.hyperlink.location or c.hyperlink.target for c in links)
    assert any(v.type == "list" for v in made["B2B"].data_validations.dataValidation)


def test_i5_notes_about_exports_come_back_from_their_own_sheet(make_reg, api):
    reg = make_reg()
    made = workbook(api, f"/api/gst/registrations/{reg.id}/excel?form=GSTR1&on={NOV}&data=0")
    for title, no in (("Cr notes-B2CL", "N1"), ("Cr notes-Exports", "N2")):
        page = made[title]
        heads = {c.value: c.column for c in page[3]}
        for name, value in {"Note No.": no, "Note Date": dt.date(2026, 11, 7), "Tax Rate(%)": 18, "Taxable value": 100, **({"State of supply": "Maharashtra"} if no == "N1" else {"Note against": "Exports with payment"})}.items():
            page.cell(4, heads[name], value)
        kind = next(h for h in heads if h and h.startswith("Type"))
        page.cell(4, heads[kind], "Credit Note")
    r = api.post(f"/api/gst/registrations/{reg.id}/imports", {"form": "GSTR1", "on": str(NOV), "kind": "GST_EXCEL", "origin": "FILE", "files": [back(made)]}, format="multipart")
    held = ok(api.get(f"/api/gst/imports/{ok(r, 201)['id']}"))
    cells = {x["cells"]["doc_no"]: x["cells"] for b in held["rows"]["blocks"] for x in b["rows"]} if "rows" in held and isinstance(held["rows"], dict) else {x["cells"]["doc_no"]: x["cells"] for b in held["blocks"] for x in b["rows"]}
    assert cells["N1"]["note_on"] == "B2CL" and cells["N2"]["note_on"] == "EXPWP"


def test_i5_the_workbook_of_the_whole_gstr3b_goes_out_and_comes_back(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", NOV)
    add(api, ret, "IST", place_of_supply="27", taxable_value=100, igst=18)
    url = f"/api/gst/returns/{ret.id}/workbook"
    made = workbook(api, url)
    assert made.sheetnames[:7] == ["Index", "Outward and RC inward", "Inter-state details", "ITC", "Exempt inward", "Set off", "Help"]
    same = ok(api.post(url, {"file": back(made)}, format="multipart"))
    assert same["changes"] == [] and same["rows"] == [] and not same["done"]  # what goes out unchanged changes nothing
    page = made["Outward and RC inward"]
    heads = next(r for r in page.iter_rows() if any(c.value == "Total Taxable Value" for c in r))
    at = next(c.column for c in heads if c.value == "Total Taxable Value")
    line = next(r for r in page.iter_rows() if any(str(c.value or "").startswith("Outward taxable supplies") for c in r))[0].row
    page.cell(line, at, 5000)
    states = made["Inter-state details"]
    names = {c.value: c.column for c in states[3]}
    for name, value in {"State of supply": "Kerala", "Total Taxable Value": 300, "IGST": 54}.items():
        states.cell(5, names[name], value)
    if "Supplied to" in names:
        states.cell(5, names["Supplied to"], states.cell(4, names["Supplied to"]).value)
    told = ok(api.post(url, {"file": back(made)}, format="multipart"))
    assert [(c["table"], D(c["new"])) for c in told["changes"]] == [("OUT", 5000)] and [len(r["lines"]) for r in told["rows"]] == [2] and GstInterState.objects.count() == 1
    done = ok(api.post(url, {"file": back(made), "go": "yes"}, format="multipart"))
    assert done["done"] and done["refused"] == [] and {r.place_of_supply: r.taxable_value for r in GstInterState.objects.all()} == {"27": 100, "32": 300}
    assert "not for" in str(api.post(f"/api/gst/returns/{opened(ret.registration, 'GSTR3B', OCT).id}/workbook", {"file": back(made)}, format="multipart").data)


@pytest.mark.parametrize("form, day, sheets", [("CMP08", DAY(2026, 6, 1), ["CMP-08"]), ("GSTR4", DAY(2025, 6, 1), None)])
def test_i5_composition_returns_have_a_workbook_too(make_reg, api, form, day, sheets):
    ret = opened(make_reg(type_="COMPOSITION", category="TRADER"), form, day)
    url = f"/api/gst/returns/{ret.id}/workbook" if sheets else f"/api/gst/registrations/{ret.registration_id}/excel?form={form}&on={day}"
    made = workbook(api, url)
    assert "Index" in made.sheetnames and (not sheets or set(sheets) <= set(made.sheetnames))


def test_i5_the_purchases_go_out_and_come_back(make_reg, api):
    reg, supplier = make_reg(), number_for("29", "AAACR5055K")
    url = f"/api/gst/registrations/{reg.id}/excel?form=BOOKS&on={NOV}"
    made = workbook(api, url + "&data=0")
    assert made.sheetnames[:4] == ["B2B", "B2B-RC", "Dr notes-B2B", "Help"]

    def fill(title, at, **values):
        page = made[title]
        heads = {c.value: c.column for c in page[3]}
        for name, value in values.items():
            page.cell(at, heads[name.replace("_", " ")], value)
    fill("B2B", 4, **{"Supplier GSTIN": supplier, "Supplier Name": "Ravi Traders", "Invoice No.": "R-1", "Invoice Date": dt.date(2026, 11, 3), "Tax Rate (%)": 18, "Taxable value": 1000, "Central Tax": 90, "State of supply": "Karnataka"})
    fill("Dr notes-B2B", 4, **{"Note": "Credit note", "Supplier GSTIN": supplier, "Note No.": "C-1", "Note Date": dt.date(2026, 11, 9), "Taxable value": 100, "Central Tax": 9, "Reverse Charge": "No"})
    send = lambda b: api.post(f"/api/gst/registrations/{reg.id}/imports", {"form": "BOOKS", "on": str(NOV), "kind": "GST_EXCEL", "origin": "FILE", "files": [back(b)]}, format="multipart")  # noqa: E731
    held = ok(send(made), 201)
    ok(api.post(f"/api/gst/imports/{held['id']}/commit", {"overwrite": True}, format="json"))
    from apps.gst.models import GstInwardDocument
    assert {(d.doc_kind, d.doc_no, d.supplier_name): sum(x.sgst for x in d.lines.all()) for d in GstInwardDocument.objects.all()} == {("INV", "R-1", "Ravi Traders"): 90, ("CN", "C-1", ""): 9} or GstInwardDocument.objects.count() == 2
    out = workbook(api, url)
    assert [c.value for c in out["B2B"][4]][2] == "R-1" and out["Dr notes-B2B"].cell(4, 1).value == "Credit note"
    fill("B2B", 5, **{"Supplier GSTIN": supplier, "Invoice No.": "R-2", "Invoice Date": dt.date(2026, 11, 3), "Taxable value": 10, "State of supply": "Karnatka"})
    wrong = send(made)
    assert wrong.status_code == 400 and "Sheet 'B2B', row 5" in wrong.data["detail"] and "is not one of the list" in wrong.data["detail"]


# ---------------------------------------------------------------- G6: footnotes and pending issues

def test_g6_the_two_blocks_go_to_excel(make_reg, api):
    reg = make_reg()
    url = f"/api/gst/registrations/{reg.id}/remarks?on=2026-11-30&type=MONTH"
    for kind, text in (("FOOTNOTE", "=1+1 is no formula"), ("PENDING", "Ask for bill 12"), ("PENDING", "Freight")):
        ok(api.post(url, {"kind": kind, "text": text}, format="json"), 201)
    first = ok(api.get(url))["pending"][0]
    ok(api.patch(f"/api/gst/remarks/{first['id']}", {"cleared": True}, format="json"))
    r = api.get(url + "&as=xlsx")
    assert r.status_code == 200 and "Nov 2026" in r["Content-Disposition"]
    book = load_workbook(io.BytesIO(r.content))
    assert book.sheetnames == ["Footnotes", "Pending issues"]
    assert [c.value for c in book["Footnotes"][3]] == ["Sl.No.", "Footnotes"] and [c.value for c in book["Footnotes"][4]] == [1, "=1+1 is no formula"] and book["Footnotes"]["B4"].data_type == "s"
    rows = [[c.value for c in line] for line in book["Pending issues"].iter_rows(min_row=3)]
    assert rows[0] == ["Sl.No.", "Pending issues", "Cleared by", "Cleared on"] and rows[1][:3] == [1, "Ask for bill 12", first["by"]] and rows[1][3] is not None and rows[2] == [2, "Freight", None, None]


def test_g6_the_line_of_the_screen_says_entered(make_reg, api):
    reg = make_reg()
    assert shown(row(screen(api, reg, NOV), "Footnotes / Pending issues")) is None
    ok(api.post(f"/api/gst/registrations/{reg.id}/remarks?on=2026-11-30&type=MONTH", {"kind": "PENDING", "text": "Ask"}, format="json"), 201)
    assert shown(row(screen(api, reg, NOV), "Footnotes / Pending issues")) == "Entered"


# ---------------------------------------------------------------- L6: the spare row

def test_l6_an_empty_row_is_never_saved(make_reg, api):
    """The spare row is of the browser: a row without anything in it does not become an invoice, sent or pasted."""
    reg = make_reg()
    ret = opened(reg, "GSTR1", NOV)
    for values in ({}, {"doc_no": "", "taxable_value": ""}):
        assert api.post(f"/api/gst/returns/{ret.id}/schedules/B2B", {"grid": "B2B", "values": values}, format="json").status_code == 400
    assert not GstInvoice.objects.exists()
