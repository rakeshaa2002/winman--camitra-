"""What takes many cells at once: rows pasted from Excel, and Save As."""
from __future__ import annotations

from django.db import transaction

from apps.core.exceptions import BusinessRuleError

from .. import fields, returns
from ..models import UNCHECKED, TanRegistration, TdsChallan, TdsChallanAllocation, TdsChallanCode, TdsDeduction, TdsReturn, TdsYearFile
from . import files, table

MOST = 2000  # rows in one paste


class _OnlyLooked(Exception):
    """Ends the transaction of a look, so that nothing of it stays."""


def typed(ret: TdsReturn, screen: str, chosen: TdsChallan | None = None) -> list[dict]:
    """The rows that a person can fill, in their order: these are the columns of the Excel rows."""
    return [{"key": r["key"], "label": r["label"]} for r in table.shown(table.rows_of(screen, ret), table.columns(ret, screen, chosen), ret) if not any(r["flags"].get(k) for k in ("lock", "head", "plus"))]


def _heading(line: list[str], columns: list[dict]) -> list[str] | None:
    """The first line may be the names of the fields. Then it says which column is which."""
    by = {c["label"].casefold(): c["key"] for c in columns}
    found = [by.get(x.strip().rstrip("*").strip().casefold(), "") for x in line]
    return found if len([k for k in found if k]) >= max(2, len([x for x in line if x.strip()]) // 2) else None


def paste(ret: TdsReturn, screen: str, chosen: TdsChallan | None, given, at: list[str], save: bool) -> dict:
    """given: the lines of Excel; at: the columns they go into, one after the other, and new ones behind them. Every line stands or falls by itself."""
    if not isinstance(given, list) or not given or not all(isinstance(x, list) for x in given):
        raise BusinessRuleError("Copy the rows in Excel first.")
    lines = [[str(v or "").strip() for v in x] for x in given]
    lines = [x for x in lines if any(x)]
    if len(lines) > MOST:
        raise BusinessRuleError(f"{MOST} rows go in at once. For more, use Tools, Excel Import/Export.")
    columns = typed(ret, screen, chosen)
    keys = _heading(lines[0], columns) if len(lines) > 1 else None
    body = lines[1:] if keys else lines
    keys = keys or [c["key"] for c in columns]
    widest = max(len(x) for x in body)
    if widest > len(keys):
        raise BusinessRuleError(f"The rows have {widest} columns, and this screen has {len(keys)} fields to fill. One row of Excel is one column here, with the fields in the order of the screen.", code="too_wide")
    out = []

    def one(n: int, line: list[str]) -> str:
        column = at[n] if n < len(at) else ""
        for key, text in zip(keys, line, strict=False):
            if key and text:
                column = _put(ret, screen, chosen, column, key, text)
        return column

    def every():
        new = {n: {k: v for k, v in zip(keys, line, strict=False) if k and v} for n, line in enumerate(body) if n >= len(at) or not at[n]} if screen == "deduction" else {}
        order = list(new)
        done = {order[i]: pk for i, pk in table.put_together(ret, chosen, list(new.values())).items()} if len(new) > 1 else {}
        for n, line in enumerate(body):
            if n in done:
                out.append({"cells": line, "error": "", "column": done[n], "unfinished": False})
                continue
            wrong, where = "", ""
            try:
                with transaction.atomic():
                    where = one(n, line)
            except BusinessRuleError as exc:
                wrong = exc.message
            out.append({"cells": line, "error": wrong, "column": where, "unfinished": where.startswith("d")})
    try:
        with transaction.atomic():
            every()
            if not save:
                raise _OnlyLooked
    except _OnlyLooked:
        pass
    names = {c["key"]: c["label"] for c in columns}
    return {"columns": [names.get(k, "Not used") for k in keys[:widest]], "rows": out, "good": sum(not x["error"] for x in out), "wrong": sum(bool(x["error"]) for x in out)}


def _put(ret, screen, chosen, column, key, text) -> str:
    if screen == "salary":
        from . import salary_screen
        return salary_screen.put(ret, column, key, text)
    return table.put(ret, screen, chosen, column, key, text)


def _values(x) -> dict:
    return {f.attname: getattr(x, f.attname) for f in x._meta.concrete_fields if not f.primary_key and f.name not in ("created_at", "updated_at", "created_by", "updated_by")}


@transaction.atomic
def copy_file(file: TdsYearFile, name, user) -> TdsYearFile:
    """Save As: the same year of the same client once more, under another name and without a TAN, because a TAN stands in one file only."""
    name = fields.text(name, 100, "File name")
    if not name:
        raise BusinessRuleError("Enter the file name.", code="name")
    if files.query(file.firm).filter(name__iexact=name, fy=file.fy).exists():
        raise BusinessRuleError(f"There is a file {name} for {file.fy} already. Take another name.", code="twice", status_code=409)
    old = file.tan
    if old.client.unsaved:
        raise BusinessRuleError("Save this file first.", code="not_saved")
    new = TanRegistration.objects.create(firm=old.firm, client=old.client, tan="", in_charge=user, deductor_type=old.deductor_type, branch=name[:75], demo=old.demo)
    for p in old.profiles.filter(fy=file.fy):
        p.pk, p.tan, p._state.adding = None, new, True
        p.save()
    held: dict[int, TdsChallan] = {}
    for c in TdsChallan.objects.filter(tan=old, fy=file.fy).prefetch_related("codes").order_by("pk"):
        copy = TdsChallan(**{**_values(c), "tan_id": new.pk, "check_state": UNCHECKED, "checked_at": None, "check_source": "", "check_differs": {}})
        copy.save()
        held[c.pk] = copy
        for model, rows in ((TdsChallanCode, c.codes.all()), (TdsChallanAllocation, c.allocations.filter(fy=file.fy))):
            for x in rows:
                model.objects.create(**{**_values(x), "challan_id": copy.pk})
    for was in old.returns.filter(fy=file.fy, superseded=False).order_by("purpose", "quarter"):
        ret, rows = returns.open_(new, was.purpose, was.fy, was.quarter), []
        for r in was.deductions.order_by("position", "id"):
            to = held.get(r.challan_id)
            rows.append(TdsDeduction(**{**_values(r), "ret_id": ret.pk, "origin_id": None, "challan_id": to.pk if to else None}))
        TdsDeduction.add_together(rows)
    return TdsYearFile.objects.create(firm=file.firm, tan=new, fy=file.fy, name=name)

