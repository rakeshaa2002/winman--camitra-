"""
Import from Excel and CSV (brief, C10 and K4): 1 Configure, 2 Map fields, 3 Preview. What can be imported, and its fields, stand in
official/more.json, section imports.

The preview is the import itself, done and taken back: every line goes through the same checks as the form of its page, and what
the preview says is what will happen. One import is one batch. It can be undone as long as nothing was built on it; entries are then
void and keep their numbers, nothing is deleted from the books.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import re
from collections import defaultdict
from decimal import Decimal

from django.core.serializers import serialize
from django.utils import timezone
from django.db import transaction
from django.db.models import ProtectedError

from apps.core.exceptions import BusinessRuleError

from . import forms, groups, out, save as saving, statement as st, stock, store
from .access import Access
from .books import HOLD, Books, day
from .forms import Ask, stop
from .lists import TY
from .models import Account, Allocation, Asset, BankMatch, Document, DocumentLine, EntryLine, ImportBatch, Item, Party, Reconciliation, Simple
from .spec import options, page as page_spec, spec
from .sums import D, ZERO, calc
from .text import date, fm, num

SAME = ["Skip", "Overwrite"]
SHOWN = 300  # lines shown in the preview
LEDGERS = {"opening", "tb"}  # kinds that ask for an account for each ledger of the file
MODELS = {"Party": Party, "Item": Item, "Account": Account, "Simple": Simple, "Asset": Asset}
YES = re.compile(r"^(y|yes|true|1|x|ja|on|billable|goods)$", re.I)


class Back(Exception):
    """Ends a preview: everything it did is taken back."""


NO_GSTIN = "The file has GST, but these books have no GSTIN. Enter the GSTIN in Settings, GST Settings first. Without it a paper loses its tax as soon as somebody changes it."


def kind(what: str) -> dict:
    z = spec("imports").get(what)
    if z is None:
        raise BusinessRuleError("There is no such import.", code="not_found", status_code=404)
    return z


def may(a: Access, z: dict, overwrite=False):
    page = {"opening": "journals", "tb": "journals"}.get(z["page"], z["page"])
    if not a.on(page):
        stop("This module is switched off for this client (Settings, Modules).")
    a.need(page, "c")
    if overwrite:
        a.need(page, "e")


PAYOUTS = b"\xef\xbb\xbfDate,Gross,Fee,GST on fee,TDS,Net payout,Settlement ID\r\n05-05-2026,10000.00,200.00,36.00,10.00,9754.00,ST-1001\r\n"


# ------------------------------------------------ 1. the file

def start(b: Books, a: Access, what: str) -> dict:
    z = kind(what)
    may(a, z)
    return {"what": what, "note": z.get("note") or "", "must": [f[0] for f in z["f"] if f[1]], "codes": st.CODES, "seps": st.SEPS, "same": SAME, "auto": any(f[0] == "Number" for f in z["f"]),
            "day": str(tb_day(b)) if z["page"] == "tb" else "", "last": [line(t) for t in ImportBatch.objects.filter(book=b.book, what=what, state__in=("done", "undone")).order_by("-id")[:5]]}


def tb_day(b: Books) -> dt.date:
    """The last day of the year that ended last, when it is in these books; else today."""
    end = store.year_of(b.today) - dt.timedelta(1)
    return end if end >= b.book.start else b.today


def line(t: ImportBatch) -> dict:
    n = t.data.get("result") or {}
    return {"id": t.pk, "at": date(timezone.localtime(t.created_at).date()), "file": t.file_name, "what": t.what, "said": n.get("said") or "", "state": "Undone" if t.state == "undone" else "Imported", "can": t.state == "done"}


def sample(what: str, kind_: str = "XLSX") -> bytes:
    z = kind(what)
    row = [_typed(f[2], f[4]) for f in z["f"]]
    notes = ["The first row holds the names of the columns. Columns with a star must be filled.", *([z["note"]] if z.get("note") else []), *[f"{f[0]}: {', '.join(options(f[2][2:])[:12])}" for f in z["f"] if f[2].startswith("l:")]]
    if kind_ == "CSV":
        import csv
        import io
        w = io.StringIO()
        csv.writer(w).writerows([[f[0] + "*" * f[1] for f in z["f"]], [f[4] for f in z["f"]], *[[m.get(f[0], "") for f in z["f"]] for m in z.get("more") or []]])
        return b"\xef\xbb\xbf" + w.getvalue().encode()
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter
    import io
    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\\/*?:\[\]]", " ", what)[:31]
    ws.append([f[0] + "*" * f[1] for f in z["f"]])
    ws.append(row)
    for more in z.get("more") or []:
        ws.append([_typed(f[2], more.get(f[0], "")) for f in z["f"]])
    for n, f in enumerate(z["f"], 1):
        ws.cell(1, n).font = Font(bold=bool(f[1]))
        ws.column_dimensions[get_column_letter(n)].width = max(12, len(f[0]) + 3)
        if f[2] == "d":
            ws.cell(2, n).number_format = "dd-mm-yyyy"
    ws.freeze_panes = "A2"
    help_ = wb.create_sheet("Help")
    help_.column_dimensions["A"].width = 120
    for x in notes:
        help_.append([x])
    f = io.BytesIO()
    wb.save(f)
    return f.getvalue()


def _typed(kind_: str, text: str):
    if text and kind_ == "d":
        return st.read_day(text)
    return float(text) if text and kind_ in ("n", "m", "x") and re.fullmatch(r"-?[\d.]+", text) else text


def _plain(t) -> str:
    return st.plain(str(t).replace("*", ""))


def read(b: Books, a: Access, what: str, file, q: dict) -> dict:
    z = kind(what)
    may(a, z)
    if file is None:
        stop("Choose the file", "file")
    if file.size > st.MOST:
        stop("The file is larger than 5 MB. Split it.", "file")
    data = file.read()
    if data[:4] == b"%PDF" or not re.search(r"\.(csv|tsv|txt|xls|xlsx)$", file.name, re.I):
        stop("This kind of file is not taken. Possible: XLSX, XLS, CSV, TSV.", "file")
    rows = st.read(data, file.name, str(q.get("password") or ""), str(q.get("code") or ""), str(q.get("sep") or ""))
    n = heading(z, rows)
    head = [str(c).strip() or f"Column {i + 1}" for i, c in enumerate(rows[n])]
    head += [f"Column {i + 1}" for i in range(len(head), max(len(r) for r in rows))]
    body = [[i + 1, [*r, *[""] * (len(head) - len(r))]] for i, r in enumerate(rows) if i > n]
    if not body:
        stop("The file has a heading and no lines", "file")
    kept = ((b.setting("import_maps") or {}).get(what)) or {}
    at, have = guess(z, head), {_plain(h): i for i, h in enumerate(head)}
    fits = bool(kept) and all(_plain(h) in have for h in kept["at"].values() if h)
    if fits:
        at = {f[0]: have.get(_plain(kept["at"].get(f[0]) or ""), -1) for f in z["f"]}
    ImportBatch.objects.filter(book=b.book, what=what, state="open", created_by=a.user).delete()
    sha = hashlib.sha256(data).hexdigest()
    t = ImportBatch.objects.create(book=b.book, created_by=a.user, what=what, file_name=file.name[:300], sha256=sha, data={"head": head, "body": body, "same": q.get("same") if q.get("same") in SAME else SAME[0], "auto": bool(q.get("auto")), "day": str(q.get("day") or (title_day(rows[:n]) or tb_day(b) if z["page"] == "tb" else ""))})
    return {"batch": t.pk, "file": t.file_name, "n": len(body), "head": head, "first": body[0][1], "at": at, "fields": [[f[0], bool(f[1])] for f in z["f"]], "how": kept.get("how") or st.DATES[0], "dec": kept.get("dec") or st.DECIMALS[0], "dates": st.DATES, "decimals": st.DECIMALS, "day": t.data["day"],
            "kept": fits, "again": ImportBatch.objects.filter(book=b.book, what=what, sha256=sha, state="done").exists()}


def title_day(rows: list[list[str]]) -> dt.date | None:
    """The last date in the lines above the heading: "1-Apr-2025 to 31-Mar-2026", "as on 31.03.2026"."""
    text = " ".join(str(c) for r in rows for c in r)
    got = [st.read_day(m) for m in re.findall(r"\d{1,2}[-/. ]+(?:\d{1,2}|[A-Za-z]{3,9})[-/., ]+\d{2,4}|\d{4}-\d{2}-\d{2}", text)]
    return max((d for d in got if d), default=None)


def heading(z: dict, rows: list[list[str]]) -> int:
    """The row with the names of the columns: the one that most fields find themselves in."""
    best = (0, 0)
    for n, r in enumerate(rows[:40]):
        hits = sum(1 for i in guess(z, r).values() if i >= 0) if sum(1 for c in r if str(c).strip()) > 1 or len(z["f"]) == 1 else 0
        if hits > best[0]:
            best = (hits, n)
    return best[1]


def guess(z: dict, head: list[str]) -> dict[str, int]:
    """First the columns with exactly the name of a field, then those that look like it."""
    names, at, used = [_plain(h) for h in head], {}, set()
    for f in z["f"]:
        i = next((i for i, h in enumerate(names) if h and h == _plain(f[0]) and i not in used), -1)
        at[f[0]] = i
        used |= {i} - {-1}
    for f in sorted(z["f"], key=lambda f: -f[1]):
        if at[f[0]] < 0 and f[3]:
            i = next((i for i, h in enumerate(names) if h and i not in used and re.search(f[3], h)), -1)
            at[f[0]] = i
            used |= {i} - {-1}
    return {f[0]: at[f[0]] for f in z["f"]}


# ------------------------------------------------ 2. and 3. the lines

def batch(b: Books, what: str, key) -> ImportBatch:
    t = ImportBatch.objects.filter(book=b.book, what=what, pk=key if str(key).isdigit() else 0, state="open").first()
    if t is None:
        raise BusinessRuleError("This import is finished or was started again. Choose the file once more.", code="not_found", status_code=404)
    return t


def size(b: Books, what: str, v: dict) -> int:
    """How many lines there are to work through."""
    return len(batch(b, what, v.get("batch")).data["body"])


def size_of_undo(b: Books, key) -> int:
    t = ImportBatch.objects.filter(book=b.book, pk=key if str(key).isdigit() else 0).first()
    made = (t.data.get("made") or {}) if t else {}
    return sum(len(made.get(k) or []) for k in ("docs", "new", "was", "docwas"))


def choices(z: dict, t: ImportBatch, v: dict) -> dict:
    n = len(t.data["head"])
    at = {f[0]: int(i) if str(i := (v.get("at") or {}).get(f[0], -1)).lstrip("-").isdigit() and int(i) < n else -1 for f in z["f"]}
    for f in z["f"]:
        if f[1] and at[f[0]] < 0:
            stop(f"Choose the column for {f[0]}", f[0])
    if z["page"] in LEDGERS and at["Debit"] < 0 and at["Credit"] < 0:
        stop("Choose the column for Debit or for Credit", "Debit")
    return {"at": at, "how": v.get("how") if v.get("how") in st.DATES else st.DATES[0], "dec": v.get("dec") if v.get("dec") in st.DECIMALS else st.DECIMALS[0]}


def preview(b: Books, a: Access, what: str, v: dict) -> dict:
    z, t = kind(what), batch(b, what, v.get("batch"))
    c = choices(z, t, v)
    maps = v.get("maps") or {}
    t.data = {**t.data, **c, "maps": maps, **({"day": str(v["day"])} if v.get("day") else {}), **({"same": v["same"]} if v.get("same") in SAME else {})}
    t.save()
    if v.get("keep"):
        b.book.settings = {**b.book.settings, "import_maps": {**(b.setting("import_maps") or {}), what: {"at": {f: t.data["head"][i] if i >= 0 else "" for f, i in c["at"].items()}, "how": c["how"], "dec": c["dec"]}}}
        b.book.save()
    try:
        with transaction.atomic():
            run = Run(b, a, t, z, ok=None)
            run.go()
            raise Back
    except Back:
        pass
    # the books in memory hold what was taken back, so nobody may use them after this
    rows, n = run.rows, defaultdict(int)
    for r in rows:
        n[r["state"]] += 1
    bad = [r for r in rows if r["state"] == "bad"]
    t.data = {**t.data, "bad": [[r["lines"], r["why"]] for r in bad]}
    t.save()
    show = [*bad, *(r for r in rows if r["state"] == "check"), *(r for r in rows if r["state"] not in ("bad", "check"))][:SHOWN]
    return {"ready": n["ok"] + n["check"], "check": n["check"], "old": n["old"], "bad": n["bad"], "notes": run.notes, "more": max(0, len(rows) - SHOWN), "maps": run.maps, "mapOpts": run.map_options() if run.maps else [],
            "rows": [{"n": ", ".join(map(str, r["lines"][:4])) + (" ..." if len(r["lines"]) > 4 else ""), "state": r["state"], "text": r["text"], "amt": r["amt"], "why": r["why"]} for r in sorted(show, key=lambda r: (r["state"] != "bad", r["lines"][0]))]}


def take(b: Books, a: Access, what: str, v: dict, ok: list[str]) -> dict:
    z, t = kind(what), batch(b, what, v.get("batch"))
    may(a, z, t.data["same"] == SAME[1])
    if "at" not in t.data:
        stop("Look at the preview first")
    run = Run(b, a, t, z, ok=ok)
    run.go()
    n = sum(1 for r in run.rows if r["state"] in ("ok", "check"))
    if not n:
        stop("There is no line to import")
    return finish(b, t, run.made, f"{n} of {len(run.rows)} {'records' if len(run.rows) > 1 else 'record'}", what)


def finish(b: Books, t: ImportBatch, made: dict, said: str, what: str) -> dict:
    t.state = "done"
    t.data = {"result": {"said": said}, "made": made, "bad": t.data.get("bad") or []}
    t.save()
    store.log(b, "import", f"Import {what}: {said} from {t.file_name}", "settings", number=str(t.pk))
    store.bump(b)
    return {"toast": f"{said} imported", "batch": t.pk, "left": len(t.data["bad"])}


def errors(b: Books, a: Access, what: str, key) -> bytes:
    """The lines that were not taken, with the reason, in the columns of the file: to repair and import again."""
    may(a, kind(what))
    t = ImportBatch.objects.filter(book=b.book, what=what, pk=key if str(key).isdigit() else 0).first()
    if t is None or not t.data.get("bad") or "body" not in t.data:
        stop("There are no lines with errors")
    by = {n: r for n, r in t.data["body"]}
    return out.file([out.Sheet("Lines with errors", [f"{what}, {t.file_name}"], [("Line", True), ("Reason", False), *[(h, False) for h in t.data["head"]]],
                               [out.Line([str(n), why, *by[n]]) for lines, why in t.data["bad"] for n in lines if n in by])], "XLSX", who=a.user.get_full_name() or a.user.username)


class Run:
    """One pass over the lines. ok None: a preview, every question is only noted."""

    def __init__(self, b: Books, a: Access, t: ImportBatch, z: dict, ok: list[str] | None):
        self.b, self.a, self.t, self.z, self.ok, self.page = b, a, t, z, ok, z["page"]
        self.kinds = {f[0]: f[2] for f in z["f"]}
        self.at, self.how, self.dec = t.data["at"], t.data["how"], t.data["dec"]
        self.over, self.auto = t.data["same"] == SAME[1], bool(t.data.get("auto"))
        self.rows, self.notes, self.hold, self.maps = [], [], [], []
        self.made = {"new": [], "docs": [], "was": [], "docwas": []}
        self.starts, self.names, self.used = {}, {}, defaultdict(lambda: ZERO)
        b.quiet = True

    # ---- reading

    def has(self, label: str) -> bool:
        return self.at.get(label, -1) >= 0

    def get(self, r, label: str):
        """The value of a field of a line, in the form the page wants it. None: empty."""
        i = self.at.get(label, -1)
        text = str(r[1][i]).strip() if 0 <= i < len(r[1]) else ""
        if not text:
            return None
        k = self.kinds[label]
        if k == "t":
            return text
        if k in ("m", "n"):
            n = st.amount(text, self.dec)
            if n is None:
                stop(f"{label}: '{text[:40]}' is no number")
            return n
        if k == "d":
            on = st.read_day(text, self.how)
            if on is None:
                stop(f"{label}: '{text[:40]}' is no date")
            return on
        if k == "y":
            return bool(YES.match(text))
        if k == "x":
            n = st.amount(re.sub(r"(?i)gst|igst|%|@", "", text), self.dec)
            if n is None:
                if re.search(r"(?i)exempt|nil|none|no tax|non", text):
                    return None
                stop(f"{label}: '{text[:40]}' is no tax rate")
            n = n * 100 if ZERO < n < 1 and "%" not in text and "." in text and n * 100 in {D(x) for x in forms.gst_rates(self.b.today)} else n  # Excel keeps 18% as 0.18
            return n
        if k == "s":
            got = state(text)
            if not got:
                stop(f"{label}: '{text[:40]}' is no state")
            return got
        if k == "u":
            return unit(text)
        if k in ("c", "v"):
            return self.party(text, k, label)
        if k == "i":
            return self.item(text)
        if k == "a":
            return self.account(text, label)
        if k.startswith("l:"):
            return choice(k[2:], text, label)
        return text

    def _by(self, what: str) -> dict:
        """Names in small letters -> record; read once and kept up to date."""
        src = {"c": self.b.parties, "v": self.b.parties, "i": self.b.items, "a": self.b.accounts}[what]
        have, n = self.names.get(what, ({}, -1))
        if n != len(src):
            have = {}
            for x in src.values():
                if what in "cv" and x.kind != what:
                    continue
                for name in (x.name, getattr(x, "gstin", ""), getattr(x, "sku", ""), getattr(x, "code", ""), getattr(x, "company", "")):
                    if name:
                        have.setdefault(" ".join(name.lower().split()), x)
            self.names[what] = have, len(src)
        return self.names[what][0]

    def party(self, text: str, k: str, label="") -> str:
        x = self._by(k).get(" ".join(text.lower().split()))
        if x is None:
            stop(f"The {'customer' if k == 'c' else 'vendor'} {text[:80]} is not there. Import the {'customers' if k == 'c' else 'vendors'} first.")
        return x.key

    def item(self, text: str) -> str:
        x = self._by("i").get(" ".join(text.lower().split()))
        if x is None:
            stop(f"The item {text[:80]} is not there. Import the items first.")
        return x.key

    def account(self, text: str, label="Account") -> str:
        x = self._by("a").get(" ".join(text.lower().split()))
        if x is None:
            stop(f"{label}: the account {text[:80]} is not in the chart of accounts")
        return x.key

    # ---- the way through

    def start(self, page: str) -> dict:
        if page not in self.starts:
            self.starts[page] = forms.start(self.b, self.a, page, {})
        return copy.deepcopy(self.starts[page])

    def groups(self):
        """Lines that belong together: the same number, and the lines without number and date that follow them."""
        key, body = self.z.get("key"), self.t.data["body"]
        many = self.page in ("itemgroups", "composite", "transfers", "pricelists", "budgets", "adjust") or self.page in TY and self.page not in ("expenses", "recexpenses", "boe")
        out_, where = [], {}
        who = "Vendor Name" if self.page in ("bills", "vendorcredits") else ""
        for n, r in body:
            if not any(str(c).strip() for c in r):
                continue
            g = lambda f: str(r[self.at[f]]).strip().lower() if self.has(f) else ""  # noqa: B023, E731
            if many and key:
                k = g(key)
                if not k and out_ and not (self.has("Date") and g("Date")):
                    out_[-1].append([n, r])
                    continue
                if k:
                    k = (k, g(who) if who else "")
                    if k in where or (who and not k[1] and where.get((k[0], None))):
                        (where.get(k) or where[(k[0], None)]).append([n, r])
                        continue
                    unit = [[n, r]]
                    where[k] = where[(k[0], None)] = unit
                    out_.append(unit)
                    continue
            out_.append([[n, r]])
        return out_

    def go(self):
        b = self.b
        if self.page in TY and any("tax" in f.lower() and "%" in f and self.has(f) for f in self.at) and not b.book.org.get("gstin"):
            self.notes.append(["bad", NO_GSTIN])
        if self.page in LEDGERS:
            from . import importbal
            importbal.go(self)
        else:
            do = {"Contact Persons": self._person, "Project Tasks": self._task}.get(self.t.what) or self._document if self.page in TY or self.t.what in ("Contact Persons", "Project Tasks") else self._master
            units = self.groups()
            if self.page == "coa" and self.has("Parent Account"):  # a parent before its children
                units = self._parents_first(units)
            for i, u in enumerate(units):
                b.tell("Checking every line", i, len(units))
                self.one(u, do)
            self._put()
        b.quiet = False
        b.load()
        store.post_opening(b)

    def one(self, unit, do):
        b, lines, oks = self.b, [n for n, _ in unit], list(self.ok or [])
        sizes, held = [len(d) for d in (b.parties, b.items, b.accounts)], len(self.hold)
        used, made = dict(self.used), {k: len(v) for k, v in self.made.items()}
        row = {"lines": lines, "state": "ok", "text": "", "amt": "", "why": ""}
        says = []
        for _ in range(8):
            try:
                with transaction.atomic():
                    row.update(do(unit) or {})
                break
            except Ask as e:
                self._forget(sizes, held, used, made)
                x = e.answer
                if x.get("ask") == "why":
                    self.why = f"Imported again from {self.t.file_name}"
                    continue
                if not x.get("code") or x["code"] in oks:
                    row.update(state="bad", why=x.get("text") or x["title"])
                    break
                oks.append(x["code"])
                says.append(x["title"] + (": " + x["text"].split("\n")[0] if x.get("text") else ""))
                self.oks = oks
            except BusinessRuleError as e:
                self._forget(sizes, held, used, made)
                row.update(state="bad", why=str(e.detail if hasattr(e, "detail") else e))
                break
        self.oks, self.why = [], ""
        if says and row["state"] == "ok":
            row.update(state="check", why=" ".join(says))
        self.rows.append(row)

    oks: list = []
    why = ""

    def _forget(self, sizes, held, used, made):
        """What a refused line left behind in memory."""
        b = self.b
        for (mine, by), n in zip(((b.parties, b.party_of), (b.items, b.item_of), (b.accounts, b.account_of)), sizes, strict=True):
            while len(mine) > n:
                _, x = mine.popitem()
                by.pop(x.pk, None)
        del self.hold[held:]
        self.used.clear()
        self.used.update(used)
        for k, n in made.items():
            del self.made[k][n:]

    def _put(self):
        for doc in store.put_many(self.b, self.hold):
            self.made["docs"].append([doc.key, doc.version])
        self.hold = []

    # ---- masters

    def _save(self, s: dict, old=None) -> dict:
        b = self.b
        if old is not None:
            self.made["was"].append([type(old).__name__, old.pk, json.loads(serialize("json", [old]))[0]["fields"]])
        forms_s = s
        saving.need(b, self.a, forms_s, False)
        got = saving._master(b, self.a, forms_s, "Save", [*(self.ok or []), *self.oks])
        x = forms.record(b, s["page"], got["key"])
        if old is None:
            self.made["new"].append([type(x).__name__, x.pk, x.name])
            if s["page"] in ("itemgroups", "composite"):  # they bring items with them
                self.made["new"] += [["Item", i.pk, i.name] for i in groups.items_of(b, x)]
        return {"text": x.name}

    def _again(self, name: str, old) -> dict | None:
        """What is there already: skipped, or None when it is to be written over."""
        if old is not None and not self.over:
            return {"state": "old", "text": name, "why": "Is there already"}
        return None

    def _parents_first(self, units):
        names, done, out_, left = {x.name.lower() for x in self.b.accounts.values()}, set(), [], list(units)
        while left:
            go = [u for u in left if not (p := str(u[0][1][self.at["Parent Account"]]).strip().lower()) or p in names or p in done]
            if not go:
                return out_ + left
            done |= {str(u[0][1][self.at["Account Name"]]).strip().lower() for u in go}
            out_ += go
            left = [u for u in left if u not in go]
        return out_

    def _master(self, unit) -> dict:
        b, page, r = self.b, self.page, unit[0]
        g = lambda label: self.get(r, label) if self.has(label) else None  # noqa: E731
        must(self, unit)
        name = g(self.z["key"]) if self.z.get("key") else None
        old = None
        if page in ("customers", "vendors"):
            old = next((p for p in b.parties.values() if p.kind == page[0] and p.name.lower() == name.lower()), None)
        elif page == "items":
            old = next((i for i in b.items.values() if i.name.lower() == name.lower()), None)
        elif page == "coa":
            old = next((x for x in b.accounts.values() if x.name.lower() == name.lower()), None)
        elif page == "assets":
            no = g("Fixed Asset #")
            old = Asset.objects.filter(book=b.book, **({"number": no} if no else {"name": name, "date": g("Depreciation Start Date") or g("Purchase Date"), "cost": g("Purchase Price")})).first()
        elif page == "timesheet":
            pass
        elif name:
            old = Simple.objects.filter(book=b.book, page=page, name__iexact=str(name)).first() if page != "transfers" else next((x for x in Simple.objects.filter(book=b.book, page=page) if (x.data.get("v") or {}).get("Transfer Order#") == name or x.data.get("Transfer Order#") == name), None)
        if old is not None and getattr(old, "active", True) is False and self._was_undone(old):
            old.active = True  # an import that was undone comes again
            old.save()
            self.made["new"].append([type(old).__name__, old.pk, old.name])
            s = forms.start(b, self.a, page, {"key": old.key})
            FILL.get(page, _fill_simple)(self, s, unit)
            return {**self._save_again(s), "text": old.name}
        skip = self._again(str(name or ""), old)
        if skip:
            return skip
        s = forms.start(b, self.a, page, {"key": old.key}) if old is not None else self.start(page)
        FILL.get(page, _fill_simple)(self, s, unit)
        if page == "timesheet":
            v = s["v"]
            mins = saving._minutes(v.get("Time Spent"))
            same = [x for x in Simple.objects.filter(book=b.book, page=page, date=day(v["Date"])) if (x.data.get("Project"), x.data.get("Task"), x.data.get("User"), x.data.get("Notes") or "") == (v.get("Project Name"), v.get("Task Name"), v.get("User"), v.get("Notes") or "") and saving._minutes(x.data.get("Time")) == mins]
            if same and same[0].pk not in {n[1] for n in self.made["new"]}:
                return {"state": "old", "text": f"{v['Task Name']}, {date(day(v['Date']))}", "why": "Is there already"}
        if page == "transfers" and old is None:
            v, rows = s["v"], [[x[0], D(x[2])] for x in s["g"]["Items"]]
            new = {n[1] for n in self.made["new"]}
            for x in Simple.objects.filter(book=b.book, page=page, date=day(v["Date"])):
                w = x.data.get("v") or {}
                if x.pk not in new and [[i, D(q)] for i, q in x.data.get("items") or []] == rows and (w.get("From Godown"), w.get("To Godown")) == (v["From Godown"], v["To Godown"]):
                    return {"state": "old", "text": x.name, "why": "Is there already"}
        return self._save(s, old)

    def _was_undone(self, x) -> bool:
        return x.pk in {n[1] for t in ImportBatch.objects.filter(book=self.b.book, state="undone") for n in (t.data.get("made") or {}).get("new", []) if n[0] == type(x).__name__}

    def _save_again(self, s) -> dict:
        saving.need(self.b, self.a, s, False)
        saving._master(self.b, self.a, s, "Save", [*(self.ok or []), *self.oks])
        return {}

    def _person(self, unit) -> dict:
        r = unit[0]
        must(self, unit)
        name = self.get(r, "Customer or Vendor")
        k = " ".join(name.lower().split())
        x = self._by("c").get(k) or self._by("v").get(k)
        if x is None:
            stop(f"{name}: there is no such customer or vendor")
        page = {"c": "customers", "v": "vendors"}[x.kind]
        self.a.need(page, "e")
        s = forms.start(self.b, self.a, page, {"key": x.key})
        f = next(f for tab in range(len(page_spec(page).get("tabsForm") or [1])) for f in forms.fields_of(page, tab) if f["l"].startswith("Salutation"))
        rows = s["g"].setdefault(forms.grid_key(f), [])
        new = [str(self.get(r, l) or "") if self.has(l) else "" for l in ("Salutation", "First Name", "Last Name", "Email Address", "Work Phone", "Mobile")]
        if any([c.lower() for c in row[1:4]] == [c.lower() for c in new[1:4]] for row in rows):
            return {"state": "old", "text": f"{new[1]} {new[2]}, {x.name}", "why": "Is there already"}
        rows.append(new)
        self._save(s, x)
        return {"text": f"{new[1]} {new[2]}, {x.name}"}

    def _task(self, unit) -> dict:
        r = unit[0]
        must(self, unit)
        name, task = self.get(r, "Project Name"), self.get(r, "Task Name")
        x = Simple.objects.filter(book=self.b.book, page="projects", name__iexact=name).first()
        if x is None:
            stop(f"The project {name} is not there. Import the projects first.")
        s = forms.start(self.b, self.a, "projects", {"key": x.key})
        f = next(f for f in _all_fields("projects") if f["l"].startswith("Task Name"))
        rows = s["g"].setdefault(forms.grid_key(f), [])
        if any(row[0].lower() == task.lower() for row in rows):
            return {"state": "old", "text": f"{task}, {x.name}", "why": "Is there already"}
        g = lambda l: self.get(r, l) if self.has(l) else None  # noqa: E731
        rows.append([task, g("Description") or "", num(g("Rate Per Hour") or 0), num(g("Budget Hours") or 0), g("Billable") in (None, True)])
        self._save(s, x)
        return {"text": f"{task}, {x.name}"}

    # ---- papers and entries

    def _document(self, unit) -> dict:
        from .importdocs import fill
        b, page, r = self.b, self.page, unit[0]
        must(self, unit)
        s, draft, said = fill(self, unit)
        v, nl, dl = s["v"], forms.number_label(page), forms.date_label(page)
        no = "" if self.auto else str((self.get(r, self.z["key"]) if self.z.get("key") and self.has(self.z["key"]) else None) or "").strip()
        if no and nl and page not in ("recinvoices", "recbills", "recexpenses"):
            v[nl], s["own_no"] = no, 1
        old = self.before(page, no, s)
        if old is not None:
            skip = self._again(no or said, old)
            if skip:
                return skip
            self.made["docwas"].append([old.key, json.loads(json.dumps(b.as_dict(old), default=str))])
            s["key"] = old.key
            s["x"]["version"] = old.version
        saving.need(b, self.a, s, draft)
        oks = [*(self.ok or []), *self.oks]
        on = day(v.get(dl)) or b.today
        if not draft and page not in saving.NO_ENTRY:
            store.must_be_open(b, TY[page], on)
        if old is not None:
            forms.check_open(b, page, old)
            b.quiet = False
            try:
                saving.save(b, self.a, s, "Save as Draft" if draft else "Save", oks, self.why or f"Imported again from {self.t.file_name}")
            finally:
                b.quiet = True
            self.made["docwas"][-1].append(b.document(old.key).version)
            return {"text": said or no, "amt": fm(b.document(old.key).total)}
        if page in saving.MONEY_PAGES:
            d = saving._money(b, self.a, s, draft, oks, None)
            for x in d["alloc"]:
                to = b.document(x["to"])
                self.used[x["to"]] += D(x["amt"]) + D(x.get("tds"))
                from .books import balance
                if self.used[x["to"]] > balance(to):
                    stop(f"More than the amount due for {to.number}: {fm(balance(to))}")
        elif page == "journals":
            d = saving._journal(b, s, draft)
        elif page == "adjust":
            d = self._adjust(unit, s)
        elif page == "boe":
            d = saving._boe(b, s, draft)
        else:
            d = saving._document(b, self.a, s, draft, oks, None)
        told = self._total(r, d) if self.has("Total") else ""
        saving._store(b, self.a, s, d, None, draft, "", "Save", oks, hold=self.hold)
        d = self.hold[-1]
        from .books import total
        amt = total(d, calc(d))
        if not no and page not in ("recinvoices", "recbills", "recexpenses") and self._twice(d, amt):
            self.hold.pop()
            return {"state": "old", "text": said, "amt": fm(amt), "why": "An entry with the same date, name, amount and notes is there already"}
        return {"text": " ".join(x for x in (d.get("no") or v.get("Profile Name") or "", said) if x), "amt": fm(amt), **({"state": "check", "why": told} if told else {})}

    def before(self, page, no, s) -> Document | None:
        """The same document from before this import."""
        if page in ("recinvoices", "recbills", "recexpenses"):
            return Document.objects.filter(book=self.b.book, kind=TY[page], data__profile__iexact=s["v"]["Profile Name"]).exclude(status="Void").first()
        if not no:
            return None
        q = Document.objects.filter(book=self.b.book, kind=TY[page], number__iexact=no).exclude(data__has_key="undone")
        if page in ("bills", "vendorcredits"):
            q = q.filter(party=self.b.parties.get(s["v"].get(forms.party_label(page)))).exclude(status="Void")
        return q.first()

    def _twice(self, d, amt) -> bool:
        """An entry without a number of its own that was there before this import. Two equal lines in one file are two entries."""
        kind = d["t"]
        if kind not in self.names:
            self.names[kind] = {(x.date, x.total, x.party_id, x.data.get("ref") or "", x.data.get("notes") or "", x.data.get("via") or "", tuple(sorted(l.account_id for l in x.lines.all() if l.account_id)) if kind == "expense" else ())
                                for x in Document.objects.filter(book=self.b.book, kind=kind).exclude(status="Void").prefetch_related("lines")}
        party = self.b.parties.get(d.get("party") or "")
        return (day(d["date"]), amt, party.pk if party else None, d.get("ref") or "", d.get("notes") or "", d.get("via") or "",
                tuple(sorted(self.b.accounts[l["acc"]].pk for l in d["lines"] if l.get("acc"))) if kind == "expense" else ()) in self.names[kind]

    def _total(self, r, d) -> str:
        """The total of the file against ours. A difference of the rounding is taken over."""
        said = self.get(r, "Total")
        if said is None or calc(d).total == abs(said):
            return ""
        was = d.get("round")
        d["round"] = False
        if calc(d).total == abs(said):
            return ""
        if was is None:
            d.pop("round")
        else:
            d["round"] = was
        return f"The total in the file is {fm(abs(said))}, here it is {fm(calc(d).total)}"

    def _adjust(self, unit, s) -> dict:
        """Quantities and values that are added or taken away, as the file says them."""
        v, have, lines = s["v"], stock.on_hand(self.b), []
        value = self.has("Value Adjusted") and any(self.get(r, "Value Adjusted") for r in unit)
        for r in unit:
            i = self.b.items[self.get(r, "Item")]
            q, w = (self.get(r, "Quantity Adjusted") or ZERO) if self.has("Quantity Adjusted") else ZERO, (self.get(r, "Value Adjusted") or ZERO) if self.has("Value Adjusted") else ZERO
            there = have.get(i.pk, (ZERO, ZERO))[0] + self.used[f"qty {i.key}"]
            if value and not w or not value and not q:
                stop(f"{i.name}: there is no {'value' if value else 'quantity'} to adjust")
            if not value and there + q < 0:
                stop(f"{i.name}: only {num(there)} are there")
            self.used[f"qty {i.key}"] += q
            rate = (self.get(r, "Cost Price") if self.has("Cost Price") else None) or i.cost
            lines.append({"item": i.key, "qty": ZERO, "value": w, "rate": ZERO} if value else {"item": i.key, "qty": q, "rate": rate})
        return {"t": "adjust", "no": v.get("Reference Number") or "", "date": v["Date"], "mode": "Value Adjustment" if value else "Quantity Adjustment", "reason": v.get("Reason"), "acc": v.get("Account") or "cogs", "notes": v.get("Description") or "", "lines": lines}


def _all_fields(page: str) -> list[dict]:
    return [f for tab in range(len(page_spec(page).get("tabsForm") or [1])) for f in forms.fields_of(page, tab)]


def must(run: Run, unit):
    """The starred fields of the first line, and the line itself."""
    gaps = [f[0] for f in run.z["f"] if f[1] and run.get(unit[0], f[0]) in (None, "") and not (f[2] == "m" and str(unit[0][1][run.at[f[0]]]).strip() in ("0", "0.00"))]
    if gaps:
        stop("Empty: " + ", ".join(gaps))


def unit(text: str) -> str:
    return next((u for u in options("unit") if u.split(" ")[0].lower() in (text.lower(), text.lower().rstrip("s.")) or text.lower() == u.split(" - ")[-1].lower()), text.upper())


def state(text: str) -> str:
    t = text.lower().strip()
    for s in options("state"):
        if s[5:].lower() == t or s.lower() == t or re.fullmatch(rf"0?{int(s[:2])}", t) or re.match(rf"{s[:2]}\s*[-:. ]", t):
            return s[:2]
    same = lambda x: re.sub(r"[^a-z]", "", x.lower().replace("&", "and"))  # noqa: E731
    return next((s[:2] for s in options("state") if same(s[5:]) == same(t)), "")


def choice(name: str, text: str, label: str) -> str:
    """An entry of a dropdown list: the same, or the only one that begins with it or holds it."""
    have, t = options(name), " ".join(text.lower().split())
    for test in (lambda o: o.lower() == t, lambda o: o.lower().startswith(t), lambda o: t in o.lower(), lambda o: len(o) > 3 and o.lower() in t):
        got = [o for o in have if test(o)]
        if len(got) == 1 or got and test(got[0]) and got[0].lower() == t:
            return got[0]
    stop(f"{label}: '{text[:40]}' is not in the list. Possible: {', '.join(have[:8])}{' ...' if len(have) > 8 else ''}")


# ------------------------------------------------ the masters, field by field

def _put_all(run: Run, s: dict, r, leave=()):
    """Every field of the file that has the name of a field of the form."""
    for f in run.z["f"]:
        label = f[0]
        if label in leave or not run.has(label):
            continue
        x = run.get(r, label)
        if x is None:
            continue  # an empty cell does not take away what is there, nor what the form starts with
        s["v"][label] = num(x) if isinstance(x, Decimal) else str(x) if isinstance(x, dt.date) else x


def _fill_party(run: Run, s: dict, unit):
    b, r, v = run.b, unit[0], s["v"]
    _put_all(run, s, r, ("Opening Balance", "TDS Section", "Remarks"))
    g = lambda l: run.get(r, l) if run.has(l) else None  # noqa: E731
    place = "Place of Supply" if run.page == "customers" else "Source of Supply"
    gst = re.sub(r"\s", "", str(v.get("GSTIN") or "")).upper()
    v["GSTIN"] = gst
    if not v.get("GST Treatment"):
        abroad = not str(v.get("Currency") or "INR").startswith("INR")
        v["GST Treatment"] = "Registered Business - Regular" if gst else "Overseas" if abroad else "Consumer" if run.page == "customers" else "Unregistered Business"
    if not v.get(place) or gst and not g(place):
        v[place] = gst[:2] or b.book.org.get("state") or ""
    if g("Remarks"):
        v["Remarks (For Internal Use)"] = g("Remarks")
    if g("TDS Section"):
        v["TDS"] = tds_code(g("TDS Section"))
    if g("Opening Balance"):
        if g("Opening Balance") < 0:
            stop("Opening Balance: an advance is entered as a journal, not as a balance with a minus")
        s["g"]["Opening Balance"] = [["", "", "", num(g("Opening Balance"))]]


def tds_code(text: str) -> str:
    """A section as the TDS list has it: by its code, or by the number in its name."""
    from .lists import tds_text
    have = [t[0] for t in spec("tds")]
    t = text.lower().replace("section", "").strip()
    got = next((c for c in have if c.lower() == t), None) or next((c for c in have if re.search(rf"(^|[^0-9a-z]){re.escape(t)}([^0-9a-z]|$)", tds_text(c).lower())), None)
    if not got:
        stop(f"TDS Section: '{text[:40]}' is not in the list of sections")
    return got


def _fill_item(run: Run, s: dict, unit):
    r, v = unit[0], s["v"]
    g = lambda l: run.get(r, l) if run.has(l) else None  # noqa: E731
    _put_all(run, s, r, ("Tax Rate %", "Sales Account", "Purchase Account", "Track Inventory", "Opening Stock Rate"))
    if g("Tax Rate %") is not None:
        rate = g("Tax Rate %")
        if num(rate) not in forms.gst_rates(run.b.today):
            stop(f"Tax Rate %: {num(rate)}% is not a rate of today")
        v["Intra State Tax Rate"] = v["Inter State Tax Rate"] = num(rate)
    for l, k in (("Sales Account", "Account"), ("Purchase Account", "Account 2")):
        if g(l):
            v[k] = g(l)
    if g("Opening Stock Rate") is not None:
        v["Opening Stock Rate per Unit"] = num(g("Opening Stock Rate"))
    track = next((f["l"] for f in forms.fields_of("items") if f["l"].startswith("Track")), "Track Inventory for this item")
    v[track] = g("Track Inventory") if g("Track Inventory") is not None else (v.get("Type") or "Goods") != "Services" and (bool(s["key"]) and bool(v.get(track)) or bool(g("Opening Stock")) or run.b.setting("modules", {}).get("Inventory", True))
    v.setdefault("Selling Price", "0")
    v.setdefault("Cost Price", "0")


def _fill_account(run: Run, s: dict, unit):
    r, v = unit[0], s["v"]
    _put_all(run, s, r, ("Statement line",))
    g = lambda l: run.get(r, l) if run.has(l) else None  # noqa: E731
    v["Make this a sub-account"] = bool(g("Parent Account"))
    if g("Parent Account"):
        v["Parent Account"] = run.account(g("Parent Account"), "Parent Account")
    if g("Statement line"):
        from .final import s3
        t = g("Statement line").lower()
        got = next((x[0] for x in s3() if t in (x[0], str(x[2]).lower(), str(x[3]).lower())), "")
        if not got:
            stop(f"Statement line: '{g('Statement line')[:40]}' is not a line of the balance sheet or of the profit and loss account")
        v["Statement line"] = got
    elif not v.get("Statement line"):
        v["Statement line"] = saving.line_for(run.b, v.get("Account Type") or "")


def _fill_asset(run: Run, s: dict, unit):
    r, v = unit[0], s["v"]
    _put_all(run, s, r)
    g = lambda l: run.get(r, l) if run.has(l) else None  # noqa: E731
    t = Simple.objects.filter(book=run.b.book, page="assettypes", name__iexact=g("Fixed Asset Type")).first()
    if t is None:
        stop(f"The asset type {g('Fixed Asset Type')} is not there. Add it in Fixed Assets, Asset Types.")
    v.update({"Fixed Asset Type": t.name, "Current Value": num(g("Purchase Price")), "Fixed Asset Account": t.data.get("acc"), "Depreciation Account": t.data.get("dacc"), "Expense Account": t.data.get("exp") or "dep"})
    for l in ("Depreciation Start Date", "Put to use on"):
        v[l] = str(g(l) or g("Purchase Date"))
    v["Disposal Value"] = num(g("Disposal Value")) if g("Disposal Value") is not None else num(D(g("Purchase Price")) * D(t.data.get("res")) / 100)
    v["Fixed Asset #"] = g("Fixed Asset #") or v.get("Fixed Asset #") or ""


def _fill_simple(run: Run, s: dict, unit):
    """The pages that are a form and a list: their tables hold one line for each line of the file."""
    b, page, r, v = run.b, run.page, unit[0], s["v"]
    g = lambda l, x=r: run.get(x, l) if run.has(l) else None  # noqa: E731
    _put_all(run, s, r)
    t = lambda x: "" if x is None else num(x) if isinstance(x, Decimal) else str(x)  # noqa: E731
    table = lambda start: forms.grid_key(next(f for f in _all_fields(page) if f["l"].startswith(start)))  # noqa: E731
    if page == "pricelists":
        rows = [[g("Item", x), num(b.items[g("Item", x)].rate), t(g("Custom Rate", x))] for x in unit if g("Item", x)]
        v["Item Rate"] = options("plRate")[1 if rows else 0]
        if rows:
            s["g"][table("Table of items")] = rows
        elif g("Percentage") is None:
            stop("Neither a percentage nor items with a rate")
        elif g("Percentage") < 0 or re.search("down", str(g("Markup or Markdown") or ""), re.I):
            v["Percentage"] = num(-abs(g("Percentage")))
    elif page == "itemgroups":
        s["g"][table("Item Name, SKU")] = [[g("Item Name", x), t(g("SKU", x)), t(g("Opening Stock", x)), t(g("Opening Stock Value", x)), t(g("Cost Price", x)), t(g("Selling Price", x)), "", "", "", ""] for x in unit if g("Item Name", x)]
    elif page == "composite":
        s["g"][table("Associated Items")] = [[g("Associated Item", x), t(g("Quantity", x)), num(b.items[g("Associated Item", x)].rate), num(b.items[g("Associated Item", x)].cost)] for x in unit if g("Associated Item", x)]
    elif page == "transfers":
        places = {n.lower(): n for n in b.setting("godowns") or []}
        for l in ("From Godown", "To Godown"):
            if str(g(l)).lower() not in places:
                stop(f"{l}: the godown {g(l)} is not there. Add it in Settings, Godowns.")
            v[l] = places[g(l).lower()]
        s["g"]["Items"] = [[g("Item", x), "", t(g("Transfer Quantity", x))] for x in unit if g("Item", x)]
    elif page == "projects":
        v["Add budget for this project"] = bool(g("Budget Type") or g("Total Budget Hours or Cost"))
    elif page == "timesheet":
        p = Simple.objects.filter(book=b.book, page="projects", name__iexact=g("Project Name")).first()
        if p is None:
            stop(f"The project {g('Project Name')} is not there. Import the projects first.")
        v["Project Name"], v["Billable"] = p.name, g("Billable") is not False
        h = str(g("Time Spent"))
        if re.fullmatch(r"\d+(\.\d+)?", h) and "." in h:
            v["Time Spent"] = f"{int(D(h))}:{int((D(h) % 1) * 60):02d}"
        elif re.fullmatch(r"\d+:\d\d:\d\d", h):
            v["Time Spent"] = h[:-3]
    elif page == "budgets":
        y = re.search(r"20\d\d", str(g("Fiscal Year") or ""))
        v["Fiscal Year"] = f"Apr {y[0]} - Mar {int(y[0]) + 1}" if y else v["Fiscal Year"]
        v["Budget Period"] = "Monthly"
        months = forms.budget_columns("Monthly")
        s["g"]["Amounts"] = [[g("Account", x), *[t(g(m, x)) or "0" for m in months]] for x in unit if g("Account", x)]


FILL = {"customers": _fill_party, "vendors": _fill_party, "items": _fill_item, "coa": _fill_account, "assets": _fill_asset}


# ------------------------------------------------ undo

def undo(b: Books, a: Access, key, ok: list[str]) -> dict:
    """Takes a whole import back. Refused when something was built on it, with what it is."""
    t = ImportBatch.objects.filter(book=b.book, pk=key if str(key).isdigit() else 0, state="done").exclude(what="Bank statement").first()
    if t is None:
        stop("This import is not there, or it was undone already")
    if a.role not in ("Partner", "Manager") and t.created_by_id != a.user.pk:
        raise BusinessRuleError("Only the person who made this import, a Manager or a Partner can undo it", code="forbidden", status_code=403)
    a.need_more("Void")
    made = t.data.get("made") or {}
    docs = list(Document.objects.filter(book=b.book, key__in=[k for k, _ in made.get("docs", [])]).select_related("party"))
    version = dict(made.get("docs", []))
    left = [d for d in docs if d.status != "Void"]
    _free(b, left, version)
    for k, *_ in made.get("docwas", []):
        d = b.document(k)
        if d and d.version != _[-1]:
            stop(f"{d.number} was changed after the import. Undo is not possible any more.")
    if "undo" not in ok:
        n = [f"{len(left)} {'entries become void and keep their numbers' if len(left) > 1 else 'entry becomes void and keeps its number'}" if left else "", f"{len(made['new'])} {'new records are' if len(made['new']) > 1 else 'new record is'} taken away" if made.get("new") else "", f"{len(made.get('was', [])) + len(made.get('docwas', []))} get their former values" if made.get("was") or made.get("docwas") else "", "the opening balances go back" if "opening" in made else ""]
        raise Ask(ask="sure", title="Undo this import", text=f"{t.what}, {t.file_name}: {', '.join(x for x in n if x) or 'nothing is left to take back'}.", yes="Undo the import", code="undo")
    why = f"The import of {t.file_name} was undone"
    b.quiet = True
    if left:
        store.void_many(b, left, why, undone=t.pk)
    for k, was, *_ in made.get("docwas", []):
        d = b.document(k)
        store.must_be_open(b, d.kind, d.date, day(was["date"]))
        store.put(b, was, d)
    gone = {n[1] for n in made.get("new", []) if n[0] == "Party"}
    for name, pk, f in reversed(made.get("was", [])):
        x = MODELS[name].objects.filter(book=b.book, pk=pk).first()
        if x is not None:
            for k, v in f.items():
                field = x._meta.get_field(k)
                if k not in ("created_at", "updated_at", "created_by", "updated_by"):
                    setattr(x, field.attname, field.to_python(v) if not field.is_relation else v)
            x.save()
    b.quiet = False
    b.load()
    if "opening" in made:  # before the accounts go that stood in it
        store.must_be_open(b, "journal", b.book.start - dt.timedelta(1))
        store.set_opening(b, {k: (D(x[0]), D(x[1])) for k, x in made["opening"].items()})
    kept = [_gone(b, MODELS[name], pk) for name, pk, _ in reversed(made.get("new", []))]
    b.load()
    if "settings" in made:
        b.book.settings = {**b.book.settings, **made["settings"]}
        b.book.save()
    stock.run(b, [i for i in b.items.values()])
    store.post_opening(b)
    t.state = "undone"
    t.save()
    store.log(b, "import", f"Import undone: {t.what}, {t.file_name}", "settings", number=str(t.pk), exception=bool(left))
    store.bump(b)
    n = sum(1 for x in kept if x)
    return {"toast": "The import is undone" + (f". {n} records stand in void entries, so they stay and are inactive" if n else ""), **({"gone": len(gone)} if gone else {})}


def _free(b: Books, docs: list[Document], version: dict):
    """Nothing may stand on what is taken back."""
    ids = {d.pk for d in docs}
    for d in docs:
        if version.get(d.key) not in (None, d.version):
            stop(f"{d.number or d.key} was changed after the import. Undo is not possible any more.")
    for k, on in {(d.kind, d.date) for d in docs if d.status not in HOLD}:
        store.must_be_open(b, k, on)
    m = BankMatch.objects.filter(document__in=docs).exclude(line__state="un").select_related("document").first()
    ticked = {x.split("|")[0] for r in Reconciliation.objects.filter(book=b.book, status="Reconciled") for x in r.data.get("ticks") or []}
    got = m.document if m else next((d for d in docs if d.key in ticked), None)
    if got is not None:
        stop(f"{got.number or got.key} is matched with the bank. Unmatch it first, then the import can be undone.")
    x = Allocation.objects.filter(target__in=ids).exclude(via__in=ids).exclude(via__status="Void").select_related("via", "target").first()
    if x is not None:
        stop(f"{x.target.number} is settled by {x.via.number or x.via.key}, which did not come with this import. Void that one first.")


def _gone(b: Books, model, pk) -> bool:
    """Takes a new record away. One that stands in void entries stays and becomes inactive: True. In use: refused."""
    x = model.objects.filter(book=b.book, pk=pk).first()
    if x is None:
        return False
    if model is Asset and x.runs.exists():
        stop(f"{x.name} has depreciation in the books. Undo that run first.")
    if model is Simple and x.page == "projects" and Simple.objects.filter(book=b.book, page="timesheet", data__Project=x.name).exists():
        stop(f"There is time on the project {x.name}. It cannot be taken away.")
    if model is not Simple and model is not Asset:
        f = {Party: "party", Item: "item", Account: "account"}[model]
        used = DocumentLine.objects.filter(**{f: x}).exclude(document__status="Void").exists() or model is Party and Document.objects.filter(party=x).exclude(status="Void").exists() or model is not Item and EntryLine.objects.filter(**{f: x}, entry__live=True, entry__document__isnull=False).exclude(entry__document__kind="open").exists()
        if used:
            stop(f"{x.name} stands in other entries. Undo is not possible any more.")
    try:
        with transaction.atomic():
            x.delete()
        return False
    except ProtectedError:
        x.active = False
        if model is Item:
            x.open_qty = x.open_rate = ZERO
        x.save()
        return True

