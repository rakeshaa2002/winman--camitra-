"""
Evidence and checks.

  Document          an uploaded file for a client and AY (staff upload, client portal or an import)
  DocumentRequest   a request to the client for a missing document, raised from a validation flag
  ValidationRule    the checks (SAL001 ...), seeded; severity and message live here, the test lives in code
  ValidationResult  a rule firing on a computation, linked to the rows it is about; resolved / acknowledged
"""
from django.db import models

from apps.core.models import BaseModel, FirmScopedModel

DOCUMENT_TYPES = [
    ("FORM_16", "Form 16"),
    ("RENT_RECEIPT", "Rent receipts"),
    ("RENT_AGREEMENT", "Rent agreement"),
    ("LANDLORD_PAN", "Landlord PAN"),
    ("BANK_INTEREST_CERTIFICATE", "Bank interest certificate"),
    ("LIC_PREMIUM_RECEIPT", "LIC premium receipt"),
    ("MEDICLAIM_RECEIPT", "Mediclaim receipt"),
    ("PF_STATEMENT", "PF statement"),
    ("LTA_TRAVEL_PROOF", "LTA travel proof"),
    ("GRATUITY_STATEMENT", "Gratuity statement"),
    ("HOME_LOAN_CERTIFICATE", "Home loan interest certificate"),
    ("FORM_10E", "Form 10E acknowledgement"),
    ("FORM_26AS", "Form 26AS"),
    ("AIS", "Annual Information Statement"),
    ("TIS", "Taxpayer Information Summary"),
    ("DONATION_RECEIPT", "Donation receipt (80G)"),
    ("ACKNOWLEDGEMENT", "Acknowledgement of the return"),
    ("INTIMATION", "Intimation or order"),
    ("OTHER", "Other"),
]
DOCUMENT_SOURCES = [("staff_upload", "Staff upload"), ("client_portal", "Client portal"), ("import", "Import")]
REQUEST_STATUS = [("pending", "Pending"), ("received", "Received"), ("waived", "Waived")]
SEVERITIES = [("error", "Error"), ("warning", "Warning"), ("info", "Info")]


def document_path(instance, filename):
    return f"documents/{instance.firm_id}/{instance.client_id}/{instance.ay}/{filename}"


class Document(FirmScopedModel):
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="documents")
    ay = models.CharField(max_length=7)
    document_type = models.CharField(max_length=40, choices=DOCUMENT_TYPES)
    file = models.FileField(upload_to=document_path, max_length=300)
    original_name = models.CharField(max_length=255, blank=True, default="")
    source = models.CharField(max_length=20, choices=DOCUMENT_SOURCES, default="staff_upload")
    sha256 = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]

    @property
    def uploaded_by(self):
        return self.created_by

    @property
    def uploaded_at(self):
        return self.created_at

    def __str__(self):
        return f"{self.get_document_type_display()}: {self.original_name}"


class DocumentRequest(FirmScopedModel):
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="document_requests")
    ay = models.CharField(max_length=7)
    document_type = models.CharField(max_length=40, choices=DOCUMENT_TYPES)
    computation = models.ForeignKey("computation.Computation", null=True, blank=True, on_delete=models.CASCADE, related_name="document_requests")
    sheet_node = models.ForeignKey("computation.SheetNode", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    row = models.ForeignKey("computation.ComputationRow", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    validation_result = models.ForeignKey("ValidationResult", null=True, blank=True, on_delete=models.SET_NULL, related_name="requests")
    status = models.CharField(max_length=10, choices=REQUEST_STATUS, default="pending")
    message = models.TextField(blank=True, default="")
    fulfilled_by = models.ForeignKey(Document, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    @property
    def requested_by(self):
        return self.created_by

    @property
    def requested_at(self):
        return self.created_at


class ValidationRule(BaseModel):
    code = models.CharField(max_length=10, unique=True)
    severity = models.CharField(max_length=8, choices=SEVERITIES)
    message_template = models.CharField(max_length=400)
    description = models.TextField(blank=True, default="")
    document_type = models.CharField(max_length=40, blank=True, default="", help_text="Document that would resolve it")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.severity}"


class ValidationResult(BaseModel):
    computation = models.ForeignKey("computation.Computation", on_delete=models.CASCADE, related_name="validation_results")
    rule = models.ForeignKey(ValidationRule, on_delete=models.PROTECT, related_name="results")
    fingerprint = models.CharField(max_length=200, help_text="Identifies this occurrence (rule + subject) across recalculations")
    message = models.TextField()
    affected = models.JSONField(default=list, blank=True, help_text="[{row_id, node_key, label}]")
    details = models.JSONField(default=dict, blank=True)
    resolved = models.BooleanField(default=False)
    resolved_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledgement_note = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["resolved", "rule__code"]
        constraints = [models.UniqueConstraint(fields=["computation", "fingerprint"], name="validation_result_fingerprint_unique")]

    def __str__(self):
        return f"{self.rule.code}: {self.message}"
