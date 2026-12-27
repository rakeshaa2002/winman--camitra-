"""
Which purchase in the books is which entry of GSTR-2B. Nothing is read from or written to the database here.

  the same key            GSTIN of the supplier + invoice number + invoice date                    -> matched, if the figures agree
  nearly the same key     one of the three was typed differently, and the rest leaves no doubt     -> partially matched, INVOICE_DETAILS
  the same key, but other amounts                                                                 -> partially matched, TAX

A pair that is only nearly the same is taken where it is the only one possible. Two invoices of one supplier over the same
amount stay apart: which is which is for the preparer to say.

COMPARED says which field was held against which, and is shown in the software as it is here.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from decimal import Decimal

from .models import BOOKS_ONLY, DETAILS, MATCHED, PARTLY, TAX, TWOB, TWOB_ONLY, GstReconRow
from .periods import year_start

AMOUNTS = GstReconRow.AMOUNTS
CREDIT_NOTE = "CN"
NOTES = (CREDIT_NOTE, "DN")
INVOICES = ("INV", "DN")  # both make the credit larger; one is often entered as the other
KEY_FIELDS = ("doc_kind", "supplier_gstin", "doc_no", "doc_date")
NAMES = {"doc_kind": "Document", "supplier_gstin": "Supplier GSTIN", "doc_no": "Invoice No.", "doc_date": "Invoice Date", "taxable_value": "Taxable value", "igst": "IGST", "cgst": "Central Tax", "sgst": "State Tax", "cess": "Cess",
         "place_of_supply": "State of supply", "reverse_charge": "Reverse Charge", "invoice_value": "Invoice value", "supplier_name": "Supplier"}

# field in the books, field of GSTR-2B (name in its JSON), what is done with the two
COMPARED = [
    ("Supplier GSTIN", "GSTIN of supplier (ctin)", "Has to be the same. Capitals and spaces do not matter"),
    ("Invoice No.", "Invoice number (inum), note number (ntnum)", "Has to be the same. Capitals and spaces do not matter. If only signs or leading zeros differ, the pair is found and shown under Partially Matched"),
    ("Invoice Date", "Invoice date (dt)", "Has to be the same. In a Tally register this is the date of the supplier's invoice only if the client enters that one, and not the day of the voucher"),
    ("Document (invoice, debit note, credit note)", "Table: B2B, CDNR (type of the note)", "Has to be the same. A credit note is never paired with an invoice"),
    ("Taxable value, with round off", "Taxable value (txval)", "May differ by the amount that is ignored"),
    ("IGST, Central Tax, State Tax, Cess: each by itself", "igst, cgst, sgst, cess", "Each may differ by the amount that is ignored. All rates of an invoice together, because GSTR-2B no longer gives the rates"),
    ("State of supply", "Place of supply (pos)", "Has to be the same, if the books have one"),
    ("Reverse Charge", "Reverse charge (rev)", "Has to be the same"),
    ("Invoice value, name of the supplier", "val, trdnm", "Shown, not compared: both are written in too many ways"),
]


def clean(number: str) -> str:
    return re.sub(r"\s", "", number or "").upper()


def bare(number: str) -> str:
    """INV-007/25-26 and inv 7/2526 are the same number to a person: letters and digits only, no zeros in front of a figure."""
    return "".join(part.lstrip("0") or "0" if part.isdigit() else part for part in re.findall(r"\d+|[A-Z]+", clean(number)))


def key_of(row) -> str:
    """The key as one text, for the list of rows that were told apart."""
    return "|".join((row.doc_kind, row.supplier_gstin, row.doc_no, row.doc_date.isoformat(), "A" if row.amended else ""))


def _side(row) -> str:
    return "less" if row.doc_kind == CREDIT_NOTE else "more"


def _exact(r):
    return (r.doc_kind, r.supplier_gstin, clean(r.doc_no), r.doc_date)


def _amounts(r):
    """In whole rupees, to look for candidates. Whether they agree is asked with the tolerance afterwards."""
    return tuple(getattr(r, n) for n in AMOUNTS)


# In this order. Each gives what the two sides must have in common; the amounts are asked in addition where the flag is set
PASSES: list[tuple[Callable, bool]] = [
    (_exact, False),
    (lambda r: (_side(r), r.supplier_gstin, clean(r.doc_no), r.doc_date), False),
    (lambda r: (_side(r), r.supplier_gstin, bare(r.doc_no), r.doc_date), False),
    (lambda r: (_side(r), r.supplier_gstin, bare(r.doc_no), year_start(r.doc_date)), False),
    (lambda r: (_side(r), r.supplier_gstin, r.doc_date), True),
    (lambda r: (_side(r), bare(r.doc_no), r.doc_date), True),
    (lambda r: (_side(r), r.supplier_gstin, year_start(r.doc_date)) if r.doc_kind != "INV" else None, True),
]


def agree(a, b, tolerance: Decimal) -> bool:
    return all(abs(getattr(a, n) - getattr(b, n)) <= tolerance for n in AMOUNTS)


def pair(rows: Iterable, tolerance: Decimal) -> list[tuple]:
    """[(row of GSTR-2B, row of the books)]"""
    twob, books = {}, {}
    for r in rows:
        (twob if r.origin == TWOB else books)[id(r)] = r
    found = []

    def take(a, b):
        found.append((a, b))
        del twob[id(a)], books[id(b)]

    for of, with_amounts in PASSES:
        groups = defaultdict(lambda: ([], []))
        for side, held in ((0, twob), (1, books)):
            for r in held.values():
                key = of(r)
                if key is not None:
                    groups[key][side].append(r)
        for ours, theirs in groups.values():
            _of_group(ours, theirs, with_amounts, tolerance, take)
    return found


def _of_group(theirs: list, ours: list, with_amounts: bool, tolerance: Decimal, take):
    """Rows of both sides that have the key of this pass in common. Only a choice without an alternative is taken."""
    def can(a, b):
        return key_of(a) not in b.apart and (not with_amounts or any(_amounts(a)) and agree(a, b, tolerance))

    if not theirs or not ours:
        return
    if not with_amounts:  # first those that agree in everything, then what is left of one key
        theirs, ours = _taken(theirs, ours, lambda a, b: can(a, b) and agree(a, b, tolerance) and a.doc_date == b.doc_date, take)
    _taken(theirs, ours, can, take)


def _taken(theirs, ours, can, take):
    options = {id(a): [b for b in ours if can(a, b)] for a in theirs}
    wanted = defaultdict(int)
    for of in options.values():
        for b in of:
            wanted[id(b)] += 1
    gone = set()
    for a in theirs:
        of = options[id(a)]
        if len(of) == 1 and wanted[id(of[0])] == 1:
            take(a, of[0])
            gone |= {id(a), id(of[0])}
    return [a for a in theirs if id(a) not in gone], [b for b in ours if id(b) not in gone]


def differences(a, b, tolerance: Decimal) -> tuple[list[str], str]:
    """(columns in which a row of GSTR-2B and one of the books differ, the reason: what identifies them comes before the amounts)"""
    details = [n for n in ("doc_kind", "supplier_gstin", "doc_date") if getattr(a, n) != getattr(b, n)]
    if clean(a.doc_no) != clean(b.doc_no):
        details.append("doc_no")
    if a.place_of_supply and b.place_of_supply and a.place_of_supply != b.place_of_supply:
        details.append("place_of_supply")
    if a.reverse_charge != b.reverse_charge:
        details.append("reverse_charge")
    amounts = [n for n in AMOUNTS if abs(getattr(a, n) - getattr(b, n)) > tolerance]
    return [*details, *amounts], DETAILS if details else TAX if amounts else ""


def replaced(rows: Iterable) -> set[int]:
    """Entries of GSTR-2B that a later one corrects (an amendment): the correction is held against the books, not the first."""
    twob = [r for r in rows if r.origin == TWOB]
    corrected = {(r.supplier_gstin, clean(r.original_no), r.original_date) for r in twob if r.amended and r.original_no} | {(r.supplier_gstin, clean(r.doc_no), r.doc_date) for r in twob if r.amended}
    return {id(r) for r in twob if not r.amended and (r.supplier_gstin, clean(r.doc_no), r.doc_date) in corrected}


def match(rows: list, tolerance: Decimal):
    """Writes status, reason and the columns that differ into the rows, and the row on the other side as `mate`."""
    for r in rows:
        r.status, r.mismatch_reason, r.differs, r.mate = TWOB_ONLY if r.origin == TWOB else BOOKS_ONLY, "", [], None
    old = replaced(rows)
    for a, b in pair([r for r in rows if id(r) not in old], tolerance):
        names, reason = differences(a, b, tolerance)
        for r, other in ((a, b), (b, a)):
            r.status, r.mismatch_reason, r.differs, r.mate = PARTLY if reason else MATCHED, reason, names, other
