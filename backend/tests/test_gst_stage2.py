"""GST Stage 2G, by its acceptance checks (a) to (l), with the rules they rest on."""
import datetime as dt
import io
from decimal import Decimal as D

import pytest
from django.db import transaction
from openpyxl import load_workbook

from apps.core.models import AuditLog
from apps.gst import drift, entries, registrations, screens, services
from apps.gst.adapters import Answer
from apps.gst.intake import formulas, mapping, sheets
from apps.gst.models import (DELETING, EDITED, NOT_SENT, PROCESSED, QUEUED, SENT, GstCell, GstConsumerSale, GstExemptSupply, GstHsn, GstInvoice, GstInward, GstInwardDocument, GstLargeSale, GstNote,
                             GstReturn, PortalRow)
from apps.gst.periods import QUARTER, Period
from apps.core.exceptions import BusinessRuleError
from apps.imports.models import LedgerMap, StagedImport, StagedItem, StagedRecord

from gst_files import SALES, book, day, det, gstr1 as gstr1_file, gstr4a, sales_register, upload
from test_gst_stage0 import CODE, CUSTOMER, DAY, Api, api, api_of, key, make_reg, number_for, portal, sale, signed_in  # noqa: F401
from test_gst_stage1 import MAHARASHTRA, add, book as goods_book, lines, opened  # noqa: F401

pytestmark = pytest.mark.django_db
APRIL = "2025-04-30"
REASONS = {"BIFURCATION_MISSING", "SOURCE_AMBIGUOUS", "ENGINE_OWNED", "SHAPE_MISMATCH"}
# date, party, type, number, GSTIN, total, sales 18, exempted, cgst, sgst, igst, freight, round off
ROWS = [
    [day(3), "Infosys Ltd", "Sales", "S/1", CUSTOMER, 1180, 1000, None, 90, 90, None, None, None],
    [day(5), "Raj Traders", "Sales", "S/2", MAHARASHTRA, 2360, 1800, None, None, None, 360, 200, None],
    [day(8), "Cash", "Sales", "S/3", None, 590, 500, None, 45, 45, None, None, None],
    [day(9), "A. Kumar, Pune", "Sales", "S/4", None, 177000, 150000, None, None, None, 27000, None, None],
    [day(11), "B. Shah, Pune", "Sales", "S/5", None, 118000, 100000, None, None, None, 18000, None, None],
    [day(15), "Infosys Ltd", "Sales", "S/6", CUSTOMER, 700, None, 700, None, None, None, None, None],
    [day(18), "Cash", "Sales", "S/7", None, 118, 100.4, None, 9.04, 9.04, None, None, -0.48],
]


def start(api, reg, kind="TALLY_SALES", files=None, form="GSTR1", on=APRIL, origin="FILE", expect=201, **more):
    files = files if files is not None else [upload("sales.xlsx", sales_register(ROWS))]
    r = api.post(f"/api/gst/registrations/{reg.id}/imports", {"form": form, "on": on, "kind": kind, "origin": origin, "files": files, **more}, format="multipart")
    assert r.status_code == expect, r.data
    return r.data["id"] if expect == 201 else r.data


def post(api, imp, step, expect=200, **data):
    r = api.post(f"/api/gst/imports/{imp}/{step}", data, format="json")
    assert r.status_code == expect, r.data
    return r.data


def change(api, imp, *changes, expect=200, tab=""):
    r = api.patch(f"/api/gst/imports/{imp}", {"changes": list(changes), "tab": tab}, format="json")
    assert r.status_code == expect, r.data
    return r.data


def show(api, imp, tab=""):
    r = api.get(f"/api/gst/imports/{imp}?tab={tab}")
    assert r.status_code == 200, r.data
    return r.data


ASSIGNED = [{"column": "Sales GST @ 18%", "agree": True}, {"column": "Exempted sales", "to": "taxable", "rate": "NA"}, *({"column": c, "agree": True} for c in ("CGST 9%", "SGST 9%", "IGST 18%", "Round Off")), {"column": "Fright Charges Gst", "to": "taxable", "rate": "18"}]


def assigned(api, imp):
    return post(api, imp, "columns", changes=ASSIGNED, go=True)


def filled(api, imp):
    """The usual values, the kind of the exempted sale, and the state of the two inter-state sales to consumers."""
    post(api, imp, "usual")
    return change(api, imp, {"key": "R11:NA", "column": "supply_type", "value": "EXM:INTRA"}, *({"key": k, "column": "place_of_supply", "value": "27"} for k in ("R9:18", "R10:18")))


def tabs(data):
    return {t["key"]: t["count"] for t in data["tabs"]}


# ---------------------------------------------------------------- a, b, c, d: a register out of Tally

def test_a_one_register_fills_three_tables(make_reg, api):
    reg = make_reg()
    imp = start(api, reg)
    assert show(api, imp)["step"] == "columns"
    data = assigned(api, imp)
    assert data["step"] == "rows" and tabs(data) == {"fix": 7} and {a["name"]: a["count"] for a in data["asked"]} == {"supply_type": 7, "reverse_charge": 2, "place_of_supply": 7, "cess": 7}
    data = filled(api, imp)
    assert tabs(data) == {"B2B": 2, "B2CL": 2, "B2C": 1, "NIL": 1}, [b["rows"] for b in data["blocks"]]
    assert data["going"]["new"] == 6 and not GstReturn.objects.exists()  # nothing is written, and no return is made, before the commit
    data = post(api, imp, "commit")
    assert data["status"] == "posted"
    one, two = GstInvoice.objects.order_by("doc_no")
    assert (one.doc_no, one.counterparty_gstin, one.place_of_supply, one.invoice_value) == ("S/1", CUSTOMER, "29", 1180) and (two.doc_no, two.place_of_supply) == ("S/2", "27")
    assert [(x.gst_rate, x.taxable_value, x.igst) for x in two.lines.all()] == [(18, 2000, 360)]  # freight is in it
    assert [(x.doc_no, x.invoice_value) for x in GstLargeSale.objects.all()] == [("S/4", 177000), ("S/5", 118000)]
    assert {(s.place_of_supply, x.taxable_value, x.cgst) for s in GstConsumerSale.objects.all() for x in s.lines.all()} == {("29", D("599.92"), D("54.04"))}
    assert GstExemptSupply.objects.get().exempted == 700


def test_a_the_limit_is_that_of_the_day(make_reg, api):
    """Rs 1,77,000 without a GSTIN: B2C large in April 2025, added up in June 2024."""
    reg, found = make_reg(), {}
    for month, on in ((6, "2024-06-30"), (9, "2024-09-30")):
        rows = [[day(9, month, 2024), "A. Kumar", "Sales", f"K/{month}", None, 177000, 150000, None, None, None, 27000, None, None]]
        imp = start(api, reg, files=[upload("s.xlsx", sales_register(rows))], on=on)
        assigned(api, imp)
        post(api, imp, "usual")
        found[month] = tabs(change(api, imp, {"key": "R6:18", "column": "place_of_supply", "value": "27"}))
    assert found == {6: {"B2C": 1}, 9: {"B2CL": 1}}


def test_b_without_gstins_it_stops_before_the_columns(make_reg, api):
    reg = make_reg()
    at = SALES.index("GSTIN/UIN")
    raw = sales_register([[c for i, c in enumerate(r) if i != at] for r in ROWS], [h for h in SALES if h != "GSTIN/UIN"])
    data = show(api, start(api, reg, files=[upload("s.xlsx", raw)]))
    assert data["status"] == "refused" and "Show party's GSTIN/UIN" in data["error"] and "Yes" in data["error"] and data["columns"]["entries"] == [] and data["columns"]["no_gstin"]
    assert "Show party's GSTIN/UIN" in post(api, data["id"], "columns", 400, go=True)["detail"] and "Cannot commit" in post(api, data["id"], "commit", 400)["detail"]
    assert not StagedItem.objects.exists() and not LedgerMap.objects.exists()


def test_the_row_of_the_headings_is_shown_and_can_be_corrected(make_reg, api):
    data = show(api, start(api, make_reg()))["columns"]
    assert data["found"] and data["row"] == 5 and data["preview"][4]["cells"][:2] == ["Date", "Particulars"]
    imp = StagedImport.objects.get().id
    assert post(api, imp, "columns", row=6)["columns"]["row"] == 6
    again = post(api, imp, "columns", row=5)["columns"]
    assert again["row"] == 5 and again["by_hand"] and [e["column"] for e in again["entries"]] == SALES


def test_c_exempted_is_not_nought_percent(make_reg, api):
    reg = make_reg()
    imp = start(api, reg)
    data = assigned(api, imp)
    row = next(r for r in data["blocks"][0]["rows"] if r["key"] == "R11:NA")
    assert "nil rated, non-GST or exempted" in row["problem"] and row["reason"] == "SOURCE_AMBIGUOUS"
    filled(api, imp)
    post(api, imp, "commit")
    exempt = GstExemptSupply.objects.get()
    assert (exempt.supply_kind, exempt.exempted, exempt.nil_rated, exempt.non_gst) == ("INTRAB2B", 700, 0, 0)
    assert not GstInvoice.objects.filter(doc_no="S/6").exists() and not GstInvoice.objects.filter(lines__gst_rate=0).exists()


def test_d_the_assignment_is_kept_and_versioned(make_reg, api):
    reg = make_reg()
    first = start(api, reg)
    before = show(api, first)["columns"]
    assert before["saved"] is None and set(before["undecided"]) == {"Sales GST @ 18%", "Exempted sales", "CGST 9%", "SGST 9%", "IGST 18%", "Fright Charges Gst", "Round Off"}
    how = {e["column"]: (e["to"], e["rate"], e["how"]) for e in before["entries"]}
    assert how["CGST 9%"] == ("cgst", "18", "suggested") and how["Date"] == ("date", "NA", "structure") and how["Fright Charges Gst"] == ("", "", "")
    assert "not decided yet" in post(api, first, "columns", 400, go=True)["detail"]
    assigned(api, first)
    may = [[day(3, 5), "Infosys Ltd", "Sales", "S/8", CUSTOMER, 1180, 1000, None, 90, 90, None, None, None]]
    second = start(api, reg, files=[upload("may.xlsx", sales_register(may))], on="2025-05-31")
    offered = show(api, second)["columns"]
    assert offered["undecided"] == [] and offered["saved"]["version"] == 1 and {e["how"] for e in offered["entries"]} == {"saved"} and {e["column"]: (e["to"], e["rate"]) for e in offered["entries"]}["Fright Charges Gst"] == ("taxable", "18")
    post(api, second, "columns", go=True)
    assert LedgerMap.objects.count() == 1
    # another ledger in June: the next version, and the first one stays as it was
    heads = [*SALES[:-1], "Packing @ 12%", "Round Off"]
    june = [[day(3, 6), "Infosys Ltd", "Sales", "S/9", CUSTOMER, 1180, 1000, None, 90, 90, None, None, None, None]]
    third = start(api, reg, files=[upload("june.xlsx", sales_register(june, heads))], on="2025-06-30")
    assert show(api, third)["columns"]["undecided"] == ["Packing @ 12%"]
    post(api, third, "columns", changes=[{"column": "Packing @ 12%", "agree": True}], go=True)
    old, new = LedgerMap.objects.order_by("version")
    assert (old.version, new.version, len(new.entries) - len(old.entries), new.change) == (1, 2, 1, "new: Packing @ 12%")
    assert StagedImport.objects.get(pk=first).ledger_map == old and StagedImport.objects.get(pk=third).ledger_map == new
    with pytest.raises(PermissionError):
        old.save()


def test_what_the_parts_do_not_explain_is_not_guessed(make_reg, api):
    rows = [[day(3), "Infosys Ltd", "Sales", "S/1", CUSTOMER, 1300, 1000, None, 90, 90, None, None, None], [day(4), "Infosys Ltd", "Sales", "S/2", CUSTOMER, None, None, None, None, None, None, None, None],
            [day(5), "Infosys Ltd", "Sales", "S/3", CUSTOMER, -1180, -1000, None, -90, -90, None, None, None], [day(5, 3), "Infosys Ltd", "Sales", "S/0", CUSTOMER, 1180, 1000, None, 90, 90, None, None, None]]
    imp = start(api, make_reg(), files=[upload("s.xlsx", sales_register(rows))])
    assigned(api, imp)
    post(api, imp, "usual")
    data = show(api, imp, "fix")
    said = {r["key"]: (r["reason"], r["problem"]) for r in data["blocks"][0]["rows"]}
    assert said["R6:18"][0] == "BIFURCATION_MISSING" and "120.00 too little" in said["R6:18"][1] and "negative" in said["R8:18"][1] and "not within Apr 2025" in said["R9:18"][1]
    assert tabs(data) == {"fix": 3, "out": 1}
    data = change(api, imp, {"key": "R6:18", "column": "invoice_value", "value": "1,180"}, {"key": "R9:18", "late": True})
    assert tabs(data) == {"fix": 1, "B2B": 2, "out": 1}
    done = post(api, imp, "commit")
    assert [(e["field"].split(",")[0], e["reason"]) for e in done["exceptions"]] == [("S/3", "SOURCE_AMBIGUOUS"), ("S/2", "SHAPE_MISMATCH")] and all(e["todo"] for e in done["exceptions"])


def test_one_tax_ledger_for_every_rate_is_divided(make_reg, api):
    heads = ["Date", "Particulars", "Voucher No.", "GSTIN/UIN", "Gross Total", "Sales @ 5%", "Sales @ 18%", "CGST", "SGST"]
    rows = [[day(3), "Infosys Ltd", "S/1", CUSTOMER, 2230, 1000, 1000, 115, 115], [day(4), "Infosys Ltd", "S/2", CUSTOMER, 2230, 1000, 1000, 100, 130]]
    imp = start(api, make_reg(), files=[upload("s.xlsx", sales_register(rows, heads))])
    data = post(api, imp, "columns", changes=[{"column": "Sales @ 5%", "agree": True}, {"column": "Sales @ 18%", "agree": True}, {"column": "CGST", "to": "cgst", "rate": "NA"}, {"column": "SGST", "to": "sgst", "rate": "NA"}], go=True)
    rows = {r["key"]: r for b in data["blocks"] for r in b["rows"]}
    assert (rows["R6:5"]["cells"]["cgst"], rows["R6:18"]["cells"]["cgst"]) == ("25.00", "90.00") and "one amount for every rate" in rows["R7:5"]["problem"] and rows["R7:18"]["reason"] == "BIFURCATION_MISSING"


def test_assigning_again_keeps_what_was_typed(make_reg, api):
    imp = start(api, make_reg())
    assigned(api, imp)
    filled(api, imp)
    change(api, imp, {"key": "R6:18", "column": "counterparty_name", "value": "Infosys Limited"})
    assert post(api, imp, "columns", back=True)["step"] == "columns"
    data = post(api, imp, "columns", go=True)
    assert tabs(data) == {"B2B": 2, "B2CL": 2, "B2C": 1, "NIL": 1} and show(api, imp, "B2B")["blocks"][0]["rows"][0]["cells"]["counterparty_name"] == "Infosys Limited"


def test_purchases_go_to_the_books_and_unregistered_ones_do_not(make_reg, api):
    heads = ["Date", "Particulars", "Supplier Invoice No.", "Voucher No.", "GSTIN/UIN", "Gross Total", "Purchase GST @ 28%", "CGST 28%", "SGST28%", "Repaire & Maintance of Building @18%", "IGST @18%"]
    rows = [[day(3), "Infosys Ltd", "INF-77", "1", CUSTOMER, 1280, 1000, 140, 140, None, None], [day(4), "Raj Traders", "RT/9", "2", MAHARASHTRA, 118, None, None, None, 100, 18], [day(6), "Tea stall", "", "3", None, 50, 50, None, None, None, None]]
    reg = make_reg()
    imp = start(api, reg, "TALLY_PURCHASES", [upload("p.xlsx", sales_register(rows, heads, "Purchase Register"))], "BOOKS")
    how = {e["column"]: (e["to"], e["rate"]) for e in show(api, imp)["columns"]["entries"]}
    assert how["Purchase GST @ 28%"] == ("taxable", "28") and how["CGST 28%"] == ("cgst", "28") and how["SGST28%"] == ("sgst", "28") and how["Supplier Invoice No."] == ("no", "NA") and how["Voucher No."] == ("na", "NA") and how["Repaire & Maintance of Building @18%"] == ("taxable", "18")
    post(api, imp, "columns", changes=[{"column": c, "agree": True} for c in heads[6:]], go=True)
    post(api, imp, "usual")
    data = change(api, imp, {"key": "R7:18", "column": "reverse_charge", "value": "Yes"})
    assert tabs(data) == {"BOOKS": 2, "out": 1}
    done = post(api, imp, "commit")
    assert "unregistered supplier" in done["exceptions"][0]["why"] and done["exceptions"][0]["todo"]
    got = {d.doc_no: (d.source, d.reverse_charge, d.place_of_supply, [(x.gst_rate, x.taxable_value) for x in d.lines.all()]) for d in GstInwardDocument.objects.all()}
    assert got == {"INF-77": ("BOOKS", False, "29", [(28, 1000)]), "RT/9": ("BOOKS", True, "29", [(18, 100)])}
    shown = api.get(f"/api/gst/registrations/{reg.id}/documents?source=BOOKS&on={APRIL}").data
    assert len(shown["rows"]) == 2 and shown["total"]["taxable_value"] == "1100.00"


# ---------------------------------------------------------------- e, f: GSTR-4A

RAJ = number_for("29", "AABCR1234F")


@pytest.fixture
def four(make_reg, api):
    """A composition taxpayer with the four files of FY 2024-25."""
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    buy = lambda no, m, y, taxable, rc="N", rate=18, who=RAJ, name="Raj Steels": (who, name, no, f"{5:02d}-{m:02d}-{y}", taxable * (1 + rate / 100), "Karnataka", rc, rate, taxable, 0, taxable * rate / 200, taxable * rate / 200)  # noqa: E731
    q = [gstr4a([buy("R-1", 4, 2024, 1000), buy("R-2", 5, 2024, 500, rate=5)]), gstr4a([buy("R-3", 7, 2024, 2000)], [buy("CN-1", 8, 2024, 100), buy("DN-1", 9, 2024, 60)]), gstr4a([buy("R-4", 10, 2024, 3000, "Y")], amended=[buy("R-1", 4, 2024, 900)]), gstr4a([buy("R-5", 1, 2025, 4000), buy("C-1", 2, 2025, 700, who=CUSTOMER, name="Infosys Ltd")])]
    starts = [str(p.start) for p in Period.each(QUARTER, DAY(2024, 4, 1), DAY(2025, 3, 31))]
    return reg, q, starts


def test_e_four_quarters_become_one_summary(four, api):
    reg, q, starts = four
    imp = start(api, reg, "GSTR4A_EXCEL", [upload(f"q{i}.xlsx", raw) for i, raw in enumerate(q)], "GSTR4", "2025-03-31", "PORTAL", parts=starts)
    data = show(api, imp)
    assert tabs(data) == {"INW_B2B": 3, "INW_B2BR": 1} and [p["here"] for p in data["parts"]] == [True] * 4
    rows = {(r["cells"]["counterparty_gstin"], r["cells"]["gst_rate"]): r for r in data["blocks"][0]["rows"]}
    assert rows[RAJ, "18"]["cells"]["taxable_value"] == "7000.00" and rows[RAJ, "18"]["formulas"]["taxable_value"] == "=R1+R3+R8" and rows[RAJ, "5"]["cells"]["cgst"] == "12.50"
    assert "3 lines of credit notes" in data["notice"]
    done = post(api, imp, "commit")
    assert {(i.inward_kind, i.counterparty_gstin, x.gst_rate, x.taxable_value) for i in GstInward.objects.all() for x in i.lines.all()} == {("B2B", RAJ, 18, 7000), ("B2B", RAJ, 5, 500), ("B2BR", RAJ, 18, 3000), ("B2B", CUSTOMER, 18, 700)}
    left = {e["field"]: e["reason"] for e in done["exceptions"]}
    assert set(left.values()) == {"BIFURCATION_MISSING"} and any(f.startswith("Credit note CN-1 of Raj Steels") for f in left) and any(f.startswith("Debit note DN-1 of Raj Steels") for f in left) and any(f.startswith("Amendment R-1") for f in left)


def test_f_the_records_stay_as_they_came(four, api):
    reg, q, starts = four
    imp = start(api, reg, "GSTR4A_EXCEL", [upload(f"q{i}.xlsx", raw) for i, raw in enumerate(q)], "GSTR4", "2025-03-31", "PORTAL", parts=starts)
    sections = [s["name"] for s in show(api, imp)["sections"]]
    look = lambda: [api.get(f"/api/gst/imports/{imp}/records?section={s}").data for s in sections]  # noqa: E731
    before = look()
    key_ = f"sum:INW_B2B:{RAJ}:29:18"
    note = next(r["number"] for r in before[sections.index("Credit and debit notes")]["rows"])
    data = change(api, imp, {"key": key_, "column": "taxable_value", "value": f"=R1+R3+R8-R{note}"})
    row = next(r for r in data["blocks"][0]["rows"] if r["key"] == key_)
    assert (row["cells"]["taxable_value"], row["cells"]["cgst"]) == ("6900.00", "621.00")  # the taxes that were added up the same way follow
    assert look() == before and StagedRecord.objects.count() == 9
    with pytest.raises(PermissionError):
        StagedRecord.objects.first().save()
    broken = change(api, imp, {"key": key_, "column": "taxable_value", "value": "=__import__('os')"}, tab="fix")
    assert "is not understood" in broken["blocks"][0]["rows"][0]["problem"] and broken["going"]["fix"] == 1
    change(api, imp, {"key": key_, "column": "taxable_value", "value": f"=R1+R3+R8-R{note}"})
    done = post(api, imp, "commit")
    assert [e["field"].split(" of")[0] for e in done["exceptions"]] == ["Debit note DN-1", "Amendment R-1"]  # the credit note is accounted for


def test_a_missing_quarter_is_named_and_can_be_added(four, api):
    reg, q, starts = four
    imp = start(api, reg, "GSTR4A_EXCEL", [upload("q1.xlsx", q[0])], "GSTR4", "2025-03-31", "PORTAL", parts=starts[:1])
    data = show(api, imp)
    assert "no file for Jul-Sep 2024, Oct-Dec 2024, Jan-Mar 2025" in data["notice"] and [p["here"] for p in data["parts"]] == [True, False, False, False]
    r = api.post(f"/api/gst/imports/{imp}/files", {"part": data["parts"][1]["id"], "file": upload("q2.xlsx", q[1])}, format="multipart")
    assert r.status_code == 200 and "no file for Oct-Dec 2024, Jan-Mar 2025" in r.data["notice"] and tabs(r.data) == {"INW_B2B": 2}
    assert "which quarter" in start(api, reg, "GSTR4A_EXCEL", [upload("q1.xlsx", q[0])], "GSTR4", "2025-03-31", "PORTAL", expect=400)["detail"]


# ---------------------------------------------------------------- g: again

def test_g_a_second_run_does_not_double(make_reg, api):
    reg = make_reg()
    for _ in range(2):
        imp = start(api, reg)
        if show(api, imp)["columns"]["undecided"]:
            assigned(api, imp)
        else:
            post(api, imp, "columns", go=True)
        data = filled(api, imp)
        done = post(api, imp, "commit")
    assert data["going"] | {"confirm": ""} == {"new": 0, "same": 6, "differs": 0, "fix": 0, "out": 0, "replaces": [], "removes": [], "confirm": ""}
    assert GstInvoice.objects.count() == 2 and sum(x.taxable_value for s in GstConsumerSale.objects.all() for x in s.lines.all()) == D("599.92") and {t["same"] for t in done["outcome"]["tables"]} == {2, 1}
    # corrected in the books: named before it is replaced
    rows = [[*ROWS[0][:5], 2360, 2000, None, 180, 180, None, None, None], *ROWS[1:]]
    imp = start(api, reg, files=[upload("again.xlsx", sales_register(rows))])
    post(api, imp, "columns", go=True)
    data = filled(api, imp)
    assert [(r["name"], r["table"]) for r in data["going"]["replaces"]] == [("S/1", "B2B - sales to registered persons")] and {"label": "Taxable value at 18%", "column": "taxable_value", "rate": "18", "old": "1000", "new": "2000"} in data["going"]["replaces"][0]["changes"]
    refused = post(api, imp, "commit", 400, overwrite=True)
    assert refused["code"] == "confirm" and "1 row of the return will be replaced: S/1." in refused["detail"]
    assert GstInvoice.objects.get(doc_no="S/1").invoice_value == 1180
    post(api, imp, "commit", overwrite=True, confirm=refused["confirm"])
    one = GstInvoice.objects.get(doc_no="S/1")
    assert one.invoice_value == 2360 and one.lines.get().taxable_value == 2000 and GstInvoice.objects.count() == 2


def test_without_overwrite_what_differs_is_kept_and_reported(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=DAY(2025, 4, 30))
    sale(ret, "S/1", doc_date="2025-04-03", invoice_value="590", lines=[{"gst_rate": "18", "taxable_value": "500"}])
    imp = start(api, reg)
    assigned(api, imp)
    filled(api, imp)
    done = post(api, imp, "commit")
    assert GstInvoice.objects.get(doc_no="S/1").invoice_value == 590
    e = next(e for e in done["exceptions"] if e["field"] == "S/1")
    assert e["reason"] == "SOURCE_AMBIGUOUS" and "Overwrite" in e["todo"] and "500 here, 1000 in the file" in e["why"]


def test_rows_not_in_the_file_go_only_when_asked(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=DAY(2025, 4, 30))
    sale(ret, "OLD-1", doc_date="2025-04-02")
    imp = start(api, reg)
    assigned(api, imp)
    data = filled(api, imp)
    assert [r["name"] for r in data["going"]["removes"]] == [f"OLD-1 / {CUSTOMER} / 2025-04-02"]
    refused = post(api, imp, "commit", 400, clear=True)
    assert "will be deleted: OLD-1" in refused["detail"]
    post(api, imp, "commit", clear=True, confirm=refused["confirm"])
    assert not GstInvoice.objects.filter(doc_no="OLD-1").exists() and GstInvoice.objects.count() == 2


# ---------------------------------------------------------------- h: files of the government's own kind

def whole_file(reg, fp="042025"):
    inv = lambda no, pos="29", inter=False, **more: {"inum": no, "idt": "05-04-2025", "val": 1180, "pos": pos, "rchrg": "N", "inv_typ": "R", "itms": [det(18, 1000, inter)], **more}  # noqa: E731
    return gstr1_file(reg.gstin, fp, b2b=[{"ctin": CUSTOMER, "inv": [inv("INV-1"), inv("INV-2", irn="a" * 64, irngendate="05-04-2025", srctyp="E-Invoice")]}, {"ctin": MAHARASHTRA, "inv": [inv("SEZ-1", "27", True, inv_typ="SEWP")]}],
                      b2cl=[{"pos": "27", "inv": [{"inum": "L-1", "idt": "06-04-2025", "val": 236000, "itms": [det(18, 200000, True)]}]}], b2cs=[{"sply_ty": "INTRA", "typ": "OE", "pos": "29", "rt": 5, "txval": 1000, "camt": 25, "samt": 25, "csamt": 0}, {"sply_ty": "INTRA", "typ": "OE", "pos": "29", "rt": 18, "txval": 100, "camt": 9, "samt": 9}],
                      exp=[{"exp_typ": "WOPAY", "inv": [{"inum": "E-1", "idt": "07-04-2025", "val": 5000, "sbpcode": "INBLR4", "sbnum": "1234567", "sbdt": "08-04-2025", "itms": [{"rt": 0, "txval": 5000, "iamt": 0}]}]}],
                      cdnr=[{"ctin": CUSTOMER, "nt": [{"ntty": "C", "nt_num": "CN-1", "nt_dt": "20-04-2025", "pos": "29", "rchrg": "N", "inv_typ": "R", "val": 118, "itms": [det(18, 100)]}]}], nil={"inv": [{"sply_ty": "INTRAB2C", "expt_amt": 300, "nil_amt": 0, "ngsup_amt": 20}]},
                      hsn={"data": [{"num": 1, "hsn_sc": "940320", "desc": "Racks", "uqc": "NOS", "qty": 10, "rt": 18, "txval": 2000, "camt": 180, "samt": 180}]}, doc_issue={"doc_det": [{"doc_num": 1, "docs": [{"num": 1, "from": "INV-1", "to": "INV-9", "totnum": 9, "cancel": 1, "net_issue": 8}]}]},
                      b2ba=[{"ctin": CUSTOMER, "inv": [{"oinum": "X"}]}])


def test_h_a_gstr1_file_goes_in_with_one_dialog(make_reg, api):
    reg = make_reg()
    imp = start(api, reg, "GSTR1_JSON", [upload("gstr1.json", whole_file(reg))])
    data = show(api, imp)
    assert data["step"] == "rows" and "columns" not in data and tabs(data) == {"B2B": 2, "B2CL": 1, "EXP": 1, "SEZ": 1, "B2C": 2, "NIL": 1, "CDNR": 1, "HSN": 1, "DOC": 1}, [r for b in data["blocks"] for r in b["rows"]]
    done = post(api, imp, "commit")
    assert {i.doc_no: (i.supply_type, i.portal_state, i.irn) for i in GstInvoice.objects.all()} == {"INV-1": ("R", NOT_SENT, ""), "INV-2": ("R", NOT_SENT, ""), "SEZ-1": ("SEWP", NOT_SENT, "")}
    assert GstNote.objects.get().note_type == "C" and GstHsn.objects.get().quantity == 10 and [x.gst_rate for x in GstConsumerSale.objects.get().lines.all()] == [5, 18]
    assert [(e["field"], e["reason"]) for e in done["exceptions"]] == [("Amended B2B invoices (b2ba)", "SHAPE_MISMATCH")]
    wrong = show(api, start(api, reg, "GSTR1_JSON", [upload("gstr1.json", whole_file(reg, "052025"))]))
    assert wrong["status"] == "refused" and "05-2025, not for Apr 2025" in wrong["error"]
    other = show(api, start(api, reg, "GSTR1_JSON", [upload("x.json", {"a": 1})]))
    assert other["status"] == "failed" and "not the JSON of a GSTR-1" in other["error"]


def test_tallys_own_json_is_in_the_shape_of_the_form(make_reg, api):
    reg = make_reg()
    imp = start(api, reg, "GSTR1_TALLY", [upload("tally.json", whole_file(reg))])
    assert show(api, imp)["step"] == "rows" and post(api, imp, "commit")["status"] == "posted" and GstInvoice.objects.count() == 3


def test_the_names_say_whose_word_it_is(make_reg, api):
    screen = api.get(f"/api/gst/registrations/{make_reg().id}/screen?on={APRIL}").data
    offers = next(f for f in screen["forms"] if f["form"] == "GSTR1")["imports"]
    assert {o["group"] for o in offers} == {"Import from a file", "Fetch what the portal holds"} and [(o["kind"], o["origin"]) for o in offers if o["kind"] == "GSTR1_JSON"] == [("GSTR1_JSON", "FILE"), ("GSTR1_JSON", "PORTAL")]
    assert next(f for f in screen["forms"] if f["form"] == "GSTR2B")["imports"][0]["kind"] == "GSTR2B_JSON" and screen["inward"][0]["imports"][0]["kind"] == "TALLY_PURCHASES"


def test_what_the_portal_holds_is_on_the_portal(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=DAY(2025, 4, 30))
    sale(ret, "INV-1", doc_date="2025-04-05", invoice_value="1770", lines=[{"gst_rate": "18", "taxable_value": "1500"}])
    imp = start(api, reg, "GSTR1_JSON", [upload("r1.json", whole_file(reg))], origin="PORTAL")
    assert "nothing is changed in it here" in change(api, imp, {"key": "b2b:1:1", "column": "taxable_value", "value": "5"}, expect=400)["detail"]
    post(api, imp, "commit")
    ret.refresh_from_db()
    assert ret.portal_read_at and {i.doc_no: i.portal_state for i in GstInvoice.objects.all()} == {"INV-1": EDITED, "INV-2": SENT, "SEZ-1": SENT}
    assert GstInvoice.objects.get(doc_no="INV-2").irn == "a" * 64
    row = next(r for r in drift.rows(ret) if r["name"].startswith("INV-1"))
    assert {"label": "Taxable value at 18%", "old": "1000", "new": "1500"} in row["changes"]


def gstr2b(reg, period="042025"):
    return {"chksum": "x", "data": {"gstin": reg.gstin, "rtnprd": period, "version": "1.0", "gendt": "14-05-2025", "itcsumm": {"itcavl": {}}, "docdata": {
        "b2b": [{"ctin": CUSTOMER, "trdnm": "Infosys Ltd", "supfildt": "11-05-2025", "supprd": "042025", "inv": [{"inum": "INF-77", "typ": "R", "dt": "03-04-2025", "val": 1280, "pos": "29", "rev": "N", "itcavl": "Y", "rsn": "", "items": [{"num": 1, "rt": 28, "txval": 1000, "cgst": 140, "sgst": 140}]},
                                                                                                                       {"inum": "INF-78", "typ": "R", "dt": "04-04-2025", "val": 118, "pos": "27", "rev": "N", "itcavl": "N", "rsn": "P", "txval": 100, "igst": 18}]}],
        "cdnr": [{"ctin": CUSTOMER, "trdnm": "Infosys Ltd", "supfildt": "11-05-2025", "supprd": "042025", "nt": [{"ntnum": "C-1", "typ": "C", "suptyp": "R", "dt": "09-04-2025", "val": 128, "pos": "29", "rev": "N", "itcavl": "Y", "items": [{"num": 1, "rt": 28, "txval": 100, "cgst": 14, "sgst": 14}]}]}],
        "impg": [{"refdt": "10-04-2025", "portcode": "INBLR4", "boenum": "7654321", "boedt": "10-04-2025", "isamd": "N", "txval": 5000, "igst": 900, "cess": 0}]}}}


def test_gstr2b_is_read_as_it_is(make_reg, api):
    reg = make_reg()
    imp = start(api, reg, "GSTR2B_JSON", [upload("2b.json", gstr2b(reg))], "GSTR2B", origin="PORTAL")
    assert tabs(show(api, imp)) == {"GSTR2B": 4}
    done = post(api, imp, "commit")
    assert done["exceptions"][0]["reason"] == "ENGINE_OWNED"
    got = {d.doc_no: d for d in GstInwardDocument.objects.filter(source="GSTR2B")}
    assert set(got) == {"INF-77", "INF-78", "C-1", "7654321"} and got["C-1"].doc_kind == "CN" and got["7654321"].supplier_gstin == "" and got["INF-78"].itc_reason.startswith("Place of supply")
    assert got["INF-78"].lines.get().gst_rate is None and got["INF-78"].lines.get().igst == 18  # no rate in the file: none is made up
    data = api.get(f"/api/gst/registrations/{reg.id}/documents?source=GSTR2B&on={APRIL}").data
    assert data["total"]["taxable_value"] == "6000.00"  # the credit note taken off


def test_gstr2a_is_for_a_year_and_names_the_missing_months(make_reg, api):
    reg = make_reg()
    month = lambda code, no: {"gstin": reg.gstin, "fp": code, "b2b": [{"ctin": CUSTOMER, "cfs": "Y", "fldtr1": "11-May-25", "inv": [{"inum": no, "idt": "03-04-2025", "val": 1180, "pos": "29", "rchrg": "N", "inv_typ": "R", "itms": [det(18, 1000)]}]}]}  # noqa: E731
    imp = start(api, reg, "GSTR2A_JSON", [upload("4.json", month("042025", "A-1")), upload("5.json", month("052025", "A-2"))], "GSTR2A", "2026-03-31", "PORTAL")
    assert "Jun 2025" in show(api, imp)["notice"] and "Apr 2025" not in show(api, imp)["notice"]
    done = post(api, imp, "commit")
    assert GstInwardDocument.objects.filter(source="GSTR2A", period_type="YEAR").count() == 2 and any("Jun 2025" in e["field"] for e in done["exceptions"])
    old = start(api, reg, "GSTR2A_JSON", [upload("4.json", month("042024", "A-1"))], "GSTR2A", "2026-03-31", "PORTAL")
    assert "not in FY 2025-26" in show(api, old)["error"]


def test_gstr9_and_its_hsn_summary_are_two_requests(make_reg, api):
    reg = make_reg()
    file = {"gstin": reg.gstin, "fp": "032025", "table4": {"b2b": {"txval": 1000, "camt": 90, "samt": 90, "iamt": 0, "csamt": 0}, "strange": {"txval": 1}}, "table9": {"iamt": {"txpyble": 5}}, "table17": {"items": [{"hsn_sc": "940320", "uqc": "NOS", "qty": 3, "rt": 18, "txval": 900, "camt": 81, "samt": 81}]}}
    one = start(api, reg, "GSTR9_JSON", [upload("9.json", file)], "GSTR9", "2025-03-31", "PORTAL")
    done = post(api, one, "commit")
    assert {c.key: c.portal_value for c in GstCell.objects.all()} == {"4B.value": 1000, "4B.cgst": 90, "4B.sgst": 90, "4B.igst": 0, "4B.cess": 0, "9_igst.payable": 5} and not GstHsn.objects.exists()
    assert {e["reason"] for e in done["exceptions"]} == {"SHAPE_MISMATCH"} and len(done["exceptions"]) == 2
    two = start(api, reg, "GSTR9_HSN", [upload("9.json", file)], "GSTR9", "2025-03-31", "PORTAL")
    post(api, two, "commit")
    assert GstHsn.objects.get().quantity == 3 and GstHsn.objects.get().portal_state == SENT


# ---------------------------------------------------------------- the Excel route

def excel(api, reg, form="GSTR1", on=APRIL, table="", data=1):
    r = api.get(f"/api/gst/registrations/{reg.id}/excel?form={form}&on={on}&table={table}&data={data}")
    assert r.status_code == 200, r.content[:300]
    return r.content


def test_excel_goes_out_and_comes_back(make_reg, api, goods_book):
    reg = make_reg()
    ret = opened(reg, day=DAY(2025, 4, 30))
    add(api, ret, "B2B", doc_no="A-1", counterparty_gstin=CUSTOMER, doc_date="2025-04-05", gst_rate="18", taxable_value="1000")
    add(api, ret, "B2B", doc_no="A-1", gst_rate="5", taxable_value="200")
    add(api, ret, "B2C", place_of_supply="29", gst_rate="18", taxable_value="500")
    raw = excel(api, reg)
    wb = load_workbook(io.BytesIO(raw))
    assert wb.sheetnames[:12] == ["Index", "B2B", "B2CL", "Exports", "SEZ and Deemed Exports", "B2CS others", "B2CS e-com", "Exempt and Non taxable", "Cr notes-regd. persons", "Cr notes-B2CL", "Cr notes-Exports", "Advances received"] and wb["Lists"].sheet_state == "hidden"
    assert [c.value for c in wb["B2B"][4]][:2] == ["A-1", "Infosys Ltd"] and wb["B2B"].max_row >= 5 and [r[1].value for r in wb["Index"].iter_rows(min_row=5)][:2] == ["B2B", "B2CL"]
    imp = start(api, reg, "GST_EXCEL", [upload("all.xlsx", raw)])
    going = show(api, imp)["going"]
    assert (going["new"], going["same"], going["differs"], going["fix"]) == (0, 2, 0, 0)
    # one table, changed in Excel: a number more, another amount
    wb = load_workbook(io.BytesIO(excel(api, reg, table="B2B")))
    assert [s.title for s in wb if s.sheet_state == "visible"] == ["B2B", "Help"]
    sheet, heads = wb["B2B"], [c.value for c in wb["B2B"][3]]
    at = lambda name: heads.index(name) + 1  # noqa: E731
    sheet.cell(4, at("Taxable value"), 1500), sheet.cell(4, at("Central Tax"), 135), sheet.cell(4, at("State Tax"), 135), sheet.cell(4, at("Invoice Value"), 1980), sheet.cell(5, at("Invoice Value"), 1980)
    for name, value in (("Invoice No.", "A-2"), ("GSTIN", CUSTOMER), ("Invoice Date", dt.datetime(2025, 4, 9)), ("Tax Rate(%)", 18), ("Taxable value", 100)):
        sheet.cell(6, at(name), value)
    sheet.cell(7, at("Invoice No."), "A-2"), sheet.cell(7, at("Tax Rate(%)"), 5), sheet.cell(7, at("Taxable value"), 10)  # one more rate: the rest is as above
    out = io.BytesIO()
    wb.save(out)
    imp = start(api, reg, "GST_EXCEL", [upload("b2b.xlsx", out.getvalue())], table="B2B")
    data = show(api, imp)
    assert (data["going"]["new"], data["going"]["differs"]) == (1, 1), data["blocks"]
    post(api, imp, "commit", overwrite=True, confirm=data["going"]["confirm"])
    assert {(i.doc_no, i.invoice_value, tuple(x.taxable_value for x in i.lines.all())) for i in GstInvoice.objects.all()} == {("A-1", 1980, (1500, 200)), ("A-2", D("128.50"), (100, 10))}


def test_the_format_only_is_empty_and_the_sheets_follow_the_form(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=DAY(2025, 4, 30))
    sale(ret, "S-1", doc_date="2025-04-05", counterparty_name="=HYPERLINK(1)")
    wb = load_workbook(io.BytesIO(excel(api, reg, data=0)))
    assert wb["B2B"].cell(4, 1).value is None and wb["B2B"].data_validations.count > 3 and wb["Exempt and Non taxable"].cell(4, 1).value == "To registered persons, Inter-State"
    assert {"B2CS others", "B2CS e-com"} <= set(wb.sheetnames)
    full = load_workbook(io.BytesIO(excel(api, reg)))
    assert full["B2B"].cell(4, 2).value == "=HYPERLINK(1)" and full["B2B"].cell(4, 2).data_type == "s"  # text, not a formula
    empty = start(api, reg, "GST_EXCEL", [upload("x.xlsx", book({"Other": [["a", "b"]]}))])
    assert "Export format only" in show(api, empty)["error"]


# ---------------------------------------------------------------- i: e-invoicing

def test_i_the_portal_comes_first(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=DAY(2025, 4, 30))
    assert api.post(f"/api/gst/registrations/{reg.id}/einvoice", {"from": "2025-04-01"}, format="json").data["einvoice_from"] == DAY(2025, 4, 1)
    values = dict(doc_no="A-1", counterparty_gstin=CUSTOMER, doc_date="2025-04-05", gst_rate="18", taxable_value="1000")
    no = add(api, ret, "B2B", expect=400, **values)
    assert no["code"] == "fetch_first" and "has not been fetched yet" in no["detail"] and not GstInvoice.objects.exists()
    assert api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data["to_fetch"]
    assert start(api, reg, expect=400)["code"] == "fetch_first"
    add(api, ret, "DOC", nature="1", from_no="A-1", to_no="A-9", total="9")  # no sales: nothing to warn about
    r = api.post(f"/api/gst/returns/{ret.id}/rows", {"table": "B2B", "data": {"doc_no": "Z"}}, format="json")
    assert r.data["code"] == "fetch_first"
    post(api, start(api, reg, "GSTR1_JSON", [upload("r1.json", whole_file(reg))], origin="PORTAL"), "commit")
    add(api, ret, "B2B", **values)
    assert GstInvoice.objects.filter(doc_no="A-1").exists()
    # another month: going on without fetching is possible, and it is on record who did
    may = opened(reg, day=DAY(2025, 5, 31))
    r = api.post(f"/api/gst/returns/{may.id}/schedules/B2B", {"grid": "B2B", "values": {**values, "doc_no": "M-1", "doc_date": "2025-05-05"}, "anyway": True}, format="json")
    assert r.status_code == 201 and AuditLog.objects.filter(action="gst_typed_first", record_id=str(may.id), user__isnull=False).exists()
    add(api, may, "B2B", **{**values, "doc_no": "M-2", "doc_date": "2025-05-06"})
    earlier = opened(reg, day=DAY(2025, 3, 31))
    add(api, earlier, "B2B", **{**values, "doc_no": "F-1", "doc_date": "2025-03-05"})  # before e-invoicing began


# ---------------------------------------------------------------- j: changed after it was sent

def test_j_a_change_after_sending_is_listed_with_both_figures(make_reg, api):
    ret = opened(make_reg(), day=DAY(2025, 4, 30))
    row = sale(ret, "S-1", doc_date="2025-04-05")
    row.portal_state = SENT
    row.save(by_portal=True)
    r = api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1", {"grid": "B2B", "values": {"taxable_value": "1200"}}, format="json")
    assert r.status_code == 200 and GstInvoice.objects.get().portal_state == EDITED
    api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1", {"grid": "B2B", "values": {"taxable_value": "1300"}}, format="json")
    data = api.get(f"/api/gst/returns/{ret.id}/changed").data
    one = data["rows"][0]
    assert one["name"].startswith("S-1") and one["action"] == "Upload again" and {"label": "Taxable value at 18%", "old": "1000", "new": "1300"} in one["changes"] and {"label": "Central Tax at 18%", "old": "90", "new": "117"} in one["changes"]
    api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1?grid=B2B")
    assert api.get(f"/api/gst/returns/{ret.id}/changed").data["rows"][0]["action"] == "Delete on the portal" and GstInvoice.objects.get().portal_state == DELETING


@pytest.fixture
def reader(portal, monkeypatch):
    monkeypatch.setattr(portal, "reads", ("GSTR1", "IFF"), raising=False)
    return portal


def test_after_an_upload_the_portal_is_read_again(make_reg, api, reader, preparer):
    reg = make_reg()
    post(api, start(api, reg, "GSTR1_JSON", [upload("r1.json", whole_file(reg))], origin="PORTAL"), "commit")
    ret = GstReturn.objects.get()
    row = GstInvoice.objects.get(doc_no="INV-2")
    r = api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1", {"grid": "B2B", "values": {"taxable_value": "1200"}}, format="json")
    assert "takes the IRN off" in r.data["done"]["warnings"][0]
    signed_in(reg)
    after = whole_file(reg)
    after["b2b"][0]["inv"][1] = {"inum": "INV-2", "idt": "05-04-2025", "val": 1416, "pos": "29", "rchrg": "N", "inv_typ": "R", "itms": [det(18, 1200)]}  # changed, and without its IRN
    del after["b2b"][0]["inv"][0]
    reader.plays(upload=Answer(QUEUED, "UP-1"), look=Answer(PROCESSED, "UP-1"), ask=Answer(PROCESSED, document=after))
    req = services.start({"do": "send", "ret": ret.id}, preparer)["done"]
    services.start({"do": "check", "request": req.id}, preparer)
    assert ("ask", "REREAD") in reader.calls  # by itself
    row.refresh_from_db(), ret.refresh_from_db()
    assert (row.irn, row.irn_was, row.portal_state) == ("", "a" * 64, SENT) and "took the IRN off INV-2" in ret.portal_note
    assert GstInvoice.objects.get(doc_no="INV-1").portal_state == NOT_SENT and "Not on the portal: INV-1" in ret.portal_note
    assert drift.payload(ret)["lost_irn"][0]["name"].startswith("INV-2")


def test_when_reading_again_fails_it_is_said(make_reg, portal, preparer):
    ret = opened(make_reg(), day=DAY(2025, 4, 30))
    sale(ret, "S-1", doc_date="2025-04-05")
    signed_in(ret.registration)
    portal.plays(look=Answer(PROCESSED, "REF"))
    req = services.start({"do": "send", "ret": ret.id}, preparer)["done"]
    services.start({"do": "check", "request": req.id}, preparer)
    ret.refresh_from_db()
    assert GstInvoice.objects.get().portal_state == SENT and "could not be read again" in ret.portal_note and ret.lock() is None


def test_fetching_waits_for_the_portal(make_reg, api, reader, preparer):
    reg = make_reg()
    signed_in(reg)
    reader.plays(ask=Answer(QUEUED, "T-1"), look=Answer(PROCESSED, "T-1", document=whole_file(reg)))
    r = api.post(f"/api/gst/registrations/{reg.id}/ask", {"form": "GSTR1", "on": APRIL, "kind": "GSTR1_JSON"}, format="json")
    assert r.status_code == 202 and r.data["status"] == "waiting", r.data
    imp = StagedImport.objects.get()
    services.start({"do": "check", "request": imp.parts.get().request_id}, preparer)
    data = show(api, imp.id)
    assert data["status"] == "parsed" and tabs(data)["B2B"] == 2
    assert post(api, imp.id, "commit")["status"] == "posted" and GstReturn.objects.get().portal_read_at


def test_four_quarters_are_four_requests(make_reg, api, reader):
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    signed_in(reg)
    answer = lambda no: Answer(PROCESSED, document={"b2b": [{"ctin": RAJ, "inv": [{"inum": no, "idt": "05-04-2024", "val": 1180, "pos": "29", "rchrg": "N", "itms": [det(18, 1000)]}]}]})  # noqa: E731
    reader.plays(ask=[answer("Q1"), answer("Q2"), answer("Q3"), answer("Q4")])
    r = api.post(f"/api/gst/registrations/{reg.id}/ask", {"form": "GSTR4", "on": "2025-03-31", "kind": "GSTR4A_EXCEL"}, format="json")
    assert r.data["status"] == "parsed" and [c for c in reader.calls if c[0] == "ask"] == [("ask", "ROWS")] * 4
    assert show(api, r.data["id"])["blocks"][0]["rows"][0]["cells"]["taxable_value"] == "4000.00"


def test_without_a_way_to_the_portal_it_says_so(make_reg, api):
    r = api.post(f"/api/gst/registrations/{make_reg().id}/ask", {"form": "GSTR1", "on": APRIL, "kind": "GSTR1_JSON"}, format="json")
    assert r.status_code == 400 and r.data["code"] == "not_connected" and not StagedImport.objects.exists()


# ---------------------------------------------------------------- k, l: the report and the log

def test_k_every_line_of_every_report_has_a_reason_and_an_action(make_reg, four, api):
    reg, q, starts = four
    regular = registrations.register(reg.client, number_for("07"), DAY(2024, 4, 1), "REGULAR")
    raw = whole_file(regular)
    raw["b2b"][0]["inv"][0]["inv_typ"] = "CBW"
    runs = [start(api, reg, "GSTR4A_EXCEL", [upload("q2.xlsx", q[1])], "GSTR4", "2025-03-31", "PORTAL", parts=[starts[1]]), start(api, regular, "GSTR1_JSON", [upload("a.json", raw)]), start(api, regular, "GSTR2B_JSON", [upload("b.json", gstr2b(regular))], "GSTR2B", origin="PORTAL"), start(api, regular)]
    assigned(api, runs[-1])
    for imp in runs:
        done = post(api, imp, "commit")
        assert done["exceptions"], imp
        assert all(e["reason"] in REASONS and e["field"] and e["todo"] for e in done["exceptions"]) and set(done["reasons"]) == REASONS
    assert StagedImport.objects.get(pk=runs[-1]).outcome["left"] == 7  # nothing was filled in, so nothing went in, and all seven are named
    assert not GstInvoice.objects.filter(doc_no__startswith="S/").exists()


def test_l_the_log_has_every_change_of_the_grid(make_reg, api, preparer):
    imp = start(api, make_reg())
    assigned(api, imp)
    filled(api, imp)
    change(api, imp, {"key": "R6:18", "column": "taxable_value", "value": "1100"}, {"key": "R7:18", "dropped": True})
    change(api, imp, {"key": "sum:B2C:29::18", "column": "taxable_value", "value": "=ROWS()-100"})
    log = api.get(f"/api/gst/imports/{imp}/log").data
    said = {(x["line"], x["column"], x["old"], x["new"]) for x in log}
    assert {("R6:18", "Taxable value", "1000", "1100"), ("R7:18", "Left out", "No", "Yes"), ("sum:B2C:29::18", "Taxable value", "=ROWS()", "=ROWS()-100"), ("R11:NA", "Supply Type", "", "EXM:INTRA"), ("R6:18", "Reverse Charge", "", "no")} <= said
    assert all(x["user"] == preparer.username for x in log if x["line"]) and any(x["note"].startswith("Columns as in version 1") for x in log) and any(x["what"].startswith("The usual value") for x in log)
    def cells():
        return {(i.key, c): v for i in StagedItem.objects.filter(staged=imp) for c, v in {**i.data["cells"], **i.data.get("formulas", {})}.items()}
    # every cell that is not as it was read is in the log, with the value it has now
    last = {(a.field.rpartition(" ")[0], a.field.rpartition(" ")[2]): a.new_value for a in AuditLog.objects.filter(model="imports.StagedImport", record_id=str(imp)).order_by("id") if " " in a.field}
    typed = {(i.key, c) for i in StagedItem.objects.filter(staged=imp) for c in i.data.get("typed", {})}
    now = cells()
    assert len(typed) > 20 and all(last[k] == now.get(k) for k in typed)
    assert AuditLog.objects.filter(model="imports.StagedImport", record_id=str(imp)).exclude(user=preparer).count() == 0


def test_a_formula_can_only_add_up():
    of = lambda text: formulas.work_out(text, lambda n: D(n * 100), lambda: D(1000))[0]  # noqa: E731
    assert (of("=R1+R4-R9"), of("=SUM(R1:R3,R9)*2"), of("=ROWS()-150"), of("1,250.5"), of("=-(2+3)*4/8")) == (-400, 3000, 850, D("1250.5"), D("-2.5"))
    for wrong in ("=A1", "=R1:R2", "=SUM(R3:R1)", "=1/0", "abc", "=ROWS", "=" + "(" * 60 + "1" + ")" * 60):
        with pytest.raises(BusinessRuleError):
            of(wrong)


def test_a_line_that_waits_does_not_count_in_the_sum(make_reg, api):
    """An invoice with one rate that needs correcting goes in whole or not at all."""
    heads = ["Date", "Particulars", "Voucher No.", "GSTIN/UIN", "Gross Total", "Sales @ 5%", "Sales @ 18%", "CGST 2.5%", "SGST 2.5%", "CGST 9%", "SGST 9%"]
    rows = [[day(3), "Cash", "S/1", None, 2230, 1000, 1000, 25, 25, 90, 90], [day(4), "Cash", "S/2", None, 105, 100, None, 2.5, 2.5, None, None]]
    imp = start(api, make_reg(), files=[upload("s.xlsx", sales_register(rows, heads))])
    post(api, imp, "columns", changes=[{"column": c, "agree": True} for c in heads[5:]], go=True)
    post(api, imp, "usual")
    data = change(api, imp, {"key": "R6:18", "column": "supply_type", "value": ""}, tab="B2C")
    assert tabs(data) == {"fix": 2, "B2C": 1} and data["blocks"][0]["rows"][0]["cells"]["taxable_value"] == "100.00"


def test_a_line_stays_in_sight_while_it_is_filled_in(make_reg, api):
    imp = start(api, make_reg())
    assigned(api, imp)
    r = api.patch(f"/api/gst/imports/{imp}", {"changes": [{"key": "R6:18", "column": c, "value": v} for c, v in (("supply_type", "R"), ("reverse_charge", "No"), ("cess", "0"), ("place_of_supply", "29"))], "tab": "fix", "keep": ["R6:18"]}, format="json").data
    assert r["tab"] == "fix" and tabs(r) == {"fix": 6, "B2B": 1} and [x["place"] for x in r["blocks"][0]["rows"]] == ["B2B"] + ["fix"] * 6
    assert len(show(api, imp, "fix")["blocks"][0]["rows"]) == 6


def test_iff_takes_only_what_it_has(make_reg, api):
    reg = make_reg(scheme="QRMP")
    imp = start(api, reg, "GSTR1_JSON", [upload("a.json", whole_file(reg))], "IFF")
    data = show(api, imp)
    assert tabs(data) == {"B2B": 2, "SEZ": 1, "CDNR": 1, "out": 7}
    done = post(api, imp, "commit")
    assert any("GSTR-1 of the quarter" in e["todo"] for e in done["exceptions"])


def test_a_filed_return_takes_nothing_in(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=DAY(2025, 4, 30))
    imp = start(api, reg)
    assigned(api, imp)
    filled(api, imp)
    screens.record_filed(ret, DAY(2025, 5, 10), "")
    assert post(api, imp, "commit", 400)["code"] == "locked" and start(api, reg, expect=400)["code"] == "locked"
    assert not GstInvoice.objects.exists() and StagedImport.objects.get(pk=imp).status == "parsed"


def test_a_stranger_and_the_income_tax_page_do_not_see_it(make_reg, api):
    from apps.core.models import Firm, User
    imp = start(api, make_reg())
    other = api_of(User.objects.create_user("else", password="x-test-pass", firm=Firm.objects.create(name="Other"), role="partner"))
    assert [other.get(f"/api/gst/imports/{imp}{x}").status_code for x in ("", "/log", "/records")] == [404] * 3
    assert api.get("/api/imports").data == [] and api.get(f"/api/imports/{imp}").status_code == 404


def test_reading_cells():
    assert [str(sheets.number(x)) for x in ("1,18,000.50", "(500)", "1180.00 Dr", "\u20b9 10")] == ["118000.50", "-500", "1180.00", "10"] and sheets.number(" - ") is None
    assert [str(sheets.day(x)) for x in ("3-Apr-25", "03/04/2025", "2025-04-03", "3.4.25")] == ["2025-04-03"] * 4
    with pytest.raises(ValueError):
        sheets.day("31-02-2025")
    assert mapping._guess_rate("CGST 28%", "cgst", {"28"}, ["18", "28"]) == "28" and mapping._guess_rate("CGST 9%", "cgst", {"18"}, ["18", "28"]) == "18"


@pytest.mark.parametrize("column, value, said", [("taxable_value", "1e999", "too large"), ("taxable_value", "9" * 20, "too large"), ("taxable_value", "NaN", "not a number"), ("quantity", "1e40", "too large"), ("doc_date", "2025-99-99", "not a date")])
def test_a_value_that_cannot_be_is_said_and_not_an_error(make_reg, api, column, value, said):
    reg = make_reg()
    imp = start(api, reg, "GSTR1_JSON", [upload("r1.json", whole_file(reg))])
    key_ = show(api, imp, "B2B")["blocks"][0]["rows"][0]["key"]
    assert said in change(api, imp, {"key": key_, "column": column, "value": value}, expect=400)["detail"]
    ret = opened(make_reg(state="27"), day=DAY(2025, 4, 30))
    typed = dict(doc_no="A-1", counterparty_gstin=CUSTOMER, doc_date="2025-04-05", gst_rate="18", taxable_value="1000", place_of_supply="29")
    assert said in add(api, ret, "B2B", expect=400, **{**typed, column: value})["detail"]


def test_a_damaged_file_is_shown_not_refused_with_an_error(make_reg, api):
    reg = make_reg()
    raw = whole_file(reg)
    lines_ = raw["b2b"][0]["inv"]
    lines_[0]["itms"][0]["itm_det"]["txval"] = "abc"
    lines_[1]["inum"], lines_[1]["itms"][0]["itm_det"]["rt"] = "A\x00B", 10 ** 9
    raw["b2cl"][0]["inv"][0]["val"] = "1e999"
    imp = start(api, reg, "GSTR1_JSON", [upload("r1.json", raw)])
    said = [r["problem"] for b in show(api, imp, "fix")["blocks"] for r in b["rows"]]
    assert len(said) == 3 and any("not a number" in x for x in said) and any("too large" in x for x in said) and any("Invoice No." in x for x in said), said
    done = post(api, imp, "commit")
    assert GstInvoice.objects.count() == 1 and not GstLargeSale.objects.exists() and len(done["exceptions"]) == 4
    from apps.gst.intake.sheets import read_json
    from apps.imports.staging import Unreadable
    with pytest.raises(Unreadable):
        read_json("x.json", b'{"gstin": NaN}')


def test_new_rows_go_in_together_as_if_each_was_saved(make_reg, api, preparer, monkeypatch):
    """The figures, the users and the log are those of save_row(), row by row."""
    from apps.gst.intake.targets import ReturnRows

    def one_by_one(self, units):
        for u in units:
            u.row, _ = entries.save_row(self.ret, u.row.TABLE, {**{n: getattr(u.row, n) for n in (*u.row.KEY, *u.row.VALUES)}, **({"lines": u.lines} if u.row.HAS_LINES else {})})

    def taken_in():
        reg, last = make_reg(), AuditLog.objects.order_by("-id").values_list("id", flat=True).first() or 0
        post(api, start(api, reg, "GSTR1_JSON", [upload("r1.json", whole_file(reg))]), "commit")
        ret = GstReturn.objects.get(registration=reg, form="GSTR1")
        rows = [(m.TABLE, r.key_text, r.copy(), r.portal_state, r.portal_copy, r.created_by_id, r.updated_by_id, [(x.position, x.created_by_id) for x in r.all_lines()]) for m in PortalRow.tables().values() for r in m.objects.filter(ret=ret)]
        log = sorted((e.model, e.field, e.old_value or "", e.new_value or "", e.action, e.user_id) for e in AuditLog.objects.filter(id__gt=last, model__startswith="gst.", action="create") if e.field not in ("ret_id", "row_id", "registration_id", "gstin", "state_code"))
        return rows, log

    with transaction.atomic():
        together = taken_in()
        transaction.set_rollback(True)
    monkeypatch.setattr(ReturnRows, "write_new", one_by_one)
    each = taken_in()
    assert len(together[0]) > 6 and together[0] == each[0]
    assert len(together[1]) > 60 and together[1] == each[1]


def test_a_big_register_is_quick(make_reg, api, django_assert_max_num_queries):
    rows = [[day(1 + n % 30), "Infosys Ltd", "Sales", f"S/{n}", CUSTOMER if n % 2 else None, 1180, 1000, None, 90, 90, None, None, None] for n in range(400)]
    imp = start(api, make_reg(), files=[upload("s.xlsx", sales_register(rows))])
    assigned(api, imp)
    with django_assert_max_num_queries(60):
        post(api, imp, "usual")
    with django_assert_max_num_queries(200):  # not some for each invoice
        post(api, imp, "commit")
    assert GstInvoice.objects.count() == 200


