"""
Forms that are filed on the portal itself, followed as tasks, and the figures their due dates go by.

The figures are the ones of seed_data.py, for a database that has its figures already. No row that is there is changed.
"""
import datetime as dt

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

ROWS = [  # name, option, from, value, unit, what it is, where it is from
    ("itc04_due_day", "", dt.date(2021, 10, 1), "25", "number", "Day of the month after the half-year or year on which ITC-04 is due", "Rule 45(3), Notification 35/2021-CT. CA"),
    ("itc04_half_year_above", "", dt.date(2021, 10, 1), "50000000", "rupees", "ITC-04 is for each half-year above this turnover of the year before, otherwise for the year", "Rule 45(3), Notification 35/2021-CT. CA"),
    ("itc01_days", "", dt.date(2017, 7, 1), "30", "number", "Days for ITC-01, from the day on which somebody became eligible for the credit", "Rule 40(1)(b). CA"),
    ("gstr10_months", "", dt.date(2017, 7, 1), "3", "number", "Months for GSTR-10, from the cancellation or its order, whichever is later", "S.45, rule 81. CA"),
    ("notice_reply_days", "DRC01B", dt.date(2022, 12, 26), "7", "number", "Days to pay or explain a difference between GSTR-1 and GSTR-3B", "Rule 88C, Notification 26/2022-CT. CA"),
    ("notice_reply_days", "DRC01C", dt.date(2023, 8, 4), "7", "number", "Days to pay or explain credit in GSTR-3B above GSTR-2B", "Rule 88D, Notification 38/2023-CT. CA"),
]


def add_rows(apps, schema_editor):
    params = apps.get_model("gst", "GstRateParam").objects
    if not params.exists():
        return
    said = []
    for name, option, since, value, unit, description, law in ROWS:
        if not params.filter(parameter=name, option=option, valid_from=since).exists():
            params.create(parameter=name, option=option, valid_from=since, valid_to=None, value=value, unit=unit, description=description, law_reference=law)
            said.append(f"  {name}{' ' + option if option else ''} = {value}, from {since:%d-%m-%Y}. {description}. {law}")
    if said:
        print("\nGST figures added (no row that was there is changed):\n" + "\n".join(said))


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0005_auditlog_audit_of_a_return'),
        ('gst', '0015_ims'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='GstTask',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('kind', models.CharField(choices=[('TDS_TCS', 'TDS & TCS credit received'), ('ITC01', 'ITC-01'), ('ITC04', 'ITC-04'), ('GSTR10', 'GSTR-10'), ('DRC01B', 'DRC-01B'), ('DRC01C', 'DRC-01C')], max_length=8)),
                ('period_start', models.DateField(help_text='Of a form that has no period: the day it is about, twice')),
                ('period_end', models.DateField()),
                ('event_on', models.DateField(blank=True, help_text='Notice received, registration cancelled, became eligible: what the due date is counted from', null=True)),
                ('due_date', models.DateField(blank=True, null=True)),
                ('status', models.CharField(choices=[('OPEN', 'Open'), ('FILED', 'Filed'), ('NOT_NEEDED', 'Not needed')], default='OPEN', max_length=10)),
                ('filed_on', models.DateField(blank=True, null=True)),
                ('arn', models.CharField(blank=True, default='', help_text='Acknowledgement number of the portal', max_length=20)),
                ('reference', models.CharField(blank=True, default='', help_text='Number of the notice or order', max_length=40)),
                ('note', models.CharField(blank=True, default='', max_length=500)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('firm', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='core.firm')),
                ('registration', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='tasks', to='gst.gstregistration')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'gst_task',
                'ordering': ['due_date', 'id'],
            },
        ),
        migrations.CreateModel(
            name='GstTaskFile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('name', models.CharField(max_length=120)),
                ('content_type', models.CharField(max_length=40)),
                ('size', models.PositiveIntegerField()),
                ('raw', models.BinaryField()),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('task', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='files', to='gst.gsttask')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'gst_task_file',
                'ordering': ['id'],
            },
        ),
        migrations.AddConstraint(
            model_name='gsttask',
            constraint=models.UniqueConstraint(fields=('registration', 'kind', 'period_start', 'period_end'), name='gst_task_once'),
        ),
        migrations.AddConstraint(
            model_name='gsttask',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('filed_on__isnull', False), ('status', 'FILED')), models.Q(models.Q(('status', 'FILED'), _negated=True), ('filed_on', None)), _connector='OR'), name='gst_task_filed_when'),
        ),
        migrations.RunPython(add_rows, migrations.RunPython.noop),
    ]
