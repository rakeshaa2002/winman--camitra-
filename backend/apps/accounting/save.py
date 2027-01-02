"""
The checks before something is saved, and the saving (brief, C7). A check either stops (BusinessRuleError), or asks: the answer then
holds a question and comes back with its name in `ok`, or a reason in `why`.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

from apps.core.exceptions import BusinessRuleError

from . import forms, godowns, groups, links, prefs, projects, rules, secret, stock, store
from .access import Access, part_of
from .assets import month_end
from .books import Books, balance, day, live
from .forms import BUY, ITEMS, MONEY_PAGES, Ask, as_document, check_open, custom_fields, date_label, fields_of, hidden, number_label, party_label, record, stop
from .lists import TY, tds_section, tds_text
from .models import Account, Asset, Document, Item, Paper, Party, Simple
from .spec import options, page as page_spec, spec
from .sums import D, ZERO, calc, r0
from .text import date, fm, num, rs

CASH = "Cash above Rs 10,000"
TDS_MISSING = "TDS is missing"
CASH_TEXT = ("More than Rs 10,000 in cash to one person on one day is not allowed as an expense (section 36(4) of the 2025 Act, before that section 40A(3)). It will stand in the list for the tax audit.")
# what stays on a document when its form is saved again, because the form does not show it
KEEP = ("irn", "ack", "ackdate", "viewed", "self", "done", "gone", "rec", "bil", "ship2", "invst", "made", "exppay", "norem", "link", "sent", "ewb", "charged", "rc", "wo", "bounced", "invoiced", "template", "last", "print", "dep", "was", "src",
        "gstset", "gstfor", "tdsfor", "tax", "challanno", "tds_sent", "fxadj", "fxrev", "pair", "auto")
NOT_KEPT = {"Billing Address, Shipping Address", "User"}


def need(b: Books, a: Access, s: dict, draft: bool):
    """Fields with a star. A draft may have gaps, but not in its party and its date."""
    page, v = s["page"], s["v"]
    tab = s["tab"] if page_spec(page).get("tabsForm") else 0
    missing = []
    for f in fields_of(page, tab) + custom_fields(b, page):
        if not f["must"] or f["k"] in ("show", "auto", "table", "bills", "grid", "file", "accounts") or hidden(b, a, s, f):
            continue
        if v.get(f["l"]) not in (None, ""):
            continue
        l = f["l"]
        if s.get("retail") or (page == "customers" and l == "Place of Supply" and re.search("Overseas", v.get("GST Treatment") or "")) or (page == "items" and re.search("Cost|Inter|Intra|Account", l)) \
                or (page == "expenses" and l == "Invoice#" and not v.get("Vendor")) or (page == "expenses" and l == "Expense Account" and s["g"].get("Itemize")) or (page in MONEY_PAGES and (s.get("bulk") and l == party_label(page))):
            continue
        if draft and page in TY and l not in (party_label(page), date_label(page)):
            continue
        missing.append(l)
    if missing:
        stop("Enter: " + ", ".join(missing[:4]), missing[0])


def save(b: Books, a: Access, s: dict, button: str, ok: list[str], why: str) -> dict:
    """Saves the form. Answers {page, key, say, mail?, print?}."""
    page, draft = s["page"], "Draft" in button
    a.need(page, "e" if s["key"] else "c")
    if page == "expenses" and s["tab"] == 2:
        return _bulk_expenses(b, a, s, ok)
    if button == "Start Timer" and page == "timesheet":
        s["v"]["Time Spent"] = s["v"].get("Time Spent") or "0:00"
    need(b, a, s, draft)
    if page not in TY:
        return _master(b, a, s, button, ok)
    old = record(b, page, s["key"]) if s["key"] else None
    on = day(s["v"].get(date_label(page))) or b.today
    store.must_be_open(b, TY[page], *([on] if not draft and page not in NO_ENTRY else []))
    if old is not None:
        check_open(b, page, old)
        if s["x"].get("version") and int(s["x"]["version"]) != old.version:
            stop("Somebody else changed this record while it was open here. Open it again, then make your change.", code="changed")
        if live(old) and page not in NO_ENTRY and not why:
            raise Ask(ask="why", title="Reason for the change", text="This entry is already in the books. The old and the new figures stay in the audit trail.", yes="Save")
    if page in MONEY_PAGES:
        if s.get("bulk"):
            return _bulk_payment(b, a, s, ok)
        d = _money(b, a, s, draft, ok, old)
    elif page == "journals":
        d = _journal(b, s, draft)
    elif page == "adjust":
        d = _adjust(b, s, button, old)
    elif page == "boe":
        d = _boe(b, s, draft)
    elif page == "eway":
        d = _eway(b, s)
    else:
        d = _document(b, a, s, draft, ok, old)
    return _store(b, a, s, d, old, draft, why, button, ok)


NO_ENTRY = {"quotes", "salesorders", "challans", "purchaseorders", "recinvoices", "recbills", "recexpenses", "retainers", "eway"}


def later(b: Books, d: dict) -> bool:
    """A cheque of a later day: it comes into the books on its day (recon.due_cheques)."""
    on = day((d.get("cheque") or {}).get("date") or None) if d["t"] in ("receipt", "payment") else None
    return bool(on and on > b.today)


def status_for(b: Books, a: Access, page: str, d: dict, draft: bool) -> str:
    if draft:
        return "Draft"
    if page == "eway":
        return "Not Generated"
    above = TY[page] in ("invoice", "bill", "creditnote", "vendorcredit") and not a.stands_above_limit and calc(d).total * D(d.get("fx") or 1) > D(b.setting("approval_limit", 100000))
    if a.waits_on(page) or above or asked_by_rule(b, a, page, d):
        return "Pending Approval"
    if later(b, d):
        return "Post-dated"
    if page == "expenses":
        return "Unbilled" if d.get("cust") else "Non-Billable"
    return forms.OPEN_STATE.get(page, "Open")


def asked_by_rule(b: Books, a: Access, page: str, d: dict) -> bool:
    """Custom Approval, the ready rule for large bills and new vendors, and the workflow rules. Who stands high enough is not asked."""
    d.pop("approver", None)
    party, total = b.parties.get(d.get("party")), _total(d) * D(d.get("fx") or 1)
    if a.approval(page) == "Custom Approval":
        what = {"Sales": "Sales transactions", "Purchases": "Purchase transactions"}.get(part_of(page), "Journals")
        names = " | ".join(b.accounts[l["acc"]].name for l in d["lines"] if l.get("acc") in b.accounts)
        for kind, field, cond, want, who in (b.setting("approval") or {}).get("own") or []:
            have = total if field == "Amount" else (party.name if party else "") if field == "Party" else names
            if kind == what and rules.holds(have, cond, want) and a.rank < {"Senior": 1, "Manager": 2, "Partner": 3}[who] + (0 if a.can(page, "a") else 1):
                d["approver"] = who
                return True
    on, n = prefs.rule(b, "Large bill or new vendor")
    if on and page == "bills" and not a.can(page, "a") and a.approval(page) != "No Approval":
        if total > D(n) or party is not None and not Document.objects.filter(book=b.book, party=party, kind__in=("bill", "opbill")).exclude(key=d.get("id") or "").exists():
            return True
    return rules.asks_approval(b, a, page, d, not d.get("id"))


def _store(b: Books, a: Access, s: dict, d: dict, old: Document | None, draft: bool, why: str, button: str, ok=(), hold: list | None = None) -> dict:
    """hold: an import collects its new documents there and saves them together."""
    page, v, one = s["page"], s["v"], page_spec(s["page"])["one"]
    kind = TY[page]
    label = number_label(page)
    d["v"] = {k: x for k, x in v.items() if x not in (None, "", False) and k not in NOT_KEPT and k not in (label, date_label(page), party_label(page))}
    for k, f, what in (("cnotes", "notes", "notes"), ("tc", "tc", "terms")):
        text = s["x"][f] if s["x"].get(f) is not None else forms.usual_text(b, page, what) if old is None and page in ITEMS else ""
        if text or f in s["x"] and k == "cnotes" and page in forms.SALE:
            d[k] = text or " "  # a blank: the standard text was taken out on purpose
    _by_hand(b, a, page, d, old)
    d["status"] = status_for(b, a, page, d, draft)
    mine = a.user.get_full_name() or a.user.username
    if old is not None:
        d["id"], d["by"] = old.key, old.data.get("by") or mine
        for k in KEEP:
            if k in old.data and k not in d:
                d[k] = old.data[k]
        if kind in ("expense",) and old.status == "Invoiced" and d["status"] == "Unbilled":
            d["status"] = "Invoiced"
        if kind in ("salesorder", "purchaseorder", "quote", "challan", "recinvoice", "recbill", "recexpense") and not draft and old.status not in ("Draft", "Pending Approval"):
            d["status"] = old.status
        if d.get("alloc") == [] and kind in ("creditnote", "vendorcredit"):
            d["alloc"] = b.as_dict(old)["alloc"]
        total_new, was = _total(d), old.total
        if old.used and total_new < old.used:
            stop(f"{fm(old.used)} of this document is settled already. The new total {fm(total_new)} is less. Take the payment or the credit off first.")
        links.use(b, old, b.as_dict(old)["lines"], -1)
        before = snapshot(b, old)
        if kind == "expense":
            d["no"] = old.number
    else:
        d["by"] = mine
        if not (d.get("no") and (s.get("own_no") or page == "bills" or page == "boe")):
            d["no"] = store.next_number(b, kind, day(d["date"]))
    _unique(b, page, d, old, draft, ok)
    if kind in ("bill", "expense") and d.get("rcm") and not d.get("self"):
        x = b.parties.get(d.get("party"))
        if x is None or not x.gstin:  # reverse charge from a person without GSTIN: we make the invoice ourselves (rule 47A)
            d["self"] = store.next_number(b, "selfinvoice", day(d["date"]))
    if hold is not None:
        hold.append(d)
        return {}
    scan = forms._paper(b, a, s)
    if scan and scan.document_id not in (None, old and old.pk):
        stop(f"{scan.name} was added to another entry in the meantime")
    doc = store.put(b, d, old)
    Paper.objects.filter(book=b.book, key__in=[f["key"] for f in s.get("files") or []]).update(document=doc)
    links.use(b, doc, d["lines"])
    what = one + (f" {doc.number}" if doc.number else "")
    if old is not None:
        say = f"{what} was changed: {fm(was)} to {fm(doc.total)}"
        store.log(b, "edit", say, page, doc.key, doc.number, why, old=before, new=snapshot(b, doc), exception=before["status"] not in ("Draft", "Pending Approval") and page not in NO_ENTRY)
    else:
        _after_new(b, a, s, doc)
        say = f"{what} " + ("waits for approval" if doc.status == "Pending Approval" else "was saved as a draft" if draft else "was saved")
        store.log(b, "create", say, page, doc.key, doc.number, new=snapshot(b, doc))
    if not draft:
        rules.event(b, page, doc, "Created" if old is None or before["status"] == "Draft" else "Edited", None if old is None else {"Total": before["total"], "Status": before["status"]})
    if doc.status == "Pending Approval":
        submitted(b, a, page, doc)
    if page == "receipts" and old is None and live(doc) and prefs.pref(b, "thanks"):
        subject, text = rules.template(b, "Payment Thank-You", *rules.THANKS)
        rules.ready(b, "Payment Thank-You", b.party_of[doc.party_id].data.get("email") or "", rules.put_in(b, subject, doc), rules.put_in(b, text, doc), page, doc.key)
    out = {"page": page, "key": doc.key, "say": say, "number": doc.number}
    if s.get("scan"):
        Paper.objects.filter(book=b.book, key=s["scan"]).update(document=doc, status="Done")
    if button.endswith("Send") and doc.status not in ("Pending Approval",):
        out["mail"] = 1
    if "Print" in button:
        out["print"] = "cheque" if "Cheque" in button else "paper"
    if button in ("Save & New", "Save and New"):
        out["again"] = 1
    if button == "Make Recurring":
        out["recur"] = 1
    return out


def _by_hand(b: Books, a: Access, page: str, d: dict, old: Document | None):
    """A rate that is not the one of the table, by a person whose role may not choose it; and expenses on a project by timesheet staff."""
    if page == "expenses" and spec("ticks")[2] in a.ticks and (d.get("project") or (d.get("v") or {}).get("Project Name")):
        stop("Your role records no expenses for a project")
    if a.may("Change the rate of TDS or GST by hand"):
        return
    was = b.as_dict(old) if old is not None else {"lines": []}
    if d.get("tds") and (D(d["tds"].get("rate")) != D(forms.tds_rate(b, d["tds"]["code"], b.parties.get(d.get("party")))) or d["tds"].get("amt")) and (was.get("tds") or {}) != d["tds"]:
        stop("Your role uses the TDS rate of the table. Ask a Senior or the Manager for another rate.")
    kept = {(l.get("item"), str(l.get("gst"))) for l in was["lines"]}
    for l in d["lines"]:
        i = b.items.get(l.get("item"))
        if i is not None and i.gst is not None and D(l.get("gst")) and D(l["gst"]) != D(i.gst) and (i.key, str(l.get("gst"))) not in kept:
            stop(f"{i.name} has {num(i.gst)}% GST. Your role has no right to take another rate.")


def submitted(b: Books, a: Access, page: str, doc: Document):
    """A mail to everybody who may approve it, when that is wanted (Settings, Approvals)."""
    if not (b.setting("approval") or {}).get("mail1", True):
        return
    from apps.core.models import User
    from .access import own_role, roles_of
    have = roles_of(a.user.firm)
    who = [u.email for u in User.objects.filter(firm_id=a.user.firm_id, is_active=True).exclude(pk=a.user.pk).exclude(email="") if "a" in Access_of(have, own_role(u, b.book), page)]
    if who:
        what = f"{page_spec(page)['one']} {doc.number or ''}".strip()
        rules.ready(b, "Waits for approval", ", ".join(who), f"{what} waits for approval", f"{what}, {rs(doc.total)}, was entered by {store.who()} in the books of {b.book.org.get('name')} and waits for your approval.", page, doc.key)


def Access_of(roles: dict, role: str, page: str) -> str:
    r = (roles.get(role) or {}).get("rights") or {}
    return r.get(part_of(page), r.get("all", "-"))


def _total(d: dict) -> Decimal:
    from .books import total
    return total(d, calc(d))


def snapshot(b: Books, doc: Document) -> dict:
    """What the audit trail keeps of a version."""
    from .books import plain
    d = b.as_dict(doc)
    return plain({"number": doc.number, "date": doc.date, "party": b.party_of[doc.party_id].name if doc.party_id else "", "status": doc.status, "total": doc.total, "tds": doc.tds, "version": doc.version,
                  "lines": [{"what": (b.items[l["item"]].name if l.get("item") else b.accounts[l["acc"]].name if l.get("acc") else l.get("desc") or ""), "qty": l["qty"], "rate": l["rate"], "gst": l["gst"], "dr": l["dr"], "cr": l["cr"]} for l in d["lines"]],
                  "alloc": [{"to": b.document(x["to"]).number, "amt": x["amt"]} for x in d.get("alloc") or []]})


def _after_new(b: Books, a: Access, s: dict, doc: Document):
    """What follows from a new document: the order it came from, the credit on its invoice, the money received with it."""
    src = b.document(s.get("from"))
    if src is not None:
        links.made_from(b, doc, src)
        if doc.kind in ("creditnote", "vendorcredit") and src.kind in ("invoice", "bill") and live(doc):
            take = min(balance(src), balance(doc))
            if take > 0:
                allocate(b, doc, {src.key: take})
        if src.kind in ("recinvoice", "recbill", "recexpense"):
            store.change(b, doc, src=src.key)
    if s["page"] == "invoices" and s["x"].get("paid") and live(doc):
        rows = [r for r in s["x"].get("split") or [] if D(r.get("amt"))] or [{"mode": s["x"].get("pmode") or "Cash", "to": s["x"].get("pto") or "cash", "amt": num(doc.total)}]
        if sum((D(r["amt"]) for r in rows), ZERO) > doc.total:
            stop("The payments are more than the invoice.")
        for r in rows:
            d = {"t": "receipt", "no": store.next_number(b, "receipt", doc.date), "date": doc.date, "party": b.party_of[doc.party_id].key, "amt": D(r["amt"]), "mode": r["mode"], "to": r["to"], "status": "Paid", "lines": [],
                 "alloc": [{"to": doc.key, "amt": D(r["amt"])}], "by": a.user.get_full_name() or a.user.username}
            got = store.put(b, d)
            store.log(b, "create", f"Payment {got.number} was saved with {doc.number}", "receipts", got.key, got.number)


def allocate(b: Books, doc: Document, rows: dict[str, Decimal]):
    """A credit note or a vendor credit settles documents: more is added to what it settled before."""
    d = b.as_dict(doc)
    have = {x["to"]: D(x["amt"]) for x in d.get("alloc") or []}
    for k, v in rows.items():
        have[k] = have.get(k, ZERO) + D(v)
    d["alloc"] = [{"to": k, "amt": v} for k, v in have.items() if v]
    return store.put(b, d, doc)


def _unique(b: Books, page: str, d: dict, old, draft: bool, ok=()):
    no, kind = d.get("no") or "", d["t"]
    if kind == "invoice" and not draft:
        if len(no) > 16:
            stop(f"The invoice number has {len(no)} signs, GST allows 16", "Invoice#")
        if not re.fullmatch(r"[A-Za-z0-9/\-]+", no):
            stop("An invoice number may have letters, digits, - and / only (rule 46 of the GST rules)", "Invoice#")
    if not no or kind in ("expense", "eway"):
        return
    q = Document.objects.filter(book=b.book, kind=kind, number__iexact=no).exclude(data__has_key="undone")  # an import that was undone may come again
    if old is not None:
        q = q.exclude(pk=old.pk)
    if kind == "bill":
        y = store.year_of(day(d["date"]))
        q = q.filter(party=b.parties.get(d.get("party")), date__gte=y, date__lt=y.replace(year=y.year + 1)).exclude(status="Void")
        o = q.first()
        if o and (prefs.pref(b, "bill_twice") == "Warn" or not prefs.on(b, "Same bill twice")):
            warn(ok, "The same bill is already there", f"{b.party_of[o.party_id].name}, {o.number} of {date(o.date)}, {rs(o.total)}.")
        elif o:
            raise Ask(ask="go", title="The same bill is already there", text=f"{b.party_of[o.party_id].name}, {o.number} of {date(o.date)}, {rs(o.total)}.", yes="Open that bill", go=f"bills/{o.key}")
        return
    if kind == "journal" and prefs.pref(b, "journal_twice"):
        return
    if q.exists():
        stop(f"This number is used already: {no}", number_label(page))


# ------------------------------------------------ the single kinds

def warn(ok: list[str], title: str, text: str, yes: str = "Save anyway"):
    if title not in ok:
        raise Ask(ask="sure", title=title, text=text, yes=yes, code=title)


def _document(b: Books, a: Access, s: dict, draft: bool, ok, old) -> dict:
    page, v = s["page"], s["v"]
    d = as_document(b, s)
    x = b.parties.get(d.get("party"))
    if not d["lines"] or (page in ITEMS and not any((l.get("item") or l.get("acc")) and D(l.get("qty")) for l in d["lines"])) or (page == "retainers" and not any(D(l.get("rate")) for l in d["lines"])):
        stop("Enter at least one line with item or account and quantity")
    if page in BUY:
        for l in d["lines"]:
            if not (l.get("item") or l.get("acc") or l.get("head")):
                stop("Choose an account in the line: " + (l.get("desc") or ""))
    if page in ("expenses", "recexpenses") and not calc(d).total:
        stop("Enter the amount", "Amount")
    if x and not x.active and old is None:
        stop(f"{x.name} is marked as inactive. Make it active first.")
    t = calc(d)
    if t.total < 0:
        stop("The total is less than nothing. Look at the discount and the adjustment.")
    if not draft and not getattr(b, "quiet", False):  # an import brings what was done long ago: no advice
        if page in ("bills", "expenses") and not d.get("tds") and prefs.on(b, "TDS is missing"):
            usual = x.data.get("tds") if x and page == "bills" else ""
            if usual:
                warn(ok, TDS_MISSING, f"The usual section of {x.name} is {tds_text(usual)}.", "Save without TDS")
            code = next((spec("tdsAccounts")[l["acc"]] for l in d["lines"] if l.get("acc") in spec("tdsAccounts")), "") if b.book.org.get("tan") else ""
            if code and not usual:
                warn(ok, TDS_MISSING, f"This is usually paid with TDS: {tds_text(code)}. Below the limit of the year no TDS is needed.", "Save without TDS")
        if page == "bills" and x and x.gstin and prefs.pref(b, "bill_nogst") and not t.tax and not d.get("rcm") and not re.search("Composition|Overseas|Economic", x.treatment or ""):
            warn(ok, "Bill without input GST", f"{x.name} is registered for GST, and this bill has no tax. Is the supply exempt?")
        if page == "invoices":
            have, need_ = stock.on_hand(b), {}
            for l in d["lines"]:
                if l.get("item") and b.items[l["item"]].track:
                    need_[l["item"]] = need_.get(l["item"], ZERO) + D(l["qty"])
            if old is not None and live(old):
                for l in old.lines.exclude(item=None):
                    k = b.item_of[l.item_id].key
                    if k in need_:
                        need_[k] -= l.qty
            low = [(b.items[k], q, have.get(b.items[k].pk, (ZERO,))[0]) for k, q in need_.items() if q > have.get(b.items[k].pk, (ZERO,))[0]]
            if low:
                text = "\n".join(f"{i.name}: {num(q)} needed, {num(h)} there" for i, q, h in low)
                if prefs.pref(b, "stock_stop"):
                    stop("Not enough stock. " + text)
                warn(ok, "Not enough stock", text)
            if x and D(x.data.get("limit")) and prefs.pref(b, "credit_limit") != "Off":
                from .lists import owed
                waiting = sum((i.total * i.fx for i in Document.objects.filter(book=b.book, party=x, kind="invoice", status="Pending Approval") if old is None or i.pk != old.pk), ZERO)
                would = owed(b)[0][x.pk] + waiting + t.total * D(d.get("fx") or 1) - (balance(old) if old is not None else ZERO)
                if would > D(x.data["limit"]):
                    text = f"{x.name} would owe {rs(would)}{f', with {rs(waiting)} that waits for approval' if waiting else ''}. The credit limit is {rs(x.data['limit'])}."
                    if prefs.pref(b, "credit_limit") == "Stop":
                        stop(text)
                    warn(ok, "Credit limit", text)
        if page == "expenses" and d.get("via") == "cash" and t.total > cash_limit(b):
            warn(ok, CASH, CASH_TEXT)
    if page == "creditnotes" and d.get("inv"):
        inv = b.document(d["inv"])
        if inv is None or inv.party != x:
            stop("The credit note and its invoice have different customers", "Invoice#")
        if day(d["date"]) < inv.date:
            stop(f"The credit note is older than the invoice of {date(inv.date)}", date_label(page))
    if page.startswith("rec"):
        from . import recurring
        every = recurring.custom(v.get("Custom: every"), v.get("Custom: unit") or "Days") if v.get("Repeat Every") == "Custom" else v.get("Repeat Every") or "Month"
        d.update(profile=v.get("Profile Name") or "", freq=every, nextd=v.get("Start On") or v.get("Start Date") or str(b.today), exp="" if v.get("Never Expires") else v.get("Ends On") or "")
        d["date"] = d["nextd"]
        on = day(d["nextd"])
        d["dom"] = on.day
        if d["exp"] and day(d["exp"]) < on:
            stop("It ends before it starts", "Ends On")
        if on < b.today and (old is None or str(old.data.get("nextd")) != str(d["nextd"])):
            if getattr(b, "quiet", False):  # from another program: what is past was made there
                while on < b.today:
                    on = recurring.step(on, every, d["dom"])
                d["nextd"] = str(on)
            elif "past" not in ok:
                raise Ask(ask="sure", title="Starts in the past", yes="Yes, make them", code="past", text=f"{date(on)} is over. The entries of all days since then are made at the next nightly run, at most {recurring.AT_MOST} at a time. To begin later, choose another start.")
    if page in BUY and d.get("cust") is None and any(l.get("billable") and not l.get("cust") for l in d["lines"]):
        stop("A billable line needs a customer")
    return d


def _money(b: Books, a: Access, s: dict, draft: bool, ok, old) -> dict:
    page, v = s["page"], s["v"]
    receipt = page == "receipts"
    _, label, where, _ = MONEY_PAGES[page]
    amount = D(v.get(label))
    if amount <= 0:
        stop("Enter the amount", label)
    rows = [{"to": k, "amt": D(x.get("amt")), **({"tds": D(x["tds"])} if D(x.get("tds")) else {})} for k, x in s["al"].items() if D(x.get("amt")) or D(x.get("tds"))] if not s["tab"] else []
    used = sum((x["amt"] for x in rows), ZERO)
    if used > amount:
        stop("The amount used is more than the amount " + ("received" if receipt else "paid"), label)
    x = b.parties[v[party_label(page)]]
    for r in rows:
        to = b.document(r["to"])
        if to is None or to.party_id != x.pk:
            stop("A document in the table belongs to somebody else. Open the form again.")
        if r["amt"] + r.get("tds", ZERO) > forms.left_for(b, s, to):
            stop("More than the amount due for " + to.number)
        if r["amt"] < 0 or r.get("tds", ZERO) < 0:
            stop("An amount less than nothing cannot be applied")
    mode = v.get("Payment Mode") or ""
    d = {"t": TY[page], "no": v.get("Payment#") or "", "date": v["Payment Date"], "party": x.key, "amt": amount, "mode": mode, "to" if receipt else "via": v.get(where), "ref": v.get("Reference#") or "", "alloc": rows, "lines": [], "notes": v.get("Notes (Internal use)") or ""}
    if receipt and D(v.get("Bank Charges (if any)")):
        d["chg"] = D(v["Bank Charges (if any)"])
    if x.currency != "INR":
        d["cur"], d["fx"] = x.currency, v.get("Exchange Rate") or forms.usual_fx(b, x.currency) or "1"
        if D(d["fx"]) == 1:
            stop(f"Enter the exchange rate of {x.currency}", "Exchange Rate")
    if re.search("Cheque|Draft", mode):
        d["cheque"] = {"no": v.get("chq no") or ("" if receipt else next_cheque(b, v.get(where))), "date": v.get("chq date") or v["Payment Date"], "bank": v.get("chq bank") or ""}
    if receipt and s["tab"] and D(v.get("Tax")):
        d["adv"], d["advFor"], d["pos"] = D(v["Tax"]), v.get("Description of Supply") or "", v.get("Place of Supply") or x.state
        d["inter"] = bool(d["pos"]) and d["pos"] != b.book.org.get("state")
    if s.get("retainer") and receipt:
        ret = b.document(s["retainer"])
        d["retainer"] = ret.key
        if old is None and ret.data.get("rc") and live(b.document(ret.data["rc"])):
            stop(f"{ret.number} is paid already")
    if not receipt and s["tab"] and v.get("TDS"):
        rate = D(forms.tds_rate(b, v["TDS"], x))
        d["tds"] = {"code": v["TDS"], "rate": rate, "amt": r0(amount * rate / 100)}
    if not receipt and v.get("Vendor Advance, Reverse Charge") or v.get(forms.RCM):
        d["rcm"] = 1
    if not draft and not receipt and mode.startswith("Cash") and not getattr(b, "quiet", False):
        cash_day(b, x, day(d["date"]), amount, old, ok)
    return d


def cash_limit(b: Books) -> Decimal:
    """What one person may get in cash on one day before we warn: the client's own limit, else the number of the ready rule. Off: none."""
    on, n = prefs.rule(b, "Cash above the limit")
    return D(b.setting("cash_limit") or n) if on and prefs.pref(b, "cash_warn") else Decimal("Infinity")


def cash_day(b: Books, x: Party, on: dt.date, amount, old, ok):
    """The limit is for one person and one day, so what was paid to him on that day before counts too."""
    q = Document.objects.filter(book=b.book, party=x, date=on, kind__in=("payment", "expense")).exclude(status__in=("Draft", "Void", "Pending Approval"))
    if old is not None:
        q = q.exclude(pk=old.pk)
    before = sum((p.total for p in q if (p.data.get("mode") or "").startswith("Cash") or p.data.get("via") == "cash"), ZERO)
    if before + amount > cash_limit(b):
        warn(ok, CASH, CASH_TEXT + (f" Paid in cash before on this day: {rs(before)}." if before else ""))


def next_cheque(b: Books, acc: str) -> str:
    """The number after the last cheque of this bank account."""
    got = [x.data["cheque"]["no"] for x in Document.objects.filter(book=b.book, kind="payment", data__via=acc, data__has_key="cheque") if str(x.data["cheque"].get("no") or "").isdigit()]
    if got:
        last = max(got, key=int)
        return str(int(last) + 1).zfill(len(last))
    return str(b.accounts[acc].data.get("cheque_from") or "") if acc in b.accounts else ""


def _journal(b: Books, s: dict, draft: bool) -> dict:
    v, rows = s["v"], [l for l in s["lines"] if l.get("acc") and (D(l.get("dr")) or D(l.get("cr")))]
    dr, cr = (sum((D(l.get(k)) for l in rows), ZERO) for k in ("dr", "cr"))
    if len(rows) < 2:
        stop("A journal needs two lines or more")
    if dr != cr and not draft:
        stop(f"Debit and credit are not equal. Difference {fm(abs(dr - cr))}")
    for l in rows:
        if l["acc"] in ("ar", "ap") and not l.get("party"):
            stop("Accounts Receivable and Accounts Payable need a contact in the line")
        if l["acc"] in ("ar", "ap") and b.parties[l["party"]].kind != ("c" if l["acc"] == "ar" else "v"):
            stop(f"{b.parties[l['party']].name} is no {'customer' if l['acc'] == 'ar' else 'vendor'}")
        if l["acc"] == "stock":
            stop("The value of the stock comes from the items. Use Items, Inventory Adjustments.")
        if D(l.get("dr")) < 0 or D(l.get("cr")) < 0:
            stop("Type the amount on the other side instead of a minus")
    return {"t": "journal", "no": v.get("Journal#") or "", "date": v["Date"], "notes": v.get("Notes") or "", "ref": v.get("Reference#") or "", "vt": s.get("vt") or v.get("Voucher Type") or "", "cc": v.get("Cost Centre") or "",
            "cash": 1 if v.get("Journal Type") or v.get("Cash based journal") else 0, "lines": [{"acc": l["acc"], "dr": D(l.get("dr")), "cr": D(l.get("cr")), "party": l.get("party") or None, "cc": l.get("cc") or "", "desc": l.get("desc") or ""} for l in rows]}


def _adjust(b: Books, s: dict, button: str, old) -> dict:
    v = s["v"]
    rows = [l for l in s["lines"] if l.get("item") and l.get("nq") not in (None, "")]
    if not rows:
        stop("Choose an item and type the new quantity")
    if len({l["item"] for l in rows}) < len(rows):
        stop("An item stands twice. One line for each item.")
    have, value = stock.on_hand(b), v.get("Mode of adjustment") == "Value Adjustment"
    mine = {}
    if old is not None and live(old):
        mine = {l.item_id: (l.qty, D(l.data.get("value"))) for l in old.lines.exclude(item=None)}
    lines = []
    for l in rows:
        i = b.items[l["item"]]
        q, w = have.get(i.pk, (ZERO, ZERO))
        oq, ow = mine.get(i.pk, (ZERO, ZERO))
        new = D(l["nq"])
        if new < 0:
            stop(f"{i.name}: less than nothing cannot be there")
        if value:
            if not q:
                stop(f"{i.name}: there is no stock, so there is no value to change")
            lines.append({"item": i.key, "qty": ZERO, "value": new - (w - ow), "rate": ZERO})
        else:
            lot = i.lots.filter(left__gt=0).order_by("id").last()
            lines.append({"item": i.key, "qty": new - (q - oq), "rate": (lot.rate if lot else None) or i.cost})
    lines = [l for l in lines if l["qty"] or l.get("value")]
    if not lines:
        stop("Nothing is changed by this adjustment")
    return {"t": "adjust", "no": v.get("Reference Number") or "", "date": v["Date"], "mode": v.get("Mode of adjustment"), "reason": v.get("Reason"), "acc": v.get("Account"), "itc": 1 if v.get("Reverse the input tax credit?") and not value and v.get("Reason") in forms.reason_loss(b) else 0,
            "notes": v.get("Description") or "", "lines": lines}


def _boe(b: Books, s: dict, draft: bool) -> dict:
    v, r = s["v"], (s["g"].get("T") or [[""] * 6])[0]
    bill = b.document(v.get("Bill#"))
    if bill is None:
        stop("Choose the bill of the import", "Bill#")
    if not draft and not D(r[5]) and not D(r[2]):
        stop("Enter the customs duty or the IGST")
    return {"t": "boe", "no": v.get("Bill of Entry#") or "", "date": v["Bill of Entry Date"], "bill": bill.key, "party": b.party_of[bill.party_id].key, "port": v.get("Port Code") or "", "via": v.get("Paid Through"), "ref": v.get("Reference#") or "",
            "assess": D(r[1]), "duty": D(r[2]), "rate": r[4], "igst": D(r[5]), "lines": []}


def _eway(b: Books, s: dict) -> dict:
    v = s["v"]
    inv = b.document(v.get("Invoice#") or "")
    if inv is None:
        stop("Choose the invoice or the challan", "Invoice#")
    return {"t": "eway", "no": inv.number, "of": inv.key, "date": str(b.today), "party": b.party_of[inv.party_id].key, "val": inv.total, "lines": []}


# ------------------------------------------------ many at once

def _bulk_payment(b: Books, a: Access, s: dict, ok) -> dict:
    """One amount to many vendors: one payment for each vendor."""
    v, groups = s["v"], {}
    for k, x in s["al"].items():
        if D(x.get("amt")) > 0:
            to = b.document(k)
            if D(x["amt"]) > balance(to):
                stop("More than the amount due for " + to.number)
            groups.setdefault(to.party_id, []).append({"to": k, "amt": D(x["amt"])})
    if not groups:
        stop("Type an amount for at least one bill")
    first = None
    for pk, rows in groups.items():
        x, total = b.party_of[pk], sum((r["amt"] for r in rows), ZERO)
        if (v.get("Payment Mode") or "").startswith("Cash"):
            cash_day(b, x, day(v["Payment Date"]), total, None, ok)
        d = {"t": "payment", "no": store.next_number(b, "payment", day(v["Payment Date"])), "date": v["Payment Date"], "party": x.key, "amt": total, "mode": v.get("Payment Mode"), "via": v.get("Paid Through"), "ref": v.get("Reference#") or "", "alloc": rows, "lines": [],
             "by": a.user.get_full_name() or a.user.username, "status": "Pending Approval" if a.waits else "Paid"}
        if re.search("Cheque", d["mode"] or ""):
            d["cheque"] = {"no": next_cheque(b, d["via"]), "date": d["date"], "bank": ""}
        doc = store.put(b, d)
        first = first or doc
        store.log(b, "create", f"Payment {doc.number} was saved", "payments", doc.key, doc.number, new=snapshot(b, doc))
    return {"page": "payments", "key": "", "say": f"{len(groups)} payments saved"}


def _bulk_expenses(b: Books, a: Access, s: dict, ok) -> dict:
    cols = [c["c"] for c in forms.grid_columns(s, {"l": page_spec("expenses")["form"][2][1][0].split("|")[0].strip(), "k": "table"})]
    n = 0
    for at, r in enumerate(s["g"].get("Bulk") or [], 1):
        x = dict(zip(cols, r))
        if not any(r):
            continue
        if not x.get("Date") or not x.get("Expense Account") or not D(x.get("Amount")):
            stop(f"Row {at}: date, account and amount are needed")
        one = forms.start(b, a, "expenses", {})
        one["v"].update({"Date": x["Date"], "Expense Account": x["Expense Account"], "Amount": x["Amount"], "Paid Through": x.get("Paid Through") or "cash", "Vendor": x.get("Vendor") or "", "Customer Name": x.get("Customer Name") or "", "Notes": x.get("Notes") or x.get("Reference#") or "", "Tax": x.get("Tax") or ""})
        try:
            save(b, a, one, "Save", ok, "")
        except BusinessRuleError as e:
            stop(f"Row {at}: {e.message}")
        n += 1
    if not n:
        stop("Enter at least one expense")
    return {"page": "expenses", "key": "", "say": f"{n} expenses saved"}


# ------------------------------------------------ masters

def key_for(model, b: Books, prefix: str, **x) -> str:
    n = model.objects.filter(book=b.book, **x).count() + 1
    while model.objects.filter(book=b.book, key=f"{prefix}{n}", **x).exists():
        n += 1
    return f"{prefix}{n}"


def _diff(o, names) -> dict:
    return {k: str(getattr(o, k)) for k in names}


def _master(b: Books, a: Access, s: dict, button: str, ok=()) -> dict:
    page = s["page"]
    old = record(b, page, s["key"]) if s["key"] else None
    before = {f: rules.value_of(b, page, old, f) for f in ("Shipping Address", "Billing Address", *spec("workflowFields")["Customer"])} if old is not None and page in ("customers", "vendors") else None
    s["ok"], s["bank_right"] = list(ok), spec("ticks")[1] in a.ticks
    s.pop("mark", None)  # only groups.py says that an item belongs to a group or a set
    if old is not None:
        check_open(b, page, old)
    x = {"customers": _party, "vendors": _party, "items": _item, "coa": _account, "assets": _asset}.get(page, _simple)(b, a, s, old, button)
    s.pop("ok"), s.pop("bank_right")
    Paper.objects.filter(book=b.book, key__in=[f["key"] for f in s.get("files") or []]).update(about=f"{page}:{x.key}")
    say = f"{page_spec(page)['one']} {x.name} was {'changed' if old is not None else 'saved'}"
    store.log(b, "edit" if old is not None else "create", say, page, x.key, x.name, new={k: str(v)[:200] for k, v in s["v"].items() if v not in (None, "", False) and not k.startswith("Account Holder")})
    if isinstance(x, (Party, Item, Account)):
        b.know(x)
    b.load()
    if page in ("customers", "vendors"):
        rules.event(b, page, x, "Created" if old is None else "Edited", before)
    return {"page": page, "key": x.key, "say": say, "text": x.name, **({"again": 1} if "New" in button else {})}


def _kept(s: dict, names) -> dict:
    return {k: v for k, v in s["v"].items() if v not in (None, "") and k not in names and k not in NOT_KEPT}


GSTIN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]")


def _party(b: Books, a: Access, s: dict, old, button) -> Party:
    page, v, k = s["page"], s["v"], s["page"][0]
    name, g, pan = (v.get("Display Name") or "").strip(), (v.get("GSTIN") or "").strip().upper(), (v.get("PAN") or "").strip().upper()
    others = [p for p in b.parties.values() if p.kind == k and (old is None or p.pk != old.pk)]
    if any(p.name.lower() == name.lower() for p in others) and not prefs.pref(b, "party_twice"):
        stop(f"The name {name} is used already", "Display Name")
    if g:
        if not GSTIN.fullmatch(g):
            stop("This is no GSTIN: 2 digits, PAN, 3 more signs, 15 in all", "GSTIN")
        twice = next((p for p in others if p.gstin == g), None)
        if twice:
            warn(s["ok"], "GSTIN used twice", f"The GSTIN is already used by {twice.name}. Is this a second branch?")
        if pan and pan != g[2:12]:
            stop("The PAN is not the one inside the GSTIN", "PAN")
    elif re.search("Registered Business -|Economic|Deemed|Tax Deductor", v.get("GST Treatment") or "") and not re.search("Unregistered", v["GST Treatment"]):
        stop("Enter the GSTIN. Without one choose Unregistered Business or Consumer.", "GSTIN")
    if pan and not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", pan):
        stop("This is no PAN: 5 letters, 4 digits, 1 letter", "PAN")
    state_ = v.get("Place of Supply" if k == "c" else "Source of Supply") or g[:2] or "96"
    if g and state_ != g[:2] and not re.search("Economic|SEZ", v.get("GST Treatment") or ""):
        stop("The state is not the one of the GSTIN", "Place of Supply" if k == "c" else "Source of Supply")
    x = old or Party(book=b.book, kind=k, key=key_for(Party, b, k))
    tables = {t: [list(r) for r in rows if any(r)] for t, rows in s["g"].items() if t != "Opening Balance"}
    for t, rows in tables.items():
        if t.startswith("Account Holder"):
            at = next((n for n, c in enumerate(forms.grid_columns(s, {"l": t, "k": "table"})) if c["c"].startswith("Account Number")), 2)
            for r in rows:
                if len(r) > at:
                    r[at] = secret.seal(r[at])
    if k == "v" and not s["bank_right"] and _accounts_of(tables) != _accounts_of((old.data.get("tables") if old else None) or {}):
        stop("Your role has no right to add or change the bank account of a vendor")
    days = int(D(v.get("Days agreed")) or 15)
    if days > 45:
        stop("At most 45 days can be agreed with a micro or small enterprise (section 15, MSMED Act)", "Days agreed")
    msme = {"type": v["MSME type"], "udyam": v.get("Udyam number") or "", "days": days if v.get("Written agreement") == "Yes" else 15} if v.get("MSME type") not in (None, "", "Not registered") else None
    x.name, x.company, x.treatment, x.gstin, x.pan, x.state, x.terms, x.currency = name, v.get("Company Name") or "", v.get("GST Treatment") or "", g, pan or g[2:12], state_, v.get("Payment Terms") or "", (v.get("Currency") or "INR")[:3]
    x.data = {**(x.data or {}), "email": v.get("Email Address") or "", "phone": v.get("Phone") or "", "tan": v.get("TAN") or "", "tds": v.get("TDS") or v.get("Customer deducts TDS") or "", "limit": v.get("Credit Limit") or "", "msme": msme or {}, "acc": v.get("Usual expense account") or "",
              "portal": 1 if v.get("Enable Portal?") else 0, "pricelist": v.get("Price List") or "", "tables": tables, "v": _kept(s, {"Display Name", "Company Name", "GST Treatment", "GSTIN", "PAN"})}
    x.save()
    b.know(x)
    _old_bills(b, x, s["g"].get("Opening Balance") or [], old)
    return x


def _accounts_of(tables: dict) -> list:
    """What stands in the table of bank accounts, readable, to see whether it was changed."""
    return [[secret.full(c) if isinstance(c, str) else c for c in r] for t, rows in sorted(tables.items()) if t.startswith("Account Holder") for r in rows if any(r)]


def _old_bills(b: Books, x: Party, rows: list, old):
    """Open bills from before the books started. They make the opening balance of the party."""
    rows = [r for r in rows if len(r) > 3 and D(r[3])]
    kind, have = "opinv" if x.kind == "c" else "opbill", {}
    if old is not None:
        have = {d.number: d for d in Document.objects.filter(book=b.book, party=x, kind__in=("opinv", "opbill"))}
    if not rows and not have:
        return
    last, same = b.book.start - dt.timedelta(1), True
    wanted = set()
    for n, r in enumerate(rows, 1):
        no, on, due, amt = r[0] or f"OB-{n}", day(r[1]) or last, day(r[2]) or day(r[1]) or last, D(r[3])
        if on > last:
            stop(f"An old bill must be from before {date(b.book.start)}. Enter newer ones as {'invoices' if x.kind == 'c' else 'bills'}.")
        wanted.add(no)
        d = have.get(no)
        if d and (d.date, d.due, d.total) == (on, due, amt):
            continue
        same = False
        store.must_be_open(b, "journal", last)
        if d and d.used > amt:
            stop(f"{fm(d.used)} of {no} is settled already")
        store.put(b, {**(b.as_dict(d) if d else {"t": kind, "id": store.new_key(b, kind), "lines": []}), "no": no, "date": on, "due": due, "party": x.key, "amt": amt, "status": "Open", **({"cur": x.currency, "fx": forms.usual_fx(b, x.currency) or "1"} if x.currency != "INR" else {})}, d)
    for no, d in have.items():
        if no not in wanted and d.status != "Void":
            if d.used:
                stop(f"{no} is settled already and cannot be taken away")
            store.must_be_open(b, "journal", last)
            same = False
            store.change(b, d, status="Void", void_reason="Taken out of the opening balance")
    if not same:
        store.post_opening(b)


def _item(b: Books, a: Access, s: dict, old, button) -> Item:
    v = s["v"]
    name, sku = (v.get("Name") or "").strip(), (v.get("SKU") or "").strip()
    for i in b.items.values():
        if old is None or i.pk != old.pk:
            if i.name.lower() == name.lower() and not prefs.pref(b, "item_twice"):
                stop(f"An item with this name is there already: {i.name}", "Name")
            if sku and i.sku.lower() == sku.lower():
                stop(f"The SKU {sku} is used by {i.name}", "SKU")
    hsn = re.sub(r"\s", "", v.get("HSN Code / SAC") or "")
    if hsn and not re.fullmatch(r"\d{4}|\d{6}|\d{8}", hsn):
        stop("An HSN code or SAC has 4, 6 or 8 digits", "HSN Code / SAC")
    taxable = (v.get("Tax Preference") or "Taxable") == "Taxable"
    if taxable and v.get("Intra State Tax Rate") in (None, ""):
        stop("Choose the tax rate, or another tax preference", "Intra State Tax Rate")
    x = old or Item(book=b.book, key=key_for(Item, b, "i"))
    was = None if old is None else (old.open_qty, old.open_rate, old.method, old.cost, old.track)
    goods = v.get("Type") != "Services"
    unit = v.get("Unit") or ("NOS" if goods else "NA")
    x.name, x.sku, x.hsn, x.kind, x.unit = name, sku, hsn, v.get("Type") or "Goods", unit.split(" ")[0].split("-")[0][:20]
    x.rate, x.cost, x.gst = D(v.get("Selling Price")), D(v.get("Cost Price")), D(v.get("Intra State Tax Rate")) if taxable else None
    x.income, x.expense = b.accounts.get(v.get("Account") or "sales"), b.accounts.get(v.get("Account 2") or "cogs")
    track_label = next((f["l"] for f in fields_of("items") if f["l"].startswith("Track")), None)
    x.track = goods and (bool(v.get(track_label)) if track_label and track_label in v else old.track if old is not None else True)
    method = "WAC" if "WAC" in (v.get("Inventory Valuation Method") or "") else "FIFO"
    x.method = "" if method == b.setting("costing", "FIFO") else method
    x.open_qty, x.open_rate = (D(v.get("Opening Stock")), D(v.get("Opening Stock Rate per Unit"))) if x.track else (ZERO, ZERO)
    if x.open_qty and not x.open_rate:
        stop("Enter the rate of the opening stock", "Opening Stock Rate per Unit")
    x.reorder = D(v["Reorder Point"]) if v.get("Reorder Point") not in (None, "") else None
    x.vendor = b.parties.get(v.get("Preferred Vendor"))
    x.data = {**(x.data or {}), **(s.get("mark") or {}), "pref": v.get("Tax Preference") or "Taxable", "exempt": v.get("Exemption Reason") or "" if not taxable else "", "desc": v.get("Description") or "", "pdesc": v.get("Description 2") or "", "v": _kept(s, {"Name"})}
    now = (x.open_qty, x.open_rate, x.method, x.cost, x.track)
    if was is not None and was[4] != x.track and x.lines.exists():
        stop("This item stands in entries. Whether its stock is counted cannot be changed any more.")
    if was is not None and was != now and (was[0], was[1]) != (now[0], now[1]):
        store.must_be_open(b, "journal", b.book.start - dt.timedelta(1))
    x.save()
    if was != now and (x.track or was):
        b.know(x)
        if now[:2] != (ZERO, ZERO) or was:
            store.after_item(b, b.items[x.key])
    return x


def _account(b: Books, a: Access, s: dict, old, button) -> Account:
    v, name = s["v"], (s["v"].get("Account Name") or "").strip()
    if any(x.name.lower() == name.lower() for x in b.accounts.values() if old is None or x.pk != old.pk):
        stop("This account name exists already", "Account Name")
    code = (v.get("Account Code") or "").strip()
    if code and any(x.code == code for x in b.accounts.values() if old is None or x.pk != old.pk):
        stop(f"The code {code} is used already", "Account Code")
    x = old or Account(book=b.book, key=key_for(Account, b, "a"), position=len(b.accounts))
    if old is not None and old.system and v.get("Account Type") != old.type:
        stop("This account is used by the software itself. Its type cannot be changed.", "Account Type")
    parent = b.accounts.get(v.get("Parent Account")) if v.get("Make this a sub-account") else None
    if parent is not None and (parent.type != v.get("Account Type") or parent.pk == x.pk):
        stop("The parent account must be another one of the same type", "Parent Account")
    x.name, x.type, x.code, x.line, x.parent, x.watch = name, v["Account Type"], code, v.get("Statement line") or line_for(b, v["Account Type"]), parent, bool(v.get("Add to the watchlist on my dashboard"))
    number = v.get("Account Number")
    x.data = {**(x.data or {}), "desc": v.get("Description") or "", **({"ifsc": (v.get("IFSC") or "").upper()} if v.get("IFSC") else {}), **({"acno": secret.seal(number)} if number and not number.startswith("X") else {})}
    x.save()
    return x


def line_for(b: Books, type_: str) -> str:
    """The statement line that most accounts of this type have."""
    from collections import Counter
    got = Counter(x.line for x in b.accounts.values() if x.type == type_ and x.line)
    return got.most_common(1)[0][0] if got else ""


def _asset(b: Books, a: Access, s: dict, old, button) -> Asset:
    v = s["v"]
    t = Simple.objects.filter(book=b.book, page="assettypes", name=v.get("Fixed Asset Type")).first()
    if t is None:
        stop("Choose the type of the asset", "Fixed Asset Type")
    cost, rest = D(v.get("Purchase Price")), D(v.get("Disposal Value"))
    if cost <= 0:
        stop("Enter the purchase price", "Purchase Price")
    if rest >= cost:
        stop("The disposal value must be less than the price", "Disposal Value")
    x = old or Asset(book=b.book, key=key_for(Asset, b, "fa"))
    x.number, x.name, x.type, x.date = v.get("Fixed Asset #") or forms.next_number(b, "assets", b.today), v["Name"], t, day(v.get("Depreciation Start Date") or v.get("Put to use on") or v.get("Purchase Date"))
    if old is not None and old.runs.exists() and (old.cost, old.residual, old.date, old.type_id) != (cost, rest, x.date, t.pk):
        pass  # the next run books the difference (assets.py reads all months anew); the reason stands in the audit trail
    x.cost, x.residual, x.life = cost, rest, int(D(v.get("Asset Life (in months)")) or D(t.data.get("life")))
    x.account, x.accumulated, x.expense = b.acc(v.get("Fixed Asset Account") or t.data["acc"]), b.acc(v.get("Depreciation Account") or t.data["dacc"]), b.accounts.get(v.get("Expense Account")) or b.acc("dep")
    if old is None or old.status in ("Draft", "Active"):
        x.status = "Active" if "Active" in button and not a.waits else "Draft" if old is None or "Draft" in button else old.status
    x.data = {**(x.data or {}), "block": v.get("Income tax block") or "", "bought": v.get("Purchase Date"), "use": v.get("Put to use on"), "v": _kept(s, {"Name"})}
    x.save()
    return x


AMOUNT_COLS = {"Amount", "Budget", "Rate", "Cost", "Selling Price"}


def _simple(b: Books, a: Access, s: dict, old, button) -> Simple:
    page, v, z = s["page"], s["v"], page_spec(s["page"])
    x = old or Simple(book=b.book, page=page, key=key_for(Simple, b, page[:2], page=page))
    own = {}
    for c in (c if isinstance(c, str) else c[0] for c in z["cols"]):
        c = c.replace("*", "")
        own[c] = v.get(c) if v.get(c) is not None else next((y for k, y in v.items() if k.startswith(c)), None) or ("" if old is None else (old.data.get(c) or ""))
    tables = {t: [list(r) for r in rows if any(r)] for t, rows in s["g"].items()}
    name = str(next((v[f["l"]] for f in fields_of(page) if f["must"] and f["k"] in ("text", "auto") and v.get(f["l"])), "") or v.get("Name") or "")
    status, on = (old.status if old is not None else "Active"), b.today
    if page == "timesheet":
        mins = _minutes(v.get("Time Spent"))
        if not mins and button != "Start Timer" and not (old is not None and old.data.get("timer")):
            stop("Enter the time, for example 1:30, or the start and the end: 9:00-11:30", "Time Spent")
        on = day(v.get("Date")) or b.today
        p = next((p for p in Simple.objects.filter(book=b.book, page="projects") if p.name == v.get("Project Name")), None)
        if p is None:
            stop("Choose the project", "Project Name")
        own.update({"Date": str(on), "Project": p.name, "Task": v.get("Task Name") or "", "Time": f"{mins // 60:02d}:{mins % 60:02d}", "User": v.get("User") or "", "Customer Name": p.data.get("Customer Name") or ""})
        status, name = (old.status if old is not None and old.status in ("Billed", "Invoiced") else "Unbilled" if v.get("Billable") else "Non-Billable"), v.get("Task Name") or ""
    elif page == "projects":
        if len(v.get("Description") or "") > 2000:
            stop("The description has more than 2000 letters", "Description")
        if old is not None and old.name != name and Simple.objects.filter(book=b.book, page="timesheet", data__Project=old.name).exists():
            for t in Simple.objects.filter(book=b.book, page="timesheet", data__Project=old.name):
                t.data["Project"] = name
                t.data["v"] = {**(t.data.get("v") or {}), "Project Name": name}
                t.save()
        for k, rows in tables.items():
            if k.startswith("Task"):
                for r in rows:
                    r += [""] * (5 - len(r))
                    r[4] = r[4] not in (False, "No")
        own["Customer Name"] = b.parties[v["Customer Name"]].name if v.get("Customer Name") in b.parties else ""
        own.update({"cust": v.get("Customer Name") or "", "Rate Per Hour": v.get("Rate Per Hour") or "", "Billing Method": v.get("Billing Method") or ""})
    elif page == "pricelists":
        rate = D(v.get("Percentage"))
        if "percentage" in (v.get("Item Rate") or ""):
            if not rate:
                stop("Enter the percentage", "Percentage")
            own["Item Rate"] = f"{num(abs(rate))}% {'Markdown' if rate < 0 else 'Markup'}"
        own["rates"] = tables.get("Rates") and [[r[0], "", r[2] if len(r) > 2 else ""] for r in tables["Rates"] if r[0]] or []
    elif page == "budgets":
        own["lines"] = [r for r in tables.get("Amounts", []) if r[0] and any(D(y) for y in r[1:])]
        if not own["lines"]:
            stop("Type a budget for at least one account")
    elif page == "transfers":
        status = "Draft" if "Draft" in button or a.waits else "In Transit"
        on, rows = day(v.get("Date")) or b.today, [r for r in tables.get("Items", []) if len(r) > 2 and r[0] and D(r[2])]
        if not rows:
            stop("Choose an item and the quantity to transfer")
        godowns.check(b, v.get("From Godown") or "", v.get("To Godown") or "", rows, x.pk, status == "Draft")
        own.update({"items": [[r[0], r[2]] for r in rows], "Date": str(on), "Quantity": num(sum((D(r[2]) for r in rows), ZERO))})
    if name and page not in ("timesheet", "transfers") and Simple.objects.filter(book=b.book, page=page, name__iexact=name).exclude(pk=x.pk).exists():
        stop(f"{z['one']} {name} is there already")
    if page == "itemgroups":
        tables = {groups.grid_name(): groups.save_group(b, a, s, x)}
        own.pop("Stock on Hand", None)
    elif page == "composite":
        own["item"] = groups.save_set(b, a, s, x).key
    elif page == "timesheet" and button == "Start Timer":
        projects.start_timer(b, a, x)
    if page in ("itemgroups", "composite"):
        x.data.pop("table", None)
    x.name, x.status, x.date = name[:200], status, on
    x.data = {**(x.data or {}), **own, "tables": tables, "v": _kept(s, set())}
    x.save()
    return x


_minutes = projects.minutes


__all__ = ["allocate", "key_for", "month_end", "options", "save", "secret", "snapshot", "spec", "tds_section"]
