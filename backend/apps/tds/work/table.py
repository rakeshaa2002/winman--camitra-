"""
The turned table: field names down the side, one record in each column. Deductees, challans, deductions and salary use this one table.

  columns(ret, screen, challan)      what stands in every cell, as text
  put(ret, screen, challan, column, key, text)      one change; it answers with the column it is in now

A column is a record ("12") or, while something it cannot do without is missing, a draft ("d7"). A draft is kept as typed and becomes the
record by itself. All rates, taxes and sums come from the modules that the rest of TDS uses.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.db.models import Q

from apps.core.exceptions import BusinessRuleError
from apps.core.reading import law as held, reading
from apps.gst.periods import start_of
from apps.gst.rules import rupees

from .. import challans, checks, deductions, fields, law, people, rates, returns
from ..models import (NON_RESIDENT, OLD_LAW, PAN_APPLIED, PAN_GIVEN, PAN_INVALID, PAN_MISSING, RESIDENT, SALARY, TCS, Deductee, TdsChallan, TdsChallanAllocation,
                      TdsDeduction, TdsDraft, TdsListItem, TdsReturn, TdsScreenRow)
from . import lists

ZERO, HUNDRED = Decimal(0), Decimal(100)
LEAST = 8  # columns that are always there, empty ones too
STAYS = "This field must be filled. To take the whole column out, use Delete."


@dataclass
class Column:
    id: str
    cells: dict = field(default_factory=dict)   # key -> text
    auto: set = field(default_factory=set)      # filled or worked out by the software
    bad: dict = field(default_factory=dict)     # key -> what is wrong with it
    box: dict = field(default_factory=dict)     # the boxes beside a field name
    facts: set = field(default_factory=set)     # which "shown only when" rows this column asks for
    at: tuple = ()

    def as_json(self) -> dict:
        return {"id": self.id, "cells": {k: v for k, v in self.cells.items() if v != ""}, "auto": sorted(self.auto), "bad": self.bad, "box": self.box}


def day_text(d) -> str:
    return f"{d:%d-%b-%Y}" if d else ""


def money(v) -> str:
    return "" if v in (None, "") else rupees(v)


def some(v) -> str:
    """An amount cell that is empty rather than 0."""
    return rupees(v) if v else ""


# ---------------------------------------------------------------- the rows

def rows_of(screen: str, ret: TdsReturn) -> list[TdsScreenRow]:
    def read():
        return list(TdsScreenRow.objects.order_by("part", "position"))
    old = ret.law == OLD_LAW
    return [r for r in held("tds screen rows", read) if r.screen == screen and r.purpose in ("", ret.purpose) and r.flags.get("y", "old" if old else "new") == ("old" if old else "new")]


def label_of(r: TdsScreenRow, ret: TdsReturn) -> str:
    return r.old_label if ret.law == OLD_LAW and r.old_label else r.label


def shown(rows: list[TdsScreenRow], found: list[Column], ret: TdsReturn) -> list[dict]:
    facts = set().union(*(c.facts for c in found)) if found else set()
    if ret.law == OLD_LAW:
        facts.add("ent")
        if ret.fy <= "2024-25":
            facts.add("nonFiler")
    return [{"key": r.key, "label": label_of(r, ret), "list": r.list_code, "flags": {k: v for k, v in r.flags.items() if k not in ("hide", "y")}} for r in rows if not r.shown_when or r.key in facts]


# ---------------------------------------------------------------- which records

def deductees(ret: TdsReturn) -> list[Deductee]:
    """Those entered in this form, in the order they were entered. The number behind a name is their place here."""
    if (there := getattr(ret, "held_people", None)) is not None:
        return there  # put_together() asks for every row
    found = Deductee.objects.filter(client=ret.tan.client_id).filter(Q(forms__contains=[ret.purpose]) | Q(deductions__ret__purpose=ret.purpose) | (Q(salaries__isnull=False) if ret.purpose == SALARY else Q(pk=None)))
    return list(found.distinct().order_by("created_at", "id"))


def the_challans(ret: TdsReturn) -> list[TdsChallan]:
    return list(challans.of_return(ret).order_by("created_at", "id"))


def numbered(who: list[Deductee]) -> dict[int, str]:
    return {p.pk: f"{p.name}({n})" for n, p in enumerate(who, 1)}


def drafts(ret: TdsReturn, screen: str, challan: TdsChallan | None = None) -> list[TdsDraft]:
    return list(TdsDraft.objects.filter(ret=ret, screen=screen, **({"challan": challan} if screen == "deduction" else {})).order_by("id"))


# ---------------------------------------------------------------- deductees

def _kind_text(p: Deductee, ret: TdsReturn) -> str:
    if ret.purpose == SALARY:
        return lists.text("TD-11", p.employee_type, ret)
    if ret.purpose == NON_RESIDENT:
        return lists.text("TD-13", law.same_number("STATUS", ret.law, p.status_code, ret.purpose), ret)
    if not (p.kind or p.more.get("type")):
        return ""
    return lists.text("TD-12", "COMPANY" if p.kind == "COMPANY" else "OTHER", ret)


PAN_WORDS = {PAN_MISSING: "NOT_AVAILABLE", PAN_APPLIED: "APPLIED", PAN_INVALID: "INVALID"}
RESULTS = {"VALID": "VALID PAN", "INVALID": "INVALID PAN", "INOPERATIVE": "INOPERATIVE PAN", "NAME_DIFFERS": "VALID PAN"}


def pan_text(p: Deductee, ret: TdsReturn) -> str:
    if p.pan and p.pan_state == PAN_GIVEN:
        return p.pan
    return "" if p.more.get("pan_open") else lists.text(lists.NO_PAN, PAN_WORDS.get(p.pan_state, "NOT_AVAILABLE"), ret)


def _deductee(p: Deductee, ret: TdsReturn) -> Column:
    c = Column(str(p.pk), at=(p.created_at, p.pk))
    yes = lambda k: lists.text(lists.YES_NO, p.more.get(k, ""), ret)
    c.cells = {"empId": p.employee_id, "name": p.name, "desig": p.designation, "from": day_text(p.employed_from), "to": day_text(p.employed_to), "pan": pan_text(p, ret), "type": _kind_text(p, ret),
               "panResult": RESULTS.get(p.check_state, ""), "panName": p.check_name, "director": yes("director"), "tin": p.tin, "faddr": p.address, "country": lists.text(lists.COUNTRY, p.country, ret), "email": p.email,
               "contact": p.phone, "optOut": yes("opt_out"), "nonRes": yes("non_res"), "pe": yes("pe"), "nonFiler": "Yes" if p.non_filer else "",
               "code143": lists.text("TD-13", law.same_number("STATUS", ret.law, p.status_code, ret.purpose), ret)}
    c.auto = {"type"} if p.pan and ret.purpose in (RESIDENT, TCS) else set()
    if p.check_state == "NAME_DIFFERS":
        c.bad["panName"] = f"The PAN belongs to {p.check_name}."
    if p.check_state in ("INVALID", "INOPERATIVE"):
        c.bad["panResult"] = p.get_check_state_display()
    if p.more.get("non_res") == "Y":
        c.facts |= {"code143", "pe"}
    return c


def _set_deductee(ret: TdsReturn, p: Deductee | None, given: dict) -> Deductee:
    """given: key of the row -> text. With p None it is a new one, and has at least a name."""
    d, more = {}, dict(p.more if p else {"pan_open": True})
    for k, text in given.items():
        text = str(text or "").strip()
        if k in ("name", "from", "to", "tin", "email"):
            d[{"from": "employed_from", "to": "employed_to"}.get(k, k)] = text
        elif k in ("empId", "faddr", "contact"):
            d[{"empId": "employee_id", "faddr": "address", "contact": "phone"}[k]] = text
        elif k == "desig":
            d["designation"] = lists.pick(lists.DESIGNATION, text, ret)
        elif k == "pan":
            _read_pan(text, ret, d, more)
        elif k == "type":
            _read_kind(text, ret, d, more, p)
        elif k == "code143":
            d["status_code"] = lists.pick("TD-13", text, ret)
        elif k == "country":
            d["country"] = lists.pick(lists.COUNTRY, text, ret)
        elif k == "nonFiler":
            d["non_filer"] = lists.pick(lists.YES_NO, text, ret) == "Y"
        elif k in ("director", "optOut", "nonRes", "pe"):
            more[{"optOut": "opt_out", "nonRes": "non_res"}.get(k, k)] = lists.pick(lists.YES_NO, text, ret)
    if d.get("pan") and ret.purpose == SALARY and not (p and p.employee_type) and "employee_type" not in d:
        d["employee_type"] = "O"  # Others, until somebody says more
    same = Deductee.objects.filter(client=ret.tan.client_id, pan=d["pan"]).exclude(pk=p.pk if p else None).first() if d.get("pan") else None
    if same:
        if same in deductees(ret):
            raise BusinessRuleError(f"{same.name} has this PAN already in this form.", code="same_pan", status_code=409)
        if not people.same_name(d.get("name") or (p.name if p else ""), same.name):
            raise BusinessRuleError(f"{same.name} has this PAN already, in another form. Type the name as it is there, or correct the PAN.", code="same_pan", status_code=409)
        if p:  # known from another form of this deductor: one person, one record
            for r in p.deductions.filter(ret__locked=False):
                r.deductee = same
                r.save()
            people.join(same, p)
        p, more = same, {**same.more, **{k: v for k, v in more.items() if k != "pan_open"}}
        d.pop("pan")
        d.pop("name", None)
    was = _decides(p) if p and p.pk else None
    if "name" in d and not d["name"]:
        raise BusinessRuleError(STAYS, code="needed")
    p = people.save(ret.tan.client, d, p)
    forms = sorted({*p.forms, ret.purpose})
    more = {k: v for k, v in more.items() if v}
    if p.forms != forms or p.more != more:
        p.forms, p.more = forms, more
        p.save()
    if was and was != _decides(p):
        for r in p.deductions.filter(ret__locked=False, ret__superseded=False).order_by("paid_on", "id").select_related("ret__tan"):
            rates.refresh(r.ret.tan, p, r.code, r.paid_on, every=True)
    return p


def _decides(p: Deductee) -> tuple:
    return p.kind, p.senior, p.non_filer, p.has_pan


def _read_pan(text: str, ret: TdsReturn, d: dict, more: dict):
    more.pop("pan_open", None)
    if not text:
        d["pan"], more["pan_open"] = "", True
        return
    said = next((x for x in lists.of(lists.NO_PAN, ret) if x.label.lower() == " ".join(text.split()).lower()), None)
    if said:
        d["pan"], d["pan_state"] = "", next(k for k, v in PAN_WORDS.items() if v == said.code)
    else:
        d["pan"] = fields.pan("".join(text.split()))


def _read_kind(text: str, ret: TdsReturn, d: dict, more: dict, p: Deductee | None):
    if ret.purpose == SALARY:
        d["employee_type"] = lists.pick("TD-11", text, ret)
    elif ret.purpose == NON_RESIDENT:
        d["status_code"] = lists.pick("TD-13", text, ret)
    else:
        code = lists.pick("TD-12", text, ret)
        pan = d.get("pan", p.pan if p else "")
        if pan and code and (code == "COMPANY") != (rates.kind_of(pan) == "COMPANY"):
            raise BusinessRuleError("The fourth letter of the PAN says otherwise.", code="kind")
        more["type"] = code
        if not pan:
            d["kind"] = "COMPANY" if code == "COMPANY" else ""


# ---------------------------------------------------------------- challans

def _challan(c: TdsChallan, ret: TdsReturn) -> Column:
    out = Column(str(c.pk), at=(c.created_at, c.pk))
    codes = [c.section] if c.section else [x.code for x in c.codes.all()]
    mine = next((a for a in c.allocations.all() if (a.purpose, a.fy, a.quarter) == (ret.purpose, ret.fy, ret.quarter)), None)
    section = lists.section_text(ret, codes[0]) if len(codes) == 1 else f"{_first_code(ret, codes)} + {len(codes) - 1} more" if codes else ""
    out.cells = {"date": day_text(c.date), "tax": money(c.tax), "sc": some(c.surcharge), "cess": some(c.cess), "interest": some(c.interest), "fee": some(c.fee), "other": some(c.other), "total": money(c.total),
                 "serial": c.serial_no, "bsr": c.bsr, "section": section, "minor": BOOK if c.book_entry else lists.text(lists.MINOR, c.minor_head, ret), "verify": c.get_check_state_display() if c.check_state != "UNCHECKED" else "",
                 "intAlloc": some(mine.interest) if mine else "", "othAlloc": some(mine.others) if mine else ""}
    out.auto = {"total", "verify", "intAlloc", "othAlloc"} | ({"minor"} if c.minor_head else set())
    out.facts = {"minor"}
    if len(codes) > 1:
        out.box["codes"] = len(codes)
    return out


def _first_code(ret: TdsReturn, codes: list[str]) -> str:
    own = {x.code for x in lists.sections(ret)}
    return next((x for x in codes if x in own), codes[0])


def codes_of(c: TdsChallan) -> list[str]:
    return [c.section] if c.section else [x.code for x in c.codes.all()]


AMOUNTS = {"tax": "tax", "sc": "surcharge", "cess": "cess", "interest": "interest", "fee": "fee", "other": "other"}


BOOK = "Book entry"


def _set_challan(ret: TdsReturn, c: TdsChallan | None, given: dict) -> TdsChallan:
    d = {}
    for k, text in given.items():
        text = str(text or "").strip()
        if k in AMOUNTS:
            d[AMOUNTS[k]] = text
        elif k == "date":
            if not text:
                raise BusinessRuleError(STAYS, code="needed")
            d["date"] = text
        elif k == "serial":
            d["serial_no"] = text
        elif k == "bsr":
            d["bsr"] = text
        elif k == "minor":
            book = not text and returns.government(ret.tan)  # an office of a government pays without a challan: then there is no type of payment
            d["minor_head"], d["book_entry"] = lists.pick(lists.MINOR, text, ret), "1" if book else ""
            d["emptied"] = not text
        elif k == "section":
            code = lists.pick(_section_list(ret), text, ret) if text else ""
            if ret.law == OLD_LAW:
                d["section"] = code
            else:
                d["codes"] = [{"code": code, "tax": None}] if code else []
        elif k == "intAlloc":
            d["interest_here"] = text
        elif k == "othAlloc":
            d["others_here"] = text
    new = c is None
    if new:
        d.setdefault("minor_head", law.usual_head(ret.fy, ret.firm_id))
        if ret.purpose == SALARY and "codes" not in d and "section" not in d and (usual := usual_salary_code(ret)):
            d.update({"section": usual} if ret.law == OLD_LAW else {"codes": [{"code": usual, "tax": None}]})
    if len(d.get("codes") or []) == 1:
        d["codes"][0]["tax"] = d["tax"] if "tax" in d else c.tax if c else 0
    was = (c.interest, c.other) if c else (ZERO, ZERO)
    mine = TdsChallanAllocation.objects.filter(challan=c, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter).first() if c else None
    home = new or (c.purpose, c.fy, c.quarter) == (ret.purpose, ret.fy, ret.quarter)
    # interest and other amounts are for this quarter, unless somebody said less
    for f, key, before, here in (("interest", "interest_here", was[0], mine.interest if mine else ZERO), ("other", "others_here", was[1], mine.others if mine else ZERO)):
        if f in d and key not in d and home and here == before:
            d[key] = d[f] or "0"
    d["for"] = (ret.purpose, ret.fy, ret.quarter)
    if not new and "tax" in d and c.codes.count() > 1 and "codes" not in d and fields.amount(d["tax"], "Tax") != c.tax:
        raise BusinessRuleError("This challan has several codes. Change the tax of each code in the window behind [...] at Section.", code="codes")
    with transaction.atomic():
        lowered = not new and any(f in d and fields.amount(d[f], f) < old for f, old in zip(("interest", "other"), was))
        if lowered and mine:  # so that the allocation is never above what was paid, not even between the two steps
            challans.allocate(c, d["for"], min(mine.interest, fields.amount(d.get("interest", c.interest), "Interest")), min(mine.others, fields.amount(d.get("other", c.other), "Other") + c.fee))
        return challans.save(ret.tan, c.fy if c else ret.fy, c.quarter if c else ret.quarter, c.purpose if c else ret.purpose, d, c)


def _section_list(ret: TdsReturn) -> str:
    return lists.SECTIONS[ret.purpose]


def usual_salary_code(ret: TdsReturn) -> str:
    """The section of a salary challan: that of the challan before, or the one for this kind of employer."""
    last = TdsChallan.objects.filter(tan=ret.tan, purpose=SALARY, law=ret.law).order_by("-created_at", "-id").prefetch_related("codes").first()
    if last and codes_of(last):
        return next((x for x in codes_of(last) if x in {i.code for i in lists.sections(ret)}), "")
    rows = {x.label: x.code for x in lists.items("SALARY-SECTION", None, ret.law)}
    return rows.get(ret.tan.deductor_type) or rows.get("*", "")


def link(ret: TdsReturn, date, bsr: str, serial: str) -> TdsChallan | None:
    """The challan with these three numbers, if it was entered in another form or quarter: one challan, used in both."""
    if not (date and bsr and serial):
        return None
    c = TdsChallan.objects.filter(tan=ret.tan, date=date, bsr=bsr, serial_no=serial).first()
    if c is None or c.pk in {x.pk for x in the_challans(ret)} or c.law != ret.law:
        return None
    TdsChallanAllocation.objects.get_or_create(challan=c, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter)
    return c


# ---------------------------------------------------------------- deductions

def due_of(ret: TdsReturn, rows: list[TdsDeduction]) -> dict[int, dict]:
    """What the rule says for each: the white box and the shortfall. Not for salary, whose tax goes by the year. Tax that was deducted at the
    usual rate before the limit of the year was reached is no excess: the payer may do so, and this page fills it that way."""
    if ret.purpose == SALARY or not rows:
        return {}
    out, by = {x["id"]: x for x in checks.deducted_and_due(ret, rows, checks.book_of(ret, rows))}, {r.pk: r for r in rows}
    for pk, x in out.items():
        r = by[pk]
        if x["short"] < 0 and x["rate_due"] == 0 and r.reason in ("", rates.BELOW, rates.NO_PAN):
            rule = rates.rule_for(ret.firm_id, r.code, r.deductee, r.paid_on, ret.purpose)
            usual = rates.rate_without_limit(rule, r.deductee, r.paid_on, ret.firm_id, ret.purpose) if rule and rule.rate is not None else None
            if usual is not None and r.tax <= rates.whole(r.amount * usual / HUNDRED, law.need("tax_unit", r.paid_on, ret.firm_id)):
                x |= {"short": Decimal(0), "tax_due": r.tax, "rate_due": usual, "result": checks.RIGHT, "note": "The limit of the year is not reached yet."}
    return out


def _deduction(r: TdsDeduction, ret: TdsReturn, names: dict, due: dict, n: int) -> Column:
    c = Column(str(r.pk), at=(r.position, r.pk))
    extra, who = r.extra or {}, r.deductee
    rate = f"{(r.tax * HUNDRED / r.amount):.4f}" if r.amount and r.tax else ""
    c.cells = {"party": names.get(who.pk, who.name), "pan": pan_text(who, ret), "amount": money(r.amount), "paid": day_text(r.paid_on), "ded": day_text(r.deducted_on), "tax": money(r.tax), "sc": some(r.surcharge),
               "cess": some(r.cess), "totalTax": money(r.total), "rate": rate, "reason": next((x.label for x in lists.reasons(ret) if x.code == r.reason), r.reason), "cert": r.certificate_no, "uin": r.uin,
               "section": lists.section_text(ret, r.code), "cash": some(Decimal(extra.get("cash_excess") or 0)), "deposited": some(Decimal(extra.get("deposited") or 0)),
               "nature": lists.text("TD-18", extra.get("remittance", ""), ret), "gross": lists.text(lists.YES_NO, extra.get("grossing_up", ""), ret), "basis": lists.text("TD-17", extra.get("rate_basis", ""), ret),
               "form145": extra.get("ack_15ca", "")}
    c.auto = {"pan", "totalTax", "rate", "section"} | ({"ded"} if r.deducted_on == r.paid_on else set()) | ({"tax"} if not r.typed else set()) | ({"reason"} if r.reason else set()) | (set() if extra.get("cess_typed") else {"cess"})
    c.box = {"no": n}
    if ret.purpose != SALARY:
        c.box["rate"] = _rate_box(r)
    if ret.purpose == NON_RESIDENT:
        c.box["cess"] = f"{law.need('cess_rate', start_of(ret.fy), ret.firm_id).normalize():f}"
    if r.reason == rates.CERTIFICATE:
        c.facts.add("cert")
    if r.reason == rates.DECLARED:
        c.facts.add("uin")
    if any(x.code == r.code for x in cash_codes(ret)):
        c.facts.add("cash")
    if extra.get("deposited"):
        c.facts.add("deposited")
    line = due.get(r.pk)
    if line and line["short"] and ret.purpose == RESIDENT:
        c.cells["short"] = money(line["short"])
        c.facts.add("short")
        if line["short"] > 0:
            c.bad["short"] = f"{money(line['tax_due'])} was due. {line['why']}"
    return c


def _rate_box(r: TdsDeduction) -> str:
    if r.typed == "TAX" and r.amount:
        return f"{(r.tax * HUNDRED / r.amount).quantize(Decimal('0.0001')).normalize():f}"
    return f"{r.rate.normalize():f}"


def cash_codes(ret: TdsReturn) -> list:
    """The sections for cash drawn from a bank: their rows of the rate table say so in the name."""
    return [x for x in lists.sections(ret) if "Cash withdrawal" in x.label]


def best_code(ret: TdsReturn, c: TdsChallan | None, who: Deductee, day: dt.date) -> str:
    """The section a new deduction gets from its challan: with several codes the one that fits the payee, otherwise the first of this form."""
    if c is None:
        return ""
    own = {x.code for x in lists.sections(ret)}
    codes = [x for x in codes_of(c) if x in own]
    fitting = [x for x in codes if rates.rule_for(ret.firm_id, x, who, day, ret.purpose)]
    return (fitting or codes or [""])[0]


EXTRA = {"cash": "cash_excess", "deposited": "deposited", "nature": "remittance", "gross": "grossing_up", "basis": "rate_basis", "form145": "ack_15ca"}
EXTRA_LISTS = {"nature": "TD-18", "gross": lists.YES_NO, "basis": "TD-17"}
WORKED_ANEW = ("party", "amount", "section")  # a change of these takes away what was typed over the software's tax


def _asked(ret: TdsReturn, r: TdsDeduction | None, challan: TdsChallan | None, given: dict) -> dict:
    """The cells of a deduction in the words of deductions.save()."""
    g: dict = {"id": r.pk} if r else {"challan": challan.pk if challan else None}
    for k, text in given.items():
        text = str(text or "").strip()
        if k == "party":
            g["deductee"] = _party(ret, text).pk
        elif k == "amount":
            g["amount"] = text
        elif k == "paid":
            g["paid_on"] = text
        elif k == "ded":
            g["deducted_on"] = text
        elif k == "tax":
            g["tax"], g["rate"] = text, ""
        elif k == "box.rate":
            g["rate"], g["tax"] = text, ""
        elif k == "sc":
            g["surcharge"] = text
        elif k == "cess":
            g["cess"], g["cess_typed"] = text, "1" if text else ""
        elif k == "box.cess":
            g["cess_typed"] = "1" if text else ""
        elif k == "reason":
            g["reason"] = lists.pick(lists.REASONS[ret.purpose], text, ret)
        elif k == "cert":
            g["certificate_no"] = text
        elif k == "uin":
            g["uin"] = text
        elif k == "section":
            if not text:
                raise BusinessRuleError(STAYS, code="needed")
            g["code"] = lists.pick(_section_list(ret), text, ret)
        elif k in EXTRA:
            g[EXTRA[k]] = lists.pick(EXTRA_LISTS[k], text, ret) if k in EXTRA_LISTS else str(fields.amount(text, "Amount") or "") if k in ("cash", "deposited") else text
    if r is None or {"party", "paid"} & set(given):
        who = Deductee.objects.get(pk=g.get("deductee") or r.deductee_id)
        day = fields.date(g.get("paid_on") or (r.paid_on if r else None), "Paid / Credited Date", needed=True)
        if "code" not in g and (r is None or "party" in given):
            g["code"] = best_code(ret, challan or (r.challan if r else None), who, day) or (r.code if r else "")
        if r and "paid" in given and "ded" not in given and r.deducted_on == r.paid_on:
            g["deducted_on"] = g["paid_on"]
    if r and set(WORKED_ANEW) & set(given) and ret.purpose != SALARY:
        keep_rate = "amount" in given and not _loaded(ret, r)
        g.setdefault("tax", "")
        g.setdefault("rate", _rate_box(r) if keep_rate else "")
        if r.reason in ("", rates.BELOW, rates.NO_PAN):
            g.setdefault("reason", "")
    if ret.purpose == SALARY and r and "tax" not in g and {"party", "amount"} & set(given):
        g["tax"] = r.tax
    return g


def _set_deduction(ret: TdsReturn, r: TdsDeduction | None, challan: TdsChallan | None, given: dict) -> TdsDeduction:
    g = _asked(ret, r, challan, given)
    try:
        saved = deductions.save(ret, [g], ask_why=False)["saved"][0]
    except BusinessRuleError as exc:
        inner = (exc.details or {}).get("rows", {}).get("0") if exc.code == "rows" else None
        if inner is None:
            raise
        raise BusinessRuleError(inner["message"], code=inner["code"], status_code=exc.status_code) from None
    row = TdsDeduction.objects.select_related("deductee", "challan").get(pk=saved)
    _finish(ret, row, given)
    return row


def _loaded(ret: TdsReturn, r: TdsDeduction) -> bool:
    return rates.work_out(ret.tan, r.deductee, ret.purpose, r.code, r.amount, r.paid_on, key=r.pk).loaded


def _finish(ret: TdsReturn, row: TdsDeduction, given: dict):
    """The cess, and a reason that does not go with a tax that was deducted all the same."""
    changed = False
    if ret.purpose in deductions.WITH_SURCHARGE[ret.law]:
        day, typed = start_of(ret.fy), (row.extra or {}).get("cess_typed")
        rate = fields.rate(given["box.cess"]) if given.get("box.cess") else None if typed else law.need("cess_rate", day, ret.firm_id)
        if rate is not None:
            cess = rates.whole((row.tax + row.surcharge) * rate / HUNDRED, law.need("tax_unit", day, ret.firm_id))
            changed, row.cess = changed or cess != row.cess, cess
    if row.reason == rates.BELOW and row.tax:
        row.reason, changed = "", True
    if changed:
        row.save()


def _party(ret: TdsReturn, text: str) -> Deductee:
    """Karthik Rao(1), or the name alone if just one has it."""
    who = deductees(ret)
    names = numbered(who)
    found = [p for p in who if names[p.pk].lower() == text.lower()] or [p for p in who if p.name.lower() == text.lower()]
    if len(found) != 1:
        raise BusinessRuleError("Choose a name from the list, or press F11 to add it.", code="list")
    return found[0]


# ---------------------------------------------------------------- the whole table

def _draft_column(d: TdsDraft, ret: TdsReturn, rows: list[TdsScreenRow]) -> Column:
    c = Column(f"d{d.pk}", at=(10 ** 9, d.pk))
    amounts = {r.key for r in rows if r.flags.get("n")}
    for k, v in d.data.items():
        if k.startswith("box."):
            c.box[k[4:]] = v
        else:
            c.cells[k] = money(fields.amount(v)) if k in amounts and v else v
    if d.screen == "deduction" and c.cells.get("party"):
        try:
            who = _party(ret, c.cells["party"])
            c.cells["pan"] = pan_text(who, ret)
            c.auto.add("pan")
        except BusinessRuleError:
            c.bad["party"] = "This name is not in the list any more."
    if d.screen == "deduction" and c.cells.get("paid") and "ded" not in c.cells:
        c.cells["ded"] = c.cells["paid"]
        c.auto.add("ded")
    if d.screen == "challan":
        c.cells["total"] = money(sum((fields.amount(d.data.get(k)) for k in AMOUNTS), ZERO))
        c.auto.add("total")
    return c


def columns(ret: TdsReturn, screen: str, challan: TdsChallan | None = None, only: set | None = None) -> list[Column]:
    """only: the ids that are wanted; the others keep their place in the list without cells."""
    rows = rows_of(screen, ret)
    if screen == "deductee":
        out = [_deductee(p, ret) for p in deductees(ret)]
    elif screen == "challan":
        out = [_challan(c, ret) for c in the_challans(ret)]
    elif screen == "deduction":
        held_ = list(ret.deductions.filter(challan=challan).select_related("deductee", "challan").order_by("position", "id"))
        wanted = held_ if only is None else [r for r in held_ if str(r.pk) in only]
        names, due = numbered(deductees(ret)), due_of(ret, wanted)
        out = [_deduction(r, ret, names, due, n) if only is None or str(r.pk) in only else Column(str(r.pk)) for n, r in enumerate(held_, 1)]
    else:
        from . import salary_screen
        out = salary_screen.columns(ret)
    if screen != "salary":
        out += [_draft_column(d, ret, rows) for d in drafts(ret, screen, challan)]
    return out


# ---------------------------------------------------------------- one change

NEEDED = {"deductee": ("name",), "challan": ("date",), "deduction": ("party", "amount", "paid")}


def _one(ret: TdsReturn, screen: str, column: str):
    """The record of a column."""
    pk = int(column) if column.isdigit() else 0
    if screen == "deductee":
        found = next((p for p in deductees(ret) if p.pk == pk), None)
    elif screen == "challan":
        found = next((c for c in the_challans(ret) if c.pk == pk), None)
    else:
        found = ret.deductions.select_related("deductee", "challan").filter(pk=pk).first()
    if found is None:
        raise BusinessRuleError("This column is not there any more. Refresh the page.", code="gone", status_code=404)
    return found


def _checked(ret: TdsReturn, screen: str, key: str, text: str) -> str:
    """A cell of a draft: the same check as in a record, so that nothing wrong can wait there."""
    row = next((r for r in rows_of(screen, ret) if r.key == key), None)
    if key.startswith("box."):
        return f"{fields.rate(text):f}" if text else ""
    if row is None or row.flags.get("lock"):
        raise BusinessRuleError("This field is filled by the software.", code="locked_field")
    if not text:
        return ""
    if row.flags.get("d"):
        return day_text(fields.date(text, row.label))
    if row.flags.get("n"):
        return f"{fields.amount(text, row.label):f}"
    if row.list_code == "party":
        who = _party(ret, text)
        return numbered(deductees(ret))[who.pk]
    if key == "pan":
        d: dict = {}
        _read_pan(text, ret, d, {})
        return d["pan"] or next(x.label for x in lists.of(lists.NO_PAN, ret) if x.code == PAN_WORDS[d["pan_state"]])
    if key == "bsr" and not (text.isdigit() and len(text) == int(law.need("bsr_digits", start_of(ret.fy), ret.firm_id))):
        raise BusinessRuleError("A bank branch code has 7 digits.", code="bsr")
    if row.list_code:
        code = lists.pick(row.list_code, text, ret)
        return next((x.label for x in lists.of(row.list_code, ret) if (x.code or x.label) == code), code)
    return text


def put_together(ret: TdsReturn, challan: TdsChallan, many: list[dict]) -> dict[int, str]:
    """Many new deductions in one go, {place in the list: record}. One after the other, the tax of a payee would be worked out anew with every
    row. A row that is unfinished or wrong is not in the answer: put() takes it cell by cell and says what is the matter."""
    deductions.open_for_change(ret)
    ready, cells = {}, {}
    ret.held_people = deductees(ret)
    try:
        with reading():
            for i, line in enumerate(many):
                if not all(line.get(k) for k in NEEDED["deduction"]):
                    continue
                try:
                    data: dict = {}
                    for key, text in line.items():
                        data.pop({"tax": "box.rate", "box.rate": "tax"}.get(key), None)
                        data[key] = _checked(ret, "deduction", key, text)
                    ready[i], cells[i] = _asked(ret, None, challan, data), data
                except BusinessRuleError:
                    continue
    finally:
        del ret.held_people
    while ready:
        order = list(ready)
        try:
            with transaction.atomic():
                saved = deductions.save(ret, [ready[i] for i in order], ask_why=False)["saved"]
        except BusinessRuleError as exc:
            wrong = (exc.details or {}).get("rows") if exc.code == "rows" else None
            if not wrong:
                return {}
            for k in wrong:
                del ready[order[int(k)]]
            continue
        rows = TdsDeduction.objects.select_related("deductee", "challan").in_bulk(saved)
        for i, pk in zip(order, saved, strict=True):
            _finish(ret, rows[pk], cells[i])
        return {i: str(pk) for i, pk in zip(order, saved, strict=True)}
    return {}


@transaction.atomic
def put(ret: TdsReturn, screen: str, challan: TdsChallan | None, column: str, key: str, text) -> str:
    """Writes one cell. column: a record, a draft, or "" for the first empty column. Answers with the column it is in now ("": it is gone)."""
    text = "" if text is None else str(text).strip()
    if screen != "deductee":
        deductions.open_for_change(ret)
    elif ret.kind == "NIL":
        deductions.open_for_change(ret)
    setter = {"deductee": lambda x, g: _set_deductee(ret, x, g), "challan": lambda x, g: _set_challan(ret, x, g), "deduction": lambda x, g: _set_deduction(ret, x, challan, g)}[screen]
    if column and not column.startswith("d"):
        record = _one(ret, screen, column)
        _checked(ret, screen, key, text)
        if screen == "deduction" and key in ("party", "amount", "paid") and not text:
            raise BusinessRuleError(STAYS, code="needed")
        if screen == "challan" and key in ("date", "bsr", "serial"):
            now = {"date": record.date, "bsr": record.bsr, "serial": record.serial_no, key: fields.date(text) if key == "date" else text}
            other = link(ret, now["date"], now["bsr"], now["serial"]) if not record.deductions.exists() else None
            if other:
                record.delete()
                return str(other.pk)
        return str(setter(record, {key: text}).pk)
    draft = TdsDraft.objects.filter(ret=ret, screen=screen, pk=int(column[1:])).first() if column[1:].isdigit() else None
    if draft is None:
        if column:
            raise BusinessRuleError("This column is not there any more. Refresh the page.", code="gone", status_code=404)
        if not text:
            return ""
        draft = TdsDraft(ret=ret, screen=screen, challan=challan if screen == "deduction" else None)
    value = _checked(ret, screen, key, text)
    data = {**draft.data, key: value}
    if screen == "deduction" and key in ("tax", "box.rate"):
        data.pop({"tax": "box.rate", "box.rate": "tax"}[key], None)
    draft.data = {k: v for k, v in data.items() if v != "" or k == "ded"}
    if not draft.data:
        if draft.pk:
            draft.delete()
        return ""
    if all(draft.data.get(k) for k in NEEDED[screen]):
        if screen == "challan":
            other = link(ret, fields.date(draft.data["date"]), draft.data.get("bsr", ""), draft.data.get("serial", ""))
            if other:
                if draft.pk:
                    draft.delete()
                return str(other.pk)
        try:
            with transaction.atomic():
                record = setter(None, draft.data)
            if draft.pk:
                draft.delete()
            return str(record.pk)
        except BusinessRuleError as exc:
            if exc.code not in ("rate_needed",) and "is missing" not in exc.message:
                raise  # wrong, not only unfinished
    draft.save()
    return f"d{draft.pk}"


@transaction.atomic
def remove(ret: TdsReturn, screen: str, column: str):
    """Delete, after the question. A record that is used elsewhere stays, and the message says where."""
    if column.startswith("d"):
        TdsDraft.objects.filter(ret=ret, screen=screen, pk=int(column[1:]) if column[1:].isdigit() else 0).delete()
        return
    record = _one(ret, screen, column)
    if screen == "deductee":
        others = sorted({p for p in record.forms if p != ret.purpose} | set(record.deductions.exclude(ret__purpose=ret.purpose).values_list("ret__purpose", flat=True)))
        if record.deductions.filter(ret__purpose=ret.purpose).exists() or not others:
            people.remove(record)
        else:
            record.forms = others
            record.save()
        return
    deductions.open_for_change(ret)
    if screen == "challan":
        if (record.purpose, record.fy, record.quarter) != (ret.purpose, ret.fy, ret.quarter):
            if record.deductions.filter(ret=ret).exists():
                raise BusinessRuleError("Deductions of this quarter use this challan. Delete those first.", code="in_use", status_code=409)
            for a in record.allocations.filter(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter):
                a.delete()
            return
        elsewhere = record.allocations.exclude(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter).first()
        if elsewhere:
            raise BusinessRuleError(f"This challan is used in Form {law.form_of_year(elsewhere.purpose, elsewhere.fy).number}, Quarter {elsewhere.quarter} too. Take it out there first.", code="in_use", status_code=409)
        challans.remove(record)
    else:
        deductions.delete(ret, [record.pk])


def user_list(firm, code: str = "") -> list[TdsListItem]:
    return list(TdsListItem.objects.filter(firm=firm, **({"list_code": code} if code else {})).order_by("list_code", "position"))
