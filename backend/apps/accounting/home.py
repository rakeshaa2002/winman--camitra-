"""The pages around the books: all clients, the frame (menu, plus, messages) and the home page (brief, Part B)."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from django.db.models import Count, Max, Q, Sum

from . import demo, ledger, lists, projects as work
from .access import Access, MODULE, books_of, is_outside, own_role, part_of
from .assets import add_months, month_end
from .books import Books, balance, day, live, state
from .ledger import is_pl
from .models import AcMember, BankLine, Book, BookEvent, DayTotal, Document, EntryLine, Paper, PeriodLock, Reconciliation, Sent, Simple
from .periods import months, period
from .portal import for_client
from .prefs import on
from .spec import options, page as page_spec, spec
from .sums import D, ZERO, r2
from .text import date, drcr, fm, month, num, rs, share

MONEY = ("Cash", "Bank", "Payment Clearing")
PLUS = {"Item": "items", "Customer": "customers", "Vendor": "vendors", "Voucher": "vouchers", "Manual Journal": "journals", "Log Time": "timesheet", "Upload a document": "documents", "Quote": "quotes", "Sales Order": "salesorders", "Delivery Challan": "challans",
        "Invoice": "invoices", "Retail Invoice": "invoices", "Retainer Invoice": "retainers", "Payment Received": "receipts", "Recurring Invoice": "recinvoices", "Credit Note": "creditnotes", "Expense": "expenses", "Recurring Expense": "recexpenses", "Purchase Order": "purchaseorders",
        "Bill": "bills", "Payment Made": "payments", "Recurring Bill": "recbills", "Vendor Credit": "vendorcredits"}
OWN = {"Voucher": "vouchers", "Upload a document": "documents?add=1", "Retail Invoice": "invoices/new?retail=1", "Bank Account": "banking?add=1", "Import Statement": "banking/{bank}/import", "Bank Transfer": "banking/{bank}?add=Transfer To Another Account",
       "Card Payment": "banking/{bank}?add=Card Payment", "Owner Drawings": "banking/{bank}?add=Owner Drawings", "Other Income": "banking/{bank}?add=Other Income"}
FIND = {"Banking": "banking", "Payments Received": "receipts", "Payments Made": "payments", "Manual Journals": "journals", "Chart of Accounts": "coa", "Reports": "reports", "Sales Orders": "salesorders", "Credit Notes": "creditnotes", "Purchase Orders": "purchaseorders", "Vendor Credits": "vendorcredits"}
SEARCH = ["Customers", "Vendors", "Items", "Banking", "Quotes", "Sales Orders", "Invoices", "Payments Received", "Credit Notes", "Expenses", "Purchase Orders", "Bills", "Payments Made", "Vendor Credits", "Manual Journals", "Chart of Accounts", "Reports"]


# ------------------------------------------------ all clients

def firm(user, which: str) -> dict:
    books = list(books_of(user))
    ids = [b.pk for b in books]
    count = lambda q: dict(q.values_list("book").annotate(n=Count("pk")))  # noqa: E731
    lines = count(BankLine.objects.filter(book__in=ids, state="un"))
    wait = count(Document.objects.filter(book__in=ids, status="Pending Approval"))
    papers = count(Paper.objects.filter(book__in=ids, status="Processed"))
    last = {e["book"]: e["at"] for e in BookEvent.objects.filter(book__in=ids).values("book").annotate(at=Max("at"))}
    closed = defaultdict(list)
    for l in PeriodLock.objects.filter(book__in=ids):
        closed[l.book_id].append(l.date)
    staff = defaultdict(list)
    for m in AcMember.objects.filter(book__in=ids).select_related("user"):
        staff[m.book_id].append((m.user_id, f"{m.user.get_full_name() or m.user.username} ({m.role})"))
    rows = []
    for b in books:
        open_ = lines.get(b.pk, 0), wait.get(b.pk, 0), papers.get(b.pk, 0)
        mine = any(u == user.pk for u, _ in staff[b.pk])
        if which == "My clients" and not (mine or own_role(user, None) == "Partner") or which == "With open work" and not sum(open_):
            continue
        s, now = b.settings, b.today or dt.date.today()
        before = now.replace(day=1) - dt.timedelta(1)
        tds = any(m in s.get("tds_filed", []) for m in (f"{before:%Y-%m}",))
        rows.append({"id": b.client_id, "v": [b.client.name, b.org.get("btype") or "", b.org.get("use") or s.get("use") or "Full books", *(n or "-" for n in open_), month(min(closed[b.pk])) if closed[b.pk] else "-",
                                              ("GSTR-3B of %s open" % f"{before:%b}" if b.org.get("gstin") else "-"), "-" if not b.org.get("tan") else "Filed" if tds else f"{before:%b} open", ", ".join(n for _, n in staff[b.pk]) or "-", date(last[b.pk].date()) if b.pk in last else "-"], "demo": bool(b.demo)})
    return {"cols": spec("firmCols"), "rows": rows, "filters": ["All clients", "My clients", "With open work"], "filter": which, "canSetUp": (can := own_role(user, None) in ("Partner", "Manager", "Senior")),
            "demos": len(demo.missing(user.firm)) if can and not is_outside(user) else 0}


# ------------------------------------------------ the frame

def first_bank(b: Books) -> str:
    return next((x.key for x in b.accounts.values() if x.type == "Bank" and x.active), "cash")


def counts(b: Books) -> dict:
    return {"banking": BankLine.objects.filter(book=b.book, state="un").count(), "documents": Paper.objects.filter(book=b.book, status="Processed").count()}


def frame(b: Books, a: Access) -> dict:
    n, nav = counts(b), []
    for name, sub in spec("nav"):
        if isinstance(sub, list):
            kids = [{"text": t, "page": p, "new": p in spec("pages") and a.can(p, "c")} for t, p in sub if a.on(p) and a.can(p)]
            if kids:
                nav.append({"text": name, "sub": kids})
        elif a.part({"Banking": "Banking", "Documents": "Documents", "Settings": "Settings"}.get(name, "Reports")) and not (sub == "home" and a.role == "Timesheet staff"):
            nav.append({"text": name, "page": sub, "n": n.get(sub, 0)})
    plus, bank = {}, first_bank(b)
    for g, names in spec("plus").items():
        got = [{"text": x, "go": OWN[x].format(bank=bank) if x in OWN else f"{PLUS[x]}/new"} for x in names if (x in PLUS and a.on(PLUS[x]) and a.can(PLUS[x], "c")) or (x not in PLUS and a.part("Banking", "c"))]
        if got:
            plus[g] = got
    o, year = b.book.org, year_text(b.today)
    return {"client": b.book.client_id, "name": o.get("name") or b.book.client.name, "short": o.get("short") or b.book.client.name, "gstin": o.get("gstin") or "", "btype": o.get("btype") or "", "year": year, "today": str(b.today), "demo": bool(b.book.demo), "start": str(b.book.start), "nav": nav, "plus": plus,
            "role": a.role, "own": a.own, "user": a.user.get_full_name() or a.user.username, "roles": list(a.roles) if a.own == "Partner" else [], "notes": notes(b, a), "recent": a.seat.data.get("hist") or [], "find": [{"text": x, "page": FIND.get(x, x.lower())} for x in SEARCH if a.can(FIND.get(x, x.lower()))],
            "state": o.get("state") or "", "home": landing(a), "vouchers": a.can("journals", "c"), "outside": a.user.role == "outside"}


def year_text(d: dt.date) -> str:
    y = d.year - (d.month < 4)
    return f"{y}-{(y + 1) % 100:02d}"


def landing(a: Access) -> str:
    """The page a role starts on."""
    return "timesheet" if a.role == "Timesheet staff" else "home" if a.part("Reports") else "invoices"


def msme_late(b: Books) -> list[Document]:
    small = {p.pk: int((p.data.get("msme") or {}).get("days") or 15) for p in b.parties.values() if (p.data.get("msme") or {}).get("type") in ("Micro", "Small")}
    return [d for d in Document.objects.filter(book=b.book, kind__in=("bill", "opbill"), party__in=small) if balance(d) > 0 and d.date + dt.timedelta(small[d.party_id]) < b.today]


def dues(b: Books) -> list[list[str]]:
    """TDS and GST of the month before (the days are rows of the law tables of this module)."""
    o, before, out = b.book.org, b.today.replace(day=1) - dt.timedelta(1), []
    nxt = before + dt.timedelta(1)
    days = spec("due_days")
    if o.get("tan"):
        on = nxt.replace(day=days["tds_march"]) if before.month == 3 else nxt.replace(day=days["tds"])
        out.append([f"TDS of {before:%B}: pay by {on.day} {on:%B}", "tds"])
    if o.get("gstin") and not o.get("composition"):
        out.append([f"GSTR-3B of {before:%B}: file by {days['gst3b']} {nxt:%B}", "gst"])
    return out


def notes(b: Books, a: Access) -> list[list[str]]:
    out, wait, n = [], list(Document.objects.filter(book=b.book, status="Pending Approval").values_list("kind", flat=True)), counts(b)["banking"]
    if wait and any("a" in v for v in a.rights.values()):
        out.append([f"{len(wait)} {'entry waits' if len(wait) == 1 else 'entries wait'} for approval", f"{lists.PG.get(wait[0], 'invoices')}?view=Pending Approval"])
    if n and a.part("Banking"):
        out.append([f"{n} bank {'line is' if n == 1 else 'lines are'} not booked", f"banking/{first_bank(b)}"])
    late = msme_late(b) if a.part("Reports") else []
    if late:
        out.append([f"{len(late)} {'bill' if len(late) == 1 else 'bills'} of a micro or small vendor {'is' if len(late) == 1 else 'are'} late", "reports/msme"])
    ready = Sent.objects.filter(book=b.book, state="Ready").count()
    if ready and a.part("Sales"):
        out.append([f"{ready} {'mail is' if ready == 1 else 'mails are'} ready to send", "settings/mails"])
    told = Sent.objects.filter(book=b.book, state="Open") if a.role in ("Partner", "Manager", "Senior", "Article") else []
    out += [[s.subject[:160], f"{s.page}/{s.key}" if s.page in spec("pages") and s.key else s.page or "settings/Mails"] for s in told[:8]]
    if a.role == "Partner" and on(b, "Locked month is opened"):
        from .accountant import unlocked_lately
        out += [[f"{e.text.split('. It was')[0]} by {e.who}: {e.why}"[:160], "locking"] for e in unlocked_lately(b)]
    return out + (dues(b) if a.part("Reports") else [])


# ------------------------------------------------ the home page

def _split(b: Books, kinds) -> tuple:
    now, late = ZERO, ZERO
    for d in Document.objects.filter(book=b.book, kind__in=kinds):
        left = balance(d) * d.fx
        if left > 0:
            if d.due and d.due < b.today:
                late += left
            else:
                now += left
    return r2(now), r2(late)


def cash_in_out(b: Books, keys: list[str], start: dt.date, to: dt.date) -> tuple:
    """What came in and went out, without transfers between own accounts."""
    got = EntryLine.objects.filter(book=b.book, entry__live=True, date__gte=start, date__lte=to, account__key__in=keys).exclude(entry__kind="transfer").aggregate(i=Sum("debit"), o=Sum("credit"))
    return got["i"] or ZERO, got["o"] or ZERO


def by_month(b: Books, start: dt.date, to: dt.date) -> dict:
    """Debit less credit of each account in each month."""
    out = defaultdict(lambda: defaultdict(lambda: ZERO))
    for acc, d, dr, cr in DayTotal.objects.filter(book=b.book, date__gte=start, date__lte=to).values_list("account_id", "date", "debit", "credit"):
        out[d.replace(day=1)][b.account_of[acc].key] += dr - cr
    return out


def cash_basis(b: Books, start: dt.date, to: dt.date) -> dict:
    """Income and expense of each month when the money moved: a receipt or payment carries its share of the income or the cost of what it settles."""
    from .cashbasis import moved_by_month
    return moved_by_month(b, start, to)


def home(b: Books, a: Access, q: dict) -> dict:
    a.need_part("Reports")
    today = b.today
    per = lambda k, d="This Year": q.get(k) if q.get(k) in options("period") else d  # noqa: E731
    span = lambda k: period(per(k), today)  # noqa: E731
    bal = ledger.balances(b, today)
    money = [x for x in b.accounts.values() if x.type in MONEY]
    keys = [x.key for x in money]
    # cash flow
    f, to = span("cf")
    moves = by_month(b, f, min(to, today))
    opening = sum((v for k, v in ledger.balances(b, f - dt.timedelta(1)).items() if k in keys), ZERO)
    run, line = opening, []
    for m in months(f, min(to, today)):
        run += sum((v for k, v in moves[m].items() if k in keys), ZERO)
        line.append([month(m), r2(run)])
    inn, out = cash_in_out(b, keys, f, min(to, today))
    # income and expense
    f2, to2 = span("ie")
    basis = "Cash" if q.get("basis") == "Cash" else "Accrual"
    moves2 = by_month(b, f2, min(to2, today)) if basis == "Accrual" else cash_basis(b, f2, min(to2, today))
    bars = []
    for m in months(f2, min(to2, today)):
        i = -sum((v for k, v in moves2[m].items() if b.accounts[k].type in ("Income", "Other Income")), ZERO)
        e = sum((v for k, v in moves2[m].items() if b.accounts[k].type in ("Cost of Goods Sold", "Expense", "Other Expense")), ZERO)
        bars.append([month(m), r2(i), r2(e)])
    # top expenses
    f3, to3 = span("te")
    top = sorted(((v, k) for k, v in ledger.moved(b, f3, to3).items() if b.accounts[k].type in ("Expense", "Other Expense") and v > 0), reverse=True)[:6]
    rc, ro = _split(b, ("invoice", "opinv"))
    pc, po = _split(b, ("bill", "opbill"))
    blocks = {
        "receivables": {"now": rs(rc), "late": rs(ro), "total": rs(rc + ro), "share": _share(rc, ro), "go": ["reports/aras", "reports/arad"], "new": "invoices/new" if a.can("invoices", "c") else ""},
        "payables": {"now": rs(pc), "late": rs(po), "total": rs(pc + po), "share": _share(pc, po), "go": ["reports/apas", "reports/apad"], "new": "bills/new" if a.can("bills", "c") else ""},
        "todo": todo(b, a),
        "cash": {"period": per("cf"), "line": line, "side": [[f"Cash as on {date(f)}", rs(opening)], ["Incoming", rs(inn)], ["Outgoing", rs(out)], [f"Cash as on {date(min(to, today))}", rs(run)]]},
        "banks": banks(b, bal) if a.part("Banking") else [],
        "income": {"period": per("ie"), "basis": basis, "bars": bars, "sum": [rs(sum((x[1] for x in bars), ZERO)), rs(sum((x[2] for x in bars), ZERO))]},
        "top": {"period": per("te"), "rows": [[b.accounts[k].name, fm(v), num(share(v, top[0][0])), f"reports/acctx?acc={k}"] for v, k in top]},
        "projects": projects(b) if a.module("Time Tracking") and a.can("projects") else [],
        "asked": for_client(b, a),
        "watch": [[x.name, drcr(bal.get(x.key, ZERO)), f"reports/acctx?acc={x.key}"] for x in b.accounts.values() if x.watch],
    }
    return {"title": b.book.org.get("short") or b.book.client.name, "btype": b.book.org.get("btype") or "", "demo": bool(b.book.demo), "on": date(today), "periods": [p for p in options("period") if p != "Custom"], "blocks": blocks}


def _share(now, late) -> list[str]:
    all_ = now + late
    return [num(share(now, all_)), num(share(late, all_))] if all_ else ["0", "0"]


def banks(b: Books, bal: dict) -> list[list]:
    """Each account with lines that are not booked, the balance of the bank and the balance of the books."""
    open_ = dict(BankLine.objects.filter(book=b.book, state="un").values_list("account").annotate(n=Count("pk")))
    said: dict = {}
    for l in BankLine.objects.filter(book=b.book, balance__isnull=False).order_by("date", "id"):
        said[l.account_id] = l.balance
    out = []
    for x in b.accounts.values():
        if x.type in ("Bank", "Credit Card") or x.type in MONEY and bal.get(x.key):
            out.append({"name": x.name, "n": open_.get(x.pk, 0), "bank": rs(said[x.pk]) if x.pk in said else "", "book": rs(bal.get(x.key, ZERO)), "go": f"banking/{x.key}" if x.type in ("Bank", "Credit Card") else f"reports/acctx?acc={x.key}"})
    return out


def projects(b: Books) -> list[dict]:
    """The projects with "Add to the watchlist on my dashboard"; all of them as long as none has it."""
    hours, out = work.project_hours(b), []
    all_ = list(Simple.objects.filter(book=b.book, page="projects").exclude(status="Inactive").order_by("id"))
    watched = [p for p in all_ if (p.data.get("v") or {}).get("Add to the watchlist on my dashboard")]
    for p in (watched or all_)[:12]:
        d = {**p.data, **hours.get(p.name, {})}
        spent = sum((x.sub for x in Document.objects.filter(book=b.book, kind="expense", status="Unbilled", data__proj=p.name)), ZERO)
        out.append({"go": f"projects/{p.key}", "v": [p.name, d.get("Customer Name") or "", str(d.get("Unbilled Hours") or "0"), rs(D(d.get("Unbilled Amount"))), rs(spent)]})
    return out


def todo(b: Books, a: Access) -> list[list]:
    n = counts(b)
    docs = list(Document.objects.filter(book=b.book).filter(Q(status__in=("Pending Approval", "Draft")) | Q(kind__in=("invoice", "opinv"))))
    wait = [d for d in docs if d.status == "Pending Approval"]
    late = [d for d in docs if d.kind in ("invoice", "opinv") and live(d) and state(d, b.today) == "Overdue"]
    rows = [[n["banking"], "bank lines to book", f"banking/{first_bank(b)}"], [len(wait), "entries to approve", f"{lists.PG.get(wait[0].kind, 'invoices') if wait else 'invoices'}?view=Pending Approval"], [n["documents"], "documents to check", "documents"],
            [len(late), "overdue invoices", "invoices?view=Overdue"], [len(msme_late(b)), "micro or small vendors to pay, late", "reports/msme"], [sum(d.status == "Draft" and d.kind == "invoice" for d in docs), "draft invoices", "invoices?view=Draft"]]
    last = PeriodLock.objects.filter(book=b.book).order_by("date").first()
    first = add_months(last.date.replace(day=1), 1) if last else b.book.start
    open_ = [m for m in months(first, b.today) if month_end(m) < b.today.replace(day=1)]
    rows.append([len(open_), "months not closed", "locking"])
    rows += [["", t, go] for t, go in dues(b)]
    return [[x, t, go] for x, t, go in rows]


__all__ = ["firm", "frame", "home", "Book", "MODULE", "Reconciliation", "day", "is_pl", "page_spec", "part_of"]
