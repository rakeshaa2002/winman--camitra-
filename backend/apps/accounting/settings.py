"""
The settings of a client (brief, J1 to J3, J9 and J10): what each page shows and what its buttons do. Users, roles and approvals stand
in setpeople.py; backup and export in setdata.py.

A page is a list of blocks that one screen draws:
  {"b": "note" | "warn" | "ok", "t": text}         {"b": "fields", "rows": [fields as in a window]}
  {"b": "grid", "key", "cols", "rows", "add"}      a table to type in; its rows come back as they stand
  {"b": "table", "cols", "rows": [{"key", "v", "sw", "menu", "go"}]}       {"b": "links", "rows": [[text, address]]}
  {"b": "buttons", "rows": [[do, key, text]]}      {"b": "roles" | "template", ...} have a drawing of their own
What was typed is saved with one Save for the page; a switch in a table acts at once.
"""
from __future__ import annotations

import datetime as dt
import re

from apps.core.exceptions import BusinessRuleError

from . import ledger, prefs, records, rules, store
from .access import Access
from .actions import chosen, field, win
from .books import Books, day
from .forms import Ask, gst_rates, stop
from .ledger import is_pl
from .lists import state_name
from .models import AcFirm, Document, Item, NumberSeries, Sent
from .spec import options, page as page_spec, spec
from .sums import D, ZERO
from .text import date, fm, num

# the line of the rights table that a page belongs to (part Settings)
LINE = {"Organisation Profile": "Update organisation profile", "Branches and GSTINs": "Update organisation profile", "Godowns": "Update organisation profile", "Branding": "Update organisation profile", "Customer Portal": "Update organisation profile",
        "Users": "Users", "Roles": "Users", "Approvals": "Users", "GST Settings": "Taxes", "Tax Rates": "Taxes", "Default Tax Preference": "Taxes", "Tax Exemptions": "Taxes", "TDS and TCS Rates": "Taxes", "Payment Terms": "Payment Terms",
        "Currencies": "Manage Integration", "Cost Centres (Reporting Tags)": "Reporting Tags", "Custom Fields": "General preferences", "Invoice Templates": "Templates", "Email Templates": "Email Template", "Reminders": "Automation", "Ready Rules": "Automation",
        "Workflow Rules": "Automation", "Scheduled Reports": "Automation", "Bank Rules of the Firm": "Automation", "Mails": "Email Template", "Export": "Export data", "Data Backup": "Export data", "Import from Tally": "Export data", "Import from Excel": "Export data"}
GO = {"Transaction Locking": "locking", "Activity Logs": "reports/log"}
SERIES = {"invoice": "Invoice", "quote": "Quote", "salesorder": "Sales Order", "challan": "Delivery Challan", "creditnote": "Credit Note", "receipt": "Payment Received", "retainer": "Retainer Invoice", "purchaseorder": "Purchase Order", "payment": "Payment Made",
          "vendorcredit": "Vendor Credit", "journal": "Journal", "expense": "Expense", "selfinvoice": "Self Invoice", "transfer": "Bank Transfer", "adjust": "Inventory Adjustment"}
CUSTOM_PAGES = ["customers", "vendors", "items", "invoices", "quotes", "salesorders", "bills", "expenses", "purchaseorders", "projects"]


def right(a: Access, page: str, letter: str) -> bool:
    if page == "Opening Balances":
        return letter in a.rights.get("Accountant/Opening Balances", a.rights.get("Accountant", a.rights.get("all", "-"))) and a.part("Settings")
    return letter in a.rights.get(f"Settings/{LINE.get(page, 'General preferences')}", a.rights.get("Settings", a.rights.get("all", "-")))


def need(a: Access, page: str, letter: str = "e"):
    if not right(a, page, letter):
        raise BusinessRuleError(f"The role {a.role} has no right for this: {'change' if letter != 'v' else 'see'} {page}.", code="no_right", status_code=403)


def groups() -> list:
    return [[h, [*l, *(["Mails"] if h == "Automation" else [])]] for h, l in spec("settings")]


def show(b: Books, a: Access, name: str, q: dict) -> dict:
    a.need("settings")
    name = {"mails": "Mails"}.get(name, name) or "Organisation Profile"
    every = [x for _, l in groups() for x in l]
    if name not in every:
        raise BusinessRuleError("There is no such page", code="not_found", status_code=404)
    if name in GO:
        return {"page": name, "groups": groups(), "go": GO[name], "blocks": [], "can": False, "buttons": []}
    need(a, name, "v")
    can = right(a, name, "e")
    draw = PAGES.get(name) or _prefs
    blocks = draw(b, a, name, q)
    return {"page": name, "groups": groups(), "can": can, "save": can and any(x["b"] in ("fields", "grid", "template", "roles") and not x.get("fixed") for x in blocks), "buttons": TOP.get(name, []) if can else [], "blocks": blocks}


def do(b: Books, a: Access, name: str, what: str, key: str, v: dict | None, ok: list[str]) -> dict:
    a.need("settings")
    if what in ("Open in the mail program", "Mark as sent", "Done", "Delete mail") and name == "Mails":
        return _mail_do(b, a, what, key)
    need(a, name, "e")
    if what == "Save":
        return (SAVES.get(name) or _prefs_save)(b, a, name, v or {}, ok)
    f = DOES.get(what)
    if f is None:
        raise BusinessRuleError(f"{what}: this is not possible here.")
    return f(b, a, name, key, v, ok)


def keep(b: Books, text: str, old=None, new=None, why="", org: dict | None = None, **settings):
    """Writes settings, with a line in the audit trail."""
    if settings:
        b.book.settings = {**b.book.settings, **settings}
    if org:
        b.book.org = {**b.book.org, **org}
    b.book.save()
    store.bump(b)
    store.log(b, "settings", text, "settings", old=old, new=new, why=why)


# ------------------------------------------------ preferences

def _field(b: Books, a: Access, f: dict) -> dict:
    k, t, v = f["k"], f["t"], None
    if k.startswith("module:"):
        v = a.module(k[7:])
    elif k:
        v = prefs.pref(b, k)
    out = {"key": k or f["l"], "l": f["l"], "k": {"seg": "seg", "list": "list", "tick": "sw", "ticks": "ticks"}.get(t, t), "v": v if v is not None else "", "help": f.get("h") or "", "must": bool(f.get("must"))}
    if t == "seg":
        out["opts"] = f["o"]
        if "on" in f:
            out["v"] = f["on"] if v else next(o for o in f["o"] if o != f["on"])
    elif t in ("list", "ticks"):
        out["opts"] = f.get("o") or options(f["a"])
        if t == "list":
            out["text"] = str(out["v"])
    elif t == "show":
        out["text"] = f.get("v") or {"ar": b.accounts["ar"].name, "ap": b.accounts["ap"].name, "start": date(b.book.start)}.get(f.get("s"), "")
    elif t == "account":
        out.update(chosen(b, "account", v or ""), a="expense")
    elif t == "grid":
        have = {r[0]: r for r in v or []} if f.get("r") else {}
        out.update(k="grid", cols=f["c"], rows=[have.get(x, [x, *[""] * (len(f["c"]) - 1)]) for x in f["r"]] if f.get("r") else v or [], add=bool(f.get("add")))
    return out


def _prefs(b: Books, a: Access, name: str, q: dict) -> list[dict]:
    rows = [_field(b, a, f) for f in spec("prefFields").get(name, [])]
    out = []
    if name == "General":
        out.append({"b": "modules", "rows": [{"key": f"module:{m[0]}", "l": m[0], "help": m[2], "v": a.module(m[0])} for m in spec("modules")], "t": "Modules of this client", "note": "What is off does not show in the menu. What was entered before stays."})
        rows = [r for r in rows if not r["key"].startswith("module:")]
    out.append({"b": "fields", "rows": rows, "wide": 1})
    kind = spec("prefPages").get(name)
    links = [["Number series", "settings/Transaction Number Series"]] if kind else []
    links += [["Approvals", "settings/Approvals"]] if kind else []
    links += [["Own fields", f"settings/Custom Fields?page={page}"] for page in CUSTOM_PAGES if kind and page_spec(page)["title"] == name]
    return out + ([{"b": "links", "rows": links}] if links else [])


def clean(f: dict, v):
    """What came back from the screen, as it is kept."""
    t = f["t"]
    if t == "seg":
        if v not in f["o"]:
            stop(f"Choose: {f['l']}", f["k"])
        return v == f["on"] if "on" in f else v
    if t == "tick":
        return bool(v)
    if t == "ticks":
        return [o for o in f["o"] if o in (v or [])]
    if t == "list":
        if v not in (f.get("o") or options(f["a"])):
            stop(f"Choose: {f['l']}", f["k"])
        return v
    if t == "money":
        if D(v) <= 0:
            stop(f"Enter: {f['l']}", f["k"])
        return num(v)
    if t == "grid":
        return [[str(c or "").strip() for c in r] for r in v or [] if any(str(c or "").strip() for c in r[(1 if f.get("r") else 0):])]
    return str(v or "").strip()


def _prefs_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    had, now, modules = {}, {}, dict(b.setting("modules") or {})
    for f in spec("prefFields").get(name, []):
        k = f["k"]
        if k.startswith("module:") and k in v:
            modules[k[7:]] = bool(v[k])
        elif k and k in v:
            new, old = clean(f, v[k]), prefs.pref(b, k)
            if new != old:
                had[k], now[k] = old, new
    for k in v:
        if name == "General" and k.startswith("module:") and any(m[0] == k[7:] for m in spec("modules")):
            modules[k[7:]] = bool(v[k])
    for m in spec("modules"):
        if m[0] in modules and modules[m[0]] != a.module(m[0]):
            had[f"Module {m[0]}"], now[f"Module {m[0]}"] = not modules[m[0]], modules[m[0]]
    if not now:
        return {"toast": "Nothing was changed"}
    if now.get("upi") and not re.fullmatch(r"[\w.\-]{2,}@[\w.\-]{2,}", now["upi"]):
        stop("A UPI ID looks like name@bank", "upi")
    for k in now:
        if (k.startswith("tell:") or k == "low_mail_to") and any("@" not in x for x in re.split(r"[,; ]+", now[k]) if x):
            stop("This is no mail address", k)
    for r in now.get("mileage_rates") or []:
        if day(r[0]) is None or D(r[1]) <= 0:
            stop("Each rate needs its start date and an amount", "mileage_rates")
    if "costing" in now and "costing" not in ok:
        raise Ask(ask="sure", title="Another valuation method", text=f"All stock values and the cost of sales are worked out again with {now['costing']}. Locked months stay as they are; their difference is booked on the first open day.", yes="Work out again", code="costing")
    if "modules" not in ok:
        busy = [m for m, page in (("Time Tracking", "timesheet"), ("Retainer Invoices", "retainers"), ("Price Lists", "pricelists")) if now.get(f"Module {m}") is False and _used(b, page)]
        if busy:
            raise Ask(ask="sure", title="There are entries", text=f"{', '.join(busy)}: there are entries. They stay in the books and in the reports, but the pages are not in the menu any more.", yes="Switch off", code="modules")
    own = {k: x for k, x in now.items() if not k.startswith("Module ")}
    keep(b, f"Settings changed: {name}", had, now, **own, modules=modules)
    if "costing" in now:
        b.load()
        for i in b.items.values():
            if i.track and not i.method:
                store.after_item(b, i)
        return {"toast": f"All stock values are worked out again with {now['costing']}"}
    return {"toast": "Saved"}


def _used(b: Books, page: str) -> bool:
    from .lists import TY
    from .models import Simple
    return Document.objects.filter(book=b.book, kind=TY[page]).exists() if page in TY else Simple.objects.filter(book=b.book, page=page).exists()


# ------------------------------------------------ the organisation

def _profile(b: Books, a: Access, name: str, q) -> list[dict]:
    o, c = b.book.org, b.book.client
    moved = not Document.objects.filter(book=b.book).exclude(kind="open").exists()
    F = [{"key": "logo", "l": "Organisation Logo", "k": "logo", "v": o.get("logo") or "", "help": "240 x 240 pixels, at most 1 MB"}, field("name", "Organisation Name", v=o.get("name") or c.name, must=True), field("short", "Short name", v=o.get("short") or "", help="For the menu and the mails"),
         {**field("btype", "Business Type", "list", o.get("btype"), must=True, text=o.get("btype") or ""), "opts": options("constitution")}, {**field("industry", "Industry", "list", o.get("industry"), must=True, text=o.get("industry") or ""), "opts": options("industry")},
         field("loc", "Organisation Location", "show", text="India"), field("addr", "Organisation Address", "area", o.get("addr") or c.address), {**field("state", "State", "list", o.get("state"), must=True, a="state", text=state_name(o.get("state"))[5:]), "help": "Decides between CGST with SGST and IGST"},
         field("stub", "Separate payment stub address", "sw", bool(o.get("stub")), help="The address on the slip that a customer sends back with the payment"), *([field("stubaddr", "Payment stub address", "area", o.get("stubaddr") or "")] if o.get("stub") else []),
         field("web", "Website URL", v=o.get("web") or ""), field("phone", "Phone", v=o.get("phone") or c.mobile), field("fax", "Fax", v=o.get("fax") or ""), field("email", "Primary Contact", v=o.get("email") or c.email, help="Sender of all mails"),
         field("ids", "GSTIN, PAN, TAN, CIN, Udyam number", "show", text=" | ".join(x for x in (o.get("gstin"), o.get("pan") or c.pan, o.get("tan"), o.get("cin"), o.get("udyam")) if x) or "-"), field("tan", "TAN", v=o.get("tan") or ""), field("cin", "CIN", v=o.get("cin") or ""), field("udyam", "Udyam number", v=o.get("udyam") or ""),
         {**(field("start", "Books start date", "date", str(b.book.start), must=True) if moved else field("start", "Books start date", "show", text=date(b.book.start))), "help": "" if moved else "There are entries, so it stays"}, field("cur", "Base Currency", "show", text="INR - Indian Rupee"), field("fy", "Fiscal Year", "show", text="April - March"),
         {**field("basis", "Report Basis", "seg", prefs.pref(b, "basis"), must=True), "opts": options("basis")}, field("lang", "Organisation Language", "list", o.get("lang") or "English", a="language", text=o.get("lang") or "English"), field("tz", "Time Zone", "show", text="(GMT 5:30) India Standard Time"), field("df", "Date Format", "show", text="dd-Mon-yyyy")]
    F.append(field("own", "These are the books of our own firm", "sw", bool(b.setting("own")), help="Then the clients of CA Mitra can be added as projects, with their GST and TDS tasks in the time sheet"))
    out = [{"b": "fields", "rows": F}, {"b": "note", "t": "Name, PAN and address came from the client record of CA Mitra. They are never asked twice."}]
    if b.book.demo:
        out.append({"b": "danger", "t": "This is a demo client. Its numbers are never sent to a government site.", "do": "Remove the demo client"})
    return out


def _profile_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    o, new = b.book.org, {}
    for k in ("name", "short", "btype", "industry", "addr", "state", "web", "phone", "fax", "email", "tan", "cin", "udyam", "lang", "stubaddr", "logo"):
        if k in v:
            new[k] = str(v[k] or "").strip()
    for k, l in (("name", "Organisation Name"), ("btype", "Business Type"), ("industry", "Industry"), ("state", "State")):
        if k in new and not new[k]:
            stop(f"Enter: {l}", k)
    new["stub"] = bool(v.get("stub"))
    if new.get("btype") and new["btype"] not in options("constitution"):
        stop("Choose the business type", "btype")
    if new.get("logo") and not (re.fullmatch(r"data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+", new["logo"]) and len(new["logo"]) < 1_400_000):
        stop("The logo has to be a PNG or JPG picture of at most 1 MB", "logo")
    if new.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", new["email"]):
        stop("This is no mail address", "email")
    if new.get("tan") and not re.fullmatch(r"[A-Z]{4}\d{5}[A-Z]", new["tan"].upper()):
        stop("A TAN has 4 letters, 5 digits and a letter", "tan")
    if o.get("gstin") and new.get("state") and new["state"] != o["gstin"][:2]:
        stop("The state does not fit the GSTIN, which begins with the code of its state", "state")
    new["tan"] = new.get("tan", o.get("tan") or "").upper()
    start = day(v.get("start")) if v.get("start") else None
    if start and start != b.book.start:
        if Document.objects.filter(book=b.book).exclude(kind="open").exists():
            stop("There are entries already, so the start date stays", "start")
        b.book.start = start
    own = bool(v["own"]) if "own" in v else bool(b.setting("own"))
    if own and not b.setting("own"):
        from .ownwork import check
        check(b)
    diff = {k: x for k, x in new.items() if x != (o.get(k) or ("" if k != "stub" else False))}
    hide = lambda d: {k: ("a picture" if k == "logo" and x else x) for k, x in d.items()}  # noqa: E731
    keep(b, "Organisation Profile changed", hide({k: o.get(k) for k in diff}), hide(diff), org=diff, own=own, **({"basis": v["basis"]} if v.get("basis") in options("basis") else {}))
    if start:
        b.load()
        store.post_opening(b)
    return {"toast": "Saved"}


def _opening(b: Books, a: Access, name: str, q) -> list[dict]:
    on = b.book.start - dt.timedelta(1)
    bal, rows, dr, cr = ledger.balances(b, on), [], ZERO, ZERO
    for x in b.accounts.values():
        v = bal.get(x.key, ZERO)
        if x.key == "obo" or is_pl(x) or not x.active and not v:
            continue
        dr, cr = dr + max(v, ZERO), cr + max(-v, ZERO)
        link = {"ar": "customers", "ap": "vendors", "stock": "items"}.get(x.key)
        rows.append({"key": x.key, "fixed": bool(link), "go": link, "v": [x.name, x.type, num(v) if v > 0 and not link else fm(v) if v > 0 else "", num(-v) if v < 0 and not link else fm(-v) if v < 0 else ""]})
    gap = -bal.get("obo", ZERO)  # what debit is more than credit
    return [{"b": "fields", "fixed": 1, "rows": [field("d", "Opening Balance Date", "show", text=date(b.book.start))]},
            {"b": "note", "t": "Accounts Receivable and Accounts Payable come bill by bill from the parties. Inventory Asset comes from the opening stock of the items."},
            {"b": "warn", "t": f"The two sides differ by {fm(abs(gap))}. It stands in Opening Balance Offset until it is zero."} if gap else {"b": "ok", "t": "Both sides agree. Opening Balance Offset is zero."},
            {"b": "grid", "key": "rows", "cols": [["Account", "show"], ["Type", "show"], ["Debit", "money"], ["Credit", "money"]], "rows": rows, "linktext": "Click here to enter the opening balance",
             "foot": [["Total", "", fm(dr), fm(cr)], ["Opening Balance Adjustments", "Automatic, both sides must agree", fm(-gap) if gap < 0 else "0.00", fm(gap) if gap > 0 else "0.00"], ["Total Amount", "", fm(max(dr, cr)), fm(max(dr, cr))]]},
            {"b": "links", "rows": [["Import from Tally", "settings/Import from Tally"], ["Import from Excel", "settings/Import from Excel?what=Opening Balances"]]}]


def _opening_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    values, had = {}, {}
    now = ledger.balances(b, b.book.start - dt.timedelta(1))
    for r in v.get("rows") or []:
        x = b.accounts.get(r.get("key"))
        if x is None or x.key in ("ar", "ap", "stock", "obo") or is_pl(x):
            continue
        dr, cr = D(r["v"][2]), D(r["v"][3])
        if dr < 0 or cr < 0:
            stop(f"{x.name}: type the amount on the other side instead of a minus")
        if dr and cr:
            stop(f"{x.name}: an account has a debit or a credit, not both")
        if dr or cr:
            values[x.key] = (dr, cr)
        if dr - cr != now.get(x.key, ZERO):
            had[x.name] = [fm(now.get(x.key, ZERO)), fm(dr - cr)]
    if not had:
        return {"toast": "Nothing was changed"}
    store.must_be_open(b, "journal", b.book.start - dt.timedelta(1))
    store.set_opening(b, values)
    for n, (old, new) in had.items():
        store.log(b, "opening", f"Opening balance of {n} changed: {old} to {new}", "settings", old={"balance": old}, new={"balance": new}, exception=False)
    gap = ledger.balances(b, b.book.start - dt.timedelta(1)).get("obo", ZERO)
    return {"toast": "Saved" + (f". The two sides differ by {fm(abs(gap))}" if gap else ". Both sides agree")}


def _branches(b: Books, a: Access, name: str, q) -> list[dict]:
    from apps.gst.models import GstRegistration
    o = b.book.org
    main = {"key": "", "v": [o.get("short") or o.get("name"), o.get("gstin") or "", state_name(o.get("state"))[5:], "Head office"], "fixed": True}
    rows = [main] + [{"key": str(n), "v": [r["name"], r.get("gstin") or "", state_name(r.get("state"))[5:] if r.get("state") else "", r.get("addr") or ""]} for n, r in enumerate(b.setting("branches") or [])]
    known = [r.gstin for r in GstRegistration.objects.filter(client=b.book.client) if r.gstin not in [x["v"][1] for x in rows]]
    return [{"b": "table", "cols": ["Branch", "GSTIN", "State", "Address"], "rows": [{**r, "menu": [] if r.get("fixed") else ["Edit branch", "Delete branch"]} for r in rows]},
            {"b": "note", "t": "A branch is offered as a cost centre, so each report can be seen for one branch. Every GSTIN has number series of its own." + (f" Registered in the GST module, but not a branch here: {', '.join(known)}." if known else "")}]


def _branch(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    have = list(b.setting("branches") or [])
    old = have[int(key)] if key.isdigit() and int(key) < len(have) else {}
    if v is None:
        return win("Edit branch" if old else "New Branch", "Edit branch" if old else "New Branch", [field("n", "Branch", v=old.get("name"), must=True), field("g", "GSTIN", v=old.get("gstin"), help="Empty when the branch has no GSTIN of its own"), field("s", "State", "list", old.get("state"), a="state", text=state_name(old.get("state"))[5:] if old.get("state") else ""), field("a", "Address", "area", old.get("addr"))])
    n, g = (v.get("n") or "").strip(), re.sub(r"\s", "", v.get("g") or "").upper()
    if not n:
        stop("Enter the name of the branch", "n")
    if g and not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]{3}", g):
        stop("This is no GSTIN", "g")
    if g and g[2:12] != (b.book.org.get("pan") or b.book.client.pan):
        stop("The GSTIN of a branch contains the PAN of the client. This one has another PAN.", "g")
    if g and (g == b.book.org.get("gstin") or any(r.get("gstin") == g for r in have if r is not old)):
        stop("This GSTIN is there already", "g")
    if any(r["name"].lower() == n.lower() for r in have if r is not old):
        stop("This branch is there already", "n")
    row = {"name": n, "gstin": g, "state": v.get("s") or g[:2], "addr": (v.get("a") or "").strip()}
    have = [row if r is old else r for r in have] if old else [*have, row]
    tags = list(b.setting("cost_centres") or [])
    keep(b, f"Branch {n} saved", old or None, row, branches=have, cost_centres=tags if n in tags else [*tags, n])
    return {"toast": "Saved"}


def _branch_delete(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    have = list(b.setting("branches") or [])
    if not key.isdigit() or int(key) >= len(have):
        stop("This branch is not there any more")
    x = have[int(key)]
    if NumberSeries.objects.filter(book=b.book, gstin=x.get("gstin") or "-").exists() or Document.objects.filter(book=b.book, cost_centre=x["name"]).exists():
        stop("This branch stands in entries and cannot be taken away")
    if "delete" not in ok:
        raise Ask(ask="sure", title="Delete", text=f"Delete the branch {x['name']}?", yes="Delete", code="delete")
    keep(b, f"Branch {x['name']} deleted", x, None, branches=[r for r in have if r is not x])
    return {"toast": "Deleted"}


def _names(key: str, title: str, page: str, hint: str, used: str):
    """A page that is a list of names: godowns, cost centres."""
    def draw(b: Books, a: Access, name: str, q) -> list[dict]:
        return [{"b": "grid", "key": "rows", "cols": [[title, "text"], ["Used in", "show"]], "rows": [{"key": x, "v": [x, used]} for x in b.setting(key) or []], "add": 1}, {"b": "note", "t": hint}]

    def save_(b: Books, a: Access, name: str, v: dict, ok) -> dict:
        had, rows = list(b.setting(key) or []), [(r.get("key") or "", str((r.get("v") or [""])[0] or "").strip()) for r in v.get("rows") or []]
        now = [n for _, n in rows if n]
        if len({n.lower() for n in now}) < len(now):
            stop("A name stands twice")
        gone = [x for x in had if x not in [k for k, _ in rows]]
        renamed = {k: n for k, n in rows if k and n and k != n} | {}
        busy = [x for x in [*gone, *renamed] if _stands(b, key, x)]
        if busy:
            stop(f"{busy[0]} stands in entries. Its name stays; add a new one instead.")
        keep(b, f"{page}: {', '.join(now) or 'none'}", {"list": had}, {"list": now}, **{key: now})
        return {"toast": "Saved"}
    return draw, save_


def _godown(b: Books, a: Access, name: str, q) -> list[dict]:
    """With branches, each godown says to which one it belongs: between two GSTINs goods move with a tax invoice."""
    out, names = _godown_names(b, a, name, q), [r["name"] for r in b.setting("branches") or []]
    if names:
        main, of = b.book.org.get("short") or b.book.org.get("name"), b.setting("godown_branches") or {}
        out[0]["cols"].insert(1, ["Branch", "list", [main, *names]])
        for r in out[0]["rows"]:
            r["v"].insert(1, of.get(r["key"]) or main)
    return out


def _godown_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    said = _godown_names_save(b, a, name, v, ok)
    names, rows = {r["name"] for r in b.setting("branches") or []}, [r.get("v") or [] for r in v.get("rows") or []]
    of = {str(r[0]).strip(): r[1] for r in rows if len(r) > 2 and str(r[0] or "").strip() and r[1] in names}
    if names and of != (b.setting("godown_branches") or {}):
        keep(b, "Branches of the godowns", b.setting("godown_branches") or {}, of, godown_branches=of)
    return said


def _stands(b: Books, key: str, name: str) -> bool:
    from .models import DocumentLine, Simple
    if key == "cost_centres":
        return Document.objects.filter(book=b.book, cost_centre=name).exists() or DocumentLine.objects.filter(document__book=b.book, cost_centre=name).exists()
    return Simple.objects.filter(book=b.book, page="transfers", data__v__icontains=name).exists() or Document.objects.filter(book=b.book, data__v__Warehouse=name).exists()


def _branding(b: Books, a: Access, name: str, q) -> list[dict]:
    o, t = b.book.org, b.setting("template") or {}
    return [{"b": "fields", "rows": [{"key": "logo", "l": "Logo on papers and in the portal", "k": "logo", "v": o.get("logo") or "", "help": "240 x 240 pixels, at most 1 MB"}, field("colour", "Colour of the papers", "colour", t.get("colour") or "#1E2A78"), field("sign", "Name under the signature", v=t.get("sign") or "Authorised Signature"),
                                     {"key": "signpic", "l": "Picture of the signature", "k": "logo", "v": o.get("signpic") or "", "help": "It is printed above the name. It is no digital signature."}]},
            {"b": "links", "rows": [["Invoice Templates", "settings/Invoice Templates"]]}, {"b": "note", "t": "The pages of CA Mitra itself keep their colours."}]


def _branding_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    for k in ("logo", "signpic"):
        if v.get(k) and not (re.fullmatch(r"data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+", v[k]) and len(v[k]) < 1_400_000):
            stop("The picture has to be a PNG or JPG of at most 1 MB", k)
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", v.get("colour") or ""):
        stop("Choose a colour", "colour")
    keep(b, "Branding changed", org={"logo": v.get("logo") or "", "signpic": v.get("signpic") or ""}, template={**(b.setting("template") or {}), "colour": v["colour"], "sign": str(v.get("sign") or "").strip()[:80]})
    return {"toast": "Saved"}


def _portal(b: Books, a: Access, name: str, q) -> list[dict]:
    p = b.setting("portal_set") or {}
    F = [field("name", "Portal name", v=p.get("name") or b.book.org.get("short") or ""), field("banner", "Message to the customers", "area", p.get("banner") or ""), field("accept", "Customers may accept or decline quotes", "sw", p.get("accept", True)), field("upload", "Customers may send documents", "sw", p.get("upload", True)),
         field("statement", "Customers see their statement of accounts", "sw", p.get("statement", True)), field("tell", "Tell me when a customer looks at a document, comments or accepts", "sw", p.get("tell", True))]
    who = [{"key": x.key, "go": f"customers/{x.key}", "v": [x.name, x.data.get("email") or "-", "On" if x.data.get("portal") else "Off"], "sw": bool(x.data.get("portal"))} for x in sorted(b.parties.values(), key=lambda x: x.name.lower()) if x.kind == "c" and x.active]
    seen = [{"v": [date(r[0]), r[1], r[2]]} for r in b.setting("portal") or []]
    return [{"b": "fields", "rows": F}, {"b": "table", "t": "Who may use the portal", "cols": ["Customer", "Email Address", "State"], "rows": who, "act": "portal"}, {"b": "table", "t": "What they did last", "cols": ["Date", "Customer", "What"], "rows": seen[:20]},
            {"b": "note", "t": "A customer comes in with a link that is made on the page of the customer (Portal, or Share Link), and sees only their own documents. Online payment is not available."}]


def _portal_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    keep(b, "Customer Portal changed", portal_set={k: (str(v.get(k) or "").strip() if k in ("name", "banner") else bool(v.get(k))) for k in ("name", "banner", "accept", "upload", "statement", "tell")})
    return {"toast": "Saved"}


def _portal_switch(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    x = b.parties.get(key)
    if x is None:
        stop("This customer is not there any more")
    on = not x.data.get("portal")
    x.data = {**x.data, "portal": 1 if on else 0, **({} if on else {"portaln": int(x.data.get("portaln") or 1) + 1})}  # switched off: every link that is out stops working
    x.save()
    store.log(b, "settings", f"Portal {'on' if on else 'off'} for {x.name}", "customers", x.key)
    store.bump(b)
    return {"toast": f"Portal {'on' if on else 'off'} for {x.name}"}


def _demo_gone(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    """Takes a demo client away with everything in it. Never possible for a real one."""
    if not b.book.demo:
        stop("Only a demo client can be removed")
    if a.own != "Partner":
        raise BusinessRuleError("Only a Partner can remove a demo client.", code="no_right", status_code=403)
    if "gone" not in ok:
        raise Ask(ask="sure", title="Remove the demo client", text=f"{b.book.client.name} and all its demo entries are taken away. Your own clients are not touched. The demo client can be loaded again later.", yes="Remove", code="gone")
    from .demo import remove
    title = b.book.client.name
    remove(b.book)
    return {"go": "/accounting", "toast": f"{title} was removed"}


# ------------------------------------------------ taxes

def _gst(b: Books, a: Access, name: str, q) -> list[dict]:
    from .gstsend import registration
    o, g = b.book.org, b.setting("gst") or {}
    reg, _ = registration(b)
    F = [{**field("on", "Is your business registered for GST?", "seg", "Yes" if o.get("gstin") else "No", must=True), "opts": ["Yes", "No"]}, field("gstin", "GSTIN", v=o.get("gstin") or "", help="Demo number, never sent to the government site" if b.book.demo else "Its last sign is checked when it is saved"),
         field("legal", "Business Legal Name", v=g.get("legal") or o.get("name") or ""), field("since", "GST Registered On", "date", g.get("since") or ""), field("composition", "Composition Scheme", "sw", bool(o.get("composition")), help="My business is registered for the composition scheme. Invoices become bills of supply without tax."),
         field("comprate", "Rate of the composition scheme, %", "num", g.get("comprate") or "", help="1 traders and manufacturers, 5 restaurants, 6 other services"), field("rcm", "Reverse Charge", "sw", bool(g.get("rcm")), help="Enable Reverse Charge in Sales transactions"), field("trade", "Import / Export", "sw", g.get("trade", True), help="My business is involved in Overseas Trading"),
         {**field("customs", "Customs Duty account", "account", a="expense"), **chosen(b, "account", g.get("customs") or "customs")}, field("lut", "LUT number", v=g.get("lut") or ""), field("lutfrom", "LUT date", "date", g.get("lutfrom") or "", help="It holds until 31 March of that financial year"),
         {**field("period", "Reporting Period", "seg", g.get("period") or "Monthly"), "opts": ["Monthly", "Quarterly (QRMP)"]}, field("einv", "e-Invoice", "sw", bool(g.get("einv")), help="Turnover is above the e-invoice limit: an invoice to a registered customer asks for its IRN"),
         field("tcs", "TCS", "sw", bool(o.get("tcs")), help="This business collects TCS: bills and invoices get a row for it")]
    link = [["Registration in the GST module", f"/gst?client={b.book.client_id}"]] if reg else []
    return [{"b": "fields", "rows": F}, {"b": "note", "t": "One setting for each client." + (f" In the GST module this GSTIN is kept as {reg.get_tax_payer_type_display() if hasattr(reg, 'get_tax_payer_type_display') else 'registered'}." if reg else " The GSTIN is not in the GST module yet. Add it there to send returns.")}, *([{"b": "links", "rows": link}] if link else [])]


def _gst_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    o, g = b.book.org, re.sub(r"\s", "", str(v.get("gstin") or "")).upper() if v.get("on") == "Yes" else ""
    if v.get("on") == "Yes" and not g:
        stop("Enter the GSTIN", "gstin")
    if g and g != o.get("gstin"):
        from apps.gst.gstin import problem
        wrong = None if b.book.demo else problem(g)
        if wrong:
            stop(wrong, "gstin")
        if g[2:12] != (o.get("pan") or b.book.client.pan):
            stop("The GSTIN does not contain the PAN of the client", "gstin")
    if g != (o.get("gstin") or "") and "gstin" not in ok and Document.objects.filter(book=b.book, kind="invoice").exclude(status__in=("Draft", "Void")).exists():
        raise Ask(ask="sure", title="Another GSTIN", text="There are invoices already. They keep the GSTIN and the numbers they were made with. New ones get number series of their own.", yes="Change it", code="gstin")
    if v.get("composition") and D(v.get("comprate")) not in {D(r) for r, _ in spec("setUp")["composition"]}:
        stop("The rate of the composition scheme is 1, 5 or 6 per cent", "comprate")
    org = {"gstin": g, "composition": bool(v.get("composition")), "tcs": bool(v.get("tcs")), **({"state": g[:2]} if g else {})}
    own = {"legal": str(v.get("legal") or "").strip(), "since": v.get("since") or "", "comprate": num(v["comprate"]) if v.get("composition") else "", "rcm": bool(v.get("rcm")), "trade": bool(v.get("trade")), "customs": v.get("customs") or "", "lut": str(v.get("lut") or "").strip(), "lutfrom": v.get("lutfrom") or "", "period": v.get("period") or "Monthly", "einv": bool(v.get("einv"))}
    keep(b, "GST Settings changed", {**{k: o.get(k) for k in org}, **(b.setting("gst") or {})}, {**org, **own}, org=org, gst=own)
    return {"toast": "Saved"}


def _rates(b: Books, a: Access, name: str, q) -> list[dict]:
    from apps.gst import rules as gst_rules
    rows = []
    for r in sorted(gst_rules.rate_choices(b.today), key=lambda r: D(r["value"])):
        v, gone = D(r["value"]), bool(r.get("until")) and r["until"] < b.today
        rows.append({"v": [f"GST{num(v)}", f"{num(v)}%", f"CGST {num(v / 2)}% + SGST {num(v / 2)}%, or IGST {num(v)}%", date(r["since"]), date(r["until"]) if r.get("until") else "", {"t": "Inactive" if gone else "Active", "k": "s"}]})
    return [{"b": "table", "cols": ["Tax Name", ["Rate", 1], "Parts", "From", "To", "Status"], "rows": rows}, {"b": "note", "t": "The date of the entry decides the rate. The table is the one of the GST module; a change is made there, once for all clients."}]


def _taxpref(b: Books, a: Access, name: str, q) -> list[dict]:
    t = b.setting("taxpref") or {}
    r = lambda k, n: {**field(k, f"{n} State Tax Rate", "list", t.get(k) or "18", must=True, text=f"{'IGST' if k == 'inter' else 'GST'}{t.get(k) or '18'}"), "opts": gst_rates(b.today)}  # noqa: E731
    return [{"b": "fields", "rows": [r("intra", "Intra"), r("inter", "Inter")]}, {"b": "note", "t": "Used for every new item that has no own rate."}]


def _taxpref_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    for k in ("intra", "inter"):
        if str(v.get(k)) not in gst_rates(b.today):
            stop("Choose the tax rate", k)
    keep(b, "Default Tax Preference changed", b.setting("taxpref"), {k: v[k] for k in ("intra", "inter")}, taxpref={k: str(v[k]) for k in ("intra", "inter")})
    return {"toast": "Saved"}


def _exempt(b: Books, a: Access, name: str, q) -> list[dict]:
    own = b.setting("exemptions") or []
    rows = [{"v": [x, *spec("exemptTypes").get(x, ["", ""])]} for x in options("exemptReason")] + [{"key": str(n), "v": r, "menu": ["Delete exemption"]} for n, r in enumerate(own)]
    return [{"b": "table", "cols": ["Exemption Reason", "Description", "Type"], "rows": rows}]


def _exempt_new(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    if v is None:
        return win("New Tax Exemption", "New Tax Exemption", [field("n", "Exemption Reason", must=True), field("d", "Description", "area"), {**field("t", "Type", "seg", "Item"), "opts": ["Item", "Customer"]}])
    n, have = (v.get("n") or "").strip()[:60], list(b.setting("exemptions") or [])
    if not n or n in [*options("exemptReason"), *(r[0] for r in have)]:
        stop("Enter a reason that is not there yet", "n")
    keep(b, f"Tax exemption {n} added", exemptions=[*have, [n, v.get("d") or "", v.get("t") or "Item"]])
    return {"toast": "Saved"}


def _exempt_gone(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    have = list(b.setting("exemptions") or [])
    x = have[int(key)] if key.isdigit() and int(key) < len(have) else None
    if x is None:
        stop("It is not there any more")
    if Item.objects.filter(book=b.book, data__exempt=x[0]).exists():
        stop("Items use this reason. It stays.")
    keep(b, f"Tax exemption {x[0]} deleted", exemptions=[r for r in have if r is not x])
    return {"toast": "Deleted"}


def _tds(b: Books, a: Access, name: str, q) -> list[dict]:
    said = lambda r: "by table" if r is None else f"{num(r)}%"  # noqa: E731
    return [{"b": "note", "t": "The first column is the code of the new Act, the third the old section. Your CA confirms the rates for each year."}, {"b": "table", "cols": ["Code", "Nature of payment", "Old section", ["Company", 1], ["Others", 1]], "rows": [{"v": [t[0], t[1], t[2], said(t[3]), said(t[4])]} for t in spec("tds")]},
            {"b": "links", "rows": [["Rates of the TDS module", "/tds/rates"]]}]


# ------------------------------------------------ setup

def _series(b: Books, a: Access, name: str, q) -> list[dict]:
    rows = []
    for k, text in SERIES.items():
        s = store.series(b, k, b.today)
        nxt = store.next_number(b, k, b.today, take=False)
        rows.append({"key": k, "v": [text, s.prefix, nxt[len(s.prefix):], s.restart, nxt], "bad": len(nxt) > 16 and k in ("invoice", "creditnote", "selfinvoice")})
    return [{"b": "grid", "key": "rows", "cols": [["Module", "show"], ["Prefix", "text"], ["Next Number", "text"], ["Restart", "list", ["Never", "Every financial year", "Every month"]], ["Example", "show"]], "rows": rows},
            {"b": "note", "t": "GST: at most 16 signs, letters, digits, - and /. One series for each GSTIN and year. Gaps are listed in the report \"Gaps in number series\"."}, {"b": "links", "rows": [["Gaps in number series", "reports/gaps"]]}]


def _series_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    for r in v.get("rows") or []:
        k = r.get("key")
        if k not in SERIES:
            continue
        s, (_, prefix, nxt, restart, *_rest) = store.series(b, k, b.today), r["v"]
        prefix, nxt = str(prefix or "").strip(), str(nxt or "").strip()
        was = [s.prefix, store.next_number(b, k, b.today, take=False)[len(s.prefix):], s.restart]
        if [prefix, nxt, restart] == was:
            continue
        if not nxt.isdigit() or int(nxt) < 1:
            stop(f"{SERIES[k]}: the next number has digits only")
        if not re.fullmatch(r"[A-Za-z0-9/\-]*", prefix):
            stop(f"{SERIES[k]}: a prefix may have letters, digits, - and / only")
        if restart not in ("Never", "Every financial year", "Every month"):
            stop(f"{SERIES[k]}: choose when it begins again")
        if k in ("invoice", "creditnote", "selfinvoice") and len(prefix) + len(nxt) > 16:
            stop(f"{SERIES[k]}: {prefix}{nxt} has {len(prefix) + len(nxt)} signs, GST allows 16")
        if Document.objects.filter(book=b.book, kind=k, number__iexact=f"{prefix}{nxt}").exists():
            stop(f"{prefix}{nxt} is used already")
        y, m = store.year_name(b.today), f"{b.today:%Y-%m}"
        if restart == "Every month" and m not in prefix and f"{b.today:%m}" not in prefix:
            stop(f"{SERIES[k]}: a series that begins again every month needs the month in its prefix, or numbers would be used twice")
        s.prefix, s.next, s.width, s.restart, s.year = prefix, int(nxt), max(len(nxt), 1), restart, {"Never": "", "Every month": m}.get(restart, y)
        clash = NumberSeries.objects.filter(book=b.book, kind=k, gstin=s.gstin, year=s.year).exclude(pk=s.pk).first()
        if clash:
            clash.prefix, clash.next, clash.width, clash.restart = s.prefix, s.next, s.width, s.restart
            s = clash
        s.save()
        store.log(b, "settings", f"Number series of {SERIES[k]}: {was[0]}{was[1]} to {prefix}{nxt}, {restart.lower()}", "settings", old={"series": was}, new={"series": [prefix, nxt, restart]})
    store.bump(b)
    return {"toast": "Saved"}


def _terms(b: Books, a: Access, name: str, q) -> list[dict]:
    own = b.setting("terms") or []
    return [{"b": "table", "cols": ["Payment term", "Kind"], "rows": [{"v": [t, "Ready"]} for t in options("terms")]}, {"b": "grid", "key": "rows", "t": "Own terms", "cols": [["Name", "text"], ["Days", "num"]], "rows": [{"key": t["name"], "v": [t["name"], str(t.get("days") or 0)]} for t in own], "add": 1}]


def _terms_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    now = []
    for r in v.get("rows") or []:
        n, d = str(r["v"][0] or "").strip(), D(r["v"][1])
        if not n:
            continue
        if n in options("terms") or n in [x["name"] for x in now]:
            stop(f"{n} is there already")
        if d < 0 or d > 365:
            stop(f"{n}: between 0 and 365 days")
        now.append({"name": n, "days": int(d)})
    keep(b, "Payment Terms changed", {"terms": b.setting("terms")}, {"terms": now}, terms=now)
    return {"toast": "Saved"}


def _currencies(b: Books, a: Access, name: str, q) -> list[dict]:
    have, rows = b.setting("fx_today") or {}, []
    for t in options("currency"):
        code = t[:3]
        rows.append({"key": code, "fixed": code == "INR", "v": [code, t[6:] if len(t) > 6 else t, "1" if code == "INR" else str(have.get(code) or "")]})
    return [{"b": "grid", "key": "rows", "cols": [["Currency", "show"], ["Name", "show"], ["Exchange rate of today", "num"]], "rows": rows}, {"b": "note", "t": "The rate is offered in new entries and can be changed there. CA Mitra does not fetch rates by itself: take the rate of the RBI reference or of customs, as your CA decides."}, {"b": "links", "rows": [["Currency Adjustments", "fx"]]}]


def _currencies_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    now = {}
    for r in v.get("rows") or []:
        if r.get("key") != "INR" and D(r["v"][2]) < 0:
            stop(f"{r['key']}: the rate is less than nothing")
        if r.get("key") != "INR" and D(r["v"][2]):
            now[r["key"]] = num(r["v"][2])
    keep(b, "Exchange rates changed", b.setting("fx_today"), now, fx_today=now)
    return {"toast": "Saved"}


def _custom(b: Books, a: Access, name: str, q) -> list[dict]:
    have = b.setting("custom") or {}
    page = q.get("page") if q.get("page") in CUSTOM_PAGES else "customers"
    rows = [{"key": f"{page}:{n}", "sw": not c.get("off"), "v": [c["name"], c["type"], "Yes" if c.get("must") else "", c.get("options") or ""], "menu": ["Edit field", "Delete field"]} for n, c in enumerate(have.get(page) or [])]
    return [{"b": "tabs", "rows": [[page_spec(p)["title"], f"settings/Custom Fields?page={p}", p == page] for p in CUSTOM_PAGES]}, {"b": "table", "cols": ["Field", "Kind", "Must be filled", "Choices"], "rows": rows, "act": "field", "empty": "No own fields yet"}, {"b": "buttons", "rows": [["New Custom Field", page, "New Custom Field"]]}]


KINDS = ["Text Box (Single Line)", "Text Box (Multi-line)", "Number", "Decimal", "Amount", "Percent", "Date", "Check Box", "Dropdown", "Email", "URL", "Phone"]


def _custom_edit(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    page, _, n = key.partition(":")
    have = {k: list(x) for k, x in (b.setting("custom") or {}).items()}
    if page not in CUSTOM_PAGES:
        stop("This page has no own fields")
    old = have.get(page, [])[int(n)] if n.isdigit() and int(n) < len(have.get(page, [])) else None
    title = "Edit field" if old else "New Custom Field"
    if v is None:
        o = old or {}
        return win(title, f"{title}: {page_spec(page)['title']}", [field("n", "Name", v=o.get("name"), must=True), {**field("t", "Kind", "list", o.get("type") or KINDS[0], text=o.get("type") or KINDS[0], must=True), "opts": KINDS}, field("o", "Choices of a dropdown", v=o.get("options"), help="With a comma between them"), field("m", "Must be filled", "tick", bool(o.get("must")))])
    label = re.sub(r"\s+", " ", v.get("n") or "").strip()[:60]
    from .forms import fields_of
    if not label:
        stop("Enter the name", "n")
    if any(f["l"] == label for f in fields_of(page)) or any(c["name"] == label for c in have.get(page, []) if c is not old):
        stop("A field with this name is there already", "n")
    if v.get("t") not in KINDS:
        stop("Choose the kind", "t")
    if v["t"] == "Dropdown" and len([x for x in (v.get("o") or "").split(",") if x.strip()]) < 2:
        stop("A dropdown needs two choices or more", "o")
    row = {"name": label, "type": v["t"], "must": bool(v.get("m")), "options": ", ".join(x.strip() for x in (v.get("o") or "").split(",") if x.strip()), **({"off": True} if old and old.get("off") else {})}
    if old and old["name"] != label and _filled(b, page, old["name"]):
        stop("This field is filled in some records. Its name stays; make a new field instead.", "n")
    have[page] = [row if c is old else c for c in have.get(page, [])] if old else [*have.get(page, []), row]
    keep(b, f"Own field {label} saved", old, row, custom=have)
    return {"toast": "Saved"}


def _filled(b: Books, page: str, label: str) -> bool:
    from .lists import TY
    from .models import Party, Simple
    q = Document.objects.filter(book=b.book, kind=TY[page]) if page in TY else Party.objects.filter(book=b.book) if page in ("customers", "vendors") else Item.objects.filter(book=b.book) if page == "items" else Simple.objects.filter(book=b.book, page=page)
    return q.filter(data__v__has_key=label).exists()


def _custom_switch(b: Books, a: Access, name: str, key: str, v, ok, gone=False) -> dict:
    page, _, n = key.partition(":")
    have = {k: [dict(c) for c in x] for k, x in (b.setting("custom") or {}).items()}
    if not n.isdigit() or int(n) >= len(have.get(page, [])):
        stop("This field is not there any more")
    c = have[page][int(n)]
    if gone:
        if _filled(b, page, c["name"]):
            stop("This field is filled in some records. Switch it off instead; what is in it stays.")
        have[page].pop(int(n))
    else:
        c["off"] = not c.get("off")
    keep(b, f"Own field {c['name']} {'deleted' if gone else 'off' if c.get('off') else 'on'}", custom=have)
    return {"toast": "Deleted" if gone else f"{c['name']} is {'off' if c.get('off') else 'on'}"}


# ------------------------------------------------ papers and mails

def _template(b: Books, a: Access, name: str, q) -> list[dict]:
    """The five parts at the left with what can be changed in each, and a real invoice at the right."""
    x = Document.objects.filter(book=b.book, kind="invoice").exclude(status__in=("Draft", "Void", "Pending Approval")).order_by("-date", "-id").first()
    t = {**records.STANDARD, **(b.setting("template") or {})}
    return [{"b": "template", "v": t, "parts": PARTS, "labels": LABELS, "paper": records.paper(b, a, x) if x else None, "kinds": ["Invoice", "Quote", "Sales Order", "Delivery Challan", "Credit Note", "Purchase Order"]}]


# what each part offers: what can be switched off, and the settings with a value
PARTS = [["Template Properties", ["Payment stub"], [["name", "Template Name", "text"], ["size", "Paper Size", "list", ["A5", "A4", "Letter"]], ["way", "Orientation", "list", ["Portrait", "Landscape"]], ["top", "Margin top, mm", "num"], ["bottom", "Margin bottom, mm", "num"], ["left", "Margin left, mm", "num"], ["right", "Margin right, mm", "num"],
                                                         ["font", "PDF Font", "list", ["Inter", "Arial", "Georgia", "Times New Roman", "Courier New"]], ["fontsize", "Font size", "num"], ["colour", "Colour", "colour"]]],
         ["Header", ["Logo", "Organisation Name", "Address", "GSTIN", "PAN", "Phone", "Ship To", "IRN", "e-Way Bill#", "Salesperson", "Project", "P.O.#", "Place Of Supply"], [["title", "Document Title", "text"]]],
         ["Item Table", ["Line Number", "Description", "HSN/SAC", "Unit", "Discount", "Tax columns"], []],
         ["Total", ["Sub Total", "Round Off", "Payment Made", "Total quantity", "Amount in words", "Tax summary by HSN"], []],
         ["Footer", ["Notes", "UPI QR code", "Bank details", "Terms & Conditions", "Signature", "Page number", "This is a computer generated invoice"], [["sign", "Name under the signature", "text"]]]]
LABELS = ["Date", "Terms", "Due Date", "P.O.#", "Place Of Supply", "Bill To", "Ship To", "Item & Description", "HSN/SAC", "Qty", "Rate", "Amount", "Sub Total", "Total", "Balance Due", "Notes", "Terms & Conditions"]


def _preview(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    """The same invoice with what is chosen on the screen but not saved yet."""
    x = Document.objects.filter(book=b.book, kind="invoice").exclude(status__in=("Draft", "Void", "Pending Approval")).order_by("-date", "-id").first()
    return {"paper": records.paper(b, a, x, _look(b, v or {})) if x else None}


def _template_save(b: Books, a: Access, name: str, v: dict, ok) -> dict:
    had, out = {**records.STANDARD, **(b.setting("template") or {})}, _look(b, v.get("template") or {})
    keep(b, f"Invoice template {out['name']} changed", had, out, template=out)
    return {"toast": "Saved"}


def _look(b: Books, given: dict) -> dict:
    t, had = dict(given), {**records.STANDARD, **(b.setting("template") or {})}
    if not str(t.get("name") or "").strip():
        stop("Enter the name of the template", "name")
    out = {"off": [x for _, l, _ in PARTS for x in l if x in (t.get("off") or [])], "names": {k: str(x).strip()[:40] for k, x in (t.get("names") or {}).items() if k in LABELS and str(x).strip() and str(x).strip() != k}}
    for _, _, rows in PARTS:
        for k, l, kind, *opts in rows:
            x = str(t.get(k) if t.get(k) is not None else had.get(k) or "").strip()
            if kind == "num" and not (D(x) == D(x) and 0 <= D(x) <= 60):
                stop(f"{l}: between 0 and 60", k)
            if opts and x not in opts[0]:
                stop(f"Choose: {l}", k)
            if kind == "colour" and not re.fullmatch(r"#[0-9A-Fa-f]{6}", x):
                stop("Choose a colour", k)
            out[k] = x[:80]
    return out


def _mail_texts(b: Books, a: Access, name: str, q) -> list[dict]:
    own = b.setting("mails") or {}
    return [*({"b": "buttons", "t": g, "rows": [["Email template", x, x + (" *" if x in own else "")] for x in l]} for g, l in spec("mails").items()), {"b": "keys", "t": "Placeholders", "rows": spec("mailFields")}, {"b": "note", "t": "A star marks a text of your own. Send and Send Later begin with these texts; each mail can be changed before it goes out."}]


def _mail_text(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    if key not in [x for l in spec("mails").values() for x in l] + ["Reminder"]:
        stop("There is no such template")
    own = dict(b.setting("mails") or {})
    if v is None:
        from .actions import TEXTS
        which = {"Ask for GSTIN": "gst", "Customer Statement": "statement", "Reminder": "late"}.get(key, "")
        s, t = TEXTS[which]
        have = own.get(key) or {}
        return win("Email template", f"Email template: {key}", [field("s", "Subject", v=have.get("subject") or s.format(one=key), must=True), field("t", "Text", "area", have.get("body") or t, must=True), *([field("x", "Back to the ready text", "tick", False)] if have else [])], wide=620)
    if v.get("x"):
        own.pop(key, None)
    else:
        own[key] = {"subject": v.get("s") or "", "body": v.get("t") or ""}
    keep(b, f"Email template {key} changed", mails=own)
    return {"toast": "Saved"}


def _mails(b: Books, a: Access, name: str, q) -> list[dict]:
    rows = []
    for s in Sent.objects.filter(book=b.book).order_by("-id")[:200]:
        note = s.kind in ("Task",) or s.state == "Open" and not s.body
        if s.state in ("Ready", "Later", "Open"):
            rows.append({"key": str(s.pk), "v": [date(s.created_at.date()), s.kind, s.to or "-", s.subject, {"t": {"Later": f"Planned for {date(s.due)}" if s.due else "Later", "Ready": "Ready to send", "Open": "To do"}[s.state], "k": "s"}], "go": f"{s.page}/{s.key}" if s.page in spec("pages") and s.key and s.key[0] != "2" else s.page or "",
                         "menu": ["Done"] if note else ["Open in the mail program", "Mark as sent", "Delete mail"]})
    old = [{"v": [date(s.created_at.date()), s.kind, s.to or "-", s.subject, {"t": s.state, "k": "s"}]} for s in Sent.objects.filter(book=b.book).exclude(state__in=("Ready", "Later", "Open")).order_by("-id")[:50]]
    cols = ["Date", "Kind", "To", "Subject", "State"]
    return [{"b": "note", "t": "CA Mitra sends nothing by itself. A rule or a reminder makes the mail ready, and you send it from your own mail program."}, {"b": "table", "t": "Ready, planned and to do", "cols": cols, "rows": rows, "empty": "Nothing waits here"}, {"b": "table", "t": "Before", "cols": cols, "rows": old, "empty": "Nothing yet"}]


def _mail_do(b: Books, a: Access, what: str, key: str) -> dict:
    from urllib.parse import quote
    from django.utils import timezone
    a.need("invoices" if a.can("invoices") else "settings")
    s = Sent.objects.filter(book=b.book, pk=int(key) if key.isdigit() else 0).first()
    if s is None:
        stop("This mail is not there any more")
    s.state = {"Open in the mail program": "Opened in mail", "Mark as sent": "Sent", "Done": "Done", "Delete mail": "Not sent"}[what]
    if what in ("Mark as sent", "Open in the mail program"):
        s.sent_at = timezone.now()
    s.save()
    store.log(b, "mail", f"{s.kind}, {s.subject}: {s.state.lower()}", s.page, s.key)
    if what == "Open in the mail program":
        if s.kind == "WhatsApp":
            n = re.sub(r"\D", "", s.to)
            return {"tab": "", "open": f"https://wa.me/{n if len(n) > 10 else '91' + n if n else ''}?text={quote(s.body)}", "toast": "Opened in WhatsApp"}
        return {"mailto": f"mailto:{quote(s.to, safe='@,;')}?subject={quote(s.subject)}&body={quote(s.body)}", "toast": "The mail is open in your mail program"}
    return {"toast": s.state}


# ------------------------------------------------ automation

def _reminders(b: Books, a: Access, name: str, q) -> list[dict]:
    rows = []
    for r in rules.reminders_of(b):
        says = r["says"] if r.get("ready") and not (b.setting("reminders") or {}).get(r["name"], {}).get("days") else f"{r['days']} {r['when']}, to {r['to']}" + (f", Cc {r['cc']}" if r.get("cc") else "")
        rows.append({"key": r["name"], "v": [r["name"], r["kind"], says], "menu": ["Edit reminder", *([] if r.get("ready") else ["Delete reminder"])], **({"sw": bool(r["on"])} if r["kind"] != "Manual" else {})})
    return [{"b": "table", "cols": ["Reminder", "Kind", "When and to whom"], "rows": rows, "act": "reminder"}, {"b": "note", "t": "On its day the mail is made ready under Mails. A person sends it. The ready rule \"Invoice is overdue\" makes only one mail for the same day."}]


def _reminder(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    have = dict(b.setting("reminders") or {})
    old = next((r for r in rules.reminders_of(b) if r["name"] == key), None)
    title = "Edit reminder" if old else "New Reminder"
    if v is None:
        o = old or {"name": "", "to": "Customer", "days": 7, "when": options("remind")[1], "cc": "", "subject": "", "text": "", "kind": "Automatic"}
        early = "before" in o["when"]
        text = rules.EARLY if early or o["name"] == "Sent invoices" else rules.LATE
        F = [field("n", "Name", v=o["name"], must=True) if not (old and old.get("ready")) else field("n", "Name", "show", text=o["name"], v=o["name"])]
        if o["kind"] != "Manual":
            F += [{**field("w", "Remind", "list", o["to"], text=o["to"]), "opts": ["Customer", "Me", "Customer and me"]}, field("d", "Days", "num", o["days"], must=True), {**field("k", "When", "list", o["when"], text=o["when"]), "opts": options("remind")}, field("c", "Cc", v=o.get("cc"))]
        return win(title, title, [*F, field("s", "Subject", v=o.get("subject") or text[0]), field("t", "Text", "area", o.get("text") or text[1])], wide=620)
    n = (key if old and old.get("ready") else (v.get("n") or "").strip())
    if not n or not old and n in [r["name"] for r in rules.reminders_of(b)]:
        stop("Enter a name that is not there yet", "n")
    row = {"subject": v.get("s") or "", "text": v.get("t") or ""}
    if (old or {}).get("kind") != "Manual":
        if not 0 <= D(v.get("d")) <= 365:
            stop("Between 0 and 365 days", "d")
        if v.get("k") not in options("remind"):
            stop("Choose when", "k")
        row.update(to=v.get("w") or "Customer", days=int(D(v["d"])), when=v["k"], cc=v.get("c") or "", on=(old or {}).get("on", True), says="")
    if old and n != key:
        have.pop(key, None)
    have[n] = {**have.get(n, {}), **row}
    keep(b, f"Reminder {n} saved", old, row, reminders=have)
    return {"toast": "Saved"}


def _reminder_switch(b: Books, a: Access, name: str, key: str, v, ok, gone=False) -> dict:
    have = dict(b.setting("reminders") or {})
    r = next((r for r in rules.reminders_of(b) if r["name"] == key), None)
    if r is None or gone and r.get("ready"):
        stop("This reminder cannot be changed")
    if gone:
        have.pop(key, None)
    else:
        have[key] = {**have.get(key, {}), "on": not r["on"]}
    keep(b, f"Reminder {key} {'deleted' if gone else 'on' if not r['on'] else 'off'}", reminders=have)
    return {"toast": f"{key} {'was deleted' if gone else 'is on' if not r['on'] else 'is off'}"}


def _ready(b: Books, a: Access, name: str, q) -> list[dict]:
    own, rows = b.setting("rules") or {}, []
    for r in spec("rules"):
        is_on, n = prefs.rule(b, r[0])
        rows.append({"key": r[0], "sw": is_on, "v": [r[0], r[1], r[2], "" if n is None else fm(n).replace(".00", ""), "This client" if r[0] in own else "All clients"], "menu": [*(["Change the number"] if n is not None else []), *(["Same as the firm"] if r[0] in own else ["Different for this client"])]})
    return [{"b": "table", "cols": ["Rule", "When", "Then", ["Number", 1], "For"], "rows": rows, "act": "rule"}, {"b": "note", "t": "One set for the firm. A rule can be different for one client: then only that client is changed here."}]


def _rule_set(b: Books, a: Access, key: str, **new) -> str:
    """Changes the rule for the firm, or for this client when it is different there."""
    own = dict(b.setting("rules") or {})
    is_on, n = prefs.rule(b, key)
    if key in own:
        own[key] = {**own[key], **new}
        keep(b, f"Ready rule {key} changed for this client", {"on": is_on, "number": n}, new, rules=own)
        return "for this client"
    row, _ = AcFirm.objects.get_or_create(firm_id=b.book.firm_id)
    all_ = dict(row.data.get("rules") or {})
    row.data = {**row.data, "rules": {**all_, key: {**all_.get(key, {}), **new}}}
    row.save()
    b.__dict__.pop("_rules", None)
    store.log(b, "settings", f"Ready rule {key} changed for all clients", "settings", old={"on": is_on, "number": n}, new=new)
    return "for all clients"


def _rule_switch(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    if key not in [r[0] for r in spec("rules")]:
        stop("There is no such rule")
    on = not prefs.on(b, key)
    return {"toast": f"{key} is {'on' if on else 'off'} {_rule_set(b, a, key, on=on)}"}


def _rule_number(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    r = next((r for r in spec("rules") if r[0] == key and r[4] is not None), None)
    if r is None:
        stop("This rule has no number")
    if v is None:
        return win("Change the number", key, [field("w", "When", "show", text=r[1]), field("n", "Number", "num", prefs.rule(b, key)[1], must=True)])
    if D(v.get("n")) <= 0 or key == "Bank statement is missing" and D(v["n"]) > 28:
        stop("Enter a number above nothing" + (", at most 28" if key == "Bank statement is missing" else ""), "n")
    return {"toast": f"Saved {_rule_set(b, a, key, n=num(v['n']))}"}


def _rule_own(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    own = dict(b.setting("rules") or {})
    if key in own:
        own.pop(key)
        keep(b, f"Ready rule {key}: same as the firm", rules=own)
        return {"toast": "This client follows the firm again"}
    is_on, n = prefs.rule(b, key)
    keep(b, f"Ready rule {key}: different for this client", rules={**own, key: {"on": is_on, "n": n}})
    return {"toast": "Now it can be changed for this client alone"}


def _workflow(b: Books, a: Access, name: str, q) -> list[dict]:
    rows = []
    for n, w in enumerate(rules.workflows(b)):
        when = w.get("event") if w.get("type") != "Date Based" else f"{w.get('days')} days {w.get('side')} {w.get('field')}"
        rows.append({"key": str(n), "sw": bool(w.get("on", True)), "v": [w["name"], w["module"], when or "", " and ".join(" ".join(str(x) for x in l if x) for l in w.get("lines") or []) or "Always", "; ".join(": ".join(x for x in r if x) for r in w["do"])], "menu": ["Edit workflow rule", "Delete workflow rule"]})
    return [{"b": "table", "cols": ["Name", "Module", "When", "If", "Then"], "rows": rows, "act": "workflow", "empty": "No workflow rule yet"}, {"b": "note", "t": "A mail or a WhatsApp message of a rule is made ready under Mails. A task stands behind the bell. A rule never changes an amount."}]


def _workflow_edit(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    """Four steps in one window; the first answer is the module, because the fields depend on it."""
    have = rules.workflows(b)
    old = have[int(key)] if key.isdigit() and int(key) < len(have) else None
    title = "Edit workflow rule" if old else "New Workflow Rule"
    o = old or {"name": "", "module": "", "type": "Event Based", "event": "Created", "lines": [], "do": []}
    L = lambda k, l, val, opts, **x: {**field(k, l, "list", val, text=val, **x), "opts": opts}  # noqa: E731
    if v is None or not v.get("go"):
        if v is None:
            return win(title, title, [field("go", "", "hidden", ""), field("n", "1. Workflow Rule Name", v=o["name"], must=True), L("m", "Module", o["module"] or "Invoice", list(spec("workflowFields")), must=True), field("desc", "Description", "area", o.get("desc")), {**field("t", "2. Workflow type", "seg", o.get("type") or "Event Based"), "opts": ["Event Based", "Date Based"]}], "Next", wide=640)
        m = v.get("m")
        if m not in spec("workflowFields"):
            stop("Choose the module", "m")
        dated = v.get("t") == "Date Based"
        if dated and m not in rules.DATES:
            stop(f"{m} has no date a rule can go by. Choose Event Based.", "t")
        F = [field("go", "", "hidden", "1"), *(field(k, "", "hidden", v.get(k) or "") for k in ("n", "m", "desc", "t"))]
        F += [field("days", "2. Days", "num", o.get("days") or 3, must=True), {**field("side", "Before or after", "seg", o.get("side") or "before"), "opts": ["before", "after"]}, L("field", "Date", o.get("field") or rules.DATES[m][-1], list(rules.DATES[m]))] if dated else [L("e", "2. Event", o.get("event") or "Created", options("wfEvent"))]
        names = ["", *spec("workflowFields")[m], *(c["name"] for c in (b.setting("custom") or {}).get(rules.MODULES[m], []))]
        for n in range(3):
            l = (o["lines"] + [["", "is", ""]] * 3)[n] if m == o["module"] or not old else ["", "is", ""]
            F += [L(f"f{n}", "3. When field" if not n else "and field", l[0], names), L(f"c{n}", "Condition", l[1], spec("workflowConds")), field(f"v{n}", "Value", v=l[2] if len(l) > 2 else "")]
        for n in range(2):
            d = (o["do"] + [["", ""]] * 2)[n]
            F += [L(f"a{n}", "4. Action" if not n else "and action", d[0] or ("Email alert" if not n else ""), (["", *spec("workflowActions")] if n else spec("workflowActions"))), field(f"x{n}", "To, or field = value", v=d[1] if len(d) > 1 else "", help="A mail address, a phone number, a person, or for Field update: Reference# = text" if not n else "")]
        return win(title, title, F, wide=640)
    lines = [[v.get(f"f{n}"), v.get(f"c{n}") or "is", str(v.get(f"v{n}") or "").strip()] for n in range(3) if v.get(f"f{n}")]
    acts = [[v.get(f"a{n}"), str(v.get(f"x{n}") or "").strip()] for n in range(2) if v.get(f"a{n}")]
    if not (v.get("n") or "").strip() or any(w["name"] == v["n"].strip() for w in have if w is not old):
        stop("Enter a name that is not there yet", "n")
    if not acts:
        stop("Choose an action", "a0")
    for act, to in acts:
        if act == "Email alert" and "@" not in to:
            stop("Enter the mail address the alert goes to", "x0")
        if act == "Field update" and "=" not in to:
            stop("Write the field and its value, for example Reference# = checked", "x0")
        if act == "Ask for approval" and v.get("t") == "Date Based":
            stop("An approval can be asked only when something is created or edited", "a0")
    row = {"name": v["n"].strip()[:80], "module": v["m"], "desc": v.get("desc") or "", "type": v.get("t"), "event": v.get("e") or "", "days": num(v.get("days")) if v.get("days") else "", "side": v.get("side") or "", "field": v.get("field") or "", "lines": lines, "do": acts, "on": o.get("on", True)}
    keep(b, f"Workflow rule {row['name']} saved", old, row, workflow=[row if w is old else w for w in have] if old else [*have, row])
    return {"toast": "Rule saved"}


def _workflow_switch(b: Books, a: Access, name: str, key: str, v, ok, gone=False) -> dict:
    have = [dict(w) for w in rules.workflows(b)]
    if not key.isdigit() or int(key) >= len(have):
        stop("This rule is not there any more")
    w = have[int(key)]
    if gone:
        if "delete" not in ok:
            raise Ask(ask="sure", title="Delete", text=f"Delete the rule {w['name']}?", yes="Delete", code="delete")
        have.pop(int(key))
    else:
        w["on"] = not w.get("on", True)
    keep(b, f"Workflow rule {w['name']} {'deleted' if gone else 'on' if w['on'] else 'off'}", workflow=have)
    return {"toast": "Deleted" if gone else f"{w['name']} is {'on' if w['on'] else 'off'}"}


def _scheduled(b: Books, a: Access, name: str, q) -> list[dict]:
    from .models import Simple
    rows = []
    for x in Simple.objects.filter(book=b.book, page="schedules").exclude(status="Stopped"):
        d = x.data
        rows.append({"key": x.key, "sw": x.status == "Active", "go": f"reports/{d.get('report')}", "v": [x.name, d.get("freq") or "", date(x.date) if x.date else "", str(d.get("to") or ""), d.get("as") or "PDF"], "menu": ["Delete schedule"]})
    return [{"b": "table", "cols": ["Report", "Frequency", "Next", "To", "As"], "rows": rows, "act": "schedule", "empty": "No scheduled report yet. Open a report and choose Schedule Report."}, {"b": "links", "rows": [["Reports", "reports"]]}]


def _schedule_switch(b: Books, a: Access, name: str, key: str, v, ok, gone=False) -> dict:
    from .models import Simple
    x = Simple.objects.filter(book=b.book, page="schedules", key=key).first()
    if x is None:
        stop("This schedule is not there any more")
    store.log(b, "settings", f"Scheduled report {x.name} {'deleted' if gone else 'off' if x.status == 'Active' else 'on'}", "settings")
    if gone:
        x.delete()
        return {"toast": "Deleted"}
    x.status = "Inactive" if x.status == "Active" else "Active"
    x.save()
    return {"toast": f"{x.name} is {'on' if x.status == 'Active' else 'off'}"}


def _bankrules(b: Books, a: Access, name: str, q) -> list[dict]:
    from .banking import rules as bank_rules
    rows = []
    for r in bank_rules(b):
        if not r.get("firm"):
            continue
        acc = b.accounts.get(r.get("acc"))
        rows.append({"v": [r["name"], r["apply"], (" or " if r.get("match") else " and ").join(" ".join(map(str, c)) for c in r["crit"]), r["as"], acc.name if acc else "", f"GST{num(r['gst'])}" if r.get("gst") not in (None, "") else ""]})
    return [{"b": "table", "cols": ["Rule Name", "Apply To", "Criteria", "Record As", "Account", "Tax"], "rows": rows, "empty": "No rule for all clients yet"}, {"b": "note", "t": "These rules hold for the bank lines of all clients. They are made and changed in Banking, Manage Rules: tick \"For all clients of the firm\"."}, {"b": "links", "rows": [["Manage Rules", "banking/rules"]]}]


_godown_names, _godown_names_save = _names("godowns", "Godown", "Godowns", "With two godowns or more, an item moves between them with a Transfer Order, and Warehouse shows in the forms. The value of the stock is one for the client.", "Transfer Orders, invoices, bills, stock reports")
_tags, _tags_save = _names("cost_centres", "Cost centre / Branch", "Cost Centres", "Each line of a document can have a cost centre, and every report can be seen for one of them.", "Sales, purchases, journals, every report")

PAGES = {"Organisation Profile": _profile, "Opening Balances": _opening, "Branches and GSTINs": _branches, "Godowns": _godown, "Branding": _branding, "Customer Portal": _portal, "GST Settings": _gst, "Tax Rates": _rates, "Default Tax Preference": _taxpref, "Tax Exemptions": _exempt, "TDS and TCS Rates": _tds,
         "Transaction Number Series": _series, "Payment Terms": _terms, "Currencies": _currencies, "Cost Centres (Reporting Tags)": _tags, "Custom Fields": _custom, "Invoice Templates": _template, "Email Templates": _mail_texts, "Mails": _mails, "Reminders": _reminders, "Ready Rules": _ready, "Workflow Rules": _workflow,
         "Scheduled Reports": _scheduled, "Bank Rules of the Firm": _bankrules}
SAVES = {"Organisation Profile": _profile_save, "Opening Balances": _opening_save, "Godowns": _godown_save, "Branding": _branding_save, "Customer Portal": _portal_save, "GST Settings": _gst_save, "Default Tax Preference": _taxpref_save, "Transaction Number Series": _series_save, "Payment Terms": _terms_save,
         "Currencies": _currencies_save, "Cost Centres (Reporting Tags)": _tags_save, "Invoice Templates": _template_save}
TOP = {"Branches and GSTINs": ["New Branch"], "Tax Exemptions": ["New Tax Exemption"], "Reminders": ["New Reminder"], "Workflow Rules": ["New Workflow Rule"]}
gone = lambda f: lambda *x: f(*x, gone=True)  # noqa: E731
DOES = {"New Branch": _branch, "Edit branch": _branch, "Delete branch": _branch_delete, "switch portal": _portal_switch, "Remove the demo client": _demo_gone, "New Tax Exemption": _exempt_new, "Delete exemption": _exempt_gone, "New Custom Field": _custom_edit, "Edit field": _custom_edit, "switch field": _custom_switch,
        "Delete field": gone(_custom_switch), "Email template": _mail_text, "Preview": _preview, "New Reminder": _reminder, "Edit reminder": _reminder, "switch reminder": _reminder_switch, "Delete reminder": gone(_reminder_switch), "switch rule": _rule_switch, "Change the number": _rule_number, "Different for this client": _rule_own, "Same as the firm": _rule_own,
        "New Workflow Rule": _workflow_edit, "Edit workflow rule": _workflow_edit, "switch workflow": _workflow_switch, "Delete workflow rule": gone(_workflow_switch), "switch schedule": _schedule_switch, "Delete schedule": gone(_schedule_switch)}

from . import setdata, setpeople  # noqa: E402  (they add their pages)

for m in (setpeople, setdata):
    PAGES.update(m.PAGES)
    SAVES.update(m.SAVES)
    TOP.update(m.TOP)
    DOES.update(m.DOES)
