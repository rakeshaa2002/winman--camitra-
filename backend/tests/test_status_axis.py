"""One sheet for every assessee status: which rows exist, whose rates apply, minimum tax, import authority, return chain.
The heads closed to a status and the rates of the smaller statuses are in test_statuses.py."""
import ast
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from apps.computation import services as cs
from apps.computation.engine import validate_sheet
from apps.computation.models import Computation, ComputationRow, ImportedFigure, SheetNode
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.imports import authority
from apps.taxrules.models import HeadRule, TaxYear, TaxYearParam
from apps.taxrules.services import MissingRule, RuleSet
from conftest import add_pension, employer_block, run, salary_route

D = Decimal
AY = "2026-27"
PAN = {"INDIVIDUAL": "AAAPX1111X", "HUF": "AAAHX1111X", "FIRM": "AAAFX1111X", "LLP": "AABFX1111X", "DOMESTIC_CO": "AAACX1111X", "FOREIGN_CO": "AABCX1111X",
       "AOP": "AAAAX1111X", "BOI": "AAABX1111X", "PDT": "AAATX1111X", "AOP_MMR": "AABAX1111X", "BOI_MMR": "AABBX1111X", "PDT_MMR": "AABTX1111X",
       "TRUST": "AACTX1111X", "COOP": "AACAX1111X", "LOCAL_AUTHORITY": "AAALX1111X", "AJP": "AAAJX1111X"}


@pytest.fixture
def new_return(firm, preparer):
    def make(status, regime=None, residence=None, born=dt.date(1990, 4, 1)):
        client = Client.objects.create(firm=firm, name=f"Test {status}", pan=PAN[status], assessee_status=status, date_of_birth=born,
                                       residential_status=residence or ("non_resident" if status == "FOREIGN_CO" else "resident"))
        return cs.create_computation(firm, client, AY, regime, preparer)
    return make


def walk(items):
    for i in items:
        yield i
        yield from walk(i.get("children") or [])


def drawn(comp):
    """{key: item} of every row on the sheet, and the keys its pickers offer (usable ones only)."""
    payload = cs.recalculate(comp)
    rows, offered = {}, set()
    for i in walk(payload["tree"]):
        if i["type"] == "picker":
            offered |= {o["key"] for o in i["options"] if not o["unavailable"]}
        else:
            rows.setdefault(i["key"], i)
    return payload, rows, offered


def put(comp, **figures):
    for key, value in figures.items():
        node = SheetNode.objects.get(ay=AY, key=key)
        if node.is_insertable:
            row = cs.insert_row(comp, key)
            cs.apply_changes(comp, [{"row_id": row.id, "value": str(value)}])
        else:
            cs.apply_changes(comp, [{"node_key": key, "value": str(value)}])


# ---------------------------------------------------------------- which rows exist
def test_the_sheet_is_consistent_for_every_status(db):
    assert validate_sheet(AY) == []


def test_firm_sheet(new_return):
    comp = new_return("FIRM")
    payload, rows, offered = drawn(comp)
    for key in ("employer", "std_deduction", "rebate_87a", "agri_income", "relief_89_arrears", "relief_89_commutation",
                "relief_89_compensation", "relief_89_gratuity", "biz_44b", "tax_115a", "via_80c"):
        assert key not in rows, key
    assert rows["salaries"]["closed"] and not rows["salaries"]["children"]  # a grey line with the reason
    assert not offered & {"os_family_pension", "os_minor_child", "v_ppf", "v_d1", "v_m", "v_la1", "os_revocable"}
    assert offered >= {"sop", "letout", "deemed", "os_kvp", "os_nsc", "os_other_person", "biz_44ae", "biz_firm", "v_ia", "v_g1", "v_gga"}
    assert {"biz_44ad", "biz_44ada", "biz_profit", "relief_90_91"} <= set(rows)
    assert rows["min_tax_head"]["label"] == "Alternate Minimum Tax u/s 115JC"
    assert "No income floor for a partnership firm" in rows["min_tax_head"]["note"]
    assert rows["tax_normal"]["label"] == "Tax @ 30%"
    assert payload["computation"]["regimes"] == [{"code": "normal", "label": "Normal provisions"}]


def test_domestic_company_under_115baa(new_return):
    comp = new_return("DOMESTIC_CO")
    assert comp.filing_regime == "115BAA"
    assert drawn(comp)[1]["surcharge"]["label"] == "Add: Surcharge @ 10%"  # there before any income is entered
    put(comp, biz_profit=5000000)
    payload, rows, offered = drawn(comp)
    marks = {o["key"]: o["note"] for i in walk(payload["tree"]) if i["type"] == "picker" and i["key"] == "via_slot" for o in i["options"]}
    assert {k for k, note in marks.items() if not note} == {"v_jjaa", "v_m", "v_la1a"} and len(marks) == 18  # the others: "not under s.115BAA"
    assert rows["tax_normal"]["label"] == "Tax @ 22%" and rows["surcharge"]["label"] == "Add: Surcharge @ 10%"
    assert rows["min_tax_head"]["label"] == "Minimum Alternate Tax u/s 115JB"
    assert rows["min_tax_head"]["note"].startswith("Not applicable: the company has opted for s.115BAA")
    assert "min_tax" not in rows and "mat_book_profit" not in rows
    assert "10-IC" in rows["tax_rate"]["label"]
    assert any(i["code"] == "FRM002" and "10-IC" in i["message"] for i in payload["issues"])
    r = run(comp)
    assert (r.total("tax_normal"), r.total("surcharge"), r.total("cess")) == (D(1100000), D(110000), D(48400))


def test_foreign_company_sheet(new_return):
    comp = new_return("FOREIGN_CO")
    put(comp, os_115a=1000000, biz_44bb=4000000)
    _, rows, offered = drawn(comp)
    assert {"biz_44b", "biz_44bb", "biz_44bba", "biz_44bbb", "biz_44da"} <= set(rows)
    assert rows["tax_115a"]["label"] == "Tax on royalty / FTS u/s 115A @ 20%" and rows["tax_115a"]["value"] == "200000.00"
    assert rows["tax_normal"]["label"] == "Tax @ 35%" and rows["tax_normal"]["value"] == "1400000.00"
    assert "Explanation 4" in rows["min_tax_head"]["note"] and "min_tax" not in rows
    assert "os_revocable" in offered and not offered & {"os_kvp", "os_nsc", "os_other_person", "biz_44ae"}
    assert "biz_44ad" not in rows


@pytest.mark.parametrize("status, income, surcharge", [
    ("FOREIGN_CO", 10000000, 0), ("FOREIGN_CO", 50000000, 350000), ("FOREIGN_CO", 200000000, 3500000),
    ("FIRM", 10000000, 0), ("FIRM", 50000000, 1800000),
    ("FIRM", 10100000, 70000),  # marginal relief: tax rises by 30,000, so 70,000 of the extra 1,00,000 is left for surcharge
    ("DOMESTIC_CO", 100000, 2200),
])
def test_surcharge_bands(new_return, status, income, surcharge):
    comp = new_return(status)
    put(comp, biz_profit=income)
    assert run(comp).total("surcharge") == D(surcharge)


def test_huf_has_no_rebate_and_no_senior_relief(new_return):
    old = dt.date(1940, 4, 1)  # an HUF formed 85 years ago is not a super senior citizen
    comp = new_return("HUF", "old", born=old)
    put(comp, os_interest=500000)
    _, rows, offered = drawn(comp)
    assert "rebate_87a" not in rows and rows["salaries"]["closed"] and "relief_89_arrears" not in rows
    assert {"sop", "v_ppf", "v_d1"} <= offered and "v_ccc" not in offered
    assert run(comp).total("tax_on_total_income") == D(13000)  # 12,500 + cess, and no rebate
    comp.filing_regime = "new"
    comp.save()
    assert run(comp).total("tax_normal") == D(5000)
    assert drawn(comp)[1]["min_tax_head"]["note"].startswith("Not applicable: income is taxed u/s 115BAC")


def test_a_row_that_never_applies_cannot_be_forced_in(new_return):
    comp = new_return("FIRM")
    for key in ("d_80c", "agri_income", "biz_44b"):
        with pytest.raises(BusinessRuleError, match="never applies to a partnership firm"):
            put(comp, **{key: 1})
    with pytest.raises(BusinessRuleError, match="'Income from Salaries' is not available for a partnership firm. Only an individual can have a salary."):
        put(comp, sal_form16=1)
    assert not ComputationRow.objects.filter(computation=comp, sheet_node__key="employer").exists()


def test_regimes_come_from_the_rate_table(new_return):
    with pytest.raises(BusinessRuleError, match="Normal provisions"):
        new_return("FIRM", "new")


def test_visibility_on_facts(new_return):
    resident = new_return("HUF", "old")
    keys = lambda c: {o["key"] for i in walk(cs.recalculate(c)["tree"]) if i["type"] == "picker" for o in i["options"]}
    assert "os_dtaa" not in keys(resident) and "v_gga" in keys(resident)
    put(resident, d_80gga=10000, biz_profit=300000)
    payload = cs.recalculate(resident)
    # s.80GGA(3): not with business income. The list still offers it (test_deductions.py); it says so on the row
    note = next(n for n in payload["hidden_notes"] if n["reason"] == "facts")
    assert note["count"] == 1 and "80GGA" in note["rows"][0]
    assert run(resident).total("via_total") == 0
    Client.objects.filter(pk=resident.client_id).update(residential_status="non_resident")
    resident.refresh_from_db()
    assert "os_dtaa" in keys(Computation.objects.get(pk=resident.pk))


def test_banner_keeps_the_two_reasons_apart(make_comp, new_return):
    notes = {n["reason"]: n["text"] for n in cs.recalculate(make_comp("new"))["hidden_notes"]}
    assert notes["regime"].endswith("hidden: not allowed under the new regime (s.115BAC).")
    assert "never applicable to an individual" in notes["status"]
    firm_notes = {n["reason"]: n["text"] for n in cs.recalculate(new_return("FIRM"))["hidden_notes"]}
    assert "regime" not in firm_notes and "never applicable to a partnership firm" in firm_notes["status"]


# ---------------------------------------------------------------- minimum tax: one block, the table decides
def test_amt_floor_for_huf_but_not_for_firm(new_return):
    for status, charged in (("FIRM", True), ("HUF", False)):
        comp = new_return(status, "old" if status == "HUF" else None)
        put(comp, biz_profit=1000000, d_80ia=1000000)
        r = run(comp)
        assert r.total("total_income") == 0 and r.total("min_tax_base") == D(1000000)
        assert r.total("min_tax_excess") == (D("192400") if charged else 0), status  # 18.5% + cess
        assert r.total("net_tax_liability") == r.total("min_tax_excess")
        TaxYearParam.objects.filter(ay=AY, status=status, key="min_tax_floor").update(value=0 if status == "HUF" else 2000000)
        assert (run(comp).total("min_tax_excess") > 0) is not charged  # the floor is a row, not code


def test_amt_credit_is_limited_to_the_excess_of_normal_tax(new_return):
    comp = new_return("FIRM")
    put(comp, biz_profit=1000000, min_tax_credit=500000)
    r = run(comp)  # normal 3,12,000; minimum tax on 10,00,000 is 1,92,400
    assert r.total("min_tax_credit") == D(119600) and r.total("net_tax_liability") == D(192400)


# ---------------------------------------------------------------- rates are rows
def test_a_later_year_needs_only_rows(db):
    for model in (TaxYear, TaxYearParam, HeadRule):
        for row in model.objects.filter(ay=AY):
            row.pk, row.ay, row._state.adding = None, "2030-31", True
            row.save()
    TaxYear.objects.filter(ay="2030-31", status="INDIVIDUAL", regime="new", slab_from=400000).update(rate=4)
    TaxYear.objects.create(ay="2030-31", status="DOMESTIC_CO", regime="normal", slab_from=0, rate=25)  # a new option
    later = RuleSet("2030-31")
    assert later.slab_tax("new", "general", D(800000)) == D(16000) and RuleSet(AY).slab_tax("new", "general", D(800000)) == D(20000)
    assert RuleSet("2030-31", "DOMESTIC_CO").regimes() == ["115BAA", "normal"]
    with pytest.raises(MissingRule):
        RuleSet("2031-32", "FIRM")


def test_a_changed_row_changes_figure_and_label(make_comp, new_return):
    comp = make_comp("new")
    put(comp, ltcg_112a=225000, os_interest=1000000)
    assert run(comp).total("tax_112a") == D(12500)
    TaxYearParam.objects.filter(ay=AY, key="ltcg_112a_rate").update(value=20)
    assert run(comp).total("tax_112a") == D(20000)
    assert drawn(comp)[1]["tax_112a"]["label"] == "Tax on LTCG u/s 112A @ 20% above Rs 1,25,000"


def test_no_rate_or_limit_is_typed_into_the_code():
    """The literals of the brief, and every other rate or limit in the rule table that could be mistaken for nothing else."""
    root = Path(__file__).resolve().parents[1] / "apps"
    banned = {75000, 50000, 60000, 12500, 1.25, 0.22, 0.35, 0.30, 0.12, 0.04, 125000, 150000, 200000, 400000, 250000, 1200000, 500000,
              30000, 25000, 15000, 1500, 750000, 2000000, 2500000, 3500000, 0.14, 0.10, 12.5, 18.5}
    seeds = {"seed_data.py", "seed_lists.py", "sheet_seed.py", "picker_catalogue.py", "seed_taxrules.py"}
    allowed = {("parser.py", "0.12"), ("parser.py", "0.10"), ("parser.py", "0.35"), ("parser.py", "0.30")}  # confidence of a reading, not tax
    found = []
    for path in root.rglob("*.py"):
        if path.name in seeds or "migrations" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Constant) or isinstance(node.value, bool):
                continue
            v = node.value
            if isinstance(v, str):
                try:
                    v = float(v)
                except ValueError:
                    continue
            if isinstance(v, (int, float)) and v in banned and (path.name, str(node.value)) not in allowed:
                found.append(f"{path.relative_to(root)}:{node.lineno} {node.value}")
    assert not found, found


# ---------------------------------------------------------------- names
def test_instances_are_called_by_their_name(make_comp, new_return):
    comp = make_comp("old")
    block = employer_block(comp)
    assert drawn(comp)[1]["employer"]["label"] == "Employer 1"
    cs.save_schedule(comp, block, {"name": "Infosys Ltd", "tan": "BLRI01234A"})
    letout = cs.insert_row(comp, "letout")
    child = cs.insert_row(comp, "os_minor_child")
    cs.save_schedule(comp, letout, {"address": "2/605, Raj Building"})
    assert drawn(comp)[1]["os_minor_child"]["label"] == "Minor child's income:"
    cs.save_schedule(comp, child, {"children": [{"name": "Daman", "amount": "9000"}]})
    _, rows, _ = drawn(comp)
    assert rows["employer"]["label"] == "Employer 1: Infosys Ltd" and rows["employer"]["inline"] == "(BLRI01234A)"
    assert rows["letout"]["label"] == "Let-out property 1: 2/605, Raj Building"
    assert rows["os_minor_child"]["label"] == "Minor child: Daman"
    huf = new_return("HUF", "old")
    share = cs.insert_row(huf, "biz_firm")
    cs.save_schedule(huf, share, {"items": [{"name": "King Enterprises", "share": "50000", "amount": "120000"}]})
    _, rows, _ = drawn(huf)
    assert rows["biz_firm"]["label"] == "Income from partnership firm: King Enterprises" and rows["biz_firm"]["value"] == "120000.00"


# ---------------------------------------------------------------- what an import may do
def test_import_authority_is_seeded(db):
    of = lambda *keys: set(SheetNode.objects.filter(ay=AY, key__in=keys).values_list("import_authority", flat=True))
    assert of("sal_form16", "tds_salary", "employer", "tds_tcs") == {"SOURCE"}
    assert of("std_deduction", "rebate_87a", "interest_234a", "interest_234b", "interest_234c", "group_80cce", "cess", "surcharge") == {"ENGINE"}
    assert of("exempt_allowances", "d_80c", "net_tax_liability") == {"SOURCE_CHECK"}


def test_an_import_cannot_write_what_the_engine_owns(make_comp):
    comp = make_comp()
    with pytest.raises(BusinessRuleError, match="an import cannot write it"):
        cs.set_row_value(comp, "std_deduction", None, D(75000), source="F16")
    SheetNode.objects.filter(ay=AY, key="pt_employer").update(import_authority="ENGINE")  # the column decides, not the importer
    decision = authority.decide(AY, authority.FORM16_TARGETS, {"ded_16iii": "2400", "s17_1": "900000", "ded_16ia": "75000", "ex_total": "100"})
    assert set(decision.refused) == {"ded_16iii", "ded_16ia"} and set(decision.write) == {"s17_1"} and set(decision.compare) == {"ex_total"}


def test_a_compared_figure_that_differs_is_a_warning(make_comp):
    comp = make_comp("new")
    row = salary_route(comp, "sal_form16", employer_block(comp))
    vals = {"s17_1": "1500000", "ex_total": "100000", "net_tax_payable": "93600"}
    cs.save_schedule(comp, row, {"s17_1": "1500000"}, source="F16")
    authority.keep_for_comparison(comp, row, authority.FORM16_TARGETS, authority.decide(AY, authority.FORM16_TARGETS, vals), "F16")
    found = {i["message"] for i in cs.recalculate(comp)["issues"] if i["code"] == "IMP001" and not i["resolved"]}
    ours = run(comp).total("net_tax_liability")
    assert "Form 16 shows allowances exempt u/s 10 of Rs 1,00,000; the computation has Rs 0. Is the difference explained?" in found
    assert len(found) == 2 and ours != D(93600)
    assert run(comp).total("exempt_allowances") == 0  # compared, never copied
    ImportedFigure.objects.filter(sheet_node__key="net_tax_liability").update(value=ours)
    assert len({i["message"] for i in cs.recalculate(comp)["issues"] if i["code"] == "IMP001" and not i["resolved"]}) == 1
    cs.delete_row(comp, row.id)
    assert not ImportedFigure.objects.exists()


# ---------------------------------------------------------------- the return chain
@pytest.fixture
def filed(make_comp, preparer, reviewer):
    comp = make_comp("new")
    add_pension(comp, 900000)
    put(comp, os_interest=12000)
    comp.status = "approved"
    comp.save()
    return cs.change_status(comp, "filed", preparer, filed_on=dt.date(2026, 7, 20), ack_no="123456789012345")


def test_a_revised_return_carries_the_original_details(filed, preparer):
    before = {k: str(v) for k, v in run(filed).totals.items()}
    revised = cs.create_next_return(filed, "139(5)", preparer)
    assert (revised.original_ack_no, revised.original_filing_date) == ("123456789012345", dt.date(2026, 7, 20))
    assert revised.supersedes_return_id == filed.pk and revised.status == "draft" and revised.filing_section == "139(5)"
    assert {k: str(v) for k, v in run(revised).totals.items()} == before
    assert cs.current_return(filed.client, AY) == revised
    cs.set_filing_details(revised, {"original_ack_no": "999", "original_filing_date": "2026-07-01"})  # filed elsewhere
    revised.save()
    pension = ComputationRow.objects.get(computation=revised, sheet_node__key="pension")
    cs.apply_changes(revised, [{"row_id": pension.id, "value": "950000"}])
    assert run(Computation.objects.get(pk=filed.pk)).total("total_salary") == D(900000)  # the filed return has not moved
    with pytest.raises(BusinessRuleError, match="already been corrected"):
        cs.create_next_return(filed, "139(8A)", preparer)


def test_details_come_from_the_original_through_a_second_correction(filed, preparer):
    revised = cs.create_next_return(filed, "139(5)", preparer)
    revised.status = "approved"
    revised.save()
    revised = cs.change_status(revised, "filed", preparer, filed_on=dt.date(2026, 11, 3), ack_no="55555")
    assert revised.filing_section == "139(5)"
    rectified = cs.create_next_return(revised, "154_CPC", preparer)
    assert (rectified.original_ack_no, rectified.original_filing_date) == ("123456789012345", dt.date(2026, 7, 20))


def test_a_filed_return_cannot_be_changed(filed):
    row = ComputationRow.objects.get(computation=filed, sheet_node__key="pension")
    row.value = 1
    for change in (row.save, row.delete, filed.delete):
        with pytest.raises(BusinessRuleError, match="cannot be changed"):
            change()
    filed.filing_regime = "old"
    with pytest.raises(BusinessRuleError):
        filed.save()
    with pytest.raises(BusinessRuleError, match="already has"):
        cs.record_acknowledgement(Computation.objects.get(pk=filed.pk), "42")


def test_discard_and_file_afresh(filed, preparer):
    gone = cs.create_next_return(filed, "DISCARDED", preparer)
    assert gone.status == "filed" and gone.snapshot_totals == filed.snapshot_totals
    fresh = cs.create_next_return(gone, "139(4)", preparer)
    assert fresh.original_ack_no == "" and fresh.original_filing_date is None and fresh.status == "draft"
    with pytest.raises(BusinessRuleError, match="can be filed under"):
        cs.set_filing_details(fresh, {"filing_section": "139(5)"})  # there is no return left to revise


def test_filing_after_the_due_date_is_belated(make_comp, preparer):
    comp = make_comp("new")
    comp.status = "approved"
    comp.save()
    assert cs.change_status(comp, "filed", preparer, filed_on=dt.date(2026, 9, 1)).filing_section == "139(4)"
