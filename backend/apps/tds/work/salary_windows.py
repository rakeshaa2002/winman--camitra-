"""
The windows behind the rows of the Salary screen. Salary, perquisites, profits in lieu and exempt allowances open the salary window of the
income tax module. The others are tables: their rows, names and order stand in official/work_salary.json, what is typed is read and written by
the code of the salary workbook, and every limit and total is worked out by the income tax engine. A look (try) is worked out and thrown away.
"""
from __future__ import annotations

import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from django.db import transaction

from apps.computation import deductions as via
from apps.core.exceptions import BusinessRuleError

from .. import fields, salary
from ..intake import salary_book as book
from ..models import OLD_LAW, TdsReturn, TdsSalary, TdsSalaryParty
from . import lists, salary_screen, table

ZERO = Decimal(0)
FORMS = ("salary", "perq", "lieu", "exempt")  # one window of the income tax module holds these four
ROWS = {"Interest income": "os_interest", "NSC Interest": "os_nsc"}  # rows of the sheet that the workbook has no column for
YES = ("yes", "y", "true", "1")


@lru_cache(maxsize=1)
def _spec() -> dict:
    return json.loads((Path(__file__).resolve().parents[1] / "official" / "work_salary.json").read_text(encoding="utf-8"))


def _said(x: dict, old: bool, key: str = "label") -> str:
    return x.get("old" if key == "label" else f"old_{key}") if old and x.get("old" if key == "label" else f"old_{key}") else x[key]


class Window:
    def __init__(self, ret: TdsReturn, column: str, kind: str):
        if kind not in _spec():
            raise BusinessRuleError("There is no such window.", status_code=404)
        self.ret, self.kind, self.spec, self.old = ret, kind, _spec()[kind], ret.law == OLD_LAW
        self.s: TdsSalary = salary_screen._one(ret, column)
        self.now = book.load([self.s])[self.s.pk]
        self.typed = (self.s.figures or {}).get("typed") or {}

    # -------------------------------------------------------- names

    def fixed(self) -> list[dict]:
        return [{**f, "label": _said(f, self.old)} for f in self.spec.get("fixed", [])]

    def free(self) -> list[dict]:
        """What the dropdown of a free row has: the names of the brief first, then everything else the engine knows."""
        out, taken = [], {f["item"] for f in self.spec.get("fixed", [])}
        if self.spec.get("list"):
            for x in lists.of(self.spec["list"], self.ret):
                out.append({"item": x.code or ROWS[x.label], "label": x.label})
        out += self.spec.get("more", [])
        if self.spec["of"] == "via":
            for key, label in book._items_of_via():
                if key not in taken and key not in {x["item"] for x in out} and self._mine(key):
                    section, _, name = label.partition(": ")
                    out.append({"item": key, "label": name if self.kind == "invest" else label})
        return out

    def _mine(self, key: str) -> bool:
        section = via.NODES[key].section
        return section in self.spec["sections"] if self.spec["sections"] else section not in self.spec["not_here"]

    # -------------------------------------------------------- what is there

    def _held(self) -> list[dict]:
        """[{item, amount, flag}] of this window, a total that was typed among them."""
        if self.spec["of"] == "income":
            rows = [dict(r) for r in self.now.details["income"]]
            if Decimal(str(self.typed.get("other_income") or 0)):
                rows.append({"item": "other", "amount": str(self.typed["other_income"])})
            for node in ROWS.values():
                row = book._row(self.s.computation, node)
                if row is not None and row.value:
                    rows.append({"item": node, "amount": str(row.value)})
            return rows
        rows = [dict(r) for r in self.now.details["via"] if self._mine(r["item"])]
        if self.kind == "invest" and Decimal(str(self.typed.get("c80") or 0)):
            rows.append({"item": book.LUMPS["c80"], "amount": str(self.typed["c80"]), "flag": ""})
        return rows

    def as_json(self) -> dict:
        s, spec = self.s, self.spec
        out = {"title": _said(spec, self.old, "title"), "kind": self.kind, "who": str(s.deductee_id), "name": s.deductee.name, "notes": spec.get("old_notes" if self.old and "old_notes" in spec else "notes", []), "options": [], "total": None,
               "regime": lists.text(lists.YES_NO, salary_screen.opted(self.ret, s.computation.filing_regime), self.ret), "locked": s.computation.is_locked or self.ret.locked}
        if spec["of"] == "parties":
            return out | self._parties()
        if spec["of"] == "fund":
            return out | self._fund()
        return out | self._amounts()

    def _amounts(self) -> dict:
        by = self.s.figures["by"][self.s.figures["regime"]]
        with_flag, eligible = "flag" in self.spec, self.spec["of"] == "via"
        columns = [{"key": "item", "label": self.spec["heads"][0], "kind": "item"}, {"key": "amount", "label": self.spec["heads"][1], "kind": "amount"}]
        if with_flag:
            columns.append({"key": "flag", "label": self.spec["flag"], "kind": "yes"})
        if eligible:
            columns.append({"key": "allowed", "label": self.spec["heads"][-1], "kind": "auto"})
        held, allowed = self._held(), {}
        for x in by["deductions"]:
            allowed.setdefault(x["key"], []).append(Decimal(str(x["allowed"])))
        names = {x["item"]: x["label"] for x in reversed([*self.free(), *self.fixed()])}
        minus = {x["item"] for x in (*self.fixed(), *self.free()) if x.get("minus")}

        def line(r: dict, label: str, fixed: bool, note: str = "") -> dict:
            node = via.NODES.get(r["item"])
            amount = ("Yes" if r.get("there") else "") if node is not None and node.auto else table.some(Decimal(str(r.get("amount") or 0)))
            cells = {"item": label, "amount": amount}
            if with_flag:
                cells["flag"] = r.get("flag", "")
            if eligible:
                got = allowed.get(r["item"]) if r.get("there") else None
                cells["allowed"] = table.money(got.pop(0)) if got else ""
            return {"item": r["item"], "cells": cells, "fixed": fixed, "note": note, "minus": r["item"] in minus, "flag": with_flag and bool(node and any(k in node.box for k in book.FLAGS))}
        fixed_items = [f["item"] for f in self.fixed()]
        rows = [line({**r, "there": True}, names.get(r["item"], book.LABEL.get(r["item"], r["item"])), False) for r in held if r["item"] not in fixed_items]
        sums = [self._sum(x, by) for x in self.spec.get("sums", [])]
        after = [x for x in sums if x["after"] == "free"]
        rest = []
        for f in self.fixed():
            mine = [r for r in held if r["item"] == f["item"]]
            rest += [line({**r, "there": True}, f["label"], True, f.get("note", "")) for r in mine] or [line({"item": f["item"]}, f["label"], True, f.get("note", ""))]
        plain = lambda x: {k: v for k, v in x.items() if k in ("item", "cells", "fixed", "note", "minus", "flag", "auto")}
        rows += [*map(plain, after), *rest, *(plain(x) for x in sums if x["after"] != "free")]
        add = lambda key: sum((Decimal(r["cells"].get(key, "").replace(",", "") or 0) * (-1 if r["minus"] else 1) for r in rows if not r.get("auto") and r["cells"].get(key) not in ("Yes", None)), ZERO)
        total = {"item": "Total", "amount": table.money(add("amount"))}
        if eligible:
            total["allowed"] = table.money(add("allowed") + sum((x["value"] for x in sums if x["counts"]), ZERO))
        return {"columns": columns, "options": [x["label"] for x in self.free()], "rows": rows, "total": total}

    def _sum(self, x: dict, by: dict) -> dict:
        found = [d for d in by["deductions"] if d["section"] in x["sections"]]
        value = sum((Decimal(str(d["allowed"])) for d in found), ZERO)
        return {"item": "", "cells": {"item": _said(x, self.old), "amount": "", "allowed": table.money(value)}, "fixed": True, "note": "", "minus": False, "flag": False, "auto": True, "after": x.get("after", ""), "counts": x.get("counts", False), "value": value}

    def _parties(self) -> dict:
        heads, rows = self.spec["heads"], []
        for kind, words in TdsSalaryParty.KINDS:
            there = [p for p in self.s.parties.order_by("id") if p.kind == kind]
            for n in range(salary.MOST_PARTIES):
                p = there[n] if n < len(there) else None
                rows.append({"item": f"{kind}.{n}", "cells": {"item": f"{words}-{n + 1}", "party": p.name if p else "", "pan": p.pan if p else ""}, "fixed": True})
        return {"columns": [{"key": "item", "label": heads[0], "kind": "item"}, {"key": "party", "label": heads[1], "kind": "text"}, {"key": "pan", "label": heads[2], "kind": "pan"}], "rows": rows}

    def _fund(self) -> dict:
        kinds = ("text", "date", "date", "amount", "rate", "amount")
        s = self.s
        cells = {"fund_name": s.fund_name, "fund_from": table.day_text(s.fund_from), "fund_to": table.day_text(s.fund_to), "fund_amount": table.some(s.fund_amount), "fund_rate": book.plain_rate(s.fund_rate) if s.fund_rate else "", "fund_tds": table.some(s.fund_tds)}
        return {"columns": [{"key": k, "label": h, "kind": kind} for k, h, kind in zip(book.FUND, self.spec["heads"], kinds, strict=True)], "rows": [{"item": "fund", "cells": cells, "fixed": True}]}

    # -------------------------------------------------------- saving

    def put(self, rows) -> TdsSalary:
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise BusinessRuleError("Send the rows of the window.")
        salary.open_for_change(self.ret)
        getattr(self, f"_put_{self.spec['of']}")(rows)
        return salary.refresh(self.s)

    def _given(self, rows: list[dict]) -> list[dict]:
        names = {x["label"].casefold(): x["item"] for x in reversed([*self.free(), *self.fixed()])}
        out = []
        for r in rows:
            label, amount = str(r.get("item") or "").strip(), str(r.get("amount") or "").strip()
            if not label and not amount:
                continue
            item = names.get(label.casefold())
            if item is None:
                raise BusinessRuleError(f"{label or 'The first column'}: pick a name from the list.", code="item")
            node = via.NODES.get(item)
            if node is not None and node.auto:
                if amount.casefold() in YES:
                    out.append({"item": item, "amount": "", "flag": "Yes" if str(r.get("flag") or "").casefold() in YES else ""})
                elif amount and amount.casefold() not in ("no", "n", "0"):
                    raise BusinessRuleError(f"{label}: the deduction is a fixed sum. Write Yes or No.", code="amount")
                continue
            value = fields.amount(amount, label)
            if value:
                out.append({"item": item, "amount": str(value), "flag": "Yes" if str(r.get("flag") or "").casefold() in YES else ""})
        return out

    def _put_income(self, rows: list[dict]):
        given = self._given(rows)
        for node in ROWS.values():
            salary._put_row(self.s.computation, node, sum((Decimal(r["amount"]) for r in given if r["item"] == node), ZERO))
        if not any(r["item"] == "other" for r in given):
            salary._put_row(self.s.computation, "os_other", ZERO)
        book._write_income(self.s, [r for r in given if r["item"] not in ROWS.values()])

    def _put_via(self, rows: list[dict]):
        given, lump = self._given(rows), book.LUMPS["c80"]
        if self.kind == "invest" and not any(r["item"] == lump for r in given):
            salary._put_row(self.s.computation, lump, ZERO)
        book._write_via(self.s, [*(r for r in self.now.details["via"] if not self._mine(r["item"])), *given])

    def _put_parties(self, rows: list[dict]):
        there = {k: [p for p in self.s.parties.order_by("id") if p.kind == k] for k, _ in TdsSalaryParty.KINDS}
        out = []
        for r in rows:
            kind, _, n = str(r.get("key") or "").partition(".")
            if kind in there and str(r.get("party") or "").strip():
                old = there[kind][int(n)] if n.isdigit() and int(n) < len(there[kind]) else None
                out.append({"kind": kind, "name": r["party"], "pan": r.get("pan") or "", **({"id": old.pk} if old else {})})
            elif str(r.get("pan") or "").strip():
                raise BusinessRuleError("Type the name beside the PAN.", code="party")
        salary.change_more(self.s, {"parties": out})

    def _put_fund(self, rows: list[dict]):
        row = rows[0] if rows else {}
        zero = ("fund_amount", "fund_rate", "fund_tds")
        salary.change_more(self.s, {k: str(row.get(k) or "").replace(",", "").rstrip("%") if k in zero and row.get(k) else "0" if k in zero else row.get(k) or "" for k in book.FUND})


class _OnlyLooked(Exception):
    pass


def get(ret: TdsReturn, column: str, kind: str) -> dict:
    return Window(ret, column, kind).as_json()


def put(ret: TdsReturn, column: str, kind: str, rows, look: bool) -> dict:
    seen: dict = {}
    try:
        with transaction.atomic():
            Window(ret, column, kind).put(rows)
            seen = get(ret, column, kind)
            if look:
                raise _OnlyLooked
    except _OnlyLooked:
        pass
    return seen
