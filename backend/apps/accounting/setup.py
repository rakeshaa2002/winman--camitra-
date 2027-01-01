"""
Setting up the books of a client (brief, K1): three steps, then the first steps. What the client record, the GST module and the
TDS module know already is filled in and is not asked twice.
"""
from __future__ import annotations

import re

from apps.core import clock, statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.gst.models import COMPOSITION

from . import store
from .access import is_outside, own_role, books_of
from .actions import field
from .books import Books, day, year_of
from .forms import Ask, stop
from .models import Account, AcMember, Book, Simple
from .spec import options, spec
from .sums import D
from .text import date, num

WHO = ("Partner", "Manager", "Senior")
OF_STATUS = {statuses.INDIVIDUAL: "Proprietor", statuses.FIRM: "Partnership Firm", statuses.LLP: "LLP", statuses.DOMESTIC_CO: "Private Limited Company"}


def may(user):
    if is_outside(user) or own_role(user, None) not in WHO:
        raise BusinessRuleError("Only a Partner, a Manager or a Senior can set up the books of a client.", code="no_right", status_code=403)


def waiting(firm):
    """The clients of the firm without books."""
    return Client.objects.filter(firm=firm, unsaved=False, book=None).order_by("name")


def _client(firm, key) -> Client:
    c = Client.objects.filter(firm=firm, unsaved=False, pk=key if str(key).isdigit() else 0).first()
    if c is None:
        raise BusinessRuleError("This client is not there.", code="not_found", status_code=404)
    if Book.objects.filter(client=c).exists():
        raise BusinessRuleError(f"{c.name} has books already.", code="have_books", details={"client": c.pk})
    return c


def _states() -> list[str]:
    return options("state")


def _known(c: Client) -> dict:
    """What other parts of CA Mitra know of this client."""
    reg = c.gst_registrations.filter(status="ACTIVE").order_by("valid_from", "pk").first()
    now = reg.type_on(clock.today()) if reg else None
    tan = c.tans.exclude(tan="").filter(demo=False).first()
    return {"gstin": reg.gstin if reg else "", "since": str(reg.valid_from) if reg else "", "composition": bool(now) and now.tax_payer_type == COMPOSITION,
            "tan": tan.tan if tan else ""}


def show(user, q) -> dict:
    may(user)
    firm, steps = user.firm, [t.split(": ")[1] for t, _ in spec("setup")]
    out = {"steps": steps, "today": str(clock.today()), "clients": [[str(c.pk), c.name, c.pan] for c in waiting(firm)], "client": "", "fields": [[], []], "modules": [[m, bool(on), note] for m, on, note in spec("modules")]}
    if not q.get("client"):
        return out
    c, x = _client(firm, q["client"]), spec("setUp")
    k = _known(c)
    state = next((s for s in _states() if s[:2] == k["gstin"][:2]), "")
    lst = lambda key, label, v, opts, **y: {**field(key, label, "list", v, text=v, **y), "opts": opts}  # noqa: E731
    seg = lambda key, label, v, **y: {**field(key, label, "seg", v, **y), "opts": ["Yes", "No"]}  # noqa: E731
    first = [field("start", "Books start date", "date", str(year_of(clock.today())), must=True, help="The balances of the day before are the opening balances"), lst("btype", "Business Type", OF_STATUS.get(c.assessee_status) or next((o for o in options("constitution") if o.lower() in c.get_assessee_status_display().lower()), ""), options("constitution"), must=True),
             lst("industry", "Industry", "", options("industry")), lst("before", "I do my accounting using", "", options("before")),
             field("addr", "Company Address", "area", c.address), lst("state", "State/Union Territory", state, _states(), must=True, help="Decides between CGST with SGST and IGST")]
    second = [seg("gst", "Is this business registered for GST?", "Yes" if k["gstin"] else "No", must=True), field("gstin", "GSTIN", v=k["gstin"], must=True, of="gst", help="15 signs. The PAN in it has to be the one of the client"), field("since", "GST Registered On", "date", k["since"], of="gst"),
              field("composition", "Composition Scheme", "tick", k["composition"], of="gst"), {**field("comprate", "Rate of the composition scheme", "list", "", must=True, of="composition"), "opts": [f"{r}% {t}" for r, t in x["composition"]]},
              field("rcm", "Reverse Charge: use reverse charge in sales", "tick", False, of="gst"), field("trade", "Import / Export: overseas trading, account for customs duty", "tick", False, of="gst"),
              seg("tds", "TDS is deducted by this business", "Yes" if k["tan"] else "No"), field("tan", "TAN", v=k["tan"], of="tds", help="4 letters, 5 digits, 1 letter. It can be entered later")]
    return {**out, "client": str(c.pk), "name": c.name, "pan": c.pan, "fields": [first, second]}


def make(user, client, v: dict, modules: list, ok=()) -> dict:
    """Makes the books. Nothing is saved before all three steps are right."""
    may(user)
    c, ready = _client(user.firm, client), spec("setUp")
    start = day(v.get("start") or None)
    if start is None:
        stop("Enter the start date of the books", "start")
    if start > clock.today().replace(year=clock.today().year + 1, day=1):
        stop("The start date is more than a year away", "start")
    if (start.month, start.day) != (4, 1) and "start" not in ok:
        raise Ask(ask="sure", title="The books do not start on 1 April", text=f"They start on {date(start)}. This is right for a new business, or when the change comes in the middle of a year. The opening balances are then those of the day before.", yes="Go on", code="start")
    if v.get("btype") not in options("constitution"):
        stop("Choose the business type", "btype")
    if v.get("state") not in _states():
        stop("Choose the state", "state")
    for k, n in (("industry", "industry"), ("before", "before")):
        if v.get(k) and v[k] not in options(n):
            stop("Choose an entry of the list", k)
    state, gst, gstin, rate, tan = v["state"][:2], v.get("gst") == "Yes", "", "", ""
    if gst:
        from apps.gst.gstin import problem
        gstin = re.sub(r"\s", "", str(v.get("gstin") or "")).upper()
        if not gstin:
            stop("Enter the GSTIN", "gstin")
        if problem(gstin):
            stop(problem(gstin), "gstin")
        if c.pan and gstin[2:12] != c.pan:
            stop("The GSTIN does not contain the PAN of the client", "gstin")
        if gstin[:2] != state:
            stop("The state does not fit the GSTIN, which begins with the code of its state", "state")
        if v.get("composition"):
            rate = next((str(r) for r, t in ready["composition"] if f"{r}% {t}" == v.get("comprate")), "")
            if not rate:
                stop("Choose the rate of the composition scheme", "comprate")
    if v.get("tds") == "Yes" and v.get("tan"):
        tan = str(v["tan"]).strip().upper()
        if not re.fullmatch(r"[A-Z]{4}\d{5}[A-Z]", tan):
            stop("A TAN has 4 letters, 5 digits and a letter", "tan")
    names = [m[0] for m in spec("modules")]
    on = {m: m in (modules or []) for m in names}
    comp = gst and bool(v.get("composition"))
    book = Book.objects.create(firm=user.firm, client=c, start=start,
                               org={"name": c.name, "short": c.name, "btype": v["btype"], "industry": v.get("industry") or "", "before": v.get("before") or "", "state": state, "gstin": gstin, "pan": c.pan, "tan": tan,
                                    "addr": str(v.get("addr") or "").strip(), "phone": c.mobile, "email": c.email, "composition": comp},
                               settings={"costing": "FIFO", "modules": on, "gst": {"legal": c.name, "since": v.get("since") or "" if gst else "", "comprate": rate if comp else "", "rcm": gst and bool(v.get("rcm")), "trade": gst and bool(v.get("trade"))}})
    not_for = {k for k, kinds in ready["accountsOf"].items() if v["btype"] not in kinds}
    Account.objects.bulk_create([Account(book=book, key=r[0], name=r[1], type=r[2], line=r[3] or "", system=bool(len(r) > 5 and r[5]), active=r[0] not in not_for, position=n, watch=r[0] in ("cash", "ar", "ap"))
                                 for n, r in enumerate(spec("accounts"))])
    for n, t in enumerate(ready["assetTypes"]):
        Simple.objects.create(book=book, page="assettypes", key=f"at{n + 1}", name=t["name"], data=t)
    if not books_of(user).filter(pk=book.pk).exists():
        AcMember.objects.create(user=user, book=book, role=own_role(user, None))  # a person with single clients keeps the one they set up
    b = Books(book)
    store.log(b, "create", f"The books of {c.name} were set up, they start on {date(start)}", "settings", new={"Business Type": v["btype"], "State": v["state"], "GST": "Yes" if gst else "No", "Composition Scheme": f"{num(D(rate))}%" if rate else "No", "Modules": ", ".join(m for m in names if on[m])})
    return {"client": c.pk, "name": c.name, "first": first_steps(b), "toast": f"The books of {c.name} are ready"}


def first_steps(b: Books) -> list[list[str]]:
    """What comes next, with what is done already."""
    from .models import BankLine, Document
    done = {"opening": Document.objects.filter(book=b.book, kind__in=("open", "opinv", "opbill")).exists() or any(i.open_qty for i in b.items.values()),
            "accounts": any(x.type == "Bank" for x in b.accounts.values()), "import": Document.objects.filter(book=b.book).exclude(kind="open").exists() or bool(b.parties),
            "bank": BankLine.objects.filter(book=b.book).exists(), "people": AcMember.objects.filter(book=b.book).exists()}
    bank = next((x.key for x in b.accounts.values() if x.type == "Bank"), "")
    return [[t, note, go.format(bank=bank) if bank or "{bank}" not in go else "coa/new", "done" if done[k] else ""] for k, t, note, go in spec("setUp")["first"]]
