"""
What a report is made of, and what every report can do (brief, G2 to G6): period, comparison, filters, groups, own columns. The
reports themselves are functions in the other files of this folder, one for each key of the spec; each gets a Ctx and gives a Rep.

A cell is a Decimal (an amount), a Qty, a whole number, a date, a text, or a C with a mark or a link of its own. Nothing is turned
into text before the end, so that a file gets real numbers and real dates.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any

from apps.core.exceptions import BusinessRuleError

from .. import periods
from ..access import Access
from ..books import Books, day
from ..models import Document
from ..posting import NAME
from ..spec import options, spec
from ..sums import D, ZERO
from ..text import date, fm, num


class Qty(Decimal):
    """A quantity: no more places than it has."""


@dataclass
class C:
    v: Any = ""
    k: str = ""  # s state · chip · bad · good · b bold
    go: str = ""
    tone: str = ""


@dataclass
class R:
    v: list
    c: str = ""  # grp heading · sum total · big
    i: int = 0
    go: str = ""


@dataclass
class Rep:
    cols: list  # name, or (name, stands at the right)
    rows: list[R]
    sums: tuple = ()  # columns that get a total
    head: list[R] = field(default_factory=list)  # before and after the rows, whatever is filtered
    foot: list[R] = field(default_factory=list)
    note: str = ""
    red: str = ""  # something that does not agree
    pick: dict | None = None  # an account or an item to choose
    sides: list | None = None  # the T form
    key: int = -1  # comparison: the column of the name ... and
    main: int = -1  # ... the column of the amount
    count: str = ""  # first cell of the total, {n} is the number of lines


RIGHT = re.compile(r"Amount|Total|Balance|Debit|Credit(?! Note#)|Taxable|Count|Quantity|Value|Days|Sales|CGST|SGST|IGST|Cess|Rate|Price|Tax$|ITC|Hours|Receipts|Payments$|Opening|Closing|Money|Budget|Actual|Difference|TDS$|^%$|Stock|year|months|Not due"
                   r"|period|Less$|Added|Share|In$|Out$|Current|Unused|Mileage|Reorder|entries|Documents|^Age$|Percentage|Used|Cancelled|Gain")
LEFT = re.compile(r"Date|No\.|Mode|Status|Missing|^Transaction|Particulars")

CASH_KEYS = ("pl", "plT")  # where Report Basis is possible
COMPARE = ("pl", "bs", "cf", "sbc", "sbi", "sbs", "pbv", "pbi", "expc", "expcu", "expp", "taxs")
ACCOUNTS = ("pl", "bs", "cf", "tb", "gl")  # where lines of zero are a question
STATEMENT = (*ACCOUNTS, "pl3", "bs3", "plT", "bsT", "ratio", "forecast", "equity", "brs", "g1", "g3b", "gstrec", "ar3", "ap3", "invsum", "gaps", "bva")  # nothing to filter or to group
AS_OF = ("bs", "bs3", "bsT", "brs", "aras", "arad", "ar3", "apas", "apad", "ap3", "cbal", "vbal", "invval", "fifo", "fxu", "forecast", "msme", "gaps")
TAGGED = ("pl", "plT", "bs", "bsT", "cf", "tb", "gl", "acctx", "jr", "sbc", "sbi", "sbs", "sreg", "preg", "pbv", "pbi", "expd", "expc", "aras", "arad", "apas", "apad")
PART = {"Business Overview": "Business overview and Dashboard", "Accountant": "Accountant and Tax", "Taxes": "Accountant and Tax", "Currency": "Accountant and Tax", "Budget": "Accountant and Tax", "Sales": "Sales", "Receivables": "Sales",
        "Payments Received": "Sales", "Recurring": "Sales", "Payables": "Purchase", "Purchases and Expenses": "Purchase", "Inventory": "Inventory", "Projects and Timesheet": "Timesheet", "Activity": "Activity Logs"}
COST = ("invval", "fifo", "stkled", "adjrep")  # only with the right to see cost prices
SHOW = ("Accounts without zero", "Accounts with transactions", "All accounts")


@dataclass
class Opt:
    per: str = "This Year"
    start: dt.date = None
    to: dt.date = None
    cmp: str = "None"
    n: int = 1
    diff: bool = False
    ytd: bool = False
    basis: str = "Accrual"
    cc: str = ""
    show: str = SHOW[0]
    group: str = ""
    cols: list = field(default_factory=list)  # names in their order; empty: all
    filters: list = field(default_factory=list)  # {f, c, v}
    join: str = "AND"
    acc: str = ""
    item: str = ""
    party: str = ""

    def as_dict(self) -> dict:
        return {"per": self.per, "from": str(self.start), "to": str(self.to), "cmp": self.cmp, "n": str(self.n), "diff": "1" if self.diff else "", "ytd": "1" if self.ytd else "", "basis": self.basis, "cc": self.cc, "show": self.show,
                "group": self.group, "cols": self.cols, "filters": self.filters, "join": self.join, "acc": self.acc, "item": self.item, "party": self.party}


@dataclass
class Ctx:
    b: Books
    a: Access
    o: Opt
    key: str

    @property
    def start(self):
        return self.o.start

    @property
    def to(self):
        return self.o.to

    def at(self, **x) -> "Ctx":
        """The same report with other days."""
        return replace(self, o=replace(self.o, **x))

    def acctx(self, acc: str, start=None, to=None, cc=None) -> str:
        cc = self.o.cc if cc is None else cc
        return f"reports/acctx?acc={acc}&from={start or self.start}&to={to or self.to}" + (f"&cc={cc}" if cc else "")


# ------------------------------------------------ which reports there are

def every() -> dict[str, dict]:
    return {r[2]: {"key": r[2], "name": r[0], "cols": r[1], "group": g[0]} for g in spec("reports") for r in g[1]}


def may(a: Access, r: dict) -> bool:
    line = a.rights.get(f"Reports/{PART[r['group']]}")
    return ("v" in line if line is not None else a.part("Reports")) and (r["key"] not in COST or a.may("See cost price and profit"))


def read(b: Books, key: str, q: dict) -> Opt:
    """The choices of a request. What is not possible falls back to the usual; a wrong value is refused."""
    def many(name):
        v = q.get(name)
        try:
            v = json.loads(v) if isinstance(v, str) and v else v
        except ValueError:
            v = None
        return v if isinstance(v, list) else []
    per, today = q.get("per") or ("Custom" if q.get("from") or q.get("to") else "This Year"), b.today
    try:
        start, to = periods.period(per if per in options("period") else "This Year", today, q.get("from"), q.get("to"))
        n = max(1, min(12, int(q.get("n") or 1)))
    except ValueError:
        raise BusinessRuleError("This period cannot be read.", code="bad_period") from None
    o = Opt(per if per in options("period") else "This Year", start, to, q.get("cmp") if q.get("cmp") in options("compare") and key in COMPARE else "None", n, bool(q.get("diff")), bool(q.get("ytd")),
            "Cash" if q.get("basis") == "Cash" and key in CASH_KEYS else "Accrual", str(q.get("cc") or "") if key in TAGGED else "", q.get("show") if q.get("show") in SHOW else SHOW[0], str(q.get("group") or ""),
            [str(c) for c in many("cols")], [f for f in many("filters") if isinstance(f, dict) and f.get("f")], "OR" if q.get("join") == "OR" else "AND", str(q.get("acc") or ""), str(q.get("item") or ""), str(q.get("party") or ""))
    if o.ytd:
        from ..books import year_of
        o.start = year_of(o.to)
    if key in AS_OF or key == "cf" or key in ("pl3", "plT", "ratio", "bva"):
        o.to = max(min(o.to, today), min(o.start, today))
        if key in AS_OF and o.start > o.to:
            o.start = o.to
    return o


# ------------------------------------------------ comparison

@dataclass
class Span:
    name: str
    start: dt.date
    to: dt.date
    cc: str | None = None


def spans(x: Ctx, as_of=False) -> list[Span]:
    """The columns of a comparison (G5). The first is the period itself."""
    o, kind = x.o, x.o.cmp
    one = Span("Total", o.start, o.to, o.cc or None)
    if kind == "Month by month":
        out = []
        for m in periods.months(o.start, min(o.to, x.b.today))[:12]:
            end = min(periods.month_end(m), o.to)
            out.append(Span(f"{m:%b}" if o.start.year == o.to.year or (o.to - o.start).days < 366 else f"{m:%b %y}", max(m, o.start), end, one.cc))
        return out if as_of else [*out, one]
    if kind == "Cost centre by cost centre":
        names = [str(c) for c in x.b.setting("cost_centres") or []]
        return [*(Span(c, o.start, o.to, c) for c in names), Span("All", o.start, o.to, None)]
    if kind.startswith("Previous"):
        out = [replace(one, name=date(o.to) if as_of else "This period")]
        for n in range(1, o.n + 1):
            if kind == "Previous Year(s)":
                s, t = periods.year_before(o.start, n), periods.year_before(o.to, n)
            else:
                s, t = periods.before(o.start, o.to, n)
            out.append(Span(date(t) if as_of else f"{date(s)} - {date(t)}", s, t, one.cc))
        return out
    return [one]


def pair(x: Ctx, heads: list[Span]) -> bool:
    """Difference and percent stand beside two columns."""
    return x.o.diff and len(heads) == 2 and x.o.cmp.startswith("Previous")


def more(vals: list) -> list:
    a, z = (v.v if isinstance(v, C) else v for v in vals)
    a, z = a or ZERO, z or ZERO
    return [a - z, f"{(100 * (a - z) / abs(z)).quantize(D('0.1'))}%" if z else ""]


def compared(x: Ctx, make) -> Rep:
    """A list by name in several columns: one run for each column, put side by side by the name."""
    first = make(x)
    if x.o.cmp == "None" or first.main < 0:
        return first
    heads, runs = spans(x), {}
    order: list = []
    links: dict = {}
    for n, s in enumerate(heads):
        for r in make(x.at(start=s.start, to=s.to, cc=s.cc or "")).rows:
            k = plain(r.v[first.key])
            if k not in runs:
                runs[k] = [ZERO] * len(heads)
                order.append(k)
                links[k] = r.go
            runs[k][n] += r.v[first.main] or ZERO
    side = pair(x, heads)
    rows = [R([k, *runs[k], *(more(runs[k]) if side else [])], go=links[k]) for k in order]
    return Rep([first.cols[first.key], *((s.name, True) for s in heads), *([("Difference", True), ("%", True)] if side else [])], rows, tuple(range(1, len(heads) + 1 + side)), note=first.note)


# ------------------------------------------------ cells

def plain(v) -> str:
    """A cell as the page shows it."""
    if isinstance(v, C):
        v = v.v
    if v is None or v == "":
        return ""
    if isinstance(v, Qty):
        return num(v)
    if isinstance(v, Decimal):
        return fm(v)
    return date(v) if isinstance(v, dt.date) else str(v)


def cell(v):
    if isinstance(v, C):
        out = {"t": plain(v)}
        if v.k:
            out["k"] = v.k
        if v.go:
            out["go"] = v.go
        if v.tone:
            out["tone"] = v.tone
        return out if len(out) > 1 else out["t"]
    return plain(v)


def raw(v):
    return v.v if isinstance(v, C) else v


def state_cell(text) -> C:
    return C(text, "s")


def sides_name(c, n: int = 0) -> tuple[str, bool]:
    return (c, bool(RIGHT.search(c)) and not LEFT.search(c)) if isinstance(c, str) else (c[0], bool(c[1]))


# ------------------------------------------------ links to what stands behind a line

PAGE = {"invoice": "invoices", "creditnote": "creditnotes", "receipt": "receipts", "bill": "bills", "payment": "payments", "vendorcredit": "vendorcredits", "expense": "expenses", "journal": "journals", "adjust": "adjust", "boe": "boe",
        "quote": "quotes", "salesorder": "salesorders", "challan": "challans", "retainer": "retainers", "purchaseorder": "purchaseorders", "recinvoice": "recinvoices"}


def go_doc(b: Books, d: Document | None) -> str:
    """The page where a document can be seen: an advance that was used or paid back on the page it came from, a transfer in its bank."""
    if d is None:
        return ""
    if d.kind in ("apply", "refund"):
        s = sources(b).get(str(d.data.get("from")))
        return f"{PAGE[s]}/{d.data['from']}" if s in PAGE else ""
    if d.kind == "transfer":
        return f"banking/{d.data.get('from')}"
    if d.kind == "open":
        return "settings/Opening Balances"
    if d.kind in ("opinv", "opbill"):
        p = b.party_of.get(d.party_id)
        return f"{'customers' if d.kind == 'opinv' else 'vendors'}/{p.key}" if p else ""
    return f"{PAGE[d.kind]}/{d.key}" if d.kind in PAGE else ""


def sources(b: Books) -> dict[str, str]:
    """Key to kind of everything that an advance or a credit can come from."""
    if not hasattr(b, "_sources"):
        b._sources = dict(Document.objects.filter(book=b.book, kind__in=("receipt", "payment", "creditnote", "vendorcredit")).values_list("key", "kind"))
    return b._sources


def go_party(b: Books, pk) -> str:
    p = b.party_of.get(pk)
    return f"{'customers' if p.kind == 'c' else 'vendors'}/{p.key}" if p else ""


def party(b: Books, pk) -> str:
    p = b.party_of.get(pk)
    return p.name if p else ""


def name_of(kind: str) -> str:
    return {"opinv": "Opening balance", "opbill": "Opening balance", "journal": "Journal"}.get(kind) or NAME.get(kind, kind.title())


def total_of(rows: list[R], sums: tuple, width: int, first: str = "Total", kind: str = "sum") -> R:
    v: list = [""] * width
    v[0] = first
    for n in sums:
        part = [raw(r.v[n]) for r in rows if raw(r.v[n]) not in (None, "")]
        whole = all(isinstance(x, int) for x in part)
        v[n] = sum(part, 0 if whole and part else ZERO)
        if part and any(isinstance(x, Qty) for x in part):
            v[n] = Qty(v[n])
    return R(v, kind)


# ------------------------------------------------ filters, groups, columns

def _holds(shown, c: dict) -> bool:
    how, want = str(c.get("c") or "is"), str(c.get("v") or "").strip()
    text = plain(shown).lower()
    if how == "is empty":
        return not text
    if how == "is not empty":
        return bool(text)
    v = raw(shown)
    if how in ("is more than", "is less than"):
        try:
            a, z = (v, day(want)) if isinstance(v, dt.date) else (D(re.sub(r"[^\d.\-]", "", plain(shown)) or 0), D(want or 0))
        except (ValueError, ArithmeticError):
            return False
        return a > z if how == "is more than" else a < z
    want = want.lower()
    if isinstance(v, Decimal) and how in ("is", "is not"):
        try:
            return (v == D(want or 0)) == (how == "is")
        except ArithmeticError:
            return how == "is not"
    return {"is": text == want, "is not": text != want, "contains": want in text, "does not contain": want not in text, "starts with": text.startswith(want)}.get(how, True)


def finish(key: str, o: Opt, rep: Rep) -> Rep:
    """Filters, groups, totals and own columns, the same for every list."""
    if rep.sides is not None:
        return rep
    names = [sides_name(c)[0] for c in rep.cols]
    width = len(names)
    for r in (*rep.head, *rep.rows, *rep.foot):
        r.v += [""] * (width - len(r.v))
    rows = rep.rows
    if key not in STATEMENT and rows:
        for f in o.filters:
            if f["f"] not in names:
                raise BusinessRuleError(f"The column {f['f']} is not in this report.", code="bad_filter")
        if o.filters:
            test = any if o.join == "OR" else all
            rows = [r for r in rows if test(_holds(r.v[names.index(f["f"])], f) for f in o.filters)]
        out = []
        if o.group in names:
            n, groups = names.index(o.group), defaultdict(list)
            for r in rows:
                groups[plain(r.v[n]) or "(empty)"].append(r)
            for g in sorted(groups):
                out.append(R([g] + [""] * (width - 1), "grp"))
                out += groups[g]
                if rep.sums:
                    out.append(total_of(groups[g], rep.sums, width, f"Total for {g}"))
        else:
            out = list(rows)
        foot = [total_of(rows, rep.sums, width, rep.count.format(n=len(rows)) if rep.count else "Total", "big" if o.group in names or rep.count else "sum")] if rep.sums and rows else []
        rows = rep.head + out + foot + rep.foot if out or rep.head or rep.foot else []
    else:
        rows = rep.head + rows + rep.foot
    if o.cols and rows:
        keep = [names.index(c) for c in o.cols if c in names]
        if keep and keep != list(range(width)):
            rep.cols = [rep.cols[n] for n in keep]
            rows = [replace(r, v=[r.v[n] for n in keep]) for r in rows]
            for r in rows:  # the word Total and a heading never get lost with their column
                if r.c and not plain(r.v[0]) and 0 not in keep:
                    r.v[0] = "Total" if r.c in ("sum", "big") else r.v[0]
    rep.rows = rows
    return rep
