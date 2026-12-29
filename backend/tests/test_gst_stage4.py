"""GST Stage 4G, by its acceptance checks (a) to (n), with the rules they rest on: the way of a return to the portal,
what is kept of it, deletion, reset, amendments, payments."""
import datetime as dt
import io
import json
import zipfile
from decimal import Decimal as D

import pytest
from django.contrib.contenttypes.models import ContentType  # noqa: F401  (loads the apps before the models below)
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.gst import amend, entries, figures, history, kept, lifecycle, pay, registrations, rules, screens, services, settings as ways
from apps.gst.adapters import Answer, Failure, gstn_json
from apps.gst.models import (BY_HAND, COMPLETED, DATA_ENTERED, DELETING, EDITED, FILED, IN_PROGRESS, NOT_SENT, NOTHING, PROCESSED, QUEUED, READY, REPORT_ASKED, REPORT_READY, SENT, SUMMARY, UPLOADED, VALIDATED,
                             WITH_ERROR, GstChallan, GstConsumerSale, GstDocument, GstFilingRule, GstInvoice, GstKeptFile, GstPortalRequest, GstReturn)

from pdf_maker import make_pdf
from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, key, make_reg, number_for, portal, signed_in  # noqa: F401
from test_gst_stage1 import add, lines, opened, type_in

pytestmark = pytest.mark.django_db
OTHER = number_for("29", "AAACR5055K")
OCT, NOV, DEC = DAY(2025, 10, 1), DAY(2025, 11, 1), DAY(2025, 12, 1)
ARN = "AA291025123456A"
SET_OFF = "Once the Set-off Liability is done, modification of the return is not allowed."
CANNOT_REVERSE = "these can NOT be reversed"


@pytest.fixture
def chief(reviewer):
    return api_of(reviewer)


def documents(api, ret):
    """Documents issued: from May 2025 no GSTR-1 with sales goes without that table (6G, D11), so whoever prepares it fills it."""
    now = GstReturn.objects.get(pk=ret.pk)
    if now.form != "GSTR1" or not rules.applies("documents_needed", now.period_end) or now.lock() or GstDocument.objects.filter(ret=now).exists():
        return
    if any(model.objects.filter(ret=now).exists() for model in entries.tables_of(now)):
        add(api, now, "DOC", nature="1", from_no="A1", to_no="A1", total=1)


def step(api, ret, name, expect=200, files=None, papers=True, **data):
    if papers and name in ("validate", "upload"):
        documents(api, ret)
    url = f"/api/gst/returns/{ret.id}/filing/{name}"
    r = api.post(url, {**data, **(files or {})}, format="multipart") if files else api.post(url, data, format="json")
    assert r.status_code == expect, r.data
    return r.data


def where(api, ret):
    r = api.get(f"/api/gst/returns/{ret.id}/filing")
    assert r.status_code == 200, r.data
    return r.data


def button(api, ret):
    """The one button of the return on the screen of its GSTIN: (state, step, label)."""
    held = api.get(f"/api/gst/registrations/{ret.registration_id}/screen?on={ret.period_end.isoformat()}").data
    form = next(f for f in held["forms"] if f["return"] == ret.id)
    steps = [a for a in form["actions"] if a["code"] == "step"]
    assert len(steps) == 1  # one button, never two
    return form["filing"]["state"], steps[0]["step"], steps[0]["label"]


def sale(api, ret, no="A1", rate=18, value=1000, day=None, gstin=CUSTOMER, **more):
    return add(api, ret, "B2B", doc_no=no, counterparty_gstin=gstin, doc_date=(day or ret.period_start + dt.timedelta(days=2)).isoformat(), gst_rate=rate, taxable_value=value, **more)


def upload(name: str, raw: bytes, kind="application/octet-stream"):
    return {"file": SimpleUploadedFile(name, raw, content_type=kind)}


def to_processed(api, ret, reference="R1"):
    """Validate, make the file, and enter that the portal took everything."""
    assert step(api, ret, "validate")["done"]["ok"]
    step(api, ret, "upload")
    return step(api, ret, "answer", reference=reference, status=PROCESSED)


def file_it(api, chief, ret, day=None, arn=ARN):
    """From wherever it is to FILED, by hand."""
    ret.refresh_from_db()
    if ret.state in (NOTHING, DATA_ENTERED, VALIDATED):
        to_processed(api, ret)
    step(api, ret, "summary")
    step(chief, ret, "ready")
    return step(api, ret, "file", filed_on=(day or ret.period_end + dt.timedelta(days=5)).isoformat(), arn=arn, understood=True)


def records(ret, kind):
    return list(GstKeptFile.objects.filter(ret=ret, kind=kind).order_by("id"))


def zipped(report: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("error_report.json", json.dumps(report))
    return out.getvalue()


# ---------------------------------------------------------------- (a) nine states, one button

def test_a_gstr1_goes_through_all_nine_states_and_the_button_names_each_step(make_reg, api, chief):
    ret = opened(make_reg(), day=OCT)
    assert button(api, ret) == ("", "validate", "Validate")
    sale(api, ret)
    assert button(api, ret) == (DATA_ENTERED, "validate", "Validate")
    assert step(api, ret, "validate")["filing"]["state"] == VALIDATED and button(api, ret) == (VALIDATED, "upload", "e-Return Upload")
    done = step(api, ret, "upload")
    assert done["filing"]["state"] == UPLOADED and done["filing"]["by_hand"] and button(api, ret) == (UPLOADED, "answer", "Enter the portal's answer")
    assert step(api, ret, "answer", reference="LAPN-77", status=IN_PROGRESS)["filing"]["state"] == IN_PROGRESS and button(api, ret)[1:] == ("answer", "Enter the portal's answer")
    assert step(api, ret, "answer", status=PROCESSED)["filing"]["state"] == PROCESSED and button(api, ret) == (PROCESSED, "summary", "Generate summary")
    assert GstInvoice.objects.get().portal_state == SENT
    assert step(api, ret, "summary")["filing"]["state"] == SUMMARY and button(api, ret) == (SUMMARY, "ready", "Mark ready to file")
    assert "Only a reviewer or partner" in step(api, ret, "ready", expect=403)["detail"]  # the review is somebody else's
    assert step(chief, ret, "ready", note="Agrees with the portal")["filing"]["state"] == READY and button(api, ret) == (READY, "file", "File")
    step(api, ret, "file", filed_on="2025-11-10", arn=ARN, understood=True)
    assert button(api, ret) == (FILED, "copy", "Attach the filed return")
    done = step(api, ret, "copy", files=upload("GSTR1.pdf", make_pdf([f"GSTR-1 {ret.registration.gstin} ARN {ARN}"]), "application/pdf"))
    assert done["filing"]["state"] == COMPLETED and button(api, ret) == (COMPLETED, "", "Completed")
    said = list(AuditLog.objects.filter(action="gst_state", record_id=str(ret.id)).order_by("id").values_list("new_value", flat=True))
    assert said == ["Data entered", "Validated here", "Uploaded", "In progress on the portal", "Processed", "Summary generated", "Ready to file", "Filed", "Completed"]
    numbered = [(s["no"], s["label"]) for s in where(api, ret)["steps"]]
    assert numbered[:2] == [(1, "Validate"), (2, "e-Return Upload")] and (5, "File") in numbered  # numbered as in the menu


def test_a_gstr3b_has_save_epay_setoff_and_file(make_reg, api, chief):
    ret = opened(make_reg(), "GSTR3B", OCT)
    type_in(api, ret, "OUT", **{"3.1(a).value": 1000, "3.1(a).cgst": 90, "3.1(a).sgst": 90})
    assert button(api, ret) == (DATA_ENTERED, "validate", "Validate")
    step(api, ret, "validate")
    assert button(api, ret) == (VALIDATED, "upload", "e-Return Upload")  # the name of the action in the brief of 27-12-2026, 6G B3
    step(api, ret, "upload")
    step(api, ret, "answer", reference="R3B", status=PROCESSED)
    step(api, ret, "summary")
    step(chief, ret, "ready")
    assert button(api, ret) == (READY, "epay", "e-Pay")  # 180 is still to be paid in cash
    assert step(api, ret, "setoff", expect=400, understood=True)["code"] == "shortfall"
    made = api.post(f"/api/gst/registrations/{ret.registration_id}/challans", {"kind": "PMT06", "ret": ret.id}, format="json").data
    assert D(made["total"]) > 180  # with the interest for the delay
    r = api.post(f"/api/gst/challans/{made['id']}", {"cpin": "25102900001234", "bsr_code": "HDFC0000123", "paid_on": "2025-11-18", "serial_no": "HDFC25110000456", "paid_amount": str(made["total"])}, format="json")
    assert r.status_code == 200 and r.data["is_paid"], r.data
    assert button(api, ret) == (READY, "setoff", "Set-off")
    assert [c["notice"] for c in where(api, ret)["compared"]] == ["DRC-01B"]  # no GSTR-1 stands behind this tax: said where it can still be changed
    step(api, ret, "setoff", understood=True, reference="DC2910250001234")
    assert button(api, ret) == (READY, "file", "File")
    step(api, ret, "file", filed_on="2025-11-20", arn=ARN)
    assert button(api, ret) == (FILED, "copy", "Attach the filed return")


def test_a_change_after_the_checks_sets_the_return_back(make_reg, api, chief):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret)
    to_processed(api, ret)
    step(api, ret, "summary")
    step(chief, ret, "ready")
    sale(api, ret, "A2")  # what was reviewed was the return as it was then
    assert button(api, ret) == (DATA_ENTERED, "validate", "Validate")
    ret.refresh_from_db()
    assert (ret.ready_at, ret.ready_by, ret.summary_at, ret.validated_at) == (None, None, None, None)
    assert step(api, ret, "summary", expect=400)["code"] == "wrong_step"


def test_other_forms_keep_record_as_filed(make_reg, api):
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    held = api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-12-31").data
    codes = {f["form"]: [a["code"] for a in f["actions"]] for f in held["forms"]}
    assert "step" not in [c for of in codes.values() for c in of] and "file" in codes["CMP08"]


# ---------------------------------------------------------------- (b) validate here first

def test_b_a_number_filed_in_an_earlier_period_is_found_before_upload(make_reg, api, chief):
    reg = make_reg()
    first = opened(reg, day=OCT)
    sale(api, first, "INV-7")
    file_it(api, chief, first, DAY(2025, 11, 10))
    ret = opened(reg, day=NOV)
    sale(api, ret, "INV-7", gstin=OTHER)
    sale(api, ret, "INV-8")
    done = step(api, ret, "validate")["done"]
    assert not done["ok"] and done["message"] == "Validation failed! The errors are exported and kept open. Please correct the errors and then re-generate the return."
    [error] = done["errors"]
    assert "INV-7 is used already in GSTR-1 Oct 2025, filed on 10-11-2025" in error["text"] and error["code"] == "used_before" and "amendment" in error["do"]
    record = GstKeptFile.objects.get(pk=done["kept"])
    assert record.kind == GstKeptFile.VALIDATION and record.content["columns"] == ["Schedule", "Row", "Error", "What to do"] and "INV-7" in record.content["rows"][0][2]
    assert [k["id"] for k in where(api, ret)["unseen"]] == [record.id]  # the screen opens it by itself
    assert button(api, ret) == (DATA_ENTERED, "validate", "Validate")
    refused = step(api, ret, "upload", expect=400)  # and nothing goes out, whoever asks
    assert refused["code"] == "validation" and "INV-7" in refused["detail"] and refused["kept"] == record.id and not GstPortalRequest.objects.filter(ret=ret).exists()
    assert len(records(ret, GstKeptFile.VALIDATION)) == 1  # the same errors, not looked at yet: not a second record
    assert api.get(f"/api/gst/kept/{record.id}/excel").status_code == 200
    assert api.post(f"/api/gst/kept/{record.id}").data["seen"] and where(api, ret)["unseen"] == []


def test_b_a_nil_return_passes_and_says_so(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    done = step(api, ret, "validate")["done"]
    assert done["ok"] and "nil return" in done["warnings"][0]["text"]
    assert step(api, ret, "upload")["done"]["nothing"] and button(api, ret) == (PROCESSED, "summary", "Generate summary")


# ---------------------------------------------------------------- (c) the lock

def test_c_a_return_with_an_outstanding_upload_is_read_only(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    row = sale(api, ret)["done"]["row_id"]
    step(api, ret, "validate")
    step(api, ret, "upload")
    held = where(api, ret)
    assert held["waiting"] and held["lock"]["code"] == "waiting" and "portal" in held["lock"]["reason"] and held["next"]["request"]
    for refused in (api.post(f"/api/gst/returns/{ret.id}/schedules/B2B", {"grid": "B2B", "values": {"doc_no": "A2", "counterparty_gstin": CUSTOMER, "doc_date": "2025-10-03", "gst_rate": 18, "taxable_value": 5}}, format="json"),
                    api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row}/1", {"grid": "B2B", "values": {"taxable_value": 900}}, format="json"),
                    api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{row}/1?grid=B2B"),
                    api.post(f"/api/gst/returns/{ret.id}/filing/validate", {}, format="json")):
        assert refused.status_code in (400, 409, 423) and "portal" in refused.data["detail"], refused.data
    assert GstInvoice.objects.get().lines.get().taxable_value == 1000
    screen = api.get(f"/api/gst/registrations/{ret.registration_id}/screen?on=2025-10-31").data
    assert next(f for f in screen["forms"] if f["return"] == ret.id)["lock"]["code"] == "waiting"
    step(api, ret, "answer", reference="R1", status=PROCESSED)  # the answer lands: open again
    assert where(api, ret)["lock"] is None
    assert api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row}/1", {"grid": "B2B", "values": {"taxable_value": 900}}, format="json").status_code == 200


def test_c_a_connection_is_asked_by_the_scheduled_check_not_by_the_preparer(make_reg, api, portal, settings):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret)
    signed_in(ret.registration)
    portal.plays(upload=Answer(QUEUED, "R1"), look=[Answer(IN_PROGRESS, "R1"), Answer(PROCESSED, "R1")])
    done = step(api, ret, "upload")  # validated on the way: it cannot be gone round
    assert done["done"]["status"] == QUEUED and not where(api, ret)["by_hand"] and button(api, ret) == (UPLOADED, "check", "Check status")
    GstPortalRequest.objects.update(poll_after=None)
    assert services.poll()["checked"] == 1 and button(api, ret)[0] == IN_PROGRESS
    GstPortalRequest.objects.update(poll_after=None)
    assert services.poll()["finished"] == 1 and button(api, ret) == (PROCESSED, "summary", "Generate summary") and where(api, ret)["lock"] is None


# ---------------------------------------------------------------- (d) the error report, (e) history

def test_d_processed_with_error_asks_for_the_report_and_opens_it(make_reg, api, portal):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    sale(api, ret, "A2", gstin=OTHER)
    signed_in(ret.registration)
    report = {"error_report": {"b2b": [{"ctin": OTHER, "error_cd": "RET191", "error_msg": "GSTIN is cancelled", "inv": [{"inum": "A2", "idt": "03-10-2025"}]}]}}
    portal.plays(upload=Answer(QUEUED, "R1"), look=Answer(WITH_ERROR, "R1"), ask_error_report=Answer(REPORT_ASKED, "R1"),
                 error_report=[Answer(REPORT_ASKED, "R1"), Answer(REPORT_READY, "R1", report, [Failure("GSTIN is cancelled (RET191)", "B2B", f"A2 / {OTHER} / 2025-10-03")], file=zipped(report), file_name="R1.zip")])
    req = step(api, ret, "upload")["done"]
    check = f"/api/gst/requests/{req['id']}/check"
    assert api.post(check).data["done"]["status"] == REPORT_ASKED  # failed, and the report is asked for at once
    assert where(api, ret)["history"][0]["report_state"] == "Report requested" and where(api, ret)["lock"]["code"] == "waiting" and button(api, ret)[2] == "Get the error report"
    GstPortalRequest.objects.update(poll_after=None)
    assert services.poll()["checked"] == 1 and where(api, ret)["lock"]["code"] == "waiting"  # not ready yet: asked again later, by itself
    GstPortalRequest.objects.update(poll_after=None)
    assert services.poll()["finished"] == 1
    held = where(api, ret)
    assert held["state"] == WITH_ERROR and held["lock"] is None and held["history"][0]["report_state"] == "Report ready"
    [record] = records(ret, GstKeptFile.ERROR_REPORT)
    assert [k["id"] for k in held["unseen"]] == [record.id] and held["next"]["code"] == "report" and held["next"]["kept"] == record.id
    shown = api.get(f"/api/gst/kept/{record.id}").data
    assert shown["columns"] == ["Schedule", "Row", "Customer", "Error of the portal"] and len(shown["lines"]) == 1
    assert "A2" in shown["lines"][0][1] and shown["lines"][0][3] == "GSTIN is cancelled (RET191)" and "2 other rows" in shown["notes"][0]  # an invoice, and the line of the documents issued
    original = api.get(f"/api/gst/kept/{record.id}/file")
    assert original.status_code == 200 and original.content[:2] == b"PK" and json.loads(zipfile.ZipFile(io.BytesIO(original.content)).read("error_report.json")) == report
    assert dict(GstInvoice.objects.values_list("doc_no", "portal_state")) == {"A1": SENT, "A2": NOT_SENT} and GstInvoice.objects.get(doc_no="A2").portal_error == "GSTIN is cancelled (RET191)"


def test_d_by_hand_the_report_is_three_steps_too(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    sale(api, ret, "A2", gstin=OTHER)
    step(api, ret, "validate")
    step(api, ret, "upload")
    assert "Reference id" in step(api, ret, "answer", expect=400, status=WITH_ERROR)["detail"]
    step(api, ret, "answer", reference="R9", status=WITH_ERROR)
    assert where(api, ret)["history"][0]["report_state"] == "Failed: the report is not asked for yet" and where(api, ret)["lock"]["code"] == "waiting"
    step(api, ret, "answer", report_asked=True)
    assert where(api, ret)["history"][0]["report_state"] == "Report requested"
    assert step(api, ret, "answer", expect=400, files=upload("x.zip", b"not a zip"))["code"] == "not_a_report"
    report = {"error_report": {"b2b": [{"ctin": OTHER, "error_cd": "RET191", "error_msg": "GSTIN is cancelled", "inv": [{"inum": "A2", "idt": "03-10-2025"}]}]}}
    held = step(api, ret, "answer", files=upload("R9.zip", zipped(report)))["filing"]
    assert held["state"] == WITH_ERROR and held["lock"] is None and held["history"][0]["report_state"] == "Report ready"
    [record] = records(ret, GstKeptFile.ERROR_REPORT)
    assert "A2" in record.content["rows"][0][1] and "GSTIN is cancelled" in record.content["rows"][0][3] and bytes(record.raw)[:2] == b"PK"
    assert dict(GstInvoice.objects.values_list("doc_no", "portal_state")) == {"A1": SENT, "A2": NOT_SENT}


def test_e_every_attempt_has_its_own_line_status_and_report(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    sale(api, ret, "A2", gstin=OTHER)
    step(api, ret, "validate")
    step(api, ret, "upload")
    step(api, ret, "answer", reference="R1", status=WITH_ERROR)
    report = {"error_report": {"b2b": [{"ctin": OTHER, "error_cd": "RET191", "error_msg": "GSTIN is cancelled", "inv": [{"inum": "A2", "idt": "03-10-2025"}]}]}}
    step(api, ret, "answer", files=upload("R1.zip", zipped(report)))
    row = GstInvoice.objects.get(doc_no="A2")
    assert api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1", {"grid": "B2B", "values": {"taxable_value": 900}}, format="json").status_code == 200
    to_processed(api, ret, "R2")
    first, second = reversed(where(api, ret)["history"])
    assert (first["reference"], first["status"], second["reference"], second["status"]) == ("R1", REPORT_READY, "R2", PROCESSED)
    assert first["error_report"] and second["error_report"] is None and first["file"] != second["file"] and (first["rows"], second["rows"]) == (3, 1)  # two invoices and the line of the documents issued
    assert [a["status"] for a in first["attempts"]] == [QUEUED, WITH_ERROR, REPORT_READY] and [a["status"] for a in second["attempts"]][-1] == PROCESSED
    assert all(a["at"] and a["step"] for a in first["attempts"])  # date, time and what was done, for each


def test_an_upload_that_is_given_up_frees_the_return(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret)
    step(api, ret, "validate")
    req = step(api, ret, "upload")["done"]["request"]
    r = api.post(f"/api/gst/requests/{req['id']}", {"note": "The file was never uploaded"}, format="json")
    assert r.status_code == 200, r.data
    held = where(api, ret)
    assert held["state"] == DATA_ENTERED and held["lock"] is None and held["history"][0]["given_up"] == "The file was never uploaded"


# ---------------------------------------------------------------- (f) deletion

def test_f_a_row_on_the_portal_is_marked_and_goes_when_the_portal_confirms(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sent = sale(api, ret, "A1")["done"]["row_id"]
    to_processed(api, ret, "R1")
    local = sale(api, ret, "A2", gstin=OTHER)["done"]["row_id"]
    done = api.post(f"/api/gst/returns/{ret.id}/schedules/B2B/delete", {"grid": "B2B", "rows": [sent, local]}, format="json")  # one confirmation for the set
    assert done.status_code == 200 and (done.data["done"]["deleted"], done.data["done"]["marked"]) == (1, 1)
    held = {r["row_id"]: r for r in done.data["blocks"][0]["rows"]}
    assert list(held) == [sent] and held[sent]["action"] == "Delete" and GstInvoice.objects.get().portal_state == DELETING  # it stays, marked
    [gone] = records(ret, GstKeptFile.DELETED_ROWS)
    assert gone.id == done.data["done"]["kept"] and "A2" in gone.content["rows"][0][1] and gone.seen_at is None
    api.post(f"/api/gst/kept/{gone.id}")
    step(api, ret, "validate")
    made = step(api, ret, "upload")["done"]
    sent_file = json.loads(bytes(GstKeptFile.objects.get(pk=made["file"]["id"]).raw))
    assert sent_file["b2b"][0]["inv"][0]["flag"] == "D" and GstInvoice.objects.get().portal_state == DELETING  # sent, not yet confirmed: still here
    step(api, ret, "answer", reference="R2", status=PROCESSED)
    assert not GstInvoice.objects.exists()
    record = records(ret, GstKeptFile.DELETED_ROWS)[-1]
    assert record.id != gone.id and "A1" in record.content["rows"][0][1] and [k["id"] for k in where(api, ret)["unseen"]] == [record.id]  # exported, and opened


def test_f_a_deletion_the_portal_refuses_stays_marked(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sent = sale(api, ret, "A1")["done"]["row_id"]
    to_processed(api, ret, "R1")
    api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{sent}/1?grid=B2B")
    step(api, ret, "validate")
    step(api, ret, "upload")
    step(api, ret, "answer", reference="R2", status=WITH_ERROR)
    report = {"error_report": {"b2b": [{"ctin": CUSTOMER, "error_cd": "RET13509", "error_msg": "Invoice is locked", "inv": [{"inum": "A1", "idt": "03-10-2025"}]}]}}
    step(api, ret, "answer", files=upload("R2.zip", zipped(report)))
    row = GstInvoice.objects.get()
    assert row.portal_state == DELETING and "Invoice is locked" in row.portal_error and not records(ret, GstKeptFile.DELETED_ROWS)  # here never ahead of the portal


def test_f_one_row_that_is_only_here_is_gone_and_recorded(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    row = sale(api, ret, "A1")["done"]["row_id"]
    done = api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{row}/1?grid=B2B").data["done"]
    assert done["deleted"] == 1 and not GstInvoice.objects.exists()
    record = GstKeptFile.objects.get(pk=done["kept"])
    assert record.kind == GstKeptFile.DELETED_ROWS and record.content["rows"][0][5:7] == ["18", "1000.00"] and where(api, ret)["unseen"] == []
    with pytest.raises(PermissionError):
        record.title = "x"
        record.save()


# ---------------------------------------------------------------- (g) reset

PORTAL_FILE = {"gstin": "", "fp": "102025", "b2b": [{"ctin": CUSTOMER, "inv": [
    {"inum": "A1", "idt": "03-10-2025", "val": 1180, "pos": "29", "itms": [{"num": 1, "itm_det": {"rt": 18, "txval": 1000, "camt": 90, "samt": 90}}]},
    {"inum": "E-55", "idt": "04-10-2025", "val": 590, "pos": "29", "irn": "a" * 64, "irngendate": "04-10-2025", "itms": [{"num": 1, "itm_det": {"rt": 18, "txval": 500, "camt": 45, "samt": 45}}]}]}]}


def test_g_a_reset_stores_what_the_portal_holds_before_anything_is_destroyed(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    to_processed(api, ret, "R1")
    sale(api, ret, "A2", gstin=OTHER)
    held = where(api, ret)["reset"]
    assert held["can"] and held["captured"] is None and "does not enter them again" in held["warning"]
    wanted = {"understood": True, "done_on_portal": True, "keep": "clear"}
    assert step(api, ret, "reset", expect=400, **wanted)["code"] == "capture_first" and GstInvoice.objects.count() == 2  # nothing is touched
    other = {**PORTAL_FILE, "gstin": OTHER}
    assert step(api, ret, "capture", expect=400, files=upload("p.json", json.dumps(other).encode()))["code"] == "other_gstin"
    mine = {**PORTAL_FILE, "gstin": ret.registration.gstin}
    captured = step(api, ret, "capture", files=upload("returns_R1.json", json.dumps(mine).encode()))["done"]["kept"]
    record = GstKeptFile.objects.get(pk=captured)
    assert record.kind == GstKeptFile.RESET_CAPTURE and json.loads(bytes(record.raw)) == mine and record.content["facts"] == [["Lines", 2], ["With an IRN (e-invoices)", 1]]
    assert [line[1] for line in record.content["rows"]] == ["A1", "E-55"] and record.content["rows"][1][-1] == "a" * 64  # the e-invoice nobody here ever typed
    assert step(api, ret, "reset", expect=400, done_on_portal=True, keep="clear")["code"] == "confirm"
    assert step(api, ret, "reset", expect=400, understood=True, done_on_portal=True)["code"] == "choose"
    assert step(api, ret, "reset", expect=400, understood=True, keep="clear")["code"] == "portal_first" and GstInvoice.objects.count() == 2
    done = step(api, ret, "reset", **wanted)
    cleared = GstKeptFile.objects.get(pk=done["done"]["kept"])
    assert not GstInvoice.objects.exists() and done["done"]["captured"] == captured and "1 e-invoice" in done["done"]["note"]
    assert cleared.kind == GstKeptFile.RESET_CLEARED and {line[1].split(" / ")[0] for line in cleared.content["rows"]} == {"A1", "A2", "Invoices for outward supply"} and bytes(cleared.raw)[:2] == b"PK"  # with the Excel file
    assert [k["id"] for k in done["filing"]["unseen"]] == [captured, cleared.id] and done["filing"]["state"] == DATA_ENTERED
    back = api.post(f"/api/gst/registrations/{ret.registration_id}/imports", {"form": "GSTR1", "on": "2025-10-31", "kind": "GST_EXCEL", "origin": "FILE", "files": [SimpleUploadedFile(cleared.raw_name, bytes(cleared.raw))]}, format="multipart")
    assert back.status_code == 201, back.data  # and that file goes back in through the same import
    assert api.get(f"/api/gst/imports/{back.data['id']}").data["going"]["new"] == 3  # two invoices and the line of the documents issued


def test_g_after_a_reset_the_rows_can_stay_to_be_sent_again(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    to_processed(api, ret, "R1")
    step(api, ret, "capture", files=upload("p.json", json.dumps({**PORTAL_FILE, "gstin": ret.registration.gstin}).encode()))
    done = step(api, ret, "reset", understood=True, done_on_portal=True, keep="rows")["done"]
    row = GstInvoice.objects.get()
    assert done["kept_rows"] and (row.portal_state, row.portal_reference, row.shade) == (NOT_SENT, "", "white") and records(ret, GstKeptFile.RESET_CLEARED)
    assert step(api, ret, "reset", expect=400, understood=True, done_on_portal=True, keep="rows")["code"] == "capture_first"  # what was stored is of before that reset


# ---------------------------------------------------------------- (h) where there is no way back

def test_h_gstr1_warns_at_filing_and_gstr3b_at_the_set_off(make_reg, api, chief):
    reg = make_reg()
    sales, summary = opened(reg, day=OCT), opened(reg, "GSTR3B", OCT)
    assert [(r.form, r.no_return_at) for r in GstFilingRule.objects.filter(form__in=("GSTR1", "GSTR3B", "GSTR9", "GSTR9C")).order_by("form")] == [("GSTR1", "FILE"), ("GSTR3B", "SET_OFF"), ("GSTR9", "SET_OFF"), ("GSTR9C", "ALWAYS")]
    sale(api, sales)
    to_processed(api, sales)
    step(api, sales, "summary")
    step(chief, sales, "ready")
    asked = step(api, sales, "file", expect=400, filed_on="2025-11-10", arn=ARN)
    assert asked["code"] == "confirm" and asked["step"] == "file" and "nothing in it can be changed" in " ".join(asked["words"]) and GstReturn.objects.get(pk=sales.pk).filed_on is None
    assert "Acknowledgement No." in step(api, sales, "file", expect=400, filed_on="2025-11-10", understood=True)["detail"]
    step(api, sales, "file", filed_on="2025-11-10", arn=ARN, understood=True)

    type_in(api, summary, "OUT", **{"3.1(a).value": 1000})
    to_processed(api, summary, "R3B")
    assert where(api, summary)["goes"]["replaces"] and "replaces what is saved on the portal" in where(api, summary)["goes"]["said"]
    step(api, summary, "summary")
    step(chief, summary, "ready")
    assert step(api, summary, "file", expect=400, filed_on="2025-11-20", arn=ARN)["code"] == "set_off_first"
    asked = step(api, summary, "setoff", expect=400)
    assert asked["code"] == "confirm" and asked["step"] == "setoff" and asked["words"][0] == SET_OFF and CANNOT_REVERSE in asked["words"][1] and "Electronic Cash ledger" in asked["words"][1]
    assert GstReturn.objects.get(pk=summary.pk).set_off_at is None
    step(api, summary, "setoff", understood=True)
    held = where(api, summary)
    assert held["lock"]["code"] == "set_off" and SET_OFF in held["lock"]["reason"] and held["next"]["label"] == "File"
    r = api.post(f"/api/gst/returns/{summary.id}/forms/OUT", {"key": "3.1(a).value", "value": 5}, format="json")
    assert r.status_code in (400, 409, 423) and SET_OFF in r.data["detail"]  # before filing, and already closed
    assert "Only a reviewer" in step(api, summary, "undo-setoff", expect=403, reason="Entered by mistake")["detail"]
    assert "Say why" in step(chief, summary, "undo-setoff", expect=400)["detail"]
    step(chief, summary, "undo-setoff", reason="Entered here by mistake")
    assert where(api, summary)["lock"] is None
    step(api, summary, "setoff", understood=True)
    step(api, summary, "file", filed_on="2025-11-20", arn="AB291025654321B")  # no second warning: the point of no return was the set-off
    assert GstReturn.objects.get(pk=summary.pk).state == FILED


def test_h_an_upload_says_what_it_does_to_what_the_portal_has(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret, "A1")
    step(api, ret, "validate")
    assert where(api, ret)["goes"] == {**where(api, ret)["goes"], "new": 2, "changed": 0, "delete": 0, "on_portal": 0, "said": "", "tables": ["Documents issued"]}  # the invoice and the line of the documents issued
    step(api, ret, "upload")
    step(api, ret, "answer", reference="R1", status=PROCESSED)
    sale(api, ret, "A2", gstin=OTHER)
    step(api, ret, "validate")
    goes = where(api, ret)["goes"]
    assert (goes["new"], goes["on_portal"], goes["replaces"], goes["tables"]) == (1, 2, False, []) and "The portal keeps every other row" in goes["said"]


# ---------------------------------------------------------------- (i) (j) (k) amendments of documents

def with_amendments(api, ret):
    """Ticks 'Make Amendments to return of earlier tax periods' for every table: their two columns come."""
    from apps.gst import grid
    r = api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": grid.all_keys(ret.form)}, format="json")
    assert r.status_code == 200, r.data


def three_rates(api, ret, no="M1"):
    sale(api, ret, no, 18, 1000)
    add(api, ret, "B2B", doc_no=no, counterparty_gstin=CUSTOMER, gst_rate=5, taxable_value=200)
    add(api, ret, "B2B", doc_no=no, counterparty_gstin=CUSTOMER, gst_rate=12, taxable_value=300)
    return GstInvoice.objects.get(ret=ret, doc_no=no)


@pytest.fixture
def filed_october(make_reg, api, chief):
    """GSTR-1 of October with one invoice at three rates, filed."""
    reg = make_reg()
    first = opened(reg, day=OCT)
    original = three_rates(api, first)
    file_it(api, chief, first, DAY(2025, 11, 10))
    return reg, first, original


def amended(api, ret, value=1200, **more):
    with_amendments(api, ret)
    return add(api, ret, "B2B", original_no="M1", original_date="2025-10-03", doc_no="M1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=value, **more)


def rates(row):
    return {f"{x.gst_rate.normalize():f}": x.taxable_value for x in row.lines.all()}


def test_the_two_columns_come_with_the_tick_of_their_table(filed_october, api):
    reg, _, _ = filed_october
    ret = opened(reg, day=NOV)
    form = next(f for f in api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-11-30").data["forms"] if f["return"] == ret.id)
    ticks = [c for c in form["choice"] if c["group"] == "Make Amendments to return of earlier tax periods"]
    assert [c["key"] for c in ticks] == ["AMEND_B2B", "AMEND_SEZ", "AMEND_B2CL", "AMEND_B2C", "AMEND_CDNR", "AMEND_CDNUR", "AMEND_EXP", "AMEND_ADV", "AMEND_ECO"] and not any(c["on"] for c in ticks)  # nine of them: 6G, D12
    names = lambda key: [c["name"] for c in api.get(f"/api/gst/returns/{ret.id}/schedules/{key}").data["blocks"][0]["columns"]]  # noqa: E731
    keys = [c["key"] for c in form["choice"] if c["on"]]
    assert "original_no" not in names("B2B") and "original_period" not in names("B2C")
    api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": [*keys, "AMEND_B2B"]}, format="json")
    assert names("B2B")[-2:] == ["original_no", "original_date"] and "original_no" not in names("CDNR") and "original_period" not in names("B2C")  # one grid, two columns more
    api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": [*keys, "AMEND_B2C"]}, format="json")
    assert names("B2C")[-1] == "original_period" and "original_no" not in names("B2B")  # Stage 7G, F5: one column. The state is that of the row, unless another one is given


def test_i_amending_one_rate_brings_in_every_rate_of_the_invoice(filed_october, api):
    reg, first, original = filed_october
    ret = opened(reg, day=NOV)
    done = amended(api, ret)["done"]
    row = GstInvoice.objects.get(pk=done["row_id"])
    assert row.amends_id == original.id and row.is_amendment and rates(row) == {"18": 1200, "5": 200, "12": 300}  # the other two were not typed
    assert row.invoice_value == D("1200") * D("1.18") + D(210) + D(336) and done["line_no"] == 1  # the rate that was typed is the line it replaces
    shown = api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data["blocks"][0]["rows"]
    assert len(shown) == 3 and all(r["amendment"] and r["values"]["original_no"] == "M1" for r in shown)
    again = api.get(f"/api/gst/returns/{first.id}/schedules/B2B").data["blocks"][0]["rows"]
    assert {r["amended_in"] for r in again} == {"Amended in GSTR-1 Nov 2025"}
    # in the totals an amendment counts with the difference: 200 more at 18%
    from apps.gst import sums
    assert sums.outward([ret])["3.1(a)"]["value"] == 200 and sums.outward([ret])["3.1(a)"]["cgst"] == 18
    # and through the picker: the same, with nothing typed
    GstInvoice.objects.filter(pk=row.pk).delete()
    found = api.get(f"/api/gst/returns/{ret.id}/originals?table=B2B&q=m1").data["rows"]
    assert [(f["name"].split(" / ")[0], f["rates"], f["can"]) for f in found] == [("M1", ["18%", "5%", "12%"], True)] or sorted(found[0]["rates"]) == ["12%", "18%", "5%"]
    made = api.post(f"/api/gst/returns/{ret.id}/amend", {"table": "B2B", "original": found[0]["original"]}, format="json")
    assert made.status_code == 201 and made.data["rates"] == 3


def test_i_the_file_for_the_portal_has_it_in_the_amendment_table(filed_october, api):
    reg, _, _ = filed_october
    ret = opened(reg, day=NOV)
    amended(api, ret)
    step(api, ret, "validate")
    made = step(api, ret, "upload")["done"]
    sent = json.loads(bytes(GstKeptFile.objects.get(pk=made["file"]["id"]).raw))
    assert "b2b" not in sent and sent["b2ba"][0]["ctin"] == CUSTOMER
    invoice = sent["b2ba"][0]["inv"][0]
    assert (invoice["oinum"], invoice["oidt"], invoice["inum"]) == ("M1", "03-10-2025", "M1") and sorted(i["itm_det"]["rt"] for i in invoice["itms"]) == [5, 12, 18]  # the whole document, not a difference
    assert where(api, ret)["amendments"] == 1


def test_j_an_amendment_that_leaves_a_rate_out_blocks_filing(filed_october, api, chief):
    reg, _, _ = filed_october
    ret = opened(reg, day=NOV)
    row = amended(api, ret)["done"]["row_id"]
    gone = next(i for i, x in enumerate(GstInvoice.objects.get(pk=row).lines.all(), 1) if x.gst_rate == 5)
    assert api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{row}/{gone}?grid=B2B").status_code == 200
    assert rates(GstInvoice.objects.get(pk=row)) == {"18": 1200, "12": 300}
    found = step(api, ret, "validate")["done"]
    assert not found["ok"] and found["errors"][0]["code"] == "amendment_incomplete"
    assert "the line at 5%, taxable value Rs 200" in found["errors"][0]["text"] and "is not restated" in found["errors"][0]["text"] and "taxable value of 0" in found["errors"][0]["do"]
    assert step(api, ret, "upload", expect=400)["code"] == "validation"
    # whichever way filing is reached, it is refused: not a warning
    GstReturn.objects.filter(pk=ret.pk).update(state=READY)
    blocked = step(api, ret, "file", expect=400, filed_on="2025-12-10", arn=ARN, understood=True)
    assert blocked["code"] == "amendment_incomplete" and "cannot be filed" in blocked["detail"] and "5%" in blocked["detail"] and GstReturn.objects.get(pk=ret.pk).filed_on is None
    r = api.post(f"/api/gst/returns/{ret.id}/filed", {"filed_on": "2025-12-10", "arn": ARN}, format="json")
    assert r.status_code == 400 and r.data["code"] == "amendment_incomplete"
    GstReturn.objects.filter(pk=ret.pk).update(state=SUMMARY)
    assert step(chief, ret, "ready", expect=400)["code"] == "amendment_incomplete"
    # withdrawn on purpose: entered with 0, and then it is complete
    GstReturn.objects.filter(pk=ret.pk).update(state=DATA_ENTERED)
    add(api, ret, "B2B", doc_no="M1", counterparty_gstin=CUSTOMER, gst_rate=5, taxable_value=0)
    assert amend.check(ret) == [] and step(api, ret, "validate")["done"]["ok"]


def test_k_an_invoice_is_amended_once_ever(filed_october, api, chief):
    reg, _, _ = filed_october
    ret = opened(reg, day=NOV)
    first = amended(api, ret)["done"]["row_id"]
    with_amendments(api, ret)
    twice = add(api, ret, "B2B", expect=400, original_no="M1", original_date="2025-10-03", doc_no="M1-R", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=5)
    assert twice["code"] == "amended_once" and "amended in this return already" in twice["detail"]
    file_it(api, chief, ret, DAY(2025, 12, 10), "AA291125123456B")
    later = opened(reg, day=DEC)
    with_amendments(api, later)
    again = add(api, later, "B2B", expect=400, original_no="M1", original_date="2025-10-03", doc_no="M1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=900)
    assert again["code"] == "amended_once" and "was amended already, in GSTR-1 Nov 2025, filed on 10-12-2025" in again["detail"]
    assert "If a return is filed making amendments to the invoice of an earlier tax period, further modification on such invoice is not allowed." in again["detail"]
    found = api.get(f"/api/gst/returns/{later.id}/originals?table=B2B").data["rows"]
    by_return = {f["in"]: f for f in found}
    assert not by_return["GSTR-1 Oct 2025"]["can"] and "Amended in GSTR-1 Nov 2025 already" in by_return["GSTR-1 Oct 2025"]["why"]
    assert not by_return["GSTR-1 Nov 2025"]["can"] and "itself an amendment" in by_return["GSTR-1 Nov 2025"]["why"]  # nor the amendment itself
    assert api.post(f"/api/gst/returns/{later.id}/amend", {"table": "B2B", "original": by_return["GSTR-1 Oct 2025"]["original"]}, format="json").data["code"] == "amended_once"
    assert GstInvoice.objects.get(pk=first).amends.doc_no == "M1"


def test_the_original_key_must_match_what_was_filed(filed_october, api, reviewer):
    reg, first, _ = filed_october
    ret = opened(reg, day=NOV)
    with_amendments(api, ret)
    typo = add(api, ret, "B2B", expect=400, original_no="M-1", original_date="2025-10-03", doc_no="M1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=5)
    assert typo["code"] == "no_original" and "must match the filed record exactly" in typo["detail"] and "GSTR-1 Oct 2025" in typo["detail"]
    other_day = add(api, ret, "B2B", expect=400, original_no="M1", original_date="2025-10-04", doc_no="M1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=5)
    assert other_day["code"] == "no_original"
    late = add(api, ret, "B2B", expect=400, original_no="M1", original_date="2025-10-03", doc_no="M1", counterparty_gstin=CUSTOMER, doc_date="2025-11-02", gst_rate=18, taxable_value=5)
    assert late["code"] == "revised_date"
    sale(api, ret, "N1")
    own = add(api, ret, "B2B", expect=400, original_no="N1", original_date="2025-11-03", doc_no="N1-R", counterparty_gstin=CUSTOMER, doc_date="2025-11-03", gst_rate=18, taxable_value=5)
    assert own["code"] == "not_filed_yet"
    # an original of before this software: allowed, and said
    old = add(api, ret, "B2B", original_no="OLD-9", original_date="2024-01-15", doc_no="OLD-9", counterparty_gstin=CUSTOMER, doc_date="2024-01-15", gst_rate=18, taxable_value=700)
    assert any("is not kept here" in w for w in old["done"]["warnings"])
    assert any("is not kept here" in w["text"] for w in step(api, ret, "validate")["done"]["warnings"])
    # and what is amended cannot be taken from under the amendment
    row = amended(api, ret)["done"]["row_id"]
    with pytest.raises(BusinessRuleError, match="are amended in GSTR-1 Nov 2025"):
        screens.not_filed(GstReturn.objects.get(pk=first.pk), reviewer, "Wrong month")
    assert GstInvoice.objects.get(pk=row).amends_id


# ---------------------------------------------------------------- (l) B2C (others): state and period

def test_l_b2c_is_amended_by_state_and_period(make_reg, api, chief):
    reg = make_reg()
    first = opened(reg, day=OCT)
    add(api, first, "B2C", place_of_supply="27", gst_rate=18, taxable_value=500)
    add(api, first, "B2C", place_of_supply="27", gst_rate=5, taxable_value=200)
    add(api, first, "B2C", place_of_supply="29", gst_rate=18, taxable_value=900)
    file_it(api, chief, first, DAY(2025, 11, 10))
    ret = opened(reg, day=NOV)
    with_amendments(api, ret)
    shown = api.get(f"/api/gst/returns/{ret.id}/schedules/B2C").data
    columns = {c["name"]: c for c in shown["blocks"][0]["columns"]}
    assert "original_no" not in columns and columns["original_period"]["kind"] == "period" and "original_state" not in columns  # no invoice number anywhere
    periods = shown["lists"]["periods"]
    assert [p["label"] for p in periods] == ["Oct-25", "Sep-25", "Aug-25", "Jul-25", "Jun-25", "May-25", "Apr-25"]  # Stage 7G, DD-17: every month that can still be amended, not only those kept here
    done = add(api, ret, "B2C", original_period=periods[0]["value"], original_state="27", place_of_supply="27", gst_rate=18, taxable_value=450)["done"]
    row = GstConsumerSale.objects.get(pk=done["row_id"])
    assert (row.original_from, row.original_to, row.original_state) == (DAY(2025, 10, 1), DAY(2025, 10, 31), "27") and rates(row) == {"18": 450, "5": 200}  # every rate of that state and month
    assert "Original Period and Original State of supply: enter both" in add(api, ret, "B2C", expect=400, original_period=periods[0]["value"], original_state="", place_of_supply="29", gst_rate=18, taxable_value=1)["detail"]
    nothing = add(api, ret, "B2C", expect=400, original_period=periods[0]["value"], original_state="33", place_of_supply="33", gst_rate=18, taxable_value=1)
    assert nothing["code"] == "no_original" and "Nothing was filed under B2C (others) for Tamil Nadu" in nothing["detail"]
    found = api.get(f"/api/gst/returns/{ret.id}/originals?table=B2C").data["rows"]
    by_state = {f["name"]: f for f in found}
    assert {n: f["can"] for n, f in by_state.items()} == {"Karnataka": True, "Maharashtra": False} and "this return" in by_state["Maharashtra"]["why"] and by_state["Maharashtra"]["rates"] == ["5%", "18%"]
    step(api, ret, "validate")
    sent = json.loads(bytes(GstKeptFile.objects.get(pk=step(api, ret, "upload")["done"]["file"]["id"]).raw))
    assert "b2cs" not in sent and {(x["omon"], x["pos"]) for x in sent["b2csa"]} == {("102025", "27")} and sorted(i["rt"] for x in sent["b2csa"] for i in x["itms"]) == [5, 18]
    assert amend.tick_of(GstConsumerSale(ret=ret)) == "AMEND_B2C" and amend.tick_of(GstInvoice(ret=ret, supply_type="R")) == "AMEND_B2B" and amend.tick_of(GstInvoice(ret=ret, supply_type="SEWP")) == "AMEND_SEZ"


def test_l_a_rate_of_the_state_left_out_blocks_too(make_reg, api, chief):
    reg = make_reg()
    first = opened(reg, day=OCT)
    add(api, first, "B2C", place_of_supply="27", gst_rate=18, taxable_value=500)
    add(api, first, "B2C", place_of_supply="27", gst_rate=5, taxable_value=200)
    file_it(api, chief, first, DAY(2025, 11, 10))
    ret = opened(reg, day=NOV)
    with_amendments(api, ret)
    period = api.get(f"/api/gst/returns/{ret.id}/schedules/B2C").data["lists"]["periods"][0]["value"]
    row = add(api, ret, "B2C", original_period=period, original_state="27", place_of_supply="27", gst_rate=18, taxable_value=450)["done"]["row_id"]
    gone = next(i for i, x in enumerate(GstConsumerSale.objects.get(pk=row).lines.all(), 1) if x.gst_rate == 5)
    api.delete(f"/api/gst/returns/{ret.id}/schedules/B2C/{row}/{gone}?grid=B2C")
    [error] = amend.check(ret)
    assert error["code"] == "amendment_incomplete" and "B2C (others) of Maharashtra, Oct 2025" in error["text"] and "5%" in error["text"]


# ---------------------------------------------------------------- filed in the wrong table: two amendments, one operation

def test_a_document_filed_in_the_wrong_table_is_moved_in_one_go(make_reg, api, chief):
    reg = make_reg()
    first = opened(reg, day=OCT)
    wrong = add(api, first, "B2CL", doc_no="L-1", counterparty_name="Raj Traders", doc_date="2025-10-05", place_of_supply="27", gst_rate=18, taxable_value=300000)["done"]["row_id"]
    file_it(api, chief, first, DAY(2025, 11, 10))
    ret = opened(reg, day=NOV)
    buyer = number_for("27", "AAACR5055K")
    made = api.post(f"/api/gst/returns/{ret.id}/amend", {"from_table": "B2CL", "to_table": "B2B", "row": wrong, "document": {"counterparty_gstin": buyer}}, format="json")
    assert made.status_code == 201, made.data
    out = PortalRowOf("B2CL").objects.get(ret=ret)
    into = GstInvoice.objects.get(ret=ret)
    assert out.is_amendment and out.amends_id == wrong and [x.taxable_value for x in out.lines.all()] == [0] and out.invoice_value == 0  # taken out of the table it was filed in
    assert (into.doc_no, into.counterparty_gstin, into.doc_date, rates(into)) == ("L-1", buyer, DAY(2025, 10, 5), {"18": 300000}) and not into.is_amendment  # and into the one it belongs in
    assert out.correction and out.correction == into.correction and out.correction.startswith("B2CL>B2B:")
    assert amend.check(ret) == [] and step(api, ret, "validate")["done"]["ok"]  # the same number twice is the same document here
    api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{into.id}/1?grid=B2B")  # one half forgotten
    [error] = amend.check(ret)
    assert error["code"] == "correction_half" and "the new entry in B2B" in error["text"] and not step(api, ret, "validate")["done"]["ok"]


def PortalRowOf(code):
    return entries.table(code)


# ---------------------------------------------------------------- GSTR-1A: GSTR-1 of the same period, before GSTR-3B

def on_screen(api, reg, form="GSTR1A", on="2025-10-31"):
    return next(f for f in api.get(f"/api/gst/registrations/{reg.id}/screen?on={on}").data["forms"] if f["form"] == form)


def test_gstr1a_opens_with_a_filed_gstr1_and_closes_with_gstr3b(make_reg, api, chief):
    reg = make_reg()
    assert on_screen(api, reg)["start"]["can"] and "GSTR-1 Oct 2025 is not filed yet" in on_screen(api, reg)["early"] and not on_screen(api, reg)["actions"]  # Stage 7G, A5: the box can always be ticked
    first, one = opened(reg, day=OCT), opened(reg, "GSTR1A", OCT)
    row = sale(api, one, "N0")["done"]["row_id"]  # it can be prepared before; only its check and upload wait
    api.delete(f"/api/gst/returns/{one.id}/schedules/B2B/{row}/1?grid=B2B")
    step_of = lambda: on_screen(api, reg)["actions"][0]  # noqa: E731
    assert (step_of()["label"], step_of()["enabled"]) == ("Validate", False) and "is not filed yet" in step_of()["why"]
    sale(api, first)
    file_it(api, chief, first, DAY(2025, 11, 10))
    assert one.lock() is None and step_of()["enabled"]
    # the ticks for amendments are on from the start, under a heading of their own
    ticks = [c for c in on_screen(api, reg)["choice"] if c["group"]]
    assert {c["group"] for c in ticks} == {"Correct what GSTR-1 of this period has"} and len(ticks) == 9 and all(c["on"] for c in ticks)
    done = step(api, one, "validate")["done"]
    assert not done["ok"] and "There is no nil GSTR-1A" in done["errors"][0]["text"]
    sale(api, one, "N1", value=700)  # left out of GSTR-1: entered as new
    summary = opened(reg, "GSTR3B", OCT)
    summary.filed_on = DAY(2025, 11, 20)
    summary.save()
    assert one.lock()["code"] == "shut" and "can only be filed before it" in sale(api, one, "N2", expect=400)["detail"]


def test_gstr1a_restates_what_its_own_gstr1_has_and_nothing_else(filed_october, api, chief):
    reg, first, original = filed_october
    november = opened(reg, day=NOV)
    sale(api, november, "N-NOV")
    file_it(api, chief, november, DAY(2025, 12, 10), "AA291125123456B")
    one = opened(reg, "GSTR1A", OCT)
    key = {"original_no": "M1", "original_date": "2025-10-03", "doc_no": "M1", "doc_date": "2025-10-03", "gst_rate": 18, "taxable_value": 1200}
    assert add(api, one, "B2B", expect=400, **key, counterparty_gstin=OTHER)["code"] == "same_customer"
    wrong = add(api, one, "B2B", expect=400, **{**key, "original_no": "N-NOV", "original_date": "2025-11-03", "doc_no": "N-NOV"}, counterparty_gstin=CUSTOMER)
    assert wrong["code"] == "other_period" and "amend it in GSTR-1 of a later period" in wrong["detail"]
    missing = add(api, one, "B2B", expect=400, **{**key, "original_no": "M9"}, counterparty_gstin=CUSTOMER)
    assert missing["code"] == "no_original" and "enter it here without an original" in missing["detail"]
    found = api.get(f"/api/gst/returns/{one.id}/originals?table=B2B").data["rows"]
    assert [f["original"]["original_no"] for f in found] == ["M1"]  # only what its own GSTR-1 has
    done = add(api, one, "B2B", **key, counterparty_gstin=CUSTOMER)["done"]
    row = GstInvoice.objects.get(pk=done["row_id"])
    assert row.amends_id == original.id and rates(row) == {"18": 1200, "5": 200, "12": 300}  # every rate comes in
    # GSTR-3B is told by how much, and does not add it by itself
    summary = opened(reg, "GSTR3B", OCT)
    api.post(f"/api/gst/returns/{summary.id}/options", {"autofill": True}, format="json")
    out = api.get(f"/api/gst/returns/{summary.id}/forms/OUT").data
    note = next(n for n in out["blocks"][0]["notes"] if n.startswith("GSTR-1A Oct 2025"))
    assert "(not filed yet)" in note and "Taxable value + Rs 200" in note and "adjust the rows above" in note and "portal" in note
    assert next(r for r in out["blocks"][0]["rows"] if r["key"] == "3.1(a)")["cells"]["value"]["value"] == "1500.00"
    held = api.get(f"/api/gst/registrations/{reg.id}/comparison?on=2025-10-31").data["tables"][0]
    assert D(str(held["rows"][0]["first"]["value"])) == 1700 and any("With GSTR-1A Oct 2025" in n for n in held["notes"])  # rule 88C: GSTR-1 as amended
    # once ever: not again in GSTR-1 of a later period
    later = opened(reg, day=DEC)
    with_amendments(api, later)
    again = add(api, later, "B2B", expect=400, **key, counterparty_gstin=CUSTOMER)
    assert again["code"] == "amended_once" and "GSTR-1A Oct 2025" in again["detail"]


def test_a_gstr1a_that_is_not_filed_blocks_gstr3b(filed_october, api, chief):
    reg, first, _ = filed_october
    one, summary = opened(reg, "GSTR1A", OCT), opened(reg, "GSTR3B", OCT)
    sale(api, one, "N1", value=700)
    type_in(api, summary, "OUT", **{"3.1(e).value": 10})
    done = step(api, summary, "validate")["done"]
    assert not done["ok"] and any(e["code"] == "open_correction" and "GSTR-1A Oct 2025 has 1 row in it and is not filed" in e["text"] for e in done["errors"])
    refused = api.post(f"/api/gst/returns/{summary.id}/filed", {"filed_on": "2025-11-20", "arn": ARN}, format="json")
    assert refused.status_code == 400 and refused.data["code"] == "open_correction"
    refused = chief.delete(f"/api/gst/returns/{first.id}/filed", {"reason": "x"}, format="json")
    assert refused.status_code == 400 and "corrects this return" in refused.data["detail"]
    # it goes the same nine states, once
    to_processed(api, one, "R1A")
    assert json.loads(bytes(records(one, GstKeptFile.UPLOAD_FILE)[0].raw))["b2b"][0]["inv"][0]["inum"] == "N1"
    step(api, one, "summary")
    step(chief, one, "ready")
    early = step(api, one, "file", expect=400, filed_on="2025-11-10", arn=ARN, understood=True)
    assert "not before 11-11-2025" in early["detail"]
    warned = step(api, one, "file", expect=400, filed_on="2025-11-15", arn=ARN)
    assert warned["code"] == "confirm" and "filed once for a period" in warned["detail"]
    step(api, one, "file", filed_on="2025-11-15", arn=ARN, understood=True)
    one.refresh_from_db()
    assert one.state == FILED and one.lock()["code"] == "filed" and step(api, summary, "validate")["done"]["ok"]
    assert "reset" not in where(api, one)


def test_a_later_amendment_of_b2c_stands_on_what_gstr1a_made_of_it(make_reg, api, chief):
    reg = make_reg()
    first = opened(reg, day=OCT)
    add(api, first, "B2C", place_of_supply="27", gst_rate=18, taxable_value=500)
    add(api, first, "B2C", place_of_supply="29", gst_rate=18, taxable_value=900)
    file_it(api, chief, first, DAY(2025, 11, 10))
    one = opened(reg, "GSTR1A", OCT)
    shown = api.get(f"/api/gst/returns/{one.id}/schedules/B2C").data
    assert [p["label"] for p in shown["lists"]["periods"]] == ["Oct-25"]
    october = shown["lists"]["periods"][0]["value"]
    add(api, one, "B2C", original_period=october, original_state="27", place_of_supply="27", gst_rate=18, taxable_value=450)
    from apps.gst import sums
    assert sums.outward([one], clamp=False)["3.1(a)"]["value"] == -50
    file_it(api, chief, one, DAY(2025, 11, 15), "AA291025123456C")
    ret = opened(reg, day=NOV)
    with_amendments(api, ret)
    found = {f["name"]: D(str(f["value"])) for f in api.get(f"/api/gst/returns/{ret.id}/originals?table=B2C").data["rows"]}
    assert found == {"Maharashtra": 450, "Karnataka": 900}
    done = add(api, ret, "B2C", original_period=october, original_state="27", place_of_supply="27", gst_rate=18, taxable_value=480)
    row = GstConsumerSale.objects.get(pk=done["done"]["row_id"])
    assert [r.ret_id for r in amend.originals_of(row)] == [one.id] and sums.outward([ret])["3.1(a)"]["value"] == 30
    # the year counts each sale once: 900 + 480, not 500 + 450 + 480 as well
    assert history.turnover_in_state(reg, "2025-26") == (D(1380), "returns")


def test_gstr1a_of_a_quarter_corrects_what_went_with_iff(make_reg, api, chief):
    reg = make_reg()
    registrations.set_scheme(reg, "QRMP", DAY(2025, 10, 1))
    iff = opened(reg, "IFF", OCT)
    sale(api, iff, "I1")
    file_it(api, chief, iff, DAY(2025, 11, 12))
    quarter = opened(reg, day=DEC)
    sale(api, quarter, "Q1", day=DAY(2025, 12, 4))
    file_it(api, chief, quarter, DAY(2026, 1, 12), "AA291225123456Q")
    one = opened(reg, "GSTR1A", DEC)
    assert {f["original"]["original_no"] for f in api.get(f"/api/gst/returns/{one.id}/originals?table=B2B").data["rows"]} == {"I1", "Q1"}
    made = api.post(f"/api/gst/returns/{one.id}/amend", {"table": "B2B", "original": {"original_no": "I1", "original_date": "2025-10-03"}}, format="json")
    assert made.status_code == 201, made.data
    assert GstInvoice.objects.get(ret=one).amends.ret_id == iff.id


# ---------------------------------------------------------------- (m) payment

def test_m_a_challan_has_tax_interest_and_fee_apart_and_fills_what_was_paid(make_reg, api, chief):
    ret = opened(make_reg(), "GSTR3B", OCT)
    type_in(api, ret, "OUT", **{"3.1(a).value": 10000, "3.1(a).igst": 900, "3.1(a).cgst": 450, "3.1(a).sgst": 450})
    type_in(api, ret, "SET", **{"6.fee.cgst": 25, "6.fee.sgst": 25})
    n = figures.set_off(figures.Sheet(GstReturn.objects.get(pk=ret.pk)))
    url = f"/api/gst/registrations/{ret.registration_id}/challans"
    draft = api.post(url, {"draft": True, "ret": ret.id}, format="json").data
    by_kind = {r["code"]: r for r in draft["matrix"]["rows"]}
    assert [h["label"] for h in draft["matrix"]["heads"]] == ["IGST", "Central Tax", "State Tax", "Cess"]
    assert (D(by_kind["tax"]["igst"]), D(by_kind["tax"]["cgst"]), D(by_kind["tax"]["sgst"])) == (900, 450, 450) and (D(by_kind["fee"]["cgst"]), D(by_kind["fee"]["sgst"]), D(by_kind["fee"]["igst"])) == (25, 25, 0)
    assert D(by_kind["interest"]["igst"]) == pay._up(n["interest"]["igst"]) > 0 and D(draft["total"]) == sum(D(r["total"]) for r in draft["matrix"]["rows"])  # the figures the return holds apart
    made = api.post(url, {"kind": "PMT06", "ret": ret.id}, format="json")
    assert made.status_code == 201 and made.data["total"] == draft["total"] and not made.data["is_paid"]
    assert api.post(url, {"kind": "PMT06", "ret": ret.id}, format="json").data["code"] == "open_challan"
    one = f"/api/gst/challans/{made.data['id']}"
    paid = {"cpin": "25102900001234", "bsr_code": "0510308", "paid_on": "2025-11-18", "serial_no": "00042", "paid_amount": str(made.data["total"])}
    assert "CPIN" in api.post(one, {**paid, "cpin": "123"}, format="json").data["detail"]
    assert api.post(one, {**paid, "paid_amount": "100"}, format="json").data["code"] == "other_amount"
    done = api.post(one, paid, format="json")
    assert done.status_code == 200 and (done.data["bsr_code"], done.data["serial_no"], done.data["paid_on"], D(done.data["paid_amount"])) == ("0510308", "00042", DAY(2025, 11, 18), D(made.data["total"]))
    now = figures.set_off(figures.Sheet(GstReturn.objects.get(pk=ret.pk)))
    assert now["by_challan"]["igst"] == D(by_kind["tax"]["igst"]) + D(by_kind["interest"]["igst"]) and not any(now["short"].values())  # under its head, so it clears the demand
    form = api.get(f"/api/gst/returns/{ret.id}/forms/SET").data
    row = next(r for b in form["blocks"] for r in b["rows"] if r["label"] == "Paid by challan for this return")
    assert D(row["cells"]["cgst"]["value"]) == now["by_challan"]["cgst"] and not row["cells"]["cgst"]["editable"]
    assert where(api, ret)["payment"]["challans"][0]["cpin"] == "25102900001234" and D(where(api, ret)["payment"]["total"]) == 0
    assert "A payment is not deleted" in api.delete(one).data["detail"]


def test_m_under_qrmp_the_challan_of_the_month_fills_its_paid_row(make_reg, api):
    reg = make_reg(scheme="QRMP")
    ret = opened(reg)
    add(api, ret, "B2C", span="2025-10-01|2025-10-31", place_of_supply="29", gst_rate=18, taxable_value=1000000)
    url, month = f"/api/gst/registrations/{reg.id}/challans", f"/api/gst/registrations/{reg.id}/pmt06?on=2025-10-01"
    assert api.post(url, {"draft": True, "on": "2025-10-31"}, format="json").data["code"] == "no_method"  # the challan is for the sum of the method that is chosen
    assert api.post(month, {"use": "SELF"}, format="json").status_code == 200
    made = api.post(url, {"kind": "PMT06", "on": "2025-10-31"}, format="json")
    assert made.status_code == 201, made.data
    by_kind = {x["code"]: x for x in made.data["matrix"]["rows"]}
    assert (D(by_kind["tax"]["cgst"]), D(by_kind["tax"]["sgst"]), D(by_kind["tax"]["igst"])) == (90000, 90000, 0) and made.data["for"] == "PMT-06 Oct 2025"
    paid = api.post(f"/api/gst/challans/{made.data['id']}", {"cpin": "25102900009999", "bsr_code": "0510308", "paid_on": "2025-11-20", "serial_no": "00077", "paid_amount": str(made.data["total"])}, format="json")
    assert paid.status_code == 200, paid.data
    held = api.get(month).data
    assert (held["challan_no"], str(held["paid_on"]), D(held["amount"])) == ("25102900009999", "2025-11-20", 180000)  # the 'paid' row is the challan's


def test_m_drc03_is_a_voluntary_payment_with_its_cause(make_reg, api):
    reg = make_reg()
    url = f"/api/gst/registrations/{reg.id}/challans"
    listed = api.get(url).data
    assert {"value": "RECONCILIATION", "label": "Liability found in a reconciliation"} in listed["causes"] or len(listed["causes"]) >= 3
    cause = listed["causes"][0]["value"]
    assert "Enter what is paid" in api.post(url, {"kind": "DRC03", "cause": cause, "on": "2025-03-31", "span": "YEAR"}, format="json").data["detail"]
    assert "Cause of payment" in api.post(url, {"kind": "DRC03", "on": "2025-03-31", "breakup": {"igst": {"tax": 100}}}, format="json").data["detail"]
    made = api.post(url, {"kind": "DRC03", "cause": cause, "on": "2025-03-31", "span": "YEAR", "breakup": {"cgst": {"tax": 1000, "interest": 180, "penalty": 100}, "sgst": {"tax": 1000, "interest": 180, "penalty": 100}}, "note": "GSTR-9 table 9"}, format="json")
    assert made.status_code == 201 and D(made.data["total"]) == 2560 and made.data["kind_label"].startswith("DRC-03") and made.data["period"] == "FY 2024-25" and made.data["for"] == "DRC-03 FY 2024-25"
    assert api.delete(f"/api/gst/challans/{made.data['id']}").status_code == 204 and GstKeptFile.objects.filter(kind=GstKeptFile.CHALLAN).count() == 1  # a record of what was deleted, here too


# ---------------------------------------------------------------- (n) what comes back

def test_n_the_arn_and_the_filed_pdf_are_kept_with_the_return(make_reg, api, chief):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret)
    file_it(api, chief, ret, DAY(2025, 11, 10))
    held = where(api, ret)
    assert held["filed"]["arn"] == ARN and held["filed"]["copy"] is None and held["auto_copy"] == {"value": "yes", "scope": "installation"} and held["next"]["label"] == "Attach the filed return"
    assert "not a PDF" in step(api, ret, "copy", expect=400, files=upload("x.pdf", b"<html>"))["detail"]
    other = step(api, ret, "copy", files=upload("other.pdf", make_pdf(["GSTR-1 of somebody else"]), "application/pdf"))["done"]
    assert any("was not found in this PDF" in w for w in other["warnings"])  # kept all the same, and said
    raw = make_pdf([f"FORM GSTR-1 GSTIN {ret.registration.gstin} ARN {ARN}"])
    done = step(api, ret, "copy", files=upload("GSTR1_102025.pdf", raw, "application/pdf"))
    assert done["done"]["warnings"] == [] and done["filing"]["state"] == COMPLETED and done["filing"]["filed"]["copy"]["file"] == "GSTR1_102025.pdf"
    got = api.get(f"/api/gst/kept/{done['done']['kept']}/file")
    assert got.status_code == 200 and got.content == raw and got["Content-Type"] == "application/pdf" and "GSTR1_102025.pdf" in got["Content-Disposition"]
    ret.refresh_from_db()
    assert (ret.arn, ret.state) == (ARN, COMPLETED) and ret.completed_at and GstKeptFile.objects.get(pk=done["done"]["kept"]).ret_id == ret.id


def test_n_without_the_setting_the_arn_alone_completes_it(make_reg, api, chief):
    reg = make_reg()
    ret = opened(reg, day=OCT)
    sale(api, ret)
    r = chief.put("/api/gst/settings?scope=firm", {"key": ways.AUTO_COPY, "value": "no"}, format="json")
    assert r.status_code == 200, r.data
    done = file_it(api, chief, ret, DAY(2025, 11, 10))
    assert done["filing"]["state"] == COMPLETED and done["filing"]["auto_copy"] == {"value": "no", "scope": "firm"}


def test_record_as_filed_follows_the_same_states(make_reg, api, chief):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret)
    r = api.post(f"/api/gst/returns/{ret.id}/filed", {"filed_on": "2025-11-10", "arn": ARN}, format="json")
    assert r.status_code == 204, r.data
    assert button(api, ret) == (FILED, "copy", "Attach the filed return")
    r = chief.delete(f"/api/gst/returns/{ret.id}/filed", {"reason": "Wrong month"}, format="json")
    assert r.status_code == 204, r.data
    assert button(api, ret) == (DATA_ENTERED, "validate", "Validate")


# ---------------------------------------------------------------- and what it all rests on

def test_looking_changes_nothing_and_what_is_kept_cannot_be_changed(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret)
    step(api, ret, "validate")
    step(api, ret, "upload")
    before = (AuditLog.objects.count(), GstKeptFile.objects.count(), GstReturn.objects.get(pk=ret.pk).updated_at)
    [k] = records(ret, GstKeptFile.UPLOAD_FILE)
    for url in (f"/api/gst/returns/{ret.id}/filing", f"/api/gst/kept/{k.id}", f"/api/gst/kept/{k.id}/excel", f"/api/gst/kept/{k.id}/file", f"/api/gst/returns/{ret.id}/originals?table=B2B", f"/api/gst/registrations/{ret.registration_id}/challans"):
        assert api.get(url).status_code == 200, url
    assert before == (AuditLog.objects.count(), GstKeptFile.objects.count(), GstReturn.objects.get(pk=ret.pk).updated_at)
    with pytest.raises(PermissionError):
        k.raw = b"{}"
        k.save()
    k.refresh_from_db()
    assert kept.as_json(k)["file"].endswith("_102025.json") and json.loads(bytes(k.raw))["fp"] == "102025"


def test_what_is_kept_belongs_to_its_firm(make_reg, api):
    from apps.core.models import Firm, User
    other_firm_api = api_of(User.objects.create_user("else", password="x-test-pass", firm=Firm.objects.create(name="Other"), role="partner"))
    ret = opened(make_reg(), day=OCT)
    sale(api, ret)
    step(api, ret, "validate")
    step(api, ret, "upload")
    [k] = records(ret, GstKeptFile.UPLOAD_FILE)
    for url in (f"/api/gst/returns/{ret.id}/filing", f"/api/gst/kept/{k.id}", f"/api/gst/kept/{k.id}/file", f"/api/gst/registrations/{ret.registration_id}/challans"):
        assert other_firm_api.get(url).status_code == 404, url
    assert other_firm_api.post(f"/api/gst/returns/{ret.id}/filing/validate", {}, format="json").status_code == 404


def test_a_return_that_is_emptied_and_closed_leaves_its_records(make_reg, api):
    reg = make_reg()
    ret = opened(reg, day=OCT)
    row = sale(api, ret)["done"]["row_id"]
    api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{row}/1?grid=B2B")
    [k] = records(ret, GstKeptFile.DELETED_ROWS)
    screens.close(GstReturn.objects.get(pk=ret.pk))
    k.refresh_from_db()
    assert not GstReturn.objects.filter(pk=ret.pk).exists() and k.ret_id is None and k.registration_id == reg.id and "GSTR-1 Oct 2025" in k.title


def test_by_hand_is_a_way_of_its_own_and_cannot_be_started_as_a_connection(make_reg, api, chief):
    ret = opened(make_reg(), day=OCT)
    sale(api, ret)
    assert lifecycle.way_of(ret)["by_hand"] and "upload it on the portal yourself" in lifecycle.way_of(ret)["why"]
    r = chief.put("/api/gst/transport", {"scope": "firm", "value": BY_HAND}, format="json")
    assert r.status_code == 204, r.data
    with pytest.raises(BusinessRuleError) as refused:
        services.start({"do": "send", "ret": ret.id}, None)
    assert refused.value.code == "by_hand"
    step(api, ret, "validate")
    done = step(api, ret, "upload")["done"]
    assert done["request"]["transport"] == BY_HAND and services.poll()["waiting"] == 0  # nobody asks the portal for it: a person brings the answer


def test_the_file_for_the_portal_is_in_the_portals_layout(make_reg, api):
    ret = opened(make_reg(), day=OCT)
    three_rates(api, ret)
    add(api, ret, "B2C", place_of_supply="27", gst_rate=18, taxable_value=500)
    add(api, ret, "CDNR", doc_no="C1", counterparty_gstin=CUSTOMER, doc_date="2025-10-09", gst_rate=18, taxable_value=100, note_type="C")
    step(api, ret, "validate")
    sent = json.loads(bytes(GstKeptFile.objects.get(pk=step(api, ret, "upload")["done"]["file"]["id"]).raw))
    assert (sent["gstin"], sent["fp"]) == (ret.registration.gstin, "102025") and set(sent) >= {"b2b", "b2cs", "cdnr"}
    invoice = sent["b2b"][0]["inv"][0]
    assert (invoice["inum"], invoice["idt"], invoice["pos"]) == ("M1", "03-10-2025", "29") and sorted((i["itm_det"]["rt"], i["itm_det"]["txval"]) for i in invoice["itms"]) == [(5, 200), (12, 300), (18, 1000)]
    assert sent["b2cs"][0]["pos"] == "27" and sent["b2cs"][0]["sply_ty"] == "INTER" and sent["cdnr"][0]["nt"][0]["ntty"] == "C"
    assert ["b2b", "M1"] in [d[:2] for d in gstn_json.documents(sent)]
