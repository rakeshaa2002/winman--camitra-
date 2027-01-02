"""
Stock by godown and the transfer orders between them (brief, D6). The value of the stock is one for the client; a godown has only
quantities. What a document moved belongs to its Warehouse, or to the first godown when it names none.

A transfer leaves its source when it is saved (In Transit) and arrives with "Mark as Received" (Transferred). It makes no entry.
"""
from __future__ import annotations

from collections import defaultdict

from django.db.models import Sum
from django.db.models.fields.json import KeyTextTransform

from .books import Books
from .models import Simple, StockMove
from .sums import D, ZERO
from .text import num

WAY = "*"  # on the way between two godowns


def places(b: Books) -> list[str]:
    return list(b.setting("godowns") or [])


def rows_of(x: Simple) -> list[tuple[str, D]]:
    return [(r[0], D(r[1])) for r in x.data.get("items") or []]


def stock_at(b: Books, but: int | None = None) -> dict[int, dict[str, D]]:
    """For each item, by its id: the quantity in each godown. `but`: as if this transfer were not there."""
    names, out = places(b), defaultdict(lambda: defaultdict(lambda: ZERO))
    first = names[0] if names else ""
    for r in StockMove.objects.filter(book=b.book).values("item_id", at=KeyTextTransform("Warehouse", KeyTextTransform("v", "document__data"))).annotate(q=Sum("qty")):
        out[r["item_id"]][r["at"] if r["at"] in names else first] += r["q"]
    if len(names) < 2:
        return out
    for x in Simple.objects.filter(book=b.book, page="transfers", status__in=("In Transit", "Transferred")).exclude(pk=but):
        v = x.data.get("v") or {}
        frm, to = v.get("From Godown") or x.data.get("From Godown"), v.get("To Godown") or x.data.get("To Godown")
        for key, q in rows_of(x):
            i = b.items.get(key)
            if i:
                out[i.pk][frm] -= q
                out[i.pk][to if x.status == "Transferred" else WAY] += q
    return out


def gstin_of(b: Books, place: str) -> str:
    own = b.book.org.get("gstin") or ""
    branch = (b.setting("godown_branches") or {}).get(place)
    return next((r.get("gstin") for r in b.setting("branches") or [] if r["name"] == branch), "") or own


def check(b: Books, frm: str, to: str, rows: list, but: int | None, draft: bool):
    from .forms import stop
    names = places(b)
    for l, n in (("From Godown", frm), ("To Godown", to)):
        if n not in names:
            stop(f"{l}: choose a godown of the list", l)
    if frm == to:
        stop("Source and destination are the same place", "To Godown")
    one, two = gstin_of(b, frm), gstin_of(b, to)
    if one != two:
        stop(f"{frm} belongs to {one or 'no GSTIN'} and {to} to {two or 'no GSTIN'}. Between two GSTINs this is a taxable supply: make a tax invoice, not a transfer order.", "To Godown")
    want: dict = defaultdict(lambda: ZERO)
    for r in rows:
        i = b.items.get(r[0])
        if i is None or not i.track:
            stop("Only goods whose stock is counted can be transferred")
        if D(r[2]) <= 0:
            stop(f"{i.name}: enter a quantity above zero")
        want[i.key] += D(r[2])
    if draft:
        return
    have = stock_at(b, but)
    for key, q in want.items():
        i = b.items[key]
        there = have.get(i.pk, {}).get(frm, ZERO)
        if q > there:
            stop(f"{i.name}: {num(q)} to transfer, {num(there)} {i.unit} in {frm}")


def blocks(b: Books, x: Simple) -> list[dict]:
    from .records import table
    rows = [[b.items[k].name, num(q), b.items[k].unit] for k, q in rows_of(x) if k in b.items]
    return [table(["Item Details", ("Transfer Quantity", "r"), "Unit"], rows)] if rows else []


def of_item(b: Books, i) -> list[dict]:
    """The stock of one item in each godown, on its page."""
    from .records import table
    names = places(b)
    if len(names) < 2:
        return []
    have = stock_at(b).get(i.pk, {})
    rows = [[n, num(have.get(n, ZERO))] for n in names] + ([["On the way", num(have[WAY])]] if have.get(WAY) else [])
    return [table(["Godown", ("Stock on Hand", "r")], rows)]


def received(c) -> dict:
    from .forms import stop
    from .records import title_of
    c.a.need("transfers", "e")
    if c.x.status != "In Transit":
        stop("This transfer is a draft. Save it first." if c.x.status == "Draft" else "These goods have arrived already")
    c.x.status = "Transferred"
    c.x.save()
    c.log(f"Received: {title_of(c.x)}")
    return {"toast": f"Received: {title_of(c.x)}"}
