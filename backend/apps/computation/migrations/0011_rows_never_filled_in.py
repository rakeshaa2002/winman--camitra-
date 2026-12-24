"""
Rows that somebody picked, or an earlier version added by itself, and that nobody ever filled in: no amount, no details,
no document. This migration deletes them, but only after the list was seen and approved.

  migrate computation                              prints the list and stops. Nothing is deleted.
  CAMITRA_DELETE_ROWS=24,27  migrate computation   deletes these rows of the list and keeps the others
  CAMITRA_DELETE_ROWS=none   migrate computation   keeps them all; the question is not asked again

Only drafts are looked at. A 0 that somebody typed is an answer, and a self-occupied house needs no figure: both stay.
A database that has no such row passes without a question.
"""
import json
import os

from django.core.management.base import CommandError
from django.db import migrations

APPROVED = "CAMITRA_DELETE_ROWS"
NEEDS_NO_FIGURE = {"sop"}


def says_something(v) -> bool:
    """Is there anything in what was saved behind a row besides blanks and zeros?"""
    if isinstance(v, dict):
        return any(says_something(x) for x in v.values())
    if isinstance(v, list):
        return any(says_something(x) for x in v)
    if isinstance(v, str):
        try:
            return float(v) != 0
        except ValueError:
            return bool(v.strip())
    return bool(v)


def never_filled_in(apps) -> list:
    rows = list(apps.get_model("computation", "ComputationRow").objects.filter(computation__status="draft")
                .select_related("sheet_node", "computation__client", "parent_row").order_by("computation_id", "id"))
    forms = dict(apps.get_model("computation", "ScheduleData").objects.values_list("row_id", "data"))
    empty = lambda r: r.value is None and not (r.document_id or r.reviewed or r.description or says_something(r.meta) or says_something(forms.get(r.id)))
    under = {}
    for r in rows:
        under.setdefault(r.parent_row_id, []).append(r)
    found = [r for r in rows if r.sheet_node.is_insertable and r.sheet_node.key not in NEEDS_NO_FIGURE and empty(r) and all(empty(c) and not c.value for c in under.get(r.id, []))]
    ids = {r.id for r in found}
    return [r for r in found if r.parent_row_id not in ids]


def in_words(r) -> str:
    c, block = r.computation, r.parent_row
    name = lambda x: x.sheet_node.label.replace("{n}", str(x.instance_no)).rstrip(" :") + (" (let-out house property)" if x.sheet_node.key == "letout" else "")
    under = f", under {block.meta.get('name') or name(block)}" if block else ""
    return f"  row {r.id}: {name(r)}{under}. {c.client.name}, A.Y. {c.ay} (computation {c.id})"


def delete(apps, schema_editor):
    found = never_filled_in(apps)
    if not found:
        return
    answer = os.environ.get(APPROVED, "").strip().lower()
    print("\nRows without an amount and without details:\n" + "\n".join(in_words(r) for r in found))
    if not answer:
        raise CommandError(f"Nothing was deleted. After the list is approved, run this again with {APPROVED}={','.join(str(r.id) for r in found)}, or with {APPROVED}=none to keep them.")
    wanted = set() if answer == "none" else {int(x) for x in answer.replace(" ", "").split(",") if x}
    going = [r for r in found if r.id in wanted]
    as_text = lambda v: None if v is None else json.dumps(v) if isinstance(v, (dict, list)) else str(v)
    apps.get_model("core", "AuditLog").objects.bulk_create([apps.get_model("core", "AuditLog")(
        model="computation.ComputationRow", record_id=str(r.id), field="*", action="delete", note="Never filled in; the list was approved before it was deleted",
        old_value=json.dumps({f.attname: as_text(getattr(r, f.attname)) for f in r._meta.concrete_fields if f.name not in ("id", "created_at", "updated_at", "created_by", "updated_by")})) for r in going])
    apps.get_model("computation", "ComputationRow").objects.filter(pk__in=[r.id for r in going]).delete()
    print(f"{len(going)} deleted, {len(found) - len(going)} kept.")


class Migration(migrations.Migration):
    dependencies = [("computation", "0010_relief_forms"), ("core", "0006_more_statuses")]
    operations = [migrations.RunPython(delete, migrations.RunPython.noop)]
