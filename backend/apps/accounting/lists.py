"""
The lists of all pages (brief, C1 to C4): rows, filters with their numbers, search, sort and pages of 50. What a column shows comes
from `_doc_cells` and its sisters; which columns a page has stands in the spec.

A cell is a text, or {"t": text, "k": kind}: l link · s state · d dot (full, half, empty) · low a text with the mark Low.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from django.db.models import Count, F, Sum

from apps.core.exceptions import BusinessRuleError

from . import ledger, stock
from .access import Access
from .books import Books, HOLD, balance, day, live, state
from .models import Account, Allocation, Asset, BankMatch, DocumentLine, Document, Simple
from .spec import options, page as page_spec, spec
from .sums import D, ZERO
from .text import cur, date, drcr, fm, num

TY = {"invoices": "invoice", "creditnotes": "creditnote", "receipts": "receipt", "bills": "bill", "payments": "payment", "vendorcredits": "vendorcredit", "expenses": "expense", "journals": "journal",
      "adjust": "adjust", "boe": "boe", "quotes": "quote", "salesorders": "salesorder", "challans": "challan", "retainers": "retainer", "purchaseorders": "purchaseorder", "recinvoices": "recinvoice",
      "recexpenses": "recexpense", "recbills": "recbill", "eway": "eway"}
PG = {**{v: k for k, v in TY.items()}, "opinv": "customers", "opbill": "vendors", "transfer": "banking", "apply": "receipts", "refund": "receipts"}
NUMBER = {"invoices": "Invoice#", "creditnotes": "Credit Note#", "receipts": "Payment#", "bills": "Bill#", "payments": "Payment#", "vendorcredits": "Credit Note#", "expenses": "Reference#", "journals": "Journal#",
          "adjust": "Reference Number", "boe": "Bill of Entry#", "quotes": "Quote Number", "salesorders": "Sales Order#", "challans": "Delivery Challan#", "retainers": "Retainer Invoice Number",
          "purchaseorders": "Purchase Order#", "eway": "Transaction#"}
SIMPLE = ("pricelists", "projects", "timesheet", "budgets", "itemgroups", "composite", "transfers")
RIGHT = {"Amount", "Balance Due", "Balance", "Unused Amount", "Rate", "Purchase Rate", "Stock on Hand", "Receivables", "Payables", "Unused Credits", "Value", "Assessable Value", "Customs Duty", "IGST", "Total",
         "Closing Balance", "Purchase Price", "Accumulated Depreciation", "Current Value", "Income", "Expense", "Profit", "Logged Hours", "Billable Hours", "Billed Hours", "Unbilled Hours", "Unbilled Amount",
         "Quantity", "Items", "Time"}
SETTLED = ("invoice", "bill", "creditnote", "vendorcredit", "receipt", "payment", "retainer")
PER_PAGE = 50


class Later:
    """A text that is written when it is looked at."""
    __slots__ = ("do", "of")

    def __init__(self, do, *of):
        self.do, self.of = do, of


class Cells(dict):
    def __getitem__(self, k):
        v = dict.__getitem__(self, k)
        if isinstance(v, Later):
            v = self[k] = v.do(*v.of)
        return v

    def get(self, k, other=None):
        return self[k] if k in self else other

    def values(self):
        return [self[k] for k in self]

    def items(self):
        return [(k, self[k]) for k in self]


@dataclass
class Row:
    id: str
    cells: dict[str, Any] = field(default_factory=Cells)
    keys: dict[str, Any] = field(default_factory=dict)
    tags: set = field(default_factory=set)
    of: Any = None


def state_name(code: str) -> str:
    return next((s for s in options("state") if s.startswith(code)), code) if code else ""


def tds_section(code: str) -> list | None:
    return next((t for t in spec("tds") if t[0] == code), None)


def tds_text(code: str, short=False) -> str:
    t = tds_section(code)
    return "" if not t else f"{t[0]} - {t[1]}" + ("" if short else f" [{t[2]}]")


def L(text):
    return {"t": str(text or ""), "k": "l"}


def S(text, own: dict | None = None):
    """A state; `own` gives it another name on the screen, its colour stays."""
    said = (own or {}).get(text)
    return {"t": said, "k": "s", "as": text} if said else {"t": text or "", "k": "s"}


def own_states(b: Books) -> dict:
    """Own names of the states of a sales order (Settings, Sales Orders)."""
    return {r[0]: r[1] for r in b.setting("so_names") or [] if len(r) > 1 and r[1]}


# ------------------------------------------------ what parties owe

OPEN = {"c": ("invoice", "opinv"), "v": ("bill", "opbill")}


def journal_items(b: Books, party=None) -> list[dict]:
    """Journal lines on a party stand as open items too. Set offs of GST carry no party."""
    q = DocumentLine.objects.filter(document__book=b.book, document__kind="journal", party__isnull=False, account__key__in=("ar", "ap")).exclude(document__status__in=HOLD)
    if party:
        q = q.filter(party=party)
    return [{"doc": l.document, "party": l.party_id, "k": b.account_of[l.account_id].key, "amt": (1 if b.account_of[l.account_id].key == "ar" else -1) * (l.debit - l.credit)} for l in q.select_related("document")]


def owed(b: Books) -> tuple[dict, dict]:
    """For each party: what is open, and what of its money is not used yet. By the id of the party."""
    due, free = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    kinds = [k for x in OPEN.values() for k in x]
    q = Document.objects.filter(book=b.book, party__isnull=False, kind__in=kinds + ["receipt", "payment", "creditnote", "vendorcredit"]).exclude(status__in=HOLD).exclude(data__has_any_keys=["wo", "bounced"])
    for r in q.values("party_id", "kind", "fx").annotate(v=Sum(F("total") - F("used"))):
        (due if r["kind"] in kinds else free)[r["party_id"]] += r["v"] * r["fx"]
    for x in journal_items(b):
        due[x["party"]] += x["amt"]
    return due, free


def cleared(b: Books) -> set[int]:
    """Documents that stand on the bank statement."""
    if not hasattr(b, "_cleared"):
        b._cleared = set(BankMatch.objects.filter(line__book=b.book).exclude(line__state="un").values_list("document_id", flat=True))
    return b._cleared


def cheque_state(b: Books, doc: Document) -> str:
    c = doc.data.get("cheque") or {}
    if doc.status == "Void":
        return "Void"
    if doc.data.get("bounced"):
        return "Bounced"
    if doc.pk in cleared(b):
        return "Cleared"
    if c.get("date") and day(c["date"]) > b.today:
        return "Post-dated"
    return "To Be Printed" if doc.data.get("toprint") else "Uncleared"


# ------------------------------------------------ rows

def _put(cols, row: Row, o: dict):
    for c in cols:
        v = o.get(c, "")
        if callable(v):
            v = v()
        shown, key = v if isinstance(v, tuple) else (v, v)
        if callable(shown):
            shown = shown()
        if shown is None:
            shown = ""
        row.cells[c] = shown if isinstance(shown, (str, dict, Later)) else str(shown)
        row.keys[c] = key["t"] if isinstance(key, dict) else "" if key is None else key


def _party_name(b, pk):
    return b.party_of[pk].name if pk in b.party_of else ""


def seen(b: Books, page: str, x) -> bool:
    """A person who has only single customers sees nothing of the others (single right of a role)."""
    who = getattr(b, "only_owner", None)
    if not who:
        return True
    p = x if page in ("customers", "vendors") else b.party_of.get(x.party_id) if page in TY and x.party_id else None
    return page not in TY and page != "customers" or p is not None and (p.kind == "v" or p.data.get("owner") == who)


def _documents(b: Books, page: str, cols: list[str], only=None) -> list[Row]:
    kind, today = TY[page], b.today
    q = Document.objects.filter(book=b.book, kind=kind).select_related("created_by").order_by("id")
    if only is not None:
        q = q.filter(key__in=only)
    docs = [d for d in q if seen(b, page, d)]
    gives: dict = defaultdict(list)
    if page in ("receipts", "payments"):
        for a in Allocation.objects.filter(via__in=docs, target__isnull=False).select_related("target"):
            gives[a.via_id].append(a.target.number)
    lines: dict = defaultdict(list)
    if "Expense Account" in cols:
        for l in DocumentLine.objects.filter(document__in=docs).only("document_id", "account_id", "item_id", "n"):
            lines[l.document_id].append(b.account_of[l.account_id].name if l.account_id else b.item_of[l.item_id].name if l.item_id else "")
    worth = {}
    if page == "adjust":
        worth = {r["document_id"]: abs(r["v"]) for r in _moves(b, docs)}
    return [_doc_row(b, page, kind, d, cols, today, gives[d.pk], lines[d.pk], worth) for d in docs]


def _moves(b, docs):
    from .models import StockMove
    return StockMove.objects.filter(document__in=docs).values("document_id").annotate(v=Sum("value"))


def _doc_row(b, page, kind, d: Document, cols, today, gives, lines, worth) -> Row:
    x, s = d.data, state(d, today)
    left = balance(d) if kind in SETTLED else ZERO
    shown = f"Overdue by {(today - d.due).days} days" if s == "Overdue" else s
    party = b.party_of.get(d.party_id)
    money = lambda v: (Later(cur, v, d.currency), D(v))  # noqa: E731
    day_ = lambda v: (Later(date, v), str(v or ""))  # noqa: E731
    dot = lambda v: ({"t": "Complete" if D(v) == 1 else "Part" if D(v) else "Not yet", "k": "d"}, D(v))  # noqa: E731
    other = lambda k: (b.document(x.get(k)).number if b.document(x.get(k)) else "")  # noqa: E731
    customer = _party_name(b, b.parties[x["cust"]].pk) if kind == "expense" and x.get("cust") in b.parties else party.name if party and kind != "expense" else ""
    ch = cheque_state(b, d) if x.get("cheque") else ""
    # only what this list shows is worked out, and its text only when somebody looks at it: a year has thousands of papers
    o = {"Date": lambda: day_(d.date), "Customer Name": customer, "Vendor Name": party.name if party else "", "Status": lambda: S(shown), "Due Date": lambda: day_(d.due), "Amount": lambda: money(d.total), "Balance Due": lambda: money(left),
         "Balance": lambda: money(left), "Unused Amount": lambda: money(left), "Order Number": x.get("order"), "Reference#": x.get("ref"), "Reference Number": x.get("ref") or x.get("order"),
         "Mode": lambda: re.sub(r" \(.*", "", x.get("mode") or ""), "Created By": lambda: x.get("by") or (d.created_by and (d.created_by.get_full_name() or d.created_by.username)) or "", "Notes": (x.get("notes") or "")[:60],
         "Expiry Date": lambda: day_(x.get("exp")), "Order Status": lambda: S(s, own_states(b) if kind == "salesorder" else None), "Invoiced": lambda: dot(x.get("inv") if kind == "salesorder" else 0), "Shipped": lambda: dot(x.get("ship2")), "Received": lambda: dot(x.get("rec")), "Billed": lambda: dot(x.get("bil")),
         "Expected Shipment Date": lambda: day_(x.get("exp")), "Delivery Date": lambda: day_(x.get("exp")), "Challan Type": x.get("ctype"), "Invoice Status": x.get("invst"), "Profile Name": x.get("profile"), "Frequency": x.get("freq"),
         "Expense Account": ", ".join(lines), "Paid Through": lambda: b.accounts[x["via"]].name if x.get("via") in b.accounts else "", "Reason": x.get("reason"), "Description": x.get("notes"), "Type": x.get("mode"),
         "Port Code": x.get("port"), "Assessable Value": lambda: money(x.get("assess")), "Customs Duty": lambda: money(x.get("duty")), "IGST": lambda: money(x.get("igst")), "Cheque": lambda: S(f"{x['cheque'].get('no', '')} {ch}") if ch else "",
         "Customer GSTIN": party.gstin if party else "", "e-Way Bill#": x.get("ewb"), "Valid until": lambda: day_(x.get("exp")), "Total": lambda: money(x.get("val") or d.total), "Value": lambda: money(worth.get(d.pk))}
    for name in ("Invoice", "Expense", "Bill"):
        o[f"Last {name} Date"] = lambda: day_(x.get("last"))
        o[f"Next {name} Date"] = lambda: day_(x.get("nextd"))
    if page in NUMBER:
        o[NUMBER[page]] = (L(x.get("ref") if page == "expenses" else d.number), x.get("ref") or "" if page == "expenses" else d.number)
    if page == "receipts":
        o["Invoice#"] = ", ".join(gives) or ("Retainer Payment" if x.get("retainer") else "Customer Advance")
    elif page == "payments":
        o["Bill#"] = ", ".join(gives) or "Vendor Advance"
    elif page == "creditnotes":
        o["Invoice#"] = other("inv")
    elif page in ("vendorcredits", "boe"):
        o["Bill#"] = other("bill")
    ms = (party.data.get("msme") or {}) if party else {}
    tags = {s, d.status if kind not in SETTLED else s}
    add = tags.add
    if live(d):
        if kind in ("invoice", "bill") and left > 0:
            add("Unpaid")
            if left < d.total:
                add("Partially Paid")
        if kind == "invoice" and party and party.gstin and not x.get("irn"):
            add("e-Invoice pending")
        if kind == "bill":
            if not x.get("tds") and party and party.data.get("tds"):
                add("TDS missing")
            if left > 0 and ms.get("type") in ("Micro", "Small") and (d.date + dt.timedelta(int(ms.get("days") or 15)) - today).days <= 7:
                add("MSME, due within 7 days")
    if x.get("approved"):
        add("Approved")
    if x.get("viewed"):
        add("Customer Viewed")
    if x.get("itype") == "Debit Note":
        add("Debit Note")
    if kind == "receipt":
        add("Retainer Payment" if x.get("retainer") else "Customer Payment" if gives else "Customer Advance")
        if x.get("mode") == "Cheque" and ch in ("Uncleared", "Post-dated"):
            add("Cheques not cleared")
    if kind == "payment":
        add("Bill Payment" if gives else "Vendor Advance")
        if ch:
            add("Paid via Cheque"); add(ch + " Cheques")
    if kind == "adjust":
        add("By Value" if x.get("mode") == "Value Adjustment" else "By Quantity")
    if kind == "expense":
        add("With Receipts" if x.get("file") else "Without Receipts")
        if d.status in ("Unbilled", "Invoiced"):
            add("Billable")
        if not lines or not d.total:
            add("Incomplete")
    if kind == "journal":
        if x.get("template"):
            add("Templates")
        if x.get("freq"):
            add("Recurring")
    row = Row(d.key, tags=tags, of=d)
    _put(cols, row, o)
    row.keys["Created Time"], row.keys["Last Modified Time"], row.keys["Mail"] = d.pk, d.updated_at.isoformat() if d.updated_at else "", party.data.get("email") if party else ""
    return row


def _parties(b: Books, page: str, cols) -> list[Row]:
    due, free = owed(b)
    late = set(Document.objects.filter(book=b.book, kind__in=OPEN[page[0]], due__lt=b.today, used__lt=F("total")).exclude(status__in=HOLD).exclude(data__has_any_keys=["wo"]).values_list("party_id", flat=True))
    rows, w = [], "Customers" if page == "customers" else "Vendors"
    mine = [p for p in b.parties.values() if p.kind == page[0] and seen(b, page, p)]
    twice = defaultdict(int)
    for p in mine:
        twice[p.name.strip().lower()] += 1
        if p.gstin:
            twice[p.gstin] += 1
    for p in mine:
        x, ms = p.data, p.data.get("msme") or {}
        row = Row(p.key, of=p, tags={("Active " if p.active else "Inactive ") + w, "Customer Portal Enabled" if x.get("portal") else "Customer Portal Disabled"})
        add = row.tags.add
        if p.pk in late:
            add("Overdue " + w)
        if due[p.pk] > 0:
            add("Unpaid " + w)
        if twice[p.name.strip().lower()] > 1 or (p.gstin and twice[p.gstin] > 1):
            add("Duplicate " + w)
        if ms.get("type") and ms["type"] != "Not registered":
            add("MSME Vendors")
        if x.get("tds"):
            add("Vendors with TDS")
        _put(cols, row, {"Name": (L(p.name), p.name), "Company Name": p.company, "GST Treatment": p.treatment, "GSTIN": p.gstin, "Place of Supply": state_name(p.state), "Receivables": (fm(due[p.pk]), due[p.pk]),
                         "Payables": (fm(due[p.pk]), due[p.pk]), "Unused Credits": (fm(free[p.pk]), free[p.pk]), "TDS": tds_text(x.get("tds"), True), "MSME": ms.get("type") or ""})
        row.keys["Created Time"], row.keys["Last Modified Time"] = p.pk, p.updated_at.isoformat() if p.updated_at else ""
        rows.append(row)
    return rows


def _items(b: Books, page, cols, a: Access) -> list[Row]:
    have, rows = stock.on_hand(b), []
    cost = a.may("See cost price and profit")
    for i in b.items.values():
        q = have.get(i.pk, (ZERO, ZERO))[0]
        low = i.track and i.reorder and q < i.reorder
        row = Row(i.key, of=i, tags={"Active" if i.active else "Inactive", "Sales", "Inventory Items" if i.track else "Non-inventory Items"})
        if low:
            row.tags.add("Low Stock")
        if i.cost:
            row.tags.add("Purchases")
        if i.kind == "Services":
            row.tags.add("Services")
        _put(cols, row, {"Name": (L(i.name), i.name), "SKU": i.sku, "Description": i.data.get("desc"), "Rate": (fm(i.rate), i.rate), "Purchase Rate": (fm(i.cost), i.cost) if cost else ("", ZERO),
                         "Stock on Hand": ({"t": f"{num(q)} {i.unit}", "k": "low"} if low else f"{num(q)} {i.unit}", q) if i.track else ("", D(-1)), "HSN/SAC": i.hsn,
                         "Tax": (i.data.get("exempt") or "Exempt") if i.gst is None else f"GST{num(i.gst)}"})
        row.keys["Last Modified Time"] = i.updated_at.isoformat() if i.updated_at else ""
        rows.append(row)
    return rows


def group_of(a: Account) -> str:
    if a.type in ("Equity",):
        return "Equity"
    if a.type in ("Income", "Other Income"):
        return "Income"
    if a.type in ("Expense", "Other Expense", "Cost of Goods Sold"):
        return "Expense"
    return "Liability" if re.search("Liabilit|Payable|Credit Card", a.type) else "Asset"


def line_name(key: str) -> str:
    return next((x[2] or x[3] for x in spec("s3") if x[0] == key), "")


def _accounts(b: Books, page, cols) -> list[Row]:
    have, rows = ledger.balances(b, b.today), []
    from .models import Paper
    papers = {r["about"]: r["n"] for r in Paper.objects.filter(book=b.book, about__startswith="coa:").values("about").annotate(n=Count("id"))}
    for a in sorted(b.accounts.values(), key=lambda a: (a.position, a.pk)):
        v = have.get(a.key, ZERO)
        row = Row(a.key, of=a, tags={"Active Accounts" if a.active else "Inactive Accounts", group_of(a) + " Accounts"})
        if not a.line:
            row.tags.add("Not mapped")
        _put(cols, row, {"Account Name": ({"t": a.name, "k": "lock" if a.system else "l"}, a.name), "Account Code": a.code, "Account Type": a.type, "Statement line": line_name(a.line), "Documents": str(papers.get(f"coa:{a.key}", "")),
                         "Parent Account Name": b.account_of[a.parent_id].name if a.parent_id else "", "Closing Balance": (drcr(v), v)})
        row.keys["Type"] = a.type
        rows.append(row)
    return rows


def _assets(b: Books, page, cols) -> list[Row]:
    from . import assets
    rows = []
    for a in Asset.objects.filter(book=b.book).select_related("type"):
        done = assets.depreciated(a, b.today)
        now = a.cost - done if a.status in ("Active", "Draft") else ZERO
        tag = {"Active": "Asset Register", "Draft": "Draft Asset"}.get(a.status, a.status)
        row = Row(a.key, of=a, tags={tag} | ({"Fully Depreciated"} if a.status == "Active" and now <= a.residual else set()))
        _put(cols, row, {"Name": (L(a.name), a.name), "Fixed Asset #": a.number, "Fixed Asset Type": a.type.name if a.type else "", "Purchase Date": (date(a.date), str(a.date)), "Purchase Price": (fm(a.cost), a.cost),
                         "Accumulated Depreciation": (fm(done), done), "Current Value": (fm(now), now), "Status": S(a.status)})
        rows.append(row)
    return rows


def _simple(b: Books, page, cols) -> list[Row]:
    rows = []
    hours = _project_hours(b) if page == "projects" else {}
    for x in Simple.objects.filter(book=b.book, page=page):
        o, d = {}, {**x.data, **hours.get(x.name, {})}
        for c in cols:
            v = d.get(c, "")
            if c == "Status":
                v = S(x.status)
            elif c.endswith("Date") and v:
                v = (date(v), str(v))
            elif re.search("Amount|^Income$|^Expense$|^Profit$", c) and v not in ("", None):
                v = (fm(v), D(v))
            elif c in RIGHT and v not in ("", None) and c != "Time":
                v = (str(v), D(v) if re.fullmatch(r"-?[\d.,]+", str(v)) else str(v))
            o[c] = v
        first = cols[0]
        shown = date(d.get(first)) if first.endswith("Date") else d.get(first) or x.name
        o[first] = (L(shown), str(d.get(first) or x.name))
        row = Row(x.key, of=x, tags={x.status, str(d.get("Type") or ""), f"{x.status} Projects"})
        _put(cols, row, o)
        rows.append(row)
    return rows


def minutes(text) -> int:
    m = re.fullmatch(r"\s*(\d{1,3}):(\d{2})\s*", str(text or ""))
    if m:
        return int(m[1]) * 60 + int(m[2])
    return int(D(text) * 60) if re.fullmatch(r"\s*\d+(\.\d+)?\s*", str(text or "")) else 0


def hhmm(n: int) -> str:
    return f"{n // 60:02d}:{n % 60:02d}"


def _project_hours(b: Books) -> dict:
    """Hours of the projects, added up from the time sheet."""
    out = {}
    got = defaultdict(lambda: defaultdict(int))
    for t in Simple.objects.filter(book=b.book, page="timesheet"):
        if t.data.get("counted"):  # its hours stand in the project already (demo client, import)
            continue
        k, m = got[t.data.get("Project")], minutes(t.data.get("Time"))
        k["all"] += m
        if t.status != "Non-Billable":
            k["bill"] += m
            k["done" if t.status == "Invoiced" else "open"] += m
    for p in Simple.objects.filter(book=b.book, page="projects"):
        k = got.get(p.name)
        if k is None:
            continue
        rate, old = D(p.data.get("Rate Per Hour")), lambda c: minutes(p.data.get(c))  # noqa: E731
        out[p.name] = {"Logged Hours": hhmm(old("Logged Hours") + k["all"]), "Billable Hours": hhmm(old("Billable Hours") + k["bill"]), "Billed Hours": hhmm(old("Billed Hours") + k["done"]),
                       "Unbilled Hours": hhmm(old("Unbilled Hours") + k["open"])}
        if rate:
            out[p.name]["Unbilled Amount"] = str(D(p.data.get("Unbilled Amount")) + rate * k["open"] / 60)
    return out


def rows_of(b: Books, page: str, a: Access, only=None) -> list[Row]:
    cols = page_spec(page)["cols"]
    if page in TY:
        return _documents(b, page, cols, only)
    if page in ("customers", "vendors"):
        return _parties(b, page, cols)
    if page == "items":
        return _items(b, page, cols, a)
    if page == "coa":
        return _accounts(b, page, cols)
    if page == "assets":
        return _assets(b, page, cols)
    if page in SIMPLE:
        return _simple(b, page, cols)
    raise BusinessRuleError("This page is not there.", code="not_found", status_code=404)


# ------------------------------------------------ own views

CONDITIONS = ("is", "is not", "contains", "does not contain", "starts with", "is empty", "is not empty", "is more than", "is less than")


def _holds(row: Row, c: dict) -> bool:
    have, want = row.keys.get(c["f"], ""), str(c.get("v") or "").strip()
    text, w, how = str(have).lower(), want.lower(), c["c"]
    shown = row.cells.get(c["f"], "")
    seen = (shown["t"] if isinstance(shown, dict) else str(shown)).lower()
    if how in ("is more than", "is less than"):
        from .text import read_date
        if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
            x = read_date(want, dt.date.today())
            return bool(x) and ((text > str(x)) if how == "is more than" else (text < str(x)))
        try:
            return D(text or 0) > D(want) if how == "is more than" else D(text or 0) < D(want)
        except ArithmeticError:
            return False
    return {"is": w in (text, seen), "is not": w not in (text, seen), "contains": w in text or w in seen, "does not contain": w not in text and w not in seen, "starts with": seen.startswith(w) or text.startswith(w),
            "is empty": not seen.strip(), "is not empty": bool(seen.strip())}[how]


def pattern(text: str, n: int):
    """(1 AND 2) OR 3, as a function of the answers. Without a pattern all lines must hold."""
    text = (text or "").strip() or " AND ".join(str(i + 1) for i in range(n))
    words = re.findall(r"\d+|\(|\)|AND|OR", text.upper())
    if "".join(words) != re.sub(r"\s", "", text.upper()):
        raise BusinessRuleError("The pattern may hold only numbers, AND, OR and brackets, for example (1 AND 2) OR 3.")
    at = 0

    def either():
        nonlocal at
        parts = [both()]
        while at < len(words) and words[at] == "OR":
            at += 1
            parts.append(both())
        return lambda v: any(p(v) for p in parts)

    def both():
        nonlocal at
        parts = [one()]
        while at < len(words) and words[at] == "AND":
            at += 1
            parts.append(one())
        return lambda v: all(p(v) for p in parts)

    def one():
        nonlocal at
        if at >= len(words):
            raise BusinessRuleError("The pattern ends too early.")
        w = words[at]
        at += 1
        if w == "(":
            inner = either()
            if at >= len(words) or words[at] != ")":
                raise BusinessRuleError("A bracket of the pattern is not closed.")
            at += 1
            return inner
        if not w.isdigit() or not 1 <= int(w) <= n:
            raise BusinessRuleError(f"The pattern names line {w}, but there are {n} lines.")
        return lambda v: v[int(w) - 1]
    f = either()
    if at < len(words):
        raise BusinessRuleError("The pattern cannot be read. Write it for example as (1 AND 2) OR 3.")
    return f


def said_name(a: Access) -> str:
    return a.user.get_full_name() or a.user.username


def own_views(b: Books, page: str, a: Access) -> list[dict]:
    mine = [{**v, "mine": True} for v in (a.seat.data.get("views") or {}).get(f"{b.book.pk}:{page}", [])]
    return mine + [{**v, "mine": v.get("by") == a.user.pk} for v in (b.setting("views") or {}).get(page, []) if v["who"] == "Everyone" or said_name(a) in (v.get("users") or []) or v.get("by") == a.user.pk]


def _in_view(view: str, own: dict | None):
    if own:
        f = pattern(own.get("pattern"), len(own["lines"]))
        return lambda r: f([_holds(r, c) for c in own["lines"]])
    return (lambda r: True) if view.startswith("All") else (lambda r: view in r.tags)


def _key(v):
    return (0, v, "") if isinstance(v, (int, type(ZERO))) else (1, 0, str(v).lower())


def _filtered(b, page, a, rows, q: dict) -> tuple[list[Row], str, tuple]:
    z, own = page_spec(page), {v["name"]: v for v in own_views(b, page, a)}
    view = q.get("view") if q.get("view") in (*z["views"], *own) else z["views"][0]
    out = [r for r in rows if _in_view(view, own.get(view))(r)]
    text = (q.get("q") or "").strip().lower()
    if text:
        out = [r for r in out if text in " ".join(f"{k} {c['t'] if isinstance(c, dict) else c}" for k, c in zip(map(str, r.keys.values()), r.cells.values())).lower()]
    col, way = q.get("sort") or ("Date" if "Date" in z["cols"] else ""), -1 if q.get("dir", "-1" if not q.get("sort") else "1") == "-1" else 1
    if col:
        out.sort(key=lambda r: (_key(r.keys.get(col, "")), getattr(r.of, "pk", 0)), reverse=way < 0)
    return out, view, (col, way)


def columns(page: str, a: Access, view: dict | None = None) -> list[dict]:
    """The columns with what this person moved, hid or made wider. An own view can have columns of its own."""
    cols = page_spec(page)["cols"]
    if view and view.get("cols"):
        return [{"c": c, "r": c in RIGHT, **({} if c in view["cols"] else {"off": True})} for c in [*(c for c in view["cols"] if c in cols), *(c for c in cols if c not in view["cols"])]]
    own = {c["c"]: c for c in (a.seat.data.get("cols") or {}).get(page, []) if c["c"] in cols}
    order = [*own, *(c for c in cols if c not in own)]
    return [{"c": c, "r": c in RIGHT, **{k: v for k, v in own.get(c, {}).items() if k in ("w", "off")}} for c in order]


def show(b: Books, page: str, a: Access, q: dict) -> dict:
    a.need(page)
    z = page_spec(page)
    rows = rows_of(b, page, a)
    out, view, (col, way) = _filtered(b, page, a, rows, q)
    try:
        pg = max(0, min(int(q.get("pg") or 0), max(0, (len(out) - 1) // PER_PAGE)))
    except ValueError:
        pg = 0
    part = out[pg * PER_PAGE:(pg + 1) * PER_PAGE]
    views = [{"name": v, "n": len(rows) if v.startswith("All") else sum(v in r.tags for r in rows)} for v in z["views"]]
    views += [{"name": v["name"], "n": sum(map(_in_view(v["name"], v), rows)), "own": True, "mine": v["mine"], "fav": v.get("fav", False)} for v in own_views(b, page, a)]
    cols = columns(page, a, next((v for v in own_views(b, page, a) if v["name"] == view and view not in z["views"]), None))
    return {"page": page, "title": z["title"], "one": z["one"], "view": view, "views": views, "sort": col if q.get("sort") else "", "dir": way, "n": len(out), "all": len(rows), "pg": pg, "per": PER_PAGE,
            "cols": cols, "rows": [{"id": r.id, "v": [r.cells[c["c"]] for c in cols if not c.get("off")]} for r in part],
            "ids": [r.id for r in out] if len(out) <= 5000 else [], "menu": menu(b, page, a), "bulk": bulk(page, a), "new": a.can(page, "c"), "sorts": [s for s in z["sort"]]}


def menu(b: Books, page: str, a: Access) -> list[str]:
    """The list menu. What the role may not do is left out."""
    return [g for g in page_spec(page)["gear"] if g != "Sort by" and not (g.startswith("Import") and not a.can(page, "c")) and not (g.startswith("Export") and not a.may("Export data to a file"))]


def bulk(page: str, a: Access) -> list[str]:
    need = {"Delete": "d", "Merge": "e", "Bulk Update": "e", "Mark as Active": "e", "Mark as Inactive": "e", "Publish": "c"}
    return [x for x in page_spec(page)["bulk"] if need.get(x, "v") in a.of(page)]


def strip(b: Books, page: str, a: Access, q: dict, key: str) -> dict:
    """The short list beside an open record."""
    rows, view, _ = _filtered(b, page, a, rows_of(b, page, a), q)
    at = next((n for n, r in enumerate(rows) if r.id == key), 0)
    first = max(0, min(at - 40, len(rows) - 80))
    return {"view": view, "n": len(rows), "rows": [_mini(page, r) for r in rows[first:first + 80]]}


def _mini(page: str, r: Row) -> dict:
    c = lambda *names: next((r.cells[n] for n in names if r.cells.get(n)), "")  # noqa: E731
    text = lambda v: v["t"] if isinstance(v, dict) else v  # noqa: E731
    cols = page_spec(page)["cols"]
    name = text(c("Customer Name", "Vendor Name", "Name", "Account Name", "Expense Account", "Profile Name", cols[0]))
    small = f"{r.of.number}{' | ' if r.of.number and r.cells.get('Date') else ''}{r.cells.get('Date', '')}" if page in TY else text(c("Account Type", "SKU", "GST Treatment", "Fixed Asset Type"))
    return {"id": r.id, "name": name, "amt": text(c("Amount", "Receivables", "Payables", "Current Value", "Closing Balance", "Stock on Hand")), "small": small, "state": text(c("Status", "Order Status"))}

