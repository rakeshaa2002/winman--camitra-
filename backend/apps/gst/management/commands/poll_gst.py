import time

from django.core.management.base import BaseCommand

from apps.gst.services import poll


class Command(BaseCommand):
    help = "Asks the GST portal about what it has not answered yet. Run it from the task scheduler every few minutes, or once with --watch."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true", help="Stay and look every minute")

    def handle(self, *args, **options):
        while True:
            done = poll()
            if not options["watch"] or done["checked"] or done["failed"]:
                self.stdout.write(f"{done['waiting']} waiting: {done['checked']} checked, {done['finished']} finished, {done['failed']} failed, {done['sign_in']} need somebody to sign in.")
            if not options["watch"]:
                return
            time.sleep(60)
