"""What the dropdowns offer (brief, C7 and Part L): [value, text, small grey text, heading]. The name of the list stands in the spec."""
from __future__ import annotations

import re

from apps.core.models import User

from . import forms, stock
from .access import Access
from .books import Books, balance, day, live
from .ledger import balances
from .lists import drcr, state_name, tds_text, seen
from .models import Document, Simple
from .spec import options, spec
from .sums import D, ZERO
from .text import date, fm, num

GROUPS = {"bank": ("Cash", "Bank", "Credit Card", "Payment Clearing"), "income": ("Income", "Other Income"), "cost": ("Cost of Goods Sold", "Expense", "Other Expense"), "pl": ("Income", "Other Income", "Cost of Goods Sold", "Expense", "Other Expense"),
          "asset": ("Fixed Asset", "Other Asset", "Contra Asset", "Accumulated Depreciation"), "equity": ("Equity",), "receivable": ("Accounts Receivable",), "payable": ("Accounts Payable",), "stock": ("Stock",)}
NEW = {"ledger": "coa", "party": "customers", "item": "items", "account": "coa", "list assettype": "assettypes", "list pricelist": "pricelists", "list project": "projects", "list terms": "terms", "tags": "tags", "list godown": "godowns", "list task": "tasks"}
NAMES = {"customers": "New Customer", "vendors": "New Vendor", "items": "New Item", "coa": "New Account", "assettypes": "New Asset Type", "pricelists": "New Price List", "projects": "New Project", "terms": "New Payment Term", "tags": "New Cost Centre", "godowns": "New Godown", "tasks": "New Task"}


def pick(b: Books, a: Access, kind: str, arg: str, q: dict) -> dict:
    items, new = _items(b, a, kind, arg, q), NEW.get(f"{kind} {arg}") or NEW.get(kind)
    if kind == "party":
        new = "vendors" if arg == "vendor" else "customers" if arg != "any" else ""
    if new in ("customers", "vendors", "items", "coa", "projects", "pricelists") and not a.can(new, "c") or new in ("terms", "tags", "godowns", "tasks", "assettypes") and a.role not in ("Partner", "Manager", "Senior"):
        new = ""
    return {"items": items, "new": new, "newText": NAMES.get(new, "")}


def accounts(b: Books, arg: str, all_=False) -> list[list]:
    types = GROUPS.get(arg)
    if arg == "expense":  # what a bill, an expense or a journal line may stand on: everything but money, parties and stock
        ok = lambda x: x.type not in ("Accounts Receivable", "Accounts Payable", "Stock", "Cash", "Bank", "Payment Clearing", "Income")  # noqa: E731
    elif types:
        ok = lambda x: x.type in types  # noqa: E731
    elif arg == "vendadv":
        ok = lambda x: x.key == "vendadv"  # noqa: E731
    else:
        ok = lambda x: True  # noqa: E731
    rows = [x for x in b.accounts.values() if (x.active or all_) and ok(x)]
    order = {t: n for n, t in enumerate(options("accType"))}
    if arg == "expense":
        order = {**order, **{t: n - 100 for n, t in enumerate(("Expense", "Cost of Goods Sold", "Other Expense", "Fixed Asset"))}}
    rows.sort(key=lambda x: (order.get(x.type, 99), x.position, x.pk))
    return [[x.key, x.name, " ".join(y for y in (x.code, f"under {b.account_of[x.parent_id].name}" if x.parent_id else "") if y), x.type] for x in rows]


def _items(b: Books, a: Access, kind: str, arg: str, q: dict) -> list[list]:
    on = day(q.get("date")) or b.today
    if kind == "party":
        want = {"customer": "c", "vendor": "v"}.get(arg)
        if arg == "ecom":
            return [[p.key, p.name, p.gstin, ""] for p in b.parties.values() if p.active and (p.data.get("v") or {}).get("E-Commerce Operator")]
        return [[p.key, p.name, " | ".join(y for y in (p.gstin, state_name(p.state), p.company if p.company != p.name else "") if y), "" if want else {"c": "Customers", "v": "Vendors"}[p.kind]] for p in sorted((p for p in b.parties.values() if p.active and (not want or p.kind == want) and seen(b, "customers", p)), key=lambda p: (p.kind, p.name.lower()))]
    if kind == "account":
        rows = accounts(b, arg if arg != "same" else "all")
        if arg == "same":
            rows = [r for r in rows if r[3] == q.get("type") and r[0] != q.get("key")]
        if arg == "bank" and a.part("Banking"):
            have = balances(b, on)
            rows = [[r[0], r[1], f"Balance {drcr(have.get(r[0], ZERO))}", r[3]] for r in rows]
        return rows
    if kind == "ledger":
        from .accountant import ledgers
        return ledgers(b, arg, on)
    if kind == "item":
        have, out = stock.on_hand(b), []
        for i in sorted(b.items.values(), key=lambda i: i.name.lower()):
            if not i.active or arg == "track" and not i.track or arg == "sell" and i.data.get("nosale") or arg == "buy" and i.data.get("nobuy"):
                continue
            n = have.get(i.pk, (ZERO,))[0]
            price = i.cost if arg == "buy" else i.rate
            out.append([i.key, i.name, " | ".join(y for y in (i.sku, f"Stock {num(n)} {i.unit}" if i.track else i.kind, f"Rate {fm(price)}" if arg != "buy" or a.may("See cost price and profit") else "", i.hsn) if y), ""])
        return out
    if kind == "tax" or kind == "list" and arg == "tax":
        name = "IGST" if arg == "inter" else "GST"
        return [["", "No tax", "Exempt, non-GST or out of scope", ""]] + [[r, f"{name}{r}", f"{r}%" if arg == "inter" else f"CGST {num(D(r) / 2)}% + SGST {num(D(r) / 2)}%", ""] for r in forms.gst_rates(on)]
    if kind == "tags":
        return [["", "None", "", ""]] + [[c, c, "", ""] for c in b.setting("cost_centres") or []]
    if kind == "user":
        own = [u.get_full_name() or u.username for u in User.objects.filter(firm_id=b.book.firm_id, is_active=True).order_by("first_name", "username")]
        people = [p[0] if isinstance(p, list) else p.get("name") for p in b.setting("people") or []]
        return [[n, n, "", ""] for n in dict.fromkeys([*own, *b.setting("salespersons", []), *people]) if n]
    if kind == "choice":
        return [[x, x, "", ""] for x in arg.split(", ") if x]
    return _list(b, a, arg, q, on)


def _list(b: Books, a: Access, arg: str, q: dict, on) -> list[list]:
    if arg == "state":
        return [[s[:2], s[5:], s[:2], ""] for s in options("state")]
    if arg == "tds":
        return [["", "No TDS", "", ""]] + [[t[0], tds_text(t[0]), f"{num(t[3])}% company, {num(t[4])}% others" if t[3] is not None and t[4] is not None else "", ""] for t in spec("tds")]
    if arg == "hsn":  # the list of the GST network, from the GST part
        from apps.gst.hsn_list import find
        return [[r["value"], r["label"], "", ""] for r in find(q.get("q") or "")["rows"]]
    if arg == "s3":
        return [[r[0], r[1], "", r[2] if len(r) > 2 and isinstance(r[2], str) else ""] for r in spec("s3")]
    if arg == "terms":
        own = [t["name"] for t in b.setting("terms") or []]
        return [[t, t, "", ""] for t in dict.fromkeys([*options("terms"), *own])]
    if arg in ("invoice", "bill"):
        party = b.parties.get(q.get("party") or "")
        kinds = {"invoice": ("invoice", "challan", "creditnote") if q.get("page") == "eway" else ("invoice",), "bill": ("bill",)}[arg]
        if q.get("page") == "eway":
            kinds = {"Invoices": ("invoice",), "Credit Notes": ("creditnote",), "Delivery Challans": ("challan",)}.get(q.get("type") or "", kinds)
        rows = Document.objects.filter(book=b.book, kind__in=kinds).order_by("-date", "-id")
        if party:
            rows = rows.filter(party=party)
        return [["", "None", "", ""]] * (q.get("page") != "eway") + [[d.key, d.number, f"{b.party_of[d.party_id].name}, {date(d.date)}, {fm(d.total)}" + (f", open {fm(balance(d))}" if balance(d) > 0 else ""), ""] for d in rows[:400] if live(d)]
    if arg == "assettype":
        return [[t.name, t.name, f"{t.data.get('life') or 0} months", ""] for t in Simple.objects.filter(book=b.book, page="assettypes")]
    if arg == "pricelist":
        return [["", "None", "", ""]] + [[t.name, t.name, t.data.get("Item Rate") or "", ""] for t in Simple.objects.filter(book=b.book, page="pricelists", status="Active")]
    if arg == "project":
        return [["", "None", "", ""]] * (q.get("page") != "timesheet") + [[t.name, t.name, t.data.get("Customer Name") or "", ""] for t in Simple.objects.filter(book=b.book, page="projects").exclude(status="Inactive")]
    if arg == "task":
        p = Simple.objects.filter(book=b.book, page="projects", name=q.get("project") or "").first()
        own = [r[0] for r in next((rows for k, rows in (p.data.get("tables") or {}).items() if k.startswith("Task")), [])] if p else []
        own += [r[0] for r in (p.data.get("table") or [])[1:]] if p else []
        from .ownwork import tasks
        return [[t, t, "", ""] for t in dict.fromkeys([*own, *(b.setting("tasks") or []), *tasks(b, p)]) if t]
    if arg == "godown":
        return [[g, g, "", ""] for g in b.setting("godowns") or []]
    if arg == "year":
        y = b.today.year - (b.today.month < 4)
        return [[f"Apr {n} - Mar {n + 1}", f"Apr {n} - Mar {n + 1}", "", ""] for n in range(y + 1, y - 4, -1)]
    if arg == "language":
        return [[x, x, "", ""] for x in ("English", "Hindi", "Kannada", "Tamil", "Telugu", "Malayalam", "Marathi", "Gujarati", "Bengali", "Punjabi")]
    if arg in spec("lists"):
        return [[x, x, "", ""] for x in options(arg)]
    return []


def quick(b: Books, a: Access, kind: str, name: str) -> dict:
    """"+ New" of the small lists that are settings."""
    from .forms import stop
    name = re.sub(r"\s+", " ", name or "").strip()
    if a.role not in ("Partner", "Manager", "Senior"):
        stop("The role has no right for this", code="no_right")
    if not name:
        stop("Enter the name")
    key = {"tags": "cost_centres", "godowns": "godowns", "tasks": "tasks"}.get(kind)
    if kind == "terms":
        m = re.search(r"(\d+)", name)
        if not m:
            stop("Write the days in the name, for example Net 20")
        have = b.setting("terms") or []
        if name not in [t["name"] for t in have]:
            b.book.settings = {**b.book.settings, "terms": [*have, {"name": name, "days": int(m[1])}]}
    elif key:
        have = b.setting(key) or []
        if name not in have:
            b.book.settings = {**b.book.settings, key: [*have, name]}
    else:
        stop("This list has no quick entry")
    b.book.save()
    from .store import log
    log(b, "settings", f"{NAMES[kind]}: {name}", "settings")
    return {"value": name, "text": name}
