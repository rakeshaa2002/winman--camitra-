"""
Item groups and composite items as real items (brief, D4 and D5). A group makes one item for each combination of its options; a
composite item is one item of the stock. Both are saved through the form of an item, so the same checks hold.
"""
from __future__ import annotations

from itertools import product

from . import stock
from .books import Books
from .models import Item, Simple
from .sums import D, ZERO
from .text import fm, num

WIDTH = 11  # the ten columns of the brief, and the key of the item behind them
COPY = (2, 3, 4, 5, 9)  # what "copy to all" copies: stock, value, prices, reorder point; never a name or a code


def _pairs(v: dict) -> tuple[list[str], list[list[str]]]:
    cut = lambda text, sep: [x.strip() for x in str(text or "").split(sep)]  # noqa: E731
    return [x for x in cut(v.get("Attribute"), ";") if x], [o for o in (list(dict.fromkeys(y for y in cut(part, ",") if y)) for part in cut(v.get("Options"), ";")) if o]


def combos(v: dict) -> list[str]:
    opts = _pairs(v)[1]
    return [", ".join(c) for c in product(*opts)] if opts else []


def attributes(v: dict) -> str:
    names, opts = _pairs(v)
    return "; ".join(f"{n}: {', '.join(o)}" for n, o in zip(names, opts))


def grid_name() -> str:
    from .forms import fields_of, grid_key
    return next(grid_key(f) for f in fields_of("itemgroups") if f["l"].startswith("Item Name"))


def _joined(base: str, c: str) -> str:
    return f"{base}, {c}" if base else c


def remember(s: dict):
    """What the lines were made from, so that a change of the name or of the options finds them again."""
    s["x"]["combos"], s["x"]["base"] = combos(s["v"]), str(s["v"].get("Item Group Name") or "").strip()


def regroup(s: dict):
    """One line for each combination. Lines that were typed, renamed or removed by hand stay so."""
    from .forms import stop
    had, base, now = s["x"].get("combos") or [], s["x"].get("base") or "", combos(s["v"])
    if len(now) > 250:
        stop(f"These options make {len(now)} items. At most 250 are possible in one group.", "Options")
    name, out = str(s["v"].get("Item Group Name") or "").strip(), []
    for r in s["g"].get(grid_name()) or []:
        r = [*r, *[""] * (WIDTH - len(r))]
        c = next((c for c in had if r[0] == _joined(base, c)), None)
        if c is not None:
            if c not in now:
                continue
            r[0] = _joined(name, c)
        elif not any(str(y).strip() for y in r):
            continue
        out.append(r)
    s["g"][grid_name()] = out + [[_joined(name, c), *[""] * (WIDTH - 1)] for c in now if c not in had]
    remember(s)


def copy_all(b, a, s, do, v):
    from .forms import stop
    rows = s["g"].get(grid_name()) or []
    if len(rows) < 2 or not any(str(x).strip() for n, x in enumerate(rows[0]) if n in COPY):
        stop("Fill the first line. Its stock, prices and reorder point are copied to the other lines.")
    for r in rows[1:]:
        r += [""] * (WIDTH - len(r))
        for n in COPY:
            if n < len(rows[0]) and rows[0][n] not in ("", None):
                r[n] = rows[0][n]


def of_group(b: Books, x: Simple) -> list[Item]:
    return [i for i in b.items.values() if i.data.get("group") == x.key]


def of_set(b: Books, x: Simple) -> list[Item]:
    i = b.items.get(x.data.get("item") or "")
    return [i] if i else []


def items_of(b: Books, x: Simple) -> list[Item]:
    return of_group(b, x) if x.page == "itemgroups" else of_set(b, x) if x.page == "composite" else []


def load(b: Books, s: dict, x: Simple, copy: bool):
    """The lines as they are today: an item may have been changed on its own page since."""
    if x.page == "itemgroups":
        rows, mine = [], {} if copy else {i.key: i for i in of_group(b, x)}
        stored = s["g"].get(grid_name()) or [[r[0], r[1] if len(r) > 1 else "", "", "", r[2] if len(r) > 2 else "", r[3] if len(r) > 3 else ""] for r in (x.data.get("table") or [])[1:]]
        for r in stored:
            r = [*r, *[""] * (WIDTH - len(r))]
            i = mine.get(r[10])
            if copy:
                r[1], r[2], r[3], r[6], r[7], r[8], r[10] = [""] * 7
            elif i:
                r[0], r[1], r[4], r[5], r[9] = i.name, i.sku, num(i.cost), num(i.rate), "" if i.reorder is None else num(i.reorder)
                r[2], r[3] = (num(i.open_qty), num(i.open_qty * i.open_rate)) if i.open_qty else ("", "")
            rows.append(r)
        s["v"].setdefault("Item Group Name", x.name)
        if copy:
            s["v"]["Item Group Name"] = f"{x.name} (copy)"
            base, had = x.name, combos(s["v"])
            for r in rows:
                c = next((c for c in had if r[0] == _joined(base, c)), None)
                r[0] = _joined(s["v"]["Item Group Name"], c) if c else f"{r[0]} (copy)"
        s["g"] = {grid_name(): rows}
        remember(s)
    elif x.page == "composite":
        if not s["g"]:  # the demo client keeps names instead of keys
            by = {i.name: i for i in b.items.values()}
            s["g"]["Associated Items"] = [[by[r[0]].key, num(r[1]), num(by[r[0]].rate), num(by[r[0]].cost)] for r in (x.data.get("table") or [])[1:] if r[0] in by]
        i = None if copy else next(iter(of_set(b, x)), None)
        if copy:
            s["v"].update({"Name": f"{x.name} (copy)", "SKU": "", "Opening Stock": ""})
        elif i:
            s["v"].update({"Name": i.name, "SKU": i.sku, "HSN Code": i.hsn, "Selling Price": num(i.rate), "Cost Price": num(i.cost), "Intra State Tax Rate": "" if i.gst is None else num(i.gst), "Opening Stock": num(i.open_qty) if i.open_qty else "",
                           "Reorder Point": "" if i.reorder is None else num(i.reorder)})


def _item(b: Books, a, old: Item | None, mark: dict, v: dict) -> Item:
    """One item, through the form of an item."""
    from . import forms, save as saving
    s = forms.start(b, a, "items", {"key": old.key} if old else {})
    s["v"].update({"Inter State Tax Rate": v.get("Intra State Tax Rate"), **v})
    s["mark"] = mark
    i = saving._item(b, a, s, old, "Save")
    b.know(i)
    return b.items[i.key]


def save_group(b: Books, a, s: dict, x: Simple) -> list[list]:
    from .forms import stop
    v, key = s["v"], grid_name()
    names, opts = _pairs(v)
    if len(names) != len(opts):
        stop("Write the options of each attribute, separated by a semicolon. Example: Attribute \"colour; size\", Options \"black, grey; small, large\".", "Options")
    rows = [[*r, *[""] * (WIDTH - len(r))] for r in s["g"].get(key) or [] if str(r[0] if r else "").strip()]
    if not rows:
        stop("This group has no items. Each option becomes one line with its item.", "Options")
    seen = [str(r[0]).strip().lower() for r in rows]
    if len(set(seen)) < len(seen):
        stop(f"The name {next(r[0] for r in rows if seen.count(str(r[0]).strip().lower()) > 1)} stands twice")
    mine = {i.key: i for i in of_group(b, x)}
    for r in rows:
        i = mine.pop(r[10], None) or next((mine.pop(k) for k, i in list(mine.items()) if i.name.lower() == str(r[0]).strip().lower()), None)
        q, worth = D(r[2]), D(r[3])
        if q < 0 or worth and not q:
            stop(f"{r[0]}: enter the opening stock that belongs to the value")
        new = _item(b, a, i, {"group": x.key}, {
            "Name": str(r[0]).strip(), "SKU": str(r[1] or "").strip(), "Type": v.get("Type") or "Goods", "Unit": v.get("Unit") or "", "HSN Code / SAC": v.get("HSN Code") or "", "Tax Preference": v.get("Tax Preference") or "Taxable",
            "Intra State Tax Rate": v.get("Intra State Tax Rate"), "Opening Stock": r[2] or "", "Opening Stock Rate per Unit": str(worth / q if worth else D(r[4])) if q else "", "Cost Price": r[4] or "0", "Selling Price": r[5] or "0",
            "UPC": r[6] or "", "EAN": r[7] or "", "ISBN": r[8] or "", "Reorder Point": r[9] if r[9] is not None else "", "Brand": v.get("Brand") or "", "Manufacturer": v.get("Manufacturer") or ""})
        if not new.active and i is not None and x.status != "Inactive":
            new.active = True
            new.save()
        r[10] = new.key
    for i in mine.values():  # its option was taken away
        _take_away(b, i)
    return rows


def _take_away(b: Books, i: Item):
    """An item without any entry goes; one that is used or has stock becomes inactive."""
    if i.lines.exists() or i.open_qty:
        i.active = False
        i.save()
    else:
        i.delete()
        b.items.pop(i.key, None)


def save_set(b: Books, a, s: dict, x: Simple) -> Item:
    from . import sets
    from .forms import stop
    v, rows = s["v"], [r for r in s["g"].get("Associated Items") or [] if r and r[0]]
    old = b.items.get(x.data.get("item") or "")
    parts = [b.items.get(r[0]) for r in rows]
    if not rows or None in parts:
        stop("Choose the items of the set")
    if any(D(r[1] if len(r) > 1 else 0) <= 0 for r in rows):
        stop("Enter the quantity of each item of the set")
    if len({i.pk for i in parts}) < len(parts):
        stop("An item stands twice in the set. Write it once, with the whole quantity.")
    if old and _inside(b, old, parts, sets):
        stop("A set cannot contain itself")
    rates = [i.gst for i in parts if i.gst is not None]
    tax = v.get("Intra State Tax Rate") if v.get("Intra State Tax Rate") not in (None, "") else num(max(rates)) if rates else ""
    return _item(b, a, old, {"set": x.key}, {
        "Name": str(v.get("Name") or "").strip(), "SKU": str(v.get("SKU") or "").strip(), "Type": "Goods", "Unit": v.get("Unit") or "", "HSN Code / SAC": v.get("HSN Code") or "", "Tax Preference": "Taxable" if tax != "" else "Non-Taxable",
        "Exemption Reason": "" if tax != "" else parts[0].data.get("exempt") or "", "Intra State Tax Rate": tax, "Selling Price": v.get("Selling Price") or "0", "Cost Price": v.get("Cost Price") or "0", "Opening Stock": v.get("Opening Stock") or "",
        "Opening Stock Rate per Unit": v.get("Cost Price") or "" if D(v.get("Opening Stock")) else "", "Reorder Point": v.get("Reorder Point") if v.get("Reorder Point") is not None else ""})


def _inside(b: Books, whole: Item, parts: list[Item], sets) -> bool:
    todo, seen = list(parts), set()
    while todo:
        i = todo.pop()
        if i.pk == whole.pk:
            return True
        if i.pk in seen or not i.data.get("set"):
            continue
        seen.add(i.pk)
        y = Simple.objects.filter(book=b.book, page="composite", key=i.data["set"]).first()
        todo += [p for p, _ in sets.parts_of(b, y)] if y else []
    return False


def follow(b: Books, x: Simple):
    """The items go with their group or set: active, inactive."""
    for i in items_of(b, x):
        if i.active != (x.status != "Inactive"):
            i.active = x.status != "Inactive"
            i.save()


def used(b: Books, x: Simple) -> bool:
    return any(i.lines.exists() or i.open_qty for i in items_of(b, x))


def remove(b: Books, x: Simple):
    for i in items_of(b, x):
        i.delete()
        b.items.pop(i.key, None)


def cells(b: Books, page: str) -> dict[str, dict]:
    """The columns of both lists that come from the items."""
    from . import sets
    have, out = stock.on_hand(b), {}
    q = lambda i: have.get(i.pk, (ZERO,))[0]  # noqa: E731
    mine: dict[str, list[Item]] = {}
    for i in b.items.values():
        if i.data.get("group"):
            mine.setdefault(i.data["group"], []).append(i)
    for x in Simple.objects.filter(book=b.book, page=page):
        if page == "itemgroups" and mine.get(x.key):
            on = [i for i in mine[x.key] if i.active or x.status == "Inactive"]
            out[x.key] = {"Attributes": attributes(x.data.get("v") or {}), "Items": str(len(on)), "Stock on Hand": num(sum((q(i) for i in on), ZERO))}
        elif page == "composite" and (i := next(iter(of_set(b, x)), None)):
            out[x.key] = {"Parts": ", ".join(f"{num(n)} {p.name}" for p, n in sets.parts_of(b, x)), "Rate": fm(i.rate), "Stock on Hand": num(q(i)), "SKU": i.sku}
    return out


def blocks(b: Books, a, x: Simple) -> list[dict]:
    from . import sets
    from .records import note, table
    have, cost = stock.on_hand(b), a.may("See cost price and profit")
    q = lambda i: num(have.get(i.pk, (ZERO,))[0]) if i.track else ""  # noqa: E731
    if x.page == "itemgroups":
        rows = [{"go": f"items/{i.key}", "v": [i.name + ("" if i.active else " (inactive)"), i.sku, q(i), fm(i.cost) if cost else "", fm(i.rate), "" if i.reorder is None else num(i.reorder)]} for i in of_group(b, x)]
        return [table(["Item Name", "SKU", ("Stock on Hand", "r"), ("Cost Price", "r"), ("Selling Price", "r"), ("Reorder Point", "r")], rows, title="Items of the group")] if rows else []
    parts = sets.parts_of(b, x)
    i = next(iter(of_set(b, x)), None)
    return [table(["Item", ("Quantity", "r"), ("Selling Price", "r"), ("Cost Price", "r"), ("Stock on Hand", "r")], [{"go": f"items/{p.key}", "v": [p.name, num(n), fm(p.rate), fm(p.cost) if cost else "", q(p)]} for p, n in parts], title="Associated Items"),
            note(f"The stock of the parts is enough for {sets.possible(b, x)} sets." + (f" The set is the item {i.name}, {q(i)} {i.unit} in stock." if i else ""))] if parts else []
