"""
Part A of the brief of 27-12-2026: the figures it corrects, for a database that has the GST figures already. It prints every
row it adds, so that the list can be approved before this is run on a real one; no row that is there is changed.

The limit for B2C (Large), the rates from 22-09-2025 with 1.5% and 40%, and valid_from and valid_to on every row were right
already. What was missing: that 12% and 28% are kept for a few notified items only, and from when GSTR-1 has table 14.
A new database gets all of it from seed_gst, so nothing is done there.
"""
import datetime as dt

from django.db import migrations

FEW = "Notification 9/2025-CT(Rate). CA to confirm the list"
ROWS = [  # parameter, option, valid_from, value, unit, description, law
    ("gst_rate_limited", "12", dt.date(2025, 9, 22), "12", "percent", "Kept for a few notified items only", FEW),
    ("gst_rate_limited", "28", dt.date(2025, 9, 22), "28", "percent", "Kept for a few notified items only", FEW),
    ("operator_table", "", dt.date(2024, 1, 1), "1", "number", "GSTR-1 has a table for supplies through e-commerce operators (14, 14A)", "Notification 26/2022-CT; on the portal from the return for January 2024"),
]


def add(apps, schema_editor):
    params = apps.get_model("gst", "GstRateParam").objects
    if not params.exists():
        return
    new = [r for r in ROWS if not params.filter(parameter=r[0], option=r[1], valid_from=r[2]).exists()]
    if new:
        print("\nGST figures added (no row that was there is changed):\n" + "\n".join(f"  {p}{' ' + o if o else ''}: {v} {unit}, from {since:%d-%m-%Y}. {said}. {law}" for p, o, since, v, unit, said, law in new))
    for p, o, since, v, unit, said, law in new:
        params.create(parameter=p, option=o, valid_from=since, valid_to=None, value=v, unit=unit, description=said, law_reference=law)


class Migration(migrations.Migration):
    dependencies = [("gst", "0008_operator_supplies")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
