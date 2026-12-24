"""
Interest u/s 234C, instalment by instalment. The figure on the sheet and the schedule behind it are one calculation.

THE COLUMNS
  One for each instalment date (15 June, 15 September, 15 December, 15 March) and Final, the return itself. Every column
  is the return as if it had ended on that day: the tax due for an instalment is the tax on the income that had arisen.

INCOME THAT AROSE LATER
  The proviso to s.234C(1) excuses a shortfall caused by capital gains, dividends, winnings and first-time business
  income that could not be foreseen, and by nothing else. A schedule that knows when such income arose reports it as
  outputs["dated"] = [{"kind": "dividend" | "ltcg", "date": iso, "amount": str}]; it is then left out of the
  instalments due before that date. Income without a date is taken to have arisen before the first instalment, which
  gives the highest interest: the schedule says so.
  A column that loses income is the sheet's own figure less the difference the income makes, so a column that loses
  none is exactly the sheet, whatever was typed over there.

TWO PERCENTAGES
  Due (15 / 45 / 75 / 100) is what the shortfall is measured from. Minimum (12 / 36 / 75 / 100) is what must have been
  paid for no interest to arise at all. Both come from the rate table of the year.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from apps.taxrules.services import round_119a, round_288a

ZERO = Decimal(0)
HUNDRED = Decimal(100)
PAISE = Decimal("0.01")
QUARTERS = ("jun", "sep", "dec", "mar")
SHEET_ROWS = {  # part of the tax -> the rows of the sheet it is
    "normal": ("tax_normal",), "special": ("tax_112a", "tax_115a"), "rebate": ("rebate_87a",), "surcharge": ("surcharge",),
    "cess": ("cess",), "min_excess": ("min_tax_excess",), "min_credit": ("min_tax_credit",), "relief": ("relief_total",),
}

READS = {"total_income_exact", "total_income", "ltcg_112a", "os_115a", "agri_income", "biz_44ad", "biz_44ada", "min_tax_base", "min_tax_claimed",
         "amt_other_claimed", "tds_tcs", "advance_tax", *(k for keys in SHEET_ROWS.values() for k in keys)}


def _money(v) -> Decimal:
    return Decimal(v).quantize(PAISE, rounding=ROUND_HALF_UP)


@dataclass
class Column:
    key: str
    date: dt.date | None
    total_income: Decimal
    parts: dict
    tds: Decimal
    due_pct: Decimal
    min_pct: Decimal
    paid: Decimal = ZERO
    months: Decimal = ZERO
    excused: bool = False  # the minimum was paid, so the shortfall bears no interest
    interest: Decimal | None = None  # None: this column bears none (Final)

    @property
    def income_tax(self) -> Decimal:
        return self.parts["normal"] + self.parts["special"] - self.parts["rebate"]

    @property
    def net_tax(self) -> Decimal:
        p = self.parts
        return self.income_tax + p["surcharge"] + p["cess"] + p["min_excess"] - p["min_credit"] - p["relief"]

    @property
    def balance(self) -> Decimal:
        return self.net_tax - self.tds

    @property
    def payable(self) -> Decimal:
        return max(self.balance, ZERO) * self.due_pct / HUNDRED

    @property
    def shortfall(self) -> Decimal:
        return max(self.payable - self.paid, ZERO)


@dataclass
class Instalments:
    columns: list[Column]
    total: Decimal
    none_due: str = ""  # why no advance tax was payable at all
    presumptive: bool = False
    later: bool = False  # some income was left out of an instalment
    rate: Decimal = field(default=ZERO)


def _tax_parts(e, total_income: Decimal, ltcg: Decimal) -> dict:
    """The parts of the tax on an income, by the engine's own functions."""
    t = lambda k: e.totals.get(k, ZERO)
    royalty, agri = t("os_115a"), t("agri_income")
    normal_income = max(total_income - ltcg - royalty, ZERO)
    normal = e.tax_on_normal(normal_income, agri)
    special = e.ltcg112a_tax(ltcg, normal_income) + e.royalty_tax(royalty)
    rebate = e.rebate87a(total_income, normal)
    surcharge = e.surcharge_amount(total_income, ltcg, agri, royalty)
    cess = (normal + special - rebate + surcharge) * e.rules.param(e.regime, "cess_rate") / HUNDRED
    gross = normal + special - rebate + surcharge + cess
    minimum = ZERO
    if "min_tax_excess" not in e.hidden:
        base = t("min_tax_base")
        if e.rules.param_text(e.regime, "min_tax_base") == "ATI":
            base -= t("total_income") - total_income
        if e.min_tax_arises(base, t("min_tax_claimed") + t("amt_other_claimed")):
            tax = max(base, ZERO) * e.rules.param(e.regime, "min_tax_rate") / HUNDRED
            minimum = tax + e.min_tax_charges(base, tax)
    parts = {"normal": normal, "special": special, "rebate": rebate, "surcharge": surcharge, "cess": cess,
             "min_excess": max(minimum - gross, ZERO), "min_credit": min(t("min_tax_credit"), max(gross - minimum, ZERO)),
             "relief": min(t("relief_total"), gross)}
    return {k: _money(v) for k, v in parts.items()}


def _dated(e) -> list[tuple[str, dt.date, Decimal]]:
    return [(x["kind"], dt.date.fromisoformat(x["date"]), Decimal(x["amount"]))
            for out in e.outputs.values() for x in out.get("dated", [])]


def instalments(e, advance_paid) -> Instalments:
    t = lambda k: e.totals.get(k, ZERO)
    p = lambda k: e.rules.param(e.regime, k)
    sheet = {part: sum((t(k) for k in keys), ZERO) for part, keys in SHEET_ROWS.items()}
    final = Column("final", None, t("total_income"), sheet, t("tds_tcs"), HUNDRED, HUNDRED, Decimal(advance_paid))
    out = Instalments([], ZERO, rate=p("interest_234_rate"))
    if e._advance_tax_exempt():
        out.none_due = "a resident senior citizen without business income pays no advance tax (s.207(2))"
    elif final.balance < p("advance_tax_threshold"):
        out.none_due = f"the tax after TDS / TCS is below Rs {p('advance_tax_threshold'):,.0f} (s.208)"
    out.presumptive = bool(t("biz_44ad") or t("biz_44ada"))
    only = e.rules.param_text(e.regime, "adv_tax_presumptive_instalments").split(",") if out.presumptive else QUARTERS

    dated, payments = _dated(e), e.advance_tax_payments()
    full = None
    for q in QUARTERS:
        day = e.instalment_date(q)
        after = [(kind, amount) for kind, on, amount in dated if on > day]
        income, parts = final.total_income, sheet
        if after:
            dividends = sum((a for kind, a in after if kind == "dividend"), ZERO)
            gains = t("ltcg_112a")
            # the gains up to that day; a loss made later does not raise what was due earlier
            by_then = min(max(gains - sum((a for kind, a in after if kind == "ltcg"), ZERO), ZERO), gains)
            income = e.rounded(max(t("total_income_exact") - dividends - (gains - by_then), ZERO), round_288a)
            full = full or _tax_parts(e, final.total_income, gains)
            part = _tax_parts(e, income, by_then)
            parts = {k: max(sheet[k] - (full[k] - part[k]), ZERO) for k in sheet}
            out.later = True
        due, least = (p(f"adv_tax_due_{q}"), p(f"adv_tax_safe_{q}")) if q in only else (ZERO, ZERO)
        c = Column(q, day, income, parts, final.tds, due, least, sum((a for on, a in payments if on <= day), ZERO), p(f"adv_tax_months_{q}"))
        c.excused = c.paid >= max(c.balance, ZERO) * least / HUNDRED
        c.interest = ZERO if out.none_due or c.excused else _money(round_119a(c.shortfall) * out.rate / HUNDRED * c.months)
        out.total += c.interest
        out.columns.append(c)
    out.columns.append(final)
    return out


def statement(e) -> dict:
    """The schedule as the browser draws it: columns, rows of figures, and the lines printed under it."""
    from .engine import indian
    s: Instalments = e.instalments
    cols = s.columns
    names = [f"{c.date.day}-{c.date:%b}" if c.date else "Final" for c in cols]
    fmt = lambda v: None if v is None else format(_money(v), "f")

    def row(label, pick, style="normal", kind="money"):
        return {"label": label, "style": style, "kind": kind,
                "values": [indian(pick(c)) if kind == "percent" else fmt(pick(c)) for c in cols]}

    part = lambda k: lambda c: c.parts[k]
    used = lambda k: any(c.parts[k] for c in cols)
    rows = [row("Total income", lambda c: c.total_income), row("Tax at normal rates", part("normal")), row("Tax at special rates", part("special"))]
    if used("rebate"):
        rows.append(row("Less: Rebate u/s 87A", part("rebate")))
    rows += [row("Total income tax", lambda c: c.income_tax, "computed"), row("Surcharge", part("surcharge")), row("Cess", part("cess"))]
    if used("min_excess"):
        rows.append(row("Excess of the minimum tax", part("min_excess")))
    if used("min_credit"):
        rows.append(row("Less: Credit of minimum tax used", part("min_credit")))
    if used("relief"):
        rows.append(row("Less: Relief u/s 89 to 91", part("relief")))
    rows += [
        row("Net tax", lambda c: c.net_tax, "computed"), row("TDS / TCS", lambda c: c.tds), row("Balance tax", lambda c: c.balance, "computed"),
        row("Advance tax %", lambda c: c.due_pct, kind="percent"), row("Minimum advance tax %", lambda c: c.min_pct, kind="percent"),
        row("Advance tax payable", lambda c: c.payable), row("Advance tax paid", lambda c: c.paid), row("Shortfall", lambda c: c.shortfall),
        row("Interest", lambda c: c.interest),
        {"label": "Total interest", "style": "total", "kind": "money", "values": [None] * (len(cols) - 1) + [fmt(s.total)]},
    ]

    notes = ["Income with no date recorded is taken to have arisen before the first instalment, which gives the highest interest."]
    if s.none_due:
        notes.insert(0, f"No interest: {s.none_due}.")
    if s.presumptive:
        notes.append("Income is declared u/s 44AD or 44ADA: the whole advance tax was due in one instalment, by 15 March (s.211(1)(b)).")
    if s.later:
        notes.append("Dividends and capital gains received after an instalment date are left out of that instalment. The tax on them was due "
                     "with the remaining instalments, or by 31 March (proviso to s.234C(1)).")
    for c, name in zip(cols, names):
        if c.date and not s.none_due and c.excused and c.shortfall:
            notes.append(f"{name}: at least {indian(c.min_pct)}% was paid, so the shortfall bears no interest (proviso to s.234C(1)(a)).")
    if not s.none_due:
        months = "; ".join(f"{name}: {c.months:.0f}" for c, name in zip(cols, names) if c.date)
        notes.append(f"Interest is {indian(s.rate)}% a month on the shortfall, taken down to a multiple of Rs 100 (Rule 119A). Months: {months}. "
                     "What is still short at the end of the year is charged u/s 234B.")
    if e.setting_note("interest_234c"):
        notes.insert(0, f"The sheet leaves this interest out: {e.settings['interest_234c'].said}.")
    typed = e.typed_over.get(("interest_234c", None))
    if typed is not None:
        notes.insert(0, f"The sheet does not use this total: Rs {indian(typed.value)} was typed over it.")
    return {"title": "Interest u/s 234C: advance tax instalments", "columns": names, "rows": rows, "notes": notes}
