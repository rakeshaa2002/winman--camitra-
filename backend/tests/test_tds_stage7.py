"""TDS stage 7T: filing in five steps (9.1), the status (9.2), the defaults (9.3) and the correction return (9.4), with the three tests of 9.5. Every PAN, TAN and number is made up."""
import io
import zipfile

import pytest

from apps.core.models import AuditLog
from apps.tds import returns
from apps.tds.models import TdsBase, TdsChallan, TdsChallanCode, TdsDefault, TdsReturn, TdsStatusEvent
from conftest import day_is
from tests.tdsfilekit import HASH, TOKENS, URL, client_of, conso, do, file_it, fresh, good_file, let_stand, of_types, receipt_pdf, start, upload
from tests.tdskit import D, challan_of, day, pay, payee, ret_of
from tests.test_tds_stage2 import ok, refused
from tests.test_tds_stage6 import api, by_book, office  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db


@pytest.fixture
def boss(reviewer):
    return client_of(reviewer)


@pytest.fixture
def quarter1(office):  # noqa: F811
    """Two challans, three payees and four payments of the first quarter."""
    ret = ret_of(office)
    ravi, asha, build = payee(office.client), payee(office.client, "Asha Consultant", "ABCPA5678L"), payee(office.client, "Demo Builders Limited", "AABCB1234K")
    one, two = _paid(office, "30-04-2026", 0, {"1023": 2000, "1027": 10000, "1024": 10000}), _paid(office, "30-06-2026", 1, {"1027": 10000})
    pay(ret, ravi, "1023", "200000", "10-04-2026", one)
    pay(ret, asha, "1027", "100000", "15-04-2026", one)
    pay(ret, build, "1024", "500000", "20-04-2026", one)
    pay(ret, asha, "1027", "100000", "10-06-2026", two)
    day_is(2026, 7, 20)
    return ret


def _paid(tan, date, n, codes):
    c = by_book(tan, str(sum(codes.values())), date, n)
    for code, tax in codes.items():
        TdsChallanCode.objects.create(challan=c, code=code, tax=D(tax))
    return c


@pytest.fixture
def filed(quarter1, preparer, reviewer):
    return file_it(preparer, reviewer, quarter1)


def screen(api, ret, what="filing"):  # noqa: F811
    return ok(api.get(f"{URL}/returns/{ret.pk}/{what}"))


def steps(api, ret):  # noqa: F811
    return {s["key"]: s["done"] for s in screen(api, ret)["steps"]}


def patch_row(api, ret, row, code=201, **values):  # noqa: F811
    return ok(api.post(f"{URL}/returns/{ret.pk}/deductions", {"rows": [{"id": row.pk, **values}]}, format="json"), code)


# ---------------------------------------------------------------- 9.5 c: only a PAN

def test_9_5_c_changing_only_a_pan_makes_a_c5_and_nothing_else(api, filed):  # noqa: F811
    new = start(api, filed)
    assert (new.kind, new.number, new.previous_id, new.status) == ("CORRECTION", 1, filed.pk, "DRAFT")
    got = screen(api, new, "changes")
    assert (got["items"], got["types"], got["before"]) == ([], [], []) and [p["text"] for p in got["problems"]] == ["Nothing is different from what the department has, so there is nothing to correct."]
    ravi = new.deductions.get(code="1023").deductee
    ok(api.patch(f"{URL}/payees/{ravi.pk}", {"pan": "ABCPR9999K"}, format="json"))
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C5"] and made.problems == []
    assert kinds["FH"]["upload_type"] == "C" and kinds["FH"]["hash"] == HASH and kinds["FH"]["batches"] == "1"
    head, challan, row = kinds["C5"]
    assert (head[1]["original_token"], head[1]["previous_token"], head[1]["challans"]) == (TOKENS[0], TOKENS[0], "1")
    assert challan[0] == "CD" and {k: v for k, v in row[1].items() if v and k not in ("line", "record", "batch")} == {"number": row[1]["number"], "challan": "1", "pan": "ABCPR9999K", "last_deducted": "2000.00", "last_deposited": "2000.00"}
    got = screen(api, new, "changes")
    assert got["types"] == [{"value": "C5", "label": "PAN"}] and len(got["items"]) == 1
    assert got["items"][0]["fields"][0]["was"] != "ABCPR1234K"  # masked until somebody asks


# ---------------------------------------------------------------- 9.5 b: a filed return cannot be edited

def test_9_5_b_a_filed_return_cannot_be_edited_by_any_route(api, boss, filed):  # noqa: F811
    from django.db import transaction
    from django.urls import get_resolver
    row, challan, who = filed.deductions.first(), filed.deductions.first().challan, filed.deductions.first().deductee
    tried = 0
    for pattern in get_resolver("apps.tds.urls").url_patterns:
        route = str(pattern.pattern)
        if "<int:ret_id>" not in route:
            continue
        for method in ("post", "patch", "put", "delete"):
            if method not in getattr(pattern.callback.cls, "http_method_names", []) or not hasattr(pattern.callback.cls, method):
                continue
            url = "/api/" + route.replace("<int:ret_id>", str(filed.pk)).replace("<int:challan_id>", str(challan.pk)).replace("<int:row_id>", str(row.pk)).replace("<int:payee_id>", str(who.pk)).replace("<int:pk>", "1").replace("<str:kind>", "check").replace("<str:what>", "deductions")
            tried += 1
            for body in ({}, {"rows": [{"id": row.pk, "amount": "1"}], "ids": [row.pk], "data": {"name": "X"}, "amount": "1", "tax": "1", "reason": "x", "state": "VALID", "code": "1023", "date": "2026-05-07", "parts": [], "do": "take_back"}):
                with transaction.atomic():  # each request ends by itself, also where a view saves step by step
                    r = getattr(boss, method)(url, body, format="json")
                assert r.status_code < 500, (method, url, r.content[:300])
    assert tried > 20
    now = fresh(filed)
    assert (now.status, now.locked, now.deductions.count()) == ("FILED", True, 4) and {str(r.amount) for r in now.deductions.all()} == {"200000.00", "100000.00", "500000.00"}
    challan.refresh_from_db()
    assert challan.tax == D(22000) and AuditLog.objects.filter(model="tds.TdsDeduction", action="updated", record_id=str(row.pk)).count() == 0
    refused(api.post(f"{URL}/returns/{filed.pk}/deductions", {"rows": [{"id": row.pk, "amount": "1"}]}, format="json"), "filed", code=409)
    refused(api.patch(f"{URL}/returns/{filed.pk}/challans/{challan.pk}", {"tax": "1"}, format="json"), "filed", code=409)


# ---------------------------------------------------------------- 9.5 a: the Justification Report

def test_9_5_a_short_payment_and_interest_linked_to_the_challan_with_the_wrong_bsr(api, boss, firm, preparer, reviewer):  # noqa: F811
    from openpyxl import Workbook
    from tests.tdskit import company, tan_of
    tan = tan_of(company(firm))
    ret = ret_of(tan, fy="2025-26", quarter=1)
    wrong = challan_of(tan, "246818", "07-05-2025", fy="2025-26", bsr="0240825", serial_no="00417")
    other = challan_of(tan, "5000", "07-06-2025", fy="2025-26", bsr="0510308", serial_no="00012")
    pay(ret, payee(tan.client), "94C", "24681800", "20-04-2025", wrong)
    pay(ret, payee(tan.client, "Asha Consultant", "ABCPA5678L"), "4JB", "50000", "20-05-2025", other)
    TdsReturn.objects.filter(pk=ret.pk).update(locked=True, status="FILED", filed_on=day("25-07-2025"), token_no=TOKENS[0])
    book = Workbook()
    s = book.active
    s.title = "Summary"
    for row in (["Justification Report for Form 26Q"], ["S.No.", "Type of default", "Amount of default", "Amount reported as interest / others", "Payable"], [1, "Short payment", 246818, 0, 246818], [2, "Short deduction", 0, 0, 0],
                [3, "Interest on payment default u/s 201(1A)", 25914, 0, 25914], ["(a)", "Interest on short payment", 25914, 0, 25914], ["(b)", "Interest on late payment", 0, 0, 0], [4, "Late filing fee u/s 234E", 0, 0, 0], ["", "Net payable (rounded off)", "", "", 272730]):
        s.append(row)
    t = book.create_sheet("Short payment")
    for row in (["Details of short payment"], ["Sr. No.", "BSR Code", "Date of deposit", "Challan serial no", "Challan amount", "Short payment", "Reason"], [1, "360743", "07-05-2025", "00417", 246818, 246818, "Challan mismatch"]):
        t.append(row)
    out = io.BytesIO()
    book.save(out)
    url = f"{URL}/returns/{ret.pk}/defaults"
    read = ok(api.post(url, {"file": upload("report.xlsx", out.getvalue())}, format="multipart"))
    assert [(x["kind"], D(x["amount"]), x["challan"]) for x in read["lines"]] == [("SHORT_PAYMENT", D(246818), wrong.pk), ("PAY_SHORT", D(25914), None)] and D(read["net"]) == D(272730)
    assert not TdsDefault.objects.exists()
    import json
    ok(api.post(url, {"file": upload("report.xlsx", out.getvalue()), "save": "1", "lines": json.dumps(read["lines"]), "net": str(read["net"])}, format="multipart"), 201)
    got = ok(api.get(url))
    first = got["rows"][0]
    assert got["pay_as"]["value"] == "400" and "regular assessment" in got["pay_as"]["label"]
    assert D(got["net"]) == D(272730) and not got["differs"] and first["challan"]["id"] == wrong.pk
    assert "360743" in first["text"] and "0240825" in first["text"] and first["actions"][0]["value"] == "CHALLAN"
    assert fresh(ret).status == "DEFAULTS"
    ok(api.patch(f"{URL}/defaults/{first['id']}", {"note": "Corrected"}, format="json"))
    assert D(ok(api.get(url))["net"]) == D(25910)


# ---------------------------------------------------------------- 9.1 the five steps

def test_9_1_from_the_checked_file_to_the_receipt(api, boss, quarter1, preparer, reviewer):  # noqa: F811
    ret = quarter1
    assert steps(api, ret) == {"FILE": False, "REVIEWED": False, "UPLOADED": False, "VERIFIED": False, "RECEIPT": False}
    refused(api.post(f"{URL}/returns/{ret.pk}/filing", {"do": "ask"}, format="json"), "not made yet", code=409)
    good_file(ret)
    got = screen(api, ret)
    assert got["steps"][0]["done"] and {v["label"]: v["value"] for v in got["values"]} | {} and [v["value"] for v in got["values"]][2:6] == ["140", "2026-27", "Q1", "Regular"]
    refused(boss.get(f"{URL}/returns/{ret.pk}/package"), "approved", code=409)
    let_stand(api, ret)
    do(api, ret, "ask", note="Please look at the new contractor")
    refused(api.post(f"{URL}/returns/{ret.pk}/filing", {"do": "approve"}, format="json"), code=403)  # a preparer has no right to
    do(boss, ret, "approve")
    assert fresh(ret).status == "READY" and steps(api, ret)["REVIEWED"]
    refused(api.post(f"{URL}/returns/{ret.pk}/filing", {"do": "uploaded"}, format="json"), "right", code=403)
    r = boss.get(f"{URL}/returns/{ret.pk}/package")
    assert r.status_code == 200 and [n.rsplit(".", 1)[1] for n in zipfile.ZipFile(io.BytesIO(r.content)).namelist()] == ["fvu"] and "12345" not in r["Content-Disposition"].split("filename")[0]
    row = ret.deductions.first()
    refused(api.post(f"{URL}/returns/{ret.pk}/deductions", {"rows": [{"id": row.pk, "amount": "1"}]}, format="json"), code=409)
    refused(boss.post(f"{URL}/returns/{ret.pk}/filing", {"do": "verified", "how": "DSC"}, format="json"), "First the file is uploaded", code=409)
    do(boss, ret, "uploaded")
    refused(boss.post(f"{URL}/returns/{ret.pk}/filing", {"do": "verified"}, format="json"), "DSC, Aadhaar OTP or EVC")
    do(boss, ret, "verified", how="DSC")
    refused(api.post(f"{URL}/returns/{ret.pk}/filing", {"do": "take_back"}, format="json"), "submitted", code=409)

    url = f"{URL}/returns/{ret.pk}/receipt"
    read = ok(boss.post(url, {"file": upload("ack.pdf", receipt_pdf())}, format="multipart"))
    assert read["found"] == {"token_no": TOKENS[0], "ack_no": "ACK2026071234", "filed_on": "2026-07-20"} and read["why"] == ""
    refused(boss.post(url, {"file": upload("ack.pdf", receipt_pdf(tan="BLRX99999A")), "save": "1", "token_no": TOKENS[0], "filed_on": "2026-07-20"}, format="multipart"), "another TAN")
    refused(boss.post(url, {"file": upload("ack.pdf", receipt_pdf(quarter=2)), "save": "1", "token_no": TOKENS[0], "filed_on": "2026-07-20"}, format="multipart"), "quarter 2, not 1", code=409)
    refused(boss.post(url, {"file": upload("ack.pdf", receipt_pdf()), "save": "1", "token_no": "123", "filed_on": "2026-07-20"}, format="multipart"), "15 digits")
    refused(boss.post(url, {"file": upload("ack.pdf", receipt_pdf()), "save": "1", "token_no": TOKENS[0], "filed_on": "2026-07-21"}, format="multipart"), "not come yet")
    ok(boss.post(url, {"file": upload("ack.pdf", receipt_pdf()), "save": "1", "token_no": TOKENS[0], "ack_no": "ACK2026071234", "filed_on": "2026-07-20"}, format="multipart"), 201)
    now = fresh(ret)
    assert (now.status, now.locked, now.token_no, str(now.filed_on)) == ("FILED", True, TOKENS[0], "2026-07-20") and now.as_filed["rows"] and all(steps(api, ret).values())
    assert [e.status for e in now.events.order_by("id")] == ["REVIEW", "READY", "FILED"]


def test_9_1_nobody_approves_their_own_return(boss, quarter1):
    good_file(quarter1)
    do(boss, quarter1, "ask")
    refused(boss.post(f"{URL}/returns/{quarter1.pk}/filing", {"do": "approve"}, format="json"), "cannot approve their own", code=403)


def test_9_1_an_approval_is_for_one_file(api, boss, quarter1):  # noqa: F811
    good_file(quarter1)
    let_stand(api, quarter1)
    do(api, quarter1, "ask")
    do(boss, quarter1, "approve")
    who = quarter1.deductions.first().deductee
    ok(api.patch(f"{URL}/payees/{who.pk}", {"name": "Ravi Contractors"}, format="json"))  # a payee has a life outside the return
    got = screen(api, quarter1)
    assert got["changed"] and not got["steps"][0]["done"]
    refused(boss.get(f"{URL}/returns/{quarter1.pk}/package"), "not what was approved", code=409)
    refused(boss.post(f"{URL}/returns/{quarter1.pk}/filing", {"do": "uploaded"}, format="json"), "not what was approved", code=409)
    refused(boss.post(f"{URL}/returns/{quarter1.pk}/filing", {"do": "send_back"}, format="json"), "Say what")
    do(boss, quarter1, "send_back", note="The name of the contractor")
    assert fresh(quarter1).status == "DRAFT" and not steps(api, quarter1)["REVIEWED"]


def test_9_1_a_return_that_was_filed_before_without_this_software(boss, quarter1):
    got = ok(boss.post(f"{URL}/returns/{quarter1.pk}/receipt", {"save": "1", "elsewhere": "1", "token_no": TOKENS[0], "filed_on": "2026-07-18"}, format="multipart"), 201)
    assert got["status"] == "FILED" and fresh(quarter1).locked


# ---------------------------------------------------------------- 9.2 the status

def _list(*rows):
    from openpyxl import Workbook
    book = Workbook()
    for r in (["TAN", "Name", "Form Type", "Quarter", "Status", "Statement Type", "Date of Filing", "Status Date", "Remarks"], *rows):
        book.active.append(r)
    out = io.BytesIO()
    book.save(out)
    return upload("status.xlsx", out.getvalue())


def test_9_2_the_list_of_traces_updates_many_and_says_what_it_could_not(api, filed):  # noqa: F811
    day_is(2026, 7, 25)
    rows = (["BLRD12345E", "Office", "140", "Q1", "Processed with Default", "Regular", "20-07-2026", "24-07-2026", ""], ["BLRD12345E", "Office", "140", "Q2", "Processed without Default", "Regular", "20-07-2026", "24-07-2026", ""],
            ["CHNA00000B", "Somebody else", "140", "Q1", "Rejected", "Regular", "20-07-2026", "24-07-2026", "T-FV-1000"])
    read = ok(api.post(f"{URL}/status", {"file": _list(*rows), "fy": "2026-27"}, format="multipart"))
    assert [x["action"] for x in read["lines"]] == ["change", "none", "none"] and fresh(filed).status == "FILED"
    assert "BLRD12345E" not in str(read) and all(x["why"] for x in read["lines"][1:])
    ok(api.post(f"{URL}/status", {"file": _list(*rows), "fy": "2026-27", "save": "1"}, format="multipart"), 201)
    got = screen(api, filed)
    assert got["facts"] == {"accepted": True, "processed": True, "defaults": True} and got["status_label"] == "Processed, with defaults"
    again = ok(api.post(f"{URL}/status", {"file": _list(rows[0]), "fy": "2026-27"}, format="multipart"))
    assert again["count"] == {"change": 0, "same": 1, "none": 0}
    over = ok(api.get(f"{URL}/status?fy=2026-27"))
    assert (over["total"], over["rows"][0]["status"]) == (1, fresh(filed).status) and TdsStatusEvent.objects.filter(ret=filed).count() == 4
    r = api.get(f"{URL}/status?as=xlsx")
    assert r.status_code == 200 and r.content[:2] == b"PK"


def test_9_2_two_days_after_filing_it_is_time_to_look(api, filed):  # noqa: F811
    assert not screen(api, filed)["look_now"]
    day_is(2026, 7, 22)
    assert screen(api, filed)["look_now"] and ok(api.get(f"{URL}/status?status=LOOK"))["total"] == 1


def test_9_2_a_rejected_return_is_filed_again(api, boss, filed, preparer, reviewer):  # noqa: F811
    url = f"{URL}/returns/{filed.pk}"
    refused(api.post(f"{url}/again"), "Only a rejected return", code=409)
    refused(api.post(f"{url}/status", {"status": "REJECTED"}, format="json"), "reason for the rejection")
    ok(api.post(f"{url}/status", {"status": "REJECTED", "note": "Hash mismatch"}, format="json"))
    refused(api.post(f"{url}/correction", {"file": upload("a.tds", conso(filed))}, format="multipart"), "File it again", code=409)
    new = fresh(ok(api.post(f"{url}/again"), 201)["id"])
    assert (new.kind, new.number, new.locked, new.deductions.count()) == ("REGULAR", 1, False, 4) and fresh(filed).locked
    assert file_it(preparer, reviewer, new, TOKENS[1]).status == "FILED"


# ---------------------------------------------------------------- 9.3 requests and the proof

def test_9_3_a_request_its_number_and_the_day_to_look(api, filed):  # noqa: F811
    url = f"{URL}/returns/{filed.pk}/requests"
    p = ok(api.post(url, {"source": screen(api, filed)["can_ask_for"][0]["value"], "reference": "1234567"}, format="json"), 201)
    assert (p["status"], p["look_on"], p["look_now"]) == ("waiting", "2026-07-21", False)
    refused(api.post(url, {"source": p["source"]}, format="json"), "asked for already", code=409)
    day_is(2026, 7, 21)
    assert screen(api, filed)["requests"][0]["look_now"]
    ok(api.patch(f"{URL}/requests/{p['id']}", {"status": "ready"}, format="json"))
    refused(api.patch(f"{URL}/requests/{p['id']}", {"status": "nonsense"}, format="json"), code=409)


def test_9_3_the_proof_has_one_challan_and_up_to_three_pans(api, filed):  # noqa: F811
    got = screen(api, filed, "proof")
    assert got["token_no"] == TOKENS[0] and len(got["challan"]["pairs"]) == 3 and "ABCPR1234K" not in str(got)
    seen = AuditLog.objects.filter(action="revealed").count()
    whole = ok(api.get(f"{URL}/returns/{filed.pk}/proof?full=1"))
    assert {(p["pan"], D(p["amount"])) for p in whole["challan"]["pairs"]} == {("ABCPR1234K", D(2000)), ("ABCPA5678L", D(10000)), ("AABCB1234K", D(10000))}
    assert AuditLog.objects.filter(action="revealed").count() == seen + 1


# ---------------------------------------------------------------- 9.4 the correction

def test_9_4_only_from_the_consolidated_file_of_this_quarter(api, filed, quarter1):  # noqa: F811
    url = f"{URL}/returns/{filed.pk}/correction"
    refused(api.post(url, {"file": upload("x.pdf", b"%PDF-1.4 x")}, format="multipart"))
    refused(api.post(url, {"file": upload("x.fvu", conso(filed))}, format="multipart"), "consolidated file")

    def other_quarter(rows, names):
        rows[1][names["BH"].index("period")] = "Q2"
    refused(api.post(url, {"file": upload("x.tds", conso(filed, other_quarter))}, format="multipart"), "Q2")

    def other_token(rows, names):
        rows[1][names["BH"].index("token")] = TOKENS[2]
    refused(api.post(url, {"file": upload("x.tds", conso(filed, other_token))}, format="multipart"), TOKENS[2], code=409)
    assert not TdsReturn.objects.filter(kind="CORRECTION").exists() and not TdsBase.objects.exists() and not fresh(filed).superseded
    assert start(api, filed, conso(filed, other_token), go_on="1").kind == "CORRECTION"
    refused(api.post(url, {"file": upload("x.tds", conso(filed))}, format="multipart"), "later return", code=409)


def test_9_4_c1_the_deductor(api, filed):  # noqa: F811
    new = start(api, filed)
    ok(api.put(f"{URL}/returns/{new.pk}/deductor", {"data": {"p_mobile": "9800000009"}}, format="json"))
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C1"] and made.problems == [] and len(kinds["C1"]) == 1
    assert kinds["C1"][0][1]["p_mobile"] == "9800000009" and kinds["C1"][0][1]["name"] == "OFFICE OF THE DEMO CONTROLLER"


def test_9_4_c2_a_challan_alone(api, filed):  # noqa: F811
    new = start(api, filed)
    c = TdsChallan.objects.get(tax=22000)
    ok(api.patch(f"{URL}/returns/{new.pk}/challans/{c.pk}", {"bsr": "1000224"}, format="json"))
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C2"] and made.problems == []
    (_, head), (_, cd) = kinds["C2"]
    assert (cd["number"], cd["updation"], cd["last_bsr"], cd["bsr"], cd["last_date"], cd["date"]) == ("1", "", "1000206", "1000224", "30042026", "30042026")


def test_9_4_c3_a_payment_changed_added_and_set_to_nil(api, filed):  # noqa: F811
    new = start(api, filed)
    ravi, asha, build = (new.deductions.get(code=c, paid_on__month=4) for c in ("1023", "1027", "1024"))
    patch_row(api, new, asha, amount="90000", rate="10", tax="")
    ok(api.post(f"{URL}/returns/{new.pk}/deductions/delete", {"rows": [build.pk], "ids": [build.pk]}, format="json"))
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C3"], made.changes.items
    (_, head), (_, cd), *rows = kinds["C3"]
    assert (cd["number"], cd["updation"], cd["rows"], cd["bsr"]) == ("1", "0", "2", "1000206")
    changed, nil = (v for k, v in rows)
    assert (changed["number"], changed["mode"], changed["amount"], changed["last_deducted"], changed["pan"]) == (changed["number"], "U", "90000.00", "10000.00", "ABCPA5678L")
    assert (nil["mode"], nil["amount"], nil["total"], nil["deducted_on"], nil["last_deducted"]) == ("U", "0.00", "0.00", "", "10000.00")
    got = screen(api, new, "changes")
    assert sorted((x["did"], tuple(x["types"])) for x in got["items"]) == [("changed", ("C3",)), ("removed", ("C3",))]


def test_9_4_c9_a_new_challan_with_its_payment(api, filed):  # noqa: F811
    new = start(api, filed)
    c = _paid(new.tan, "31-05-2026", 2, {"1027": 3000})
    pay(new, payee(new.tan.client, "Meera Consultant", "ABCPM4321K"), "1027", "30000", "10-05-2026", c, typed="TAX", tax=D(3000), rate=10)
    kinds, made = of_types(new)
    assert list(kinds) == ["FH", "C9"], made.changes.items
    (_, head), (_, cd), (_, dd) = kinds["C9"]
    assert (cd["number"], cd["total"], dd["number"], dd["challan"], dd["mode"], dd["pan"]) == ("3", "3000.00", "1", "3", "O", "ABCPM4321K")


def test_9_4_what_the_department_has_goes_before_what_is_here(api, filed):  # noqa: F811
    def otherwise(rows, names):
        dd = next(r for r in rows if r[1] == "DD" and r[names["DD"].index("pan")] == "AABCB1234K")
        dd[names["DD"].index("amount")] = "450000.00"
    new = start(api, filed, conso(filed, otherwise))
    assert new.deductions.get(code="1024").amount == D(450000) and filed.deductions.get(code="1024").amount == D(500000)
    got = screen(api, new, "changes")
    assert got["items"] == [] and any("not here as the department has it" in x for x in got["said"])


def test_9_4_a_change_is_taken_back_and_a_correction_discarded(api, filed):  # noqa: F811
    new = start(api, filed)
    c, row = TdsChallan.objects.get(tax=22000), new.deductions.get(code="1023")
    ok(api.patch(f"{URL}/returns/{new.pk}/challans/{c.pk}", {"bsr": "1000224"}, format="json"))
    patch_row(api, new, row, amount="190000")
    url = f"{URL}/returns/{new.pk}/changes"
    for x in ok(api.get(url))["items"]:
        ok(api.post(url, {"kind": x["kind"], "key": x["key"]}, format="json"))
    assert ok(api.get(url))["items"] == []
    ok(api.patch(f"{URL}/returns/{new.pk}/challans/{c.pk}", {"bsr": "1000224"}, format="json"))
    got = ok(api.delete(f"{URL}/returns/{new.pk}/correction"))
    c.refresh_from_db()
    old = fresh(filed)
    assert got["id"] == filed.pk and c.bsr == "1000206" and old.locked and not old.superseded and not TdsReturn.objects.filter(pk=new.pk).exists()
    assert start(api, filed).number == 1


def test_9_4_filed_the_correction_counts_and_its_changes_stay_as_they_were(api, filed, preparer, reviewer):  # noqa: F811
    new = start(api, filed)
    ravi = new.deductions.get(code="1023").deductee
    ok(api.patch(f"{URL}/payees/{ravi.pk}", {"pan": "ABCPR9999K"}, format="json"))
    findings = screen(api, new, "findings")
    assert findings["count"]["errors"] == 0, findings["findings"]
    new = file_it(preparer, reviewer, new, TOKENS[1])
    assert (new.status, fresh(filed).status) == ("FILED", "CORRECTED") and returns.latest(new.tan, "RESIDENT", "2026-27", 1).pk == new.pk
    ok(api.patch(f"{URL}/payees/{ravi.pk}", {"name": "Ravi and Sons"}, format="json"))
    got = screen(api, new, "changes")
    assert [f["name"] for x in got["items"] for f in x["fields"]] == ["pan"]
    paper = ok(api.get(f"{URL}/returns/{new.pk}/paper/changes"))
    assert "ABCPR9999K" not in str(paper) and "What changed" in paper["title"]
    second = start(api, new, conso(new))
    assert second.number == 2
    ok(api.put(f"{URL}/returns/{second.pk}/deductor", {"data": {"p_mobile": "9800000009"}}, format="json"))
    kinds, _ = of_types(second)
    assert (kinds["C1"][0][1]["original_token"], kinds["C1"][0][1]["previous_token"]) == (TOKENS[0], TOKENS[1])


def test_9_4_the_time_limit(api, filed):  # noqa: F811
    assert screen(api, filed)["limit"]["until"] == "2029-03-31"
    day_is(2029, 4, 1)
    refused(api.post(f"{URL}/returns/{filed.pk}/correction", {"file": upload("x.tds", conso(filed))}, format="multipart"), "31-03-2029", code=409)


def test_9_4_a_correction_without_a_consolidated_file_says_so(api, office):  # noqa: F811
    old = ret_of(office)
    new = ret_of(office, kind="CORRECTION", number=1, previous=old)
    assert "consolidated file" in str(screen(api, new, "findings")) and "consolidated file" in str(screen(api, new, "file")) and screen(api, new)["steps"][0]["done"] is False


# ---------------------------------------------------------------- whose it is

def test_another_firm_finds_nothing(filed, api, db):  # noqa: F811
    from apps.core.models import Firm, User
    stranger = client_of(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Another firm"), role="partner"))
    for what in ("filing", "proof", "defaults", "changes", "package"):
        assert stranger.get(f"{URL}/returns/{filed.pk}/{what}").status_code == 404
    for what in ("filing", "receipt", "status", "again", "requests", "correction", "defaults", "changes"):
        assert stranger.post(f"{URL}/returns/{filed.pk}/{what}", {"do": "ask"}, format="json").status_code == 404, what
    assert ok(stranger.get(f"{URL}/status"))["total"] == 0
    p = ok(api.post(f"{URL}/returns/{filed.pk}/requests", {"source": screen(api, filed)["can_ask_for"][0]["value"]}, format="json"), 201)
    assert stranger.patch(f"{URL}/requests/{p['id']}", {"status": "done"}, format="json").status_code == 404
