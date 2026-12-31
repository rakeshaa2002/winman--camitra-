"""manage.py seed_taxrules [--ay 2026-27]  -- load the rule tables for an AY. Safe to re-run: updates in place.

Rows inserted by hand for another status, regime or year are left alone. A row for one status that only repeats what the
row for every status already says is removed, so that the table has one place to correct."""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.taxrules import seed_data
from apps.core.statuses import INDIVIDUAL
from apps.taxrules.models import HeadRule, SectionRef, TaxYear, TaxYearParam
from apps.taxrules.services import RuleSet, validate_head_rule_formulas


def write_rates(ay: str, slabs: list, params: list) -> set:
    """Slabs and figures into the tables; returns the ids of the figures."""
    keep, keep_params = set(), set()
    for status, regime, band, lo, hi, rate in slabs:
        obj, _ = TaxYear.objects.update_or_create(
            ay=ay, status=status, regime=regime, age_band=band, slab_from=Decimal(lo),
            defaults={"slab_to": None if hi is None else Decimal(hi), "rate": Decimal(rate)},
        )
        keep.add(obj.pk)
    for status, regime in {(s, r) for s, r, *_ in slabs}:  # a slab the Finance Act removed
        TaxYear.objects.filter(ay=ay, status=status, regime=regime).exclude(pk__in=keep).delete()
    for status, regime, key, v, desc, ref in params:
        numeric = not isinstance(v, str)
        obj, _ = TaxYearParam.objects.update_or_create(
            ay=ay, status=status, regime=regime, key=key,
            defaults={"value": Decimal(v) if numeric else None, "value_text": "" if numeric else v,
                      "description": desc, "law_reference": ref},
        )
        keep_params.add(obj.pk)
    return keep_params


@transaction.atomic
def seed_earlier() -> list[str]:
    """The rates of the years before, for relief u/s 89."""
    for ay in seed_data.EARLIER_YEARS:
        write_rates(ay, *seed_data.earlier_rows(ay))
    return list(seed_data.EARLIER_YEARS)


def seed(ay: str = seed_data.AY) -> dict:
    if ay != seed_data.AY and ay not in seed_data.TDS_SALARY_YEARS:
        raise CommandError(f"Seed data exists only for AY {seed_data.AY}")
    counts = {"slabs": 0, "params": 0, "head_rules": 0, "section_refs": 0}
    slabs, params, heads = seed_data.rule_rows() if ay == seed_data.AY else seed_data.salary_rows(ay)
    with transaction.atomic():
        kept = write_rates(ay, slabs, params)
        counts.update(slabs=len(slabs), params=len(params))
        keep_heads = set()
        for status, regime, section, ok, cap, desc in heads:
            obj, _ = HeadRule.objects.update_or_create(
                ay=ay, status=status, regime=regime, section=section,
                defaults={"allowed": ok, "cap_formula": cap or "", "description": desc},
            )
            keep_heads.add(obj.pk)
            counts["head_rules"] += 1
        remove_repeats(ay, kept, keep_heads)
        for key, label in seed_data.SECTION_REFS.items():
            SectionRef.objects.update_or_create(ay=ay, logical_key=key, defaults={"display_label": label, "words": seed_data.SECTION_WORDS.get(key, "")})
            counts["section_refs"] += 1
        problems = validate_head_rule_formulas(ay)
        if problems:
            raise CommandError("Bad cap formulas:\n" + "\n".join(problems))
    return counts


# Rules whose wording changed when the tables got a status, as they read before: (section, regime) -> (allowed, cap)
BEFORE_STATUS = {
    ("16(ii)", "old"): (True, "min(entered, param('ent_allowance_cap'), basic_da_block * 0.2) if basic_da_block > 0 else min(entered, param('ent_allowance_cap'))"),
    ("80GG", "old"): (True, "max(0, min(5000 * months, adjusted_ti * 0.25, rent - adjusted_ti * 0.10))"),
    ("80GGB", "old"): (False, ""),
}


def remove_repeats(ay: str, keep_params: set, keep_heads: set):
    """Rows seeded before the tables had a status are now rows of INDIVIDUAL. Drop each one that says what the seeded
    row already says for that regime; one that differs was changed by hand and stays."""
    mine = {"ay": ay, "status": INDIVIDUAL}
    old_params = list(TaxYearParam.objects.filter(**mine).exclude(pk__in=keep_params))
    old_heads = list(HeadRule.objects.filter(**mine).exclude(pk__in=keep_heads))
    if not (old_params or old_heads):
        return
    rules = RuleSet(ay, INDIVIDUAL)
    for p in old_params:
        rules._params.pop((p.status, p.regime, p.key))
    for h in old_heads:
        rules._heads.pop((h.status, h.regime, h.section))
    for p in old_params:
        now = rules._find(rules._params, p.regime, p.key)
        if now is not None and (now.value, now.value_text) == (p.value, p.value_text):
            p.delete()
    for h in old_heads:
        now = rules._find(rules._heads, h.regime, h.section)
        said = (h.allowed, h.cap_formula)
        if now is not None and said in ((now.allowed, now.cap_formula), BEFORE_STATUS.get((h.section, h.regime))):
            h.delete()


class Command(BaseCommand):
    help = "Seed the tax rule tables (slabs, params, head rules, section labels) for an assessment year."

    def add_arguments(self, parser):
        parser.add_argument("--ay", default=seed_data.AY)

    def handle(self, *args, **opts):
        counts = seed(opts["ay"])
        self.stdout.write(self.style.SUCCESS(f"AY {opts['ay']} seeded: {counts}"))
        for ay in seed_data.TDS_SALARY_YEARS:
            seed(ay)
            self.stdout.write(f"AY {ay}: the salary of TDS returns only")
        years = seed_earlier()
        self.stdout.write(f"Rates for relief u/s 89: AY {years[0]} to {years[-1]}")
