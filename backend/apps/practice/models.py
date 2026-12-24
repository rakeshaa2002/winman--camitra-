"""
Running many returns through a few people: what is set for whom, where each return stands, and which option a client took.

  SettingValue  one setting at one scope: installation, firm, client or return (settings.py resolves them)
  ReturnPhase   the way of a return through the firm, phase by phase, each with its owner and the days it lasted (pipeline.py)
  RegimeOption  the option on the tax regime a return relies on: the form it was exercised with, and when (regime_option.py)
"""
from django.db import models

from apps.core.models import BaseModel
from apps.taxrules.models import REGIMES

SCOPES = [("installation", "Installation"), ("firm", "Firm"), ("client", "Client"), ("return", "Return")]
PHASES = [
    ("not_started", "Not started"), ("in_preparation", "In preparation"), ("awaiting_client", "Awaiting client"), ("ready_for_review", "Ready for review"),
    ("reviewed", "Reviewed"), ("filed", "Filed"), ("awaiting_verification", "Awaiting verification"), ("verified", "Verified"),
    ("processed", "Processed"), ("closed", "Closed"),
]
OPTION_STATES = [("in_force", "In force"), ("withdrawn", "Withdrawn")]


class SettingValue(BaseModel):
    scope = models.CharField(max_length=12, choices=SCOPES)
    firm = models.ForeignKey("core.Firm", null=True, blank=True, on_delete=models.CASCADE, related_name="settings")
    client = models.ForeignKey("core.Client", null=True, blank=True, on_delete=models.CASCADE, related_name="settings")
    computation = models.ForeignKey("computation.Computation", null=True, blank=True, on_delete=models.CASCADE, related_name="settings")
    key = models.CharField(max_length=40)
    value = models.CharField(max_length=40)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["scope", "firm", "client", "computation", "key"], name="setting_once_per_scope", nulls_distinct=False),
            models.CheckConstraint(name="setting_belongs_to_its_scope", condition=(
                models.Q(scope="installation", firm=None, client=None, computation=None) | models.Q(scope="firm", firm__isnull=False, client=None, computation=None)
                | models.Q(scope="client", firm=None, client__isnull=False, computation=None) | models.Q(scope="return", firm=None, client=None, computation__isnull=False))),
        ]

    def __str__(self):
        return f"{self.scope}: {self.key} = {self.value}"


class ReturnPhase(BaseModel):
    """One stay of a return in one phase. The row without left_at is where it is now."""
    computation = models.ForeignKey("computation.Computation", on_delete=models.CASCADE, related_name="phases")
    phase = models.CharField(max_length=22, choices=PHASES)
    owner = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    entered_at = models.DateTimeField()
    left_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True, default="", help_text="Awaiting client: what is waited for")
    form = models.CharField(max_length=10, blank=True, default="", help_text="The return form when it was last worked on; for the filter only")

    audit_exclude = ("form",)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["computation"], condition=models.Q(left_at=None), name="one_present_phase")]

    def __str__(self):
        return f"{self.computation_id}: {self.phase} since {self.entered_at:%d-%m-%Y}"


class RegimeOption(BaseModel):
    computation = models.OneToOneField("computation.Computation", on_delete=models.CASCADE, related_name="regime_option")
    regime = models.CharField(max_length=10, choices=REGIMES)
    state = models.CharField(max_length=10, choices=OPTION_STATES, default="in_force")
    form = models.CharField(max_length=10)
    exercised_on = models.DateField(null=True, blank=True)
    ack_no = models.CharField(max_length=20, blank=True, default="")
    from_ay = models.CharField(max_length=7, help_text="Assessment year for which the option was exercised")
    withdrawn_ay = models.CharField(max_length=7, blank=True, default="")

    def __str__(self):
        return f"{self.regime} by Form {self.form}, A.Y. {self.from_ay} ({self.state})"
