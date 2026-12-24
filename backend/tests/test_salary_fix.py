"""Part A of the firm's instructions of 24-12-2026: figures that were wrong, and the errors that stand in their place now.
The name of a test starts with the number of the instruction. Every expected amount is worked out by hand in a comment."""
import importlib
from decimal import Decimal

import pytest
from django.apps import apps as real_apps
from django.core.management.base import CommandError

from apps.computation import schedule_registry
from apps.computation import services as cs
from apps.computation.models import ComputationRow, ScheduleData, SheetNode
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.taxrules.models import HeadRule, SectionRef, TaxYear, TaxYearParam
from conftest import add_pension, day_is, employer_block, run
from test_stage3 import api, approve, salaried  # noqa: F401 (api is a fixture)
from test_status_axis import walk

D = Decimal
FILED = {"form_10e_filed": True, "form_10e_date": "2026-07-20", "form_10e_ack": "123456789012345"}


def put(comp, key, data, block=None):
    """Fills in the form of a row; a plain figure is typed on the sheet."""
    if not isinstance(data, dict) and not SheetNode.objects.get(ay="2026-27", key=key).is_insertable:
        return cs.apply_changes(comp, [{"node_key": key, "value": str(data)}])[0]
    row = ComputationRow.objects.filter(computation=comp, sheet_node__key=key, parent_row=block).first()
    if row is None:
        try:
            row = cs.insert_row(comp, key, block.id if block else None)
        except BusinessRuleError:  # a row that always stands on the sheet
            row = cs.get_schedule_row(comp, None, key, block.id if block else None)
    if isinstance(data, dict):
        cs.save_schedule(comp, row, data)
    else:
        cs.apply_changes(comp, [{"row_id": row.id, "value": str(data)}])
    return row


def salary(comp, basic, block=None, **blocks):
    """The detailed schedule of an employer: Basic, and whatever else is given by block."""
    block = block or employer_block(comp)
    first = [{"kind": "basic", "amount": str(basic)}, *blocks.pop("s17_1", [])]
    on = {f"{b}_on": True for b in blocks if b in ("allowances", "s17_2", "s17_3")}
    return put(comp, "sal_detail", {"s17_1": first, **on, **blocks}, block)


def errors(comp) -> dict:
    """{code: issue} of everything that holds the return back now."""
    return {i["code"]: i for i in cs.recalculate(comp)["issues"] if i["severity"] == "error" and not i["resolved"]}


def button(issue, label) -> dict:
    return next(a for a in issue["actions"] if a["label"].startswith(label))


def press(api, comp, action):
    return api.post(f"/api/computations/{comp.id}/fix", {"fix": action["fix"], "args": action["args"]}, format="json")


# ---------------------------------------------------------------- the figures the firm expects

def test_the_expected_figures_of_part_a(make_comp):
    """Calculation only, errors ignored: normal income 4,18,300 and a 112A gain of 1,75,000, new regime, resident, below 60."""
    comp = make_comp("new")
    add_pension(comp, 493300)  # less the standard deduction of 75,000
    put(comp, "ltcg_112a", 175000)
    r = run(comp)
    assert r.total("total_income") == 418300 + 175000
    got = {k: abs(r.total(k)) for k in ("tax_normal", "rebate_87a", "tax_112a", "cess", "tax_on_total_income")}
    assert got == {"tax_normal": 915, "rebate_87a": 915, "tax_112a": 6250, "cess": 250, "tax_on_total_income": 6500}


# ---------------------------------------------------------------- A1. relief u/s 89

def with_arrears(comp, arrears=300000):
    return salary(comp, 1200000, allowances=[{"kind": "arrears", "received": str(arrears)}])


TWO_YEARS = [{"ay": "2025-26", "regime": "old", "income": "800000", "arrears": "100000"}, {"ay": "2024-25", "regime": "new", "income": "900000", "arrears": "200000"}]


def test_a1_relief_is_worked_out_from_both_years(make_comp):
    """This year: 14,25,000 with the arrears is 93,750 + cess = 97,500; 11,25,000 without them is nil (rebate 87A): 97,500 more.
    A.Y. 2025-26, old regime: 8,00,000 is 72,500 + cess = 75,400; 9,00,000 is 96,200: 20,800 more.
    A.Y. 2024-25, new regime: 9,00,000 is 45,000 + cess = 46,800; 11,00,000 is 78,000: 31,200 more.
    Relief 97,500 - 20,800 - 31,200 = 45,500."""
    comp = make_comp("new")
    with_arrears(comp)
    row = put(comp, "relief_89_arrears", {"years": TWO_YEARS, **FILED})
    r = run(comp)
    assert r.total("total_income") == 1425000 and r.total("tax_on_total_income") == 97500
    assert r.total("relief_89_arrears") == 45500 and r.total("net_tax_liability") == 52000
    lines = {x["label"]: D(x["amount"]) for x in cs.schedule_payload(comp, row)["outputs"]["lines"]}
    assert lines["This year's tax with the arrears"] == 97500 and lines["This year's tax without them"] == 0 and lines["Extra tax in the earlier years"] == 52000
    assert not [c for c in errors(comp) if c.startswith("REL")]


def test_a1_a_typed_tax_gives_no_relief(make_comp, api):
    """The case that started it: 60,000 typed as the tax including the arrears, nothing else."""
    comp = make_comp("new")
    with_arrears(comp, 10000)
    row = put(comp, "relief_89_arrears", {"tax_with": "60000"})
    assert run(comp).total("relief_89_arrears") == 0
    found = errors(comp)
    assert "Enter the years the arrears belong to" in found["REL002"]["message"] and "Form 10E" in found["REL004"]["message"]
    fields = [f["name"] for s in cs.schedule_payload(comp, row)["schema"]["sections"] if not s.get("legacy") for f in [*s.get("fields", []), *s.get("table", {}).get("columns", [])]]
    assert fields == ["ay", "regime", "income", "arrears", "form_10e_filed", "form_10e_date", "form_10e_ack"]  # no box for a tax
    assert press(api, comp, button(found["REL002"], "Remove the claim")).status_code == 200
    assert not [c for c in errors(comp) if c.startswith("REL")]


def test_a1_the_form_opens_with_the_working_of_today(make_comp):
    """Not with the one kept when it was saved: the salary has changed since then, or the rules have."""
    comp = make_comp("new")
    detail, row = salary(comp, 1200000), put(comp, "relief_89_arrears", {"tax_with": "60000", "years": TWO_YEARS, **FILED})
    opened = lambda r=row: cs.schedule_payload(comp, r)["outputs"]
    assert D(opened()["total"]) == 0
    with_arrears(comp)  # only the salary is saved; the relief is that of the first test
    assert D(opened()["total"]) == run(comp).total("relief_89_arrears") == 45500
    # as an earlier version left them: the typed tax as the relief, and a salary without its columns
    ScheduleData.objects.filter(row=row).update(outputs={"total": "60000", "lines": [{"label": "Relief u/s 89", "amount": "60000", "kind": "total", "note": ""}]})
    ScheduleData.objects.filter(row=detail).update(outputs={"total": "1500000"})
    assert D(opened()["total"]) == 45500 and D(opened()["lines"][-1]["amount"]) == 45500
    form = opened(detail)
    assert D(form["foot"]["s17_1"]["taxable"]) == 1200000 and D(form["foot"]["allowances"]["taxable"]) == 300000 and D(form["items"]["s17_1"][0]["taxable"]) == 1200000


def test_every_form_opens(make_comp):
    """Every form of the sheet, before anything is written in it, and the working that comes with the first key pressed."""
    for regime in ("new", "old"):
        comp, seen = make_comp(regime), set()
        for _ in range(2):  # a house brings rows of its own
            for i in [i for i in walk(cs.recalculate(comp)["tree"]) if i["type"] == "picker"]:
                for o in i["options"]:
                    if (o["has_schedule"] or o["node_type"] == "repeat_slot") and not o["unavailable"] and (o["key"], i["block_row_id"]) not in seen:
                        seen.add((o["key"], i["block_row_id"]))
                        cs.insert_row(comp, o["key"], i["block_row_id"])
        opened = set()
        for i in walk(cs.recalculate(comp)["tree"]):
            if i["type"] in ("header", "picker") or not schedule_registry.has(i.get("schedule_code") or ""):
                continue
            row = cs.get_schedule_row(comp, i["row_id"], i["key"], i["block_row_id"])
            form = cs.schedule_payload(comp, row)
            assert not D(form["outputs"].get("total") or 0), i["key"]
            total = D(cs.preview_schedule(comp, row, form["data"]).get("total") or 0)
            assert total == (75000 if i["key"] in ("d_80dd", "d_80u") else 0), i["key"]  # the two fixed amounts of Chapter VI-A
            opened.add(form["schedule_code"])
        assert len(opened) > 25, opened
        assert run(comp).total("gti") == 0
        comp.delete()


def test_a1_without_the_arrears_in_salary_the_relief_is_nil(make_comp):
    comp = make_comp("new")
    salary(comp, 1500000)
    put(comp, "relief_89_arrears", {"years": TWO_YEARS, **FILED})
    issue = errors(comp)["REL001"]
    assert run(comp).total("relief_89_arrears") == 0 and "no arrears" in issue["message"]
    add = button(issue, "Add the row to the salary of")
    assert add["add"]["kind"] == "arrears" and add["open"]["node_key"] == "sal_detail"


def test_a1_the_years_have_to_add_up_to_the_arrears(make_comp):
    comp = make_comp("new")
    with_arrears(comp, 290000)
    put(comp, "relief_89_arrears", {"years": TWO_YEARS, **FILED})
    issue = errors(comp)["REL003"]
    assert "Rs 3,00,000" in issue["message"] and "Rs 2,90,000" in issue["message"] and run(comp).total("relief_89_arrears") == 0


def test_a1_a_year_without_rates_blocks_the_claim(make_comp):
    comp = make_comp("new")
    with_arrears(comp)
    put(comp, "relief_89_arrears", {"years": [{**TWO_YEARS[0], "ay": "2018-19"}, TWO_YEARS[1]], **FILED})
    assert "A.Y. 2018-19: Rates for this year are not loaded" in errors(comp)["REL005"]["message"] and run(comp).total("relief_89_arrears") == 0
    put(comp, "relief_89_arrears", {"years": [{**TWO_YEARS[0], "ay": "2020-21", "regime": "new"}, TWO_YEARS[1]], **FILED})
    assert "the new regime did not exist in that year" in errors(comp)["REL005"]["message"]


def test_a1_twelve_years_once_their_rates_are_loaded(make_comp):
    """The rates of six older years are copied from A.Y. 2020-21, for this test only."""
    for y in range(2014, 2020):
        for model in (TaxYear, TaxYearParam, HeadRule, SectionRef):
            for row in model.objects.filter(ay="2020-21"):
                row.pk, row.ay, row._state.adding = None, f"{y}-{(y + 1) % 100:02d}", True
                row.save()
    comp = make_comp("new")
    with_arrears(comp, 120000)
    years = [{"ay": f"{y}-{(y + 1) % 100:02d}", "regime": "old", "income": "300000", "arrears": "10000"} for y in range(2014, 2026)]
    put(comp, "relief_89_arrears", {"years": years, **FILED})
    # this year: 12,45,000 is 60,000 + 15% of 45,000 = 66,750, marginal relief 87A brings it to 45,000, + cess = 46,800; 11,25,000 is nil. Earlier years: nil up to 5,00,000 (87A)
    assert not [c for c in errors(comp) if c.startswith("REL")] and run(comp).total("relief_89_arrears") == 46800


def test_a1_the_relief_is_never_negative(make_comp):
    """5,00,000 this year is nil with or without the arrears (87A); in A.Y. 2025-26 they cost tax. No relief, and no error."""
    comp = make_comp("new")
    salary(comp, 500000, allowances=[{"kind": "arrears", "received": "100000"}])
    put(comp, "relief_89_arrears", {"years": [{"ay": "2025-26", "regime": "old", "income": "800000", "arrears": "100000"}], **FILED})
    assert run(comp).total("relief_89_arrears") == 0 and not [c for c in errors(comp) if c.startswith("REL")]


@pytest.mark.parametrize("missing, said", [({"form_10e_filed": False}, "not ticked as filed"), ({"form_10e_ack": ""}, "acknowledgement number is not entered"), ({"form_10e_date": None}, "its date is not entered")])
def test_a1_form_10e_is_asked_for(make_comp, missing, said):
    comp = make_comp("new")
    with_arrears(comp)
    put(comp, "relief_89_arrears", {"years": TWO_YEARS, **FILED, **missing})
    assert said in errors(comp)["REL004"]["message"]


def test_a1_arrears_of_family_pension_count_too(make_comp):
    """Pension of 6,00,000 this year, 1,00,000 of it arrears."""
    comp = make_comp("new")
    salary(comp, 1200000)
    put(comp, "os_family_pension", {"gross": "600000", "arrears": "100000"})
    put(comp, "relief_89_arrears", {"years": [{"ay": "2025-26", "regime": "new", "income": "300000", "arrears": "100000"}], **FILED})
    # with: 11,25,000 + 6,00,000 - 25,000 = 17,00,000: 1,20,000 + 20% of 1,00,000 = 1,40,000 + cess = 1,45,600
    # without: 16,00,000: 1,20,000 + cess = 1,24,800. A.Y. 2025-26: 4,00,000 is nil (87A). Relief 20,800
    assert not [c for c in errors(comp) if c.startswith("REL")] and run(comp).total("relief_89_arrears") == 20800


def last_three(income):
    return [{"ay": ay, "regime": "old", "income": str(income)} for ay in ("2025-26", "2024-25", "2023-24")]


@pytest.mark.parametrize("service, received, years, relief", [("16", 540000, 3, "3626.32"), ("10", 450000, 2, "126.32")])
def test_a1_gratuity_by_the_average_rate(make_comp, service, received, years, relief):
    """Exempt 26,000 x 15/26 x years of service; taxable 3,00,000 in both cases. This year 97,500 on 14,25,000 = 6.8421%: 20,526.32.
    16 years of service: three years at 5,00,000 + 1,00,000 = 32,500 + cess = 33,800, 5.6333%: 16,900. Relief 3,626.32.
    10 years of service: two years at 5,00,000 + 1,50,000 = 42,500 + cess = 44,200, 6.8%: 20,400. Relief 126.32."""
    comp = make_comp("new")
    salary(comp, 1200000, s17_1=[{"kind": "gratuity", "detail": {"received": str(received), "covered": True, "last_drawn": "26000", "years": service}}])
    put(comp, "relief_89_gratuity", {"years": last_three(500000)[:years], **FILED})
    r = run(comp)
    assert r.total("total_income") == 1425000 and abs(r.total("relief_89_gratuity") - D(relief)) < D("0.01")
    assert not [c for c in errors(comp) if c.startswith("REL")]
    put(comp, "relief_89_gratuity", {"years": last_three(500000)[:1], **FILED})
    assert "2025-26" in errors(comp)["REL002"]["message"] and run(comp).total("relief_89_gratuity") == 0


def test_a1_gratuity_needs_its_row_and_five_years_of_service(make_comp):
    comp = make_comp("new")
    salary(comp, 1200000)
    put(comp, "relief_89_gratuity", {"years": last_three(500000), **FILED})
    assert "no taxable gratuity" in errors(comp)["REL001"]["message"]
    salary(comp, 1200000, s17_1=[{"kind": "gratuity", "detail": {"received": "360000", "covered": True, "last_drawn": "26000", "years": "4"}}])
    assert "under 5 years" in errors(comp)["REL008"]["message"] and run(comp).total("relief_89_gratuity") == 0


def test_a1_commuted_pension_by_the_average_rate(make_comp):
    """4,50,000 for the whole pension, a third exempt with gratuity: 3,00,000 taxable, and the three years as above: 3,626.32."""
    comp = make_comp("new")
    salary(comp, 1200000, s17_1=[{"kind": "commutation", "detail": {"received": "450000", "pct": "100", "gratuity": "yes"}}])
    put(comp, "relief_89_commutation", {"years": last_three(500000), **FILED})
    r = run(comp)
    assert r.total("total_income") == 1425000 and abs(r.total("relief_89_commutation") - D("3626.32")) < D("0.01")


def test_a1_compensation_waits_for_the_rule_of_the_ca(make_comp):
    comp = make_comp("new")
    salary(comp, 1200000, s17_3=[{"kind": "compensation", "amount": "300000"}])
    put(comp, "relief_89_compensation", {"years": last_three(500000), **FILED})
    assert "to be confirmed by the CA" in errors(comp)["REL007"]["message"] and run(comp).total("relief_89_compensation") == 0


def test_a1_not_beside_the_exemption_for_voluntary_retirement(make_comp):
    comp = make_comp("new")
    salary(comp, 1200000, s17_3=[{"kind": "vrs", "amount": "700000"}])
    put(comp, "relief_89_compensation", {"years": last_three(500000), **FILED})
    assert "10(10C) of Rs 5,00,000" in errors(comp)["REL006"]["message"] and run(comp).total("relief_89_compensation") == 0


# ---------------------------------------------------------------- A2. s.80JJAA

def test_a2_thirty_percent_and_only_against_business_income(make_comp):
    comp = make_comp("new")
    add_pension(comp, 900000)
    row = put(comp, "d_80jjaa", {"items": [{"year": "1", "form": "", "amount": "5000"}]})
    found = errors(comp)
    assert run(comp).total("d_80jjaa") == 0 and "no" in found["JJA001"]["message"] and "Form 10DA" in found["JJA002"]["message"]
    comp.itr_form = "ITR-3"
    comp.save()
    put(comp, "biz_profit", 400000)
    assert run(comp).total("d_80jjaa") == 1500 and "JJA001" not in errors(comp) and "JJA002" in errors(comp)
    cs.save_schedule(comp, row, {"items": [{"year": "1", "form": "10DA-1", "amount": "5000"}, {"year": "3", "form": "10DA-1", "amount": "20000"}]})
    assert run(comp).total("d_80jjaa") == 7500 and not {"JJA001", "JJA002"} & set(errors(comp))


# ---------------------------------------------------------------- A3. s.80CCD(2)

def nps(amount):
    return [{"kind": "nps_employer", "amount": str(amount)}]


def test_a3_the_deduction_reads_the_salary_of_each_employer(make_comp):
    """Old regime. State Government: 14% of 5,00,000 = 70,000 of 80,000. Company: 10% of 6,00,000 = 60,000 of 70,000.
    New regime: 14% for both, so 70,000 and the whole 70,000."""
    comp = make_comp("old")
    first, second = employer_block(comp), cs.add_block(comp, "employer")
    cs.save_schedule(comp, first, {"name": "State Treasury", "employer_category": "government"})
    cs.save_schedule(comp, second, {"name": "Infosys Ltd", "employer_category": "other"})
    salary(comp, 500000, first, s17_1=nps(80000))
    salary(comp, 600000, second, s17_1=nps(70000))
    row = cs.insert_row(comp, "d_80ccd2")
    assert run(comp).total("d_80ccd2") == 130000
    assert run(comp, regime="new").total("d_80ccd2") == 140000
    lines = [(x["label"], D(x["amount"])) for x in cs.schedule_payload(comp, row)["outputs"]["lines"]]
    assert lines == [("State Treasury", 70000), ("Infosys Ltd", 60000), ("Deduction u/s 80CCD(2)", 130000)]
    under = [(i["label"], D(i["value"])) for i in walk(cs.recalculate(comp)["tree"]) if i["type"] == "working" and "in salary" in i["label"]]
    assert under == [("State Treasury: 80,000 in salary. Cap 14% of Basic + DA (5,00,000)", 70000), ("Infosys Ltd: 70,000 in salary. Cap 10% of Basic + DA (6,00,000)", 60000)]


def test_a3_nothing_is_deducted_until_the_contribution_is_in_salary(make_comp, api):
    comp = make_comp("new")
    detail = salary(comp, 500000)
    row = cs.insert_row(comp, "d_80ccd2")
    row.value = D(60000)  # as an earlier version kept it
    row.save()
    issue = errors(comp)["NPS001"]
    assert run(comp).total("d_80ccd2") == 0 and "Rs 60,000 typed in the deduction is not used" in issue["message"]
    add = button(issue, "Add the row to the salary of")
    assert add["open"]["row_id"] == detail.id and add["add"] == {"block": "s17_1", "kind": "nps_employer", "values": {"amount": "60000.00"}}
    with pytest.raises(BusinessRuleError):  # no separate amount
        cs.apply_changes(comp, [{"row_id": row.id, "value": "60000"}])
    salary(comp, 500000, s17_1=nps(60000))
    assert run(comp).total("d_80ccd2") == 60000 and run(comp).total("total_salary") == 560000 and "NPS001" not in errors(comp)


def test_a3_the_same_deduction_twice_is_said(make_comp, api):
    comp = make_comp("new")
    salary(comp, 500000, s17_1=nps(60000))
    first = cs.insert_row(comp, "d_80ccd2")
    for n in (2, 3):  # rows of an earlier version; the list offers it once
        ComputationRow.objects.create(computation=comp, sheet_node=first.sheet_node, instance_no=n, position=first.position + n, value=D(10000))
    issue = errors(comp)["DUP001"]
    assert run(comp).total("d_80ccd2") == 60000 and "3 times" in issue["message"]
    assert press(api, comp, button(issue, "Delete the extra rows")).status_code == 200
    assert ComputationRow.objects.filter(computation=comp, sheet_node__key="d_80ccd2").get() == first and "DUP001" not in errors(comp)


# ---------------------------------------------------------------- A4. one way of entering for one employer

def entered_twice(comp):
    detail = salary(comp, 180000)
    monthly = put(comp, "sal_monthly", {"months": [{"basic": "10000"}] * 6 + [{}] * 6}, employer_block(comp))
    return detail, monthly


def test_a4_salary_in_two_places_is_an_error(make_comp, api):
    comp = make_comp("new")
    detail, monthly = entered_twice(comp)
    issue = errors(comp)["SAL014"]
    assert issue["message"].startswith("Salary is entered in two places for this employer") and "Rs 1,80,000" in issue["message"] and "Rs 60,000" in issue["message"]
    r = press(api, comp, button(issue, "Keep this one: Salaries, allowances and perquisites"))
    assert r.status_code == 200 and not ComputationRow.objects.filter(pk=monthly.id).exists()
    assert run(comp).total("total_salary") == 180000 and "SAL014" not in errors(comp)
    assert AuditLog.objects.filter(model="computation.ComputationRow", record_id=str(monthly.id), action="delete").exists()


def test_a4_different_months_are_two_salaries(make_comp, api):
    comp = make_comp("new")
    detail, monthly = entered_twice(comp)  # the table has April to September
    asked = button(errors(comp)["SAL014"], "These are different months")["months"]
    assert [(x["label"], x["months"], x["fixed"]) for x in asked["routes"]] == [("Salaries, allowances and perquisites", [], False), ("Salary as per monthly table", [0, 1, 2, 3, 4, 5], True)]
    answer = lambda months: press(api, comp, {"fix": "different_months", "args": {"block_row_id": asked["block_row_id"], "months": {str(detail.id): months}}})
    assert "September" in answer([5, 6, 7]).data["detail"] or "Sep" in answer([5, 6, 7]).data["detail"]  # a month cannot stand in both
    assert answer([]).status_code == 400 and "SAL014" in errors(comp)
    assert answer([6, 7, 8, 9, 10, 11]).status_code == 200
    assert "SAL014" not in errors(comp) and run(comp).total("total_salary") == 240000
    said = [i["note"] for i in walk(cs.recalculate(comp)["tree"]) if i.get("row_id") == detail.id]
    assert said == ["for Oct to Mar"]


def test_a4_income_u_s_89a_stands_beside_any_of_them(make_comp):
    comp = make_comp("new")
    salary(comp, 180000)
    put(comp, "sal_89a", {"country": "US", "taxable": "40000"}, employer_block(comp))
    assert "SAL014" not in errors(comp) and run(comp).total("total_salary") == 220000


# ---------------------------------------------------------------- A5. Form 16 totals on ITR-2

def test_a5_form_16_totals_are_moved_on_itr_2(make_comp, api):
    comp = make_comp("new")
    block = employer_block(comp)
    form16 = put(comp, "sal_form16", {"s17_1": "1200000", "s17_2": "50000", "s17_3": "20000", "nps_employer": "60000", "tds": "40000"}, block)
    before = run(comp).total("total_salary")
    assert "SAL015" not in errors(comp)
    comp.itr_form = "ITR-2"
    comp.save()
    issue = errors(comp)["SAL015"]
    assert issue["message"] == "ITR-2 and ITR-3 need the salary break-up. Move these figures to Salaries, allowances and perquisites."
    assert press(api, comp, button(issue, "Move the figures")).status_code == 200
    after = run(comp)
    assert after.total("total_salary") == before and after.total("tds_tcs") == 40000 and "SAL015" not in errors(comp)
    assert "not split into its parts yet" in errors(comp)["SAL016"]["message"]
    data = ScheduleData.objects.get(row__computation=comp, row__sheet_node__key="sal_detail").data
    assert {i["kind"]: D(i["amount"]) for i in data["s17_1"] if D(i.get("amount") or 0)} == {"nps_employer": 60000, "unsplit": 1140000}


def test_a5_an_empty_form_16_row_is_hidden_on_itr_2(make_comp):
    comp = make_comp("new")
    salary(comp, 500000, cs.add_block(comp, "employer"))  # the first employer keeps its blank Form 16 row
    shown = lambda: [i["row_id"] for i in walk(cs.recalculate(comp)["tree"]) if i["key"] == "sal_form16" and i.get("row_id")]
    comp.itr_form = "ITR-1"
    comp.save()
    assert len(shown()) == 1
    comp.itr_form = "ITR-2"
    comp.save()
    assert shown() == []


# ---------------------------------------------------------------- A6. picked and left empty

def test_a6_a_row_with_nothing_in_it_is_an_error(make_comp, api):
    comp = make_comp("new")
    salary(comp, 500000, s17_2=[{"kind": "car", "detail": {"basis": "given"}}, {"kind": "other", "description": "Club", "value": "9000"}])
    row = cs.insert_row(comp, "os_dividends")
    found = {(i["code"], i["message"].split("'")[1]): i for i in cs.recalculate(comp)["issues"] if i["code"] in ("ROW001", "ROW002") and not i["resolved"]}
    assert set(found) == {("ROW001", "Dividends"), ("ROW002", "Motor car - Rule 3(2)")}
    place = found["ROW002", "Motor car - Rule 3(2)"]["affected"][0]
    assert place["form"] == {"path": [], "table": "s17_2", "index": 0, "field": ""}
    assert press(api, comp, button(found["ROW002", "Motor car - Rule 3(2)"], "Remove the row")).status_code == 200
    assert press(api, comp, button(found["ROW001", "Dividends"], "Delete the row")).status_code == 200
    assert not {"ROW001", "ROW002"} & set(errors(comp)) and not ComputationRow.objects.filter(pk=row.id).exists()
    assert run(comp).total("total_salary") == 509000


def test_a6_a_car_used_only_privately_needs_its_cost(make_comp):
    """Partly official: a fixed value a month, nothing more to enter: 1,800 x 12. Wholly personal: what it cost the employer."""
    comp = make_comp("new")
    salary(comp, 500000, s17_2=[{"kind": "car", "detail": {"use": "mixed"}}])
    assert run(comp).total("total_salary") == 521600 and "ROW002" not in errors(comp)
    salary(comp, 500000, s17_2=[{"kind": "car", "detail": {"use": "personal"}}])
    assert "the cost or the hire of the car is not entered" in errors(comp)["ROW002"]["message"]


def test_a6_a_typed_zero_is_an_answer(make_comp):
    comp = make_comp("new")
    put(comp, "os_dividends", 0)
    cs.insert_row(comp, "sop")  # a house the client lives in needs no figure
    assert "ROW001" not in errors(comp)


@pytest.mark.parametrize("key, data", [("d_80c", {"items": [{"kind": "ppf", "amount": "0"}]}), ("os_bank_interest", {"items": [{"kind": "savings", "amount": "0"}]}), ("os_minor_child", {"children": []}), ("d_80d", {})])
def test_a6_every_head(make_comp, key, data):
    comp = make_comp("old")
    put(comp, key, data)
    assert {"ROW001", "ROW002"} & set(errors(comp)), key


# ---------------------------------------------------------------- A7. a late return

def test_a7_with_no_filing_date_it_is_worked_out_as_if_filed_today(make_comp):
    """Tax 6,500, nothing paid. Filed on 08-12-2026: 5 months after 31-07-2026 at 1% = 325, and the fee of 5,000."""
    comp = make_comp("new")
    add_pension(comp, 493300)
    put(comp, "ltcg_112a", 175000)
    in_time = cs.recalculate(comp)
    assert in_time["computation"]["filing_section"] == "139(1)" and run(comp).total("interest_234a") == 0 and run(comp).total("fee_234f") == 0
    day_is(2026, 12, 8)
    late = cs.recalculate(comp)
    rows = {i["key"]: i for i in walk(late["tree"])}
    assert late["computation"]["filing_section"] == "139(4)" and late["computation"]["expected_filing_date"] is None
    assert D(rows["interest_234a"]["value"]) == 325 and D(rows["fee_234f"]["value"]) == 5000
    assert rows["interest_234a"]["note"] == rows["fee_234f"]["note"] == "if filed today"
    comp.refresh_from_db()
    comp.expected_filing_date = cs.dt.date(2026, 12, 20)
    comp.save()
    dated = {i["key"]: i for i in walk(cs.recalculate(comp)["tree"])}
    assert D(dated["interest_234a"]["value"]) == 325 and not dated["interest_234a"]["note"]


def test_a7_the_old_regime_is_closed_after_the_due_date(make_comp, api):
    comp = make_comp("new")
    add_pension(comp, 900000)
    assert cs.recalculate(comp)["regime_comparison"]["other_closed"] == ""
    day_is(2026, 12, 8)
    compared = cs.recalculate(comp)["regime_comparison"]
    assert compared["other"] == "old" and "31-07-2026 has passed" in compared["other_closed"] and compared["this_closed"] == ""
    comp.filing_regime = "old"
    comp.save()
    assert cs.recalculate(comp)["regime_comparison"]["this_closed"]
    assert press(api, comp, button(errors(comp)["REG004"], "Change to the new regime")).status_code == 200
    comp.refresh_from_db()
    assert comp.filing_regime == "new" and "REG004" not in errors(comp)


def test_a7_with_business_income_the_old_regime_stays_open(make_comp):
    comp = make_comp("old")
    comp.itr_form = "ITR-3"
    comp.save()
    put(comp, "biz_profit", 400000)
    day_is(2026, 12, 8)
    assert cs.recalculate(comp)["regime_comparison"]["this_closed"] == "" and "REG004" not in errors(comp)


def test_a7_a_challan_needs_its_bsr_code_and_serial_number(make_comp):
    comp = make_comp("new")
    add_pension(comp, 1600000)
    day_is(2026, 12, 10)
    row = put(comp, "sa_tax", {"challans": [{"date": "2026-12-08", "amount": "20000"}]})
    issue = errors(comp)["SAT001"]
    assert issue["message"] == "Self-assessment tax of Rs 20,000 paid on 08-12-2026 has no BSR code and no challan serial number."
    assert issue["affected"][0]["form"] == {"path": [], "table": "challans", "index": 0, "field": "bsr"}
    cs.save_schedule(comp, row, {"challans": [{"date": "2026-12-08", "amount": "20000", "bsr": "0510308", "serial": "00123"}]})
    assert "SAT001" not in errors(comp)


# ---------------------------------------------------------------- A8. rows nobody filled in

def test_a8_empty_rows_are_listed_and_deleted_only_after_approval(make_comp, monkeypatch, capsys):
    clean_up = importlib.import_module("apps.computation.migrations.0011_rows_never_filled_in")
    monkeypatch.delenv(clean_up.APPROVED, raising=False)
    clean_up.delete(real_apps, None)  # a database without such rows passes
    comp = make_comp("new")
    salary(comp, 500000)
    blank, house = cs.insert_row(comp, "os_dividends"), cs.insert_row(comp, "letout")
    kept = [put(comp, "os_gifts", 0), put(comp, "os_interest", 800), cs.insert_row(comp, "sop"), cs.insert_row(comp, "letout")]
    cs.apply_changes(comp, [{"node_key": "lo_gav", "block_row_id": kept[-1].id, "value": "240000"}])
    also = cs.insert_row(comp, "d_80cch")
    assert [r.id for r in clean_up.never_filled_in(real_apps)] == [blank.id, house.id, also.id]
    with pytest.raises(CommandError, match=f"{clean_up.APPROVED}={blank.id},{house.id},{also.id}"):
        clean_up.delete(real_apps, None)
    listed = capsys.readouterr().out
    assert f"row {blank.id}: Dividends. Meera Rao, A.Y. 2026-27" in listed and "let-out house property" in listed
    assert ComputationRow.objects.filter(pk__in=[blank.id, house.id, also.id]).count() == 3
    monkeypatch.setenv(clean_up.APPROVED, f"{blank.id},{house.id},{kept[1].id}")  # a row that is not on the list is never deleted
    clean_up.delete(real_apps, None)
    assert set(ComputationRow.objects.filter(pk__in=[blank.id, house.id, also.id, *(r.id for r in kept)]).values_list("id", flat=True)) == {also.id, *(r.id for r in kept)}
    assert AuditLog.objects.filter(action="delete", record_id=str(blank.id), note__contains="approved").count() == 1


# ---------------------------------------------------------------- the buttons

def test_a_button_does_only_what_it_may(make_comp, api, reviewer):
    comp = make_comp("new")
    url = f"/api/computations/{comp.id}/fix"
    assert api.post(url, {"fix": "delete_everything", "args": {}}, format="json").status_code == 400
    assert api.post(url, {"fix": "keep_route", "args": {}}, format="json").status_code == 400
    assert api.post(url, {"fix": "delete_rows", "args": {"row_ids": [0]}}, format="json").status_code == 400
    salaried(comp)
    approve(comp, reviewer)
    assert api.post(url, {"fix": "regime", "args": {"regime": "old"}}, format="json").status_code == 400  # approved: nothing changes any more
    assert schedule_registry.get("relief89").title.startswith("Relief u/s 89")
