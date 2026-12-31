"""
How much tax has to be deducted from one payment, and why.

  1. the Act and the year, from the date
  2. the rule, from the section or payment code and the kind of payee
  3. the limit: what of this payment, and of earlier ones not taxed yet, is taxed now
  4. a lower or nil certificate: its rate, up to what is left of its limit; the rest at the normal rate
  5. a declaration (15G, 15H, 121): nil
  6. without a valid PAN: the higher rate. Neither a certificate nor a declaration is accepted then
  7. a payee who has not filed returns: a higher rate, only for the time that rule was in force

Nothing here writes to the database.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from apps.gst.periods import financial_year
from apps.gst.rules import rupees

from . import law
from .models import (ANY, COMPANY, EXCESS_ONLY, FULL_ON_CROSS, HUF, INDIVIDUAL, KINDS, NIL, PER_MONTH, PER_TXN, SINGLE_OR_TOTAL, TCS, Declaration, Deductee, LowerCertificate,
                     TdsDeduction, TdsRule)

ZERO, HUNDRED = Decimal(0), Decimal(100)
KIND_BY_LETTER = {"P": INDIVIDUAL, "H": HUF, "C": COMPANY, "F": "FIRM", "A": "AOP", "T": "TRUST", "B": "BOI", "L": "LOCAL", "J": "AJP", "G": "GOVT"}
CERTIFICATE, DECLARED, NO_PAN, BELOW, NON_FILER = "A", "B", "C", "Y", "U"  # the flags of the official formats
SAYS = {ANY: "", "IND_HUF": "individual or HUF", "NOT_IND_HUF": "", INDIVIDUAL: "individual", "NOT_INDIVIDUAL": "", COMPANY: "company", "NOT_COMPANY": "other than a company", "SENIOR": "senior citizen",
        "NOT_SENIOR": "", "COOP": "co-operative society", "NOT_COOP": ""}


def kind_of(pan: str) -> str:
    """What the holder is, by the fourth letter of the PAN."""
    return KIND_BY_LETTER.get(pan[3:4].upper(), "") if len(pan or "") == 10 else ""


def fits(rule: TdsRule, payee: Deductee) -> bool:
    kind = payee.kind
    is_ = {ANY: True, "IND_HUF": kind in (INDIVIDUAL, HUF), INDIVIDUAL: kind == INDIVIDUAL, COMPANY: kind == COMPANY, "SENIOR": payee.senior, "COOP": kind == "COOP"}
    return is_[rule.payee] if rule.payee in is_ else not is_[rule.payee.removeprefix("NOT_")]


def rule_for(firm_id, code: str, payee: Deductee, day: dt.date, purpose: str) -> TdsRule | None:
    found = [r for r in law.rules(firm_id, day, purpose) if r.code == code]
    return next((r for r in found if fits(r, payee)), None)


def section_on(firm_id, old_section: str, payee: Deductee, day: dt.date, purpose: str) -> TdsRule | None:
    """The same kind of payment on another day: 194C is section 194C up to 31-03-2026 and payment code 1023 or 1024 after it."""
    return next((r for r in law.rules(firm_id, day, purpose) if r.old_section == old_section and r.code and fits(r, payee)), None)


def percent(rate) -> str:
    return f"{Decimal(rate).normalize():f}%"


def whole(amount: Decimal, unit: Decimal) -> Decimal:
    return ((amount / unit).quantize(Decimal(1), ROUND_HALF_UP) * unit).quantize(Decimal("0.01"))


# ---------------------------------------------------------------- the limit

@dataclass
class Before:
    """What was paid to the same person under the same limit before this payment, and what of it was taxed."""
    amount: Decimal = ZERO
    taxed: Decimal = ZERO
    month_amount: Decimal = ZERO
    month_taxed: Decimal = ZERO


def under_the_limit(rule: TdsRule, amount: Decimal, before: Before) -> tuple[Decimal, str]:
    """(what is taxed now, in words why)"""
    def over(value, limit):
        return value > limit or (rule.limit_included and value == limit)
    kind, limit, total = rule.limit_type, rule.limit or ZERO, before.amount + amount
    if kind == NIL:
        return amount, ""
    if kind == PER_TXN:
        return (amount, "") if over(amount, limit) else (ZERO, f"not over the limit of {rupees(limit)} for one transaction")
    if kind == PER_MONTH:
        in_month = before.month_amount + amount
        if not over(in_month, limit):
            return ZERO, f"{rupees(in_month)} in the month, not over the limit of {rupees(limit)}"
        return _rest(in_month - before.month_taxed, amount, "of the same month")
    if kind == EXCESS_ONLY:
        part = max(ZERO, max(ZERO, total - limit) - before.taxed)
        return part, f"only what is over {rupees(limit)} in the year" if part else f"{rupees(total)} in the year, not over the limit of {rupees(limit)}"
    if kind == SINGLE_OR_TOTAL and not over(total, limit):
        single = rule.single_limit or ZERO
        return (amount, f"one payment over {rupees(single)}") if over(amount, single) else (ZERO, f"not over {rupees(single)} at once, and {rupees(total)} of {rupees(limit)} in the year")
    if kind in (FULL_ON_CROSS, SINGLE_OR_TOTAL) and over(total, limit):
        return _rest(total - before.taxed, amount, "of this year")
    return ZERO, f"{rupees(total)} in the year, not over the limit of {rupees(limit)}"


def _rest(base: Decimal, amount: Decimal, whose: str) -> tuple[Decimal, str]:
    base = max(ZERO, base)
    return base, f"with {rupees(base - amount)} {whose} that was not taxed yet" if base > amount else ""


def share_a_limit(firm_id, rule: TdsRule, day: dt.date) -> list[str]:
    """The codes whose payments count towards the same limit."""
    if not rule.limit_group:
        return [rule.code]
    return sorted({r.code for r in law.rules(firm_id, day) if r.limit_group == rule.limit_group and r.code})


class Book:
    """What was already paid in a year to the payees in question, from every return of the client that counts (the limit goes by payer and
    payee, whichever TAN or form), with the certificates and declarations of the TAN. Read once, so that many rows can be worked out together."""

    LAST = float("inf")

    def __init__(self, tan, fy: str, payees):
        self.tan, self.fy = tan, fy
        ids = {p.pk for p in payees if p.pk}
        self.rows: dict = {i: {} for i in ids}
        for r in TdsDeduction.objects.filter(deductee__in=ids, ret__fy=fy, ret__superseded=False).values("id", "deductee_id", "code", "amount", "taxed_on", "paid_on", "certificate_no"):
            self.rows[r["deductee_id"]][r["id"]] = r
        self.certificates = list(LowerCertificate.objects.filter(tan=tan, deductee__in=ids).order_by("valid_from", "id")) if tan is not None else []
        self.declarations = list(Declaration.objects.filter(tan=tan, deductee__in=ids, fy=fy).order_by("date", "id")) if tan is not None else []

    def put(self, payee_id, key, code: str, amount, taxed_on, paid_on, certificate_no: str = ""):
        self.rows.setdefault(payee_id, {})[key] = {"code": code, "amount": amount, "taxed_on": taxed_on, "paid_on": paid_on, "certificate_no": certificate_no}

    def before(self, payee: Deductee, codes: list[str], day: dt.date, key=None) -> Before:
        """key: of the row that is worked out; without one it is new, and comes after everything of its day."""
        out, own = Before(), self.LAST if key is None else key
        for k, r in self.rows.get(payee.pk, {}).items():
            if r["code"] not in codes or k == key or (r["paid_on"], k) >= (day, own):
                continue
            out.amount += r["amount"]
            out.taxed += r["taxed_on"]
            if (r["paid_on"].year, r["paid_on"].month) == (day.year, day.month):
                out.month_amount += r["amount"]
                out.month_taxed += r["taxed_on"]
        return out

    def certificate(self, payee: Deductee, code: str, day: dt.date, key=None) -> tuple[LowerCertificate, Decimal] | None:
        for held in self.certificates:
            if held.deductee_id != payee.pk or held.code != code or not held.valid_from <= day <= held.valid_to:
                continue
            left = held.limit - self.used(held, key)
            if left > ZERO:
                return held, left
        return None

    def used(self, held: LowerCertificate, key=None) -> Decimal:
        rows = self.rows.get(held.deductee_id, {})
        return held.used_before + sum((r["taxed_on"] for k, r in rows.items() if k != key and r["certificate_no"] == held.number and r["code"] == held.code), ZERO)

    def declaration(self, payee: Deductee, rule: TdsRule, day: dt.date) -> Declaration | None:
        return next((x for x in self.declarations if x.deductee_id == payee.pk and x.date <= day), None) if rule.declaration_allowed else None


# ---------------------------------------------------------------- the rate

@dataclass
class Tax:
    loaded: bool = True          # False: there is no rate for this; it has to be typed
    rate: Decimal | None = None
    taxed_on: Decimal = ZERO
    tax: Decimal = ZERO
    reason: str = ""
    certificate_no: str = ""
    uin: str = ""
    why: str = ""
    parts: list = field(default_factory=list)  # [(amount, rate, tax)] where one payment has two rates
    rule: TdsRule | None = None


def work_out(tan, payee: Deductee, purpose: str, code: str, amount: Decimal, day: dt.date, *, key=None, book: Book | None = None, typed_rate: Decimal | None = None, reason: str = "") -> Tax:
    """key: of the row in question, if it is there already. book: for many rows of one year."""
    firm_id = payee.firm_id
    label = law.label_of(firm_id, code, day, purpose)
    rule = rule_for(firm_id, code, payee, day, purpose)
    unit = law.need("tax_unit", day, firm_id)
    if typed_rate is not None:
        return Tax(rate=typed_rate, taxed_on=amount, tax=whole(amount * typed_rate / HUNDRED, unit), reason=reason, why=f"{label}, {percent(typed_rate)}, typed", rule=rule)
    if rule is None or rule.rate is None:
        others = [r for r in law.rules(firm_id, day, purpose) if r.code == code]
        if others and rule is None:
            say = f"{label} is not for {_who(payee) or 'this kind of payee'}. Pick another one"
        elif not law.loaded(firm_id, day):
            say = "Rates for this year are not loaded. Type the rate"
        else:
            say = f"No rate is loaded for {label}. Type the rate" + (f". {rule.payer_condition}" if rule and rule.payer_condition else "")
        return Tax(loaded=False, why=say, rule=rule)
    if book is None:
        book = Book(tan, financial_year(day), [payee])
    before = book.before(payee, share_a_limit(firm_id, rule, day), day, key)
    said = ", ".join(x for x in (label, SAYS[rule.payee] or _who(payee)) if x)
    if rule.limit_needs_pan and not payee.has_pan:
        base, note = amount, "the limit is only for a payee with a PAN"
    else:
        base, note = under_the_limit(rule, amount, before)
    if not base:
        return Tax(rate=ZERO, reason=BELOW if _flag(BELOW, day, purpose, code) else "", why=f"{said}: no tax, {note}", rule=rule)
    more = f", {note}" if note else ""
    if not payee.has_pan:
        rate = _without_pan(rule, day, firm_id, purpose)
        return Tax(rate=rate, taxed_on=base, tax=whole(base * rate / HUNDRED, unit), reason=NO_PAN if rate > rule.rate else "", why=f"{said}, {percent(rate)}, no valid PAN{more}", rule=rule)
    certificate = book.certificate(payee, code, day, key)
    if certificate:
        held, left = certificate
        part = min(base, left)
        if part > ZERO:
            parts = [(part, held.rate, whole(part * held.rate / HUNDRED, unit))]
            if base > part:
                parts.append((base - part, rule.rate, whole((base - part) * rule.rate / HUNDRED, unit)))
            tax = sum((p[2] for p in parts), ZERO)
            rate = held.rate if len(parts) == 1 else (tax * HUNDRED / base).quantize(Decimal("0.0001"), ROUND_HALF_UP)
            rest = f"; {rupees(base - part)} over its limit at {percent(rule.rate)}" if base > part else ""
            return Tax(rate=rate, taxed_on=base, tax=tax, reason=CERTIFICATE, certificate_no=held.number, why=f"{said}, {percent(held.rate)} by certificate{rest}{more}", parts=parts if rest else [], rule=rule)
    declared = book.declaration(payee, rule, day)
    if declared:
        return Tax(rate=ZERO, taxed_on=ZERO, reason=DECLARED, uin=declared.uin, why=f"{said}: no tax, declaration {declared.form}", rule=rule)
    rate = rule.rate
    higher = _non_filer(rule, payee, day, firm_id)
    if higher:
        return Tax(rate=higher, taxed_on=base, tax=whole(base * higher / HUNDRED, unit), reason=NON_FILER, why=f"{said}, {percent(higher)}, returns not filed (206AB){more}", rule=rule)
    return Tax(rate=rate, taxed_on=base, tax=whole(base * rate / HUNDRED, unit), why=f"{said}, {percent(rate)}{more}", rule=rule)


def _who(payee: Deductee) -> str:
    return dict(KINDS).get(payee.kind, "").lower().replace("huf", "HUF").replace("llp", "LLP") if payee.kind else ""


def _flag(flag: str, day: dt.date, purpose: str, code: str) -> bool:
    """Whether the official list has the flag for this section or code."""
    return any(c.code == flag and (not c.for_codes or code in c.for_codes) for c in law.codes("REASON", law.on(day).code, purpose))


def _without_pan(rule: TdsRule, day, firm_id, purpose: str) -> Decimal:
    if purpose == TCS:
        least = law.need("no_pan_rate_tcs", day, firm_id)
        return max(rule.rate, min(max(rule.rate * law.need("no_pan_times_tcs", day, firm_id), least), law.need("no_pan_most_tcs", day, firm_id)))
    return max(rule.rate, rule.no_pan_rate if rule.no_pan_rate is not None else law.need("no_pan_rate", day, firm_id))


def rate_without_limit(rule: TdsRule, payee: Deductee, day, firm_id, purpose: str) -> Decimal:
    return rule.rate if payee.has_pan else _without_pan(rule, day, firm_id, purpose)


def _non_filer(rule: TdsRule, payee: Deductee, day, firm_id) -> Decimal | None:
    least = law.param("non_filer_rate", day, firm_id)
    if least is None or not payee.non_filer:
        return None
    return max(rule.rate * law.need("non_filer_times", day, firm_id), least)


def refresh(tan, payee: Deductee, code: str, day: dt.date, book: Book | None = None, *, every: bool = False) -> list[TdsDeduction]:
    """A payment was added, changed or taken away: the later ones under the same limit are worked out again. Rows with a typed rate or
    tax, and rows of a filed return, stay as they are. every: a rate was changed, so rules without a limit too. Returns what changed."""
    firm_id, fy = payee.firm_id, financial_year(day)
    rule = next((r for r in law.rules(firm_id, day) if r.code == code and fits(r, payee)), None)
    if rule is None or rule.rate is None or (rule.limit_type in (NIL, PER_TXN) and not every):
        return []
    book = book or Book(tan, fy, [payee])
    changed = []
    later = TdsDeduction.objects.filter(deductee=payee, code__in=share_a_limit(firm_id, rule, day), ret__fy=fy, ret__superseded=False, paid_on__gte=day)
    for row in later.select_related("ret__tan").order_by("paid_on", "id"):
        if row.ret.locked or row.typed:
            continue
        row.deductee = payee
        got = work_out(row.ret.tan, payee, row.ret.purpose, row.code, row.amount, row.paid_on, key=row.pk, book=book if row.ret.tan_id == tan.pk else None)
        if got.loaded and (got.tax, got.taxed_on, got.rate, got.reason) != (row.tax, row.taxed_on, row.rate, row.reason):
            row.tax, row.taxed_on, row.rate, row.reason, row.why, row.certificate_no, row.uin = got.tax, got.taxed_on, got.rate, got.reason, got.why, got.certificate_no, got.uin
            row.save()
            book.put(payee.pk, row.pk, row.code, row.amount, row.taxed_on, row.paid_on, row.certificate_no)
            changed.append(row)
    return changed
