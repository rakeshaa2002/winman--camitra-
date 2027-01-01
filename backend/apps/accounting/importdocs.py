"""The papers and entries of an import (imports.py): the lines of a file as the state of the form of their page."""
from __future__ import annotations

import re
from decimal import Decimal

from . import forms
from .books import day
from .forms import ITEMS, MONEY_PAGES, RCM, SALE, stop
from .models import Document
from .spec import options
from .sums import D
from .text import num

SAME_NAME = ("Due Date", "Expiry Date", "Expected Shipment Date", "Delivery Date", "Order Number", "Reference#", "Invoice Type", "Challan Type", "Salesperson", "Reason", "Place of Supply", "Source of Supply", "Profile Name", "Repeat Every",
             "Start On", "Ends On", "HSN / SAC", "GST Treatment", "Port Code", "Invoice#", "Notes", "Description", "Payment Mode", "Eligibility for ITC")
DRAFT = re.compile(r"draft|pending|void|cancel", re.I)


def text(x) -> str:
    return "" if x is None else num(x) if isinstance(x, Decimal) else str(x)


def fill(run, unit) -> tuple[dict, bool, str]:
    """(the form, whether it is a draft, a few words that name it)"""
    b, page, r = run.b, run.page, unit[0]
    g = lambda label, x=r: run.get(x, label) if run.has(label) else None  # noqa: E731
    s = run.start(page)
    v, pl, dl, said = s["v"], forms.party_label(page), forms.date_label(page), ""
    s["lines"] = []
    if dl:
        v[dl] = str(g("Date"))
    who = g("Vendor") if page in ("expenses", "recexpenses") else g(pl)
    if who and page != "journals":
        v[pl], said = who, b.parties[who].name
        forms.pick_party(b, run.a, s)
        v.pop(RCM, None)  # what is usual for the party is not what was done then: the file says it
        v["TDS"] = s["x"]["tds"] = s["x"]["tdsr"] = ""
    for label in SAME_NAME:
        if run.has(label) and g(label) is not None:
            v[label] = text(g(label))
    status = str(g("Status") or "")
    if re.search(r"void|cancel", status, re.I):
        stop("This one is void in the file. Only what counts is imported.")
    draft = bool(DRAFT.search(status))
    if g("Payment Terms"):
        v["Terms"] = v["Payment Terms"] = g("Payment Terms")
    if g("Due Date"):
        v["Terms"] = v["Payment Terms"] = "Custom" if "Custom" in options("terms") else v.get("Terms")
    elif any(f["l"] == "Due Date" for f in forms.fields_of(page)) and who:
        v["Due Date"] = str(forms.due_for(b, day(v[dl]), v.get("Terms")))
    if g("Cost Centre"):
        v["Cost Centre"] = cost_centre(b, g("Cost Centre"))
    if g("Exchange Rate"):
        v["Exchange Rate"] = num(g("Exchange Rate"))
    elif who and b.parties[who].currency != "INR" and page in (*ITEMS, *MONEY_PAGES) and page not in ("quotes", "salesorders", "purchaseorders", "challans"):
        stop(f"{said} is paid in {b.parties[who].currency}. The column Exchange Rate is needed.") if page in ("invoices", "bills", "creditnotes", "vendorcredits") else None
    if g("Reverse Charge"):
        v[RCM] = True
    if g("TDS Section"):
        from .imports import tds_code
        code = tds_code(g("TDS Section"))
        v["TDS"] = s["x"]["tds"] = code
        s["x"]["tdsr"] = forms.tds_rate(b, code, b.parties.get(who))
    if g("Customer Notes"):
        s["x"]["notes"] = g("Customer Notes")
    for label, tick in (("Goods come back", "Goods come back into the stock"), ("Goods go back", "Goods go back to the vendor")):
        if run.has(label):
            v[tick] = bool(g(label))
    if run.auto and run.has(run.z["key"]) and g(run.z["key"]):  # our own number; the one of the file stays as the reference
        v["Order Number" if page in ("invoices", "vendorcredits") else "Reference#"] = text(g(run.z["key"]))
    if page in MONEY_PAGES:
        said = _money(run, unit, s, g) or said
    elif page == "journals":
        said = _journal(run, unit, s, g)
    elif page in ("expenses", "recexpenses"):
        said = _expense(run, r, s, g) or said
    elif page == "boe":
        said = _boe(run, s, g)
    elif page == "retainers":
        s["lines"] = [{"desc": g("Description", x), "qty": "1", "rate": text(g("Amount", x)), "gst": rate(run, x, s)} for x in unit]
    elif page in ITEMS:
        s["lines"] = [_line(run, x, s) for x in unit]
        if page in ("creditnotes", "vendorcredits"):
            _credit(run, s, g)
    if page.startswith("rec"):
        v["Start On"] = v["Start Date"] = str(g("Start On"))
        v["Never Expires"] = not g("Ends On")
        s["lines"] = s["lines"] or [{}]
    return s, draft, said


def cost_centre(b, name: str) -> str:
    got = next((c for c in b.setting("cost_centres") or [] if c.lower() == name.lower()), None)
    if got is None:
        stop(f"Cost Centre: {name} is not there. Add it in Settings, Cost Centres.")
    return got


def rate(run, r, s, item=None) -> str:
    """The tax of a line: of the file, else of the item. It has to be a rate of that day."""
    on = day(s["v"].get(forms.date_label(s["page"]))) or run.b.today
    n = run.get(r, "Tax Rate %") if run.has("Tax Rate %") else None
    if n is None:
        raw = str(r[1][run.at["Tax Rate %"]]).strip() if run.has("Tax Rate %") else ""
        return "" if raw or item is None or item.gst is None else num(item.gst)
    if num(n) not in forms.gst_rates(on):
        stop(f"Tax Rate %: {num(n)}% was no rate of GST on {on:%d-%b-%Y}")
    return num(n)


def _line(run, r, s) -> dict:
    b, page = run.b, run.page
    g = lambda label: run.get(r, label) if run.has(label) else None  # noqa: E731
    item, acc = b.items.get(g("Item")), g("Account")
    if item is None and acc is None:
        if page in SALE:
            acc = "sales"
        else:
            stop(f"Line {r[0]}: neither an item nor an account")
    price = g("Rate")
    if price is None:
        stop(f"Line {r[0]}: no rate")
    out = {"qty": text(g("Quantity")) if g("Quantity") is not None else "1", "rate": text(price), "gst": rate(run, r, s, item), "desc": g("Description") or "", **({"item": item.key} if item is not None else {"acc": acc})}
    if item is not None and acc and page not in SALE:
        out["acc"] = acc
    hsn = g("HSN/SAC") or (item.hsn if item is not None else "")
    if hsn:
        out["hsn"] = re.sub(r"\s", "", str(hsn))
    if g("Discount %"):
        out["disc"] = text(g("Discount %"))
    if g("Eligibility for ITC"):
        out["itc"] = g("Eligibility for ITC")
    return out


def _credit(run, s, g):
    """A credit note names its invoice, a vendor credit its bill."""
    b, label, kinds = run.b, "Invoice Number" if run.page == "creditnotes" else "Bill Number", ("invoice",) if run.page == "creditnotes" else ("bill",)
    no = g(label)
    if not no:
        return
    who = b.parties[s["v"][forms.party_label(run.page)]]
    doc = Document.objects.filter(book=b.book, kind__in=kinds, number__iexact=no, party=who).exclude(status="Void").first()
    if doc is None:
        old = Document.objects.filter(book=b.book, kind__in=("opinv", "opbill"), number__iexact=no, party=who).exists()
        if old:
            return  # from before the books: the note stands by itself
        stop(f"{label}: {no} of {who.name} is not in the books")
    s["v"]["Invoice#" if run.page == "creditnotes" else "Bill#"] = doc.key


def _money(run, unit, s, g) -> str:
    b, page, v = run.b, run.page, s["v"]
    _, label, where, _ = MONEY_PAGES[page]
    v[label], v[where] = text(g(label)), g(where)
    if g("Bank Charges"):
        v["Bank Charges (if any)"] = text(g("Bank Charges"))
    if g("Notes"):
        v["Notes (Internal use)"] = g("Notes")
    if not g("Payment Mode"):
        v["Payment Mode"] = next((m for m in options("mode") if m.startswith("Cash")), v["Payment Mode"]) if b.accounts[v[where]].type == "Cash" else v["Payment Mode"]
    no_label, kinds = ("Invoice Number", ("invoice", "opinv")) if page == "receipts" else ("Bill Number", ("bill", "opbill"))
    who, left = b.parties[v[forms.party_label(page)]], D(g(label))
    for r in unit:
        x = lambda f: run.get(r, f) if run.has(f) else None  # noqa: B023, E731
        if x(label) is not None and D(x(label)) != D(g(label)):
            stop(f"The lines of this payment say different amounts: {num(g(label))} and {num(x(label))}")
        no = x(no_label)
        if not no:
            continue
        doc = Document.objects.filter(book=b.book, kind__in=kinds, number__iexact=no, party=who).exclude(status="Void").first()
        if doc is None:
            stop(f"{no_label}: {no} of {who.name} is not in the books")
        from .books import balance
        tds = D(x("TDS"))
        amt = D(x("Amount Applied")) if x("Amount Applied") is not None else min(left, balance(doc) - run.used[doc.key] - tds)
        left -= amt
        s["al"][doc.key] = {"amt": num(amt), "tds": num(tds) if tds else ""}
        if tds:
            v["Tax deducted?"] = next((o for o in ("Yes TDS (Income Tax)", "Yes, TDS (Income Tax)")), "")
    s["touched"] = 1
    return who.name


def _expense(run, r, s, g) -> str:
    b, v = run.b, s["v"]
    v["Expense Account"], v["Amount"], v["Paid Through"] = g("Expense Account"), text(g("Amount")), g("Paid Through")
    who = b.parties.get(g("Vendor"))
    if not g("GST Treatment"):
        v["GST Treatment"] = who.treatment if who else "Unregistered Business"
    v["Tax"] = rate(run, r, s) if run.has("Tax Rate %") else ""
    v["Amount Is"] = "Tax Inclusive" if g("Amount includes tax") else "Tax Exclusive"
    if g("Customer Name"):
        v["Customer Name"], v["Billable"] = g("Customer Name"), bool(g("Billable"))
    return b.accounts[v["Expense Account"]].name


def _journal(run, unit, s, g) -> str:
    b, v = run.b, s["v"]
    v["Notes"] = g("Notes") or next((run.get(r, "Notes") for r in unit if run.has("Notes") and run.get(r, "Notes")), "") or "Imported"
    for r in unit:
        x = lambda f: run.get(r, f) if run.has(f) else None  # noqa: B023, E731
        acc, dr, cr = x("Account"), D(x("Debit")), D(x("Credit"))
        if acc is None:
            stop(f"Line {r[0]}: no account")
        if dr < 0:
            dr, cr = cr, -dr
        if cr < 0:
            dr, cr = -cr, dr
        line = {"acc": acc, "dr": num(dr) if dr else "", "cr": num(cr) if cr else "", "desc": x("Description") or ""}
        who = x("Contact")
        if who:
            line["party"] = run.party(who, "v" if acc == "ap" else "c") if acc in ("ar", "ap") else (run._by("c").get(who.lower()) or run._by("v").get(who.lower()) or stop(f"Contact: {who} is not there")).key
        if x("Cost Centre"):
            line["cc"] = cost_centre(b, x("Cost Centre"))
        s["lines"].append(line)
    return str(v["Notes"])[:80]


def _boe(run, s, g) -> str:
    b, v = run.b, s["v"]
    q = Document.objects.filter(book=b.book, kind="bill", number__iexact=g("Bill Number")).exclude(status="Void")
    if g("Vendor Name"):
        q = q.filter(party=b.parties[g("Vendor Name")])
    got = list(q[:2])
    if len(got) != 1:
        stop(f"Bill Number: {g('Bill Number')} " + ("is not in the books" if not got else "is there for two vendors. Fill the column Vendor Name."))
    v["Bill#"], v["Paid Through"], v[forms.party_label("boe")] = got[0].key, g("Paid Through"), b.party_of[got[0].party_id].key
    worth, duty = D(g("Assessable Value")), D(g("Customs Duty"))
    s["g"]["T"] = [["", num(worth), num(duty), num(worth + duty), text(g("IGST Rate %")), text(g("IGST"))]]
    return f"{b.party_of[got[0].party_id].name}, {got[0].number}"

