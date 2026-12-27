"""TDS stage 4T: interest, late fee, the check before filing, PAN and challan checks, the error list. Prompt section 6 with its tests 6.7."""
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.core.models import AuditLog
from apps.tds import bank, checks, findings, interest, pan_check, people
from apps.tds.models import NON_RESIDENT, SALARY, TCS, Deductee, LowerCertificate, TanRegistration, TdsAccepted, TdsChallan, TdsDeduction, TdsFile, TdsParam, TdsReturn, TdsRule
from conftest import day_is
from tests.pdf_maker import make_pdf
from tests.tdskit import D, challan_of, company, day, pay, payee, ret_of, tan_of
from tests.test_tds_stage2 import ok, refused, remarks_of, rows_of

pytestmark = pytest.mark.django_db


@pytest.fixture
def api(preparer):
    c = APIClient()
    c.force_authenticate(preparer)
    return c


@pytest.fixture
def tan(firm):
    return tan_of(company(firm))


def deduct(ret, who, tax, paid, deducted=None, deposited=None, code="1027", **more):
    """A deduction with the tax that was really deducted, and its challan."""
    challan = challan_of(ret.tan, tax, deposited, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter) if deposited else None
    return TdsDeduction.objects.create(ret=ret, challan=challan, deductee=who, code=code, amount=D(tax) * 10, taxed_on=D(tax) * 10, rate=D(10), tax=D(tax), typed="TAX", paid_on=day(paid), deducted_on=day(deducted or paid), **more)


def upload(name, raw):
    return SimpleUploadedFile(name, raw if isinstance(raw, bytes) else raw.encode())


def books(rows):
    from openpyxl import Workbook
    book, out = Workbook(), io.BytesIO()
    for r in rows:
        book.active.append(r)
    book.save(out)
    return out.getvalue()


# ---------------------------------------------------------------- 6.1 interest

LATE_BOTH, LATE_PAID, LATE_DEDUCTED = ("01-07-2026", "02-07-2026", "31-08-2026"), ("29-07-2026", "29-07-2026", "25-08-2026"), ("01-07-2026", "02-07-2026", "07-08-2026")
VIDEO = [("20199", LATE_BOTH, 804), ("20769", LATE_BOTH, 828), ("13577", LATE_BOTH, 540), ("20763", LATE_PAID, 311), ("20762", LATE_PAID, 311), ("45252", LATE_DEDUCTED, 452), ("92146", LATE_DEDUCTED, 921), ("74157", LATE_DEDUCTED, 741)]


def test_6_7_interest_of_the_eight_deductions(tan):
    ret, who = ret_of(tan, quarter=2), payee(tan.client)
    for tax, (paid, deducted, deposited), _ in VIDEO:
        deduct(ret, who, tax, paid, deducted, deposited)
    got = interest.report(ret)
    assert [x["actual"]["total"] for x in got["lines"]] == [want for _, _, want in VIDEO]
    first = got["lines"][0]
    assert (first["actual"]["payment"], first["actual"]["deduction"], first["actual"]["payment_months"], first["actual"]["deduction_months"]) == (603, 201, 2, 1)
    assert got["total"]["actual"]["total"] == 4908 and got["total"]["department"]["total"] == 5528
    assert got["total"]["differs"] == 620 and got["by"] == "department" and got["total"]["left"] == 5528


@pytest.mark.parametrize("deposited, actual, department", [("25-08-2026", 311, 621), ("07-08-2026", 0, 0), ("08-08-2026", 311, 621)])
def test_6_7_the_day_of_deposit(tan, deposited, actual, department):
    ret = ret_of(tan, quarter=2)
    deduct(ret, payee(tan.client), "20763", "29-07-2026", deposited=deposited)
    line = interest.report(ret)["lines"][0]
    assert (line["actual"]["total"], line["department"]["total"]) == (actual, department)
    assert line["due"] == day("07-08-2026")


def test_6_1_tax_of_march_has_until_the_end_of_april(tan):
    ret, who = ret_of(tan, fy="2025-26", quarter=4), payee(tan.client)
    deduct(ret, who, "10000", "10-03-2026", deposited="30-04-2026", code="94J-B")
    deduct(ret, who, "10000", "10-03-2026", deposited="02-05-2026", code="94J-B")
    assert [x["actual"]["total"] for x in interest.report(ret)["lines"]] == [0, 300]


def test_6_1_months_go_by_the_day_also_at_the_end_of_a_month():
    assert len(interest.from_date_to_date(day("31-01-2026"), day("28-02-2026"))) == 1
    assert len(interest.from_date_to_date(day("31-01-2026"), day("01-03-2026"))) == 2
    assert len(interest.from_date_to_date(day("29-07-2026"), day("29-08-2026"))) == 1
    assert interest.from_date_to_date(day("29-07-2026"), day("29-07-2026")) == interest.calendar_months(day("29-07-2026"), day("28-07-2026")) == []
    assert len(interest.calendar_months(day("31-12-2025"), day("01-01-2026"))) == 2


def test_6_1_not_paid_yet_runs_until_today(tan):
    ret = ret_of(tan)
    deduct(ret, payee(tan.client), "10000", "10-05-2026")
    day_is(2026, 6, 7)
    assert interest.report(ret)["total"]["asked"] == 0
    day_is(2026, 6, 8)
    got = interest.report(ret)
    assert (got["lines"][0]["actual"]["total"], got["lines"][0]["department"]["total"], got["open"]) == (150, 300, 1)
    day_is(2026, 9, 1)
    assert interest.report(ret)["lines"][0]["department"]["payment_months"] == 5


def test_6_1_what_is_paid_with_the_challans(tan):
    ret, who = ret_of(tan, quarter=2), payee(tan.client)
    a, b = deduct(ret, who, "20763", *LATE_PAID), deduct(ret, who, "20762", *LATE_PAID)
    from apps.tds import challans
    TdsChallan.objects.filter(pk=b.challan_id).update(interest=900)
    b.challan.refresh_from_db()
    challans.allocate(b.challan, (ret.purpose, ret.fy, ret.quarter), "800", None)
    got = interest.report(ret)
    assert [(x["id"], x["paid"], x["left"]) for x in got["lines"]] == [(a.pk, 179, 442), (b.pk, 621, 0)]  # its own deduction first, then the others
    assert (got["total"]["paid"], got["total"]["left"], got["total"]["too_much"]) == (800, 442, 0)


def test_6_1_the_firm_can_count_from_date_to_date(tan, firm):
    ret = ret_of(tan, quarter=2)
    deduct(ret, payee(tan.client), "20763", *LATE_PAID)
    old = TdsParam.objects.get(firm=None, parameter=interest.BY_CALENDAR)
    TdsParam.objects.create(firm=firm, parameter=old.parameter, valid_from=old.valid_from, value=0, unit=old.unit, description=old.description, source="Firm")
    got = interest.report(ret)
    assert (got["by"], got["total"]["left"], got["total"]["department"]["total"]) == ("actual", 311, 621)


def test_6_1_tcs_has_its_own_rate_until_march_2025(tan):
    for fy, quarter, paid, deposited, want in (("2024-25", 2, "10-07-2024", "20-08-2024", 200), ("2025-26", 2, "10-07-2025", "20-08-2025", 300)):
        ret = ret_of(tan, TCS, fy=fy, quarter=quarter)
        deduct(ret, payee(tan.client, f"Buyer {fy}", pan=""), "10000", paid, deposited=deposited, code="6CE")
        assert interest.report(ret)["lines"][0]["actual"]["payment"] == want


def test_6_1_a_government_deductor_without_a_day_is_told_so(firm):
    tan = TanRegistration.objects.create(firm=firm, client=company(firm), tan="BLRG12345E", deductor_type="A")
    ret = ret_of(tan, quarter=2)
    deduct(ret, payee(tan.client), "20763", *LATE_PAID)
    got = interest.report(ret)
    assert got["total"]["asked"] == 0 and "government deductor" in got["note"]


# ---------------------------------------------------------------- 6.2 late fee

def test_6_7_late_fee(tan):
    ret = ret_of(tan, quarter=2)
    deduct(ret, payee(tan.client), "30000", "10-07-2026", deposited="07-08-2026")
    fee = interest.late_fee(ret, day("20-11-2026"))
    assert (fee["due"], fee["days"], fee["fee"], fee["left"]) == (day("31-10-2026"), 20, 4000, 4000)
    assert interest.late_fee(ret, day("31-10-2026"))["fee"] == 0
    TdsDeduction.objects.filter(ret=ret).update(tax=3500, total=3500)
    fee = interest.late_fee(ret, day("20-11-2026"))
    assert (fee["by_days"], fee["fee"]) == (4000, 3500) and "never more than the tax" in fee["note"]


def test_6_2_the_fee_goes_by_the_day_of_filing_and_a_correction_has_none(tan):
    ret = ret_of(tan, quarter=2)
    deduct(ret, payee(tan.client), "30000", "10-07-2026", deposited="07-08-2026")
    day_is(2026, 12, 27)
    assert interest.late_fee(ret)["days"] == 57
    TdsReturn.objects.filter(pk=ret.pk).update(filed_on=day("02-11-2026"), locked=True, status="FILED")
    ret.refresh_from_db()
    assert interest.late_fee(ret, day("20-11-2026"))["days"] == 2
    again = ret_of(tan, quarter=2, number=1, kind="CORRECTION", previous=ret)
    assert interest.late_fee(again)["fee"] == 0


# ---------------------------------------------------------------- 6.3 the three tables

@pytest.fixture
def fy21(firm):
    """The rates of FY 2020-21, for these figures only: the product has no rates for that year."""
    for code, section, nature in (("94J-B", "194J(b)", "Professional fees"), ("94A", "194A", "Interest"), ("4BB", "194BB", "Horse race")):
        rate = {"4BB": 30}.get(code, 10)
        TdsRule.objects.create(firm=firm, law="1961", section=section, code=code, nature=nature, short=nature, rate=rate, limit_type="NIL", forms=["RESIDENT"], valid_from=day("01-04-2020"), valid_to=day("31-03-2021"), source="Test")


def test_6_7_shortfall_with_the_rates_of_2020_21(tan, fy21):
    ret = ret_of(tan, fy="2020-21")
    with_pan, without = payee(tan.client), payee(tan.client, "No Pan Works", pan="", kind="INDIVIDUAL")
    want = [(with_pan, "94J-B", "585970", "28000", 58597, 30597), (with_pan, "94A", "85000", "5000", 8500, 3500), (without, "94A", "48790", "40000", 9758, -30242), (with_pan, "4BB", "72342", "25000", 21703, -3297)]
    for who, code, amount, tax, *_ in want:
        TdsDeduction.objects.create(ret=ret, deductee=who, code=code, amount=D(amount), taxed_on=D(amount), rate=D(tax) * 100 / D(amount), tax=D(tax), typed="TAX", paid_on=day("10-05-2020"), deducted_on=day("10-05-2020"))
    got = checks.report(ret)
    assert [(x["tax_due"], x["short"]) for x in got["deductions"]] == [(due, short) for *_, due, short in want]
    assert got["deductions"][2]["rate_due"] == 20 and [x["result"] for x in got["deductions"]] == ["short", "short", "excess", "excess"]
    assert (got["sums"]["short"], got["sums"]["excess"]) == (34097, 33539)


def test_6_7_a_challan_that_is_too_small(tan):
    ret = ret_of(tan)
    c = challan_of(tan, "48151")
    TdsDeduction.objects.create(ret=ret, challan=c, deductee=payee(tan.client), code="1027", amount=D(833920), taxed_on=D(833920), rate=10, tax=D(83392), paid_on=day("10-05-2026"), deducted_on=day("10-05-2026"))
    line = checks.report(ret)["challans"][0]
    assert (line["used"], line["short"], line["result"]) == (83392, 35241, "short")


def test_6_3_a_reason_is_an_excuse_only_where_it_holds(tan):
    ret, who = ret_of(tan), payee(tan.client)
    base = {"ret": ret, "deductee": who, "code": "1027", "amount": D(100000), "taxed_on": D(100000), "rate": D(2), "tax": D(2000), "typed": "RATE", "paid_on": day("10-05-2026"), "deducted_on": day("10-05-2026")}
    unknown = TdsDeduction.objects.create(**base, reason="A", certificate_no="NOTHERE001")
    assert checks.deducted_and_due(ret)[0]["result"] == "right" and "not entered here" in checks.deducted_and_due(ret)[0]["note"]
    LowerCertificate.objects.create(firm=tan.firm, tan=tan, deductee=who, number="NOTHERE001", code="1027", rate=2, limit=D(50000), valid_from=day("01-04-2026"), valid_to=day("31-03-2027"))
    line = checks.deducted_and_due(ret)[0]
    assert (line["tax_due"], line["short"]) == (6000, 4000)  # 2% up to 50,000 and 10% on the rest
    unknown.delete()
    TdsDeduction.objects.create(**{**base, "tax": D(0), "rate": D(0)}, reason="Y")
    line = checks.deducted_and_due(ret)[0]
    assert line["short"] > 0 and "limit of the year is crossed" in line["note"]


def test_6_3_a_rate_that_is_not_loaded_is_left_to_a_person(tan):
    ret = ret_of(tan, NON_RESIDENT)
    TdsDeduction.objects.create(ret=ret, deductee=payee(tan.client, "Overseas Ltd", pan=""), code="1057", amount=D(1000), taxed_on=D(1000), rate=10, tax=D(100), typed="RATE", paid_on=day("10-05-2026"), deducted_on=day("10-05-2026"))
    line = checks.deducted_and_due(ret)[0]
    assert (line["result"], line["tax_due"]) == ("by_hand", None)


def test_6_3_one_click_corrects_the_tax_and_moves_it_to_another_challan(api, tan):
    ret, who = ret_of(tan), payee(tan.client)
    small, large = challan_of(tan, "3000", section=""), challan_of(tan, "50000", "08-05-2026")
    row = TdsDeduction.objects.create(ret=ret, challan=small, deductee=who, code="1027", amount=D(100000), taxed_on=D(100000), rate=3, tax=D(3000), typed="TAX", paid_on=day("06-05-2026"), deducted_on=day("06-05-2026"))
    url = f"/api/tds/returns/{ret.id}"
    got = ok(api.get(f"{url}/check"))
    assert D(got["deductions"][0]["short"]) == 7000 and got["service"] is False
    ok(api.post(f"{url}/check/tax", {"rows": [row.id]}, format="json"))
    row.refresh_from_db()
    assert (row.tax, row.typed, row.rate) == (10000, "", 10)
    refused(api.post(f"{url}/check/tax", {"rows": [row.id]}, format="json"), "differs from what is due")
    assert D(ok(api.get(f"{url}/check"))["challans"][0]["short"]) == 7000
    offered = ok(api.get(f"{url}/deductions/{row.id}/challans"))["challans"]
    assert [x["value"] for x in offered] == [large.id]
    ok(api.post(f"{url}/deductions/{row.id}/challans", {"challan": large.id}, format="json"))
    assert [D(c["short"]) for c in ok(api.get(f"{url}/check"))["challans"] if c["id"] == large.id] == [-40000]
    refused(api.post(f"{url}/deductions/{row.id}/challans", {"challan": small.id}, format="json"), "no room")


def test_6_3_only_the_pans_that_need_a_look(tan):
    ret = ret_of(tan)
    good, bad, none, fresh = (payee(tan.client, n, pan=p) for n, p in (("Good", "ABCPR1234K"), ("Bad", "ABCPR1235K"), ("None", ""), ("Fresh", "ABCPR1236K")))
    for p in (good, bad, none, fresh):
        pay(ret, p, "1027", "60000", "10-05-2026")
    pan_check.put(good, "VALID", "GOOD", "x")
    pan_check.put(bad, "INOPERATIVE", "", "x")
    assert [(x["name"], x["state"]) for x in checks.report(ret)["pans"]] == [("Bad", "INOPERATIVE"), ("Fresh", "UNCHECKED"), ("None", "NOT_AVAILABLE")]


def test_6_3_each_saved_report_is_a_version_and_never_changes(api, tan):
    ret, who = ret_of(tan), payee(tan.client, pan="ABCPR1234K")
    pay(ret, who, "1027", "60000", "10-05-2026")
    url = f"/api/tds/returns/{ret.id}/paper"
    first, second = ok(api.post(f"{url}/check"), 201), ok(api.post(f"{url}/check"), 201)
    assert (first["version"], second["version"], ok(api.post(f"{url}/interest"), 201)["version"]) == (1, 2, 1)
    assert [f["version"] for f in ok(api.get(f"/api/tds/returns/{ret.id}/check"))["files"]] == [1, 2, 1]
    raw = api.get(f"/api/tds/files/{first['id']}").content
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(raw))
    said = " ".join(str(c.value) for s in book for r in s.iter_rows() for c in r if c.value is not None)
    assert "Ravi Contractor" in said and "ABCPR1234K" not in said and tan.tan not in said
    with pytest.raises(PermissionError):
        TdsFile.objects.get(pk=first["id"]).save()
    page = ok(api.get(f"{url}/check"))
    assert [t["title"] for t in page["tables"]] == ["Tax deducted against tax due", "Challans against their deductions", "PANs that need a look"]
    assert api.get(f"{url}/interest?as=docx").content.startswith(b"PK")
    refused(api.get(f"{url}/nothing"), "no such report", code=404)


# ---------------------------------------------------------------- 6.4 PAN check

@pytest.mark.parametrize("typed, held, same", [("Deepak Kumar", "KUMAR DEEPAK.", True), ("Deepak Kumar", "Manoj Kumar", False), ("Deepak Kumar", "DEE*** KU***", True), ("Deepak Kumar", "MAN*** KU***", False), ("Deepak Kumar", "KUXXX DEXXXX", True),
                                               ("A. B. Traders", "a b traders", True), ("Deepak", "DEE*** KU***", False), ("Max Fuller", "MAX FULLER", True)])
def test_6_4_names(typed, held, same):
    assert pan_check.agree(typed, held) is same


def test_6_4_a_valid_pan_of_somebody_else(api, tan):
    ret, who = ret_of(tan), payee(tan.client, "Deepak Kumar")
    pay(ret, who, "1027", "60000", "10-05-2026")
    got = ok(api.post(f"/api/tds/payees/{who.id}/check", {"state": "VALID", "name": "Manoj Kumar"}, format="json"))
    assert (got["check_state"], got["check_source"]) == ("NAME_DIFFERS", "By hand") and got["checked_at"]
    assert "belongs to Manoj Kumar" in remarks_of(rows_of(api, ret, "payees")[0])
    # the name was wrong and is put right: the answer about the PAN still holds
    assert ok(api.patch(f"/api/tds/payees/{who.id}", {"name": "Manoj Kumar"}, format="json"))["check_state"] == "VALID"
    # another PAN has not been checked
    assert ok(api.patch(f"/api/tds/payees/{who.id}", {"pan": "ABCPR9999K"}, format="json"))["check_state"] == "UNCHECKED"


def test_6_4_a_bad_pan_leaves_what_was_deducted_and_shows_the_shortfall(api, tan):
    ret, who = ret_of(tan), payee(tan.client)
    row = pay(ret, who, "1027", "100000", "10-05-2026")
    assert ok(api.post(f"/api/tds/payees/{who.id}/check", {"state": "INVALID"}, format="json"))["kept"] == 1
    row.refresh_from_db()
    line = checks.deducted_and_due(ret)[0]
    assert row.tax == 10000 and (line["rate_due"], line["tax_due"], line["short"]) == (20, 20000, 10000)


def test_6_4_the_result_file(api, tan):
    ret = ret_of(tan)
    a, b, c, d = (payee(tan.client, n, pan=p) for n, p in (("Deepak Kumar", "ABCPR1234K"), ("Bharat Stores", "ABCPR1235K"), ("Chitra", "ABCPR1236K"), ("Dev", "ABCPR1237K")))
    rows = [["PAN verification", "", "", ""], ["Sr", "PAN of deductee", "Name as per records", "PAN Status"], [1, "ABCPR1234K", "MANOJ KUMAR", "Valid and Operative"], [2, "ABCPR1235K", "", "Invalid PAN"], [3, "ABCPR1236K", "CHITRA", "Inoperative"],
            [4, "ZZZPR1236K", "SOMEBODY", "Valid"]]
    url = f"/api/tds/returns/{ret.id}/pans/file"
    got = ok(api.post(url, {"file": upload("result.xlsx", books(rows))}))
    assert [(x["name"], x["state"]) for x in got["rows"]] == [("Bharat Stores", "INVALID"), ("Chitra", "INOPERATIVE"), ("Deepak Kumar", "NAME_DIFFERS")]
    assert got["unknown"] == 1 and got["missing"] == ["Dev"] and Deductee.objects.filter(check_state="UNCHECKED").count() == 4
    assert "ABCPR1234K" not in str(got)
    done = ok(api.post(url, {"file": upload("result.xlsx", books(rows)), "save": "1"}), 201)
    assert done["done"] == 3 and done["summary"] == {"all": 4, "VALID": 0, "NAME_DIFFERS": 1, "INVALID": 1, "INOPERATIVE": 1, "UNCHECKED": 1}
    assert TdsFile.objects.get(kind="PAN").made_here is False
    refused(api.post(url, {"file": upload("x.csv", "Name,Amount\nA,5\n")}), "no list of PANs")


def test_6_4_the_service_is_off_until_it_has_a_key(api, tan, settings, monkeypatch):
    ret = ret_of(tan)
    people_ = [payee(tan.client, f"P {i}", pan=f"ABCPR12{i:02}K") for i in range(30)]
    url = f"/api/tds/returns/{ret.id}/pans/ask"
    refused(api.post(url), "No PAN verification service is set up", code=409)
    settings.CAMITRA_PAN_CHECK_URL, settings.CAMITRA_PAN_CHECK_KEY = "https://pan.example.invalid/check", "secret"
    asked = []
    monkeypatch.setattr(pan_check.Service, "check", lambda self, p: (asked.append(p.pan), ("VALID", p.name))[1])
    first, second = ok(api.post(url)), ok(api.post(url))
    assert (first["done"], first["left"], second["done"], second["left"]) == (25, 5, 5, 0) and len(asked) == len(people_)
    assert second["summary"]["VALID"] == 30


# ---------------------------------------------------------------- 6.5 challan check

RECEIPT = ["INCOME TAX DEPARTMENT", "Challan Receipt", "ITNS No. : 281", "TAN : BLRD12345E", "Name : DEMO WORKS PRIVATE LIMITED", "Financial Year : 2026-27", "Major Head : Corporation Tax (0020)", "Minor Head : TDS/TCS Payable by Taxpayer (200)",
           "Nature of Payment : 1027", "Amount (in Rs.) : Rs. 11,500", "Mode of Payment : Net Banking", "Date of Deposit : 07-May-2026", "BSR code : 0510308", "Challan No : 01234", "Tax Breakup Details (Amount In Rs)",
           "A Tax Rs. 10,000", "B Surcharge Rs. 0", "C Cess Rs. 0", "D Interest Rs. 1,000", "E Penalty Rs. 0", "F Fee under section 234E Rs. 500", "Total (A+B+C+D+E+F) Rs. 11,500"]


def with_codes(c, *codes):
    from apps.tds.models import TdsChallanCode
    for code, tax in codes:
        TdsChallanCode.objects.create(challan=c, code=code, tax=D(tax))
    return c


def test_6_5_a_receipt_names_the_field_that_differs(api, tan):
    ret = ret_of(tan)
    c = with_codes(challan_of(tan, "10000", interest=D(1000), fee=D(500), bsr="0510380", serial_no="1234"), ("1027", "10000"))
    url = f"/api/tds/returns/{ret.id}/challans"
    got = ok(api.post(f"{url}/file", {"file": upload("r.pdf", make_pdf(RECEIPT))}))
    assert (got["rows"][0]["state"], got["rows"][0]["differs"]) == ("PARTLY", {"bsr": "0510308"})
    c.refresh_from_db()
    assert c.check_state == "UNCHECKED"
    assert ok(api.post(f"{url}/file", {"file": upload("r.pdf", make_pdf(RECEIPT)), "save": "1"}), 201)["saved"] == 1
    assert "BSR code 0510308" in str(ok(api.get(f"/api/tds/returns/{ret.id}/findings")))
    got = ok(api.post(f"{url}/{c.id}/check", {"take": ["bsr"]}, format="json"))
    c.refresh_from_db()
    assert (got["check_state"], c.bsr, c.check_state, c.check_source) == ("MATCHED", "0510308", "MATCHED", "r.pdf")
    ok(api.patch(f"{url}/{c.id}", {"interest": "900"}, format="json"))
    c.refresh_from_db()
    assert (c.check_state, c.check_differs) == ("UNCHECKED", {})


def test_6_5_type_of_payment_and_amounts(tan):
    c = with_codes(challan_of(tan, "10000", interest=D(1000), fee=D(500), bsr="0510308", serial_no="01234"), ("1027", "10000"))
    paid = bank.of_text("\n".join(RECEIPT))
    assert (paid.bsr, paid.serial_no, paid.date, paid.total, paid.code, paid.minor_head) == ("0510308", "01234", day("07-05-2026"), 11500, "1027", "200")
    assert paid.parts == {"tax": 10000, "surcharge": 0, "cess": 0, "interest": 1000, "fee": 500, "other": 0}
    assert bank.differences(c, paid) == {}
    c.minor_head, c.interest, c.fee = "400", D(500), D(1000)
    assert bank.differences(c, paid) == {"minor_head": "200", "interest": "1000", "fee": "500"}


def test_6_5_a_list_says_what_is_not_there_and_receipts_do_not(api, tan):
    ret = ret_of(tan)
    a = challan_of(tan, "10000", "07-05-2026", bsr="0510308", serial_no="00001")
    b = challan_of(tan, "5000", "20-05-2026", bsr="0510308", serial_no="00002")
    late = challan_of(tan, "7000", "07-07-2026", bsr="0510308", serial_no="00003")
    rows = [["BSR Code", "Date of Deposit", "Challan No.", "Amount"], ["0510308", "07-05-2026", "1", "10000"], ["0510308", "07-06-2026", "77", "900"]]
    url = f"/api/tds/returns/{ret.id}/challans/file"
    got = ok(api.post(url, {"file": upload("list.csv", "\n".join(",".join(r) for r in rows)), "save": "1"}), 201)
    assert {x["id"]: x["state"] for x in got["rows"]} == {a.id: "MATCHED", b.id: "NOT_FOUND", late.id: ""}  # the list ends before July
    assert [x["serial_no"] for x in got["not_here"]] == ["00077"]
    refused(api.post(url, {"file": upload("BLRD07052026.csi", "anything")}), "layout is not published")
    refused(api.post(url, {"file": upload("r.pdf", make_pdf([x.replace("BLRD12345E", "MUMA54321B") for x in RECEIPT]))}), "another TAN")


def test_6_5_marked_by_hand(api, tan):
    ret = ret_of(tan)
    c = challan_of(tan, "10000", bsr="0510308", serial_no="00001")
    url = f"/api/tds/returns/{ret.id}/challans/{c.id}/check"
    assert ok(api.post(url, {"state": "MATCHED"}, format="json"))["check_state"] == "MATCHED"
    assert ok(api.post(url, {"state": "UNCHECKED"}, format="json"))["check_state"] == "UNCHECKED"
    refused(api.post(url, {"state": "PARTLY"}, format="json"), "matches")
    refused(api.post(url, {"take": True}, format="json"), "nothing else")


# ---------------------------------------------------------------- 6.6 the error list

def by_code(got):
    out = {}
    for x in got["findings"]:
        out.setdefault(x["code"], []).append(x)
    return out


def test_6_6_the_list_leads_to_the_cell(api, tan):
    ret, who = ret_of(tan), payee(tan.client)
    c = challan_of(tan, "10000", serial_no="00001")
    row = pay(ret, who, "1027", "100000", "10-05-2026", c)
    loose = pay(ret, who, "1027", "20000", "11-05-2026")
    got = ok(api.get(f"/api/tds/returns/{ret.id}/findings"))
    found = by_code(got)
    missing = {(x["screen"], x["row"], x["field"]) for x in found["missing"]}
    assert ("challans", c.id, "bsr") in missing and ("challans", c.id, "code") in missing and ("deductor", None, "name") in missing
    assert [(x["row"], x["field"], x["level"]) for x in found["no_challan"]] == [(loose.id, "challan", "error")]
    assert found["pan_unchecked"][0]["level"] == found["bank_unchecked"][0]["level"] == "warning" and not got["ready"]
    levels = [x["level"] for x in got["findings"]]
    assert levels == sorted(levels, key=["error", "warning", "note"].index)
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [{"id": loose.id, "challan": c.id}]}, format="json"), 201)
    found = by_code(ok(api.get(f"/api/tds/returns/{ret.id}/findings")))
    assert "no_challan" not in found and found["over_used"][0]["row"] == c.id
    assert row.id and len(found["over_used"]) == 1 and "row_challan" not in found


def test_6_6_a_warning_stays_only_with_a_reason_and_a_name(api, preparer, tan):
    ret = ret_of(tan)
    pay(ret, payee(tan.client), "1027", "100000", "10-05-2026", challan_of(tan, "10000", serial_no="00001"))
    url = f"/api/tds/returns/{ret.id}/findings"
    found = by_code(ok(api.get(url)))
    key = found["pan_unchecked"][0]["key"]
    refused(api.post(url, {"keys": [key], "reason": " "}, format="json"), "Write why")
    refused(api.post(url, {"keys": [found["missing"][0]["key"]], "reason": "never mind"}, format="json"), "changed or is gone", code=409)
    before = ok(api.get(url))["count"]
    got = ok(api.post(url, {"keys": [key], "reason": "Seen on the portal today"}, format="json"))
    kept = by_code(got)["pan_unchecked"][0]["accepted"]
    assert (kept["reason"], kept["by"]) == ("Seen on the portal today", str(preparer))
    assert (got["count"]["warnings"], got["count"]["accepted"]) == (before["warnings"] - 1, 1)
    # one more PAN: the warning says something else now, so it is open again
    pay(ret, payee(tan.client, "Second", pan="ABCPR7777K"), "1027", "100000", "10-05-2026")
    assert by_code(ok(api.get(url)))["pan_unchecked"][0]["accepted"] is None
    assert TdsAccepted.objects.count() == 1
    assert api.delete(f"{url}/{TdsAccepted.objects.get().pk}").status_code == 200 and not TdsAccepted.objects.exists()


def test_6_6_interest_and_fee_are_in_it(tan):
    ret = ret_of(tan)
    deduct(ret, payee(tan.client), "20000", "10-05-2026", deposited="20-06-2026")
    day_is(2026, 8, 10)
    found = by_code(findings.of(ret))
    assert "Interest of 600 is not paid (398(3)): 600 is due" in found["interest"][0]["text"]
    assert "10 days late" in found["late_fee"][0]["text"] and found["late_fee"][0]["screen"] == "check"


def test_6_6_a_salary_return_of_quarter_4(tan):
    ret = ret_of(tan, SALARY, fy="2025-26", quarter=4)
    who = payee(tan.client, "Asha Clerk", employed_from=day("01-04-2025"))
    TdsDeduction.objects.create(ret=ret, deductee=who, code="92B", amount=D(100000), taxed_on=D(100000), rate=5, tax=D(5000), typed="TAX", paid_on=day("31-01-2026"), deducted_on=day("31-01-2026"))
    found = by_code(findings.of(ret))
    assert [(x["screen"], x["row"], x["level"]) for x in found["no_salary"]] == [("salary", who.id, "error")]
    assert {(x["screen"], x["field"]) for x in found["missing"]} >= {("deductor", "address_changed")}


def test_6_6_nothing_in_it_is_an_error(tan):
    assert "empty" in by_code(findings.of(ret_of(tan)))


def test_6_6_five_hundred_rows_are_quick(api, tan, django_assert_max_num_queries):
    import time
    ret, c = ret_of(tan), challan_of(tan, "9000000", bsr="0510308", serial_no="00001")
    who = [payee(tan.client, f"Payee {i}", pan=f"ABCPR{i:04}K") for i in range(100)]
    TdsDeduction.objects.bulk_create([TdsDeduction(ret=ret, challan=c, deductee=who[i % 100], code="1027", amount=D(60000), taxed_on=D(60000), rate=10, tax=D(6000), total=D(6000), paid_on=day("10-05-2026"), deducted_on=day("10-05-2026"), position=i) for i in range(500)])
    for what in ("findings", "check"):
        start = time.perf_counter()
        with django_assert_max_num_queries(45):
            assert api.get(f"/api/tds/returns/{ret.id}/{what}").status_code == 200
        assert time.perf_counter() - start < 5


# ---------------------------------------------------------------- who may, and what is never shown

def test_nobody_else_and_no_full_pan(api, reviewer, tan):
    from apps.core.models import Firm, User
    ret, who = ret_of(tan), payee(tan.client)
    c = challan_of(tan, "10000", serial_no="00001")
    row = pay(ret, who, "1027", "100000", "10-05-2026", c)
    file = TdsFile.objects.create(firm=tan.firm, tan=tan, ret=ret, kind="PAN", name="r.xlsx", content=b"x", size=1, sha256="0")
    stranger = APIClient()
    stranger.force_authenticate(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Other"), role="partner"))
    for method, url in (("get", f"returns/{ret.id}/check"), ("get", f"returns/{ret.id}/findings"), ("post", f"returns/{ret.id}/check/tax"), ("get", f"returns/{ret.id}/deductions/{row.id}/challans"), ("get", f"returns/{ret.id}/paper/check"),
                        ("post", f"returns/{ret.id}/pans/file"), ("post", f"returns/{ret.id}/pans/ask"), ("post", f"returns/{ret.id}/challans/file"), ("post", f"returns/{ret.id}/challans/{c.id}/check"), ("post", f"payees/{who.id}/check"), ("get", f"files/{file.id}"),
                        ("delete", f"returns/{ret.id}/findings/1")):
        body = {"rows": [row.id], "state": "VALID"} if method == "post" else None
        assert getattr(stranger, method)(f"/api/tds/{url}", body, format="json").status_code == 404, url
    for url in ("check", "findings", "paper/check", "paper/interest"):
        said = api.get(f"/api/tds/returns/{ret.id}/{url}").content.decode()
        assert who.pan not in said and tan.tan not in said
    boss = APIClient()
    boss.force_authenticate(reviewer)
    got = boss.get(f"/api/tds/files/{file.id}")
    assert got.status_code in (200, 403)
    if got.status_code == 200:
        assert AuditLog.objects.filter(action="downloaded", record_id=str(file.id)).exists()


def test_a_filed_return_is_only_read(api, tan):
    ret, who = ret_of(tan), payee(tan.client)
    c = challan_of(tan, "10000", serial_no="00001")
    row = TdsDeduction.objects.create(ret=ret, challan=c, deductee=who, code="1027", amount=D(100000), taxed_on=D(100000), rate=1, tax=D(1000), typed="TAX", paid_on=day("10-05-2026"), deducted_on=day("10-05-2026"))
    ret.status, ret.locked, ret.filed_on = "FILED", True, day("20-07-2026")
    ret.save()
    url = f"/api/tds/returns/{ret.id}"
    ok(api.get(f"{url}/check"))
    refused(api.post(f"{url}/check/tax", {"rows": [row.id]}, format="json"), "filed", code=409)
    refused(api.post(f"{url}/challans/{c.id}/check", {"state": "MATCHED"}, format="json"), "filed", code=409)
    key = by_code(ok(api.get(f"{url}/findings")))["pan_unchecked"][0]["key"]
    refused(api.post(f"{url}/findings", {"keys": [key], "reason": "x"}, format="json"), "filed", code=409)
    assert people.masked("ABCPR1234K").endswith("234K")
