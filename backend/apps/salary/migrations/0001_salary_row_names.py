import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("core", "0006_more_statuses"),
    ]

    operations = [
        migrations.CreateModel(
            name="SalaryRowName",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("group", models.CharField(choices=[("17(1)", "Salary u/s 17(1)"), ("17(2)", "Perquisites u/s 17(2)"), ("17(3)", "Profit in lieu of salary u/s 17(3)")], max_length=5)),
                ("name", models.CharField(max_length=80)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("firm", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="salary_row_names", to="core.firm")),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["name"],
                "constraints": [models.UniqueConstraint(models.F("firm"), django.db.models.functions.text.Lower("name"), name="salary_row_name_once_per_firm")],
            },
        ),
    ]
