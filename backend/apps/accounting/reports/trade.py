"""Sales, Receivables, Payments Received, Payables, Purchases and Expenses, Inventory (brief, G7)."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from django.db.models import Max

from .. import ledger, lists, openitems, stock
from ..books import balance, day, state
from ..gstbooks import docs, lines_of
from ..links import order_done
from ..models import Allocation, Document, DocumentLine, ItemLot, StockMove
from ..spec import spec
from ..sums import D, ZERO, allowed, r2
from ..text import date, fm, num
from .base import C, Ctx, Qty, R, Rep, go_doc, go_party, name_of, party, state_cell
from .statements import x_cols


def INR(d, v):
    return r2(v * d.fx)


def whole(d):
    """What the paper says, before the tax that is kept back."""
    return d.total + (d.tds if d.kind in ("bill", "opbill") else ZERO)


def tax(d):
    return d.cgst + d.sgst + d.igst + d.cess


# ------------------------------------------------ sales

def sbc(x: Ctx) -> Rep:
    g: dict = {}
    for d in docs(x.b, ("invoice", "creditnote"), x.start, x.to, x.o.cc):
        r, s = g.setdefault(d.party_id, [0, ZERO, ZERO]), 1 if d.kind == "invoice" else -1
        r[0] += s > 0
        r[1] += s * INR(d, d.sub)
        r[2] += s * INR(d, d.total)
    rows = [R([party(x.b, k), *v], go=go_party(x.b, k)) for k, v in sorted(g.items(), key=lambda kv: -kv[1][1])]
    return Rep(x_cols("sbc"), rows, (1, 2, 3), note="Credit notes are taken off.", key=0, main=2)


def _by_item(x: Ctx, kinds, minus) -> list[R]:
    g, ds = {}, docs(x.b, kinds, x.start, x.to, x.o.cc)
    ls = lines_of(ds)
    for d in ds:
        s = -1 if d.kind == minus else 1
        for l in ls[d.pk]:
            if l.item_id is None:
                continue
            r = g.setdefault(l.item_id, [ZERO, ZERO])
            if s > 0 or d.data.get("back"):
                r[0] += s * l.qty
            r[1] += s * INR(d, l.net)
    return [R([x.b.item_of[k].name, x.b.item_of[k].sku, Qty(q), v, r2(v / q) if q else ZERO], go=f"items/{x.b.item_of[k].key}") for k, (q, v) in sorted(g.items(), key=lambda kv: -kv[1][1])]


def sbi(x: Ctx) -> Rep:
    return Rep(x_cols("sbi"), _by_item(x, ("invoice", "creditnote"), "creditnote"), (2, 3), note="Credit notes are taken off.", key=0, main=3)


def sbs(x: Ctx) -> Rep:
    g: dict = {}
    ds = docs(x.b, ("invoice", "creditnote"), x.start, x.to, x.o.cc)
    of = {d.key: d for d in Document.objects.filter(book=x.b.book, key__in=[d.data.get("inv") for d in ds if d.kind == "creditnote" and d.data.get("inv")])}
    for d in ds:
        src = d if d.kind == "invoice" else of.get(d.data.get("inv")) or d
        r = g.setdefault(src.data.get("sp") or "No salesperson", [0, ZERO, ZERO, 0, ZERO, ZERO])
        n = 0 if d.kind == "invoice" else 3
        r[n] += 1
        r[n + 1] += INR(d, d.sub)
        r[n + 2] += INR(d, d.total)
    return Rep(x_cols("sbs"), [R([k, *v, v[1] - v[4], v[2] - v[5]]) for k, v in sorted(g.items())], tuple(range(1, 9)), key=0, main=7)


def _register(x: Ctx, key: str, kinds) -> Rep:
    sale, rows = key == "sreg", []
    ds = [d for d in docs(x.b, kinds, x.start, x.to, x.o.cc) if d.kind != "expense" or tax(d)]
    ls = {} if sale else lines_of(ds)
    for d in ds:
        s, p = -1 if d.kind in ("creditnote", "vendorcredit") else 1, x.b.party_of.get(d.party_id)
        no = d.data.get("ref") if d.kind == "expense" and d.data.get("ref") else d.number
        itc = sum((l.cgst + l.sgst + l.igst for l in ls.get(d.pk, []) if allowed(l.itc)), ZERO)
        rows.append(R([d.date, no, p.name if p else "", p.gstin if p else "", *([lists.state_name(d.pos)] if sale else []), s * INR(d, d.sub), *(s * INR(d, v) for v in (d.cgst, d.sgst, d.igst)),
                       *([] if sale else [s * INR(d, itc)]), s * INR(d, whole(d))], go=go_doc(x.b, d)))
    return Rep(x_cols(key), rows, tuple(range(5, 10)) if sale else tuple(range(4, 10)))


def sreg(x: Ctx) -> Rep:
    return _register(x, "sreg", ("invoice", "creditnote"))


def preg(x: Ctx) -> Rep:
    return _register(x, "preg", ("bill", "expense", "vendorcredit"))


# ------------------------------------------------ inventory

def invsum(x: Ctx) -> Rep:
    want = {"salesorder": defaultdict(lambda: ZERO), "purchaseorder": defaultdict(lambda: ZERO)}
    for l in DocumentLine.objects.filter(document__book=x.b.book, document__kind__in=want, document__status__in=("Open", "Partially Invoiced", "Partially Billed", "Partially Received", "Confirmed", "Issued", "Sent", "Approved"),
                                         document__date__lte=x.to, item__isnull=False).select_related("document"):
        want[l.document.kind][l.item_id] += max(l.qty - D(order_done(l.document).get(str(l.n))), ZERO)
    moves = defaultdict(list)
    for m in StockMove.objects.filter(book=x.b.book, date__lte=x.to).values_list("item_id", "date", "qty"):
        moves[m[0]].append(m[1:])
    rows = []
    for i in x.b.items.values():
        if not i.track:
            continue
        ms, com = moves[i.pk], want["salesorder"][i.pk]
        q = sum((v for _, v in ms), ZERO)
        now = [v for d, v in ms if d >= x.start]
        rows.append(R([i.name, i.sku, Qty(i.reorder) if i.reorder is not None else "", *map(Qty, (want["purchaseorder"][i.pk], sum((v for v in now if v > 0), ZERO), -sum((v for v in now if v < 0), ZERO), q, com, q - com))], go=f"items/{i.key}"))
    return Rep(x_cols("invsum"), rows)


def invval(x: Ctx) -> Rep:
    have = stock.on_hand(x.b, x.to)
    rows = [R([i.name, i.sku, Qty(have.get(i.pk, (ZERO, ZERO))[0]), have.get(i.pk, (ZERO, ZERO))[1]], go=f"reports/stkled?item={i.key}") for i in x.b.items.values() if i.track]
    book, all_ = ledger.balances(x.b, x.to).get("stock", ZERO), sum((r.v[3] for r in rows), ZERO)
    how = "FIFO" if (x.b.setting("costing") or "FIFO") == "FIFO" else "weighted average"
    return Rep(x_cols("invval"), rows, (2, 3), note=f"Method: {how}, where an item has none of its own." + ("" if book != all_ else f" The total equals the ledger Inventory Asset: {fm(book)}."),
               red=f"The ledger Inventory Asset shows {fm(book)}. Difference {fm(all_ - book)}." if book != all_ else "")


def fifo(x: Ctx) -> Rep:
    rows, lots = [], ItemLot.objects.filter(book=x.b.book, date__lte=x.to).select_related("document").order_by("item_id", "id")
    for l in lots:
        d = l.document
        rows.append(R([l.date, f"{name_of(d.kind)} {d.number}" if d else "Opening stock", party(x.b, d.party_id) if d else "", x.b.item_of[l.item_id].name, Qty(l.qty), r2(l.rate), r2(l.qty * l.rate), Qty(l.left)],
                      go=go_doc(x.b, d) if d else f"items/{x.b.item_of[l.item_id].key}"))
    return Rep(x_cols("fifo"), rows, note="Quantity left is as of today." if x.to < x.b.today else "")


def _items(x: Ctx) -> dict:
    its = sorted((i for i in x.b.items.values() if i.track), key=lambda i: i.name.lower())
    now = x.o.item if any(i.key == x.o.item for i in its) else its[0].key if its else ""
    return {"key": "item", "label": "Item", "v": now, "items": [[i.key, i.name] for i in its]}


def stkled(x: Ctx) -> Rep:
    pick, rows, q, v = _items(x), [], ZERO, ZERO
    if not pick["v"]:
        return Rep(x_cols("stkled"), [], pick=pick)
    i = x.b.items[pick["v"]]
    before = ZERO, ZERO
    for m in StockMove.objects.filter(book=x.b.book, item=i, date__lte=x.to).select_related("document").order_by("n"):
        q, v = q + m.qty, v + m.value
        if m.date < x.start:
            before = q, v
            continue
        d = m.document
        rows.append(R([m.date, f"{name_of(d.kind)} {d.number}" if d else "Opening stock", party(x.b, d.party_id) if d else "", Qty(m.qty) if m.qty > 0 else None, Qty(-m.qty) if m.qty < 0 else None, Qty(q), r2(m.rate), v], go=go_doc(x.b, d)))
    return Rep(x_cols("stkled"), rows, (3, 4), head=[R([x.start, "Opening stock", "", None, None, Qty(before[0]), "", before[1]], "grp")], foot=[R([x.to, "Closing stock", "", None, None, Qty(q), "", v], "big")], pick=pick)


def abc(x: Ctx) -> Rep:
    got = [(r.v[0], r.v[3], r.go) for r in _by_item(x, ("invoice", "creditnote"), "creditnote") if r.v[3] > 0]
    all_, run, rows, (a, z) = sum((v for _, v, _ in got), ZERO), ZERO, [], spec("limits")["abc"]
    for name, v, go in got:
        k = "A" if 100 * run < a * all_ else "B" if 100 * run < z * all_ else "C"  # the item that crosses a limit still belongs to the class before it
        run += v
        rows.append(R([name, v, f"{(100 * v / all_).quantize(D('0.1'))}%", k], go=go))
    return Rep(x_cols("abc"), rows, (1,), note=f"A: the first {a}% of the sales, B: up to {z}%, C: the rest.")


def adjrep(x: Ctx) -> Rep:
    ds = docs(x.b, ("adjust",), x.start, x.to)
    ls, cost, rows = lines_of(ds), stock.costs(x.b, [d.pk for d in ds]), []
    for d in ds:
        for l in ls[d.pk]:
            v = cost.get(d.pk, {}).get(l.n, ZERO)
            i = x.b.item_of.get(l.item_id)
            back = 2 * r2(-v * D(i.gst) / 200) if d.data.get("itc") and i and l.qty < 0 else ZERO
            rows.append(R([d.date, d.data.get("reason") or "", i.name if i else l.text, Qty(l.qty), v, back], go=go_doc(x.b, d)))
    return Rep(x_cols("adjrep"), rows, (4, 5))


# ------------------------------------------------ who owes what

def _balances(x: Ctx, side: str) -> Rep:
    due, free = defaultdict(lambda: ZERO), openitems.credits(x.b, side, x.to)
    for o in openitems.debts(x.b, side, x.to):
        due[o.party] += o.left
    ids = sorted({k for k, v in (*due.items(), *free.items()) if v}, key=lambda k: party(x.b, k).lower())
    rows = [R([party(x.b, k), due[k], free[k], due[k] - free[k]], go=go_party(x.b, k)) for k in ids]
    return Rep(x_cols("cbal" if side == "ar" else "vbal"), rows, (1, 2, 3))


def cbal(x: Ctx) -> Rep:
    return _balances(x, "ar")


def vbal(x: Ctx) -> Rep:
    return _balances(x, "ap")


def _ages(x: Ctx, side: str) -> Rep:
    g = defaultdict(lambda: [ZERO] * 5)
    for o in openitems.debts(x.b, side, x.to, x.o.cc):
        n = (x.to - o.due).days
        g[o.party][0 if n <= 0 else 1 if n <= 15 else 2 if n <= 30 else 3 if n <= 45 else 4] += o.left
    page = "arad" if side == "ar" else "apad"
    rows = []
    for k in sorted(g, key=lambda k: party(x.b, k).lower()):
        name = party(x.b, k)
        link = f'reports/{page}?per=Custom&from={x.start}&to={x.to}&party={k}'
        rows.append(R([name, *(C(v, go=link) if v else v for v in g[k]), sum(g[k], ZERO)], go=go_party(x.b, k)))
    return Rep(x_cols("aras" if side == "ar" else "apas"), rows, tuple(range(1, 7)))


def aras(x: Ctx) -> Rep:
    return _ages(x, "ar")


def apas(x: Ctx) -> Rep:
    return _ages(x, "ap")


def _aged(x: Ctx, side: str) -> Rep:
    rows = []
    for o in sorted(openitems.debts(x.b, side, x.to, x.o.cc), key=lambda o: (o.due, o.doc.pk)):
        d, late = o.doc, (x.to - o.due).days
        said = ("Overdue" if late > 0 else "Partially Paid" if o.left < o.total else "Open") if x.to < x.b.today or o.journal else state(d, x.b.today)
        rows.append(R([d.date, d.number, name_of(d.kind), state_cell(said), party(x.b, o.party), f"{late} Days" if late > 0 else "", o.total, o.left], go=go_doc(x.b, d)))
    return Rep(x_cols("arad" if side == "ar" else "apad"), rows, (6, 7))


def arad(x: Ctx) -> Rep:
    return _aged(x, "ar")


def apad(x: Ctx) -> Rep:
    return _aged(x, "ap")


def _schedule(x: Ctx, side: str) -> Rep:
    """Ageing of Schedule III, from the due day; disputed and doubtful as marked on the document or the party."""
    from ..assets import add_months
    ar = side == "ar"
    steps = (6, 12, 24, 36) if ar else (12, 24, 36)
    names = ["(i) Undisputed, considered good", "(ii) Undisputed, considered doubtful", "(iii) Disputed, considered good", "(iv) Disputed, considered doubtful"] if ar else \
        ["(i) MSME", "(ii) Others", "(iii) Disputed dues, MSME", "(iv) Disputed dues, others"]
    t = [[ZERO] * (len(steps) + 2) for _ in names]
    for o in openitems.debts(x.b, side, x.to):
        p = x.b.party_of.get(o.party)
        mark = str(o.doc.data.get("mark") or (p.data.get("mark") if p else "") or "")
        second = "oubtful" in mark if ar else not openitems.is_small(x.b, o.party)
        row = t[(2 if "isputed" in mark else 0) + second]
        row[0 if o.due >= x.to else 1 + sum(add_months(o.due, m) <= x.to for m in steps)] += o.left
    rows = [R([n, *r, sum(r, ZERO)]) for n, r in zip(names, t)]
    return Rep(x_cols("ar3" if ar else "ap3"), [*rows, R(["Total", *(sum((r.v[n] for r in rows), ZERO) for n in range(1, len(steps) + 4))], "sum")], note=spec("reportNotes")["ageing3"])


def ar3(x: Ctx) -> Rep:
    return _schedule(x, "ar")


def ap3(x: Ctx) -> Rep:
    return _schedule(x, "ap")


def msme(x: Ctx) -> Rep:
    """Bills of micro and small enterprises: paid in time, or not allowed until they are paid."""
    limit = spec("limits")["msme_days"]
    small = {p.pk: p for p in x.b.parties.values() if openitems.is_small(x.b, p.pk)}
    ds = list(Document.objects.filter(book=x.b.book, kind__in=("bill", "opbill"), party__in=small, date__lte=x.to).exclude(status__in=lists.HOLD).order_by("-date", "-id"))
    left = {o.doc.pk: o.left for o in openitems.debts(x.b, "ap", x.to)}
    paid = dict(Allocation.objects.filter(target__in=ds, date__lte=x.to).exclude(via__status__in=lists.HOLD).values_list("target_id").annotate(d=Max("date")))
    rows = []
    for d in ds:
        ms = small[d.party_id].data.get("msme") or {}
        last, open_ = d.date + dt.timedelta(int(ms.get("days") or limit)), left.get(d.pk, ZERO)
        late = max(0, ((x.to if open_ else paid.get(d.pk) or x.to) - last).days)
        rows.append(R([small[d.party_id].name, ms["type"], d.number, d.date, last, paid.get(d.pk) if not open_ and d.pk in paid else "Not paid", C(late, "bad") if late else 0, INR(d, d.total), open_ if last < x.to else ZERO], go=go_doc(x.b, d)))
    return Rep(x_cols("msme"), rows, (8,), note=spec("reportNotes")["msme"])


# ------------------------------------------------ lists of documents, drawn from the lists of the pages

def _plain(x: Ctx, key: str, page: str, take: list[str], amount: str, left: str = "", dated=True) -> Rep:
    """A list of a page with its own columns: `take` are the columns of the page in the order of the report."""
    cols, rows = lists.page_spec(page)["cols"], []
    for r in lists.rows_of(x.b, page, x.a):
        d = r.of
        if dated and not x.start <= d.date <= x.to:
            continue
        v = []
        for c in take:
            shown, k = r.cells.get(c, ""), r.keys.get(c, "")
            if c == amount:
                v.append(INR(d, d.total))
            elif c == left:
                v.append(INR(d, balance(d)))
            elif isinstance(shown, dict) and shown.get("k") in ("s", "d"):
                v.append(C(shown["t"], shown["k"]))
            elif c.endswith("Date") or c == "Date":
                v.append(day(k) if k else "")
            else:
                v.append(shown["t"] if isinstance(shown, dict) else shown)
        rows.append((d.date, d.pk, R(v, go=f"{page}/{r.id}"), d.status))
    rows.sort(key=lambda r: r[:2], reverse=True)
    for _, _, r, status in rows:  # a cancelled paper stands in the list and not in the total
        if status in ("Void", "Rejected"):
            r.v = [ZERO if c in (amount, left) else v for c, v in zip(take, r.v)]
    missing = [c for c in take if c not in cols and c not in (amount, left)]
    if missing:
        raise KeyError(missing)
    return Rep(x_cols(key), [r for _, _, r, _ in rows], tuple(n for n, c in enumerate(take) if c in (amount, left) and c))


def _of(key, page, take, amount="Amount", left="", dated=True):
    return lambda x: _plain(x, key, page, take, amount, left, dated)


def qtd(x: Ctx) -> Rep:
    """With the invoice that was made from the quote."""
    made = {d.key: str(d.data.get("made") or "") for d in Document.objects.filter(book=x.b.book, kind="quote", data__has_key="made")}
    inv = dict(Document.objects.filter(book=x.b.book, kind="invoice", key__in=made.values()).values_list("key", "number"))
    rep = _plain(x, "qtd", "quotes", ["Status", "Date", "Expiry Date", "Quote Number", "Reference#", "Customer Name", "Amount"], "Amount")
    for r in rep.rows:
        r.v.insert(6, inv.get(made.get(r.go.split("/", 1)[1]), ""))
    rep.sums = (7,)
    return rep


def rid(x: Ctx) -> Rep:
    rep = _plain(x, "rid", "recinvoices", ["Status", "Profile Name", "Customer Name", "Frequency", "Last Invoice Date", "Next Invoice Date", "Amount"], "Amount", dated=False)
    ends = {d.key: day(d.data.get("end") or d.data.get("exp")) for d in Document.objects.filter(book=x.b.book, kind="recinvoice")}
    for r in rep.rows:
        r.v.insert(6, ends.get(r.go.split("/", 1)[1]) or "Never")
    rep.sums = (7,)
    return rep


def ttp(x: Ctx) -> Rep:
    g = defaultdict(lambda: [0] * 4)
    for a in Allocation.objects.filter(book=x.b.book, source__kind="receipt", target__isnull=False, date__gte=x.start, date__lte=x.to).exclude(via__status__in=lists.HOLD).exclude(source__data__has_key="bounced").select_related("target"):
        n = (a.date - a.target.date).days
        g[a.target.party_id][0 if n <= 15 else 1 if n <= 30 else 2 if n <= 45 else 3] += 1
    return Rep(x_cols("ttp"), [R([party(x.b, k), *(f"{round(100 * n / sum(v))}%" for n in v)], go=go_party(x.b, k)) for k, v in sorted(g.items(), key=lambda kv: party(x.b, kv[0]).lower())],
               note="The share of the payments of each customer, counted from the date of the invoice.")


def _refunds(x: Ctx, key: str, kinds) -> Rep:
    rows = []
    for a in Allocation.objects.filter(book=x.b.book, via__kind="refund", source__kind__in=kinds, date__gte=x.start, date__lte=x.to).exclude(via__status__in=lists.HOLD).select_related("via", "source").order_by("date", "id"):
        v = a.via
        how = v.data.get("mode") or (x.b.accounts[v.data["via"]].name if v.data.get("via") in x.b.accounts else "")
        rows.append(R([v.date, v.data.get("ref") or v.number or a.source.number, party(x.b, v.party_id or a.source.party_id), how, INR(v, a.amount)], go=go_doc(x.b, a.source)))
    return Rep(x_cols(key), rows, (4,))


def crf(x: Ctx) -> Rep:
    return _refunds(x, "crf", ("creditnote", "receipt"))


def vrf(x: Ctx) -> Rep:
    return _refunds(x, "vrf", ("vendorcredit", "payment"))


def paid(x: Ctx) -> Rep:
    """Payments made, with the account the money came from."""
    rep = _plain(x, "paid", "payments", ["Payment#", "Date", "Vendor Name", "Mode", "Bill#", "Amount", "Unused Amount"], "Amount", "Unused Amount")
    via = {d.key: d.data.get("via") for d in Document.objects.filter(book=x.b.book, kind="payment")}
    for r in rep.rows:
        a = x.b.accounts.get(via.get(r.go.split("/", 1)[1]))
        r.v.insert(4, a.name if a else "")
    rep.sums = (6, 7)
    return rep


def pobv(x: Ctx) -> Rep:
    g: dict = {}
    for d in docs(x.b, ("purchaseorder",), x.start, x.to):
        r = g.setdefault(d.party_id, [0, ZERO])
        r[0] += 1
        r[1] += INR(d, d.total)
    return Rep(x_cols("pobv"), [R([party(x.b, k), *v], go=go_party(x.b, k)) for k, v in sorted(g.items(), key=lambda kv: -kv[1][1])], (1, 2))


# ------------------------------------------------ purchases and expenses

def pbv(x: Ctx) -> Rep:
    g: dict = {}
    for d in docs(x.b, ("bill", "expense", "vendorcredit"), x.start, x.to, x.o.cc):
        r, s = g.setdefault(d.party_id, [0, 0, ZERO, ZERO]), -1 if d.kind == "vendorcredit" else 1
        if s > 0:
            r[d.kind == "bill"] += 1
        r[2] += s * INR(d, d.sub)
        r[3] += s * INR(d, d.sub + tax(d))
    return Rep(x_cols("pbv"), [R([party(x.b, k) or "No vendor", *v], go=go_party(x.b, k)) for k, v in sorted(g.items(), key=lambda kv: -kv[1][2])], (1, 2, 3, 4), note="Vendor credits are taken off.", key=0, main=3)


def pbi(x: Ctx) -> Rep:
    rows = [R([r.v[0], *r.v[2:]], go=r.go) for r in _by_item(x, ("bill", "expense", "vendorcredit"), "vendorcredit")]
    return Rep(x_cols("pbi"), rows, (1, 2), note="Vendor credits are taken off.", key=0, main=2)


def _spent(x: Ctx):
    ds = docs(x.b, ("expense",), x.start, x.to, x.o.cc)
    return ds, lines_of(ds)


def _client(x: Ctx, d) -> str:
    p = x.b.parties.get(d.data.get("cust"))
    return p.name if p else ""


def expd(x: Ctx) -> Rep:
    ds, ls = _spent(x)
    acc = x.b.account_of
    return Rep(x_cols("expd"), [R([state_cell(d.status), d.date, d.data.get("ref") or d.number, party(x.b, d.party_id), ", ".join(dict.fromkeys(acc[l.account_id].name for l in ls[d.pk] if l.account_id)), _client(x, d), INR(d, d.sub),
                                   INR(d, d.sub + tax(d))], go=go_doc(x.b, d)) for d in ds], (6, 7))


def expc(x: Ctx) -> Rep:
    """By the account of each line; a bill of two accounts counts in both with its part."""
    ds, ls = _spent(x)
    g: dict = {}
    for d in ds:
        for l in ls[d.pk]:
            r = g.setdefault(l.account_id, [ZERO, ZERO])
            r[0] += INR(d, l.net)
            r[1] += INR(d, l.net + l.cgst + l.sgst + l.igst)
    name = lambda k: x.b.account_of[k] if k else None  # noqa: E731
    return Rep(x_cols("expc"), [R([name(k).name if k else "Items", *v], go=x.acctx(name(k).key) if k else "") for k, v in sorted(g.items(), key=lambda kv: -kv[1][0])], (1, 2), key=0, main=1)


def expcu(x: Ctx) -> Rep:
    g: dict = {}
    for d in _spent(x)[0]:
        p = x.b.parties.get(d.data.get("cust"))
        if p:
            r = g.setdefault(p.pk, [0, ZERO, ZERO])
            r[0] += 1
            r[1] += INR(d, d.sub)
            r[2] += INR(d, d.sub + tax(d))
    return Rep(x_cols("expcu"), [R([party(x.b, k), *v], go=go_party(x.b, k)) for k, v in sorted(g.items(), key=lambda kv: -kv[1][1])], (1, 2, 3), key=0, main=2)


def expp(x: Ctx) -> Rep:
    g: dict = {}
    for d in _spent(x)[0]:
        if d.data.get("proj"):
            r = g.setdefault(d.data["proj"], [_client(x, d), 0, ZERO])
            r[1] += 1
            r[2] += INR(d, d.sub)
    return Rep(x_cols("expp"), [R([k, *v]) for k, v in sorted(g.items())], (2, 3), key=0, main=3)


def expm(x: Ctx) -> Rep:
    g: dict = {}
    for d in _spent(x)[0]:
        if D(d.data.get("km")):
            r = g.setdefault(d.data.get("emp") or "No employee", [ZERO, ZERO])
            r[0] += D(d.data["km"])
            r[1] += INR(d, d.sub)
    return Rep(x_cols("expm"), [R([k, f"{num(v[0])} km", v[1]]) for k, v in sorted(g.items())], (2,))


def cash10(x: Ctx) -> Rep:
    """Everything paid in cash to one person on one day: expenses, bills and journals on the cash ledger."""
    limit, g = D(x.b.setting("cash_limit", spec("limits")["cash_day"])), {}
    cash = [k for k, a in x.b.accounts.items() if a.type == "Cash"]
    for d in docs(x.b, ("expense", "payment"), x.start, x.to):
        if d.data.get("via") in cash:
            who = d.data.get("cash10") or party(x.b, d.party_id) or d.data.get("notes") or "Not named"
            r = g.setdefault((d.date, who), [0, ZERO, d])
            r[0] += 1
            r[1] += INR(d, d.total)
    return Rep(x_cols("cash10"), [R([k[0], k[1], v[0], v[1]], go=go_doc(x.b, v[2])) for k, v in sorted(g.items()) if v[1] > limit], (3,), note=spec("reportNotes")["cash10"])


ALL = {"sbc": sbc, "sbi": sbi, "sbs": sbs, "sreg": sreg, "preg": preg, "invsum": invsum, "invval": invval, "fifo": fifo, "stkled": stkled, "abc": abc, "adjrep": adjrep, "cbal": cbal, "vbal": vbal, "aras": aras, "apas": apas,
       "arad": arad, "apad": apad, "ar3": ar3, "ap3": ap3, "msme": msme, "qtd": qtd, "rid": rid, "ttp": ttp, "crf": crf, "vrf": vrf, "paid": paid, "pobv": pobv, "pbv": pbv, "pbi": pbi, "expd": expd, "expc": expc, "expcu": expcu,
       "expp": expp, "expm": expm, "cash10": cash10,
       "invd": _of("invd", "invoices", ["Status", "Date", "Due Date", "Invoice#", "Order Number", "Customer Name", "Amount", "Balance Due"], left="Balance Due"),
       "retd": _of("retd", "retainers", ["Status", "Date", "Retainer Invoice Number", "Customer Name", "Amount", "Unused Amount"], left="Unused Amount"),
       "dcd": _of("dcd", "challans", ["Status", "Date", "Delivery Challan#", "Customer Name", "Invoice Status", "Amount"]),
       "sod": _of("sod", "salesorders", ["Order Status", "Date", "Sales Order#", "Customer Name", "Expected Shipment Date", "Invoiced", "Amount"]),
       "recd": _of("recd", "receipts", ["Payment#", "Date", "Customer Name", "Mode", "Invoice#", "Amount", "Unused Amount"], left="Unused Amount"),
       "cnd": _of("cnd", "creditnotes", ["Status", "Date", "Credit Note#", "Customer Name", "Amount", "Balance"], left="Balance"),
       "billd": _of("billd", "bills", ["Status", "Date", "Due Date", "Bill#", "Vendor Name", "Amount", "Balance Due"], left="Balance Due"),
       "pod": _of("pod", "purchaseorders", ["Status", "Date", "Delivery Date", "Purchase Order#", "Vendor Name", "Amount"])}
