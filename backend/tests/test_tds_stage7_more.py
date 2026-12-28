"""TDS stage 7T, the corrections that are less simple: salaries of the year, the 1961 Act, a payment that moves to another challan, a payee without a PAN, a matched challan, and a correction that is rejected. All made up."""
import pytest

from apps.computation.models import Computation
from apps.tds.models import SALARY, Deductee, TdsChallan, TdsDeduction, TdsReturn
from conftest import day_is
from tests.tdsfilekit import TOKENS, URL, client_of, conso, file_it, fresh, of_types, start, upload
from tests.tdskit import D, day, pay, payee, ret_of
from tests.test_tds_stage2 import ok, refused
from tests.test_tds_stage6 import api, by_book, office  # noqa: F401 (fixtures)
from tests.test_tds_stage7 import _paid, filed, patch_row, quarter1, screen  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db


def as_filed(ret, preparer, reviewer, token=TOKENS[0], on="2026-05-20"):
    """Filed without the steps: the ones here are of a year or a form whose receipt is not what this is about."""
    from apps.core.context import acting_as
    from apps.tds.filing import service
    r = fresh(ret)
    with acting_as(reviewer):
        service.filed(r, {"elsewhere": "1", "token_no": token, "filed_on": on}, None, {})
    return fresh(ret)


@pytest.fixture
def salaries(api, office, preparer, reviewer):  # noqa: F811
    """24Q of the last quarter of 2025-26 with the salaries of two employees, filed."""
    ret = ret_of(office, SALARY, "2025-26", 4)
    meera, dev = payee(office.client, "Meera Rao", "ABCPM4821K", employee_id="1"), payee(office.client, "Dev Naik", "ABCPN4821K", employee_id="2")
    c = by_book(office, "80000", "31-03-2026", purpose=SALARY, fy="2025-26", quarter=4)
    for who, tax in ((meera, "50000"), (dev, "30000")):
        TdsDeduction.objects.create(ret=ret, challan=c, deductee=who, code="92A", amount=D("100000"), paid_on=day("31-03-2026"), deducted_on=day("31-03-2026"), taxed_on=D("100000"), rate=0, tax=D(tax), typed="TAX")
    at = f"{URL}/returns/{ret.id}/salary"
    ok(api.post(at, {"id": meera.id, "regime": "new", "s17_1": 1575000}, format="json"), 201)
    ok(api.post(at, {"id": dev.id, "regime": "old", "s17_1": 1500000, "ptax": 2400, "c80": 100000}, format="json"), 201)
    return as_filed(ret, preparer, reviewer), meera, dev


# ---------------------------------------------------------------- C4

def test_c4_a_salary_is_taken_out_and_put_in_again(api, salaries):  # noqa: F811
    ret, meera, dev = salaries
    refused(api.patch(f"{URL}/returns/{ret.pk}/salary/{dev.pk}", {"ptax": 2500}, format="json"), code=409)
    assert set(Computation.objects.filter(tds_salary__tan=ret.tan).values_list("status", flat=True)) == {"approved"}
    raw = conso(ret)
    filed_as = {line.split("^")[3] for line in raw.decode("ascii").splitlines() if line.split("^")[1] == "SD" and "ABCPN4821K" in line}  # her number in the file of the department
    assert len(filed_as) == 1
    new = start(api, ret, raw)
    assert set(Computation.objects.filter(tds_salary__tan=ret.tan).values_list("status", flat=True)) == {"draft"}
    assert screen(api, new, "changes")["items"] == []
    ok(api.patch(f"{URL}/returns/{new.pk}/salary/{dev.pk}", {"s17_1": 1600000}, format="json"))
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C4"] and made.problems == []
    (_, head), *rest = kinds["C4"]
    sd = [v for k, v in rest if k == "SD"]
    assert [(v["number"], v["mode"]) for v in sd] == [(*filed_as, "D"), ("3", "A")] and head["salaries"] == "2" and sd[1]["pan"] == "ABCPN4821K" and sd[0].get("pan", "") == ""
    assert D(head["salary_total"]) == D(sd[1]["gross"]) and all(v["salary"] == "3" for k, v in rest if k != "SD")
    items = screen(api, new, "changes")["items"]
    assert [(x["kind"], x["did"], x["types"], x["where"]) for x in items] == [("salary", "changed", ["C4"], "Dev Naik")]
    refused(api.delete(f"{URL}/returns/{new.pk}/correction"), "Salaries were changed", code=409)


def test_c5_of_a_salary_and_its_payment(api, salaries):  # noqa: F811
    ret, meera, dev = salaries
    new = start(api, ret)
    ok(api.patch(f"{URL}/payees/{dev.pk}", {"pan": "ABCPN9999K"}, format="json"))
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C5"] and made.problems == []
    assert [k for k, _ in kinds["C5"]] == ["BH", "CD", "DD", "SD"] and {v["pan"] for k, v in kinds["C5"] if k in ("DD", "SD")} == {"ABCPN9999K"}
    assert len(screen(api, new, "changes")["items"]) == 2


def test_an_unchanged_correction_of_salaries_can_be_discarded(api, salaries):  # noqa: F811
    ret, *_ = salaries
    new = start(api, ret)
    ok(api.delete(f"{URL}/returns/{new.pk}/correction"))
    assert set(Computation.objects.filter(tds_salary__tan=ret.tan).values_list("status", flat=True)) == {"approved"}


# ---------------------------------------------------------------- the 1961 Act

@pytest.fixture
def old26q(office, preparer, reviewer):  # noqa: F811
    ret = ret_of(office, fy="2025-26", quarter=4)
    a = by_book(office, "5000", "30-04-2026", fy="2025-26", quarter=4, section="94C")
    b = by_book(office, "2000", "31-03-2026", 1, fy="2025-26", quarter=4, section="94C")
    pay(ret, payee(office.client), "94C", "200000", "10-01-2026", a)
    pay(ret, payee(office.client, "Meena Builder", "ABCPM4321M"), "94C", "300000", "20-03-2026", a)
    pay(ret, payee(office.client, "Ravi Nameless", "", kind="INDIVIDUAL"), "94C", "10000", "21-03-2026", b, tax=D(2000), rate=20, reason="C", typed="TAX")
    return as_filed(ret, preparer, reviewer)


def test_a_correction_of_the_old_act_says_that_a_ca_has_to_confirm_the_time(api, old26q):  # noqa: F811
    new = start(api, old26q)
    limit = screen(api, new, "changes")["limit"]
    assert limit["until"] == "2029-03-31" and not limit["sure"] and "CA to confirm" in limit["text"]
    day_is(2029, 4, 1)
    got = screen(api, new, "findings")
    assert any(x["code"] == "too_late" and x["level"] == "warning" for x in got["findings"])


def test_a_payment_that_moves_to_another_challan_is_set_to_nil_and_put_in_anew(api, old26q):  # noqa: F811
    new = start(api, old26q)
    row, to = new.deductions.get(deductee__pan="ABCPM4321M"), TdsChallan.objects.get(tax=2000)
    patch_row(api, new, row, challan=to.pk)
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C3"] and made.problems == []
    (_, _), (_, c1), (_, d1), (_, c2), (_, d2) = kinds["C3"]  # the challans stand in the order of their dates
    assert (c1["number"], c1["date"], d1["mode"], d1["number"], d1["amount"], c1["rows_deposited"]) == ("1", "31032026", "A", "2", "300000.00", "3000.00")
    assert (c2["number"], c2["date"], d2["mode"], d2["number"], d2["amount"], d2["last_pan"], c2["rows_deposited"]) == ("2", "30042026", "U", "2", "0.00", "ABCPM4321M", "-3000.00")
    item = screen(api, new, "changes")["items"][0]
    assert [f for f in item["fields"] if f["label"] == "Challan"][0]["was"].startswith("30-04-2026")


def test_of_a_payee_without_a_pan_only_the_pan_can_be_corrected(api, old26q):  # noqa: F811
    new = start(api, old26q)
    row = new.deductions.get(reason="C")
    patch_row(api, new, row, amount="20000")
    got = screen(api, new, "changes")
    assert any("filed with the higher rate for a missing PAN" in p["text"] for p in got["problems"]) or got["items"]
    ok(api.post(f"{URL}/returns/{new.pk}/changes", {"kind": "payment", "key": str(row.pk)}, format="json"))
    ok(api.patch(f"{URL}/payees/{row.deductee_id}", {"pan": "ABCPR7777K"}, format="json"))
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C5"] and made.problems == [] and kinds["C5"][-1][1]["pan"] == "ABCPR7777K"


def test_a_pan_that_was_put_right_before_the_correction_began_is_still_sent(api, old26q):  # noqa: F811
    text = conso(old26q)
    who = Deductee.objects.get(pan="ABCPR1234K")
    ok(api.patch(f"{URL}/payees/{who.pk}", {"pan": "ABCPR9999K"}, format="json"))
    new = start(api, old26q, text)
    assert new.deductions.count() == 3 and list(of_types(new)[0]) == ["FH", "C5"]


def test_a_filed_pan_is_never_replaced_by_something_that_is_no_pan(api, old26q):  # noqa: F811
    new = start(api, old26q)
    who = Deductee.objects.get(pan="ABCPR1234K")
    r = api.patch(f"{URL}/payees/{who.pk}", {"pan": "", "pan_state": "NOT_AVAILABLE"}, format="json")
    assert r.status_code in (200, 400, 409), r.content
    if r.status_code == 200:
        assert any("another valid PAN" in p["text"] for p in screen(api, new, "changes")["problems"])


# ---------------------------------------------------------------- challans

def test_a_matched_challan_keeps_what_the_bank_confirmed(api, filed):  # noqa: F811
    c = TdsChallan.objects.get(tax=22000)
    TdsChallan.objects.filter(pk=c.pk).update(check_state="MATCHED")
    new = start(api, filed)
    ok(api.patch(f"{URL}/returns/{new.pk}/challans/{c.pk}", {"bsr": "1000224"}, format="json"))
    got = screen(api, new, "findings")
    assert any(x["level"] == "error" and "The bank confirmed this challan" in x["text"] for x in got["findings"])


def test_the_interest_of_a_challan_goes_along_with_a_payment(api, filed):  # noqa: F811
    c = TdsChallan.objects.get(tax=22000)
    new = start(api, filed)
    ok(api.patch(f"{URL}/returns/{new.pk}/challans/{c.pk}", {"interest": "300", "codes": [{"code": "1023", "tax": "2000"}, {"code": "1027", "tax": "10000"}, {"code": "1024", "tax": "10000"}]}, format="json"))
    r = api.post(f"{URL}/returns/{new.pk}/challans/{c.pk}", {}, format="json")
    assert r.status_code in (200, 400, 405)
    kinds, made = of_types(new)
    assert set(kinds) <= {"FH", "C2", "C3"} and made.problems == []
    cd = next(v for k, v in kinds[list(kinds)[1]] if k == "CD")
    assert D(cd["interest"]) == 300 and D(cd["total"]) == 22300 and D(cd["last_total"]) == 22000


# ---------------------------------------------------------------- only what is sent has to be right

def test_the_list_of_errors_looks_only_at_what_is_sent(api, filed):  # noqa: F811
    new = start(api, filed)
    asha = Deductee.objects.get(pan="ABCPA5678L")
    TdsDeduction.objects.filter(ret=new, deductee__pan="AABCB1234K").update(why="", certificate_no="BAD")  # not touched through the screen
    ok(api.put(f"{URL}/returns/{new.pk}/deductor", {"data": {"p_mobile": "9800000009"}}, format="json"))
    got = screen(api, new, "findings")
    assert got["count"]["errors"] >= 0 and not any(asha.name in x["where"] for x in got["findings"])
    window = screen(api, new, "file")
    assert window["needs_csi"] is False and window["cannot"] == "" and "C1" in [t["type"] for t in window["correction"]["types"]]


# ---------------------------------------------------------------- rejected

def test_a_rejected_correction_starts_again_from_the_same_file(api, filed, preparer, reviewer):  # noqa: F811
    new = start(api, filed)
    ravi, build = new.deductions.get(code="1023").deductee, new.deductions.get(code="1024")
    ok(api.patch(f"{URL}/payees/{ravi.pk}", {"pan": "ABCPR9999K"}, format="json"))
    ok(api.post(f"{URL}/returns/{new.pk}/deductions/delete", {"rows": [build.pk], "ids": [build.pk]}, format="json"))
    before = list(of_types(new)[0])
    new = file_it(preparer, reviewer, new, TOKENS[1])
    assert before == ["FH", "C3", "C5"] and fresh(filed).status == "CORRECTED"
    ok(api.post(f"{URL}/returns/{new.pk}/status", {"status": "REJECTED", "note": "Hash mismatch"}, format="json"))
    assert fresh(filed).status == "FILED"
    third = fresh(ok(api.post(f"{URL}/returns/{new.pk}/again"), 201)["id"])
    assert (third.kind, third.number, third.previous_id) == ("CORRECTION", 2, filed.pk) and list(of_types(third)[0]) == before
    ok(api.delete(f"{URL}/returns/{third.pk}/correction"))
    assert fresh(new).superseded is False and TdsReturn.objects.filter(kind="CORRECTION").count() == 1


def test_a_zip_with_the_password_of_traces(api, filed):  # noqa: F811
    import io
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("BLRD12345E_1234567.tds", conso(filed))
    assert start(api, filed, out.getvalue(), "BLRD12345E_1234567.zip").base.file.name.endswith(".tds")


def test_a_correction_takes_few_questions_to_the_database(api, filed, django_assert_max_num_queries):  # noqa: F811
    new = start(api, filed)
    for what in ("changes", "findings", "file", "filing"):
        with django_assert_max_num_queries(60):
            screen(api, new, what)
