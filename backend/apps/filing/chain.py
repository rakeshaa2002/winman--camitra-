"""
From an approved computation to a filed return.

  1. How the return will be verified is settled first, because each way needs something else from the client: a one-time
     password on the phone, a digital signature, or a signed paper. The status decides what is open (verification_options).
  2. make_ereturn() writes the file for the portal. Nothing that is still wrong passes: the rules of the sheet, the AIS
     comparison, the department's schema and its cross-checks.
  3. The file is uploaded on the portal by a person. file_return() records what came back: the date, the acknowledgement
     number and its PDF, and whether the return is verified.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re

from django.conf import settings
from django.db import transaction

from apps.core import clock, statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.core.validators import is_valid_aadhaar, mask_aadhaar
from apps.practice import settings as practice_settings

from . import checks, itr1, postfiling
from .info import answers
from .models import VERIFICATION, EReturn, Filing
from .schema import load, spoken

NEEDS = {
    "AADHAAR_OTP": "The client reads out the one-time password sent to the mobile number linked with Aadhaar.",
    "DSC": "The digital signature of the person verifying, registered on the portal.",
    "EVERIFY_LATER": "Nothing now. The return must be verified within {days} days of filing.",
    "ITR_V": "The client signs the ITR-V on paper; it must reach CPC Bengaluru within {days} days of filing.",
}
AT_ONCE = ("AADHAAR_OTP", "DSC")
KEPT_FIGURES = ("total_income", "tax_on_total_income", "net_tax_liability", "tds_tcs", "advance_tax", "sa_tax", "net_tax_payable", "balance_payable")


def verification_options(comp) -> list[dict]:
    """A company verifies by digital signature only. An HUF signs through its Karta, whichever way."""
    rules, regime = postfiling._rules(comp)
    days = int(rules.param(regime, "verify_within_days"))
    company = comp.assessee_status in (statuses.DOMESTIC_CO, statuses.FOREIGN_CO)
    who = statuses.TABLE[comp.assessee_status].signer
    return [{"code": code, "label": label, "needs": NEEDS[code].format(days=days) + (f" {who}" if who else "")} for code, label in VERIFICATION if code == "DSC" or not company]


def check_method(comp, method: str):
    if method not in [o["code"] for o in verification_options(comp)]:
        if method and comp.assessee_status in (statuses.DOMESTIC_CO, statuses.FOREIGN_CO):
            raise BusinessRuleError("A company verifies its return by digital signature (DSC) only.", code="verification")
        raise BusinessRuleError("Say first how the return will be verified.", code="verification")
    if comp.assessee_status == statuses.HUF and not str(answers(comp).get("verifier_name") or "").strip():
        raise BusinessRuleError("An HUF signs through its Karta. Enter the Karta under Verifier info on the ITR Info screen.", code="verification")


def _aadhaar(comp, given: str) -> str:
    """The full number, for the file only: the software keeps no more than the last four digits."""
    number, kept = "".join(str(given or "").split()), comp.client.aadhaar_masked
    if not number:
        if kept:
            raise BusinessRuleError(f"Enter the Aadhaar number ending {kept[-4:]}. It goes into the file and is not stored.", code="aadhaar")
        return ""
    if not is_valid_aadhaar(number):
        raise BusinessRuleError("This is not a valid Aadhaar number.", code="aadhaar")
    if kept and mask_aadhaar(number)[-4:] != kept[-4:]:
        raise BusinessRuleError(f"This is not the client's Aadhaar number: that one ends {kept[-4:]}.", code="aadhaar")
    return number


@transaction.atomic
def make_ereturn(comp, method: str, aadhaar: str = "") -> dict:
    """{"file_name", "content", "sha256"} for the portal. The file itself is not kept: it can hold the full Aadhaar number."""
    from apps.computation import forms, services
    from apps.computation.engine import Engine
    if comp.status == "filed":
        raise BusinessRuleError("This return is already filed.", code="filed")
    services.assert_ereturn_ready(comp)
    form = forms.decision(comp)
    if not form.schema_file:
        raise BusinessRuleError(f"This version makes the e-return of ITR-1 only. This return goes on {form.form}: prepare it on the portal with the figures of this sheet, then record it here as filed.", code="no_ereturn")
    engine = Engine(comp)
    result = engine.run()
    wrong = checks.ereturn_errors(comp, engine, result, form)
    if wrong:
        raise BusinessRuleError(f"The portal would refuse this return: {len(wrong)} error{'s' if len(wrong) > 1 else ''} to correct first. They are listed under Errors.", code="held_back", details={"errors": wrong})
    if comp.status != "approved":
        raise BusinessRuleError("The e-return is made once a reviewer has approved the computation.", code="not_approved")
    today, worked_to = clock.today(), engine.filing_date()
    if worked_to < today and (comp.expected_filing_date or worked_to <= engine.due_date() or len(set(payable_if_filed_on(comp, today))) > 1):
        raise BusinessRuleError(f"Interest and fee are worked out for filing by {worked_to:%d-%m-%Y}, and that day has passed. Reopen the computation and enter the day of filing at the top of the sheet.", code="filing_date")
    check_method(comp, method)
    if not re.fullmatch(r"SW[0-9]{8}", settings.CAMITRA_SOFTWARE_ID):
        raise BusinessRuleError("Every e-return carries the number the department gives to a software maker (SW and 8 digits). It is not set on this installation: "
                                "ask for it on the e-filing portal, and enter it as CAMITRA_SOFTWARE_ID in backend/.env.", code="no_software_id")
    doc, _ = itr1.build(comp, engine, result, answers(comp), aadhaar=_aadhaar(comp, aadhaar), software_id=settings.CAMITRA_SOFTWARE_ID)
    left = load(form.schema_file).check(doc)
    if left:  # only what is filled in at this moment can still be wrong
        raise BusinessRuleError(f"The e-return is not valid: {spoken(left[0].path[1:])}: {left[0].error}.", code="held_back")
    content = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    made = EReturn.objects.create(computation=comp, form=form.form, file_name=f"{comp.client.pan}_{form.form}_AY{comp.ay}.json", sha256=hashlib.sha256(content.encode()).hexdigest(), verification=method,
                                  figures={k: format(result.total(k), "f") for k in KEPT_FIGURES})
    Filing.objects.update_or_create(computation=comp, defaults={"verification": method})
    audit_event(comp, "ereturn", f"{form.form} e-return made, to be verified by {made.get_verification_display()}")
    return {"id": made.id, "file_name": made.file_name, "content": content, "sha256": made.sha256}


def payable_if_filed_on(comp, day: dt.date) -> tuple:
    """(tax payable with interest and fee as the sheet has it, the same worked out for filing on `day`)."""
    from apps.computation.engine import Engine
    due = lambda: Engine(comp).run().total("net_tax_payable")
    ours, kept = due(), comp.expected_filing_date
    comp.expected_filing_date = day
    try:
        return ours, due()
    finally:
        comp.expected_filing_date = kept


@transaction.atomic
def file_return(comp, user, method: str, filed_on: dt.date | None, ack_no: str = "", verified_on: dt.date | None = None, ack_file=None, as_it_stands: bool = False):
    """The return is filed on the portal, with the file made here or in another way. Where the day of filing changes the
    interest or the fee, that is said first; as_it_stands: it was filed with the figures of the sheet all the same."""
    from apps.computation.engine import indian
    from apps.computation import services
    check_method(comp, method)
    if filed_on is not None and filed_on > clock.today():
        raise BusinessRuleError("The date of filing cannot be in the future.")
    day = filed_on or clock.today()
    if comp.status == "approved":
        ours, then = payable_if_filed_on(comp, day)
        if ours != then:
            gap = f"Filed on {day:%d-%m-%Y}, tax, interest and fee come to Rs {indian(then)}; this computation shows Rs {indian(ours)}."
            if not as_it_stands:
                raise BusinessRuleError(f"{gap} Reopen it, enter that day as the expected filing date and check it again; or say that it was filed with these figures.", code="filing_date")
            audit_event(comp, "filing", f"{gap} Recorded as filed with the figures of the computation.")
    services.change_status(comp, "filed", user, filed_on, ack_no)
    filing, _ = Filing.objects.update_or_create(computation=comp, defaults={"verification": method})
    if ack_file is not None:
        store_acknowledgement(comp, ack_file)
    verified_on = verified_on or (comp.filed_on if method in AT_ONCE else None)
    if verified_on is None:
        postfiling.add_status(comp, "pending_verification", comp.filed_on, source="system")
    else:
        postfiling.add_status(comp, "verified", verified_on, filing.get_verification_display(), source="system")
    return comp


def store_acknowledgement(comp, file):
    """The PDF of the acknowledgement (ITR-V), kept against the return."""
    from apps.documents.services import upload_document
    if comp.status != "filed":
        raise BusinessRuleError("The acknowledgement belongs to a filed return.")
    filing, _ = Filing.objects.get_or_create(computation=comp)
    filing.ack_document = upload_document(comp.firm, comp.client, comp.ay, "ACKNOWLEDGEMENT", file)
    filing.save()
    return filing


def payload(comp) -> dict:
    filing = Filing.objects.filter(computation=comp).select_related("ack_document").first()
    doc = filing.ack_document if filing else None
    from apps.sheet import services as item_sheet
    default = practice_settings.resolve(comp.firm_id, comp.client, comp)["default_verification"]
    return {
        "item_sheet": item_sheet.before_filing(comp),
        "default_verification": {"value": default.value, "scope_label": default.said} if default.value else None,
        "computation_id": comp.id, "status": comp.status, "verification_options": verification_options(comp), "verification": filing.verification if filing else "",
        "verified_on": filing.verified_on.isoformat() if filing and filing.verified_on else None, "acknowledgement": {"id": doc.id, "name": doc.original_name} if doc else None,
        "aadhaar_masked": comp.client.aadhaar_masked, "software_id_set": bool(settings.CAMITRA_SOFTWARE_ID),
        "ereturns": [{"id": e.id, "form": e.form, "file_name": e.file_name, "sha256": e.sha256, "made_on": e.created_at.isoformat(), "verification": e.get_verification_display(), "figures": e.figures} for e in comp.ereturns.all()],
        "after": postfiling.detail(comp) if comp.status == "filed" else None,
    }
