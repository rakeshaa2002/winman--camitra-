"""
manage.py seed_accounting: the pages, lists, menus, reports, rights and ledgers of the accounting part, from official/spec.json
(the demo clients are left in the file, demo.py reads them there) and official/more.json (what the product adds).
Safe to run again. With --demo FIRM both demo clients are loaded into that firm.
"""
import json
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounting.models import AcSpec
from apps.core.models import Firm

HERE = Path(__file__).resolve().parents[2] / "official"
BY_KEY = ("lists", "pages", "series")


def wanted() -> dict:
    data = json.loads((HERE / "spec.json").read_text(encoding="utf-8"))
    data.pop("demo")
    data.update(json.loads((HERE / "more.json").read_text(encoding="utf-8")))
    for group, rows in data.pop("reportsMore").items():  # reports of ours, in the groups of the brief
        next(g[1] for g in data["reports"] if g[0] == group).extend(rows)
    out = {}
    for section, value in data.items():
        for n, (k, v) in enumerate(value.items() if section in BY_KEY else [("*", value)]):
            out[(section, k)] = (n, v)
    return out


class Command(BaseCommand):
    help = "Fills the description of the accounting part (and with --demo loads the demo clients into a firm)."

    def add_arguments(self, parser):
        parser.add_argument("--demo", type=int, metavar="FIRM")

    @transaction.atomic
    def handle(self, *args, **opts):
        have, want = {(r.section, r.key): r for r in AcSpec.objects.all()}, wanted()
        for k, (n, v) in want.items():
            r = have.pop(k, None) or AcSpec(section=k[0], key=k[1])
            if r._state.adding or r.data != v or r.position != n:
                r.data, r.position = v, n
                r.save()
        AcSpec.objects.filter(pk__in=[r.pk for r in have.values()]).delete()
        self.stdout.write(f"Accounting: {len(want)} parts ready.")
        if opts["demo"]:
            from apps.accounting import demo
            for book in demo.load_all(Firm.objects.get(pk=opts["demo"])):
                self.stdout.write(f"Demo client ready: {book.client.name}.")
