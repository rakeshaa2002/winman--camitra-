"""Stage 3, second half: challans, filing, and what comes after filing. The letters are the acceptance checks."""
import datetime as dt
from decimal import Decimal

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.computation import services as cs
from apps.computation.models import ComputationRow
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client, Firm, User
from apps.filing import alerts, chain, challans, postfiling
from apps.filing.models import Alert, Challan, FilingStatus, Intimation, PostFiling
from conftest import add_pension, day_is, run
from test_stage3 import answer, api, approve, approved, filed, put, salaried, software_id  # noqa: F401 (two are fixtures)

AY = "2026-27"
D = Decimal
PAID = {"bsr_code": "0510308", "serial_no": "00123", "deposited_on": "2026-07-18"}
PDF = lambda name="order.pdf": SimpleUploadedFile(name, b"%PDF-1.4 test", content_type="application/pdf")


def order(comp, result="demand", amount="540", **more):
    day_is(2026, 12, 14)  # the department writes months after the filing
    return postfiling.record_intimation(comp, {"kind": "143(1)", "dated": "2026-10-05", "result": result, "amount": amount, "reference": "CPC/2627/A1/1", **more})


# ---------------------------------------------------------------- challans (d)

def test_d_paying_from_the_sheet_carries_every_component_and_comes_back(make_comp, reviewer, api):
    comp = make_comp("old")
    salaried(comp, "7000000", "1200000")  # above 50 lakh: a surcharge too
    comp.expected_filing_date = dt.date(2026, 9, 10)  # after the due date: 234A and 234F
    comp.save()
    r = run(comp)
    url = f"/api/computations/{comp.id}"
    offer = api.get(url).data["computation"]["pay"]
    assert offer["advance"] == [] and "31-03-2026" in offer["advance_note"]
    c = api.post(f"{url}/challans", {"kind": "self_assessment"}, format="json").data
    parts = {p["key"]: D(p["amount"]) for p in c["parts"]}
    assert set(parts) == {"tax", "surcharge", "cess", "234A", "234B", "234C", "234F"}
    assert sum(parts.values()) == D(c["amount"]) == D(offer["self_assessment"]["amount"])
    assert abs(D(c["amount"]) - r.total("balance_payable")) <= 5
    for key, row in (("234A", "interest_234a"), ("234B", "interest_234b"), ("234C", "interest_234c"), ("234F", "fee_234f")):
        assert parts[key] == r.total(row), key  # handed over, not worked out again
    assert abs(parts["tax"] + parts["surcharge"] + parts["cess"] - r.total("balance_tax")) <= 5  # rounding u/s 288B
    assert abs(parts["surcharge"] / parts["tax"] - r.total("surcharge") / r.total("tax_after_rebate")) < D("0.0001")
    assert (c["major_head"], c["minor_head"]) == ("0021", "300") and c["in_words"].startswith("Rupees ")
    assert {b["label"]: D(b["amount"]) for b in c["boxes"]}["Interest"] == parts["234A"] + parts["234B"] + parts["234C"]
    assert api.post(f"{url}/challans", {"kind": "self_assessment"}, format="json").data["id"] == c["id"]  # asked twice: the same challan
    # it comes back
    paid = api.post(f"{url}/challans/{c['id']}/paid", {**PAID, "amount": c["amount"], "crn": "26071800123456"}, format="json")
    assert paid.status_code == 200 and paid.data["status"] == "paid", paid.data
    after = run(comp)
    assert after.total("sa_tax") == D(c["amount"]) and after.total("balance_payable") == 0
    row = ComputationRow.objects.get(computation=comp, sheet_node__key="sa_tax")
    assert row.source == "CHLN" and cs.schedule_payload(comp, row)["data"]["challans"] == [{"date": "2026-07-18", "bsr": "0510308", "serial": "00123", "amount": str(int(D(c["amount"])))}]
    assert api.get(url).data["computation"]["pay"]["self_assessment"] is None
    assert api.post(f"{url}/challans/{c['id']}/paid", {**PAID, "amount": "1"}, format="json").status_code == 400


def test_part_payment_goes_to_fee_and_interest_first(make_comp):
    """Explanation to s.140A(1)."""
    comp = make_comp("old")
    salaried(comp, "2400000", "100000")
    comp.expected_filing_date = dt.date(2026, 9, 10)
    comp.save()
    r = run(comp)
    first = r.total("fee_234f") + r.total("interest_234a")
    c = challans.prepare(comp, "self_assessment")
    challans.record_paid(comp, c, {**PAID, "amount": str(first)})
    again = challans.prepare(comp, "self_assessment")
    assert "234F" not in again.parts and "234A" not in again.parts and "234B" in again.parts
    assert abs(again.amount - run(comp).total("balance_payable")) <= 5


def test_challan_is_paid_after_approval_and_the_figures_stay_locked(make_comp, reviewer):
    comp = approved(make_comp("old"), reviewer, salary="2400000", tds="100000")
    c = challans.prepare(comp, "self_assessment")
    challans.record_paid(comp, c, {**PAID, "amount": str(c.amount)})
    comp.refresh_from_db()
    assert comp.status == "approved" and run(comp).total("balance_payable") == 0
    with pytest.raises(BusinessRuleError):
        cs.save_schedule(comp, ComputationRow.objects.get(computation=comp, sheet_node__key="sa_tax"), {"challans": []})
    with pytest.raises(BusinessRuleError):
        challans.record_paid(comp, challans.Challan.objects.create(computation=comp, kind="self_assessment", parts={}, amount=1), {**PAID, "amount": "1"})  # the same challan twice


def test_advance_tax_by_instalment(make_comp, monkeypatch):
    comp = make_comp("old")
    salaried(comp, "2400000", "100000")
    today = dt.date(2025, 9, 1)
    from apps.computation.engine import Engine
    e = Engine(comp)
    offer = challans.offers(comp, e, e.run(), today)
    assert [(o["quarter"], o["due_on"]) for o in offer["advance"]] == [("jun", "2025-06-15"), ("sep", "2025-09-15"), ("dec", "2025-12-15"), ("mar", "2026-03-15")]
    c = challans.prepare(comp, "advance", "jun", today=today)
    assert c.amount == D(offer["advance"][0]["amount"]) and set(c.parts) == {"tax", "cess"} and challans.payload(c)["minor_head"] == "100"
    challans.record_paid(comp, c, {**PAID, "deposited_on": "2025-06-14", "amount": str(c.amount)})
    row = ComputationRow.objects.get(computation=comp, sheet_node__key="advance_tax")
    assert cs.schedule_payload(comp, row)["data"]["items"][0]["kind"] == "jun" and run(comp).total("advance_tax") == c.amount
    with pytest.raises(BusinessRuleError, match="self-assessment"):
        challans.prepare(comp, "advance", "jun", today=dt.date(2026, 5, 1))
    with pytest.raises(BusinessRuleError, match="self-assessment"):
        challans.record_paid(comp, Challan.objects.create(computation=comp, kind="advance", quarter="mar", parts={"tax": "5"}, amount=5), {**PAID, "amount": "5"})


def test_challan_details_are_checked(make_comp):
    comp = make_comp("old")
    salaried(comp, "2400000", "100000")
    c = challans.prepare(comp, "self_assessment")
    for wrong in ({"bsr_code": "123"}, {"serial_no": "abc"}, {"deposited_on": ""}, {"deposited_on": "2099-01-01"}, {"amount": "0"}, {"deposited_on": "2026-03-01"}):
        with pytest.raises(BusinessRuleError):
            challans.record_paid(comp, c, {**PAID, "amount": "100", **wrong})
    assert run(comp).total("sa_tax") == 0


def test_amounts_in_words():
    assert challans.in_words(123456) == "Rupees one lakh twenty-three thousand four hundred fifty-six only"
    assert challans.in_words(10000000) == "Rupees one crore only" and challans.in_words(20) == "Rupees twenty only"


# ---------------------------------------------------------------- filing

def test_filing_asks_how_it_is_verified_and_keeps_the_acknowledgement(make_comp, reviewer, api, client_meera):
    comp = approved(make_comp(), reviewer)
    url = f"/api/computations/{comp.id}/filing"
    assert [o["code"] for o in api.get(url).data["verification_options"]] == ["AADHAAR_OTP", "DSC", "EVERIFY_LATER", "ITR_V"]
    assert api.post(url, {"filed_on": "2026-07-20"}, format="json").data["code"] == "verification"
    assert api.post(f"/api/computations/{comp.id}/status", {"status": "filed"}, format="json").status_code == 400  # no way round it
    r = api.post(url, {"verification": "EVERIFY_LATER", "filed_on": "2026-07-20", "ack_no": "123456789012345", "file": PDF("ack.pdf")}, format="multipart")
    assert r.status_code == 200, r.data
    comp.refresh_from_db()
    assert comp.status == "filed" and comp.ack_no == "123456789012345" and comp.filing.ack_document.document_type == "ACKNOWLEDGEMENT" and comp.filing.ack_document.client == client_meera
    assert [h["state"] for h in r.data["after"]["history"]] == ["filed", "pending_verification"]
    a = Alert.objects.get(computation=comp)
    assert a.act_by == dt.date(2026, 8, 19) and "not verified" in a.text  # 30 days
    day_is(2026, 8, 2)
    r = api.post(f"{url}/status", {"state": "verified", "on": "2026-08-01"}, format="json")
    assert r.data["verified_on"] == "2026-08-01" and Alert.objects.get(pk=a.pk).seen_at
    assert "filed" in [log["action"] for log in api.get(f"/api/computations/{comp.id}/audit").data] or AuditLog.objects.filter(action="status", new_value="filed").exists()


def test_companies_sign_digitally_and_a_karta_signs_for_the_huf(firm, preparer, reviewer):
    def new(status, pan):
        c = Client.objects.create(firm=firm, name=f"{status} client", pan=pan, date_of_birth=dt.date(2001, 4, 1), residential_status="resident", assessee_status=status)
        return cs.create_computation(firm, c, AY, None, preparer)
    for status, pan in (("DOMESTIC_CO", "AAACK1234F"), ("FOREIGN_CO", "AAACK1235F")):
        comp = new(status, pan)
        assert [o["code"] for o in chain.verification_options(comp)] == ["DSC"]
        with pytest.raises(BusinessRuleError, match="digital signature"):
            chain.check_method(comp, "AADHAAR_OTP")
    huf = new("HUF", "AAAHK1234F")
    assert all("Karta" in o["needs"] for o in chain.verification_options(huf))
    with pytest.raises(BusinessRuleError, match="Karta"):
        chain.check_method(huf, "DSC")
    from apps.filing import info
    info.save(huf, "ITR-2", {"verifier_name": "Suresh Rao"})
    chain.check_method(huf, "DSC")


# ---------------------------------------------------------------- after filing (e, f)

def test_e_a_demand_is_in_the_queue_with_its_figure_and_offers_rectification(make_comp, reviewer, api):
    comp = filed(make_comp(), reviewer)
    other = Client.objects.create(firm=comp.firm, name="Devrajan Shivaram", pan="ABCPD1234K", date_of_birth=dt.date(1970, 1, 1), residential_status="resident")
    quiet = filed(cs.create_computation(comp.firm, other, AY, "new", comp.prepared_by), reviewer, ack="999")
    url = f"/api/computations/{comp.id}/filing"
    ours = postfiling.as_filed(comp)
    day_is(2026, 12, 14)
    r = api.post(f"{url}/intimation", {"kind": "143(1)", "dated": "2026-10-05", "result": "demand", "amount": "540", "reference": "CPC/2627/A1/1", "demand_reference": "2026202637000001", "file": PDF()}, format="multipart")
    assert r.status_code == 201, r.data
    q = api.get("/api/post-filing?show=demand").data
    [row] = q["rows"]
    assert row["name"] == "Meera Rao" and D(row["assessed"]) == 540 and D(row["filed"]) == ours and D(row["difference"]) == 540 - ours and row["state_label"] == "Processed with demand due" and row["intimation"]["name"] == "order.pdf"
    assert q["counts"]["all"] == 2 and q["counts"]["difference"] == 1 and q["counts"]["refund_increased"] == 0
    after = r.data["after"]
    assert [x["code"] for x in after["routes"]] == ["154_CPC", "154_AO", "paid", "139(8A)"] and after["routes"][0]["until"] == "2031-03-31"
    assert Alert.objects.get(computation=comp).text == "CPC raised a demand of Rs 540 on Meera Rao for A.Y. 2026-27."
    assert api.post(f"{url}/close", {"route": "154_CPC", "reason": ""}, format="json").status_code == 400
    assert api.post(f"{url}/close", {"route": "139(5)", "reason": "x"}, format="json").status_code == 400  # does not fit a processed return
    r = api.post(f"{url}/close", {"route": "154_CPC", "reason": "TDS of Bank A was not given credit", "start_return": True}, format="json")
    assert r.status_code == 200, r.data
    fix = cs.Computation.objects.get(pk=r.data["new_computation_id"])
    assert fix.filing_section == "154_CPC" and fix.original_ack_no == "123456789012345" and r.data["after"]["closed"] and r.data["after"]["closed_by"] == "prep"
    assert api.get("/api/post-filing?show=open").data["rows"][0]["computation_id"] == quiet.id
    assert api.get("/api/post-filing?ay=2025-26").data["rows"] == []


def test_a_demand_is_paid_as_regular_assessment_tax(make_comp, reviewer):
    comp = filed(make_comp(), reviewer)
    o = order(comp, parts={"tax": "500", "234B": "40"})
    c = challans.prepare(comp, "regular", demand_id=o.id)
    assert {k: D(v) for k, v in c.parts.items()} == {"tax": 500, "234B": 40} and challans.payload(c)["minor_head"] == "400"
    challans.record_paid(comp, c, {**PAID, "deposited_on": "2026-10-20", "amount": "540"})
    assert postfiling.latest(comp).state == "demand_paid" and [r["code"] for r in postfiling.routes(comp)][0] == "paid"
    assert not PostFiling.objects.get(computation=comp).closed  # closed by a person, with a reason
    postfiling.close(comp, "paid", "Paid; the interest was right", comp.prepared_by)
    assert run(comp).total("sa_tax") == 0  # the filed return does not change
    with pytest.raises(BusinessRuleError):
        challans.prepare(comp, "regular", demand_id=o.id)
    with pytest.raises(BusinessRuleError, match="demand"):
        challans.prepare(comp, "self_assessment")


def test_f_history_shows_every_state_with_its_date(make_comp, reviewer):
    comp = filed(make_comp(), reviewer, method="ITR_V")
    day_is(2026, 12, 14)
    postfiling.add_status(comp, "verified", dt.date(2026, 8, 2))
    postfiling.add_status(comp, "under_processing", dt.date(2026, 9, 1))
    order(comp)
    history = [(h["state"], h["on"]) for h in postfiling.detail(comp)["history"]]
    assert history == [("filed", "2026-07-20"), ("pending_verification", "2026-07-20"), ("verified", "2026-08-02"), ("under_processing", "2026-09-01"), ("processed_demand", "2026-10-05")]
    with pytest.raises(PermissionError):
        FilingStatus.objects.filter(computation=comp).first().delete()
    for state, on in (("verified", dt.date(2026, 7, 1)), ("verified", dt.date(2099, 1, 1)), ("processed_demand", dt.date(2026, 10, 6)), ("nonsense", dt.date(2026, 10, 6))):
        with pytest.raises(BusinessRuleError):
            postfiling.add_status(comp, state, on)


def test_processed_as_filed_closes_itself_and_a_difference_does_not(make_comp, reviewer):
    comp = filed(make_comp(), reviewer)
    refund = -postfiling.as_filed(comp)
    assert refund > 0
    order(comp, "refund", str(refund - 1000))
    d = postfiling.difference(comp)
    assert d["kind"] == "refund_reduced" and d["difference"] == 1000 and not PostFiling.objects.get(computation=comp).closed
    assert "which is Rs 1,000 more" in Alert.objects.get(computation=comp).text
    order(comp, "refund", str(refund + 200), dated="2026-10-09")
    assert postfiling.difference(comp)["kind"] == "refund_increased" and [r["code"] for r in postfiling.routes(comp)] == ["accepted"]
    order(comp, "nil", "", dated="2026-10-12")  # the refund is gone altogether
    assert not PostFiling.objects.get(computation=comp).closed
    from apps.computation.models import Computation
    comp2 = Computation.objects.get(pk=comp.pk)
    comp2.snapshot_totals["totals"]["balance_payable"] = "0"
    Computation.objects.filter(pk=comp.pk).update(snapshot_totals=comp2.snapshot_totals)
    order(comp2, "nil", "", dated="2026-10-13")
    post = PostFiling.objects.get(computation=comp)
    assert post.closed and post.by_itself
    order(comp2, "demand", "100", dated="2026-10-14")  # a later order opens it again
    assert not PostFiling.objects.get(computation=comp).closed


def test_defect_notice_has_a_last_day_and_a_way_out(make_comp, reviewer):
    comp = filed(make_comp(), reviewer)
    day_is(2026, 8, 12)
    postfiling.record_intimation(comp, {"kind": "139(9)", "dated": "2026-08-10", "reference": "N-1"})
    a = Alert.objects.get(computation=comp)
    assert a.act_by == dt.date(2026, 8, 25) and "treated as never filed" in a.text
    assert [r["code"] for r in postfiling.routes(comp)] == ["139(9)", "139(5)"] and postfiling.row(comp)["is_difference"]


def test_unverified_return_can_be_discarded_and_filed_afresh(make_comp, reviewer):
    comp = filed(make_comp(), reviewer, method="EVERIFY_LATER")
    assert [r["code"] for r in postfiling.routes(comp)] == ["DISCARDED", "139(5)"]
    gone = postfiling.close(comp, "DISCARDED", "Wrong bank account", comp.prepared_by, start_return=True)
    assert gone.status == "filed" and [s.state for s in gone.filing_statuses.all()] == ["discarded"] and gone.post_filing.closed
    assert comp.id not in [r["computation_id"] for r in postfiling.queue(comp.firm, "open")["rows"]]
    fresh = cs.create_next_return(gone, "139(4)", comp.prepared_by)
    assert fresh.itr_info.answers["place"] == "Bengaluru"


def test_revised_return_closes_the_one_it_corrects(make_comp, reviewer):
    comp = filed(make_comp(), reviewer)
    assert [r["code"] for r in postfiling.routes(comp)] == ["139(5)"]
    day_is(2026, 11, 2)
    new = cs.create_next_return(comp, "139(5)", comp.prepared_by)
    assert not PostFiling.objects.get(computation=comp).closed  # not before the correction is filed
    chain.file_return(approve(new, reviewer), comp.prepared_by, "DSC", dt.date(2026, 11, 2), "777")
    post = PostFiling.objects.get(computation=comp)
    assert post.closed and post.route == "139(5)"


def test_alerts_go_by_mail_only_when_it_is_set_up(make_comp, reviewer, settings, django_capture_on_commit_callbacks):
    comp = filed(make_comp(), reviewer)
    order(comp)
    a = Alert.objects.get(computation=comp)
    call_command("poll_filings")
    a.refresh_from_db()
    assert mail.outbox == [] and a.emailed_at is None and "not set up" in a.email_note
    settings.CAMITRA_ALERT_FROM = "office@example.com"
    call_command("poll_filings")
    a.refresh_from_db()
    assert mail.outbox == [] and "No e-mail address" in a.email_note
    User.objects.filter(pk=comp.prepared_by_id).update(email="prep@example.com")
    Firm.objects.filter(pk=comp.firm_id).update(contact_email="office@example.com")
    call_command("poll_filings")
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["prep@example.com", "office@example.com"] and "Rs 540" in mail.outbox[0].subject
    call_command("poll_filings")
    assert len(mail.outbox) == 1  # once


class Portal:
    """A stand-in for a portal connector."""
    def filing_statuses(self, username, password, ay, ack_no):
        assert ack_no == "123456789012345"
        return [("verified", dt.date(2026, 7, 20), ""), ("under_processing", dt.date(2026, 9, 1), ""), ("processed_demand", dt.date(2026, 10, 5), "")]


def test_polling_adds_what_is_new(make_comp, reviewer, monkeypatch, settings):
    from apps.portal import connector, services, vault
    comp = filed(make_comp(), reviewer)
    day_is(2026, 12, 14)
    monkeypatch.setattr(connector, "connector", lambda: Portal())
    monkeypatch.setattr(services, "connector", lambda: Portal())
    monkeypatch.setattr(vault, "open_for", lambda client, user, purpose: ("u", "p"))
    assert postfiling.poll() == {"checked": 1, "new": 2, "failed": 0, "connected": True}
    assert postfiling.poll()["new"] == 0
    assert postfiling.row(comp)["is_difference"] and "Record the intimation" in Alert.objects.get(computation=comp).text


def test_another_firm_sees_nothing(make_comp, reviewer, db):
    comp = filed(make_comp(), reviewer)
    order(comp)
    stranger = User.objects.create_user("x", password="x-test-pass", firm=Firm.objects.create(name="Other"), role="partner")
    c = APIClient()
    c.force_authenticate(stranger)
    base = f"/api/computations/{comp.id}"
    for path in ("itr-info", "checks.csv?list=errors", "challans", "ereturn", "filing"):
        assert c.get(f"{base}/{path}").status_code == 404, path
    for path in ("filing/status", "filing/close", "filing/reopen", "filing/intimation", "challans", "ereturn", "filing", "filing/acknowledgement"):
        assert c.post(f"{base}/{path}", {}, format="json").status_code == 404, path
    assert c.get("/api/post-filing").data["rows"] == [] and c.get("/api/alerts").data == []
    assert c.post(f"/api/alerts/{Alert.objects.first().id}/seen").status_code == 404


# ---------------------------------------------------------------- the day of filing

def test_day_of_filing_decides_section_interest_and_fee(make_comp, api):
    """The section follows the expected filing date, and a section that does not fit the date is an error."""
    comp = make_comp("new")
    salaried(comp, "1600000", "60000")
    late = api.patch(f"/api/computations/{comp.id}", {"expected_filing_date": "2026-12-23"}, format="json").json()
    comp.refresh_from_db()
    assert late["computation"]["filing_section"] == "139(4)" and run(comp).total("fee_234f") == 5000 and run(comp).total("interest_234a") > 0
    comp.filing_section = "139(1)"
    comp.save()
    wrong = [e for e in cs.recalculate(comp)["checks"]["errors"] if e["path"].endswith("ReturnFileSec")]
    assert len(wrong) == 1 and "belated return u/s 139(4)" in wrong[0]["error"] and wrong[0]["place"] == {"header": "filing_section"}
    back = api.patch(f"/api/computations/{comp.id}", {"expected_filing_date": None}, format="json").json()
    comp.refresh_from_db()
    assert back["computation"]["filing_section"] == "139(1)" and run(comp).total("fee_234f") == 0


def test_filing_on_another_day_than_worked_out_is_said_first(make_comp, reviewer):
    comp = make_comp("new")
    approved(comp, reviewer, salary="1600000", tds="60000")
    day_is(2026, 12, 20)
    with pytest.raises(BusinessRuleError) as stop:  # worked out for 31-07-2026
        chain.file_return(comp, comp.prepared_by, "DSC", dt.date(2026, 12, 20))
    assert stop.value.code == "filing_date" and "20-12-2026" in stop.value.message
    comp.refresh_from_db()
    assert comp.status == "approved" and comp.expected_filing_date is None
    chain.file_return(comp, comp.prepared_by, "DSC", dt.date(2026, 12, 20), as_it_stands=True)
    assert comp.status == "filed" and comp.filing_section == "139(4)"
    assert AuditLog.objects.filter(note__contains="Recorded as filed with the figures of the computation").exists()


def test_no_file_is_made_for_a_day_that_has_passed(make_comp, reviewer, software_id):
    comp = make_comp("new")
    approved(comp, reviewer)
    assert chain.make_ereturn(comp, "DSC")["file_name"]
    day_is(2026, 8, 2)
    with pytest.raises(BusinessRuleError) as stop:
        chain.make_ereturn(comp, "DSC")
    assert stop.value.code == "filing_date"


def test_an_alert_says_when_its_last_day_has_passed(make_comp, reviewer, monkeypatch):
    comp = filed(make_comp(), reviewer)
    day_is(2026, 8, 12)
    postfiling.record_intimation(comp, {"kind": "139(9)", "dated": "2026-08-10", "reference": "N-1"})
    a = Alert.objects.get(computation=comp)
    monkeypatch.setattr(alerts.timezone, "localdate", lambda: a.act_by)
    assert not alerts.payload(a)["overdue"]  # the last day itself is still in time
    monkeypatch.setattr(alerts.timezone, "localdate", lambda: a.act_by + dt.timedelta(days=1))
    assert alerts.payload(a)["overdue"]
