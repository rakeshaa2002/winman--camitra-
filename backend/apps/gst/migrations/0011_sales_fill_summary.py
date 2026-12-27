"""
Part B of the brief of 27-12-2026, B5: from the periods of April 2026 on GSTR-3B takes its sales from GSTR-1, GSTR-1A and
IFF by itself. For a database that has the GST figures already; a new one gets the row from seed_gst.

It prints the row it adds and how many open GSTR-3B begin to follow their GSTR-1. A return in which somebody typed sales is
left as it is, with the question still on its screen. One that is filed, or on its way to the portal, is not touched.
"""
import datetime as dt

from django.db import migrations

SINCE = dt.date(2026, 4, 1)
ROW = {"parameter": "sales_fill_summary", "option": "", "valid_from": SINCE, "valid_to": None, "value": "1", "unit": "number",
       "description": "GSTR-3B takes its sales from GSTR-1, GSTR-1A and IFF by itself, without being asked", "law_reference": "Brief of 27-12-2026 (Stage 6G, B5)"}


def begin(apps, schema_editor):
    params = apps.get_model("gst", "GstRateParam").objects
    if not params.exists() or params.filter(parameter=ROW["parameter"]).exists():
        return
    params.create(**ROW)
    typed = apps.get_model("gst", "GstFigure").objects.filter(key__startswith="3.1").exclude(ret=None).values("ret")
    states = apps.get_model("gst", "GstInterState").objects.values("ret")
    mine = apps.get_model("gst", "GstReturn").objects.filter(form="GSTR3B", period_start__gte=SINCE, filed_on=None, set_off_at=None, autofill=False, state__in=("", "DATA_ENTERED"))
    n = mine.exclude(pk__in=typed).exclude(pk__in=states).update(autofill=True)
    print(f"\nGST figure added (no row that was there is changed):\n  {ROW['parameter']}: from {SINCE:%d-%m-%Y}. {ROW['description']}. {ROW['law_reference']}\n"
          f"  Open GSTR-3B that take their sales from GSTR-1 from now on: {n}")


class Migration(migrations.Migration):
    dependencies = [("gst", "0010_working_screen")]
    operations = [migrations.RunPython(begin, migrations.RunPython.noop)]
