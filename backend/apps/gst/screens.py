"""
The return screen of one GSTIN for one period: which forms there are, what is in them, what is still open.

Which forms exist comes from what the taxpayer was then (registrations.dues), never from a list here. A composition
taxpayer has a screen of their own, not a shorter GSTR-1. Under QRMP the first two months of a quarter can be opened and
filled, but have nothing to file: the return is that of the quarter, and the month has a payment.

Looking at a screen changes nothing. A return is made when it is opened to work in it.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

from . import amend, annual, annual_screen, compare, drift, einvoice, entries, figures, forms, grid, history, hsn, lifecycle, recon_screen, reconcile, registrations, rules, settings, sums, validate
from .adapters import adapter
from .intake import fetching, service as intake
from .models import (COMPOSITION, DELETING, EDITED, FORM_NAMES, NOT_SENT, PAYMENT, QRMP, REGULAR, STATEMENT, GstExport, GstFigure, GstInvoice, GstInwardDocument, GstLargeSale, GstNote, GstNoteUnregistered, GstPayment, GstRegistration, GstReturn, GstTypeSpan,
                     PortalRow)
from .periods import MONTH, QUARTER, YEAR, Period
from .reading import reading
from .sums import HEADS, VALUES, ZERO

ONE_DAY = dt.timedelta(days=1)
ORDER = ("IFF", "GSTR1", "GSTR1A", "GSTR2B", "GSTR3B", "CMP08", "GSTR4", "GSTR9", "GSTR9C")
LATER = {"GSTR2B": "Made by the portal once a month out of what the suppliers filed until then. Matched with the purchases in the books, it gives the input credit of GSTR-3B.", "GSTR4A": "Made by the portal."}
CORRECTION = "Optional. It corrects GSTR-1 of the same period, once, before GSTR-3B is filed: what was left out is entered as new, what was wrong is restated as an amendment. The GSTIN of a customer cannot be changed in it."
IFF_NOTE = "Optional. It exists so that registered customers can claim their input credit without waiting for the quarter, so it has only sales and notes to them. Sales to consumers go into the return of the quarter."


# ---------------------------------------------------------------- the periods of a year

def years(reg: GstRegistration) -> list[str]:
    last = min(d for d in (timezone.localdate(), reg.valid_to) if d)
    return [p.financial_year for p in Period.each(YEAR, reg.valid_from, max(last, reg.valid_from))][::-1]


def kind_on(reg, day) -> str:
    span = reg.type_on(day)
    return span.tax_payer_type if span else ""


def navigator(reg: GstRegistration, fy: str) -> list[dict]:
    """The months of a regular taxpayer, the quarters of a composition taxpayer, and the year, by what they were at the time."""
    year, out = Period.year(fy), []
    for month in Period.each(MONTH, year.start, year.end):
        first, last = max(month.start, reg.valid_from), min(d for d in (month.end, reg.valid_to) if d)
        if first > last:
            continue
        kind = kind_on(reg, last)
        period = Period.containing(QUARTER, month.start) if kind == COMPOSITION else month
        if out and out[-1]["period"] == period:
            continue
        scheme = reg.scheme_on(last)
        quarterly = kind == REGULAR and scheme is not None and scheme.scheme == QRMP
        out.append({"period": period, "on": period.end, "type": period.type, "label": forms.in_quarter(period) if period.type == QUARTER else f"{month.end:%b}", "kind": kind, "quarterly": quarterly, "return_here": not quarterly or month.month_in_quarter == 3})
    if out:
        out.append({"period": year, "on": year.end, "type": YEAR, "label": "Annual", "kind": out[-1]["kind"], "quarterly": False, "return_here": True})
    return out


# ---------------------------------------------------------------- one form on the screen

def _find(reg, d) -> GstReturn | None:
    return reg.returns.filter(form=d.form, period_start=d.period.start, period_end=d.period.end).first()


def _why_not_sent(reg, form, ret) -> str:
    held = settings.transport_for(reg, form, ret)
    return adapter(held.transport).why_not() or "Sending returns comes in a later stage."


def _actions(reg, d, ret, in_quarter_month: bool, at: dict | None = None) -> list[dict]:
    if in_quarter_month or d.form == "GSTR1A" and ret is None:
        return []
    filed = ret is not None and ret.filed_on is not None
    today = timezone.localdate()
    if d.form in lifecycle.FORMS:  # one button, and its label is the step the return is at
        at = at or lifecycle.next_step(ret or GstReturn(registration=reg, form=d.form, period_type=d.period.type, period_start=d.period.start, period_end=d.period.end))
        out = [{"code": "step", "step": at["code"], "label": at["label"], "enabled": at["enabled"], "why": at["why"], "hint": at["hint"], "needs_reviewer": at.get("needs_reviewer", False), "request": at.get("request"), "kept": at.get("kept")}]
        return [*out, {"code": "unfile", "label": "Not filed after all", "enabled": True, "why": ""}] if filed else out
    out = [{"code": "upload", "label": "Upload to the portal", "enabled": False, "why": _why_not_sent(reg, d.form, ret)}] if not filed else []
    if filed:
        out.append({"code": "unfile", "label": "Not filed after all", "enabled": True, "why": ""})
    else:
        out.append({"code": "file", "label": "Record as filed", "enabled": d.period.end < today, "why": "" if d.period.end < today else f"The period runs until {d.period.end:%d-%m-%Y}."})
    return out


def _schedules(ret: GstReturn | None, form: str, period: Period, month: Period | None, selection) -> list[dict]:
    amounts = sums.by_schedule(ret, month) if ret else {}
    out = []
    keys = [*(k for k, _, _ in forms.FIXED.get(form, [])), *(s.key for s in forms.OF_FORM.get(form, []))]
    for key in dict.fromkeys(keys):
        if key in forms.AMEND_TICKS:
            continue
        fixed = next((x for x in forms.FIXED.get(form, []) if x[0] == key), None)
        held = amounts.get(key)
        line = {"key": key, "label": forms.label(form, key, period), "ref": fixed[2] if fixed else forms.schedule(form, key).ref, "kind": "form" if fixed and key != "IST" else "grid", "count": held["count"] if held else 0,
                **{v: held[v] if held else None for v in VALUES}, "shown": form not in grid_forms() or key in selection}
        if ret and line["kind"] == "form":
            line.update(_of_form(ret, key))
        if ret and key == "IST":
            rows = figures.inter_state(ret)
            rows = list(PortalRow.tables()["IST"].objects.filter(ret=ret).values("taxable_value", "igst")) if rows is None else rows
            line.update(count=len(rows), value=sum((r["taxable_value"] for r in rows), ZERO), igst=sum((r["igst"] for r in rows), ZERO))
        out.append(line)
    return out


def grid_forms():
    return ("GSTR1", "IFF", "GSTR1A")


def _of_form(ret: GstReturn, key: str) -> dict:
    """Totals of a form with fixed rows, for its line on the screen."""
    sheet = figures.Sheet(ret)
    if key == "OUT":
        held = figures.outward_values(sheet, figures._from_sales(ret))
        return {v: sum((of[v] for of in held.values()), ZERO) for v in VALUES}
    if key == "ITC":
        return figures.itc_net(sheet)
    if key == "SET":
        n = figures.set_off(sheet)
        return {**n["needed"], "note": "Cash needed" + (f", with interest of Rs {rules.rupees(sum(n['interest'].values()))}" if any(n["interest"].values()) else "")}
    if key == "CMP":
        n = figures.cmp08_values(sheet)
        return {"value": sum(n["out"].values()), **n["total"], "note": "Nil statement" if ret.nil else ""}
    if key == "EXI":
        return {"value": sum((v for k, v in sheet.typed.items() if k.startswith("5(")), ZERO)}
    return {}


def _form(reg, d, month: Period | None, statement=False) -> dict:
    """month: the form belongs to a quarter and is looked at from one of its first two months."""
    ret = None if statement else _find(reg, d)
    selection = grid.chosen(ret) if ret else grid.picked(d.form, registrations.selection_before(reg, d.form, d.period))
    out = {"form": d.form, "name": FORM_NAMES[d.form], "label": forms.label(d.form, "", d.period) if not statement and d.form not in LATER else FORM_NAMES[d.form], "kind": d.kind, "return": ret.id if ret else None, "period": d.period.label, "on": d.period.end,
           "due_date": d.due_date, "optional": d.optional, "needed": d.needed, "note": d.note, "filed_on": ret.filed_on if ret else None, "arn": ret.arn if ret else "", "lock": ret.lock() if ret else None, "schedules": [], "notes": [], "actions": [], "total": None}
    filed_already = ret is not None and ret.filed_on is not None
    out["imports"] = intake.offers(reg, d.form, d.period) if not filed_already else []
    out["not_connected"] = fetching.why_not(reg, d.form) if any(o["origin"] == "PORTAL" for o in out["imports"]) else ""
    out["excel"] = d.form in ("GSTR1", "IFF", "GSTR4")
    if d.form in LATER:
        out["notes"].append(LATER[d.form])
        if d.form in ("GSTR2B", "GSTR2A"):
            out["documents"] = {"source": d.form, "on": d.period.end, "count": GstInwardDocument.objects.filter(registration=reg, source=d.form, period_start=d.period.start, period_end=d.period.end).count()}
        if d.form == "GSTR2B":
            out["reconcile"] = recon_screen.summary(reg, d.period)
        return out
    if d.form in annual.FORMS:
        out["filing"] = lifecycle.brief(ret) if ret else None
        out["actions"] = _actions(reg, d, ret, False, out["filing"]["next"] if out["filing"] else None) if ret or d.form == "GSTR9" else []
        return annual_screen.form_on_screen(reg, d, ret, out)
    if month:
        out["notes"].append(f"Enter the sales of {month.end:%B} now, or all of them in {d.period.end:%B}: it is one return, {FORM_NAMES[d.form]} for {d.period.label}, entered against {d.period.entered_against}. Nothing is filed for {month.end:%B}.")
    out["schedules"] = _schedules(ret, d.form, d.period, month, selection)
    if d.form in lifecycle.FORMS:
        out["filing"] = lifecycle.brief(ret) if ret else None
    out["actions"] = _actions(reg, d, ret, bool(month), out["filing"]["next"] if out.get("filing") else None)
    if d.form in grid_forms():
        amended = amend.count(ret) if ret else {}
        ticks = [{"key": s.key, "label": s.label, "ref": s.ref, "count": amended.get(s.key, 0), "group": forms.amending(d.form)} for s in forms.OF_FORM[d.form] if s.key in forms.AMEND_TICKS]
        out["choice"] = [{**{k: s[k] for k in ("key", "label", "ref")}, "on": s["key"] in selection, "has_data": s["count"] > 0, "group": s.get("group", "")} for s in [*ticks, *out["schedules"]]] if d.form != "GSTR1A" or ret else []
        sold = [s for s in out["schedules"] if s["key"] not in ("HSN", "DOC") and s["value"] is not None]
        out["total"] = {v: sum((s[v] or ZERO for s in sold), ZERO) for v in VALUES} if sold else None
    if d.form == "GSTR1A":
        out["notes"].append(CORRECTION)
        if ret is None:
            why = GstReturn(registration=reg, form=d.form, period_type=d.period.type, period_start=d.period.start, period_end=d.period.end).shut()
            out["start"] = {"can": not why, "why": why}
    out["removable"] = bool(ret and d.optional and _is_empty(ret))
    if d.form == "IFF":
        out["notes"].append(IFF_NOTE)
        if ret and not ret.filed_on:
            out["actions"].insert(0, {"code": "move", "label": f"Move everything into {FORM_NAMES['GSTR1']} of the quarter", "enabled": _movable(ret), "why": "There is nothing to move."})
    if d.form == "GSTR1" and month and not (ret and ret.filed_on):
        out["actions"].append({"code": "move", "label": f"Move the sales of {month.end:%B} to registered customers into IFF", "enabled": bool(ret and _movable(ret, month)), "why": "There are no such sales yet."})
    if d.form == "GSTR3B":
        out["compared"] = compare.warning(ret) if ret and not ret.filed_on else []
        why = figures.why_no_autofill(ret or GstReturn(registration=reg, form=d.form, period_type=d.period.type, period_start=d.period.start, period_end=d.period.end))
        out["autofill"] = {"label": " ".join(x for x in ("Auto-fill values based on GSTR-1 data?", figures.autofill_note(ret or GstReturn(registration=reg, period_start=d.period.start, period_end=d.period.end))) if x), "on": bool(ret and ret.autofill), "available": not why, "why": why}
    return out


def _is_empty(ret: GstReturn) -> bool:
    return not (ret.filed_on or ret.requests.exists() or ret.figures.exists() or ret.cells.exists() or ret.challans.exists() or ret.texts.exists() or ret.year_adjustments.exists() or ret.year_decisions.exists() or ret.signatories.exists() or ret.supporting.exists() or any(m.objects.filter(ret=ret).exists() for m in PortalRow.tables().values()))


def _amount_columns(forms_: list, held: dict) -> list[dict]:
    """The amount columns of the screen, without those the settings say are not needed, unless there is a figure in one."""
    seen = [x for f in forms_ for x in [*f["schedules"], f["total"] or {}]]
    needs = {"igst": "show_igst", "cess": "show_cess"}
    return [{"name": v, "label": figures.NAMES[v]} for v in VALUES if v not in needs or held[needs[v]].value == "yes" or any(x.get(v) for x in seen)]


def _movable(ret: GstReturn, month: Period | None = None) -> bool:
    return any(model.objects.filter(ret=ret, portal_state=NOT_SENT, **({"doc_date__range": (month.start, month.end)} if month else {})).exists() for model in (GstInvoice, GstNote))


# ---------------------------------------------------------------- the screen

def screen(reg: GstRegistration, day: dt.date, type_: str = "") -> dict:
    with reading():
        return _screen(reg, day, type_)


def _screen(reg, day, type_) -> dict:
    day = min(max(day, reg.valid_from), reg.valid_to or day)
    fy = Period.containing(YEAR, day).financial_year
    nav = navigator(reg, fy)
    there = [n for n in nav if n["period"].holds(day)]
    # in a quarter in which the taxpayer left the scheme there are both, its statement and the returns of the months after
    at = next((n for n in there if n["type"] == type_), None) or next((n for n in there if n["kind"] == kind_on(reg, day)), None) or (there[0] if there else None)
    held = settings.shown(reg.firm_id, reg.client_id)
    span, scheme = reg.type_on(day), reg.scheme_on(day)
    out = {"registration": {"id": reg.id, "gstin": reg.gstin, "trade_name": reg.trade_name, "client": reg.client_id, "client_name": reg.client.name, "state": rules.state(reg.state_code, day).name, "status": reg.get_status_display(),
                            "einvoice_from": reg.einvoice_from, "others": [{"id": r.id, "gstin": r.gstin} for r in reg.client.gst_registrations.exclude(pk=reg.pk)]},
           "fy": fy, "years": years(reg), "inward": [], "waiting_imports": [intake.head(i) for i in reg.imports.filter(status__in=("waiting", "columns", "parsed", "refused")).select_related("registration", "client", "created_by")[:20]], "settings": settings.shown_json(held), "forms": [], "issues": [], "message": "", "surface": "NONE", "kind": span.get_tax_payer_type_display() if span else "",
           "scheme": scheme.get_scheme_display() if scheme and span and span.tax_payer_type == REGULAR else "",
           "nav": [{**{k: v for k, v in n.items() if k != "period"}, "selected": n is at} for n in nav], "columns": []}
    if at is None:
        return {**out, "message": f"{reg.gstin} was not registered then."}
    period = at["period"]
    out.update(period=period.label, on=period.end, type=period.type)
    due = [d for d in registrations.dues(reg, period.start, period.end) if d.period == period]
    if at["kind"] == COMPOSITION:
        out = _composition(reg, out, period, at)
        return {**out, "columns": _amount_columns(out["forms"], held)}
    if at["kind"] != REGULAR:
        return {**out, "message": f"Returns of this type of taxpayer ({out['kind'] or 'not entered'}) are not in this software yet."}
    out["surface"] = "ANNUAL" if period.type == YEAR else "REGULAR"
    first_months = at["quarterly"] and not at["return_here"]
    quarter = Period.containing(QUARTER, period.start)
    found = [(d, None) for d in due]
    if at["quarterly"]:  # the return of the quarter: in its last month as such, before that to be filled in part
        of_quarter = [d for d in registrations.dues(reg, quarter.start, quarter.end) if d.period == quarter]
        found += [(d, period if first_months else None) for d in of_quarter if not first_months or d.form == "GSTR1"]
    out["forms"] = [_form(reg, d, month, d.kind == STATEMENT) for d, month in sorted((x for x in found if x[0].form in ORDER), key=lambda x: ORDER.index(x[0].form))]
    if first_months:
        out["message"] = (f"Under QRMP {period.end:%B} has no return. The schedules can be filled now or in {quarter.end:%B}; the return of the quarter, {quarter.label}, is entered against {quarter.entered_against}. "
                          f"What {period.end:%B} has is a payment, PMT-06.")
        out["payment"] = _payment(reg, period, next((d for d in due if d.kind == PAYMENT), None))
        out["return_on"] = quarter.end
    elif at["quarterly"]:
        out["message"] = f"QRMP: this is the return of the whole quarter, {quarter.label}."
    for f in out["forms"]:
        ret = GstReturn.objects.select_related("registration").get(pk=f["return"]) if f["return"] else None
        out["issues"] += [{**i, "form": f["form"], "return": f["return"]} for i in issues(ret, f)] if ret else []
    out["columns"] = _amount_columns(out["forms"], held)
    out["inward"] = intake.inward(reg, period) if period.type in (MONTH, YEAR) else []
    return out


def _payment(reg, month: Period, d) -> dict:
    row = reg.payments.filter(period_start=month.start, period_end=month.end).first()
    return {"label": "e-Payment (PMT-06)", "due_date": d.due_date if d else None, "paid_on": row.paid_on if row else None, "amount": row.amount if row else None, "method": row.get_method_display() if row else "", "challan_no": row.challan_no if row else "", "on": month.end}


def _composition(reg, out: dict, period: Period, at: dict) -> dict:
    """Four rows: opting out, the quarterly statement with its four quarters, and what is open. The year has GSTR-4."""
    year = Period.containing(YEAR, period.start)
    if period.type == YEAR:
        out["surface"] = "ANNUAL"
        out["forms"] = [_form(reg, d, None, d.kind == STATEMENT) for d in registrations.dues(reg, year.start, year.end) if d.period == year and d.form in ORDER]
        return out
    out["surface"] = "COMPOSITION"
    everything = [d for d in registrations.dues(reg, year.start, year.end) if d.form == "CMP08"]
    out["forms"] = [{**_form(reg, d, None), "selected": d.period == period} for d in everything]
    left = opted_out(reg, period.start)
    left = left if left and left.valid_from <= period.end + ONE_DAY else None  # a later quarter's is not of this one
    scheme = reg.type_on(left.valid_from - ONE_DAY if left else at["on"])
    out["opt_out"] = {"label": "Opt out of composition scheme in the current tax period?", "on": left is not None, "from": left.valid_from if left else None,
                      "earliest": max(period.start, scheme.valid_from + ONE_DAY) if scheme else period.start,  # its first day as a composition taxpayer stays one
                      "latest": period.end, "period": period.label}
    cap = history.composition_service_cap(reg, year.financial_year)
    services = GstFigure.objects.filter(ret__registration=reg, ret__form="CMP08", ret__period_start__gte=year.start, ret__period_end__lte=year.end, key="services.value")
    used = sum((f.value for f in services), ZERO)
    out["service_cap"] = {**cap, "used": used}
    if cap["cap"] is not None and used > cap["cap"]:
        out["issues"].append({"level": "warning", "form": "CMP08", "return": None, "text": f"Services supplied in FY {year.financial_year} so far: Rs {rules.rupees(used)}. A composition taxpayer may supply services up to Rs {rules.rupees(cap['cap'])} in the year. {cap['why']} "
                                                                                          "Above the limit the scheme is lost (second proviso to s.10(1))."})
    for f in out["forms"]:
        ret = GstReturn.objects.select_related("registration").get(pk=f["return"]) if f["return"] else None
        out["issues"] += [{**i, "form": "CMP08", "return": f["return"]} for i in issues(ret, f)] if ret else []
        if not (ret and ret.filed_on) and f["due_date"] and f["due_date"] < timezone.localdate():
            out["issues"].append({"level": "warning", "form": "CMP08", "return": f["return"], "text": f"{f['period']}: CMP-08 was due on {f['due_date']:%d-%m-%Y} and is not recorded as filed."})
    out["footnotes"] = ["CMP-08 is a statement of the tax for the quarter. Sales are entered as totals for each rate, without customers.", "The tax is paid in cash: a composition taxpayer has no input credit.", cap["why"]]
    return out


# ---------------------------------------------------------------- what should be looked at

def _said(level: str, text: str, schedule: str = "") -> dict:
    return {"level": level, "text": text, "schedule": schedule}


def twice_in_the_year(ret: GstReturn) -> list[str]:
    """Numbers of this return that another invoice (or note) of the GSTIN has too, in the same financial year."""
    out = []
    for group in ((GstInvoice, GstLargeSale, GstExport), (GstNote, GstNoteUnregistered)):
        seen, mine = Counter(), set()
        for model in group:
            for r, no, day in model.objects.filter(ret__registration=ret.registration_id).exclude(original_no=F("doc_no")).values_list("ret_id", "doc_no", "doc_date"):  # a filed document and its amendment are one
                key = (no, Period.containing(YEAR, day).start)
                seen[key] += 1
                if r == ret.id:
                    mine.add(key)
        out += sorted({no for no, y in mine if seen[no, y] > 1})
    return out


def issues(ret: GstReturn, shown_form: dict) -> list[dict]:
    if ret.filed_on:
        return []
    out = {"GSTR1": _of_sales, "IFF": _of_sales, "GSTR1A": _of_sales, "GSTR3B": _of_summary, "CMP08": _of_statement, "GSTR9": annual_screen.issues, "GSTR9C": annual_screen.issues}.get(ret.form, lambda r: [])(ret)
    out = [*_of_portal(ret), *out]
    refused = [r for model in PortalRow.tables().values() for r in model.objects.filter(ret=ret).exclude(portal_error="")]
    return [*(_said("error", f"The portal did not take {r.key_text}: {r.portal_error}") for r in refused), *out]


def _of_portal(ret) -> list[dict]:
    out = []
    if einvoice.to_fetch(ret):
        out.append(_said("warning", "This GSTIN is under e-invoicing, and what the portal holds for this period has not been fetched. The portal enters invoices with an IRN by itself: fetch first, then enter only what is missing."))
    changed = len(entries.rows(ret, EDITED, DELETING))
    if changed:
        out.append({**_said("warning", f"{changed} row{'s were' if changed != 1 else ' was'} changed here after {'they were' if changed != 1 else 'it was'} sent to the portal."), "drift": True})
    lost = drift.lost_numbers(ret)
    if lost:
        out.append({**_said("warning", f"The portal took the IRN off {', '.join(x['name'].split(' / ')[0] for x in lost[:6])}{' and more' if len(lost) > 6 else ''}."), "drift": True})
    if ret.portal_note:
        out.append(_said("note", f"Portal: {ret.portal_note}"))
    return out


def _of_sales(ret) -> list[dict]:
    out = []
    double = twice_in_the_year(ret)
    if double:
        out.append(_said("warning", f"Used twice in the financial year: {', '.join(double[:8])}{' and more' if len(double) > 8 else ''}. The portal takes a number only once."))
    if ret.form in ("IFF", "GSTR1A"):  # neither has to be complete: they carry part of the sales
        return out
    held = sums.by_schedule(ret)
    sold = [k for k in held if k not in ("HSN", "DOC", "ADV")]
    if sold:
        lines, without = hsn.from_invoices(ret)
        rest, need = hsn.difference(ret), hsn.digits_needed(ret)
        if rest:
            out.append(_said("warning", f"HSN-wise summary: Rs {rules.rupees(abs(rest))} of the taxable value is {'missing in it' if rest > 0 else 'too much in it'}." + (f" {without} line{'s' if without != 1 else ''} of invoices {'have' if without != 1 else 'has'} no goods or service from the master." if without else ""), "HSN"))
        short = sorted({x["hsn_code"] for x in lines if x["supplied_to"] != "B2C" and len(x["hsn_code"]) < need.digits})
        if short:
            out.append(_said("warning", f"HSN {', '.join(short)}: {need.digits} digits are needed. {need.why}", "HSN"))
        elif not need.known:
            out.append(_said("note", f"HSN digits: {need.why}", "HSN"))
        if "DOC" not in held and rules.applies("documents_needed", ret.period_end):
            out.append(_said("warning", "Documents issued: nothing is entered. The portal needs this table when there are sales.", "DOC"))
    if ret.period_type == QUARTER:
        for iff in ret.registration.returns.filter(form="IFF", period_start__gte=ret.period_start, period_end__lte=ret.period_end):
            n = sum(m.objects.filter(ret=iff).count() for m in (GstInvoice, GstNote))
            if n and iff.filed_on:
                out.append(_said("note", f"{n} document{'s' if n != 1 else ''} went with IFF for {iff.period.end:%B}. They are not entered again here."))
            elif n:
                out.append(_said("warning", f"IFF for {iff.period.end:%B} has {n} document{'s' if n != 1 else ''} but is not recorded as filed. If it was not filed, move them into this return."))
    return out


def _of_summary(ret) -> list[dict]:
    out, first = [], figures.sales_of(ret)
    sheet = figures.Sheet(ret)
    n = figures.set_off(sheet)
    if not ret.autofill and first and first.filed_on:
        out.append(_said("note", "GSTR-1 is filed. Turn on auto-fill to take the outward supplies from it.", "OUT"))
    if ret.autofill:
        given = sums.outward(figures.sales_sources(ret))
        other = [key for key in figures.FROM_SALES if any(sheet.number(f"{key}.{c}", v) != v for c, v in given[key].items())]
        if other:
            out.append(_said("warning", f"{', '.join(other)}: typed over, so different from the GSTR-1 that was filed.", "OUT"))
    for w in compare.warning(ret):
        out.append({**_said("warning", w["text"]), "compare": w["notice"]})
    given = figures.suggested_itc(ret)
    typed = [f"{key} by {', '.join(f'{figures.NAMES[h]} Rs {rules.rupees(abs(diff))}' for h, diff in off.items())}" for key, of in given.items()
             if (off := {h: sheet.number(f"{key}.{h}", of[h]) - of[h] for h in HEADS if sheet.number(f"{key}.{h}", of[h]) != of[h]})]
    if typed:
        out.append(_said("warning", f"Input credit typed over, so different from the reconciliation with GSTR-2B: {'; '.join(typed)}. Clear the figure to take that of the reconciliation.", "ITC"))
    recon = reconcile.find(ret.registration, ret.period)
    if recon and recon.completed_at is None:
        out.append(_said("note", "GSTR-2B vs Books is begun, but not completed: its result is not in this return yet.", "ITC"))
    if first is None or first.filed_on is None:
        out.append(_said("note", f"GSTR-1 {ret.period.label} is not recorded as filed. The portal takes GSTR-3B only after it."))
    over = [figures.CREDIT_OF[h] for h, v in n["left"].items() if v < 0]
    if over:
        out.append(_said("error", f"{', '.join(over)} credit: more is used than there is.", "SET"))
    if any(v < 0 for v in n["after"].values()):
        out.append(_said("error", "More credit is used than there is tax.", "SET"))
    states = sum((r["taxable_value"] for r in figures.inter_state(ret) or []), ZERO) or sum(PortalRow.tables()["IST"].objects.filter(ret=ret).values_list("taxable_value", flat=True), ZERO)
    if states > figures.outward_values(sheet, figures._from_sales(ret))["3.1(a)"]["value"]:
        out.append(_said("warning", "Inter-state supplies: more than all outward taxable supplies.", "IST"))
    if n["late"]:
        out.append(_said("warning", f"{n['late']} day{'s' if n['late'] != 1 else ''} late: interest of Rs {rules.rupees(sum(n['interest'].values()))} on the part paid in cash.", "SET"))
    if ret.period_type == QUARTER:
        paid = {p.period_start for p in figures.paid_before(ret)}
        for month in list(Period.each(MONTH, ret.period_start, ret.period_end))[:2]:
            if month.start not in paid:
                out.append(_said("note", f"PMT-06 for {month.end:%B}: no payment is recorded."))
    return out


def _of_statement(ret) -> list[dict]:
    n = figures.cmp08_values(figures.Sheet(ret))
    if ret.nil:
        return []
    rest = sum(n["total"].values()) - sum(n["paid"].values())
    return [_said("note", f"{ret.period.label}: Rs {rules.rupees(rest)} of tax and interest is not entered as paid.", "CMP")] if rest > 0 else []


# ---------------------------------------------------------------- doing something with a return

@transaction.atomic
def set_options(ret: GstReturn, data: dict) -> list[str]:
    """{schedules: [...] or null, autofill, nil, pay_on}. Returns what was not done as asked, and why."""
    said = []
    if "schedules" in data:
        ret.take()  # which tables are shown is not data of the return: what was checked stays checked
        wanted = data["schedules"]
        if wanted is not None:
            keys = grid.all_keys(ret.form)
            stray = set(wanted) - set(keys)
            if stray:
                raise BusinessRuleError(f"Not a schedule of {FORM_NAMES[ret.form]}: {', '.join(sorted(stray))}.")
            full = [k for k in sums.by_schedule(ret) if k not in wanted] + [k for k, n in amend.count(ret).items() if n and k not in wanted and k in keys]
            if full:
                said.append(f"Kept, because there are rows in it: {', '.join(forms.label(ret.form, k, ret.period) for k in full)}.")
            wanted = [k for k in keys if k in wanted or k in full]
        ret.schedules = wanted
        ret.save()
    if "autofill" in data:
        figures.set_autofill(ret, bool(data["autofill"]))
    if "optional_items" in data and ret.form in annual.FORMS:
        annual.set_optional(ret, bool(data["optional_items"]))
    if "with_9c" in data and ret.form == "GSTR9":
        ret.take()  # what follows GSTR-9 is no figure in it
        ret.with_9c = data["with_9c"] if data["with_9c"] in (True, False) else None
        ret.save()
    if "nil" in data:
        figures.set_nil(ret, bool(data["nil"]))
    if "pay_on" in data:
        ret.hold_open()
        try:
            ret.pay_on = dt.date.fromisoformat(data["pay_on"]) if data["pay_on"] else None
        except (TypeError, ValueError):
            raise BusinessRuleError("Payment on: this is not a date.") from None
        ret.save()
    return said


@transaction.atomic
def record_filed(ret: GstReturn, day: dt.date, arn: str) -> GstReturn:
    """It was filed on the portal, outside the steps here. From here on it is locked, and a filed GSTR-1 can fill GSTR-3B.
    What blocks filing blocks this too: an amendment that leaves a rate out."""
    ret = lifecycle._locked_row(ret)
    amend.refuse_incomplete(ret)
    amend.refuse_open_correction(ret)
    if ret.form in annual.FORMS:  # neither of them can be corrected once it is filed, so nothing goes round the checks
        errors = validate.findings(ret)[0]
        if errors:
            raise BusinessRuleError(f"{errors[0]['text']} {errors[0]['do']}", code="validation", details={"errors": errors})
    return lifecycle.after_filed(enter_filed(ret, day, arn))


def enter_filed(ret: GstReturn, day: dt.date, arn: str) -> GstReturn:
    """The day and the acknowledgement number, on a return that was taken for this transaction."""
    if not ret.period_end < day <= timezone.localdate():
        raise BusinessRuleError(f"Filed on: after {ret.period_end:%d-%m-%Y}, the end of the period, and not in the future.")
    if ret.form == "GSTR1A":
        _correction_filed(ret, day)
    arn = arn.strip().upper()
    if len(arn) > 20 or arn and not arn.isalnum():
        raise BusinessRuleError("Acknowledgement No.: up to 20 letters and digits.")
    if ret.form in annual.FORMS:  # the figures stay what they were on this day, whatever happens to the returns behind them
        with reading():
            ret.frozen = annual.work(ret).freeze()
    ret.filed_on, ret.arn = day, arn
    ret.save()
    if ret.form == "GSTR9":
        after = ret.registration.returns.filter(form="GSTR9C", period_start=ret.period_start, period_end=ret.period_end).first()
        if after and after.lock() is None:
            annual.take_from_gstr9(after)
    audit_event(ret, "gst_filed", f"Recorded as filed on {day:%d-%m-%Y}{', ' + arn if arn else ''}")
    return ret


def correction_opens(ret: GstReturn) -> dt.date | None:
    """From which day the portal takes the GSTR-1A of this period. None: GSTR-1 is not filed."""
    first = figures.sales_of(ret)
    return max(x for x in (first.filed_on, first.due_date) if x) if first and first.filed_on else None


def _correction_filed(ret: GstReturn, day: dt.date):
    """GSTR-1A is filed after GSTR-1 (and not before that was due), before GSTR-3B, and never empty."""
    shut = ret.shut()
    if shut:
        raise BusinessRuleError(shut, code="shut")
    opens = correction_opens(ret)
    if day < opens:
        raise BusinessRuleError(f"Filed on: not before {opens:%d-%m-%Y}. GSTR-1A opens when GSTR-1 is filed and its due date has come.")
    if not entries.rows(ret):
        raise BusinessRuleError("Nothing is entered in it. There is no nil GSTR-1A.", code="nil")


@transaction.atomic
def not_filed(ret: GstReturn, user, reason: str) -> GstReturn:
    if not getattr(user, "can_approve", False):
        raise BusinessRuleError("Only a reviewer or partner takes back that a return was filed.", status_code=403)
    if not reason.strip():
        raise BusinessRuleError("Say why: the return is open for changes again.")
    ret = GstReturn.objects.select_for_update().get(pk=ret.pk)
    if ret.filed_on is None:
        raise BusinessRuleError(f"{ret} is not recorded as filed.")
    if ret.form in ("GSTR1", "IFF"):
        user_of = ret.registration.returns.filter(form="GSTR3B", autofill=True, period_start__lte=ret.period_start, period_end__gte=ret.period_end).first()
        if user_of:
            raise BusinessRuleError(f"{user_of} takes its figures from this return. Turn off auto-fill there first.", code="used")
    if ret.form == "GSTR1":
        later = ret.registration.returns.filter(form="GSTR1A", period_start=ret.period_start, period_end=ret.period_end).first()
        if later and (later.filed_on or entries.rows(later)):
            raise BusinessRuleError(f"{later} corrects this return and {'is filed' if later.filed_on else 'has rows in it'}. {'Take back that it was filed' if later.filed_on else 'Delete what is in it'} first.", code="corrected")
    if ret.form == "GSTR9":
        later = ret.registration.returns.filter(form="GSTR9C", period_start=ret.period_start, period_end=ret.period_end).first()
        if later and (later.filed_on or later.set_off_at or later.unanswered().exists()):
            raise BusinessRuleError(f"{later} is held against this return and {'is filed' if later.filed_on else 'is on its way to the portal'}. Take that back first.", code="used")
    amended = amend.has_amendments_of(ret)
    if amended:
        raise BusinessRuleError(amended, code="amended")
    audit_event(ret, "gst_not_filed", reason.strip()[:300], field="filed_on", old=ret.filed_on)
    ret.filed_on, ret.arn, ret.completed_at, ret.frozen = None, "", None, None
    ret.save()
    if ret.form in lifecycle.FORMS:
        lifecycle.set_state(ret, lifecycle.DATA_ENTERED, "Not filed after all", validated_at=None, summary_at=None, ready_at=None, ready_by=None, ready_note="")
    return ret


@transaction.atomic
def move(ret: GstReturn, month: Period | None = None) -> dict:
    """Sales to registered customers, between IFF and the GSTR-1 of the quarter. What the portal has stays where it is."""
    reg = ret.registration
    if ret.form == "IFF":
        target, month = registrations.open_return(reg, "GSTR1", ret.period_end), None
    elif ret.form == "GSTR1" and ret.period_type == QUARTER and month and month.month_in_quarter < 3:
        target = registrations.open_return(reg, "IFF", month.end)
    else:
        raise BusinessRuleError("Only between IFF and the GSTR-1 of its quarter.")
    ret.hold_open(), target.hold_open()
    moved, stayed = 0, []
    for model in (GstInvoice, GstNote):
        rows = model.objects.filter(ret=ret, portal_state=NOT_SENT, **({"doc_date__range": (month.start, month.end)} if month else {}))
        for row in rows:
            if model.objects.filter(ret=target, **{k: getattr(row, k) for k in model.KEY}).exists():
                stayed.append(row.doc_no)
                continue
            row.ret = target
            row.save()
            moved += 1
    return {"moved": moved, "to": str(target), "stayed": stayed}


@transaction.atomic
def close(ret: GstReturn):
    """Takes away a return that was only opened: nothing is in it."""
    if not _is_empty(ret):
        raise BusinessRuleError(f"{ret} is not empty. Delete what is in it first.", code="not_empty")
    ret.gst_settings.all().delete()
    ret.kept.update(ret=None)  # the records of what was deleted from it stay with the GSTIN; their titles say which return it was
    ret.delete()


# ---------------------------------------------------------------- leaving the composition scheme

def opted_out(reg: GstRegistration, since: dt.date) -> GstTypeSpan | None:
    """The regular span that follows a composition span, if it began after the day."""
    for span in reg.type_spans.filter(tax_payer_type=REGULAR, valid_from__gt=since).order_by("valid_from"):
        if kind_on(reg, span.valid_from - ONE_DAY) == COMPOSITION:
            return span
    return None


def opt_out(reg: GstRegistration, day: dt.date) -> GstTypeSpan:
    span = reg.type_on(day)
    if span is None or span.tax_payer_type != COMPOSITION:
        raise BusinessRuleError(f"{reg.gstin} is not a composition taxpayer on {day:%d-%m-%Y}.")
    if day <= span.valid_from:
        raise BusinessRuleError(f"It is a composition taxpayer from {span.valid_from:%d-%m-%Y}. Choose a later day, or correct the type of taxpayer.")
    return registrations.set_type(reg, REGULAR, day)


@transaction.atomic
def back_in(reg: GstRegistration, since: dt.date):
    """Takes the opting out back, as long as nothing was done as a regular taxpayer."""
    span = opted_out(reg, since - ONE_DAY)
    if span is None:
        raise BusinessRuleError("There is nothing to take back.")
    if span.source == "PORTAL" or reg.type_spans.filter(valid_from__gt=span.valid_from).exists():
        raise BusinessRuleError("This comes from the portal, or something later follows it. Correct the types of taxpayer of the GSTIN instead.")
    for ret in reg.returns.filter(period_end__gte=span.valid_from).exclude(form__in=("CMP08", "GSTR4")):
        close(ret)
    before = reg.type_spans.filter(valid_to=span.valid_from - ONE_DAY).get()
    span.delete()
    before.valid_to = None
    before.save()


def payment_for(reg: GstRegistration, day: dt.date, make=False) -> tuple[Period, GstPayment | None]:
    month = Period.containing(MONTH, day)
    due = next((d for d in registrations.dues(reg, month.start, month.end) if d.kind == PAYMENT and d.period == month), None)
    if due is None:
        raise BusinessRuleError(f"There is no PMT-06 for {month.label}: it is for the first two months of a quarter under QRMP.", code="no_such_form")
    row = reg.payments.filter(period_start=month.start, period_end=month.end).first()
    return month, row or (registrations._made(GstPayment, reg, due) if make else None)


