"""The house property window (the user's ca-mitra-house-property-form.zip, 26-12-2026). First the thirteen tests of its
house.test.js, with the same examples and the same expected answers, run against the server's own rules (computation/house.py)
with the limits of the rule table of AY 2026-27; then what the window does to the return."""
from decimal import Decimal

import pytest

from apps.computation import house
from apps.computation import services as cs
from apps.computation.engine import Engine
from apps.computation.models import ScheduleData
from apps.core.exceptions import BusinessRuleError
from apps.filing import itr1
from apps.filing.info import answers
from test_stage3 import lists, salaried

D = Decimal
# examples.js; the state is the code of the department's list
ASHA = {"regime": "new", "type": "self", "address": "Demo Flat 1, Demo Road", "city": "Bengaluru", "state": "15", "pin": "560001", "interest": 180000}
OWN = {"regime": "old", "type": "self", "address": "Demo Flat 2, Demo Road", "city": "Mumbai", "state": "19", "pin": "400001", "interest": 240000,
       "loans": [{"type": "bank", "name": "Demo Bank", "account": "DEMO0001", "date": "2020-05-10", "amount": 4000000, "balance": 2900000, "interest": 240000}]}
RENTED = {"regime": "old", "type": "let", "address": "Demo Flat 3, Demo Road", "city": "Pune", "state": "19", "pin": "411001", "rent": 300000, "municipal": 20000, "interest": 250000,
          "loans": [{"type": "bank", "name": "Demo Bank", "account": "DEMO0002", "date": "2021-08-02", "amount": 3500000, "balance": 2800000, "interest": 250000}]}
NO_LOAN = {**RENTED, "interest": "", "loans": []}


@pytest.fixture
def run(make_comp):
    comp = make_comp("new")

    def work(example, other=0, **more):
        x = {**example, **more}
        return house.calc(house.clean(x), house.Limits.of(Engine(comp, regime=x["regime"]), other=D(other)))
    return work


def has_error(r, words):
    assert any(words in e["text"] for e in r["errors"]), (words, r["errors"])


# ---------------------------------------------------------------- the thirteen of the sample

def test_asha_verma_interest_is_saved_but_not_deducted(run):
    r = run(ASHA)
    assert (r["paid"], r["interest"], r["income"], len(r["errors"]), len(r["notes"])) == (180000, 0, 0, 0, 1)


def test_own_house_old_regime_limit(run):
    r = run(OWN)
    assert (r["interest"], r["income"], r["errors"]) == (200000, -200000, [])


def test_rented_house(run):
    r = run(RENTED)
    assert (r["annual"], r["repairs"], r["income"], r["errors"]) == (280000, 84000, -54000, [])


def test_both_houses_together(run):
    assert run(OWN)["income"] + run(RENTED)["income"] == -254000


def test_rented_houses_without_a_loan(run):
    assert run(NO_LOAN, rent=240000, municipal=10000)["income"] == 161000
    assert run(NO_LOAN, regime="new", rent=180000, municipal=5000)["income"] == 122500


def test_rented_house_interest_in_the_new_regime(run):
    assert run(RENTED, regime="new")["income"] == -54000


def test_the_30000_limit(run):
    assert run(OWN, limit30=True)["interest"] == 30000


def test_two_own_houses_share_one_limit(run):
    assert run(OWN, other=150000)["interest"] == 50000


def test_interest_before_completion_is_inside_the_limit(run):
    assert run(OWN, interest=150000, preInterest=80000)["interest"] == 200000


def test_expected_rent_and_vacancy(run):
    assert run(NO_LOAN, expected=360000)["gross"] == 360000
    assert run(NO_LOAN, expected=360000, vacant=True)["gross"] == 300000
    assert run(NO_LOAN, type="deemed", rent="", expected=200000)["gross"] == 200000


def test_joint_owner(run):
    r = run(NO_LOAN, share=50, owners=[{"name": "Demo Owner", "pan": "AAAPO0000C", "share": 50}])
    assert (r["owned"], r["income"], r["errors"]) == (140000, 98000, [])


def test_old_rent_received(run):
    assert run(ASHA, arrears=100000)["income"] == 70000


def test_errors(run):
    has_error(run({"regime": "new"}), "address")
    has_error(run(ASHA, pin="12"), "PIN")
    has_error(run(NO_LOAN, rent=""), "rent for the year")
    has_error(run(NO_LOAN, unrealised=400000), "Unpaid rent")
    has_error(run(OWN, loans=[]), "add the lender")
    has_error(run(OWN, interest=230000), "add up to")
    has_error(run(NO_LOAN, share=50), "100%")
    has_error(run(NO_LOAN, share=50, owners=[{"name": "X", "pan": "1", "share": 50}]), "name and PAN")


# ---------------------------------------------------------------- in the return

def put(comp, example, key=None, **more):
    """Add a house and save it from the window; the block and the window as it opens again."""
    x = {**example, **more}
    block = cs.insert_row(comp, key or house.BLOCKS[x["type"]][0])
    return block, save(comp, block, x)


def save(comp, block, x):
    cs.save_schedule(comp, block, {"house": x}, checked=True)
    block.refresh_from_db()
    return cs.schedule_payload(comp, block)


def turn(comp, regime):
    comp.filing_regime = regime
    comp.save(update_fields=["filing_regime"])


def total(comp, key):
    return Engine(comp).run().total(key)


def boxes(form, example):
    """What was typed, as the window has it after it was saved and opened again."""
    text = lambda v: {k: str(x) for k, x in v.items()} if isinstance(v, dict) else [text(x) for x in v] if isinstance(v, list) else v if isinstance(v, bool) else str(v)
    return {k: form[k] for k in example if k != "regime"}, {k: text(v) for k, v in example.items() if k != "regime"}


def test_asha_opens_with_her_interest_and_the_old_regime_uses_it(make_comp):
    comp = make_comp("new")
    block, got = put(comp, ASHA)
    assert got["data"]["house"]["interest"] == "180000" and got["outputs"]["form"]["income"] == 0
    assert total(comp, "house_property") == 0
    assert Engine(comp, regime="old").run().total("house_property") == -180000  # the comparison of the two regimes
    turn(comp, "old")
    assert cs.schedule_payload(comp, block)["outputs"]["form"]["interest"] == 180000


def test_both_houses_under_the_old_regime(make_comp):
    comp = make_comp("old")
    salaried(comp)
    put(comp, OWN), put(comp, RENTED)
    r = Engine(comp).run()
    assert [r.total(k) for k in ("sop_income", "letout_income", "house_property")] == [-200000, -54000, -254000]
    assert (-r.total("hp_setoff"), r.total("hp_loss_cf")) == (200000, 54000)
    turn(comp, "new")
    r = Engine(comp).run()
    assert (r.total("house_property"), r.total("hp_setoff")) == (-54000, 0)  # nothing against the salary


EVERYTHING = {**RENTED, "expected": 280000, "unrealised": 12000, "tenant": "K Mohan", "tenantPan": "ABCPT1234M", "vacant": True, "preInterest": 7000, "arrears": 9000, "share": 60, "owner": "spouse",
              "completed": "2020-03-31", "owners": [{"name": "Demo Owner", "pan": "AAAPO0000C", "share": 25}, {"name": "Demo Two", "pan": "AAAPO0001C", "share": 15}],
              "loans": [{**RENTED["loans"][0], "interest": 150000}, {"type": "other", "name": "Demo Uncle", "account": "L-2", "date": "2022-01-05", "amount": 900000, "balance": 0, "interest": 100000}]}


def test_every_box_is_the_same_after_opening_again(make_comp):
    comp = make_comp("old")
    _, got = put(comp, EVERYTHING)
    now, typed = boxes(got["data"]["house"], EVERYTHING)
    assert now == typed
    sheet, form = Engine(comp).run(), got["outputs"]["form"]
    assert [sheet.total(k) for k in ("lo_nav", "lo_std", "lo_interest", "lo_arrears", "lo_income")] == [form[k] for k in ("owned", "repairs", "interest", "arrearsTaxed", "income")]


@pytest.mark.parametrize("example", [ASHA, OWN, {**NO_LOAN, "type": "deemed", "rent": "", "expected": 200000, "arrears": 1000}, {**ASHA, "arrears": 100000}])
def test_the_sheet_says_what_the_window_says(make_comp, example):
    comp = make_comp(example["regime"])
    _, got = put(comp, example)
    assert total(comp, "house_property") == got["outputs"]["form"]["income"]
    now, typed = boxes(got["data"]["house"], example)
    assert now == typed


def test_errors_stop_saving_and_nothing_is_stored(make_comp):
    comp = make_comp("old")
    block = cs.insert_row(comp, "letout")
    with pytest.raises(BusinessRuleError, match="Fix 4 items marked in red"):
        save(comp, block, {"type": "let", "address": "", "city": "", "state": "", "pin": "", "rent": ""})
    with pytest.raises(BusinessRuleError, match="Fix 1 item marked in red"):
        save(comp, block, {**RENTED, "loans": []})
    assert not block.child_rows.exists() and not ScheduleData.objects.filter(row=block).exists()


def test_a_house_changes_its_type(make_comp):
    comp = make_comp("old")
    block, _ = put(comp, RENTED)
    got = save(comp, block, {**RENTED, "type": "self"})
    assert block.sheet_node.key == "sop" and total(comp, "house_property") == -200000 and total(comp, "lo_gav") == 0
    assert got["data"]["house"]["rent"] == "300000"  # kept, should the house be let again
    got = save(comp, block, {**got["data"]["house"], "type": "let"})
    assert block.sheet_node.key == "letout" and total(comp, "house_property") == -54000


def test_a_third_self_occupied_house_is_refused(make_comp):
    comp = make_comp("old")
    put(comp, OWN), put(comp, ASHA)
    block, _ = put(comp, NO_LOAN)
    has_error(cs.preview_schedule(comp, block, {"house": {**OWN}})["form"], "already has 2 self-occupied houses")
    with pytest.raises(BusinessRuleError, match="marked in red"):
        save(comp, block, OWN)
    assert block.sheet_node.key == "letout"


def test_the_second_self_occupied_house_gets_what_the_limit_leaves(make_comp):
    comp = make_comp("old")
    one = {**OWN, "interest": 150000, "loans": [{**OWN["loans"][0], "interest": 150000}]}
    first, a = put(comp, one)
    second, b = put(comp, OWN)
    assert (a["outputs"]["form"]["interest"], b["outputs"]["form"]["interest"]) == (150000, 50000)
    assert "after your other self-occupied house" in b["outputs"]["form"]["notes"][0]["text"]
    save(comp, first, {**one, "interest": 20000, "loans": [{**one["loans"][0], "interest": 20000}]})  # the other house changes
    assert cs.schedule_payload(comp, second)["outputs"]["form"]["interest"] == 180000 and total(comp, "house_property") == -200000


def test_dates_that_call_for_the_low_limit_are_pointed_out(make_comp):
    comp = make_comp("old")
    block, got = put(comp, OWN)
    says = lambda **more: any("Tick it under Loan details" in n["text"] for n in cs.preview_schedule(comp, block, {"house": {**OWN, **more}})["form"]["notes"])
    assert not says() and not says(completed="2025-05-01")  # five years from the end of the loan year
    assert says(completed="2026-05-01") and says(loans=[{**OWN["loans"][0], "date": "1999-03-31"}])
    assert not says(limit30=True, completed="2026-05-01")


def test_houses_entered_before_the_window_open_with_their_figures(make_comp):
    comp = make_comp("old")
    old = cs.insert_row(comp, "letout")
    cs.save_schedule(comp, old, {"address": "2/605, Raj Building", "city": "Mysuru", "state": "15", "pin": "570001", "share_pct": 50, "vacant_months": 2, "co_owners": [{"name": "B Rao", "pan": "AAAPO0000C", "share": 50}]})
    at = lambda key, b: cs.get_schedule_row(comp, None, key, b.id)
    cs.save_schedule(comp, at("lo_gav", old), {"items": [{"kind": "actual_rent", "amount": 240000}, {"kind": "municipal_value", "amount": 200000}, {"kind": "fair_rent", "amount": 260000}, {"kind": "standard_rent", "amount": 250000}]})
    cs.save_schedule(comp, at("lo_interest", old), {"loans": [{"kind": "acquisition", "lender": "HDFC Bank", "lender_kind": "B", "account": "HL-1", "sanctioned_on": "2019-06-01", "loan": 900000, "outstanding": 500000,
                                                               "interest": 40000, "preconstruction": 50000}], "completed_on": "2023-05-01"})
    before = total(comp, "house_property")
    form = cs.schedule_payload(comp, old)["data"]["house"]
    assert {k: form[k] for k in ("rent", "expected", "interest", "preInterest", "share", "completed", "city")} == {
        "rent": "240000", "expected": "250000", "interest": "40000", "preInterest": "10000", "share": "50", "completed": "2023-05-01", "city": "Mysuru"}
    assert form["loans"][0]["account"] == "HL-1" and form["owners"][0]["name"] == "B Rao"
    save(comp, old, form)
    assert total(comp, "house_property") == before
    kinds = {i["kind"] for i in ScheduleData.objects.get(row=at("lo_gav", old)).data["items"]}
    assert kinds == {"actual_rent", "municipal_value", "fair_rent", "standard_rent"} and old.meta["vacant_months"] is not None  # what the window does not show is kept
    typed = cs.insert_row(comp, "sop")
    cs.apply_changes(comp, [{"node_key": "sop_interest", "block_row_id": typed.id, "value": "90000"}])
    assert cs.schedule_payload(comp, typed)["data"]["house"]["interest"] == "90000"


def test_a_figure_typed_on_the_sheet_reaches_the_window(make_comp):
    comp = make_comp("old")
    block, _ = put(comp, RENTED)
    cs.apply_changes(comp, [{"node_key": "lo_gav", "block_row_id": block.id, "value": "360000"}, {"node_key": "lo_municipal", "block_row_id": block.id, "value": "5000"}])
    form = cs.schedule_payload(comp, block)["data"]["house"]
    assert (form["rent"], form["municipal"], form["interest"], form["loans"][0]["account"]) == ("360000", "5000", "250000", "DEMO0002")


def test_the_return_asks_for_the_loan_once_the_regime_turns(make_comp):
    comp = make_comp("new")
    put(comp, ASHA)
    codes = lambda: [i["code"] for i in cs.recalculate(comp)["issues"] if not i["resolved"]]
    assert "HP001" not in codes()
    turn(comp, "old")
    assert "HP001" in codes()


# ---------------------------------------------------------------- the return file

def houses(comp):
    e = Engine(comp)
    return itr1.build(comp, e, e.run(), answers(comp))[0]["ITR"]["ITR1"]["ITR1_IncomeDeductions"]["PropertyDetails"]


def test_the_return_file(make_comp):
    comp = make_comp("old")
    salaried(comp, "2400000", "300000")
    put(comp, OWN, preInterest=5000), put(comp, {**EVERYTHING, "vacant": False, "expected": ""})
    assert all("PropertyDetails" not in str(e["path"]) for e in lists(comp)["errors"])
    own, let = houses(comp)
    assert own["ifLetOut"] == "S" and own["Rentdetails"]["IntOnBorwCap"] == 200000
    assert own["Rentdetails"]["Section24B"]["TotalInterestUs24B"] == 200000 == sum(x["InterestUs24B"] for x in own["Rentdetails"]["Section24B"]["Section24BDtls"])
    r = let["Rentdetails"]
    assert (r["AnnualLetableValue"], r["RentNotRealized"], r["LocalTaxes"], r["TotalUnrealizedAndTax"], r["BalanceALV"]) == (300000, 12000, 20000, 32000, 268000)
    assert (r["AnnualOfPropOwned"], r["ThirtyPercentOfBalance"], r["IntOnBorwCap"], r["ArrearsUnrealizedRentRcvd"]) == (160800, 48240, 257000, 6300)
    assert r["Section24B"]["TotalInterestUs24B"] == 257000 and [x["LoanTknFrom"] for x in r["Section24B"]["Section24BDtls"]] == ["B", "I"]
    assert r["IncomeOfHP"] == 160800 - 48240 - 257000 + 6300 == total(comp, "lo_income")
    assert let["PropertyOwner"] == "SP" and let["AsseseeShareProperty"] == 60 and [o["PercentShareProperty"] for o in let["CoOwners"]] == [25, 15]
    assert let["TenantDetails"][0]["PANofTenant"] == "ABCPT1234M" and let["AddressDetailWithZipCode"]["StateCode"] == "19"
