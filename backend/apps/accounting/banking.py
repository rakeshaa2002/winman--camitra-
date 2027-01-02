"""
Banking (brief, Part E): what each account has in the books and at the bank, the lines of the statements, and how a line joins
with the books: matched with an entry that is there, or booked by making one.

A row of the books is an entry of a document on the account of the bank. Its name is "document|part", because a returned cheque
stands twice on a statement and is one document.
"""
from __future__ import annotations

import datetime as dt
import re
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import F, Max, Sum
from django.db.models.fields.json import KeyTextTransform, KeyTransform

from apps.core.exceptions import BusinessRuleError

from . import store, prefs
from .access import Access
from .actions import chosen, field, win
from .assets import month_end
from .books import Books, balance, day, live
from .forms import Ask, RCM, stop
from .ledger import balances
from .models import AcFirm, Account, BankLine, BankMatch, DayTotal, Document, EntryLine, ImportBatch, Paper, Reconciliation, Sent
from .periods import months
from .save import key_for, next_cheque, status_for  # noqa: F401  (next_cheque is used by recon.py)
from .secret import masked, seal
from .spec import options, spec
from .statement import CODES, SEPS
from .sums import D, ZERO, r0, r2
from .text import date, fm, month, num, read_date, rs

TYPES = ("Bank", "Credit Card", "Cash", "Payment Clearing")
PARTY_CATS = {"Customer Payment": "c", "Customer Advance": "c", "Retainer Payment": "c", "Vendor Payment": "v", "Vendor Advance": "v"}
MOVES = ("Transfer To Another Account", "Transfer From Another Account", "Deposit From Other Accounts", "Card Payment")
REFUNDS = {"Credit Note Refund": ("creditnote", "Credit note"), "Payment Refund": ("receipt", "Payment received"), "Vendor Credit Refund": ("vendorcredit", "Vendor credit"), "Vendor Payment Refund": ("payment", "Payment made")}
# where a category goes when the person chooses no account
GOES = {"Suspense": "suspense", "Owner Drawings": "drawings", "Owner's Contribution": "owner", "Interest Income": "intinc", "Other Income": "geninc", "Employee Reimbursement": "empre", "Expense Refund": "geninc", "Tax Refund": "tdsrec"}
TAX = {"GST": "gstpay", "TDS": "tdspay", "TCS": "tcspay", "Advance Tax": "advtax", "Self Assessment Tax": "taxprov", "Professional Tax": "ptpay", "PF": "pfpay", "ESI": "esipay"}
MODE = "Bank Transfer (NEFT / RTGS / IMPS)"
ONE = dt.timedelta(1)
NEAR = 7  # days between the entry and the line of a best match


def account(b: Books, key: str) -> Account:
    x = b.accounts.get(key)
    if x is None or x.type not in TYPES:
        raise BusinessRuleError("This bank account is not there.", code="not_found", status_code=404)
    return x


def money_accounts(b: Books) -> list[Account]:
    """In the order of the list: the bank accounts first, the primary one on top."""
    return sorted((x for x in b.accounts.values() if x.type in TYPES and x.active), key=lambda x: (TYPES.index(x.type), not x.data.get("main"), x.position, x.pk))


# ------------------------------------------------ balances

def opening(b: Books, x: Account) -> Decimal:
    """Balance of the bank before the first line of a statement. It differs from the books when cheques of last year were on the way."""
    if x.data.get("bankopen") not in (None, ""):
        return D(x.data["bankopen"])
    return DayTotal.objects.filter(book=b.book, account=x, date__lt=b.book.start).aggregate(v=Sum(F("debit") - F("credit")))["v"] or ZERO


def at_bank(b: Books, x: Account, to: dt.date | None = None) -> Decimal:
    q = BankLine.objects.filter(book=b.book, account=x)
    return opening(b, x) + ((q.filter(date__lte=to) if to else q).aggregate(v=Sum("amount"))["v"] or ZERO)


def in_books(b: Books, x: Account, to: dt.date | None = None) -> Decimal:
    return DayTotal.objects.filter(book=b.book, account=x, date__lte=to or b.today).aggregate(v=Sum(F("debit") - F("credit")))["v"] or ZERO


# ------------------------------------------------ rows of the books, and what is joined already

def rows(b: Books, x: Account, start: dt.date | None = None, to: dt.date | None = None) -> list[dict]:
    """The entries on this account, oldest first."""
    q = EntryLine.objects.filter(book=b.book, account=x, entry__live=True).exclude(entry__part="opening")
    q = q.filter(date__gte=start) if start else q
    q = q.filter(date__lte=to) if to else q
    got = q.values("entry_id", "date", "entry__document_id", "entry__part", "entry__type", "entry__number", "entry__ref", "entry__text", "entry__kind", "entry__document__key", "entry__document__party_id", chq=KeyTextTransform("no", KeyTransform("cheque", "entry__document__data"))).annotate(v=Sum(F("debit") - F("credit"))).order_by("date", "entry_id")
    return [{"id": f"{r['entry__document__key']}|{r['entry__part']}", "doc": r["entry__document_id"], "part": r["entry__part"], "date": r["date"], "type": r["entry__type"], "no": r["entry__number"], "ref": r["entry__ref"],
             "text": r["entry__text"], "kind": r["entry__kind"], "key": r["entry__document__key"], "party": r["entry__document__party_id"], "chq": (r["chq"] or "").strip(), "amt": r["v"]} for r in got if r["v"]]


def joined(b: Books, x: Account) -> dict[tuple, BankLine]:
    """(document, part) -> the line of the bank it stands on."""
    return {(m.document_id, m.part): m.line for m in BankMatch.objects.filter(line__book=b.book, line__account=x).exclude(line__state="un").select_related("line")}


def ticked(b: Books, x: Account) -> set[str]:
    """Rows that a reconciliation has cleared by a tick."""
    return {k for r in Reconciliation.objects.filter(book=b.book, account=x, status="Reconciled") for k in r.data.get("ticks") or []}


def best(lines: list[BankLine], free: list[dict]) -> dict[int, dict]:
    """The best match of each open line: same amount, at most seven days apart, or the same cheque however late it is presented.
    One entry is the best match of one line only."""
    at, days, late = defaultdict(list), {}, defaultdict(list)
    for r in sorted(free, key=lambda r: r["date"]):
        n = len(at[r["amt"]])
        at[r["amt"]].append(r)
        if r["chq"]:
            for no in {(r["ref"] or "").strip().lower(), r["chq"].lower()}:
                late[r["amt"], no].append(n)
    for amt, rs_ in at.items():
        days[amt] = [r["date"] for r in rs_]
    out, used, near = {}, set(), dt.timedelta(NEAR)
    for l in lines:
        mine, ref = at.get(l.amount), l.ref.strip().lower()
        if not mine:
            continue
        ns = set(range(bisect_left(days[l.amount], l.date - near), bisect_right(days[l.amount], l.date + near)))
        if ref:
            ns |= {n for n in late.get((l.amount, ref), ()) if mine[n]["date"] <= l.date}
        c = [r for r in map(mine.__getitem__, sorted(ns)) if r["id"] not in used]
        if c:
            r = min(c, key=lambda r: (not (ref and ref in ((r["ref"] or "").strip().lower(), r["chq"].lower())), abs((r["date"] - l.date).days), r["date"]))
            used.add(r["id"])
            out[l.pk] = r
    return out


class Desk:
    """One bank account on the table: its open lines, the entries that are free, the rules."""

    def __init__(self, b: Books, x: Account, state: str = "un"):
        self.b, self.x = b, x
        self.lines = list(BankLine.objects.filter(book=b.book, account=x, state=state).order_by("date", "id"))
        self.has = joined(b, x)
        done = ticked(b, x)
        self.all = rows(b, x)
        self.free = [r for r in self.all if (r["doc"], r["part"]) not in self.has and r["id"] not in done]
        self.best = best(self.lines, self.free) if state == "un" else {}
        self.rules = rules(b)

    def line(self, key: str) -> BankLine:
        l = next((l for l in self.lines if l.key == key), None) or BankLine.objects.filter(book=self.b.book, account=self.x, key=key).first()
        if l is None:
            raise BusinessRuleError("This line of the bank is not there any more.", code="not_found", status_code=404)
        return l


# ------------------------------------------------ rules (E7)

def rules(b: Books) -> list[dict]:
    """The rules of this client first, then those of the firm. The first one that fits is used."""
    own = [{**r, "at": f"c{n}", "all": bool(r.get("firm"))} for n, r in enumerate(b.setting("bankrules") or [])]
    f = None if b.book.demo else AcFirm.objects.filter(firm=b.book.firm).first()
    return own + [{**r, "at": f"f{n}", "all": True} for n, r in enumerate((f.data if f else {}).get("bankrules") or [])]


def fits(r: dict, l: BankLine) -> bool:
    if (r["apply"] == "Deposits") != (l.amount > 0):
        return False

    def one(c):
        name, how, want = c[0], c[1], str(c[2] if len(c) > 2 else "")
        if name == "Amount":
            x, y = abs(l.amount), D(re.sub(r"[^\d.]", "", want) or 0)
            return {"=": x == y, ">": x > y, ">=": x >= y, "<": x < y, "<=": x <= y}.get(how.split(" ")[0], False)
        x = (l.ref if name == "Reference Number" else l.data.get("payee") or l.text if name == "Payee" else l.text).strip().lower()
        y = want.strip().lower()
        return {"contains": bool(y) and y in x, "starts with": bool(y) and x.startswith(y), "is": x == y, "is empty": not x}.get(how, False)
    return (any if r.get("match") else all)(one(c) for c in r["crit"]) if r.get("crit") else False


def rule_for(all_: list[dict], l: BankLine) -> dict | None:
    return next((r for r in all_ if fits(r, l)), None)


def rule_values(r: dict, l: BankLine) -> dict:
    return {"cat": r["as"], "acc": r.get("acc") or "", "party": r.get("party") or "", "gst": "" if r.get("gst") in (None, "") else num(r["gst"]), "tds": r.get("tds") or "", "mode": r.get("mode") or "",
            "text": r.get("text") or l.text, "ref": r.get("ref") or l.ref, "what": r.get("what") or ""}


def rules_page(b: Books, a: Access) -> dict:
    a.need("banking")
    said = lambda r: (" or " if r.get("match") else " and ").join(" ".join(str(c) for c in x if c != "") for x in r["crit"])  # noqa: E731
    acc = lambda r: b.accounts[r["acc"]].name if r.get("acc") in b.accounts else ""  # noqa: E731
    return {"rows": [{"at": r["at"], "v": [r["name"], r["apply"], said(r), r["as"], " | ".join(y for y in (acc(r), b.parties[r["party"]].name if r.get("party") in b.parties else "") if y), f"GST{num(r['gst'])}" if D(r.get("gst")) else "",
                                              "Categorised Transactions" if r.get("auto") else "Recognized Transactions", "All clients" if r["all"] else "This client"], "rule": {k: v for k, v in r.items() if k != "at"}} for r in rules(b)],
            "lists": {k: options(k) for k in ("ruleApply", "ruleMatch", "ruleField", "ruleText", "ruleAmount", "ruleAdd", "moneyIn", "moneyOut", "taxPay", "mode") if k in spec("lists")},
            "auto": a.role == "Partner", "firm": a.role in ("Partner", "Manager"), "can": a.can("banking", "c"), "demo": bool(b.book.demo)}


def _keep_rules(b: Books, which: str, now: list[dict]):
    if which == "c":
        b.book.settings = {**b.book.settings, "bankrules": now}
        b.book.save()
    else:
        f, _ = AcFirm.objects.get_or_create(firm=b.book.firm)
        f.data = {**f.data, "bankrules": now}
        f.save()


def _list_of(b: Books, which: str) -> list[dict]:
    if which == "c":
        return list(b.setting("bankrules") or [])
    f = AcFirm.objects.filter(firm=b.book.firm).first()
    return list((f.data if f else {}).get("bankrules") or [])


def save_rule(b: Books, a: Access, v: dict) -> dict:
    a.need("banking", "e" if v.get("at") else "c")
    name = str(v.get("name") or "").strip()
    if not name:
        stop("Enter the name of the rule", "name")
    crit = []
    for c in v.get("crit") or []:
        f, how, want = (str(x or "").strip() for x in (list(c) + ["", "", ""])[:3])
        if not f:
            continue
        good = options("ruleAmount") if f == "Amount" else options("ruleText")
        if f not in options("ruleField") or how not in good:
            stop("Choose a condition for " + f, "crit")
        if not want and how != "is empty":
            stop(f"Enter the value for: {f} {how}", "crit")
        if f == "Amount" and D(re.sub(r"[^\d.]", "", want) or 0) <= 0:
            stop("Enter an amount in the line with Amount", "crit")
        crit.append([f, how, want])
    if not crit:
        stop("Enter at least one line", "crit")
    side = v.get("apply") if v.get("apply") in options("ruleApply") else ""
    cat = str(v.get("as") or "")
    if not side or cat not in options("moneyIn" if side == "Deposits" else "moneyOut"):
        stop("Record As must fit to " + (side or "Apply To"), "as")
    if cat in REFUNDS:
        stop("A refund belongs to one document. It cannot be booked by a rule.", "as")
    acc = str(v.get("acc") or "")
    if (cat in MOVES or cat == "Expense") and acc not in b.accounts:
        stop("Choose the account", "acc")
    if cat in PARTY_CATS and v.get("party") not in b.parties:
        stop("Choose the party", "party")
    auto = bool(v.get("auto"))
    if auto and a.role != "Partner":
        stop("Only the Partner may let a rule book at once", "auto", "no_right")
    firm = bool(v.get("firm"))
    if firm and a.role not in ("Partner", "Manager"):
        stop("A rule for all clients is made by a Partner or a Manager", "firm", "no_right")
    if firm and not b.book.demo:
        if v.get("party"):
            stop("A rule for all clients cannot name a party of this client", "party")
        if acc and not b.accounts[acc].system and acc not in {x[0] for x in spec("accounts")}:
            stop("A rule for all clients needs an account that every client has", "acc")
    new = {"name": name[:80], "apply": side, "match": 1 if "any" in str(v.get("match")) or v.get("match") in (1, "1", True) else 0, "crit": crit, "as": cat, "acc": acc, "party": v.get("party") or "", "gst": None if v.get("gst") in (None, "") else num(v["gst"]),
           "tds": v.get("tds") or "", "mode": v.get("mode") or "", "ref": str(v.get("ref") or "")[:120], "text": str(v.get("text") or "")[:500], "what": v.get("what") or "", "auto": 1 if auto else 0, "firm": 1 if firm else 0}
    which, at = "f" if firm and not b.book.demo else "c", str(v.get("at") or "")
    now = _list_of(b, which)
    if any(r["name"].lower() == new["name"].lower() and f"{which}{n}" != at for n, r in enumerate(now)):
        stop("A rule has this name already", "name")
    if at[:1] == which and at[1:].isdigit() and int(at[1:]) < len(now):
        now[int(at[1:])] = new
    else:
        now.append(new)
        if at:  # moved from one list to the other
            _keep_rules(b, at[0], [r for n, r in enumerate(_list_of(b, at[0])) if n != int(at[1:])])
    _keep_rules(b, which, now)
    store.log(b, "settings", f"Bank rule {name}", "banking")
    return {"toast": "Rule saved"}


def rule_do(b: Books, a: Access, at: str, do: str, ok) -> dict:
    a.need("banking", "e")
    which, n = at[:1], int(at[1:] or 0) if at[1:].isdigit() else -1
    now = _list_of(b, which)
    if which not in "cf" or not 0 <= n < len(now):
        stop("This rule is not there any more")
    if which == "f" and a.role not in ("Partner", "Manager"):
        stop("A rule for all clients is changed by a Partner or a Manager", code="no_right")
    if do == "Delete":
        if now[n].get("auto"):
            stop("This rule books at once. First change it to Recognized Transactions, then delete it.")
        if "delete" not in ok:
            raise Ask(ask="sure", title=f"Delete the rule {now[n]['name']}", text="Entries made by it stay as they are.", yes="Delete", code="delete")
        gone = now.pop(n)
        _keep_rules(b, which, now)
        store.log(b, "settings", f"Bank rule {gone['name']} was deleted", "banking")
        return {"toast": "Rule deleted"}
    to = n + (-1 if do == "Up" else 1)
    if 0 <= to < len(now):
        now[n], now[to] = now[to], now[n]
        _keep_rules(b, which, now)
    return {"toast": "The order is changed"}


# ------------------------------------------------ the overview (E1, E2)

def overview(b: Books, a: Access) -> dict:
    a.need("banking")
    have, out = balances(b, b.today), []
    lines = {r["account_id"]: r for r in BankLine.objects.filter(book=b.book).values("account_id").annotate(v=Sum("amount"), last=Max("date"))}
    open_ = Counter(BankLine.objects.filter(book=b.book, state="un").values_list("account_id", flat=True))
    recs = {r.account_id: r.end for r in Reconciliation.objects.filter(book=b.book, status="Reconciled").order_by("end")}
    for x in money_accounts(b):
        bank, l = x.type in ("Bank", "Credit Card"), lines.get(x.pk)
        out.append({"key": x.key, "name": x.name, "small": " | ".join(y for y in (x.type, masked(x.data.get("no") or "") or x.data.get("no") or "") if y), "main": bool(x.data.get("main")), "n": open_[x.pk] or "",
                    "v": [rs(opening(b, x) + (l["v"] if l else ZERO)) if bank else "", rs(have.get(x.key, ZERO)), date(l["last"]) if l else "", date(recs.get(x.pk))]})
    return {"rows": out, "open": sum(open_.values()), "first": next((r["key"] for r in out if r["n"]), out[0]["key"] if out else ""), "cols": spec("bank")["overview"], "can": a.can("banking", "c")}


def account_window(b: Books, a: Access, x: Account | None, v: dict | None) -> dict:
    """Add Bank or Credit Card, and Edit."""
    a.need("banking", "e" if x else "c")
    d = x.data if x else {}
    if v is None:
        kind = x.type if x else "Bank"
        return win("Edit" if x else "Add Bank or Credit Card", f"Edit {x.name}" if x else "Add Bank or Credit Card", [
            field("type", "Select Account Type", "show" if x else "seg", kind, opts=["Bank", "Credit Card"], text=kind, must=not x), field("name", "Account Name", "text", x.name if x else "", must=True), field("code", "Account Code", "text", x.code if x else ""),
            field("cur", "Currency", "list", d.get("cur") or options("currency")[0], a="currency", text=d.get("cur") or options("currency")[0], must=True),
            field("no", "Account Number", "text", "", help=(f"Now {masked(d['no'])}. Leave it empty to keep it. " if d.get("no") else "") + "Kept encrypted. Shown as the last four digits only."), field("bank", "Bank Name", "text", d.get("bank") or ""), field("ifsc", "IFSC", "text", d.get("ifsc") or ""),
            field("desc", "Description", "area", d.get("desc") or ""), field("limit", "Overdraft or cash credit limit", "num", d.get("limit") or ""), field("cheque", "Next cheque number", "text", d.get("cheque_from") or ""), field("main", "Make this primary", "tick", bool(d.get("main")))], "Save", wide=560)
    name = str(v.get("name") or "").strip()
    if not name:
        stop("Enter the name", "name")
    if any(y.name.lower() == name.lower() and y is not x for y in b.accounts.values()):
        stop("An account has this name already", "name")
    no, ifsc = re.sub(r"\s", "", str(v.get("no") or "")), str(v.get("ifsc") or "").strip().upper()
    if no and not re.fullmatch(r"[0-9A-Za-z\-]{4,34}", no):
        stop("The account number has digits only", "no")
    if ifsc and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc):
        stop("An IFSC has 11 signs: four letters, a zero, six letters or digits", "ifsc")
    data = {**d, "cur": v.get("cur") or "", "bank": str(v.get("bank") or "")[:100], "ifsc": ifsc, "desc": str(v.get("desc") or "")[:500], "limit": num(v["limit"]) if D(v.get("limit")) else "", "cheque_from": str(v.get("cheque") or "").strip()[:12], "main": bool(v.get("main"))}
    if no:
        data["no"] = seal(no)
    if x is None:
        kind = v.get("type") if v.get("type") in ("Bank", "Credit Card") else "Bank"
        from .save import line_for
        x = Account(book=b.book, key=key_for(Account, b, "bank"), type=kind, line=line_for(b, kind), position=max((y.position for y in b.accounts.values() if y.type in TYPES), default=0) + 1)
    x.name, x.code, x.data = name[:200], str(v.get("code") or "")[:50], {k: y for k, y in data.items() if y not in ("", False)}
    x.save()
    if data["main"]:
        for y in b.accounts.values():
            if y.pk != x.pk and y.data.get("main"):
                y.data = {k: z for k, z in y.data.items() if k != "main"}
                y.save()
    store.log(b, "settings", f"Bank account {name}", "coa", x.key)
    return {"toast": f"{name} is saved", "go": f"banking/{x.key}"}


# ------------------------------------------------ one account (E3)

def head(b: Books, a: Access, x: Account) -> dict:
    last = Reconciliation.objects.filter(book=b.book, account=x, status="Reconciled").order_by("-end").first()
    bank = x.type in ("Bank", "Credit Card")
    gear = [g for g in spec("bank")["gear"] if bank or g in ("Edit", "Mark as Inactive", "Delete")]
    if x.type == "Bank":
        gear.insert(gear.index("Undo Last Import"), CHEQUE)
    return {"key": x.key, "name": x.name, "type": x.type, "bank": fm(at_bank(b, x)) if bank else "", "books": fm(in_books(b, x)), "n": BankLine.objects.filter(book=b.book, account=x, state="un").count(), "tabs": spec("bank")["tabs"] if bank else ["Overview", "All Transactions"],
            "gear": gear, "out": options("moneyOut"), "in": options("moneyIn"), "to": date(last.end) if last else "", "can": {k: a.can("banking", k) for k in "ced"}, "others": [[y.key, y.name] for y in money_accounts(b)], "payout": x.type == "Payment Clearing", "codes": CODES, "seps": SEPS, "demo": bool(b.book.demo)}


def page(b: Books, a: Access, x: Account, q: dict) -> dict:
    a.need("banking")
    h = head(b, a, x)
    part = q.get("part") if q.get("part") in h["tabs"] else "Uncategorized Transactions" if h["n"] or x.type == "Bank" else h["tabs"][0]
    if part not in h["tabs"]:
        part = h["tabs"][0]
    return {**h, "part": part, **({"Overview": _overview, "All Transactions": _all}.get(part, _open)(b, a, x, q))}


def _overview(b, a, x, q):
    run, line = DayTotal.objects.filter(book=b.book, account=x, date__lt=b.book.start).aggregate(v=Sum(F("debit") - F("credit")))["v"] or ZERO, []
    by = defaultdict(lambda: ZERO)
    for d, v in DayTotal.objects.filter(book=b.book, account=x, date__gte=b.book.start).values_list("date", F("debit") - F("credit")):
        by[d.replace(day=1)] += v
    for m in months(b.book.start, b.today):
        run += by.get(m, ZERO)
        line.append([month(m), str(run)])
    lines, last = BankLine.objects.filter(book=b.book, account=x), Reconciliation.objects.filter(book=b.book, account=x, status="Reconciled").order_by("-end").first()
    facts = [["Account Number", masked(x.data.get("no") or "")], ["Bank Name", x.data.get("bank") or ""], ["IFSC", x.data.get("ifsc") or ""], ["Currency", (x.data.get("cur") or "INR")[:3]], ["Overdraft or cash credit limit", fm(x.data["limit"]) if x.data.get("limit") else ""],
             ["Lines of the bank", str(lines.count())], ["Not booked", str(lines.filter(state="un").count())], ["Reconciled up to", date(last.end) if last else "-"], ["Closing balance then", rs(last.closing) if last else "-"]]
    return {"line": line, "facts": [f for f in facts if f[1]]}


def _open(b, a, x, q):
    state = "Excluded" if q.get("excluded") else "un"
    k = Desk(b, x, state)
    out = []
    for l in k.lines:
        r = None if l.pk in k.best or state != "un" else rule_for(k.rules, l)
        out.append({"key": l.key, "day": f"{l.date:%d-}{date(l.date)[3:6]}", "year": str(l.date.year), "text": l.text, "ref": l.ref, "amt": fm(abs(l.amount)), "in": l.amount > 0, "best": l.pk in k.best, "rule": r["name"] if r else "", "asked": bool(l.data.get("asked"))})
    return {"lines": out, "nbest": len(k.best), "nrule": sum(1 for o in out if o["rule"]), "excluded": state == "Excluded", "nex": BankLine.objects.filter(book=b.book, account=x, state="Excluded").count(), "imported": ImportBatch.objects.filter(book=b.book, account=x, state="done").exists()}


PER = 200


def _all(b, a, x, q):
    """All Transactions: every entry of the books on this account with its running balance."""
    has, done = joined(b, x), ticked(b, x)
    run = DayTotal.objects.filter(book=b.book, account=x, date__lt=b.book.start).aggregate(v=Sum(F("debit") - F("credit")))["v"] or ZERO
    out = []
    from .lists import PG
    for r in rows(b, x):
        run += r["amt"]
        l = has.get((r["doc"], r["part"]))
        s = "Reconciled" if r["id"] in done or l and l.state == "Reconciled" else l.state if l else "Manually Added"
        out.append((s, {"id": r["id"], "go": f"{PG[r['kind']]}/{r['key']}" if r["kind"] in PG else f"voucher/{r['key']}", "v": [date(r["date"]), r["ref"] or r["no"], r["type"], s, fm(r["amt"]) if r["amt"] > 0 else "", fm(-r["amt"]) if r["amt"] < 0 else "", fm(run)], "small": r["text"][:80], "line": l.key if l else ""}))
    for l in BankLine.objects.filter(book=b.book, account=x, state="Excluded").order_by("date", "id"):
        out.append(("Excluded", {"id": "", "go": "", "v": [date(l.date), l.ref, "Bank line", "Excluded", fm(l.amount) if l.amount > 0 else "", fm(-l.amount) if l.amount < 0 else "", ""], "small": l.text[:80], "line": l.key}))
    count = Counter(s for s, _ in out)
    want, find = q.get("state") or "All", (q.get("q") or "").strip().lower()
    got = [o for s, o in out if (s == want or want == "All" and s != "Excluded") and (not find or find in " ".join([*o["v"], o["small"]]).lower())][::-1]
    pg = max(int(q.get("pg") or 1), 1) if str(q.get("pg") or "1").isdigit() else 1
    return {"cols": spec("bank")["cols"], "states": [[s, count[s] if s != "All" else len(out) - count["Excluded"]] for s in ["All", *spec("bank")["states"]]], "state": want, "rows": got[(pg - 1) * PER:pg * PER], "total": len(got), "pg": pg, "pages": max(-(-len(got) // PER), 1)}


# ------------------------------------------------ one line: what fits to it (E5)

def _card(r: dict) -> dict:
    return {"id": r["id"], "head": " ".join(y for y in (r["type"], r["no"]) if y), "date": date(r["date"]), "amt": fm(abs(r["amt"])), "minus": r["amt"] < 0, "small": " | ".join(y for y in (r["text"][:90], f"Ref {r['ref']}" if r["ref"] else "") if y), "n": str(r["amt"])}


def panel(b: Books, a: Access, x: Account, key: str, q: dict) -> dict:
    k = Desk(b, x)
    l = k.line(key)
    first = k.best.get(l.pk)
    other = {r["id"] for n, r in k.best.items() if n != l.pk}
    same = [r for r in k.free if r["id"] != (first or {}).get("id")]
    more = str(q.get("more") or "") in ("1", "true")
    if not more:
        same = [r for r in same if (r["amt"] > 0) == (l.amount > 0)]
    lo, hi, start, to = D(q.get("lo")) if q.get("lo") else None, D(q.get("hi")) if q.get("hi") else None, read_date(q.get("from"), b.today), read_date(q.get("to"), b.today)
    who = b.parties.get(q.get("party") or "")
    ids = {p.pk for p in b.parties.values() if who and (p.pk == who.pk or (who.pan or who.gstin[2:12]) and (who.pan or who.gstin[2:12]) == (p.pan or p.gstin[2:12]) or p.name.lower() == who.name.lower())}

    def ok(r):
        n = abs(r["amt"])
        return (lo is None or n >= lo) and (hi is None or n <= hi) and (not start or r["date"] >= start) and (not to or r["date"] <= to) and (not who or r["party"] in ids) and (not q.get("type") or r["type"] == q["type"]) and (not q.get("ref") or q["ref"].lower() in (r["ref"] or "").lower())
    filtered = any((lo is not None, hi is not None, start, to, who, q.get("type"), q.get("ref")))
    near = sorted((r for r in same if ok(r)), key=lambda r: ((r["amt"] > 0) != (l.amount > 0), r["id"] in other, abs(abs(r["amt"]) - abs(l.amount)), abs((r["date"] - l.date).days)))
    papers = []
    if who or more:  # open invoices and bills: matching one makes its payment
        want = ("invoice", "opinv", "bill", "opbill") if more else ("invoice", "opinv") if l.amount > 0 else ("bill", "opbill")
        docs = Document.objects.filter(book=b.book, kind__in=want, currency="INR", date__lte=l.date + dt.timedelta(NEAR))
        for d in (docs.filter(party_id__in=ids) if who else docs).order_by("date")[:2000]:
            left = balance(d)
            if live(d) and left > 0:
                sale = d.kind in ("invoice", "opinv")
                r = {"id": f"{d.key}|open", "doc": d.pk, "part": "open", "date": d.date, "type": "Open invoice" if sale else "Open bill", "no": d.number, "ref": "", "text": b.party_of[d.party_id].name, "kind": d.kind, "key": d.key, "party": d.party_id, "amt": left if sale else -left}
                if ok(r):
                    papers.append(r)
        papers.sort(key=lambda r: ((r["amt"] > 0) != (l.amount > 0), abs(abs(r["amt"]) - abs(l.amount)), r["date"]))
    return {"key": l.key, "amount": str(l.amount), "said": fm(abs(l.amount)), "in": l.amount > 0, "text": l.text, "ref": l.ref, "date": date(l.date), "iso": str(l.date), "best": [_card(first)] if first and not filtered else [], "possible": [_card(r) for r in near[:40]], "open": [_card(r) for r in papers[:40]],
            "types": sorted({r["type"] for r in k.free}), "filtered": filtered, "state": l.state, "asked": l.data.get("asked") or "", "answer": l.data.get("answer") or "", "form": draw(b, a, l, {}, rule_for(k.rules, l))}


# ------------------------------------------------ the form of one line (E6)

def _found(b: Books, l: BankLine):
    """A party whose name stands in the text of the bank, and for it the category."""
    text = re.sub(r"[^a-z0-9]+", " ", l.text.lower())
    short = lambda t: re.sub(r"\b(private|limited|pvt|ltd|llp|and|co)\b|[^a-z0-9]+", " ", t.lower()).split()  # noqa: E731
    got = []
    words = set(text.split())
    for p in b.parties.values():
        if p.active and p.kind == ("c" if l.amount > 0 else "v"):
            w = short(p.name)
            if w and len("".join(w)) >= 4 and all(y in words for y in w):
                got.append((len("".join(w)), p))
    return max(got, key=lambda g: g[0])[1] if got else None


def first_values(b: Books, l: BankLine, rule: dict | None) -> dict:
    if rule:
        return {**rule_values(rule, l), "rule": rule["name"]}
    v = {"cat": "Customer Payment" if l.amount > 0 else "Expense", "text": l.text, "ref": l.ref}
    p = _found(b, l)
    if p:
        v.update(party=p.key, cat="Customer Payment" if l.amount > 0 else "Vendor Payment")
    elif l.amount > 0:
        v["cat"] = "Other Income" if re.search(r"\bint(erest)?\b", l.text, re.I) else "Customer Payment"
    return v


def open_of(b: Books, party, kinds) -> list[Document]:
    return [d for d in Document.objects.filter(book=b.book, party=party, kind__in=kinds).order_by("due", "date", "id") if live(d) and balance(d) > 0]


def draw(b: Books, a: Access, l: BankLine, v: dict, rule: dict | None = None) -> dict:
    """The fields that a category needs, filled. The browser sends the values back after each change of a field marked `re`."""
    v = {**(v or first_values(b, l, rule))}
    cat, inn, n = v.get("cat") or "", l.amount > 0, abs(l.amount)
    cats = options("moneyIn" if inn else "moneyOut")
    if cat not in cats:
        cat = v["cat"] = cats[0]
    f = [field("cat", "Category", "list", cat, text=cat, opts=cats, must=True, re=1)]
    acc = lambda key, label, of, must=True, **x: f.append(field(key, label, "account", a=of, must=must, **chosen(b, "account", v.get(key) or ""), **x))  # noqa: E731
    who = b.parties.get(v.get("party") or "")
    if who and cat in PARTY_CATS and who.kind != PARTY_CATS[cat] or who and cat == "Expense" and who.kind != "v":
        who, v["party"] = None, ""
    split, table = v.get("split") or [], None
    if cat == "Expense":
        if who and not v.get("acc"):
            v["acc"] = who.data.get("acc") or ""
        if not split:
            acc("acc", "Expense Account", "expense")
        f += [field("kind", "Goods or Services", "seg", v.get("kind") or "Services", opts=["Goods", "Services"]), field("hsn", "HSN / SAC", "text", v.get("hsn") or ""), field("party", "Vendor", "party", a="vendor", re=1, **chosen(b, "party", v.get("party") or "")),
              field("gstt", "GST Treatment", "show", text=who.treatment if who else "-")]
        from .forms import said
        v["dest"] = v.get("dest") or b.book.org.get("state") or ""
        f += [field("dest", "Destination Of Supply", "list", v["dest"], a="state", text=said(b, {}, "list", "state", v["dest"])), field("rcm", RCM, "tick", bool(v.get("rcm")), re=1)]
        if not split:
            f.append(field("gst", "Tax", "tax", v.get("gst") or "", text=f"GST{num(v['gst'])}" if v.get("gst") not in (None, "") else "No tax", re=1, help=_tax_said(v, n)))
        f += [field("itc", "Eligibility for ITC", "list", v.get("itc") or options("itc")[0], text=v.get("itc") or options("itc")[0], a="itc"), field("tds", "TDS", "list", v.get("tds") or "", a="tds", text=said(b, {}, "list", "tds", v.get("tds") or "") or "No TDS", help="The bank paid the amount after TDS" if v.get("tds") else ""),
              field("inv", "Invoice#", "text", v.get("inv") or "", must=bool(who)), field("cust", "Customer, Billable", "party", a="customer", **chosen(b, "party", v.get("cust") or ""))]
    elif cat in PARTY_CATS:
        f.append(field("party", "Received From" if inn else "Vendor", "party", a="customer" if PARTY_CATS[cat] == "c" else "vendor", must=True, re=1, **chosen(b, "party", v.get("party") or "")))
        if cat == "Retainer Payment" and who:
            have = [d for d in Document.objects.filter(book=b.book, party=who, kind="retainer") if live(d) and not d.used]
            f.append(field("from", "Retainer Invoice", "list", v.get("from") or "", text=next((d.number for d in have if d.key == v.get("from")), ""), opts2=[[d.key, d.number, f"{date(d.date)}, {fm(d.total)}", ""] for d in have], must=True))
        if who and cat in ("Customer Payment", "Vendor Payment"):
            docs = open_of(b, who, ("invoice", "opinv") if inn else ("bill", "opbill"))
            al, left = v.get("al"), n
            if al is None or v.get("al_of") != who.key:
                al = {}
                for d in docs:
                    take = min(left, balance(d))
                    if take > 0:
                        al[d.key] = num(take)
                        left -= take
                v["al"], v["al_of"] = al, who.key
            used = sum((D(y) for y in al.values()), ZERO)
            table = {"cols": ["Invoice" if inn else "Bill", "Date", "Due", "Payment"], "rows": [{"key": d.key, "v": [d.number, date(d.date), fm(balance(d))], "amt": al.get(d.key, "")} for d in docs], "left": fm(n - used), "over": used > n,
                     "text": "No open document. The amount becomes an advance." if not docs else f"Applied {fm(used)}, advance {fm(n - used)}" if used <= n else f"{fm(used - n)} more than the bank amount"}
        if inn and cat != "Customer Payment":
            pass
        f.append(field("mode", "Received Via" if inn else "Paid Via", "list", v.get("mode") or _mode(l), a="mode", text=v.get("mode") or _mode(l)))
    elif cat in MOVES:
        acc("acc", "From Account" if inn else "To Account", "bank")
    elif cat in REFUNDS:
        kind, label = REFUNDS[cat]
        docs = [d for d in Document.objects.filter(book=b.book, kind=kind).order_by("-date") if live(d) and balance(d) > 0]
        f.append(field("from", label, "list", v.get("from") or "", text=next((d.number for d in docs if d.key == v.get("from")), ""), must=True, opts2=[[d.key, d.number, f"{b.party_of[d.party_id].name}, left {fm(balance(d))}", ""] for d in docs]))
    elif cat.startswith("Tax Payment"):
        what = v.get("what") or "GST"
        f.append(field("what", "Tax", "list", what, a="taxPay", text=what, opts=options("taxPay"), must=True))
    elif cat == "Employee Reimbursement" or cat == "Suspense":
        pass
    elif not split:
        v["acc"] = v.get("acc") or GOES.get(cat, "")
        acc("acc", "Account" if inn else "Account", "all")
        f.append(field("party", "Received From" if inn else "Paid to", "party", a="any", **chosen(b, "party", v.get("party") or "")))
    f += [field("ref", "Reference#", "text", v.get("ref", l.ref)), field("text", "Description", "area", v.get("text", l.text))]
    if a.module("Cost Centres"):
        f.append(field("cc", "Cost Centre", "tags", v.get("cc") or "", text=v.get("cc") or "None"))
    can = cat == "Expense" or cat not in (*PARTY_CATS, *MOVES, *REFUNDS, "Suspense") and not cat.startswith("Tax Payment")
    done = sum((D(s.get("amt")) for s in split), ZERO)
    return {"v": {k: y for k, y in v.items() if k not in ("rule",)}, "fields": f, "table": table, "rule": v.get("rule") or "", "split": {"on": can, "text": "Itemize" if cat == "Expense" else "Split Amount", "tax": cat == "Expense", "left": fm(n - done), "ok": done == n} if can else None,
            "suspense": cat == "Suspense", "amount": rs(n), "date": date(l.date)}


def _mode(l: BankLine) -> str:
    t = l.text.upper()
    want = "UPI" if "UPI" in t else "Cheque" if re.search(r"\b(CHQ|CHEQUE|CLG)\b", t) else "Cash" if re.search(r"\bCASH\b", t) else "Bank Transfer"
    return next((m for m in options("mode") if m.startswith(want)), MODE)


def _tax_said(v, n) -> str:
    g = D(v.get("gst")) if v.get("gst") not in (None, "") else ZERO
    if not g:
        return ""
    if v.get("rcm"):
        return f"Reverse charge: the tax {fm(n * g / 100)} is not in the bank amount"
    net = r2(n * 100 / (100 + g))
    return f"Inside the amount: {fm(net)} + tax {fm(n - net)}"


# ------------------------------------------------ a line becomes an entry

def _book(b: Books, a: Access, x: Account, l: BankLine, v: dict, state="Categorized") -> list[Document]:
    """Makes the documents for one line. `l` may also be a line that is not saved (Add Transaction)."""
    cat, inn, n = v.get("cat") or "", l.amount > 0, abs(l.amount)
    if cat not in options("moneyIn" if inn else "moneyOut"):
        stop("Choose the category", "cat")
    store.must_be_open(b, "transfer", l.date)
    text, ref = str(v.get("text") or l.text)[:2000], str(v.get("ref") if v.get("ref") is not None else l.ref)[:120]
    who, acc = b.parties.get(v.get("party") or ""), b.accounts.get(v.get("acc") or "")
    base = {"date": l.date, "notes": text, "ref": ref, "cc": v.get("cc") or "", "by": a.user.get_full_name() or a.user.username}
    split = [s for s in v.get("split") or [] if D(s.get("amt")) or s.get("acc")]
    if split:
        if any(D(s.get("amt")) <= 0 or s.get("acc") not in b.accounts for s in split):
            stop("Each line of the split needs an account and an amount", "split")
        if sum((D(s["amt"]) for s in split), ZERO) != n:
            stop(f"The lines must make {fm(n)}", "split")

    def put(d: dict, page: str) -> Document:
        store.must_be_open(b, d["t"], l.date)
        d = {**base, **d}
        d["no"] = store.next_number(b, d["t"], l.date)
        d["status"] = "Pending Approval" if a.waits else "Paid" if page == "banking" else status_for(b, a, page, d, False)
        return store.put(b, d)

    if cat == "Expense":
        if acc is None and not split:
            stop("Choose the expense account", "acc")
        for k in [s["acc"] for s in split] or [acc.key]:
            if b.accounts[k].type in ("Accounts Receivable", "Accounts Payable", "Stock"):
                stop(f"{b.accounts[k].name} cannot be used here. Use a payment or a bill.", "acc")
        if who and who.kind != "v":
            stop("Choose a vendor", "party")
        cust = b.parties.get(v.get("cust") or "")
        rcm, own = bool(v.get("rcm")), b.book.org.get("state") or ""
        src = who.state if who else v.get("dest") or own
        lines, left = [], n
        for s in split or [{"acc": acc.key, "amt": n, "gst": v.get("gst")}]:
            g = None if s.get("gst") in (None, "") else D(s["gst"])
            lines.append({"acc": s["acc"], "qty": 1, "rate": D(s["amt"]), "gst": g, "itc": v.get("itc") or "", "desc": s.get("text") or "", "hsn": v.get("hsn") or "", **({"cust": cust.key, "billable": 1} if cust else {})})
        d = {"t": "expense", "party": who.key if who else None, "via": x.key, "incl": 0 if rcm else 1, "round": False, "rcm": 1 if rcm else 0, "pos": own, "inter": bool(src) and src != own, "lines": lines, **({"cust": cust.key} if cust else {})}
        d["ref"] = str(v.get("inv") or "")[:120] or ref
        if not b.book.org.get("gstin") or who and re.search("Unregistered|Composition|Overseas", who.treatment) and not rcm:
            if any(y["gst"] for y in lines):
                stop("This vendor cannot charge GST" if who else "This client has no GSTIN: book the whole amount without tax", "gst")
        if v.get("tds"):
            if split:
                stop("TDS is possible with one account only", "tds")
            from .forms import tds_rate
            rate, g = D(tds_rate(b, v["tds"], who)), ZERO if rcm else D(lines[0]["gst"])
            tds = r0(n * rate / (100 + g - rate))
            lines[0]["rate"] = n + tds
            d["tds"] = {"code": v["tds"], "rate": num(rate), "amt": num(tds)}
        if rcm and (who is None or not who.gstin):
            d["self"] = store.next_number(b, "selfinvoice", l.date)
        return [put(d, "expenses")]
    if cat in PARTY_CATS:
        if who is None or who.kind != PARTY_CATS[cat]:
            stop("Choose the party", "party")
        if who.currency != "INR":
            stop(f"{who.name} has the currency {who.currency}. Use {'Payments Received' if inn else 'Payments Made'}, New, and then match the line.", "party")
        d = {"t": "receipt" if inn else "payment", "party": who.key, "amt": n, "mode": v.get("mode") or _mode(l), "to" if inn else "via": x.key, "alloc": [], "lines": []}
        if cat in ("Customer Payment", "Vendor Payment"):
            al = v.get("al")
            if al is None:
                al = draw(b, a, l, {**v, "al": None})["v"].get("al") or {}
            left = n
            for k, amt in al.items():
                amt, to = D(amt), b.document(k)
                if not amt:
                    continue
                if to is None or to.party_id != who.pk or to.kind not in (("invoice", "opinv") if inn else ("bill", "opbill")) or not live(to):
                    stop("A document in the table belongs to somebody else. Open the line again.", "al")
                if amt < 0 or amt > balance(to):
                    stop(f"Not more than {fm(balance(to))} for {to.number}", "al")
                left -= amt
                d["alloc"].append({"to": k, "amt": amt})
            if left < 0:
                stop(f"{fm(-left)} more than the bank amount", "al")
        elif cat == "Retainer Payment":
            ret = b.document(v.get("from"))
            if ret is None or ret.kind != "retainer" or ret.party_id != who.pk or not live(ret) or ret.used:
                stop("Choose the retainer invoice", "from")
            if ret.total != n:
                stop(f"{ret.number} is {fm(ret.total)}, the bank line is {fm(n)}", "from")
            d["retainer"] = ret.key
        if d["mode"].startswith("Cheque"):
            d["cheque"] = {"no": l.ref, "date": str(l.date), "bank": ""}
        return [put(d, "receipts" if inn else "payments")]
    if cat in MOVES:
        if acc is None or acc.pk == x.pk or acc.type not in TYPES:
            stop("Choose the other account", "acc")
        return [put({"t": "transfer", "from": acc.key if inn else x.key, "to": x.key if inn else acc.key, "amt": n, "lines": []}, "banking")]
    if cat in REFUNDS:
        src = b.document(v.get("from"))
        if src is None or src.kind != REFUNDS[cat][0] or not live(src):
            stop(f"Choose the {REFUNDS[cat][1].lower()}", "from")
        if n > balance(src):
            stop(f"Only {fm(balance(src))} of {src.number} is left", "from")
        return [put({"t": "refund", "party": b.party_of[src.party_id].key, "from": src.key, "via": x.key, "amt": n, "mode": _mode(l), "lines": []}, "banking")]
    if cat.startswith("Tax Payment"):
        goes = TAX.get(v.get("what") or "GST")
        if goes not in b.accounts:
            stop("Choose the tax", "what")
        other = [{"acc": goes, "amt": n}]
    elif split:
        other = split
    else:
        goes = acc.key if acc is not None and cat not in ("Suspense",) else GOES.get(cat)
        if goes not in b.accounts:
            stop("Choose the account", "acc")
        other = [{"acc": goes, "amt": n, "party": who.key if who else None}]
    lines = [{"acc": x.key, "dr": n if inn else ZERO, "cr": ZERO if inn else n}]
    for s in other:
        kind = b.accounts[s["acc"]].type
        p = b.parties.get(s.get("party") or "")
        if kind in ("Accounts Receivable", "Accounts Payable") or s["acc"] == "stock":
            stop(f"{b.accounts[s['acc']].name} cannot be used here. Choose Customer Payment or Vendor Payment.", "acc")
        if s["acc"] == x.key:
            stop("Choose another account", "acc")
        lines.append({"acc": s["acc"], "dr": ZERO if inn else D(s["amt"]), "cr": D(s["amt"]) if inn else ZERO, "party": p.key if p else None, "desc": s.get("text") or ""})
    return [put({"t": "journal", "vt": "Receipt" if inn else "Payment", "lines": lines if inn else lines[1:] + lines[:1]}, "journals")]


def _join(b: Books, l: BankLine, to: list[tuple[Document, str]], state: str, made=False, **data):
    l.state, l.data = state, {**l.data, **data}
    l.save()
    BankMatch.objects.bulk_create([BankMatch(line=l, document=d, part=part, made=made) for d, part in to])
    for s in ("_cleared",):
        if hasattr(b, s):
            delattr(b, s)


def words_of(text: str) -> str:
    """A bank text without its numbers: the same kind of line every month looks the same then."""
    return " ".join(w for w in re.split(r"[^A-Za-z]+", text.upper()) if len(w) > 1)


def _offer(b: Books, x: Account, l: BankLine, v: dict) -> dict:
    """After three same bookings of the same text a rule is offered."""
    if v.get("cat") in REFUNDS or v.get("split") or rule_for(rules(b), l):
        return {}
    is_on, least = prefs.rule(b, "Three same bookings")
    if not is_on:
        return {}
    w = words_of(l.text)
    same = [o for o in BankLine.objects.filter(book=b.book, account=x, state__in=("Categorized", "Reconciled")).only("text", "data") if words_of(o.text) == w and (o.data.get("as") or [None]) == [v.get("cat"), v.get("acc") or "", v.get("party") or ""]]
    return {"offer": l.key} if w and len(same) >= max(int(D(least)), 1) else {}


# ------------------------------------------------ what a person does with lines

def do(b: Books, a: Access, x: Account, name: str, v: dict | None, ok: list[str], keys: list[str]) -> dict:
    f = DO.get(name)
    if f is None:
        raise BusinessRuleError(f"{name}: this is not possible here.")
    return f(b, a, x, v, ok, keys)


CHEQUE = "Cheque positions"


def cheque_places(x: Account | None) -> dict[str, list]:
    """Where each part stands on the cheques of a bank, in mm: from the left, from the top, width."""
    own = (x.data.get("chequeat") if x else None) or {}
    return {k: own.get(k) or place for k, _, *place in spec("chequeLayout")}


def _cheque_places(b, a, x, v, ok, keys):
    a.need("banking", "e")
    if v is None:
        at = cheque_places(x)
        return win(CHEQUE, f"Cheque positions of {x.name}", [field("g", "Parts", "grid", [[t, *map(num, map(D, at[k]))] for k, t, *_ in spec("chequeLayout")], cols=[["Part", "show"], ["From the left, mm", "num"], ["From the top, mm", "num"], ["Width, mm", "num"]])], "Save", wide=780,
                   note="Measured on a cheque of 202 x 92 mm. Print one on plain paper first and hold it against a cheque of the bank. In the print window choose no margins and 100% size.")
    new = {}
    for (k, t, *_), r in zip(spec("chequeLayout"), v.get("g") or []):
        at = [D(c) for c in (r + [""] * 4)[1:4]]
        if not (0 <= at[0] < 202 and 0 <= at[1] < 92 and 0 < at[2] <= 202 - at[0]):
            stop(f"{t}: this is not on the cheque (202 x 92 mm)")
        new[k] = [float(c) for c in at]
    x.data = {**x.data, "chequeat": new}
    x.save()
    store.log(b, "settings", f"Cheque positions of {x.name}", "banking", x.key)
    return {"toast": "Saved"}


def _need_open(l: BankLine):
    if l.state != "un":
        stop("This line is booked already. Open the page again.", code="changed")


def _match(b, a, x, v, ok, keys):
    """One line with one or more entries, or with open invoices and bills whose payment is made then."""
    a.need("banking", "e")
    k = Desk(b, x)
    l = k.line(keys[0] if keys else "")
    _need_open(l)
    free, to, sum_ = {r["id"]: r for r in k.free}, [], ZERO
    picks = list(dict.fromkeys(str(p) for p in (v or {}).get("picks") or []))
    if not picks:
        stop("Choose the entry")
    fresh = []
    for p in picks:
        key, _, part = p.rpartition("|")
        if part == "open":
            d = b.document(key)
            left = balance(d) if d is not None and d.kind in ("invoice", "opinv", "bill", "opbill") and live(d) else ZERO
            if left <= 0:
                stop("This document is not open any more")
            fresh.append((d, left))
            sum_ += left if d.kind in ("invoice", "opinv") else -left
        elif p in free:
            to.append((b.document(key), part))
            sum_ += free[p]["amt"]
        else:
            stop("One of the entries is matched already. Open the line again.", code="changed")
    if sum_ != l.amount:
        stop(f"The chosen entries make {fm(sum_)}, the bank line is {fm(l.amount)}")
    made = []
    for d, left in fresh:
        inn = d.kind in ("invoice", "opinv")
        a.need("receipts" if inn else "payments", "c")
        part = BankLine(book=b.book, account=x, date=l.date, text=l.text, ref=l.ref, amount=left if inn else -left)
        made += _book(b, a, x, part, {"cat": "Customer Payment" if inn else "Vendor Payment", "party": b.party_of[d.party_id].key, "al": {d.key: num(left)}})
    _join(b, l, to, "Matched")
    BankMatch.objects.bulk_create([BankMatch(line=l, document=d, made=True) for d in made])
    store.bump(b)
    store.log(b, "bank", f"Matched: {l.text}, {fm(l.amount)}", "banking", x.key)
    return {"toast": "Matched"}


def _match_all(b, a, x, v, ok, keys):
    a.need("banking", "e")
    k, n = Desk(b, x), 0
    for l in k.lines:
        r = k.best.get(l.pk)
        if r and (not keys or l.key in keys):
            _join(b, l, [(b.document(r["key"]), r["part"])], "Matched")
            n += 1
    if not n:
        stop("There is no best match")
    store.bump(b)
    store.log(b, "bank", f"{n} bank lines matched together", "banking", x.key)
    return {"toast": f"{n} lines matched"}


def _categorize(b, a, x, v, ok, keys):
    a.need("banking", "c")
    l = BankLine.objects.select_for_update().filter(book=b.book, account=x, key=keys[0] if keys else "").first()
    if l is None:
        stop("This line is not there any more")
    _need_open(l)
    made = _book(b, a, x, l, v or {})
    _join(b, l, [(d, "main") for d in made], "Categorized", True, **{"as": [v.get("cat"), v.get("acc") or "", v.get("party") or ""]})
    if (v or {}).get("cat") == "Suspense" and v.get("question"):
        _question(b, x, l, str(v["question"]))
    Paper.objects.filter(book=b.book, document=None, about="", key__in=[str(f.get("key")) for f in (v or {}).get("files") or []]).update(document=made[0])
    store.bump(b)
    for d in made:
        store.log(b, "create", f"{v['cat']} {d.number} of {fm(l.amount)} from the bank line {l.text}", _page_of(d), d.key, d.number)
    return {"toast": "Categorized" + (", it waits for approval" if made[0].status == "Pending Approval" else ""), **_offer(b, x, l, v)}


def _page_of(d: Document) -> str:
    from .lists import PG
    return PG.get(d.kind, "banking")


def _question(b: Books, x: Account, l: BankLine, text: str):
    Sent.objects.create(book=b.book, kind="Question to the client", page="banking", key=f"{x.key}/{l.key}", to="Client portal", subject=f"Bank line of {date(l.date)}, {fm(abs(l.amount))} {'received' if l.amount > 0 else 'paid'}", body=text[:2000], state="Open")
    l.data = {**l.data, "asked": text[:500]}
    l.save()


def book_by_rule(b: Books, a: Access, x: Account, l: BankLine, r: dict) -> list[Document]:
    v = rule_values(r, l)
    made = _book(b, a, x, l, v)
    _join(b, l, [(d, "main") for d in made], "Categorized", True, rule=r["name"], **{"as": [v["cat"], v["acc"], v["party"]]})
    return made


def _rule_all(b, a, x, v, ok, keys):
    a.need("banking", "c")
    k, n = Desk(b, x), 0
    for l in k.lines:
        r = None if l.pk in k.best else rule_for(k.rules, l)
        if r and (not keys or l.key in keys):
            book_by_rule(b, a, x, l, r)
            n += 1
    if not n:
        stop("No rule fits to an open line")
    store.bump(b)
    store.log(b, "bank", f"{n} bank lines booked by rules", "banking", x.key)
    return {"toast": f"{n} lines booked"}


def _chosen_lines(b, x, keys, *states) -> list[BankLine]:
    got = list(BankLine.objects.select_for_update().filter(book=b.book, account=x, key__in=keys).order_by("date", "id"))
    if not got:
        stop("Choose the lines")
    if any(l.state == "Reconciled" for l in got):
        stop("A reconciled line cannot be changed. Undo the reconciliation first.", code="reconciled")
    if states and any(l.state not in states for l in got):
        stop("One of the lines has another state now. Open the page again.", code="changed")
    return got


def _many(b, a, x, v, ok, keys):
    """Categorize several lines in one go."""
    a.need("banking", "c")
    ls = _chosen_lines(b, x, keys, "un")
    if len({l.amount > 0 for l in ls}) > 1:
        stop("Choose only deposits or only withdrawals")
    inn = ls[0].amount > 0
    cats = ["Other Income", "Interest Income", "Transfer From Another Account", "Suspense"] if inn else ["Expense", "Transfer To Another Account", "Owner Drawings", "Suspense"]
    if v is None:
        std = "geninc" if inn else "bankchg"
        return win("Categorize", f"Categorize {len(ls)} lines", [field("cat", "Category", "list", cats[0], opts=cats, text=cats[0], must=True), field("acc", "Account", "account", a="all", **chosen(b, "account", std)), field("gst", "Tax", "tax", "", text="No tax", help="Inside the amount, for an expense"), field("text", "Description", "text", "", help="Empty: the text of the bank")])
    for l in ls:
        w = {"cat": v.get("cat"), "acc": v.get("acc"), "gst": v.get("gst") if v.get("cat") == "Expense" else "", "text": v.get("text") or l.text}
        made = _book(b, a, x, l, w)
        _join(b, l, [(d, "main") for d in made], "Categorized", True, **{"as": [w["cat"], w["acc"] or "", ""]})
    store.bump(b)
    store.log(b, "bank", f"{len(ls)} bank lines categorized together: {v.get('cat')}", "banking", x.key)
    return {"toast": f"{len(ls)} lines booked", "clear": 1}


def _exclude(b, a, x, v, ok, keys):
    a.need("banking", "e")
    ls = _chosen_lines(b, x, keys, "un")
    for l in ls:
        l.state = "Excluded"
        l.save()
    store.log(b, "bank", f"{len(ls)} bank lines excluded: {'; '.join(l.text for l in ls)[:300]}", "banking", x.key)
    return {"toast": f"{len(ls)} excluded", "clear": 1}


def _restore(b, a, x, v, ok, keys):
    a.need("banking", "e")
    ls = _chosen_lines(b, x, keys, "Excluded")
    for l in ls:
        l.state = "un"
        l.save()
    store.log(b, "bank", f"{len(ls)} bank lines restored", "banking", x.key)
    return {"toast": f"{len(ls)} restored", "clear": 1}


def _delete(b, a, x, v, ok, keys):
    a.need("banking", "d")
    ls = _chosen_lines(b, x, keys, "un", "Excluded")
    if "lines" not in ok:
        raise Ask(ask="sure", title=f"Delete {len(ls)} {'line' if len(ls) == 1 else 'lines'} of the bank", text=f"The amount in the bank changes by {fm(sum((l.amount for l in ls), ZERO))}. Delete only lines that are not on the real statement, for example from a wrong file. To leave a line out of the books use Exclude.", yes="Delete", code="lines")
    store.log(b, "bank", "Bank lines deleted: " + "; ".join(f"{date(l.date)} {l.text} {fm(l.amount)}" for l in ls)[:2000], "banking", x.key, exception=True)
    BankLine.objects.filter(pk__in=[l.pk for l in ls]).delete()
    return {"toast": "Deleted", "clear": 1}


def _unjoin(b, a, x, v, ok, keys):
    """Unmatch and Uncategorize. What was made from the line is turned back and stays in the history as void."""
    a.need("banking", "e")
    for l in _chosen_lines(b, x, keys, "Matched", "Categorized"):
        was = l.state
        for m in list(l.matches.select_related("document")):
            d = m.document
            m.delete()
            if m.made:
                store.must_be_open(b, d.kind, d.date)
                if d.used and d.kind in ("receipt", "payment") and d.takes.exclude(via=d).exclude(via__status="Void").exists():
                    stop(f"A part of {d.number} was used later. Take that off first.")
                if d.status != "Void":
                    store.change(b, d, status="Void", void_reason=f"Taken back from the bank line of {date(l.date)}")
                    store.log(b, "void", f"{d.number} was taken back: {was.lower()} line undone", _page_of(d), d.key, d.number, "Uncategorize", exception=True)
        l.state, l.data = "un", {k: y for k, y in l.data.items() if k not in ("as", "rule")}
        l.save()
        store.log(b, "bank", f"{'Unmatched' if was == 'Matched' else 'Uncategorized'}: {l.text}, {fm(l.amount)}", "banking", x.key)
    store.bump(b)
    return {"toast": "The line is open again", "clear": 1}


# ------------------------------------------------ an entry without a line: Add Transaction

def _add(b, a, x, v, ok, keys):
    a.need("banking", "c")
    cat, inn = keys[0] if keys else "", (keys[1] if len(keys) > 1 else "") == "in"
    if cat not in options("moneyIn" if inn else "moneyOut"):
        stop("Choose the kind")
    page = {"Expense": f"expenses/new?via={x.key}", "Vendor Payment": f"payments/new?via={x.key}", "Vendor Advance": f"payments/new?adv=1&via={x.key}", "Customer Payment": f"receipts/new?to={x.key}", "Customer Advance": f"receipts/new?adv=1&to={x.key}"}.get(cat)
    if page:
        return {"go": page}
    if v is None:
        l = BankLine(book=b.book, account=x, date=b.today, amount=Decimal(1 if inn else -1), text="", ref="")
        d = draw(b, a, l, {"cat": cat})
        return win("Add Transaction", cat, [field("date", "Date", "date", str(b.today), must=True), *[f for f in d["fields"] if f["key"] not in ("cat", "gstt")][:-3 if a.module("Cost Centres") else -2], field("amount", "Amount", "num", "", must=True), *[{**f, "v": "" if f["key"] in ("ref", "text") else f["v"]} for f in d["fields"] if f["key"] in ("ref", "text", "cc")]], "Save")
    on, n = day(v.get("date")) or stop("Enter the date", "date"), D(v.get("amount"))
    if n <= 0:
        stop("Enter the amount", "amount")
    l = BankLine(book=b.book, account=x, date=on, amount=r2(n if inn else -n), text=str(v.get("text") or cat), ref=str(v.get("ref") or ""))
    made = _book(b, a, x, l, {**v, "cat": cat, "text": v.get("text") or cat})
    for d in made:
        store.log(b, "create", f"{cat} {d.number} of {fm(l.amount)} was saved", _page_of(d), d.key, d.number)
    return {"toast": f"{made[0].number} is saved as Manually Added" + (", it waits for approval" if made[0].status == "Pending Approval" else "")}


def _rest(b, a, x, v, ok, keys):
    """Create New Transaction for the rest of a line that is matched with several entries."""
    a.need("banking", "c")
    l = Desk(b, x).line(keys[0] if keys else "")
    _need_open(l)
    gap = D(keys[1]) if len(keys) > 1 else ZERO
    if not gap:
        stop("Nothing is left")
    inn = gap > 0
    std = ("geninc" if inn else "bankchg")
    if v is None:
        return win("Create New Transaction", "Create New Transaction", [field("to", "Apply To", "show", text="Deposits" if inn else "Withdrawals"), field("date", "Date", "date", str(l.date), must=True), field("acc", "Account", "account", a="all", must=True, **chosen(b, "account", std)),
                                                                        field("amount", "Amount", "num", num(abs(gap)), must=True, help=f"Pending {fm(abs(gap))}"), field("ref", "Reference#", "text", l.ref)], "Save")
    on, n = day(v.get("date")) or stop("Enter the date", "date"), D(v.get("amount"))
    if not ZERO < n <= abs(gap):
        stop(f"Not more than {fm(abs(gap))}", "amount")
    part = BankLine(book=b.book, account=x, date=on, amount=n if inn else -n, text=f"Difference of the bank line {l.text}"[:500], ref=str(v.get("ref") or ""))
    made = _book(b, a, x, part, {"cat": "Other Income" if inn else "Expense", "acc": v.get("acc")})
    store.log(b, "create", f"{made[0].number} of {fm(part.amount)} was made for the rest of a bank line", _page_of(made[0]), made[0].key, made[0].number)
    return {"toast": f"{made[0].number} is saved", "pick": f"{made[0].key}|main"}


def _inactive(b, a, x, v, ok, keys):
    a.need("banking", "e")
    if in_books(b, x) or BankLine.objects.filter(book=b.book, account=x, state="un").exists():
        stop(f"{x.name} still has a balance of {fm(in_books(b, x))} or open lines. Bring it to zero first.")
    if "inactive" not in ok:
        raise Ask(ask="sure", title=f"Mark {x.name} as inactive", text="It is not offered in the lists any more. Its entries stay.", yes="Mark as Inactive", code="inactive")
    x.active = False
    x.save()
    store.log(b, "settings", f"{x.name} was marked as inactive", "coa", x.key)
    return {"toast": f"{x.name} is inactive", "go": "banking"}


def _remove(b, a, x, v, ok, keys):
    a.need("banking", "d")
    if x.system or EntryLine.objects.filter(account=x).exists() or BankLine.objects.filter(account=x).exists() or x.children.exists():
        stop(f"{x.name} has entries or lines. It can be marked as inactive, not deleted.")
    if "remove" not in ok:
        raise Ask(ask="sure", title=f"Delete {x.name}", text="The account has no entries.", yes="Delete", code="remove")
    name = x.name
    x.delete()
    store.log(b, "settings", f"Bank account {name} was deleted", "coa")
    return {"toast": f"{name} is deleted", "go": "banking"}


def _undo_import(b, a, x, v, ok, keys):
    a.need("banking", "d")
    batch = ImportBatch.objects.filter(book=b.book, account=x, state="done").order_by("-id").first()
    if batch is None:
        stop("There is no import to undo")
    ls = batch.lines.filter(state="un")
    n, all_ = ls.count(), batch.lines.count()
    if "undo" not in ok:
        raise Ask(ask="sure", title="Undo Last Import", yes="Undo", code="undo", text=f"{batch.file_name}: {n} of its {all_} lines are not booked and are taken away." + (f" {all_ - n} lines are booked and stay." if all_ - n else ""))
    ls.delete()
    batch.state = "undone"
    batch.save()
    if batch.data.get("opened"):
        x.data = {k: y for k, y in x.data.items() if k != "bankopen"}
        x.save()
    store.log(b, "bank", f"The import {batch.file_name} was undone, {n} lines", "banking", x.key)
    return {"toast": f"The last import is undone, {n} lines"}


DO = {"Match": _match, "Match all best matches": _match_all, "Book all recognized": _rule_all, "Save": _categorize, "Categorize": _many, "Exclude": _exclude, "Restore": _restore, "Delete lines": _delete, "Unmatch": _unjoin, "Uncategorize": _unjoin, "Add Transaction": _add,
      "Create New Transaction": _rest, "Edit": lambda b, a, x, v, ok, keys: account_window(b, a, x, v), "Mark as Inactive": _inactive, "Delete": _remove, "Undo Last Import": _undo_import, CHEQUE: _cheque_places}

__all__ = ["MODE", "ONE", "month_end"]
