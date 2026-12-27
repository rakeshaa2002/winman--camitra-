"""
A credit or debit note and the invoice it is about, where that is known (stage 6G, D7).

The portal has not asked for the invoice since notes were delinked from invoices, so the link is kept here only and is never
sent. It is for the person at work: a wrong customer, a wrong state, or more credit than was invoiced shows up at once.

  check()        what was typed: fills in the date, and says what does not fit. It refuses nothing but an impossible number
  over()         credit notes of this return that take more off an invoice than it had
  candidates()   the invoices to choose from
"""
from __future__ import annotations

from decimal import Decimal

from django.db.models import Q

from apps.core.exceptions import BusinessRuleError

from . import rules
from .models import GstExport, GstInvoice, GstLargeSale, GstNote, GstNoteUnregistered, GstReturn, GstState
from .reading import is_reading, once

SALES = ("GSTR1", "IFF", "GSTR1A")
SHOWN = 50  # invoices offered at a time
ZERO = Decimal(0)
NOTES = (GstNote, GstNoteUnregistered)


def _of(note) -> type:
    """The table the invoice of this note is in."""
    return GstInvoice if note.TABLE == "CDNR" else GstLargeSale if note.note_on == "B2CL" else GstExport


def _invoices(registration_id: int, model, number: str) -> list:
    """Every invoice of this GSTIN with this number, the latest first. When many notes are read one after the other, the
    invoices are read once for all of them."""
    all_ = model.objects.filter(ret__registration=registration_id, ret__form__in=SALES).select_related("ret").order_by("-doc_date", "-id")
    if not is_reading():
        return list(all_.filter(doc_no=number))

    def by_number() -> dict:
        held: dict[str, list] = {}
        for row in all_:
            held.setdefault(row.doc_no, []).append(row)
        return held
    return once(("invoices of notes", registration_id, model), by_number).get(number, [])


def check(ret: GstReturn, note) -> list[str]:
    from .entries import DOC_NO
    if not note.against_no:
        if note.against_date is None:
            return []
        note.against_date = None
        return ["Against Invoice Date: a date without the invoice number says nothing, so it was left out."]
    if not DOC_NO.match(note.against_no):
        raise BusinessRuleError("Against Invoice No.: up to 16 letters, digits, / and -.")
    called, there = f"Invoice {note.against_no}", _invoices(ret.registration_id, _of(note), note.against_no)
    if not there:
        return [f"{called} is not among the invoices kept here, so nothing about it could be checked."]
    party = getattr(note, "counterparty_gstin", "")
    mine = [r for r in there if getattr(r, "counterparty_gstin", "") == party]
    if not mine:
        return [f"{called} was made out to {there[0].counterparty_name or there[0].counterparty_gstin}, not to {note.counterparty_name or party}. Is the number right?"]
    if note.against_date is None:  # a number is used again in another year: the latest one before the note
        found = next((r for r in mine if r.doc_date <= note.doc_date), mine[0])
        note.against_date = found.doc_date
    else:
        found = next((r for r in mine if r.doc_date == note.against_date), None)
        if found is None:
            return [f"{called} is dated {mine[0].doc_date:%d-%m-%Y} in {mine[0].ret}, not {note.against_date:%d-%m-%Y}."]
    said = []
    if found.doc_date > note.doc_date:
        said.append(f"The note is dated {note.doc_date:%d-%m-%Y}, before {called} of {found.doc_date:%d-%m-%Y}.")
    if hasattr(found, "place_of_supply") and found.place_of_supply != note.place_of_supply:
        said.append(f"{called} has another state of supply: {_state(found.place_of_supply)}. The note goes by the state of its invoice.")
    return said


def _state(code: str) -> str:
    return GstState.objects.filter(code=code).values_list("name", flat=True).last() or code


def over(ret: GstReturn) -> list[str]:
    """Against one invoice there can be several notes, in several returns. All of them count, but only invoices that a credit
    note of this return is about are looked at."""
    out = []
    for model in NOTES:
        named = {n.against_no for n in model.objects.filter(ret=ret, note_type="C").exclude(against_no="")}
        if not named:
            continue
        credited: dict[tuple, Decimal] = {}
        for note in model.objects.filter(ret__registration=ret.registration_id, against_no__in=named).prefetch_related("lines"):
            key = (_of(note), note.against_no, note.against_date, getattr(note, "counterparty_gstin", ""))
            credited[key] = credited.get(key, ZERO) + (1 if note.note_type == "C" else -1) * sum((x.taxable_value for x in note.lines.all()), ZERO)
        for (kind, number, date, party), credit in sorted(credited.items(), key=lambda x: x[0][1]):
            invoice = next((r for r in kind.objects.filter(ret__registration=ret.registration_id, doc_no=number, doc_date=date).prefetch_related("lines") if getattr(r, "counterparty_gstin", "") == party), None)
            had = sum((x.taxable_value for x in invoice.lines.all()), ZERO) if invoice else None
            if had is not None and credit > had:
                out.append(f"Invoice {number} of {date:%d-%m-%Y} has a taxable value of Rs {rules.rupees(had)}, but its credit notes take off Rs {rules.rupees(credit)}.")
    return out


def candidates(ret: GstReturn, table: str, party: str = "", note_on: str = "", q: str = "") -> dict:
    """The invoices a note can be about, the latest first: of the customer, if one is chosen already."""
    model = {n.TABLE: n for n in NOTES}.get(table)
    if model is None:
        raise BusinessRuleError(f"'{table}' has no notes.")
    if note_on and note_on not in dict(GstNoteUnregistered._meta.get_field("note_on").choices):
        raise BusinessRuleError("About: choose from the list.")
    kind = _of(model(ret=ret, note_on=note_on) if note_on else model(ret=ret))
    found = kind.objects.filter(ret__registration=ret.registration_id, ret__form__in=SALES, doc_date__lte=ret.period_end)
    party, q = party.strip().upper(), q.strip()
    if party and kind is GstInvoice:
        found = found.filter(counterparty_gstin=party)
    if q:
        found = found.filter(Q(doc_no__icontains=q) | Q(counterparty_name__icontains=q))
    rows = list(found.select_related("ret").order_by("-doc_date", "-id")[:SHOWN + 1])
    return {"rows": [{"no": r.doc_no, "date": r.doc_date, "name": r.counterparty_name, "gstin": getattr(r, "counterparty_gstin", ""), "state": getattr(r, "place_of_supply", ""), "value": r.invoice_value, "in": str(r.ret)} for r in rows[:SHOWN]],
            "more": len(rows) > SHOWN}
