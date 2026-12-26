"""
ITR Info: what the form asks and the computation does not hold. The questions come from the table itr_field for the year and
the form of the return; the answers belong to one return. Until someone answers, a field shows what the client master says.

A yes/no that rules out a form changes which form the return goes on, so it is locked with the figures once the return is
approved. The rest (address, bank account, person verifying) can be completed until the return is filed.
"""
from __future__ import annotations

import datetime as dt
from copy import deepcopy
from decimal import Decimal

from apps.core import statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.reading import law, once
from apps.core.validators import normalise_pan
from apps.computation.schedule_registry import to_decimal

from .models import ItrField, ItrForm, ItrInfo

CAPITALS = {"pan", "ifsc"}
CARRIED = "_carried"  # beside the answers: which of them came from last year's return
RETURN_TYPES = {"139(1)": "Original", "139(4)": "Original (belated)", "139(5)": "Revised", "139(8A)": "Updated", "154_CPC": "Rectification", "154_AO": "Rectification",
                "DISCARDED": "Discarded"}


def fields_of(ay: str, form: str, status: str) -> list[ItrField]:
    return [f for f in ItrField.objects.filter(ay=ay, form=form) if not f.statuses or status in f.statuses]


def from_client(client, status: str = "") -> dict:
    """The client master's answers, used until the return has its own. `status`: that of the return, where it was filed
    before the client's status changed."""
    status = status or client.assessee_status
    words = client.name.split()
    person = status == statuses.INDIVIDUAL
    mobile = "".join(c for c in client.mobile if c.isdigit())
    out = {"mobile": mobile[-10:] if len(mobile) > 10 else mobile, "email": client.email,
           "capacity": statuses.TABLE[status].capacity}
    if person:
        out |= {"first_name": words[0] if len(words) > 1 else "", "middle_name": " ".join(words[1:-1]), "last_name": words[-1] if words else "",
                "verifier_name": client.name, "verifier_pan": client.pan}
    if client.bank_account:
        out["banks"] = [{"ifsc": client.bank_ifsc, "bank": "", "account": client.bank_account, "type": "SB", "refund": True}]
    return out


def answers(comp) -> dict:
    """Every answer of the return as it stands: its own, over what the client master says."""
    own = once(("answers", comp.pk), lambda: ItrInfo.objects.filter(computation=comp).values_list("answers", flat=True).first())
    return {**from_client(comp.client, comp.assessee_status), **deepcopy(own or {})}


def _questions(ay: str) -> list[ItrField]:
    """The questions answered Yes or No, of every form."""
    return law(("yes or no", ay), lambda: list(ItrField.objects.filter(ay=ay, kind="bool")))


def ruled_out(comp, form: str, given: dict | None = None) -> list[str]:
    """The questions answered Yes that rule `form` out."""
    given = answers(comp) if given is None else given
    seen = {}
    for f in _questions(comp.ay):
        if form in f.rules_out and given.get(f.key) is True and (not f.statuses or comp.assessee_status in f.statuses):
            seen[f.key] = f.label
    return list(seen.values())


def deciding(comp) -> list[ItrField]:
    """The yes/no facts that decide the form, for this status: each once, whichever form asks it."""
    out = {}
    for f in sorted(_questions(comp.ay), key=lambda f: f.position):
        if f.rules_out and (not f.statuses or comp.assessee_status in f.statuses):
            out.setdefault(f.key, f)
    return list(out.values())


def shown_values(comp) -> dict:
    """Facts kept elsewhere: the client master and the header of the return."""
    c = comp.client
    return {"pan": c.pan, "name": c.name, "dob": f"{c.date_of_birth:%d-%m-%Y}", "aadhaar": c.aadhaar_masked or "Not entered", "residence": c.get_residential_status_display(),
            "filing_section": comp.get_filing_section_display(), "return_type": RETURN_TYPES[comp.filing_section],
            "original_date": f"{comp.original_filing_date:%d-%m-%Y}" if comp.original_filing_date else "", "original_ack": comp.original_ack_no}


def payload(comp, form: str) -> dict:
    from apps.computation.labels import Labels
    from apps.taxrules.services import rule_set
    row = ItrForm.objects.filter(ay=comp.ay, code=form).first()
    words = Labels(rule_set(comp.ay, comp.assessee_status), comp.filing_regime)
    given, shown = answers(comp), shown_values(comp)
    from_last_year = carried(comp)
    own = set((ItrInfo.objects.filter(computation=comp).values_list("answers", flat=True).first() or {}))
    groups: dict = {}
    for f in fields_of(comp.ay, form, comp.assessee_status):
        groups.setdefault(f.group, {}).setdefault(f.section, []).append({
            "key": f.key, "label": f.label, "kind": f.kind, "options": f.options, "required": f.required, "help": f.help, "shown_if": f.shown_if, "rules_out": f.rules_out,
            "value": shown.get(f.key, "") if f.kind == "shown" else given.get(f.key), "from_client": f.key in given and f.key not in own, "from_ay": from_last_year["ay"] if f.key in from_last_year.get("keys", ()) else None,
            "locked": comp.status == "filed" or bool(f.rules_out) and comp.is_locked})
    return {"computation_id": comp.id, "ay": comp.ay, "form": form, "title": row.title if row else "", "scope_line": words.fill(row.scope_line) if row else "", "locked": comp.status == "filed", "carried": from_last_year or None,
            "groups": [{"title": g, "sections": [{"title": s, "fields": fs} for s, fs in sections.items()]} for g, sections in groups.items()]}


def _clean(f: ItrField, value):
    if f.kind == "bool":
        if value not in (True, False, None):
            raise BusinessRuleError(f"{f.label}: answer Yes or No.")
        return value
    if f.kind == "select":
        if value not in (None, "", *[o[0] for o in f.options]):
            raise BusinessRuleError(f"{f.label}: '{value}' is not in the list.")
        return value or ""
    if f.kind == "rows":
        if not isinstance(value, list):
            raise BusinessRuleError(f"{f.label}: expected rows.")
        rows = [{c[0]: _cell(c, (r or {}).get(c[0])) for c in f.options} for r in value]
        return [r for r in rows if any(v for k, v in r.items() if k not in ("type", "form", "refund"))]
    return _cell([f.key, f.label, f.kind], value)


def _cell(column, value):
    key, label, kind = column[:3]
    if kind == "bool":
        return value is True
    if kind == "amount":
        amount = to_decimal(value, label)
        return format(amount.quantize(Decimal(1)), "f") if amount else ""
    if kind == "date":
        try:
            return dt.date.fromisoformat(str(value)).isoformat() if value else ""
        except ValueError as exc:
            raise BusinessRuleError(f"{label}: '{value}' is not a date.") from exc
    text = str(value or "").strip()
    return normalise_pan(text) if key.endswith("pan") else text.upper() if key in CAPITALS else text[:300]


def save(comp, form: str, changes: dict) -> ItrInfo:
    """Stores the answers that changed. The rest keep following the client master."""
    if comp.status == "filed":
        raise BusinessRuleError("A filed return cannot be changed. Create a revised, updated or rectified return instead.", code="filed")
    asked = {f.key: f for f in ItrField.objects.filter(ay=comp.ay) if not f.statuses or comp.assessee_status in f.statuses}
    asked |= {f.key: f for f in fields_of(comp.ay, form, comp.assessee_status)}
    info, _ = ItrInfo.objects.get_or_create(computation=comp)
    new = dict(info.answers)
    for key, value in changes.items():
        f = asked.get(key)
        if f is None or f.kind == "shown":
            raise BusinessRuleError(f"'{key}' is not a question of this return.")
        value = _clean(f, value)
        if f.rules_out and comp.is_locked and value != new.get(key):
            raise BusinessRuleError(f"'{f.label}' decides the return form. Move the computation back to draft to change it.", code="locked")
        new[key] = value
        if CARRIED in new:  # answered again, for this year
            new[CARRIED] = {**new[CARRIED], "keys": [k for k in new[CARRIED]["keys"] if k != key]}
    info.answers = new
    info.save()
    return info


def take_over(comp, given: dict, ay: str, flags: list[str]):
    """Answers of last year's return. The flags among them are facts of one year, so they are asked about until confirmed."""
    asked = {f.key: f for f in ItrField.objects.filter(ay=comp.ay) if not f.statuses or comp.assessee_status in f.statuses}
    row, _ = ItrInfo.objects.get_or_create(computation=comp)
    row.answers = {**row.answers, **{k: v for k, v in given.items() if k in asked}, CARRIED: {"ay": ay, "keys": [k for k in flags if k in asked]}}
    row.save()


def carried(comp) -> dict:
    """{"ay", "keys"} of the flags that still are last year's answers."""
    row = ItrInfo.objects.filter(computation=comp).first()
    found = row.answers.get(CARRIED) if row else None
    return found if found and found["keys"] else {}


def confirm_carried(comp):
    """The client has confirmed them for this year."""
    if comp.status == "filed":
        raise BusinessRuleError("A filed return cannot be changed. Create a revised, updated or rectified return instead.", code="filed")
    row = ItrInfo.objects.filter(computation=comp).first()
    if row is not None and row.answers.pop(CARRIED, None):
        row.save()


def freeze(comp):
    """At filing: the return keeps the answers it was filed with, whatever the client master says later."""
    ItrInfo.objects.update_or_create(computation=comp, defaults={"answers": answers(comp)})


def copy(source, target):
    """A correction starts from the answers of the return it corrects."""
    ItrInfo.objects.create(computation=target, answers=answers(source))


def status_changed(comp, before: str):
    """The client's status was corrected. What the return only repeats from the client master (who signs, and as what) is
    taken from there again, because the master says something else of the new status. What a person answered is kept."""
    row = ItrInfo.objects.filter(computation=comp).first()
    if row is not None:
        row.answers = beyond_the_master(comp.client, before, row.answers)
        row.save()


def beyond_the_master(client, status: str, given: dict) -> dict:
    """The answers that do not just repeat what the client master says for that status."""
    master = from_client(client, status)
    return {k: v for k, v in given.items() if k not in master or v != master[k]}
