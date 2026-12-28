"""
The e-filing portal and TRACES, as far as the software deals with them.

  PortalCredential  a client's portal login. The password is stored encrypted; the key is not in the database
  CredentialUse     one line for every time a password was used: who, for which client, when and what for. Append-only
  PendingRequest    something asked of a portal that comes later (TRACES queues large Form 26AS requests, and makes the files
                    of a TDS return - tds_return - within a day)

A saved password never leaves the server. There is no field, serializer, export or admin page that returns it, not even
encrypted; vault.py is the only code that can decrypt it, and it writes the CredentialUse line first.
"""
from django.db import models
from django.utils import timezone

from apps.core.models import BaseModel, FirmScopedModel

SOURCES = [("26AS", "Form 26AS"), ("AIS", "AIS"), ("TIS", "TIS")]
OF_TDS = [("CONSO", "Consolidated file"), ("JUST", "Justification Report"), ("CERT", "TDS certificates")]  # asked for one TDS return


class PortalCredential(BaseModel):
    audit_exclude = ("sealed_password",)  # the change log says who saved it and when, never what

    client = models.OneToOneField("core.Client", on_delete=models.CASCADE, related_name="portal_credential")
    username = models.CharField(max_length=60)
    sealed_password = models.TextField(editable=False)

    def __str__(self):
        return f"Portal login of client {self.client_id}"


class CredentialUse(models.Model):
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="credential_uses")
    user = models.ForeignKey("core.User", null=True, on_delete=models.PROTECT, related_name="+", help_text="Blank: the scheduled check")
    purpose = models.CharField(max_length=200)
    timestamp = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-timestamp", "-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("The log of credential use is append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("The log of credential use is append-only.")


class PendingRequest(FirmScopedModel):
    STATUS = [("waiting", "Waiting for the portal"), ("ready", "Arrived - to be reviewed"), ("failed", "The portal refused it"), ("cancelled", "Cancelled"), ("done", "Downloaded")]
    source = models.CharField(max_length=10, choices=SOURCES + OF_TDS)
    client = models.ForeignKey("core.Client", on_delete=models.CASCADE, related_name="pending_requests")
    ay = models.CharField(max_length=7)
    submitted_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=10, choices=STATUS, default="waiting")
    reference = models.CharField(max_length=60, blank=True, default="", help_text="Request number given by the portal")
    by_hand = models.BooleanField(default=False, help_text="Asked for by a person on the portal; the software only keeps track of it")
    checked_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True, default="")
    staged = models.ForeignKey("imports.StagedImport", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    seen = models.BooleanField(default=False, help_text="The preparer has seen that it arrived")
    tds_return = models.ForeignKey("tds.TdsReturn", null=True, blank=True, on_delete=models.CASCADE, related_name="requests", help_text="Blank: a document of the income tax return")

    class Meta:
        ordering = ["-submitted_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["client", "ay", "source"], condition=models.Q(status="waiting", tds_return=None), name="one_open_request_per_document"),
                       models.UniqueConstraint(fields=["tds_return", "source"], condition=models.Q(status="waiting"), name="one_open_request_per_tds_return")]
