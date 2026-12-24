"""
The income-tax law as data, keyed by assessment year.

Rates and limits change every Finance Act, sometimes mid-year. A correction during filing season must be a database
update, not a deployment; and reopening a past year must reproduce the figures filed, so every row carries its AY.

  TaxYear       slab rows: ay, status, regime, age band, slab_from (exclusive), slab_to (inclusive, null = no upper end),
                rate %. A flat rate is one row from 0 with no upper end.
  TaxYearParam  single values: standard deduction, rebate limit, cess rate, surcharge bands, exemption limits ...
  HeadRule      is a section allowed under a regime, and its cap as a formula ("150000", "salary_basic_da * 0.14")
  SectionRef    the printed section label per AY (AY 2027-28 moves to the Income-tax Act 2025 and renumbers)

STATUS AND REGIME
  Each row is keyed by assessee status and regime. "ALL" in either column means "every one that has no row of its own".
  The most specific row wins: (status, regime), then (status, ALL), then (ALL, regime), then (ALL, ALL). The regimes a
  status may file under are the ones its slab rows name, so a new option is added by inserting rows.
"""
from django.db import models

from apps.core import statuses
from apps.core.models import BaseModel

ALL = "ALL"
REGIMES = [("new", "New regime (s.115BAC)"), ("old", "Old regime"), ("115BAA", "Company option (s.115BAA)"),
           ("normal", "Normal provisions")]
# Options that trade deductions for a lower rate. A sheet row marked "old_only" is not allowed under these.
CONCESSIONAL = ("new", "115BAA")
RULE_REGIMES = REGIMES + [(ALL, "Every regime")]
RULE_STATUSES = statuses.CHOICES + [(ALL, "Every status")]
AGE_BANDS = [("general", "Below 60"), ("senior", "Senior citizen (60-79)"), ("super_senior", "Super senior citizen (80+)")]


class TaxYear(BaseModel):
    """One slab row. Tax on a slab = (min(income, slab_to) - slab_from) x rate, for income above slab_from."""

    ay = models.CharField(max_length=7, db_index=True)
    status = models.CharField(max_length=20, choices=RULE_STATUSES, default=ALL)
    regime = models.CharField(max_length=10, choices=RULE_REGIMES)
    age_band = models.CharField(max_length=12, choices=AGE_BANDS, default="general")
    slab_from = models.DecimalField(max_digits=15, decimal_places=2)
    slab_to = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    rate = models.DecimalField(max_digits=7, decimal_places=4, help_text="Percent, e.g. 5 for 5%")

    class Meta:
        db_table = "tax_year"
        ordering = ["ay", "status", "regime", "age_band", "slab_from"]
        constraints = [models.UniqueConstraint(fields=["ay", "status", "regime", "age_band", "slab_from"], name="tax_year_slab_unique")]

    def __str__(self):
        upper = f"{self.slab_to:,.0f}" if self.slab_to is not None else "above"
        return f"{self.ay} {self.status} {self.regime} {self.age_band}: {self.slab_from:,.0f}-{upper} @ {self.rate}%"


class TaxYearParam(BaseModel):
    ay = models.CharField(max_length=7, db_index=True)
    status = models.CharField(max_length=20, choices=RULE_STATUSES, default=ALL)
    regime = models.CharField(max_length=10, choices=RULE_REGIMES)
    key = models.CharField(max_length=80)
    value = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    value_text = models.CharField(max_length=500, blank=True, default="", help_text="For non-numeric values: dates, lists")
    description = models.CharField(max_length=300, blank=True, default="")
    law_reference = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "tax_year_param"
        ordering = ["ay", "key", "status", "regime"]
        constraints = [models.UniqueConstraint(fields=["ay", "status", "regime", "key"], name="tax_year_param_unique")]

    def __str__(self):
        return f"{self.ay} {self.status} {self.regime} {self.key} = {self.value if self.value is not None else self.value_text}"


class HeadRule(BaseModel):
    ay = models.CharField(max_length=7, db_index=True)
    status = models.CharField(max_length=20, choices=RULE_STATUSES, default=ALL)
    regime = models.CharField(max_length=10, choices=RULE_REGIMES)
    section = models.CharField(max_length=60)
    allowed = models.BooleanField(default=True)
    cap_formula = models.CharField(max_length=500, blank=True, default="", help_text="Blank = no cap")
    description = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "head_rule"
        ordering = ["ay", "section", "status", "regime"]
        constraints = [models.UniqueConstraint(fields=["ay", "status", "regime", "section"], name="head_rule_unique")]

    def __str__(self):
        return f"{self.ay} {self.status} {self.regime} {self.section}: {'allowed' if self.allowed else 'NOT allowed'} cap={self.cap_formula or '-'}"


class SectionRef(BaseModel):
    ay = models.CharField(max_length=7, db_index=True)
    logical_key = models.CharField(max_length=80)
    display_label = models.CharField(max_length=60)
    words = models.TextField(blank=True, default="", help_text='What people call it, where no row says so: "mediclaim", "home loan". For "Where do I enter this?"')

    class Meta:
        db_table = "section_ref"
        ordering = ["ay", "logical_key"]
        constraints = [models.UniqueConstraint(fields=["ay", "logical_key"], name="section_ref_unique")]

    def __str__(self):
        return f"{self.ay} {self.logical_key} -> {self.display_label}"
