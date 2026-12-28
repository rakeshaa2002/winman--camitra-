"""
The boxes of each schedule, in the order in which the portal asks for them.

`when` says when a box is asked: every (box, values) has to hold, over the boxes of the form and of the payee together. What was typed in a
box that is not asked any more stays, and does not count.
"""
from __future__ import annotations

from dataclasses import dataclass

from apps.core.exceptions import BusinessRuleError

from .. import fields, law
from ..deductor import Box as Plain
from ..models import CONTRACT, NEW_LAW, PROPERTY, PROPERTY_NR, RENT, VDA

LUMP, PARTS = "LUMP", "PARTS"
FIRST, NEXT, LAST = "FIRST", "NEXT", "LAST"
YEAR_END, TENANCY_END = "YEAR", "TENANCY"
CASH, KIND = "CASH", "KIND"
CERT, OTHER = "CERT", "OTHER"
SHARED = (RENT, PROPERTY, PROPERTY_NR)      # joint payers and payees, each with a share
LATER = (("mode", (PARTS,)), ("part", (NEXT, LAST)))
YES_NO = (("N", "No"), ("Y", "Yes"))


@dataclass(frozen=True)
class Box(Plain):
    when: tuple = ()


def _address(what: str) -> list[Box]:
    return [Box("door", f"{what}: flat or door no.", 25, needed=True), Box("building", "Building", 50), Box("road", "Road", 50), Box("area", "Area", 50), Box("city", "City or district", 50, needed=True),
            Box("state", "State", 2, "list", True, list="STATE"), Box("pincode", "PIN code", 6, "digits", True)]


def _property(agreed: bool, kinds: tuple) -> list[Box]:
    return [
        Box("kind_of", "Type of property", kind="choice", needed=True, options=kinds), *_address("Property"),
        Box("agreed_on", "Date of agreement", kind="date", needed=agreed), Box("registered_on", "Date of registration", kind="date", hint="if there is one yet"),
        Box("value", "Price of the whole property", kind="amount", needed=True, hint="not only the client\'s share"), Box("stamp", "Stamp duty value of the whole property", kind="amount", needed=True),
        Box("mode", "How it is paid", kind="choice", needed=True, options=((LUMP, "In one payment"), (PARTS, "In instalments"))),
        Box("part", "Which instalment", kind="choice", needed=True, options=((FIRST, "First"), (NEXT, "A later one"), (LAST, "Last")), when=(("mode", (PARTS,)),)),
        Box("prev_ack", "Acknowledgement number of the instalment before", 40, needed=True, when=LATER)]


DETAILS = {
    RENT: [Box("kind_of", "What is rented", kind="choice", needed=True, options=(("LAND", "Land"), ("BUILDING", "Building"), ("BOTH", "Land and building"))), *_address("Property"),
           Box("months", "Months rented in this year", 2, "digits", True), Box("ends", "Why the tax is deducted now", kind="choice", needed=True, options=((YEAR_END, "End of the year"), (TENANCY_END, "End of the tenancy"))),
           Box("value", "Rent of the whole property in this year", kind="amount", needed=True, hint="not only the client\'s share"), Box("last_month", "Rent of the last month", kind="amount", needed=True)],
    PROPERTY: _property(True, (("LAND", "Land, not agricultural"), ("BUILDING", "Building or part of it"), ("BOTH", "Both"))),
    PROPERTY_NR: _property(False, (("LAND", "Land, not agricultural"), ("BUILDING", "Building or part of it"), ("BOTH", "Both"))),
    CONTRACT: [],
    VDA: [Box("how", "Paid in", kind="choice", needed=True, options=((CASH, "Money"), (KIND, "Kind, or another virtual asset")))],
}


def _lower(words: dict) -> list[Box]:
    typed = (("reason", (CERT, OTHER)),)
    return [Box("reason", "Lower rate or no tax", kind="choice", options=((CERT, f"Certificate, section {words['lower']}"), (OTHER, "Another reason"))),
            Box("certificate_no", "Certificate number", 15, needed=True, when=(("reason", (CERT,)),)), Box("typed_rate", "Rate %", kind="percent", needed=True, when=typed),
            Box("reason_text", "The reason", 150, needed=True, when=(("reason", (OTHER,)),))]


def _of_payee(purpose: str, words: dict) -> list[Box]:
    share, paid, deducted = Box("share", "Share %", kind="percent", needed=True), Box("paid_on", "Date paid or credited", kind="date", needed=True, hint="the earlier of the two"), Box("deducted_on", "Date of deduction", kind="date", needed=True)
    before = Box("before", "Paid before, in earlier instalments", kind="amount", when=LATER)
    if purpose == RENT:
        return [share, paid, deducted, *_lower(words)]
    if purpose == PROPERTY:
        return [share, before, Box("amount", "Paid now", kind="amount", hint="blank: the share of the price", when=(("mode", (LUMP,)),)), Box("amount", "Paid now", kind="amount", needed=True, when=(("mode", (PARTS,)),)), paid, deducted, *_lower(words)]
    in_year = Box("in_year", "Paid since 1 April, with this payment", kind="amount", hint="blank: counted from the forms here")
    if purpose == CONTRACT:
        return [Box("nature", "For", kind="choice", needed=True, options=(("CONTRACT", "Contract"), ("COMMISSION", "Commission or brokerage"), ("PROFESSIONAL", "Professional service"))), Box("agreed_on", "Date of the contract", kind="date"),
                in_year, Box("amount", "Paid now", kind="amount", needed=True), paid, deducted, *_lower(words)]
    if purpose == VDA:
        money, kind = (("how", (CASH,)),), (("how", (KIND,)),)
        return [Box("moved_on", "Date of transfer", kind="date", needed=True), in_year, Box("amount", "Paid now", kind="amount", needed=True, when=money),
                Box("in_cash", "Of it in money", kind="amount", when=kind), Box("in_kind", "Of it in kind", kind="amount", when=kind), Box("in_exchange", "Of it in another virtual asset", kind="amount", when=kind), paid, deducted,
                Box("paid_tax", "Tax paid before the transfer", kind="amount", needed=True, when=kind), Box("paid_bsr", "BSR code of that challan", 7, "digits", True, when=kind),
                Box("paid_date", "Date of that challan", kind="date", needed=True, when=kind), Box("paid_serial", "Serial number of that challan", 5, "digits", True, when=kind), *_lower(words)]
    return [share, before, Box("amount", "Paid now", kind="amount", needed=True), Box("typed_base", "Amount on which tax is deducted", kind="amount", hint="blank: what is paid now"), paid, deducted,
            Box("gain", "Capital gain of the seller", kind="choice", needed=True, options=(("LONG", "Long-term"), ("SHORT", "Short-term"))), Box("opting_out", "Opting out of the new regime?", kind="choice", options=YES_NO, hint="blank: no"),
            Box("basis", "Rate from", kind="choice", needed=True, options=(("A", "The Act"), ("B", "The treaty"))), Box("typed_rate", "Rate %, without surcharge and cess", kind="percent", needed=True),
            Box("surcharge", "Surcharge", kind="amount"), Box("cess", "Cess", kind="amount"),
            Box("certificate_no", f"Certificate number, section {words['lower']}(1)", 15, hint="if there is one"), Box("certificate_2", f"Certificate number, section {words['lower']}(2)", 15, hint="if there is one"),
            Box("ack_145", f"Acknowledgement number of Form {words['remittance_form']}", 40, hint="if it was filed")]


def of_form(form) -> list[Box]:
    return [b for b in DETAILS[form.purpose] if form.law in b.laws]


def of_payee(form) -> list[Box]:
    return _of_payee(form.purpose, law.of_year(form.fy).words)


def asked(boxes: list[Box], values: dict) -> list[Box]:
    return [b for b in boxes if all(values.get(k) in v for k, v in b.when)]


def missing(boxes: list[Box], values: dict) -> list[Box]:
    return [b for b in asked(boxes, values) if b.needed and values.get(b.key) in (None, "")]


def one(b: Box, value):
    """What was typed, as it is kept: amounts and dates as text that can be read again."""
    if b.kind == "amount":
        n = fields.amount(value, b.label, empty=None)
        return "" if n is None else str(n)
    if b.kind == "percent":
        n = fields.rate(value, b.label)
        return "" if n is None else str(n)
    if b.kind == "date":
        d = fields.date(value, b.label)
        return d.isoformat() if d else ""
    text = fields.text(value, b.size, b.label)
    if b.kind == "digits" and text and not text.isdigit():
        raise BusinessRuleError(f"{b.label}: only digits.")
    if b.kind in ("choice", "list") and text and text not in choices(b):
        raise BusinessRuleError(f"{b.label}: pick one from the list.")
    if b.key == "pincode" and text and len(text) != b.size:
        raise BusinessRuleError(f"{b.label}: {b.size} digits.")
    return text


def choices(b: Box) -> dict:
    return dict(b.options) if b.options else {c.code: c.name for c in law.codes(b.list, NEW_LAW)}


def take(boxes: list[Box], given: dict) -> dict:
    known = {b.key: b for b in boxes}
    return {k: one(known[k], v) for k, v in given.items() if k in known}


def as_json(b: Box) -> dict:
    return {"key": b.key, "label": b.label, "size": b.size, "kind": b.kind, "needed": b.needed, "hint": b.hint, "options": [{"value": k, "label": v} for k, v in choices(b).items()] if b.kind in ("choice", "list") else [],
            "when": [{"key": k, "values": list(v)} for k, v in b.when]}
