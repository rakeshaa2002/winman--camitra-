"""
From a finished computation to a filed, processed and closed return.

  ItrForm        the return forms of an assessment year: who may use each, and the scope line printed on it
  ItrField       what a form asks beyond the computation, by assessment year and form (the ITR Info screen is drawn from it)
  ItrInfo        the answers of one return. Facts of one year: a client who was a director last year may not be this year
  Challan        tax to be paid, component by component, and the paid challan that came back
  Filing         how a return is verified, and the acknowledgement that came back
  EReturn        every e-return file made: when, by whom, and its fingerprint
  FilingStatus   what the department said about a filed return, one row per state; rows are added, never changed
  Intimation     an order on the return: s.143(1), s.154 or a defect notice u/s 139(9)
  PostFiling     whether the filed return is closed, by which route and why
  Alert          a sentence with a figure in it that someone has to see

A filed return is never changed, so everything that happens after filing is kept here and points at it.
"""
from django.db import models

from apps.core.models import BaseModel, FirmScopedModel

FIELD_TYPES = [("text", "Text"), ("date", "Date"), ("bool", "Yes / No"), ("select", "One of a list"), ("amount", "Amount"), ("rows", "Rows"),
               ("shown", "Shown, kept elsewhere")]
VERIFICATION = [("AADHAAR_OTP", "Aadhaar OTP"), ("DSC", "Digital signature (DSC)"), ("EVERIFY_LATER", "e-Verify later"), ("ITR_V", "Send the signed ITR-V")]
CHALLAN_KINDS = [("advance", "Advance tax"), ("self_assessment", "Self-assessment tax"), ("regular", "Tax on regular assessment (demand)")]
CHALLAN_STATUS = [("prepared", "To be paid"), ("paid", "Paid"), ("cancelled", "Cancelled")]
STATES = [
    ("filed", "Return filed"), ("pending_verification", "Pending for e-verification"), ("verified", "Return verified"),
    ("under_processing", "Under processing"), ("processed_nil", "Processed with no demand or refund"),
    ("processed_refund", "Processed with refund due"), ("processed_demand", "Processed with demand due"),
    ("refund_issued", "Refund issued"), ("refund_failed", "Refund failure"), ("demand_paid", "Demand paid"),
    ("defective", "Defective return - notice u/s 139(9)"), ("defect_answered", "Defect notice answered"),
    ("transferred_ao", "Transferred to the Assessing Officer"), ("invalid", "Treated as invalid"), ("discarded", "Discarded"),
]
STATUS_SOURCES = [("manual", "Entered"), ("portal", "Portal"), ("system", "By the software")]
ORDER_KINDS = [("143(1)", "Intimation u/s 143(1)"), ("154", "Rectification order u/s 154"), ("139(9)", "Defect notice u/s 139(9)")]


class ItrForm(BaseModel):
    ay = models.CharField(max_length=7)
    code = models.CharField(max_length=10)
    title = models.CharField(max_length=120)
    scope_line = models.CharField(max_length=300, help_text="Printed above the sheet: whom the form is for")
    statuses = models.JSONField(default=list)
    position = models.PositiveIntegerField(default=0)
    schema_file = models.CharField(max_length=80, blank=True, default="", help_text="The department's JSON schema, in apps/filing/data. Blank: this version makes no e-return for the form")
    form_code = models.CharField(max_length=20, blank=True, default="", help_text="Schema and form version, as the schema wants them")

    class Meta:
        ordering = ["ay", "position"]
        constraints = [models.UniqueConstraint(fields=["ay", "code"], name="itr_form_unique")]

    def __str__(self):
        return f"{self.code} A.Y. {self.ay}"


class ItrField(BaseModel):
    ay = models.CharField(max_length=7)
    form = models.CharField(max_length=10)
    key = models.CharField(max_length=40)
    group = models.CharField(max_length=60)
    section = models.CharField(max_length=80, blank=True, default="")
    label = models.CharField(max_length=200)
    kind = models.CharField(max_length=8, choices=FIELD_TYPES)
    options = models.JSONField(default=list, blank=True, help_text="[[value, label]] of a list; the columns of rows")
    required = models.BooleanField(default=False)
    help = models.CharField(max_length=300, blank=True, default="")
    statuses = models.JSONField(default=list, blank=True, help_text="Empty = every status")
    shown_if = models.CharField(max_length=40, blank=True, default="", help_text="Another yes/no field: shown when it is Yes; with a ! in front, when it is No")
    rules_out = models.JSONField(default=list, blank=True, help_text="Forms that cannot be used when the answer is Yes")
    path = models.CharField(max_length=160, blank=True, default="", help_text="Where the answer goes in the e-return")
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["ay", "form", "position"]
        constraints = [models.UniqueConstraint(fields=["ay", "form", "key"], name="itr_field_unique")]

    def __str__(self):
        return f"{self.form} {self.ay}: {self.label}"


class ItrInfo(BaseModel):
    computation = models.OneToOneField("computation.Computation", on_delete=models.CASCADE, related_name="itr_info")
    answers = models.JSONField(default=dict, blank=True)


class Filing(BaseModel):
    computation = models.OneToOneField("computation.Computation", on_delete=models.CASCADE, related_name="filing")
    verification = models.CharField(max_length=14, choices=VERIFICATION, blank=True, default="")
    verified_on = models.DateField(null=True, blank=True)
    ack_document = models.ForeignKey("documents.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="+")


class EReturn(BaseModel):
    computation = models.ForeignKey("computation.Computation", on_delete=models.CASCADE, related_name="ereturns")
    form = models.CharField(max_length=10)
    file_name = models.CharField(max_length=120)
    sha256 = models.CharField(max_length=64)
    verification = models.CharField(max_length=14, choices=VERIFICATION)
    figures = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at", "-id"]


class Intimation(BaseModel):
    computation = models.ForeignKey("computation.Computation", on_delete=models.PROTECT, related_name="intimations")
    kind = models.CharField(max_length=8, choices=ORDER_KINDS, default="143(1)")
    dated = models.DateField()
    reference = models.CharField(max_length=60, blank=True, default="", help_text="Document identification number")
    demand_reference = models.CharField(max_length=40, blank=True, default="", help_text="Demand reference number, needed to pay the demand")
    amount = models.DecimalField(max_digits=15, decimal_places=2, default=0, help_text="Tax demanded is positive, a refund is negative")
    parts = models.JSONField(default=dict, blank=True, help_text="Breakup of a demand, where the order gives one")
    document = models.ForeignKey("documents.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    respond_by = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["dated", "id"]


class Challan(BaseModel):
    computation = models.ForeignKey("computation.Computation", on_delete=models.PROTECT, related_name="challans")
    kind = models.CharField(max_length=16, choices=CHALLAN_KINDS)
    quarter = models.CharField(max_length=3, blank=True, default="", help_text="Advance tax: jun, sep, dec or mar")
    parts = models.JSONField(help_text="{component: rupees}: tax, surcharge, cess, 234A, 234B, 234C, 234F")
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    worked_to = models.DateField(null=True, blank=True, help_text="Interest is worked out up to this date of filing")
    demand = models.ForeignKey(Intimation, null=True, blank=True, on_delete=models.PROTECT, related_name="challans")
    status = models.CharField(max_length=10, choices=CHALLAN_STATUS, default="prepared")
    crn = models.CharField(max_length=20, blank=True, default="", help_text="Challan reference number the portal gave")
    bsr_code = models.CharField(max_length=7, blank=True, default="")
    deposited_on = models.DateField(null=True, blank=True)
    serial_no = models.CharField(max_length=5, blank=True, default="")
    paid_amount = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["computation", "bsr_code", "deposited_on", "serial_no"], condition=models.Q(status="paid"),
                                               name="challan_recorded_once")]


class FilingStatus(BaseModel):
    computation = models.ForeignKey("computation.Computation", on_delete=models.PROTECT, related_name="filing_statuses")
    state = models.CharField(max_length=20, choices=STATES)
    on = models.DateField()
    source = models.CharField(max_length=7, choices=STATUS_SOURCES, default="manual")
    note = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["on", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("The status history is added to, never changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("The status history is added to, never changed.")


class PostFiling(BaseModel):
    computation = models.OneToOneField("computation.Computation", on_delete=models.PROTECT, related_name="post_filing")
    closed = models.BooleanField(default=False)
    by_itself = models.BooleanField(default=False, help_text="Closed by the software: nothing was left to do")
    route = models.CharField(max_length=20, blank=True, default="")
    reason = models.TextField(blank=True, default="")
    closed_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    closed_at = models.DateTimeField(null=True, blank=True)
    remarks = models.CharField(max_length=300, blank=True, default="")


class Alert(FirmScopedModel):
    """What somebody has to act on: about the return of one client, or (without a computation) about TDS work, for one person."""
    computation = models.ForeignKey("computation.Computation", null=True, blank=True, on_delete=models.PROTECT, related_name="alerts")
    to_user = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    link = models.CharField(max_length=200, blank=True, default="", help_text="The page in CA Mitra where it is done")
    subject = models.CharField(max_length=80, help_text="What it is about; the same alert is raised once")
    text = models.CharField(max_length=400)
    act_by = models.DateField(null=True, blank=True)
    emailed_at = models.DateTimeField(null=True, blank=True)
    email_note = models.CharField(max_length=200, blank=True, default="")
    seen_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["computation", "subject"], name="alert_raised_once"),
                       models.UniqueConstraint(fields=["firm", "to_user", "subject"], condition=models.Q(computation__isnull=True), name="alert_once_for_a_person", nulls_distinct=False)]
