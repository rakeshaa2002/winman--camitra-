"""
Asking the portal for what an import is made of. The import is there from the moment it was asked for, and waits: one request
for a return, one for each quarter of a GSTR-4A or month of a GSTR-2A. When the last answer has come it is read like a file.

Where this installation has no way to the portal, the same dialog takes the file the preparer downloaded there.
"""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.imports import staging
from apps.imports.models import StagedPart

from .. import registrations
from ..adapters import adapter
from ..models import HSN_SUMMARY, ROWS
from ..periods import MONTH, QUARTER, Period
from ..settings import transport_for

ASKED_FOR = {"GSTR4A_EXCEL": "GSTR4A", "GSTR2A_JSON": "GSTR2A", "GSTR2B_JSON": "GSTR2B"}  # statements: there is no return of them here


def why_not(reg, form: str) -> str:
    """Why this cannot be asked of the portal from here, or ''."""
    if form == "IMS":
        return "Fetching from the Invoice Management System is not built yet. Download the file there (Services > Returns > IMS Dashboard > Offline > Download Json) and choose it here."
    form = "GSTR4A" if form == "GSTR4" else form
    try:
        way = adapter(transport_for(reg, form).transport)
    except BusinessRuleError as exc:
        return exc.message
    return way.why_not()


def ask(reg, form: str, day, kind: str, user) -> dict:
    """Outside of a transaction, as everything that talks to the portal. {"import": ..., "waiting": the session, if somebody has to sign in}"""
    from .. import services
    from . import service
    period = service.period_for(reg, form, day)
    service.offer(reg, form, period, kind, "PORTAL")
    why = why_not(reg, form)
    if why:
        raise BusinessRuleError(why, code="not_connected")
    with transaction.atomic():
        imp = service._new(reg, form, period, kind, "PORTAL", "Fetched from the portal", status="waiting")
        imp.save()
        spans = [*Period.each(QUARTER, period.start, period.end)] if kind == "GSTR4A_EXCEL" else [*Period.each(MONTH, period.start, period.end)] if kind == "GSTR2A_JSON" else [period]
        parts = [StagedPart.objects.create(staged=imp, label=p.label, period_type=p.type, period_start=p.start, period_end=p.end) for p in spans if p.start <= timezone.localdate()]
        ret = None if kind in ASKED_FOR else registrations.open_return(reg, form, period.end)
        audit_event(imp, "gst_import", f"{imp.get_kind_display()} asked for from the portal, {period.label}")
    waiting = None
    for part in parts:
        work = {"do": services.FETCH, "registration": reg.id, "statement": ASKED_FOR[kind], "type": part.period_type, "day": part.period_start.isoformat(), "dataset": ROWS} if ret is None else {"do": services.FETCH, "ret": ret.id, "dataset": HSN_SUMMARY if kind == "GSTR9_HSN" else ROWS}
        try:
            got = services.start({**work, "part": part.id}, user)
        except BusinessRuleError as exc:
            StagedPart.objects.filter(pk=part.pk).update(error=exc.message)
            if len(parts) == 1:
                imp.status, imp.error = "failed", exc.message
                imp.save()
                raise
            continue
        waiting = got.get("waiting") or waiting
    imp.refresh_from_db()
    return {"import": imp, "waiting": waiting}


def attached(part: int, req):
    """The request was made: the part knows it from now on, so that it is found when the answer comes."""
    StagedPart.objects.filter(pk=part).update(request=req)


def arrived(req):
    for part in StagedPart.objects.filter(request=req, read_at=None).select_related("staged"):
        imp = part.staged
        if imp.status not in ("waiting", "failed"):
            continue
        part.read_at, part.error = timezone.now(), ""
        part.save()
        if not imp.parts.filter(read_at=None).exists():
            imp.status = "parsed"
            staging.process(imp)


def gave_up(req, note: str):
    for part in StagedPart.objects.filter(request=req, read_at=None).select_related("staged"):
        part.error = note[:500]
        part.save()
