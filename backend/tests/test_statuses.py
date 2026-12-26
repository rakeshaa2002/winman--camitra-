"""The sixteen assessee statuses: the heads of income each can use, the rates of each, and a client whose status is changed.
CLOSED is the practice's own table (Excel sheet, 24-12-2026), typed again here. Expected tax is worked out by hand from the
Finance Act 2025 (AY 2026-27) in the comments."""
import datetime as dt
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.computation import forms, heads
from apps.computation import services as cs
from apps.computation.engine import Engine
from apps.computation.models import Computation, ComputationRow, SheetNode, StatusHead
from apps.core import statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.filing import chain, info
from apps.filing.models import ItrField
from apps.imports import rollover, staging
from apps.taxrules.services import RuleSet
from conftest import add_pension, employer_block, run
from test_stage2 import SPECIMEN, STATEMENT, load_ais, stage, surroundings  # noqa: F401  (surroundings is a fixture)
from test_stage4 import next_year  # noqa: F401  (a fixture)
from test_status_axis import AY, PAN, drawn, filed, new_return, put, walk  # noqa: F401  (filed and new_return are fixtures)

D = Decimal
HEADS = ["salary", "self_occupied", "let_out", "special_business", "business", "profession", "ltcg", "stcg", "other_sources"]
CLOSED = {
    "INDIVIDUAL": [], "HUF": ["salary"], "FIRM": ["salary"], "LLP": ["salary"], "AOP": ["salary"], "BOI": ["salary"], "PDT": ["salary"], "AOP_MMR": ["salary"],
    "BOI_MMR": ["salary"], "PDT_MMR": ["salary"], "COOP": ["salary"], "AJP": ["salary"], "DOMESTIC_CO": ["salary", "self_occupied"],
    "FOREIGN_CO": ["salary", "self_occupied"], "TRUST": ["salary", "profession"], "LOCAL_AUTHORITY": ["salary", "profession", "other_sources"],
}
LINE = {"salary": "salaries", "self_occupied": "sop_head", "profession": "biz_profession_closed", "other_sources": "other_sources"}  # the grey line of a closed head
BY_SLABS, AT_MMR = ("AOP", "BOI", "PDT", "TRUST", "AJP"), ("AOP_MMR", "BOI_MMR", "PDT_MMR")


@pytest.fixture
def api(preparer):
    c = APIClient()
    c.force_authenticate(preparer)
    return c


# ---------------------------------------------------------------- the heads
@pytest.mark.parametrize("status", CLOSED)
def test_heads_are_open_or_closed_as_in_the_table(new_return, status):
    assert set(CLOSED) == set(statuses.ALL_STATUSES) and [h for h, _ in heads.HEADS] == HEADS
    assert not heads.missing(AY, status) and [h for h in HEADS if h in heads.closed(AY, status)] == CLOSED[status]
    comp = new_return(status)
    for regime in cs.rules_for(AY, status).regimes():
        comp.filing_regime = regime
        comp.save()
        payload, rows, offered = drawn(comp)
        grey = [i for i in walk(payload["tree"]) if i.get("closed")]
        assert [i["key"] for i in grey] == [LINE[h] for h in CLOSED[status]]
        for i in grey:
            assert i["unavailable"].startswith(f"Not available for {statuses.WITH_ARTICLE[status]}.") and not i["children"] and i["value"] is None and not i["editable"]
        for key in offered:  # no picker offers a row of a closed head
            node = SheetNode.objects.get(ay=AY, key=key)
            assert not cs.why_not_for(comp, node), key
        said = " ".join(str(i.get(k) or "") for i in walk(payload["tree"]) for k in ("label", "rule", "more", "help", "note"))
        assert "{" not in said


@pytest.mark.parametrize("status", CLOSED)
def test_a_closed_head_takes_no_entry_by_any_way(new_return, api, status):
    comp = new_return(status)
    row_of = {"salary": "pf_10_12_1", "self_occupied": "sop", "profession": "biz_profession", "other_sources": "os_dividends"}
    for head, key in row_of.items():
        url, before = f"/api/computations/{comp.id}", ComputationRow.objects.filter(computation=comp).count()
        r = api.post(f"{url}/rows", {"node_key": key}, format="json")
        if head in CLOSED[status]:
            assert r.status_code == 400 and r.data["code"] == "not_for_status" and f"is not available for {statuses.WITH_ARTICLE[status]}" in r.data["detail"], (key, r.data)
            assert ComputationRow.objects.filter(computation=comp).count() == before
        else:
            assert r.status_code == 200, (key, r.data)
    if "salary" in CLOSED[status]:
        for attempt in (lambda: cs.add_block(comp, "employer"), lambda: cs.apply_changes(comp, [{"node_key": "pension", "value": "1"}]),
                        lambda: cs.get_schedule_row(comp, node_key="sal_form16"), lambda: cs.set_row_value(comp, "s17_1", None, D(1), source="F16")):
            with pytest.raises(BusinessRuleError):
                attempt()


def retype(comp, **figures):
    """Another figure in a row picked before."""
    for key, value in figures.items():
        cs.apply_changes(comp, [{"row_id": ComputationRow.objects.get(computation=comp, sheet_node__key=key).id, "value": str(value)}])


def test_every_open_head_counts(new_return):
    """5,00,000 of business everywhere; 1,00,000 of rent (less 30%) everywhere; 1,00,000 of interest where the head is open."""
    for status in CLOSED:
        comp = new_return(status)
        put(comp, biz_profit=500000)
        house = cs.insert_row(comp, "letout")
        cs.apply_changes(comp, [{"node_key": "lo_gav", "block_row_id": house.id, "value": "100000"}])
        if "other_sources" not in CLOSED[status]:
            put(comp, os_interest=100000)
        r = run(comp)
        assert r.total("total_income") == (570000 if status == "LOCAL_AUTHORITY" else 670000) and not r.errors, status


def test_a_year_without_its_table_of_heads_is_not_guessed(firm, preparer, client_meera):
    StatusHead.objects.filter(ay=AY, status="HUF").delete()
    assert len(heads.missing(AY, "HUF")) == 9
    huf = Client.objects.create(firm=firm, name="Rao HUF", pan=PAN["HUF"], assessee_status="HUF", date_of_birth=dt.date(2001, 4, 1))
    with pytest.raises(BusinessRuleError, match="not set up for a Hindu Undivided Family"):
        cs.create_computation(firm, huf, AY, None, preparer)
    assert cs.create_computation(firm, client_meera, AY, None, preparer).pk


def test_another_year_may_open_a_head(new_return, next_year, firm, preparer):
    """The table has a line for every year: what is closed this year can be open the next, and this year does not move."""
    StatusHead.objects.filter(ay=next_year, status="LOCAL_AUTHORITY", head="other_sources").update(available=True, reason="")
    this = new_return("LOCAL_AUTHORITY")
    after = cs.create_computation(firm, this.client, next_year, None, preparer)
    cs.insert_row(after, "os_dividends")
    with pytest.raises(BusinessRuleError, match="exempt"):
        cs.insert_row(this, "os_dividends")


# ---------------------------------------------------------------- rates
RATES = [  # status, regime, business income, tax, surcharge, cess (4% of the two)
    ("LLP", "normal", 1000000, 300000, 0, 12000),
    ("LLP", "normal", 10100000, 3030000, 70000, 124000),  # marginal relief: 30,00,000 at one crore, plus the 1,00,000 above it
    ("LLP", "normal", 20000000, 6000000, 720000, 268800),
    ("LOCAL_AUTHORITY", "normal", 20000000, 6000000, 720000, 268800),
    ("COOP", "normal", 100000, 27000, 0, 1080),  # 1,000 on the first 10,000, 2,000 on the next, 30% of 80,000
    ("COOP", "normal", 10100000, 3027000, 70000, 123880),  # 29,97,000 at one crore, plus 1,00,000
    ("COOP", "normal", 20000000, 5997000, 419790, "256671.60"),  # 7%
    ("COOP", "normal", 100100000, 30027000, 2169790, "1287871.60"),  # at ten crore 2,99,97,000 + 7% = 3,20,96,790, plus 1,00,000
    ("COOP", "normal", 120000000, 35997000, 4319640, "1612665.60"),  # 12%
    *[(s, "new", 1200000, 60000, 0, 2400) for s in BY_SLABS],  # 20,000 + 40,000 and no rebate: that is for an individual
    *[(s, "old", 500000, 12500, 0, 500) for s in BY_SLABS],
    ("AOP", "new", 60000000, 17580000, 4395000, 879000),  # 3,00,000 up to 24 lakh, 30% above it; 25%, the ceiling of the new regime
    ("AOP", "old", 60000000, 17812500, 6590625, 976125),  # 1,12,500 up to 10 lakh, 30% above it; 37%
    *[(s, "new", 100000, 30000, 7500, 1500) for s in AT_MMR],  # 30% + 25% + 4% = 39% from the first rupee
    *[(s, "old", 100000, 30000, 11100, 1644) for s in AT_MMR],  # 30% + 37% + 4% = 42.744%
]


@pytest.mark.parametrize("status, regime, income, tax, surcharge, cess", RATES)
def test_rates(new_return, status, regime, income, tax, surcharge, cess):
    comp = new_return(status, regime)
    put(comp, biz_profit=income)
    r = run(comp)
    assert (r.total("tax_normal"), r.total("surcharge"), r.total("cess")) == (D(tax), D(surcharge), D(cess))
    assert r.total("net_tax_liability") == D(tax) + D(surcharge) + D(cess)


def test_which_regimes_a_status_can_choose(db):
    of = {s: RuleSet(AY, s).regimes() for s in statuses.ALL_STATUSES}
    assert {s for s, r in of.items() if r == ["new", "old"]} == {"INDIVIDUAL", "HUF", *BY_SLABS, *AT_MMR}
    assert {s for s, r in of.items() if r == ["normal"]} == {"FIRM", "LLP", "COOP", "LOCAL_AUTHORITY", "FOREIGN_CO"} and of["DOMESTIC_CO"] == ["115BAA"]


def test_labels_name_the_rate_of_the_status(new_return):
    want = {"LLP": ("Tax @ 30%", "all income of an LLP"), "LOCAL_AUTHORITY": ("Tax @ 30%", "all income of a local authority"), "COOP": ("Tax", "slab rates of a co-operative society"),
            "AOP_MMR": ("Tax @ 30%", "maximum marginal rate: 30% on all income")}
    for status, (tax, rate) in want.items():
        comp = new_return(status)
        put(comp, biz_profit=1000000)
        rows = drawn(comp)[1]
        assert rows["tax_normal"]["label"].startswith(tax) and rate in rows["tax_rate"]["label"], (status, rows["tax_rate"]["label"])
    assert rows["surcharge"]["label"] == "Add: Surcharge @ 25%" and "Special Bench" in rows["surcharge"]["rule"]


def test_unused_exemption_comes_off_gains_of_a_family_but_not_of_an_association(new_return):
    """Gains u/s 112A of 2,25,000 and nothing else: 12.5% of the 1,00,000 above 1,25,000. Only a resident individual or HUF may
    first set the unused basic exemption against them. At the maximum marginal rate the surcharge on this tax stops at 15%."""
    for status, tax, surcharge, cess in (("HUF", 0, 0, 0), ("AOP", 12500, 0, 500), ("TRUST", 12500, 0, 500), ("AOP_MMR", 12500, 1875, 575)):
        comp = new_return(status)
        put(comp, ltcg_112a=225000)
        r = run(comp)
        assert (r.total("tax_112a"), r.total("surcharge"), r.total("cess")) == (tax, surcharge, cess), status


def test_alternate_minimum_tax(new_return):
    """Profit covered by a deduction u/s 80-IA. s.115JEE(2): the floor of 20 lakh is for associations, bodies and artificial persons, not
    for an LLP, a society or a local authority. A society pays 15%, everyone else 18.5%; cess 4%."""
    for status, profit, charged in (("LLP", 1000000, 192400), ("LOCAL_AUTHORITY", 1000000, 192400), ("COOP", 1000000, 156000), ("AOP", 1000000, 0), ("AOP", 3000000, 577200),
                                    ("AJP", 1000000, 0), ("BOI", 3000000, 577200)):
        comp = Computation.objects.filter(assessee_status=status).first() or new_return(status, "old" if status in BY_SLABS else None)
        ComputationRow.objects.filter(computation=comp, sheet_node__key__in=("biz_profit", "d_80ia")).delete()
        put(comp, biz_profit=profit, d_80ia=profit)
        r = run(comp)
        assert r.total("total_income") == 0 and r.total("min_tax_excess") == charged, (status, profit)


def test_forms(new_return):
    """The form recommended with nothing entered, with a net profit, and with nothing but profit u/s 44AD."""
    want = {"INDIVIDUAL": ("ITR-1", "ITR-3", "ITR-4"), "HUF": ("ITR-2", "ITR-3", "ITR-4"), "FIRM": ("ITR-5", "ITR-5", "ITR-4"), "DOMESTIC_CO": ("ITR-6", "ITR-6", None),
            "FOREIGN_CO": ("ITR-6", "ITR-6", None), "TRUST": ("ITR-7", "ITR-7", None)}
    for status in statuses.ALL_STATUSES:
        empty, profit, presumptive = want.get(status, ("ITR-5", "ITR-5", None))
        comp = new_return(status)
        assert forms.decision(comp).form == empty, status
        put(comp, biz_profit=500000)
        assert forms.decision(comp).form == profit, status
        put(comp, biz_profit=0)
        if presumptive:
            put(comp, biz_44ad=500000)
            assert forms.decision(comp).form == presumptive, status
        else:
            with pytest.raises(BusinessRuleError, match="never applies"):
                put(comp, biz_44ad=500000)


def test_due_dates_and_the_fee_for_a_late_return(new_return):
    july, august, october = dt.date(2026, 7, 31), dt.date(2026, 8, 31), dt.date(2026, 10, 31)
    due = {"FIRM": (august, august), **{s: (october, october) for s in ("DOMESTIC_CO", "FOREIGN_CO", "TRUST", "COOP", "LOCAL_AUTHORITY")}}
    fee = {}
    for status in statuses.ALL_STATUSES:
        comp, found = new_return(status), []
        for profit in (0, 100000):
            put(comp, biz_profit=profit)
            e = Engine(comp)
            e.run()
            found.append(e.due_date())
        assert tuple(found) == due.get(status, (july, august)), status
        put(comp, biz_profit=0)
        comp.expected_filing_date = dt.date(2026, 12, 1)
        comp.save()
        fee[status] = run(comp).total("fee_234f")
    # with nil income only a firm, an LLP or a company has to file (s.139(1)(a) and the third proviso): Rs 1,000 up to 5 lakh
    assert {s for s, f in fee.items() if f} == {"FIRM", "LLP", "DOMESTIC_CO", "FOREIGN_CO"} and set(fee.values()) == {D(0), D(1000)}


# ---------------------------------------------------------------- a trust
def test_exempt_income_of_a_trust(new_return):
    comp = new_return("TRUST", "old")
    put(comp, os_interest=1000000, trust_exempt=600000)
    r = run(comp)
    assert r.total("total_income") == 400000 and r.total("tax_normal") == 7500  # 5% of 1,50,000
    put(comp, trust_exempt=1000000)
    comp.expected_filing_date = dt.date(2026, 12, 1)
    assert run(comp).total("total_income") == 0 and run(comp).total("fee_234f") == 1000  # due all the same: income before the exemption is above the limit
    retype(comp, os_interest=100000, trust_exempt=100000)
    assert run(comp).total("fee_234f") == 0
    # 3,00,000 of interest and 2,25,000 of gains, 4,00,000 exempt: no more than the 1,25,000 left can be gains, and that much is free of tax
    retype(comp, os_interest=300000, trust_exempt=400000)
    put(comp, ltcg_112a=225000)
    r = run(comp)
    assert (r.total("total_income"), r.total("tax_112a"), r.total("tax_normal")) == (125000, 0, 0)
    with pytest.raises(BusinessRuleError, match="never applies to an AOP"):
        put(new_return("AOP"), trust_exempt=1)


# ---------------------------------------------------------------- an individual's business
def test_a_business_loss_is_not_set_off_against_salary(make_comp, next_year, client_meera):
    comp = make_comp("new")
    add_pension(comp, 1075000)
    put(comp, biz_profit=500000)
    assert run(comp).total("total_income") == 1500000 and "biz_setoff_disallowed" not in drawn(comp)[1]
    put(comp, biz_profit=-300000, biz_depreciation=100000, os_interest=100000)
    r = run(comp)  # loss 4,00,000: 1,00,000 goes against the interest, 3,00,000 is left; salary 10,00,000 is taxed in full (s.71(2A))
    assert (r.total("business"), r.total("biz_setoff_disallowed"), r.total("total_income")) == (-400000, 300000, 1000000)
    assert drawn(comp)[1]["biz_setoff_disallowed"]["value"] == "300000.00"
    left = {i.key: D(i.value) for i in rollover.start(comp).items.all() if i.key.startswith("loss_")}
    assert left == {f"loss_business_{AY}": 200000, f"loss_depreciation_{AY}": 100000}  # what is set off first is the loss itself, not the depreciation


def test_a_house_loss_goes_against_salary_before_the_business_loss_meets_the_rest(make_comp):
    comp = make_comp("old")
    add_pension(comp, 1050000)
    house = cs.insert_row(comp, "sop")
    cs.apply_changes(comp, [{"node_key": "sop_interest", "block_row_id": house.id, "value": "150000"}])
    put(comp, biz_profit=-400000, os_interest=100000)
    r = run(comp)  # 10,00,000 - 1,50,000 of the house; 1,00,000 of the business loss against the interest
    assert (r.total("hp_setoff"), r.total("biz_setoff_disallowed"), r.total("total_income")) == (-150000, 300000, 850000)


def test_an_itr1_return_is_what_it_was(make_comp):
    """Business is open to an individual now, but an empty head is folded and changes nothing."""
    comp = make_comp("new")
    add_pension(comp, 1000000)
    payload, rows, _ = drawn(comp)
    assert rows["business"]["start_collapsed"] and D(rows["business"]["value"] or 0) == 0 and forms.decision(comp).form == "ITR-1"
    put(comp, biz_profit=100000)
    assert "start_collapsed" not in drawn(comp)[1]["business"]


# ---------------------------------------------------------------- the status of a client is changed
def test_what_was_entered_is_kept_and_counts_again(make_comp, client_meera, api):
    comp = make_comp("old")
    add_pension(comp, 1050000)
    put(comp, os_interest=100000, os_89a=60000)
    before, n = dict(run(comp).totals), ComputationRow.objects.filter(computation=comp).count()
    r = api.patch(f"/api/clients/{client_meera.id}", {"assessee_status": "HUF", "pan": "ABCHM4821K"}, format="json")
    assert r.status_code == 200, r.data
    assert r.data["warnings"][0] == ("The return of A.Y. 2026-27 is now worked out as that of a Hindu Undivided Family. 2 entries have no row there: "
                                     "kept, but not counted.")
    comp = Computation.objects.get(pk=comp.pk)
    assert (comp.assessee_status, comp.filing_regime) == ("HUF", "old") and run(comp).total("total_income") == 100000
    payload, rows, _ = drawn(comp)
    assert rows["salaries"]["note"] == "1 entry kept, not counted"
    [note] = [n for n in payload["hidden_notes"] if n["reason"] == "kept"]
    assert note["text"] == "1 row kept, but not counted: entered under another status, and not a row of a Hindu Undivided Family." and note["rows"] == ["Section 89A - Income from retirement benefit a/c"]
    r = api.patch(f"/api/clients/{client_meera.id}", {"assessee_status": "INDIVIDUAL", "pan": "ABCPM4821K"}, format="json")
    assert r.data["warnings"][0] == "The return of A.Y. 2026-27 is now worked out as that of an individual."
    comp = Computation.objects.get(pk=comp.pk)
    assert dict(run(comp).totals) == before and ComputationRow.objects.filter(computation=comp).count() == n


def test_regime_form_and_signature_follow_the_status(make_comp, client_meera, api):
    comp = make_comp("old")
    comp.itr_form = "ITR-1"
    comp.save()
    info.save(comp, "ITR-1", {"place": "Mysuru"})
    api.patch(f"/api/clients/{client_meera.id}", {"assessee_status": "LLP", "pan": "ABCFM4821K"}, format="json")
    comp = Computation.objects.get(pk=comp.pk)
    assert (comp.assessee_status, comp.filing_regime, comp.itr_form, forms.decision(comp).form) == ("LLP", "normal", "", "ITR-5")
    assert info.answers(comp)["capacity"] == "P" and info.answers(comp)["place"] == "Mysuru"


def test_not_while_a_return_is_with_the_reviewer(make_comp, client_meera, api):
    comp = make_comp("new")
    for state, words in (("review", "is in review"), ("approved", "is approved")):
        comp.status = state
        comp.save()
        r = api.patch(f"/api/clients/{client_meera.id}", {"assessee_status": "AOP"}, format="json")
        assert r.status_code == 400 and words in str(r.data["assessee_status"]), r.data
        assert api.patch(f"/api/clients/{client_meera.id}", {"email": "meera@example.com"}, format="json").status_code == 200
    client_meera.refresh_from_db()
    assert client_meera.assessee_status == "INDIVIDUAL"


def test_a_filed_return_stays_and_its_correction_takes_the_new_status(filed, preparer, api):
    before = dict(run(filed).totals)
    r = api.patch(f"/api/clients/{filed.client_id}", {"assessee_status": "HUF", "pan": "ABCHM4821K"}, format="json")
    assert r.data["warnings"][0] == "The filed return of A.Y. 2026-27 stays as it was filed: that of an individual."
    old = Computation.objects.get(pk=filed.pk)
    assert old.assessee_status == "INDIVIDUAL" and dict(run(old).totals) == before
    revised = cs.create_next_return(old, "139(5)", preparer)
    assert revised.assessee_status == "HUF" and run(revised).total("total_income") == 12000  # the pension is kept, not counted
    assert drawn(revised)[1]["salaries"]["note"] == "1 entry kept, not counted"


# ---------------------------------------------------------------- the client master
def test_the_form_gets_its_statuses_from_the_server(api):
    assert APIClient().get("/api/statuses").status_code in (401, 403)
    data = api.get(f"/api/statuses?ay={AY}").data
    assert [s["code"] for s in data] == statuses.ALL_STATUSES and len(data) == 16
    for s in data:
        assert [h["code"] for h in s["heads"]] == HEADS and [h["code"] for h in s["heads"] if h["closed"]] == CLOSED[s["code"]]
        assert s["label"] and s["name_label"] and s["date_label"] and s["residences"]
    assert next(h for h in data[0]["heads"] if h["code"] == "salary")["closed"] == ""


def test_a_client_of_every_status(api):
    letters = {"INDIVIDUAL": "P", "HUF": "H", "FIRM": "F", "LLP": "F", "DOMESTIC_CO": "C", "FOREIGN_CO": "C", "AOP": "A", "BOI": "B", "PDT": "T", "AOP_MMR": "A", "BOI_MMR": "B",
               "PDT_MMR": "T", "TRUST": "TAC", "COOP": "A", "LOCAL_AUTHORITY": "L", "AJP": "J"}
    n = 1000
    for status, right in letters.items():
        for letter in (*right, "G"):  # G: the Government, a status of no client here
            n += 1
            r = api.post("/api/clients", {"name": "Zed", "pan": f"ABC{letter}Z{n}K", "date_of_birth": "2001-04-01", "assessee_status": status,
                                          "residential_status": statuses.TABLE[status].residences[0]}, format="json")
            assert r.status_code == 201, r.data
            assert any("4th character" in w for w in r.data["warnings"]) is (letter == "G"), (status, letter, r.data["warnings"])
        assert api.post("/api/computations", {"client": r.data["id"], "ay": AY}, format="json").status_code == 201
    r = api.post("/api/clients", {"name": "Zed", "pan": "ABCAZ9999K", "date_of_birth": "2001-04-01", "assessee_status": "AOP", "residential_status": "rnor"}, format="json")
    assert r.status_code == 400 and "s.6(6)" in str(r.data)
    assert api.post("/api/clients", {"name": "Zed", "pan": "ABCAZ9998K", "date_of_birth": "2001-04-01", "assessee_status": "SOMETHING"}, format="json").status_code == 400


def test_everyone_signs_in_a_capacity_the_form_knows(new_return):
    for status, about in statuses.TABLE.items():
        comp = new_return(status)
        options = [v for v, _ in ItrField.objects.get(ay=AY, form=forms.decision(comp).form, key="capacity").options]
        assert about.capacity in options and info.answers(comp)["capacity"] == about.capacity, status
        ways = chain.verification_options(comp)
        assert ([w["code"] for w in ways] == ["DSC"]) is (status in ("DOMESTIC_CO", "FOREIGN_CO")) and all(about.signer in w["needs"] for w in ways)


# ---------------------------------------------------------------- imports meet a closed head
def change_status(client, status):
    client.assessee_status = status
    client.save()


def test_an_ais_figure_without_a_row_is_reported(firm, preparer, client_meera):
    change_status(client_meera, "LOCAL_AUTHORITY")
    comp = cs.create_computation(firm, client_meera, AY, None, preparer)
    i = load_ais(firm, preparer, enter=True)
    assert i.status == "posted" and run(comp).total("total_income") == 0
    told = [x for x in i.exceptions if x["reason"] == "SHAPE_MISMATCH" and "not available for a local authority" in x["todo"]]
    assert len(told) == 2 and all("check the status of the client" in x["todo"] for x in told), i.exceptions


def test_tds_on_salary_of_someone_who_can_have_none(firm, preparer, client_meera):
    change_status(client_meera, "HUF")
    comp = cs.create_computation(firm, client_meera, AY, "new", preparer)
    i = staging.commit(stage(firm, STATEMENT.encode(), "26as.txt"), preparer)
    assert run(comp).total("tds_tcs") == 4800  # the bank's
    [told] = i.exceptions
    assert "DECCAN" in told["field"] and told["reason"] == "SHAPE_MISMATCH" and "Only an individual can have a salary" in told["todo"] and "deductor" in told["todo"]


def test_a_form16_of_someone_who_can_have_none(firm, preparer, client_meera):
    change_status(client_meera, "HUF")
    comp = cs.create_computation(firm, client_meera, AY, "new", preparer)
    n = ComputationRow.objects.count()
    i = stage(firm, SPECIMEN, "form16.pdf", client_meera)
    with pytest.raises(BusinessRuleError, match="is a Hindu Undivided Family, which has no salary income"):
        staging.commit(i, preparer)
    assert ComputationRow.objects.count() == n and run(comp).total("total_income") == 0


def test_next_year_starts_with_what_the_new_status_has(make_comp, next_year, client_meera, preparer):
    comp = make_comp("new")
    cs.save_schedule(comp, employer_block(comp), {"name": "Deccan Analytics", "tan": "BLRD09421A"})
    add_pension(comp, 1000000)
    kinds = lambda: {i.key.split("_")[0] for i in rollover.start(comp).items.all()}
    assert "employer" in kinds() and "regime" in kinds()
    change_status(client_meera, "LLP")
    assert not kinds() & {"employer", "regime", "option"}


def test_where_to_enter_names_the_heads_a_status_cannot_use(api):
    """The user's Excel (CA_Mitra_Winman status.xlsx): frozen heads are left out of the lists, and the page says which and why."""
    excel = {"INDIVIDUAL": set(), "AJP": {"salary"}, "DOMESTIC_CO": {"salary", "self_occupied"}, "FOREIGN_CO": {"salary", "self_occupied"}, "TRUST": {"salary", "profession"},
             "LOCAL_AUTHORITY": {"salary", "profession", "other_sources"}, **{s: {"salary"} for s in ("FIRM", "LLP", "HUF", "AOP", "BOI", "PDT", "AOP_MMR", "BOI_MMR", "PDT_MMR", "COOP")}}
    assert set(excel) == set(statuses.ALL_STATUSES)
    nodes = {n.key: n for n in SheetNode.objects.filter(ay=AY)}
    for status, frozen in excel.items():
        data = api.get(f"/api/reference?status={status}").data
        assert {h["head"] for h in data["closed"]["heads"]} == frozen, status
        assert bool(data["closed"]["note"]) == bool(frozen) and all(heads.NAMES[h] in data["closed"]["note"] for h in frozen), status
        offered = [i["label"] for x in data["lists"] for i in x["items"] if not i["why_not"] and (n := nodes.get(i["key"])) is not None and n.heads and set(n.heads) <= frozen]
        assert not offered, (status, offered)
