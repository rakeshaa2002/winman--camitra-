"""Long imports in the background (brief, O6): progress, questions, failures, the same press twice, rights."""
import time

import pytest
from django.db import connection

from apps.accounting import jobs
from apps.accounting.models import BookEvent, Document, Item, Request
from tests.test_accounting_imports import book, seat  # noqa: F401
from tests.test_accounting_setup import api, office  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def busy(seat, settings, monkeypatch, django_capture_on_commit_callbacks):  # noqa: F811
    """Everything counts as large, and the thread is this one: a second connection would not see what the test has not committed."""
    settings.ACCOUNTING_SMALL_JOB = 1
    monkeypatch.setattr(jobs, "BEAT", 0)
    seat.told = []

    class Beat(jobs.Beat):
        def write(self, more):
            seat.told.append(more)
            super().write(more)
    monkeypatch.setattr(jobs, "start", lambda args: jobs.do(Beat(connection, args[0]), *args[1:]))
    send = seat.post

    def post(status=200, **x):
        with django_capture_on_commit_callbacks(execute=True):
            a = send(status, **x)
        if "job" not in a:
            return a
        seat.job = a["job"]
        s = seat.api.get(seat.at.replace("/import", f"/job/{a['job']}")).json()
        seat.state = s
        return s["answer"] if s["state"] == "done" else s
    seat.post = post
    return seat


ITEMS = [["Item Name", "SKU", "HSN/SAC", "Rate"], ["Blue chair", "BC1", "9401", "1200"], ["Red chair", "RC1", "9401", "1300"], ["Green chair", "GC1", "9401", "1400"]]


def test_an_import_in_the_background(busy):
    seen = busy.look("Items", book(ITEMS))
    assert seen["ready"] == 3, seen["rows"]
    assert busy.state["state"] == "done" and not Item.objects.filter(name="Blue chair").exists()
    assert {x["doing"] for x in busy.told if "doing" in x} >= {"Checking every line"}
    a = busy.take(token="press-1")
    first = busy.job
    assert a["toast"].startswith("3 of 3") and Item.objects.filter(name="Blue chair").exists()
    assert BookEvent.objects.filter(action="import").latest("pk").user == busy.office["partner"]
    n = len(busy.told)
    assert busy.post(do="take", ok=[], token="press-1", **busy.key)["toast"] == a["toast"] and busy.job == first and len(busy.told) == n  # the same press twice
    asked = busy.post(do="undo", id=a["batch"], token="press-2")
    assert asked["ask"]["code"] == "undo"
    assert busy.post(do="undo", id=a["batch"], token="press-2", ok=["undo"])["toast"] == "The import is undone"
    assert not Item.objects.filter(name="Blue chair").exists()


def test_a_small_import_pressed_twice(seat):  # noqa: F811
    seat.look("Items", book(ITEMS))
    a = seat.take(token="press-9")
    assert a["toast"].startswith("3 of 3") and seat.post(do="take", ok=[], token="press-9", **seat.key) == a
    assert Item.objects.filter(name="Blue chair").count() == 1


def test_what_fails_says_why_and_saves_nothing(busy, monkeypatch):
    from apps.accounting import imports
    busy.look("Items", book(ITEMS))
    was = imports.finish
    monkeypatch.setattr(imports, "finish", lambda *a: 1 / 0)
    got = busy.post(do="take", ok=[], **busy.key)
    assert got["state"] == "failed" and "Nothing was saved" in got["error"] and not Item.objects.filter(name="Blue chair").exists()
    monkeypatch.setattr(imports, "finish", was)
    assert busy.post(do="take", ok=[], **busy.key)["toast"].startswith("3 of 3")
    got = busy.post(404, do="take", ok=[], **busy.key)  # the same file once more
    assert "finished" in got["detail"]


def test_while_it_runs_nothing_else_is_saved(busy):
    user = busy.office["partner"]
    client = busy.office["client"].pk
    r = Request.objects.create(user=user, token="job:x", answer={"state": "run", "client": client, "doing": "Reading the vouchers", "done": 10, "total": 90, "beat": time.time()})
    at = busy.at.replace("/import", "")
    assert busy.api.get(f"{at}/job/{r.pk}").json() == {"state": "run", "doing": "Reading the vouchers", "done": 10, "total": 90}
    got = busy.api.post(f"{at}/form/items/save", {"s": {}}, format="json")
    assert got.status_code == 409 and "until it is finished" in got.json()["detail"]
    assert busy.api.get(f"{at}/list/items").status_code == 200
    assert api(busy.office["reviewer"]).get(f"{at}/job/{r.pk}").status_code == 404  # only who started it
    r.answer = {**r.answer, "beat": time.time() - 1000}
    r.save()
    assert "interrupted" in busy.api.get(f"{at}/job/{r.pk}").json()["error"]
    assert busy.api.post(f"{at}/form/items/save", {"s": {}}, format="json").status_code != 409
    assert not Document.objects.exists()
