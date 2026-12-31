"""
Computation services: everything that changes a computation goes through here, never through a view.

The frontend sends one changed value (or a pasted column) and receives the whole recomputed tree. The arithmetic
exists in one place (engine.py); every stored change is audit-logged by BaseModel.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.core import clock, statuses
from apps.core.context import acting_as
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client, audit_event
from apps.core.reading import reading
from apps.taxrules.models import REGIMES, TaxYearParam
from apps.taxrules.seed_data import TDS_ONLY
from apps.taxrules.services import MissingRule, RuleSet, rule_set

from apps.filing import info as itr_info
from apps.filing import postfiling
from apps.practice import pipeline, regime_option
from apps.practice import settings as practice_settings
from apps.practice.models import SettingValue
from apps.salary.models import SalaryRowName

from . import deductions, forms, heads, picker_catalogue, schedule_registry
from . import house
from .engine import STATEMENTS, Engine, ScheduleContext, nodes_of, regime_admits, sheet_def
from .labels import Labels
from .models import FILING_SECTIONS, Computation, ComputationRow, ImportedFigure, ScheduleData, SheetNode

EDITABLE_TYPES = ("input",)
STATUS_FLOW = {
    "draft": {"review"},
    "review": {"draft", "approved"},
    "approved": {"draft", "filed"},
    "filed": set(),
}
ORIGINAL = ("139(1)", "139(4)")
CORRECTIONS = ("139(5)", "139(8A)", "154_CPC", "154_AO", "DISCARDED")


def _node(computation: Computation, key: str) -> SheetNode:
    """The row definition, refused if the assessee's status has no such row."""
    node = _definition(computation.ay, key)
    why = why_not_for(computation, node)
    if why:
        raise BusinessRuleError(why, code="not_for_status")
    return node


def _definition(ay: str, key: str) -> SheetNode:
    try:
        return SheetNode.objects.select_related("parent__parent__parent").get(ay=ay, key=key)
    except SheetNode.DoesNotExist as exc:
        raise BusinessRuleError(f"No sheet row '{key}' for AY {ay}.") from exc


def why_not_for(comp: Computation, node: SheetNode | str) -> str:
    """Why the row takes nothing on this return, or "": it, or a heading above it, does not exist for the assessee's status or
    belongs to a head of income closed to it. An import asks first, and reports the figure instead of failing."""
    node = _definition(comp.ay, node) if isinstance(node, str) else node
    status, shut, above = comp.assessee_status, heads.closed(comp.ay, comp.assessee_status), node
    while above is not None:
        if status not in above.status_visibility:
            return f"'{node.label.rstrip(' :')}' never applies to {statuses.WITH_ARTICLE[status]}."
        why = heads.why_closed(above, shut)
        if why:
            return f"'{above.label.rstrip(' :')}' is {why[0].lower()}{why[1:]}"
        above = above.parent
    return ""


def _refuse_unavailable(comp: Computation, node: SheetNode):
    why = node.why_unavailable(comp.assessee_status)
    if why:
        raise BusinessRuleError(why, code="not_available")


def _refuse_engine_owned(node: SheetNode, source: str):
    """import_authority: a figure from a document may never replace one the engine always computes."""
    if source != "MANUAL" and node.import_authority == "ENGINE":
        raise BusinessRuleError(f"'{node.label}' is always computed; an import cannot write it.", code="engine_owned")


def rules_for(ay: str, status: str) -> RuleSet:
    try:
        return rule_set(ay, status)
    except MissingRule as exc:
        raise BusinessRuleError(str(exc)) from exc


def check_regime(ay: str, status: str, regime: str | None) -> str:
    """The regime asked for, or the default of the status. The rule table says which regimes a status may choose."""
    allowed = rules_for(ay, status).regimes()
    if not regime:
        return allowed[0]
    if regime not in allowed:
        names = dict(REGIMES)
        raise BusinessRuleError(f"{statuses.LABELS[status]}: the filing regime can be {' or '.join(names[r] for r in allowed)}.")
    return regime


def set_regime(comp: Computation, regime: str):
    regime = check_regime(comp.ay, comp.assessee_status, regime)
    regime_option.assert_allows(comp, regime)
    comp.filing_regime = regime


def _assert_editable(computation: Computation):
    if computation.is_locked:
        raise BusinessRuleError(
            f"This computation is {computation.status}. Move it back to draft to change figures.", code="locked")


def parse_amount(value) -> Decimal | None:
    if value is None or (isinstance(value, str) and value.strip() in ("", "-")):
        return None
    try:
        d = Decimal(str(value).replace(",", "").replace("₹", "").strip())
    except InvalidOperation as exc:
        raise BusinessRuleError(f"'{value}' is not an amount.") from exc
    if not d.is_finite() or abs(d) >= Decimal("1e13"):
        raise BusinessRuleError(f"'{value}' is not a valid amount.")
    if d != d.quantize(Decimal("0.01")):
        raise BusinessRuleError(f"'{value}': amounts have at most two decimals (paise).")
    return d.quantize(Decimal("0.01"))


def open_years() -> list[str]:
    """The years a return of income can be begun in, newest first. A year that was loaded only for the salary of TDS returns is not one."""
    shut = set(TaxYearParam.objects.filter(key=TDS_ONLY).values_list("ay", flat=True))
    return sorted(set(SheetNode.objects.order_by().values_list("ay", flat=True).distinct()) - shut, reverse=True)


@transaction.atomic
def create_computation(firm, client: Client, ay: str, filing_regime: str | None = None, user=None) -> Computation:
    if client.firm_id != firm.id:
        raise BusinessRuleError("This client belongs to another firm.", status_code=404)
    if Computation.objects.filter(client=client, ay=ay).exists():
        raise BusinessRuleError(f"A computation for AY {ay} already exists for this client.", code="duplicate")
    if not (SheetNode.objects.filter(ay=ay).exists() if client.employee_of_id else ay in open_years()):  # the employee of a deductor files no return here
        raise BusinessRuleError(f"AY {ay} is not set up (no sheet). Run manage.py seed_sheet.")
    if heads.missing(ay, client.assessee_status):  # a new year needs its own lines: nothing is taken over from the year before
        raise BusinessRuleError(f"AY {ay} is not set up for {statuses.WITH_ARTICLE[client.assessee_status]}: the table of statuses and heads of income "
                                "(status_head) has no lines for it. An administrator enters them.")
    filing_regime = check_regime(ay, client.assessee_status, filing_regime or practice_settings.default_regime(firm.id, client, ay))
    comp = Computation.objects.create(firm=firm, client=client, ay=ay, assessee_status=client.assessee_status,
                                      filing_regime=filing_regime, prepared_by=user)
    ensure_default_blocks(comp, new_return=True)
    return comp


def _take_status(comp: Computation, status: str):
    """Puts a draft under another status: its rows, rates, regimes and forms are now those of that status."""
    before, comp.assessee_status = comp.assessee_status, status
    if comp.filing_regime not in rules_for(comp.ay, status).regimes():
        comp.filing_regime = check_regime(comp.ay, status, practice_settings.default_regime(comp.firm_id, comp.client, comp.ay))
    if comp.itr_form not in [f.code for f in forms.forms_for(comp.ay, status)]:
        comp.itr_form = ""  # the recommended form
    comp.save()
    itr_info.status_changed(comp, before)
    ensure_default_blocks(comp, new_return=True)


@transaction.atomic
def follow_status(client: Client) -> list[str]:
    """After the client's status was changed: every draft takes the new status. Nothing entered is deleted: what the new
    status has no row for is kept, uncounted (Engine.kept), and counts again if the status is changed back. A filed return
    stays as it was filed. Returns what the person who changed the status should know."""
    from .tree import kept_entries
    now, said = statuses.WITH_ARTICLE[client.assessee_status], []
    for comp in client.computations.exclude(assessee_status=client.assessee_status).order_by("ay", "id"):
        if comp.status == "filed":
            said.append(f"The filed return of A.Y. {comp.ay} stays as it was filed: that of {statuses.WITH_ARTICLE[comp.assessee_status]}.")
            continue
        _take_status(comp, client.assessee_status)
        kept = len(kept_entries(Engine(comp)))
        said.append(f"The return of A.Y. {comp.ay} is now worked out as that of {now}." + (
            f" {kept} {'entry has' if kept == 1 else 'entries have'} no row there: kept, but not counted." if kept else ""))
    return said


def current_return(client: Client, ay: str) -> Computation | None:
    """The last return of the chain: the original, or the latest correction of it."""
    return Computation.objects.filter(client=client, ay=ay, superseded_by__isnull=True).first()


def next_sections(comp: Computation) -> list[dict]:
    """What may follow this return: a correction of a filed return, or a fresh return after a discarded one."""
    if comp.status != "filed" or Computation.objects.filter(supersedes_return=comp).exists():
        return []
    codes = ORIGINAL if comp.filing_section == "DISCARDED" else CORRECTIONS
    return [{"code": c, "label": label} for c, label in FILING_SECTIONS if c in codes]


@transaction.atomic
def create_next_return(comp: Computation, section: str, user=None) -> Computation:
    """A revised, updated, rectified or discarded return, or the fresh return after a discarded one: a new computation
    that starts as a copy of `comp` and points at it. `comp` itself is never changed. The acknowledgement number and
    date of the original return come across by themselves; both can be edited on the new draft.
    The new return is of the client's status as it is now, which may have been corrected since."""
    from apps.sheet import services as item_sheet
    if comp.status != "filed":
        raise BusinessRuleError("Only a filed return can be corrected. Move this one back to draft and change it.")
    allowed = [s["code"] for s in next_sections(comp)]
    if not allowed:
        raise BusinessRuleError("This return has already been corrected. Continue from the latest return.", code="superseded")
    if section not in allowed:
        raise BusinessRuleError(f"After this return, choose one of: {', '.join(allowed)}.")
    fresh = section in ORIGINAL
    new = Computation.objects.create(
        firm=comp.firm, client=comp.client, ay=comp.ay, assessee_status=comp.assessee_status, filing_regime=comp.filing_regime,
        employer_regime=comp.employer_regime, expected_filing_date=None if fresh else comp.expected_filing_date, filing_section=section,
        supersedes_return=comp, prepared_by=user,
        original_ack_no="" if fresh else comp.original_ack_no or comp.ack_no,
        original_filing_date=None if fresh else comp.original_filing_date or comp.filed_on, itr_form=comp.itr_form)
    _copy_figures(comp, new)
    itr_info.copy(comp, new)
    regime_option.copy(comp, new)
    item_sheet.copy(comp, new)
    for s in comp.settings.all():
        SettingValue.objects.create(scope=s.scope, computation=new, key=s.key, value=s.value)
    if section != "DISCARDED" and new.assessee_status != new.client.assessee_status:
        _take_status(new, new.client.assessee_status)
    audit_event(new, "create", f"{new.get_filing_section_display()}; follows return {comp.pk}")
    if section == "DISCARDED":  # a record that the return was discarded, not something to work on
        new.status, new.filed_on, new.snapshot_totals, new.settings_used = "filed", clock.today(), comp.snapshot_totals, comp.settings_used
        new.save()
        audit_event(new, "status", "draft -> filed", field="status", old="draft", new="filed")
        postfiling.begin(new)
    return new


def copy_rows(rows: list[ComputationRow], target: Computation, into: dict[int, ComputationRow] | None = None, documents: bool = True) -> dict[int, ComputationRow]:
    """Copies of these rows, with the form behind each, in another computation. into: {id of a block: the block there that takes
    its rows}. documents: whether the copies point at the documents the figures came from. Returns {id of a row: its copy}."""
    copies, given = dict(into or {}), set(into or {})
    rows = [r for r in rows if r.id not in given]
    everyone = [r.id for r in rows]
    while rows:  # a block before the rows inside it
        ready = [r for r in rows if r.parent_row_id is None or r.parent_row_id in copies]
        if not ready:
            raise BusinessRuleError("A row to copy stands in a block that is not copied.")
        for r in ready:
            copies[r.id] = ComputationRow.objects.create(
                computation=target, sheet_node_id=r.sheet_node_id, parent_row=copies.get(r.parent_row_id), instance_no=r.instance_no,
                position=r.position, value=r.value, source=r.source, document_id=r.document_id if documents else None, description=r.description, meta=r.meta)
        rows = [r for r in rows if r.id not in copies]
    for s in ScheduleData.objects.filter(row__in=everyone):
        ScheduleData.objects.create(computation=target, row=copies[s.row_id], schedule_code=s.schedule_code, data=s.data, outputs=s.outputs)
    return copies


def _copy_figures(source: Computation, target: Computation):
    copies = copy_rows(list(source.rows.order_by("id")), target)
    for f in source.imported_figures.all():
        ImportedFigure.objects.create(computation=target, sheet_node_id=f.sheet_node_id, row=copies[f.row_id], value=f.value, source=f.source)


@transaction.atomic
def record_acknowledgement(comp: Computation, ack_no: str) -> Computation:
    """The acknowledgement number of a filed return, once. A correction already begun takes it over if it has none."""
    ack_no = str(ack_no or "").strip()
    if comp.status != "filed":
        raise BusinessRuleError("The acknowledgement number is recorded once the return is filed.")
    if not (ack_no.isdigit() and len(ack_no) <= 20):
        raise BusinessRuleError("The acknowledgement number has digits only.")
    if comp.filing_section == "DISCARDED":
        raise BusinessRuleError("A discarded return has no acknowledgement number of its own.")
    if comp.ack_no:
        raise BusinessRuleError(f"This return already has the acknowledgement number {comp.ack_no}.")
    comp.ack_no = ack_no
    comp.save()
    later = Computation.objects.filter(supersedes_return=comp).first()
    if later is not None and later.status != "filed" and later.filing_section in CORRECTIONS and not later.original_ack_no and not comp.original_ack_no:
        later.original_ack_no = ack_no
        later.save()
    return comp


def own_sections(comp: Computation) -> list[dict]:
    """The sections this draft itself may be filed under: with no earlier return here, the original may still have been
    filed elsewhere, so a correction is possible too."""
    follows = comp.supersedes_return
    codes = (ORIGINAL if follows is not None and follows.filing_section == "DISCARDED"
             else [c for c in CORRECTIONS if c != "DISCARDED"] if follows is not None
             else [c for c, _ in FILING_SECTIONS if c != "DISCARDED"])
    return [{"code": c, "label": label} for c, label in FILING_SECTIONS if c in codes]


def set_filing_details(comp: Computation, data: dict):
    """Form, section and original return, on a draft. They stay editable because the original may have been filed elsewhere."""
    if "itr_form" in data:
        choices = [f.code for f in forms.forms_for(comp.ay, comp.assessee_status)]
        if data["itr_form"] and data["itr_form"] not in choices:
            raise BusinessRuleError(f"{statuses.LABELS[comp.assessee_status]}: the return form can be {', '.join(choices)}.")
        comp.itr_form = data["itr_form"] or ""
    if "filing_section" in data:
        allowed = [s["code"] for s in own_sections(comp)]
        if data["filing_section"] not in allowed:
            raise BusinessRuleError(f"This return can be filed under: {', '.join(allowed)}.")
        comp.filing_section = data["filing_section"]
    if "original_ack_no" in data:
        ack = str(data["original_ack_no"] or "").strip()
        if ack and not (ack.isdigit() and len(ack) <= 20):
            raise BusinessRuleError("The acknowledgement number has digits only.")
        comp.original_ack_no = ack
    if "original_filing_date" in data:
        comp.original_filing_date = parse_date(data["original_filing_date"], "Date of filing the original return")


def set_expected_filing_date(comp: Computation, day: dt.date | None):
    """The day the interest and the fee run to. It also says whether the original return is in time or belated."""
    comp.expected_filing_date = day
    if comp.filing_section in ("139(1)", "139(4)"):
        engine = Engine(comp)
        engine.run()
        comp.filing_section = "139(4)" if engine.filing_date() > engine.due_date() else "139(1)"


def _section_by_day(comp: Computation, engine: Engine):
    """While no filing date is entered, an original return is belated from the day after its due date. The software sees to
    that itself, and takes back only what it changed itself (business income can move the due date)."""
    late = engine.filing_date() > engine.due_date()
    if comp.is_locked or comp.expected_filing_date or comp.filing_section != ("139(1)" if late else "139(4)"):
        return
    if not late:
        last = AuditLog.objects.filter(model=comp._meta.label, record_id=str(comp.pk), field="filing_section").order_by("-id").first()
        if last is None or last.user_id is not None:
            return  # chosen by a person
    comp.filing_section = "139(4)" if late else "139(1)"
    with acting_as(None):
        comp.save()


def parse_date(value, what: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value) if value else None
    except (TypeError, ValueError) as exc:
        raise BusinessRuleError(f"{what} must be YYYY-MM-DD.") from exc


def _new_block(comp: Computation, node: SheetNode, instance: int, with_defaults: bool = True) -> ComputationRow:
    """A block instance, with the rows a new block starts with (an employer: the Form 16 route, where the form allows it)."""
    block = ComputationRow.objects.create(computation=comp, sheet_node=node, instance_no=instance, position=instance)
    if with_defaults:
        for child in SheetNode.objects.filter(parent=node, is_insertable=True, is_repeatable=False, default_instances__gt=0):
            if not why_not_for(comp, child) and not (child.itr_forms and forms.why_not_on(child, *forms.form_of(comp))):
                ComputationRow.objects.create(computation=comp, sheet_node=child, parent_row=block, instance_no=1, position=1)
    return block


def is_blank_row(row: ComputationRow, sd: ScheduleData | None) -> bool:
    """Nothing has been entered in the row or in the form behind it, and no document hangs on it."""
    if deductions.is_item(row) and deductions.NODES[row.sheet_node.key].auto:
        return False  # to pick it is to claim it
    if row.value or row.document_id or row.description:
        return False
    if sd is None or not schedule_registry.has(sd.schedule_code):
        return True
    sched = schedule_registry.get(sd.schedule_code)
    return sched.clean(sd.data) == sched.clean({})


def rows_instead_of(comp: Computation, node: SheetNode, block: ComputationRow | None) -> list[ComputationRow]:
    """The other ways the same thing is entered in the block (SheetNode.one_of): an employer's salary."""
    if not node.one_of:
        return []
    return list(ComputationRow.objects.filter(computation=comp, parent_row=block, sheet_node__one_of=node.one_of).exclude(sheet_node=node).select_related("sheet_node"))


def ensure_default_blocks(comp: Computation, new_return: bool = False):
    if comp.is_locked:
        return
    everything = nodes_of(comp.ay)
    by_id, shut = {n.id: n for n in everything}, heads.closed(comp.ay, comp.assessee_status)

    def exists(n):
        while n is not None:
            if comp.assessee_status not in n.status_visibility or heads.why_closed(n, shut):
                return False
            n = by_id.get(n.parent_id)
        return True

    def in_a_block(n):
        while (n := by_id.get(n.parent_id)) is not None:
            if n.node_type == "repeat_slot" and n.is_repeatable:
                return True
        return False

    there = Counter(ComputationRow.objects.filter(computation=comp).order_by().values_list("sheet_node_id", flat=True))
    for node in [n for n in everything if n.is_repeatable and n.default_instances > 0 and exists(n)]:
        for i in range(there[node.id] + 1, node.default_instances + 1):
            _new_block(comp, node, i, with_defaults=new_return)
    # top-level schedules that gather figures from elsewhere (TDS / TCS) need their row even before anyone opens them
    for node in [n for n in everything if n.node_type == "schedule" and not n.is_insertable and n.schedule_code and exists(n)]:
        if not schedule_registry.has(node.schedule_code) or not schedule_registry.get(node.schedule_code).gathers:
            continue
        if not there[node.id] and not in_a_block(node):
            ComputationRow.objects.create(computation=comp, sheet_node=node, instance_no=1)


def _block_for(comp: Computation, block_row_id) -> ComputationRow | None:
    if block_row_id in (None, "", 0):
        return None
    try:
        return ComputationRow.objects.select_related("sheet_node").get(pk=block_row_id, computation=comp)
    except ComputationRow.DoesNotExist as exc:
        raise BusinessRuleError("That block (employer / property) no longer exists.") from exc


def _enclosing_block_key(node: SheetNode) -> str | None:
    p = node.parent
    while p is not None:
        if p.node_type == "repeat_slot" and p.is_repeatable:
            return p.key
        p = p.parent
    return None


def set_row_value(comp: Computation, node_key: str, block_row: ComputationRow | None, value, source: str = "MANUAL",
                  document=None) -> ComputationRow | None:
    """Upsert the single row of a non-insertable input in a block (or at top level). value None clears it."""
    node = _node(comp, node_key)
    _refuse_engine_owned(node, source)
    row = ComputationRow.objects.filter(computation=comp, sheet_node=node, parent_row=block_row).order_by("instance_no").first()
    if row is None:
        if value is None:
            return None
        row = ComputationRow(computation=comp, sheet_node=node, parent_row=block_row, instance_no=1)
    row.value = None if value is None else Decimal(value).quantize(Decimal("0.01"))
    row.source = source
    if document is not None:
        row.document = document
    row.save()
    return row


def type_over(comp: Computation, node: SheetNode, block: ComputationRow | None, value: Decimal | None, source: str = "MANUAL") -> ComputationRow | None:
    """A person's figure in place of a computed one, for the regime the return is under now. The engine goes on working
    out its own figure and the pair stays in the pending issues (OVR001). No value, or the computed figure itself, puts
    the computed figure back."""
    label = labels_for(comp).text(node).rstrip(" :")
    if source != "MANUAL":
        raise BusinessRuleError(f"'{label}' is computed; only a person may type over it.", code="engine_owned")
    if not node.typed_over:
        raise BusinessRuleError(f"'{label}' only adds up other rows, so it cannot be typed over. Change the row the difference comes from.", code="total")
    result = Engine(comp).run()
    at = (node.key, block.id if block else None)
    if at not in result.values:
        raise BusinessRuleError(f"'{label}' is not on this return under the present regime.")
    if value is not None and value < 0 and node.typed_over == "plus":
        raise BusinessRuleError(f"'{label}': type the amount without a minus sign.")
    if value is not None and node.typed_over == "minus":
        value = -abs(value)
    rows = list(ComputationRow.objects.filter(computation=comp, sheet_node=node, parent_row=block).order_by("instance_no"))
    row = next((r for r in rows if r.meta.get("regime") == comp.filing_regime), None)
    if value is None or value == result.computed.get(at, result.values[at]):
        if row is not None:
            row.delete()
        return None
    if row is None:
        row = ComputationRow(computation=comp, sheet_node=node, parent_row=block, instance_no=max((r.instance_no for r in rows), default=0) + 1,
                             meta={"regime": comp.filing_regime})
    row.value, row.source = value, "MANUAL"
    row.save()
    return row


@transaction.atomic
def apply_changes(comp: Computation, changes: list[dict]) -> list[ComputationRow]:
    """changes: [{row_id} or {node_key, block_row_id}, value, source?]. A computed row takes a figure through type_over()."""
    _assert_editable(comp)
    out = []
    for ch in changes:
        value = parse_amount(ch.get("value"))
        source = ch.get("source") or "MANUAL"
        if source not in ("F16", "AIS", "26AS", "BOOKS", "MANUAL"):
            raise BusinessRuleError(f"Unknown source '{source}'.")
        if ch.get("row_id"):
            try:
                row = ComputationRow.objects.select_related("sheet_node").get(pk=ch["row_id"], computation=comp)
            except ComputationRow.DoesNotExist as exc:
                raise BusinessRuleError("That row no longer exists. Reload the sheet.") from exc
            if row.sheet_node.node_type == "computed":
                out.append(type_over(comp, row.sheet_node, row.parent_row, value, source))
                continue
            if row.sheet_node.node_type not in EDITABLE_TYPES:
                raise BusinessRuleError(f"'{row.sheet_node.label}' is computed or comes from its schedule; it cannot be typed into.")
            if deductions.is_item(row) and deductions.NODES[row.sheet_node.key].auto:
                raise BusinessRuleError(f"'{row.sheet_node.label}' fills by itself.")
            sd = Engine(comp).governing_schedule(row) if ScheduleData.objects.filter(row=row).exists() else None
            if sd is not None and value != row.value:
                if value is not None:
                    raise BusinessRuleError(f"'{row.sheet_node.label}' comes from its '...' details. Change it there, or clear the row to type a figure.")
                sd.delete()  # clearing the figure clears the details behind it
            row.value, row.source = value, source
            if "description" in ch:
                row.description = str(ch["description"])[:200]
            row.save()
            out.append(row)
            continue
        node = _node(comp, ch.get("node_key", ""))
        _refuse_unavailable(comp, node)
        if node.node_type not in (*EDITABLE_TYPES, "computed"):
            raise BusinessRuleError(f"'{node.label}' cannot be typed into.")
        if node.is_insertable:
            raise BusinessRuleError(f"'{node.label}' is added from the picker first.")
        block = _block_for(comp, ch.get("block_row_id"))
        if (_enclosing_block_key(node) is None) != (block is None):
            raise BusinessRuleError(f"'{node.label}' belongs inside a block; say which one.")
        if node.node_type == "computed":
            out.append(type_over(comp, node, block, value, source))
            continue
        out.append(set_row_value(comp, node.key, block, value, source))
    return [r for r in out if r is not None]


@transaction.atomic
def insert_row(comp: Computation, node_key: str, block_row_id=None, description: str = "") -> ComputationRow:
    """Picker: insert a row of a type. A type is inserted once per block; blocks (properties) repeat up to their limit.
    A second way to enter an employer's salary is for other months only: a blank one makes room, and with figures in both
    the return has an error (SAL014) until somebody says which months, or keeps one."""
    _assert_editable(comp)
    node = _node(comp, node_key)
    _refuse_unavailable(comp, node)
    if not node.is_insertable:
        raise BusinessRuleError(f"'{node.label}' is not offered by a picker.")
    if node.node_type == "repeat_slot":
        return add_block(comp, node_key)
    why = node.itr_forms and forms.why_not_on(node, *forms.form_of(comp))
    if why:
        raise BusinessRuleError(why, code="not_on_form")
    block_key = _enclosing_block_key(node)
    block = _block_for(comp, block_row_id)
    if block_key and (block is None or block.sheet_node.key != block_key):
        raise BusinessRuleError(f"Choose the {block_key} block to add '{node.label}' to.")
    if not block_key:
        block = None
    siblings = ComputationRow.objects.filter(computation=comp, sheet_node__parent=node.parent, parent_row=block)
    here = set(ComputationRow.objects.filter(computation=comp, parent_row=block).values_list("sheet_node__key", flat=True))
    if not deductions.room_for(node.key, here):
        raise BusinessRuleError(f"'{node.label.rstrip(' :')}' is already added. Delete that row to pick it again.")
    for other in rows_instead_of(comp, node, block):
        if is_blank_row(other, ScheduleData.objects.filter(row=other).first()):
            other.delete()
    instance = (ComputationRow.objects.filter(computation=comp, sheet_node=node, parent_row=block).aggregate(m=Max("instance_no"))["m"] or 0) + 1
    position = (siblings.aggregate(m=Max("position"))["m"] or 0) + 1
    return ComputationRow.objects.create(computation=comp, sheet_node=node, parent_row=block, instance_no=instance,
                                         position=position, description=description[:200])


@transaction.atomic
def add_block(comp: Computation, node_key: str) -> ComputationRow:
    _assert_editable(comp)
    node = _node(comp, node_key)
    if not (node.node_type == "repeat_slot" and node.is_repeatable):
        raise BusinessRuleError(f"'{node.label}' does not repeat.")
    count = ComputationRow.objects.filter(computation=comp, sheet_node=node).count()
    if node.max_instances and count >= node.max_instances:
        raise BusinessRuleError(f"At most {node.max_instances} of '{node.label.replace('{n}', 'N')}'.")
    instance = (ComputationRow.objects.filter(computation=comp, sheet_node=node).aggregate(m=Max("instance_no"))["m"] or 0) + 1
    return _new_block(comp, node, instance)


@transaction.atomic
def delete_row(comp: Computation, row_id: int):
    _assert_editable(comp)
    try:
        row = ComputationRow.objects.select_related("sheet_node").get(pk=row_id, computation=comp)
    except ComputationRow.DoesNotExist as exc:
        raise BusinessRuleError("That row no longer exists.") from exc
    n = row.sheet_node
    if n.node_type == "computed":  # a figure typed over a computed one: the computed one comes back
        row.delete()
        return
    if not (n.is_insertable or (n.node_type == "repeat_slot" and n.is_repeatable)):
        raise BusinessRuleError(f"'{n.label}' is part of the sheet; clear its value instead.")
    for child in row.child_rows.all():
        child.delete()
    row.delete()
    ensure_default_blocks(comp)


def get_schedule_row(comp: Computation, row_id=None, node_key=None, block_row_id=None) -> ComputationRow:
    if row_id:
        try:
            row = ComputationRow.objects.select_related("sheet_node").get(pk=row_id, computation=comp)
        except ComputationRow.DoesNotExist as exc:
            raise BusinessRuleError("That row no longer exists.") from exc
    else:
        node = _node(comp, node_key or "")
        _refuse_unavailable(comp, node)
        if node.is_insertable:
            raise BusinessRuleError("Insert the row from the picker first.")
        block = _block_for(comp, block_row_id)
        row = ComputationRow.objects.filter(computation=comp, sheet_node=node, parent_row=block).first()
        if row is None:
            _assert_editable(comp)
            row = ComputationRow.objects.create(computation=comp, sheet_node=node, parent_row=block, instance_no=1)
    if not schedule_registry.has(row.sheet_node.schedule_code):
        raise BusinessRuleError(f"'{row.sheet_node.label}' has no schedule.")
    return row


def statement(comp: Computation, node_key: str) -> dict:
    """The read-only schedule behind a computed row (interest u/s 234C)."""
    node = _node(comp, node_key)
    if node.schedule_code not in STATEMENTS:
        raise BusinessRuleError(f"'{labels_for(comp).text(node)}' has no schedule.")
    engine = Engine(comp)
    engine.run()
    return STATEMENTS[node.schedule_code](engine)


def picker_offers(comp: Computation):
    """slot -> options of the pickers inside schedules, from the catalogue. An option the filing regime does not allow
    is sent with offered = False: the picker leaves it out, a row entered earlier still needs its label."""
    from apps.salary import names as row_names  # late import: it reads the catalogue of this app
    from apps.salary.schedules import EXEMPTION_OF, NOT_EXEMPT_NEW
    rules = rules_for(comp.ay, comp.assessee_status)

    def taxed(slot, key):
        """An allowance is offered in both regimes, because it is taxed in both; the list says where it is not exempt."""
        section = EXEMPTION_OF.get((slot, key))
        return NOT_EXEMPT_NEW if section and not rules.allowed(comp.filing_regime, section) else ""
    slots: dict[str, list[dict]] = {}
    for n in SheetNode.objects.filter(ay=comp.ay, node_type="option", status_visibility__contains=[comp.assessee_status]).select_related("parent"):
        slots.setdefault(n.parent.key, []).append({
            "note": taxed(n.parent.key, n.key.rsplit(".", 1)[1]), "key": n.key.rsplit(".", 1)[1], "label": n.label, "section": f"{{s:{n.section_ref_key}}}" if n.section_ref_key else "", "node_type": n.node_type, "value_col": n.value_col,
            "schedule_code": n.schedule_code or None, "has_schedule": bool(n.schedule_code), "regime_visibility": n.regime_visibility,
            "required_document_type": n.required_document_type or None, "unavailable": n.why_unavailable(comp.assessee_status) or None,
            "offered": regime_admits(n.regime_visibility, comp.filing_regime)})
    for own in SalaryRowName.objects.filter(firm_id=comp.firm_id):
        slots.setdefault(row_names.SLOT[own.group], []).append(row_names.option(own))
    for opts in slots.values():
        opts.sort(key=lambda o: o["label"].lower())
    return lambda slot: slots.get(slot, [])


@contextmanager
def _as_rule_error():
    try:
        yield
    except ValidationError as exc:
        raise BusinessRuleError("; ".join(exc.messages)) from exc


def preview_schedule(comp: Computation, row: ComputationRow, data: dict) -> dict:
    """The working for unsaved data: computed on the real sheet, nothing stored."""
    sched = schedule_registry.get(row.sheet_node.schedule_code)
    if house.is_house(sched.code) and "house" in data:
        return {"form": house.opened(comp, row, house.clean(data["house"]))}
    if deductions.is_item(row):
        with _as_rule_error():
            return {"item": deductions.preview(comp, row, data)}
    if sched.block_master:
        return {}
    try:
        clean = sched.clean(data)
    except ValidationError as exc:
        raise BusinessRuleError("; ".join(exc.messages)) from exc
    return labels_for(comp).fill(sched.to_json(_compute_schedule(comp, row, sched, clean)))


def labels_for(comp: Computation) -> Labels:
    return Labels(rules_for(comp.ay, comp.assessee_status), comp.filing_regime)


def _compute_schedule(comp: Computation, row: ComputationRow, sched, clean: dict) -> dict:
    """The working of one schedule on the real sheet, with `clean` as its data; nothing is stored."""
    draft = ScheduleData(computation=comp, row=row, schedule_code=sched.code, data=sched.to_json(clean))
    engine = Engine(comp)
    if row.sheet_node.node_type == "schedule":
        engine.schedules = {**engine.schedules, row.id: draft}
        return engine.run().outputs.get(row.id, {})
    engine.run()
    return sched.compute(clean, ScheduleContext(engine, engine.sheet.by_key[row.sheet_node.key], row, row.parent_row_id))


def schedule_payload(comp: Computation, row: ComputationRow) -> dict:
    """A form as it opens. Its working is worked out on the sheet of this moment: what was kept when the form was saved
    does not know of a change elsewhere in the return since then, or in the rules. A form with nothing in it has none."""
    sched = schedule_registry.get(row.sheet_node.schedule_code)
    sd = ScheduleData.objects.filter(row=row).first()
    if deductions.is_item(row):  # one item of the Chapter VI-A list
        return {"row_id": row.id, "block_row_id": None, "node_key": row.sheet_node.key, "schedule_code": sched.code, "block_master": False, "schema": sched.schema(),
                "data": {**sched.clean(sd.data if sd else {}), "amount": None if row.value is None else f"{deductions.rupee(row.value)}"},
                "outputs": sched.to_json({"item": deductions.window(comp, row)}), "locked": comp.is_locked}
    data, written = sched.clean(sd.data if sd else {}), sd is not None
    if sched.block_master:
        data, written = sched.clean({**sched.defaults(), **(sd.data if sd else {}), **row.meta}), False
    elif sd is None or (row.sheet_node.node_type == "input" and row.value is not None and Engine(comp).governing_schedule(row) is None):
        typed = sched.from_value(row.value) if row.value is not None else None
        data, written = sched.clean(typed or {}), bool(typed) or sched.gathers
    block = row if sched.block_master else row.parent_row
    links = sched.linked(data)
    held = dict(ComputationRow.objects.filter(computation=comp, parent_row=block, sheet_node__key__in=links.values()).values_list("sheet_node__key", "value")) if links else {}
    data |= {field: held[key] for field, key in links.items() if held.get(key) is not None}
    outputs, labels = _compute_schedule(comp, row, sched, data) if written else {}, labels_for(comp)
    if house.is_house(sched.code):  # one form for the whole house (house.py)
        form = house.load(row)
        data, outputs = {**data, "house": form}, {"form": house.opened(comp, row, form)}
    return {
        "row_id": row.id, "block_row_id": row.parent_row_id, "node_key": row.sheet_node.key, "schedule_code": sched.code,
        "block_master": sched.block_master, "schema": labels.fill(sched.full_schema(picker_offers(comp))), "data": sched.to_json(data),
        "outputs": labels.fill(sched.to_json(outputs)), "locked": comp.is_locked,
    }


@transaction.atomic
def save_schedule(comp: Computation, row: ComputationRow, data: dict, source: str = "MANUAL", after_approval: bool = False,
                  checked: bool = False) -> dict:
    """Clean and store a schedule, recompute, then let the schedule push linked values (PT, TDS, employer master).
    after_approval: tax is paid once the figures are approved, so a paid challan (filing/challans.py) still goes in then."""
    if not (after_approval and comp.status == "approved"):
        _assert_editable(comp)
    _refuse_engine_owned(row.sheet_node, source)
    sched = schedule_registry.get(row.sheet_node.schedule_code)
    if house.is_house(sched.code) and "house" in data:
        return {"form": house.store(comp, row, house.clean(data["house"]), source)}
    if deductions.is_item(row):
        with _as_rule_error():
            deductions.store(comp, row, data, source)
        return {"item": deductions.window(comp, row)}
    try:
        clean = sched.clean(data)
    except Exception as exc:  # ValidationError -> message
        msg = "; ".join(getattr(exc, "messages", [str(exc)]))
        raise BusinessRuleError(msg) from exc
    twice = next(sched.picked_twice(clean), None)
    if twice:
        raise BusinessRuleError(f"'{labels_for(comp).fill(picker_catalogue.label(*twice))}' is added twice. Remove one of the two rows.")
    sched.stamp(clean, comp.filing_regime)
    if checked and not sched.block_master:  # a form that shows its own errors: they stop saving, its notes do not
        wrong = _compute_schedule(comp, row, sched, clean).get("blocking_errors") or []
        if wrong:
            raise BusinessRuleError(f"Fix {len(wrong)} {'items' if len(wrong) > 1 else 'item'} marked in red.")
    try:
        sched.before_saving(clean)
    except ValidationError as exc:
        raise BusinessRuleError("; ".join(exc.messages)) from exc
    sd, _ = ScheduleData.objects.get_or_create(row=row, defaults={"computation": comp, "schedule_code": sched.code})
    sd.schedule_code = sched.code
    sd.data = sched.to_json(clean)
    sd.save()
    outputs = {}
    if not sched.block_master:
        outputs = _compute_schedule(comp, row, sched, clean)
        sd.outputs = sched.to_json(outputs)
        sd.save(update_fields=["outputs"])
        row.refresh_from_db()
        if row.sheet_node.node_type == "input":
            # helper schedules ("..." on a typed row) write their total into the row
            row.value = Decimal(outputs.get("total", 0)).quantize(Decimal("0.01"))
        row.source = source
        row.save()
    sched.apply(row, clean, outputs, source)
    return outputs


def recalculate(comp: Computation, run_validation: bool = True) -> dict:
    """The whole computed tree plus header, totals, issues. One function, server-side."""
    return worked_out(comp, run_validation)[0]


@transaction.atomic
def worked_out(comp: Computation, run_validation: bool = True) -> tuple[dict, Engine]:
    """What recalculate() returns, and the engine it was worked out with, for whoever goes on with the same figures.

    It also writes: blocks every return has, new findings, the phase. The same return opened twice at one moment (two windows, two
    people) would write them twice, and one of the two would end with an error; so the second waits until the first has finished.
    """
    from apps.documents.validation import run_validations  # late import: documents depends on computation

    from .tree import build_payload
    Computation.objects.select_for_update(no_key=True).filter(pk=comp.pk).values_list("pk").first()
    comp.refresh_from_db()
    ensure_default_blocks(comp)
    with reading():  # no setting and no answer of ITR Info is changed from here on
        rules = rules_for(comp.ay, comp.assessee_status)
        engine = Engine(comp, rules=rules, sheet=sheet_def(comp.ay, comp.assessee_status))
        result = engine.run()
        if comp.client.employee_of_id:  # the salary of an employee in a TDS return: the same figures, but no return to check or to follow
            from apps.tds import salary
            salary.remember(comp, engine, result)
            payload = build_payload(comp, engine, result, [])
            return {**payload, "tree": [n for n in payload["tree"] if n["key"] in salary.ON_SHEET]}, engine
        _section_by_day(comp, engine)
        issues = run_validations(comp, engine, result) if run_validation else []
        pipeline.sync(comp, comp._form.form if run_validation else "")
        return build_payload(comp, engine, result, issues), engine


def totals_snapshot(result) -> dict:
    keys = ["salaries", "house_property", "business", "biz_setoff_disallowed", "capital_gains", "other_sources", "trust_exempt", "hp_setoff_disallowed", "hp_loss_cf", "gti", "via_total",
            "total_income_exact", "total_income", "tax_normal", "rebate_87a", "surcharge", "cess", "tax_on_total_income", "min_tax_excess", "min_tax_credit", "relief_total", "net_tax_liability",
            "tds_tcs", "advance_tax", "total_prepaid", "balance_tax", "interest_234a", "interest_234b", "interest_234c", "fee_234f", "fee_234i", "net_tax_payable", "sa_tax",
            "balance_payable", "std_deduction"]
    return {k: format(result.total(k), "f") for k in keys}


def blockers_of(issues: list[dict]) -> list[dict]:
    """What still holds back the return: errors, and income on the AIS that is missing here without a recorded reason."""
    return [i for i in issues if not i["resolved"] and (i["severity"] == "error" or (i["code"] == "AIS001" and not i["acknowledged"]))]


def ereturn_blockers(comp: Computation) -> list[dict]:
    return blockers_of(recalculate(comp)["issues"])


def assert_ereturn_ready(comp: Computation):
    """Every way out of the software to the portal passes here."""
    blockers = ereturn_blockers(comp)
    if blockers:
        raise BusinessRuleError("The e-return is held back: " + " ".join(i["message"] for i in blockers[:3]) + (f" And {len(blockers) - 3} more." if len(blockers) > 3 else "")
                                + (" Correct the computation, or record the reason in the AIS comparison." if any(i["code"] == "AIS001" for i in blockers) else ""),
                                code="held_back", details={"issues": blockers})


@transaction.atomic
def change_status(comp: Computation, new_status: str, user, filed_on: dt.date | None = None, ack_no: str = "", open_warnings_seen: bool = False) -> Computation:
    """draft -> review -> approved -> filed. Errors block approval. Open warnings do not, but the approver is shown them
    and says so (open_warnings_seen), and the log keeps which they were.
    Approval is maker-checker: the approver must not be the preparer and must hold a reviewer / partner role."""
    from apps.documents.models import ValidationResult

    if comp.client.employee_of_id:
        raise BusinessRuleError("This is the salary of an employee in a TDS return. It is locked when that return is filed, and opened by a correction of it.", code="of_tds", status_code=409)
    if new_status not in STATUS_FLOW:
        raise BusinessRuleError(f"Unknown status '{new_status}'.")
    if new_status not in STATUS_FLOW[comp.status]:
        raise BusinessRuleError(f"A {comp.status} computation cannot move to {new_status}.")
    if new_status == "filed":
        assert_ereturn_ready(comp)
    if new_status == "approved":
        payload = recalculate(comp)
        if payload["errors"]:
            raise BusinessRuleError("Fix the errors in Footnotes / Pending issues before approving.", code="has_errors",
                                    details={"issues": payload["issues"]})
        if not getattr(user, "can_approve", False):
            raise BusinessRuleError("Only a reviewer or partner can approve.", status_code=403)
        if comp.prepared_by_id and comp.prepared_by_id == user.id:
            raise BusinessRuleError("The preparer cannot approve their own computation (maker-checker).", status_code=403)
        pending = list(ValidationResult.objects.filter(computation=comp, resolved=False, rule__severity="warning", acknowledged_at__isnull=True).select_related("rule"))
        if pending and not open_warnings_seen:
            raise BusinessRuleError(f"{len(pending)} warning{'s are' if len(pending) > 1 else ' is'} still open.", code="open_warnings",
                                    details={"warnings": [{"code": r.rule.code, "message": r.message} for r in pending]})
        if pending:
            audit_event(comp, "approve", "Approved with open warnings: " + " | ".join(r.message for r in pending))
        comp.approved_by = user
        comp.approved_at = clock.now()
        comp.settings_used = practice_settings.snapshot(comp)
    if new_status == "draft":
        comp.approved_by = None
        comp.approved_at = None
        comp.settings_used = None
    if new_status == "filed":
        from apps.filing.chain import payable_if_filed_on
        engine = Engine(comp)
        result = engine.run()
        comp.filed_on = filed_on or clock.today()
        worked_to = engine.filing_date()
        if not comp.expected_filing_date and comp.filed_on > engine.due_date():
            ours, then = payable_if_filed_on(comp, comp.filed_on)
            worked_to = comp.filed_on if ours == then else worked_to
        comp.snapshot_totals = {"regime": comp.filing_regime, "ay": comp.ay, "totals": totals_snapshot(result),
                                "typed_over": [{"key": key, "computed": format(v, "f"), "entered": format(engine.typed_over[key, ctx].value, "f")}
                                               for (key, ctx), v in result.computed.items()],
                                "worked_to": worked_to.isoformat(), "frozen_at": timezone.now().isoformat()}
        if comp.filing_section == "139(1)" and comp.filed_on > engine.due_date():
            comp.filing_section = "139(4)"  # filed after the due date: a belated return
    old = comp.status
    comp.status = new_status
    comp.save()
    audit_event(comp, "status", f"{old} -> {new_status}", field="status", old=old, new=new_status)
    if new_status == "filed":
        itr_info.freeze(comp)
        postfiling.begin(comp)
        if ack_no:
            record_acknowledgement(comp, ack_no)
    pipeline.sync(comp)
    return comp
