"""Names a firm adds to the lists of the salary form ("Add to list"). A row under such a name is fully taxable."""
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import BaseModel

GROUPS = [("17(1)", "Salary u/s 17(1)"), ("17(2)", "Perquisites u/s 17(2)"), ("17(3)", "Profit in lieu of salary u/s 17(3)")]


class SalaryRowName(BaseModel):
    firm = models.ForeignKey("core.Firm", on_delete=models.CASCADE, related_name="salary_row_names")
    group = models.CharField(max_length=5, choices=GROUPS)
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint("firm", Lower("name"), name="salary_row_name_once_per_firm")]

    def __str__(self):
        return f"{self.name}, {self.group}"
