"""
Tables 12 and 13 of GSTR-1 (the HSN-wise summary and the documents issued) go to the portal as a whole.

The other tables go row by row. The HSN-wise summary cannot: most of its lines are worked out from the invoices and are no rows
of their own, and with one more invoice a line that was sent before is another one. So whenever something in one of the two has
changed since the portal took it, the whole table is in the upload again, as it is now.

  now()     what the two tables have, line by line, as they would be sent
  taken()   what the portal took of them last
  due()     the tables that have to go with an upload
  load()    everything an upload of GSTR-1 carries
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from . import entries, forms, hsn, sums
from .models import DELETING, PROCESSED, REPORT_READY, UPLOAD, GstDocument, GstHsn, GstKeptFile, GstReturn, PortalRow, _plain

TABLES = (GstHsn.TABLE, GstDocument.TABLE)
SUMS = ("quantity", "taxable_value", *sums.HEADS)
NOT_COMPARED = ("key", "delete", "amendment", "lines")


def _summary(ret: GstReturn) -> list[GstHsn]:
    """The lines from the invoices and those typed here, added up: the portal takes one line for a code, a unit and a rate."""
    found: dict[tuple, dict] = {}
    for x in [*hsn.from_invoices(ret)[0], *({n: getattr(r, n) for n in (*GstHsn.KEY, *GstHsn.VALUES)} for r in hsn._typed(ret))]:
        line = found.setdefault(tuple(x[n] for n in GstHsn.KEY), {"description": x["description"], "is_service": x["is_service"], **dict.fromkeys(SUMS, Decimal(0))})
        for name in SUMS:
            line[name] += x[name]
    return [GstHsn(ret=ret, **dict(zip(GstHsn.KEY, key, strict=True)), **line) for key, line in sorted(found.items(), key=lambda x: (x[0][0], x[0][1], x[0][3], x[0][2]))]


def rows(ret: GstReturn, table: str) -> list[PortalRow]:
    if table == GstHsn.TABLE:
        return _summary(ret)
    return list(GstDocument.objects.filter(ret=ret).exclude(portal_state=DELETING).order_by("nature", "from_no", "id"))


def _content(lines: list[PortalRow]) -> list[dict]:
    return [{k: _plain(v) for k, v in entries.row_for_portal(r).items() if k not in NOT_COMPARED} for r in lines]


def now(ret: GstReturn) -> dict[str, list[PortalRow]]:
    has = {g.table for s in forms.of_period(ret.form, ret.period) for g in s.grids} if ret.form in sums.FORM_OF_SALES else set()
    return {table: rows(ret, table) for table in TABLES if table in has}


def taken(ret: GstReturn) -> dict[str, list]:
    """What the portal took of the two tables last, since the last reset."""
    sent = ret.requests.filter(direction=UPLOAD, dataset="MAIN", status__in=(PROCESSED, REPORT_READY), released_at=None)
    reset = ret.kept.filter(kind=GstKeptFile.RESET_CLEARED).order_by("-id").values_list("created_at", flat=True).first()
    if reset:
        sent = sent.filter(submitted_at__gt=reset)
    out: dict[str, list] = {}
    for held in sent.order_by("id").values_list("whole", flat=True):
        out.update(held or {})
    return out


def due(ret: GstReturn, going: list[PortalRow]) -> dict[str, list[PortalRow]]:
    """The tables an upload has to carry: what is in them is not what the portal has. An empty one: the portal has it still,
    and it is to be taken away there."""
    out: dict[str, list[PortalRow]] = {}
    before = taken(ret) if ret.pk else {}
    for table, lines in now(ret).items():
        if any(r.TABLE == table for r in going) or _content(lines) != before.get(table, []):
            out[table] = lines
    return out


def load(ret: GstReturn, going: list[PortalRow]) -> tuple[list[dict], dict[str, list]]:
    """(the rows for the file, the tables that go as a whole, as they are kept with the upload)."""
    tables: defaultdict[str, list] = defaultdict(list)
    for table, lines in due(ret, going).items():
        tables[table] = [entries.row_for_portal(r) for r in lines] or [{"table": table, "key": "", "delete": True, "emptied": True}]
    data = [entries.row_for_portal(r) for r in going if r.TABLE not in tables]
    kept = {table: [{k: _plain(v) for k, v in x.items() if k not in NOT_COMPARED} for x in lines if not x.get("emptied")] for table, lines in tables.items()}
    return [*data, *(x for lines in tables.values() for x in lines)], kept


def names(ret: GstReturn, tables) -> list[str]:
    """The tables in words."""
    return [forms.label(ret.form, table, ret.period) for table in TABLES if table in tables]
