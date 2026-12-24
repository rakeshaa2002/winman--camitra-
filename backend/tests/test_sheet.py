"""The computation sheet end to end: rows in, engine, tax ladder out."""
import datetime as dt
from decimal import Decimal

import pytest

from apps.computation import services as cs
from apps.computation.engine import SheetDef
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client
from apps.taxrules.services import RuleSet
from conftest import add_pension, employer_block, run, salary_route

D = Decimal


def test_sheet_schema_is_valid(db):
    sheet = SheetDef("2026-27", "INDIVIDUAL", RuleSet("2026-27"))
    keys = [n.key for n in sheet.order]
    # statutory order: heads before GTI, GTI before Chapter VI-A, VI-A before total income
    assert keys.index("salaries") < keys.index("gti") < keys.index("via_total") < keys.index("total_income")
    assert keys.index("total_income") < keys.index("tax_normal") < keys.index("balance_payable")


def test_standard_deduction_once_across_two_employers(make_comp):
    comp = make_comp("new")
    add_pension(comp, 400000, 1)
    add_pension(comp, 400000, 2)
    r = run(comp)
    assert r.total("total_salary") == D(800000)
    assert r.total("std_deduction") == D(75000)
    assert r.total("salaries") == D(725000)
    assert run(comp, "old").total("std_deduction") == D(50000)


def test_standard_deduction_limited_to_salary(make_comp):
    comp = make_comp("new")
    add_pension(comp, 50000)
    r = run(comp)
    assert r.total("std_deduction") == D(50000)
    assert r.total("salaries") == 0


@pytest.mark.parametrize("salary, ti, rebate, tax_after_rebate, cess", [
    (1275000, 1200000, 60000, 0, 0),           # full rebate at 12 lakh
    (1285000, 1210000, 51500, 10000, 400),     # marginal relief: tax limited to the 10,000 above 12 lakh
    (1350000, 1275000, 0, 71250, 2850),        # past the marginal relief band
])
def test_87a_new_regime(make_comp, salary, ti, rebate, tax_after_rebate, cess):
    comp = make_comp("new")
    add_pension(comp, salary)
    r = run(comp)
    assert r.total("total_income") == D(ti)
    assert r.total("rebate_87a") == D(rebate)
    assert r.total("tax_after_rebate") == D(tax_after_rebate)
    assert r.total("cess") == D(cess)


def test_87a_old_regime(make_comp):
    comp = make_comp("old")
    add_pension(comp, 550000)  # TI 5,00,000: tax 12,500 fully rebated
    r = run(comp)
    assert r.total("total_income") == D(500000)
    assert r.total("rebate_87a") == D(12500)
    assert r.total("tax_on_total_income") == 0


def test_total_income_rounded_288a(make_comp):
    comp = make_comp("new")
    pension = add_pension(comp, D("1385004.50"))  # 13,10,004.50 -> 13,10,000
    r = run(comp)
    assert r.total("total_income") == D(1310000)
    cs.apply_changes(comp, [{"row_id": pension.id, "value": "1385005.00"}])  # 13,10,005.00 -> 13,10,010
    assert run(comp).total("total_income") == D(1310010)


def test_senior_old_regime_basic_exemption(firm, preparer):
    senior = Client.objects.create(firm=firm, name="Suresh", pan="AFKPS1234Q", date_of_birth=dt.date(1966, 4, 1))
    comp = cs.create_computation(firm, senior, "2026-27", "old", preparer)
    add_pension(comp, 1050000)  # TI 10,00,000 (senior): 10,000 + 1,00,000 = 1,10,000 + cess 4,400
    r = run(comp)
    assert r.total("tax_normal") == D(110000)
    assert r.total("tax_on_total_income") == D(114400)


def test_new_regime_example_with_tds_refund(make_comp):
    comp = make_comp("new")
    add_pension(comp, 1515000)
    block = employer_block(comp)
    cs.set_row_value(comp, "tds_salary", block, D(110000))
    r = run(comp)
    assert r.total("total_income") == D(1440000)
    assert r.total("tax_on_total_income") == D(99840)
    assert r.total("tds_tcs") == D(110000)
    assert r.total("interest_234b") == 0 and r.total("interest_234c") == 0
    assert r.total("balance_payable") == D(-10160)


def test_professional_tax_old_regime_only(make_comp):
    comp = make_comp("old")
    add_pension(comp, 1000000)
    cs.set_row_value(comp, "pt_employer", employer_block(comp), D(2500))
    assert run(comp, "old").total("salaries") == D(947500)
    assert run(comp, "new").total("salaries") == D(925000)


def test_a_type_is_picked_once_per_block(make_comp):
    comp = make_comp()
    block = employer_block(comp)
    offered = lambda: [o["key"] for i in walk(cs.recalculate(comp)["tree"]) if i["type"] == "picker" and i["key"] == "employer" for o in i["options"]]
    a = cs.insert_row(comp, "sal_detail", block.id)
    assert "sal_detail" not in offered()
    with pytest.raises(BusinessRuleError, match="already added"):
        cs.insert_row(comp, "sal_detail", block.id)
    cs.delete_row(comp, a.id)
    assert "sal_detail" in offered()
    cs.insert_row(comp, "sal_detail", cs.add_block(comp, "employer").id)  # each employer has its own
    cs.insert_row(comp, "sal_detail", block.id)


def walk(items):
    for i in items:
        yield i
        yield from walk(i["children"])


def test_computed_rows_cannot_be_typed(make_comp):
    comp = make_comp()
    with pytest.raises(BusinessRuleError):
        cs.apply_changes(comp, [{"node_key": "gti", "value": "100"}])
    with pytest.raises(BusinessRuleError):
        cs.apply_changes(comp, [{"node_key": "pt_employer", "value": "1.234", "block_row_id": employer_block(comp).id}])


def test_change_is_audited_and_audit_is_append_only(make_comp):
    comp = make_comp()
    row = add_pension(comp, 100000)
    cs.apply_changes(comp, [{"row_id": row.id, "value": "120000"}])
    log = AuditLog.objects.filter(model="computation.ComputationRow", record_id=str(row.id), field="value").order_by("id")
    assert [x.new_value for x in log][-1] in ("120000.00", "120000")
    entry = log.last()
    entry.note = "tampered"
    with pytest.raises(Exception):
        entry.save()
    with pytest.raises(Exception):
        entry.delete()


def test_monthly_table_and_form16_routes_agree(make_comp):
    """The same salary entered month by month in one employer and as Form 16 in another gives the same head total."""
    comp = make_comp("new")
    b1 = employer_block(comp, 1)
    b2 = employer_block(comp, 2)
    m_row = cs.insert_row(comp, "sal_monthly", b1.id)
    months = [{"basic": "60000", "da": "0", "hra": "0", "other_allowances": "40000", "perquisites": "0", "pf_deducted": "0",
               "professional_tax": "0", "tds": "5000", "rent_paid": "0", "city": ""} for _ in range(12)]
    cs.save_schedule(comp, m_row, {"months": months})
    f_row = salary_route(comp, "sal_form16", b2)
    cs.save_schedule(comp, f_row, {"s17_1": "1200000", "tds": "60000"}, source="F16")
    r = run(comp)
    assert r.row_values[m_row.id] == r.row_values[f_row.id] == D(1200000)
    assert r.total("tds_tcs") == D(120000)


def test_locked_computation_refuses_changes(make_comp, reviewer):
    comp = make_comp()
    row = add_pension(comp, 100000)
    comp.status = "approved"
    comp.save()
    with pytest.raises(BusinessRuleError):
        cs.apply_changes(comp, [{"row_id": row.id, "value": "1"}])


def test_whole_payload_builds(make_comp):
    comp = make_comp()
    add_pension(comp, 900000)
    payload = cs.recalculate(comp)
    assert payload["tree"] and payload["totals"]["total_income"] == "825000.00"
    labels = [i["label"] for i in payload["tree"]]
    assert labels.index("Gross Total Income") < labels.index("Deductions under Chapter VI-A")
