"""
The end of a year (brief, F9): fourteen lines with Done or Open, closing, and turning back.

How closing books: the ledgers carry the result of earlier years to Retained Earnings by themselves from 1 April (H5). So a company
needs no entry. For a firm, an LLP or a proprietor one journal of 31 March moves the profit from Retained Earnings to the capital or
current accounts (Dr Retained Earnings, Cr partners); on 1 April the profit itself arrives there and the ledger stands at zero.
Interest on capital and remuneration are costs of the year and are booked before it. Nothing is counted twice.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db.models import Count, F, Sum

from apps.core.exceptions import BusinessRuleError

from . import connect, gstbooks, ledger, recon, store
from .access import Access
from .accountant import _may_lock
from .actions import booked, field, win
from .assets import depreciated, month_end
from .books import HOLD, Books, day, year_of
from .forms import Ask, stop
from .models import Asset, BankLine, Document, EntryLine, PeriodLock
from .periods import months
from .spec import options, spec
from .sums import D, ZERO, r2
from .text import date, drcr, fm, month, num, rs

ONE = dt.timedelta(1)
BY_HAND = {"wrong", "stock", "dep", "prov", "prepaid", "msme", "tax"}  # what only a person can say is done
NO_ENTRY = ("quote", "salesorder", "challan", "purchaseorder", "recinvoice", "recbill", "recexpense", "retainer", "transfer")
SHARED = ("Partnership", "LLP")
WORDS = {"done": "Done", "open": "Open", "no": "Not needed", "hand": "Done, by hand"}


def name_of(d: dt.date) -> str:
    return f"{d.year}-{(d.year + 1) % 100:02d}"


def year(b: Books, text) -> tuple[dt.date, dt.date]:
    """First and last day; without a choice the oldest year that is over and not closed, else the present one."""
    now, first = year_of(b.today), year_of(b.book.start)
    if str(text or "")[:4].isdigit():
        y = dt.date(int(str(text)[:4]), 4, 1)
        if first <= y <= now:
            return y, y.replace(year=y.year + 1) - ONE
    y = first
    while y < now and name_of(y) in closed(b):
        y = y.replace(year=y.year + 1)
    return y, y.replace(year=y.year + 1) - ONE


def closed(b: Books) -> dict:
    return b.setting("closed") or {}


def kind(b: Books) -> str:
    """Who gets the profit: none (a company or a trust keeps it), partners, or one owner."""
    t = b.book.org.get("btype") or ""
    return "partners" if any(x in t for x in SHARED) else "owner" if t in ("Proprietor", "HUF") or "Propriet" in t else "none"


# ------------------------------------------------ the fourteen lines

def hands(b: Books, start: dt.date) -> set[str]:
    """Of a year that came as a trial balance nobody can read bank, GST or TDS out of the books: a person says it is done."""
    return BY_HAND | ({"bank", "gst", "tds"} if any(year_of(m) == start for m in ledger.brought(b)) else set())


def lines(b: Books, start: dt.date, end: dt.date) -> list[dict]:
    z, marks, out = min(end, b.today), (b.setting("yearmarks") or {}).get(name_of(start)) or {}, []
    found = {"bank": _bank, "suspense": _suspense, "draft": _draft, "obo": _obo, "gst": _gst, "tds": _tds, "wrong": _wrong, "stock": _stock, "dep": _dep, "prov": _prov, "prepaid": _prepaid, "msme": _msme, "tax": _tax, "lock": _lock}
    by_hand = hands(b, start)
    for text, key in spec("yearEnd"):
        ok, said, go = found[key](b, start, z)
        m = marks.get(key)
        state = "done" if ok else {"no": "no", "done": "hand"}.get((m or {}).get("as"), "open")
        if state in ("no", "hand"):
            said = f"{m['why'] + '. ' if m.get('why') else ''}{m['by']}, {m['on']}" + (f". {said}" if said and state == "hand" else "")
        if not ok and key in by_hand - BY_HAND and state == "open":
            said = "The books come from a trial balance. Look whether this is done, then mark it" + (f". {said}" if said else "")
        out.append({"key": key, "text": text, "state": state, "word": WORDS[state], "said": said, "go": go, "hand": key in by_hand})
    return out


def _bank(b, start, z):
    out = []
    for x in b.accounts.values():
        if x.type != "Bank" or not x.active:
            continue
        last, n = recon.last_of(b, x), BankLine.objects.filter(book=b.book, account=x, state="un", date__lte=z).count()
        used = last or n or EntryLine.objects.filter(book=b.book, account=x, entry__live=True, date__lte=z).exists()
        if used and (not last or last.end < z or n):
            out.append(f"{x.name}: " + ("reconciled up to " + date(last.end) if last else "not reconciled") + (f", {n} {'line' if n == 1 else 'lines'} not booked" if n else ""))
    return not out, "; ".join(out), "banking"


def _suspense(b, start, z):
    v = ledger.balance(b, "suspense", z)
    return not v, drcr(v) if v else "", "reports/acctx?acc=suspense"


def waiting(b: Books, z: dt.date):
    return Document.objects.filter(book=b.book, status__in=("Draft", "Pending Approval"), date__lte=z).exclude(kind__in=NO_ENTRY)


def _draft(b, start, z):
    n = dict(waiting(b, z).values_list("status").annotate(n=Count("pk")))
    first = waiting(b, z).first()
    from .lists import PG
    return not n, ", ".join(f"{v} {('draft' if v == 1 else 'drafts') if k == 'Draft' else 'waiting for approval'}" for k, v in n.items()), f"{PG.get(first.kind, 'journals')}?view={first.status}" if first else "journals"


def _obo(b, start, z):
    v = ledger.balance(b, "obo", z)
    return not v, drcr(v) if v else "", "settings/Opening Balances"


def _gst(b, start, z):
    if not b.book.org.get("gstin") or b.book.org.get("composition"):
        return True, "", "gst"
    open_, off = [], []
    for m in months(max(start, b.book.start), z):
        x = gstbooks.month(b, m)
        if not x["done"] and any([*x["out"].values(), *x["itc"].values(), *x["rcm"].values()]):
            open_.append(m)
        gaps = connect._gaps(b, m, *connect._returns(b, m))
        if gaps and gaps["off"]:
            off.append(m)
    said = lambda l: month(l[0]) if len(l) == 1 else f"{len(l)} months, from {month(l[0])}"  # noqa: E731
    text = [f"{said(open_)} not set off"] if open_ else []
    text += [f"GSTR-3B differs from the books: {said(off)}"] if off else []
    return not text, "; ".join(text), f"gst?m={(open_ or off or [z])[0]:%Y-%m}"


def _tds(b, start, z):
    out, go = [], "tds"
    for m in months(max(start, b.book.start), z):
        rest = connect._deducted(b, m) - connect._booked(connect._taxpaid(b, "tdsfor", m), "tdspay")
        late = rest > 0 and connect.pay_by(m) <= b.today
        if late:
            out.append(f"{month(m)} {fm(rest)}")
            go = f"tds?m={m:%Y-%m}" if len(out) == 1 else go
        papers = sum((r2(d.tds * d.fx) for d in connect._tds_docs(b, m)), ZERO)
        if r2(papers) != r2(connect._deducted(b, m)):
            out.append(f"{month(m)}: the ledger is not the TDS list")
    return not out, "Not paid: " + ", ".join(out) if out else "", go


def _wrong(b, start, z):
    bad = []
    for r in EntryLine.objects.filter(book=b.book, entry__live=True, account__key__in=("ar", "ap"), date__lte=z, party__isnull=False).values("party_id", "account__key").annotate(v=Sum(F("debit") - F("credit"))):
        if (r["v"] < 0) == (r["account__key"] == "ar") and r["v"]:
            p = b.party_of[r["party_id"]]
            bad.append((p, abs(r["v"])))
    return not bad, ", ".join(f"{p.name} {fm(v)}" for p, v in bad[:4]) + (f" and {len(bad) - 4} more" if len(bad) > 4 else ""), (f"{'customers' if bad[0][0].kind == 'c' else 'vendors'}/{bad[0][0].key}" if bad else "customers")


def _stock(b, start, z):
    v, track = ledger.balance(b, "stock", z), any(i.track for i in b.items.values())
    if not v and not track:
        return True, "No stock in the books", ""
    return False, f"Books {fm(v)}" + (", by the items" if track else ", by one entry a year"), "reports/invval"


def _dep(b, start, z):
    rows = [x for x in Asset.objects.filter(book=b.book).exclude(status__in=("Draft", "Canceled")).select_related("type") if not x.data.get("gone")]
    fixed = [k for k, v in ledger.balances(b, z).items() if b.accounts[k].type == "Fixed Asset" and v]
    if not rows:
        return (True, "", "assets") if not fixed or ledger.moved(b, start, z).get("dep") else (False, "No depreciation is booked", "assets")
    less = [x for x in rows if booked(b, x, z) < depreciated(x, z if z == month_end(z) else z.replace(day=1) - ONE)]
    return not less, f"{len(less)} {'asset is' if len(less) == 1 else 'assets are'} not depreciated up to {date(z)}" if less else "", "assets"


def _prov(b, start, z):
    have = [b.accounts[k].name for k in ("exppay", "salpay", "intpay") if k in b.accounts and ledger.balance(b, k, z) < 0]
    return False, f"Booked: {', '.join(have)}. Look whether all are there" if have else "Nothing is booked yet", f"journals/new?date={z}"


def _prepaid(b, start, z):
    paid = EntryLine.objects.filter(book=b.book, entry__live=True, account__key="insur", date__gte=start + ONE, date__lte=z, debit__gt=0).order_by("-debit").first()
    return False, f"Insurance {fm(paid.debit)} of {date(paid.date)} may run into the next year" if paid else "Look at insurance, rent, subscriptions and interest on deposits", f"journals/new?date={z}"


def _msme(b, start, z):
    from .home import msme_late
    late = msme_late(b)
    return not late, f"{len(late)} {'bill is' if len(late) == 1 else 'bills are'} late. Not paid by 31 March after the last day: allowed in the year of payment only" if late else "", "reports/msme"


def _tax(b, start, z):
    if kind(b) == "owner":
        return True, "The income tax of the owner is not a cost of the business", ""
    return bool(ledger.moved(b, start, z).get("taxexp")), "Current tax is not booked", f"journals/new?date={z}"


def _lock(b, start, z):
    end, have = start.replace(year=start.year + 1) - ONE, {l.part: l for l in PeriodLock.objects.filter(book=b.book)}
    if all(p in have and have[p].date >= end and not have[p].open_from for p in options("lockPart")):
        return True, "", "locking"
    last = min((l.date for l in have.values()), default=None) if len(have) == len(options("lockPart")) else None
    return False, (f"Locked up to {date(last)}. " if last else "") + "Closing the year locks it", "locking"


# ------------------------------------------------ the page

def page(b: Books, a: Access, q: dict) -> dict:
    a.need("yearend")
    start, end = year(b, q.get("y"))
    done = closed(b).get(name_of(start))
    rows = lines(b, start, end)
    open_ = [r for r in rows if r["state"] == "open" and r["key"] != "lock"]
    may = a.role in ("Partner", "Manager")
    why = "" if done else "Only Partner and Manager can close a year" if not may else f"The year ends on {date(end)}" if b.today < end else f"{len(open_)} {'line is' if len(open_) == 1 else 'lines are'} open" if open_ else ""
    y, all_ = year_of(b.book.start), []
    while y <= year_of(b.today):
        all_.append([name_of(y), name_of(y) + (", closed" if name_of(y) in closed(b) else "")])
        y = y.replace(year=y.year + 1)
    net = ledger.profit_and_loss(b, start, min(end, b.today))["net"]
    return {"year": name_of(start), "years": all_[::-1], "rows": rows, "why": why, "can": may, "partner": a.role == "Partner", "closed": {**done, "docs": [[k, b.document(k).number] for k in done["docs"]]} if done else None,
            "stock": not any(i.track for i in b.items.values()), "net": rs(net), "who": {"none": "Retained Earnings", "partners": "the accounts of the partners in their profit ratio", "owner": "the capital account of the owner"}[kind(b)], "to": str(min(end, b.today))}


def do(b: Books, a: Access, what: str, key: str, q: dict, v: dict | None, ok: list[str], why: str = "") -> dict:
    a.need("yearend")
    start, end = year(b, q.get("y"))
    f = {"done": _mark, "no": _mark, "unmark": _mark, "close": _close, "back": _back, "stock": _closing_stock}.get(what)
    if f is None:
        stop("This is not possible here")
    if what != "back" and name_of(start) in closed(b):
        stop(f"The year {name_of(start)} is closed. A Partner can turn it back.")
    return f(b, a, what, key, start, end, v, ok, why)


def _keep(b: Books, **x):
    b.book.settings = {**b.book.settings, **x}
    b.book.save(update_fields=["settings"])


def _mark(b, a, what, key, start, end, v, ok, why):
    text = next((t for t, k in spec("yearEnd") if k == key), None)
    if text is None or key == "lock" or (what == "done" and key not in hands(b, start)):
        stop("This line finds out by itself whether it is done")
    a.need("yearend", "c")
    if a.role not in ("Partner", "Manager", "Senior"):
        raise BusinessRuleError("The senior, the manager or the partner ticks the lines of the year end.", code="no_right", status_code=403)
    all_, y = dict(b.setting("yearmarks") or {}), name_of(start)
    mine = dict(all_.get(y) or {})
    if what == "unmark":
        mine.pop(key, None)
    else:
        if v is None:
            return win(what, "Not needed" if what == "no" else "Done", [field("w", "Reason" if what == "no" else "Note", "area", must=what == "no", help=text)], "Save")
        said = str(v.get("w") or "").strip()[:500]
        if what == "no" and not said:
            stop("Enter the reason", "w")
        mine[key] = {"as": what, "why": said, "by": store.who(), "on": date(b.today)}
    _keep(b, yearmarks={**all_, y: mine})
    store.log(b, "yearend", f"Year end {y}, {text}: " + {"no": "not needed", "done": "done", "unmark": "open again"}[what], "yearend", key, why=(mine.get(key) or {}).get("why") or "")
    return {"toast": {"no": "Marked as not needed", "done": "Marked as done", "unmark": "Open again"}[what]}


def _post(b: Books, d: dict) -> Document:
    """An entry of the closing. It may stand in a month that was locked before: that is what closing is for."""
    had = store._locks(b)
    b._lock_rows = []
    try:
        return store.put(b, {"t": "journal", "no": store.next_number(b, "journal", d["date"]), "vt": "Journal", "status": "Published", **d})
    finally:
        b._lock_rows = had


def _closing_stock(b, a, what, key, start, end, v, ok, why):
    """One entry a year for a client without item tracking (F11). The ledger then shows what was counted."""
    a.need("journals", "c")
    if any(i.track for i in b.items.values()):
        stop("The stock of this client is kept item by item. Use a stock adjustment.")
    z = min(end, b.today)
    have = ledger.balance(b, "stock", z)
    if v is None:
        return win("stock", "Closing stock", [field("x", "In the books now", "show", text=fm(have)), field("v", "Value of the closing stock", "money", "", must=True, help="Cost or net realisable value, whichever is lower (AS 2)"), field("n", "Notes", "area", "Closing stock as counted")],
                   note=f"One entry on {date(z)}: the stock in the books becomes what was counted. The difference goes to Cost of Goods Sold.")
    want = D(v.get("v"))
    if want < 0:
        stop("The value cannot be below zero", "v")
    diff = r2(want - have)
    if not diff:
        return {"toast": "The books show this stock already"}
    doc = store.put(b, {"t": "journal", "no": store.next_number(b, "journal", z), "date": z, "vt": "Journal", "status": "Pending Approval" if a.waits else "Published", "notes": str(v.get("n") or "Closing stock")[:500], "clstock": 1,
                        "lines": [{"acc": "stock", "dr": max(diff, ZERO), "cr": max(-diff, ZERO)}, {"acc": "cogs", "dr": max(-diff, ZERO), "cr": max(diff, ZERO)}]})
    store.log(b, "create", f"Closing stock {fm(want)} on {date(z)}", "journals", doc.key, doc.number)
    return {"toast": connect._said(doc), "go": f"journals/{doc.key}"}


# ------------------------------------------------ closing

def owners(b: Books) -> list[dict]:
    """Name, ratio, ledger for the profit, interest on capital in percent, remuneration of the year."""
    have = b.setting("partners")
    if have:
        return have
    cap = b.accounts.get("partcap") or b.accounts.get("owner")
    return [{"name": b.book.org.get("name") or b.book.client.name if kind(b) == "owner" else "", "ratio": "100", "acc": cap.key if cap else "", "int": "", "rem": ""}]


def share(b: Books, rows: list[dict], start: dt.date, z: dt.date) -> dict:
    """What each one gets: interest, remuneration, share of the profit that is left."""
    net = ledger.profit_and_loss(b, start, z)["net"]
    before, out = ledger.balances(b, start - ONE), []
    for r in rows:
        opening = max(-before.get(r["acc"], ZERO), ZERO)  # a capital that is overdrawn earns no interest
        out.append({**r, "opening": opening, "interest": r2(opening * D(r.get("int")) / 100), "pay": r2(D(r.get("rem")))})
    cost = sum((x["interest"] + x["pay"] for x in out), ZERO)
    left, rest = r2(net - cost), r2(net - cost)
    for n, x in enumerate(out):
        x["share"] = rest if n == len(out) - 1 else r2(left * D(x["ratio"]) / 100)
        rest -= x["share"]
    interest, pay = sum((x["interest"] for x in out), ZERO), sum((x["pay"] for x in out), ZERO)
    had = ledger.moved(b, start, z)  # booked during the year already
    return {"rows": out, "net": net, "left": left, "interest": interest, "pay": pay, "limit": pay_limit(net + had.get("partrem", ZERO) - interest), "all_pay": pay + had.get("partrem", ZERO), "profit": net + had.get("partrem", ZERO) - interest}


def pay_limit(profit: Decimal) -> Decimal:
    """The most remuneration that the income tax law allows a firm, on its book profit (limits are data, CA confirms)."""
    l = spec("limits")["partner_pay"]
    first, low = D(l["first"]), D(l["low"])
    return low if profit <= 0 else max(low, D(l["rate"]) * min(first, profit) / 100) + D(l["above"]) * max(profit - first, ZERO) / 100


def _table(b: Books, v: dict) -> list[dict]:
    names = {x.name: x.key for x in b.accounts.values() if x.type == "Equity"}
    out = []
    for r in v.get("p") or []:
        r = [*(str(x or "").strip() for x in r), "", "", "", "", ""][:5]
        if not any(r):
            continue
        if not r[0] or r[2] not in names or names[r[2]] in ("re", "obo"):
            stop(f"{r[0] or 'A partner'}: enter the name and choose the ledger", "p")
        if not ZERO < D(r[1]) <= 100 or D(r[3]) < 0 or D(r[4]) < 0:
            stop(f"{r[0]}: look at the ratio, the interest and the remuneration", "p")
        out.append({"name": r[0], "ratio": num(D(r[1])), "acc": names[r[2]], "int": num(D(r[3])) if D(r[3]) else "", "rem": num(D(r[4])) if D(r[4]) else ""})
    if not out or sum((D(x["ratio"]) for x in out), ZERO) != 100:
        stop("The ratios together must be 100", "p")
    most = D(spec("limits")["partner_interest"])
    over = next((x for x in out if D(x["int"]) > most), None)
    return out if not over else [*out[:-1], {**out[-1], "over": num(most)}]


def _close(b, a, what, key, start, end, v, ok, why):
    _may_lock(a)
    y, who = name_of(start), kind(b)
    if b.today < end:
        stop(f"The year ends on {date(end)}. It can be closed from that day on.")
    older = year_of(b.book.start)
    while older < start:
        if name_of(older) not in closed(b):
            stop(f"Close the year {name_of(older)} first")
        older = older.replace(year=older.year + 1)
    open_ = [r for r in lines(b, start, end) if r["state"] == "open" and r["key"] != "lock"]
    if open_:
        stop(f"Still open: {open_[0]['text']}" + (f", and {len(open_) - 1} more" if len(open_) > 1 else ""))
    rows, s = None, None
    if who != "none":
        have, equity = owners(b), [x.name for x in b.accounts.values() if x.type == "Equity" and x.active and x.key not in ("re", "obo", "drawings")]
        if v is None:
            cols = [["Name", "text"], ["Profit ratio %", "num"], ["Ledger", "list", equity], ["Interest on capital %", "num"], ["Remuneration, Rs", "money"]][:5 if who == "partners" else 3]
            f = [field("p", "Who gets the profit", "grid", [[x["name"], x["ratio"], b.accounts[x["acc"]].name if x["acc"] in b.accounts else "", x.get("int") or "", x.get("rem") or ""][:5 if who == "partners" else 3] for x in have], cols=cols, add=1 if who == "partners" else None)]
            if "drawings" in b.accounts and ledger.balance(b, "drawings", end) and who == "owner":
                f.append(field("d", f"Move Drawings, {drcr(ledger.balance(b, 'drawings', end))}, to the capital account", "tick", True))
            return win("close", f"Close the year {y}", f, "Go on", wide=860, note=f"Net profit of the year {rs(ledger.profit_and_loss(b, start, end)['net'])}." + (" Interest is worked out on the capital of 1 April. Leave interest and remuneration empty when they are booked already, or when the deed gives none." if who == "partners" else ""))
        rows = _table(b, v)
        over = rows[-1].pop("over", "")
        s = share(b, rows, start, end)
    if "close" not in ok:
        text = [f"Net profit {rs(ledger.profit_and_loss(b, start, end)['net'])}."]
        if s:
            text += [f"{x['name']}: " + ", ".join(t for t in (f"interest {fm(x['interest'])}" if x["interest"] else "", f"remuneration {fm(x['pay'])}" if x["pay"] else "", f"{num(D(x['ratio']))}% of the profit {fm(x['share'])}") if t) for x in s["rows"]]
            if over:
                text.append(f"Interest above {over}% is not allowed as a cost of the firm and is added back in the computation.")
            if who == "partners" and s["all_pay"] > s["limit"]:
                text.append(f"The income tax law allows remuneration of {rs(s['limit'])} on a book profit of {rs(s['profit'])}. The rest is added back in the computation (CA to confirm).")
        else:
            text.append("It goes to Retained Earnings. No entry is needed, the ledgers of the next year start with it.")
        text.append(f"The books are locked up to {date(end)}, and the next year starts with the same balances. Only the Partner can turn this back.")
        raise Ask(ask="sure", title=f"Close the year {y}", text="\n".join(text), yes="Close the year", code="close")
    made = _entries(b, s, end, y, bool(who == "owner" and v.get("d"))) if s else []
    was = {l.part: str(l.date) for l in PeriodLock.objects.select_for_update().filter(book=b.book)}
    for p in options("lockPart"):
        l = PeriodLock.objects.filter(book=b.book, part=p).first() or PeriodLock(book=b.book, part=p, date=end)
        l.date, l.reason, l.open_from, l.open_to = max(l.date, end), f"The year {y} is closed", None, None
        l.save()
    if hasattr(b, "_lock_rows"):
        del b._lock_rows
    _keep(b, closed={**closed(b), y: {"on": date(b.today), "by": store.who(), "docs": [d.key for d in made], "locks": was}}, **({"partners": rows} if rows else {}))
    store.log(b, "yearend", f"The year {y} is closed" + (f", entries {', '.join(d.number for d in made)}" if made else ""), "yearend", y)
    store.bump(b)
    return {"toast": f"The year {y} is closed"}


def _entries(b: Books, s: dict, end: dt.date, y: str, drawings: bool) -> list[Document]:
    made = []
    if s["interest"] or s["pay"]:
        L = [{"acc": acc, "dr": v, "cr": ZERO} for acc, v in (("partint", s["interest"]), ("partrem", s["pay"])) if v]
        L += [{"acc": x["acc"], "dr": ZERO, "cr": x["interest"] + x["pay"], "desc": x["name"]} for x in s["rows"] if x["interest"] + x["pay"]]
        made.append(_post(b, {"date": end, "notes": f"Interest on capital and remuneration of the partners, {y}", "closing": y, "lines": L}))
    if s["left"]:
        L = [{"acc": "re", "dr": max(s["left"], ZERO), "cr": max(-s["left"], ZERO)}] + [{"acc": x["acc"], "dr": max(-x["share"], ZERO), "cr": max(x["share"], ZERO), "desc": f"{x['name']}, {num(D(x['ratio']))}%"} for x in s["rows"] if x["share"]]
        made.append(_post(b, {"date": end, "notes": f"Profit of {y} to the capital accounts", "closing": y, "share": 1, "lines": L}))
    v = ledger.balance(b, "drawings", end) if drawings else ZERO
    if v:
        made.append(_post(b, {"date": end, "notes": f"Drawings of {y} to the capital account", "closing": y, "lines": [{"acc": s["rows"][0]["acc"], "dr": max(v, ZERO), "cr": max(-v, ZERO)}, {"acc": "drawings", "dr": max(-v, ZERO), "cr": max(v, ZERO)}]}))
    return made


def _back(b, a, what, key, start, end, v, ok, why):
    y = name_of(start)
    if a.role != "Partner":
        raise BusinessRuleError("Only the Partner can turn the closing of a year back.", code="no_right", status_code=403)
    done = closed(b).get(y)
    if not done:
        stop(f"The year {y} is not closed")
    later = [k for k in closed(b) if k > y]
    if later:
        stop(f"Turn back {max(later)} first")
    if not why:
        raise Ask(ask="why", title=f"Turn back the closing of {y}", text="Its entries become void and the lock goes back to where it was. This stands in the Exception Report.", yes="Turn back")
    if hasattr(b, "_lock_rows"):
        del b._lock_rows
    had = store._locks(b)
    b._lock_rows = []
    for k in done["docs"]:
        store.change(b, b.document(k), status="Void", void_reason=f"Closing of {y} turned back: {why}"[:300])
    b._lock_rows = had
    for l in PeriodLock.objects.select_for_update().filter(book=b.book):
        if l.part in done["locks"] and l.date == end:
            l.date, l.reason = day(done["locks"][l.part]), f"As before the closing of {y}"
            l.save()
        elif l.date == end:
            l.delete()
    del b._lock_rows
    _keep(b, closed={k: x for k, x in closed(b).items() if k != y})
    store.log(b, "unlock", f"The closing of the year {y} was turned back", "yearend", y, why=why, exception=True)
    store.bump(b)
    return {"toast": f"The year {y} is open again"}


def guard(b: Books, frm: dt.date):
    """A closed year is opened here and not in Transaction Locking: its entries have to go back with it."""
    y = next((k for k in sorted(closed(b)) if dt.date(int(k[:4]) + 1, 3, 31) >= frm), None)
    if y:
        stop(f"The year {y} is closed. Turn the closing back first, in Accountant, Year End.")


__all__ = ["closed", "do", "guard", "kind", "lines", "name_of", "page", "pay_limit", "share", "year"]
