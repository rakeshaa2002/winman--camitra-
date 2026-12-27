"""
The other side of the Invoice Management System: the client's own invoices and notes, and what the customers did to them.

The documents are those of the client's GSTR-1, IFF and GSTR-1A; nothing is typed twice. The answer of a customer is seen on the
portal (IMS Dashboard > Outward Supplies) and entered here: the layout of a file with this list is not known.

  rows()        the documents of a period, each with the answer of the customer if there is one
  answer()      what a customer did, when, and in which GSTR-3B a rejected credit note comes back
  added_back()  for GSTR-3B: a credit note made the client's tax smaller. If the customer rejects it, the tax is owed after all

A rejected credit note is added to the GSTR-3B of the period in which it was rejected, or of the first one after the period it
was declared in. The period can be changed. All of it waits for a CA: README, "Invoice Management System".
"""
from __future__ import annotations

import datetime as dt

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import figures, ims, reconcile, registrations, rules
from .models import FORM_NAMES, WITH_TAX, WITHOUT_TAX, GstImsDocument, GstInvoice, GstNote, GstRegistration, GstReturn
from .periods import QUARTER, Period
from .reading import once
from .sums import FORM_OF_SALES, HEADS, ZERO

Doc = GstImsDocument
TAXABLE, ZERO_RATED = "3.1(a)", "3.1(b)"
COPIED = (*Doc.FACTS, "supplier_filed", "zero_rated", "reverse_charge")


# ---------------------------------------------------------------- the list

def own(reg: GstRegistration, period: Period) -> list[Doc]:
    """The documents of the period as they are in the client's returns, not stored. Without reverse charge: those are not in IMS."""
    out = []
    rets = GstReturn.objects.filter(registration=reg, form__in=FORM_OF_SALES, period_start__gte=period.start, period_end__lte=period.end)
    for model in (GstInvoice, GstNote):
        for r in model.objects.filter(ret__in=rets, reverse_charge=False).select_related("ret").prefetch_related("lines"):
            lines = r.lines.all()
            kind = Doc.INV if model is GstInvoice else Doc.CN if r.note_type == "C" else Doc.DN
            out.append(Doc(registration=reg, side=Doc.OUT, period_type=period.type, period_start=period.start, period_end=period.end, doc_kind=kind, party_gstin=r.counterparty_gstin, party_name=r.counterparty_name, doc_no=r.doc_no, doc_date=r.doc_date,
                           amended=bool(r.original_no), original_no=r.original_no, original_date=r.original_date, place_of_supply=r.place_of_supply, invoice_value=r.invoice_value, taxable_value=sum((x.taxable_value for x in lines), ZERO),
                           **{h: sum((getattr(x, h) + (x.state_cess if h == "cess" else ZERO) for x in lines), ZERO) for h in HEADS}, source_form=FORM_NAMES[r.ret.form], declared_in=r.ret.period.portal_code, supplier_filed=r.ret.filed_on is not None,
                           zero_rated=r.supply_type in (*WITH_TAX, *WITHOUT_TAX)))
    return sorted(out, key=lambda d: (d.doc_date, d.doc_no))


def key_of(row: Doc) -> str:
    return "|".join(str(v) for v in ims._key(row))


def rows(reg: GstRegistration, period: Period) -> list[tuple[str, Doc, str]]:
    """[(key, document, what is wrong with it)]. The stored one, where the customer answered; otherwise the one of the return."""
    stored, out = {key_of(d): d for d in ims.rows_of(reg, period, Doc.OUT)}, []
    for d in own(reg, period):
        key = key_of(d)
        held = stored.pop(key, None)
        if held is None or not held.action:
            out.append((key, d, ""))
            continue
        changed = any(getattr(held, n) != getattr(d, n) for n in Doc.AMOUNTS)
        out.append((key, held, "It was changed after the customer answered. The portal takes the answer back then: look there and enter it again." if changed else ""))
    out += [(key, d, "It is not in the client's returns of this period any more.") for key, d in stored.items() if d.action]
    return out


# ---------------------------------------------------------------- the answer of a customer

def comes_back(row: Doc) -> bool:
    """A rejected credit note raises the client's tax again. An amended one is not worked out: only a part of it would."""
    return row.action == ims.REJECT and row.doc_kind == Doc.CN and not row.amended


def period_of_3b(reg: GstRegistration, day: dt.date) -> Period | None:
    quarter = Period.containing(QUARTER, day)
    return next((d.period for d in registrations.dues(reg, quarter.start, quarter.end) if d.form == "GSTR3B" and d.period.holds(day)), None)


def usual_period(reg: GstRegistration, row: Doc) -> Period | None:
    """The GSTR-3B of the period in which it was rejected, but one after that of the note."""
    return period_of_3b(reg, max(timezone.localdate(row.acted_at), row.period_end + ims.ONE_DAY))


def periods_of_3b(reg: GstRegistration, period: Period) -> list[Period]:
    """Those a credit note of this period can come back in: until the one that is running now."""
    last = max(timezone.localdate(), period.end + ims.ONE_DAY)
    found = [d.period for d in registrations.dues(reg, period.start, Period.containing(QUARTER, last).end) if d.form == "GSTR3B"]
    return [p for p in dict.fromkeys(found) if p.start > period.end and p.start <= last]


def _hold(reg: GstRegistration, day: dt.date):
    """GSTR-3B of the period takes a change, or says why not."""
    period = period_of_3b(reg, day)
    ret = reconcile.return_for(reg, period) if period else None
    if ret is None:
        return
    if ret.lock():
        raise BusinessRuleError(f"{ret} is filed or on its way, so its tax stays as it is. Choose a later period for the credit note.", code="locked")
    ret.hold_open()


@transaction.atomic
def answer(reg: GstRegistration, period: Period, key: str, changes: dict) -> Doc:
    """changes: action, acted_on (YYYY-MM-DD), remarks, added_back_on (a day of the period). What is not named stays."""
    ims.refuse_unused(period)
    GstRegistration.objects.select_for_update().get(pk=reg.pk)
    mine = {key_of(d): d for d in own(reg, period)}
    row = next((d for d in ims.rows_of(reg, period, Doc.OUT) if key_of(d) == key), None) or mine.get(key)
    if row is None:
        raise BusinessRuleError("This document is not in the list any more. Open the page again.", status_code=404)
    before = row.added_back_on if comes_back(row) else None
    held = {n: getattr(row, n) for n in Doc.AMOUNTS}
    action = changes.get("action", row.action)
    if action not in ims.SAID:
        raise BusinessRuleError("The answer is Accept, Reject, Pending or No action.")
    row.remarks = ims.remark(changes.get("remarks", row.remarks))
    if not action:
        if row.remarks and "remarks" in changes or changes.get("acted_on"):
            raise BusinessRuleError("Choose the action of the customer first.", code="no_action")
        row.remarks, row.acted_at = "", None
    elif action != row.action or "acted_on" in changes:
        day = _day(changes["acted_on"]) if changes.get("acted_on") else timezone.localdate()
        if not row.doc_date <= day <= timezone.localdate():
            raise BusinessRuleError(f"The customer answered between the day of the document, {row.doc_date:%d-%m-%Y}, and today.")
        usual = row.acted_at is None or row.added_back_on is None or (p := usual_period(reg, row)) is not None and p.holds(row.added_back_on)
        row.acted_at = timezone.make_aware(dt.datetime.combine(day, dt.time.min))
        if usual:
            row.added_back_on = None
    if action != row.action and key in mine:  # it is about the document as it is now
        for n in COPIED:
            setattr(row, n, getattr(mine[key], n))
    row.action = action
    if not comes_back(row):
        row.added_back_on = None
    elif changes.get("added_back_on"):
        day = _day(changes["added_back_on"])
        if not any(p.holds(day) for p in periods_of_3b(reg, period)):
            raise BusinessRuleError(f"Choose a period after {period.label}, until the one that is running now.")
        row.added_back_on = period_of_3b(reg, day).end
    elif row.added_back_on is None:
        usual = usual_period(reg, row)
        row.added_back_on = usual.end if usual else None
    if (before, held) != (row.added_back_on, {n: getattr(row, n) for n in Doc.AMOUNTS}):
        for day in {d for d in (before, row.added_back_on) if d}:
            _hold(reg, day)
    if row.pk or row.action:
        row.save()
    return row


def _day(value) -> dt.date:
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        raise BusinessRuleError("This is not a date.") from None


# ---------------------------------------------------------------- into GSTR-3B

def coming_back(reg: GstRegistration, period: Period) -> list[Doc]:
    """The rejected credit notes whose tax is in the GSTR-3B of this period."""
    if not reg.pk or not ims.in_use(period):
        return []
    return once(("ims coming back", reg.pk, period), lambda: [d for d in Doc.objects.filter(registration=reg, side=Doc.OUT, action=ims.REJECT, added_back_on__range=(period.start, period.end)) if comes_back(d)])


def added_back(reg: GstRegistration, period: Period) -> dict[str, dict]:
    """{row of table 3.1: {value, igst, cgst, sgst, cess}}"""
    out: dict[str, dict] = {}
    for d in coming_back(reg, period):
        held = out.setdefault(ZERO_RATED if d.zero_rated else TAXABLE, dict.fromkeys(("value", *HEADS), ZERO))
        held["value"] += d.taxable_value
        for h in HEADS:
            held[h] += getattr(d, h)
    return out


def in_comparison(ret: GstReturn) -> str:
    """Why the side of GSTR-1 has more than GSTR-1."""
    found = coming_back(ret.registration, ret.period)
    return f"With the credit notes that customers rejected in the Invoice Management System: {ims.names(found)}." if found else ""


def note(ret: GstReturn) -> str:
    """At table 3.1: what is in it from here, or what has to be typed because the sales do not come by themselves."""
    found = coming_back(ret.registration, ret.period)
    if not found:
        return ""
    said = "; ".join(f"{key}: {', '.join(f'{figures.NAMES[c]} Rs {rules.rupees(v)}' for c, v in of.items() if v)}" for key, of in added_back(ret.registration, ret.period).items())
    how = "They are in the rows above" if ret.autofill or ret.frozen else "The sales are typed here, so add them to the rows above"
    return f"Credit notes that customers rejected in the Invoice Management System: {ims.names(found)}. Their tax is owed after all. {how} ({said})."
