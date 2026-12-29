"""
The home page of a GSTIN: who the taxpayer is, monthly or quarterly returns, which forms there are, and the lists the
returns are entered from. It only shows; what is changed here goes the ways that are there already (the type and the scheme
of the GSTIN, the client, the lists).
"""
from __future__ import annotations

import datetime as dt

from django.utils import timezone

from . import lists, registrations, screens
from .models import COMPOSITION, COMPOSITION_CATEGORIES, FORM_NAMES, MONTHLY, QRMP, REGULAR, RETURN, GstCustomer, GstItem, GstRegistration, GstReturn, GstSupplier
from .periods import QUARTER, YEAR, Period
from .reading import reading

ORDER = ("GSTR1", "IFF", "GSTR1A", "GSTR3B", "GSTR2B", "GSTR2A", "CMP08", "GSTR4", "GSTR4A", "GSTR9", "GSTR9C")
BY_THE_PORTAL = "Made by the portal, not filed"
LISTS = (("items", "Goods/Services List", GstItem), ("customers", "Customer List", GstCustomer), ("suppliers", "Supplier List", GstSupplier))
QUARTERLY = "GSTR-1, 3B - Quarterly Return & Monthly Payment"


def home(reg: GstRegistration, fy: str = "") -> dict:
    with reading():
        return _home(reg, fy)


def _home(reg, fy) -> dict:
    years = screens.years(reg)
    fy = fy if fy in years else years[0]
    year, today = Period.year(fy), timezone.localdate()
    day = max(min(d for d in (today, year.end, reg.valid_to) if d), year.start, reg.valid_from)  # today, or the last day of the year that is looked at
    span, scheme, client = reg.type_on(day), reg.scheme_on(day), reg.client
    regular = span is not None and span.tax_payer_type == REGULAR
    return {"registration": {"id": reg.id, "gstin": reg.gstin, "trade_name": reg.trade_name, "status": reg.get_status_display(), "others": [{"id": r.id, "gstin": r.gstin} for r in client.gst_registrations.exclude(pk=reg.pk)]},
            "types": lists.options(lists.TAX_PAYER, year.start, year.end), "type": _type(span, year), "category": span.composition_category if span else "", "all_years": _years(years),
            "client": {"id": client.id, "name": client.name, "mobile": client.mobile}, "fy": fy, "years": years, "on": day, "kind": span.get_tax_payer_type_display() if span else "", "categories": [{"value": v, "label": said} for v, said in COMPOSITION_CATEGORIES],
            "quarterly": _quarterly(reg, year, day, scheme) if regular else None, "forms": _forms(reg, year, today, span),
            "lists": [{"kind": kind, "label": label, "count": model.objects.filter(client=client).count()} for kind, label, model in LISTS]}


def _type(span, year: Period) -> str:
    """The entry of the list that says what the taxpayer is. For some years a supplier of services has one of its own."""
    if span is None:
        return ""
    own = f"{span.tax_payer_type}:{span.composition_category}"
    return own if lists.has(lists.TAX_PAYER, own, year.start) else span.tax_payer_type


def _years(there: list[str]) -> list[dict]:
    """Every year of GST, the newest first. One the GSTIN has no returns in cannot be opened."""
    first, last = lists.EVER, max(timezone.localdate(), Period.year(there[0]).start)
    return [{"value": (fy := p.financial_year), "label": f"{p.start.year}-{p.end.year}", "off": fy not in there} for p in Period.each(YEAR, first, last)][::-1]


def _quarterly(reg, year: Period, day: dt.date, scheme) -> dict:
    """The tick-box, and the quarters from which it can be changed: the portal takes a choice for whole quarters only."""
    on = scheme is not None and scheme.scheme == QRMP
    since = [max(q.start, reg.valid_from) for q in Period.each(QUARTER, year.start, year.end) if q.end >= reg.valid_from and (reg.valid_to is None or q.start <= reg.valid_to)]
    later = reg.schemes.order_by("-valid_from").first()
    since = [d for d in since if later is None or d >= later.valid_from]  # an entry in between would cut a later one short
    can, why = registrations.may_use_qrmp(reg, day)
    starts = {str(q.start.month): max(q.start, reg.valid_from) for q in Period.each(QUARTER, year.start, year.end)}
    held = next((v for v, d in starts.items() if on and scheme.valid_from and d >= scheme.valid_from), "")
    spans = [{**o, "from": starts[o["value"]] if starts.get(o["value"]) in since else None} for o in lists.options(lists.QUARTERLY)]
    return {"label": QUARTERLY, "spans": spans, "span": held, "on": on, "values": {"yes": QRMP, "no": MONTHLY}, "since": scheme.valid_from if scheme else None, "from": [{"value": d, "label": f"{d:%d-%m-%Y}"} for d in since], "allowed": can, "why": why,
            "current": max((d for d in since if d <= day), default=since[0] if since else None)}


def _forms(reg, year: Period, today: dt.date, span) -> list[dict]:
    """Which forms this taxpayer has in the year, and how many of those that are due by now are filed."""
    due: dict[str, list] = {}
    for d in registrations.dues(reg, year.start, year.end):
        due.setdefault(d.form, []).append(d)
    filed = dict.fromkeys(due, 0)
    for form in GstReturn.objects.filter(registration=reg, period_start__gte=year.start, period_end__lte=year.end, filed_on__isnull=False).values_list("form", flat=True):
        filed[form] = filed.get(form, 0) + 1
    there = set(due) | ({"GSTR2A"} if span and span.tax_payer_type == REGULAR else {"GSTR4A"} if span and span.tax_payer_type == COMPOSITION else set())
    out = []
    for form in (f for f in ORDER if f in there):
        mine = [d for d in due.get(form, []) if d.kind == RETURN]
        over = [d for d in mine if d.period.end < today and not d.optional and d.needed is not False]
        out.append({"form": form, "name": FORM_NAMES[form], "note": BY_THE_PORTAL if not mine else "Optional" if all(d.optional for d in mine) else "", "filed": filed.get(form, 0), "due": len(over)})
    return out
