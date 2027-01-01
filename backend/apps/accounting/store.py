"""
Saving. The only place that writes documents, and with them lines, allocations, stock, entries, totals and the audit trail, all in
one transaction and with the books of the client locked (brief, O4).

  put(b, d)         saves a document given as a dict (sums.py says what stands in it)
  change(b, doc, **fields)   changes single fields of a saved document (a state, a bounce, a write off) and posts again
  remove(b, doc)    deletes what was never in the books: a draft
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError

from . import stock
from .books import Books, HOLD, KINDS_PARTY, day, year_of
from .models import Allocation, Book, BookEvent, Document, DocumentLine, Entry, EntryLine, Item, NumberSeries, PeriodLock, StockMove
from .posting import Draft, L, Writer, drafts_of
from .sums import D, ZERO, calc
from .spec import spec

PART = {"invoice": "Sales", "creditnote": "Sales", "receipt": "Sales", "bill": "Purchases", "expense": "Purchases", "vendorcredit": "Purchases", "payment": "Purchases",
        "boe": "Purchases", "transfer": "Banking"}


def part_of(kind: str) -> str:
    return PART.get(kind, "Accounts")


def open_books(book_id: int) -> Books:
    """The books, locked until the request ends: two people who save at the same moment come one after the other."""
    return Books(Book.objects.select_for_update(of=("self",)).select_related("client").get(pk=book_id))


def who() -> str:
    u = get_current_user()
    return "" if u is None else f"{u.get_full_name() or u.username}"


def log(b: Books, action: str, text: str, page="", key="", number="", why="", old=None, new=None, exception=False, at=None, by=""):
    return BookEvent.objects.create(book=b.book, user=get_current_user(), who=(by or who())[:150], action=action, page=page, key=key, number=number, text=text, why=why or "",
                                    old=old, new=new, exception=exception, at=at or timezone.now())


# ------------------------------------------------ locked periods

def lock_on(b: Books, kind: str, date: dt.date) -> PeriodLock | None:
    for l in _locks(b):
        if l.part == part_of(kind) and date <= l.date and not (l.open_from and l.open_to and l.open_from <= date <= l.open_to):
            return l
    return None


def _locks(b: Books) -> list[PeriodLock]:
    if not hasattr(b, "_lock_rows"):
        b._lock_rows = list(PeriodLock.objects.filter(book=b.book))
    return b._lock_rows


def must_be_open(b: Books, kind: str, *dates):
    for date in dates:
        l = date and lock_on(b, kind, date)
        past = getattr(b, "past_lock", None)
        if l and past is not None:  # the preference "Ask for the reason", and a person with the right to it
            from .forms import Ask
            if not past["ok"]:
                raise Ask(ask="sure", title="This period is locked", text=f"{part_of(kind)} is locked up to {l.date:%d-%b-%Y}. Reason: {l.reason or '-'}. You may change it with a reason. It stands in the Exception Report.", yes="Go on", code="locked")
            if not past["why"]:
                raise Ask(ask="why", title="Reason for the change in a locked period", text=f"Locked up to {l.date:%d-%b-%Y}.", yes="Save")
            if not past.get("told"):
                log(b, "locked", f"Entry of {date:%d-%b-%Y} in a locked period ({part_of(kind)}, up to {l.date:%d-%b-%Y})", "locking", why=past["why"], exception=True)
                past["told"] = True
            continue
        if l:
            raise BusinessRuleError(f"{part_of(kind)} is locked up to {l.date:%d-%b-%Y}. Reason: {l.reason or '-'}. Use a later date, or ask the Partner to unlock the period in "
                                    "Accountant, Transaction Locking. Every unlock is written down.", code="locked")


# ------------------------------------------------ numbers

def year_name(date: dt.date) -> str:
    y = year_of(date).year
    return f"{y}-{(y + 1) % 100:02d}"


def series(b: Books, kind: str, date: dt.date) -> NumberSeries:
    """The series of a kind of document for the GSTIN and the financial year. Made when it is first needed."""
    gstin = b.book.org.get("gstin") or ""
    last = NumberSeries.objects.filter(book=b.book, kind=kind, gstin=gstin).order_by("-id").first()
    rule = last.restart if last else "Every financial year"
    year = {"Never": "", "Every month": f"{date:%Y-%m}"}.get(rule, year_name(date))
    got = NumberSeries.objects.select_for_update().filter(book=b.book, kind=kind, gstin=gstin, year=year).first()
    if got:
        return got
    y, prefix = year_name(date)[2:], ""
    if last and last.prefix:
        prefix = last.prefix.replace(last.year[2:], y) if last.year else last.prefix
    else:
        prefix = (spec("series").get(kind) or [f"{kind[:3].upper()}/", 3])[0].replace("{year}", y)
    width = last.width if last else (spec("series").get(kind) or ["", 3])[1]
    return NumberSeries.objects.create(book=b.book, kind=kind, gstin=gstin, year=year, prefix=prefix, width=width, restart=rule)


def next_number(b: Books, kind: str, date: dt.date, take: bool = True) -> str:
    """The server gives the number at the moment of saving, so two people never get the same one. take=False only shows it."""
    s = series(b, kind, date)
    n = s.next
    used = set(Document.objects.filter(book=b.book, kind=kind, number__startswith=s.prefix).values_list("number", flat=True)) if s.prefix else \
        set(Document.objects.filter(book=b.book, kind=kind).values_list("number", flat=True))
    while f"{s.prefix}{n:0{s.width}d}" in used:
        n += 1
    if take:
        s.next = n + 1
        s.save()
    return f"{s.prefix}{n:0{s.width}d}"


def new_key(b: Books, kind: str) -> str:
    from .models import Document as Doc
    n = Doc.objects.filter(book=b.book, kind=kind).count() + 1
    while Doc.objects.filter(book=b.book, key=f"{kind}-{n}").exists():
        n += 1
    return f"{kind}-{n}"


# ------------------------------------------------ saving

def _allocations(b: Books, doc: Document, d: dict) -> list[Allocation]:
    if doc.kind in KINDS_PARTY:
        out = []
        for a in d.get("alloc") or []:
            to = b.document(a["to"])
            if to is None:
                raise BusinessRuleError(f"{a['to']} is not there any more.")
            out.append(Allocation(book=b.book, source=doc, target=to, via=doc, amount=D(a["amt"]), tds=D(a.get("tds")), date=doc.date))
        return out
    if doc.kind == "apply":
        return [Allocation(book=b.book, source=b.document(d["from"]), target=b.document(d["to"]), via=doc, amount=D(d["amt"]), date=doc.date)]
    if doc.kind == "refund":
        return [Allocation(book=b.book, source=b.document(d["from"]), via=doc, amount=D(d["amt"]), date=doc.date)]
    return []


def settle(b: Books, ids: Iterable[int] | None = None):
    """How much of each document is used: what was paid on it, and what it gave to others."""
    q = Allocation.objects.filter(book=b.book).exclude(via__status__in=HOLD).exclude(via__data__has_key="bounced")
    docs = Document.objects.filter(book=b.book)
    if ids is not None:
        ids = set(ids)
        q, docs = q.filter(Q(source__in=ids) | Q(target__in=ids)), docs.filter(pk__in=ids)
    used: dict = {}
    paid: dict = {}
    for r in q.values("target_id").annotate(a=Sum("amount"), t=Sum("tds")):
        used[r["target_id"]] = used.get(r["target_id"], ZERO) + r["a"] + r["t"]
    for r in q.values("source_id").annotate(a=Sum("amount")):
        used[r["source_id"]] = used.get(r["source_id"], ZERO) + r["a"]
    for r in Document.objects.filter(book=b.book, kind="receipt", data__has_key="retainer").exclude(status__in=HOLD).exclude(data__has_key="bounced"):  # paid by a receipt that is an advance
        ret = Document.objects.filter(book=b.book, key=r.data["retainer"]).first()
        if ret:
            used[ret.pk] = ret.total
            paid[ret.pk] = (r.key, 1 if r.total <= used.get(r.pk, r.used) else 0)
    if ids is not None:
        docs = Document.objects.filter(Q(pk__in=ids) | Q(book=b.book, kind="retainer"))
    new = []
    for doc in docs.only("pk", "used", "kind", "data"):
        v = used.get(doc.pk, ZERO)
        if doc.kind == "retainer" and (doc.data.get("rc"), doc.data.get("drawn") or 0) != paid.get(doc.pk, (None, 0)):
            rc, drawn = paid.get(doc.pk, (None, 0))
            doc.data = {**{k: x for k, x in doc.data.items() if k not in ("rc", "drawn")}, **({"rc": rc, "drawn": drawn} if rc else {})}
            doc.save(update_fields=["data"])
        if doc.used != v:
            doc.used = v
            new.append(doc)
    Document.objects.bulk_update(new, ["used"], batch_size=500)
    mine = {have.pk: have for have in b._docs.values() if have}
    for doc in new:
        have = mine.get(doc.pk)
        if have:
            have.used = doc.used
            if doc.kind == "retainer":
                have.data = doc.data


def _touched(b: Books, doc: Document) -> set[int]:
    ids = {doc.pk}
    for a in Allocation.objects.filter(Q(via=doc) | Q(source=doc) | Q(target=doc)):
        ids |= {a.source_id, a.via_id} | ({a.target_id} if a.target_id else set())
    return ids


def put(b: Books, d: dict, doc: Document | None = None) -> Document:
    """Saves one document. The checks of the form were made before (forms.py); locks and balances are looked at again here."""
    s = calc(d)
    if doc is None:
        d.setdefault("id", new_key(b, d["t"]))
    cols, rows = b.rows_of(d, s)
    items = {r["item"] for r in rows if r["item"]}
    touched = set()
    if doc is None:
        doc = Document(book=b.book, **cols)
        doc.save()
    else:
        items |= {b.item_of[i] for i in doc.lines.exclude(item=None).values_list("item_id", flat=True)}
        touched = _touched(b, doc)
        for k, v in cols.items():
            setattr(doc, k, v)
        doc.version += 1
        doc.save()
        doc.lines.all().delete()
        Allocation.objects.filter(via=doc).delete()
    DocumentLine.objects.bulk_create([DocumentLine(document=doc, **r) for r in rows])
    b._docs[doc.key] = doc
    Allocation.objects.bulk_create(_allocations(b, doc, d))
    _after(b, doc, items, touched | _touched(b, doc))
    return doc


def put_many(b: Books, ds: list[dict]) -> list[Document]:
    """Many new documents at once (imports): what put() does, with the balances, the stock and the entries worked out once for all."""
    if not ds:
        return []
    have, n = set(Document.objects.filter(book=b.book).values_list("key", flat=True)), {}
    docs, lines = [], []
    for i, d in enumerate(ds):
        b.tell("Working out the amounts", i, len(ds))
        if not d.get("id"):
            t = d["t"]
            n.setdefault(t, sum(1 for k in have if k.startswith(f"{t}-")))
            while f"{t}-{n[t] + 1}" in have:
                n[t] += 1
            n[t] += 1
            d["id"] = f"{t}-{n[t]}"
        have.add(d["id"])
        cols, rows = b.rows_of(d, calc(d))
        doc = Document(book=b.book, **cols)
        docs.append(doc)
        lines += [DocumentLine(document=doc, **r) for r in rows]
    Document.add_together(docs)
    b._docs.update({doc.key: doc for doc in docs})
    DocumentLine.objects.bulk_create(lines, batch_size=1000)
    gives = [a for doc, d in zip(docs, ds, strict=True) for a in _allocations(b, doc, d)]
    Allocation.objects.bulk_create(gives, batch_size=1000)
    settle(b, {doc.pk for doc in docs} | {a.target_id for a in gives if a.target_id} | {a.source_id for a in gives if a.source_id})
    costs, changed = stock.run(b, sorted({l.item for l in lines if l.item_id}, key=lambda i: i.pk))
    w, own = Writer(b), {doc.pk for doc in docs}
    for i, (doc, d) in enumerate(zip(docs, ds, strict=True)):
        b.tell("Writing the entries", i, len(docs))
        for dr in drafts_of(b, doc, d, costs.get(doc.pk, {})):
            w.add(dr)
    _others(b, changed - own, w)
    w.write()
    bump(b)
    return docs


def void_many(b: Books, docs: list[Document], why: str, **data):
    """Takes many documents out of the books together (an import that is undone). They stay, void, with their numbers."""
    touched, items = set(), set()
    for i, doc in enumerate(docs):
        b.tell("Taking the entries back", i, len(docs))
        touched.add(doc.pk)
        doc.status, doc.void_reason, doc.data = "Void", why, {**doc.data, **data}
        doc.save()
        b._docs[doc.key] = doc
    for a in Allocation.objects.filter(Q(via__in=docs) | Q(source__in=docs) | Q(target__in=docs)):
        touched |= {x for x in (a.source_id, a.target_id, a.via_id) if x}
    settle(b, touched)
    items = {b.item_of[i] for i in DocumentLine.objects.filter(document__in=docs).exclude(item=None).values_list("item_id", flat=True).distinct()}
    _, changed = stock.run(b, sorted(items, key=lambda i: i.pk))
    w = Writer(b)
    for e in Entry.objects.filter(document__in=docs, live=True).select_related("document").prefetch_related("lines"):
        w.turn(e)
    _others(b, changed - {doc.pk for doc in docs}, w)
    w.write()
    bump(b)


def _others(b: Books, ids: set[int], w: Writer):
    """Documents whose cost changed because another one came before them."""
    for other in Document.objects.filter(pk__in=ids).order_by("pk"):
        if lock_on(b, other.kind, other.date):
            correct_cost(b, other, w)
        else:
            post(b, other, w)


def change(b: Books, doc: Document, **data) -> Document:
    """Single fields: columns by their name, everything else goes to `data` (None takes it away)."""
    had = _touched(b, doc)
    for k, v in data.items():
        if k in ("status", "number", "date", "due", "void_reason", "pos", "cost_centre"):
            setattr(doc, k, v)
        elif v is None:
            doc.data.pop(k, None)
        else:
            from .books import plain
            doc.data[k] = plain(v)
    doc.save()
    b._docs[doc.key] = doc
    items = {b.item_of[i] for i in doc.lines.exclude(item=None).values_list("item_id", flat=True)}
    _after(b, doc, items, had | _touched(b, doc))
    return doc


def _after(b: Books, doc: Document, items: set[Item], touched: set[int]):
    settle(b, touched)
    _, changed = stock.run(b, sorted(items, key=lambda i: i.pk))
    w = Writer(b)
    post(b, doc, w)
    _others(b, changed - {doc.pk}, w)
    w.write()
    bump(b)


def bump(b: Books):
    Book.objects.filter(pk=b.book.pk).update(stamp=b.book.stamp + 1)
    b.book.stamp += 1


def post(b: Books, doc: Document, w: Writer) -> bool:
    d = b.as_dict(doc)
    return w.replace(doc, drafts_of(b, doc, d, stock.costs(b, [doc.pk]).get(doc.pk, {})))


def correct_cost(b: Books, doc: Document, w: Writer):
    """The cost of a sale in a locked month changed. Nothing changes there: the difference is booked on the first open day (H4)."""
    want = sum((m.value for m in StockMove.objects.filter(document=doc)), ZERO)
    has = EntryLine.objects.filter(entry__document=doc, entry__live=True, account=b.acc("stock")).aggregate(v=Sum("debit") - Sum("credit"))["v"] or ZERO
    gap = want - has
    if gap:
        on = lock_on(b, doc.kind, doc.date).date + dt.timedelta(1)
        lines = [L("stock", max(gap, ZERO), max(-gap, ZERO)), L("cogs", max(-gap, ZERO), max(gap, ZERO), cc=doc.cost_centre)]
        last = max((e.version for e in Entry.objects.filter(document=doc).only("version")), default=0)
        w.add(Draft(doc, "cost", on, "Cost correction", "Journal", lines, doc.kind, doc.number, text=f"Cost of {doc.number} of {doc.date:%d-%b-%Y} changed by a late entry; that month is locked", version=last))


def post_opening(b: Books):
    """The opening entry: typed balances, old bills party by party, opening stock. What is left over stands in Opening Balance Offset."""
    if getattr(b, "quiet", False):
        return  # an import does it once, at its end
    lines, opening = [], Document.objects.filter(book=b.book, kind="open").first()
    if opening:
        lines += [L(b.account_of[l.account_id].key, l.debit, l.credit, b.party_of[l.party_id].key if l.party_id else None) for l in opening.lines.all() if l.debit or l.credit]
    for doc in Document.objects.filter(book=b.book, kind__in=("opinv", "opbill")).exclude(status__in=HOLD):
        amt = doc.total * doc.fx
        lines.append(L("ar" if doc.kind == "opinv" else "ap", amt if doc.kind == "opinv" else ZERO, amt if doc.kind == "opbill" else ZERO, b.party_of[doc.party_id].key, ref=doc.number))
    lines += [L("stock", stock.r2(i.open_qty * i.open_rate), ref=i.name) for i in b.items.values() if i.track and i.open_qty]
    gap = sum((l.dr - l.cr for l in lines), ZERO)
    if gap:
        lines.append(L("obo", max(-gap, ZERO), max(gap, ZERO)))
    w, old = Writer(b), Entry.objects.filter(book=b.book, part="opening", live=True).prefetch_related("lines").first()
    new = Draft(opening, "opening", b.book.start - dt.timedelta(1), "Opening Balance", "Opening", lines, "open", text="Opening balance")
    if old and w._same(old, new):
        return
    if old:
        w.turn(old)
        new.version = old.version + 1
    if lines:
        w.add(new)
    w.write()
    bump(b)


def set_opening(b: Books, values: dict[str, tuple]):
    """values: ledger -> (debit, credit). Accounts Receivable, Accounts Payable and Inventory Asset are not typed: they come from the parties and items."""
    doc = Document.objects.filter(book=b.book, kind="open").first()
    lines = [{"acc": k, "dr": D(dr), "cr": D(cr)} for k, (dr, cr) in values.items() if (D(dr) or D(cr)) and k not in ("ar", "ap", "stock", "obo")]
    d = {"t": "open", "id": "open", "no": "", "date": b.book.start - dt.timedelta(1), "status": "Published", "lines": lines}
    cols, rows = b.rows_of(d)
    if doc is None:
        doc = Document(book=b.book, **cols)
    else:
        doc.version += 1
        doc.data = {**doc.data, "was": [[b.account_of[l.account_id].key, str(l.debit), str(l.credit)] for l in doc.lines.all()]}
        doc.lines.all().delete()
    doc.save()
    DocumentLine.objects.bulk_create([DocumentLine(document=doc, **r) for r in rows])
    post_opening(b)


def after_item(b: Books, item: Item):
    """An item was saved: another method, opening stock or cost changes the cost of what was sold."""
    _, changed = stock.run(b, [item])
    w = Writer(b)
    for other in Document.objects.filter(pk__in=changed).order_by("pk"):
        correct_cost(b, other, w) if lock_on(b, other.kind, other.date) else post(b, other, w)
    w.write()
    post_opening(b)


def remove(b: Books, doc: Document):
    """Only what never stood in the books."""
    if Entry.objects.filter(document=doc).exists() or doc.status == "Void":
        raise BusinessRuleError("A posted entry is never deleted. Use Void, or make a credit note or a reverse journal. Then the audit trail stays complete.", code="posted")
    had = _touched(b, doc) - {doc.pk}
    Allocation.objects.filter(Q(via=doc) | Q(source=doc) | Q(target=doc)).delete()
    b._docs.pop(doc.key, None)
    doc.delete()
    settle(b, had)
    bump(b)


__all__ = ["after_item", "change", "day", "lock_on", "log", "must_be_open", "next_number", "open_books", "post_opening", "put", "remove", "set_opening", "settle"]
