"""The firm's own rows on the lists of the salary form: added once, offered in every return of the firm from then on. Fully
taxable, so the group decided when the name is added is all the return needs to know."""
from __future__ import annotations

from django.db import IntegrityError, transaction

from apps.computation import picker_catalogue
from apps.core.exceptions import BusinessRuleError

from .models import GROUPS, SalaryRowName

SLOT = {"17(1)": "salary_detail.s17_1", "17(2)": "salary_detail.s17_2", "17(3)": "salary_detail.s17_3"}
LISTS = ("salary_detail.s17_1", "salary_detail.allowances", "salary_detail.s17_3", "salary_detail.s17_2")


def option(own: SalaryRowName) -> dict:
    """As the drop-down offers it. The row keeps the name, so it stays readable whatever becomes of the list."""
    return {"key": f"own:{own.pk}", "own": own.name, "label": own.name, "section": "", "note": "added by your firm, fully taxable", "node_type": "option",
            "schedule_code": None, "has_schedule": False, "regime_visibility": "both", "required_document_type": None, "unavailable": None, "offered": True}


def add(firm, name, group) -> SalaryRowName:
    name = " ".join(str(name or "").split())
    if not name:
        raise BusinessRuleError("Type the name of the row.")
    if len(name) > SalaryRowName._meta.get_field("name").max_length:
        raise BusinessRuleError(f"Keep the name within {SalaryRowName._meta.get_field('name').max_length} characters.")
    if group not in SLOT:
        raise BusinessRuleError(f"Choose the group: {', '.join(g for g, _ in GROUPS)}.")
    for slot in LISTS:
        title, options = picker_catalogue.SLOTS[slot]
        if any(label.lower() == name.lower() for _, label, _ in options):
            raise BusinessRuleError(f"'{name}' is on the list already, under {title}.")
    try:
        with transaction.atomic():
            return SalaryRowName.objects.create(firm=firm, name=name, group=group)
    except IntegrityError as exc:
        there = SalaryRowName.objects.get(firm=firm, name__iexact=name)
        raise BusinessRuleError(f"'{there.name}' was added earlier, under {there.group}. It is on that list.") from exc
