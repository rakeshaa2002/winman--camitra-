"""
What an import does to a return.

The review and the save are one and the same run: the review takes everything back at its end. So what the review shows is what the save
does, with the tax, the limits and the checks of the ordinary screens. A row that is wrong is left out and says which cell; the record it
stands for is not touched. A blank cell leaves what is there, except in "replace all", where the file is the whole truth.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.db.models import Q

from apps.core.exceptions import BusinessRuleError
from apps.gst.rules import rupees
from apps.imports.models import StagedImport, StagedItem

from .. import challans, deductions, deductor, fields, law, people, rates
from ..models import NON_RESIDENT, OLD_LAW, PAN_GIVEN, PAN_IN_FILE, TCS, Deductee, TdsChallan, TdsDeduction, TdsReturn
from . import columns
from .columns import NO, Col, Words

ZERO = Decimal(0)
ADD, REPLACE = "ADD", "REPLACE"
HEAD, CHALLAN, ROW, SALARY_ROW = "H", "C", "D", "S"
TABLES = {HEAD: "Deductor", CHALLAN: "Challans", ROW: "Deductions", SALARY_ROW: "Salaries"}
CHUNK = 400
STATE_OF = {v: k for k, v in PAN_IN_FILE.items()}
OF_PAYEE = ("country", "tin", "address", "email", "phone")  # said of a non-resident in each row, kept once with the person
FIELD_OF = {"pan": "pan", "code": "code", "reason_needed": "reason", "note_needed": "note", "rate_needed": "tax", "codes_do_not_add_up": "code", "too_many_codes": "code", "twice": "serial_no", "over_allocated": "interest_here", "same_pan": "pan"}
SOURCES = {"TDS_BOOK": "Excel", "TDS_OWN": "Excel", "TDS_FILE": "Return file", "TDS_PAID": "Bank"}


@dataclass
class Line:
    key: str
    cells: dict
    at: list = field(default_factory=list)        # sheet and row of the file
    errors: dict = field(default_factory=dict)    # field -> what is wrong with it; "" for the row as a whole
    notes: list = field(default_factory=list)     # {level, field, text}
    action: str = ""
    was: dict = field(default_factory=dict)       # field -> what is there now, where it differs
    worked: dict = field(default_factory=dict)    # what the software makes of it: rate, tax, why
    more: dict = field(default_factory=dict)      # what the file says beyond the columns
    skip: bool = False
    again: bool = False                           # the preparer says: enter it, even if there is one like it
    given: dict = field(default_factory=dict)
    record: object = None

    @property
    def kind(self) -> str:
        return self.key[0]

    def fail(self, name: str, message: str):
        self.errors.setdefault(name, message)

    def note(self, text: str, level: str = "note", name: str = ""):
        self.notes.append({"level": level, "field": name, "text": text})

    def data(self) -> dict:
        return {"cells": self.cells, "at": self.at, "errors": self.errors, "notes": self.notes, "action": self.action, "was": self.was, "worked": self.worked, "more": self.more}


def lines_of(imp: StagedImport) -> list[Line]:
    out = []
    for i in imp.items.all():
        d = i.data
        more = d.get("more") or {}
        out.append(Line(i.key, dict(d.get("cells") or {}), d.get("at") or [], notes=[dict(n) for n in more.get("said") or []], more=more, skip=i.dropped, again=i.enter))
    return out


def item_of(line: Line) -> dict:
    """The fields of StagedItem for a line that was just read. What the reading had to say is kept apart: every run writes its own notes."""
    if line.notes:
        line.more["said"] = line.notes
    return {"key": line.key, "group": line.kind, "label": label_of(line)[:200], "kind": "json", "data": line.data(), "method": "file"}


def label_of(line: Line) -> str:
    where = f"{line.at[0]}, row {line.at[1]}" if len(line.at) > 1 else f"{TABLES[line.kind]} {line.key[1:]}"
    return where


class Back(Exception):
    """The end of a review."""


class Run:
    def __init__(self, imp: StagedImport, ret: TdsReturn, mode: str = ADD, tell=None):
        self.imp, self.ret, self.tan, self.mode = imp, ret, ret.tan, mode
        self.tell = tell or (lambda doing, done=0, total=0: None)
        self.words = Words(ret)
        self.lines = lines_of(imp)
        self.tables = (imp.layout or {}).get("tables") or sorted({x.kind for x in self.lines})
        self.source = SOURCES.get(imp.kind, "File")
        self.refs: dict[str, TdsChallan | None] = {}
        self.bad_refs: set[str] = set()
        self.removed = Counter()
        self.new_payees: list[Deductee] = []
        self.later = 0

    def of(self, kind: str) -> list[Line]:
        return [x for x in self.lines if x.kind == kind and not x.skip]

    def go(self) -> dict:
        deductions.open_for_change(self.ret)
        self._deductor()
        self._look_at_challans()
        self._look_at_rows()
        if self.mode == REPLACE:
            self._take_away()
        self._challans()
        self._rows()
        if SALARY_ROW in self.tables:
            from . import salary_book
            salary_book.apply(self)
        for x in self.lines:
            if x.skip:
                x.action = "skip"
            elif x.errors:
                x.action = "error"
        return self.outcome()

    # ------------------------------------------------------------ the deductor

    def _deductor(self):
        ret, tan = self.ret, self.tan
        for line in self.of(HEAD):
            boxes = {b.key: b for part in deductor.boxes(ret.law, line.cells.get("deductor_type") or tan.deductor_type) for b in part}
            now, new = deductor.profile(tan, ret.fy).data, {}
            kind = line.cells.get("deductor_type")
            if kind and kind != tan.deductor_type and law.code_name("DEDUCTOR", ret.law, kind):
                if not tan.deductor_type or self.mode == REPLACE:
                    line.was["deductor_type"] = tan.deductor_type
                    tan.deductor_type = kind
                    tan.save()
                else:
                    line.note(f"Deductor type: the file says {law.code_name('DEDUCTOR', ret.law, kind)}, and here it is {law.code_name('DEDUCTOR', ret.law, tan.deductor_type)}. It stays as it is here.", name="deductor_type")
            for k, v in line.cells.items():
                if not v or k not in boxes or k == "deductor_type":
                    continue
                try:
                    value = deductor._checked(boxes[k], v, ret.law)
                except BusinessRuleError as exc:
                    line.note(f"Not taken: {exc.message}", "warning", k)
                    continue
                if value == now.get(k):
                    continue
                if now.get(k) and self.mode != REPLACE:
                    line.note(f"{boxes[k].label}: here it is something else. It stays as it is here.", name=k)
                    continue
                new[k], line.was[k] = value, now.get(k) or ""
            if new:
                deductor.save(tan, ret.fy, new)
            line.action = "change" if line.was else "same"

    # ------------------------------------------------------------ cells

    def _clean(self, line: Line, cols: list[Col], new: bool):
        """Every cell on its own first, so that all that is wrong with a row is said at once."""
        for c in cols:
            if c.key not in line.cells:
                continue
            try:
                line.cells[c.key] = self.words.clean(c, line.cells[c.key])
            except BusinessRuleError as exc:
                line.fail(c.key, exc.message)
        if new:
            for c in cols:
                if c.needed and not line.cells.get(c.key) and c.key not in line.errors:
                    line.fail(c.key, f"{c.label} is missing.")

    def _number(self, line: Line) -> int:
        text = str(line.cells.get(NO) or "").strip().removesuffix(".0")
        return int(text) if text.isdigit() and len(text) < 18 else 0

    def _differences(self, line: Line, cols: list[Col], now: dict, leave=()) -> dict:
        """field -> new value, where the file says something else than what is there."""
        out = {}
        for c in cols:
            if c.key in (NO, *leave) or c.key not in line.cells:
                continue
            new, old = line.cells[c.key], now.get(c.key) or ""
            if new == "" and (self.mode != REPLACE or c.needed or c.key == "tax"):
                continue
            if not same(c, old, new):
                out[c.key] = new
        return out

    # ------------------------------------------------------------ challans: which record is meant

    def _look_at_challans(self):
        ret, cols = self.ret, columns.for_challans(self.ret)
        lines = self.of(CHALLAN)
        days = {str(x.cells.get("date"))[:10] for x in lines}
        numbers = {n for x in lines if (n := self._number(x))}
        for line in lines:
            self._clean(line, cols, False)
            if (c := line.cells).get("bsr") and "bsr" not in line.errors:
                c["bsr"] = c["bsr"].zfill(int(law.param("bsr_digits", deductions.period_of(ret).start, ret.firm_id) or 0))
        days = {x.cells["date"] for x in lines if x.cells.get("date") and "date" not in x.errors}
        own = Q(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter)
        have = {c.pk: c for c in TdsChallan.objects.filter(tan=self.tan).filter(own | Q(date__in=days) | Q(pk__in=numbers)).prefetch_related("codes", "allocations")}
        self.have, taken, seen = have, set(), set()
        for line in lines:
            c, ref = line.cells, line.cells.get("id") or ""
            if ref and ref in seen:
                line.fail("id", f"Challan ID {ref} is there twice.")
            seen.add(ref)
            found = have.get(self._number(line))
            if found is None and c.get("bsr") and c.get("serial_no"):
                found = next((x for x in have.values() if (x.bsr, x.date.isoformat(), x.serial_no.lstrip("0")) == (c["bsr"], c.get("date"), c["serial_no"].lstrip("0"))), None)
                if found and found.pk in taken:
                    line.fail("serial_no", "The same challan is in the file twice: same date, BSR code and serial number.")
                    found = None
            elif found is None and not line.again:
                found = next((x for x in have.values() if x.pk not in taken and not x.bsr and not x.serial_no and self._own(x) and x.date.isoformat() == c.get("date") and f"{x.tax:.2f}" == c.get("tax")), None)
            if found:
                taken.add(found.pk)
            line.record = found
            if found is None:
                self._clean(line, cols, True)
            self._adds_up(line)
        self.challans_kept = taken

    def _own(self, c: TdsChallan) -> bool:
        return (c.purpose, c.fy, c.quarter) == (self.ret.purpose, self.ret.fy, self.ret.quarter)

    def _adds_up(self, line: Line):
        c = line.cells
        if not c.get("total") or line.errors:
            return
        parts = sum((Decimal(c.get(k) or 0) for k, _ in challans.AMOUNTS), ZERO)
        if parts != Decimal(c["total"]) and (line.record is None or any(k in c and c[k] for k, _ in challans.AMOUNTS)):
            line.fail("total", f"Its parts add up to {rupees(parts)}, and the total says {rupees(Decimal(c['total']))}.")

    # ------------------------------------------------------------ challans: write

    def _challans(self):
        ret, cols = self.ret, columns.for_challans(self.ret)
        lines = self.of(CHALLAN)
        for n, line in enumerate(lines, 1):
            self.tell("Challans", n, len(lines))
            ref, c = line.cells.get("id") or "", line.record
            if not line.errors:
                self._one_challan(line, cols)
            if ref:
                self.refs[ref] = line.record
                if line.errors:
                    self.bad_refs.add(ref)
            elif c is None and line.record is not None:
                line.note("No deduction can name this challan, because it has no Challan ID.") if ROW in self.tables and self.of(ROW) else None

    def _one_challan(self, line: Line, cols: list[Col]):
        ret, c, cells = self.ret, line.record, line.cells
        given = {}
        if c is None:
            given = {k.key: cells[k.key] for k in cols if k.key not in ("id", "total", NO, "code") and cells.get(k.key)}
            line.action = "add"
            if cells.get("code"):
                given |= self._codes(cells["code"])
        else:
            now = columns.of_challan(c, ret)
            leave = ("id", "total") if self._own(c) else [x.key for x in cols if x.key not in ("interest_here", "others_here")]
            changed = self._differences(line, cols, now, leave)
            if not self._own(c):
                others = [x.label for x in cols if x.key not in ("id", "total", NO, "code", "interest_here", "others_here", "minor_head", "book_entry") and cells.get(x.key) and not same(x, now.get(x.key) or "", cells[x.key])]
                line.note(f"This challan was entered in {law.form_of_year(c.purpose, c.fy).number}, Q{c.quarter} {c.fy}. It is used here as it is there." + (f" The file differs in: {', '.join(others)}." if others else ""), "warning" if others else "note")
            line.was = {k: now.get(k) or "" for k in changed}
            line.action = "change" if changed else "same"
            if not changed:
                return
            given = {k: v for k, v in changed.items() if k != "code"}
            if "code" in changed:
                given |= self._codes(changed["code"]) if changed["code"] else {"section": ""} if ret.law == OLD_LAW else {"codes": []}
            given["for"] = (ret.purpose, ret.fy, ret.quarter)
        try:
            with transaction.atomic():
                made = challans.save(self.tan, ret.fy, ret.quarter, ret.purpose, given, c)
                if c is None:
                    TdsChallan.objects.filter(pk=made.pk).update(source=self.source)
        except BusinessRuleError as exc:
            line.fail(self._where(exc, cols), exc.message)
            if c is not None:
                line.record = TdsChallan.objects.filter(pk=c.pk).prefetch_related("codes", "allocations").first()
            return
        line.record = made

    def _codes(self, text: str) -> dict:
        parts = columns.codes_of(text)
        return {"section": parts[0][0]} if len(parts) == 1 else {"codes": [{"code": k, "tax": v} for k, v in parts]}

    def _where(self, exc: BusinessRuleError, cols: list[Col]) -> str:
        """Which cell a refusal of the ordinary code is about."""
        if exc.code in FIELD_OF:
            return FIELD_OF[exc.code]
        said = exc.message.lower()
        names = sorted(((c.label.lower(), c.key) for c in cols if c.key != NO), reverse=True, key=lambda x: len(x[0]))
        return next((key for label, key in names if said.startswith(label)), "")

    # ------------------------------------------------------------ deductions: whose, and which record is meant

    def load_people(self):
        """The payees and employees of the client, once for all tables of a file."""
        if hasattr(self, "people"):
            return
        self.people = {p.pk: p for p in Deductee.objects.filter(client=self.tan.client)}
        self.by_pan = {p.pan: p for p in self.people.values() if p.pan}
        self.by_name: dict[str, list[Deductee]] = defaultdict(list)
        for p in self.people.values():
            self.by_name[_name(p.name)].append(p)

    def of_name(self, name: str) -> list[Deductee]:
        return self.by_name.get(_name(name), [])

    def _look_at_rows(self):
        lines = self.of(ROW)
        self.rows_kept: set[int] = set()
        if not lines and ROW not in self.tables:
            return
        cols = self.row_cols = columns.for_deductions(self.ret)
        self.load_people()
        rows = {r.pk: r for r in self.ret.deductions.select_related("deductee", "challan")}
        for r in rows.values():
            r.deductee = self.people.get(r.deductee_id, r.deductee)
        waiting = []
        for line in lines:
            self._clean(line, cols, False)
            found = rows.get(self._number(line))
            if found and found.pk not in self.rows_kept:
                line.record = found
                self.rows_kept.add(found.pk)
            else:
                self._clean(line, cols, True)
                waiting.append(line)
        alike: dict = defaultdict(list)
        for r in rows.values():
            if r.pk not in self.rows_kept:
                alike[(r.deductee_id, r.paid_on.isoformat(), f"{r.amount:.2f}")].append(r)
        for line in waiting:
            if line.errors or line.again:
                continue
            who, c = self._known(line), line.cells
            left = [r for r in alike.get((who.pk if who else 0, c["paid_on"], c["amount"]), []) if r.pk not in self.rows_kept and c.get("code") in ("", None, r.code)]
            if left:
                line.record = next((r for r in left if self._is_challan(r.challan, c.get("challan"))), left[0])
                self.rows_kept.add(line.record.pk)

    def _is_challan(self, c: TdsChallan | None, ref: str | None) -> bool:
        return bool(c and ref) and (ref.lstrip("0") == c.serial_no.lstrip("0") or any(x.record is not None and x.record.pk == c.pk for x in self.of(CHALLAN) if x.cells.get("id") == ref))

    def _known(self, line: Line) -> Deductee | None:
        """The person a row is about, if there is one already."""
        pan, name = line.cells.get("pan") or "", _name(line.cells.get("name"))
        if fields.is_pan(pan):
            found = self.by_pan.get(pan)
            if found:
                return found
            same_ = [p for p in self.by_name.get(name, []) if not p.pan]
            return same_[0] if len(same_) == 1 else None
        there = self.by_name.get(name, [])
        return there[0] if len(there) == 1 else None

    def _person(self, line: Line) -> Deductee | None:
        """The same, and a new record where there is none. None: the row says why."""
        c, row = line.cells, line.record
        pan, name = c.get("pan") or "", c.get("name") or ""
        hidden = people.HIDDEN in pan
        given = pan if fields.is_pan(pan) else ""
        if row is not None and (hidden or not given or row.deductee.pan == given) and (not name or people.same_name(name, row.deductee.name) or row.deductee.pan == given != ""):
            who = row.deductee
        else:
            there = self.by_name.get(_name(name), [])
            if not given and len(there) > 1:
                line.fail("pan", f"There are {len(there)} payees called {name}. Give the PAN, so that the right one is taken.")
                return None
            who = self._known(line)
            if who is None and hidden:
                line.fail("pan", "The PAN is masked in this file, and nobody has this name here. Type the PAN.")
                return None
        try:
            if who is None:
                who = people.save(self.tan.client, {"name": name, "pan": given, "kind": c.get("kind") or "", **({} if given else {"pan_state": STATE_OF.get(pan, "")}), **{k: c[k] for k in OF_PAYEE if c.get(k)}})
                self._remember(who)
                self.new_payees.append(who)
                line.worked["new_payee"] = True
                return who
            more = {k: c[k] for k in OF_PAYEE if c.get(k) and not getattr(who, k)}
            if given and not who.pan:
                more["pan"] = given
                line.note(f"The PAN is added to the record of {who.name}.", name="pan")
            elif who.pan and not given and not hidden and row is None:
                line.note("The PAN is taken from the record here.", name="pan")
            if c.get("kind") and not who.kind:
                more["kind"] = c["kind"]
            if more:
                who = people.save(self.tan.client, more, who)
                self._remember(who)
        except BusinessRuleError as exc:
            line.fail(self._where(exc, self.row_cols), exc.message)
            return None
        if name and not people.same_name(name, who.name):
            line.note(f"Here this PAN belongs to {who.name}. The name stays as it is here.", "warning", "name")
        return who

    def _remember(self, p: Deductee):
        self.people[p.pk] = p
        if p.pan:
            self.by_pan[p.pan] = p
        same_ = self.by_name[_name(p.name)]
        if all(x.pk != p.pk for x in same_):
            same_.append(p)

    # ------------------------------------------------------------ "replace all"

    def _take_away(self):
        """What is in the return and not in the file. Only of the tables that the file has."""
        if ROW in self.tables:
            ids = list(self.ret.deductions.exclude(pk__in=self.rows_kept).values_list("pk", flat=True))
            if ids:
                self.tell("Taking away what is not in the file", 0, len(ids))
                deductions.delete(self.ret, ids)
                self.removed["deductions"] = len(ids)
        if CHALLAN in self.tables:
            for c in list(TdsChallan.objects.filter(tan=self.tan, purpose=self.ret.purpose, fy=self.ret.fy, quarter=self.ret.quarter).exclude(pk__in=self.challans_kept)):
                if not TdsDeduction.objects.filter(challan=c).exists():
                    challans.remove(c)
                    self.removed["challans"] += 1

    # ------------------------------------------------------------ deductions: write

    def _rows(self):
        lines = self.of(ROW)
        if not lines:
            return
        ret = self.ret
        by_serial: dict = defaultdict(list)
        for c in challans.of_return(ret):
            by_serial[c.serial_no.lstrip("0")].append(c)
        loaded: dict = {}
        ready = []
        for n, line in enumerate(lines, 1):
            if n % 25 == 0:
                self.tell("Payees", n, len(lines))
            if line.errors:
                continue
            challan = self._challan_of(line, by_serial)
            who = None if line.errors else self._person(line)
            if line.errors:
                continue
            self._ask(line, who, challan, loaded)
            if line.given:
                ready.append(line)
        saved = self._save(ready)
        self._after(ready, saved)

    def _challan_of(self, line: Line, by_serial) -> TdsChallan | None:
        ref = line.cells.get("challan") or ""
        if not ref:
            return None
        if ref in self.bad_refs:
            line.fail("challan", f"Challan {ref} has an error, so this row waits for it.")
            return None
        if self.refs.get(ref):
            return self.refs[ref]
        found = by_serial.get(ref.lstrip("0"), []) if ref.lstrip("0") else []
        if len(found) == 1:
            return found[0]
        line.fail("challan", f"{'More than one challan' if found else 'No challan'} with the ID or serial number {ref}.")
        return None

    def _ask(self, line: Line, who: Deductee, challan, loaded: dict):
        """What goes to the ordinary save of a deduction: all that the file says of a new row, and of an old one what differs."""
        c, row, ret = line.cells, line.record, self.ret
        own = {x.key for x in self.row_cols} & set(deductions.EXTRA)
        plain = ("amount", "paid_on", "deducted_on", "surcharge", "cess", "reason", "certificate_no", "uin", "code", "tax")
        code = c.get("code") or (row.code if row else "")
        if row is None:
            line.action = "add"
            given = {"deductee": who.pk, **{k: c[k] for k in (*plain, *own) if c.get(k)}}
            given |= line.more.get("extra") or {}
            if challan is not None:
                given["challan"] = challan.pk
            if c.get("rate"):
                day = c["paid_on"]
                if (code, day) not in loaded:
                    loaded[(code, day)] = not code or any(r.code == code and r.rate is not None for r in law.rules(ret.firm_id, fields.date(day), ret.purpose))
                if c.get("reason") or not c.get("tax") or not loaded[(code, day)]:
                    given["rate"] = c["rate"]
        else:
            now = columns.of_deduction(row)
            changed = self._differences(line, self.row_cols, now, ("challan", "name", "pan", "kind", *OF_PAYEE) if ret.purpose != NON_RESIDENT else ("challan", "name", "pan", "kind", *(k for k in OF_PAYEE if k != "country")))
            if self.imp.kind == "TDS_FILE" and "rate" in changed and "tax" not in changed and not c.get("reason"):
                del changed["rate"]  # said when the row was new: the rate of the law stands, and the tax is that of the file
            line.was = {k: now.get(k) or "" for k in changed}
            given = dict(changed)
            if who.pk != row.deductee_id:
                given["deductee"], line.was["name"] = who.pk, row.deductee.name
            if (challan is not None or (self.mode == REPLACE and "challan" in c)) and (challan.pk if challan else None) != row.challan_id:
                given["challan"] = challan.pk if challan else None
                line.was["challan"] = row.challan.serial_no or f"{row.challan.date:%d-%m-%Y}" if row.challan else ""
            line.action = "change" if given else "same"
            if given:
                given["id"] = row.pk
                if c.get("tax"):
                    given["tax"] = c["tax"]
            line.worked |= {"rate": now["rate"], "tax": now["tax"], "why": row.why}
        line.given = given

    def _save(self, lines: list[Line]) -> dict[str, int]:
        """In the order of the payments, because a limit of the year counts them so."""
        out, lines = {}, sorted(lines, key=lambda x: x.cells.get("paid_on") or x.record.paid_on.isoformat())
        for start in range(0, len(lines), CHUNK):
            todo = lines[start:start + CHUNK]
            self.tell("Deductions", start, len(lines))
            while todo:
                try:
                    with transaction.atomic():
                        done = deductions.save(self.ret, [x.given for x in todo])
                except BusinessRuleError as exc:
                    bad = (exc.details or {}).get("rows")
                    if exc.code != "rows" or not bad:
                        raise
                    for i, said in bad.items():
                        todo[int(i)].fail(self._where(BusinessRuleError(said["message"], code=said["code"]), self.row_cols), said["message"])
                    todo = [x for i, x in enumerate(todo) if str(i) not in bad]
                    continue
                out.update({x.key: pk for x, pk in zip(todo, done["saved"])})
                self.later += len(done["changed"])
                break
        return out

    def _after(self, lines: list[Line], saved: dict[str, int]):
        """The rows in the order of the file, and what the ordinary screen would say of them."""
        if not saved:
            return
        rows = {r.pk: r for r in TdsDeduction.objects.filter(pk__in=saved.values()).select_related("deductee", "challan")}
        fresh = [rows[saved[x.key]] for x in lines if x.record is None and x.key in saved]
        for r, position in zip(fresh, sorted(r.position for r in fresh)):
            r.position = position
        TdsDeduction.objects.bulk_update(fresh, ["position"], batch_size=500)
        shown = {v["id"]: v for v in deductions.listed(self.ret, list(rows.values()))}
        for x in lines:
            if x.key not in saved:
                continue
            row, v = rows[saved[x.key]], shown[saved[x.key]]
            x.record = row
            x.worked |= {"rate": v["rate"], "tax": f"{row.tax:.2f}", "why": row.why, "code": v["code_label"]}
            for r in v["remarks"]:
                x.note(r["text"], r["level"], r["field"])
            if row.typed == "TAX" and row.rate:
                by_law = row.taxed_on * row.rate / 100
                if abs(by_law - row.tax) >= 1:
                    x.note(f"At {rates.percent(row.rate)} the tax is {rupees(by_law.quantize(Decimal(1)))}. The tax of the file is kept.", "warning", "tax")
            elif row.typed == "TAX":
                x.note("By the law no tax was due on this payment. The tax of the file is kept.", "note", "tax")
            if x.cells.get("rate") and "rate" not in x.given and not same_number(x.cells["rate"], v["rate"]) and x.action == "add":
                x.note(f"The file has a rate of {x.cells['rate']}%. The rate of the law, {v['rate'] or 0}%, is kept, because no reason for another one is given.", "warning", "rate")

    # ------------------------------------------------------------ what came of it

    def outcome(self) -> dict:
        counts = {k: dict(Counter(x.action for x in self.lines if x.kind == k)) for k in TABLES if any(x.kind == k for x in self.lines)}
        good = lambda kind: [x for x in self.of(kind) if not x.errors]
        total = lambda lines, name: f"{sum((Decimal(x.cells.get(name) or 0) for x in lines), ZERO):.2f}"
        sums = {"challans": {"tax": total(good(CHALLAN), "tax"), "interest": total(good(CHALLAN), "interest")}, "rows": {"amount": total(good(ROW), "amount"), "tax": f"{sum((Decimal(x.worked.get('tax') or 0) for x in good(ROW)), ZERO):.2f}"}}
        if SALARY_ROW in counts:
            worked = lambda name: f"{sum((Decimal(x.worked.get(name) or 0) for x in good(SALARY_ROW)), ZERO):.2f}"
            sums["salaries"] = {"income": worked("total_income"), "tax": worked("net_tax")}
        return {"mode": self.mode, "tables": self.tables, "counts": counts, "sums": sums, "removes": dict(self.removed), "new_payees": len(self.new_payees), "later": self.later, "form": law.form_of_year(self.ret.purpose, self.ret.fy).number,
                "fy": self.ret.fy, "quarter": self.ret.quarter, "stamp": {}}


def _name(text) -> str:
    return " ".join(sorted("".join(ch if ch.isalnum() else " " for ch in str(text or "").lower()).split()))


def same_number(a, b) -> bool:
    try:
        return Decimal(a or 0) == Decimal(b or 0)
    except ArithmeticError:
        return False


def same(c: Col, old: str, new: str) -> bool:
    if old == new:
        return True
    if c.kind in ("amount", "rate", "money"):
        return same_number(old, new)
    if c.kind == "digits":
        return old.lstrip("0") == new.lstrip("0")
    if c.kind == "yes":
        return (old or "No") == (new or "No")
    if c.kind == "text":
        return " ".join(old.split()) == " ".join(new.split())
    return False


# ---------------------------------------------------------------- the two ways to run it

def write_down(imp: StagedImport, lines: list[Line]):
    """The findings of a run, on the items. Not through save(): the change log is no place for whole rows with their PANs."""
    by_key = {x.key: x for x in lines}
    items = list(imp.items.all())
    for i in items:
        i.data = by_key[i.key].data()
    StagedItem.objects.bulk_update(items, ["data"], batch_size=500)


def review(imp: StagedImport, ret_of, mode: str = ADD, tell=None) -> dict:
    """Everything an import would do, with nothing left of it afterwards. ret_of(): the return, which may not be there yet."""
    run = None
    try:
        with transaction.atomic():
            run = Run(imp, ret_of(), mode, tell)
            found = run.go()
            raise Back
    except Back:
        pass
    write_down(imp, run.lines)
    imp.outcome = found
    imp.save()
    return found
