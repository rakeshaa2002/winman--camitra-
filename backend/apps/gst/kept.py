"""
What is kept with a return because it cannot be made again (GstKeptFile).

  before_destroying()  called by a row just before it is deleted for good. So no deletion goes round the record: the rule is
                       in the row itself (PortalRow.remove, PortalRow.delete)
  one_record()         everything that is destroyed inside the block becomes one record instead of one for each row
  keep()               any other record: the errors a check found, the file made for the portal, a report, a filed copy

A record is written in the same transaction as what it records: if it cannot be written, nothing is destroyed. It is opened
on the screen once (unseen, seen), and can be had as an Excel file whenever it is needed again.
"""
from __future__ import annotations

import datetime as dt
import io
import json
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from .models import FORM_NAMES, GstKeptFile, GstRegistration, GstReturn, PortalRow
from .models import _plain as _short

_box: ContextVar[dict | None] = ContextVar("gst_rows_being_destroyed", default=None)
ROW_COLUMNS = ["Table", "Row", "Customer / supplier", "Date", "State of supply", "Tax Rate (%)", "Taxable value", "IGST", "Central Tax", "State Tax", "Cess", "Document value", "On the portal", "Everything else"]
AMOUNTS = ("taxable_value", "igst", "cgst", "sgst", "cess")
SHOWN = 2000  # rows of a record that go to the screen; the Excel file has them all


def _plain(value):
    if isinstance(value, Decimal):
        return f"{value:f}"
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def lines_of(row: PortalRow) -> list[list]:
    """One line of the record for each rate of the row, with everything that was in it."""
    from . import entries, forms
    grid = next((g for g in forms.ALL_GRIDS if g.table == row.TABLE), None)
    name = (grid.title if grid and grid.title else "") or row.TABLE
    rest = {entries.label(type(row), n): _plain(getattr(row, n)) for n in row.names() if n not in ("counterparty_name", "doc_date", "place_of_supply", "invoice_value") and getattr(row, n) not in ("", None, False)}
    head = [f"{row.TABLE} {name}".strip() if name != row.TABLE else row.TABLE, entries.said_key(row), getattr(row, "counterparty_name", ""), _plain(getattr(row, "doc_date", None) or getattr(row, "supply_from", None)) or "",
            getattr(row, "place_of_supply", "")]
    tail = [_plain(getattr(row, "invoice_value", "")), row.get_portal_state_display(), json.dumps(rest, ensure_ascii=False, default=str)]
    lines = row.all_lines()
    if not lines:
        return [[*head, _short(getattr(row, "gst_rate", "")), *[_plain(getattr(row, a, "")) for a in AMOUNTS], *tail]]
    return [[*head, _short(x.gst_rate), *[_plain(getattr(x, a)) for a in AMOUNTS], *tail] for x in lines]


def keep(reg: GstRegistration, kind: str, title: str, ret: GstReturn | None = None, request=None, message: str = "", notes=(), columns=(), rows=(), raw: bytes | None = None, raw_name: str = "", raw_type: str = "", more: dict | None = None, seen: bool = False) -> GstKeptFile:
    """seen: the screen that made it says so itself, in a line; it is not opened over the work."""
    content = {"message": message, "notes": [n for n in notes if n], "columns": list(columns), "rows": [list(r) for r in rows], **(more or {})}
    return GstKeptFile.objects.create(firm=reg.firm, registration=reg, ret=ret, request=request, kind=kind, title=title[:200], content=content, raw=raw, raw_name=raw_name[:120], raw_type=raw_type[:80], seen_at=timezone.now() if seen else None)


@contextmanager
def one_record(ret: GstReturn, why: str, request=None, kind: str = GstKeptFile.DELETED_ROWS, title: str = "", notes=(), raw: bytes | None = None, raw_name: str = "", raw_type: str = "", seen: bool = False):
    """Rows destroyed inside the block are kept as one record. The box that comes back has it, as box["kept"], when the block is over."""
    if _box.get() is not None:  # a block inside a block: the outer one keeps everything
        yield _box.get()
        return
    box: dict = {"rows": [], "kept": None}
    token = _box.set(box)
    try:
        yield box
    finally:
        _box.reset(token)
    if box["rows"]:
        box["kept"] = _deleted(ret, box["rows"], why, request, kind, title, notes, raw, raw_name, raw_type, seen)


def before_destroying(row: PortalRow):
    box = _box.get()
    if box is not None:
        box["rows"] += lines_of(row)
    else:
        _deleted(row.ret, lines_of(row), "Deleted by hand.", None, GstKeptFile.DELETED_ROWS, "")


def _deleted(ret, lines, why, request, kind, title, notes=(), raw=None, raw_name="", raw_type="", seen=False) -> GstKeptFile:
    n = len({(x[0], x[1]) for x in lines})
    return keep(ret.registration, kind, title or f"{n} row{'s' if n != 1 else ''} deleted from {ret}", ret, request, why, ("This is the record of what they were. Only Undo brings a row back, in the table it was deleted from and within a day.", *notes), ROW_COLUMNS, lines, raw, raw_name, raw_type, seen=seen)


def rows_record(ret: GstReturn, rows: list[PortalRow], kind: str, title: str, message: str, notes=(), request=None, raw=None, raw_name="", raw_type="") -> GstKeptFile:
    """A record of rows that are still there: what a return held at a moment."""
    return keep(ret.registration, kind, title, ret, request, message, notes, ROW_COLUMNS, [x for r in rows for x in lines_of(r)], raw, raw_name, raw_type)


# ---------------------------------------------------------------- showing them

def head(k: GstKeptFile) -> dict:
    return {"id": k.id, "kind": k.kind, "kind_label": k.get_kind_display(), "title": k.title, "at": k.created_at, "by": k.created_by.username if k.created_by_id else "", "return": k.ret_id, "request": k.request_id,
            "rows": len((k.content or {}).get("rows") or []), "file": k.raw_name, "seen": k.seen_at is not None}


def as_json(k: GstKeptFile) -> dict:
    c = k.content or {}
    rows = c.get("rows") or []
    return {**head(k), "of": f"{FORM_NAMES[k.ret.form]} {k.ret.period.label}" if k.ret_id else "", "gstin": k.registration.gstin, "message": c.get("message", ""), "notes": c.get("notes") or [], "columns": c.get("columns") or [],
            "lines": rows[:SHOWN], "more": max(0, len(rows) - SHOWN), "facts": c.get("facts") or []}


def unseen(ret: GstReturn) -> list[dict]:
    """Records nobody has been shown yet, oldest first: the screen opens them."""
    return [head(k) for k in ret.kept.filter(seen_at=None).exclude(kind__in=(GstKeptFile.UPLOAD_FILE, GstKeptFile.FILED_COPY, GstKeptFile.SUMMARY_OF)).select_related("created_by").order_by("id")]


def seen(k: GstKeptFile) -> GstKeptFile:
    if k.seen_at is None:
        k.seen_at = timezone.now()
        k.save(update_fields=["seen_at"])
    return k


def workbook(k: GstKeptFile) -> tuple[str, bytes]:
    """The record as an Excel file: what it says, then the table."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    c = k.content or {}
    book = Workbook()
    sheet = book.active
    sheet.title = "Record"
    top = [k.title, f"{k.registration.gstin}{' · ' + str(k.ret) if k.ret_id else ''} · {timezone.localtime(k.created_at):%d-%m-%Y %H:%M}{' · ' + k.created_by.username if k.created_by_id else ''}", c.get("message", ""), *(c.get("notes") or [])]
    for text in [t for t in top if t]:
        sheet.append([text])
    sheet["A1"].font = Font(bold=True)
    sheet.append([])
    if c.get("columns"):
        sheet.append(c["columns"])
        for cell in sheet[sheet.max_row]:
            cell.font = Font(bold=True)
        for row in c.get("rows") or []:
            sheet.append([_cell(v) for v in row])
    out = io.BytesIO()
    book.save(out)
    return f"{k.get_kind_display()} {k.id}.xlsx".replace(" ", "-"), out.getvalue()


def _cell(value):
    """Figures as numbers, so that they can be added up in the file."""
    if isinstance(value, str) and value and value.replace(".", "", 1).replace("-", "", 1).isdigit() and not (len(value) > 1 and value[0] == "0" and "." not in value):
        try:
            return float(value)
        except ValueError:
            return value
    return value


def original(k: GstKeptFile) -> tuple[str, str, bytes]:
    if not k.raw:
        raise BusinessRuleError("There is no file with this record.", status_code=404)
    return k.raw_name or f"kept-{k.id}", k.raw_type or "application/octet-stream", bytes(k.raw)
