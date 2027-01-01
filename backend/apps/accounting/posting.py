"""
The double entry behind each document (brief, H1) and how it is written.

  lines_of(b, d, sums, cost)   the lines for one document, debit and credit, by the keys of the ledgers
  Writer                       writes entries. An entry is never changed: another version turns the old lines back and writes the
                               new ones with the same date, in one transaction. Only the last one is live; reports read live entries
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import connection

from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError

from .books import Books, HOLD, day
from .models import Document, Entry, EntryLine
from .sums import D, Sums, ZERO, calc, r2

NAME = {"invoice": "Invoice", "creditnote": "Credit Note", "receipt": "Customer Payment", "bill": "Bill", "expense": "Expense", "payment": "Vendor Payment",
        "vendorcredit": "Vendor Credit", "journal": "Journal", "transfer": "Transfer Fund", "apply": "Advance applied", "refund": "Refund",
        "adjust": "Inventory Adjustment", "boe": "Bill of Entry"}
VOUCHER = {"invoice": "Sales", "creditnote": "Credit Note", "receipt": "Receipt", "bill": "Purchase", "expense": "Payment", "payment": "Payment",
           "vendorcredit": "Debit Note", "transfer": "Contra", "apply": "Journal", "refund": "Payment", "adjust": "Stock Journal", "boe": "Payment", "journal": "Journal"}
POSTED = set(NAME)


@dataclass
class L:
    acc: str
    dr: Decimal = ZERO
    cr: Decimal = ZERO
    party: str | None = None
    cc: str = ""
    note: str = ""
    ref: str = ""


@dataclass
class Draft:
    """An entry that is to be written."""
    doc: Document | None
    part: str
    date: dt.date
    type: str
    voucher: str
    lines: list[L]
    kind: str = ""
    number: str = ""
    ref: str = ""
    text: str = ""
    turns: Entry | None = None
    live: bool = True
    version: int = 1


class _Lines:
    def __init__(self):
        self.all: list[L] = []

    def dr(self, acc, value, **x):
        v = r2(D(value))
        if v:
            self.all.append(L(acc, v if v > 0 else ZERO, -v if v < 0 else ZERO, **x))

    def cr(self, acc, value, **x):
        self.dr(acc, -D(value), **x)


def lines_of(b: Books, d: dict, a: Sums | None = None, cost: dict[int, Decimal] | None = None) -> list[L]:
    a, cost, e = a or calc(d), cost or {}, _Lines()
    t, p, fx = d["t"], d.get("party"), D(d.get("fx")) or Decimal(1)
    rows, cc = d.get("lines") or [], d.get("cc") or ""
    fn = globals().get(f"_{t}")
    if fn:
        fn(b, d, a, cost, e, p, fx, rows, cc)
    return e.all


def _sale(b, d, a, cost, e, p, fx, rows, cc, s):
    e.dr("ar", s * a.total * fx, party=p)
    for n, l in enumerate(rows):
        item = b.items.get(l.get("item"))
        e.cr(l.get("acc") or (item.income.key if item and item.income else "sales"), s * a.lines[n].net * fx, cc=l.get("cc") or cc)
    e.cr("ship", s * a.ship * fx)
    e.cr("ocgst", s * a.cg * fx); e.cr("osgst", s * a.sg * fx); e.cr("oigst", s * a.ig * fx); e.cr("ocess", s * a.cess * fx)
    e.cr("tcspay", s * a.tcs * fx)
    e.cr("roundoff", s * (a.round + a.adj) * fx)


def _invoice(b, d, a, cost, e, p, fx, rows, cc):
    _sale(b, d, a, cost, e, p, fx, rows, cc, 1)
    for n in range(len(rows)):
        if n in cost:
            e.dr("cogs", -cost[n]); e.cr("stock", -cost[n])


def _creditnote(b, d, a, cost, e, p, fx, rows, cc):
    _sale(b, d, a, cost, e, p, fx, rows, cc, -1)
    if d.get("back"):
        for n in range(len(rows)):
            if n in cost:
                e.dr("cogs", -cost[n]); e.cr("stock", -cost[n])


def _purchase(b, d, a, cost, e, p, fx, rows, cc, s):
    for n, l in enumerate(rows):
        x, item = a.lines[n], b.items.get(l.get("item"))
        key = "stock" if item and item.track else l.get("acc") or (item.expense.key if item and item.expense else "cogs")
        if not x.landed:
            e.dr(key, s * (x.net * fx + (ZERO if x.ok else x.tax * fx) + x.extra * fx), cc=l.get("cc") or cc)
        if x.ok:
            e.dr("icgst", s * x.c * fx); e.dr("isgst", s * x.s * fx); e.dr("iigst", s * x.i * fx); e.dr("icess", s * x.x * fx)
    e.dr("tcsrec", s * a.tcs * fx)
    e.dr("roundoff", s * (a.round + a.adj) * fx)
    if d.get("rcm"):
        e.cr("rcgst", s * a.cg); e.cr("rsgst", s * a.sg); e.cr("rigst", s * a.ig)
    e.cr("tdspay", s * a.tds, party=p)


def _bill(b, d, a, cost, e, p, fx, rows, cc):
    _purchase(b, d, a, cost, e, p, fx, rows, cc, 1)
    e.cr("ap", a.due * fx, party=p)


def _vendorcredit(b, d, a, cost, e, p, fx, rows, cc):
    _purchase(b, d, a, cost, e, p, fx, rows, cc, -1)
    e.cr("ap", -a.total * fx, party=p)
    for n, l in enumerate(rows):  # goods go out at the cost of their own lot; another price on the paper is a difference in cost
        item, x = b.items.get(l.get("item")), a.lines[n]
        if item and item.track:
            gap = r2(x.net * fx + (ZERO if x.ok else x.tax * fx)) + cost.get(n, ZERO)
            e.dr("stock", gap); e.cr("cogs", gap)


def _expense(b, d, a, cost, e, p, fx, rows, cc):
    _purchase(b, d, a, cost, e, p, fx, rows, cc, 1)
    e.cr(d["via"], a.due * fx)


def _fx_of(b, key):
    doc = b.document(key)
    return doc.fx if doc else Decimal(1)


def _tax_in(d, value):
    """GST inside an advance."""
    rate = D(d.get("adv"))
    return r2(value * rate / (100 + rate))


def _receipt(b, d, a, cost, e, p, fx, rows, cc):
    give = d.get("alloc") or []
    used, tds, amt = sum((D(x["amt"]) for x in give), ZERO), sum((D(x.get("tds")) for x in give), ZERO), D(d.get("amt"))
    book = sum((r2((D(x["amt"]) + D(x.get("tds"))) * _fx_of(b, x["to"])) for x in give), ZERO)
    e.dr(d["to"], amt * fx - D(d.get("chg")))
    e.dr("bankchg", d.get("chg"))
    e.dr("tdsrec", tds, party=p)
    e.cr("ar", book, party=p)
    rest = r2(amt - used)
    e.cr("custadv", rest * fx, party=p)
    if d.get("cur"):
        e.cr("fx", used * fx + tds - book)
    if d.get("adv"):
        tax = _tax_in(d, rest)
        e.dr("gstadv", tax)
        _output(e, d, tax)


def _output(e, d, tax):
    if d.get("inter"):
        e.cr("oigst", tax)
    else:
        half = r2(tax / 2)
        e.cr("ocgst", half); e.cr("osgst", tax - half)


def _payment(b, d, a, cost, e, p, fx, rows, cc):
    give = d.get("alloc") or []
    used, amt = sum((D(x["amt"]) for x in give), ZERO), D(d.get("amt"))
    book = sum((r2(D(x["amt"]) * _fx_of(b, x["to"])) for x in give), ZERO)
    e.dr("ap", book, party=p)
    e.dr("vendadv", (amt - used) * fx, party=p)
    if d.get("cur"):
        e.dr("fx", used * fx - book)
    tds = D((d.get("tds") or {}).get("amt"))
    e.cr("tdspay", tds, party=p)
    e.cr(d["via"], amt * fx - tds)


def _apply(b, d, a, cost, e, p, fx, rows, cc):
    """Something that was open is used for a document later: an advance; a credit note needs no entry, both stand in the same ledger."""
    source, amt = b.document(d["from"]), D(d["amt"])
    if source.kind == "receipt":
        e.dr("custadv", amt * source.fx, party=p)
        e.cr("ar", amt * _fx_of(b, d["to"]), party=p)
        if source.currency != "INR":
            e.cr("fx", amt * source.fx - r2(amt * _fx_of(b, d["to"])))
        if source.data.get("adv"):  # the tax on the advance is turned back (GSTR-1, 11B)
            tax = _tax_in(source.data, amt)
            e.cr("gstadv", tax)
            _output(e, {"inter": source.inter}, -tax)
    elif source.kind == "payment":
        e.dr("ap", amt * _fx_of(b, d["to"]), party=p)
        e.cr("vendadv", amt * source.fx, party=p)
        if source.currency != "INR":
            e.dr("fx", r2(amt * source.fx) - r2(amt * _fx_of(b, d["to"])))


def _refund(b, d, a, cost, e, p, fx, rows, cc):
    source, amt = b.document(d["from"]), D(d["amt"])
    if source.kind in ("creditnote", "receipt"):
        e.dr("custadv" if source.kind == "receipt" else "ar", amt, party=p)
        e.cr(d["via"], amt)
        if source.kind == "receipt" and source.data.get("adv"):
            tax = _tax_in(source.data, amt)
            e.cr("gstadv", tax)
            _output(e, {"inter": source.inter}, -tax)
    else:
        e.dr(d["via"], amt)
        e.cr("vendadv" if source.kind == "payment" else "ap", amt, party=p)


def _transfer(b, d, a, cost, e, p, fx, rows, cc):
    e.dr(d["to"], d["amt"]); e.cr(d["from"], d["amt"])


def _boe(b, d, a, cost, e, p, fx, rows, cc):
    e.dr("customs", d.get("duty")); e.dr("iigst", d.get("igst")); e.dr("icess", d.get("cess"))
    e.cr(d["via"], D(d.get("duty")) + D(d.get("igst")) + D(d.get("cess")))


def _adjust(b, d, a, cost, e, p, fx, rows, cc):
    for n, l in enumerate(rows):
        if n not in cost:
            continue
        v = -cost[n]  # plus: the stock got less
        e.dr(d["acc"], v); e.cr("stock", v)
        if d.get("itc") and D(l.get("qty")) < 0:
            half = r2(v * D(b.items[l["item"]].gst) / 200)
            e.dr(d["acc"], 2 * half); e.cr("icgst", half); e.cr("isgst", half)


def _journal(b, d, a, cost, e, p, fx, rows, cc):
    for l in rows:
        if D(l.get("dr")) or D(l.get("cr")):
            e.all.append(L(l["acc"], r2(D(l.get("dr")) * fx), r2(D(l.get("cr")) * fx), party=l.get("party"), cc=l.get("cc") or cc, note=l.get("desc") or ""))


def turned(lines: list[L]) -> list[L]:
    return [L(x.acc, x.cr, x.dr, x.party, x.cc, x.note, x.ref) for x in lines]


def drafts_of(b: Books, doc: Document, d: dict, cost: dict | None = None, sums: Sums | None = None) -> list[Draft]:
    """All entries a document has in the books now: the main one, a bounced cheque, a write off."""
    if doc.status in HOLD or doc.kind not in POSTED:
        return []
    who = b.parties.get(d.get("party"))
    x = {"kind": doc.kind, "number": doc.number, "ref": str(d.get("ref") or ""), "text": str(d.get("notes") or (who.name if who else "") or "")}
    lines = lines_of(b, d, sums, cost)
    cc = d.get("cc") or ""
    for l in lines:
        l.cc = l.cc or cc
    out = [Draft(doc, "main", doc.date, NAME[doc.kind], d.get("vt") or VOUCHER[doc.kind], lines, **x)] if lines else []
    if d.get("bounced"):
        out.append(Draft(doc, "bounce", day(d["bounced"]), "Cheque bounced", "Journal", turned(lines), **{**x, "text": "Cheque returned by the bank: " + x["text"]}))
    if d.get("wo"):
        amt = D(d["wo"]["amt"]) * doc.fx
        back = [L("baddebt", r2(amt), cc=cc), L("ar", ZERO, r2(amt), d.get("party"), cc)]
        out.append(Draft(doc, "writeoff", day(d["wo"]["date"]), "Write Off", "Journal", back, **{**x, "text": d["wo"].get("reason") or "Write off"}))
    return out


@dataclass
class Writer:
    """Collects entries and writes them together, with the totals of the days."""
    b: Books
    new: list[Draft] = field(default_factory=list)

    def add(self, draft: Draft):
        for l in draft.lines:
            if l.acc not in self.b.accounts:
                raise BusinessRuleError(f"The ledger {l.acc} is missing in these books.")
        gap = sum((l.dr - l.cr for l in draft.lines), ZERO)
        if gap and abs(gap) <= Decimal("0.05") and any((draft.doc and draft.doc.currency != "INR", draft.part == "bounce")):
            draft.lines.append(L("roundoff", -gap if gap < 0 else ZERO, gap if gap > 0 else ZERO))  # paise from the exchange rate
            gap = ZERO
        if gap:
            raise BusinessRuleError(f"Debit and credit differ by {abs(gap):.2f}. Nothing was saved.", code="not_balanced")
        self.new.append(draft)

    def turn(self, old: Entry, lines: list[EntryLine] | None = None):
        """Turns a live entry back, with its own date."""
        back = [L(self.b.account_of[x.account_id].key, x.credit, x.debit, self.b.party_of[x.party_id].key if x.party_id else None, x.cost_centre, x.note, x.ref)
                for x in (lines if lines is not None else old.lines.all())]
        self.new.append(Draft(old.document, old.part, old.date, old.type, old.voucher, back, old.kind, old.number, old.ref, old.text, turns=old, live=False, version=old.version))
        Entry.objects.filter(pk=old.pk).update(live=False)

    def replace(self, doc: Document, drafts: list[Draft]) -> bool:
        """Makes the live entries of a document what they have to be. Nothing is written where nothing changed."""
        old = {e.part: e for e in Entry.objects.filter(document=doc, live=True).prefetch_related("lines")}
        last = max((e.version for e in Entry.objects.filter(document=doc).only("version")), default=0)
        did = False
        for dr in drafts:
            had = old.pop(dr.part, None)
            if had and self._same(had, dr):
                continue
            did = True
            if had:
                self.turn(had)
            dr.version = last + 1
            self.add(dr)
        for gone in old.values():
            did = True
            self.turn(gone)
        return did

    def _same(self, e: Entry, dr: Draft) -> bool:
        if (e.date, e.type, e.voucher, e.number, e.ref, e.text) != (dr.date, dr.type, dr.voucher, dr.number, dr.ref[:120], dr.text):
            return False
        was = [(self.b.account_of[x.account_id].key, x.debit, x.credit, self.b.party_of[x.party_id].key if x.party_id else None, x.cost_centre, x.note) for x in e.lines.all()]
        return was == [(x.acc, x.dr, x.cr, x.party, x.cc or "", (x.note or "")[:500]) for x in dr.lines]

    def write(self):
        if not self.new:
            return
        b, user = self.b, get_current_user()
        entries = [Entry(book=b.book, document=d.doc, part=d.part, version=d.version, date=d.date, kind=d.kind, type=d.type, voucher=d.voucher, number=d.number, ref=d.ref[:120],
                         text=d.text, live=d.live, turns=d.turns, made_by=user) for d in self.new]
        Entry.objects.bulk_create(entries, batch_size=1000)
        lines, days = [], defaultdict(lambda: [ZERO, ZERO])
        for e, d in zip(entries, self.new):
            for n, l in enumerate(d.lines):
                acc, party = b.accounts[l.acc], b.parties.get(l.party) if l.party else None
                lines.append(EntryLine(entry=e, book=b.book, n=n, date=d.date, account=acc, party=party, cost_centre=l.cc or "", debit=l.dr, credit=l.cr, note=(l.note or "")[:500], ref=l.ref[:120]))
                k = days[(acc.pk, d.date, l.cc or "")]
                if d.turns:  # taken out of the totals, not added on the other side: the report shows what counts, the history shows all
                    k[0] -= l.cr; k[1] -= l.dr
                else:
                    k[0] += l.dr; k[1] += l.cr
        EntryLine.objects.bulk_create(lines, batch_size=2000)
        with connection.cursor() as c:
            c.executemany("INSERT INTO accounting_daytotal (book_id, account_id, date, cost_centre, debit, credit) VALUES (%s, %s, %s, %s, %s, %s) "
                          "ON CONFLICT (book_id, account_id, date, cost_centre) DO UPDATE SET debit = accounting_daytotal.debit + EXCLUDED.debit, "
                          "credit = accounting_daytotal.credit + EXCLUDED.credit",
                          [(b.book.pk, acc, date, cc, x[0], x[1]) for (acc, date, cc), x in days.items() if x[0] or x[1]])
        self.new = []
