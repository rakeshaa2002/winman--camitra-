"""Schedules outside the salary head: house property, other sources, Chapter VI-A, relief, taxes paid."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError

from apps.core.validators import is_valid_pan, is_valid_tan
from apps.filing.itr_fields import STATES as STATE_LIST

from .engine import GOVERNMENT, indian
from .picker_catalogue import label
from .schedule_registry import (
    MONTHS, ZERO, Schedule, amount, boolean, date, for_return, in_col, kind, line, loan_facts, number, pick, register, select, text, to_decimal, with_default,
)

BIG = Decimal("1e12")
STATES = [["", ""], *STATE_LIST]
OWNERS = [["SE", "Self"], ["SP", "Spouse"], ["MI", "Minor child"], ["OT", "Another person"]]


def dated(kind_: str, items) -> list[dict]:
    """Income whose date is known, for the interest u/s 234C (computation/advance_tax.py)."""
    return [{"kind": kind_, "date": on.isoformat(), "amount": str(amt)} for on, amt in items if on]


class PropertyMaster(Schedule):
    title = "Property details"
    block_master = True
    extra_fields: tuple = ()

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Property", "fields": [
            text("address", "Address of the property"),
            number("share_pct", "Assessee's share (%)", "100 if owned alone"),
            *self.extra_fields,
        ]}, {"title": "For the return", "fields": [
            text("city", "Town / city / district"), select("state", "State", STATES), text("pin", "PIN code"),
            with_default(select("owner", "Owner", OWNERS, "Self, or the person whose income is clubbed"), "SE"),
        ]}, {"title": "Other owners, if the share is below 100%", "table": {"name": "co_owners", "columns": [
            text("name", "Name"), text("pan", "PAN"), number("share", "Share (%)")]}}]}

    def defaults(self):
        return {"share_pct": 100}

    def clean(self, data):
        out = super().clean(data)
        if not (0 < out["share_pct"] <= 100):
            raise ValidationError("Share must be more than 0 and at most 100 per cent.")
        if out.get("tenant_pan") and not is_valid_pan(out["tenant_pan"]):
            raise ValidationError("Tenant PAN is not in the PAN format.")
        return out

    def apply(self, row, data, outputs, user_source="MANUAL"):
        row.meta = {**row.meta, **self.to_json(data)}
        row.save()

    def inline(self, meta):
        return f"share (%) {meta.get('share_pct') or 100}"

    def instance_name(self, data):
        return str(data.get("address") or "").strip()[:60]


@register
class SelfOccupiedProperty(PropertyMaster):
    code = "property_sop"
    title = "Self occupied property"
    extra_fields = (
        date("acquired_on", "Date of acquisition or completion"),
        boolean("loan_pre_1999", "Loan taken before 1-4-1999, or not for acquisition / construction",
                "Interest limit Rs {p:hp_sop_interest_cap_pre1999@old} instead of Rs {p:hp_sop_interest_cap@old} (s.24(b)). Set by itself when the loan details are filled"),
    )


@register
class LetOutProperty(PropertyMaster):
    code = "property_letout"
    title = "Let-out property"
    extra_fields = (
        date("acquired_on", "Date of acquisition or completion"), text("tenant_name", "Tenant name"),
        text("tenant_pan", "Tenant PAN (if available)"), date("let_from", "Let from"), date("let_to", "Let to"),
        number("vacant_months", "Months vacant during the year"),
    )


@register
class DeemedLetOutProperty(PropertyMaster):
    code = "property_deemed"
    title = "Deemed let-out property"
    extra_fields = (date("acquired_on", "Date of acquisition or completion"),)


class PickedAmounts(Schedule):
    """A schedule that is one block of picked rows, each ending in an amount; the total goes to the sheet."""
    slot = ""
    heading = ""
    note = ""
    kinds: dict = {}
    repeats = None  # options that may be picked more than once; None = all
    typed_kind = ""  # the row a figure typed straight on the sheet becomes when "..." is opened
    total_label = "Total"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": self.heading or self.title, "note": self.note,
                                                   "picker": pick("items", self.slot, self.kinds, repeats=self.repeats)}]}

    def from_value(self, value):
        return {"items": [{"kind": self.typed_kind, "amount": str(value)}]} if self.typed_kind else None

    def describe(self, i: dict) -> str:
        extra = next((str(i[k]) for k in ("bank", "company", "name", "description", "insurer", "donee") if i.get(k)), "")
        return label(self.slot, i["kind"]) + (f": {extra}" if extra else "")

    def item(self, i: dict, ctx) -> tuple[Decimal, str]:
        """(amount counted, note) for one picked row."""
        return i["amount"], ""

    def compute(self, d, ctx):
        total, lines, res, by_kind = ZERO, [], [], {}
        for i in d["items"]:
            amt, note = self.item(i, ctx)
            total += amt
            by_kind[i["kind"]] = by_kind.get(i["kind"], ZERO) + amt
            res.append({"amount": amt, "note": note})
            lines.append(line(self.describe(i), amt, note=note))
        return {"total": total, "items": {"items": res}, "by_kind": by_kind, "lines": lines + [line(self.total_label, total, "total")]}


class TableAmounts(Schedule):
    """A schedule that is one table of like rows (one per certificate, person, policy ...) ending in an amount."""
    heading = ""
    note = ""
    columns: tuple = ()
    total_label = "Total"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": self.heading or self.title, "note": self.note,
                                                   "table": {"name": "items", "columns": list(self.columns)}}]}

    def from_value(self, value):
        return {"items": [{"amount": str(value)}]}

    def row(self, i: dict, ctx) -> tuple[Decimal, str]:
        return i["amount"], ""

    def compute(self, d, ctx):
        total, lines = ZERO, []
        for n, i in enumerate(d["items"], start=1):
            amt, note = self.row(i, ctx)
            total += amt
            first = next((str(i[c["name"]]) for c in self.columns if c["type"] == "text" and i[c["name"]]), f"Row {n}")
            lines.append(line(first, amt, note=note))
        return {"total": total, "lines": lines + [line(self.total_label, total, "total")]}


def _table(code_, title_, *columns_, heading_="", note_="", row_=None, total_="Total"):
    """Registers a TableAmounts schedule."""
    body = {"code": code_, "title": title_, "columns": columns_, "heading": heading_, "note": note_, "total_label": total_}
    if row_:
        body["row"] = lambda self, i, ctx: row_(i, ctx)
    return register(type(f"Table_{code_}", (TableAmounts,), body))


# ---------------------------------------------------------------- house property

@register
class GrossAnnualValue(Schedule):
    code = "gav"
    title = "Gross annual value u/s 23(1)"
    KINDS = ("municipal_value", "fair_rent", "standard_rent", "actual_rent", "unrealised_rent")

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "Values for the whole property (all co-owners)", "picker": pick("items", "gav.items", {k: kind(amount("amount", "Amount")) for k in self.KINDS}, repeats=())},
            {"title": "Vacancy", "fields": [boolean("vacancy", "Property vacant for part of the year, and that is why actual rent is lower")]},
        ]}

    def upgrade(self, data):
        if "items" in data:
            return data
        return {**data, "items": [{"kind": k, "amount": data[k]} for k in self.KINDS if to_decimal(data.get(k)) != 0]}

    def from_value(self, value):
        return {"items": [{"kind": "actual_rent", "amount": str(value)}]}

    def clean(self, data):
        out = super().clean(data)
        return {**out, "by_form": True, "deemed": bool(data.get("deemed"))} if data.get("by_form") else out

    def by_form(self, d, v, lines):
        """The rule of the house property form (house.py): the higher of actual and expected rent, less the unpaid rent."""
        expected, rent = house_expected_rent(v.get), v["actual_rent"]
        gross = (expected or rent) if d["deemed"] else rent if d["vacancy"] else max(rent, expected)
        note = "" if d["deemed"] else "actual rent: the house was vacant for some time" if d["vacancy"] else "higher of actual rent and expected rent"
        return {"total": gross - v["unrealised_rent"], "gross": gross, "unrealised": v["unrealised_rent"], "items": {"items": [{"amount": i["amount"]} for i in d["items"]]},
                "lines": [*lines, line("Rent taken", gross, "computed", note), line("Less unpaid rent", gross - v["unrealised_rent"], "total")]}

    def compute(self, d, ctx):
        v = {k: sum((i["amount"] for i in d["items"] if i["kind"] == k), ZERO) for k in self.KINDS}
        lines = [line(label("gav.items", i["kind"]), i["amount"]) for i in d["items"]]
        if d.get("by_form"):
            return self.by_form(d, v, lines)
        expected = higher = max(v["municipal_value"], v["fair_rent"])
        lines.append(line("Higher of municipal value and fair rent", higher, "computed"))
        if v["standard_rent"] > 0:
            expected = min(expected, v["standard_rent"])
            lines.append(line("Expected rent: limited to the standard rent", expected, "computed"))
        actual = max(ZERO, v["actual_rent"] - v["unrealised_rent"])
        lines.append(line("Actual rent less unrealised rent", actual, "computed"))
        gav, note = max(expected, actual), "higher of expected rent and actual rent"
        if d["vacancy"] and actual < expected:
            gav, note = actual, "actual rent: lower than expected rent because of vacancy (s.23(1)(c))"
        return {"total": gav, "items": {"items": [{"amount": i["amount"]} for i in d["items"]]},
                "lines": lines + [line("Gross annual value", gav, "total", note)]}


def house_expected_rent(value) -> Decimal:
    """s.23(1)(a): the higher of municipal value and fair rent, at most the standard rent."""
    higher = max(value("municipal_value"), value("fair_rent"))
    return min(higher, value("standard_rent")) if value("standard_rent") else higher


def _fy_start(day) -> int:
    return day.year if day.month >= 4 else day.year - 1


@register
class HousePropertyInterest(Schedule):
    """Interest u/s 24(b), loan by loan, with the pre-construction interest in five equal instalments."""
    code = "hp_interest"
    title = "Interest on borrowed capital u/s 24(b)"

    def schema(self, ctx=None):
        loan = kind(text("lender", "Lender"), text("account", "Loan account number"), date("sanctioned_on", "Sanction date"),
                    amount("interest", "Interest for the year"), amount("preconstruction", "Pre-construction interest, total"),
                    *loan_facts("lender_kind", "loan", "outstanding"))
        return {"title": self.title, "sections": [
            {"title": "Loans", "picker": pick("loans", "hp_interest.loans", {"acquisition": loan, "repair": loan})},
            {"title": "Property", "fields": [date("completed_on", "Date of acquisition or completion",
                                                  "Needed for pre-construction interest and the five-year test")]},
        ]}

    def from_value(self, value):
        return {"loans": [{"kind": "acquisition", "interest": str(value)}]}

    def clean(self, data):
        out = super().clean(data)
        if data.get("by_form"):
            return {**out, "by_form": True, "low": bool(data.get("low")), **{k: to_decimal(data.get(k)) for k in ("year", "part")}}
        if any(x["preconstruction"] for x in out["loans"]) and not out["completed_on"]:
            raise ValidationError("Pre-construction interest is allowed in equal instalments from the year of completion: enter the date of completion.")
        return out

    def by_form(self, d):
        """From the house property form (house.py): the interest of the year, the fifth of the interest before completion, and
        whether the low limit applies, as typed. The fifth goes with the first loan, so the loans add up to the claim."""
        parts = [x["interest"] + (d["part"] if n == 0 else ZERO) for n, x in enumerate(d["loans"])]
        total = d["year"] + d["part"]
        return {"total": total, "low_cap": total if d["low"] else ZERO, "items": {"loans": [{"amount": a, "note": ""} for a in parts]},
                "lines": [*(line(x["lender"] or label("hp_interest.loans", x["kind"]), x["interest"]) for x in d["loans"]),
                          *([line("Interest before completion, one-fifth", d["part"])] if d["part"] else []), line("Interest u/s 24(b), before any limit", total, "total")]}

    def compute(self, d, ctx):
        if d.get("by_form"):
            return self.by_form(d)
        this_fy = int(ctx.ay[:4]) - 1
        done = d["completed_on"]
        parts, within = int(ctx.param("hp_preconstruction_instalments")), int(ctx.param("hp_completion_years"))
        low_cap = ctx.rules.param("old", "hp_sop_interest_cap_pre1999")
        total = low = ZERO
        lines, res = [], []
        for x in d["loans"]:
            inst, note = ZERO, ""
            if x["preconstruction"]:
                n = this_fy - _fy_start(done) + 1
                inst = x["preconstruction"] / parts if 1 <= n <= parts else ZERO
                note = f"includes instalment {n} of {parts}: {inst:,.0f}" if inst else f"pre-construction interest is not due this year ({parts} years from completion)"
            amt = x["interest"] + inst
            is_low = x["kind"] == "repair"
            if x["sanctioned_on"]:
                old_loan = x["sanctioned_on"].isoformat() < ctx.param_text("hp_full_cap_loans_from")
                late = done is not None and _fy_start(done) > _fy_start(x["sanctioned_on"]) + within
                is_low = is_low or old_loan or late
            total += amt
            low += amt if is_low else ZERO
            res.append({"amount": amt, "note": note})
            lines.append(line(x["lender"] or label("hp_interest.loans", x["kind"]), amt,
                              note=note + (f"; if self-occupied, the limit is Rs {low_cap:,.0f}" if is_low else "")))
        return {"total": total, "low_cap": low, "items": {"loans": res}, "lines": lines + [line("Interest u/s 24(b), before any limit", total, "total")]}


# ---------------------------------------------------------------- capital gains

@register
class Ltcg112A(Schedule):
    code = "ltcg_112a"
    title = "Long-term capital gain u/s 112A"

    def schema(self, ctx=None):
        scrip = kind(text("isin", "ISIN"), text("name", "Name"), number("quantity", "Quantity"), date("acquired", "Date of acquisition"),
                     date("transferred", "Date of transfer"), amount("sale", "Sale consideration"), amount("cost", "Cost of acquisition"),
                     amount("fmv_2018", "Fair market value on 31-01-2018", "Only if acquired before 1-2-2018"), amount("expenses", "Expenses on transfer"))
        return {"title": self.title, "sections": [{"title": "Scrip-wise details", "note": "Amounts are totals for the scrip, not per unit. "
            "No indexation. Shares acquired before 1-2-2018: cost is the higher of actual cost and the lower of the value on 31-01-2018 and the sale consideration.",
            "picker": pick("scrips", "ltcg_112a.scrips", {k: scrip for k in ("equity", "mf", "trust")}, [["cost", "Cost allowed"], ["amount", "Gain"]])}]}

    def from_value(self, value):
        return {"scrips": [{"kind": "equity", "name": "As typed on the sheet", "sale": str(value)}]}

    def clean(self, data):
        out = super().clean(data)
        for x in out["scrips"]:
            a, t = x["acquired"], x["transferred"]
            if a and t and (t.year, t.month, t.day) <= (a.year + 1, a.month, a.day):
                raise ValidationError(f"{x['name'] or 'A scrip'}: held for 12 months or less, so the gain is short-term, not u/s 112A.")
        return out

    def compute(self, d, ctx):
        total, lines, res = ZERO, [], []
        for x in d["scrips"]:
            cost, note = x["cost"], ""
            if x["acquired"] and x["acquired"].isoformat() < ctx.param_text("ltcg_112a_grandfather_before"):
                cost = max(x["cost"], min(x["fmv_2018"], x["sale"]))
                note = "grandfathered cost" if cost != x["cost"] else "actual cost is higher"
            gain = x["sale"] - cost - x["expenses"]
            total += gain
            res.append({"cost": cost, "amount": gain, "note": note})
            lines.append(line(f"{x['name'] or 'Scrip'} {x['isin']}".strip(), gain, note=note))
        limit = ctx.param("ltcg_112a_exemption")
        exempt = max(ZERO, min(total, limit))
        return {"total": total, "items": {"scrips": res}, "dated": dated("ltcg", ((x["transferred"], r["amount"]) for x, r in zip(d["scrips"], res))), "lines": lines + [
            line("Total long-term capital gain u/s 112A", total, "computed"), line(f"Exempt up to {limit:,.0f}", exempt),
            line(f"Balance taxable at {ctx.param('ltcg_112a_rate').normalize():f}%", max(ZERO, total - exempt), "total")]}


# ---------------------------------------------------------------- salary head: taxable interest on PF contributions

@register
class PfInterest(Schedule):
    """Provisos to s.10(11) and 10(12), Rule 9D: interest on the employee's own contributions above the yearly limit.
    The fund keeps those contributions in a separate "taxable contribution account"; interest runs on its balance at
    the start of each month."""
    code = "pf_interest"
    title = "Taxable interest on provident fund contributions"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "As per the provident fund's statement", "fields": [
                amount("interest", "Taxable interest credited", "The interest on the taxable account, as in the passbook, the statement or Form 16A")]},
            {"title": "Working, if the statement does not show it (Rule 9D)",
             "note": "Limit on the employee's own contributions in a year: Rs {p:pf_own_contribution_limit}, or Rs {p:pf_own_contribution_limit_no_employer} where the "
                     "employer does not contribute. Interest runs on the balance at the start of each month.",
             "fields": [amount("opening", "Taxable account: balance on 1 April"), number("rate", "Interest rate declared, % a year")]},
            {"title": "Employee's own contributions of the year", "grid": {"name": "months", "rows": MONTHS, "columns": [amount("own", "Own contribution")]}},
        ]}

    def from_value(self, value):
        return {"interest": str(value)}

    def compute(self, d, ctx):
        limit = ctx.param("pf_own_contribution_limit_no_employer" if ctx.node.key.endswith("_2") else "pf_own_contribution_limit")
        paid = excess = balances = ZERO
        for m in d["months"]:
            balances += d["opening"] + excess  # what the taxable account held when the month began
            paid += m["own"]
            excess = max(paid - limit, ZERO)
        worked = (balances * d["rate"] / (100 * len(MONTHS))).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        lines = [line("Own contributions of the year", paid), line(f"Limit: Rs {limit:,.0f}", min(paid, limit)), line("Contributions above the limit", excess)]
        if d["rate"]:
            lines.append(line(f"Interest at {d['rate'].normalize():f}% on the taxable account", worked, note="statement figure used" if d["interest"] else ""))
        total = d["interest"] or worked
        return {"total": total, "lines": lines + [line("Taxable interest", total, "total")]}


# ---------------------------------------------------------------- business: income of a partner

@register
class FirmIncome(TableAmounts):
    code = "firm_income"
    title = "Income from partnership firm"
    heading = "One row per firm"
    note = "The share of the firm's profit is exempt u/s 10(2A). Interest and remuneration are taxed u/s 28(v), as far as the firm was allowed them."
    columns = (text("name", "Name of the firm"), text("pan", "PAN of the firm"), amount("share", "Share of profit (exempt)"),
               amount("amount", "Interest and remuneration"))
    total_label = "Taxable income from firms"

    def instance_name(self, data):
        return self.names_of(data.get("items"), "name", "Firm")


# ---------------------------------------------------------------- other sources

@register
class BankInterest(PickedAmounts):
    """One row per account. The interest on savings accounts and on deposits goes from here to 80TTA / 80TTB by itself."""
    code = "bank_interest"
    title = "Bank interest"
    slot = "bank_interest.items"
    heading = "Interest received or accrued, one row per account"
    kinds = {k: kind(in_col(text("bank", "Name of the Bank")), in_col(text("account", "Account No.")), in_col(amount("amount", "Interest")))
             for k in ("savings", "fd", "rd", "other")}
    typed_kind = "savings"
    total_label = "Total bank interest"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{
            "title": self.heading,
            "picker": pick("items", self.slot, self.kinds, [["bank", "Name of the Bank", "text"], ["account", "Account No.", "text"], ["amount", "Interest"]]),
            "foot": [{"key": "deposits", "label": "Interest on time deposits", "style": "sub"},
                     {"key": "savings", "label": "Interest on savings account", "style": "sub"},
                     {"field": amount("expenses", "Deductible expenses", "Spent wholly to earn this interest, s.57(iii). ITR-1 has no place for it"), "col": "amount"},
                     {"key": "taxable", "label": "Taxable interest", "style": "total"}]}]}

    def upgrade(self, data):
        if "items" in data:
            return data
        return {"items": [{"kind": new, "amount": data[old]} for old, new in (("savings", "savings"), ("deposits", "fd"), ("others", "other"))
                          if to_decimal(data.get(old)) != 0]}

    def compute(self, d, ctx):
        out = super().compute(d, ctx)
        k, gross = out["by_kind"], out["total"]
        savings, expenses = k.get("savings", ZERO), min(d["expenses"], max(gross, ZERO))
        taxable = gross - expenses
        time_deposits = gross - savings
        note = f"entered {d['expenses']:,.0f}; not more than the interest" if expenses < d["expenses"] else ""
        lines = out["lines"][:-1] + [line("Interest on time deposits", time_deposits, "sub"), line("Interest on savings account", savings, "sub"),
                                     line("Less: deductible expenses", expenses, note=note), line("Taxable interest", taxable, "total")]
        # what 80TTA / 80TTB may be claimed on: the interest of the kind, as far as it is taxed at all
        return {**out, "total": taxable, "lines": lines, "expenses": expenses, "savings": min(savings, taxable),
                "deposits": min(savings + k.get("fd", ZERO) + k.get("rd", ZERO), taxable),
                "foot": {"deposits": {"amount": time_deposits}, "savings": {"amount": savings}, "taxable": {"amount": taxable}}}


@register
class Dividends(PickedAmounts):
    code = "dividends"
    title = "Dividends"
    slot = "dividends.items"
    heading = "Dividends received during the year"
    kinds = {k: kind(text("company", "Company or fund"), date("received_on", "Date received"), amount("amount", "Dividend")) for k in ("domestic", "foreign", "mf")}
    typed_kind = "domestic"

    def item(self, i, ctx):
        return i["amount"], "foreign income: ITR-1 cannot be used" if i["kind"] == "foreign" else ""

    def compute(self, d, ctx):
        return {**super().compute(d, ctx), "dated": dated("dividend", ((i["received_on"], i["amount"]) for i in d["items"]))}


@register
class Gifts(PickedAmounts):
    """s.56(2)(x): money, and movable property, are tested against the limit in the aggregate; each immovable property by itself."""
    code = "gifts"
    title = "Gifts taxable u/s 56(2)(x)"
    slot = "gifts.items"
    heading = "Gifts received without, or for inadequate, consideration"
    note = "Gifts from relatives, on marriage, by will or inheritance are not taxable: leave them out."
    kinds = {
        "money": kind(text("name", "From"), amount("amount", "Money received")),
        "movable": kind(text("name", "From"), amount("amount", "Fair market value"), amount("paid", "Amount paid")),
        "immovable": kind(text("name", "From"), amount("amount", "Stamp duty value"), amount("paid", "Amount paid")),
    }
    typed_kind = "money"

    def compute(self, d, ctx):
        benefit = lambda i: max(ZERO, i["amount"] - i.get("paid", ZERO))
        pool = {k: sum((benefit(i) for i in d["items"] if i["kind"] == k), ZERO) for k in ("money", "movable")}
        limit, pct = ctx.param("gift_exempt_limit"), ctx.param("gift_immovable_pct")
        total, lines, res = ZERO, [], []
        for i in d["items"]:
            b = benefit(i)
            if i["kind"] == "immovable":
                taxed = b > max(limit, i["paid"] * pct / 100)
                note = "" if taxed else f"within the limit of Rs {limit:,.0f} or {pct.normalize():f}% of the price: not taxable"
            else:
                taxed = pool[i["kind"]] > limit
                note = "" if taxed else f"total does not exceed Rs {limit:,.0f}: not taxable"
            amt = b if taxed else ZERO
            total += amt
            res.append({"amount": amt, "note": note})
            lines.append(line(self.describe(i), amt, note=note))
        return {"total": total, "items": {"items": res}, "lines": lines + [line("Gifts taxable u/s 56(2)(x)", total, "total")]}


@register
class InterestIncome(PickedAmounts):
    code = "interest_income"
    title = "Interest income"
    slot = "interest_income.items"
    kinds = {k: kind(text("name", "Paid by"), amount("amount", "Interest")) for k in ("bonds", "refund", "loans", "other")}
    typed_kind = "other"


_table("kvp_interest", "KVP interest", text("number", "Certificate number"), date("bought_on", "Date of purchase"), amount("face", "Face value"),
       amount("amount", "Interest accrued this year"))
_table("nsc_interest", "NSC interest", text("number", "Certificate number"), date("bought_on", "Date of purchase"), amount("face", "Face value"),
       amount("amount", "Interest accrued this year"), note_="Interest accrued in years 1 to 4 is treated as reinvested: it also qualifies u/s 80C (old regime).")
_table("other_person_income", "Other person's income (clubbed u/s 60 to 64)", text("name", "Person"), text("relation", "Relation"),
       text("nature", "Nature of income and section"), amount("amount", "Income clubbed"))
_table("other_income", "Other income", text("description", "Description"), amount("amount", "Amount"))


@register
class MinorChild(Schedule):
    """Clubbed u/s 64(1A), one row per child. The exemption u/s 10(32) is per child and old regime only."""
    code = "minor_child"
    title = "Minor child's income (clubbed u/s 64(1A))"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "One row per child", "note": "Leave out income from the child's own manual work or talent, "
            "and the income of a child with a disability u/s 80U.", "table": {"name": "children", "columns": [
                text("name", "Child's name"), text("nature", "Nature of income"), amount("amount", "Income")]}}]}

    def from_value(self, value):
        return {"children": [{"amount": str(value)}]}

    def instance_name(self, data):
        return self.names_of(data.get("children"), "name", "Child")

    def compute(self, d, ctx):
        gross = exempt = ZERO
        lines = []
        for n, c in enumerate(d["children"], start=1):
            ex = ctx.capped("10(32)", c["amount"])
            gross, exempt = gross + c["amount"], exempt + ex
            lines += [line(c["name"] or f"Child {n}", c["amount"]), line("Less: exempt u/s 10(32)", ex, note="" if ctx.allowed("10(32)") else "not allowed under the new regime")]
        work = [("Income of the children", gross), (f"Less: exempt u/s 10(32), up to Rs {ctx.capped('10(32)', BIG):,.0f} a child", exempt), ("Taxable", gross - exempt)] if exempt else []
        return {"total": gross - exempt, "cap_working": work, "lines": lines + [line("Income clubbed", gross - exempt, "total")]}


@register
class RentalOtherSources(Schedule):
    code = "os_rental"
    title = "Rental income: land, building with plant, machinery"

    def schema(self, ctx=None):
        entry = kind(text("description", "Details"), amount("amount", "Amount"))
        return {"title": self.title, "sections": [
            {"title": "Rent received", "picker": pick("income", "os_rental.income", {k: entry for k in ("building", "land", "plant")})},
            {"title": "Less: deductions u/s 57", "picker": pick("deductions", "os_rental.deductions", {k: entry for k in ("depreciation", "insurance", "other", "repairs")})},
        ]}

    def from_value(self, value):
        return {"income": [{"kind": "building", "amount": str(value)}]}

    def compute(self, d, ctx):
        rent, ded = (sum((i["amount"] for i in d[k]), ZERO) for k in ("income", "deductions"))
        lines = [line(label(f"os_rental.{k}", i["kind"]), i["amount"]) for k in ("income", "deductions") for i in d[k]]
        return {"total": rent - ded, "items": {k: [{"amount": i["amount"]} for i in d[k]] for k in ("income", "deductions")}, "lines": lines + [
            line("Gross rent", rent, "computed"), line("Less: deductions u/s 57", ded), line("Taxable rent", rent - ded, "total")]}


@register
class FamilyPension(Schedule):
    code = "family_pension"
    title = "Family pension u/s 56(2)(ii)"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Family pension", "fields": [
            amount("gross", "Family pension received during the year"), amount("arrears", "Of which arrears of earlier years", "Read by 'Relief u/s 89 - Arrears'"),
        ]}]}

    def clean(self, data):
        out = super().clean(data)
        if out["arrears"] > out["gross"]:
            raise ValidationError("The arrears are part of the family pension received, so they cannot be more than it.")
        return out

    def compute(self, d, ctx):
        gross = d["gross"]
        ded = ctx.capped("57(iia)", gross, gross=gross)
        work = [("Family pension received", gross), (f"Less: u/s 57(iia), lower of 1/3 and {ctx.param('family_pension_ded_cap'):,.0f}", ded),
                ("Taxable", gross - ded)] if gross else []
        return {"total": gross - ded, "gross": gross, "arrears": d["arrears"], "deduction": ded, "cap_working": work, "lines": [
            line("Family pension received", gross),
            line("Less: deduction u/s 57(iia) - 1/3rd, limited per regime", ded),
            line("Taxable family pension", gross - ded, "total"),
        ]}


@register
class List80C(PickedAmounts):
    code = "list_80c"
    title = "Deductions u/s 80C"
    slot = "list_80c.items"
    heading = "Payments and investments during the year"
    kinds = {k: kind(text("description", "Policy / account / details"), amount("amount", "Amount"))
             for k in ("fd5", "tuition", "elss", "epf", "lic", "nsc", "housing_principal", "ppf", "scss", "ssy", "ulip", "other")}
    typed_kind = "other"
    total_label = "Total u/s 80C (before the 80CCE limit)"

    def upgrade(self, data):
        def fix(i):
            if "nature" not in i:
                return i
            n = i["nature"]
            if n == "stamp_duty":
                return {"kind": "other", "description": f"Stamp duty / registration {i.get('description') or ''}".strip(), "amount": i.get("amount")}
            return {"kind": n, "description": i.get("description"), "amount": i.get("amount")}
        return {**data, "items": [fix(i) for i in data["items"]]} if data.get("items") else data


_table("ded_80ccc", "Pension fund contribution u/s 80CCC", text("insurer", "Insurer"), text("policy", "Policy number"), amount("amount", "Amount paid"))
_table("ded_80ccd1", "NPS contribution u/s 80CCD(1)", text("pran", "PRAN"), date("paid_on", "Date"), amount("amount", "Tier I contribution"))
_table("ded_80ccd1b", "Additional NPS contribution u/s 80CCD(1B)", text("pran", "PRAN"), date("paid_on", "Date"), amount("amount", "Contribution"),
       note_="Do not repeat an amount already claimed u/s 80CCD(1).")


@register
class EmployerNps(Schedule):
    """One line for each employer: what stands in its salary, within its own limit. No amount is entered here."""
    code = "ded_80ccd2"
    title = "Employer's contribution to NPS u/s 80CCD(2)"
    gathers = True
    SALARY = ("sal_detail", "sal_monthly", "sal_form16")  # the ways to enter an employer's salary that have a place for it
    depends_on = (*SALARY, "basic_da_block")

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "From the salary of each employer", "fields": [], "note": "The amount is the 'Employer's contribution to NPS' in that employer's salary. Enter or correct it there. "
             "The limit is worked out for each employer from its own Basic + DA."},
            {"title": "Typed here in an earlier version: not used", "legacy": True, "table": {"name": "items", "columns": [
                text("employer", "Employer"), text("pran", "PRAN"), amount("amount", "Amount")]}}]}

    def from_value(self, value):
        return {"items": [{"amount": str(value)}]}

    def compute(self, d, ctx):
        e, employers = ctx.engine, []
        typed = [i["amount"] for i in d["items"] if i["amount"]]
        if e.rows_by_node[ctx.node.key][0].id != ctx.row.id:
            return {"total": ZERO, "lines": [line("Every employer is counted in the first row of this deduction", ZERO)], "typed": typed, "employers": [], "extra": True}
        for n, block in enumerate(e.rows_by_node.get("employer", []), start=1):
            rows = [r for key in self.SALARY for r in e.rows_by_node.get(key, []) if r.parent_row_id == block.id]
            paid = sum((Decimal(e.outputs.get(r.id, {}).get("nps_employer") or 0) for r in rows), ZERO)
            if not paid:
                continue
            base, government = e.values.get(("basic_da_block", block.id), ZERO), block.meta.get("employer_category") in GOVERNMENT
            allowed, limit = (ctx.capped("80CCD(2)", x, salary_basic_da=base, is_govt_employer=government) for x in (paid, BIG))
            if str(block.meta.get("employer_category") or "").startswith("pensioner"):  # a former employer pays no contribution
                allowed = limit = ZERO
            pct = ctx.param("ded_80ccd2_pct_govt" if government else "ded_80ccd2_pct").normalize()
            employers.append({"block": block.id, "name": block.meta.get("name") or f"Employer {n}", "paid": paid, "basic_da": base, "allowed": allowed, "limit": limit,
                              "basis": f"Cap {pct:f}% of Basic + DA ({indian(base)})", "note": f"{indian(paid)} in salary; limit {pct:f}% of Basic + DA {indian(base)}"})
        total, work = sum((x["allowed"] for x in employers), ZERO), []
        if len(employers) == 1 and total != employers[0]["paid"]:
            work = [("Employer contribution", employers[0]["paid"]), (employers[0]["basis"], employers[0]["limit"]), ("Allowed", total)]
        elif any(x["allowed"] != x["paid"] for x in employers):
            work = [*((f"{x['name']}: {indian(x['paid'])} in salary. {x['basis']}", x["allowed"]) for x in employers), ("Allowed", total)]
        return {"total": total, "typed": typed, "employers": employers, "cap_working": work,
                "lines": [line(x["name"], x["allowed"], note=x["note"]) for x in employers] + [line("Deduction u/s 80CCD(2)", total, "total")]}


GGA_CLAUSES = [["", ""], ["80GGA2a", "(a) Scientific research"], ["80GGA2aa", "(aa) Social science or statistical research"], ["80GGA2b", "(b) Rural development: institution"],
               ["80GGA2bb", "(bb) Approved eligible project"], ["80GGA2c", "(c) Conservation of natural resources, afforestation"], ["80GGA2cc", "(cc) Notified afforestation fund"],
               ["80GGA2d", "(d) Notified rural development fund"], ["80GGA2e", "(e) National Urban Poverty Eradication Fund"]]
_table("ded_80gga", "Donation u/s 80GGA", text("donee", "Donee"), text("pan", "PAN"), amount("amount", "Amount"),
       for_return(select("clause", "Clause of s.80GGA(2)", GGA_CLAUSES)), for_return(select("mode", "Paid by", [["bank", "Bank / UPI / cheque"], ["cash", "Cash"]])),
       for_return(text("address", "Address")), for_return(text("city", "City")), for_return(select("state", "State", STATES)), for_return(text("pin", "PIN code")))


@register
class AdditionalEmployees(TableAmounts):
    """A percentage of the wages of new employees, for three years. Only against profits of a business with tax audit."""
    code = "ded_80jjaa"
    title = "Additional employee cost u/s 80JJAA"
    depends_on = ("business",)
    note = "Only with income from a business whose accounts are audited u/s 44AB. The accountant's report in Form 10DA is filed before the return."
    total_label = "Deduction u/s 80JJAA"
    columns = (select("year", "Year of employment", [["", ""], ["1", "1st year"], ["2", "2nd year"], ["3", "3rd year"]]), text("form", "Form 10DA acknowledgement no."),
               amount("amount", "Additional employee cost"))

    def upgrade(self, data):
        """The year was typed as text."""
        number_in = lambda v: next((c for c in str(v or "") if c in "123"), "")
        return {**data, "items": [{**(i or {}), "year": number_in((i or {}).get("year"))} for i in data.get("items") or []]}

    def compute(self, d, ctx):
        pct, business, lines, total = ctx.param("ded_80jjaa_pct"), ctx.value("business") > 0, [], ZERO
        for n, i in enumerate(d["items"], start=1):
            amt = i["amount"] * pct / 100 if business else ZERO
            total += amt
            lines.append(line(f"Employees in their {dict(self.columns[0]['options'])[i['year']]}" if i["year"] else f"Row {n}", amt,
                              note=f"{pct.normalize():f}% of {indian(i['amount'])}" if business else "no business income, so no deduction"))
        return {"total": total, "cost": sum((i["amount"] for i in d["items"]), ZERO), "business": business,
                "missing": [n for n, i in enumerate(d["items"], start=1) if i["amount"] and not (i["year"] and i["form"])],
                "lines": lines + [line(self.total_label, total, "total")]}


_table("ded_80ggc", "Contribution to a political party u/s 80GGC", text("party", "Party or electoral trust"), text("pan", "PAN"), date("paid_on", "Date"),
       select("mode", "Paid by", [["bank", "Bank / UPI / cheque"], ["cash", "Cash"]]), amount("amount", "Amount"),
       for_return(text("reference", "Transaction or cheque number")), for_return(text("ifsc", "IFSC of the bank")),
       row_=lambda i, ctx: (ZERO, "cash is not allowed") if i["mode"] == "cash" else (i["amount"], ""))


def _education_loan(i, ctx):
    """s.80E: the year interest is first paid and the years after it, eight in all."""
    fy, years = int(ctx.ay[:4]) - 1, int(ctx.param("ded_80e_years"))
    if i["first_paid"] and not 0 <= fy - _fy_start(i["first_paid"]) < years:
        return ZERO, f"beyond {years} years from the first interest payment"
    return i["amount"], ""


_table("ded_80e", "Interest on education loan u/s 80E", text("lender", "Lender"), text("student", "Loan for (self, spouse, child)"),
       date("first_paid", "Interest first paid on"), amount("amount", "Interest paid"),
       *loan_facts("lender_kind", "account", "taken_on", "loan", "outstanding"), row_=_education_loan)


def _sanctioned(section):
    """The loan must be sanctioned between ded_<section>_from and _to, and not exceed ded_<section>_loan_max if there is one."""
    def row(i, ctx):
        s, start, end = i["sanctioned_on"], ctx.param_text(f"ded_{section}_from"), ctx.param_text(f"ded_{section}_to")
        max_loan = ctx.param(f"ded_{section}_loan_max") if ctx.rules.has_param(ctx.regime, f"ded_{section}_loan_max") else None
        if s and not start <= s.isoformat() <= end:
            return ZERO, f"loan must be sanctioned between {start} and {end}"
        if max_loan and i.get("loan", ZERO) > max_loan:
            return ZERO, f"loan above Rs {max_loan:,.0f}"
        return i["amount"], ""
    return row


_table("ded_80ee", "Interest on housing loan u/s 80EE", text("lender", "Lender"), date("sanctioned_on", "Sanction date"), amount("loan", "Loan amount"),
       amount("amount", "Interest not claimed u/s 24(b)"), *loan_facts("lender_kind", "account", "outstanding"), row_=_sanctioned("80ee"),
       note_="First home; loan up to Rs {l:ded_80ee_loan_max}, house up to Rs {l:ded_80ee_house_max}. Only interest above the 24(b) limit.")
_table("ded_80eea", "Interest on housing loan u/s 80EEA", text("lender", "Lender"), date("sanctioned_on", "Sanction date"),
       amount("amount", "Interest not claimed u/s 24(b)"), *loan_facts("lender_kind", "account", "loan", "outstanding"),
       for_return(amount("stamp_value", "Stamp duty value of the house")), row_=_sanctioned("80eea"),
       note_="First home; stamp duty value up to Rs {l:ded_80eea_stamp_value_max}. Only interest above the 24(b) limit.")
_table("ded_80eeb", "Interest on electric vehicle loan u/s 80EEB", text("lender", "Lender"), date("sanctioned_on", "Sanction date"),
       text("vehicle", "Vehicle number"), amount("amount", "Interest paid"), *loan_facts("lender_kind", "account", "loan", "outstanding"), row_=_sanctioned("80eeb"))


@register
class Deduction80CCH(PickedAmounts):
    """Agniveer Corpus Fund. The Central Government's contribution is deductible in both regimes, the Agniveer's own only in the old."""
    code = "ded_80cch"
    title = "Contribution to Agniveer Corpus Fund u/s 80CCH"
    slot = "ded_80cch.items"
    kinds = {k: kind(text("description", "Details"), amount("amount", "Contribution")) for k in ("government", "own")}
    typed_kind = "government"
    repeats = ()
    total_label = "Deduction u/s 80CCH"

    def item(self, i, ctx):
        if i["kind"] == "own" and ctx.regime == "new":
            return ZERO, "own contribution is not allowed under the new regime"
        return i["amount"], ""


@register
class Deduction80D(Schedule):
    code = "ded_80d"
    title = "Deduction u/s 80D - health insurance"

    def schema(self, ctx=None):
        whom = select("whom", "For", [["self", "Self and family"], ["parents", "Parents"]])
        return {"title": self.title, "sections": [
            {"title": "Premium and expenditure", "note": "Premium must not be paid in cash. A preventive check-up counts within the limits, not on top of them.",
             "picker": pick("items", "ded_80d.items", {
                 "self_premium": kind(text("insurer", "Insurer"), amount("amount", "Premium"), for_return(text("policy", "Policy number"))),
                 "parents_premium": kind(text("insurer", "Insurer"), amount("amount", "Premium"), for_return(text("policy", "Policy number"))),
                 "preventive": kind(whom, amount("amount", "Check-up cost")),
                 "medical": kind(whom, amount("amount", "Expenditure (not insured)")),
             })},
            {"title": "Senior citizens", "fields": [
                boolean("family_senior", "Spouse or a dependent child covered is a senior citizen", "The assessee's own age comes from the date of birth"),
                boolean("parents_senior", "Either parent is a senior citizen"),
            ]},
        ]}

    def upgrade(self, data):
        if "items" in data:
            return data
        old = (("self_premium", "self_premium", None), ("self_preventive", "preventive", "self"), ("self_medical", "medical", "self"),
               ("parents_premium", "parents_premium", None), ("parents_preventive", "preventive", "parents"), ("parents_medical", "medical", "parents"))
        return {**data, "items": [{"kind": k, "amount": data[f], **({"whom": w} if w else {})} for f, k, w in old if to_decimal(data.get(f)) != 0]}

    def compute(self, d, ctx):
        res = {"items": [{"amount": i["amount"]} for i in d["items"]]}
        if not ctx.allowed("80D"):
            return {"total": ZERO, "items": res, "lines": [line("80D is not available under the new regime", ZERO)]}
        got = lambda k, whom=None: sum((i["amount"] for i in d["items"] if i["kind"] == k and i.get("whom") == whom), ZERO)
        prev_left = ctx.param("ded_80d_preventive")
        lines, claimed, total, sides = [], ZERO, ZERO, {}
        for whom, name, senior, key in (("self", "Self and family", ctx.is_senior or d["family_senior"], "ded_80d_self"),
                                        ("parents", "Parents", d["parents_senior"], "ded_80d_parents")):
            premium = got(f"{whom}_premium")
            prev = min(got("preventive", whom), prev_left)
            prev_left -= prev
            spent = got("medical", whom)
            medical = spent if senior and premium == 0 else ZERO
            limit = ctx.param(key + ("_senior" if senior else ""))
            allowed = min(premium + prev + medical, limit)
            if premium or got("preventive", whom) or spent:
                lines += [line(f"{name}: premium, check-up and medical", premium + prev + medical,
                               note="medical expenditure counts only for an uninsured senior citizen" if spent and not medical else ""),
                          line(f"{name}: allowed, limit {limit:,.0f}", allowed, "computed")]
            sides[whom] = {"senior": bool(senior), "premium": premium, "preventive": prev, "medical": medical, "allowed": allowed}
            claimed, total = claimed + premium + got("preventive", whom) + spent, total + allowed
        lines.append(line("Deduction u/s 80D", total, "total", f"preventive check-up limited to {ctx.param('ded_80d_preventive'):,.0f} in all"))
        work = [("Premium and expenditure entered", claimed), ("Limits u/s 80D: see the working behind '...'", total), ("Allowed", total)] if claimed > total else []
        return {"total": total, "items": res, "sides": sides, "cap_working": work, "lines": lines}


@register
class DeductionDisability(Schedule):
    code = "ded_disability"
    title = "Disability deduction (80DD / 80U)"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Certificate from the medical authority", "fields": [
            select("severity", "Disability", [["normal", "40% or more (disability)"], ["severe", "80% or more (severe disability)"]]),
            text("certificate_no", "Certificate number / date"),
            select("nature", "Nature of the disability", [["", ""], ["1", "Autism, cerebral palsy or multiple disabilities"], ["2", "Other"]]),
            text("form_10ia", "Form 10-IA acknowledgement number"), text("udid", "UDID number, if any"),
        ]}, {"title": "Dependant (s.80DD only)", "fields": [
            select("relation", "Relation", [["", ""], ["1", "Spouse"], ["2", "Son"], ["3", "Daughter"], ["4", "Father"], ["5", "Mother"], ["6", "Brother"], ["7", "Sister"]]),
            text("dependant_pan", "PAN of the dependant"),
        ]}]}

    def compute(self, d, ctx):
        section = ctx.node.rule_section or "80U"
        total = ctx.capped(section, BIG, severe=d["severity"] == "severe")
        return {"total": total, "lines": [line(f"Deduction u/s {section} (fixed amount)", total, "total")]}


DISEASES = [["", ""], ["a", "Dementia"], ["b", "Dystonia musculorum deformans"], ["c", "Motor neuron disease"], ["d", "Ataxia"], ["e", "Chorea"], ["f", "Hemiballismus"],
            ["g", "Aphasia"], ["h", "Parkinson's disease"], ["i", "Malignant cancer"], ["j", "Full blown AIDS"], ["k", "Chronic renal failure"],
            ["l", "Haematological disorders"], ["m", "Haemophilia"], ["n", "Thalassaemia"]]


@register
class Deduction80DDB(Schedule):
    code = "ded_80ddb"
    title = "Deduction u/s 80DDB - specified diseases"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Treatment", "fields": [
            amount("expenditure", "Amount actually paid for treatment"),
            amount("reimbursed", "Received from insurer / employer"),
            boolean("patient_senior", "Patient is a senior citizen"),
            boolean("dependant", "Patient is a dependant, not the assessee"),
            select("disease", "Disease (Rule 11DD)", DISEASES),
        ]}]}

    def compute(self, d, ctx):
        claimed = max(ZERO, d["expenditure"] - d["reimbursed"])
        total = ctx.capped("80DDB", claimed, patient_senior=d["patient_senior"])
        work = [("Expenditure less reimbursement", claimed), ("Cap u/s 80DDB", total), ("Allowed", total)] if claimed > total else []
        return {"total": total, "cap_working": work, "lines": [line("Expenditure less reimbursement", claimed), line("Deduction u/s 80DDB", total, "total")]}


@register
class Deduction80G(Schedule):
    code = "ded_80g"
    title = "Deduction u/s 80G - donations"
    depends_on = ("adjusted_gti_80g",)
    CATS = ("100_no_limit", "50_no_limit", "100_limit", "50_limit")

    def schema(self, ctx=None):
        entry = kind(text("donee", "Donee"), text("donee_pan", "Donee PAN"), text("address", "Address"),
                     select("mode", "Paid by", [["bank", "Bank / UPI / cheque"], ["cash", "Cash"]]), amount("amount", "Amount donated"),
                     for_return(text("city", "City")), for_return(select("state", "State", STATES)), for_return(text("pin", "PIN code")),
                     for_return(text("reference", "Transaction or cheque number")), for_return(text("ifsc", "IFSC of the bank")))
        return {"title": self.title, "sections": [{"title": "Donations", "note": "A donation above Rs {p:ded_80g_cash_limit} in cash is not deductible.",
                                                   "picker": pick("donations", "ded_80g.items", {c: entry for c in self.CATS}, [["amount", "Eligible"]])}]}

    def upgrade(self, data):
        rows = []
        for r in data.get("donations") or []:
            if "category" not in r:
                rows.append(r)
                continue
            common = {"kind": r["category"], "donee": r.get("donee"), "donee_pan": r.get("donee_pan")}
            cash = to_decimal(r.get("cash"))
            if to_decimal(r.get("amount")) - cash:
                rows.append({**common, "mode": "bank", "amount": str(to_decimal(r.get("amount")) - cash)})
            if cash:
                rows.append({**common, "mode": "cash", "amount": str(cash)})
        return {**data, "donations": rows}

    def compute(self, d, ctx):
        sums = {c: ZERO for c in self.CATS}
        cash, pct, half = ctx.param("ded_80g_cash_limit"), ctx.param("ded_80g_qualifying_pct"), ctx.param("ded_80g_half_pct") / 100
        lines, res = [], []
        for r in d["donations"]:
            refused = r["mode"] == "cash" and r["amount"] > cash
            eligible = ZERO if refused else r["amount"]
            note = f"cash above Rs {cash:,.0f} is not allowed" if refused else ""
            sums[r["kind"]] += eligible
            res.append({"amount": eligible, "note": note})
            lines.append(line(f"{r['donee'] or 'Donation'} ({label('ded_80g.items', r['kind'])})", eligible, note=note))
        agti = max(ctx.value("adjusted_gti_80g"), ZERO)
        limit = agti * pct / 100
        q100 = min(sums["100_limit"], limit)
        q50 = min(sums["50_limit"], max(limit - q100, ZERO))
        total = sums["100_no_limit"] + sums["50_no_limit"] * half + q100 + q50 * half
        if not ctx.allowed("80G"):
            total = ZERO
        lines += [line("Adjusted gross total income", agti), line(f"Qualifying limit ({pct.normalize():f}%)", limit), line("Deduction u/s 80G", total, "total")]
        claimed = sum((r["amount"] for r in d["donations"]), ZERO)
        work = [("Donated", claimed), (f"Qualifying limit: {pct.normalize():f}% of adjusted gross total income", limit), (f"Allowed at 100% / {half * 100:.0f}%", total)] if claimed > total else []
        allowed = {"100_no_limit": sums["100_no_limit"], "50_no_limit": sums["50_no_limit"] * half, "100_limit": q100, "50_limit": q50 * half}
        return {"total": total, "items": {"donations": res}, "allowed": allowed, "cap_working": work, "lines": lines}


@register
class Deduction80GG(Schedule):
    code = "ded_80gg"
    title = "Deduction u/s 80GG - rent paid"
    depends_on = ("adjusted_ti_80gg",)

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Rent (no HRA received; Form 10BA filed)", "fields": [
            amount("rent", "Rent paid during the year"), number("months", "Months for which rent was paid"),
            boolean("form_10ba", "Form 10BA filed"), text("form_10ba_ack", "Form 10BA acknowledgement number"),
        ]}]}

    def defaults(self):
        return {"months": 12}

    def compute(self, d, ctx):
        ati = max(ctx.value("adjusted_ti_80gg"), ZERO)
        total = ctx.capped("80GG", BIG, rent=d["rent"], months=d["months"], adjusted_ti=ati)
        monthly, share, less = (ctx.param(f"ded_80gg_{k}") for k in ("monthly", "income_pct", "rent_excess_pct"))
        work = [("Rent paid", d["rent"]), (f"(a) Rs {monthly:,.0f} a month, {d['months']:.0f} months", monthly * d["months"]),
                (f"(b) {share.normalize():f}% of adjusted total income", ati * share / 100),
                (f"(c) Rent paid less {less.normalize():f}% of adjusted total income", max(ZERO, d["rent"] - ati * less / 100)), ("Allowed: least of the three", total)]
        return {"total": total, "cap_working": work if d["rent"] else [], "lines": [
            line("Adjusted total income", ati), *[line(a, b) for a, b in work[1:4]],
            line("Deduction u/s 80GG", total, "total", "" if d["form_10ba"] else "Form 10BA must be filed to claim this"),
        ]}


@register
class Relief9091(Schedule):
    """Double taxation relief: the foreign tax, limited to Indian tax on the same income at the average rate."""
    code = "relief_90_91"
    title = "Relief u/s 90, 90A or 91 - foreign tax credit"
    depends_on = ("tax_on_total_income", "total_income")

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "One row per country", "table": {"name": "countries", "columns": [
                text("country", "Country"), select("section", "Section", [["90", "90"], ["90A", "90A"], ["91", "91 (no treaty)"]]),
                amount("income", "Foreign income (Rs)"), amount("tax", "Foreign tax paid (Rs)"), text("article", "Treaty article")]}},
            {"title": "Form 67", "note": "Form 67 is mandatory. Relief u/s 90 to 91 cannot be claimed in ITR-1.", "fields": [
                text("form_67", "Form 67 acknowledgement number"), date("form_67_date", "Filed on")]},
        ]}

    def from_value(self, value):
        return {"countries": [{"tax": str(value)}]}

    def compute(self, d, ctx):
        ti, tax = ctx.value("total_income"), ctx.value("tax_on_total_income")
        rate = tax / ti if ti > 0 else ZERO
        total, claimed, lines = ZERO, ZERO, []
        for c in d["countries"]:
            limit = c["income"] * rate if c["income"] else c["tax"]
            rel = min(c["tax"], limit)
            total, claimed = total + rel, claimed + c["tax"]
            lines += [line(f"{c['country'] or 'Foreign tax'}: tax paid abroad", c["tax"]),
                      line("Indian tax on that income at the average rate", limit if c["income"] else None, note="" if c["income"] else "enter the foreign income to apply this limit")]
        work = [("Foreign tax paid", claimed), (f"Cap: Indian tax at the average rate, {rate * 100:.2f}%", total), ("Allowed", total)] if claimed > total else []
        return {"total": total, "claimed": claimed, "form_67": d["form_67"], "cap_working": work, "lines": lines + [
            line("Relief u/s 90 to 91", total, "total", "" if d["form_67"] else "Form 67 must be filed to claim this relief")]}


@register
class BroughtForwardLosses(PickedAmounts):
    code = "bf_losses"
    title = "Brought forward losses set off"
    slot = "bf_losses.items"
    heading = "Losses, one row per year of origin"
    note = "Enter what is brought forward from the year of the loss, and how much of it is set off this year. A brought-forward loss cannot be claimed in ITR-1."
    kinds = {k: kind(text("ay_origin", "Assessment year of the loss (e.g. 2023-24)"), amount("brought_forward", "Brought forward to this year"), amount("amount", "Set off this year"))
             for k in ("business", "house_property", "ltcl", "stcl", "speculation", "depreciation")}
    typed_kind = "business"
    YEARS = {"speculation": "loss_carry_forward_years_speculation", "depreciation": None}  # parameter; None = no expiry

    def clean(self, data):
        out = super().clean(data)
        for i in out["items"]:
            if i["ay_origin"] and not (i["ay_origin"][:4].isdigit() and len(i["ay_origin"]) == 7):
                raise ValidationError(f"Assessment year '{i['ay_origin']}' should look like 2023-24.")
            if i["brought_forward"] and i["amount"] > i["brought_forward"]:
                raise ValidationError(f"{label(self.slot, i['kind'])}: {i['amount']:,.0f} is set off, but only {i['brought_forward']:,.0f} is brought forward.")
        return out

    def compute(self, d, ctx):
        out = super().compute(d, ctx)
        for i, done, shown in zip(d["items"], out["items"]["items"], out["lines"]):
            left = i["brought_forward"] - i["amount"]
            if left > 0 and "expired" not in done["note"]:
                done["note"] = shown["note"] = "; ".join(x for x in (done["note"], f"{left:,.0f} left to carry forward") if x)
        return {**out, "brought_forward": sum((i["brought_forward"] for i in d["items"]), ZERO)}

    def item(self, i, ctx):
        years = self.YEARS.get(i["kind"], "loss_carry_forward_years")
        if not i["ay_origin"]:
            return i["amount"], ""
        if years is None:
            return i["amount"], f"A.Y. {i['ay_origin']}, no expiry"
        last = int(i["ay_origin"][:4]) + int(ctx.param(years))
        expiry = f"{last}-{(last + 1) % 100:02d}"
        if int(ctx.ay[:4]) > last:
            return ZERO, f"expired: could be set off up to A.Y. {expiry}"
        return i["amount"], f"A.Y. {i['ay_origin']}, expires after A.Y. {expiry}"


@register
class TaxCredit(TableAmounts):
    """Credit of AMT or MAT by the year it arose; the part used this year goes to the sheet."""
    code = "tax_credit"
    title = "Credit of the minimum tax brought forward"
    heading = "Credit, one row per year of origin"
    note = "The sheet allows at most the amount by which the tax on total income is above the minimum tax."
    columns = (text("ay_origin", "Assessment year of the credit"), amount("available", "Brought forward to this year"), amount("amount", "Used this year"))
    total_label = "Used this year"

    def clean(self, data):
        out = super().clean(data)
        for i in out["items"]:
            if i["ay_origin"] and not (i["ay_origin"][:4].isdigit() and len(i["ay_origin"]) == 7):
                raise ValidationError(f"Assessment year '{i['ay_origin']}' should look like 2023-24.")
            if i["available"] and i["amount"] > i["available"]:
                raise ValidationError(f"{i['amount']:,.0f} is used, but only {i['available']:,.0f} is brought forward.")
        return out

    def row(self, i, ctx):
        if not i["ay_origin"]:
            return i["amount"], ""
        last = int(i["ay_origin"][:4]) + int(ctx.param("min_tax_credit_years"))
        until = f"{last}-{(last + 1) % 100:02d}"
        if int(ctx.ay[:4]) > last:
            return ZERO, f"expired: could be used up to A.Y. {until}"
        return i["amount"], f"can be used up to A.Y. {until}"


TDS_SECTIONS = [["192A", "192A PF withdrawal"], ["193", "193 Interest on securities"], ["194", "194 Dividends"],
                ["194A", "194A Interest other than securities"], ["194D", "194D Insurance commission"],
                ["194DA", "194DA Life insurance payout"], ["194I", "194I Rent"], ["194IA", "194IA Property (TDS by buyer)"],
                ["194P", "194P Senior citizen (bank)"], ["194Q", "194Q Purchase of goods"], ["206C", "TCS u/s 206C"],
                ["other", "Other"]]


@register
class TdsTcs(Schedule):
    code = "tds_tcs"
    title = "TDS / TCS"
    depends_on = ("tds_salary",)
    gathers = True

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "TDS on income other than salary, and TCS",
            "note": "TDS on salary comes from each employer block (Form 16 or the employer details).",
            "table": {"name": "entries", "columns": [
                text("tan", "TAN of deductor / collector"), text("name", "Name"), select("section", "Section", TDS_SECTIONS),
                amount("income", "Income offered"), amount("tds", "Tax deducted / collected"),
                amount("claimed", "Claimed this year"), text("claim_ay", "A.Y. of claim (Rule 37BA)", "Blank = this assessment year"),
            ]}}]}

    def clean(self, data):
        out = super().clean(data)
        for e in out["entries"]:
            e["tan"] = e["tan"].upper()
            if e["tan"] and not is_valid_tan(e["tan"]) and e["section"] != "206C":
                raise ValidationError(f"TAN '{e['tan']}' is not 4 letters, 5 digits, 1 letter.")
            if e["claimed"] == 0 and e["tds"] > 0:
                e["claimed"] = e["tds"]
        return out

    def compute(self, d, ctx):
        e = ctx.engine
        lines, entries, total = [], [], ZERO
        for r in e.rows_by_node.get("tds_salary", []):
            amt = r.value or ZERO
            meta = e.block_meta(r.parent_row_id)
            entries.append({"tan": meta.get("tan", ""), "name": meta.get("name", ""), "section": "192", "tds": str(amt)})
            lines.append(line(f"Salary: {meta.get('name') or 'Employer'} {meta.get('tan', '')}".strip(), amt))
            total += amt
        for x in d["entries"]:
            if x["claim_ay"] and x["claim_ay"] != ctx.ay:
                lines.append(line(f"{x['section']}: {x['name']} {x['tan']}".strip(), ZERO, note=f"credit of {x['claimed']:,.0f} belongs to A.Y. {x['claim_ay']}"))
                continue
            entries.append({"tan": x["tan"], "name": x["name"], "section": x["section"], "tds": str(x["claimed"])})
            lines.append(line(f"{x['section']}: {x['name']} {x['tan']}".strip(), x["claimed"]))
            total += x["claimed"]
        lines.append(line("Total TDS / TCS", total, "total"))
        return {"total": total, "entries": entries, "lines": lines, "own_entries": bool(d["entries"]),
                "gathered_from": sorted({r.source for r in e.rows_by_node.get("tds_salary", []) if r.value})}


class _Challans(Schedule):
    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Challans (ITNS 280)", "table": {"name": "challans", "columns": [
            date("date", "Date of payment"), text("bsr", "BSR code"), text("serial", "Challan serial no."), amount("amount", "Amount"),
        ]}}]}

    def compute(self, d, ctx):
        total = sum((c["amount"] for c in d["challans"]), ZERO)
        payments = [{"date": c["date"].isoformat(), "amount": str(c["amount"])} for c in d["challans"] if c["date"]]
        lines = [line(f"{c['date'] or 'no date'} BSR {c['bsr']} #{c['serial']}", c["amount"]) for c in d["challans"]]
        incomplete = []
        for n, c in enumerate(d["challans"]):
            lacks = [(name, words) for name, words in (("bsr", "no BSR code"), ("serial", "no challan serial number")) if not c[name]]
            if c["amount"] and lacks:
                incomplete.append({"row": n, "amount": c["amount"], "date": f"{c['date']:%d-%m-%Y}", "field": lacks[0][0], "missing": " and ".join(w for _, w in lacks)})
        return {"total": total, "payments": payments, "incomplete": incomplete, "lines": lines + [line("Total", total, "total")]}

    def clean(self, data):
        out = super().clean(data)
        for c in out["challans"]:
            if c["amount"] > 0 and not c["date"]:
                raise ValidationError("Each challan needs its date of payment (interest depends on it).")
        return out


@register
class AdvanceTax(Schedule):
    """Instalments as picked rows. Interest u/s 234C goes by the date of payment, not by the instalment chosen."""
    code = "advance_tax"
    title = "Advance tax paid"
    KINDS = ("jun", "sep", "dec", "mar")

    def schema(self, ctx=None):
        entry = kind(text("bsr", "BSR code"), text("serial", "Challan serial no."), date("date", "Date of payment"), amount("amount", "Amount"))
        return {"title": self.title, "sections": [{"title": "Instalments paid (Challan ITNS 280)", "note": "Interest u/s 234C depends on the date of payment.",
                                                   "picker": pick("items", "advance_tax.items", {k: entry for k in self.KINDS})}]}

    def upgrade(self, data):
        if "challans" not in data:
            return data
        def instalment(day):
            m = int(str(day)[5:7]) if day else 3
            return "jun" if 4 <= m <= 6 else "sep" if 7 <= m <= 9 else "dec" if 10 <= m <= 12 else "mar"
        return {"items": [{**c, "kind": instalment(c.get("date"))} for c in data["challans"] or []]}

    def clean(self, data):
        out = super().clean(data)
        if any(i["amount"] > 0 and not i["date"] for i in out["items"]):
            raise ValidationError("Each challan needs its date of payment (interest depends on it).")
        return out

    def compute(self, d, ctx):
        total = sum((i["amount"] for i in d["items"]), ZERO)
        return {"total": total, "items": {"items": [{"amount": i["amount"]} for i in d["items"]]},
                "payments": [{"date": i["date"].isoformat(), "amount": str(i["amount"])} for i in d["items"] if i["date"]],
                "lines": [line(f"{label('advance_tax.items', i['kind'])}: {i['date'] or 'no date'} BSR {i['bsr']} #{i['serial']}", i["amount"]) for i in d["items"]]
                + [line("Total", total, "total")]}


@register
class SelfAssessmentTax(_Challans):
    code = "sa_tax"
    title = "Self-assessment tax paid"


@register
class ExemptIncome(Schedule):
    code = "exempt_income"
    title = "Incomes fully exempt (Schedule EI)"
    NATURES = [["ppf", "PPF interest"], ["agri", "Agricultural income (up to Rs {p:agri_integration_min})"], ["dividend_exempt", "Exempt dividend"],
               ["gift_relative", "Gift from relatives"], ["life_insurance", "Life insurance maturity u/s 10(10D)"],
               ["other", "Other exempt income"]]

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Exempt incomes (reported, not taxed)", "table": {"name": "items", "columns": [
            select("nature", "Nature", self.NATURES), text("description", "Details"), amount("amount", "Amount"),
        ]}}]}

    def compute(self, d, ctx):
        total = sum((i["amount"] for i in d["items"]), ZERO)
        return {"total": total, "lines": [line(i["description"] or dict(map(tuple, self.NATURES))[i["nature"]], i["amount"]) for i in d["items"]]
                + [line("Total exempt income", total, "total")]}
