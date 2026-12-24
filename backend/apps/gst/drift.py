"""
What was changed here after it was sent: the rows to be uploaded again, each with the figure the portal has and the one that
is here now. And reading the portal again after an upload, because it is the portal that decides what it keeps: it takes the
IRN off an e-invoice that was changed, without saying so.
"""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.imports.models import StagedImport

from . import entries, forms, rules
from .models import DELETING, EDITED, FORM_NAMES, NOT_SENT, SENT, GstPortalRequest, GstReturn, PortalRow

SHOWN = 6


def rows(ret: GstReturn) -> list[dict]:
    from .intake.targets import line_changes  # late: the importers use this module too
    out = []
    for row in entries.to_send_again(ret):
        there, now = row.portal_copy, row.copy()
        changes = []
        if there and row.portal_state == EDITED:
            changes = [{"label": entries.label(type(row), n), "old": _said(row, n, there["head"].get(n)), "new": _said(row, n, now["head"][n])} for n in now["head"] if there["head"].get(n) != now["head"][n]]
            changes += [{"label": c["label"], "old": c["old"], "new": c["new"]} for c in line_changes(there["lines"], now["lines"])] if row.HAS_LINES else []
        note = ""
        if row.portal_state == DELETING:
            note = "Deleted here. It is still on the portal until the deletion is uploaded."
        elif not there:
            note = "What the portal has is not known here. Fetch what it holds to see the difference."
        elif not changes:
            note = "The figures are as on the portal again. It is uploaded once more to be safe."
        grid = next((g for g in forms.ALL_GRIDS if g.table == row.TABLE and all(getattr(row, k) == v for k, v in g.fixed.items())), None)
        sched = next((s for s in forms.OF_FORM.get(ret.form, []) if any(g.table == row.TABLE and _belongs(row, g) for g in s.grids)), None)
        out.append({"table": row.TABLE, "schedule": sched.key if sched else "", "label": forms.label(ret.form, sched.key, ret.period) if sched else grid.title if grid else row.TABLE, "id": row.pk, "name": entries.said_key(row), "party": getattr(row, "counterparty_name", ""), "state": row.portal_state, "state_label": row.get_portal_state_display(),
                    "sent_at": row.portal_sent_at, "error": row.portal_error, "changes": changes, "note": note, "irn": getattr(row, "irn", ""), "action": "Delete on the portal" if row.portal_state == DELETING else "Upload again"})
    return out


def _belongs(row, grid) -> bool:
    for name, value in (grid.where or grid.fixed).items():
        field, _, how = name.partition("__")
        held = getattr(row, field)
        if how == "in" and held not in value or how == "gt" and not held > value or not how and held != value:
            return False
    return True


def _said(row, name: str, value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    choices = dict(type(row)._meta.get_field(name).choices or ())
    if name in ("place_of_supply", "supplier_state") and value:
        return f"{value} {rules.state(value, row.ret.period_end).name}"
    return str(choices.get(value, value))


def lost_numbers(ret: GstReturn) -> list[dict]:
    """E-invoices whose IRN the portal took off after a change."""
    return [{"table": m.TABLE, "id": r.pk, "name": entries.said_key(r), "irn_was": r.irn_was} for m in PortalRow.tables().values() if hasattr(m, "irn_was") for r in m.objects.filter(ret=ret, irn="").exclude(irn_was="")]


def payload(ret: GstReturn) -> dict:
    found = rows(ret)
    refused = [{"table": r.TABLE, "id": r.pk, "name": entries.said_key(r), "error": r.portal_error} for r in entries.rows(ret, NOT_SENT) if r.portal_error]
    return {"return": ret.id, "form": ret.form, "form_label": FORM_NAMES[ret.form], "period": ret.period.label, "rows": found, "lost_irn": lost_numbers(ret), "refused": refused, "read_at": ret.portal_read_at, "read_note": ret.portal_note}


# ---------------------------------------------------------------- the portal, read again

@transaction.atomic
def enter(req: GstPortalRequest, document: dict):
    """The state of every row, as the portal has it now, after an upload. Nothing that was typed here is changed by it."""
    from .intake.board import Board
    from .intake.portal_json import Taking, sales
    from .intake.targets import ReturnRows, cells_of
    from apps.imports.models import StagedItem
    ret = GstReturn.objects.select_for_update().select_related("registration__client", "firm").get(pk=req.ret_id)
    t = Taking()
    sales(t, None, document, ret.registration.state_code)
    imp = StagedImport(firm=ret.firm, client=ret.registration.client, registration=ret.registration, kind="GSTR1_JSON", origin="PORTAL", form=ret.form, period_type=ret.period_type, period_start=ret.period_start, period_end=ret.period_end)
    board = Board(imp, [StagedItem(staged=imp, **i) for i in t.items]).judge()
    target: ReturnRows = board.target
    seen, others, taken_off, differs = set(), [], [], []
    for unit in board.ready():
        row = unit.there
        if row is None or row.portal_state == NOT_SENT and not _same_figures(unit):
            others.append(unit.name)
            continue
        seen.add((row.TABLE, row.pk))
        if row.portal_state == DELETING:
            continue
        had = getattr(row, "irn", "")
        c = cells_of(unit.items[0])
        target.on_portal(unit, row, {"irn": c.get("irn", ""), "irn_date": c.get("irn_date") or None})
        if had and not row.irn:
            taken_off.append(row.key_text.split(" / ")[0])
        if row.portal_state == EDITED:
            differs.append(entries.said_key(row))
    gone = []
    unread = {i.data["dest"] for i in board.items if i.verdict.problem}  # tables with something that could not be understood: nothing is said about what is missing there
    for row in entries.rows(ret, SENT, EDITED):
        if (row.TABLE, row.pk) not in seen and row.SENT and not any(forms_grid.table == row.TABLE for forms_grid in forms.ALL_GRIDS if forms_grid.key in unread):
            row.portal_state, row.portal_copy = NOT_SENT, None
            row.portal_error = "The portal did not have this row when it was read after the upload."
            row.save(by_portal=True)
            gone.append(entries.said_key(row))
    notes = [_count(taken_off, "The portal took the IRN off {}: it was changed after the e-invoice was made."), _count(differs, "The portal has other figures for {}."), _count(gone, "Not on the portal: {}."),
             _count(others, "On the portal, but not here: {}. Use 'Fetch what the portal holds' to take it in.")]
    said = " ".join(n for n in notes if n) or "The portal has every row as it is here."
    GstReturn.objects.filter(pk=ret.pk).update(portal_read_at=timezone.now(), portal_note=said)


def _same_figures(unit) -> bool:
    return unit.state == "SAME"


def _count(names: list[str], text: str) -> str:
    return text.format(", ".join(names[:SHOWN]) + (f" and {len(names) - SHOWN} more" if len(names) > SHOWN else "")) if names else ""


def not_read(ret_id: int, why: str):
    GstReturn.objects.filter(pk=ret_id).update(portal_note=f"The return could not be read again after the upload: {why} Fetch what the portal holds before relying on what is shown here.")
