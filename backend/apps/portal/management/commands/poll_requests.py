from django.core.management.base import BaseCommand

from apps.portal.connector import connector
from apps.portal.services import poll


class Command(BaseCommand):
    help = "Asks the portal about waiting requests (Form 26AS and others). Run it from the task scheduler, for example every 15 minutes."

    def handle(self, *args, **options):
        done = poll()
        if connector() is None:
            self.stdout.write(f"Not connected to the portal. {done['by_hand']} request(s) placed by hand are waiting for their file.")
        else:
            self.stdout.write(f"Checked {done['checked']}: {done['arrived']} arrived, {done['failed']} failed. {done['by_hand']} placed by hand.")
