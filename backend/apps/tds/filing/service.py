"""
The five steps of filing, the filed return, and every status after it.

  1 File ready     the checking utility found no errors in the file of the return as it stands
  2 Reviewed by    somebody else approved it (review.py); from here on the file can be taken to the portal
  3 Uploaded       a named user says so, after doing it
  4 Verified       with DSC, Aadhaar OTP or EVC, on the portal; that is also where it is submitted
  5 Receipt saved  the acknowledgement with its token number: now the return is filed, and locked for good

WHAT THE DEPARTMENT SAYS AFTERWARDS are three separate facts: was it accepted, was it processed, are there defaults. They are read from the
events of the return, the last word on each of them counting; nothing is stored twice.
"""
from __future__ import annotations

import datetime as dt

from django.db import transaction

from apps.computation.models import Computation
from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

from .. import challans, deductions, deductor, fields, interest, law, records, reports, returns, rights
from ..models import (
    ACCEPTED, CORRECTED, CORRECTION, DRAFT, FILED, NIL_RETURN, PROCESSED, READY, REGULAR, REJECTED, REVIEW, SALARY, WITH_DEFAULTS, TdsReturn, TdsSalary, TdsStep, locked_error,
)
from ..rights import masked
from . import portal, review
from .review import set_status

FROM_DEPARTMENT = (ACCEPTED, REJECTED, PROCESSED, WITH_DEFAULTS)
TOKEN_DIGITS = 15
SHOWN = 60


# ---------------------------------------------------------------- the steps

def step(ret: TdsReturn, name: str, how: str = "") -> TdsReturn:
    """A named user says what they did on the portal."""
    done = {s.step for s in ret.steps.all()}
    if ret.locked:
        raise locked_error()
    if ret.status != READY:
        raise BusinessRuleError("The return is not approved yet. Only an approved file goes to the portal.", code="not_ready", status_code=409)
    if name not in (TdsStep.UPLOADED, TdsStep.VERIFIED):
        raise BusinessRuleError("There is no such step.")
    if name in done:
        return ret
    if name == TdsStep.VERIFIED:
        if TdsStep.UPLOADED not in done:
            raise BusinessRuleError("First the file is uploaded, then it is verified.", status_code=409)
        if how not in dict(TdsStep.WAYS):
            raise BusinessRuleError("Say how it was verified: DSC, Aadhaar OTP or EVC.")
    same_file(ret)
    TdsStep.objects.create(ret=ret, step=name, how=how if name == TdsStep.VERIFIED else "")
    return ret


def undo(ret: TdsReturn, name: str) -> TdsReturn:
    """It was not done after all."""
    if ret.locked:
        raise locked_error()
    after = {TdsStep.UPLOADED: (TdsStep.UPLOADED, TdsStep.VERIFIED), TdsStep.VERIFIED: (TdsStep.VERIFIED,)}.get(name)
    if after is None:
        raise BusinessRuleError("There is no such step.")
    for s in ret.steps.filter(step__in=after):
        s.delete()
    return ret


def same_file(ret: TdsReturn):
    """The approval is for one file. A challan, a payee or the deductor can be changed elsewhere in the meantime."""
    seen = ret.steps.filter(step=TdsStep.REVIEWED).select_related("make").first()
    now, why = review.checked(ret)
    if seen is None or now is None or seen.make.fingerprint != now.fingerprint:
        raise BusinessRuleError("The return is not what was approved any more. " + (why or "Its file was made again.") + " Take it back to draft and have it approved again.", code="changed", status_code=409)
    return seen.make


def package(ret: TdsReturn) -> tuple[str, bytes]:
    """The ZIP for the portal. Only of an approved return, or of one that was filed from here."""
    if ret.locked:
        seen = ret.steps.filter(step=TdsStep.REVIEWED).select_related("make").first()
        if seen is None:
            raise BusinessRuleError("This return was not filed with CA Mitra, so its file is not here.", status_code=404)
        return portal.way(ret).package(ret, seen.make)
    if ret.status != READY:
        raise BusinessRuleError("The file can be taken to the portal once a reviewer or partner has approved the return.", code="not_ready", status_code=409)
    return portal.way(ret).package(ret, same_file(ret))


# ---------------------------------------------------------------- filed

def token(text) -> str:
    text = "".join(str(text or "").split())
    if not (len(text) == TOKEN_DIGITS and text.isdecimal()):
        raise BusinessRuleError(f"Token number: {TOKEN_DIGITS} digits, from the acknowledgement.", code="token_no")
    return text


def _not_of(ret: TdsReturn, said: dict) -> list[str]:
    """Where a receipt speaks of another return than this one."""
    form, words = law.form_of_year(ret.purpose, ret.fy).number, law.of_year(ret.fy).words
    out = []
    if said.get("form") and said["form"] != form.upper():
        out.append(f"Form {said['form']}, not {form}")
    if said.get("fy") and said["fy"] != ret.fy:
        out.append(f"{words['year']} {said['fy']}, not {ret.fy}")
    if said.get("quarter") and said["quarter"] != ret.quarter:
        out.append(f"quarter {said['quarter']}, not {ret.quarter}")
    if said.get("kind") and said["kind"] != (CORRECTION if ret.kind == CORRECTION else REGULAR):
        out.append("a correction" if said["kind"] == CORRECTION else "a regular return")
    return out


@transaction.atomic
def filed(ret: TdsReturn, data: dict, receipt: tuple[str, bytes] | None, said: dict) -> TdsReturn:
    """data: token_no, ack_no, filed_on; elsewhere: it was filed before, without CA Mitra; go_on: the receipt is right although it reads otherwise.
    said: what the receipt itself says."""
    if ret.locked:
        raise locked_error()
    if ret.kind == NIL_RETURN:
        raise BusinessRuleError("This quarter is declared nil. No return is filed for it.", status_code=409)
    outside = fields.yes(data.get("elsewhere"))
    if outside:
        if ret.kind != REGULAR or ret.status not in (DRAFT, REVIEW):
            raise BusinessRuleError("Only a regular return that is still a draft can be marked as filed before.", status_code=409)
        if not _has_something(ret):
            raise BusinessRuleError("There is nothing in this return. Enter it first, or import the file that was filed.", status_code=409)
    else:
        if ret.status != READY:
            raise BusinessRuleError("The return is not approved yet.", code="not_ready", status_code=409)
        if not {TdsStep.UPLOADED, TdsStep.VERIFIED} <= {s.step for s in ret.steps.all()}:
            raise BusinessRuleError("First say that the file was uploaded and verified on the portal.", code="steps", status_code=409)
        if receipt is None:
            raise BusinessRuleError("Add the acknowledgement (PDF) from the portal.")
        same_file(ret)
    if said.get("tan") and said["tan"] != ret.tan.tan:
        raise BusinessRuleError(f"This receipt is of another TAN: {masked(said['tan'])}, and this return is of {masked(ret.tan.tan)}.", code="other_receipt")
    if (other := _not_of(ret, said)) and not fields.yes(data.get("go_on")):
        raise BusinessRuleError(f"The receipt reads as if it were of another return: {', '.join(other)}. Look at it again.", code="maybe_other_receipt", status_code=409)
    number, day = token(data.get("token_no")), fields.date(data.get("filed_on"), "Date of filing", needed=True)
    if day > clock.today():
        raise BusinessRuleError("Date of filing: this day has not come yet.", code="filed_on")
    if day < returns.period_of(ret.fy, ret.quarter).start:
        raise BusinessRuleError("Date of filing: this is before the quarter began.", code="filed_on")
    if twice := TdsReturn.objects.filter(firm=ret.firm, token_no=number).exclude(pk=ret.pk).select_related("tan__client").first():
        raise BusinessRuleError(f"This token number is on another return already: {twice.tan.client.name}, {law.form_of_year(twice.purpose, twice.fy).number}, Q{twice.quarter} {twice.fy}.", code="token_no", status_code=409)
    ret.token_no, ret.ack_no, ret.filed_on = number, fields.text(data.get("ack_no"), 40, "Acknowledgement number").upper(), day
    if receipt:
        reports.keep_file(ret.tan, "RECEIPT", receipt[0], receipt[1], ret, made_here=False)
    ret.as_filed = snapshot(ret)
    if ret.kind == CORRECTION:
        from ..correct import compare
        ret.as_filed["changes"] = compare.of(ret).items
        set_status(ret.previous, CORRECTED, f"{returns.called(ret)} was filed on {day:%d-%m-%Y}")
    ret.locked = True
    set_status(ret, FILED, "Filed without CA Mitra; entered from its acknowledgement" if outside else "Filed", day)
    lock_salaries(ret, True)
    audit_event(ret, "filed", f"Filed on {day:%d-%m-%Y}" + (", without CA Mitra" if outside else ""))
    return ret


def _has_something(ret: TdsReturn) -> bool:
    return ret.deductions.exists() or (yearly(ret) and TdsSalary.objects.filter(tan=ret.tan, fy=ret.fy).exists())


def yearly(ret: TdsReturn) -> bool:
    """Whether the salaries of the year are in this return."""
    return ret.purpose == SALARY and ret.quarter == 4


def snapshot(ret: TdsReturn) -> dict:
    """The whole return on the day of filing: payees and challans have a life of their own afterwards."""
    rows, held, tan = deductions.of_return(ret), list(challans.of_return(ret)), ret.tan
    out = {"deductor": {"type": tan.deductor_type, "data": deductor.profile(tan, ret.fy).data},
           "challans": [{**records.dump(c), "codes": [[x.code, records.plain(x.tax)] for x in c.codes.all()],
                         "here": next(([records.plain(a.interest), records.plain(a.others)] for a in c.allocations.all() if (a.purpose, a.fy, a.quarter) == (ret.purpose, ret.fy, ret.quarter)), None)} for c in held],
           "rows": [records.dump(r) for r in rows], "payees": {str(p.pk): records.dump(p) for p in {r.deductee_id: r.deductee for r in rows}.values()}}
    if yearly(ret):
        out["salaries"] = [{**records.dump(s), "figures": s.figures, "regime": s.computation.filing_regime, "payee": records.dump(s.deductee), "parties": [records.dump(p) for p in s.parties.all()]}
                           for s in TdsSalary.objects.filter(tan=tan, fy=ret.fy).select_related("computation", "deductee").prefetch_related("parties")]
    return out


def as_filed(ret: TdsReturn) -> dict:
    """The return as it was on the day of filing. A challan or a payee can be corrected here since; the department knows the filed one."""
    return TdsReturn.objects.filter(pk=ret.pk).values_list("as_filed", flat=True).first() or snapshot(ret)


def lock_salaries(ret: TdsReturn, locked: bool):
    """The figures of an employee are a computation. It is closed with the return that has the yearly salaries, and opened by a correction of it."""
    if not yearly(ret):
        return
    for comp in Computation.objects.filter(tds_salary__tan=ret.tan, tds_salary__fy=ret.fy, status="draft" if locked else "approved"):
        comp.status = "approved" if locked else "draft"
        comp.save()


# ---------------------------------------------------------------- what the department says

def said_by_department(ret: TdsReturn, status: str, on=None, note: str = "") -> TdsReturn:
    """The last word of the department on a filed return. It says nothing about what is in the return."""
    if not ret.locked:
        raise BusinessRuleError("This return is not filed yet.", status_code=409)
    if status not in FROM_DEPARTMENT:
        raise BusinessRuleError("Pick what the department says: accepted, rejected, or processed with or without defaults.")
    note = fields.text(note, 400, "Reason")
    if status == REJECTED and not note:
        raise BusinessRuleError("Write the reason for the rejection, as the portal gives it.")
    if on and (on > clock.today() or (ret.filed_on and on < ret.filed_on)):
        raise BusinessRuleError("Date: it is between the day of filing and today.", code="on")
    if status == REJECTED and ret.superseded and ret.status != REJECTED:
        raise BusinessRuleError("There is a later return of this quarter that starts from this one. Remove it first, if this one was rejected.", status_code=409)
    before = ret.status
    if before == CORRECTED:  # it stays corrected; what is said about it is kept as an event
        ret.events.create(status=status, note=note, on=on)
        return ret
    set_status(ret, status, note, on)
    if ret.kind == CORRECTION:
        if status == REJECTED:  # what the department has is the return before it
            last = ret.previous.events.exclude(status=CORRECTED).first()
            set_status(ret.previous, last.status if last else FILED, f"{returns.called(ret)} was rejected")
        elif before == REJECTED:
            set_status(ret.previous, CORRECTED, f"{returns.called(ret)} was not rejected after all")
    return ret


def facts(events, status: str = "") -> dict:
    """The three facts. None: not known. events: the latest first."""
    accepted = processed = defaults = None
    for e in events:
        if e.status in (PROCESSED, WITH_DEFAULTS) and processed is None and accepted is not False:
            processed, defaults = True, e.status == WITH_DEFAULTS
            accepted = True if accepted is None else accepted
        elif e.status in (ACCEPTED, REJECTED) and accepted is None:
            accepted = e.status == ACCEPTED
    return {"accepted": accepted, "processed": processed, "defaults": defaults}


def look_on(ret: TdsReturn) -> dt.date | None:
    """The day to look what became of it, as long as nothing is known. The portal itself says: after two days."""
    if ret.status != FILED or not ret.filed_on:
        return None
    return ret.filed_on + dt.timedelta(days=int(law.param("remind_status_after", ret.filed_on, ret.firm_id) or 0))


@transaction.atomic
def again(ret: TdsReturn) -> TdsReturn:
    """A rejected return was never filed. It stays on record as it was, and a new one starts from what was in it."""
    if ret.status != REJECTED:
        raise BusinessRuleError("Only a rejected return is filed again. A return that was accepted is changed by a correction.", status_code=409)
    new, moved = returns.next_of(ret, ret.kind, ret.previous if ret.kind == CORRECTION else None)
    if ret.kind == CORRECTION:
        from ..correct import base
        base.hand_on(ret, new, moved)
    lock_salaries(ret, False)
    set_status(new, DRAFT, f"Started from {returns.called(ret)}, which was rejected")
    return new


# ---------------------------------------------------------------- the page

def page(ret: TdsReturn, user) -> dict:
    found, why = (None, "") if ret.locked else review.checked(ret)
    done = {s.step: s for s in ret.steps.select_related("created_by", "make")}
    seen = done.get(TdsStep.REVIEWED)
    changed = bool(seen and not ret.locked and (found is None or found.fingerprint != seen.make.fingerprint))
    events = list(ret.events.select_related("created_by")[:SHOWN])
    receipt = ret.files.filter(kind="RECEIPT", note="").defer("content").select_related("created_by").first()
    make, way = (seen.make if seen else found), portal.way(ret)
    who = lambda s: {"by": str(s.created_by or ""), "at": s.created_at, "note": s.note} if s else {"by": "", "at": None, "note": ""}
    steps = [{"key": "FILE", "label": "File ready", "done": bool(make) and not changed, "by": str(make.created_by or "") if make else "", "at": make.created_at if make else None, "note": why if not make or changed else f"Checked with FVU {make.checker}, no errors"},
             {"key": TdsStep.REVIEWED, "label": "Reviewed by", "done": bool(seen) and not changed, **who(seen)}]
    for key, label in (TdsStep.UPLOADED, "Uploaded"), (TdsStep.VERIFIED, "Verified"):
        s = done.get(key)
        steps.append({"key": key, "label": label, "done": bool(s), **who(s), **({"note": s.get_how_display()} if s and s.how else {})})
    steps.append({"key": "RECEIPT", "label": "Receipt saved", "done": ret.locked, "by": next((str(e.created_by or "") for e in events if e.status == FILED), ""), "at": ret.filed_on, "note": f"Token number {ret.token_no}" if ret.token_no else ""})
    asked = next((e for e in events if e.status == REVIEW), None) if ret.status == REVIEW else None
    fee = interest.late_fee(ret)
    later = ret.tan.returns.filter(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter, number__gt=ret.number).exists()
    return {"id": ret.pk, "called": returns.called(ret), "status": ret.status, "status_label": ret.get_status_display(), "locked": ret.locked, "steps": steps, "why": why, "changed": changed, "make": make.pk if make else None,
            "values": way.values(ret, make), "package": ret.status == READY and not changed or bool(ret.locked and seen), "package_name": way.name(ret), "portal": way.page(ret), "submits": way.submits, "links": law.links(ret.law),
            "ways": [{"value": v, "label": label} for v, label in TdsStep.WAYS], "prepared_by": str(ret.prepared_by or "") if ret.prepared_by_id else "", "own": ret.prepared_by_id == user.pk, "asked": {"by": str(asked.created_by or ""), "at": asked.at, "note": asked.note} if asked else None,
            "accepted_warnings": [{"text": a.message, "reason": a.reason, "by": str(a.created_by or "")} for a in ret.accepted.select_related("created_by")] if ret.status in (REVIEW, READY) else [],
            "fee": {"days": fee["days"], "fee": fee["fee"], "left": fee["left"]} if not ret.locked and fee["fee"] else None,
            "token_no": ret.token_no, "ack_no": ret.ack_no, "filed_on": ret.filed_on, "receipt": reports.file_json(receipt) if receipt else None, "facts": facts(events), "look_on": look_on(ret), "look_now": bool((day := look_on(ret)) and day <= clock.today()),
            "events": [{"status": e.status, "label": e.get_status_display(), "note": e.note, "on": e.on, "at": e.at, "by": str(e.created_by or "")} for e in events], "said": [{"value": s, "label": label} for s, label in ret._meta.get_field("status").choices if s in FROM_DEPARTMENT],
            "elsewhere": ret.kind == REGULAR and ret.status in (DRAFT, REVIEW) and _has_something(ret), "token_known": _token_of_import(ret), "again": ret.status == REJECTED and not later, "correct": ret.locked and ret.status != REJECTED and not later,
            "nil": ret.kind == NIL_RETURN, "demo": ret.tan.demo, "can_approve": bool(getattr(user, "can_approve", False)), "can": rights.of(user)}


def _token_of_import(ret: TdsReturn) -> str:
    """An imported return file can name its own token number."""
    if ret.locked:
        return ""
    for layout in ret.imports.filter(kind="TDS_FILE", status="posted").order_by("-id").values_list("layout", flat=True)[:5]:
        text = str((layout or {}).get("token") or "")
        if len(text) == TOKEN_DIGITS and text.isdecimal():
            return text
    return ""


