"""
Every dropdown of GST in one table (Stage 7G, parts C and D). A database that is in use gets the lists here; a new one from
seed_gst. Rates of tax and units that somebody added by hand come over, so nothing that could be chosen is lost.
"""
import datetime as dt

import django.contrib.postgres.constraints
import django.contrib.postgres.fields.ranges
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

UNIT, RATE = "DD-20", "DD-11"


def fill(apps, schema_editor):
    from apps.gst.management.commands.seed_gst import fill_lists
    item, params, units = apps.get_model("gst", "GstListItem"), apps.get_model("gst", "GstRateParam").objects, apps.get_model("gst", "GstUnit").objects
    if not params.exists():
        return
    n = fill_lists(item)
    there = {(r.list_code, r.portal_code) for r in item.objects.filter(list_code__in=(UNIT, RATE))}
    more = []
    for u in units.all():
        if (UNIT, u.code) not in there:
            more.append(item(list_code=UNIT, sort_order=200 + len(more), label=u.name, portal_code=u.code, valid_from=dt.date(2017, 7, 1), source="H", note="Was in the list of units"))
    for p in params.filter(parameter="gst_rate").order_by("valid_from"):
        code = f"{p.value.normalize():f}"
        if (RATE, code) not in there:
            there.add((RATE, code))
            more.append(item(list_code=RATE, sort_order=200 + len(more), label=code, portal_code=code, valid_from=p.valid_from, valid_to=p.valid_to, source="H", note=f"{p.description} {p.law_reference}".strip()[:300]))
        elif p.valid_to:
            item.objects.filter(list_code=RATE, portal_code=code, valid_to=None).update(valid_to=p.valid_to)
    item.objects.bulk_create(more)
    params.filter(parameter="gst_rate").delete()  # they are in the list now, with the same dates
    print(f"\nGST lists: {n + len(more)} entries in {item.objects.values('list_code').distinct().count()} lists" + (f", of them added by hand before: {', '.join(m.label for m in more)}" if more else ""))


class Migration(migrations.Migration):

    dependencies = [
        ('gst', '0016_tasks'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name='gstdocument',
            name='nature',
            field=models.CharField(max_length=2),
        ),
        migrations.AlterField(
            model_name='gstexport',
            name='export_type',
            field=models.CharField(default='WPAY', max_length=5),
        ),
        migrations.AlterField(
            model_name='gstinvoice',
            name='supply_type',
            field=models.CharField(default='R', max_length=6),
        ),
        migrations.AlterField(
            model_name='gstnote',
            name='note_type',
            field=models.CharField(default='C', max_length=1),
        ),
        migrations.AlterField(
            model_name='gstnote',
            name='supply_type',
            field=models.CharField(default='R', max_length=6),
        ),
        migrations.AlterField(
            model_name='gstnoteunregistered',
            name='note_on',
            field=models.CharField(default='B2CL', max_length=6),
        ),
        migrations.AlterField(
            model_name='gstnoteunregistered',
            name='note_type',
            field=models.CharField(default='C', max_length=1),
        ),
        migrations.AlterField(
            model_name='gstoperatorsupply',
            name='operator_kind',
            field=models.CharField(max_length=4),
        ),
        migrations.AlterField(
            model_name='gstreconrow',
            name='availability',
            field=models.CharField(blank=True, default='', help_text='ITC Availability. Blank: a books row counts, a 2B row does not', max_length=7),
        ),
        migrations.CreateModel(
            name='GstListItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('list_code', models.CharField(max_length=8)),
                ('sort_order', models.PositiveSmallIntegerField()),
                ('label', models.CharField(blank=True, default='', max_length=160)),
                ('portal_code', models.CharField(blank=True, default='', help_text='What is stored, and sent to the portal where it is sent', max_length=30)),
                ('valid_from', models.DateField()),
                ('valid_to', models.DateField(blank=True, null=True)),
                ('source', models.CharField(choices=[('S', 'Seen on a screen'), ('V', 'Seen in a video'), ('L', 'From the rules or the portal'), ('A', 'Provisional, to be asked'), ('H', 'Added by hand')], default='H', max_length=1)),
                ('note', models.CharField(blank=True, default='', help_text='The law behind it, or what a CA has to confirm', max_length=300)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'gst_list_item',
                'ordering': ['list_code', 'sort_order'],
            },
        ),
        migrations.AddConstraint(
            model_name='gstlistitem',
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(expressions=[(models.Func(models.F('valid_from'), models.F('valid_to'), django.contrib.postgres.fields.ranges.RangeBoundary(inclusive_lower=True, inclusive_upper=True), function='daterange', output_field=django.contrib.postgres.fields.ranges.DateRangeField()), '&&'), ('list_code', '='), ('portal_code', '=')], name='gst_list_item_once_at_a_time'),
        ),
        migrations.AddConstraint(
            model_name='gstlistitem',
            constraint=models.CheckConstraint(condition=models.Q(('valid_to', None), ('valid_to__gte', models.F('valid_from')), _connector='OR'), name='gst_list_item_dates'),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop),
        migrations.DeleteModel(
            name='GstUnit',
        ),
    ]
