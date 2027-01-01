"""
Balances from a file (brief, K2, K4 and F11): the opening balances, and the trial balance of a client without full books. Each ledger
of the file gets an account of these books: one that is there, or a new one of a type. What is proposed comes from the name, then
from the group of Tally; a person looks at it in the preview.
"""
from __future__ import annotations

import datetime as dt
import json
import re

from . import ledger, save as saving, store
from .books import day
from .forms import Ask, stop
from .ledger import is_pl
from .lists import TY
from .models import Account, Document, Party
from .spec import options, spec
from .sums import D, ZERO
from .text import date, fm

TOTAL = re.compile(r"^(grand )?totals?\b|^difference in opening|^opening balance adjustment", re.I)
CUSTOMER, VENDOR, NEW = "party:c", "party:v", "new:"
OF_TYPE = {"Stock": "stock", "Suspense Account": "suspense"}


def groups() -> dict[str, str]:
    return {g.lower(): t for g, t in spec("tally")["groups"]}


def proposed(b, name: str, group: str, parties: bool) -> str:
    """The account for a ledger: the one of this name, a usual name, or a new one of the type that belongs to its group."""
    n = " ".join(name.lower().split())
    got = next((x.key for x in b.accounts.values() if x.name.lower() == n or x.code and x.code.lower() == n), "")
    if got:
        return got
    kind = groups().get(group.lower(), "") or (group if group in options("accType") else "")
    if kind.startswith("Customer"):
        return CUSTOMER if parties else "ar"
    if kind.startswith("Vendor"):
        return VENDOR if parties else "ap"
    for pattern, key in spec("ledgerNames"):
        if re.search(pattern, n) and key in b.accounts and (b.accounts[key].active or key in ("owner", "capital")):
            x = b.accounts[key]
            return key if x.active else next((k for k in ("owner", "capital", "partcap") if k in b.accounts and b.accounts[k].active), key)
    if kind in ("Other Current Asset", "") and re.search(r"\bbank\b", n) and not re.search(r"deposit|charge|interest|guarantee|loan|\bfd\b", n):
        kind = "Bank"
    if kind in OF_TYPE:
        return OF_TYPE[kind]
    if kind == "Other Current Liability or Asset":
        kind = "Other Current Liability"
    return NEW + kind if kind in options("accType") else ""


def map_options(b, parties: bool) -> list[list[str]]:
    """[value, text, second line, heading] for the list behind each ledger."""
    from . import picks
    return [*([[CUSTOMER, "A customer", "opening balance of the customer with this name", "People"], [VENDOR, "A vendor", "opening balance of the vendor with this name", "People"]] if parties else []),
            *[[NEW + t, f"New account: {t}", "", "New"] for t in options("accType") if t not in ("Accounts Receivable", "Accounts Payable", "Stock")], *picks.accounts(b, "all")]


def read(run) -> list[dict]:
    """The ledgers of the file with what they stand under. A heading of Tally's groups is no ledger."""
    known, body = groups(), run.t.data["body"]
    g = lambda r, label: run.get(r, label) if run.has(label) else None  # noqa: E731
    rows, under = [], ""
    names = [str(r[run.at["Ledger"]]).strip() for _, r in body]
    for i, (n, r) in enumerate(body):
        row = {"lines": [n], "name": " ".join(names[i].split())}
        if not row["name"] or TOTAL.search(row["name"]):
            continue
        if row["name"].lower() in known and not run.has("Group"):
            after = next((x for x in names[i + 1:] if x), "")
            if after and after.lower() not in known and not TOTAL.search(after):
                under = row["name"]
                continue
        try:
            dr, cr = D(g([n, r], "Debit")), D(g([n, r], "Credit"))
            net = (-dr if run.dec and re.search(r"(?i)\bdr\b", str(r[run.at["Debit"]]) if run.has("Debit") else "") else dr) - cr
            if run.at.get("Debit") == run.at.get("Credit"):  # one column, with Dr or Cr behind the number
                text = str(r[run.at["Debit"]])
                net = abs(dr) * (-1 if re.search(r"(?i)\bcr\b", text) else 1 if re.search(r"(?i)\bdr\b", text) else (1 if dr >= 0 else -1))
            row.update(group=g([n, r], "Group") or under, net=net, party=g([n, r], "Party"), no=g([n, r], "Bill Number"), on=g([n, r], "Bill Date"), due=g([n, r], "Due Date"))
            if run.page == "tb":
                row["prev"] = D(g([n, r], "Debit last year")) - D(g([n, r], "Credit last year"))
        except Exception as e:  # a cell that cannot be read
            row["bad"] = str(getattr(e, "detail", e))
        if "bad" in row or row["net"] or row.get("prev"):
            rows.append(row)
    return rows


def go(run):
    rows, maps = read(run), run.t.data.get("maps") or {}
    parties = run.page == "opening"
    for r in rows:
        if "bad" in r:
            r["v"] = ""
            continue
        r["v"] = maps.get(r["name"]) if r["name"] in maps else ({"c": CUSTOMER, "v": VENDOR}.get(_side(run, r)) if r.get("party") else proposed(run.b, r["name"], r["group"] or "", parties))
        if r["v"] and r["v"] not in run.b.accounts and not r["v"].startswith((NEW, "party:")):
            r["v"] = ""
    run.map_options = lambda: map_options(run.b, parties)
    seen = {}
    for r in rows:
        if "bad" not in r and not r.get("party"):
            x = seen.setdefault(r["name"], {"key": r["name"], "group": r["group"] or "", "net": ZERO, "v": r["v"]})
            x["net"] += r["net"]
    run.maps = [{"key": x["key"], "group": x["group"], "dr": fm(x["net"]) if x["net"] > 0 else "", "cr": fm(-x["net"]) if x["net"] < 0 else "", "v": x["v"]} for x in seen.values()]
    (_opening if parties else _trial)(run, rows)


def _side(run, r) -> str:
    n = r["name"].lower()
    return "c" if re.search("receiv|debtor|customer", n) else "v" if re.search("payab|creditor|vendor|supplier", n) else ""


def account_for(run, r) -> str:
    """The key of the account, a new one is made when that was chosen."""
    b, v = run.b, r["v"]
    if not v:
        stop("Choose the account for this ledger")
    if not v.startswith(NEW):
        return v
    have = next((x.key for x in b.accounts.values() if x.name.lower() == r["name"].lower()), None)
    if have:
        return have
    return new_account(run, r["name"], v[len(NEW):]).key


def new_account(run, name: str, type_: str) -> Account:
    b = run.b
    x = Account.objects.create(book=b.book, key=saving.key_for(Account, b, "a"), name=name[:200], type=type_, line=saving.line_for(b, type_), position=len(b.accounts))
    b.know(x)
    run.made["new"].append(["Account", x.pk, x.name])
    return x


def new_party(run, name: str, kind: str, **data) -> Party:
    b = run.b
    gstin = data.pop("gstin", "")
    x = Party.objects.create(book=b.book, kind=kind, key=saving.key_for(Party, b, kind), name=name[:200], gstin=gstin, pan=data.pop("pan", "") or gstin[2:12], state=data.pop("state", "") or gstin[:2] or b.book.org.get("state") or "", terms="Net 30", currency="INR",
                             treatment="Registered Business - Regular" if gstin else "Consumer" if kind == "c" else "Unregistered Business", data={k: v for k, v in data.items() if v})
    b.know(x)
    run.made["new"].append(["Party", x.pk, x.name])
    return x


def _opening(run, rows):
    """Typed balances of the ledgers; customers and vendors bill by bill. What is not in the file stays as it is."""
    b, last = run.b, run.b.book.start - dt.timedelta(1)
    store.must_be_open(b, "journal", last)
    doc = Document.objects.filter(book=b.book, kind="open").first()
    values = {b.account_of[l.account_id].key: (l.debit, l.credit) for l in doc.lines.all()} if doc else {}
    was, sums, bills = {k: [str(x[0]), str(x[1])] for k, x in values.items()}, {}, []
    have = {(d.party_id, d.number.lower()) for d in Document.objects.filter(book=b.book, kind__in=("opinv", "opbill")).exclude(status="Void")}
    for r in rows:
        def one(_, r=r):
            if "bad" in r:
                stop(r["bad"])
            said = {"text": r["name"] + (f", {r['party']}" if r.get("party") else ""), "amt": f"{fm(abs(r['net']))} {'Dr' if r['net'] > 0 else 'Cr'}"}
            if r["v"].startswith("party:") or r.get("party"):
                side = r["v"][-1] if r["v"].startswith("party:") else _side(run, r)
                if not side:
                    stop("With a name in Party the ledger has to be Accounts Receivable or Accounts Payable")
                amt = r["net"] if side == "c" else -r["net"]
                if amt < 0:
                    stop("An advance stands on the other side. Enter it as a journal on the first day of the books.")
                name = r.get("party") or r["name"]
                x = run._by(side).get(" ".join(name.lower().split())) or new_party(run, name, side)
                no = r.get("no") or "Opening balance"
                if (x.pk, no.lower()) in have:
                    return {**said, "state": "old", "why": "This open bill is there already"}
                on = r.get("on") or last
                if on > last:
                    stop(f"An open bill of {date(on)} is not from before the books start ({date(b.book.start)})")
                have.add((x.pk, no.lower()))
                bills.append({"t": "opinv" if side == "c" else "opbill", "no": no, "date": on, "due": r.get("due") or on, "party": x.key, "amt": amt, "status": "Open", "lines": []})
                return said
            key = account_for(run, r)
            x = b.accounts[key]
            if key in ("ar", "ap", "stock"):
                stop({"ar": "Customers", "ap": "Vendors", "stock": "The stock"}[key] + {"stock": " comes from the opening stock of the items. Import the items."}.get(key, " are entered one by one: write each name in the column Party"))
            if is_pl(x):
                stop(f"{x.name} is an income or an expense. It starts at zero and has no opening balance.")
            if key != "obo":
                sums[key] = sums.get(key, ZERO) + r["net"]
            return said
        run.one([[r["lines"][0], []]], one)
    for k, n in sums.items():
        values[k] = (max(n, ZERO), max(-n, ZERO))
    run.hold += bills
    run._put()
    b.quiet = False
    b.load()
    if sums:
        run.made["opening"] = was
        store.set_opening(b, values)
    store.post_opening(b)
    gap = ledger.balance(b, "obo", last)
    run.notes.append(["ok", "With these balances both sides agree. Opening Balance Offset is zero."] if not gap else ["", f"After this import the two sides differ by {fm(abs(gap))}. It stands in Opening Balance Offset until it is zero."])


def _trial(run, rows):
    """One journal with all balances of a day, marked as a trial balance."""
    b, lines, prev = run.b, [], {}
    on = day(run.t.data.get("day") or None) or b.today
    if on < b.book.start:
        stop(f"The books start on {date(b.book.start)}. A trial balance of {date(on)} is from before. Use the opening balances.", "day")
    store.must_be_open(b, "journal", on)
    old = Document.objects.filter(book=b.book, kind="journal", date=on, data__tb=1).exclude(status__in=("Void", "Rejected")).first()
    for r in rows:
        def one(_, r=r):
            if "bad" in r:
                stop(r["bad"])
            key = account_for(run, r)
            if r["net"]:
                lines.append({"acc": key, "dr": max(r["net"], ZERO), "cr": max(-r["net"], ZERO), "desc": r["name"] if b.accounts[key].name != r["name"] else ""})
            if r.get("prev"):
                x = b.accounts[key]
                prev[x.line] = prev.get(x.line, ZERO) + (r["prev"] if x.type in ASSET else -r["prev"])
            return {"text": f"{r['name']}: {b.accounts[key].name}", "amt": f"{fm(abs(r['net']))} {'Dr' if r['net'] > 0 else 'Cr'}"}
        run.one([[r["lines"][0], []]], one)
    gap = sum((l["dr"] - l["cr"] for l in lines), ZERO)
    ok, others = run.ok or [], Document.objects.filter(book=b.book, date__lte=on, kind__in=TY.values()).exclude(data__tb=1).exclude(status__in=("Draft", "Void", "Rejected")).exists()
    run.notes.append(["ok", f"Debit and credit agree: {fm(sum((l['dr'] for l in lines), ZERO))}."] if not gap else ["", f"Debit and credit differ by {fm(abs(gap))}. The difference goes to the Suspense Account until it is found."])
    if others:
        run.notes.append(["", f"There are entries in these books up to {date(on)}. Does the trial balance hold them too, they count twice."])
    if old:
        run.notes.append(["", f"A trial balance of {date(on)} is there already ({old.number}). " + ("It becomes void and this one takes its place." if run.over else "Choose Overwrite in the first step to replace it.")])
    if run.ok is None:
        return
    if any(r["state"] == "bad" for r in run.rows):
        stop("Every ledger needs its account, else the two sides do not agree")
    if old and not run.over:
        stop(f"A trial balance of {date(on)} is there already. Choose Overwrite to replace it.")
    if gap and "gap" not in ok:
        raise Ask(ask="sure", title="Debit and credit differ", text=f"The difference of {fm(abs(gap))} goes to the Suspense Account. Look for it before the accounts are signed.", yes="Import", code="gap")
    if others and "others" not in ok:
        raise Ask(ask="sure", title="There are entries already", text=f"These books have entries up to {date(on)}. Does the trial balance hold them too, they count twice.", yes="Import", code="others")
    if gap:
        lines.append({"acc": "suspense", "dr": max(-gap, ZERO), "cr": max(gap, ZERO), "desc": "Difference of the trial balance"})
    b.quiet = False
    b.load()
    if old:
        run.made["docwas"].append([old.key, json.loads(json.dumps(b.as_dict(old), default=str))])
        store.change(b, old, status="Void", void_reason=f"Replaced by the trial balance of {run.t.file_name}")
        run.made["docwas"][-1].append(old.version)
    d = {"t": "journal", "no": store.next_number(b, "journal", on), "date": on, "tb": 1, "notes": f"Trial balance of {date(on)}, imported from {run.t.file_name}", "vt": "Journal", "lines": lines, "by": run.a.user.get_full_name() or run.a.user.username}
    d["status"] = saving.status_for(b, run.a, "journals", d, False)
    x = store.put(b, d)
    run.made["docs"].append([x.key, x.version])
    if prev:
        run.made["settings"] = {"prev": b.setting("prev")}
        b.book.settings = {**b.book.settings, "prev": {**(b.setting("prev") or {}), **{k: str(n) for k, n in prev.items() if k and n}}}
        b.book.save()
    store.log(b, "create", f"Trial balance of {date(on)} imported, {len(lines)} ledgers", "journals", x.key, x.number)


ASSET = {"Other Asset", "Other Current Asset", "Cash", "Bank", "Fixed Asset", "Stock", "Payment Clearing", "Accounts Receivable", "Deferred Tax Asset", "Expense", "Cost of Goods Sold", "Other Expense"}
__all__ = ["go", "map_options", "new_account", "new_party", "proposed"]
