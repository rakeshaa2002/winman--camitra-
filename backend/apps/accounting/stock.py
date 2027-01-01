"""
What the goods cost. For each item all movements are worked through in the order of the days, goods in before goods out
(brief, H4): FIFO takes the oldest lot, weighted average divides the value by the quantity at the moment of the sale.

run() writes StockMove and ItemLot of the items again and says which documents got another cost than before. A bill that is
entered late can change the cost of sales after it; posting.py posts those again.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

from .books import Books, HOLD
from .models import DocumentLine, Item, ItemLot, StockMove
from .sums import D, ZERO, allowed, r2

MOVES = ("bill", "expense", "creditnote", "vendorcredit", "adjust", "invoice")


def method(b: Books, item: Item) -> str:
    return item.method or b.setting("costing") or "FIFO"


def _events(b: Books, items: list[Item]) -> dict[int, list]:
    out = defaultdict(list)
    for i in items:
        if i.open_qty:
            out[i.pk].append((b.book.start - dt.timedelta(1), 0, 0, 0, {"qty": i.open_qty, "rate": i.open_rate}))
    lines = (DocumentLine.objects.filter(item__in=items, document__book=b.book, document__kind__in=MOVES).exclude(document__status__in=HOLD)
             .select_related("document").order_by("document_id", "n"))
    for l in lines:
        doc, t, back = l.document, l.document.kind, bool(l.document.data.get("back"))
        e = {"doc": doc, "n": l.n}
        if t in ("bill", "expense"):
            tax = l.cgst + l.sgst + l.igst

            worth = l.net * doc.fx + (ZERO if allowed(l.itc) else tax * doc.fx) + D(l.data.get("extra")) * doc.fx
            e.update(qty=l.qty, value=r2(worth))
        elif t == "creditnote" and back:
            e.update(qty=l.qty, ret=doc.data.get("inv") or "")
        elif t == "invoice":
            e.update(qty=-l.qty)
        elif t == "vendorcredit" and back:
            e.update(qty=-l.qty, lot=doc.data.get("bill"))
        elif t == "adjust" and l.data.get("value"):
            e.update(qty=ZERO, change=D(l.data["value"]))
        elif t == "adjust" and l.qty:
            e.update(qty=l.qty, rate=l.rate)
        else:
            continue
        if e["qty"] or e.get("change"):
            out[l.item_id].append((doc.date, 1 if e["qty"] >= 0 else 2, doc.pk, l.n, e))
    return out


def _work(item: Item, events: list, fifo: bool) -> tuple[list, list]:
    """The moves and the lots of one item."""
    lots, moves, last = [], [], item.cost
    held, worth, cost = ZERO, ZERO, defaultdict(lambda: [ZERO, ZERO])  # cost of an invoice: quantity and value, for a return
    for date, _, _, _, e in sorted(events, key=lambda x: x[:4]):
        qty, doc, short = e["qty"], e.get("doc"), ZERO
        if e.get("change"):
            value, there = e["change"], sum((x["left"] for x in lots), ZERO)
            if there:
                for x in lots:
                    x["rate"] += value / there
            held, worth = held, worth + value
        elif qty > 0:
            if "value" in e:
                value, rate = e["value"], e["value"] / qty
            else:
                if "ret" in e:
                    q, v = cost[e["ret"]]
                    rate = v / q if q else last
                else:
                    rate = e["rate"] or last
                value = r2(qty * rate)
            lots.append({"date": date, "doc": doc, "qty": qty, "left": qty, "rate": rate})
            held, worth, last = held + qty, worth + value, rate
        else:
            want, value = -qty, ZERO
            order = [x for x in lots if e.get("lot") and x["doc"] and x["doc"].key == e["lot"]] + lots
            for x in order:
                take = min(want, x["left"])
                x["left"] -= take
                want -= take
                value += take * x["rate"]
                if not want:
                    break
            if want > 0:  # sold although it is not there: at the last known rate, put right when the purchase comes
                value, short = value + want * last, want
            if not fifo and held > 0:
                value = worth / held * -qty
            value = -r2(value)
            held, worth = held + qty, worth + value
            if doc.kind == "invoice":
                c = cost[doc.key]
                c[0], c[1] = c[0] - qty, c[1] - value
        moves.append({"date": date, "doc": doc, "line": e.get("n", -1), "qty": qty, "value": value, "rate": abs(value / qty) if qty else ZERO, "short": short})
    return moves, lots


def run(b: Books, items: list[Item], replace: bool = True) -> tuple[dict[int, dict[int, Decimal]], set[int]]:
    """Writes moves and lots again. Returns the cost of each document line (absolute value) and the documents whose cost changed."""
    items = [i for i in items if i.track]
    if not items:
        return {}, set()
    before = {(m.document_id, m.line): m.value for m in StockMove.objects.filter(book=b.book, item__in=items) if m.document_id} if replace else {}
    events = _events(b, items)
    new_moves, new_lots, now = [], [], {}
    for item in items:
        moves, lots = _work(item, events.get(item.pk, []), method(b, item) == "FIFO")
        for n, m in enumerate(moves):
            new_moves.append(StockMove(book=b.book, item=item, document=m["doc"], line=m["line"], n=n, date=m["date"], qty=m["qty"], rate=m["rate"], value=m["value"], short=m["short"]))
            if m["doc"]:
                now[(m["doc"].pk, m["line"])] = m["value"]
        new_lots += [ItemLot(book=b.book, item=item, document=x["doc"], date=x["date"], qty=x["qty"], left=x["left"], rate=x["rate"]) for x in lots]
    if replace:
        StockMove.objects.filter(book=b.book, item__in=items).delete()
        ItemLot.objects.filter(book=b.book, item__in=items).delete()
    StockMove.objects.bulk_create(new_moves, batch_size=1000)
    ItemLot.objects.bulk_create(new_lots, batch_size=1000)
    changed = {doc for doc, line in before.keys() | now.keys() if before.get((doc, line)) != now.get((doc, line))}
    return costs(b, None, now), changed


def costs(b: Books, docs, now: dict | None = None) -> dict[int, dict[int, Decimal]]:
    """Cost of the stock lines of documents, by line number."""
    out: dict = defaultdict(dict)
    if now is None:
        now = {(m.document_id, m.line): m.value for m in StockMove.objects.filter(book=b.book, document__in=docs)}
    for (doc, line), value in now.items():
        out[doc][line] = value
    return out


def on_hand(b: Books, to: dt.date | None = None) -> dict[int, tuple[Decimal, Decimal]]:
    """Quantity and value of each item, by the id of the item."""
    from django.db.models import Sum
    q = StockMove.objects.filter(book=b.book)
    if to:
        q = q.filter(date__lte=to)
    return {r["item_id"]: (r["q"], r["v"]) for r in q.values("item_id").annotate(q=Sum("qty"), v=Sum("value"))}
