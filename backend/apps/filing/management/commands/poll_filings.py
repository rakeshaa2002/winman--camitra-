from django.core.management import call_command
from django.core.management.base import BaseCommand

from apps.filing import alerts, postfiling


class Command(BaseCommand):
    help = "Asks the portal for the status of every filed return that is still open, and e-mails the alerts that wait. Run it once a day from the task scheduler."

    def handle(self, *args, **options):
        done = postfiling.poll()
        if done["connected"]:
            self.stdout.write(f"Returns asked about: {done['checked']}. New statuses: {done['new']}. Failed: {done['failed']}.")
        else:
            self.stdout.write("No connection to the portal is set up (CAMITRA_PORTAL_CONNECTOR): statuses are entered by hand.")
        call_command("tds_reminders", stdout=self.stdout)
        mail = alerts.send_waiting()
        self.stdout.write(f"Alerts waiting: {mail['waiting']}. Sent by e-mail: {mail['sent']}." + ("" if alerts.mail_is_set_up() else " E-mail is not set up (CAMITRA_ALERT_FROM)."))
