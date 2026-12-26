"""Part C of the firm's instructions of 24-12-2026: the full lists of the salary form. The name of a test starts with the
number of the instruction. Every expected amount is worked out by hand in a comment."""
import re
from decimal import Decimal

import pytest

from apps.computation import services as cs
from apps.computation.models import ScheduleData
from apps.computation.picker_catalogue import SLOTS
from apps.core.exceptions import BusinessRuleError
from apps.salary.schedules import BY_PLACE
from apps.computation.forms import form_of
from conftest import employer_block, on_itr1, run
from test_salary_fix import errors, put, salary
from test_salary_part_b import HRA, money, saved, working
from test_stage2 import api  # noqa: F401 (fixture)

D = Decimal

C1 = """Advance Salary; Any other Remuneration treated as salary for HRA; Arrears of Salary; Bonus; Commission; Commutation of Pension;
Deemed income - Rule 11 of Part A of Fourth Schedule; Deemed income - Rule 6 of Part A of Fourth Schedule; Employer's contribution to NPS; Fees; Gratuity;
Leave encashment at the time of retirement; Leave encashment during employment; Pension; Salary earned abroad"""
C2 = """House Rent Allowance; Academic and research allowance; Border, remote or disturbed area allowance; Children allowance - Hostel - 1 child;
Children allowance - Hostel - 2 children; Children education allowance - 1 child; Children education allowance - 2 children;
Compensatory field area / modified field area allowance; Conveyance allowance; Counter-insurgency allowance; Daily allowance on Tour / Transfer;
Dearness allowance not forming part of Salary; Duty allowance in Transport business; Entertainment allowance; Family allowance; Fixed medical allowance;
Foreign allowance to Government employee posted abroad; Helper allowance; High altitude allowance, armed forces; Highly active field area allowance;
Hilly area compensatory allowance; Island duty allowance; Judges' allowances, Supreme Court / High Court; Leave travel allowance; Other allowance;
Transport allowance; Travelling allowance on tour or transfer; Tribal area allowance; Underground allowance; Uniform allowance"""
C3 = """Compensation on termination or change of terms; Keyman insurance policy proceeds; Other profits in lieu of salary; Payment before joining or after leaving;
Payment from unrecognised provident fund; PF withdrawn before 5 years; Retrenchment compensation; VRS receipts"""
C4 = """Accommodation, rent-free or concessional; Asset bought from employer; Asset of employer used; Club, credit card, travel and holiday; Domestic servants;
Education facility; Employer contribution to approved superannuation above Rs 1,50,000; Employer funds above Rs 7,50,000; Employer's transport, free or concessional;
ESOP or sweat equity; ESOP tax deferred earlier, payable this year; Food and vouchers; Gas, electricity and water; Gifts; Growth on employer funds above Rs 7,50,000;
Leave Travel Concession; Life insurance or annuity premium paid by employer; Loan, interest-free or concessional; Medical treatment; Motor car;
Obligation of employee paid by employer; Other perquisite"""
C5 = """Government employee posted abroad - 10(7); Leave travel concession exempt u/s 10(5); Other exempt perquisite;
Tax on non-monetary perquisites paid by the employer - 10(10CC)"""
LISTS = {"s17_1": C1, "allowances": C2, "s17_3": C3, "s17_2": C4, "exempt_perqs": C5}
OLD_ONLY = {"hra", "lta", "academic", "helper", "uniform", "children_1", "children_2", "hostel_1", "hostel_2", "transport_duty", "border", "hilly", "field", "altitude",
            "counter_insurgency", "active_field", "island", "tribal", "underground"}


def under(comp, regime):
    """The same return under the other regime."""
    comp.filing_regime = regime
    comp.save()
    return comp


def names(text) -> list[str]:
    return [" ".join(x.split()) for x in text.split(";")]


def lists(comp, block=None) -> dict:
    row = cs.insert_row(comp, "sal_detail", (block or employer_block(comp)).id)
    return {s["picker"]["name"]: s["picker"] for s in cs.schedule_payload(comp, row)["schema"]["sections"] if "picker" in s}


def one(comp, kind, received=100000, block=None, **more) -> dict:
    """What the form says of one allowance."""
    row = salary(comp, 600000, block, allowances=[{"kind": kind, "received": str(received), **more}])
    return working(comp, row)["items"]["allowances"][0]


# ---------------------------------------------------------------- the lists

@pytest.mark.parametrize("regime", ["old", "new"])
def test_c_the_lists_are_complete_in_both_regimes_and_say_what_is_not_exempt(make_comp, regime):
    found = lists(make_comp(regime))
    for name, text in LISTS.items():
        assert [o["label"] for o in found[name]["options"] if o["offered"]] == names(text), name
    assert {o["key"] for o in found["allowances"]["options"] if o["note"]} == (OLD_ONLY if regime == "new" else set())
    assert {o["note"] for o in found["allowances"]["options"]} == ({"", "Not exempt in the new regime"} if regime == "new" else {""})
    assert {o["key"] for o in found["exempt_perqs"]["options"] if o["note"]} == ({"ltc"} if regime == "new" else set())
    assert found["s17_1"]["fixed"] == ["basic", "da"] and found["allowances"]["seed"] == ["hra"]
    assert {"special"} == set(found["allowances"]["repeats"]) and "other" in found["s17_2"]["repeats"]


@pytest.mark.parametrize("regime", ["old", "new"])
def test_c_every_row_is_saved_and_comes_back_and_the_foot_equals_the_working(make_comp, regime):
    comp = make_comp(regime)
    block = employer_block(comp)
    picked = {}
    for name, p in lists(comp, block).items():
        for o in p["options"]:
            if o["key"] in ("lta", "own"):  # leave travel: as an allowance or as a perquisite, never both
                continue
            item = {**p["kinds"][o["key"]]["blank"], "kind": o["key"]}
            for f in p["kinds"][o["key"]]["fields"]:
                if f["type"] == "amount":
                    if f.get("in_detail"):
                        item["detail"] = {**item["detail"], f["name"]: "1000"}
                    elif f["name"] not in ("recovered",):
                        item[f["name"]] = "1000"
                elif f["type"] == "text" and f["name"] in ("under_section", "description"):
                    item[f["name"]] = "As stated"
                elif f["name"] == "place":
                    item["place"] = f["options"][1][0]
            picked.setdefault(name, []).append(item)
    row = salary(comp, 600000, block, **picked)
    kept, out = saved(row), working(comp, row)
    for name, rows in picked.items():
        assert {i["kind"] for i in rows} <= {i["kind"] for i in kept[name]}, name
    foot = {k: money(r["amount"]) for k, r in out["foot"].items() if "amount" in r}
    assert foot["carried_salary"] + foot["carried_allowances"] + foot["carried_profit"] + foot["carried_perqs"] == foot["taxable"] == money(out["total"])


# ---------------------------------------------------------------- C1

def test_c1_arrears_and_bonus_of_a_saved_return_move_to_salary_income_with_the_same_figures(make_comp):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[HRA])
    before = run(comp).total("total_salary")
    old = saved(row)
    old["allowances"] += [{"kind": "arrears", "received": "90000", "exempt_over": None, "exempt_reason": "", "exempt_regime": ""}, {"kind": "bonus", "received": "20000"},
                          {"kind": "transport", "received": "50000", "months": "12", "employee": "transport_business"}]
    ScheduleData.objects.filter(row=row).update(data=old)
    data = cs.schedule_payload(comp, row)["data"]
    assert [(i["kind"], money(i["amount"])) for i in data["s17_1"] if i["kind"] in ("arrears", "bonus")] == [("arrears", 90000), ("bonus", 20000)]
    assert [i["kind"] for i in data["allowances"]] == ["hra", "transport_duty"]
    assert run(comp).total("total_salary") - before == 90000 + 20000 + 15000  # 70% of 50,000 = 35,000 is exempt, 15,000 is not
    assert [i["kind"] for i in cs.schedule_payload(comp, row)["data"]["s17_1"]].count("arrears") == 1


@pytest.mark.parametrize("turnover,exempt", [("yes", 50000), ("no", 60000), ("", 60000)])
def test_c1_commission_counts_for_hra_only_when_it_is_a_fixed_part_of_turnover(make_comp, turnover, exempt):
    # rent 1,20,000 less 10% of 6,00,000 = 60,000; with the commission of 1,00,000 less 10% of 7,00,000 = 50,000
    comp = make_comp("old")
    out = working(comp, salary(comp, 600000, s17_1=[{"kind": "commission", "amount": "100000", "turnover": turnover}], allowances=[HRA]))
    assert money(out["items"]["allowances"][0]["exempt"]) == exempt
    assert ("say whether" in out["items"]["s17_1"][-1]["note"]) == (turnover == "")


def test_c1_salary_earned_abroad_asks_for_the_relief_and_needs_itr_2(make_comp):
    comp = make_comp("new")
    row = salary(comp, 600000, s17_1=[{"kind": "abroad", "amount": "200000", "country": "Singapore", "tax_abroad": "15000"}])
    assert money(working(comp, row)["total"]) == 800000
    issues = {i["code"]: i for i in cs.recalculate(comp)["issues"]}
    assert "15,000" in issues["SAL018"]["message"]
    form, why = form_of(comp)
    assert form == "ITR-2" and "2,00,000 earned abroad" in why  # chosen by itself, with the reason
    on_itr1(comp)
    assert "2,00,000" in errors(comp)["ITR021"]["message"]
    put(comp, "relief_90_91", {"countries": [{"country": "Singapore", "income": "200000", "tax": "15000"}]})
    assert "SAL018" not in {i["code"] for i in cs.recalculate(comp)["issues"] if not i["resolved"]}


# ---------------------------------------------------------------- C2

MONTHLY = [("children_1", 100), ("children_2", 200), ("hostel_1", 300), ("hostel_2", 600), ("counter_insurgency", 3900), ("active_field", 4200), ("island", 3250),
           ("tribal", 200), ("underground", 800)]
PLACES = {("hilly", "1"): 800, ("hilly", "2"): 7000, ("hilly", "3"): 300, ("border", "1"): 1300, ("border", "2"): 1100, ("border", "3"): 1050, ("border", "4"): 750,
          ("border", "5"): 300, ("border", "6"): 200, ("field", "field"): 2600, ("field", "modified"): 1000, ("altitude", "low"): 1060, ("altitude", "high"): 1600}


@pytest.mark.parametrize("kind,limit", MONTHLY)
def test_c2_a_monthly_limit(make_comp, kind, limit):
    comp = make_comp("old")
    assert money(one(comp, kind)["exempt"]) == limit * 12
    got = one(under(comp, "new"), kind)
    assert money(got["exempt"]) == 0 and money(got["taxable"]) == 100000 and "Not exempt in the new regime" in got["note"]


def test_c2_the_limit_is_for_the_months_worked_and_never_above_the_receipt(make_comp):
    comp = make_comp("old")
    assert money(one(comp, "underground", months="5")["exempt"]) == 4000  # 800 x 5
    assert money(one(comp, "underground", received=3000, months="5")["exempt"]) == 3000


@pytest.mark.parametrize("kind,place", list(PLACES))
def test_c2_the_place_decides_the_limit(make_comp, kind, place):
    got = one(make_comp("old"), kind, place=place)
    assert money(got["exempt"]) == PLACES[kind, place] * 12


def test_c2_every_place_is_tested_shows_its_limit_and_has_to_be_chosen(make_comp):
    assert set(PLACES) == {(k, p) for k, places in BY_PLACE.items() for p in places}
    comp = make_comp("old")
    kinds = lists(comp)["allowances"]["kinds"]
    for (kind, place), limit in PLACES.items():
        said = dict(next(f for f in kinds[kind]["fields"] if f["name"] == "place")["options"])[place]
        assert re.sub(r"[^\d]", "", said.rsplit("Rs ", 1)[1]) == str(limit), said
    got = one(comp, "hilly")
    assert money(got["exempt"]) == 0 and "choose the place" in got["note"]


def test_c2_border_allowance_is_not_exempt_beside_a_field_area_allowance(make_comp):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[{"kind": "border", "received": "20000", "place": "1"}, {"kind": "field", "received": "40000", "place": "field"}])
    border, field = working(comp, row)["items"]["allowances"]
    assert money(border["exempt"]) == 0 and "field area" in border["note"] and money(field["exempt"]) == 31200  # 2,600 x 12


def test_c2_duty_allowance_is_exempt_up_to_70_percent_and_10000_a_month(make_comp):
    comp = make_comp("old")
    assert money(one(comp, "transport_duty", received=100000)["exempt"]) == 70000
    assert money(one(comp, "transport_duty", received=300000)["exempt"]) == 120000
    assert money(one(under(comp, "new"), "transport_duty", received=100000)["exempt"]) == 0


@pytest.mark.parametrize("regime", ["old", "new"])
def test_c2_transport_allowance_is_exempt_only_for_a_disabled_employee(make_comp, regime):
    comp = make_comp(regime)
    assert money(one(comp, "transport", received=50000)["exempt"]) == 0
    assert money(one(comp, "transport", received=50000, employee="disabled")["exempt"]) == 38400  # 3,200 x 12


@pytest.mark.parametrize("regime", ["old", "new"])
def test_c2_foreign_allowance_is_exempt_for_government_staff_only(make_comp, regime):
    comp = make_comp(regime)
    block = employer_block(comp)
    assert money(one(comp, "foreign", block=block)["exempt"]) == 0
    block.meta = {**(block.meta or {}), "employer_category": "government"}
    block.save()
    comp.refresh_from_db()
    row = put(comp, "sal_detail", {"allowances_on": True, "allowances": [{"kind": "foreign", "received": "100000"}]}, block)
    assert money(working(comp, row)["items"]["allowances"][0]["exempt"]) == 100000


@pytest.mark.parametrize("kind", ["conveyance", "daily", "tour"])
def test_c2_duty_expenses_are_exempt_in_both_regimes_up_to_what_was_spent(make_comp, kind):
    comp = make_comp("old")
    for regime in ("old", "new"):
        assert money(one(under(comp, regime), kind, spent="30000")["exempt"]) == 30000


@pytest.mark.parametrize("kind", ["academic", "helper", "uniform"])
def test_c2_these_are_exempt_in_the_old_regime_only(make_comp, kind):
    comp = make_comp("old")
    assert money(one(comp, kind, spent="30000")["exempt"]) == 30000 and money(one(under(comp, "new"), kind, spent="30000")["exempt"]) == 0


def test_c2_judges_allowances_stay_taxable_until_the_ca_confirms(make_comp):
    got = one(make_comp("old"), "judges")
    assert money(got["taxable"]) == 100000 and "CA confirms" in got["note"]


def test_c2_leave_travel_is_an_allowance_or_a_perquisite_never_both(make_comp):
    comp = make_comp("old")
    with pytest.raises(BusinessRuleError, match="Leave travel is entered both"):
        salary(comp, 600000, allowances=[{"kind": "lta", "detail": {"received": "40000", "cost": "40000"}}], s17_2=[{"kind": "ltc", "value": "40000"}])


# ---------------------------------------------------------------- C3, C4, C5, C7

def test_c3_profits_in_lieu_are_taxable_but_for_vrs_and_retrenchment(make_comp):
    comp = make_comp("old")
    row = salary(comp, 600000, s17_3=[{"kind": k, "amount": "10000"} for k in ("compensation", "keyman", "other", "pre_post", "unrecognised_pf", "early_pf", "retrenchment", "vrs")])
    out = working(comp, row)
    assert money(out["foot"]["s17_3"]["exempt"]) == 20000 and money(out["foot"]["s17_3"]["taxable"]) == 60000
    assert "taxable part" in out["items"]["s17_3"][5]["note"]


def test_c4_every_plain_perquisite_is_its_value_less_what_was_recovered(make_comp):
    comp = make_comp("new")
    kinds = ("asset_bought", "asset_used", "club", "servants", "education", "transport", "esop_deferred", "food", "utilities", "gifts", "ltc", "insurance", "medical", "obligation", "other")
    out = working(comp, salary(comp, 600000, s17_2=[{"kind": k, "value": "5000", "recovered": "1000"} for k in kinds]))
    assert [money(i["net"]) for i in out["items"]["s17_2"]] == [4000] * len(kinds) and money(out["total"]) == 660000
    assert "taxed in full" in out["items"]["s17_2"][kinds.index("medical")]["note"]


def test_c5_leave_travel_concession(make_comp):
    parts = {"s17_2": [{"kind": "ltc", "value": "69000", "recovered": "45000"}, {"kind": "gifts", "value": "10000"}]}
    comp = make_comp("old")
    out = working(comp, salary(comp, 600000, **parts, exempt_perqs=[{"kind": "ltc", "amount": "24000"}]))
    assert money(out["foot"]["taxable_perqs"]["amount"]) == 10000 and money(out["total"]) == 610000  # 69,000 - 45,000 - 24,000 = 0, and the gifts
    out = working(comp, salary(comp, 600000, **parts, exempt_perqs=[{"kind": "ltc", "amount": "30000"}]))
    assert money(out["items"]["exempt_perqs"][0]["amount"]) == 24000  # not more than the concession itself
    under(comp, "new")
    out = working(comp, salary(comp, 600000, **parts, exempt_perqs=[{"kind": "ltc", "amount": "24000"}]))
    assert money(out["total"]) == 634000 and out["items"]["exempt_perqs"][0]["note"] == "Not exempt in the new regime"


def test_c5_another_exempt_perquisite_needs_its_section_and_reason(make_comp):
    comp = make_comp("new")
    perk = {"s17_2": [{"kind": "other", "description": "Laptop", "value": "30000"}]}
    for short in ({}, {"under_section": "17(2)"}, {"description": "Used for work"}):
        with pytest.raises(BusinessRuleError, match="section and the reason"):
            salary(comp, 600000, **perk, exempt_perqs=[{"kind": "other", "amount": "30000", **short}])
    out = working(comp, salary(comp, 600000, **perk, exempt_perqs=[{"kind": "other", "amount": "30000", "under_section": "17(2)", "description": "Used for work"}]))
    assert money(out["total"]) == 600000


def test_c6_the_lists_of_the_form_16():
    assert [lbl for _, lbl, _ in sorted(SLOTS["form16.salary"][1], key=lambda o: o[1])] == [
        "Allowances u/s 17(1)", "Profit in lieu of salary u/s 17(3)", "Salary u/s 17(1)", "Value of perquisites u/s 17(2)"]


@pytest.mark.parametrize("regime,basic,standard", [("new", 600000, 75000), ("old", 600000, 50000), ("new", 40000, 40000), ("old", 40000, 40000)])
def test_c7_standard_deduction_is_never_above_the_salary(make_comp, regime, basic, standard):
    comp = make_comp(regime)
    salary(comp, basic)
    assert run(comp).total("std_deduction") == standard


# ---------------------------------------------------------------- Winman's examples that need only the lists

@pytest.mark.parametrize("regime,total", [("old", 648400), ("new", 712000)])
def test_c_winman_example_a(make_comp, regime, total):
    # HRA 1,00,000 - 60,000; hostel 12,000 - 300 x 12 = 8,400; 6,00,000 + 40,000 + 8,400
    comp = make_comp(regime)
    assert money(working(comp, salary(comp, 600000, allowances=[HRA, {"kind": "hostel_1", "received": "12000"}]))["total"]) == total


# ---------------------------------------------------------------- the change list

def test_c_the_change_list_shows_the_percentage_and_not_its_code(make_comp, api):  # noqa: F811
    comp = make_comp("old")
    salary(comp, 600000, allowances=[HRA])
    salary(comp, 600000, allowances=[{**HRA, "city": "metro", "landlord_pan": "AAAPL1234C"}])
    said = str(api.get(f"/api/computations/{comp.id}/changes").data)
    assert "Other city (40%)" in said and "{p:" not in said and "{t:" not in said
