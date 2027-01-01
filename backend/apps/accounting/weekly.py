"""The week of one person: hours for each project and task, typed in one table (brief, D14). Each box is one line of the time sheet."""
from __future__ import annotations

import datetime as dt

from apps.core.models import User

from . import forms, store
from .access import Access
from .books import Books, day
from .lists import hhmm, minutes
from .models import Simple
from .save import key_for
from .text import date

DAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
DONE = ("Billed", "Invoiced")


def _people(b: Books, a: Access) -> list[str]:
    me = a.user.get_full_name() or a.user.username
    if a.role not in ("Partner", "Manager"):
        return [me]
    from .picks import pick
    return list(dict.fromkeys([me, *[u.get_full_name() or u.username for u in User.objects.filter(firm_id=b.book.firm_id, is_active=True)], *[r[0] for r in pick(b, a, "user", "", {})["items"]],
                               *[x for x in Simple.objects.filter(book=b.book, page="timesheet").values_list("data__User", flat=True).distinct() if x]]))


def _week(b: Books, a: Access, q: dict) -> tuple[dt.date, str]:
    on, people = day(q.get("week")) or b.today, _people(b, a)
    return on - dt.timedelta(days=(on.weekday() + 1) % 7), q["user"] if q.get("user") in people else people[0]


def _have(b: Books, start: dt.date, user: str) -> dict[tuple, list[Simple]]:
    """(project, task, number of the day) to the lines of the time sheet."""
    out: dict[tuple, list[Simple]] = {}
    for x in Simple.objects.filter(book=b.book, page="timesheet", date__gte=start, date__lte=start + dt.timedelta(days=6), data__User=user):
        out.setdefault((x.data.get("Project") or "", x.data.get("Task") or "", (x.date - start).days), []).append(x)
    return out


def draw(b: Books, a: Access, q: dict, typed: list[dict] | None = None) -> dict:
    a.need("weekly")
    start, user = _week(b, a, q)
    have = _have(b, start, user)
    rows = {}
    for (p, t, n), xs in sorted(have.items(), key=lambda k: k[0]):
        r = rows.setdefault((p, t), {"project": p, "task": t, "h": [0] * 7, "off": [""] * 7, "old": True})
        r["h"][n] = sum(minutes(x.data.get("Time")) for x in xs)
        r["off"][n] = "On an invoice" if any(x.status in DONE for x in xs) else "Several entries on this day. Change them in Timesheet." if len(xs) > 1 else ""
    out = list(rows.values())
    if typed is not None:
        new = []
        for r in typed[:200]:
            p, t = str(r.get("project") or ""), str(r.get("task") or "")
            o = rows.get((p, t))
            h = [max(minutes(x), 0) for x in [*(r.get("h") or []), *[""] * 7][:7]]
            bad = next((x for x in r.get("h") or [] if str(x or "").strip() and not minutes(x) and str(x).strip(" 0:.")), None)
            if bad is not None:
                forms.stop(f"{bad}: write the time as 1:30 or 1.5")
            new.append({"project": p, "task": t, "h": h, "off": o["off"] if o else [""] * 7, "old": bool(o) and bool(r.get("old"))})
        out = new
    if a.can("weekly", "c") and (not out or out[-1]["project"] or out[-1]["task"] or any(out[-1]["h"])):
        out.append({"project": "", "task": "", "h": [0] * 7, "off": [""] * 7, "old": False})
    sums = [sum(r["h"][n] for r in out) for n in range(7)]
    return {"week": str(start), "said": f"{date(start)} - {date(start + dt.timedelta(days=6))}", "before": str(start - dt.timedelta(days=7)), "next": str(start + dt.timedelta(days=7)), "user": user, "people": _people(b, a),
            "days": [f"{d} {(start + dt.timedelta(days=n)).day}" for n, d in enumerate(DAYS)], "can": a.can("weekly", "c"), "sums": [hhmm(n) for n in sums], "sum": hhmm(sum(sums)),
            "rows": [{**r, "h": [hhmm(n) if n else "" for n in r["h"]], "sum": hhmm(sum(r["h"]))} for r in out]}


def save(b: Books, a: Access, q: dict, typed: list[dict]) -> dict:
    a.need("weekly", "c")
    d = draw(b, a, q, typed)
    start, user = day(d["week"]), d["user"]
    have, seen, n = _have(b, start, user), set(), 0
    projects = {p.name: p for p in Simple.objects.filter(book=b.book, page="projects")}
    for i, s in enumerate(d["sums"]):
        if minutes(s) > 24 * 60:
            forms.stop(f"{d['days'][i]} has more than 24 hours")
    for r in d["rows"]:
        k = (r["project"], r["task"])
        if not any(r["h"]) and not r["old"]:
            continue
        if not r["project"] or not r["task"]:
            forms.stop("Choose the project and the task in each line with hours")
        if k in seen:
            forms.stop(f"{r['project']}, {r['task']} stands in two lines. Put the hours into one.")
        seen.add(k)
        p = projects.get(r["project"])
        if p is None:
            forms.stop(f"There is no project {r['project']}")
        for i, h in enumerate(r["h"]):
            xs, want = have.get((*k, i), []), minutes(h)
            if want == sum(minutes(x.data.get("Time")) for x in xs):
                continue
            if r["off"][i]:
                forms.stop(f"{r['project']}, {r['task']}, {d['days'][i]}: {r['off'][i]}")
            on = start + dt.timedelta(days=i)
            x = xs[0] if xs else Simple(book=b.book, page="timesheet", key=key_for(Simple, b, "ti", page="timesheet"), name=r["task"][:200], date=on, status="Unbilled" if p.data.get("Billing Method") or p.data.get("Customer Name") else "Non-Billable",
                                        data={"Date": str(on), "Project": p.name, "Task": r["task"], "User": user, "Customer Name": p.data.get("Customer Name") or "", "Notes": "", "tables": {}, "v": {}})
            n += 1
            if not want:
                store.log(b, "delete", f"Time of {user} on {date(on)} taken out: {p.name}, {r['task']}, {x.data.get('Time')}", "timesheet", x.key)
                x.delete()
                continue
            was, x.data = x.data.get("Time"), {**x.data, "Time": h, "v": {**(x.data.get("v") or {}), "Date": str(on), "Project Name": p.name, "Task Name": r["task"], "User": user, "Time Spent": h, "Billable": x.status == "Unbilled"}}
            x.save()
            store.log(b, "edit" if xs else "create", f"Time of {user} on {date(on)}: {p.name}, {r['task']}, " + (f"{was} to {h}" if xs else h), "timesheet", x.key)
    return {**draw(b, a, q), "toast": f"Week saved, {n} {'box' if n == 1 else 'boxes'} changed" if n else "Nothing was changed"}
