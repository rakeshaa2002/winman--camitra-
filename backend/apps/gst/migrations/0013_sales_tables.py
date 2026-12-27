"""
Part D of the brief of 27-12-2026: the tables of GSTR-1.

- the invoice a credit or debit note is about, where it is known. Kept here only
- what the summary tables (12 and 13) had when they were sent: they go to the portal as a whole
- "Make Amendments" has a tick for each table now. A tick that was on for several tables is on for each of them
"""
from django.db import migrations, models

TICKS = {"AMEND_9A": ("AMEND_B2B", "AMEND_SEZ", "AMEND_B2CL", "AMEND_EXP"), "AMEND_9C": ("AMEND_CDNR", "AMEND_CDNUR"), "AMEND_10": ("AMEND_B2C",), "AMEND_11": ("AMEND_ADV",), "AMEND_14": ("AMEND_ECO",)}


def _rename(apps, names):
    returns = apps.get_model("gst", "GstReturn").objects
    for ret in returns.exclude(schedules=None):
        now = list(dict.fromkeys(new for key in ret.schedules for new in names(key)))
        if now != ret.schedules:
            returns.filter(pk=ret.pk).update(schedules=now)


def one_for_each_table(apps, schema_editor):
    _rename(apps, lambda key: TICKS.get(key, (key,)))


def back(apps, schema_editor):
    old = {new: was for was, all_ in TICKS.items() for new in all_}
    _rename(apps, lambda key: (old.get(key, key),))


class Migration(migrations.Migration):
    dependencies = [("gst", "0012_summary_tables")]
    operations = [
        migrations.AddField("gstnote", "against_no", models.CharField(blank=True, default="", help_text="The invoice the note is about", max_length=16)),
        migrations.AddField("gstnote", "against_date", models.DateField(blank=True, null=True)),
        migrations.AddField("gstnoteunregistered", "against_no", models.CharField(blank=True, default="", help_text="The invoice the note is about", max_length=16)),
        migrations.AddField("gstnoteunregistered", "against_date", models.DateField(blank=True, null=True)),
        migrations.AddField("gstportalrequest", "whole", models.JSONField(blank=True, default=dict, help_text="The tables that went as a whole, as they were sent (whole.py)")),
        migrations.RunPython(one_for_each_table, back),
    ]
