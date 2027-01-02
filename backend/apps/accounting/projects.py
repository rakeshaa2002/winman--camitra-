"""
Projects and the time sheet (brief, D26 and D27): the hours and what they are worth by the billing method of the project, the lines of
its invoice (AC-46), the budget, and the timer.

Where the time of an invoice line comes from stands in the line as `src`: "time:ti1,ti2", or "fixed:pr1,ti1,ti2" for a fixed price.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from django.utils import timezone

from .books import Books
from .models import DocumentLine, Simple
from .sums import D, ZERO, r2
from .text import date, fm, num

CLOCK = r"(\d{1,2})(?:[:.]([0-5]\d))?\s*(am|pm)?"


def minutes(text) -> int:
    """"1:30", "2.5", or the start and the end: "09:00-11:30", "9 am to 1 pm". Not readable: 0."""
    t = str(text or "").strip().lower()
    m = re.fullmatch(r"(\d{1,4}):([0-5]\d)(?::[0-5]\d)?", t)
    if m:
        return int(m[1]) * 60 + int(m[2])
    if re.fullmatch(r"\d{1,3}(\.\d+)?", t):
        return int((D(t) * 60).to_integral_value())
    m = re.fullmatch(rf"{CLOCK}\s*(?:-|–|to)\s*{CLOCK}", t)
    if not m:
        return 0
    half = [m[3] or m[6], m[6] or m[3]]
    at = []
    for h, part, x in ((int(m[1]), m[2], half[0]), (int(m[4]), m[5], half[1])):
        if h > (12 if x else 24) or x and not h:
            return 0
        at.append((h % 12 + 12 * (x == "pm") if x else h) * 60 + int(part or 0))
    if not m[3] and m[6] and at[0] > at[1]:  # "11-1 pm" began in the morning
        at[0] -= 12 * 60
    return at[1] - at[0] if at[1] > at[0] else at[1] - at[0] + 24 * 60 if at[1] < at[0] else 0


def hhmm(n: int) -> str:
    return f"{n // 60:02d}:{n % 60:02d}"


def project_of(b: Books, name: str) -> Simple | None:
    return next((p for p in Simple.objects.filter(book=b.book, page="projects", name__iexact=str(name or ""))), None) if name else None


def grid(p: Simple, start: str) -> list[list]:
    """The lines of one of the small tables of the project: "User" or "Task"."""
    return next((rows for k, rows in (p.data.get("tables") or {}).items() if k.startswith(start)), None) or []


def _at(row: list, n: int):
    return row[n] if len(row) > n else ""


def billable(p: Simple | None, task: str) -> bool:
    row = next((r for r in grid(p, "Task") if _at(r, 0) == task), None) if p else None
    return row is None or len(row) < 5 or _at(row, 4) not in (False, "No", "no", "false")


def fixed(p: Simple) -> bool:
    return str(p.data.get("Billing Method") or "").startswith("Fixed")


def rate_of(p: Simple, task: str, user: str):
    """What one hour costs the customer, by the billing method."""
    how, own = str(p.data.get("Billing Method") or ""), D(p.data.get("Rate Per Hour"))
    if not own and D(p.data.get("Unbilled Amount")):  # the demo client and older data know only the sum
        h = minutes(p.data.get("Unbilled Hours") or 0)
        own = D(p.data["Unbilled Amount"]) * 60 / h if h else ZERO
    if "Task" in how:
        return next((D(_at(r, 2)) for r in grid(p, "Task") if _at(r, 0) == task and D(_at(r, 2))), own)
    if "Staff" in how:
        return next((D(_at(r, 2)) for r in grid(p, "User") if str(_at(r, 0)).lower() == str(user or "").lower() and D(_at(r, 2))), own)
    return own


def fixed_billed(b: Books) -> dict[str, D]:
    out: dict = defaultdict(lambda: ZERO)
    for src, net in DocumentLine.objects.filter(document__book=b.book, document__kind="invoice", data__src__startswith="fixed:").exclude(document__status="Void").values_list("data__src", "net"):
        out[src[6:].split(",")[0]] += net
    return out


def _cost(p: Simple):
    return D((p.data.get("v") or {}).get("Total Project Cost")) or D(p.data.get("Unbilled Amount"))


def project_hours(b: Books) -> dict[str, dict]:
    """For each project, by its name: the hours and the amount that can still be billed."""
    projects = {p.name: p for p in Simple.objects.filter(book=b.book, page="projects")}
    got, seen = {n: defaultdict(lambda: ZERO) for n in projects}, set()
    for t in Simple.objects.filter(book=b.book, page="timesheet"):
        p = projects.get(t.data.get("Project"))
        if p is None:
            continue
        k, m = got[p.name], minutes(t.data.get("Time"))
        worth = lambda: rate_of(p, t.data.get("Task"), t.data.get("User")) * m / 60  # noqa: B023, E731
        if t.data.get("counted"):  # its hours stand in the project already (demo client); only an invoice made here changes them
            if t.data.get("invoice") and t.status == "Invoiced":
                seen.add(p.name)
                k["done"] += m
                k["open"] -= m
                k["amount"] -= worth()
            continue
        seen.add(p.name)
        k["all"] += m
        if t.status != "Non-Billable":
            k["bill"] += m
            k["done" if t.status in ("Invoiced", "Billed") else "open"] += m
            if t.status == "Unbilled":
                k["amount"] += worth()
    out, billed = {}, fixed_billed(b) if any(map(fixed, projects.values())) else {}
    for name, p in projects.items():
        k, old = got[name], lambda c: minutes(p.data.get(c))  # noqa: B023, E731
        if name in seen:
            out[name] = {"Logged Hours": hhmm(old("Logged Hours") + int(k["all"])), "Billable Hours": hhmm(old("Billable Hours") + int(k["bill"])), "Billed Hours": hhmm(old("Billed Hours") + int(k["done"])),
                         "Unbilled Hours": hhmm(max(old("Unbilled Hours") + int(k["open"]), 0))}
            out[name]["Unbilled Amount"] = str(r2(max(D(p.data.get("Unbilled Amount")) + k["amount"], ZERO)))
        if fixed(p) and _cost(p):
            out.setdefault(name, {})["Unbilled Amount"] = str(r2(max(_cost(p) - billed.get(p.key, ZERO), ZERO)))
    return out


# ------------------------------------------------ the invoice

def lines(b: Books, p: Simple, to: dt.date | None, sort: str) -> list[dict]:
    """The unbilled time of a project as lines of an invoice. Each line knows the entries it stands for; they are billed with it."""
    from .forms import default_tax
    rows = [t for t in Simple.objects.filter(book=b.book, page="timesheet", data__Project=p.name, status="Unbilled").order_by("date", "id")
            if (not to or not t.date or t.date <= to) and not t.data.get("timer") and minutes(t.data.get("Time"))]
    base, how = {"acc": "service" if "service" in b.accounts else "sales", "gst": default_tax(b)}, (sort or "").lower()
    if fixed(p):
        left = _cost(p) - fixed_billed(b).get(p.key, ZERO)
        return [{**base, "desc": f"{p.name}, fixed price of the project", "qty": "1", "rate": num(r2(left)), "src": ",".join([f"fixed:{p.key}", *(t.key for t in rows)])}] if left > 0 else []
    each = "individually" in how or not how
    groups: dict[tuple, list] = defaultdict(list)
    for t in rows:
        task, user = t.data.get("Task") or "", t.data.get("User") or ""
        groups[(t.key,) if each else () if how.startswith("single") else (task, user) if "user" in how else (task,)].append(t)
    out = []
    for key, g in groups.items():
        n, rates = sum(minutes(t.data.get("Time")) for t in g), {rate_of(p, t.data.get("Task"), t.data.get("User")) for t in g}
        worth = r2(sum((rate_of(p, t.data.get("Task"), t.data.get("User")) * minutes(t.data.get("Time")) / 60 for t in g), ZERO))
        if each:
            t = g[0]
            said = ", ".join(x for x in (p.name, t.data.get("Task"), t.data.get("User"), date(t.date), t.data.get("Notes")) if x)
        else:
            said = ", ".join(x for x in (p.name, *key) if x) + f", {hhmm(n)} hours"
            first, last = min(t.date for t in g), max(t.date for t in g)
            said += f", {date(first)}" + (f" to {date(last)}" if last != first else "")
        q = (D(n) / 60).quantize(D("0.0001"))
        one = len(rates) == 1
        out.append({**base, "desc": said, "qty": num(q) if one else "1", "rate": num(r2(next(iter(rates)))) if one else num(worth), "src": "time:" + ",".join(t.key for t in g)})
    return out


def mark(b: Books, what: str, names: str, invoice: str):
    """The entries of a line are billed, or open again."""
    keys = names.split(",")[1 if what == "fixed" else 0:]
    for t in Simple.objects.filter(book=b.book, page="timesheet", key__in=keys):
        t.status = "Invoiced" if invoice else "Unbilled"
        t.data["invoice"] = invoice
        t.save()


# ------------------------------------------------ the record of a project

def _budget(b: Books, p: Simple) -> tuple[str, D]:
    v = p.data.get("v") or {}
    return (str(v.get("Budget Type") or ""), D(v.get("Total Budget Hours or Cost"))) if v.get("Add budget for this project") else ("", ZERO)


def blocks(b: Books, p: Simple) -> list[dict]:
    """Hours by task and by person with the budget beside them, under the facts of the project."""
    from .records import facts, table
    how, total = _budget(b, p)
    by: dict[str, dict] = {"Task": {}, "User": {}}
    for t in Simple.objects.filter(book=b.book, page="timesheet", data__Project=p.name):
        m = minutes(t.data.get("Time"))
        for c, rows in by.items():
            r = rows.setdefault(t.data.get(c) or "", [0, 0, 0, ZERO])
            r[0] += m
            r[1] += m if t.status in ("Invoiced", "Billed") else 0
            if t.status == "Unbilled":
                r[2] += m
                r[3] += rate_of(p, t.data.get("Task"), t.data.get("User")) * m / 60
    out, all_, worth = [], sum(r[0] for r in by["Task"].values()), sum((rate_of(p, *k) * m / 60 for k, m in _pairs(b, p).items()), ZERO)
    if how.startswith("Total") and total:
        cost = "Cost" in how
        used, of = (worth, f"{fm(worth)} of {fm(total)}") if cost else (D(all_) / 60, f"{hhmm(all_)} of {num(total)} hours")
        out.append(facts([["Budget", how], ["Used", of], ["Share", f"{num((used * 100 / total).quantize(D('0.1')))}%" + (", over the budget" if used > total else "")]], "Budget"))
    for c, title, at in (("Task", "Tasks", 3), ("User", "Users", 3)):
        plan = {str(_at(r, 0)): D(_at(r, at)) for r in grid(p, c) if _at(r, 0)}
        rows = {**{n: [0, 0, 0, ZERO] for n in plan}, **by[c]}
        want = how == ("Hours Per Task" if c == "Task" else "Hours Per Staff") or any(plan.values())
        if rows:
            out.append(table([c, ("Logged", "r"), ("Billed", "r"), ("Unbilled", "r"), *([] if fixed(p) else [("Amount", "r")]), *([("Budget", "r")] if want else [])],
                             [[n or "None", hhmm(r[0]), hhmm(r[1]), hhmm(r[2]), *([] if fixed(p) else [fm(r[3])]), *([(num(plan[n]) + (" (over)" if D(r[0]) / 60 > plan[n] else "")) if plan.get(n) else ""] if want else [])] for n, r in rows.items()], title=title))
    return out


def _pairs(b: Books, p: Simple) -> dict:
    out: dict = defaultdict(int)
    for t in Simple.objects.filter(book=b.book, page="timesheet", data__Project=p.name):
        out[(t.data.get("Task") or "", t.data.get("User") or "")] += minutes(t.data.get("Time"))
    return out


# ------------------------------------------------ the timer

def start_timer(b: Books, a, x: Simple):
    """Called with the entry before it is saved. A person has one running timer, in all books together."""
    from .forms import stop
    other = Simple.objects.filter(book__client__firm=b.book.client.firm, page="timesheet", data__timer__user=a.user.pk).exclude(pk=x.pk).select_related("book__client").first()
    if other:
        stop(f"Your timer is running already: {other.data.get('Project')}, {other.data.get('Task')}" + ("" if other.book_id == b.book.pk else f" ({other.book.client.name})") + ". Stop it first.")
    x.data["timer"] = {"user": a.user.pk, "at": timezone.now().isoformat(timespec="seconds")}


def running(x: Simple) -> int | None:
    """Minutes since the timer was started; None when it does not run. A started minute counts."""
    at = (x.data.get("timer") or {}).get("at")
    if not at:
        return None
    return max(int((timezone.now() - dt.datetime.fromisoformat(at)).total_seconds() + 59) // 60, 1)


def since(x: Simple) -> str:
    return timezone.localtime(dt.datetime.fromisoformat(x.data["timer"]["at"])).strftime("%H:%M")


def timer_do(c) -> dict:
    """The buttons Start Timer and Stop Timer of an entry."""
    from .forms import stop
    x = c.x
    c.a.need("timesheet", "e")
    if c.name == "Start Timer":
        if x.status in ("Invoiced", "Billed"):
            stop("This time stands on an invoice.")
        start_timer(c.b, c.a, x)
        x.save()
        c.log(f"Timer started: {x.data.get('Project')}, {x.data.get('Task')}")
        return {"toast": "The timer runs"}
    n = running(x)
    if n is None:
        stop("No timer runs on this entry")
    if x.data["timer"]["user"] != c.a.user.pk and c.a.rank < 2:
        stop("Only the person who started the timer, a Manager or a Partner can stop it.", code="no_right")
    x.data.pop("timer")
    x.data["Time"] = hhmm(minutes(x.data.get("Time")) + n)
    x.save()
    c.log(f"Timer stopped after {hhmm(n)}: {x.data.get('Project')}, {x.data.get('Task')}")
    return {"toast": f"{hhmm(n)} added, {x.data['Time']} in all"}
