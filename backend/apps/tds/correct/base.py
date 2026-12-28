"""
Where a correction starts: the consolidated file of the quarter, which is what the department has after the last statement it took.

The file is put beside the rows here, record by record. What the department has goes before what is here: a row that differs is brought in
line first, so that from then on every difference is one that somebody made. Which record here is which line there is remembered, together
with the lines as they came; a correction names a line by its number and repeats some of what it said.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter, defaultdict
from decimal import Decimal
from types import SimpleNamespace

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.gst.periods import financial_year, month_start, start_of
from apps.imports import staging
from apps.portal.models import PendingRequest

from .. import challans, deductions, deductor, fields, law, records, reports, returns
from ..filing import asked, review, service
from ..intake import textfile
from ..intake.columns import Words, for_deductions
from ..intake.run import CHALLAN, REPLACE, ROW, Line, Run, _name
from ..making import writer
from ..models import (
    CORRECTION, DRAFT, NEW_LAW, NIL_RETURN, REJECTED, Deductee, TdsBase, TdsChallan, TdsChallanAllocation, TdsChallanCode, TdsDeduction, TdsReturn, TdsSalary, locked_error,
)
from . import compare

ZERO = Decimal(0)
FH, BH, CD, DD, SD, S16, C6A = "FH", "BH", "CD", "DD", "SD", "S16", "C6A"
SHOWN = 6  # names in one sentence


# ---------------------------------------------------------------- may it be corrected

def until(ret: TdsReturn) -> dt.date | None:
    """The last day for a correction: so many years after the end of the year in which the statement was due."""
    due = returns.due_date(ret)
    if due is None:
        return None
    return month_start(start_of(financial_year(due)), 12 * (1 + int(law.need("correction_years", due, ret.firm_id)))) - dt.timedelta(days=1)


def time_limit(ret: TdsReturn, today: dt.date) -> dict:
    """For a statement of the old Act a Chartered Accountant has to say how long it can still be corrected, so there it is not a stop."""
    last, sure = until(ret), ret.law == NEW_LAW
    over = bool(last and today > last)
    return {"until": last, "sure": sure, "over": over,
            "text": "" if last is None else (f"A correction can be filed until {last:%d-%m-%Y}." if not over else f"A correction could be filed until {last:%d-%m-%Y}.") + ("" if sure else " CA to confirm, because this statement is of the 1961 Act.")}


def cannot(prev: TdsReturn, today: dt.date) -> str:
    """Why no correction can start from this return. Empty: one can."""
    if prev.kind == NIL_RETURN or not prev.locked:
        return "Only a filed return is corrected. Change this one as it is."
    if prev.status == REJECTED:
        return "A rejected return was never filed, so there is nothing to correct. File it again."
    last = returns.latest(prev.tan, prev.purpose, prev.fy, prev.quarter)
    if last.pk != prev.pk:
        return f"There is a later return of this quarter: {returns.called(last)}. Go on from there."
    if said := writer.why_not(prev, CORRECTION):
        return said
    limit = time_limit(prev, today)
    return limit["text"] if limit["over"] and limit["sure"] else ""


# ---------------------------------------------------------------- the consolidated file

def _raw(rows) -> dict:
    """Every record with its fields as they stand in the file: FH and BH once, the others by the numbers they have there."""
    out: dict = {FH: {}, BH: {}, CD: {}, DD: {}, SD: {}, S16: {}, C6A: {}, "at": {}}
    for n, kind, v in rows:
        if v is None:
            continue
        if kind in (FH, BH):
            out[kind] = v
        elif kind in (CD, SD):
            out[kind][v["number"]] = v
            out["at"][n] = v["number"]
        elif kind == DD:
            out[DD][f"{v['challan']}/{v['number']}"] = v
            out["at"][n] = f"{v['challan']}/{v['number']}"
        elif kind in (S16, C6A):
            out[kind].setdefault(v["salary"], []).append(v)
    return out


def _read(prev: TdsReturn, name: str, raw: bytes, password: str) -> tuple[textfile.Found, dict, bytes]:
    """(what an import would read, every record as it stands, the file itself without its zip)"""
    asked_for = PendingRequest.objects.filter(tds_return=prev, source=asked.CONSO).exclude(reference="").values_list("reference", flat=True)
    tan = prev.tan.tan
    try:
        if raw.startswith(b"%PDF"):
            raise staging.Unreadable("This is a PDF. The consolidated file of TRACES is a zip with one file in it that ends in .tds.")
        opened = staging.open_file(raw, [*(f"{tan}_{r}" for r in asked_for), tan, tan.lower()], password)
        if opened.format != "text":
            raise staging.Unreadable("This is not the consolidated file. TRACES gives it as a zip with one file in it that ends in .tds.")
        if name.lower().endswith(".fvu") or name.lower().endswith(".fvu.zip"):
            raise staging.Unreadable("This is the file that was made for filing, not what the department has. Ask for the consolidated file on TRACES.")
        found = textfile.read("consolidated.tds", opened.text)
        held = _raw(textfile.raw("consolidated.tds", opened.text))
    except staging.PasswordNeeded:
        raise BusinessRuleError("The zip has a password. For a consolidated file it is TAN_request number, for example BLRA12345B_1234567.", code="password", status_code=409) from None
    except staging.Unreadable as exc:
        raise BusinessRuleError(str(exc), code="unreadable") from None
    form = law.form_of_year(prev.purpose, prev.fy).number
    if found.tan != tan:
        raise BusinessRuleError("This file is of another TAN.", code="other_file")
    if (found.purpose, found.fy, found.quarter) != (prev.purpose, prev.fy, prev.quarter):
        raise BusinessRuleError(f"This file is Form {found.form}, Q{found.quarter} {found.fy}. The return is Form {form}, Q{prev.quarter} {prev.fy}.", code="other_file")
    return found, held, opened.raw


def _other_token(prev: TdsReturn, held: dict) -> str:
    """The token number in the file, where it is neither of the last statement nor of the regular one."""
    first = returns.regular(prev)
    known = {prev.token_no, first.token_no if first else ""}
    named = [t for k in ("token", "original_token") if len(t := held[BH].get(k, "")) == service.TOKEN_DIGITS and t.isdecimal()]
    return "" if not named or set(named) & known else named[0]


@transaction.atomic
def start(prev: TdsReturn, name: str, raw: bytes, today: dt.date, *, password: str = "", go_on: bool = False) -> TdsReturn:
    """A new correction with what the department has in it. go_on: the file names another token number, and it is the right one all the same."""
    if said := cannot(prev, today):
        raise BusinessRuleError(said, code="no_correction", status_code=409)
    found, held, content = _read(prev, name, raw, password)
    if (other := _other_token(prev, held)) and not go_on:
        raise BusinessRuleError(f"This file is of the statement with token number {other}, and the last one here has {prev.token_no or 'none'}. If a later correction was filed elsewhere, that is right. Is this the latest consolidated file?",
                                code="other_token", status_code=409)
    was_filed = service.as_filed(prev)
    new, moved = returns.next_of(prev, CORRECTION)
    service.lock_salaries(prev, False)
    # the tax of a filed row was deducted: no rate of today changes it any more
    typed = lambda: new.deductions.filter(typed="").update(typed="TAX")
    typed()
    before = compare.read(writer.regular(new))
    run = Align(new, found, held, moved, was_filed, before)
    run.go()
    typed()
    said = run.told()
    links = {"rows": {str(x.record.pk): held["at"][x.at[1]] for x in run.lines if x.kind == ROW and x.record is not None and not x.errors}, "challans": run.challan_numbers(),
             "nil": [k for k, v in held[CD].items() if v.get("nil", "").upper() == "Y"], "salaries": {}}
    if held[SD]:
        links["salaries"], more = _salaries(new, held, was_filed)
        said += more
    if not held[FH].get("file_hash"):
        said.append("The file has no control number of its own. A consolidated file from TRACES has one, and the checking utility asks for it.")
    if found.left:
        said.append(f"{len(found.left)} record{'' if len(found.left) == 1 else 's'} of the file could not be read. They stay at the department as they are.")
    file = reports.keep_file(prev.tan, "CONSO", f"{name.rsplit('.', 1)[0]}.tds", content, prev, made_here=False)
    held.pop("at")
    TdsBase.objects.create(ret=new, file=file, records=held, links=links, echo=compare.read(writer.regular(new)), was={**_was(new), "said": said})
    asked.closed(prev, asked.CONSO)
    review.set_status(new, DRAFT, f"Started from the consolidated file of {returns.called(prev)}")
    return new


def _was(ret: TdsReturn) -> dict:
    """Our records as they stand once they agree with the department."""
    held = challans.of_return(ret)
    return {"rows": {str(r.pk): records.dump(r) for r in ret.deductions.all()}, "deductor": {"type": ret.tan.deductor_type, "data": deductor.profile(ret.tan, ret.fy).data},
            "challans": {str(c.pk): {**records.dump(c), "codes": [[x.code, records.plain(x.tax)] for x in c.codes.all()], "here": _here(c, ret)} for c in held}}


def _here(c: TdsChallan, ret: TdsReturn) -> list | None:
    return next(([records.plain(a.interest), records.plain(a.others)] for a in c.allocations.all() if (a.purpose, a.fy, a.quarter) == (ret.purpose, ret.fy, ret.quarter)), None)


def _salaries(ret: TdsReturn, held: dict, was_filed: dict) -> tuple[dict, list[str]]:
    """employee -> number of the salary in the file. An employee is found by the PAN that was filed, and then by the one there is now."""
    by_pan: dict[str, int] = {}
    for s in TdsSalary.objects.filter(tan=ret.tan, fy=ret.fy).select_related("deductee"):
        if s.deductee.pan:
            by_pan[s.deductee.pan] = s.deductee_id
    here = set(by_pan.values())
    for s in was_filed.get("salaries") or []:
        if s["payee"].get("pan") and s["payee"]["id"] in here:
            by_pan[s["payee"]["pan"]] = s["payee"]["id"]
    links, missing = {}, []
    for number, v in held[SD].items():
        who = by_pan.get(v["pan"].upper())
        if who and str(who) not in links:
            links[str(who)] = number
        else:
            missing.append(v["name"])
    said = [f"The salaries of {_names(missing)} are in the file and not here. They stay at the department as they are."] if missing else []
    return links, said


def _names(names: list[str]) -> str:
    return ", ".join(names[:SHOWN]) + (f" and {len(names) - SHOWN} more" if len(names) > SHOWN else "")


# ---------------------------------------------------------------- the file beside the rows

class Align(Run):
    """An import of the consolidated file that replaces what is here, but only where the two differ."""

    def __init__(self, ret: TdsReturn, found: textfile.Found, held: dict, moved: dict[int, int], was_filed: dict, before: dict):
        self.imp, self.ret, self.tan, self.mode, self.tell = SimpleNamespace(kind="TDS_FILE", layout={}), ret, ret.tan, REPLACE, lambda *a: None
        self.words, self.source = Words(ret), "Return file"
        self.held, self.moved, self.was_filed, self.before = held, moved, was_filed, before
        # a payment that an earlier correction set to nil is still in the file, as nothing
        nothing = lambda x: x.kind == ROW and not any(textfile.money(held[DD][held["at"][x.at[1]]].get(k, "")) for k in ("amount", "value", "total"))
        self.lines: list[Line] = [x for x in found.lines if x.kind in (CHALLAN, ROW) and not nothing(x)]
        self.tables = [CHALLAN, ROW]
        self.refs, self.bad_refs, self.removed, self.new_payees, self.later = {}, set(), Counter(), [], 0
        self.failed: list[str] = []
        self.gone: list[str] = []
        self.fixed = 0

    # ------------------------------------------------ challans

    def _look_at_challans(self):
        super()._look_at_challans()
        numbers = Counter(x.cells.get("id") for x in self.of(CHALLAN))
        for line in self.of(CHALLAN):
            c = line.record
            if c is None:
                continue
            if self.ret.law == NEW_LAW or not line.cells.get("code"):
                line.cells.pop("code", None)  # worked out from the payments: what is here is better
            ours = self.before[CD].get(str(c.pk))
            if line.errors:
                self._leave(line)
            elif ours and numbers[line.cells["id"]] == 1 and self._is_once(line) and not compare.differences(CD, ours, self.held[CD][line.cells["id"]]):
                line.skip = True

    def _is_once(self, line: Line) -> bool:
        """Older returns list a challan once for each section."""
        return len(self._numbers_of(line.record)) < 2

    def _leave(self, line: Line):
        """The file has something else for a challan, and it cannot be taken over: the ordinary rules say no."""
        self.failed.append(f"Challan of {line.record.date:%d-%m-%Y}, no. {line.record.serial_no or 'none'}: {' '.join(line.errors.values())} It stays as it is here.")
        line.errors, line.skip = {}, True

    def _challans(self):
        super()._challans()
        for line in self.lines:
            if line.kind == CHALLAN and line.record is not None:
                if line.errors:
                    self._leave(line)
                self.refs[line.cells["id"]] = line.record
                self.bad_refs.discard(line.cells["id"])
                self.fixed += line.action == "change"

    def _numbers_of(self, c: TdsChallan) -> list[str]:
        """Its numbers in the file."""
        out = []
        for number, v in self.held[CD].items():
            serial = v.get("serial_no") or v.get("ddo_serial") or ""
            if v.get("nil", "").upper() != "Y" and (v["bsr"].lstrip("0"), v["date"], serial.lstrip("0")) == (c.bsr.lstrip("0"), f"{c.date:%d%m%Y}", c.serial_no.lstrip("0")):
                out.append(number)
        return out

    def challan_numbers(self) -> dict[str, list[str]]:
        """challan here -> its numbers in the file. One that could not be brought in line keeps the number of the line it was found for."""
        out = {}
        for line in self.lines:
            if line.kind == CHALLAN and line.record is not None:
                out[str(line.record.pk)] = self._numbers_of(line.record) or [line.cells["id"]]
        return out

    # ------------------------------------------------ payments

    def load_people(self):
        """A PAN that was put right here before the correction began is still the old one in the file."""
        super().load_people()
        for pk, p in self.was_filed["payees"].items():
            if p.get("pan") and p["pan"] not in self.by_pan and int(pk) in self.people:
                self.by_pan[p["pan"]] = self.people[int(pk)]

    def _look_at_rows(self):
        self._link()
        super()._look_at_rows()
        of = {x.cells.get("id"): x for x in self.lines if x.kind == CHALLAN}
        for line in self.of(ROW):
            r = line.record
            if r is None or line.errors:
                continue
            c = of.get(line.cells.get("challan"))
            ours = self.before[DD].get(str(r.pk))
            if ours and (c.record.pk if c and c.record else 0 if c else None) == r.challan_id and not compare.differences(DD, ours, self.held[DD][self.held["at"][line.at[1]]]):
                line.skip = True

    def _link(self):
        """Which row is which: by what was filed. The same payment twice is told apart by its challan, and then by its place."""
        self.load_people()
        cols = {c.key: c for c in for_deductions(self.ret)}
        clean = lambda line, k: self._plain(cols[k], line.cells.get(k)) if k in cols else ""
        ids = {}
        for x in self.lines:
            if x.kind == CHALLAN:
                ids[x.cells.get("id")] = (str(x.cells.get("bsr") or "").lstrip("0"), str(x.cells.get("date") or ""), str(x.cells.get("serial_no") or "").lstrip("0"))
        challan_of = {c["id"]: (c["bsr"].lstrip("0"), c["date"], c["serial_no"].lstrip("0")) for c in self.was_filed["challans"]}
        filed = []
        for r in self.was_filed["rows"]:
            if r["id"] not in self.moved:
                continue
            who = self.was_filed["payees"].get(str(r["deductee_id"])) or {}
            filed.append((r["id"], {"pan": records.put_back(Deductee(), who).pan_in_file, "name": _name(who.get("name", "")), "paid_on": r["paid_on"], "amount": Decimal(r["amount"]), "code": r["code"], "challan": challan_of.get(r["challan_id"]),
                                    "total": Decimal(r["tax"]) + Decimal(r["surcharge"]) + Decimal(r["cess"])}))
        lines = []
        for x in self.lines:
            if x.kind == ROW:
                lines.append((x, {"pan": (x.cells.get("pan") or "").upper(), "name": _name(x.cells.get("name") or ""), "paid_on": clean(x, "paid_on"), "amount": textfile.money(clean(x, "amount")), "code": x.cells.get("code") or "",
                                  "challan": ids.get(x.cells.get("challan")), "total": sum((textfile.money(clean(x, k)) for k in ("tax", "surcharge", "cess")), ZERO)}))
        for names in (("pan", "name", "paid_on", "amount", "code", "total", "challan"), ("pan", "paid_on", "amount", "code", "total"), ("pan", "paid_on", "amount", "code"), ("name", "paid_on", "amount", "code")):
            there = defaultdict(list)
            for pk, v in filed:
                there[tuple(v[k] for k in names)].append(pk)
            left = []
            for x, v in lines:
                same = there.get(tuple(v[k] for k in names))
                if same:
                    pk = same.pop(0)
                    x.cells["no"] = str(self.moved[pk])
                    filed = [f for f in filed if f[0] != pk]
                else:
                    left.append((x, v))
            lines = left

    def _plain(self, col, text) -> str:
        try:
            return self.words.clean(col, text)
        except BusinessRuleError:
            return ""

    def _take_away(self):
        """Payments that are here and not in the file. Challans stay: one can be there without a payment."""
        rows = list(self.ret.deductions.exclude(pk__in=self.rows_kept).select_related("deductee"))
        if rows:
            self.gone = [f"{r.deductee.name}, {r.paid_on:%d-%m-%Y}" for r in rows]
            deductions.delete(self.ret, [r.pk for r in rows])

    def _rows(self):
        super()._rows()
        for line in self.lines:
            if line.kind == ROW:
                if line.errors:
                    self.failed.append(f"{line.cells.get('name')}, {fields.date(line.cells.get('paid_on')):%d-%m-%Y}: {' '.join(line.errors.values())}" if "paid_on" not in line.errors else f"{line.cells.get('name')}: {' '.join(line.errors.values())}")
                self.fixed += line.action in ("change", "add")

    def told(self) -> list[str]:
        """What a person should know before the work begins."""
        out = []
        if self.fixed:
            out.append(f"{self.fixed} record{' was' if self.fixed == 1 else 's were'} not here as the department has {'it' if self.fixed == 1 else 'them'}. The correction starts from what the department has.")
        if self.gone:
            out.append(f"Not in the file of the department, so taken out here: {_names(self.gone)}.")
        out += [f"Not taken from the file: {x}" for x in self.failed[:SHOWN]]
        if len(self.failed) > SHOWN:
            out.append(f"And {len(self.failed) - SHOWN} more that could not be taken from the file. They stay at the department as they are.")
        return out


# ---------------------------------------------------------------- filed again after a rejection

def hand_on(ret: TdsReturn, new: TdsReturn, moved: dict[int, int]):
    """A rejected correction starts anew from the same consolidated file: the department has not moved. A row that was taken out stays taken out."""
    b = ret.base
    row = lambda k: str(moved.get(int(k), k))
    TdsBase.objects.create(ret=new, file=b.file, records=b.records, links={**b.links, "rows": {row(k): v for k, v in b.links["rows"].items()}}, echo={**b.echo, DD: {row(k): v for k, v in b.echo[DD].items()}},
                           was={**b.was, "rows": {row(k): v for k, v in b.was["rows"].items()}})


# ---------------------------------------------------------------- and back

@transaction.atomic
def discard(ret: TdsReturn) -> tuple[TdsReturn, list[str]]:
    """The correction is not wanted after all. The filed return counts again, with its challans and its deductor as they were."""
    if ret.kind != CORRECTION or ret.locked:
        raise locked_error() if ret.locked else BusinessRuleError("This is not a correction.", status_code=409)
    deductions.open_for_change(ret)
    prev, base = TdsReturn.objects.filter(tan=ret.tan, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter, number=ret.number - 1).get(), ret.base
    now = compare.of(ret)
    if any(x["kind"] == "salary" for x in now.items):
        raise BusinessRuleError("Salaries were changed in this correction. Put them back first: the figures of an employee are a computation of their own.", code="salaries", status_code=409)
    said = []
    for key, was in base.was["challans"].items():
        c = TdsChallan.objects.filter(pk=int(key)).first()
        if c and (text := _challan_back(c, was, ret)):
            said.append(text)
    _deductor_back(ret)
    fresh = [r.challan_id for r in ret.deductions.exclude(challan=None) if str(r.challan_id) not in base.was["challans"]]
    ret.files.update(ret=prev)
    base.delete()
    ret.delete()
    prev.superseded = False
    prev.save()
    if prev.status != REJECTED:
        service.lock_salaries(prev, True)
    if fresh:
        said.append("Challans that were added during the correction stay in the list of challans.")
    said.append("A PAN that was corrected with a payee stays corrected there.")
    return prev, said


def _challan_back(c: TdsChallan, was: dict, ret: TdsReturn) -> str:
    """As it was at the start. A challan is shared: where another filed return uses it, it was not changed."""
    now = {**records.dump(c), "codes": [[x.code, records.plain(x.tax)] for x in c.codes.all()], "here": _here(c, ret)}
    if all(now.get(k) == v for k, v in was.items()):
        return ""
    if challans.frozen(c):
        return f"The challan of {c.date:%d-%m-%Y}, no. {c.serial_no}, is in another filed return and stays as it is."
    records.put_back(c, was).save()
    want = {code: Decimal(tax) for code, tax in was["codes"]}
    for x in list(c.codes.all()):
        if x.code not in want:
            x.delete()
            continue
        tax = want.pop(x.code)
        if x.tax != tax:
            x.tax = tax
            x.save()
    for code, tax in want.items():
        TdsChallanCode.objects.create(challan=c, code=code, tax=tax)
    mine = TdsChallanAllocation.objects.filter(challan=c, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter).first()
    if was["here"] is None:
        if mine:
            mine.delete()
    else:
        mine = mine or TdsChallanAllocation(challan=c, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter)
        mine.interest, mine.others = (Decimal(x) for x in was["here"])
        mine.save()
    return ""


def _deductor_back(ret: TdsReturn):
    was, tan, row = ret.base.was["deductor"], ret.tan, deductor.profile(ret.tan, ret.fy)
    if tan.deductor_type != was["type"]:
        tan.deductor_type = was["type"]
        tan.save()
    if row.data != was["data"]:
        row.data = was["data"]
        row.save()


@transaction.atomic
def take_back(ret: TdsReturn, kind: str, key: str) -> TdsReturn:
    """One difference is undone: the record is again what the department has."""
    deductions.open_for_change(ret)
    base = ret.base
    if kind == "deductor":
        _deductor_back(ret)
    elif kind == "challan" and key in base.was["challans"]:
        c = TdsChallan.objects.filter(pk=int(key), tan=ret.tan).first()
        if c is None:
            raise BusinessRuleError("This challan was removed. Enter it again.", status_code=409)
        if said := _challan_back(c, base.was["challans"][key], ret):
            raise BusinessRuleError(said, status_code=409)
    elif kind == "payment" and key in base.was["rows"]:
        _row_back(ret, base, key)
    else:
        raise BusinessRuleError("This one is put right where it stands." if kind in ("payment", "challan", "salary") else "There is no such change.", status_code=409)
    return ret


def _row_back(ret: TdsReturn, base: TdsBase, key: str):
    was, row = base.was["rows"][key], ret.deductions.filter(pk=int(key)).first()
    if was["challan_id"] and not TdsChallan.objects.filter(pk=was["challan_id"]).exists():
        raise BusinessRuleError("The challan of this payment was removed. Enter it again first.", status_code=409)
    if row is not None:
        records.put_back(row, {**was, "ret_id": ret.pk}).save()
        return
    row = records.put_back(TdsDeduction(), {**was, "ret_id": ret.pk})
    row.save()
    for held in (base.links["rows"], base.echo[DD], base.was["rows"]):
        if key in held:
            held[str(row.pk)] = held.pop(key)
    base.save()
