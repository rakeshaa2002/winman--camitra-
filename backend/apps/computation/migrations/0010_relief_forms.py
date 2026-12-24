"""Relief u/s 89 has a form for each kind of receipt (salary/relief89.py). What was saved in the common form stays with its
row; only the name of the form behind the row changes. Nothing is worked out from the taxes typed there before."""
from django.db import migrations, models

FORMS = {"relief_89_commutation": "relief89_pension", "relief_89_compensation": "relief89_compensation", "relief_89_gratuity": "relief89_gratuity"}


def rename(apps, schema_editor):
    for row_key, form in FORMS.items():
        apps.get_model("computation", "SheetNode").objects.filter(key=row_key).update(schedule_code=form)
        apps.get_model("computation", "ScheduleData").objects.filter(row__sheet_node__key=row_key).update(schedule_code=form)


def back(apps, schema_editor):
    for row_key in FORMS:
        apps.get_model("computation", "SheetNode").objects.filter(key=row_key).update(schedule_code="relief89")
        apps.get_model("computation", "ScheduleData").objects.filter(row__sheet_node__key=row_key).update(schedule_code="relief89")


class Migration(migrations.Migration):
    dependencies = [("computation", "0009_status_heads")]
    operations = [
        migrations.AlterField(model_name="sheetnode", name="one_of", field=models.CharField(
            blank=True, default="", max_length=30, help_text="Ways to enter the same thing carry the same name here: a block uses one, or a second for other months")),
        migrations.RunPython(rename, back),
    ]
