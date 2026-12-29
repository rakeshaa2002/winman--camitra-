"""manage.py seed_gst -- rates, limits, states, forms and due dates of GST. Safe to run again: a row is found by its key and
date and brought up to date, and rows added by hand for other dates are left alone."""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.gst import seed_data as data
from apps.gst import seed_lists
from apps.gst.models import (GstCellRule, GstFilingRule, GstFormLine, GstFormRule, GstFormSchedule, GstFormTransport, GstFormYear, GstListItem, GstRateParam, GstState,
                             GstTransport)


def _put(model, key: dict, values: dict):
    """Writes only what differs, so that running it again leaves no trace in the change log."""
    row = model.objects.filter(**key).first()
    if row is None:
        row = model(**key)
    elif all(getattr(row, f) == v for f, v in values.items()):
        return
    for f, v in values.items():
        setattr(row, f, v)
    row.save()


def fill_lists(model) -> int:
    """The lists of the dropdowns that are not in the table yet. A list that is there was perhaps changed by the firm (the text
    of an entry, its place, an end), so it is left as it is."""
    there = set(model.objects.values_list("list_code", flat=True))
    new = [model(list_code=code, sort_order=order, label=label, portal_code=stored, valid_from=start, valid_to=end, source=source, note=seed_lists.NOTES.get((code, stored), "")) for code, order, label, stored, start, end, source in seed_lists.rows() if code not in there]
    model.objects.bulk_create(new)
    return len(new)


@transaction.atomic
def seed():
    for parameter, option, start, end, value, unit, description, law in data.PARAMS:
        _put(GstRateParam, {"parameter": parameter, "option": option, "valid_from": start}, {"valid_to": end, "value": Decimal(value), "unit": unit, "description": description, "law_reference": law})
    for code, name, start, end, group, registers in [*((c, n, data.START, None, g, True) for c, n, g in data.STATES), *data.STATES_BY_DATE]:
        _put(GstState, {"code": code, "valid_from": start}, {"name": name, "valid_to": end, "due_group": group, "registers": registers})
    fill_lists(GstListItem)
    found_by = ("form", "tax_payer_type", "scheme", "month_in_quarter", "due_group", "valid_from")
    for rule in data.FORM_RULES:
        _put(GstFormRule, {k: rule[k] for k in found_by}, {k: v for k, v in rule.items() if k not in found_by})
    for form, cells, start, reason in data.CELL_RULES:
        _put(GstCellRule, {"form": form, "cells": cells, "valid_from": start}, {"reason": reason})
    for form, start, step, words, replaces, law in data.FILING_RULES:
        _put(GstFilingRule, {"form": form, "valid_from": start}, {"no_return_at": step, "words": words, "upload_replaces": replaces, "law_reference": law})
    _annual()
    for code, rank, note in data.TRANSPORTS:
        _put(GstTransport, {"code": code}, {"rank": rank, "note": note})
    for form, transport, supported, note in data.FORM_TRANSPORTS:
        _put(GstFormTransport, {"form": form, "transport": transport}, {"supported": supported, "note": note})


def _annual():
    """What GSTR-9 and GSTR-9C consist of, year by year."""
    for form, first, last, certification, signed_by, filed_by, documents, law in data.FORM_YEARS:
        start, end = data._span(first, last)
        _put(GstFormYear, {"form": form, "valid_from": start}, {"valid_to": end, "certification": certification, "signed_by": signed_by, "filed_by": filed_by, "documents": documents, "law_reference": law})
    for position, (form, key, label, ref, kind, years, notes) in enumerate(data.FORM_SCHEDULES, 1):
        for first, last, optional in years:
            start, end = data._span(first, last)
            _put(GstFormSchedule, {"form": form, "key": key, "valid_from": start}, {"valid_to": end, "label": label, "ref": ref, "kind": kind, "position": position, "optional": optional, "notes": notes})
    for position, (form, schedule, key, ref, label, block, section, columns, years, folds_into, more) in enumerate(data.FORM_LINES, 1):
        for first, last, optional in years:
            start, end = data._span(first, last)
            _put(GstFormLine, {"form": form, "key": key, "valid_from": start}, {
                "valid_to": end, "schedule": schedule, "ref": ref, "label": label, "block": block, "section": section, "columns": columns, "position": position, "optional": optional, "folds_into": folds_into,
                "rate": Decimal(more["rate"]) if more.get("rate") else None, "reverse_charge": bool(more.get("rc")), "note": more.get("note", ""), "law_reference": more.get("law", "")})


class Command(BaseCommand):
    help = "Loads the GST tables: rates and limits by date, states, forms with due dates, ways to reach the portal."

    def handle(self, *args, **options):
        seed()
        self.stdout.write(f"GST tables ready: {GstRateParam.objects.count()} rates and limits, {GstState.objects.count()} states, {GstFormRule.objects.count()} form rules.")
