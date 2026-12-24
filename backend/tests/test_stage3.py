"""Stage 3: ITR Info, errors and warnings, challans, form recommendation, filing and what comes after it.
The letters are the acceptance checks of the specification."""
import csv
import datetime as dt
import io
import json
import re
import time
from decimal import Decimal

import pytest
from django.core import mail
from django.core.files.base import ContentFile
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.computation import services as cs
from apps.computation.models import ComputationRow, ScheduleData
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client
from apps.filing import chain, challans, checks, postfiling, schema
from apps.filing.models import Alert, Challan, EReturn, FilingStatus, Intimation, ItrField, ItrInfo, PostFiling
from conftest import add_pension, employer_block, on_itr1, run, salary_route

AY = "2026-27"
D = Decimal
SOFTWARE = "SW12345678"  # tests only: the real number comes from the department
AADHAAR = "234123412346"  # passes the check digit, belongs to nobody
INFO = {"first_name": "Meera", "last_name": "Rao", "flat": "12/3", "area": "Jayanagar", "city": "Bengaluru", "state": "15", "pin": "560041", "mobile": "9876543210", "email": "meera@example.com",
        "second_address": False, "verifier_name": "Meera Rao", "father_name": "Suresh Rao", "verifier_pan": "ABCPM4821K", "place": "Bengaluru", "representative": False, "seventh_proviso": False,
        "pass_through": False, "partner_in_firm": False, "unlisted_shares": False, "director": False, "esop_deferred": False, "foreign_assets": False,
        "banks": [{"ifsc": "SBIN0001234", "bank": "State Bank of India", "account": "12345678901", "type": "SB", "refund": True}]}


@pytest.fixture
def api(preparer):
    c = APIClient()
    c.force_authenticate(preparer)
    return c


@pytest.fixture
def software_id(settings):
    settings.CAMITRA_SOFTWARE_ID = SOFTWARE


def put(comp, key, data, block=None):
    row = ComputationRow.objects.filter(computation=comp, sheet_node__key=key, parent_row=block).first()
    if row is None:
        try:
            row = cs.insert_row(comp, key, block.id if block else None)
        except BusinessRuleError:  # a row that always stands on the sheet
            row = cs.get_schedule_row(comp, None, key, block.id if block else None)
    cs.save_schedule(comp, row, data)
    return row


def answer(comp, **changes):
    ItrInfo.objects.update_or_create(computation=comp, defaults={"answers": {**INFO, **changes}})


def salaried(comp, salary="1200000", tds="150000"):
    """The common return: one employer, salary from the Form 16, tax deducted."""
    block = employer_block(comp)
    cs.save_schedule(comp, block, {"name": "Infosys Ltd", "tan": "BLRI01234A", "employer_category": "other"})
    put(comp, "sal_form16", {"salary": [{"kind": "s17_1", "amount": salary}]}, block)
    cs.set_row_value(comp, "tds_salary", block, D(tds))
    answer(comp)
    return block


def everything(comp):
    """A return under the old regime that uses most of ITR-1."""
    block = salaried(comp, "2400000", "300000")
    put(comp, "sal_form16", {"salary": [{"kind": "s17_1", "amount": "2400000"}], "exemptions": [{"kind": "hra", "amount": "180000"}], "hra_received": "300000", "rent_paid": "300000", "basic": "1200000",
                             "da": "0", "city": "metro", "landlord_pan": "ABCPK1234L", "tds": "300000"}, block)
    cs.set_row_value(comp, "pt_employer", block, D(2400))
    own = cs.insert_row(comp, "sop")
    cs.save_schedule(comp, own, {"address": "Flat 4, Lake View", "city": "Bengaluru", "state": "15", "pin": "560034", "owner": "SE"})
    put(comp, "sop_interest", {"loans": [{"kind": "acquisition", "lender": "HDFC Bank", "lender_kind": "B", "account": "HL-778", "sanctioned_on": "2019-06-01", "loan": "4000000", "outstanding": "3100000", "interest": "150000"}],
                               "completed_on": "2020-03-31"}, own)
    let = cs.insert_row(comp, "letout")
    cs.save_schedule(comp, let, {"address": "2/605, Raj Building", "city": "Mysuru", "state": "15", "pin": "570001", "owner": "SE", "tenant_name": "K Mohan", "tenant_pan": "ABCPT1234M"})
    put(comp, "lo_gav", {"items": [{"kind": "actual_rent", "amount": "240000"}]}, let)
    put(comp, "os_bank_interest", {"items": [{"kind": "savings", "bank": "HDFC", "account": "1", "amount": "7000"}, {"kind": "fd", "bank": "SBI", "account": "2", "amount": "42000"}]})
    put(comp, "os_dividends", {"items": [{"kind": "domestic", "company": "ITC Ltd", "amount": "9000", "received_on": "2025-08-10"}]})
    put(comp, "d_80c", {"items": [{"kind": "ppf", "description": "PPF-001", "amount": "90000"}, {"kind": "lic", "description": "LIC-887", "amount": "80000"}]})
    put(comp, "d_80ccd1b", {"items": [{"pran": "110012345678", "paid_on": "2025-09-01", "amount": "50000"}]})
    put(comp, "d_80d", {"items": [{"kind": "self_premium", "insurer": "Star Health", "policy": "SH-1", "amount": "21000"}, {"kind": "preventive", "whom": "self", "amount": "3000"},
                                  {"kind": "parents_premium", "insurer": "Star Health", "policy": "SH-2", "amount": "30000"}], "parents_senior": True})
    put(comp, "d_80g", {"donations": [{"kind": "50_limit", "donee": "Akshaya Trust", "donee_pan": "AAATA1234B", "address": "12 Temple Road", "city": "Bengaluru", "state": "15", "pin": "560010", "mode": "bank",
                                       "amount": "20000", "reference": "UTR99887766", "ifsc": "SBIN0001234"}]})
    put(comp, "tds_tcs", {"entries": [{"tan": "MUMS12345B", "name": "State Bank of India", "section": "194A", "income": "42000", "tds": "4200", "claimed": "4200"}]})
    put(comp, "ltcg_112a", {"scrips": [{"kind": "equity", "name": "Infosys", "acquired": "2020-05-01", "transferred": "2025-08-01", "sale": "150000", "cost": "90000"}]})
    return comp


def approve(comp, reviewer):
    cs.change_status(comp, "review", comp.prepared_by)
    return cs.change_status(comp, "approved", reviewer, open_warnings_seen=True)


def approved(comp, reviewer, **kw):
    salaried(comp, **kw)
    return approve(comp, reviewer)


def filed(comp, reviewer, method="AADHAAR_OTP", on=dt.date(2026, 7, 20), ack="123456789012345", **kw):
    approved(comp, reviewer, **kw)
    return chain.file_return(comp, comp.prepared_by, method, on, ack)


def lists(comp):
    return cs.recalculate(comp)["checks"]


# ---------------------------------------------------------------- the e-return itself

def test_a_return_that_uses_most_of_itr1_has_no_error(make_comp):
    comp = everything(make_comp("old"))
    found = lists(comp)
    assert [(e["path"], e["serial"], e["error"], e["value"]) for e in found["errors"]] == []
    assert cs.recalculate(comp)["computation"]["form_choice"]["recommended"] == "ITR-1"


def test_figures_shared_by_two_forms_are_not_lost(make_comp):
    """TDS and professional tax are boxes of the employer form and of the Form 16 form: each opens with what is there."""
    comp = make_comp("old")
    block = employer_block(comp)
    form16 = salary_route(comp, "sal_form16", block)
    cs.save_schedule(comp, form16, {"salary": [{"kind": "s17_1", "amount": "1200000"}], "tds": "110000", "ded_16iii": "2400"}, source="F16")
    opened = cs.schedule_payload(comp, block)["data"]
    assert (opened["tds_salary"], opened["pt_paid"]) == ("110000", "2400")
    cs.save_schedule(comp, block, {**opened, "name": "Infosys Ltd", "employer_category": "other", "tds_salary": "120000"})
    assert run(comp).total("tds_tcs") == D(120000) and run(comp).total("tax_on_employment") == D(2400)
    opened = cs.schedule_payload(comp, ComputationRow.objects.get(pk=form16.pk))["data"]
    assert opened["tds"] == "120000"
    cs.save_schedule(comp, form16, {**opened, "tds": "0"})  # emptied by a person
    assert run(comp).total("tds_tcs") == 0
    cs.save_schedule(comp, form16, {**opened, "ded_16iii": "0"}, source="F16")  # a document that does not say it changes nothing
    assert run(comp).total("tax_on_employment") == D(2400)


def test_file_agrees_with_the_sheet(make_comp, reviewer, software_id):
    comp = approve(everything(make_comp("old")), reviewer)
    made = chain.make_ereturn(comp, "AADHAAR_OTP", AADHAAR)
    itr = json.loads(made["content"])["ITR"]["ITR1"]
    r = run(comp)
    assert itr["ITR1_IncomeDeductions"]["TotalIncome"] == r.total("total_income") and itr["TaxPaid"]["BalTaxPayable"] == r.total("balance_payable")
    assert itr["TaxPaid"]["TaxesPaid"]["TDS"] == r.total("tds_tcs") == 304200 and itr["TDSonSalaries"]["TotalTDSonSalaries"] == 300000
    assert itr["PersonalInfo"]["AadhaarCardNo"] == AADHAAR and itr["CreationInfo"]["SWCreatedBy"] == SOFTWARE
    kept = EReturn.objects.get(computation=comp)
    assert kept.sha256 == made["sha256"] and kept.figures["total_income"] == format(r.total("total_income"), "f")
    assert AADHAAR not in json.dumps([list(AuditLog.objects.values("old_value", "new_value", "note")), kept.figures, kept.file_name], default=str)  # the full number is not kept


def test_nothing_wrong_becomes_a_file(make_comp, reviewer, software_id, settings, api):
    comp = make_comp()
    salaried(comp)
    answer(comp, pin="0123")
    url = f"/api/computations/{comp.id}/ereturn"
    assert api.get(url).data["ready"] is False
    r = api.post(url, {"verification": "DSC"}, format="json")
    assert r.status_code == 400 and r.data["code"] == "held_back" and [e["path"] for e in r.data["errors"]] == ["ITR1>PersonalInfo>Address>PinCode"]
    answer(comp)
    assert api.post(url, {"verification": "DSC"}, format="json").data["code"] == "not_approved"
    approve(comp, reviewer)
    assert api.post(url, {}, format="json").data["code"] == "verification"  # how it will be verified is settled first
    comp.client.aadhaar_masked = "XXXX XXXX 2346"
    comp.client.save()
    assert api.post(url, {"verification": "DSC"}, format="json").data["code"] == "aadhaar"
    assert api.post(url, {"verification": "DSC", "aadhaar": "999941057058"}, format="json").data["code"] == "aadhaar"  # valid, but someone else's
    settings.CAMITRA_SOFTWARE_ID = ""
    assert api.post(url, {"verification": "DSC", "aadhaar": AADHAAR}, format="json").data["code"] == "no_software_id"
    settings.CAMITRA_SOFTWARE_ID = SOFTWARE
    r = api.post(url, {"verification": "DSC", "aadhaar": AADHAAR}, format="json")
    assert r.status_code == 200 and r.data["file_name"] == "ABCPM4821K_ITR-1_AY2026-27.json" and api.get(url).data == {"ready": True, "blockers": []}
    assert EReturn.objects.count() == 1


# ---------------------------------------------------------------- ITR Info and the form (a)

def test_a_flags_belong_to_the_return_and_block_itr1(make_comp, reviewer, api):
    comp = make_comp()
    salaried(comp)
    choice = lambda: cs.recalculate(comp)["computation"]["form_choice"]
    assert (choice()["recommended"], choice()["chosen"]) == ("ITR-1", False)
    url = f"/api/computations/{comp.id}"
    assert not {f.name for f in Client._meta.fields} & {"is_director_in_company", "holds_unlisted_equity_shares", "has_foreign_income_or_assets"}
    for flag in ("director", "unlisted_shares", "foreign_assets", "esop_deferred", "pass_through", "partner_in_firm"):
        r = api.put(f"{url}/itr-info", {"answers": {flag: True}}, format="json")
        assert r.status_code == 200, r.data
        assert choice()["recommended"] in ("ITR-2", "ITR-3") and choice()["reasons"]
        r = api.patch(url, {"itr_form": "ITR-1"}, format="json")  # the others stay selectable ...
        assert r.data["computation"]["form_choice"]["chosen"] is True
        assert [i["code"] for i in r.data["issues"] if i["severity"] == "error" and not i["resolved"]] == ["ITR003"]  # ... but it cannot be filed on it
        assert api.post(f"{url}/ereturn", {"verification": "DSC"}, format="json").data["code"] == "held_back"
        comp.refresh_from_db()
        cs.change_status(comp, "review", comp.prepared_by)
        with pytest.raises(BusinessRuleError) as exc:
            cs.change_status(comp, "approved", reviewer, open_warnings_seen=True)
        assert exc.value.code == "has_errors"
        cs.change_status(comp, "draft", comp.prepared_by)
        api.put(f"{url}/itr-info", {"answers": {flag: False}}, format="json")
        api.patch(url, {"itr_form": ""}, format="json")
        comp.refresh_from_db()
    assert choice()["recommended"] == "ITR-1"
    assert r.status_code == 200 and api.patch(url, {"itr_form": "ITR-7"}, format="json").status_code == 400


def test_filed_return_keeps_its_own_answers(make_comp, reviewer, client_meera):
    comp = filed(make_comp(), reviewer)
    client_meera.refresh_from_db()
    client_meera.mobile = "9000000000"
    client_meera.save()
    assert comp.itr_info.answers["mobile"] == "9876543210"
    with pytest.raises(BusinessRuleError):
        from apps.filing import info
        info.save(comp, "ITR-1", {"director": True})
    revised = cs.create_next_return(comp, "139(5)", comp.prepared_by)
    assert revised.itr_info.answers["place"] == "Bengaluru"


def test_questions_come_from_a_table_by_year_and_form(make_comp, api):
    comp = make_comp()
    url = f"/api/computations/{comp.id}/itr-info"
    r = api.get(url).data
    labels = [f["label"] for g in r["groups"] for s in g["sections"] for f in s["fields"]]
    assert [g["title"] for g in r["groups"]] == ["Basic info", "ITR filing info", "Income related info", "Other info", "Foreign assets"]
    assert "Other Forms filed" in labels and "Tax deferred on Sweat Equity Shares / Securities - B/F from PY" in labels
    ItrField.objects.filter(ay=AY, form="ITR-1", key="other_forms").delete()  # a year whose form does not ask it
    ItrField.objects.create(ay=AY, form="ITR-1", key="new_question", position=999, group="Other info", label="A question of a later year", kind="bool")
    labels = [f["label"] for g in api.get(url).data["groups"] for s in g["sections"] for f in s["fields"]]
    assert "Other Forms filed" not in labels and labels[-1] == "A question of a later year" or "A question of a later year" in labels
    assert api.put(url, {"answers": {"new_question": True}}, format="json").status_code == 200
    assert api.put(url, {"answers": {"pan": "X"}}, format="json").status_code == 400  # shown, not asked


def test_scope_line_is_printed(make_comp):
    line = cs.recalculate(make_comp())["computation"]["scope_line"]
    assert line.startswith("For Resident Individual having Income only from Salary")


# ---------------------------------------------------------------- errors and warnings (b, c)

def test_b_every_error_has_a_path_and_an_index_inside_a_block(make_comp):
    comp = make_comp()
    salaried(comp)
    put(comp, "tds_tcs", {"entries": [{"tan": f"MUMS1234{n}B", "name": f"Bank {n}", "section": "194A", "income": "100", "tds": "10", "claimed": "10"} for n in range(3)] +
                                     [{"tan": "", "name": "Bank without a TAN", "section": "194A", "income": "100", "tds": "10", "claimed": "10"}]})
    put(comp, "os_bank_interest", {"items": [{"kind": "fd", "bank": "SBI", "account": "2", "amount": "400"}]})
    answer(comp, banks=[{**INFO["banks"][0]}, {**INFO["banks"][0], "ifsc": "BAD", "account": "99", "refund": False}])
    found = lists(comp)["errors"]
    got = {(e["path"].split(">", 1)[1], e["serial"], e["error"]) for e in found}
    assert ("TDSonOthThanSals>TDSonOthThanSal>EmployerOrDeductorOrCollectDetl>TAN", "4", "Is blank.") in got
    assert any(p.endswith("AddtnlBankDetails>IFSCCode") and n == "2" for p, n, _ in got)
    assert all(e["path"].startswith("ITR1>") and e["item"] and e["error"] and e["place"] for e in found)
    tan = next(e for e in found if e["item"] == "TAN")
    assert tan["place"]["form"] == {"table": "entries", "index": 3, "field": "tan"}  # opens the fourth row of the TDS form
    assert next(e for e in found if e["item"] == "IFSC")["place"] == {"info": "banks", "index": 1, "field": "ifsc"} and next(e for e in found if e["item"] == "IFSC")["value"] == "BAD"


def test_c_a_warning_is_dismissed_by_a_named_user_with_a_reason_and_stays(make_comp, api):
    comp = make_comp()
    salaried(comp)
    url = f"/api/computations/{comp.id}"
    w = next(x for x in lists(comp)["warnings"] if x["code"] == "SAL009")
    assert all(x["message"].rstrip().endswith(("?", ".")) for x in lists(comp)["warnings"])
    assert api.post(f"{url}/issues/{w['id']}/acknowledge", {}, format="json").status_code == 400
    assert api.post(f"{url}/issues/{w['id']}/acknowledge", {"note": "Form 16 seen on the portal"}, format="json").status_code == 200
    after = next(x for x in lists(comp)["warnings"] if x["id"] == w["id"])
    assert after["acknowledged"] and after["acknowledged_by"] == "prep" and after["acknowledgement_note"] == "Form 16 seen on the portal"
    rows = list(csv.reader(io.StringIO(api.get(f"{url}/checks.csv?list=warnings").content.decode("utf-8-sig"))))
    assert ["SAL009", w["message"], *rows[1][2:3], "prep", "Form 16 seen on the portal"] in rows or any(x[0] == "SAL009" and x[3:] == ["prep", "Form 16 seen on the portal"] for x in rows)
    head = next(csv.reader(io.StringIO(api.get(f"{url}/checks.csv?list=errors").content.decode("utf-8-sig"))))
    assert head == ["Path", "Item", "Description", "Sl. No. of repetitive items", "Error", "Existing Value"]


def test_export_does_not_carry_formulas():
    text = checks.as_csv("errors", {"errors": [{"path": "p", "item": "i", "description": "", "serial": "", "error": "e", "value": "=HYPERLINK(1)"}]})
    assert "'=HYPERLINK(1)" in text


def test_schema_patterns_are_quick_and_unchanged():
    """Two patterns of the department's schema never end in this language on some texts. Their replacements mean the same."""
    import itertools
    raw = {p for p in re.findall(r'"pattern"\s*:\s*"((?:[^"\\]|\\.)*)"', (schema.FOLDER / "ITR-1_2026-27.schema.json").read_text(encoding="utf-8"))}
    texts = ["1" * 40, "a" * 40 + "!", "a.b" * 12 + "@", "0" * 30 + "x", " " * 40, "A1" * 20 + "#"]
    for p in {json.loads(f'"{p}"') for p in raw}:
        quick = re.compile(schema.SAME_BUT_FAST.get(p, p), re.A)
        began = time.perf_counter()
        for t in texts:
            quick.fullmatch(t)
        assert time.perf_counter() - began < 0.5, p
    for p, q in schema.SAME_BUT_FAST.items():
        slow, quick = re.compile(p, re.A), re.compile(q, re.A)
        for size in range(6):
            for t in itertools.product("0a1.@-", repeat=size):
                t = "".join(t)
                assert bool(slow.fullmatch(t)) == bool(quick.fullmatch(t)), (p, t)
