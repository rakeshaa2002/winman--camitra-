"""
What opens a form with something in it (`opening`), and the small tools beside its table (`tool`): Itemize, Add Items in Bulk, Include
Unbilled Items, Include Open Sales Orders, Add Landed Cost, copies and totals.
"""
from __future__ import annotations

import re

from . import forms, groups, links, projects, stock
from .access import Access
from .books import Books, balance, day, live
from .models import Document, Simple
from .spec import options
from .sums import D, ZERO, r2
from .text import date, fm, num


def project_of(b: Books, key: str) -> Simple | None:
    return Simple.objects.filter(book=b.book, page="projects", key=key).first() if key else None


def _customer(b: Books, p: Simple | None) -> str:
    if p is None:
        return ""
    return p.data.get("cust") or next((x.key for x in b.parties.values() if x.kind == "c" and x.name == p.data.get("Customer Name")), "")


def _for(b: Books, a: Access, s: dict, party: str):
    s["v"][forms.party_label(s["page"])] = party
    forms.pick_party(b, a, s)


def opening(b: Books, a: Access, s: dict, q: dict):
    """The addresses that other pages send a person to."""
    page, v = s["page"], s["v"]
    add: list[dict] = []
    d = b.document(q.get("debit"))
    if d and page == "invoices":
        on, no = v["Invoice Date"], v["Invoice#"]
        forms.load(b, a, s, d, True)
        v.update({"Invoice Date": on, "Invoice#": no, "Invoice Type": "Debit Note"})
        s["debit"] = d.key
        s["hint"] = f"Debit note against invoice {d.number} of {date(d.date)}. Keep only what is charged more."
    d = b.document(q.get("of"))
    if d and page == "eway":
        v.update({"Document Type": {"creditnote": "Credit Notes", "challan": "Delivery Challans"}.get(d.kind, "Invoices"), "Customer Name": b.party_of[d.party_id].key, "Invoice#": d.key})
    elif d and page == "boe":
        v["Bill#"] = d.key
    if q.get("item") in b.items and page == "adjust":
        s["lines"] = [{"item": q["item"], "nq": ""}]
    p = project_of(b, q.get("project"))
    if p:
        if page == "timesheet":
            v["Project Name"] = p.name
        elif page == "expenses":
            v.update({"Projects": p.name, "Customer Name": _customer(b, p)})
        else:
            _for(b, a, s, _customer(b, p))
            v["Project"] = p.name
            if page == "invoices":
                add = project_lines(b, p, day(q.get("to")), bool(int(q.get("exp") or 0)), q.get("sort") or "")
                if not add:
                    s["hint"] = f"{p.name} has nothing unbilled up to {date(q.get('to') or b.today)}."
    d = b.document(q.get("bill"))
    if d and page == "invoices":
        add = [x[1] for x in unbilled(b, v.get("Customer Name")) if x[1]["src"].startswith(d.key + ":")]
    if add:
        s["lines"] = add + [{}]
    if page in forms.MONEY_PAGES and q.get("bills"):
        s["bulk"], s["touched"] = 1, 1
        docs = [x for x in map(b.document, q["bills"].split(",")) if x and x.kind in forms.MONEY_PAGES[page][3] and balance(x) > 0]
        s["al"] = {x.key: {"amt": num(balance(x)), "tds": ""} for x in docs}
        v[forms.MONEY_PAGES[page][1]] = num(sum((balance(x) for x in docs), ZERO))
    if q.get("mode"):
        v["Payment Mode"] = next((m for m in options("mode") if m.startswith(q["mode"])), v.get("Payment Mode"))
        if q["mode"] == "Cheque":
            from .save import next_cheque
            v["chq no"], v["chq date"] = next_cheque(b, v.get("Paid Through") or ""), str(b.today)


# ------------------------------------------------ what can still be billed

def project_lines(b: Books, p: Simple, to, expenses: bool, sort: str) -> list[dict]:
    """The unbilled time of a project and, when wanted, its expenses, as lines of an invoice."""
    out = projects.lines(b, p, to, sort)
    if expenses:
        out += [x for _, x in unbilled(b, _customer(b, p)) if b.document(x["src"].rpartition(":")[0]).data.get("proj") in (p.name, p.key)]
    return out


def unbilled(b: Books, party: str) -> list[tuple[list[str], dict]]:
    """Expenses and bill lines that this customer has to pay for: what a person reads, and the line of the invoice."""
    out = []
    if not party:
        return out
    markup = 1 + D(b.setting("markup")) / 100
    for x in Document.objects.filter(book=b.book, kind="expense", status="Unbilled", data__cust=party).order_by("date", "id"):
        name = ", ".join(b.account_of[l.account_id].name for l in x.lines.all() if l.account_id)
        gst = next((l.gst for l in x.lines.all() if l.gst is not None), None)
        out.append(([x.data.get("ref") or x.number or "Expense", "Expense", date(x.date), name, fm(x.sub)], {"desc": f"{name}, {date(x.date)}", "acc": next((b.account_of[l.account_id].key for l in x.lines.all() if l.account_id), "sales"), "qty": "1", "rate": num(r2(x.sub * markup)),
                                                                                                                     "gst": num(gst) if gst is not None else forms.default_tax(b), "src": f"{x.key}:0"}))
    for x in Document.objects.filter(book=b.book, kind="bill", lines__data__cust=party).distinct().order_by("date", "id"):
        if not live(x):
            continue
        for l in x.lines.all():
            if l.data.get("cust") != party or not l.data.get("billable") or (x.data.get("charged") or {}).get(str(l.n)):
                continue
            i = b.item_of.get(l.item_id)
            line = {"qty": num(l.qty), "gst": num(l.gst) if l.gst is not None else "", "src": f"{x.key}:{l.n}"}
            line.update({"item": i.key, "rate": num(i.rate or l.rate), "hsn": i.hsn} if i else {"desc": l.text or b.account_of[l.account_id].name, "acc": b.account_of[l.account_id].key, "rate": num(r2(l.net / (l.qty or 1) * markup))})
            out.append(([x.number, "Bill", date(x.date), i.name if i else line["desc"], fm(l.net)], line))
    return out


# ------------------------------------------------ the tools

def _win(do: str, title: str, fields=(), yes="Add", **x) -> dict:
    return {"win": {"do": do, "title": title, "fields": list(fields), "yes": yes, **x}}


def _put(s: dict, lines: list[dict]):
    """New lines stand before the empty one at the end."""
    full = [l for l in s["lines"] if l.get("item") or l.get("acc") or l.get("desc") or l.get("head")]
    s["lines"] = full + lines + [{}]


def tool(b: Books, a: Access, s: dict, do: str, v: dict | None) -> dict:
    """Answers with a window, or with nothing: then the form has changed."""
    f = TOOLS.get(do)
    if f is None:
        forms.stop(f"{do}: this is not possible here")
    return f(b, a, s, do, v) or {}


def _itemize(b, a, s, do, v):
    if s["g"].get("Itemize") is None:
        o = s["v"]
        s["g"]["Itemize"] = [[o.get("Expense Account") or "", "", o.get("Amount") or "", o.get("Tax") or ""], ["", "", "", ""]]
    else:
        r = (s["g"].pop("Itemize") or [["", "", "", ""]])[0]
        s["v"].update({"Expense Account": r[0], "Amount": r[2], "Tax": r[3] if len(r) > 3 else ""})


def _address(b, a, s, do, v):
    s["v"]["Shipping Address"] = s["v"].get("Billing Address") or ""


def _total(b, a, s, do, v):
    at = 2 if do == "total_sell" else 3
    s["v"]["Selling Price" if at == 2 else "Cost Price"] = num(sum((D(r[1]) * D(r[at]) for r in s["g"].get("Associated Items") or [] if len(r) > at), ZERO))


def _bulk(b, a, s, do, v):
    buy = forms.scope(s)
    if v is None:
        have = stock.on_hand(b)
        rows = [{"key": i.key, "v": [i.name, i.sku, f"{num(have.get(i.pk, (ZERO,))[0])} {i.unit}" if i.track else "", fm(D(forms.price_of(b, s, i, buy)))], "amt": ""} for i in sorted(b.items.values(), key=lambda i: i.name.lower()) if i.active and not i.data.get("nobuy" if buy else "nosale")]
        return _win(do, do, table={"cols": [["Item", 0], ["SKU", 0], ["Stock", 1], ["Rate", 1], ["Quantity", 1]], "rows": rows}, wide=1, search=1)
    got = [(b.items.get(k), n) for k, n in (v.get("rows") or {}).items() if D(n)]
    if not got:
        forms.stop("Type a quantity")
    _put(s, [{"item": i.key, "qty": num(n), "rate": forms.price_of(b, s, i, buy), "gst": "" if i.gst is None else num(i.gst), "hsn": i.hsn} for i, n in got if i])


def _party(s) -> str:
    x = s["v"].get(forms.party_label(s["page"]))
    if not x:
        forms.stop("Choose the customer first", forms.party_label(s["page"]))
    return x


def _unbilled(b, a, s, do, v):
    rows = unbilled(b, _party(s))
    name = b.parties[_party(s)].name
    for p in Simple.objects.filter(book=b.book, page="projects"):
        if _customer(b, p) == _party(s):
            rows += [([p.name, "Time", "", l["desc"], fm(D(l["qty"]) * D(l["rate"]))], l) for l in project_lines(b, p, None, False, "")]
    used = {l.get("src") for l in s["lines"]}
    rows = [r for r in rows if r[1]["src"] not in used]
    if not rows:
        forms.stop(f"{name} has no unbilled expenses, bill lines or hours")
    if v is None:
        return _win(do, do, table={"cols": [["Number", 0], ["Type", 0], ["Date", 0], ["Details", 0], ["Amount", 1]], "rows": [{"key": l["src"], "v": t, "tick": True} for t, l in rows]}, wide=1)
    _put(s, [l for _, l in rows if (v.get("rows") or {}).get(l["src"])])


def _orders(b, a, s, do, v):
    used = {str(l.get("src") or "").rpartition(":")[0] for l in s["lines"]}
    docs = [d for d in Document.objects.filter(book=b.book, kind="salesorder", party=b.parties[_party(s)], status="Open").order_by("date", "id") if d.key not in used]
    if not docs:
        forms.stop(f"{b.parties[_party(s)].name} has no open sales order")
    if v is None:
        return _win(do, do, table={"cols": [["Number", 0], ["Date", 0], ["Amount", 1]], "rows": [{"key": d.key, "v": [d.number, date(d.date), fm(d.total)], "tick": len(docs) == 1} for d in docs]})
    out = []
    for d in docs:
        if (v.get("rows") or {}).get(d.key):
            done, gone = links.order_done(d), d.data.get("gone") or {}
            for n, l in enumerate(b.as_dict(d)["lines"]):
                rest = D(l["qty"]) - D(done.get(str(n))) - D(gone.get(str(n)))
                if rest > 0:
                    out.append({**forms._line(l), "qty": num(rest), "src": f"{d.key}:{n}"})
            s["v"]["Order Number"] = s["v"].get("Order Number") or d.number
    _put(s, out)


def _landed(b, a, s, do, v):
    if not any(l.get("item") for l in s["lines"]):
        forms.stop("Enter the goods first. The cost is added to them.")
    acc = next((k for k in ("freight", "transport", "cogs") if k in b.accounts), "")
    if v is None:
        return _win(do, do, [{"key": "acc", "l": "Account", "k": "account", "a": "expense", "v": acc, "text": b.accounts[acc].name if acc else "", "must": True}, {"key": "amt", "l": "Amount", "k": "money", "v": "", "must": True},
                             {"key": "gst", "l": "Tax", "k": "tax", "a": "", "v": forms.default_tax(b), "text": f"GST{forms.default_tax(b)}"}], note="Freight, loading and the like on this bill. The amount joins the cost of the goods in the ratio of their value.")
    if not v.get("acc"):
        forms.stop("Choose the account", "acc")
    if D(v.get("amt")) <= 0:
        forms.stop("Enter the amount", "amt")
    _put(s, [{"acc": v["acc"], "desc": "Landed cost", "qty": "1", "rate": num(v["amt"]), "gst": v.get("gst") or "", "landed": 1}])


def _import_tasks(b, a, s, do, v):
    """Tasks of another project, with their rates and budgets. What is there already stays."""
    have = [p for p in Simple.objects.filter(book=b.book, page="projects").exclude(key=s.get("key") or "") if projects.grid(p, "Task") or p.data.get("table")]
    if not have:
        forms.stop("No other project has tasks")
    if v is None:
        return _win(do, "Import tasks", [{"key": "p", "l": "Project", "k": "list", "a": "project", "v": "", "must": True}], yes="Import")
    p = next((p for p in have if p.name == v.get("p")), None)
    if p is None:
        forms.stop("Choose the project", "p")
    key = next(forms.grid_key(f) for f in forms.fields_of("projects") if f["l"].startswith("Task Name"))
    rows = [r for r in s["g"].get(key) or [] if any(str(c).strip() for c in r if not isinstance(c, bool))]
    names = {str(r[0]).lower() for r in rows}
    rows += [list(r) for r in projects.grid(p, "Task") or [[r[0], "", "", "", True] for r in (p.data.get("table") or [])[1:]] if str(r[0]).lower() not in names]
    s["g"][key] = rows


def _paste(b, a, s, do, v):
    """Lines copied from Excel, from the cell in which they were pasted. Names are looked up in the lists; what is not found stays empty and is named."""
    from .text import read_date
    g, r0, c0 = str(v.get("g") or ""), int(v.get("r") or 0), int(v.get("c") or 0)
    t = forms.table(b, a, s) or {}
    cols = t["cols"] if t.get("key") == g else next((forms.grid_columns(s, f) for f in forms.fields_of(s["page"], s["tab"]) if f["k"] in ("table", "bills") and forms.grid_key(f) == g), None)
    if cols is None or len(v.get("rows") or []) > 1000:
        forms.stop("At most 1,000 lines can be pasted at a time" if cols else "Nothing can be pasted here")
    look = lambda have, *names: {" ".join(str(getattr(x, n) or "").lower().split()): x.key for x in have.values() for n in names if getattr(x, n)}  # noqa: E731
    by, missing = {"account": look(b.accounts, "code", "name"), "party": look(b.parties, "name"), "item": look(b.items, "sku", "name")}, []
    rows = s["g"].setdefault(g, [])
    for n, line in enumerate(v["rows"]):
        while len(rows) <= r0 + n:
            rows.append([""] * len(cols))
        row = rows[r0 + n]
        row += [""] * (len(cols) - len(row))
        for m, raw in enumerate(line):
            if c0 + m >= len(cols):
                break
            k, text = cols[c0 + m]["k"].split(" ")[0], str(raw).strip()
            got = text
            if text and k in by:
                got = by[k].get(" ".join(text.lower().split()), "")
            elif text and k == "date":
                got = read_date(text, b.today)
                got = str(got) if got else ""
            elif text and k == "num":
                digits = re.sub(r"[,\s\u20b9]|^Rs\.?", "", text)
                got = digits if re.fullmatch(r"-?\d*\.?\d+", digits) else ""
            elif text and k == "tax":
                digits = re.search(r"\d+(\.\d+)?", text)
                got = num(digits[0]) if digits else ""
            elif k == "tick":
                got = text.lower() in ("yes", "y", "true", "1", "x")
            if text and got == "":
                missing.append(text)
            row[c0 + m] = got
    if missing:
        names = list(dict.fromkeys(missing))
        s["said"] = f"Not found or not readable, so left empty: {', '.join(names[:6])}" + (f" and {len(names) - 6} more" if len(names) > 6 else "")


TOOLS = {"itemize": _itemize, "copy_all": groups.copy_all, "import_tasks": _import_tasks, "paste": _paste, "copy_address": _address, "total_sell": _total, "total_cost": _total, "Add Items in Bulk": _bulk, "Include Unbilled Items": _unbilled, "Include Open Sales Orders": _orders, "Add Landed Cost": _landed}
