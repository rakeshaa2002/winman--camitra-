"""
The statements of a year in their four formats (brief, F10): Schedule III, ICAI format for non-corporate entities, ICAI format for
LLPs, and the T form with two sides. Reports and the page Final Accounts draw from here.

  figures(b, to)        amounts by statement line on a day, with the ledgers behind each: a Figures
  results(b, start, to) the same for the profit and loss
  statement(...)        the rows of one statement: kind, text, note, this year, last year
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import F, Sum

from . import ledger, openitems
from .books import Books, year_of
from .models import EntryLine
from .spec import options, spec
from .sums import D, ZERO, r2
from .text import date

COSTS = ("pur", "chg", "emp", "fin", "dep", "oth")
CASH = ("Cash", "Bank", "Payment Clearing")


@dataclass
class Figures:
    v: dict = field(default_factory=lambda: defaultdict(lambda: ZERO))
    of: dict = field(default_factory=lambda: defaultdict(list))  # line: [name, amount, ledger]

    def put(self, line: str, name: str, amount, acc: str | None = None):
        amount = r2(amount)
        if amount:
            self.v[line] += amount
            self.of[line].append([name, amount, acc])

    def total(self, *lines):
        return sum((self.v.get(k, ZERO) for k in lines), ZERO)


def s3() -> list[list[str]]:
    return spec("s3")


def results(b: Books, start: dt.date, to: dt.date, cc: str | None = None) -> Figures:
    f, m = Figures(), ledger.moved(b, start, to, cc)
    buy = EntryLine.objects.filter(book=b.book, entry__live=True, account__key="stock", entry__kind__in=("bill", "expense", "vendorcredit"), date__gte=start, date__lte=to)
    buy = (buy.filter(cost_centre=cc) if cc else buy).aggregate(v=Sum(F("debit") - F("credit")))["v"] or ZERO
    if "cogs" not in m and buy:
        m = {**m, "cogs": ZERO}
    for a in sorted(b.accounts.values(), key=lambda a: (a.position, a.pk)):
        if not ledger.is_pl(a) or a.key not in m:
            continue
        v = m[a.key]
        if a.key == "cogs":  # the stock ledger tells how much of it was bought and how much came out of the stock (F10)
            f.put("pur", "Purchases of stock items", buy, "stock")
            f.put("chg", "Opening stock less closing stock", v - buy, "stock")
        else:
            f.put(a.line or ("rev" if a.type == "Income" else "oi" if a.type == "Other Income" else "oth"), a.name, -v if a.type in ("Income", "Other Income") else v, a.key)
    f.inc = f.total("rev", "oi")
    f.exp = f.total(*COSTS)
    f.before = f.inc - f.exp  # before the partners' remuneration
    f.pbt = f.before - f.total("rem")
    f.net = f.pbt - f.total("tax")
    return f


def figures(b: Books, to: dt.date, cc: str | None = None) -> Figures:
    f, side = Figures(), {x[0]: x[1] for x in s3()}
    have = ledger.balances(b, to, cc)
    for a in sorted(b.accounts.values(), key=lambda a: (a.position, a.pk)):
        v = have.get(a.key, ZERO)
        if not v or ledger.is_pl(a):
            continue
        if a.key == "suspense" or not a.line:
            f.put("oca" if v > 0 else "ocl", a.name, abs(v), a.key)
        elif a.type == "Bank" and v < 0:
            f.put("stb", f"{a.name} (overdrawn)", -v, a.key)
        elif D(a.data.get("cm")) and v < 0:  # instalments of the next 12 months
            near = min(D(a.data["cm"]), -v)
            f.put("stb", f"{a.name}, due within 12 months", near, a.key)
            f.put("ltb", a.name, -v - near, a.key)
        else:
            f.put(a.line, a.name, v if side.get(a.line) == "A" else -v, a.key)
    f.result = results(b, year_of(to), to, cc)
    f.put("rs", "Profit of the year", f.result.net)
    f.liab = f.total(*(x[0] for x in s3() if x[1] == "L"))
    f.assets = f.total(*(x[0] for x in s3() if x[1] == "A"))
    return f


# ------------------------------------------------ formats

def formats() -> list[str]:
    return options("format")


def format_of(b: Books) -> str:
    """The one that fits the business type; another can be chosen and is kept."""
    have = b.setting("final_format")
    return have if have in formats() else plain_format(b)


def plain_format(b: Books) -> str:
    """The format of the business type: what the T form, which has no notes of its own, takes its notes from."""
    t, f = b.book.org.get("btype") or "", formats()
    return f[2] if t == "LLP" else f[0] if "Company" in t or t in ("OPC", "") else f[1]


def is_icai(fmt: str) -> bool:
    return "ICAI" in fmt


def is_t(fmt: str) -> bool:
    return fmt.startswith("T form")


@dataclass
class Row:
    kind: str  # head, sub, line, part (of a line), plain, total
    text: str
    note: str = ""
    now: Decimal | None = None
    was: Decimal | None = None


def last_year(b: Books, start: dt.date) -> dict:
    """Figures of the year before: out of the books when it was in them, else as they were typed (F10)."""
    if b.book.start < start:
        return dict(results(b, start.replace(year=start.year - 1), start - dt.timedelta(1)).v)
    return {k: D(v) for k, v in (b.setting("prev") or {}).items()}


def last_sheet(b: Books, start: dt.date) -> Figures:
    """The balance sheet of the day before: out of the books, else as it was typed for the first year."""
    if has_last(b, start):
        return figures(b, start - dt.timedelta(1))
    f = Figures()
    if b.book.start >= start:
        for k, v in (b.setting("prev") or {}).items():
            f.v[k] = D(v)
    f.liab, f.assets = (f.total(*(x[0] for x in s3() if x[1] == side)) for side in "LA")
    return f


def has_last(b: Books, start: dt.date) -> bool:
    return b.book.start <= start and bool(ledger.balances(b, start - dt.timedelta(1)))


def balance_rows(b: Books, to: dt.date, fmt: str, now: Figures | None = None) -> tuple[list[Row], Figures]:
    icai, now = is_icai(fmt), now or figures(b, to)
    before = year_of(to) - dt.timedelta(1)
    was = last_sheet(b, year_of(to))
    name = {x[0]: x[3 if icai else 2] or x[3] for x in s3()}
    rows: list[Row] = []
    lines = lambda *keys: [rows.append(Row("line", name[k], k, now.v.get(k, ZERO), was.v.get(k, ZERO))) for k in keys if now.v.get(k) or was.v.get(k)]  # noqa: E731
    head, sub = (lambda t: rows.append(Row("head", t))), (lambda t: rows.append(Row("sub", t)))  # noqa: E731
    head("I. Owners' funds and liabilities" if icai else "I. EQUITY AND LIABILITIES")
    sub("(1) Owners' Fund" if icai else "(1) Shareholders' funds")
    lines("sc", "cur", "rs")
    sub(("(2)" if icai else "(3)") + " Non-current liabilities")
    lines("ltb", "dtl", "oltl", "ltp")
    sub(("(3)" if icai else "(4)") + " Current liabilities")
    lines("stb")
    if now.v.get("tp") or was.v.get("tp"):
        small = [openitems.total([x for x in openitems.debts(b, "ap", on) if openitems.is_small(b, x.party)]) if f.v.get("tp") else ZERO for on, f in ((to, now), (before, was))]
        rows.append(Row("line", name["tp"], "tp"))
        rows.append(Row("part", "(A) total outstanding dues of micro enterprises and small enterprises", "", small[0], small[1]))
        rows.append(Row("part", "(B) total outstanding dues of creditors other than micro enterprises and small enterprises", "", now.v.get("tp", ZERO) - small[0], was.v.get("tp", ZERO) - small[1]))
    lines("ocl", "stp")
    rows.append(Row("total", "TOTAL", "", now.liab, was.liab))
    head("II. ASSETS")
    sub("(1) Non-current assets")
    sub("(a) Property, Plant and Equipment and Intangible assets")
    lines("ppe", "ita", "cwip")
    lines("nci", "dta", "ltla", "onca")
    sub("(2) Current assets")
    lines("ci", "stk", "tr", "cash", "stla", "oca")
    rows.append(Row("total", "TOTAL", "", now.assets, was.assets))
    rows = [a for n, a in enumerate(rows) if a.kind != "sub" or rows[n + 1].kind == "line" or a.text.startswith("(1) Non-c")]  # no heading without a line
    return rows, now


def result_rows(b: Books, start: dt.date, to: dt.date, fmt: str, now: Figures | None = None) -> tuple[list[Row], Figures]:
    icai, now, was = is_icai(fmt), now or results(b, start, to), last_year(b, year_of(start))
    w = lambda *k: sum((was.get(x, ZERO) for x in k), ZERO)  # noqa: E731
    rows: list[Row] = []
    line = lambda t, k, kind="line": rows.append(Row(kind, t, k, now.v.get(k, ZERO), w(k)))  # noqa: E731
    plain = lambda t, a, z: rows.append(Row("plain", t, "", a, z))  # noqa: E731
    total = lambda t, a, z: rows.append(Row("total", t, "", a, z))  # noqa: E731
    line("I. Revenue from operations", "rev")
    line("II. Other income", "oi")
    total("III. Total Income (I + II)", now.inc, w("rev", "oi"))
    rows.append(Row("head", "IV. Expenses"))
    if icai:
        rows.append(Row("line", "(a) Cost of goods sold", "pur", now.total("pur", "chg"), w("pur", "chg")))
        for t, k in (("(b) Employee benefits expense", "emp"), ("(c) Depreciation and amortisation expense", "dep"), ("(d) Finance cost", "fin"), ("(e) Other expenses", "oth")):
            line(t, k)
    else:
        for t, k in (("Purchases of Stock-in-Trade", "pur"), ("Changes in inventories of Stock-in-Trade", "chg"), ("Employee benefits expense", "emp"), ("Finance costs", "fin"),
                     ("Depreciation and amortisation expense", "dep"), ("Other expenses", "oth")):
            line(t, k)
    total("Total expenses", now.exp, w(*COSTS))
    rem = bool(icai and (now.v.get("rem") or was.get("rem")))
    before, w_rem = w("rev", "oi") - w(*COSTS), ", partners' remuneration" if rem else ""
    total(f"V. Profit before exceptional and extraordinary items{w_rem} and tax (III - IV)", now.before, before)
    plain("VI. Exceptional items", ZERO, ZERO)
    plain("VII. Profit before extraordinary items and tax (V - VI)", now.before, before)
    plain("VIII. Extraordinary items", ZERO, ZERO)
    if rem:
        line("Partners' remuneration", "rem")
    total("IX. Profit before tax", now.pbt, before - w("rem"))
    line("X. Tax expense: (1) Current tax", "tax")
    plain("(2) Deferred tax", ZERO, ZERO)
    was_net = before - w("rem", "tax")
    total("XV. Profit (Loss) for the period", now.net, was_net)
    if not icai:
        face = D(b.book.org.get("face") or spec("limits")["face_value"])
        shares = -ledger.balances(b, to).get("capital", ZERO) / face if face else ZERO
        if shares > 0:
            plain(f"XVI. Earnings per equity share, face value Rs {face.normalize():f}: Basic and Diluted", r2(now.net / shares), r2(was_net / shares))
    return rows, now


# ------------------------------------------------ the T form

@dataclass
class Side:
    head: str
    rows: list = field(default_factory=list)  # [text, amount, ledger, kind]
    total: Decimal = ZERO

    def add(self, text, amount=None, acc=None, kind=""):
        self.rows.append([text, amount, acc, kind])

    @property
    def sum(self):
        return sum((r[1] for r in self.rows if r[1] is not None and r[3] != "sub"), ZERO)


def _even(title: str, a: Side, z: Side) -> dict:
    while len(a.rows) < len(z.rows):
        a.add("")
    while len(z.rows) < len(a.rows):
        z.add("")
    a.total, z.total = a.sum, z.sum
    return {"title": title, "sides": [a, z]}


def trading(b: Books, start: dt.date, to: dt.date, cc: str | None = None, cash: bool = False) -> list[dict]:
    """Trading Account and Profit and Loss Account, Dr and Cr."""
    from .cashbasis import moved
    p = ledger.profit_and_loss(b, start, to, cc, moved(b, start, to) if cash else None)
    dr, cr = Side("Dr"), Side("Cr")
    if cash:
        for a, v in p["cogs"]:
            dr.add(f"To {a.name}", v, a.key)
    else:
        f = results(b, start, to, cc)
        opening, closing = (ledger.balances(b, d, cc).get("stock", ZERO) for d in (start - dt.timedelta(1), to))
        if opening:
            dr.add("To Opening Stock", opening, "stock")
        for name, v, acc in f.of["pur"]:
            if acc == "stock":
                dr.add("To Purchases, less returns", v, acc)
        for a, v in p["cogs"]:
            if a.key != "cogs":
                dr.add(f"To {a.name}", v, a.key)
        other = f.v.get("chg", ZERO) - (opening - closing)  # written off, or put right by hand
        lost = next((v for a, v in p["exp"] if a.key == "stockloss"), ZERO)
    for a, v in p["inc"]:
        cr.add(f"By {a.name}", v, a.key)
    if not cash:
        if closing:
            cr.add("By Closing Stock", closing, "stock")
        if lost:
            cr.add("By Stock Written Off, to profit and loss", lost, "stockloss")
        if other + lost:
            (dr if other + lost > 0 else cr).add(("To" if other + lost > 0 else "By") + " Stock put right", abs(other + lost), "stock")
    gross = cr.sum - dr.sum
    (dr if gross >= 0 else cr).add("To Gross Profit, carried down" if gross >= 0 else "By Gross Loss, carried down", abs(gross), None, "sum")
    one = _even("Trading Account", dr, cr)
    dr, cr = Side("Dr"), Side("Cr")
    (cr if gross >= 0 else dr).add("By Gross Profit, brought down" if gross >= 0 else "To Gross Loss, brought down", abs(gross), None, "sum")
    for a, v in p["exp"] + p["oe"]:
        dr.add(f"To {a.name}", v, a.key)
    for a, v in p["oi"]:
        cr.add(f"By {a.name}", v, a.key)
    net = cr.sum - dr.sum
    (dr if net >= 0 else cr).add("To Net Profit, to Capital" if net >= 0 else "By Net Loss, to Capital", abs(net), None, "sum")
    return [one, _even("Profit and Loss Account", dr, cr)]


def two_sided_sheet(b: Books, to: dt.date, cc: str | None = None) -> list[dict]:
    v, profit = ledger.sheet(b, to, cc)
    have = lambda *types: [(a, v[a.key]) for a in sorted(b.accounts.values(), key=lambda a: (a.position, a.pk)) if a.type in types and v.get(a.key)]  # noqa: E731
    left, right = Side("Liabilities"), Side("Assets")

    def part(side, title, rows):
        if rows:
            side.add(title, None, None, "head")
            for t, amount, acc in rows:
                side.add("  " + t, amount, acc)
    sign = lambda rows, s, name=None: [(name or a.name, s * x, a.key) for a, x in rows]  # noqa: E731
    shared = -v.get("re", ZERO) if f"{year_of(to):%Y}" in {k[:4] for k in b.setting("closed") or {}} else ZERO
    if shared and profit == -shared:  # the year is closed: its profit stands in the capital accounts already
        v, profit = {**v, "re": ZERO}, ZERO
    capital = sign(sorted(have("Equity"), key=lambda r: r[0].key == "drawings"), -1)
    if profit:
        capital.append(("Add: Net Profit" if profit >= 0 else "Less: Net Loss", profit, None))
    part(left, "Capital Account", capital)
    part(left, "Loans", sign(have("Long Term Liability", "Other Liability", "Deferred Tax Liability"), -1))
    part(left, "Current Liabilities", sign(have("Accounts Payable"), -1, "Sundry Creditors") + sign(have("Other Current Liability", "Credit Card"), -1))
    part(right, "Fixed Assets", sign(have("Fixed Asset"), 1))
    part(right, "Deposits and Investments", sign(have("Other Asset", "Deferred Tax Asset"), 1))
    part(right, "Current Assets", sign(have("Stock"), 1, "Closing Stock") + sign(have("Accounts Receivable"), 1, "Sundry Debtors") + sign(have(*CASH), 1) + sign(have("Other Current Asset"), 1))
    return [_even("", left, right)]


def title_days(kind: str, start: dt.date, to: dt.date) -> tuple[str, str]:
    """Headings of the two columns."""
    first = year_of(to if kind == "bs" else start)
    return (f"As at {date(to)}", f"As at {date(first - dt.timedelta(1))}") if kind == "bs" else (f"{date(start)} to {date(to)}", f"Year ended {date(first - dt.timedelta(1))}")
