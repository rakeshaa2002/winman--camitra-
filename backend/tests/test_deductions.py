"""The Chapter VI-A list (the user's ca-mitra-deductions-dropdown.zip, 26-12-2026). First the nineteen tests of its
deductions.test.js, with the same examples and the same expected answers, run against the server's own rules
(computation/deductions.py) with the limits of the rule table of AY 2026-27; then the list on the sheet, in the window, in the
checks and in the return file."""
from decimal import Decimal

import pytest

from apps.computation import deductions as via
from apps.computation import services as cs
from apps.computation.engine import Engine
from apps.computation.models import ComputationRow, ScheduleData
from apps.core.exceptions import BusinessRuleError
from apps.taxrules.services import RuleSet
from conftest import employer_block, salary_route

D = Decimal
WHO = {"ind": "INDIVIDUAL", "huf": "HUF", "firm": "FIRM", "co": "DOMESTIC_CO", "coop": "COOP", "aop": "AOP"}
ASHA = {"regime": "new", "age": 34, "onTime": False, "gti": 1363000, "basicDa": 1080000, "salary171": 1408000, "savings": 10000, "deposits": 20000,
        "rows": [{"k": "ccd2", "v": 108000}, {"k": "ppf", "v": 150000, "policy": "DEMO1"}]}
OLD = {"regime": "old", "age": 41, "gti": 3759500, "basicDa": 1200000, "salary171": 1800000, "savings": 12000, "hra": True,
       "rows": [{"k": "ppf", "v": 180000, "policy": "DEMO2"}, {"k": "d1", "v": 22000, "insurer": "Demo Insurance", "policy": "DEMO3"}, {"k": "ccd1b", "v": 50000, "pran": "DEMO4"}, {"k": "tta", "v": ""}]}
SENIOR = {"regime": "old", "age": 72, "gti": 1166000, "savings": 20000, "deposits": 400000,
          "rows": [{"k": "scss", "v": 100000, "policy": "DEMO5"}, {"k": "d1", "v": 45000, "insurer": "Demo Insurance", "policy": "DEMO6"},
                   {"k": "g1", "v": 20000, "donee": "Demo Fund", "pan": "AAATD0000D"}, {"k": "ttb", "v": ""}]}


@pytest.fixture
def run(db):
    def work(example=None, **more):
        x = {"who": "ind", "regime": "new", "age": 40, "resident": True, "onTime": True, "employer": "other", **(example or {}), **more}
        status, rules = WHO[x["who"]], RuleSet("2026-27", WHO[x["who"]])
        regime = x["regime"] if x["who"] in ("ind", "huf", "aop") else "115BAA" if x["who"] == "co" and x["regime"] == "new" else "normal"
        if regime not in rules.regimes():
            regime = rules.regimes()[0]
        n = lambda k: D(str(x.get(k) or 0))
        return via.calc(via.Facts(p=lambda k: rules.param(regime, k), text=lambda k: rules.param_text(regime, k), allowed=lambda s: rules.allowed(regime, s), status=status, gti=n("gti"),
                                  basic_da=n("basicDa"), salary_171=n("salary171"), hra=bool(x.get("hra")), business=bool(x.get("business")), savings=n("savings"), deposits=n("deposits"),
                                  senior=x["who"] == "ind" and x["age"] >= 60 and x["resident"], resident=x["resident"], on_time=x["onTime"], government=x["employer"] == "govt"), x["rows"])
    return work


@pytest.fixture
def old(run):
    return lambda rows, **more: run(**{"regime": "old", "gti": 2000000, "basicDa": 1000000, "rows": rows, **more})


def has_error(r, words):
    assert any(words in e["text"] for e in r["errors"]), (words, r["errors"])


# ---------------------------------------------------------------- the nineteen of the sample

def test_asha_verma(run):
    r = run(ASHA)
    assert (r["total"], r["rows"][1], r["errors"]) == (108000, 0, [])


def test_demo_client_2(run):
    assert run(OLD)["total"] == 232000


def test_demo_client_3(run):
    assert run(SENIOR)["total"] == 215000


def test_one_limit_for_80c_80ccc_and_80ccd1(old):
    assert old([{"k": "li", "v": 60000}, {"k": "ccc", "v": 50000}, {"k": "ccd1", "v": 90000}])["total"] == 150000


def test_80ccd1_share_of_salary_or_of_income(old):
    assert old([{"k": "ccd1", "v": 140000}])["total"] == 100000
    assert old([{"k": "ccd1", "v": 140000}], basicDa="", gti=500000)["total"] == 100000


def test_80ccd2(run):
    g = lambda **m: run(**{"gti": 2000000, "basicDa": 1000000, "rows": [{"k": "ccd2", "v": 200000}], **m})["total"]
    assert (g(), g(regime="old"), g(regime="old", employer="govt")) == (140000, 100000, 140000)


def test_80d(old):
    assert old([{"k": "d1", "v": 30000}])["total"] == 25000
    assert old([{"k": "d1", "v": 60000, "senior": True}, {"k": "d2", "v": 60000, "senior": True}])["total"] == 100000
    assert old([{"k": "d1", "v": 10000}, {"k": "dc1", "v": 4000}, {"k": "dc2", "v": 4000}])["total"] == 15000
    assert old([{"k": "dm2", "v": 70000}])["total"] == 50000


def test_disability_is_a_fixed_amount(old):
    assert (old([{"k": "u"}])["total"], old([{"k": "dd", "severe": True}])["total"]) == (75000, 125000)


def test_80ddb(old):
    assert old([{"k": "ddb", "v": 90000}])["total"] == 40000
    assert old([{"k": "ddb", "v": 90000, "senior": True, "back": 20000}])["total"] == 70000


def test_interest_on_loans(old):
    assert [old([{"k": k, "v": v}])["total"] for k, v in (("ee", 80000), ("eea", 200000), ("e", 200000))] == [50000, 150000, 200000]


def test_80g_with_the_limit(old):
    assert old([{"k": "g4", "v": 500000}])["total"] == 100000
    assert old([{"k": "g3", "v": 150000}, {"k": "g4", "v": 100000}])["total"] == 175000
    assert old([{"k": "g2", "v": 30000}])["total"] == 15000


def test_donations_in_cash(old):
    assert [old([x])["total"] for x in ({"k": "g1", "v": 12000, "cash": 5000}, {"k": "g1", "v": 2000, "cash": 2000}, {"k": "ggc", "v": 10000, "cash": 1000})] == [7000, 2000, 9000]


def test_80gg(old):
    g = lambda **m: old([{"k": "gg", "v": 180000, "months": 12}], **{"gti": 600000, "basicDa": "", **m})["total"]
    assert (g(), g(gti=1500000), g(hra=True)) == (60000, 30000, 0)


def test_80tta_and_80ttb(old):
    assert old([{"k": "tta"}], savings=15000)["total"] == 10000
    assert old([{"k": "tta"}], savings=15000, age=65)["total"] == 0
    assert old([{"k": "ttb"}], savings=15000, deposits=60000, age=65)["total"] == 50000


def test_80jjaa(run):
    g = lambda **m: run(**{"gti": 5000000, "business": True, "rows": [{"k": "jjaa", "v": 1000000}], **m})["total"]
    assert (g(), g(regime="old"), g(onTime=False)) == (300000, 300000, 0)


def test_firm_and_company(run):
    assert run(who="firm", gti=9000000, rows=[{"k": "iac", "v": 6000000}])["total"] == 6000000
    assert run(who="firm", gti=9000000, rows=[{"k": "g4", "v": 100000}])["total"] == 50000
    assert run(who="co", regime="new", gti=9000000, rows=[{"k": "m", "v": 500000}, {"k": "g1", "v": 100000}])["total"] == 500000


def test_not_more_than_the_income(old):
    assert old([{"k": "ppf", "v": 150000}], gti=100000)["total"] == 100000


def test_each_client_sees_its_own_list():
    keys = lambda status, resident=True: {d.k for d in via.offered(status, resident)}
    assert len({d.k for d in via.LIST}) == len(via.LIST)
    assert "m" not in keys("INDIVIDUAL") and "ppf" not in keys("DOMESTIC_CO") and "u" not in keys("INDIVIDUAL", False)


def test_errors(old):
    has_error(old([{"k": "ee", "v": 1, "date": "2020-01-01"}]), "sanction date")
    has_error(old([{"k": "ee", "v": 1}, {"k": "eea", "v": 1}]), "only one")
    has_error(old([{"k": "ppf"}]), "Enter the amount")
    has_error(old([{"k": "g1", "v": 100, "cash": 200}]), "Cash")
    has_error(old([{"k": "ddb", "v": 1}, {"k": "ddb", "v": 1}]), "only once")


# ---------------------------------------------------------------- the list

def test_how_many_each_client_sees():
    assert {who: len(via.offered(status)) for who, status in WHO.items()} == {"ind": 57, "huf": 31, "firm": 16, "co": 18, "coop": 16, "aop": 15}


def test_labels_and_sections_match_the_sample_list():
    """dropdown-list.csv: nothing left out, nothing renamed, the same order (kept as a list here, the file is not in the repo)."""
    assert [d.k for d in via.LIST] == ("li epf ppf elss principal stamp tuition fd5 nsc ssy scss potd ulip annuity supf nabard tier2 c80o ccc ccd1 ccd1b ccd2 cch1 cch2 d1 d2 dc1 dc2 dm1 dm2 dd ddb e ee eea eeb "
                                       "g1 g2 g3 g4 gg gga ggb ggc ia iab iac ib iba ic ie jja jjaa la1 la1a m p qqb rrb tta ttb u").split()


# ---------------------------------------------------------------- on the sheet

def walk(items):
    for i in items:
        yield i
        yield from walk(i.get("children") or [])


def item(payload, **want):
    return next(i for i in walk(payload["tree"]) if all(i.get(k) == v for k, v in want.items()))


def picker(payload):
    return item(payload, type="picker", key="via_slot")


def add(comp, k, amount=None, **boxes):
    row = cs.insert_row(comp, via.ITEM[k].node)
    if amount is not None or boxes:
        cs.save_schedule(comp, row, {**boxes, **({} if amount is None else {"amount": str(amount)})})
    row.refresh_from_db()
    return row


def income(comp, amount, savings=0, deposits=0):
    """An income with interest, so that the gross total income is what the example says."""
    bank = [{"kind": k, "bank": "Demo Bank", "amount": str(v)} for k, v in (("savings", savings), ("fd", deposits)) if v]
    if bank:
        cs.save_schedule(comp, cs.insert_row(comp, "os_bank_interest"), {"items": bank})
    row = cs.insert_row(comp, "os_other")
    cs.save_schedule(comp, row, {"items": [{"description": "Demo", "amount": str(amount - savings - deposits)}]}) if row.sheet_node.node_type == "schedule" else \
        cs.apply_changes(comp, [{"row_id": row.id, "value": str(amount - savings - deposits)}])


def allowed(comp, row):
    e = Engine(comp)
    return e.run().row_values[row.id]


def codes(payload):
    return [i["code"] for i in payload["issues"] if not i["resolved"]]


def older(comp, year):
    comp.client.date_of_birth = comp.client.date_of_birth.replace(year=year)
    comp.client.save()
    return comp


def test_asha_verma_on_the_sheet(make_comp):
    """Salary by her Form 16, the employer's NPS taken from it once, PPF saved with 0 allowed: total income 12,55,000."""
    from test_form16_form import ASHA as FORM16
    comp = make_comp("new")
    cs.save_schedule(comp, salary_route(comp, "sal_form16", employer_block(comp)), FORM16)
    cs.save_schedule(comp, cs.insert_row(comp, "os_bank_interest"), {"items": [{"kind": "savings", "bank": "Demo Bank", "amount": "10000"}, {"kind": "fd", "bank": "Demo Bank", "amount": "20000"}]})
    cs.insert_row(comp, "d_80ccd2")
    ppf = add(comp, "ppf", 150000, policy="DEMO1")
    p = cs.recalculate(comp)
    assert (D(p["totals"]["gti"]), D(p["totals"]["via_total"]), D(p["totals"]["total_income"])) == (1363000, 108000, 1255000)
    shown = item(p, row_id=ppf.id)
    assert (shown["inner"], shown["value"], shown["col"], shown["edit_col"]) == ("150000.00", "0.00", 2, 1)
    assert shown["said"]["notes"] == ["Not allowed in the new regime. Saved for comparison."]
    # the saved PPF counts in the comparison
    assert Engine(comp, regime="old").run().row_values[ppf.id] == 150000


def test_demo_client_2_on_the_sheet(make_comp):
    comp = make_comp("old")
    income(comp, 3759500, savings=12000)
    for k, v, boxes in (("ppf", 180000, {"policy": "DEMO2"}), ("d1", 22000, {"insurer": "Demo Insurance", "policy": "DEMO3"}), ("ccd1b", 50000, {"pran": "DEMO4"}), ("tta", None, {})):
        add(comp, k, v, **boxes)
    t = cs.recalculate(comp)["totals"]
    assert (D(t["gti"]), D(t["via_total"]), D(t["total_income"])) == (3759500, 232000, 3527500)


def test_demo_client_3_on_the_sheet(make_comp):
    comp = older(make_comp("old"), 1953)
    income(comp, 1166000, savings=20000, deposits=400000)
    for k, v, boxes in (("scss", 100000, {"policy": "DEMO5"}), ("d1", 45000, {"insurer": "Demo Insurance", "policy": "DEMO6"}), ("g1", 20000, {"donee": "Demo Fund", "pan": "AAATD0000D"}), ("ttb", None, {})):
        add(comp, k, v, **boxes)
    t = cs.recalculate(comp)["totals"]
    assert (D(t["gti"]), D(t["via_total"]), D(t["total_income"])) == (1166000, 215000, 951000)


@pytest.mark.parametrize("regime", ["new", "old"])
def test_the_drop_down_shows_the_whole_list_in_its_order(make_comp, regime):
    p = picker(cs.recalculate(make_comp(regime)))
    assert [o["key"] for o in p["options"]] == [d.node for d in via.offered("INDIVIDUAL")] and p["list_size"] == 57
    notes = {o["key"]: o["note"] for o in p["options"]}
    free = {k for k, note in notes.items() if not note}
    assert free == ({"d_80ccd2", "v_cch2", "v_jjaa", "v_la1a"} if regime == "new" else set(notes))
    assert {n for n in notes.values() if n} <= {"old regime only"}
    assert next(o["label"] for o in p["options"] if o["key"] == "v_ccd1b") == "80CCD(1B): Own contribution to NPS, extra 50,000"


def test_an_item_marked_one_is_offered_once_the_others_again(make_comp):
    comp = make_comp("old")
    add(comp, "ppf", 1000), add(comp, "ppf", 2000), add(comp, "ddb", 1000)
    keys = {o["key"] for o in picker(cs.recalculate(comp))["options"]}
    assert "v_ppf" in keys and "v_ddb" not in keys
    with pytest.raises(BusinessRuleError, match="already added"):
        cs.insert_row(comp, "v_ddb")


def test_a_non_resident_is_not_offered_what_is_for_residents(make_comp):
    comp = make_comp("old")
    comp.client.residential_status = "non_resident"
    comp.client.save()
    p = picker(cs.recalculate(comp))
    assert not {"v_dd", "v_ddb", "v_ttb", "v_u"} & {o["key"] for o in p["options"]} and p["list_size"] == 57 - len([d for d in via.LIST if d.res and "INDIVIDUAL" in d.statuses])


SAMPLE = {"n": "1200", "t": "Demo 1", "d": "2020-05-10", "c": True}


@pytest.mark.parametrize("part", range(3))
def test_every_item_is_picked_saved_and_opened_again(firm, preparer, part):
    """Each item of the list for each kind of client: with every box filled, it opens with what was saved."""
    import datetime as dt
    from apps.core.models import Client
    letter = {"INDIVIDUAL": "P", "HUF": "H", "FIRM": "F", "DOMESTIC_CO": "C", "COOP": "A", "AOP": "A"}
    seen = set()
    for n, status in enumerate(WHO.values()):
        client = Client.objects.create(firm=firm, name=f"Demo {status}", pan=f"ABC{letter[status]}D{1000 + n}K", assessee_status=status, date_of_birth=dt.date(1980, 5, 5), residential_status="resident")
        comp = cs.create_computation(firm, client, "2026-27", None, preparer)
        for d in via.offered(status)[part::3]:
            seen.add(d.k)
            row = cs.insert_row(comp, d.node)
            if d.k == via.NPS:
                continue  # its amount and its form are the salary's
            boxes = {b: SAMPLE[via.BOX[b][1]] for b in d.box}
            cs.save_schedule(comp, row, {**boxes, **({} if d.auto else {"amount": "54321"})})
            opened = cs.schedule_payload(comp, ComputationRow.objects.get(pk=row.id))
            want = {b: v.upper().replace(" ", "") if b in via.UPPER else v for b, v in boxes.items()}
            assert opened["data"] == {**want, "amount": None if d.auto else "54321"}, (status, d.k)
            assert opened["outputs"]["item"]["label"].startswith(d.label.split(",")[0].split("{")[0]), d.k
        cs.recalculate(comp)
    assert len(seen) > 15


def test_a_balance_of_nothing_is_an_answer(make_comp):
    comp = make_comp("old")
    income(comp, 1000000)
    loan = {"lender": "Demo Bank", "account": "1", "date": "2020-05-10", "loan": "100000"}
    row = add(comp, "e", 5000, **loan)
    assert "VIA002" in codes(cs.recalculate(comp))
    cs.save_schedule(comp, row, {**loan, "balance": "0", "amount": "5000"})
    assert "VIA002" not in codes(cs.recalculate(comp))


def test_the_amount_is_typed_on_the_sheet_and_the_details_stay(make_comp):
    comp = make_comp("old")
    income(comp, 1000000)
    row = add(comp, "li", 40000, policy="LIC 1")
    cs.apply_changes(comp, [{"row_id": row.id, "value": "50000"}])
    row.refresh_from_db()
    assert allowed(comp, row) == 50000 and cs.schedule_payload(comp, row)["data"] == {"policy": "LIC 1", "amount": "50000"}
    auto = add(comp, "u", severe=True, ia="1")
    with pytest.raises(BusinessRuleError, match="fills by itself"):
        cs.apply_changes(comp, [{"row_id": auto.id, "value": "5"}])
    assert allowed(comp, auto) == 125000


def test_the_window_shows_the_effect_before_it_is_saved(make_comp):
    comp = make_comp("old")
    income(comp, 1000000)
    row = add(comp, "d1")
    out = cs.preview_schedule(comp, row, {"amount": "60000", "senior": True})["item"]
    assert (D(out["allowed"]), out["notes"][0]) == (50000, "Limited to 50,000.")
    row.refresh_from_db()
    assert row.value is None and not ScheduleData.objects.filter(row=row).exists()


# ---------------------------------------------------------------- with the rows of before

def test_rows_of_before_keep_their_amounts_and_share_the_limit(make_comp):
    comp = make_comp("old")
    income(comp, 2000000)
    lic = cs.insert_row(comp, "d_80c")
    cs.apply_changes(comp, [{"row_id": lic.id, "value": "100000"}])
    health = cs.insert_row(comp, "d_80d")
    cs.save_schedule(comp, health, {"items": [{"kind": "self_premium", "insurer": "A", "policy": "1", "amount": "20000"}]})
    before = Engine(comp).run()
    ppf, d1 = add(comp, "ppf", 90000, policy="1"), add(comp, "d1", 20000, insurer="A", policy="2")
    r = Engine(comp).run()
    assert (r.total("group_80cce"), r.total("d_80d")) == (before.total("group_80cce"), before.total("d_80d")) == (100000, 20000)
    assert (r.row_values[ppf.id], r.row_values[d1.id], r.total("via_total")) == (50000, 5000, 175000)


def test_rows_of_before_are_not_offered_any_more(make_comp):
    comp = make_comp("old")
    p = cs.recalculate(comp)
    assert not {o["key"] for o in picker(p)["options"]} & via.SUPERSEDED
    assert not any(i["key"] == "via_80c" for i in walk(p["tree"]))
    u = cs.insert_row(comp, "d_80u")
    cs.save_schedule(comp, u, {"severity": "normal"})
    p = cs.recalculate(comp)
    assert item(p, row_id=u.id)["value"] == "75000.00" and "v_u" not in {o["key"] for o in picker(p)["options"]}


def test_80g_shares_the_qualifying_limit_with_the_form_of_before(make_comp):
    comp = make_comp("old")
    income(comp, 1000000)
    cs.save_schedule(comp, cs.insert_row(comp, "d_80g"), {"donations": [{"kind": "50_limit", "donee": "A", "donee_pan": "AAATA0000A", "amount": "60000", "mode": "bank"}]})
    new = add(comp, "g4", 100000, donee="B", pan="AAATB0000B", arn="1")
    r = Engine(comp).run()
    assert (r.total("d_80g"), r.row_values[new.id]) == (30000, 20000)  # limit 1,00,000: 60,000 used, half of the 40,000 left


@pytest.mark.parametrize("kinds, label", [(["government"], "80CCH(2)"), (["own"], "80CCH(1)"), (["government", "own"], "80CCH(1) and 80CCH(2)")])
def test_80cch_of_before_says_whose_contribution_it_is(make_comp, kinds, label):
    comp = make_comp("old")
    row = cs.insert_row(comp, "d_80cch")
    cs.save_schedule(comp, row, {"items": [{"kind": k, "amount": "10000"} for k in kinds]})
    shown = item(cs.recalculate(comp), row_id=row.id)
    assert shown["label"].startswith(label + ":" if len(kinds) == 1 else label) and D(shown["value"]) == 10000 * len(kinds)


def test_80cch_typed_without_details_asks_the_ca(make_comp):
    comp = make_comp("new")
    row = cs.insert_row(comp, "d_80cch")
    cs.apply_changes(comp, [{"row_id": row.id, "value": "10000"}])
    shown = item(cs.recalculate(comp), row_id=row.id)
    assert shown["value"] == "10000.00" and "80CCH(1) or 80CCH(2)?" in shown["note"]


# ---------------------------------------------------------------- what it needs from the rest of the return

def test_80gg_and_80g_rest_on_the_income_left(make_comp):
    comp = make_comp("old")
    income(comp, 600000)
    rent, gift = add(comp, "gg", 180000, months="12", ba="1"), add(comp, "g3", 90000, donee="A", pan="AAATA0000A")
    r = Engine(comp).run()
    assert (r.row_values[rent.id], r.row_values[gift.id]) == (60000, 54000)  # 10% of 6,00,000 - 60,000


def test_a_late_return_loses_what_needs_the_due_date(make_comp):
    comp = make_comp("old")
    income(comp, 1000000)
    row = add(comp, "qqb", 200000, audit="1")
    assert allowed(comp, row) == 200000
    import datetime as dt
    cs.set_expected_filing_date(comp, dt.date(2026, 12, 20))
    comp.save()
    comp.refresh_from_db()
    assert allowed(comp, row) == 0
    assert "s.80AC" in item(cs.recalculate(comp), row_id=row.id)["said"]["notes"][0]


def test_80jjaa_needs_business_income(make_comp):
    comp = make_comp("new")
    income(comp, 1000000)
    row = add(comp, "jjaa", 5000, audit="1", year="1")
    p = cs.recalculate(comp)
    assert allowed(comp, row) == 0 and "VIA001" in codes(p)
    assert "only against business income" in item(p, row_id=row.id)["said"]["errors"][0]


def test_just_picked_says_nothing_in_red_but_holds_back_the_return(make_comp):
    comp = make_comp("old")
    row = add(comp, "ppf")
    p = cs.recalculate(comp)
    assert item(p, row_id=row.id)["said"]["errors"] == [] and "VIA001" in codes(p) and "ROW001" not in codes(p)


def test_the_form_follows_the_deduction(make_comp):
    comp = make_comp("old")
    income(comp, 1000000)
    form = lambda: cs.recalculate(comp)["computation"]["form_choice"]["recommended"]
    assert form() == "ITR-1"
    add(comp, "qqb", 1000, audit="1")
    assert form() == "ITR-2"
    add(comp, "iba", 1000, audit="1")
    assert form() == "ITR-3"
    assert "These rows need ITR-3, not ITR-1." in item(cs.recalculate(comp), key="chapter_via")["said"]["notes"]


# ---------------------------------------------------------------- the return file

def filed(comp):
    from apps.filing import itr1
    from apps.filing.info import answers
    e = Engine(comp)
    return itr1.build(comp, e, e.run(), answers(comp))[0]["ITR"]["ITR1"]


ADDRESS = "12 Demo Road, Mysuru, Karnataka 570001"
GIFT = {"donee": "Demo Fund", "address": ADDRESS, "pan": "AAATD0000D", "ref": "UTR1", "ifsc": "SBIN0001234"}
LOAN = {"lender": "Demo Bank", "account": "EL1", "date": "2021-06-01", "loan": "500000", "balance": "300000"}


def test_the_return_file_holds_every_schedule(make_comp):
    from test_stage3 import lists, salaried
    comp = older(make_comp("old"), 1970)
    salaried(comp, "2400000", "300000")
    for k, v, boxes in (("li", 100000, {"policy": "LIC1"}), ("ppf", 80000, {"policy": "PPF1"}), ("ccd1b", 50000, {"pran": "110012345678"}), ("d1", 20000, {"insurer": "Demo Insurance", "policy": "H1"}),
                        ("dc1", 6000, {}), ("d2", 60000, {"insurer": "Demo Insurance", "policy": "H2", "senior": True}), ("dd", None, {"relation": "Mother", "ia": "123456789012345", "dpan": "ABCPD1234E"}),
                        ("ddb", 90000, {"disease": "Dementia"}), ("e", 40000, LOAN), ("eeb", 160000, {**LOAN, "vehicle": "KA01AB1234"}),
                        ("g1", 12000, {**GIFT, "cash": "1000"}), ("g4", 50000, {**GIFT, "donee": "Demo Trust", "pan": "AAATE0000E", "arn": "1"}),
                        ("gga", 10000, {**GIFT, "clause": "Scientific research", "pan": "AAATF0000F"}), ("ggc", 5000, {"party": "Demo Party", "ppan": "AAATG0000G", "paid": "2025-09-01", "ref": "U2", "ifsc": "SBIN0001234"}),
                        ("u", None, {"ia": "223456789012345", "severe": True})):
        add(comp, k, v, **boxes)
    found = lists(comp)
    assert [(e["path"], e["error"], e["value"]) for e in found["errors"]] == []
    r, e = filed(comp), Engine(comp)
    result, inc = e.run(), r["ITR1_IncomeDeductions"]
    assert inc["DeductUndChapVIA"]["TotalChapVIADeductions"] == int(result.total("via_total"))
    assert inc["DeductUndChapVIA"]["Section80C"] == 150000 and inc["UsrDeductUndChapVIA"]["Section80C"] == 180000
    assert [x["IdentificationNo"] for x in r["Schedule80C"]["Schedule80CDtls"]] == ["LIC1", "PPF1"] and r["Schedule80C"]["TotalAmt"] == 180000
    health = r["Schedule80D"]["Sec80DSelfFamSrCtznHealth"]
    assert (health["SelfAndFamily"], health["PrevHlthChckUpSlfFam"], health["ParentsSeniorCitizen"], health["EligibleAmountOfDedn"]) == (25000, 5000, 50000, 75000)
    assert r["Schedule80DD"]["DependentType"] == "5" and r["Schedule80U"]["NatureOfDisability"] == "2" and r["Schedule80U"]["DeductionAmount"] == 125000
    assert r["Schedule80E"]["Schedule80EDtls"][0]["LoanTknFrom"] == "B" and inc["DeductUndChapVIA"]["Section80EEB"] == 150000
    whole = r["Schedule80G"]["Don100Percent"]["DoneeWithPan"][0]
    assert whole["AddressDetail"] == {"AddrDetail": "12 Demo Road", "CityOrTownOrDistrict": "Mysuru", "StateCode": "15", "PinCode": 570001}
    assert (whole["DonationAmtCash"], whole["DonationAmtOtherMode"], whole["EligibleDonationAmt"]) == (1000, 11000, 12000)
    assert r["Schedule80GGA"]["DonationDtlsSciRsrchRuralDev"][0]["RelevantClauseUndrDedClaimed"] == "80GGA2a" and r["Schedule80GGC"]["TotalEligibleDonationAmt80GGC"] == 5000


def test_the_file_joins_the_row_of_before_with_the_list(make_comp):
    from test_stage3 import salaried
    comp = make_comp("old")
    salaried(comp, "2400000", "300000")
    cs.save_schedule(comp, cs.insert_row(comp, "d_80c"), {"items": [{"kind": "ppf", "description": "PPF1", "amount": "60000"}]})
    add(comp, "li", 50000, policy="LIC1")
    r = filed(comp)
    assert [(x["IdentificationNo"], x["Amount"]) for x in r["Schedule80C"]["Schedule80CDtls"]] == [("PPF1", 60000), ("LIC1", 50000)]
    assert r["ITR1_IncomeDeductions"]["DeductUndChapVIA"]["Section80C"] == 110000


@pytest.mark.parametrize("text, city, state, pin", [(ADDRESS, "Mysuru", "15", "570001"), ("Mysuru", "", "", ""), ("4 Hill Road, Pune 411001, Maharashtra", "Pune", "19", "411001"), ("", "", "", "")])
def test_an_address_in_one_line(text, city, state, pin):
    from apps.filing.joined import address_parts
    got = address_parts(text)
    assert (got["city"], got["state"], got["pin"]) == (city, state, pin)
