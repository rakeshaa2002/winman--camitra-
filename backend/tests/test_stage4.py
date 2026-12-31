"""Stage 4: settings at four scopes, change log, pipeline, last year's data, search, reverse lookup and the lists.
The letters are the acceptance checks of the specification."""
import csv
import datetime as dt
import io
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.computation import deductions, services as cs
from apps.computation.models import Computation, ComputationRow, ScheduleData, SheetNode, StatusHead
from apps.core import statuses
from apps.core.context import reset_current_user, set_current_user
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client, Firm, User
from apps.filing import info, postfiling
from apps.filing.models import ItrField, ItrInfo, ItrForm
from apps.imports import rollover, staging
from apps.imports.models import StagedImport
from apps.practice import changes, finder, pipeline, regime_option
from apps.practice import settings as practice_settings
from apps.practice.models import RegimeOption, ReturnPhase, SettingValue
from apps.taxrules.models import HeadRule, SectionRef, TaxYear, TaxYearParam
from conftest import day_is, employer_block, not_yet_loaded, run
from test_stage3 import INFO, answer, api, approve, approved, everything, filed, put, salaried  # noqa: F401 (api is a fixture)
from test_status_axis import new_return, walk  # noqa: F401 (new_return is a fixture)

AY, NEXT = "2026-27", "2027-28"
D = Decimal


@pytest.fixture
def next_year(db):
    """The year after, with this year's rows: what an administrator will have entered by then. In tests only."""
    not_yet_loaded(NEXT)  # Stage 12T loads it for the salary of TDS returns only
    for model in (TaxYear, TaxYearParam, HeadRule, SectionRef, StatusHead, ItrForm, ItrField):
        for row in model.objects.filter(ay=AY):
            row.pk, row.ay, row._state.adding = None, NEXT, True
            row.save()
    made = {}
    for n in SheetNode.objects.filter(ay=AY).order_by("sort_order", "id"):
        old, parent = n.pk, n.parent_id
        n.pk, n.ay, n._state.adding, n.parent_id = None, NEXT, True, made.get(parent)
        n.save()
        made[old] = n.pk
    return NEXT


@pytest.fixture
def another(firm):
    return Client.objects.create(firm=firm, name="Arun Shah", pan="ABCPS1234K", date_of_birth=dt.date(1980, 1, 1), residential_status="resident")


def signed_in(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def acting(user):
    """Whatever happens next is done by this user, as after signing in."""
    class As:
        def __enter__(self):
            self.token = set_current_user(user)

        def __exit__(self, *_):
            reset_current_user(self.token)
    return As()


def owing(comp):
    """A return with interest u/s 234A, 234B and 234C."""
    salaried(comp, "2400000", "10000")
    comp.expected_filing_date = dt.date(2026, 10, 10)
    comp.save()
    return comp


def interest(comp):
    r = run(comp)
    return [r.total(f"interest_{s}") for s in ("234a", "234b", "234c")]


# ---------------------------------------------------------------- 1. settings

def test_a_interest_off_for_one_client_leaves_every_other_unchanged(make_comp, another, api):
    mine, theirs = owing(make_comp()), owing(make_comp(client=another))
    before = interest(theirs)
    assert interest(mine) == before and all(x > 0 for x in before)
    payable = run(theirs).total("balance_payable")
    for key in ("interest_234a", "interest_234b", "interest_234c"):
        r = api.put("/api/settings", {"scope": "client", "client": mine.client_id, "key": key, "value": "off"}, format="json")
        assert r.status_code == 200, r.data
    assert interest(mine) == [0, 0, 0] and interest(theirs) == before and run(theirs).total("balance_payable") == payable
    assert abs(run(mine).total("balance_payable") - (payable - sum(before))) <= 5  # rounding u/s 288B
    # the return says so, where the figure is and at the top
    sheet = api.get(f"/api/computations/{mine.id}").data
    row = next(i for i in walk(sheet["tree"]) if i["key"] == "interest_234b")
    assert "client setting" in row["note"]
    told = {s["key"]: s for s in sheet["computation"]["settings"]["rows"]}
    assert told["interest_234b"]["scope"] == "client" and told["interest_234b"]["differs"] and told["interest_234b"]["firm_value_label"] == "Calculated"
    assert any(w["code"] == "SET001" for w in sheet["issues"])
    assert not any(w["code"] == "SET001" for w in api.get(f"/api/computations/{theirs.id}").data["issues"])


def test_the_narrower_scope_holds_and_can_be_taken_away_again(make_comp, reviewer, api, client_meera):
    comp, boss = owing(make_comp()), signed_in(reviewer)
    full = interest(comp)[1]
    put_ = lambda who, scope, value, **of: who.put("/api/settings", {"scope": scope, "key": "interest_234b", "value": value, **of}, format="json")
    assert put_(api, "firm", "off").status_code == 403  # a preparer does not set the firm's
    assert put_(boss, "installation", "off").status_code == 403
    assert put_(boss, "firm", "off").status_code == 200 and interest(comp)[1] == 0
    assert put_(api, "client", "on", client=client_meera.id).status_code == 200 and interest(comp)[1] == full
    r = put_(api, "return", "off", computation=comp.id)
    assert interest(comp)[1] == 0 and r.data["sheet"]["computation"]["settings"]
    assert [x for x in r.data["rows"] if x["key"] == "interest_234b"][0]["inherited"]["scope_label"] == "client setting"
    assert put_(api, "return", None, computation=comp.id).status_code == 200 and interest(comp)[1] == full
    assert put_(api, "client", "perhaps", client=client_meera.id).status_code == 400
    assert put_(api, "client", None, client=client_meera.id).status_code == 200 and interest(comp)[1] == 0  # the firm's again
    assert not SettingValue.objects.filter(scope__in=("client", "return")).exists()


def test_rounding(make_comp, client_meera, preparer):
    comp = make_comp()
    salaried(comp, "1812344", "0")
    assert run(comp).total("total_income") == D(1737340)
    practice_settings.put(preparer, "client", "rounding", "rupee", client=client_meera)
    r = run(comp)
    assert r.total("total_income") == D(1737344) == r.total("total_income_exact")


def test_an_approved_return_keeps_the_settings_it_was_approved_with(make_comp, reviewer, preparer, client_meera):
    comp = owing(make_comp())
    before = interest(comp)
    practice_settings.put(preparer, "client", "interest_234a", "off", client=client_meera)
    approve(comp, reviewer)
    assert interest(comp) == [0, *before[1:]]
    practice_settings.put(preparer, "client", "interest_234a", None, client=client_meera)
    practice_settings.put(preparer, "client", "interest_234b", "off", client=client_meera)
    comp.refresh_from_db()
    assert interest(comp) == [0, *before[1:]]  # what was signed stays
    with pytest.raises(BusinessRuleError):
        practice_settings.put(preparer, "return", "interest_234c", "off", client=client_meera, comp=comp)
    cs.change_status(comp, "draft", reviewer)
    assert interest(comp) == [before[0], 0, before[2]]  # open again: as it is set now


def test_default_regime_and_verification(firm, preparer, reviewer, client_meera, another, new_return, make_comp):
    practice_settings.put(reviewer, "firm", "default_regime", "old", firm=firm)
    practice_settings.put(reviewer, "firm", "default_verification", "AADHAAR_OTP", firm=firm)
    comp = cs.create_computation(firm, client_meera, AY, None, preparer)
    assert comp.filing_regime == "old"
    practice_settings.put(preparer, "client", "default_regime", "new", client=another)
    assert cs.create_computation(firm, another, AY, None, preparer).filing_regime == "new"
    company = new_return("DOMESTIC_CO")
    assert company.filing_regime == "115BAA"  # it has no old regime: the firm's setting is passed over
    with pytest.raises(BusinessRuleError):
        practice_settings.put(preparer, "client", "default_verification", "AADHAAR_OTP", client=company.client)
    from apps.filing import chain
    assert chain.payload(comp)["default_verification"] == {"value": "AADHAAR_OTP", "scope_label": "firm setting"} and chain.payload(company)["default_verification"] is None
    head = cs.recalculate(comp)["computation"]["settings"]["default_regime"]
    assert (head["scope"] if "scope" in head else head["scope_label"]).startswith("firm")


def test_another_firm_cannot_reach_the_settings(make_comp, db):
    comp = make_comp()
    other = signed_in(User.objects.create_user("elsewhere", password="x-test-pass", firm=Firm.objects.create(name="Other"), role="partner"))
    assert other.get(f"/api/settings?scope=client&client={comp.client_id}").status_code == 404
    assert other.get(f"/api/settings?scope=return&computation={comp.id}").status_code == 404
    for url in ("changes", "changes.csv", "search?q=tax"):
        assert other.get(f"/api/computations/{comp.id}/{url}").status_code == 404
    assert other.get(f"/api/pipeline/{comp.id}").status_code == 404 and other.post(f"/api/computations/{comp.id}/carry-forward").status_code == 404
    assert other.get("/api/pipeline?ay=all").data["total"] == 0


# ---------------------------------------------------------------- 2. what changed

@pytest.fixture
def on(monkeypatch):
    """What is logged from here on is logged on that day."""
    return lambda day: monkeypatch.setattr(AuditLog._meta.get_field("timestamp"), "_get_default", lambda: timezone.make_aware(dt.datetime.combine(day, dt.time(11, 30))))


def test_b_what_did_one_person_change_on_one_day(make_comp, firm, reviewer, api, on):
    comp = make_comp("old")
    salaried(comp)
    row = put(comp, "d_80c", {"items": [{"kind": "ppf", "description": "PPF-001", "amount": "90000"}]})
    pooja = User.objects.create_user("pooja", password="x-test-pass", firm=firm, role="preparer")
    on(dt.date(2026, 12, 14))
    with acting(pooja):
        cs.save_schedule(comp, row, {"items": [{"kind": "ppf", "description": "PPF-001", "amount": "110000"}]})
        cs.apply_changes(comp, [{"node_key": "agri_income", "value": "4000"}])
    on(dt.date(2026, 12, 15))
    with acting(pooja):  # the same person on another day
        cs.apply_changes(comp, [{"node_key": "agri_income", "value": "6000"}])
    found = api.get(f"/api/computations/{comp.id}/changes?by=pooja&since=2026-12-14&until=2026-12-14").data
    told = {(" > ".join([*x["path"], x["particulars"]])): (x["old"], x["new"], x["by"]) for x in found["lines"]}
    ppf = next(k for k in told if "Public provident fund" in k)
    assert ppf.startswith("Deductions under Chapter VI-A > Investment u/s 80C, CCC, CCD > Deductions u/s 80C") and [D(v) for v in told[ppf][:2]] == [90000, 110000]
    agri = next(k for k in told if k.startswith("Agricultural Income"))
    assert told[agri][0] in ("", None) and D(told[agri][1]) == 4000 and {v[2] for v in told.values()} == {"pooja"}
    assert [x["no"] for x in found["lines"]] == list(range(1, found["total"] + 1)) and "pooja" in found["people"] and "all" not in found
    assert api.get(f"/api/computations/{comp.id}/changes?by=pooja").data["total"] == found["total"] + 1
    rows = list(csv.reader(io.StringIO(api.get(f"/api/computations/{comp.id}/changes.csv?by=pooja&since=2026-12-14&until=2026-12-14").content.decode("utf-8-sig"))))
    assert rows[0] == ["Sl. No.", "Particulars", "Old value", "New value", "Modified by", "Modified on"] and len(rows) == found["total"] + 1 and rows[1][5].startswith("14-12-2026")


def test_a_deleted_row_stays_in_the_log(make_comp):
    comp = make_comp("old")
    row = cs.insert_row(comp, "os_other")
    cs.apply_changes(comp, [{"row_id": row.id, "value": "5000"}])
    cs.delete_row(comp, row.id)
    told = [(" > ".join([*x["path"], x["particulars"]]), str(x["old"]), str(x["new"])) for x in changes.summary(comp)["lines"]]
    assert any("Other" in what and D(old or 0) == 5000 for what, old, new in told if old.replace(".", "").isdigit()), told


def test_what_moved_since_the_last_review(make_comp, reviewer):
    comp = make_comp("old")
    approved(comp, reviewer)
    cs.change_status(comp, "draft", reviewer)
    assert changes.summary(comp, reviewer)["last_review"]["by"]
    cs.apply_changes(comp, [{"node_key": "agri_income", "value": "4000"}])
    since = changes.summary(comp, reviewer, after_review=True)
    assert 0 < since["total"] < changes.summary(comp, reviewer)["total"] and any("Agricultural" in x["particulars"] or any("Agricultural" in p for p in x["path"]) for x in since["lines"])


def test_answers_settings_and_client_facts_are_in_the_log(make_comp, preparer, client_meera):
    comp = make_comp("old")
    answer(comp)
    info.save(comp, "ITR-1", {"director": True})
    practice_settings.put(preparer, "return", "interest_234a", "off", client=client_meera, comp=comp)
    client_meera.mobile = "9876500000"
    client_meera.save()
    text = "\n".join(f"{' > '.join(x['path'])} > {x['particulars']}: {x['old']} -> {x['new']}" for x in changes.summary(comp)["lines"])
    assert "Director in a company" in text and "No -> Yes" in text and "234A" in text and "9876500000" in text


# ---------------------------------------------------------------- 3. pipeline

def test_c_the_longest_in_its_phase_comes_first(firm, make_comp, another, preparer, api):
    a, b = make_comp(), make_comp(client=another)
    for c in (a, b):
        cs.recalculate(c)
    now = timezone.now()
    ReturnPhase.objects.filter(computation=a).update(entered_at=now - dt.timedelta(days=3))
    ReturnPhase.objects.filter(computation=b).update(entered_at=now - dt.timedelta(days=41))
    Client.objects.create(firm=firm, name="Nobody Began", pan="ABCPN1234K", date_of_birth=dt.date(1990, 1, 1), residential_status="resident")
    data = api.get("/api/pipeline").data
    days = [r["days"] for r in data["rows"]]
    assert days == sorted(days, reverse=True) and data["rows"][0]["computation_id"] == b.id and data["rows"][0]["days"] == 41
    assert [r["computation_id"] for r in api.get("/api/pipeline?min_days=10").data["rows"]] == [b.id]
    assert [r["client"]["name"] for r in api.get("/api/pipeline?q=nobody").data["rows"]] == ["Nobody Began"]
    assert api.get("/api/pipeline?owner=none").data["total"] == 1 and api.get(f"/api/pipeline?owner={preparer.id}").data["total"] == 2
    assert api.get("/api/pipeline?phase=lost").status_code == 400 and api.get("/api/pipeline?min_days=soon").status_code == 400


def test_phases_follow_the_work(make_comp, reviewer, api, preparer):
    comp = make_comp()
    cs.recalculate(comp)
    at = lambda: pipeline.present(comp)
    assert at().phase == "not_started" and at().owner == preparer
    salaried(comp)
    cs.recalculate(comp)
    assert at().phase == "in_preparation"
    url = f"/api/pipeline/{comp.id}"
    assert api.post(url, {"awaiting": ""}, format="json").status_code == 400
    assert api.post(url, {"awaiting": "Form 16 of the second employer"}, format="json").data["phase"] == "awaiting_client"
    cs.recalculate(comp)
    assert at().phase == "awaiting_client" and at().note.startswith("Form 16")  # working on it does not end the wait
    assert api.post(url, {"resume": True}, format="json").data["phase"] == "in_preparation"
    cs.change_status(comp, "review", preparer)
    assert at().phase == "ready_for_review" and at().owner == reviewer
    assert api.post(url, {"owner_id": preparer.id}, format="json").status_code == 400  # a preparer does not review
    cs.change_status(comp, "approved", reviewer, open_warnings_seen=True)
    assert at().phase == "reviewed" and at().owner == preparer
    from apps.filing import chain
    chain.file_return(comp, preparer, "AADHAAR_OTP", dt.date(2026, 7, 20), "123456789012345")
    assert at().phase == "verified"  # filed with an Aadhaar OTP: nothing to wait for
    with pytest.raises(BusinessRuleError):
        pipeline.await_client(comp, "anything")  # from here on the department's reports move it, nobody by hand
    day_is(2026, 12, 14)
    postfiling.record_intimation(comp, {"kind": "143(1)", "dated": "2026-10-05", "result": "demand", "amount": "540", "reference": "CPC/1"})
    assert at().phase == "processed"
    way = [p["phase"] for p in api.get(url).data["history"]]
    assert way[:5] == ["not_started", "in_preparation", "awaiting_client", "in_preparation", "ready_for_review"] and way[-1] == "processed"
    assert ReturnPhase.objects.filter(computation=comp, left_at=None).count() == 1


def test_filed_without_verification_waits_for_it(make_comp, reviewer):
    comp = make_comp()
    filed(comp, reviewer, method="EVERIFY_LATER")
    assert pipeline.present(comp).phase == "awaiting_verification" and pipeline.present(comp).entered_at.date() <= dt.date(2026, 7, 20)
    postfiling.add_status(comp, "verified", dt.date(2026, 7, 25))
    assert pipeline.present(comp).phase == "verified"


def test_a_reviewer_gets_the_next_when_fewest_wait(make_comp, another, firm, reviewer, preparer):
    second = User.objects.create_user("rev2", password="x-test-pass", firm=firm, role="partner")
    owners = []
    for c in (make_comp(), make_comp(client=another)):
        salaried(c)
        cs.change_status(c, "review", preparer)
        owners.append(pipeline.present(c).owner)
    assert set(owners) == {reviewer, second}


# ---------------------------------------------------------------- 4. last year's data

def with_the_past(comp):
    """Everything a return can hand on: people, places, losses and credit by year, and an option."""
    everything(comp)
    put(comp, "bf_losses", {"items": [{"kind": "business", "ay_origin": "2021-22", "brought_forward": "300000", "amount": "0"}, {"kind": "business", "ay_origin": "2022-23", "brought_forward": "80000", "amount": "0"},
                                      {"kind": "speculation", "ay_origin": "2022-23", "brought_forward": "50000", "amount": "0"}, {"kind": "depreciation", "ay_origin": "2012-13", "brought_forward": "70000", "amount": "20000"}]})
    regime_option.record(comp, {"regime": "old", "exercised_on": "2025-07-15", "ack_no": "987654321", "from_ay": "2025-26"})
    return comp


def test_d_what_carries_forward_is_seen_and_corrected_before_it_is_taken_over(make_comp, next_year, api, client_meera):
    comp = with_the_past(make_comp("old"))
    r = api.post(f"/api/computations/{comp.id}/carry-forward")
    assert r.status_code == 201 and r.data["ay"] == NEXT and r.data["status"] == "parsed", r.data
    assert not Computation.objects.filter(client=client_meera, ay=NEXT).exists()  # nothing is written yet
    items = {i["key"]: i for i in r.data["items"]}
    assert D(items["loss_business_2021-22"]["value"]) == 300000 and "2029-30" in items["loss_business_2021-22"]["data"]["note"]
    assert D(items["loss_depreciation_2012-13"]["value"]) == 50000 and items["loss_depreciation_2012-13"]["data"]["note"] == "No time limit"
    told = {i["label"]: i["value"] for i in r.data["items"] if i["group"] == "Client details for the return"}
    assert "Karnataka" in told["Address"] and all(told.values())  # names, not the codes of the form
    assert items["loss_speculation_2022-23"]["dropped"] and "Lapsed" in items["loss_speculation_2022-23"]["data"]["note"]  # four years are over
    assert "10-IEA" in items["option"]["value"] and "15-07-2025" in items["option"]["value"]
    imp = StagedImport.objects.get(pk=r.data["id"])
    # the preparer corrects one figure and leaves one line out
    assert api.patch(f"/api/imports/{imp.id}", {"items": [{"key": "loss_business_2022-23", "value": "75000"}]}, format="json").status_code == 200
    bank = next(i for i in r.data["items"] if i["group"] == "Bank accounts with interest" and "SBI" in i["label"])
    assert api.patch(f"/api/imports/{imp.id}", {"items": [{"key": bank["key"], "dropped": True}]}, format="json").status_code == 200
    done = api.post(f"/api/imports/{imp.id}/commit", {}, format="json")
    assert done.status_code == 200, done.data
    new = Computation.objects.get(client=client_meera, ay=NEXT)
    lost = ScheduleData.objects.get(row__sheet_node__key="bf_losses", computation=new).data["items"]
    assert {(i["kind"], i["ay_origin"]): (D(i["brought_forward"]), D(i["amount"])) for i in lost} == {
        ("business", "2021-22"): (300000, 0), ("business", "2022-23"): (75000, 0), ("depreciation", "2012-13"): (50000, 0)}
    option = RegimeOption.objects.get(computation=new)
    assert (option.regime, option.form, option.exercised_on, option.from_ay, new.filing_regime) == ("old", "10-IEA", dt.date(2025, 7, 15), "2025-26", "old")
    employer = ComputationRow.objects.filter(computation=new, sheet_node__key="employer")
    assert [e.meta["tan"] for e in employer] == ["BLRI01234A"]
    assert ComputationRow.objects.get(computation=new, sheet_node__key="letout").meta["address"] == "2/605, Raj Building"
    banks = ScheduleData.objects.get(row__sheet_node__key="os_bank_interest", computation=new).data["items"]
    assert [(b["bank"], D(b["amount"])) for b in banks] == [("HDFC", 0)]
    tds = ScheduleData.objects.get(row__sheet_node__key="tds_tcs", computation=new).data["entries"]
    assert [(e["tan"], D(e["tds"] or 0)) for e in tds] == [("MUMS12345B", 0)]
    r = run(new)
    assert r.total("gti") == 0 and r.total("net_tax_liability") == 0 and r.total("tds_tcs") == 0  # names, no amounts of last year
    # flags are last year's until someone confirms them
    given = ItrInfo.objects.get(computation=new).answers
    assert given["director"] is False and given["flat"] == "12/3" and "other_forms" not in given and "director" in given["_carried"]["keys"]
    asked = [w for w in cs.recalculate(new)["issues"] if w["code"] == "ITR019" and not w["resolved"]]
    assert len(asked) == 1 and AY in asked[0]["message"]
    api.put(f"/api/computations/{new.id}/itr-info", {"answers": {"director": False}}, format="json")
    assert "director" not in info.carried(new)["keys"]
    api.put(f"/api/computations/{new.id}/itr-info", {"confirm_carried": True}, format="json")
    assert not info.carried(new) and not any(w["code"] == "ITR019" and not w["resolved"] for w in cs.recalculate(new)["issues"])
    assert api.post(f"/api/imports/{imp.id}/commit", {}, format="json").status_code == 400


def test_a_year_that_is_not_set_up_can_be_looked_at_but_not_begun(make_comp, api):
    comp = with_the_past(make_comp("old"))
    r = api.post(f"/api/computations/{comp.id}/carry-forward")
    assert r.status_code == 201 and r.data["status"] == "refused" and "2027-28 is not set up yet" in r.data["error"] and len(r.data["items"]) > 10
    assert api.post(f"/api/imports/{r.data['id']}/commit", {}, format="json").status_code == 400
    again = api.post(f"/api/computations/{comp.id}/carry-forward")
    assert StagedImport.objects.get(pk=r.data["id"]).status == "discarded" and again.data["id"] != r.data["id"]
    assert api.get(f"/api/imports/{again.data['id']}/file").status_code == 404


def test_a_return_already_begun_is_not_written_over(make_comp, next_year, firm, client_meera, preparer):
    comp = with_the_past(make_comp("old"))
    begun = cs.create_computation(firm, client_meera, NEXT, "new", preparer)
    imp = rollover.start(comp)
    assert imp.status == "parsed"  # empty: it takes the data
    cs.apply_changes(begun, [{"node_key": "agri_income", "value": "100"}])
    with pytest.raises(BusinessRuleError, match="already begun"):
        staging.commit(imp, preparer)


def test_losses_of_the_year_itself(make_comp, next_year):
    comp = make_comp("old")
    block = salaried(comp, "1200000")
    let = cs.insert_row(comp, "letout")
    put(comp, "lo_gav", {"items": [{"kind": "actual_rent", "amount": "120000"}]}, let)
    put(comp, "lo_interest", {"loans": [{"kind": "acquisition", "interest": "434000"}]}, let)
    carried = run(comp).total("hp_loss_cf")
    assert carried == D(150000) and block
    items = {i.key: i for i in rollover.start(comp).items.all()}
    assert D(items[f"loss_house_property_{AY}"].value) == carried and "2034-35" in items[f"loss_house_property_{AY}"].data["note"]


def test_a_late_return_loses_its_business_loss(make_comp, preparer, next_year):
    comp = make_comp("old")
    ComputationRow.objects.create(computation=comp, sheet_node=SheetNode.objects.get(ay=AY, key="biz_profit"), value=D(-400000), source="MANUAL")
    items = {i.key: i for i in rollover.start(comp).items.all()}
    assert D(items[f"loss_business_{AY}"].value) == 400000 and not items[f"loss_business_{AY}"].dropped
    comp.filing_section = "139(4)"
    comp.save()
    items = {i.key: i for i in rollover.start(comp).items.all()}
    assert items[f"loss_business_{AY}"].dropped and "s.80" in items[f"loss_business_{AY}"].data["note"]


def test_a_set_off_without_its_balance_is_named(make_comp, next_year):
    comp = make_comp("old")
    put(comp, "bf_losses", {"items": [{"kind": "business", "ay_origin": "2023-24", "amount": "10000"}]})
    imp = rollover.start(comp)
    assert [e["reason"] for e in imp.exceptions] == ["BIFURCATION_MISSING"] and "2023-24" in imp.exceptions[0]["field"]


def test_credit_of_the_minimum_tax_by_year(new_return, next_year, preparer):
    comp = new_return("FIRM")
    ComputationRow.objects.create(computation=comp, sheet_node=SheetNode.objects.get(ay=AY, key="biz_profit"), value=D(1000000), source="MANUAL")
    put(comp, "min_tax_credit", {"items": [{"ay_origin": "2009-10", "available": "40000", "amount": "0"}, {"ay_origin": "2020-21", "available": "90000", "amount": "50000"}, {"ay_origin": "2024-25", "available": "30000", "amount": "30000"}]})
    r = run(comp)
    assert r.total("min_tax_credit") == D(80000)
    items = {i.key: i for i in rollover.start(comp).items.all()}
    left = {k: (D(i.value), i.dropped) for k, i in items.items() if k.startswith("credit_")}
    assert left == {"credit_2020-21": (D(50000), False), "credit_2024-25": (D(30000), False)} or sum(v for v, d in left.values()) == D(80000), left
    imp = StagedImport.objects.get(kind="ROLLOVER", client=comp.client, status="parsed")
    staging.commit(imp, preparer)
    new = Computation.objects.get(client=comp.client, ay=NEXT)
    got = ScheduleData.objects.get(computation=new, row__sheet_node__key="min_tax_credit").data["items"]
    assert sum(D(i["available"]) for i in got) == sum(v for v, d in left.values() if not d)


def test_a_final_option_decides_next_years_rate(new_return, next_year, preparer, api):
    comp = new_return("DOMESTIC_CO")
    regime_option.record(comp, {"regime": "115BAA", "exercised_on": "2024-10-12", "from_ay": "2024-25"})
    imp = rollover.start(comp)
    assert "Cannot be withdrawn" in imp.items.get(key="option").data["note"]
    staging.commit(imp, preparer)
    new = Computation.objects.get(client=comp.client, ay=NEXT)
    TaxYear.objects.create(ay=NEXT, status="DOMESTIC_CO", regime="new", slab_from=0, rate=25)  # suppose there were another
    with pytest.raises(BusinessRuleError, match="cannot be withdrawn"):
        cs.set_regime(new, "new")
    with pytest.raises(BusinessRuleError):
        regime_option.record(new, {"regime": "115BAA", "state": "withdrawn", "withdrawn_ay": NEXT})
    head = api.get(f"/api/computations/{new.id}").data["computation"]["regime_option"]
    assert head["option"]["exercised_on"] == "2024-10-12" and head["option"]["final"]


def test_an_option_of_an_earlier_year_is_asked_about(make_comp, next_year, firm, client_meera, preparer):
    comp = with_the_past(make_comp("old"))
    new = cs.create_computation(firm, client_meera, NEXT, "new", preparer)  # begun by hand, without last year's data
    asked = [w["message"] for w in cs.recalculate(new)["issues"] if w["code"] == "REG001"]
    assert len(asked) == 1 and "10-IEA" in asked[0] and comp.ay in asked[0]


def test_a_loss_cannot_be_set_off_beyond_its_balance(make_comp):
    comp = make_comp("old")
    with pytest.raises(BusinessRuleError, match="only 10,000"):
        put(comp, "bf_losses", {"items": [{"kind": "business", "ay_origin": "2023-24", "brought_forward": "10000", "amount": "10001"}]})


# ---------------------------------------------------------------- 5, 6, 7. finding things

def all_hits(found):
    return [(g["code"], h) for g in found["groups"] for h in g["hits"]]


def test_e_gratuity_is_found_inside_its_form(make_comp, api):
    comp = make_comp("old")
    block = employer_block(comp)
    cs.save_schedule(comp, block, {"name": "Infosys Ltd", "tan": "BLRI01234A"})
    row = put(comp, "sal_detail", {"s17_1": [{"kind": "basic", "amount": "900000"}, {"kind": "da", "amount": "0"}, {"kind": "gratuity", "detail": {"received": "400000"}}]}, block)
    r = api.get(f"/api/computations/{comp.id}/search?q=gratuity")
    assert r.status_code == 200
    code, hit = next((c, h) for c, h in all_hits(r.data) if c == "forms")
    assert hit["label"] == "Gratuity" and hit["place"]["row_id"] == row.id and hit["place"]["form"]["table"] == "s17_1" and hit["place"]["form"]["index"] == 2
    assert hit["path"][0] == "Employer 1: Infosys Ltd"
    # names and figures too, wherever they are
    assert any("Infosys" in h["text"] or "Infosys" in h["label"] for _, h in all_hits(finder.search(comp, "infosys")))
    assert any(h["place"].get("row_id") for _, h in all_hits(finder.search(comp, "9,00,000")))
    assert finder.search(comp, " ")["total"] == 0


def test_a_way_of_entering_that_is_taken_says_so(make_comp, api):
    """A second way of entering the salary of an employer is only for other months, and the list says so beside it."""
    comp = make_comp("old")
    salaried(comp)
    offered = lambda parent: {o["key"]: o["note"] for i in walk(cs.recalculate(comp)["tree"]) if i["type"] == "picker" and i.get("block_row_id") == parent.id for o in i["options"]}
    first, second = employer_block(comp), cs.add_block(comp, "employer")
    taken, free = offered(first), offered(second)
    assert taken["sal_detail"] == taken["sal_monthly"] == "Only for other months: the salary is already entered as 'Salary: as per Form 16 / Certificate (only for ITR-1 & 4)'."
    assert free["sal_detail"] == free["sal_monthly"] == ""
    found = api.get(f"/api/computations/{comp.id}/search?q=gratuity").data
    assert any("Salaries, allowances and perquisites" in h["path"] and not h["why_not"] for _, h in all_hits(found))


def test_a_firm_is_shown_no_salary_lists(api):
    titles = [x["title"] for x in api.get("/api/reference?status=FIRM").data["lists"]]
    assert titles and not {"Allowances", "Salary Income", "Perquisites"} & set(titles)


def test_hidden_rows_are_found_with_the_reason(make_comp, new_return):
    comp = make_comp("new")
    # the deductions of Chapter VI-A can be entered under both regimes, so they are found with what the regime does to them
    hits = [h for c, h in all_hits(finder.search(comp, "80D")) if c == "offered" and h["label"].startswith("80D:")]
    assert len(hits) == 6 and all("Not allowed under the new regime" in h["note"] and "the old regime" in h["note"] for h in hits)
    assert next(h for _, h in all_hits(finder.search(comp, "80JJAA")))["note"] == ""  # allowed under both
    comp.filing_regime = "old"
    comp.save()
    assert all(not h.get("note") for _, h in all_hits(finder.search(comp, "80D")))
    firm_return = new_return("FIRM")
    hit = next(h for c, h in all_hits(finder.search(firm_return, "family pension")) if c == "absent")
    assert "Never applies to a partnership firm" in hit["why_not"]
    assert any(h["label"].startswith("Director") for _, h in all_hits(finder.search(comp, "director")))


def test_f_where_do_i_enter_this(make_comp, api):
    first = lambda q, **kw: finder.where(q, **kw)["answers"][0]
    a = first("80D parents")
    assert a["label"] == "80D: Health insurance, parents" and a["path"] == ["Deductions under Chapter VI-A"] and a["section"] == "80D"
    assert a["note"] == "Allowed only under the old regime."
    a = first("gratuity")
    assert a["label"] == "Gratuity" and a["path"] == ["Income from Salaries", "Employer", "Salaries, allowances and perquisites", "Salary Income"] and a["section"] == "10(10)"
    assert first("Form 16 TDS")["label"].startswith("TDS / TCS")
    a = first("44AD")
    assert a["section"] == "44AD" and a["path"][0] == "Profits and gains of Business or Profession" and not a.get("why_not")
    assert first("PPF")["label"] == "80C: Public Provident Fund (PPF)" and first("10(13A)")["label"] == "House Rent Allowance" and first("mediclaim")["label"].startswith("80D")
    assert "24(b)" == first("home loan interest")["section"] and first("director")["path"][0] == "ITR Info"
    assert first("80EE")["section"] == first("home loan sanctioned 2016")["section"] == "80EE"  # the special case, when it is asked for
    assert finder.where("xyzzy")["answers"] == []
    # with a return it says how to get there: the row first, if it still has to be picked
    comp = make_comp("old")
    r = api.get(f"/api/where?q=80D parents&computation={comp.id}").data["answers"][0]
    assert r["place"] == {"node_key": "v_d2"} and r["pick"] == ["80D: Health insurance, parents"] and not r["note"]
    row = cs.insert_row(comp, "v_d2")
    r = api.get(f"/api/where?q=80D parents&computation={comp.id}").data["answers"][0]
    assert r["place"]["row_id"] == row.id and r["pick"] == []
    # and into the form behind a row: the box the option stands in
    row = put(comp, "sal_detail", {"allowances": [{"kind": "hra", "received": "120000"}]}, employer_block(comp))
    r = api.get(f"/api/where?q=10(13A)&computation={comp.id}").data["answers"][0]
    assert r["place"]["row_id"] == row.id and r["place"]["form"] == {"table": "allowances", "index": 0, "field": ""} and r["pick"] == []


def test_every_section_word_leads_somewhere(db):
    """A logical key nobody uses is a word that finds nothing."""
    from apps.taxrules.seed_data import SECTION_WORDS
    used = set(SheetNode.objects.filter(ay=AY).values_list("section_ref_key", flat=True))
    known = set(SectionRef.objects.filter(ay=AY).values_list("logical_key", flat=True))
    assert not (used - {""} - known) and not (set(SECTION_WORDS) - used)


def test_lists_are_alphabetical_with_their_sections(api, make_comp):
    for status in statuses.ALL_STATUSES:
        data = api.get(f"/api/reference?status={status}").data
        for x in data["lists"]:
            names = [i["label"].lower() for i in x["items"]]
            if x["key"] == deductions.SLOT:  # Chapter VI-A has an order of its own: that of the list it was given
                assert [i["key"] for i in x["items"]] == [k for k in deductions.OFFERED if k in {i["key"] for i in x["items"]}] and len(names) > 10
            else:
                assert names == sorted(names), (status, x["title"])
            assert all(i["section"] for i in x["items"]), (status, x["title"])
    lists = {x["key"]: x for x in finder.reference()["lists"]}
    assert len(lists["salary_detail.s17_1"]["items"]) == 15 and len(lists["form16.salary"]["items"]) == 4 and len(lists["house_property"]["items"]) == 4
    assert {"salary_detail.allowances", "via_slot", "cg.assets", "os_slot"} <= set(lists)
    # the same in the drop-downs of a return
    comp = make_comp("old")
    for i in walk(cs.recalculate(comp)["tree"]):
        if i["type"] == "picker":
            names = [o["label"].lower() for o in i["options"]]
            own_order = i["key"] == deductions.SLOT
            assert (len(names) > 50 if own_order else names == sorted(names)) and all(o["section"] for o in i["options"])
    offers = cs.schedule_payload(comp, put(comp, "sal_detail", {}, employer_block(comp)))["schema"]["sections"][0]["picker"]["options"]
    assert {o["label"]: o["section"] for o in offers}["Gratuity"] == "10(10)"


def test_a_portal_password_cannot_be_found(make_comp, api, client_meera, settings):
    """The change log, its file, the search and the rest of this stage never hold the saved password, in clear or sealed."""
    from apps.portal.models import PortalCredential
    from cryptography.fernet import Fernet
    from test_stage2 import SECRET
    settings.CAMITRA_CREDENTIAL_KEY = Fernet.generate_key().decode()
    comp = make_comp("old")
    assert api.put(f"/api/clients/{client_meera.id}/credential", {"username": "ABCPM4821K", "password": SECRET}, format="json").status_code == 200
    sealed = PortalCredential.objects.get().sealed_password
    c = f"/api/computations/{comp.id}"
    found = [f"{c}/changes", f"{c}/changes.csv", f"{c}/changes?by=preparer", f"/api/where?q=password&computation={comp.id}", "/api/reference", "/api/pipeline?ay=all", f"/api/pipeline/{comp.id}",
             "/api/settings?scope=firm", f"/api/settings?scope=client&client={client_meera.id}", f"{c}/search?q=password", f"{c}/search?q=portal"]
    for path in found:
        r = api.get(path)
        assert r.status_code == 200 and SECRET not in r.content.decode() and sealed not in r.content.decode(), path
    for secret in (SECRET, sealed):  # asked for by itself: nothing answers
        assert api.get(f"{c}/search", {"q": secret}).data["total"] == 0
    assert SECRET not in str(api.post(f"{c}/carry-forward").data)
