"""
The forms with fixed rows: GSTR-3B, CMP-08, the outward side of GSTR-4, and PMT-06.

Each form is built from one Sheet. It knows what was typed (GstFigure), what the portal sent (GstCell), and what is worked
out here; and it notes every place where something can be typed, so that the form itself is the only list of them. A figure
that is worked out can often be typed over (`suggested`); blank brings it back.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import entries, forms, history, reconcile, rules, setoff, sums
from .models import WHITE, GstCellRule, GstChallan, GstFigure, GstInterState, GstInward, GstPayment, GstRegistration, GstReturn
from .periods import MONTH, QUARTER, Period
from .setoff import USES, rupee
from .sums import HEADS, ZERO

NAMES = {"value": "Taxable value", "igst": "IGST", "cgst": "Central Tax", "sgst": "State Tax", "cess": "Cess"}
TWIN = {"cgst": "sgst", "sgst": "cgst"}
WHOLE = "Whole rupees only. Decimals are allowed for interest only."


class Sheet:
    def __init__(self, ret: GstReturn | None = None, payment: GstPayment | None = None):
        self.ret, self.payment = ret, payment
        owner = {"ret": ret} if ret else {"payment": payment}
        there = (ret or payment) is not None and (ret or payment).pk
        self.typed = dict(GstFigure.objects.filter(**owner).values_list("key", "value")) if there else {}
        self.portal = {c.key: c for c in ret.cells.select_related("converted_by")} if ret else {}
        self.locked = bool(ret and ret.lock())
        self.inputs: dict[str, dict] = {}

    def number(self, key: str, suggested: Decimal | None = None) -> Decimal:
        if key in self.portal:
            return self.portal[key].value
        return self.typed[key] if key in self.typed else suggested or ZERO

    def cell(self, key: str, said: str, suggested: Decimal | None = None, whole=False, low: int | None = None, twin="", from_="") -> dict:
        """A place to type in. suggested: what is worked out for it; whole: no paise; low: nothing below; twin: the equal half."""
        self.inputs[key] = {"said": said, "whole": whole, "low": low, "twin": twin}
        if key in self.portal:
            c = self.portal[key]
            return {**entries.cell_json(self.ret, c, self.locked), "portal": True}
        over = suggested is not None and key in self.typed and self.typed[key] != suggested
        return {"key": key, "value": self.number(key, suggested) if key in self.typed or suggested is not None else None, "editable": not self.locked, "shade": WHITE, "worked_out": suggested is not None and not over, "typed_over": over,
                "suggested": suggested, "from": from_ if suggested is not None else ""}

    def row(self, key: str, said: str, columns, suggested: dict | None = None, **more) -> dict:
        twins = more.pop("twins", False)
        return {"key": key, "label": said, "cells": {c: self.cell(f"{key}.{c}", f"{said}, {NAMES[c]}", None if suggested is None else suggested.get(c, ZERO), twin=f"{key}.{TWIN[c]}" if twins and c in TWIN else "", **more) for c in columns}}

    def heads(self, key: str, suggested: dict | None = None) -> dict:
        return {h: self.number(f"{key}.{h}", None if suggested is None else suggested.get(h, ZERO)) for h in HEADS}


def shown(key: str, said: str, values: dict, kind="computed", note="") -> dict:
    return {"key": key, "label": said, "kind": kind, "note": note, "cells": {c: {"value": v, "editable": False} for c, v in values.items()}}


def heading(said: str) -> dict:
    return {"key": said, "label": said, "kind": "heading", "cells": {}}


def _columns(names) -> list[dict]:
    needs = {"igst": "show_igst", "cess": "show_cess"}
    return [{"name": n, "label": NAMES[n], "needs": needs.get(n, "")} for n in names]


def _block(rows, columns=sums.VALUES, title="", ref="", notes=()) -> dict:
    return {"title": title, "ref": ref, "columns": _columns(columns), "rows": rows, "notes": [n for n in notes if n]}


def _add(*of: dict) -> dict:
    return {h: sum((x.get(h, ZERO) for x in of), ZERO) for h in of[0]}


# ---------------------------------------------------------------- GSTR-3B

NETTING = "Total Taxable Value = Invoices + Debit notes - Credit notes + Advances received (invoices not issued in the same month) - Advances adjusted earlier against invoices."
ECO = "Supplies through E-commerce operator u/s 9(5)*"
OUT_ROWS = [("3.1(a)", "Outward taxable supplies (other than below)", sums.VALUES), ("3.1(b)", "Exports / SEZ supply (zero rated)", ("value", "igst", "cess")), ("3.1(c)", "Nil Rated / Exempted", ("value",)),
            ("3.1(e)", "Non-GST outward supplies", ("value",)), ("3.1.1(ii)", ECO, ("value",))]
FROM_SALES = ("3.1(a)", "3.1(b)", "3.1(c)", "3.1(e)")
INWARD_RC = "3.1(d)"


def sales_of(ret: GstReturn) -> GstReturn | None:
    """The GSTR-1 for the same period."""
    return ret.registration.returns.filter(form="GSTR1", period_start=ret.period_start, period_end=ret.period_end).first()


def sales_sources(ret: GstReturn) -> list[GstReturn]:
    """The GSTR-1 and, for a quarter, the invoices furnished in its first months that are not in it again."""
    first = sales_of(ret)
    before = ret.registration.returns.filter(form="IFF", period_start__gte=ret.period_start, period_end__lte=ret.period_end, filed_on__isnull=False)
    return [*([first] if first else []), *before]


def why_no_autofill(ret: GstReturn) -> str:
    """Drafts never go from one return into another: only a GSTR-1 that was filed can fill GSTR-3B."""
    first = sales_of(ret)
    if first is None or first.filed_on is None:
        return f"GSTR-1 {ret.period.label} is not filed yet. Only a filed GSTR-1 fills this return."
    return ""


def correction_of(ret: GstReturn) -> GstReturn | None:
    """The GSTR-1A for the same period."""
    return ret.registration.returns.filter(form="GSTR1A", period_start=ret.period_start, period_end=ret.period_end).first()


def autofill_note(ret: GstReturn) -> str:
    return "(adjust GSTR-1A details manually)" if correction_of(ret) else ""


def correction_note(ret: GstReturn) -> str:
    """By how much GSTR-1A changes the sales of the period, row by row: what has to be adjusted by hand."""
    one = correction_of(ret)
    changes = sums.outward([one], clamp=False) if one else {}
    said = [f"{key}: {', '.join(f'{NAMES[c]} {chr(43) if v > 0 else chr(8722)} Rs {rules.rupees(abs(v))}' for c, v in changes[key].items() if v)}" for key in FROM_SALES if key in changes and any(changes[key].values())]
    if not said:
        return ""
    return f"{one}{'' if one.filed_on else ' (not filed yet)'} changes the sales of this period by {'; '.join(said)}. The auto-fill here takes GSTR-1 only: adjust the rows above by it, so that they agree with the portal."


def _from_sales(ret) -> dict | None:
    return sums.outward(sales_sources(ret)) if ret.autofill else None


def _fixed_note(ret, cells: str) -> str:
    """From when on the portal lets nobody change these rows."""
    rule = GstCellRule.objects.filter(form=ret.form, cells=cells, valid_from__lte=ret.period_end).order_by("-valid_from").first()
    return rule.reason if rule and (rule.valid_to is None or rule.valid_to >= ret.period_end) else ""


def outward_values(sheet: Sheet, filled: dict | None) -> dict[str, dict]:
    out = {}
    for key, _, columns in OUT_ROWS:
        given = filled[key] if filled and key in FROM_SALES else None
        out[key] = {c: sheet.number(f"{key}.{c}", None if given is None else given.get(c, ZERO)) if c in columns else ZERO for c in sums.VALUES}
    out[INWARD_RC] = {c: sheet.number(f"{INWARD_RC}.{c}") for c in sums.VALUES}
    return out


def outward(sheet: Sheet) -> list[dict]:
    ret = sheet.ret
    filled = _from_sales(ret)
    rows = [{**sheet.row(key, said, columns, filled[key] if filled and key in FROM_SALES else None, from_="GSTR-1", twins=True), "ref": key} for key, said, columns in OUT_ROWS]
    held = outward_values(sheet, filled)
    rows.append(shown("total", "Total", {c: sum((held[k][c] for k, _, _ in OUT_ROWS), ZERO) for c in sums.VALUES}, "total"))
    rows.append({**sheet.row(INWARD_RC, "Inward supplies with reverse charge", sums.VALUES, twins=True), "ref": INWARD_RC})
    return [_block(rows, notes=("* where tax is paid by the E-commerce operator", NETTING, correction_note(ret), _fixed_note(ret, "3.1"),
                                filled and "Sales with reverse charge come over with their value only: the customer pays that tax. The row u/s 9(5) is not in GSTR-1 here and is typed."))]


ITC_AVAILABLE = [("4(A)(1)", "Import of Goods", ("igst", "cess")), ("4(A)(2)", "Import of Services", ("igst", "cess")), ("4(A)(3)", "Other inward supplies liable to reverse charge", HEADS), ("4(A)(4)", "ISD credits", HEADS), ("4(A)(5)", "Others", HEADS)]
ITC_REVERSED = [("4(B)(1)a", "Partly used for taxable supplies (CGST Rules 42 & 43)", HEADS), ("4(B)(1)b", "ITC not available u/s 17(5) / CGST Rule 38", HEADS), ("4(B)(2)", "Others", HEADS)]
ITC_OTHER = [("4(D)(1)", "ITC reversed earlier - reclaimed now", HEADS), ("4(D)(2)", "Ineligible ITC u/s 16(4) & ITC restricted due to State mismatch", HEADS)]


RECONCILED = "Net ITC Available (after reconciliation)"


def suggested_itc(ret: GstReturn) -> dict[str, dict]:
    """The lines of 4(A) as the completed reconciliation gives them; the others are typed."""
    result = reconcile.result_for(ret)
    return result["lines"] if result else {}


def itc_values(sheet: Sheet) -> tuple[dict, dict]:
    given = suggested_itc(sheet.ret)
    available, reversed_ = (_add(*(sheet.heads(k, given.get(k)) for k, _, _ in of)) for of in (ITC_AVAILABLE, ITC_REVERSED))
    return available, reversed_


def itc_net(sheet: Sheet) -> dict:
    available, reversed_ = itc_values(sheet)
    return {h: available[h] - reversed_[h] for h in HEADS}


def itc(sheet: Sheet) -> list[dict]:
    available, reversed_ = itc_values(sheet)
    given = suggested_itc(sheet.ret)
    line = lambda of: [{**sheet.row(key, said, columns, given.get(key), from_="the reconciliation with GSTR-2B"), "ref": key.rstrip("ab")} for key, said, columns in of]  # noqa: E731
    return [_block([heading("ITC available"), *line(ITC_AVAILABLE), shown("4(A)", "Total", available, "sub"), heading("ITC Reversed"), *line(ITC_REVERSED), shown("4(B)", "Total", reversed_, "sub"),
                    {**shown("4(C)", "Net ITC Available", itc_net(sheet), "total"), "ref": "4(C)"}, heading("Other Details"), *line(ITC_OTHER),
                    _reconciled(sheet.ret)], HEADS,
                   notes=("ITC reclaimed now is also part of 'Others' under ITC available. The row under Other Details only tells the portal how much of it is.",))]


def _reconciled(ret: GstReturn) -> dict:
    """The result of the reconciliation. It says itself where it comes from."""
    result, period = reconcile.result_for(ret), ret.period
    if result is None:
        begun = reconcile.find(ret.registration, period)
        why = "is not completed yet" if begun else "has not been done yet"
        return {**shown("reconciled", RECONCILED, dict.fromkeys(HEADS), note=f"Comes from GSTR-2B vs Books of {period.label}, which {why}. Until then the net ITC above is what was typed."), "go": "reconcile"}
    recon, there = result["recon"], reconcile.fetched(ret.registration, period)
    made = f"GSTR-2B fetched on {timezone.localtime(there['at']):%d-%m-%Y}" if there else "GSTR-2B"
    note = f"ITC in Books rows and in 2B only rows. Completed on {timezone.localtime(recon.completed_at):%d-%m-%Y}{f' by {recon.completed_by.username}' if recon.completed_by_id else ''}; it changes when the reconciliation changes."
    if result["unanswered_books"]:
        note += f" Includes {result['unanswered_books']} row{'s' if result['unanswered_books'] != 1 else ''} of the books where 'ITC Availability' is not updated."
    return {**shown("reconciled", f"{RECONCILED}: GSTR-2B vs Books, {period.label}, {made}", result["total"], "sub", note), "go": "reconcile"}


EXEMPT_INWARD = [("5(1)", "From a supplier under composition scheme, Exempt and Nil rated supply"), ("5(2)", "Non GST supply")]


def exempt_inward(sheet: Sheet) -> list[dict]:
    rows = [{"key": key, "label": said, "cells": {c: sheet.cell(f"{key}.{c}", f"{said}, {name}", low=0) for c, name in (("inter", "Inter-State"), ("intra", "Within State"))}} for key, said in EXEMPT_INWARD]
    return [{"title": "", "ref": "5", "columns": [{"name": "inter", "label": "Inter-State supplies"}, {"name": "intra", "label": "Within State supplies"}], "rows": rows, "notes": []}]


def inter_state(ret: GstReturn) -> list[dict] | None:
    """Rows of table 3.2 as the filed GSTR-1 gives them; None: they are typed."""
    filled = _from_sales(ret)
    if filled is None:
        return None
    return [{"place_of_supply": s, "taxable_value": of["value"], "igst": of["igst"]} for s, of in sorted(filled["states"].items())]


def paid_before(ret: GstReturn) -> list[GstPayment]:
    """The payments (PMT-06) for the first months of a quarter: they lie in the cash ledger."""
    return list(ret.registration.payments.filter(period_start__gte=ret.period_start, period_end__lte=ret.period_end, paid_on__isnull=False)) if ret.period_type == QUARTER else []


def deposits(payments) -> dict:
    out = dict.fromkeys(HEADS, ZERO)
    for f in GstFigure.objects.filter(payment__in=payments, key__startswith="paid."):
        out[f.key.partition(".")[2]] += f.value
    return out


def pay_day(ret: GstReturn) -> dt.date | None:
    """The day the interest runs to: the one entered, the day it was filed, or today if the due date is over."""
    if ret.filed_on:
        return ret.filed_on
    if ret.pay_on:
        return ret.pay_on
    today = timezone.localdate()
    return today if ret.due_date and today > ret.due_date else None


def _late(ret: GstReturn) -> int:
    day = pay_day(ret)
    return max(0, (day - ret.due_date).days) if day and ret.due_date else 0


def _interest(cash: Decimal, days: int, on: dt.date) -> Decimal:
    return setoff.interest(cash, rules.value("interest_late_tax", on), days, rules.value("days_in_year", on, "INTEREST"))


def set_off(sheet: Sheet, with_months=True) -> dict:
    """The whole calculation of the set-off, as numbers. with_months: with the interest of the monthly payments of a quarter."""
    ret = sheet.ret
    held = outward_values(sheet, _from_sales(ret))
    tax = {h: rupee(max(ZERO, sum((held[k][h] for k, _, _ in OUT_ROWS), ZERO))) for h in HEADS}
    reverse = {h: rupee(max(ZERO, held[INWARD_RC][h])) for h in HEADS}
    opening, current = sheet.heads("6.open"), {h: rupee(v) for h, v in itc_net(sheet).items()}
    credit = _add(opening, current)
    best = setoff.use_credit(tax, credit)
    used = {(c, t): sheet.number(f"6.use.{c}.{t}", best[c, t]) for c, t in best}
    after = {t: tax[t] - sum((n for (_, to), n in used.items() if to == t), ZERO) for t in HEADS}
    cash_tax = _add(after, reverse)
    payments = paid_before(ret)
    before = deposits(payments)
    in_ledger = sheet.heads("6.ontime") if ret.due_date and rules.applies("no_interest_on_ledger_cash", ret.due_date) else dict.fromkeys(HEADS, ZERO)
    late = _late(ret)
    base = {h: max(ZERO, cash_tax[h] - before[h] - in_ledger[h]) for h in HEADS}
    of_months = _add(dict.fromkeys(HEADS, ZERO), *(month_values(ret.registration, p.period, p)["interest"] for p in payments if with_months))
    counted = {h: _interest(base[h], late, ret.period_end) + of_months[h] for h in HEADS}
    charged, fee = sheet.heads("6.interest", counted), sheet.heads("6.fee")
    by_challan = challans_paid(ret)
    ledger = _add(sheet.heads("6.tds"), sheet.heads("6.tcs"), sheet.heads("6.cash"), before, by_challan)
    needed = _add(cash_tax, charged, fee)
    return {"tax": tax, "reverse": reverse, "opening": opening, "current": current, "credit": credit, "best": best, "used": used, "after": after, "cash_tax": cash_tax, "before": before, "base": base, "late": late,
            "counted": counted, "of_months": sum(of_months.values()), "interest": charged, "fee": fee, "ledger": ledger, "by_challan": by_challan, "needed": needed, "from_ledger": {h: min(max(ZERO, ledger[h]), needed[h]) for h in HEADS}, "short": {h: max(ZERO, needed[h] - max(ZERO, ledger[h])) for h in HEADS},
            "left": {h: credit[h] - sum((n for (c, _), n in used.items() if c == h), ZERO) for h in HEADS}}


def challans_paid(ret: GstReturn) -> dict:
    """Cash deposited by challan for this return and entered here as paid (pay.py): it lies in the cash ledger."""
    out = dict.fromkeys(HEADS, ZERO)
    if ret.pk:
        for c in GstChallan.objects.filter(ret=ret, paid_on__isnull=False):
            for h in HEADS:
                out[h] += c.of_head(h)
    return out


CREDIT_OF = {"igst": "IGST", "cgst": "Central", "sgst": "State", "cess": "Cess"}
PLANNING = "For planning only: how much cash will be needed. It is not sent to the portal, which works out its own set-off."


def setoff_form(sheet: Sheet) -> list[dict]:
    ret, n = sheet.ret, set_off(sheet)
    whole = {"whole": True, "low": 0}
    ontime = ret.due_date and rules.applies("no_interest_on_ledger_cash", ret.due_date)
    day, rate = pay_day(ret), rules.value("interest_late_tax", ret.period_end).normalize()
    uses = [{"key": f"6.use.{c}", "label": f"{CREDIT_OF[c]} credit", "cells": {t: sheet.cell(f"6.use.{c}.{t}", f"{CREDIT_OF[c]} credit against {NAMES[t]}", n["best"][c, t], from_="the order of the law", **whole) for t in taxes}} for c, taxes in USES.items()]
    said = f"{n['late']} day{'' if n['late'] == 1 else 's'} after the due date {ret.due_date:%d-%m-%Y}, if paid on {day:%d-%m-%Y}" if n["late"] else "Not late" if day or not ret.due_date else f"Due on {ret.due_date:%d-%m-%Y}"
    rows = [
        heading("Credit"), sheet.row("6.open", "ITC Opening balance", HEADS, **whole), shown("current", "Current period ITC", n["current"], note="Net ITC Available, in whole rupees"),
        heading("Tax"), shown("tax", "Outward Tax Payable", n["tax"], "sub"),
        heading("ITC set off"), *uses,
        shown("after", "Tax Payable", n["after"], "sub", "What the credit leaves, to be paid in cash"),
        shown("reverse", "Reverse charge Tax set off", n["reverse"], note="Always in cash, never from credit"),
        shown("cash_tax", "Tax Paid in cash", n["cash_tax"], "total"),
        {**sheet.row("6.interest", "Interest", HEADS, n["counted"], low=0, from_=f"{rate:f}% a year on the tax paid in cash. {said}"), "note": f"{said}. On the part paid in cash only: what credit pays bears no interest" + (f". With Rs {rules.rupees(n['of_months'])} for the monthly payments" if n["of_months"] else "")},
        sheet.row("6.fee", "Late Fee", ("cgst", "sgst"), **whole),
        heading("Cash set off"), sheet.row("6.tds", "TDS Credit", ("igst", "cgst", "sgst"), **whole), sheet.row("6.tcs", "TCS Credit", ("igst", "cgst", "sgst"), **whole), sheet.row("6.cash", "Cash available Balance", HEADS, **whole),
        *([shown("before", "Paid with PMT-06 for this quarter", n["before"], note=", ".join(f"{p.period.end:%B}" for p in paid_before(ret)))] if ret.period_type == QUARTER else []),
        *([shown("by_challan", "Paid by challan for this return", n["by_challan"], note="From the challans entered as paid (e-Pay). Do not add it to the cash balance above as well")] if any(n["by_challan"].values()) else []),
        *([{**sheet.row("6.ontime", "Of the cash, in the ledger since the due date", HEADS, **whole), "note": "Bears no interest: rule 88B(1), proviso"}] if ontime and n["late"] else []),
        shown("from_ledger", "Cash set off", n["from_ledger"]), shown("short", "Shortfall (make payment)", n["short"], "total"), shown("left", "ITC Closing balance carried forward", n["left"], "sub"),
    ]
    return [_block(rows, HEADS, notes=(PLANNING, "Whole rupees only, except interest."))]


# ---------------------------------------------------------------- CMP-08 and GSTR-4

COMPOSITION_ROWS = [("EXEMPT", "Supplier other than taxable supplies"), ("TRADER", "Manufacturer / Supplier (other than below)"), ("FOOD", "Supplier of food/drink for human use [6(b) of Sch. II]"), ("SERVICES", "Suppliers covered u/s 10(2A)")]
INWARD_ROWS = [("in.B2B", "B2B RC"), ("in.URD", "URD RC"), ("in.IMPS", "Import of Services")]


def composition_tax(value: Decimal, category: str, on: dt.date) -> dict:
    """The composition rate is one figure: half of it is central tax, half state tax."""
    try:
        half = setoff.paise(value * rules.value("composition_rate", on, category) / 200)
    except BusinessRuleError:
        if value:
            raise
        half = ZERO  # the rate did not exist yet, and nothing was supplied under it
    return {"cgst": half, "sgst": half}


def cmp08_values(sheet: Sheet) -> dict:
    ret = sheet.ret
    out = {k: sheet.number(f"out.{k}.value") for k, _ in COMPOSITION_ROWS}
    taxes = {k: composition_tax(v, k, ret.period_end) for k, v in out.items()}
    inward = {k: {c: sheet.number(f"{k}.{c}") for c in sums.VALUES} for k, _ in INWARD_ROWS}
    due = {h: sum((t.get(h, ZERO) for t in taxes.values()), ZERO) + sum((x[h] for x in inward.values()), ZERO) for h in HEADS}
    late = _late(ret)
    counted = {h: _interest(due[h], late, ret.period_end) for h in HEADS}
    interest = sheet.heads("interest", counted)
    return {"out": out, "taxes": taxes, "due": due, "counted": counted, "interest": interest, "total": _add(due, interest), "late": late, "services": sheet.number("services.value"), "paid": sheet.heads("paid")}


def percent_of(category: str, on: dt.date) -> str:
    try:
        return f"{rules.value('composition_rate', on, category).normalize():f}%"
    except BusinessRuleError:
        return "-"


def cmp08(sheet: Sheet) -> list[dict]:
    ret, n = sheet.ret, cmp08_values(sheet)
    if ret.nil:
        return [_block([shown("total", "Tax & Interest payable", dict.fromkeys(HEADS, ZERO), "total")], HEADS, notes=("A nil statement: no supplies, no inward supplies with reverse charge and no tax in the quarter.",))]
    outs = []
    for k, said in COMPOSITION_ROWS:
        row = sheet.row(f"out.{k}", said, ("value",), low=0)
        row["rate"] = percent_of(k, ret.period_end)
        row["cells"].update({h: {"value": v, "editable": False} for h, v in n["taxes"][k].items()})
        outs.append(row)
    services = {**sheet.row("services", "Of these, services (not taken to return)", ("value",), low=0), "note": "For the limit on services of a composition taxpayer"}
    late = f"{n['late']} days late, on {pay_day(ret):%d-%m-%Y}" if n["late"] else f"Due on {ret.due_date:%d-%m-%Y}"
    return [_block(outs + [services], title="Outward Supplies", ref="3(1)"), _block([sheet.row(k, said, ("value", "igst", "cess") if k == "in.IMPS" else sums.VALUES, twins=True, low=0) for k, said in INWARD_ROWS], title="Inward Supplies with reverse charge", ref="3(2)"),
            _block([shown("due", "Total Tax payable", n["due"], "sub"), {**sheet.row("interest", "Interest payable", HEADS, n["counted"], low=0, from_="the days after the due date"), "note": late}, shown("total", "Tax & Interest payable", n["total"], "total"),
                    sheet.row("paid", "Tax & Interest paid", HEADS, low=0)], HEADS, title="Tax", ref="3(3) to 3(5)", notes=("Composition tax is paid in cash. There is no credit to set off.",))]


def gstr4_outward(sheet: Sheet) -> list[dict]:
    """Rate by rate, without customers: composition tax is a part of the turnover. So nothing of it can come from a GSTR-1."""
    ret = sheet.ret
    quarters = [cmp08_values(Sheet(q)) for q in ret.registration.returns.filter(form="CMP08", period_start__gte=ret.period_start, period_end__lte=ret.period_end)]
    rows, taxes = [], []
    for k, said in COMPOSITION_ROWS:
        start = sum((q["out"][k] for q in quarters), ZERO)
        row = sheet.row(f"6.{k}", said, ("value",), {"value": start}, low=0, from_="CMP-08 of the year")
        tax = composition_tax(sheet.number(f"6.{k}.value", start), k, ret.period_end)
        row["rate"] = percent_of(k, ret.period_end)
        row["cells"].update({h: {"value": v, "editable": False} for h, v in tax.items()})
        rows.append(row), taxes.append(tax)
    inward = dict.fromkeys(HEADS, ZERO)
    for g in GstInward.objects.filter(ret=ret).exclude(inward_kind="B2B").prefetch_related("lines"):
        for x in g.lines.all():
            for h in HEADS:
                inward[h] += getattr(x, h) + (x.state_cess if h == "cess" else ZERO)
    due = {h: sum((t.get(h, ZERO) for t in taxes), ZERO) + inward[h] for h in HEADS}
    stated = _add(dict.fromkeys(HEADS, ZERO), *(q["due"] for q in quarters))
    before = ret.period.start - dt.timedelta(days=1)
    fy = Period.containing("YEAR", before).financial_year
    from .registrations import turnover as aggregate
    turnover, from_, note = aggregate(ret.registration, fy), "the portal", ""
    if turnover is None:  # the portal has not said it: what this GSTIN had is a beginning, but the figure is that of the PAN
        turnover, where = history.turnover_in_state(ret.registration, fy)
        from_ = "the portal" if where == "portal" else "the returns kept here"
        note = "Only this GSTIN. Aggregate turnover is that of all GSTINs of the PAN: add the others." if turnover is not None else "Of all GSTINs of the PAN."
    last = sheet.row("turnover", f"Aggregate turnover of FY {fy}", ("value",), None if turnover is None else {"value": turnover}, low=0, from_=from_)
    last["note"] = note
    return [_block([last], ("value",), title="Last year", ref="3"), _block(rows, ("value", "cgst", "sgst"), title="Rate-wise Outward supplies", ref="6", notes=("A total for each rate, without customers. It starts from the four quarterly statements.",)),
            _block([shown("inward", "Tax on inward supplies with reverse charge", inward), shown("due", "Tax of the year", due, "sub"), shown("stated", "Declared with CMP-08", stated), shown("rest", "Still payable (negative: declared too much)", {h: due[h] - stated[h] for h in HEADS}, "total")],
                   HEADS, title="Against the quarterly statements", ref="5")]


# ---------------------------------------------------------------- PMT-06

FIXED, SELF = "FIXED", "SELF"
FIXED_SUM, SELF_ASSESSED = "Fixed Sum Method", "Self-assessment"


def quarter_of(reg: GstRegistration, month: Period) -> GstReturn | None:
    quarter = Period.containing(QUARTER, month.start)
    return reg.returns.filter(form="GSTR1", period_start=quarter.start, period_end=quarter.end).first()


def last_return(reg: GstRegistration, month: Period) -> tuple[GstReturn | None, Period]:
    """The GSTR-3B before this quarter, and what its period was: a quarter or a month."""
    day = Period.containing(QUARTER, month.start).start - dt.timedelta(days=1)
    found = reg.returns.filter(form="GSTR3B", period_end=day).first()
    if found:
        return found, found.period
    scheme = reg.scheme_on(day)
    return None, Period.containing(QUARTER if scheme and scheme.scheme == "QRMP" else MONTH, day)


def month_values(reg: GstRegistration, month: Period, payment: GstPayment | None) -> dict:
    """Both ways of working out the payment, as numbers, and the interest on what was paid late or too little."""
    sheet = Sheet(payment=payment)
    before, period = last_return(reg, month)
    cash = set_off(Sheet(before), with_months=False)["cash_tax"] if before else None
    paid_in_cash = sheet.heads("last", cash)
    fixed = {h: rules.fixed_sum(paid_in_cash[h], period, month) for h in HEADS}
    sales, iff = quarter_of(reg, month), reg.returns.filter(form="IFF", period_start=month.start, period_end=month.end).first()
    own = sums.outward([r for r in (sales, iff) if r], month)
    tax = {h: rupee(own["3.1(a)"].get(h, ZERO) + own["3.1(b)"].get(h, ZERO)) for h in HEADS}
    reverse, credit = sheet.heads("reverse"), sheet.heads("credit")
    used = setoff.use_credit(tax, credit)
    assessed = {h: tax[h] - sum((v for (_, t), v in used.items() if t == h), ZERO) + reverse[h] for h in HEADS}
    due_date = _due(reg, month, "PMT06")
    until = _due(reg, Period.containing(QUARTER, month.start), "GSTR3B")
    paid, interest = sheet.heads("paid"), dict.fromkeys(HEADS, ZERO)
    should = {FIXED: fixed, SELF: assessed}.get(payment.method if payment else "")
    late = max(0, (payment.paid_on - due_date).days) if should and payment.paid_on and due_date else 0
    if should and payment.paid_on and due_date and until:
        for h in HEADS:  # paid late: until that day; too little: until the return of the quarter, whose own interest begins there
            interest[h] = _interest(min(paid[h], should[h]), late, month.end) + _interest(should[h] - paid[h], (until - due_date).days, month.end)
    return {"sheet": sheet, "before": before, "period": period, "cash": cash, "known": before is not None or any(k.startswith("last.") for k in sheet.typed), "fixed": fixed, "tax": tax, "assessed": assessed,
            "due_date": due_date, "until": until, "paid": paid, "interest": interest, "late": late, "should": should}


def pmt06(reg: GstRegistration, month: Period, payment: GstPayment | None) -> tuple[Sheet, dict]:
    """Both ways side by side, with what each means for the interest."""
    n = month_values(reg, month, payment)
    sheet, before, period, due_date, until, known = n["sheet"], n["before"], n["period"], n["due_date"], n["until"], n["known"]
    f_total, s_total = sum(n["fixed"].values()), sum(n["assessed"].values())
    rate = rules.value("interest_late_tax", month.end).normalize()
    part = rules.value("qrmp_fixed_sum", month.start, period.type).normalize()
    short = max(ZERO, s_total - f_total)
    example = f" If only the fixed sum of Rs {rules.rupees(f_total)} were paid under this method, Rs {rules.rupees(short)} would be short: Rs {rules.rupees(_interest(short, 1, month.end))} for each day." if known and short else ""
    methods = [
        {"code": FIXED, "label": FIXED_SUM, "said": f"{part:f}% of the tax paid in cash {'in the last quarter' if period.type == QUARTER else 'for the last month'}", "heads": n["fixed"], "total": f_total, "known": known, "safe": True,
         "interest": f"No interest, even if the tax of {month.end:%B} is higher, if the whole sum is paid by {due_date:%d-%m-%Y} and the rest with GSTR-3B by {until:%d-%m-%Y}."},
        {"code": SELF, "label": SELF_ASSESSED, "said": f"The tax of {month.end:%B} itself, after credit", "heads": n["assessed"], "total": s_total, "known": True, "safe": False,
         "interest": f"{rate:f}% a year on any shortfall, from {due_date:%d-%m-%Y}.{example}"},
    ]
    last = sheet.row("last", f"Tax paid in cash with GSTR-3B {period.label}", HEADS, n["cash"], whole=True, low=0, from_=f"{before} kept here" if before else "")
    out = {
        "period": month.label, "due_date": due_date, "methods": methods, "method": payment.method if payment else "", "paid_on": payment.paid_on if payment else None, "challan_no": payment.challan_no if payment else "",
        "amount": payment.amount if payment else None, "interest": sum(n["interest"].values()), "late": n["late"], "sections": [
            _block([last], HEADS, title=FIXED_SUM, notes=("" if known else f"GSTR-3B {period.label} is not kept here. Enter the tax it paid in cash.", f"{before} is not marked as filed yet, so this may still change." if before and before.filed_on is None else "",
                                                         f"Not for someone who has not filed GSTR-3B {period.label}.")),
            _block([shown("tax", f"Tax on the sales of {month.end:%B} entered so far", n["tax"]), sheet.row("reverse", "Tax on purchases with reverse charge", HEADS, whole=True, low=0),
                    sheet.row("credit", "Credit that can be used: balance and ITC of the month", HEADS, whole=True, low=0), shown("assessed", "To be paid", n["assessed"], "total")], HEADS, title=SELF_ASSESSED),
            _block([sheet.row("paid", "Paid", HEADS, whole=True, low=0)], HEADS, title="Payment", notes=("If the ledgers hold enough for the tax, or there is no tax, nothing has to be paid for the month.",))]}
    return sheet, out


@transaction.atomic
def record_payment(reg: GstRegistration, month: Period, payment: GstPayment, data: dict):
    """{use}: takes the sum of that method as what is paid. {method, paid_on, challan_no}: what was paid, and when."""
    if data.get("use"):
        payment.method = data["use"]
        payment.save()
        should = month_values(reg, month, payment)["should"]
        if should is None:
            raise BusinessRuleError("Choose the Fixed Sum Method or Self-assessment.")
        for h in HEADS:
            _put({"payment": payment}, f"paid.{h}", {"said": NAMES[h], "whole": True, "low": 0}, should[h])
    if "method" in data:
        if data["method"] not in ("", FIXED, SELF):
            raise BusinessRuleError("Choose the Fixed Sum Method or Self-assessment.")
        payment.method = data["method"]
    if "challan_no" in data:
        payment.challan_no = str(data["challan_no"] or "").strip().upper()[:30]
    if "paid_on" in data:
        day = entries._day(data["paid_on"], "Paid on") if data["paid_on"] else None
        if day and not month.end < day <= timezone.localdate():
            raise BusinessRuleError(f"Paid on: after {month.end:%d-%m-%Y} and not in the future.")
        if day and not payment.method:
            raise BusinessRuleError("Say first which method the payment follows: the interest depends on it.")
        payment.paid_on = day
    payment.amount = sum(deposits([payment]).values()) if payment.paid_on else None
    payment.save()


def _due(reg, period: Period, form: str) -> dt.date | None:
    from .registrations import dues
    return next((d.due_date for d in dues(reg, period.start, period.end) if d.form == form and d.period == period), None)


# ---------------------------------------------------------------- as one form, and typing into it

FORMS = {"OUT": outward, "ITC": itc, "EXI": exempt_inward, "SET": setoff_form, "CMP": cmp08, "OUT4": gstr4_outward}


def form(ret: GstReturn, key: str) -> tuple[Sheet, list[dict]]:
    if ret.form in ("GSTR9", "GSTR9C"):
        from . import annual  # late: the annual forms are made with this module
        return annual.form(ret, key)
    if key not in FORMS or key not in [k for k, _, _ in forms.FIXED.get(ret.form, [])]:
        raise BusinessRuleError(f"{ret} has no schedule '{key}'.", status_code=404)
    sheet = Sheet(ret)
    return sheet, FORMS[key](sheet)


@transaction.atomic
def put(sheet: Sheet, key: str, value):
    """Types a figure into a form, or takes it away (blank). The form says what can be typed and how."""
    owner = {"ret": sheet.ret} if sheet.ret else {"payment": sheet.payment}
    if sheet.ret:
        sheet.ret.hold_open()
    spec = sheet.inputs.get(key)
    if spec is None:
        raise BusinessRuleError(f"Nothing is typed at '{key}'.")
    if key in sheet.portal:
        return entries.enter(sheet.ret, key, value)
    if spec.get("shut") and value not in (None, ""):
        raise BusinessRuleError(spec["shut"], code="shut")
    _put(owner, key, spec, value)
    twin = spec["twin"]
    if twin and twin in sheet.inputs and sheet.typed.get(twin) == sheet.typed.get(key):  # equal halves: the other follows
        _put(owner, twin, sheet.inputs[twin], value)
    if sheet.ret:
        check_uses(sheet.ret, key)


def _put(owner: dict, key: str, spec: dict, value):
    row = GstFigure.objects.filter(**owner, key=key).first()
    if value in (None, ""):
        if row:
            row.delete()
        return
    n = entries._number(value, spec["said"])
    if spec["whole"] and n != n.to_integral_value():
        raise BusinessRuleError(f"{spec['said']}: {WHOLE}", code="whole")
    if spec["low"] is not None and n < spec["low"]:
        raise BusinessRuleError(f"{spec['said']}: not below {spec['low']}.")
    row = row or GstFigure(**owner, key=key)
    row.value = n.quantize(Decimal("0.01"))
    row.save()


def check_uses(ret: GstReturn, key: str):
    """After a change of the credit used: not more than there is, and not more than the tax."""
    if not key.startswith("6.use."):
        return
    n = set_off(Sheet(ret))
    _, _, credit, tax = key.split(".")
    if n["left"][credit] < 0:
        raise BusinessRuleError(f"{CREDIT_OF[credit]} credit: only Rs {rules.rupees(max(ZERO, n['credit'][credit]))} is there.", code="too_much")
    if n["after"][tax] < 0:
        raise BusinessRuleError(f"{NAMES[tax]}: only Rs {rules.rupees(n['tax'][tax])} is payable.", code="too_much")


@transaction.atomic
def set_autofill(ret: GstReturn, on: bool):
    ret.hold_open()
    if on:
        why = why_no_autofill(ret)
        if why:
            raise BusinessRuleError(why, code="not_filed")
        from . import kept
        for f in ret.figures.filter(key__regex=r"^3\.1\([abce]\)"):  # what was typed there is replaced
            f.delete()
        with kept.one_record(ret, "Replaced by the figures of GSTR-1 when auto-fill was turned on."):
            for row in GstInterState.objects.filter(ret=ret):
                row.remove()
    ret.autofill = on
    ret.save()


@transaction.atomic
def set_nil(ret: GstReturn, on: bool):
    ret.hold_open()
    if ret.form != "CMP08":
        raise BusinessRuleError(f"{ret} has no nil statement here.")
    if on and ret.figures.exclude(value=0).exists():
        raise BusinessRuleError("There are figures in this statement. Clear them first if the quarter was nil.", code="not_nil")
    ret.nil = on
    ret.save()
