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
from . import gstin as gst_number
from .models import WITH_TAX, WITHOUT_TAX, Amending, GstCustomer, GstExemptSupply, GstOperatorSupply, GstReturn, PortalRow
from .periods import Period
from .reading import once

ZERO = Decimal(0)
HEADS = ("igst", "cgst", "sgst", "cess")
VALUES = ("value", *HEADS)
MINUS = {"C", "ADJUSTED"}
FORM_OF_SALES = ("GSTR1", "IFF", "GSTR1A")
NOT_IN_TOTAL = ("HSN", "DOC", "ECO")  # schedules that say again, in another way, what is in the others (or, u/s 9(5), what somebody else pays)
BY_OPERATOR = "3.1.1(ii)"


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
    party: str = ""  # GSTIN or UIN of the customer, where the table has it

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
                   "reverse": "reverse_charge" if "reverse_charge" in names else None, "party": "counterparty_gstin" if "counterparty_gstin" in names else None, "sign": next((n for n in ("note_type", "advance_kind") if n in names), None)}
        lines = model._meta.get_field("lines").related_model.objects.filter(row__ret=ret, **_month(model, month)).annotate(**{f"of_{k}": F(f"row__{v}") for k, v in columns.items() if v})
        for x in lines.values():
            kind = x.get("of_kind") or ""
            minus = x.get("of_sign") in MINUS
            sign = -1 if minus else 1
            found.append(Part(code, x["row_id"], "" if kind in ("R", "B2CL") else kind, x.get("of_state") or "", bool(x.get("of_reverse")), minus, x["gst_rate"], x["item_id"], sign * x["quantity"], sign * x["taxable_value"],
                              sign * x["igst"], sign * x["cgst"], sign * x["sgst"], sign * (x["cess"] + x["state_cess"]), x.get("of_party") or ""))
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
                                sign * x.taxable_value, sign * x.igst, sign * x.cgst, sign * x.sgst, sign * (x.cess + x.state_cess), getattr(original, "counterparty_gstin", "") or ""))
    return out


def total(found: Iterable[Part]) -> dict:
    out = dict.fromkeys(VALUES, ZERO)
    for p in found:
        for name in VALUES:
            out[name] += getattr(p, name)
    return out


def _exempt(ret) -> dict:
    out = {"nil_rated": ZERO, "non_gst": ZERO, "exempted": ZERO}
    for r in once(("exempt", ret.pk), lambda: list(GstExemptSupply.objects.filter(ret=ret))):
        for name in out:
            out[name] += getattr(r, name)
    return out


def through_operators(ret: GstReturn) -> dict[str, dict]:
    """Sales through e-commerce operators (table 14) by what the operator does: an amendment counts with the difference."""
    from . import amend
    from .entries import tables_of
    out: dict = {}
    if GstOperatorSupply not in tables_of(ret):
        return out
    for row in GstOperatorSupply.objects.filter(ret=ret):
        held = out.setdefault(row.operator_kind, dict.fromkeys(VALUES, ZERO))
        for sign, r in ((1, row), *((-1, o) for o in amend.originals_of(row))):
            for name in VALUES:
                held[name] += sign * (r.taxable_value if name == "value" else getattr(r, name))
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
    if "ECO" in out:
        of = through_operators(ret)
        out["ECO"].update({v: sum((k[v] for k in of.values()), ZERO) for v in VALUES})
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
    found.append(GstOperatorSupply.objects.filter(ret__in=rets, operator_kind=GstOperatorSupply.PAYS).aggregate(s=Sum("taxable_value"))["s"])  # in no other table
    rets = list(rets)
    amending = {reg: amend.amending(reg) for reg in {r.registration_id for r in rets}}
    for ret in (r for r in rets if r.pk in amending[r.registration_id]):  # an amendment restates the whole document: only the difference is turnover
        found += [p.value for code, model in PortalRow.tables().items() if issubclass(model, Amending) and model.HAS_LINES and code != "ADV" for p in _taken_back(code, model, ret, None)]
        found += [-o.taxable_value for row in GstOperatorSupply.objects.filter(ret=ret, operator_kind=GstOperatorSupply.PAYS).exclude(original_from=None) for o in amend.originals_of(row)]
    known = [x for x in found if x is not None]
    return sum(known, ZERO) if known else None


def _composition(client: int) -> set[str]:
    return once(("composition customers", client), lambda: set(GstCustomer.objects.filter(client=client, kind=GstCustomer.COMPOSITION).values_list("gstin", flat=True)))


class _Kinds:
    """What table 3.2 has a registered customer under; blank: it does not want these sales. The list is read once, if at all."""
    def __init__(self):
        self.held: dict[int, set[str]] = {}

    def of(self, party: str, client: int) -> str:
        if gst_number.is_uin(party):
            return GstCustomer.UIN
        if client not in self.held:
            self.held[client] = _composition(client)
        return GstCustomer.COMPOSITION if party in self.held[client] else ""


def outward(rets: list[GstReturn], month: Period | None = None, clamp: bool = True, extra: dict | None = None) -> dict:
    """Table 3.1 and 3.2 of GSTR-3B from GSTR-1 (and the invoices furnished before it), row by row as the portal does it.
    With reverse charge the customer pays, so only the value is taken. A row that comes out negative is zero, as on the portal.
    "states" is table 3.2: a state code for consumers, "COMP|27" and "UIN|27" for the two kinds of registered customers.
    3.1.1(ii) is there only if GSTR-1 has sales on which an e-commerce operator pays the tax: else it is typed.
    extra: {row: {column: amount}} that is in no GSTR-1 of the period and counts all the same (ims_issued.py)."""
    sales, zero, other = [], [], {"nil": ZERO, "non_gst": ZERO}
    paid_by_operator: list[Decimal] = []
    kinds = _Kinds()
    states: dict[str, dict] = defaultdict(lambda: {"value": ZERO, "igst": ZERO})
    for ret in rets:
        without_advances = rules.applies("advances_not_in_3_2", ret.period_start)
        for p in parts(ret, month):
            (zero if p.zero_rated else sales).append(p)
            consumer = p.table in ("B2CL", "CDNUR", "B2C") or p.table == "ADV" and not without_advances
            if consumer and not p.zero_rated and p.state != ret.registration.state_code:
                states[p.state]["value"] += p.value
                states[p.state]["igst"] += p.igst
            elif p.party and not p.zero_rated and p.state != ret.registration.state_code and (kind := kinds.of(p.party, ret.registration.client_id)):
                states[f"{kind}|{p.state}"]["value"] += p.value
                states[f"{kind}|{p.state}"]["igst"] += ZERO if p.reverse_charge else p.igst
        if month is None and (of := through_operators(ret).get(GstOperatorSupply.PAYS)):
            paid_by_operator.append(of["value"])
        exempt = _exempt(ret)
        other["nil"] += exempt["nil_rated"] + exempt["exempted"]
        other["non_gst"] += exempt["non_gst"]
    a, b = total(sales), total(zero)
    for name in HEADS:
        a[name] = sum((getattr(p, name) for p in sales if not p.reverse_charge), ZERO)
    out = {"3.1(a)": a, "3.1(b)": {k: b[k] for k in ("value", "igst", "cess")}, "3.1(c)": {"value": other["nil"]}, "3.1(e)": {"value": other["non_gst"]}, "states": dict(states)}
    if paid_by_operator:
        out[BY_OPERATOR] = {"value": sum(paid_by_operator, ZERO)}
    for key, of in (extra or {}).items():
        out[key] = {name: n + of.get(name, ZERO) for name, n in out[key].items()}
    if clamp:
        for key in [k for k in out if k != "states"]:
            out[key] = {k: max(ZERO, v) for k, v in out[key].items()}
        out["states"] = {s: {k: max(ZERO, v) for k, v in of.items()} for s, of in states.items() if any(v > 0 for v in of.values())}
    return out


def first_day(ret: GstReturn, month: Period | None) -> dt.date:
    return (month or ret.period).start
