"""
The draft: the return on paper in the order of the official form, to look through before it is filed. It is marked as a draft until then.

The deductor, the responsible person, the challans, then an annexure for each challan with its payees and their totals; for the salaries of
the year one more with a line for each employee. The client says yes to one draft: when the return changes afterwards, the yes is for
something else, and it has to be asked for again. CA Mitra sends nothing by itself.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from django.db import transaction

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.gst.paper import AMOUNT, COUNT, DATE, NUMBER, TEXT, Paper, Table
from apps.gst.rules import rupees

from . import challans, deductions, deductor, fields, law, returns, salary
from .models import COMPANY, NON_RESIDENT, SALARY, TCS, TdsApproval, TdsFile, TdsReturn
from .rights import masked

ZERO = Decimal(0)
KEPT_AS = "docx"
MARK = "DRAFT. This return is not filed."
YES_NO = {"Y": "Yes", "N": "No"}
REGIMES = {"new": "New", "old": "Old"}


def paper(ret: TdsReturn, full: bool = False, asked: bool = True) -> Paper:
    """full: with the whole PANs and the TAN. Who asks for that is looked at and written down by the view. asked: with what is answered only when the file is made."""
    form, words, tan, period = law.form_of_year(ret.purpose, ret.fy), law.of_year(ret.fy).words, ret.tan, returns.period_of(ret.fy, ret.quarter)
    number = (lambda x: x) if full else masked
    data = deductor.profile(tan, ret.fy).data
    title = f"{'Draft' if not ret.locked else 'Return'}: Form {form.number}{f', correction {ret.number}' if ret.number else ''}, Q{ret.quarter} {ret.fy}"
    sub = [f"{form.title}. Quarter {period.label}, {words['year']} {ret.fy}.", f"{tan.client.name}{', ' + tan.branch if tan.branch else ''}"]
    rows, held = deductions.of_return(ret), list(challans.of_return(ret))
    tables = [_first(ret, number(tan.tan), number(data.get("pan") or "") or ("Not required" if data.get("pan_not_required") else ""), words, asked), *_people(ret, data, number), _challans(ret, held, words)]
    under: dict = {}
    for r in rows:
        under.setdefault(r.challan_id, []).append(r)
    tables += [_annexure(ret, n, c, under.get(c.pk, []), number, words) for n, c in enumerate(held, 1)]
    if under.get(None):
        tables.append(_annexure(ret, len(held) + 1, None, under[None], number, words))
    if ret.purpose == SALARY and ret.quarter == 4:
        tables.append(_salaries(ret, number))
    notes = [f"Verification: I, {data.get('p_name') or '____________'}, certify that all the particulars given above are correct and complete.", f"Place: ____________     Date: ____________     Signature: ____________     {data.get('p_designation') or 'Designation: ____________'}",
             "A copy for reading. It is not a file for the portal, and not a form that the department has issued."]
    if not full:
        notes.append("PANs and the TAN are shown in part.")
    return Paper(title, sub, tables, notes, flag="" if ret.locked else MARK, apart=True, mark="" if ret.locked else "DRAFT")


def _first(ret: TdsReturn, tan: str, pan: str, words: dict, asked: bool) -> Table:
    form = law.form_of_year(ret.purpose, ret.fy).number
    t = Table("1. The return", [("Particulars", TEXT), ("", TEXT)])
    t.add("TAN", tan)
    t.add("PAN", pan)
    t.add(words["year"], ret.fy)
    t.add("Type of deductor" if ret.purpose != TCS else "Type of collector", law.code_name("DEDUCTOR", ret.law, ret.tan.deductor_type))
    if ret.number:
        original = next((r for r in ret.tan.returns.filter(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter, number=0)), None)
        t.add("Has a return been filed earlier for this quarter?", "Yes")
        t.add("Token number of the original return", original.token_no if original else "")
    else:
        t.add("Has a return been filed earlier for this quarter?", "No")
        if not asked:
            return t
        t.add(f"Has Form {form} been filed for an earlier quarter?", YES_NO.get(ret.answers.get("earlier_filed", ""), "Not answered yet"))
        if ret.answers.get("earlier_token"):
            t.add("Token number of that return", ret.answers["earlier_token"])
    return t


def _people(ret: TdsReturn, data: dict, number) -> list[Table]:
    out = []
    for title, part in zip((f"2. The {'collector' if ret.purpose == TCS else 'deductor'}", "3. The person responsible"), deductor.boxes(ret.law, ret.tan.deductor_type), strict=True):
        t = Table(title, [("Particulars", TEXT), ("", TEXT)])
        for b in part:
            value = data.get(b.key, "")
            if value in ("", None, False) or (b.kind == "pan" and title.startswith("2")) or b.kind == "yes":
                continue
            value = number(value) if b.kind == "pan" else law.code_name(b.list, ret.law, value) if b.list else dict(b.options).get(value, value) if b.options else value
            t.add(b.label, str(value))
        out.append(t)
    for t, b in zip(out, deductor.since_last(ret.law), strict=False):  # the 2025 Act does not ask this
        t.add(b.label, YES_NO.get(ret.answers.get(b.key, ""), ""))
    return out


def _challans(ret: TdsReturn, held: list, words: dict) -> Table:
    apart = ret.purpose in deductions.WITH_SURCHARGE[ret.law]
    t = Table("4. Tax paid to the credit of the Central Government", [("No.", COUNT), (words["code"], TEXT), ("Tax", AMOUNT), *([("Surcharge", AMOUNT), ("Cess", AMOUNT)] if apart else []), ("Interest", AMOUNT), ("Fee", AMOUNT), ("Other", AMOUNT), ("Total", AMOUNT),
                                                                      ("Paid by", TEXT), ("BSR code or receipt no.", TEXT), ("Serial no.", TEXT), ("Date", DATE), ("Type of payment", TEXT)])
    for n, c in enumerate(held, 1):
        t.add(n, _codes(ret, c), c.tax, *((c.surcharge, c.cess) if apart else ()), c.interest, c.fee, c.other, c.total, "Book entry" if c.book_entry else "Challan", c.bsr, c.serial_no, c.date, c.minor_head)
    if len(t.rows) > 1:
        t.total()
        t.rows[-1][0], t.rows[-1][1] = "", "Total"
    if not held:
        t.note = "No challan is entered."
    return t


def _codes(ret: TdsReturn, c) -> str:
    codes = [c.section] if c.section else [x.code for x in c.codes.all()]
    return ", ".join(law.label_of(ret.firm_id, x, returns.start_of(ret.fy), ret.purpose) for x in codes)


def _annexure(ret: TdsReturn, n: int, c, rows: list, number, words: dict) -> Table:
    apart = ret.purpose in deductions.WITH_SURCHARGE[ret.law]
    who = "buyer" if ret.purpose == TCS else "employee" if ret.purpose == SALARY else "payee"
    columns = [("No.", COUNT), ("PAN", TEXT), (f"Name of the {who}", TEXT), *([("Company", TEXT)] if ret.purpose != SALARY else []), (words["code"], TEXT), ("Paid or credited", DATE), ("Amount", AMOUNT), ("Tax", AMOUNT), *([("Surcharge", AMOUNT), ("Cess", AMOUNT)] if apart else []),
               ("Total tax", AMOUNT), ("Deducted" if ret.purpose != TCS else "Collected", DATE), ("Rate %", NUMBER), ("Reason", TEXT), ("Certificate or UIN", TEXT)]
    if ret.purpose == NON_RESIDENT:
        columns += [("Country", TEXT), ("Nature of remittance", TEXT), ("15CA acknowledgement", TEXT)]
    title = f"5.{n} Annexure for challan {n}: " + (f"{c.date:%d-%m-%Y}, BSR code {c.bsr or '____'}, serial no. {c.serial_no or '____'}, {_codes(ret, c)}" if c else "payments without a challan")
    t = Table(title, columns)
    names: dict[str, str] = {}
    for i, r in enumerate(rows, 1):
        x = r.extra or {}
        label = names.setdefault(r.code, law.label_of(ret.firm_id, r.code, returns.start_of(ret.fy), ret.purpose))
        t.add(i, number(r.deductee.pan) or r.deductee.get_pan_state_display(), r.deductee.name, *(["Yes" if r.deductee.kind == COMPANY else "No"] if ret.purpose != SALARY else []), label, r.paid_on, r.amount, r.tax, *((r.surcharge, r.cess) if apart else ()), r.total,
              r.deducted_on, r.rate, r.reason, r.certificate_no or r.uin,
              *((law.code_name("COUNTRY", ret.law, x.get("country") or r.deductee.country), law.code_name("REMITTANCE", ret.law, x.get("remittance", "")), x.get("ack_15ca", "")) if ret.purpose == NON_RESIDENT else ()))
    if len(t.rows) > 1:
        t.total()
        t.rows[-1][0], t.rows[-1][2] = "", "Total"
    if c:
        left = c.tax_paid - sum((r.total for r in rows), ZERO)
        t.note = f"Tax of this challan {rupees(c.tax_paid)}, under it here {rupees(c.tax_paid - left)}." + (f" {rupees(left)} is used in another return or not at all." if left else "")
    return t


def _salaries(ret: TdsReturn, number) -> Table:
    t = Table("6. Salaries of the year", [("No.", COUNT), ("PAN", TEXT), ("Name of the employee", TEXT), ("From", DATE), ("To", DATE), ("Regime", TEXT), ("Gross salary", AMOUNT), ("Exempt, section 10", AMOUNT), ("Section 16", AMOUNT), ("Other income", AMOUNT), ("Chapter VI-A", AMOUNT),
                                          ("Total income", AMOUNT), ("Tax of the year", AMOUNT), ("Tax deducted", AMOUNT), ("Still to deduct", AMOUNT)])
    held, paid = salary.records(ret), salary.deducted(ret.tan, ret.fy)
    n = 0
    for who in salary.of_return(ret):
        s = held.get(who.pk)
        if s is None or not s.figures.get("by"):
            continue
        n, regime, here = n + 1, s.computation.filing_regime, sum(paid.get(who.pk, {}).values(), ZERO)
        f = s.figures["by"][regime]
        m = lambda *keys: sum((Decimal(str(f.get(k) or 0)) for k in keys), ZERO)
        exempt = sum((Decimal(str(x["amount"])) for x in f.get("exempt_lines") or []), ZERO)
        t.add(n, number(who.pan) or who.get_pan_state_display(), who.name, who.employed_from, who.employed_to, REGIMES[regime], m("s17_1", "s17_2", "s17_3", "other_salary"), exempt, m("std", "entertainment", "ptax"), m("house_property", "other_sources"), m("via_total"),
              m("total_income"), m("net_tax"), here + s.other_tds + s.source_tds, salary.shortfall(s, here))
    if len(t.rows) > 1:
        t.total()
        t.rows[-1][0], t.rows[-1][2] = "", "Total"
    return t


# ---------------------------------------------------------------- the client's yes

def mark(ret: TdsReturn) -> str:
    """Of everything on the draft that the client can say yes to. Another one: something has changed since. The token number of an earlier
    return is a matter of the office: it is often answered after the client's yes, and takes nothing from it."""
    p = paper(ret, full=True, asked=False)
    said = [p.title, *p.sub, *[[t.title, t.rows] for t in p.tables]]
    return hashlib.sha256(json.dumps(said, default=str).encode()).hexdigest()


def approvals(ret: TdsReturn) -> dict:
    rows = list(ret.approvals.select_related("draft", "evidence", "created_by"))
    now = mark(ret) if rows else ""
    return {"rows": [as_json(a, now) for a in rows], "ways": [{"value": k, "label": v} for k, v in TdsApproval.WAYS], "approved": any(a.answer == TdsApproval.YES and a.fingerprint == now for a in rows)}


def as_json(a: TdsApproval, now: str) -> dict:
    return {"id": a.pk, "sent_on": a.sent_on, "sent_to": a.sent_to, "way": a.get_way_display(), "answer": a.answer, "answer_label": a.get_answer_display(), "answered_on": a.answered_on, "answered_by": a.answered_by, "note": a.note, "by": str(a.created_by or ""),
            "current": a.fingerprint == now, "draft": {"id": a.draft_id, "name": a.draft.name}, "evidence": {"id": a.evidence_id, "name": a.evidence.name} if a.evidence_id else None}


@transaction.atomic
def sent(ret: TdsReturn, draft: TdsFile, data: dict, user) -> TdsApproval:
    """The user has sent this draft to the client. The draft that is kept is the one that was sent."""
    way = str(data.get("way") or "")
    if way not in dict(TdsApproval.WAYS):
        raise BusinessRuleError("Say how the draft was sent.")
    to = fields.text(data.get("sent_to"), 200, "Sent to")
    if not to:
        raise BusinessRuleError("Say to whom the draft was sent.")
    day = fields.date(data.get("sent_on"), "Sent on") or clock.today()
    if day > clock.today():
        raise BusinessRuleError("Sent on: this day is in the future.")
    return TdsApproval.objects.create(ret=ret, draft=draft, fingerprint=mark(ret), sent_on=day, sent_to=to, way=way, created_by=user)


@transaction.atomic
def answered(a: TdsApproval, data: dict, evidence: TdsFile | None) -> TdsApproval:
    if a.answer:
        raise BusinessRuleError("The answer to this draft is recorded already.", code="twice", status_code=409)
    said = str(data.get("answer") or "")
    if said not in (TdsApproval.YES, TdsApproval.CHANGES):
        raise BusinessRuleError("Say what the client answered.")
    who, note = fields.text(data.get("answered_by"), 120, "Answered by"), fields.text(data.get("note"), 500, "Note")
    if not who:
        raise BusinessRuleError("Say who answered.")
    if said == TdsApproval.CHANGES and not note:
        raise BusinessRuleError("Write what the client wants to have changed.")
    day = fields.date(data.get("answered_on"), "Answered on") or clock.today()
    if not a.sent_on <= day <= clock.today():
        raise BusinessRuleError("Answered on: this day is before the draft was sent, or in the future.")
    a.answer, a.answered_by, a.note, a.answered_on, a.evidence = said, who, note, day, evidence
    a.save()
    return a
