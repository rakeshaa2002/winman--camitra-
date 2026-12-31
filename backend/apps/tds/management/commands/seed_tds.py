"""manage.py seed_tds -- the Acts, form numbers, rates, limits, due dates and code lists of TDS and TCS. Safe to run again: only what
differs is written, and only on the common rows. A firm's own copies are never touched."""
import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.gst.management.commands.seed_gst import _put
from apps.tds import seed_data as data
from apps.tds.models import TdsCode, TdsDueDate, TdsForm, TdsLaw, TdsLayout, TdsListItem, TdsMenuEntry, TdsParam, TdsRight, TdsRule, TdsScreenRow, TdsTaskStep

OFFICIAL = Path(__file__).resolve().parents[2] / "official"
NUMBERS = ("rate", "limit", "single_limit", "no_pan_rate")


@transaction.atomic
def seed():
    for code, name, start, end, words in data.LAWS:
        _put(TdsLaw, {"code": code}, {"name": name, "valid_from": start, "valid_to": end, "words": words})
        for law, purpose, number, title, certificate, schedule, by, paper in data.FORMS:
            if law == code:
                _put(TdsForm, {"law": law, "purpose": purpose, "valid_from": data.FORM_BEGINS.get((law, purpose), start)},
                     {"valid_to": end, "number": number, "title": title, "certificate": certificate, "schedule": schedule, "identified_by": by, "paper_name": paper, "own_part": data.OWN_PART.get((law, purpose), {})})
    for rule in data.RULES:
        found_by = ("law", "code", "section", "table_ref", "payee", "valid_from")
        values = {f: Decimal(v) if f in NUMBERS and v is not None else v for f, v in rule.items()}
        _put(TdsRule, {"firm": None, "table_ref": "", **{k: values[k] for k in found_by if k in values}}, {k: v for k, v in values.items() if k not in found_by})
    for parameter, option, start, end, value, unit, description, source in data.PARAMS:
        _put(TdsParam, {"firm": None, "parameter": parameter, "option": option, "valid_from": start}, {"valid_to": end, "value": Decimal(value), "unit": unit, "description": description, "source": source})
    for what, purpose, quarter, month, later, day, days, after, start, end, group, description, source in data.DUES:
        _put(TdsDueDate, {"firm": None, "what": what, "purpose": purpose, "group": group, "quarter": quarter, "month": month, "only_for": None, "valid_from": start},
             {"valid_to": end, "months_later": later, "day": day, "days_later": days, "after": after, "description": description, "source": source})
    for place, name, by, what, days, fact in data.STEPS:
        _put(TdsTaskStep, {"firm": None, "name": name}, {"place": place, "by": by, "what": what, "days": days, "fact": fact})
    for role in data.RIGHTS:
        for right, _ in TdsRight.RIGHTS:
            _put(TdsRight, {"firm": None, "role": role, "right": right}, {"allowed": right in data.RIGHTS[role]})
    _codes()
    for row in json.loads((OFFICIAL / "layouts.json").read_text(encoding="utf-8")):
        found_by = {k: row.pop(k) for k in ("law", "purpose", "part", "kind", "version")}
        values = {**row, "valid_from": dt.date.fromisoformat(row["valid_from"]), "valid_to": dt.date.fromisoformat(row["valid_to"]) if row["valid_to"] else None}
        _put(TdsLayout, found_by, values)
    _workspace()


def _codes():
    rows = json.loads((OFFICIAL / "codes.json").read_text(encoding="utf-8"))
    have = {(c.law, c.kind, c.purpose, c.code): c for c in TdsCode.objects.all()}
    new = []
    for position, (law, kind, purpose, code, name, for_codes, group) in enumerate(rows, 1):
        if kind == "SECTION":
            for_codes = data.REMITTANCE_OF.get((law, purpose), {}).get(code, for_codes)
        values = {"name": name, "for_codes": for_codes, "group": group[:60], "position": position}
        row = have.get((law, kind, purpose, code))
        if row is None:
            new.append(TdsCode(law=law, kind=kind, purpose=purpose, code=code, **values))
        elif any(getattr(row, f) != v for f, v in values.items()):
            TdsCode.objects.filter(pk=row.pk).update(**values)
    TdsCode.objects.bulk_create(new, batch_size=500)


def _workspace():
    """The rows, lists and menus of the workspace, from the owner's sample. What a firm added to a list (F3) has the firm on it and stays."""
    given = json.loads((OFFICIAL / "work.json").read_text(encoding="utf-8"))
    kept: dict = {TdsListItem: set(), TdsScreenRow: set(), TdsMenuEntry: set()}

    def put(model, key: dict, values: dict):
        _put(model, key, values)
        kept[model].add(model.objects.get(**key).pk)
        return key
    for r in given["lists"]:
        put(TdsListItem, {"firm": None, "list_code": r["list"], "law": r["law"], "label": r["label"]}, {"position": r["position"], "code": r["code"], "source": r["source"]})
    for r in given["rows"]:
        put(TdsScreenRow, {"screen": r["screen"], "purpose": r["purpose"], "part": r["part"], "key": r["key"]},
            {"position": r["position"], "label": r["label"], "old_label": r["old_label"], "list_code": r["list"], "shown_when": r["when"], "flags": r["flags"], "source": r["source"]})
    made: list = []
    for r in given["menus"]:
        key = {"menu": r["menu"], "parent": made[r["parent"]] if r["parent"] is not None else None, "position": r["position"]}
        put(TdsMenuEntry, key, {"label": r["label"], "key": r["key"], "act": r["act"], "only": r["only"], "off": r["off"], "flags": r["flags"], "source": r["source"]})
        made.append(TdsMenuEntry.objects.get(**key))
    for model, ids in kept.items():
        for gone in model.objects.exclude(pk__in=ids).filter(**({"firm": None} if model is TdsListItem else {})):
            gone.delete()


class Command(BaseCommand):
    help = "Loads the TDS and TCS tables: Acts, forms, rates and limits by date, due dates, official codes, rights."

    def handle(self, *args, **options):
        seed()
        self.stdout.write(f"TDS tables ready: {TdsRule.objects.filter(firm=None).count()} rates, {TdsDueDate.objects.filter(firm=None).count()} due dates, {TdsCode.objects.count()} codes.")
