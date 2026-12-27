"""
Undo and Redo in the tables of a return.

  step()     everything that is changed inside the block is kept as one step: each row (and typed figure) as it was before
             and as it is after
  back()     puts the last step back, or does the last one that was undone again
  standing() whether there is anything to undo or to do again, for the buttons

Everybody undoes only their own steps, in the table they are in, and only for a day: this is for a slip of the hand, not for
going back in time. If a row is not what the step left behind (somebody else changed it, or it went to the portal), nothing
is touched and the reason is said. A row that comes back gets a new number inside; later steps are told.

Putting something back is a change like any other: the return has to be open for it, and it is in the change log.
"""
from __future__ import annotations

import datetime as dt
import json
from contextlib import contextmanager
from contextvars import ContextVar

from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, models, transaction
from django.utils import timezone

from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError

from . import entries, kept
from .models import GstCell, GstEditStep, GstFigure, GstReturn, PortalRow

LASTS = dt.timedelta(days=1)
CHANGED = ("6.use.", "6.tax.", "6.current.", "6.negative")  # changed on purpose, with a reason (figures.change)
STEPS = 100  # kept for each person and table
NOT_OF_THE_ROW = {"id", "ret", "created_at", "updated_at", "created_by", "updated_by"}
NOT_OF_A_LINE = {"id", "row", "created_at", "updated_at", "created_by", "updated_by"}

_box: ContextVar[dict | None] = ContextVar("gst_step", default=None)


# ---------------------------------------------------------------- a row as plain data

def _fields(model, without) -> list[models.Field]:
    return [f for f in model._meta.concrete_fields if f.name not in without]


def _plain(record, without) -> dict:
    held = {f.attname: getattr(record, f.attname) for f in _fields(type(record), without)}
    return json.loads(json.dumps(held, cls=DjangoJSONEncoder))


def snap(row: PortalRow | None) -> dict | None:
    """The row as the database has it. None: it is not there."""
    row = type(row).objects.filter(pk=row.pk).first() if row is not None and row.pk else None
    return None if row is None else {"row": _plain(row, NOT_OF_THE_ROW), "lines": [_plain(x, NOT_OF_A_LINE) for x in row.all_lines()]}


def _fill(record, held: dict, without):
    for f in _fields(type(record), without):
        value = held.get(f.attname)
        if value is not None and f.is_relation and not f.related_model.objects.filter(pk=value).exists():
            value = None if f.null else value  # the goods were taken out of the list meanwhile
        setattr(record, f.attname, value if value is None or isinstance(f, models.JSONField) else (f.target_field if f.is_relation else f).to_python(value))


# ---------------------------------------------------------------- keeping a step

def touching(row: PortalRow):
    """Called by a row before it is saved or deleted. Outside a step nothing happens."""
    box = _box.get()
    if box is None or any(r is row or r.pk and r.pk == row.pk and type(r) is type(row) for r, _, _ in box["rows"]):
        return
    box["rows"].append((row, row.pk, snap(row)))


def _figures(ret: GstReturn) -> dict[str, str]:
    """What is typed into the forms with fixed rows, over figures of the portal too."""
    typed = {f"figure:{k}": str(v) for k, v in GstFigure.objects.filter(ret=ret).values_list("key", "value")}
    return typed | {f"cell:{c.key}": str(c.entered_value) for c in GstCell.objects.filter(ret=ret) if c.entered_value is not None}


@contextmanager
def step(ret: GstReturn, schedule: str, said: str, figures: bool = False):
    """figures: the block types into a form with fixed rows, so its figures are compared and not the rows."""
    user = get_current_user()
    if user is None or _box.get() is not None:
        yield
        return
    box: dict = {"rows": []}
    token = _box.set(box)
    try:
        before = _figures(ret) if figures else {}
        with transaction.atomic():
            yield
        changes, names = [], []
        for row, pk, was in box["rows"]:
            now = snap(row)
            if was != now:
                changes.append({"table": type(row).TABLE, "id": pk or row.pk, "before": was, "after": now})
                names.append(entries.said_key(row))
        if figures:
            after = _figures(ret)
            changes += [{"figure": k, "before": before.get(k), "after": after.get(k)} for k in sorted({*before, *after}) if before.get(k) != after.get(k)]
    finally:
        _box.reset(token)
    if changes:
        mine = GstEditStep.objects.filter(ret=ret, schedule=schedule, user=user)
        mine.filter(undone=True).delete()  # after something new there is nothing to do again
        GstEditStep.objects.filter(ret=ret, at__lt=timezone.now() - LASTS).delete()
        GstEditStep.objects.create(ret=ret, schedule=schedule, user=user, said=(f"{said}: {names[0]}" if len(names) == 1 else said)[:200], changes=changes)
        old = list(mine.order_by("-id").values_list("id", flat=True)[STEPS:])
        if old:
            GstEditStep.objects.filter(id__in=old).delete()


def forget(ret: GstReturn, schedule: str):
    """What was done cannot be put back step by step any more: a figure of the portal was turned into an input, or given back."""
    GstEditStep.objects.filter(ret=ret, schedule=schedule).delete()


# ---------------------------------------------------------------- putting it back

def _next(ret, schedule: str, user, again: bool) -> GstEditStep | None:
    mine = GstEditStep.objects.filter(ret=ret, schedule=schedule, user=user, undone=again, at__gte=timezone.now() - LASTS)
    return mine.order_by("id" if again else "-id").first()


def standing(ret: GstReturn, schedule: str, user) -> dict:
    """{undo, redo}: what each button would do, in words; blank: nothing."""
    if not ret.pk or user is None or not getattr(user, "pk", None) or ret.lock():
        return {"undo": "", "redo": ""}
    first, then = _next(ret, schedule, user, False), _next(ret, schedule, user, True)
    return {"undo": first.said if first else "", "redo": then.said if then else ""}


@transaction.atomic
def back(ret: GstReturn, schedule: str, user, again: bool = False) -> str:
    """Undoes the last step (again: does the last undone one again). Returns what it was."""
    ret.hold_open()
    one = _next(ret, schedule, user, again)
    if one is None:
        raise BusinessRuleError("There is nothing to do again." if again else "There is nothing to undo.", code="nothing")
    changes = one.changes if again else one.changes[::-1]
    try:
        with transaction.atomic(), kept.one_record(ret, f"Undone: {one.said}" if not again else f"Done again: {one.said}", seen=True):
            _gone_first(ret, one, changes, again)
    except IntegrityError as exc:
        if "once_per_return" not in str(exc):
            raise
        raise BusinessRuleError("A row with the same number was entered meanwhile, so this cannot be put back.", code="changed") from None
    GstEditStep.objects.filter(pk=one.pk).update(undone=not again)
    return one.said


def _gone_first(ret, one: GstEditStep, changes: list, again: bool):
    """What has to go goes first: a row that is put back may have the same number."""
    towards = lambda c: (c["before"], c["after"]) if again else (c["after"], c["before"])  # noqa: E731  (as it has to be now, as it becomes)
    for c in sorted(changes, key=lambda c: towards(c)[1] is not None):
        now, then = towards(c)
        if "figure" in c:
            _put_figure(ret, c["figure"], now, then)
        else:
            _put_row(ret, one, c, now, then)


def _put_figure(ret, key: str, now, then):
    kind, _, name = key.partition(":")
    if _figures(ret).get(key) != now:
        raise BusinessRuleError("This figure was changed meanwhile, so the step cannot be put back.", code="changed")
    if kind == "cell":
        cell = GstCell.objects.get(ret=ret, key=name)
        cell.entered_value = then
        return cell.save()
    row = GstFigure.objects.filter(ret=ret, key=name).first()
    if then is None:
        return row.delete()
    row = row or GstFigure(ret=ret, key=name, reason="Put back" if name.startswith(CHANGED) else "")
    row.value = then
    row.save()


def _put_row(ret, one, c: dict, now, then):
    model = PortalRow.tables()[c["table"]]
    row = model.objects.filter(ret=ret, pk=c["id"]).first()
    if snap(row) != now:
        raise BusinessRuleError("The row is not as this step left it: somebody changed it since, or it went to the portal. Nothing was put back.", code="changed")
    if then is None:
        return row.remove()  # keeps a record of it, and refuses if it is amended in a later return
    back_again = row is None
    row = row or model(ret=ret)
    _fill(row, then["row"], NOT_OF_THE_ROW)
    row.save(by_portal=True)  # with its standing on the portal, which was the same when this was so
    if model.HAS_LINES:
        for x in row.all_lines():
            x.delete(with_row=True)
        for held in then["lines"]:
            line = row.lines.model(row=row)
            _fill(line, held, NOT_OF_A_LINE)
            line.save(with_row=True)
    if back_again:
        _renamed(one, c["table"], c["id"], row.pk)


def _renamed(one: GstEditStep, table: str, old: int, new: int):
    """The row has a new number in the database: every step that is about it learns it."""
    for s in GstEditStep.objects.filter(ret=one.ret_id):
        mine = [c for c in s.changes if c.get("table") == table and c.get("id") == old]
        for c in mine:
            c["id"] = new
        if mine:
            s.save(update_fields=["changes"])
