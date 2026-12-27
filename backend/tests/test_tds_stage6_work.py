"""TDS stage 6T, over the API: the payment sheet (8.1), the draft and the client's yes (8.2), making the return file and the results of the checking utility (8.3 to 8.6), nil (8.7). Every PAN and TAN is made up."""
import io
import zipfile
from xml.etree import ElementTree

import pytest
from openpyxl import load_workbook
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.tds.making import fvu, service
from apps.tds.models import SALARY, TdsApproval, TdsChallan, TdsMake, TdsPayment, TdsReturn, TdsRight
from conftest import day_is
from tests.tdskit import D, challan_of, company, day, pay, payee, ret_of, tan_of
from tests.test_tds_stage2 import ok, refused, rows_of
from tests.test_tds_stage6 import _fvu, api, by_book, office, tan  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db
URL = "/api/tds"


@pytest.fixture
def april(tan):  # noqa: F811
    """Three payments of April 2026: a contractor and a consultant who are persons, and a contractor that is a company."""
    ret, ravi = ret_of(tan), payee(tan.client)
    rows = [pay(ret, ravi, "1023", "585970", "10-04-2026"), pay(ret, payee(tan.client, "Asha Consultant", "ABCPA5678L"), "1027", "100000", "15-04-2026"),
            pay(ret, payee(tan.client, "Demo Builders Limited", "AABCB1234K"), "1024", "485750", "20-04-2026")]
    return ret, rows


def sheet(api, tan, month="2026-04"):  # noqa: F811
    return ok(api.get(f"{URL}/tans/{tan.id}/payments?month={month}"))


def lines(group):
    return {x["code"]: (D(x["tax"]), D(x["interest"])) for x in group["lines"]}


# ---------------------------------------------------------------- 8.1 the payment sheet

def test_8_1_a_month_by_code_and_by_company(api, tan, april):  # noqa: F811
    day_is(2026, 5, 5)
    got = sheet(api, tan)
    company_, others = sorted(got["groups"], key=lambda g: g["major_head"])
    assert (company_["major_head"], lines(company_)) == ("0020", {"1024": (D(9715), D(0))})
    assert (others["major_head"], lines(others)) == ("0021", {"1023": (D(5860), D(0)), "1027": (D(10000), D(0))})
    assert (others["due"], others["days_left"], D(others["total"]), D(got["total"])) == ("2026-05-07", 2, D(15860), D(25575))
    assert got["portal"]["url"].startswith("https://eportal.incometax.gov.in/") and got["words"]["challan"]
    assert next(m for m in got["months"] if m["value"] == "2026-04")["open"] == "25575.00"


def test_8_1_interest_is_added_when_it_is_late(api, tan, april):  # noqa: F811
    day_is(2026, 5, 20)  # April and May are touched: two months at 1.5% on 5,800, on 10,000 and on 9,700
    got = {g["major_head"]: lines(g) for g in sheet(api, tan)["groups"]}
    assert got == {"0020": {"1024": (D(9715), D(291))}, "0021": {"1023": (D(5860), D(174)), "1027": (D(10000), D(300))}}


def test_8_1_from_generated_to_paid(api, tan, april):  # noqa: F811
    ret, rows = april
    day_is(2026, 5, 20)
    key = next(g["key"] for g in sheet(api, tan)["groups"] if g["major_head"] == "0021")
    p = ok(api.post(f"{URL}/tans/{tan.id}/payments", {"month": "2026-04", "key": key, "crn": "26052000012345"}, format="json"), 201)
    assert (p["state"], p["valid_until"], D(p["total"])) == ("GENERATED", "2026-06-04", D(16334))
    refused(api.post(f"{URL}/tans/{tan.id}/payments", {"month": "2026-04", "key": key}, format="json"), "changed", code=409)
    got = sheet(api, tan)
    assert [g["major_head"] for g in got["groups"]] == ["0020"] and [x["state"] for x in got["made"]] == ["GENERATED"]  # not due twice

    refused(api.post(f"{URL}/payments/{p['id']}", {"date": "2026-05-19", "bsr": "0510308", "serial_no": "12"}, format="json"), "belongs to another challan")
    refused(api.post(f"{URL}/payments/{p['id']}", {"date": "2026-05-20"}, format="json"), "BSR code")
    done = ok(api.post(f"{URL}/payments/{p['id']}", {"date": "2026-05-20", "bsr": "0510308", "serial_no": "00012"}, format="json"))
    c = TdsChallan.objects.get(pk=done["challan"])
    assert (c.tax, c.interest, c.total, c.major_head, c.minor_head, done["notes"]) == (D(15860), D(474), D(16334), "0021", "200", [])
    assert {x.code: x.tax for x in c.codes.all()} == {"1023": D(5860), "1027": D(10000)}
    assert [r.challan_id for r in ret.deductions.order_by("id")] == [c.pk, c.pk, None]
    allocation = c.allocations.get()
    assert (allocation.quarter, allocation.interest) == (1, D(474))
    got = sheet(api, tan)
    assert [(x["count"], D(x["here"])) for x in got["paid"]] == [(2, D(15860))] and [x["state"] for x in got["made"]] == ["PAID"] and D(got["total"]) == D(10006)
    refused(api.post(f"{URL}/payments/{p['id']}", {"date": "2026-05-20", "bsr": "0510308", "serial_no": "00013"}, format="json"), "already", code=409)
    refused(api.delete(f"{URL}/payments/{p['id']}"), "is paid", code=409)


def test_8_1_an_expired_challan_is_due_again(api, tan, april):  # noqa: F811
    day_is(2026, 5, 5)
    key = next(g["key"] for g in sheet(api, tan)["groups"] if g["major_head"] == "0020")
    p = ok(api.post(f"{URL}/tans/{tan.id}/payments", {"month": "2026-04", "key": key}, format="json"), 201)
    day_is(2026, 5, 20)
    assert [x["state"] for x in sheet(api, tan)["made"]] == ["GENERATED"]  # the last day
    day_is(2026, 5, 21)
    got = sheet(api, tan)
    assert [x["state"] for x in got["made"]] == ["EXPIRED"] and {g["major_head"] for g in got["groups"]} == {"0020", "0021"}
    ok(api.delete(f"{URL}/payments/{p['id']}"), 204)
    assert not TdsPayment.objects.exists()


def test_8_1_under_the_old_law_a_challan_has_one_section(api, tan):  # noqa: F811
    ret = ret_of(tan, fy="2025-26", quarter=4)
    pay(ret, payee(tan.client), "94C", "200000", "10-03-2026")
    pay(ret, payee(tan.client, "Asha Consultant", "ABCPA5678L"), "4JB", "100000", "12-03-2026")
    day_is(2026, 4, 10)
    got = sheet(api, tan, "2026-03")
    assert [(g["major_head"], len(g["lines"]), g["due"]) for g in got["groups"]] == [("0021", 1, "2026-04-30")] * 2 and got["fy"] == "2025-26"


def test_8_1_the_late_fee_stands_in_the_last_month_of_the_quarter(api, tan):  # noqa: F811
    ret = ret_of(tan)
    pay(ret, payee(tan.client), "1023", "200000", "10-04-2026", challan_of(tan, "2000"))
    pay(ret, payee(tan.client, "Asha Consultant", "ABCPA5678L"), "1027", "100000", "10-06-2026")
    day_is(2026, 8, 10)  # the return was due on 31 July: ten days at 200
    assert [D(g["fee"]) for g in sheet(api, tan, "2026-06")["groups"]] == [D(2000)]
    assert all(D(g["fee"]) == 0 for g in sheet(api, tan, "2026-04")["groups"])


# ---------------------------------------------------------------- 8.7 nil

def test_8_7_a_quarter_without_deductions(api, tan):  # noqa: F811
    ret = ret_of(tan)
    url = f"{URL}/returns/{ret.id}/nil"
    refused(api.post(url, {"reason": "SOMETHING"}, format="json"), "Pick a reason")
    assert ok(api.post(url, {"reason": "NOPAY", "note": "No work was given out"}, format="json")) == {"kind": "NIL", "nil_reason": "No payment of this kind was made in the quarter. No work was given out"}
    head = ok(api.get(f"{URL}/returns/{ret.id}"))
    assert head["nil"] and head["status_label"] == "Declared nil" and "No work was given out" in head["nil_reason"]
    found = ok(api.get(f"{URL}/returns/{ret.id}/findings"))
    assert found["ready"] and [x["code"] for x in found["findings"]] == ["nil"]
    refused(api.post(f"{URL}/returns/{ret.id}/deductions", {"rows": [{"deductee": payee(tan.client).id, "code": "1023", "amount": "200000", "paid_on": "2026-04-10"}]}, format="json"), "declared nil", code=409)
    refused(api.post(f"{URL}/returns/{ret.id}/file", {"earlier_filed": "N"}, format="json"), "declared nil", code=409)
    ok(api.delete(url))
    pay(TdsReturn.objects.get(pk=ret.pk), payee(tan.client, "Second", "ABCPS1234K"), "1023", "200000", "10-04-2026")
    refused(api.post(url, {"reason": "NOPAY"}, format="json"), "only when there are none", code=409)


# ---------------------------------------------------------------- 8.2 the draft

def test_8_2_the_draft_in_the_order_of_the_form(api, tan, april):  # noqa: F811
    ret, rows = april
    c = challan_of(tan, "20000", bsr="0510308", serial_no="00012")
    for code, tax in (("1023", "5860"), ("1027", "14140")):
        c.codes.create(code=code, tax=D(tax))
    for r in rows[:2]:
        r.challan = c
        r.save()
    got = ok(api.get(f"{URL}/returns/{ret.id}/paper/draft"))
    assert got["flag"].startswith("DRAFT") and got["title"] == "Draft: Form 140, Q1 2026-27"
    titles = [t["title"] for t in got["tables"]]
    assert [t[:2] for t in titles] == ["1.", "2.", "3.", "4.", "5.", "5."] and "0510308" in titles[4] and titles[5].endswith("payments without a challan")
    whole = str(got)
    assert "ABCPR1234K" not in whole and "BLRD12345E" not in whole and "Ravi Contractor" in whole
    full = str(ok(api.get(f"{URL}/returns/{ret.id}/paper/draft?full=1")))
    assert "ABCPR1234K" in full and "BLRD12345E" in full
    TdsRight.objects.filter(role=api.handler._force_user.role, right="PAN").update(allowed=False)
    refused(api.get(f"{URL}/returns/{ret.id}/paper/draft?full=1"), "no_right", code=403)
    word = api.get(f"{URL}/returns/{ret.id}/paper/draft?as=docx")
    assert word.status_code == 200 and word.content[:2] == b"PK"


def test_8_2_draft_stands_on_every_page_until_it_is_filed(api, tan, april):  # noqa: F811
    ret, _ = april
    url = f"{URL}/returns/{ret.id}/paper/draft"

    def files():
        with zipfile.ZipFile(io.BytesIO(api.get(f"{url}?as=docx").content)) as z:
            parts = {n: ElementTree.fromstring(z.read(n)) for n in z.namelist()}  # each is XML that can be read
        return parts, load_workbook(io.BytesIO(api.get(f"{url}?as=xlsx").content))
    parts, book = files()
    assert ok(api.get(url))["mark"] == "DRAFT" and "".join(parts["word/header1.xml"].itertext()) == "DRAFT"
    assert next(parts["word/document.xml"].iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}sectPr"))[0].tag.endswith("headerReference")
    assert all(s.oddHeader.center.text == "DRAFT" for s in book.worksheets)
    TdsReturn.objects.filter(pk=ret.pk).update(status="FILED", locked=True)
    parts, book = files()
    assert ok(api.get(url))["mark"] == "" and "word/header1.xml" not in parts and not any(s.oddHeader.center.text for s in book.worksheets)


def test_8_2_the_yes_of_the_client_holds_for_one_draft(api, tan, april):  # noqa: F811
    ret, rows = april
    url = f"{URL}/returns/{ret.id}/approvals"
    refused(api.post(url, {"way": "EMAIL"}, format="json"), "to whom")
    a = ok(api.post(url, {"way": "EMAIL", "sent_to": "accounts of Demo Works"}, format="json"), 201)
    assert ret.files.filter(kind="DRAFT").count() == 1
    refused(api.post(f"{URL}/approvals/{a['id']}", {"answer": "CHANGES", "answered_by": "Asha"}, format="json"), "what the client wants")
    ok(api.post(f"{URL}/approvals/{a['id']}", {"answer": "APPROVED", "answered_by": "Asha Demo", "file": SimpleUploadedFile("answer.eml", b"Approved")}, format="multipart"))
    got = ok(api.get(url))
    assert got["approved"] and got["rows"][0]["current"] and got["rows"][0]["evidence"]["name"] == "answer.eml"
    ret.answers = {**ret.answers, "earlier_filed": "Y", "earlier_token": "123456789012345"}  # the office's own question, answered when the file is made
    ret.save()
    assert ok(api.get(url))["approved"]
    refused(api.post(f"{URL}/approvals/{a['id']}", {"answer": "APPROVED", "answered_by": "Asha"}, format="json"), "already", code=409)
    rows[0].amount = D(600000)
    rows[0].save()
    got = ok(api.get(url))
    assert not got["approved"] and not got["rows"][0]["current"] and got["rows"][0]["answer"] == TdsApproval.YES


# ---------------------------------------------------------------- 8.3 to 8.6 the return file

@pytest.fixture
def ready(api, office):  # noqa: F811
    """A return of a government office, paid by book entry, with all its warnings answered."""
    ret = ret_of(office)
    c = by_book(office, "5860", "30-04-2026")
    c.codes.create(code="1023", tax=D("5860"))
    pay(ret, payee(office.client), "1023", "585970", "10-04-2026", c)
    let_stand(api, ret)
    return ret


def let_stand(api, ret):  # noqa: F811
    url = f"{URL}/returns/{ret.id}/findings"
    got = ok(api.get(url))
    assert got["count"]["errors"] == 0, got["findings"]
    keys = [x["key"] for x in got["findings"] if x["level"] == "warning" and not x["accepted"]]
    if keys:
        ok(api.post(url, {"keys": keys, "reason": "Looked at, it is right"}, format="json"))


def make(api, ret, **data):  # noqa: F811
    return api.post(f"{URL}/returns/{ret.id}/file", {"earlier_filed": "N", **data}, format="multipart" if any(hasattr(v, "read") for v in data.values()) else "json")


def test_8_5_what_the_window_asks(api, office, ready):  # noqa: F811
    got = ok(api.get(f"{URL}/returns/{ready.id}/file"))
    assert (got["cannot"], got["layout"], got["checker"], got["needs_csi"], got["answers"]) == ("", got["layout"], "1.2", False, {"earlier_filed": "", "earlier_token": "", "from": ""})
    assert {k: D(got["totals"][k]) for k in ("amount", "deducted", "deposited", "unused")} == {"amount": D(585970), "deducted": D(5860), "deposited": D(5860), "unused": D(0)} and got["totals"]["rows"] == 1
    refused(make(api, ready, earlier_filed=""), "Answer this", "questions")
    refused(make(api, ready, earlier_filed="Y", earlier_token="123"), "15 digits")
    later = ret_of(office, quarter=2)
    TdsReturn.objects.filter(pk=ready.pk).update(token_no="123456789012345")
    assert ok(api.get(f"{URL}/returns/{later.id}/file"))["answers"] == {"earlier_filed": "Y", "earlier_token": "123456789012345", "from": "Q1 2026-27"}


def test_8_5_what_has_to_be_settled_first(api, office):  # noqa: F811
    ret = ret_of(office)
    c = by_book(office, "9000", "30-04-2026")
    row = pay(ret, payee(office.client), "1023", "585970", "10-04-2026", c)
    refused(make(api, ret), "Put", "errors", code=409)  # the challan has no payment code
    c.codes.create(code="1023", tax=D("9000"))
    refused(make(api, ret), "open", "warnings", code=409)
    let_stand(api, ret)
    got = refused(make(api, ret), "More was deposited than was deducted", code=409)  # 8.6
    assert [D(x["balance"]) for x in got["open"]] == [D(3140)]
    made = ok(make(api, ret, go_on=True, with_interest=True, with_check=True), 201)
    assert [f["kind"] for f in made["files"]] == ["INPUT", "REPORT", "REPORT"] and row.ret_id == ret.id
    assert TdsReturn.objects.get(pk=ret.pk).layout_version == made["layout"]


def test_8_4_without_the_utility_it_goes_by_hand(api, ready, settings):  # noqa: F811
    settings.CAMITRA_FVU_DIR = ""
    got = ok(make(api, ready), 201)
    assert got["state"] == "BY_HAND" and "your computer" in got["said"] and got["files"][0]["name"] == "140_Q1_2026-27.txt"
    own = api.get(f"{URL}/files/{got['files'][0]['id']}").content.decode().splitlines()
    url = f"{URL}/makes/{got['id']}"
    refused(api.post(url, {"file": SimpleUploadedFile("notes.txt", b"x")}, format="multipart"), "None of these")
    numbered = lambda rows: "\r\n".join(["^".join((*rows[0].split("^")[:-1], "0001")), rows[1], "<SAMSTART>"]).encode()
    other = own[1].replace("^Q1^", "^Q2^")
    refused(api.post(url, {"file": SimpleUploadedFile("a.fvu", numbered([own[0], other]))}, format="multipart"), "another return")
    done = ok(api.post(url, {"file": [SimpleUploadedFile("a.fvu", numbered(own)), SimpleUploadedFile("a.html", b"<html>")]}, format="multipart"))
    assert done["state"] == "GOOD" and {f["kind"] for f in done["files"]} == {"INPUT", "FVU", "STATS"}
    assert TdsReturn.objects.get(pk=ready.pk).fvu_version == "1.2"
    # and one with errors
    bad = ok(make(api, ready), 201)
    done = ok(api.post(f"{URL}/makes/{bad['id']}", {"file": SimpleUploadedFile("a.err", b"4^NS1^Deductee PAN^1^1^NA^NA^T-FV-4266^Deductee PAN is invalid.\r\n")}, format="multipart"))
    assert done["state"] == "WRONG" and done["errors"][0]["screen"] == "deductions"


def test_8_4_an_error_of_the_utility_stands_on_the_list_until_the_return_changes(api, preparer, office, ready, settings):  # noqa: F811
    settings.CAMITRA_FVU_DIR = ""
    made = TdsMake.objects.get(pk=ok(make(api, ready), 201)["id"])
    service.finish(made, fvu.Outcome(fvu.WRONG, [("ERRORS", "RETURN.err", b"4^x")], [{"line": 4, "field": "Deductee PAN", "code": "T-FV-4266", "text": "Deductee PAN is invalid."}], "The checking utility found 1 error."))
    found = [x for x in ok(api.get(f"{URL}/returns/{ready.id}/findings"))["findings"] if x["level"] == "error"]
    assert [(x["code"], x["screen"], x["row"]) for x in found] == [("fvu", "deductions", ready.deductions.get().id)] and "T-FV-4266" in found[0]["text"]
    ok(make(api, ready), 201)  # it does not stand in the way of asking again
    row = ready.deductions.get()
    row.paid_on = day("11-04-2026")
    row.save()
    assert not [x for x in ok(api.get(f"{URL}/returns/{ready.id}/findings"))["findings"] if x["code"] == "fvu"]
    assert [m["current"] for m in ok(api.get(f"{URL}/returns/{ready.id}/file"))["makes"]] == [False, False]


def test_8_5_the_challan_file_of_the_bank(api, tan):  # noqa: F811
    """Challans of a bank: without its file the utility is not started; a file that is there already can be used again."""
    ret = ret_of(tan)
    assert not ok(api.get(f"{URL}/returns/{ret.id}/file"))["needs_csi"]
    challan_of(tan, "5860", bsr="0510308", serial_no="00012")
    assert ok(api.get(f"{URL}/returns/{ret.id}/file"))["needs_csi"]
    refused(api.post(f"{URL}/returns/{ret.id}/file", {"earlier_filed": "N"}, format="json"), "errors", code=409)
    made = service._csi(ret, {}, ("bank.csi", b"some challan data"))
    assert (made.kind, made.made_here) == ("CSI", False) and service._csi(ret, {"csi_file": str(made.pk)}, None) == made
    for name, raw in (("a.csi", b" "), ("a.csi", b"%PDF-1.7")):
        with pytest.raises(Exception, match="challan file"):
            service._csi(ret, {}, (name, raw))


def test_8_3_the_salaries_of_138_have_no_format_yet(api, tan):  # noqa: F811
    ret = ret_of(tan, SALARY, quarter=4)
    got = ok(api.get(f"{URL}/returns/{ret.id}/file"))
    assert not got["released"] and got["cannot"].startswith("Official layout not released yet: Form 138, quarter 4")
    refused(make(api, ret), "Official layout not released yet", "no_layout")
    assert ok(api.get(f"{URL}/returns/{ret_of(tan, SALARY, quarter=1).id}/file"))["released"]


def test_nobody_of_another_firm_gets_in(ready, reviewer):
    from apps.core.models import Firm, User
    other = APIClient()
    other.force_authenticate(User.objects.create_user("elsewhere", password="x", firm=Firm.objects.create(name="Another Firm"), role=reviewer.role))
    m = TdsMake.objects.create(ret=ready, fingerprint="x", layout_version="1", checker="1.2")
    for url in (f"returns/{ready.id}/file", f"returns/{ready.id}/approvals", f"returns/{ready.id}/paper/draft", f"tans/{ready.tan_id}/payments", f"makes/{m.id}"):
        assert other.get(f"{URL}/{url}").status_code == 404, url
    assert other.post(f"{URL}/returns/{ready.id}/nil", {"reason": "NOPAY"}, format="json").status_code == 404


@_fvu("1.2")
def test_8_8_from_the_window_to_a_checked_file(api, preparer, ready):  # noqa: F811
    got = ok(make(api, ready, with_interest=True), 201)
    assert got["state"] == "RUNNING"
    service.check(TdsMake.objects.get(pk=got["id"]), preparer)
    got = ok(api.get(f"{URL}/makes/{got['id']}"))
    assert got["state"] == "GOOD", got
    assert {f["kind"]: f["name"] for f in got["files"] if f["kind"] != "REPORT"} == {"INPUT": "140_Q1_2026-27.txt", "FVU": "140_Q1_2026-27.fvu", "CONTROL": "140_Q1_2026-27_control_totals.pdf", "STATS": "140_Q1_2026-27_statistics.html"}
    checked = next(f["id"] for f in got["files"] if f["kind"] == "FVU")
    assert fvu.belongs(api.get(f"{URL}/files/{checked}").content, api.get(f"{URL}/files/{got['files'][0]['id']}").content.decode())
    window = ok(api.get(f"{URL}/returns/{ready.id}/file"))
    assert window["makes"][0]["current"] and rows_of(api, ready)
    assert io.BytesIO(api.get(f"{URL}/files/{next(f['id'] for f in got['files'] if f['kind'] == 'CONTROL')}").content).read(4) == b"%PDF"
