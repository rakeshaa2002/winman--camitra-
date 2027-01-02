"""
One record as the browser draws it (brief, C4 and C5): title, state, buttons, next step, warnings, tabs and the body of the open tab.
A body is a list of blocks; React has one drawing for each kind of block and knows nothing of what stands in it:
  paper · table · facts · comments · note · figures · cards
"""
from __future__ import annotations

import datetime as dt
import re

from django.db.models import Q

from . import assets, godowns, groups, lists, projects, secret, stock
from .access import Access, part_of
from .books import Books, balance, live, state, year_of
from .forms import NO_TABLE_TABS, record
from .lists import PG, TY, state_name, tds_text
from .models import Allocation, AssetRun, BankMatch, BookEvent, Comment, Document, Entry, EntryLine, ItemLot, Paper, Sent, Simple
from .posting import NAME
from .prefs import pref
from .spec import options, page as page_spec
from .sums import D, ZERO, calc, r2
from .text import cur, date, drcr, fm, num, rs, words

TITLE = {"invoice": "TAX INVOICE", "quote": "QUOTE", "salesorder": "SALES ORDER", "challan": "DELIVERY CHALLAN", "creditnote": "CREDIT NOTE", "purchaseorder": "PURCHASE ORDER", "bill": "BILL", "vendorcredit": "DEBIT NOTE",
         "retainer": "RETAINER INVOICE"}
DONE = {"Paid", "Void", "Closed", "Billed", "Cancelled", "Invoiced", "Sold", "Written Off", "Write Off", "Stopped", "Expired", "Bounced"}


def table(cols, rows, title="", note="", **x) -> dict:
    """cols: "Name" or ("Name", "r"). rows: {"go", "v", "sum"} or a list of cells."""
    return {"b": "table", "title": title, "note": note, "cols": [{"c": c, "r": False} if isinstance(c, str) else {"c": c[0], "r": c[1] == "r"} for c in cols], "rows": [r if isinstance(r, dict) else {"v": r} for r in rows], **x}


def note(text, tone="") -> dict:
    return {"b": "note", "text": text, "tone": tone}


def facts(rows, title="") -> dict:
    return {"b": "facts", "title": title, "rows": [[a, b] for a, b in rows if b not in (None, "")]}


def title_of(x) -> str:
    return getattr(x, "number", "") or getattr(x, "name", "") or getattr(x, "key", "")


def view(b: Books, a: Access, page: str, key: str, tab: str = "") -> dict:
    a.need(page)
    z, x = page_spec(page), record(b, page, key)
    doc = page in TY
    s = state(x, b.today) if doc else getattr(x, "status", "") or ("Active" if getattr(x, "active", True) else "Inactive")
    tabs = z["tabs"]
    tab = tab if tab in tabs else tabs[0]
    shown = f"Overdue by {(b.today - x.due).days} days" if s == "Overdue" else s
    draft = s in ("Draft", "Pending Approval")
    ed, main = a.can(page, "e"), z.get("main")
    if main and (s in DONE or (draft and page not in ("journals", "assets"))):
        main = None
    if (page == "journals" and s == "Published") or (page == "assets" and s != "Draft") or (page == "expenses" and s != "Unbilled") or (page == "retainers" and s in ("Paid", "Drawn")):
        main = None
    attached = Paper.objects.filter(book=b.book, document=x).count() if doc else Paper.objects.filter(book=b.book, about=f"{page}:{key}").count()
    a.remember(hist=[[f"{z['one']} {title_of(x)}", f"{page}/{key}"]] + [h for h in a.seat.data.get("hist") or [] if h[1] != f"{page}/{key}"][:11])
    return {"page": page, "key": key, "title": title_of(x), "state": shown, "approved": x.data.get("approved") if doc else "", "buttons": _buttons(page, x, [n for n in z["buttons"] if n != "Edit" or ed]), "main": main, "more": more(b, a, page, x, s), "files": attached,
            "next": _next(b, a, page, x, s), "flags": _flags(b, page, x, s), "tabs": tabs, "tab": tab, "blocks": body(b, a, page, x, tab), "title_page": z["title"], "can": {"c": a.can(page, "c"), "e": ed}}


def _buttons(page: str, x, names: list[str]) -> list[str]:
    """What stands beside Edit follows the state of a transfer and of an entry of the time sheet."""
    if page == "transfers":
        return [n for n in names if not (n == "Mark as Received" and x.status != "In Transit") and not (n == "Edit" and x.status == "Transferred")]
    if page == "timesheet" and x.status not in ("Invoiced", "Billed"):
        return [*names, "Stop Timer" if x.data.get("timer") else "Start Timer"] if "Edit" in names else names
    return names


def more(b: Books, a: Access, page: str, x, s: str) -> list[str]:
    names = list(page_spec(page)["more"])
    if getattr(x, "active", True) is False or (page in ("pricelists", "itemgroups", "composite", "projects") and s == "Inactive"):
        names = ["Mark as Active" if n == "Mark as Inactive" else n for n in names]
    if page == "invoices" and not x.data.get("norem"):
        pass
    elif page == "customers":
        names.insert(1, "Assign Owner")
    elif page == "invoices":
        names = ["Start Reminders" if n == "Stop Reminders" else n for n in names]
    if page in ("invoices", "bills", "customers", "vendors") and a.can(page, "e"):
        names.insert(next((n for n, x in enumerate(names) if x in ("Void", "Delete", "Mark as Inactive", "Mark as Active")), len(names)), "Mark as disputed" if page in ("bills", "vendors") else "Mark as doubtful or disputed")
    return names


def _next(b: Books, a: Access, page: str, x, s: str) -> dict | None:
    if s == "Pending Approval":
        ap = a.can(page, "a")
        own = x.created_by_id == a.user.pk
        return {"text": "This entry waits for your approval. It is not in the books yet." if ap and not own else "You made this entry, so another person has to approve it." if ap else "This entry waits for approval. It is not in the books yet.",
                "do": ["Approve", "Reject"] if ap and not own else []}
    if s == "Draft" and page in TY and not page.startswith("rec") or s == "Draft" and page == "receipts":
        text = {"journals": "Publish this journal.", "invoices": "Send this invoice to the customer or mark it as sent.", "adjust": "Convert it to adjusted."}.get(page, "Convert it to open.")
        name = {"journals": "Publish", "invoices": "Mark as Sent", "adjust": "Convert to Adjusted", "receipts": "Mark as Paid", "payments": "Mark as Paid", "boe": "Mark as Paid"}.get(page, "Convert to Open")
        why = x.data.get("rejected")
        return {"text": (f"Sent back: {why}. " if why else "") + f"What is next? {text} A draft is not in the books.", "do": ["Open it"], "names": {"Open it": name}}
    return None


def _flags(b: Books, page: str, x, s: str) -> list[dict]:
    """At most two lines of warning under the title."""
    out = []
    if page not in TY:
        return [{"text": f"{x.data['mark']}: shown so in the ageing of Schedule III.", "tone": ""}] if page in ("customers", "vendors") and x.data.get("mark") else out
    d, v = x.data, b.party_of.get(x.party_id)
    add = lambda text, tone="": out.append({"text": text, "tone": tone})  # noqa: E731
    if x.kind == "bill" and live(x) and v:
        m = v.data.get("msme") or {}
        if m.get("type") in ("Micro", "Small") and balance(x) > 0:
            last = x.date + dt.timedelta(int(m.get("days") or 15))
            late = last < b.today
            add(f"{m['type']} enterprise ({m.get('udyam') or 'no Udyam number'}). Last day to pay: {date(last)}" + (f", {(b.today - last).days} days late. The cost is allowed in the year of payment only, section 37(2)(g), and interest runs." if late else "."), "bad" if late else "")
        if not d.get("tds") and v.data.get("tds"):
            add(f"The usual section of this vendor is {tds_text(v.data['tds'])}, but this bill has no TDS.")
    if x.void_reason:
        add(f"Void: {x.void_reason}. The number stays used" + (" and is counted in GSTR-1, documents issued." if x.kind in ("invoice", "creditnote") else "."), "bad")
    if d.get("mark"):
        add(f"{d['mark']}: shown so in the ageing of Schedule III.")
    if d.get("cash10"):
        add(f"Cash to {d['cash10']} is more than Rs 10,000 on one day. Section 36(4): not allowed as an expense. It is in the list for the tax audit.")
    if d.get("answer"):
        add(f"The client answered: {d['answer']}")
    if d.get("declined"):
        add(f"The customer declined: {d['declined']}")
    if d.get("bounced"):
        on = dt.date.fromisoformat(str(d["bounced"])[:10])
        add(f"The cheque came back on {date(on)}. " + (f"The receipt was turned back on that day. Notice under section 138: within 30 days, up to {date(on + dt.timedelta(30))}." if x.kind == "receipt" else "The payment was turned back on that day."), "bad")
    if d.get("wo"):
        add(f"Written off on {date(d['wo']['date'])}: {rs(d['wo']['amt'])}. {d['wo'].get('reason') or ''}", "bad")
    if d.get("exppay") and balance(x) > 0:
        add(f"Payment expected on {date(d['exppay'])}." + (f" {d['expnote']}" if d.get("expnote") else ""))
    if x.kind == "invoice" and live(x) and v and v.gstin and not d.get("irn"):
        add("No e-invoice number yet. Needed only when the client is above the e-invoice turnover limit.")
    return out[:2]


# ------------------------------------------------ the body of a tab

def body(b: Books, a: Access, page: str, x, tab: str) -> list[dict]:
    if tab == "Journal" and page not in ("journals", "assets"):
        return journal(b, x)
    if tab in ("Comments & History", "History", "Comments"):
        return [history(b, page, x)]
    if tab == "Document":
        return [paper(b, a, x)]
    if tab == "Receipt":
        return [voucher(b, x)]
    if tab == "Payments and credits":
        return [settled(b, x)]
    if page in ("customers", "vendors"):
        return _party(b, a, page, x, tab)
    if page == "items":
        return _item(b, a, x, tab)
    if page == "coa":
        return ledger_tab(b, x)
    if page == "assets":
        return _asset(b, x, tab)
    if page == "journals":
        return [journal_paper(b, x)]
    if page == "projects" and tab != "Overview":
        return _project(b, x, tab)
    if tab in NO_TABLE_TABS:
        return [children(b, page, x, tab)]
    return _plain(b, a, page, x)


def journal(b: Books, x: Document) -> list[dict]:
    rows = Entry.objects.filter(document=x, live=True).prefetch_related("lines").order_by("date", "id")
    if not rows:
        return [note("This kind of document makes no accounting entry." if live(x) and x.kind in ("quote", "salesorder", "challan", "purchaseorder", "retainer") else "No entry. A draft, an entry waiting for approval or a void document makes no entry.")]
    out = [note("Amounts are in INR, the base currency." + (f" 1 {x.currency} = {num(x.fx)} INR." if x.currency != "INR" else ""))]
    for e in rows:
        ls = list(e.lines.all())
        out.append(table(["Account", "Contact", ("Debit", "r"), ("Credit", "r")], [{"go": f"reports/acctx?acc={b.account_of[l.account_id].key}", "v": [b.account_of[l.account_id].name, b.party_of[l.party_id].name if l.party_id else "", fm(l.debit, ""), fm(l.credit, "")]} for l in ls]
                         + [{"sum": 1, "v": ["Total", "", fm(sum((l.debit for l in ls), ZERO)), fm(sum((l.credit for l in ls), ZERO))]}], title=f"{date(e.date)}, {e.type}", note=e.text if e.part != "main" else ""))
    gone = Entry.objects.filter(document=x, live=False, turns=None).count()
    if gone:
        out.append(note(f"{gone} earlier version{'s' if gone > 1 else ''} of this entry {'are' if gone > 1 else 'is'} kept and turned back. See Comments & History."))
    return out


def history(b: Books, page: str, x) -> dict:
    """Comments and every change, newest first."""
    from django.utils import timezone
    rows = [{"at": e.at, "who": e.who, "text": e.text, "why": e.why, "old": _difference(e)} for e in BookEvent.objects.filter(book=b.book, key=x.key).filter(Q(page=page) | Q(page=""))]
    rows += [{"at": c.created_at, "who": (c.created_by.get_full_name() or c.created_by.username) if c.created_by else "", "text": c.text, "why": "", "comment": 1} for c in Comment.objects.filter(book=b.book, page=page, key=x.key).select_related("created_by")]
    rows.sort(key=lambda r: r["at"], reverse=True)
    if not any("created" in r["text"] or "was saved" in r["text"] for r in rows) and getattr(x, "date", None):
        rows.append({"at": None, "who": x.data.get("by") or "", "text": f"{title_of(x)} was created", "why": "", "day": date(x.date)})
    for r in rows:
        at = r.pop("at")
        r["when"] = f"{date(timezone.localtime(at).date())} {timezone.localtime(at):%H:%M}" if at else r.pop("day", "")
    who = b.party_of.get(getattr(x, "party_id", None))
    return {"b": "comments", "page": page, "key": x.key, "rows": rows, "out": bool(who and who.data.get("portal") and getattr(x, "kind", "") in ("quote", "invoice", "retainer", "creditnote"))}


def _difference(e: BookEvent) -> list[list[str]]:
    """What differs between two versions: [name, before, after]."""
    if not e.old or not e.new:
        return []
    names = {"date": "Date", "party": "Contact", "number": "Number", "status": "State", "total": "Total", "tds": "TDS"}
    out = [[t, str(e.old.get(k) or "-"), str(e.new.get(k) or "-")] for k, t in names.items() if e.old.get(k) != e.new.get(k)]
    line = lambda l: " ".join(y for y in (l.get("what"), f"{l['qty']} x {l['rate']}" if D(l.get("rate")) else f"Dr {l['dr']}" if D(l.get("dr")) else f"Cr {l['cr']}" if D(l.get("cr")) else "", f"tax {l['gst']}%" if l.get("gst") not in (None, "") else "") if y)  # noqa: E731
    old, new = [line(l) for l in e.old.get("lines") or []], [line(l) for l in e.new.get("lines") or []]
    for n in range(max(len(old), len(new))):
        o, w = old[n] if n < len(old) else "-", new[n] if n < len(new) else "-"
        if o != w:
            out.append([f"Line {n + 1}", o, w])
    return out


def org_lines(b: Books) -> list[str]:
    o = b.book.org
    return [y for y in (o.get("addr"), f"GSTIN {o['gstin']}" if o.get("gstin") else "", o.get("email")) if y]


def bank_of(b: Books) -> list[str]:
    """The bank details that stand on the paper: the account marked for it, else the first bank."""
    banks = [x for x in b.accounts.values() if x.type == "Bank" and x.active]
    x = next((y for y in banks if y.data.get("print")), None) or next((y for y in banks if y.key == "bank"), None) or (banks[0] if banks else None)
    if x is None:
        return []
    number = x.data.get("acno")
    return [f"Bank: {x.name}", *([f"A/c {secret.full(number)}"] if number else []), *([f"IFSC {x.data['ifsc']}"] if x.data.get("ifsc") else [])]


STANDARD = {"name": "Standard", "size": "A4", "way": "Portrait", "top": "12", "bottom": "12", "left": "12", "right": "12", "font": "Inter", "fontsize": "12", "colour": "#1E2A78", "title": "TAX INVOICE", "sign": "Authorised Signature",
            "off": ["Payment stub", "PAN", "Phone", "Salesperson", "Project", "Tax summary by HSN", "Total quantity", "Page number", "This is a computer generated invoice"], "names": {}}
OWN_LOOK = ("invoice", "quote", "salesorder", "challan", "creditnote", "purchaseorder", "retainer")


def styled(b: Books, x: Document, out: dict, tpl: dict, d: dict) -> dict:
    """The template of the client (Settings, Invoice Templates) laid over a finished paper: what is off goes, own names come, size and colour are told."""
    off, o = set(tpl["off"]), b.book.org
    if "Logo" in off:
        out.update(logo="", mark="")
    if "Organisation Name" in off:
        out["org"] = ""
    out["orglines"] = [y for y in ("" if "Address" in off else o.get("addr"), "" if "GSTIN" in off or not o.get("gstin") else f"GSTIN {o['gstin']}", "" if "PAN" in off or not (o.get("pan") or b.book.client.pan) else f"PAN {o.get('pan') or b.book.client.pan}",
                                   "" if "Phone" in off or not o.get("phone") else f"Phone {o['phone']}", o.get("email")) if y]
    gone = {k for k in ("IRN", "e-Way Bill#", "P.O.#", "Place Of Supply") if k in off} | ({"Ack No.", "Ack Date"} if "IRN" in off else set())
    for side in ("left", "right"):
        out[side] = [r for r in out[side] if r[0] not in gone]
    for name in ("Salesperson", "Project"):
        said = next((v for k, v in (d.get("v") or {}).items() if k.startswith(name) and v), "")
        if name not in off and said:
            out["left"].append([name, said])
    drop = {n for n, c in enumerate(out["cols"]) if c["c"] == "#" and "Line Number" in off or c.get("g") and "Tax columns" in off}
    for r in out["rows"]:
        if "v" not in r:
            continue
        what = r["v"][1]
        if isinstance(what, dict):
            what["small"] = [t for t in what["small"] if not ("Discount" in off and t.startswith("Discount ")) and not ("Description" in off and not t.startswith(("Discount ", "Input tax")))]
        if "Unit" in off:
            at = next(n for n, c in enumerate(out["cols"]) if c["c"] == "Qty")
            r["v"][at] = r["v"][at].split(" ")[0]
        r["v"] = [c for n, c in enumerate(r["v"]) if n not in drop]
    out["cols"] = [c for n, c in enumerate(out["cols"]) if n not in drop]
    hide = {k for k, name in (("Sub Total", "Sub Total"), ("Round Off", "Round Off"), ("Payment Made and credits", "Payment Made"), ("Payments and credits", "Payment Made")) if name in off}
    out["totals"] = [r for r in out["totals"] if r[0] not in hide]
    if "Total quantity" not in off:
        out["totals"].insert(0, ["Total quantity", num(sum((D(l.get("qty")) for l in d["lines"] if not l.get("head")), ZERO))])
    if "Amount in words" in off:
        out["words"] = ""
    if "Notes" in off:
        out["notes"] = []
    if "Terms & Conditions" in off:
        out["terms"] = ""
    if "Signature" in off:
        out["sign"] = ""
    elif o.get("signpic") and out["sign"]:
        out["signpic"] = o["signpic"]
    if "This is a computer generated invoice" not in off:
        out["foot"] = f"This is a computer generated {NAME.get(x.kind, 'document').lower()}"
    if x.kind == "invoice" and "Payment stub" not in off:
        out["stub"] = {"to": [o.get("name") or "", *[y for y in ((o.get("stubaddr") if o.get("stub") else "") or o.get("addr") or "").split("\n") if y]], "rows": [["Customer Name", out["who"][0]["name"] if out["who"] else ""], ["Invoice#", x.number], ["Invoice Date", date(x.date)], ["Balance Due", cur(balance(x), x.currency)], ["Amount Enclosed", ""]]}
    names = tpl["names"]
    if names:
        say = lambda t: names.get(t, t)  # noqa: E731
        for side in ("left", "right", "totals"):
            out[side] = [[say(r[0]), *r[1:]] for r in out[side]]
        out["cols"], out["who"] = [{**c, "c": say(c["c"])} for c in out["cols"]], [{**w, "t": say(w["t"])} for w in out["who"]]
        out["names"] = {k: v for k, v in names.items() if k in ("Notes", "Terms & Conditions")}
        if out.get("due"):
            out["due"] = [say(out["due"][0]), out["due"][1]]
    out["look"] = {k: tpl[k] for k in ("size", "way", "top", "bottom", "left", "right", "font", "fontsize", "colour")} | {"page": "Page number" not in off}
    return out


def paper(b: Books, a: Access, x: Document, look: dict | None = None) -> dict:
    """The document as it is printed, A4."""
    d, o = b.as_dict(x), b.book.org
    s, t = state(x, b.today), calc(d)
    c, buy, inter = b.party_of.get(x.party_id), x.kind in ("bill", "vendorcredit", "purchaseorder"), x.inter
    tpl = {**STANDARD, **(b.setting("template") or {}), **(look or {})}
    off = set(tpl["off"]) if x.kind in OWN_LOOK else set()
    free = all(l.get("gst") in (None, "") for l in d["lines"])
    supply = x.kind == "invoice" and not d.get("lut") and (free or d.get("nogst"))
    head = "BILL OF SUPPLY" if supply else "DEBIT NOTE" if d.get("itype") == "Debit Note" else tpl.get("title") or TITLE[x.kind] if x.kind == "invoice" else TITLE.get(x.kind, NAME.get(x.kind, "").upper())
    left = [["Bill Date" if x.kind == "bill" else "Date", date(x.date)], ["Terms", (d.get("v") or {}).get("Terms")], ["Due Date", date(x.due) if x.due else ""], ["Expiry Date" if x.kind == "quote" else "Expected", date(d["exp"]) if d.get("exp") else ""], ["P.O.#", d.get("order")], ["Reference", d.get("ref")]]
    if d.get("inv") or d.get("bill"):
        src = b.document(d.get("inv") or d.get("bill"))
        left += [["Invoice#" if d.get("inv") else "Bill#", src.number if src else ""], ["Invoice Date" if d.get("inv") else "Bill Date", date(src.date) if src else ""], ["Reason", d.get("reason")]]
    right = [["Source of Supply" if buy else "Place Of Supply", state_name(c.state if buy and c else x.pos)], ["Type", d.get("itype") if d.get("itype") not in (None, "Tax Invoice") else ""], ["Challan Type", d.get("ctype")], ["IRN", d.get("irn")], ["Ack No.", d.get("ack")], ["Ack Date", date(d["ackdate"]) if d.get("ackdate") else ""],
             ["e-Way Bill#", d.get("ewb")], ["Shipping Bill No.", (d.get("v") or {}).get("Shipping Bill No.")], ["Port Code", (d.get("v") or {}).get("Port Code")], ["Reverse charge", "Yes" if d.get("rcm") else ""], ["Self invoice", d.get("self")], ["Exchange rate", f"1 {x.currency} = {num(x.fx)} INR" if x.currency != "INR" else ""]]
    tax = t.tax > 0
    own = (d.get("v") or {})
    who = [{"t": "Vendor" if buy else "Bill To", "name": c.company or c.name, "lines": [y for y in (own.get("Billing Address") or c.data.get("addr") or (c.data.get("v") or {}).get("Billing Address"), f"GSTIN {c.gstin}" if c.gstin else "", state_name(c.state)) if y]}] if c else []
    if not buy and c and "Ship To" not in off:
        who.append({"t": "Ship To", "name": c.company or c.name, "lines": [y for y in (own.get("Shipping Address") or (c.data.get("v") or {}).get("Shipping Address") or c.data.get("addr"), state_name(x.pos or c.state)) if y]})
    hsn = "HSN/SAC" not in off
    cols = [{"c": "#"}, {"c": "Item & Description"}, *([{"c": "HSN/SAC"}] if hsn else []), {"c": "Qty", "r": 1}, {"c": "Rate", "r": 1}] + ([{"c": "%", "r": 1, "g": "IGST"}, {"c": "Amt", "r": 1, "g": "IGST"}] if inter else [{"c": "%", "r": 1, "g": "CGST"}, {"c": "Amt", "r": 1, "g": "CGST"}, {"c": "%", "r": 1, "g": "SGST"}, {"c": "Amt", "r": 1, "g": "SGST"}] if tax else []) + [{"c": "Amount", "r": 1}]
    if not tax:
        cols = [y for y in cols if not y.get("g")]
    rows, n = [], 0
    for l, y in zip(d["lines"], t.lines):
        if l.get("head"):
            rows.append({"head": l.get("desc") or ""})
            continue
        n += 1
        i, g = b.items.get(l.get("item")), D(l.get("gst"))
        name = i.name if i else l.get("desc") or (b.accounts[l["acc"]].name if l.get("acc") else "")
        small = [z for z in ((l.get("desc") or i.data.get("desc")) if i else "", f"Discount {num(l['disc'])}%" if D(l.get("disc")) else f"Discount {fm(l['disc_rs'])}" if D(l.get("disc_rs")) else "", "Input tax credit not allowed" if buy and not y.ok and y.tax else "") if z]
        cells = [str(n), {"t": name, "small": small}, *([l.get("hsn") or (i.hsn if i else "")] if hsn else []), num(l["qty"]) + (f" {i.unit}" if i and i.unit not in ("", "NA") else ""), fm(l["rate"])]
        if tax:
            cells += [f"{num(g)}%", fm(y.i)] if inter else [f"{num(g / 2)}%", fm(y.c), f"{num(g / 2)}%", fm(y.s)]
        rows.append({"v": cells + [fm(y.net)]})
    tot = [["Sub Total", fm(t.gross)]]
    if t.dis:
        tot.append([f"Discount ({num(d['dd'])}%)" if D(d.get("dd")) else "Discount", f"(-) {fm(t.dis)}"])
    if t.ship:
        tot.append(["Shipping Charges", fm(t.ship)])
    for r in t.by:
        if r["rate"]:
            half = num(r["rate"] / 2)
            tot += [[f"IGST{num(r['rate'])} ({num(r['rate'])}%)", fm(r["i"])]] if inter else [[f"CGST{half} ({half}%)", fm(r["c"])], [f"SGST{half} ({half}%)", fm(r["s"])]]
    for name, v in (("Cess", t.cess), ("TCS", t.tcs), ("Adjustment", t.adj), ("Round Off", t.round)):
        if v:
            tot.append([name, fm(v)])
    if t.tds:
        tot.append([f"TDS {d['tds'].get('code') or ''} ({num(d['tds'].get('rate'))}%)", f"- {fm(t.tds)}"])
    shown = t.due if x.kind == "bill" else t.total
    tot.append(["Total", cur(shown, x.currency), "b"])
    paid = r2(x.total - balance(x)) if live(x) and x.kind in ("invoice", "bill") else ZERO
    if paid > 0:
        tot += [["Payments and credits" if x.kind == "bill" else "Payment Made and credits", f"(-) {fm(paid)}", "red"], ["Balance Due", cur(balance(x), x.currency), "b"]]
    notes = [y for y in (str(d.get("cnotes") or (pref(b, "customer_notes") if x.kind == "invoice" else "")).strip(), "Supply under LUT without payment of IGST." if d.get("lut") and x.kind == "invoice" else "", "Composition taxable person, not eligible to collect tax on supplies." if supply and o.get("composition") else "",
                         "Tax is paid by us under reverse charge." if d.get("rcm") and buy else "") if y] if not buy or d.get("cnotes") or d.get("rcm") else []
    out = {"b": "paper", "ribbon": f"Overdue" if s == "Overdue" else s, "logo": o.get("logo") or "", "mark": "".join(w[0] for w in (o.get("short") or o.get("name") or "").split()[:2]), "org": o.get("name"), "orglines": org_lines(b), "title": head, "number": x.number,
           "due": ["Balance Due", cur(balance(x), x.currency)] if x.kind in ("invoice", "bill") and live(x) else None, "left": [r for r in left if r[1]], "right": [r for r in right if r[1]], "who": who, "cols": cols, "rows": rows,
           "words": ("" if x.currency != "INR" else "Indian Rupee ") + (f"{x.currency} " if x.currency != "INR" else "") + words(shown), "totals": tot, "notes": notes, "terms": d.get("tc") or "", "sign": tpl.get("sign") or "Authorised Signature" if not buy or x.kind == "purchaseorder" else ""}
    if not buy and x.kind in ("invoice", "retainer", "quote", "salesorder") and "Bank details" not in off:
        out["bank"] = bank_of(b)
    if x.kind in ("invoice", "retainer") and b.setting("upi") and live(x) and balance(x) > 0 and x.currency == "INR" and "UPI QR code" not in off:
        from .qr import rows_of
        out["qr"] = {"rows": rows_of(upi(b, x)), "text": f"UPI: {b.setting('upi')}"}
    if x.kind == "invoice" and pref(b, "receipts_on_invoice"):
        out["papers"] = receipts_of(b, d)
    if "Tax summary by HSN" not in off and x.kind in OWN_LOOK:
        out["hsn"] = _by_hsn(b, d, t, inter)
    return styled(b, x, out, tpl, d) if x.kind in OWN_LOOK else out


def receipts_of(b: Books, d: dict) -> list[dict]:
    """The receipts of the expenses that this invoice charges on."""
    keys = {str(l.get("src") or "").rpartition(":")[0] for l in d["lines"] if l.get("src")}
    return [{"key": p.key, "name": p.name, "show": "image" if p.name.lower().rsplit(".", 1)[-1] in ("png", "jpg", "jpeg") else "file"} for p in Paper.objects.filter(book=b.book, document__key__in=keys, document__kind__in=("expense", "bill")).exclude(file="").order_by("id")]


def upi(b: Books, x: Document) -> str:
    from urllib.parse import quote
    return f"upi://pay?pa={quote(b.setting('upi'))}&pn={quote((b.book.org.get('short') or b.book.org['name'])[:40])}&am={balance(x):.2f}&cu=INR&tn={quote(x.number)}"


def _by_hsn(b, d, t, inter) -> dict:
    got: dict = {}
    for l, y in zip(d["lines"], t.lines):
        i = b.items.get(l.get("item"))
        r = got.setdefault((l.get("hsn") or (i.hsn if i else ""), D(l.get("gst"))), [ZERO] * 4)
        for n, v in enumerate((y.net, y.c, y.s, y.i)):
            r[n] += v
    return table(["HSN/SAC", ("Rate", "r"), ("Taxable Amount", "r"), *([("IGST", "r")] if inter else [("CGST", "r"), ("SGST", "r")]), ("Total Tax", "r")],
                 [[h, f"{num(g)}%", fm(v[0]), *([fm(v[3])] if inter else [fm(v[1]), fm(v[2])]), fm(v[1] + v[2] + v[3])] for (h, g), v in got.items()])


def voucher(b: Books, x: Document) -> dict:
    """A receipt or a payment as a paper."""
    d, R = b.as_dict(x), x.kind == "receipt"
    c, s = b.party_of[x.party_id], state(x, b.today)
    ch = d.get("cheque") or {}
    left = [["Payment Date", date(x.date)], ["Payment#", x.number], ["Payment Mode", d.get("mode")], ["Cheque", f"{ch.get('no') or '-'}, {date(ch.get('date'))}" + (f", {ch['bank']}" if ch.get("bank") else "") + f" ({lists.cheque_state(b, x)})" if ch else ""],
            ["Deposit To" if R else "Paid Through", b.accounts[d.get("to") or d.get("via")].name if (d.get("to") or d.get("via")) in b.accounts else ""], ["Reference#", d.get("ref")], ["Bank Charges", fm(d["chg"]) if D(d.get("chg")) else ""]]
    if D(d.get("adv")):
        g = D(d["adv"])
        left += [["GST on the advance", f"{num(g)}%, {fm(r2(x.total * g / (100 + g)))}"], ["For", d.get("advFor")]]
    if d.get("tds"):
        left.append(["TDS", f"{d['tds'].get('code')} at {num(d['tds'].get('rate'))}%: {fm(d['tds'].get('amt'))}"])
    out = {"b": "paper", "ribbon": s, "org": b.book.org.get("name"), "orglines": org_lines(b), "title": ("RECEIPT VOUCHER" if d.get("adv") else "PAYMENT RECEIPT") if R else "PAYMENT VOUCHER", "number": x.number, "left": [r for r in left if r[1]], "right": [], "box": [f"Amount {'Received' if R else 'Paid'}", cur(x.total, x.currency)],
           "who": [{"t": "Received From" if R else "Paid To", "name": c.company or c.name, "lines": [y for y in (f"GSTIN {c.gstin}" if c.gstin else "",) if y]}], "words": words(x.total), "notes": [d["notes"]] if d.get("notes") else [], "sign": "Authorised Signature"}
    rows = []
    for y in d["alloc"]:
        i = b.document(y["to"])
        rows.append({"v": [i.number, date(i.date), cur(i.total, i.currency), *([fm(y.get("tds") or 0)] if R else []), cur(y["amt"], x.currency)], "go": f"{PG.get(i.kind, '')}/{i.key}" if i.kind in PG else ""})
    if rows:
        out.update(tabletitle="Payment for", cols=[{"c": ("Invoice" if R else "Bill") + " Number"}, {"c": "Date"}, {"c": "Amount", "r": 1}, *([{"c": "TDS", "r": 1}] if R else []), {"c": "Payment", "r": 1}], rows=rows)
    left_ = balance(x)
    if left_ > 0:
        out["notes"] = out["notes"] + [f"{'Advance. ' if not rows else ''}Unused: {cur(left_, x.currency)}"]
    return out


def journal_paper(b: Books, x: Document) -> dict:
    d = b.as_dict(x)
    dr, cr = (sum((D(l[k]) for l in d["lines"]), ZERO) for k in ("dr", "cr"))
    return {"b": "paper", "ribbon": x.status, "org": b.book.org.get("name"), "orglines": [d.get("notes") or ""], "title": (d.get("vt") or "Journal").upper(), "number": x.number, "left": [r for r in (["Date", date(x.date)], ["Journal#", x.number], ["Amount", rs(dr)], ["Reference#", d.get("ref")], ["Cost Centre", x.cost_centre]) if r[1]], "right": [], "who": [],
            "cols": [{"c": "Account"}, {"c": "Contact"}, {"c": "Cost Centre"}, {"c": "Description"}, {"c": "Debits", "r": 1}, {"c": "Credits", "r": 1}],
            "rows": [{"v": [b.accounts[l["acc"]].name, b.parties[l["party"]].name if l.get("party") else "", l.get("cc") or "", l.get("desc") or "", fm(l["dr"], ""), fm(l["cr"], "")]} for l in d["lines"] if l.get("acc")] + [{"sum": 1, "v": ["Total", "", "", "", fm(dr), fm(cr)]}], "notes": [], "sign": ""}


def settled(b: Books, x: Document) -> dict:
    """What paid or reduced this document."""
    rows = []
    for g in Allocation.objects.filter(Q(target=x) | Q(source=x, via__kind__in=("apply", "refund"))).select_related("via", "source", "target").order_by("date", "id"):
        v = g.via
        if not live(v):
            continue
        of = g.source if v.kind == "apply" else v
        rows.append({"go": f"{PG[of.kind]}/{of.key}" if of.kind in PG else "", "v": [date(g.date), NAME.get(of.kind, of.kind) + (" applied" if v.kind == "apply" else ""), of.number, (of.data.get("mode") or "") + (" Bounced" if v.data.get("bounced") else ""), fm(g.tds, ""), fm(g.amount)],
                     "undo": {"do": "Take off", "key": v.key if v.kind == "apply" else f"{v.key}|{x.key}"} if not v.data.get("bounced") else None})
    if x.data.get("wo"):
        rows.append({"v": [date(x.data["wo"]["date"]), "Write Off", "", x.data["wo"].get("reason") or "", "", fm(x.data["wo"]["amt"])]})
    return table(["Date", "Type", "Number", "Mode", ("TDS", "r"), ("Amount", "r")], rows) if rows else note("No payment or credit yet.")


def children(b: Books, page: str, x: Document, tab: str) -> dict:
    """The documents that were made from this one."""
    keys = {k for k in [x.data.get("made")] if k}
    q = Document.objects.filter(book=b.book).filter(Q(data__src=x.key) | Q(key__in=keys) | Q(lines__data__src__startswith=x.key + ":")).distinct().order_by("-date", "-id")
    want = {"Invoices": ("invoice",), "Child invoices": ("invoice",), "Bills": ("bill",), "Child bills": ("bill",), "Child expenses": ("expense",)}.get(tab)
    if tab == "Receives":
        rows = [[date(r["date"]), b.items[r["item"]].name if r.get("item") in b.items else r.get("text") or "", num(r["qty"]), r.get("by") or ""] for r in x.data.get("receives") or []]
        return table(["Date", "Item", ("Quantity", "r"), "Received by"], rows) if rows else note("Goods were received." if D(x.data.get("rec")) else "Nothing was received yet. Use More, Receive goods.")
    rows = [{"go": f"{PG[d.kind]}/{d.key}", "v": [date(d.date), d.number, b.party_of[d.party_id].name if d.party_id else "", state(d, b.today), cur(d.total, d.currency)]} for d in q if not want or d.kind in want]
    made = x.data.get("before")
    return table(["Date", "Number", "Contact", "Status", ("Amount", "r")], rows, note=made or "") if rows else note(made or "No document was made from this one yet.")


# fields that stand under another name in the columns of the list already
TWICE = {"itemgroups": {"Item Group Name", "Attribute", "Options"}, "composite": {"Selling Price"}, "timesheet": {"Project Name", "Task Name", "Time Spent", "Billable"}, "projects": {"Customer Name"}}


def _plain(b: Books, a: Access, page: str, x) -> list[dict]:
    """Overview of a page without a paper: the columns of its list, then its lines."""
    r = next((y for y in lists.rows_of(b, page, a, only={x.key}) if y.id == x.key), None)
    text = lambda c: c.get("t", "") if isinstance(c, dict) else c  # noqa: E731
    cells = {k: text(c) for k, c in (r.cells.items() if r and isinstance(r.cells, dict) else [])}
    out, v = [], (x.data.get("v") or {})
    rows = list(cells.items())
    have = {k for k, _ in rows} | TWICE.get(page, set())
    from .forms import custom_fields, fields_of, hidden
    fields = {f["l"] for f in fields_of(page) + custom_fields(b, page) if not hidden(b, a, {"v": v, "page": page, "x": {}, "g": {}}, f)}
    for k, y in v.items():
        if k in fields and k not in have and not isinstance(y, (list, dict)) and y not in ("", None, False):
            rows.append((k, "Yes" if y is True else said(b, k, y)))
    out.append(facts(rows))
    if page in TY:
        d = b.as_dict(x)
        t = calc(d)
        if d["lines"]:
            if page == "adjust":
                worth = {m["line"]: m["v"] for m in _moves_of(x)}
                cost = a.may("See cost price and profit")
                out.append(table(["Item", ("Quantity Adjusted", "r"), ("Value", "r")], [[b.items[l["item"]].name, num(l["qty"]), fm(worth.get(n) or l.get("value") or 0) if cost else ""] for n, l in enumerate(d["lines"])]))
            else:
                out.append(table(["Item or account", ("Quantity", "r"), ("Rate", "r"), "Tax", ("Amount", "r")], [[b.items[l["item"]].name if l.get("item") else b.accounts[l["acc"]].name if l.get("acc") else l.get("desc") or "", num(l["qty"]), fm(l["rate"]), "" if l.get("gst") in (None, "") else f"GST{num(l['gst'])}", fm(y.net)] for l, y in zip(d["lines"], t.lines)]
                                 + ([{"sum": 1, "v": ["Total with tax", "", "", "", cur(t.total, x.currency)]}] if x.kind != "boe" else [])))
        return out
    data = x.data
    own = {"itemgroups": lambda: groups.blocks(b, a, x), "composite": lambda: groups.blocks(b, a, x), "transfers": lambda: godowns.blocks(b, x), "projects": lambda: [] if data.get("table") else projects.blocks(b, x)}.get(page)
    if own and (made := own()):
        return out + made
    for t in ("table",):
        rows = data.get(t)
        if rows and isinstance(rows[0], list) and all(isinstance(c, str) for c in rows[0]):
            out.append(table([(c, "r") if n > 1 else c for n, c in enumerate(rows[0])], [[str(y) for y in r] for r in rows[1:]]))
    for name, rows in (data.get("tables") or {}).items():
        from .forms import grid_columns
        cols = grid_columns({"v": v}, {"l": {"Amounts": "One line for each account", "Rates": "Table of items: item, Sales Rate, Custom Rate"}.get(name, name), "k": "table"})
        out.append(table([(c["c"], "r") if c["k"] == "num" else c["c"] for c in cols], [[said(b, c["k"], y) if c["k"] != "num" else num(y) if y not in ("", None) else "" for c, y in zip(cols, r)] for r in rows], title="" if name in ("Amounts", "Rates", "Items") else name))
    if page == "budgets" and data.get("lines") and not data.get("tables"):
        out.append(table(["Account", ("For each month", "r")], [[b.accounts[r[0]].name, fm(r[1])] for r in data["lines"] if r[0] in b.accounts]))
    return out


def _moves_of(x):
    from django.db.models import Sum
    from .models import StockMove
    return StockMove.objects.filter(document=x).values("line").annotate(v=Sum("value"))


def said(b: Books, name: str, v) -> str:
    """A stored key as text: accounts, parties and items are kept by their key."""
    v = str(v)
    if v in b.accounts and re.search("Account|Through|Deposit|account", name):
        return b.accounts[v].name
    if v in b.parties and re.search("Customer|Vendor|party", name):
        return b.parties[v].name
    if v in b.items and re.search("[Ii]tem", name):
        return b.items[v].name
    if "Tax Rate" in name:
        return f"GST{v}"
    if re.search("Supply|State$", name):
        return state_name(v)
    if re.fullmatch(r"\d{4}-\d\d-\d\d", v):
        return date(v)
    return v


# ------------------------------------------------ parties, items, accounts, assets, projects

def _party(b: Books, a: Access, page: str, x, tab: str) -> list[dict]:
    cust = page == "customers"
    if tab == "Mails":
        rows = Sent.objects.filter(book=b.book).filter(Q(page=page, key=x.key) | Q(key__in=Document.objects.filter(book=b.book, party=x).values("key"))).order_by("-id")
        return [table(["Date", "To", "Subject", "State"], [[date(r.created_at.date()), r.to, r.subject, "Sent" if r.sent_at else r.state] for r in rows])] if rows else [note("No mail was prepared for this contact yet.")]
    if tab == "Transactions":
        out = []
        for p in ("invoices", "receipts", "quotes", "salesorders", "challans", "creditnotes") if cust else ("bills", "payments", "expenses", "purchaseorders", "vendorcredits"):
            if not a.on(p) or not a.can(p):
                continue
            z = page_spec(p)
            keys = set(Document.objects.filter(book=b.book, kind=TY[p], party=x).values_list("key", flat=True))
            rows = lists.rows_of(b, p, a, only=keys) if keys else []
            cols = [c for c in z["cols"] if c not in ("Customer Name", "Vendor Name")][:7]
            out.append(table([(c, "r") if c in RIGHT else c for c in cols], [{"go": f"{p}/{r.id}", "v": [r.cells.get(c, "") for c in cols]} for r in rows], title=z["title"], new=f"{p}/new?party={x.key}" if a.can(p, "c") else "", empty="None"))
        return out
    if tab == "Statement":
        return [statement(b, x)]
    due, free = lists.owed(b)
    late = sum((balance(d) * d.fx for d in Document.objects.filter(book=b.book, party=x, due__lt=b.today, kind__in=("invoice", "opinv") if cust else ("bill", "opbill")) if balance(d) > 0), ZERO)
    m, v = x.data.get("msme") or {}, x.data.get("v") or {}
    link = b.parties.get(x.data.get("link"))
    left = [["Contact", x.data.get("contact") or " ".join(y for y in (v.get("First Name"), v.get("Last Name")) if y)], ["Email Address", x.data.get("email")], ["Phone", x.data.get("phone")], ["GST Treatment", x.treatment], ["GSTIN", x.gstin], ["PAN", x.pan], ["TAN", x.data.get("tan")], ["Place of Supply" if cust else "Source of Supply", state_name(x.state)],
            ["Payment Terms", x.terms], ["Currency", x.currency], ["Deducts TDS" if cust else "TDS", tds_text(x.data.get("tds"))], ["MSME", ", ".join(y for y in (m.get("type"), m.get("udyam"), f"{m['days']} days" if m.get("days") else "") if y)], ["Credit Limit", rs(x.data["limit"]) if D(x.data.get("limit")) else ""], ["Portal", ("Enabled" if x.data.get("portal") else "Disabled") if cust else ""],
            ["Linked with", link.name if link else ""], ["Billing Address", v.get("Billing Address") or x.data.get("addr")]]
    if not cust:
        full = a.may("See full bank account numbers")
        for t, rows in (x.data.get("tables") or {}).items():
            if t.startswith("Account Holder"):
                for r in rows:
                    left.append(["Bank account", ", ".join((secret.full(c) if full else secret.masked(c)) if str(c).startswith(secret.MARK) else str(c) for c in r if c)])
    last = Document.objects.filter(book=b.book, party=x, kind__in=[k for k in NAME if k in PG]).order_by("-date", "-id")[:7]
    right = [{"b": "figures", "rows": [[f"Outstanding {'Receivables' if cust else 'Payables'}", rs(due[x.pk])], ["of this overdue", rs(late), "red"], ["Unused Credits", rs(free[x.pk])]]}]
    if link:
        net = due[x.pk] - free[x.pk] - (due[link.pk] - free[link.pk])
        right.append(note(f"Together with {link.name}: {rs(abs(net))} {('to receive' if (net > 0) == cust else 'to pay')}."))
    right.append(table(["Date", "Type", "Number", ("Amount", "r")], [{"go": f"{PG[d.kind]}/{d.key}", "v": [date(d.date), NAME[d.kind], d.number, cur(d.total, d.currency)]} for d in last], title="Last entries", empty="No entry yet"))
    return [{"b": "cards", "items": [{"span": 4, "title": x.name, "blocks": [facts(left)]}, {"span": 8, "title": "Receivables" if cust else "Payables", "small": f"Payment due period: {x.terms}", "blocks": right}]}]


RIGHT = lists.RIGHT


def statement(b: Books, x, start: dt.date | None = None, to: dt.date | None = None) -> dict:
    """Statement of account from the ledger."""
    cust, start, to = x.kind == "c", start or b.book.start, to or b.today
    s = 1 if cust else -1
    lines = list(EntryLine.objects.filter(entry__live=True, party=x, account=b.acc("ar" if cust else "ap"), date__lte=to).select_related("entry", "entry__document").order_by("date", "id"))
    run = sum((s * (l.debit - l.credit) for l in lines if l.date < start), ZERO)
    opened, more_, less, rows = run, ZERO, ZERO, []
    for l in lines:
        if l.date < start:
            continue
        v = s * (l.debit - l.credit)
        more_, less, run = more_ + max(v, ZERO), less + max(-v, ZERO), run + v
        d = l.entry.document
        rows.append({"go": f"{PG[d.kind]}/{d.key}" if d and d.kind in PG else "", "v": [date(l.date), l.entry.type, l.entry.number or l.ref, fm(v) if v > 0 else "", fm(-v) if v < 0 else "", fm(run)]})
    return {"b": "paper", "org": b.book.org.get("name"), "orglines": org_lines(b), "title": "Statement of Accounts", "number": f"{date(start)} To {date(to)}", "left": [], "right": [], "who": [{"t": "To", "name": x.company or x.name, "lines": [x.gstin] if x.gstin else []}],
            "sums": [["Opening Balance", fm(opened)], ["Invoiced Amount" if cust else "Billed Amount", fm(more_)], ["Amount Received and credits" if cust else "Amount Paid and credits", fm(less)], ["Balance Due", fm(run), "b"]],
            "cols": [{"c": "Date"}, {"c": "Transactions"}, {"c": "Details"}, {"c": "Invoiced" if cust else "Billed", "r": 1}, {"c": "Received" if cust else "Paid", "r": 1}, {"c": "Balance", "r": 1}],
            "rows": [{"v": [date(start), "Opening Balance", "", "", "", fm(opened)]}, *rows], "notes": [], "statement": x.key}


def _item(b: Books, a: Access, i, tab: str) -> list[dict]:
    kinds = {"Purchases": ("bill", "vendorcredit", "purchaseorder"), "Adjustments": ("adjust",), "Transactions": None}
    cost = a.may("See cost price and profit")
    if tab in kinds:
        q = i.lines.filter(document__book=b.book).select_related("document").order_by("-document__date", "-document_id")
        if kinds[tab]:
            q = q.filter(document__kind__in=kinds[tab])
        rows = [{"go": f"{PG[l.document.kind]}/{l.document.key}", "v": [date(l.document.date), page_spec(PG[l.document.kind])["one"], l.document.number, b.party_of[l.document.party_id].name if l.document.party_id else "", num(l.qty), fm(l.rate) if cost or l.document.kind not in ("bill", "vendorcredit", "purchaseorder", "adjust") else "", state(l.document, b.today)]}
                for l in q[:300] if l.document.kind in PG]
        return [table(["Date", "Type", "Number", "Party", ("Quantity", "r"), ("Price", "r"), "Status"], rows)] if rows else [note("None")]
    from django.db.models import Sum
    open_ = lambda kind, part: max(sum((l.qty * (1 - D(l.document.data.get(part))) for l in i.lines.filter(document__kind=kind, document__status="Open").select_related("document")), ZERO), ZERO)  # noqa: E731
    so, po, (q, v) = open_("salesorder", "ship2"), open_("purchaseorder", "rec"), stock.on_hand(b).get(i.pk, (ZERO, ZERO))
    left = [facts([["Item Type", i.kind + (", stock is tracked" if i.track else "")], ["SKU", i.sku], ["Unit", i.unit], ["HSN Code / SAC", i.hsn], ["Tax Preference", f"Non-Taxable, {i.data.get('exempt') or 'Exempt'}" if i.gst is None else "Taxable"],
                   *([] if i.gst is None else [["Intra State Tax Rate", f"GST{num(i.gst)}"], ["Inter State Tax Rate", f"IGST{num(i.gst)}"]]), ["Inventory Valuation Method", next((o for o in ("FIFO (First In First Out)", "WAC (Weighted Average Cost)") if o.startswith(stock.method(b, i))), "") if i.track else ""]]),
            facts([["Selling Price", rs(i.rate)], ["Sales Account", i.income.name if i.income else ""], ["Description", i.data.get("desc")]], "Sales Information"),
            facts([["Cost Price", rs(i.cost) if cost else ""], ["Purchase Account", i.expense.name if i.expense else ""], ["Preferred Vendor", b.party_of[i.vendor_id].name if i.vendor_id else ""], ["Description", i.data.get("pdesc")]], "Purchase Information")]
    items = [{"span": 6, "title": "", "blocks": left}]
    if i.track:
        right = [facts([["Opening Stock", f"{num(i.open_qty)}" + (f" at {fm(i.open_rate)}" if cost else "")], ["Stock on Hand", num(q)], ["Value", rs(v) if cost else ""], ["Committed Stock", num(so)], ["Available for Sale", num(q - so)], ["To be Received", num(po)], ["Reorder Point", num(i.reorder) if i.reorder is not None else ""]], "Stock")]
        if cost and stock.method(b, i) == "FIFO":
            right.append(table(["Date in", "From", ("Left", "r"), ("Rate", "r"), ("Value", "r")], [[date(l.date), l.document.number if l.document_id else "Opening stock", num(l.left), fm(l.rate), fm(l.left * l.rate)] for l in ItemLot.objects.filter(item=i, left__gt=0).select_related("document")], title="FIFO lots still in stock", empty="No stock"))
        items.append({"span": 6, "title": "", "blocks": right + godowns.of_item(b, i)})
    return [{"b": "cards", "items": items}]


def ledger_tab(b: Books, x) -> list[dict]:
    from .ledger import balances
    lines = list(EntryLine.objects.filter(entry__live=True, account=x, date__gte=year_of(b.today), date__lte=b.today).select_related("entry", "entry__document").order_by("-date", "-id")[:200])
    rows = [{"go": f"{PG[l.entry.document.kind]}/{l.entry.document.key}" if l.entry.document and l.entry.document.kind in PG else "", "v": [date(l.date), b.party_of[l.party_id].name if l.party_id else l.note or l.entry.text[:60], l.entry.type, l.entry.number, fm(l.debit, ""), fm(l.credit, "")]} for l in lines]
    return [facts([["Account Type", x.type], ["Account Code", x.code], ["Statement line", lists.line_name(x.line)], ["Parent Account", b.account_of[x.parent_id].name if x.parent_id else ""], ["Description", x.data.get("desc")], ["Bank account", secret.masked(x.data.get("acno"))], ["IFSC", x.data.get("ifsc")]]),
            {"b": "figures", "rows": [["Closing Balance", drcr(balances(b, b.today).get(x.key, ZERO))]], "go": f"reports/acctx?acc={x.key}", "text": "Open the ledger"},
            table(["Date", "Transaction Details", "Type", "Number", ("Debit", "r"), ("Credit", "r")], rows, title="Latest entries of this year", empty="No entry in this year")]


def _asset(b: Books, x, tab: str) -> list[dict]:
    how, percent, freq, comp = assets.method(x)
    if tab == "Journal":
        rows = []
        for r in AssetRun.objects.filter(asset=x).select_related("document").order_by("date"):
            rows += [{"go": f"journals/{r.document.key}", "v": [date(r.date), r.document.number, "Depreciation Expense" if x.expense is None else x.expense.name, fm(r.amount), ""]}, ["", "", x.accumulated.name, "", fm(r.amount)]]
        if not rows:  # journals from before the runs were written down
            for d in Document.objects.filter(book=b.book, kind="journal", data__has_key="dep").exclude(status="Void").order_by("date"):
                y = dt.date.fromisoformat(str(d.data["dep"])[:7] + "-01")
                v = assets.between(x, y, assets.month_end(y))
                if v:
                    rows += [{"go": f"journals/{d.key}", "v": [date(d.date), d.number, b.acc("dep").name, fm(v), ""]}, ["", "", x.accumulated.name, "", fm(v)]]
        return [table(["Date", "Journal#", "Account", ("Debit", "r"), ("Credit", "r")], rows, empty="Nothing is booked yet. Use Run depreciation in the menu of the list.")]
    if tab == "Depreciation":
        return [table(["Year", ("Opening value", "r"), ("Depreciation", "r"), ("Accumulated", "r"), ("Closing value", "r"), "State"], [[y["year"], fm(y["op"]), fm(y["dep"]), fm(y["acc"]), fm(y["cl"]), y["state"] if y["state"] != "Partly booked" else f"Booked up to {date(b.today)}"] for y in assets.years(x, b.today)],
                      note=f"Income tax depreciation is worked out beside it, by block: {x.data.get('block') or 'not chosen'}.")]
    done = assets.depreciated(x, b.today)
    bill = b.document(x.data.get("bill"))
    return [facts([["Fixed Asset Type", x.type.name if x.type else ""], ["Purchase Date", date(x.data.get("bought") or x.date)], ["Depreciation Start Date", date(x.date)], ["Purchase Price", rs(x.cost)], ["Disposal Value", rs(x.residual)], ["Depreciation Method", how if "Depreciation" in how else f"{how} Depreciation"], ["Percentage", f"{num(percent)}%" if percent else ""], ["Asset Life (in months)", x.life],
                   ["Depreciation Frequency", freq], ["Computation Type", comp], ["Accumulated Depreciation", rs(done)], ["Current Value", rs(ZERO if x.data.get("gone") else x.cost - done)], ["Fixed Asset Account", x.account.name], ["Depreciation Account", x.accumulated.name], ["Income tax block", x.data.get("block")], ["Bill", bill.number if bill else "Before the books started" if x.date < b.book.start else ""],
                   ["Gone on", date(x.data.get("gone"))], ["Reason", x.data.get("why")]])]


def _project(b: Books, x, tab: str) -> list[dict]:
    if tab == "Timesheet":
        rows = [{"go": f"timesheet/{t.key}", "v": [date(t.date), t.data.get("Task"), t.data.get("User"), t.data.get("Time"), t.status, t.data.get("Notes") or ""]} for t in Simple.objects.filter(book=b.book, page="timesheet").order_by("-date", "-id") if t.data.get("Project") == x.name]
        return [table(["Date", "Task", "User", "Time", "Status", "Notes"], rows, empty="No time is logged yet.")]
    kinds = ("bill", "expense") if tab.startswith("Bills") else ("quote", "invoice", "retainer", "receipt", "creditnote")
    rows = [{"go": f"{PG[d.kind]}/{d.key}", "v": [date(d.date), NAME.get(d.kind) or page_spec(PG[d.kind])["one"], d.number, b.party_of[d.party_id].name if d.party_id else "", state(d, b.today), cur(d.total, d.currency)]}
            for d in Document.objects.filter(book=b.book, kind__in=kinds).filter(Q(data__proj=x.name) | Q(data__proj=x.key) | Q(**{"data__v__Project Name": x.name}) | Q(data__v__Projects=x.name)).order_by("-date", "-id")]
    return [table(["Date", "Type", "Number", "Contact", "Status", ("Amount", "r")], rows, empty="None yet.")]


__all__ = ["body", "options", "paper", "part_of", "statement", "table", "view", "voucher", "BankMatch"]
