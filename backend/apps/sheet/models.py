"""
The computation sheet of the five statuses (individual, HUF, firm or LLP, domestic company, foreign company).

A row is a code of the year's list (rules/<A.Y.>/items.js, "sal.basic") with everything typed in its boxes. Nothing worked out
is stored: the figures come from the year's rules each time (rules.py). A row that the status or the regime does not allow is
kept as it is and counted as 0.
"""
from django.db import models

from apps.computation.models import refuse_if_filed
from apps.core.models import BaseModel


class OfAReturn(BaseModel):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        refuse_if_filed(self.computation_id)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        refuse_if_filed(self.computation_id)
        return super().delete(*args, **kwargs)


class ItemSheet(OfAReturn):
    computation = models.OneToOneField("computation.Computation", on_delete=models.CASCADE, related_name="item_sheet")
    choices = models.JSONField(default=dict, blank=True, help_text="What the head of the sheet asks: employer, tax option, turnover, office in India, country, due date")
    carried = models.JSONField(default=dict, blank=True, help_text="What was taken over from the earlier sheet, and what could not be")

    form16 = models.JSONField(default=dict, blank=True, help_text='The Form 16s read into this return: {"f16:<TAN>": {employer, report, form}}')

    audit_exclude = ("carried", "form16")

    def __str__(self):
        return f"Sheet of return {self.computation_id}"


class ItemRow(OfAReturn):
    OLD, F26AS = "OLD", "26AS"
    computation = models.ForeignKey("computation.Computation", on_delete=models.CASCADE, related_name="item_rows")
    code = models.CharField(max_length=40)
    boxes = models.JSONField(default=dict, blank=True)
    position = models.PositiveIntegerField(default=0)
    source = models.CharField(max_length=255, blank=True, default="", help_text='Blank = typed. "OLD" = from the earlier sheet, "26AS", "f16:<TAN>" = Form 16')

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"{self.computation_id}:{self.code}"


class DocumentAnswer(OfAReturn):
    ANSWERS = [("yes", "Received or filed"), ("no", "Not needed")]  # no answer = pending
    computation = models.ForeignKey("computation.Computation", on_delete=models.CASCADE, related_name="document_answers")
    code = models.CharField(max_length=20)
    answer = models.CharField(max_length=3, choices=ANSWERS)
    document = models.ForeignKey("documents.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["computation", "code"], name="document_answer_unique")]

    def __str__(self):
        return f"{self.computation_id}:{self.code}={self.answer}"
