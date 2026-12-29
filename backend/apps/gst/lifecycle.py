"""
The way of a return to the portal and back, as nine states:

  (empty) -> DATA_ENTERED -> VALIDATED_LOCALLY -> UPLOADED -> IN_PROGRESS -> PROCESSED | PROCESSED_WITH_ERROR
          -> SUMMARY_GENERATED -> READY_TO_FILE -> FILED -> COMPLETED

The state is changed here only. Any change of the data of a return sets it back to DATA_ENTERED by itself
(GstReturn.hold_open): what was checked, summed up or reviewed was the data as it was then.

WHERE NOTHING CAN BE CHANGED ANY MORE differs from form to form and is in a table (GstFilingRule): GSTR-1 at filing,
GSTR-3B at the set-off of the liability, which is before filing. The warning comes at that step, in the portal's own words.

BY WHICH WAY: through an adapter (services.py), or by hand where there is no connection: the file is made here, a person
uploads it on the portal and enters here what the portal answered. Both keep the same history, one line for each attempt,
and both lock the return while an answer is outstanding.

Every step that cannot be taken says why. next_step() gives the one button of the screen: its label IS the step.
"""
from __future__ import annotations

import datetime as dt
import io
import json

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

from . import amend, carried, entries, figures, forms, kept, rules, settings, sums, validate, whole
from .adapters import Answer, Job, PortalError, adapter, gstn_json
from .models import (ALWAYS, AT_FILING, AT_SET_OFF, BY_HAND, COMPLETED, DATA_ENTERED, DELETING, DOWNLOAD, EDITED, FILED, FORM_NAMES, GST_PORTAL, IN_PROGRESS, NOT_SENT, NOTHING, PROCESSED, QUEUED, READY, REPORT_ASKED, REPORT_READY,
                     REREAD, RETURN_STATES, ROWS, SENT, SUMMARY, UPLOAD, UPLOADED, VALIDATED, WITH_ERROR, GstFilingRule, GstKeptFile, GstPortalAttempt, GstPortalRequest, GstReturn, PortalRow)
from .sums import HEADS, VALUES, ZERO

FORMS = ("GSTR1", "IFF", "GSTR1A", "GSTR3B", "GSTR9", "GSTR9C")
ANNUAL = ("GSTR9", "GSTR9C")
WITH_SET_OFF = ("GSTR3B", "GSTR9")
SALES = ("GSTR1", "IFF", "GSTR1A")
RESETS = ("GSTR1", "IFF")  # the portal has a reset for these
STEPS = {
    "GSTR1": [("validate", "Validate"), ("upload", "e-Return Upload"), ("summary", "Generate summary"), ("ready", "Ready to file"), ("file", "File"), ("copy", "Filed return (PDF)")],
    "GSTR3B": [("validate", "Validate"), ("upload", "e-Return Upload"), ("summary", "Generate summary"), ("ready", "Ready to file"), ("epay", "e-Pay"), ("setoff", "Set-off"), ("file", "File"), ("copy", "Filed return (PDF)")],
}
STEPS["IFF"] = STEPS["GSTR1A"] = STEPS["GSTR1"]
STEPS["GSTR9"] = [(c, "Save on the portal" if c == "upload" else said) for c, said in STEPS["GSTR3B"]]
STEPS["GSTR9C"] = [("validate", "Validate"), ("upload", "Upload the signed file"), ("summary", "Generate summary"), ("ready", "Ready to file"), ("file", "File"), ("copy", "Filed return (PDF)")]
AT_STEP = {NOTHING: "validate", DATA_ENTERED: "validate", VALIDATED: "upload", UPLOADED: "upload", IN_PROGRESS: "upload", PROCESSED: "summary", WITH_ERROR: "upload", SUMMARY: "ready", READY: "file", FILED: "copy", COMPLETED: ""}
REPLACES = "Uploading replaces what is saved on the portal for this period with this file. It is not added to it: what is on the portal and not in the file is gone."
ROW_BY_ROW = ("Only rows that are new, changed or to be deleted go into the file. The portal keeps every other row it has as it is. "
              "The HSN-wise summary and Documents issued go as a whole, when something in them has changed.")
FOR_THE_UTILITY = ("GSTR-9C is made in GSTN's offline utility and uploaded as the JSON file that comes out of it. The layout of that file is not published, so it is not written here: "
                   "enter the figures below in the utility, table by table, sign there, and upload its file on the portal.")
PDF_LIMIT = 16 * 1024 * 1024
STATE_NAMES = dict(RETURN_STATES)


# ---------------------------------------------------------------- the state

def set_state(ret: GstReturn, state: str, note: str = "", **more):
    """One step forward (or back). It is in the change log as an event of its own."""
    before = GstReturn.objects.filter(pk=ret.pk).values_list("state", flat=True).get()
    GstReturn.objects.filter(pk=ret.pk).update(state=state, **more)
    ret.state = state
    for name, value in more.items():
        setattr(ret, name, value)
    if before != state:
        audit_event(ret, "gst_state", note[:300], field="state", old=STATE_NAMES.get(before, before), new=STATE_NAMES[state])


def _at(ret: GstReturn, *states: str, to: str):
    if ret.state not in states:
        now = STATE_NAMES.get(ret.state) or "Nothing entered"
        raise BusinessRuleError(f"{ret} is at '{now}'. To {to} it has to be at '{' or '.join(STATE_NAMES[s] or 'Nothing entered' for s in states)}'.", code="wrong_step", details={"state": ret.state})


def way_of(ret: GstReturn) -> dict:
    """How this return gets to the portal: {adapter, by_hand, why}. By hand when that is chosen, or when what is chosen is
    not connected on this installation."""
    held = settings.transport_for(ret.registration, ret.form, ret)
    way = adapter(held.transport)
    why = "" if way.by_hand else way.why_not()
    if way.by_hand or why:
        return {"adapter": adapter(BY_HAND), "by_hand": True, "transport": BY_HAND, "chosen": held.as_json(),
                "why": f"{why} So the file is made here and you upload it on the portal yourself." if why else "By hand is chosen in the GST settings: the file is made here and you upload it on the portal yourself."}
    return {"adapter": way, "by_hand": False, "transport": held.transport, "chosen": held.as_json(), "why": ""}


def rule_of(ret: GstReturn) -> GstFilingRule | None:
    return GstFilingRule.on(ret.form, ret.period_end)


def upload_of(ret: GstReturn) -> GstPortalRequest | None:
    """The last upload of the return itself, answered or not."""
    return ret.requests.filter(direction=UPLOAD, dataset="MAIN").order_by("-submitted_at", "-id").first()


# ---------------------------------------------------------------- 1. validate

@transaction.atomic
def validate_now(ret: GstReturn, user=None) -> dict:
    """Runs every check that can run here. Passed: VALIDATED_LOCALLY. Failed: the errors are kept as a record, and it is
    for the screen to open it."""
    if ret.form not in FORMS:
        raise BusinessRuleError(f"{FORM_NAMES[ret.form]} is filed on the portal and recorded here as filed.", code="no_lifecycle")
    ret = ret.take()
    _at(ret, NOTHING, DATA_ENTERED, VALIDATED, WITH_ERROR, to="validate")
    errors, warnings = validate.findings(ret)
    if errors:
        found = [[e["schedule"], e["row"], e["text"], e["do"]] for e in errors]
        k = ret.kept.filter(kind=GstKeptFile.VALIDATION).order_by("-id").first()
        if k is None or k.seen_at is not None or k.content.get("rows") != found:  # the same errors, not looked at yet: that record will do
            k = kept.keep(ret.registration, GstKeptFile.VALIDATION, f"Errors in {ret}: {len(errors)}", ret, message=validate.FAILED, columns=validate.COLUMNS, rows=found, notes=("Nothing was sent to the portal.",))
        set_state(ret, DATA_ENTERED, f"Validation failed: {len(errors)} error{'s' if len(errors) != 1 else ''}", validated_at=None)
        return {"ok": False, "message": validate.FAILED, "errors": errors, "warnings": warnings, "kept": k.id}
    figures.keep_sales(ret, anew=True)
    empty = ret.form not in ANNUAL and not entries.rows(ret) and not ret.figures.exists() and not figures.has_sales(ret)
    set_state(ret, VALIDATED, "The checks here passed" + (": a nil return" if empty else ""), validated_at=timezone.now())
    if empty:
        warnings = [validate._said("", "", "Nothing is entered: this will be a nil return.", ""), *warnings]
    return {"ok": True, "message": "No errors found. The return can go to the portal.", "errors": [], "warnings": warnings, "kept": None}


def ensure_validated(ret: GstReturn):
    """Before anything is sent, whoever asks. A return whose checks did not pass for the data as it is now is checked first."""
    ret = GstReturn.objects.get(pk=ret.pk)
    if ret.form not in FORMS or ret.state == VALIDATED:
        return
    if ret.lock():
        return  # take() says why, where it is asked
    found = validate_now(ret)
    if not found["ok"]:
        first = found["errors"][0]
        raise BusinessRuleError(f"{validate.FAILED} First of {len(found['errors'])}: {first['text']}", code="validation", details={"kept": found["kept"], "errors": found["errors"]})


# ---------------------------------------------------------------- 2. upload

def going(ret: GstReturn) -> list[PortalRow]:
    return [r for r in entries.rows(ret, NOT_SENT, EDITED, DELETING) if r.SENT] if ret.form in SALES else []


def summary_figures(ret: GstReturn) -> dict:
    """GSTR-3B as figures, for the file that is saved on the portal."""
    sheet = figures.Sheet(ret)
    out = figures.outward_values(sheet, figures._from_sales(ret))
    itc = {key: sheet.heads(key, figures.suggested_itc(ret).get(key)) for key, _, _ in figures.rows_of([*figures.ITC_AVAILABLE, *figures.ITC_REVERSED, *figures.ITC_OTHER], ret)}
    by_rule = {h: sum((itc[k][h] for k in itc if k.startswith("4(B)") and k != "4(B)(2)"), ZERO) for h in HEADS}
    states = figures.states_to_send(ret)
    n = figures.set_off(sheet)
    return {"outward": out, "states": states, "itc": itc, "reversed_by_rule": by_rule, "itc_net": figures.itc_net(sheet), "interest": n["interest"], "fee": n["fee"],
            "exempt": {key: {c: sheet.number(f"{key}.{c}") for c in ("inter", "intra")} for key, _ in figures.EXEMPT_INWARD}}


def payload_for_portal(ret: GstReturn, data: list[dict]) -> dict:
    """data: what whole.load() gives, for a return of sales."""
    job = Job(ret.form, ret.period.portal_code, ret.registration.gstin)
    if ret.form == "GSTR9":
        from . import annual_file
        return annual_file.gstr9(job, ret)
    try:
        return gstn_json.summary(job, summary_figures(ret)) if ret.form == "GSTR3B" else gstn_json.build(job, data)
    except PortalError as exc:
        raise BusinessRuleError(str(exc), code="portal") from None


def what_goes(ret: GstReturn) -> dict:
    """What an upload would carry, and what the portal already has: said before it is sent."""
    rows = going(ret)
    tables = whole.names(ret, whole.due(ret, rows)) if ret.form in SALES else []
    on_portal = len(entries.rows(ret, SENT, EDITED, DELETING)) if ret.form in SALES else 0
    rule = rule_of(ret)
    replaces = bool(rule and rule.upload_replaces)
    saved_before = ret.requests.filter(direction=UPLOAD, dataset="MAIN", status=PROCESSED).exists()
    return {"new": sum(r.portal_state == NOT_SENT for r in rows), "changed": sum(r.portal_state == EDITED for r in rows), "delete": sum(r.portal_state == DELETING for r in rows), "on_portal": on_portal, "replaces": replaces,
            "said": (REPLACES if replaces else ROW_BY_ROW) if (on_portal or saved_before or replaces) else "", "amendments": sum(amend.count(ret).values()) if ret.form in SALES else 0, "nothing": ret.form in SALES and not rows and not tables, "tables": tables}


def upload(ret: GstReturn, user, understood: bool = False) -> dict:
    """Through the adapter or by hand. Not inside a transaction: see services.py."""
    from . import services
    if ret.form not in FORMS:
        raise BusinessRuleError(f"{FORM_NAMES[ret.form]} is filed on the portal and recorded here as filed.", code="no_lifecycle")
    lock = ret.lock()
    if lock:
        raise BusinessRuleError(lock["reason"], code="locked", details={"lock": lock})
    ensure_validated(ret)
    ret.refresh_from_db()
    _at(ret, VALIDATED, to="upload")
    rule = rule_of(ret)
    if rule and rule.no_return_at == ALWAYS and not understood:  # GSTR-9C: there is no step after which it could still be mended
        raise BusinessRuleError(" ".join(rule.sentences), code="confirm", details={"words": rule.sentences, "step": "upload"})
    if what_goes(ret)["nothing"]:
        with transaction.atomic():
            ret = ret.take()
            set_state(ret, PROCESSED, "Nothing to send: the portal has every row as it is here, or it is a nil return")
        return {"nothing": True, "note": "There is nothing to send: the portal has every row as it is here, or the return is nil. Go on with the summary."}
    way = way_of(ret)
    if not way["by_hand"] and ret.form not in ANNUAL:  # the annual forms go through the hands of a person: GSTR-9C is signed on the way
        return services.start({"do": services.SEND, "ret": ret.id}, user)
    return _by_hand(ret, user)


@transaction.atomic
def _by_hand(ret: GstReturn, user) -> dict:
    ret = ret.take()
    _at(ret, VALIDATED, to="upload")
    rows = going(ret)
    if ret.form == "GSTR9C":
        return _for_the_utility(ret, user)
    load, tables = whole.load(ret, rows) if ret.form in SALES else ([], {})
    data = payload_for_portal(ret, load)
    reg, p = ret.registration, ret.period
    req = GstPortalRequest.objects.create(firm=reg.firm, portal=GST_PORTAL, registration=reg, ret=ret, form=ret.form, period_type=p.type, period_start=p.start, period_end=p.end, dataset="MAIN", direction=UPLOAD, transport=BY_HAND,
                                          sent_rows=[{"table": r.TABLE, "id": r.pk, "key": r.key_text, "delete": r.portal_state == DELETING} for r in rows], whole=tables)
    GstPortalAttempt.objects.create(request=req, user=user, step="File made for the portal", status=QUEUED, note="To be uploaded on the portal by hand")
    raw = json.dumps(data, indent=1, default=str).encode()
    lines = [x for r in rows if r.TABLE not in tables for x in kept.lines_of(r)] + [x for t in tables for r in whole.rows(ret, t) for x in kept.lines_of(r)]
    k = kept.keep(reg, GstKeptFile.UPLOAD_FILE, f"File for the portal: {ret}", ret, req, raw=raw, raw_name=f"{ret.form}_{reg.gstin}_{p.portal_code}.json", raw_type="application/json", columns=kept.ROW_COLUMNS if lines else (), rows=lines,
                  message="Upload this file on the portal (Returns > Prepare offline > Upload), then enter here the reference id and the status the portal shows.",
                  notes=(what_goes(ret)["said"], "Written from the published layout of the portal's file. It has not been tried against the portal's own check yet: if the portal refuses the file, say so."))
    set_state(ret, UPLOADED, "File made for the portal, to be uploaded by hand")
    return {"request": req, "file": k}


def _for_the_utility(ret: GstReturn, user) -> dict:
    """GSTR-9C: every figure by its table and number, to be entered in the offline utility of GSTN."""
    from . import annual_screen, certify
    reg, p = ret.registration, ret.period
    req = GstPortalRequest.objects.create(firm=reg.firm, portal=GST_PORTAL, registration=reg, ret=ret, form=ret.form, period_type=p.type, period_start=p.start, period_end=p.end, dataset="MAIN", direction=UPLOAD, transport=BY_HAND, sent_rows=[])
    GstPortalAttempt.objects.create(request=req, user=user, step="Figures handed over for the offline utility", status=QUEUED, note="To be entered in the utility, signed there and uploaded on the portal by hand")
    columns, lines = annual_screen.as_lines(ret)
    two = certify.SIGNED_BY in certify.parties(ret)
    k = kept.keep(reg, GstKeptFile.UPLOAD_FILE, f"For the offline utility: {ret}", ret, req, columns=columns, rows=[[kept._plain(v) for v in x] for x in lines], message=FOR_THE_UTILITY,
                  notes=("The auditor signs the file with the DSC checked here. The taxpayer then uploads and files it." if two else "The taxpayer signs and files it: from FY 2020-21 on no auditor signs.", "The balance sheet and the profit and loss statement are uploaded with it."))
    set_state(ret, UPLOADED, "Figures handed over, to be uploaded by hand")
    return {"request": req, "file": k}


def entered_by_hand(req: GstPortalRequest, user, data: dict, raw: bytes | None = None, name: str = "") -> GstPortalRequest:
    """What the portal answered, typed by the person who uploaded the file: {reference, status} with the reference id the
    portal showed; {report_asked: true} after asking it for the error report; and the report itself as a file."""
    from . import services
    if req.transport != BY_HAND:
        raise BusinessRuleError("This upload went through a connection: its answer is asked of the portal with 'Check now'.")
    if not req.outstanding:
        raise BusinessRuleError("This upload is answered already.")
    reference = entries.writable(data.get("reference") or req.reference).strip()[:80]
    if not reference:
        raise BusinessRuleError("Reference id: the number the portal showed after the upload. The history of this upload is kept by it.")
    if raw is not None:
        try:
            report = gstn_json.unpacked(raw)
        except PortalError as exc:
            raise BusinessRuleError(str(exc), code="not_a_report") from None
        sent = [r for r in req.sent_rows if r["table"] == "B2C"]
        fails = gstn_json.failures(report, lambda pos: [r["key"] for r in sent if r["key"].startswith(f"{pos} /")])
        got = Answer(REPORT_READY, reference, report, fails, file=raw, file_name=entries.writable(name)[:120] or "error-report.zip")
        return services._record(req, user, "Error report entered by hand", got)
    if data.get("report_asked"):
        if req.status != WITH_ERROR:
            raise BusinessRuleError("The error report is asked for after the portal says 'Processed with error'.")
        return services._record(req, user, "Error report asked for on the portal, by hand", Answer(REPORT_ASKED, reference))
    status = str(data.get("status") or "")
    if status not in (IN_PROGRESS, PROCESSED, WITH_ERROR):
        raise BusinessRuleError("Status: choose what the portal shows for this reference id: In progress, Processed or Processed with error.")
    if req.status in (WITH_ERROR, REPORT_ASKED):
        raise BusinessRuleError("The portal said 'Processed with error' already. What is missing is its error report: ask the portal for it and upload it here.")
    return services._record(req, user, "Status entered by hand", Answer(status, reference, nothing_taken=bool(data.get("nothing_taken"))))


def on_answer(req: GstPortalRequest, got: Answer | None = None):
    """Called for every answer about an upload (services._record, services._give_up): the return follows its upload."""
    if req.direction != UPLOAD or req.dataset != "MAIN" or req.ret_id is None or req.ret.form not in FORMS:
        return
    ret = req.ret
    if req.released_at:
        set_state(ret, DATA_ENTERED, f"Upload given up: {req.release_note}", validated_at=None)
        return
    state = {QUEUED: UPLOADED, IN_PROGRESS: IN_PROGRESS, PROCESSED: PROCESSED}.get(req.status, WITH_ERROR)
    set_state(ret, state, f"{req.get_status_display()}{' - ' + req.reference if req.reference else ''}")
    if req.status == REPORT_READY and got is not None and not req.kept.filter(kind=GstKeptFile.ERROR_REPORT).exists():
        _keep_report(req, got)


def _keep_report(req: GstPortalRequest, got: Answer):
    """The error report, unpacked and as a table: each row the portal did not take, with what it said about it."""
    from .drift import _belongs
    ret, lines = req.ret, []
    for f in got.failures:
        row = entries.table(f.table).objects.filter(ret=ret, pk__in=[r["id"] for r in req.sent_rows if r["table"] == f.table and r["key"] == f.key]).first() if f.table and f.key else None
        sched = forms.schedule(ret.form, f.table) if f.table in whole.TABLES else next((s for s in forms.OF_FORM.get(ret.form, []) if row is not None and any(g.table == row.TABLE and _belongs(row, g) for g in s.grids)), None)
        lines.append([forms.label(ret.form, sched.key, ret.period) if sched else f.table, entries.said_key(row) if row is not None else f.key, getattr(row, "counterparty_name", "") if row is not None else "", f.message])
    if not lines:
        lines.append(["", "", "", "The portal reported errors without saying in which rows. No row of this upload is counted as taken."])
    refused = {f.table for f in got.failures if f.table in whole.TABLES and not f.key}  # the whole table
    taken = sum(1 for r in req.sent_rows if r["table"] not in refused) - len({(f.table, f.key) for f in got.failures if f.key})
    raw = got.file if got.file is not None else json.dumps(got.document or {}, indent=1, default=str).encode()
    kept.keep(ret.registration, GstKeptFile.ERROR_REPORT, f"Error report of the portal: {ret}, {req.reference}", ret, req, columns=["Schedule", "Row", "Customer", "Error of the portal"], rows=lines, raw=raw,
              raw_name=(got.file_name or f"error-report-{req.reference}.zip") if got.file is not None else f"error-report-{req.reference}.json", raw_type="application/zip" if raw[:2] == b"PK" else "application/json",
              message=f"The portal processed upload {req.reference} with errors. The rows below were not taken and stay white; correct them and upload again.",
              notes=(f"{max(taken, 0)} other row{'s' if taken != 1 else ''} of this upload {'were' if taken != 1 else 'was'} taken and {'are' if taken != 1 else 'is'} on the portal now." if all(f.key or f.table in refused for f in got.failures) and got.failures else "",))


# ---------------------------------------------------------------- 3. summary, 4. ready

@transaction.atomic
def make_summary(ret: GstReturn, user) -> GstKeptFile:
    """The figures the return is filed with, kept as they were when the portal had taken everything."""
    ret = ret.take()
    _at(ret, PROCESSED, to="generate the summary")
    lines, columns = [], ["Table", "Rows", *(figures.NAMES[v] for v in VALUES)]
    if ret.form in ANNUAL:
        from . import annual_screen
        columns, lines = annual_screen.as_lines(ret)
    elif ret.form == "GSTR3B":
        sheet = figures.Sheet(ret)
        out, n = figures.outward_values(sheet, figures._from_sales(ret)), figures.set_off(sheet)
        lines = [[f"{key} {said}", "", *(out[key][v] for v in VALUES)] for key, said, _ in figures.rows_of(figures.OUT_ROWS, ret)]
        lines.append([f"{figures.INWARD_RC} Inward supplies with reverse charge", "", *(out[figures.INWARD_RC][v] for v in VALUES)])
        lines += [[said, "", "", *(of[h] for h in HEADS)] for said, of in (("4(C) Net ITC Available", figures.itc_net(sheet)), ("Tax paid by credit", {h: n["tax"][h] - n["after"][h] for h in HEADS}), ("Tax paid in cash", n["cash_tax"]),
                                                                          ("Interest", n["interest"]), ("Late fee", n["fee"]), ("Shortfall (make payment)", n["short"]))]
    else:
        held = sums.by_schedule(ret)
        for s in forms.OF_FORM[ret.form]:
            of = held.get(s.key)
            if of:
                lines.append([forms.label(ret.form, s.key, ret.period), of["count"], *(of[v] if of[v] is not None else "" for v in VALUES)])
        sold = [of for key, of in held.items() if key not in sums.NOT_IN_TOTAL]
        lines.append(["Total", sum(of["count"] for of in sold), *(sum((of[v] or ZERO for of in sold), ZERO) for v in VALUES)])
    lines = [[kept._plain(v) for v in line] for line in lines]
    k = kept.keep(ret.registration, GstKeptFile.SUMMARY_OF, f"Summary of {ret}", ret, columns=columns, rows=lines, message=f"{ret} as it stands now that the portal has taken it.",
                  notes=("Hold it against the summary the portal shows (GENERATE SUMMARY there). They must agree before the return is filed.",
                         "Amendments count with the difference to what was filed." if ret.form in SALES and sum(amend.count(ret).values()) else ""))
    set_state(ret, SUMMARY, "Summary generated", summary_at=timezone.now())
    return k


@transaction.atomic
def mark_ready(ret: GstReturn, user, note: str = "") -> GstReturn:
    """The review. It is a state of its own: here somebody else looks at the summary before anything is filed."""
    if not getattr(user, "can_approve", False):
        raise BusinessRuleError("Only a reviewer or partner marks a return as ready to file.", status_code=403)
    ret = ret.take()
    _at(ret, SUMMARY, to="mark it ready to file")
    amend.refuse_incomplete(ret)
    carried.refuse_blocked(ret)
    set_state(ret, READY, f"Reviewed: ready to file{'. ' + note.strip() if note.strip() else ''}", ready_at=timezone.now(), ready_by=user, ready_note=note.strip()[:300])
    return ret


@transaction.atomic
def send_back(ret: GstReturn, user, note: str) -> GstReturn:
    """Not ready after all. Why is kept with the return."""
    if not note.strip():
        raise BusinessRuleError("Say what has to be looked at again. It is kept with the return.")
    ret = ret.take()
    _at(ret, READY, to="send it back")
    set_state(ret, SUMMARY, f"Sent back: {note.strip()}", ready_at=None, ready_by=None, ready_note="")
    return ret


# ---------------------------------------------------------------- 5. set-off (GSTR-3B), 6. file

def shortfall(ret: GstReturn) -> dict:
    if ret.form == "GSTR9":  # only its late fee is paid with it: what it finds of tax goes with DRC-03
        from . import annual
        return annual.work(ret).late_fee()
    return figures.set_off(figures.Sheet(ret))["short"]


def _locked_row(ret: GstReturn) -> GstReturn:
    """For the steps after the point of no return: the return is taken although nothing in it can be changed any more."""
    now = GstReturn.objects.select_for_update().get(pk=ret.pk)
    if now.filed_on:
        raise BusinessRuleError(now.lock()["reason"], code="locked")
    if now.unanswered().exists():
        now.take()
    return now


@transaction.atomic
def set_off(ret: GstReturn, user, data: dict) -> GstReturn:
    """{understood, reference}: the liability was set off on the portal. For GSTR-3B this, not filing, is the step after
    which nothing can be changed: money leaves the ledgers here."""
    ret = _locked_row(ret)
    rule = rule_of(ret)
    if ret.form not in WITH_SET_OFF or rule is None or rule.no_return_at != AT_SET_OFF:
        raise BusinessRuleError(f"{FORM_NAMES[ret.form]} has no set-off of its own.")
    if ret.set_off_at:
        raise BusinessRuleError(f"The liability of {ret} was set off already.")
    _at(ret, READY, to="set off the liability")
    amend.refuse_open_correction(ret)
    carried.refuse_blocked(ret)
    short = shortfall(ret)
    if any(short.values()):
        raise BusinessRuleError(f"Rs {rules.rupees(sum(short.values()))} is still to be paid in cash ({', '.join(f'{figures.NAMES[h]} Rs {rules.rupees(v)}' for h, v in short.items() if v)}). Make the payment first (e-Pay) and enter the challan here.",
                                code="shortfall", details={"short": {h: str(v) for h, v in short.items()}})
    if not data.get("understood"):
        raise BusinessRuleError(" ".join(rule.sentences), code="confirm", details={"words": rule.sentences, "step": "setoff"})
    reference = entries.writable(data.get("reference") or "").strip().upper()[:GstReturn._meta.get_field("set_off_ref").max_length]
    now = timezone.now()
    GstReturn.objects.filter(pk=ret.pk).update(set_off_at=now, set_off_ref=reference)
    ret.set_off_at, ret.set_off_ref = now, reference
    audit_event(ret, "gst_set_off", f"Liability set off on the portal{', debit entry ' + reference if reference else ''}. {rule.sentences[0]}", field="set_off_at", new=now)
    return ret


@transaction.atomic
def undo_set_off(ret: GstReturn, user, reason: str) -> GstReturn:
    """It was entered here by mistake: on the portal a set-off cannot be taken back."""
    if not getattr(user, "can_approve", False):
        raise BusinessRuleError("Only a reviewer or partner takes back that the liability was set off.", status_code=403)
    if not reason.strip():
        raise BusinessRuleError("Say why. On the portal a set-off cannot be reversed: this is only for one that was entered here by mistake.")
    ret = GstReturn.objects.select_for_update().get(pk=ret.pk)
    if ret.filed_on or not ret.set_off_at:
        raise BusinessRuleError("There is no set-off to take back.")
    audit_event(ret, "gst_set_off_undone", reason.strip()[:300], field="set_off_at", old=ret.set_off_at)
    GstReturn.objects.filter(pk=ret.pk).update(set_off_at=None, set_off_ref="")
    ret.set_off_at, ret.set_off_ref = None, ""
    return ret


@transaction.atomic
def file(ret: GstReturn, user, day: dt.date, arn: str, understood: bool = False) -> GstReturn:
    """It was filed on the portal: the day and the acknowledgement number the portal gave. For GSTR-1 this is the step after
    which nothing can be changed, so it asks for the warning to be confirmed; an amendment that leaves a rate out BLOCKS it."""
    from . import screens
    ret = _locked_row(ret)
    rule = rule_of(ret)
    _at(ret, READY, to="file")
    if rule and rule.no_return_at == AT_SET_OFF and not ret.set_off_at:
        raise BusinessRuleError(f"Set off the liability of {ret} first: {FORM_NAMES[ret.form]} is filed after the set-off.", code="set_off_first")
    amend.refuse_incomplete(ret)
    amend.refuse_open_correction(ret)
    carried.refuse_barred(ret, day)
    if rule and rule.no_return_at in (AT_FILING, ALWAYS) and not understood:
        raise BusinessRuleError(" ".join(rule.sentences), code="confirm", details={"words": rule.sentences, "step": "file"})
    if not str(arn or "").strip():
        raise BusinessRuleError("Acknowledgement No. (ARN): the number the portal gave when the return was filed. It is kept with the return.")
    ret = screens.enter_filed(ret, day, arn)
    return after_filed(ret)


def after_filed(ret: GstReturn) -> GstReturn:
    """FILED; and COMPLETED at once where no copy of the filed return is asked for."""
    if ret.form not in FORMS:
        return ret
    set_state(ret, FILED, f"Filed on {ret.filed_on:%d-%m-%Y}{', ' + ret.arn if ret.arn else ''}")
    if ret.arn and settings.auto_copy(ret.firm_id, ret.registration.client_id, ret).value != "yes":
        set_state(ret, COMPLETED, "Completed: the acknowledgement number is kept; a copy of the filed return is not asked for (GST settings)", completed_at=timezone.now())
    return ret


def filed_copy_of(ret: GstReturn) -> GstKeptFile | None:
    return ret.kept.filter(kind=GstKeptFile.FILED_COPY).order_by("-id").first()


@transaction.atomic
def keep_copy(ret: GstReturn, user, raw: bytes, name: str, arn: str = "") -> dict:
    """The filed return as the portal gives it (PDF), kept with the return. With it and the ARN the return is COMPLETED."""
    ret = GstReturn.objects.select_for_update().get(pk=ret.pk)
    if not ret.filed_on:
        raise BusinessRuleError(f"{ret} is not filed yet.")
    if not raw.startswith(b"%PDF-"):
        raise BusinessRuleError("This is not a PDF file. Download the filed return from the portal (VIEW FILED / DOWNLOAD FILED) and attach that.")
    if len(raw) > PDF_LIMIT:
        raise BusinessRuleError("This file is larger than a filed return can be.")
    arn = str(arn or "").strip().upper()
    if arn and not ret.arn:
        if len(arn) > GstReturn._meta.get_field("arn").max_length or not arn.isalnum():
            raise BusinessRuleError("Acknowledgement No.: letters and digits only.")
        ret.arn = arn
        ret.save()
    warnings = []
    try:
        from pypdf import PdfReader
        text = " ".join((page.extract_text() or "") for page in PdfReader(io.BytesIO(raw)).pages[:3])
        if text.strip() and ret.registration.gstin not in text.replace(" ", ""):
            warnings.append(f"The GSTIN {ret.registration.gstin} was not found in this PDF. Check that it is the filed return of this client.")
        if text.strip() and ret.arn and ret.arn not in text.replace(" ", ""):
            warnings.append(f"The acknowledgement number {ret.arn} was not found in this PDF.")
    except Exception:  # noqa: BLE001 - a PDF this library cannot read is kept all the same
        warnings.append("The text of this PDF could not be read, so it was not checked that it is the return of this client.")
    k = kept.keep(ret.registration, GstKeptFile.FILED_COPY, f"{ret} as filed{', ' + ret.arn if ret.arn else ''}", ret, raw=raw, raw_name=entries.writable(name)[:120] or f"{ret.form}-{ret.period.portal_code}.pdf", raw_type="application/pdf",
                  message=f"Filed on {ret.filed_on:%d-%m-%Y}.", notes=warnings)
    if ret.form in FORMS and ret.arn:
        set_state(ret, COMPLETED, "Completed: acknowledgement number and filed return are kept", completed_at=timezone.now())
    return {"kept": k.id, "warnings": warnings, "state": ret.state}


# ---------------------------------------------------------------- resetting GSTR-1 on the portal

RESET_WARNING = ("A reset deletes everything saved on the portal for this period. Invoices the portal entered by itself from e-invoices are deleted too, "
                 "and the portal does not enter them again.")


def captured(ret: GstReturn) -> GstKeptFile | None:
    """What the portal held, fetched and stored after the last upload and the last reset: only that is 'before the reset'."""
    since = [x for x in (ret.requests.filter(direction=UPLOAD, completed_at__isnull=False).order_by("-completed_at").values_list("completed_at", flat=True).first(),
                         ret.kept.filter(kind=GstKeptFile.RESET_CLEARED).order_by("-id").values_list("created_at", flat=True).first()) if x]
    found = ret.kept.filter(kind=GstKeptFile.RESET_CAPTURE).order_by("-id").first()
    return found if found and all(found.created_at > x for x in since) else None


@transaction.atomic
def capture(ret: GstReturn, user, raw: bytes | None = None, name: str = "") -> GstKeptFile:
    """Step one of a reset, and the reason for the order: first fetch and store what the portal holds, e-invoices included.
    raw: the file downloaded from the portal; without it, the last answer of the portal to 'every row' is used."""
    if ret.form not in RESETS:
        raise BusinessRuleError("Only GSTR-1 and IFF can be reset on the portal.")
    ret = ret.take()
    if raw is None:
        last_upload = ret.requests.filter(direction=UPLOAD, completed_at__isnull=False).order_by("-completed_at").values_list("completed_at", flat=True).first()
        req = ret.requests.filter(direction=DOWNLOAD, dataset__in=(ROWS, REREAD), status=PROCESSED, result_ref__isnull=False).order_by("-completed_at").first()
        if req is None or last_upload and req.completed_at < last_upload:
            raise BusinessRuleError("What the portal holds now has not been fetched. Download GSTR-1 of this period from the portal as a JSON file and attach it here, or use 'Fetch what the portal holds'.", code="capture_first")
        data, raw, name = req.result_ref.content, json.dumps(req.result_ref.content, indent=1, default=str).encode(), f"portal-{ret.form}-{ret.period.portal_code}.json"
    else:
        try:
            data = gstn_json.unpacked(raw)
        except PortalError:
            raise BusinessRuleError("This is not a file of the portal: it is neither JSON nor a zip with a JSON file in it.", code="not_a_file") from None
        if data.get("gstin") and data["gstin"] != ret.registration.gstin:
            raise BusinessRuleError(f"This file is of GSTIN {data['gstin']}, not of {ret.registration.gstin}.", code="other_gstin")
        code = str(data.get("fp") or data.get("ret_period") or "")
        if code and code != ret.period.portal_code:
            raise BusinessRuleError(f"This file is of period {code[:2]}-{code[2:]}, not of {ret.period.label}.", code="other_period")
    docs = gstn_json.documents(data)
    with_irn = sum(1 for d in docs if d[-1])
    return kept.keep(ret.registration, GstKeptFile.RESET_CAPTURE, f"What the portal held before the reset: {ret}", ret, raw=raw, raw_name=entries.writable(name)[:120] or "portal.json", raw_type="application/json",
                     columns=["Section of the file", "No.", "Customer / state", "Date", "Value", "Taxable value", "IRN"], rows=docs,
                     message=f"{len(docs)} line{'s' if len(docs) != 1 else ''} as the portal held {'them' if len(docs) != 1 else 'it'} on {timezone.localtime():%d-%m-%Y %H:%M}, before the reset; {with_irn} with an IRN, entered by the portal itself from e-invoices.",
                     notes=("After a reset the portal does not enter e-invoices again. This file is then the only copy of them: import it (Import from a file > GSTR-1 JSON) to have them in the return.", RESET_WARNING),
                     more={"facts": [["Lines", len(docs)], ["With an IRN (e-invoices)", with_irn]]})


@transaction.atomic
def reset(ret: GstReturn, user, data: dict) -> dict:
    """{understood, done_on_portal, keep: "rows" | "clear"}. Refused until what the portal holds is stored (capture()).
    Then: a record of every row that is here, and either the rows stay as not sent (to be corrected and uploaded again),
    or they are cleared. The reset itself is made on the portal by the person: there is no interface for it."""
    if ret.form not in RESETS:
        raise BusinessRuleError("Only GSTR-1 and IFF can be reset on the portal.")
    ret = ret.take()
    before = captured(ret)
    if before is None:
        raise BusinessRuleError(f"First fetch and store what the portal holds now. {RESET_WARNING}", code="capture_first")
    if not data.get("understood"):
        raise BusinessRuleError(RESET_WARNING, code="confirm", details={"words": [RESET_WARNING], "step": "reset"})
    if data.get("keep") not in ("rows", "clear"):
        raise BusinessRuleError("Choose what happens to the rows here: they stay, as not sent, to be corrected and uploaded again; or they are cleared.", code="choose")
    if not data.get("done_on_portal"):
        raise BusinessRuleError("Reset GSTR-1 on the portal first (Returns Dashboard > GSTR-1 > RESET), then confirm it here. Nothing here is touched before.", code="portal_first")
    from .intake import workbook
    rows = [r for r in entries.rows(ret) if r.SENT]
    book_name, book = workbook.export(ret) if rows else ("", None)
    notes = (f"What the portal held is in the record '{before.title}'.", "The Excel file with this record can be imported again (Import > Excel)." if book else "",
             "Amendments are in the table of this record and not in the Excel file: they are entered again in their table, where the whole original comes in with them." if any(getattr(r, "is_amendment", False) for r in rows) else "")
    title, sheet = f"What was here before the reset: {ret}", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if book else ""
    if data["keep"] == "clear":
        with ret.held(), kept.one_record(ret, "Cleared here after the reset on the portal.", kind=GstKeptFile.RESET_CLEARED, title=title, notes=notes, raw=book, raw_name=book_name, raw_type=sheet) as box:
            for row in rows:
                row.delete(by_portal=True)
        record = box["kept"] or kept.keep(ret.registration, GstKeptFile.RESET_CLEARED, title, ret, message="There were no rows here.", notes=notes)
    else:
        record = kept.rows_record(ret, rows, GstKeptFile.RESET_CLEARED, title, "The rows stay here, as not sent. Correct them and upload again.", notes, raw=book, raw_name=book_name, raw_type=sheet)
        for row in rows:
            row.portal_state, row.portal_sent_at, row.portal_reference, row.portal_error, row.portal_copy = NOT_SENT, None, "", "", None
            if getattr(row, "irn", ""):
                row.irn_was, row.irn, row.irn_date = row.irn, "", None
            row.save(by_portal=True)
    now = timezone.now()
    lost = sum(1 for line in (before.content or {}).get("rows") or [] if line[-1])
    note = f"Reset on the portal on {timezone.localtime(now):%d-%m-%Y}." + (f" {lost} e-invoice{'s' if lost != 1 else ''} the portal had entered {'were' if lost != 1 else 'was'} deleted by it and {'do' if lost != 1 else 'does'} not come back: see the record of what the portal held." if lost else "")
    set_state(ret, DATA_ENTERED, "Reset on the portal", validated_at=None, summary_at=None, ready_at=None, ready_by=None, ready_note="", portal_read_at=now, portal_note=note)
    audit_event(ret, "gst_reset", f"{note} Rows here: {'kept as not sent' if data['keep'] == 'rows' else 'cleared'} ({len(rows)}).")
    return {"kept": record.id, "captured": before.id, "rows": len(rows), "kept_rows": data["keep"] == "rows", "note": note}



# ---------------------------------------------------------------- for the screens

def next_step(ret: GstReturn, last: GstPortalRequest | None = None) -> dict:
    """The one button of the screen. Its label is the step, so nobody has to work out where the return stands."""
    def say(code, label, hint="", enabled=True, why="", **more):
        return {"code": code, "label": label, "hint": hint, "enabled": enabled, "why": why, **more}
    last = last or (upload_of(ret) if ret.pk else None)
    if last is not None and last.outstanding:
        by_hand = last.transport == BY_HAND
        if last.status in (WITH_ERROR, REPORT_ASKED):
            return say("answer" if by_hand else "check", "Get the error report", "The portal processed the upload with errors. Its report says which rows; it can take a while to be ready.", request=last.id)
        return say("answer" if by_hand else "check", "Enter the portal's answer" if by_hand else "Check status", "The portal is checking the upload. Until its answer is here, nothing in the return can be changed.", request=last.id)
    state = ret.state
    if state == VALIDATED:
        if ret.early():  # that GSTR-1 was filed was taken back after this one was checked
            return say("upload", "e-Return Upload", enabled=False, why=ret.early())
        goes = what_goes(ret)
        if ret.form == "GSTR9C":
            return say("upload", "Upload", "Every figure by its table, for GSTN's offline utility. There the file is made and signed; then it is uploaded on the portal.")
        saves = ret.form in WITH_SET_OFF
        return say("upload", "Save" if ret.form == "GSTR9" else "e-Return Upload", goes["said"] or (f"Saves {FORM_NAMES[ret.form]} on the portal." if saves else "Sends the return to the portal."))
    if state == WITH_ERROR:
        report = last.kept.filter(kind=GstKeptFile.ERROR_REPORT).order_by("-id").first() if last is not None else None
        return say("report", "Open the error report", "Correct the rows it names. Then validate and upload again.", kept=report.id if report else None)
    if state == PROCESSED:
        return say("summary", "Generate summary", "The figures the return is filed with, to be held against the summary of the portal.")
    if state == SUMMARY:
        return say("ready", "Mark ready to file", "The review: a reviewer or partner looks at the summary before anything is filed.", needs_reviewer=True)
    if state == READY:
        if ret.form in WITH_SET_OFF and not ret.set_off_at:
            short = shortfall(ret)
            if any(short.values()):
                return say("epay", "e-Pay", f"Rs {rules.rupees(sum(short.values()))} is to be paid in cash before the liability can be set off.")
            return say("setoff", "Set-off", " ".join(x for x in ("Sets the liability off against credit and cash. After this step the return cannot be changed.", carried.reminder(ret)) if x))
        return say("file", "File", " ".join(x for x in ("The return is filed on the portal, and the acknowledgement number comes back.", carried.reminder(ret)) if x))
    if state == FILED:
        return say("copy", "Attach the filed return" if ret.arn else "Enter the acknowledgement number", "The return as it was filed (PDF) is kept with it, so nobody has to remember to keep a copy.")
    if state == COMPLETED:
        return say("", "Completed", enabled=False, why="Filed, and what came back is kept.")
    shut = ret.shut() or ret.early()
    return say("validate", "Validate", "Runs every check that can run here, before anything goes to the portal.", enabled=not shut, why=shut)


def _steps(ret: GstReturn, now: dict) -> list[dict]:
    """The steps in their order, numbered as in the menu: 1. Validate, 2. e-Return Upload, ..."""
    codes = [c for c, _ in STEPS[ret.form]]
    at = {"check": "upload", "answer": "upload", "report": "upload"}.get(now["code"], now["code"])
    current = codes.index(at) if at in codes else len(codes)
    return [{"no": i + 1, "code": code, "label": label, "done": i < current, "current": i == current} for i, (code, label) in enumerate(STEPS[ret.form])]


def brief(ret: GstReturn) -> dict:
    """For the line of a form on the return screen."""
    last = upload_of(ret) if ret.pk else None
    now = next_step(ret, last)
    waiting = bool(last is not None and last.outstanding)
    # due: a connection can be asked now. The scheduled check does it anyway; an open screen does not wait for that
    due = waiting and last.transport != BY_HAND and (last.poll_after is None or last.poll_after <= timezone.now())
    return {"state": ret.state, "state_label": STATE_NAMES.get(ret.state) or "Nothing entered", "next": now, "steps": _steps(ret, now), "waiting": waiting, "request": last.id if waiting else None, "due": due,
            "poll_after": last.poll_after if waiting else None, "since": last.submitted_at if waiting else None,
            "by_hand": way_of(ret)["by_hand"] if ret.pk else None, "unseen": kept.unseen(ret) if ret.pk else []}


def _attempt(a) -> dict:
    return {"at": a.at, "user": a.user.username if a.user_id else "Scheduled check", "step": a.step, "status": a.status, "status_label": a.get_status_display(), "note": a.note}


def history(ret: GstReturn) -> list[dict]:
    """Every upload of the return, newest first: one line for each attempt, never one field for the latest status."""
    out = []
    for r in ret.requests.filter(direction=UPLOAD).prefetch_related("attempts__user", "kept").order_by("-submitted_at", "-id"):
        files = {k.kind: k.id for k in sorted(r.kept.all(), key=lambda k: k.id)}
        out.append({"id": r.id, "at": r.submitted_at, "reference": r.reference, "status": r.status, "status_label": r.standing, "by_hand": r.transport == BY_HAND, "outstanding": r.outstanding, "rows": len(r.sent_rows), "tables": whole.names(ret, r.whole),
                    "given_up": r.release_note if r.released_at else "", "completed_at": r.completed_at, "poll_after": r.poll_after, "due": bool(r.outstanding and r.transport != BY_HAND and (r.poll_after is None or r.poll_after <= timezone.now())),
                    "error_report": files.get(GstKeptFile.ERROR_REPORT), "file": files.get(GstKeptFile.UPLOAD_FILE), "report_state": {WITH_ERROR: "Failed: the report is not asked for yet", REPORT_ASKED: "Report requested", REPORT_READY: "Report ready"}.get(r.status, ""),
                    "attempts": [_attempt(a) for a in r.attempts.all()]})
    return out


def status(ret: GstReturn, user) -> dict:
    """Everything about the way of this return to the portal, for the page of its steps."""
    from . import compare, pay, preferences
    from .menu import LOGIN
    if ret.form not in FORMS:
        raise BusinessRuleError(f"{FORM_NAMES[ret.form]} is filed on the portal and recorded here as filed.", code="no_lifecycle", status_code=404)
    way, rule, copy = way_of(ret), rule_of(ret), filed_copy_of(ret)
    setting = settings.auto_copy(ret.firm_id, ret.registration.client_id, ret)
    out = {**brief(ret), "return": ret.id, "form": ret.form, "name": str(ret), "gstin": ret.registration.gstin, "registration": ret.registration_id, "on": ret.period_end, "lock": ret.lock(),
           "way": {"by_hand": way["by_hand"], "why": way["why"], "chosen": way["chosen"]}, "goes": what_goes(ret), "opens": LOGIN if way["by_hand"] and preferences.on(preferences.OPEN_SITE, ret.firm_id) else "",
           "rule": {"at": rule.no_return_at, "words": rule.sentences, "replaces": rule.upload_replaces, "law": rule.law_reference} if rule else None,
           "history": history(ret), "kept": [kept.head(k) for k in ret.kept.select_related("created_by")[:200]],
           "ready": {"at": ret.ready_at, "by": ret.ready_by.username if ret.ready_by_id else "", "note": ret.ready_note}, "can_ready": bool(getattr(user, "can_approve", False)),
           "set_off": {"at": ret.set_off_at, "reference": ret.set_off_ref}, "filed": {"on": ret.filed_on, "arn": ret.arn, "copy": kept.head(copy) if copy else None, "completed_at": ret.completed_at},
           "auto_copy": {"value": setting.value, "scope": setting.scope}, "amendments": sum(amend.count(ret).values()) if ret.form in SALES else 0, "due_date": ret.due_date}
    if ret.form in ANNUAL:
        from . import annual_screen
        out["next_forms"] = annual_screen.next_of(ret) if ret.filed_on else []
        out["fy"] = ret.financial_year
    if ret.form in WITH_SET_OFF:
        short = shortfall(ret)
        out["compared"] = compare.warning(ret) if ret.form == "GSTR3B" and not ret.filed_on else []  # said once more where it cannot be taken back
        out["payment"] = {"short": short, "total": sum(short.values(), ZERO), "challans": pay.listing(ret.registration, ret)["challans"]}
    if ret.form in RESETS:
        before = captured(ret)
        out["reset"] = {"can": not ret.filed_on, "warning": RESET_WARNING, "captured": kept.head(before) if before else None, "einvoice": bool(ret.registration.einvoice_from and ret.period_end >= ret.registration.einvoice_from),
                        "rows": len([r for r in entries.rows(ret) if r.SENT]), "on_portal": len(entries.rows(ret, SENT, EDITED, DELETING))}
    return out
