"""Part D of the firm's instructions of 24-12-2026: the calculators that salary.js does not cover. Every working that rests on
facts only the CA can check asks for the CA (SAL019). Expected amounts are worked out by hand in the comments."""
import pytest

from apps.computation import services as cs
from conftest import employer_block
from test_salary_fix import salary
from test_salary_part_b import money, working
from test_salary_part_c import one, under

SBI = {"principal": "600000", "sbi_rate": "9", "charged_rate": "4", "months": "12"}


def perq(comp, what, basic=600000, **detail) -> dict:
    """What the form says of one perquisite."""
    return working(comp, salary(comp, basic, s17_2=[{"kind": what, "detail": detail}]))["items"]["s17_2"][0]


def asked(comp) -> list[str]:
    return [i["message"] for i in cs.recalculate(comp)["issues"] if i["code"] == "SAL019" and not i["resolved"]]


def employer(comp, **data):
    cs.save_schedule(comp, employer_block(comp), {"name": "ACME", **data})


# ---------------------------------------------------------------- the flag

def test_d_the_ca_is_asked_until_the_box_is_ticked_and_the_figure_counts_either_way(make_comp):
    comp = make_comp("old")
    car = {"owner": "employer", "use": "personal", "running_cost": "60000", "car_cost": "800000"}
    assert money(perq(comp, "car", **car)["net"]) == 140000  # 60,000 + 10% of 8,00,000
    assert len(asked(comp)) == 1 and "Motor car" in asked(comp)[0] and "only privately" in asked(comp)[0]
    assert money(perq(comp, "car", ca_confirmed=True, **car)["net"]) == 140000 and asked(comp) == []


@pytest.mark.parametrize("car,asks", [
    ({"owner": "employer", "use": "mixed"}, False), ({"owner": "employer", "use": "official"}, False),
    ({"owner": "employee", "use": "mixed", "expenses_by": "employer", "running_cost": "90000"}, True),
    ({"owner": "employee", "use": "personal", "expenses_by": "employee"}, False),
    ({"basis": "given", "given_value": "20000", "use": "personal"}, False)])
def test_d_which_cars_need_the_ca(make_comp, car, asks):
    comp = make_comp("new")
    perq(comp, "car", **car)
    assert bool(asked(comp)) is asks


# ---------------------------------------------------------------- loan, car, leave travel

def test_d_a_medical_loan_is_charged_only_on_what_insurance_repaid(make_comp):
    comp = make_comp("new")
    assert money(perq(comp, "loan", **SBI)["net"]) == 30000 and asked(comp) == []  # 6,00,000 x 5%
    assert money(perq(comp, "loan", medical=True, **SBI)["net"]) == 0 and "specified disease" in asked(comp)[0]
    assert money(perq(comp, "loan", medical=True, reimbursed="200000", **SBI)["net"]) == 10000  # 2,00,000 x 5%


@pytest.mark.parametrize("loan,net", [("20000", 0), ("20001", 2000.1), ("150000", 15000)])
def test_d_loans_up_to_20000_in_all_are_not_charged(make_comp, loan, net):
    out = perq(make_comp("new"), "loan", principal=loan, sbi_rate="10", charged_rate="0", months="12")  # 10% for a year
    assert round(float(out["net"])) == round(net)


@pytest.mark.parametrize("journey,fare,exempt", [("1", "", 50000), ("2", "42000", 42000), ("carry", "42000", 42000), ("more", "42000", 0)])
def test_d_leave_travel_is_the_least_of_received_spent_and_the_fare_limit(make_comp, journey, fare, exempt):
    comp = make_comp("old")
    row = salary(comp, 600000, allowances=[{"kind": "lta", "detail": {"received": "60000", "cost": "50000", "fare_limit": fare, "journey": journey}}])
    out = working(comp, row)["items"]["allowances"][0]
    assert money(out["exempt"]) == exempt and bool(asked(comp)) is bool(exempt)
    used = [x["label"] for x in out["sub"]["lines"] if x["note"].startswith("used")]
    assert used == ([] if not exempt else ["Fare limit of Rule 2B"] if fare else ["Spent on fares"])
    assert money(working(under(comp, "new"), row)["items"]["allowances"][0]["exempt"]) == 0 and asked(comp) == []


@pytest.mark.parametrize("more,exempt", [({}, 24000), ({"cost": "20000"}, 20000), ({"cost": "20000", "fare_limit": "18000"}, 18000), ({"journey": "more"}, 0)])
def test_d_leave_travel_concession_has_the_same_limits(make_comp, more, exempt):
    comp = make_comp("old")  # value 69,000, recovered 45,000: net 24,000
    out = working(comp, salary(comp, 600000, s17_2=[{"kind": "ltc", "value": "69000", "recovered": "45000"}], exempt_perqs=[{"kind": "ltc", "amount": "24000", **more}]))
    assert money(out["items"]["exempt_perqs"][0]["amount"]) == exempt and money(out["total"]) == 624000 - exempt


# ---------------------------------------------------------------- allowances by place and post

@pytest.mark.parametrize("kind,more", [("transport_duty", {}), ("tribal", {}), ("underground", {}), ("counter_insurgency", {}), ("active_field", {}), ("island", {}),
                                       ("border", {"place": "1"}), ("hilly", {"place": "3"}), ("field", {"place": "field"}), ("altitude", {"place": "low"})])
def test_d_area_and_duty_allowances_ask_for_the_ca_only_where_something_is_exempt(make_comp, kind, more):
    comp = make_comp("old")
    first = money(one(comp, kind, **more)["exempt"])
    assert first > 0 and len(asked(comp)) == 1
    under(comp, "new")
    assert asked(comp) == []
    under(comp, "old")
    assert money(one(comp, kind, ca_confirmed=True, **more)["exempt"]) == first and asked(comp) == []


# ---------------------------------------------------------------- medical treatment

@pytest.mark.parametrize("detail,net", [
    ({"kind": "other", "value": "90000", "recovered": "10000"}, 80000), ({"kind": "own", "value": "90000"}, 0), ({"kind": "government", "value": "90000"}, 0),
    ({"kind": "prescribed", "value": "90000"}, 0), ({"kind": "insurance", "value": "90000"}, 0),
    ({"kind": "abroad", "value": "500000", "rbi_limit": "400000", "travel": "100000", "gti": "800000"}, 100000),  # stay above the limit: 1,00,000; travel free
    ({"kind": "abroad", "value": "500000", "rbi_limit": "400000", "travel": "100000", "gti": "800001"}, 200000),  # the travel is charged too
    ({"kind": "abroad", "value": "500000", "rbi_limit": "500000", "travel": "100000"}, 100000)])  # income not entered: not left out
def test_d_medical_treatment(make_comp, detail, net):
    comp = make_comp("new")
    assert money(perq(comp, "medical", **detail)["net"]) == net and len(asked(comp)) == 1


# ---------------------------------------------------------------- transport and the specified employee

@pytest.mark.parametrize("basic,said,net,why", [
    (475000, {}, 0, "not a specified employee"),  # 4,75,000 - 75,000 = 4,00,000: not above the limit
    (475001, {}, 20000, "above 4,00,000"), (300000, {"is_director": True}, 20000, "a director"), (300000, {"has_voting_power": True}, 20000, "voting power"),
    (300000, {"specified_employee": "yes"}, 20000, "as said"), (900000, {"specified_employee": "no", "is_director": True}, 0, "as said")])
def test_d_transport_is_charged_to_a_specified_employee_only(make_comp, basic, said, net, why):
    comp = make_comp("new")
    employer(comp, **said)
    out = perq(comp, "transport", basic, value="25000", recovered="5000")
    assert money(out["net"]) == net and why in out["note"]


@pytest.mark.parametrize("kind", ["office", "carrier"])
def test_d_transport_that_is_never_a_perquisite(make_comp, kind):
    assert money(perq(make_comp("new"), "transport", 900000, kind=kind, value="25000")["net"]) == 0


def test_d_a_value_saved_before_the_working_existed_is_kept(make_comp):
    comp = make_comp("new")
    out = working(comp, salary(comp, 600000, s17_2=[{"kind": "medical", "value": "30000", "recovered": "5000", "description": "Bills"}, {"kind": "transport", "value": "8000"}]))
    assert [money(i["net"]) for i in out["items"]["s17_2"]] == [25000, 8000]


# ---------------------------------------------------------------- which figure was used

def test_d_the_figure_taken_is_named(make_comp):
    comp = make_comp("new")  # 15/26 x 52,000 x 10 = 3,00,000, below the 5,00,000 received
    out = working(comp, salary(comp, 600000, s17_1=[{"kind": "gratuity", "detail": {"received": "500000", "covered": True, "last_drawn": "52000", "years": "10"}}]))
    row = next(i for i in out["items"]["s17_1"] if i.get("sub"))
    assert money(row["exempt"]) == 300000 and [x["label"] for x in row["sub"]["lines"] if x["note"].startswith("used")] == ["15/26 x last drawn salary x 10 years"]
