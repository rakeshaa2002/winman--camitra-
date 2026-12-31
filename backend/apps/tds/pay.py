"""
The payment sheet of a month: what has to be paid at the portal, challan by challan, ready to copy; and what became of each challan.

What is due comes from the deductions: tax without a challan yet, the interest on it as on the day it is paid, and in the last month of a
quarter the fee for a late return. Company payees and others stand apart (major head 0020 and 0021), and a challan holds as many sections as
its Act allows: one under the 1961 Act, up to twenty payment codes from 1 April 2026. CA Mitra pays nothing and knows no bank login.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_CEILING, Decimal

from django.db import transaction

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.gst.periods import MONTH, Period, financial_year
from apps.gst.rules import rupees

from . import challans, deductions, fields, interest, law, returns
from .models import COMPANY, QUARTERLY, SALARY, TanRegistration, TdsChallan, TdsDeduction, TdsDueDate, TdsPayment, TdsReturn

ZERO, RUPEE = Decimal(0), Decimal(1)
TAXES = ("tax", "surcharge", "cess")
DUE, EXPIRED = "DUE", "EXPIRED"  # beside the two states that are kept
STATE_LABELS = {DUE: "Due", EXPIRED: "Expired", **dict(TdsPayment.STATES)}


def month_of(text) -> Period:
    try:
        return Period.containing(MONTH, dt.date.fromisoformat(f"{text}-01"))
    except (TypeError, ValueError):
        raise BusinessRuleError("Pick a month.") from None


def months(tan: TanRegistration, fy: str) -> list[dict]:
    """The months of the year so far, with the tax that has no challan yet."""
    open_: dict[dt.date, Decimal] = {}
    for day, total in _rows(tan).filter(ret__fy=fy, challan=None).values_list("deducted_on", "total"):
        first = Period.containing(MONTH, day).start
        open_[first] = open_.get(first, ZERO) + total
    out, day = [], returns.start_of(fy)
    while financial_year(day) == fy and day <= clock.today():
        month = Period.containing(MONTH, day)
        out.append({"value": f"{month.start:%Y-%m}", "label": month.label, "open": open_.get(month.start, ZERO)})
        day = month.end + dt.timedelta(days=1)
    return out


def _rows(tan: TanRegistration):
    return TdsDeduction.objects.filter(ret__tan=tan, ret__superseded=False, total__gt=0, deducted_on__isnull=False)


def state_of(p: TdsPayment, day: dt.date) -> str:
    return EXPIRED if p.state == TdsPayment.GENERATED and p.valid_until < day else p.state


def _whole(amount: Decimal) -> Decimal:
    """A challan has no paise. Up, so that it never falls short of the deductions."""
    return amount.quantize(RUPEE, ROUND_CEILING)


def head_of(payee, purpose: str) -> str:
    """The major head: the tax of a company is paid under one of its own."""
    return "0020" if payee.kind == COMPANY and purpose != SALARY else "0021"


def sheet(tan: TanRegistration, month: Period, today: dt.date | None = None) -> dict:
    day, fy = today or clock.today(), financial_year(month.start)
    made = list(TdsPayment.objects.filter(tan=tan, month=month.start).select_related("challan"))
    alive = [p for p in made if state_of(p, day) == TdsPayment.GENERATED]
    waiting, charged = {i for p in alive for i in p.rows}, {i for p in alive for i in p.interest_for}
    rows = list(_rows(tan).filter(deducted_on__gte=month.start, deducted_on__lte=month.end).select_related("ret", "deductee", "challan").order_by("ret__purpose", "code", "id"))
    rets: dict[str, TdsReturn] = {r.ret.purpose: r.ret for r in rows}
    for ret in rets.values():
        ret.tan = tan
    last = month.end == returns.period_of(fy, month.quarter).end
    asked: dict[int, Decimal] = {}
    for ret in rets.values():
        asked |= {x["id"]: x["left"] for x in interest.report(ret, today=day)["lines"]}
    held: dict[tuple[str, str], dict[str, dict]] = {}
    for r in rows:
        tax_open = r.challan_id is None and r.pk not in waiting
        late = asked.get(r.pk, ZERO) if r.pk not in charged and not r.ret.locked else ZERO
        if not (tax_open or late):
            continue
        head = head_of(r.deductee, r.ret.purpose)
        line = held.setdefault((r.ret.purpose, head), {}).setdefault(r.code, {**dict.fromkeys((*TAXES, "interest"), ZERO), "rows": [], "interest_for": []})
        if tax_open:
            line["rows"].append(r.pk)
            for t in TAXES:
                line[t] += getattr(r, t)
        if late:
            line["interest"] += late
            line["interest_for"].append(r.pk)
    out = {"month": f"{month.start:%Y-%m}", "label": month.label, "fy": fy, "groups": [], "made": [as_json(p, day) for p in made], "as_on": day, "words": law.of_year(fy).words, "portal": _portal(fy), "states": STATE_LABELS}
    for (purpose, head), lines in sorted(held.items(), key=lambda x: (list(dict(QUARTERLY)).index(x[0][0]), x[0][1])):
        out["groups"] += _groups(tan, month, purpose, head, lines, day)
    for purpose, ret in rets.items():
        fee = interest.late_fee(ret, day)["left"] if last and not ret.locked else ZERO
        fee -= sum((p.fee for p in alive if p.purpose == purpose), ZERO)
        if fee > 0:
            _with_fee(out["groups"], tan, month, purpose, fee, day)
    out["paid"] = _paid(rows)
    out["spare"] = [x for ret in rets.values() for x in _spare(ret)]
    out["total"] = sum((g["total"] for g in out["groups"]), ZERO)
    return out


def _portal(fy: str) -> dict:
    link = next((c for c in law.codes("LINK", law.of_year(fy).code) if c.code == "EPAY"), None)
    return {"label": link.group, "url": link.name} if link else {}


def _groups(tan, month: Period, purpose: str, head: str, lines: dict, day: dt.date) -> list[dict]:
    """A challan for each so many sections as one may have."""
    most = int(law.need("codes_per_challan", month.end, tan.firm_id))
    names = {s["code"]: s for s in law.sections(tan.firm_id, purpose, month.start)}
    codes = sorted(lines)
    out = []
    for part in (codes[i:i + most] for i in range(0, len(codes), most)):
        g = _empty(tan, month, purpose, head, day)
        for code in part:
            x = lines[code]
            taxes = {t: _whole(x[t]) for t in TAXES}
            total = sum(taxes.values(), ZERO) + x["interest"]
            g["lines"].append({"code": code, "label": names[code]["label"] if code in names else code, "name": names[code]["name"] if code in names else "", **taxes, "interest": x["interest"], "total": total, "count": len(x["rows"]),
                               "rows": x["rows"], "interest_for": x["interest_for"]})
        out.append(_summed(g))
    return out


def _empty(tan, month: Period, purpose: str, head: str, day: dt.date) -> dict:
    fy = financial_year(month.start)
    due = law.due(tan.firm_id, TdsDueDate.DEPOSIT, purpose, month, returns.government(tan))
    form, code, usual = law.form_of_year(purpose, fy), law.of_year(fy).code, law.usual_head(fy, tan.firm_id)
    return {"purpose": purpose, "form": form.number, "title": form.title, "major_head": head, "major_label": law.code_name("MAJOR", code, head), "minor_head": usual, "minor_label": law.code_name("MINOR", code, usual), "lines": [], "fee": ZERO, "due": due,
            "days_left": (due - day).days if due else None}


def _summed(g: dict) -> dict:
    g |= {t: sum((x[t] for x in g["lines"]), ZERO) for t in (*TAXES, "interest")}
    g["total"] = sum((g[t] for t in (*TAXES, "interest", "fee")), ZERO)
    g["key"] = "|".join([g["purpose"], g["major_head"], "+".join(x["code"] for x in g["lines"]) or "fee"])
    return g


def _with_fee(groups: list[dict], tan, month: Period, purpose: str, fee: Decimal, day: dt.date):
    g = next((g for g in groups if g["purpose"] == purpose), None)
    if g is None:
        g = _empty(tan, month, purpose, "0021", day)
        groups.append(g)
    g["fee"] = _whole(fee)
    _summed(g)


def _paid(rows: list[TdsDeduction]) -> list[dict]:
    out: dict[int, dict] = {}
    for r in rows:
        if r.challan_id:
            c = r.challan
            held = out.setdefault(c.pk, {"id": c.pk, "date": c.date, "bsr": c.bsr, "serial_no": c.serial_no, "total": c.total, "purpose": r.ret.purpose, "count": 0, "here": ZERO})
            held["count"] += 1
            held["here"] += r.total
    return sorted(out.values(), key=lambda x: x["date"])


def _spare(ret: TdsReturn) -> list[dict]:
    """Challans of the quarter that have room: before more is paid, one may want to look there."""
    held = list(challans.of_return(ret))
    spent = challans.used([c.pk for c in held])
    return [{"id": c.pk, "return": ret.pk, "date": c.date, "serial_no": c.serial_no, "balance": left} for c in held if (left := c.tax_paid - spent.get(c.pk, ZERO)) > 0]


def as_json(p: TdsPayment, day: dt.date) -> dict:
    state, form = state_of(p, day), law.form_of_year(p.purpose, p.fy)
    code = law.of_year(p.fy).code
    return {"id": p.pk, "purpose": p.purpose, "form": form.number, "title": form.title, "major_head": p.major_head, "major_label": law.code_name("MAJOR", code, p.major_head), "minor_head": p.minor_head, "lines": p.lines, "fee": p.fee, "other": p.other,
            "total": p.total, "count": len(p.rows), "state": state, "state_label": STATE_LABELS[state], "crn": p.crn, "made_on": p.made_on, "valid_until": p.valid_until, "days_left": (p.valid_until - day).days,
            "challan": {"id": p.challan_id, "date": p.challan.date, "bsr": p.challan.bsr, "serial_no": p.challan.serial_no} if p.challan_id else None}


# ---------------------------------------------------------------- what became of it

def _open_return(tan: TanRegistration, purpose: str, month: Period) -> TdsReturn:
    ret = returns.latest(tan, purpose, financial_year(month.start), month.quarter)
    if ret is None:
        raise BusinessRuleError("This return is not there any more.", status_code=404)
    deductions.open_for_change(ret)
    return ret


@transaction.atomic
def generate(tan: TanRegistration, month: Period, data: dict) -> TdsPayment:
    """The user made this challan at the portal. {key: which one of the sheet, crn, made_on}"""
    made_on = fields.date(data.get("made_on"), "Made on") or clock.today()
    if made_on > clock.today():
        raise BusinessRuleError("Made on: this day is in the future.")
    TanRegistration.objects.select_for_update().get(pk=tan.pk)  # two people at once would make the same challan twice
    g = next((g for g in sheet(tan, month)["groups"] if g["key"] == data.get("key")), None)
    if g is None:
        raise BusinessRuleError("The payment sheet has changed. Look at it again.", code="changed", status_code=409)
    _open_return(tan, g["purpose"], month)
    crn = "".join(str(data.get("crn") or "").split()).upper()
    if crn and not (crn.isalnum() and len(crn) <= TdsPayment._meta.get_field("crn").max_length):
        raise BusinessRuleError("Challan reference number (CRN): letters and digits only.")
    if crn and TdsPayment.objects.filter(tan=tan, crn=crn).exists():
        raise BusinessRuleError("A challan with this reference number is here already.", code="twice", status_code=409)
    lines = [{"code": x["code"], "label": x["label"], **{k: str(x[k]) for k in (*TAXES, "interest")}} for x in g["lines"]]
    return TdsPayment.objects.create(firm=tan.firm, tan=tan, fy=financial_year(month.start), month=month.start, purpose=g["purpose"], major_head=g["major_head"], minor_head=g["minor_head"], lines=lines, fee=g["fee"], total=g["total"],
                                     rows=[i for x in g["lines"] for i in x["rows"]], interest_for=[i for x in g["lines"] for i in x["interest_for"]], crn=crn, made_on=made_on,
                                     valid_until=made_on + dt.timedelta(days=int(law.need("challan_valid_days", made_on, tan.firm_id))))


@transaction.atomic
def paid(p: TdsPayment, data: dict) -> tuple[TdsChallan, list[str]]:
    """What the bank gave: {date, bsr, serial_no}. The challan is entered, and the deductions it was made for are put under it. Returns what to look at."""
    p = TdsPayment.objects.select_for_update(of=("self",)).select_related("tan__firm").get(pk=p.pk)
    if p.state == TdsPayment.PAID:
        raise BusinessRuleError("This challan is entered as paid already.", code="twice", status_code=409)
    day = fields.date(data.get("date"), "Date of payment", needed=True)
    if day > clock.today():
        raise BusinessRuleError("Date of payment: this day is in the future.")
    if not p.made_on <= day <= p.valid_until:
        raise BusinessRuleError(f"Date of payment: this challan was made on {p.made_on:%d-%m-%Y} and could be paid until {p.valid_until:%d-%m-%Y}. A payment on another day belongs to another challan.", code="other_day")
    if not (data.get("bsr") and data.get("serial_no")):
        raise BusinessRuleError("Enter the BSR code and the serial number from the receipt of the bank.")
    month = Period.containing(MONTH, p.month)
    ret = _open_return(p.tan, p.purpose, month)
    sums = {k: sum((Decimal(x[k]) for x in p.lines), ZERO) for k in (*TAXES, "interest")}
    # The interest is not divided by section on a challan. A line with interest only is no section of it.
    codes = [x for x in p.lines if any(Decimal(x[t]) for t in TAXES)] or p.lines
    given = {**sums, "fee": p.fee, "other": p.other, "date": day.isoformat(), "bsr": data["bsr"], "serial_no": data["serial_no"], "major_head": p.major_head, "minor_head": p.minor_head,
             "interest_here": sums["interest"], "others_here": p.fee + p.other}
    if len(codes) == 1:
        given["section"] = codes[0]["code"]
    elif codes:
        given["codes"] = [{"code": x["code"], "tax": x["tax"]} for x in codes]
    c = challans.save(p.tan, p.fy, month.quarter, p.purpose, given)
    rows = list(ret.deductions.filter(pk__in=p.rows, challan=None).select_related("deductee"))
    for r in rows:
        r.challan = c
        r.save()
    p.state, p.challan = TdsPayment.PAID, c
    p.save()
    notes, total = [], sum((r.total for r in rows), ZERO)
    if len(rows) < len(p.rows):
        n = len(p.rows) - len(rows)
        notes.append(f"{n} deduction{' is' if n == 1 else 's are'} not there any more, or under another challan by now.")
    if total > c.tax_paid:
        notes.append(f"The deductions have changed since the challan was made: they come to {rupees(total)}, and {rupees(c.tax_paid)} was paid.")
    return c, notes


def forget(p: TdsPayment):
    """One that was never paid. Its deductions are due again."""
    if p.state == TdsPayment.PAID:
        raise BusinessRuleError("This challan is paid. It stands under Challans now.", code="paid", status_code=409)
    p.delete()
