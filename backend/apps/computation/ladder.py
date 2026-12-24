"""
Tax on a given income by the rates of one year: slabs, rebate, tax on special incomes, surcharge. The algorithms are here;
every rate and limit comes from the rule tables. The engine works out the return with it, and relief u/s 89 the tax of an
earlier year (apps/salary/relief89.py).
"""
from __future__ import annotations

from decimal import Decimal

from apps.taxrules.services import RuleSet

ZERO, HUNDRED = Decimal(0), Decimal(100)
RESIDENT = ("resident", "rnor")


class TaxLadder:
    def __init__(self, rules: RuleSet, regime: str, age_band: str, client):
        self.rules, self.regime, self.age_band, self.client = rules, regime, age_band, client

    def tax_with_charges(self, income) -> Decimal:
        """Tax on an income at normal rates, after the rebate u/s 87A, with surcharge and cess."""
        income = Decimal(income)
        normal = self.tax_on_normal(income)
        tax = normal - self.rebate87a(income, normal) + self.surcharge_amount(income, ZERO)
        return tax * (HUNDRED + self.rules.param(self.regime, "cess_rate")) / HUNDRED

    def basic_exemption(self) -> Decimal:
        return self.rules.basic_exemption(self.regime, self.age_band)

    def tax_on_normal(self, income, agri=ZERO) -> Decimal:
        """Slab tax with partial integration of agricultural income (Finance Act, Part I, para on agri income):
        if agricultural income > Rs 5,000 and other income > the basic exemption, tax = tax(income + agri) -
        tax(agri + basic exemption)."""
        income, agri = Decimal(income), Decimal(agri or 0)
        if income <= 0:
            return ZERO
        be = self.basic_exemption()
        if agri > self.rules.param(self.regime, "agri_integration_min") and income > be:
            st = lambda x: self.rules.slab_tax(self.regime, self.age_band, x)
            return max(ZERO, st(income + agri) - st(agri + be))
        return self.rules.slab_tax(self.regime, self.age_band, income)

    def ltcg112a_tax(self, ltcg, normal_income) -> Decimal:
        """Tax at the 112A rate on the gain above the exemption. The unused basic exemption of a resident individual or
        HUF is set against the gain first (proviso to s.112A(2)); an association, body or trust has a basic exemption, but
        the proviso does not name it."""
        ltcg, normal_income = Decimal(ltcg), Decimal(normal_income)
        if ltcg <= 0:
            return ZERO
        shortfall = ZERO
        if self.client.residential_status in RESIDENT and self.rules.has_param(self.regime, "gains_use_basic_exemption"):
            shortfall = max(ZERO, self.basic_exemption() - max(normal_income, ZERO))
        taxable = max(ZERO, ltcg - self.rules.param(self.regime, "ltcg_112a_exemption") - shortfall)
        return taxable * self.rules.param(self.regime, "ltcg_112a_rate") / HUNDRED

    def royalty_tax(self, gross) -> Decimal:
        """s.115A: royalty and fees for technical services of a foreign company, on the gross amount."""
        gross = Decimal(gross)
        return gross * self.rules.param(self.regime, "royalty_fts_115a_rate") / HUNDRED if gross > 0 else ZERO

    def rebate87a(self, total_income, tax_normal) -> Decimal:
        """s.87A for resident individuals, against tax at normal rates only (not against 112A tax: s.112A(6)).
        New regime: marginal relief just above the limit -- tax limited to the income above it. Any other status has no
        rebate parameters in the rule table, and so no rebate."""
        total_income, tax_normal = Decimal(total_income), Decimal(tax_normal)
        if self.client.residential_status not in RESIDENT or tax_normal <= 0 or not self.rules.has_param(self.regime, "rebate_87a_max"):
            return ZERO
        limit = self.rules.param(self.regime, "rebate_87a_income_limit")
        if total_income <= limit:
            return min(tax_normal, self.rules.param(self.regime, "rebate_87a_max"))
        if self.rules.param(self.regime, "rebate_87a_marginal_relief") == 1:
            excess = total_income - limit
            if tax_normal > excess:
                return tax_normal - excess
        return ZERO

    def _surcharge_band(self, income: Decimal) -> tuple[Decimal, Decimal]:
        rate, threshold = ZERO, ZERO
        for i in range(1, 10):
            key = f"surcharge_threshold_{i}"
            if not self.rules.has_param(self.regime, key):
                break
            t = self.rules.param(self.regime, key)
            if income > t:
                rate, threshold = self.rules.param(self.regime, f"surcharge_rate_{i}"), t
        return rate, threshold

    def _tax_and_surcharge(self, total_income: Decimal, ltcg: Decimal, royalty: Decimal, agri: Decimal,
                           rate: Decimal) -> tuple[Decimal, Decimal]:
        normal_income = max(ZERO, total_income - ltcg - royalty)
        tax_n = self.tax_on_normal(normal_income, agri)
        tax_n -= self.rebate87a(total_income, tax_n)
        tax_n += self.royalty_tax(royalty) if royalty else ZERO
        tax_s = self.ltcg112a_tax(ltcg, normal_income)
        capped = self.rules.has_param(self.regime, "surcharge_cap_special")  # not for a firm, a society or a company
        special_rate = min(rate, self.rules.param(self.regime, "surcharge_cap_special")) if capped else rate
        return tax_n + tax_s, tax_n * rate / HUNDRED + tax_s * special_rate / HUNDRED

    def surcharge_amount(self, total_income, ltcg, agri=ZERO, royalty=ZERO) -> Decimal:
        """Surcharge by total-income band (with a ceiling on 112A tax where the table has one), with marginal relief:
        tax + surcharge may not exceed tax + surcharge at the band threshold by more than the income above it."""
        total_income, ltcg, agri, royalty = Decimal(total_income), Decimal(ltcg), Decimal(agri or 0), Decimal(royalty or 0)
        if self.rules.has_param(self.regime, "surcharge_flat_rate"):  # the maximum marginal rate: no bands, so no relief at their edges
            return self._tax_and_surcharge(total_income, ltcg, royalty, agri, self.rules.param(self.regime, "surcharge_flat_rate"))[1]
        rate, threshold = self._surcharge_band(total_income)
        if rate == 0:
            return ZERO
        tax, sur = self._tax_and_surcharge(total_income, ltcg, royalty, agri, rate)
        lower_rate, _ = self._surcharge_band(threshold)
        ltcg_t = min(ltcg, threshold)
        tax_t, sur_t = self._tax_and_surcharge(threshold, ltcg_t, min(royalty, threshold - ltcg_t), agri, lower_rate)
        ceiling = tax_t + sur_t + (total_income - threshold)
        if tax + sur > ceiling:
            sur = max(ZERO, ceiling - tax)
        return sur
