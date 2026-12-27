"""
A financial year, looked for across the returns it was declared in.

THE ANNUAL RETURN IS NOT THE SUM OF TWELVE MONTHS. Two things stand in between:

  a document of this year can be in a return of April to October of the next one, filed up to 30 November. It belongs into
  tables 10 and 11 of GSTR-9, and its tax into table 14. later() finds each of them, for a person to confirm
  a document of the year before can be in a return of this one. It was in tables 10 and 11 of the last GSTR-9 and must not be
  in items 4 to 7 of this one. declared() leaves it out and names it

Which year a document belongs to is asked of its own date (an amendment: of the date of what it amends), never of the return
it is in. All of it is plain queries, because a client has one record with every period in it.

Only returns that were filed count: a draft has declared nothing. How long the window is differs from year to year and is in
the rate table (next_year_months, next_year_filed_months).
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import F, Sum

from . import amend, entries, figures, matching, reconcile, rules
from .models import (TWOB, Amending, GstConsumerSale, PeriodAmendment, GstExemptSupply, GstExport, GstInvoice, GstInwardDocument, GstLargeSale, GstNote, GstNoteUnregistered, GstReconciliation, GstReconRow, GstRegistration, GstReturn, PortalRow)
from .periods import Period, month_start
from .reading import once
from .sums import FORM_OF_SALES, HEADS, MINUS, VALUES, ZERO

T10, T11 = "T10", "T11"
FOUND, POSSIBLE, LATE, UNFILED = "FOUND", "POSSIBLE", "LATE", "UNFILED"
ONE_DAY = dt.timedelta(days=1)
DOCUMENTS = (GstInvoice, GstLargeSale, GstExport, GstNote, GstNoteUnregistered)
NOTES = (GstNote, GstNoteUnregistered)
WITH_NOTES = ("4B", "4C", "4D", "4E")  # credit notes, debit notes and amendments to these have rows of their own (4I to 4L)
NO_TAX = ("5A", "5B", "5C")  # and to these too (5H to 5K)


def nothing() -> dict:
    return dict.fromkeys(VALUES, ZERO)


# ---------------------------------------------------------------- the window

@dataclass(frozen=True)
class Window:
    start: dt.date
    end: dt.date
    filed_until: dt.date | None

    @property
    def label(self) -> str:
        months = f"{self.start:%b}-{self.end:%b} {self.end.year}" if self.start.year == self.end.year else f"{self.start:%b %Y}-{self.end:%b %Y}"
        return months + (f", filed upto {self.filed_until.day}th {self.filed_until:%b}" if self.filed_until else "")


def window(fy: str) -> Window:
    """The returns of the next year that can still carry transactions of this one."""
    year = Period.year(fy)
    after = year.end + ONE_DAY
    end = month_start(after, int(rules.for_year("next_year_months", fy))) - ONE_DAY
    until = month_start(after, int(rules.for_year("next_year_filed_months", fy))) - ONE_DAY if rules.applies("next_year_filed_months", year.start) else None
    return Window(after, end, until)


def _in(reg, start, end, *forms) -> list[GstReturn]:
    found = list(GstReturn.objects.filter(registration=reg, form__in=forms, period_start__gte=start, period_end__lte=end).order_by("period_end", "form"))
    for r in found:
        r.registration = reg
    return found


# ---------------------------------------------------------------- where a document belongs

def base_of(table: str, kind: str, reverse: bool) -> str:
    """The row of table 4 or 5 for a sale of this kind."""
    if table in ("B2B", "CDNR"):
        return "5C" if reverse else {"SEWP": "4D", "SEWOP": "5B", "DE": "4E"}.get(kind, "4B")
    if table == "EXP":
        return "4C" if kind == "WPAY" else "5A"
    if table == "CDNUR":
        return {"EXPWP": "4C", "EXPWOP": "5A"}.get(kind, "4A")
    return "4F" if table == "ADV" else "4A"


def row_for(base: str, note: bool, change: bool, more: bool) -> str:
    """Which row a note or an amendment of such a sale has. B2C has none: it is declared with them already in it."""
    if not (note or change):
        return base
    if base in WITH_NOTES:
        return ("4K" if more else "4L") if change else ("4J" if more else "4I")
    if base in NO_TAX:
        return ("5J" if more else "5K") if change else ("5I" if more else "5H")
    return base


def _kind(row) -> str:
    return next((getattr(row, n) for n in ("supply_type", "export_type", "note_on") if hasattr(row, n)), "")


def _amounts(x) -> dict:
    return {"value": x.taxable_value, "igst": x.igst, "cgst": x.cgst, "sgst": x.sgst, "cess": x.cess + x.state_cess}


def _signed(row, times: int = 1) -> dict[tuple, dict]:
    """(row of the form it is about, rate) -> what the document adds to it. A credit note takes off."""
    sign = -times if getattr(row, "note_type", "") in MINUS or getattr(row, "advance_kind", "") in MINUS else times
    base, out = base_of(row.TABLE, _kind(row), bool(getattr(row, "reverse_charge", False))), defaultdict(nothing)
    for x in row.lines.all():
        for name, v in _amounts(x).items():
            out[base, x.gst_rate][name] += sign * v
    return out


def _difference(row) -> tuple[dict[tuple, dict], bool]:
    """What an amendment changes: the whole of it as restated, less the whole of what was filed. (the change, whether the
    filed document is kept here)"""
    out, originals = _signed(row), amend.originals_of(row)
    for original in originals:
        for key, of in _signed(original, -1).items():
            for name, v in of.items():
                out[key][name] += v
    return out, bool(originals)


def _is_more(of: dict) -> bool:
    tax = sum(of[h] for h in HEADS)
    return (tax or of["value"]) > 0


def _about(row) -> dt.date:
    """The day that says which year it belongs to."""
    if isinstance(row, PeriodAmendment):
        return row.original_from or row.supply_from
    return (row.original_date if row.is_amendment else None) or row.doc_date


def _by_base(change: dict[tuple, dict]) -> dict[str, dict]:
    out = defaultdict(nothing)
    for (base, _), of in change.items():
        for name, v in of.items():
            out[base][name] += v
    return out


# ---------------------------------------------------------------- what the returns of the year declare

@dataclass
class Declared:
    """(row of the form, row it is about) -> amounts, always as the form has them: without a sign."""
    lines: dict = field(default_factory=lambda: defaultdict(nothing))
    rates: dict = field(default_factory=lambda: defaultdict(nothing))  # rate -> what is taxed at it, notes and amendments counted
    earlier: list = field(default_factory=list)  # documents of the year before: in tables 10 and 11 of the last GSTR-9
    unknown: list = field(default_factory=list)  # amendments of something that is not kept here
    returns: list = field(default_factory=list)
    unfiled: list = field(default_factory=list)
    missing: list = field(default_factory=list)

    def add(self, line: str, base: str, of: dict, times: int = 1):
        for name, v in of.items():
            self.lines[line, base][name] += times * v


def declared(reg: GstRegistration, fy: str) -> Declared:
    return once(("declared", reg.pk, fy), lambda: _declared(reg, Period.year(fy)))


def _declared(reg, year: Period) -> Declared:
    out = Declared()
    everything = _in(reg, year.start, year.end, *FORM_OF_SALES)
    out.returns = [r for r in everything if r.filed_on]
    out.unfiled = [r for r in everything if not r.filed_on and entries.rows(r)]
    for model in (*DOCUMENTS, GstConsumerSale, PortalRow.tables()["ADV"]):
        _add_up(out, model, year)
    for r in GstExemptSupply.objects.filter(ret__in=out.returns):
        for line, name in (("5D", "exempted"), ("5E", "nil_rated"), ("5F", "non_gst")):
            out.lines[line, "5D"]["value"] += getattr(r, name)
    _amended(out, reg, year)
    return out


def _add_up(out: Declared, model, year: Period):
    """Everything but amendments, added up by the database: a whole year of invoices can be behind it."""
    names = {f.name for f in model._meta.get_fields()}
    day = "row__doc_date" if "doc_date" in names else "row__supply_from"
    kind = next((f"row__{n}" for n in ("supply_type", "export_type", "note_on") if n in names), None)
    sign = next((f"row__{n}" for n in ("note_type", "advance_kind") if n in names), None)
    by = [n for n in (kind, sign, "row__reverse_charge" if "reverse_charge" in names else None) if n]
    lines = model._meta.get_field("lines").related_model.objects.filter(row__ret__in=out.returns)
    if issubclass(model, Amending):
        lines = lines.filter(row__original_no="") if "original_no" in model.AMENDS_BY else lines.filter(row__original_from=None)
    mine = lines.filter(**{f"{day}__gte": year.start}) if model.TABLE != "ADV" else lines
    for x in mine.values("gst_rate", *by).annotate(value=Sum("taxable_value"), sum_igst=Sum("igst"), sum_cgst=Sum("cgst"), sum_sgst=Sum("sgst"), sum_cess=Sum(F("cess") + F("state_cess"))).order_by():
        of = {"value": x["value"], **{h: x[f"sum_{h}"] for h in HEADS}}
        less, note = bool(sign) and x[sign] in MINUS, model in NOTES
        base = base_of(model.TABLE, x[kind] if kind else "", bool(x.get("row__reverse_charge")))
        line = row_for(base, note, False, not less)
        out.add(line, base, of, -1 if less and line == base else 1)
        if base.startswith("4") and base != "4F":
            for name, v in of.items():
                out.rates[x["gst_rate"]][name] += -v if less else v
    if model.TABLE != "ADV":
        old = model.objects.filter(ret__in=out.returns, **{f"{day.removeprefix('row__')}__lt": year.start}).select_related("ret").prefetch_related("lines")
        out.earlier += [_named(r) for r in old if not getattr(r, "is_amendment", False)]


def _named(row, why: str = "") -> dict:
    of = _by_base(_signed(row))
    return {"source": f"{row.TABLE}:{row.pk}", "table": row.TABLE, "name": entries.said_key(row), "party": getattr(row, "counterparty_name", ""), "date": _about(row), "return": str(row.ret), "return_id": row.ret_id, "why": why,
            **{v: sum((x[v] for x in of.values()), ZERO) for v in VALUES}}


def _amendments_in(reg, rets: list[GstReturn]) -> list:
    wanted = {r.pk: r for r in rets if r.pk in amend.amending(reg.pk)}
    # table 14 is not in the totals of the year: 5C1 of GSTR-9 comes from GSTR-3B
    found = [row for r in wanted.values() for row in amend.amendments(r) if row.HAS_LINES] if wanted else []
    for row in found:
        row.ret = wanted.get(row.ret_id, row.ret)
    return found


def _amended(out: Declared, reg, year: Period):
    for row in _amendments_in(reg, out.returns):
        if _about(row) < year.start:
            out.earlier.append(_named(row, "Amendment of a document of the year before"))
            continue
        change, known = _difference(row)
        if not known:
            out.unknown.append(_named(row, "What was filed first is not kept here, so the whole document counts and not the change"))
        for base, of in _by_base(change).items():
            more = _is_more(of)
            line = row_for(base, False, True, more)
            out.add(line, base, of, 1 if more or line == base else -1)
        for (base, rate), of in change.items():
            if base.startswith("4"):
                for name, v in of.items():
                    out.rates[rate][name] += v


# ---------------------------------------------------------------- what of the year is in the returns of the next one

@dataclass
class Later:
    """One document of the year that was declared in the next one (or could be about this year)."""
    source: str
    kind: str
    name: str
    party: str
    date: dt.date
    ret: GstReturn
    line: str  # the row it is about: 4B, 4C, .. 5A
    table: str  # T10: more, T11: less
    amounts: dict
    standing: str
    why: str
    paid: bool
    rates: dict = field(default_factory=dict)

    @property
    def seen(self) -> dict:
        return {"table": self.table, "line": self.line, **{k: f"{v:.2f}" for k, v in self.amounts.items()}}


KINDS = {"B2B": "Invoice", "B2CL": "Invoice", "EXP": "Invoice", "CDNR": "Note", "CDNUR": "Note", "B2C": "B2C (others)"}


def later(reg: GstRegistration, fy: str) -> list[Later]:
    return once(("later", reg.pk, fy), lambda: _later(reg, Period.year(fy)))


def _later(reg, year: Period) -> list[Later]:
    w = window(year.financial_year)
    rets = {r.pk: r for r in _in(reg, w.start, w.end, *FORM_OF_SALES)}
    if not rets:
        return []
    paying = [r for r in _in(reg, w.start, w.end, "GSTR3B") if r.filed_on]
    out = []

    def take(row, change: dict[tuple, dict], what: str, why: str, possible=False):
        ret = rets[row.ret_id]
        if ret.filed_on is None:
            standing, why = UNFILED, f"{ret} is not filed yet, so it is not declared"
        elif w.filed_until and ret.filed_on > w.filed_until:
            standing, why = LATE, f"{ret} was filed on {ret.filed_on:%d-%m-%Y}, after {w.filed_until:%d-%m-%Y}"
        else:
            standing = POSSIBLE if possible else FOUND
        bases = _by_base(change)
        for base, of in sorted(bases.items()):
            if not any(of.values()):
                continue
            more = _is_more(of)
            out.append(Later(f"{row.TABLE}:{row.pk}" + (f":{base}" if len(bases) > 1 else ""), what, entries.said_key(row), getattr(row, "counterparty_name", ""), _about(row), ret, base, T10 if more else T11,
                             {k: v if more else -v for k, v in of.items()}, standing, why, any(p.period_start <= ret.period_start and p.period_end >= ret.period_end for p in paying),
                             {rate: x for (b, rate), x in change.items() if b == base}))

    for model in DOCUMENTS:
        rows = model.objects.filter(ret__in=rets, original_no="").prefetch_related("lines")
        for row in rows.filter(doc_date__range=(year.start, year.end)):
            what = f"{row.get_note_type_display()}" if model in NOTES else "Invoice"
            take(row, _signed(row), what, f"Dated in FY {year.financial_year}, declared in {rets[row.ret_id]}")
        if model in NOTES:  # a note has a date of its own; the invoice it is about can be one of this year
            for row in rows.filter(doc_date__gt=year.end):
                take(row, _signed(row), row.get_note_type_display(), f"Dated in the next year. It belongs here only if it is about a supply of FY {year.financial_year}: GSTR-1 does not say which invoice a note is about", possible=True)
    for row in _amendments_in(reg, list(rets.values())):
        if year.holds(_about(row)):
            change, known = _difference(row)
            why = f"Amends a document of FY {year.financial_year}" + ("" if known else ". What was filed first is not kept here, so this is the whole document and not the change")
            take(row, change, "Amendment", why)
    return sorted(out, key=lambda x: (x.table, x.line, x.date, x.name))


# ---------------------------------------------------------------- the credit of the year

def summaries(reg: GstRegistration, fy: str) -> dict:
    """What the GSTR-3B of the year declared: reverse charge, credit, and how the tax was paid. Added up over those filed."""
    return once(("summaries", reg.pk, fy), lambda: _summaries(reg, Period.year(fy)))


def _summaries(reg, year: Period) -> dict:
    rets = _in(reg, year.start, year.end, "GSTR3B")
    filed = [r for r in rets if r.filed_on]
    heads = lambda: dict.fromkeys(HEADS, ZERO)  # noqa: E731
    out = {"returns": filed, "unfiled": [r for r in rets if not r.filed_on and (r.figures.exists() or r.autofill)], "reverse": nothing(), "operator": ZERO, "itc": defaultdict(heads), "cash": heads(), "interest": heads(), "fee": heads(),
           "used": defaultdict(lambda: ZERO)}
    for r in filed:
        sheet = figures.Sheet(r)
        held = figures.outward_values(sheet, figures._from_sales(r))
        for v in VALUES:
            out["reverse"][v] += held[figures.INWARD_RC][v]
        out["operator"] += held["3.1.1(ii)"]["value"]
        given = figures.suggested_itc(r)
        for key, _, _ in figures.rows_of([*figures.ITC_AVAILABLE, *figures.ITC_REVERSED, *figures.ITC_OTHER], r):
            for h, v in sheet.heads(key, given.get(key)).items():
                out["itc"][key][h] += v
        n = figures.set_off(sheet)
        for h in HEADS:
            out["cash"][h] += n["cash_tax"][h]
            out["interest"][h] += n["interest"][h]
            out["fee"][h] += n["fee"][h]
        for (credit, tax), v in n["used"].items():
            out["used"][credit, tax] += v
    return out


def credit_across(reg: GstRegistration, fy: str) -> dict:
    """Credit that crosses the end of a year, by the date of each document in the reconciliations: what of this year was taken
    in the next ("later", by line of GSTR-3B), and what of the year before was taken in this one ("earlier")."""
    return once(("credit across", reg.pk, fy), lambda: _credit_across(reg, Period.year(fy)))


def _credit_across(reg, year: Period) -> dict:
    w = window(year.financial_year)
    out = {"later": {k: dict.fromkeys(HEADS, ZERO) for k in reconcile.LINES}, "earlier": dict.fromkeys(HEADS, ZERO), "reconciled": False}
    filed = {(r.period_start, r.period_end) for r in _in(reg, year.start, w.end, "GSTR3B") if r.filed_on and (r.period_end <= year.end or w.filed_until is None or r.filed_on <= w.filed_until)}
    recons = {r.pk: r for r in GstReconciliation.objects.filter(registration=reg, period_start__gte=year.start, period_end__lte=w.end, completed_at__isnull=False) if (r.period_start, r.period_end) in filed}
    out["reconciled"] = bool(recons)
    for row in GstReconRow.objects.filter(recon__in=recons).exclude(doc_date__gt=year.end):
        taken, in_year = reconcile.claim(row), recons[row.recon_id].period_end <= year.end
        if in_year and row.doc_date < year.start:
            reconcile._add(out["earlier"], taken)
        elif not in_year and row.doc_date >= year.start:
            reconcile._add(out["later"][reconcile.line_of(row)], taken)
    return out


def per_statement(reg: GstRegistration, fy: str, source: str) -> tuple[dict, int]:
    """Table 8A: the credit of the year as suppliers reported it, in GSTR-2B (or GSTR-2A) of the year and of the window after
    it. Without reverse charge, imports and what the portal says is not available. (heads, how many documents)"""
    return once(("8A", reg.pk, fy, source), lambda: _per_statement(reg, Period.year(fy), source))


def statement_documents(reg, year: Period, source: str) -> list[GstInwardDocument]:
    """Documents dated in the year, whichever statement they came in. One that was corrected later is there once, as corrected."""
    D = GstInwardDocument
    mine = D.objects.filter(registration=reg, source=source, doc_date__range=(year.start, year.end)).exclude(doc_kind="TDS").prefetch_related("lines")
    if source == D.S2B:
        mine = mine.filter(period_start__gte=year.start, period_end__lte=window(year.financial_year).end)
    found = list(mine)
    for d in found:
        d.origin = TWOB
    old = matching.replaced(found)
    return [d for d in found if id(d) not in old]


def in_8a(d: GstInwardDocument) -> bool:
    return d.doc_kind in ("INV", "DN", "CN") and not d.reverse_charge and d.itc_available != "N"


def _per_statement(reg, year, source) -> tuple[dict, int]:
    out, n = dict.fromkeys(HEADS, ZERO), 0
    for d in statement_documents(reg, year, source):
        if not in_8a(d):
            continue
        n += 1
        for x in d.lines.all():
            for h in HEADS:
                out[h] += reconcile.sign(d) * getattr(x, h)
    return out, n


def missing_months(reg: GstRegistration, fy: str, form: str) -> list[str]:
    """Periods of the year for which no filed return of this form is kept here."""
    from . import registrations
    year = Period.year(fy)
    there = {(r.period_start, r.period_end) for r in _in(reg, year.start, year.end, form) if r.filed_on}
    due = [d.period for d in registrations.dues(reg, year.start, year.end) if d.form == form]
    return [p.label for p in due if (p.start, p.end) not in there] if due else [f"FY {fy}"]  # the monthly returns of the first years cannot be kept here at all


def rounded(of: dict) -> dict:
    return {k: v.quantize(Decimal("0.01")) for k, v in of.items()}
