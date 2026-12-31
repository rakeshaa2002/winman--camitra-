"""
manage.py seed_tds_workspace --firm 1 -- the demo client of the TDS workspace in one firm. A user of that firm who never opened a TDS file
then starts in it. The same as File > Open demo client; Settings takes it away again. For the demo firm only: other firms open it by hand.
"""
from django.core.management.base import BaseCommand, CommandError

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Firm, User
from apps.tds.work import demo


class Command(BaseCommand):
    help = "Opens the TDS demo client (made-up numbers) in one firm."

    def add_arguments(self, parser):
        parser.add_argument("--firm", type=int, required=True)

    def handle(self, *args, **opts):
        firm = Firm.objects.filter(pk=opts["firm"]).first()
        user = User.objects.filter(firm=firm, is_active=True).order_by("pk").first() if firm else None
        if user is None:
            raise CommandError("There is no such firm, or nobody works in it.")
        try:
            file = demo.load(firm, user)
        except BusinessRuleError as e:
            self.stdout.write(f"The TDS demo client is not opened in {firm.name}: {e}")
            return
        self.stdout.write(self.style.SUCCESS(f"TDS demo client ready in {firm.name}: {file.name}, {file.fy}."))
