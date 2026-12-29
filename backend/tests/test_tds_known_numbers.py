"""
What a preparer who knows the old forms looks for: the old number beside the new one, and surcharge and cess typed apart on the salary and the
non-resident form of 2026-27 as before. The return file of 2026-27 has one figure for the three, so there they are their sum. Every PAN and TAN is made up.
"""
import pytest
from rest_framework.test import APIClient

from apps.tds.making import writer
from apps.tds.models import NON_RESIDENT, RESIDENT, SALARY, TdsChallan, TdsDeduction
from conftest import day_is
from tests.tdskit import D, company, pay, payee, ret_of, tan_of
from tests.test_tds_stage2 import ok, refused
from tests.test_tds_stage6 import ANSWERS, _fvu, by_book, checked, office  # noqa: F401  office is a fixture

pytestmark = pytest.mark.django_db
OVERSEAS = {"country": "221", "status_code": "1", "tin": "T1234567A", "address": "1 Demo Street, Singapore", "email": "tax@example.com", "phone": "6561234567"}
REMITTED = {"remittance": "21", "rate_basis": "A", "grossing_up": "N", "ack_15ca": ""}


@pytest.fixture
def api(preparer):
    c = APIClient()
    c.force_authenticate(preparer)
    return c


@pytest.fixture
def tan(firm):
    return tan_of(company(firm))


def columns(api, ret, what):
    return [c["name"] for c in ok(api.get(f"/api/tds/returns/{ret.id}/{what}"))["block"]["columns"]]


def cells(made, record):
    """The lines of one kind in a return file, each as name -> what is written."""
    names = [f[0] for f in made.layout.records[record]]
    return [dict(zip(names, x.split("^"), strict=True)) for x in made.lines if x.split("^")[1] == record]


# ---------------------------------------------------------------- the old number beside the new one

def test_the_old_number_stands_beside_the_new_one(api, tan):
    ret = ret_of(tan, SALARY)
    head = ok(api.get(f"/api/tds/returns/{ret.id}"))
    assert (head["form"], head["earlier"]) == ("138", "24Q")
    assert [(f["form"], f["earlier"]) for f in head["forms"]] == [("138", "24Q"), ("140", "26Q"), ("144", "27Q"), ("143", "27EQ")]
    grid = ok(api.get(f"/api/tds/tans/{tan.id}?fy=2026-27"))
    assert [(f["form"], f["earlier"]) for f in grid["forms"]] == [("138", "24Q"), ("140", "26Q"), ("144", "27Q"), ("143", "27EQ")]


def test_a_year_of_the_old_forms_has_no_number_before(api, tan):
    old = ret_of(tan, SALARY, "2025-26")
    head = ok(api.get(f"/api/tds/returns/{old.id}"))
    assert (head["form"], head["earlier"]) == ("24Q", "") and {f["earlier"] for f in head["forms"]} == {""}
    assert {f["earlier"] for f in ok(api.get(f"/api/tds/tans/{tan.id}?fy=2025-26"))["forms"]} == {""}


# ---------------------------------------------------------------- surcharge and cess apart

@pytest.mark.parametrize("purpose, apart", [(SALARY, True), (NON_RESIDENT, True), (RESIDENT, False), ("TCS", False)])
def test_which_forms_of_2026_27_have_surcharge_and_cess_apart(api, tan, purpose, apart):
    ret = ret_of(tan, purpose)
    for what in ("challans", "deductions"):
        assert ({"surcharge", "cess"} <= set(columns(api, ret, what))) is apart


def test_a_deduction_from_salary_with_surcharge_and_cess(api, tan):
    ret = ret_of(tan, SALARY)
    url = f"/api/tds/returns/{ret.id}/deductions"
    ok(api.post(url, {"rows": [{"name": "Meera Rao", "pan": "ABCPM4821K", "amount": "6000000", "paid_on": "30-04-2026", "code": "1001", "tax": "100000", "surcharge": "10000", "cess": "4400"}]}, format="json"), 201)
    r = TdsDeduction.objects.get(ret=ret)
    assert (r.tax, r.surcharge, r.cess, r.total) == (D(100000), D(10000), D(4400), D(114400))
    row = ok(api.get(url))["block"]["rows"][0]
    assert (D(row["values"]["surcharge"]), D(row["values"]["cess"]), D(row["values"]["total"])) == (D(10000), D(4400), D(114400))
    ok(api.post(url, {"rows": [{"id": r.id, "surcharge": "0", "cess": "4000"}]}, format="json"), 201)
    r.refresh_from_db()
    assert (r.tax, r.surcharge, r.cess, r.total) == (D(100000), D(0), D(4000), D(104000))


def test_a_form_for_residents_still_takes_one_figure(api, tan):
    ret = ret_of(tan)
    refused(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [{"name": "Ravi Contractor", "pan": "ABCPR1234K", "amount": "100000", "paid_on": "05-04-2026", "code": "1023", "surcharge": "10"}]}, format="json"), "no surcharge or cess")
    refused(api.post(f"/api/tds/returns/{ret.id}/challans", {"date": "07-05-2026", "tax": "1000", "surcharge": "10", "section": "1023", "bsr": "0510032", "serial_no": "5"}, format="json"), "enter the whole as tax")
    assert not TdsDeduction.objects.exists() and not TdsChallan.objects.exists()


def test_a_challan_of_salary_with_surcharge_and_cess(api, tan):
    """The payment codes add up to the tax. What there is for deductions is the tax with its surcharge and cess."""
    ret = ret_of(tan, SALARY)
    url = f"/api/tds/returns/{ret.id}/challans"
    pk = ok(api.post(url, {"date": "07-05-2026", "tax": "100000", "surcharge": "10000", "cess": "4400", "interest": "600", "section": "1001", "bsr": "0510032", "serial_no": "5"}, format="json"), 201)["saved"][0]
    c = TdsChallan.objects.get(pk=pk)
    assert (c.tax, c.surcharge, c.cess, c.tax_paid, c.total) == (D(100000), D(10000), D(4400), D(114400), D(115000)) and dict(c.codes.values_list("code", "tax")) == {"1001": D(100000)}
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [{"name": "Meera Rao", "pan": "ABCPM4821K", "amount": "6000000", "paid_on": "30-04-2026", "code": "1001", "tax": "100000", "surcharge": "10000", "cess": "4400", "challan": pk}]}, format="json"), 201)
    row = ok(api.get(url))["block"]["rows"][0]["values"]
    assert (D(row["used"]), D(row["balance"]), D(row["total"])) == (D(114400), D(0), D(115000))


def test_the_file_of_2026_27_has_the_three_as_one_figure(office):
    ret = ret_of(office, SALARY, quarter=2)
    c = by_book(office, "100000", "31-08-2026", purpose=SALARY, quarter=2, surcharge=D("10000"), cess=D("4400"), interest=D("600"))
    c.codes.create(code="1001", tax=D("100000"))
    pay(ret, payee(office.client, "Meera Rao", "ABCPM4821K", employee_id="E7"), "1001", "6000000", "31-07-2026", c, tax=D("100000"), surcharge=D("10000"), cess=D("4400"), rate=0, typed="TAX")
    day_is(2026, 10, 15)
    ret.answers = {"address_changed": "N", "p_address_changed": "N"}
    made = writer.write(ret, ANSWERS)
    assert made.problems == [], made.problems
    (cd,), (dd,) = cells(made, "CD"), cells(made, "DD")
    assert "surcharge" not in cd and "tax" not in dd
    assert (D(cd["tax"]), D(cd["interest"]), D(cd["total"]), D(cd["rows_deposited"]), D(cd["rows_deducted"])) == (D(114400), D(600), D(115000), D(114400), D(114400))
    assert (D(dd["total"]), D(dd["deposited"])) == (D(114400), D(114400))


def test_the_file_of_the_old_forms_keeps_the_three_apart(office):
    ret = ret_of(office, SALARY, "2025-26", 2)
    c = by_book(office, "100000", "31-08-2025", purpose=SALARY, fy="2025-26", quarter=2, section="92B", surcharge=D("10000"), cess=D("4400"))
    pay(ret, payee(office.client, "Meera Rao", "ABCPM4821K", employee_id="E7"), "92B", "6000000", "31-07-2025", c, tax=D("100000"), surcharge=D("10000"), cess=D("4400"), rate=0, typed="TAX")
    day_is(2025, 10, 15)
    made = writer.write(ret, ANSWERS)
    (cd,), (dd,) = cells(made, "CD"), cells(made, "DD")
    assert (D(cd["tax"]), D(cd["surcharge"]), D(cd["cess"])) == (D(dd["tax"]), D(dd["surcharge"]), D(dd["cess"])) == (D(100000), D(10000), D(4400))


# ---------------------------------------------------------------- the department's own utility takes such a file

@_fvu("1.2")
def test_fvu_138_with_surcharge_and_cess(office):
    ret = ret_of(office, SALARY, quarter=2)
    c = by_book(office, "100000", "31-08-2026", purpose=SALARY, quarter=2, surcharge=D("10000"), cess=D("4400"))
    c.codes.create(code="1001", tax=D("100000"))
    pay(ret, payee(office.client, "Meera Rao", "ABCPM4821K", employee_id="E7"), "1001", "6000000", "31-07-2026", c, tax=D("100000"), surcharge=D("10000"), cess=D("4400"), rate=0, typed="TAX")
    day_is(2026, 10, 15)
    checked(ret)


@_fvu("1.2")
def test_fvu_144_with_surcharge_and_cess(office):
    ret = ret_of(office, NON_RESIDENT)
    c = by_book(office, "20000", "30-06-2026", purpose=NON_RESIDENT, surcharge=D("400"), cess=D("816"))
    c.codes.create(code="1057", tax=D("20000"))
    pay(ret, payee(office.client, "Demo Overseas Limited", "AABCD4321M", **OVERSEAS), "1057", "100000", "10-06-2026", c, tax=D("20000"), surcharge=D("400"), cess=D("816"), rate=D("20"), extra=REMITTED)
    checked(ret)
