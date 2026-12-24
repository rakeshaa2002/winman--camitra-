"""
Tax to be paid, component by component, and the paid challan that comes back.

A payment under the wrong component does not clear the demand, so a challan carries tax, surcharge, cess, interest u/s 234A,
234B and 234C and the fee each by itself. All of them stand on the sheet; this file only hands them over:

  self-assessment  the sheet's own balance: interest and fee as they are, the balance tax in the proportion of the year's tax,
                   surcharge and cess. What was already paid is taken off in the order of the Explanation to s.140A(1): fee
                   first, then interest, then tax. The rounding u/s 288B goes into the tax.
  advance          what an instalment is short of, in the proportion of that instalment's tax, surcharge and cess
  regular          a demand, by the breakup of the order where it gives one

When the paid challan is recorded its BSR code, date, serial number and amount go into the form behind "Self-assessment tax
paid" or "Advance Tax", so the figure in the return is the figure that was paid. Tax is paid once the figures are final, so
this is allowed on an approved return too; on a filed one nothing changes any more, except a demand.
"""
from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from apps.computation import schedule_registry
from apps.computation.models import ComputationRow, ScheduleData, SheetNode
from apps.core import clock, statuses
from apps.core.ay import previous_year_end
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.taxrules.services import round_288b

from .models import CHALLAN_KINDS, Challan, Intimation

ZERO = Decimal(0)
COMPONENTS = [("tax", "Tax"), ("surcharge", "Surcharge"), ("cess", "Health and education cess"), ("234A", "Interest u/s 234A"), ("234B", "Interest u/s 234B"),
              ("234C", "Interest u/s 234C"), ("234F", "Fee u/s 234F"), ("234-I", "Fee u/s 234-I"), ("220(2)", "Interest u/s 220(2)"), ("other", "Others")]
BOX = {"tax": "Tax", "surcharge": "Surcharge", "cess": "Cess", "234F": "Others", "234-I": "Others", "other": "Others"}  # the box on the portal; the rest go in Interest
FIRST_PAID = ("234F", "234-I", "234A", "234B", "234C")  # Explanation to s.140A(1): fee, then interest, then tax
MINOR_HEADS = {"advance": ("100", "Advance tax"), "self_assessment": ("300", "Self-assessment tax"), "regular": ("400", "Tax on regular assessment")}
QUARTERS = {"jun": "15 June", "sep": "15 September", "dec": "15 December", "mar": "15 March"}
PAID_INTO = {"self_assessment": ("sa_tax", "challans"), "advance": ("advance_tax", "items")}


def _rupees(v) -> Decimal:
    return Decimal(v).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def _shared(tax: Decimal, of: dict) -> dict:
    """An amount of tax in the proportion of tax, surcharge and cess; the tax takes the rounding."""
    whole = sum(of.values(), ZERO)
    if tax <= 0:
        return {"tax": ZERO, "surcharge": ZERO, "cess": ZERO}
    out = {k: _rupees(tax * of[k] / whole) if whole > 0 else ZERO for k in ("surcharge", "cess")}
    return {"tax": _rupees(tax) - sum(out.values()), **out}


def _fit(parts: dict, amount: Decimal) -> dict:
    """The parts, made to add up to the amount payable: the difference is the rounding to ten rupees."""
    gap = amount - sum(parts.values(), ZERO)
    biggest = "tax" if parts.get("tax", ZERO) + gap > 0 else max(parts, key=parts.get)
    return {k: v for k, v in {**parts, biggest: parts[biggest] + gap}.items() if v}


def self_assessment(engine, result) -> dict | None:
    """The components of the balance payable, or None if nothing is payable."""
    t = result.total
    payable = t("balance_payable")
    if payable <= 0:
        return None
    due = {"234F": t("fee_234f"), "234-I": t("fee_234i"), "234A": t("interest_234a"), "234B": t("interest_234b"), "234C": t("interest_234c")}
    credit = t("sa_tax") + max(-t("balance_tax"), ZERO)  # paid already, or prepaid beyond the tax
    left = {}
    for k in FIRST_PAID:
        used = min(credit, due[k])
        left[k], credit = _rupees(due[k] - used), credit - used
    tax = max(t("balance_tax"), ZERO) - credit
    parts = {**_shared(tax, {"tax": t("tax_after_rebate"), "surcharge": t("surcharge"), "cess": t("cess")}), **left}
    exact = t("net_tax_payable") - t("sa_tax")
    if round_288b(exact - payable):  # a balance ending in 5 is rounded up, and paying that would leave a refund of ten rupees
        payable = _rupees(exact)
    return _fit(parts, payable)


def advance(engine, quarter: str) -> dict | None:
    """The components of what an instalment is still short of."""
    c = next((c for c in engine.instalments.columns if c.key == quarter), None)
    if c is None or engine.instalments.none_due or c.shortfall <= 0:
        return None
    amount = _rupees(c.shortfall)
    tax = c.parts["normal"] + c.parts["special"] - c.parts["rebate"]
    return _fit(_shared(amount, {"tax": tax, "surcharge": c.parts["surcharge"], "cess": c.parts["cess"]}), amount)


def demand_left(order: Intimation) -> Decimal:
    return order.amount - sum((c.paid_amount for c in order.challans.filter(status="paid")), ZERO)


def offers(comp, engine, result, today: dt.date | None = None) -> dict:
    """What "Pay this" offers on the sheet: the balance, and the advance tax instalments of the year while it runs."""
    today = today or clock.today()
    if comp.status == "filed" or engine.instalments is None:
        return {"self_assessment": None, "advance": [], "advance_note": ""}
    over = today > previous_year_end(comp.ay)
    parts = self_assessment(engine, result)
    rows = [] if over else [{"quarter": q, "label": words, "due_on": engine.instalment_date(q).isoformat(), "amount": str(sum(a.values()))} for q, words in QUARTERS.items() if (a := advance(engine, q))]
    return {"self_assessment": {"amount": str(sum(parts.values()))} if parts else None, "advance": rows,
            "advance_note": f"Advance tax for A.Y. {comp.ay} could be paid up to {previous_year_end(comp.ay):%d-%m-%Y}. What is paid now is self-assessment tax." if over else ""}


@transaction.atomic
def prepare(comp, kind: str, quarter: str = "", demand_id=None, today: dt.date | None = None) -> Challan:
    from apps.computation.engine import Engine
    today = today or clock.today()
    if kind not in MINOR_HEADS:
        raise BusinessRuleError(f"Unknown kind of challan '{kind}'.")
    more: dict = {}
    if kind == "regular":
        order = Intimation.objects.filter(pk=demand_id or 0, computation=comp).first()
        if order is None:
            raise BusinessRuleError("Say which demand is to be paid.")
        left = demand_left(order)
        if left <= 0:
            raise BusinessRuleError("There is nothing left to pay on this order.")
        given = {k: Decimal(str(v)) for k, v in order.parts.items() if Decimal(str(v or 0))}
        parts = given if sum(given.values(), ZERO) == left else {"tax": left}
        more["demand"] = order
    else:
        if comp.status == "filed":
            raise BusinessRuleError("This return is filed. What the department still asks for is paid as a demand.", code="filed")
        engine = Engine(comp)
        result = engine.run()
        if kind == "advance":
            if today > previous_year_end(comp.ay):
                raise BusinessRuleError(offers(comp, engine, result, today)["advance_note"])
            parts, more["quarter"] = advance(engine, quarter), quarter
        else:
            parts, more["worked_to"] = self_assessment(engine, result), engine.filing_date()
        if not parts:
            raise BusinessRuleError("There is nothing to pay.")
    stored = {k: str(v) for k, v in parts.items()}
    for earlier in Challan.objects.filter(computation=comp, kind=kind, quarter=more.get("quarter", ""), demand=more.get("demand"), status="prepared"):
        if earlier.parts == stored:
            return earlier  # nothing changed: the one already prepared, perhaps with its CRN, is still right
        cancel(earlier)
    return Challan.objects.create(computation=comp, kind=kind, parts=stored, amount=sum(parts.values(), ZERO), **more)


@transaction.atomic
def record_paid(comp, challan: Challan, data: dict, user=None) -> Challan:
    """The challan that came back from the bank or the portal. It fills the taxes-paid row by itself."""
    from apps.computation import services
    if challan.status != "prepared":
        raise BusinessRuleError(f"This challan is already {challan.get_status_display().lower()}.")
    bsr, number, day = str(data.get("bsr_code") or "").strip().upper(), str(data.get("serial_no") or "").strip(), services.parse_date(data.get("deposited_on"), "Date of deposit")
    amount = services.parse_amount(data.get("amount"))
    if not (len(bsr) == 7 and bsr[:3].isdigit() and bsr.isalnum()):
        raise BusinessRuleError("The BSR code has 7 characters, the first three of them digits.")
    if not (number.isdigit() and 0 < len(number) <= 5):
        raise BusinessRuleError("The challan serial number has up to 5 digits.")
    if day is None or day > clock.today():
        raise BusinessRuleError("Enter the date of deposit. It cannot be in the future.")
    if amount is None or amount <= 0:
        raise BusinessRuleError("Enter the amount paid.")
    if Challan.objects.filter(computation=comp, status="paid", bsr_code=bsr, deposited_on=day, serial_no=number).exists():
        raise BusinessRuleError("This challan is already recorded.")
    if challan.kind == "advance" and day > previous_year_end(comp.ay):
        raise BusinessRuleError(f"A payment after {previous_year_end(comp.ay):%d-%m-%Y} is self-assessment tax, not advance tax.")
    if challan.kind == "self_assessment" and day <= previous_year_end(comp.ay):
        raise BusinessRuleError(f"A payment up to {previous_year_end(comp.ay):%d-%m-%Y} is advance tax, not self-assessment tax.")
    challan.bsr_code, challan.deposited_on, challan.serial_no, challan.paid_amount, challan.status = bsr, day, number, amount, "paid"
    challan.crn = str(data.get("crn") or challan.crn).strip()[:20]
    challan.save()
    if challan.kind == "regular":
        from . import postfiling
        postfiling.demand_paid(challan, user)
    else:
        _into_the_return(comp, challan)
        audit_event(comp, "challan", f"{challan.get_kind_display()} of {amount:,.0f} paid on {day:%d-%m-%Y}, BSR {bsr}, serial {number}: put into the return")
    return challan


def _into_the_return(comp, challan: Challan):
    from apps.computation import services
    if comp.status == "filed":
        raise BusinessRuleError("This return is filed; its figures do not change any more.", code="filed")
    key, table = PAID_INTO[challan.kind]
    node = SheetNode.objects.get(ay=comp.ay, key=key)
    row = ComputationRow.objects.filter(computation=comp, sheet_node=node, parent_row=None).first() or ComputationRow.objects.create(computation=comp, sheet_node=node, instance_no=1)
    sd = ScheduleData.objects.filter(row=row).first()
    if sd is None and row.value:
        raise BusinessRuleError(f"'{node.label}' holds {row.value:,.0f} typed without its challans. Open it, enter the challan of that amount, and record this one again.")
    sched = schedule_registry.get(node.schedule_code)
    data = sched.to_json(sched.clean(sd.data if sd else {}))
    entry = {"date": challan.deposited_on.isoformat(), "bsr": challan.bsr_code, "serial": challan.serial_no, "amount": str(challan.paid_amount)}
    if any(all(str(x.get(k) or "") == entry[k] for k in ("date", "bsr", "serial")) for x in data[table]):
        raise BusinessRuleError(f"This challan is already entered under '{node.label}'.")
    if challan.kind == "advance":
        entry["kind"] = next((q for q in QUARTERS if challan.deposited_on <= _due(comp, q)), "mar")
    services.save_schedule(comp, row, {**data, table: [*data[table], entry]}, source="CHLN", after_approval=True)


def _due(comp, quarter) -> dt.date:
    from apps.computation.engine import Engine
    return Engine(comp).instalment_date(quarter)


def cancel(challan: Challan) -> Challan:
    if challan.status != "prepared":
        raise BusinessRuleError("Only a challan that is not paid yet can be cancelled.")
    challan.status = "cancelled"
    challan.save()
    return challan


def set_crn(challan: Challan, crn: str) -> Challan:
    crn = str(crn or "").strip()
    if challan.status != "prepared" or crn and not (crn.isalnum() and len(crn) <= 20):
        raise BusinessRuleError("The challan reference number (CRN) has up to 20 letters and digits, and belongs to a challan not paid yet.")
    challan.crn = crn
    challan.save()
    return challan


def payload(challan: Challan) -> dict:
    comp, client = challan.computation, challan.computation.client
    company = comp.assessee_status in (statuses.DOMESTIC_CO, statuses.FOREIGN_CO)
    code, minor = MINOR_HEADS[challan.kind]
    parts = [{"key": k, "label": label, "box": BOX.get(k, "Interest"), "amount": challan.parts[k]} for k, label in COMPONENTS if k in challan.parts]
    boxes: dict = {}
    for p in parts:
        boxes[p["box"]] = boxes.get(p["box"], ZERO) + Decimal(p["amount"])
    return {
        "id": challan.id, "computation_id": comp.id, "kind": challan.kind, "kind_label": dict(CHALLAN_KINDS)[challan.kind], "status": challan.status, "status_label": challan.get_status_display(),
        "name": client.name, "pan": client.pan, "address": client.address, "ay": comp.ay, "major_head": "0020" if company else "0021",
        "major_label": "Income tax on companies" if company else "Income tax other than companies", "minor_head": code, "minor_label": minor,
        "quarter": challan.quarter, "quarter_label": QUARTERS.get(challan.quarter, ""), "parts": parts, "boxes": [{"label": k, "amount": str(v)} for k, v in boxes.items()],
        "amount": str(challan.amount), "in_words": in_words(int(challan.amount)), "worked_to": challan.worked_to.isoformat() if challan.worked_to else None,
        "demand": {"id": challan.demand_id, "reference": challan.demand.demand_reference, "dated": challan.demand.dated.isoformat()} if challan.demand_id else None,
        "crn": challan.crn, "bsr_code": challan.bsr_code, "deposited_on": challan.deposited_on.isoformat() if challan.deposited_on else None, "serial_no": challan.serial_no,
        "paid_amount": str(challan.paid_amount) if challan.paid_amount is not None else None, "prepared_on": challan.created_at.date().isoformat(),
    }


ONES = ("", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def in_words(n: int) -> str:
    """1,23,456 -> "Rupees one lakh twenty-three thousand four hundred fifty-six only"."""
    def small(x):
        return ONES[x] if x < 20 else TENS[x // 10] + (f"-{ONES[x % 10]}" if x % 10 else "")

    def words(x):
        out = []
        for size, name in ((10 ** 7, "crore"), (10 ** 5, "lakh"), (1000, "thousand"), (100, "hundred")):
            if x >= size:
                out.append(f"{words(x // size)} {name}")
                x %= size
        return " ".join(out + ([small(x)] if x else []))
    return f"Rupees {words(n) or 'zero'} only"
