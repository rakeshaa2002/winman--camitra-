"""
One list of everything that is wrong or odd in a return, each with the place where it is put right.

An error keeps the return file from being made. A warning does not, but somebody has to say why it stays; their name and reason go with the
return, and the reviewer sees them. A note only informs. The list is worked out anew each time: nothing has to be refreshed.
"""
from __future__ import annotations

import hashlib
from decimal import Decimal

from django.db import transaction

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.gst.periods import start_of
from apps.gst.rules import rupees

from . import challans, checks, deductions, deductor, grids, interest, law
from .making import writer
from .models import CORRECTION, NEW_LAW, NIL_RETURN, NON_RESIDENT, OLD_LAW, SALARY, UNCHECKED, TdsAccepted, TdsReturn

ZERO = Decimal(0)
ERROR, WARNING, NOTE = "error", "warning", "note"
ORDER = {ERROR: 0, WARNING: 1, NOTE: 2}
SCREENS = ("deductor", "payees", "challans", "deductions", "salary", "check")
FIELD_WORDS = {"kind": "What it is", "country": "Country", "pan": "PAN", "name": "Name", "serial_no": "Serial no.", "bsr": "BSR code", "minor_head": "Type of payment", "tax": "Tax", "surcharge": "Surcharge", "cess": "Cess",
               "fee": "Fee", "other": "Other", "date": "Date", "balance": "Balance", "check": "Check with the bank", "challan": "Challan", "remittance": "Nature of remittance", "s17_1": "Salary", "left": "Still to deduct",
               "paid_on": "Date paid", "deducted_on": "Date deducted", "amount": "Amount", "rate": "Rate %", "reason": "Reason", "certificate_no": "Certificate no.", "uin": "UIN", "pans": "PANs", "challans": "Challans",
               "interest": "Interest and late fee", "total": "Total"}


class _List:
    def __init__(self, purpose: str):
        self.rows: list[dict] = []
        self.purpose = purpose

    def say(self, level: str, code: str, screen: str, text: str, row=None, field: str = "", where: str = "", column: str = ""):
        """row: of the table on that screen. where: how a person finds it. column: what the field is called, if FIELD_WORDS does not know."""
        mark = hashlib.sha1(text.encode()).hexdigest()[:10]
        text, where, column = (law.told(self.purpose, x) for x in (text, where, column))
        self.rows.append({"level": level, "code": code, "screen": screen, "row": row, "field": field, "where": where, "text": text, "key": f"{screen}|{code}|{row or ''}|{field}|{mark}"[:120], "accepted": None, "column": column})


def of(ret: TdsReturn, made: writer.Made | None = None) -> dict:
    """made: the return file, if it was put together already."""
    out = _List(ret.purpose)
    if ret.kind == NIL_RETURN:
        out.say(NOTE, "nil", "deductions", f"Declared nil: {ret.nil_reason}. No return is filed for this quarter.")
        return {"findings": out.rows, "count": {"errors": 0, "warnings": 0, "accepted": 0, "notes": 1}, "ready": True}
    rows, held = deductions.of_return(ret), list(challans.of_return(ret))
    checked = checks.report(ret, rows)
    if ret.kind == CORRECTION:
        _correction(ret, rows, held, checked, made, out)
    else:
        _deductor(ret, out)
        _payees(ret, rows, checked["pans"], out)
        _challans(ret, held, checked["challans"], out)
        _deductions(ret, rows, checked, out)
        if ret.purpose == SALARY and ret.quarter == 4:
            _salary(ret, checked["employees"], out)
        _late(ret, rows, out)
        if rows or (ret.purpose == SALARY and ret.quarter == 4 and checked["employees"]):
            _file(ret, rows, held, made, out)
    accepted = {a.key: a for a in ret.accepted.select_related("created_by")}
    for x in out.rows:
        a = accepted.get(x["key"]) if x["level"] == WARNING else None
        if a:
            x["accepted"] = {"id": a.pk, "reason": a.reason, "by": str(a.created_by or ""), "at": a.created_at}
    words = FIELD_WORDS | {"code": law.of_year(ret.fy).words["code"]}
    for x in out.rows:
        x["column"] = x["column"] or words.get(x["field"], "")
    found = sorted(out.rows, key=lambda x: (ORDER[x["level"]], x["accepted"] is not None))  # stable: within a level by screen and row
    count = {"errors": sum(1 for x in found if x["level"] == ERROR), "warnings": sum(1 for x in found if x["level"] == WARNING and not x["accepted"]), "accepted": sum(1 for x in found if x["accepted"]),
             "notes": sum(1 for x in found if x["level"] == NOTE)}
    return {"findings": found, "count": count, "ready": not count["errors"] and not count["warnings"]}


def _correction(ret: TdsReturn, rows, held, checked: dict, made: writer.Made | None, out: _List):
    """The department took the return once. Only what is sent now is looked at."""
    from .correct import base
    if why := writer.why_not(ret):
        out.say(ERROR, "format", "deductions", why)
        return
    made = made or writer.write(ret, rows=rows, held=held)
    sent = made.changes.touched
    limit = base.time_limit(ret, clock.today())
    if limit["over"]:
        out.say(ERROR if limit["sure"] else WARNING, "too_late", "deductions", limit["text"])
    if sent["deductor"]:
        _deductor(ret, out, whole=False)
    of = lambda name, ids: [x for x in checked[name] if x["id"] in ids]
    mine = [r for r in rows if r.pk in sent["deductions"]]
    _payees(ret, mine, of("pans", sent["payees"] | sent["pans"]), out)
    _challans(ret, [c for c in held if c.pk in sent["challans"]], of("challans", sent["challans"]), out)
    _deductions(ret, mine, {**checked, "deductions": of("deductions", sent["deductions"])}, out, whole=False)
    if sent["salary"]:
        _salary(ret, of("employees", sent["salary"]), out, sent["salary"])
    late = _List(ret.purpose)
    _late(ret, rows, late)
    for x in late.rows:
        out.say(NOTE, x["code"], x["screen"], x["text"], x["row"], x["field"], x["where"], x["column"])
    _file(ret, rows, held, made, out)


def _deductor(ret: TdsReturn, out: _List, whole: bool = True):
    held = deductor.profile(ret.tan, ret.fy)
    for key, label in deductor.missing(ret.tan, ret.fy, held.data):
        out.say(ERROR, "missing", "deductor", f"{label} is missing.", field=key, column=label)
    if not whole:
        return
    for b in deductor.since_last(ret.law):
        if b.needed and not ret.answers.get(b.key):
            out.say(ERROR, "missing", "deductor", f"Answer this: {b.label}", field=b.key, column=b.label)


def _payees(ret: TdsReturn, rows, pans: list[dict], out: _List):
    who = {r.deductee_id: r.deductee for r in rows}
    for p in who.values():
        if not p.kind and ret.purpose != SALARY:
            out.say(ERROR, "missing", "payees", "Say what the payee is: a company, an individual and so on. The rate and the return file depend on it.", p.id, "kind", p.name)
        if ret.purpose == NON_RESIDENT and not p.country:
            out.say(ERROR, "missing", "payees", "Country is missing.", p.id, "country", p.name)
    unchecked = [x for x in pans if x["state"] == UNCHECKED]
    if unchecked:
        out.say(WARNING, "pan_unchecked", "check", f"{len(unchecked)} PAN{' is' if len(unchecked) == 1 else 's are'} not checked: {_names(unchecked)}.", field="pans")
    for x in pans:
        if x["state"] == UNCHECKED:
            continue
        given = x["state"] in (checks.INVALID, checks.INOPERATIVE, checks.NAME_DIFFERS)
        out.say(WARNING if given else NOTE, "pan", "payees", f"{x['said']}. {x['note']}", x["id"], "name" if x["state"] == checks.NAME_DIFFERS else "pan", x["name"])


def _names(rows: list[dict], most: int = 3) -> str:
    said = ", ".join(x["name"] for x in rows[:most])
    return f"{said} and {len(rows) - most} more" if len(rows) > most else said


def _challans(ret: TdsReturn, held, table: list[dict], out: _List):
    words, warn = law.of_year(ret.fy).words, law.need("balance_warn", start_of(ret.fy), ret.firm_id)
    for c, line in zip(held, table, strict=True):
        where = f"Challan {line['no']}"
        if (c.purpose, c.fy, c.quarter) == (ret.purpose, ret.fy, ret.quarter):
            for f, label in (("serial_no", "DDO serial number" if c.book_entry else "Serial number"), ("bsr", f"Receipt number of Form {words['book_form']}" if c.book_entry else "BSR code"), ("minor_head", "Type of payment")):
                if not getattr(c, f) and c.total and not (f == "minor_head" and c.book_entry):
                    out.say(ERROR, "missing", "challans", f"{label} is missing.", c.id, f, where)
            if not (c.section or c.codes.all()):
                out.say(ERROR, "missing", "challans", f"{words['code']} is missing.", c.id, "code", where)
            if any(getattr(c, f) % 1 for f, _ in challans.AMOUNTS):
                out.say(ERROR, "paise", "challans", "A challan is in whole rupees; the return file takes no paise here.", c.id, "tax", where)
        if c.date > clock.today():
            out.say(WARNING, "future", "challans", "The date of the challan is in the future.", c.id, "date", where)
        if line["short"] > 0:
            out.say(WARNING, "over_used", "challans", f"The deductions of this challan come to {rupees(line['used'])}, and {rupees(line['deposited'])} was deposited: {rupees(line['short'])} too little.", c.id, "balance", where)
        elif -line["short"] > warn:
            out.say(NOTE, "unused", "challans", f"{rupees(-line['short'])} of this challan is not used.", c.id, "balance", where)
        if c.check_state == "PARTLY":
            out.say(WARNING, "bank", "challans", "The bank has something else: " + ", ".join(bank_says(k, v) for k, v in c.check_differs.items()) + ".", c.id, next(iter(c.check_differs), "check"), where)
        elif c.check_state == "NOT_FOUND":
            out.say(WARNING, "bank", "challans", "The bank has no such challan.", c.id, "check", where)
    unchecked = [x["no"] for x in table if x["check_state"] == UNCHECKED]
    if unchecked:
        out.say(WARNING, "bank_unchecked", "check", f"Not checked with the bank: challan {', '.join(str(n) for n in unchecked[:8])}{' and more' if len(unchecked) > 8 else ''}.", field="challans")


BANK_WORDS = {"bsr": "BSR code", "serial_no": "serial number", "date": "date", "total": "total", "tax": "tax", "surcharge": "surcharge", "cess": "cess", "interest": "interest", "fee": "fee", "other": "other", "code": "section or code",
              "minor_head": "type of payment"}


def bank_says(field: str, value) -> str:
    text = str(value)
    if field == "date" and len(text) == 10 and text[4] == "-":
        text = f"{text[8:]}-{text[5:7]}-{text[:4]}"
    return f"{BANK_WORDS.get(field, field)} {text}"


def _deductions(ret: TdsReturn, rows, checked: dict, out: _List, whole: bool = True):
    if whole and not rows and not (ret.purpose == SALARY and ret.quarter == 4 and checked["employees"]):
        out.say(ERROR, "empty", "deductions", "There is nothing in this return. If no tax was deducted in the quarter, a declaration takes its place, not a return: see Return file.")
    spent = challans.used({r.challan_id for r in rows if r.challan_id})
    codes = {c.pk: {c.section} - {""} if ret.law == OLD_LAW else {x.code for x in c.codes.all()} for c in challans.of_return(ret)}
    over = {x["id"] for x in checked["challans"] if x["short"] > 0}
    for r in rows:
        where = f"{r.deductee.name}, {r.paid_on:%d-%m-%Y}"
        for x in deductions.remarks(ret, r, spent, codes):
            if x["field"] == "challan" and r.challan_id in over:
                continue  # said once, at the challan
            out.say(x["level"], f"row_{x['field']}", "deductions", x["text"], r.id, x["field"], where)
        if r.total and not r.challan_id:
            out.say(ERROR, "no_challan", "deductions", f"{rupees(r.total)} of tax has no challan yet.", r.id, "challan", where)
        if ret.purpose == NON_RESIDENT and not (r.extra or {}).get("remittance"):
            out.say(ERROR, "missing", "deductions", "Nature of remittance is missing.", r.id, "remittance", where)
    ignored = law.need("shortfall_ignored", start_of(ret.fy), ret.firm_id)
    for x in checked["deductions"]:
        if x["short"] > ignored:
            out.say(WARNING, "short", "deductions", f"{rupees(x['tax'])} was deducted, and {rupees(x['tax_due'])} is due: {rupees(x['short'])} too little. {x['why']}." + (f" {x['note']}" if x["note"] else ""), x["id"], "tax", x["name"])


def _salary(ret: TdsReturn, people: list[dict], out: _List, only: set | None = None):
    table = grids.salary_table(ret)
    if table["not_loaded"]:
        out.say(ERROR, "not_loaded", "salary", table["not_loaded"])
        return
    for x in people:
        if not x["salary"]:
            out.say(ERROR, "no_salary", "salary", "Tax was deducted, but the salary of the year is not entered.", x["id"], "s17_1", x["name"])
    for row in table["block"]["rows"]:
        if row["facts"]["salary"] and (only is None or row["row_id"] in only):
            for n in row["remarks"]:
                out.say(n["level"], "salary", "salary", n["text"], row["row_id"], "left" if "deducted" in n["text"] else "pan", row["values"]["name"])


def _late(ret: TdsReturn, rows, out: _List):
    due, words = interest.report(ret, rows), law.of_year(ret.fy).words
    left = due["total"]["left"]
    if left:
        out.say(WARNING, "interest", "check", f"Interest of {rupees(left)} is not paid ({words['late_interest']}): {rupees(due['total']['asked'])} is due, and {rupees(due['total']['paid'])} is paid for this quarter.", field="interest")
    if due["note"]:
        out.say(NOTE, "interest_day", "check", due["note"], field="interest")
    fee = interest.late_fee(ret)
    if fee["left"]:
        out.say(WARNING, "late_fee", "check", f"The return is {fee['days']} day{'' if fee['days'] == 1 else 's'} late. The fee of {rupees(fee['fee'])} ({words['late_fee']}) has to be paid before it is filed; {rupees(fee['left'])} is still to pay.", field="interest")
    if ret.law == NEW_LAW and due["total"]["too_much"] > 0:
        out.say(NOTE, "interest_over", "check", f"{rupees(due['total']['too_much'])} more interest is allocated to this quarter than is due.", field="interest")


def _file(ret: TdsReturn, rows, held, made: writer.Made | None, out: _List):
    """What the official format would refuse, and what the checking utility said about this very file. What is said already is not said again."""
    if made is None:
        if writer.why_not(ret):
            return
        made = writer.write(ret, rows=rows, held=held)
    said = {(x["screen"], x["row"], x["field"]) for x in out.rows if x["level"] == ERROR}
    for p in made.problems:
        if p["screen"] != "file" and (p["screen"], p["row"], p["field"]) not in said:  # "file": the questions of the window itself
            out.say(ERROR, "format", p["screen"], p["text"], p["row"], p["field"], p["where"], p["column"])
    last = ret.makes.first()
    if last and last.errors and last.fingerprint == made.fingerprint:
        for e in last.errors:
            out.say(ERROR, "fvu", e["screen"], f"The official checking utility: {e['field'] + ': ' if e['field'] else ''}{e['text']}{' (' + e['code'] + ')' if e['code'] else ''}", e["row"], where=e["where"])


@transaction.atomic
def accept(ret: TdsReturn, keys: list[str], reason: str, user) -> dict:
    """Lets warnings stand. The reason and the name stay with the return."""
    if ret.locked:
        raise BusinessRuleError("This return is filed.", code="locked", status_code=409)
    reason = " ".join(str(reason or "").split())
    if not reason:
        raise BusinessRuleError("Write why this may stay as it is.")
    there = {x["key"]: x for x in of(ret)["findings"] if x["level"] == WARNING and not x["accepted"]}
    if not keys or not set(keys) <= set(there):
        raise BusinessRuleError("This warning has changed or is gone. Look at the list again.", code="changed", status_code=409)
    for key in keys:
        x = there[key]
        TdsAccepted.objects.create(ret=ret, key=key, message=f"{x['where'] + ': ' if x['where'] else ''}{x['text']}"[:500], reason=reason[:300], created_by=user)
    return of(ret)


@transaction.atomic
def take_back(ret: TdsReturn, pk: int) -> dict:
    if ret.locked:
        raise BusinessRuleError("This return is filed.", code="locked", status_code=409)
    row = ret.accepted.filter(pk=pk).first()
    if row is None:
        raise BusinessRuleError("There is no such reason.", status_code=404)
    row.delete()
    return of(ret)
