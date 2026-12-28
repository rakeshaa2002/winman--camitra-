"""
Where every filed return of the firm stands, and the list of statuses of TRACES that says so for many of them at once.

TRACES gives TAN, name, form, quarter, status, regular or correction, date of filing, date of the status and remarks. It names no year: the
user picks the year there, and says it here. A line goes to a return only when exactly one fits; every other line says why it does not.
The list itself is not kept, because it can hold lines of others. The history of each return names the file and the line.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Q

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Firm
from apps.gst.intake.sheets import find_headings, plain, read_sheets, unpack
from apps.gst.paper import DATE, TEXT, Paper, Table
from apps.imports.staging import Unreadable

from .. import bank, law, returns
from ..demo import named, stamp
from ..models import ACCEPTED, CORRECTED, CORRECTION, FILED, PROCESSED, REGULAR, REJECTED, STATUSES, WITH_DEFAULTS, TdsReturn
from ..rights import masked
from . import service

HEADS = {
    "tan": ("tan", "tan no", "tan number", "tan of deductor", "deductor tan"),
    "name": ("name", "name of deductor", "deductor name", "name of the deductor", "name of deductor/collector"),
    "form": ("form", "form type", "form no", "form number", "form name"),
    "fy": ("financial year", "fy", "f.y", "tax year", "year"),
    "quarter": ("quarter", "qtr", "period"),
    "status": ("status", "statement status", "processing status", "status of statement", "return status"),
    "kind": ("statement type", "type of statement", "type", "regular correction", "return type"),
    "filed_on": ("date of filing", "filing date", "filed on", "date of receipt", "statement filed on"),
    "on": ("status date", "date of status", "processed on", "date of processing", "processing date"),
    "note": ("remarks", "remark", "reason", "reason for rejection", "rejection reason"),
    "token": ("token no", "token number", "prn", "rrr", "prn no", "receipt number", "token no prn"),
}
KNOWN = {plain(h): k for k, names in HEADS.items() for h in names}
NEEDED = ("status",)
SHOWN = 500  # lines of the screen; the Excel file has all of them
LOOK = "LOOK"  # the filter for "nothing known yet, and it is time to look"


@dataclass
class Line:
    n: int
    cells: dict = field(default_factory=dict)
    ret: TdsReturn | None = None
    status: str = ""
    action: str = ""  # change, same, none
    why: str = ""

    def as_json(self) -> dict:
        c, r = self.cells, self.ret
        return {"n": self.n, "tan": masked(c.get("tan", "")), "name": r.tan.client.name if r else c.get("name", ""), "form": c.get("form", ""), "quarter": c.get("quarter", ""), "said": c.get("status", ""), "kind": c.get("kind", ""),
                "filed_on": c.get("filed_on", ""), "note": c.get("note", ""), "return": r.pk if r else None, "called": f"{returns.called(r)}, {r.fy}" if r else "", "now": r.get_status_display() if r else "",
                "status": self.status, "status_label": dict(STATUSES).get(self.status, ""), "action": self.action, "why": self.why}


def meaning(text: str) -> str:
    """The status in the words of this software. Empty: the words do not say it clearly."""
    t = " ".join(str(text).lower().split())
    if "reject" in t or "not accepted" in t:
        return REJECTED
    if re.search(r"without\s+(any\s+)?default|no\s+default", t):
        return PROCESSED
    if re.search(r"with\s+default", t):
        return WITH_DEFAULTS
    if "accept" in t:
        return ACCEPTED
    return ""


# ---------------------------------------------------------------- reading the list

def _rows(name: str, raw: bytes) -> list[Line]:
    out = []
    for inside, content in unpack(name, raw):
        for rows in read_sheets(inside, content).values():
            at = find_headings(rows, KNOWN.__contains__, 3)
            if at is None:
                continue
            where = {}
            for i, cell in enumerate(rows[at]):
                key = KNOWN.get(plain(cell))
                if key and key not in where:
                    where[key] = i
            if not set(NEEDED) <= set(where) or not ("token" in where or {"form", "quarter"} <= set(where)):
                continue
            for i, r in enumerate(rows[at + 1:], at + 2):
                cells = {k: " ".join(r[c].split()) for k, c in where.items() if c < len(r)}
                if cells.get("status") and (cells.get("token") or cells.get("form")):
                    out.append(Line(i, cells))
    if not out:
        raise Unreadable(f"{name}: this is not a list of statuses. It needs columns for the status and for the token number, or for TAN, form and quarter.")
    return out


def _find(line: Line, held: list[TdsReturn], fy: str, tan_id=None):
    """The one return a line is about."""
    c = line.cells
    number = "".join(ch for ch in c.get("token", "") if ch.isdigit())
    if len(number) == service.TOKEN_DIGITS:
        line.ret = next((r for r in held if r.token_no == number), None)
        if line.ret is None:
            line.why = "No return here has this token number."
        return
    form, m = c.get("form", "").upper().removeprefix("FORM").strip(), re.search(r"[1-4]", c.get("quarter", ""))
    kinds = {(f.law, f.purpose) for f in law.forms() if f.number.upper() == form}
    if not kinds or not m:
        line.why = f"The form or the quarter cannot be read: {c.get('form') or '?'}, {c.get('quarter') or '?'}."
        return
    year = _year(c.get("fy", "")) or fy
    fits = [r for r in held if (r.law, r.purpose) in kinds and r.quarter == int(m[0]) and (not year or r.fy == year)]
    if c.get("tan"):
        fits = [r for r in fits if r.tan.tan == c["tan"].upper()]
    elif tan_id:
        fits = [r for r in fits if r.tan_id == tan_id]
    else:
        line.why = "The line names no TAN."
        return
    kind = c.get("kind", "").lower()
    if "correct" in kind:
        fits = [r for r in fits if r.kind == CORRECTION]
    elif kind:
        fits = [r for r in fits if r.kind == REGULAR]
    if not fits:
        line.why = "No such return is marked as filed here."
        return
    day = bank._day(c.get("filed_on", "")) if c.get("filed_on") else None
    same = [r for r in fits if day and r.filed_on == day]
    if len(same) == 1:
        line.ret = same[0]
    elif len(fits) == 1 and (fits[0].kind == REGULAR or not day):
        line.ret = fits[0]
        if day and day != line.ret.filed_on:
            line.why = f"The list says filed on {day:%d-%m-%Y}, and here it is {line.ret.filed_on:%d-%m-%Y}." if line.ret.filed_on else ""
    elif len({r.fy for r in fits}) > 1:
        line.why = "Returns of more than one year fit. Pick the year of the list."
    elif day and not same:
        line.why = f"No return filed on {day:%d-%m-%Y} is entered here."
    else:
        line.why = "More than one return fits. Open the return and enter its status there."


def _year(text: str) -> str:
    m = re.search(r"(20\d\d)\s*[-/]\s*(\d{2,4})", text)
    return f"{m[1]}-{m[2][-2:]}" if m and int(m[2][-2:]) == (int(m[1]) + 1) % 100 else ""


def read(firm: Firm, name: str, raw: bytes, fy: str = "", tan_id=None) -> list[Line]:
    """Every line with the return it is about and what it would change. Nothing is saved."""
    lines = _rows(name, raw)
    held = list(TdsReturn.objects.filter(firm=firm, locked=True).select_related("tan__client", "previous"))
    now: dict[int, str] = {}  # a list can say two things of one return, the later one in a later line
    lines.sort(key=lambda x: (_on(x) or dt.date.min, x.n))
    for x in lines:
        _find(x, held, fy, tan_id)
        x.status = meaning(x.cells["status"])
        if x.ret is None:
            x.action = "none"
        elif not x.status:
            x.action, x.why = "none", f"\"{x.cells['status'][:60]}\" does not say whether there are defaults. Look at TRACES, and enter the status in the return."
        else:
            before = now.get(x.ret.pk, x.ret.status)
            x.action = "same" if before == x.status or (before == CORRECTED and x.ret.events.filter(status=x.status).exists()) else "change"
            now[x.ret.pk] = before if before == CORRECTED else x.status
    return sorted(lines, key=lambda x: x.n)


def _on(line: Line) -> dt.date | None:
    day = bank._day(line.cells.get("on", "")) if line.cells.get("on") else None
    return day if day and day <= clock.today() else None


@transaction.atomic
def take(firm: Firm, name: str, raw: bytes, fy: str = "", tan_id=None) -> list[Line]:
    """The same, and saved."""
    lines = read(firm, name, raw, fy, tan_id)
    for x in sorted((x for x in lines if x.action == "change"), key=lambda x: (_on(x) or dt.date.min, x.n)):
        ret = TdsReturn.objects.select_related("tan__client", "tan__firm", "previous").get(pk=x.ret.pk)
        day, note = _on(x), x.cells.get("note") or (x.cells["status"] if x.status == REJECTED else "")
        if day and ret.filed_on and day < ret.filed_on:
            day = None
        try:
            with transaction.atomic():
                service.said_by_department(ret, x.status, day, f"{note + '. ' if note else ''}From {name[-80:]}, line {x.n}"[:400])
        except BusinessRuleError as exc:
            x.action, x.why = "none", exc.message
    return lines


# ---------------------------------------------------------------- all returns of the firm

def _filed(firm: Firm, given: dict):
    found = TdsReturn.objects.filter(firm=firm, locked=True)
    for key in ("fy", "purpose"):
        if given.get(key):
            found = found.filter(**{key: given[key]})
    if str(given.get("quarter") or "") in ("1", "2", "3", "4"):
        found = found.filter(quarter=int(given["quarter"]))
    if text := " ".join(str(given.get("search") or "").split()):
        found = found.filter(Q(tan__client__name__icontains=text) | Q(tan__tan__iexact=text) | Q(token_no=text))
    if given.get("status") in dict(STATUSES):
        found = found.filter(status=given["status"])
    elif given.get("status") == LOOK:
        found = found.filter(status=FILED)
    return found.select_related("tan__client").prefetch_related("events").order_by("tan__client__name", "tan_id", "-fy", "purpose", "-quarter", "-number")


def overview(firm: Firm, given: dict, most: int | None = SHOWN) -> dict:
    today, rows = clock.today(), []
    found = list(_filed(firm, given))
    chains: dict = {}
    for r in TdsReturn.objects.filter(firm=firm, tan__in={x.tan_id for x in found}).only("id", "tan_id", "purpose", "fy", "quarter", "number", "kind"):
        chains.setdefault((r.tan_id, r.purpose, r.fy, r.quarter), []).append(r)
    for r in found:
        look = service.look_on(r)
        if given.get("status") == LOOK and not (look and look <= today):
            continue
        events = list(r.events.all())
        last = next((e for e in events if e.status == r.status), None)
        rows.append({"id": r.pk, "client": r.tan.client_id, "client_name": r.tan.client.name, "branch": r.tan.branch, "tan": masked(r.tan.tan), "form": law.form_of_year(r.purpose, r.fy).number, "fy": r.fy, "quarter": r.quarter,
                     "called": returns.called(r, chains[(r.tan_id, r.purpose, r.fy, r.quarter)]), "status": r.status, "status_label": r.get_status_display(), "filed_on": r.filed_on, "token_no": r.token_no,
                     "on": (last.on or last.at.date()) if last and r.status != FILED else None, "note": last.note if last and r.status in (REJECTED, PROCESSED, WITH_DEFAULTS, ACCEPTED) else "",
                     "facts": service.facts(events), "look_on": look, "look_now": bool(look and look <= today), "demo": r.tan.demo})
    count = {k: sum(1 for x in rows if x["status"] == k) for k, _ in STATUSES}
    return {"rows": rows[:most] if most else rows, "total": len(rows), "count": {k: v for k, v in count.items() if v}, "look_now": sum(x["look_now"] for x in rows)}


YES = {True: "Yes", False: "No", None: ""}


def paper(firm: Firm, given: dict) -> Paper:
    got = overview(firm, given, None)
    t = Table("Filed returns", [("Client", TEXT), ("TAN", TEXT), ("Form", TEXT), ("Year", TEXT), ("Quarter", TEXT), ("Return", TEXT), ("Filed on", DATE), ("Token number", TEXT), ("Status", TEXT), ("Status date", DATE),
                                ("Accepted", TEXT), ("Processed", TEXT), ("Defaults", TEXT), ("Remarks", TEXT)])
    for x in got["rows"]:
        f = x["facts"]
        t.add(named(x["client_name"] + (f", {x['branch']}" if x["branch"] else ""), x["demo"]), x["tan"], x["form"], x["fy"], f"Q{x['quarter']}", x["called"], x["filed_on"], x["token_no"], x["status_label"], x["on"], YES[f["accepted"]],
              YES[f["processed"]], YES[f["defaults"]], x["note"])
    picked = [str(given[k]) for k in ("fy", "search") if given.get(k)] + ([f"Q{given['quarter']}"] if given.get("quarter") else [])
    return stamp(Paper("Status of the TDS and TCS returns", [str(firm), *([f"Only: {', '.join(picked)}"] if picked else [])], [t], [f"As on {clock.today():%d-%m-%Y}. {len(got['rows'])} filed returns."]), (x["demo"] for x in got["rows"]))
