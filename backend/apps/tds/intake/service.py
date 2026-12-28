"""What the screens of the import ask for: bring files in, look through them, correct cells, save, take back."""
from __future__ import annotations

import io
import re
import uuid
import zipfile

from django.core.files.base import ContentFile
from django.db import transaction

from apps.core import statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, audit_event
from apps.gst.intake import sheets
from apps.imports import staging
from apps.imports.models import StagedImport, StagedItem

from .. import deductor, law, returns
from ..models import TanRegistration, TdsReturn
from ..rights import masked
from . import book, columns, jobs, own, paid, salary_book, undo
from . import run as work
from .importers import BOOK, FILE, OWN, PAID
from .run import ADD, CHALLAN, HEAD, REPLACE, ROW, SALARY_ROW, TABLES
from .textfile import is_return_file

MOST_BYTES = 20 * 1024 * 1024
MOST_FILES = 200
READ_AT_ONCE = 400 * 1024  # bytes that are read while the person waits
PAGE = 200
MODES = (ADD, REPLACE)
EXCEL_OLD = b"\xd0\xcf\x11\xe0"


# ---------------------------------------------------------------- files in

def kind_for(name: str, raw: bytes) -> str:
    """Which of the four kinds a file is, by what is in it."""
    if sheets.is_workbook(raw):
        from openpyxl import load_workbook
        names = load_workbook(io.BytesIO(raw), read_only=True).sheetnames
        return BOOK if book.is_ours({n: [] for n in names}) else OWN
    if raw.startswith(b"%PDF") or name.lower().endswith(".csi"):
        return PAID
    if raw.startswith(b"PK"):
        return PAID if _only_pdf(raw) else FILE
    if raw.startswith(EXCEL_OLD):
        return OWN
    return FILE if is_return_file(raw[:4000].decode("latin-1")) or name.lower().endswith((".tds", ".fvu", ".txt")) else OWN


def _only_pdf(raw: bytes) -> bool:
    try:
        names = [n for n in zipfile.ZipFile(io.BytesIO(raw)).namelist() if not n.endswith("/")]
    except zipfile.BadZipFile:
        return False
    return bool(names) and all(n.lower().endswith(".pdf") for n in names)


def _unpacked(files: list[tuple[str, bytes]], kind: str) -> list[tuple[str, bytes]]:
    """A zip with several return files is taken apart. One with a password is left for later: the password is asked for."""
    out = []
    for name, raw in files:
        if raw.startswith(b"PK") and not sheets.is_workbook(raw) and kind != PAID:
            try:
                inside = sheets.unpack(name, raw)
            except staging.Unreadable:
                inside = []
            if len(inside) > 1:
                out += inside
                continue
        out.append((name, raw))
    return out


def _receipts_together(files: list[tuple[str, bytes]], kind: str, ret) -> list[tuple[str, bytes]]:
    """Several receipts chosen at once are one list of challans, not one import each."""
    single = [f for f in files if f[1].startswith(b"%PDF")] if ret is not None and kind in ("", PAID) else []
    if len(single) < 2:
        return files
    held, names = io.BytesIO(), set()
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as z:
        for n, (name, raw) in enumerate(single, 1):
            z.writestr(name if name not in names else f"{n} {name}", raw)
            names.add(name)
    return [*(f for f in files if f not in single), (f"{len(single)} receipts.zip", held.getvalue())]


def upload(firm, user, files: list[tuple[str, bytes]], *, ret: TdsReturn | None = None, kind: str = "", password: str = "") -> list[StagedImport]:
    if not files:
        raise BusinessRuleError("Choose a file.")
    if kind and kind not in (BOOK, OWN, FILE, PAID):
        raise BusinessRuleError("Pick what the file is.")
    for name, raw in files:
        if len(raw) > MOST_BYTES:
            raise BusinessRuleError(f"{name}: larger than {MOST_BYTES // 1024 // 1024} MB.")
        if not raw.strip():
            raise BusinessRuleError(f"{name}: this file is empty.")
    files = _receipts_together(_unpacked(files, kind), kind, ret)
    if len(files) > MOST_FILES:
        raise BusinessRuleError(f"{len(files)} files at once are too many. Take up to {MOST_FILES}.")
    batch, out = uuid.uuid4().hex[:12] if len(files) > 1 else "", []
    for name, raw in files:
        what = kind or (kind_for(name, raw) if ret else FILE)
        with transaction.atomic():
            imp = StagedImport(firm=firm, kind=what, original_name=name[-255:], batch=batch, tds_ret=ret, tds_tan=ret.tan if ret else None, client=ret.tan.client if ret else None, status="reading")
            imp.file.save(re.sub(r"[^A-Za-z0-9._-]", "_", name)[-120:], ContentFile(raw), save=False)
            imp.save()
        out.append(imp)
    begin(out, user, {"read": True, "password": password}, later=sum(len(raw) for _, raw in files) > READ_AT_ONCE)
    return out


def begin(imps: list[StagedImport], user, options: dict | None = None, *, later: bool = False):
    """Reads (if it was not read yet) and looks through."""
    options = options or {}
    if options.get("read") and not later:
        for imp in imps:
            staging.process(imp, None, options.get("password", ""))
        options = {k: v for k, v in options.items() if k not in ("read", "password")}
        imps = [i for i in imps if i.status == "parsed"]
    return jobs.begin(imps, jobs.REVIEW, user, options, later=later) if imps else None


def stored(imp: StagedImport) -> bytes:
    with imp.file.open("rb") as fh:
        return fh.read()


# ---------------------------------------------------------------- whose it is

def find_tan(imp: StagedImport):
    """For a return file: its TAN among those of the firm. imp.tds_tan is the TAN it was brought to, if any."""
    who = imp.layout["who"]
    here = TanRegistration.objects.filter(firm=imp.firm, tan=who["tan"]).select_related("client").first()
    name = f" ({who['name']})" if who["name"] else ""
    if imp.tds_tan_id and (here is None or here.pk != imp.tds_tan_id):
        imp.status = "refused"
        imp.error = f"This file is of TAN {masked(who['tan'])}{name}, and the open return is of {masked(imp.tds_tan.tan)}, {imp.tds_tan.client.name}. Nothing of it is taken here."
    elif here is None:
        imp.status, imp.error = "unmatched", f"TAN {masked(who['tan'])}{name} is not in CA Mitra yet."
    else:
        imp.tds_tan, imp.client, imp.status, imp.error = here, here.client, "parsed", ""


def offers(imp: StagedImport) -> dict:
    """What can be done with a file of a TAN that is not the open one, or not here yet."""
    who = (imp.layout or {}).get("who")
    if not who or imp.status not in ("refused", "unmatched"):
        return {}
    here = TanRegistration.objects.filter(firm=imp.firm, tan=who["tan"]).select_related("client").first()
    if here:
        return {"move": {"tan": here.pk, "client_name": here.client.name}} if here.pk != imp.tds_tan_id else {}
    client = Client.objects.filter(firm=imp.firm, pan=who["pan"]).first() if who["pan"] else None
    if client:
        return {"client": {"id": client.pk, "name": client.name}}
    letter = who["pan"][3:4]
    return {"new": {"name": who["name"], "pan": masked(who["pan"]) if who["pan"] else "", "statuses": [{"value": k, "label": s.label, "fits": bool(letter) and letter in s.pan, "born": s.born} for k, s in statuses.TABLE.items()]}}


@transaction.atomic
def place(imp: StagedImport, user, data: dict) -> StagedImport:
    """{move: true} | {client: id} | {new: {name, status, date, pan}}: where the file belongs. Then it is looked through."""
    _open(imp)
    who, offered = (imp.layout or {}).get("who"), offers(imp)
    if not who or not offered:
        raise BusinessRuleError("This file has its place already.")
    if data.get("move"):
        if "move" not in offered:
            raise BusinessRuleError("This TAN is not in CA Mitra yet.")
    else:
        if data.get("client"):
            client = Client.objects.filter(firm=imp.firm, pk=data["client"]).first()
            if client is None:
                raise BusinessRuleError("Client not found.", status_code=404)
            if who["pan"] and client.pan != who["pan"]:
                raise BusinessRuleError(f"The file is of PAN {masked(who['pan'])}, and {client.name} has another PAN. Pick the right client, or add a new one.")
        elif isinstance(data.get("new"), dict):
            client = _new_client(imp, who, data["new"])
        else:
            raise BusinessRuleError("Say where this file belongs.")
        head = imp.items.filter(group=HEAD).first()
        returns.add_tan(client, {"tan": who["tan"], "deductor_type": _type_of(imp, head), "branch": (head.data["cells"].get("branch") or "")[:75] if head else ""})
    imp.tds_tan = imp.tds_ret = None
    find_tan(imp)
    imp.save()
    begin([imp], user)
    imp.refresh_from_db()
    return imp


def _type_of(imp: StagedImport, head: StagedItem | None) -> str:
    kind = (head.data["cells"].get("deductor_type") or "") if head else ""
    return kind if law.code_name("DEDUCTOR", law.of_year(imp.layout["period"]["fy"]).code, kind) else ""


def _new_client(imp: StagedImport, who: dict, given: dict) -> Client:
    from apps.core.serializers import ClientSerializer
    s = ClientSerializer(data={"name": given.get("name") or who["name"], "pan": who["pan"] or given.get("pan") or "", "assessee_status": given.get("status") or "", "date_of_birth": given.get("date") or ""})
    if not s.is_valid():
        field, said = next(iter(s.errors.items()))
        label = {"date_of_birth": "Date of birth or formation", "pan": "PAN", "assessee_status": "Status", "name": "Name"}.get(field, field)
        raise BusinessRuleError(f"{label}: {said[0] if isinstance(said, list) else said}")
    if Client.objects.filter(firm=imp.firm, pan=s.validated_data["pan"]).exists():
        raise BusinessRuleError("There is a client with this PAN already. Pick that client.", code="twice", status_code=409)
    return s.save(firm=imp.firm)


def ret_of(imp: StagedImport) -> TdsReturn:
    """The return an import goes into. A return file names it itself; the first time it is made."""
    period = (imp.layout or {}).get("period")
    if not period:
        return imp.tds_ret
    ret = returns.latest(imp.tds_tan, period["purpose"], period["fy"], period["quarter"])
    if ret is not None and ret.locked:
        raise BusinessRuleError(f"Form {period['form']} of Q{period['quarter']} {period['fy']} is filed here already. A filed return is changed by a correction.", code="locked", status_code=409)
    return ret or returns.open_(imp.tds_tan, period["purpose"], period["fy"], period["quarter"])


# ---------------------------------------------------------------- the three jobs (jobs.py)

def review(imp: StagedImport, user, options: dict, tell=None):
    """What cannot go in at all is said on the import itself: one bad file does not stop the others."""
    if options.get("read"):
        if tell:
            tell("Reading the file", now=True)
        staging.process(imp, None, options.get("password", ""))
    if imp.status != "parsed":
        return
    mode = options.get("mode") or (imp.outcome or {}).get("mode") or ADD
    try:
        work.review(imp, lambda: ret_of(imp), mode, tell)
        imp.error = ""
    except BusinessRuleError as exc:
        imp.outcome, imp.error = {"mode": mode, "stopped": exc.code}, exc.message
    imp.save()


def save(imp: StagedImport, user, options: dict, tell=None):
    staging.commit(imp, user, {**options, "tell": tell})


def take_back(imp: StagedImport, user, options: dict, tell=None):
    TanRegistration.objects.select_for_update().get(pk=imp.tds_tan_id)
    undo.undo(imp, user, tell)


# ---------------------------------------------------------------- between review and save

def _open(imp: StagedImport):
    if imp.status in staging.CLOSED:
        raise BusinessRuleError({"posted": "This import is saved already.", "undone": "This import was taken back. Upload the file again."}.get(imp.status, "This import was discarded."), status_code=409)
    if jobs.running(imp):
        raise BusinessRuleError("This file is being worked on. Wait until it is through.", code="busy", status_code=409)


def look(imp: StagedImport, user, mode: str = ""):
    _open(imp)
    if mode and mode not in MODES:
        raise BusinessRuleError("Add to what is there, or replace all.")
    if imp.status != "parsed":
        raise BusinessRuleError(imp.error or "This file cannot be looked through yet.")
    return begin([imp], user, {"mode": mode} if mode else {})


def columns_of(imp: StagedImport, kind: str) -> list[columns.Col]:
    ret = imp.tds_ret or _like(imp)
    return book.columns_for(ret, kind)


def _like(imp: StagedImport) -> TdsReturn:
    """The return of a file before it is made: enough to know its columns."""
    p = imp.layout["period"]
    return TdsReturn(firm=imp.firm, tan=imp.tds_tan or TanRegistration(firm=imp.firm), purpose=p["purpose"], fy=p["fy"], quarter=p["quarter"], law=law.of_year(p["fy"]).code)


@transaction.atomic
def edit(imp: StagedImport, user, changes: list[dict]):
    """[{key, cells: {column: text}, skip, again}]. The rows are looked through again; a large file waits for "Look again"."""
    _open(imp)
    if not isinstance(changes, list) or not changes or not all(isinstance(c, dict) for c in changes):
        raise BusinessRuleError("Say what to change.")
    items = {i.key: i for i in imp.items.filter(key__in=[str(c.get("key")) for c in changes])}
    said, held = [], {}
    for ch in changes:
        i = items.get(str(ch.get("key")))
        if i is None:
            raise BusinessRuleError("This row is not in the file.")
        cells, part = ch.get("cells") or {}, ch.get("detail")
        if cells and part:
            said.append(_edit_part(i, part, cells))
            i.corrected = True
        elif cells:
            allowed = held.setdefault(i.group, {c.key: c.label for c in columns_of(imp, i.group)}) if i.group in (CHALLAN, ROW, SALARY_ROW) else {k: k for k in i.data["cells"]}
            for k, v in cells.items():
                if k not in allowed:
                    raise BusinessRuleError("This cell cannot be changed here.")
                i.data["cells"][k] = str(v if v is not None else "").strip()[:300]
            said.append(f"{i.label}: {', '.join(allowed[k] for k in cells)} corrected")
            i.corrected = True
        for flag, field in (("skip", "dropped"), ("again", "enter")):
            if flag in ch:
                setattr(i, field, bool(ch[flag]))
                said.append(f"{i.label}: {'left out' if flag == 'skip' and ch[flag] else 'entered although there is one like it' if flag == 'again' and ch[flag] else 'taken in again'}")
        StagedItem.objects.filter(pk=i.pk).update(data=i.data, corrected=i.corrected, dropped=i.dropped, enter=i.enter)
    for start in range(0, len(said), 20):
        audit_event(imp, "corrected", "; ".join(said[start:start + 20])[:500])
    imp.outcome = {**(imp.outcome or {}), "stale": True}
    imp.save()
    if jobs.size(imp) <= jobs.SMALL:
        begin([imp], user)


def _edit_part(i: StagedItem, part, cells: dict) -> str:
    """A cell of another sheet about an employee: part is [sheet, number of the row]."""
    try:
        p, row = salary_book.PART[part[0]], i.data["more"]["details"][part[0]][int(part[1])]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise BusinessRuleError("This row is not in the file.") from exc
    labels = {c.key: c.label for c in p.columns}
    for k, v in cells.items():
        if k not in labels:
            raise BusinessRuleError("This cell cannot be changed here.")
        row["cells"][k] = str(v if v is not None else "").strip()[:300]
    return f"{i.label}: {p.title}, {', '.join(labels[k] for k in cells)} corrected"


@transaction.atomic
def set_columns(imp: StagedImport, user, data: dict):
    """{sheet, head}: look at another sheet or row. {entries}: this is what the columns are."""
    _open(imp)
    if imp.kind != OWN or not imp.layout:
        raise BusinessRuleError("The columns of this file are known.")
    layout = {"sheet": str(data.get("sheet") or imp.layout.get("sheet") or ""), "head": int(data["head"]) if str(data.get("head") or "").isdigit() else imp.layout.get("head") if not data.get("sheet") else 0}
    if data.get("entries") is not None:
        given = {str(e.get("column")): str(e.get("to") or "") for e in data["entries"] if isinstance(e, dict)}
        entries = [{**e, "to": given.get(e["column"], e["to"])} for e in imp.layout["entries"]]
        own.check(imp.tds_ret, entries)
        imp.ledger_map = own.keep(imp, imp.tds_ret, entries)
        layout = {**imp.layout, "entries": entries, "decided": True}
    imp.layout, imp.outcome = layout, {}
    imp.save()
    begin([imp], user, {"read": True})
    imp.refresh_from_db()


@transaction.atomic
def set_range(imp: StagedImport, user, start, end):
    _open(imp)
    if imp.kind != PAID:
        raise BusinessRuleError("Only a list of challans has a range.")
    imp.layout, imp.outcome = {**(imp.layout or {}), "range": [start, end]}, {}
    paid.range_of(imp, imp.tds_ret)
    imp.save()
    begin([imp], user, {"read": True})
    imp.refresh_from_db()


def unlock(imp: StagedImport, user, password: str):
    _open(imp)
    staging.retry_password(imp, password)
    if imp.status == "parsed":
        begin([imp], user)


def discard(imp: StagedImport):
    _open(imp)
    staging.discard(imp)


# ---------------------------------------------------------------- for the screen

HIDDEN = ("pan", "p_pan", "tan")


def shown_cells(cells: dict) -> dict:
    return {k: book.hide(v) if k in HIDDEN else v for k, v in cells.items()}


def rows(imp: StagedImport, kind: str, show: str = "", page: int = 1) -> dict:
    found = [i for i in imp.items.filter(group=kind)]
    of = lambda i: i.data.get("action") or ""
    if show == "notes":
        found = [i for i in found if i.data.get("notes")]
    elif show:
        found = [i for i in found if of(i) == show]
    page = max(1, page)
    return {"total": len(found), "page": page, "pages": max(1, -(-len(found) // PAGE)), "rows": [
        {"key": i.key, "at": i.data.get("at") or [], "label": i.label, "cells": shown_cells(i.data["cells"]), "errors": i.data.get("errors") or {}, "notes": i.data.get("notes") or [], "details": salary_book.shown(i.data.get("more") or {}, i.data.get("errors") or {}, book.hide), "action": of(i), "was": shown_cells(i.data.get("was") or {}),
         "worked": i.data.get("worked") or {}, "skip": i.dropped, "again": i.enter, "corrected": i.corrected} for i in found[(page - 1) * PAGE:page * PAGE]]}


def _boxes_of(imp: StagedImport) -> list[dict]:
    """The fields of the deductor and of the responsible person, with their labels."""
    line = imp.items.filter(group=HEAD).first()
    own_, person = deductor.boxes(law.of_year(imp.layout["period"]["fy"]).code, line.data["cells"].get("deductor_type") or "") if line and imp.layout.get("period") else ((), ())
    out = [{"key": b.key, "label": b.label, "kind": "text", "width": 20} for b in own_] + [{"key": b.key, "label": f"Responsible person: {b.label}", "kind": "text", "width": 20} for b in person]
    return [{"key": "deductor_type", "label": "Deductor type", "kind": "text", "width": 20}, *(c for c in out if c["key"] != "deductor_type")]


def tables(imp: StagedImport) -> list[dict]:
    """The columns of each table of the file, in the order of the screen."""
    if imp.status not in ("parsed", "posted", "undone"):
        return []
    out, has = [], set(imp.items.order_by().values_list("group", flat=True).distinct())
    for kind in (HEAD, CHALLAN, ROW, SALARY_ROW):
        if kind not in has:
            continue
        if kind in (CHALLAN, ROW, SALARY_ROW):
            there = {k for i in imp.items.filter(group=kind)[:PAGE] for k, v in i.data["cells"].items() if v}
            cols = [salary_book.column_json(c) for c in columns_of(imp, kind) if c.key != columns.NO and (c.needed or c.key in there or c.key in ("tax", "code", "pan"))]
        else:
            cols = _boxes_of(imp)
        out.append({"kind": kind, "title": TABLES[kind], "columns": cols})
    return out


def as_json(imp: StagedImport, *, full: bool = False) -> dict:
    layout, o, job = imp.layout or {}, imp.outcome or {}, jobs.latest(imp)
    who, period = layout.get("who"), layout.get("period") or ({"purpose": imp.tds_ret.purpose, "fy": imp.tds_ret.fy, "quarter": imp.tds_ret.quarter} if imp.tds_ret_id else None)
    out = {"id": imp.pk, "kind": imp.kind, "kind_label": imp.get_kind_display(), "name": imp.original_name, "status": imp.status, "status_label": imp.get_status_display(), "error": imp.error, "at": imp.created_at, "by": str(imp.created_by or ""),
           "tan_id": imp.tds_tan_id, "tan": masked(imp.tds_tan.tan) if imp.tds_tan_id else masked(who["tan"]) if who else "", "client_name": imp.tds_tan.client.name if imp.tds_tan_id else who["name"] if who else "", "demo": bool(imp.tds_tan_id and imp.tds_tan.demo), "ret": imp.tds_ret_id if imp.status in ("posted", "undone") or not layout.get("period") else None,
           "period": {**period, "form": law.form_of_year(period["purpose"], period["fy"]).number, "words": law.of_year(period["fy"]).words} if period else None, "outcome": o, "job": jobs.as_json(job)}
    if not full:
        return out
    why = undo.why_not(imp) if imp.status == "posted" else ""
    return {**out, "tables": tables(imp), "exceptions": imp.exceptions if imp.status in ("posted", "undone") else layout.get("left") or [], "offers": offers(imp), "undo": {"can": imp.status == "posted" and not why, "why_not": why},
            "columns": _mapping(imp) if imp.status == "columns" else None, "range": layout.get("range"), "unknown": layout.get("unknown") or [], "token": layout.get("token") or "", "wrong_file": any(c.get("error") for c in (o.get("counts") or {}).values())}


def _mapping(imp: StagedImport) -> dict:
    hide = lambda text: re.sub(r"\b[A-Z]{5}\d{4}[A-Z]\b|\b[A-Z]{4}\d{5}[A-Z]\b", lambda m: masked(m[0]), text.upper()) if re.search(r"[A-Za-z]{4,5}\d{4,5}[A-Za-z]", text) else text
    return {**{k: imp.layout[k] for k in ("sheet", "sheets", "head", "rows", "version")}, "entries": [{**e, "sample": [hide(s) for s in e["sample"]]} for e in imp.layout["entries"]],
            "targets": [{"value": name, "label": label, "needed": c.needed and not name.startswith(own.OF_CHALLAN)} for name, label, c in own.targets(imp.tds_ret)]}


def of_return(ret: TdsReturn) -> list[StagedImport]:
    return list(StagedImport.objects.filter(tds_ret=ret, kind__startswith="TDS_").exclude(status="discarded").select_related("tds_tan__client", "tds_ret", "created_by")[:50])


def last(ret: TdsReturn) -> StagedImport | None:
    return undo.last(ret.tan, ret.fy)


