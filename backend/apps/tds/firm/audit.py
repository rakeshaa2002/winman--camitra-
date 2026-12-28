"""
The TDS part of the tax audit report of a client for a year (Form 3CD clause 34 under the 1961 Act).

From the filed returns: what was taxed at the normal and at a lower rate, what was not deposited, which returns were filed when, and interest.
From the books, typed by the user: all payments of a nature, and how much of it was liable to tax. CA Mitra shows what the returns come to as a
help, and never puts it in by itself: a payment without tax may not be in any return.

The numbers of the clauses belong to the Act and are data. Those of the form under the 2025 Act are not loaded; the firm can type them.
"""
from __future__ import annotations

import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.gst.paper import AMOUNT, DATE, TEXT, Paper, Table
from apps.gst.periods import MONTH, Period

from .. import checks, deductions, fields, interest, law, rates, returns
from ..demo import stamp
from ..models import DRAFT, PURPOSES, QUARTERLY, READY, REJECTED, REVIEW, SALARY, TdsAudit, TdsAuditLine, TdsChallanAllocation, TdsDeduction, TdsReturn
from .dues import DEPOSIT
from .registers import Asked

ZERO = Decimal(0)
CLAUSES = [("audit_deducted", "Tax deducted or collected"), ("audit_returns", "Statements"), ("audit_interest", "Interest"), ("audit_not_deducted", "Payments without tax")]
AMOUNTS = ("taxed", "tax", "low_taxed", "low_tax", "not_deposited")


def of(firm, client, fy: str) -> TdsAudit:
    """The record, or an empty one that is not saved yet."""
    return TdsAudit.objects.filter(firm=firm, client=client, fy=fy).select_related("confirmed_by").first() or TdsAudit(firm=firm, client=client, fy=fy)


def standing(tans, fy: str) -> dict[tuple, TdsReturn]:
    """The return the department has of each quarter."""
    out = {}
    for r in TdsReturn.objects.filter(tan__in=tans, fy=fy, locked=True).exclude(status=REJECTED).select_related("tan__client", "tan__firm", "firm").defer("as_filed").order_by("number"):
        out[(r.tan_id, r.purpose, r.quarter)] = r
    return out


# ---------------------------------------------------------------- what the returns say

def _by_nature(rets) -> dict[tuple, dict]:
    """{(TAN, purpose, code): the sums}. Lower: under a certificate, or less than the rule says."""
    out: dict = defaultdict(lambda: {"amount": ZERO, **dict.fromkeys(AMOUNTS, ZERO)})
    for ret in rets:
        rows = deductions.of_return(ret)
        short = {x["id"] for x in checks.deducted_and_due(ret, rows) if x["short"] > 0}
        for r in rows:
            line = out[(ret.tan_id, ret.purpose, r.code)]
            line["amount"] += r.amount
            if not r.total:
                continue
            low = r.pk in short or r.reason == rates.CERTIFICATE
            line["low_taxed" if low else "taxed"] += r.taxed_on or r.amount
            line["low_tax" if low else "tax"] += r.total
            if r.challan_id is None:
                line["not_deposited"] += r.total
    return out


def _statements(a: Asked, filed: dict) -> list[dict]:
    out = []
    for (tan, purpose, quarter), q in sorted(a.office.quarters(a.fy).items()):
        if not q["expected"]:
            continue
        there = filed.get((tan, purpose, quarter))
        why = "Not filed" if there is None else "A correction is begun and not filed" if q["status"] in (DRAFT, REVIEW, READY) else ""
        out.append({"tan": a.tan(tan), "form": a.number(purpose), "quarter": quarter, "due": q["due"], "filed_on": q["regular_on"] if there else None, "complete": bool(there) and not why, "why": why, "link": q["id"]})
    return out


def _interest(a: Asked, filed: dict) -> list[dict]:
    out = []
    paid: dict = defaultdict(list)
    for x in TdsChallanAllocation.objects.filter(challan__tan__in=a.tans, fy=a.fy, interest__gt=0).select_related("challan").order_by("challan__date"):
        paid[(x.challan.tan_id, x.purpose, x.quarter)].append(x)
    for key, ret in sorted(filed.items()):
        due, rows = interest.report(ret)["total"]["asked"], paid.get(key, [])
        if due or rows:
            out.append({"tan": a.tan(ret.tan_id), "form": a.number(ret.purpose), "quarter": ret.quarter, "payable": due, "paid": sum((x.interest for x in rows), ZERO), "dates": [x.challan.date for x in rows]})
    return out


def _without(a: Asked) -> list[dict]:
    """Payments for the clause about what was not deducted or not deposited. Whether and how much is disallowed is decided by the auditor."""
    out = []
    year_end = returns.period_of(a.fy, 4).end
    for ret in a.rets:
        rows = {r.pk: r for r in deductions.of_return(ret)}
        for x in checks.deducted_and_due(ret, list(rows.values())):
            if x["short"] > 0:
                r = rows[x["id"]]
                out.append({"form": a.number(ret.purpose), "quarter": ret.quarter, "name": x["name"], "code": x["code"], "paid_on": r.paid_on, "amount": x["amount"], "tax": x["short"], "why": "No tax deducted" if not r.tax else "Less tax deducted", "link": ret.pk})
        for r in rows.values():
            if not r.total or (r.challan_id and r.challan.date <= year_end):
                continue
            why = "Deducted, not deposited" if r.challan_id is None else f"Deposited on {r.challan.date:%d-%m-%Y}, after the end of the year"
            if r.challan_id and r.deducted_on and r.challan.date <= (a.office.last_day(DEPOSIT, ret.purpose, Period.containing(MONTH, r.deducted_on), ret.tan_id) or r.challan.date):
                continue  # the tax of March, deposited in time
            out.append({"form": a.number(ret.purpose), "quarter": ret.quarter, "name": r.deductee.name, "code": a.nature(ret.purpose, r.code)[0], "paid_on": r.paid_on, "amount": r.amount, "tax": r.total, "why": why, "link": ret.pk})
    return out


# ---------------------------------------------------------------- the whole report

def report(audit: TdsAudit) -> dict:
    """The report as it stands today, from the filed returns and the figures of the books."""
    a = Asked(audit.firm, audit.client, {"fy": audit.fy})
    filed = standing(a.tans, a.fy)
    done, now = _by_nature(filed.values()), _by_nature(a.rets)
    typed = {(x.tan_id, x.purpose, x.code): x for x in audit.lines.all()} if audit.pk else {}
    order = [p for p, _ in PURPOSES]
    lines, differs = [], []
    for key in sorted({*done, *now, *typed}, key=lambda k: (k[0], order.index(k[1]), k[2])):
        tan, purpose, code = key
        label, name = a.nature(purpose, code)
        f, n, t = done.get(key), now.get(key), typed.get(key)
        line = {"tan": a.tan(tan), "tan_id": tan, "purpose": purpose, "code": code, "form": a.number(purpose), "label": label or ("Salary" if purpose == SALARY else ""), "name": name or ("Salary" if purpose == SALARY else ""),
                "total": t.total if t else None, "liable": t.liable if t else None, **{k: f[k] if f else ZERO for k in AMOUNTS}, "in_returns": n["amount"] if n else ZERO, "only_books": key not in done and key not in now}
        line["at_least"] = {"total": max(n["amount"] if n else ZERO, f["amount"] if f else ZERO), "liable": line["taxed"] + line["low_taxed"]}
        lines.append(line)
        what = f"Form {line['form']}, {line['label']}"
        have, had = (n or {"amount": ZERO, **dict.fromkeys(AMOUNTS, ZERO)}), (f or {"amount": ZERO, **dict.fromkeys(AMOUNTS, ZERO)})
        for k, said in (("amount", "Amount paid"), ("all", "Tax")):
            x, y = (have[k], had[k]) if k == "amount" else (have["tax"] + have["low_tax"], had["tax"] + had["low_tax"])
            if x != y:
                differs.append({"where": what, "what": f"{said}: in CA Mitra and in the filed returns", "a": x, "b": y})
        if line["total"] is not None and line["total"] != have["amount"]:
            more = "in the books and in the returns. The rest is under the limit, or was left out" if line["total"] > have["amount"] else "less in the books than in the returns"
            differs.append({"where": what, "what": f"Total payments: {more}", "a": line["total"], "b": have["amount"]})
        if line["liable"] is not None and line["liable"] != line["at_least"]["liable"]:
            differs.append({"where": what, "what": "Liable by the books, and taxed in the filed returns", "a": line["liable"], "b": line["at_least"]["liable"]})
        if line["total"] is not None and line["liable"] is not None and line["liable"] > line["total"]:
            differs.append({"where": what, "what": "More is liable than was paid", "a": line["liable"], "b": line["total"]})
    words = a.words
    clauses = {k: words.get(k) or audit.clauses.get(k, "") for k, _ in CLAUSES}
    return {"form": words["audit"], "clauses": clauses, "clause_open": [k for k, _ in CLAUSES if not words.get(k)], "year": f"{words['year']} {a.fy}", "code": words["code"], "lines": lines, "statements": _statements(a, filed),
            "interest": _interest(a, filed), "without": _without(a), "differs": differs, "note": audit.note, "client": audit.client.name, "fy": a.fy, "demo": any(t.demo for t in a.tans.values()),
            "missing": sum(1 for x in lines if x["total"] is None or x["liable"] is None), "tans": [{"id": t.pk, "tan": a.tan(t.pk)} for t in a.tans.values()]}


def _plain(d) -> dict:
    return json.loads(json.dumps(d, cls=DjangoJSONEncoder))


KEPT = ("lines", "statements", "interest", "without")


def page(audit: TdsAudit) -> dict:
    """What the screen shows: after the confirmation the figures of that day, and whether anything is different since."""
    live = report(audit)
    out = {**live, "confirmed": None}
    if audit.confirmed_at:
        kept = audit.figures
        now = _plain({k: live[k] for k in KEPT})
        out = {**kept, "confirmed": {"by": str(audit.confirmed_by), "at": audit.confirmed_at}, "changed": any(now[k] != kept.get(k) for k in KEPT)}
    out["natures"] = natures(audit)
    out["clause_names"] = [{"key": k, "label": label} for k, label in CLAUSES]
    return out


def natures(audit: TdsAudit) -> list[dict]:
    """What a line can be added for: a nature of payment that is in the books and in no return."""
    day = returns.start_of(audit.fy)
    return [{"value": f"{p}|{s['code']}", "label": f"{law.form_of_year(p, audit.fy).number} · {s['label']} · {s['name']}"} for p, _ in QUARTERLY if p != SALARY for s in law.sections(audit.firm_id, p, day)]


# ---------------------------------------------------------------- typing and confirming

def _open(audit: TdsAudit):
    if audit.confirmed_at:
        raise BusinessRuleError("This report is confirmed. Open it again before you change it.", code="confirmed", status_code=409)


def _money(value, name: str) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        out = Decimal(str(value).replace(",", "").strip()).quantize(Decimal("0.01"))
    except InvalidOperation:
        raise BusinessRuleError(f"{name}: write an amount.") from None
    if out < 0 or abs(out) >= Decimal(10) ** 15:
        raise BusinessRuleError(f"{name}: write an amount of zero or more.")
    return out


@transaction.atomic
def change(audit: TdsAudit, given: dict) -> TdsAudit:
    """{lines: [{tan, purpose, code, total, liable, remove}], clauses: {...}, note}. Only what is sent is changed."""
    _open(audit)
    a = Asked(audit.firm, audit.client, {"fy": audit.fy})
    if "note" in given:
        audit.note = fields.text(given["note"], 1000, "Note")
    if isinstance(given.get("clauses"), dict):
        free = {k for k, _ in CLAUSES if not a.words.get(k)}
        audit.clauses = {**audit.clauses, **{k: fields.text(v, 20, "Clause") for k, v in given["clauses"].items() if k in free}}
    audit.save()
    for x in given.get("lines") or []:
        tan, purpose, code = x.get("tan"), str(x.get("purpose") or ""), str(x.get("code") or "")
        if tan not in a.tans or purpose not in dict(QUARTERLY) or (code and code not in {s["code"] for s in law.sections(audit.firm_id, purpose, returns.start_of(audit.fy))}
                                                                   and not TdsDeduction.objects.filter(ret__tan=tan, ret__fy=audit.fy, ret__purpose=purpose, code=code).exists()):
            raise BusinessRuleError(f"Pick a TAN and a {a.words['code'].lower()}.")
        label = a.nature(purpose, code)[0] or "Salary"
        line = TdsAuditLine.objects.filter(audit=audit, tan=tan, purpose=purpose, code=code).first()
        if x.get("remove"):
            if line:
                line.delete()
            continue
        line = line or TdsAuditLine(audit=audit, tan_id=tan, purpose=purpose, code=code)
        for key, name in (("total", "Total payments"), ("liable", "Amount liable")):
            if key in x:
                setattr(line, key, _money(x[key], f"{label}, {name}"))
        line.save()
    return audit


@transaction.atomic
def confirm(audit: TdsAudit, user) -> TdsAudit:
    """The figures of today are kept as they are. What is still missing is said, and stops it."""
    _open(audit)
    d = report(audit)
    if not d["lines"]:
        raise BusinessRuleError("There is no TDS or TCS in this year.", code="nothing")
    if d["missing"]:
        raise BusinessRuleError(f"{d['missing']} line{' has' if d['missing'] == 1 else 's have'} no total payments or no amount liable. They come from the books; type them, or take over what the returns come to.", code="missing")
    wrong = next((x for x in d["lines"] if x["liable"] > x["total"]), None)
    if wrong:
        raise BusinessRuleError(f"{wrong['label']}: more is liable than was paid.", code="liable")
    audit.figures, audit.confirmed_by, audit.confirmed_at = _plain(d), user, timezone.now()
    audit.save()
    audit_event(audit, "confirmed", f"TDS part of Form {d['form']}, {audit.fy}")
    return audit


@transaction.atomic
def reopen(audit: TdsAudit) -> TdsAudit:
    if not audit.confirmed_at:
        raise BusinessRuleError("This report is not confirmed.", status_code=409)
    audit.figures, audit.confirmed_by, audit.confirmed_at = {}, None, None
    audit.save()
    audit_event(audit, "opened again", f"TDS part of the tax audit report, {audit.fy}")
    return audit


# ---------------------------------------------------------------- on paper

def _clause(d: dict, key: str) -> str:
    number = d["clauses"].get(key)
    return f"Clause {number}. " if number else ""


def _day(v):
    return fields.date(v, "Date") if v else None


def _amount(v):
    return None if v is None else Decimal(v)


def paper(audit: TdsAudit) -> Paper:
    d = page(audit)
    t = Table(_clause(d, "audit_deducted") + "Tax deducted or collected", [("TAN", TEXT), ("Form", TEXT), (d["code"], TEXT), ("Nature of payment", TEXT), ("Total payments", AMOUNT), ("Liable to tax", AMOUNT), ("Taxed at the normal rate", AMOUNT), ("Tax", AMOUNT),
                                                                            ("Taxed at a lower rate", AMOUNT), ("Tax ", AMOUNT), ("Not deposited", AMOUNT)])
    for x in d["lines"]:
        t.add(x["tan"], x["form"], x["label"], x["name"], *(_amount(x[k]) for k in ("total", "liable", *AMOUNTS)))
    s = Table(_clause(d, "audit_returns") + "Statements of tax deducted or collected", [("TAN", TEXT), ("Form", TEXT), ("Quarter", TEXT), ("Last day", DATE), ("Filed on", DATE), ("Complete", TEXT)])
    for x in d["statements"]:
        s.add(x["tan"], x["form"], f"Q{x['quarter']}", _day(x["due"]), _day(x["filed_on"]), "Yes" if x["complete"] else f"No. {x['why']}")
    i = Table(_clause(d, "audit_interest") + "Interest", [("TAN", TEXT), ("Form", TEXT), ("Quarter", TEXT), ("Payable", AMOUNT), ("Paid", AMOUNT), ("Paid on", TEXT)])
    for x in d["interest"]:
        i.add(x["tan"], x["form"], f"Q{x['quarter']}", _amount(x["payable"]), _amount(x["paid"]), ", ".join(f"{_day(v):%d-%m-%Y}" for v in x["dates"]))
    w = Table(_clause(d, "audit_not_deducted") + "Payments without tax, or with tax not deposited", [("Form", TEXT), ("Quarter", TEXT), ("Name", TEXT), (d["code"], TEXT), ("Paid or credited", DATE), ("Amount", AMOUNT), ("Tax", AMOUNT), ("Why", TEXT)])
    for x in d["without"]:
        w.add(x["form"], f"Q{x['quarter']}", x["name"], x["code"], _day(x["paid_on"]), _amount(x["amount"]), _amount(x["tax"]), x["why"])
    notes = [d["note"], "Total payments and the amount liable are from the books, as typed by the user. The rest is from the returns as filed.", "Tax under a certificate for a lower rate stands under the lower rate.",
             "The last list is of payments, not of what is disallowed."]
    if d["clause_open"] and not all(d["clauses"].get(k) for k in d["clause_open"]):
        notes.append("Not every clause number of this form is entered. They are not loaded: take them from the official form.")
    who = f"Confirmed by {d['confirmed']['by']} on {timezone.localtime(audit.confirmed_at):%d-%m-%Y}" if d["confirmed"] else "Draft: not confirmed yet"
    return stamp(Paper(f"TDS part of Form {d['form']}, {d['fy']}", [f"{d['client']}. {d['year']}", who], [t.total(), s, i.total(), w.total()], [n for n in notes if n], apart=True, mark="" if d["confirmed"] else "DRAFT"), [d["demo"]])
