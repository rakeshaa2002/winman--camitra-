"""Part E of the brief of 27-12-2026: a note of the preparer on each row of the reconciliation."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("gst", "0013_sales_tables")]
    operations = [migrations.AddField(model_name="gstreconrow", name="remarks", field=models.CharField(blank=True, default="", help_text="A note of the preparer. It stays with the document, as the answer does", max_length=300))]
