"""
Purchases typed in, where the client has no register to export: an import without a file. Three sheets with fixed columns,
B2B, B2B-RC and the notes, on the same staging grid as every other import, so that nothing is in the books before it was
looked over and every cell that was typed is on record.

A line is there as soon as something is typed in it, and gone when it is empty again. Its place is its number on the sheet.
"""
from __future__ import annotations

import datetime as dt
import re

from apps.core.exceptions import BusinessRuleError
from apps.imports.models import StagedImport, StagedItem
from apps.imports.staging import Reading, register

from .. import lists, matching
from ..models import GstInwardDocument, GstSupplier
from ..periods import year_start
from .base import GstImporter
from .board import LINE
from .routing import BOOKS, TAXES, Verdict, amount, purchase_day

KIND, LABEL = "BOOKS_TYPED", "Typed in"
B2B, B2B_RC, NOTES = "B2B", "B2BRC", "NOTES"
SHEETS = {B2B: "B2B", B2B_RC: "B2B-RC (reverse charge)", NOTES: "Dr / Cr notes-B2B"}
MOST = 5000  # lines of one sheet
KEY = re.compile(rf"({'|'.join(SHEETS)}):([1-9]\d{{0,3}})")
NEEDED = {"counterparty_gstin": "GSTIN", "doc_no": "Invoice No.", "doc_date": "Invoice Date", "taxable_value": "Taxable value"}
OF_NOTES = {"doc_kind": "Debit or credit note", "reverse_charge": "Reverse Charge"}
TWIN = {"cgst": "sgst", "sgst": "cgst"}
UNFINISHED = "Complete the line, or clear it."
TO_RC = f"Enter it on the sheet '{SHEETS[B2B_RC]}'"


def place(key: str) -> tuple[str, int]:
    found = KEY.fullmatch(key or "")
    if not found or int(found[2]) > MOST:
        raise BusinessRuleError(f"'{key}' is not a line of these sheets. One sheet has {MOST} lines.")
    return found[1], int(found[2])


def new_item(imp: StagedImport, key: str) -> StagedItem:
    sheet, n = place(key)
    fixed = {} if sheet == NOTES else {"doc_kind": "INV", "reverse_charge": "yes" if sheet == B2B_RC else "no"}
    return StagedItem(staged=imp, key=key, kind=LINE, label=key, sort_order=n, data={"dest": BOOKS, "sheet": sheet, "fixed": fixed, "cells": {}})


def suppliers(imp: StagedImport) -> dict:
    return dict(GstSupplier.objects.filter(client=imp.client_id).values_list("gstin", "name"))


def number_of(gstin: str, no: str, day: dt.date) -> tuple:
    """An invoice of a supplier, however its number is written. Numbers begin again each year."""
    return gstin, matching.bare(str(no)), year_start(day)


def by_reverse_charge(reg) -> set[tuple]:
    """The invoices of which GSTR-2B says that the recipient pays the tax."""
    of = GstInwardDocument.objects.filter(registration=reg, source=GstInwardDocument.S2B, reverse_charge=True, doc_kind="INV")
    return {number_of(*x) for x in of.values_list("supplier_gstin", "doc_no", "doc_date")}


def missing(item: StagedItem) -> list[str]:
    cells = item.data.get("cells", {})
    return [name for name in (*(OF_NOTES if item.data["sheet"] == NOTES else ()), *NEEDED) if cells.get(name) in (None, "")]


def follow(names: dict, item: StagedItem, column: str, value: str, given: set) -> dict:
    """What a typed cell fills in with it: the other half of the tax, and the name of a supplier who is in the master (names:
    by GSTIN). A half that somebody typed is never touched. given: the cells of this line that are typed in the same go."""
    cells, own = item.data["cells"], [c for c in item.data.get("by_itself", []) if c != column]
    twin = TWIN.get(column)
    if twin and twin not in given and (cells.get(twin) in (None, "") or twin in own):
        item.data = {**item.data, "by_itself": [*(c for c in own if c != twin), twin]}
        return {twin: value}
    item.data = {**item.data, "by_itself": own}
    if column == "counterparty_gstin" and value and not cells.get("counterparty_name"):
        return {"counterparty_name": names[value]} if value in names else {}
    return {}


def columns(imp: StagedImport, sheet: str, column, states) -> list[dict]:
    """column: how the grid describes one (service._column)."""
    rates = [f"{r.normalize():f}" for r in lists.rates(imp.period_end)]
    note = sheet == NOTES
    return [*([column("doc_kind", "Note", "choice", [("DN", "Debit note"), ("CN", "Credit note")], asked=True, hint="Of the supplier: a debit note adds to the credit, a credit note takes from it")] if note else []),
            column("counterparty_gstin", "Supplier GSTIN", "gstin"), column("counterparty_name", "Supplier Name"), column("doc_no", "Note No." if note else "Invoice No.", hint="More than one rate: the same number again on the next line, with the other rate"), column("doc_date", "Note Date" if note else "Invoice Date", "date"),
            column("gst_rate", "Tax Rate (%)", "rate", [(r, f"{r}%") for r in rates], hint="Can stay blank: GSTR-2B is compared by the amounts"), column("taxable_value", "Taxable value", "amount"), column("igst", "IGST", "amount"), column("cgst", "Central Tax", "amount"), column("sgst", "State Tax", "amount"), column("cess", "Cess", "amount"),
            *([column("reverse_charge", "Reverse Charge", "yesno", [("yes", "Yes"), ("no", "No")], asked=True, hint="Of the invoice the note is about"), column("supply_type", "Supply Type", "choice", lists.pairs(lists.NOTE_SUPPLY), hint="Blank: Regular")] if note else []),
            column("place_of_supply", "State of supply", "state", states, hint="Can stay blank: then it is not compared"), column("invoice_value", "Note value" if note else "Invoice value", "amount", hint="Can stay blank: then it is the sum of the line")]


@register
class TypedPurchases(GstImporter):
    kind = KIND
    undo = "Correct it under Reconcile, in the row of the purchase."

    def read(self, imp: StagedImport, opened) -> Reading:
        return Reading()

    def verdict(self, item: StagedItem, period) -> Verdict:
        """What is still wrong with a line, before the document it makes is looked at."""
        open_ = missing(item)
        if open_:
            names = NEEDED | OF_NOTES
            return Verdict(BOOKS, f"To fill in: {', '.join(names[n] for n in open_)}.", "SHAPE_MISMATCH", UNFINISHED)
        return purchase_day(item.data["cells"], period) or self._ordinary(item) or Verdict(BOOKS)

    def _ordinary(self, item: StagedItem) -> Verdict | None:
        """The sheet B2B is for invoices on which the supplier charged the tax. One under reverse charge is never taken in there."""
        cells = item.data["cells"]
        if item.data["sheet"] != B2B:
            return None
        if number_of(cells["counterparty_gstin"], cells["doc_no"], dt.date.fromisoformat(cells["doc_date"])) in item.by_reverse_charge:
            return Verdict(BOOKS, "GSTR-2B has this invoice under reverse charge: the client pays the tax on it.", "SOURCE_AMBIGUOUS", f"{TO_RC}. If the supplier reported it wrongly, ask for an amendment.")
        if amount(cells, "gst_rate") and not any(amount(cells, t) for t in TAXES):
            return Verdict(BOOKS, f"{amount(cells, 'gst_rate').normalize():f}%, but no tax on it.", "SOURCE_AMBIGUOUS", f"Type the tax. If the client pays it by reverse charge: {TO_RC[0].lower()}{TO_RC[1:]}.")
        return None

    def notice(self, imp: StagedImport) -> str:
        return ""

    def _confirmed(self, going: dict, replace: bool, clear: bool, confirm: str):
        """What was typed is never lost: a line that is not finished holds the commit back, instead of ending in a report."""
        n = going["fix"]
        if n:
            raise BusinessRuleError(f"{n} line{'s are' if n > 1 else ' is'} not finished. {'Complete them, or clear them' if n > 1 else UNFINISHED[:-1]}: then all of it goes into the books.", code="unfinished")
        if not going["new"] and not going["same"] and not going["differs"]:
            raise BusinessRuleError("Nothing is typed in yet.")
        super()._confirmed(going, replace, False, confirm)
