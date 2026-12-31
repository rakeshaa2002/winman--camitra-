"""TDS stage 2T: deductor, deductees, challans, deductions. Prompt section 4, with its tests 4.6 a to d."""
import time

import pytest
from rest_framework.test import APIClient

from apps.core.models import AuditLog, Firm, User
from apps.tds import challans, deductions, law, returns
from apps.tds.models import NON_RESIDENT, SALARY, TCS, Deductee, TdsChallan, TdsDeduction, TdsReturn
from tests.tdskit import D, challan_of, company, day, pay, payee, ret_of, tan_of

pytestmark = pytest.mark.django_db


@pytest.fixture
def api(preparer):
    c = APIClient()
    c.force_authenticate(preparer)
    return c


@pytest.fixture
def boss(reviewer):
    c = APIClient()
    c.force_authenticate(reviewer)
    return c


@pytest.fixture
def tan(firm):
    return tan_of(company(firm))


def ok(response, code=200):
    assert response.status_code == code, response.content.decode()[:900]
    return response.json() if response.content else None


def refused(response, *words, code=400):
    assert response.status_code == code, response.content.decode()[:600]
    text = response.content.decode()
    for w in words:
        assert w in text, text[:600]
    return response.json()


def rows_of(api, ret, what="deductions"):
    return ok(api.get(f"/api/tds/returns/{ret.id}/{what}"))["block"]["rows"]


def remarks_of(row):
    return " | ".join(r["text"] for r in row["remarks"])


# ---------------------------------------------------------------- 4.6 a and b: the balance of a challan

def test_a_balance_of_a_challan(api, tan):
    ret = ret_of(tan)
    c = challan_of(tan, "58597")
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [
        {"name": "Ravi Contractor", "pan": "ABCPR1234K", "amount": "585970", "paid_on": "05-04-2026", "code": "1023", "challan": c.id},
        {"name": "Build Limited", "pan": "AAACB1234C", "amount": "4,85,750", "paid_on": "06-04-2026", "code": "1024", "challan": c.id}]}, format="json"), 201)
    assert sorted(TdsDeduction.objects.filter(ret=ret).values_list("tax", flat=True)) == [D(5860), D(9715)]
    row = rows_of(api, ret, "challans")[0]["values"]
    assert (row["used"], row["balance"]) == ("15575.00", "43022.00")
    head = ok(api.get(f"/api/tds/returns/{ret.id}"))["totals"]
    assert (head["deposited"], head["used"], head["balance"], head["rows"]) == ("58597.00", "15575.00", "43022.00", 2)


def test_b_one_challan_in_two_forms(api, tan):
    """24Q of quarter 2 and 26Q of quarter 3 use one challan: both show the same balance, and where it went."""
    salary, others = ret_of(tan, SALARY, "2025-26", 2), ret_of(tan, "RESIDENT", "2025-26", 3)
    c = challan_of(tan, "266798", "07-10-2025", SALARY, "2025-26", 2, section="92B", serial_no="12", bsr="0510032")
    who = payee(tan.client)
    TdsDeduction.objects.create(ret=salary, challan=c, deductee=who, code="92B", amount=D(200000), paid_on=day("30-09-2025"), deducted_on=day("30-09-2025"), tax=D(14277), typed="TAX")
    TdsDeduction.objects.create(ret=others, challan=c, deductee=who, code="94C", amount=D(1641900), paid_on=day("10-10-2025"), deducted_on=day("10-10-2025"), tax=D(16419), typed="TAX")
    for ret in (salary, others):
        v = rows_of(api, ret, "challans")[0]["values"]
        assert (v["used"], v["balance"]) == ("30696.00", "236102.00")
    where = ok(api.get(f"/api/tds/challans/{c.id}/use"))
    assert [(x["form"], x["quarter"], x["used"]) for x in where["lines"]] == [("24Q", 2, "14277.00"), ("26Q", 3, "16419.00")]
    assert where["balance"] == "236102.00"
    # used for another section and form: a warning, not an error
    assert "The challan is for section" in remarks_of(rows_of(api, others)[0])
    # entered elsewhere: here only what is for this quarter can be typed
    assert set(rows_of(api, others, "challans")[0]["editable"]) == {"interest_here", "others_here"}


# ---------------------------------------------------------------- 4.6 c: 500 rows from Excel

def test_c_500_rows_in_one_action(api, tan):
    ret = ret_of(tan)
    c = challan_of(tan, "999999", serial_no="77", bsr="0510032")
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    rows = [{"name": f"Payee {i % 125}", "pan": f"AB{letters[i % 125 // 26]}P{letters[i % 125 % 26]}{1000 + i % 125}K", "amount": "40,000", "paid_on": f"{1 + i // 125:02d}/04/2026", "code": "194C", "challan_no": "00077"} for i in range(500)]
    refused(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": rows}, format="json"), "is not a payment code")  # 194C is of the old law
    assert not TdsDeduction.objects.exists() and not Deductee.objects.exists()
    for r in rows:
        r["code"] = "1023"
    start = time.perf_counter()
    done = ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": rows}, format="json"), 201)
    took = time.perf_counter() - start
    assert len(done["saved"]) == 500 and len(done["new_payees"]) == 125
    # each payee: four payments of 40,000, every one over the limit of a single payment, so 1% of all
    block = ok(api.get(f"/api/tds/returns/{ret.id}/deductions"))["block"]
    assert (block["total"]["amount"], block["total"]["tax"]) == ("20000000.00", "200000.00")
    assert took < 25, took
    assert TdsDeduction.objects.filter(challan=c).count() == 500


def test_c_one_bad_row_saves_nothing(api, tan):
    ret = ret_of(tan)
    got = refused(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [
        {"name": "A", "pan": "ABCPR1234K", "amount": "50000", "paid_on": "05-04-2026", "code": "1023"}, {"name": "B", "pan": "ABCPR1234", "amount": "50000", "paid_on": "05-04-2026", "code": "1023"},
        {"name": "C", "pan": "ABCPS1234K", "amount": "five", "paid_on": "05-04-2026", "code": "1023"}, {"name": "D", "pan": "ABCPT1234K", "amount": "50000", "paid_on": "31-02-2026", "code": "1023"}]}, format="json"))
    rows = got["rows"]
    assert set(rows) == {"1", "2", "3"} and "PAN" in rows["1"]["message"] and "not an amount" in rows["2"]["message"] and "not a date" in rows["3"]["message"]
    assert not TdsDeduction.objects.exists() and not Deductee.objects.exists()


# ---------------------------------------------------------------- 4.6 d: codes of a challan

def test_d_codes_of_a_challan(api, tan):
    ret = ret_of(tan)
    url = f"/api/tds/returns/{ret.id}/challans"
    c = ok(api.post(url, {"date": "07-05-2026", "tax": "3000", "codes": [{"code": "1023", "tax": "1000"}, {"code": "1027", "tax": "2000"}], "bsr": "0510032", "serial_no": "5"}, format="json"), 201)["saved"][0]
    assert dict(TdsChallan.objects.get(pk=c).codes.values_list("code", "tax")) == {"1023": D(1000), "1027": D(2000)}
    refused(api.patch(f"{url}/{c}", {"codes": [{"code": "1023", "tax": "1000"}, {"code": "1027", "tax": "2100"}]}, format="json"), "add up to 3,100")
    refused(api.patch(f"{url}/{c}", {"codes": [{"code": "1023", "tax": "1000"}, {"code": "1023", "tax": "2000"}]}, format="json"), "there twice")
    every = [s["code"] for s in law.sections(tan.firm_id, "RESIDENT", day("01-05-2026"))][:21]
    assert len(every) == 21
    refused(api.patch(f"{url}/{c}", {"tax": "21", "codes": [{"code": x, "tax": "1"} for x in every]}, format="json"), "20 payment codes at most")
    ok(api.patch(f"{url}/{c}", {"tax": "20", "codes": [{"code": x, "tax": "1"} for x in every[:20]]}, format="json"))
    assert TdsChallan.objects.get(pk=c).codes.count() == 20


def test_d_an_old_challan_has_one_section(api, tan):
    ret = ret_of(tan, fy="2025-26", quarter=1)
    url = f"/api/tds/returns/{ret.id}/challans"
    refused(api.post(url, {"date": "07-05-2025", "tax": "3000", "codes": [{"code": "94C", "tax": "1000"}, {"code": "4JB", "tax": "2000"}]}, format="json"), "has one section")
    c = ok(api.post(url, {"date": "07-05-2025", "tax": "3000", "code": "194C"}, format="json"), 201)["saved"][0]
    assert TdsChallan.objects.get(pk=c).section == "94C"
    who = payee(tan.client)
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [{"deductee": who.id, "amount": "60000", "paid_on": "10-04-2025", "code": "194H", "challan": c}]}, format="json"), 201)
    assert "The challan is for section 194C" in remarks_of(rows_of(api, ret)[0])


def test_the_day_of_deposit_does_not_decide_the_act(api, tan):
    """Tax of March 2026 deposited in April 2026 stays under the 1961 Act; the same day in a return of the new year is the new Act."""
    for purpose, label, code in (("RESIDENT", "194C", "94C"), ("SALARY", "192", "92B")):
        old = ret_of(tan, purpose, fy="2025-26", quarter=4)
        url = f"/api/tds/returns/{old.id}/challans"
        got = ok(api.post(url, {"date": "30-04-2026", "tax": "3000", "code": code, "bsr": "0510032", "serial_no": "7" if purpose == "SALARY" else "8"}, format="json"), 201)["saved"][0]
        assert TdsChallan.objects.get(pk=got).section == code
        assert rows_of(api, old, "challans")[0]["values"]["code"] == label
        refused(api.post(url, {"date": "30-04-2026", "tax": "3000", "code": "1023"}, format="json"), "'1023' is not a section of this form")
    new = ret_of(tan)
    url = f"/api/tds/returns/{new.id}/challans"
    ok(api.post(url, {"date": "30-04-2026", "tax": "3000", "code": "1023"}, format="json"), 201)
    refused(api.post(url, {"date": "30-04-2026", "tax": "3000", "code": "94C"}, format="json"), "'94C' is not a payment code of this form")


# ---------------------------------------------------------------- 4.5: what is pointed out while typing

def test_warnings_of_dates(api, tan):
    ret = ret_of(tan, fy="2025-26", quarter=2)
    who = payee(tan.client)
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [
        {"deductee": who.id, "amount": "40000", "paid_on": "01-10-2025", "code": "194C"}, {"deductee": who.id, "amount": "40000", "paid_on": "10-08-2025", "deducted_on": "05-08-2025", "code": "194C"},
        {"deductee": who.id, "amount": "40000", "paid_on": "01-04-2026", "code": "194C"}, {"deductee": who.id, "amount": "40000", "paid_on": "11-08-2025", "code": "194C"}]}, format="json"), 201)
    first, second, third, fourth = rows_of(api, ret)
    assert "belongs in quarter 3" in remarks_of(first)
    assert "deducted before the payment" in remarks_of(second)
    assert third["remarks"][0]["level"] == "error" and "belongs in Form 140 of that year" in remarks_of(third)
    assert not fourth["remarks"]


def test_warnings_of_challans(api, tan):
    ret = ret_of(tan)
    who = payee(tan.client)
    small, big = challan_of(tan, "500"), challan_of(tan, "50000", "08-05-2026")
    challans.save(tan, ret.fy, 1, ret.purpose, {"codes": [{"code": "1027", "tax": "50000"}]}, big)
    pay(ret, who, "1023", "100000", "05-04-2026", small)
    pay(ret, who, "1023", "100000", "06-04-2026", big)
    a, b = rows_of(api, ret)
    assert "used for 500 more than was deposited" in remarks_of(a)
    assert "The challan is for payment code 1027" in remarks_of(b)
    one, two = rows_of(api, ret, "challans")
    assert "500 more than was deposited" in remarks_of(one) and "49,000 of it is not used" in remarks_of(two)


def test_nature_of_remittance_and_section(api, tan):
    """Winman let a dividend pass with 194B."""
    old = ret_of(tan, NON_RESIDENT, "2025-26", 1)
    who = payee(tan.client, "Foreign Artist", "ABCPF1234K")
    ok(api.post(f"/api/tds/returns/{old.id}/deductions", {"rows": [{"deductee": who.id, "amount": "50000", "paid_on": "10-04-2025", "code": "94B", "tax": "15000", "remittance": "16"},
                                                                  {"deductee": who.id, "amount": "50000", "paid_on": "10-04-2025", "code": "195", "tax": "10000", "remittance": "16"}]}, format="json"), 201)
    wrong, right = rows_of(api, old)
    assert "Dividend does not go with section 194B" in remarks_of(wrong) and not right["remarks"]
    new = ret_of(tan, NON_RESIDENT, "2026-27", 1)
    kinds = [c for c in law.codes("REMITTANCE", "2025", NON_RESIDENT) if c.for_codes]
    codes = [s["code"] for s in law.sections(tan.firm_id, NON_RESIDENT, day("01-05-2026"))]
    kind = next(c for c in kinds if any(x not in c.for_codes for x in codes))
    other = next(x for x in codes if x not in kind.for_codes)
    ok(api.post(f"/api/tds/returns/{new.id}/deductions", {"rows": [{"deductee": who.id, "amount": "50000", "paid_on": "10-04-2026", "code": other, "tax": "15000", "remittance": kind.code}]}, format="json"), 201)
    assert "does not go with payment code" in remarks_of(rows_of(api, new)[0])


def test_formats(api, tan):
    ret = ret_of(tan)
    url = f"/api/tds/returns/{ret.id}/challans"
    refused(api.post(url, {"date": "07-05-2026", "tax": "1", "bsr": "51003"}, format="json"), "exactly 7 digits")
    refused(api.post(url, {"date": "07-05-2026", "tax": "1", "serial_no": "123456"}, format="json"), "at most 5 digits")
    refused(api.post(f"/api/tds/returns/{ret.id}/payees", {"name": "X", "pan": "ABC1234"}, format="json"), "5 letters, 4 digits, 1 letter")
    refused(api.post("/api/tds/tans", {"client": tan.client_id, "tan": "BLR12345E"}, format="json"), "4 letters, 5 digits, 1 letter")
    refused(api.post("/api/tds/tans", {"client": tan.client_id, "tan": tan.tan}, format="json"), "entered already", code=409)


# ---------------------------------------------------------------- the tax follows by itself

def test_a_change_moves_the_later_rows(api, tan):
    """Fees of 30,000 and 25,000: tax on 55,000 with the second. Without the first there is none."""
    ret = ret_of(tan)
    who = payee(tan.client)
    url = f"/api/tds/returns/{ret.id}/deductions"
    one, two = ok(api.post(url, {"rows": [{"deductee": who.id, "amount": "30000", "paid_on": "05-04-2026", "code": "1027"}, {"deductee": who.id, "amount": "25000", "paid_on": "06-04-2026", "code": "1027"}]}, format="json"), 201)["saved"]
    tax = lambda pk: TdsDeduction.objects.get(pk=pk).tax  # noqa: E731
    assert (tax(one), tax(two)) == (D(0), D(5500))
    done = ok(api.post(url, {"rows": [{"id": one, "amount": "10000"}]}, format="json"), 201)
    assert done["changed"] == [two] and tax(two) == D(0)
    ok(api.post(url, {"rows": [{"id": one, "amount": "40000"}]}, format="json"), 201)
    assert tax(two) == D(6500)
    assert ok(api.post(f"{url}/delete", {"ids": [one]}, format="json"))["changed"] == [two] and tax(two) == D(0)


def test_typed_rate_needs_a_reason(api, tan):
    ret = ret_of(tan)
    who = payee(tan.client)
    url = f"/api/tds/returns/{ret.id}/deductions"
    row = {"deductee": who.id, "amount": "100000", "paid_on": "05-04-2026", "code": "1027"}
    refused(api.post(url, {"rows": [{**row, "rate": "2"}]}, format="json"), "Give a reason")
    refused(api.post(url, {"rows": [{**row, "rate": "2", "reason": "OT"}]}, format="json"), "Write the reason in the note")
    pk = ok(api.post(url, {"rows": [{**row, "rate": "2", "reason": "OT", "note": "Agreed with the assessing officer"}]}, format="json"), 201)["saved"][0]
    r = TdsDeduction.objects.get(pk=pk)
    assert (r.rate, r.tax, r.typed) == (D(2), D(2000), "RATE")
    ok(api.post(url, {"rows": [{"id": pk, "rate": "", "reason": ""}]}, format="json"), 201)
    r.refresh_from_db()
    assert (r.rate, r.tax, r.typed) == (D(10), D(10000), "")
    ok(api.post(url, {"rows": [{"id": pk, "tax": "9000"}]}, format="json"), 201)  # what was really deducted
    r.refresh_from_db()
    assert (r.tax, r.typed) == (D(9000), "TAX")


def test_preview_writes_nothing(api, tan):
    ret = ret_of(tan)
    got = ok(api.post(f"/api/tds/returns/{ret.id}/deductions/try", {"pan": "ABCPR1234K", "name": "New", "amount": "60000", "paid_on": "2026-04-05", "code": "1027"}, format="json"))
    assert (got["rate"], got["tax"]) == ("10", "6000.00") and "10%" in got["why"]
    assert ok(api.post(f"/api/tds/returns/{ret.id}/deductions/try", {"name": "New"}, format="json")) == {}
    assert not TdsDeduction.objects.exists() and not Deductee.objects.exists()


def test_certificate_over_the_api(api, tan):
    """2% up to 1,00,000; fees of 1,50,000: 2,000 + 5,000. Split into two rows for the file."""
    ret = ret_of(tan)
    who = payee(tan.client)
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [{"deductee": who.id, "amount": "150000", "paid_on": "05-05-2026", "code": "1027"}]}, format="json"), 201)
    pk = ok(api.post(f"/api/tds/returns/{ret.id}/payees/{who.id}/certificates", {"what": "certificate", "number": "0123456789", "code": "1027", "rate": "2", "limit": "100000", "valid_from": "01-04-2026", "valid_to": "31-03-2027"}, format="json"), 201)["id"]
    row = TdsDeduction.objects.get()
    assert row.tax == D(7000) and row.certificate_no == "0123456789" and row.reason == "A"
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions/{row.id}/split", {}, format="json"))
    assert sorted(TdsDeduction.objects.values_list("amount", "rate", "tax")) == [(D(50000), D(10), D(5000)), (D(100000), D(2), D(2000))]
    more = ok(api.get(f"/api/tds/payees/{who.id}"))["more"]
    assert more["certificates"][0]["used"] == "100000.00"
    ok(api.delete(f"/api/tds/certificates/certificate/{pk}"), 204)
    nobody = payee(tan.client, "Without", "")
    refused(api.post(f"/api/tds/returns/{ret.id}/payees/{nobody.id}/certificates", {"what": "declaration", "form": "121", "uin": "X1", "amount": "1", "date": "01-04-2026"}, format="json"), "Without a valid PAN")


# ---------------------------------------------------------------- payees

def test_the_same_pan_twice(api, tan):
    ret = ret_of(tan)
    url = f"/api/tds/returns/{ret.id}/payees"
    a = ok(api.post(url, {"name": "Ravi", "pan": "abcpr1234k"}, format="json"), 201)["saved"][0]
    got = refused(api.post(url, {"name": "Ravi K", "pan": "ABCPR1234K"}, format="json"), "has this PAN already", code=409)
    assert got["same"] == a
    b = ok(api.post(url, {"name": "Ravi K", "pan_state": "APPLIED"}, format="json"), 201)["saved"][0]
    pay(ret, Deductee.objects.get(pk=b), "1023", "50000", "05-04-2026")
    ok(api.post("/api/tds/payees/join", {"keep": a, "other": b}, format="json"))
    assert Deductee.objects.count() == 1
    row = TdsDeduction.objects.get()
    assert row.deductee_id == a and row.tax == D(500), "with the PAN the normal rate holds again"
    assert Deductee.objects.get().kind == "INDIVIDUAL"


def test_pan_is_masked_and_revealing_is_logged(api, tan, preparer, firm):
    ret = ret_of(tan)
    who = payee(tan.client)
    text = "".join(api.get(f"/api/tds/{x}").content.decode() for x in ("tans", f"tans/{tan.id}", f"returns/{ret.id}", f"returns/{ret.id}/payees", f"returns/{ret.id}/deductions", f"payees/{who.id}"))
    assert who.pan not in text and tan.tan not in text and "234K" in text
    # what is shown masked and sent back like that changes nothing
    ok(api.patch(f"/api/tds/payees/{who.id}", {"pan": "••••••234K", "name": "Ravi C"}, format="json"))
    who.refresh_from_db()
    assert who.pan == "ABCPR1234K" and who.name == "Ravi C"
    assert ok(api.post("/api/tds/reveal", {"what": "payee", "id": who.id}, format="json"))["number"] == "ABCPR1234K"
    entry = AuditLog.objects.filter(action="revealed").latest("id")
    assert entry.record_id == str(who.id) and "ABCPR" not in f"{entry.note}{entry.new_value}{entry.old_value}"
    ok(api.patch(f"/api/tds/payees/{who.id}", {"pan": "ABCPZ9876K"}, format="json"))
    ok(api.delete(f"/api/tds/payees/{who.id}"), 204)
    log = " ".join(f"{e.old_value} {e.new_value}" for e in AuditLog.objects.filter(model="tds.Deductee"))
    assert "ABCPZ9876K" not in log and "ABCPR1234K" not in log and "876K" in log
    # without the right nothing is revealed
    from apps.tds.models import TdsRight
    TdsRight.objects.create(firm=firm, role="preparer", right="PAN", allowed=False)
    refused(api.post("/api/tds/reveal", {"what": "tan", "id": tan.id}, format="json"), "does not have the right", code=403)


# ---------------------------------------------------------------- deductor

def test_deductor(api, tan):
    ret = ret_of(tan)
    url = f"/api/tds/returns/{ret.id}/deductor"
    got = ok(api.get(url))
    assert {"district", "mobile", "city"} <= {b["key"] for b in got["deductor"]}
    # Stage 12T (D1) shows a City under both Acts. The file of 2026-27 has no place for it, so it is never asked for there
    assert not next(b for b in got["deductor"] if b["key"] == "city")["needed"]
    assert got["missing"] and got["client_has"]["name"] == "Demo Works Private Limited"
    ok(api.put(url, {"data": {"name": "Another name", "door": "12", "pincode": "560001", "p_name": "Asha Rao", "p_pan": "ABCPR1234K"}}, format="json"))
    # what is there is written over only where the user said so
    assert "name" not in ok(api.post(f"{url}/from-client", {"over": []}, format="json"))["taken"]
    got = ok(api.get(url))
    assert got["data"]["name"] == "Another name" and got["data"]["p_pan"].endswith("234K") and "ABCPR" not in str(got["data"]) and got["differs"] == ["name"]
    ok(api.post(f"{url}/from-client", {"over": ["name"]}, format="json"))
    ok(api.put(url, {"data": {"p_pan": "••••••234K", "door": "14"}}, format="json"))
    got = ok(api.get(url))
    assert got["data"]["name"] == "Demo Works Private Limited" and got["data"]["door"] == "14"
    assert ok(api.post("/api/tds/reveal", {"what": "person", "id": ret.id}, format="json"))["number"] == "ABCPR1234K"
    refused(api.put(url, {"data": {"pincode": "56001"}}, format="json"), "has 6 digits")
    # the next year begins with what there is; an older form asks its own boxes
    later = ret_of(tan, fy="2025-26", quarter=4)
    old = ok(api.get(f"/api/tds/returns/{later.id}/deductor"))
    assert old["copied"] and old["data"]["door"] == "14" and {b["key"] for b in old["since_last"]} == {"address_changed", "p_address_changed"}
    ok(api.put(f"/api/tds/returns/{later.id}/deductor", {"data": {}, "answers": {"address_changed": "N"}}, format="json"))
    assert TdsReturn.objects.get(pk=later.id).answers == {"address_changed": "N"}


# ---------------------------------------------------------------- opening, rights, firms

def test_open_a_return(api, tan):
    pk = ok(api.post(f"/api/tds/tans/{tan.id}/open", {"purpose": "RESIDENT", "fy": "2026-27", "quarter": 1}, format="json"))["id"]
    assert ok(api.post(f"/api/tds/tans/{tan.id}/open", {"purpose": "RESIDENT", "fy": "2026-27", "quarter": "1"}, format="json"))["id"] == pk
    head = ok(api.get(f"/api/tds/returns/{pk}"))
    assert (head["form"], head["words"]["year"], head["due_date"]) == ("140", "Tax Year", "2026-07-31")
    old = ok(api.post(f"/api/tds/tans/{tan.id}/open", {"purpose": "RESIDENT", "fy": "2025-26", "quarter": 4}, format="json"))["id"]
    assert ok(api.get(f"/api/tds/returns/{old}"))["form"] == "26Q"
    for wrong in ({"purpose": "RENT", "fy": "2026-27", "quarter": 1}, {"purpose": "RESIDENT", "fy": "2026-27", "quarter": 12}, {"purpose": "RESIDENT", "fy": "2030-31", "quarter": 1}):
        refused(api.post(f"/api/tds/tans/{tan.id}/open", wrong, format="json"), "Pick a")
    refused(api.post(f"/api/tds/tans/{tan.id}/open", {"purpose": "RESIDENT", "fy": "x", "quarter": 1}, format="json"), "financial year")
    grid = ok(api.get(f"/api/tds/tans/{tan.id}?fy=2026-27"))
    assert [f["form"] for f in grid["forms"]] == ["138", "140", "144", "143"] and not grid["forms"][1]["quarters"][0]["status"], "opened and still empty is not begun"
    for purpose, fy in (("SALARY", "2026-27"), ("NON_RESIDENT", "2026-27"), ("TCS", "2026-27"), ("SALARY", "2025-26"), ("NON_RESIDENT", "2025-26"), ("TCS", "2025-26")):
        r = ret_of(tan, purpose, fy)
        for what in ("deductor", "payees", "challans", "deductions"):
            ok(api.get(f"/api/tds/returns/{r.id}/{what}"))


def test_a_filed_return_is_closed_to_the_api(api, tan):
    ret = ret_of(tan)
    who, c = payee(tan.client), challan_of(tan, "1000")
    row = pay(ret, who, "1023", "100000", "05-04-2026", c)
    ret.locked, ret.status = True, "FILED"
    ret.save()
    base = f"/api/tds/returns/{ret.id}"
    for call in (api.post(f"{base}/deductions", {"rows": [{"id": row.id, "amount": "1"}]}, format="json"), api.post(f"{base}/deductions/delete", {"ids": [row.id]}, format="json"), api.patch(f"{base}/challans/{c.id}", {"tax": "2"}, format="json"),
                 api.delete(f"{base}/challans/{c.id}"), api.post(f"{base}/challans", {"date": "07-05-2026", "tax": "1"}, format="json"), api.delete(f"/api/tds/payees/{who.id}"), api.post(f"{base}/deductions/again", {}, format="json")):
        refused(call, "This return is filed", code=409)
    assert all(not r["editable"] and not r["can_delete"] for r in rows_of(api, ret) + rows_of(api, ret, "challans"))


def test_another_firm_sees_nothing(tan):
    ret, who, c = ret_of(tan), payee(tan.client), challan_of(tan, "1000")
    row = pay(ret, who, "1023", "100000", "05-04-2026", c)
    other = APIClient()
    other.force_authenticate(User.objects.create_user("stranger", password="x-long-enough-1", firm=Firm.objects.create(name="Another firm"), role="partner"))
    assert ok(other.get("/api/tds/tans"))["tans"] == []
    b = f"/api/tds/returns/{ret.id}"
    for method, url, data in [("get", f"/api/tds/tans/{tan.id}", None), ("patch", f"/api/tds/tans/{tan.id}", {"branch": "x"}), ("delete", f"/api/tds/tans/{tan.id}", None), ("post", f"/api/tds/tans/{tan.id}/open", {"purpose": "RESIDENT", "fy": "2026-27", "quarter": 1}),
                              ("get", b, None), ("get", f"{b}/deductor", None), ("put", f"{b}/deductor", {"data": {}}), ("post", f"{b}/deductor/from-client", {}), ("get", f"{b}/payees", None), ("post", f"{b}/payees", {"name": "x"}),
                              ("get", f"{b}/challans", None), ("post", f"{b}/challans", {}), ("patch", f"{b}/challans/{c.id}", {}), ("get", f"/api/tds/challans/{c.id}/use", None), ("get", f"{b}/deductions", None), ("post", f"{b}/deductions", {"rows": []}),
                              ("post", f"{b}/deductions/delete", {"ids": [row.id]}), ("post", f"{b}/deductions/{row.id}/split", {}), ("post", f"{b}/deductions/again", {}), ("post", f"{b}/deductions/try", {}), ("get", f"/api/tds/payees/{who.id}", None),
                              ("patch", f"/api/tds/payees/{who.id}", {"name": "x"}), ("post", "/api/tds/payees/join", {"keep": who.id, "other": who.id}), ("post", f"{b}/payees/{who.id}/certificates", {}), ("post", "/api/tds/reveal", {"what": "payee", "id": who.id}),
                              ("post", "/api/tds/reveal", {"what": "tan", "id": tan.id}), ("post", "/api/tds/reveal", {"what": "person", "id": ret.id})]:
        assert getattr(other, method)(url, data, format="json").status_code == 404, (method, url)
    assert APIClient().get("/api/tds/tans").status_code in (401, 403)


def test_numbers_of_queries_stay_low(api, tan, django_assert_max_num_queries):
    ret = ret_of(tan)
    c = challan_of(tan, "99999")
    for i in range(30):
        pay(ret, payee(tan.client, f"P{i}", f"ABCP{chr(65 + i % 26)}{1000 + i}K"), "1023", "40000", "05-04-2026", c)
    for what in ("payees", "challans", "deductions"):
        with django_assert_max_num_queries(25):
            ok(api.get(f"/api/tds/returns/{ret.id}/{what}"))
    with django_assert_max_num_queries(25):
        ok(api.get(f"/api/tds/returns/{ret.id}"))


# ---------------------------------------------------------------- Rates and dates (stage 1T on the screen)

def test_rate_book(api, boss, tan, firm):
    book = ok(boss.get("/api/tds/rates?fy=2026-27"))
    assert book["to_confirm"] == book["count"] and book["act"] == "Income-tax Act, 2025"
    row = next(r for r in book["rules"] if r["code"] == "1027")
    refused(api.patch(f"/api/tds/rates/rules/{row['id']}", {"rate": "5"}, format="json"), "does not have the right", code=403)
    who, ret = payee(tan.client), ret_of(tan)
    line = pay(ret, who, "1027", "100000", "05-04-2026")
    assert ok(boss.post("/api/tds/rates/rules/confirm", {"ids": [row["id"]]}, format="json"))["confirmed"] == 1
    mine = next(r for r in ok(boss.get("/api/tds/rates?fy=2026-27"))["rules"] if r["code"] == "1027")
    assert mine["own"] and mine["ca_confirmed"] and mine["id"] != row["id"]
    # from a day on: two rows, the later one unconfirmed again
    ok(boss.patch(f"/api/tds/rates/rules/{mine['id']}", {"rate": "5", "from_day": "01-05-2026"}, format="json"))
    both = [r for r in ok(boss.get("/api/tds/rates?fy=2026-27"))["rules"] if r["code"] == "1027"]
    assert [(r["rate"][:4], r["valid_from"], r["valid_to"], r["ca_confirmed"]) for r in sorted(both, key=lambda r: r["valid_from"])] == [("10.0", "2026-04-01", "2026-04-30", True if both[0]["ca_confirmed"] or both[1]["ca_confirmed"] else False), ("5.00", "2026-05-01", None, False)]
    late = pay(ret, who, "1027", "100000", "05-05-2026")
    assert (line.tax, late.tax) == (D(10000), D(5000))
    assert law.rules(None, day("05-05-2026"))  # the common rows are as they were
    from apps.tds.models import TdsRule
    assert TdsRule.objects.get(pk=row["id"]).rate == D(10) and TdsRule.objects.get(pk=row["id"]).valid_to is None
    # an extension of one due date
    ok(boss.post("/api/tds/rates/dues", {"what": "STATEMENT", "purpose": "RESIDENT", "quarter": 1, "only_for": "30-06-2026", "date": "15-08-2026", "valid_from": "01-04-2026", "description": "Extended"}, format="json"), 201)
    assert str(returns.due_date(ret)) == "2026-08-15"


def test_rates_changed_later_reach_the_rows(boss, api, tan):
    ret, who = ret_of(tan), payee(tan.client)
    row = pay(ret, who, "1027", "100000", "05-04-2026")
    rule = next(r for r in ok(boss.get("/api/tds/rates?fy=2026-27"))["rules"] if r["code"] == "1027")
    ok(boss.patch(f"/api/tds/rates/rules/{rule['id']}", {"rate": "8"}, format="json"))
    assert ok(api.post(f"/api/tds/returns/{ret.id}/deductions/again", {}, format="json"))["changed"] == [row.id]
    row.refresh_from_db()
    assert row.tax == D(8000)


def test_rights_table(boss, api, reviewer):
    got = ok(boss.get("/api/tds/rights"))
    assert {"role": "preparer", "right": "PREPARE"} in got["given"] and {"role": "preparer", "right": "RATES"} not in got["given"]
    refused(boss.put("/api/tds/rights", {"role": "preparer", "right": "RATES", "allowed": True}, format="json"), "Only a partner", code=403)
    reviewer.role = "partner"
    reviewer.save()
    ok(boss.put("/api/tds/rights", {"role": "preparer", "right": "RATES", "allowed": True}, format="json"))
    assert {"role": "preparer", "right": "RATES"} in ok(api.get("/api/tds/rights"))["given"]


def test_buyers_of_a_tcs_return(api, tan):
    ret = ret_of(tan, TCS)
    got = ok(api.get(f"/api/tds/returns/{ret.id}/deductions"))["block"]
    assert got["title"] == "Collections" and {"received", "resident", "pe"} <= {c["name"] for c in got["columns"]}
    who = payee(tan.client, "Buyer Limited", "AAACB1234C")
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [{"deductee": who.id, "amount": "100000", "paid_on": "05-04-2026", "code": "1073", "received": "118000"}]}, format="json"), 201)
    assert TdsDeduction.objects.get().tax == D(2000)


def test_interest_of_a_challan_by_quarter(api, tan):
    ret = ret_of(tan)
    url = f"/api/tds/returns/{ret.id}/challans"
    c = ok(api.post(url, {"date": "07-05-2026", "tax": "1000", "interest": "100", "fee": "200", "interest_here": "60", "others_here": "200"}, format="json"), 201)["saved"][0]
    second = ret_of(tan, quarter=2)
    challans.allocate(TdsChallan.objects.get(pk=c), ("RESIDENT", "2026-27", 2), "40", None)
    refused(api.patch(f"{url}/{c}", {"interest_here": "61"}, format="json"), "only 100 was paid")
    pay(second, payee(tan.client), "1023", "100000", "05-07-2026", TdsChallan.objects.get(pk=c))
    assert rows_of(api, second, "challans")[0]["values"]["interest_here"] == "40.00"
    refused(api.delete(f"{url}/{c}"), "uses this challan", code=409)
    assert deductions.period_of(second).label
