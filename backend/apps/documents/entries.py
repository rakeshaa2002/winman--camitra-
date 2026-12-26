"""
What is entered twice, begun and not finished, or claimed without the figure it rests on, and the buttons that put it right.

A finding may carry buttons. They are made with the finding on every run and never stored (validation.py):
  {"label", "fix", "args", "confirm"}             the server does it: apps/computation/fixes.py
  {"label", "open", "insert", "add", "focus"}     opens the form behind a row, with a new line begun in it ("add") or the
                                                  cursor in a box ("focus"). Nothing is stored until the person saves.
                                                  insert: the row type that goes on the sheet first
  {"label", "months"}                             asks which months each entry covers; the answer goes to fixes.py
"""
from __future__ import annotations

from decimal import Decimal

from apps.computation import deductions, forms, schedule_registry
from apps.computation.engine import indian
from apps.computation.picker_catalogue import label
from apps.salary import relief89, routes
from apps.salary.calculators import category_of

NEEDS_NO_FIGURE = {"sop"}  # a self-occupied house: the entry itself says that there is one
rupees = lambda v: f"Rs {indian(v)}"


class EntryChecks:
    """Part of Checker (validation.py), which has the engine, the result and fire()."""

    def entry_checks(self):
        if "salaries" not in self.e.sheet.absent:
            self.salary_routes()
        self.employer_nps()
        self.additional_employees()
        self.relief_89()
        self.self_assessment_challans()
        self.unfinished_rows()

    def employer_of(self, row) -> str:
        block = self.e.row_by_id.get(row.parent_row_id)
        return self.employer_name(block) if block is not None and block.sheet_node.key == "employer" else ""

    def in_form(self, row, table, index, field, path=()) -> dict:
        """A box in the form behind a row. path: the forms opened on the way to it, [{"block", "index"}, ...]."""
        return {**self.ref(row), "form": {"path": [{"block": b, "index": n} for b, n in path], "table": table, "index": index, "field": field}}

    # ---------------------------------------------------------------- salary
    def salary_routes(self):
        for block in self.rows.get("employer", []):
            rows, who = routes.counted_twice(self.e, block.id), self.employer_name(block)
            if rows:
                entries = [(r, self.ref(r)["label"], routes.paid(self.e, r)) for r in rows]
                self.fire("SAL014", f"block:{block.id}", [self.ref(r) for r in rows], employer=who, entries=" and ".join(f"'{name}' {rupees(paid)}" for _, name, paid in entries), actions=[
                    *({"label": f"Keep this one: {name}", "fix": "keep_route", "args": {"row_id": r.id},
                       "confirm": "Deletes " + " and ".join(f"'{n}' ({rupees(p)})" for x, n, p in entries if x is not r) + f" of {who}. The change log keeps the figures."} for r, name, _ in entries),
                    {"label": "These are different months", "months": {"block_row_id": block.id, "employer": who, "routes": [
                        {"row_id": r.id, "label": name, "amount": str(paid), "months": routes.months_of(r, self.r.outputs[r.id]), "fixed": r.sheet_node.key == "sal_monthly"} for r, name, paid in entries]}}])
        for row in self.rows.get("sal_form16", []):
            if routes.paid(self.e, row) and forms.why_not_on(row.sheet_node, self.form.form, ""):
                self.fire("SAL015", f"row:{row.id}", [self.ref(row)], actions=[{"label": "Move the figures", "fix": "move_form16", "args": {"row_id": row.id}}])
        for row, out in self.outputs("sal_detail"):
            sd = self.e.schedules.get(row.id)
            for table in ("s17_1", "allowances", "s17_3", "s17_2") if out.get("unsplit") is not None and sd else ():
                at = next((n for n, i in enumerate(sd.data.get(table) or []) if i.get("kind") == "unsplit"), None)
                if at is not None:
                    self.fire("SAL016", f"row:{row.id}", [self.in_form(row, table, at, "")], employer=self.employer_of(row), amount=rupees(out["unsplit"]), note=f" {out['unsplit_note']}." if out["unsplit_note"] else "")
                    break

    def employer_nps(self):
        """s.80CCD(2) takes its amount from salary: one row on the sheet, one line for each employer."""
        rows = self.rows.get("d_80ccd2", [])
        if not rows or self.e.hidden_reason(rows[0].sheet_node):
            return
        first, extra = self.r.outputs.get(rows[0].id, {}), rows[1:]
        typed = [x for r in rows for x in self.r.outputs.get(r.id, {}).get("typed", [])]
        if not first.get("employers"):
            blocks = self.rows.get("employer", [])
            amount = typed[0] if len(typed) == len(blocks) == 1 else None
            unused = f" The {' and '.join(rupees(x) for x in typed)} typed in the deduction {'is' if len(typed) == 1 else 'are'} not used." if typed else ""
            self.fire("NPS001", "salary", [self.ref(rows[0])], typed=unused, actions=[self.salary_button(b, "s17_1", "nps_employer", amount, elsewhere=True) for b in blocks])
        for x in first.get("employers", []):
            if not x["basic_da"]:
                block = self.e.row_by_id[x["block"]]
                self.fire("NPS002", f"block:{block.id}", [self.ref(block)], employer=x["name"], paid=rupees(x["paid"]))
        if extra:
            self.fire("DUP001", "d_80ccd2", [self.ref(r) for r in extra], row=self.ref(rows[0])["label"], count=len(rows), actions=[
                {"label": "Delete the extra rows" if len(extra) > 1 else "Delete the extra row", "fix": "delete_rows", "args": {"row_ids": [r.id for r in extra]}, "confirm": "Deletes the rows after the first one. The change log keeps what was typed in them."}])

    def salary_button(self, block, table, kind, amount=None, elsewhere=False) -> dict:
        """Opens the salary of an employer with a row of this kind begun in it. elsewhere: the Form 16 and the monthly table
        have a box of the same name for the figure, for an employer entered that way."""
        there = {r.sheet_node.key: r for key in routes.ROUTES for r in self.rows.get(key, []) if r.parent_row_id == block.id and not forms.why_not_on(r.sheet_node, self.form.form, "")}
        used = {r.sheet_node.key: r for r in routes.in_use(self.e, block.id)} or there
        key = next((k for k in ("sal_detail", "sal_form16", "sal_monthly") if k in used and (elsewhere or k == "sal_detail")), "sal_detail")
        row = used.get(key) or there.get(key)
        out = {"label": f"Add the row to the salary of {self.employer_name(block)}", "open": {"row_id": row.id if row else None, "node_key": key, "block_row_id": block.id}}
        if row is None:
            out["insert"] = key
        if key == "sal_detail":
            return {**out, "add": {"block": table, "kind": kind, "values": {"amount": str(amount)} if amount else {}}}
        return {**out, "focus": {"table": None, "index": None, "field": kind} if key == "sal_form16" else {"table": "months", "index": 0, "field": kind}}

    # ---------------------------------------------------------------- deductions and challans
    def additional_employees(self):
        for row, out in self.outputs("d_80jjaa"):
            if not out.get("cost") or self.e.hidden_reason(row.sheet_node):
                continue
            if not out["business"]:
                self.fire("JJA001", f"row:{row.id}", [self.ref(row)], cost=rupees(out["cost"]), actions=[self.delete_button(row, "The change log keeps the figures.")])
            for n in out["missing"]:
                self.fire("JJA002", f"row:{row.id}:{n}", [self.in_form(row, "items", n - 1, "year")], n=n)

    def relief_89(self):
        """What stands in the way of a relief somebody claimed (relief89.py says what), with the way out."""
        for key in relief89.FORMS:
            for row, out in self.outputs(key):
                form = schedule_registry.get(row.sheet_node.schedule_code)
                name, remove = self.ref(row)["label"], {"label": "Remove the claim", "fix": "clear_form", "args": {"row_id": row.id}, "confirm": f"Clears '{self.ref(row)['label']}'. The change log keeps what was entered."}
                for code, facts in out.get("problems", []):
                    place, buttons = self.in_form(row, "years", facts["n"] - 1 if "n" in facts else None, "ay"), []
                    if code == "REL001":
                        table = next(s["picker"]["name"] for s in schedule_registry.get("salary_detail").schema()["sections"] if form.kinds[0] in s.get("picker", {}).get("kinds", {}))
                        place, buttons = self.ref(row), [*(self.salary_button(b, table, form.kinds[0]) for b in self.rows.get("employer", [])), remove]
                    elif code == "REL002":
                        buttons = [remove]
                    elif code == "REL004":
                        place = self.in_form(row, None, None, "form_10e_filed")
                    elif code in ("REL006", "REL007", "REL008"):
                        place, buttons = self.ref(row), [remove]
                    self.fire(code, f"{key}:{facts.get('n', '')}", [place], buttons, row=name, receipt=form.receipt, **{k: rupees(v) if isinstance(v, Decimal) else v for k, v in facts.items() if k != "receipt"},
                              **({"in_salary": rupees(facts["receipt"])} if "receipt" in facts else {}))

    def self_assessment_challans(self):
        for row, out in self.outputs("sa_tax"):
            for x in out.get("incomplete", []):
                self.fire("SAT001", f"row:{row.id}:{x['row']}", [self.in_form(row, "challans", x["row"], x["field"])], amount=rupees(x["amount"]), on=x["date"], missing=x["missing"])

    # ---------------------------------------------------------------- rows picked and left empty
    def delete_button(self, row, confirm="") -> dict:
        return {"label": "Delete the row", "fix": "delete_rows", "args": {"row_ids": [row.id]}, "confirm": confirm and f"Deletes '{self.ref(row)['label']}'. {confirm}"}

    def unfinished_rows(self):
        """Every row somebody picked, on the sheet or inside a form, that says too little to be counted."""
        for key, rows in list(self.rows.items()):
            node = self.e.sheet.by_key[key]
            if node.hidden or key in deductions.NODES or node.why_unavailable(self.e.status) or self.e.hidden_reason(node):
                continue  # the Chapter VI-A list has its own check, VIA001
            for n, row in enumerate(rows, start=1):
                if node.node_type == "repeat_slot":
                    nothing = n > node.default_instances and key not in NEEDS_NO_FIGURE and self.is_empty_block(row)
                else:
                    nothing = node.is_insertable and not node.default_instances and self.says_nothing(row)
                if nothing:
                    who = self.employer_of(row)
                    self.fire("ROW001", f"row:{row.id}", [self.ref(row)], row=self.ref(row)["label"] + (f" ({who})" if who else ""), actions=[self.delete_button(row)])
                else:
                    self.unfinished_lines(row)

    def form_behind(self, row):
        """(schedule, its data) of the "..." form the figure of a row comes from, or (None, None)."""
        sd = self.e.schedules.get(row.id)
        if sd is None or not schedule_registry.has(sd.schedule_code) or row.sheet_node.node_type == "input" and row.value is not None and self.e.governing_schedule(row) is None:
            return None, None
        sched = schedule_registry.get(sd.schedule_code)
        return (None, None) if sched.block_master else (sched, sched.clean(sd.data))

    def says_nothing(self, row) -> bool:
        node = row.sheet_node
        if schedule_registry.has(node.schedule_code) and schedule_registry.get(node.schedule_code).gathers:
            return False
        sched, data = self.form_behind(row)
        if sched is None:  # nothing behind "...": a typed 0 is an answer, unless the figure comes from the form alone
            return row.value is None or node.node_type == "schedule" and not row.value
        return not any(sched.amounts(data)) and not Decimal(self.r.outputs.get(row.id, {}).get("total") or 0)

    def is_empty_block(self, block) -> bool:
        own = [r for r in self.e.rows if r.parent_row_id == block.id]
        return not any(r.value for r in own) and all(self.says_nothing(r) for r in own)

    def unfinished_lines(self, row):
        sched, data = self.form_behind(row)
        if sched is None:
            return
        block = self.e.row_by_id.get(row.parent_row_id)
        facts = {"government": block is not None and category_of(block.meta) == "government"}
        who = self.employer_of(row)
        for where, picker, kind, what in sched.unfilled(data, facts):
            *path, table, n = where
            box = next((f["name"] for f in picker["kinds"][kind]["fields"] if f["type"] == "amount"), "")
            self.fire("ROW002", f"row:{row.id}:{'.'.join(map(str, where))}:{kind}", [self.in_form(row, table, n, box, zip(path[::2], path[1::2]))], row=self.labels.fill(label(picker["slot"], kind)),
                      form=self.ref(row)["label"] + (f", {who}" if who else ""), what=what, actions=[{"label": "Remove the row", "fix": "drop_line", "args": {"row_id": row.id, "where": list(where), "kind": kind}, "confirm": ""}])
