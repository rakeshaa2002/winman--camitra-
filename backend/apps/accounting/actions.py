"""
What stands behind the buttons, "More" and the bulk actions (brief, C4, C13, Part D). An action answers with what the browser does next:

  go     open an address            win    a small window with fields; sending its values performs the action
  toast  done, show this line       say    a message that has to be read
  ask    a question first (`sure`)  download / print / mailto / tab
"""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import quote

from django.core import signing
from django.db.models import ProtectedError, Q

from apps.core.exceptions import BusinessRuleError

from . import forms, godowns, groups, links, lists, projects, recurring, save as saving, store
from .access import Access
from .assets import depreciated, month_end
from .books import Books, balance, day, live, state
from .forms import Ask, NO_TABLE_TABS, on_bank, record, stop
from .lists import PG, TY, tds_text
from . import portal, prefs, rules as by_rule
from .models import Account, Allocation, Asset, AssetRun, BankLine, Document, Entry, EntryLine, Paper, Party, Sent, Simple
from .posting import NAME
from .records import title_of
from .spec import options, page as page_spec, spec
from .sums import D, ZERO, r2
from .text import cur, date, fm, month, num, rs, words

LINKTIME = 30  # days a shared link works
OPEN_KINDS = {"invoice": ("invoice", "opinv"), "bill": ("bill", "opbill")}


def field(key, label, k="text", v="", **x) -> dict:
    return {"key": key, "l": label, "k": k, "v": "" if v is None else (num(v) if k in ("num", "money") and v != "" else v), **x}


def win(do: str, title: str, fields: list[dict], yes="Save", **x) -> dict:
    return {"win": {"do": do, "title": title, "fields": fields, "yes": yes, **x}}


def chosen(b: Books, kind: str, key: str) -> dict:
    """Start value of a list field: the key and its text."""
    return {"v": key or "", "text": forms.said(b, {}, kind, "", key or "")}


def act(b: Books, a: Access, page: str, key: str, do: str, v: dict | None, ok: list[str]) -> dict:
    a.need(page)
    x = record(b, page, key)
    f = ACTIONS.get(do)
    if f is None:
        raise BusinessRuleError(f"{do}: this is not possible here.")
    return f(Do(b, a, page, x, do, v, ok or []))


class Do:
    """One action on one record."""

    def __init__(self, b: Books, a: Access, page: str, x, name: str, v: dict | None, ok: list[str]):
        self.b, self.a, self.page, self.x, self.name, self.v, self.ok = b, a, page, x, name, v, ok

    @property
    def kind(self) -> str:
        return getattr(self.x, "kind", "") if self.page in TY else ""

    def log(self, text: str, why="", exception=False, **x):
        store.log(self.b, x.pop("action", "action"), text, self.page, self.x.key, title_of(self.x), why, exception=exception, **x)

    def free(self, *dates):
        """Not in a locked month and not matched with the bank."""
        if self.page in TY and live(self.x) and self.kind in NAME:
            store.must_be_open(self.b, self.kind, self.x.date)
            if on_bank(self.b, self.x):
                stop("This entry is matched with a line of the bank statement. Unmatch it first in Banking, All Transactions.", code="matched")
        store.must_be_open(self.b, self.kind or "journal", *dates)

    def set(self, text: str, why="", exception=False, **fields) -> dict:
        """Changes a document and says so."""
        store.change(self.b, self.x, **fields)
        self.log(f"{text} {title_of(self.x)}", why, exception)
        return {"toast": f"{text} {title_of(self.x)}"}

    def day(self, key="d") -> dt.date:
        on = day(self.v.get(key)) if self.v.get(key) else None
        if on is None:
            stop("Enter the date", key)
        return on

    def must(self, key: str, label: str) -> str:
        t = str(self.v.get(key) or "").strip()
        if not t:
            stop(f"Enter: {label}", key)
        return t


# ------------------------------------------------ to another page

def _go(to: str):
    return lambda c: {"go": to.format(key=c.x.key, page=c.page, party=c.b.party_of[c.x.party_id].key if c.page in TY and c.x.party_id else c.x.key)}


def _edit(c: Do):
    c.a.need(c.page, "e")
    forms.check_open(c.b, c.page, c.x)
    if c.page == "expenses" and c.x.status == "Invoiced":
        stop("This expense stands on an invoice. Change the invoice first.")
    return {"go": f"{c.page}/{c.x.key}?edit=1"}


def _record_payment(c: Do):
    c.a.need("receipts" if c.kind in ("invoice", "retainer") else "payments", "c")
    if not live(c.x):
        stop("A payment is possible only after approval")
    if c.kind == "retainer":
        return {"go": f"receipts/new?retainer={c.x.key}"}
    return {"go": f"{'receipts' if c.kind == 'invoice' else 'payments'}/new?inv={c.x.key}"}


def _make_recurring(c: Do):
    to = {"bill": "recbills", "expense": "recexpenses", "journal": ""}.get(c.kind, "recinvoices")
    if to:
        return {"go": f"{to}/new?from={c.x.key}"}
    if c.v is None:
        return win(c.name, "Make Recurring", [field("f", "Repeat Every", "list", c.x.data.get("freq") or "Month", a="repeat", text=c.x.data.get("freq") or "Month", must=True), field("n", "Custom: every", "num", "", help="Only for Custom"), field("u", "Custom: unit", "seg", "Days", opts=list(recurring.UNITS)),
                                              field("d", "Next journal on", "date", str(recurring.step(c.x.date, "Month")), must=True), field("e", "Ends On", "date", "")])
    f, on = c.must("f", "Repeat Every"), c.day()
    if on <= c.x.date:
        stop("The next journal is after this one", "d")
    return c.set("Recurring:", freq=recurring.custom(c.v.get("n"), c.v.get("u") or "Days") if f == "Custom" else f, nextd=str(on), dom=on.day, exp=c.v.get("e") or None)


def _project_invoice(c: Do):
    if c.v is None:
        sort = options("sortData")
        return win(c.name, "Project Invoice information", [field("d", "Bill up to", "date", str(c.b.today), must=True), field("s", "How to sort data on invoice", "list", sort[0], a="sortData", text=sort[0]), field("e", "Include expenses and bills marked Billable", "tick", True)], "Add")
    return {"go": f"invoices/new?project={c.x.key}&to={c.v.get('d')}&exp={1 if c.v.get('e') else 0}&sort={quote(c.v.get('s') or '')}"}


def _create_invoice(c: Do):
    return _project_invoice(c) if c.page == "projects" else {"go": f"invoices/new?from={c.x.key}"}


def _expense_invoice(c: Do):
    if c.kind != "expense":
        return {"go": f"invoices/new?from={c.x.key}"}
    if not c.x.data.get("cust"):
        stop("This expense has no customer. Edit it and choose the customer who pays for it.")
    return {"go": f"invoices/new?party={c.x.data['cust']}&bill={c.x.key}"}


NEW = {"customers": ["invoices", "receipts", "quotes", "salesorders", "challans", "creditnotes", "retainers"], "vendors": ["bills", "payments", "expenses", "purchaseorders", "vendorcredits"], "projects": ["quotes", "invoices", "expenses"]}


def _new_transaction(c: Do):
    out = []
    for p in NEW[c.page]:
        if c.a.on(p) and c.a.can(p, "c"):
            to = f"{p}/new?party={c.x.key}" if c.page != "projects" else f"{p}/new?party={c.x.data.get('cust') or ''}&project={c.x.key}"
            out.append([page_spec(p)["one"], to])
    return {"menu": out}


# ------------------------------------------------ states

def _approve(c: Do):
    c.a.need(c.page, "a")
    if c.x.status != "Pending Approval":
        stop("This entry does not wait for approval")
    if c.x.created_by_id == c.a.user.pk:
        stop("Nobody approves his own entry. Another person with the right to approve has to do it.")
    store.must_be_open(c.b, c.kind, c.x.date)
    d, mine = c.b.as_dict(c.x), c.a.user.get_full_name() or c.a.user.username
    needs = {"Manager": 2, "Partner": 3}.get(c.x.data.get("approver") or "", 1)
    if c.a.rank < needs:
        stop(f"The rule for this entry asks for the approval of a {c.x.data['approver']}")
    if c.a.rank < 2 and c.kind in ("invoice", "bill", "creditnote", "vendorcredit") and c.x.total * c.x.fx > D(c.b.setting("approval_limit", 100000)):
        stop(f"Above {rs(c.b.setting('approval_limit', 100000))} a Manager or the Partner approves")
    if c.a.approval(c.page) == "Multi-Level Approval" and c.a.rank < 2:
        if c.x.data.get("level1"):
            stop("The senior has approved it already. Now it waits for the Manager.")
        return c.set("Approved by the senior, now it waits for the Manager:", level1=mine)
    status = ("Unbilled" if d.get("cust") else "Non-Billable") if c.kind == "expense" else forms.OPEN_STATE.get(c.page, "Open")
    if saving.later(c.b, d):
        status = "Post-dated"
    _with_pair(c, lambda y: store.change(c.b, y, status=status, approved=mine))
    out = c.set("Approved", status=status, approved=mine, rejected=None, level1=None)
    _tell_back(c, "approved", f"{title_of(c.x)} was approved by {mine}.")
    return out


def _tell_back(c: Do, what: str, text: str):
    """To the person who entered it, when that is wanted (Settings, Approvals)."""
    u = c.x.created_by
    if u is not None and u.email and (c.b.setting("approval") or {}).get("mail2", True):
        by_rule.ready(c.b, f"Entry {what}", u.email, f"{title_of(c.x)} was {what}", text, c.page, c.x.key, once=False)


def _with_pair(c: Do, f):
    """A currency adjustment and its entry of the next day stand or fall together."""
    y = c.b.document(c.x.data.get("pair"))
    if y is not None and y.status != "Void":
        store.must_be_open(c.b, y.kind, y.date)
        f(y)


def _reject(c: Do):
    c.a.need(c.page, "a")
    if c.x.data.get("pair"):
        stop("A currency adjustment cannot be sent back for changes. Void it, then it can be made again.")
    if c.v is None:
        return win(c.name, "Reject", [field("r", "Reason", must=True)], "Reject")
    why = c.must("r", "Reason")
    c.set("Sent back", why, status="Draft", rejected=why, level1=None)
    _tell_back(c, "sent back", f"{title_of(c.x)} was sent back. Reason: {why}")
    return {"toast": f"Sent back {title_of(c.x)}"}


def _open(c: Do):
    """A draft goes into the books: with all checks of its form."""
    s = forms.start(c.b, c.a, c.page, {"key": c.x.key})
    button = next((n for n in page_spec(c.page)["save"] if n not in ("Cancel", "Save as Draft", "Make Recurring") and "Print" not in n), "Save")
    out = saving.save(c.b, c.a, s, button.replace(" and Send", ""), c.ok, (c.v or {}).get("why") or "")
    doc = c.b.document(c.x.key)
    return {"toast": f"{'Submitted for approval:' if doc.status == 'Pending Approval' else 'Posted'} {title_of(doc)}" if out else ""}


def _void(c: Do):
    c.a.need_more("Void")
    if c.x.status == "Void":
        stop("It is void already")
    if c.v is None:
        c.free()
        return win(c.name, f"Void {title_of(c.x)}", [field("r", "Reason", must=True, help="The number stays used. The entry is turned back.")], "Void")
    c.free()
    why = c.must("r", "Reason")
    for g in Allocation.objects.filter(Q(target=c.x) | Q(source=c.x)).exclude(via=c.x).select_related("via"):
        if live(g.via) and not g.via.data.get("bounced"):
            stop("First delete the payments of this document" if g.target_id == c.x.pk else "First take off what was applied from this document")
    if c.kind == "retainer" and c.x.data.get("rc"):
        stop("First void the payment of this retainer invoice")
    c.b.today and store.must_be_open(c.b, c.kind, c.x.date)
    old = saving.snapshot(c.b, c.x)
    was = live(c.x)
    links.undone(c.b, c.x)
    store.change(c.b, c.x, status="Void", void_reason=why)
    _with_pair(c, lambda y: store.change(c.b, y, status="Void", void_reason=why))
    store.log(c.b, "void", f"Void: {title_of(c.x)}", c.page, c.x.key, title_of(c.x), why, old=old, new=saving.snapshot(c.b, c.x), exception=was and c.kind in NAME)
    return {"toast": f"Void: {title_of(c.x)}"}


def _delete(c: Do):
    if c.page in TY and c.x.data.get("pair"):
        stop("Use Void for a currency adjustment")
    c.a.need(c.page, "d" if c.page not in TY or c.x.status not in ("Draft", "Pending Approval") or not _own(c) else "c")
    if c.page in TY:
        if c.kind in NAME and (live(c.x) or Entry.objects.filter(document=c.x).exists()) or c.x.status == "Void":
            return {"say": {"title": "Cannot be deleted", "text": "A posted entry is never deleted. Use Void, or make a credit note or a reverse journal. Then the audit trail stays complete."}}
        if c.x.data.get("rc") or c.x.gives.exists() and c.kind not in ("receipt", "payment", "creditnote", "vendorcredit"):
            return {"say": {"title": "Cannot be deleted", "text": "It is paid already."}}
    elif _used(c):
        return {"say": {"title": "Cannot be deleted", "text": "It is used in entries. Mark it as inactive."}}
    if c.page in TY and c.x.data.get("approved") and not c.a.may("Edit and delete approved entries"):
        stop("This entry is approved. Your role has no right to delete approved entries.")
    if "Delete" not in c.ok:
        return {"ask": {"ask": "sure", "title": "Delete", "text": f"Delete {title_of(c.x)}?", "yes": "Delete", "code": "Delete"}}
    name = title_of(c.x)
    by_rule.event(c.b, c.page, c.x, "Deleted")
    c.log(f"Deleted {name}", action="delete", old=saving.snapshot(c.b, c.x) if c.page in TY else {"name": name})
    if c.page in TY:
        links.undone(c.b, c.x)
        AssetRun.objects.filter(document=c.x).delete()
        Paper.objects.filter(document=c.x).update(document=None, status="Processed")
        store.remove(c.b, c.x)
    else:
        try:
            if c.page in ("itemgroups", "composite"):
                groups.remove(c.b, c.x)
            c.x.delete()
        except ProtectedError:
            return {"say": {"title": "Cannot be deleted", "text": "It is used in entries. Mark it as inactive."}}
        store.bump(c.b)
    return {"go": c.page, "toast": f"Deleted {name}"}


def _own(c: Do) -> bool:
    return c.x.created_by_id == c.a.user.pk


def _used(c: Do) -> bool:
    x, page = c.x, c.page
    if page == "coa":
        return x.system or EntryLine.objects.filter(account=x).exists() or x.children.exists() or x.bank_lines.exists() or Document.objects.filter(book=c.b.book).filter(Q(data__via=x.key) | Q(data__to=x.key) | Q(data__acc=x.key)).exists()
    if page in ("customers", "vendors"):
        return x.documents.exists() or EntryLine.objects.filter(party=x).exists()
    if page == "items":
        return x.lines.exists() or bool(x.open_qty)
    if page == "assets":
        return x.runs.exists() or bool(x.data.get("gone")) or x.status not in ("Draft",) and depreciated(x, c.b.today) > 0
    if page == "projects":
        return any(t.data.get("Project") == x.name for t in Simple.objects.filter(book=c.b.book, page="timesheet"))
    if page == "timesheet":
        return x.status in ("Billed", "Invoiced")
    if page == "transfers":
        return x.status == "Transferred" and bool(x.data.get("items"))
    return page in ("itemgroups", "composite") and groups.used(c.b, x)


def _inactive(c: Do):
    c.a.need(c.page, "e")
    off = c.name.endswith("Inactive")
    if hasattr(c.x, "active"):
        if c.page == "coa" and off and c.x.system:
            stop("This account is used by the software itself and stays active.")
        c.x.active = not off
    else:
        c.x.status = "Inactive" if off else "Active"
    if c.page == "assets":
        if c.x.status != "Draft" and not off and c.x.status not in ("Inactive",):
            pass
        c.x.status = "Active"
    c.x.save()
    if c.page in ("itemgroups", "composite"):
        groups.follow(c.b, c.x)
    c.log(f"{'Inactive' if off else 'Active'}: {title_of(c.x)}")
    return {"toast": f"{'Inactive' if off else 'Active'}: {title_of(c.x)}"}


def _mark(status: str, text: str, need: tuple = (), **data):
    def f(c: Do):
        c.a.need(c.page, "e")
        if c.x.status in ("Void",) or need and c.x.status not in need:
            stop(f"Not possible for the state {state(c.x, c.b.today) if c.page in TY else c.x.status}")
        if c.page in TY:
            return c.set(text, status=status, **data)
        c.x.status = status
        c.x.save()
        c.log(f"{text} {title_of(c.x)}")
        return {"toast": f"{text} {title_of(c.x)}"}
    return f


def _accepted(c: Do):
    out = _mark("Accepted", "Accepted:", ("Sent", "Declined", "Approved", "Customer Viewed"))(c)
    made = invoice_of_quote(c.b, c.a, c.x)
    return {**out, "toast": f"{out['toast']}. {made.status if made.status in ('Draft', 'Pending Approval') else 'New'} invoice {made.number}"} if made is not None else out


def invoice_of_quote(b: Books, a: Access, x: Document) -> Document | None:
    """Settings, Quotes: an accepted quote makes its invoice by itself, as a draft or ready to be sent. The portal uses it too."""
    want = prefs.pref(b, "accepted")
    if want == "No" or x.data.get("made"):
        return None
    s = forms.start(b, a, "invoices", {"from": x.key})
    draft = "draft" in want
    got = saving.save(b, a, s, "Save as Draft" if draft else "Save and Send", ["Not enough stock", "Credit limit"], "")
    doc = b.document(got["key"])
    if not draft and live(doc):
        subject, text = by_rule.template(b, "Invoice", "Invoice %InvoiceNumber% from %CompanyName%", "Dear %CustomerName%,\n\nThank you for accepting our quote. Please find our invoice %InvoiceNumber% of %InvoiceDate% for %Total%. It is due on %DueDate%." + by_rule.SIGNED)
        by_rule.ready(b, "Invoice", b.party_of[doc.party_id].data.get("email") or "", by_rule.put_in(b, subject, doc), by_rule.put_in(b, text, doc), "invoices", doc.key)
    return doc


def _stop_resume(c: Do):
    c.a.need(c.page, "e")
    return c.set("Stopped:" if c.name == "Stop" else "Active:", status="Stopped" if c.name == "Stop" else "Active")


def _reminders(c: Do):
    off = c.name.startswith("Stop")
    if c.page in TY:
        return c.set("No more reminders for" if off else "Reminders on for", norem=1 if off else None)
    c.x.data["norem"] = 1 if off else 0
    c.x.save()
    c.log(("No more reminders for " if off else "Reminders on for ") + c.x.name)
    return {"toast": ("No more reminders for " if off else "Reminders on for ") + c.x.name}


# ------------------------------------------------ money

def _write_off(c: Do):
    c.a.need(c.page, "e")
    if c.page == "assets":
        return _asset_gone(c)
    left = balance(c.x)
    if left <= 0:
        stop("Nothing is open on this document")
    if c.v is None:
        c.free()
        return win(c.name, "Write Off", [field("a", "Amount", "show", "", text=rs(left * c.x.fx)), field("d", "Write Off Date", "date", str(c.b.today), must=True), field("r", "Reason", must=True, help="Dr Bad Debt, Cr Accounts Receivable. GST already paid cannot be taken back for a bad debt.")], "Write Off")
    on, why = c.day(), c.must("r", "Reason")
    c.free(on)
    if on < c.x.date:
        stop("The date is before the date of the invoice", "d")
    return c.set("Written off:", why, True, wo={"amt": left, "date": str(on), "reason": why})


def _expected(c: Do):
    if c.v is None:
        return win(c.name, "Expected Payment Date", [field("d", "Date", "date", c.x.data.get("exppay") or str(c.b.today + dt.timedelta(7)), must=True), field("n", "Note", v=c.x.data.get("expnote") or "")])
    return c.set(f"Expected on {date(c.day())}:", exppay=str(c.day()), expnote=c.v.get("n") or None)


def _doubt(c: Do):
    """Doubtful and disputed: the columns of the ageing in Schedule III. No entry is made."""
    has = ["Not marked", "Disputed"] if c.page in ("bills", "vendors") else ["Not marked", "Doubtful", "Disputed", "Disputed and doubtful"]
    c.a.need(c.page, "e")
    if c.v is None:
        return win(c.name, c.name, [field("m", "Mark", "seg", c.x.data.get("mark") or has[0], opts=has), field("n", "Reason", "area", c.x.data.get("markwhy") or "")], "Save",
                   note="For the ageing of receivables and payables in Schedule III. " + ("It counts for all open amounts of this party; a mark on one document goes before it." if c.page in ("customers", "vendors") else "The entry stays as it is."))
    m, why = str(c.v.get("m") or ""), str(c.v.get("n") or "").strip()[:300]
    if m not in has:
        stop("Choose a mark of the list", "m")
    new = {"mark": m if m != has[0] else None, "markwhy": why if m != has[0] else None}
    if c.page in TY:
        return c.set(f"{m}:", why, **new)
    c.x.data = {k: z for k, z in {**c.x.data, **new}.items() if k not in new or z}
    c.x.save()
    c.log(f"{m}: {title_of(c.x)}", why)
    return {"toast": f"{m}: {title_of(c.x)}"}


def _sources(c: Do, kinds) -> list[Document]:
    return [d for d in Document.objects.filter(book=c.b.book, party_id=c.x.party_id, kind__in=kinds).order_by("due", "date", "id") if live(d) and balance(d) > 0]


def _spread(rows: list[Document], left) -> list:
    out = []
    for d in rows:
        take = min(left, balance(d))
        left -= take
        out.append([d, take])
    return out


def _from(c: Do) -> Document:
    """A retainer stands for its receipt."""
    if c.kind == "retainer":
        r = c.b.document(c.x.data.get("rc"))
        if r is None:
            stop("This retainer invoice is not paid yet")
        return r
    return c.x


def _apply(c: Do):
    """Uses what is open on this document for invoices or bills."""
    src = _from(c)
    sale = src.kind in ("creditnote", "receipt")
    c.a.need(c.page, "e")
    if not live(src):
        stop("A credit can be used only after approval")
    if src.data.get("bounced"):
        stop("The cheque of this payment came back")
    left = balance(src)
    if left <= 0:
        stop("Nothing left to apply")
    rows = _sources(c, OPEN_KINDS["invoice" if sale else "bill"])
    if not rows:
        stop("There is no open document of this party")
    if c.v is None:
        return win(c.name, f"Apply from {title_of(c.x)}", [], note=f"Left: {cur(left, src.currency)}", table={"cols": [["Number", 0], ["Date", 0], ["Amount", 1], ["Balance", 1], ["Amount to apply", 1]],
                                                                                                                      "rows": [{"key": d.key, "v": [d.number, date(d.date), fm(d.total), fm(balance(d))], "amt": num(t) if t else ""} for d, t in _spread(rows, left)]})
    return _use(c, [(src, c.b.document(k), D(x)) for k, x in (c.v.get("rows") or {}).items() if D(x)], left)


def _use_credits(c: Do):
    """The other way round: this invoice or bill takes credits and advances of its party."""
    c.a.need(c.page, "e")
    if not live(c.x):
        stop("A credit can be used only after approval")
    kinds = {"Use Credits": ("creditnote",), "Use Retainers and Advances": ("receipt",)}.get(c.name, ("vendorcredit", "payment"))
    left = balance(c.x)
    if left <= 0:
        stop("This document is paid")
    rows = [d for d in _sources(c, kinds) if not d.data.get("bounced")]
    if not rows:
        stop("This party has no open credit or advance")
    if c.v is None:
        return win(c.name, f"Apply to {title_of(c.x)}", [], note=f"Balance: {cur(left, c.x.currency)}", table={"cols": [["Number", 0], ["Type", 0], ["Date", 0], ["Available", 1], ["Amount to apply", 1]],
                                                                                                                    "rows": [{"key": d.key, "v": [d.number, NAME[d.kind], date(d.date), fm(balance(d))], "amt": num(t) if t else ""} for d, t in _spread(rows, left)]})
    return _use(c, [(c.b.document(k), c.x, D(x)) for k, x in (c.v.get("rows") or {}).items() if D(x)], left)


def _use(c: Do, rows: list[tuple[Document, Document, object]], left):
    if not rows:
        stop("Type an amount")
    if sum((x for _, _, x in rows), ZERO) > left:
        stop("More than what is left")
    for src, to, amt in rows:
        if src is None or to is None or src.party_id != c.x.party_id or to.party_id != c.x.party_id:
            stop("This document belongs to another party")
        if amt < 0 or amt > balance(src) or amt > balance(to):
            stop(f"{title_of(src)} to {title_of(to)}: the amount is more than what is open")
        apply_one(c.b, src, to, amt)
    total = sum((x for _, _, x in rows), ZERO)
    c.log(f"{title_of(c.x)} applied: {fm(total)}", action="apply")
    return {"toast": f"Applied {fm(total)}"}


def apply_one(b: Books, src: Document, to: Document, amt, on: dt.date | None = None) -> Document:
    """A credit note settles by itself, both stand in the same ledger. An advance needs an entry."""
    on = max(on or b.today, src.date, to.date)
    if src.kind in ("creditnote", "vendorcredit"):
        return saving.allocate(b, src, {to.key: amt})
    store.must_be_open(b, src.kind, on)
    return store.put(b, {"t": "apply", "no": src.number, "date": on, "party": b.party_of[src.party_id].key, "from": src.key, "to": to.key, "amt": amt, "status": "Published", "lines": []})


def _take_off(c: Do):
    """Takes a payment or a credit off a document again. The money stays as an advance."""
    c.a.need(c.page, "e")
    what = (c.v or {}).get("key") or ""
    via, _, target = what.partition("|")
    v = c.b.document(via)
    if v is None:
        stop("It is not there any more")
    store.must_be_open(c.b, v.kind if v.kind != "apply" else "receipt", v.date)
    if on_bank(c.b, v) and v.kind in ("receipt", "payment") and not c.b.setting("free_match"):
        stop("This payment is matched with a line of the bank statement. Unmatch it first in Banking, All Transactions.", code="matched")
    if "Take off" not in c.ok:
        return {"ask": {"ask": "sure", "title": "Take off", "text": f"Take {title_of(v)} off {title_of(c.x)}? The money stays as an open credit or advance of this party.", "yes": "Take off", "code": "Take off"}}
    if v.kind == "apply":
        store.change(c.b, v, status="Void", void_reason=f"Taken off {title_of(c.x)}")
    else:
        d = c.b.as_dict(v)
        gone = [x for x in d["alloc"] if x["to"] == target]
        d["alloc"] = [x for x in d["alloc"] if x["to"] != target]
        if any(D(x.get("tds")) for x in gone) and v.kind == "receipt":
            stop("TDS was entered with this payment. Edit the payment instead.")
        store.put(c.b, d, v)
    c.log(f"{title_of(v)} was taken off {title_of(c.x)}", action="apply", exception=True)
    return {"toast": f"{title_of(v)} was taken off"}


def _refund(c: Do):
    src = _from(c)
    c.a.need(c.page, "e")
    left = balance(src)
    if left <= 0 or not live(src):
        stop("Nothing left to refund")
    give = src.kind in ("creditnote", "receipt")
    if c.v is None:
        return win(c.name, "Refund", [field("a", "Amount", "num", left, must=True), field("d", "Refunded On", "date", str(c.b.today), must=True), field("v", "From Account" if give else "To Account", "account", a="bank", must=True, **chosen(c.b, "account", "bank")), field("m", "Payment Mode", "list", options("mode")[0], a="mode", text=options("mode")[0]), field("r", "Reference#")])
    on, amt = c.day(), D(c.v.get("a"))
    if not ZERO < amt <= left:
        stop(f"Not more than {fm(left)} can be refunded", "a")
    store.must_be_open(c.b, src.kind, on)
    doc = store.put(c.b, {"t": "refund", "no": store.next_number(c.b, "refund", on), "date": on, "party": c.b.party_of[src.party_id].key, "from": src.key, "via": c.must("v", "Account"), "amt": amt, "mode": c.v.get("m") or "", "ref": c.v.get("r") or "", "status": "Paid", "lines": []})
    c.log(f"Refund {doc.number} of {fm(amt)} saved for {title_of(c.x)}", action="refund")
    return {"toast": f"Refund saved for {title_of(c.x)}"}


def _bounced(c: Do):
    c.a.need(c.page, "e")
    ch = c.x.data.get("cheque")
    if not ch:
        stop("This payment is not by cheque")
    if c.x.data.get("bounced"):
        stop("Already marked as bounced")
    if not live(c.x):
        stop("This payment is not in the books")
    if c.v is None:
        return win(c.name, "Cheque bounced", [field("c", "Cheque", "show", text=f"{ch.get('no') or '-'}, {rs(c.x.total)}"), field("d", "Date of the return", "date", str(c.b.today), must=True), field("b", "Bank charges", "num"), field("r", "Reason", v="Funds insufficient", must=True)])
    on, why = c.day(), c.must("r", "Reason")
    if on < c.x.date:
        stop("The return is before the payment", "d")
    store.must_be_open(c.b, c.kind, on)
    if Allocation.objects.filter(source=c.x).exclude(via=c.x).exclude(via__status="Void").exists():
        stop("A part of this payment was applied or refunded later. Take that off first.")
    out = c.set("Cheque bounced:", why, True, bounced=str(on), bouncewhy=why)
    by_rule.bounced(c.b, c.x)
    if D(c.v.get("b")):
        bank = c.x.data.get("to") or c.x.data.get("via")
        e = store.put(c.b, {"t": "expense", "no": store.next_number(c.b, "expense", on), "date": on, "via": bank, "lines": [{"acc": "bankchg", "qty": 1, "rate": D(c.v["b"]), "gst": None}], "status": "Non-Billable", "notes": f"Charges for the returned cheque {ch.get('no') or ''}"})
        store.log(c.b, "create", f"Expense {e.number} was saved", "expenses", e.key, e.number)
    return out


def _print_cheque(c: Do):
    ch = c.x.data.get("cheque")
    if not ch:
        stop("This payment is not by cheque")
    if c.v is None:
        from .banking import cheque_places
        return {"cheque": {"date": date(ch.get("date")), "digits": (day(ch.get("date")) or c.x.date).strftime("%d%m%Y"), "at": cheque_places(c.b.accounts.get(c.x.data.get("via") or "")), "pay": c.b.party_of[c.x.party_id].company or c.b.party_of[c.x.party_id].name, "words": words(c.x.total) , "amount": fm(c.x.total), "no": ch.get("no"), "payee": True},
                **win(c.name, "Print Cheque", [field("x", "Cheque", "show", text=f"{ch.get('no') or '-'}, {rs(c.x.total)}"), field("s", "After printing", "seg", "Yes, cheque printed correctly", opts=["Yes, cheque printed correctly", "Not yet printed, keep cheque in to-be printed list"])], "Save", cheque=1)}
    done = str(c.v.get("s") or "").startswith("Yes")
    return c.set("Cheque printed:" if done else "Cheque stays in the list to be printed:", printed=1 if done else None)


def _reverse_journal(c: Do):
    if c.v is None:
        return win(c.name, "Create Reverse Journal", [field("d", "Date", "date", str(month_end(c.x.date) + dt.timedelta(1)), must=True, help="Usually the first day of the next month")])
    on = c.day()
    store.must_be_open(c.b, "journal", on)
    d = c.b.as_dict(c.x)
    new = store.put(c.b, {"t": "journal", "no": store.next_number(c.b, "journal", on), "date": on, "notes": f"Reverse of {c.x.number}", "rev": c.x.key, "lines": [{**l, "dr": l["cr"], "cr": l["dr"]} for l in d["lines"]], "status": "Pending Approval" if c.a.waits else "Published", "by": c.a.user.get_full_name() or c.a.user.username})
    store.log(c.b, "create", f"Journal {new.number} was saved", "journals", new.key, new.number)
    return {"go": f"journals/{new.key}", "toast": f"Reverse journal made for {c.x.number}"}


# ------------------------------------------------ orders and goods

def _receive(c: Do):
    """Goods of a purchase order came in. They join the stock with the bill; here it is noted what is there."""
    c.a.need(c.page, "e")
    got: dict = {}
    for r in c.x.data.get("receives") or []:
        got[r["n"]] = got.get(r["n"], ZERO) + D(r["qty"])
    share = D(c.x.data.get("rec"))
    rows = [(l, l.qty - got.get(l.n, l.qty * share if not got else ZERO)) for l in c.x.lines.all()]
    if c.v is None:
        return win(c.name, "Receive goods", [field("d", "Date", "date", str(c.b.today), must=True)], table={"cols": [["Item", 0], ["Ordered", 1], ["Still to come", 1], ["Received now", 1]],
                                                                                                              "rows": [{"key": str(l.n), "v": [c.b.item_of[l.item_id].name if l.item_id else l.text, num(l.qty), num(r)], "amt": num(r) if r > 0 else ""} for l, r in rows]}, note="The stock grows when the bill is entered.")
    on, new = c.day(), list(c.x.data.get("receives") or [])
    for l, rest in rows:
        q = D((c.v.get("rows") or {}).get(str(l.n)))
        if q > rest:
            stop("More than what was ordered")
        if q > 0:
            new.append({"date": str(on), "n": l.n, "item": c.b.item_of[l.item_id].key if l.item_id else "", "text": l.text, "qty": num(q), "by": c.a.user.get_full_name() or c.a.user.username})
            got[l.n] = got.get(l.n, l.qty * share if not got else ZERO) + q
    want = sum((l.qty for l, _ in rows), ZERO)
    part = min(D(1), (sum(got.values(), ZERO) / want).quantize(D("0.0001"))) if want else D(1)
    out = c.set("Goods received for", receives=new, rec=part)
    links.close_order(c.b, c.x)
    return out


def _shipped(c: Do):
    c.a.need(c.page, "e")
    out = c.set("Shipment done for", ship2=1)
    links.close_order(c.b, c.x)
    return out


def _cancel_items(c: Do):
    c.a.need(c.page, "e")
    done, gone = links.order_done(c.x), {k: D(v) for k, v in (c.x.data.get("gone") or {}).items()}
    rows = [(l, l.qty - D(done.get(str(l.n))) - gone.get(str(l.n), ZERO)) for l in c.x.lines.all()]
    if c.v is None:
        return win(c.name, "Cancel Items", [], note="Type for each line the quantity that will not be delivered. The order closes when nothing is open.", table={"cols": [["Item", 0], ["Ordered", 1], ["Open", 1], ["Cancel", 1]], "rows": [{"key": str(l.n), "v": [c.b.item_of[l.item_id].name if l.item_id else l.text, num(l.qty), num(r)], "amt": ""} for l, r in rows]})
    for l, rest in rows:
        q = D((c.v.get("rows") or {}).get(str(l.n)))
        if q > rest:
            stop("More than what is open")
        if q:
            gone[str(l.n)] = gone.get(str(l.n), ZERO) + q
    store.change(c.b, c.x, gone={k: num(v) for k, v in gone.items()})
    links.set_order(c.b, c.x, done)
    c.log(f"Items cancelled in {title_of(c.x)}")
    return {"toast": f"Items cancelled in {title_of(c.x)}"}


def _make_project(c: Do):
    c.a.need("projects", "c")
    return {"go": f"projects/new?party={c.b.party_of[c.x.party_id].key}&from={c.x.key}"}


def _make_sets(c: Do):
    """A composite item is put together: its parts go out of the stock, the set comes in with their cost."""
    from . import sets
    return sets.make(c)


def _transfer_received(c: Do):
    return godowns.received(c)


def _timer(c: Do):
    return projects.timer_do(c)


# ------------------------------------------------ parties

def _link(c: Do):
    c.a.need(c.page, "e")
    other = "v" if c.x.kind == "c" else "c"
    if c.v is None:
        word = "Vendor" if other == "v" else "Customer"
        return win(c.name, c.name, [field("v", word, "party", a=word.lower(), must=True, help="Both stay separate. You see one net balance and can set one off against the other.", **chosen(c.b, "party", c.x.data.get("link")))], "Link")
    x = c.b.parties.get(c.must("v", "Contact"))
    if x is None or x.kind != other:
        stop("Choose a contact of the list")
    for p, q in ((c.x, x), (x, c.x)):
        old = c.b.parties.get(p.data.get("link"))
        if old and old.pk != q.pk:
            old.data.pop("link", None)
            old.save()
        p.data["link"] = q.key
        p.save()
    c.log(f"Linked with {x.name}")
    return {"toast": f"Linked with {x.name}"}


def merge(b: Books, a: Access, page: str, keys: list[str], ok: list[str]) -> dict:
    """All entries of the others go to the first one. They are posted again, so the ledgers follow."""
    a.need(page, "e")
    if len(keys) < 2:
        stop("Tick two contacts or more")
    xs = [record(b, page, k) for k in keys]
    to, others = xs[0], xs[1:]
    if len({x.currency for x in xs}) > 1:
        stop("Contacts with different currencies cannot be merged")
    docs = list(Document.objects.filter(book=b.book, party__in=others).order_by("date", "id"))
    for d in docs:
        if live(d) and d.kind in NAME:
            store.must_be_open(b, d.kind, d.date)
    if "Merge" not in ok:
        return {"ask": {"ask": "sure", "title": "Merge", "text": f"All entries of {', '.join(x.name for x in others)} go to {to.name}. {'They become' if len(others) > 1 else 'It becomes'} inactive. This cannot be undone.", "yes": "Merge", "code": "Merge"}}
    for d in docs:
        store.put(b, {**b.as_dict(d), "party": to.key}, d)
    for d in Document.objects.filter(book=b.book, kind="journal", lines__party__in=others).distinct():
        x = b.as_dict(d)
        gone = {o.key for o in others}
        x["lines"] = [{**l, "party": to.key if l.get("party") in gone else l.get("party")} for l in x["lines"]]
        store.put(b, x, d)
    if any(d.kind in ("opinv", "opbill") for d in docs):
        store.post_opening(b)
    for x in others:
        x.active = False
        x.data["merged"] = to.key
        x.save()
    store.log(b, "merge", f"{', '.join(x.name for x in others)} merged into {to.name}", page, to.key, to.name, exception=True)
    return {"toast": "Merged", "clear": 1}


def _merge_hint(c: Do):
    word = "customers" if c.page == "customers" else "vendors"
    if c.v is None:
        return win(c.name, c.name, [field("v", f"Merge into {c.x.name}", "party", a=word[:-1], must=True, help=f"All entries of the chosen one go to {c.x.name}")], "Merge")
    return merge(c.b, c.a, c.page, [c.x.key, c.must("v", "Contact")], c.ok or [])


def _portal(c: Do):
    c.a.need(c.page, "e")
    if c.v is None:
        return win(c.name, "Configure Customer Portal", [field("on", "Enable Portal?", "tick", bool(c.x.data.get("portal"))), field("m", "Email Address", v=c.x.data.get("email") or "", help="The link of an invoice is sent to this address. A login with a password is not needed."),
                                                                 field("link", "Make a link to the portal", "tick", not c.x.data.get("portal"), help="The customer sees only the own documents with it. A link made before stops working."), field("days", "The link works for", "list", "90 days", opts=list(portal.DAYS))])
    if c.v.get("link") and not c.v.get("on"):
        stop("A link needs the portal. Tick \"Enable Portal?\", or take the tick away at the link.", "on")
    was = c.x.data.get("portal")
    c.x.data["portal"], c.x.data["email"] = 1 if c.v.get("on") else 0, c.v.get("m") or c.x.data.get("email") or ""
    if was and not c.v.get("on"):
        c.x.data["portaln"] = int(c.x.data.get("portaln") or 0) + 1  # every link that is out stops working
    c.x.save()
    c.log(f"Portal {'on' if c.v.get('on') else 'off'} for {c.x.name}")
    if c.v.get("on") and c.v.get("link"):
        return {"link": portal.make_link(c.b, c.a, c.x, c.v.get("days") or "90 days")}
    return {"toast": f"Portal {'on' if c.v.get('on') else 'off'} for {c.x.name}"}


def _owner(c: Do):
    """Who of the firm looks after this customer. A role can be limited to its own customers (Settings, Roles)."""
    from apps.core.models import User
    if "o" not in c.a.of("customers") and not c.a.can("customers", "a") and c.a.role not in ("Partner", "Manager"):
        stop("Your role has no right to assign a customer")
    people = {str(u.pk): u.get_full_name() or u.username for u in User.objects.filter(firm_id=c.a.user.firm_id, is_active=True).order_by("first_name", "username")}
    have = str(c.x.data.get("owner") or "")
    if c.v is None:
        return win(c.name, "Assign Owner", [field("o", "Owner", "list", people.get(have, "Nobody"), text=people.get(have, "Nobody"), opts=["Nobody", *people.values()], help="People whose role is limited to assigned customers see only these.")])
    who = next((k for k, n in people.items() if n == c.v.get("o")), "")
    c.x.data = {**c.x.data, "owner": int(who) if who else None}
    c.x.save()
    c.log(f"Owner of {c.x.name}: {people.get(who, 'nobody')}")
    return {"toast": f"Owner: {people.get(who, 'nobody')}"}


def _templates(c: Do):
    c.a.need(c.page, "e")
    names = [t["name"] for t in c.b.setting("templates") or []] or ["Standard"]
    if c.v is None:
        return win(c.name, "Associate Templates", [field("t", "PDF Template", "choice", c.x.data.get("template") or names[0], a=", ".join(names), text=c.x.data.get("template") or names[0]), field("p", "Price List", "list", c.x.data.get("pricelist") or "", a="pricelist", text=c.x.data.get("pricelist") or "")])
    c.x.data["template"], c.x.data["pricelist"] = c.v.get("t") or "", c.v.get("p") or ""
    c.x.save()
    c.log(f"Template of {c.x.name}: {c.v.get('t')}")
    return {"toast": "Saved"}


# ------------------------------------------------ mails and links

def _party_of(c: Do) -> Party | None:
    return c.x if c.page in ("customers", "vendors") else c.b.party_of.get(c.x.party_id) if c.page in TY else None


def filled(c: Do, text: str) -> str:
    x, p, o = c.x, _party_of(c), c.b.book.org
    doc = c.page in TY
    late = (c.b.today - x.due).days if doc and x.due else 0
    got = {"CustomerName": (p.data.get("contact") or p.name) if p else "", "InvoiceNumber": title_of(x), "InvoiceDate": date(x.date) if doc else "", "DueDate": date(x.due) if doc and x.due else "", "OverdueDays": str(max(late, 0)), "Total": cur(x.total, x.currency) if doc else "",
           "Balance": cur(balance(x), x.currency) if doc else "", "InvoiceURL": "", "UserName": c.a.user.get_full_name() or c.a.user.username, "CompanyName": o.get("name") or ""}
    return re.sub(r"%(\w+)%", lambda m: got.get(m[1], m[0]), text)


TEXTS = {"": ("{one} - %InvoiceNumber% from %CompanyName%", "Dear %CustomerName%,\n\nPlease find the document attached.\n\nRegards,\n%CompanyName%"),
         "late": ("Reminder: payment of %InvoiceNumber% is due", "Dear %CustomerName%,\n\nOur invoice %InvoiceNumber% of %InvoiceDate% was due on %DueDate%. The open amount is %Balance%. If you have paid already, please ignore this mail.\n\nRegards,\n%CompanyName%"),
         "gst": ("Your GST details for %CompanyName%", "Dear %CustomerName%,\n\nPlease send us your GSTIN and a copy of your registration certificate, so that our invoices and your input tax credit are right.\n\nRegards,\n%CompanyName%"),
         "party": ("From %CompanyName%", "Dear %CustomerName%,\n\n\n\nRegards,\n%CompanyName%"),
         "statement": ("Statement of Accounts from %CompanyName%", "Dear %CustomerName%,\n\nPlease find your statement of accounts attached.\n\nRegards,\n%CompanyName%")}


def _mail(which: str = ""):
    def f(c: Do):
        p = _party_of(c)
        own = (c.b.setting("mails") or {}).get({"late": "Reminder", "gst": "Ask for GSTIN", "statement": "Customer Statement"}.get(which) or page_spec(c.page)["one"]) or {}
        subject, text = TEXTS[which if which else "party" if c.page in ("customers", "vendors") else ""]
        later = c.name == "Send Later"
        if c.v is None:
            if c.page in TY and c.x.status in ("Pending Approval", "Void"):
                stop("This document cannot be sent: " + c.x.status)
            return win(c.name, "Send Later" if later else "Send an email", [field("f", "From", "show", text=f"{c.a.user.get_full_name() or c.a.user.username}, for {c.b.book.org.get('short') or c.b.book.org['name']}"), field("t", "Send To", v=p.data.get("email") or "" if p else "", must=True), field("c", "Cc"),
                       *([field("d", "Send on", "date", str(c.b.today + dt.timedelta(1)), must=True)] if later else []), field("s", "Subject", v=filled(c, (own.get("subject") or subject).format(one=page_spec(c.page)["one"])), must=True), field("b", "Text", "area", filled(c, own.get("text") or text)),
                       *([field("p", "Attach", "tick", True, text="PDF")] if c.page in TY else [])], "Save" if later else "Send", wide=1, note="The mail opens in your own mail program. CA Mitra sends nothing by itself." if not later else "It stands under Mails as ready, and in the notifications on that day.")
        to, subject, text = c.must("t", "Send To"), c.must("s", "Subject"), c.v.get("b") or ""
        if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+([,; ]+[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+)*", to):
            stop("This is no mail address", "t")
        Sent.objects.create(book=c.b.book, kind=which or "document", page=c.page, key=c.x.key, to=to[:300], subject=subject[:300], body=text, due=c.day() if later else None, state="Later" if later else "Opened in mail")
        if c.page in TY and c.x.status == "Draft" and c.page in forms.OPEN_STATE and not later:
            pass
        c.log(f"Mail {'planned' if later else 'prepared'}: {subject}")
        if later:
            return {"toast": f"Planned for {date(c.day())}"}
        return {"mailto": f"mailto:{quote(to, safe='@,;')}?" + "&".join(f"{k}={quote(v)}" for k, v in (("cc", c.v.get("c") or ""), ("subject", subject), ("body", text)) if v), "toast": "The mail is open in your mail program", "print": [[c.page, c.x.key]] if c.v.get("p") else None}
    return f


def _share(c: Do):
    """A secret link that shows this one document, until a day."""
    if c.v is None:
        if not live(c.x) and c.kind not in ("quote",) or c.x.status in ("Draft", "Pending Approval", "Void"):
            stop("Only a document that is in the books can be shared")
        return win(c.name, c.name, [field("d", "The link works until", "date", c.x.data.get("linkto") or str(c.b.today + dt.timedelta(LINKTIME)), must=True), field("x", "Take the link back", "tick", False, help="Every link that was given out before stops working")], "Make the link", note="The customer sees this document without a login and can pay by UPI. Nothing else of the books is visible.")
    until = c.day()
    n = int(c.x.data.get("linkn") or 1) + (1 if c.v.get("x") else 0)
    store.change(c.b, c.x, linkto=str(until), linkn=n)
    token = signing.dumps({"b": c.b.book.pk, "k": c.x.key, "n": n}, salt="accounting-share", compress=True)
    c.log(f"Link made for {title_of(c.x)}, until {date(until)}")
    return {"link": {"title": c.name, "path": f"/shared/{token}", "text": f"Works until {date(until)}"}}


def shared(token: str) -> tuple[Books, Document]:
    """The document behind a link, or a refusal."""
    from .models import Book
    try:
        t = signing.loads(token, salt="accounting-share")
    except signing.BadSignature:
        raise BusinessRuleError("This link is not right.", code="not_found", status_code=404) from None
    book = Book.objects.filter(pk=t["b"]).select_related("client").first()
    b = Books(book) if book else None
    x = b and b.document(t["k"])
    from apps.core import clock
    if not x or x.status in ("Draft", "Void", "Pending Approval") or int(x.data.get("linkn") or 1) != t["n"] or not x.data.get("linkto") or day(x.data["linkto"]) < (b.today if book.demo else clock.today()):
        raise BusinessRuleError("This link does not work any more. Ask for a new one.", code="not_found", status_code=404)
    return b, x


# ------------------------------------------------ e-invoice, e-way bill, self invoice

def _einvoice(c: Do):
    from . import einvoice
    if c.v is None:
        gaps = einvoice.missing(c.b, c.x)
        return win(c.name, "e-Invoice", [field("x", "", "show", text="CA Mitra makes the JSON for the Invoice Registration Portal. You upload it there with your own login. Then the number comes back here." + (f" Missing for the JSON: {'; '.join(gaps)}." if gaps else "")), field("i", "IRN", v=c.x.data.get("irn") or "", help="64 signs, from the portal. Leave it empty to make the JSON only."),
                   field("a", "Ack No.", v=c.x.data.get("ack") or ""), field("d", "Ack Date", "date", c.x.data.get("ackdate") or str(c.b.today))])
    irn = str(c.v.get("i") or "").strip().lower()
    if irn:
        if not re.fullmatch(r"[0-9a-f]{64}", irn):
            stop("An IRN has 64 signs, 0 to 9 and a to f", "i")
        return c.set("IRN saved for", irn=irn, ack=c.v.get("a") or None, ackdate=c.v.get("d") or None)
    c.log(f"JSON made for {title_of(c.x)}")
    return {"download": f"einvoice?keys={c.x.key}", "toast": f"JSON made for {title_of(c.x)}"}


def _eway_number(c: Do):
    c.a.need(c.page, "e")
    if c.v is None:
        return win(c.name, "Update e-Way Bill number", [field("n", "e-Way Bill#", v=c.x.data.get("ewb") or "", must=True, help="12 digits"), field("d", "Valid until", "date", c.x.data.get("exp") or "", must=True)])
    n = re.sub(r"\s", "", c.must("n", "e-Way Bill#"))
    if not re.fullmatch(r"\d{12}", n):
        stop("An e-Way Bill number has 12 digits", "n")
    of = c.b.document(c.x.data.get("of")) or Document.objects.filter(book=c.b.book, number=c.x.number, kind="invoice").first()
    if of:
        store.change(c.b, of, ewb=n)
    return c.set("Number saved for", status="Generated", ewb=n, exp=str(c.day()))


def _eway_cancel(c: Do):
    c.a.need(c.page, "e")
    if c.v is None:
        return win(c.name, "Cancel e-Way Bill", [field("r", "Reason", "choice", "", a="Duplicate, Order cancelled, Data entry mistake, Others", must=True, help="On the portal this is possible for 24 hours. Cancel it there first.")], "Cancel it")
    return c.set("Cancelled:", c.must("r", "Reason"), status="Cancelled")


def _eway_json(c: Do):
    return {"download": f"ewaybill?keys={c.x.key}", "toast": "The JSON is made. Upload it on the e-way bill portal with your own login."}


def _self_invoice(c: Do):
    d = c.x.data
    if not d.get("self"):
        stop("Only for bills with reverse charge from a vendor without GSTIN")
    tax = c.x.cgst + c.x.sgst + c.x.igst
    return {"say": {"title": "Self invoice", "text": f"Number {d['self']}, date {date(c.x.date)}. Tax {fm(tax)} paid by us. It is in the report Self Invoice Summary."}}


# ------------------------------------------------ fixed assets

def _asset_gone(c: Do):
    """An asset is sold or written off: depreciation up to that day, then cost and depreciation go out, the rest is gain or loss."""
    sell = c.name == "Sell"
    x = c.x
    if x.status not in ("Active", "Fully Depreciated"):
        stop(f"Not possible for the state {x.status}")
    if c.v is None:
        return win(c.name, c.name, [*([field("i", "Invoice", "list", "", a="invoice", text="", help="The invoice line must stand on the account of the asset or on the gain account"), field("p", "Sale price without tax", "num", "", must=True)] if sell else []), field("a", "Gain/Loss Account" if sell else "Expense Account", "account", a="expense", must=True, **chosen(c.b, "account", "assetgain")),
                                    field("d", "Sell Date" if sell else "Write Off Date", "date", str(c.b.today), must=True), field("r", "Reason", must=not sell)], c.name)
    on = c.day()
    if on < x.date or on > c.b.today:
        stop("The date must be between the purchase and today", "d")
    store.must_be_open(c.b, "journal", on)
    price, acc = D(c.v.get("p")) if sell else ZERO, c.must("a", "Account")
    inv = c.b.document(c.v.get("i")) if sell else None
    x.data = {**x.data, "gone": str(on), "why": c.v.get("r") or "", "price": num(price), **({"sold": inv.key} if inv else {})}
    booked_ = booked(c.b, x, on)
    done = depreciated(x, on)
    rest = x.cost - done
    lines = []
    if done - booked_:
        v = done - booked_
        lines += [{"acc": (x.expense.key if x.expense else "dep"), "dr": max(v, ZERO), "cr": max(-v, ZERO)}, {"acc": x.accumulated.key, "dr": max(-v, ZERO), "cr": max(v, ZERO)}]
    lines += [{"acc": x.accumulated.key, "dr": done, "cr": ZERO}, {"acc": x.account.key, "dr": ZERO, "cr": x.cost}]
    other = ZERO
    if sell and inv is not None:  # the invoice credited an income account: that sum moves to the sale of the asset
        line = next((l for l in inv.lines.all() if l.account_id or l.item_id), None)
        from_ = c.b.account_of[line.account_id].key if line and line.account_id else (c.b.item_of[line.item_id].income.key if line and line.item_id else "sales")
        if from_ not in (x.account.key, acc):
            lines.append({"acc": from_, "dr": price, "cr": ZERO})
            other = price
        elif from_ == acc:
            other = ZERO
        else:
            lines[-1]["cr"] = x.cost - price
    elif sell:
        stop("Make the invoice of the sale first, then choose it here", "i")
    gap = sum((D(l["cr"]) - D(l["dr"]) for l in lines), ZERO)
    if gap:
        lines.append({"acc": acc, "dr": max(gap, ZERO), "cr": max(-gap, ZERO)})
    lines = [l for l in lines if D(l["dr"]) or D(l["cr"])]
    j = store.put(c.b, {"t": "journal", "no": store.next_number(c.b, "journal", on), "date": on, "notes": f"{'Sale' if sell else 'Write off'} of {x.name} ({x.number}). {c.v.get('r') or ''}".strip(), "asset": x.key, "run": 1, "lines": lines, "status": "Published", "by": c.a.user.get_full_name() or c.a.user.username})
    if done - booked_:
        AssetRun.objects.create(asset=x, document=j, date=on, amount=done - booked_)
    x.status = "Sold" if sell else "Written Off"
    x.save()
    c.log(f"{'Sold' if sell else 'Written off'}: {x.name}, value in the books {fm(rest)}" + (f", price {fm(price)}" if sell else ""), c.v.get("r") or "")
    return {"toast": f"{'Sold' if sell else 'Written off'}: {x.name}. Journal {j.number}", "other": num(other)}


def booked(b: Books, x: Asset, to: dt.date):
    """Depreciation of this asset that stands in the books: the runs, and the journals that came without a list of assets."""
    return sum((r.amount for r in AssetRun.objects.filter(asset=x).exclude(document__status__in=("Void", "Rejected"))), ZERO) + _booked_before(b, x, to)


def _booked_before(b: Books, x: Asset, to: dt.date):
    """What monthly journals booked that came in without a list of assets (demo client, import)."""
    from .assets import between
    out = ZERO
    for d in Document.objects.filter(book=b.book, kind="journal", data__has_key="dep", date__lte=to).exclude(status__in=("Void", "Draft")):
        y = dt.date.fromisoformat(str(d.data["dep"])[:7] + "-01")
        out += between(x, y, month_end(y))
    first = b.book.start - dt.timedelta(1)
    return r2(out + (depreciated(x, first) if x.date <= first else ZERO))


def _asset_state(status: str):
    def f(c: Do):
        c.a.need(c.page, "e")
        if c.x.runs.exists() or c.x.status not in ("Draft", "Active"):
            stop("Depreciation was booked for this asset already. Use Write Off or Sell.")
        c.x.status = status
        c.x.save()
        c.log(f"{status}: {c.x.name}")
        return {"toast": f"{status}: {c.x.name}"}
    return f


# ------------------------------------------------ small ones

def _template_journal(c: Do):
    return c.set("Saved as a template:", template=1)


def _attach(c: Do):
    return {"attach": {"page": c.page, "key": c.x.key}}


def _print(c: Do, how: str = ""):
    copies = prefs.pref(c.b, "copies") if c.page == "invoices" and not how else []
    if len(copies) > 1 and c.v is None:
        return win(c.name, "PDF/Print", [field("copies", "Copies", "ticks", copies[:1], opts=copies, help="The copy label stands at the top of each sheet. None ticked: one sheet without a label.")], "Print")
    return {"print": [[c.page, c.x.key]], "how": how, "copies": [x for x in copies if x in (c.v or {}).get("copies", copies)]}


ACTIONS = {
    "Edit": _edit, "Clone": _go("{page}/new?from={key}"), "Clone Item": _go("{page}/new?from={key}"), "PDF/Print": _print, "Mail": _mail(), "Send Later": _mail(), "Attach": _attach, "View Journal": lambda c: {"tab": "Journal"},
    "Record Payment": _record_payment, "Convert to Invoice": _expense_invoice, "Convert to Sales Order": _go("salesorders/new?from={key}"), "Convert to Purchase Order": _go("purchaseorders/new?from={key}"), "Convert to Delivery Challan": _go("challans/new?from={key}"),
    "Convert to Bill": _go("bills/new?from={key}"), "Create Credit Note": _go("creditnotes/new?from={key}"), "Create Vendor Credits": _go("vendorcredits/new?from={key}"), "Create Debit Note": _go("invoices/new?debit={key}"), "Make Recurring": _make_recurring,
    "Create Invoice": _create_invoice, "Create Bill": _go("bills/new?from={key}"), "Create Expense": lambda c: {"go": f"expenses/new?from={c.x.key}"} if c.page == "recexpenses" else {"go": f"expenses/new?project={c.x.key}"}, "Create Quote": lambda c: {"go": f"quotes/new?party={c.x.data.get('cust') or ''}&project={c.x.key}"},
    "Create Retainer Invoice": lambda c: {"go": f"retainers/new?party={c.x.data.get('cust') or ''}&project={c.x.key}"}, "Create Recurring Invoice": lambda c: {"go": f"recinvoices/new?party={c.x.data.get('cust') or ''}&project={c.x.key}"}, "Create e-Way Bill": _go("eway/new?of={key}"), "Create Bill of Entry": _go("boe/new?of={key}"),
    "Adjust Stock": _go("adjust/new?item={key}"), "Log Time": _go("timesheet/new?project={key}"), "Start Timer": _timer, "Stop Timer": _timer, "View Budgets Vs Actuals": _go("reports/bva?budget={key}"), "New Transaction": _new_transaction, "Create Project": _make_project,
    "Approve": _approve, "Reject": _reject, "Open it": _open, "Publish": _open, "Void": _void, "Delete": _delete, "Mark as Inactive": _inactive, "Mark as Active": _inactive, "Write Off": _write_off, "Apply to Invoice": _apply, "Apply To Bills": _apply, "Apply to Bill": _apply,
    "Use Credits": _use_credits, "Use Retainers and Advances": _use_credits, "Apply Credits to Bill": _use_credits, "Take off": _take_off, "Refund": _refund, "Cheque bounced": _bounced, "Expected Payment Date": _expected, "Mark as disputed": _doubt, "Mark as doubtful or disputed": _doubt,
    "Mark As Accepted": _accepted, "Mark As Declined": _mark("Declined", "Declined:", ("Sent", "Accepted", "Approved", "Customer Viewed")), "Stop": _stop_resume, "Resume": _stop_resume,
    "Mark as Delivered": _mark("Delivered", "Delivered:"), "Mark as Returned": _mark("Returned", "Returned:"), "Convert to Open": _mark("Open", "Open:"), "Mark as Cancelled": _mark("Cancelled", "Cancelled:", ("Draft", "Open", "Pending Approval")), "Mark as Received": _transfer_received,
    "Receive goods": _receive, "Mark shipment as fulfilled": _shipped, "Cancel Items": _cancel_items, "Generate e-Invoice (IRN)": _einvoice, "Create Reverse Journal": _reverse_journal, "Save as Template": _template_journal, "Link to Vendor": _link, "Link to Customer": _link,
    "Email Customer": _mail("party"), "Email Vendor": _mail("party"), "Stop all Reminders": _reminders, "Stop Reminders": _reminders, "Start Reminders": _reminders, "Send Reminder": _mail("late"), "Request GST Information": _mail("gst"), "Send statement": _mail("statement"), "Share Invoice Link": _share, "Share Quote Link": _share,
    "Assign Owner": _owner, "Merge Customers": _merge_hint, "Merge Vendors": _merge_hint, "Configure Customer Portal": _portal, "Associate Templates": _templates, "Sell": _asset_gone, "Cancel": _asset_state("Canceled"), "Convert to Draft": _asset_state("Draft"), "Self invoice (reverse charge)": _self_invoice,
    "Pay via Cheque": _go("payments/new?inv={key}&mode=Cheque"), "Print Cheque": _print_cheque, "Print Delivery Note": lambda c: _print(c, "note"), "Print Packing Slip": lambda c: _print(c, "slip"), "Update e-Way Bill number": _eway_number, "Cancel e-Way Bill": _eway_cancel, "Export JSON": _eway_json, "Make sets": _make_sets,
}


# ------------------------------------------------ many at once

UPDATE = {  # what Bulk Update can change: label, kind, argument, how
    "invoices": [("Cost Centre", "tags", ""), ("Order Number", "text", ""), ("Customer Notes", "area", ""), ("Terms & Conditions", "area", "")], "quotes": [("Cost Centre", "tags", ""), ("Customer Notes", "area", ""), ("Terms & Conditions", "area", "")],
    "salesorders": [("Cost Centre", "tags", ""), ("Customer Notes", "area", "")], "purchaseorders": [("Cost Centre", "tags", "")], "bills": [("Cost Centre", "tags", ""), ("Order Number", "text", "")], "expenses": [("Cost Centre", "tags", ""), ("Notes", "area", "")],
    "customers": [("Payment Terms", "list", "terms"), ("Price List", "list", "pricelist")], "vendors": [("Payment Terms", "list", "terms"), ("TDS", "list", "tds"), ("Usual expense account", "account", "expense")],
    "items": [("Reorder Point", "num", ""), ("HSN Code / SAC", "text", ""), ("Preferred Vendor", "party", "vendor")], "coa": [("Statement line", "list", "s3")], "timesheet": [("Billable", "seg", "Yes, No")]}


def many(b: Books, a: Access, page: str, do: str, keys: list[str], v: dict | None, ok: list[str]) -> dict:
    if not keys:
        stop("Tick at least one line")
    if do not in lists.bulk(page, a):
        raise BusinessRuleError(f"{do} is not possible here.", code="no_right", status_code=403)
    if do in ("Print", "Export as PDF"):
        return {"print": [[page, k] for k in keys], "pdf": do != "Print"}
    if do == "Merge":
        return merge(b, a, page, keys, ok)
    if do == "Bulk Update":
        return _bulk_update(b, a, page, keys, v)
    if do == "Record Bulk Payment":
        return {"go": "payments/new?bulk=1&bills=" + ",".join(keys)}
    if do == "Generate e-Invoices":
        return {"download": "einvoice?keys=" + ",".join(keys), "toast": "The JSON is made. Upload it on the portal with your own login."}
    if do == "Export JSON":
        return {"download": "ewaybill?keys=" + ",".join(keys)}
    if do == "Print cheques":
        return {"cheques": [act(b, a, page, k, "Print Cheque", None, [])["cheque"] for k in keys if record(b, page, k).data.get("cheque")]} if any(record(b, page, k).data.get("cheque") for k in keys) else {"say": {"title": do, "text": "None of these payments is by cheque."}}
    if do in ("Send by email", "Send customer statements", "Request GST Information"):
        return _mails(b, a, page, do, keys, v)
    if do == "Enable Portal":
        for k in keys:
            x = record(b, page, k)
            x.data["portal"] = 1
            x.save()
        store.log(b, "action", f"Portal on for {len(keys)} customers", page)
        return {"toast": f"Portal on for {len(keys)} customers", "clear": 1}
    one = {"Mark as Sent": "Open it", "Mark as Open": "Open it", "Mark as Issued": "Open it", "Publish": "Open it", "Delete": "Delete", "Stop": "Stop", "Resume": "Resume", "Mark as Active": "Mark as Active", "Mark as Inactive": "Mark as Inactive"}[do]
    if one == "Delete" and "Delete" not in ok:
        return {"ask": {"ask": "sure", "title": "Delete", "text": f"Delete {len(keys)} records?", "yes": "Delete", "code": "Delete"}}
    from django.db import transaction
    done, not_ = 0, []
    for k in keys:
        x = record(b, page, k)
        name = title_of(x)
        if one == "Open it" and x.status != "Draft":
            not_.append(f"{name}: is no draft")
            continue
        try:
            with transaction.atomic():
                r = act(b, a, page, k, one, {} if one == "Open it" else None, ok)
            if r.get("say"):
                not_.append(f"{name}: {r['say']['text']}")
            else:
                done += 1
        except Ask as e:
            not_.append(f"{name}: {e.answer.get('title')}. {e.answer.get('text')}")
        except BusinessRuleError as e:
            not_.append(f"{name}: {e.message}")
        b.load()
    out = {"toast": f"{done} done", "clear": 1}
    if not_:
        out["say"] = {"title": f"{done} done, {len(not_)} not", "text": "\n".join(not_[:20])}
    return out


def _bulk_update(b: Books, a: Access, page: str, keys: list[str], v: dict | None) -> dict:
    fields = UPDATE.get(page) or []
    if v is None:
        return win("Bulk Update", f"Bulk Update, {len(keys)} records", [field("f", "Field", "choice", "", a=", ".join(f[0] for f in fields), must=True, again=1)])
    f = next((x for x in fields if x[0] == v.get("f")), None)
    if f is None:
        stop("Choose the field", "f")
    if "n" not in v:
        return win("Bulk Update", f"Bulk Update, {len(keys)} records", [field("f", "Field", "choice", f[0], a=", ".join(x[0] for x in fields), text=f[0], must=True, again=1), field("n", "New value", f[1], "", a=f[2], opts=f[2].split(", ") if f[1] == "seg" else None)], "Update")
    new = v.get("n") or ""
    for k in keys:
        x = record(b, page, k)
        if page in TY:
            if live(x) and x.kind in NAME and f[0] == "Cost Centre":
                store.must_be_open(b, x.kind, x.date)
            data = {"Cost Centre": {"cost_centre": new}, "Order Number": {"order": new}, "Customer Notes": {"cnotes": new}, "Terms & Conditions": {"tc": new}, "Notes": {"notes": new}}[f[0]]
            store.change(b, x, **data)
        elif page in ("customers", "vendors"):
            if f[0] == "Payment Terms":
                x.terms = new
            else:
                x.data[{"Price List": "pricelist", "TDS": "tds"}.get(f[0], "acc")] = new
            x.save()
        elif page == "items":
            if f[0] == "Reorder Point":
                x.reorder = D(new) if new != "" else None
            elif f[0] == "HSN Code / SAC":
                if new and not re.fullmatch(r"\d{4}|\d{6}|\d{8}", new):
                    stop("An HSN code or SAC has 4, 6 or 8 digits", "n")
                x.hsn = new
            else:
                x.vendor = b.parties.get(new)
            x.save()
        elif page == "coa":
            x.line = new
            x.save()
        elif page == "timesheet" and x.status not in ("Billed", "Invoiced"):
            x.status = "Unbilled" if new == "Yes" else "Non-Billable"
            x.save()
    shown = forms.said(b, {}, f[1], f[2], new) or "empty"
    store.log(b, "edit", f"Bulk Update: {f[0]} of {len(keys)} records is now {shown}", page, exception=page in TY)
    store.bump(b)
    return {"toast": f"{len(keys)} records changed", "clear": 1}


def _mails(b: Books, a: Access, page: str, do: str, keys: list[str], v: dict | None) -> dict:
    """Prepares one mail for each. They stand under Settings, Mails; a person opens and sends them."""
    which = {"Send by email": "", "Send customer statements": "statement", "Request GST Information": "gst"}[do]
    made, without = 0, []
    for k in keys:
        c = Do(b, a, page, record(b, page, k), do, None, [])
        p = _party_of(c)
        if not p or not p.data.get("email"):
            without.append(p.name if p else title_of(c.x))
            continue
        subject, text = TEXTS[which]
        Sent.objects.create(book=b.book, kind=which or "document", page=page, key=c.x.key, to=p.data["email"][:300], subject=filled(c, subject.format(one=page_spec(page)["one"]))[:300], body=filled(c, text), state="Ready")
        made += 1
    store.log(b, "action", f"{made} mails prepared: {do}", page)
    return {"say": {"title": do, "text": f"{made} mails are ready. Open Settings, Mails ready to send: each one opens in your own mail program." + (f"\nNo mail address: {', '.join(without)}." if without else "")}, "clear": 1}


__all__ = ["Account", "BankLine", "NO_TABLE_TABS", "PG", "act", "apply_one", "many", "month", "shared", "spec", "tds_text"]
