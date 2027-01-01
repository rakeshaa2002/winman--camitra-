"""
manage.py seed: everything a fresh database needs, safe to run again.

  1. tax rule tables for AY 2026-27 (seed_taxrules)
  2. the computation sheet schema (seed_sheet)
  3. the return forms and the questions of the ITR Info screen (seed_itr)
  4. the GST tables (seed_gst)
  5. the TDS and TCS tables (seed_tds)
  6. the pages, lists and reports of the accounting part (seed_accounting)
  7. validation rules
  8. with --demo: a demo firm, a preparer and a reviewer (password from DEMO_PASSWORD, default shown below), two demo
     clients. Demo data only: never run --demo against a production database.
"""
import datetime as dt
import os

from django.core.management import call_command
from django.core.management.base import BaseCommand

from apps.core.models import Client, Firm, User


class Command(BaseCommand):
    help = "Seed rule tables, sheet schema, validation rules (and with --demo a demo firm, users and clients)."

    def add_arguments(self, parser):
        parser.add_argument("--demo", action="store_true")

    def handle(self, *args, **opts):
        call_command("seed_taxrules")
        call_command("seed_sheet")
        call_command("seed_itr")
        call_command("seed_gst")
        call_command("seed_tds")
        call_command("seed_accounting")
        from apps.documents.validation import ensure_rules
        ensure_rules()
        self.stdout.write("Validation rules ready.")
        if not opts["demo"]:
            return
        password = os.environ.get("DEMO_PASSWORD", "camitra-demo")
        firm, _ = Firm.objects.get_or_create(name="Demo & Co, Chartered Accountants")
        for username, role, first in (("preparer", "preparer", "Priya"), ("reviewer", "reviewer", "Ravi")):
            u, created = User.objects.get_or_create(username=username, defaults={"firm": firm, "role": role, "first_name": first})
            if created:
                u.set_password(password)
                u.save()
        Client.objects.get_or_create(firm=firm, pan="ABCPM4821K", defaults={
            "name": "Meera Rao", "date_of_birth": dt.date(1988, 6, 15), "residential_status": "resident",
            "address": "Bengaluru, Karnataka", "email": "meera@example.com"})
        Client.objects.get_or_create(firm=firm, pan="AFKPS1234Q", defaults={
            "name": "Suresh Sharma", "date_of_birth": dt.date(1966, 4, 1), "residential_status": "resident",
            "address": "Pune, Maharashtra"})
        call_command("seed_tds_workspace", firm=firm.pk)
        call_command("seed_accounting", demo=firm.pk)
        self.stdout.write(self.style.SUCCESS(
            f"Demo firm ready: users 'preparer' and 'reviewer' (password: {'from DEMO_PASSWORD' if 'DEMO_PASSWORD' in os.environ else password})."))
