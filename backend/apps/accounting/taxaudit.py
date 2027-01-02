"""
Lists for the tax audit out of the books (brief, I4): cash above the limit, micro and small enterprises paid after their last day, TDS that
was not deducted or not paid, depreciation by block, loans in cash. They are working papers: a CA decides what goes into the report.
Limits stand in the seed (`limits`), the rates of the blocks in the list of the blocks.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field as dc
from decimal import Decimal

from . import connect, gstbooks as gst, lists, openitems, out, store
from .access import Access
from .books import Books, day
from .forms import stop
from .models import Allocation, Asset, Document, EntryLine
from .periods import months
from .records import note, table
from .spec import options, spec
from .sums import D, ZERO, r2
from .text import date, fm, month
from .yearend import name_of

ONE = dt.timedelta(1)
LOANS = ("Long Term Liability", "Other Liability", "Other Current Liability", "Other Current Asset", "Other Asset")


@dataclass
class Part:
    key: str
    title: str
    cols: list[str]
    rows: list = dc(default_factory=list)  # (where it leads, the cells)
    note: str = ""
    sums: tuple = ()  # the columns with a total


def _law(name: str):
    return D(spec("limits")[name])


def _go(d: Document) -> str:
    return f"{lists.PG[d.kind]}/{d.key}" if d.kind in lists.PG else ""


def cash(b: Books, a: Access, start, to) -> Part:
    limit = D(b.setting("cash_limit", _law("cash_day")))
    got: dict = {}
    names = [k for k, x in b.accounts.items() if x.type == "Cash"]
    for d in gst.docs(b, ("expense", "payment"), start, to):
        if d.data.get("via") in names:
            p = b.party_of.get(d.party_id)
            r = got.setdefault((d.date, d.data.get("cash10") or (p.name if p else "") or d.data.get("notes") or "Not named"), [p.pan if p else "", [], ZERO, d])
            r[1].append(d.number or d.data.get("ref") or "")
            r[2] += r2(d.total * d.fx)
    return Part("cash", f"Cash above Rs {fm(limit).removesuffix('.00')} to one person on one day", ["Date", "Paid to", "PAN", "Entries", "Amount"],
                [(_go(r[3]), [k[0], k[1], r[0], ", ".join(x for x in r[1] if x), r[2]]) for k, r in sorted(got.items(), key=lambda x: (x[0][0], x[0][1])) if r[2] > limit], spec("reportNotes")["cash10"], (4,))


def small(b: Books, a: Access, start, to) -> Part:
    """What is not paid at the end of the year although its last day is over, and what was paid late in the year."""
    who = {p.pk: p for p in b.parties.values() if openitems.is_small(b, p.pk)}
    ds = list(Document.objects.filter(book=b.book, kind__in=("bill", "opbill"), party__in=who, date__lte=to).exclude(status__in=lists.HOLD).order_by("date", "id"))
    left = {o.doc.pk: o.left for o in openitems.debts(b, "ap", to)}
    paid: dict = defaultdict(list)
    for t, on, n in Allocation.objects.filter(target__in=ds, date__lte=to).exclude(via__status__in=lists.HOLD).values_list("target_id", "date", "amount"):
        paid[t].append((on, n))
    rows = []
    for d in ds:
        p = who[d.party_id]
        ms, open_ = p.data.get("msme") or {}, r2(left.get(d.pk, ZERO) * d.fx)
        last = d.date + dt.timedelta(int(ms.get("days") or _law("msme_days")))
        late = r2(sum((n for on, n in paid[d.pk] if on > last and on >= start), ZERO) * d.fx)
        over = open_ if last < to else ZERO
        if over or late:
            days = ((to if over else max(on for on, _ in paid[d.pk])) - last).days
            rows.append((_go(d), [p.name, ms.get("udyam") or "", d.number, d.date, last, days, late, over]))
    return Part("small", "Micro and small enterprises paid after the last day", ["Supplier", "Udyam number", "Bill#", "Bill Date", "Last day to pay", "Days late", "Paid late in the year", "Not paid, not allowed this year"], rows, spec("reportNotes")["msme"], (6, 7))


def _usual(b: Books, d: Document) -> str:
    p = b.party_of.get(d.party_id)
    return (p.data.get("tds") if p else "") or next((spec("tdsAccounts")[b.account_of[l.account_id].key] for l in d.lines.all() if l.account_id and b.account_of[l.account_id].key in spec("tdsAccounts")), "")


def not_deducted(b: Books, a: Access, start, to) -> Part:
    got: dict = {}
    for d in gst.docs(b, ("bill", "expense"), start, to):
        code = "" if d.tds else _usual(b, d)
        if code:
            r = got.setdefault((d.party_id, code), [0, ZERO, d, d.date])
            r[0] += 1
            r[1] += r2(d.sub * d.fx)
            r[3] = max(r[3], d.date)
    rows = []
    for (p, code), r in got.items():
        x = b.party_of.get(p)
        rows.append((f"vendors/{x.key}" if x and r[0] > 1 else _go(r[2]), [x.name if x else "Not named", x.pan if x else "", lists.tds_text(code), r[0], r[3], r[1]]))
    part = _law("tds_not_allowed")
    return Part("notds", "TDS not deducted", ["Paid to", "PAN", "Section", "Entries", "Last entry", "Amount without TDS"], sorted(rows, key=lambda r: -r[1][5]),
                f"Entries of a party with a usual section, or on a ledger that is usually paid with TDS, without TDS. Below the limit of the section for the year no TDS is needed: look at each line. Where it was needed, {part}% of the amount is not allowed until the tax is paid (to residents).", (5,))


def not_paid(b: Books, a: Access, start, to) -> Part:
    rows = []
    for m in months(start, to):
        tax = connect._deducted(b, m)
        if not tax:
            continue
        papers, last, rest = connect._taxpaid(b, "tdsfor", m), connect.pay_by(m), tax
        for j in papers:
            n = connect._booked([j], "tdspay")
            rest -= n
            if n and j.date > last:
                rows.append((_go(j), [month(m), tax, last, j.date, (j.date - last).days, n, ZERO]))
        if rest > 0 and last <= b.today:
            rows.append((f"tds?m={m:%Y-%m}", [month(m), tax, last, "Not paid", (b.today - last).days, ZERO, rest]))
    return Part("tdslate", "TDS deducted, not paid or paid late", ["Month", "Deducted", "Last day", "Paid on", "Days late", "Paid late", "Not paid"], rows, "Interest for late payment is worked out in the TDS module. Tax that is paid before the last day of the income tax return keeps the cost allowed.", (5, 6))


# ------------------------------------------------ depreciation by block

def blocks_of(b: Books) -> list[tuple[str, Decimal]]:
    return [(n, D(m[1])) for n in options("itBlock") if (m := re.search(r"(\d+(?:\.\d+)?)%\s*$", n))]


def _year_end(start: dt.date) -> dt.date:
    return start.replace(year=start.year + 1) - ONE


def worked(b: Books, start: dt.date, to: dt.date) -> dict[str, dict]:
    """Each block for the year that begins on `start`. The value at the beginning is typed for the first year, then it follows by itself."""
    first = store.year_of(b.book.start)
    typed = (b.setting("blocks") or {}).get(name_of(start)) or {}
    before = worked(b, start.replace(year=start.year - 1), start - ONE) if start > first else {}
    end, out_ = _year_end(start), {}
    mine = defaultdict(list)
    for x in Asset.objects.filter(book=b.book).exclude(status="Draft"):
        mine[x.data.get("block") or ""].append(x)
    for name, rate in blocks_of(b):
        r = {"rate": rate, "open": D(typed[name]) if name in typed else before.get(name, {}).get("close", ZERO), "full": ZERO, "half": ZERO, "sold": ZERO, "missing": False, "left": 0, "gone": 0}
        for x in mine[name]:
            bought = day(x.data.get("bought")) or x.date
            used, gone = day(x.data.get("use")) or x.date, day(x.data.get("gone"))
            if bought > to or gone and gone < start:
                continue
            if bought < start:
                r["missing"] |= start == first and name not in typed
            elif used <= to:
                r["full" if (end - used).days + 1 >= _law("use_days") else "half"] += x.cost
            if gone and gone <= to:
                r["sold"] += D(x.data.get("price"))
                r["gone"] += 1
            else:
                r["left"] += 1
        whole = r["open"] + r["full"] + r["half"] - r["sold"]
        half = min(r["half"], max(whole, ZERO))  # what was sold is taken from the older part first
        r["gain"] = whole if whole < 0 or r["gone"] and not r["left"] else ZERO  # below zero a gain, above a loss
        r["dep"] = ZERO if r["gain"] else r2((max(whole, ZERO) - half) * rate / 100 + half * rate / 200)
        r["close"] = ZERO if r["gain"] else max(whole, ZERO) - r["dep"]
        if any(r[k] for k in ("open", "full", "half", "sold", "missing")):
            out_[name] = r
    return out_


def depreciation(b: Books, a: Access, start, to) -> Part:
    got, rows, say = worked(b, start, to), [], []
    for n, r in got.items():
        rows.append(("", [n, r["open"], r["full"], r["half"], r["sold"], r["dep"], r["close"]]))
        if r["missing"]:
            say.append(f"{n}: there are assets from before {date(start)}, so type the value of the block at the beginning of the year")
        if r["gain"]:
            say.append(f"{n}: sold for more than the block, short term capital gain {fm(-r['gain'])}" if r["gain"] < 0 else f"{n}: no asset is left, short term capital loss {fm(r['gain'])}")
    half = f"Used for less than {_law('use_days')} days in the year: half the rate. Additional depreciation is not worked out here."
    return Part("blocks", "Depreciation by block for income tax", ["Block", "Value at the beginning", "Bought, full rate", "Bought, half rate", "Sold for", "Depreciation", "Value at the end"], rows, ". ".join([*say, half]), (1, 2, 3, 4, 5, 6))


def loans(b: Books, a: Access, start, to) -> Part:
    """Loans and deposits taken, given back or given in cash: entries that touch a cash ledger and a ledger of loans."""
    limit = _law("loan_cash")
    cash_, names = [x.pk for x in b.accounts.values() if x.type == "Cash"], {x.pk: x for x in b.accounts.values() if x.type in LOANS and (re.search("loan|deposit|borrow", x.name, re.I) or x.line in ("lsecb", "lseco", "lunb", "luno", "ltb", "stb"))}
    if not names or not cash_:
        return Part("loans", "Loans and deposits in cash", ["Date", "Ledger", "Person", "Entry", "Taken", "Repaid or given"], [], _loan_note(limit), (4, 5))
    with_cash = EntryLine.objects.filter(book=b.book, entry__live=True, account__in=cash_, date__gte=start, date__lte=to).values("entry_id")
    got: dict = {}
    for l in EntryLine.objects.filter(entry__in=with_cash, account__in=names).select_related("entry__document").order_by("date", "id"):
        r = got.setdefault((l.date, l.account_id, l.party_id), [l.entry, ZERO, ZERO])
        r[1] += l.credit
        r[2] += l.debit
    return Part("loans", "Loans and deposits in cash", ["Date", "Ledger", "Person", "Entry", "Taken", "Repaid or given"],
                [(_go(r[0].document) if r[0].document_id else "", [k[0], names[k[1]].name, b.party_of[k[2]].name if k[2] in b.party_of else "", r[0].number, r[1], r[2]]) for k, r in got.items() if max(r[1], r[2]) >= limit], _loan_note(limit), (4, 5))


def _loan_note(limit) -> str:
    return f"Rs {fm(limit).removesuffix('.00')} or more in cash, taken or repaid (old sections 269SS and 269T). Smaller amounts count together with what is open with the same person: look at the ledger."


PARTS = (cash, small, not_deducted, not_paid, depreciation, loans)


def parts(b: Books, a: Access, start, to) -> list[Part]:
    return [f(b, a, start, to) for f in PARTS]


def _cell(v) -> str:
    return fm(v) if isinstance(v, Decimal) else date(v) if isinstance(v, dt.date) else str(v)


def _right(p: Part, n: int) -> bool:
    return n in p.sums or p.cols[n] in ("Days late", "Entries", "Deducted") and any(isinstance(r[1][n], (int, Decimal)) for r in p.rows)


def shown(b: Books, a: Access, start, to) -> list[dict]:
    out_ = []
    for p in parts(b, a, start, to):
        rows = [{"go": go, "v": [_cell(c) for c in v]} for go, v in p.rows]
        if p.sums and len(rows) > 1:
            rows.append({"sum": 1, "v": ["Total" if not n else fm(sum((r[1][n] for r in p.rows), ZERO)) if n in p.sums else "" for n in range(len(p.cols))]})
        out_ += [table([(c, "r") if _right(p, n) else c for n, c in enumerate(p.cols)], rows, title=p.title, empty="None in this year."), note(p.note)]
    return out_


def sheets(b: Books, a: Access, start, to) -> list[tuple[str, out.Sheet]]:
    made = []
    for p in parts(b, a, start, to):
        lines = [out.Line(list(v)) for _, v in p.rows]
        if p.sums and lines:
            lines.append(out.Line(["Total", *(out.made_of(sum((r[1][n] for r in p.rows), ZERO), [(1, None, i, n) for i in range(len(p.rows))]) if n in p.sums else "" for n in range(1, len(p.cols)))], True))
        made.append((f"audit_{p.key}", out.Sheet(p.title, [b.book.org.get("name") or b.book.client.name, p.title, f"{date(start)} to {date(to)}"], [(c, _right(p, n)) for n, c in enumerate(p.cols)], lines or [out.Line(["None in this year"])], [p.note])))
    return made


def opening(b: Books, a: Access, key, start, to, v, ok):
    """The values of the blocks at the beginning of a year, as in the last income tax return."""
    from .actions import field, win
    all_ = b.setting("blocks") or {}
    have, got = all_.get(name_of(start)) or {}, worked(b, start, to)
    if v is None:
        return win("blocks", f"Blocks on {date(start)}", [field(n, n, "money", have.get(n, got[n]["open"] if n in got and got[n]["open"] else "")) for n, _ in blocks_of(b)], "Save", wide=640,
                   note="Written down value of each block at the beginning of the year, from the last income tax return." + ("" if start == store.year_of(b.book.start) else " An empty field takes the value at the end of the year before."))
    new = {}
    for n, _ in blocks_of(b):
        if str(v.get(n) or "").strip():
            x = r2(D(v[n]))
            if x < 0:
                stop("The value of a block is not below zero", n)
            if start == store.year_of(b.book.start) or x != got.get(n, {}).get("open", ZERO) or n in have:
                new[n] = str(x)
    b.book.settings = {**b.book.settings, "blocks": {**all_, name_of(start): new}}
    b.book.save()
    store.log(b, "edit", f"Values of the income tax blocks on {date(start)}", "final", old=have, new=new)
    return {"toast": "Saved"}


__all__ = ["opening", "parts", "sheets", "shown", "worked"]
