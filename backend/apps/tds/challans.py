"""
Challans: what was deposited, and what of it is used.

One challan can serve several forms and quarters, so its balance is worked out over all of them, for the TAN and not for one return.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Sum

from apps.core.exceptions import BusinessRuleError
from apps.gst.rules import rupees

from . import fields, law
from .models import NEW_LAW, NON_RESIDENT, OLD_LAW, QUARTERLY, SALARY, TanRegistration, TdsChallan, TdsChallanAllocation, TdsChallanCode, TdsDeduction, TdsReturn, locked_error

ZERO = Decimal(0)
AMOUNTS = [("tax", "Tax"), ("surcharge", "Surcharge"), ("cess", "Cess"), ("interest", "Interest"), ("fee", "Fee"), ("other", "Other")]
# The forms where surcharge and cess are typed apart from the tax, on a challan and on a deduction. The return file from 2026-27 has one figure for the three: there they are written as their sum.
WITH_SURCHARGE = {OLD_LAW: (SALARY, NON_RESIDENT), NEW_LAW: (SALARY, NON_RESIDENT)}


def used(ids) -> dict[int, Decimal]:
    rows = TdsDeduction.objects.filter(challan__in=ids, ret__superseded=False).order_by().values("challan").annotate(s=Sum("total"))
    return {r["challan"]: r["s"] or ZERO for r in rows}


def where_used(c: TdsChallan) -> dict:
    """The balance taken apart: form by quarter."""
    rows = TdsDeduction.objects.filter(challan=c, ret__superseded=False).order_by().values("ret__purpose", "ret__fy", "ret__quarter").annotate(s=Sum("total"), n=Count("id"))
    lines = [{"form": law.form_of_year(r["ret__purpose"], r["ret__fy"]).number, "fy": r["ret__fy"], "quarter": r["ret__quarter"], "used": r["s"], "rows": r["n"]} for r in rows]
    total = sum((x["used"] for x in lines), ZERO)
    return {"deposited": c.tax_paid, "used": total, "balance": c.tax_paid - total, "lines": sorted(lines, key=lambda x: (x["fy"], x["quarter"], x["form"]))}


def of_return(ret: TdsReturn):
    """Those entered in this quarter of this form, and those from elsewhere that it uses."""
    own = TdsChallan.objects.filter(tan=ret.tan, fy=ret.fy, quarter=ret.quarter, purpose=ret.purpose)
    linked = TdsChallan.objects.filter(tan=ret.tan, allocations__purpose=ret.purpose, allocations__fy=ret.fy, allocations__quarter=ret.quarter)
    return (own | TdsChallan.objects.filter(tan=ret.tan, deductions__ret=ret) | linked).distinct().prefetch_related("codes", "allocations").order_by("date", "id")


def as_json(c: TdsChallan, spent: Decimal, ret: TdsReturn | None = None) -> dict:
    mine = next((a for a in c.allocations.all() if ret and (a.purpose, a.fy, a.quarter) == (ret.purpose, ret.fy, ret.quarter)), None)
    codes = [{"code": x.code, "tax": x.tax} for x in c.codes.all()]
    return {"id": c.id, "date": c.date, "section": c.section, "section_label": law.label_of(c.firm_id, c.section, law.challan_day(c), c.purpose) if c.section else "", "codes": codes, "total": c.total, "serial_no": c.serial_no,
            "bsr": c.bsr, "book_entry": c.book_entry, "minor_head": c.minor_head, "major_head": c.major_head, "check_state": c.check_state, "check_label": c.get_check_state_display(), "checked_at": c.checked_at,
            "check_differs": c.check_differs, "interest_here": mine.interest if mine else ZERO, "others_here": mine.others if mine else ZERO, "used": spent, "balance": c.tax_paid - spent, "deposited": c.tax_paid,
            "elsewhere": bool(ret) and (c.purpose, c.fy, c.quarter) != (ret.purpose, ret.fy, ret.quarter), "from": f"{law.form_of_year(c.purpose, c.fy).number}, Q{c.quarter} {c.fy}",
            "source": c.source, **{f: getattr(c, f) for f, _ in AMOUNTS}}


def frozen(c: TdsChallan) -> bool:
    """In a filed return, with no correction of that return under way."""
    return TdsReturn.objects.filter(deductions__challan=c, locked=True, superseded=False).exists()


@transaction.atomic
def save(tan: TanRegistration, fy: str, quarter: int, purpose: str, data: dict, c: TdsChallan | None = None) -> TdsChallan:
    new = c is None
    c = c or TdsChallan(tan=tan, firm=tan.firm, fy=fy, quarter=quarter, purpose=purpose, law=law.of_year(fy).code, source="Typed")
    if not new and frozen(c) and any(k not in ("interest_here", "others_here") for k in data):
        raise locked_error()
    if "date" in data or new:
        c.date = fields.date(data.get("date"), "Date of the challan", needed=True)
    for f, label in AMOUNTS:
        if f in data:
            setattr(c, f, fields.amount(data[f], label))
    if c.purpose not in WITH_SURCHARGE[c.law]:
        if c.surcharge or c.cess:
            raise BusinessRuleError("This form has no surcharge or cess of its own on a challan: enter the whole as tax.")
    for f, param, label in (("bsr", "bsr_digits", "BSR code"), ("serial_no", "serial_digits", "Serial number")):
        if f in data:
            text = fields.text(data[f], 20, label)
            most = int(law.need(param, law.challan_day(c), tan.firm_id))
            if text and (not text.isdigit() or len(text) > most or (f == "bsr" and len(text) < most)):
                raise BusinessRuleError(f"{label}: {'exactly' if f == 'bsr' else 'at most'} {most} digits.")
            setattr(c, f, text)
    if "book_entry" in data:
        c.book_entry = fields.yes(data["book_entry"])
    if "minor_head" in data or new:
        c.minor_head = _listed(data.get("minor_head") or c.minor_head or "", "MINOR", c.law, "Type of payment")
    if data.get("emptied"):  # a blank alone keeps what is there: the blank box of an Excel row is no answer
        c.minor_head = ""
    if "major_head" in data:
        c.major_head = fields.text(data["major_head"], 4, "Major head")
    if c.bsr and c.serial_no and TdsChallan.objects.filter(tan=tan, date=c.date, bsr=c.bsr, serial_no=c.serial_no).exclude(pk=c.pk).exists():
        raise BusinessRuleError("This challan is entered already: same date, BSR code and serial number.", code="twice", status_code=409)
    if c.law == OLD_LAW:
        if data.get("codes") and len(data["codes"]) > 1:
            raise BusinessRuleError("Under the 1961 Act one challan (ITNS 281) has one section.")
        if "section" in data:
            c.section = _section(tan, c, data["section"])
        c.save()
    else:
        c.save()
        if "codes" in data or (new and data.get("section")):
            _codes(c, data.get("codes") or [{"code": data.get("section"), "tax": c.tax}])
        elif c.codes.count() == 1 and c.codes.get().tax != c.tax:
            _codes(c, [{"code": c.codes.get().code, "tax": c.tax}])
        else:
            _adds_up(c, [x.tax for x in c.codes.all()])
    if "interest_here" in data or "others_here" in data:
        allocate(c, data.get("for") or (purpose, fy, quarter), data.get("interest_here"), data.get("others_here"))
    elif not new:
        _not_over(c)
    return c


def _listed(code: str, kind: str, law_code: str, label: str) -> str:
    if code and not law.code_name(kind, law_code, code):
        raise BusinessRuleError(f"{label}: pick one from the list.")
    return code


def _section(tan, c: TdsChallan, given, other_forms: bool = False) -> str:
    """94C or 194C: people write either. other_forms: a challan with several codes can serve more than one form, so those of the others count too."""
    text = str(given or "").strip().upper().replace(" ", "")
    if not text:
        return ""
    day = law.challan_day(c)
    for purpose in (c.purpose, *([p for p, _ in QUARTERLY if p != c.purpose] if other_forms else ())):
        for s in law.sections(tan.firm_id, purpose, day):
            if text in (s["code"], s["label"].upper(), s["section"].upper().replace(" ", "")):
                return s["code"]
    raise BusinessRuleError(f"'{text[:20]}' is not a {law.on(day).words['code'].lower()} of this form.")


def _codes(c: TdsChallan, rows: list[dict]):
    most = int(law.need("codes_per_challan", law.challan_day(c), c.firm_id))
    taken: dict[str, Decimal] = {}
    for r in rows:
        if not (r.get("code") or fields.amount(r.get("tax"), "Tax")):
            continue
        code = _section(c.tan, c, r.get("code"), other_forms=len(rows) > 1)
        if not code:
            raise BusinessRuleError("Pick a payment code for each amount.")
        if code in taken:
            raise BusinessRuleError(f"Payment code {code} is there twice. Each code is used once in a challan.")
        taken[code] = fields.amount(r.get("tax"), "Tax")
    if len(taken) > most:
        raise BusinessRuleError(f"One challan can have {most} payment codes at most.", code="too_many_codes")
    _adds_up(c, list(taken.values()))
    have = {x.code: x for x in c.codes.all()}
    for code, row in have.items():
        if code not in taken:
            row.delete()
    for code, tax in taken.items():
        row = have.get(code) or TdsChallanCode(challan=c, code=code)
        if row.pk is None or row.tax != tax:
            row.tax = tax
            row.save()
    c._prefetched_objects_cache = {}


def _adds_up(c: TdsChallan, taxes: list[Decimal]):
    if taxes and sum(taxes, ZERO) != c.tax:
        raise BusinessRuleError(f"The payment codes add up to {rupees(sum(taxes, ZERO))}, and the tax of the challan is {rupees(c.tax)}.", code="codes_do_not_add_up")


def allocate(c: TdsChallan, where, interest, others) -> TdsChallanAllocation:
    """How much of the interest and of fee and other amounts is for one quarter of one form."""
    purpose, fy, quarter = where
    if purpose not in dict(QUARTERLY):
        raise BusinessRuleError("Pick a form.")
    row = TdsChallanAllocation.objects.filter(challan=c, purpose=purpose, fy=fy, quarter=quarter).first() or TdsChallanAllocation(challan=c, purpose=purpose, fy=fy, quarter=quarter)
    if interest is not None:
        row.interest = fields.amount(interest, "Interest for this quarter")
    if others is not None:
        row.others = fields.amount(others, "Others for this quarter")
    row.save()
    c._prefetched_objects_cache = {}
    _not_over(c)
    return row


def _not_over(c: TdsChallan):
    got = TdsChallanAllocation.objects.filter(challan=c).aggregate(i=Sum("interest"), o=Sum("others"))
    for given, paid, what in ((got["i"], c.interest, "Interest"), (got["o"], c.fee + c.other, "Others")):
        if (given or ZERO) > paid:
            raise BusinessRuleError(f"{what}: {rupees(given)} is allocated to the quarters, and only {rupees(paid)} was paid.", code="over_allocated")


def remove(c: TdsChallan):
    if frozen(c) or TdsDeduction.objects.filter(challan=c, ret__locked=True).exists():
        raise locked_error()
    n = c.deductions.count()
    if n:
        raise BusinessRuleError(f"{n} deduction{' uses' if n == 1 else 's use'} this challan. Move them to another one first.", code="in_use", status_code=409)
    c.delete()


def known_bsr(tan: TanRegistration) -> list[str]:
    """BSR codes used before, the latest first."""
    return list(dict.fromkeys(TdsChallan.objects.filter(tan__client=tan.client_id).exclude(bsr="").order_by("-date", "-id").values_list("bsr", flat=True)[:200]))[:20]
