"""What a document was made from. A line that came from an order, an unbilled expense or the time sheet says so in `src`
("salesorder-2:0", "expense-7:0", "time:ts3"); the sources follow when the document is saved, voided or deleted."""
from __future__ import annotations

from . import store
from .books import Books, live
from .models import Document, Simple
from .prefs import pref
from .sums import D, ZERO

PART = {"salesorder": "inv", "purchaseorder": "bil"}


def _whole(doc: Document, done: dict) -> tuple:
    want = sum((l.qty for l in doc.lines.all() if l.qty > 0), ZERO)
    have = sum((min(D(done.get(str(l.n))), l.qty) for l in doc.lines.all()), ZERO)
    gone = sum((D((doc.data.get("gone") or {}).get(str(l.n))) for l in doc.lines.all()), ZERO)
    return want, have, gone


def order_done(doc: Document) -> dict:
    """Quantity taken from each line of an order. An order that came in with only a share (demo client, import) gets it from the share."""
    if "done" in doc.data:
        return dict(doc.data["done"])
    share = D(doc.data.get(PART[doc.kind]))
    return {str(l.n): str(l.qty * share) for l in doc.lines.all()} if share else {}


def _order(b: Books, doc: Document, n: str, qty, sign: int):
    done = order_done(doc)
    done[n] = str(max(D(done.get(n)) + sign * D(qty), ZERO))
    set_order(b, doc, done)


def set_order(b: Books, doc: Document, done: dict):
    want, have, gone = _whole(doc, done)
    part = D(1) if want and have + gone >= want else (have / want).quantize(D("0.0001")) if want else ZERO
    extra = {"rec": part if D(doc.data.get("rec")) < part else doc.data.get("rec") or 0} if doc.kind == "purchaseorder" else {}
    store.change(b, doc, done=done, **{PART[doc.kind]: part}, **extra)
    close_order(b, doc)


def close_order(b: Books, doc: Document):
    """When an order is closed (Settings, Sales Orders and Purchase Orders): by its invoice or bill, by the goods, or by both."""
    if doc.status in ("Draft", "Pending Approval", "Void", "Cancelled"):
        return
    paper = D(doc.data.get(PART[doc.kind])) >= 1
    if doc.kind == "salesorder":
        goods, want, closed = bool(doc.data.get("ship2")), {"shipment is done": "g", "both": "pg"}.get(pref(b, "so_close"), "p"), "Closed"
    else:
        goods, want, closed = D(doc.data.get("rec")) >= 1, {"When a Purchase Receive is recorded": "g", "When Receives and Bills are recorded": "pg"}.get(pref(b, "po_close"), "p"), "Billed" if paper else "Closed"
    full = (paper or "p" not in want) and (goods or "g" not in want)
    status = closed if full else "Open" if doc.status in ("Closed", "Billed") else doc.status
    if status != doc.status:
        store.change(b, doc, status=status)


def use(b: Books, doc: Document, lines: list[dict], sign: int = 1):
    """sign 1: these lines stand in a document now; -1: not any more."""
    for l in lines:
        src = str(l.get("src") or "")
        if not src:
            continue
        key, _, n = src.rpartition(":")
        if key == "time":
            t = Simple.objects.filter(book=b.book, page="timesheet", key=n).first()
            if t:
                t.status = "Invoiced" if sign > 0 else "Unbilled"
                t.data["invoice"] = doc.key if sign > 0 else ""
                t.save()
            continue
        x = b.document(key)
        if x is None:
            continue
        if x.kind in PART:
            _order(b, x, n, l.get("qty"), sign)
        elif x.kind == "expense":
            store.change(b, x, status="Invoiced" if sign > 0 else "Unbilled", invoiced=doc.key if sign > 0 else None)
        elif x.kind == "bill":
            done = {**(x.data.get("charged") or {})}
            done[n] = doc.key if sign > 0 else ""
            store.change(b, x, charged=done)


def made_from(b: Books, doc: Document, src: Document):
    """A whole document was turned into another one."""
    if src.kind == "quote" and doc.kind in ("invoice", "salesorder"):
        store.change(b, src, status="Invoiced" if doc.kind == "invoice" else "Accepted", made=doc.key)
    elif src.kind == "challan" and doc.kind == "invoice":
        store.change(b, src, status="Delivered", invst="Invoiced", made=doc.key)
    elif src.kind == "salesorder" and doc.kind == "challan":
        store.change(b, src, ship2=1)


def undone(b: Books, doc: Document):
    """The document was voided or deleted: its sources are open again."""
    use(b, doc, b.as_dict(doc)["lines"], -1)
    for src in Document.objects.filter(book=b.book, data__made=doc.key):
        if src.kind == "quote":
            store.change(b, src, status="Sent", made=None)
        elif src.kind == "challan":
            store.change(b, src, status="Open", invst=None, made=None)


__all__ = ["live", "made_from", "order_done", "set_order", "undone", "use"]
