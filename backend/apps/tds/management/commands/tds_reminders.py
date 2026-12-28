from django.core.management.base import BaseCommand

from apps.core.models import Firm
from apps.tds.firm import reminders


class Command(BaseCommand):
    help = "Works out the TDS and TCS reminders of every firm: deposits, returns, certificates, requests at TRACES. Part of the daily run; safe to run again."

    def handle(self, *args, **options):
        new = gone = 0
        for firm in Firm.objects.filter(tanregistration__isnull=False).distinct() | Firm.objects.filter(panform__isnull=False).distinct():
            done = reminders.run(firm)
            new, gone = new + done["new"], gone + done["gone"]
        self.stdout.write(f"TDS reminders: {new} new, {gone} done or replaced.")
