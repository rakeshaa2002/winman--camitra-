"""
Import from Tally (brief, K3): Files, Ledgers and groups, Check, Import.

tallyread.py makes one picture of all files. Here it becomes books: ledgers get an account, debtors and creditors become customers and
vendors, vouchers become the papers of these books. A voucher becomes an invoice, a bill, a receipt ... only when its entry here is
the entry of Tally to the paisa. Everything else comes over as a journal with the same ledgers and is listed under "To check".

The check is the import itself, done and taken back. At the end stands the trial balance of Tally beside that of these books.
One import is one batch, undone as every other import (imports.py).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from collections import Counter, defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from apps.core.exceptions import BusinessRuleError

from . import forms, importbal, imports, save as saving, store, tallyread as tr
from .access import Access
from .books import Books, day
from .forms import Ask, stop
from .ledger import is_pl
from .lists import TY
from .models import Account, Document, EntryLine, ImportBatch, Item, Party
from .posting import lines_of
from .spec import options, spec
from .sums import D, ZERO, calc, r2
from .text import date, fm

WHAT = "Tally"
SHOWN = 400
ONE, PAISA = dt.timedelta(1), Decimal("0.01")
PARTY_ACCS = {"ar", "ap", "custadv", "vendadv"}
TAX = {"c": ("ocgst", "icgst"), "s": ("osgst", "isgst"), "i": ("oigst", "iigst"), "x": ("ocess", "icess")}
TAX_NAME = {"c": "CGST", "s": "SGST", "i": "IGST", "x": "Cess"}
OUTWARD = ("Sales", "Credit Note")
PAGE = {"invoice": "invoices", "bill": "bills", "creditnote": "creditnotes", "vendorcredit": "vendorcredits", "receipt": "receipts", "payment": "payments", "expense": "expenses", "journal": "journals", "transfer": "journals"}
PARTS = ["Ledgers", "Parties", "Items", "Opening balances", "Vouchers"]


# ------------------------------------------------ the page

def may(a: Access):
    for page in ("coa", "customers", "vendors", "items", "journals", "invoices", "bills", "receipts", "payments"):
        a.need(page, "c")
    if a.waits:
        raise BusinessRuleError("Everything you enter waits for approval. An import from Tally is made by someone who may approve: a Manager or a Partner.", code="forbidden", status_code=403)


def batch(b: Books, a: Access, make=False) -> ImportBatch | None:
    t = ImportBatch.objects.filter(book=b.book, what=WHAT, state="open", created_by=a.user).order_by("-id").first()
    return ImportBatch.objects.create(book=b.book, created_by=a.user, what=WHAT, file_name="", sha256="", data={"files": []}) if t is None and make else t


def show(b: Books, a: Access) -> dict:
    t = batch(b, a)
    last = ImportBatch.objects.filter(book=b.book, what=WHAT, state__in=("done", "undone")).order_by("-id")[:10]
    return {"files": [[f["name"], f["what"]] for f in t.data["files"]] if t else [], "last": [imports.line(x) for x in last]}


def add(b: Books, a: Access, files: list, password="") -> dict:
    may(a)
    if not files:
        stop("Choose the files", "file")
    t = batch(b, a, make=True)
    have = {f["sha"] for f in t.data["files"]}
    for file in files[:40]:
        if file.size > tr.MOST:
            stop(f"{file.name} is larger than 60 MB. Export the day book month by month.", "file")
        data = file.read()
        sha = hashlib.sha256(data).hexdigest()
        if sha in have:
            continue
        have.add(sha)
        what, src = tr.read(file.name, data, password)
        t.data["files"].append({"name": file.name[:200], "sha": sha, "what": what, "src": src})
    t.file_name = ", ".join(f["name"] for f in t.data["files"])[:300]
    t.save()
    return show(b, a)


def drop(b: Books, a: Access, n: int) -> dict:
    t = batch(b, a)
    if t and 0 <= n < len(t.data["files"]):
        del t.data["files"][n]
        t.file_name = ", ".join(f["name"] for f in t.data["files"])[:300]
        t.save()
    return show(b, a)


def _opened(b, a) -> ImportBatch:
    may(a)
    t = batch(b, a)
    if t is None or not t.data["files"]:
        stop("Choose the files first", "file")
    return t


def ledgers(b: Books, a: Access) -> dict:
    """Step 2: every ledger that is not a party, and the account proposed for it."""
    run = Tally(b, a, _opened(b, a), None)
    run.plan()
    return {"maps": run.maps, "mapOpts": run.map_options(), "parties": [len(run.side("c")), len(run.side("v"))], "items": len(run.src["items"]), "notes": run.notes}


def size(b: Books, a: Access) -> int:
    t = batch(b, a)
    return sum(len(x) for f in (t.data["files"] if t else []) for x in f["src"].values() if isinstance(x, (list, dict)))


def check(b: Books, a: Access, maps: dict) -> dict:
    """Step 3: the whole import, taken back."""
    t = _opened(b, a)
    t.data["maps"] = maps or {}
    t.save()
    got = {}
    try:
        with transaction.atomic():
            run = Tally(b, a, t, None)
            run.go()
            got = run.answer()
            raise imports.Back
    except imports.Back:
        return got


def take(b: Books, a: Access, ok: list[str]) -> dict:
    t = _opened(b, a)
    if "maps" not in t.data:
        stop("Look at the check first")
    run = Tally(b, a, t, ok)
    run.go()
    n = sum(1 for r in run.rows if r["state"] in ("ok", "check"))
    if not n:
        stop("There is nothing to import")
    got = run.answer()
    gap = [r for r in got["compare"] if r["gap"]]
    if gap and "gap" not in ok:
        raise Ask(ask="sure", title="The two trial balances are not equal", text=f"{len(gap)} {'lines differ' if len(gap) > 1 else 'line differs'}. The reasons stand in the check. Import all the same?", yes="Import", code="gap")
    said = f"{n} of {len(run.rows)} records"
    answer = imports.finish(b, t, run.made, said, WHAT)
    t.data = {**t.data, "compare": got["compare"], "on": got["on"], "sums": got["sums"], "bad": []}
    t.save()
    return {**answer, **got, "left": 0}


def compared(b: Books, a: Access, key) -> dict:
    a.need("coa", "v")
    t = ImportBatch.objects.filter(book=b.book, what=WHAT, state="done", pk=key if str(key).isdigit() else 0).first()
    if t is None:
        stop("This import is not there")
    return {"compare": t.data["compare"], "on": t.data["on"], "sums": t.data["sums"], "rows": [], "notes": []}


# ------------------------------------------------ the import

class Tally:
    def __init__(self, b: Books, a: Access, t: ImportBatch, ok: list[str] | None):
        self.b, self.a, self.t, self.ok = b, a, t, ok
        self.src, self.picked = tr.merged(t.data["files"]), t.data.get("maps") or {}
        self.rows, self.notes, self.maps = [], [], []
        self.made = {"new": [], "docs": [], "was": [], "docwas": []}
        self.to, self.who, self.items, self.kind = {}, {}, {}, {}  # ledger -> account; ledger -> {c, v: party}; item -> Item; ledger -> c or v
        self.hold, self.refs, self.ids, self.known = [], {}, defaultdict(int), {}
        self.start, self.last = b.book.start, b.book.start - ONE
        self.own = b.book.org.get("state") or ""
        self._balances()

    # ---- what the files say

    def _balances(self):
        """A trial balance from before the books start gives the opening balances, a later one is compared with at the end."""
        src = self.src
        self.close = None
        for c, ls in zip(src["closes"], src["closeLedgers"], strict=True):
            if c["day"] and day(c["day"]) >= self.start and (src["vouchers"] or src["ledgers"]):
                self.close = c
                for n, x in ls.items():
                    if n in src["ledgers"]:
                        src["ledgers"][n]["g"] = src["ledgers"][n]["g"] or x["g"]
                    else:
                        src["ledgers"][n] = {**x, "open": "0"}
                continue
            if c["day"] and day(c["day"]) >= self.start:
                self.notes.append(["", f"The trial balance of {date(day(c['day']))} is from after the start of the books. Without vouchers it is taken with Import from Excel, Trial Balance."])
                continue
            if not c["day"]:
                self.notes.append(["", f"A trial balance names no date. It is taken as the opening balances of {date(self.last)}."])
            elif day(c["day"]) != self.last:
                self.notes.append(["", f"The trial balance is of {date(day(c['day']))}, the books start on {date(self.start)}. It is taken as the opening balances."])
            for n, x in ls.items():
                have = src["ledgers"].get(n)
                if have is None:
                    src["ledgers"][n] = dict(x)
                elif not D(have["open"]) or have.get("bills"):
                    have["open"], have["g"] = x["open"], have["g"] or x["g"]
        seen = {n.lower() for n in src["ledgers"]}
        for v in src["vouchers"]:  # a day book alone names ledgers without saying what they are
            for r in v["rows"]:
                if r["l"].lower() not in seen and not v["off"]:
                    seen.add(r["l"].lower())
                    src["ledgers"][r["l"]] = {"under": "", "g": "", "open": "0", "bills": [], "new": v["base"], "side": "c" if v["base"] in ("Sales", "Credit Note", "Receipt") else "v", "isparty": r["l"] == v["party"] and v["base"] in ("Sales", "Purchase", "Credit Note", "Debit Note")}
        names = {}
        for n in list(src["ledgers"]):
            names.setdefault(n.lower(), n)
        self.named = names

    def side(self, kind: str) -> list[str]:
        return [n for n, k in self.kind.items() if k == kind]

    def plan(self):
        """Where each ledger goes: what was chosen, else what is proposed."""
        b = self.b
        sums, taxed = defaultdict(lambda: ZERO), False
        for v in self.src["vouchers"]:
            if not v["off"]:
                for r in v["rows"]:
                    sums[r["l"].lower()] += D(r["amt"])
        for n, x in self.src["ledgers"].items():
            g = x["g"]
            value = self.picked.get(n)
            if value is None:
                value = self._proposed(n, x, g)
            if value in (importbal.CUSTOMER, importbal.VENDOR):
                self.kind[n] = value[-1]
                if g in ("Sundry Debtors", "Sundry Creditors") and n not in self.picked:
                    continue  # parties are many and need no choice
            elif value and value not in b.accounts and not value.startswith(("new:", "tax:")):
                value = ""
            self.to[n] = value
            net = D(x["open"]) + sums[n.lower()]
            taxed |= bool(net) and self.to[n].startswith("tax:")
            self.maps.append({"key": n, "group": x["under"] or g, "dr": fm(net) if net > 0 else "", "cr": fm(-net) if net < 0 else "", "v": value})

        if taxed and not b.book.org.get("gstin"):
            self.notes.append(["bad", imports.NO_GSTIN])

    def _proposed(self, n: str, x: dict, g: str) -> str:
        low = n.lower()
        if g == "Sundry Debtors":
            return importbal.CUSTOMER
        if g == "Sundry Creditors":
            return importbal.VENDOR
        if low in ("profit & loss a/c", "profit and loss a/c", "profit & loss account"):
            return "re"
        if g in ("Duties & Taxes", "") or x.get("tax"):
            head = next((k for k, p in (("i", r"\bi\W?gst|integrated"), ("c", r"\bc\W?gst|central tax"), ("s", r"\b(s|ut)\W?gst|state tax"), ("x", r"\bcess\b")) if re.search(p, f"{low} {(x.get('tax') or '').lower()}")), "")
            if head and not re.search(r"rcm|reverse|cash ledger|payable on|interest|late", low):
                way = "out" if re.search(r"output|payable|sales|outward", low) else "in" if re.search(r"input|itc|credit|purchase|inward|receivable", low) else ""
                return {"out": TAX[head][0], "in": TAX[head][1]}.get(way) or f"tax:{head}"
        if x.get("isparty"):
            return importbal.CUSTOMER if x["side"] == "c" else importbal.VENDOR
        got = importbal.proposed(self.b, n, g, True)
        if got == "stock":
            return "new:Stock"
        if not got and not g:  # a ledger of a day book without the masters
            cash = re.search(r"\bbank\b|\bcash\b", low)
            return "new:Bank" if cash and "bank" in low else "new:Expense" if x.get("new") in ("Payment", "Purchase") else "new:Income" if x.get("new") == "Sales" else ""
        return got

    def map_options(self) -> list:
        return [*[[f"tax:{k}", f"{TAX_NAME[k]}, output or input as the voucher says", "", "Tax"] for k in TAX], *importbal.map_options(self.b, True), ["new:Stock", "New account: Stock without items", "", "New"]]

    # ---- the way through

    def go(self):
        b = self.b
        store.must_be_open(b, "journal", self.last)
        self.plan()
        b.quiet = True
        try:
            self._ledgers()
            self._parties()
            self._centres()
            self._items()
            extra = self._opening()
            self._vouchers(extra)
            for doc in store.put_many(b, self.hold):
                self.made["docs"].append([doc.key, doc.version])
        finally:
            b.quiet = False
        b.load()
        if self.opens:
            doc = Document.objects.filter(book=b.book, kind="open").first()
            had = {b.account_of[l.account_id].key: (l.debit, l.credit) for l in doc.lines.all()} if doc else {}
            self.made["opening"] = {k: [str(x[0]), str(x[1])] for k, x in had.items()}
            now = dict(had)
            for k, v in self.opens.items():
                now[k] = (max(v, ZERO), max(-v, ZERO))
            store.set_opening(b, now)
        store.post_opening(b)

    def say(self, part: str, state: str, text: str, amt="", why="", n=""):
        self.rows.append({"part": part, "state": state, "text": text, "amt": amt, "why": why, "n": n})

    def one(self, part: str, text: str, do, amt="", n=""):
        """One record. What is refused leaves nothing behind and is listed with its reason."""
        b, sizes, new = self.b, [len(d) for d in (self.b.parties, self.b.items, self.b.accounts)], len(self.made["new"])
        held = len(self.hold)
        if part == "Vouchers":  # they are only collected here and written all together, so there is nothing to take back in the database
            try:
                state, why = do()
            except (BusinessRuleError, Ask) as e:
                del self.hold[held:]
                state, why = "bad", e.answer.get("text") if isinstance(e, Ask) else e.message
            return self.say(part, state, text, amt, why, n)
        try:
            with transaction.atomic():
                state, why = do() or ("ok", "")
        except (BusinessRuleError, Ask) as e:
            for (mine, by), k in zip(((b.parties, b.party_of), (b.items, b.item_of), (b.accounts, b.account_of)), sizes, strict=True):
                while len(mine) > k:
                    _, x = mine.popitem()
                    by.pop(x.pk, None)
            del self.made["new"][new:], self.hold[held:]
            state, why = "bad", e.answer.get("text") if isinstance(e, Ask) else e.message
        self.say(part, state, text, amt, why, n)

    def _ledgers(self):
        b = self.b
        for n, v in self.to.items():
            if v in (importbal.CUSTOMER, importbal.VENDOR):
                continue

            def do(n=n, v=v):
                if not v:
                    stop("Choose the account for this ledger")
                if v.startswith("tax:"):
                    return "ok", f"{TAX_NAME[v[4:]]}: output in sales, input in purchases"
                if v == "new:Stock":
                    x = importbal.new_account(self, n, "Other Current Asset")
                    x.line = "stk"
                    x.save()
                    self.to[n] = x.key
                    return "ok", "New account under Inventories"
                there = v if not v.startswith("new:") else next((x.key for x in b.accounts.values() if x.name.lower() == n.lower()), None)
                x = b.accounts[there] if there else importbal.new_account(self, n, v[4:])
                self.to[n] = x.key
                if not x.active:
                    self._was(x)
                    x.active = True
                    x.save()
                return "ok", "" if x.name.lower() == n.lower() and there else f"Goes to {x.name}" if there else f"New account: {x.type}"
            self.one("Ledgers", n, do)

    def _was(self, x):
        import json

        from django.core.serializers import serialize
        self.made["was"].append([type(x).__name__, x.pk, json.loads(serialize("json", [x]))[0]["fields"]])

    def party(self, n: str, kind: str) -> Party:
        """The customer or the vendor of a ledger. One that buys and sells has both."""
        have = self.who.setdefault(n, {})
        if kind not in have:
            x, name = self.src["ledgers"].get(n) or {}, n
            got = next((p for p in self.b.parties.values() if p.kind == kind and p.name.lower() == name.lower()), None)
            if got is None:
                place = imports.state(x.get("state") or "") if x.get("state") else ""
                got = importbal.new_party(self, name, kind, gstin=x.get("gstin") or "", pan=x.get("pan") or "", state=(x.get("gstin") or "")[:2] or place, email=x.get("mail"), phone=x.get("phone"), addr=x.get("addr"))
            elif not got.active:
                self._was(got)
                got.active = True
                got.save()
            have[kind] = got
        return have[kind]

    def _parties(self):
        for n, kind in self.kind.items():
            def do(n=n, kind=kind):
                before = len(self.made["new"])
                x = self.party(n, kind)
                g = self.src["ledgers"][n].get("gstin") or ""
                from apps.gst.gstin import check_character
                if g and check_character(g[:14]) != g[14]:
                    return "check", f"The GSTIN {g} has a wrong check digit"
                return "ok", ("New " if len(self.made["new"]) > before else "There already: ") + ("customer" if kind == "c" else "vendor") + (f", {x.gstin}" if x.gstin else "")
            self.one("Parties", n, do)

    def _centres(self):
        b = self.b
        used = [c[0] for v in self.src["vouchers"] if not v["off"] for r in v["rows"] for c in r["cc"]]
        now = {}
        for key, names in (("cost_centres", [*self.src["centres"], *used]), ("godowns", self.src["godowns"])):
            have = list(b.setting(key) or [])
            low = {h.lower() for h in have}
            for n in names:
                if n and n.lower() not in low and not re.fullmatch(r"(?i)primary( cost (category|centre))?", n):
                    low.add(n.lower())
                    have.append(n)
            if have != list(b.setting(key) or []):
                now[key] = have
        if now:
            self.made["settings"] = {k: b.setting(k) or [] for k in now}
            b.book.settings = {**b.book.settings, **now}
            b.book.save()

    def _items(self):
        b = self.b
        names = {i.name.lower(): i for i in b.items.values()}
        rates, goods_on = {D(x) for x in forms.gst_rates(b.today)}, bool((b.setting("modules") or {}).get("Inventory", True))
        for v in self.src["vouchers"]:
            for g in v["goods"] if not v["off"] else ():
                self.src["items"].setdefault(g["item"], {"unit": "", "hsn": "", "gst": g["gst"], "qty": "0", "value": "0", "service": False})
        self.stock = ZERO
        for n, x in self.src["items"].items():
            def do(n=n, x=x):
                qty, value, i = D(x["qty"]), D(x["value"]), names.get(n.lower())
                if i is not None:
                    self.items[n] = i
                    if not i.active:
                        self._was(i)
                        i.active = True
                        i.save()
                    if qty and i.track and not i.open_qty and value:
                        self._was(i)
                        i.open_qty, i.open_rate = qty, self._rate(qty, value)
                        i.save()
                        self.stock += r2(i.open_qty * i.open_rate)
                        return "ok", "There already, the opening stock is filled"
                    self.stock += r2(i.open_qty * i.open_rate) if i.track else ZERO
                    return "ok", "There already"
                gst = D(x["gst"]) if x["gst"] and D(x["gst"]) in rates else None
                unit = imports.unit(x["unit"]) if x["unit"] else "NOS"
                rate = self._rate(qty, value) if qty else ZERO
                i = Item(book=b.book, key=saving.key_for(Item, b, "i"), name=n[:200], hsn=x["hsn"], kind="Services" if x.get("service") else "Goods", unit=("NA" if x.get("service") else unit).split(" ")[0].split("-")[0][:20], gst=gst,
                         income=b.accounts.get("sales"), expense=b.accounts.get("cogs"), track=goods_on and not x.get("service"), cost=rate, open_qty=qty if value and goods_on else ZERO, open_rate=rate if goods_on else ZERO, data={"pref": "Taxable"})
                i.save()
                b.know(i)
                self.items[n] = b.items[i.key]
                self.made["new"].append(["Item", i.pk, i.name])
                if i.track:
                    self.stock += r2(qty * rate)
                if qty and not value:
                    return "check", "The opening stock has a quantity and no value. It is left out."
                return "ok", "New item" + (f", {qty.normalize():f} in stock" if i.open_qty else "")
            self.one("Items", n, do, fm(D(x["value"])) if D(x["value"]) else "")

    @staticmethod
    def _rate(qty: Decimal, value: Decimal) -> Decimal:
        return (value / qty).quantize(Decimal("0.000001"))

    # ---- opening balances

    def _opening(self) -> list[dict]:
        """Typed balances of the accounts, open bills of the parties. What cannot stand in the opening entry comes back as lines of a journal of the first day."""
        b, self.opens, first = self.b, {}, []
        have = {(d.party_id, d.number.lower()): d for d in Document.objects.filter(book=b.book, kind__in=("opinv", "opbill")).exclude(status="Void")}
        for n, x in self.src["ledgers"].items():
            v = D(x["open"])
            if not v and not x.get("bills"):
                continue

            def do(n=n, x=x, v=v):
                if n in self.kind:
                    return self._bills(n, self.kind[n], v, x.get("bills") or [], have, first)
                key = self.to.get(n) or ""
                if key.startswith("tax:"):
                    key = TAX[key[4:]][0 if v < 0 else 1]
                acc = b.accounts.get(key)
                if acc is None:
                    stop("This ledger has no account")
                if acc.line == "stk" and self.stock and abs(self.stock - v) <= Decimal("0.5") * max(1, len(self.src["items"])):
                    return "old", "The stock comes from the items"
                if is_pl(acc):
                    first.append({"acc": key, "v": v, "desc": n})
                    return "check", "An income or an expense has no opening balance. It stands in a journal of the first day."
                if key in ("ar", "ap"):
                    stop("This ledger has to be a customer or a vendor")
                self.opens[key] = self.opens.get(key, ZERO) + v
                return "ok", ""
            self.one("Opening balances", n, do, f"{fm(abs(v))} {'Dr' if v > 0 else 'Cr'}")
        gap = sum((D(x["open"]) for x in self.src["ledgers"].values()), ZERO) + (self.stock if not any(self._is_stock(n) and D(x["open"]) for n, x in self.src["ledgers"].items()) else ZERO)
        self.gap = gap
        if gap:
            self.notes.append(["", f"The opening balances of Tally differ by {fm(abs(gap))} ({'debit' if gap > 0 else 'credit'} is larger). The difference stands in Opening Balance Offset."])
        return first

    def _is_stock(self, n: str) -> bool:
        x = self.b.accounts.get(self.to.get(n) or "")
        return bool(x and x.line == "stk")

    def _bills(self, n, kind, v, bills, have, first):
        """Bill by bill. What the bills do not explain becomes one more, what stands on the other side is an advance."""
        x, s = self.party(n, kind), 1 if kind == "c" else -1
        k, late = 0, False
        rows = [[no or "Opening balance", on, D(amt), due] for no, on, amt, due in bills]
        rest = v - sum((r[2] for r in rows), ZERO)
        if rest:
            rows.append(["Opening balance", "", rest, ""])
        for no, on, amt, due in rows:
            if amt * s < 0:
                first.append({"acc": "ar" if kind == "c" else "ap", "party": x.key, "v": amt, "desc": f"Advance {no}" if no != "Opening balance" else "Advance"})
                late = True
                continue
            d_ = day(on) or self.last
            if d_ > self.last:
                d_ = self.last
            if (x.pk, no.lower()) in have:
                self.refs[(n, no.lower())] = [have[(x.pk, no.lower())].key, have[(x.pk, no.lower())].total - have[(x.pk, no.lower())].used, d_]
                k += 1
                continue
            t = "opinv" if kind == "c" else "opbill"
            d = {"t": t, "id": self.new_id(t), "no": no[:60], "date": d_, "due": day(due) or d_, "party": x.key, "amt": abs(amt), "status": "Open", "lines": []}
            self.hold.append(d)
            self.refs[(n, no.lower())] = [d["id"], abs(amt), d_]
        return "check" if late else "ok", "An advance stands in a journal of the first day" if late else "There already" if k and k == len(rows) else f"{len(rows)} open {'bills' if len(rows) > 1 else 'bill'}"

    def new_id(self, t: str) -> str:
        if t not in self.ids:
            have = Document.objects.filter(book=self.b.book, key__startswith=f"{t}-").values_list("key", flat=True)
            self.ids[t] = max((int(m[1]) for k in have if (m := re.fullmatch(rf"{t}-(\d+)", k))), default=0)
        self.ids[t] += 1
        return f"{t}-{self.ids[t]}"

    # ---- vouchers

    def _vouchers(self, first: list[dict]):
        b = self.b
        self.marks = set(Document.objects.filter(book=b.book, data__has_key="tally").exclude(status="Void").values_list("data__tally", flat=True))
        self.numbers = Counter((d.kind, d.number.lower(), d.party_id if d.kind in ("bill", "vendorcredit") else None) for d in Document.objects.filter(book=b.book).exclude(status="Void").exclude(number="").only("kind", "number", "party_id"))
        if first and f"first|{self.start}" not in self.marks:
            gap = sum((x["v"] for x in first), ZERO)
            lines = [{"acc": x["acc"], "party": x.get("party"), "dr": max(x["v"], ZERO), "cr": max(-x["v"], ZERO), "desc": x["desc"]} for x in first]
            if gap:
                lines.append({"acc": "obo", "dr": max(-gap, ZERO), "cr": max(gap, ZERO), "desc": "Opening balances"})
            self.keep({"t": "journal", "no": store.next_number(b, "journal", self.start), "date": self.start, "vt": "Journal", "notes": "Opening balances that do not stand in the opening entry, from Tally", "lines": lines, "tally": f"first|{self.start}"})
        elif first:
            self.notes.append(["", "The journal of the first day is there already."])
        vs = self.src["vouchers"]
        order = {"Sales": 0, "Purchase": 0, "Credit Note": 1, "Debit Note": 1}
        self.taken = []
        for i, v in enumerate(sorted(vs, key=lambda v: order.get(v["base"], 2))):  # the papers first, then what settles them
            b.tell("Reading the vouchers", i, len(vs))
            total = sum((D(r["amt"]) for r in v["rows"] if D(r["amt"]) > 0), ZERO)
            text = f"{v['type']} {v['no']} {date(day(v['date'])) if v['date'] else ''} {v['party'] or (v['rows'][0]['l'] if v['rows'] else '')}"
            self.one("Vouchers", " ".join(text.split()), lambda v=v: self.voucher(v), fm(total) if total else "")

    def voucher(self, v: dict):
        b = self.b
        if v["off"]:
            return "old", v["off"]
        if not v["base"]:
            return "old", "Makes no entry in the accounts"
        on = day(v["date"])
        if on is None:
            stop("The date cannot be read")
        if not v["rows"]:
            if v["goods"] or v["base"] == "Stock Journal":
                stop("Moves only quantities of the stock. Enter it as an Inventory Adjustment or as a Transfer Order.")
            stop("There are no ledgers in this voucher")
        if on < self.start:
            stop(f"Is from before the books start ({date(self.start)})")
        gap = sum((D(r["amt"]) for r in v["rows"]), ZERO)
        if gap:
            stop(f"Debit and credit differ by {fm(abs(gap))}. The detailed export shows all ledgers.")
        mark = hashlib.sha1("|".join([v["type"], v["no"], v["date"], *sorted(f"{r['l']}:{D(r['amt']):.2f}" for r in v["rows"])]).encode()).hexdigest()[:20]
        if mark in self.marks:
            if v["no"]:
                return "old", "Is there already"
        rows = []
        for r in v["rows"]:
            n = self.named.get(r["l"].lower(), r["l"])
            if n not in self.kind and not self.to.get(n):
                stop(f"The ledger {r['l']} has no account")
            rows.append({**r, "l": n, "amt": D(r["amt"]), "acc": "" if n in self.kind else self.account(n, v["base"], D(r["amt"]))})
        rows = [r for r in rows if r["amt"]]
        if not rows:
            return "old", "All amounts are zero"
        kind = {"Sales": "invoice", "Purchase": "bill", "Credit Note": "creditnote", "Debit Note": "vendorcredit", "Receipt": "receipt", "Payment": "payment", "Contra": "transfer"}.get(v["base"])
        why, docs = "", None
        if kind:
            store.must_be_open(b, kind, on)
            try:
                docs = self.paper(kind, v, rows, on) if kind in ("invoice", "bill", "creditnote", "vendorcredit") else self.money(kind, v, rows, on)
            except Plain as e:
                why = str(e)
        if docs is not None and not self.same(docs, v, rows, kind):
            docs, why = None, "The sums here differ from Tally"
        state = "ok"
        if docs is None:
            store.must_be_open(b, "journal", on)
            docs = [self.journal(v, rows, on)]
            if kind and why != "-":
                state = "check"
                why = f"Comes over as a journal. {why}"
            else:
                why = ""
        for d in docs:
            d["tally"] = mark
            self.keep(d)
        self.marks.add(mark)
        self.settled(docs, v, rows)
        if any(d.pop("twice", 0) for d in docs):
            state, why = "check", f"The number {v['no']} is used twice"
        return state, why

    def account(self, n: str, base: str, amt: Decimal) -> str:
        v = self.to[n]
        if not v.startswith("tax:"):
            return v
        out, inp = TAX[v[4:]]
        if base in ("Sales", "Credit Note"):
            return out
        if base in ("Purchase", "Debit Note"):
            return inp
        return out if amt < 0 else inp

    def keep(self, d: dict):
        b, t = self.b, d["t"]
        d.setdefault("id", self.new_id(t))
        d.setdefault("by", self.a.user.get_full_name() or self.a.user.username)
        d.setdefault("status", {"invoice": "Sent", "bill": "Open", "journal": "Published", "expense": "Non-Billable", "creditnote": "Open", "vendorcredit": "Open"}.get(t, "Paid"))
        if d.get("no"):
            who = b.parties.get(d.get("party") or "")
            k = (t, d["no"].lower(), who.pk if who and t in ("bill", "vendorcredit") else None)
            if self.numbers[k] and t in ("invoice", "bill", "creditnote"):
                d["twice"] = 1
            self.numbers[k] += 1
        b._docs.setdefault(d["id"], None)  # a new number: nothing to look for in the database
        self.hold.append(d)

    # ---- sales, purchases and their returns

    def paper(self, kind: str, v: dict, rows: list[dict], on: dt.date) -> list[dict]:
        b = self.b
        out = kind in ("invoice", "creditnote")
        s = -1 if kind in ("invoice", "vendorcredit") else 1  # how the lines of the paper stand in Tally, beside the party
        side, people = "c" if out else "v", [r for r in rows if r["l"] in self.kind]
        cash = [r for r in rows if r["acc"] and b.accounts[r["acc"]].type in ("Cash", "Bank") and r["amt"] * s < 0]
        if len({r["l"] for r in people}) > 1 or people and cash:
            raise Plain("There is more than one party or a payment in it.")
        mine = people or cash
        if not mine or len({r["l"] for r in mine}) > 1:
            raise Plain("There is no party in it.")
        whole = -s * sum((r["amt"] for r in mine), ZERO)
        if whole <= 0:
            raise Plain("The party stands on the other side.")
        if cash and kind in ("creditnote", "vendorcredit"):
            raise Plain("The money went back in cash.")
        who = self.party(mine[0]["l"], side) if people else self.cash_party(side, v)
        tax, lines, adj, tds = dict.fromkeys("csix", ZERO), [], ZERO, None
        heads = {k: a for a, ks in TAX.items() for k in ks}
        for g in v["goods"]:
            amt = s * D(g["amt"])
            if not amt:
                continue
            i, acc = self.items.get(g["item"]), self.to.get(self.named.get(g["l"].lower(), g["l"])) if g["l"] else None
            qty = D(g["qty"])
            l = {"item": i.key, "acc": acc, "qty": qty, "rate": D(g["rate"]), "disc": D(g["disc"]), "gst": D(g["gst"]) if g["gst"] else i.gst, "cc": self.centre(g["cc"], amt)} if i and qty else {"acc": acc, "qty": 1, "rate": amt, "gst": D(g["gst"]) if g["gst"] else None, "desc": g["item"]}
            if i and qty and r2(qty * l["rate"] * (1 - l["disc"] / 100)) != amt:
                l["rate"], l["disc"] = self._rate(qty, amt), ZERO
                if r2(qty * l["rate"]) != amt:
                    l["disc_rs"] = r2(qty * l["rate"]) - amt
            if not acc:
                raise Plain(f"The goods {g['item']} name no ledger.")
            lines.append(l)
        system = {"ar", "ap", "stock", "custadv", "vendadv", "obo", "rcgst", "rsgst", "rigst", "tcspay", "tcsrec"}
        for r in rows:
            if r in mine or r.get("goods"):
                continue
            amt = s * r["amt"]
            if r["acc"] in heads:
                if (r["acc"] in (TAX[heads[r["acc"]]][0],)) != out:
                    raise Plain("Input and output tax stand in one voucher.")
                tax[heads[r["acc"]]] += amt
            elif r["acc"] == "roundoff":
                adj += amt
            elif r["acc"] == "tdspay" and kind == "bill":
                tds = {"code": self.section(r["l"]), "rate": 0, "amt": -amt}
            elif r["acc"] in system:
                raise Plain(f"The ledger {r['l']} has no place in this paper.")
            else:
                m = re.search(r"(\d+(?:\.\d+)?)\s*%", r["l"])
                for name, part in self.parts(r, amt):
                    lines.append({"acc": r["acc"], "qty": 1, "rate": part, "gst": D(m[1]) if m else None, "desc": r["l"], "cc": name})
        if not lines:
            raise Plain("There is only tax in it.")
        lines = self.taxed(lines, tax, on)
        place = self.place(v, who)
        d = {"t": kind, "date": on, "due": on, "party": who.key, "pos": place or self.own, "inter": bool(tax["i"]) or not (tax["c"] or tax["s"]) and bool(place) and place != self.own, "round": False, "adj": adj, "notes": v["text"], "lines": lines}
        have = calc(d)
        d["taxes"] = {k: x for k, x in tax.items()} if any(tax[k] != y for k, y in zip("csix", (have.cg, have.sg, have.ig, have.cess), strict=True)) else None
        if tds:
            if not tds["code"]:
                raise Plain("The section of the TDS cannot be seen in the name of the ledger.")
            d["tds"] = {**tds, "rate": r2(tds["amt"] * 100 / have.sub) if have.sub else 0}
        d = {k: x for k, x in d.items() if x is not None}
        if kind == "invoice":
            d.update(no=v["no"], itype="Tax Invoice", order=v["ref"] if v["ref"] != v["no"] else "")
        elif kind == "bill":
            d.update(no=v["ref"] or v["no"], ref=v["no"] if v["ref"] else "")
        else:
            d.update(no=v["no"], ref=v["ref"], reason=options("creditReason")[0], **({"back": 1} if any(l.get("item") for l in lines) else {}))
            del d["due"]
        docs = [d]
        if kind in ("creditnote", "vendorcredit"):
            give = self.gives(mine, on, whole, people)
            if give:
                d["alloc"] = give
                d["inv" if kind == "creditnote" else "bill"] = give[0]["to"]
        if cash:
            d["id"] = self.new_id(kind)
            pay = {"t": "receipt" if out else "payment", "no": v["no"], "date": on, "party": who.key, "amt": whole, "to" if out else "via": cash[0]["acc"], "mode": "Cash" if b.accounts[cash[0]["acc"]].type == "Cash" else "",
                   "alloc": [{"to": d["id"], "amt": whole}], "notes": "Paid at once"}
            docs.append(pay)
        return docs

    def cash_party(self, side: str, v: dict) -> Party:
        name = "Cash Customer" if side == "c" else "Cash Vendor"
        self.src["ledgers"].setdefault(name, {"under": "", "g": "", "open": "0", "bills": []})
        return self.party(name, side)

    def place(self, v: dict, who: Party) -> str:
        return (imports.state(v["pos"]) if v["pos"] else "") or (v["gstin"][:2] if re.match(r"\d\d", v["gstin"]) else "") or who.state

    def centre(self, cc: list, amt) -> str:
        names = {c[0] for c in cc}
        return self._cc(next(iter(names))) if len(names) == 1 else ""

    def _cc(self, name: str) -> str:
        return next((c for c in self.b.setting("cost_centres") or [] if c.lower() == name.lower()), "")

    def parts(self, r: dict, amt: Decimal) -> list[tuple[str, Decimal]]:
        """A line for each cost centre, when they explain the whole amount."""
        cc = [(self._cc(n), abs(D(x)) * (1 if amt > 0 else -1)) for n, x in r["cc"]]
        return cc if len(cc) > 1 and sum((x for _, x in cc), ZERO) == amt else [(cc[0][0] if len(cc) == 1 else "", amt)]

    def section(self, ledger: str) -> str:
        for m in re.findall(r"(?i)\b(19\d\s?[A-Z]{0,2}|39\d|10\d\d)\b", ledger):
            try:
                return imports.tds_code(m.replace(" ", ""))
            except BusinessRuleError:
                continue
        return ""

    def rates(self, on: dt.date) -> list[Decimal]:
        """The rates of that month, and those of the first day of the books: an old bill may come late."""
        k = on.replace(day=1)
        if k not in self.known:
            self.known[k] = sorted({D(x) for d in (on, self.start) for x in forms.gst_rates(d)})
        return self.known[k]

    def taxed(self, lines: list[dict], tax: dict, on: dt.date) -> list[dict]:
        """The rate of each line. Tally has the tax of the whole voucher; the rates of the items, of the names of the ledgers, or one rate for all must give it."""
        whole = tax["c"] + tax["s"] + tax["i"]
        if not whole and not tax["x"]:
            return [{**l, "gst": None} for l in lines]
        if tax["c"] != tax["s"] and abs(tax["c"] - tax["s"]) > 1 or tax["i"] and (tax["c"] or tax["s"]):
            raise Plain("CGST and SGST do not fit together.")
        net = [r2(D(l["qty"]) * D(l["rate"]) * (1 - D(l.get("disc")) / 100) - D(l.get("disc_rs"))) for l in lines]
        known = self.rates(on)
        near = lambda base: next((k for k in known if base and k and abs(r2(base * k / 100) - whole) <= 1), None)  # noqa: E731
        goods = [n for n, l in enumerate(lines) if l.get("item") or l.get("gst")]
        tries = [[l.get("gst") for l in lines]]
        for base in (range(len(lines)), goods, [n for n, l in enumerate(lines) if self.b.accounts[l["acc"]].key in ("sales", "purch", "cogs") or self.b.accounts[l["acc"]].type in ("Income", "Cost of Goods Sold")]):
            k = near(sum((net[n] for n in base), ZERO))
            if k:
                tries.append([k if n in base else None for n in range(len(lines))])
        for rates in tries:
            got = sum((r2(x * D(k) / 100) for x, k in zip(net, rates, strict=True) if k), ZERO)
            if any(rates) and abs(got - whole) <= 1:
                on_ = sum((x for x, k in zip(net, rates, strict=True) if k), ZERO)
                cess = r2(tax["x"] * 100 / on_) if tax["x"] and on_ else None
                return [{**l, "gst": k or None, **({"cess": cess} if cess and k else {})} for l, k in zip(lines, rates, strict=True)]
        raise Plain("The tax does not fit to a rate.")

    # ---- money

    def money(self, kind: str, v: dict, rows: list[dict], on: dt.date) -> list[dict]:
        b = self.b
        bank = [r for r in rows if r["acc"] and b.accounts[r["acc"]].type in ("Cash", "Bank", "Payment Clearing")]
        rest = [r for r in rows if r not in bank]
        head = {"date": on, "ref": v["ref"], "notes": v["text"]}
        if len(bank) == 2 and not rest and bank[0]["amt"] == -bank[1]["amt"]:
            to, from_ = sorted(bank, key=lambda r: -r["amt"])
            return [{"t": "transfer", **head, "from": from_["acc"], "to": to["acc"], "amt": to["amt"]}]
        if kind == "transfer" or len(bank) != 1:
            raise Plain("-" if not any(r["l"] in self.kind for r in rows) else "There is more than one bank or party in it.")
        s, money = 1 if kind == "receipt" else -1, bank[0]
        people, others = [r for r in rest if r["l"] in self.kind], [r for r in rest if r["l"] not in self.kind]
        if money["amt"] * s < 0:
            raise Plain("The money goes the other way.")
        if not people:
            if kind == "payment" and all(b.accounts[r["acc"]].type in ("Expense", "Cost of Goods Sold", "Other Expense") and r["amt"] > 0 for r in others):
                lines = [{"acc": r["acc"], "qty": 1, "rate": part, "gst": None, "desc": r["l"] if b.accounts[r["acc"]].name.lower() != r["l"].lower() else "", "cc": cc} for r in others for cc, part in self.parts(r, r["amt"])]
                return [{"t": "expense", **head, "no": v["no"], "via": money["acc"], "nogst": True, "round": False, "lines": lines}]
            raise Plain("-")  # a loan, capital, tax: a journal is the right paper for it
        if len({r["l"] for r in people}) > 1 or self.kind[people[0]["l"]] != ("c" if kind == "receipt" else "v"):
            raise Plain("There is more than one party, or money goes back to one.")
        n = people[0]["l"]
        gross = -s * sum((r["amt"] for r in people), ZERO)
        chg, tds, code = ZERO, ZERO, ""
        for r in others:
            if kind == "receipt" and r["acc"] == "bankchg" and r["amt"] > 0:
                chg += r["amt"]
            elif kind == "receipt" and r["acc"] == "tdsrec" and r["amt"] > 0:
                tds += r["amt"]
            elif kind == "payment" and r["acc"] == "tdspay" and r["amt"] < 0:
                tds, code = tds - r["amt"], self.section(r["l"])
            else:
                raise Plain(f"The ledger {r['l']} stands in it too.")
        who = self.party(n, self.kind[n])
        d = {"t": kind, **head, "no": v["no"], "party": who.key, "to" if kind == "receipt" else "via": money["acc"], "mode": "Cash" if b.accounts[money["acc"]].type == "Cash" else ""}
        give = self.gives(people, on, gross, people)
        if kind == "receipt":
            d["amt"] = gross - tds
            if chg:
                d["chg"] = chg
            if tds:
                big = next((g for g in give if g["amt"] > tds), None)
                if big is None:
                    raise Plain("TDS was deducted, and the invoice is not named.")
                big["amt"] -= tds
                big["tds"] = tds
        else:
            d["amt"] = gross
            if tds:
                if not code:
                    raise Plain("The section of the TDS cannot be seen in the name of the ledger.")
                d["tds"] = {"code": code, "amt": tds}
        d["alloc"] = give
        return [d]

    def gives(self, mine: list[dict], on: dt.date, whole: Decimal, people) -> list[dict]:
        """The bills named in the voucher, as far as they are still open."""
        out = {}
        for r in mine if people else ():
            for name, type_, amt in r["bills"]:
                x = self.refs.get((r["l"], name.lower()))
                if not x or type_.lower() != "agst ref" or x[2] > on:
                    continue
                amt = min(abs(D(amt)), x[1], whole)
                if amt > 0:
                    x[1] -= amt
                    whole -= amt
                    out[x[0]] = out.get(x[0], ZERO) + amt
        return [{"to": k, "amt": v} for k, v in out.items()]

    def settled(self, docs: list[dict], v: dict, rows: list[dict]):
        """Invoices and bills can be named by receipts and payments after them."""
        for d in docs:
            if d["t"] not in ("invoice", "bill"):
                continue
            a = calc(d)
            for r in rows:
                if r["l"] in self.kind:
                    names = [x[0] for x in r["bills"] if x[1].lower() in ("new ref", "agst ref")] or [v["no"]]
                    for name in names[:1]:
                        self.refs[(r["l"], name.lower())] = [d["id"], a.due, d["date"]]

    def journal(self, v: dict, rows: list[dict], on: dt.date) -> dict:
        lines = []
        for r in rows:
            who = self.party(r["l"], self.kind[r["l"]]) if r["l"] in self.kind else None
            for cc, x in self.parts(r, r["amt"]):
                name = self.b.accounts[r["acc"]].name if r["acc"] else ""
                lines.append({"acc": r["acc"] or ("ar" if self.kind[r["l"]] == "c" else "ap"), "party": who.key if who else None, "dr": max(x, ZERO), "cr": max(-x, ZERO), "desc": r["l"] if r["acc"] and name.lower() != r["l"].lower() else "", "cc": cc})
        no = v["no"] or store.next_number(self.b, "journal", on)
        if self.numbers[("journal", no.lower(), None)]:
            no = f"{v['type']} {no}"[:60]
        return {"t": "journal", "no": no, "date": on, "vt": v["base"] if v["base"] in tr.BASES else "Journal", "ref": v["ref"], "notes": v["text"], "lines": lines}

    def same(self, docs: list[dict], v: dict, rows: list[dict], kind: str) -> bool:
        """Whether the entries here are the voucher of Tally, ledger by ledger."""
        b, ours, theirs = self.b, Counter(), Counter()
        for d in docs:
            d.setdefault("id", self.new_id(d["t"]))
            for l in lines_of(b, d, calc(d), {}):
                p = l.acc in PARTY_ACCS and l.party
                if not (p and b.parties[l.party].name in ("Cash Customer", "Cash Vendor")):
                    ours[f"P:{b.parties[l.party].name.lower()}" if p else l.acc] += l.dr - l.cr
        for r in rows:
            theirs[f"P:{r['l'].lower()}" if r["l"] in self.kind else r["acc"]] += r["amt"]
        if kind in ("bill", "vendorcredit"):
            for g in v["goods"]:  # goods whose stock is counted stand in the stock, in Tally in the ledger of the purchase
                i = self.items.get(g["item"])
                if i and i.track and D(g["qty"]):
                    theirs[self.to[self.named.get(g["l"].lower(), g["l"])]] -= D(g["amt"])
                    theirs["stock"] += D(g["amt"])
        if kind == "vendorcredit":
            for k in (ours, theirs):
                k["stock"] += k.pop("cogs", ZERO)
        return {k: x for k, x in ours.items() if x} == {k: x for k, x in theirs.items() if x}

    # ---- the two trial balances

    def compare(self) -> tuple[list[dict], dt.date]:
        """Ledger by ledger. Ledgers that share an account here are compared together: purchases and stock, the tax ledgers, parties with both sides."""
        b = self.b
        dates = [day(v["date"]) for v in self.src["vouchers"] if v["date"] and not v["off"]]
        on = day(self.close["day"]) if self.close else max([*dates, self.last])
        theirs = {n: D(x["open"]) for n, x in self.src["ledgers"].items()}
        for v in self.src["vouchers"]:
            if v["base"] and not v["off"] and v["date"] and not sum((D(r["amt"]) for r in v["rows"]), ZERO) and self.start <= day(v["date"]) <= on:
                for r in v["rows"]:
                    theirs[self.named.get(r["l"].lower(), r["l"])] = theirs.get(self.named.get(r["l"].lower(), r["l"]), ZERO) + D(r["amt"])
        if self.close:
            said = {self.named.get(n.lower(), n): D(x) for n, x in self.close["by"].items()}
            for n in theirs:
                if n in said:
                    theirs[n] = said[n]
                elif n not in self.kind:
                    theirs[n] = ZERO
        got, people = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
        q = EntryLine.objects.filter(entry__book=b.book, entry__live=True, entry__date__lte=on).values("account_id", "party_id").annotate(v=Sum("debit") - Sum("credit"))
        for r in q:
            k = b.account_of[r["account_id"]].key
            if k in PARTY_ACCS and r["party_id"]:
                people[b.party_of[r["party_id"]].name.lower()] += r["v"]
            else:
                got[k] += r["v"]
        up = {}

        def root(x):
            while up.setdefault(x, x) != x:
                x = up[x]
            return x
        of = {}
        for n in theirs:
            if n in self.kind:
                continue
            v = self.to.get(n) or ""
            keys = [*TAX[v[4:]]] if v.startswith("tax:") else [v] if v in b.accounts else []
            of[n] = keys
            for k in keys:
                up[root(k)] = root(keys[0])
        if any(i.track for i in self.items.values()):  # Tally leaves goods in the purchases, here they wait in the stock until they are sold
            up[root("cogs")] = root("stock")
            for v in self.src["vouchers"]:
                for g in v["goods"] if v["base"] in ("Purchase", "Debit Note") and not v["off"] else ():
                    k = self.to.get(self.named.get(g["l"].lower(), g["l"]))
                    if k in b.accounts:
                        up[root(k)] = root("stock")
        sets = defaultdict(lambda: [[], set(), ZERO])
        for n, keys in of.items():
            x = sets[root(keys[0]) if keys else f"?{n}"]
            x[0].append(n)
            x[1] |= set(keys)
            x[2] += theirs[n]
        if self.stock and not any(self._is_stock(n) and D(x["open"]) for n, x in self.src["ledgers"].items()):
            x = sets[root("stock")]
            x[0].append("Opening stock of the items")
            x[2] += self.stock
        if self.gap and not self.close:
            x = sets[root("obo")]
            x[0].append("Difference in opening balances")
            x[2] -= self.gap
        for k in got:
            if got[k]:
                sets[root(k)][1].add(k)
        for k in list(sets):
            sets[k][1] |= {a for a in up if root(a) == k and a in b.accounts}
        rows = []
        for names, keys, v in sets.values():
            ours = sum((got[k] for k in keys), ZERO)
            if v or ours:
                rows.append({"t": " + ".join(names) or "-", "tally": v, "o": " + ".join(b.accounts[k].name for k in sorted(keys) if got[k]) or "-", "ours": ours})
        for n in self.kind:
            v, ours = theirs.get(n, ZERO), people.pop(n.lower(), ZERO)
            if v or ours:
                rows.append({"t": n, "tally": v, "o": "Customer" if self.kind[n] == "c" else "Vendor", "ours": ours})
        rows += [{"t": "-", "tally": ZERO, "o": n.title(), "ours": x} for n, x in people.items() if x]
        return rows, on

    def answer(self) -> dict:
        rows, on = self.compare()
        two = lambda v: [fm(v) if v > 0 else "", fm(-v) if v < 0 else ""]  # noqa: E731
        show = [{"t": r["t"], "o": r["o"], "a": two(r["tally"]), "b": two(r["ours"]), "gap": fm(r["ours"] - r["tally"]) if r["ours"] != r["tally"] else ""} for r in sorted(rows, key=lambda r: (r["ours"] == r["tally"], r["t"].lower()))]
        side = lambda k, s: fm(sum((max(s * r[k], ZERO) for r in rows), ZERO))  # noqa: E731
        sums = []
        for p in PARTS:
            n = Counter(r["state"] for r in self.rows if r["part"] == p)
            sums.append([p, sum(n.values()), n["ok"], n["check"], n["old"], n["bad"]])
        rank = {"bad": 0, "check": 1, "old": 2, "ok": 3}
        told = sorted(self.rows, key=lambda r: rank[r["state"]])
        return {"sums": sums, "rows": [{k: r[k] for k in ("part", "state", "text", "amt", "why")} for r in told[:SHOWN]], "more": max(0, len(told) - SHOWN), "notes": self.notes, "compare": show, "on": date(on), "foot": [side("tally", 1), side("tally", -1), side("ours", 1), side("ours", -1)],
                "equal": not any(r["gap"] for r in show), "ready": sum(1 for r in self.rows if r["state"] in ("ok", "check"))}


class Plain(Exception):
    """This voucher cannot be the paper it looks like: it comes over as a journal. "-": that is the right paper for it."""


__all__ = ["Account", "add", "check", "compared", "drop", "ledgers", "show", "take", "TY"]
