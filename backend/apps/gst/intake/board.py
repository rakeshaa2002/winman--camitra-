"""
The staging grid of one import: its lines, where each goes, what is still wrong with it, and what is there already.

Nothing of this is stored. The staged lines hold what was read and what the preparer changed; everything that follows from
them (destination, sums, checks, new or different) is worked out each time, so it is never older than the return itself.

  line   one line of the document
  sum    a line that adds others up: sales to consumers for a state and a rate, purchases of a composition taxpayer for a
         supplier. Its amounts are formulas and can be changed like those of a spreadsheet
"""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from functools import cached_property

from apps.core.exceptions import BusinessRuleError
from apps.imports import staging
from apps.imports.models import StagedImport, StagedItem

from .. import forms, hsn, registrations
from ..models import FORM_NAMES, GstReturn
from ..periods import Period
from ..reading import reading
from . import formulas, routing
from .routing import AMOUNTS, BOOKS, COLUMN_OF, amount, kind_of
from .targets import DIFFERS, NEW, SAME, Cells, Documents, ImsDocuments, ReturnRows, Unit, cells_of

LINE, SUM = "line", "sum"
SUMMED = {"B2C", "B2CE", "NIL", "INW_B2B", "INW_B2BR"}  # where a register goes added up
FIX, OUT = "fix", "out"
REGISTERS = ("TALLY_SALES", "TALLY_PURCHASES")
NIL_COLUMNS = tuple(COLUMN_OF.values())
CENT = Decimal("0.02")  # what adding up figures of two places can be off by


def period_of(imp: StagedImport) -> Period:
    return Period(imp.period_start, imp.period_end, imp.period_type)


def return_of(imp: StagedImport) -> GstReturn:
    """The return it goes into. One that is not there yet is only thought of: it is made at the commit."""
    p = period_of(imp)
    held = GstReturn.objects.filter(registration=imp.registration_id, form=imp.form, period_start=p.start, period_end=p.end).first()
    ret = held or GstReturn(firm=imp.firm, registration=imp.registration, form=imp.form, period_type=p.type, period_start=p.start, period_end=p.end, financial_year=p.financial_year)
    ret.registration = imp.registration
    return ret


class Board:
    def __init__(self, imp: StagedImport, items: list[StagedItem] | None = None):
        """items: lines that are not stored, to be held against the return without an import (reread.py)."""
        self.imp, self.reg, self.period = imp, imp.registration, period_of(imp)
        self.register, self.typed = imp.kind in REGISTERS, imp.kind == "BOOKS_TYPED"
        self.items = list(imp.items.all()) if items is None else items
        self.records = None
        self.ret = return_of(imp) if imp.form not in (BOOKS, "GSTR2A", "GSTR2B", "IMS") else None
        self.target = ImsDocuments(self.reg, imp.form, self.period) if imp.form == "IMS" else Documents(self.reg, imp.form, self.period) if self.ret is None else Cells(self.ret) if imp.kind == "GSTR9_JSON" else ReturnRows(self.ret)
        if self.typed:  # which lines make one document follows from what was typed in them
            for i in self.items:
                c = {**i.data["cells"], **i.data["fixed"]}
                i.data = {**i.data, "cells": c, "doc": "|".join((i.data["sheet"], c.get("counterparty_gstin", ""), str(c.get("doc_no", "")).upper(), c.get("doc_date", ""))) if c.get("doc_no") else ""}
        self.units: list[Unit] = []
        self.of: dict[int, Unit] = {}  # item -> its unit

    @cached_property
    def by_reverse_charge(self) -> set[tuple]:
        from .typed import by_reverse_charge  # which imports this file
        return by_reverse_charge(self.reg)

    # ------------------------------------------------------------ working it out
    def judge(self) -> Board:
        with reading():
            for item in self.items:
                item.verdict, item.worked = self._verdict(item), None
            if self.register:
                self._vouchers()
                self._sums()
            self._units()
            for unit in self.units:
                try:
                    self.target.examine(unit)
                    self.target.compare(unit)
                except BusinessRuleError as exc:
                    unit.problem = exc.message
                    for item in unit.items:
                        item.verdict = routing.Verdict(item.verdict.dest, exc.message, "SHAPE_MISMATCH", "Correct it, or leave the row out.")
            self._worked_out_here()
            self._whole_documents()
        return self

    def _worked_out_here(self):
        """Lines of an HSN summary that the invoices of the return give already are not taken from a file."""
        mine = [u for u in self.units if u.dest == "HSN" and not u.problem]
        if not mine or self.ret is None or self.ret.pk is None or self.ret.form == "GSTR9":
            return
        owned = {(x["supplied_to"], x["hsn_code"], x["gst_rate"]) for x in hsn.from_invoices(self.ret)[0]}
        for u in mine:
            if (u.row.supplied_to, u.row.hsn_code, u.row.gst_rate) in owned:
                u.problem = "Worked out from the invoices of the return"
                for i in u.items:
                    i.verdict = routing.Verdict(u.dest, "The invoices of the return give this line already.", "ENGINE_OWNED", "Nothing to do. If it differs, correct the goods or the invoices.", True)

    def _vouchers(self):
        """What only the whole voucher shows: whether its parts add up to its value."""
        groups = defaultdict(list)
        for item in self.items:
            if item.kind == LINE and not item.dropped:
                groups[item.data.get("doc") or item.key].append(item)
        for lines in groups.values():
            if any(i.data.get("problem") for i in lines):
                continue
            wrong = self._voucher(lines)
            if wrong:
                for item in lines:
                    item.verdict = wrong

    def _voucher(self, lines) -> routing.Verdict | None:
        first = cells_of(lines[0])
        if any(amount(cells_of(i), "taxable_value") < 0 for i in lines):
            return routing.Verdict("", "The amount is negative: a credit note or goods taken back, not an invoice.", "SOURCE_AMBIGUOUS",
                                   "Leave it out here. A note to a registered customer is entered under Credit notes; for other consumers take it off in B2C (others)." if self.imp.kind == "TALLY_SALES" else "Leave it out here, and enter it with the credit notes.")
        value = amount(first, "invoice_value")
        parts = sum((amount(cells_of(i), n) for i in lines for n in AMOUNTS), Decimal(0))
        apart = amount(lines[0].data, "apart")  # in columns the preparer set to NA
        if not value or abs(value - parts) < CENT or apart and abs(value - parts - apart) < CENT:
            return None
        return routing.Verdict("", f"Taxable value and tax add up to {parts:,.2f}, the invoice is {value:,.2f}: {abs(value - parts):,.2f} too {'little' if value > parts else 'much'}.", "BIFURCATION_MISSING",
                               "Look for a column set to NA that belongs to it (round off, freight), or correct the amounts.")

    def _whole_documents(self):
        """A document goes in whole or not at all: if one of its rates needs correcting, the others wait for it."""
        waits = {i.data["doc"] for i in self.items if i.data.get("doc") and not i.dropped and i.verdict.problem and not i.verdict.final}
        if not waits:
            return
        for item in self.items:
            if item.data.get("doc") in waits and not item.verdict.problem and not item.dropped:
                item.verdict = routing.Verdict("", "Another line of this document has to be corrected first.", "SHAPE_MISMATCH", "Correct the other line, or leave the whole document out.")
        held = {id(i) for i in self.items if i.data.get("doc") in waits}
        for unit in self.units:
            if any(id(i) in held for i in unit.items):
                unit.problem = unit.problem or "Another line of this document has to be corrected first."
        self._sums_again(held)

    def _sums_again(self, held: set[int]):
        """Lines that wait do not count in the sums they would have gone into."""
        if not self.register:
            return
        touched = [k for k, rows in self.rows_of.items() if any(id(i) in held for i in rows)]
        for key in touched:
            self.rows_of[key] = [i for i in self.rows_of[key] if id(i) not in held]
        for unit in self.units:
            if unit.items[0].kind == SUM and any(i.key in touched for i in unit.items):
                if not any(self.rows_of[i.key] for i in unit.items):
                    unit.problem = "Every invoice of this line has to be corrected first."
                    continue
                unit.lines, unit.warnings, unit.changes, unit.there = [], [], [], None
                for i in unit.items:
                    i.worked, i.used = self.work_out(i)
                try:
                    self.target.examine(unit)
                    self.target.compare(unit)
                except BusinessRuleError as exc:
                    unit.problem = exc.message

    def _verdict(self, item) -> routing.Verdict:
        d = item.data
        if item.kind == SUM:
            return routing.Verdict(d["dest"])
        if self.typed:
            item.by_reverse_charge = self.by_reverse_charge
            return staging.IMPORTERS[self.imp.kind].verdict(item, self.period)
        if d.get("problem"):  # found while reading
            return routing.Verdict("", d["problem"], d.get("reason", "SHAPE_MISMATCH"), d.get("todo", ""), bool(d.get("final")))
        if not self.register:
            return routing.Verdict(d["dest"]) if self._has(d["dest"]) else routing.Verdict("", f"{FORM_NAMES[self.imp.form]} has no such table: only sales to registered customers, and notes to them.", "SHAPE_MISMATCH", "It goes into GSTR-1 of the quarter: import the file there too.", True)
        late = bool(d.get("late"))
        if self.imp.kind == "TALLY_SALES":
            return routing.sale(cells_of(item), self.reg.state_code, self.period, self.imp.form, late)
        return routing.purchase(cells_of(item), self.period, self.imp.form, late)

    def _has(self, dest: str) -> bool:
        if self.imp.form == "GSTR9":  # its figures by row, and its HSN summary
            return dest.startswith("9.") or dest == "HSN"
        return self.imp.form not in forms.OF_FORM or any(g.key == dest for s in forms.OF_FORM[self.imp.form] for g in s.grids)

    def _sum_key(self, dest: str, c: dict) -> tuple[str, dict]:
        """(name of the added-up line this one goes into, what identifies it)"""
        if dest == "NIL":
            inter = kind_of(c)[1] == "INTER" if kind_of(c)[1] else c["place_of_supply"] != self.reg.state_code
            kind = f"{'INTR' if inter else 'INTRA'}{'B2B' if c.get('counterparty_gstin') else 'B2C'}"
            return f"sum:NIL:{kind}", {"supply_kind": kind}
        rate = f"{amount(c, 'gst_rate').normalize():f}"
        if dest.startswith("INW"):
            return f"sum:{dest}:{c['counterparty_gstin']}:{c['place_of_supply']}:{rate}", {"counterparty_gstin": c["counterparty_gstin"], "counterparty_name": c.get("counterparty_name", ""), "place_of_supply": c["place_of_supply"], "gst_rate": rate}
        return f"sum:{dest}:{c['place_of_supply']}:{c.get('ecom_gstin', '')}:{rate}", {"place_of_supply": c["place_of_supply"], "gst_rate": rate, **({"ecom_gstin": c["ecom_gstin"]} if dest == "B2CE" else {})}

    def _sums(self):
        """Every added-up line that is needed is there, with =ROWS() where the preparer wrote nothing else."""
        self.rows_of: dict[str, list] = defaultdict(list)
        need = {}
        for item in self.items:
            if item.kind == LINE and not item.dropped and not item.verdict.problem and item.verdict.dest in SUMMED:
                key, cells = self._sum_key(item.verdict.dest, cells_of(item))
                self.rows_of[key].append(item)
                need.setdefault(key, (item.verdict.dest, cells))
        there = {i.key: i for i in self.items if i.kind == SUM}
        for key, (dest, cells) in need.items():
            if key not in there:
                columns = NIL_COLUMNS if dest == "NIL" else AMOUNTS
                self.items.append(StagedItem(staged=self.imp, key=key, kind=SUM, label=" ".join(cells.values())[:200], sort_order=len(self.items), data={"dest": dest, "cells": cells, "formulas": dict.fromkeys(columns, formulas.ROWS)}))
        self.items = [i for i in self.items if i.kind != SUM or i.key in need or i.corrected]
        for i in self.items:
            if i.kind == SUM:
                i.verdict = routing.Verdict(i.data["dest"])

    def _record(self, column: str):
        if self.records is None:
            self.records = {r.number: r.data.get("cells", {}) for r in self.imp.records.all()}

        def value(n: int) -> Decimal:
            if n not in self.records:
                raise BusinessRuleError(f"There is no record R{n} in this import.", code="formula")
            return amount(self.records[n], column)
        return value

    def rows_sum(self, key: str, column: str) -> Decimal:
        rows = self.rows_of.get(key, []) if self.register else []
        if column in NIL_COLUMNS:
            return sum((amount(cells_of(i), "taxable_value") for i in rows if COLUMN_OF[kind_of(cells_of(i))[0]] == column), Decimal(0))
        return sum((amount(cells_of(i), column) for i in rows), Decimal(0))

    def work_out(self, item: StagedItem) -> tuple[dict, set[int]]:
        """The cells of an added-up line with its formulas worked out, and the records they name."""
        out, used = dict(cells_of(item)), set()
        for column, text in item.data.get("formulas", {}).items():
            value, records = formulas.work_out(text, self._record(column), lambda c=column: self.rows_sum(item.key, c))
            out[column] = f"{value:f}"
            used |= records
        return out, used

    def _units(self):
        groups: dict[tuple, Unit] = {}
        for item in self.items:
            if item.kind == SUM:
                try:
                    item.worked, item.used = self.work_out(item)
                except BusinessRuleError as exc:
                    item.verdict = routing.Verdict(item.data["dest"], exc.message, "SHAPE_MISMATCH", "Correct the formula.")
                    item.used = set()
            v = item.verdict
            if item.dropped or v.problem or self.register and item.kind == LINE and v.dest in SUMMED:
                continue
            key = self.target.key(v.dest, item.worked or cells_of(item))
            unit = groups.get(key)
            if unit is None:
                unit = groups[key] = Unit(v.dest, key, [])
                self.units.append(unit)
            unit.items.append(item)
            self.of[id(item)] = unit

    # ------------------------------------------------------------ telling it
    def place(self, item) -> str:
        """The tab a line is under."""
        if self.typed:
            return item.data["sheet"]
        if item.dropped or item.verdict.final:
            return OUT
        return FIX if item.verdict.problem else item.verdict.dest

    def ready(self) -> list[Unit]:
        return [u for u in self.units if not u.problem]

    def counts(self) -> dict:
        states = Counter(u.state for u in self.ready())
        return {"new": states[NEW], "same": states[SAME], "differs": states[DIFFERS], "fix": sum(1 for i in self.items if i.verdict.problem and not self._out(i)), "out": sum(1 for i in self.items if self._out(i))}

    @staticmethod
    def _out(item) -> bool:
        return item.dropped or item.verdict.final

    def not_in_file(self) -> dict[str, list]:
        """Rows of the tables it feeds that are in the return but not in the file."""
        if self.typed:  # what is typed in is added to the books, it is never the whole of them
            return {}
        mine = {id(u.there) for u in self.ready() if u.there is not None}
        there = {u.there.pk for u in self.ready() if u.there is not None and hasattr(u.there, "pk")}
        dests = self.imp.layout.get("tables") or sorted({u.dest for u in self.ready()})
        return {d: rows for d in dests if (rows := [r for r in self.target.of_grid(d) if r.pk not in there and id(r) not in mine])}


def due_periods(reg, form: str) -> list[Period]:
    """The periods a file can be imported into, the latest first."""
    from django.utils import timezone

    from ..periods import MONTH, YEAR
    last = min(d for d in (timezone.localdate(), reg.valid_to) if d)
    if form == BOOKS:
        found = Period.each(MONTH, reg.valid_from, last)
    elif form == "GSTR2A":
        found = Period.each(YEAR, reg.valid_from, last)
    else:
        end = Period.containing(YEAR, last).end
        form = "GSTR2B" if form == "IMS" else form  # what is answered there goes into the GSTR-2B of the same period
        found = [d.period for d in registrations.dues(reg, reg.valid_from, end) if d.form == form and d.period.start <= last]
    return sorted(set(found), key=lambda p: p.end, reverse=True)
