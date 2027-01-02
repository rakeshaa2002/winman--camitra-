"""
Every form (brief, C6 to C9). What fields there are, in which order, and what the lists offer comes from the spec; this file says
what fills itself, what is checked, and what is saved.

The browser keeps a state and sends it after each change; the answer is the state with everything that followed from the change, and
a drawing of the form with live totals. Nothing is worked out in the browser.

  state: page · key of the record that is changed · from/inv/bulk/retail/adv/scan as in the address · v values by the label of the
  field · lines · al what is applied to open bills {key: {amt, tds}} · x discount, shipping, adjustment, TDS, notes, payment · g the
  small tables by their label · tab · touched
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import InvalidOperation

from django.db.models import Q

from apps.core.exceptions import BusinessRuleError
from apps.gst import rules as gst_rules

from . import godowns, groups, links, lists, projects, stock, store
from .access import Access
from .assets import month_end
from .books import Books, balance, day, live
from .lists import TY, state_name, tds_section, tds_text
from .models import Asset, Document, ItemLot, Simple
from .prefs import pref
from .spec import options, page as page_spec, spec
from .sums import D, ZERO, calc, r0, r2
from .text import cur, date, fm, num, read_date, rs

SALE = {"invoices", "quotes", "salesorders", "challans", "creditnotes", "recinvoices", "retainers"}
BUY = {"bills", "purchaseorders", "vendorcredits", "recbills", "expenses", "recexpenses"}
ITEMS = {"invoices", "quotes", "salesorders", "challans", "creditnotes", "recinvoices", "bills", "purchaseorders", "vendorcredits", "recbills"}
MONEY_PAGES = {"receipts": ("Customer Name", "Amount Received", "Deposit To", ("invoice", "opinv")), "payments": ("Vendor Name", "Payment Made", "Paid Through", ("bill", "opbill"))}
RCM = "Is this transaction applicable for reverse charge?"
OPEN_STATE = {"quotes": "Sent", "salesorders": "Open", "challans": "Open", "purchaseorders": "Open", "recinvoices": "Active", "recbills": "Active", "recexpenses": "Active", "retainers": "Sent", "invoices": "Sent",
              "journals": "Published", "adjust": "Adjusted", "receipts": "Paid", "payments": "Paid", "boe": "Paid", "eway": "Not Generated"}
TABLE_TEXT = re.compile(r"^(Salutation, First|Account Holder|User, Email|Task Name, D|Item Name, SKU|Table of items|One line for each account|Date\*, Expense Account)")
NO_TABLE_TABS = {"Invoices", "Child invoices", "Child expenses", "Child bills", "Receives", "Bills"}
SHOWN_HELP = re.compile(r"^(at most|typed first|HH:MM|residual|depreciation starts|warning when|shown as|only for persons|our debit|15 char|12 digits|13 digits|one or more|an open bill|for example|Markup|search by name|bill by bill|next number|with a percentage|empty:|every item)")


class Ask(Exception):
    """Not saved yet: a question, a reason or a hint has to be answered first. The answer goes to the browser as it is."""

    def __init__(self, **answer):
        super().__init__(answer.get("text") or "")
        self.answer = answer


def stop(text: str, field: str = "", code="invalid"):
    raise BusinessRuleError(text, code=code, details={"field": field} if field else {})


# ------------------------------------------------ the fields

def parse(raw: str) -> list[dict]:
    """One line of the spec: "Label* | kind argument | source | note". A line with several names is several fields."""
    parts = [x.strip() for x in raw.split("|")]
    label, kind, note = parts[0], (parts[1] if len(parts) > 1 else "text"), " | ".join(parts[3:])
    k, _, arg = kind.partition(" ")
    if k == "text" and TABLE_TEXT.match(label):
        k = "table"
    names = [label]
    if k in ("text", "list", "show") and ", " in label and arg != "addr" and "(" not in label:
        names = label.split(", ")
    return [{"l": n.replace("*", "").strip(), "k": k, "a": arg, "must": n.endswith("*") or (k not in ("table",) and label.endswith("*") and len(names) == 1), "note": note} for n in names]


def sections(page: str, tab: int = 0) -> list[tuple[str, list[dict]]]:
    z = page_spec(page)
    tabs, out, seen, more = z.get("tabsForm"), [], set(), spec("formMore").get(page) or {}
    for head, rows in z["form"]:
        if page == "assets" and head == "New Asset Type":
            continue
        if page == "expenses" and ((head != tabs[tab]) if tab else bool(head)):
            continue
        if page != "expenses" and tabs and head and not head.startswith(tabs[tab]):
            continue
        fields = []
        for raw in [y for raw in rows for y in (raw, *more.get(raw.partition("|")[0].strip(), []))]:
            for f in parse(raw):
                name = f["l"]
                if name in seen and page == "items":  # Account and Description stand twice
                    f["l"], f["show"] = name + " 2", name
                seen.add(name)
                fields.append(f)
        out.append((head, fields))
    if page == "expenses" and tab == 1:
        out = [("", [{"l": l, "k": k, "a": a, "must": m, "note": n} for l, k, a, m, n in (
            ("Date", "date", "", True, ""), ("Employee", "text", "", True, ""), ("Calculate mileage using", "seg", "Distance travelled, Odometer reading", False, ""), ("Distance", "num", "", True, "kilometres"),
            ("Odometer start", "num", "", True, ""), ("Odometer end", "num", "", True, ""), ("Rate for each km", "money", "", True, ""), ("Amount", "show", "", False, ""), ("Paid Through", "account", "bank", True, ""),
            ("Vendor", "party", "vendor", False, ""), ("Notes", "area", "", False, ""), ("Customer Name", "party", "customer", False, ""), ("Cost Centre", "tags", "", False, ""))])]
    if page == "expenses" and tab == 2:
        out = []
    return out


def fields_of(page: str, tab: int = 0) -> list[dict]:
    return [f for _, rows in sections(page, tab) for f in rows]


def custom_fields(b: Books, page: str) -> list[dict]:
    kinds = {"Text Box (Multi-line)": "area", "Number": "num", "Decimal": "num", "Amount": "money", "Percent": "num", "Date": "date", "Check Box": "tick", "Dropdown": "choice"}
    return [{"l": c["name"], "k": kinds.get(c["type"], "text"), "a": c.get("options") or "", "must": bool(c.get("must")), "note": "", "own": True} for c in (b.setting("custom") or {}).get(page, []) if not c.get("off")]


def party_label(page: str) -> str:
    if page in ("expenses", "recexpenses"):
        return "Vendor"
    return "Vendor Name" if re.search("vendor|bill|purchase|payments|boe", page) else "Customer Name"


def date_label(page: str) -> str:
    if page in ("recinvoices", "recbills", "recexpenses"):
        return ""
    return next((f["l"] for f in fields_of(page) if f["k"] == "date" and f["must"]), "Date")


def number_label(page: str) -> str:
    return next((f["l"] for f in fields_of(page) if f["k"] == "auto"), "Bill#" if page == "bills" else "Bill of Entry#" if page == "boe" else "Reference Number" if page == "adjust" else "")


SERIES = {"assets": "asset", "transfers": "transferorder"}


def reason_loss(b: Books) -> list[str]:
    return options("adjustReason")[:4]


def hidden(b: Books, a: Access, s: dict, f: dict) -> bool:
    v, l, p, x = s["v"], f["l"], s["page"], b.parties.get(s["v"].get(party_label(s["page"])))
    foreign = bool(x and x.currency != "INR")
    return ((l == "Exemption Reason" and v.get("Tax Preference") != "Non-Taxable") or (l in ("Intra State Tax Rate", "Inter State Tax Rate") and v.get("Tax Preference", "Taxable") != "Taxable")
            or (l == "Parent Account" and not v.get("Make this a sub-account")) or (l.startswith("Cheque number") and not re.search("Cheque|Draft", v.get("Payment Mode") or ""))
            or (l == "Exchange Rate" and not foreign) or (l in ("Shipping Bill No.", "Date", "Port Code") and p == "invoices" and not re.search("Export", v.get("Invoice Type") or ""))
            or (l == "Reverse the input tax credit?" and v.get("Reason") not in reason_loss(b)) or (l in ("Warehouse",) and len(b.setting("godowns") or []) < 2)
            or (l == "Salesperson" and not pref(b, "salesperson") and not v.get(l)) or ((l.startswith("Track") or f.get("stock")) and p == "items" and not a.module("Inventory"))
            or (l == "Price List" and not a.module("Price Lists")) or (l in ("Project Name", "Projects") and p not in ("projects", "timesheet") and not a.module("Time Tracking"))
            or (l == "Cost Centre" and not a.module("Cost Centres")) or (p == "coa" and l in ("Account Number", "IFSC") and v.get("Account Type") != "Bank")
            or (l in ("Udyam number", "Written agreement", "Days agreed") and v.get("MSME type") not in ("Micro", "Small", "Medium")) or (p == "expenses" and l == "Distance" and v.get("Calculate mileage using") == "Odometer reading")
            or (p == "expenses" and l.startswith("Odometer") and v.get("Calculate mileage using") != "Odometer reading") or (l == "Percentage" and p == "pricelists" and "percentage" not in (v.get("Item Rate") or ""))
            or (l == "Currency" and p == "pricelists" and "percentage" in (v.get("Item Rate") or "")) or (l == "Total Project Cost" and v.get("Billing Method") != "Fixed Cost for Project")
            or (l == "Rate Per Hour" and v.get("Billing Method") != "Based on Project Hours") or (l in ("Budget Type", "Total Budget Hours or Cost") and not v.get("Add budget for this project"))
            or (l in ("Ends On",) and bool(v.get("Never Expires"))) or (l.startswith("Custom: ") and v.get("Repeat Every") != "Custom") or (l == "TDS amount" and not (v.get("Tax deducted?") or "").startswith("Yes")) or (p == "adjust" and l == "Reverse the input tax credit?" and v.get("Mode of adjustment") == "Value Adjustment")
            or (l.startswith("Track") and v.get("Type") == "Services") or (f.get("stock") and v.get("Type") == "Services"))


# ------------------------------------------------ dates, rates, prices

def default_tax(b: Books) -> str:
    """The tax rate of Settings, Default Tax Preference."""
    return str((b.setting("taxpref") or {}).get("intra") or "18")


def terms(b: Books) -> dict[str, int]:
    own = {t["name"]: int(t.get("days") or 0) for t in b.setting("terms") or []}
    return {**{t: int(re.sub(r"\D", "", t) or 0) for t in options("terms")}, **own}


def due_for(b: Books, on: dt.date, term: str | None) -> dt.date:
    if term == "Due end of the month":
        return month_end(on)
    if term == "Due end of next month":
        return month_end(month_end(on) + dt.timedelta(1))
    return on + dt.timedelta(terms(b).get(term or "", 0))


def gst_rates(on: dt.date) -> list[str]:
    out = {}
    for r in gst_rules.rate_choices(on):
        if r["since"] <= on and not (r.get("until") and r["until"] < on):
            out[D(r["value"])] = num(r["value"])
    return [out[k] for k in sorted(out)]


def tds_rate(b: Books, code: str, party) -> str:
    """The rate of a section for this party: company or not; without a PAN the higher rate of the law applies and the page says so."""
    t = tds_section(code)
    if not t:
        return "0"
    own = (party.data.get("tds_rate") if party else None)
    if own not in (None, ""):
        return str(own)
    company = bool(party and re.search("Private|Limited", party.company or "")) or bool(party and len(party.pan) == 10 and party.pan[3] == "C")
    return num(t[3] if company else t[4]) if t[4] is not None else num(t[3] or 0)


def usual_fx(b: Books, code: str) -> str:
    return str((b.setting("fx_today") or {}).get(code) or "")


def price_of(b: Books, s: dict, item, buy: bool) -> str:
    base = item.cost if buy else item.rate
    pl = s["v"].get("Price List")
    if not pl:
        return num(base)
    x = Simple.objects.filter(book=b.book, page="pricelists", name=pl).first()
    if x is None or x.data.get("Type") == ("Sales" if buy else "Purchases"):
        return num(base)
    for row in x.data.get("rates") or []:
        if row and row[0] == item.key and row[2] not in ("", None):
            return num(row[2])
    m = re.match(r"([\d.]+)% (Markup|Markdown)", x.data.get("Item Rate") or "")
    if m:
        base = base * (1 + D(m[1]) / 100 * (1 if m[2] == "Markup" else -1))
    how = x.data.get("Round Off To")
    if how == "Nearest whole number":
        base = r0(base)
    elif how in ("0.99", "0.50", "0.49"):
        base = int(base) + D(how)
    return num(r2(D(base)))


def usual_text(b: Books, page: str, what: str) -> str:
    """The standard notes and terms of a form (Settings, Preferences): of the page itself, else those of the invoices."""
    own = pref(b, f"{what}:{page}")
    return own or (pref(b, "customer_notes" if what == "notes" else "terms_text") or "" if page in SALE else "")


def scope(s: dict) -> bool:
    return s["page"] in BUY


# ------------------------------------------------ a new state

def blank(page: str) -> dict:
    return {"page": page, "key": "", "v": {}, "lines": [], "al": {}, "x": {}, "g": {}, "tab": 0}


def start(b: Books, a: Access, page: str, q: dict) -> dict:
    """The state of a form that is opened: new, as a copy, from another document, for a party, or to change a record."""
    a.need(page, "e" if q.get("key") else "c")
    z, s = page_spec(page), blank(page)
    for k in ("key", "from", "inv", "scan", "vt", "line", "project"):
        if q.get(k):
            s[k] = q[k]
    for k in ("bulk", "retail"):
        if q.get(k):
            s[k] = 1
    s["tab"] = 1 if q.get("adv") and z.get("tabsForm") else 2 if q.get("bulk") and page == "expenses" else 0
    v, today, pl = s["v"], b.today, party_label(page)
    for tab in range(len(z.get("tabsForm") or [1])):
        for f in fields_of(page, tab) + custom_fields(b, page):
            if f["k"] == "seg":
                v.setdefault(f["l"], (options(f["a"]) if f["a"] in spec("lists") else f["a"].split(", "))[0])
            elif f["k"] == "list" and f["must"] and f["a"] in spec("lists") and f["a"] != "state":
                v.setdefault(f["l"], options(f["a"])[0])
    dl, nl = date_label(page), number_label(page)
    if dl:
        today = day(q.get("date")) or today
        v[dl] = str(today)
    if nl and nl not in ("Bill#", "Bill of Entry#"):
        v[nl] = next_number(b, page, today)
    org = b.book.org
    v.update({"Payment Mode": options("mode")[0], "Deposit To": "bank", "Paid Through": "cash" if page == "expenses" else "bank", "Place of Supply": org.get("state") or "", "Destination of Supply": org.get("state") or "",
              "Destination Of Supply": org.get("state") or "", "Currency": options("currency")[0], "Inventory Account": "stock", "User": a.user.get_full_name() or a.user.username})
    if page in MONEY_PAGES and pref(b, f"notes:{page}"):
        v["Notes (Internal use)"] = pref(b, f"notes:{page}")
    if page == "expenses":
        now = [r for r in pref(b, "mileage_rates") or [] if str(r[0]) <= str(today)]
        if now:
            v["Rate for each km"] = num(max(now, key=lambda r: str(r[0]))[1])
        if pref(b, "mileage_unit") == "Mile":
            s["x"]["mile"] = 1
    if page == "payments" or page == "receipts":
        first = next((x.key for x in b.accounts.values() if x.type == "Bank" and x.active and (x.key == "bank" or x.data.get("main"))), None) or next((x.key for x in b.accounts.values() if x.type == "Bank" and x.active), "cash")
        v["Deposit To"] = v["Paid Through"] = first
    for k, l in (("via", "Paid Through"), ("to", "Deposit To")):
        if q.get(k) in b.accounts:
            v[l] = q[k]
    if page == "items":
        v.update({"Account": "sales", "Account 2": "cogs", "Intra State Tax Rate": default_tax(b), "Inter State Tax Rate": (b.setting("taxpref") or {}).get("inter", "18"), "Unit": options("unit")[0], "Tax Preference": "Taxable"})
        v["Inventory Valuation Method"] = next((x for x in fields_arg(page, "Inventory Valuation Method") if x.startswith(b.setting("costing") or "FIFO")), v.get("Inventory Valuation Method"))
    elif page in ("itemgroups", "timesheet"):
        v.update({"Intra State Tax Rate": default_tax(b)} if page == "itemgroups" else {"Billable": True})
    elif page == "adjust":
        v["Account"] = "cogs"
    elif page in ("customers", "vendors"):
        v.pop("Place of Supply", None)
        v["Source of Supply"] = org.get("state") or ""
        v.update({**({"Customer Type": pref(b, "party_type")} if page == "customers" else {}), "Payment Terms": "Net 30", "GST Treatment": "", "Accounts Receivable": "ar", "Accounts Payable": "ap"})
    elif page == "expenses":
        v["GST Treatment"] = "Unregistered Business"
    elif page == "assets":
        v.update({"Put to use on": str(today), "Depreciation Start Date": str(today), "Expense Account": "dep"})
    elif page == "budgets":
        y = store.year_of(today).year
        v["Fiscal Year"] = f"Apr {y} - Mar {y + 1}"
    for tick in ("Show on the invoice",):
        v.pop(tick, None)
    if s.get("retail"):
        c = next((p.key for p in b.parties.values() if p.treatment == "Consumer" and p.active), None)
        v["Customer Name"] = c or ""
        s["x"].update({"paid": True, "pmode": "UPI", "pto": "bank" if "bank" in b.accounts else "cash"})
    if page in ITEMS or page in ("adjust", "retainers"):
        s["lines"] = [{}]
    elif page == "journals":
        s["lines"] = [{}, {}]
    if s.get("vt"):
        v["Voucher Type"] = s["vt"]
    if q.get("name") and not q.get("key"):  # what was typed in a list before "+ New"
        v[{"customers": "Display Name", "vendors": "Display Name", "coa": "Account Name", "projects": "Project Name"}.get(page, "Name")] = q["name"][:200]
    src = record(b, page, q["key"]) if q.get("key") else None
    if src is not None:
        check_open(b, page, src)
        load(b, a, s, src, False)
    elif q.get("from"):
        load(b, a, s, b.document(q["from"]) or record(b, page, q["from"]), True)
    if q.get("party"):
        v[pl] = q["party"]
    if v.get(pl) and not q.get("key"):
        pick_party(b, a, s, keep=bool(q.get("from")))
    if q.get("inv"):
        d = b.document(q["inv"])
        if d and page in MONEY_PAGES:
            v[pl] = b.party_of[d.party_id].key
            pick_party(b, a, s)
            v[MONEY_PAGES[page][1]] = num(balance(d))
            s["al"][d.key] = {"amt": num(balance(d)), "tds": ""}
            s["touched"] = 1
        elif d and d.kind == "retainer":
            v[pl] = b.party_of[d.party_id].key
            s["retainer"] = d.key
    if q.get("retainer") and page == "receipts":
        d = b.document(q["retainer"])
        v[pl] = b.party_of[d.party_id].key
        pick_party(b, a, s)
        v["Amount Received"], v["Description of Supply"], s["tab"], s["retainer"] = num(d.total), (d.lines.first().text if d.lines.first() else ""), 1, d.key
    if q.get("scan"):
        from_paper(b, a, s)
    from .tools import opening
    opening(b, a, s, q)
    if page in ITEMS and not s["lines"]:
        s["lines"] = [{}]
    return s


def fields_arg(page: str, label: str) -> list[str]:
    return next((f["a"].split(", ") for f in fields_of(page) if f["l"] == label), [])


def next_number(b: Books, page: str, on: dt.date) -> str:
    if page == "assets":
        n = Asset.objects.filter(book=b.book).count() + 1
        return f"FA-{n:03d}"
    if page == "transfers":
        used = [int(m[1]) for x in Simple.objects.filter(book=b.book, page="transfers") if (m := re.fullmatch(r"TO-(\d+)", str((x.data.get("v") or {}).get("Transfer Order#") or x.data.get("Transfer Order#") or x.name)))]
        return f"TO-{max(used, default=0) + 1:05d}"
    return store.next_number(b, TY[page], on, take=False) if page in TY else ""


def record(b: Books, page: str, key: str):
    """The record behind a page and a key."""
    if page in TY:
        x = b.document(key)
        x = x if x and x.kind == TY[page] else None
    elif page in ("customers", "vendors"):
        x = b.parties.get(key)
        x = x if x and x.kind == page[0] else None
    elif page == "items":
        x = b.items.get(key)
    elif page == "coa":
        x = b.accounts.get(key)
    elif page == "assets":
        x = Asset.objects.filter(book=b.book, key=key).select_related("type", "account", "accumulated", "expense").first()
    else:
        x = Simple.objects.filter(book=b.book, page=page, key=key).first()
    if x is not None and not lists.seen(b, page, x):
        x = None
    if x is None:
        raise BusinessRuleError("This record is not there any more.", code="not_found", status_code=404)
    return x


def on_bank(b: Books, doc: Document) -> bool:
    from .models import Reconciliation
    return doc.bank_matches.exclude(line__state="un").exists() or Reconciliation.objects.filter(book=b.book, status="Reconciled").filter(Q(data__ticks__contains=[f"{doc.key}|main"]) | Q(data__ticks__contains=[f"{doc.key}|bounce"])).exists()


def check_open(b: Books, page: str, x):
    """Whether a record may be changed at all: not in a locked month, not when it is matched with the bank."""
    if page == "timesheet" and x.status in ("Billed", "Invoiced"):
        stop("This time stands on an invoice. Void the invoice first, then it can be changed.")
    if page == "transfers" and x.status == "Transferred":
        stop("These goods have arrived. Make a new transfer order to move them back.")
    if page not in TY:
        return
    if page == "invoices" and live(x) and not pref(b, "edit_sent"):
        stop("A sent invoice is not changed here (Settings, Invoices). Make a credit note, or void it and make a new one.")
    if page == "quotes" and x.status == "Accepted" and not pref(b, "edit_accepted"):
        stop("An accepted quote is not changed (Settings, Quotes). Clone it to make a new one.")
    if page == "salesorders" and x.status == "Closed" and pref(b, "so_locked"):
        stop("A closed sales order is not changed (Settings, Sales Orders).")
    if x.status == "Void":
        stop("A void record stays as it is. Clone it to make a new one.")
    if x.data.get("approved") and not getattr(b, "may_approved", True):
        stop("This entry is approved. Your role has no right to change approved entries.")
    if live(x) and x.kind in ("invoice", "bill", "creditnote", "vendorcredit", "expense", "receipt", "payment", "journal", "adjust", "boe"):
        store.must_be_open(b, x.kind, x.date)
        if on_bank(b, x):
            stop("This entry is matched with a line of the bank statement. Unmatch it first in Banking, All Transactions. Then it can be changed.", code="matched")
        if x.data.get("run") or x.data.get("auto"):
            stop("This journal was made by the software. Use Void, then run it again.", code="made")


LINE_KEYS = ("item", "acc", "desc", "qty", "rate", "disc", "gst", "itc", "cust", "hsn", "cess", "cc", "party", "dr", "cr", "landed", "billable", "head", "src")


def _line(l: dict) -> dict:
    out = {k: (num(l[k]) if k in ("qty", "rate", "disc", "gst", "cess", "dr", "cr") and l[k] is not None else l[k]) for k in LINE_KEYS if l.get(k) not in (None, "")}
    if D(l.get("disc_rs")):
        out.update(disc=num(l["disc_rs"]), du="Rs")
    for k in ("disc", "dr", "cr"):
        if out.get(k) == "0":
            out.pop(k)
    return out


def load(b: Books, a: Access, s: dict, x, copy: bool):
    """Fills the form from a saved record: to change it, or as the start of a new one."""
    v, page = s["v"], s["page"]
    if not isinstance(x, Document):
        return _load_master(b, s, x, copy)
    d = b.as_dict(x)
    v.update({k: val for k, val in (d.get("v") or {}).items() if not (copy and k in ("Shipping Bill No.", "Port Code"))})
    if d.get("party"):
        v[party_label(page)] = d["party"]
    dl, nl = date_label(page), number_label(page)
    if not copy:
        if dl:
            v[dl] = str(x.date)
        if nl:
            v[nl] = x.number
        s["x"]["version"] = x.version
    if page in ITEMS or page in ("retainers", "journals"):
        s["lines"] = [_line(l) for l in d["lines"]]
        if copy and (x.kind, page) in (("salesorder", "invoices"), ("purchaseorder", "bills")):  # only what is not invoiced or billed yet
            done, gone = links.order_done(x), x.data.get("gone") or {}
            rest = [({**l, "src": f"{x.key}:{n}"}, D(l.get("qty")) - D(done.get(str(n))) - D(gone.get(str(n)))) for n, l in enumerate(s["lines"])]
            s["lines"] = [{**l, "qty": num(q)} for l, q in rest if q > 0]
        elif copy:
            for l in s["lines"]:
                l.pop("src", None)
        if page in ITEMS:
            for l in s["lines"]:
                if page in SALE and l.get("acc") and not l.get("item"):
                    l["desc"] = l.get("desc") or b.accounts[l["acc"]].name
    if page == "journals":
        v["Notes"], v["Reference#"] = d.get("notes") or "", d.get("ref") or ""
        if d.get("vt") and d["vt"] != "Journal":
            s["vt"] = d["vt"]
    if page in ("expenses", "recexpenses"):
        l = d["lines"][0] if d["lines"] else {}
        v.update({"Expense Account": l.get("acc") or "", "Amount": num(l.get("rate")), "Tax": "" if l.get("gst") is None else num(l["gst"]), "Paid Through": d.get("via") or v["Paid Through"], "Invoice#": d.get("ref") or "", "Notes": d.get("notes") or "",
                  "Amount Is": "Tax Inclusive" if d.get("incl") else "Tax Exclusive", "Eligibility for ITC": options("itc")[0 if not str(l.get("itc") or "").startswith(("no", "Inel")) else 1], "TDS": (d.get("tds") or {}).get("code") or "",
                  "Customer Name": d.get("cust") or "", "Cost Centre": d.get("cc") or "", "HSN / SAC": l.get("hsn") or ""})
        if len(d["lines"]) > 1:
            s["g"]["Itemize"] = [[i.get("acc") or "", i.get("desc") or "", num(i.get("rate")), "" if i.get("gst") is None else num(i["gst"])] for i in d["lines"]]
    if page == "creditnotes" and copy and x.kind == "invoice":
        v.update({"Invoice#": x.key, "Reason": "Sales Return", "Goods come back into the stock": True})
    elif page == "creditnotes":
        v.update({"Invoice#": d.get("inv") or "", "Reason": d.get("reason") or "", "Goods come back into the stock": bool(d.get("back"))})
    if page == "vendorcredits" and copy and x.kind == "bill":
        v.update({"Bill#": x.key, "Reason": "Sales Return", "Goods go back to the vendor": True})
    elif page == "vendorcredits":
        v.update({"Bill#": d.get("bill") or "", "Reason": d.get("reason") or "", "Goods go back to the vendor": bool(d.get("back"))})
    if page in ("receipts", "payments") and not copy:
        _, amount, where, _ = MONEY_PAGES[page]
        v.update({amount: num(d["amt"]), where: d.get("to") if page == "receipts" else d.get("via"), "Payment Mode": next((m for m in options("mode") if m.startswith((d.get("mode") or "?").split(" (")[0])), d.get("mode")), "Reference#": d.get("ref") or ""})
        s["al"] = {y["to"]: {"amt": num(y["amt"]), "tds": num(y["tds"]) if D(y.get("tds")) else ""} for y in d["alloc"]}
        s["tab"], s["touched"] = (0 if s["al"] else 1), 1
        if d.get("chg"):
            v["Bank Charges (if any)"] = num(d["chg"])
        if d.get("cheque"):
            v.update({"chq no": d["cheque"].get("no") or "", "chq date": str(d["cheque"].get("date") or ""), "chq bank": d["cheque"].get("bank") or ""})
        if d.get("adv"):
            v.update({"Tax": num(d["adv"]), "Description of Supply": d.get("advFor") or ""})
        if d.get("tds"):
            v["TDS"] = d["tds"].get("code") or ""
        if d.get("retainer"):
            s["retainer"] = d["retainer"]
        v["Notes (Internal use)"] = d.get("notes") or ""
    if page == "adjust":
        v.update({"Mode of adjustment": d.get("mode"), "Reason": d.get("reason"), "Account": d.get("acc"), "Description": d.get("notes") or "", "Reverse the input tax credit?": bool(d.get("itc"))})
        have = stock.on_hand(b)
        value = d.get("mode") == "Value Adjustment"
        s["lines"] = [{"item": l["item"], "nq": num(have.get(b.items[l["item"]].pk, (ZERO, ZERO))[1 if value else 0] + (ZERO if live(x) and not copy else (D(l.get("value")) if value else D(l["qty"]))))} for l in d["lines"]]
    if page == "boe":
        v.update({"Bill#": d.get("bill") or "", "Port Code": d.get("port") or "", "Paid Through": d.get("via") or "bank", "Reference#": d.get("ref") or ""})
        s["g"]["T"] = [["", num(d.get("assess")), num(d.get("duty")), "", d.get("rate") or "", num(d.get("igst"))]]
    if page == "eway" and not copy:
        v.update(d.get("v") or {})
    if x.due and not copy:
        v["Due Date"] = str(x.due)
    if d.get("exp"):
        for name in ("Expiry Date", "Expected Shipment Date", "Delivery Date", "Ends On"):
            if any(f["l"] == name for f in fields_of(page)) and not copy:
                v[name] = str(d["exp"])
    if page.startswith("rec") and page != "receipts" and not copy:
        v.update({"Profile Name": d.get("profile") or "", "Repeat Every": "Custom" if str(d.get("freq") or "").startswith("Every ") else d.get("freq") or "Month", "Start On": str(d.get("nextd") or x.date), "Start Date": str(d.get("nextd") or x.date)})
    elif page.startswith("rec") and page != "receipts":
        v.update({"Start On": str(b.today), "Start Date": str(b.today)})
    f = s["x"]
    if d.get("tds") and page not in ("receipts", "payments", "expenses", "recexpenses"):
        f["tds"] = d["tds"].get("code") or ""
        f["tdsr"] = num(d["tds"].get("rate"))
        if d["tds"].get("amt") not in (None, "") and not copy:
            f["tdsa"] = num(d["tds"]["amt"])
    if d.get("tcs"):
        f["tcsr"] = num(d["tcs"].get("rate"))
    for k in ("dd", "dd_rs", "ship", "adj"):
        if D(d.get(k)):
            f["dd" if k == "dd_rs" else k] = num(d[k])
            if k == "dd_rs":
                f["ddu"] = "Rs"
    f["notes"], f["tc"] = d.get("cnotes") or d.get("notes") or "" if page != "journals" else "", d.get("tc") or ""
    if copy and x.kind == "quote" and page != "quotes":  # what a quote gives on (Settings, Quotes)
        take = pref(b, "carry")
        for k, n in (("notes", "Customer Notes"), ("tc", "Terms & Conditions")):
            if n not in take or not f[k]:
                f.pop(k)
        if "Address" not in take:
            for k in ("Billing Address", "Shipping Address", "Billing Address, Shipping Address"):
                v.pop(k, None)
    if x.cost_centre:
        v["Cost Centre"] = x.cost_centre
    if d.get("rcm"):
        v[RCM] = True
    v["Order Number"] = (d["ref"] if x.kind == "salesorder" and d.get("ref") and pref(b, "order_no") == "Use Sales Order Reference Number" else x.number if x.kind in ("salesorder", "quote", "purchaseorder") else "") if copy else d.get("order") or ""
    if d.get("ref") and not copy and page not in ("expenses", "recexpenses"):
        v["Reference#"] = d["ref"]
    if d.get("cur"):
        v["Exchange Rate"] = num(x.fx)
    if d.get("incl"):
        v["Item Rates Are"] = v["Amount Is"] = "Tax Inclusive"
    if d.get("itype"):
        v["Invoice Type"] = d["itype"]
    if d.get("ctype"):
        v["Challan Type"] = d["ctype"]
    if not copy and page not in MONEY_PAGES:
        pick_party(b, a, s, keep=True)
    if x.pos and page in SALE:
        v["Place of Supply"] = x.pos


def _load_master(b: Books, s: dict, x, copy: bool):
    v, page = s["v"], s["page"]
    d = x.data
    if page in ("customers", "vendors"):
        ms = d.get("msme") or {}
        v.update(d.get("v") or {})
        v.update({"Display Name": x.name + (" (copy)" if copy else ""), "Company Name": x.company, "GST Treatment": x.treatment, "GSTIN": "" if copy else x.gstin, "PAN": x.pan, "TAN": d.get("tan") or "", "Place of Supply": x.state,
                  "Source of Supply": x.state, "Payment Terms": x.terms, "Email Address": d.get("email") or "", "Phone": d.get("phone") or "", "TDS": d.get("tds") or "", "Customer deducts TDS": d.get("tds") or "", "MSME type": ms.get("type") or "Not registered",
                  "Udyam number": ms.get("udyam") or "", "Written agreement": "Yes" if int(ms.get("days") or 15) > 15 else "No", "Days agreed": ms.get("days") or "", "Credit Limit": num(d["limit"]) if d.get("limit") else "",
                  "Currency": next((c for c in options("currency") if c.startswith(x.currency)), x.currency), "Usual expense account": d.get("acc") or "", "Enable Portal?": bool(d.get("portal"))})
        s["g"] = {k: r for k, r in (d.get("tables") or {}).items() if k != "Opening Balance"}
        bills = Document.objects.filter(book=b.book, party=x, kind__in=("opinv", "opbill")).exclude(status="Void")
        if bills and not copy:
            s["g"]["Opening Balance"] = [[i.number, str(i.date), str(i.due or i.date), num(i.total)] for i in bills]
    elif page == "items":
        v.update(d.get("v") or {})
        v.update({"Name": x.name + (" (copy)" if copy else ""), "SKU": "" if copy else x.sku, "Type": x.kind, "Unit": next((u for u in options("unit") if u.startswith(x.unit)), x.unit) if x.unit else "", "HSN Code / SAC": x.hsn, "Selling Price": num(x.rate),
                  "Cost Price": num(x.cost), "Account": x.income.key if x.income else "sales", "Account 2": x.expense.key if x.expense else "cogs", "Tax Preference": d.get("pref") or ("Non-Taxable" if x.gst is None else "Taxable"),
                  "Exemption Reason": d.get("exempt") or "", "Intra State Tax Rate": num(x.gst) if x.gst is not None else "", "Inter State Tax Rate": num(x.gst) if x.gst is not None else "", "Reorder Point": num(x.reorder) if x.reorder is not None else "",
                  "Opening Stock": num(x.open_qty) if x.open_qty and not copy else "", "Opening Stock Rate per Unit": num(x.open_rate) if x.open_rate and not copy else "", "Preferred Vendor": b.party_of[x.vendor_id].key if x.vendor_id else "",
                  "Description": d.get("desc") or "", "Description 2": d.get("pdesc") or ""})
        v["Inventory Valuation Method"] = next((o for o in fields_arg("items", "Inventory Valuation Method") if o.startswith(stock.method(b, x))), "")
    elif page == "coa":
        v.update({"Account Type": x.type, "Account Name": x.name, "Account Code": x.code, "Statement line": x.line, "Make this a sub-account": bool(x.parent_id), "Parent Account": b.account_of[x.parent_id].key if x.parent_id else "", "Description": d.get("desc") or "",
                  "IFSC": d.get("ifsc") or "", "Add to the watchlist on my dashboard": x.watch})
    elif page == "assets":
        v.update(d.get("v") or {})
        v.update({"Name": x.name, "Fixed Asset Type": x.type.name if x.type else "", "Purchase Price": num(x.cost), "Current Value": num(x.cost), "Disposal Value": num(x.residual), "Income tax block": d.get("block") or "", "Purchase Date": d.get("bought") or str(x.date),
                  "Depreciation Start Date": str(x.date), "Put to use on": d.get("use") or str(x.date), "Fixed Asset Account": x.account.key, "Depreciation Account": x.accumulated.key, "Expense Account": x.expense.key if x.expense else "dep"})
        if not copy:
            v["Fixed Asset #"] = x.number
    else:
        v.update(d.get("v") or {})
        for f in fields_of(page):
            c = next((k for k in d if k == f["l"] or f["l"].startswith(k)), None)
            if c and not isinstance(d[c], (list, dict)) and f["l"] not in (d.get("v") or {}):
                v[f["l"]] = d[c]
        s["g"] = dict(d.get("tables") or {})
        if page in ("itemgroups", "composite"):
            groups.load(b, s, x, copy)
        if page == "transfers":
            v.update({"Transfer Order#": next_number(b, page, b.today)} if copy else {"Date": str(x.date or b.today)})
        if page == "timesheet":
            v.update({"Project Name": d.get("Project"), "Task Name": d.get("Task"), "Time Spent": d.get("Time"), "Billable": x.status != "Non-Billable"})
        if page == "projects":
            if copy:
                v["Project Name"] = f"{x.name} (copy)"
            v["Customer Name"] = next((p.key for p in b.parties.values() if p.name == d.get("Customer Name")), d.get("cust") or "")
        if page == "budgets":
            per = len(budget_columns(v.get("Budget Period")))
            s["g"]["Amounts"] = [[r[0], *([num(r[1])] * per if len(r) == 2 else map(str, r[1:]))] for r in d.get("lines") or []]


def pick_party(b: Books, a: Access, s: dict, keep: bool = False):
    """Choosing a customer or a vendor fills what is known of them (C9)."""
    page, v = s["page"], s["v"]
    x = b.parties.get(v.get(party_label(page)))
    if x is None:
        return
    d = x.data
    v["GST Treatment"], v["GSTIN"] = x.treatment, x.gstin
    if page in SALE or page == "receipts":
        v["Place of Supply"] = x.state or b.book.org.get("state")
    v["Source of Supply"] = x.state
    if not keep or not v.get("Terms"):
        v["Terms"] = v["Payment Terms"] = x.terms
    on = day(v.get(date_label(page))) or b.today
    if any(f["l"] == "Due Date" for f in fields_of(page)) and not (keep and v.get("Due Date")):
        v["Due Date"] = str(due_for(b, on, v.get("Terms")))
    where = ", ".join(y for y in (d.get("addr") or (d.get("v") or {}).get("Billing Address") or x.company or x.name, state_name(x.state)) if y)
    v["Billing Address, Shipping Address"] = v["Billing Address"] = where
    if page == "invoices" and not (keep and v.get("Invoice Type")):
        v["Invoice Type"] = invoice_type(x.treatment)
    if x.currency != "INR" and not v.get("Exchange Rate"):
        v["Exchange Rate"] = usual_fx(b, x.currency)
    if not keep and d.get("pricelist"):
        v["Price List"] = d["pricelist"]
    if x.kind == "v" and not keep:
        s["x"]["tds"] = v["TDS"] = d.get("tds") or ""
        s["x"].pop("tdsa", None)
        s["x"]["tdsr"] = tds_rate(b, d["tds"], x) if d.get("tds") else ""
        if page in ("expenses", "recexpenses") and d.get("acc"):
            v["Expense Account"] = d["acc"]
        if page in ("bills", "recbills") and d.get("acc") and len(s["lines"]) == 1 and not s["lines"][0].get("item"):
            s["lines"][0] = {"acc": d["acc"], "qty": "1", "rate": "0", "gst": default_tax(b) if x.treatment == "Registered Business - Regular" else ""}
        if d.get("rcm") or (x.treatment == "Unregistered Business" and d.get("acc") == "rent"):
            v[RCM] = True


def invoice_type(treatment: str) -> str:
    if re.search("Economic|SEZ", treatment):
        return "SEZ under LUT / Bond"
    return {"Overseas": "Export under LUT / Bond", "Deemed Export": "Deemed Export"}.get(treatment, "Tax Invoice")


def _paper(b: Books, a: Access, s: dict):
    """The file of the inbox that this form is filled from."""
    from .inbox import paper
    return paper(b, a, str(s["scan"])) if s.get("scan") else None


def from_paper(b: Books, a: Access, s: dict):
    """A file of the inbox fills the form. What it says is data; a person checks it before it is saved."""
    p = _paper(b, a, s)
    if p.document_id:
        stop(f"{p.name} belongs to an entry already: {p.document.number or p.document.key}")
    r, page, v = p.read or {}, s["page"], s["v"]
    if not r.get("tot") and not r.get("no"):
        s["hint"] = f"Nothing could be read from {p.name}. Type it by hand, the file is added to the entry."
        return
    if r.get("party") in b.parties:
        v[party_label(page)] = r["party"]
        pick_party(b, a, s)
    for f in fields_of(page, s["tab"]):
        if f["l"] in ("Bill#", "Invoice#") and f["k"] == "text":
            v[f["l"]] = r.get("no") or ""
    if r.get("date"):
        v[date_label(page)] = r["date"]
    if page == "expenses":
        v.update({"Expense Account": r.get("acc") or "", "Amount": num(r.get("amt")), "Tax": num(r["gst"]) if r.get("gst") is not None else ""})
    else:
        x = b.parties.get(r.get("party"))
        if page == "bills":
            v["Due Date"] = str(due_for(b, day(v[date_label(page)]), x.terms if x else None))
        s["lines"] = [_line(l) for l in r.get("lines") or []] or [{}]
    from .billread import twin
    same = twin(b, r)
    s["hint"] = f"Filled from {p.name}. Check it before you save." + (f" Check above all: {r['unsure']}." if r.get("unsure") else "") + ("" if r.get("party") or not r.get("who") else f" The bill is from {r['who']}{', ' + r['gstin'] if r.get('gstin') else ''}.") + (f" {same.number or 'An entry'} of {date(same.date)} has the same number." if same else "")


def beside(b: Books, a: Access, s: dict) -> dict | None:
    """The paper that stands beside the form."""
    p = _paper(b, a, s)
    if p is None:
        return None
    r = p.read or {}
    x = b.parties.get(r.get("party"))
    rows = [("Vendor", x.name if x else r.get("who")), ("GSTIN", r.get("gstin") or (x.gstin if x else "")), ("Number", r.get("no")), ("Date", date(r["date"]) if r.get("date") else ""), ("HSN", r.get("hsn")), ("Taxable value", fm(r["amt"]) if r.get("amt") else ""),
            ("Tax", fm(r["tax"]) if r.get("tax") else ""), ("Total", fm(r["tot"]) if r.get("tot") else "")]
    end = p.file.name.rsplit(".", 1)[-1].lower() if p.file else ""
    return {"key": p.key, "name": p.name, "show": {"pdf": "pdf", "png": "img", "jpg": "img", "jpeg": "img"}.get(end, ""), "file": bool(p.file), "rows": [[k, str(y)] for k, y in rows if y], "unsure": r.get("unsure") or ""}


# ------------------------------------------------ after a change

def _n(s: dict, v) -> str:
    """What was typed as a number, without grouping; what is no number becomes nothing."""
    try:
        return num(D(str(v or "").replace(" ", "")))
    except InvalidOperation:
        return ""


def change(b: Books, a: Access, s: dict, what: str) -> dict:
    """`what` was typed or chosen: "v:Label", "line:2:qty", "al:invoice-3:amt", "x:dd", "line:add", "line:del:3" ..."""
    page, v = s["page"], s["v"]
    kind, _, rest = what.partition(":")
    if kind == "line":
        _line_change(b, a, s, rest)
    elif kind == "al":
        _applied(b, s, rest)
    elif kind == "x":
        if rest == "tds":
            x = b.parties.get(v.get(party_label(page)))
            s["x"]["tdsr"] = tds_rate(b, s["x"].get("tds") or "", x) if s["x"].get("tds") else ""
            s["x"].pop("tdsa", None)
        if rest == "pmode":
            s["x"]["pto"] = "cash" if s["x"].get("pmode") == "Cash" else ("bank" if "bank" in b.accounts else "cash")
    elif kind == "v":
        _value(b, a, s, rest)
    elif kind == "g":
        _grid_change(b, s, rest)
    return s


def _grid_change(b: Books, s: dict, key: str):
    """An item that was chosen in a small table brings its prices."""
    page = s["page"]
    for r in s["g"].get(key) or []:
        i = b.items.get(r[0]) if r else None
        if i is None:
            continue
        if page == "composite":
            r += [""] * (4 - len(r))
            r[1], r[2], r[3] = r[1] or "1", r[2] if r[2] not in ("", None) else num(i.rate), r[3] if r[3] not in ("", None) else num(i.cost)
        elif page == "pricelists" and key == "Rates":
            r += [""] * (3 - len(r))
            r[1] = fm(i.cost if s["v"].get("Type") == "Purchases" else i.rate)


def _value(b: Books, a: Access, s: dict, l: str):
    page, v, pl, dl = s["page"], s["v"], party_label(s["page"]), date_label(s["page"])
    f = next((f for t in range(3) for f in fields_of(page, t if page_spec(page).get("tabsForm") and t < len(page_spec(page)["tabsForm"]) else 0) + custom_fields(b, page) if f["l"] == l), None)
    if (f and f["k"] == "date") or l == "chq date":
        got = read_date(v.get(l), b.today)
        if v.get(l) and not got:
            s["said"] = f"This date cannot be read: {v[l]}"
        v[l] = str(got) if got else ""
    elif f and f["k"] in ("num", "money"):
        v[l] = _n(s, v.get(l)) if v.get(l) not in (None, "") else ""
    if l == pl:
        pick_party(b, a, s)
        if page in MONEY_PAGES:
            s["al"], s["touched"] = {}, 0
    elif l in ("Terms", "Payment Terms") or l == dl:
        if l == dl and page in TY and not s["key"] and number_label(page) and not s.get("own_no") and page not in ("bills", "boe"):
            v[number_label(page)] = next_number(b, page, day(v.get(dl)) or b.today)
        if v.get("Due Date") and page in ITEMS:
            v["Due Date"] = str(due_for(b, day(v.get(dl)) or b.today, v.get(l) if l != dl else v.get("Terms") or v.get("Payment Terms")))
    elif l == number_label(page):
        s["own_no"] = 1
    elif l in ("Amount Received", "Payment Made"):
        spread(b, s)
    elif l == "Invoice#" and page == "creditnotes" and b.document(v.get(l)):
        d = b.document(v[l])
        v["Place of Supply"] = d.pos
        s["lines"] = [_line(x) for x in b.as_dict(d)["lines"]]
    elif l == "Bill#" and page == "vendorcredits" and b.document(v.get(l)):
        s["lines"] = [_line(x) for x in b.as_dict(b.document(v[l]))["lines"]]
    elif l == "Reason" and page == "adjust" and v.get(l) in reason_loss(b):
        v["Account"], v["Reverse the input tax credit?"] = "stockloss", True
    elif l == "Reason" and page == "creditnotes":
        v["Goods come back into the stock"] = v.get(l) == "Sales Return"
    elif l == "Mode of adjustment":
        s["lines"] = [{}]
    elif l in ("TDS",) and page == "expenses":
        pass
    elif l == "GSTIN" and page in ("customers", "vendors"):
        g = (v.get(l) or "").strip().upper()
        v[l] = g
        if re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]", g):
            v.update({"PAN": g[2:12], "Place of Supply": g[:2], "Source of Supply": g[:2]})
            v["GST Treatment"] = v.get("GST Treatment") or options("gstTreatment")[0]
    elif l in ("Company Name", "First Name", "Last Name") and page in ("customers", "vendors") and not v.get("Display Name"):
        v["Display Name"] = v.get("Company Name") or " ".join(y for y in (v.get("First Name"), v.get("Last Name")) if y)
    elif l == "Fixed Asset Type" and page == "assets":
        t = Simple.objects.filter(book=b.book, page="assettypes", name=v.get(l)).first()
        if t:
            v["Fixed Asset Account"], v["Depreciation Account"] = t.data.get("acc") or "", t.data.get("dacc") or ""
            if D(v.get("Purchase Price")):
                v["Disposal Value"] = num(r2(D(v["Purchase Price"]) * D(t.data.get("res")) / 100))
    elif l == "Purchase Price" and page == "assets":
        v["Current Value"] = v[l]
        t = Simple.objects.filter(book=b.book, page="assettypes", name=v.get("Fixed Asset Type")).first()
        if t:
            v["Disposal Value"] = num(r2(D(v[l]) * D(t.data.get("res")) / 100))
    elif l == "Purchase Date" and page == "assets":
        v["Put to use on"] = v["Depreciation Start Date"] = v[l]
    elif l == "Intra State Tax Rate":
        v["Inter State Tax Rate"] = v.get(l) or ""
    elif l in ("Project Name", "Task Name") and page == "timesheet":
        v["Billable"] = projects.billable(projects.project_of(b, v.get("Project Name")), v.get("Task Name") or "")
    elif l in ("Item Group Name", "Attribute", "Options") and page == "itemgroups":
        groups.regroup(s)
    elif l == "Price List" and page in ITEMS:
        for row in s["lines"]:
            if row.get("item"):
                row["rate"] = price_of(b, s, b.items[row["item"]], scope(s))
    elif l == "Budget Period":
        s["g"].pop("Amounts", None)


def _line_change(b: Books, a: Access, s: dict, rest: str):
    lines, page = s["lines"], s["page"]
    if rest == "add":
        return lines.append({})
    if rest == "head":
        return lines.append({"head": 1, "desc": ""})
    n, _, k = rest.partition(":")
    if n == "del":
        lines.pop(int(k))
        if not lines:
            lines.append({})
        return
    l = lines[int(n)]
    if k == "item":
        item = b.items.get(l.get("item"))
        if item is None:  # an account line
            lines[int(n)] = {"qty": "1", "rate": "0", "gst": default_tax(b)}
            return
        if page != "adjust":
            buy = scope(s)
            l.update({"qty": l.get("qty") or "1", "rate": price_of(b, s, item, buy), "gst": "" if item.gst is None else num(item.gst)})
            l.pop("acc", None); l.pop("desc", None)
            if item.hsn:
                l["hsn"] = item.hsn
        elif l.get("nq") is None:
            l["nq"] = ""
        if int(n) == len(lines) - 1:
            lines.append({})
    elif k == "acc" and page != "journals":
        l.pop("item", None)
        l["qty"] = l.get("qty") or "1"
        l.setdefault("gst", default_tax(b))
    elif k in ("qty", "rate", "disc", "nq", "dr", "cr", "cess"):
        l[k] = _n(s, l.get(k)) if str(l.get(k) or "").strip() else ""
        if k == "dr" and D(l.get("dr")):
            l["cr"] = ""
        if k == "cr" and D(l.get("cr")):
            l["dr"] = ""
        if page == "journals" and int(n) == len(lines) - 1 and l.get("acc"):
            lines.append({})
            gap = sum((D(x.get("dr")) - D(x.get("cr")) for x in lines), ZERO)
            if gap:
                lines[-1]["cr" if gap > 0 else "dr"] = num(abs(gap))


def open_documents(b: Books, s: dict) -> list[Document]:
    kinds = MONEY_PAGES[s["page"]][3]
    q = Document.objects.filter(book=b.book, kind__in=kinds).exclude(status__in=("Draft", "Pending Approval", "Void")).exclude(data__has_key="wo")
    if not s.get("bulk"):
        p = b.parties.get(s["v"].get(party_label(s["page"])))
        if p is None:
            return []
        q = q.filter(party=p)
    return [d for d in q.order_by("due", "id") if left_for(b, s, d) > 0 or d.key in s["al"]]


def own_part(b: Books, s: dict) -> dict[str, tuple]:
    """What the payment that is being changed took of each document: it counts as open while the form is open."""
    if not s.get("key") or s["page"] not in MONEY_PAGES:
        return {}
    if "_own" not in s:
        d = b.document(s["key"])
        s["_own"] = {x["to"]: D(x["amt"]) + D(x.get("tds")) for x in b.as_dict(d)["alloc"]} if d and live(d) else {}
    return s["_own"]


def left_for(b: Books, s: dict, d: Document):
    return balance(d) + own_part(b, s).get(d.key, ZERO)


def spread(b: Books, s: dict):
    """An amount goes to the oldest documents first."""
    amount = D(s["v"].get(MONEY_PAGES[s["page"]][1]))
    used = sum((D(x.get("amt")) for x in s["al"].values()), ZERO)
    if s.get("bulk") or (s.get("touched") and ZERO < used <= amount):
        return
    s["al"] = {}
    for d in open_documents(b, s):
        take = min(amount, left_for(b, s, d))
        if take > 0:
            s["al"][d.key] = {"amt": num(take), "tds": ""}
            amount -= take


def _applied(b: Books, s: dict, rest: str):
    if rest == "clear":
        s["al"] = {}
        return
    key, _, k = rest.partition(":")
    amount_label = MONEY_PAGES[s["page"]][1]
    total = D(s["v"].get(amount_label))
    row = s["al"].setdefault(key, {"amt": "", "tds": ""})
    before = D(s.pop("was", None) or 0)
    if k == "full":
        row["amt"] = num(left_for(b, s, b.document(key)) - D(row.get("tds")))
    else:
        row[k] = _n(s, row.get(k)) if str(row.get(k) or "").strip() else ""
        if k == "tds" and D(row.get("amt")) + D(row["tds"]) > left_for(b, s, b.document(key)):
            row["amt"] = num(left_for(b, s, b.document(key)) - D(row["tds"]))
    now = sum((D(x.get("amt")) for x in s["al"].values()), ZERO)
    if not total or abs(total - before) < D("0.005") or (k in ("full", "tds") and total < now) or (k == "tds" and s.get("inv")):
        s["v"][amount_label] = num(now)
    s["touched"] = 1


# ------------------------------------------------ the document that the form means

def as_document(b: Books, s: dict) -> dict:
    """The form as the dict that sums.py and posting.py read."""
    page, v, f, org = s["page"], s["v"], s["x"], b.book.org
    x = b.parties.get(v.get(party_label(page)))
    sale, own = page in SALE, org.get("state") or ""
    other = v.get("Place of Supply") if sale else v.get("Source of Supply") or (x.state if x else "") or own
    free = bool(x and re.search("Economic|SEZ|Overseas", x.treatment))
    itype, rcm = v.get("Invoice Type") or "", bool(v.get(RCM))
    d = {"t": TY[page], "no": (v.get(number_label(page)) or "").strip(), "date": v.get(date_label(page)) or str(b.today), "party": x.key if x else None, "pos": other if sale else own, "inter": bool(other) and other != own or (sale and free),
         "incl": "Tax Inclusive" in (v.get("Item Rates Are"), v.get("Amount Is")) or page == "retainers", "ship": f.get("ship"), "adj": f.get("adj"), "rcm": 1 if rcm else 0, "cc": v.get("Cost Centre") or "", "lines": []}
    d["dd_rs" if f.get("ddu") == "Rs" else "dd"] = f.get("dd")
    for l in s["lines"]:
        if l.get("head") and not l.get("desc"):
            continue
        if not (l.get("item") or l.get("acc") or l.get("desc")):
            continue
        row = {k: l.get(k) for k in ("item", "acc", "desc", "qty", "rate", "itc", "cust", "billable", "hsn", "cess", "cc", "landed", "head", "src") if l.get(k) not in (None, "")}
        row["disc_rs" if l.get("du") == "Rs" else "disc"] = l.get("disc")
        row["gst"] = None if l.get("gst") in (None, "") else l["gst"]
        if page == "retainers":
            row["qty"] = "1"
        d["lines"].append(row)
    if sale and free and "with payment" not in itype:
        d["lut"] = 1
    if sale and itype:
        d["itype"] = itype
    if s.get("debit") and itype == "Debit Note":
        d["inv"] = s["debit"]
    if itype == "Bill of Supply" or (sale and org.get("composition")) or not org.get("gstin"):
        d["nogst"] = 1
    if not sale and x and re.search("Unregistered|Overseas|Composition", x.treatment) and not rcm:
        d["nogst"] = 1
    if x and x.currency != "INR":
        d["cur"], d["fx"] = x.currency, v.get("Exchange Rate") or "1"
    for name in ("Due Date", "Expiry Date", "Expected Shipment Date", "Delivery Date", "Ends On"):
        if v.get(name):
            d["due" if name == "Due Date" else "exp"] = v[name]
    d["order"], d["ref"] = v.get("Order Number") or "", v.get("Reference#") or ""
    if f.get("tds") and not sale:
        d["tds"] = {"code": f["tds"], "rate": f.get("tdsr") or tds_rate(b, f["tds"], x), **({"amt": f["tdsa"]} if f.get("tdsa") not in (None, "") else {})}
    if D(f.get("tcsr")):
        d["tcs"] = {"rate": f["tcsr"]}
    if page == "creditnotes":
        d.update(reason=v.get("Reason") or "", inv=v.get("Invoice#") or None, back=1 if v.get("Goods come back into the stock") else 0, alloc=[])
    if page == "vendorcredits":
        d.update(reason=v.get("Reason") or "", bill=v.get("Bill#") or None, back=1 if v.get("Goods go back to the vendor") else 0, alloc=[])
    if page == "challans":
        d["ctype"] = v.get("Challan Type") or ""
    if page in ("expenses", "recexpenses"):
        _expense(b, s, d, x)
    if not b.setting("round", True):
        d["round"] = False
    return d


def _expense(b, s, d, x):
    v, page = s["v"], s["page"]
    itc = v.get("Eligibility for ITC") or ""
    rows = [r for r in s["g"].get("Itemize") or [] if len(r) > 2 and r[0] and D(r[2])]
    base = {"itc": itc if itc.startswith("Inel") else None, "hsn": v.get("HSN / SAC") or v.get("SAC") or None}
    if page == "expenses" and s["tab"] == 1:
        km = D(v.get("Odometer end")) - D(v.get("Odometer start")) if v.get("Calculate mileage using") == "Odometer reading" else D(v.get("Distance"))
        d.update(km=num(km), emp=v.get("Employee") or "", date=v.get("Date"))
        d["lines"] = [{"acc": b.setting("mileage_account") or "auto", "qty": num(km), "rate": v.get("Rate for each km") or "0", "gst": None}]
    elif rows:
        d["lines"] = [{"acc": r[0], "desc": r[1], "qty": "1", "rate": r[2], "gst": r[3] if len(r) > 3 and r[3] != "" else None, **base} for r in rows]
    else:
        d["lines"] = [{"acc": v.get("Expense Account"), "qty": "1", "rate": v.get("Amount") or "0", "gst": None if v.get("Tax") in (None, "") else v["Tax"], **base}]
    d.update(via=v.get("Paid Through"), ref=v.get("Invoice#") or "", notes=v.get("Notes") or "", cust=v.get("Customer Name") or None, proj=v.get("Projects") or None)
    for l in d["lines"]:
        if l["gst"] is None:
            l.pop("itc", None)
    d.pop("nogst", None)
    if v.get("TDS"):
        d["tds"] = {"code": v["TDS"], "rate": tds_rate(b, v["TDS"], x)}
    else:
        d.pop("tds", None)


# ------------------------------------------------ the drawing

def budget_columns(period: str | None) -> list[str]:
    return {"Quarterly": ["Apr - Jun", "Jul - Sep", "Oct - Dec", "Jan - Mar"], "Half-yearly": ["Apr - Sep", "Oct - Mar"], "Yearly": ["Year"]}.get(period or "", ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"])


GRID_KIND = {"Date": "date", "Due Date": "date", "Expense Account": "account expense", "Account": "account all", "Paid Through": "account bank", "Vendor": "party vendor", "Customer Name": "party customer", "Projects": "list project",
             "Item Details": "item", "item": "item", "Item": "item", "Billable": "tick", "Tax": "tax", "Amount": "num", "Quantity": "num", "quantity": "num", "Custom Rate": "num", "Reorder Point": "num", "Opening Stock": "num",
             "Cost Price": "num", "Selling Price": "num", "cost price": "num", "selling price": "num", "Sales Rate": "show", "Salutation": "list salutation", "Budget Hours": "num", "Opening Stock Value": "num"}


def grid_columns(s: dict, f: dict) -> list[dict]:
    """The columns of a small table of a form."""
    l = f["l"]
    if f["k"] == "bills":
        names = ["Number", "Date", "Due Date", "Amount"]
    elif l == "Associated Items":
        names = ["item", "quantity", "selling price", "cost price"]
    elif l.startswith("One line for each account"):
        return [{"c": "Account", "k": "account pl"}] + [{"c": m, "k": "num"} for m in budget_columns(s["v"].get("Budget Period"))]
    else:
        names = [re.sub(r"\s*\(.*?\)", "", x).replace("*", "") for x in re.sub(r"^Table of items: ", "", l).split(", ")]
    return [{"c": n[0].upper() + n[1:], "k": GRID_KIND.get(n, "num" if n.startswith("Rate Per Hour") else "text")} for n in names]


def grid_key(f: dict) -> str:
    l = f["l"]
    return "Opening Balance" if f["k"] == "bills" else "Amounts" if l.startswith("One line for each account") else "Rates" if l.startswith("Table of items") else l


def said(b: Books, s: dict, kind: str, arg: str, v) -> str:
    """The text behind a chosen value."""
    if v in (None, ""):
        return ""
    v = str(v)
    if kind == "party":
        return b.parties[v].name if v in b.parties else ""
    if kind == "account":
        return b.accounts[v].name if v in b.accounts else ""
    if kind == "item":
        return b.items[v].name if v in b.items else ""
    if kind == "tax" or (kind == "list" and arg == "tax"):
        return ("IGST" if arg == "inter" else "GST") + v
    if kind == "list":
        if arg == "state":
            return state_name(v)
        if arg == "tds":
            return tds_text(v)
        if arg == "s3":
            return lists.line_name(v)
        if arg in ("invoice", "bill"):
            d = b.document(v)
            return d.number if d else ""
    return v


def draw(b: Books, a: Access, s: dict) -> dict:
    """The form as the browser draws it."""
    page, z, v = s["page"], page_spec(s["page"]), s["v"]
    tabbed, sub = page in ("customers", "vendors"), int(s.get("sub") or 0)
    secs = sections(page, s["tab"])
    if page in ("customers", "vendors"):
        secs = [(h, _party_fields(f, page)) for h, f in secs]
    if s.get("retail"):
        keep = ("Customer Name", "Invoice#", "Invoice Date")
        secs = [("", [f for f in secs[0][1] if f["l"] in keep][:1] + [{"l": "Phone", "k": "text", "a": "", "must": False, "note": ""}] + [f for f in secs[0][1] if f["l"] in keep][1:])]
    own = custom_fields(b, page)
    if own and not s.get("retail"):
        at = next((n for n, (h, _) in enumerate(secs) if h == "Custom Fields"), None)
        if at is None:
            secs.append(("Custom Fields", own))
        else:
            secs[at] = ("Custom Fields", own)
    elif tabbed:
        secs = [(h, f if h != "Custom Fields" else [{"l": "Own fields", "k": "show", "a": "", "must": False, "note": "", "help": "Settings, Custom Fields: add a field there, then it stands here."}]) for h, f in secs]
    out = []
    for head, fields in secs:
        rows = [_field(b, a, s, f) for f in fields if not (f["k"] == "custom" and not tabbed) and not hidden(b, a, s, f)]
        if rows:
            out.append({"title": head, "fields": rows})
    rec = s.get("key") and record(b, page, s["key"])
    title = f"{'Edit' if rec else 'New'} {'Retail Invoice' if s.get('retail') else z['one']}" + (f" {getattr(rec, 'number', '') or getattr(rec, 'name', '')}" if rec else "")
    return {"title": title, "tabs": z.get("tabsForm") or [], "subtabs": [x["title"] for x in out[1:]] if tabbed else [], "sub": sub, "sections": out, "table": table(b, a, s), "totals": totals(b, a, s), "below": _below(b, a, s),
            "buttons": buttons(a, s), "hint": s.pop("hint", ""), "said": s.pop("said", ""), "num": number_label(page), "date": date_label(page), "note": spec("tableNotes").get(page, z.get("tableNote") or ""), "paper": beside(b, a, s)}


def _party_fields(fields: list[dict], page: str) -> list[dict]:
    out = []
    for f in fields:
        out.append(f)
        if f["l"] == "MSME type":
            out += [{"l": "Udyam number", "k": "text", "a": "", "must": False, "note": ""}, {"l": "Written agreement", "k": "seg", "a": "No, Yes", "must": False, "note": ""},
                    {"l": "Days agreed", "k": "num", "a": "", "must": False, "note": "", "help": "At most 45 days with a written agreement, 15 days without one (section 15, MSMED Act)."}]
    return out


def _field(b: Books, a: Access, s: dict, f: dict) -> dict:
    v, k, page = s["v"].get(f["l"]), f["k"], s["page"]
    out = {"l": f["l"], "name": f.get("show") or ("" if k == "table" and ", " in f["l"] else f["l"]), "k": k, "a": f["a"], "must": bool(f["must"]), "v": "" if v is None else v}
    if f["l"] in ("Bank Details",) or f["l"].startswith("Account Holder"):
        if not a.may("See full bank account numbers"):
            return {**out, "k": "show", "v": "Only for persons with the right to see full bank account numbers."}
    help_ = f.get("help") or (f["note"] if SHOWN_HELP.match(f["note"] or "") else "")
    if s["page"] == "expenses" and f["l"] == "Distance" and pref(b, "mileage_unit") == "Mile":
        help_ = "miles"
    if page == "itemgroups" and f["l"] == "Options":
        help_ += ". With two attributes write a semicolon between them: colour; size, and black, grey; small, large"
    if help_:
        out["help"] = help_[0].upper() + help_[1:]
    if k == "list" and f["a"] == "tax":
        out["k"], k = "tax", "tax"
    if k in ("party", "account", "list", "tax", "user", "tags", "choice"):
        out["text"] = said(b, s, k, f["a"], v)
    if k == "seg":
        out["opts"] = options(f["a"]) if f["a"] in spec("lists") else f["a"].split(", ")
    if k == "ticks":
        out["opts"] = f["a"].split(", ")
    if k == "date":
        out["text"] = date(v)
    if k == "money" and v not in (None, ""):
        out["v"] = num(v)
    if k == "show":
        out["text"] = _shown(b, s, f)
    if k == "table" and page == "projects" and f["l"].startswith("Task"):
        for r in s["g"].get(grid_key(f)) or []:
            if len(r) > 4 and r[0] and r[4] in ("", None):  # a task can be billed until the tick is taken out
                r[4] = True
            elif len(r) > 4 and r[4] in ("Yes", "No"):
                r[4] = r[4] == "Yes"
    if k in ("table", "bills", "accounts"):
        out.update(k="grid", key=grid_key(f), cols=grid_columns(s, f) if k != "accounts" else [], rows=s["g"].get(grid_key(f)) or [])
        if k == "accounts":
            return {**out, "k": "show", "text": "Choose the accounts in the table below."}
        for c in out["cols"]:
            c["text"] = {str(n): said(b, s, *(c["k"].split(" ") + [""])[:2], r[i]) if c["k"].split(" ")[0] in ("party", "account", "item", "list", "tax") else date(r[i]) if c["k"] == "date" and r[i] else "" for i in [out["cols"].index(c)]
                         for n, r in enumerate(out["rows"]) if len(r) > i}
    if k == "cheque":
        out.update(parts=[{"l": "chq no", "ph": "Number", "v": s["v"].get("chq no") or ""}, {"l": "chq date", "ph": "Date", "v": s["v"].get("chq date") or "", "text": date(s["v"].get("chq date")), "date": True},
                          *([{"l": "chq bank", "ph": "Bank", "v": s["v"].get("chq bank") or ""}] if page == "receipts" else [])])
    if k == "name":
        out.update(parts=[{"l": "First Name", "ph": "First Name", "v": s["v"].get("First Name") or ""}, {"l": "Last Name", "ph": "Last Name", "v": s["v"].get("Last Name") or ""}], text=v or "")
    if k == "file":
        out["files"] = s.get("files") or []
    if page in MONEY_PAGES and f["l"] == MONEY_PAGES[page][1] and not s["tab"] and not s.get("bulk"):
        due = sum((left_for(b, s, d) for d in open_documents(b, s)), ZERO)
        if due > 0:
            out["full"] = {"v": num(due), "text": f"{'Received' if page == 'receipts' else 'Pay'} full amount ({fm(due)})"}
    if f["l"] in ("Deposit To", "Paid Through") and v in b.accounts and a.part("Banking"):
        from .ledger import balance as of
        out["help"] = f"Balance {lists.drcr(of(b, v, b.today))}"
    if f["l"] == "TDS" and v and page in ("expenses", "payments"):
        x = b.parties.get(s["v"].get(party_label(page)))
        out["help"] = f"Rate {tds_rate(b, v, x)}%"
    if f["l"] == "Amount" and page == "expenses" and not s["tab"]:
        out["link"] = {"text": "One line only" if s["g"].get("Itemize") is not None else "Itemize", "do": "itemize"}
    if f["l"] == "Shipping Address":
        out["link"] = {"text": "Copy billing address", "do": "copy_address"}
    if f["l"] in ("Selling Price", "Cost Price") and page == "composite":
        out["link"] = {"text": "Copy from total", "do": "total_" + ("sell" if f["l"][0] == "S" else "cost")}
    if k == "table" and page == "itemgroups":
        out["link"] = {"text": "Copy to all", "do": "copy_all"}
    if k == "table" and page == "projects" and f["l"].startswith("Task"):
        out["link"] = {"text": "Import tasks from existing projects", "do": "import_tasks"}
    return out


def _shown(b: Books, s: dict, f: dict) -> str:
    v, page = s["v"], s["page"]
    if page == "creditnotes" and f["l"] in ("Invoice Date", "Invoice Type"):
        d = b.document(v.get("Invoice#"))
        return "" if not d else date(d.date) if f["l"] == "Invoice Date" else d.data.get("itype") or "Tax Invoice"
    if page == "expenses" and f["l"] == "Amount":
        return fm(calc(as_document(b, s)).total)
    if page == "eway" and f["l"] == "Dispatch From, Ship To":
        d = b.document(v.get("Invoice#"))
        x = b.party_of.get(d.party_id) if d else b.parties.get(v.get("Customer Name"))
        return f"{b.book.org.get('addr') or ''} to {x.company or x.name}, {state_name(x.state)}" if x else b.book.org.get("addr") or ""
    return str(v.get(f["l"]) or "")


def _below(b: Books, a: Access, s: dict) -> list[dict]:
    if s["page"] == "expenses" and s["tab"]:
        return []
    out = []
    for raw in page_spec(s["page"]).get("below") or []:
        for f in parse(raw):
            if not re.search("Customer Notes|^Notes$|Terms|received the payment", f["l"]):
                out.append(_field(b, a, s, f))
    return out


def buttons(a: Access, s: dict) -> list[dict]:
    """Save buttons. Who may not approve sees Submit for Approval instead."""
    page, out = s["page"], []
    names = [x for x in page_spec(page)["save"] if x != "Cancel"]
    first = 1 if names[0] == "Save as Draft" and len(names) > 1 else 0
    for n, name in enumerate(names):
        text = "Submit for Approval" if a.waits_on(page) and page in TY and re.search(r"Save and (Send|Publish|Print)$|Save as (Open|Paid)|^Save$|Convert to Adjusted", name) else name
        out.append({"do": name, "text": text, "main": n == first})
    if page == "journals":
        out[0]["main"] = True
        out[0]["off"] = bool(sum((D(l.get("dr")) - D(l.get("cr")) for l in s["lines"]), ZERO))
        for x in out[1:]:
            x["main"] = False
    seen: set = set()
    return [x for x in out if not (x["text"] in seen or seen.add(x["text"]))]


WIDTH = {"Item Details": 27, "Account": 18, "HSN/SAC": 9, "Quantity": 9, "Rate": 11, "Discount": 10, "Tax": 12, "Eligibility for ITC": 14, "Customer Details": 13, "Amount": 12}


def table(b: Books, a: Access, s: dict) -> dict | None:
    page, z = s["page"], page_spec(s["page"])
    if page == "expenses" and not s["tab"] and s["g"].get("Itemize") is not None:
        rows = s["g"]["Itemize"]
        return {"kind": "grid", "key": "Itemize", "title": "Itemize", "cols": [{"c": "Expense Account", "k": "account expense", "text": {str(n): said(b, s, "account", "", r[0]) for n, r in enumerate(rows)}}, {"c": "Notes", "k": "text"}, {"c": "Amount", "k": "num"},
                {"c": "Tax", "k": "tax", "text": {str(n): said(b, s, "tax", "", r[3]) for n, r in enumerate(rows) if len(r) > 3}}], "rows": rows}
    if page == "expenses" and s["tab"] == 2:
        f = {"l": page_spec(page)["form"][2][1][0].split("|")[0].strip(), "k": "table", "a": "", "must": False, "note": ""}
        return {**_field(b, a, s, f), "kind": "grid", "key": "Bulk", "rows": s["g"].get("Bulk") or [], "title": "", "add": 5, "paste": True, "cols": _bulk_cols(b, s, f)}
    if not z.get("table"):
        return None
    cols = [c.replace("*", "") for c in z["table"]]
    if page in ITEMS:
        return _item_table(b, a, s, cols)
    if page in MONEY_PAGES:
        return None if s["tab"] else _open_table(b, s, cols)
    if page == "journals":
        text = lambda l, k: {"acc": said(b, s, "account", "", l.get("acc")), "party": said(b, s, "party", "", l.get("party"))}[k]  # noqa: E731
        return {"kind": "lines", "cols": [{"c": c, "w": w, "r": n > 3} for n, (c, w) in enumerate(zip(cols, (24, 24, 17, 13, 11, 11)))], "add": ["Add New Row"],
                "rows": [[{"k": "pick", "key": "acc", "of": "account all", "v": l.get("acc") or "", "text": text(l, "acc"), "ph": "Select an account"}, {"k": "text", "key": "desc", "v": l.get("desc") or ""},
                          {"k": "pick", "key": "party", "of": "party any", "v": l.get("party") or "", "text": text(l, "party"), "ph": "Select Contact"}, {"k": "pick", "key": "cc", "of": "tags", "v": l.get("cc") or "", "text": l.get("cc") or "", "ph": "None"},
                          {"k": "num", "key": "dr", "v": l.get("dr") or ""}, {"k": "num", "key": "cr", "v": l.get("cr") or ""}] for l in s["lines"]]}
    if page == "adjust":
        return _adjust_table(b, a, s)
    if page == "retainers":
        return {"kind": "lines", "cols": [{"c": "Description", "w": 60}, {"c": "Tax", "w": 18}, {"c": "Amount", "w": 18, "r": True}], "add": ["Add New Row"],
                "rows": [[{"k": "text", "key": "desc", "v": l.get("desc") or ""}, {"k": "pick", "key": "gst", "of": "tax", "v": l.get("gst") or "", "text": f"GST{l['gst']}" if l.get("gst") else "No tax"}, {"k": "num", "key": "rate", "v": l.get("rate") or ""}] for l in s["lines"]]}
    if page == "boe":
        r = (s["g"].get("T") or [[""] * 6])[0] + [""] * 6
        bill = b.document(s["v"].get("Bill#"))
        r[0] = ", ".join((b.item_of[l.item_id].name if l.item_id else l.text) for l in bill.lines.all()) if bill else ""
        base = D(r[1]) + D(r[2])
        r[3] = fm(base) if base else ""
        if r[4] not in ("", None) and base:
            r[5] = num(r2(base * D(r[4]) / 100))
        s["g"]["T"] = [r[:6]]
        return {"kind": "grid", "key": "T", "title": "", "fixed": True, "cols": [{"c": "Item Details", "k": "show"}, {"c": "Assessable Value", "k": "num"}, {"c": "Customs Duty", "k": "num"}, {"c": "Taxable Amount", "k": "show"},
                {"c": "Tax", "k": "tax inter", "text": {"0": f"IGST{r[4]}" if r[4] not in ("", None) else ""}}, {"c": "Tax Amount", "k": "num"}], "rows": s["g"]["T"]}
    if page == "transfers":
        rows, frm = s["g"].get("Items") or [], s["v"].get("From Godown")
        own = record(b, page, s["key"]) if s["key"] else None
        have = godowns.stock_at(b, own.pk if own else None)
        for r in rows:
            if r and r[0] in b.items:
                there = have.get(b.items[r[0]].pk, {})
                r[1] = num(there.get(frm, ZERO) if frm else sum(there.values(), ZERO))
        return {"kind": "grid", "key": "Items", "title": "", "cols": [{"c": "Item Details", "k": "item track", "text": {str(n): said(b, s, "item", "", r[0]) for n, r in enumerate(rows)}}, {"c": "Current Availability", "k": "show"}, {"c": "Transfer Quantity", "k": "num"}], "rows": rows}
    return None


def _bulk_cols(b, s, f):
    cols = [c for c in grid_columns(s, f)]
    rows = s["g"].get("Bulk") or []
    for i, c in enumerate(cols):
        kind = c["k"].split(" ")[0]
        c["text"] = {str(n): (date(r[i]) if kind == "date" else said(b, s, kind, (c["k"] + " ").split(" ")[1], r[i])) for n, r in enumerate(rows) if len(r) > i and r[i] and kind in ("date", "party", "account", "list", "tax")}
    return cols


def _item_table(b: Books, a: Access, s: dict, cols: list[str]) -> dict:
    page, buy = s["page"], scope(s)
    if page in SALE and pref(b, "discount") in ("I don't give discounts", "At invoice level") and not any(D(l.get("disc")) for l in s["lines"]):
        cols = [c for c in cols if c != "Discount"]
    if not pref(b, "billable") and not any(l.get("cust") for l in s["lines"]):
        cols = [c for c in cols if c != "Customer Details"]
    d = as_document(b, s)
    sums = calc(d)
    have = stock.on_hand(b) if any(l.get("item") for l in s["lines"]) else {}
    itc, rows, n = options("itc"), [], -1
    for l in s["lines"]:
        on = (l.get("item") or l.get("acc") or l.get("desc"))
        item = b.items.get(l.get("item"))
        if on:
            n += 1
        if l.get("head"):
            rows.append([{"k": "text", "key": "desc", "v": l.get("desc") or "", "span": len(cols), "ph": "Heading"}])
            continue
        out = []
        q = have.get(item.pk, (ZERO, ZERO))[0] if item and item.track else None
        for c in cols:
            if c == "Item Details":
                out.append({"k": "pick", "key": "item", "of": "item buy" if buy else "item sell", "v": l.get("item") or "", "text": item.name if item else l.get("desc") or "", "ph": "Item, or leave empty for an account" if buy else "Type or click to select an item",
                            "sub": " | ".join(y for y in (item.kind, item.data.get("desc")) if y) if item else "", "free": True, "desc": l.get("desc") or ""})
            elif c == "Account":
                key = "stock" if item and item.track else l.get("acc") or (item.expense.key if item and item.expense else "")
                out.append({"k": "pick", "key": "acc", "of": "account expense", "v": key, "text": said(b, s, "account", "", key), "ph": "Select an account"})
            elif c == "HSN/SAC":
                out.append({"k": "text", "key": "hsn", "v": l.get("hsn") or (item.hsn if item else "")})
            elif c == "Quantity":
                short = q is not None and not buy and D(l.get("qty")) > q
                out.append({"k": "num", "key": "qty", "v": l.get("qty") or "", **({"sub": f"Stock {num(q)} {item.unit}", "red": short} if q is not None else {})})
            elif c == "Rate":
                out.append({"k": "num", "key": "rate", "v": l.get("rate") or ""})
            elif c == "Discount":
                out.append({"k": "num", "key": "disc", "v": l.get("disc") or "", "unit": l.get("du") or "%"})
            elif c == "Tax":
                out.append({"k": "pick", "key": "gst", "of": "tax inter" if d["inter"] else "tax", "v": l.get("gst") or "", "text": "" if not on else "No tax" if l.get("gst") in (None, "") else ("IGST" if d["inter"] else "GST") + str(l["gst"])})
            elif c == "Eligibility for ITC":
                out.append({"k": "pick", "key": "itc", "of": "list itc", "v": l.get("itc") or "", "text": (itc[1] if str(l.get("itc") or "") == "no" else l.get("itc")) or (itc[0] if on else "")})
            elif c == "Customer Details":
                out.append({"k": "pick", "key": "cust", "of": "party customer", "v": l.get("cust") or "", "text": said(b, s, "party", "", l.get("cust")), "ph": "Select Customer", "tick": {"key": "billable", "v": bool(l.get("billable")), "text": "Billable"} if l.get("cust") else None})
            elif c == "Amount":
                out.append({"k": "show", "text": fm(sums.lines[n].net) if on else "0.00", "r": True})
        rows.append(out)
    add = ["Add New Row", "Add Items in Bulk"]
    if page == "invoices":
        add += ["New Header", "Include Unbilled Items", "Include Open Sales Orders"]
    if page == "bills":
        add.append("Add Landed Cost")
    return {"kind": "lines", "title": "Item Table", "cols": [{"c": c, "w": WIDTH.get(c, 12), "r": c in ("Quantity", "Rate", "Amount", "Discount")} for c in cols], "rows": rows, "add": add}


def _open_table(b: Books, s: dict, cols: list[str]) -> dict:
    """The open invoices or bills that a payment can settle."""
    receipt = s["page"] == "receipts"
    docs = open_documents(b, s)
    word = "invoices" if receipt else "bills"
    if not s["v"].get(party_label(s["page"])) and not s.get("bulk"):
        return {"kind": "note", "text": f"Choose the {'customer' if receipt else 'vendor'}. Then the unpaid {word} stand here."}
    if not docs:
        return {"kind": "note", "text": f"There are no unpaid {word}. The amount becomes an advance."}
    head = (["Vendor Name" if not receipt else "Customer Name"] if s.get("bulk") else []) + cols
    rows = []
    for d in docs:
        x = s["al"].get(d.key) or {}
        row = [{"k": "show", "text": b.party_of[d.party_id].name}] if s.get("bulk") else []
        row += [{"k": "show", "text": date(d.date), "sub": f"Due {date(d.due)}" if d.due else "", "red": bool(d.due and d.due < b.today)}, {"k": "show", "text": d.number}, {"k": "show", "text": cur(d.total, d.currency), "r": True},
                {"k": "show", "text": cur(left_for(b, s, d), d.currency), "r": True}]
        if receipt:
            row.append({"k": "num", "key": "tds", "v": x.get("tds") or ""})
        row.append({"k": "num", "key": "amt", "v": x.get("amt") or "", "full": True})
        rows.append({"key": d.key, "cells": row})
    return {"kind": "open", "title": f"Unpaid {word.title()}", "cols": [{"c": c, "r": bool(re.search("Amount|TDS|Payment", c))} for c in head], "rows": rows}


def _adjust_table(b: Books, a: Access, s: dict) -> dict:
    have, value = stock.on_hand(b), s["v"].get("Mode of adjustment") == "Value Adjustment"
    lots = {}
    for l in ItemLot.objects.filter(book=b.book, left__gt=0).order_by("id"):
        lots.setdefault(l.item_id, l.rate)
    rows = []
    for l in s["lines"]:
        item = b.items.get(l.get("item"))
        q, w = have.get(item.pk, (ZERO, ZERO)) if item else (ZERO, ZERO)
        now = w if value else q
        new = l.get("nq")
        rows.append([{"k": "pick", "key": "item", "of": "item track", "v": l.get("item") or "", "text": item.name if item else "", "ph": "Type or click to select an item"}, {"k": "show", "text": (fm(now) if value else num(now)) if item else "", "r": True},
                     {"k": "num", "key": "nq", "v": new if new is not None else ""}, {"k": "show", "text": "" if new in (None, "") or not item else fm(D(new) - now) if value else num(D(new) - now), "r": True},
                     {"k": "show", "text": fm(lots.get(item.pk, item.cost)) if item and not value and a.may("See cost price and profit") else "", "r": True}])
    names = ["Item Details", "Current Value", "Changed Value", "Adjusted Value", ""] if value else [c.replace("*", "") for c in page_spec("adjust")["table"]]
    return {"kind": "lines", "title": "Item Table", "cols": [{"c": c, "w": w, "r": n > 0} for n, (c, w) in enumerate(zip(names, (36, 15, 18, 15, 14)))], "rows": rows, "add": ["Add New Row"]}


def totals(b: Books, a: Access, s: dict) -> dict | None:
    page, f, v = s["page"], s["x"], s["v"]
    row = lambda text, value, **x: {"text": text, "v": value, **x}  # noqa: E731
    if page == "journals":
        dr, cr = (sum((D(l.get(k)) for l in s["lines"]), ZERO) for k in ("dr", "cr"))
        return {"rows": [row("Sub Total", fm(cr), mid=fm(dr)), row("Total (INR)", fm(cr), mid=fm(dr), bold=True), row("Difference", fm(abs(dr - cr)), tone="red" if dr != cr else "green")]}
    if page in MONEY_PAGES:
        amount, used, tds = D(v.get(MONEY_PAGES[page][1])), sum((D(x.get("amt")) for x in s["al"].values()), ZERO), sum((D(x.get("tds")) for x in s["al"].values()), ZERO)
        rows = [row("Amount Received" if page == "receipts" else "Amount Paid", fm(amount)), row("Amount used for Payments", fm(used))]
        if page == "receipts":
            rows.append(row("TDS", fm(tds)))
        if s["tab"] and D(v.get("Tax")) and page == "receipts":
            g = D(v["Tax"])
            rows.append(row(f"GST inside the advance, {num(g)}%", fm(r2(amount * g / (100 + g)))))
        if s["tab"] and page == "payments" and v.get("TDS"):
            rate = D(tds_rate(b, v["TDS"], b.parties.get(v.get("Vendor Name"))))
            rows.append(row(f"TDS {v['TDS']} at {num(rate)}%", fm(r0(amount * rate / 100))))
        return {"rows": rows + [row("Amount in Excess", fm(amount - used), bold=True, tone="red" if amount < used else "")]}
    if page == "boe":
        r = (s["g"].get("T") or [[""] * 6])[0]
        return {"rows": [row("Customs Duty", fm(r[2])), row("IGST", fm(r[5])), row("Total", fm(D(r[2]) + D(r[5])), bold=True)]}
    if page not in ITEMS and page not in ("expenses", "recexpenses", "retainers") or (page == "expenses" and s["tab"] == 2):
        return None
    d = as_document(b, s)
    t, sale, exp = calc(d), page in SALE, page in ("expenses", "recexpenses", "retainers")
    rows = [row("Sub Total", fm(t.gross))]
    if not exp:
        if not sale or pref(b, "discount") in ("At both levels", "At invoice level") or D(f.get("dd")):
            rows.append(row("Discount", f"(-) {fm(t.dis)}" if t.dis else "0.00", input={"key": "dd", "v": f.get("dd") or "", "unit": f.get("ddu") or "%"}))
        if sale and page not in ("challans",) and "Shipping Charges" in (page_spec(page).get("totals") or []) and (pref(b, "shipping") or D(f.get("ship"))):
            rows.append(row("Shipping Charges", fm(t.ship), input={"key": "ship", "v": f.get("ship") or ""}))
    for r in t.by:
        if not r["rate"]:
            continue
        if d["inter"]:
            rows.append(row(f"IGST{num(r['rate'])} [{num(r['rate'])}%]", fm(r["i"])))
        else:
            half = num(r["rate"] / 2)
            rows += [row(f"CGST{half} [{half}%]", fm(r["c"])), row(f"SGST{half} [{half}%]", fm(r["s"]))]
    if t.cess:
        rows.append(row("Cess", fm(t.cess)))
    if d.get("rcm") and t.tax:
        rows.append(row("Reverse charge: the tax is not paid to the vendor", "", note=True))
    if not sale and not exp and page != "purchaseorders":
        rows.append(row("TDS", f"- {fm(t.tds)}" if t.tds else "0.00", pick={"key": "tds", "of": "list tds", "v": f.get("tds") or "", "text": tds_text(f.get("tds"), True) or "No TDS"}, input={"key": "tdsa", "v": f.get("tdsa") or "", "ph": "amount"} if f.get("tds") else None))
    if page in ("bills", "invoices") and (b.book.org.get("tcs") or f.get("tcsr")):
        rows.append(row("TCS", fm(t.tcs), input={"key": "tcsr", "v": f.get("tcsr") or "", "unit": "%"}))
    if exp and t.tds:
        rows.append(row(f"TDS {d['tds']['code']}", f"- {fm(t.tds)}"))
    if not exp and (pref(b, "adjustment") or D(f.get("adj"))):
        rows.append(row("Adjustment", fm(t.adj), input={"key": "adj", "v": f.get("adj") or ""}))
    if t.round:
        rows.append(row("Round Off", fm(t.round)))
    code = d.get("cur") or "INR"
    net = t.total if sale or page == "purchaseorders" else t.due
    rows.append(row(f"Total ({code})", fm(net), bold=True))
    if d.get("cur"):
        rows.append(row("In rupees", fm(net * D(d["fx"]))))
    out = {"rows": rows}
    if sale and page != "retainers":
        out["notes"] = [{"key": "notes", "text": "Customer Notes", "v": f.get("notes", usual_text(b, page, "notes"))}, {"key": "tc", "text": "Terms & Conditions", "v": f.get("tc", usual_text(b, page, "terms"))}]
    elif not exp:
        out["notes"] = [{"key": "notes", "text": "Notes", "v": f.get("notes", usual_text(b, page, "notes"))}]
    if page == "invoices":
        out["paid"] = {"v": bool(f.get("paid")), "mode": f.get("pmode") or "Cash", "to": f.get("pto") or "cash", "text": said(b, s, "account", "", f.get("pto") or "cash"), "split": f.get("split") or []}
    return out
