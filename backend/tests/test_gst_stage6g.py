"""GST Stage 6G, Part G: the annual screen (G1), the menu Forms with its papers and tasks (G2), layouts by date (G3)."""
import datetime as dt
import io
import zipfile
from decimal import Decimal as D
from xml.dom import minidom

import pytest
from django.utils import timezone
from openpyxl import load_workbook

from apps.core.models import AuditLog, Firm, User
from apps.gst import annual_recon, figures, forms, menu, paper, registrations, screens, tasks, vault
from apps.gst.models import DELETING, GstInvoice, GstRateParam, GstReturn, GstSession, GstTask, GstTurnover, GstTypeSpan
from apps.gst.periods import MONTH, YEAR, Period

from gst_files import upload
from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, key, make_reg, number_for, portal, signed_in  # noqa: F401
from test_gst_stage1 import add, chief, filed, opened, type_in  # noqa: F401
from test_gst_stage3 import RAJ, doc, ok
from test_gst_stage4 import step, with_amendments
from test_gst_stage5 import FY, YEAR_25, invoice, nine, note, on_form, two_years  # noqa: F401

pytestmark = pytest.mark.django_db
JUNE = Period.containing(MONTH, DAY(2024, 6, 1))
YEAR_24 = Period.year(FY)
TODAY = timezone.localdate


def of(reg, tail, **query):
    asked = "&".join(f"{k}={v}" for k, v in query.items())
    return f"/api/gst/registrations/{reg.id}/{tail}{'?' + asked if asked else ''}"


def screen(api, reg, on=YEAR_25, type_=YEAR):
    return ok(api.get(of(reg, "screen", on=on, type=type_)))


def forms_menu(api, reg, on, type_=MONTH) -> dict:
    """The menu Forms as {(submenu, entry): entry}; "" for what stands in the menu itself."""
    held = ok(api.get(of(reg, "menu", on=on, type=type_)))
    out = {}

    def take(entries, where):
        for e in entries:
            if e.get("line"):
                continue
            if e["sub"]:
                take(e["sub"], where or e["key"])
            else:
                out[where, e["key"]] = e
    take(next(m["sub"] for m in held["bar"] if m["key"] == "forms"), "")
    return out


def on_paper(api, reg, kind, on, type_=MONTH) -> dict:
    return ok(api.get(of(reg, f"papers/{kind}", on=on, type=type_)))


def table(held, title) -> dict:
    """{first cell: {heading: cell}} of the table whose title begins so"""
    t = next(t for t in held["tables"] if t["title"].startswith(title))
    names = [c["label"] for c in t["columns"]]
    return {r["cells"][0]: dict(zip(names, r["cells"], strict=True)) for r in t["rows"]}


@pytest.fixture
def purchases(make_reg):
    """A year with everything the two yearly checks have a part for."""
    reg = make_reg()
    d = DAY(2024, 6, 4)
    doc(reg, "GSTR2B", JUNE, "A-1", day=d), doc(reg, "GSTR2A", YEAR_24, "A-1", day=d), doc(reg, "BOOKS", JUNE, "A-1", day=d)
    doc(reg, "GSTR2A", YEAR_24, "LATE-9", day=d, gstin=RAJ), doc(reg, "BOOKS", JUNE, "LATE-9", day=d, gstin=RAJ)
    doc(reg, "GSTR2B", JUNE, "RC-1", day=d, rc=True), doc(reg, "BOOKS", JUNE, "RC-1", day=d, rc=True)
    doc(reg, "GSTR2B", JUNE, "CN-1", day=d, kind="CN", value=100, cgst=9), doc(reg, "GSTR2A", YEAR_24, "CN-1", day=d, kind="CN", value=100, cgst=9)
    return reg


# ---------------------------------------------------------------- G1. the annual screen

def test_g1_the_two_yearly_checks_have_three_parts_each(purchases, api):
    held = screen(api, purchases)
    assert [(x["key"], x["label"]) for x in held["yearly"]] == [("R2A", "GSTR-2A Annual Reconciliation"), ("R2B", "GSTR-2B Annual Reconciliation")]
    a, b = held["yearly"]
    assert [r["label"] for r in a["rows"]] == [r["label"] for r in b["rows"]] == ["B2B", "B2B RC", "Credit / Debit notes"]
    assert [r["count"] for r in a["rows"]] == [2, 0, 1] and [r["count"] for r in b["rows"]] == [1, 1, 1]
    assert (b["rows"][0]["value"], b["rows"][2]["value"], b["rows"][2]["cgst"]) == ("1000.00", "-100.00", "-9.00") and b["rows"][0]["note"] == "In the books: 2"
    nine_ = next(f for f in held["forms"] if f["form"] == "GSTR9")
    assert not {"R2A", "R2B"} & {s["key"] for s in nine_["schedules"]}  # they are lines of their own, not of GSTR-9
    assert "yearly" not in screen(api, purchases, DAY(2024, 6, 30), MONTH)


def test_g1_a_part_shows_only_its_documents_and_only_2a_has_the_rate(purchases, api):
    get = lambda k, **q: ok(api.get(of(purchases, f"yearly/{k}", on=YEAR_25, **q)))  # noqa: E731
    a, b = get("R2A", part="B2B"), get("R2B", part="B2B")
    said = lambda d: {v["label"]: v["count"] for v in d["views"]}  # noqa: E731
    assert said(a) == {"Partially Matched": 0, "2A only": 0, "Not in 2A": 0, "Matched": 2} and said(b) == {"Partially Matched": 0, "2B only": 0, "Not in 2B": 1, "Matched": 1}
    assert (a["with_rate"], b["with_rate"]) == (True, False) and a["rows"][0]["sides"][0]["rates"] == "18"
    notes = get("R2B", part="NOTES")
    assert said(notes)["2B only"] == 1 and notes["rows"][0]["sides"][0]["doc_no"] == "CN-1" and notes["summary"][0]["taxable_value"] == "-100.00"
    assert [(p["key"], p["count"]) for p in get("R2B")["parts"]] == [("B2B", 2), ("RC", 1), ("NOTES", 1)]  # the books' one that is not in 2B counts too
    everything = get("R2B")
    assert sum(v["count"] for v in everything["views"]) == 4 and everything["part"] == ""


def test_g1_the_lines_count_what_the_check_finds_when_it_is_opened(purchases, api):
    """The screen adds up in the database, the check reads every document: a corrected one must count once in both."""
    d = DAY(2024, 6, 4)
    doc(purchases, "GSTR2B", Period.containing(MONTH, DAY(2024, 7, 1)), "A-1", day=d, value=800, cgst=72, amended=True, original_no="A-1", original_date=d)
    doc(purchases, "GSTR2B", JUNE, "IMP", day=d, kind="BOE", cgst=0, igst=180, gstin="")
    lines = annual_recon.lines(purchases, YEAR_24)[1]["rows"]
    for r in lines:
        whole = annual_recon.payload(purchases, FY, "R2B", part=r["part"])["summary"][0]
        assert (r["value"], r["igst"], r["cgst"]) == (whole["taxable_value"], whole["igst"], whole["cgst"]), r
    assert [r["label"] for r in lines] == ["B2B", "B2B RC", "Credit / Debit notes", "Imports and ISD"] and lines[0]["value"] == 800


def test_g1_before_the_year_is_over_there_is_the_message(make_reg, api):
    reg = make_reg()
    year = Period.containing(YEAR, TODAY())
    held = screen(api, reg, year.end)
    assert held["season"] == "Annual return filing is not yet started for current Financial Year"
    f = next(f for f in held["forms"] if f["form"] == "GSTR9")
    assert f["start"] == {"can": False, "why": held["season"]} and not f["actions"]
    upload_ = forms_menu(api, reg, year.end, YEAR)["GSTR9", "upload"]  # the menus themselves, entry by entry: test_gst_stage7g_screen.py
    assert not upload_["enabled"] and upload_["why"] == held["season"]
    assert screen(api, reg)["season"] == ""


def test_g1_the_data_of_the_year_says_what_is_here_and_what_is_not(two_years, api):
    held = ok(api.get(of(two_years, "year-data", on=YEAR_25)))
    line = lambda form, period: next(r for r in held["rows"] if (r["form"], r["period"]) == (form, period))  # noqa: E731
    assert line("GSTR1", "Jun 2024")["here"] and line("GSTR1", "Jun 2024")["filed_on"] and not line("GSTR1", "Aug 2024")["here"]
    assert len([r for r in held["rows"] if r["form"] == "GSTR1"]) == len([r for r in held["rows"] if r["form"] == "GSTR3B"]) == 12
    assert held["missing"] == len([r for r in held["rows"] if not r["here"]]) and "GST Suvidha Provider" in held["not_connected"]
    refused = ok(api.post(of(two_years, "year-data"), {"form": "GSTR3B", "on": "2024-08-31"}, format="json"), 400)
    assert refused["code"] == "not_connected" and not GstReturn.objects.filter(registration=two_years, form="GSTR3B").exists()  # nothing was made for it
    assert "not over yet" in str(api.post(of(two_years, "year-data"), {"form": "GSTR3B", "on": TODAY().isoformat()}, format="json").data)


def test_g1_the_data_of_the_year_is_asked_for_one_by_one(two_years, api, portal):
    vault.save(two_years, "GSP", "meera.gst", "")
    waits = ok(api.post(of(two_years, "year-data"), {"form": "GSTR3B", "on": "2024-08-31"}, format="json"), 202)
    assert waits["waiting"]["id"]  # somebody has to sign in: the browser stops there
    GstSession.objects.all().delete()
    signed_in(two_years)
    done = ok(api.post(of(two_years, "year-data"), {"form": "GSTR3B", "on": "2024-09-30"}, format="json"))
    assert done["done"]["form"] == "GSTR3B"
    got = ok(api.post(of(two_years, "year-data"), {"form": "GSTR1", "on": "2024-08-31"}, format="json"), 202)
    assert next(r for r in ok(api.get(of(two_years, "year-data", on=YEAR_25)))["rows"] if (r["form"], r["period"]) == ("GSTR1", "Aug 2024"))["import"] == got["import"]


# ---------------------------------------------------------------- G2. the menu

def test_g2_the_menu_has_every_item_of_the_brief(two_years, api):
    held = forms_menu(api, two_years, DAY(2024, 6, 30))
    want = {"GSTR1": ("upload", "file", "paper", "status", "reset", "edit", "annual_summary"), "GSTR2B": ("pending", "only2a"), "GSTR3B": ("data", "upload", "setoff", "breakup", "file", "paper", "software", "status", "annual_summary"),
            "": ("opening", "compare", "DRC01B", "DRC01C", "DRC03", "TDS_TCS", "ITC04", "GSTR10", "quarterly", "cleared", "guide")}
    assert {(g, i) for g, items in want.items() for i in items} <= set(held)
    assert [held["GSTR3B", k]["label"][:2] for k in ("data", "upload", "setoff", "breakup", "file")] == ["1.", "2.", "3.", "4.", "5."]
    year = forms_menu(api, two_years, YEAR_25, YEAR)
    assert {("GSTR9", k) for k in ("yeardata", "upload", "file", "year1", "year2a", "year2b", "year3b", "8a", "paper")} | {("GSTR9C", k) for k in ("from9", "upload", "file")} | {("", "ITC01")} <= set(year)
    assert not year["GSTR9C", "upload"]["enabled"] and "GSTR-9" in year["GSTR9C", "upload"]["why"]


def test_g2_what_cannot_be_used_says_why_and_what_can_leads_somewhere(two_years, api):
    held = forms_menu(api, two_years, DAY(2024, 6, 30))
    assert all(bool(i["why"]) != i["enabled"] for i in held.values())
    assert {i["go"]["to"] for i in held.values()} <= {"steps", "import", "import2a", "paper", "file", "page", "tasks", "challans", "period", "remarks", "guide", "fetch", "line", "window", "reset"}
    assert not held["GSTR1", "edit"]["enabled"] and "amended in a later return" in held["GSTR1", "edit"]["why"]  # it is filed
    assert not held["", "cleared"]["enabled"] and not held["GSTR3B", "paper"]["enabled"]
    august = forms_menu(api, two_years, DAY(2024, 8, 31))
    assert august["GSTR1", "edit"]["enabled"] and not august["GSTR1", "status"]["enabled"] and not august["GSTR1", "reset"]["enabled"]
    ret = opened(two_years, day=DAY(2024, 8, 1))
    invoice(api, ret, "A-1", DAY(2024, 8, 5))
    step(api, ret, "validate"), step(api, ret, "upload")
    august = forms_menu(api, two_years, DAY(2024, 8, 31))
    assert august["GSTR1", "status"]["enabled"] and august["GSTR1", "reset"]["enabled"] and august["GSTR1", "paper"]["enabled"]


def test_g2_cleared_pending_issues_are_the_deleted_warnings(two_years, api):
    url = of(two_years, "remarks", on="2024-06-30", type=MONTH)
    made = api.post(url, {"kind": "PENDING", "text": "Ask for the bill"}, format="json").data
    one = next(r for r in made["pending"] if r["text"] == "Ask for the bill") if "pending" in made else made
    api.patch(f"/api/gst/remarks/{one['id']}", {"cleared": True}, format="json")
    item = forms_menu(api, two_years, DAY(2024, 6, 30))["", "cleared"]
    assert item["enabled"] and item["badge"] == "1"


def test_g2_a_composition_taxpayer_has_a_menu_of_its_own(make_reg, api):
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    held = forms_menu(api, reg, DAY(2024, 6, 30), "QUARTER")
    first = f"CMP08|{DAY(2024, 6, 30)}"
    assert "GSTR3B" not in {g for g, _ in held} and ("", "DRC01B") not in held and ("", "guide") in held
    assert not held[first, "paper"]["enabled"]
    ret = registrations.open_return(reg, "CMP08", DAY(2024, 6, 1))
    type_in(api, ret, "CMP", **{"out.TRADER.value": 50000})
    shown = on_paper(api, reg, "CMP08", DAY(2024, 6, 30), "QUARTER")
    assert forms_menu(api, reg, DAY(2024, 6, 30), "QUARTER")[first, "paper"]["enabled"]
    assert "50000.00" in str(shown["tables"]), shown


@pytest.mark.parametrize("kind, category, on, type_, surface", [
    ("COMPOSITION", "TRADER", DAY(2025, 6, 30), "QUARTER", "COMPOSITION"), ("COMPOSITION", "TRADER", DAY(2026, 3, 31), "YEAR", "ANNUAL"),
    ("REGULAR", "", DAY(2025, 6, 30), "MONTH", "REGULAR"), ("ISD", "", DAY(2025, 6, 30), "MONTH", "NONE")])
def test_g2_the_button_forms_has_its_count_for_every_kind_of_taxpayer(kind, category, on, type_, surface, make_reg, api):
    """The screen reads the count whatever the taxpayer is; without it the page of a composition taxpayer did not open at all."""
    reg = make_reg(type_=kind, category=category)
    s = screen(api, reg, on, type_)
    assert (s["surface"], s["tasks"]) == (surface, {"open": 0, "late": 0})


def test_g2_the_instructions_come_from_what_the_app_works_with(two_years, api):
    held = ok(api.get(of(two_years, "guide", on="2024-06-30", type=MONTH)))
    by = {f["form"]: f for f in held["forms"]}
    assert {"GSTR1", "GSTR3B", "GSTR2B"} <= set(by) and by["GSTR1"]["due_date"] == DAY(2024, 7, 11)
    assert any("Set-off Liability" in w for w in by["GSTR3B"]["words"]) and by["GSTR3B"]["no_return_at"].startswith("Set-off") and by["GSTR1"]["tables"]


# ---------------------------------------------------------------- G2. the papers

def test_g2_the_paper_return_has_every_row_and_leaves_out_what_is_deleted(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=DAY(2024, 8, 1))
    invoice(api, ret, "A-1", DAY(2024, 8, 5), 1000), invoice(api, ret, "A-2", DAY(2024, 8, 6), 2000), note(api, ret, "C-1", DAY(2024, 8, 7), 500)
    held = on_paper(api, reg, "GSTR1", DAY(2024, 8, 31))
    b2b = table(held, "B2B")
    assert list(b2b) == ["A-1", "A-2", ""] or list(b2b) == ["A-1", "A-2", "Total"]
    assert b2b["A-1"]["Taxable value"] == "1000.00" and b2b["A-1"]["Tax Rate(%)"] == "18" and b2b["A-1"]["State of supply"] == "Karnataka"
    assert len(held["tables"]) == 2 and "not a file for the portal" in " ".join(held["notes"])  # an empty table is not printed, nor the four rows of table 8
    GstInvoice.objects.filter(ret=ret, doc_no="A-2").update(portal_state=DELETING)
    held = on_paper(api, reg, "GSTR1", DAY(2024, 8, 31))
    assert list(table(held, "B2B")) == ["A-1"] and "1 row is marked to be deleted" in " ".join(held["notes"])


def test_g2_a_paper_comes_as_excel_and_as_word_with_text_as_text(make_reg, api, client_meera):
    reg = make_reg()
    ret = opened(reg, day=DAY(2024, 8, 1))
    invoice(api, ret, "A-1", DAY(2024, 8, 5), 1234567)
    GstInvoice.objects.filter(ret=ret).update(counterparty_name="=1+1")
    client_meera.name = 'Rao & Sons <"Traders">'
    client_meera.save()
    x = api.get(of(reg, "papers/GSTR1", on="2024-08-31", **{"as": "xlsx"}))
    assert x.status_code == 200 and x["Content-Disposition"].endswith('.xlsx"')
    book = load_workbook(io.BytesIO(x.content))
    cell = next(c for s in book.worksheets for r in s.iter_rows() for c in r if c.value == "=1+1")
    assert cell.data_type == "s" and any(c.value == 1234567 for s in book.worksheets for r in s.iter_rows() for c in r) and len(book.worksheets) == 2
    w = api.get(of(reg, "papers/GSTR1", on="2024-08-31", **{"as": "docx"}))
    parts = zipfile.ZipFile(io.BytesIO(w.content))
    assert parts.testzip() is None and {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"} <= set(parts.namelist())
    for name in parts.namelist():
        minidom.parseString(parts.read(name))
    text = "".join(n.firstChild.data for n in minidom.parseString(parts.read("word/document.xml")).getElementsByTagName("w:t") if n.firstChild)
    assert "=1+1" in text and "12,34,567" in text and 'Rao & Sons <"Traders">' in text
    assert api.get(of(reg, "papers/GSTR1", on="2024-08-31", **{"as": "pdf"})).status_code == 400 and api.get(of(reg, "papers/NONE", on="2024-08-31")).status_code == 404


def test_g2_the_data_as_per_gstr1_and_2b_is_not_what_was_typed(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=DAY(2024, 8, 1))
    invoice(api, ret, "A-1", DAY(2024, 8, 5), 1000)
    add(api, ret, "B2C", place_of_supply="27", gst_rate=18, taxable_value=400)
    august = Period.containing(MONTH, DAY(2024, 8, 1))
    doc(reg, "GSTR2B", august, "P-1", value=500, cgst=45), doc(reg, "GSTR2B", august, "P-2", value=200, cgst=18, rc=True), doc(reg, "GSTR2B", august, "P-3", value=300, cgst=27, itc="N"), doc(reg, "GSTR2B", august, "P-4", value=100, cgst=9, kind="CN")
    held = on_paper(api, reg, "DATA", DAY(2024, 8, 31))  # GSTR-3B is not even opened
    assert not GstReturn.objects.filter(form="GSTR3B").exists()
    out = table(held, "3.1")
    assert D(out["3.1(a) Outward taxable supplies - other than below"]["Taxable value"]) == 1400 and D(out["3.1(d) Inward supplies with reverse charge, as per GSTR-2B"]["Central Tax"]) == 18
    assert D(table(held, "3.2")["Unregistered persons"]["IGST"]) == 72
    itc = table(held, "4 ")
    assert D(itc["4(A)(5) Others"]["Central Tax"]) == 36 and D(itc["4(A)(3) Other Inward supplies liable to reverse charge"]["Central Tax"]) == 18 and D(itc["Total available"]["Central Tax"]) == 54
    assert D(itc["Not available, as GSTR-2B says (not in the lines above)"]["Central Tax"]) == 27
    summary = registrations.open_return(reg, "GSTR3B", DAY(2024, 8, 1))
    type_in(api, summary, "OUT", **{"3.1(a).value": 9999})
    assert D(table(on_paper(api, reg, "DATA", DAY(2024, 8, 31)), "3.1")["3.1(a) Outward taxable supplies - other than below"]["Taxable value"]) == 1400


def test_g2_the_tax_is_broken_up_by_the_month_the_sale_belongs_to(two_years, api):
    """August has a sale of its own, one of June found late, and an amendment of an invoice filed in June."""
    ret = opened(two_years, day=DAY(2024, 8, 1))
    with_amendments(api, ret)
    invoice(api, ret, "AUG", DAY(2024, 8, 5), 1000), invoice(api, ret, "FOUND", DAY(2024, 6, 20), 2000)
    add(api, ret, "B2B", original_no="J-1", original_date="2024-06-05")
    row = GstInvoice.objects.get(ret=ret, original_no="J-1")
    shown = api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data["blocks"][0]["rows"]
    line = next(r for r in shown if r["row_id"] == row.id)
    ok(api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/{line['line_no']}", {"grid": "B2B", "values": {"taxable_value": 12000}}, format="json"))
    summary = registrations.open_return(two_years, "GSTR3B", DAY(2024, 8, 1))
    api.post(f"/api/gst/returns/{summary.id}/options", {"autofill": True}, format="json")
    filed(GstReturn.objects.get(pk=ret.pk))
    api.post(f"/api/gst/returns/{summary.id}/options", {"autofill": True}, format="json")
    held = on_paper(api, two_years, "BREAKUP", DAY(2024, 8, 31))
    rows = table(held, "Tax on outward")
    assert held["flag"] == "CA to confirm" and list(rows)[:2] == ["Jun 2024", "Aug 2024 (this return)"]
    assert D(rows["Jun 2024"]["Central Tax"]) == 180 + 180 and D(rows["Aug 2024 (this return)"]["Central Tax"]) == 90  # 2,000 found late, 2,000 more by the amendment
    assert D(rows["Tax on outward supplies in GSTR-3B"]["Central Tax"]) == 450 and "In GSTR-3B, but in none of these sales" not in rows
    type_in(api, summary, "OUT", **{"3.1(a).cgst": 500})
    rows = table(on_paper(api, two_years, "BREAKUP", DAY(2024, 8, 31)), "Tax on outward")
    assert D(rows["In GSTR-3B, but in none of these sales"]["Central Tax"]) == 50 and D(rows["Tax on outward supplies in GSTR-3B"]["Central Tax"]) == 500
    assert api.get(of(two_years, "papers/BREAKUP", on=YEAR_25, type=YEAR)).status_code == 400


def test_g2_the_annual_papers_agree_with_the_returns_and_with_gstr9(two_years, purchases_of_two, api):
    summary = registrations.open_return(two_years, "GSTR3B", DAY(2024, 6, 1))
    type_in(api, summary, "OUT", **{"3.1(a).value": 15000, "3.1(a).cgst": 1350})
    year = on_paper(api, two_years, "SUMMARY3B", YEAR_25, YEAR)
    sales = table(year, "3.1(a)")
    assert D(sales["Jun 2024"]["Taxable value"]) == 15000 and sales["Jul 2024"]["Status"] == "Not started" and D(sales["Total"]["Central Tax"]) == 1350 and len(sales) == 13
    assert D(table(year, "6.1 Tax paid in cash")["Jun 2024"]["State Tax"]) == 1350
    one = on_paper(api, two_years, "YEAR1", DAY(2024, 6, 30), MONTH)  # whichever month it is asked from: it is the year's
    assert D(table(one, "By period")["GSTR-1 Jun 2024"]["Taxable value"]) == 15000 and D(table(one, "By period")["Total"]["Taxable value"]) == 14000 == D(table(one, "By table")["Total"]["Taxable value"])
    eight = on_paper(api, two_years, "TABLE8A", YEAR_25, YEAR)
    assert D(table(eight, "Table 8A: B2B")["Total"]["Central Tax"] if "Total" in table(eight, "Table 8A: B2B") else sum(D(r["Central Tax"]) for r in table(eight, "Table 8A: B2B").values())) == on_form(nine(two_years), "ITC")["8A"]["cgst"] == 90
    both = on_paper(api, two_years, "YEAR2A", YEAR_25, YEAR), on_paper(api, two_years, "YEAR2B", YEAR_25, YEAR)
    assert ["Tax Rate(%)" in [c["label"] for c in p["tables"][0]["columns"]] for p in both] == [True, False]
    assert on_paper(api, two_years, "GSTR9", YEAR_25, YEAR)["tables"][0]["title"].startswith("Table 4")


@pytest.fixture
def purchases_of_two(two_years):
    d = DAY(2024, 6, 4)
    doc(two_years, "GSTR2B", JUNE, "A-1", day=d), doc(two_years, "GSTR2A", YEAR_24, "A-1", day=d)
    doc(two_years, "GSTR2B", JUNE, "NO", day=d, itc="N", gstin=RAJ), doc(two_years, "GSTR2B", JUNE, "RC", day=d, rc=True)


# ---------------------------------------------------------------- G2. forms that are filled in on the portal: tasks

def make(api, reg, expect=201, **data):
    return ok(api.post(of(reg, "tasks"), data, format="json"), expect)


def test_g2_itc04_is_for_a_half_year_or_a_year_by_the_turnover_before(make_reg, api):
    reg = make_reg(since=DAY(2023, 4, 1))
    spans = lambda: next(k for k in ok(api.get(of(reg, "tasks", on=YEAR_25, type=YEAR)))["kinds"] if k["kind"] == "ITC04")["periods"]  # noqa: E731
    assert [(p["label"], p["due_date"]) for p in spans()] == [("Apr-Sep 2024", DAY(2024, 10, 25)), ("Oct 2024-Mar 2025", DAY(2025, 4, 25)), (YEAR_24.label, DAY(2025, 4, 25))]  # the turnover is not known: both
    held = GstTurnover.objects.create(registration=reg, financial_year="2023-24", measure="AGGREGATE", amount=D("50000001"), read_at=timezone.now())
    assert [p["label"] for p in spans()] == ["Apr-Sep 2024", "Oct 2024-Mar 2025"]
    held.amount = D("50000000")
    held.save()
    assert [p["label"] for p in spans()] == [YEAR_24.label]
    assert "not a period" in str(make(api, reg, 400, kind="ITC04", start="2024-04-01", end="2024-09-30"))
    assert make(api, reg, kind="ITC04", start="2024-04-01", end="2025-03-31")["due_date"] == DAY(2025, 4, 25)


def test_g2_the_due_dates_of_the_others_are_counted_from_a_day(make_reg, api):
    reg = make_reg()
    assert make(api, reg, kind="ITC01", event_on="2024-06-10")["due_date"] == DAY(2024, 7, 10)
    assert make(api, reg, kind="GSTR10", event_on="2024-11-30")["due_date"] == DAY(2025, 2, 28)
    held = make(api, reg, kind="DRC01B", start="2024-06-01", end="2024-06-30", event_on="2024-08-01", reference="DRC/77")
    assert (held["due_date"], held["label"], held["reference"], held["status"]) == (DAY(2024, 8, 8), "Jun 2024", "DRC/77", "OPEN") and held["late"]
    assert make(api, reg, kind="TDS_TCS", start="2024-06-01", end="2024-06-30")["due_date"] == DAY(2024, 7, 20)  # before GSTR-3B of the month
    assert "enter the day" in str(make(api, reg, 400, kind="DRC01C", start="2024-06-01", end="2024-06-30")) and "in the list already" in str(make(api, reg, 400, kind="ITC01", event_on="2024-06-10"))
    moved = ok(api.patch(f"/api/gst/tasks/{held['id']}", {"event_on": "2024-08-03"}, format="json"))
    assert moved["due_date"] == DAY(2024, 8, 10)  # nobody had typed another one
    ok(api.patch(f"/api/gst/tasks/{held['id']}", {"due_date": "2024-08-20"}, format="json"))
    assert ok(api.patch(f"/api/gst/tasks/{held['id']}", {"event_on": "2024-08-04"}, format="json"))["due_date"] == DAY(2024, 8, 20)  # an extension stays
    assert GstRateParam.objects.filter(parameter="notice_reply_days", option="DRC01B").count() == 1  # from the rule table, not from the code


def test_g2_a_task_is_filed_with_its_number_and_keeps_its_papers(make_reg, api):
    reg = make_reg()
    held = make(api, reg, kind="ITC01", event_on="2024-06-10")
    url = f"/api/gst/tasks/{held['id']}"
    assert "Acknowledgement" in str(ok(api.patch(url, {"status": "FILED", "filed_on": "2024-07-01"}, format="json"), 400))
    assert "not in the future" in str(ok(api.patch(url, {"status": "FILED", "filed_on": (TODAY() + dt.timedelta(days=1)).isoformat(), "arn": "AA1"}, format="json"), 400))
    assert "why" in str(ok(api.patch(url, {"status": "NOT_NEEDED"}, format="json"), 400))
    done = ok(api.patch(url, {"status": "FILED", "filed_on": "2024-07-01", "arn": "aa290724000001x"}, format="json"))
    assert (done["arn"], done["filed_on"], done["late"]) == ("AA290724000001X", DAY(2024, 7, 1), False)
    sent = ok(api.post(f"{url}/files", {"file": upload("ack.pdf", b"%PDF-1.4 ack")}, format="multipart"), 201)["files"][0]
    back = api.get(f"{url}/files/{sent['id']}")
    assert back.content == b"%PDF-1.4 ack" and back["X-Content-Type-Options"] == "nosniff" and back["Content-Type"] == "application/pdf"
    assert "PDF, JPEG or PNG" in str(ok(api.post(f"{url}/files", {"file": upload("x.html", b"<script>")}, format="multipart"), 400))
    assert api.delete(url).status_code == 400  # it is filed
    assert AuditLog.objects.filter(model="gst.GstTask", record_id=str(held["id"])).exists() and not any("%PDF" in str(a.new_value) for a in AuditLog.objects.filter(model="gst.GstTaskFile"))


def test_g2_the_tasks_of_the_whole_firm_and_no_others(make_reg, api):
    reg = make_reg()
    held = make(api, reg, kind="ITC01", event_on="2024-06-10")
    all_ = ok(api.get("/api/gst/tasks"))
    assert [r["id"] for r in all_["rows"]] == [held["id"]] and all_["late"] == 1 and all_["counts"]["OPEN"] == 1 and all_["rows"][0]["client_name"] == reg.client.name
    assert ok(api.get("/api/gst/tasks?status=FILED"))["rows"] == [] and screen(api, reg)["tasks"] == {"open": 1, "late": 1}
    assert forms_menu(api, reg, YEAR_25, YEAR)["", "ITC01"]["badge"] == "1 open"
    stranger = api_of(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Another"), role="PARTNER"))
    assert ok(stranger.get("/api/gst/tasks"))["rows"] == [] and stranger.get(of(reg, "tasks", on="2024-06-30")).status_code == 404
    assert stranger.patch(f"/api/gst/tasks/{held['id']}", {"note": "x"}, format="json").status_code == 404 and stranger.get(of(reg, "papers/YEAR1", on="2024-06-30")).status_code == 404
    assert api.delete(f"/api/gst/tasks/{held['id']}").status_code == 204 and not GstTask.objects.exists()


def test_g2_what_is_probably_needed_is_proposed_until_it_is_entered(make_reg, api):
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    screens.opt_out(reg, DAY(2024, 8, 1))
    assert GstTypeSpan.objects.filter(registration=reg).count() == 2
    hints = lambda **q: {h["kind"]: h for h in ok(api.get(of(reg, "tasks", **q)))["hints"]}  # noqa: E731
    found = hints(on="2024-08-31", type=MONTH)
    assert found["ITC01"]["event_on"] == DAY(2024, 8, 1)
    make(api, reg, kind="ITC01", event_on="2024-08-01")
    assert "ITC01" not in hints(on="2024-08-31", type=MONTH)
    doc(reg, "GSTR2B", Period.containing(MONTH, DAY(2024, 8, 1)), "", kind="TDS", cgst=5)
    assert "TDS_TCS" in hints(on="2024-08-31", type=MONTH)


# ---------------------------------------------------------------- G3. layouts by date

def test_g3_a_new_table_and_a_new_row_come_with_a_row_of_the_rule_table(make_reg, monkeypatch):
    """What a proposal of 2027 would need: no code that knows the date, only a rule with a day it starts on."""
    monkeypatch.setattr(figures, "ITC_AVAILABLE", [*figures.ITC_AVAILABLE, ("4(A)(6)", "A row that comes later", figures.HEADS, "test_row_since")])
    monkeypatch.setitem(forms.FIXED, "GSTR3B", [*forms.FIXED["GSTR3B"], ("EXI2", "A table that comes later", "7", "test_table_since")])
    reg, before, after = make_reg(), DAY(2024, 8, 1), DAY(2024, 9, 1)
    rows = lambda day: {r["key"] for b in figures.form(registrations.open_return(reg, "GSTR3B", day), "ITC")[1] for r in b["rows"]}  # noqa: E731
    tables = lambda day: [k for k, _, _ in forms.fixed_of("GSTR3B", Period.containing(MONTH, day))]  # noqa: E731
    assert "4(A)(6)" not in rows(before) | rows(after) and "EXI2" not in tables(after)
    for name in ("test_row_since", "test_table_since"):
        GstRateParam.objects.create(parameter=name, value=D(1), valid_from=after, description="For this test")
    assert "4(A)(6)" not in rows(before) and "4(A)(6)" in rows(after)
    assert "EXI2" not in tables(before) and "EXI2" in tables(after)


def test_g3_nothing_of_april_2027_is_switched_on():
    """The proposals (locked GSTR-3B, new rows of table 4, tables 12A and 8AA, PMT-10) are proposals only."""
    now, then = Period.containing(MONTH, DAY(2026, 12, 1)), Period.containing(MONTH, DAY(2027, 4, 1))
    for form in ("GSTR1", "GSTR3B", "IFF"):
        assert [s.key for s in forms.of_period(form, now)] == [s.key for s in forms.of_period(form, then)] and forms.fixed_of(form, now) == forms.fixed_of(form, then)
    assert not GstRateParam.objects.filter(valid_from__gte=DAY(2027, 1, 1)).exists()


def test_g2_every_paper_of_the_list_can_be_asked_for(two_years, api):
    for kind in paper.KINDS:
        r = api.get(of(two_years, f"papers/{kind}", on="2024-06-30"))
        assert r.status_code in (200, 404), (kind, r.data)
        assert r.status_code == 200 or r.data["code"] == "not_started", (kind, r.data)
    assert set(tasks.KINDS) == {k for k, _ in GstTask.KINDS} and menu.GENERAL
