"""manage.py seed_sheet [--ay 2026-27] -- load the computation sheet definition (sheet_node). Re-runnable."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.computation import picker_catalogue, section_seed, sheet_seed
from apps.computation.engine import validate_sheet
from apps.computation.heads import HEADS
from apps.computation.models import SheetNode, StatusHead
from apps.core.statuses import ALL_STATUSES, INDIVIDUAL, every_status
from apps.taxrules.seed_data import TDS_SALARY_YEARS

OPTION_FIELDS = {
    "col": "value_col", "mirror": "mirror_col", "style": "label_style", "formula": "formula", "vis": "regime_visibility",
    "rule": "rule_section", "sched": "schedule_code", "sec": "section_ref_key", "doc": "required_document_type",
    "docreq": "document_required", "rep": "is_repeatable", "max": "max_instances", "default": "default_instances",
    "ins": "is_insertable", "na": "unavailable", "hidden": "hidden", "nonzero": "show_if_nonzero", "tint": "warning_tint",
    "old_label": "label_old", "neg_label": "label_if_negative", "itr": "itr_field_map", "help": "help_text",
    "st": "status_visibility", "when": "visibility_predicate", "imp": "import_authority", "avail": "available_to",
    "names": "status_labels", "inst": "instance_label", "why": "rule_text", "more": "long_help", "over": "typed_over",
    "one": "one_of", "forms": "itr_forms", "heads": "heads", "fold": "fold_empty",
}
DEFAULTS = {
    "value_col": None, "mirror_col": None, "label_style": "normal", "formula": "", "regime_visibility": "both",
    "rule_section": "", "schedule_code": "", "section_ref_key": "", "required_document_type": "",
    "document_required": "none", "is_repeatable": False, "max_instances": None, "default_instances": 0,
    "is_insertable": False, "hidden": False, "show_if_nonzero": False, "warning_tint": False, "label_old": "",
    "label_if_negative": "", "itr_field_map": "", "help_text": "", "unavailable": "",
    "visibility_predicate": "", "available_to": [], "status_labels": {}, "instance_label": "", "rule_text": {}, "long_help": "", "typed_over": "",
    "one_of": "", "itr_forms": [], "heads": [], "fold_empty": [],
}


def import_authority(node_type: str) -> str:
    """Unless the definition says otherwise: a row a person fills may be filled by an import, a computed one never."""
    return "SOURCE" if node_type in ("input", "schedule", "repeat_slot", "option") else "ENGINE"


def fields_of(node_type: str, opts: dict) -> dict:
    fields = {**DEFAULTS, "status_visibility": every_status(), "import_authority": import_authority(node_type)}
    fields.update({OPTION_FIELDS[k]: v for k, v in opts.items()})
    if isinstance(fields["rule_text"], str):
        fields["rule_text"] = {"": fields["rule_text"]}
    if "over" not in opts and node_type == "computed" and fields["label_style"] == "normal" and not fields["hidden"]:
        fields["typed_over"] = "plus"  # a figure worked out by a rule; a total ("computed", "total") only adds up other rows
    return fields


def seed_heads(ay: str):
    """A line of status_head for every status and head, open or closed."""
    for head, _ in HEADS:
        shut, reason = sheet_seed.CLOSED_HEADS.get(head, ((), ""))
        for status in ALL_STATUSES:
            StatusHead.objects.update_or_create(ay=ay, status=status, head=head, defaults={"available": status not in shut, "reason": reason if status in shut else ""})


def seed(ay=sheet_seed.AY) -> int:
    if ay != sheet_seed.AY and ay not in TDS_SALARY_YEARS:
        raise CommandError(f"Sheet definition exists only for AY {sheet_seed.AY}")
    with transaction.atomic():
        seed_heads(ay)
        by_key = {}
        keys = []
        from_form = section_seed.of_form()
        for order, (key, parent, label, node_type, opts) in enumerate(sheet_seed.NODES, start=1):
            unknown = set(opts) - set(OPTION_FIELDS)
            if unknown:
                raise CommandError(f"{key}: unknown options {unknown}")
            fields = fields_of(node_type, opts)
            if fields["required_document_type"] and fields["document_required"] == "none":
                fields["document_required"] = "recommended"
            fields.update(parent=by_key[parent] if parent else None, sort_order=order * 10, label=label, node_type=node_type, section_ref_key=section_seed.section_of(key, opts, from_form))
            node, _ = SheetNode.objects.update_or_create(ay=ay, key=key, defaults=fields)
            by_key[key] = node
            keys.append(key)
        order = len(sheet_seed.NODES) + 1
        for slot, (title, options) in picker_catalogue.SLOTS.items():
            order += 1
            parent, _ = SheetNode.objects.update_or_create(ay=ay, key=slot, defaults={
                **fields_of("picker_slot", {}), "parent": None, "sort_order": order * 10, "label": title, "node_type": "picker_slot", "schedule_code": slot.split(".")[0]})
            keys.append(slot)
            for kind, label, opts in options:
                order += 1
                fields = fields_of("option", opts)
                if fields["required_document_type"]:
                    fields["document_required"] = "recommended"
                fields.update(parent=parent, sort_order=order * 10, label=label, node_type="option", value_col=1, section_ref_key=section_seed.section_of(f"{slot}.{kind}", opts, from_form, slot))
                SheetNode.objects.update_or_create(ay=ay, key=f"{slot}.{kind}", defaults=fields)
                keys.append(f"{slot}.{kind}")
        stale = SheetNode.objects.filter(ay=ay).exclude(key__in=keys)
        if stale.exists():
            stale.update(parent=None)
            stale.delete()
        problems = validate_sheet(ay, ALL_STATUSES if ay == sheet_seed.AY else (INDIVIDUAL,))
        if problems:
            raise CommandError("Sheet is inconsistent: " + "; ".join(problems))
    return len(keys)


class Command(BaseCommand):
    help = "Seed the computation sheet definition for an AY."

    def add_arguments(self, parser):
        parser.add_argument("--ay", default=sheet_seed.AY)

    def handle(self, *args, **opts):
        n = seed(opts["ay"])
        self.stdout.write(self.style.SUCCESS(f"Sheet for AY {opts['ay']}: {n} nodes, formulas validated, no cycles."))
        for ay in TDS_SALARY_YEARS:
            if ay != opts["ay"]:
                self.stdout.write(f"Sheet for AY {ay}: {seed(ay)} nodes, for the salary of TDS returns only")
