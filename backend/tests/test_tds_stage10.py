"""Stage 10T: the TDS part of the tax audit report, the firm's dashboard, reminders, tasks, rights and reports. Every PAN and TAN is made up."""
import datetime as dt
import io
import re
import time

import pytest
from django.core import mail
from django.core.management import call_command
from django.db import transaction
from openpyxl import load_workbook

from apps.core.models import AuditLog, Client, Firm, User
from apps.filing.models import Alert
from apps.portal.models import PendingRequest
from apps.tds import law
from apps.tds import urls as tds_urls
from apps.tds.firm import reminders
from apps.tds.models import (RESIDENT, SALARY, Deductee, LowerCertificate, PanForm, PanFormRow, TanRegistration, TdsAudit, TdsCertificate, TdsChallan, TdsChallanAllocation, TdsDeduction, TdsDefault, TdsFile, TdsParam, TdsPayment,
                             TdsReturn, TdsRight, TdsTask, TdsTaskStep)
from conftest import day_is

from tests.tdskit import D, challan_of, company, day, pay, payee, ret_of, tan_of
from tests.test_tds_stage9 import api_of, ok, person, refused

pytestmark = pytest.mark.django_db
BOARD, TASKS, REMIND = "/api/tds/dashboard", "/api/tds/tasks", "/api/tds/reminders"


def as_filed(ret, on="20-07-2026", status="FILED", **more):
    """The return as if it was filed: what the filing page does is tested in stage 7."""
    TdsReturn.objects.filter(pk=ret.pk).update(status=status, locked=True, filed_on=day(on), **more)
    ret.refresh_from_db()
    return ret


@pytest.fixture
def api(preparer):
    day_is(2026, 7, 25)
    return api_of(preparer)


@pytest.fixture
def boss(reviewer):
    return api_of(reviewer)


@pytest.fixture
def works(firm, preparer):
    return tan_of(company(firm), in_charge=preparer)


@pytest.fixture
def quarter(works):
    """Q1 of 2026-27: two contractors and a professional. One challan is there, the tax of June has none."""
    ret, c = ret_of(works), works.client
    ravi, asha = payee(c), payee(c, "Asha Consultant", "ABCPA5678L")
    one = challan_of(works, "12000")
    pay(ret, ravi, "1023", "200000", "10-04-2026", one)
    pay(ret, asha, "1027", "100000", "15-04-2026", one)
    pay(ret, asha, "1027", "50000", "10-06-2026")
    return ret


def line(api, tan, **params):
    return next(r for r in ok(api.get(BOARD, params))["rows"] if r["id"] == tan.pk)


# ---------------------------------------------------------------- 12.2 the dashboard

def test_the_dashboard_shows_what_is_due(api, works, quarter):
    r = line(api, works)
    assert r["client_name"] == works.client.name and r["tan"].endswith("345E") and "BLRD1" not in r["tan"] and r["in_charge_name"] == str(works.in_charge)
    assert D(r["deposit"]["amount"]) == 5000 and r["deposit"]["day"] == "2026-07-07" and r["deposit"]["late"]
    assert r["statement"]["form"] == "140" and r["statement"]["day"] == "2026-07-31" and not r["statement"]["late"]
    assert [x["label"] for x in r["quarters"][0]] == ["Draft"]
    assert [(x["label"], x["late"]) for x in r["quarters"][1]] == [("Not begun", False)] and r["quarters"][2] == []  # July to September runs already
    assert r["challans"] == {"wrong": 0, "unchecked": 1} and r["pans"] == 0 and r["certificates"] is None and r["late"]


def test_a_quarter_that_is_expected_is_not_begun(api, works, quarter):
    as_filed(quarter)
    day_is(2026, 11, 3)
    r = line(api, works)
    assert [x["label"] for x in r["quarters"][1]] == ["Not begun"] and r["quarters"][1][0]["late"]  # 31 October is over
    assert not r["quarters"][2][0]["late"]
    assert r["statement"]["period"] == "Q2 2026-27" and not r["statement"]["begun"]
    assert r["quarters"][3] == []


def test_a_correction_does_not_make_a_quarter_late(api, works, quarter):
    as_filed(quarter)
    TdsReturn.objects.filter(pk=quarter.pk).update(superseded=True)
    ret_of(works, number=1, kind="CORRECTION", previous=quarter)
    day_is(2026, 8, 10)
    first = line(api, works)["quarters"][0]
    assert len(first) == 1 and first[0]["label"] == "Draft" and not first[0]["late"]


def test_pans_defaults_and_certificates_on_the_dashboard(api, works, quarter):
    Deductee.objects.filter(name="Asha Consultant").update(check_state="INVALID")
    TdsChallan.objects.update(check_state="NOT_FOUND")
    as_filed(quarter, status="DEFAULTS")
    TdsDefault.objects.create(ret=quarter, kind="SHORT_PAYMENT", amount=D("2468"))
    TdsDefault.objects.create(ret=quarter, kind="LATE_PAYMENT", amount=D("100"), settled="Paid")
    day_is(2026, 8, 20)
    r = line(api, works)
    assert r["pans"] == 1 and r["challans"]["wrong"] == 1 and D(r["defaults"]["amount"]) == 2468 and r["defaults"] == {**r["defaults"], "count": 1, "returns": 1}
    assert r["certificates"]["count"] == 2 and r["certificates"]["day"] == "2026-08-15" and r["certificates"]["late"]


def test_the_filters_of_the_dashboard(api, firm, works, quarter, reviewer):
    other = tan_of(company(firm, "AABCZ9999K", "Zeta Traders Private Limited"), "MUMZ12345E")
    everything = ok(api.get(BOARD))
    assert everything["total"] == 2 and [r["id"] for r in everything["rows"]] == [works.pk, other.pk]  # what is due first stands first
    assert [r["id"] for r in ok(api.get(BOARD, {"search": "zeta"}))["rows"]] == [other.pk]
    assert [r["id"] for r in ok(api.get(BOARD, {"search": "MUMZ12345E"}))["rows"]] == [other.pk]
    assert [r["id"] for r in ok(api.get(BOARD, {"who": "none"}))["rows"]] == [other.pk]
    assert [r["id"] for r in ok(api.get(BOARD, {"who": works.in_charge_id}))["rows"]] == [works.pk]
    for show, there in (("deposit", 1), ("return", 1), ("late", 1), ("challans", 1), ("pans", 0), ("defaults", 0), ("certificates", 0)):
        assert ok(api.get(BOARD, {"show": show}))["total"] == there, show


def test_the_dashboard_as_excel_and_pdf(api, works, quarter):
    got = api.get(BOARD, {"as": "xlsx"})
    sheet = load_workbook(io.BytesIO(got.content)).active
    text = " ".join(str(c.value) for row in sheet.iter_rows() for c in row if c.value is not None)
    assert "Demo Works Private Limited" in text and "Form 140, Q1 2026-27" in text and "BLRD12345E" not in text
    assert api.get(BOARD, {"as": "pdf"}).content[:5] == b"%PDF-"


@pytest.mark.parametrize("n", [2000])
def test_two_thousand_tans_load_fast(api, firm, preparer, django_assert_max_num_queries, n):
    """The number of queries does not grow with the TANs, and the page is there in a few seconds even on a slow computer."""
    clients = Client.objects.bulk_create([Client(firm=firm, name=f"Client {i:04}", pan=f"AAAC{chr(65 + i % 26)}{i:04}E", assessee_status="domestic_company", date_of_birth=dt.date(2010, 4, 1)) for i in range(n)])
    tans = TanRegistration.objects.bulk_create([TanRegistration(firm=firm, client=c, tan=f"BL{chr(65 + i // 1000)}D{i:05}E", deductor_type="K", in_charge=preparer) for i, c in enumerate(clients)])
    code = law.of_year("2026-27").code
    rets = TdsReturn.objects.bulk_create([TdsReturn(firm=firm, tan=t, purpose=RESIDENT, fy="2026-27", quarter=q, law=code, status="FILED" if q == 1 else "DRAFT", filed_on=dt.date(2026, 7, 20) if q == 1 else None) for t in tans for q in (1, 2)])
    who = Deductee.objects.bulk_create([Deductee(firm=firm, client=c, name="Payee", pan="ABCPR1234K", pan_state="GIVEN", kind="INDIVIDUAL") for c in clients])
    TdsDeduction.objects.bulk_create([TdsDeduction(ret=r, deductee=who[i // 2], code="1027", amount=100000, taxed_on=100000, paid_on=dt.date(2026, 5 if r.quarter == 1 else 8, 10), deducted_on=dt.date(2026, 5 if r.quarter == 1 else 8, 10), rate=10, tax=10000,
                                                   total=10000) for i, r in enumerate(rets)])
    TdsReturn.objects.filter(firm=firm, quarter=1).update(locked=True)
    day_is(2026, 9, 25)
    with django_assert_max_num_queries(40):
        began = time.perf_counter()
        got = ok(api.get(BOARD))
        took = time.perf_counter() - began
    assert got["total"] == n and len(got["rows"]) == 200 and got["sum"]["certificates"] == n
    assert took < 12, took
    print(f"dashboard of {n} TANs: {took:.2f} s")
    began = time.perf_counter()
    done = reminders.run(firm)
    print(f"reminders: {time.perf_counter() - began:.2f} s")
    assert done["new"] <= 6  # one message for each last day, not one for each TAN
    began = time.perf_counter()
    made = ok(api.post(TASKS, {"fy": "2026-27", "quarter": 2}, format="json"), 201)
    print(f"tasks: {time.perf_counter() - began:.2f} s")
    assert made["returns"] == n and TdsTask.objects.count() == made["made"] == 8 * n
    with django_assert_max_num_queries(30):
        began = time.perf_counter()
        assert ok(api.get(TASKS, {"who": "me"}))["total"]
        print(f"task list: {time.perf_counter() - began:.2f} s")


# ---------------------------------------------------------------- 12.3 reminders

def texts(firm, user=None):
    return [a.text for a in reminders.waiting(firm, user)]


def test_the_deposit_is_remembered_five_days_and_one_day_before(firm, preparer, works):
    ret = ret_of(works, quarter=3)
    pay(ret, payee(works.client), "1027", "100000", "10-11-2026")
    for d, there in ((1, False), (2, True), (5, True)):
        day_is(2026, 12, d)
        reminders.run(firm)
        assert any("to deposit" in t for t in texts(firm, preparer)) is there, d
    (five,) = [a for a in reminders.waiting(firm, preparer) if "to deposit" in a.text]
    assert "10,000" in five.text and "Nov 2026" in five.text and "07-12-2026" in five.text and works.client.name in five.text and five.act_by == day("07-12-2026")
    assert "BLRD12345E" not in five.text and "ABCPR1234K" not in five.text
    day_is(2026, 12, 6)
    reminders.run(firm)
    (one,) = [a for a in reminders.waiting(firm, preparer) if "to deposit" in a.text]
    assert one.pk != five.pk and Alert.objects.get(pk=five.pk).seen_at  # the later message takes the place of the earlier one
    assert reminders.run(firm)["new"] == 0
    TdsDeduction.objects.update(challan=challan_of(works, "10000", "06-12-2026", quarter=3))
    reminders.run(firm)
    assert not any("to deposit" in t for t in texts(firm, preparer))  # paid: it goes away by itself


def test_the_return_is_remembered_fifteen_seven_and_one_day_before(firm, preparer, works, quarter):
    seen = []
    for d in (15, 16, 23, 24, 29, 30):
        day_is(2026, 7, d)
        reminders.run(firm)
        found = [a.subject.rsplit(":", 1)[1] for a in reminders.waiting(firm, preparer) if "to file" in a.text]
        seen.append(found[0] if found else "")
    assert seen == ["", "15", "15", "7", "7", "1"]
    day_is(2026, 8, 3)
    reminders.run(firm)
    (late,) = [t for t in texts(firm, preparer) if "to file" in t]
    assert late.startswith("Late.") and "31-07-2026" in late


def test_the_days_of_the_reminders_are_data(firm, preparer, works, quarter):
    row = TdsParam.objects.get(firm=None, parameter="remind_before_statement", option="1")
    TdsParam.objects.create(firm=firm, parameter=row.parameter, option=row.option, valid_from=row.valid_from, value=D(20), unit=row.unit)
    day_is(2026, 7, 12)
    reminders.run(firm)
    assert any("to file" in t for t in texts(firm, preparer))


def test_certificates_and_requests_are_remembered(firm, preparer, works, quarter):
    as_filed(quarter)
    PendingRequest.objects.create(firm=firm, client=works.client, ay="2027-28", source="CERT", by_hand=True, tds_return=quarter,
                                  submitted_at=dt.datetime(2026, 8, 7, 12, tzinfo=dt.UTC))
    day_is(2026, 8, 8)
    reminders.run(firm)
    found = texts(firm, preparer)
    assert any("2 certificates to give" in t and "15-08-2026" in t for t in found), found
    assert any(t.startswith("TRACES:") for t in found)


def test_each_person_sees_their_own_reminders(api, boss, firm, preparer, reviewer, works, quarter):
    other = tan_of(company(firm, "AABCZ9999K", "Zeta Traders Private Limited"), "MUMZ12345E", in_charge=reviewer)
    pay(ret_of(other), payee(other.client, "Zed", "ABCPZ1234K"), "1027", "100000", "10-06-2026")
    mine, theirs = ok(api.get(REMIND)), ok(boss.get(REMIND))
    assert mine["rows"] and all("Zeta" not in r["text"] for r in mine["rows"]) and all("Demo Works" not in r["text"] for r in theirs["rows"])
    assert len(ok(boss.get(REMIND, {"all": 1}))["rows"]) == len(mine["rows"]) + len(theirs["rows"])
    refused(api.post(f"{REMIND}/{theirs['rows'][0]['id']}/seen"), "somebody else", code=403)
    ok(api.post(f"{REMIND}/{mine['rows'][0]['id']}/seen"), 204)
    assert len(ok(api.get(REMIND))["rows"]) == len(mine["rows"]) - 1
    assert len(ok(api.post(REMIND))["rows"]) == len(mine["rows"]) - 1  # what was seen does not come back


def test_reminders_do_not_show_among_the_alerts_of_the_income_tax_returns(api, firm, works, quarter):
    ok(api.get(REMIND))
    assert Alert.objects.filter(firm=firm).exists() and ok(api.get("/api/alerts")) == []
    refused_ = api.post(f"/api/alerts/{Alert.objects.first().pk}/seen")
    assert refused_.status_code == 404


def test_the_daily_run_mails_them(firm, preparer, works, quarter, settings, django_capture_on_commit_callbacks):
    settings.CAMITRA_ALERT_FROM = "office@example.com"
    User.objects.filter(pk=preparer.pk).update(email="prep@example.com")
    day_is(2026, 7, 30)
    with django_capture_on_commit_callbacks(execute=True):
        call_command("tds_reminders")
    assert mail.outbox and all(m.to == ["prep@example.com"] for m in mail.outbox)
    assert any("to file" in m.subject for m in mail.outbox)
    before = len(mail.outbox)
    call_command("poll_filings")
    assert len(mail.outbox) == before


def test_a_form_by_pan_is_remembered_too(firm, preparer):
    buyer = person(firm)
    form = PanForm.objects.create(firm=firm, client=buyer, purpose="PROPERTY", law=law.of_year("2026-27").code, fy="2026-27", day=day("10-06-2026"), month=day("01-06-2026"))
    PanFormRow.objects.create(form=form, deductee=payee(buyer), amount=6000000, tax=60000, total=60000, paid_on=day("10-06-2026"), deducted_on=day("10-06-2026"))
    day_is(2026, 7, 24)
    reminders.run(firm)
    (text,) = [t for t in texts(firm, preparer) if "141" in t]
    assert "30-07-2026" in text and buyer.name in text


# ---------------------------------------------------------------- 12.4 tasks

def make(api, reviewer=None, **more):
    return ok(api.post(TASKS, {"fy": "2026-27", "quarter": 1, **({"reviewer": reviewer.pk} if reviewer else {}), **more}, format="json"), 201)


def test_the_tasks_of_a_quarter_go_from_preparer_to_reviewer(api, preparer, reviewer, works, quarter):
    assert make(api, reviewer) == {"made": 8, "returns": 1, "nobody": 0, "same": 0}
    assert make(api, reviewer)["made"] == 0  # nothing twice
    rows = ok(api.get(TASKS, {"show": "all"}))["rows"]
    assert [r["by"] for r in rows] == ["PREPARER"] * 4 + ["REVIEWER"] * 2 + ["PREPARER"] * 2
    assert {r["who"] for r in rows if r["by"] == "REVIEWER"} == {reviewer.pk} and {r["who"] for r in rows if r["by"] == "PREPARER"} == {preparer.pk}
    assert [r["due"] for r in rows] == ["2026-07-10", "2026-07-17", "2026-07-19", "2026-07-21", "2026-07-24", "2026-07-28", "2026-08-10", "2026-08-13"]
    assert rows[0]["done"] and rows[0]["said"] == "Seen in the return" and not rows[1]["done"] and rows[1]["late"]  # one tax has no challan yet


def test_a_task_is_done_when_the_return_says_so(api, reviewer, works, quarter):
    make(api, reviewer)
    done = lambda: [r["fact"] for r in ok(api.get(TASKS, {"show": "done"}))["rows"]]  # noqa: E731
    assert done() == ["ENTERED"]
    TdsDeduction.objects.filter(challan=None).update(challan=challan_of(works, "5000", "07-07-2026"))
    TdsChallan.objects.update(check_state="MATCHED")
    Deductee.objects.update(check_state="VALID")
    assert done() == ["ENTERED", "DEPOSITED", "CHECKED"]
    as_filed(quarter)
    assert done() == ["ENTERED", "DEPOSITED", "CHECKED", "REVIEW", "READY", "FILED"]
    TdsReturn.objects.filter(pk=quarter.pk).update(status="PROCESSED")
    for p in Deductee.objects.all():
        TdsCertificate.objects.create(ret=quarter, deductee=p, form="131", state="SENT")
    assert len(done()) == 8


def test_tasks_are_ticked_given_away_and_closed(api, boss, preparer, reviewer, works, quarter):
    ok(boss.put("/api/tds/task-steps", {"steps": [{"name": "Call the client", "by": "PREPARER", "what": "STATEMENT", "days": 20, "fact": ""}, {"name": "Look at it", "by": "REVIEWER", "what": "STATEMENT", "days": 5, "fact": ""},
                                                   {"name": "File it", "by": "REVIEWER", "what": "STATEMENT", "days": 1, "fact": "FILED"}]}, format="json"))
    assert make(api, reviewer)["made"] == 3
    call, look, file = (r["id"] for r in ok(api.get(TASKS, {"show": "all"}))["rows"])
    patch = lambda person, **given: person.patch(TASKS, given, format="json")  # noqa: E731
    ok(patch(api, ids=[call], state="DONE"))
    refused(patch(api, ids=[look], state="DONE"), "step of the reviewer", code=403)
    refused(patch(boss, ids=[file], state="DONE"), "ticked by itself")
    refused(patch(boss, ids=[file], state="SKIPPED"), "Write why")
    ok(patch(boss, ids=[file], state="SKIPPED", note="The client files it"))
    refused(patch(boss, ids=[look], who=preparer.pk), "right to review")
    ok(patch(boss, ids=[look, file], due="2026-07-29"))
    rows = {r["id"]: r for r in ok(api.get(TASKS, {"show": "all"}))["rows"]}
    assert rows[call]["done"] and "prep" in rows[call]["said"] and rows[file]["note"] == "The client files it" and rows[look]["due"] == "2026-07-29"
    ok(patch(api, ids=[call], state="OPEN"))
    assert ok(api.get(TASKS, {"who": "me"}))["total"] == 1


def test_the_template_belongs_to_the_firm(api, boss, firm):
    assert not ok(api.get("/api/tds/task-steps"))["own"]
    refused(api.put("/api/tds/task-steps", {"steps": [{"name": "x", "by": "PREPARER", "what": "STATEMENT"}]}, format="json"), "does not have the right", code=403)
    refused(boss.put("/api/tds/task-steps", {"steps": []}, format="json"), "at least one")
    refused(boss.put("/api/tds/task-steps", {"steps": [{"name": "A", "by": "PREPARER", "what": "STATEMENT"}, {"name": "a", "by": "PREPARER", "what": "STATEMENT"}]}, format="json"), "in the list already")
    got = ok(boss.put("/api/tds/task-steps", {"steps": [{"name": "Only this", "by": "PREPARER", "what": "STATEMENT", "days": -3}]}, format="json"))
    assert got["own"] and [s["days"] for s in got["steps"]] == [-3]
    assert TdsTaskStep.objects.filter(firm=None).count() == 8
    assert len(ok(boss.put("/api/tds/task-steps", {"steps": None}, format="json"))["steps"]) == 8


def test_salary_has_no_certificate_step_before_the_last_quarter(api, reviewer, works):
    ok(api.post(TASKS, {"fy": "2026-27", "quarter": 1, "tan": works.pk, "purpose": SALARY}, format="json"), 201)
    assert not TdsTask.objects.filter(fact="CERTIFIED").exists() and TdsTask.objects.count() == 7
    refused(api.post(TASKS, {"fy": "2026-27", "quarter": 2}, format="json"), "begun or expected")


# ---------------------------------------------------------------- 12.6 reports

def paper(api, client, kind, **params):
    return ok(api.get(f"/api/tds/reports/{client.pk}/{kind}", {"fy": "2026-27", **params}))


def cells(table):
    return [r["cells"] for r in table["rows"]]


def test_deductions_by_deductee_section_and_month(api, works, quarter):
    c = works.client
    (t,) = paper(api, c, "deductee")["tables"]
    assert [(x[0], x[5], D(x[6]), D(x[7])) for x in cells(t)] == [("Asha Consultant", 2, 150000, 15000), ("Ravi Contractor", 1, 200000, 2000), ("Total", 3, 350000, 17000)]
    assert all("ABCPA5678L" not in str(x) for x in cells(t))
    (t,) = paper(api, c, "section")["tables"]
    assert [(x[1], x[3], D(x[6]), D(x[8])) for x in cells(t)][:2] == [("1023", 1, 2000, 0), ("1027", 1, 15000, 5000)]
    (t,) = paper(api, c, "month")["tables"]
    assert [(x[0], D(x[4]), D(x[6]), x[7]) for x in cells(t)][:2] == [("Apr 2026", 12000, 0, "2026-05-07"), ("Jun 2026", 5000, 5000, "2026-07-07")]
    assert paper(api, c, "deductee", quarter=2)["tables"][0]["rows"] == []


def test_challans_interest_short_and_pans(api, works, quarter):
    c = works.client
    (t,) = paper(api, c, "challans")["tables"]
    assert [(D(x[7]), D(x[12]), D(x[13]), x[14]) for x in cells(t)] == [(12000, 12000, 0, "Not checked")]
    interest = paper(api, c, "interest")["tables"]
    assert cells(interest[0])[0][2] == "Asha Consultant" and D(cells(interest[0])[0][9]) > 0
    assert cells(paper(api, c, "short")["tables"][0]) == []
    TdsDeduction.objects.filter(deductee__name="Ravi Contractor").update(tax=1500, total=1500, typed="TAX")
    (x,) = cells(paper(api, c, "short")["tables"][0])
    assert x[2] == "Ravi Contractor" and D(x[10]) == 500
    assert [x[0] for x in cells(paper(api, c, "pans")["tables"][0])] == ["Asha Consultant", "Ravi Contractor", "Total"]


def test_certificates_and_the_year_by_quarter(api, works, quarter):
    c = works.client
    assert cells(paper(api, c, "certificates")["tables"][0]) == []
    as_filed(quarter, token_no="123456789012345")
    assert [(x[0], x[6]) for x in cells(paper(api, c, "certificates")["tables"][0])][:2] == [("Asha Consultant", "Needed"), ("Ravi Contractor", "Needed")]
    day_is(2026, 10, 20)
    rows = cells(paper(api, c, "year")["tables"][0])
    assert [(x[2], D(x[5]), x[9], x[11], x[12]) for x in rows][:2] == [("Q1", 17000, "Filed", "2026-07-20", "123456789012345"), ("Q2", 0, "Not begun", None, "")]


@pytest.mark.parametrize("kind", ["year", "deductee", "section", "month", "challans", "interest", "short", "pans", "certificates"])
def test_every_report_is_an_excel_a_pdf_and_a_word_file(api, works, quarter, kind):
    as_filed(quarter)
    at = f"/api/tds/reports/{works.client.pk}/{kind}"
    assert load_workbook(io.BytesIO(api.get(at, {"fy": "2026-27", "as": "xlsx"}).content))
    assert api.get(at, {"fy": "2026-27", "as": "pdf"}).content[:5] == b"%PDF-"
    assert api.get(at, {"fy": "2026-27", "as": "docx"}).content[:2] == b"PK"


def test_the_whole_pan_only_with_the_right_and_a_line_in_the_log(api, firm, works, quarter):
    got = paper(api, works.client, "pans", full=1)
    assert "ABCPA5678L" in str(cells(got["tables"][0])) and AuditLog.objects.filter(model__iendswith="client", record_id=str(works.client.pk), action="revealed").count() == 1
    TdsRight.objects.create(firm=firm, role="preparer", right="PAN", allowed=False)
    refused(api.get(f"/api/tds/reports/{works.client.pk}/pans", {"fy": "2026-27", "full": 1}), "does not have the right", code=403)
    assert "ABCPA5678L" not in str(paper(api, works.client, "pans"))


def test_the_report_of_one_tan(api, works, quarter):
    branch = tan_of(works.client, "MUMD12345B", branch="Mumbai")
    pay(ret_of(branch), payee(works.client, "Bela Branch", "ABCPB1234K"), "1027", "100000", "10-04-2026")
    assert len(cells(paper(api, works.client, "deductee")["tables"][0])) == 4
    (t,) = paper(api, works.client, "deductee", tan=branch.pk)["tables"]
    assert [x[0] for x in cells(t)] == ["Bela Branch"]
    refused(api.get(f"/api/tds/reports/{works.client.pk}/year", {"fy": "2026-27", "tan": 999999}), "Pick a TAN")
    refused(api.get(f"/api/tds/reports/{works.client.pk}/year", {"fy": "1999-00"}), "Pick a year")
    refused(api.get(f"/api/tds/reports/{works.client.pk}/nothing", {"fy": "2026-27"}), "no such report", code=404)


# ---------------------------------------------------------------- 12.1 the TDS part of the tax audit report

@pytest.fixture
def old_year(works):
    """FY 2025-26, Q4: a normal deduction, one under a certificate, one that is short, a small one without tax. Filed in time."""
    c, ret = works.client, ret_of(works, fy="2025-26", quarter=4)
    ravi, asha, bela, chitra = payee(c), payee(c, "Asha Consultant", "ABCPA5678L"), payee(c, "Bela Builder", "ABCPB1234K"), payee(c, "Chitra Small", "ABCPC1234K")
    LowerCertificate.objects.create(firm=c.firm, tan=works, deductee=bela, number="AB12CD34EF", code="94C", rate=D("0.5"), limit=D(10000000), valid_from=day("01-04-2025"), valid_to=day("31-03-2026"))
    one = challan_of(works, "13500", "07-02-2026", fy="2025-26", quarter=4, section="94C")
    pay(ret, ravi, "94C", "200000", "10-01-2026", one)
    pay(ret, bela, "94C", "300000", "12-01-2026", one)
    pay(ret, chitra, "94C", "20000", "15-01-2026")
    pay(ret, asha, "4JB", "100000", "20-01-2026", one, tax=D(8000), rate=D(8), typed="TAX")
    TdsChallanAllocation.objects.create(challan=one, purpose=RESIDENT, fy="2025-26", quarter=4, interest=D(150), others=D(0))
    return as_filed(ret, "20-05-2026", token_no="123456789012345")


def at(works, step=""):
    return f"/api/tds/audit/{works.client.pk}/2025-26{'/' + step if step else ''}"


def test_the_audit_report_comes_from_the_filed_return(api, works, old_year):
    d = ok(api.get(at(works)))
    assert d["form"] == "3CD" and d["clauses"] == {"audit_deducted": "34(a)", "audit_returns": "34(b)", "audit_interest": "34(c)", "audit_not_deducted": "21(b)"} and not d["clause_open"]
    by = {x["code"]: x for x in d["lines"]}
    assert set(by) == {"94C", "4JB"}
    c, p = by["94C"], by["4JB"]
    assert (D(c["taxed"]), D(c["tax"]), D(c["low_taxed"]), D(c["low_tax"])) == (200000, 2000, 300000, 1500)  # the certificate stands under the lower rate
    assert (D(p["taxed"]), D(p["tax"]), D(p["low_taxed"]), D(p["low_tax"])) == (0, 0, 100000, 8000)
    assert c["total"] is None and c["liable"] is None and D(c["at_least"]["total"]) == 520000 and D(c["at_least"]["liable"]) == 500000
    (s,) = d["statements"]
    assert (s["form"], s["quarter"], s["due"], s["filed_on"], s["complete"]) == ("26Q", 4, "2026-05-31", "2026-05-20", True)
    (i,) = d["interest"]
    assert D(i["paid"]) == 150 and i["dates"] == ["2026-02-07"]
    assert [(x["name"], x["why"], D(x["tax"])) for x in d["without"]] == [("Asha Consultant", "Less tax deducted", 2000)]


def test_the_books_are_typed_and_the_report_is_confirmed(api, boss, works, old_year):
    refused(boss.post(at(works, "confirm")), "2 lines have no total payments")
    body = {"lines": [{"tan": works.pk, "purpose": RESIDENT, "code": "94C", "total": "6,00,000", "liable": "550000"}, {"tan": works.pk, "purpose": RESIDENT, "code": "4JB", "total": "100000", "liable": "120000"}], "note": "From the ledger"}
    d = ok(api.patch(at(works), body, format="json"))
    assert [x["what"] for x in d["differs"]].count("Liable by the books, and taxed in the filed returns") == 2 and any(x["what"] == "More is liable than was paid" for x in d["differs"])
    assert [(D(x["a"]), D(x["b"])) for x in d["differs"] if x["what"].startswith("Total payments")] == [(600000, 520000)]  # the rest is under the limit, or was left out
    refused(boss.post(at(works, "confirm")), "more is liable than was paid")
    ok(api.patch(at(works), {"lines": [{"tan": works.pk, "purpose": RESIDENT, "code": "4JB", "liable": "100000"}]}, format="json"))
    refused(api.post(at(works, "confirm")), "does not have the right", code=403)
    d = ok(boss.post(at(works, "confirm")))
    assert d["confirmed"]["by"] == "rev" and not d["changed"] and D(d["lines"][1]["total"]) + D(d["lines"][0]["total"]) == 700000
    refused(api.patch(at(works), {"note": "x"}, format="json"), "confirmed", code=409)
    TdsDefault.objects.create(ret=old_year, kind="SHORT_PAYMENT", amount=1)
    assert not ok(api.get(at(works)))["changed"]
    TdsReturn.objects.filter(pk=old_year.pk).update(filed_on=day("21-05-2026"))
    d = ok(api.get(at(works)))
    assert d["changed"] and d["statements"][0]["filed_on"] == "2026-05-20"  # the figures of the confirmation stay
    assert not ok(boss.post(at(works, "open")))["confirmed"]
    assert AuditLog.objects.filter(model__iendswith="tdsaudit", action__in=("confirmed", "opened again")).count() == 2


def test_a_nature_that_is_only_in_the_books(api, works, old_year):
    d = ok(api.patch(at(works), {"lines": [{"tan": works.pk, "purpose": RESIDENT, "code": "4IB", "total": "240000", "liable": "0"}]}, format="json"))
    rent = next(x for x in d["lines"] if x["code"] == "4IB")
    assert rent["only_books"] and D(rent["tax"]) == 0 and any(n["value"] == f"{RESIDENT}|4IB" for n in d["natures"])
    d = ok(api.patch(at(works), {"lines": [{"tan": works.pk, "purpose": RESIDENT, "code": "4IB", "remove": True}]}, format="json"))
    assert all(x["code"] != "4IB" for x in d["lines"])
    refused(api.patch(at(works), {"lines": [{"tan": works.pk, "purpose": RESIDENT, "code": "zz", "total": "1"}]}, format="json"), "Pick a TAN")
    refused(api.patch(at(works), {"lines": [{"tan": works.pk, "purpose": RESIDENT, "code": "94C", "total": "-1"}]}, format="json"), "zero or more")


def test_a_correction_that_is_not_filed_makes_the_return_incomplete(api, works, old_year):
    TdsReturn.objects.filter(pk=old_year.pk).update(superseded=True)
    new = ret_of(works, fy="2025-26", quarter=4, number=1, kind="CORRECTION", previous=old_year)
    pay(new, Deductee.objects.get(name="Ravi Contractor"), "94C", "250000", "10-01-2026")
    d = ok(api.get(at(works)))
    assert not d["statements"][0]["complete"] and "correction" in d["statements"][0]["why"] and next(D(x["taxed"]) for x in d["lines"] if x["code"] == "94C") == 200000
    assert any("in CA Mitra and in the filed returns" in x["what"] for x in d["differs"])
    assert any(x["why"] == "Deducted, not deposited" for x in d["without"])


def test_the_2025_act_has_its_own_form_and_the_firm_types_the_clauses(api, works, quarter):
    as_filed(quarter)
    where = f"/api/tds/audit/{works.client.pk}/2026-27"
    d = ok(api.get(where))
    assert d["form"] == "26" and len(d["clause_open"]) == 4 and d["clauses"]["audit_deducted"] == ""
    d = ok(api.patch(where, {"clauses": {"audit_deducted": "12(a)"}}, format="json"))
    assert d["clauses"]["audit_deducted"] == "12(a)"
    made = ok(api.get(where, {"as": ""}))
    assert made["form"] == "26"
    text = " ".join(str(c.value) for s in load_workbook(io.BytesIO(api.get(where, {"as": "xlsx"}).content)) for r in s.iter_rows() for c in r if c.value is not None)
    assert "Clause 12(a)" in text and "TDS part of Form 26" in text and "not confirmed yet" in text
    ok(api.patch(at(works), {"clauses": {"audit_deducted": "99"}}, format="json"))
    assert ok(api.get(at(works)))["clauses"]["audit_deducted"] == "34(a)"  # what the Act says is not typed over


def test_the_confirmed_report_prints_its_own_figures(api, boss, works, old_year):
    ok(api.patch(at(works), {"lines": [{"tan": works.pk, "purpose": RESIDENT, "code": c, "total": "600000", "liable": "500000"} for c in ("94C", "4JB")]}, format="json"))
    ok(boss.post(at(works, "confirm")))
    TdsReturn.objects.filter(pk=old_year.pk).update(filed_on=day("21-05-2026"))
    text = " ".join(str(c.value) for s in load_workbook(io.BytesIO(api.get(at(works), {"as": "xlsx"}).content)) for r in s.iter_rows() for c in r if c.value is not None)
    assert "Confirmed by rev" in text and "2026-05-20" in text and "2026-05-21" not in text
    assert api.get(at(works), {"as": "pdf"}).content[:5] == b"%PDF-"
    assert ok(api.get("/api/tds/audit", {"fy": "2025-26"}))["rows"][0]["state"] == "confirmed"


# ---------------------------------------------------------------- 12.5 rights, on every address

METHODS = ("get", "post", "patch", "put", "delete")


def ask(who, method, url):
    with transaction.atomic():  # some addresses end their own request, which a refusal must not carry into the test
        return getattr(who, method)(url, {}, format="json")


@pytest.fixture
def everything(firm, preparer, works, quarter):
    """One record of the first firm for every number that can stand in an address."""
    c, who = works.client, Deductee.objects.first()
    file = TdsFile.objects.create(firm=firm, tan=works, ret=quarter, kind="DRAFT", name="x.xlsx", content=b"x", size=1, sha256="0" * 64)
    form = PanForm.objects.create(firm=firm, client=c, purpose="PROPERTY", law=quarter.law, fy="2026-27", day=day("10-06-2026"), month=day("01-06-2026"))
    row = PanFormRow.objects.create(form=form, deductee=who, amount=1, paid_on=day("10-06-2026"))
    reminders.run(firm)
    return {"tan_id": works.pk, "ret_id": quarter.pk, "payee_id": who.pk, "challan_id": TdsChallan.objects.first().pk, "row_id": quarter.deductions.first().pk, "form_id": form.pk, "client_id": c.pk, "fy": "2026-27", "pan_row": row.pk,
            "file": file.pk, "alert": Alert.objects.first().pk, "default": TdsDefault.objects.create(ret=quarter, kind="SHORT_PAYMENT", amount=1).pk,
            "payment": TdsPayment.objects.create(firm=firm, tan=works, purpose=RESIDENT, month=day("01-06-2026"), fy="2026-27", made_on=day("20-07-2026"), valid_until=day("30-07-2026")).pk}


def addresses(ids):
    """Every address of the module with the numbers of these records in it. A number without a record of its own is one that nobody has."""
    of_pk = {"tds/files/": "file", "tds/defaults/": "default", "tds/payments/": "payment", "tds/reminders/": "alert"}
    for p in tds_urls.urlpatterns:
        route = str(p.pattern)
        own = next((ids[v] for k, v in of_pk.items() if route.startswith(k)), 99999999)
        yield route, "/api/" + re.sub(r"<(\w+):(\w+)>", lambda m: str(ids.get(m[2], own if m[1] == "int" else {"kind": "rules", "what": "filed", "step": "confirm"}.get(m[2], "x"))), route)


def test_nobody_gets_in_without_a_login(client, everything):
    n = 0
    for route, url in addresses(everything):
        for m in METHODS:
            assert getattr(client, m)(url).status_code == 401, (m, route)
            n += 1
    assert n > 400


def test_without_the_right_to_look_nothing_opens(api, firm, everything):
    for right, _ in TdsRight.RIGHTS:
        TdsRight.objects.create(firm=firm, role="preparer", right=right, allowed=False)
    odd = [(m, route, code) for route, url in addresses(everything) for m in METHODS if (code := ask(api, m, url).status_code) not in (403, 405)]
    assert not odd, odd


def test_one_firm_never_reads_or_changes_another(api, everything, firm):
    """A partner of another firm, with every right there is, tries every address with the numbers of this firm."""
    strange = Firm.objects.create(name="Strangers & Co")
    partner = User.objects.create_user("stranger", password="x-test-pass", firm=strange, role="partner")
    their = tan_of(company(strange, "AABCS7777K", "Strange Company Limited"), "DELS12345E")
    ret, who = ret_of(their), payee(their.client, "Strange Payee", "ABCPS7777K")
    pay(ret, who, "1027", "100000", "10-04-2026", challan_of(their, "10000"))
    other = api_of(partner)
    before = list(TdsDeduction.objects.filter(ret__firm=firm).order_by("id").values()) + list(TdsReturn.objects.filter(firm=firm).values())
    names = ("Demo Works", "Ravi Contractor", "Asha Consultant")
    odd = []
    own = {**everything, "tan_id": their.pk, "ret_id": ret.pk, "client_id": their.client.pk}
    for route, url in addresses(everything):
        for m in METHODS:
            got = ask(other, m, url)
            if "<int:" in route and got.status_code not in (404, 405):
                odd.append((m, route, got.status_code))
            text = b"".join(got.streaming_content) if got.streaming else got.content
            assert not any(n.encode() in text for n in names), (m, route)
    for route, url in addresses(own):  # their own return, with a payee, challan or row of this firm
        if len(re.findall(r"<int:", route)) == 2 and "form_id" not in route:
            for m in METHODS:
                got = ask(other, m, url)
                if got.status_code not in (400, 404, 405, 409):
                    odd.append(("own", m, route, got.status_code))
                assert not any(n.encode() in got.content for n in names), (m, route)
    assert not odd, odd
    assert before == list(TdsDeduction.objects.filter(ret__firm=firm).order_by("id").values()) + list(TdsReturn.objects.filter(firm=firm).values())


def test_changing_needs_the_right_to_prepare(boss, api, firm, everything, works):
    TdsRight.objects.create(firm=firm, role="preparer", right="PREPARE", allowed=False)
    for m, url in (("post", TASKS), ("patch", TASKS), ("patch", f"/api/tds/audit/{works.client.pk}/2026-27"), ("post", f"/api/tds/returns/{everything['ret_id']}/challans"), ("post", f"/api/tds/returns/{everything['ret_id']}/deductions")):
        refused(getattr(api, m)(url, {}, format="json"), "does not have the right", code=403)
    ok(api.get(BOARD))
