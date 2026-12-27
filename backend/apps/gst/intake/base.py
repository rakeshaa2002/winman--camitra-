"""
What every import of GST data has in common. It is an importer of the staging layer like Form 16 or the AIS
(apps/imports/staging.py): read, stage, review, commit, exception report. What differs for GST is here:

  one file feeds several tables, and each line has its own destination (board.py)
  an import can have several files: four quarters, twelve months (StagedPart)
  what is there already is replaced only when the preparer says so, and what that is, is named first
  what comes from the portal is on the portal: the rows are marked so, and later changes are seen
"""
from __future__ import annotations

import hashlib
from collections import Counter
from decimal import Decimal

from django.db import DataError, transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.imports import staging
from apps.imports.models import StagedImport, StagedItem, StagedRecord
from apps.imports.staging import Opened, left_out

from .. import einvoice, entries, figures, reconcile, registrations
from ..models import FORM_NAMES, GstReturn
from ..reading import reading
from . import board as staged_board
from .board import FIX, OUT, Board, period_of
from .routing import BOOKS, amount
from .targets import DIFFERS, NEW, SAME, Documents, ReturnRows, Unit, cells_of

SHOWN = 10  # names in one sentence


def names_of(names: list[str]) -> str:
    return ", ".join(names[:SHOWN]) + (f" and {len(names) - SHOWN} more" if len(names) > SHOWN else "")


def item(key: str, dest: str, cells: dict, raw=(), label: str = "", kind: str = staged_board.LINE, **more) -> dict:
    """The fields of one StagedItem."""
    return {"key": key, "kind": kind, "label": str(label or cells.get("doc_no") or cells.get("description") or dest)[:200], "data": {"dest": dest, "cells": {k: v for k, v in cells.items() if v not in (None, "")}, "raw": list(raw), **more}}


class GstImporter(staging.Importer):
    bulk = True
    undo = "Correct it in the return, or import a corrected file with 'Overwrite'."
    several = False  # can be made of more than one file

    # ------------------------------------------------------------ in place of what income tax does with PAN and year
    def open(self, imp, raw, candidates, password) -> Opened:
        return Opened(b"", "gst")

    def match(self, imp: StagedImport):
        imp.status, imp.error = "parsed", ""

    def before_commit(self, imp: StagedImport):
        if imp.status != "parsed":
            raise BusinessRuleError(f"Cannot commit: {imp.get_status_display().lower()}. {imp.error}".strip())

    def for_what(self, imp: StagedImport) -> str:
        name = "purchases in the books" if imp.form == BOOKS else FORM_NAMES[imp.form]
        return f"{name}, {period_of(imp).label}, {imp.registration.gstin}"

    def keep_records(self, imp: StagedImport, records: list[dict]):
        """records: [{number, section, row, cells, part?}]"""
        imp.records.all().delete()
        StagedRecord.objects.bulk_create([StagedRecord(staged=imp, part=r.get("part"), number=r["number"], section=r.get("section", "")[:60], data={"row": r["row"], "cells": r.get("cells", {})}) for r in records], batch_size=500)

    # ------------------------------------------------------------ commit
    def more_exceptions(self, imp: StagedImport, board: Board) -> list[dict]:
        """What this source cannot give at all."""
        return []

    def commit(self, imp: StagedImport, items, user, options: dict) -> list[dict]:
        try:
            with transaction.atomic():
                return self._commit(imp, options)
        except DataError:  # only a damaged file comes this far
            raise BusinessRuleError("A text or a number in this file is longer than the return can hold, so nothing was taken in. Look for it in the lines, correct it or leave the line out.") from None

    def _commit(self, imp: StagedImport, options: dict) -> list[dict]:
        board = Board(imp).judge()
        replace = bool(options.get("overwrite"))
        clear = bool(options.get("clear"))
        going = preview(board)
        self._confirmed(going, replace, clear, str(options.get("confirm") or ""))
        ready = board.ready()
        by_portal = imp.origin == "PORTAL"
        if isinstance(board.target, Documents):
            done = self._purchases(board, ready, replace, clear)
            done["reconciled"] = reconcile.documents_changed(imp.registration, imp.form, period_of(imp))
        else:
            done = self._rows(imp, board, ready, replace, clear, by_portal, bool(options.get("anyway") or imp.layout.get("anyway")))
        out = [*self._left(board), *self._kept(board, ready, replace), *self.more_exceptions(imp, board)]
        imp.outcome = {**done, "overwrite": replace, "clear": clear, "left": sum(1 for i in board.items if board.place(i) in (FIX, OUT)), "replaced_rows": [r for r in going["replaces"]] if replace else [], "removed_rows": going["removes"] if clear else []}
        return out

    def _confirmed(self, going: dict, replace: bool, clear: bool, confirm: str):
        """Replacing needs a yes to exactly the rows that were named."""
        n, gone = len(going["replaces"]) if replace else 0, len(going["removes"]) if clear else 0
        if (n or gone) and confirm != going["confirm"]:
            said = " ".join(x for x in (f"{n} row{'s' if n != 1 else ''} of the return will be replaced: {names_of([r['name'] for r in going['replaces']])}." if n else "",
                                       f"{gone} row{'s' if gone != 1 else ''} not in the file will be deleted: {names_of([r['name'] for r in going['removes']])}." if gone else "") if x)
            raise BusinessRuleError(said, code="confirm", details=going)

    def _rows(self, imp, board, ready, replace, clear, by_portal, anyway) -> dict:
        """Into the tables of a return, row by row, through the same door as what is typed."""
        ret = board.ret
        if ret.pk is None:
            ret = registrations.open_return(imp.registration, imp.form, period_of(imp).start if imp.form == "GSTR9" else period_of(imp).end)
            ret.registration = imp.registration
        ret = ret.hold_open()
        ret.registration = imp.registration
        if ret.form == "GSTR3B":
            figures.typed_inter_state(ret)
        imp.ret, board.ret, board.target.ret = ret, ret, ret
        if not by_portal:
            einvoice.fetched_first(ret, [getattr(u.row, "TABLE", "") for u in ready if u.state != SAME], anyway)
        tables = Counter()
        gone = board.not_in_file() if clear else {}
        with reading(), ret.held():
            from .. import kept  # what an import clears is kept as one record, like every deletion
            with kept.one_record(ret, "Cleared by an import with 'Overwrite': these rows were not in the file."):
                for rows in gone.values():
                    for row in rows:
                        row.remove()
            if hasattr(board.target, "write_cells"):
                board.target.write_cells([u for u in ready if u.state == NEW or replace and u.state == DIFFERS])
            into_return = isinstance(board.target, ReturnRows)
            if into_return:
                board.target.write_new([u for u in ready if u.state == NEW and u.there is None])
            for unit in ready:
                tables[unit.dest, unit.state] += 1
                if not into_return:
                    continue
                row = unit.there if unit.there is not None else unit.row
                if unit.state == NEW and unit.there is not None or replace and unit.state == DIFFERS:
                    row = board.target.write(unit, replace)
                if by_portal and row is not None and row.SENT:
                    row.refresh_from_db()
                    board.target.on_portal(unit, row, _facts(unit))
        if by_portal and isinstance(board.target, ReturnRows) and ret.form in ("GSTR1", "IFF"):
            GstReturn.objects.filter(pk=ret.pk).update(portal_read_at=timezone.now(), portal_note=f"Read from the portal: {len(ready)} rows.")
        return _summary(board, tables, replace)

    def _purchases(self, board, ready, replace, clear) -> dict:
        tables = Counter((u.dest, u.state) for u in ready)
        if clear:
            for rows in board.not_in_file().values():
                board.target._held = None
                type(rows[0]).objects.filter(pk__in=[r.pk for r in rows]).delete()
        board.target.write_all([u for u in ready if u.state == NEW or replace and u.state == DIFFERS])
        return _summary(board, tables, replace)

    # ------------------------------------------------------------ the exception report
    def _left(self, board: Board) -> list[dict]:
        """Lines that did not go in. One that can be corrected is named by itself; those that never belonged here are counted."""
        out, final = [], {}
        for i in board.items:
            v, c = i.verdict, i.worked or cells_of(i)
            figure = c.get("taxable_value") or c.get("invoice_value") or ""
            if i.dropped:
                out.append({**left_out(said(i), "SOURCE_AMBIGUOUS", "Nothing to do if that was meant. Otherwise enter it in the return.", figure), "why": "Left out by the preparer.", "rows": i.data.get("raw", [])})
            elif v.problem and v.final:
                final.setdefault((v.problem, v.reason, v.todo), []).append(i)
            elif v.problem:
                out.append({**left_out(said(i), v.reason or "SHAPE_MISMATCH", v.todo or "Enter it in the return.", figure), "why": v.problem, "rows": i.data.get("raw", [])})
        for (problem, reason, todo), items in final.items():
            total = sum((amount(cells_of(i), "taxable_value") for i in items), Decimal(0))
            name = said(items[0]) if len(items) == 1 else f"{len(items)} lines: {names_of(list(dict.fromkeys(said(i) for i in items)))}"
            out.append({**left_out(name, reason, todo, f"{total:f}" if total else ""), "why": problem, "rows": [n for i in items for n in i.data.get("raw", [])]})
        return out

    def _kept(self, board: Board, ready: list[Unit], replace: bool) -> list[dict]:
        if replace:
            return []
        return [{**left_out(u.name or said(u.items[0]), "SOURCE_AMBIGUOUS", "The return was not changed. Import again with 'Overwrite', or correct it by hand. If the file is about other sales, add them to the row." if board.target.merges(u) else
                            "The return was not changed. Look which of the two is right; then import again with 'Overwrite', or correct it by hand.", u.changes[0]["new"]),
                 "why": "In the return with other figures: " + "; ".join(f"{c['label']} {c['old'] or 'nothing'} here, {c['new'] or 'nothing'} in the file" for c in u.changes[:4]) + ("; and more" if len(u.changes) > 4 else "") + ".", "rows": [n for i in u.items for n in i.data.get("raw", [])]}
                for u in ready if u.state == DIFFERS]


def _facts(unit: Unit) -> dict:
    c = cells_of(unit.items[0])
    return {"irn": c.get("irn", ""), "irn_date": c.get("irn_date") or None}


def said(i: StagedItem) -> str:
    c = i.worked or cells_of(i)
    parts = [c.get("doc_no") or c.get("description") or c.get("supply_kind"), c.get("counterparty_name"), f"{c['gst_rate']}%" if c.get("gst_rate") not in (None, "", "NA") else ""]
    name = ", ".join(str(p) for p in parts if p)
    return name or i.label


def _summary(board: Board, tables: Counter, replace: bool) -> dict:
    out = []
    for dest in dict.fromkeys(d for d, _ in tables):
        n = {s: tables[dest, s] for s in (NEW, SAME, DIFFERS)}
        out.append({"dest": dest, "label": board.target.label(dest), "new": n[NEW], "same": n[SAME], "replaced": n[DIFFERS] if replace else 0, "kept": 0 if replace else n[DIFFERS]})
    return {"tables": out}


def preview(board: Board) -> dict:
    """What a commit would do: counts, and by name what 'Overwrite' would replace and what 'delete the rest' would delete."""
    replaces = [{"dest": u.dest, "table": board.target.label(u.dest), "name": u.name, "changes": u.changes, "sent": getattr(u.there, "on_portal", False)} for u in board.ready() if u.state == DIFFERS]
    removes = [{"dest": d, "table": board.target.label(d), "name": entries.said_key(r) if hasattr(r, "KEY_NAMES") else r.doc_no, "sent": getattr(r, "on_portal", False)} for d, rows in board.not_in_file().items() for r in rows]
    exact = repr([(r["dest"], r["name"], r["changes"]) for r in replaces]) + repr([(r["dest"], r["name"]) for r in removes])
    return {**board.counts(), "replaces": replaces, "removes": removes, "confirm": hashlib.sha256(exact.encode()).hexdigest()[:16]}


