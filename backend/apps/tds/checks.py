"""
The check before filing: three tables. What was deducted against what is due, what was deposited against what is used, and the PANs that
need a look. It reads what is there and changes nothing; the figures come from the same functions that fill the screens.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from apps.core.exceptions import BusinessRuleError
from apps.gst.periods import financial_year, start_of
from apps.gst.rules import rupees

from . import challans, deductions, law, rates, salary
from .models import NEW_LAW, PAN_GIVEN, SALARY, UNCHECKED, Deductee, TdsChallan, TdsDeduction, TdsReturn
from .pan_check import INOPERATIVE, INVALID, NAME_DIFFERS, VALID
from .rights import masked

ZERO, HUNDRED = Decimal(0), Decimal(100)
MATCHED = "MATCHED"
SHORT, EXCESS, RIGHT, BY_HAND = "short", "excess", "right", "by_hand"


# ---------------------------------------------------------------- A: tax deducted against tax due

def book_of(ret: TdsReturn, rows: list[TdsDeduction]) -> rates.Book:
    return rates.Book(ret.tan, ret.fy, {r.deductee_id: r.deductee for r in rows}.values())


def deducted_and_due(ret: TdsReturn, rows: list[TdsDeduction] | None = None, book: rates.Book | None = None) -> list[dict]:
    """One line for each deduction. The tax of a salary goes by the year and not by the payment: employees() has that."""
    if ret.purpose == SALARY:
        return []
    rows = deductions.of_return(ret) if rows is None else rows
    book, names = book or book_of(ret, rows), {s["code"]: s["label"] for s in law.sections(ret.firm_id, ret.purpose, start_of(ret.fy))}
    out = []
    for r in rows:
        day = r.paid_on if financial_year(r.paid_on) == ret.fy else start_of(ret.fy)
        got = rates.work_out(ret.tan, r.deductee, ret.purpose, r.code, r.amount, day, key=r.pk, book=book)
        line = {"id": r.id, "deductee": r.deductee_id, "challan": r.challan_id, "name": r.deductee.name, "pan": masked(r.deductee.pan) or r.deductee.get_pan_state_display(), "code": names.get(r.code, r.code), "amount": r.amount,
                "rate_used": _rate_used(r), "tax": r.tax, "rate_due": None, "tax_due": None, "short": ZERO, "result": BY_HAND, "why": got.why, "note": ""}
        if got.loaded:
            excuse = _excuse(ret, r, got, book)
            due = r.tax if excuse else got.tax
            short = due - r.tax
            line |= {"rate_due": line["rate_used"] if excuse else got.rate, "tax_due": due, "short": short, "result": SHORT if short > 0 else EXCESS if short < 0 else RIGHT, "note": excuse or _said(r, got)}
        out.append(line)
    return out


def _rate_used(r: TdsDeduction) -> Decimal:
    """What the tax comes to, in per cent. A tax that was typed is no round rate."""
    on = r.taxed_on or r.amount
    return (r.tax * HUNDRED / on).quantize(Decimal("0.01"), ROUND_HALF_UP) if r.typed == "TAX" and on else r.rate


def _excuse(ret: TdsReturn, r: TdsDeduction, got: rates.Tax, book: rates.Book) -> str:
    """Why a lower tax is right although the rule says more. A certificate or declaration that is entered here is judged by its own rate,
    limit and dates, and is no excuse beyond them; so is the flag that the limit was not reached."""
    if r.reason in ("", rates.NO_PAN, rates.NON_FILER, rates.BELOW, deductions.OWN_REASON) or got.tax == r.tax:
        return ""
    if r.reason in (rates.CERTIFICATE, rates.DECLARED) and not r.deductee.has_pan:
        return ""
    if r.reason == rates.CERTIFICATE:
        known = any(c.deductee_id == r.deductee_id and c.number == r.certificate_no and c.code == r.code for c in book.certificates)
        return f"Certificate {r.certificate_no}. Its rate and limit are not entered here, so they are not checked." if r.certificate_no and not known else ""
    if r.reason == rates.DECLARED:
        known = any(d.deductee_id == r.deductee_id for d in book.declarations)
        allowed = got.rule is not None and got.rule.declaration_allowed
        return f"Declaration{f' {r.uin}' if r.uin else ''}. It is not entered here, so it is not checked." if allowed and not known and (r.uin or ret.law != NEW_LAW) else ""
    flag = next((c for c in law.codes("REASON", ret.law, ret.purpose) if c.code == r.reason), None)
    return flag.name[:200] if flag and (not flag.for_codes or r.code in flag.for_codes) else ""


def _said(r: TdsDeduction, got: rates.Tax) -> str:
    if r.reason == deductions.OWN_REASON:
        return f"Reason given: {(r.extra or {}).get('note', '')}"
    if r.reason == rates.BELOW and got.tax:
        return "It is marked as below the limit, but the limit of the year is crossed."
    if r.reason == rates.CERTIFICATE and got.reason != rates.CERTIFICATE:
        return f"Certificate {r.certificate_no} does not cover this payment: its dates, or its limit." if r.deductee.has_pan else "Without a valid PAN a certificate is not accepted."
    return ""


def employees(ret: TdsReturn) -> list[dict]:
    """Quarter 4 of the salary return: the tax of the year against what was deducted in it."""
    if ret.purpose != SALARY or ret.quarter != 4 or salary.not_loaded(ret.fy):
        return []
    there, paid = salary.records(ret), salary.deducted(ret.tan, ret.fy)
    out = []
    for p in salary.of_return(ret):
        s, here = there.get(p.id), sum(paid.get(p.id, {}).values(), ZERO)
        line = {"id": p.id, "deductee": p.id, "name": p.name, "pan": masked(p.pan) or p.get_pan_state_display(), "salary": bool(s), "income": None, "tax_due": None, "tax": here, "elsewhere": ZERO, "short": ZERO, "result": BY_HAND,
                "note": "" if s else "The salary of the year is not entered."}
        if s:
            f, short = s.figures["by"][s.computation.filing_regime], salary.shortfall(s, here)
            line |= {"income": Decimal(f["total_income"]), "tax_due": Decimal(f["net_tax"]), "elsewhere": s.other_tds + s.source_tds, "short": short, "result": SHORT if short > 0 else EXCESS if short < 0 else RIGHT}
        if s or here:
            out.append(line)
    return out


# ---------------------------------------------------------------- B: challans

def deposited_and_used(ret: TdsReturn) -> list[dict]:
    held = list(challans.of_return(ret))
    spent = challans.used([c.pk for c in held])
    out = []
    for n, c in enumerate(held, 1):
        used = spent.get(c.pk, ZERO)
        short = used - c.tax_paid
        codes = [c.section] if c.section else [x.code for x in c.codes.all()]
        out.append({"id": c.id, "no": n, "date": c.date, "serial_no": c.serial_no, "bsr": c.bsr, "code": ", ".join(law.label_of(ret.firm_id, x, law.challan_day(c), c.purpose) for x in codes if x), "deposited": c.tax_paid, "used": used, "short": short,
                    "result": SHORT if short > 0 else EXCESS if short < 0 else RIGHT, "check_state": c.check_state, "check_label": c.get_check_state_display(), "checked_at": c.checked_at, "differs": c.check_differs})
    return out


def other_challans(ret: TdsReturn, row: TdsDeduction) -> list[dict]:
    """Challans of the TAN that have room for this deduction, those of the same section first and then the nearest in time."""
    held = list(TdsChallan.objects.filter(tan=ret.tan, law=ret.law).exclude(pk=row.challan_id).prefetch_related("codes"))
    spent = challans.used([c.pk for c in held])
    day = row.deducted_on or row.paid_on
    fitting = []
    for c in held:
        left = c.tax_paid - spent.get(c.pk, ZERO)
        if left >= row.total and left > 0:
            same = row.code in ([c.section] if c.section else [x.code for x in c.codes.all()])
            fitting.append(((not same, abs((c.date - day).days), c.pk), {"value": c.id, "label": f"{c.date:%d-%m-%Y}, {c.serial_no or 'no number'}: {rupees(left)} left" + ("" if same else f" (another {law.of_year(ret.fy).words['code'].lower()})")}))
    return [x for _, x in sorted(fitting, key=lambda x: x[0])][:40]


# ---------------------------------------------------------------- C: PANs

def pans(ret: TdsReturn, rows: list[TdsDeduction] | None = None) -> list[dict]:
    """Only those that need a look: no PAN, a bad one, another name, or not checked yet."""
    rows = deductions.of_return(ret) if rows is None else rows
    count: dict = {}
    for r in rows:
        count[r.deductee_id] = count.get(r.deductee_id, 0) + 1
    who = {r.deductee_id: r.deductee for r in rows}
    if ret.purpose == SALARY and ret.quarter == 4:
        who |= {p.pk: p for p in salary.of_return(ret)}
    out = []
    for p in sorted(who.values(), key=lambda p: p.name.lower()):
        if p.pan_state == PAN_GIVEN and p.check_state == VALID:
            continue
        given = p.pan_state == PAN_GIVEN
        out.append({"id": p.id, "deductee": p.id, "name": p.name, "pan": masked(p.pan), "state": p.check_state if given else p.pan_state, "said": p.get_check_state_display() if given else p.get_pan_state_display(),
                    "check_name": p.check_name, "checked_at": p.checked_at, "source": p.check_source, "rows": count.get(p.id, 0), "note": _about(p, ret, given)})
    return out


def _about(p: Deductee, ret: TdsReturn, given: bool) -> str:
    if given and p.check_state == UNCHECKED:
        return ""
    if given and p.check_state == NAME_DIFFERS:
        return f"The PAN belongs to {p.check_name}." if p.check_name else "The PAN belongs to somebody else."
    return f"The rate without a PAN applies ({law.of_year(ret.fy).words['no_pan']})."


# ---------------------------------------------------------------- one click

def correct_tax(ret: TdsReturn, ids: list[int]) -> dict:
    """The tax as the rule has it, in place of what was typed. For tax that was in fact deducted like this and only typed wrongly."""
    wrong = {x["id"] for x in deducted_and_due(ret) if x["result"] in (SHORT, EXCESS)}
    if not ids or not set(ids) <= wrong:
        raise BusinessRuleError("Pick rows whose tax differs from what is due.")
    return deductions.save(ret, [{"id": i, "rate": "", "tax": "", "reason": ""} for i in ids])


def move(ret: TdsReturn, row: TdsDeduction, challan_id) -> dict:
    """To another challan that has room for it."""
    if challan_id not in [x["value"] for x in other_challans(ret, row)]:
        raise BusinessRuleError("This challan has no room for the deduction, or is not one of this TAN.")
    return deductions.save(ret, [{"id": row.pk, "challan": challan_id}])


def report(ret: TdsReturn, rows: list[TdsDeduction] | None = None) -> dict:
    rows = deductions.of_return(ret) if rows is None else rows
    lines, people_, held, numbers = deducted_and_due(ret, rows), employees(ret), deposited_and_used(ret), pans(ret, rows)
    total = lambda of, result: sum((abs(x["short"]) for x in of if x["result"] == result), ZERO)
    return {"deductions": lines, "employees": people_, "challans": held, "pans": numbers,
            "sums": {"short": total(lines or people_, SHORT), "excess": total(lines or people_, EXCESS), "by_hand": sum(1 for x in lines if x["result"] == BY_HAND), "challan_short": total(held, SHORT), "challan_left": total(held, EXCESS),
                     "unmatched": sum(1 for x in held if x["check_state"] != MATCHED), "pans": len(numbers)},
            "note": "" if ret.purpose != SALARY or ret.quarter == 4 else "The tax on a salary goes by the year. It is compared in the return of Quarter 4; until then the Salary tab shows what to deduct each month."}
