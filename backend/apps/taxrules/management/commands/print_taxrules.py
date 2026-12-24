"""manage.py print_taxrules [--ay 2026-27] [--section 10(14)]

Prints the seeded rules as a checklist. A Chartered Accountant reads it and ticks each line before the software
is used on live returns. Write it to a file with:  manage.py print_taxrules > rules-2026-27.txt
"""
from django.core.management.base import BaseCommand

from apps.computation.engine import indian
from apps.core import statuses
from apps.taxrules.models import ALL, REGIMES, HeadRule, SectionRef, TaxYear, TaxYearParam


def _amt(v):
    """12,34,567 or 12.5; figures of a rule may also be text or absent."""
    if v is None:
        return ""
    whole = v == v.to_integral_value()
    return indian(v) if whole else f"{v.normalize():f}"


class Command(BaseCommand):
    help = "Print the tax rules for an AY as a checklist for CA review."

    def add_arguments(self, parser):
        parser.add_argument("--ay", default="2026-27")
        parser.add_argument("--section", default="", help="Only head rules whose section starts with this")

    def handle(self, *args, **opts):
        ay, w = opts["ay"], self.stdout.write
        w(f"CA MITRA - TAX RULES FOR AY {ay}   (tick each line: [ ] -> [x])")
        w("=" * 110)
        if not opts["section"]:
            w("\n1. RATES (tax on income above 'from' up to 'to'; one line = a flat rate)")
            regime_names = {**dict(REGIMES), ALL: "every regime"}
            who = {**statuses.LABELS, ALL: "Every status"}
            order = [ALL, *statuses.ALL_STATUSES]
            slabs = list(TaxYear.objects.filter(ay=ay))
            for status, regime, band in sorted({(s.status, s.regime, s.age_band) for s in slabs},
                                               key=lambda k: (order.index(k[0]), list(regime_names).index(k[1]), k[2])):
                w(f"\n   {who[status]}, {regime_names[regime]}, {band.replace('_', ' ')}:")
                for s in slabs:
                    if (s.status, s.regime, s.age_band) == (status, regime, band):
                        lo = _amt(s.slab_from + 1 if s.slab_from else s.slab_from)
                        hi = _amt(s.slab_to) if s.slab_to is not None else "and above"
                        w(f"   [ ] {lo:>12} - {hi:<12} {('nil' if s.rate == 0 else _amt(s.rate) + '%'):>6}")
            w("\n2. PARAMETERS (rates, limits, dates)")
            params = list(TaxYearParam.objects.filter(ay=ay).order_by("key"))
            for status in order:
                mine = [p for p in params if p.status == status]
                if mine:
                    w(f"\n   {who[status]}:")
                last = None
                for p in sorted(mine, key=lambda p: (p.key, list(regime_names).index(p.regime))):
                    shown = _amt(p.value) if p.value is not None else p.value_text
                    w(f"   [ ] {p.key:<40} {regime_names[p.regime]:<28} {shown:>16}   {p.law_reference}")
                    if p.key != last:
                        w(f"         {p.description}")
                    last = p.key
        w("\n3. SECTIONS: ALLOWED OR NOT, AND CAP (a line for one status replaces the line for every status)")
        rules = HeadRule.objects.filter(ay=ay, section__startswith=opts["section"]).order_by("section")
        rank = {code: i for i, code in enumerate([ALL, *statuses.ALL_STATUSES])}
        names = {**dict(REGIMES), ALL: "every regime"}
        last = None
        for h in sorted(rules, key=lambda h: (h.section, rank[h.status], list(names).index(h.regime))):
            if h.section != last:
                w(f"\n   {h.section}: {h.description}")
                last = h.section
            who_ = statuses.LABELS.get(h.status, "Every status")
            w(f"   [ ] {who_:<24} {names[h.regime]:<28} {'yes' if h.allowed else 'NO':<5} {h.cap_formula or '-'}")
        if not opts["section"]:
            w("\n4. PRINTED SECTION LABELS")
            for r in SectionRef.objects.filter(ay=ay):
                w(f"   [ ] {r.logical_key:<32} u/s {r.display_label}")
        w("\nChecked by: ____________________   Membership no.: __________   Date: __________")
