"""
What the rows of a return add up to. Credit notes and adjusted advances count with a minus.

  parts()      every line of a return as one kind of record, whatever table it is in
  outward()    those of a GSTR-1 as GSTR-3B wants them
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Case, F, Sum, When

from . import forms, rules
from .models import WITH_TAX, WITHOUT_TAX, Amending, GstExemptSupply, GstReturn, PortalRow
from .periods import Period
from .reading import once

ZERO = Decimal(0)
HEADS = ("igst", "cgst", "sgst", "cess")
VALUES = ("value", *HEADS)
MINUS = {"C", "ADJUSTED"}
FORM_OF_SALES = ("GSTR1", "IFF", "GSTR1A")


@dataclass(frozen=True)
class Part:
    table: str
    row: int
    kind: str  # supply type, export type or what a note is about; blank: an ordinary sale
    state: str
    reverse_charge: bool
    minus: bool
    rate: Decimal
    item: int | None
    quantity: Decimal
    value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal

    @property
    def zero_rated(self) -> bool:
        return self.kind in (*WITH_TAX, *WITHOUT_TAX)


def _month(model, month: Period | None) -> dict:
    """Only the rows of one month of a quarterly return."""
    if month is None:
        return {}
    names = {f.name for f in model._meta.get_fields()}
    if "doc_date" in names:
        return {"row__doc_date__range": (month.start, month.end)}
    return {"row__supply_from__gte": month.start, "row__supply_to__lte": month.end} if "supply_from" in names else {}


def parts(ret: GstReturn, month: Period | None = None) -> list[Part]:
    return once(("parts", ret.pk, month), lambda: _parts(ret, month))


def _parts(ret, month) -> list[Part]:
    from .entries import tables_of
    found = []
    for model in tables_of(ret):
        code = model.TABLE
        if not model.HAS_LINES or code == "INW":
            continue
        names = {f.name for f in model._meta.get_fields()}
        columns = {"kind": next((n for n in ("supply_type", "export_type", "note_on") if n in names), None), "state": "place_of_supply" if "place_of_supply" in names else None,
                   "reverse": "reverse_charge" if "reverse_charge" in names else None, "sign": next((n for n in ("note_type", "advance_kind") if n in names), None)}
        lines = model._meta.get_field("lines").related_model.objects.filter(row__ret=ret, **_month(model, month)).annotate(**{f"of_{k}": F(f"row__{v}") for k, v in columns.items() if v})
        for x in lines.values():
            kind = x.get("of_kind") or ""
            minus = x.get("of_sign") in MINUS
            sign = -1 if minus else 1
            found.append(Part(code, x["row_id"], "" if kind in ("R", "B2CL") else kind, x.get("of_state") or "", bool(x.get("of_reverse")), minus, x["gst_rate"], x["item_id"], sign * x["quantity"], sign * x["taxable_value"],
                              sign * x["igst"], sign * x["cgst"], sign * x["sgst"], sign * (x["cess"] + x["state_cess"])))
        if issubclass(model, Amending):
            found += _taken_back(code, model, ret, month)
    return found


def _taken_back(code, model, ret, month) -> list[Part]:
    """An amendment counts with the difference only: what it restates is in the lines above, and what was filed is taken
    off here. Where the filed return is not kept here there is nothing to take off, and the return says so (validate.py)."""
    from . import amend
    out = []
    if ret.pk not in amend.amending(ret.registration_id):
        return out
    rows = model.objects.filter(ret=ret, **{k.replace("row__", ""): v for k, v in _month(model, month).items()})
    rows = rows.exclude(original_no="") if "original_no" in model.AMENDS_BY else rows.exclude(original_from=None)
    for row in rows:
        for original in amend.originals_of(row):
            kind = next((getattr(original, n) for n in ("supply_type", "export_type", "note_on") if hasattr(original, n)), "")
            minus = next((getattr(original, n) for n in ("note_type", "advance_kind") if hasattr(original, n)), "") in MINUS
            sign = 1 if minus else -1
            for x in original.lines.all():
                out.append(Part(code, row.pk, "" if kind in ("R", "B2CL") else kind, getattr(original, "place_of_supply", "") or "", bool(getattr(original, "reverse_charge", False)), not minus, x.gst_rate, x.item_id, sign * x.quantity,
                                sign * x.taxable_value, sign * x.igst, sign * x.cgst, sign * x.sgst, sign * (x.cess + x.state_cess)))
    return out


def total(found: Iterable[Part]) -> dict:
    out = dict.fromkeys(VALUES, ZERO)
    for p in found:
        for name in VALUES:
            out[name] += getattr(p, name)
    return out


def _exempt(ret) -> dict:
    out = {"nil_rated": ZERO, "non_gst": ZERO, "exempted": ZERO}
    for r in GstExemptSupply.objects.filter(ret=ret):
        for name in out:
            out[name] += getattr(r, name)
    return out


def schedule_of(p: Part) -> str:
    return "SEZ" if p.table == "B2B" and p.kind else p.table


def by_schedule(ret: GstReturn, month: Period | None = None) -> dict[str, dict]:
    """key of the schedule -> number of documents or rows, and totals. For the lines of the return screen."""
    from .entries import tables_of
    found, rows, there = defaultdict(list), defaultdict(set), tables_of(ret)
    for p in parts(ret, month):
        found[schedule_of(p)].append(p)
        rows[schedule_of(p)].add(p.row)
    out = {key: {"count": len(rows[key]), **total(of)} for key, of in found.items()}
    for s in forms.OF_FORM.get(ret.form, []):
        for g in s.grids:
            if PortalRow.tables()[g.table] in there and (not PortalRow.tables()[g.table].HAS_LINES or g.table == "INW"):
                n = forms.rows_of(g, ret).count()
                if n:
                    held = out.setdefault(s.key, {"count": 0, **dict.fromkeys(VALUES, None)})
                    held["count"] += n
                    if g.table == "INW":
                        sums = dict.fromkeys(VALUES, ZERO)
                        for row in forms.rows_of(g, ret).prefetch_related("lines"):
                            for x in row.lines.all():
                                sums["value"] += x.taxable_value
                                for h in HEADS:
                                    sums[h] += getattr(x, h) + (x.state_cess if h == "cess" else ZERO)
                        held.update({k: (held[k] or ZERO) + v for k, v in sums.items()})
    if "NIL" in out:
        out["NIL"]["value"] = sum(_exempt(ret).values())
    return out


def turnover(rets) -> Decimal | None:
    """Everything supplied in these returns, with exports and exempt supplies. An advance is not a supply. None: nothing is
    entered. Added up by the database: a whole year of invoices can be behind it."""
    from . import amend
    found = []
    for code, model in PortalRow.tables().items():
        if not model.HAS_LINES or code in ("INW", "ADV"):
            continue
        value = F("taxable_value")
        if any(f.name == "note_type" for f in model._meta.get_fields()):
            value = Case(When(row__note_type__in=MINUS, then=-value), default=value)
        found.append(model._meta.get_field("lines").related_model.objects.filter(row__ret__in=rets).aggregate(s=Sum(value))["s"])
    found.append(GstExemptSupply.objects.filter(ret__in=rets).aggregate(s=Sum(F("nil_rated") + F("exempted") + F("non_gst")))["s"])
    rets = list(rets)
    amending = {reg: amend.amending(reg) for reg in {r.registration_id for r in rets}}
    for ret in (r for r in rets if r.pk in amending[r.registration_id]):  # an amendment restates the whole document: only the difference is turnover
        found += [p.value for code, model in PortalRow.tables().items() if issubclass(model, Amending) for p in _taken_back(code, model, ret, None)]
    known = [x for x in found if x is not None]
    return sum(known, ZERO) if known else None


def outward(rets: list[GstReturn], month: Period | None = None, clamp: bool = True) -> dict:
    """Table 3.1 and 3.2 of GSTR-3B from GSTR-1 (and the invoices furnished before it), row by row as the portal does it.
    With reverse charge the customer pays, so only the value is taken. A row that comes out negative is zero, as on the portal."""
    sales, zero, other = [], [], {"nil": ZERO, "non_gst": ZERO}
    states: dict[str, dict] = defaultdict(lambda: {"value": ZERO, "igst": ZERO})
    for ret in rets:
        without_advances = rules.applies("advances_not_in_3_2", ret.period_start)
        for p in parts(ret, month):
            (zero if p.zero_rated else sales).append(p)
            consumer = p.table in ("B2CL", "CDNUR", "B2C") or p.table == "ADV" and not without_advances
            if consumer and not p.zero_rated and p.state != ret.registration.state_code:
                states[p.state]["value"] += p.value
                states[p.state]["igst"] += p.igst
        exempt = _exempt(ret)
        other["nil"] += exempt["nil_rated"] + exempt["exempted"]
        other["non_gst"] += exempt["non_gst"]
    a, b = total(sales), total(zero)
    for name in HEADS:
        a[name] = sum((getattr(p, name) for p in sales if not p.reverse_charge), ZERO)
    out = {"3.1(a)": a, "3.1(b)": {k: b[k] for k in ("value", "igst", "cess")}, "3.1(c)": {"value": other["nil"]}, "3.1(e)": {"value": other["non_gst"]}, "states": dict(states)}
    if clamp:
        for key in ("3.1(a)", "3.1(b)", "3.1(c)", "3.1(e)"):
            out[key] = {k: max(ZERO, v) for k, v in out[key].items()}
        out["states"] = {s: {k: max(ZERO, v) for k, v in of.items()} for s, of in states.items() if any(v > 0 for v in of.values())}
    return out


def first_day(ret: GstReturn, month: Period | None) -> dt.date:
    return (month or ret.period).start
