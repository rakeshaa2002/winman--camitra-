"""
What the software does by rule (brief, J6 to J8): the ready rules, the workflow rules and the reminders.

Nothing leaves the software from here. A rule that "sends" makes a mail ready: it stands under Settings, Mails, and a person sends it
from his own mail program (safety rule Q1). A rule that "tells" somebody writes a notice; it stands behind the bell until it is done.

  event(b, a, page, key, what)   after a record was created, edited or deleted
  asks_approval(b, a, page, d)   before saving: whether a workflow rule wants an approval
  daily(b)                       once a day: statements that are missing, overdue invoices, payments to small vendors, stock, cheques ...
"""
from __future__ import annotations

import datetime as dt
import re

from django.db.models import Max

from . import prefs, store
from .assets import month_end
from .books import Books, balance, day, live
from .lists import NUMBER, PG, TY
from .models import BankLine, Document, ImportBatch, Paper, PeriodLock, Sent, Simple
from .spec import page as page_spec, spec
from .sums import D, ZERO, calc
from .text import date, num, rs

MODULES = {"Invoice": "invoices", "Quote": "quotes", "Sales Order": "salesorders", "Credit Note": "creditnotes", "Payment Received": "receipts", "Customer": "customers", "Vendor": "vendors", "Bill": "bills", "Expense": "expenses",
           "Purchase Order": "purchaseorders", "Payment Made": "payments", "Journal": "journals"}
DATES = {"Invoice": ("Invoice Date", "Due Date"), "Bill": ("Bill Date", "Due Date"), "Quote": ("Quote Date", "Expiry Date"), "Payment Received": ("Payment Date",), "Expense": ("Date",), "Journal": ("Date",)}


# ------------------------------------------------ mails that are ready, and notices

def ready(b: Books, kind: str, to: str, subject: str, body: str, page="", key="", once=True) -> Sent | None:
    """A mail that is ready. The same kind for the same record is made only once."""
    if once and Sent.objects.filter(book=b.book, kind=kind, page=page, key=key).exists():
        return None
    return Sent.objects.create(book=b.book, kind=kind[:60], page=page, key=key, to=(to or "")[:300], subject=subject[:300], body=body, state="Ready")


def notice(b: Books, kind: str, text: str, page="", key="", body="", to="") -> Sent | None:
    """Something a person of the firm should know or do. It stands behind the bell until somebody says that it is done."""
    if Sent.objects.filter(book=b.book, kind=kind, page=page, key=key).exists():
        return None
    return Sent.objects.create(book=b.book, kind=kind[:60], page=page, key=key, to=(to or "")[:300], subject=text[:300], body=body, state="Open")


def put_in(b: Books, text: str, doc: Document | None = None, party=None, **own) -> str:
    """The placeholders of the mails."""
    from .text import cur
    p = party or (b.party_of.get(doc.party_id) if doc is not None else None)
    late = (b.today - doc.due).days if doc is not None and doc.due else 0
    got = {"CustomerName": (p.data.get("contact") or p.name) if p else "", "CompanyName": b.book.org.get("name") or "", "UserName": "", "InvoiceURL": "",
           **({"InvoiceNumber": doc.number, "InvoiceDate": date(doc.date), "DueDate": date(doc.due) if doc.due else "", "OverdueDays": str(max(late, 0)), "Total": cur(doc.total, doc.currency), "Balance": cur(balance(doc), doc.currency)} if doc is not None else {}), **own}
    return re.sub(r"%(\w+)%", lambda m: str(got.get(m[1], m[0])), text)


def template(b: Books, name: str, subject: str, text: str) -> tuple[str, str]:
    """The text of a mail: the client's own one, or the one given here."""
    own = (b.setting("mails") or {}).get(name) or {}
    return own.get("subject") or subject, own.get("body") or text


SIGNED = "\n\nRegards,\n%CompanyName%"
LATE = ("Reminder: payment of %InvoiceNumber% is due", "Dear %CustomerName%,\n\nOur invoice %InvoiceNumber% of %InvoiceDate% was due on %DueDate%. The open amount is %Balance%. If you have paid already, please ignore this mail." + SIGNED)
EARLY = ("Payment of %InvoiceNumber% is due on %DueDate%", "Dear %CustomerName%,\n\nThis is a friendly reminder that our invoice %InvoiceNumber% of %InvoiceDate% is due on %DueDate%. The open amount is %Balance%." + SIGNED)
THANKS = ("Thank you for your payment %InvoiceNumber%", "Dear %CustomerName%,\n\nWe have received your payment of %Total% on %InvoiceDate%. Thank you." + SIGNED)


# ------------------------------------------------ workflow rules

def workflows(b: Books) -> list[dict]:
    """A rule is a dict; the demo client has two in words, which are read here."""
    out = []
    for w in b.setting("workflow") or []:
        if isinstance(w, dict):
            out.append(w)
            continue
        name, module, event, when, then = w
        m = re.match(r"(.+?) (is more than|is less than|is not|is empty|is|contains|starts with|was changed)\s*(.*)$", when)
        act, _, to = then.partition(": ")
        out.append({"name": name, "module": module, "type": "Event Based", "event": event, "lines": [[m[1], m[2], m[3].replace(",", "")]] if m else [], "do": [[act, to]], "on": True})
    return out


def value_of(b: Books, page: str, x, field: str, d: dict | None = None):
    """What a field of a record holds, for a condition."""
    if d is not None:  # before it is saved
        party = b.parties.get(d.get("party"))
        got = {"Total": calc(d).total * D(d.get("fx") or 1), "Status": d.get("status") or "", "Customer Name": party.name if party else "", "Vendor Name": party.name if party else "",
               "Account": ", ".join(b.accounts[l["acc"]].name for l in d["lines"] if l.get("acc") in b.accounts), "Order Number": d.get("order") or "", "Payment Mode": d.get("mode") or "", "Payment Terms": (d.get("v") or {}).get("Terms") or "", NUMBER.get(page, "#"): d.get("no") or ""}
        return got[field] if field in got else (d.get("v") or {}).get(field) or ""
    if page in ("customers", "vendors"):
        got = {"Display Name": x.name, "GSTIN": x.gstin, "Payment Terms": x.terms, "Email Address": x.data.get("email") or "", "Credit Limit": D(x.data.get("limit"))}
        return got[field] if field in got else (x.data.get("v") or {}).get(field) or ""
    got = {"Total": x.total * x.fx, "Status": x.status, "Customer Name": b.party_of[x.party_id].name if x.party_id else "", "Vendor Name": b.party_of[x.party_id].name if x.party_id else "", "Order Number": x.data.get("order") or "",
           "Payment Mode": x.data.get("mode") or "", "Payment Terms": (x.data.get("v") or {}).get("Terms") or "", NUMBER.get(page, "#"): x.number, "Due Date": x.due}
    if field == "Account":
        return ", ".join(b.account_of[l.account_id].name for l in x.lines.exclude(account=None))
    if field in got:
        return got[field]
    return x.date if field.endswith("Date") or field == "Date" else (x.data.get("v") or {}).get(field) or ""


def holds(have, cond: str, want: str, old=None) -> bool:
    if cond == "was changed":
        return old is not None and str(old) != str(have)
    if cond in ("is more than", "is less than"):
        if isinstance(have, dt.date):
            on = day(want) if re.fullmatch(r"\d{4}-\d\d-\d\d", want or "") else None
            return bool(on) and (have > on if cond == "is more than" else have < on)
        return D(have) > D(want) if cond == "is more than" else D(have) < D(want)
    h, w = (num(have) if isinstance(have, type(ZERO)) else str(have or "")).strip().lower(), str(want or "").strip().lower()
    return {"is": h == w, "is not": h != w, "contains": bool(w) and w in h, "starts with": bool(w) and h.startswith(w), "is empty": not h}.get(cond, False)


def _meets(b, w: dict, page: str, x, d=None, before: dict | None = None) -> bool:
    lines = [l for l in w.get("lines") or [] if l and l[0]]
    return all(holds(value_of(b, page, x, l[0], d), l[1], l[2] if len(l) > 2 else "", (before or {}).get(l[0])) for l in lines)


def asks_approval(b: Books, a, page: str, d: dict, new: bool) -> bool:
    if a.stands_above_limit:
        return False
    return any(w.get("on", True) and MODULES.get(w["module"]) == page and w.get("type") != "Date Based" and ("Created" if new else "Edited") in (w.get("event") or "") and any(x[0] == "Ask for approval" for x in w["do"]) and _meets(b, w, page, None, d)
               for w in workflows(b))


def event(b: Books, page: str, x, what: str, before: dict | None = None):
    """A record was Created, Edited or Deleted: the workflow rules for it, and who wants a mail about it."""
    name = getattr(x, "number", "") or getattr(x, "name", "") or ""
    for w in workflows(b):
        if w.get("on", True) and w.get("type") != "Date Based" and MODULES.get(w["module"]) == page and what in (w.get("event") or "") and _meets(b, w, page, x, None, before):
            _do(b, w, page, x, f"{w['module']} {name} was {what.lower()}")
    for to in re.split(r"[,; ]+", str(b.setting(f"tell:{page}") or "")):
        if "@" in to and what != "Deleted":
            one = page_spec(page)["one"]
            ready(b, "Message", to, f"{one} {name} was {what.lower()}", f"{one} {name} of {b.book.org.get('name')} was {what.lower()} by {store.who()}.", page, x.key, once=False)


def _do(b: Books, w: dict, page: str, x, text: str):
    doc = x if isinstance(x, Document) else None
    party = None if doc is not None else x if page in ("customers", "vendors") else None
    for act, to in [(r[0], r[1] if len(r) > 1 else "") for r in w["do"] if r and r[0]]:
        if act in ("Email alert", "WhatsApp message"):
            ready(b, "WhatsApp" if act.startswith("Whats") else "Workflow", to, f"{w['name']}: {text}", put_in(b, w.get("text") or f"{text}.", doc, party), page, x.key, once=False)
        elif act == "Make a task":
            Sent.objects.create(book=b.book, kind="Task", page=page, key=x.key, to=to[:300], subject=f"{w['name']}: {text}"[:300], state="Open")
        elif act == "Field update" and "=" in to:
            field, value = (y.strip() for y in to.split("=", 1))
            if field in [c["name"] for c in (b.setting("custom") or {}).get(page, [])] + ["Reference#", "Salesperson"]:  # a figure is never changed by a rule
                x.data["v"] = {**(x.data.get("v") or {}), field: value}
                x.save(update_fields=["data"])
    store.log(b, "rule", f"Rule \"{w['name']}\": {text}", page, x.key, getattr(x, "number", "") or "")


# ------------------------------------------------ once a day

def daily(b: Books) -> int:
    """Everything that falls due by itself. May run as often as one likes: each thing is made once. Answers how many were made."""
    had = Sent.objects.filter(book=b.book).count()
    for f in (_statements, _overdue, _reminders, _small_vendors, _stock, _month, _currency, _dated):
        f(b)
    return Sent.objects.filter(book=b.book).count() - had


def _client_mail(b: Books) -> str:
    return b.book.org.get("email") or b.book.client.email or ""


def _statements(b: Books):
    is_on, n = prefs.rule(b, "Bank statement is missing")
    if not is_on or b.today.day < int(D(n) or 1):
        return
    last = b.today.replace(day=1) - dt.timedelta(1)
    if last < b.book.start:
        return
    have = dict(BankLine.objects.filter(book=b.book).values_list("account").annotate(d=Max("date")))
    for x in b.accounts.values():
        if x.type == "Bank" and x.active and (have.get(x.pk) or dt.date.min) < last.replace(day=1) and not ImportBatch.objects.filter(book=b.book, account=x, state="done", created_at__date__gt=last).exists():
            s, t = template(b, "Ask for a document", f"Bank statement of {last:%B %Y}, {x.name}", f"Dear client,\n\nPlease send us the statement of {x.name} for {last:%B %Y}, as an Excel, CSV or PDF file. You can also upload it in the portal." + SIGNED)
            ready(b, "Question to the client", _client_mail(b), put_in(b, s), put_in(b, t), "banking", f"{x.key}/{last:%Y-%m}")


def _open_invoices(b: Books) -> list[Document]:
    return [d for d in Document.objects.filter(book=b.book, kind__in=("invoice", "opinv"), due__isnull=False).exclude(data__has_key="norem") if live(d) and balance(d) > 0]


def _remind(b: Books, d: Document, days: int, name: str, text: tuple, to="", cc=""):
    """One mail for one invoice and one number of days, whoever asked for it: a ready rule or a reminder."""
    key = f"Reminder, {abs(days)} days {'after' if days > 0 else 'before'}"
    p = b.party_of[d.party_id]
    if to != "me" and p.data.get("norem"):
        return
    s, t = template(b, name, *text)
    ready(b, key, ", ".join(x for x in ((p.data.get("email") or "") if to != "me" else _client_mail(b), cc) if x), put_in(b, s, d), put_in(b, t, d), PG.get(d.kind, "invoices") if d.kind == "invoice" else "customers", d.key)


def _overdue(b: Books):
    is_on, n = prefs.rule(b, "Invoice is overdue")
    if not is_on:
        return
    steps = sorted({int(D(n) or 7), 15, 30})
    for d in _open_invoices(b):
        late = (b.today - d.due).days
        now = [s for s in steps if s <= late]
        if now and late <= steps[-1] + 30:  # very old ones are for a person, not for a mail
            _remind(b, d, now[-1], "Reminder", LATE)


def reminders_of(b: Books) -> list[dict]:
    """The ready reminders and the own ones: {name, kind, on, days, when, to, cc, subject, text}."""
    own, out = b.setting("reminders") or {}, []
    for name, kind, text in spec("reminders"):
        m = re.match(r"(\d+) days? (before|after)", text)
        r = {"name": name, "kind": kind, "says": text, "on": kind != "Manual", "days": int(m[1]) if m else 0, "when": f"day(s) {m[2] if m else 'after'} the {'expected payment' if 'expected' in kind else 'due'} date", "to": "Customer" if "to the customer" in text else "Me",
             "cc": "", "subject": "", "text": "", "ready": True}
        out.append({**r, **(own.get(name) or {})})
    return out + [{"kind": "Automatic", "on": True, **r, "name": k} for k, r in own.items() if k not in [x["name"] for x in out]]


def _reminders(b: Books):
    every = [r for r in reminders_of(b) if r["on"] and r["kind"] != "Manual"]
    for r in every:
        sign, due_date = (-1 if "before" in r["when"] else 1), "expected" not in r["when"]
        if r["name"] == "Bills to pay":
            for d in Document.objects.filter(book=b.book, kind__in=("bill", "opbill"), due=b.today + dt.timedelta(int(r["days"]))):
                if live(d) and balance(d) > 0:
                    notice(b, "Bill to pay", f"{b.party_of[d.party_id].name}: {d.number}, {rs(balance(d))}, due on {date(d.due)}", PG.get(d.kind, "bills") if d.kind == "bill" else "vendors", d.key)
            continue
        for d in _open_invoices(b):
            on = d.due if due_date else day(d.data.get("exppay")) if d.data.get("exppay") else None
            if on is None or (b.today - on).days != sign * int(r["days"]):
                continue
            if r["to"] == "Me":
                notice(b, r["name"], f"{b.party_of[d.party_id].name}: {d.number}, {rs(balance(d))}, {'due' if due_date else 'payment expected'} on {date(on)}", "invoices" if d.kind == "invoice" else "customers", d.key)
            else:
                text = (r.get("subject") or (EARLY if sign < 0 else LATE)[0], r.get("text") or (EARLY if sign < 0 else LATE)[1])
                _remind(b, d, sign * int(r["days"]), "", text, cc=r.get("cc") or (_client_mail(b) if r["to"] == "Customer and me" or "Cc to me" in r.get("says", "") else ""))


def _small_vendors(b: Books):
    is_on, n = prefs.rule(b, "Micro or small vendor is not paid")
    if not is_on:
        return
    small = {p.pk: int((p.data.get("msme") or {}).get("days") or spec("limits")["msme_days"]) for p in b.parties.values() if (p.data.get("msme") or {}).get("type") in ("Micro", "Small")}
    for d in Document.objects.filter(book=b.book, kind__in=("bill", "opbill"), party__in=small):
        last = d.date + dt.timedelta(small[d.party_id])
        if live(d) and balance(d) > 0 and 0 <= (last - b.today).days <= int(D(n) or 0):
            text = f"{b.party_of[d.party_id].name} is a micro or small enterprise: {d.number}, {rs(balance(d))}, has to be paid by {date(last)}"
            if notice(b, "Micro or small vendor", text, "bills" if d.kind == "bill" else "vendors", d.key):
                ready(b, "Payment to a small vendor", _client_mail(b), f"Please pay {b.party_of[d.party_id].name} by {date(last)}", put_in(b, f"Dear client,\n\n{text}. After that day the expense is allowed only in the year of payment, and interest runs." + SIGNED), "bills" if d.kind == "bill" else "vendors", d.key)


def _stock(b: Books):
    from . import stock
    wants = prefs.on(b, "Stock is low") or prefs.pref(b, "low_mail")
    if not wants:
        return
    have = stock.on_hand(b)
    low = [i for i in b.items.values() if i.track and i.active and i.reorder is not None and have.get(i.pk, (ZERO,))[0] < i.reorder]
    if low:
        vendor = {v.pk: v.name for v in b.parties.values()}
        text = "\n".join(f"{i.name}: {num(have.get(i.pk, (ZERO,))[0])} {i.unit}, reorder point {num(i.reorder)}" + (f", from {vendor[i.vendor_id]}" if i.vendor_id in vendor else "") for i in low)
        ready(b, "Stock is low", str(prefs.pref(b, "low_mail_to") or "") or _client_mail(b), f"{len(low)} {'item is' if len(low) == 1 else 'items are'} below the reorder point", put_in(b, f"Dear client,\n\n{text}" + SIGNED), "items", f"{b.today:%Y-%m-%d}"[:7])


def month_open(b: Books, m: dt.date) -> list[str]:
    """What is still open in a month, for the checklist of the junior."""
    z = month_end(m)
    docs = list(Document.objects.filter(book=b.book, date__gte=m, date__lte=z, status__in=("Draft", "Pending Approval")).values_list("status", flat=True))
    lines = BankLine.objects.filter(book=b.book, state="un", date__gte=m, date__lte=z).count()
    papers = Paper.objects.filter(book=b.book, status="Processed", created_at__date__gte=m, created_at__date__lte=z).count()
    got = [(lines, "bank lines not booked"), (docs.count("Draft"), "drafts"), (docs.count("Pending Approval"), "entries to approve"), (papers, "documents to check")]
    return [f"{n} {t}" for n, t in got if n]


def _month(b: Books):
    if not prefs.on(b, "Month is closed by the junior"):
        return
    m = (b.today.replace(day=1) - dt.timedelta(1)).replace(day=1)
    used = Document.objects.filter(book=b.book, date__gte=m, date__lte=month_end(m)).exists()
    if used and not PeriodLock.objects.filter(book=b.book, date__gte=month_end(m)).exists() and not month_open(b, m):
        notice(b, "Month to review", f"{m:%B %Y} is complete: please review it, then lock it", "locking", f"{m:%Y-%m}", to="Senior")


def _currency(b: Books):
    if not prefs.pref(b, "fx_monthend"):
        return
    m = (b.today.replace(day=1) - dt.timedelta(1)).replace(day=1)
    abroad = [d for d in Document.objects.filter(book=b.book, kind__in=("invoice", "bill", "opinv", "opbill"), date__lte=month_end(m)).exclude(currency="INR") if live(d) and balance(d) > 0]
    if abroad and not Document.objects.filter(book=b.book, data__has_key="fxadj", date__gte=month_end(m)).exclude(status="Void").exists():
        notice(b, "Currency adjustment", f"{len(abroad)} open {'bill' if len(abroad) == 1 else 'bills'} in a foreign currency were not valued on {date(month_end(m))}", "fx", f"{m:%Y-%m}")


def _dated(b: Books):
    """Workflow rules that go by a date."""
    for w in workflows(b):
        if w.get("type") != "Date Based" or not w.get("on", True):
            continue
        page = MODULES.get(w["module"])
        if page not in TY:
            continue
        n = int(D(w.get("days"))) * (-1 if w.get("side") == "before" else 1)
        on = b.today - dt.timedelta(n)
        q = Document.objects.filter(book=b.book, kind=TY[page]).exclude(status__in=("Draft", "Void"))
        q = q.filter(due=on) if w.get("field") == "Due Date" else q.filter(data__exp=str(on)) if w.get("field") == "Expiry Date" else q.filter(date=on)
        for x in q:
            if not Sent.objects.filter(book=b.book, page=page, key=x.key, subject__startswith=f"{w['name']}:").exists() and _meets(b, w, page, x):
                _do(b, w, page, x, f"{w['module']} {x.number}, {w.get('field')} {date(on)}")


def bounced(b: Books, x: Document):
    """Ready rule 9. Thirty days for the notice run from the day the bank told us (section 138, Negotiable Instruments Act)."""
    if prefs.on(b, "Cheque bounced"):
        until = b.today + dt.timedelta(spec("due_days").get("bounce_notice", 30))
        notice(b, "Cheque bounced", f"The cheque of {b.party_of[x.party_id].name}, {rs(x.total)}, bounced. The notice has to go out by {date(until)}", "receipts" if x.kind == "receipt" else "payments", x.key)


__all__ = ["asks_approval", "bounced", "daily", "event", "month_open", "notice", "put_in", "ready", "reminders_of", "template", "workflows"]
