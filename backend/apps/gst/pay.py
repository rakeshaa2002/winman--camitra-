"""
Payments into the ledgers.

A challan is made here with its whole breakup: tax, interest, late fee, penalty and others, each under its head (IGST,
Central Tax, State Tax, Cess). Those are the figures the return already holds apart. Typing them again on the portal is where
the silent mistakes happen: money paid under the wrong head does not clear the demand.

  draft()   what is still to be paid in cash for a GSTR-3B, or for a month under QRMP (PMT-06), split as the return has it
  make()    the challan: PMT-06, or DRC-03 for a voluntary payment (after a reconciliation, an auditor's recommendation)
  paid()    the challan as the portal returned it: CPIN, bank, date of deposit, CIN, amount. From it the 'paid' rows are
            filled: the cash of the set-off of GSTR-3B, the payment of the month under QRMP
"""
from __future__ import annotations

from decimal import ROUND_CEILING, Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

from . import entries, figures, kept, rules
from .models import FORM_NAMES, GstChallan, GstKeptFile, GstRegistration, GstReturn
from .periods import MONTH, QUARTER, YEAR, Period
from .sums import HEADS, ZERO

PARTS = [p for p, _ in GstChallan.PARTS]
SAID = dict(GstChallan.PARTS)
ONE = Decimal(1)


def _up(value: Decimal) -> Decimal:
    """A challan is in whole rupees: a part of a rupee is paid as a rupee."""
    return max(ZERO, Decimal(value)).quantize(ONE, rounding=ROUND_CEILING)


def _empty() -> dict:
    return {h: dict.fromkeys(PARTS, ZERO) for h in HEADS}


def for_return(ret: GstReturn) -> dict:
    """GSTR-3B: what the ledger does not cover, by head. Cash that is there pays the tax first, then interest, then the fee.
    GSTR-9: its late fee."""
    if ret.form == "GSTR9":
        from . import annual
        out = _empty()
        for h, v in annual.work(ret).late_fee().items():
            out[h]["fee"] = _up(v)
        return out
    n = figures.set_off(figures.Sheet(ret))
    out = _empty()
    for h in HEADS:
        left = max(ZERO, n["ledger"][h])
        for part, due in (("tax", n["cash_tax"][h]), ("interest", n["interest"][h]), ("fee", n["fee"][h])):
            out[h][part] = _up(due - left)
            left = max(ZERO, left - due)
    return out


def for_month(reg: GstRegistration, month: Period, payment) -> dict:
    """A month under QRMP: the sum of the method that was chosen, and the interest worked out for it so far."""
    n = figures.month_values(reg, month, payment)
    if n["should"] is None:
        raise BusinessRuleError("Choose the Fixed Sum Method or Self-assessment first: the challan is for the sum of that method.", code="no_method")
    out = _empty()
    for h in HEADS:
        out[h]["tax"], out[h]["interest"] = _up(n["should"][h]), _up(n["interest"][h])
    return out


def total_of(breakup: dict) -> Decimal:
    return sum((Decimal(str(v or 0)) for of in breakup.values() for v in of.values()), ZERO)


def _read(given: dict) -> dict:
    """A breakup as it was typed: whole rupees, nothing below zero, only heads and kinds that exist."""
    out = _empty()
    for h, of in (given or {}).items():
        if h not in HEADS or not isinstance(of, dict):
            raise BusinessRuleError(f"'{h}' is not a head of a challan.")
        for part, value in of.items():
            if part not in PARTS:
                raise BusinessRuleError(f"'{part}' is not a kind of payment.")
            n = entries._number(value, f"{figures.NAMES[h]}, {SAID[part]}")
            if n < 0 or n != n.to_integral_value():
                raise BusinessRuleError(f"{figures.NAMES[h]}, {SAID[part]}: whole rupees, not below 0.")
            out[h][part] = n
    return out


def _stored(breakup: dict) -> dict:
    return {h: {p: f"{v:f}" for p, v in of.items() if v} for h, of in breakup.items() if any(of.values())}


def draft(reg: GstRegistration, data: dict) -> dict:
    """What a challan would be for, without making it: {ret} or {on: a day of the month under QRMP}."""
    ret, payment, period = _target(reg, data, make=False)
    breakup = for_return(ret) if ret else for_month(reg, period, payment)
    return {"kind": GstChallan.PMT06, "for": str(ret) if ret else f"PMT-06 {period.label}", "period": period.label, "matrix": matrix(breakup), "total": total_of(breakup),
            "note": "Nothing is to be paid in cash: the ledgers cover it." if not total_of(breakup) else ""}


def _target(reg: GstRegistration, data: dict, make: bool):
    from . import screens
    if data.get("ret"):
        ret = GstReturn.objects.filter(pk=data["ret"], registration=reg).first()
        if ret is None or ret.form not in ("GSTR3B", "GSTR9"):
            raise BusinessRuleError("A challan for a return is for GSTR-3B, where tax is paid, or for the late fee of GSTR-9.")
        return ret, None, ret.period
    if data.get("on"):
        month, payment = screens.payment_for(reg, entries._day(data["on"], "On"), make=make)
        return None, payment, month
    raise BusinessRuleError("Say what the challan is for: a GSTR-3B, or a month under QRMP.")


@transaction.atomic
def make(reg: GstRegistration, user, data: dict) -> GstChallan:
    """{kind: PMT06, ret | on, breakup?} or {kind: DRC03, cause, on, span, breakup, note}. Without a breakup it is the
    one worked out from the return."""
    kind = data.get("kind") or GstChallan.PMT06
    given = _read(data["breakup"]) if data.get("breakup") else None
    if kind == GstChallan.DRC03:
        cause = str(data.get("cause") or "")
        if cause not in dict(GstChallan.CAUSES):
            raise BusinessRuleError("Cause of payment: choose from the list.")
        span = data.get("span") if data.get("span") in (MONTH, QUARTER, YEAR) else MONTH
        period = Period.containing(span, entries._day(data.get("on"), "Period"))
        if period.start > timezone.localdate():
            raise BusinessRuleError("Period: not in the future.")
        if given is None or not total_of(given):
            raise BusinessRuleError("Enter what is paid, under its head and its kind: tax, interest, penalty.")
        ret, payment, breakup = None, None, given
    elif kind == GstChallan.PMT06:
        ret, payment, period = _target(reg, data, make=True)
        if ret is not None and (ret.filed_on or ret.set_off_at):
            raise BusinessRuleError(f"{ret} is {'filed' if ret.filed_on else 'set off'} already.")
        breakup = given or (for_return(ret) if ret else for_month(reg, period, payment))
        if not total_of(breakup):
            raise BusinessRuleError("Nothing is to be paid in cash: the ledgers cover it.", code="nothing")
        open_one = GstChallan.objects.filter(registration=reg, ret=ret, payment=payment, kind=kind, paid_on=None).first()
        if open_one:
            raise BusinessRuleError(f"There is a challan for this already that is not entered as paid (Rs {rules.rupees(open_one.total)}). Enter its payment, or delete it first.", code="open_challan", details={"challan": open_one.id})
        cause = ""
    else:
        raise BusinessRuleError("PMT-06 or DRC-03.")
    return GstChallan.objects.create(firm=reg.firm, registration=reg, ret=ret, payment=payment, kind=kind, cause=cause, period_type=period.type, period_start=period.start, period_end=period.end, breakup=_stored(breakup),
                                     total=total_of(breakup), note=entries.writable(data.get("note") or "").strip()[:300])


@transaction.atomic
def paid(challan: GstChallan, data: dict) -> GstChallan:
    """The challan as the portal returned it: {cpin, bsr_code, paid_on, serial_no, paid_amount, reference}."""
    c = GstChallan.objects.select_for_update().get(pk=challan.pk)
    if c.ret_id and c.ret.filed_on:
        raise BusinessRuleError(f"{c.ret} is filed: its payments are not changed any more.")
    text = lambda name: entries.writable(data.get(name) or "").strip().upper()  # noqa: E731
    size = lambda name: GstChallan._meta.get_field(name).max_length  # noqa: E731
    cpin, bank, serial = text("cpin"), text("bsr_code"), text("serial_no")
    if not (cpin.isdigit() and len(cpin) == size("cpin")):
        raise BusinessRuleError(f"CPIN: the {size('cpin')} digits the portal gave the challan.")
    if not bank.isalnum() or len(bank) > size("bsr_code"):
        raise BusinessRuleError("BSR code: the code of the bank or branch that took the payment, letters and digits.")
    if not serial.isalnum() or len(serial) > size("serial_no"):
        raise BusinessRuleError("Challan serial number (CIN): the number the bank gave the payment, letters and digits.")
    day = entries._day(data.get("paid_on"), "Date of deposit")
    if day > timezone.localdate():
        raise BusinessRuleError("Date of deposit: not in the future.")
    amount = entries._number(data.get("paid_amount"), "Amount")
    if amount != c.total:
        raise BusinessRuleError(f"Amount: this challan was made for Rs {rules.rupees(c.total)}, the portal's is for Rs {rules.rupees(amount)}. The split by head would not be that of the payment: delete this challan and make one for what was paid.", code="other_amount")
    c.cpin, c.bsr_code, c.serial_no, c.paid_on, c.paid_amount, c.reference = cpin, bank, serial, day, amount, text("reference")[:size("reference")]
    c.save()
    if c.payment_id:  # the month under QRMP: its 'Paid' row and the day are those of the challan
        month = c.payment.period
        for h in HEADS:
            figures._put({"payment": c.payment}, f"paid.{h}", {"said": figures.NAMES[h], "whole": True, "low": 0}, c.amount(h, "tax"))
        figures.record_payment(c.registration, month, c.payment, {"paid_on": day.isoformat(), "challan_no": cpin})
    audit_event(c, "gst_challan_paid", f"{c.get_kind_display()} {c.period.label}: Rs {rules.rupees(amount)} deposited on {day:%d-%m-%Y}, CPIN {cpin}, CIN {serial}")
    return c


@transaction.atomic
def remove(challan: GstChallan):
    """One that was made and not paid. A record of it is kept, as of everything that is deleted."""
    if challan.paid_on:
        raise BusinessRuleError("This challan is entered as paid. A payment is not deleted.")
    kept.keep(challan.registration, GstKeptFile.CHALLAN, f"Challan deleted before payment: {challan.get_kind_display()} {challan.period.label}, Rs {rules.rupees(challan.total)}", challan.ret, message="Deleted before it was paid.",
              columns=["", *(figures.NAMES[h] for h in HEADS), "Total"], rows=[[r["label"], *(kept._plain(r[h]) for h in HEADS), kept._plain(r["total"])] for r in matrix(challan.breakup)["rows"]])
    challan.delete()


# ---------------------------------------------------------------- as the screens get them

def matrix(breakup: dict) -> dict:
    """Kinds of payment down, heads across, as the portal's challan has them."""
    number = lambda h, p: Decimal(str((breakup.get(h) or {}).get(p) or 0))  # noqa: E731
    rows = [{"code": p, "label": said, **{h: number(h, p) for h in HEADS}, "total": sum((number(h, p) for h in HEADS), ZERO)} for p, said in GstChallan.PARTS]
    return {"heads": [{"name": h, "label": figures.NAMES[h]} for h in HEADS], "rows": rows, "total": {**{h: sum((r[h] for r in rows), ZERO) for h in HEADS}, "total": sum((r["total"] for r in rows), ZERO)}}


def as_json(c: GstChallan) -> dict:
    return {"id": c.id, "kind": c.kind, "kind_label": c.get_kind_display(), "cause": c.cause, "cause_label": c.get_cause_display() if c.cause else "", "period": c.period.label, "on": c.period_end, "return": c.ret_id,
            "for": str(c.ret) if c.ret_id else f"PMT-06 {c.period.label}" if c.payment_id else f"DRC-03 {c.period.label}", "matrix": matrix(c.breakup), "total": c.total, "note": c.note, "made_at": c.created_at,
            "made_by": c.created_by.username if c.created_by_id else "", "is_paid": c.paid_on is not None, "paid_on": c.paid_on, "cpin": c.cpin, "bsr_code": c.bsr_code, "serial_no": c.serial_no, "paid_amount": c.paid_amount, "reference": c.reference,
            "can_delete": c.paid_on is None}


def listing(reg: GstRegistration, ret: GstReturn | None = None) -> dict:
    found = GstChallan.objects.filter(registration=reg).select_related("ret", "payment", "created_by")
    found = found.filter(ret=ret) if ret is not None else found
    return {"challans": [as_json(c) for c in found[:200]], "causes": [{"value": v, "label": said} for v, said in GstChallan.CAUSES], "spans": [{"value": MONTH, "label": "Month"}, {"value": QUARTER, "label": "Quarter"}, {"value": YEAR, "label": "Financial year"}],
            "forms": {"PMT06": FORM_NAMES["PMT06"], "DRC03": "DRC-03"}, "parts": [{"value": p, "label": said} for p, said in GstChallan.PARTS], "heads": [{"name": h, "label": figures.NAMES[h]} for h in HEADS]}
