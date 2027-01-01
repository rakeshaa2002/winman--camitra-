"""
Statement files and the reconciliation of a bank (brief, E8 to E12): import in three steps, ticks until the difference is zero, the
Bank Reconciliation Statement of any day, the cheque register, the payout reports of payment companies.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from collections import Counter, defaultdict

from django.db.models import Max, Sum

from apps.core.exceptions import BusinessRuleError

from . import statement as st, store
from .access import Access
from .banking import Desk, at_bank, best, book_by_rule, in_books, joined, opening, rows, rules, rule_for, ticked
from .books import Books, day
from .forms import Ask, stop
from .lists import PG, cheque_state
from .models import Account, BankLine, BankMatch, Document, ImportBatch, Paper, Reconciliation
from .save import key_for, status_for
from .spec import spec
from .sums import D, ZERO, r2
from .text import date, fm, num, rs

ONE = dt.timedelta(1)
WHAT = "Bank statement"


# ------------------------------------------------ import of a statement (E8)

def upload(b: Books, a: Access, x: Account, file, q: dict) -> dict:
    a.need("banking", "c")
    if q.get("demo") and b.book.demo:
        from django.core.files.base import ContentFile
        d = spec("demoStatement")
        file = ContentFile(d["text"].encode(), name=d["name"])
    if file is None:
        stop("Choose the statement file", "file")
    if file.size > st.MOST:
        stop("The file is larger than 5 MB", "file")
    data = file.read()
    got = st.read(data, file.name, str(q.get("password") or ""), str(q.get("code") or ""), str(q.get("sep") or ""))
    head, body, above = st.table(got)
    if not body:
        stop("The file has a heading and no lines", "file")
    bank, at = st.bank_of(head), st.columns(head)
    kept = x.data.get("map") or {}
    names = {st.plain(h): i for i, h in enumerate(head)}
    if kept.get("at") and all(not h or st.plain(h) in names for h in kept["at"].values()):
        at = {f: names.get(st.plain(h), -1) if h else -1 for f, h in kept["at"].items()}
    else:
        kept = {}
    ImportBatch.objects.filter(book=b.book, what=WHAT, state="open", created_by=a.user).delete()
    t = ImportBatch.objects.create(book=b.book, what=WHAT, account=x, file_name=file.name[:300], sha256=hashlib.sha256(data).hexdigest(), state="open",
                                   data={"head": head, "body": body, "above": [" ".join(c for c in r if c) for r in above][:30], "at": at, "how": kept.get("how") or st.DATES[0], "dec": kept.get("dec") or st.DECIMALS[0], "bank": bank})
    return mapping(b, t, same=ImportBatch.objects.filter(book=b.book, what=WHAT, account=x, sha256=t.sha256, state="done").exists(), kept=bool(kept))


def batch(b: Books, a: Access, x: Account, key) -> ImportBatch:
    t = ImportBatch.objects.filter(book=b.book, account=x, pk=key if str(key).isdigit() else 0, state="open").first()
    if t is None:
        raise BusinessRuleError("This import is finished or was started again. Choose the file once more.", code="not_found", status_code=404)
    return t


def mapping(b: Books, t: ImportBatch, same=False, kept=False) -> dict:
    d = t.data
    return {"batch": t.pk, "file": t.file_name, "head": d["head"], "first": next((r for r in d["body"] if sum(1 for c in r if c) > 2), d["body"][0]), "n": len(d["body"]), "at": {f: d["at"].get(f, -1) for f in st.FIELDS}, "fields": [[f, f in st.MUST] for f in st.FIELDS],
            "how": d["how"], "dec": d["dec"], "dates": st.DATES, "decimals": st.DECIMALS, "bank": d["bank"], "same": same, "kept": kept}


def _prepared(b: Books, x: Account, t: ImportBatch, v: dict) -> list[dict]:
    d = t.data
    at = {f: int(v["at"].get(f, -1)) if str((v.get("at") or {}).get(f, -1)).lstrip("-").isdigit() else -1 for f in st.FIELDS}
    for f in st.MUST:
        if not 0 <= at[f] < len(d["head"]):
            stop(f"Choose the column for {f}", f)
    if at["Withdrawals"] == at["Deposits"] and at["Dr / Cr"] < 0 and not any((st.amount(r[at["Deposits"]], v.get("dec") or d["dec"]) or ZERO) < 0 for r in d["body"] if len(r) > at["Deposits"]):
        stop("Withdrawals and Deposits are the same column. Choose also the column that says Dr or Cr.", "Dr / Cr")
    d.update(at=at, how=v.get("how") if v.get("how") in st.DATES else d["how"], dec=v.get("dec") if v.get("dec") in st.DECIMALS else d["dec"])
    ls = st.lines(d["body"], at, d["how"], d["dec"])
    have = Counter((l.date, l.amount, l.ref.strip().lower(), _same(l.text)) for l in BankLine.objects.filter(book=b.book, account=x))
    for l in ls:
        l["text"] = l["text"] or l["payee"] or l["ref"]
        k = (l["date"], r2(l["amount"]), l["ref"].strip().lower(), _same(l["text"]))
        l["state"] = "bad" if l["bad"] else "old" if have[k] > 0 else "ok"
        have[k] -= 1
        if l["date"] and l["date"] > b.today + dt.timedelta(31) and not b.book.demo:
            l["state"], l["bad"] = "bad", "the date is in the future"
        if l["date"] and l["date"] < b.book.start:
            l["state"], l["bad"] = "bad", f"before the start of the books on {date(b.book.start)}"
    return ls


def _same(t: str) -> str:
    return "".join(c for c in t.lower() if c.isalnum())


def preview(b: Books, a: Access, x: Account, v: dict) -> dict:
    a.need("banking", "c")
    t = batch(b, a, x, v.get("batch"))
    ls = _prepared(b, x, t, v)
    t.data["keep"] = bool(v.get("keep"))
    t.save()
    n = Counter(l["state"] for l in ls)
    notes, good = [], [l for l in ls if l["state"] != "bad"]
    new = [l for l in ls if l["state"] == "ok"]
    first = next((l for l in good if l["balance"] is not None), None)
    last = BankLine.objects.filter(book=b.book, account=x).aggregate(v=Max("date"))["v"]
    op = first["balance"] - sum((l["amount"] for l in good[:good.index(first) + 1]), ZERO) if first else None
    end = next((l["balance"] for l in reversed(good) if l["balance"] is not None), None)
    if op is not None:
        have = opening(b, x) if last is None else None
        if have is not None and have != op:
            notes.append(["amber", f"The statement starts with {fm(op)}, the opening balance in the books is {fm(have)}. The difference {fm(op - have)} is what was on the way on the day before; the bank balance starts with the figure of the statement."])
        after = at_bank(b, x) + sum((l["amount"] for l in new), ZERO)
        if last is not None and end is not None and good[-1]["date"] >= last and after != end:
            notes.append(["amber", f"After this import the bank amount would be {fm(after)}, the statement ends with {fm(end)}. Difference {fm(end - after)}: a statement in between may be missing."])
        elif end is not None:
            notes.append(["ok", f"Opening {fm(op)}, closing {fm(end)}" + (": it fits to the last import" if last else "")])
    rec = Reconciliation.objects.filter(book=b.book, account=x, status="Reconciled").aggregate(v=Max("end"))["v"]
    if rec and any(l["date"] <= rec for l in new):
        notes.append(["amber", f"{sum(1 for l in new if l['date'] <= rec)} new lines are from a time that is reconciled already (up to {date(rec)})."])
    return {"batch": t.pk, "ready": n["ok"], "old": n["old"], "bad": n["bad"], "notes": notes, "rows": [{"state": l["state"], "v": [date(l["date"]), l["text"], l["ref"], fm(-l["amount"]) if l["amount"] < 0 else "", fm(l["amount"]) if l["amount"] > 0 else "", {"ok": "Ready", "old": "Already imported, skipped", "bad": f"Not readable: {l['bad']}"}[l["state"]]], "raw": l["raw"] if l["bad"] else ""} for l in sorted(ls, key=lambda l: {"bad": 0, "ok": 1, "old": 2}[l["state"]])[:500]], "op": str(op) if op is not None else ""}


def size(b: Books, v: dict) -> int:
    t = ImportBatch.objects.filter(book=b.book, pk=v.get("batch") if str(v.get("batch")).isdigit() else 0).first()
    return len(t.data.get("body") or []) if t else 0


def take(b: Books, a: Access, x: Account, v: dict) -> dict:
    a.need("banking", "c")
    t = batch(b, a, x, v.get("batch"))
    ls = [l for l in _prepared(b, x, t, t.data | {"at": t.data["at"]}) if l["state"] == "ok"]
    if not ls:
        stop("No new lines. Everything in this file is there already, or it cannot be read.")
    p = preview(b, a, x, {"batch": t.pk, "at": t.data["at"], "how": t.data["how"], "dec": t.data["dec"], "keep": t.data.get("keep")})
    first = not BankLine.objects.filter(book=b.book, account=x).exists()
    opened = first and p["op"] != "" and D(p["op"]) != opening(b, x)
    if opened:
        x.data = {**x.data, "bankopen": p["op"]}
    if t.data.get("keep"):
        x.data = {**x.data, "map": {"at": {f: t.data["head"][i] if i >= 0 else "" for f, i in t.data["at"].items()}, "how": t.data["how"], "dec": t.data["dec"]}}
    x.save()
    n = BankLine.objects.filter(book=b.book).count()
    have = set(BankLine.objects.filter(book=b.book).values_list("key", flat=True))
    made = []
    for l in ls:
        n += 1
        while f"f{n}" in have:
            n += 1
        have.add(f"f{n}")
        made.append(BankLine(book=b.book, key=f"f{n}", account=x, date=l["date"], text=l["text"], ref=l["ref"], amount=r2(l["amount"]), balance=l["balance"], batch=t, data={"payee": l["payee"]} if l["payee"] else {}, created_by=a.user, updated_by=a.user))
    BankLine.objects.bulk_create(made, batch_size=500)
    t.state = "done"
    t.data = {"n": len(made), "from": str(made[0].date), "to": str(made[-1].date), "opened": bool(opened)}
    t.save()
    # a rule that books at once; the partner has switched it on
    auto, k = [r for r in rules(b) if r.get("auto")], 0
    if auto and not a.waits:
        desk = Desk(b, x)
        for i, l in enumerate(desk.lines):
            b.tell("Booking by your rules", i, len(desk.lines))
            r = None if l.pk in desk.best or l.batch_id != t.pk else rule_for(desk.rules, l)
            if r and r.get("auto") and not store.lock_on(b, "transfer", l.date):
                book_by_rule(b, a, x, l, r)
                k += 1
    store.bump(b)
    store.log(b, "import", f"Bank statement {t.file_name}: {len(made)} lines of {x.name}", "banking", x.key)
    return {"toast": f"{len(made)} lines imported" + (f", {k} booked by rules" if k else ""), "go": f"banking/{x.key}"}


# ------------------------------------------------ reconcile (E9)

def last_of(b: Books, x: Account) -> Reconciliation | None:
    return Reconciliation.objects.filter(book=b.book, account=x, status="Reconciled").order_by("-end", "-id").first()


def _sheet(b: Books, x: Account, v: dict) -> dict:
    """Everything of one reconciliation: the entries that are not cleared before, the ticks, the difference."""
    last, kept = last_of(b, x), Reconciliation.objects.filter(book=b.book, account=x, status="Saved").first()
    start = last.end + ONE if last else day(v.get("from")) or (kept.start if kept else None) or b.book.start
    end = day(v.get("to")) or (kept.end if kept else None) or max(b.today, start)
    if end < start:
        stop(f"The end is before the start {date(start)}", "to")
    has, done = joined(b, x), ticked(b, x)
    op = last.closing if last else at_bank(b, x, start - ONE)
    shut = {k for k, l in has.items() if l.state == "Reconciled"}
    ls = [r for r in rows(b, x, None, end) if r["id"] not in done and (r["doc"], r["part"]) not in shut]
    if not last and not v.get("all"):
        ls = [r for r in ls if r["date"] >= start or (r["doc"], r["part"]) in has]
    auto = {r["id"] for r in ls if (r["doc"], r["part"]) in has and has[r["doc"], r["part"]].date <= end}
    on = set(v["ticks"]) & {r["id"] for r in ls} if v.get("ticks") is not None else (set(kept.data.get("ticks") or []) & {r["id"] for r in ls}) | auto if kept and not v.get("to") else auto
    closing = D(v["close"]) if v.get("close") not in (None, "") else kept.closing if kept and not v.get("to") else at_bank(b, x, end)
    got = op + sum((r["amt"] for r in ls if r["id"] in on), ZERO)
    return {"last": last, "kept": kept, "start": start, "end": end, "op": op, "rows": ls, "on": on, "auto": auto, "closing": closing, "got": got, "diff": closing - got}


def reconcile(b: Books, a: Access, x: Account, v: dict) -> dict:
    a.need("banking")
    s = _sheet(b, x, v)
    un = BankLine.objects.filter(book=b.book, account=x, state="un", date__lte=s["end"]).count()
    paper = Paper.objects.filter(book=b.book, about=f"reconcile:{x.key}", date__gte=s["start"]).order_by("-id").first()
    return {"name": x.name, "start": str(s["start"]), "fixed": bool(s["last"]), "end": str(s["end"]), "close": num(s["closing"]), "op": rs(s["op"]), "un": un, "got": rs(s["got"]), "diff": fm(s["diff"]), "ok": not s["diff"], "ticks": sorted(s["on"]), "closing": rs(s["closing"]),
            "rows": [{"id": r["id"], "bank": r["id"] in s["auto"], "v": [date(r["date"]), " ".join(y for y in (r["type"], r["no"]) if y), r["ref"], fm(r["amt"]) if r["amt"] > 0 else "", fm(-r["amt"]) if r["amt"] < 0 else ""], "small": r["text"][:90], "n": str(r["amt"])} for r in s["rows"]],
            "opn": str(s["op"]), "closen": str(s["closing"]), "paper": [paper.key, paper.name] if paper else None, "can": a.can("banking", "e")}


def finish(b: Books, a: Access, x: Account, v: dict, now: bool) -> dict:
    a.need("banking", "e")
    s = _sheet(b, x, v)
    if now and s["diff"]:
        stop(f"The difference is {fm(s['diff'])}. Reconcile is possible only when it is zero.")
    if now and s["end"] > b.today:
        stop("The end is after today", "to")
    r = s["kept"] or Reconciliation(book=b.book, account=x)
    r.start, r.end, r.closing, r.data = s["start"], s["end"], s["closing"], {"ticks": sorted(s["on"])}
    if not now:
        r.status, r.done_on = "Saved", None
        r.save()
        store.log(b, "bank", f"The ticks of {x.name} up to {date(s['end'])} were saved for later", "banking", x.key)
        return {"toast": "Saved. The ticks stay.", "go": f"banking/{x.key}"}
    r.status, r.done_on = "Reconciled", b.today
    was = {}
    ids = {(q["doc"], q["part"]) for q in s["rows"] if q["id"] in s["on"]}
    for l in {l.pk: l for k, l in joined(b, x).items() if k in ids and l.state != "Reconciled"}.values():
        was[l.key], l.state = l.state, "Reconciled"
        l.save()
    r.data["was"] = was
    r.save()
    store.bump(b)
    store.log(b, "bank", f"Reconciled {x.name} up to {date(r.end)}, closing balance {fm(r.closing)}", "banking", x.key)
    return {"toast": "Reconciled", "go": f"banking/{x.key}/history"}


def history(b: Books, a: Access, x: Account) -> dict:
    a.need("banking")
    got = list(Reconciliation.objects.filter(book=b.book, account=x).order_by("-end", "-id"))
    last = next((r.pk for r in got if r.status == "Reconciled"), None)
    return {"name": x.name, "rows": [{"id": r.pk, "v": [date(r.done_on) if r.done_on else "", f"{date(r.start)} - {date(r.end)}", rs(r.closing), r.status], "undo": r.pk == last and a.can("banking", "e"), "view": r.status == "Reconciled"} for r in got]}


def one(b: Books, a: Access, x: Account, pk: int) -> dict:
    """A finished reconciliation, to look at."""
    a.need("banking")
    r = Reconciliation.objects.filter(book=b.book, account=x, pk=pk, status="Reconciled").first()
    if r is None:
        raise BusinessRuleError("This reconciliation is not there any more.", code="not_found", status_code=404)
    on = set(r.data.get("ticks") or [])
    if not on:  # made before the ticks were kept: the lines of the bank in its period
        on = {f"{m.document.key}|{m.part}" for m in BankMatch.objects.filter(line__book=b.book, line__account=x, line__state="Reconciled", line__date__range=(r.start, r.end)).select_related("document")}
    ls = [q for q in rows(b, x, None, r.end) if q["id"] in on]
    return {"title": f"{x.name}, {date(r.start)} to {date(r.end)}", "facts": [["Reconciled on", date(r.done_on)], ["Closing Balance", rs(r.closing)], ["Cleared entries", str(len(ls))], ["By", (r.updated_by.get_full_name() or r.updated_by.username) if r.updated_by_id else ""]],
            "rows": [{"v": [date(q["date"]), " ".join(y for y in (q["type"], q["no"]) if y), q["ref"], fm(q["amt"]) if q["amt"] > 0 else "", fm(-q["amt"]) if q["amt"] < 0 else ""]} for q in ls]}


def undo(b: Books, a: Access, x: Account, pk, ok) -> dict:
    a.need("banking", "e")
    r = last_of(b, x)
    if r is None or str(r.pk) != str(pk):
        stop("Only the last reconciliation can be undone")
    if "undo" not in ok:
        raise Ask(ask="sure", title="Undo Reconciliation", text=f"{date(r.start)} to {date(r.end)}, closing balance {fm(r.closing)}. Its entries can be changed again until it is made once more.", yes="Undo", code="undo")
    was = r.data.get("was") or {}
    ids = {m.line_id for m in BankMatch.objects.filter(line__book=b.book, line__account=x, line__state="Reconciled", line__date__lte=r.end).select_related("line") if r.data.get("ticks") or m.line.date >= r.start}
    for l in BankLine.objects.filter(pk__in=ids) if not was else BankLine.objects.filter(book=b.book, account=x, key__in=was):
        l.state = was.get(l.key) or ("Categorized" if l.matches.filter(made=True).exists() else "Matched")
        l.save()
    store.log(b, "bank", f"The reconciliation of {x.name} up to {date(r.end)} was undone", "banking", x.key, exception=True)
    r.status = "Undone"
    r.save()
    store.bump(b)
    return {"toast": "The reconciliation is undone"}


# ------------------------------------------------ Bank Reconciliation Statement, of any day (E10)

def brs(b: Books, x: Account, on: dt.date) -> dict:
    """What lies between the books and the bank. A line with a best match that nobody confirmed counts as matched."""
    done, pairs, ls = ticked(b, x), joined(b, x), rows(b, x, None, on)
    old = last_of(b, x)
    open_ = list(BankLine.objects.filter(book=b.book, account=x, state="un", date__lte=on).order_by("date", "id"))
    maybe = best(open_, [r for r in ls if (r["doc"], r["part"]) not in pairs and r["id"] not in done])
    near = {r["id"] for r in maybe.values()}
    given, got = [], []
    for r in ls:
        l = pairs.get((r["doc"], r["part"]))
        if r["id"] in near or l is not None and l.date <= on or l is None and r["id"] in done and old and old.end <= on:
            continue
        who = b.party_of[r["party"]].name if r["party"] else r["text"]
        text = (f"Cheque {r['chq']} to {who}, not presented" if r["amt"] < 0 else f"Cheque {r['chq']} of {who}, not cleared") if r["chq"] and r["part"] == "main" else " ".join(y for y in (r["type"], r["no"], f"({r['ref']})" if r["ref"] else "", who) if y)
        (given if r["amt"] < 0 else got).append({"text": text, "date": r["date"], "no": r["chq"] or r["no"] or "", "amt": abs(r["amt"]), "go": f"{PG[r['kind']]}/{r['key']}" if r["kind"] in PG else ""})
    plus, minus = [], []
    books = {(r["doc"], r["part"]) for r in ls}
    late = {l.pk: l for k, l in pairs.items() if l.date <= on and k not in books}.values()  # on the statement already, in the books later
    for l in sorted([l for l in open_ if l.pk not in maybe] + list(BankLine.objects.filter(book=b.book, account=x, state="Excluded", date__lte=on)) + list(late), key=lambda l: (l.date, l.pk)):
        (plus if l.amount > 0 else minus).append({"text": l.text, "date": l.date, "no": l.ref, "amt": abs(l.amount), "go": f"banking/{x.key}"})
    t = lambda rs_: sum((r["amt"] for r in rs_), ZERO)  # noqa: E731
    first = in_books(b, x, on)
    end = first + t(given) - t(got) + t(plus) - t(minus)
    return {"books": first, "given": given, "got": got, "plus": plus, "minus": minus, "bank": end, "stated": at_bank(b, x, on), "maybe": len(maybe)}


# ------------------------------------------------ cheques (E11)

def cheques(b: Books, x: Account | None = None, start: dt.date | None = None, to: dt.date | None = None) -> list[dict]:
    """The register: every cheque given and received, its state worked out from the books and the bank."""
    got, lines = [], {m.document_id: m.line for m in BankMatch.objects.filter(line__book=b.book, part="main").exclude(line__state="un").select_related("line")}
    for d in Document.objects.filter(book=b.book, kind__in=("receipt", "payment", "expense"), data__has_key="cheque").order_by("date", "id"):
        c = d.data["cheque"]
        bank = d.data.get("via") or d.data.get("to")
        if not c or x is not None and bank != x.key or start and d.date < start or to and d.date > to:
            continue
        got.append({"doc": d, "no": c.get("no") or "", "date": day(c.get("date")) or d.date, "bank": c.get("bank") or "", "account": b.accounts[bank].name if bank in b.accounts else "", "side": "Received" if d.kind == "receipt" else "Issued", "party": b.party_of[d.party_id].name if d.party_id else "",
                    "amt": d.total, "state": cheque_state(b, d), "cleared": lines[d.pk].date if d.pk in lines else None, "bounced": day(d.data.get("bounced")), "go": f"{PG[d.kind]}/{d.key}"})
    return got


def due_cheques(b: Books) -> int:
    """A post-dated cheque comes into the books on its day, not before."""
    n = 0
    for d in Document.objects.filter(book=b.book, status="Post-dated"):
        on = day((d.data.get("cheque") or {}).get("date")) or d.date
        if on <= b.today:
            if store.lock_on(b, d.kind, on):
                on = store.lock_on(b, d.kind, on).date + ONE
            store.change(b, d, date=on, status="Paid")
            store.log(b, "action", f"The cheque of {d.number} is due today and stands in the books now", PG[d.kind], d.key, d.number)
            n += 1
    return n


# ------------------------------------------------ payouts of a payment company (E12)

PAYOUT = {"Date": r"date|settle.*on", "Gross": r"gross|^amount$|sale|order amount|total amount", "Fee": r"^fee|commission|charges?$|mdr|service fee", "GST on the fee": r"gst|tax on|^tax$", "TDS or TCS": r"tds|tcs", "Paid out": r"net|payout|settled? amount|transfer|credited", "Reference Number": r"ref|utr|settlement id|payout id|id$"}


def payout(b: Books, a: Access, x: Account, file, v: dict, ok) -> dict:
    """The report of the payouts: one entry for each. Dr bank net, Dr fee, Dr Input GST, Dr TDS or TCS, Cr the clearing account."""
    from .actions import chosen, field, win
    import re
    a.need("banking", "c")
    a.need("journals", "c")
    if x.type != "Payment Clearing":
        stop("This is not a clearing account")
    if file is not None:
        got = st.read(file.read() if file.size <= st.MOST else b"", file.name)
        n = next((i for i, r in enumerate(got[:100]) if sum(1 for g in PAYOUT.values() if any(re.search(g, st.plain(c)) for c in r if c)) >= 3), None)
        if n is None:
            stop("The heading of the payouts was not found. The file needs the columns Date, Gross, Fee, GST, and Net or Payout.", "file")
        head, at, used = got[n], {}, set()
        for f in ("GST on the fee", "TDS or TCS", "Fee", "Paid out", "Gross", "Date", "Reference Number"):
            at[f] = next((i for i, h in enumerate(head) if i not in used and re.search(PAYOUT[f], st.plain(h))), -1)
            used.add(at[f])
        if at["Date"] < 0 or at["Paid out"] < 0 and at["Gross"] < 0:
            stop("The columns Date and Net or Gross were not found", "file")
        ls = []
        for r in got[n + 1:]:
            g = lambda f: abs(st.amount(r[at[f]]) or ZERO) if 0 <= at[f] < len(r) else ZERO  # noqa: E731
            on = st.read_day(r[at["Date"]]) if at["Date"] < len(r) else None
            if on is None:
                continue
            fee, tax, tds, net, gross = g("Fee"), g("GST on the fee"), g("TDS or TCS"), g("Paid out"), g("Gross")
            net = net or gross - fee - tax - tds
            gross = gross or net + fee + tax + tds
            ls.append([str(on), *(str(r2(y)) for y in (gross, fee, tax, tds, net)), r[at["Reference Number"]] if 0 <= at["Reference Number"] < len(r) else "", gross == fee + tax + tds + net])
        if not ls:
            stop("No payout was found in the file", "file")
        ImportBatch.objects.filter(book=b.book, what="Payout report", state="open").delete()
        t = ImportBatch.objects.create(book=b.book, what="Payout report", account=x, file_name=file.name[:300], data={"rows": ls})
        bad = sum(1 for r in ls if not r[7])
        return win(f"payout:{t.pk}", f"Payouts of {x.name}", [field("bank", "Paid to", "account", a="bank", must=True, **chosen(b, "account", next((y.key for y in b.accounts.values() if y.data.get("main")), ""))), field("fee", "Fee", "account", a="expense", must=True, **chosen(b, "account", "bankchg")),
                                                                     field("side", "GST on the fee", "seg", "IGST", opts=["IGST", "CGST + SGST"]), field("tds", "TDS or TCS", "seg", "TDS Receivable", opts=["TDS Receivable", "TCS Receivable"])], "Book the payouts", wide=820,
                   note=f"{len(ls)} payouts in {file.name}. One journal is made for each." + (f" {bad} of them do not add up and are left out." if bad else ""),
                   table={"cols": [["Date", 0], ["Gross", 1], ["Fee", 1], ["GST", 1], ["TDS or TCS", 1], ["Paid out", 1], ["Reference", 0]], "rows": [{"key": str(n), "v": [date(r[0]), *(fm(y) for y in r[1:6]), r[6]], "tick": bool(r[7])} for n, r in enumerate(ls)]})
    t = ImportBatch.objects.filter(book=b.book, what="Payout report", account=x, state="open", pk=int(v.get("batch") or 0)).first()
    if t is None:
        stop("Choose the report again")
    bank, fee = b.accounts.get(v.get("bank") or ""), b.accounts.get(v.get("fee") or "")
    if bank is None or fee is None or bank.type not in ("Bank", "Cash"):
        stop("Choose the accounts", "bank")
    have = set(Document.objects.filter(book=b.book, kind="journal", data__has_key="payout").exclude(status="Void").values_list("data__payout", flat=True))
    n = skipped = 0
    made = []
    for i, (on, gross, f, tax, tds, net, ref, fits) in enumerate(t.data["rows"]):
        mark = f"{x.key}|{on}|{net}|{ref}"
        if not fits or str(i) not in [str(k) for k in v.get("keys") or []]:
            continue
        if mark in have:
            skipped += 1
            continue
        on_ = day(on)
        store.must_be_open(b, "journal", on_)
        half = r2(D(tax) / 2)
        taxes = [("iigst", D(tax))] if v.get("side") != "CGST + SGST" else [("icgst", half), ("isgst", D(tax) - half)]
        lines = [{"acc": k, "dr": y, "cr": ZERO} for k, y in [(bank.key, D(net)), (fee.key, D(f)), *taxes, ("tcsrec" if str(v.get("tds")).startswith("TCS") else "tdsrec", D(tds))] if y] + [{"acc": x.key, "dr": ZERO, "cr": D(gross)}]
        d = {"t": "journal", "vt": "Receipt", "no": store.next_number(b, "journal", on_), "date": on_, "ref": ref, "notes": f"Payout of {x.name}", "lines": lines, "payout": mark, "by": a.user.get_full_name() or a.user.username}
        d["status"] = status_for(b, a, "journals", d, False)
        doc = store.put(b, d)
        made.append([doc.key, doc.version])
        n += 1
    if not n:
        stop("All chosen payouts are booked already" if skipped else "Choose the payouts")
    t.state, t.data = "done", {"n": n, "made": {"docs": made}, "result": {"said": f"{n} payouts of {x.name}"}}
    t.save()
    store.log(b, "import", f"{n} payouts of {x.name} booked from {t.file_name}", "banking", x.key)
    return {"toast": f"{n} payouts booked" + (f", {skipped} were there already" if skipped else "")}


__all__ = ["Sum", "defaultdict", "key_for"]
