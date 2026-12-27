"""
Where every return of the firm stands: one phase at a time, with an owner and the day it was entered.

  not started -> in preparation -> awaiting client -> ready for review -> reviewed -> filed -> awaiting verification
  -> verified -> processed -> closed

Nobody moves a return by hand. The phase follows from what has been done to it: the first figure, the status given by the
preparer and the reviewer, and from "filed" onwards what the department reports (filing/postfiling.py, fed by the polling
job). Only "awaiting client" is said by a person, because the software cannot know it.

phase_of() reads the phase, sync() writes it down when it has changed. sync() runs after every recalculation, change of
status and filing status, so a return found without a phase (made before there were phases) gets one there too.
"""
from __future__ import annotations

import datetime as dt

from django.db import transaction
from django.db.models import Count, Exists, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core.ay import ay_start
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client, User

from .models import PHASES, ReturnPhase

LABELS = dict(PHASES)
PREPARING = ("not_started", "in_preparation", "awaiting_client")
AFTER_FILING = {  # the last filing status -> the phase
    "filed": "filed", "pending_verification": "awaiting_verification",
    "verified": "verified", "under_processing": "verified", "defect_answered": "verified", "transferred_ao": "verified",
}  # any other: the department has acted on the return, "processed"
DISCARDED = "The return was discarded: a fresh one is to be filed."
PAGE = 100


def present(comp) -> ReturnPhase | None:
    return ReturnPhase.objects.filter(computation=comp, left_at=None).select_related("owner").first()


def phase_of(comp, now: ReturnPhase | None = None) -> tuple[str, dt.date | None]:
    """(phase, the day it began where the law or the portal gives one)."""
    if comp.status == "filed":
        if comp.filing_section == "DISCARDED":
            return "not_started", comp.filed_on
        from apps.filing.models import PostFiling
        post = PostFiling.objects.filter(computation=comp).first()
        if post is not None and post.closed:
            return "closed", timezone.localdate(post.closed_at) if post.closed_at else None
        last = comp.filing_statuses.order_by("on", "id").last()
        return AFTER_FILING.get(last.state, "processed") if last else "filed", last.on if last else comp.filed_on
    if comp.status == "approved":
        return "reviewed", None
    if comp.status == "review":
        return "ready_for_review", None
    if now is not None and now.phase in ("in_preparation", "awaiting_client"):
        return now.phase, None
    if now is not None and now.phase not in PREPARING:
        return "in_preparation", None  # sent back by the reviewer, or reopened
    begun = comp.rows.filter(value__isnull=False).exists() or comp.schedules.exists()
    return "in_preparation" if begun else "not_started", None


def _start_of(day: dt.date) -> dt.datetime:
    return timezone.make_aware(dt.datetime.combine(day, dt.time()))


def _found_since(comp, phase: str) -> dt.datetime:
    """For a return that has no phase yet: since when it has been where it is, as far as the log tells."""
    if phase == "not_started":
        return comp.created_at
    log = AuditLog.objects.filter(model="computation.Computation", record_id=str(comp.pk), action="status").order_by("-timestamp").first()
    return log.timestamp if log else comp.created_at


def _owner_for(comp, phase: str, now: ReturnPhase | None):
    """Preparing and filing stay with the preparer; a review goes back to whoever reviewed it before, or to the reviewer with the fewest waiting."""
    earlier = ReturnPhase.objects.filter(computation=comp, owner__isnull=False, owner__is_active=True).select_related("owner").order_by("-id")
    if phase == "ready_for_review":
        before = earlier.filter(phase=phase).first()
        if before:
            return before.owner
        return (User.objects.filter(firm_id=comp.firm_id, is_active=True, role__in=("reviewer", "partner")).exclude(pk=comp.prepared_by_id)
                .annotate(waiting=_waiting()).order_by("waiting", "username").first())
    before = earlier.exclude(phase="ready_for_review").first()
    return before.owner if before else comp.prepared_by


def _waiting():
    """How many returns wait for the review of a user."""
    waiting = ReturnPhase.objects.filter(owner=OuterRef("pk"), phase="ready_for_review", left_at=None).order_by().values("owner").annotate(n=Count("id")).values("n")
    return Coalesce(Subquery(waiting, output_field=IntegerField()), 0)


@transaction.atomic
def sync(comp, form: str = "") -> ReturnPhase:
    """Writes down the phase if it has changed, and the form for the filter of the list."""
    now = present(comp)
    phase, on = phase_of(comp, now)
    if now is not None and now.phase == phase:
        if form and now.form != form:
            now.form = form
            now.save()
        return now
    moment = timezone.now()
    entered = _start_of(on) if on and on < timezone.localdate() else moment if now is not None else _found_since(comp, phase)
    if now is not None:
        now.left_at = moment
        now.save()
    return ReturnPhase.objects.create(computation=comp, phase=phase, owner=_owner_for(comp, phase, now), entered_at=entered,
                                      form=form or (now.form if now else comp.itr_form), note=DISCARDED if comp.filing_section == "DISCARDED" else "")


# ---------------------------------------------------------------- what a person says

def await_client(comp, note: str) -> ReturnPhase:
    now = sync(comp)
    note = str(note or "").strip()
    if comp.status != "draft":
        raise BusinessRuleError("Only a return in preparation can wait for the client.")
    if not note:
        raise BusinessRuleError("Write what the client still has to give.")
    if now.phase == "awaiting_client":
        now.note = note[:300]
        now.save()
        return now
    return _move(comp, now, "awaiting_client", note)


def resume(comp) -> ReturnPhase:
    now = sync(comp)
    if now.phase != "awaiting_client":
        raise BusinessRuleError("This return is not waiting for the client.")
    return _move(comp, now, "in_preparation")


@transaction.atomic
def _move(comp, now: ReturnPhase, phase: str, note: str = "") -> ReturnPhase:
    now.left_at = timezone.now()
    now.save()
    return ReturnPhase.objects.create(computation=comp, phase=phase, owner=now.owner, entered_at=now.left_at, form=now.form, note=note[:300])


def assign(comp, owner: User) -> ReturnPhase:
    now = sync(comp)
    if owner.firm_id != comp.firm_id or not owner.is_active:
        raise BusinessRuleError("This person is not in the firm.", status_code=404)
    if now.phase == "ready_for_review":
        if not owner.can_approve:
            raise BusinessRuleError(f"{owner.username} is a preparer. A review needs a reviewer or partner.")
        if owner.pk == comp.prepared_by_id:
            raise BusinessRuleError("The preparer cannot review their own computation (maker-checker).")
    now.owner = owner
    now.save()
    return now


# ---------------------------------------------------------------- the list

def _days(entered: dt.datetime) -> int:
    return max((timezone.localdate() - timezone.localdate(entered)).days, 0)


def _line(p: ReturnPhase) -> dict:
    c = p.computation
    return {"computation_id": c.pk, "client": {"id": c.client_id, "name": c.client.name, "pan": c.client.pan}, "ay": c.ay, "form": p.form or c.itr_form, "phase": p.phase, "phase_label": LABELS[p.phase],
            "owner": p.owner.username if p.owner_id else None, "owner_id": p.owner_id, "entered_on": timezone.localdate(p.entered_at).isoformat(), "days": _days(p.entered_at), "note": p.note,
            "filing_section": c.filing_section, "by_hand": c.status == "draft"}


def _no_return(client: Client, ay: str) -> dict:
    """A client of the firm for whom nobody has begun: waiting since the year opened, or since the client came."""
    since = max(client.created_at, _start_of(ay_start(ay)))
    return {"computation_id": None, "client": {"id": client.pk, "name": client.name, "pan": client.pan}, "ay": ay, "form": "", "phase": "not_started", "phase_label": LABELS["not_started"], "owner": None, "owner_id": None,
            "entered_on": timezone.localdate(since).isoformat(), "days": _days(since), "note": "", "filing_section": "", "by_hand": False}


def catch_up(firm):
    """Returns that nobody has opened since there are phases."""
    from apps.computation.models import Computation
    for comp in Computation.objects.filter(~Exists(ReturnPhase.objects.filter(computation=OuterRef("pk"), left_at=None)), firm=firm, client__employee_of=None).select_related("client", "prepared_by"):
        sync(comp)


def _whole_number(value, what: str) -> int | None:
    if value in (None, ""):
        return None
    if not str(value).isdigit():
        raise BusinessRuleError(f"{what}: a whole number.")
    return int(value)


def listing(firm, ay: str = "", phase: str = "", owner: str = "", form: str = "", min_days: str = "", q: str = "", page: int = 1) -> dict:
    """Every return of the firm, the longest in its phase first. Counts per phase follow the other filters."""
    from apps.computation.models import Computation, SheetNode
    if phase and phase not in LABELS:
        raise BusinessRuleError(f"Unknown phase '{phase}'.")
    owner_id, least = _whole_number("" if owner == "none" else owner, "Owner"), _whole_number(min_days, "Days in the phase")
    catch_up(firm)
    years = sorted({*SheetNode.objects.values_list("ay", flat=True).distinct(), *Computation.objects.filter(firm=firm).values_list("ay", flat=True)}, reverse=True)
    ay = ay or (years[0] if years else "")
    rows = [_line(p) for p in ReturnPhase.objects.filter(left_at=None, computation__firm=firm, computation__superseded_by__isnull=True, **({"computation__ay": ay} if ay != "all" else {}))
            .select_related("computation__client", "owner")]
    if ay and ay != "all":
        rows += [_no_return(c, ay) for c in Client.objects.filter(firm=firm).exclude(computations__ay=ay)]
    forms = sorted({r["form"] for r in rows if r["form"]})
    text = q.strip().lower()
    rows = [r for r in rows if (owner_id is None or r["owner_id"] == owner_id) and (owner != "none" or r["owner_id"] is None) and (not form or r["form"] == form)
            and (least is None or r["days"] >= least) and (not text or text in r["client"]["name"].lower() or text in r["client"]["pan"].lower())]
    counts = {p: 0 for p in LABELS}
    for r in rows:
        counts[r["phase"]] += 1
    if phase:
        rows = [r for r in rows if r["phase"] == phase]
    rows.sort(key=lambda r: (-r["days"], r["client"]["name"].lower(), r["ay"]))
    pages = max(1, -(-len(rows) // PAGE))
    page = min(max(page, 1), pages)
    return {"rows": rows[(page - 1) * PAGE:page * PAGE], "total": len(rows), "page": page, "pages": pages, "counts": counts, "phases": [{"code": c, "label": label} for c, label in PHASES], "years": years, "ay": ay,
            "forms": forms, "people": people(firm)}


def people(firm) -> list[dict]:
    return [{"id": u.pk, "username": u.username, "role": u.get_role_display(), "can_approve": u.can_approve} for u in User.objects.filter(firm=firm, is_active=True).order_by("username")]


def detail(comp) -> dict:
    """One return: where it is, and the way it came."""
    now = sync(comp)
    way = [{"phase": p.phase, "label": LABELS[p.phase], "owner": p.owner.username if p.owner_id else None, "entered_on": timezone.localdate(p.entered_at).isoformat(), "left_on": timezone.localdate(p.left_at).isoformat() if p.left_at else None,
            "days": _days(p.entered_at) if p.left_at is None else max((timezone.localdate(p.left_at) - timezone.localdate(p.entered_at)).days, 0), "note": p.note} for p in comp.phases.select_related("owner")]
    return {**_line(now), "history": way, "people": people(comp.firm)}
