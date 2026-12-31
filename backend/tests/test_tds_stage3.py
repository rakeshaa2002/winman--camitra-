"""TDS stage 3T: the salary return, 24Q and 138. Prompt section 5. The name of a test starts with the number of the item.

5.10 is the reason for this file: whatever is entered for a person comes to the same total income and the same tax in the income tax
module and in the salary table of the TDS return, to the rupee, because one engine works out both."""
import time

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.computation import services as cs
from apps.computation.engine import Engine
from apps.computation.models import Computation, ComputationRow
from apps.core.models import AuditLog, Client
from apps.tds import returns, salary
from apps.tds.models import RESIDENT, SALARY, Deductee, TdsConsent, TdsDeduction, TdsRight, TdsSalary
from conftest import day_is, employer_block, not_yet_loaded
from tests.test_salary_fix import salary as put_salary
from tests.test_salary_part_c import lists
from tests.test_tds_stage2 import api, boss, ok, refused, tan  # noqa: F401 (fixtures)
from tests.tdskit import D, challan_of, day, payee, ret_of

pytestmark = pytest.mark.django_db

FY, AY = "2025-26", "2026-27"
MEERA = "ABCPM4821K"
HRA = {"kind": "hra", "received": "100000", "rent_paid": "120000", "city": "other", "landlord_name": "Asha Landlord", "landlord_pan": "ABCPL1234K"}


@pytest.fixture
def ret(tan):
    return ret_of(tan, SALARY, FY, 4)


@pytest.fixture
def meera(tan):
    return payee(tan.client, "Meera Rao", MEERA, employee_id="E1")


def at(ret, who=None, more=""):
    return f"/api/tds/returns/{ret.id}/salary" + (f"/{who.id}" if who else "") + more


def table(api, ret):
    return ok(api.get(at(ret)))


def row(api, ret, who):
    return next(r for r in table(api, ret)["block"]["rows"] if r["row_id"] == who.id)


def amount(v):
    return D(str(v or 0))


def enter(api, comp, basic, **blocks):
    """The details of a salary, saved as the window saves them."""
    from apps.computation.models import ScheduleData
    part = put_salary(comp, basic, **blocks)
    ok(api.put(f"/api/computations/{comp.id}/schedule/{part.id}", {"data": ScheduleData.objects.get(row=part).data}, format="json"))
    return part


@pytest.fixture
def logged_in(preparer):
    """With a token, as the browser: only then a change knows its user."""
    from rest_framework.authtoken.models import Token
    from rest_framework.test import APIClient
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=preparer).key}")
    return c


def deduct(ret, who, tax, on, amount=50000):
    return TdsDeduction.objects.create(ret=ret, deductee=who, code="92B", amount=D(amount), paid_on=day(on), deducted_on=day(on), taxed_on=D(amount), rate=0, tax=D(tax))


# ---------------------------------------------------------------- 5.10 the two screens agree

def every_row(comp, block):
    """Each row of the full lists of the salary form once, as test_salary_part_c does."""
    picked = {}
    for name, p in lists(comp, block).items():
        for o in p["options"]:
            if o["key"] in ("lta", "own"):
                continue
            item = {**p["kinds"][o["key"]]["blank"], "kind": o["key"]}
            for f in p["kinds"][o["key"]]["fields"]:
                if f["type"] == "amount":
                    if f.get("in_detail"):
                        item["detail"] = {**item["detail"], f["name"]: "1000"}
                    elif f["name"] != "recovered":
                        item[f["name"]] = "1000"
                elif f["type"] == "text" and f["name"] in ("under_section", "description"):
                    item[f["name"]] = "As stated"
                elif f["name"] == "place":
                    item["place"] = f["options"][1][0]
            picked.setdefault(name, []).append(item)
    return picked


CASES = {
    "winman a": (600000, {"allowances": [{**HRA}, {"kind": "hostel_1", "received": "12000"}]}),
    "winman b, the plain rows": (1500000, {"allowances": [{**HRA, "received": "350000", "rent_paid": "400000"}, {"kind": "conveyance", "received": "56000"}]}),
    "just under the rebate": (1275000, {}),
    "marginal relief": (1290000, {}),
    "below the standard deduction": (40000, {}),
    "with surcharge": (6200000, {"s17_1": [{"kind": "bonus", "amount": "350000"}]}),
    "arrears and commission": (900000, {"s17_1": [{"kind": "commission", "amount": "50000", "turnover": "yes"}]}),
    "perquisites": (1800000, {"s17_2": [{"kind": "other", "value": "84000", "recovered": "12000"}]}),
}


@pytest.mark.parametrize("regime", ["old", "new"])
@pytest.mark.parametrize("name", [*CASES, "every row of the lists"])
def test_5_10_the_same_salary_gives_the_same_income_and_tax_on_both_screens(api, make_comp, ret, meera, regime, name):  # noqa: F811
    own = make_comp(regime)
    s = ok(api.post(at(ret, meera)))
    ok(api.patch(at(ret, meera), {"regime": regime}, format="json"))
    ok(api.post(at(ret, meera, "/parts")))
    employee = Computation.objects.get(pk=s["computation"])
    basic, items = CASES.get(name) or (600000, None)
    if items is None:
        items = every_row(own, employer_block(own))
    enter(api, own, basic, **items)
    enter(api, employee, basic, **items)
    there, here = Engine(own).run(), row(api, ret, meera)["values"]
    assert there.total("total_income") or name == "below the standard deduction"
    for column, key in (("total_income", "total_income"), ("net_tax", "net_tax_liability"), ("rebate", "rebate_87a"), ("surcharge", "surcharge"), ("cess", "cess"), ("std", "std_deduction")):
        assert amount(here[column]) == there.total(key), (column, here[column], there.total(key))
    assert here["regime"] == regime


@pytest.mark.parametrize("regime", ["old", "new"])
@pytest.mark.parametrize("kind,born", [("", 1988), ("S", 1960), ("V", 1942)])
def test_5_10_the_age_the_employer_gives_leads_to_the_tax_of_that_age(api, firm, preparer, ret, meera, regime, kind, born):  # noqa: F811
    client = Client.objects.create(firm=firm, name="Meera Rao", pan=MEERA, date_of_birth=day(f"15-06-{born}"), residential_status="resident")
    own = cs.create_computation(firm, client, AY, regime, preparer)
    put_salary(own, 1700000)
    ok(api.post(at(ret), {"id": meera.id, "regime": regime, "employee_type": kind, "s17_1": 1700000}, format="json"), 201)
    here = row(api, ret, meera)["values"]
    assert (amount(here["total_income"]), amount(here["net_tax"])) == (Engine(own).run().total("total_income"), Engine(own).run().total("net_tax_liability"))


def test_5_10_other_income_and_deductions_too(api, make_comp, ret, meera):  # noqa: F811
    own = make_comp("old")
    ok(api.post(at(ret), {"id": meera.id, "regime": "old", "s17_1": 1500000, "ptax": 2400, "other_income": 40000, "c80": 180000, "e80": 25000}, format="json"), 201)
    put_salary(own, 1500000)
    block = employer_block(own)
    cs.apply_changes(own, [{"node_key": "pt_employer", "block_row_id": block.id, "value": "2400"}])
    for node, value in (("os_other", 40000), ("v_c80o", 180000), ("v_e", 25000)):
        r = cs.insert_row(own, node)
        cs.apply_changes(own, [{"row_id": r.id, "value": str(value)}])
    there, here = Engine(own).run(), row(api, ret, meera)["values"]
    # 15,00,000 - 50,000 - 2,400 = 14,47,600; + 40,000 = 14,87,600; - 1,50,000 (of 1,80,000) - 25,000 = 13,12,600
    assert amount(here["total_income"]) == there.total("total_income") == 1312600
    assert amount(here["net_tax"]) == there.total("net_tax_liability")
    assert amount(here["c80"]) == 180000, "the table shows what was typed"
    detail = ok(api.get(at(ret, meera)))
    assert next(x for x in detail["compare"] if x["key"] == "via_total")["old"] == "175000.00", "and the limit is applied"


def test_5_1_there_is_no_second_engine():
    """The TDS module never works out an income or a tax itself: no slab, no rebate and no standard deduction is read in it but to
    ask whether they are there."""
    import inspect
    text = inspect.getsource(salary)
    for word in ("TaxSlab", "slab_tax", "surcharge_rate", "cess_rate"):
        assert word not in text


# ---------------------------------------------------------------- 5.2, 5.9 the year

def test_5_9_a_year_that_is_not_loaded_is_said_and_nothing_is_worked_out(api, tan, meera):  # noqa: F811
    not_yet_loaded("2027-28")
    ret = ret_of(tan, SALARY, "2026-27", 4)
    t = table(api, ret)
    assert "Not loaded for Tax Year 2026-27" in t["not_loaded"] and "earlier year are not used" in t["not_loaded"]
    assert t["block"]["rows"] == [] and not t["block"]["can_add"]
    refused(api.post(at(ret, meera)), "Not loaded")
    refused(api.post(at(ret), {"id": meera.id, "s17_1": 100}, format="json"), "Not loaded")
    assert not TdsSalary.objects.exists() and not Client.everyone.exclude(employee_of=None).exists()


def test_5_2_the_quarters_before_the_last_say_where_the_salary_goes(api, tan, meera):  # noqa: F811
    first = ret_of(tan, SALARY, FY, 1)
    assert "Quarter 4 of 2025-26" in table(api, first)["note"]
    ok(api.post(at(first), {"id": meera.id, "regime": "new", "s17_1": 1500000}, format="json"), 201)
    last = ret_of(tan, SALARY, FY, 4)
    assert row(api, last, meera)["values"]["s17_1"] == row(api, first, meera)["values"]["s17_1"], "one salary for the year"
    assert table(api, last)["note"] == ""
    refused(api.get(at(ret_of(tan, RESIDENT, FY, 4))), "Only the return for salaries", code=404)


# ---------------------------------------------------------------- 5.3, 5.5 the table

def test_5_3_every_column_of_the_prompt_is_there(api, ret):  # noqa: F811
    labels = [c["label"] for c in table(api, ret)["block"]["columns"]]
    wanted = ("Employee ID", "Name", "PAN", "Designation", "Employed from", "Employed to", "Type", "Regime", "Salary 17(1)", "Perquisites 17(2)", "Profits in lieu 17(3)", "Exempt allowances", "Salary, other employers",
              "Standard deduction", "Entertainment allowance", "Professional tax", "Other income", "House property", "80C, 80CCC, 80CCD(1)", "80D", "80E", "80G", "Other Chapter VI-A", "Income tax", "Rebate 87A", "Relief 89",
              "Net tax", "TDS here", "TDS, other employers", "TDS, superannuation fund", "Still to deduct")
    assert [w for w in wanted if w not in labels] == []


def test_5_5_what_is_worked_out_cannot_be_typed(api, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "s17_1": 1500000}, format="json"), 201)
    r = row(api, ret, meera)
    assert not {"std", "tax", "rebate", "net_tax", "here", "left", "total_income", "cess", "surcharge", "exempt"} & set(r["editable"])
    before = r["values"]
    ok(api.patch(at(ret, meera), {"designation": "Clerk"}, format="json"))
    assert row(api, ret, meera)["values"] == {**before, "designation": "Clerk"}


def test_a_new_row_makes_the_employee_and_the_salary(api, ret):  # noqa: F811
    ok(api.post(at(ret), {"rows": [{"name": "Kiran Demo", "pan": "ABCPK1111K", "employee_id": "E7", "s17_1": 800000, "regime": "new"}, {"name": "Lata Demo", "s17_1": 300000}]}, format="json"), 201)
    rows = {r["values"]["name"]: r["values"] for r in table(api, ret)["block"]["rows"]}
    assert set(rows) == {"Kiran Demo", "Lata Demo"} and amount(rows["Kiran Demo"]["std"]) == 75000
    assert "ABCPK1111K" not in str(rows), "the PAN is masked"
    refused(api.post(at(ret), {"name": "Kiran Again", "pan": "ABCPK1111K"}, format="json"), "has this PAN already", code=409)
    refused(api.post(at(ret), {"rows": [{"name": "Good", "s17_1": 5}, {"name": "Bad", "s17_1": "abc"}]}, format="json"), "1 row not saved")
    assert not Deductee.objects.filter(name="Good").exists()


def test_pasted_rows_find_the_employees_who_are_there(api, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"rows": [{"name": "RAO, Meera", "pan": MEERA, "s17_1": 700000}]}, format="json"), 201)
    assert Deductee.objects.count() == 1 and Deductee.objects.get().name == "Meera Rao"
    assert amount(row(api, ret, meera)["values"]["s17_1"]) == 700000
    refused(api.post(at(ret), {"rows": [{"name": "Meera Rao", "employee_id": "E1", "s17_1": 5}]}, format="json"), "has a salary for 2025-26 already")
    refused(api.post(at(ret), {"rows": [{"name": "Somebody Else", "employee_id": "E1", "s17_1": 5}]}, format="json"), "has this employee ID already")
    assert amount(row(api, ret, meera)["values"]["s17_1"]) == 700000


def test_a_figure_behind_which_details_stand_is_changed_there(api, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "s17_1": 700000}, format="json"), 201)
    part = ok(api.post(at(ret, meera, "/parts")))["row"]
    comp = TdsSalary.objects.get().computation
    assert ComputationRow.objects.get(pk=part).sheet_node.key == "sal_detail"
    assert amount(row(api, ret, meera)["values"]["s17_1"]) == 700000, "the total that was typed is kept"
    refused(api.patch(at(ret, meera), {"s17_1": 5}, format="json"), "comes from the details behind it")
    enter(api, comp, 900000, allowances=[HRA])
    r = row(api, ret, meera)
    assert amount(r["values"]["s17_1"]) == 1000000 and "s17_1" not in r["editable"]
    assert ok(api.post(at(ret, meera, "/parts")))["row"] == part, "it is opened, not made again"


def test_the_salary_of_another_employer_is_one_figure_of_its_own(api, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "regime": "new", "s17_1": 900000, "other_salary": 700000}, format="json"), 201)
    v = row(api, ret, meera)["values"]
    # one standard deduction for both: 16,00,000 - 75,000
    assert (amount(v["other_salary"]), amount(v["s17_1"]), amount(v["total_income"])) == (700000, 900000, 1525000)
    ok(api.patch(at(ret, meera), {"other_salary": 0}, format="json"))
    assert amount(row(api, ret, meera)["values"]["total_income"]) == 825000


# ---------------------------------------------------------------- 5.4 the windows

def test_5_4_the_windows_are_those_of_the_income_tax_module(api, ret, meera):  # noqa: F811
    s = ok(api.post(at(ret, meera)))
    comp, part = s["computation"], ok(api.post(at(ret, meera, "/parts")))["row"]
    schedule = ok(api.get(f"/api/computations/{comp}/schedule?row_id={part}"))
    named = {x["picker"]["name"] for x in schedule["schema"]["sections"] if "picker" in x}
    assert {"s17_1", "allowances", "s17_2", "exempt_perqs", "s17_3"} <= named
    tree = str(ok(api.get(f"/api/computations/{comp}"))["tree"])
    for head in ("House property", "Chapter VI-A"):
        assert head.lower() in tree.lower()
    for not_here in ("capital_gains", "'business'", "advance_tax"):
        assert not_here not in tree
    sections = {d.section for d in __import__("apps.computation.deductions", fromlist=["NODES"]).NODES.values()}
    assert {"80DD", "80DDB", "80EE", "80EEA", "80EEB", "80GG", "80GGA", "80QQB", "80RRB", "80U"} <= sections


def test_5_4_landlords_lenders_and_the_fund(api, boss, ret, meera):  # noqa: F811
    ok(api.post(at(ret, meera)))
    comp = TdsSalary.objects.get().computation
    ok(api.post(at(ret, meera, "/parts")))
    enter(api, comp, 600000, allowances=[HRA])
    found = ok(api.get(at(ret, meera)))["found_parties"]
    assert [(p["kind"], p["name"]) for p in found] == [("LANDLORD", "Asha Landlord")] and "ABCPL1234K" not in str(found)
    d = ok(api.post(at(ret, meera, "/parties")))
    assert d["taken"] == 1 and d["found_parties"] == [] and "ABCPL1234K" not in str(d)
    kept = d["parties"][0]
    d = ok(api.patch(at(ret, meera), {"parties": [kept, {"kind": "LENDER", "name": "Demo Housing Finance", "pan": "AAACD9999E"}], "fund_name": "Demo Fund", "fund_from": "2015-04-01", "fund_to": "2025-09-30", "fund_amount": 90000,
                                              "fund_rate": "12.3456", "fund_tds": 9000}, format="json"))
    assert [p["name"] for p in d["parties"]] == ["Asha Landlord", "Demo Housing Finance"] and d["fund"]["fund_rate"] == "12.3456"
    s = TdsSalary.objects.get()
    assert s.parties.get(kind="LANDLORD").pan == "ABCPL1234K", "a masked number that comes back changes nothing"
    refused(api.patch(at(ret, meera), {"parties": [{"kind": "LANDLORD", "name": f"L{n}"} for n in range(5)]}, format="json"), "room for 4 landlords")
    refused(api.patch(at(ret, meera), {"fund_from": "2025-04-01", "fund_to": "2024-04-01"}, format="json"), "before the first")
    who = s.parties.get(kind="LANDLORD").id
    assert ok(boss.post("/api/tds/reveal", {"what": "party", "id": who}, format="json"))["number"] == "ABCPL1234K"
    assert AuditLog.objects.filter(action="revealed", record_id=str(who)).exists()


# ---------------------------------------------------------------- 5.6, 5.8 what is still to be deducted

def test_5_6_the_tax_of_a_fund_is_shown_but_not_taken_off(api, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "regime": "new", "s17_1": 1575000}, format="json"), 201)  # 15,00,000: 1,05,000 + 4%
    deduct(ret, meera, 60000, "31-01-2026")
    ok(api.patch(at(ret, meera), {"other_tds": 10000, "fund_tds": 5000}, format="json"))
    v = row(api, ret, meera)["values"]
    assert (amount(v["net_tax"]), amount(v["here"]), amount(v["fund_tds"]), amount(v["left"])) == (109200, 60000, 5000, 39200)
    assert "CA to confirm" in next(c["hint"] for c in table(api, ret)["block"]["columns"] if c["name"] == "fund_tds")


def test_5_8_the_tax_still_open_is_spread_over_the_months_that_are_left(api, tan, meera):  # noqa: F811
    day_is(2025, 10, 10)
    ret = ret_of(tan, SALARY, FY, 3)
    ok(api.post(at(ret), {"id": meera.id, "regime": "new", "s17_1": 1575000}, format="json"), 201)
    for q, on in ((1, "30-06-2025"), (2, "30-09-2025")):
        deduct(ret_of(tan, SALARY, FY, q), meera, 25000, on)
    m = ok(api.get(at(ret, meera)))["monthly"]
    assert (m["months"], amount(m["open"]), amount(m["amount"])) == (6, 59200, 9867)  # October to March; 59,200 / 6, rounded up
    deduct(ret, meera, 9867, "31-10-2025")
    m = ok(api.get(at(ret, meera)))["monthly"]
    assert (m["months"], amount(m["amount"])) == (5, 9867), "October is done: 49,333 over five months"
    ok(api.patch(at(ret, meera), {"employed_to": "2025-12-31"}, format="json"))
    assert ok(api.get(at(ret, meera)))["monthly"]["months"] == 2
    day_is(2026, 7, 31)
    assert ok(api.get(at(ret, meera)))["monthly"] == {"months": 0, "from": "", "amount": "49333.00", "open": "49333.00"}, "the year is over: all of it at once"


def test_a_return_that_was_corrected_counts_once(api, tan, meera):  # noqa: F811
    ret = ret_of(tan, SALARY, FY, 4)
    ok(api.post(at(ret), {"id": meera.id, "regime": "new", "s17_1": 1575000}, format="json"), 201)
    old = ret_of(tan, SALARY, FY, 1)
    deduct(old, meera, 25000, "30-06-2025")
    old.superseded = True
    old.save()
    deduct(ret_of(tan, SALARY, FY, 1, kind="CORRECTION", number=1, previous=old), meera, 26000, "30-06-2025")
    assert amount(row(api, ret, meera)["values"]["here"]) == 26000


# ---------------------------------------------------------------- 5.7 an employee who is also a client

CONSENT = {"given_on": "2026-06-01", "how": "Signed letter"}


def test_5_7_from_the_employees_own_computation_only_with_consent(logged_in, make_comp, ret, meera):
    api = logged_in
    own = make_comp("old")
    put_salary(own, 1200000, allowances=[HRA])
    r = cs.insert_row(own, "v_c80o")
    cs.apply_changes(own, [{"row_id": r.id, "value": "150000"}])
    ok(api.post(at(ret, meera)))
    body = {"way": "IN"}
    refused(api.post(at(ret, meera, "/own"), body, format="json"), "Write down when and how the employee agreed")
    refused(api.post(at(ret, meera, "/own"), {**body, "consent": {**CONSENT, "given_on": "2027-01-01"}}, format="json"), "still to come")
    assert not TdsConsent.objects.exists()
    ok(api.post(at(ret, meera, "/own"), {**body, "consent": CONSENT}, format="json"))
    v, there = row(api, ret, meera)["values"], Engine(own).run()
    assert v["regime"] == "old" and amount(v["total_income"]) == there.total("total_income") and amount(v["net_tax"]) == there.total("net_tax_liability")
    assert ok(api.get(at(ret, meera, "/own")))["same"]
    c = TdsConsent.objects.get()
    assert (c.way, c.how, c.client_id) == ("IN", "Signed letter", own.client_id) and c.created_by is not None
    ok(api.patch(at(ret, meera), {"e80": 10000}, format="json"))
    seen = ok(api.get(at(ret, meera, "/own")))
    assert not seen["same"] and {x["key"] for x in seen["lines"] if x["differs"]} >= {"via_total", "total_income", "net_tax"}
    asked = refused(api.post(at(ret, meera, "/own"), {**body, "consent": CONSENT}, format="json"), "say which to keep", code=409)
    assert asked["lines"], "both are shown side by side"
    ok(api.post(at(ret, meera, "/own"), {**body, "consent": CONSENT, "replace": True}, format="json"))
    assert ok(api.get(at(ret, meera, "/own")))["same"]
    assert Engine(own).run().total("total_income") == there.total("total_income"), "their own return was only read"


def test_5_7_the_other_way_fills_the_return_from_the_salary(api, client_meera, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "regime": "new", "s17_1": 1575000, "c80": 50000, "other_income": 20000}, format="json"), 201)
    deduct(ret, meera, 60000, "31-01-2026")
    done = ok(api.post(at(ret, meera, "/own"), {"way": "OUT", "consent": CONSENT}, format="json"))
    own = Computation.objects.get(pk=done["computation"])
    assert own.client_id == client_meera.id
    result, v = Engine(own).run(), row(api, ret, meera)["values"]
    assert result.total("total_income") == amount(v["total_income"]) and result.total("net_tax_liability") == amount(v["net_tax"])
    assert result.total("tds_salary") == 60000 if ("tds_salary", None) in result.values else True
    assert ComputationRow.objects.filter(computation=own, sheet_node__key="employer", meta__tan="BLRD12345E").count() == 1
    refused(api.post(at(ret, meera, "/own"), {"way": "OUT", "consent": CONSENT}, format="json"), "say which to keep", code=409)
    ok(api.patch(at(ret, meera), {"s17_1": 1600000}, format="json"))
    ok(api.post(at(ret, meera, "/own"), {"way": "OUT", "consent": CONSENT, "replace": True}, format="json"))
    assert Engine(own).run().total("salaries") == 1525000 and ComputationRow.objects.filter(computation=own, sheet_node__key="v_c80o").count() == 1


def test_5_7_no_client_with_this_pan(api, ret, tan):  # noqa: F811
    who = payee(tan.client, "Nobody", "ABCPN2222K")
    assert ok(api.post(at(ret, who)))["own"] is None
    refused(api.get(at(ret, who, "/own")), "No client of the firm", code=404)


def test_5_7_a_client_of_another_firm_is_not_found(api, ret, meera):  # noqa: F811
    from apps.core.models import Firm
    Client.objects.create(firm=Firm.objects.create(name="Other & Co"), name="Meera Rao", pan=MEERA, date_of_birth=day("15-06-1988"))
    assert ok(api.post(at(ret, meera)))["own"] is None


# ---------------------------------------------------------------- the record behind it is nobody's client

def test_the_record_of_an_employee_is_in_no_list_and_opens_only_from_here(api, tan, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "s17_1": 1500000}, format="json"), 201)
    record = Client.everyone.get(employee_of=tan.client)
    comp = TdsSalary.objects.get().computation
    assert record.pan == "" and not Client.objects.filter(pk=record.pk).exists()
    for address in ("/api/clients", "/api/computations", "/api/practice/pipeline", "/api/practice/board", "/api/calendar"):
        r = api.get(address)
        if r.status_code == 200:
            assert "Meera Rao" not in r.content.decode(), address
    ok(api.get(f"/api/computations/{comp.id}"))
    for address, body in ((f"/api/computations/{comp.id}/status", {"status": "in_review"}), (f"/api/computations/{comp.id}/next-return", {})):
        r = api.post(address, body, format="json")
        assert r.status_code == 404 and "TDS return" in r.content.decode(), address


def test_without_the_right_nobody_sees_or_changes_a_salary(api, boss, firm, preparer, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "s17_1": 1500000}, format="json"), 201)
    comp = TdsSalary.objects.get().computation
    TdsRight.objects.create(firm=firm, role="preparer", right="PREPARE", allowed=False)
    ok(api.get(at(ret)))
    refused(api.patch(at(ret, meera), {"s17_1": 5}, format="json"), "does not have the right", code=403)
    part = ComputationRow.objects.filter(computation=comp, sheet_node__key="sal_form16").first()
    r = api.put(f"/api/computations/{comp.id}/schedule/{part.id}", {"data": {"salary": []}}, format="json")
    assert r.status_code == 403, "the windows ask for the same right"
    TdsRight.objects.create(firm=firm, role="preparer", right="VIEW", allowed=False)
    refused(api.get(at(ret)), "does not have the right", code=403)
    assert api.get(f"/api/computations/{comp.id}").status_code == 403


def test_another_firm_never_reads_a_salary(ret, meera, api):  # noqa: F811
    from rest_framework.test import APIClient

    from apps.core.models import Firm, User
    ok(api.post(at(ret), {"id": meera.id, "s17_1": 1500000}, format="json"), 201)
    comp = TdsSalary.objects.get().computation
    other = APIClient()
    other.force_authenticate(User.objects.create_user("spy", password="x", firm=Firm.objects.create(name="Other & Co"), role="partner"))
    for address in (at(ret), at(ret, meera), at(ret, meera, "/own"), f"/api/computations/{comp.id}"):
        assert other.get(address).status_code == 404, address
    assert other.patch(at(ret, meera), {"s17_1": 1}, format="json").status_code == 404


# ---------------------------------------------------------------- employees who change, leave and are joined

def test_a_changed_employee_changes_the_record(api, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "regime": "old", "s17_1": 700000}, format="json"), 201)
    before = amount(row(api, ret, meera)["values"]["net_tax"])
    ok(api.patch(f"/api/tds/payees/{meera.id}", {"employee_type": "V", "name": "Meera Rao Senior"}, format="json"))
    v = row(api, ret, meera)["values"]
    assert amount(v["net_tax"]) < before, "80 and above: nil up to 5,00,000"
    assert TdsSalary.objects.get().computation.client.name == "Meera Rao Senior"


def test_a_salary_is_taken_out_and_the_deductions_stay(api, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "s17_1": 700000}, format="json"), 201)
    deduct(ret, meera, 5000, "31-01-2026")
    refused(api.delete(f"/api/tds/payees/{meera.id}"), "Delete those first", code=409)
    assert api.delete(at(ret, meera)).status_code == 204
    assert not TdsSalary.objects.exists() and not Client.everyone.exclude(employee_of=None).exists() and not Computation.objects.filter(client__employee_of__isnull=False).exists()
    r = row(api, ret, meera)
    assert amount(r["values"]["here"]) == 5000 and "salary of the year is not entered" in str(r["remarks"])


def test_joining_two_records_takes_the_salary_along(api, tan, ret, meera):  # noqa: F811
    twin = payee(tan.client, "Mira Rao", "")
    ok(api.post(at(ret), {"id": twin.id, "s17_1": 700000}, format="json"), 201)
    refused(api.delete(f"/api/tds/payees/{twin.id}"), "has a salary for 2025-26", code=409)
    ok(api.post("/api/tds/payees/join", {"keep": meera.id, "other": twin.id}, format="json"))
    assert TdsSalary.objects.get().deductee_id == meera.id and TdsSalary.objects.get().computation.client.name == "Meera Rao"
    third = payee(tan.client, "M Rao", "")
    ok(api.post(at(ret), {"id": third.id, "s17_1": 1}, format="json"), 201)
    refused(api.post("/api/tds/payees/join", {"keep": meera.id, "other": third.id}, format="json"), "Both have a salary for 2025-26", code=409)


def test_a_filed_return_keeps_its_salaries(api, ret, meera):  # noqa: F811
    ok(api.post(at(ret), {"id": meera.id, "s17_1": 700000}, format="json"), 201)
    returns.TdsReturn.objects.filter(pk=ret.pk).update(status="READY")
    refused(api.patch(at(ret, meera), {"s17_1": 5}, format="json"), "Take it back to draft")
    assert row(api, ret, meera)["editable"] == []


def test_many_employees_are_read_quickly(api, ret, tan):  # noqa: F811
    people = [payee(tan.client, f"Employee {n:03}", "") for n in range(12)]
    for p in people:
        ok(api.post(at(ret), {"id": p.id, "s17_1": 900000}, format="json"), 201)
    with CaptureQueriesContext(connection, ) as few:
        table(api, ret)
    for n in range(60):
        payee(tan.client, f"Other {n:03}", "")
    with CaptureQueriesContext(connection) as many:
        start = time.perf_counter()
        assert len(table(api, ret)["block"]["rows"]) == 72
        took = time.perf_counter() - start
    assert len(many) <= len(few) + 1, "the number of queries does not grow with the employees"
    assert took < 3


def test_5_3_the_regime_told_to_the_employer_counts_after_the_due_date_of_a_return(api, ret, meera):
    """s.115BAC(6) binds the employee's own return to its due date, not what the employer deducts by."""
    enter(api, salary.open_(ret, meera).computation, 1500000)
    before = row(api, ret, meera)["values"]
    day_is(2026, 12, 27)
    ok(api.patch(at(ret, meera), {"regime": "old"}, format="json"))
    late = row(api, ret, meera)["values"]
    assert late["regime"] == "old" and amount(late["net_tax"]) > amount(before["net_tax"]) > 0
    assert "The year is over" in str(row(api, ret, meera)["remarks"]) and "has left" not in str(row(api, ret, meera)["remarks"])
    ok(api.patch(at(ret, meera), {"regime": "new"}, format="json"))
    assert row(api, ret, meera)["values"]["net_tax"] == before["net_tax"], "no interest and no late fee gets into the tax to deduct"


def test_5_7_after_the_due_date_the_own_return_still_fills_the_salary_with_its_regime(logged_in, make_comp, ret, meera):
    own = make_comp("old")
    put_salary(own, 1200000, allowances=[HRA])
    day_is(2026, 12, 27)
    ok(logged_in.post(at(ret, meera)))
    ok(logged_in.post(at(ret, meera, "/own"), {"way": "IN", "consent": CONSENT}, format="json"))
    s = salary.find(ret, meera)
    assert s.computation.filing_regime == "old"
    assert amount(s.figures["by"]["old"]["total_income"]) == Engine(own).run().total("total_income") > 0
