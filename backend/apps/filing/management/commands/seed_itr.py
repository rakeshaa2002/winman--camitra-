from django.core.management.base import BaseCommand
from django.db import transaction

from apps.filing import itr_fields
from apps.filing.models import ItrField, ItrForm


class Command(BaseCommand):
    help = "Loads the return forms and the questions of the ITR Info screen for an assessment year. Safe to run again."

    @transaction.atomic
    def handle(self, *args, **options):
        forms, fields = itr_fields.rows()
        for f in forms:
            ItrForm.objects.update_or_create(ay=f["ay"], code=f["code"], defaults=f)
        for f in fields:
            ItrField.objects.update_or_create(ay=f["ay"], form=f["form"], key=f["key"], defaults=f)
        for form in forms:  # a question the form no longer asks
            ItrField.objects.filter(ay=form["ay"], form=form["code"]).exclude(key__in=[f["key"] for f in fields if f["form"] == form["code"]]).delete()
        self.stdout.write(f"Return forms ready: {len(forms)} forms, {len(fields)} questions.")
