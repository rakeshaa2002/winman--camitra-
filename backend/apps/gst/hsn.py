"""
The HSN summary. What was sold with goods or a service from the master adds up by itself; the rest is entered by hand.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from . import rules, sums
from .entries import TO_REGISTERED  # exports and sales to consumers are in the other half of the summary
from .models import GstExemptSupply, GstHsn, GstItem, GstReturn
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
        line = found["B2B" if p.table in TO_REGISTERED else "B2C", item.hsn_code, item.uqc, p.rate] if apart else found["", item.hsn_code, item.uqc, p.rate]
        line.setdefault("description", item.description)
        line.setdefault("is_service", item.is_service)
        for name in ("quantity", *sums.VALUES):
            line[name] += getattr(p, name)
    return [{"supplied_to": to, "hsn_code": code, "uqc": unit, "gst_rate": rate, **of, "taxable_value": of["value"]} for (to, code, unit, rate), of in sorted(found.items(), key=lambda x: (x[0][0], x[0][1], x[0][3]))], without


def difference(ret: GstReturn) -> Decimal:
    """Taxable value of the return that the summary does not have (negative: that it has too much)."""
    supplied = sum((p.value for p in sums.parts(ret) if p.table != "ADV"), ZERO) + sum((r.nil_rated + r.exempted + r.non_gst for r in GstExemptSupply.objects.filter(ret=ret)), ZERO)
    return supplied - sum((x["value"] for x in from_invoices(ret)[0]), ZERO) - sum(GstHsn.objects.filter(ret=ret).values_list("taxable_value", flat=True), ZERO)
