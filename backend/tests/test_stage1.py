"""Tax ladder, 234C schedule, s.71(3A), PF interest, visible rounding, figures typed over, one-line rules.
Expected figures are worked out by hand from the Act (AY 2026-27) in the comments."""
import datetime as dt
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.computation import services as cs
from apps.computation.engine import Engine
from apps.computation.models import ComputationRow, SheetNode
from apps.core import statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.documents.models import ValidationResult
from apps.documents.services import acknowledge
from apps.taxrules.models import TaxYearParam
from conftest import add_pension, employer_block, on_itr1, run
from test_status_axis import AY, drawn, new_return, put, walk  # noqa: F401  (new_return is a fixture)

D = Decimal


def advance(comp, *payments):
    row = cs.get_schedule_row(comp, node_key="advance_tax")
    cs.save_schedule(comp, row, {"items": [{"kind": "jun", "date": day, "amount": str(amt)} for day, amt in payments]})


def tds(comp, amount):
    row = cs.get_schedule_row(comp, node_key="tds_tcs")
    cs.save_schedule(comp, row, {"entries": [{"tan": "BLRI01234A", "name": "A Bank", "section": "194A", "income": "0", "tds": str(amount)}]})


def table(comp, node="interest_234c"):
    s = cs.statement(comp, node)
    return s, {r["label"]: r["values"] for r in s["rows"]}


def money(values):
    return [None if v is None else D(v) for v in values]


def salary_20_lakh(make_comp):
    """New regime: 20,75,000 - 75,000 = 20,00,000. Tax 20,000 + 40,000 + 60,000 + 80,000 = 2,00,000; with cess 2,08,000."""
    comp = make_comp("new")
    add_pension(comp, 2075000)
    return comp


# ---------------------------------------------------------------- 1. the ladder
def test_ladder_reconciles_line_by_line(make_comp):
    comp = salary_20_lakh(make_comp)
    tds(comp, 10000)
    comp.expected_filing_date = dt.date(2026, 7, 20)
    comp.save()
    payload, rows, _ = drawn(comp)
    v = lambda k: D(rows[k]["value"] or 0)
    assert v("net_tax_liability") == 208000 and v("tds_tcs") == 10000 and not v("advance_tax")
    assert v("total_prepaid") == v("tds_tcs") + v("advance_tax") == 10000
    assert v("balance_tax") == v("net_tax_liability") - v("total_prepaid") == 198000
    # 234B: 1,98,000 x 1% x 4 months (April to July). 234C: 29,700 / 89,100 / 1,48,500 at 3%, 1,98,000 at 1%
    assert v("interest_234a") == 0 and v("interest_234b") == 7920
    assert v("interest_234c") == 29700 * D("0.03") + 89100 * D("0.03") + 148500 * D("0.03") + 1980
    assert v("net_tax_payable") == v("balance_tax") + v("interest_234a") + v("interest_234b") + v("interest_234c") + v("fee_234f")
    assert v("balance_payable") == 215920 and v("net_tax_payable") == D("215919")
    order = [i["key"] for i in payload["tree"]]
    want = ["net_tax_liability", "tds_tcs", "advance_tax", "total_prepaid", "balance_tax", "interest_234a", "interest_234b", "interest_234c", "fee_234f",
            "net_tax_payable", "sa_tax", "balance_payable"]
    assert [k for k in order if k in want] == want
    assert [rows[k]["label"] for k in ("total_prepaid", "balance_tax", "net_tax_payable")] == ["Total prepaid taxes", "Balance Tax", "Net tax payable"]
    assert [(c["label"], c["value"]) for c in rows["balance_payable"]["children"]] == [("Before rounding u/s 288B", "215919.00")]


# ---------------------------------------------------------------- 2. interest u/s 234C
def test_234c_no_interest_for_june_and_september_at_13_and_37_percent(make_comp):
    comp = salary_20_lakh(make_comp)
    advance(comp, ("2025-06-15", 27040), ("2025-09-15", 49920))  # 13% and, together, 37% of 2,08,000
    s, t = table(comp)
    assert s["columns"] == ["15-Jun", "15-Sep", "15-Dec", "15-Mar", "Final"]
    assert [r["label"] for r in s["rows"]] == ["Total income", "Tax at normal rates", "Tax at special rates", "Total income tax", "Surcharge", "Cess", "Net tax",
        "TDS / TCS", "Balance tax", "Advance tax %", "Minimum advance tax %", "Advance tax payable", "Advance tax paid", "Shortfall", "Interest", "Total interest"]
    assert t["Advance tax %"] == ["15", "45", "75", "100", "100"] and t["Minimum advance tax %"] == ["12", "36", "75", "100", "100"]
    assert money(t["Balance tax"]) == [208000] * 5
    assert money(t["Advance tax payable"]) == [31200, 93600, 156000, 208000, 208000]
    assert money(t["Advance tax paid"]) == [27040, 76960, 76960, 76960, 76960]
    assert money(t["Shortfall"]) == [4160, 16640, 79040, 131040, 131040]
    # December: 79,000 x 1% x 3; March: 1,31,000 x 1% x 1
    assert money(t["Interest"]) == [0, 0, 2370, 1310, None]
    assert money(t["Total interest"]) == [None] * 4 + [3680] and run(comp).total("interest_234c") == 3680
    assert any(n.startswith("15-Jun: at least 12%") for n in s["notes"]) and any(n.startswith("15-Sep: at least 36%") for n in s["notes"])
    assert "Income with no date recorded is taken to have arisen before the first instalment" in " ".join(s["notes"])


def test_234c_percentages_come_from_the_rate_table(make_comp):
    comp = salary_20_lakh(make_comp)
    advance(comp, ("2025-06-15", 27040), ("2025-09-15", 49920))
    TaxYearParam.objects.filter(ay=AY, key="adv_tax_safe_jun").update(value=14)
    assert money(table(comp)[1]["Interest"])[0] == D("123")  # 4,160 -> 4,100 x 3%


@pytest.mark.parametrize("received, june_to_december, march, total", [
    ("2026-02-10", 208000, 234000, 936 + 2808 + 4680 + 2340),  # dividend in February: only the March instalment is on 2,34,000
    ("2026-03-20", 208000, 208000, 936 + 2808 + 4680 + 2080),  # after 15 March: in no instalment
    ("2025-05-01", 234000, 234000, 1053 + 3159 + 5265 + 2340),
    ("", 234000, 234000, 1053 + 3159 + 5265 + 2340),           # no date: the earliest instalment, the highest interest
])
def test_234c_late_dividend_is_not_charged_for_earlier_instalments(make_comp, received, june_to_december, march, total):
    comp = salary_20_lakh(make_comp)
    row = cs.insert_row(comp, "os_dividends")
    cs.save_schedule(comp, row, {"items": [{"kind": "domestic", "company": "ABC Ltd", "received_on": received, "amount": "100000"}]})
    _, t = table(comp)  # return: 21,00,000 -> 2,25,000 + cess = 2,34,000
    assert money(t["Balance tax"]) == [june_to_december] * 3 + [march, 234000]
    assert run(comp).total("interest_234c") == total


def test_234c_late_capital_gain_and_rebate(make_comp):
    comp = salary_20_lakh(make_comp)
    row = cs.get_schedule_row(comp, node_key="ltcg_112a")
    cs.save_schedule(comp, row, {"scrips": [{"kind": "equity", "name": "XYZ", "acquired": "2020-01-10", "transferred": "2025-10-01", "sale": "425000", "cost": "100000"}]})
    _, t = table(comp)  # 3,25,000 - 1,25,000 = 2,00,000 at 12.5% = 25,000, from December on
    assert money(t["Tax at special rates"]) == [0, 0, 25000, 25000, 25000]
    assert run(comp).total("interest_234c") == 936 + 2808 + 5265 + 2340


def test_234c_income_that_ends_the_rebate(make_comp):
    comp = make_comp("new")
    add_pension(comp, 1275000)  # 12,00,000: tax 60,000, all of it rebate
    row = cs.insert_row(comp, "os_dividends")
    cs.save_schedule(comp, row, {"items": [{"kind": "domestic", "company": "ABC", "received_on": "2026-01-05", "amount": "100000"}]})
    _, t = table(comp)  # 13,00,000: 75,000 + cess = 78,000, no rebate
    assert money(t["Less: Rebate u/s 87A"]) == [60000, 60000, 60000, 0, 0] and money(t["Balance tax"]) == [0, 0, 0, 78000, 78000]
    assert run(comp).total("interest_234c") == 780


def test_234c_presumptive_income_has_one_instalment(new_return):
    comp = new_return("FIRM")
    put(comp, biz_44ad=1000000)  # 30% + cess = 3,12,000, due by 15 March only
    s, t = table(comp)
    assert t["Advance tax %"] == ["0", "0", "0", "100", "100"] and run(comp).total("interest_234c") == 3120
    assert any("44AD" in n for n in s["notes"])


def test_234c_says_why_there_is_none(make_comp, new_return):
    comp = make_comp("new")
    add_pension(comp, 900000)
    s, t = table(comp)
    assert s["notes"][0].startswith("No interest: the tax after TDS / TCS is below Rs 10,000") and money(t["Interest"])[:4] == [0] * 4
    with pytest.raises(BusinessRuleError, match="has no schedule"):
        cs.statement(comp, "cess")


# ---------------------------------------------------------------- 3. loss from house property
def letout_loss(comp, interest, salary=1550000):
    add_pension(comp, salary)
    block = cs.insert_row(comp, "letout")
    cs.apply_changes(comp, [{"node_key": "lo_interest", "block_row_id": block.id, "value": str(interest)}])


def test_let_out_loss_above_two_lakh(make_comp):
    comp = make_comp("old")
    letout_loss(comp, 350000)
    on_itr1(comp)
    payload, rows, _ = drawn(comp)
    row = rows["hp_setoff_disallowed"]
    assert row["label"] == "House property loss - current year set off not allowed - s.71(3A)" and row["value"] == "150000.00"
    assert [c["value"] for c in row["children"]] == ["350000.00", "200000.00", "200000.00"]  # the loss, the cap, what is set off
    assert rows["house_property"]["value"] == "-350000.00" and rows["hp_loss_cf"]["value"] == "150000.00"
    assert rows["gti"]["value"] == "1300000.00"  # 15,00,000 - 2,00,000
    assert "ITR009" in {i["code"] for i in payload["issues"]}  # a loss to carry forward is not for ITR-1
    # the outer column adds up to gross total income
    assert sum(D(i["value"]) for i in walk(payload["tree"]) if i["col"] == 3 and i["value"] and i["key"] in (
        "salaries", "house_property", "hp_setoff_disallowed", "business", "capital_gains", "other_sources")) == 1300000


def test_loss_that_other_income_does_not_absorb_is_carried_forward(make_comp):
    comp = make_comp("old")
    letout_loss(comp, 350000, salary=170000)  # 1,20,000 of salary income after the standard deduction
    r = run(comp)
    assert r.total("hp_setoff_disallowed") == 150000 and r.total("gti") == 0 and r.total("hp_loss_cf") == 230000


def test_self_occupied_interest_above_the_limit_is_not_a_loss(make_comp):
    """s.24(b), second proviso, stops at 2,00,000. The other 1,50,000 never becomes a loss, so s.71(3A) has nothing to
    disallow and s.71B nothing to carry forward."""
    comp = make_comp("old")
    add_pension(comp, 1550000)
    block = cs.insert_row(comp, "sop")
    cs.apply_changes(comp, [{"node_key": "sop_interest", "block_row_id": block.id, "value": "350000"}])
    payload, rows, _ = drawn(comp)
    lines = {c["label"]: c["value"] for c in rows["sop_interest_allowed"]["children"]}
    assert rows["sop_interest_allowed"]["value"] == "-200000.00" and rows["gti"]["value"] == "1300000.00"
    assert lines["Interest on self-occupied property"] == "350000.00" and lines["Not allowed. It is not a loss, so it is not carried forward"] == "150000.00"
    assert "hp_setoff_disallowed" not in rows and "hp_loss_cf" not in rows and "ITR009" not in {i["code"] for i in payload["issues"]}


def test_new_regime_loss_is_neither_set_off_nor_carried_forward(make_comp, new_return):
    comp = make_comp("new")
    letout_loss(comp, 350000)
    payload, rows, _ = drawn(comp)
    row = rows["hp_setoff_disallowed"]
    assert row["value"] == "350000.00" and row["label"].endswith("s.115BAC(2)") and "115BAC(3)" in row["note"] and "hp_loss_cf" not in rows
    assert rows["gti"]["value"] == "1475000.00" and "ITR009" not in {i["code"] for i in payload["issues"]}
    company = new_return("DOMESTIC_CO")  # s.115BAA has no such bar: s.71(3A) applies
    put(company, biz_profit=1000000)
    block = cs.insert_row(company, "letout")
    cs.apply_changes(company, [{"node_key": "lo_interest", "block_row_id": block.id, "value": "350000"}])
    r = run(company)
    assert (r.total("hp_setoff_disallowed"), r.total("hp_loss_cf"), r.total("gti")) == (150000, 150000, 800000)


# ---------------------------------------------------------------- 4. interest on provident fund contributions
def test_pf_interest_rows(make_comp, new_return):
    comp = make_comp("new")
    add_pension(comp, 1075000)
    slot = next(i for i in walk(cs.recalculate(comp)["tree"]) if i["type"] == "picker" and i["key"] == "pf_interest")
    assert [o["label"] for o in slot["options"]] == [f"Interest on PF contribution - {n} proviso to s.10({c})" for n in ("first", "second") for c in (11, 12)]
    row = cs.insert_row(comp, "pf_10_12_1")
    cs.apply_changes(comp, [{"row_id": row.id, "value": "4500"}])
    payload, rows, offered = drawn(comp)
    assert rows["salaries"]["value"] == "1004500.00"  # 10,75,000 - 75,000 + 4,500: no standard deduction on it
    assert "pf_10_12_1" not in offered and {"pf_10_11_1", "pf_10_11_2", "pf_10_12_2"} <= offered and rows["pf_10_12_1"]["deletable"]
    cs.delete_row(comp, row.id)
    assert run(comp).total("salaries") == 1000000
    for status in ("HUF", "FIRM", "DOMESTIC_CO", "FOREIGN_CO"):
        with pytest.raises(BusinessRuleError, match="Only an individual can have a salary"):
            cs.insert_row(new_return(status), "pf_10_12_1")


def test_pf_interest_working_under_rule_9d(make_comp):
    comp = make_comp("new")
    row = cs.insert_row(comp, "pf_10_12_1")
    data = {"opening": "100000", "rate": "12", "months": [{"own": "30000"}] * 12}
    # 3,60,000 paid; above 2,50,000 from December: the account opens Jan 20,000, Feb 50,000, Mar 80,000 besides 1,00,000 all year
    # (12 x 1,00,000 + 1,50,000) x 12% / 12 = 13,500
    cs.save_schedule(comp, row, data)
    row.refresh_from_db()
    assert row.value == 13500
    no_employer = cs.insert_row(comp, "pf_10_12_2")
    cs.save_schedule(comp, no_employer, data)  # limit 5,00,000: nothing above it, only the opening balance bears interest
    no_employer.refresh_from_db()
    assert no_employer.value == 12000
    cs.save_schedule(comp, row, {**data, "interest": "13100"})  # the fund's own figure is used where there is one
    row.refresh_from_db()
    assert row.value == 13100


# ---------------------------------------------------------------- 5. rounding
def test_total_income_before_and_after_rounding(make_comp):
    comp = make_comp("new")
    add_pension(comp, "1075004.60")
    payload, rows, _ = drawn(comp)
    keys = [i["key"] for i in payload["tree"]]
    assert keys.index("total_income") == keys.index("total_income_exact") + 1
    assert (rows["total_income_exact"]["label"], rows["total_income_exact"]["value"]) == ("Total Income", "1000004.60")
    assert (rows["total_income"]["label"], rows["total_income"]["value"]) == ("Total income (rounded u/s 288A)", "1000000.00")


# ---------------------------------------------------------------- 6. a figure typed over a computed one
def over(comp, key, value, block=None):
    return cs.apply_changes(comp, [{"node_key": key, "block_row_id": block, "value": value}])


def pending(comp, code="OVR001"):
    return [i for i in cs.recalculate(comp)["issues"] if i["code"] == code and not i["resolved"]]


def test_typed_over_figure_is_marked_and_reported(make_comp):
    comp = make_comp("new")
    add_pension(comp, 1575000)
    row, = over(comp, "std_deduction", "50000")
    payload, rows, _ = drawn(comp)
    cell = rows["std_deduction"]
    assert (cell["value"], cell["computed"], cell["source"], cell["overridden"], cell["row_id"]) == ("50000.00", "75000.00", "MANUAL", True, row.id)
    assert rows["salaries"]["value"] == "1525000.00"  # everything below follows the typed figure
    issue, = [i for i in payload["issues"] if i["code"] == "OVR001"]
    assert issue["severity"] == "warning" and issue["message"] == "Less: Standard deduction u/s 16(ia): computed 75,000; entered 50,000. Is the entered figure right?"
    assert issue["affected"][0]["row_id"] == row.id
    untouched = rows["cess"]
    assert untouched["can_type_over"] and not untouched.get("overridden") and untouched["source"] is None
    assert AuditLog.objects.filter(model="computation.ComputationRow", record_id=str(row.id), action="create").exists()


def test_typed_over_figure_stays_pending_until_a_reviewer_clears_it(make_comp, preparer, reviewer):
    comp = make_comp("new")
    add_pension(comp, 1575000)
    over(comp, "std_deduction", "50000")
    issue, = pending(comp)
    with pytest.raises(BusinessRuleError, match="cleared by a reviewer"):
        acknowledge(comp, preparer, issue["id"], "fine")
    with pytest.raises(BusinessRuleError, match="Write why"):
        acknowledge(comp, reviewer, issue["id"], " ")
    cs.change_status(comp, "review", preparer)
    with pytest.raises(BusinessRuleError, match="still open") as exc:
        cs.change_status(comp, "approved", reviewer)
    assert "OVR001" in {w["code"] for w in exc.value.details["warnings"]}
    acknowledge(comp, reviewer, issue["id"], "Part of the deduction was used by the other employer's return")
    assert pending(comp)[0]["acknowledged"]
    # the clearance is for that pair of figures: another amount, or another computed figure, is asked about again
    cs.change_status(comp, "draft", preparer)
    over(comp, "std_deduction", "40000")
    assert not pending(comp)[0]["acknowledged"]


def test_computed_figure_comes_back(make_comp):
    comp = make_comp("new")
    add_pension(comp, 1575000)
    for undo in (lambda r: over(comp, "std_deduction", None), lambda r: over(comp, "std_deduction", "75,000"), lambda r: cs.delete_row(comp, r.id),
                 lambda r: cs.apply_changes(comp, [{"row_id": r.id, "value": ""}])):
        row, = over(comp, "std_deduction", "50000")
        assert run(comp).total("std_deduction") == 50000
        undo(row)
        assert run(comp).total("std_deduction") == 75000 and not pending(comp)
        assert not ComputationRow.objects.filter(computation=comp, sheet_node__key="std_deduction").exists()


def test_typed_over_figure_belongs_to_its_regime(make_comp):
    comp = make_comp("new")
    add_pension(comp, 1575000)
    over(comp, "std_deduction", "60000")
    assert Engine(comp, regime="old").run().total("std_deduction") == 50000  # the comparison is not distorted
    comp.filing_regime = "old"
    comp.save()
    assert not pending(comp)
    over(comp, "std_deduction", "45000")
    assert run(comp).total("std_deduction") == 45000 and Engine(comp, regime="new").run().total("std_deduction") == 60000


def test_what_cannot_be_typed_over(make_comp):
    comp = make_comp("new")
    add_pension(comp, 1575000)
    for total in ("total_income", "total_income_exact", "gti", "balance_tax", "net_tax_payable", "tax_on_total_income", "balance_payable"):
        with pytest.raises(BusinessRuleError, match="only adds up other rows"):
            over(comp, total, "1")
    with pytest.raises(BusinessRuleError, match="only a person"):
        cs.apply_changes(comp, [{"node_key": "std_deduction", "value": "1", "source": "F16"}])
    with pytest.raises(BusinessRuleError, match="without a minus"):
        over(comp, "std_deduction", "-5")
    with pytest.raises(BusinessRuleError, match="not on this return"):
        over(comp, "group_80cce", "5")  # old regime only
    cs.change_status(comp, "review", comp.prepared_by)
    comp.status = "approved"
    comp.save()
    with pytest.raises(BusinessRuleError, match="Move it back to draft"):
        over(comp, "std_deduction", "1")


def test_typed_over_inside_a_property_and_a_minus_row(make_comp):
    comp = make_comp("old")
    add_pension(comp, 1550000)
    blocks = [cs.insert_row(comp, "letout") for _ in range(2)]
    cs.save_schedule(comp, blocks[0], {"address": "2/605, Raj Building"})
    cs.apply_changes(comp, [{"node_key": "lo_gav", "block_row_id": b.id, "value": "100000"} for b in blocks])
    over(comp, "lo_std", "20000", blocks[0].id)
    r = run(comp)
    assert [r.values[("lo_std", b.id)] for b in blocks] == [20000, 30000] and r.total("letout_income") == 150000
    assert pending(comp)[0]["message"] == "Less: Standard deduction u/s 24(a) (Let-out property 1: 2/605, Raj Building): computed 30,000; entered 20,000. Is the entered figure right?"
    cs.delete_row(comp, blocks[0].id)  # the typed figure goes with its property
    assert not pending(comp)
    sop = cs.insert_row(comp, "sop")
    cs.apply_changes(comp, [{"node_key": "sop_interest", "block_row_id": sop.id, "value": "180000"}])
    over(comp, "sop_interest_allowed", "150000")  # the row prints a minus figure; the amount is typed without the sign
    assert run(comp).total("sop_interest_allowed") == -150000
    assert pending(comp)[0]["message"].endswith("computed 1,80,000; entered 1,50,000. Is the entered figure right?")


def test_revised_return_asks_again_about_a_typed_over_figure(make_comp, preparer, reviewer):
    comp = make_comp("new")
    add_pension(comp, 1575000)
    over(comp, "std_deduction", "50000")
    acknowledge(comp, reviewer, pending(comp)[0]["id"], "agreed")
    comp.refresh_from_db()
    comp.status = "approved"
    comp.save()
    cs.change_status(comp, "filed", preparer, dt.date(2026, 7, 20), "123456789012345")
    assert comp.snapshot_totals["typed_over"] == [{"key": "std_deduction", "computed": "75000.00", "entered": "50000.00"}]
    new = cs.create_next_return(comp, "139(5)", preparer)
    assert run(new).total("std_deduction") == 50000
    issue, = pending(new)
    assert not issue["acknowledged"]


def test_typing_over_234c_and_its_schedule(make_comp):
    comp = salary_20_lakh(make_comp)
    over(comp, "interest_234c", "5000")
    r = run(comp)
    assert r.total("interest_234c") == 5000 and r.computed[("interest_234c", None)] == 936 + 2808 + 4680 + 2080
    s, t = table(comp)
    assert "Rs 5,000 was typed over it" in s["notes"][0] and money(t["Total interest"])[-1] == 10504


def test_statement_and_typing_over_the_api(make_comp, preparer):
    comp = salary_20_lakh(make_comp)
    api = APIClient()
    api.force_authenticate(preparer)
    s = api.get(f"/api/computations/{comp.id}/statement/interest_234c")
    assert s.status_code == 200 and s.data["rows"][-1]["values"][-1] == "10504.00"
    assert api.get(f"/api/computations/{comp.id}/statement/cess").status_code == 400
    r = api.post(f"/api/computations/{comp.id}/values", {"changes": [{"node_key": "cess", "value": "7000"}]}, format="json")
    cess = next(i for i in walk(r.data["tree"]) if i["key"] == "cess")
    assert r.status_code == 200 and cess["overridden"] and cess["computed"] == "8000.00"
    r = api.delete(f"/api/computations/{comp.id}/rows/{cess['row_id']}")
    assert r.status_code == 200 and next(i for i in walk(r.data["tree"]) if i["key"] == "cess")["value"] == "8000.00"


# ---------------------------------------------------------------- 7. every computed row states its rule
def test_every_computed_row_states_its_rule(new_return):
    samples = {}
    for status in statuses.ALL_STATUSES:
        comp = new_return(status)
        for regime in cs.rules_for(AY, status).regimes():
            comp.filing_regime = regime
            comp.save()
            engine = Engine(comp)
            engine.run()
            from apps.computation.labels import Labels
            labels, marked = Labels(engine.rules, regime, engine), 0
            for n in engine.sheet.nodes:
                if n.hidden or n.key in engine.sheet.absent or not engine.node_visible(n):
                    continue
                rule = labels.rule(n)
                samples[status, regime, n.key] = rule
                if n.node_type == "computed" or (n.node_type == "header" and n.formula.strip()) or n.rule_section and not n.why_unavailable(status):
                    assert rule, f"{status}/{regime}: {n.key} has no rule"
                assert "{" not in rule + labels.more(n) + labels.help(n) and "\n" not in rule and len(rule) <= 170, (n.key, rule)
                marked += bool(n.long_help)
            assert marked <= 8, f"{status}/{regime}: {marked} rows carry a '?'"
    assert samples["INDIVIDUAL", "new", "tax_112a"] == "12.5% of the excess of 112A gains over Rs 1,25,000"
    assert samples["INDIVIDUAL", "new", "d_80ccd2"] == "What each employer's salary shows, up to 14% of its Basic + DA"
    assert samples["INDIVIDUAL", "old", "d_80ccd2"] == "What each employer's salary shows, up to 10% of its Basic + DA; 14% for a government employer"
    assert samples["DOMESTIC_CO", "115BAA", "surcharge"] == "10% of the tax, whatever the income"


def test_the_rule_carries_the_figures_of_the_return(new_return):
    comp = new_return("INDIVIDUAL", "new")
    add_pension(comp, 6075000)
    comp.expected_filing_date = dt.date(2026, 9, 10)
    comp.save()
    _, rows, _ = drawn(comp)
    assert rows["surcharge"]["rule"] == "10% of the tax, because total income is above Rs 50,00,000"
    assert rows["interest_234a"]["rule"].endswith("after the due date 31-07-2026 until filing on 10-09-2026: 2 month(s)")
    assert rows["interest_234c"]["statement"] and rows["surcharge"]["more"] and not rows["cess"]["more"]


def test_only_rule_rows_can_be_typed_over(db):
    nodes = SheetNode.objects.filter(ay=AY).exclude(typed_over="")
    assert {"std_deduction", "rebate_87a", "surcharge", "cess", "interest_234a", "interest_234b", "interest_234c", "fee_234f", "group_80cce", "tax_normal"} <= {n.key for n in nodes}
    assert all(n.node_type == "computed" and n.formula and not n.hidden and n.label_style == "normal" for n in nodes)
    assert not ValidationResult.objects.filter(rule__code="OVR001").exists()
