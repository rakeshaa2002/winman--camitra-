"""
What the goods cost. For each item all movements are worked through in the order of the days, goods in before goods out
(brief, H4): FIFO takes the oldest lot, weighted average divides the value by the quantity at the moment of the sale.

run() brings StockMove and ItemLot of the items up to date and says which documents got another cost than before. A bill that is
entered late can change the cost of sales after it; posting.py posts those again.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict, deque
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from django.db.models.fields.json import KeyTextTransform

from .books import Books, HOLD
from .models import DocumentLine, Item, ItemLot, StockMove
from .sums import D, ZERO, allowed, r2

MOVES = ("bill", "expense", "creditnote", "vendorcredit", "adjust", "invoice")


def method(b: Books, item: Item) -> str:
    return item.method or b.setting("costing") or "FIFO"


class Paper(NamedTuple):
    pk: int
    kind: str
    key: str


def _said(field: str, name: str) -> KeyTextTransform:
    return KeyTextTransform(name, field)


def _events(b: Books, items: list[Item]) -> dict[int, list]:
    out = defaultdict(list)
    for i in items:
        if i.open_qty:
            out[i.pk].append((b.book.start - dt.timedelta(1), 0, 0, 0, {"qty": i.open_qty, "rate": i.open_rate}))
    lines = (DocumentLine.objects.filter(item__in=items, document__book=b.book, document__kind__in=MOVES).exclude(document__status__in=HOLD).order_by("document_id", "n")
             .values_list("document_id", "document__kind", "document__key", "document__date", "document__fx", "item_id", "n", "qty", "rate", "net", "itc", "cgst", "sgst", "igst",
                          _said("document__data", "back"), _said("document__data", "inv"), _said("document__data", "bill"), _said("data", "extra"), _said("data", "value")))
    for pk, t, key, date, fx, item, n, qty, rate, net, itc, cgst, sgst, igst, back, inv, bill, extra, value in lines:
        back = back not in (None, "", "false", "0")
        e = {"doc": Paper(pk, t, key), "n": n}
        if t in ("bill", "expense"):
            e.update(qty=qty, value=r2(net * fx + (ZERO if allowed(itc) else (cgst + sgst + igst) * fx) + D(extra) * fx))
        elif t == "creditnote" and back:
            e.update(qty=qty, ret=inv or "")
        elif t == "invoice":
            e.update(qty=-qty)
        elif t == "vendorcredit" and back:
            e.update(qty=-qty, lot=bill)
        elif t == "adjust" and value:
            e.update(qty=ZERO, change=D(value))
        elif t == "adjust" and qty:
            e.update(qty=qty, rate=rate)
        else:
            continue
        if e["qty"] or e.get("change"):
            out[item].append((date, 1 if e["qty"] >= 0 else 2, pk, n, e))
    return out


def _work(item: Item, events: list, fifo: bool) -> tuple[list, list]:
    """The moves and the lots of one item."""
    lots, moves, last, first, of = [], [], item.cost, 0, defaultdict(list)  # first: the oldest lot with something left
    owed: deque = deque()  # sold although it was not there: [move, quantity, rate it was taken at]
    held, worth, cost = ZERO, ZERO, defaultdict(lambda: [ZERO, ZERO])  # cost of an invoice: quantity and value, for a return
    for date, _, _, _, e in sorted(events, key=lambda x: x[:4]):
        qty, doc, short = e["qty"], e.get("doc"), ZERO
        if e.get("change"):
            value, there = e["change"], sum((x["left"] for x in lots[first:]), ZERO)
            if there:
                for x in lots[first:]:
                    x["rate"] += value / there
            worth += value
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
            lot = {"date": date, "doc": doc, "qty": qty, "left": qty, "rate": rate}
            while owed and lot["left"]:  # goods that were sold before they came get the cost of these (H4)
                o = owed[0]
                m, take = o[0], min(o[1], lot["left"])
                more = r2(take * (rate - o[2]))
                m["value"], m["short"], worth = m["value"] - more, m["short"] - take, worth - more
                if m["doc"].kind == "invoice":
                    cost[m["doc"].key][1] += more
                m["rate"] = abs(m["value"] / m["qty"])
                lot["left"], o[1] = lot["left"] - take, o[1] - take
                if not o[1]:
                    owed.popleft()
            lots.append(lot)
            if doc:
                of[doc.key].append(lot)
            held, worth, last = held + qty, worth + value, rate
        else:
            want, value = -qty, ZERO
            for x in of.get(e["lot"], ()) if e.get("lot") else ():
                take = min(want, x["left"])
                x["left"], want, value = x["left"] - take, want - take, value + take * x["rate"]
            while want and first < len(lots):
                x = lots[first]
                take = min(want, x["left"])
                x["left"], want, value = x["left"] - take, want - take, value + take * x["rate"]
                if not x["left"]:
                    first += 1
            at = last
            if want > 0:  # sold although it is not there: at the last known rate, put right when the purchase comes
                value, short = value + want * last, want
            if not fifo and held > 0:
                at = worth / held
                value = at * -qty
            value = -r2(value)
            held, worth = held + qty, worth + value
            if doc.kind == "invoice":
                c = cost[doc.key]
                c[0], c[1] = c[0] - qty, c[1] - value
        m = {"date": date, "doc": doc, "line": e.get("n", -1), "qty": qty, "value": value, "rate": abs(value / qty) if qty else ZERO, "short": short}
        moves.append(m)
        if short:
            owed.append([m, short, at])
    return moves, lots


def _fits(model, name: str, v) -> Decimal:
    """As the database keeps it, so that old and new can be compared."""
    return D(v).quantize(Decimal(1).scaleb(-model._meta.get_field(name).decimal_places), ROUND_HALF_UP)


def _write(model, b: Books, item: Item, had: list, rows: list[dict], same: tuple, figures: tuple):
    """Only what changed: a sale of today leaves the thousands of moves before it as they are."""
    for r in rows:
        for f in ("qty", *figures):
            r[f] = _fits(model, f, r[f])
    k = next((n for n, (x, r) in enumerate(zip(had, rows)) if any(getattr(x, f) != r[f] for f in same)), min(len(had), len(rows)))
    other = []
    for x, r in zip(had[:k], rows):
        if any(getattr(x, f) != r[f] for f in figures):
            for f in figures:
                setattr(x, f, r[f])
            other.append(x)
    if other:
        model.objects.bulk_update(other, figures, batch_size=500)
    if had[k:]:
        model.objects.filter(pk__in=[x.pk for x in had[k:]]).delete()
    model.objects.bulk_create([model(book=b.book, item=item, **r) for r in rows[k:]], batch_size=1000)


def run(b: Books, items: list[Item]) -> tuple[dict[int, dict[int, Decimal]], set[int]]:
    """Brings moves and lots up to date. Returns the cost of each document line (absolute value) and the documents whose cost changed."""
    items = [i for i in items if i.track]
    if not items:
        return {}, set()
    had, lots_had, before, now = defaultdict(list), defaultdict(list), {}, {}
    for m in StockMove.objects.filter(book=b.book, item__in=items).order_by("item_id", "n"):
        had[m.item_id].append(m)
        if m.document_id:
            before[m.document_id, m.line] = m.value
    for x in ItemLot.objects.filter(book=b.book, item__in=items).order_by("id"):
        lots_had[x.item_id].append(x)
    events = _events(b, items)
    for item in items:
        moves, lots = _work(item, events.get(item.pk, []), method(b, item) == "FIFO")
        pk = lambda doc: doc.pk if doc else None  # noqa: E731
        now.update({(m["doc"].pk, m["line"]): m["value"] for m in moves if m["doc"]})
        _write(StockMove, b, item, had[item.pk], [{"document_id": pk(m["doc"]), "line": m["line"], "n": n, "date": m["date"], "qty": m["qty"], "rate": m["rate"], "value": m["value"], "short": m["short"]} for n, m in enumerate(moves)], ("document_id", "line", "n", "date", "qty"), ("rate", "value", "short"))
        _write(ItemLot, b, item, lots_had[item.pk], [{"document_id": pk(x["doc"]), "date": x["date"], "qty": x["qty"], "left": x["left"], "rate": x["rate"]} for x in lots], ("document_id", "date", "qty"), ("left", "rate"))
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
