"""
The two portals (brief, I6).

1. A customer of our client opens it with a link, without a login: own documents, payments, statement; accepts or declines a quote,
   writes a comment, sends a file. What is possible stands in Settings, Customer Portal. The link names one party, ends on a day, and
   stops working when the portal is switched off for this party or a new link is made.
2. Our client logs in with the role Client. Home then shows what the firm asks (`for_client`): questions on bank lines, papers that
   are missing, reports that the firm shared. The answer to a question goes back to its bank line.

Nothing that comes in here is posted: a file waits in the inbox, an accepted quote makes at most what the settings say, with the
rights of the person who made the link.
"""
from __future__ import annotations

import datetime as dt

from django.core import signing
from django.db.models import Max

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import User

from . import lists, records, store
from . import rules as by_rule
from .access import Access
from .books import Books, balance, day, live, state
from .forms import stop
from .models import BankLine, BankMatch, Book, Comment, Document, Paper, Sent
from .sums import ZERO
from .text import cur, date, fm, rs

SALT = "accounting-portal"
DAYS = ("30 days", "90 days", "1 year")
LENGTH = {"30 days": 30, "90 days": 90, "1 year": 365}
SEEN = {"quotes": ("quote",), "invoices": ("invoice", "opinv", "retainer"), "payments": ("receipt",), "credits": ("creditnote",)}
NAMES = {"quotes": "Quotes", "invoices": "Invoices", "payments": "Payments", "credits": "Credit Notes", "statement": "Statement of Accounts", "files": "Send a file"}
NEVER = ("Draft", "Void", "Pending Approval", "Rejected", "Post-dated")
STATES = {"Customer Viewed": "Sent", "Approved": "Sent"}  # words for the office, not for the customer
MOST_FILES, MOST_A_DAY, KEPT = 5, 20, 500


def sets(b: Books) -> dict:
    return {"name": "", "banner": "", "accept": True, "upload": True, "statement": True, "tell": True, **(b.setting("portal_set") or {})}


# ------------------------------------------------ the link

def make_link(b: Books, a: Access, x, length: str) -> dict:
    """A new link; the one that was out before stops working."""
    if length not in LENGTH:
        stop("Choose how long the link works", "days")
    n, end = int(x.data.get("portaln") or 0) + 1, clock.today() + dt.timedelta(LENGTH[length])
    x.data = {**x.data, "portal": 1, "portaln": n}
    x.save()
    made = signing.dumps({"b": b.book.pk, "p": x.key, "n": n, "u": a.user.pk, "e": str(end)}, salt=SALT, compress=True)
    store.log(b, "share", f"Link to the portal made for {x.name}, until {date(end)}", "customers", x.key)
    store.bump(b)
    return {"title": f"Portal of {x.name}", "path": f"/portal/{made}", "text": f"Works until {date(end)}. {x.name} sees only the own documents. A link made before does not work any more."}


def enter(token: str, lock: bool = False):
    """(books, party, the person who made the link), or a refusal that tells nothing."""
    bad = BusinessRuleError("This link does not work any more. Ask for a new one.", code="not_found", status_code=404)
    try:
        t = signing.loads(token, salt=SALT)
    except signing.BadSignature:
        raise bad from None
    if day(t["e"]) < clock.today() or not Book.objects.filter(pk=t["b"]).exists():
        raise bad
    b = store.open_books(t["b"]) if lock else Books(Book.objects.select_related("client").get(pk=t["b"]))
    x = b.parties.get(t["p"])
    if x is None or x.kind != "c" or not x.data.get("portal") or int(x.data.get("portaln") or 0) != t["n"]:
        raise bad
    return b, x, User.objects.filter(pk=t["u"], is_active=True, firm_id=b.book.firm_id).first()


# ------------------------------------------------ what the customer sees

def _mine(b: Books, x, kinds=None):
    q = Document.objects.filter(book=b.book, party=x).exclude(status__in=NEVER)
    return q.filter(kind__in=kinds or [k for g in SEEN.values() for k in g])


def _state(b: Books, d: Document) -> str:
    s = state(d, b.today)
    return STATES.get(s, s)


def page(b: Books, x, q: dict) -> dict:
    s = sets(b)
    tabs = [k for k in ("quotes", "invoices", "payments", "credits") if k == "invoices" or _mine(b, x, SEEN[k]).exists()] + (["statement"] if s["statement"] else []) + (["files"] if s["upload"] else [])
    tab = q.get("tab") if q.get("tab") in tabs else "invoices"
    open_ = [d for d in _mine(b, x, ("invoice", "opinv")) if live(d) and balance(d) > 0]
    out = {"client": s["name"] or b.book.org.get("name") or b.book.client.name, "party": x.name, "banner": s["banner"], "tabs": [[k, NAMES[k]] for k in tabs], "tab": tab, "demo": bool(b.book.demo),
           "owed": [["Outstanding", _sum(open_)], ["Overdue", _sum([d for d in open_ if d.due and d.due < b.today])]], "can": {"files": s["upload"]}}
    if tab == "statement":
        start, to = b.book.start, b.today
        blocks = records.statement(b, x, start, to)
        return {**out, "blocks": [{**blocks, "rows": [{**r, "go": ""} for r in blocks["rows"]]}]}
    if tab == "files":
        mine = Paper.objects.filter(book=b.book, by=f"Portal, {x.name}"[:60]).order_by("-id")[:50]
        return {**out, "cols": ["Date", "File", "State"], "rows": [{"key": "", "v": [date(p.date), p.name, "Received" if p.document_id is None else "Checked"]} for p in mine]}
    rows = list(_mine(b, x, SEEN[tab]).order_by("-date", "-id")[:200])
    if tab == "payments":
        return {**out, "cols": ["Date", "Number", "Mode", "Amount"], "rows": [{"key": "", "v": [date(d.date), d.number, str(d.data.get("mode") or ""), cur(d.total, d.currency)]} for d in rows]}
    money = tab == "invoices"
    return {**out, "cols": ["Date", "Number", *(["Due Date"] if money else ["Expiry Date"] if tab == "quotes" else []), "State", "Amount", *(["Balance Due"] if money else [])],
            "rows": [{"key": d.key if d.kind != "opinv" else "", "v": [date(d.date), d.number, *([date(d.due) if d.due else ""] if money else [date(day(d.data["exp"])) if d.data.get("exp") else ""] if tab == "quotes" else []), _state(b, d), cur(d.total, d.currency), *([cur(balance(d), d.currency)] if money else [])]} for d in rows]}


def _sum(docs) -> str:
    """One figure for each currency: two currencies are never added."""
    by: dict = {}
    for d in docs:
        by[d.currency] = by.get(d.currency, ZERO) + balance(d)
    return " + ".join(rs(v) if c == "INR" else cur(v, c) for c, v in by.items()) or rs(ZERO)


def _document(b: Books, x, key: str) -> Document:
    d = _mine(b, x).filter(key=key).exclude(kind__in=("opinv", "receipt")).first()
    if d is None:
        raise BusinessRuleError("This document is not there.", code="not_found", status_code=404)
    return d


def one(b: Books, x, key: str) -> dict:
    d, s = _document(b, x, key), sets(b)
    said = [{"who": c.text.split("\n", 1)[0].removeprefix(MARK) if c.text.startswith(MARK) else b.book.org.get("name") or "", "text": c.text.split("\n", 1)[-1], "at": date(c.created_at.date())}
            for c in Comment.objects.filter(book=b.book, page=lists.PG[d.kind], key=d.key) if c.text.startswith((MARK, TO))]
    quote = d.kind == "quote"
    return {"key": d.key, "title": d.number, "state": _state(b, d), "blocks": [records.paper(b, None, d)], "comments": said,
            "accept": bool(quote and s["accept"] and d.status in ("Sent", "Customer Viewed", "Approved") and state(d, b.today) != "Expired")}


MARK, TO = "From the customer: ", "To the customer: "  # only these two kinds of comments leave the office


# ------------------------------------------------ what the customer does

def looked(b: Books, x, d: Document):
    """The first look at a document on a day is written down, and a quote or invoice then stands as seen."""
    if d.status == "Sent" and d.kind == "quote":
        store.change(b, d, status="Customer Viewed")
    _noted(b, x, f"Looked at {d.number}", d, tell=False, once=True)


def _noted(b: Books, x, text: str, d: Document | None = None, tell=True, once=False):
    """For the report Portal Activities, for the audit trail and, when the settings say so, as a message for the office."""
    rows, row = list(b.setting("portal") or []), [str(b.today), x.name, text]
    if once and row in rows:
        return
    b.book.settings = {**b.book.settings, "portal": [*rows, row][-KEPT:]}
    b.book.save(update_fields=["settings"])
    where = (lists.PG[d.kind], d.key) if d is not None else ("customers", x.key)
    store.log(b, "portal", text, *where, getattr(d, "number", "") or "", by=f"{x.name}, portal")
    if sets(b)["tell"]:
        Sent.objects.create(book=b.book, kind="Customer portal", page=where[0], key=where[1], to="", subject=f"{x.name}: {text}"[:300], state="Open") if tell else by_rule.notice(b, "Customer portal, seen", f"{x.name}: {text}", *where)


def act(b: Books, x, user: User | None, v: dict, files) -> dict:
    do, s, key = str(v.get("do") or ""), sets(b), str(v.get("key") or "")
    if do == "comment":
        d, text = _document(b, x, key), " ".join(str(v.get("text") or "").split("\x00")).strip()[:2000]
        if not text:
            stop("Write your comment first")
        Comment.objects.create(book=b.book, page=lists.PG[d.kind], key=d.key, text=f"{MARK}{x.name}\n{text}")
        _noted(b, x, f"Comment on {d.number}: {text}"[:250], d)
        return {"toast": "Your comment is sent"}
    if do in ("accept", "decline"):
        d = _document(b, x, key)
        if d.kind != "quote" or not s["accept"]:
            stop("This is not possible here")
        if d.status not in ("Sent", "Customer Viewed", "Approved") or state(d, b.today) == "Expired":
            stop(f"The quote {d.number} is {state(d, b.today)}. Please ask for a new one.")
        why = str(v.get("text") or "").strip()[:500]
        store.change(b, d, status="Accepted" if do == "accept" else "Declined", **({"declined": why} if do == "decline" and why else {}))
        _noted(b, x, f"{'Accepted' if do == 'accept' else 'Declined'} the quote {d.number}{': ' + why if why else ''}", d)
        if do == "accept":
            _invoice(b, d, user)
        return {"toast": "Thank you. The quote is accepted." if do == "accept" else "The quote is declined"}
    if do == "upload":
        if not s["upload"]:
            stop("Files cannot be sent here")
        return _take(b, x, files)
    stop("This is not possible here")


def _invoice(b: Books, d: Document, user: User | None):
    """Settings, Quotes: the accepted quote makes its invoice. It is made with the rights of the person who gave the link."""
    from .actions import invoice_of_quote
    try:
        if user is None:
            raise BusinessRuleError("The person who made the link has no login any more")
        a = Access(user, b.book)
        a.need("invoices", "c")
        invoice_of_quote(b, a, d)
    except (BusinessRuleError, _ask()) as e:
        by_rule.notice(b, "Invoice of an accepted quote", f"{d.number} was accepted, but its invoice was not made: {getattr(e, 'message', '') or 'something has to be decided first'}"[:300], "quotes", d.key)


def _ask():
    from .forms import Ask
    return Ask


def _take(b: Books, x, files) -> dict:
    from .views import keep_paper, sha
    if not files:
        stop("Choose a file")
    by = f"Portal, {x.name}"[:60]
    if len(files) > MOST_FILES or Paper.objects.filter(book=b.book, by=by, created_at__date=dt.date.today()).count() + len(files) > MOST_A_DAY:
        stop(f"At most {MOST_FILES} files at once and {MOST_A_DAY} in one day")
    n = 0
    for f in files:
        if Paper.objects.filter(book=b.book, sha256=sha(f), by=by).exists():
            continue  # sent already; what else is in the inbox is not told to somebody outside
        p = keep_paper(b, f)
        p.by = by
        p.save()
        n += 1
        _noted(b, x, f"Sent the file {p.name}"[:250])
    return {"toast": "Thank you, we have your file" + ("s" if n > 1 else "") if n else "We have this file already"}


# ------------------------------------------------ our client, logged in

def asked_of(b: Books):
    return Sent.objects.filter(book=b.book, kind="Question to the client").order_by("-id")


def for_client(b: Books, a: Access) -> dict | None:
    """The card "From your accountant" on the home page; the firm sees in the same card what was asked and answered."""
    own = a.role in ("Client", "Client's staff, sales only")
    if not own and not a.part("Banking"):
        return None
    rows, want = [], []
    lines = {f"{b.account_of[x.account_id].key}/{x.key}": x for x in BankLine.objects.filter(book=b.book, data__has_key="asked")}
    booked = {m.line_id: f"{lists.PG[m.document.kind]}/{m.document.key}" for m in BankMatch.objects.filter(line__in=[x.pk for x in lines.values()]).select_related("document") if m.document_id and m.document.kind in lists.PG}
    last = dict(BankLine.objects.filter(book=b.book).values_list("account").annotate(d=Max("date")))
    for s in asked_of(b)[:200]:
        acc, _, rest = s.key.partition("/")
        if s.key in lines:
            x = lines[s.key]
            rows.append({"id": s.pk, "what": f"{date(x.date)}, {fm(abs(x.amount))} {'received' if x.amount > 0 else 'paid'}", "line": x.text, "ask": s.body, "said": x.data.get("answer") or "", "on": x.data.get("answered") or "", "go": "" if own else booked.get(x.pk) or f"banking/{acc}"})
        elif len(rest) == 7 and acc in b.accounts:
            month = day(f"{rest}-01")
            if (last.get(b.accounts[acc].pk) or dt.date.min) < month:
                want.append(f"Bank statement of {month:%B %Y}, {b.accounts[acc].name}")
    shared = [{"name": r["name"], "said": r.get("said") or "", "go": r["go"]} for r in b.setting("shared") or []] if a.part("Reports") else []
    if not own and not rows:
        return None
    rows.sort(key=lambda r: bool(r["said"]))
    return {"own": own, "rows": rows[:30], "open": sum(not r["said"] for r in rows), "want": want if own else [], "reports": shared if own else [], "send": own and a.part("Documents", "c")}


def answer(b: Books, a: Access, id_, text: str) -> dict:
    """The answer of the client goes to the bank line of the question; a person of the firm books it."""
    if a.role not in ("Client", "Client's staff, sales only"):
        stop("The client answers this question")
    s = asked_of(b).filter(pk=int(id_) if str(id_).isdigit() else 0).first()
    acc, _, key = (s.key if s else "").partition("/")
    x = BankLine.objects.filter(book=b.book, account=b.accounts.get(acc), key=key).first() if acc in b.accounts else None
    text = str(text or "").strip()[:1000]
    if x is None:
        stop("This question is not there any more")
    if not text:
        stop("Write the answer first")
    x.data = {**x.data, "answer": text, "answered": f"{store.who()}, {date(b.today)}"}
    x.save()
    s.state = "Answered"
    s.save()
    store.log(b, "portal", f"Answer on the bank line of {date(x.date)}, {fm(abs(x.amount))}: {text}"[:500], "banking", s.key)
    doc = next((m.document for m in BankMatch.objects.filter(line=x).select_related("document") if m.document_id and m.document.kind in lists.PG), None)
    if doc is not None:  # the line stands in Suspense: the answer is seen where it is booked
        store.change(b, doc, answer=text)
    Sent.objects.create(book=b.book, kind="Answer of the client", page=lists.PG[doc.kind] if doc else "banking", key=doc.key if doc else acc, subject=f"Answer on {date(x.date)}, {fm(abs(x.amount))}: {text}"[:300], state="Open")
    return {"toast": "Thank you. Your answer is sent."}


def share(b: Books, name: str, said: str, go: str, on: bool):
    """A report on the home page of the client (report, Share)."""
    rows = [r for r in b.setting("shared") or [] if r["go"] != go]
    b.book.settings = {**b.book.settings, "shared": [{"name": name, "said": said, "go": go}, *rows][:20] if on else rows}
    b.book.save(update_fields=["settings"])


__all__ = ["act", "answer", "enter", "for_client", "looked", "make_link", "one", "page", "share"]
