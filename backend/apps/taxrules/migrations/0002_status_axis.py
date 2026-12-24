"""Rule rows get an assessee status. The rows already there were written for individuals and become theirs."""
from django.db import migrations, models

STATUSES = [("INDIVIDUAL", "Individual"), ("HUF", "Hindu Undivided Family"), ("FIRM", "Partnership firm"),
            ("DOMESTIC_CO", "Domestic company"), ("FOREIGN_CO", "Foreign company"), ("ALL", "Every status")]
REGIMES = [("new", "New regime (s.115BAC)"), ("old", "Old regime"), ("115BAA", "Company option (s.115BAA)"),
           ("normal", "Normal provisions"), ("ALL", "Every regime")]
TABLES = [
    ("taxyear", "tax_year_slab_unique", ["ay", "status", "regime", "age_band", "slab_from"], ["ay", "status", "regime", "age_band", "slab_from"]),
    ("taxyearparam", "tax_year_param_unique", ["ay", "status", "regime", "key"], ["ay", "key", "status", "regime"]),
    ("headrule", "head_rule_unique", ["ay", "status", "regime", "section"], ["ay", "section", "status", "regime"]),
]


def steps():
    for model, constraint, fields, ordering in TABLES:
        yield migrations.RemoveConstraint(model_name=model, name=constraint)
        yield migrations.AddField(model_name=model, name="status", field=models.CharField(choices=STATUSES, default="INDIVIDUAL", max_length=20))
        yield migrations.AlterField(model_name=model, name="status", field=models.CharField(choices=STATUSES, default="ALL", max_length=20))
        yield migrations.AlterField(model_name=model, name="regime", field=models.CharField(choices=REGIMES, max_length=10))
        yield migrations.AlterModelOptions(name=model, options={"ordering": ordering})
        yield migrations.AddConstraint(model_name=model, constraint=models.UniqueConstraint(fields=fields, name=constraint))


class Migration(migrations.Migration):
    dependencies = [("taxrules", "0001_initial")]
    operations = list(steps())
