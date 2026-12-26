"""Pickers: rows only on a pick, the catalogue, three levels of nesting, caps with their working, and the CA's own
computation for Meera Rao (ca-mitra-meera-rao-computation-ay-2026-27.xlsx) reproduced to the rupee."""
from decimal import Decimal

import pytest

from apps.computation import services as cs
from apps.computation.models import ComputationRow, ScheduleData
from apps.core.exceptions import BusinessRuleError
from conftest import add_pension, employer_block, on_itr1, run, salary_route

D = Decimal


def walk(items):
    for i in items:
        yield i
        yield from walk(i.get("children", []))


def find(payload, **want):
    return [i for i in walk(payload["tree"]) if all(i.get(k) == v for k, v in want.items())]


def picker(payload, key):
    return next(i for i in walk(payload["tree"]) if i["type"] == "picker" and i["key"] == key)


def options(payload, key):
    return [o["label"] for o in picker(payload, key)["options"]]


def put(comp, key, value, block=None):
    row = salary_route(comp, key, block) if key.startswith("sal_") else cs.insert_row(comp, key, block.id if block else None)
    if isinstance(value, dict):
        cs.save_schedule(comp, row, value)
    else:
        cs.apply_changes(comp, [{"row_id": row.id, "value": str(value)}])
    row.refresh_from_db()
    return row


def issues(payload):
    return {i["code"] for i in payload["issues"] if not i["resolved"]}


# ---------------------------------------------------------------- Part A

def test_no_row_exists_until_it_is_picked(make_comp):
    comp = make_comp()
    for _ in range(3):
        payload = cs.recalculate(comp)
    kept = set(ComputationRow.objects.filter(computation=comp).values_list("sheet_node__key", flat=True))
    # the Employer-1 heading with the Form 16 route an ITR-1 return starts on, and the fixed TDS line; nothing else
    assert kept == {"employer", "sal_form16", "tds_tcs"}
    p = picker(payload, "employer")
    assert p["value"] is None and "row_id" not in p  # the blank row is the picker, not a stored row
    row = cs.insert_row(comp, "os_dividends")
    assert ComputationRow.objects.filter(computation=comp, sheet_node__key="os_dividends").count() == 1
    cs.delete_row(comp, row.id)
    cs.recalculate(comp)
    assert not ComputationRow.objects.filter(computation=comp, sheet_node__key="os_dividends").exists()


def test_deductions_offered_follow_the_regime(make_comp):
    comp = make_comp("new")
    new = options(cs.recalculate(comp), "via_slot")
    assert len(new) == 57  # the whole list since 26-12-2026; what the new regime does not allow is marked (test_deductions.py)
    comp.filing_regime = "old"
    comp.save()
    old = options(cs.recalculate(comp), "via_slot")
    assert old == new


def test_capped_rows_show_their_working(make_comp):
    comp = make_comp("new")
    put(comp, "sal_detail", {"s17_1": [{"kind": "basic", "amount": "180000"}, {"kind": "nps_employer", "amount": "60000"}]}, employer_block(comp))
    nps = cs.insert_row(comp, "d_80ccd2")
    prop = cs.insert_row(comp, "letout")
    cs.apply_changes(comp, [{"node_key": "lo_arrears", "block_row_id": prop.id, "value": "30000"}])
    payload = cs.recalculate(comp)
    lines = lambda key: [(c["label"], c["value"]) for c in find(payload, key=key)[0]["children"] if c["type"] == "working"]
    assert find(payload, row_id=nps.id)[0]["value"] == "25200.00"
    assert lines("d_80ccd2") == [("Employer contribution", "60000.00"), ("Cap 14% of Basic + DA (1,80,000)", "25200.00"), ("Allowed", "25200.00")]
    assert lines("lo_arrears") == [("Gross arrears / unrealised rent received", "30000.00"), ("Less: 30% u/s 25A", "9000.00"), ("Taxable", "21000.00")]


def test_picking_a_section_twice_does_not_double_its_cap(make_comp):
    comp = make_comp("new")
    put(comp, "sal_detail", {"s17_1": [{"kind": "basic", "amount": "180000"}, {"kind": "nps_employer", "amount": "30000"}]}, employer_block(comp))
    a = cs.insert_row(comp, "d_80ccd2")
    # two rows of a section can no longer be picked, but computations saved earlier still hold them
    b = ComputationRow.objects.create(computation=comp, sheet_node=a.sheet_node, instance_no=2, position=a.position + 1, value=D(10000))
    r = run(comp)
    assert (r.row_values[a.id], r.row_values[b.id]) == (D(25200), D(0))
    assert r.total("d_80ccd2") == D(25200)


# ---------------------------------------------------------------- Part B

def test_every_picker_is_alphabetical(make_comp):
    for regime in ("new", "old"):
        comp = make_comp(regime)
        payload = cs.recalculate(comp)
        for p in [i for i in walk(payload["tree"]) if i["type"] == "picker" and i["key"] != "via_slot"]:  # that one has the order of its sample
            labels = [o["label"].lower() for o in p["options"]]
            assert labels == sorted(labels), p["key"]
        row = cs.insert_row(comp, "sal_detail", employer_block(comp).id)
        for sec in cs.schedule_payload(comp, row)["schema"]["sections"]:
            if "picker" not in sec:
                continue
            first = sec["picker"]["seed"]  # House Rent Allowance is always the first of its list
            assert [o["key"] for o in sec["picker"]["options"]][:len(first)] == first
            labels = [o["label"].lower() for o in sec["picker"]["options"] if o["key"] not in first]
            assert labels == sorted(labels) and (labels or sec.get("legacy"))
        comp.delete()


def test_three_levels_hra_writes_back_to_the_salary_head(make_comp):
    """Employer picker -> Salaries, allowances and perquisites -> House rent allowance -> twelve-month grid."""
    comp = make_comp("old")
    row = cs.insert_row(comp, "sal_detail", employer_block(comp).id)
    schema = cs.schedule_payload(comp, row)["schema"]
    allowances = next(s for s in schema["sections"] if s["title"] == "Allowances")["picker"]
    assert allowances["kinds"]["hra"]["sub"]["sections"][0]["grid"]["rows"][0] == "Apr"
    months = [{"salary": "50000" if m < 6 else "60000", "hra_received": "20000" if m < 6 else "24000",
               "rent_paid": "20000" if m < 9 else "35000", "city": "Bengaluru"} for m in range(12)]
    out = cs.save_schedule(comp, row, {
        "s17_1": [{"kind": "basic", "amount": "660000"}],
        "allowances": [{"kind": "hra", "detail": {"months": months, "landlord_pan": "AAAPL1234C"}}]})
    assert out["hra_exempt"] == D(204000)
    hra = out["items"]["allowances"][0]
    assert (hra["received"], hra["exempt"], hra["taxable"]) == (D(264000), D(204000), D(60000))
    assert hra["sub"]["hra_months"][0]["taken"] == "Rent less 10%" and hra["sub"]["hra_months"][-1]["taken"] == "HRA received"
    assert run(comp).total("total_salary") == D(720000)
    # the regime decides the exemption at every recalculation; what was received stays taxable
    assert run(comp, "new").total("total_salary") == D(924000)


def test_regime_decides_what_inner_pickers_offer(make_comp):
    comp = make_comp("new")
    row = cs.insert_row(comp, "sal_detail", employer_block(comp).id)
    offered = lambda: {o["label"] for s in cs.schedule_payload(comp, row)["schema"]["sections"] for o in (s.get("picker") or {"options": []})["options"] if o["offered"]}
    received = {"House Rent Allowance", "Children allowance - Hostel - 1 child", "Leave travel allowance"}
    assert received <= offered()  # taxed under either regime; only the exemption depends on it
    comp.filing_regime = "old"
    comp.save()
    assert received <= offered()


def test_a_property_may_be_picked_again(make_comp):
    comp = make_comp()
    a, b = cs.insert_row(comp, "letout"), cs.insert_row(comp, "letout")
    assert b.instance_no == a.instance_no + 1


def test_seeded_only_options_explain_themselves(make_comp):
    comp = make_comp("old")
    payload = cs.recalculate(comp)
    assert not find(payload, key="business")[0]["unavailable"] and find(payload, key="cg_stcg_1")[0]["unavailable"]
    for key, word in (("os_winnings", "ITR-1"), ("d_80iac", "companies and LLPs"), ("hp_pass_through", "PTI"), ("d_80p", "co-operative")):
        with pytest.raises(BusinessRuleError, match=word):
            cs.insert_row(comp, key)
    with pytest.raises(BusinessRuleError, match="ITR-2"):
        cs.apply_changes(comp, [{"node_key": "cg_stcg_1", "value": "5"}])
    assert not ComputationRow.objects.filter(computation=comp).exclude(sheet_node__key__in=("employer", "sal_form16", "tds_tcs")).exists()


# ---------------------------------------------------------------- Part C

def test_properties_from_one_picker_and_the_third_blocks_itr1(make_comp):
    comp = make_comp("old")
    assert options(cs.recalculate(comp), "house_property") == [
        "Deemed let-out properties - Property-N", "Let-out properties - Property-N",
        "Pass through income (ss. 115UA / 115UB: REIT, InvIT, AIF)", "Self occupied properties - Property-N"]
    cs.insert_row(comp, "sop")
    lo = cs.insert_row(comp, "letout")
    cs.save_schedule(comp, cs.get_schedule_row(comp, None, "lo_gav", lo.id), {"items": [
        {"kind": "municipal_value", "amount": "200000"}, {"kind": "fair_rent", "amount": "260000"}, {"kind": "standard_rent", "amount": "240000"},
        {"kind": "actual_rent", "amount": "230000"}, {"kind": "unrealised_rent", "amount": "10000"}]})
    payload = cs.recalculate(comp)
    assert run(comp).total("letout_income") == D(168000)  # GAV 2,40,000 less 30%
    assert "ITR007" not in issues(payload)
    cs.insert_row(comp, "deemed")
    payload = cs.recalculate(comp)
    assert payload["computation"]["form_choice"]["recommended"] == "ITR-2" and "ITR007" not in issues(payload)  # another form is recommended: nothing is wrong
    on_itr1(comp)
    assert "ITR007" in issues(cs.recalculate(comp))  # an error only for someone who chooses ITR-1 all the same


def test_self_occupied_interest_limits(make_comp):
    comp = make_comp("old")
    a, b = cs.insert_row(comp, "sop"), cs.insert_row(comp, "sop")
    interest = lambda blk, data: cs.save_schedule(comp, cs.get_schedule_row(comp, None, "sop_interest", blk.id), data)
    interest(a, {"loans": [{"kind": "acquisition", "sanctioned_on": "2021-06-01", "interest": "140000", "preconstruction": "100000"}], "completed_on": "2024-01-15"})
    assert run(comp).total("sop_interest_allowed") == D(-160000)  # 1,40,000 + third instalment of five, 20,000
    interest(b, {"loans": [{"kind": "repair", "interest": "50000"}]})
    assert run(comp).total("sop_interest_allowed") == D(-190000)  # the repair loan counts up to 30,000 only
    interest(b, {"loans": [{"kind": "acquisition", "sanctioned_on": "2012-05-01", "interest": "50000"}], "completed_on": "2019-06-01"})
    assert run(comp).total("sop_interest_allowed") == D(-190000)  # built more than five years after the loan year
    interest(b, {"loans": [{"kind": "acquisition", "interest": "50000"}]})
    assert run(comp).total("sop_interest_allowed") == D(-200000)
    assert run(comp, "new").total("house_property") == 0


def test_112a_grandfathering_and_loss(make_comp):
    comp = make_comp()
    row = cs.get_schedule_row(comp, None, "ltcg_112a")
    out = cs.save_schedule(comp, row, {"scrips": [
        {"kind": "equity", "name": "A", "acquired": "2016-05-01", "transferred": "2025-08-01", "sale": "500000", "cost": "100000", "fmv_2018": "300000"},
        {"kind": "equity", "name": "B", "acquired": "2017-05-01", "transferred": "2025-08-01", "sale": "150000", "cost": "120000", "fmv_2018": "200000"},
        {"kind": "mf", "name": "C", "acquired": "2020-05-01", "transferred": "2025-08-01", "sale": "90000", "cost": "50000", "fmv_2018": "80000"}]})
    assert [i["amount"] for i in out["items"]["scrips"]] == [D(200000), D(0), D(40000)]
    payload = cs.recalculate(comp)
    assert [c["value"] for c in find(payload, key="ltcg_112a")[0]["children"]] == ["240000.00", "125000.00", "115000.00"]
    with pytest.raises(BusinessRuleError, match="short-term"):
        cs.save_schedule(comp, row, {"scrips": [{"kind": "equity", "acquired": "2025-01-01", "transferred": "2025-08-01", "sale": "5"}]})
    add_pension(comp, 1000000)
    cs.save_schedule(comp, row, {"scrips": [{"kind": "equity", "sale": "10000", "cost": "60000"}]})
    r = run(comp)
    assert r.total("gti") == r.total("salaries")  # a capital loss does not reduce salary
    on_itr1(comp)
    assert "ITR013" in issues(cs.recalculate(comp))


def test_details_behind_a_typed_row(make_comp):
    comp = make_comp()
    row = put(comp, "os_dividends", 25000)
    # opening the details of a typed figure starts from that figure
    assert cs.schedule_payload(comp, row)["data"]["items"][0]["amount"] == "25000"
    cs.save_schedule(comp, row, {"items": [{"kind": "domestic", "amount": "25000"}, {"kind": "mf", "amount": "5000"}]})
    assert run(comp).total("os_dividends") == D(30000)
    item = find(cs.recalculate(comp), row_id=row.id)[0]
    assert item["from_schedule"] and not item["editable"]
    with pytest.raises(BusinessRuleError, match="details"):
        cs.apply_changes(comp, [{"row_id": row.id, "value": "1"}])
    cs.apply_changes(comp, [{"row_id": row.id, "value": ""}])
    assert not ScheduleData.objects.filter(row=row).exists() and run(comp).total("os_dividends") == 0


def test_minor_child_exemption_is_per_child_and_old_regime(make_comp):
    comp = make_comp("old")
    put(comp, "os_minor_child", {"children": [{"name": "A", "amount": "1000"}, {"name": "B", "amount": "5000"}]})
    assert run(comp).total("os_minor_child") == D(3500)
    assert run(comp, "new").total("os_minor_child") == D(6000)


def test_80cch_own_contribution_is_old_regime_only(make_comp):
    comp = make_comp("old")
    add_pension(comp, 900000)
    put(comp, "d_80cch", {"items": [{"kind": "government", "amount": "10000"}, {"kind": "own", "amount": "10000"}]})
    assert run(comp).total("d_80cch") == D(20000)
    assert run(comp, "new").total("d_80cch") == D(10000)


def test_80d_80g_80tta(make_comp):
    comp = make_comp("old")
    add_pension(comp, 1050000)  # salary 10,00,000 after the standard deduction
    put(comp, "d_80d", {"items": [{"kind": "self_premium", "amount": "23000"}, {"kind": "preventive", "whom": "self", "amount": "4000"},
                                  {"kind": "parents_premium", "amount": "60000"}, {"kind": "preventive", "whom": "parents", "amount": "4000"}], "parents_senior": True})
    assert run(comp).total("d_80d") == D(75000)
    assert "80D: Health Insurance Premium" not in options(cs.recalculate(comp), "via_slot")  # one schedule holds the whole claim
    put(comp, "d_80g", {"donations": [{"kind": "50_no_limit", "amount": "10000", "mode": "bank"}, {"kind": "100_no_limit", "amount": "3000", "mode": "cash"},
                                      {"kind": "100_limit", "amount": "200000", "mode": "bank"}]})
    assert run(comp).total("d_80g") == D(5000) + D(92500)  # limit: 10% of 10,00,000 - 75,000


def test_80c_group_cap_is_on_the_group(make_comp):
    comp = make_comp("old")
    add_pension(comp, 1000000)
    put(comp, "d_80c", {"items": [{"kind": "ppf", "amount": "100000"}, {"kind": "lic", "amount": "40000"}]})
    put(comp, "d_80ccc", 30000)
    assert run(comp).total("group_80cce") == D(150000)
    group = find(cs.recalculate(comp), key="group_80cce")[0]
    assert [c["value"] for c in group["children"]] == ["170000.00", "150000.00", "150000.00"]


def test_relief_90_91_takes_input_and_is_limited_to_the_average_rate(make_comp):
    comp = make_comp()
    add_pension(comp, 2075000)  # total income 20,00,000: tax 2,00,000 + cess = 2,08,000, i.e. 10.4%
    row = cs.get_schedule_row(comp, None, "relief_90_91")
    cs.save_schedule(comp, row, {"countries": [{"country": "USA", "income": "100000", "tax": "15000"}]})
    assert run(comp).total("relief_90_91") == D(10400)
    on_itr1(comp)
    assert {"ITR011", "ITR012"} <= issues(cs.recalculate(comp))


def test_advance_tax_instalments_feed_234c(make_comp):
    comp = make_comp()
    add_pension(comp, 2075000)
    row = cs.get_schedule_row(comp, None, "advance_tax")
    cs.save_schedule(comp, row, {"items": [{"kind": k, "date": d, "amount": a, "bsr": "0510308"} for k, d, a in (
        ("jun", "2025-06-15", "31200"), ("sep", "2025-09-15", "62400"), ("dec", "2025-12-15", "62400"), ("mar", "2026-03-15", "52000"))]})
    r = run(comp)
    assert r.total("advance_tax") == D(208000) and r.total("interest_234c") == 0 and r.total("interest_234b") == 0


def test_losses_expire(make_comp):
    comp = make_comp()
    out = cs.save_schedule(comp, cs.get_schedule_row(comp, None, "bf_losses"), {"items": [
        {"kind": "business", "ay_origin": "2018-19", "amount": "100"}, {"kind": "business", "ay_origin": "2017-18", "amount": "200"},
        {"kind": "speculation", "ay_origin": "2021-22", "amount": "400"}, {"kind": "depreciation", "ay_origin": "2005-06", "amount": "800"}]})
    assert out["total"] == D(900)


def test_perquisites_and_section_10_calculators(make_comp):
    comp = make_comp()
    row = cs.insert_row(comp, "sal_detail", employer_block(comp).id)
    out = cs.save_schedule(comp, row, {
        "s17_1": [{"kind": "basic", "amount": "600000"}, {"kind": "da", "amount": "100000", "retirement": False}, {"kind": "pf_employer", "contribution": "80000"}],
        "s17_2": [{"kind": "car", "detail": {"big_engine": True, "driver": True, "months": "12"}},
                  {"kind": "loan", "detail": {"principal": "500000", "sbi_rate": "9", "charged_rate": "4", "months": "12"}},
                  {"kind": "servants", "value": "30000", "recovered": "5000"},
                  {"kind": "retirement_excess", "nps": "600000", "superannuation": "100000"}],
        "s17_3": [{"kind": "compensation", "amount": "700000"}],
        "s10": [{"kind": "gratuity", "detail": {"received": "800000", "last_drawn": "52000", "years": "20", "months": "7"}},
                {"kind": "retrenchment", "received": "700000"}]})
    assert [i["net"] for i in out["items"]["s17_2"]] == [D(39600), D(25000), D(25000), D(30000)]
    data = cs.schedule_payload(comp, row)["data"]
    # what was "exempt u/s 10" is now the row the money was received in, with its exemption beside it
    assert [i["kind"] for i in data["s17_1"]] == ["basic", "da", "rule_6", "gratuity"] and [i["kind"] for i in data["s17_3"]] == ["retrenchment"]
    assert [i["kind"] for i in data["allowances"]] == ["da_other"] and data["s10"] == []
    assert out["items"]["s17_1"][2]["taxable"] == D(8000)  # 80,000 less 12% of basic
    assert (out["items"]["s17_1"][3]["exempt"], out["items"]["s17_3"][0]["exempt"]) == (D(630000), D(500000))
    # 7,08,000 + gratuity 8,00,000 + perquisites 1,19,600 + 7,00,000 - exempt 11,30,000; the compensation is counted once
    assert out["total"] == D(1197600) and run(comp).total("total_salary") == D(1197600)


def test_hra_cannot_be_counted_twice(make_comp):
    comp = make_comp("old")
    row = cs.insert_row(comp, "sal_detail", employer_block(comp).id)
    with pytest.raises(BusinessRuleError, match="counted twice"):
        cs.save_schedule(comp, row, {"allowances": [{"kind": "hra"}], "s10": [{"kind": "hra"}]})


def test_first_version_salary_data_still_reads_the_same(make_comp):
    """Data saved before the pickers existed: one long list of boxes."""
    comp = make_comp("old")
    row = cs.insert_row(comp, "sal_detail", employer_block(comp).id)
    out = cs.save_schedule(comp, row, {
        "basic": "100000", "da": "20000", "da_retirement": True, "bonus": "30000", "arrears": "10000", "leave_salary": "10000",
        "allowances": [{"kind": "academic", "received": "10000", "spent": "4000", "months": "12"}], "perquisites": [{"kind": "car", "value": "5000"}],
        "acc_kind": "none", "gratuity_received": "50000", "gratuity_last_drawn": "26000", "service_years": "10"})
    assert out["gross"] == D(235000) and out["basic_da"] == D(120000) and out["exemptions"] == D(54000)


def test_preview_stores_nothing(make_comp):
    comp = make_comp()
    row = cs.insert_row(comp, "sal_detail", employer_block(comp).id)
    out = cs.preview_schedule(comp, row, {"s17_1": [{"kind": "basic", "amount": "1200"}]})
    assert out["total"] == "1200" and run(comp).total("total_salary") == 0 and not ScheduleData.objects.filter(row=row).exists()


# ---------------------------------------------------------------- the CA's computation

def test_meera_rao_as_computed_by_the_ca(make_comp):
    comp = make_comp("new")
    # the CA entered five kinds of salary; each employer now has one way of entry, so they stand under five employers
    b, b2, b3, b4, b5 = employer_block(comp), *(cs.add_block(comp, "employer") for _ in range(4))
    put(comp, "sal_form16", {"s17_1": "1515000", "tds": "110000", "tan": "BLRD09421A", "employer_name": "Deccan Analytics"}, b)
    put(comp, "sal_detail", {"s17_1": [{"kind": "annuity_pension", "amount": "120000"}]}, b2)
    put(comp, "sal_detail", {"s17_1": [{"kind": "basic", "amount": "100000"}, {"kind": "da", "amount": "20000"}, {"kind": "bonus", "amount": "30000"},
                                       {"kind": "arrears", "amount": "10000"}, {"kind": "leave_salary", "amount": "10000"}],
                             "allowances": [{"kind": "academic", "received": "10000"}]}, b3)
    put(comp, "sal_monthly", {"months": [{"basic": "5000"}] * 12}, b4)
    put(comp, "sal_89a", {"country": "US", "taxable": "40000"}, b5)
    cs.insert_row(comp, "sop")
    lo = cs.insert_row(comp, "letout")
    cs.apply_changes(comp, [{"node_key": k, "block_row_id": lo.id, "value": str(v)} for k, v in (
        ("lo_gav", 240000), ("lo_municipal", 15000), ("lo_interest", 50000), ("lo_arrears", 30000))])
    cs.apply_changes(comp, [{"node_key": "ltcg_112a", "value": "175000"}, {"node_key": "bf_losses", "value": "20000"}])
    for key, value in (("os_dividends", 25000), ("os_bank_interest", {"items": [{"kind": "savings", "amount": "12000"}]}), ("os_family_pension", {"gross": "15000"}),
                       ("os_gifts", 60000), ("os_interest", 8000), ("os_kvp", 3000), ("os_minor_child", {"children": [{"amount": "4000"}]}), ("os_nsc", 3000),
                       ("os_other_person", 2000), ("os_other", 3000), ("d_80cch", 10000), ("d_80jjaa", {"items": [{"amount": "5000"}]})):
        put(comp, key, value)
    cs.insert_row(comp, "d_80ccd2")
    fixed = lambda key, data: cs.save_schedule(comp, cs.get_schedule_row(comp, None, key), data)
    for key, relief in (("arrears", 2000), ("commutation", 500), ("compensation", 1000), ("gratuity", 500)):
        fixed(f"relief_89_{key}", {"tax_with": str(relief), "form_10e_filed": True})
    fixed("relief_90_91", {"countries": [{"tax": "1000"}], "form_67": "123"})
    fixed("tds_tcs", {"entries": [{"section": "other", "tds": "100000"}]})
    fixed("advance_tax", {"items": [{"kind": "jun", "date": "2025-06-15", "amount": "50000"}]})
    fixed("sa_tax", {"challans": [{"date": "2026-07-20", "amount": "20000"}]})
    r = run(comp)
    of_the_ca = {
        "total_salary": 1915000, "std_deduction": 75000, "salaries": 1840000, "house_property": 128500, "capital_gains": 175000, "other_sources": 130000,
        "gti": 2253500, "d_80ccd2": 25200, "d_80cch": 10000, "via_total": 40200, "total_income": 2213300, "tax_normal": 209575, "tax_112a": 6250,
        "rebate_87a": 0, "tax_after_rebate": 215825, "cess": 8633, "tax_on_total_income": 224458, "relief_total": 5000, "net_tax_liability": 219458,
        "tds_tcs": 210000, "advance_tax": 50000, "interest_234a": 0, "interest_234b": 0, "interest_234c": 0, "fee_234f": 0, "sa_tax": 20000,
        "balance_payable": -60540}
    # The CA's figures above are untouched. Three of the claims in that computation are refused since 24-12-2026, on the instruction
    # of the firm: 80JJAA without income from business, 80CCD(2) without the contribution in salary, and relief u/s 89 on typed taxes.
    # So these rows, and only these, come out differently. By hand: 22,53,500 - 80CCH 10,000 = 22,43,500; less 1,75,000 at the 112A
    # rate leaves 20,68,500: 2,00,000 + 25% of 68,500 = 2,17,125. A CA has to confirm them.
    since_then = {"d_80ccd2": 0, "via_total": 10000, "total_income": 2243500, "tax_normal": 217125, "tax_after_rebate": 223375, "cess": 8935,
                  "tax_on_total_income": 232310, "relief_total": 1000, "net_tax_liability": 231310, "balance_payable": -48690}
    assert {k: r.total(k) for k, v in of_the_ca.items() if r.total(k) != v} == since_then
    # one Dividends row, one 80CCD(2) row; the second Form 16 row is the blank one of the employer that has only s.89A income, which is no salary
    counts = {k: ComputationRow.objects.filter(computation=comp, sheet_node__key=k).count() for k in ("sal_form16", "os_dividends", "d_80ccd2")}
    assert counts == {"sal_form16": 2, "os_dividends": 1, "d_80ccd2": 1}


def test_a_salary_component_cannot_be_entered_twice(make_comp):
    comp = make_comp()
    row = cs.insert_row(comp, "sal_detail", employer_block(comp).id)
    basic = {"kind": "basic", "amount": "1000"}
    with pytest.raises(BusinessRuleError, match="added twice"):
        cs.save_schedule(comp, row, {"s17_1": [basic, basic]})
    other = {"kind": "other", "description": "x", "amount": "10"}
    cs.save_schedule(comp, row, {"s17_1": [basic, other, other]})  # "Other" repeats
