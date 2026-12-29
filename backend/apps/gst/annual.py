"""
GSTR-9 and GSTR-9C as forms: which rows there are in a year, and what stands in them.

WHICH ROWS come from tables (GstFormYear, GstFormSchedule, GstFormLine), never from this file. One code shows FY 2018-19 with
the turnover before GST gone and an auditor who signs, and FY 2024-25 with neither. A row here is known by its key; the
number the form gives it is on the screen (9 Ref., 9C Ref.) and is out of order there, because rows are put together by what
they mean.

WHAT STANDS IN THEM, first that is there:
  what the portal sent (GstCell, pink, turned into an input by hand only)
  what was typed (GstFigure)
  what is worked out here: from the returns of the year and of the window after it (yearend.py), or from GSTR-9 as filed

An optional row that is not entered by itself goes into another one, which the table names (folds_into): so nothing gets lost
by leaving the optional items off. A row with a figure in it is always shown.

Once a return is filed, everything that was worked out for it is kept with it (GstReturn.frozen). A change in a return of the
next year does not reach back into it.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import entries, figures, rules, settings, yearend
from .models import FORM_NAMES, GstChallan, GstFormLine, GstFormSchedule, GstFormYear, GstInwardDocument, GstReturn, GstYearAdjustment, GstYearDecision
from .periods import YEAR, Period
from .reading import once
from .sums import HEADS, VALUES, ZERO
from .yearend import NO_TAX, T10, T11, WITH_NOTES

FORMS = ("GSTR9", "GSTR9C")
T13 = "T13"
NAMES = {**figures.NAMES, "payable": "Tax payable", "cash": "Paid through cash", "by_igst": "Paid through ITC: IGST", "by_cgst": "Paid through ITC: Central Tax", "by_sgst": "Paid through ITC: State Tax", "by_cess": "Paid through ITC: Cess",
         "total_paid": "Total tax paid", "difference": "Difference", "paid": "Paid", "interest": "Interest", "penalty": "Penalty", "fee": "Late fee / Others", "ledger": "In the cash ledger", "short": "Still to be paid",
         "amount": "Amount", "itc_total": "Total ITC", "itc_eligible": "Eligible ITC availed"}
NEEDS = {"igst": "show_igst", "cess": "show_cess"}
OUTWARD = ("4A", "4B", "4C", "4D", "4E", "4F")  # what the taxpayer supplies and pays tax on
UNTAXED = ("5A", "5B", "5C", "5D", "5E", "5F")
NOT_TAXED = "NT"  # what table 5 has once for all its rows: adjustments, and what the next year declared
WORKED_OUT_COLUMNS = ("total_paid", "difference", "short")
SHARED = ("4I", "4J", "4K", "4L")  # one figure on the portal, one for each schedule here
FIRST_ROWS = (*OUTWARD, "4G", "4G1", "6A")  # what the portal fills by itself: pink as soon as there is a figure
NAMED = ("5O+", "5O-")  # rows of the form that can be several things, each with its name
ONE_OF_THEM = re.compile(r"5O[+-]~\d{1,2}")


# ---------------------------------------------------------------- what the form is in that year

def _held(model, form: str, on, **more) -> list:
    return list(model.objects.filter(form=form, valid_from__lte=on, **more).filter(Q(valid_to=None) | Q(valid_to__gte=on)))


def year_of(form: str, on) -> GstFormYear:
    found = once(("form year", form, on), lambda: _held(GstFormYear, form, on))
    if not found:
        raise BusinessRuleError(f"What {FORM_NAMES[form]} consists of in the year from {on:%d-%m-%Y} is not entered.", code="no_form")
    return found[0]


def schedules(form: str, on) -> list[GstFormSchedule]:
    return once(("form schedules", form, on), lambda: _held(GstFormSchedule, form, on))


def lines(form: str, on) -> list[GstFormLine]:
    return once(("form lines", form, on), lambda: _held(GstFormLine, form, on))


def source_of_8a(on) -> str:
    """The statement table 8A of that year is made of: the form names it."""
    row = next((x for x in lines("GSTR9", on) if x.key == "8A"), None)
    return GstInwardDocument.S2B if row and "GSTR-2B" in row.label else GstInwardDocument.S2A


def schedule(ret: GstReturn, key: str) -> GstFormSchedule:
    found = next((s for s in schedules(ret.form, ret.period_start) if s.key == key), None)
    if found is None:
        raise BusinessRuleError(f"{ret} has no schedule '{key}'.", status_code=404)
    return found


def label(form: str, key: str, period) -> str:
    """The name of an annual form (key blank) or of one of its schedules, as it is in that year."""
    if not key:
        return {"GSTR9": "GSTR-9 Annual return", "GSTR9C": "GSTR-9C Reconciliation statement"}[form]
    found = next((s for s in schedules(form, period.start) if s.key == key), None)
    return said(found.label, period.financial_year) if found else key


def said(text: str, fy: str) -> str:
    return text.replace("{window}", yearend.window(fy).label) if "{window}" in text else text


# ---------------------------------------------------------------- one form, worked out

def _zero(columns=VALUES) -> dict:
    return dict.fromkeys(columns, ZERO)


def _plus(*of: dict) -> dict:
    out = defaultdict(lambda: ZERO)
    for x in of:
        for k, v in x.items():
            out[k] += v
    return dict(out)


def _less(a: dict, b: dict) -> dict:
    return _plus(a, {k: -v for k, v in b.items()})


DATED = ("What the filed returns of the year say stands here. What is missing in them or wrong is entered in 'Adjustments required but not included above', with its date: "
         "a transaction of the preceding financial year has no place in items 4 to 7.")


class Annual:
    """What both forms have in common: rows of the year, figures by key, and how they are laid out."""

    def __init__(self, ret: GstReturn):
        self.ret, self.reg, self.fy, self.on = ret, ret.registration, ret.financial_year, ret.period_start
        self.sheet = figures.Sheet(ret)
        self.lines = {x.key: x for x in lines(ret.form, self.on)}
        self.given: dict[str, dict] = {}
        self.sources: dict[str, str] = {}
        self.notes: dict[str, str] = {}
        self.done: dict[str, dict] = {}  # rows that are worked out here and cannot be typed
        self.own = {k.rpartition(".")[0] for k, v in self.sheet.typed.items() if v} | {k.rpartition(".")[0] for k, c in self.sheet.portal.items() if c.value or c.converted}
        kept = ret.frozen
        if kept:
            self.given = {k: {c: Decimal(v) for c, v in of.items()} for k, of in kept["given"].items()}
            self.sources = dict(kept.get("sources") or {})
        else:
            self.work_out()
        self.add_up()

    def work_out(self):
        raise NotImplementedError

    def add_up(self):
        raise NotImplementedError

    # which rows

    def entered_by_itself(self, line: GstFormLine) -> bool:
        return self.ret.optional_items

    def shows(self, key: str) -> bool:
        line = self.lines.get(key)
        if line is None:
            return False
        return not line.optional or self.entered_by_itself(line) or self.actual(key) in self.own

    def actual(self, key: str) -> str:
        """Where the figures of a row are. The portal has one figure for the notes (and one for the amendments) of all taxable
        supplies; it is that of the one schedule that has any."""
        shared, _, base = key.partition("@")
        if shared in SHARED and base and any(k.startswith(f"{shared}.") for k in self.sheet.portal):
            others = [f"{shared}@{b}" for b in WITH_NOTES if b != base]
            here = f"{shared}@{base}" in self.own or any(self.given.get(f"{shared}@{base}", {}).values())
            elsewhere = any(k in self.own or any(self.given.get(k, {}).values()) for k in others)
            if not elsewhere and (here or base == WITH_NOTES[0]):
                return shared
        return key

    # figures

    def give(self, key: str, of: dict, source: str = "", into: str = "", times: int = 1):
        """What is worked out for a row. If the row is optional and not entered, it goes where its amount belongs then."""
        line = self.lines.get(key)
        if line is None:
            return
        if not self.shows(key):
            target = into or line.folds_into
            if not target:
                return
            minus = line.section == "MINUS" and self.lines[target].section != "MINUS"
            return self.give(target, of, source, times=-times if minus else times)
        mine = self.given.setdefault(key, _zero(line.names))
        for c in line.names:
            mine[c] = mine.get(c, ZERO) + times * of.get(c, ZERO)
        if source:
            self.sources[key] = source

    def number(self, key: str, column: str) -> Decimal:
        return self.sheet.number(f"{self.actual(key)}.{column}", self.given.get(key, {}).get(column))

    def of(self, key: str) -> dict:
        """The figures of a row, whatever stands in it. A row that is not there is nothing."""
        if key in self.done:
            return self.done[key]
        line = self.lines.get(key)
        if line is None or not self.shows(key):
            return _zero(line.names if line else ())
        return {c: self.number(key, c) for c in line.names}

    def sum(self, *keys: str) -> dict:
        return _plus(*(self.of(k) for k in keys))

    def put_down(self, key: str, of: dict):
        self.done[key] = of

    # on the screen

    def blocks(self, sched: GstFormSchedule) -> list[dict]:
        out, by_block = [], {}
        for line in (x for x in self.lines.values() if x.schedule == sched.key and self.shows(x.key)):
            by_block.setdefault(line.block, []).append(line)
        notes = [said(n, self.fy) for n in sched.notes.splitlines()]
        for title, mine in by_block.items():
            sections = {x.section for x in mine}
            headed = "MINUS" in sections and sched.key != "ITC"
            plus, minus = ("Additions:", "Deductions:") if sched.key == "TURN" else ("Add:", "Less:")
            columns = list(dict.fromkeys(c for x in mine for c in x.names if c != "text"))
            order = {c: i for i, c in enumerate((*NAMES,))}
            if set(columns) <= set(VALUES):
                columns.sort(key=order.get)
            rows, last = [], None
            for x in mine:
                if headed and x.section != last and x.section in ("PLUS", "MINUS"):
                    rows.append(figures.heading(plus if x.section == "PLUS" else minus))
                last = x.section
                rows += [self.row(x), *self.below(x)]
            nine, inner = self.ret.form == "GSTR9", sched.key == "TURN"
            names = NAMES if nine else {**NAMES, "value": "Amount"} if columns == ["value"] else NAMES
            out.append({"title": said(title, self.fy), "ref": "", "ref_label": "9 Ref." if nine else "9C Ref.", "first": "Description" if nine else said(sched.label, self.fy) if len(by_block) == 1 else "Particulars", "inner": inner,
                        "columns": [{"name": c, "label": names[c], "needs": NEEDS.get(c, "")} for c in columns], "rows": [{**r, "inner": True} if inner and r.pop("listed", False) else r for r in rows], "notes": []})
        if out:
            out[-1]["notes"] = [n for n in notes if n]
        return out

    def row(self, line: GstFormLine) -> dict:
        label, key = said(line.label, self.fy), self.actual(line.key)
        out = {"key": line.key, "label": label, "ref": line.ref, "note": self.notes.get(line.key, line.note), "optional": line.optional, "cells": {}, **({"listed": True} if line.schedule == "TURN" and line.section in ("PLUS", "MINUS") else {})}
        if line.names == ["text"]:
            held = self.texts.get(line.key, "")
            return {**out, "kind": "text", "text": held, "editable": not self.sheet.locked, "needed": any(self.of(line.folds_into).values()), "about": line.folds_into}
        if line.key in self.done:
            strong = "sub" if line.section == "TOTAL" else "computed"
            return {**out, "kind": strong, "cells": {c: {"value": self.done[line.key].get(c, ZERO), "editable": False} for c in line.names}, **({"go": self.goes[line.key]} if line.key in self.goes else {})}
        given, cells = self.given.get(line.key), {}
        for c in line.names:
            if c in WORKED_OUT_COLUMNS:
                cells[c] = {"value": self.across(line.key, c), "editable": False}
                continue
            twin = figures.TWIN.get(c) if c in figures.TWIN and figures.TWIN[c] in line.names else ""
            cells[c] = self.sheet.cell(f"{key}.{c}", f"{label}, {NAMES[c]}", None if given is None else given.get(c, ZERO), low=self.lowest(line, c), twin=f"{key}.{twin}" if twin else "", from_=self.sources.get(line.key, ""))
            if line.key in self.dated and given is not None and not cells[c].get("portal"):
                self.sheet.inputs[f"{key}.{c}"]["shut"] = DATED
                cells[c]["editable"] = cells[c]["editable"] and f"{key}.{c}" in self.sheet.typed  # one that was typed before can be cleared
            if cells[c].get("portal") and given is not None and given.get(c, ZERO) != cells[c]["value"]:
                cells[c]["ours"] = given.get(c, ZERO)
        return {**out, "kind": "input", "cells": cells, **({"pink": True} if line.key in FIRST_ROWS and any(not c["editable"] for c in cells.values()) else {})}

    def below(self, line: GstFormLine) -> list[dict]:
        """Rows that stand under a row of the form and belong to it."""
        return []

    goes: dict[str, str] = {}
    dated: set[str] = set()  # rows for which the returns are the source: they are not typed over, a difference has a date

    def lowest(self, line: GstFormLine, column: str) -> int | None:
        return None

    def across(self, key: str, column: str) -> Decimal:
        return ZERO

    @property
    def texts(self) -> dict[str, str]:
        if not hasattr(self, "_texts"):
            self._texts = dict(self.ret.texts.values_list("key", "text")) if self.ret.pk else {}
        return self._texts

    def reason_for(self, total: str) -> str:
        """Where the reason for this difference is written. Blank: it needs none."""
        return next((k for k, x in self.lines.items() if x.names == ["text"] and x.folds_into == total), "")

    def freeze(self) -> dict:
        return {"given": {k: {c: f"{v:f}" for c, v in of.items()} for k, of in self.given.items()}, "sources": self.sources}


# ---------------------------------------------------------------- GSTR-9

FROM_RETURNS, FROM_SUMMARY = "the GSTR-1 of the year", "the GSTR-3B of the year"


class Gstr9(Annual):
    goes = {f"adj@{b}": "adjust" for b in (*OUTWARD, "4G", "4G1", NOT_TAXED)}
    dated = {*OUTWARD, "4G", *UNTAXED, *(f"{x}@{b}" for x in SHARED for b in WITH_NOTES), "5H", "5I", "5J", "5K"}

    def __init__(self, ret):
        self.adjusted = defaultdict(_zero)
        for a in ret.year_adjustments.all() if ret.pk else []:
            for v, name in zip(VALUES, ("taxable_value", *HEADS), strict=True):
                self.adjusted[a.line][v] += getattr(a, name)
        self.decisions = {d.source: d for d in ret.year_decisions.all()} if ret.pk else {}
        super().__init__(ret)

    # what the returns say

    def work_out(self):
        reg, fy = self.reg, self.fy
        d, s, across = yearend.declared(reg, fy), yearend.summaries(reg, fy), yearend.credit_across(reg, fy)
        self.year, self.found = d, yearend.later(reg, fy)
        self.changes5 = defaultdict(_zero)  # notes and amendments of what bears no tax, by what they are about
        if d.returns:
            for x in (*OUTWARD, *UNTAXED, *(f"{x}@{b}" for x in SHARED for b in WITH_NOTES), "5H", "5I", "5J", "5K"):
                self.give(x, {}, FROM_RETURNS)
            for (line, base), of in d.lines.items():
                shared = line in SHARED
                self.give(f"{line}@{base}" if shared else line, of, FROM_RETURNS, into=base)
                if base in NO_TAX and line != base:
                    self.changes5[base] = _plus(self.changes5[base], {k: v * (-1 if line in ("5H", "5K") else 1) for k, v in of.items()}) if self.shows(line) else self.changes5[base]
        if s["returns"]:
            self._credit(s, across)
        self._next_year()
        source = source_of_8a(self.on)
        credit, n = yearend.per_statement(reg, fy, source)
        if n:
            self.give("8A", credit, f"{n} document{'s' if n != 1 else ''} of the year in {'GSTR-2B' if source == GstInwardDocument.S2B else 'GSTR-2A'}")
        if across["reconciled"]:
            later, note = across["later"], "the reconciliations with GSTR-2B of the next year"
            self.give("8C", later["4(A)(5)"], note), self.give("8H1", later["4(A)(1)"], note), self.give(T13, _plus(*later.values()), note)
        self._paid(s)

    def _credit(self, s: dict, across: dict):
        itc, before = s["itc"], across["earlier"]
        self.give("4G", s["reverse"], FROM_SUMMARY), self.give("5C1", {"value": s["operator"]}, FROM_SUMMARY)
        self.give("6A", _plus(*(itc[key] for key, *_ in figures.ITC_AVAILABLE)), FROM_SUMMARY)
        self.give("6A1", before, "the reconciliations with GSTR-2B: documents dated before the year")
        own = _less(_less(itc["4(A)(5)"], itc["4(D)(1)"]), before)
        self.give("6B_ip", {h: max(ZERO, own.get(h, ZERO)) for h in HEADS}, FROM_SUMMARY)
        self.notes["6B_ip"] = "Row 4(A)(5) of GSTR-3B, without what was reclaimed and without credit of the year before. GSTR-3B does not say what is capital goods or services: split it here."
        for key, of in (("6D_ip", "4(A)(3)"), ("6E_ip", "4(A)(1)"), ("6F", "4(A)(2)"), ("6G", "4(A)(4)"), ("6H", "4(D)(1)"), ("7C", "4(B)(1)"), ("7H", "4(B)(2)")):
            self.give(key, itc[of], FROM_SUMMARY)
        self.notes["7C"] = "GSTR-3B has rules 38, 42, 43 and s.17(5) in one row, 4(B)(1), and all of it is here. Split it: rules 38 and 43 and s.17(5) have rows of their own."

    def counts(self, x: yearend.Later) -> bool:
        """Whether a document found in the next year goes into tables 10 and 11. Until somebody says so: if it surely belongs here."""
        if x.standing not in (yearend.FOUND, yearend.POSSIBLE):
            return False
        decision = self.decisions.get(x.source)
        return decision.counts if decision else x.standing == yearend.FOUND

    def confirmed(self, x: yearend.Later) -> bool:
        decision = self.decisions.get(x.source)
        return decision is not None and decision.seen == x.seen

    def _next_year(self):
        source = f"{len([x for x in self.found if self.counts(x)])} found in the returns of {yearend.window(self.fy).label}"
        for x in self.found:
            if not self.counts(x):
                continue
            base = x.line if x.line.startswith("4") else NOT_TAXED
            self.give(f"{x.table}@{base}", x.amounts, source)
            if x.paid and base != NOT_TAXED:
                key, sign = f"paid@{base}", 1 if x.table == T10 else -1
                self.given[key] = _plus(self.given.get(key, {}), {h: sign * x.amounts[h] for h in HEADS})

    def _paid(self, s: dict):
        """Tables 9 and 14 need what stands above them, so this comes last."""
        self.add_up(first=True)
        if s["returns"] or self.year.returns or self.own:
            for h in HEADS:
                self.give(f"9_{h}", {"payable": self.table["4N"].get(h, ZERO), **({"cash": s["cash"][h], **{f"by_{c}": s["used"][c, h] for c in HEADS}} if s["returns"] else {})}, "table 4N, and the GSTR-3B of the year")
            for k in ("interest", "fee"):
                total = sum(s[k].values(), ZERO)
                self.give(f"9_{k}", {"payable": total, "cash": total}, FROM_SUMMARY)
        if self.found:
            for h in HEADS:
                due = self.table[T10].get(h, ZERO) - self.table[T11].get(h, ZERO)
                paid = sum((of.get(h, ZERO) for k, of in self.given.items() if k.startswith("paid@")), ZERO)
                self.give(f"14_{h}", {"payable": max(ZERO, due), "paid": max(ZERO, paid)}, "tables 10 and 11, and whether the GSTR-3B of those months are filed")

    # totals

    def add_up(self, first: bool = False):
        t: dict[str, dict] = {}
        bases = [b for b in (*OUTWARD, "4G", "4G1") if b in self.lines]
        for b in bases:
            t[b] = _plus(self.of(b), self.adjusted[b])
            plus, minus, tens, elevens = self.sum(f"4J@{b}", f"4K@{b}"), self.sum(f"4I@{b}", f"4L@{b}"), self.of(f"{T10}@{b}"), self.of(f"{T11}@{b}")
            due = {h: v for h, v in _less(tens, elevens).items() if h in HEADS}
            self.put_down(f"adj@{b}", self.adjusted[b]), self.put_down(f"net@{b}", _less(_plus(t[b], plus, tens), _plus(minus, elevens)))
            self.put_down(f"due@{b}", due), self.put_down(f"payable@{b}", {h: max(ZERO, v) for h, v in due.items()})
            self.put_down(f"paid@{b}", {h: max(ZERO, v) for h, v in self.given.get(f"paid@{b}", {}).items()})
        for x in SHARED:
            there = {c: self.sheet.portal[f"{x}.{c}"].value for c in VALUES if f"{x}.{c}" in self.sheet.portal}
            t[x] = there or self.sum(*(f"{x}@{b}" for b in WITH_NOTES))
        t["4H"] = _plus(*(t[b] for b in bases))
        t["4M"] = _less(_plus(t["4J"], t["4K"]), _plus(t["4I"], t["4L"]))
        t["4N"] = _plus(t["4H"], t["4M"])
        for x in UNTAXED:
            t[x] = _plus(self.of(x), {"value": self.adjusted[x]["value"]})
        t["5C1"] = self.of("5C1")
        self.put_down(f"adj@{NOT_TAXED}", {"value": sum((self.adjusted[x]["value"] for x in UNTAXED), ZERO)})
        t["5G"] = self._down("5G", _plus(*(t[x] for x in UNTAXED), t["5C1"]))
        for x in ("5H", "5I", "5J", "5K"):
            t[x] = self.of(x)
        t["5L"] = _less(_plus(t["5I"], t["5J"]), _plus(t["5H"], t["5K"]))
        t["5M"] = self._down("5M", _plus(t["5G"], t["5L"]))
        t["5N"] = self._down("5N", {"value": t["4N"].get("value", ZERO) + t["5M"].get("value", ZERO) - t["4G"].get("value", ZERO) - t.get("4G1", {}).get("value", ZERO)})
        t[T10], t[T11] = (self.sum(*(f"{x}@{b}" for b in (*bases, NOT_TAXED))) for x in (T10, T11))
        self.table = t
        if first:
            return
        self._itc_totals(t)
        for key, line in self.lines.items():
            if line.schedule in ("TAX", "DEM", "OTH"):
                t[key] = {**self.of(key), **{c: self.across(key, c) for c in line.names if c in WORKED_OUT_COLUMNS}}

    def _down(self, key: str, of: dict) -> dict:
        self.put_down(key, of)
        return of

    def _itc_totals(self, t: dict):
        for key, line in self.lines.items():
            if line.schedule == "ITC" and line.section != "TOTAL":
                t[key] = self.of(key)
        family = lambda ref: _plus(*(t[k] for k, x in self.lines.items() if x.schedule == "ITC" and x.ref == ref and x.section != "TOTAL"))  # noqa: E731
        two = "6A2" in self.lines
        if two:
            self._down("6A2", _less(t["6A"], t["6A1"]))
        i = self._down("6I", _plus(*(family(x) for x in ("6B", "6C", "6D", "6E", "6F", "6G", "6H"))))
        self._down("6J", _less(i, self.of("6A2") if two else t["6A"]))
        n = self._down("6N", _plus(t["6K"], t["6L"], t["6M"]))
        o = self._down("6O", _plus(i, n))
        back = self._down("7I", _plus(*(self.of(k) for k, x in self.lines.items() if k.startswith("7") and x.section == "PLUS")))
        self._down("7J", _less(o, back))
        self._down("8B", family("6B") if two else _plus(family("6B"), t["6H"]))
        self._down("8D", _less(t["8A"], _plus(self.of("8B"), t["8C"])))
        self._down("8H", {c: family("6E").get(c, ZERO) for c in ("igst", "cess")})
        self._down("8I", _less(t["8G"], _plus(self.of("8H"), self.of("8H1"))))
        self._down("8J", self.of("8I"))
        self._down("8K", _plus(t["8E"], t["8F"], self.of("8J")))
        for key, line in self.lines.items():
            if line.schedule == "ITC" and line.section == "TOTAL":
                t[key] = self.of(key)

    def across(self, key: str, column: str) -> Decimal:
        n = lambda c: self.number(key, c)  # noqa: E731
        if key.startswith("9_"):
            paid = n("cash") + sum((n(f"by_{h}") for h in HEADS), ZERO)
            return paid if column == "total_paid" else n("payable") - paid
        if key.startswith("14_"):
            return n("payable") - n("paid")
        head = key.partition("_")[2]
        return max(ZERO, n("payable") - n("ledger") - self.by_challan.get(head, ZERO))

    @property
    def by_challan(self) -> dict:
        if not hasattr(self, "_challans"):
            self._challans = figures.challans_paid(self.ret)
        return self._challans

    def late_fee(self) -> dict:
        """What of the late fee of this return is still to be paid in cash before the set-off."""
        return {**dict.fromkeys(HEADS, ZERO), **{h: self.across(f"19_{h}", "short") for h in ("cgst", "sgst")}}

    def lowest(self, line, column):
        return 0 if line.schedule in ("DEM", "TAX") else None

    def paid_unknown(self) -> list[str]:
        """Months whose GSTR-3B is not kept here, as long as nobody said in table 9 what was paid. Without them nobody can say
        that something was not paid."""
        paid = tuple(f"9_{h}.{c}" for h in HEADS for c in ("cash", *(f"by_{x}" for x in HEADS)))
        if any(k in self.sheet.portal or self.sheet.typed.get(k) is not None for k in paid):
            return []
        return yearend.missing_months(self.reg, self.fy, "GSTR3B")

    def additional(self) -> dict[str, dict]:
        """Tax that this return declares and that no GSTR-3B has paid: it goes with DRC-03, not with the return."""
        out, unknown = {h: {"tax": ZERO, "interest": ZERO} for h in HEADS}, bool(self.paid_unknown())
        for h in HEADS:
            nine = ZERO if unknown else self.number(f"9_{h}", "payable") - sum((self.number(f"9_{h}", c) for c in ("cash", *(f"by_{x}" for x in HEADS))), ZERO)
            out[h]["tax"] = max(ZERO, nine) + max(ZERO, self.across(f"14_{h}", "difference"))
        return out

    def net_untaxed(self, base: str) -> Decimal:
        """A row of table 5 with its notes and amendments counted, and with what of it was found in the next year."""
        later = sum((x.amounts["value"] * (1 if x.table == T10 else -1) for x in self.found if x.line == base and self.counts(x)), ZERO)
        return self.table[base].get("value", ZERO) + self.changes5[base]["value"] + later

    def freeze(self) -> dict:
        t, taxed = self.table, [b for b in OUTWARD if b in self.lines]
        tens, elevens = (self.sum(*(f"{x}@{b}" for b in taxed)) for x in (T10, T11))
        rates = defaultdict(_zero, {k: dict(v) for k, v in self.year.rates.items()})
        for x in self.found:
            if self.counts(x) and x.line.startswith("4"):
                for rate, of in x.rates.items():
                    rates[rate] = _plus(rates[rate], of)
        due = _less(t[T10], t[T11])
        for_9c = {"5Q.value": t["5N"]["value"] + due.get("value", ZERO), "7F.value": t["4N"].get("value", ZERO) - t["4G"].get("value", ZERO) - t.get("4G1", {}).get("value", ZERO) + tens.get("value", ZERO) - elevens.get("value", ZERO),
                  **{f"9Q.{h}": self.number(f"9_{h}", "payable") + due.get(h, ZERO) for h in HEADS}, "12E.amount": sum(self.of("7J").values(), ZERO), "14S.itc_eligible": sum(self.of("7J").values(), ZERO)}
        suggested = {"7B": sum((self.net_untaxed(x) for x in ("5D", "5E", "5F")), ZERO), "7C": self.net_untaxed("5A") + self.net_untaxed("5B"), "7D": self.net_untaxed("5C"), "7D1": t["5C1"].get("value", ZERO),
                     "interest": self.number("9_interest", "payable"), "fee": self.number("9_fee", "payable")}
        text = lambda of: {c: f"{v:f}" for c, v in of.items()}  # noqa: E731
        return {**super().freeze(), "table": {k: text(of) for k, of in t.items()}, "rates": {f"{r.normalize():f}": text(of) for r, of in rates.items() if any(of.values())}, "for_9c": text(for_9c), "suggested_9c": text(suggested),
                "found": [_plain_json(_found_json(x)) for x in self.found if self.counts(x)], "earlier": [_plain_json(x) for x in self.year.earlier], "reverse": text(t["4G"]), "additional": {h: text(of) for h, of in self.additional().items()}}


# ---------------------------------------------------------------- GSTR-9C

FROM_9 = "GSTR-9 as filed"


def gstr9_of(ret: GstReturn) -> GstReturn | None:
    """The GSTR-9 a GSTR-9C is held against."""
    return GstReturn.objects.filter(registration=ret.registration_id, form="GSTR9", period_start=ret.period_start, period_end=ret.period_end).first()


class Gstr9c(Annual):
    def __init__(self, ret):
        way = (ret.frozen or {}).get("way") or settings.turnover_way(ret.firm_id, ret.registration.client_id, ret).value
        self.itemised = way == settings.ITEMISED
        first = gstr9_of(ret)
        self.first = first if first is not None and first.filed_on and first.frozen else None
        super().__init__(ret)

    def entered_by_itself(self, line):
        return self.itemised if line.schedule == "TURN" else self.ret.optional_items

    def work_out(self):
        if self.first is None:
            return
        held = {k: Decimal(v) for k, v in self.first.frozen["suggested_9c"].items()}
        for key in ("7B", "7C", "7D", "7D1"):
            self.give(key, {"value": held[key]}, FROM_9)
        paid = [f"{name} of Rs {rules.rupees(held[k])}" for k, name in (("interest", "interest"), ("fee", "a late fee")) if held[k]]
        if paid:
            self.notes["9L"] = f"GSTR-9 has {' and '.join(paid)} in table 9. Row 9Q has the tax only: what is entered here shows as a difference, with this as its reason."
        self._rates(self.first.frozen["rates"])
        reverse = {k: Decimal(v) for k, v in self.first.frozen["reverse"].items()}
        if any(reverse.values()):
            tax = sum((v for k, v in reverse.items() if k in HEADS), ZERO)
            rc = next((k for k, x in self.lines.items() if x.reverse_charge), "")
            self.notes[rc] = f"GSTR-9 has reverse charge of Rs {rules.rupees(reverse.get('value', ZERO))} with tax of Rs {rules.rupees(tax)} in table 4G, without its rates. Enter it in the rows marked (RC)."

    def _rates(self, rates: dict):
        by_rate = {x.rate.normalize(): k for k, x in self.lines.items() if x.schedule == "LIAB" and x.rate is not None and not x.reverse_charge}
        for rate, of in rates.items():
            key = by_rate.get(Decimal(rate).normalize(), "9K1")
            if any(Decimal(v) for k, v in of.items() if k in HEADS):  # a rate of 0 bears no tax and has no row
                self.give(key, {k: Decimal(v) for k, v in of.items()}, "the rates in the GSTR-1 behind GSTR-9")

    def others(self, key: str) -> list[int]:
        """The numbers of what was added under 'Other Additions' or 'Other Deductions'."""
        return sorted({int(k.removesuffix(".value").partition("~")[2]) for k in (*self.sheet.typed, *self.texts) if k.startswith(f"{key}~")})

    def of(self, key):
        found = super().of(key)
        if key in NAMED:
            found = {**found, "value": found.get("value", ZERO) + sum((self.sheet.number(f"{key}~{n}.value") for n in self.others(key)), ZERO)}
        return found

    def below(self, line):
        if line.key not in NAMED:
            return []
        there = self.others(line.key)
        rows = there if self.sheet.locked else [*there, max(there, default=0) + 1]
        named = {n: self.texts.get(f"{line.key}~{n}", "") for n in rows}
        return [{"key": f"{line.key}~{n}", "label": f"Another of {line.label}", "ref": line.ref, "kind": "named", "text": text, "editable": not self.sheet.locked, "listed": True, "note": "", "optional": False,
                 "cells": {"value": self.sheet.cell(f"{line.key}~{n}.value", f"{line.label}: {text or 'another one'}, {NAMES['value']}", low=0)}} for n, text in named.items()]

    def add_up(self):
        plus = [k for k, x in self.lines.items() if x.schedule == "TURN" and x.section == "PLUS"]
        minus = [k for k, x in self.lines.items() if x.schedule == "TURN" and x.section == "MINUS"]
        p = self._down("5P", _less(_plus(self.of("5A"), self.sum(*plus)), self.sum(*minus)))
        self._down("5R", _less(self.of("5Q"), p))
        self._down("7A", p)
        e = self._down("7E", _less(p, self.sum(*(k for k, x in self.lines.items() if x.schedule == "TAXT" and x.section == "MINUS"))))
        self._down("7G", _less(self.of("7F"), e))
        liab = self.sum(*(k for k, x in self.lines.items() if x.schedule == "LIAB" and not x.section and k not in ("9Q", T10)))
        owed = self._down("9P", {h: liab.get(h, ZERO) for h in HEADS})
        self._down("9R", _less(self.of("9Q"), owed))
        d = self._down("12D", _less(self.sum("12A", "12B"), self.of("12C")))
        self._down("12F", _less(self.of("12E"), d))
        r = self._down("14R", {"itc_eligible": sum((self.of(k).get("itc_eligible", ZERO) for k, x in self.lines.items() if x.schedule == "EXPN" and len(x.names) > 1), ZERO)})
        self._down("14T", _less(self.of("14S"), r) if self.entered_table_14() else {"itc_eligible": ZERO})
        for start, schedule in (("P1", "PAY1"), ("P2", "PAY2"), ("V", "ADDL")):
            total = self.sum(*(k for k, x in self.lines.items() if x.schedule == schedule and x.section != "TOTAL"))
            self._down(f"{start}_total", {c: total.get(c, ZERO) for c in self.lines[f"{start}_total"].names})

    _down = Gstr9._down

    def entered_table_14(self) -> bool:
        """The table is optional as a whole. Entered in part it has to be right as a whole."""
        return self.ret.optional_items or any(k.startswith("14") and k != "14S" for k in self.own)

    def additional(self) -> dict[str, dict]:
        """What is to be paid after the reconciliation: Part V, or tables 11 and 16 as long as nothing is entered there."""
        out = {h: {"tax": ZERO, "interest": ZERO, "fee": ZERO, "penalty": ZERO, "other": ZERO} for h in HEADS}
        if any(self.of("V_total").values()):
            for key, x in self.lines.items():
                if x.schedule == "ADDL" and x.section != "TOTAL":
                    part = {"V_interest": "interest", "V_fee": "fee", "V_penalty": "penalty", "V_other": "other", "V_not9": "other", "V_refund": "other", "V_demand": "other"}.get(key, "tax")
                    for h in HEADS:
                        out[h][part] += self.of(key).get(h, ZERO)
            return out
        for key, x in self.lines.items():
            if x.schedule == "PAY1" and x.section != "TOTAL":
                part = key.partition("_")[2] or "tax"
                for h in HEADS:
                    out[h][part] += self.of(key).get(h, ZERO)
        for h in HEADS:
            out[h]["tax"] += self.of(f"P2_{h}").get("amount", ZERO)
        return out

    def unasked(self) -> Decimal:
        """Interest and penalty of table 16, which the form has as one sum without a head."""
        return ZERO if any(self.of("V_total").values()) else self.of("P2_interest").get("amount", ZERO) + self.of("P2_penalty").get("amount", ZERO)

    def freeze(self) -> dict:
        return {**super().freeze(), "way": settings.ITEMISED if self.itemised else settings.IN_ONE, "additional": {h: {p: f"{v:f}" for p, v in of.items()} for h, of in self.additional().items()}, "without_head": f"{self.unasked():f}"}


def work(ret: GstReturn) -> Gstr9 | Gstr9c:
    if ret.form not in FORMS:
        raise BusinessRuleError(f"{ret} is not an annual form.")
    return once(("annual", ret.pk or (ret.form, ret.registration_id, ret.period_start)), lambda: (Gstr9 if ret.form == "GSTR9" else Gstr9c)(ret))


def form(ret: GstReturn, key: str) -> tuple[figures.Sheet, list[dict]]:
    """One schedule with fixed rows, for the screen and for typing into it (figures.put)."""
    sched, n = schedule(ret, key), work(ret)
    blocks = n.blocks(sched)
    return n.sheet, blocks


def take_from_gstr9(ret: GstReturn):
    """The rows 'as per GSTR-9' of a GSTR-9C: figures of another return, so pink and read-only until somebody converts one."""
    first = gstr9_of(ret)
    if first is not None and first.frozen:
        entries.pull_cells(ret, {k: v for k, v in first.frozen["for_9c"].items() if k.rpartition(".")[0] in {x.key for x in lines(ret.form, ret.period_start)}})


def set_text(ret: GstReturn, key: str, text: str):
    line = next((x for x in lines(ret.form, ret.period_start) if x.key == key and x.names == ["text"]), None)
    if line is None and not (ret.form == "GSTR9C" and ONE_OF_THEM.fullmatch(key)):
        raise BusinessRuleError(f"Nothing is written at '{key}'.")
    ret.hold_open()
    text, row = entries.writable(text).strip(), ret.texts.filter(key=key).first()
    if not text:
        if row:
            row.delete()
        return
    row = row or ret.texts.model(ret=ret, key=key)
    row.text = text
    row.save()


# ---------------------------------------------------------------- the switch, adjustments, and what was found in the next year

@transaction.atomic
def set_optional(ret: GstReturn, on: bool):
    """'Want to enter optional items?' Off: they are not shown, and what is worked out for them goes where the form puts it
    then. One that has a figure stays."""
    ret.hold_open()
    ret.optional_items = on
    ret.save()


def _day_of_the_year(ret: GstReturn, value) -> dt.date:
    day = entries._day(value, "Date")
    year = Period.year(ret.financial_year)
    if day < year.start:
        raise BusinessRuleError(f"{day:%d-%m-%Y} is in FY {Period.containing(YEAR, day).financial_year}. Values pertaining to the preceding financial year are not to be declared in items 4, 5, 6 and 7: "
                                f"they belong to tables 10 to 14 of GSTR-9 for FY {Period.containing(YEAR, day).financial_year}, or are paid with DRC-03.", code="preceding_year")
    if day > year.end:
        raise BusinessRuleError(f"{day:%d-%m-%Y} is after FY {ret.financial_year}. It belongs to the annual return of the year it is dated in.", code="next_year")
    return day


ADJUSTED = {**{b: b for b in (*OUTWARD, "4G", "4G1")}, **{b: NOT_TAXED for b in UNTAXED}}


@transaction.atomic
def adjust(ret: GstReturn, data: dict, row: GstYearAdjustment | None = None) -> GstYearAdjustment:
    """A row of 'Adjustments required but not included above': {line, doc_date, doc_no, reason, taxable_value, igst, ..}. It
    has a date, and one of the preceding year is refused."""
    ret.hold_open()
    row = row or GstYearAdjustment(ret=ret)
    line = str(data.get("line") or row.line)
    there = {x.key: x for x in lines(ret.form, ret.period_start)}
    if ret.form != "GSTR9" or line not in ADJUSTED or line not in there:
        raise BusinessRuleError("Row of the form: choose from the list.")
    row.line, row.doc_date = line, _day_of_the_year(ret, data.get("doc_date", row.doc_date))
    row.doc_no = entries.writable(data.get("doc_no", row.doc_no) or "").strip().upper()[:30]
    row.reason = entries.writable(data.get("reason", row.reason) or "").strip()[:300]
    if not row.reason:
        raise BusinessRuleError("Reason: say what it is and why it is in no return of the year.")
    for name in ("taxable_value", *HEADS):
        setattr(row, name, entries._number(data.get(name, getattr(row, name)) or 0, figures.NAMES["value" if name == "taxable_value" else name]).quantize(Decimal("0.01")))
    if not any(getattr(row, n) for n in ("taxable_value", *HEADS)):
        raise BusinessRuleError("Enter the amounts. A minus sign takes off.")
    allowed = there[line].names
    stray = [figures.NAMES[h] for h in HEADS if getattr(row, h) and h not in allowed]
    if stray:
        raise BusinessRuleError(f"{there[line].ref} has no {', '.join(stray)}.")
    if row.cgst != row.sgst:
        raise BusinessRuleError("Central Tax and State Tax are equal halves.")
    if row.igst and row.cgst:
        raise BusinessRuleError("Either IGST, or Central Tax and State Tax: one supply never has both.")
    row.save()
    return row


def adjustments(ret: GstReturn, group: str) -> dict:
    """Those of one schedule, with what can be chosen: group is the row they are shown in (adj@4B, adj@NT)."""
    group = group.partition("@")[2]
    there = {x.key: x for x in lines(ret.form, ret.period_start)}
    choices = [{"value": k, "label": f"{there[k].ref} {said(there[k].label, ret.financial_year) if group == NOT_TAXED else label(ret.form, there[k].schedule, ret.period)}"} for k, g in ADJUSTED.items() if g == group and k in there]
    if not choices:
        raise BusinessRuleError("There are no adjustments in this row.", status_code=404)
    names = there[choices[0]["value"]].names
    rows = [a for a in ret.year_adjustments.all() if ADJUSTED.get(a.line) == group]
    year = Period.year(ret.financial_year)
    return {"group": group, "choices": choices, "columns": [{"name": n, "label": NAMES[n]} for n in names], "from": year.start, "to": year.end, "lock": ret.lock(), "note": yearend_note(),
            "rows": [{"id": a.id, "line": a.line, "ref": there[a.line].ref if a.line in there else a.line, "doc_date": a.doc_date, "doc_no": a.doc_no, "reason": a.reason, **{n: getattr(a, "taxable_value" if n == "value" else n) for n in names}} for a in rows]}


def yearend_note() -> str:
    return "Tax liability will arise, if additional amount is declared. It is paid with DRC-03. Values pertaining to the preceding financial year are not to be declared here."


@transaction.atomic
def decide(ret: GstReturn, sources: list[str], counts: bool | None) -> int:
    """What was found in the returns of the next year: looked at by a person. counts: whether it goes into tables 10 and 11;
    None: as proposed. The figures it has now are kept with the answer."""
    ret.hold_open()
    found = {x.source: x for x in yearend.later(ret.registration, ret.financial_year)}
    if not sources or set(sources) - set(found):
        raise BusinessRuleError("Select the rows first. If the returns of the next year were changed meanwhile, open this list again.")
    held = {d.source: d for d in ret.year_decisions.all()}
    for source in sources:
        x = found[source]
        if x.standing not in (yearend.FOUND, yearend.POSSIBLE):
            raise BusinessRuleError(f"{x.name}: {x.why}. It cannot go into tables 10 and 11.")
        row = held.get(source) or GstYearDecision(ret=ret, source=source)
        row.counts = (held[source].counts if source in held else x.standing == yearend.FOUND) if counts is None else counts
        row.name, row.seen = x.name[:200], x.seen
        row.save()
    return len(sources)


def next_year(ret: GstReturn) -> dict:
    """The list for confirmation: every document of the year found in the returns of the window after it."""
    n, w = work(ret), yearend.window(ret.financial_year)
    if ret.frozen:
        return {"window": w.label, "frozen": True, "rows": ret.frozen.get("found") or [], "totals": [], "earlier": ret.frozen.get("earlier") or [], "unconfirmed": 0, "lock": ret.lock(), "returns": []}
    rows = []
    for x in n.found:
        decision = n.decisions.get(x.source)
        rows.append({**_found_json(x), "counts": n.counts(x), "confirmed": n.confirmed(x), "changed": bool(decision and decision.seen != x.seen), "can": x.standing in (yearend.FOUND, yearend.POSSIBLE)})
    totals = [{"table": t, "ref": t.removeprefix("T"), **{v: sum((x.amounts[v] for x in n.found if x.table == t and n.counts(x)), ZERO) for v in VALUES}} for t in (T10, T11)]
    window_returns = [{"id": r.id, "name": str(r), "filed_on": r.filed_on} for r in ret.registration.returns.filter(form__in=("GSTR1", "IFF", "GSTR1A"), period_start__gte=w.start, period_end__lte=w.end).order_by("period_end")]
    return {"window": w.label, "filed_until": w.filed_until, "frozen": False, "rows": rows, "totals": totals, "earlier": n.year.earlier, "unknown": n.year.unknown, "unconfirmed": sum(r["can"] and not r["confirmed"] for r in rows), "lock": ret.lock(),
            "returns": window_returns, "over": w.filed_until is None or timezone.localdate() > w.filed_until}


def _plain_json(of: dict) -> dict:
    return {k: f"{v:f}" if isinstance(v, Decimal) else v.isoformat() if isinstance(v, dt.date) else v for k, v in of.items()}


def _found_json(x: yearend.Later) -> dict:
    return {"source": x.source, "kind": x.kind, "name": x.name, "party": x.party, "date": x.date, "return": str(x.ret), "return_id": x.ret.id, "filed_on": x.ret.filed_on, "line": x.line, "table": x.table, "ref": x.table.removeprefix("T"), "standing": x.standing, "why": x.why, "paid": x.paid, **x.amounts}


# ---------------------------------------------------------------- what is still to be paid for the year

def still_to_pay(reg, fy: str) -> dict | None:
    """After the annual returns: what GSTR-9 and GSTR-9C found and no return has paid, against the DRC-03 paid for the year.
    None: GSTR-9 is not filed yet."""
    year = Period.year(fy)
    rets = {r.form: r for r in GstReturn.objects.filter(registration=reg, form__in=FORMS, period_start=year.start, period_end=year.end, filed_on__isnull=False)}
    if "GSTR9" not in rets:
        return None
    out = {h: dict.fromkeys(("tax", "interest", "fee", "penalty", "other"), ZERO) for h in HEADS}
    for r in rets.values():
        for h, of in ((r.frozen or {}).get("additional") or {}).items():
            for part, v in of.items():
                out[h][part] += Decimal(v)
    out = {h: {p: figures.rupee(v) for p, v in of.items()} for h, of in out.items()}
    challans = GstChallan.objects.filter(registration=reg, kind=GstChallan.DRC03, period_type=YEAR, period_start=year.start, cause__in=("ANNUAL_RETURN", "AUDIT", "RECONCILIATION"))
    paid = sum((c.total for c in challans if c.paid_on), ZERO)
    due = sum((v for of in out.values() for v in of.values()), ZERO)
    waiting = [c.id for c in challans if c.paid_on is None]
    return {"breakup": {h: {p: f"{v:f}" for p, v in of.items() if v} for h, of in out.items() if any(of.values())}, "due": due, "paid": paid, "left": max(ZERO, due - paid), "open_challan": waiting[0] if waiting else None,
            "without_head": Decimal((rets.get("GSTR9C") and rets["GSTR9C"].frozen or {}).get("without_head") or 0)}

