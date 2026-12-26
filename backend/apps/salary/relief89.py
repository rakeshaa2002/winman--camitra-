"""
Relief u/s 89 (rule 21A, Form 10E): four forms, one for each kind of receipt.

Nobody types a tax here. The receipt comes from the salary; this year's tax is that of the return itself, with the receipt and
once more without it; an earlier year's tax is worked out by the rates of that year (seed_data.py, EARLIER_YEARS) from the
total income and the regime the person enters. A year whose rates are not in the tables blocks the claim.

compute() also says what stands in the way ("problems": (code, facts)); documents/entries.py turns that into errors.
"""
from __future__ import annotations

import re
from decimal import Decimal

from django.core.exceptions import ValidationError

from apps.computation.engine import indian
from apps.computation.ladder import TaxLadder
from apps.computation.schedule_registry import ZERO, Schedule, amount, boolean, date, get, line, register, select, text
from apps.core.services import client_age_band
from apps.taxrules.services import MissingRule, rule_set

FORMS = ("relief_89_arrears", "relief_89_commutation", "relief_89_compensation", "relief_89_gratuity")  # rows of the sheet
REGIME = {"old": "Old regime", "new": "New regime"}


def year_of(typed: str) -> str:
    """"2023-24", "2023-2024" and "23-24" are one assessment year."""
    m = re.fullmatch(r"(?:20)?(\d\d)\s*[-/]\s*(?:20)?(\d\d)", typed.strip())
    if m is None or (int(m[1]) + 1) % 100 != int(m[2]):
        raise ValidationError(f"'{typed}' is not an assessment year. Type it like 2023-24.")
    return f"20{m[1]}-{m[2]}"


def years_before(ay: str, count: int) -> list[str]:
    first = int(ay[:4])
    return [f"{y}-{(y + 1) % 100:02d}" for y in range(first - 1, first - 1 - count, -1)]


class _Relief89(Schedule):
    depends_on = ("tax_on_total_income", "total_income", "sal_detail", "os_family_pension")
    receipt = ""  # what the receipt is called in a sentence
    kinds: tuple = ()  # the rows of the salary form it is entered in; the first is the one to add when there is none
    note = ""
    columns = (text("ay", "Assessment year", "Like 2023-24"), select("regime", "Regime used that year", [list(r) for r in REGIME.items()]),
               amount("income", "Total income of that year", "As returned or assessed, without this receipt"))

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "Earlier years", "note": self.note, "table": {"name": "years", "columns": list(self.columns)}},
            {"title": "Form 10E", "note": "Filed on the portal before the return. Without it the relief is not allowed.", "fields": [
                boolean("form_10e_filed", "Form 10E is filed"), date("form_10e_date", "Filed on"), text("form_10e_ack", "Acknowledgement no.")]},
            {"title": "Typed in an earlier version: not used", "legacy": True, "fields": [
                amount("tax_with", "Tax including the receipt"), amount("tax_without", "Tax without it")]},
        ]}

    def clean(self, data):
        out = super().clean(data)
        for y in out["years"]:
            y["ay"] = year_of(y["ay"]) if y["ay"] else ""
        out["years"] = [y for y in out["years"] if y["ay"] or any(isinstance(v, Decimal) and v for v in y.values())]
        return out

    # ---- the receipt, and this year's tax without it
    def received(self, e, exempt=False) -> Decimal:
        """Its taxable (or exempt) part, over all employers."""
        found = [e.outputs.get(r.id, {}).get("receipts", {}).get(k) for r in e.rows_by_node.get("sal_detail", []) for k in self.kinds]
        return sum((x["exempt" if exempt else "taxable"] for x in found if x), ZERO)

    def leave_out(self, key: str, data: dict) -> dict:
        """The data of a form as it would be if the receipt had not come."""
        for block in ("s17_1", "allowances", "s17_3") if key == "sal_detail" else ():
            data[block] = [i for i in data[block] if i["kind"] not in self.kinds]
        return data

    def tax_without(self, ctx):
        """(tax, total income) of this return had the receipt not come: the same sheet, worked out once more."""
        e = ctx.engine
        schedules = dict(e.schedules)
        for key in ("sal_detail", "os_family_pension"):
            for row in e.rows_by_node.get(key, []):
                sd = e.schedules.get(row.id)
                if sd is not None:
                    form = get(sd.schedule_code)
                    schedules[row.id] = type(sd)(computation_id=sd.computation_id, row=row, schedule_code=sd.schedule_code, data=form.to_json(self.leave_out(key, form.clean(sd.data))))
        other = type(e)(e.c, regime=e.regime, rules=e.rules, sheet=e.sheet, rows=e.rows, schedules=schedules)
        other.what_if = True
        result = other.run()
        return result.total("tax_on_total_income"), result.total("total_income")

    # ---- the earlier years
    def earlier(self, d, ctx, problems) -> list[tuple[dict, TaxLadder]]:
        """Every year entered with the tax ladder of that year; what is wrong with one goes to `problems`."""
        out, seen = [], set()
        for n, y in enumerate(d["years"], start=1):
            ay, why = y["ay"], ""
            if not ay:
                problems.append(("REL005", {"n": n, "year": f"Row {n}", "why": "the assessment year is not entered"}))
                continue
            if ay >= ctx.ay:
                why = "it is not an earlier year"
            elif ay in seen:
                why = "it is entered twice"
            else:
                try:
                    rules = rule_set(ay, ctx.engine.status)
                    if y["regime"] in rules.regimes():
                        out.append((y, TaxLadder(rules, y["regime"], client_age_band(ctx.client, ay, ctx.engine.status), ctx.client)))
                    else:
                        why = f"the {REGIME[y['regime']].lower()} did not exist in that year"
                except MissingRule:
                    why = "Rates for this year are not loaded"
            seen.add(ay)
            if why:
                problems.append(("REL005", {"n": n, "year": f"A.Y. {ay}", "why": why}))
        return out

    def compute(self, d, ctx):
        claimed = bool(d["years"] or d["form_10e_filed"] or d["form_10e_ack"] or d["tax_with"] or d["tax_without"])
        out = {"total": ZERO, "claimed": claimed, "receipt": self.received(ctx.engine), "problems": [], "lines": []}
        if ctx.engine.what_if or not claimed:
            return out
        problems = out["problems"]
        if out["receipt"] <= 0:
            problems.append(("REL001", {}))
        else:
            relief, out["lines"] = self.working(d, ctx, out["receipt"], problems)
            out["total"] = ZERO if problems else max(ZERO, relief)
            out["lines"].append(line("Relief u/s 89", out["total"], "total", "nil until the errors are corrected" if problems else "" if relief > 0 else "the receipt costs no more tax this year than in the earlier years"))
            lacks = [w for w, there in (("its date", d["form_10e_date"]), ("its acknowledgement number", d["form_10e_ack"])) if not there]
            if not d["form_10e_filed"] or lacks:
                problems.append(("REL004", {"why": f"{' and '.join(lacks)} {'are' if len(lacks) > 1 else 'is'} not entered" if d["form_10e_filed"] else "it is not ticked as filed"}))
        return out

    def working(self, d, ctx, receipt, problems) -> tuple[Decimal, list]:
        raise NotImplementedError


@register
class ReliefArrears(_Relief89):
    """Rule 21A(2): the extra tax this year, less the extra tax had each part come in its own year."""
    code = "relief89"
    title = "Relief u/s 89 - Arrears of salary or family pension"
    receipt = "arrears"
    kinds = ("arrears", "advance_salary")
    note = "One row for each year the arrears belong to. The arrears themselves come from the salary, or from the family pension; both taxes are worked out here."
    columns = (*_Relief89.columns, amount("arrears", "Arrears belonging to that year"))

    def received(self, e, exempt=False):
        return super().received(e, exempt) + sum((e.outputs.get(r.id, {}).get("arrears") or ZERO for r in e.rows_by_node.get("os_family_pension", [])), ZERO)

    def leave_out(self, key, data):
        if key == "os_family_pension":
            return {**data, "gross": data["gross"] - data["arrears"], "arrears": ZERO}
        return super().leave_out(key, data)

    def working(self, d, ctx, receipt, problems):
        tax, income = ctx.value("tax_on_total_income"), ctx.value("total_income")
        without, income_without = self.tax_without(ctx)
        lines = [line("This year's tax with the arrears", tax, note=f"on total income of {indian(income)}"), line("This year's tax without them", without, note=f"on total income of {indian(income_without)}"),
                 line("Extra tax this year", tax - without, "sub")]
        if not d["years"]:
            problems.append(("REL002", {"what": "the years the arrears belong to"}))
            return ZERO, lines
        entered, earlier = sum((y["arrears"] for y in d["years"]), ZERO), ZERO
        if entered != receipt:
            problems.append(("REL003", {"entered": entered, "receipt": receipt}))
        for y, year in self.earlier(d, ctx, problems):
            then, more = year.tax_with_charges(y["income"]), year.tax_with_charges(y["income"] + y["arrears"])
            earlier += more - then
            lines.append(line(f"A.Y. {y['ay']}, {year.regime} regime: extra tax on {indian(y['arrears'])}", more - then, note=f"tax on {indian(y['income'] + y['arrears'])} is {indian(more)}, on {indian(y['income'])} it was {indian(then)}"))
        return tax - without - earlier, [*lines, line("Extra tax in the earlier years", earlier, "sub")]


class _AverageRate(_Relief89):
    """Rule 21A(3) and (5): the receipt at this year's average rate, less the same at the average of the average rates of the
    years before, an equal part of it added to the income of each. VERIFY with the CA."""

    def years_needed(self, ctx) -> int:
        """How many years before this one share the receipt; 0 = no relief."""
        return int(ctx.param("relief89_years_long"))

    def working(self, d, ctx, receipt, problems):
        count, income = self.years_needed(ctx), ctx.value("total_income")
        if not count:
            problems.append(("REL008", {"years": f"{ctx.param('relief89_min_service').normalize():f}"}))
            return ZERO, []
        needed = years_before(ctx.ay, count)
        if sorted(y["ay"] for y in d["years"]) != sorted(needed):
            problems.append(("REL002", {"what": f"the total income of A.Y. {', '.join(needed[:-1])} and {needed[-1]}"}))
        part, now = receipt / count, ctx.value("tax_on_total_income") / income if income else ZERO
        percent = lambda rate: f"{rate * 100:.4f}%"
        lines, rates = [line(f"Tax on the {self.receipt} at this year's average rate", receipt * now, note=f"{percent(now)} of {indian(receipt)}")], []
        for y, year in self.earlier(d, ctx, problems):
            whole = y["income"] + part
            tax = year.tax_with_charges(whole)
            rates.append(tax / whole if whole else ZERO)
            lines.append(line(f"A.Y. {y['ay']}, {year.regime} regime: tax on {indian(whole)}", tax, note=f"with {indian(part)} of the {self.receipt}; average rate {percent(rates[-1])}"))
        average = sum(rates, ZERO) / len(rates) if rates else ZERO
        lines.append(line("The same at the average rate of those years", receipt * average, "sub", f"{percent(average)} of {indian(receipt)}"))
        return receipt * (now - average), lines


@register
class ReliefGratuity(_AverageRate):
    code = "relief89_gratuity"
    title = "Relief u/s 89 - Gratuity"
    receipt = "taxable gratuity"
    kinds = ("gratuity", "gratuity_taxable")
    note = ("The taxable gratuity comes from the salary. Enter the total income of the {p:relief89_years_short} years before this one, or of the {p:relief89_years_long} years before "
            "if the service was {p:relief89_long_service} years or more. Below {p:relief89_min_service} years of service there is no relief.")

    def years_needed(self, ctx):
        found = [ctx.engine.outputs.get(r.id, {}).get("receipts", {}).get("gratuity") for r in ctx.engine.rows_by_node.get("sal_detail", [])]
        service = max((x["years"] for x in found if x), default=ZERO)
        if service < ctx.param("relief89_min_service"):
            return 0
        return int(ctx.param("relief89_years_long" if service >= ctx.param("relief89_long_service") else "relief89_years_short"))


@register
class ReliefPension(_AverageRate):
    code = "relief89_pension"
    title = "Relief u/s 89 - Commuted pension"
    receipt = "taxable commuted pension"
    kinds = ("commutation",)
    note = "The taxable commuted pension comes from the salary. Enter the total income of the {p:relief89_years_long} years before this one."


@register
class ReliefCompensation(_Relief89):
    """The rule for it is the CA's to give; until then the relief is nil and the claim holds the return back."""
    code = "relief89_compensation"
    title = "Relief u/s 89 - Compensation on termination"
    receipt = "compensation"
    kinds = ("compensation", "retrenchment", "vrs")
    note = "The compensation comes from the salary. The relief is not worked out yet: the rule for it waits for the CA."

    def working(self, d, ctx, receipt, problems):
        problems.append(("REL007", {}))
        return ZERO, []

    def compute(self, d, ctx):
        out = super().compute(d, ctx)
        found = [ctx.engine.outputs.get(r.id, {}).get("receipts", {}).get("vrs") for r in ctx.engine.rows_by_node.get("sal_detail", [])]
        exempt = sum((x["exempt"] for x in found if x), ZERO)
        if out["claimed"] and exempt and not ctx.engine.what_if:  # proviso to s.89(1)
            out["problems"] = [("REL006", {"exempt": exempt})] + [p for p in out["problems"] if p[0] != "REL001"]
        return out
