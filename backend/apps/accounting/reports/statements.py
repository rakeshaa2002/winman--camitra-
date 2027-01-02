"""Business Overview, and the lists of the ledger (brief, G7 and G8)."""
from __future__ import annotations

import datetime as dt

from .. import final, ledger, openitems, recon
from ..assets import add_months
from ..books import Books, day, year_of
from ..models import BankMatch, Document, Entry, EntryLine, Simple
from ..spec import spec
from ..sums import D, ZERO, r2
from ..text import date, fm
from ..text import share
from .base import C, Ctx, R, Rep, go_doc, more, pair, party, spans

ONE = dt.timedelta(1)
G = lambda t, i=0: R([t], "grp", i)  # noqa: E731
BEHIND = "Every figure opens the entries behind it. Amounts are in INR."


def _rows(x: Ctx, heads, runs, flat=False, as_of=False) -> list[R]:
    """Accounts side by side: runs is one {key: amount} for each column."""
    b, side = x.b, pair(x, heads)
    keys = {k for r in runs for k, v in r.items() if v}
    out = []
    for a in sorted(b.accounts.values(), key=lambda a: (a.position, a.pk)):
        if a.key not in keys:
            continue
        vals = [r.get(a.key, ZERO) for r in runs]
        go = [x.acctx(a.key, year_of(h.to) if as_of else h.start, h.to, h.cc or "") for h in heads]
        cells = [vals[0]] if len(heads) == 1 else [C(v, go=g) for v, g in zip(vals, go)]
        out.append(R([a.name, *cells, *(more(vals) if side else [])], i=1, go=go[0] if len(heads) == 1 else ""))
    return out


def _sum(x: Ctx, heads, text, vals, c="sum") -> R:
    return R([text, *vals, *(more(vals) if pair(x, heads) else [])], c)


def _cols(x: Ctx, heads) -> list:
    return ["Account", *((h.name, True) for h in heads), *([("Difference", True), ("%", True)] if pair(x, heads) else [])]


def _keep_zero(x: Ctx, rows: list[R], heads, *types) -> list[R]:
    if x.o.show != "All accounts":
        return rows
    have = {r.v[0] for r in rows}
    for a in sorted(x.b.accounts.values(), key=lambda a: (a.position, a.pk)):
        if a.type in types and a.active and a.name not in have:
            rows.append(R([a.name, *([ZERO] * len(heads)), *(["", ""] if pair(x, heads) else [])], i=1, go=x.acctx(a.key)))
    return rows


def pl(x: Ctx) -> Rep:
    heads = spans(x)
    if x.o.basis == "Cash":
        from ..cashbasis import moved
        runs = [ledger.profit_and_loss(x.b, h.start, h.to, None, moved(x.b, h.start, h.to)) for h in heads]
    else:
        runs = [ledger.profit_and_loss(x.b, h.start, h.to, h.cc) for h in heads]
    rows = []

    def part(title, k, total, kind):
        got = _keep_zero(x, _rows(x, heads, [{a.key: v for a, v in p[k]} for p in runs]), heads, kind)
        rows.extend([G(title), *got, _sum(x, heads, f"Total for {title}", [p[total] for p in runs])])
    big = lambda t, k: rows.append(_sum(x, heads, t, [p[k] for p in runs], "big"))  # noqa: E731
    part("Operating Income", "inc", "tInc", "Income")
    part("Cost of Goods Sold", "cogs", "tCogs", "Cost of Goods Sold")
    big("Gross Profit", "gross")
    part("Operating Expense", "exp", "tExp", "Expense")
    big("Operating Profit", "op")
    part("Non Operating Income", "oi", "tOi", "Other Income")
    part("Non Operating Expense", "oe", "tOe", "Other Expense")
    big("Net Profit/Loss", "net")
    note = " On cash basis an invoice counts when it is paid and a bill when we pay it, in proportion to the amount and without GST." if x.o.basis == "Cash" else ""
    return Rep(_cols(x, heads), rows, note=BEHIND + note)


ASSETS = [("Cash and Bank", ("Cash", "Bank", "Payment Clearing")), ("Accounts Receivable", ("Accounts Receivable",)), ("Stock", ("Stock",)), ("Other Current Assets", ("Other Current Asset",)),
          ("Fixed Assets", ("Fixed Asset",)), ("Other Assets", ("Other Asset", "Deferred Tax Asset"))]
DEBTS = [("Accounts Payable", ("Accounts Payable",)), ("Current Liabilities", ("Other Current Liability", "Credit Card")), ("Long Term Liabilities", ("Long Term Liability", "Other Liability", "Deferred Tax Liability"))]


def bs(x: Ctx) -> Rep:
    heads = spans(x, True)
    runs = [ledger.sheet(x.b, h.to, h.cc) for h in heads]
    rows, zero = [], [ZERO] * len(heads)

    def group(title, types, sign, extra=()):
        got = _rows(x, heads, [{k: sign * v for k, v in s.items() if x.b.accounts[k].type in types} for s, _ in runs], as_of=True)
        got = _keep_zero(x, got, heads, *types)
        got += extra
        if not got:
            return zero
        for r in got:
            r.i = 2
        vals = [sum((sign * v for k, v in s.items() if x.b.accounts[k].type in types), ZERO) for s, _ in runs]
        if extra:
            vals = [v + p for v, (_, p) in zip(vals, runs)]
        rows.extend([G(title, 1), *got, _sum(x, heads, f"Total for {title}", vals)])
        return vals
    plus = lambda *ls: [sum(v, ZERO) for v in zip(*ls)]  # noqa: E731
    rows.append(G("Assets"))
    left = plus(zero, *(group(t, k, 1) for t, k in ASSETS))
    rows.append(_sum(x, heads, "Total for Assets", left, "big"))
    rows.append(G("Liabilities & Equities"))
    right = plus(zero, *(group(t, k, -1) for t, k in DEBTS))
    profit = [p for _, p in runs]
    first = C(profit[0], go=f"reports/pl?from={year_of(heads[0].to)}&to={heads[0].to}")
    right = plus(right, group("Equities", ("Equity",), -1, [R(["Current Year Earnings", first, *profit[1:], *(more(profit) if pair(x, heads) else [])], i=2)]))
    rows.append(_sum(x, heads, "Total for Liabilities & Equities", right, "big"))
    gap = [a - z for a, z in zip(left, right)]
    return Rep(_cols(x, heads), rows, note=("" if any(gap) else "Both sides agree. ") + BEHIND, red=f"Difference {fm(next(g for g in gap if g))}" if any(gap) else "")


def cf(x: Ctx) -> Rep:
    """Indirect method: what is not cash in the result, and what other ledgers took or gave."""
    b, heads = x.b, spans(x)
    accs = sorted((a for a in b.accounts.values() if not ledger.is_pl(a)), key=lambda a: (a.position, a.pk))
    down = lambda a: a.name.startswith("Accumulated")  # noqa: E731
    cash = {a.key for a in accs if a.type in final.CASH}
    op = {a.key for a in accs if a.type in ("Accounts Receivable", "Accounts Payable", "Other Current Asset", "Other Current Liability", "Stock", "Credit Card", "Deferred Tax Asset", "Deferred Tax Liability") or down(a)}
    inv = {a.key for a in accs if a.type in ("Fixed Asset", "Other Asset") and not down(a)}
    runs, sums = [], []
    for h in heads:
        m, p = ledger.moved(b, h.start, h.to, h.cc), ledger.profit_and_loss(b, h.start, h.to, h.cc)["net"]
        first = sum((v for k, v in ledger.balances(b, h.start - ONE, h.cc).items() if k in cash), ZERO)
        parts = [{k: -v for k, v in m.items() if k in keys} for keys in (op, inv, {a.key for a in accs} - op - inv - cash)]
        t = [sum(q.values(), ZERO) for q in parts]
        runs.append(parts)
        sums.append({"first": first, "net": p, "o": p + t[0], "i": t[1], "f": t[2], "all": p + sum(t, ZERO), "last": first + sum((v for k, v in m.items() if k in cash), ZERO)})
    vals = lambda k: [s[k] for s in sums]  # noqa: E731
    part = lambda n: _rows(x, heads, [r[n] for r in runs])  # noqa: E731
    rows = [_sum(x, heads, "Beginning Cash Balance", vals("first"), "big"), G("A. Cash Flow from Operating Activities"), R(_sum(x, heads, "Net Income", vals("net")).v, i=1, go=f"reports/pl?from={x.start}&to={x.to}"), *part(0),
            _sum(x, heads, "Net cash provided by Operating Activities", vals("o")), G("B. Cash Flow from Investing Activities"), *part(1), _sum(x, heads, "Net cash provided by Investing Activities", vals("i")),
            G("C. Cash Flow from Financing Activities"), *part(2), _sum(x, heads, "Net cash provided by Financing Activities", vals("f")), _sum(x, heads, "Net Change in cash (A) + (B) + (C)", vals("all"), "big"),
            _sum(x, heads, "Ending Cash Balance", vals("last"), "big")]
    gap = [s["first"] + s["all"] - s["last"] for s in sums]
    return Rep(_cols(x, heads), rows, note="" if any(gap) else "Agrees with cash and bank in the balance sheet.", red=f"Difference {fm(next(g for g in gap if g))}" if any(gap) else "")


def _three(x: Ctx, kind: str) -> Rep:
    """Schedule III, or the ICAI format where the client is no company."""
    fmt = final.format_of(x.b)
    fmt = final.plain_format(x.b) if final.is_t(fmt) else fmt
    got, _ = final.balance_rows(x.b, x.to, fmt) if kind == "bs" else final.result_rows(x.b, x.start, x.to, fmt)
    now, was = final.title_days(kind, x.start, x.to)
    notes = notes_of(x.b, x.start, x.to, fmt)
    look = {"head": ("grp", 0), "sub": ("sub", 1), "line": ("", 2), "part": ("", 3), "plain": ("", 1), "total": ("big", 0)}
    rows = []
    for r in got:
        c, i = look[r.kind]
        rows.append(R([r.text, notes.get(r.note, "") if r.note else "", r.now, r.was], c, i, f"final?note={r.note}" if r.note else ""))
    gap = next((a.now for a in got if a.text == "TOTAL"), ZERO) - next((a.now for a in reversed(got) if a.text == "TOTAL"), ZERO) if kind == "bs" else ZERO
    return Rep(["Particulars", ("Note No.", False), (now, True), (was, True)], rows, note=f"{fmt}." + (" Both totals agree." if kind == "bs" and not gap else ""), red=f"Difference {fm(gap)}" if gap else "")


def notes_of(b: Books, start: dt.date, to: dt.date, fmt: str) -> dict[str, str]:
    """The number of each note: first the balance sheet, then the profit and loss."""
    one = [r.note for r in final.balance_rows(b, to, fmt)[0] if r.note] + [r.note for r in final.result_rows(b, year_of(to), to, fmt)[0] if r.note]
    return {k: str(n + 1) for n, k in enumerate(dict.fromkeys(one))}


def pl3(x: Ctx) -> Rep:
    return _three(x, "pl")


def bs3(x: Ctx) -> Rep:
    return _three(x, "bs")


def plT(x: Ctx) -> Rep:
    return Rep(["Expense", ("Amount", True), "Income", ("Amount", True)], [], sides=final.trading(x.b, x.start, x.to, x.o.cc or None, x.o.basis == "Cash"))


def bsT(x: Ctx) -> Rep:
    return Rep(["Liabilities", ("Amount", True), "Assets", ("Amount", True)], [], sides=final.two_sided_sheet(x.b, x.to, x.o.cc or None))


def ratio(x: Ctx) -> Rep:
    """The ratios of Schedule III that the books can give, this period and the one before."""
    from ..periods import year_before

    def one(start, to):
        f = final.figures(x.b, to)
        p, v, days = final.results(x.b, start, to), lambda *k: f.total(*k), (to - start).days + 1
        current, short = v("ci", "stk", "tr", "cash", "stla", "oca"), v("stb", "tp", "ocl", "stp")
        sales, cost, buy = p.v.get("rev", ZERO), p.total("pur", "chg"), p.v.get("pur", ZERO)
        q = lambda a, z: str((a / z).quantize(D("0.01"))) if z else "-"  # noqa: E731
        pc = lambda a, z: f"{share(a, z)}%" if z else "-"  # noqa: E731
        whole = lambda a, z: str(int((a / z * days).quantize(D(1)))) if z else "-"  # noqa: E731
        return [q(current, short), q(current - v("stk"), short), q(v("ltb", "stb"), v("sc", "rs", "cur")), pc(sales - cost, sales), pc(p.net, sales), q(cost, v("stk")), whole(v("tr"), sales), whole(v("tp"), buy)]
    now = one(x.start, x.to)
    s, t = year_before(x.start), year_before(x.to)
    was = one(s, t) if x.b.book.start <= s else ["-"] * len(now)
    said = [("Current Ratio", "Current assets / current liabilities"), ("Quick Ratio", "(Current assets less stock) / current liabilities"), ("Debt to Equity", "(Long-term + short-term borrowings) / owners' funds"),
            ("Gross Profit Margin", "Gross profit / revenue"), ("Net Profit Margin", "Profit / revenue"), ("Inventory Turnover", "Cost of goods sold / closing stock"), ("Debtor Days", "Trade receivables / revenue x days"),
            ("Creditor Days", "Trade payables / purchases x days")]
    return Rep(["Ratio", "Formula", ("This period", True), ("Previous period", True)], [R([t, f, a, z]) for (t, f), a, z in zip(said, now, was)], note="The previous period is the same time of the year before. It stays empty when it was not in these books.")


def forecast(x: Ctx) -> Rep:
    """Eight weeks: open invoices and bills on their due day, and what comes again by itself."""
    b, t = x.b, x.b.today
    have = sum((v for k, v in ledger.balances(b, t).items() if b.accounts[k].type in ("Cash", "Bank")), ZERO)
    ar, ap = openitems.debts(b, "ar", t), openitems.debts(b, "ap", t)
    coming = recurring(b, t, t + dt.timedelta(56))
    rows = []
    for n in range(8):
        a, z = t + dt.timedelta(7 * n + 1), t + dt.timedelta(7 * n + 7)
        hit = lambda d: (d >= a or not n) and d <= z  # noqa: E731
        inn = sum((o.left for o in ar if hit(o.due)), ZERO) + sum((v for d, v in coming if v > 0 and hit(d)), ZERO)
        out = sum((o.left for o in ap if hit(o.due)), ZERO) - sum((v for d, v in coming if v < 0 and hit(d)), ZERO)
        rows.append(R([f"{date(a)} - {date(z)}", have, inn, out, have + inn - out]))
        have += inn - out
    return Rep(x_cols("forecast"), rows, note="From open invoices and bills by due date, overdue ones in the first week, and the recurring documents.")


STEP = {"Week": 7, "2 Weeks": 14, "Month": 1, "2 Months": 2, "3 Months": 3, "6 Months": 6, "Year": 12, "2 Years": 24, "3 Years": 36, "Monthly": 1, "Quarterly": 3, "Yearly": 12}


def after(d: dt.date, freq: str) -> dt.date | None:
    n = STEP.get(freq)
    if not n:
        return None
    return d + dt.timedelta(n) if "Week" in freq else add_months(d, n)


def recurring(b: Books, start: dt.date, to: dt.date) -> list[tuple[dt.date, object]]:
    """Money of the recurring documents in the time ahead; plus comes in."""
    out = []
    for d in Document.objects.filter(book=b.book, kind__in=("recinvoice", "recbill", "recexpense")).filter(status__in=("active", "Active")):
        on, end = day(d.data.get("nextd")), day(d.data.get("end") or d.data.get("exp"))
        while on and on <= to and (not end or on <= end):
            if on > start:
                out.append((on, (1 if d.kind == "recinvoice" else -1) * d.total * d.fx))
            on = after(on, d.data.get("freq") or "")
    return out


def equity(x: Ctx) -> Rep:
    rows, p = [], ledger.profit_and_loss(x.b, x.start, x.to)["net"]
    before = ledger.profit_and_loss(x.b, year_of(x.start), x.start - ONE)["net"] if x.start > year_of(x.start) else ZERO
    for r in ledger.trial(x.b, x.start, x.to):
        if r.account.type == "Equity":
            rows.append(R([r.account.name, -r.op, r.cr, r.dr, -r.cl], go=x.acctx(r.account.key)))
    rows.append(R(["Profit of the period", before, max(p, ZERO), max(-p, ZERO), before + p], go=f"reports/pl?from={x.start}&to={x.to}"))
    return Rep(x_cols("equity"), rows + [R(["Total", *(sum((r.v[n] for r in rows), ZERO) for n in range(1, 5))], "sum")])


def bva(x: Ctx) -> Rep:
    """A budget against the books. The budget of a month counts for each month of the period that has begun."""
    from ..periods import months
    all_ = list(Simple.objects.filter(book=x.b.book, page="budgets").order_by("-id"))
    pick = {"key": "item", "label": "Budget", "v": "", "items": [[s.key, s.name] for s in all_]}
    one = next((s for s in all_ if s.key == x.o.item), all_[0] if all_ else None)
    if one is None:
        return Rep(x_cols("bva"), [], note="No budget yet. Make one under Accountant, Budgets.")
    pick["v"] = one.key
    pick["v"] = one.key
    move, n = ledger.moved(x.b, x.start, x.to), len(months(x.start, x.to))
    size = {"Monthly": 1, "Quarterly": 3, "Half-yearly": 6, "Yearly": 12}.get(one.data.get("Budget Period") or "Monthly", 1)
    rows = []
    for l in one.data.get("lines") or []:
        key, a = l[0], x.b.accounts.get(l[0])
        if a is None:
            continue
        many = [D(v) for v in l[1:]]  # one amount for every month, or one for each part of the year
        first = (x.start.year * 12 + x.start.month - 4) % 12 // size
        want = many[0] * n if len(many) == 1 else sum((many[(first + k // size) % len(many)] / size for k in range(n)), ZERO)
        v = move.get(key, ZERO) * (-1 if a.type in ("Income", "Other Income") else 1)
        rows.append(R([a.name, r2(want), v, v - want, f"{(100 * v / want).quantize(D(1))}%" if want else "-"], go=x.acctx(key)))
    return Rep(x_cols("bva"), rows, pick=pick, note=f"Budget {one.name}: {n} {'month' if n == 1 else 'months'} of it.")


def x_cols(key: str) -> list:
    return list(next(r[1] for g in spec("reports") for r in g[1] if r[2] == key))


# ------------------------------------------------ Accountant

def tb(x: Ctx) -> Rep:
    from ..lists import group_of
    groups, t = {"Assets": [], "Liability": [], "Equity": [], "Income": [], "Expense": []}, [ZERO] * 6
    have = ledger.trial(x.b, x.start, x.to, x.o.cc or None)
    if x.o.show == "Accounts with transactions":
        have = [r for r in have if r.dr or r.cr]
    elif x.o.show == "All accounts":
        seen = {r.account.pk for r in have}
        have += [ledger.Row(a) for a in sorted(x.b.accounts.values(), key=lambda a: (a.position, a.pk)) if a.active and a.pk not in seen]
    for r in have:
        six = [max(r.op, ZERO), max(-r.op, ZERO), r.dr, r.cr, max(r.cl, ZERO), max(-r.cl, ZERO)]
        t = [a + z for a, z in zip(t, six)]
        k = group_of(r.account)
        groups["Assets" if k == "Asset" else k].append(R([r.account.name, r.account.code, *(v or None for v in six)], i=1, go=x.acctx(r.account.key)))
    rows = [r for k, g in groups.items() if g for r in (G(k), *g)]
    gap = t[4] - t[5]
    return Rep(x_cols("tb"), [*rows, R(["Total for Trial Balance", "", *t], "big")] if rows else [], note=BEHIND, red=f"Difference {fm(gap)}" if gap else "")


def gl(x: Ctx) -> Rep:
    have = ledger.trial(x.b, x.start, x.to, x.o.cc or None)
    if x.o.show == "All accounts":
        seen = {r.account.pk for r in have}
        have += [ledger.Row(a) for a in sorted(x.b.accounts.values(), key=lambda a: (a.position, a.pk)) if a.active and a.pk not in seen]
    have = [r for r in have if x.o.show != "Accounts with transactions" or r.dr or r.cr]
    return Rep(x_cols("gl"), [R([r.account.name, r.account.code, r.dr, r.cr, dc(r.cl)], go=x.acctx(r.account.key)) for r in have], note=BEHIND)


def dc(v) -> str:
    return f"{fm(abs(v))} {'Dr' if v >= 0 else 'Cr'}"


class Light:
    """A row of the database without its model: a journal of a year has fifty thousand lines."""
    def __init__(self, **x):
        self.__dict__ = x


OF_LINE = ("date", "entry_id", "account_id", "party_id", "debit", "credit", "note", "ref", "cost_centre")
OF_ENTRY = ("kind", "type", "voucher", "number", "ref", "text", "part", "document_id")


def entries(b: Books, start, to, cc="", **more) -> list:
    """Lines of live entries with what stands at their head, in the order of the days."""
    q = EntryLine.objects.filter(book=b.book, entry__live=True, date__gte=start, date__lte=to, **more)
    q = q.filter(cost_centre=cc) if cc else q
    heads = {e[0]: Light(pk=e[0], document=None, **dict(zip(OF_ENTRY, e[1:], strict=True))) for e in Entry.objects.filter(book=b.book, live=True, date__gte=start, date__lte=to).values_list("id", *OF_ENTRY)}
    docs = {d[0]: Light(pk=d[0], kind=d[1], key=d[2], party_id=d[3], data={}) for d in Document.objects.filter(book=b.book).values_list("id", "kind", "key", "party_id")}
    for pk, data in Document.objects.filter(book=b.book, kind__in=("apply", "refund", "transfer")).values_list("id", "data"):
        docs[pk].data = data
    for e in heads.values():
        e.document = docs.get(e.document_id)
    got = [Light(**dict(zip(OF_LINE, l, strict=True))) for l in q.order_by("date", "entry_id", "n").values_list(*OF_LINE)]
    for l in got:
        l.entry = heads[l.entry_id]
    return got


def _text(b: Books, l: EntryLine) -> str:
    who, e = party(b, l.party_id), l.entry
    return ", ".join(t for t in (who, l.note or (e.text if e.text != who else "")) if t) or e.type


def _accounts(x: Ctx, *types) -> dict:
    """The box to choose an account from those that have entries."""
    have = set(EntryLine.objects.filter(book=x.b.book, entry__live=True).values_list("account_id", flat=True).distinct())
    accs = sorted((a for a in x.b.accounts.values() if (a.pk in have or a.key == x.o.acc) and (not types or a.type in types)), key=lambda a: a.name.lower())
    now = x.o.acc if any(a.key == x.o.acc for a in accs) else next((a.key for a in sorted(accs, key=lambda a: (a.type != "Bank", a.position)) if a.type in ("Bank", "Cash")), accs[0].key if accs else "")
    return {"key": "acc", "label": "Account", "v": now, "items": [[a.key, a.name] for a in accs]}


def _before(b: Books, acc, start, cc="") -> object:
    """Balance on the evening before."""
    if ledger.is_pl(acc):
        y = year_of(start)
        return ledger.moved(b, y, start - ONE, cc or None).get(acc.key, ZERO) if start > y else ZERO
    return ledger.balances(b, start - ONE, cc or None).get(acc.key, ZERO)


def acctx(x: Ctx) -> Rep:
    b, pick = x.b, _accounts(x)
    if not pick["v"]:
        return Rep(x_cols("acctx"), [], pick=pick)
    a = b.accounts[pick["v"]]
    run = first = _before(b, a, x.start, x.o.cc)
    rows, t, year = [], [ZERO, ZERO], year_of(x.start)
    for l in entries(b, x.start, x.to, x.o.cc, account=a):
        if ledger.is_pl(a) and year_of(l.date) != year:  # a new year starts with zero (H5)
            run, year = ZERO, year_of(l.date)
        run += l.debit - l.credit
        t = [t[0] + l.debit, t[1] + l.credit]
        e = l.entry
        rows.append(R([l.date, a.name, _text(b, l), e.type, e.number, l.ref or e.ref, l.debit or None, l.credit or None, dc(run)], go=go_doc(b, e.document)))
    return Rep(x_cols("acctx"), rows, (6, 7), head=[R([f"As On {date(x.start)}", "Opening Balance", "", "", "", "", first if first > 0 else None, -first if first < 0 else None, ""], "grp")],
               foot=[R([f"As On {date(x.to)}", "Closing Balance", "", "", "", "", run if run > 0 else None, -run if run < 0 else None, ""], "big")], pick=pick)


def jr(x: Ctx) -> Rep:
    rows, now, t = [], None, [ZERO, ZERO]

    def close():
        if now is not None:
            rows.append(R(["", "", "", "", *t], "sum"))
    for l in entries(x.b, x.start, x.to, x.o.cc):
        e, new = l.entry, l.entry_id != now
        if new:
            close()
            now, t = l.entry_id, [ZERO, ZERO]
        t = [t[0] + l.debit, t[1] + l.credit]
        rows.append(R([l.date if new else "", C(f"{e.type} {e.number}".strip(), "b") if new else "", x.b.account_of[l.account_id].name, party(x.b, l.party_id), l.debit or None, l.credit or None], go=go_doc(x.b, e.document)))
    close()
    return Rep(x_cols("jr"), rows)


def day_book(x: Ctx) -> Rep:
    got: dict = {}
    for l in entries(x.b, x.start, x.to):
        got.setdefault(l.entry_id, []).append(l)
    rows, all_ = [], ZERO
    for ls in got.values():
        e = ls[0].entry
        if e.kind == "open":
            continue
        m, total = max(ls, key=lambda l: l.debit + l.credit), sum((l.debit for l in ls), ZERO)
        all_ += total
        rows.append(R([m.date, party(x.b, m.party_id) or e.text or x.b.account_of[m.account_id].name, e.voucher, e.number, total if m.debit else None, total if m.credit else None], go=go_doc(x.b, e.document)))
    return Rep(x_cols("day"), rows, (4, 5), count="{n} vouchers", note=f"Turnover of the vouchers: {fm(all_)}.")


def _money_book(x: Ctx, *types) -> Rep:
    bank, pick = "Bank" in types, _accounts(x, *types)
    cols = x_cols("bankbook" if bank else "cashbook")
    if not pick["v"]:
        return Rep(cols, [], pick=pick)
    b, a = x.b, x.b.accounts[pick["v"]]
    run = first = _before(b, a, x.start)
    ls = list(entries(b, x.start, x.to, account=a))
    other = {}
    for l in EntryLine.objects.filter(entry_id__in=[l.entry_id for l in ls]).exclude(account=a).order_by("entry_id", "n"):
        other.setdefault(l.entry_id, l)
    on = {(m.document_id, m.part): m.line for m in BankMatch.objects.filter(line__book=b.book, line__account=a).exclude(line__state="un").select_related("line")} if bank else {}
    rows = []
    for l in ls:
        e, o = l.entry, other.get(l.entry_id)
        run += l.debit - l.credit
        line = on.get((e.document_id, e.part))
        who = party(b, l.party_id) or party(b, o.party_id if o else None) or e.text or (b.account_of[o.account_id].name if o else e.type)
        cheque = ((e.document.data if e.document else {}).get("cheque") or {}).get("no") or (line.ref if line else "") or e.ref
        rows.append(R([l.date, who, e.number, *([cheque] if bank else []), l.debit or None, l.credit or None, run, *([line.date if line else ""] if bank else [])], go=go_doc(b, e.document)))
    n = 4 if bank else 3
    gap = [""] * bank
    return Rep(cols, rows, (n, n + 1), head=[R([x.start, "Opening Balance", "", *gap, None, None, first, *gap], "grp")], foot=[R([x.to, "Closing Balance", "", *gap, None, None, run, *gap], "big")], pick=pick)


def cashbook(x: Ctx) -> Rep:
    return _money_book(x, "Cash")


def bankbook(x: Ctx) -> Rep:
    return _money_book(x, "Bank", "Credit Card", "Payment Clearing")


def brs(x: Ctx) -> Rep:
    pick = _accounts(x, "Bank", "Credit Card")
    if not pick["v"]:
        return Rep(x_cols("brs"), [], pick=pick)
    a = x.b.accounts[pick["v"]]
    got = recon.brs(x.b, a, x.to)
    rows = [R(["Balance as per books", x.to, "", got["books"]], "big", go=x.acctx(a.key))]
    for title, k in (("Add: cheques issued but not presented", "given"), ("Less: cheques deposited but not cleared", "got"), ("Add: amounts credited by the bank, not in the books", "plus"),
                     ("Less: amounts debited by the bank, not in the books", "minus")):
        ls = got[k]
        rows += [G(title), *([R([l["text"], l["date"], l.get("no") or "", l["amt"]], i=1, go=l["go"]) for l in ls] or [R([C("None", "grey")], i=1)]), R(["", "", "", sum((l["amt"] for l in ls), ZERO)], "sum")]
    rows.append(R(["Balance as per bank statement", x.to, "", got["bank"]], "big"))
    gap, n = got["bank"] - got["stated"], got["maybe"]
    wait = f" {n} {'line has' if n == 1 else 'lines have'} a best match that is not confirmed. They are treated as matched here." if n else ""
    return Rep(x_cols("brs"), rows, pick=pick, note=("" if gap else f"Agrees with the closing balance of the bank statement, {fm(got['stated'])}.") + wait,
               red=f"The statement shows {fm(got['stated'])}. Difference {fm(gap)}." if gap else "")


def chq(x: Ctx) -> Rep:
    acc = x.b.accounts.get(x.o.acc)
    rows = [R([c["no"], c["date"], party(x.b, c["doc"].party_id), c["amt"], "In" if c["side"] == "Received" else "Out", C(c["state"], "s"), c["bounced"] or c["cleared"] or ""], go=c["go"])
            for c in reversed(recon.cheques(x.b, acc, x.start, x.to))]
    return Rep(x_cols("chq"), rows, note=f"Only {acc.name}." if acc else "")


ALL = {"pl": pl, "bs": bs, "cf": cf, "pl3": pl3, "bs3": bs3, "plT": plT, "bsT": bsT, "ratio": ratio, "forecast": forecast, "equity": equity, "bva": bva, "tb": tb, "gl": gl, "acctx": acctx, "jr": jr, "day": day_book,
       "cashbook": cashbook, "bankbook": bankbook, "brs": brs, "chq": chq}
