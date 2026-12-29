"""
Stage 7G, part G: the windows of the purchases. The views of the round buttons and of 'Others' on twelve invoices (L13), and
purchases typed into the empty row, typed over and taken out.
"""
from decimal import Decimal as D

import pytest

from apps.gst import lists
from apps.gst.models import NO, PENDING, YES, GstInwardDocument, GstReconRow, GstSupplier

from test_gst_stage0 import CUSTOMER, api, api_of, make_reg, number_for, portal, signed_in  # noqa: F401
from test_gst_stage3 import BOOKS, DAY, KUMAR, RAJ, S2B, both, doc, month, ok, worked

pytestmark = pytest.mark.django_db
NEW = {"supplier_gstin": CUSTOMER, "supplier_name": "Infosys Ltd", "doc_no": "t-1", "doc_date": "05-04-2025", "taxable_value": "1,000", "cgst": "90", "sgst": "90"}


def url(reg, table="P_B2B", tail="", view="", m=4):
    return f"/api/gst/registrations/{reg.id}/reconciliation{tail}?on={month(m).end}&table={table}{'&view=' + view if view else ''}"


def shown(api, reg, view="", table="P_B2B", m=4):
    return ok(api.get(url(reg, table, view=view, m=m)))


def typed(api, reg, *rows, table="P_B2B", m=4, expect=200, **more):
    return ok(api.post(url(reg, table, "/typed", m=m), {"rows": list(rows), **more}, format="json"), expect)


def numbers(d):
    return sorted((r["cells"]["doc_no"], r["origin"]) for r in d["rows"])


# ---------------------------------------------------------------- L13

@pytest.fixture
def twelve(make_reg):
    """3 matched, 3 that match in part, 3 only in GSTR-2B, 3 only in the books; one of the last is marked Pending."""
    reg = make_reg()
    for n in range(1, 4):
        both(reg, 4, f"M-{n}")
        both(reg, 4, f"P-{n}", books={"cgst": 95})
        doc(reg, S2B, 4, f"T-{n}")
        doc(reg, BOOKS, 4, f"B-{n}")
    recon, _ = worked(reg)
    recon.rows.filter(doc_no="B-3").update(availability=PENDING)
    return reg


def test_l13_every_view_has_its_rows(twelve, api):
    two = lambda letter: [(f"{letter}-{n}", o) for n in (1, 2, 3) for o in ("BOOKS", "TWOB")]  # noqa: E731
    one = lambda letter, origin, of=(1, 2, 3): [(f"{letter}-{n}", origin) for n in of]  # noqa: E731
    right = {
        "partial": two("P"), "twob": one("T", "TWOB"), "books": one("B", "BOOKS"), "matched": two("M"),
        "available": [*one("B", "BOOKS", (1, 2)), *one("M", "BOOKS"), *one("P", "BOOKS")], "not_available": [],
        "all_2b": [*one("M", "TWOB"), *one("P", "TWOB"), *one("T", "TWOB")], "all_books": [*one("B", "BOOKS"), *one("M", "BOOKS"), *one("P", "BOOKS")],
        "register": [*one("B", "BOOKS"), *one("M", "BOOKS"), *one("P", "BOOKS")], "pending": [("B-3", "BOOKS")],
        "all": sorted([*two("P"), *two("M"), *one("T", "TWOB"), *one("B", "BOOKS")]),
    }
    for view, rows in right.items():
        d = shown(api, twelve, view)
        assert d["view"] == view and numbers(d) == sorted(rows), view
    d = shown(api, twelve)
    assert d["view"] == "all"  # it opens on All rows
    assert [s["label"] for s in (*d["steps"], *d["views"])] == ["Partially Matched", "2B only (Not in Books)", "Books only (Not in 2B)", "Matched", "ITC Available", "ITC not Available"]
    assert [s["label"] for s in d["others"]] == ["All 2B", "Revised Purchase register", "All Books", "ITC - Pending", "All rows"]


def test_l13_a_row_of_gstr2b_set_to_yes_is_in_the_register_and_one_set_to_no_is_not_available(twelve, api):
    of = {r["cells"]["doc_no"]: r["id"] for r in shown(api, twelve, "twob")["rows"]}
    ok(api.patch(url(twelve), {"changes": [{"row": of["T-1"], "column": "availability", "value": YES}, {"row": of["T-2"], "column": "availability", "value": NO}]}, format="json"))
    assert ("T-1", "TWOB") in numbers(shown(api, twelve, "register")) and ("T-2", "TWOB") not in numbers(shown(api, twelve, "register"))
    assert numbers(shown(api, twelve, "not_available")) == [("T-2", "TWOB")]


def test_g3_the_lines_below_the_rows(twelve, api):
    d = shown(api, twelve)["summary"]
    assert [x["label"] for x in d["rows"]] == ["As per 2B", "As per Books (Revised purchase register)", "ITC in Books rows^", "ITC in '2B only' rows"] or [x["key"] for x in d["rows"]] == ["per_2b", "register", "books", "only_2b", "difference"]
    of = {x["key"]: x["values"] for x in d["rows"]}
    assert D(of["books"]["cgst"]) == 3 * 90 + 3 * 95 + 2 * 90 and D(of["only_2b"]["cgst"]) == 0
    assert D(of["difference"]["cgst"]) == D(of["per_2b"]["cgst"]) - D(of["books"]["cgst"]) - D(of["only_2b"]["cgst"])
    assert d["footnote"].startswith("^")


# ---------------------------------------------------------------- the columns, and the lists in them

def test_g2_the_columns_of_a_purchase_and_the_list_of_states(twelve, api):
    d = shown(api, twelve)
    assert [c["label"] for c in d["columns"]] == ["Supplier Name", "GSTIN", "Invoice No.", "Invoice Date", "Invoice Value", "Taxable value", "Total tax", "IGST", "Central Tax", "State Tax", "Cess", "State of supply", "ITC Availability",
                                                  "IGST ITC", "Central Tax ITC", "State Tax ITC", "Cess ITC", "Remarks", "Mismatch Reason", "Origin"]
    states = next(c for c in d["columns"] if c["name"] == "place_of_supply")["options"]
    assert len(states) == 38 and states[0]["label"] == "Andaman & Nicobar Islands" and states[-1]["label"] == "West Bengal"
    assert [o["label"] for o in next(c for c in d["columns"] if c["name"] == "availability")["options"]] == ["No", "Pending", "Yes"]
    of = {(r["origin"], r["cells"]["doc_no"]): r["can"] for r in d["rows"]}
    assert "taxable_value" in of["BOOKS", "M-1"] and "availability" in of["BOOKS", "M-1"] and "total_tax" not in of["BOOKS", "M-1"]
    assert of["TWOB", "M-1"] == [] and "availability" in of["TWOB", "T-1"] and "taxable_value" not in of["TWOB", "T-1"]  # what the supplier reported is not changed


def test_g2_the_rate_stands_there_up_to_2024_25(make_reg, api):
    reg = make_reg(since=DAY(2024, 4, 1))
    d = ok(api.get(f"/api/gst/registrations/{reg.id}/reconciliation?on=2025-01-31&table=P_B2B"))
    assert [c["label"] for c in d["columns"]][4:6] == ["Invoice Value", "Tax Rate(%)"]


def test_g5_the_notes_have_headings_of_their_own(make_reg, api):
    reg = make_reg()
    both(reg, 4, "CN-1", kind="CN")
    worked(reg)
    d = shown(api, reg, table="P_NOTES")
    assert [c["label"] for c in d["columns"]][:18] == ["Supplier Name", "GSTIN", "Type of document", "Note No.", "Note Date", "Note Value", "Taxable value", "IGST", "Central Tax", "State Tax", "Cess", "IGST ITC", "Central Tax ITC", "State Tax ITC", "Cess ITC",
                                                       "Supply Type", "Remarks", "Origin"]
    assert [c.get("above") for c in d["columns"][3:6]] == ["Credit/Debit"] * 3
    assert [o["label"] for o in d["columns"][2]["options"]] == ["Credit Note", "Debit Note"] and {r["cells"]["doc_kind"] for r in d["rows"]} == {"Credit Note"}
    assert [o["label"] for o in d["columns"][15]["options"]] == [label for _, label in lists.pairs(lists.NOTE_SUPPLY)]


# ---------------------------------------------------------------- the empty row at the end

def test_b3_a_purchase_is_typed_in_before_gstr2b_is_there(make_reg, api):
    reg = make_reg()
    GstSupplier.objects.create(client=reg.client, name="Infosys Ltd", gstin=CUSTOMER)
    d = shown(api, reg)
    assert d["spare"] and not d["begun"] and d["rows"] == [] and d["suppliers"][0]["fills"]["supplier_gstin"] == CUSTOMER
    half = typed(api, reg, {"key": "new1", "cells": {"supplier_name": "infosys ltd", "taxable_value": "1000", "cgst": "90"}})["typed"]["new1"]
    assert not half["ok"] and half["missing"] == ["doc_no", "doc_date"]
    assert half["cells"]["supplier_gstin"] == CUSTOMER and half["cells"]["sgst"] == "90" and half["cells"]["place_of_supply"] == "Karnataka"
    assert not GstInwardDocument.objects.exists()  # what is not complete is not kept
    d = typed(api, reg, {"key": "new1", "cells": NEW})
    assert d["typed"]["new1"]["ok"] and numbers(d) == [("T-1", "BOOKS")] and d["rows"][0]["key"] in d["made"]
    x = GstInwardDocument.objects.get()
    assert (x.doc_no, x.supplier_name, x.place_of_supply, x.reverse_charge, x.invoice_value) == ("T-1", "Infosys Ltd", "29", False, D(1180)) and x.period_start == month(4).start
    assert "already" in typed(api, reg, {"key": "new2", "cells": NEW})["typed"]["new2"]["problem"]


def test_b3_it_is_matched_as_soon_as_it_is_typed(make_reg, api):
    reg = make_reg()
    first, _ = both(reg, 4, "A-1")
    doc(reg, S2B, 4, "T-1", day=first.doc_date)
    worked(reg)
    assert numbers(shown(api, reg, "twob")) == [("T-1", "TWOB")]
    d = typed(api, reg, {"key": "new1", "cells": {**NEW, "doc_date": first.doc_date.isoformat()}}, view="matched")
    assert d["typed"]["new1"]["ok"] and ("T-1", "BOOKS") in numbers(d) and ("T-1", "TWOB") in numbers(d)


def test_g2_a_cell_of_the_books_is_typed_over_and_one_of_gstr2b_is_not(make_reg, api):
    reg = make_reg()
    both(reg, 4, "A-1", books={"cgst": 95})
    recon, _ = worked(reg)
    of = {r.origin: r.pk for r in recon.rows.all()}
    d = typed(api, reg, {"key": str(of["BOOKS"]), "cells": {"cgst": "90", "sgst": "90"}}, view="matched")
    assert d["typed"][str(of["BOOKS"])]["ok"] and numbers(d) == [("A-1", "BOOKS"), ("A-1", "TWOB")]
    x = GstInwardDocument.objects.get(source=BOOKS)
    assert x.lines.get().cgst == 90 and x.lines.get().gst_rate == 18 and x.invoice_value == D(1180)  # it was the sum, and stays the sum
    assert "GSTR-2B" in typed(api, reg, {"key": str(of["TWOB"]), "cells": {"cgst": "1"}})["typed"][str(of["TWOB"])]["problem"]
    assert "missing" in typed(api, reg, {"key": str(of["BOOKS"]), "cells": {"doc_no": ""}})["typed"][str(of["BOOKS"])]["problem"]


def test_l3_a_state_outside_the_list_is_refused(make_reg, api):
    reg = make_reg()
    got = typed(api, reg, {"key": "new1", "cells": {**NEW, "place_of_supply": "Karnatka"}}, {"key": "new2", "cells": {**NEW, "doc_no": "T-2", "place_of_supply": "karnataka"}})["typed"]
    assert not got["new1"]["ok"] and got["new1"]["field"] == "place_of_supply" and "not in the list" in got["new1"]["problem"] and got["new2"]["ok"]
    assert [x.doc_no for x in GstInwardDocument.objects.all()] == ["T-2"]


def test_g1_a_purchase_typed_into_the_table_with_reverse_charge_has_it(make_reg, api):
    reg = make_reg()
    typed(api, reg, {"key": "new1", "cells": NEW}, table="P_RC")
    assert GstInwardDocument.objects.get().reverse_charge and numbers(shown(api, reg, table="P_RC")) == [("T-1", "BOOKS")] and shown(api, reg)["rows"] == []


def test_g5_a_note_needs_its_kind_and_keeps_its_supply_type(make_reg, api):
    reg = make_reg()
    assert typed(api, reg, {"key": "new1", "cells": NEW}, table="P_NOTES")["typed"]["new1"]["missing"] == ["doc_kind"]
    d = typed(api, reg, {"key": "new1", "cells": {**NEW, "doc_kind": "Credit Note", "supply_type": "Deemed Exports"}}, table="P_NOTES")
    x = GstInwardDocument.objects.get()
    assert (x.doc_kind, x.supply_type) == ("CN", "DE") and d["rows"][0]["cells"]["taxable_value"] == "-1000.00"
    typed(api, reg, {"key": d["rows"][0]["key"], "cells": {"taxable_value": "-1200"}}, table="P_NOTES")
    x.refresh_from_db()
    assert x.lines.get().taxable_value == 1200 and x.supply_type == "DE"


def test_b3_delete_takes_it_out_of_the_books(make_reg, api):
    reg = make_reg()
    both(reg, 4, "A-1")
    doc(reg, BOOKS, 4, "A-2")
    recon, _ = worked(reg)
    keys = [str(r.pk) for r in recon.rows.filter(origin="BOOKS")]
    d = typed(api, reg, *({"key": k, "drop": True} for k in keys))
    assert numbers(d) == [("A-1", "TWOB")] and not GstInwardDocument.objects.filter(source=BOOKS).exists()
    assert GstReconRow.objects.count() == 1


def test_an_invoice_with_two_rates_is_not_changed_by_its_sum(make_reg, api):
    reg = make_reg()
    x = doc(reg, BOOKS, 4, "A-1")
    x.lines.create(gst_rate=5, taxable_value=100, cgst=D("2.5"), sgst=D("2.5"))
    row = shown(api, reg)["rows"][0]
    assert "taxable_value" not in row["can"] and "doc_no" in row["can"]
    assert "more than one rate" in typed(api, reg, {"key": row["key"], "cells": {"taxable_value": "900"}})["typed"][row["key"]]["problem"]
    assert typed(api, reg, {"key": row["key"], "cells": {"doc_no": "A-9"}})["typed"][row["key"]]["ok"] and x.lines.count() == 2


def test_the_tax_follows_from_the_rate_where_there_is_one(make_reg, api):
    reg = make_reg(since=DAY(2024, 4, 1))
    at = f"/api/gst/registrations/{reg.id}/reconciliation/typed?on=2025-01-31&table=P_B2B"
    cells = {"supplier_gstin": KUMAR, "doc_no": "K-1", "doc_date": "10-01-2025", "gst_rate": "18", "taxable_value": "1000"}
    ok(api.post(at, {"rows": [{"key": "new1", "cells": cells}, {"key": "new2", "cells": {**cells, "supplier_gstin": RAJ, "doc_no": "R-1"}}]}, format="json"))
    of = {x.doc_no: x.lines.get() for x in GstInwardDocument.objects.all()}
    assert (of["K-1"].igst, of["K-1"].cgst) == (180, 0) and (of["R-1"].igst, of["R-1"].cgst, of["R-1"].sgst) == (0, 90, 90)


def test_nothing_is_typed_into_a_month_that_was_filed(make_reg, api):
    reg = make_reg()
    both(reg, 4, "A-1")
    worked(reg)
    from apps.gst import registrations
    ret = registrations.open_return(reg, "GSTR3B", month(4).end)
    type(ret).objects.filter(pk=ret.pk).update(filed_on=DAY(2025, 5, 20))
    d = shown(api, reg)
    assert not d["spare"] and all(r["can"] == [] for r in d["rows"])
    assert typed(api, reg, {"key": "new1", "cells": NEW}, expect=400)["code"] == "locked"


def test_another_firm_cannot_type_into_it(make_reg):
    from apps.core.models import Firm, User

    stranger = User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Other"))
    assert api_of(stranger).post(url(make_reg(), tail="/typed"), {"rows": []}, format="json").status_code == 404


def test_b3_paste_with_overwrite_leaves_only_what_was_pasted_and_keeps_the_answers(make_reg, api):
    reg = make_reg()
    first, _ = both(reg, 4, "A-1")
    doc(reg, BOOKS, 4, "A-2")
    doc(reg, BOOKS, 4, "R-1", rc=True)
    recon, _ = worked(reg)
    recon.rows.filter(origin="BOOKS", doc_no="A-1").update(availability=PENDING)
    row = {**NEW, "doc_no": "A-1", "doc_date": first.doc_date.isoformat()}
    d = typed(api, reg, {"key": "new1", "cells": row}, {"key": "new2", "cells": {**NEW, "doc_no": "A-3"}}, {"key": "new3", "cells": {**NEW, "doc_no": "A-4", "place_of_supply": "Karnatka"}}, replace=True)
    assert [d["typed"][k]["ok"] for k in ("new1", "new2", "new3")] == [True, True, False]
    assert sorted(x.doc_no for x in GstInwardDocument.objects.filter(source=BOOKS)) == ["A-1", "A-3", "R-1"]
    assert recon.rows.get(origin="BOOKS", doc_no="A-1").availability == PENDING
    d = typed(api, reg, {"key": "new1", "cells": {**NEW, "place_of_supply": "Karnatka"}}, replace=True)
    assert not d["typed"]["new1"]["ok"] and GstInwardDocument.objects.filter(source=BOOKS).count() == 3  # nothing was right, so nothing is replaced


def test_the_same_number_with_another_rate_is_one_more_line_of_it(make_reg, api):
    reg = make_reg(since=DAY(2024, 4, 1))
    at = f"/api/gst/registrations/{reg.id}/reconciliation/typed?on=2025-01-31&table=P_B2B"
    cells = {"supplier_gstin": KUMAR, "doc_no": "K-1", "doc_date": "10-01-2025", "gst_rate": "18", "taxable_value": "1000"}
    ok(api.post(at, {"rows": [{"key": "new1", "cells": cells}, {"key": "new2", "cells": {**cells, "gst_rate": "5"}}]}, format="json"))
    x = GstInwardDocument.objects.get()
    assert sorted((n.gst_rate, n.igst) for n in x.lines.all()) == [(5, 50), (18, 180)] and x.invoice_value == 2230
    assert "already" in ok(api.post(at, {"rows": [{"key": "new1", "cells": cells}]}, format="json"))["typed"]["new1"]["problem"]


def test_try_says_what_would_be_filled_in_and_writes_nothing(make_reg, api):
    reg = make_reg()
    d = typed(api, reg, {"key": "new1", "cells": NEW}, **{"try": True})
    assert d["typed"]["new1"]["ok"] and d["typed"]["new1"]["cells"]["place_of_supply"] == "Karnataka" and not GstInwardDocument.objects.exists()
    d = typed(api, reg, {"key": "new1", "cells": {"doc_date": "35-04-2025"}}, **{"try": True})["typed"]["new1"]
    assert d["field"] == "doc_date" and d["problem"].startswith("Invoice Date")


# ---------------------------------------------------------------- C4: ITC Availability in the empty row as well

def test_c4_the_answer_is_given_with_the_purchase_and_goes_over_when_gstr2b_is_there(make_reg, api):
    reg = make_reg()
    d = shown(api, reg)
    assert {"availability", "remarks"} <= {c["name"] for c in d["columns"] if not c["read_only"]}
    d = typed(api, reg, {"key": "new1", "cells": {**NEW, "availability": "No", "remarks": " Own  use "}}, {"key": "new2", "cells": {**NEW, "doc_no": "T-2"}})
    of = {r["cells"]["doc_no"]: r for r in d["rows"]}
    assert (of["T-1"]["cells"]["availability"], of["T-1"]["cells"]["remarks"], of["T-2"]["cells"]["availability"]) == (NO, "Own use", "") and {"availability", "remarks"} <= set(of["T-2"]["can"])
    d = typed(api, reg, {"key": of["T-2"]["key"], "cells": {"availability": "Pending"}})  # chosen later, still before GSTR-2B
    assert {r["cells"]["doc_no"]: r["cells"]["availability"] for r in d["rows"]} == {"T-1": NO, "T-2": PENDING}
    doc(reg, S2B, 4, "T-2", day=GstInwardDocument.objects.get(doc_no="T-2").doc_date)
    recon, _ = worked(reg)
    assert {r.doc_no: (r.availability, r.remarks) for r in recon.rows.filter(origin="BOOKS")} == {"T-1": (NO, "Own use"), "T-2": (PENDING, "")}
    assert set(GstInwardDocument.objects.filter(source="BOOKS").values_list("availability", "remarks")) == {("", "")}  # from now on the row has it
    row = recon.rows.get(origin="BOOKS", doc_no="T-1")
    ok(api.patch(url(reg), {"changes": [{"row": row.pk, "column": "availability", "value": ""}]}, format="json"))
    recon, _ = worked(reg)
    assert recon.rows.get(origin="BOOKS", doc_no="T-1").availability == ""  # what was taken back does not come again


def test_c4_with_gstr2b_there_the_answer_is_on_the_row_at_once(make_reg, api):
    reg = make_reg()
    first, _ = both(reg, 4, "A-1")
    worked(reg)
    typed(api, reg, {"key": "new1", "cells": {**NEW, "doc_date": first.doc_date.isoformat(), "availability": "Yes"}})
    assert GstReconRow.objects.get(origin="BOOKS", doc_no="T-1").availability == YES
    bad = typed(api, reg, {"key": "new2", "cells": {**NEW, "doc_no": "T-3", "availability": "Maybe"}})["typed"]["new2"]
    assert not bad["ok"] and bad["field"] == "availability" and "not in the list" in bad["problem"] and not GstInwardDocument.objects.filter(doc_no="T-3").exists()
    row = GstReconRow.objects.get(origin="BOOKS", doc_no="T-1")
    assert "nothing to change" in typed(api, reg, {"key": str(row.pk), "cells": {"availability": NO}})["typed"][str(row.pk)]["problem"]  # that is an answer, with its own log


def test_c4_the_supply_type_of_a_note_can_be_chosen_before_gstr2b(make_reg, api):
    reg = make_reg()
    d = typed(api, reg, {"key": "new1", "cells": {**NEW, "doc_kind": "Debit Note"}}, table="P_NOTES")
    assert "supply_type" in d["rows"][0]["can"]
    typed(api, reg, {"key": d["rows"][0]["key"], "cells": {"supply_type": "Deemed Exports"}}, table="P_NOTES")
    assert GstInwardDocument.objects.get().supply_type == "DE"
