"""
All reports of the brief (Part G). base.py has what they share, statements.py, trade.py and others.py the reports themselves.

  centre(b, a)            the page with all reports and the favourites
  show(b, a, key, q)      one report as the page draws it
  sheet(b, a, key, q)     the same as a file (out.py)
  do(b, a, key, ...)      favourite, schedule, share
"""
from __future__ import annotations

import datetime as dt

from django.core import signing

from apps.core.exceptions import BusinessRuleError

from .. import out
from ..access import Access
from ..books import Books, day
from ..models import Book, Sent, Simple
from ..spec import options
from ..store import log
from ..text import date
from . import others, statements, trade
from .base import AS_OF, CASH_KEYS, COMPARE, Ctx, Opt, Rep, SHOW, STATEMENT, ACCOUNTS, TAGGED, cell, compared, every, finish, may, plain, raw, read, sides_name

MAKE = {**statements.ALL, **trade.ALL, **others.ALL}
OWN_COMPARE = ("pl", "bs", "cf")
PER_PAGE = 1000
CONDITIONS = ("is", "is not", "contains", "does not contain", "starts with", "is empty", "is not empty", "is more than", "is less than")
SALT = "accounting.report"
FREQ = {"Daily": ("d", 1), "Weekly": ("d", 7), "Monthly": ("m", 1), "Quarterly": ("m", 3), "Yearly": ("m", 12)}


def known(a: Access | None, key: str) -> dict:
    r = every().get(key)
    if r is None:
        raise BusinessRuleError("This report is not there.", code="not_found", status_code=404)
    if a is not None and not may(a, r):
        raise BusinessRuleError(f"The role {a.role} has no right for this: view in Reports.", code="no_right", status_code=403)
    return r


def centre(b: Books, a: Access) -> dict:
    a.need_part("Reports")
    fav, all_ = a.seat.data.get("fav") or [], [r for r in every().values() if may(a, r)]
    groups = {}
    for r in all_:
        groups.setdefault(r["group"], []).append([r["name"], r["key"]])
    by = {r["key"]: r for r in all_}
    later = [[x.key, x.name, x.data.get("freq") or "", date(x.date), x.data.get("to") or "", x.status, x.data.get("report") or ""] for x in Simple.objects.filter(book=b.book, page="schedules").exclude(status="Stopped")]
    return {"n": len(all_), "fav": [[by[k]["name"], k] for k in fav if k in by], "groups": list(groups.items()), "scheduled": later}


def make(b: Books, a: Access | None, key: str, q: dict) -> tuple[dict, Opt, Rep]:
    r = known(a, key)
    o = read(b, key, q)
    x = Ctx(b, a, o, key)
    rep = compared(x, MAKE[key]) if key in COMPARE and key not in OWN_COMPARE else MAKE[key](x)
    party = b.parties.get(o.party) or (b.party_of.get(int(o.party)) if o.party.isdigit() else None)
    if party is not None:  # from a figure of a summary to the lines behind it
        names = [sides_name(c)[0] for c in rep.cols]
        n = next((n for n, c in enumerate(names) if c in ("Customer Name", "Vendor Name", "Name", "Party")), None)
        if n is not None:
            rep.rows = [x for x in rep.rows if plain(x.v[n]) == party.name]
    cols = [sides_name(c) for c in rep.cols]
    return {**r, "every": cols}, o, finish(key, o, rep)


def said_period(b: Books, key: str, o: Opt) -> str:
    return f"As of {date(o.to)}" if key in AS_OF else "" if key in ("rid", "prs", "prd") else f"From {date(o.start)} To {date(o.to)}"


def heads(b: Books, key: str, o: Opt) -> list[str]:
    more = ([f"Basis: {o.basis}"] if key in ("pl", "bs", "cf", "tb", "gl", "plT") else []) + ([f"Cost centre: {o.cc}"] if o.cc else []) + ([f"Compared with: {o.cmp}"] if o.cmp != "None" else [])
    if o.filters:
        more.append("Filter: " + f" {o.join} ".join(f"{f['f']} {f.get('c') or 'is'} {f.get('v') or ''}".strip() for f in o.filters))
    return [" | ".join(x for x in (said_period(b, key, o), *more) if x)]


def show(b: Books, a: Access, key: str, q: dict, inside: bool = False) -> dict:
    """`inside`: a part of another page, which has asked for the right itself."""
    r, o, rep = make(b, None if inside else a, key, q)
    names = [c for c, _ in r["every"]]
    texts = [c for c, right in r["every"] if not right]
    at, hist = f"reports/{key}", a.seat.data.get("hist") or []
    if not inside and (not hist or hist[0][1] != at):
        a.remember(hist=[[r["name"], at], *(h for h in hist if h[1] != at)][:12])
    flat = key not in STATEMENT
    try:
        pg = max(0, int(q.get("pg") or 0))
    except ValueError:
        pg = 0
    rows = rep.rows
    pages = max(1, -(-len(rows) // PER_PAGE))
    pg = min(pg, pages - 1)
    part = rows[pg * PER_PAGE:(pg + 1) * PER_PAGE]
    sides = None
    if rep.sides is not None:
        sides = [{"title": t["title"], "sides": [{"head": s.head, "total": plain(s.total), "rows": [{"t": x[0], "v": "" if x[1] is None else plain(x[1]), "c": x[3], "go": acc_link(b, o, x[2])} for x in s.rows]} for s in t["sides"]]} for t in rep.sides]
    return {"key": key, "name": r["name"], "group": r["group"], "client": b.book.org.get("name") or b.book.client.name, "head": heads(b, key, o)[0], "fav": key in (a.seat.data.get("fav") or []),
            "button": f"As of {date(o.to)}" if key in AS_OF else o.per if o.per != "Custom" else f"{date(o.start)} - {date(o.to)}", "periods": options("period"), "o": o.as_dict(),
            "cols": [{"c": c, "r": right} for c, right in map(sides_name, rep.cols)], "rows": [{"v": [cell(v) for v in x.v], "c": x.c, "i": x.i, "go": x.go} for x in part], "n": len(rows), "pg": pg, "pages": pages,
            "note": rep.note, "red": rep.red, "pick": rep.pick, "sides": sides, "export": a.may("Export data to a file"),
            "can": {"cmp": options("compare") if key in COMPARE else [], "basis": options("basis") if key in CASH_KEYS else [], "cc": [str(c) for c in b.setting("cost_centres") or []] if key in TAGGED else [],
                    "show": list(SHOW) if key in ACCOUNTS else [], "group": texts if flat else [], "filter": names if flat else [], "conditions": list(CONDITIONS), "cols": names if rep.sides is None else [], "period": key not in ("rid", "prs", "prd")}}


def acc_link(b: Books, o: Opt, acc) -> str:
    return f"reports/acctx?acc={acc}&from={o.start}&to={o.to}" if acc else ""


def sheet(b: Books, a: Access | None, key: str, q: dict) -> out.Sheet:
    r, o, rep = make(b, a, key, q)
    top = [b.book.org.get("name") or b.book.client.name, *heads(b, key, o)]
    notes = [t for t in (rep.red, rep.note) if t]
    if rep.sides is not None:
        lines = []
        for t in rep.sides:
            if t["title"]:
                lines.append(out.Line([t["title"], "", "", ""], True))
            one, two = t["sides"]
            lines += [out.Line([x[0], x[1], z[0], z[1]], x[3] in ("head", "sum") or z[3] in ("head", "sum")) for x, z in zip(one.rows, two.rows)]
            lines.append(out.Line(["Total", one.total, "Total", two.total], True, 0, True))
        return out.Sheet(r["name"], top, [sides_name(c) for c in rep.cols], lines, notes)
    lines = [out.Line([raw(c) for c in x.v], bool(x.c), x.i, x.c in ("sum", "big")) for x in rep.rows]
    return out.Sheet(r["name"], top, [sides_name(c) for c in rep.cols], lines, notes)


def file(b: Books, a: Access, key: str, d: dict):
    """The answer with the file. It is written down who took out what."""
    from ..lists import said_name
    a.need_more("Export data to a file")
    s, kind = sheet(b, a, key, d.get("o") if isinstance(d.get("o"), dict) else {}), str(d.get("as") or "PDF").upper()
    data = out.file([s], kind, str(d.get("decimals") or ""), str(d.get("password") or ""), said_name(a))
    log(b, "export", f"Export of the report {s.title}, {s.heads[1]}, as {kind}", "reports", key)
    return out.answer(data, kind, f"{b.book.org.get('short') or b.book.client.name} {s.title}")


# ------------------------------------------------ favourites, schedule, share

def do(b: Books, a: Access, key: str, what: str, v: dict | None, q: dict) -> dict:
    from ..actions import field, win
    from ..forms import stop
    r = known(a, key)
    if what == "fav":
        have = [k for k in a.seat.data.get("fav") or []]
        on = key not in have
        a.remember(fav=[*have, key] if on else [k for k in have if k != key])
        return {"toast": f"{r['name']} is {'a favourite now' if on else 'no favourite any more'}"}
    if what == "schedule":
        a.need_more("Export data to a file")
        if v is None:
            return win("schedule", "Schedule Report", [
                field("freq", "Frequency", "list", "Monthly", must=True, opts=list(FREQ)), field("start", "Start Date", "date", str(next_end(b.today)), must=True), field("time", "Time", "text", "09:00", must=True, help="24 hours, such as 09:00"),
                field("to", "Email Recipients", "text", b.book.org.get("email") or "", must=True), field("also", "Additional Recipients", "text", ""), field("wa", "Also by WhatsApp to the client", "tick", False),
                field("as", "Attach report as", "list", "PDF", opts=["PDF", "XLS", "XLSX"]), *([field("cmp", "Compare Report Data With", "list", "None", opts=options("compare"))] if key in COMPARE else [])],
                note="The report is made on its day and put into the mails that are ready. A person sends it.")
        on, t = day(v.get("start")), str(v.get("time") or "").strip()
        if not on or on < b.today:
            stop("The start date has to be today or later", "start")
        try:
            dt.time.fromisoformat(t.zfill(5))
        except ValueError:
            stop("Type the time as 09:00", "time")
        people = [p.strip() for p in f"{v.get('to') or ''},{v.get('also') or ''}".replace(";", ",").split(",") if p.strip()]
        if not people or any("@" not in p or " " in p for p in people):
            stop("Enter mail addresses, with a comma between them", "to")
        if v.get("freq") not in FREQ or v.get("as") not in ("PDF", "XLS", "XLSX"):
            stop("Choose the frequency and the format")
        keep = {k: x for k, x in q.items() if k not in ("from", "to", "pg")} | ({"cmp": v["cmp"]} if v.get("cmp") and v["cmp"] != "None" else {})
        if keep.get("per") in (None, "Custom"):
            keep["per"] = "Previous Month" if v["freq"] == "Monthly" else "This Year"
        n = Simple.objects.filter(book=b.book, page="schedules").count() + 1
        Simple.objects.create(book=b.book, page="schedules", key=f"sr{n}", name=r["name"], status="Active", date=on, data={"report": key, "q": keep, "freq": v["freq"], "time": t, "to": ", ".join(people), "wa": bool(v.get("wa")), "as": v["as"]})
        log(b, "settings", f"Report {r['name']} is scheduled, {v['freq'].lower()} from {date(on)} to {', '.join(people)}", "reports", key)
        return {"toast": f"{r['name']} is scheduled, {v['freq'].lower()} from {date(on)}"}
    if what == "share":
        a.need_more("Export data to a file")
        if v is None:
            return win("share", "Share", [field("days", "The link works for", "list", "7 days", opts=["1 day", "7 days", "30 days"]), field("home", "Show it on the home page of the client", "tick", False, help="For the logins with the role Client, until it is taken away there again.")], yes="Make the link", note="Who has the link sees this one report with these dates, and nothing else of the books.")
        days = int(str(v.get("days") or "7").split()[0])
        if days not in (1, 7, 30):
            stop("Choose how long the link works", "days")
        o = read(b, key, q).as_dict()
        o["per"] = "Custom"  # the days of today stay the days of the link
        end = dt.date.today() + dt.timedelta(days)
        made = signing.dumps({"b": b.book.pk, "r": key, "o": {k: x for k, x in o.items() if x and x != "None"}, "u": a.user.pk, "e": str(end)}, salt=SALT, compress=True)
        if v.get("home"):
            from urllib.parse import urlencode
            from ..portal import share
            share(b, r["name"], said_period(b, key, read(b, key, q)), f"reports/{key}?" + urlencode({k: x for k, x in o.items() if isinstance(x, str) and x and x != "None"}), True)
        log(b, "share", f"Link to the report {r['name']}, {said_period(b, key, read(b, key, q))}, until {date(end)}", "reports", key)
        return {"link": {"title": f"Link to {r['name']}", "path": f"/shared/r.{made}", "text": f"Works until {date(end)}."}}
    if what == "unschedule":
        x = Simple.objects.filter(book=b.book, page="schedules", key=str((v or {}).get("id") or "")).first()
        if x is None:
            stop("This schedule is not there any more")
        x.status = "Stopped"
        x.save()
        log(b, "settings", f"The schedule of the report {x.name} was stopped", "reports", key)
        return {"toast": "The schedule is stopped"}
    stop("This is not there")


def next_end(d: dt.date) -> dt.date:
    from ..assets import month_end
    return month_end(d)


def shared(token: str) -> dict:
    """A report for somebody with its link. The role of the person who made the link decides what it may show."""
    from apps.core.models import User
    bad = BusinessRuleError("This link does not work any more. Ask for a new one.", code="not_found", status_code=404)
    try:
        t = signing.loads(token, salt=SALT)
    except signing.BadSignature:
        raise bad from None
    book, user = Book.objects.filter(pk=t["b"]).select_related("client").first(), User.objects.filter(pk=t["u"], is_active=True).first()
    if day(t["e"]) < dt.date.today() or book is None or user is None or user.firm_id != book.firm_id:
        raise bad
    b = Books(book)
    a = Access(user, book)
    a.remember = lambda **data: None
    a.role, a.rights, a.more = a.own, (a.roles.get(a.own) or {"rights": {}})["rights"], set((a.roles.get(a.own) or {"more": []})["more"])
    d = show(b, a, t["r"], t["o"])
    for r in d["rows"]:
        r["go"] = ""
        r["v"] = [{k: x for k, x in c.items() if k != "go"} if isinstance(c, dict) else c for c in r["v"]]
    return {"title": d["name"], "client": d["client"], "report": {**d, "pick": None, "can": {}, "o": {}}}


def due(b: Books, now: dt.datetime) -> int:
    """Scheduled reports whose day has come: a mail that is ready, one for each. Called once a day by accounting_daily."""
    from ..assets import add_months
    n = 0
    for x in Simple.objects.filter(book=b.book, page="schedules", status="Active", date__lte=now.date()):
        d = x.data
        if x.date == now.date() and now.strftime("%H:%M") < str(d.get("time") or "").zfill(5):
            continue
        o = read(b, d["report"], d.get("q") or {})
        Sent.objects.create(book=b.book, kind="Scheduled report", page="reports", key=d["report"], to=str(d.get("to") or "")[:300], subject=f"{x.name}, {said_period(b, d['report'], o)}"[:300], due=x.date,
                            body=f"Dear Sir or Madam,\n\nplease find the report {x.name} of {b.book.org.get('name') or b.book.client.name} attached as {d.get('as')}.\n")
        unit, step = FREQ[d["freq"]]
        while x.date <= now.date():
            x.date = x.date + dt.timedelta(step) if unit == "d" else add_months(x.date, step)
        x.save()
        n += 1
    return n


__all__ = ["centre", "do", "due", "file", "make", "sheet", "shared", "show"]
