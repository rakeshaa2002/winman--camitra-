"""
The three kinds of place an import writes to, behind one set of steps:

  examine()   what a row would be there, refused with a sentence if it cannot be
  existing()  what is there already
  compare()   new, the same, or with other figures
  write()     enters it

  ReturnRows   the tables of a return. Every change goes through entries.py and the rules of PortalRow, as if it were typed
  Documents    invoices of suppliers: purchases in the books, GSTR-2A, GSTR-2B
  ImsDocuments the same as the Invoice Management System has them, with what was answered about each
  Cells        figures the portal worked out (GSTR-9)
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.imports.models import StagedItem

from .. import entries, forms, ims, lists, rules
from .. import gstin as gst_number
from ..models import EDITED, NOT_SENT, SENT, GstCell, GstImsDocument, GstInwardDocument, GstInwardDocumentLine, GstItem, GstReturn, PeriodAmendment, PortalRow, _plain
from ..reading import once
from .routing import AMOUNTS, BOOKS, EXPORTS, kind_of

NEW, SAME, DIFFERS = "NEW", "SAME", "DIFFERS"
YES = ("yes", "y", "true", "1")
GRIDS = {g.key: g for g in forms.ALL_GRIDS}
LINE_NAMES = {"gst_rate", "taxable_value", *AMOUNTS, "quantity", "item", "cess_rate", "state_cess_rate", "cess_per_unit", "state_cess"}


@dataclass
class Unit:
    """One row of the destination, with the staged lines it is made from."""
    dest: str
    key: tuple
    items: list[StagedItem]
    head: dict = field(default_factory=dict)
    lines: list[dict] = field(default_factory=list)
    keys: dict = field(default_factory=dict)  # GSTR-9: column -> name of the figure in the form
    row: object = None
    name: str = ""
    problem: str = ""
    warnings: list[str] = field(default_factory=list)
    there: object = None
    state: str = ""
    changes: list[dict] = field(default_factory=list)  # [{column, label, old, new}], where it is there with other figures


def cells_of(item: StagedItem) -> dict:
    return item.data.get("cells", {})


def _said(value) -> str:
    return "" if value is None else ("Yes" if value else "No") if isinstance(value, bool) else str(value)


def _by_rate(lines: list[dict]) -> dict[str, dict]:
    """Lines of different goods at one rate count together: the portal and a register know only the rate."""
    out: dict[str, dict] = {}
    for x in lines:
        held = out.setdefault("" if x.get("gst_rate") in (None, "") else _plain(Decimal(str(x["gst_rate"]))), dict.fromkeys(AMOUNTS, Decimal(0)))
        for name in AMOUNTS:
            held[name] += Decimal(str(x.get(name) or 0))
    return out


LABELS = {"taxable_value": "Taxable value", "igst": "IGST", "cgst": "Central Tax", "sgst": "State Tax", "cess": "Cess"}


def line_changes(old: list[dict], new: list[dict], whole: bool = True) -> list[dict]:
    """whole: a rate that is only in the old lines is gone. Otherwise only the rates of the new lines are compared."""
    before, after = _by_rate(old), _by_rate(new)
    out = []
    for rate in sorted({*after, *(before if whole else ())}, key=lambda r: Decimal(r or 0)):
        a, b = before.get(rate), after.get(rate)
        for name in AMOUNTS:
            x, y = a[name] if a else None, b[name] if b else None
            if (x or Decimal(0)) != (y or Decimal(0)) or (a is None or b is None) and name == "taxable_value":
                out.append({"column": name, "rate": rate, "label": f"{LABELS[name]}{f' at {rate}%' if rate else ''}", "old": "" if x is None else _plain(x), "new": "" if y is None else _plain(y)})
    return out


# ---------------------------------------------------------------- the tables of a return

class ReturnRows:
    def __init__(self, ret: GstReturn, by_portal: bool = False):
        self.ret, self.by_portal, self._held = ret, by_portal, {}

    def label(self, dest: str) -> str:
        grid = GRIDS[dest]
        sched = next((s for s in forms.OF_FORM.get(self.ret.form, []) if grid in s.grids), None)
        name = forms.label(self.ret.form, sched.key, self.ret.period) if sched else dest
        return f"{name}: {grid.heading}" if grid.heading else name

    def ref(self, dest: str) -> str:
        grid = GRIDS[dest]
        return grid.ref or next((s.ref for s in forms.OF_FORM.get(self.ret.form, []) if grid in s.grids), "")

    def key(self, dest: str, cells: dict) -> tuple:
        model = PortalRow.tables()[GRIDS[dest].table]
        if model.TABLE in entries.WHAT:
            return (model.TABLE, str(cells.get("doc_no", "")).upper(), cells.get("counterparty_gstin", "") if "counterparty_gstin" in model.KEY else "")
        return (model.TABLE, dest, *(str(cells.get(n) or "") for n in ("span", *model.KEY) if n in cells or n == "span"))

    def separate(self, dest: str) -> bool:
        """One line for each row: a second one is a mistake."""
        return not PortalRow.tables()[GRIDS[dest].table].HAS_LINES

    def merges(self, unit: Unit) -> bool:
        """Totals for a state or a supplier: each rate stands for itself, so the other rates that are there stay."""
        return GRIDS[unit.dest].table not in entries.WHAT and PortalRow.tables()[GRIDS[unit.dest].table].HAS_LINES

    def _fields(self, dest: str, cells: dict) -> tuple[dict, dict]:
        grid = GRIDS[dest]
        model = PortalRow.tables()[grid.table]
        names = {*model.KEY, *model.VALUES, *model.LINKS}
        if cells.get("supply_type"):  # one list in the books, two columns in the return
            kind = kind_of(cells)[0]
            cells = {**cells, "supply_type": kind, **({"export_type": kind} if kind in EXPORTS else {})}
        head = {k: v for k, v in cells.items() if k in names and k not in LINE_NAMES or k in names and not model.HAS_LINES}
        if cells.get("span"):
            head["supply_from"], _, head["supply_to"] = str(cells["span"]).partition("|")
        for name in ("reverse_charge", "igst_same_state", "is_service"):
            if name in head:
                head[name] = str(head[name]).lower() in YES
        head.update({k: v for k, v in grid.fixed.items() if k in names})
        line = {}
        if model.HAS_LINES:
            line = {k: v for k, v in cells.items() if k in LINE_NAMES and k != "item" and v not in (None, "")}
            if cells.get("item"):
                line["item_id"] = self._item(cells["item"])
        return head, line

    def _item(self, name: str) -> int:
        held = once(("goods", self.ret.registration.client_id), lambda: {i.description.lower(): i.pk for i in GstItem.objects.filter(client=self.ret.registration.client_id)})
        found = held.get(" ".join(str(name).lower().split()))
        if found is None:
            raise BusinessRuleError(f"'{name}' is not in the master of goods and services. Add it there, or clear it here.")
        return found

    def examine(self, unit: Unit):
        grid, first = GRIDS[unit.dest], None
        model = PortalRow.tables()[grid.table]
        for item in unit.items:
            head, line = self._fields(unit.dest, unit_cells(unit, item))
            if first is None:
                first = head
            elif model.TABLE in entries.WHAT:
                differs = [n for n in head if head[n] not in (None, "") and first.get(n) not in (None, "") and head[n] != first[n]]
                if differs:
                    raise BusinessRuleError(f"{entries.WHAT[model.TABLE]} No. {head.get('doc_no')} is there more than once with another {', '.join(entries.label(model, n) for n in differs)}. One number is one document.")
                first = {**{k: v for k, v in head.items() if v not in (None, "")}, **{k: v for k, v in first.items() if v not in (None, "")}}
            if model.HAS_LINES:
                unit.lines.append(line)
        if unit.dest == "NIL":  # only the kinds of supply the file knows of
            first = {k: v for k, v in first.items() if v not in (None, "")}
        for column in grid.columns:
            if column.kind == "choice" and not column.read_only and column.name in first and first[column.name] not in dict(forms.kinds_of(grid, column)) and first[column.name] not in ("", None):
                raise BusinessRuleError(f"{column.label}: '{first[column.name]}' is not one of the list.")
            if column.ask and first.get(column.name) in (None, ""):
                raise BusinessRuleError(f"{column.label}: choose from the list.")
            if column.kind == "choice" and column.name not in first and column.name not in grid.fixed and grid.table not in ("HSN", "NIL"):
                first[column.name] = forms.kinds_of(grid, column)[0][0]
        if "ecom_gstin__gt" in grid.where and not first.get("ecom_gstin"):
            raise BusinessRuleError("E-com GSTIN is missing: whose platform was it sold through?")
        if len(unit.items) > 1 and self.separate(unit.dest):
            raise BusinessRuleError("This is in the file twice. Add the two up in one row and leave the other out.")
        rates = [(str(x.get("gst_rate")), x.get("item_id")) for x in unit.lines]
        if len(set(rates)) < len(rates):
            raise BusinessRuleError(f"{self.said(unit, first)} is there twice at the same rate. Add the two up in one row and leave the other out.")
        unit.head = first
        unit.row, made, unit.warnings = entries.examine(self.ret, model.TABLE, {**first, "lines": unit.lines})
        unit.lines = made
        unit.name = entries.said_key(unit.row) if model.TABLE not in entries.WHAT else unit.row.doc_no

    def said(self, unit: Unit, head: dict) -> str:
        return str(head.get("doc_no") or head.get("counterparty_name") or "This row")

    def _existing(self, model) -> dict:
        if model not in self._held:
            rows = model.objects.filter(ret=self.ret) if self.ret.pk else model.objects.none()
            rows = rows.prefetch_related("lines") if model.HAS_LINES else rows
            # the amendment of a total can have the key of a total of this period: what comes in is never the amendment
            self._held[model] = {tuple(getattr(r, n) for n in model.KEY): r for r in rows if not (isinstance(r, PeriodAmendment) and r.is_amendment)}
        return self._held[model]

    def compare(self, unit: Unit):
        model = type(unit.row)
        unit.there = self._existing(model).get(tuple(getattr(unit.row, n) for n in model.KEY))
        if unit.there is None:
            unit.state = NEW
            return
        old = unit.there.copy()
        heads = [n for n in model.VALUES if n in unit.head or n == "invoice_value"]
        unit.changes = [{"column": n, "label": entries.label(model, n), "old": _said(old["head"][n]), "new": _said(_plain(getattr(unit.row, n)))} for n in heads
                        if old["head"][n] != _plain(getattr(unit.row, n)) and not (n in ("counterparty_name", "description") and not getattr(unit.row, n))]
        links = [(n, _plain(getattr(unit.there, n)), _plain(getattr(unit.row, n))) for n in model.LINKS if n in unit.head]
        unit.changes += [{"column": n, "label": entries.label(model, n), "old": _said(old_), "new": _said(new)} for n, old_, new in links if old_ != new]
        news = []
        if model.HAS_LINES:
            merged = self.merges(unit)
            found = line_changes(old["lines"], unit.lines, whole=not merged)
            there = _by_rate(old["lines"])
            news = [c for c in found if merged and c["rate"] not in there]
            unit.changes += [c for c in found if c not in news]
        unit.state = DIFFERS if unit.changes else NEW if news else SAME

    def write(self, unit: Unit, replace: bool) -> PortalRow:
        """Into a row that is there. replace: False where only rates that are not there yet are added to a total."""
        lines, there = unit.lines, unit.there
        there.refresh_from_db()
        if self.merges(unit):
            kept = entries._kept(there)
            if not replace:
                have = {_plain(x["gst_rate"]) for x in kept}
                lines = [*kept, *(x for x in unit.lines if _plain(x["gst_rate"]) not in have)]
            else:
                held = {_plain(Decimal(str(x["gst_rate"]))) for x in unit.lines}
                lines = [*(x for x in kept if _plain(x["gst_rate"]) not in held), *unit.lines]
        head = {n: getattr(unit.row, n) for n in (*unit.row.VALUES, *unit.row.LINKS) if n in unit.head or n == "invoice_value"}
        head = {k: v for k, v in head.items() if not (k in ("counterparty_name", "description") and not v)}
        row, _ = entries.save_row(self.ret, unit.row.TABLE, {**head, **({"lines": lines} if unit.row.HAS_LINES else {})}, there)
        return row

    def write_new(self, units: list[Unit]):
        """Rows that are not there at all, table by table and all at once: a month can have thousands."""
        tables: dict = {}
        for u in units:
            tables.setdefault(type(u.row), []).append(u)
        for model, of in tables.items():
            seen = set()
            for u in of:
                key = tuple(getattr(u.row, n) for n in model.KEY)
                if key in seen:
                    raise BusinessRuleError(f"{entries.said_key(u.row)} is in this return already.", code="twice")
                seen.add(key)
            model.enter(self.ret, [(u.row, u.lines) for u in of])

    def of_grid(self, dest: str) -> list[PortalRow]:
        return list(forms.rows_of(GRIDS[dest], self.ret)) if self.ret.pk else []

    def on_portal(self, unit: Unit, row: PortalRow, facts: dict):
        """The portal has this row, with these figures: from here on what is different is what was changed here."""
        now = row.copy()
        theirs = {"head": {**now["head"], **{n: _plain(getattr(unit.row, n)) for n in unit.head if n in now["head"]}}, "lines": [{**{k: _plain(v) for k, v in x.items()}} for x in unit.lines] or now["lines"]}
        if self.merges(unit):
            here = {_plain(Decimal(str(x["gst_rate"]))) for x in unit.lines}
            theirs["lines"] += [x for x in now["lines"] if x["gst_rate"] not in here]
        same = not line_changes(theirs["lines"], now["lines"]) and theirs["head"] == now["head"]
        row.portal_state, row.portal_copy, row.portal_error = SENT if same else EDITED, theirs, ""
        row.portal_sent_at = row.portal_sent_at or timezone.now()
        if hasattr(row, "irn") and "irn" in facts:
            if row.irn and not facts["irn"]:  # an upload changed it, and the portal took the number off
                row.irn_was = row.irn
            row.irn, row.irn_date = facts["irn"] or "", facts.get("irn_date") or None
        row.save(by_portal=True)


def unit_cells(unit: Unit, item: StagedItem) -> dict:
    return getattr(item, "worked", None) or cells_of(item)


# ---------------------------------------------------------------- invoices of suppliers

class Documents:
    MONEY = ("invoice_value",)

    def __init__(self, reg, source: str, period):
        self.reg, self.source, self.period, self._held = reg, source, period, None

    def label(self, dest: str) -> str:
        return f"{dict(GstInwardDocument.SOURCES)[self.source]}, {self.period.label}"

    def ref(self, dest: str) -> str:
        return ""

    def key(self, dest: str, cells: dict) -> tuple:
        return (cells.get("doc_kind") or "INV", cells.get("counterparty_gstin", ""), str(cells.get("doc_no", "")).upper(), cells.get("doc_date", ""), cells.get("amended", ""))

    def separate(self, dest):
        return False

    def merges(self, unit):
        return False

    def examine(self, unit: Unit):
        c = {k: v for item in reversed(unit.items) for k, v in unit_cells(unit, item).items()}  # what the first line leaves blank, another one can say
        if len({unit_cells(unit, i).get("reverse_charge", "") for i in unit.items}) > 1:
            raise BusinessRuleError(f"{c.get('doc_no')} is there both with and without reverse charge.")
        number, no = c.get("counterparty_gstin", ""), str(c.get("doc_no", "")).strip().upper()
        kind = c.get("doc_kind") or "INV"
        if number and (wrong := gst_number.problem(number)):
            raise BusinessRuleError(wrong)
        if number == self.reg.gstin:
            raise BusinessRuleError("Supplier GSTIN: this is the client's own.")
        if not no or len(no) > GstInwardDocument._meta.get_field("doc_no").max_length:
            raise BusinessRuleError("Invoice No.: missing or too long.")
        try:
            day = dt.date.fromisoformat(str(c.get("doc_date") or ""))
            original = dt.date.fromisoformat(c["original_date"]) if c.get("original_date") else None
            filed = dt.date.fromisoformat(c["supplier_filed_on"]) if c.get("supplier_filed_on") else None
        except ValueError:
            raise BusinessRuleError("Invoice Date: this is not a date.") from None
        seen = set()
        for item in unit.items:
            x = unit_cells(unit, item)
            rate = entries._number(x["gst_rate"], "Tax Rate") if x.get("gst_rate") not in (None, "") else None
            if rate in seen:
                raise BusinessRuleError(f"{no} is there twice{f' at {rate.normalize():f}%' if rate is not None else ''}.")
            seen.add(rate)
            unit.lines.append({"gst_rate": rate, **{n: entries._number(x.get(n), LABELS[n]).quantize(Decimal("0.01")) for n in AMOUNTS}})
        state = c.get("place_of_supply", "")
        if state:
            unit.warnings += entries.state_there(state, day)
        if self.source == BOOKS and kind == "INV":
            for x in unit.lines:
                if state == self.reg.state_code and (not number or gst_number.state_of(number) == state) and x["igst"]:
                    unit.warnings.append("IGST on a supply within the state: look at the invoice.")
                if (x["cgst"] or x["sgst"]) and x["cgst"] != x["sgst"]:
                    unit.warnings.append("Central Tax and State Tax are not equal halves.")
            if str(c.get("reverse_charge", "")).lower() not in YES and any(x["gst_rate"] for x in unit.lines) and not any(x[h] for x in unit.lines for h in ("igst", "cgst", "sgst")):
                unit.warnings.append("No tax on it. If the client pays the tax by reverse charge, set Reverse Charge to Yes: it belongs in B2B RC, not in B2B.")
        value = entries._number(c.get("invoice_value"), "Invoice value").quantize(Decimal("0.01"))
        unit.head = {"supplier_name": c.get("counterparty_name", "")[:200], "place_of_supply": state, "reverse_charge": str(c.get("reverse_charge", "")).lower() in YES, "invoice_value": value or sum((sum(v for k, v in x.items() if k != "gst_rate") for x in unit.lines), Decimal(0)),
                     "itc_available": c.get("itc_available", ""), "itc_reason": c.get("itc_reason", "")[:200], "supplier_filed_on": filed, "irn": c.get("irn", ""), "original_no": c.get("original_no", ""), "original_date": original,
                     "supply_type": lists.stored(lists.NOTE_SUPPLY, c["supply_type"]) or "R" if c.get("supply_type") else "R"}
        unit.row = GstInwardDocument(registration=self.reg, source=self.source, period_type=self.period.type, period_start=self.period.start, period_end=self.period.end, doc_kind=kind, supplier_gstin=number, doc_no=no, doc_date=day,
                                     amended=c.get("amended") == "yes", **unit.head)
        unit.name = no

    def compare(self, unit: Unit):
        if self._held is None:
            rows = GstInwardDocument.objects.filter(registration=self.reg, source=self.source, period_start=self.period.start, period_end=self.period.end).prefetch_related("lines")
            self._held = {tuple(getattr(r, n) for n in r.KEY): r for r in rows}
        unit.there = self._held.get(tuple(getattr(unit.row, n) for n in unit.row.KEY))
        if unit.there is None:
            unit.state = NEW
            return
        names = {"supplier_name": "Supplier", "place_of_supply": "State of supply", "reverse_charge": "Reverse Charge", "supply_type": "Supply Type", "invoice_value": "Invoice value", "itc_available": "ITC available"}
        unit.changes = [{"column": n, "label": said, "old": _said(_plain(getattr(unit.there, n))), "new": _said(_plain(unit.head[n]))} for n, said in names.items() if _plain(getattr(unit.there, n)) != _plain(unit.head[n])]
        unit.changes += line_changes([{f: getattr(x, f) for f in ("gst_rate", *AMOUNTS)} for x in unit.there.lines.all()], unit.lines)
        unit.state = DIFFERS if unit.changes else SAME

    def write_all(self, units: list[Unit]):
        """Many at once: a statement of a year has thousands. What was replaced is listed in the outcome of the import. A document
        that is there stays the same record with other figures, because the reconciliation points at it."""
        there, now = [u for u in units if u.there], timezone.now()
        for u in there:
            for name in GstInwardDocument.VALUES:
                setattr(u.there, name, getattr(u.row, name))
            u.there.updated_at, u.row = now, u.there
        GstInwardDocument.objects.bulk_update([u.row for u in there], [*GstInwardDocument.VALUES, "updated_at"], batch_size=500)
        GstInwardDocumentLine.objects.filter(document__in=[u.row.pk for u in there]).delete()
        GstInwardDocument.objects.bulk_create([u.row for u in units if not u.there], batch_size=500)
        GstInwardDocumentLine.objects.bulk_create([GstInwardDocumentLine(document=u.row, **x) for u in units for x in u.lines], batch_size=1000)

    def of_grid(self, dest):
        return list(GstInwardDocument.objects.filter(registration=self.reg, source=self.source, period_start=self.period.start, period_end=self.period.end))


class ImsDocuments(Documents):
    """Each unit is one document of the file. Its figures are compared like those of a statement; what the portal says about the
    answer is taken in for every one of them, also where the figures are the same (answers)."""
    NAMES = {"original_no": "Original No.", "original_date": "Original date", "place_of_supply": "State of supply", "invoice_value": "Value", **LABELS}

    def label(self, dest: str) -> str:
        return f"Documents in the Invoice Management System, {self.period.label}"

    def key(self, dest: str, cells: dict) -> tuple:
        return (*super().key(dest, cells), cells.get("source_form", ""), cells.get("declared_in", ""))

    def examine(self, unit: Unit):
        c = unit_cells(unit, unit.items[0])
        kind, number, no = c.get("doc_kind") or GstImsDocument.INV, c.get("counterparty_gstin", ""), str(c.get("doc_no", "")).strip().upper()
        if number and (wrong := gst_number.problem(number)):
            raise BusinessRuleError(wrong)
        if number == self.reg.gstin:
            raise BusinessRuleError("Supplier GSTIN: this is the client's own.")
        if not number and kind != GstImsDocument.BOE:
            raise BusinessRuleError("The GSTIN of the supplier is missing.")
        if not no or len(no) > GstImsDocument._meta.get_field("doc_no").max_length:
            raise BusinessRuleError("No.: missing or too long.")
        if len(unit.items) > 1:
            raise BusinessRuleError(f"{no} is there twice.")
        try:
            day, original = dt.date.fromisoformat(str(c.get("doc_date") or "")), dt.date.fromisoformat(c["original_date"]) if c.get("original_date") else None
        except ValueError:
            raise BusinessRuleError("Date: this is not a date.") from None
        if c.get("place_of_supply"):
            unit.warnings += entries.state_there(c["place_of_supply"], day)
        money = lambda n, said: entries._number(c.get(n), said).quantize(Decimal("0.01"))  # noqa: E731
        amounts = {n: money(n, LABELS[n]) for n in AMOUNTS}
        unit.head = {"original_no": c.get("original_no", "")[:30], "original_date": original, "place_of_supply": c.get("place_of_supply", ""), "invoice_value": money("invoice_value", "Value") or sum(amounts.values(), Decimal(0)), **amounts}
        unit.row = GstImsDocument(registration=self.reg, side=GstImsDocument.IN, period_type=self.period.type, period_start=self.period.start, period_end=self.period.end, doc_kind=kind, party_gstin=number, doc_no=no, doc_date=day,
                                  amended=c.get("amended") == "yes", source_form=c.get("source_form", "")[:10], declared_in=c.get("declared_in", "")[:6], **unit.head)
        unit.name = no

    def compare(self, unit: Unit):
        if self._held is None:
            self._held = {ims._key(r): r for r in self.of_grid("")}
        unit.there = self._held.get(ims._key(unit.row))
        unit.changes = [] if unit.there is None else [{"column": n, "label": said, "old": _said(_plain(getattr(unit.there, n))), "new": _said(_plain(unit.head[n]))} for n, said in self.NAMES.items() if _plain(getattr(unit.there, n)) != _plain(unit.head[n])]
        unit.state = NEW if unit.there is None else DIFFERS if unit.changes else SAME

    def of_grid(self, dest):
        return list(ims.rows_of(self.reg, self.period))

    def write_all(self, units: list[Unit]):
        """The figures only. The answers, and the log of both, are in answers()."""

    def answers(self, units: list[Unit], replace: bool) -> list[tuple[str, str]]:
        """Writes the documents with what the portal says about the answer to each. [(document, what the preparer should know)]"""
        known, told = ims.names_known(self.reg, {u.row.party_gstin for u in units}), []
        new, there, was = [], [], {}
        for u in units:
            if u.state == DIFFERS and not replace:
                continue
            row = u.there or u.row
            if u.there is not None:
                was[row.pk] = row._audit_snapshot()
                there.append(row)
                for name, value in u.head.items():
                    setattr(row, name, value)
            else:
                new.append(row)
            row.party_name = known.get(row.party_gstin) or row.party_name
            said = ims.take_state(row, u.items[0].data["came"], u.state == DIFFERS, u.there is None)
            if said:
                told.append((ims.said(row), said))
        GstImsDocument.add_together(new)
        ims.save(there, was, [*ims.SAVED, *GstImsDocument.FACTS, "supplier_filed", "pending_blocked", "reduction_blocked", "portal"], "From the file of the portal")
        return told


# ---------------------------------------------------------------- figures the portal worked out

class Cells:
    """GSTR-9 as the portal has made it up: read-only figures, each of which can be turned into an input (GstCell)."""
    COLUMNS = {"taxable_value": "Taxable value", "igst": "IGST", "cgst": "Central Tax", "sgst": "State Tax", "cess": "Cess"}

    def __init__(self, ret: GstReturn):
        self.ret, self._held = ret, None

    def label(self, dest: str) -> str:
        return f"GSTR-9, table {dest[2:]}"

    def ref(self, dest: str) -> str:
        return dest[2:]

    def key(self, dest: str, cells: dict) -> tuple:
        return (cells.get("place", ""),)

    def separate(self, dest):
        return True

    def merges(self, unit):
        return False

    def examine(self, unit: Unit):
        c = unit_cells(unit, unit.items[0])
        unit.head = {name: entries._number(c[name], said).quantize(Decimal("0.01")) for name, said in self.COLUMNS.items() if c.get(name) not in (None, "")}
        unit.keys = {name: c["place"] if "." in c["place"] else f"{c['place']}.{'value' if name == 'taxable_value' else name}" for name in unit.head}  # as the figures of the form are called (annual.py)
        unit.name, unit.row = c.get("description") or c["place"], c["place"]

    def compare(self, unit: Unit):
        if self._held is None:
            self._held = {c.key: c for c in GstCell.objects.filter(ret=self.ret)} if self.ret.pk else {}
        there = {n: self._held[key] for n, key in unit.keys.items() if key in self._held}
        unit.there = there or None
        unit.changes = [{"column": n, "label": self.COLUMNS[n], "old": _plain(c.portal_value), "new": _plain(unit.head[n])} for n, c in there.items() if c.portal_value != unit.head[n]]
        unit.state = DIFFERS if unit.changes else SAME if len(there) == len(unit.head) else NEW

    def of_grid(self, dest):
        return []

    def write_cells(self, units: list[Unit]):
        entries.pull_cells(self.ret, {u.keys[name]: value for u in units for name, value in u.head.items()})


assert NOT_SENT  # the state of every row that is written here and not by the portal
