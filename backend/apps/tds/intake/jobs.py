"""
A large file is worked through in the background, and the screen asks how far it is.

The work itself is one transaction, so nobody sees half of it. How far it is gets written over a second connection, because what the first
one writes is not to be seen before its end. A job that has said nothing for a while was cut off (the server was started again): nothing of it
is saved, and it can be started once more.
"""
from __future__ import annotations

import logging
import threading
import time

from django.db import connections, transaction
from django.utils import timezone

from apps.core.context import acting_as
from apps.core.exceptions import BusinessRuleError
from apps.core.models import User
from apps.core.reading import one_request
from apps.imports.models import StagedImport

from ..models import TdsJob

log = logging.getLogger(__name__)
REVIEW, SAVE, UNDO = "REVIEW", "SAVE", "UNDO"
SMALL = 300        # rows that are worked through while the person waits
SALARY_COUNTS = 10  # one employee is as much work as this many rows
SILENT = 120       # seconds
BEAT = 1.0


def size(imp: StagedImport) -> int:
    groups = list(imp.items.values_list("group", flat=True))
    return len(groups) + sum(g == "S" for g in groups) * (SALARY_COUNTS - 1)


def do(imp: StagedImport, what: str, user, options: dict, tell=None):
    from . import service
    return {REVIEW: service.review, SAVE: service.save, UNDO: service.take_back}[what](imp, user, options, tell)


def begin(imps: list[StagedImport], what: str, user, options: dict | None = None, *, later: bool = False) -> TdsJob | None:
    """Small: done at once, and what is wrong is raised. Large, or many, or if so wished: a job for each, one after the other."""
    options = options or {}
    for imp in imps:
        if running(imp):
            raise BusinessRuleError("This file is being worked on already.", code="busy", status_code=409)
    if not later and sum(size(i) for i in imps) <= SMALL:
        for imp in imps:
            do(imp, what, user, options)
        return None
    jobs = [TdsJob.objects.create(staged=imp, what=what, by=user, doing="Waiting for its turn" if n else "Starting", total=size(imp)) for n, imp in enumerate(imps)]
    ids = [j.pk for j in jobs]
    transaction.on_commit(lambda: threading.Thread(target=work, args=(ids, user.pk, options), daemon=True, name=f"tds-import-{ids[0]}").start())
    return jobs[0]


class _Beat:
    """Writes how far a job is, about once a second, over a connection of its own."""

    def __init__(self, ids: list[int]):
        self.connection, self.ids, self.last = connections.create_connection("default"), list(ids), 0.0

    def __call__(self, doing: str, done: int = 0, total: int = 0, *, now: bool = False):
        if not now and time.monotonic() - self.last < BEAT:
            return
        self.last = time.monotonic()
        with self.connection.cursor() as c:
            c.execute(f"update {TdsJob._meta.db_table} set beat_at = now() where id = any(%s)", [self.ids])
            c.execute(f"update {TdsJob._meta.db_table} set doing = %s, done = %s, total = %s where id = %s", [doing[:80], done, total, self.ids[0]])

    def close(self):
        self.connection.close()


def work(ids: list[int], user_id: int, options: dict):
    beat = _Beat(ids)
    try:
        for pk in ids:
            beat.ids = ids[ids.index(pk):]
            job = TdsJob.objects.select_related("staged").get(pk=pk)
            beat("Reading", now=True)
            state, error, details = TdsJob.DONE, "", {}
            try:
                with acting_as(User.objects.get(pk=user_id)) as user, one_request(), transaction.atomic():
                    do(job.staged, job.what, user, options, beat)
            except BusinessRuleError as exc:
                state, error, details = TdsJob.FAILED, exc.message, {"code": exc.code, **(exc.details or {})}
            except Exception as exc:
                log.exception("TDS import %s failed", job.staged_id)
                state, error = TdsJob.FAILED, f"This did not work ({type(exc).__name__}). Nothing was saved."
            TdsJob.objects.filter(pk=pk).update(state=state, error=error[:500], details=details, beat_at=timezone.now(), doing="")
    finally:
        beat.close()
        connections.close_all()


def running(imp: StagedImport) -> bool:
    job = latest(imp)
    return bool(job and job.state == TdsJob.RUNNING)


def latest(imp: StagedImport) -> TdsJob | None:
    job = TdsJob.objects.filter(staged=imp).order_by("-pk").first()
    if job and job.state == TdsJob.RUNNING and (timezone.now() - job.beat_at).total_seconds() > SILENT:
        TdsJob.objects.filter(pk=job.pk, state=TdsJob.RUNNING).update(state=TdsJob.FAILED, error="This was interrupted. Nothing was saved. Start it again.")
        job.refresh_from_db()
    return job


def as_json(job: TdsJob | None) -> dict | None:
    return None if job is None else {"id": job.pk, "what": job.what, "state": job.state, "doing": job.doing, "done": job.done, "total": job.total, "error": job.error, "details": job.details}
