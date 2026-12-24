"""
What the buttons beside the errors do (documents/entries.py makes them). Each goes through the same functions as the change
made by hand, so the same rules hold and the change log keeps every figure that goes.
"""
from __future__ import annotations

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.salary import routes

from . import schedule_registry, services
from .models import ComputationRow, ScheduleData


def _own_row(comp, row_id) -> ComputationRow:
    row = ComputationRow.objects.select_related("sheet_node", "parent_row").filter(computation=comp, pk=row_id or 0).first()
    if row is None:
        raise BusinessRuleError("That row no longer exists. Reload the sheet.")
    return row


def delete_rows(comp, row_ids: list):
    for row_id in row_ids:
        services.delete_row(comp, _own_row(comp, row_id).pk)


def drop_line(comp, row_id, where: list, kind: str):
    """Takes one picked row out of a form. where: (block, position, block, position, ...), down to the row."""
    row = _own_row(comp, row_id)
    sd = ScheduleData.objects.filter(row=row).first()
    data = schedule_registry.get(sd.schedule_code).to_json(schedule_registry.get(sd.schedule_code).clean(sd.data)) if sd else {}
    form, (*path, block, n) = data, where
    try:
        for name, at in zip(path[::2], path[1::2]):
            form = form[name][at]["detail"]
        assert form[block][n]["kind"] == kind
    except (LookupError, TypeError, AssertionError) as exc:
        raise BusinessRuleError("That row has changed since. Reload the sheet.") from exc
    del form[block][n]
    services.save_schedule(comp, row, data, source=row.source)


def clear_form(comp, row_id):
    """A row that is always on the sheet goes back to blank, with everything behind its "..."."""
    row = _own_row(comp, row_id)
    for sd in ScheduleData.objects.filter(row=row):
        sd.delete()
    if row.value is not None:
        row.value = None
        row.save()


def regime(comp, regime: str):
    services.set_regime(comp, regime)
    comp.save()


FIXES = {
    "delete_rows": delete_rows, "drop_line": drop_line, "clear_form": clear_form, "regime": regime,
    "keep_route": routes.keep, "different_months": routes.different_months, "move_form16": routes.move_form16,
}


@transaction.atomic
def apply(comp, name: str, args: dict):
    services._assert_editable(comp)
    if name not in FIXES or not isinstance(args, dict):
        raise BusinessRuleError(f"Unknown correction '{name}'.")
    try:
        FIXES[name](comp, **args)
    except TypeError as exc:  # something is missing in what was sent, or too much
        raise BusinessRuleError(f"The correction '{name}' was sent without what it needs.") from exc
