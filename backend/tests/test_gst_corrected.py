"""The corrected GST briefs of 27 December 2026, file by file: what they changed against the first ones."""
import io
from decimal import Decimal as D

import pytest
from openpyxl import load_workbook

from apps.gst import amend, entries, gstin, hsn_list, lists, registrations, rules, sums
from apps.gst.adapters import Job, gstn_json
from apps.gst.models import GstAdvance, GstOperatorSupply, GstRateParam
from gst_files import day, gstr1 as gstr1_file, sales_register, upload
from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, make_reg, number_for  # noqa: F401
from test_gst_stage1 import add, cells, filed, lines, opened  # noqa: F401
from test_gst_stage2 import assigned, change, excel, post, show, start, tabs
from test_gst_stage4 import chief, file_it, rates, with_amendments  # noqa: F401

pytestmark = pytest.mark.django_db


# ---------------------------------------------------------------- file 1 (Stage 0G)

def test_0_j_the_limit_and_the_rates_by_day(api):
    held = {d: api.get(f"/api/gst/tables?on={d}").data for d in ("2024-07-31", "2024-08-01", "2025-09-21", "2025-09-22")}
    assert (D(held["2024-07-31"]["b2cl_threshold"]), D(held["2024-08-01"]["b2cl_threshold"])) == (250000, 100000)
    before, after = ({k: {D(str(x)) for x in held[d][k]} for k in ("gst_rates", "limited_rates")} for d in ("2025-09-21", "2025-09-22"))
    assert 28 in before["gst_rates"] and 40 not in before["gst_rates"] and not before["limited_rates"]
    assert 40 in after["gst_rates"] and after["limited_rates"] == {12, 28}
    main = [D(x) for x in ("0", "0.25", "1.5", "3", "5", "18", "40")]
    assert not set(main) - after["gst_rates"] and not set(main) & after["limited_rates"]


def test_0_the_list_in_a_return_goes_by_the_day_of_the_invoice(api, make_reg):
    ret = registrations.open_return(make_reg(), "GSTR1", DAY(2025, 9, 1))
    rates = {r["value"]: r for r in api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data["lists"]["rates"]}
    assert str(rates["40"]["since"]) == "2025-09-22" and str(rates["28"]["few_since"]) == "2025-09-22" == str(rates["12"]["few_since"]) and "few_since" not in rates["18"]
    older = registrations.open_return(ret.registration, "GSTR1", DAY(2025, 8, 1))
    rates = {r["value"]: r for r in api.get(f"/api/gst/returns/{older.id}/schedules/B2B").data["lists"]["rates"]}
    assert "40" not in rates and "few_since" not in rates["28"]


@pytest.mark.parametrize("day, rate, said", [("2025-09-21", 28, ""), ("2025-09-22", 28, "only a few notified items"), ("2025-09-22", 12, "only a few notified items"), ("2025-09-22", 40, ""), ("2025-09-22", 18, "")])
def test_0_the_warning_goes_by_the_day_of_the_invoice(api, make_reg, day, rate, said):
    ret = registrations.open_return(make_reg(), "GSTR1", DAY(2025, 9, 1))
    done = add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date=day, gst_rate=rate, taxable_value=1000)["done"]
    told = [w for w in done["warnings"] if "notified items" in w or "not a rate" in w]
    assert (said in told[0]) if said else not told


def test_0_a_rate_that_was_not_there_yet_is_refused(api, make_reg):
    """A warning before Stage 7G (C5: a value outside the list is refused). 40% is in the list from 22-09-2025."""
    ret = registrations.open_return(make_reg(), "GSTR1", DAY(2025, 9, 1))
    said = add(api, ret, "B2B", expect=400, doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-09-21", gst_rate=40, taxable_value=1000)
    assert said["code"] == "not_in_list" and "40% is not a rate of GST on 21-09-2025" in said["detail"]


def test_0_an_old_invoice_amended_later_keeps_the_old_rates(make_reg):
    ret = registrations.open_return(make_reg(), "GSTR1", DAY(2025, 11, 1))
    row = {"doc_no": "A1", "counterparty_gstin": CUSTOMER, "doc_date": "2025-08-10", "original_no": "A1", "original_date": "2025-08-10", "lines": [{"gst_rate": "28", "taxable_value": "1000"}]}
    assert not [w for w in entries.save_row(ret, "B2B", row)[1] if "notified items" in w]


def test_0_every_figure_has_its_first_day_and_none_is_kept_by_year():
    names = {f.name for f in GstRateParam._meta.get_fields()}
    assert {"valid_from", "valid_to"} <= names and not {"financial_year", "fy"} & names
    assert (rules.value("gstr9_turnover_limit", DAY(2025, 4, 1)), rules.value("gstr9c_turnover_limit", DAY(2025, 4, 1))) == (20000000, 50000000)


def test_0_interest_leaves_out_the_lowest_ledger_balance():
    from apps.gst import setoff
    assert setoff.interest(D(10000) - D(4000), rules.value("interest_late_tax", DAY(2026, 2, 1)), 20, rules.value("days_in_year", DAY(2026, 2, 1), "INTEREST")) == D("59.18")


# ---------------------------------------------------------------- file 2 (Stage 1G): table 14, and HSN from a list

def operator_no(pan="AAKCS1234E", state="29") -> str:
    first = f"{state}{pan}1C"
    return first + gstin.check_character(first)


FLIP, RIDE = operator_no(), operator_no("AABCR4321F")
OCT, NOV = DAY(2025, 10, 1), DAY(2025, 11, 1)


def portal_file(ret) -> dict:
    rows = [entries.row_for_portal(r) for model in entries.tables_of(ret) for r in model.objects.filter(ret=ret)]
    return gstn_json.build(Job(ret.form, ret.period.portal_code, ret.registration.gstin), rows)


def test_1_sales_through_an_operator_are_a_table_of_their_own(api, make_reg):
    ret = opened(make_reg(), day=OCT)
    add(api, ret, "B2C", place_of_supply="29", gst_rate=18, taxable_value=5000)
    add(api, ret, "ECO", "ECOT", operator_gstin=FLIP, taxable_value=4000, cgst=360, sgst=360)
    held = add(api, ret, "ECO", "ECOP", operator_gstin=RIDE, taxable_value=700, cgst=0, sgst=0)
    assert [b["title"] for b in held["blocks"]] == ["Liable to collect tax u/s 52 (TCS)", "Liable to pay tax u/s 9(5)"] and [len(lines(held, i)) for i in (0, 1)] == [1, 1]
    # what came back can be more than what was sold
    back = add(api, ret, "ECO", "ECOT", operator_gstin=RIDE, taxable_value=-50, cgst=-4.5, sgst=-4.5)
    assert {r["operator_gstin"]: r["taxable_value"] for r in lines(back)} == {FLIP: "4000.00", RIDE: "-50.00"}
    # u/s 52 they are in B2C already; u/s 9(5) they are nowhere else, and the operator pays
    assert sums.outward([ret])["3.1(a)"]["value"] == 5000 and sums.turnover([ret]) == 5700 and sums.outward([ret])["3.1.1(ii)"]["value"] == 700
    form = next(f for f in api.get(f"/api/gst/registrations/{ret.registration_id}/screen?on=2025-10-31").data["forms"] if f["return"] == ret.id)
    rows = {r["key"]: r for r in form["schedules"]}
    assert rows["ECO"]["label"] == "Supplies through E-commerce operator" and D(form["total"]["value"]) == 5000, form["total"]
    sent = portal_file(ret)["supeco"]
    assert [(x["etin"], x["suppval"], x["cgst"]) for x in sorted(sent["clttx"], key=lambda x: -x["suppval"])] == [(FLIP, 4000, 360), (RIDE, -50, -4.5)] and [x["etin"] for x in sent["paytx"]] == [RIDE]


def test_1_what_is_refused_in_that_table(api, make_reg):
    ret = opened(make_reg(), day=OCT)
    bad = lambda **v: add(api, ret, "ECO", "ECOT", expect=400, **{"operator_gstin": FLIP, "taxable_value": 100, "cgst": 9, "sgst": 9, **v})["detail"]  # noqa: E731
    assert "client's own" in bad(operator_gstin=ret.registration.gstin) and "last character" in bad(operator_gstin=FLIP[:-1] + ("A" if FLIP[-1] != "A" else "B"))
    assert "missing" in bad(operator_gstin="") and "equal halves" in bad(sgst=8)
    add(api, ret, "ECO", "ECOT", operator_gstin=FLIP, taxable_value=100, cgst=9, sgst=9)
    assert bad()  # one line for each operator


def test_1_the_table_begins_with_january_2024(api, make_reg):
    reg = make_reg(since=DAY(2023, 4, 1))
    before, after = opened(reg, day=DAY(2023, 12, 1)), opened(reg, day=DAY(2024, 1, 1))
    assert api.get(f"/api/gst/returns/{after.id}/schedules/ECO").status_code == 200
    assert "no such table" in add(api, before, "ECO", "ECOT", expect=400, operator_gstin=FLIP, taxable_value=100, cgst=9, sgst=9)["detail"]
    keys = lambda on: {r["key"] for f in api.get(f"/api/gst/registrations/{reg.id}/screen?on={on}").data["forms"] if f["form"] == "GSTR1" for r in f["schedules"]}  # noqa: E731
    assert "ECO" in keys("2024-01-31") and "ECO" not in keys("2023-12-31")


def test_1_sales_the_operator_pays_for_reach_gstr3b(api, make_reg):
    reg = make_reg()
    sales, summary = opened(reg, day=OCT), opened(reg, "GSTR3B", day=OCT)
    add(api, sales, "B2C", place_of_supply="29", gst_rate=18, taxable_value=1000)
    add(api, sales, "ECO", "ECOP", operator_gstin=RIDE, taxable_value=700, cgst=0, sgst=0)
    filed(sales)
    r = api.post(f"/api/gst/returns/{summary.id}/options", {"autofill": True}, format="json")
    assert r.status_code == 200, r.data
    held = api.get(f"/api/gst/returns/{summary.id}/forms/OUT").data
    assert (cells(held, "3.1(a)")["value"]["value"], cells(held, "3.1.1(ii)")["value"]["value"]) == ("1000.00", "700.00")


def test_1_that_table_comes_from_a_file_and_goes_out_to_excel(api, make_reg):
    reg = make_reg()
    raw = gstr1_file(reg.gstin, "102025", supeco={"clttx": [{"etin": FLIP, "suppval": 4000, "igst": 0, "cgst": 360, "sgst": 360, "cess": 0}], "paytx": [{"etin": RIDE, "suppval": 700, "igst": 0, "cgst": 0, "sgst": 0, "cess": 0}]})
    imp = start(api, reg, "GSTR1_JSON", [upload("r1.json", raw)], on="2025-10-31")
    assert tabs(show(api, imp)) == {"ECOT": 1, "ECOP": 1}, show(api, imp)
    post(api, imp, "commit")
    assert {(r.operator_kind, r.operator_gstin, r.taxable_value) for r in GstOperatorSupply.objects.all()} == {("TCS", FLIP, 4000), ("PAYS", RIDE, 700)}
    book = excel(api, reg, on="2025-10-31")
    assert {"ECO TCS", "ECO 9(5)"} <= set(load_workbook(io.BytesIO(book)).sheetnames)
    imp = start(api, reg, "GST_EXCEL", [upload("all.xlsx", book)], on="2025-10-31")
    going = show(api, imp)["going"]
    assert (going["new"], going["same"], going["differs"], going["fix"]) == (0, 2, 0, 0), going


def test_1_hsn_is_chosen_from_the_list_of_the_network(api, make_reg):
    by_number = api.get("/api/gst/hsn?q=8471").data["rows"]
    assert by_number[0]["value"] == "8471" and all(r["value"].startswith("8471") for r in by_number) and "data processing" in by_number[0]["label"].lower()
    found = api.get("/api/gst/hsn?q=furniture+wood").data["rows"]
    of = lambda code: f"{hsn_list.codes()[code]} {hsn_list.codes().get(code[:4], '')}".lower()  # noqa: E731
    assert found and all("furniture" in of(r["value"]) and "wood" in of(r["value"]) for r in found) and len(api.get("/api/gst/hsn?q=").data["rows"]) <= 50
    assert all(r["is_service"] for r in api.get("/api/gst/hsn?q=legal&kind=services").data["rows"]) and not any(r["is_service"] for r in api.get("/api/gst/hsn?q=99&kind=goods").data["rows"])
    ret = opened(make_reg(), day=OCT)
    said = lambda code: [w for w in add(api, ret, "HSN", hsn_code=code, uqc="NOS", quantity=1, gst_rate=18, taxable_value=100)["done"]["warnings"] if "not in the list" in w]  # noqa: E731
    assert not said("847130") and said("847199")
    assert Api().get("/api/gst/hsn?q=8471").status_code == 401


# ---------------------------------------------------------------- file 5 (Stage 4G): amended advances, amended table 14

def test_4_an_advance_is_amended_whole(api, make_reg, chief):
    reg = make_reg()
    first = opened(reg, day=OCT)
    add(api, first, "ADV", "ADVR", place_of_supply="29", gst_rate=18, taxable_value=1000)
    add(api, first, "ADV", "ADVR", place_of_supply="29", gst_rate=5, taxable_value=200)
    file_it(api, chief, first, DAY(2025, 11, 10))
    ret = opened(reg, day=NOV)
    with_amendments(api, ret)
    period = api.get(f"/api/gst/returns/{ret.id}/schedules/ADV").data["lists"]["periods"][0]["value"]
    done = add(api, ret, "ADV", "ADVR", original_period=period, original_state="29", place_of_supply="29", gst_rate=18, taxable_value=1500)["done"]
    row = GstAdvance.objects.get(pk=done["row_id"])
    assert rates(row) == {"18": 1500, "5": 200} and row.amends.ret_id == first.id  # the other rate came with it
    assert sums.outward([ret])["3.1(a)"]["value"] == 500  # the difference
    sent = portal_file(ret)["ata"][0]
    assert sent["omon"] == "102025" and {x["rt"]: x["ad_amt"] for x in sent["itms"]} == {18: 1500, 5: 200} and "at" not in portal_file(ret)
    assert amend.check(ret) == []
    row.lines.filter(gst_rate=5).delete()
    [error] = amend.check(ret)
    assert error["code"] == "amendment_incomplete" and "5%" in error["text"]


def test_4_sales_through_an_operator_are_amended(api, make_reg, chief):
    reg = make_reg()
    first = opened(reg, day=OCT)
    add(api, first, "ECO", "ECOT", operator_gstin=FLIP, taxable_value=4000, cgst=360, sgst=360)
    file_it(api, chief, first, DAY(2025, 11, 10))
    ret = opened(reg, day=NOV)
    with_amendments(api, ret)
    found = api.get(f"/api/gst/returns/{ret.id}/originals?table=ECO").data["rows"]
    assert [f["can"] for f in found] == [True] and FLIP in found[0]["name"], found
    made = api.post(f"/api/gst/returns/{ret.id}/amend", {"table": "ECO", "original": found[0]["original"]}, format="json")
    assert made.status_code == 201, made.data
    row = GstOperatorSupply.objects.get(ret=ret)
    assert (row.original_operator, row.original_from, row.taxable_value) == (FLIP, OCT, 4000)
    r = api.patch(f"/api/gst/returns/{ret.id}/schedules/ECO/{row.id}/1", {"grid": "ECOT", "values": {"taxable_value": 3500, "cgst": 315, "sgst": 315}}, format="json")
    assert r.status_code in (200, 201), r.data
    sent = portal_file(ret)["supecoa"]["clttxa"][0]
    assert (sent["oetin"], sent["omon"], sent["suppval"]) == (FLIP, "102025", 3500)
    assert sums.through_operators(ret)["TCS"]["value"] == -500  # the difference
    file_it(api, chief, ret, DAY(2025, 12, 10))
    third = opened(reg, day=DAY(2025, 12, 1))
    with_amendments(api, third)
    again = api.get(f"/api/gst/returns/{third.id}/originals?table=ECO").data["rows"]
    assert ["may not take a second amendment" in f["why"] for f in again] == [True], again  # as with B2C (others): said, not refused


# ---------------------------------------------------------------- file 3 (Stage 2G): the same register, July and August 2024

@pytest.mark.parametrize("month, table", [(7, "B2C"), (8, "B2CL")])
def test_2_the_same_register_goes_by_the_limit_of_its_month(api, make_reg, month, table):
    on = f"2024-{month:02}-31"
    rows = [[day(9, month, 2024), "A. Kumar", "Sales", "K/1", None, 177000, 150000, None, None, None, 27000, None, None]]
    imp = start(api, make_reg(), files=[upload("s.xlsx", sales_register(rows))], on=on)
    assigned(api, imp)
    post(api, imp, "usual")
    assert tabs(change(api, imp, {"key": "R6:18", "column": "place_of_supply", "value": "27"})) == {table: 1}


def test_2_the_rates_to_choose_from_are_those_of_the_month(api, make_reg):
    from apps.gst.intake import mapping
    assert "40" not in mapping.rates(DAY(2025, 8, 1), DAY(2025, 8, 31)) and {"28", "40", "1.5"} <= set(mapping.rates(DAY(2025, 9, 1), DAY(2025, 9, 30)))
    old = [[day(9, 8, 2025), "Infosys Ltd", "Sales", "K/1", CUSTOMER, 1180, 1000, None, 90, 90, None, None, None]]
    columns = show(api, start(api, make_reg(), files=[upload("s.xlsx", sales_register(old))], on="2025-08-31"))["columns"]
    assert "NA" in columns["rates"] and "40" not in columns["rates"], columns["rates"]


# ---------------------------------------------------------------- file 4 (Stage 3G): what was done with a document in the IMS has a place

def test_3_a_row_can_carry_what_was_done_with_it_before_gstr2b():
    from apps.gst.models import GstReconRow
    names = {f.name: f for f in GstReconRow._meta.get_fields()}
    assert {c for c, _ in names["upstream_action"].choices} == {"ACCEPT", "REJECT", "PENDING"} and "upstream_action_on" in names


# ---------------------------------------------------------------- file 6 (Stage 5G): the annual returns of 2025-26

def test_5_the_annual_returns_of_2025_26_are_due_in_december_2026(make_reg, client_meera):
    reg = make_reg()
    of = lambda form: next((d for d in registrations.dues(reg, DAY(2025, 4, 1), DAY(2026, 3, 31)) if d.form == form), None)  # noqa: E731
    due = of("GSTR9")
    assert due and due.due_date == DAY(2026, 12, 31), due
    assert (rules.value("gstr9_turnover_limit", DAY(2026, 3, 31)), rules.value("gstr9c_turnover_limit", DAY(2026, 3, 31))) == (20000000, 50000000)


# ---------------------------------------------------------------- file 7 (Stage 6G), part A: a database that has the figures already

def test_6_a3_the_migration_adds_what_was_missing_and_says_it(capsys):
    import importlib

    from django.apps import apps
    from apps.gst.seed_data import PARAMS
    step = importlib.import_module("apps.gst.migrations.0009_rates_in_force")
    fields = ("parameter", "option", "valid_from", "valid_to", "value", "unit", "description", "law_reference")
    whole = set(GstRateParam.objects.values_list(*fields))
    GstRateParam.objects.filter(parameter__in=["gst_rate_limited", "operator_table"]).delete()
    before = set(GstRateParam.objects.values_list(*fields))
    step.add(apps, None)
    assert set(GstRateParam.objects.values_list(*fields)) == whole and before < whole  # the same rows as a new database gets, none changed
    said = capsys.readouterr().out
    assert said.count("from 22-09-2025") == 2 and "operator_table: 1 number, from 01-01-2024" in said
    step.add(apps, None)
    assert "added" not in capsys.readouterr().out and GstRateParam.objects.count() == len(PARAMS)


def test_6_a1_a2_the_corrected_figures():
    limit = lambda *d: rules.value("b2cl_threshold", DAY(*d))  # noqa: E731
    assert (limit(2024, 7, 31), limit(2024, 8, 1), limit(2025, 4, 1), limit(2026, 12, 27)) == (250000, 100000, 100000, 100000)
    main = {D(x) for x in ("0", "0.25", "1.5", "3", "5", "18", "40")}
    assert main <= set(lists.rates(DAY(2025, 9, 22))) and D(40) not in lists.rates(DAY(2025, 9, 21))


def test_1_sales_with_an_operator_but_nothing_in_table_14_is_said(api, make_reg):
    ret = opened(make_reg(), day=OCT)
    told = lambda: [i for i in api.get(f"/api/gst/registrations/{ret.registration_id}/screen?on=2025-10-31").data["issues"] if i["schedule"] == "ECO"]  # noqa: E731
    add(api, ret, "B2C", place_of_supply="29", gst_rate=18, taxable_value=100)
    assert not told()
    add(api, ret, "B2C", "B2CE", ecom_gstin=FLIP, place_of_supply="29", gst_rate=18, taxable_value=4000)
    assert len(told()) == 1
    add(api, ret, "ECO", "ECOT", operator_gstin=FLIP, taxable_value=4000, cgst=360, sgst=360)
    assert not told()
