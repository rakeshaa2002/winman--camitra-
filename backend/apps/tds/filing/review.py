"""
Somebody else looks at the return before it may be filed: the maker-checker of the income tax and GST parts of CA Mitra, with the same people
(User.can_approve) and the same rule, that nobody approves their own work.

What is approved is one checked file. If the return changes afterwards, that file is not the return any more, and the approval is worth nothing.
"""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from .. import deductions, fields, findings
from ..making import writer
from ..models import DRAFT, NIL_RETURN, READY, REVIEW, TdsMake, TdsReturn, TdsStatusEvent, TdsStep, locked_error


def set_status(ret: TdsReturn, status: str, note: str = "", on=None) -> TdsReturn:
    """Every status is an event of its own; the return has the last one."""
    ret.status = status
    ret.save()
    TdsStatusEvent.objects.create(ret=ret, status=status, note=note[:500], on=on)
    return ret


def checked(ret: TdsReturn, made: writer.Made | None = None) -> tuple[TdsMake | None, str]:
    """The checked file of the return as it stands now. Without one: why."""
    if ret.kind == NIL_RETURN:
        return None, "This quarter is declared nil. No return is filed for it."
    if said := writer.why_not(ret):
        return None, said
    mark = (made or writer.write(ret)).fingerprint
    if found := ret.makes.filter(fingerprint=mark, state=TdsMake.GOOD).first():
        return found, ""
    last = ret.makes.first()
    if last is None:
        return None, "The return file is not made yet."
    if last.fingerprint != mark:
        return None, "The return was changed after its file was made. Make the return file again."
    return None, {TdsMake.RUNNING: "The checking utility is looking at the file right now.", TdsMake.WRONG: "The checking utility found errors in the file.",
                  TdsMake.BY_HAND: "The file is made, and not checked yet. Bring the results of the checking utility back first."}.get(last.state, "The file is not checked. Make the return file again.")


def _file(ret: TdsReturn) -> TdsMake:
    found, why = checked(ret)
    if found is None:
        raise BusinessRuleError(why, code="not_checked", status_code=409)
    return found


@transaction.atomic
def ask(ret: TdsReturn, user, note: str = "") -> TdsReturn:
    """Draft -> under review. Who asks is the one who prepared it."""
    deductions.open_for_change(ret)
    if ret.status != DRAFT:
        raise BusinessRuleError("This return is under review already.", status_code=409)
    _file(ret)
    ret.prepared_by = user
    note = fields.text(note, 300, "Note")
    return set_status(ret, REVIEW, f"Sent for review{': ' + note if note else ''}")


@transaction.atomic
def approve(ret: TdsReturn, user, note: str = "") -> TdsReturn:
    """Under review -> ready to file."""
    if not getattr(user, "can_approve", False):
        raise BusinessRuleError("Only a reviewer or partner can approve.", status_code=403)
    if ret.status != REVIEW:
        raise BusinessRuleError("This return is not under review.", status_code=409)
    if ret.prepared_by_id == user.id:
        raise BusinessRuleError("The preparer cannot approve their own return (maker-checker).", status_code=403)
    make = _file(ret)
    count = findings.of(ret)["count"]
    if count["errors"] or count["warnings"]:
        raise BusinessRuleError(f"There {'is' if count['errors'] + count['warnings'] == 1 else 'are'} {count['errors'] + count['warnings']} open on the list of errors. Send the return back.", code="open", status_code=409)
    note = fields.text(note, 300, "Note")
    TdsStep.objects.create(ret=ret, step=TdsStep.REVIEWED, make=make, note=note)
    ret.reviewed_by, ret.reviewed_at = user, timezone.now()
    return set_status(ret, READY, f"Approved{': ' + note if note else ''}")


@transaction.atomic
def send_back(ret: TdsReturn, user, note: str) -> TdsReturn:
    """The reviewer wants something changed. What it is stays with the return."""
    if not getattr(user, "can_approve", False):
        raise BusinessRuleError("Only a reviewer or partner sends a return back.", status_code=403)
    if ret.status not in (REVIEW, READY):
        raise BusinessRuleError("This return is not under review.", status_code=409)
    note = fields.text(note, 300, "Note")
    if not note:
        raise BusinessRuleError("Say what has to be looked at again. It is kept with the return.")
    return _draft(ret, f"Sent back: {note}")


@transaction.atomic
def take_back(ret: TdsReturn, user) -> TdsReturn:
    """The preparer takes it back to work on it. The approval is gone with it."""
    if ret.locked:
        raise locked_error()
    if ret.status not in (REVIEW, READY):
        raise BusinessRuleError("This return is a draft.", status_code=409)
    return _draft(ret, "Taken back to draft")


def _draft(ret: TdsReturn, note: str) -> TdsReturn:
    if ret.steps.filter(step=TdsStep.VERIFIED).exists():
        raise BusinessRuleError("This return is marked as verified on the portal, so it is submitted. If it is not, take that mark back first.", code="submitted", status_code=409)
    for s in ret.steps.all():
        s.delete()
    ret.reviewed_by = ret.reviewed_at = None
    return set_status(ret, DRAFT, note)

