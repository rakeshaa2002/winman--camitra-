import os

from django.core.management.base import BaseCommand, CommandError

from apps.core.models import Firm, User


class Command(BaseCommand):
    help = ("On a database without users: the firm and its first user, a partner who may also use /admin/ to add the others. "
            "CAMITRA_ADMIN_USER, CAMITRA_ADMIN_PASSWORD and CAMITRA_FIRM_NAME say who; once there is a user they change nothing.")

    def handle(self, *args, **options):
        if User.objects.exists():
            self.stdout.write("There are users already; nothing was changed.")
            return
        password = os.environ.get("CAMITRA_ADMIN_PASSWORD", "")
        if len(password) < 12:
            raise CommandError("Set CAMITRA_ADMIN_PASSWORD (12 characters or more) and start again.")
        firm = Firm.objects.create(name=os.environ.get("CAMITRA_FIRM_NAME") or "My firm")
        user = User.objects.create_superuser(os.environ.get("CAMITRA_ADMIN_USER") or "admin", password=password, firm=firm, role="partner")
        self.stdout.write(f"First login: {user.username}, with the password in CAMITRA_ADMIN_PASSWORD.")
