"""
Forms by PAN: making one, changing it, and what became of it.

ONE FORM is one payer, one schedule and one month of deduction. Each joint buyer files a form of their own, for their own share; so does every
instalment. The next instalment and the form of the other buyer are made from the one that is there.
A FILED FORM is locked (models.py, and a trigger in the database). If it was marked by mistake, it stays on record as not filed and a new
draft starts from it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from decimal import Decimal

from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, audit_event
from apps.gst.periods import Period, financial_year, month_start
from apps.gst.rules import rupees

from .. import fields, law, pdf, people, rates, rights
from ..models import (BY_PAN, CONTRACT, HUF, INDIVIDUAL, PROPERTY, PROPERTY_NR, RENT, VDA, Deductee, PanForm, PanFormBuyer, PanFormRow, TdsCertificate, TdsDueDate, TdsFile,
                      TdsSending, masked, pan_form_locked)
from . import boxes, tax
from .boxes import CERT, FIRST, LAST, LUMP, NEXT, PARTS, SHARED, TENANCY_END, YEAR_END

ZERO, WHOLE = Decimal(0), Decimal(100)
C = TdsCertificate
ON_ROW = ("share", "paid_on", "deducted_on", "amount", "before", "in_year", "typed_base", "typed_rate", "surcharge", "cess", "reason", "certificate_no")
AMOUNTS = ("amount", "before", "surcharge", "cess")
DATES = ("paid_on", "deducted_on")
PERSON_ONLY = {RENT, CONTRACT, VDA, PROPERTY_NR}  # by an individual or HUF
OF_PAYEE = ("name", "pan", "pan_state", "kind", "email", "phone", "address", "country", "tin")
MOST = 200


# ---------------------------------------------------------------- making and changing

def _may(client: Client, purpose: str, day: dt.date):
    """Whether this payer uses this form at all."""
    if purpose in PERSON_ONLY and rates.kind_of(client.pan) not in (INDIVIDUAL, HUF):
        raise BusinessRuleError(f"{dict(BY_PAN)[purpose]}: only an individual or HUF uses this form. {client.name} deducts with a TAN.")
    if purpose == PROPERTY_NR and client.residential_status == "non_resident":
        raise BusinessRuleError("Only a buyer who is resident in India uses this form.")
    law.on(day)
    found = [f for f in law.forms() if f.purpose == purpose]
    if purpose == PROPERTY_NR and not any(f.law == law.on(day).code and f.valid_from <= day for f in found):
        first = min(f.valid_from for f in found)
        raise BusinessRuleError(f"Property bought from a non-resident is reported by PAN only from {first:%d-%m-%Y}. Before that the buyer needs a TAN: Form {law.form('NON_RESIDENT', day).number}.")


def open_(client: Client, data: dict, user=None) -> PanForm:
    purpose = data.get("purpose")
    if purpose not in dict(BY_PAN):
        raise BusinessRuleError("Pick what was paid.")
    day = fields.date(data.get("day"), "Date paid or credited", needed=True)
    deducted = fields.date(data.get("deducted_on"), "Date of deduction") or day
    _may(client, purpose, day)
    form = PanForm(firm=client.firm, client=client, purpose=purpose, law=law.on(day).code, fy=financial_year(day), day=day, month=month_start(deducted), demo=client.tans.filter(demo=True).exists())
    if purpose == RENT:
        form.data = {"ends": YEAR_END}
    elif purpose in (PROPERTY, PROPERTY_NR):
        form.data = {"mode": LUMP}
    elif purpose == VDA:
        form.data = {"how": boxes.CASH}
    form.save()
    return form


def open_for_change(form: PanForm):
    if form.locked:
        raise pan_form_locked()


def change(form: PanForm, given: dict):
    open_for_change(form)
    if isinstance(given.get("data"), dict):
        form.data = {**form.data, **boxes.take(boxes.of_form(form), given["data"])}
    if "share" in given:
        form.share = _share(given["share"], "Share of the client")
    if "pay_on" in given:
        form.pay_on = fields.date(given["pay_on"], "Day of payment to the government")
    form.save()
    refresh(form)


def _share(value, name: str) -> Decimal:
    n = fields.rate(value, name)
    if not n:
        raise BusinessRuleError(f"{name}: enter a figure from 0 to 100.")
    return n


def set_buyers(form: PanForm, share, lines: list[dict]):
    """The other tenants or buyers, all at once. A masked PAN is one that did not change."""
    open_for_change(form)
    if form.purpose not in SHARED:
        raise BusinessRuleError("This form has no joint payers.")
    held, keep = {b.pk: b for b in form.buyers.all()}, []
    for x in lines if isinstance(lines, list) else []:
        b = held.get(x.get("id")) or PanFormBuyer(form=form)
        b.name = fields.text(x.get("name"), 75, "Name")
        if not b.name:
            raise BusinessRuleError("Enter the name of the other one, or take the line out.")
        if people.HIDDEN not in str(x.get("pan") or ""):
            b.pan = fields.pan(x.get("pan"))
        if b.pan and b.pan == form.client.pan:
            raise BusinessRuleError(f"{b.name}: this is the PAN of {form.client.name}. The client\'s own share stands above.")
        b.share = _share(x.get("share"), f"Share of {b.name}")
        if b.share >= WHOLE:
            raise BusinessRuleError(f"Share of {b.name}: it has to be under 100.")
        keep.append(b)
    form.share = _share(share, "Share of the client")
    form.save()
    for b in held.values():
        if b not in keep:
            b.delete()
    for b in keep:
        b.save()
    refresh(form)


def _payee(form: PanForm, given: dict, row: PanFormRow | None) -> Deductee:
    """One that is there, or a new one. What was typed about them is saved with them: they are the same person in every form."""
    about = {k: given[k] for k in OF_PAYEE if k in given}
    if given.get("deductee"):
        who = Deductee.objects.filter(client=form.client, pk=given["deductee"]).first()
        if who is None:
            raise BusinessRuleError("This payee is not here any more.")
    else:
        who = row.deductee if row else None
    if who is None:
        pan = fields.pan(given.get("pan"))
        who = people.find(form.client, name=given.get("name") or "", pan=pan)
        if who and not pan and who.pan:
            who = None
    return people.save(form.client, about, who) if about else who


def save_row(form: PanForm, given: dict, row: PanFormRow | None = None) -> PanFormRow:
    open_for_change(form)
    row, new = row or PanFormRow(form=form), row is None
    row.deductee = _payee(form, given, None if new else row) or _nobody()
    known = boxes.of_payee(form)
    got = boxes.take(known, given)
    if new:
        got = {**fresh(form), **{k: v for k, v in got.items() if v != ""}}
    extra = dict(row.extra)
    for k, v in got.items():
        if k not in ON_ROW:
            extra[k] = v
        elif k in DATES:
            setattr(row, k, fields.date(v, "Date"))
        elif k in ("reason", "certificate_no"):
            setattr(row, k, v)
        else:
            setattr(row, k, Decimal(v) if v != "" else ZERO if k in AMOUNTS else None)
    if "amount" in got:
        extra["amount_typed"] = got["amount"] != ""
    row.extra = extra
    values = row_values(row)
    asked = boxes.asked(known, {**form.data, **values})
    if form.purpose == VDA and form.data.get("how") == boxes.KIND:
        row.amount = sum((Decimal(extra.get(k) or 0) for k in ("in_cash", "in_kind", "in_exchange")), ZERO)
    _dates(form, row)
    keys = {b.key for b in asked}
    if row.reason == CERT and "certificate_no" in keys and not row.certificate_no:
        raise BusinessRuleError("Enter the number of the certificate.")
    if row.reason and row.typed_rate is None:
        raise BusinessRuleError("Enter the rate that goes with the reason.")
    if row.reason == boxes.OTHER and not extra.get("reason_text"):
        raise BusinessRuleError("A typed rate needs a reason. Write it down.")
    row.save()
    refresh(form)
    row.refresh_from_db()
    return row


def fresh(form: PanForm) -> dict:
    """What the boxes of a new payee start with: the day of the form, and the share nobody has yet."""
    out = {"paid_on": form.day.isoformat(), "deducted_on": max(form.month, form.day).isoformat()}
    if form.purpose in SHARED:
        left = WHOLE - sum((r.share or ZERO for r in form.rows.all()), ZERO)
        out["share"] = f"{left.normalize():f}" if left > 0 else ""
    return out


def _nobody():
    raise BusinessRuleError("Enter the name.")


def _dates(form: PanForm, row: PanFormRow):
    """A form is of one Act, one year and one month of deduction."""
    if row.paid_on is None:
        raise BusinessRuleError("Date paid or credited is missing.")
    words = law.of_year(form.fy).words
    if financial_year(row.paid_on) != form.fy:
        other = law.on(row.paid_on)
        raise BusinessRuleError(f"{row.paid_on:%d-%m-%Y} is in {other.words['year']} {financial_year(row.paid_on)}, and this form is for {words['year']} {form.fy}. Make another form for it.")
    if row.deducted_on is None:
        raise BusinessRuleError("Date of deduction is missing.")
    if row.deducted_on < row.paid_on:
        raise BusinessRuleError("The tax cannot be deducted before the day of payment or credit.")
    if month_start(row.deducted_on) != form.month:
        raise BusinessRuleError(f"This form is for tax deducted in {form.month:%B %Y}. A deduction on {row.deducted_on:%d-%m-%Y} needs a form of its own.")


def delete_row(row: PanFormRow):
    form = row.form
    open_for_change(form)
    row.delete()
    refresh(form)


def delete(form: PanForm):
    open_for_change(form)
    if form.next_forms.exists():
        raise BusinessRuleError("A later instalment was made from this form. Delete that one first.", code="in_use", status_code=409)
    form.delete()


def refresh(form: PanForm):
    """Works out this form again, and the later drafts of the same payees: a year\'s limit goes over all of them."""
    after = [form]
    counts = PanForm.objects.filter(client=form.client_id, purpose=form.purpose, fy=form.fy).exclude(status=PanForm.NOT_FILED)
    if form.purpose in (CONTRACT, VDA):
        after = list(counts.filter(locked=False).order_by("month", "id"))
        if form.pk not in {f.pk for f in after}:
            after.append(form)
    rows = list(PanFormRow.objects.filter(form__in=counts if form.purpose in (CONTRACT, VDA) else [form.pk]).select_related("deductee").order_by("paid_on", "id"))
    mine = {f.pk: f for f in after}
    for row in rows:
        f = mine.get(row.form_id)
        if f is None:
            continue
        was = (row.amount, row.taxed_on, row.rate, row.tax, row.surcharge, row.cess, row.why)
        tax.work_out(f, row, rows)
        if was != (row.amount, row.taxed_on, row.rate, row.tax, row.surcharge, row.cess, row.why):
            row.save()
    form._prefetched_objects_cache = {}


# ---------------------------------------------------------------- from one form to the next

def _copy(form: PanForm, **changes) -> PanForm:
    new = PanForm(firm=form.firm, client=form.client, purpose=form.purpose, law=form.law, fy=form.fy, day=form.day, month=form.month, share=form.share, data=dict(form.data), previous=form.previous, demo=form.demo)
    for k, v in changes.items():
        setattr(new, k, v)
    return new


def _copy_row(row: PanFormRow, form: PanForm, **changes) -> PanFormRow:
    new = PanFormRow(form=form, **{f: getattr(row, f) for f in ("deductee", *ON_ROW)}, extra=dict(row.extra))
    for k, v in changes.items():
        setattr(new, k, v)
    return new


@transaction.atomic
def next_instalment(form: PanForm, given: dict) -> PanForm:
    """The same property, buyers and sellers; what was paid so far counts as paid before."""
    if form.purpose not in (PROPERTY, PROPERTY_NR) or form.data.get("mode") != PARTS or form.data.get("part") == LAST:
        raise BusinessRuleError("Only an instalment that is not the last one has a next one.")
    if form.status == PanForm.NOT_FILED:
        raise BusinessRuleError("This form was not filed. Go on from the one that took its place.")
    later = form.next_forms.exclude(status=PanForm.NOT_FILED).first()
    if later:
        raise BusinessRuleError("The next instalment is there already.", code="there", status_code=409, details={"id": later.pk})
    day = fields.date(given.get("day"), "Date paid or credited", needed=True)
    deducted = fields.date(given.get("deducted_on"), "Date of deduction") or day
    if day < form.day:
        raise BusinessRuleError("The next instalment cannot be paid before this one.")
    part = given.get("part") if given.get("part") in (NEXT, LAST) else NEXT
    _may(form.client, form.purpose, day)
    new = _copy(form, law=law.on(day).code, fy=financial_year(day), day=day, month=month_start(deducted), previous=form, data={**form.data, "part": part, "prev_ack": form.ack_no})
    new.save()
    _buyers(form, new)
    for r in form.rows.all():
        _copy_row(r, new, paid_on=day, deducted_on=deducted, before=r.before + r.amount, amount=ZERO, typed_base=None, surcharge=ZERO, cess=ZERO, extra={k: v for k, v in r.extra.items() if k != "ack_145"}).save()
    refresh(new)
    return new


def _buyers(form: PanForm, new: PanForm):
    for b in form.buyers.all():
        PanFormBuyer.objects.create(form=new, name=b.name, pan=b.pan, share=b.share)


@transaction.atomic
def for_other(form: PanForm, buyer: PanFormBuyer, client: Client) -> PanForm:
    """The form of a joint buyer, who is a client too: the same property and sellers, with the shares changed round."""
    if form.status == PanForm.NOT_FILED:
        raise BusinessRuleError("This form was not filed. Go on from the one that took its place.")
    if client.pk == form.client_id or (buyer.pan and buyer.pan != client.pan):
        raise BusinessRuleError(f"{client.name} has another PAN than {buyer.name}. Pick the right client.")
    _may(client, form.purpose, form.day)
    new = _copy(form, client=client, share=buyer.share, previous=None, data={k: v for k, v in form.data.items() if k != "prev_ack"})
    new.save()
    PanFormBuyer.objects.create(form=new, name=form.client.name[:75], pan=form.client.pan, share=form.share)
    for b in form.buyers.exclude(pk=buyer.pk):
        PanFormBuyer.objects.create(form=new, name=b.name, pan=b.pan, share=b.share)
    ratio = buyer.share / form.share
    for r in form.rows.select_related("deductee"):
        s = r.deductee
        who = people.find(client, name=s.name, pan=s.pan) or people.save(client, {k: getattr(s, k) for k in OF_PAYEE})
        _copy_row(r, new, deductee=who, amount=(r.amount * ratio).quantize(tax.PAISE), before=(r.before * ratio).quantize(tax.PAISE), typed_base=None, surcharge=ZERO, cess=ZERO, reason="", certificate_no="",
                  typed_rate=r.typed_rate if form.purpose == PROPERTY_NR else None).save()
    refresh(new)
    return new


# ---------------------------------------------------------------- what is still to be put right

def problems(form: PanForm, rows: list[PanFormRow], sums: dict) -> list[dict]:
    """error: the portal would refuse it, or the tax is wrong. note: worth a look."""
    out = []
    say = lambda level, text, where="", row=None: out.append({"level": level, "text": text, "where": where, "row": row})
    for b in boxes.missing(boxes.of_form(form), form.data):
        say("error", f"Enter: {b.label.rstrip('.')}.", b.key)
    if not form.client.address:
        say("note", f"The record of {form.client.name} has no address. The portal takes it from their profile there.")
    if not rows:
        say("error", "Add who was paid.")
        return out
    who = {r.pk: r.deductee.name for r in rows}
    for r in rows:
        p = r.deductee
        for b in boxes.missing(boxes.of_payee(form), {**form.data, **row_values(r)}):
            say("error", f"{who[r.pk]}: enter {b.label[0].lower() + b.label[1:]}.", b.key, r.pk)
        if not p.has_pan:
            say("note", f"{who[r.pk]}: no valid PAN, so the higher rate is used.", "pan", r.pk)
        needed = [k for k in ("phone", "email", "address") if not getattr(p, k)] if form.purpose == PROPERTY_NR else []
        if needed:
            say("error", f"{who[r.pk]}: the portal asks for {' and '.join(needed)} of a seller who lives abroad.", needed[0], r.pk)
        elif not p.address and form.purpose != PROPERTY_NR:
            say("note", f"{who[r.pk]}: no address is entered.", "address", r.pk)
        if r.taxed_on == 0 and r.why.startswith(("Type", "Rates", "Enter")):
            say("error", f"{who[r.pk]}: {r.why}.", "", r.pk)
        elif not r.total:
            say("note", f"{who[r.pk]}: {r.why or 'no tax'}. Without tax no form is needed.", "", r.pk)
        if not form.locked and r.paid_on > clock.today():
            say("note", f"{who[r.pk]}: the day of payment is still to come.", "paid_on", r.pk)
    if form.purpose in SHARED:
        buyers = form.share + sum((b.share for b in form.buyers.all()), ZERO)
        if buyers != WHOLE:
            say("error", f"The shares of {'the tenants' if form.purpose == RENT else 'the buyers'} are {rates.percent(buyers)} together. They have to be 100%.", "buyers")
        payees = sum((r.share or ZERO for r in rows), ZERO)
        if payees != WHOLE:
            say("error", f"The shares of {'the landlords' if form.purpose == RENT else 'the sellers'} are {rates.percent(payees)} together. They have to be 100%.", "share", rows[0].pk)
        for b in form.buyers.all():
            if not b.pan:
                say("error", f"{b.name}: the PAN is missing.", "buyers")
    if law.param("pan_form_one_kind", form.day, form.firm_id) and len({r.deductee.kind == "COMPANY" for r in rows}) > 1:
        say("error", "Companies and other payees cannot stand in one form. Make a second form for one of the two.")
    most = law.param("pan_form_payees", form.day, form.firm_id, form.purpose)
    if most and len({r.deductee_id for r in rows}) > most:
        say("error", f"Form {number(form)} has room for {int(most)} payee. Make a form for each of them.")
    if form.purpose == RENT:
        _rent(form, say)
    if form.purpose in (PROPERTY, PROPERTY_NR) and form.data.get("mode") == PARTS:
        _parts(form, rows, say)
    if form.purpose == VDA and form.data.get("how") == boxes.KIND:
        for r in rows:
            paid = Decimal(r.extra.get("paid_tax") or 0)
            if paid < r.total:
                say("error", f"{who[r.pk]}: {rupees(paid)} was paid before the transfer, and the tax is {rupees(r.total)}. The rest has to be paid before the asset is handed over.", "paid_tax", r.pk)
    if sums["days_late"] and not form.locked:
        say("note", f"The last day was {tax.due(form):%d-%m-%Y}. Interest and late fee are counted up to {sums['as_on']:%d-%m-%Y}.")
    return out


def _rent(form: PanForm, say):
    months, year_end = int(form.data.get("months") or 0), last_month_of(form)
    if months > 12:
        say("error", "A year has 12 months at most.", "months")
    if form.data.get("ends") == YEAR_END and form.month != year_end and form.month < year_end:
        say("error", f"At the end of the year the tax is deducted in {year_end:%B %Y}. For {form.month:%B %Y} pick the end of the tenancy.", "ends")
    if form.data.get("ends") == TENANCY_END and months == 12 and form.month != year_end:
        say("note", "The tenancy ended before March, but 12 months are entered.", "months")
    if tax.money(form, "last_month") > tax.money(form, "value"):
        say("error", "The rent of the last month cannot be more than that of the year.", "last_month")


def last_month_of(form: PanForm) -> dt.date:
    """The last month of the form\'s year."""
    return month_start(Period.year(form.fy).end)


def _parts(form: PanForm, rows, say):
    if form.data.get("part") == FIRST and any(r.before for r in rows):
        say("error", "The first instalment has nothing before it.", "part")
    if form.data.get("part") == LAST and form.purpose == PROPERTY:
        for r in rows:
            paid, price = r.before + r.amount, tax.part_of(form, r, tax.money(form, "value"))
            if paid < price:
                say("note", f"{r.deductee.name}: {rupees(paid)} is paid with this instalment, and the share of the price is {rupees(price)}. Is this the last one?", "amount", r.pk)
    before = form.previous
    if before and not form.locked and before.status == PanForm.DRAFT:
        say("note", "The instalment before this one is not filed yet. Its acknowledgement number is asked for here.", "prev_ack")


# ---------------------------------------------------------------- filing

def number(form: PanForm) -> str:
    return law.form(form.purpose, form.day).number


@transaction.atomic
def mark_filed(form: PanForm, given: dict, receipt: tuple[str, bytes] | None, user):
    """A person filled the form on the portal and paid. The numbers of the receipt come here, and the form is locked."""
    open_for_change(form)
    rows = list(form.rows.select_related("deductee"))
    form.filed_on = fields.date(given.get("filed_on"), "Day of payment", needed=True)
    if form.filed_on > clock.today():
        raise BusinessRuleError("Day of payment: this day has not come yet.")
    if form.filed_on < form.month:
        raise BusinessRuleError("Day of payment: this is before the month of the deduction.")
    form.ack_no, form.paid = _receipt(given)
    sums = tax.totals(form, rows)
    doubts = [p["text"] for p in problems(form, rows, sums) if p["level"] == "error"]
    paid = {k: Decimal(form.paid[k]) for k in ("tax", "interest", "fee")}
    if paid["tax"] != sums["tax"]:
        doubts.append(f"The receipt has {rupees(paid['tax'])} tax, and this form {rupees(sums['tax'])}.")
    if doubts and not fields.yes(given.get("sure")):
        raise BusinessRuleError("Something does not fit yet. Put it right, or record it as it was filed.", code="doubts", status_code=409, details={"doubts": doubts})
    from . import worksheet
    form.save()
    name, _, content = worksheet.as_file(form, "pdf", full=True)
    _keep(form, "REPORT", name, content, "As it was filed")
    if receipt:
        if not receipt[1].startswith(b"%PDF"):
            raise BusinessRuleError("The receipt has to be a PDF.")
        _keep(form, "RECEIPT", *receipt, "")
    form.status, form.locked = PanForm.FILED, True
    form.save()
    audit_event(form, "filed", f"Form {number(form)} recorded as filed on {form.filed_on:%d-%m-%Y}" + (". Recorded although: " + " ".join(doubts) if doubts else ""))
    for later in form.next_forms.filter(locked=False):
        later.data = {**later.data, "prev_ack": form.ack_no}
        later.save()


def _receipt(given: dict) -> tuple[str, dict]:
    ack = fields.text(given.get("ack_no"), 40, "Acknowledgement number")
    if not ack:
        raise BusinessRuleError("Enter the acknowledgement number. It is on the receipt.")
    bsr, serial = fields.text(given.get("bsr"), 7, "BSR code"), fields.text(given.get("serial_no"), 5, "Challan serial number")
    if bsr and not (bsr.isdigit() and len(bsr) == 7):
        raise BusinessRuleError("BSR code: 7 digits.")
    if serial and not serial.isdigit():
        raise BusinessRuleError("Challan serial number: 5 digits.")
    return ack, {"bsr": bsr, "serial_no": serial.zfill(5) if serial else "", **{k: str(fields.amount(given.get(k), label)) for k, label in (("tax", "Tax"), ("interest", "Interest"), ("fee", "Late fee"))}}


def change_receipt(form: PanForm, given: dict):
    """A number was typed wrongly. What was filed stays as it is."""
    if form.status != PanForm.FILED:
        raise BusinessRuleError("This form is not filed yet.", status_code=409)
    if "remarks" in given:
        form.remarks = fields.text(given["remarks"], 300, "Note")
    if "ack_no" in given:
        form.ack_no, form.paid = _receipt({**form.paid, **given})
    form.save()


@transaction.atomic
def not_filed(form: PanForm, reason) -> PanForm:
    """It was marked by mistake, or the payment did not go through. The record stays, and a new draft starts from it."""
    if form.status != PanForm.FILED:
        raise BusinessRuleError("This form is not filed.", status_code=409)
    why = fields.text(reason, 200, "Reason")
    if not why:
        raise BusinessRuleError("Write down why. It stays in the change log.")
    if form.certificates.exists() or form.next_forms.filter(locked=True).exists():
        raise BusinessRuleError("There is a certificate, or a later instalment that is filed. So this one was filed.", status_code=409)
    form.status, form.remarks = PanForm.NOT_FILED, why
    form.save()
    audit_event(form, "not_filed", why)
    new = _copy(form, pay_on=None)
    new.save()
    _buyers(form, new)
    for r in form.rows.all():
        _copy_row(r, new).save()
    form.next_forms.filter(locked=False).exclude(pk=new.pk).update(previous=new)
    refresh(new)
    return new


def _keep(form: PanForm, kind: str, name: str, content: bytes, note: str) -> TdsFile:
    version = form.files.filter(kind=kind).count() + 1
    return TdsFile.objects.create(firm=form.firm, pan_form=form, kind=kind, name=name[-160:], content=content, size=len(content), sha256=hashlib.sha256(content).hexdigest(), version=version, made_here=kind == "REPORT", note=note)


# ---------------------------------------------------------------- the certificate: Form 132, and 16B to 16E before it

def certificate_name(form: PanForm) -> str:
    return law.form(form.purpose, form.day).certificate


def _cert(form: PanForm, payee_id: int) -> TdsCertificate:
    if form.status != PanForm.FILED:
        raise BusinessRuleError("The form has to be filed first.", status_code=409)
    row = next((r for r in form.rows.select_related("deductee") if r.deductee_id == payee_id and r.total), None)
    if row is None:
        raise BusinessRuleError("This payee gets no certificate from this form.")
    return form.certificates.filter(deductee=payee_id).first() or C(pan_form=form, deductee=row.deductee, form=certificate_name(form))


@transaction.atomic
def certificate_state(form: PanForm, payee_id: int, state: str):
    c = _cert(form, payee_id)
    if state not in (C.WANTED, C.ASKED, C.READY_THERE) or c.file_id:
        raise BusinessRuleError("Pick one of: needed, requested, ready.")
    c.state = state
    c.save()


@transaction.atomic
def certificate_file(form: PanForm, payee_id: int, name: str, raw: bytes):
    """Whose certificate it is stands in the file: without the PANs of the payee and of the payer it is not taken."""
    c = _cert(form, payee_id)
    text = "".join("".join(pdf.pages(name, raw)).split()).upper()
    if not c.deductee.pan or c.deductee.pan not in text:
        raise BusinessRuleError(f"The PAN of {c.deductee.name} does not stand in this file. It was not taken.", code="not_theirs", status_code=409)
    if form.client.pan not in text:
        raise BusinessRuleError(f"The PAN of {form.client.name} does not stand in this file. It was not taken.", code="not_theirs", status_code=409)
    others = [r.deductee.name for r in form.rows.select_related("deductee") if r.deductee_id != payee_id and r.deductee.pan and r.deductee.pan in text]
    if others:
        raise BusinessRuleError(f"This file names {others[0]} too. Each certificate has to be a PDF of its own.", code="not_theirs", status_code=409)
    c.file, c.state = _keep(form, "CERTIFICATE", name, raw, f"Form {c.form}, {c.deductee.name}"[:300]), C.HERE
    c.save()


@transaction.atomic
def certificate_given(form: PanForm, payee_id: int, how, on):
    c = _cert(form, payee_id)
    how, day = fields.text(how, 180, "How it was given"), fields.date(on, "Given on", needed=True)
    if not how:
        raise BusinessRuleError("Say how it was given, for example: by e-mail, on paper.")
    if day > clock.today():
        raise BusinessRuleError("Given on: this day has not come yet.")
    c.state, c.sent_to, c.sent_on = C.SENT, how, timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time()))
    c.save()
    TdsSending.objects.create(certificate=c, way=TdsSending.HAND, to=how, state=TdsSending.GONE, on=day, files=[c.file_id] if c.file_id else [])
    audit_event(c, "sent", f"Given in another way to {c.deductee.name}")


def certificates(form: PanForm, rows: list[PanFormRow]) -> list[dict]:
    if form.status != PanForm.FILED:
        return []
    held, day, out = {c.deductee_id: c for c in form.certificates.all()}, tax.due(form, TdsDueDate.CERTIFICATE), []
    for p in {r.deductee_id: r.deductee for r in rows if r.total}.values():
        c = held.get(p.pk)
        state = c.state if c else C.WANTED if p.has_pan else "NO_PAN"
        out.append({"id": p.pk, "name": p.name, "email": p.email, "state": state, "state_label": dict(C.STATES).get(state, "No valid PAN: none is given"), "file": c.file_id if c else None, "given": c.sent_to if c else "",
                    "given_on": c.sent_on.date() if c and c.sent_on else None, "overdue": bool(day and state not in (C.SENT, "NO_PAN") and clock.today() > day)})
    return out


# ---------------------------------------------------------------- for the screens

def row_values(r: PanFormRow) -> dict:
    """The boxes of a payee as they were typed."""
    plain = {k: getattr(r, k) for k in ON_ROW}
    if r.extra.get("amount_typed") is False:
        plain["amount"] = None  # it was worked out from the share, and goes on following it
    return {**r.extra, **{k: "" if v is None or (k in AMOUNTS and not v) else v.isoformat() if isinstance(v, dt.date) else f"{v.normalize():f}" if isinstance(v, Decimal) else str(v) for k, v in plain.items()}}


def with_all(rows):
    return rows.select_related("client", "firm", "previous").prefetch_related("buyers", "certificates", Prefetch("rows", PanFormRow.objects.select_related("deductee")))


def row_json(form: PanForm, r: PanFormRow) -> dict:
    return {"id": r.pk, "deductee": r.deductee_id, "payee": people.as_json(r.deductee), "values": row_values(r), "amount": r.amount, "before": r.before, "taxed_on": r.taxed_on, "rate": r.rate, "tax": r.tax,
            "surcharge": r.surcharge, "cess": r.cess, "total": r.total, "why": r.why, "paid_on": r.paid_on, "deducted_on": r.deducted_on, "share": r.share}


def head(form: PanForm) -> dict:
    f = law.form(form.purpose, form.day)
    return {"id": form.pk, "client": form.client_id, "client_name": form.client.name, "pan": masked(form.client.pan), "demo": form.demo, "purpose": form.purpose, "purpose_label": form.get_purpose_display(), "form": f.number,
            "schedule": f.schedule, "title": f.title, "certificate": f.certificate, "fy": form.fy, "year_word": law.of_year(form.fy).words["year"], "month": form.month, "month_label": f"{form.month:%B %Y}", "status": form.status,
            "status_label": form.get_status_display(), "locked": form.locked, "due": tax.due(form), "ack_no": form.ack_no, "filed_on": form.filed_on}


def as_json(form: PanForm, user) -> dict:
    form = with_all(PanForm.objects.filter(pk=form.pk)).get()
    rows, buyers = list(form.rows.all()), list(form.buyers.all())
    sums = tax.totals(form, rows)
    clients = {c.pan: c.pk for c in Client.objects.filter(firm=form.firm_id, pan__in=[b.pan for b in buyers if b.pan])}
    files = [{"id": f.pk, "kind": f.kind, "kind_label": f.get_kind_display(), "name": f.name, "note": f.note, "at": f.created_at} for f in form.files.defer("content").exclude(kind="CERTIFICATE")]
    links = law.links(form.law)
    can = rights.of(user)
    return {**head(form), "act": law.get(form.law).name, "words": law.of_year(form.fy).words, "day": form.day, "share": form.share, "shared": form.purpose in SHARED, "data": form.data, "pay_on": form.pay_on,
            "boxes": [boxes.as_json(b) for b in boxes.of_form(form)], "payee_boxes": [boxes.as_json(b) for b in boxes.of_payee(form)], "abroad": form.purpose == PROPERTY_NR,
            "countries": [{"value": c.code, "label": c.name} for c in law.codes("COUNTRY", form.law)] if form.purpose == PROPERTY_NR else [],
            "buyers": [{"id": b.pk, "name": b.name, "pan": masked(b.pan), "share": b.share, "client": clients.get(b.pan) if b.pan else None} for b in buyers],
            "rows": [row_json(form, r) for r in rows], "fresh": fresh(form), "payees": [{"id": p.pk, "name": p.name, "pan": masked(p.pan) or p.get_pan_state_display()} for p in Deductee.objects.filter(client=form.client_id).order_by("name")[:MOST]],
            "totals": sums, "problems": [] if form.status == PanForm.NOT_FILED else problems(form, rows, sums), "previous": _link(form.previous), "next": _link(form.next_forms.exclude(status=PanForm.NOT_FILED).first()) if form.pk else None,
            "can_go_on": form.purpose in (PROPERTY, PROPERTY_NR) and form.data.get("mode") == PARTS and form.data.get("part") != LAST and form.status != PanForm.NOT_FILED,
            "paid": form.paid, "remarks": form.remarks, "files": files, "certificates": certificates(form, rows), "certificate_due": tax.due(form, TdsDueDate.CERTIFICATE), "links": links,
            "can": {**can, "CHANGE": can["PREPARE"] and not form.locked}}


def _link(form: PanForm | None) -> dict | None:
    return {"id": form.pk, "month_label": f"{form.month:%B %Y}", "status_label": form.get_status_display(), "ack_no": form.ack_no} if form else None


SHOW = [("draft", "Not filed yet"), ("overdue", "Late"), ("filed", "Filed"), ("certificates", "Certificate still to give")]


def listed(firm, given: dict) -> dict:
    """Every form of the firm. Late and open certificates depend on the day, so they are picked out here and not in the database."""
    rows = PanForm.objects.filter(firm=firm)
    years = sorted(set(rows.values_list("fy", flat=True)), reverse=True)
    if given.get("fy"):
        rows = rows.filter(fy=given["fy"])
    if given.get("purpose") in dict(BY_PAN):
        rows = rows.filter(purpose=given["purpose"])
    if given.get("client"):
        rows = rows.filter(client=given["client"] if str(given["client"]).isdigit() else 0)
    if text := (given.get("search") or "").strip():
        rows = rows.filter(Q(client__name__icontains=text) | Q(rows__deductee__name__icontains=text) | Q(ack_no=text) | Q(client__pan=text.upper())).distinct()
    show = given.get("show")
    if show in ("draft", "overdue"):
        rows = rows.filter(status=PanForm.DRAFT)
    elif show in ("filed", "certificates"):
        rows = rows.filter(status=PanForm.FILED)
    out = []
    for f in with_all(rows):
        lines, line = list(f.rows.all()), head(f)
        certs = certificates(f, lines)
        line |= {"payees": list(dict.fromkeys(r.deductee.name for r in lines)), "tax": sum((r.total for r in lines), ZERO), "late": f.status == PanForm.DRAFT and bool(line["due"]) and clock.today() > line["due"],
                 "to_give": sum(1 for c in certs if c["state"] not in (C.SENT, "NO_PAN")), "given": sum(1 for c in certs if c["state"] == C.SENT), "certificate_late": any(c["overdue"] for c in certs)}
        if (show == "overdue" and not line["late"]) or (show == "certificates" and not line["to_give"]):
            continue
        out.append(line)
    return {"forms": out[:MOST], "total": len(out), "years": years, "purposes": [{"value": k, "label": v} for k, v in BY_PAN], "show": [{"value": k, "label": v} for k, v in SHOW]}
