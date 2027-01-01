"""
GST out of the books: the tables of GSTR-1 and GSTR-3B of a period, and the ledgers of one month with their set-off (brief, I1, I2).
A row of a table is a dict {n documents, net, i, c, s, x cess}.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from django.db.models import Count, F, Q, Sum

from . import ledger
from .assets import month_end
from .books import Books, HOLD
from .models import Allocation, Document, DocumentLine, EntryLine
from .spec import spec
from .sums import D, ZERO, allowed, r2

TABLES = [["4A", "4A, B2B invoices"], ["5", "5, B2C large invoices"], ["6A", "6A, Exports"], ["6B", "6B, Supplies to SEZ"], ["6C", "6C, Deemed exports"], ["7", "7, B2C small"],
          ["8", "8, Nil rated, exempted and non GST"], ["9B R", "9B, Credit and debit notes, registered"], ["9B U", "9B, Credit and debit notes, unregistered"], ["11A", "11A, Advances received"],
          ["11B", "11B, Advances adjusted"]]


def row() -> dict:
    return {"n": 0, "net": ZERO, "i": ZERO, "c": ZERO, "s": ZERO, "x": ZERO}


def add(t: dict, k: str, n=0, net=ZERO, i=ZERO, c=ZERO, s=ZERO, x=ZERO):
    r = t.setdefault(k, row())
    for name, v in (("n", n), ("net", net), ("i", i), ("c", c), ("s", s), ("x", x)):
        r[name] += v


def docs(b: Books, kinds, start, to, cc: str = "") -> list[Document]:
    """What counts in the books in a period, in the order of its days."""
    q = Document.objects.filter(book=b.book, kind__in=kinds, date__gte=start, date__lte=to).exclude(status__in=HOLD)
    return list((q.filter(Q(cost_centre=cc) | Q(lines__cost_centre=cc)).distinct() if cc else q).order_by("date", "id"))


def lines_of(ds: list[Document]) -> dict[int, list[DocumentLine]]:
    out = defaultdict(list)
    for l in DocumentLine.objects.filter(document__in=ds).order_by("document_id", "n"):
        out[l.document_id].append(l)
    return out


def table_of(b: Books, d: Document) -> str:
    """The table of GSTR-1 an invoice belongs to."""
    p = b.party_of.get(d.party_id)
    t = p.treatment if p else ""
    if re.search("Economic|SEZ", t):
        return "6B"
    if t == "Overseas":
        return "6A"
    if "Deemed" in t:
        return "6C"
    if p and p.gstin:
        return "4A"
    return "5" if d.inter and d.total * d.fx > D(spec("limits")["b2c_large"]) else "7"


def advance_tax(d: Document, amount) -> tuple:
    rate = D(d.data.get("adv"))
    tax = r2(amount * rate / (100 + rate))
    half = r2(tax / 2)
    return amount - tax, *((tax, ZERO, ZERO) if d.inter else (ZERO, half, tax - half))


def used_by(b: Books, sources, to: dt.date) -> dict:
    """What an advance settled on its own paper: that part is no advance any more."""
    return dict(Allocation.objects.filter(source__in=sources, via=F("source"), date__lte=to).values_list("source_id").annotate(v=Sum("amount")))


def gstr1(b: Books, start: dt.date, to: dt.date) -> dict[str, dict]:
    t: dict = {}
    inv = docs(b, ("invoice",), start, to)
    ls = lines_of(inv)
    for d in inv:
        free = sum((l.net for l in ls[d.pk] if l.gst is None or l.gst == 0), ZERO)
        zero = bool(d.data.get("lut")) or table_of(b, d) in ("6A", "6B")
        if zero:
            free = ZERO
        if d.sub - free or zero:
            debit = d.data.get("itype") == "Debit Note"  # table 9B is less by it: the row there says what the notes take away
            k, s = ("9B R" if b.party_of[d.party_id].gstin else "9B U", -1) if debit and not zero else (table_of(b, d), 1)
            add(t, k, 1, s * r2((d.sub - free) * d.fx), s * r2(d.igst * d.fx), s * r2(d.cgst * d.fx), s * r2(d.sgst * d.fx), s * r2(d.cess * d.fx))
        if free:
            add(t, "8", 1, r2(free * d.fx))
    for d in docs(b, ("creditnote",), start, to):
        p = b.party_of.get(d.party_id)
        add(t, "9B R" if p and p.gstin else "9B U", 1, r2(d.sub * d.fx), r2(d.igst * d.fx), r2(d.cgst * d.fx), r2(d.sgst * d.fx), r2(d.cess * d.fx))
    adv = [d for d in docs(b, ("receipt",), start, to) if d.data.get("adv") and not d.data.get("bounced")]
    own = used_by(b, adv, to)
    for d in adv:
        rest = d.total - own.get(d.pk, ZERO)
        if rest > 0:
            net, i, c, s = advance_tax(d, rest)
            add(t, "11A", 1, net, i, c, s)
    for a in Allocation.objects.filter(book=b.book, via__kind__in=("apply", "refund"), source__kind="receipt", date__gte=start, date__lte=to).exclude(via__status__in=HOLD).select_related("source"):
        if a.source.data.get("adv"):
            net, i, c, s = advance_tax(a.source, a.amount)
            add(t, "11B", 1, net, i, c, s)
    return t


def gstr3b(b: Books, start: dt.date, to: dt.date) -> dict[str, dict]:
    t = {k: row() for k in ("a", "b", "c", "d", "e", "A1", "A2", "A3", "A4", "A5", "B1", "B2", "C")}
    g = gstr1(b, start, to)

    def take(k, src, sign=1):
        if src in g:
            add(t, k, **{x: sign * v for x, v in g[src].items()})
    for k in ("4A", "5", "7", "6C", "11A"):
        take("a", k)
    for k in ("9B R", "9B U", "11B"):
        take("a", k, -1)
    take("b", "6A"); take("b", "6B"); take("c", "8")
    buy = docs(b, ("bill", "expense", "vendorcredit"), start, to)
    ls = lines_of(buy)
    for d in buy:
        s = -1 if d.kind == "vendorcredit" else 1
        if d.data.get("rcm"):
            add(t, "d", 1, r2(d.sub * d.fx), d.igst, d.cgst, d.sgst, d.cess)
            p = b.party_of.get(d.party_id)
            add(t, "A2" if p and p.treatment == "Overseas" else "A3", 0, ZERO, d.igst, d.cgst, d.sgst, d.cess)
        for l in ls[d.pk]:
            x = r2(l.net * D(l.data.get("cess")) / 100)
            if not (l.igst or l.cgst or l.sgst):
                continue
            if not d.data.get("rcm"):
                add(t, "A5", 0, ZERO, s * l.igst * d.fx, s * l.cgst * d.fx, s * l.sgst * d.fx, s * x)
            if not allowed(l.itc):
                add(t, "B1", 0, ZERO, s * l.igst * d.fx, s * l.cgst * d.fx, s * l.sgst * d.fx, s * x)
    for d in docs(b, ("boe",), start, to):
        add(t, "A1", 0, ZERO, D(d.data.get("igst")) or d.igst, x=D(d.data.get("cess")))
    lost = EntryLine.objects.filter(book=b.book, entry__live=True, entry__kind="adjust", date__gte=start, date__lte=to, account__key__in=("icgst", "isgst", "iigst"))
    for r in lost.values("account__key").annotate(v=Sum(F("credit") - F("debit"))):
        add(t, "B1", **{{"iigst": "i", "icgst": "c", "isgst": "s"}[r["account__key"]]: r["v"]})
    for k in ("i", "c", "s", "x"):
        t["C"][k] = t["A1"][k] + t["A2"][k] + t["A3"][k] + t["A4"][k] + t["A5"][k] - t["B1"][k] - t["B2"][k]
    return t


# ------------------------------------------------ the ledgers of one month

OUT, INN, RCM = {"i": "oigst", "c": "ocgst", "s": "osgst"}, {"i": "iigst", "c": "icgst", "s": "isgst"}, {"i": "rigst", "c": "rcgst", "s": "rsgst"}
IN, FULL = {"i": "IGST", "c": "CGST", "s": "SGST"}, D(10) ** 15


def month(b: Books, m: dt.date) -> dict:
    """One month by the ledgers, without its own set-off entry, and how the credit is used: IGST first and in full, then CGST, then SGST (I2)."""
    a, z = m.replace(day=1), month_end(m)
    q = EntryLine.objects.filter(book=b.book, entry__live=True, date__gte=a, date__lte=z, account__key__in=[*OUT.values(), *INN.values(), *RCM.values()])
    done = Document.objects.filter(book=b.book, kind="journal", data__gstset=f"{a:%Y-%m}").exclude(status="Void").first()
    sets = Document.objects.filter(book=b.book, kind="journal", data__has_key="gstset").exclude(status__in=HOLD).values_list("pk", flat=True)
    got = {r["account__key"]: r["v"] for r in q.exclude(entry__document__in=list(sets)).values("account__key").annotate(v=Sum(F("debit") - F("credit")))}
    val = lambda keys, sign: {k: sign * got.get(acc, ZERO) for k, acc in keys.items()}  # noqa: E731
    before = ledger.balances(b, a - dt.timedelta(1))
    x = {"out": val(OUT, -1), "itc": val(INN, 1), "rcm": val(RCM, -1), "open": {k: before.get(acc, ZERO) for k, acc in INN.items()}, "use": [], "done": done}
    owe, have = dict(x["out"]), {k: x["open"][k] + x["itc"][k] for k in IN}

    def pay(f, t, v=FULL):
        v = r2(min(v, have[f], owe[t]))
        if v > 0:
            have[f] -= v; owe[t] -= v
            x["use"].append((f, t, v))
    pay("i", "i")
    short_c, short_s = max(ZERO, owe["c"] - have["c"]), max(ZERO, owe["s"] - have["s"])
    if have["i"] > 0:
        w = min(have["i"], short_c + short_s)
        if w > 0:
            wc = r2(w * short_c / (short_c + short_s))
            pay("i", "c", wc); pay("i", "s", w - wc)
        pay("i", "c", r2(have["i"] / 2)); pay("i", "s"); pay("i", "c")
    pay("c", "c"); pay("s", "s"); pay("c", "i"); pay("s", "i")
    return {**x, "cash": owe, "left": have, "total": sum(owe.values(), ZERO) + sum(x["rcm"].values(), ZERO)}


def numbers_issued(b: Books, start, to) -> tuple[int, int]:
    """Table 13: invoices with a number, and how many of them were cancelled."""
    got = Document.objects.filter(book=b.book, kind="invoice", date__gte=start, date__lte=to).exclude(status__in=("Draft", "Pending Approval", "Rejected")).exclude(number="").aggregate(n=Count("pk"), v=Count("pk", filter=Q(status="Void")))
    return got["n"], got["v"]


def in_2b(b: Books, bills: list[Document]) -> dict[int, object]:
    """Input tax of each bill as it stands in GSTR-2B; None where no GSTR-2B of its month is there."""
    if b.book.demo:
        said = b.setting("g2b") or {}
        return {d.pk: D(said[d.number]) if d.number in said else d.cgst + d.sgst + d.igst + d.cess for d in bills}
    return {}
