"""
The worksheet: every value of the form in the order in which the portal asks for it, ready to be copied.

The names of the boxes are those of the portal (user manuals of Form 141 and of its Schedule E, read on 28-12-2026). For the forms of the old
Act the same values are listed; there the portal\'s own names were not checked. CA
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from apps.gst.paper import TEXT, Paper, Table
from apps.gst.rules import rupees

from .. import law, rates, reports
from ..demo import stamp
from ..models import COMPANY, CONTRACT, NEW_LAW, PROPERTY, PROPERTY_NR, RENT, VDA, PanForm, masked
from . import boxes, service, tax
from .boxes import KIND, LAST, NEXT, PARTS, SHARED

ZERO = Decimal(0)


class Lines(list):
    def put(self, label: str, value, *, copy: str | None = None, secret: tuple | None = None):
        """An amount is shown as people read it and copied without commas; a day as 05-10-2026. secret: a PAN, copied through reveal() only."""
        if value in (None, ""):
            return
        if isinstance(value, Decimal):
            shown, plain = rupees(value), f"{value.normalize():f}" if value else "0"
        elif isinstance(value, dt.date):
            shown = plain = f"{value:%d-%m-%Y}"
        else:
            shown = plain = str(value)
        self.append({"label": label, "value": shown, "copy": "" if secret else plain if copy is None else copy, "secret": {"what": secret[0], "id": secret[1]} if secret else None})


def _boxed(out: Lines, form: PanForm, skip=()):
    for b in boxes.asked(boxes.of_form(form), form.data):
        v = form.data.get(b.key)
        if b.key in skip or v in (None, ""):
            continue
        out.put(b.label, Decimal(v) if b.kind == "amount" else dt.date.fromisoformat(v) if b.kind == "date" else boxes.choices(b).get(v, v) if b.kind in ("choice", "list") else v)


def _row(form: PanForm, r, full: bool) -> Lines:
    out, p, words, x = Lines(), r.deductee, law.of_year(form.fy).words, r.extra
    out.put("PAN", (p.pan if full else masked(p.pan)) or "Not available", secret=("payee", p.pk) if p.pan else None)
    out.put("Name", p.name)
    if form.purpose in SHARED:
        out.put("Share", rates.percent(r.share or ZERO), copy=rates.percent(r.share or ZERO)[:-1])
    if form.purpose in (CONTRACT, VDA, PROPERTY_NR):
        out.put("Contact number", p.phone)
        out.put("E-mail", p.email)
    if form.purpose == PROPERTY_NR:
        out.put("Address outside India", p.address)
        out.put("Country", law.code_name("COUNTRY", form.law, p.country) or p.country)
        out.put("Tax identification number", p.tin)
        out.put("Opting out of the new regime", "Yes" if x.get("opting_out") == "Y" else "No")
        out.put("Type of capital gain", {"LONG": "Long-term", "SHORT": "Short-term"}.get(x.get("gain")))
    if form.purpose == CONTRACT:
        out.put("Nature of payment", {"CONTRACT": "Contract", "COMMISSION": "Commission or brokerage", "PROFESSIONAL": "Professional service"}.get(x.get("nature")))
        out.put("Date of contract", dt.date.fromisoformat(x["agreed_on"]) if x.get("agreed_on") else None)
    if form.purpose == VDA:
        out.put("Date of transfer", dt.date.fromisoformat(x["moved_on"]) if x.get("moved_on") else None)
    last_or_only = form.data.get("mode") != PARTS or form.data.get("part") == LAST
    if form.purpose in (PROPERTY, PROPERTY_NR) and last_or_only:
        out.put("Share of the stamp duty value", tax.part_of(form, r, tax.money(form, "stamp")))
    if form.purpose in (PROPERTY, PROPERTY_NR) and form.data.get("part") in (NEXT, LAST) and form.data.get("mode") == PARTS:
        out.put("Paid in earlier instalments", r.before)
    if form.purpose in (CONTRACT, VDA):
        out.put("Paid since 1 April, with this payment", r.in_year if r.in_year is not None else r.amount + _earlier(form, r))
    if form.purpose == VDA and form.data.get("how") == KIND:
        for k, label in (("in_cash", "In cash"), ("in_kind", "In kind"), ("in_exchange", "In exchange of another virtual asset")):
            out.put(label, Decimal(x.get(k) or 0))
    out.put("Rent of the year" if form.purpose == RENT else "Paid or credited now", r.amount)
    out.put("Date of payment or credit", r.paid_on)
    out.put("Amount on which tax is deducted", r.taxed_on)
    certificate = bool(r.certificate_no)
    out.put(f"Certificate under section {words['lower']}", "Yes" if certificate else "No")
    out.put("Certificate number", r.certificate_no)
    if form.purpose == PROPERTY_NR:
        out.put(f"Certificate number, section {words['lower']}(2)", x.get("certificate_2"))
        out.put(f"Acknowledgement number of Form {words['remittance_form']}", x.get("ack_145"))
    out.put("Rate of tax", rates.percent(r.rate), copy=f"{r.rate.normalize():f}")
    out.put("Tax deducted" + (", with surcharge and cess" if r.surcharge or r.cess else ""), r.total)
    out.put("Date of deduction", r.deducted_on)
    if form.purpose == VDA and form.data.get("how") == KIND:
        for k, label in (("paid_tax", "Tax paid before the transfer"), ("paid_bsr", "BSR code"), ("paid_date", "Date of that challan"), ("paid_serial", "Serial number of that challan")):
            v = x.get(k)
            out.put(label, Decimal(v) if v and k == "paid_tax" else dt.date.fromisoformat(v) if v and k == "paid_date" else v)
    return out


def _earlier(form: PanForm, r) -> Decimal:
    from ..models import PanFormRow
    rows = PanFormRow.objects.filter(form__client=form.client_id, form__purpose=form.purpose, form__fy=form.fy, deductee=r.deductee_id).exclude(form__status=PanForm.NOT_FILED).exclude(pk=r.pk)
    return tax.earlier(form, r, list(rows)).amount


def sections(form: PanForm, full: bool = False) -> list[dict]:
    form = service.with_all(PanForm.objects.filter(pk=form.pk)).get()
    f, rows, words = law.form(form.purpose, form.day), list(form.rows.all()), law.of_year(form.fy).words
    sums, c = tax.totals(form, rows), form.client
    out = []
    add = lambda title, lines, note="": out.append({"title": title, "lines": lines, "note": note}) if lines else None
    start = Lines()
    if form.law == NEW_LAW and rows:
        start.put("Deductee type", "Corporate Deductee" if all(r.deductee.kind == COMPANY for r in rows) else "Non-Corporate Deductee")
    start.put(f"{words['year']} of the transaction", form.fy)
    start.put("Month of deduction", f"{form.month:%B %Y}")
    start.put("Nature of the transaction", f"Schedule {f.schedule}, {f.title}" if f.schedule else f.title)
    add("To begin with", start)
    payer = Lines()
    payer.put("PAN", c.pan if full else masked(c.pan), secret=("payer", form.pk))
    payer.put("Name", c.name)
    payer.put("Address", c.address)
    payer.put("Mobile", c.mobile)
    payer.put("E-mail", c.email)
    add("Who pays", payer, "The portal fills this from the profile of the payer. Compare it.")
    details = Lines()
    _boxed(details, form)
    if form.purpose in (PROPERTY, PROPERTY_NR) and form.data.get("mode") == PARTS and form.data.get("part") == LAST:
        details.put("Paid in all, with this instalment", sum((r.before + r.amount for r in rows), ZERO))
    add({RENT: "The rent", VDA: "The transfer"}.get(form.purpose, "The property"), details)
    if form.purpose in SHARED:
        joint = Lines()
        joint.put(f"{c.name}, share", rates.percent(form.share), copy=rates.percent(form.share)[:-1])
        for b in form.buyers.all():
            joint.put(f"{b.name}, PAN", (b.pan if full else masked(b.pan)) or "Missing", secret=("buyer", b.pk) if b.pan else None)
            joint.put(f"{b.name}, share", rates.percent(b.share), copy=rates.percent(b.share)[:-1])
        add("All tenants" if form.purpose == RENT else "All buyers", joint, "Each of them files a form of their own, for their own share." if len(joint) > 1 else "")
    for n, r in enumerate(rows, 1):
        add(f"{'Landlord' if form.purpose == RENT else 'Seller' if form.purpose != CONTRACT else 'Payee'} {n if len(rows) > 1 else ''}".strip(), _row(form, r, full), r.why)
    deposit = Lines()
    deposit.put("Tax", sums["tax"])
    deposit.put("Interest", sums["interest"])
    deposit.put("Late fee", sums["fee"])
    deposit.put("Total", sums["total"])
    add("Tax to be paid", deposit, f"Interest and late fee are counted for a payment on {sums['as_on']:%d-%m-%Y}." if sums["interest"] or sums["fee"] else "")
    return out


def steps(form: PanForm) -> list[str]:
    f, act = law.form(form.purpose, form.day), law.get(form.law).words["portal_act"]
    return [f"Log in to the e-filing portal with the PAN of {form.client.name}.", f"Open e-File, e-Pay Tax, choose {act} if the portal asks for it, and press New Payment.",
            f"Take the tile of Form {f.number}" + (f" and pick Schedule {f.schedule}." if f.schedule else "."), "Fill the boxes from this list. Look at the preview, choose how to pay, and pay.",
            "Download the receipt. Enter its numbers here under Filed."]


def paper(form: PanForm, full: bool = False) -> Paper:
    f = law.form(form.purpose, form.day)
    tables = []
    for s in sections(form, full):
        t = Table(s["title"], [("Box", TEXT), ("Value", TEXT)], note=s["note"])
        for x in s["lines"]:
            t.add(x["label"], x["value"])
        tables.append(t)
    receipt = [f"Acknowledgement number {form.ack_no}, paid on {form.filed_on:%d-%m-%Y}."] if form.ack_no and form.filed_on else []
    return stamp(Paper(f"Form {f.number}{f', Schedule {f.schedule}' if f.schedule else ''}: worksheet", [form.client.name, f"{f.title}, {form.month:%B %Y}", *receipt], tables,
                 ["A list to fill the form on the portal from. It is not the form, and nothing was sent."]), [form.demo])


def as_file(form: PanForm, ending: str, full: bool = False) -> tuple[str, str, bytes]:
    return reports.as_file(paper(form, full), ending)
