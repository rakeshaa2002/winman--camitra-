"""TDS stage 6T: the payment sheet, the draft and the return file. Prompt section 8 with its tests 8.8. Every PAN and TAN is made up; the return files are the official samples."""
import os
import re
from pathlib import Path

import pytest
from rest_framework.test import APIClient

from apps.tds import deductor, law
from apps.tds.making import fvu, writer
from apps.tds.models import NON_RESIDENT, RESIDENT, SALARY, TCS, DeductorProfile, TanRegistration, TdsDeduction, TdsLayout, TdsReturn
from conftest import day_is
from tests.tdskit import D, challan_of, company, day, pay, payee, ret_of, tan_of
from tests.test_tds_stage2 import ok, refused
from tests.test_tds_stage5 import bring, sample, step

pytestmark = pytest.mark.django_db


@pytest.fixture
def api(preparer):
    c = APIClient()
    c.force_authenticate(preparer)
    return c


@pytest.fixture
def tan(firm):
    return tan_of(company(firm))


# ---------------------------------------------------------------- 8.8 the official samples, in and out again

OF_ITS_MAKER = {("FH", "made_on"), ("FH", "utility")}
# The samples of 24Q, 27Q and 27EQ are from 2007 and 2008. What the format has changed since: the section moved from the challan to its rows, the cheque number went, and the fee, the reference of a payee without a
# PAN, the status and the other questions about a payee came. Nothing else may differ.
SINCE = {("CD", "section"), ("CD", "cheque"), ("CD", "fee"), ("DD", "code"), ("DD", "pan_ref"), ("DD", "status"), ("DD", "book_entry"), ("DD", "opting_out"), ("DD", "non_resident")}
OF_THIS_ONE = {
    "26QRQ1": {("DD", "name")},  # four names with one PAN: here it is one person
    "24QRQ1": SINCE | {("DD", "employee_id")},  # the employer's own number of a person
    "27QRQ1": SINCE,
    "27EQRQ1": SINCE | {("CD", "tax"), ("CD", "cess"), ("CD", "rows_tax"), ("CD", "rows_cess"), ("DD", "tax"), ("DD", "cess"), ("DD", "rate")},  # cess of TCS is part of the tax here; the sums are compared below
}
MISSING_THERE = {"minor_head", "status_code", "rate_basis", "remittance", "country"}  # what these old samples do not have, and a file of today needs


def moved(name: str, purpose: str, fy: int) -> list[list[str]]:
    """An official sample with its dates moved to a year this format is for: some are from 2007. Payments with one and the same number become three."""
    rows = [r.rstrip("\r").split("^") for r in sample(name).decode("latin-1").splitlines()]
    layout = TdsLayout.objects.get(law="1961", purpose=purpose, part="", kind="REGULAR")
    by = {r: [f[0] for f in x] for r, x in layout.records.items()}
    dates = {r: [i for i, f in enumerate(x) if f[2].upper() == "DATE"] for r, x in layout.records.items()}
    shift = fy - int(rows[1][by["BH"].index("fy")][:4])
    for r in rows:
        for i in dates[r[1]]:
            if i < len(r) and re.fullmatch(r"\d{8}", r[i]):
                r[i] = f"{r[i][:4]}{int(r[i][4:]) + shift}"
    head = rows[1]
    for k, y in (("fy", fy), ("ay", fy + 1)):
        head[by["BH"].index(k)] = f"{y}{(y + 1) % 100:02d}"
    seen = set()
    for r in rows:
        if r[1] == "CD":
            at = by["CD"].index("serial_no")
            while r[at] in seen:
                r[at] = f"{int(r[at]) + 1:05d}"
            seen.add(r[at])
    return rows


@pytest.mark.parametrize("name,purpose", [("26QRQ1", RESIDENT), ("24QRQ1", SALARY), ("27QRQ1", NON_RESIDENT), ("27EQRQ1", TCS)])
def test_8_8_a_sample_comes_out_as_it_went_in(api, firm, name, purpose):
    rows = moved(name, purpose, 2020)
    tan = tan_of(company(firm), rows[1][12])
    TanRegistration.objects.filter(pk=tan.pk).update(deductor_type=rows[1][31])
    ret = ret_of(tan, purpose, "2020-21")
    step(api, bring(api, ret, f"{name}.txt", ("\r\n".join("^".join(r) for r in rows) + "\r\n").encode("latin-1")), "save")
    ret = TdsReturn.objects.get(pk=ret.pk)
    ret.answers = {"address_changed": "N", "p_address_changed": "N"}
    made = writer.write(ret, {"earlier_filed": "N"})
    names = {r: [f[0] for f in x] for r, x in made.layout.records.items()}
    differ = []
    for a, b in zip(rows, (x.split("^") for x in made.lines), strict=True):
        assert a[:2] == b[:2] and len(b) == len(names[b[1]])
        differ += [(b[1], int(b[0]), k, a[i] if i < len(a) else "", b[i]) for i, k in enumerate(names[b[1]]) if (a[i] if i < len(a) else "") != b[i]]
    assert [d for d in differ if (d[0], d[2]) not in OF_ITS_MAKER | OF_THIS_ONE[name]] == []
    totals = lambda lines, record, *keys: [sum(float(x[names[record].index(k)] or 0) for k in keys) for x in lines if x[1] == record]
    ours = [x.split("^") for x in made.lines]
    for record, keys in (("CD", ("tax", "surcharge", "cess")), ("CD", ("rows_tax", "rows_surcharge", "rows_cess")), ("DD", ("tax", "surcharge", "cess") if "tax" in names["DD"] else ("total",))):
        assert totals(rows, record, *keys) == totals(ours, record, *keys)
    assert {p["field"] for p in made.problems} <= (MISSING_THERE if name != "26QRQ1" else set()), made.problems
    assert made.text.endswith("\r\n") and made.text.isascii()


# ---------------------------------------------------------------- 8.4 and 8.8 the department's own utility

def _fvu(version):
    return pytest.mark.skipif(bool(fvu.missing(version)), reason="FVU is not set up here: CAMITRA_FVU_DIR")


OFFICE = {"pan": "AAAGD1234E", "name": "OFFICE OF THE DEMO CONTROLLER", "branch": "NA", "door": "12", "road": "MARKET ROAD", "area": "OLD TOWN", "city": "BENGALURU", "district": "BENGALURU", "state": "15", "pincode": "560001", "country": "INDIA",
          "mobile_code": "91", "mobile": "9800000001", "phone": "22334455", "std": "080", "email": "office@example.com", "ministry": "01", "pao": "PAO1", "ddo": "DDO1", "ain": "1000005",
          "p_name": "ASHA DEMO", "p_designation": "OFFICER", "p_pan": "ABCPA5678L", "p_door": "12", "p_road": "MARKET ROAD", "p_area": "OLD TOWN", "p_city": "BENGALURU", "p_district": "BENGALURU", "p_state": "15", "p_pincode": "560001", "p_country": "INDIA",
          "p_mobile_code": "91", "p_mobile": "9800000002", "p_email": "asha@example.com"}
RECEIPTS = ("1000206", "1000215", "1000224", "1000233")  # made up, with the check digit the utility wants
ANSWERS = {"earlier_filed": "N"}


@pytest.fixture
def office(firm):
    """A government office pays by book entry. The utility wants no file of the bank for that, so all of the layout can be checked with made-up data."""
    tan = tan_of(company(firm, "AAAGD1234E", "Office of the Demo Controller"), "BLRD12345E")
    tan.deductor_type = "A"
    tan.save()
    for fy in ("2025-26", "2026-27"):
        law_boxes = {b.key for part in deductor.boxes(law.of_year(fy).code, "A") for b in part}
        DeductorProfile.objects.create(tan=tan, fy=fy, data={k: v for k, v in OFFICE.items() if k in law_boxes})
    return tan


def by_book(tan, tax, date, n=0, **more):
    c = challan_of(tan, tax, date, book_entry=True, bsr=RECEIPTS[n], serial_no=f"{n + 1:05d}", **more)
    c.minor_head = ""
    c.save()
    return c


def checked(ret):
    ret.answers = {"address_changed": "N", "p_address_changed": "N"}
    made = writer.write(ret, ANSWERS)
    assert made.problems == [], made.problems
    if os.environ.get("KEEP_FVU"):
        at = Path(os.environ["KEEP_FVU"]) / f"m_{ret.purpose[:3]}{ret.fy[2:4]}Q{ret.quarter}"
        at.mkdir(exist_ok=True)
        (at / "M.txt").write_bytes(made.text.encode())
    got = fvu.run(made.text, made.layout.facts["checker"])
    assert got.state == fvu.GOOD, (got.said, got.errors, made.lines)
    print(sorted((k, n, len(raw)) for k, n, raw in got.files))
    return made, got


@_fvu("1.2")
def test_fvu_140_two_challans_four_payees(office):
    ret = ret_of(office)
    a, b = by_book(office, "3000", "30-04-2026"), by_book(office, "4000", "31-05-2026", 1)
    a.codes.create(code="1023", tax=D("3000"))
    b.codes.create(code="1027", tax=D("4000"))
    pay(ret, payee(office.client), "1023", "200000", "10-04-2026", a)
    pay(ret, payee(office.client, "Meena Builder", "ABCPM4321M"), "1023", "100000", "20-04-2026", a)
    pay(ret, payee(office.client, "Asha Consultant", "ABCPA5678L"), "1027", "30000", "12-05-2026", b, tax=D("3000"), rate=D("10"))
    pay(ret, payee(office.client, "Dev Adviser", "ABCPD5678L"), "1027", "10000", "12-05-2026", b, tax=D("1000"), rate=D("10"))
    checked(ret)


@_fvu("9.5")
def test_fvu_26q_of_2025_26(office):
    ret = ret_of(office, fy="2025-26", quarter=4)
    a = by_book(office, "5000", "30-04-2026", fy="2025-26", quarter=4, section="94C")
    pay(ret, payee(office.client), "94C", "200000", "10-01-2026", a)
    pay(ret, payee(office.client, "Meena Builder", "ABCPM4321M"), "94C", "300000", "20-03-2026", a)
    checked(ret)


@_fvu("1.2")
def test_fvu_138_of_the_second_quarter(office):
    ret = ret_of(office, SALARY, quarter=2)
    c = by_book(office, "15000", "31-08-2026", purpose=SALARY, quarter=2)
    c.codes.create(code="1001", tax=D("15000"))
    for name, pan, tax in (("Meera Rao", "ABCPM4821K", "9000"), ("Ravi Kumar", "ABCPK1212L", "6000")):
        pay(ret, payee(office.client, name, pan, employee_id="E7"), "1001", "150000", "31-07-2026", c, tax=D(tax), rate=0, typed="TAX")
    day_is(2026, 10, 15)
    checked(ret)


@_fvu("1.2")
def test_fvu_144_one_non_resident(office):
    ret = ret_of(office, NON_RESIDENT)
    c = by_book(office, "20800", "30-06-2026", purpose=NON_RESIDENT)
    c.codes.create(code="1057", tax=D("20800"))
    who = payee(office.client, "Demo Overseas Limited", "AABCD4321M", country="221", status_code="1", tin="T1234567A", address="1 Demo Street, Singapore", email="tax@example.com", phone="6561234567")
    pay(ret, who, "1057", "100000", "10-06-2026", c, tax=D("20800"), rate=D("20.8"), extra={"remittance": "21", "rate_basis": "A", "grossing_up": "N", "ack_15ca": ""})
    checked(ret)


@_fvu("1.2")
def test_fvu_143_one_sale(office):
    ret = ret_of(office, TCS)
    c = by_book(office, "2000", "30-04-2026", purpose=TCS)
    c.codes.create(code="1073", tax=D("2000"))
    pay(ret, payee(office.client, "Demo Scrap Traders", "AABFD4321M", status_code="7"), "1073", "100000", "10-04-2026", c, extra={"resident": "Y"})
    checked(ret)


@_fvu("9.5")
def test_fvu_24q_with_the_salaries_of_the_year(api, office):
    ret = ret_of(office, SALARY, "2025-26", 4)
    meera, dev = payee(office.client, "Meera Rao", "ABCPM4821K", employee_id="1"), payee(office.client, "Dev Naik", "ABCPN4821K", employee_id="2", employed_from=day("01-05-2025"))
    c = by_book(office, "80000", "31-03-2026", purpose=SALARY, fy="2025-26", quarter=4)
    for who, tax in ((meera, "50000"), (dev, "30000")):
        TdsDeduction.objects.create(ret=ret, challan=c, deductee=who, code="92A", amount=D("100000"), paid_on=day("31-03-2026"), deducted_on=day("31-03-2026"), taxed_on=D("100000"), rate=0, tax=D(tax), typed="TAX")
    at = f"/api/tds/returns/{ret.id}/salary"
    ok(api.post(at, {"id": meera.id, "regime": "new", "s17_1": 1575000}, format="json"), 201)
    ok(api.post(at, {"id": dev.id, "regime": "old", "s17_1": 1500000, "ptax": 2400, "other_income": 40000, "c80": 180000, "e80": 25000}, format="json"), 201)
    ok(api.patch(f"{at}/{dev.id}", {"other_tds": 10000, "parties": [{"kind": "LANDLORD", "name": "Asha Landlord", "pan": "ABCPL1234K"}, {"kind": "LENDER", "name": "Demo Housing Finance", "pan": "GOVERNMENT"}],
                                    "fund_name": "Demo Fund", "fund_from": "2015-04-01", "fund_to": "2025-09-30", "fund_amount": 90000, "fund_rate": "10", "fund_tds": 9000}, format="json"))
    made, _ = checked(ret)
    assert made.totals["salaries"] == 2 and sum(x.split("^")[1] == "SD" for x in made.lines) == 2


@_fvu("9.5")
@pytest.mark.parametrize("given", ["21", "16"])
def test_fvu_27q_of_a_payee_without_a_pan(office, given):
    """The old utility takes the foreign address for all six kinds of remittance the text names."""
    ret = ret_of(office, NON_RESIDENT, "2025-26", 4)
    c = by_book(office, "10400", "31-03-2026", purpose=NON_RESIDENT, fy="2025-26", quarter=4)
    who = payee(office.client, "Demo Overseas Limited", "", country="221", status_code="01", tin="T1234567A", address="1 Demo Street, Singapore", email="tax@example.com", phone="6561234567", kind="COMPANY")
    pay(ret, who, "195", "100000", "10-03-2026", c, tax=D("10000"), cess=D("400"), rate=D("10"), reason="C", extra={"remittance": given, "rate_basis": "B", "grossing_up": "N"})
    made, _ = checked(ret)
    assert "Singapore" in made.lines[3]


@_fvu("9.5")
def test_fvu_27eq_one_sale(office):
    ret = ret_of(office, TCS, "2025-26", 4)
    c = by_book(office, "1000", "31-03-2026", purpose=TCS, fy="2025-26", quarter=4)
    pay(ret, payee(office.client, "Demo Scrap Traders", "AABFD4321M", status_code="07"), "E", "100000", "10-03-2026", c, tax=D("1000"), rate=D("1"), extra={"resident": "Y"})
    checked(ret)


@_fvu("1.2")
@pytest.mark.parametrize("known, rows, enough", [(1, 2, False), (4, 5, True), (8, 10, False), (17, 20, True)])
def test_fvu_and_our_own_check_agree_on_how_many_pans_a_tcs_return_needs(office, known, rows, enough):
    """85 of 100 rows, to the nearest whole row. FVU asks it for 143 and 27EQ only."""
    ret, c = ret_of(office, TCS), by_book(office, "900000", "30-04-2026", purpose=TCS)
    c.codes.create(code="1073", tax=D("900000"))
    ret.answers = {"address_changed": "N", "p_address_changed": "N"}
    good, bad = payee(office.client, status_code="7"), payee(office.client, "No Pan Trader", "", status_code="7")
    for n in range(rows):
        more = {} if n < known else {"tax": D("20000"), "rate": D("20"), "reason": "C"}
        pay(ret, good if n < known else bad, "1073", "100000", f"{n + 1:02d}-04-2026", c, extra={"resident": "Y"}, **more)
    made = writer.write(ret, ANSWERS)
    assert [(x["screen"], x["field"]) for x in made.problems] == ([] if enough else [("payees", "pan")])
    got = fvu.run(made.text, made.layout.facts["checker"])
    assert (got.state == fvu.GOOD) is enough and (enough or any("85%" in e["text"] for e in got.errors)), got.errors


@_fvu("1.2")
def test_a_return_of_residents_may_have_many_rows_without_a_pan(office):
    ret, c = ret_of(office), by_book(office, "40000", "30-04-2026")
    c.codes.create(code="1023", tax=D("40000"))
    pay(ret, payee(office.client), "1023", "100000", "11-04-2026", c)
    pay(ret, payee(office.client, "No Pan Trader", ""), "1023", "100000", "10-04-2026", c, tax=D("20000"), rate=D("20"), reason="C")
    checked(ret)
