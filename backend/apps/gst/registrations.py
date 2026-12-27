"""
What a GSTIN is on a day, how often it files, and what is therefore due.

Types and schemes are spans. Entering a new one closes the span before it on the day before; nothing is overwritten.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from django.db import transaction
from django.db.models import F, Q

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.core.reading import law

from . import gstin as gst_number
from . import rules
from .models import (COMPOSITION, COMPOSITION_CATEGORIES, FORM_NAMES, MONTHLY, PAYMENT, QRMP, RETURN, STATEMENT, TAX_PAYER_TYPES, GstDueDate, GstFilingScheme, GstFormRule, GstPayment,
                     GstRegistration, GstReturn, GstTurnover, GstTypeSpan)
from .periods import QUARTER, Period, day_of, financial_year, month_start, year_start
from .reading import once

ONE_DAY = dt.timedelta(days=1)


# ---------------------------------------------------------------- one GSTIN

@transaction.atomic
def register(client: Client, gstin: str, valid_from: dt.date, tax_payer_type: str, category: str = "", trade_name: str = "", source: str = "MANUAL") -> GstRegistration:
    gstin = gst_number.normalise(gstin)
    wrong = gst_number.problem(gstin)
    if wrong:
        raise BusinessRuleError(wrong)
    if gst_number.pan_of(gstin) != client.pan:
        raise BusinessRuleError(f"GSTIN {gstin} belongs to PAN {gst_number.pan_of(gstin)}. The PAN of {client.name} is {client.pan}.")
    if not rules.state(gst_number.state_of(gstin), valid_from).registers:
        raise BusinessRuleError(f"No GSTIN begins with {gst_number.state_of(gstin)}.")
    if GstRegistration.objects.filter(firm=client.firm, gstin=gstin).exists():
        raise BusinessRuleError(f"GSTIN {gstin} is entered already.")
    reg = GstRegistration.objects.create(firm=client.firm, client=client, gstin=gstin, valid_from=valid_from, trade_name=trade_name.strip())
    set_type(reg, tax_payer_type, valid_from, category, source)
    return reg


@transaction.atomic
def set_status(reg: GstRegistration, status: str, last_day: dt.date | None = None) -> GstRegistration:
    """Suspended, active again, or cancelled. After the last day of a cancelled registration nothing is due any more."""
    if status not in dict(GstRegistration._meta.get_field("status").choices):
        raise BusinessRuleError(f"'{status}' is not a status of a registration.")
    if (status == "CANCELLED") != (last_day is not None):
        raise BusinessRuleError("Say from which day it is cancelled." if last_day is None else "Only a cancelled registration has a last day.")
    if last_day and last_day < reg.valid_from:
        raise BusinessRuleError(f"{reg.gstin} is registered from {reg.valid_from:%d-%m-%Y} only.")
    reg.status, reg.valid_to = status, last_day
    reg.save()
    return reg


def _begin(spans, valid_from: dt.date, **values):
    """Starts a span on that day. The one in force until then ends the day before; one that began the same day is corrected."""
    if spans.filter(valid_from__gt=valid_from).exists():
        later = spans.filter(valid_from__gt=valid_from).earliest("valid_from")
        raise BusinessRuleError(f"There is a later entry, from {later.valid_from:%d-%m-%Y}. Correct that one first, or start after it.")
    same = spans.filter(valid_from=valid_from).first()
    if same is None:
        before = spans.filter(Q(valid_to=None) | Q(valid_to__gte=valid_from)).first()
        if before:
            before.valid_to = valid_from - ONE_DAY
            before.save()
        return spans.create(valid_from=valid_from, **values)
    for name, value in values.items():
        setattr(same, name, value)
    same.valid_to = None
    same.save()
    return same


@transaction.atomic
def set_type(reg: GstRegistration, tax_payer_type: str, valid_from: dt.date, category: str = "", source: str = "MANUAL") -> GstTypeSpan:
    if tax_payer_type not in dict(TAX_PAYER_TYPES):
        raise BusinessRuleError(f"'{tax_payer_type}' is not a type of taxpayer.")
    if tax_payer_type == COMPOSITION and category not in dict(COMPOSITION_CATEGORIES):
        raise BusinessRuleError("Say which kind of composition taxpayer it is: the rate of tax depends on it.", code="category")
    if valid_from < reg.valid_from:
        raise BusinessRuleError(f"{reg.gstin} is registered from {reg.valid_from:%d-%m-%Y} only.")
    return _begin(reg.type_spans, valid_from, tax_payer_type=tax_payer_type, composition_category=category if tax_payer_type == COMPOSITION else "", source=source)


@transaction.atomic
def set_scheme(reg: GstRegistration, scheme: str, valid_from: dt.date, source: str = "MANUAL") -> GstFilingScheme:
    """The portal takes a choice for whole quarters. What was read from the portal is not overwritten by hand for the same day."""
    if scheme not in (MONTHLY, QRMP):
        raise BusinessRuleError(f"'{scheme}' is not a filing scheme.")
    if valid_from != Period.containing(QUARTER, valid_from).start and valid_from != reg.valid_from:
        raise BusinessRuleError("The filing scheme changes at the beginning of a quarter.")
    held = reg.scheme_on(valid_from)
    if source == "MANUAL" and held and held.source == "PORTAL" and held.valid_from == valid_from and held.scheme != scheme:
        raise BusinessRuleError(f"The portal says {held.get_scheme_display()} from {valid_from:%d-%m-%Y}. Change it on the portal and read it again.")
    if scheme == QRMP and source == "MANUAL":
        can, why = may_use_qrmp(reg, valid_from)
        if can is False:
            raise BusinessRuleError(why, code="turnover")
    return _begin(reg.schemes, valid_from, scheme=scheme, source=source)


def turnover(reg: GstRegistration, fy: str, measure: str = GstTurnover.AGGREGATE):
    """As read from the portal, or None. Aggregate turnover is one figure for the PAN, so any GSTIN of the client will do."""
    known = once(("turnovers", reg.client_id), lambda: list(_turnovers([reg.client_id])))
    return next((t.amount for t in known if t.financial_year == fy and t.measure == measure and (measure != GstTurnover.STATE or t.registration_id == reg.pk)), None)


def _turnovers(clients):
    return GstTurnover.objects.filter(registration__client__in=clients).annotate(of_client=F("registration__client")).order_by("-read_at")


def turnovers_of(regs: list[GstRegistration]):
    """Within reading(): the turnovers of many clients in one query, for the turnover() of each."""
    clients = {reg.client_id for reg in regs}
    found: dict = {pk: [] for pk in clients}
    for t in _turnovers(clients):
        found[t.of_client].append(t)
    for pk, mine in found.items():
        once(("turnovers", pk), lambda mine=mine: mine)


def may_use_qrmp(reg: GstRegistration, on: dt.date) -> tuple[bool | None, str]:
    """(True, False or None if not known, why). It goes by the turnover the portal holds, never by what someone says it is."""
    limit = rules.value("qrmp_turnover_limit", on)
    known = {fy: turnover(reg, fy) for fy in (financial_year(year_start(on) - ONE_DAY), financial_year(on))}
    for fy, amount in known.items():
        if amount is not None and amount > limit:
            return False, f"QRMP is for a turnover up to Rs {rules.rupees(limit)}. The portal has Rs {rules.rupees(amount)} for FY {fy}."
    last = next(iter(known))
    if known[last] is None:
        return None, f"The turnover of FY {last} has not been read from the portal yet, so it is not known whether QRMP can be used."
    return True, f"The portal has a turnover of Rs {rules.rupees(known[last])} for FY {last}, within Rs {rules.rupees(limit)}."


# ---------------------------------------------------------------- what is due

@dataclass(frozen=True)
class Due:
    form: str
    kind: str
    period: Period
    due_date: dt.date | None
    optional: bool
    needed: bool | None  # None: depends on a turnover that is not known
    note: str = ""


def _in_force(rows, group: str, on: dt.date) -> list[GstFormRule]:
    """Of the rules that differ only in their date, the one that holds on the day."""
    latest = {}
    for r in sorted(rows, key=lambda r: r.valid_from):
        if r.valid_from <= on and r.due_group in ("", group):
            latest[(r.form, r.tax_payer_type, r.scheme, r.period_type, r.month_in_quarter)] = r
    return [r for r in latest.values() if r.valid_to is None or r.valid_to >= on]


def dues(reg: GstRegistration, start: dt.date, end: dt.date) -> list[Due]:
    """Every return, statement and payment whose period ends in the range, by what the taxpayer was and had chosen then."""
    found, table = {}, law("gst form rules", lambda: list(GstFormRule.objects.all()))
    moved = law("gst moved due dates", lambda: {(m.form, m.period_start, m.period_end, m.state_code): m.due_date for m in GstDueDate.objects.all()})
    for span in once(("type_spans", reg.pk), lambda: list(reg.type_spans.all())):
        if span.valid_from > end or span.valid_to and span.valid_to < start:
            continue
        mine = [r for r in table if r.tax_payer_type == span.tax_payer_type]
        for type_ in {r.period_type for r in mine}:
            for period in Period.each(type_, start, end):
                first, last = max(period.start, span.valid_from, reg.valid_from), min(d for d in (period.end, span.valid_to, reg.valid_to) if d)
                if first > last or period.end > end:  # it was this kind of taxpayer on no day of the period
                    continue
                group = rules.state(reg.state_code, last).due_group
                scheme = reg.scheme_on(last)
                for r in _in_force(mine, group, period.start):
                    if r.period_type == type_ and r.scheme in ("", scheme.scheme if scheme else MONTHLY) and r.month_in_quarter in (None, period.month_in_quarter):
                        needed, note = _needed(reg, r, period)
                        found[r.form, period] = Due(r.form, r.kind, period, _due_date(reg, r, period, moved), r.optional, needed, note)
    return sorted(found.values(), key=lambda d: (d.period.end, d.due_date or dt.date.max, d.form))


def _due_date(reg, rule: GstFormRule, period: Period, moved: dict) -> dt.date | None:
    for state in (reg.state_code, ""):
        if (rule.form, period.start, period.end, state) in moved:
            return moved[rule.form, period.start, period.end, state]
    return day_of(month_start(period.end, rule.due_months_after), rule.due_day) if rule.due_day else None


def _needed(reg, rule: GstFormRule, period: Period) -> tuple[bool | None, str]:
    if not rule.needed_above:
        return not rule.optional, ""
    limit, amount = rules.value(rule.needed_above, period.start), turnover(reg, period.financial_year)
    if amount is None:
        return None, f"Only for a turnover above Rs {rules.rupees(limit)}. The turnover of FY {period.financial_year} has not been read from the portal yet."
    return amount > limit, f"Turnover of FY {period.financial_year}: Rs {rules.rupees(amount)}; to be filed above Rs {rules.rupees(limit)}."


def find_due(reg: GstRegistration, form: str, day: dt.date) -> Due:
    """The form for the period that has this day, or why there is none."""
    year = Period.containing("YEAR", day)
    everything = dues(reg, year.start, year.end)
    for d in everything:
        if d.form == form and d.period.holds(day):
            return d
    there = [d for d in everything if d.kind == RETURN and d.period.holds(day)]
    span = reg.type_on(day)
    if span is None:
        raise BusinessRuleError(f"{reg.gstin} has no type of taxpayer on {day:%d-%m-%Y}.")
    scheme = reg.scheme_on(day)
    what = span.get_tax_payer_type_display().lower() + (" under QRMP" if scheme and scheme.scheme == QRMP and span.tax_payer_type != COMPOSITION else "")
    raise BusinessRuleError(f"There is no {FORM_NAMES.get(form, form)} for {day:%B %Y}: {reg.gstin} is a {what} taxpayer then. "
                            f"Its returns are {', '.join(f'{FORM_NAMES[d.form]} for {d.period.label}' for d in there) or 'not known to this software'}.", code="no_such_form")


def set_einvoicing(reg: GstRegistration, since: dt.date | None) -> GstRegistration:
    """The day from which invoices of this GSTIN are reported to the e-invoice system. None: they are not."""
    if since and (since < reg.valid_from or reg.valid_to and since > reg.valid_to):
        raise BusinessRuleError(f"E-invoicing from: while the GSTIN is registered, from {reg.valid_from:%d-%m-%Y} on.")
    reg.einvoice_from = since
    reg.save()
    return reg


def open_return(reg: GstRegistration, form: str, day: dt.date) -> GstReturn:
    """The return of this form whose period has the day. Made if it is not there yet; refused if the form does not exist then."""
    due = find_due(reg, form, day)
    if due.kind != RETURN:
        raise BusinessRuleError(f"{FORM_NAMES[form]} is not filed: {'the portal makes it' if due.kind == STATEMENT else 'it is a payment'}.", code="no_such_form")
    if form == "GSTR9C":
        shut = GstReturn(registration=reg, form=form, period_type=due.period.type, period_start=due.period.start, period_end=due.period.end).shut()
        if shut:
            raise BusinessRuleError(shut, code="shut")
    ret = _made(GstReturn, reg, due)
    if form == "GSTR9C" and ret.lock() is None:
        from . import annual  # late: the annual forms are made with this module
        annual.take_from_gstr9(ret)
    return ret


def prepare(reg: GstRegistration, start: dt.date, end: dt.date) -> dict:
    """Makes the returns and payments of the range that are not there yet. Optional ones are made when they are opened."""
    made = {"returns": [], "payments": []}
    for due in dues(reg, start, end):
        if due.kind == PAYMENT:
            made["payments"].append(_made(GstPayment, reg, due))
        elif due.kind == RETURN and due.form != "GSTR9C" and not due.optional and due.needed is not False:  # GSTR-9C is opened when GSTR-9 is filed
            made["returns"].append(_made(GstReturn, reg, due))
    return made


def selection_before(reg, form: str, period: Period) -> list | None:
    """Which schedules the last return of this form showed: the next one starts with them."""
    last = reg.returns.filter(form=form, period_end__lt=period.start).order_by("-period_end").first()
    return [k for k in last.schedules if form == "GSTR1A" or not str(k).startswith("AMEND")] if last and last.schedules is not None else None  # amendments are chosen anew each time


def _made(model, reg, due: Due):
    p = due.period
    more = {"schedules": selection_before(reg, due.form, p), "autofill": due.form == "GSTR3B" and rules.applies("sales_fill_summary", p.start)} if model is GstReturn else {}
    row, _ = model.objects.get_or_create(registration=reg, form=due.form, period_start=p.start, period_end=p.end, defaults={
        "firm": reg.firm, "period_type": p.type, "financial_year": p.financial_year, "due_date": due.due_date, **more})
    return row
