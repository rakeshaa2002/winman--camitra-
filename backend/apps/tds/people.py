"""Deductees, employees and collectees: one record for each person, in every year and form of a client."""
from __future__ import annotations

from django.db.models import Q

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client

from . import fields, pan_check, rates
from .models import EMPLOYEE_TYPES, KINDS, PAN_GIVEN, PAN_MISSING, PAN_STATES, UNCHECKED, Deductee, PanFormRow, TdsDeduction, TdsReturn, locked_error
from .rights import masked

TEXTS = {"email": 75, "phone": 20, "address": 200, "country": 4, "tin": 25, "status_code": 2, "employee_id": 30, "designation": 40}
HIDDEN = "•"  # of a masked number: such a one is as it was
MOVED = ("deductions", "lower_certificates", "declarations", "certificates", "salaries", "pan_rows")


def as_json(p: Deductee, full: bool = False) -> dict:
    return {"id": p.id, "name": p.name, "pan": p.pan if full else masked(p.pan), "has_pan": bool(p.pan), "pan_state": p.pan_state, "pan_state_label": p.get_pan_state_display(), "kind": p.kind,
            "kind_label": p.get_kind_display(), "company": p.kind == "COMPANY", "senior": p.senior, "non_filer": p.non_filer, "check_state": p.check_state, "check_label": p.get_check_state_display(),
            "check_name": p.check_name, "checked_at": p.checked_at, "check_source": p.check_source, "employed_from": p.employed_from, "employed_to": p.employed_to, "employee_type": p.employee_type,
            **{f: getattr(p, f) for f in TEXTS}}


def save(client: Client, data: dict, p: Deductee | None = None) -> Deductee:
    """New or changed. A PAN that is not in data stays as it is: the screen shows it masked and never sends that back."""
    p = p or Deductee(client=client, firm=client.firm)
    was = (p.pan, p.name)
    if "name" in data:
        p.name = fields.text(data["name"], 75, "Name")
    if not p.name:
        raise BusinessRuleError("Enter the name.")
    if "pan" in data and HIDDEN not in str(data["pan"]):
        p.pan = fields.pan(data["pan"])
        p.pan_state = PAN_GIVEN if p.pan else data.get("pan_state") if data.get("pan_state") in dict(PAN_STATES) and data.get("pan_state") != PAN_GIVEN else PAN_MISSING
    elif data.get("pan_state") in dict(PAN_STATES) and not (data["pan_state"] == PAN_GIVEN and not p.pan):
        p.pan_state = data["pan_state"]
    if p.pan and p.pan != was[0]:
        p.check_state, p.check_name, p.checked_at, p.check_source = UNCHECKED, "", None, ""
    elif p.name != was[1]:
        pan_check.name_changed(p)
    if data.get("kind") in dict(KINDS):
        p.kind = data["kind"]
    if p.pan and (p.pan != was[0] or not p.kind) and not (p.kind == "COOP" and "kind" in data):
        p.kind = rates.kind_of(p.pan)  # the fourth letter knows it better; only a co-operative society has no letter of its own
    for f in ("senior", "non_filer"):
        if f in data:
            setattr(p, f, fields.yes(data[f]))
    for f, most in TEXTS.items():
        if f in data:
            setattr(p, f, fields.text(data[f], most, f.replace("_", " ").capitalize()))
    for f, label in (("employed_from", "Employed from"), ("employed_to", "Employed to")):
        if f in data:
            setattr(p, f, fields.date(data[f], label))
    if p.employed_from and p.employed_to and p.employed_to < p.employed_from:
        raise BusinessRuleError("Employed to: this is before the first day.")
    if data.get("employee_type") in ("", *dict(EMPLOYEE_TYPES)):
        p.employee_type = data["employee_type"]
        p.senior = p.employee_type in ("S", "V") if p.employee_type else p.senior
    if p.pan:
        same = Deductee.objects.filter(client=client, pan=p.pan).exclude(pk=p.pk).first()
        if same:
            raise BusinessRuleError(f"{same.name} has this PAN already. Join the two, or use that record.", code="same_pan", status_code=409, details={"same": same.id, "same_name": same.name, "id": p.pk})
    known = p.pk is not None
    p.save()
    if known and any(f in data for f in ("name", "employed_from", "employed_to", "employee_type")):
        from . import salary
        salary.person_changed(p)
    return p


def _filed(p: Deductee) -> bool:
    return TdsDeduction.objects.filter(deductee=p, ret__locked=True).exists() or PanFormRow.objects.filter(deductee=p, form__locked=True).exists()


def join(keep: Deductee, other: Deductee) -> Deductee:
    """Two records of one person become one: everything of the second goes over to the first."""
    if keep.client_id != other.client_id or keep.pk == other.pk:
        raise BusinessRuleError("Pick two different records of one client.")
    if keep.pan and other.pan and keep.pan != other.pan:
        raise BusinessRuleError("These two have different PANs, so they are two persons.")
    if _filed(other):
        if _filed(keep):
            raise BusinessRuleError("Both are in returns that are filed, so neither can be taken away.", code="locked", status_code=409)
        keep, other = other, keep
    pan, name = keep.pan or other.pan, keep.name
    both = set(keep.salaries.values_list("tan", "fy")) & set(other.salaries.values_list("tan", "fy"))
    if both:
        raise BusinessRuleError(f"Both have a salary for {', '.join(sorted(fy for _, fy in both))}. Take one of them out in the Salary tab first.", code="in_use", status_code=409)
    for relation in MOVED:
        for row in getattr(other, relation).all():
            row.deductee = keep
            row.save()
    for f in (*TEXTS, "employed_from", "employed_to", "employee_type", "kind"):
        if not getattr(keep, f):
            setattr(keep, f, getattr(other, f))
    keep.senior, other_pan = keep.senior or other.senior, other.pan
    other.delete()
    if pan and not keep.pan:
        keep.pan, keep.pan_state = other_pan, PAN_GIVEN
    keep.name = name
    keep.save()
    from . import salary
    salary.person_changed(keep)
    return keep


def remove(p: Deductee):
    if _filed(p):
        raise locked_error()
    if p.pan_rows.exists():
        raise BusinessRuleError(f"{p.name} is in a form by PAN. Take them out there first.", code="in_use", status_code=409)
    n = p.deductions.count()
    if n:
        raise BusinessRuleError(f"{p.name} has {n} deduction{'' if n == 1 else 's'}. Delete those first.", code="in_use", status_code=409)
    years = list(p.salaries.order_by("fy").values_list("fy", flat=True))
    if years:
        raise BusinessRuleError(f"{p.name} has a salary for {', '.join(years)}. Take it out in the Salary tab first.", code="in_use", status_code=409)
    for relation in ("lower_certificates", "declarations", "certificates"):
        if getattr(p, relation).exists():
            raise BusinessRuleError(f"{p.name} has a certificate or a declaration here. Delete that first.", code="in_use", status_code=409)
    p.delete()


def same_name(a: str, b: str) -> bool:
    """Whether two ways of writing a name are one name: capitals, dots, spaces and the order of the words do not count."""
    words = lambda t: sorted("".join(c if c.isalnum() else " " for c in t.lower()).split())
    return words(a) == words(b)


def find(client: Client, *, name: str = "", pan: str = "") -> Deductee | None:
    """By PAN; without one, by the same name if just one person has it."""
    if pan:
        return Deductee.objects.filter(client=client, pan=pan).first()
    same = list(Deductee.objects.filter(client=client, name__iexact=" ".join((name or "").split()))[:2])
    return same[0] if len(same) == 1 else None


def of_return(ret: TdsReturn):
    """Those a return can pick: everyone of the client who is in a return of this form already, and those who are in none yet."""
    return Deductee.objects.filter(client=ret.tan.client).filter(Q(deductions__ret__purpose=ret.purpose) | Q(deductions=None)).distinct()
