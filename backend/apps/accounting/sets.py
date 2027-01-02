"""Composite items (brief, D5). "Make sets": the parts leave the stock, the finished set comes in with the same value."""
from __future__ import annotations

from . import stock, store
from .models import Item
from .sums import D, ZERO
from .text import num


def parts_of(b, x) -> list[tuple[Item, object]]:
    """The parts of a set: item and quantity for one set."""
    out = []
    for r in next(iter((x.data.get("tables") or {}).values()), None) or (x.data.get("table") or [])[1:]:
        item = b.items.get(r[0]) or next((i for i in b.items.values() if i.name == r[0]), None)
        if item and D(r[1]):
            out.append((item, D(r[1])))
    return out


def possible(b, x) -> int:
    """How many sets the stock of the parts allows."""
    have = stock.on_hand(b)
    n = [have.get(i.pk, (ZERO,))[0] // q for i, q in parts_of(b, x) if i.track]
    return int(max(min(n), 0)) if n else 0


def item_of(b, x) -> Item:
    """The item that the set is in the stock. Sets saved before this existed (demo client) get it when the first set is put together."""
    have = b.items.get(x.data.get("item") or "")
    if have:
        return have
    from .save import key_for
    from .forms import stop
    if any(i.name.lower() == x.name.lower() for i in b.items.values()):
        stop(f"An item with the name {x.name} is there already. Rename one of the two.")
    v, first = x.data.get("v") or {}, next(iter(parts_of(b, x)))[0]
    i = Item(book=b.book, key=key_for(Item, b, "i"), name=x.name, sku=x.data.get("SKU") or "", hsn=(v.get("HSN Code") or first.hsn)[:10], kind="Goods", unit="SET", rate=D(v.get("Selling Price") or x.data.get("Rate")), cost=sum((p.cost * q for p, q in parts_of(b, x)), ZERO),
             gst=first.gst, income=b.acc("sales"), expense=b.acc("cogs"), track=True, data={"set": x.key, "pref": "Taxable"})
    i.save()
    x.data["item"] = i.key
    x.save()
    b.load()
    return b.items[i.key]


def make(c) -> dict:
    from .actions import field, win
    from .forms import stop
    b, x = c.b, c.x
    c.a.need("adjust", "c")
    parts = parts_of(b, x)
    if not parts:
        stop("This set has no parts. Edit it and choose the items.")
    if c.v is None:
        return win(c.name, f"Make sets: {x.name}", [field("q", "Number of sets", "num", "", must=True, help=f"The stock of the parts is enough for {possible(b, x)}"), field("d", "Date", "date", str(b.today), must=True)], "Make")
    n, on = D(c.v.get("q")), c.day()
    if n <= 0 or n != int(n):
        stop("Enter how many sets", "q")
    store.must_be_open(b, "adjust", on)
    have = stock.on_hand(b)
    for i, q in parts:
        if i.track and have.get(i.pk, (ZERO,))[0] < q * n:
            stop(f"{i.name}: {num(q * n)} needed, {num(have.get(i.pk, (ZERO,))[0])} there")
    whole = item_of(b, x)
    line = lambda i, q, rate=None: {"item": i.key, "qty": q, "rate": i.cost if rate is None else rate}  # noqa: E731
    out = store.put(b, {"t": "adjust", "no": store.next_number(b, "adjust", on), "date": on, "mode": "Quantity Adjustment", "reason": f"Parts of {num(n)} {x.name}", "acc": "cogs", "itc": 0, "set": x.key, "status": "Adjusted", "lines": [line(i, -q * n) for i, q in parts if i.track]})
    from .models import StockMove
    worth = -sum((m.value for m in StockMove.objects.filter(document=out)), ZERO)
    into = store.put(b, {"t": "adjust", "no": store.next_number(b, "adjust", on), "date": on, "mode": "Quantity Adjustment", "reason": f"{num(n)} {x.name} made", "acc": "cogs", "itc": 0, "set": x.key, "status": "Adjusted", "lines": [line(b.items[whole.key], n, rate=(worth / n))]})
    c.log(f"{num(n)} sets made: {x.name}, value {worth}")
    return {"toast": f"{num(n)} sets made", "go": f"adjust/{into.key}"}
