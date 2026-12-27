"""
Rates, limits and dates on the screen of the firm's administrator: seen with their source, changed, and confirmed by a CA.

The common rows are never touched. Who changes or confirms one gets a copy for the firm, and that copy counts from then on (law.rows).
"""
from __future__ import annotations

import datetime as dt

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.gst.periods import Period

from . import fields, law
from .models import LIMITS, PAYEES, QUARTERLY, PURPOSES, TdsDueDate, TdsParam, TdsRule

TABLES = {"rules": TdsRule, "params": TdsParam, "dues": TdsDueDate}
CHANGES = {
    "rules": {"code": "text", "rate": "rate", "limit_type": "choice", "single_limit": "money", "limit": "money", "limit_included": "yes", "no_pan_rate": "rate", "declaration_allowed": "yes", "nature": "text", "short": "text",
              "payer_condition": "text", "source": "text", "valid_from": "date", "valid_to": "date"},
    "params": {"value": "number", "description": "text", "source": "text", "valid_from": "date", "valid_to": "date"},
    "dues": {"months_later": "small", "day": "small", "days_later": "small", "date": "date", "only_for": "date", "description": "text", "source": "text", "valid_from": "date", "valid_to": "date"},
}
SIZES = {"code": 6, "nature": 300, "short": 80, "payer_condition": 200, "source": 300, "description": 200}
TO_CONFIRM = "CA to confirm"


def _model(kind: str):
    if kind not in TABLES:
        raise BusinessRuleError("There is no such table.", status_code=404)
    return TABLES[kind]


def as_json(kind: str, r) -> dict:
    out = {"id": r.id, "own": r.firm_id is not None, "valid_from": r.valid_from, "valid_to": r.valid_to, "source": r.source, "ca_confirmed": r.ca_confirmed, "confirmed_by": str(r.confirmed_by or ""), "confirmed_at": r.confirmed_at,
           "state": f"Confirmed by {r.confirmed_by}" if r.ca_confirmed else TO_CONFIRM}
    if kind == "rules":
        out.update({"law": r.law, "code": r.code, "section": r.section, "table_ref": r.table_ref, "old_section": r.old_section, "nature": r.nature, "short": r.short, "payee": r.payee, "payee_label": r.get_payee_display(), "payer_condition": r.payer_condition,
                    "rate": r.rate, "limit_type": r.limit_type, "limit_type_label": r.get_limit_type_display(), "single_limit": r.single_limit, "limit": r.limit, "limit_included": r.limit_included, "no_pan_rate": r.no_pan_rate,
                    "declaration_allowed": r.declaration_allowed, "forms": r.forms, "missing": "Code to be loaded" if not r.code else "Rate to be entered" if r.rate is None else ""})
    elif kind == "params":
        out.update({"parameter": r.parameter, "option": r.option, "value": r.value.normalize(), "unit": r.unit, "description": r.description})
    else:
        out.update({"what": r.what, "what_label": r.get_what_display(), "purpose": r.purpose, "purpose_label": dict(PURPOSES).get(r.purpose, "Every form"), "group": r.group, "quarter": r.quarter, "month": r.month, "months_later": r.months_later,
                    "day": r.day, "days_later": r.days_later, "after": r.after, "only_for": r.only_for, "date": r.date, "description": r.description})
    return out


def listed(firm_id, fy: str) -> dict:
    """What holds in the year. A row that ends or begins within it is there too."""
    year = Period.year(fy)

    def in_year(r):
        return r.valid_from <= year.end and (r.valid_to is None or r.valid_to >= year.start)
    act = law.of_year(fy)
    out = {}
    for kind, model in TABLES.items():
        rows = [r for r in law.rows(model, firm_id) if in_year(r) and (kind != "rules" or r.law == act.code)]
        if kind == "rules":
            rows.sort(key=lambda r: (QUARTERLY_ORDER.get((r.forms or [""])[0], 9), r.code or "~", r.section, r.id))
        elif kind == "dues":
            rows.sort(key=lambda r: (r.what, r.purpose, r.quarter, r.month, r.valid_from))
        else:
            rows.sort(key=lambda r: (r.parameter, r.option, r.valid_from))
        out[kind] = [as_json(kind, r) for r in rows]
    every = [r for rows in out.values() for r in rows]
    return {"fy": fy, "act": act.name, "words": act.words, **out, "to_confirm": sum(not r["ca_confirmed"] for r in every), "count": len(every), "limit_types": [{"value": k, "label": v} for k, v in LIMITS],
            "payees": [{"value": k, "label": v} for k, v in PAYEES], "forms": [{"value": p, "label": f"{law.form_of_year(p, fy).number}, {law.form_of_year(p, fy).title}"} for p, _ in QUARTERLY]}


QUARTERLY_ORDER = {p: n for n, (p, _) in enumerate(QUARTERLY)}


def _row(kind: str, firm, pk):
    row = _model(kind).objects.filter(pk=pk, firm__in=[firm.pk]).first() or _model(kind).objects.filter(pk=pk, firm=None).first()
    if row is None:
        raise BusinessRuleError("This row is not here any more.", status_code=404)
    return row


def _own(row, firm):
    """The firm's copy of a common row."""
    if row.firm_id:
        return row
    held = next((r for r in type(row).objects.filter(firm=firm, valid_from=row.valid_from) if r.key == row.key), None)
    if held:
        return held
    copy = type(row)(**{f.attname: getattr(row, f.attname) for f in row._meta.concrete_fields if f.name not in ("id", "created_at", "updated_at", "created_by", "updated_by")})
    copy.firm = firm
    return copy


def _read(kind: str, data: dict) -> dict:
    out = {}
    for f, how in CHANGES[kind].items():
        if f not in data:
            continue
        v, label = data[f], f.replace("_", " ").capitalize()
        if how == "rate":
            out[f] = fields.rate(v, label)
        elif how == "money":
            out[f] = fields.amount(v, label, empty=None)
        elif how == "number":
            out[f] = fields.amount(v, label, empty=None)
            if out[f] is None:
                raise BusinessRuleError(f"{label} is missing.")
        elif how == "small":
            n = fields.amount(v, label)
            if n != int(n) or n > 366:
                raise BusinessRuleError(f"{label}: enter a number of days or months.")
            out[f] = int(n)
        elif how == "yes":
            out[f] = fields.yes(v)
        elif how == "date":
            out[f] = fields.date(v, label, needed=f == "valid_from")
        elif how == "choice":
            if v not in dict(LIMITS):
                raise BusinessRuleError(f"{label}: pick one from the list.")
            out[f] = v
        else:
            out[f] = fields.text(v, SIZES[f], label)
    return out


def _sound(row):
    if row.valid_to and row.valid_to < row.valid_from:
        raise BusinessRuleError("The last day is before the first day.")
    if isinstance(row, TdsRule):
        if row.limit_type != "NIL" and row.limit is None:
            raise BusinessRuleError("This kind of limit needs an amount.")
        if row.limit_type == "SINGLE_OR_TOTAL" and row.single_limit is None:
            raise BusinessRuleError("Enter the limit for a single payment too.")
        if not row.short or not row.section:
            raise BusinessRuleError("Enter the section and what the payment is for.")


@transaction.atomic
def change(kind: str, firm, pk, data: dict, user):
    """from_day: the change holds from that day on, and what is there now ends the day before. Without it the row itself is corrected."""
    row = _own(_row(kind, firm, pk), firm)
    values = _read(kind, data)
    since = fields.date(data.get("from_day"), "From")
    if since:
        if not row.valid_from < since:
            raise BusinessRuleError(f"This row holds from {row.valid_from:%d-%m-%Y}. The change has to begin after that day.")
        ends, row.valid_to = row.valid_to, since - dt.timedelta(days=1)
        row.save()
        row = _own_new(row, since, ends)
        values.pop("valid_from", None)
        values.pop("valid_to", None)
    changed = [f for f, v in values.items() if getattr(row, f) != v]
    for f in changed:
        setattr(row, f, values[f])
    if changed or since:
        row.ca_confirmed, row.confirmed_by, row.confirmed_at = False, None, None
    _sound(row)
    if row.pk is None or changed or since:
        row.save()
    if fields.yes(data.get("confirm")):
        confirm(kind, firm, [row.pk], user)
        row.refresh_from_db()
    return row


def _own_new(row, since, ends):
    copy = type(row)(**{f.attname: getattr(row, f.attname) for f in row._meta.concrete_fields if f.name not in ("id", "created_at", "updated_at", "created_by", "updated_by")})
    copy.valid_from, copy.valid_to = since, ends
    return copy


@transaction.atomic
def add(kind: str, firm, data: dict, user):
    """A rate or a due date that is not there at all: a section without a row, an extension of one period."""
    model = _model(kind)
    if kind == "params":
        raise BusinessRuleError("New figures of this kind come with the software. Change the ones that are there.")
    row = model(firm=firm)
    if kind == "rules":
        fy_law = law.on(fields.date(data.get("valid_from"), "Valid from", needed=True))
        row.law, row.section, row.table_ref, row.old_section = fy_law.code, fields.text(data.get("section"), 20, "Section"), fields.text(data.get("table_ref"), 60, "Table"), fields.text(data.get("old_section"), 20, "Old section")
        row.payee = data.get("payee") if data.get("payee") in dict(PAYEES) else "ANY"
        row.forms = [f for f in data.get("forms") or [] if f in dict(PURPOSES)]
        if not row.forms:
            raise BusinessRuleError("Pick the form it is reported in.")
    else:
        row.what = data.get("what") if data.get("what") in dict(TdsDueDate.WHAT) else TdsDueDate.STATEMENT
        row.purpose = data.get("purpose") if data.get("purpose") in dict(PURPOSES) else ""
        row.group = "GOVT" if data.get("group") == "GOVT" else ""
        for f in ("quarter", "month"):
            setattr(row, f, int(fields.amount(data.get(f), f.capitalize())))
    for f, v in _read(kind, data).items():
        setattr(row, f, v)
    if kind == "dues" and row.only_for and not row.date:
        raise BusinessRuleError("Enter the extended date.")
    _sound(row)
    if any(r.key == row.key for r in law.rows(model, firm.pk)):
        raise BusinessRuleError("There is such a row already. Change that one.", code="twice", status_code=409)
    row.save()
    return row


@transaction.atomic
def confirm(kind: str, firm, ids: list, user) -> int:
    """The user says: a Chartered Accountant has checked these. It is kept with name and time."""
    n = 0
    for pk in ids:
        row = _own(_row(kind, firm, pk), firm)
        if row.ca_confirmed:
            continue
        row.ca_confirmed, row.confirmed_by, row.confirmed_at = True, user, timezone.now()
        row.save()
        audit_event(row, "confirmed", "Confirmed as checked by a Chartered Accountant")
        n += 1
    return n


@transaction.atomic
def give_back(kind: str, firm, pk):
    """The firm's own copy goes; the common row counts again."""
    row = _row(kind, firm, pk)
    if not row.firm_id:
        raise BusinessRuleError("This is the common row already.")
    row.delete()


__all__ = ["add", "as_json", "change", "confirm", "give_back", "listed"]
