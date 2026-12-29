"""
Returns and yearly figures on paper: to read, to print (the browser makes the PDF of it), as Excel and as Word.

  GSTR1, IFF, GSTR1A, GSTR3B, CMP08, GSTR4, GSTR9, GSTR9C   the return itself, table by table, as it stands here
  .._UNSENT   of GSTR-1, IFF or GSTR-1A only what the portal does not have yet
  .._SUMMARY  the same, a line for each table
  DATA        what GSTR-3B gets from GSTR-1 and GSTR-2B, before anything is typed over
  BREAKUP     the tax of a GSTR-3B by the month the sales belong to ("Tax Liability Breakup" of the portal)
  SUMMARY3B   the GSTR-3B of a year, a line for each period
  YEAR1       the GSTR-1 of a year, by period and by table
  YEAR2A, YEAR2B, TABLE8A   the purchases the suppliers declared, document by document

Nothing is worked out here that is not worked out for the screens: the same functions give the figures. A paper is a copy
for reading. It is not a file for the portal, and says so.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import annual_recon, annual_screen, compare, figures, forms, grid, reconcile, registrations, rules, sums, yearend
from .entries import tables_of
from .models import DELETING, FORM_NAMES, SENT, GstCustomer, GstInwardDocument, GstReturn, PeriodAmendment
from .periods import QUARTER, YEAR, Period
from .reading import reading
from .sums import HEADS, VALUES, ZERO

TEXT, AMOUNT, NUMBER, COUNT, DATE = "text", "amount", "number", "count", "date"  # number: a rate or a quantity, as it is
AMOUNTS = [(figures.NAMES[v], AMOUNT) for v in VALUES]
OF_HEADS = [(figures.NAMES[h], AMOUNT) for h in HEADS]
NUMBERS = ("number", "quantity", "rate")
ON_SCREEN = 400  # lines of one table; Excel and Word have all of them
NOT_A_FILE = "A copy for reading and signing. It is not a file for the portal."
CA = "CA to confirm"
RETURNS = ("GSTR1", "IFF", "GSTR1A", "GSTR3B", "CMP08", "GSTR4", "GSTR9", "GSTR9C")


@dataclass
class Table:
    title: str
    columns: list[tuple[str, str]]  # (heading, kind)
    rows: list[list] = field(default_factory=list)
    strong: set[int] = field(default_factory=set)  # rows that are totals
    heads: set[int] = field(default_factory=set)  # rows that are headings
    note: str = ""

    def add(self, *cells, strong=False, head=False):
        if strong:
            self.strong.add(len(self.rows))
        if head:
            self.heads.add(len(self.rows))
        self.rows.append([*cells, *[""] * (len(self.columns) - len(cells))])

    def total(self, said="Total"):
        """Of the amounts and counts of every line that is not one itself."""
        lines = [r for i, r in enumerate(self.rows) if i not in self.strong and i not in self.heads]
        if len(lines) > 1:
            self.add(said, *(sum((r[i] or 0 for r in lines), 0 if kind == COUNT else ZERO) if kind in (AMOUNT, COUNT) else "" for i, (_, kind) in enumerate(self.columns) if i), strong=True)
        return self


@dataclass
class Paper:
    title: str
    sub: list[str]
    tables: list[Table]
    notes: list[str] = field(default_factory=list)
    flag: str = ""
    apart: bool = False  # in Excel each table on a sheet of its own
    mark: str = ""       # one word that stands on every page: DRAFT


# ---------------------------------------------------------------- a return, table by table

def _find(reg, form: str, period: Period) -> GstReturn:
    ret = GstReturn.objects.select_related("registration__client").filter(registration=reg, form=form, period_start=period.start, period_end=period.end).first()
    if ret is None:
        raise BusinessRuleError(f"{FORM_NAMES[form]} of {period.label} is not started here, so there is nothing to print.", code="not_started", status_code=404)
    return ret


def _summary(reg, period: Period) -> GstReturn:
    """The GSTR-3B of a period, or what it would be if nobody has opened it yet."""
    found = GstReturn.objects.select_related("registration").filter(registration=reg, form="GSTR3B", period_start=period.start, period_end=period.end).first()
    if found is None and not any(d.form == "GSTR3B" and d.period == period for d in registrations.dues(reg, period.start, period.end)):
        raise BusinessRuleError(f"There is no GSTR-3B of {reg.gstin} for {period.label}.", code="no_such_form", status_code=404)
    return found or GstReturn(registration=reg, firm=reg.firm, form="GSTR3B", period_type=period.type, period_start=period.start, period_end=period.end, autofill=True)


def _state_of(ret: GstReturn) -> str:
    return f"Filed on {ret.filed_on:%d-%m-%Y}, ARN {ret.arn}" if ret.filed_on else "Not filed yet: a draft"


def one_return(reg, period: Period, form: str) -> Paper:
    ret = _find(reg, form, period)
    if form in ("GSTR9", "GSTR9C"):
        return _annual(ret)
    tables, left_out = [], 0
    fixed = {k for k, _, _ in forms.fixed_of(form, period)}
    for key in dict.fromkeys([*(k for k, _, _ in forms.fixed_of(form, period)), *(s.key for s in forms.of_period(form, period) if s.key not in forms.AMEND_TICKS)]):
        if key in fixed and key != "IST":
            tables += _of_form(ret, key)
        else:
            made, gone = _of_grid(ret, key)
            tables, left_out = tables + made, left_out + gone
    notes = [NOT_A_FILE]
    if left_out:
        notes.append(f"{left_out} row{'s are' if left_out != 1 else ' is'} marked to be deleted on the portal and left out here.")
    if not tables:
        notes.append("Nothing is entered in this return: a nil return.")
    return Paper(f"{FORM_NAMES[form]} for {ret.period.label}", [_state_of(ret)], tables, notes, apart=form != "GSTR3B")


def to_be_sent(reg, period: Period, form: str) -> Paper:
    """Only the rows the portal does not have as they are here: new ones, changed ones, and those that are to be deleted there."""
    ret, tables, gone = _find(reg, form, period), [], 0
    for s in forms.of_period(form, period):
        if s.key not in forms.AMEND_TICKS:
            tables += _of_grid(ret, s.key, unsent=True)[0]
            gone += sum(len({r["row_id"] for r in b["rows"] if r["state"] == DELETING}) for b in grid.payload(ret, s.key)["blocks"])
    notes = [NOT_A_FILE] + ([f"{gone} row{'s are' if gone != 1 else ' is'} marked to be deleted on the portal with the next upload."] if gone else [])
    if not tables:
        notes.append("Everything in this return is on the portal already, or nothing is entered." if not gone else "No other row is new or changed.")
    return Paper(f"{FORM_NAMES[form]} for {ret.period.label}: data to be uploaded", [_state_of(ret)], tables, notes, apart=True)


def of_software(reg, period: Period, form: str) -> Paper:
    """A line for each table, as the portal shows it after 'Generate summary': to lay the two side by side."""
    ret = _find(reg, form, period)
    held, columns = sums.by_schedule(ret), [("Table", TEXT), ("Rows", COUNT), *AMOUNTS]
    added, again = Table("By table", columns), Table("Said again in another way: not added", columns)
    for s in forms.of_period(form, period):
        of = held.get(s.key)
        if of and s.key not in forms.AMEND_TICKS:
            (again if s.key in sums.NOT_IN_TOTAL else added).add(f"{s.ref} {forms.label(form, s.key, period)}".strip(), of["count"], *(of[v] or ZERO for v in VALUES))
    notes = ["An amendment counts with the difference to what was filed. Credit notes are taken off.", NOT_A_FILE]
    return Paper(f"{FORM_NAMES[form]} for {ret.period.label}: summary as per software", [_state_of(ret)], [t for t in (added.total(), again) if t.rows], notes if held else [*notes, "Nothing is entered in this return."])


def _of_form(ret, key: str) -> list[Table]:
    """Fixed rows, as on the screen: blocks with rows, and in the cells what is there or was worked out."""
    out = []
    for b in figures.form(ret, key)[1]:
        rate = b.get("rate_label")
        t = Table(f"{b['title'] or forms.label(ret.form, key, ret.period)}{_ref(b.get('ref'))}", [(b.get("first") or "Particulars", TEXT), *([(rate, TEXT)] if rate else []), *((c["label"], AMOUNT) for c in b["columns"])])
        for r in b["rows"]:
            cells = [_number(r["cells"].get(c["name"], {}).get("value")) for c in b["columns"]]
            t.add(f"{r['key']} {r['label']}" if r["key"][:1].isdigit() and not r["key"].startswith("6.") else r["label"], *([r.get("rate") or ""] if rate else []), *cells, strong=r.get("kind") == "total", head=r.get("kind") == "heading")
        if t.rows:
            out.append(t)
    return out


def _number(value):
    try:
        return "" if value in (None, "") else Decimal(value)
    except ArithmeticError:
        return str(value)


def _ref(ref) -> str:
    return f" (table {ref})" if ref else ""


def _of_grid(ret, key: str, unsent=False) -> tuple[list[Table], int]:
    """Rows, with everything that is a code on the screen written out. (tables, rows left out)"""
    from .intake.workbook import _Lists  # late: the workbook is made with this package
    shown, out, gone = grid.payload(ret, key), [], 0
    said = _Lists(ret)
    sched = grid.find(ret, key)
    grids = {g.key: g for g in grid.blocks_of(sched, ret)}
    for b in shown["blocks"]:
        rows = [r for r in b["rows"] if r["state"] != DELETING and not (unsent and r["state"] == SENT)]
        gone += len({r["row_id"] for r in b["rows"]} - {r["row_id"] for r in rows})
        g = grids[b["key"]]
        if g.table == "NIL":  # its four rows are always there
            rows = [r for r in rows if any(_filled(v) for n, v in r["values"].items() if n != "supply_kind" and v not in (None, ""))]
        columns = [c for c in g.columns if c.kind != "status"]
        columns = [c for c in columns if any(r["values"].get(c.name) not in (None, "", False, 0) and _filled(r["values"][c.name]) for r in rows)]
        if not rows or not columns:
            continue
        t = Table(f"{shown['label']}{': ' + b['title'] if b['title'] else ''}{_ref(b['ref'])}", [(c.label, AMOUNT if c.kind == "amount" else NUMBER if c.kind in NUMBERS else DATE if c.kind == "date" else TEXT) for c in columns])
        for r in rows:
            t.add(*(_number(r["values"].get(c.name)) if c.kind == "amount" or c.kind in NUMBERS else said.said(g, c, r["values"].get(c.name)) or "" for c in columns))
        summed = [i for i, c in enumerate(columns) if c.kind == "amount"]
        if len(rows) > 1 and summed:
            total = [""] * len(columns)
            for i in summed:
                total[i] = sum(((-1 if r["minus"] else 1) * Decimal(r["values"].get(columns[i].name) or 0) for r in rows if columns[i].of_line or r["line_no"] < 2), ZERO)
            total[0] = "Total" if 0 not in summed else total[0]
            t.add(*total, strong=True)
            if any(r["minus"] for r in rows):
                t.note = "Credit notes and advances adjusted are taken off in the total."
        out.append(t)
    return out, gone


def _filled(value) -> bool:
    """A column of zeros is not printed."""
    try:
        return Decimal(value) != 0
    except (ArithmeticError, TypeError, ValueError):
        return True


def _annual(ret) -> Paper:
    held, tables = annual_screen.whole(ret), []
    for t in held["tables"]:
        table = Table(t["title"], [("Table", TEXT), ("Particulars", TEXT), *((c["label"], NUMBER if c["name"] in NUMBERS else AMOUNT) for c in t["columns"])])
        for r in t["rows"]:
            table.add(r["ref"], r["label"], *(_number(r["cells"].get(c["name"])) for c in t["columns"]))
        tables.append(table)
    if held["reasons"]:
        why = Table("Reasons", [("Table", TEXT), ("Particulars", TEXT), ("Reason", TEXT)])
        for r in held["reasons"]:
            why.add(r["ref"], r["label"], r["text"])
        tables.append(why)
    return Paper(f"{FORM_NAMES[ret.form]} for {ret.period.label}", [_state_of(ret)], tables, [NOT_A_FILE])


# ---------------------------------------------------------------- GSTR-3B: what goes into it

def _place(key: str, day) -> tuple[str, str]:
    """A key of table 3.2 -> (who, which state)"""
    kind, _, code = key.rpartition("|")
    name = next((s.name for s in rules.states(day) if s.code == code), "")
    return {GstCustomer.COMPOSITION: "Composition taxpayers", GstCustomer.UIN: "UIN holders"}.get(kind, "Unregistered persons"), f"{code} {name}".strip()


def data(reg, period: Period) -> Paper:
    """1. Data as per GSTR-1 and GSTR-2B."""
    ret = _summary(reg, period)
    sources = figures.sales_sources(ret, True)
    held = sums.outward(sources) if sources else {"states": {}}
    out = Table("3.1 Outward supplies, as per GSTR-1", [("Particulars", TEXT), *AMOUNTS])
    for key, said, _ in figures.rows_of(figures.OUT_ROWS, ret):
        of = held.get(key, {})
        out.add(f"{key} {said}", *(of.get(v, "") for v in VALUES))
    D = GstInwardDocument
    statement = reconcile.fetched(reg, period)
    docs = list(D.objects.filter(registration=reg, source=D.S2B, period_start=period.start, period_end=period.end).exclude(doc_kind="TDS").prefetch_related("lines"))
    reverse = _add_up(d for d in docs if d.reverse_charge)
    out.add(f"{figures.INWARD_RC} Inward supplies with reverse charge, as per GSTR-2B", *(reverse[v] for v in VALUES))
    out.note = "Purchases with reverse charge from suppliers who are not registered are in no GSTR-2B: add them in GSTR-3B."
    states = Table("3.2 Inter-State supplies in it", [("To", TEXT), ("State of supply", TEXT), ("Taxable value", AMOUNT), ("IGST", AMOUNT)])
    for key in sorted(held["states"], key=lambda k: k.rpartition("|")[::2]):
        states.add(*_place(key, period.end), held["states"][key]["value"], held["states"][key]["igst"])
    itc = Table("4 Eligible ITC, as per GSTR-2B", [("Particulars", TEXT), *OF_HEADS])
    of_lines = compare.available(reg, period)
    for key, said, *_ in figures.rows_of(figures.ITC_AVAILABLE, ret):
        itc.add(f"{key} {said}", *(of_lines.get(key, {}).get(h, ZERO) for h in HEADS))
    itc.total("Total available")
    barred = _add_up(d for d in docs if d.itc_available == "N")
    itc.add("Not available, as GSTR-2B says (not in the lines above)", *(barred[h] for h in HEADS))
    itc.note = "Credit notes are taken off. The credit that is claimed comes from the reconciliation with the books, not from here."
    open_ = [str(r) for r in sources if r.filed_on is None]
    notes = [f"Sales from: {', '.join(str(r) for r in sources) or 'no return, nothing is entered yet'}." + (f" Not filed yet: {', '.join(open_)}." if open_ else ""),
             f"GSTR-2B fetched on {timezone.localtime(statement['at']):%d-%m-%Y}." if statement else f"GSTR-2B of {period.label} is not fetched: the credit is not here yet.", NOT_A_FILE]
    return Paper(f"GSTR-3B for {period.label}: data as per GSTR-1 and GSTR-2B", [], [t for t in (out, states, itc) if t.rows], notes)


def _add_up(documents) -> dict:
    out = dict.fromkeys(VALUES, ZERO)
    for d in documents:
        for x in d.lines.all():
            for v, name in zip(VALUES, ("taxable_value", *HEADS), strict=True):
                out[v] += reconcile.sign(d) * getattr(x, name)
    return out


def by_month(ret: GstReturn) -> dict[Period, dict]:
    """The tax on the sales of a GSTR-3B by the month they belong to: the date of the document, for an amendment that of what
    it amends. What is dated after the period, or has no date, is of the last month. Where the customer pays the tax there is
    none to split."""
    last = [*Period.each("MONTH", ret.period_start, ret.period_end)][-1]
    out = defaultdict(lambda: dict.fromkeys(HEADS, ZERO))
    for source in figures.sales_sources(ret, True):
        for model in tables_of(source):
            if model not in yearend.DOCUMENTS and not issubclass(model, PeriodAmendment) or not model.HAS_LINES:
                continue
            for row in model.objects.filter(ret=source).prefetch_related("lines"):
                changed = getattr(row, "is_amendment", False) or getattr(row, "original_from", None)
                held = yearend._difference(row)[0] if changed else yearend._signed(row)
                day = min(yearend._about(row), last.end)
                month = Period.containing("MONTH", day)
                for (base, _), of in held.items():
                    if base != "5C":  # reverse charge: the customer pays
                        for h in HEADS:
                            out[month][h] += of[h]
    return dict(out)


def breakup(reg, period: Period) -> Paper:
    """4. Tax liability breakup."""
    if period.type == YEAR:
        raise BusinessRuleError("Choose a month or a quarter: the breakup belongs to a GSTR-3B.")
    ret = _summary(reg, period)
    months = by_month(ret)
    tax = figures.gross_tax(figures.Sheet(ret)) if ret.pk else None  # not opened yet: nothing can be typed over in it
    t = Table("Tax on outward supplies, by the month they belong to", [("Month", TEXT), *OF_HEADS])
    mine = [*Period.each("MONTH", period.start, period.end)]
    for month in sorted({*months, *mine}, key=lambda p: p.start):
        t.add(f"{month.label}{' (this return)' if month in mine else ''}", *(months.get(month, {}).get(h, ZERO) for h in HEADS))
    found = {h: sum((of[h] for of in months.values()), ZERO) for h in HEADS}
    rest = {h: tax["out"][h] - found[h] if tax else ZERO for h in HEADS}
    differs = any(abs(v) >= 1 for v in rest.values())  # GSTR-3B has whole rupees
    if differs:
        t.add("In GSTR-3B, but in none of these sales", *(rest[h] for h in HEADS))
    t.add("Tax on outward supplies in GSTR-3B" if tax else "Total", *(tax["out"][h] if differs else found[h] for h in HEADS), strong=True)
    t.note = "By the date of the invoice or note. An amendment counts with its difference, in the month of what it amends. Table 14 and sales without tax are not in it."
    notes = ["Interest on the tax of an earlier month runs from the due date of that month. Enter it in the set-off of GSTR-3B: it is not worked out here."] if any(m not in mine for m in months) else ["Every sale belongs to the period of this return."]
    if tax and any(tax["reverse"].values()):
        notes.append("Tax on purchases with reverse charge is not split: Rs " + rules.rupees(sum(tax["reverse"].values())) + ". If a part of it is of an earlier month, say so on the portal.")
    if rules.applies("liability_breakup", period.end):
        notes.append("The portal asks for this before GSTR-3B can be filed: tab 'Tax Liability Breakup, As Applicable' on the payment page. Compare, change what is wrong there, and click SAVE.")
    return Paper(f"GSTR-3B for {period.label}: tax liability breakup", [], [t], [*notes, NOT_A_FILE], flag=CA)


# ---------------------------------------------------------------- a year

def _year(period: Period) -> Period:
    return period if period.type == YEAR else Period.containing(YEAR, period.start)


def _of_year(reg, year: Period, *of_forms) -> list[tuple[Period, str, GstReturn | None]]:
    """Every period that has one of these forms, and the return, if it is here."""
    there = {(r.form, r.period_start, r.period_end): r for r in yearend._in(reg, year.start, year.end, *of_forms)}
    due = {(d.form, d.period.start, d.period.end): d.period for d in registrations.dues(reg, year.start, year.end) if d.form in of_forms}
    periods = {**due, **{k: r.period for k, r in there.items()}}
    return [(periods[k], k[0], there.get(k)) for k in sorted(periods, key=lambda k: (k[2], k[1], of_forms.index(k[0]))) if k in there or periods[k].start <= timezone.localdate() and k[0] != "GSTR1A"]


def _stands(ret: GstReturn | None) -> str:
    return "Not started" if ret is None else f"Filed {ret.filed_on:%d-%m-%Y}" if ret.filed_on else "Not filed"


def summary_3b(reg, period: Period) -> Paper:
    """Annual summary: every GSTR-3B of the year, a line for each."""
    year = _year(period)
    held = []
    for p, _, ret in _of_year(reg, year, "GSTR3B"):
        if ret is None:
            held.append((p, None, None, None))
            continue
        sheet = figures.Sheet(ret)
        available, reversed_ = figures.itc_values(sheet)
        held.append((p, ret, figures.outward_values(sheet, figures._from_sales(ret)), {**figures.set_off(sheet), "available": available, "reversed": reversed_, "net": figures.itc_net(sheet)}))
    tables = []

    def table(title: str, columns, of: Callable, always=False):
        t = Table(title, [("Period", TEXT), ("Status", TEXT), *((figures.NAMES[c], AMOUNT) for c in columns)])
        for p, ret, *figs in held:
            got = of(*figs) if ret else {}
            t.add(p.label, _stands(ret), *(got.get(c, ZERO) if ret else "" for c in columns))
        if always or any(any(r[2:]) for r in t.rows):
            tables.append(t.total())
    last = GstReturn(registration=reg, form="GSTR3B", period_type=YEAR, period_start=year.start, period_end=year.end)
    for key, said, columns in figures.rows_of(figures.OUT_ROWS, last):
        table(f"{key} {said}", columns, lambda out, n, key=key: out.get(key, {}), always=key == "3.1(a)")
    table(f"{figures.INWARD_RC} Inward supplies with reverse charge", VALUES, lambda out, n: out[figures.INWARD_RC])
    table("4(A) ITC available", HEADS, lambda out, n: n["available"])
    table("4(B) ITC reversed", HEADS, lambda out, n: n["reversed"])
    table("4(C) Net ITC available", HEADS, lambda out, n: n["net"], always=True)
    table("6.1 Tax paid by credit", HEADS, lambda out, n: {h: n["tax"][h] - n["after"][h] for h in HEADS})
    table("6.1 Tax paid in cash, with reverse charge", HEADS, lambda out, n: n["cash_tax"], always=True)
    table("5.1 Interest", HEADS, lambda out, n: n["interest"])
    table("5.1 Late fee", HEADS, lambda out, n: n["fee"])
    open_ = [p.label for p, ret, *_ in held if ret is None or ret.filed_on is None]
    notes = ["Each line is that GSTR-3B as it stands here." + (f" Not filed, or not kept here: {', '.join(open_)}." if open_ else " All of them are filed."), NOT_A_FILE]
    return Paper(f"GSTR-3B: annual summary for FY {year.financial_year}", [], tables, notes)


def year_1(reg, period: Period) -> Paper:
    """The GSTR-1 of a year (with IFF and GSTR-1A), by period and by table."""
    year = _year(period)
    by_period = Table("By period", [("Return", TEXT), ("Status", TEXT), ("Rows", COUNT), *AMOUNTS])
    by_table: dict[str, list] = {}
    for p, form, ret in _of_year(reg, year, *sums.FORM_OF_SALES):
        held = sums.by_schedule(ret) if ret else {}
        sold = [of for k, of in held.items() if k not in sums.NOT_IN_TOTAL]
        by_period.add(f"{FORM_NAMES[form]} {p.label}", _stands(ret), *((sum(of["count"] for of in sold), *(sum((of[v] or ZERO for of in sold), ZERO) for v in VALUES)) if ret else ()))
        for k, of in held.items():
            line = by_table.setdefault(k, [0, *(ZERO for _ in VALUES)])
            line[0] += of["count"]
            for i, v in enumerate(VALUES, 1):
                line[i] += of[v] or ZERO
    tables = Table("By table", [("Table", TEXT), ("Rows", COUNT), *AMOUNTS])
    again = Table("Said again in another way: not added", [("Table", TEXT), ("Rows", COUNT), *AMOUNTS])
    for s in forms.OF_FORM["GSTR1"]:
        if s.key in by_table:
            (again if s.key in sums.NOT_IN_TOTAL else tables).add(f"{s.ref} {forms.label('GSTR1', s.key, year)}".strip(), *by_table[s.key])
    notes = ["An amendment counts with the difference to what was filed. Credit notes are taken off.", NOT_A_FILE]
    return Paper(f"GSTR-1 of FY {year.financial_year}", [], [t for t in (by_period.total(), tables.total(), again) if t.rows], notes)


def _documents(title: str, documents: list, rate: bool) -> list[Table]:
    out = []
    for part, said in annual_recon.PARTS.items():
        mine = [d for d in documents if annual_recon.part_of(d) == part]
        if not mine:
            continue
        t = Table(f"{title}: {said}", [("GSTIN of supplier", TEXT), ("Supplier", TEXT), ("Kind", TEXT), ("No.", TEXT), ("Date", DATE), *([("Tax Rate(%)", TEXT)] if rate else []), *AMOUNTS, ("Credit", TEXT), ("In the statement of", TEXT)])
        for d in sorted(mine, key=lambda d: (d.supplier_name.lower(), d.supplier_gstin, d.doc_date, d.doc_no)):
            held = _add_up([d])
            rates = [", ".join(f"{r.normalize():f}" for r in sorted({x.gst_rate for x in d.lines.all() if x.gst_rate is not None}))] if rate else []
            t.add(d.supplier_gstin, d.supplier_name, d.get_doc_kind_display(), d.doc_no, d.doc_date, *rates, *(held[v] for v in VALUES), {"N": "Not available", "Y": "Available"}.get(d.itc_available, ""), d.period.label)
        out.append(t.total())
    return out


def year_statement(reg, period: Period, source: str) -> Paper:
    year, name = _year(period), annual_recon.SAID[source]
    found = yearend.statement_documents(reg, year, source)
    missing = annual_recon._missing(reg, year, source)
    return Paper(f"{name} of FY {year.financial_year}", ["Documents dated in the year. One that was corrected later is there once, as corrected."], _documents(name, found, source == GstInwardDocument.S2A),
                 [*missing, *([] if found else [f"No document of {name} is here for this year."]), NOT_A_FILE], apart=True)


def table_8a(reg, period: Period) -> Paper:
    """The documents behind table 8A of GSTR-9."""
    from . import annual
    year = _year(period)
    source = annual.source_of_8a(year.start)
    found = [d for d in yearend.statement_documents(reg, year, source) if yearend.in_8a(d)]
    name = annual_recon.SAID[source]
    t = _documents("Table 8A", found, False)
    return Paper(f"Table 8A of GSTR-9 for FY {year.financial_year}", [f"From {name}: the credit suppliers reported for documents of the year. Without reverse charge, imports and what is not available."], t,
                 [*annual_recon._missing(reg, year, source), *([] if found else ["No such document is here."]), "Compare it with the Table 8A document details the portal gives (Services > Returns > Annual Return > GSTR-9).", NOT_A_FILE], apart=True)


# ---------------------------------------------------------------- which there are

@dataclass(frozen=True)
class Kind:
    name: str
    make: Callable
    yearly: bool = False


KINDS = {
    **{f: Kind(f"{FORM_NAMES[f]}: paper return", lambda reg, p, f=f: one_return(reg, p, f), f in ("GSTR9", "GSTR9C", "GSTR4")) for f in RETURNS},
    **{f"{f}_UNSENT": Kind(f"{FORM_NAMES[f]}: data to be uploaded", lambda reg, p, f=f: to_be_sent(reg, p, f)) for f in RETURNS[:3]}, **{f"{f}_SUMMARY": Kind(f"{FORM_NAMES[f]}: summary as per software", lambda reg, p, f=f: of_software(reg, p, f)) for f in RETURNS[:3]},
    "DATA": Kind("GSTR-3B: data as per GSTR-1, 2B", data), "BREAKUP": Kind("GSTR-3B: tax liability breakup", breakup), "SUMMARY3B": Kind("GSTR-3B: annual summary", summary_3b, True), "YEAR1": Kind("GSTR-1 of the year", year_1, True),
    "YEAR2A": Kind("GSTR-2A of the year", lambda reg, p: year_statement(reg, p, GstInwardDocument.S2A), True), "YEAR2B": Kind("GSTR-2B of the year", lambda reg, p: year_statement(reg, p, GstInwardDocument.S2B), True),
    "TABLE8A": Kind("Table 8A of GSTR-9: the documents", table_8a, True),
}


def make(reg, kind: str, period: Period) -> Paper:
    if kind not in KINDS:
        raise BusinessRuleError(f"There is no such paper: {', '.join(KINDS)}.", status_code=404)
    k = KINDS[kind]
    period = _year(period) if k.yearly else period
    if kind == "GSTR4" and period.type != YEAR or kind == "CMP08" and period.type != QUARTER:
        period = Period.containing(YEAR if kind == "GSTR4" else QUARTER, period.start)
    with reading():
        paper = k.make(reg, period)
    owner = reg.client.name + (f" ({reg.trade_name})" if reg.trade_name and reg.trade_name != reg.client.name else "")
    paper.sub = [f"{owner}, GSTIN {reg.gstin}", *paper.sub]
    return paper


def plain(value) -> str:
    """18, 0.25, 1.125: a number without the noughts behind it."""
    return f"{value.normalize():f}" if isinstance(value, Decimal) else str(value)


def as_json(paper: Paper, kind: str) -> dict:
    return {"kind": kind, "title": paper.title, "sub": paper.sub, "notes": paper.notes, "flag": paper.flag, "mark": paper.mark, "made_at": timezone.now(),
            "tables": [{"title": t.title, "note": t.note, "columns": [{"label": n, "kind": k} for n, k in t.columns], "more": max(0, len(t.rows) - ON_SCREEN),
                        "rows": [{"cells": [plain(v) if k == NUMBER else v for v, (_, k) in zip(r, t.columns, strict=True)], "kind": "total" if i in t.strong else "heading" if i in t.heads else ""} for i, r in enumerate(t.rows) if i < ON_SCREEN or i == len(t.rows) - 1 and i in t.strong]} for t in paper.tables]}
