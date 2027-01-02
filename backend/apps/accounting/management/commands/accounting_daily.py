from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounting import health, recon, recurring, reports, rules, setdata, store
from apps.accounting.models import Book, Request


class Command(BaseCommand):
    help = ("The daily run of the accounting module, for the books of every client: recurring invoices, expenses, bills and journals, cheques whose day has come, reminders, messages and scheduled reports that "
            "are made ready (nothing is sent), old backup files, and the checks that must always be true. Run it once a night; safe to run again.")

    def add_arguments(self, parser):
        parser.add_argument("--client", type=int, help="only the books of this client")

    def handle(self, *args, **opts):
        q = Book.objects.order_by("pk")
        q = q.filter(client_id=opts["client"]) if opts["client"] else q
        made = bad = broken = again = 0
        for pk in q.values_list("pk", flat=True):
            try:
                with transaction.atomic():
                    b = store.open_books(pk)
                    recon.due_cheques(b)
                    again += recurring.due(b)
                    made += rules.daily(b) + reports.due(b, timezone.localtime())
            except Exception as e:  # one client must not stop the others
                broken += 1
                self.stderr.write(f"Books {pk}: the daily run stopped, {type(e).__name__}")
            with transaction.atomic():
                bad += bool(health.nightly(store.open_books(pk)))
        setdata.tidy()
        Request.objects.filter(at__lt=timezone.now() - timedelta(days=7)).delete()  # answers kept for a second press of the same button
        self.stdout.write(f"Accounting: {again} recurring entries, {made} messages made ready, {bad} clients with a check that failed, {broken} not finished.")
