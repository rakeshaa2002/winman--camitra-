"""
The pages of the accountant (brief, Part F): vouchers with the keys of Tally, bulk entry, currency adjustments, transaction locking.

There is one store for both ways of working. A voucher with one party is saved as Payment Received or Payment Made, everything else
as a journal that knows its voucher type. The browser sends what was typed; names, sums, open bills and numbers come from here.
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from collections import Counter, defaultdict

from django.db.models import Sum
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import banking, forms, stock, store
from .access import Access
from .actions import field, win
from .assets import month_end
from .books import Books, HOLD, balance, day
from .forms import Ask, stop
from .ledger import balances
from .lists import PG, owed
from .models import Allocation, BankLine, BookEvent, Document, Entry, PeriodLock
from .save import save
from .spec import options, spec
from .statement import amount as read_amount, read_day
from .sums import D, ZERO, r2
from .text import date, fm, num, rs

ONE = dt.timedelta(1)

# ------------------------------------------------ vouchers

VOUCHER = {"F4": "Contra", "F5": "Payment", "F6": "Receipt", "F7": "Journal"}
TOP = {"F4": "From (Cr)", "F5": "Paid from (Cr)", "F6": "Received in (Dr)"}
OPENS = {"F8": "invoices/new", "F9": "bills/new", "Alt+F8": "creditnotes/new", "Alt+F9": "vendorcredits/new"}
SETTLES = {"F5": ("payments", "v", ("bill", "opbill")), "F6": ("receipts", "c", ("invoice", "opinv"))}
MOST_ROWS = 300


def _name(b: Books, at: str) -> str:
    if at.startswith("p:"):
        p = b.parties.get(at[2:])
        return p.name if p else ""
    return b.accounts[at].name if at in b.accounts else ""


def _lines(s: dict) -> list[dict]:
    return [l for l in s.get("lines") or [] if l.get("acc") and (D(l.get("dr")) or D(l.get("cr")))]


def _one(b: Books, s: dict):
    """The party of a payment or receipt with a single line, when the money goes the usual way."""
    rows = _lines(s)
    if s["k"] not in SETTLES or len(rows) != 1 or not rows[0]["acc"].startswith("p:"):
        return None
    p = b.parties.get(rows[0]["acc"][2:])
    return p if p and p.kind == SETTLES[s["k"]][1] else None


def _bills(b: Books, s: dict, p) -> dict:
    """The open bills of the party, the oldest first. What was typed in the list stays."""
    docs, left = banking.open_of(b, p, SETTLES[s["k"]][2]), D(_lines(s)[0]["dr"])
    al = s.get("al") if s.get("al_of") == p.key and s.get("al") is not None else None
    if al is None:
        al = {}
        for d in docs:
            take = min(left - sum(al.values(), ZERO), balance(d))
            if take > 0:
                al[d.key] = take
    used = sum((D(x) for x in al.values()), ZERO)
    rest = left - used
    return {"cols": ["Invoice" if s["k"] == "F6" else "Bill", "Date", "Due date", "Open"], "used": fm(used), "rest": fm(rest), "over": rest < 0,
            "rows": [{"key": d.key, "v": [d.number, date(d.date), date(d.due), fm(balance(d))], "amt": num(al[d.key]) if D(al.get(d.key)) else ""} for d in docs],
            "text": "No open document. The amount becomes an advance." if not docs else f"{fm(-rest)} more than the amount of the voucher" if rest < 0 else f"Against bills {fm(used)}" + (f", advance {fm(rest)}" if rest else ""),
            "al": {k: num(x) for k, x in al.items() if D(x)}}


def voucher(b: Books, a: Access, s: dict | None) -> dict:
    """The voucher on the screen, with everything that follows from what was typed."""
    a.need("vouchers")
    s = {**(s or {})}
    k = s["k"] = s.get("k") if s.get("k") in VOUCHER else "F5"
    on = day(s.get("date")) or b.today
    s["date"] = str(on)
    have = balances(b, on)
    if k != "F7" and s.get("acc") not in b.accounts:
        s["acc"] = next((x.key for x in b.accounts.values() if x.type == "Bank" and x.active), "cash")
    least = 2 if k == "F7" else 1
    lines = [{x: str(l.get(x) or "") for x in ("acc", "dr", "cr")} for l in (s.get("lines") or [])[:MOST_ROWS]]
    while len(lines) < least or lines and _typed(lines[-1]):
        lines.append({"acc": "", "dr": "", "cr": ""})
    s["lines"] = lines
    dr, cr = (sum((D(l[x]) for l in lines), ZERO) for x in ("dr", "cr"))
    p = _one(b, s)
    bills = None
    if p and p.currency == "INR":
        bills = _bills(b, s, p)
        s["al"], s["al_of"] = (bills["al"] if s.get("al") is not None and s.get("al_of") == p.key else None), p.key
    kind = {"F5": "payment", "F6": "receipt"}[k] if p else "journal"
    due, free = owed(b) if any(l["acc"].startswith("p:") for l in lines) else ({}, {})

    def small(at: str) -> str:
        if at.startswith("p:") and at[2:] in b.parties:
            x = b.parties[at[2:]]
            return _owes(x, due.get(x.pk, ZERO) - free.get(x.pk, ZERO))
        return f"Balance {_side(have.get(at, ZERO))}" if at in b.accounts else ""
    return {"s": s, "keys": [list(x) for x in spec("vouchers")], "title": f"{VOUCHER[k]} Voucher", "no": store.next_number(b, kind, on, take=False), "date": date(on), "journal": k == "F7",
            "top": None if k == "F7" else {"label": TOP[k], "text": b.accounts[s["acc"]].name, "small": rs(have.get(s["acc"], ZERO))},
            "lines": [{"text": _name(b, l["acc"]), "small": small(l["acc"])} for l in lines], "dr": fm(dr), "cr": fm(cr), "diff": fm(abs(dr - cr)) if k == "F7" and dr != cr else "", "bills": bills,
            "can": a.can("vouchers", "c"), "waits": a.waits, "day": of_day(b, on), "help": [list(x) for x in spec("keys")], "locked": _locked_text(b, "journal" if kind == "journal" else kind, on)}


def _typed(l: dict) -> bool:
    return bool(D(l.get("dr")) or D(l.get("cr")))


def _side(v) -> str:
    return fm(abs(v)) + (" Dr" if v > 0 else " Cr" if v < 0 else "")


def _owes(p, v) -> str:
    return fm(abs(v)) + ((" to receive" if v >= 0 else " advance") if p.kind == "c" else (" to pay" if v >= 0 else " advance"))


def _locked_text(b: Books, kind: str, on: dt.date) -> str:
    l = store.lock_on(b, kind, on)
    return f"{store.part_of(kind)} is locked up to {date(l.date)}" if l else ""


def ledgers(b: Books, k: str, on: dt.date) -> list[list]:
    """What stands behind "Ledger or party" of a voucher: accounts with their balance, and the parties under the two Tally groups."""
    from .picks import accounts
    have = balances(b, on)
    shut = ("Accounts Receivable", "Accounts Payable", "Stock") + (banking.TYPES if k == "F7" else ())
    out = [[r[0], r[1], _side(have[r[0]]) if have.get(r[0]) else "", r[3]] for r in accounts(b, "bank" if k == "F4" else "all") if r[3] not in shut]
    if k == "F4":
        return out
    due, free = owed(b)
    for kind, group in (("c", "Sundry Debtors"), ("v", "Sundry Creditors")) if k != "F5" else (("v", "Sundry Creditors"), ("c", "Sundry Debtors")):
        out += [["p:" + p.key, p.name, _owes(p, due.get(p.pk, ZERO) - free.get(p.pk, ZERO)), group] for p in sorted((p for p in b.parties.values() if p.kind == kind and p.active), key=lambda p: p.name.lower())]
    return out


def of_day(b: Books, on: dt.date) -> dict:
    """Every voucher of a day, whoever made it and on whichever page."""
    q = Entry.objects.filter(book=b.book, live=True, date=on, part__in=("main", "bounce", "writeoff")).select_related("document").annotate(v=Sum("lines__debit")).order_by("id")
    rows = []
    for e in q[:MOST_ROWS]:
        d = e.document
        go = "" if d is None else f"{PG[d.kind]}/{d.key}" if d.kind in PG and PG[d.kind] != "banking" else f"voucher/{d.key}"
        who = b.party_of[d.party_id].name if d is not None and d.party_id else e.text
        rows.append({"id": e.pk, "go": go, "v": [e.voucher, e.number, (who or e.text or "")[:120], fm(e.v or ZERO)]})
    return {"cols": ["Voucher Type", "Number", "Particulars", "Amount"], "rows": rows, "title": f"Vouchers of {date(on)}"}


def save_voucher(b: Books, a: Access, s: dict, ok: list[str], why: str) -> dict:
    a.need("vouchers", "c")
    k = s.get("k")
    if k not in VOUCHER:
        stop("Choose the kind of voucher")
    on, rows, type_ = day(s.get("date")), _lines(s), VOUCHER[k]
    if on is None:
        stop("Enter the date", "date")
    if on > b.today and "A later date" not in ok:
        raise Ask(ask="sure", title="A later date", text=f"{date(on)} is after today, {date(b.today)}. Save the voucher with this date?", yes="Save", code="A later date")
    for n, l in enumerate(s.get("lines") or [], 1):
        if l.get("acc") and not _typed(l):
            stop(f"Line {n}: type the amount")
        if not l.get("acc") and _typed(l):
            stop(f"Line {n}: choose a ledger or a party")
    if not rows:
        stop("Choose a ledger and type the amount")
    for n, l in enumerate(rows, 1):
        at = l["acc"]
        if not (at[2:] in b.parties if at.startswith("p:") else at in b.accounts):
            stop(f"Line {n}: this ledger is not there any more")
        if D(l.get("dr")) < 0 or D(l.get("cr")) < 0:
            stop("Type the amount on the other side instead of a minus" if k == "F7" else "An amount less than nothing cannot be entered. Use the other kind of voucher.")
        if D(l.get("dr")) and D(l.get("cr")):
            stop(f"Line {n}: debit or credit, not both")
        type_of = "" if at.startswith("p:") else b.accounts[at].type
        if type_of in ("Accounts Receivable", "Accounts Payable"):
            stop("Choose the customer or the vendor instead of the whole account")
        if k == "F4" and type_of not in banking.TYPES:
            stop("A contra voucher has cash and bank accounts only. Use F5 Payment or F6 Receipt.")
        if k == "F7" and type_of in banking.TYPES:
            stop("A journal voucher has no cash or bank. Use F4 Contra, F5 Payment or F6 Receipt.")
    gap = sum((D(l.get("dr")) - D(l.get("cr")) for l in rows), ZERO)
    if k == "F7" and gap:
        stop(f"Debit and credit are not equal. Difference {fm(abs(gap))}")
    top = b.accounts.get(s.get("acc") or "")
    if k != "F7":
        if top is None or top.type not in banking.TYPES:
            stop("Choose the cash or bank account at the top")
        if any(l["acc"] == top.key for l in rows):
            stop(f"{top.name} stands on both sides")
    p = _one(b, s)
    text = str(s.get("text") or "").strip()
    got = _settled(b, a, s, p, top, on, text, ok) if p else _as_journal(b, a, s, rows, top, on, text, type_, ok)
    doc = b.document(got["key"])
    return {"toast": f"{type_} {doc.number} " + ("waits for approval" if doc.status == "Pending Approval" else "is post-dated, it comes into the books on its day" if doc.status == "Post-dated" else "saved"), "clear": 1, "key": doc.key, "page": got["page"]}


def _settled(b: Books, a: Access, s: dict, p, top, on, text, ok) -> dict:
    page = SETTLES[s["k"]][0]
    if p.currency != "INR":
        stop(f"{p.name} has the currency {p.currency}. Enter it in {'Payments Received' if page == 'receipts' else 'Payments Made'}, there the exchange rate is asked.")
    bills = _bills(b, s, p)
    _, label, where, _ = forms.MONEY_PAGES[page]
    f = forms.start(b, a, page, {"party": p.key})
    f["v"].update({"Payment Date": str(on), label: num(_lines(s)[0]["dr"]), where: top.key, "Payment Mode": "Cash" if top.type == "Cash" else options("mode")[0], "Notes (Internal use)": text})
    f["al"], f["touched"], f["tab"] = {k: {"amt": x, "tds": ""} for k, x in bills["al"].items()}, 1, 0
    return save(b, a, f, "Save as Paid", ok, "")


def _as_journal(b: Books, a: Access, s: dict, rows, top, on, text, type_, ok) -> dict:
    """Payment and receipt with more than one line, contra, journal."""
    def line(l, dr, cr):
        p = b.parties[l["acc"][2:]] if l["acc"].startswith("p:") else None
        return {"acc": ("ar" if p.kind == "c" else "ap") if p else l["acc"], "party": p.key if p else "", "dr": num(dr) if dr else "", "cr": num(cr) if cr else ""}
    k, whole = s["k"], sum((D(l.get("dr")) for l in rows), ZERO)
    if k == "F7":
        out = [line(l, D(l.get("dr")), D(l.get("cr"))) for l in rows]
    elif k == "F6":
        out = [{"acc": top.key, "party": "", "dr": num(whole), "cr": ""}] + [line(l, ZERO, D(l["dr"])) for l in rows]
    else:
        out = [line(l, D(l["dr"]), ZERO) for l in rows] + [{"acc": top.key, "party": "", "dr": "", "cr": num(whole)}]
    f = forms.start(b, a, "journals", {"vt": type_})
    f["v"].update({"Date": str(on), "Notes": text or f"{type_} voucher"})
    f["lines"] = out
    return save(b, a, f, "Save and Publish", ok, "")


# ------------------------------------------------ bulk entry

COLS = [["date", "Date"], ["acc", "Expense Account"], ["amt", "Amount"], ["gst", "Tax"], ["via", "Paid Through"], ["party", "Vendor"], ["notes", "Notes"]]
SAYS = {"date": r"date", "acc": r"account|ledger|head", "amt": r"amount|rupees|^rs", "gst": r"tax|gst", "via": r"paid|through|mode", "party": r"vendor|party|supplier", "notes": r"note|narration|description|remark"}


def _find(rows, name: str):
    """A record by its name as a person types it."""
    want = " ".join(name.lower().split())
    return next((x.key for x in rows if " ".join(x.name.lower().split()) == want), None) if want else None


def _tax(b: Books, text: str, on: dt.date) -> str | None:
    t = text.lower().replace("gst", "").replace("i", "").replace("%", "").strip()
    if t in ("", "no tax", "no", "none", "-", "ml"):
        return ""
    return next((r for r in forms.gst_rates(on) if read_amount(t) is not None and D(r) == read_amount(t)), None)


def pasted(b: Books, text: str) -> dict:
    """Lines copied from Excel. Columns by their heading, or in the order of the brief: date, account, amount, notes."""
    lines = [l for l in text.replace("\r", "").split("\n") if l.strip()][:MOST_ROWS + 1]
    if not lines:
        stop("Paste at least one line", "t")
    sep = next((c for c in ("\t", ";") if c in lines[0]), ",")
    cells = [[c.strip() for c in r] for r in csv.reader(lines, delimiter=sep)]
    at = {}
    if read_day(cells[0][0]) is None:
        for k, want in SAYS.items():
            n = next((n for n, c in enumerate(cells[0]) if n not in at.values() and re.search(want, c.lower())), None)
            if n is not None:
                at[k] = n
        if "acc" in at or "amt" in at:
            cells = cells[1:]
        else:
            at = {}
    if not at:
        at = {k: n for n, (k, _) in enumerate(COLS)} if max(len(r) for r in cells) > 5 else {"date": 0, "acc": 1, "amt": 2, "notes": 3, "party": 4}
    if len(cells) > MOST_ROWS:
        stop(f"Not more than {MOST_ROWS} lines at once", "t")
    rows, open_ = [], 0
    for r in cells:
        c = {k: r[n] if n < len(r) else "" for k, n in at.items()}
        on = read_day(c.get("date") or "")
        n = read_amount(c.get("amt") or "")
        row = {"date": str(on) if on else "", "acc": _find([x for x in b.accounts.values() if x.active], c.get("acc") or "") or "", "amt": num(n) if n else "", "gst": _tax(b, c.get("gst") or "", on or b.today) or "",
               "via": _find([x for x in b.accounts.values() if x.type in banking.TYPES], c.get("via") or "") or "cash", "party": _find([p for p in b.parties.values() if p.kind == "v"], c.get("party") or "") or "", "notes": (c.get("notes") or "")[:500]}
        lost = [c[k] for k in ("date", "acc", "amt", "gst", "via", "party") if c.get(k) and not row[k] and not (k == "gst" and _tax(b, c[k], on or b.today) == "")]
        lost += [c["via"]] if c.get("via") and row["via"] == "cash" and not _find([x for x in b.accounts.values() if x.key == "cash"], c["via"]) else []
        if lost:
            open_ += 1
            row["notes"] = " ".join(x for x in (row["notes"], "[not found: " + ", ".join(lost) + "]") if x)[:500]
        rows.append(row)
    return {"rows": rows, "toast": f"{len(rows)} lines filled" + (f". In {open_} something was not found, choose it" if open_ else "")}


def _problem(b: Books, r: dict) -> str:
    on = day(r.get("date"))
    if on is None:
        return "the date is missing"
    if r.get("acc") not in b.accounts:
        return "the expense account is missing"
    if b.accounts[r["acc"]].type in ("Accounts Receivable", "Accounts Payable", "Stock", "Cash", "Bank", "Payment Clearing", "Credit Card"):
        return f"{b.accounts[r['acc']].name} is no expense account"
    if D(r.get("amt")) <= 0:
        return "the amount is missing"
    if r.get("via") not in b.accounts or b.accounts[r["via"]].type not in banking.TYPES:
        return "Paid Through is missing"
    if r.get("party") and (r["party"] not in b.parties or b.parties[r["party"]].kind != "v"):
        return "this vendor is not there"
    if r.get("gst") not in (None, "") and str(r["gst"]) not in [str(x) for x in forms.gst_rates(on)]:
        return f"GST {num(r['gst'])}% is no rate of this day"
    if on > b.today:
        return "the date is after today"
    return _locked_text(b, "expense", on)


def bulk(b: Books, a: Access, rows: list[dict]) -> dict:
    """The table as it is now: names, problems, total."""
    a.need("expenses", "c")
    used = [r for r in rows if r.get("acc") or D(r.get("amt")) or r.get("notes")]
    return {"cols": COLS, "total": fm(sum((D(r.get("amt")) for r in rows), ZERO)), "n": len(used), "today": str(b.today), "waits": a.waits, "most": MOST_ROWS, "banks": _banks(b, a),
            "rows": [{"date": date(day(r.get("date"))), "acc": _name(b, r.get("acc") or ""), "via": _name(b, r.get("via") or ""), "party": b.parties[r["party"]].name if r.get("party") in b.parties else "",
                      "gst": f"GST{num(r['gst'])}" if r.get("gst") not in (None, "") else "No tax", "bad": _problem(b, r) if r in used else ""} for r in rows]}


def _banks(b: Books, a: Access) -> list[list]:
    if not a.can("banking", "c"):
        return []
    n = Counter(BankLine.objects.filter(book=b.book, state="un").values_list("account_id", flat=True))
    return [[x.key, x.name, f"{n[x.pk]} lines not booked", ""] for x in banking.money_accounts(b) if n[x.pk]]


def save_bulk(b: Books, a: Access, rows: list[dict], ok: list[str]) -> dict:
    """All lines are looked at before the first one is saved; one bad line and nothing is saved."""
    a.need("expenses", "c")
    want = [(n, r) for n, r in enumerate(rows, 1) if r.get("acc") or D(r.get("amt"))]
    if not want:
        stop("Nothing to save")
    if len(want) > MOST_ROWS:
        stop(f"Not more than {MOST_ROWS} lines at once")
    bad = [f"Line {n}: {t}" for n, r in want if (t := _problem(b, r))]
    if bad:
        stop("\n".join(bad[:8]) + (f"\nand {len(bad) - 8} more lines" if len(bad) > 8 else ""))
    for n, r in want:
        f = forms.start(b, a, "expenses", {"party": r["party"]} if r.get("party") else {})
        f["v"].update({"Date": r["date"], "Expense Account": r["acc"], "Amount": num(r["amt"]), "Paid Through": r["via"], "Vendor": r.get("party") or "", "Tax": r.get("gst") or "", "Amount Is": "Tax Inclusive", "Notes": r.get("notes") or "",
                       "Invoice#": f["v"].get("Invoice#") or (r.get("notes") or f"Bulk entry, line {n}")[:60] if r.get("party") else ""})
        try:
            save(b, a, f, "Save", ok, "")
        except BusinessRuleError as e:
            stop(f"Line {n}: {e.message}")
    return {"toast": f"{len(want)} expenses " + ("wait for approval" if a.waits else "saved"), "clear": 1, "go": "expenses"}


def bank_rows(b: Books, a: Access, key: str) -> dict:
    """The open lines of a bank as one table, with what a rule or the history says about them."""
    a.need("banking", "c")
    x = banking.account(b, key)
    ls = list(BankLine.objects.filter(book=b.book, account=x, state="un").order_by("date", "id")[:MOST_ROWS])
    all_ = banking.rules(b)
    out = []
    for l in ls:
        v = banking.first_values(b, l, banking.rule_for(all_, l))
        acc = v.get("acc") or banking.GOES.get(v.get("cat") or "") or ""
        out.append({"key": l.key, "v": [date(l.date), l.text, fm(-l.amount) if l.amount < 0 else "", fm(l.amount) if l.amount > 0 else ""], "in": l.amount > 0, "acc": acc if acc in b.accounts and v.get("rule") else "", "accText": _name(b, acc) if v.get("rule") else "",
                    "party": v.get("party") or "", "partyText": b.parties[v["party"]].name if v.get("party") in b.parties else "", "gst": str(v.get("gst") or ""), "notes": ""})
    return {"key": x.key, "name": x.name, "cols": ["Date", "Description", "Withdrawals", "Deposits", "Account", "Party", "Tax", "Narration"], "rows": out, "banks": _banks(b, a)}


def _bank_values(b: Books, l: BankLine, r: dict) -> dict:
    """What a line with an account or a party means, in the words of Banking."""
    acc, p, out = b.accounts.get(r.get("acc") or ""), b.parties.get(r.get("party") or ""), l.amount < 0
    v = {"party": p.key if p else "", "acc": acc.key if acc else "", "gst": str(r.get("gst") or ""), "text": (r.get("notes") or l.text)[:2000], "ref": l.ref}
    if acc is None:
        if p is None:
            stop("choose an account or a party")
        if p.kind != ("v" if out else "c"):
            stop(f"money {'to a customer' if out else 'from a vendor'}: book this line in Banking, there the refund is asked")
        return {**v, "cat": "Vendor Payment" if out else "Customer Payment"}
    if acc.type in banking.TYPES:
        return {**v, "cat": "Transfer To Another Account" if out else "Transfer From Another Account", "party": ""}
    if acc.type in ("Accounts Receivable", "Accounts Payable", "Stock"):
        stop(f"choose the party and leave {acc.name} away")
    if out and acc.type in ("Expense", "Other Expense", "Cost of Goods Sold", "Fixed Asset"):
        if p and p.kind != "v":
            stop("an expense has a vendor, not a customer")
        return {**v, "cat": "Expense", "inv": l.ref or f"Bank {date(l.date)}"}
    if v["gst"]:
        stop("tax belongs to an expense account")
    special = next((c for c, k in banking.GOES.items() if k == acc.key and c in options("moneyOut" if out else "moneyIn")), None)
    return {**v, "cat": special or ("Owner Drawings" if out else "Other Income")}


def save_bank_rows(b: Books, a: Access, key: str, rows: list[dict], ok: list[str]) -> dict:
    a.need("banking", "c")
    x = banking.account(b, key)
    want = [(n, r) for n, r in enumerate(rows, 1) if r.get("acc") or r.get("party")]
    if not want:
        stop("Choose an account or a party in at least one line")
    lines = {l.key: l for l in BankLine.objects.filter(book=b.book, account=x, state="un", key__in=[r.get("key") for _, r in want])}
    for n, r in want:
        l = lines.get(r.get("key"))
        if l is None:
            stop(f"Line {n}: it is booked already. Open the page again.")
        try:
            banking.do(b, a, x, "Save", _bank_values(b, l, r), ok, [l.key])
        except BusinessRuleError as e:
            stop(f"Line {n}: {e.message}")
    return {"toast": f"{len(want)} bank lines " + ("wait for approval" if a.waits else "booked"), "clear": 1}


# ------------------------------------------------ currency adjustments

FOREIGN = {"invoice": 1, "opinv": 1, "bill": -1, "opbill": -1}


def open_foreign(b: Books, on: dt.date, code: str = "") -> list[tuple[Document, object]]:
    """What is open in a foreign currency on a day: payments after the day are added back."""
    q = Document.objects.filter(book=b.book, kind__in=FOREIGN, date__lte=on).exclude(currency="INR").exclude(status__in=HOLD).exclude(data__has_key="wo").order_by("date", "id")
    docs = list(q.filter(currency=code) if code else q)
    after = defaultdict(lambda: ZERO)
    for g in Allocation.objects.filter(target__in=docs, date__gt=on).exclude(via__status__in=HOLD).exclude(via__data__has_key="bounced"):
        after[g.target_id] += g.amount + g.tds
    return [(d, left) for d in docs if (left := balance(d) + after[d.pk]) > 0]


def fx(b: Books, a: Access) -> dict:
    a.need("fx")
    rows = [{"go": f"{PG[d.kind]}/{d.key}" if d.kind in ("invoice", "bill") else f"{PG[d.kind]}/{b.party_of[d.party_id].key}", "v": [b.party_of[d.party_id].name, d.number, d.currency, fm(left), f"{d.fx:.2f}", fm(left * d.fx)]} for d, left in open_foreign(b, b.today)]
    made = []
    for d in Document.objects.filter(book=b.book, kind="journal", data__has_key="fxadj").order_by("-date", "-id"):
        c, rate, g = d.data["fxadj"]
        made.append({"go": f"journals/{d.key}", "v": [date(d.date), c, f"{D(rate):.2f}", fm(g), d.data.get("notes") or "", d.status]})
    return {"cols": [["Party", ""], ["Document", ""], ["Currency", ""], ["Open amount", "r"], ["Rate of the document", "r"], ["In INR", "r"]], "rows": rows,
            "madeCols": [["Date", ""], ["Currency", ""], ["Exchange Rate", "r"], ["Gain or loss", "r"], ["Notes", ""], ["Status", ""]], "made": made, "can": a.can("fx", "c"), "on": a.on("fx")}


def adjust(b: Books, a: Access, v: dict | None, ok: list[str]) -> dict:
    a.need("fx", "c")
    if v is None:
        have = sorted({d.currency for d, _ in open_foreign(b, b.today)}) or [c[:3] for c in options("currency")[1:2]]
        names = {c[:3]: c for c in options("currency")}
        end = b.today.replace(day=1) - ONE
        return win("adjust", "Base Currency Adjustment", [field("c", "Currency", "list", names.get(have[0], have[0]), text=names.get(have[0], have[0]), opts=options("currency")[1:], must=True), field("d", "Date of Adjustment", "date", str(b.today if b.today == month_end(b.today) else end), must=True),
                                                       field("r", "Exchange Rate", "num", "", must=True, help="1 unit in INR, the rate of this day"), field("n", "Notes", "area", "Rate at the end of the month", must=True)], "Continue")
    code, on, rate, note = str(v.get("c") or "")[:3], day(v.get("d")), D(v.get("r")), str(v.get("n") or "").strip()
    if not code or code == "INR":
        stop("Choose the currency", "c")
    if on is None or on > b.today:
        stop("The date of the adjustment cannot be after today", "d")
    if rate <= 0:
        stop("Enter the exchange rate", "r")
    if not note:
        stop("Enter the notes", "n")
    for d in Document.objects.filter(book=b.book, kind="journal", date=on, data__fxadj__0=code).exclude(status="Void"):
        stop(f"{code} was adjusted on {date(on)} already, journal {d.number}. Void it first, then make the new one.", "d")
    docs = open_foreign(b, on, code)
    if not docs:
        stop(f"No open amount in {code} on {date(on)}", "c")
    gains = [(d, left, r2((rate - d.fx) * left) * FOREIGN[d.kind]) for d, left in docs]
    whole = sum((g for _, _, g in gains), ZERO)
    if not any(g for _, _, g in gains):
        stop(f"The rate {num(rate)} is the rate of the documents. There is nothing to adjust.", "r")
    store.must_be_open(b, "journal", on, on + ONE)
    if "fx" not in ok:
        raise Ask(ask="sure", title="Exchange Gain or Loss", text="\n".join(f"{d.number}: {code} {fm(left)}, {num(d.fx)} to {num(rate)}: {'gain' if g >= 0 else 'loss'} {fm(abs(g))}" for d, left, g in gains)
                  + f"\n\n{'Gain' if whole >= 0 else 'Loss'} {fm(abs(whole))}. It is turned back on the next day.", yes="Save", code="fx")
    who = defaultdict(lambda: ZERO)
    for d, _, g in gains:
        who[(b.party_of[d.party_id].key, "ar" if FOREIGN[d.kind] > 0 else "ap")] += g
    status, mine, made = "Pending Approval" if a.waits else "Published", a.user.get_full_name() or a.user.username, []
    for date_, sign, text in ((on, 1, note), (on + ONE, -1, "Turned back: " + note)):
        side = lambda x: {"dr": x if x > 0 else ZERO, "cr": -x if x < 0 else ZERO}  # noqa: E731
        lines = [{"acc": acc, "party": p, **side(sign * g)} for (p, acc), g in who.items() if g]
        if whole:
            lines.append({"acc": "fx", **side(-sign * whole)})
        d = {"t": "journal", "no": store.next_number(b, "journal", date_), "date": date_, "notes": text[:500], "vt": "Journal", "status": status, "by": mine, "auto": 1, "lines": lines}
        made.append(store.put(b, {**d, **({"fxadj": [code, num(rate), str(whole)]} if sign > 0 else {"fxrev": 1})}))
    for x, y in (made, made[::-1]):
        store.change(b, x, pair=y.key)
    store.log(b, "create", f"Currency adjustment {code} at {num(rate)} on {date(on)}: {fm(whole)}", "journals", made[0].key, made[0].number)
    return {"toast": f"Saved: {made[0].number}, turned back with {made[1].number}"}


# ------------------------------------------------ transaction locking

PARTS = {"Sales": "Invoices, credit notes, debit notes, customer payments, retainer invoices", "Purchases": "Bills, expenses, vendor credits, vendor payments", "Banking": "Transfers, deposits, card payments, drawings, interest",
         "Accounts": "Journals, tax payments, tax adjustments, currency adjustments, depreciation"}
ALL = "All Transactions"


def _may_lock(a: Access):
    a.need("locking")
    if a.role not in ("Partner", "Manager"):
        raise BusinessRuleError("Only Partner and Manager can lock.", code="no_right", status_code=403)


def _may_unlock(a: Access):
    a.need("locking")
    if a.role != "Partner":
        raise BusinessRuleError("Only the Partner can unlock.", code="no_right", status_code=403)


def locking(b: Books, a: Access) -> dict:
    a.need("locking")
    have, whole = {l.part: l for l in PeriodLock.objects.filter(book=b.book)}, bool(b.setting("lock_all"))
    show = lambda l: l and {"date": date(l.date), "reason": l.reason, "open": f"Open from {date(l.open_from)} to {date(l.open_to)}" if l.open_from else ""}  # noqa: E731
    parts = [{"name": x, "text": PARTS[x], "lock": show(have.get(x))} for x in options("lockPart")]
    if whole:
        same = {(l.date, l.open_from, l.open_to) for l in have.values()}
        one = next(iter(have.values()), None) if len(have) == len(parts) and len(same) == 1 else None
        text = "Sales, purchases, banking and accounts together"
        if have and one is None:
            text += ". Now: " + ", ".join(f"{x} {date(have[x].date) if x in have else 'open'}" for x in PARTS)
        parts = [{"name": ALL, "text": text, "lock": show(one)}]
    last = [{"at": f"{timezone.localtime(e.at):%d-%m-%Y %H:%M}", "who": e.who, "text": e.text, "why": e.why} for e in BookEvent.objects.filter(book=b.book, action__in=("lock", "unlock")).order_by("-id")[:20]]
    return {"parts": parts, "all": whole, "negative": bool(b.setting("lock_negative")), "can": a.role in ("Partner", "Manager"), "unlock": a.role == "Partner", "last": last}


def lock_do(b: Books, a: Access, do: str, part: str, v: dict | None, ok: list[str]) -> dict:
    names = options("lockPart")
    if do in ("switch", "negative"):
        _may_lock(a)
        k = {"switch": "lock_all", "negative": "lock_negative"}[do]
        b.book.settings = {**b.book.settings, k: not b.setting(k)}
        b.book.save()
        if do == "negative":
            store.log(b, "lock", ("Allow" if b.setting(k) else "Restrict") + " transaction locking with negative stock", "locking")
        return {"toast": "Changed"}
    if part not in (*names, ALL):
        stop("Choose what to lock")
    which = names if part == ALL else [part]
    have = {l.part: l for l in PeriodLock.objects.select_for_update().filter(book=b.book, part__in=which)}
    now = next(iter(have.values()), None)
    f = {"Lock": _lock, "Edit": _lock, "Unlock": _unlock, "Unlock Partially": _partly, "Disable Partial Unlock": _whole}.get(do)
    if f is None:
        raise BusinessRuleError(f"{do}: this is not possible here.")
    out = f(b, a, part, which, have, now, v, ok)
    if hasattr(b, "_lock_rows"):
        del b._lock_rows
    return out


def _reason(v: dict) -> str:
    why = str(v.get("r") or "").strip()
    if not why:
        stop("Enter the reason", "r")
    return why


def negative(b: Books, to: dt.date) -> list[str]:
    return [b.item_of[i].name for i, (q, _) in stock.on_hand(b, to).items() if q < 0]


def _lock(b, a, part, which, have, now, v, ok):
    _may_lock(a)
    if v is None:
        return win("Lock", f"Lock - {part}", [field("d", "Lock Date", "date", str(now.date if now else b.today.replace(day=1) - ONE), must=True), field("r", "Reason", "area", now.reason if now else "", must=True)], "Lock")
    on, why = day(v.get("d")), _reason(v)
    if on is None:
        stop("Enter the lock date", "d")
    if on > b.today:
        stop("The lock date cannot be after today", "d")
    if any(on < l.date for l in have.values()):
        from .yearend import guard
        guard(b, on + ONE)
        _may_unlock(a)  # an earlier date opens a locked time again
    less = [] if b.setting("lock_negative") else negative(b, on)
    if less:
        stop(f"Stock is negative on {date(on)}: {', '.join(less[:5])}. Locking is stopped. Correct the stock, or allow locking with negative stock.", "d")
    waits = Document.objects.filter(book=b.book, status__in=("Draft", "Pending Approval"), date__lte=on).exclude(kind__in=("quote", "salesorder", "challan", "purchaseorder", "recinvoice", "recbill", "recexpense", "retainer", "eway"))
    n = sum(store.part_of(k) in which for k in waits.values_list("kind", flat=True))
    if n and "drafts" not in ok:
        raise Ask(ask="sure", title="Entries are still open", text=f"{n} drafts or entries that wait for approval have a date up to {date(on)}. After the lock they cannot be posted with this date. Lock anyway?", yes="Lock", code="drafts")
    opens = any(on < l.date for l in have.values())
    for p in which:
        l = have.get(p) or PeriodLock(book=b.book, part=p)
        l.date, l.reason = on, why
        l.open_from = l.open_to = None
        l.save()
    store.log(b, "lock", f"{part} locked up to {date(on)}" + (", an earlier date than before" if opens else ""), "locking", part, why=why, exception=opens)
    return {"toast": "Locked"}


def _unlock(b, a, part, which, have, now, v, ok):
    _may_unlock(a)
    if not have:
        stop("It is not locked")
    if v is None:
        return win("Unlock", f"Unlock - {part}", [field("r", "Reason", "area", must=True, help="It is written down and stands in the Exception Report.")], "Unlock")
    why = _reason(v)
    from .yearend import guard
    guard(b, dt.date.min)
    was = ", ".join(f"{l.part} up to {date(l.date)}" for l in have.values())
    for l in have.values():
        l.delete()
    store.log(b, "unlock", f"{part} unlocked. It was locked: {was}", "locking", part, why=why, exception=True)
    return {"toast": "Unlocked. The partner gets a message."}


def _partly(b, a, part, which, have, now, v, ok):
    _may_unlock(a)
    if not have:
        stop("It is not locked")
    end = min(l.date for l in have.values())
    if v is None:
        return win("Unlock Partially", f"Unlock Partially - {part}", [field("f", "From", "date", str(end.replace(day=1)), must=True), field("t", "To", "date", str(end), must=True), field("r", "Reason", "area", must=True)], "Unlock")
    start, to, why = day(v.get("f")), day(v.get("t")), _reason(v)
    if start is None or to is None or start > to:
        stop("From must be before To", "f")
    if start > end:
        stop(f"This time is not locked. The lock goes up to {date(end)}.", "f")
    from .yearend import guard
    guard(b, start)
    for l in have.values():
        l.open_from, l.open_to = start, min(to, l.date)
        l.save()
    store.log(b, "unlock", f"{part} opened from {date(start)} to {date(min(to, end))}", "locking", part, why=why, exception=True)
    return {"toast": "Open for this period"}


def _whole(b, a, part, which, have, now, v, ok):
    _may_lock(a)
    if not any(l.open_from for l in have.values()):
        stop("No part of the locked time is open")
    for l in have.values():
        l.open_from = l.open_to = None
        l.save()
    store.log(b, "lock", f"{part}: the open part is closed again, locked up to {date(now.date)}", "locking", part)
    return {"toast": "Locked again"}


def unlocked_lately(b: Books) -> list[BookEvent]:
    """For the messages of the Partner."""
    return list(BookEvent.objects.filter(book=b.book, action="unlock", at__gte=timezone.now() - dt.timedelta(7)).order_by("-id")[:5])


__all__ = ["adjust", "bank_rows", "bulk", "fx", "ledgers", "lock_do", "locking", "pasted", "save_bank_rows", "save_bulk", "save_voucher", "unlocked_lately", "voucher"]
