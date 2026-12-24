"""Five assessee statuses; the old code "individual" becomes "INDIVIDUAL"."""
from django.db import migrations, models


def upper(apps, schema_editor):
    apps.get_model("core", "Client").objects.filter(assessee_status="individual").update(assessee_status="INDIVIDUAL")


def lower(apps, schema_editor):
    apps.get_model("core", "Client").objects.filter(assessee_status="INDIVIDUAL").update(assessee_status="individual")


class Migration(migrations.Migration):
    dependencies = [("core", "0002_auditlog_append_only")]
    operations = [
        migrations.AlterField(
            model_name="client", name="assessee_status",
            field=models.CharField(choices=[("INDIVIDUAL", "Individual"), ("HUF", "Hindu Undivided Family"), ("FIRM", "Partnership firm"),
                                            ("DOMESTIC_CO", "Domestic company"), ("FOREIGN_CO", "Foreign company")],
                                   default="INDIVIDUAL", max_length=20)),
        migrations.AlterField(
            model_name="client", name="date_of_birth",
            field=models.DateField(help_text="Date of formation / incorporation when the assessee is not an individual")),
        migrations.RunPython(upper, lower),
    ]
