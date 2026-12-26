"""
Reading the law tables. Pure functions over a RuleSet loaded once per computation.

Rounding (the only places anything rounds):
  round_288a  total income to the nearest Rs 10 (paise dropped first, then last digit 5 or more goes up)
  round_288b  tax payable / refund to the nearest Rs 10, same method
  round_119a  amounts on which interest u/s 234A/B/C is charged: down to a multiple of Rs 100 (Rule 119A)
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import Callable, Mapping

from apps.core import statuses
from apps.core.reading import law

from .evaluator import Formula, FormulaError
from .models import ALL, REGIMES, HeadRule, SectionRef, TaxYear, TaxYearParam

ZERO = Decimal(0)
HUNDRED = Decimal(100)


class MissingRule(LookupError):
    """A rule the computation needs is not in the tables for this AY. Never guessed: the CA must seed it."""


def _round_nearest_ten(amount: Decimal) -> Decimal:
    sign = -1 if amount < 0 else 1
    rupees = abs(Decimal(amount)).quantize(Decimal(1), rounding=ROUND_DOWN)  # paise ignored
    last = rupees % 10
    base = rupees - last
    return sign * (base + 10 if last >= 5 else base)


def round_288a(total_income: Decimal) -> Decimal:
    """Section 288A: total income rounded off to the nearest multiple of ten rupees."""
    return _round_nearest_ten(Decimal(total_income))


def round_288b(amount: Decimal) -> Decimal:
    """Section 288B: amount payable / refund due rounded off to the nearest multiple of ten rupees."""
    return _round_nearest_ten(Decimal(amount))


def round_119a(amount: Decimal) -> Decimal:
    """Rule 119A(b): amount on which interest is calculated, fractions of Rs 100 ignored."""
    amount = Decimal(amount)
    if amount <= 0:
        return ZERO
    return (amount / HUNDRED).quantize(Decimal(1), rounding=ROUND_DOWN) * HUNDRED


@dataclass(frozen=True)
class Slab:
    slab_from: Decimal
    slab_to: Decimal | None
    rate: Decimal  # percent

    @property
    def label(self) -> str:
        lo = self.slab_from + 1 if self.slab_from > 0 else ZERO
        hi = f"{self.slab_to:,.0f}" if self.slab_to is not None else "and above"
        return f"{lo:,.0f} - {hi}"


def rule_set(ay: str, status: str = statuses.INDIVIDUAL) -> RuleSet:
    """The rules of a year and status, read once in a request."""
    return law(("rules", ay, status), lambda: RuleSet(ay, status))


class RuleSet:
    """The rules of one AY as they apply to one assessee status, in memory. Methods take the regime; the row for the
    status is found here, so nothing above this class knows how statuses differ."""

    def __init__(self, ay: str, status: str = statuses.INDIVIDUAL):
        self.ay = ay
        self.status = status
        mine = (status, ALL)
        self._slabs: dict[tuple, list[Slab]] = {}
        for row in TaxYear.objects.filter(ay=ay, status__in=mine).order_by("slab_from"):
            self._slabs.setdefault((row.status, row.regime, row.age_band), []).append(Slab(row.slab_from, row.slab_to, row.rate))
        self._params = {(p.status, p.regime, p.key): p for p in TaxYearParam.objects.filter(ay=ay, status__in=mine)}
        self._heads = {(h.status, h.regime, h.section): h for h in HeadRule.objects.filter(ay=ay, status__in=mine)}
        self._labels = {s.logical_key: s.display_label for s in SectionRef.objects.filter(ay=ay)}
        if not self._slabs:
            raise MissingRule(f"No tax rates are seeded for {statuses.LABELS.get(status, status)}, AY {ay}. Run: manage.py seed_taxrules")

    def _find(self, table: dict, regime: str, key: str):
        """The most specific row: the status before every status, then the regime before every regime."""
        for status in (self.status, ALL):
            for r in (regime, ALL):
                row = table.get((status, r, key))
                if row is not None:
                    return row
        return None

    def regimes(self) -> list[str]:
        """The regimes this status may file under, in the order of REGIMES; the first is the default."""
        named = {regime for _, regime, _ in self._slabs}
        return [code for code, _ in REGIMES if code in named]

    # ---- slabs
    def slabs(self, regime: str, age_band: str = "general") -> list[Slab]:
        rows = self._find(self._slabs, regime, age_band) or self._find(self._slabs, regime, "general")
        if not rows:
            raise MissingRule(f"No {regime} regime rates for {statuses.LABELS.get(self.status, self.status)}, AY {self.ay}")
        return rows

    def flat_rate(self, regime: str) -> Decimal | None:
        """The rate of a status that pays one rate on all its income (firm, company); None where slabs apply."""
        rows = self.slabs(regime)
        return rows[0].rate if len(rows) == 1 else None

    def slab_tax(self, regime: str, age_band: str, income: Decimal) -> Decimal:
        income = Decimal(income)
        tax = ZERO
        for s in self.slabs(regime, age_band):
            if income <= s.slab_from:
                break
            top = income if s.slab_to is None else min(income, s.slab_to)
            tax += (top - s.slab_from) * s.rate / HUNDRED
        return tax

    def basic_exemption(self, regime: str, age_band: str) -> Decimal:
        """Upper end of the nil-rate slab."""
        first = self.slabs(regime, age_band)[0]
        return first.slab_to if first.rate == 0 and first.slab_to is not None else ZERO

    # ---- params
    def has_param(self, regime: str, key: str) -> bool:
        return self._find(self._params, regime, key) is not None

    def param(self, regime: str, key: str) -> Decimal:
        p = self._find(self._params, regime, key)
        if p is None or p.value is None:
            raise MissingRule(f"Parameter '{key}' ({self.status}, {regime} regime) is not seeded for AY {self.ay}")
        return p.value

    def param_text(self, regime: str, key: str) -> str:
        p = self._find(self._params, regime, key)
        if p is None:
            raise MissingRule(f"Parameter '{key}' ({self.status}, {regime} regime) is not seeded for AY {self.ay}")
        return p.value_text

    # ---- head rules
    def head_rule(self, regime: str, section: str) -> HeadRule:
        h = self._find(self._heads, regime, section)
        if h is None:
            raise MissingRule(f"No head rule for section {section} ({self.status}, {regime} regime) in AY {self.ay}")
        return h

    def allowed(self, regime: str, section: str) -> bool:
        return self.head_rule(regime, section).allowed

    def cap_formula(self, regime: str, section: str) -> Formula | None:
        h = self.head_rule(regime, section)
        return Formula.compile(h.cap_formula) if h.cap_formula.strip() else None

    def capped(self, regime: str, section: str, amount: Decimal, variables: Mapping | Callable,
               functions: Mapping | None = None) -> Decimal:
        """Allowed amount of a claim: 0 if the section is not allowed under the regime, else the cap formula
        (which may refer to 'claimed' / 'entered' and other variables). Never more than the amount claimed."""
        amount = Decimal(amount or 0)
        h = self.head_rule(regime, section)
        if not h.allowed:
            return ZERO
        if not h.cap_formula.strip():
            return amount
        local = {"claimed": amount, "entered": amount}

        def resolve(name):
            if name in local:
                return local[name]
            if isinstance(variables, Mapping):
                return variables[name]
            return variables(name)

        cap = Formula.compile(h.cap_formula).evaluate(resolve, functions)
        return max(ZERO, min(amount, cap))

    def label(self, logical_key: str, default: str | None = None) -> str:
        if logical_key in self._labels:
            return self._labels[logical_key]
        if default is not None:
            return default
        raise MissingRule(f"No section label for '{logical_key}' in AY {self.ay}")

    def all_labels(self) -> dict[str, str]:
        return dict(self._labels)


def validate_head_rule_formulas(ay: str) -> list[str]:
    """Parse every cap formula for an AY; returns problems (used by seeding and tests)."""
    problems = []
    for h in HeadRule.objects.filter(ay=ay):
        if h.cap_formula.strip():
            try:
                Formula.compile(h.cap_formula)
            except FormulaError as exc:
                problems.append(f"{h.section} ({h.status}, {h.regime}): {exc}")
    return problems
