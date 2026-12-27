"""
Work with the GST portal: sending a return, fetching a dataset, following what was asked, reading the taxpayer's profile.

HOW A PIECE OF WORK GOES
  start()      if there is a session, the work is done in it. If not, signing in comes first. When that needs a person, the
               session waits with the work in it, nothing has failed, and give_code() goes on from there
  a request    what the portal answers later. While it does, the return is locked (GstReturn.lock). Every look at it is kept
               as a GstPortalAttempt
  re-reading   after an upload the return is asked for again by itself: the portal decides what it keeps (drift.py)
  poll()       looks after the requests by itself (manage.py poll_gst). It uses sessions that are open and never causes a
               one-time password to be sent to a client's phone

None of this runs inside a transaction: the log of the login's use, and the request, must stand even if the call fails.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import drift, entries, registrations, rules, vault
from . import kept as records
from .adapters import Adapter, Answer, Challenge, Job, NotSure, PortalError, SignInOver, adapter, gstn_json
from .models import (BY_HAND, DATASETS, DELETING, DOWNLOAD, EDITED, FORM_NAMES, GST_PORTAL, NOT_SENT, PORTALS, PROCESSED, QUEUED, IN_PROGRESS, REPORT_ASKED, REPORT_READY, REREAD, SENT, UNANSWERED, UPLOAD, VALIDATED, WITH_ERROR,
                     GstPortalAttempt, GstPortalDocument, GstPortalRequest, GstRegistration, GstReturn, GstSession, GstTurnover)
from .periods import Period
from .settings import transport_for

SEND, FETCH, CHECK, PROFILE = "send", "fetch", "check", "profile"
STEPS_AT_ONCE = 2  # news of errors leads straight on to asking for the report


@dataclass
class Task:
    """A piece of work, from the few values a waiting session keeps of it."""
    do: str
    reg: GstRegistration
    portal: str
    transport: str
    ret: GstReturn | None = None
    dataset: str = "MAIN"
    request: GstPortalRequest | None = None
    statement: str = ""  # one the portal makes: there is no return of it here
    span: Period | None = None
    part: int | None = None  # of an import that waits for it (intake/fetching.py)

    @property
    def form(self) -> str:
        on = self.request or self.ret
        return on.form if on else self.statement

    @property
    def of(self) -> Period | None:
        on = self.request or self.ret
        return on.period if on else self.span

    @property
    def period(self) -> str:
        return self.of.label if self.of else ""

    @property
    def purpose(self) -> str:
        form = FORM_NAMES[self.form] if self.form else ""
        extra = f" ({DATASETS.get(self.dataset, self.dataset)})" if self.dataset != "MAIN" else ""
        return {SEND: f"Send {form}{extra}", FETCH: f"Fetch {form}{extra}", CHECK: f"Ask about {form}{extra}", PROFILE: "Read type, filing scheme and turnover"}[self.do]


def _task(work: dict) -> Task:
    if work["do"] == CHECK:
        req = GstPortalRequest.objects.select_related("registration", "ret").get(pk=work["request"])
        return Task(CHECK, req.registration, req.portal, req.transport, req.ret, req.dataset, req)
    if work["do"] == PROFILE:
        reg = GstRegistration.objects.get(pk=work["registration"])
        return Task(PROFILE, reg, work.get("portal") or GST_PORTAL, transport_for(reg, "GSTR1").transport)
    if "statement" in work:
        reg, form = GstRegistration.objects.get(pk=work["registration"]), work["statement"]
        return Task(FETCH, reg, GST_PORTAL, transport_for(reg, form).transport, None, work.get("dataset") or "MAIN", None, form, Period.containing(work["type"], dt.date.fromisoformat(work["day"])), work.get("part"))
    ret = GstReturn.objects.select_related("registration").get(pk=work["ret"])
    return Task(work["do"], ret.registration, GST_PORTAL, transport_for(ret.registration, ret.form, ret).transport, ret, work.get("dataset") or "MAIN", part=work.get("part"))


def _wait(what: str) -> dt.datetime:
    now = timezone.now()
    return now + dt.timedelta(minutes=int(rules.value("wait_minutes", timezone.localdate(now), what)))


def _told(login, step, *args):
    """One call of an adapter. What goes wrong is told without anything secret in it."""
    try:
        return step(login, *args)
    except (SignInOver, NotSure, BusinessRuleError):
        raise
    except PortalError as exc:
        text = str(exc)
        raise BusinessRuleError("The portal refused the login." if login.password and login.password in text else text, code="portal") from None
    except Exception as exc:
        raise BusinessRuleError(f"The session with the portal failed ({type(exc).__name__}).", code="portal") from None


# ---------------------------------------------------------------- signing in

def _session(task: Task) -> GstSession | None:
    return GstSession.objects.filter(registration=task.reg, portal=task.portal, transport=task.transport, state__in=(GstSession.WAITING, GstSession.OPEN)).first()


def _over(session: GstSession | None) -> bool:
    return session is None or bool(session.expires_at and session.expires_at <= timezone.now())


def _keep(session: GstSession, got, said: dict):
    session.expires_at, session.sealed_state = got.expires_at, vault.seal(got.kept)
    if isinstance(got, Challenge):
        session.state, session.asked_for, session.picture = GstSession.WAITING, got.asked_for, got.picture
        said["outcome"] = "Waits for a person: captcha or one-time password"
    else:
        session.state, session.asked_for, session.picture = GstSession.OPEN, "", ""
        said["outcome"] = "Signed in"
    session.save()


def start(work: dict, user) -> dict:
    """{"done": ...} or, if a person has to help with signing in, {"waiting": the session}."""
    task = _task(work)
    way = adapter(task.transport)
    if way.by_hand:
        raise BusinessRuleError("This goes to the portal by hand: the file is made with the steps of the return (Validate, Upload), and what the portal answers is entered there.", code="by_hand")
    why = way.why_not()
    if why:
        raise BusinessRuleError(why, code="not_connected")
    if task.do == SEND:  # every check that can run here, before anything leaves, and before anybody is asked for a code
        from . import lifecycle
        lifecycle.ensure_validated(task.ret)
    if task.portal not in way.portals:
        raise BusinessRuleError(f"The {dict(PORTALS)[task.portal]} cannot be reached this way.", code="no_transport")
    for again in (False, True):
        session = _session(task)
        if not _over(session) and session.state == GstSession.WAITING:
            if work not in session.work:
                session.work = [*session.work, work]
                session.save()
            return {"waiting": session}
        if _over(session):
            session = _sign_in(task, way, session, work, user)
            if session.state == GstSession.WAITING:
                return {"waiting": session}
        try:
            return {"done": _do(task, way, session, user)}
        except SignInOver:
            session.state, session.sealed_state = GstSession.ENDED, ""
            session.save()
            if again:
                raise BusinessRuleError("The portal ended the session twice. Try again later.", code="portal") from None
            if user is None and way.needs_person:
                raise BusinessRuleError("The session with the portal is over. Somebody has to sign in again.", code="sign_in") from None


def _sign_in(task: Task, way: Adapter, session: GstSession | None, work: dict, user) -> GstSession:
    if user is None and way.needs_person:
        raise BusinessRuleError("Somebody has to sign in on the portal first.", code="sign_in")
    waiting = session.work if session and session.state == GstSession.WAITING else []
    session = session or GstSession(registration=task.reg, portal=task.portal, transport=task.transport)
    with vault.login(task.reg, way.credential(task.portal), user, f"Sign in to the {dict(PORTALS)[task.portal]}: {task.purpose}", task.period) as (login, said):
        try:
            got = _told(login, way.sign_in)
        except SignInOver as exc:
            raise BusinessRuleError(str(exc), code="portal") from None
        session.work = [w for w in waiting if w != work] + ([work] if isinstance(got, Challenge) else [])
        _keep(session, got, said)
    return session


def give_code(session: GstSession, code: str, user) -> dict:
    """The captcha or the one-time password. Goes on with everything that waited for it. A wrong code only means a new one."""
    if session.state != GstSession.WAITING:
        raise BusinessRuleError("Nobody is asked for a code here any more.")
    if not str(code or "").strip():
        raise BusinessRuleError("Type the code.")
    way = adapter(session.transport)
    with vault.login(session.registration, way.credential(session.portal), user, f"Second step of signing in to the {session.get_portal_display()}") as (login, said):
        try:
            got = _told(login, way.answer, vault.unseal(session.sealed_state), str(code))
        except SignInOver:
            got = _told(login, way.sign_in)
        _keep(session, got, said)
    if session.state == GstSession.WAITING:
        return {"waiting": session}
    works, session.work = session.work, []
    session.save()
    done, failed = [], []
    for work in works:
        try:
            result = start(work, user)
            if "waiting" in result:
                return result
            done.append(result["done"])
        except BusinessRuleError as exc:
            failed.append(exc.message)
    return {"done": done, "failed": failed}


# ---------------------------------------------------------------- the work itself

def _do(task: Task, way: Adapter, session: GstSession, user):
    kept = vault.unseal(session.sealed_state)
    with vault.login(task.reg, way.credential(task.portal), user, task.purpose, task.period) as (login, said):
        step = {SEND: _send, FETCH: _fetch, CHECK: _check, PROFILE: _profile}[task.do]
        result = step(task, way, login, kept, user)
        if isinstance(result, GstPortalRequest):
            said["outcome"] = f"{result.get_status_display()}{' - ' + result.reference if result.reference else ''}"
        return result


def _job(on, dataset: str, reg) -> Job:
    """on: a return, a request or a piece of work"""
    return Job(on.form, (on.of if isinstance(on, Task) else on.period).portal_code, reg.gstin, dataset)


def _ask(task: Task, direction: str, sent=(), tables=None) -> GstPortalRequest:
    p = task.of
    return GstPortalRequest.objects.create(
        firm=task.reg.firm, portal=task.portal, registration=task.reg, ret=task.ret, form=task.form, period_type=p.type, period_start=p.start, period_end=p.end, dataset=task.dataset,
        direction=direction, transport=task.transport, sent_rows=[{"table": r.TABLE, "id": r.pk, "key": r.key_text, "delete": r.portal_state == DELETING} for r in sent], whole=tables or {})


def _first_call(req: GstPortalRequest, user, login, step, *args) -> GstPortalRequest:
    """The request stands before the call is made: from then on the return is locked. If the portal does not take it, it is given up."""
    try:
        got = _told(login, step, *args)
        if req.direction == UPLOAD and not got.reference and got.status in (QUEUED, IN_PROGRESS):
            raise NotSure("The portal gave no number for this upload. Look on the portal whether it is there before sending it again.")
    except SignInOver:
        _give_up(req, user, "The session was over before it was sent.")
        raise
    except NotSure as exc:
        _give_up(req, user, str(exc))
        raise BusinessRuleError(str(exc), code="not_sure") from None
    except BusinessRuleError as exc:
        _give_up(req, user, f"Not taken: {exc.message}")
        raise
    return _record(req, user, "Asked for" if req.direction == DOWNLOAD else "Sent", got)


def _send(task: Task, way, login, kept, user) -> GstPortalRequest:
    from . import lifecycle, whole
    tables: dict = {}
    with transaction.atomic():
        ret = task.ret.take()  # a step on its way, not a change of its data
        if ret.form in lifecycle.FORMS and ret.state != VALIDATED:
            raise BusinessRuleError(f"Validate {ret} first: it was changed since the checks here last passed.", code="not_validated")
        going = [r for r in entries.rows(ret, NOT_SENT, EDITED, DELETING) if r.SENT]
        if ret.form == "GSTR3B":
            going, data = [], [{"table": "GSTR3B", "key": "summary", "delete": False, "figures": lifecycle.summary_figures(ret)}]
        else:
            data, tables = whole.load(ret, going)
            if not data:
                raise BusinessRuleError("There is nothing to send: the portal has every row as it is here.", code="nothing")
        req = _ask(task, UPLOAD, going, tables)
    return _first_call(req, user, login, way.upload, kept, _job(task.ret, task.dataset, task.reg), data)


def _fetch(task: Task, way, login, kept, user) -> GstPortalRequest:
    with transaction.atomic():
        GstReturn.objects.select_for_update().filter(pk=task.ret.pk).first() if task.ret else GstRegistration.objects.select_for_update().get(pk=task.reg.pk)
        there = GstPortalRequest.objects.filter(registration=task.reg, form=task.form, period_start=task.of.start, period_end=task.of.end, dataset=task.dataset, direction=DOWNLOAD, status__in=UNANSWERED, released_at=None).first()
        if there:
            raise BusinessRuleError(f"{there.what} was asked for already, on {timezone.localtime(there.submitted_at):%d-%m-%Y %H:%M}. Use 'Check now'.", code="asked")
        req = _ask(task, DOWNLOAD)
        if task.part:
            from .intake import fetching
            fetching.attached(task.part, req)
    return _first_call(req, user, login, way.ask, kept, _job(task, task.dataset, task.reg))


def _check(task: Task, way, login, kept, user) -> GstPortalRequest:
    req = task.request
    job = _job(req, req.dataset, task.reg)
    for _ in range(STEPS_AT_ONCE):
        if not req.outstanding:
            break
        before = req.status
        if before in (QUEUED, IN_PROGRESS):
            step, args, said = way.look, (kept, job, req.reference, req.direction), "Looked"
        elif before == WITH_ERROR:
            step, args, said = way.ask_error_report, (kept, job, req.reference), "Asked for the error report"
        else:
            step, args, said = way.error_report, (kept, job, req.reference), "Looked for the error report"
        try:
            got = _told(login, step, *args)
        except (NotSure, BusinessRuleError) as exc:
            text = exc.message if isinstance(exc, BusinessRuleError) else str(exc)
            GstPortalAttempt.objects.create(request=req, user=user, step=said, reference=req.reference, status=req.status, note=text[:300])
            GstPortalRequest.objects.filter(pk=req.pk).update(poll_after=_wait("RETRY"))
            raise BusinessRuleError(text, code="portal") from None
        req = _record(req, user, said, got)
        if req.status != WITH_ERROR:
            break
    if req.direction == UPLOAD and not req.outstanding:
        _read_again(task, way, login, kept, user)
    return req


def _read_again(task: Task, way, login, kept, user):
    """After an upload the portal may have changed what it was sent, so it is asked what it has now. That this fails is said with
    the return; the upload itself is not undone by it."""
    if task.form not in way.reads:
        drift.not_read(task.ret.pk, "this way to the portal cannot fetch its rows.")
        return
    try:
        _fetch(Task(FETCH, task.reg, task.portal, task.transport, task.ret, REREAD), way, login, kept, user)
    except (SignInOver, NotSure, BusinessRuleError) as exc:
        text = exc.message if isinstance(exc, BusinessRuleError) else str(exc)
        drift.not_read(task.ret.pk, text if text.endswith(".") else f"{text}.")


def _profile(task: Task, way, login, kept, user) -> dict:
    got, notes = _told(login, way.profile, kept), []
    with transaction.atomic():
        for type_, category, start_ in sorted(got.types, key=lambda t: t[2]):
            notes += _taken(registrations.set_type, task.reg.type_spans, {"tax_payer_type": type_}, start_, task.reg, type_, start_, category)
        for scheme, start_ in sorted(got.schemes, key=lambda s: s[1]):
            notes += _taken(registrations.set_scheme, task.reg.schemes, {"scheme": scheme}, start_, task.reg, scheme, start_)
        for fy, measure, amount in got.turnovers:
            GstTurnover.objects.update_or_create(registration=task.reg, financial_year=fy, measure=measure, defaults={"amount": amount, "read_at": timezone.now()})
    return {"types": len(got.types), "schemes": len(got.schemes), "turnovers": len(got.turnovers), "notes": notes}


def _taken(put, spans, same: dict, start_, *args) -> list[str]:
    """Enters one span of the portal, unless it is there. What was typed for a later day is not thrown away but reported."""
    there = spans.filter(valid_from=start_, **same).first()
    if there:
        if there.source != "PORTAL":
            there.source = "PORTAL"
            there.save()
        return []
    try:
        with transaction.atomic():
            put(*args, source="PORTAL")
        return []
    except BusinessRuleError as exc:
        return [exc.message]


# ---------------------------------------------------------------- what the portal answered

@transaction.atomic
def _record(req: GstPortalRequest, user, step: str, got: Answer) -> GstPortalRequest:
    """Enters an answer: one line in the history, the new state, and when it is final what follows from it for the rows."""
    now = timezone.now()
    req = GstPortalRequest.objects.select_for_update().get(pk=req.pk)
    if not req.outstanding:  # somebody else looked at the same moment
        return req
    if got.file is not None and got.document is None:  # the report as the portal serves it: a zip, unpacked here
        try:
            got.document = gstn_json.unpacked(got.file)
            got.failures = got.failures or gstn_json.failures(got.document)
        except PortalError as exc:
            got.note = (got.note or str(exc))[:300]
    req.reference = got.reference or req.reference
    states = [got.status]
    if got.status == WITH_ERROR and (got.document is not None or got.failures):  # the report came along with the bad news
        states.append(REPORT_READY)
    doc = None
    if states[-1] == REPORT_READY:
        doc = GstPortalDocument.objects.create(registration=req.registration, kind="ERROR_REPORT", content={"failures": [asdict(f) for f in got.failures], "report": got.document})
        req.error_ref = doc
    elif states[-1] == PROCESSED and got.document is not None:
        req.result_ref = GstPortalDocument.objects.create(registration=req.registration, kind="RESULT", content=got.document)
    for state in states:
        GstPortalAttempt.objects.create(request=req, user=user, step=step, reference=req.reference, status=state, note=got.note[:300], error_report=doc if state == REPORT_READY else None)
    req.status = states[-1]
    if req.outstanding:
        req.poll_after = _wait("ERROR_REPORT" if req.status in (WITH_ERROR, REPORT_ASKED) else req.direction)
        if req.status == WITH_ERROR:
            req.poll_after = now  # nothing to wait for: the report has still to be asked for
    else:
        req.poll_after, req.completed_at = None, now
    req.save()
    if not req.outstanding:
        if req.direction == UPLOAD:
            _enter_result(req, got)
        elif req.result_ref and req.ret and req.dataset == REREAD:
            drift.enter(req, got.document)
        elif req.result_ref:
            if req.ret and isinstance(got.document.get("cells"), dict):
                entries.pull_cells(req.ret, got.document["cells"])
            from .intake import fetching  # late: it starts requests through this module
            fetching.arrived(req)
    if req.direction == UPLOAD:
        from . import lifecycle
        lifecycle.on_answer(req, got)
    return req


def _enter_result(req: GstPortalRequest, got: Answer):
    """Row by row: what the portal took is on the portal, what it refused stays as it was, with the reason."""
    about = {(f.table, f.key): f.message for f in got.failures if f.key}
    sent = {(r["table"], r["key"]) for r in req.sent_rows}
    of_table = {f.table: f.message for f in reversed(got.failures) if f.table in req.whole and not f.key}  # a table that went as a whole is refused as a whole
    loose = [f.message for f in got.failures if (f.table, f.key) not in sent and (f.key or f.table not in of_table)]
    if req.status == REPORT_READY and not about and not loose and not of_table:
        loose = ["The portal reported errors without saying where."]
    if req.whole and (of_table or loose or got.nothing_taken):  # kept with the upload is only what the portal took
        req.whole = {} if loose or got.nothing_taken else {k: v for k, v in req.whole.items() if k not in of_table}
        req.save()
    if not req.sent_rows:
        return
    # only what the portal confirms is removed here, and a record of it is kept first: what is here never gets ahead of the portal
    with records.one_record(req.ret, f"Deleted on the portal: confirmed for upload {req.reference}.", request=req):
        for r in req.sent_rows:
            row = entries.table(r["table"]).objects.filter(pk=r["id"]).first()
            if row is None:
                continue
            wrong = about.get((r["table"], r["key"])) or of_table.get(r["table"])
            if wrong is None and (got.nothing_taken or loose):  # it cannot be said that this one is there, so it is not
                wrong = "The portal took nothing of this upload." if got.nothing_taken and not loose else f"Not certain: the portal reported an error that names no row ({loose[0]})."
            if wrong is not None:
                row.portal_error = wrong
            elif r["delete"]:
                row.delete(by_portal=True)
                continue
            else:
                row.portal_state, row.portal_sent_at, row.portal_reference, row.portal_error, row.portal_copy = SENT, req.submitted_at, req.reference, "", None
            row.save(by_portal=True)


@transaction.atomic
def _give_up(req: GstPortalRequest, user, note: str):
    req = GstPortalRequest.objects.select_for_update().get(pk=req.pk)
    req.released_at, req.release_note, req.poll_after = timezone.now(), note[:300], None
    req.save()
    GstPortalAttempt.objects.create(request=req, user=user, step="Given up", reference=req.reference, status=req.status, note=note[:300])
    from .intake import fetching
    fetching.gave_up(req, note)
    if req.direction == UPLOAD:
        from . import lifecycle
        lifecycle.on_answer(req)


def stop_waiting(req: GstPortalRequest, user, note: str) -> GstPortalRequest:
    """For an answer that will never come. The return opens again; which rows the portal has must then be seen there."""
    if not req.outstanding:
        raise BusinessRuleError("This request is not waited for any more.")
    if not note.strip():
        raise BusinessRuleError("Say why the answer is not waited for. It is kept with the return.")
    _give_up(req, user, note.strip())
    return GstPortalRequest.objects.get(pk=req.pk)


# ---------------------------------------------------------------- the scheduled check

def poll() -> dict:
    """Looks after every request whose time has come. Requests of one return are looked at each by itself."""
    done = {"checked": 0, "finished": 0, "failed": 0, "sign_in": 0, "waiting": 0}
    now = timezone.now()
    waiting = GstPortalRequest.objects.filter(status__in=UNANSWERED, released_at=None).exclude(transport=BY_HAND).order_by("registration_id", "poll_after", "id")  # by hand: a person brings the answer
    done["waiting"] = waiting.count()
    for req in waiting.filter(Q(poll_after=None) | Q(poll_after__lte=now)):
        try:
            result = start({"do": CHECK, "request": req.id}, None)["done"]
            done["checked"] += 1
            done["finished"] += not result.outstanding
        except BusinessRuleError as exc:
            done["sign_in" if exc.code in ("sign_in", "no_credentials") else "failed"] += 1
    return done
