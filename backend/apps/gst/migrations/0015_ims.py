"""
The Invoice Management System: its documents, and the figures it goes by.

The figures are the ones of seed_data.py, for a database that has its figures already. No row that is there is changed.
"""
import datetime as dt

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

ROWS = [  # name, from, value, what it is, where it is from
    ("ims", dt.date(2024, 10, 1), "1", "Documents of suppliers are accepted, rejected or kept pending in the Invoice Management System before GSTR-2B is made", "GSTN advisory of 14-10-2024. CA"),
    ("ims_draft_day", dt.date(2024, 10, 1), "14", "Day of the next month on which the portal makes the draft of GSTR-2B", "GST portal, FAQ on the IMS dashboard. CA"),
    ("ims_note_pending_periods", dt.date(2024, 10, 1), "0", "For how many tax periods a credit note can be left pending in IMS", "GST portal, FAQ on the IMS dashboard. CA"),
    ("ims_note_pending_periods", dt.date(2025, 10, 1), "1", "For how many tax periods a credit note can be left pending in IMS", "GSTN advisories of 15-10-2025 and January 2026. CA"),
    ("ims_reduction", dt.date(2025, 10, 1), "1", "Whoever accepts a credit note in IMS says how much input credit is given back for it", "GSTN advisory of 15-10-2025. CA"),
    ("ims_bill_of_entry", dt.date(2025, 10, 1), "1", "Bills of entry are in IMS too. They can be accepted or left pending, not rejected", "GSTN advisory on import of goods in IMS. CA"),
]


def add_rows(apps, schema_editor):
    params = apps.get_model("gst", "GstRateParam").objects
    if not params.exists():
        return
    said = []
    for name, since, value, description, law in ROWS:
        if not params.filter(parameter=name, option="", valid_from=since).exists():
            params.create(parameter=name, option="", valid_from=since, valid_to=None, value=value, unit="number", description=description, law_reference=law)
            said.append(f"  {name} = {value}, from {since:%d-%m-%Y}. {description}. {law}")
    if said:
        print("\nGST figures added (no row that was there is changed):\n" + "\n".join(said))


class Migration(migrations.Migration):

    dependencies = [
        ('gst', '0014_remarks_of_purchases'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='GstImsDocument',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('side', models.CharField(choices=[('IN', 'Received from suppliers'), ('OUT', 'Issued to customers')], default='IN', max_length=3)),
                ('period_type', models.CharField(choices=[('MONTH', 'Month'), ('QUARTER', 'Quarter'), ('YEAR', 'Financial year')], max_length=8)),
                ('period_start', models.DateField(help_text='IN: the period of the GSTR-2B it waits for. OUT: the period it was declared in')),
                ('period_end', models.DateField()),
                ('doc_kind', models.CharField(choices=[('INV', 'Invoice'), ('DN', 'Debit note'), ('CN', 'Credit note'), ('ECO', 'E-commerce document'), ('BOE', 'Bill of entry')], default='INV', max_length=3)),
                ('party_gstin', models.CharField(blank=True, default='', help_text='Supplier or customer. Blank for an import of goods', max_length=15)),
                ('party_name', models.CharField(blank=True, default='', help_text="IMS has only the GSTIN: the name is from the client's own list", max_length=200)),
                ('doc_no', models.CharField(max_length=30)),
                ('doc_date', models.DateField()),
                ('amended', models.BooleanField(default=False)),
                ('original_no', models.CharField(blank=True, default='', max_length=30)),
                ('original_date', models.DateField(blank=True, null=True)),
                ('place_of_supply', models.CharField(blank=True, default='', max_length=2)),
                ('invoice_value', models.DecimalField(decimal_places=2, default=0, max_digits=17)),
                ('taxable_value', models.DecimalField(decimal_places=2, default=0, max_digits=17)),
                ('igst', models.DecimalField(decimal_places=2, default=0, max_digits=17)),
                ('cgst', models.DecimalField(decimal_places=2, default=0, max_digits=17)),
                ('sgst', models.DecimalField(decimal_places=2, default=0, max_digits=17)),
                ('cess', models.DecimalField(decimal_places=2, default=0, max_digits=17)),
                ('source_form', models.CharField(blank=True, default='', help_text='The return the supplier declared it in', max_length=10)),
                ('declared_in', models.CharField(blank=True, default='', help_text='Period of that return, as the portal writes it: 102025', max_length=6)),
                ('supplier_filed', models.BooleanField(blank=True, help_text='Whether that return is filed. Blank: not known', null=True)),
                ('pending_blocked', models.BooleanField(default=False)),
                ('reduction_blocked', models.BooleanField(default=False)),
                ('action', models.CharField(blank=True, choices=[('ACCEPT', 'Accept'), ('REJECT', 'Reject'), ('PENDING', 'Pending')], default='', help_text='Blank: no action. It counts as accepted when GSTR-2B is made', max_length=7)),
                ('acted_at', models.DateTimeField(blank=True, help_text='When the action was taken last. Blank: it came with the file, which has no date', null=True)),
                ('remarks', models.CharField(blank=True, default='', max_length=250)),
                ('reduce_igst', models.DecimalField(blank=True, decimal_places=2, max_digits=17, null=True)),
                ('reduce_cgst', models.DecimalField(blank=True, decimal_places=2, max_digits=17, null=True)),
                ('reduce_sgst', models.DecimalField(blank=True, decimal_places=2, max_digits=17, null=True)),
                ('reduce_cess', models.DecimalField(blank=True, decimal_places=2, max_digits=17, null=True)),
                ('on_portal', models.JSONField(blank=True, default=dict, help_text='The answer as the portal has it: {action, remarks, reduce}')),
                ('portal', models.JSONField(blank=True, default=dict, help_text='What only the portal needs again: section, type of invoice, its own check sum')),
                ('pending_from', models.DateField(blank=True, help_text='Last day of the period in which it was first left pending', null=True)),
                ('pending_from_type', models.CharField(blank=True, choices=[('MONTH', 'Month'), ('QUARTER', 'Quarter'), ('YEAR', 'Financial year')], default='', max_length=8)),
                ('pending_times', models.PositiveSmallIntegerField(default=0, help_text='In how many periods before this one it was left pending')),
                ('zero_rated', models.BooleanField(default=False)),
                ('reverse_charge', models.BooleanField(default=False)),
                ('added_back_on', models.DateField(blank=True, help_text='A day of the period whose GSTR-3B has it', null=True)),
                ('acted_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('brought_from', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='carried_to', to='gst.gstimsdocument')),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('registration', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='ims_documents', to='gst.gstregistration')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'gst_ims_document',
                'ordering': ['party_name', 'party_gstin', 'doc_date', 'doc_no', 'id'],
                'constraints': [models.UniqueConstraint(fields=('registration', 'side', 'period_start', 'period_end', 'doc_kind', 'party_gstin', 'doc_no', 'doc_date', 'amended', 'source_form', 'declared_in'), name='gst_ims_document_once')],
            },
        ),
        migrations.RunPython(add_rows, migrations.RunPython.noop),
    ]
