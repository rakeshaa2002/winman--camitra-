"""One sheet for five assessee statuses, the return chain, and the figures an import may only compare."""
import apps.core.statuses
import django.contrib.postgres.fields
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def upper(apps, schema_editor):
    apps.get_model("computation", "Computation").objects.filter(assessee_status="individual").update(assessee_status="INDIVIDUAL")


def lower(apps, schema_editor):
    apps.get_model("computation", "Computation").objects.filter(assessee_status="INDIVIDUAL").update(assessee_status="individual")


class Migration(migrations.Migration):

    dependencies = [
        ('computation', '0003_schedule_picker_catalogue'),
        ('core', '0003_assessee_statuses'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ImportedFigure',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('value', models.DecimalField(decimal_places=2, max_digits=15)),
                ('source', models.CharField(choices=[('F16', 'Form 16'), ('AIS', 'AIS'), ('26AS', '26AS'), ('BOOKS', 'Books'), ('MANUAL', 'Manual')], max_length=6)),
            ],
        ),
        migrations.RemoveConstraint(
            model_name='computation',
            name='one_computation_per_client_ay',
        ),
        migrations.RemoveConstraint(
            model_name='sheetnode',
            name='sheet_node_key_unique',
        ),
        migrations.AddField(
            model_name='computation',
            name='ack_no',
            field=models.CharField(blank=True, default='', help_text='Acknowledgement number of THIS return, once filed', max_length=20),
        ),
        migrations.AddField(
            model_name='computation',
            name='filing_section',
            field=models.CharField(choices=[('139(1)', 'Original return, in time - s.139(1)'), ('139(4)', 'Belated return - s.139(4)'), ('139(5)', 'Revised return - s.139(5)'), ('139(8A)', 'Updated return - s.139(8A)'), ('154_CPC', 'Rectification by CPC - s.154'), ('154_AO', 'Rectification by the Assessing Officer - s.154'), ('DISCARDED', 'Discarded: not verified, to be filed afresh')], default='139(1)', max_length=10),
        ),
        migrations.AddField(
            model_name='computation',
            name='original_ack_no',
            field=models.CharField(blank=True, default='', help_text='Of the original return, on a correction', max_length=20),
        ),
        migrations.AddField(
            model_name='computation',
            name='original_filing_date',
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='computation',
            name='supersedes_return',
            field=models.OneToOneField(blank=True, help_text='The return this one corrects', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='superseded_by', to='computation.computation'),
        ),
        migrations.AddField(
            model_name='sheetnode',
            name='available_to',
            field=django.contrib.postgres.fields.ArrayField(base_field=models.CharField(choices=[('INDIVIDUAL', 'Individual'), ('HUF', 'Hindu Undivided Family'), ('FIRM', 'Partnership firm'), ('DOMESTIC_CO', 'Domestic company'), ('FOREIGN_CO', 'Foreign company')], max_length=20), blank=True, default=list, help_text='Statuses for which the row works although it is marked unavailable for the rest'),
        ),
        migrations.AddField(
            model_name='sheetnode',
            name='import_authority',
            field=models.CharField(choices=[('SOURCE', 'An import may write it; the engine never computes it'), ('ENGINE', 'An import may never write it; the engine always computes it'), ('SOURCE_CHECK', 'An import reports it, the engine computes its own figure, a difference is a warning')], default='ENGINE', help_text='What an importer may do with this row. Every importer consults it (imports/authority.py)', max_length=12),
        ),
        migrations.AddField(
            model_name='sheetnode',
            name='instance_label',
            field=models.CharField(blank=True, default='', help_text="Name of one instance, e.g. 'Employer {n}'. The instance's own name is added after a colon", max_length=100),
        ),
        migrations.AddField(
            model_name='sheetnode',
            name='status_labels',
            field=models.JSONField(blank=True, default=dict, help_text='{status: label} where a status words the row differently'),
        ),
        migrations.AddField(
            model_name='sheetnode',
            name='status_visibility',
            field=django.contrib.postgres.fields.ArrayField(base_field=models.CharField(choices=[('INDIVIDUAL', 'Individual'), ('HUF', 'Hindu Undivided Family'), ('FIRM', 'Partnership firm'), ('DOMESTIC_CO', 'Domestic company'), ('FOREIGN_CO', 'Foreign company')], max_length=20), default=apps.core.statuses.every_status),
        ),
        migrations.AddField(
            model_name='sheetnode',
            name='visibility_predicate',
            field=models.CharField(blank=True, default='', help_text="Formula over the facts of the return, e.g. 'is_non_resident' or 'business == 0'. Blank = always", max_length=300),
        ),
        migrations.AlterField(
            model_name='computation',
            name='assessee_status',
            field=models.CharField(choices=[('INDIVIDUAL', 'Individual'), ('HUF', 'Hindu Undivided Family'), ('FIRM', 'Partnership firm'), ('DOMESTIC_CO', 'Domestic company'), ('FOREIGN_CO', 'Foreign company')], default='INDIVIDUAL', max_length=20),
        ),
        migrations.AlterField(
            model_name='computation',
            name='employer_regime',
            field=models.CharField(blank=True, choices=[('new', 'New regime (s.115BAC)'), ('old', 'Old regime'), ('115BAA', 'Company option (s.115BAA)'), ('normal', 'Normal provisions')], help_text='What payroll used (from Form 16). Never changes filing_regime.', max_length=10, null=True),
        ),
        migrations.AlterField(
            model_name='computation',
            name='filing_regime',
            field=models.CharField(choices=[('new', 'New regime (s.115BAC)'), ('old', 'Old regime'), ('115BAA', 'Company option (s.115BAA)'), ('normal', 'Normal provisions')], default='new', max_length=10),
        ),
        migrations.AddConstraint(
            model_name='computation',
            constraint=models.UniqueConstraint(condition=models.Q(('supersedes_return__isnull', True)), fields=('client', 'ay'), name='one_return_chain_per_client_ay'),
        ),
        migrations.AddConstraint(
            model_name='sheetnode',
            constraint=models.UniqueConstraint(fields=('ay', 'key'), name='sheet_node_ay_key_unique'),
        ),
        migrations.AddField(
            model_name='importedfigure',
            name='computation',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='imported_figures', to='computation.computation'),
        ),
        migrations.AddField(
            model_name='importedfigure',
            name='created_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='importedfigure',
            name='row',
            field=models.ForeignKey(help_text='The row the document was posted to; the figure goes when that row goes', on_delete=django.db.models.deletion.CASCADE, related_name='imported_figures', to='computation.computationrow'),
        ),
        migrations.AddField(
            model_name='importedfigure',
            name='sheet_node',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='computation.sheetnode'),
        ),
        migrations.AddField(
            model_name='importedfigure',
            name='updated_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.RemoveField(
            model_name='sheetnode',
            name='assessee_status',
        ),
        migrations.AddConstraint(
            model_name='importedfigure',
            constraint=models.UniqueConstraint(fields=('sheet_node', 'row'), name='imported_figure_unique'),
        ),
        migrations.RunPython(upper, lower),
    ]
