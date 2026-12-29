"""
A register out of Tally: one line for each voucher, one column for each ledger.

First the columns are found and assigned (mapping.py), then each voucher is taken apart by rate: one staged line for each rate
its ledgers have, and one for what is without tax. What a voucher does not say (Reverse Charge, Supply Type, State of supply,
Cess) stays blank and is asked for.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from apps.imports.models import StagedImport
from apps.imports.staging import Reading, Unreadable, register

from .. import gstin as gst_number
from . import mapping, sheets
from .base import GstImporter, item
from .mapping import CESS, CGST, DATE, GSTIN, IGST, NA, NAME, NO, NONE, ROUND, SGST, TAXABLE, VALUE

FIELD = {TAXABLE: "taxable_value", IGST: "igst", CGST: "cgst", SGST: "sgst", CESS: "cess"}
TAXES = (IGST, CGST, SGST)
TOTALS = ("total", "grand total", "closing balance", "opening balance", "carried over", "brought forward")
SAMPLE = 200  # rows looked at for a column with GSTINs
PREVIEW = 14  # rows shown around the headings
PAISA = Decimal("0.01")
RUPEE = Decimal(1)
VOUCHER = ("doc_no", "doc_date", "counterparty_name", "counterparty_gstin", "invoice_value", "reverse_charge", "place_of_supply", "ecom_gstin")  # the same for every rate of it


class Register(GstImporter):
    def read(self, imp: StagedImport, opened) -> Reading:
        part = imp.parts.first()
        with part.file.open("rb") as fh:
            book = sheets.read_sheets(part.original_name, fh.read())
        layout = dict(imp.layout)
        known = lambda h: mapping.known(imp.kind, h)  # noqa: E731
        name = layout.get("sheet") if layout.get("sheet") in book else next((n for n, rows in book.items() if sheets.find_headings(rows, known) is not None), None) or next((n for n, rows in book.items() if rows), None)
        rows = book.get(name) or []
        if not rows:
            raise Unreadable(f"{part.original_name}: the workbook is empty.")
        found = sheets.find_headings(rows, known)
        at = layout["row"] - 1 if layout.get("row_by_hand") and 0 < layout.get("row", 0) <= len(rows) else found
        layout.update(sheets=list(book), sheet=name, row=(at if at is not None else 0) + 1, found=found is not None)
        layout["preview"] = [{"number": i + 1, "cells": r} for i, r in enumerate(rows[:max(PREVIEW, (at or 0) + 4)])]
        at = at or 0
        width = max((len(r) for r in rows[at:]), default=0)
        names = sheets.headings(rows[at], rows[at - 1] if at else None, width)
        body = [(n, r) for n, r in enumerate(rows[at + 1:], at + 2) if any(r)]
        used = [i for i in range(width) if i < len(rows[at]) and rows[at][i] or any(i < len(r) and r[i] for _, r in body)]
        names, body = [names[i] for i in used], [(n, [r[i] if i < len(r) else "" for i in used]) for n, r in body]
        gstin_at = mapping.gstin_column(names, [r for _, r in body[:SAMPLE]])
        if gstin_at is None:
            layout.update(columns=[], sections={}, no_gstin=True)
            self.keep_records(imp, [])
            return Reading(status="refused", error=mapping.without_gstin(imp.kind), facts={"layout": layout, "ledger_map": None})
        layout["no_gstin"] = False
        layout["rates"] = mapping.rates(imp.period_start, imp.period_end)
        held = layout.get("columns") or []
        if [e["column"] for e in held] != names:
            held = mapping.propose(names, imp.kind, imp.client_id, gstin_at, layout["rates"])
            imp.ledger_map = None
        layout["columns"], layout["samples"] = held, {n: next((r[i] for _, r in body if r[i]), "") for i, n in enumerate(names)}
        layout["sections"] = {"": names}
        if imp.ledger_map_id is None:
            self.keep_records(imp, [])
            return Reading(status="columns", facts={"layout": layout})
        made, records, skipped = [], [], []
        for n, row in body:
            voucher = _Voucher(n, row, held)
            records.append({"number": n, "row": row, "cells": voucher.known()})
            if voucher.is_total():
                skipped.append(n)
            else:
                made += voucher.lines()
        layout["skipped"] = skipped
        self.keep_records(imp, records)
        return Reading(made, facts={"layout": layout})

    def notice(self, imp: StagedImport) -> str:
        n = len(imp.layout.get("skipped") or [])
        return f"{n} row{'s' if n != 1 else ''} with totals {'were' if n != 1 else 'was'} not taken as invoices." if n else ""


@register
class SalesRegister(Register):
    kind = "TALLY_SALES"


@register
class PurchaseRegister(Register):
    kind = "TALLY_PURCHASES"


class _Voucher:
    """One row of the register, taken apart."""
    def __init__(self, number: int, row: list[str], columns: list[dict]):
        self.n, self.wrong = number, {}
        self.head, self.by_rate = {}, defaultdict(dict)
        self.pooled, self.round, self.apart, self.has_cess = {}, Decimal(0), Decimal(0), any(c["to"] == CESS for c in columns)
        for text, c in zip(row, columns, strict=True):
            to = c["to"]
            if to in (GSTIN, NAME, DATE, NO):
                self.head[to] = text
            elif to == NONE:
                if c["how"] != "structure":  # a ledger that was set to NA on purpose
                    self.apart += self._number(text, "", c["column"]) or 0
            else:
                n = self._number(text, FIELD.get(to, "invoice_value"), c["column"])
                if n is None:
                    continue
                if to == VALUE:
                    self.head[VALUE] = n
                elif to == ROUND:
                    self.round += n
                elif c["rate"] == NA and to != TAXABLE:
                    self.pooled[to] = self.pooled.get(to, Decimal(0)) + n
                else:
                    held = self.by_rate[c["rate"]]
                    held[to] = held.get(to, Decimal(0)) + n

    def _number(self, text, field: str, column: str) -> Decimal | None:
        try:
            return sheets.number(text)
        except ValueError:
            if field:
                self.wrong[field] = f"{column}: '{text}' is not an amount."
            return None

    def known(self) -> dict:
        """The figures of the record that a formula can use."""
        out = {FIELD[to]: f"{sum((x.get(to, Decimal(0)) for x in self.by_rate.values()), self.pooled.get(to, Decimal(0))):f}" for to in FIELD}
        return {**out, "invoice_value": f"{self.head.get(VALUE, Decimal(0)):f}"}

    def is_total(self) -> bool:
        said = {sheets.plain(t) for t in (self.head.get(NAME), self.head.get(DATE), self.head.get(NO)) if t}
        return bool(said & set(TOTALS)) or not said

    def lines(self) -> list[dict]:
        day = ""
        try:
            day = sheets.day(self.head.get(DATE))
        except ValueError:
            self.wrong["doc_date"] = f"Invoice Date: '{self.head[DATE]}' is not a date."
        lines = {r: x for r, x in self.by_rate.items() if any(x.values())}
        value = self.head.get(VALUE)
        if not lines and not value and not any(self.pooled.values()):
            return [item(f"R{self.n}", "", self._cells(day, NA, {}, None), [self.n], doc=f"R{self.n}", problem="A voucher without amounts: it was cancelled.", reason="SHAPE_MISMATCH", todo="Count its number as cancelled in Documents issued.", final=True)]
        problem = self._divide(lines)
        if self.round and lines:
            largest = max(lines.values(), key=lambda x: x.get(TAXABLE, Decimal(0)))
            largest[TAXABLE] = largest.get(TAXABLE, Decimal(0)) + self.round
        if value is None:
            value = sum((v for x in lines.values() for v in x.values()), self.apart)
        if not lines:
            problem = problem or "No amount in a column with a rate of tax: only the total is known."
            lines = {NA: {}}
        out = []
        for rate, x in lines.items():
            more = {}
            if self.wrong:
                more = {"problem": " ".join(self.wrong.values()), "reason": "SHAPE_MISMATCH", "todo": "Type the right one.", "of": sorted(self.wrong)}
            elif problem:
                more = {"problem": problem, "reason": "BIFURCATION_MISSING", "todo": "Enter the amounts from the invoice, or assign the columns again.", "of": [*FIELD.values()]}
            elif not x.get(TAXABLE) and any(x.get(t) for t in TAXES):
                more = {"problem": f"Tax at {rate}%, but no taxable value at that rate.", "reason": "BIFURCATION_MISSING", "todo": "The ledger of the sale and that of the tax have different rates. Assign the columns again, or enter the amounts here.", "of": [*FIELD.values()]}
            out.append(item(f"R{self.n}:{rate}", "", self._cells(day, rate, x, value), [self.n], doc=f"R{self.n}", **({"apart": f"{self.apart:f}"} if self.apart else {}), **more))
        return out

    def _cells(self, day, rate, amounts, value) -> dict:
        return {"doc_no": str(self.head.get(NO) or "").strip().upper(), "doc_date": day.isoformat() if day else "", "counterparty_name": self.head.get(NAME, ""), "counterparty_gstin": gst_number.normalise(self.head.get(GSTIN) or ""),
                "invoice_value": f"{value:f}" if value is not None else "", "gst_rate": rate, **{FIELD[to]: f"{n:f}" for to, n in amounts.items() if n}, **({"cess": f"{amounts.get(CESS, Decimal(0)):f}"} if self.has_cess else {})}

    def _divide(self, lines: dict) -> str:
        """One ledger for the tax of every rate: it is divided by what the rates give, if that comes to the same."""
        if not self.pooled:
            return ""
        taxed = {r: x for r, x in lines.items() if r != NA and Decimal(r)}
        cess = self.pooled.get(CESS)
        if cess:
            if len(taxed) != 1:
                return f"Cess {cess:,.2f} is one amount for {len(taxed) or 'no'} rates of tax."
            only = next(iter(taxed.values()))
            only[CESS] = only.get(CESS, Decimal(0)) + cess
        for to in TAXES:
            pool = self.pooled.get(to)
            if not pool:
                continue
            open_ = {r: x for r, x in taxed.items() if to not in x and x.get(TAXABLE)}
            share = {r: (x[TAXABLE] * Decimal(r) / 100 / (1 if to == IGST else 2)).quantize(PAISA) for r, x in open_.items()}
            if not share or abs(sum(share.values()) - pool) > RUPEE * len(share):
                return f"{dict(mapping.targets(mapping.SALES))[to]} {pool:,.2f} is one amount for every rate, and does not fit the taxable values: they give {sum(share.values(), Decimal(0)):,.2f}."
            last = max(share, key=share.get)
            share[last] += pool - sum(share.values())
            for r, n in share.items():
                open_[r][to] = n
        return ""
