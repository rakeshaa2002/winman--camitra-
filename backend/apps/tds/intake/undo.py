"""
Taking an import back.

What an import changed is kept beside it: records that are new, records that were changed with what they were, and records that were taken
away. An import touches more than its own rows (a limit of the year changes the tax of later payments), so everything of the client and the
year is compared before and after, and not only what the file names.

Only the last import of a TAN and year can be taken back, and only while nothing of it was changed since: otherwise work that somebody did
afterwards would be lost without a word.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from decimal import Decimal

from django.apps import apps
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.core.ay import ay_of
from apps.core.exceptions import BusinessRuleError
from apps.core.models import BaseModel, audit_event
from apps.imports.models import StagedImport

from .. import rates
from ..models import Deductee, TdsUndo

# worked out or stamped by the software: no sign that somebody changed the record
PASSING = {"updated_at", "updated_by_id", "created_at", "created_by_id", "figures", "worked_at", "outputs", "snapshot_totals", "check_state", "checked_at", "check_source", "check_differs", "check_name"}
SALARIES = ("core.Client", "computation.Computation", "computation.ComputationRow", "computation.ScheduleData", "tds.TdsSalary", "tds.TdsSalaryParty")
SHAPE = 1


def _scope(tan, fy: str, salaries: bool) -> list[tuple[str, dict]]:
    """Model and filter, those that others hang on first."""
    client, ay = tan.client_id, ay_of(fy)
    out = [("tds.TanRegistration", {"pk": tan.pk}), ("tds.DeductorProfile", {"tan": tan.pk}), ("tds.Deductee", {"client": client})]
    if salaries:
        out += [("core.Client", {"employee_of": client}), ("computation.Computation", {"client__employee_of": client, "ay": ay}), ("computation.ComputationRow", {"computation__client__employee_of": client, "computation__ay": ay}),
                ("computation.ScheduleData", {"computation__client__employee_of": client, "computation__ay": ay}), ("tds.TdsSalary", {"tan": tan.pk, "fy": fy}), ("tds.TdsSalaryParty", {"salary__tan": tan.pk, "salary__fy": fy})]
    return [*out, ("tds.TdsChallan", {"tan": tan.pk}), ("tds.TdsChallanCode", {"challan__tan": tan.pk}), ("tds.TdsChallanAllocation", {"challan__tan": tan.pk}), ("tds.TdsDeduction", {"ret__tan__client": client, "ret__fy": fy})]


def _all(label: str):
    model = apps.get_model(label)
    return model, getattr(model, "everyone", model._default_manager)


def _text(v):
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, dt.datetime | dt.date):
        return v.isoformat()
    return v


def state(tan, fy: str, salaries: bool) -> dict:
    """{model: {pk: its fields}} of all that an import into this year can touch."""
    out = {}
    for label, where in _scope(tan, fy, salaries):
        model, rows = _all(label)
        out[label] = {str(r[model._meta.pk.attname]): {k: _text(v) for k, v in r.items()} for r in rows.filter(**where).order_by().values()}
    return out


def _mark(values: dict) -> str:
    return hashlib.sha1(json.dumps({k: v for k, v in values.items() if k not in PASSING}, sort_keys=True, default=str).encode()).hexdigest()


def keep(imp: StagedImport, tan, fy: str, salaries: bool, before: dict) -> TdsUndo:
    after, models = state(tan, fy, salaries), {}
    for label, now in after.items():
        was = before[label]
        made = {pk: _mark(v) for pk, v in now.items() if pk not in was}
        changed = {pk: [was[pk], _mark(v)] for pk, v in now.items() if pk in was and v != was[pk] and (_mark(v) != _mark(was[pk]) or any(v[k] != was[pk][k] for k in PASSING - {"updated_at", "updated_by_id"} if k in v))}
        gone = {pk: v for pk, v in was.items() if pk not in now}
        if made or changed or gone:
            models[label] = {"made": made, "changed": changed, "gone": gone}
    return TdsUndo.objects.create(staged=imp, data={"shape": SHAPE, "tan": tan.pk, "fy": fy, "salaries": salaries, "models": models})


def why_not(imp: StagedImport) -> str:
    """Why this import cannot be taken back, or ""."""
    held = TdsUndo.objects.filter(staged=imp).only("undone_at").first()
    if imp.status != "posted" or held is None or held.undone_at:
        return "This import is not in the return."
    ret = imp.tds_ret
    if ret is None or ret.locked:
        return "The return is filed. It is changed by a correction."
    if ret.status == "READY":
        return "This return is ready to file. Take it back to draft first."
    later = StagedImport.objects.filter(tds_tan=imp.tds_tan_id, tds_ret__fy=ret.fy, status="posted", tds_undo__undone_at=None, tds_undo__pk__gt=held.pk).order_by("-pk").first()
    if later:
        return f"\"{later.original_name}\" was brought in after it. Take that one back first."
    return ""


@transaction.atomic
def undo(imp: StagedImport, user, tell=None) -> StagedImport:
    tell = tell or (lambda *a: None)
    if why := why_not(imp):
        raise BusinessRuleError(why, code="no_undo", status_code=409)
    held = TdsUndo.objects.select_for_update().get(staged=imp)
    d, tan = held.data, imp.tds_tan
    now, models = state(tan, d["fy"], d["salaries"]), d["models"]
    touched = []
    for label, part in models.items():
        name = apps.get_model(label)._meta.verbose_name
        for pk, mark in [*part["made"].items(), *((pk, v[1]) for pk, v in part["changed"].items())]:
            if pk not in now[label] or _mark(now[label][pk]) != mark:
                touched.append(name)
        if any(pk in now[label] for pk in part["gone"]):
            touched.append(name)
    if touched:
        raise BusinessRuleError(f"{len(touched)} record{'' if len(touched) == 1 else 's'} of this import {'was' if len(touched) == 1 else 'were'} changed afterwards, so it cannot be taken back as a whole. Correct the rows on their screens instead.",
                                code="changed_since", status_code=409)
    pairs = _payments(models, now)
    order, total, n = [label for label, _ in _scope(tan, d["fy"], d["salaries"]) if label in models], sum(len(p[k]) for p in models.values() for k in p), 0
    try:
        # a payment first lets go of what is new, then the new records can go
        for label in reversed(order):
            rows = _all(label)[1]
            if models[label]["made"] and label == "tds.TdsDeduction":
                n += _delete(rows, models[label]["made"], tell, n, total)
        for label in order:
            model, rows = _all(label)
            for pk, values in models[label]["gone"].items():
                _put(model(), model, values, new=True)
                n += 1
                tell("Taking it back", n, total)
            for pk, (values, _) in models[label]["changed"].items():
                _put(rows.get(pk=pk), model, values, new=False)
                n += 1
                tell("Taking it back", n, total)
        for label in reversed(order):
            if label != "tds.TdsDeduction":
                n += _delete(_all(label)[1], models[label]["made"], tell, n, total)
    except ProtectedError as exc:
        who = next(iter(exc.protected_objects), None)
        raise BusinessRuleError(f"Something that was entered after the import uses one of its records ({who._meta.verbose_name if who else 'a record'}). Take that out first.", code="changed_since", status_code=409) from exc
    for who, code, day in pairs:
        person = Deductee.objects.filter(pk=who).first()
        if person and code:
            rates.refresh(tan, person, code, day)
    held.undone_at, held.undone_by = timezone.now(), user
    held.save()
    imp.status = "undone"
    imp.save()
    audit_event(imp, "undone", f"{imp.get_kind_display()} taken back: {imp.original_name}")
    return imp


def _payments(models: dict, now: dict) -> list[tuple]:
    """Payee and section with their first day: the later payments of these are worked out again."""
    first: dict = {}
    part = models.get("tds.TdsDeduction", {"made": {}, "changed": {}, "gone": {}})
    for v in [*(now["tds.TdsDeduction"][pk] for pk in part["made"]), *(v[0] for v in part["changed"].values()), *part["gone"].values()]:
        key = (v["deductee_id"], v["code"])
        first[key] = min(first.get(key, v["paid_on"]), v["paid_on"])
    return [(who, code, dt.date.fromisoformat(day)) for (who, code), day in first.items()]


def _delete(rows, made: dict, tell, n: int, total: int) -> int:
    done = 0
    for r in list(rows.filter(pk__in=made)):
        r.delete()
        done += 1
        tell("Taking it back", n + done, total)
    return done


def _put(record, model, values: dict, *, new: bool):
    """Writes the fields as they were. BaseModel's own save(), because the ones of the models would work things out anew."""
    for f in model._meta.concrete_fields:
        if f.attname in values and f.attname not in ("updated_at", "updated_by_id"):
            v = values[f.attname]
            setattr(record, f.attname, f.target_field.to_python(v) if f.is_relation else f.to_python(v) if not isinstance(v, dict | list) else v)
    if new:
        record._state.adding = True
        BaseModel.save(record, force_insert=True)
    else:
        BaseModel.save(record)


def last(tan, fy: str) -> StagedImport | None:
    """The import that can be taken back now."""
    imp = StagedImport.objects.filter(tds_tan=tan, tds_ret__fy=fy, status="posted", tds_undo__undone_at=None).exclude(tds_undo=None).order_by("-tds_undo__pk").first()
    return imp if imp and not why_not(imp) else None
