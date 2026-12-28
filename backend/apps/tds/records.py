"""
A record as plain data, and back again: what a return was on the day of filing, and what a correction can be taken back to.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

STAMPS = ("created_at", "updated_at", "created_by", "updated_by")


def _names(record) -> list:
    return [f for f in record._meta.concrete_fields if f.name not in STAMPS and f.name not in getattr(record, "audit_exclude", ())]


def plain(value):
    if isinstance(value, Decimal):
        return f"{value:f}"
    if isinstance(value, dt.date | dt.datetime):
        return value.isoformat()
    return value


def dump(record) -> dict:
    return {f.attname: plain(getattr(record, f.attname)) for f in _names(record)}


def put_back(record, held: dict):
    """The fields of the record as they were. It is not saved here."""
    for f in _names(record):
        if f.attname in held and not f.primary_key:
            setattr(record, f.attname, f.to_python(held[f.attname]) if f.remote_field is None else held[f.attname])
    return record
