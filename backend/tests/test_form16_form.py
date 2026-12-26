"""The short Form 16 window (the user's ca-mitra-form16-form.zip, 26-12-2026). The thirteen tests of its form16.test.js, with
the same examples and the same expected answers, run against the server's own working of the form: the rules of form16.js
live in apps/salary/schedules.py Form16, and every limit comes from the rule table of AY 2026-27."""
from decimal import Decimal

import pytest

from apps.computation import schedule_registry
from apps.computation import services as cs
from apps.computation.models import ScheduleData
from apps.computation.schedule_registry import to_decimal
from apps.core.exceptions import BusinessRuleError
from conftest import employer_block, salary_route

D = Decimal
# examples.js, in the shape the server keeps (category OTH is "other"; 1(a) is the salary row s17_1)
ASHA = {"employer_name": "Demo Tech Services", "tan": "BLRD00000A", "employer_category": "other", "employer_address": "Demo Address, Bengaluru",
        "employer_regime": "new", "salary": [{"kind": "s17_1", "amount": 1408000}], "basic_da": 1080000, "nps_employer": 108000,
        "ded_16iii": 2400, "tds": 70000}
RENT = {"employer_name": "Demo Traders", "tan": "MUMD00000B", "employer_category": "other", "employer_address": "Demo Address, Mumbai",
        "employer_regime": "old", "salary": [{"kind": "s17_1", "amount": 1400000}], "basic_da": 900000, "hra_received": 360000,
        "exemptions": [{"kind": "hra", "amount": ""}, {"kind": "lta", "amount": 30000}],
        "rents": [{"months": 12, "rent_pm": 30000, "city": "metro", "landlord": "Demo Landlord", "pan": "AAAPL0000B"}], "ded_16iii": 2500, "tds": 60000}
REGIME = {"asha": "new", "rent": "old"}
CATEGORY = {"OTH": "other", "CG": "government", "SG": "state", "PSU": "psu", "PCG": "pensioner_cg"}


@pytest.fixture
def form(make_comp):
    """form(example, regime=None, **more) -> the working of the form, as the window gets it while it is typed."""
    comp = make_comp("new")
    row = salary_route(comp, "sal_form16", employer_block(comp))

    def work(example, regime=None, **more):
        comp.filing_regime = regime or REGIME["asha" if example is ASHA else "rent"]
        comp.save(update_fields=["filing_regime"])
        out = cs.preview_schedule(comp, row, {**example, **more})["form"]
        return {k: (D(v) if isinstance(v, str) and k not in ("regime", "category", "from", "to") else v) for k, v in out.items()}
    return work


def has_error(r, words):
    assert any(words in e["text"] for e in r["errors"]), (words, r["errors"])


def rent(months, rent_pm, city):
    return {"months": months, "rent_pm": rent_pm, "city": city, "pan": "AAAPL0000B"}


def test_asha_verma_new_regime(form):
    r = form(ASHA)
    assert (r["gross"], r["net"], r["standard"], r["ptax"], r["income"]) == (1408000, 1408000, 75000, 0, 1333000)
    assert (r["nps_limit"], r["nps_80ccd2"], r["tds"], len(r["errors"])) == (151200, 108000, 70000, 0)


def test_asha_verma_with_a_break_up_gives_the_same_answer(form):
    r = form(ASHA, salary=[], basic_da="", nps_employer="",
             split_a=[{"kind": "basic", "amount": 1080000}, {"kind": "allow", "amount": 220000}, {"kind": "nps", "amount": 108000}])
    assert (r["net"], r["income"], r["nps_80ccd2"], len(r["errors"])) == (1408000, 1333000, 108000, 0)


def test_rent_example_old_regime(form):
    r = form(RENT)
    assert (r["hra_exempt"], r["exempt"], r["net"], r["income"], len(r["errors"])) == (270000, 300000, 1100000, 1047500, 0)


def test_rent_example_in_the_new_regime_loses_hra_lta_and_professional_tax(form):
    r = form(RENT, regime="new")
    assert (r["exempt"], r["income"]) == (0, 1325000)


def test_other_city_uses_40_percent(form):
    assert form(RENT, basic_da=600000, rents=[rent(12, 40000, "other")])["hra_exempt"] == 240000


def test_part_of_the_year_and_two_houses(form):
    assert form(RENT, rents=[rent(6, 30000, "metro")])["hra_exempt"] == 135000
    assert form(RENT, rents=[rent(6, 30000, "metro"), rent(6, 20000, "other")])["hra_exempt"] == 210000


def test_nps_limits_by_regime_and_employer(form):
    g = lambda regime, category: form(ASHA, regime, basic_da=1000000, nps_employer=150000, employer_category=CATEGORY[category])["nps_80ccd2"]
    assert [g("old", "OTH"), g("old", "PSU"), g("old", "CG"), g("new", "OTH"), g("new", "PSU"), g("new", "PCG")] == [100000, 100000, 140000, 140000, 140000, 0]


def test_exemption_limits(form):
    def g(kind, v, regime=None, **more):
        return form(ASHA, regime, salary=[{"kind": "s17_1", "amount": 5000000}, *more.pop("salary", [])],
                    exemptions=[{"kind": kind, "amount": v}], **more)["exempt"]
    assert g("gratuity", 3000000) == 2000000
    assert g("gratuity", 3000000, employer_category="government") == 2500000
    assert g("leave", 2600000) == 2500000
    assert g("transport", 50000) == 38400
    assert g("ptx", 5000) == 0
    assert g("ptx", 5000, salary=[{"kind": "s17_2", "amount": 90000}]) == 5000
    assert g("children", 20000, "old") == 9600


def test_entertainment_allowance_only_for_government_in_the_old_regime(form):
    g = lambda regime, category: form(ASHA, regime, ded_16ii=9000, employer_category=CATEGORY[category])["entertainment"]
    assert [g("old", "SG"), g("old", "OTH"), g("new", "SG")] == [5000, 0, 0]


def test_standard_deduction_is_not_more_than_salary(form):
    r = form(ASHA, salary=[{"kind": "s17_1", "amount": 40000}], nps_employer="")
    assert (r["standard"], r["income"]) == (40000, 0)


def test_quarterly_table_gives_the_total_tax_deducted(form):
    quarters = [{"quarter": q, "deducted": x} for q, x in zip(("Q1", "Q2", "Q3", "Q4"), (17500, 17500, 17500, 20000))]
    assert form(ASHA, quarters=quarters)["tds"] == 72500


def test_errors(form):
    has_error(form(ASHA, tan="BLR1"), "TAN")
    has_error(form(ASHA, employer_category=""), "type of employer")
    has_error(form(ASHA, salary=[]), "Enter the salary")
    has_error(form(ASHA, tds=2000000), "more than the salary")
    has_error(form(RENT, rents=[{"months": 12, "rent_pm": 30000, "city": "metro", "pan": ""}]), "landlord PAN")
    has_error(form(RENT, hra_received=""), "For HRA")
    has_error(form(ASHA, basic_da=""), "NPS limit")
    has_error(form(ASHA, period_to="2026-04-30"), "Period")


def test_amounts_typed_with_commas_are_read():
    assert to_decimal("\u20b9 14,08,000") == 1408000


# ---------------------------------------------------------------- what CA Mitra adds around the form

def test_errors_stop_saving_from_the_window_and_notes_do_not(make_comp):
    comp = make_comp("new")
    row = salary_route(comp, "sal_form16", employer_block(comp))
    with pytest.raises(BusinessRuleError, match="Fix 1 item marked in red"):
        cs.save_schedule(comp, row, {**ASHA, "tan": "BLR1"}, checked=True)
    cs.save_schedule(comp, row, ASHA, checked=True)  # the note on professional tax in the new regime does not stop it
    kept = cs.schedule_payload(comp, row)
    assert kept["data"]["tan"] == "BLRD00000A" and kept["data"]["ded_16iii"] == "2400"
    assert [n["at"] for n in kept["outputs"]["form"]["notes"]] == ["ptax"]


def test_the_sheet_gets_the_taxable_salary_and_the_employer_its_type(make_comp):
    comp = make_comp("new")
    block = employer_block(comp)
    row = salary_route(comp, "sal_form16", block)
    cs.save_schedule(comp, row, ASHA, checked=True)
    block.refresh_from_db()
    assert D(ScheduleData.objects.get(row=row).outputs["total"]) == 1408000
    assert block.meta["employer_category"] == "other" and block.meta["tan"] == "BLRD00000A"


def test_a_form_of_the_earlier_window_opens_with_the_same_taxable_salary(make_comp):
    """Allowances apart from 17(1), basic and DA apart, the rent of the year as one figure, an exempt perquisite apart."""
    comp = make_comp("old")
    row = salary_route(comp, "sal_form16", employer_block(comp))
    earlier = {"salary": [{"kind": "s17_1", "amount": "900000"}, {"kind": "allowances", "amount": "500000"}, {"kind": "s17_2", "amount": "20000"}],
               "exemptions": [{"kind": "lta", "amount": "30000"}], "exempt_perqs": [{"kind": "tax_paid", "amount": "5000"}],
               "basic": "800000", "da": "100000", "rent_paid": "360000", "city": "metro", "landlord_pan": "AAAPL0000B"}
    out = cs.preview_schedule(comp, row, earlier)
    form = out["form"]
    assert (D(form["a"]), D(form["b"]), D(form["pay"])) == (1400000, 20000, 900000)
    assert D(out["total"]) == 1420000 - 30000 - 5000  # no HRA was claimed on that certificate
    clean = schedule_registry.get("form16").clean(earlier)
    assert clean["rents"][0]["months"] == 12 and clean["rents"][0]["rent_pm"] == 30000


def saved(comp, data, **kw):
    row = salary_route(comp, "sal_form16", employer_block(comp))
    cs.save_schedule(comp, row, data, **kw)
    return row, ScheduleData.objects.get(row=row).outputs


def test_hra_printed_on_the_certificate_stands_until_the_rent_is_filled(make_comp):
    """An imported Form 16 has the exemption and no rent: 14,00,000 - 1,50,000. With the rent, 2,70,000 is worked out."""
    comp = make_comp("old")
    printed = {**RENT, "rents": [], "hra_received": "", "exemptions": [{"kind": "hra", "amount": 150000}]}
    _, out = saved(comp, printed, source="F16")
    assert D(out["total"]) == 1250000 and any("as on the certificate" in n["text"] for n in out["form"]["notes"])
    assert any("For HRA" in e["text"] for e in out["form"]["errors"])
    _, out = saved(comp, {**RENT, "exemptions": [{"kind": "hra", "amount": ""}]}, checked=True)
    assert D(out["total"]) == 1130000


def test_hra_worked_out_here_is_not_an_unfinished_row(make_comp):
    comp = make_comp("old")
    row, _ = saved(comp, RENT, checked=True)
    issues = cs.recalculate(comp)["issues"]
    assert not [i for i in issues if (i.get("code") or i.get("rule")) == "ROW002"], issues


def test_other_exempt_perquisites_of_the_earlier_window_stay_exempt_in_the_new_regime(make_comp):
    _, out = saved(make_comp("new"), {**ASHA, "salary": [*ASHA["salary"], {"kind": "s17_2", "amount": 20000}],
                                      "exempt_perqs": [{"kind": "other", "description": "Refreshments", "amount": 8000}]})
    assert D(out["total"]) == 1408000 + 20000 - 8000


def test_a_form_not_filled_yet_knows_the_employer(make_comp):
    comp = make_comp("new")
    block = employer_block(comp)
    block.meta = {**block.meta, "name": "Demo Traders", "tan": "MUMD00000B", "employer_category": "psu", "period_from": "2025-10-01"}
    block.save()
    form = cs.preview_schedule(comp, salary_route(comp, "sal_form16", block), {})["form"]
    assert (form["block"]["employer_name"], form["block"]["tan"], form["category"], form["months"]) == ("Demo Traders", "MUMD00000B", "psu", 6)


def test_a_wrong_tan_is_never_stored(make_comp):
    with pytest.raises(BusinessRuleError, match="TAN must be"):
        saved(make_comp("new"), {**ASHA, "tan": "BLR1"}, source="F16")


@pytest.mark.parametrize("category, deduction", [("other", 108000), ("pensioner", 0)])
def test_the_return_deducts_the_nps_the_window_shows(make_comp, category, deduction):
    comp = make_comp("new")
    cs.insert_row(comp, "d_80ccd2", None)
    _, out = saved(comp, {**ASHA, "employer_category": category}, checked=True)
    totals = cs.recalculate(comp)["totals"]
    assert D(out["form"]["nps_80ccd2"]) == deduction == D(totals["via_total"])


def test_break_up_and_rents_move_to_the_detailed_schedule(make_comp):
    from apps.salary import routes
    comp = make_comp("old")
    row, before = saved(comp, {**RENT, "salary": [], "exemptions": [{"kind": "hra", "amount": ""}], "split_a": [
        {"kind": "basic", "amount": 900000}, {"kind": "hra", "amount": 360000}, {"kind": "allow", "amount": 140000}]}, checked=True)
    target = routes.move_form16(comp, row.id)
    cs.recalculate(comp)
    after = ScheduleData.objects.get(row=target).outputs
    assert D(before["total"]) == D(after["total"]) == 1130000
