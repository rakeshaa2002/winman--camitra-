"""
Long work in the background (brief, O6): imports with many lines. The page asks how far it is.

The work is one transaction, so nobody sees half of it. How far it is gets written over a second connection, because what the first one
writes is not to be seen before its end. A job that has said nothing for a while was cut off (the server was started again): nothing of it
is saved, and it can be started once more. The row is the one of `once`: the same press twice starts one job.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable

from django.conf import settings
from django.db import IntegrityError, connections, transaction

from apps.core.context import acting_as
from apps.core.exceptions import BusinessRuleError
from apps.core.models import User
from apps.core.reading import one_request

from .access import SILENT, Access, sit
from .books import Books
from .forms import Ask
from .models import Request

log = logging.getLogger(__name__)
SMALL = 400     # lines that are worked through while the person waits
BEAT = 0.8


def run(request, b: Books, a: Access, size: Callable[[], int], make: Callable[[Books, Access], dict], once=None) -> dict:
    """Small: done at once. Large: started, and the answer is the number of the job."""
    data, press = request.data, str(request.data.get("token") or "")[:64]
    token = "job:" + hashlib.sha1(json.dumps([press or str(time.time()), data.get("do"), data.get("ok") or []]).encode()).hexdigest()[:40]
    for r in Request.objects.filter(user=request.user, token__in=[token, press]) if press else ():  # pressed twice: how much there was to do cannot be asked any more
        if r.token == token:
            return {"job": r.pk}
        if r.answer is not None:
            return r.answer
    n = size()
    if n <= getattr(settings, "ACCOUNTING_SMALL_JOB", SMALL):
        return once(request, lambda: make(b, a)) if once else make(b, a)
    try:
        with transaction.atomic():
            r = Request.objects.create(user=request.user, token=token, answer={"state": "run", "client": b.book.client_id, "doing": "Starting", "done": 0, "total": n, "beat": time.time()})
    except IntegrityError:
        return {"job": Request.objects.get(user=request.user, token=token).pk}
    args = (r.pk, request.user.pk, b.book.pk, {"ok": data.get("ok") or [], "v": data.get("v"), "why": data.get("why")}, make)
    transaction.on_commit(lambda: start(args))
    return {"job": r.pk}


def start(args: tuple):
    threading.Thread(target=work, args=args, daemon=True, name=f"accounting-{args[0]}").start()


class Beat:
    """Writes how far it is, about once a second, over a connection of its own."""

    def __init__(self, connection, pk: int):
        self.connection, self.pk, self.last = connection, pk, 0.0

    def __call__(self, doing: str, done: int = 0, total: int = 0):
        if time.monotonic() - self.last < BEAT:
            return
        self.last = time.monotonic()
        self.write({"doing": doing, "done": done, "total": total, "beat": time.time()})

    def write(self, more: dict):
        with self.connection.cursor() as c:
            c.execute(f"update {Request._meta.db_table} set answer = answer || %s::jsonb where id = %s", [json.dumps(more, default=str), self.pk])


def work(pk: int, *args):
    """The thread, with connections of its own."""
    beat = Beat(connections.create_connection("default"), pk)
    try:
        do(beat, *args)
    finally:
        beat.connection.close()
        connections.close_all()


def do(beat: Beat, user_id: int, book_id: int, data: dict, make):
    from .store import open_books
    try:
        with acting_as(User.objects.get(pk=user_id)) as user, one_request(), transaction.atomic():
            b = open_books(book_id)
            a = Access(user, b.book)
            sit(b, a, True, data)
            b.tell = beat
            end = {"state": "done", "answer": json.loads(json.dumps(make(b, a), default=str))}
    except Ask as e:
        end = {"state": "done", "answer": {"ask": e.answer}}
    except BusinessRuleError as e:
        end = {"state": "failed", "error": e.message, "code": e.code, "status": e.status_code}
    except Exception as e:
        log.exception("Work %s in the books failed", beat.pk)
        end = {"state": "failed", "error": f"This did not work ({type(e).__name__}). Nothing was saved.", "code": "failed", "status": 500}
    beat.write(end)


def state(user: User, client: int, pk: int) -> dict:
    r = Request.objects.filter(user=user, pk=pk, token__startswith="job:").first()
    if r is None or r.answer.get("client") != client:
        raise BusinessRuleError("This work is not there any more.", code="not_found", status_code=404)
    x = r.answer
    if x["state"] == "run" and time.time() - x["beat"] > SILENT:
        return {"state": "failed", "error": "This was interrupted. Nothing was saved. Start it again."}
    return {k: x[k] for k in ("state", "doing", "done", "total", "answer", "error") if k in x}


__all__ = ["run", "state", "work"]
