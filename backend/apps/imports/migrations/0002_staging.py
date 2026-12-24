import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import apps.imports.models as m


def mark_form16(apps, schema_editor):
    """Until now every import was a Form 16."""
    apps.get_model("imports", "StagedImport").objects.filter(kind="").update(kind="FORM16")


class Migration(migrations.Migration):
    """Form16Import and ImportField become the one staging layer that every importer uses. Existing rows are kept."""
    dependencies = [("imports", "0001_initial"), ("core", "0001_initial"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]

    operations = [
        migrations.RemoveConstraint("importfield", "import_field_unique"),
        migrations.RenameModel("Form16Import", "StagedImport"),
        migrations.RenameModel("ImportField", "StagedItem"),
        migrations.RenameField("stageditem", "form16", "staged"),
        migrations.AlterModelOptions("stagedimport", {"ordering": ["-created_at", "-id"]}),
        migrations.AlterField("stagedimport", "client", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="imports", to="core.client")),
        migrations.AlterField("stagedimport", "status", models.CharField(choices=m.IMPORT_STATUS, default="parsed", max_length=20)),
        migrations.AlterField("stagedimport", "employee_pan", models.CharField(blank=True, default="", help_text="PAN the document is about", max_length=10)),
        migrations.AddField("stagedimport", "kind", models.CharField(blank=True, choices=m.KINDS, default="", help_text="Blank until the file could be opened", max_length=10)),
        migrations.AddField("stagedimport", "as_of", models.DateField(blank=True, help_text="The day the document was drawn up or downloaded", null=True)),
        migrations.AddField("stagedimport", "exceptions", models.JSONField(blank=True, default=list, help_text="[{field, figure, reason, todo}]: what did not go in, written at commit")),
        migrations.AlterField("stageditem", "staged", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="items", to="imports.stagedimport")),
        migrations.AlterField("stageditem", "method", models.CharField(blank=True, default="", max_length=60)),
        migrations.AddField("stageditem", "group", models.CharField(blank=True, default="", max_length=60)),
        migrations.AddField("stageditem", "data", models.JSONField(blank=True, default=dict, help_text="The line of a table, column by column")),
        migrations.AddField("stageditem", "dropped", models.BooleanField(default=False, help_text="Left out by the preparer")),
        migrations.AddField("stageditem", "enter", models.BooleanField(default=False, help_text="AIS: also enter the figure in the computation")),
        migrations.AddConstraint("stageditem", models.UniqueConstraint(fields=("staged", "key"), name="staged_item_unique")),
        migrations.CreateModel("AisEntry", [
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("ay", models.CharField(max_length=7)),
            ("code", models.CharField(blank=True, default="", max_length=40)),
            ("category", models.CharField(max_length=30)),
            ("channel", models.CharField(blank=True, default="", help_text="Who reported it: TDS return, SFT, other", max_length=10)),
            ("description", models.CharField(blank=True, default="", max_length=300)),
            ("source", models.CharField(blank=True, default="", max_length=300)),
            ("amount", models.DecimalField(decimal_places=2, default=0, max_digits=17)),
            ("details", models.JSONField(blank=True, default=list, help_text="[{quarter, date, account, amount}]")),
            ("client", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="ais_entries", to="core.client")),
            ("staged", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="ais_entries", to="imports.stagedimport")),
            ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
        ], options={"ordering": ["category", "source", "id"]}),
        migrations.RunPython(mark_form16, migrations.RunPython.noop),
    ]
