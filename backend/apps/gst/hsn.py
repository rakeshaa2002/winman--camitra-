"""
The HSN summary. What was sold with goods or a service from the master adds up by itself; the rest is entered by hand.

From May 2025 on it has two blocks, registered supplies and the others, and each must equal its own tables (compare()). A line
that is not right (status()) stops the upload: the portal would refuse the whole table for it.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError

from . import hsn_list, rules, sums
from .entries import TO_REGISTERED  # exports and sales to consumers are in the other half of the summary
from .models import DELETING, GstExemptSupply, GstHsn, GstItem, GstReturn, GstUnit
from .periods import financial_year, year_start
from .reading import once
from .registrations import turnover

ZERO = Decimal(0)


@dataclass(frozen=True)
class Needed:
    digits: int
    known: bool
    why: str


def digits_needed(ret: GstReturn) -> Needed:
    return once(("digits", ret.registration.client_id, ret.period_start), lambda: digits_for(list(ret.registration.client.gst_registrations.all()), ret.period_start))


def digits_for(registrations: list, on: dt.date) -> Needed:
    """How many digits an HSN code has to have: by the aggregate turnover of the year before, of all GSTINs of the client."""
    from .history import turnover_in_state
    if not rules.applies("hsn_turnover_limit", on):  # there was no such rule before April 2021
        return Needed(0, True, "")
    before = financial_year(year_start(on) - dt.timedelta(days=1))
    limit = rules.value("hsn_turnover_limit", on)
    amount = turnover(registrations[0], before) if registrations else None
    if amount is not None:
        return Needed(rules.hsn_digits(amount, on), True, f"The turnover of FY {before} was Rs {rules.rupees(amount)} (from the portal); the limit is Rs {rules.rupees(limit)}.")
    known = [k for k in (turnover_in_state(r, before)[0] for r in registrations) if k is not None]
    amount = sum(known, ZERO)
    if amount > limit:
        return Needed(rules.hsn_digits(amount, on), True, f"The returns of FY {before} kept here have a turnover of Rs {rules.rupees(amount)}; the limit is Rs {rules.rupees(limit)}.")
    held = f"The returns of FY {before} kept here have only Rs {rules.rupees(amount)}" if known else f"The turnover of FY {before} is not known here"
    return Needed(rules.hsn_digits(amount, on), False, f"{held}. Above Rs {rules.rupees(limit)} the code needs {int(rules.value('hsn_digits', on, 'ABOVE'))} digits.")


def from_invoices(ret: GstReturn) -> tuple[list[dict], int]:
    """(the lines of the summary that the invoices give, how many lines of invoices have no goods or service)."""
    return once(("hsn of invoices", ret.pk), lambda: _from_invoices(ret))


def _from_invoices(ret) -> tuple[list[dict], int]:
    apart = rules.applies("hsn_by_customer", ret.period_end)
    found, without = defaultdict(lambda: dict.fromkeys(("quantity", *sums.VALUES), ZERO)), 0
    items = {i.id: i for i in GstItem.objects.filter(client=ret.registration.client_id)}
    for p in sums.parts(ret):
        if p.table in ("ADV", "B2C"):
            continue
        item = items.get(p.item)
        if item is None:
            without += 1
            continue
        line = found[_side(p.table) if apart else "", item.hsn_code, item.uqc, p.rate]
        line.setdefault("description", item.description)
        line.setdefault("is_service", item.is_service)
        for name in ("quantity", *sums.VALUES):
            line[name] += getattr(p, name)
    return [{"supplied_to": to, "hsn_code": code, "uqc": unit, "gst_rate": rate, **of, "taxable_value": of["value"]} for (to, code, unit, rate), of in sorted(found.items(), key=lambda x: (x[0][0], x[0][1], x[0][3]))], without


# ---------------------------------------------------------------- the two blocks, each against its tables

REGISTERED, OTHERS = "B2B", "B2C"
NAMES = {REGISTERED: "Registered Supplies", OTHERS: "Unregistered Supplies / Exports", "": "HSN-wise summary"}


def _side(table: str) -> str:
    return REGISTERED if table in TO_REGISTERED else OTHERS


def sides(ret: GstReturn) -> tuple[str, ...]:
    """The blocks of the summary in this period."""
    return (REGISTERED, OTHERS) if ret.form in sums.FORM_OF_SALES and rules.applies("hsn_by_customer", ret.period_end) else ("",)


def _typed(ret: GstReturn) -> list[GstHsn]:
    return once(("hsn typed", ret.pk), lambda: list(GstHsn.objects.filter(ret=ret).exclude(portal_state=DELETING)))


def compare(ret: GstReturn) -> dict[str, dict]:
    """For each block: what the invoice tables have, what the summary has, and the difference, in all and for each rate."""
    return once(("hsn compare", ret.pk), lambda: _compare(ret))


def _compare(ret) -> dict[str, dict]:
    apart = sides(ret)
    nothing = lambda: defaultdict(lambda: dict.fromkeys(sums.VALUES, ZERO))  # noqa: E731
    tables, summary = {side: nothing() for side in apart}, {side: nothing() for side in apart}
    of = lambda side: side if len(apart) > 1 else ""  # noqa: E731
    for p in sums.parts(ret):
        if p.table != "ADV":
            for name in sums.VALUES:
                tables[of(_side(p.table))][p.rate][name] += getattr(p, name)
    for r in GstExemptSupply.objects.filter(ret=ret):
        tables[of(REGISTERED if r.supply_kind.endswith("B2B") else OTHERS)][ZERO]["value"] += r.nil_rated + r.exempted + r.non_gst
    for x in from_invoices(ret)[0]:
        for name in sums.VALUES:
            summary[of(x["supplied_to"])][x["gst_rate"]][name] += x[name]
    for row in _typed(ret):
        held = summary[of(row.supplied_to or OTHERS)][row.gst_rate]
        held["value"] += row.taxable_value
        for name in sums.HEADS:
            held[name] += getattr(row, name)
    out = {}
    for side in apart:
        rates = sorted({*tables[side], *summary[side]})
        rest = [{"gst_rate": rate, **{name: tables[side][rate][name] - summary[side][rate][name] for name in sums.VALUES}} for rate in rates]
        value = lambda some: sum((x["value"] for x in some.values()), ZERO)  # noqa: E731
        out[side] = {"tables": value(tables[side]), "summary": value(summary[side]), "difference": value(tables[side]) - value(summary[side]), "rest": [x for x in rest if x["value"]]}
    return out


def difference(ret: GstReturn) -> Decimal:
    """Taxable value of the return that the summary does not have (negative: that it has too much)."""
    return sum((x["difference"] for x in compare(ret).values()), ZERO)


def said_difference(ret: GstReturn) -> list[str]:
    """One sentence for each block that does not equal its tables. Too much in one and as much too little in the other is
    said too, and so is one rate instead of another."""
    out = []
    for side, x in compare(ret).items():
        rest, of = x["difference"], f"{NAMES[side]}: " if side else ""
        if rest:
            out.append(f"{of}Rs {rules.rupees(abs(rest))} of the taxable value is {'missing in it' if rest > 0 else 'too much in it'}.")
        elif x["rest"]:
            out.append(f"{of}the total is right, but not the rates: {', '.join(_at_rate(r) for r in x['rest'])}.")
    return out


def _at_rate(r: dict) -> str:
    return f"at {r['gst_rate'].normalize():f}% Rs {rules.rupees(abs(r['value']))} {'is missing' if r['value'] > 0 else 'too much'}"


@transaction.atomic
def add_rest(ret: GstReturn, side: str, rate, item_id, quantity) -> tuple[GstHsn, list[str]]:
    """What the tables have at one rate and the summary has not, entered as sales of one of the goods or services of the
    master. Sales to consumers are entered as totals, without goods: this says what was sold."""
    from . import entries
    ret.hold_open()
    if side not in sides(ret):
        raise BusinessRuleError("This block is not in the summary of this period.")
    rate = entries._number(rate, "Tax Rate")
    rest = next((x for x in compare(ret)[side]["rest"] if x["gst_rate"] == rate), None)
    if rest is None or rest["value"] < 0:
        raise BusinessRuleError(f"{NAMES[side]}: nothing is missing at {rate.normalize():f}%.", code="nothing")
    item = entries._item(ret, item_id)
    if item is None:
        raise BusinessRuleError("Choose the goods or the service that was sold.")
    amount = entries._number(quantity, "Total Quantity")
    key = {"supplied_to": side, "hsn_code": item.hsn_code, "uqc": "" if item.is_service else item.uqc, "gst_rate": rate}
    row = GstHsn.objects.filter(ret=ret, **key).first()
    of = lambda name: getattr(row, name) if row else ZERO  # noqa: E731
    data = {"quantity": of("quantity") + amount, "taxable_value": of("taxable_value") + rest["value"], **{h: of(h) + rest[h] for h in sums.HEADS}}
    row, warnings = entries.save_row(ret, GstHsn.TABLE, data if row else {**key, "description": item.description, **data}, row)
    if not row.is_service and not amount:
        warnings.append(f"{item.description}: the quantity of what was added is missing. Type it in the row.")
    return row, warnings


# ---------------------------------------------------------------- "HSN status"

def _wrong(line: dict, need: Needed, units: set[str]) -> list[str]:
    """What is wrong with one line of the summary. Nothing: it is valid."""
    code, wrong = line["hsn_code"], []
    listed = hsn_list.warning(code)
    if listed:
        wrong.append(listed)
    if len(code) < need.digits and line["supplied_to"] != "INW":
        wrong.append(f"{need.digits} digits are needed. {need.why}")
    if code.startswith(hsn_list.SERVICES) != bool(line.get("is_service")):
        wrong.append("It is the code of a service, but the line is for goods." if code.startswith(hsn_list.SERVICES) else "It is a code for goods, but the line is for a service.")
    elif not line.get("is_service") and line["uqc"] not in units:
        wrong.append("The unit of measurement is missing.")
    return wrong


def status(ret: GstReturn, lines: list[dict]) -> list[list[str]]:
    """For each line what is wrong with it."""
    need, units = digits_needed(ret), once("units", lambda: set(GstUnit.objects.values_list("code", flat=True)))
    return [_wrong(x, need, units) for x in lines]


def _lines(ret: GstReturn) -> list[dict]:
    """Every line of the summary, from the invoices and typed."""
    given = from_invoices(ret)[0] if ret.form in sums.FORM_OF_SALES else []
    names = ("supplied_to", "hsn_code", "uqc", "gst_rate", "is_service", "taxable_value")
    return [*({**{n: x[n] for n in names}, "origin": GIVEN, "row": None} for x in given), *({**{n: getattr(r, n) for n in names}, "origin": TYPED, "row": r} for r in _typed(ret))]


GIVEN, TYPED = "From the invoices", "Entered here"


def invalid(ret: GstReturn) -> list[dict]:
    """The lines that stop the return from being uploaded: {side, code, origin, row, wrong}."""
    lines = _lines(ret)
    return [{"side": x["supplied_to"], "code": x["hsn_code"], "gst_rate": x["gst_rate"], "origin": x["origin"], "row": x["row"], "wrong": wrong} for x, wrong in zip(lines, status(ret, lines), strict=True) if wrong]


def check(ret: GstReturn) -> dict:
    """"Validate HSN": every code of the summary, what is wrong with it, and what the summary lacks against the invoices."""
    need, named = digits_needed(ret), dict(GstHsn._meta.get_field("supplied_to").choices)
    of_sales = ret.form in sums.FORM_OF_SALES
    without = from_invoices(ret)[1] if of_sales else 0
    lines = _lines(ret)
    rows = [{"origin": x["origin"], "code": x["hsn_code"], "said": hsn_list.said(x["hsn_code"]), "supplied_to": named.get(x["supplied_to"], ""), "gst_rate": x["gst_rate"], "taxable_value": x["taxable_value"], "wrong": wrong}
            for x, wrong in zip(lines, status(ret, lines), strict=True)]
    also = [f"{x} That is against the other tables of this return." for x in said_difference(ret)] if of_sales else []
    if without:
        also.append(f"{without} line{'s' if without != 1 else ''} of invoices {'have' if without != 1 else 'has'} no goods or service from the list, so {'they are' if without != 1 else 'it is'} not in the summary by {'themselves' if without != 1 else 'itself'}.")
    if not need.known and need.why:
        also.append(f"Digits: {need.why}")
    bad = sum(bool(r["wrong"]) for r in rows)
    return {"rows": rows, "also": also, "wrong": bad, "ok": not bad and not (of_sales and said_difference(ret)),
            "said": "There is no HSN code in the summary yet." if not rows else "Every HSN code is right." if not bad else f"{bad} of {len(rows)} codes {'needs' if bad == 1 else 'need'} a look."}
