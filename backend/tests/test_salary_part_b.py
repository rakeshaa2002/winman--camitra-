"""Part B of the firm's instructions of 24-12-2026: the salary screen. The name of a test starts with the number of the
instruction. Every expected amount is worked out by hand in a comment."""
import datetime as dt
from decimal import Decimal

import pytest

from apps.computation import schedule_registry
from apps.computation import services as cs
from apps.computation.models import ComputationRow, ScheduleData
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client, Firm
from apps.filing.models import ItrInfo
from apps.imports import staging
from apps.imports.parser import PERQUISITES
from apps.salary.models import SalaryRowName
from conftest import employer_block, run
from test_salary_fix import errors, put, salary
from test_stage2 import SPECIMEN, api, stage, surroundings, tick  # noqa: F401 (fixtures)
from tests.pdf_maker import make_pdf

D = Decimal
HRA = {"kind": "hra", "received": "100000", "rent_paid": "120000", "city": "other"}  # least of 1,00,000; 40% of 6,00,000; 1,20,000 - 60,000 = 60,000


def working(comp, row) -> dict:
    """The outputs of the form as the screen gets them."""
    return cs.schedule_payload(comp, row)["outputs"]


def money(x) -> Decimal:
    return D(str(x or 0))


def saved(row) -> dict:
    return ScheduleData.objects.get(row=row).data


# ---------------------------------------------------------------- B1. columns, totals, foot

@pytest.mark.parametrize("regime,exempt", [("old", 60000), ("new", 0)])
def test_b1_every_row_has_its_columns_and_the_foot_equals_the_working(make_comp, regime, exempt):
    comp = make_comp(regime)
    row = salary(comp, 600000, allowances=[HRA, {"kind": "family", "received": "20000"}], s17_3=[{"kind": "keyman", "amount": "30000"}],
                 s17_2=[{"kind": "education", "value": "50000", "recovered": "10000"}])
    out = working(comp, row)
    hra, family = out["items"]["allowances"]
    assert [money(hra[k]) for k in ("received", "exempt", "taxable")] == [100000, exempt, 100000 - exempt] and "10(13A)" in hra["section"]
    assert [money(family[k]) for k in ("received", "exempt", "taxable")] == [20000, 0, 20000]
    foot = {k: {c: money(v) for c, v in r.items()} for k, r in out["foot"].items()}
    assert foot["allowances"] == {"received": 120000, "exempt": exempt, "taxable": 120000 - exempt}
    carried = [foot[k]["amount"] for k in ("carried_salary", "carried_allowances", "carried_profit", "carried_perqs")]
    assert carried == [600000, 120000 - exempt, 30000, 40000]  # 50,000 less 10,000 recovered
    assert sum(carried) == foot["taxable"]["amount"] == 790000 - exempt
    assert money(out["lines"][-1]["amount"]) == foot["taxable"]["amount"] == money(out["total"])


# ---------------------------------------------------------------- B2. a typed exemption

def test_b2_a_typed_exemption_needs_a_reason_and_is_in_the_change_log(make_comp, api):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[HRA])
    with pytest.raises(BusinessRuleError, match="say why"):
        salary(comp, 600000, allowances=[{**HRA, "exempt_over": "45000"}])
    with pytest.raises(BusinessRuleError, match="minus"):
        salary(comp, 600000, allowances=[{**HRA, "exempt_over": "-1", "exempt_reason": "x"}])
    salary(comp, 600000, allowances=[{**HRA, "exempt_over": "45000", "exempt_reason": "Rent receipts for nine months only"}])
    out = working(comp, row)
    [hra] = out["items"]["allowances"]
    assert (money(hra["exempt"]), money(hra["taxable"]), money(hra["computed"])) == (45000, 55000, 60000)
    assert "typed by hand" in hra["note"] and "Rent receipts for nine months only" in hra["note"]
    assert money(out["total"]) == 655000
    said = str(api.get(f"/api/computations/{comp.id}/changes").data)
    assert "45,000" in said or "45000" in said
    assert "Rent receipts for nine months only" in said and AuditLog.objects.filter(new_value__icontains="Rent receipts").exists()
    assert any(i["code"] == "OVR001" for i in cs.recalculate(comp)["issues"])


def test_b2_nil_is_a_figure_and_an_emptied_box_is_the_servers_again(make_comp):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[{**HRA, "exempt_over": "0", "exempt_reason": "No rent receipts"}])
    assert money(working(comp, row)["total"]) == 700000
    salary(comp, 600000, allowances=[{**HRA, "exempt_over": None, "exempt_reason": ""}])
    out = working(comp, row)
    assert money(out["total"]) == 640000 and "computed" not in out["items"]["allowances"][0]


def test_b2_a_typed_exemption_is_not_more_than_the_receipt_and_holds_for_its_own_regime(make_comp):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[{**HRA, "exempt_over": "150000", "exempt_reason": "as advised"}])
    assert money(working(comp, row)["items"]["allowances"][0]["exempt"]) == 100000
    assert saved(row)["allowances"][0]["exempt_regime"] == "old"
    comp.filing_regime = "new"
    comp.save()
    cs.recalculate(comp)
    out = working(comp, row)["items"]["allowances"][0]
    assert money(out["exempt"]) == 0 and "other regime" in out["note"]


# ---------------------------------------------------------------- B3. perquisites

def test_b3_perquisites_value_recovered_net_then_the_exempt_ones(make_comp):
    comp = make_comp("old")
    row = salary(comp, 600000, s17_2=[{"kind": "education", "value": "69000", "recovered": "45000"}], exempt_perqs=[{"kind": "other", "under_section": "10(10CC)", "description": "Tax borne by the employer", "amount": "4000"}])
    out = working(comp, row)
    assert [money(out["items"]["s17_2"][0][k]) for k in ("value", "recovered", "net")] == [69000, 45000, 24000]
    assert money(out["foot"]["taxable_perqs"]["amount"]) == 20000 and money(out["total"]) == 620000


# ---------------------------------------------------------------- B4. HRA

def block_text(item) -> str:
    return " | ".join(f"{ln['label']} {ln['note']}" for ln in item["block"])


@pytest.mark.parametrize("facts,exempt", [
    ({}, 60000),                                                     # rent above 10% of salary: 1,20,000 - 60,000
    ({"rent_paid": "400000"}, 100000),                               # the allowance itself: 1,00,000 against 2,40,000 and 3,40,000
    ({"received": "500000", "rent_paid": "400000"}, 240000),         # 40% of 6,00,000
    ({"received": "500000", "rent_paid": "400000", "city": "metro"}, 300000),  # 50% of 6,00,000
])
def test_b4_the_working_says_which_of_the_three_was_used(make_comp, facts, exempt):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[{**HRA, **facts}])
    [hra] = working(comp, row)["items"]["allowances"]
    assert money(hra["exempt"]) == exempt and "used:" in block_text(hra)


def test_b4_only_the_four_metros_get_half_and_no_amount_shows_no_working(make_comp):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[{"kind": "hra"}])
    [hra] = working(comp, row)["items"]["allowances"]
    assert not hra.get("block")
    text = str(cs.schedule_payload(comp, row)["schema"])
    assert all(city in text for city in ("Delhi", "Mumbai", "Kolkata", "Chennai"))


def test_b4_month_wise_is_a_switch(make_comp):
    comp = make_comp("old")
    # rent of 10,000 for six months, salary 50,000 a month, HRA 10,000 a month: 10,000 - 5,000 = 5,000 a month -> 30,000
    months = [{"basic": "50000", "hra_received": "10000", "rent_paid": "10000" if m < 6 else "0", "city": "other"} for m in range(12)]
    names = {f["name"] for s in schedule_registry.get("calc_hra_months").schema()["sections"] if "grid" in s for f in s["grid"]["columns"]}
    months = [{(k if k in names else next(n for n in names if "sal" in n)): v for k, v in m.items()} for m in months]
    on = {"kind": "hra", "month_wise": True, "detail": {"months": months}}
    row = salary(comp, 600000, allowances=[on])
    [hra] = working(comp, row)["items"]["allowances"]
    assert (money(hra["received"]), money(hra["exempt"])) == (120000, 30000)
    salary(comp, 600000, allowances=[{**on, "month_wise": False, "received": "100000", "rent_paid": "120000", "city": "other"}])
    assert money(working(comp, row)["items"]["allowances"][0]["exempt"]) == 60000 and any(D(m["rent_paid"]) for m in saved(row)["allowances"][0]["detail"]["months"])  # the table is kept
    # a table filled before there was a switch goes on counting
    old = ScheduleData.objects.get(row=row)
    old.data["allowances"][0].pop("month_wise")
    old.save()
    cs.recalculate(comp)
    assert money(working(comp, row)["items"]["allowances"][0]["exempt"]) == 30000


def test_b4_landlord_name_and_pan_above_one_lakh_of_rent(make_comp):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[HRA])
    found = errors(comp)
    assert "SAL017" in found and "SAL007" in found
    salary(comp, 600000, allowances=[{**HRA, "landlord_name": "Ramesh Gowda", "landlord_pan": "ABCPG1234K"}])
    assert not {"SAL017", "SAL007"} & set(errors(comp))
    salary(comp, 600000, allowances=[{**HRA, "rent_paid": "100000"}])  # not above the limit
    assert not {"SAL017", "SAL007"} & set(errors(comp)) and row.id


# ---------------------------------------------------------------- B5. the employer

def test_b5_the_address_of_the_employer_has_city_state_and_pin(make_comp):
    comp = make_comp("old")
    block = employer_block(comp)
    cs.save_schedule(comp, block, {"name": "Acme Ltd", "address": "12 Main Road", "city": "Mysuru", "state": "15", "pin": "570 001", "employer_category": "psu"})
    block.refresh_from_db()
    assert [block.meta[k] for k in ("address", "city", "state", "pin", "employer_category")] == ["12 Main Road", "Mysuru", "15", "570001", "psu"]
    with pytest.raises(BusinessRuleError, match="PIN"):
        cs.save_schedule(comp, block, {"name": "Acme Ltd", "pin": "5700"})


@pytest.mark.parametrize("category,allowed", [("government", 5000), ("state", 5000), ("psu", 0), ("other", 0)])
def test_b5_the_nature_of_employment_decides_the_entertainment_allowance(make_comp, category, allowed):
    comp = make_comp("old")
    block = employer_block(comp)
    cs.save_schedule(comp, block, {"name": "X", "employer_category": category})
    salary(comp, 600000, block, allowances=[{"kind": "entertainment", "received": "12000"}])
    assert run(comp).total("salaries") == 612000 - 50000 - allowed  # u/s 16(ii): the least of 5,000, a fifth of the salary and 12,000


def test_b5_standard_deduction_is_given_once(make_comp):
    comp = make_comp("new")
    salary(comp, 600000)
    salary(comp, 500000, employer_block(comp, 2))
    assert run(comp).total("salaries") == 1100000 - 75000


# ---------------------------------------------------------------- B6. add to list

def test_b6_a_name_of_the_firm_is_offered_everywhere_and_is_fully_taxable(make_comp, api):
    comp = make_comp("old")
    row = salary(comp, 600000)
    r = api.post(f"/api/computations/{comp.id}/salary-names", {"name": "  City   compensatory allowance ", "group": "17(1)"}, format="json")
    assert r.status_code == 201 and r.data["slot"] == "salary_detail.s17_1" and r.data["option"]["own"] == "City compensatory allowance"
    offered = lambda c, rw: [o["label"] for s in cs.schedule_payload(c, rw)["schema"]["sections"] if s.get("picker", {}).get("name") == "s17_1" for o in s["picker"]["options"]]
    assert "City compensatory allowance" in offered(comp, row)
    salary(comp, 600000, s17_1=[{"kind": "own", "own_name": "City compensatory allowance", "amount": "24000"}, {"kind": "own", "own_name": "Shift pay", "amount": "6000"}])
    out = working(comp, row)
    assert money(out["total"]) == 630000 and any("City compensatory allowance" in ln["label"] for ln in out["lines"])
    other = Firm.objects.create(name="Another firm")
    client = Client.objects.create(firm=other, name="X", pan="ABCPX1234K", date_of_birth=dt.date(1990, 1, 1), residential_status="resident")
    theirs = cs.create_computation(other, client, "2026-27", "old")
    assert "City compensatory allowance" not in offered(theirs, salary(theirs, 100000))


@pytest.mark.parametrize("body,said", [
    ({"name": "", "group": "17(1)"}, "Type the name"), ({"name": "Shift pay", "group": ""}, "Choose the group"),
    ({"name": "bonus", "group": "17(1)"}, "on the list already"), ({"name": "x" * 81, "group": "17(1)"}, "within 80"),
])
def test_b6_what_cannot_be_added(make_comp, api, body, said):
    r = api.post(f"/api/computations/{make_comp().id}/salary-names", body, format="json")
    assert r.status_code == 400 and said in str(r.data) and not SalaryRowName.objects.exists()


def test_b6_the_same_name_is_not_added_twice_and_a_row_needs_its_name(make_comp, api):
    comp = make_comp()
    url = f"/api/computations/{comp.id}/salary-names"
    assert api.post(url, {"name": "Shift pay", "group": "17(1)"}, format="json").status_code == 201
    r = api.post(url, {"name": "shift PAY", "group": "17(3)"}, format="json")
    assert r.status_code == 400 and "added earlier, under 17(1)" in str(r.data)
    with pytest.raises(BusinessRuleError, match="no name"):
        salary(comp, 100000, s17_1=[{"kind": "own", "amount": "5"}])


# ---------------------------------------------------------------- B7. Form 16 with its Form 12BA

LINES_12BA = ["Form No. 12BA", "Statement showing particulars of perquisites, other fringe benefits or amenities and profits in lieu of salary",
              "1 Accommodation 40000.00 10000.00 30000.00", "2 Cars / Other automotive 21600.00 0.00 21600.00", "10 Gifts, vouchers, etc. 0.00 0.00 0.00"]
CERTIFICATE = ["FORM NO. 16", "PAN of the Employee ABCPM4821K", "Assessment Year 2026-27", "PART B", "(a) Salary as per provisions contained in section 17(1) 800000.00",
               "(b) Value of perquisites under section 17(2) (as per Form No. 12BA, wherever applicable) 51600.00"]


def of(imp, key):
    return next(x for x in imp.items.all() if x.key == key)


def test_b7_form_12ba_is_read_and_shown_for_confirmation(firm, client_meera, make_comp):
    comp = make_comp()
    i = stage(firm, make_pdf([*CERTIFICATE, *LINES_12BA]))
    assert [D(of(i, k).value) for k in ("p12_accommodation_value", "p12_accommodation_recovered", "p12_cars_value")] == [40000, 10000, 21600]
    assert not any(x.key.startswith("p12_gifts") for x in i.items.all()) and i.status == "parsed"
    assert D(of(i, "s17_1").value) == 800000 and D(of(i, "s17_2").value) == 51600  # the 12BA is not taken for Part B
    assert not ComputationRow.objects.filter(computation=comp, sheet_node__key="sal_detail").exists() and run(comp).total("salaries") == 0  # nothing is saved before the import is confirmed
    assert len(PERQUISITES) == 20 == len({k for k, _, _ in PERQUISITES})


def test_b7_on_itr2_the_certificate_fills_the_break_up(firm, preparer, make_comp):
    comp = make_comp("old")
    ItrInfo.objects.create(computation=comp, answers={"director": True})
    staging.commit(tick(stage(firm, make_pdf([*CERTIFICATE, *LINES_12BA]))), preparer)
    row = ComputationRow.objects.get(computation=comp, sheet_node__key="sal_detail")
    out = working(comp, row)
    assert money(out["foot"]["carried_perqs"]["amount"]) == 51600 and money(out["total"]) == 851600
    assert "Rs 8,00,000 moved" in errors(comp)["SAL016"]["message"]  # section 17(1) is one total on the certificate; the perquisites are split
    assert run(comp).total("salaries") == 851600 - 50000


def test_b7_on_itr1_the_form16_table_is_filled_as_before(firm, preparer, make_comp):
    comp = make_comp("new")
    staging.commit(tick(stage(firm, SPECIMEN)), preparer)
    assert ComputationRow.objects.filter(computation=comp, sheet_node__key="sal_form16").exists()
    assert not ComputationRow.objects.filter(computation=comp, sheet_node__key="sal_detail").exists()
