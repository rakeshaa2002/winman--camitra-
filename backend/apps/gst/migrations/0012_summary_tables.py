"""
Part C of the brief of 27-12-2026: the tables of GSTR-3B and its set-off.

- whether a customer pays composition tax or has a UIN: table 3.2 has them apart
- the reason for a figure that was changed although it is worked out
- table 4(B)(1) is one row now. What was typed in its two rows is added up; the total does not change
- the dates from which the portal keeps negative tax and the two statements, bars late returns, and wants the breakup saved

For a database that has the GST figures already it prints the rows it adds. No row that is there is changed. A new database gets
them from seed_gst.
"""
import datetime as dt

from django.db import migrations, models

D = dt.date
ROWS = [
    ("negative_liability", D(2024, 9, 1), "1", "Tax of GSTR-3B that comes out below zero is kept and taken off the tax of the next returns", "GST portal, Negative Liability Statement. CA"),
    ("reclaim_ledger", D(2023, 8, 1), "1", "ITC reclaimed in 4(D)(1) of GSTR-3B is held against the Electronic Credit Reversal and Re-claimed Statement",
     "GSTN advisory of 29-12-2025: there since August 2023; the portal is to refuse it 'shortly', no day named. CA"),
    ("rcm_ledger", D(2024, 8, 1), "1", "ITC with reverse charge in 4(A)(2) and 4(A)(3) of GSTR-3B is held against the RCM Liability/ITC Statement",
     "GSTN advisory of 29-12-2025: there since August 2024; the portal is to refuse it 'shortly', no day named. CA"),
    ("late_filing_bar_years", D(2023, 10, 1), "3", "Years after its due date in which GSTR-3B can still be filed. It counts from the day of filing",
     "s.39(11), Finance Act 2023, Notification 28/2023-CT; on the portal since 01-12-2025 (advisory of 29-10-2025). CA"),
    ("liability_breakup", D(2026, 2, 1), "1", "The tab 'Tax Liability Breakup' on the portal has to be opened and saved before GSTR-3B is filed", "GSTN advisory of 16-03-2026. CA"),
]
HALVES = ("4(B)(1)a", "4(B)(1)b")
HEADS = ("igst", "cgst", "sgst", "cess")


def add_rows(apps, schema_editor):
    params = apps.get_model("gst", "GstRateParam").objects
    if not params.exists():
        return
    said = []
    for name, since, value, description, law in ROWS:
        if not params.filter(parameter=name).exists():
            params.create(parameter=name, option="", valid_from=since, valid_to=None, value=value, unit="number", description=description, law_reference=law)
            said.append(f"  {name} = {value}, from {since:%d-%m-%Y}. {description}. {law}")
    if said:
        print("\nGST figures added (no row that was there is changed):\n" + "\n".join(said))


def one_row(apps, schema_editor):
    figures, cells = apps.get_model("gst", "GstFigure").objects, apps.get_model("gst", "GstCell").objects
    mine = figures.filter(ret__form="GSTR3B", key__in=[f"{k}.{h}" for k in HALVES for h in HEADS])
    rets = sorted(set(mine.values_list("ret", flat=True)))
    for ret in rets:
        for h in HEADS:
            both = list(mine.filter(ret=ret, key__in=[f"{k}.{h}" for k in HALVES]).order_by("key"))
            if both:
                kept, rest = both[0], both[1:]
                figures.filter(pk=kept.pk).update(key=f"4(B)(1).{h}", value=sum(f.value for f in both))
                figures.filter(pk__in=[f.pk for f in rest]).delete()
    # the portal has never had two rows here, so a cell of it with such a key can only be a leftover
    stray = cells.filter(ret__form="GSTR3B", key__in=[f"{k}.{h}" for k in HALVES for h in HEADS]).count()
    apps.get_model("gst", "GstEditStep").objects.filter(ret__in=rets, schedule="ITC").delete()  # Undo would look for the old rows
    if rets or stray:
        print(f"\nTable 4(B)(1) of GSTR-3B is one row now: added up in {len(rets)} return(s)." + (f" {stray} figure(s) of the portal still have the old key." if stray else ""))


class Migration(migrations.Migration):
    dependencies = [("gst", "0011_sales_fill_summary")]
    operations = [
        migrations.AddField("gstcustomer", "kind", models.CharField(blank=True, choices=[("", "Regular taxpayer"), ("COMP", "Composition taxpayer"), ("UIN", "UIN holder")], default="", help_text="A UIN says so itself", max_length=4)),
        migrations.AddField("gstfigure", "reason", models.CharField(blank=True, default="", help_text="Why a figure that is worked out was changed", max_length=300)),
        migrations.AlterField("gstreturn", "frozen", models.JSONField(blank=True, null=True, help_text="Annual forms: every figure as it was filed. GSTR-3B: the sales it was checked with, and what it leaves to the next one. What was worked out from other returns stays what it was")),
        migrations.RunPython(add_rows, migrations.RunPython.noop),
        migrations.RunPython(one_row, migrations.RunPython.noop),
    ]
