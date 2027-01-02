"""
The work of the CA firm itself (brief, I7): one client of CA Mitra holds the books of the firm. There the clients of the firm are
customers with a project, the open GST and TDS tasks of CA Mitra can be chosen in the time sheet, and hours and fee are shown for each
client. Projects, time sheet, budget and invoice are those of projects.py.
"""
from __future__ import annotations

from collections import defaultdict

from apps.core.models import Client
from apps.gst.models import GstRegistration, GstTask
from apps.tds.models import QUARTERLY, TdsTask

from . import lists, projects, store
from .access import Access
from .books import Books
from .forms import stop
from .models import Book, DocumentLine, Party, Simple
from .save import key_for
from .spec import options
from .sums import D, ZERO, r2
from .text import date

ADD = "Add clients of the firm"
MORE = 200


def is_own(b: Books) -> bool:
    return bool(b.setting("own"))


def check(b: Books):
    """Before the books are marked as those of the firm: only one client can hold them."""
    other = Book.objects.filter(client__firm=b.book.client.firm, settings__own=True).exclude(pk=b.book.pk).select_related("client").first()
    if other:
        stop(f"{other.client.name} holds the books of the firm already. Take the mark out there first.", "own")


def _new(b: Books) -> list[Client]:
    have = {p.data.get("client") for p in b.parties.values()}
    return [c for c in Client.objects.filter(firm=b.book.client.firm).exclude(pk=b.book.client_id).order_by("name") if c.pk not in have]


def add(b: Books, a: Access, v, ok) -> dict:
    """Clients of CA Mitra as customers, each with a project for the work of the firm."""
    from .actions import field, win
    a.need("projects", "c")
    a.need("customers", "c")
    if not is_own(b):
        stop("This is only for the books of the firm itself: Settings, Organisation Profile.")
    if a.rank < 2:
        stop("Only a Manager or a Partner can do this: an Article does not see all clients.", code="no_right")
    new, how = _new(b), options("billing")
    if v is None:
        if not new:
            return {"say": "All clients of the firm are here already."}
        return win(ADD, ADD, [{**field("how", "Billing Method", "list", how[1], must=True, text=how[1]), "opts": how}, field("rate", "Rate Per Hour, or the fixed fee", "money", help="For all that are added now. It can be changed in each project."),
                              field("g", "Clients", "grid", [["Yes", c.name] for c in new[:MORE]], cols=[["Add", "list", ["Yes", "No"]], ["Client", "show"]])],
                   "Add", wide=640, note=f"The first {MORE} of {len(new)}. Open this again for the rest." if len(new) > MORE else "Name, PAN, GSTIN and address come from CA Mitra.")
    if v.get("how") not in how:
        stop("Choose the billing method", "how")
    rows, fee = v.get("g") or [], r2(D(v.get("rate")))
    chosen = [c for c, r in zip(new, rows) if r and r[0] == "Yes" and len(r) > 1 and r[1] == c.name]
    if len(rows) != len(new[:MORE]):
        stop("The list of clients has changed. Open the window again.")
    if not chosen:
        stop("Choose at least one client")
    gst: dict = {}
    for g in GstRegistration.objects.filter(client__in=chosen, status="ACTIVE").order_by("gstin"):
        gst.setdefault(g.client_id, g)
    taken, names = {p.name.lower() for p in Simple.objects.filter(book=b.book, page="projects")}, {p.name.lower(): p for p in b.parties.values() if p.kind == "c"}
    fixed = how.index(v["how"]) == 0
    for c in chosen:
        x, g = names.get(c.name.lower()), gst.get(c.pk)
        if x is None or x.data.get("client"):  # a second client of the same name is a customer of its own
            x = Party(book=b.book, kind="c", key=key_for(Party, b, "c"), name=c.name if x is None else f"{c.name} ({c.pan[-4:] or c.pk})", gstin=g.gstin if g else "", pan=c.pan, state=(g.state_code if g else "") or b.book.org.get("state") or "", terms="Net 30", currency="INR",
                      treatment="Registered Business - Regular" if g else "Consumer", data={"email": c.email, "phone": c.mobile, "v": {}})
        x.data = {**x.data, "client": c.pk}
        x.save()
        b.know(x)
        names.setdefault(x.name.lower(), x)
        if x.name.lower() in taken:
            continue
        own = {"Project Name": x.name, "Customer Name": x.name, "Billing Method": v["how"], "Rate Per Hour": "" if fixed else str(fee)}
        Simple(book=b.book, page="projects", key=key_for(Simple, b, "pr", page="projects"), name=x.name, status="Active", date=b.today,
               data={**own, "cust": x.key, "tables": {}, "v": {**own, "Customer Name": x.key, "Total Project Cost": str(fee) if fixed and fee else ""}}).save()
        taken.add(x.name.lower())
    store.log(b, "import", f"{len(chosen)} clients of the firm added as customers and projects", "projects")
    return {"toast": f"{len(chosen)} {'client' if len(chosen) == 1 else 'clients'} added"}


def tasks(b: Books, p: Simple | None) -> list[str]:
    """The open tasks of CA Mitra for the client of a project."""
    x = b.parties.get(p.data.get("cust") or "") if p is not None and is_own(b) else None
    if x is None or not x.data.get("client"):
        return []
    firm, who = b.book.client.firm, x.data["client"]
    out = [f"{t.get_kind_display()}, {t.registration.gstin}, {date(t.period_start)}" + (f" to {date(t.period_end)}" if t.period_end != t.period_start else "")
           for t in GstTask.objects.filter(firm=firm, registration__client=who, status=GstTask.OPEN).select_related("registration").order_by("due_date", "id")[:50]]
    kind = dict(QUARTERLY)
    return out + [f"TDS {t.fy} Q{t.quarter}, {kind.get(t.purpose, t.purpose)}: {t.name}" for t in TdsTask.objects.filter(firm=firm, tan__client=who, state=TdsTask.OPEN).order_by("due", "place", "id")[:50]]


def fees(b: Books, start, to) -> list[tuple[str, list]]:
    """For each customer with projects: logged, billable, billed and open hours, what was billed for them, what is open."""
    by = {p.name: p for p in Simple.objects.filter(book=b.book, page="projects")}
    got: dict = defaultdict(lambda: [0, 0, 0, 0, ZERO, ZERO])
    for t in Simple.objects.filter(book=b.book, page="timesheet", date__gte=start, date__lte=to):
        p = by.get(t.data.get("Project"))
        if p is None or t.data.get("timer"):
            continue
        r, m = got[p.data.get("Customer Name") or "No customer"], projects.minutes(t.data.get("Time"))
        r[0] += m
        if t.status != "Non-Billable":
            r[1] += m
            done = t.status in ("Invoiced", "Billed")
            r[2 if done else 3] += m
            if not done and not projects.fixed(p):
                r[5] += projects.rate_of(p, t.data.get("Task"), t.data.get("User")) * m / 60
    for who, net, fx in DocumentLine.objects.filter(document__book=b.book, document__kind="invoice", document__date__gte=start, document__date__lte=to, data__src__regex="^(time|fixed):").exclude(document__status__in=lists.HOLD).values_list("document__party_id", "net", "document__fx"):
        x = b.party_of.get(who)
        got[x.name if x else "No customer"][4] += r2(net * fx)
    return sorted(got.items())


__all__ = ["ADD", "add", "check", "fees", "is_own", "tasks"]
