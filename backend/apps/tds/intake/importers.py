"""The four kinds of TDS import, on the road that every import takes (apps/imports/staging.py): read, stage, review, commit, report."""
from __future__ import annotations

from apps.core.exceptions import BusinessRuleError
from apps.gst.intake import sheets
from apps.imports.models import StagedImport
from apps.imports.staging import Importer, Opened, Reading, Unreadable, left_out, open_file, register

from .. import reports
from ..models import TanRegistration
from . import book, own, paid, textfile, undo
from .run import CHALLAN, REPLACE, ROW, SALARY_ROW, Line, Run, item_of, label_of, write_down

BOOK, OWN, FILE, PAID = "TDS_BOOK", "TDS_OWN", "TDS_FILE", "TDS_PAID"
DONE = ("add", "change")
WHERE_TO = {CHALLAN: "Correct it in the file and import the file again, or enter the challan by hand.", ROW: "Correct it in the file and import the file again, or enter the deduction by hand.",
            SALARY_ROW: "Correct it in the file and import the file again, or enter the salary by hand."}


class _Tds(Importer):
    bulk = True
    undo = "Take the import back instead."

    def open(self, imp: StagedImport, raw: bytes, candidates: list[str], password: str) -> Opened:
        return Opened(raw, "workbook") if sheets.is_workbook(raw) else open_file(raw, candidates, password)

    def match(self, imp: StagedImport):
        """It was brought into an open return, so whose it is is known."""

    def before_commit(self, imp: StagedImport):
        if imp.tds_tan_id is None or imp.status != "parsed":
            raise BusinessRuleError(imp.error or "Say first whose return this is.", code="unmatched")
        if "counts" not in imp.outcome or imp.outcome.get("stale"):
            raise BusinessRuleError("Look through the rows first.", code="unreviewed", status_code=409)

    def for_what(self, imp: StagedImport) -> str:
        o = imp.outcome
        return f"Form {o.get('form')}, Q{o.get('quarter')} {o.get('fy')}"

    def commit(self, imp: StagedImport, items, user, options: dict) -> list[dict]:
        from . import service
        seen, mode, tell = imp.outcome, imp.outcome["mode"], options.get("tell")
        TanRegistration.objects.select_for_update().get(pk=imp.tds_tan_id)  # one import into a TAN at a time
        ret = service.ret_of(imp)
        with_salary = SALARY_ROW in ((imp.layout or {}).get("tables") or [])
        before = undo.state(ret.tan, ret.fy, with_salary)
        run = Run(imp, ret, mode, tell)
        found = run.go()
        if found["counts"] != seen["counts"] or found["removes"] != seen["removes"]:
            raise BusinessRuleError("Something in this return was changed since you looked through the rows. Look at them once more, then save.", code="changed", status_code=409)
        if mode == REPLACE and found["removes"] and options.get("sure") != found["removes"]:
            raise BusinessRuleError("Say yes to what will be deleted first.", code="confirm", status_code=409, details={"removes": found["removes"]})
        if not found["removes"] and not any(n for of in found["counts"].values() for action, n in of.items() if action in DONE):
            wrong = sum(of.get("error", 0) for of in found["counts"].values())
            raise BusinessRuleError("No row of this file can be saved. Correct the wrong cells first." if wrong else "Everything in this file is in the return already. There is nothing to save.", code="nothing")
        write_down(imp, run.lines)
        self.after(imp, run)
        undo.keep(imp, ret.tan, ret.fy, with_salary, before)
        imp.tds_ret, imp.outcome = ret, found
        reports.keep_file(ret.tan, "IMPORT", imp.original_name, service.stored(imp), ret, made_here=False, note=imp.get_kind_display())
        return [*self.not_in(run.lines), *((imp.layout or {}).get("left") or [])]

    def after(self, imp: StagedImport, run: Run):
        pass

    @staticmethod
    def not_in(lines: list[Line]) -> list[dict]:
        """The rows with an error: which cell, and what to do."""
        out = []
        for x in lines:
            if x.errors and not x.skip:
                why = "SOURCE_AMBIGUOUS" if set(x.errors) <= {"challan"} else "SHAPE_MISMATCH"
                out.append(left_out(label_of(x), why, f"{' '.join(x.errors.values())} {WHERE_TO.get(x.kind, '')}".strip(), x.cells.get("amount") or x.cells.get("tax") or ""))
        return out


@register
class Book(_Tds):
    kind = BOOK

    def read(self, imp: StagedImport, opened: Opened) -> Reading:
        return book.read(imp, imp.tds_ret, sheets.read_sheets(imp.original_name, opened.raw))


@register
class Own(_Tds):
    kind = OWN

    def read(self, imp: StagedImport, opened: Opened) -> Reading:
        found, layout = sheets.read_sheets(imp.original_name, opened.raw), imp.layout or {}
        if layout.get("decided"):
            return own.read(imp.tds_ret, found, layout)
        return Reading(status="columns", facts={"layout": own.look(imp.tds_ret, found, layout.get("sheet") or "", layout.get("head") or 0)})


@register
class File(_Tds):
    kind = FILE

    def read(self, imp: StagedImport, opened: Opened) -> Reading:
        if opened.format != "text":
            raise Unreadable("This is not a return file (.txt, .fvu or .tds).")
        x = textfile.read(imp.original_name, opened.text)
        layout = {"file": "return", "tables": sorted({i.kind for i in x.lines}), "who": {"tan": x.tan, "pan": x.pan, "name": x.name}, "period": {"purpose": x.purpose, "fy": x.fy, "quarter": x.quarter, "form": x.form},
                  "token": x.token, "version": x.version, "left": x.left}
        return Reading(items=[item_of(i) for i in x.lines], facts={"layout": layout})

    def match(self, imp: StagedImport):
        """The file says whose it is. Another TAN than the open one is never mixed in."""
        from . import service
        service.find_tan(imp)


@register
class Paid(_Tds):
    kind = PAID

    def open(self, imp: StagedImport, raw: bytes, candidates: list[str], password: str) -> Opened:
        return Opened(raw, "receipts")

    def read(self, imp: StagedImport, opened: Opened) -> Reading:
        return paid.read(imp, imp.tds_ret, imp.original_name, opened.raw)

    def after(self, imp: StagedImport, run: Run):
        from . import service
        paid.mark(imp, run.lines, service.stored(imp))
