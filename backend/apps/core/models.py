"""
Firm, users, the client master and the audit log.

Every business model inherits BaseModel: created/updated timestamps and users, and an audit trail. Each save writes
one AuditLog row per changed field (old value, new value, user, time), so the software can always show who changed
a figure and when. AuditLog itself is append-only: the model refuses updates and deletes, and a PostgreSQL trigger
(migration 0002) refuses them at the database too.
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from . import statuses
from .context import get_current_user

AUDIT_SKIP = {"id", "created_at", "updated_at", "created_by", "updated_by"}


def _as_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, default=str)
    return str(value)


class BaseModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    updated_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    # Fields whose changes are not worth an audit row (derived caches). Subclasses may extend.
    audit_exclude: tuple[str, ...] = ()

    class Meta:
        abstract = True

    @classmethod
    def _audit_fields(cls) -> list[models.Field]:
        return [
            f for f in cls._meta.concrete_fields
            if f.name not in AUDIT_SKIP and f.name not in cls.audit_exclude
        ]

    def _audit_snapshot(self) -> dict:
        return {f.attname: getattr(self, f.attname) for f in self._audit_fields()}

    def save(self, *args, **kwargs):
        user = get_current_user()
        is_new = self._state.adding
        before: dict = {}
        if not is_new and self.pk is not None:
            attnames = [f.attname for f in self._audit_fields()]
            before = type(self).objects.filter(pk=self.pk).values(*attnames).first() or {}
            is_new = not before and not type(self).objects.filter(pk=self.pk).exists()
        if user is not None:
            if is_new and self.created_by_id is None:
                self.created_by = user
            self.updated_by = user
        super().save(*args, **kwargs)
        entries = self._audit_entries(before, is_new, user)
        if entries:
            AuditLog.objects.bulk_create(entries)

    @classmethod
    def add_together(cls, records: list) -> list:
        """Many new records at once, with the users and the log that save() gives each. A rule that a model keeps in its own
        save() is not asked here: whoever calls this has to have asked it."""
        user = get_current_user()
        for r in records:
            if user is not None:
                if r.created_by_id is None:
                    r.created_by = user
                r.updated_by = user
        cls.objects.bulk_create(records, batch_size=500)
        AuditLog.objects.bulk_create([e for r in records for e in r._audit_entries({}, True, user)], batch_size=1000)
        return records

    def _audit_entries(self, before: dict, is_new: bool, user) -> list:
        """One for each field that is not what it was."""
        entries = []
        for attname, new in self._audit_snapshot().items():
            old = before.get(attname) if not is_new else None
            if is_new and new in (None, "", {}, []):
                continue
            if not is_new and _as_text(old) == _as_text(new):
                continue
            entries.append(AuditLog(
                model=self._meta.label, record_id=str(self.pk), field=attname,
                old_value=_as_text(old), new_value=_as_text(new),
                action="create" if is_new else "update", user=user,
            ))
        return entries

    def delete(self, *args, **kwargs):
        AuditLog.objects.create(
            model=self._meta.label, record_id=str(self.pk), field="*",
            old_value=json.dumps({k: _as_text(v) for k, v in self._audit_snapshot().items()}),
            new_value=None, action="delete", user=get_current_user(),
        )
        return super().delete(*args, **kwargs)


class AuditLog(models.Model):
    """Append-only. Who changed which field of which record, from what to what, and when."""

    model = models.CharField(max_length=100, db_index=True)
    record_id = models.CharField(max_length=64, db_index=True)
    field = models.CharField(max_length=100)
    old_value = models.TextField(null=True, blank=True)
    new_value = models.TextField(null=True, blank=True)
    action = models.CharField(max_length=30, default="update")
    note = models.TextField(blank=True, default="")
    user = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-timestamp", "-id"]
        indexes = [models.Index(fields=["model", "record_id"]),
                   # which records a return is made of, those since deleted included (practice/changes.py)
                   models.Index(fields=["model", "new_value"], name="audit_of_a_return", condition=models.Q(field="computation_id"))]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("The audit log is append-only: entries cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("The audit log is append-only: entries cannot be deleted.")

    def __str__(self):
        return f"{self.model}#{self.record_id}.{self.field}: {self.old_value} -> {self.new_value}"


def audit_event(instance, action: str, note: str = "", field: str = "*", old=None, new=None):
    """A non-field event (acknowledged a warning, approved, posted an import...)."""
    AuditLog.objects.create(
        model=instance._meta.label, record_id=str(instance.pk), field=field,
        old_value=_as_text(old), new_value=_as_text(new), action=action, note=note,
        user=get_current_user(),
    )


class Firm(BaseModel):
    name = models.CharField(max_length=200)
    pan = models.CharField(max_length=10, blank=True, default="")
    address = models.TextField(blank=True, default="")
    contact_email = models.EmailField(blank=True, default="")
    contact_phone = models.CharField(max_length=20, blank=True, default="")

    def __str__(self):
        return self.name


class User(AbstractUser):
    ROLE_CHOICES = [("preparer", "Preparer"), ("reviewer", "Reviewer"), ("partner", "Partner"),
                    ("outside", "From outside the firm")]  # a client or an auditor: only the books he was added to, see permissions.py
    firm = models.ForeignKey(Firm, null=True, blank=True, on_delete=models.PROTECT, related_name="users")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="preparer")

    @property
    def can_approve(self) -> bool:
        return self.role in ("reviewer", "partner")


class FirmScopedModel(BaseModel):
    firm = models.ForeignKey(Firm, on_delete=models.PROTECT)

    class Meta:
        abstract = True


class ClientManager(models.Manager):
    """The clients of a firm. An employee whose salary stands in a TDS return is a record of the same kind, but no client: nothing
    that lists or finds clients finds them. The same holds for the deductor of a TDS file that has not been saved yet. Client.everyone
    has them all."""

    def get_queryset(self):
        return super().get_queryset().filter(employee_of=None, unsaved=False)


class Client(FirmScopedModel):
    RESIDENTIAL = [
        ("resident", "Resident (ROR)"),
        ("rnor", "Resident but Not Ordinarily Resident"),
        ("non_resident", "Non-Resident"),
    ]
    name = models.CharField(max_length=200)
    pan = models.CharField(max_length=10)
    assessee_status = models.CharField(max_length=20, choices=statuses.CHOICES, default=statuses.INDIVIDUAL)
    date_of_birth = models.DateField(help_text="Date of formation / incorporation when the assessee is not an individual")
    aadhaar_masked = models.CharField(max_length=20, blank=True, default="")
    residential_status = models.CharField(max_length=20, choices=RESIDENTIAL, default="resident")
    address = models.TextField(blank=True, default="")
    email = models.EmailField(blank=True, default="")
    mobile = models.CharField(max_length=15, blank=True, default="")
    bank_ifsc = models.CharField(max_length=11, blank=True, default="")
    bank_account = models.CharField(max_length=20, blank=True, default="")
    employee_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="employees",
                                    help_text="An employee of this client, for the salary in its TDS returns (tds/salary.py). Their PAN is not kept here")

    unsaved = models.BooleanField(default=False, help_text="Stands for the deductor of a new TDS file until it is saved for a client (tds/work/files.py)")

    objects = ClientManager()
    everyone = models.Manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["firm", "pan"], condition=models.Q(employee_of=None, unsaved=False) & ~models.Q(pan=""), name="client_pan_unique_per_firm")]
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.pan})"


class StoredFile(models.Model):
    """An uploaded file, on a server whose disk does not last (storage.py). Elsewhere files lie in the media folder."""

    name = models.CharField(max_length=300, unique=True)
    content = models.BinaryField()
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name
