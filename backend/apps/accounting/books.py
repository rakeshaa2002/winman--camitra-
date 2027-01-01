"""The books of a client in memory: its masters by key, its documents as the dicts that sums.py and posting.py work with."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from apps.core import clock

from .models import Account, Allocation, Book, Document, DocumentLine, Item, Party
from .sums import D, Sums, calc

KINDS_PARTY = ("receipt", "payment", "creditnote", "vendorcredit")  # what can settle a document
HOLD = {"Draft", "Pending Approval", "Void", "Rejected", "Post-dated"}  # no entry in the books
COLUMNS = {"due", "pos", "inter", "fx", "cc", "t", "id", "no", "date", "party", "status", "lines", "alloc", "cur", "voidWhy", "total"}
LINE = {"item", "acc", "party", "desc", "qty", "rate", "disc", "gst", "itc", "cc", "dr", "cr"}
# total of a document that has no lines with sums: one amount
ONE_SUM = {"refund", "apply", "transfer", "opinv", "opbill", "receipt", "payment"}


def day(x) -> dt.date | None:
    return x if isinstance(x, dt.date) or not x else dt.date.fromisoformat(str(x)[:10])


def year_of(d: dt.date) -> dt.date:
    """The first day of the financial year."""
    return dt.date(d.year if d.month >= 4 else d.year - 1, 4, 1)


class Books:
    def __init__(self, book: Book):
        self.book = book
        self.load()

    def load(self):
        if getattr(self, "quiet", False):
            return  # during an import the masters are kept up to date with know()
        self.accounts = {a.key: a for a in Account.objects.filter(book=self.book)}
        self.parties = {p.key: p for p in Party.objects.filter(book=self.book)}
        self.items = {i.key: i for i in Item.objects.filter(book=self.book).select_related("income", "expense")}
        self.account_of = {a.pk: a for a in self.accounts.values()}
        self.party_of = {p.pk: p for p in self.parties.values()}
        self.item_of = {i.pk: i for i in self.items.values()}
        self._docs: dict = {}

    def tell(self, doing: str, done: int = 0, total: int = 0):
        """How far a long work is. Only work in the background has somebody who asks (jobs.py)."""

    def know(self, x):
        """A new master joins the ones in memory, without reading all of them again."""
        mine, by = {Account: (self.accounts, self.account_of), Party: (self.parties, self.party_of), Item: (self.items, self.item_of)}[type(x)]
        mine[x.key] = by[x.pk] = x

    @property
    def today(self) -> dt.date:
        return self.book.today or clock.today()

    def acc(self, key) -> Account:
        return self.accounts[key]

    def document(self, key) -> Document | None:
        if not key:
            return None
        if key not in self._docs:
            self._docs[key] = Document.objects.filter(book=self.book, key=key).first()
        return self._docs[key]

    def setting(self, name, default=None):
        return self.book.settings.get(name, default)

    # ------------------------------------------------ a saved document as a dict, and back

    def as_dict(self, doc: Document, lines: Iterable[DocumentLine] | None = None, gives: Iterable[Allocation] | None = None) -> dict:
        d = {"t": doc.kind, "id": doc.key, "no": doc.number, "date": doc.date, "due": doc.due, "status": doc.status, "pos": doc.pos, "inter": doc.inter,
             "fx": doc.fx, "cc": doc.cost_centre, "party": self.party_of[doc.party_id].key if doc.party_id else None, "voidWhy": doc.void_reason, **doc.data}
        if doc.currency != "INR":
            d["cur"] = doc.currency
        if doc.kind in ONE_SUM:
            d["amt"] = doc.total
        d["lines"] = [self.line_dict(l) for l in (doc.lines.all() if lines is None else lines)]
        if doc.kind in KINDS_PARTY:
            rows = Allocation.objects.filter(via=doc).select_related("target") if gives is None else gives
            d["alloc"] = [{"to": a.target.key, "amt": a.amount, "tds": a.tds} for a in rows if a.target_id and a.source_id == doc.pk]
        return d

    def line_dict(self, l: DocumentLine) -> dict:
        return {"item": self.item_of[l.item_id].key if l.item_id else None, "acc": self.account_of[l.account_id].key if l.account_id else None,
                "party": self.party_of[l.party_id].key if l.party_id else None, "desc": l.text, "qty": l.qty, "rate": l.rate, "disc": l.disc, "gst": l.gst,
                "itc": l.itc, "cc": l.cost_centre, "dr": l.debit, "cr": l.credit, **l.data}

    def rows_of(self, d: dict, sums: Sums | None = None) -> tuple[dict, list[dict]]:
        """A dict as the columns of Document and of its lines. What has no column goes to `data`."""
        s = sums or calc(d)
        t = d["t"]
        cols = {"kind": t, "key": d["id"], "number": d.get("no") or "", "date": day(d["date"]), "due": day(d.get("due")), "status": d.get("status") or "Draft",
                "party": self.parties.get(d.get("party")), "pos": d.get("pos") or "", "inter": bool(d.get("inter")), "currency": d.get("cur") or "INR",
                "fx": D(d.get("fx")) or 1, "cost_centre": d.get("cc") or "", "void_reason": d.get("voidWhy") or "",
                "sub": s.sub, "cgst": s.cg, "sgst": s.sg, "igst": s.ig, "cess": s.cess, "tds": s.tds, "total": total(d, s),
                "data": {k: plain(v) for k, v in d.items() if k not in COLUMNS and not (k == "amt" and t in ONE_SUM) and v not in (None, "")}}
        rows = []
        for n, l in enumerate(d.get("lines") or []):
            a = s.lines[n]
            rows.append({"n": n, "item": self.items.get(l.get("item")), "account": self.accounts.get(l.get("acc")), "party": self.parties.get(l.get("party")),
                         "text": l.get("desc") or "", "qty": D(l.get("qty")), "rate": D(l.get("rate")), "disc": D(l.get("disc")),
                         "gst": None if l.get("gst") in (None, "") else D(l["gst"]), "itc": l.get("itc") or "", "cost_centre": l.get("cc") or "",
                         "debit": D(l.get("dr")), "credit": D(l.get("cr")), "net": a.net, "cgst": a.c, "sgst": a.s, "igst": a.i,
                         "data": {**{k: plain(v) for k, v in l.items() if k not in LINE and k != "extra" and v not in (None, "")}, **({"extra": plain(a.extra)} if a.extra else {})}})
        return cols, rows


def plain(v):
    """For a JSON column: no floats, no dates."""
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, (int, str, bool)) or v is None:
        return v
    return v.isoformat() if isinstance(v, dt.date) else format(D(v).normalize(), "f")


def total(d: dict, s: Sums):
    t = d["t"]
    if t in ONE_SUM:
        return D(d.get("amt"))
    if t == "journal":
        return sum((D(l.get("dr")) for l in d.get("lines") or []), D(0))
    if t == "boe":
        return D(d.get("duty")) + D(d.get("igst"))
    return s.due if t == "bill" else s.total


def live(doc: Document) -> bool:
    return doc.status not in HOLD


def balance(doc: Document):
    return D(0) if not live(doc) or doc.data.get("wo") or doc.data.get("bounced") else doc.total - doc.used


def state(doc: Document, today: dt.date) -> str:
    """What the list calls it. Paid, Partially Paid and Overdue are worked out here and never typed (C12)."""
    if doc.status in HOLD:
        return doc.status
    if doc.data.get("bounced"):
        return "Bounced"
    if doc.data.get("wo"):
        return "Write Off"
    left = balance(doc)
    if doc.kind in ("invoice", "opinv", "bill", "opbill"):
        if left <= 0:
            return "Paid"
        if doc.due and doc.due < today:
            return "Overdue"
        if left < doc.total:
            return "Partially Paid"
        return ("Customer Viewed" if doc.data.get("viewed") else "Approved" if doc.status == "Approved" else "Sent") if doc.kind in ("invoice", "opinv") else "Open"
    if doc.kind in ("creditnote", "vendorcredit"):
        return "Closed" if left <= 0 else "Open"
    if doc.kind == "retainer" and doc.used:
        return "Drawn" if doc.data.get("drawn") else "Paid"
    if doc.kind in ("quote",) and doc.status in ("Sent", "Approved", "Customer Viewed") and doc.data.get("exp") and day(doc.data["exp"]) < today:
        return "Expired"
    return doc.status
