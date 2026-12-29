"""
The annual forms on the screens: their schedules with what is in them, the whole form table by table, the chain from GSTR-9
to GSTR-9C to DRC-03, and that chain for every client of the firm.

The portal opens one after the other, so the pipeline does too: GSTR-9C waits for GSTR-9 to be filed, DRC-03 is offered when
the two of them found something that no return has paid. Of each client the page says at which step it is held up, and by what.
"""
from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from . import annual, annual_checks, certify, hsn, lifecycle, registrations, rules, yearend
from .models import GstFormSchedule, GstHsn, GstRegistration, GstReturn
from .periods import YEAR, Period, start_of
from .reading import once, reading
from .sums import HEADS, VALUES, ZERO

HSN_OF = {"HSN": "", "HSNI": "INW"}
DONE, OPEN, BLOCKED, NOT_NEEDED, UNKNOWN = "DONE", "OPEN", "BLOCKED", "NOT_NEEDED", "UNKNOWN"
OPTIONAL_ITEMS = "Want to enter optional items?"
SEASON = "Annual return filing is not yet started for current Financial Year"
YEARLY = ("R2A", "R2B")  # on the screen of the year they stand by themselves, with a line for each of their parts (annual_recon.lines)
# rows of the form that belong to no single schedule here
MORE = [("4H", "Sub-total of the supplies above", "4G"), ("4I", "Credit Notes", ""), ("4J", "Debit Notes", ""), ("4K", "Amendments (tax increased)", ""), ("4L", "Amendments (tax reduced)", ""), ("4M", "Sub-total (I to L above)", ""),
        ("4N", "Supplies and advances on which tax is to be paid (H + M)", ""), ("5L", "Sub-total (H to K above)", "")]


# ---------------------------------------------------------------- the lines of the return screen

def has_something(n: annual.Annual, sched: GstFormSchedule) -> bool:
    if sched.key in HSN_OF:  # the window of the first has both
        return GstHsn.objects.filter(ret=n.ret, supplied_to__in=HSN_OF.values() if sched.key == "HSN" else [HSN_OF[sched.key]]).exists()
    return any(x.schedule == sched.key and n.actual(k) in n.own for k, x in n.lines.items())


FIRST_SHOWN = ("B2C", "B2B", "RCM", "ITC", "TAX", "HSN")  # ticked at first in the list of tables of GSTR-9


def overview(reg, form: str, period: Period, ret: GstReturn | None) -> tuple[list[dict], dict]:
    """(the schedules there are, the one switch for the optional items). An optional one is there when it is ticked in the list of
    tables, when the switch is on, or when there is something in it. "shown": on the main screen; a table with figures always is."""
    n, out, away, ticked = annual.work(ret) if ret else None, [], [], ret.schedules if ret and ret.schedules is not None else None
    for s in annual.schedules(form, period.start):
        mine = ret is not None and has_something(n, s)
        there = not s.optional or ret is not None and (ret.optional_items or s.key in (ticked or ()) or mine)
        name = annual.said(s.label, period.financial_year)
        if s.optional:
            away.append(name)
        if not there:
            continue
        line = {"key": s.key, "label": name, "ref": s.ref, "kind": {"FORM": "form", "GRID": "grid", "VIEW": "view"}[s.kind], "count": 0, **dict.fromkeys(VALUES), "shown": True, "optional": s.optional, "note": ""}
        if ret:
            line.update(_totals(n, s))
        line["has_data"] = mine or bool(line["count"]) or any(line[v] for v in VALUES)
        if form == "GSTR9":
            line["shown"] = line["has_data"] or s.key in (FIRST_SHOWN if ticked is None else ticked) or s.optional and bool(ret and ret.optional_items)
        out.append(line)
    rows = [f"{x.ref} {annual.said(x.label, period.financial_year).removeprefix('The same: ')}" for x in annual.lines(form, period.start) if x.optional and x.schedule not in ("TURN",)]
    return out, {"label": OPTIONAL_ITEMS, "on": bool(ret and ret.optional_items), "schedules": away, "rows": rows}


def _totals(n: annual.Annual, s: GstFormSchedule) -> dict:
    if s.key in HSN_OF:
        rows = list(GstHsn.objects.filter(ret=n.ret, supplied_to=HSN_OF[s.key]).values_list("taxable_value", *HEADS))
        return {"count": len(rows), **({v: sum((r[i] for r in rows), ZERO) for i, v in enumerate(VALUES)} if rows else {})}
    if s.key == "NEXT":
        rows = n.ret.frozen.get("found") or [] if n.ret.frozen else [x for x in n.found if x.standing in (yearend.FOUND, yearend.POSSIBLE)]
        todo = 0 if n.ret.frozen else sum(not n.confirmed(x) for x in rows)
        return {"count": len(rows), "note": f"{todo} to be confirmed" if todo else "All confirmed" if rows else ""}
    if s.key == "CERT":
        left = len(certify.problems(n.ret)) if not n.ret.filed_on else 0
        return {"note": f"{left} thing{'s' if left != 1 else ''} missing" if left else "Complete"}
    if n.ret.form == "GSTR9":
        base = next((x.key.partition("@")[2] for x in n.lines.values() if x.schedule == s.key and x.key.startswith("net@")), "")
        if base:
            return dict(n.of(f"net@{base}"))
        if s.key == "NON":
            return {"value": n.of("5M")["value"] + n.of("T10@NT")["value"] - n.of("T11@NT")["value"]}
        if s.key == "ITC":
            return dict(n.of("7J"))
        if s.key == "TAX":
            return {h: n.number(f"9_{h}", "payable") for h in HEADS}
        if s.key == "OTH":
            return n.sum("16A", "16B", "16C")
        return {}
    key = {"TURN": "5R", "TAXT": "7G", "LIAB": "9R", "ITCR": "12F", "EXPN": "14T", "PAY1": "P1_total", "PAY2": "P2_total", "ADDL": "V_total"}.get(s.key)
    if not key:
        return {}
    of = n.of(key)
    amount = next((of[c] for c in ("amount", "itc_eligible") if c in of), None)
    if n.reason_for(key):
        off = any(of.values())
        reason = n.texts.get(n.reason_for(key), "")
        return {**{k: v for k, v in of.items() if k in VALUES}, "note": ("Un-reconciled difference" + (f": Rs {rules.rupees(amount)}" if amount else "") + (". Reason given" if reason else ". Its reason is missing")) if off else "Reconciled"}
    return {**{k: v for k, v in of.items() if k in VALUES}, "note": f"Rs {rules.rupees(amount)}" if amount else ""}


def _liable(reg, d, ret: GstReturn | None, out: dict):
    """Whether GSTR-9C has to be furnished: by the turnover, where it is known, or else as it was ticked."""
    nine = reg.returns.filter(form="GSTR9", period_start=d.period.start, period_end=d.period.end).first()
    ticked = nine.with_9c if nine else None
    out["liable"], out["liable_why"] = bool(d.needed or (ret is not None if ticked is None else ticked)), d.note
    out["liable_fixed"] = d.note if d.needed else ""  # above the turnover it is not a choice


def form_on_screen(reg, d, ret: GstReturn | None, out: dict) -> dict:
    """The part of a line of the return screen (screens._form) that only the annual forms have."""
    if d.form == "GSTR9C":
        _liable(reg, d, ret, out)
        out["questions"] = certify.questions(d.period.start, ret)
    draft = ret or GstReturn(registration=reg, form=d.form, period_type=d.period.type, period_start=d.period.start, period_end=d.period.end)
    if ret is None and d.period.end >= timezone.localdate():
        out["start"], out["season"], out["actions"] = {"can": False, "why": SEASON}, SEASON, []
        return out
    shut = draft.shut() if not (ret and ret.filed_on) else ""
    if shut:
        out["start"], out["notes"] = {"can": False, "why": shut}, [shut, *out["notes"]]
        return out
    if ret is None and d.form == "GSTR9C":
        out["start"] = {"can": True, "why": ""}
    if d.form == "GSTR9" and d.needed is None:
        out["with_9c"] = ret.with_9c if ret else None
    out["schedules"], out["optional_items"] = overview(reg, d.form, d.period, ret)
    out["schedules"] = [s for s in out["schedules"] if s["key"] not in YEARLY]
    if d.form == "GSTR9":
        held = {s["key"]: s for s in out["schedules"]}
        out["choice"] = [{"key": s.key, "label": annual.said(s.label, d.period.financial_year), "ref": s.ref, "on": s.key in held and held[s.key]["shown"], "has_data": s.key in held and held[s.key]["has_data"], "group": ""}
                         for s in annual.schedules(d.form, d.period.start) if s.kind != "VIEW"]
    if d.form == "GSTR9C":
        out["certification"] = annual.year_of(d.form, d.period.start).certification
        out["notes"].append(out["certification"])
    if ret and ret.filed_on:
        out["next_forms"] = [s for s in chain(reg, d.period.financial_year) if s["code"] in {"GSTR9": ("GSTR9C", "DRC03"), "GSTR9C": ("DRC03",)}[d.form]]
    return out


# ---------------------------------------------------------------- the whole form, by its own numbers

def _order(ref: str) -> tuple:
    number, letter, rest = re.match(r"(\d*)([A-Z]*)(.*)", ref).groups()
    return (int(number) if number else 99, len(letter) > 1, letter, rest)


def whole(ret: GstReturn) -> dict:
    """Table by table in the order of the form, for the review and for entering it elsewhere. Rows that stand several times on
    the screens (a line for each kind of supply) are one here."""
    n, tables = annual.work(ret), defaultdict(lambda: {"columns": [], "rows": []})
    rows = []
    for key, x in n.lines.items():
        ref = x.ref
        if not ref or x.names == ["text"] or not n.shows(key) or "@" in key:
            continue
        of = n.table[key] if ret.form == "GSTR9" and key in n.table else n.of(key)
        rows.append((ref, x.position, annual.said(x.label, ret.financial_year), x.names, of, x.block))
    if ret.form == "GSTR9":
        rows = [(r, p, annual.label(ret.form, n.lines[r].schedule, ret.period) if r in annual.OUTWARD or r in ("4G", "4G1") else said_, c, of, b) for r, p, said_, c, of, b in rows]
        rows += [(ref, 0, said_, list(VALUES) if ref[0] == "4" else ["value"], n.table[ref], "") for ref, said_, _ in MORE]
        window = yearend.window(ret.financial_year).label
        rows += [(n.lines[f"{t}@4A"].ref, 0, f"{said_}, {window}", list(VALUES), n.table[t], "") for t, said_ in ((annual.T10, "Supplies / tax declared through Amendments (+) and debit notes"), (annual.T11, "Supplies / tax reduced through Amendments (-) and credit notes"))]
    for ref, _, said_, columns, of, _ in sorted(rows, key=lambda r: (_order(r[0]), r[1])):
        number = re.match(r"\d+", ref)
        table = tables[f"Table {number.group()}" if number else "Part V"]
        table["columns"] += [c for c in columns if c not in table["columns"]]
        table["rows"].append({"ref": ref, "label": said_, "cells": {c: of.get(c, ZERO) for c in columns}})
    order = list(annual.NAMES)
    reasons = [{"ref": x.ref, "label": f"{x.label}: {annual.schedule(ret, x.schedule).label}", "text": n.texts.get(k, "")} for k, x in n.lines.items() if x.names == ["text"] and (n.texts.get(k) or any(n.of(x.folds_into).values()))]
    if ret.form == "GSTR9C":
        reasons = [*({"ref": n.lines[key].ref, "label": f"In {n.lines[key].label}: Rs {rules.rupees(v)}", "text": n.texts.get(f"{key}~{i}", "")} for key in annual.NAMED for i in n.others(key) if (v := n.sheet.number(f"{key}~{i}.value"))), *reasons]
    out = [{"title": title, "columns": [{"name": c, "label": annual.NAMES[c]} for c in sorted(t["columns"], key=order.index)], "rows": t["rows"]} for title, t in tables.items()]
    if ret.form == "GSTR9":
        for key, to in HSN_OF.items():
            lines = list(GstHsn.objects.filter(ret=ret, supplied_to=to))
            if lines:
                out.append({"title": f"Table {annual.schedule(ret, key).ref}", "columns": [{"name": "quantity", "label": "Quantity"}, {"name": "rate", "label": "Rate"}, *({"name": v, "label": annual.NAMES[v]} for v in VALUES)],
                            "rows": [{"ref": x.hsn_code, "label": f"{x.description} {x.uqc}".strip(), "cells": {"quantity": x.quantity, "rate": x.gst_rate.normalize(), "value": x.taxable_value, **{h: getattr(x, h) for h in HEADS}}} for x in lines]})
    return {"tables": out, "reasons": reasons, "return": ret.id, "form": ret.form, "period": ret.period.label, "label": annual.label(ret.form, "ALL" if ret.form == "GSTR9" else "", ret.period), "lock": ret.lock()}


def as_lines(ret: GstReturn) -> tuple[list[str], list[list]]:
    """The whole form as one table: for the summary that is kept, and for the file GSTR-9C is entered from."""
    w, rows = whole(ret), []
    for t in w["tables"]:
        plain = {c["name"] for c in t["columns"]} <= {*VALUES, "amount"}
        for r in t["rows"]:
            if plain:
                rows.append([t["title"], r["ref"], r["label"], r["cells"].get("value", r["cells"].get("amount", "")), *(r["cells"].get(h, "") for h in HEADS)])
            else:
                names = {c["name"]: c["label"] for c in t["columns"]}
                rows += [[t["title"], r["ref"], f"{r['label']}: {names[c]}", v, "", "", "", ""] for c, v in r["cells"].items()]
    rows += [[f"Table {r['ref']}", r["ref"], f"{r['label']}: {r['text']}", "", "", "", "", ""] for r in w["reasons"]]
    if ret.form == "GSTR9C":
        for p in certify.as_json(ret)["parties"]:
            rows += [["Certification", "", f"{p['title']}: {f['label']}", f["value"], "", "", "", ""] for f in p["fields"]]
    return ["Table", "No.", "Row", "Taxable value / amount", "IGST", "Central Tax", "State Tax", "Cess"], rows


# ---------------------------------------------------------------- GSTR-9 -> GSTR-9C -> DRC-03

def _step(code: str, state: str, why: str, **more) -> dict:
    names = {"GSTR9": "GSTR-9", "GSTR9C": "GSTR-9C", "DRC03": "DRC-03"}
    return {"code": code, "name": names[code], "state": state, "why": why, "return": None, "due_date": None, "action": "", "amount": None, **more}


def _returns(regs, year: Period):
    return GstReturn.objects.filter(registration__in=regs, form__in=(*annual.FORMS, "GSTR1", "GSTR3B"), period_start__gte=year.start, period_end__lte=year.end).order_by("period_end", "form")


def _of_year(reg: GstRegistration, year: Period) -> list[GstReturn]:
    return once(("returns of the year", reg.pk, year), lambda: list(_returns([reg.pk], year)))


def _read_together(regs: list[GstRegistration], year: Period):
    """Within reading(): what chain() needs of every GSTIN, in one query each instead of one for every GSTIN."""
    registrations.turnovers_of(regs)
    found = defaultdict(list)
    for r in _returns([reg.pk for reg in regs], year):
        found[r.registration_id].append(r)
    for reg in regs:
        once(("returns of the year", reg.pk, year), lambda reg=reg: found[reg.pk])


def chain(reg: GstRegistration, fy: str) -> list[dict]:
    """The three steps for one GSTIN, each with what holds it up. Empty: it was no regular taxpayer in that year."""
    year = Period.year(fy)
    due = {d.form: d for d in registrations.dues(reg, year.start, year.end) if d.form in annual.FORMS}
    if not due:
        return []
    rets = {r.form: r for r in _of_year(reg, year) if r.form in annual.FORMS and r.period_start == year.start and r.period_end == year.end}
    for r in rets.values():
        r.registration = reg
    nine, c, today = rets.get("GSTR9"), rets.get("GSTR9C"), timezone.localdate()
    filed9, filedc = bool(nine and nine.filed_on), bool(c and c.filed_on)
    out = [_of_nine(reg, fy, due["GSTR9"], nine, today)]
    needed = due["GSTR9C"].needed if due["GSTR9C"].needed is not None else nine.with_9c if nine else None
    base = {"return": c.id if c else None, "due_date": due["GSTR9C"].due_date}
    if filedc:
        out.append(_step("GSTR9C", DONE, f"Filed on {c.filed_on:%d-%m-%Y}{', ' + c.arn if c.arn else ''}.", **base))
    elif needed is False:
        out.append(_step("GSTR9C", NOT_NEEDED, due["GSTR9C"].note or "Said to be not needed.", **base))
    elif not filed9:
        out.append(_step("GSTR9C", BLOCKED, "Waits for GSTR-9: the portal opens it only when GSTR-9 is filed.", waits="GSTR9", **base))
    else:
        where = lifecycle.STATE_NAMES.get(c.state) if c and c.state else "Not begun"
        out.append(_step("GSTR9C", OPEN if needed else UNKNOWN, f"{where}." + ("" if needed else f" {due['GSTR9C'].note} Say in GSTR-9 whether it is needed."), action="Continue" if c else "Prepare GSTR-9C", **base))
    if not filed9:
        out.append(_step("DRC03", BLOCKED, "Waits for GSTR-9: what is still to be paid is known when it is filed.", waits="GSTR9"))
        return out
    left = annual.still_to_pay(reg, fy)
    wait = needed and not filedc
    if left["left"]:
        more = " More can come with GSTR-9C, which is not filed yet." if wait else ""
        out.append(_step("DRC03", OPEN, f"Rs {rules.rupees(left['left'])} of additional liability is not paid yet.{more}" + (" A challan is made and waits for its payment." if left["open_challan"] else ""), amount=left["left"], breakup=left["breakup"], on=year.end, action="" if left["open_challan"] else "Make DRC-03",
                         challan=left["open_challan"]))
    elif wait:
        out.append(_step("DRC03", BLOCKED, "Nothing to pay after GSTR-9. GSTR-9C can still show something, and is not filed yet.", waits="GSTR9C"))
    elif left["due"]:
        out.append(_step("DRC03", DONE, f"Rs {rules.rupees(left['paid'])} paid."))
    else:
        out.append(_step("DRC03", NOT_NEEDED, "No additional liability. A voluntary payment can still be made.", action="Make DRC-03", on=year.end))
    if left["without_head"]:
        out[-1]["why"] += f" Interest and penalty of Rs {rules.rupees(left['without_head'])} in table 16 of GSTR-9C have no head there: add them to the challan under theirs."
    return out


def _of_nine(reg, fy, d, ret, today) -> dict:
    base = {"return": ret.id if ret else None, "due_date": d.due_date}
    if ret and ret.filed_on:
        return _step("GSTR9", DONE, f"Filed on {ret.filed_on:%d-%m-%Y}{', ' + ret.arn if ret.arn else ''}.", **base)
    begun = ret is not None and bool(ret.state)
    if d.needed is False and not begun:
        return _step("GSTR9", NOT_NEEDED, d.note, **base)
    year = Period.year(fy)
    if year.end >= today:
        return _step("GSTR9", BLOCKED, f"The year runs until {year.end:%d-%m-%Y}.", waits="YEAR", **base)
    open_ones = [r for r in _of_year(reg, year) if r.form in ("GSTR1", "GSTR3B") and r.filed_on is None]
    if open_ones:
        return _step("GSTR9", BLOCKED, f"Waits for {', '.join(str(r) for r in open_ones[:3])}{f' and {len(open_ones) - 3} more' if len(open_ones) > 3 else ''}: not filed. The portal opens GSTR-9 when every GSTR-1 and GSTR-3B of the year is filed.", waits="RETURNS", **base)
    why = f"{lifecycle.STATE_NAMES.get(ret.state) if begun else 'Not begun'}." + (f" {d.note}" if d.needed is None else "")
    if d.due_date and d.due_date < today:
        why += f" It was due on {d.due_date:%d-%m-%Y}."
    return _step("GSTR9", OPEN, why, action="Continue" if begun else "Prepare GSTR-9", **base)


def pipeline(firm, fy: str) -> dict:
    """Every regular GSTIN of the firm in that year with its three steps, and how many are held up at each."""
    year = Period.year(fy)
    regs = GstRegistration.objects.filter(firm=firm, valid_from__lte=year.end).filter(Q(valid_to=None) | Q(valid_to__gte=year.start)).select_related("client", "firm").prefetch_related("type_spans", "schemes").order_by("client__name", "gstin")
    rows = []
    with reading():
        regs = list(regs)
        _read_together(regs, year)
        for reg in regs:
            steps = chain(reg, fy)
            if not steps:
                continue
            at = next((s for s in steps if s["state"] in (OPEN, UNKNOWN)), None) or next((s for s in steps if s["state"] == BLOCKED), None)
            rows.append({"registration": reg.id, "gstin": reg.gstin, "trade_name": reg.trade_name, "client": reg.client_id, "client_name": reg.client.name, "steps": steps, "at": at["code"] if at else "", "held_up": at["why"] if at else "Everything is done."})
    counts = {code: {state: sum(1 for r in rows for s in r["steps"] if s["code"] == code and s["state"] == state) for state in (DONE, OPEN, BLOCKED, NOT_NEEDED, UNKNOWN)} for code in ("GSTR9", "GSTR9C", "DRC03")}
    return {"fy": fy, "years": years(), "on": year.end, "due_date": next((s["due_date"] for r in rows for s in r["steps"] if s["due_date"]), None), "rows": rows, "counts": counts}


def years() -> list[str]:
    last = Period.containing(YEAR, timezone.localdate()).start
    first = Period.containing(YEAR, max(GstFormSchedule.objects.filter(form="GSTR9").earliest("valid_from").valid_from, start_of("2017-18")))
    return [p.financial_year for p in Period.each(YEAR, first.start, last)][::-1]


# ---------------------------------------------------------------- the HSN summary out of the returns of the year

def hsn_from_returns(ret: GstReturn) -> list[dict]:
    """HSN of the GSTR-1 of the year, added up: what is worked out from the invoices there and what was entered by hand."""
    found = defaultdict(lambda: {"quantity": ZERO, **dict.fromkeys(VALUES, ZERO), "description": "", "is_service": False})
    for r in yearend.declared(ret.registration, ret.financial_year).returns:
        lines = [{**x, "value": x["taxable_value"]} for x in hsn.from_invoices(r)[0]]
        lines += [{**x, "value": x["taxable_value"]} for x in GstHsn.objects.filter(ret=r).values("hsn_code", "uqc", "gst_rate", "quantity", "description", "is_service", "taxable_value", *HEADS)]
        for x in lines:
            of = found[x["hsn_code"], x["uqc"], Decimal(x["gst_rate"])]
            of["description"], of["is_service"] = of["description"] or x.get("description", ""), x.get("is_service", False)
            for name in ("quantity", *VALUES):
                of[name] += x[name]
    return [{"hsn_code": code, "uqc": unit, "gst_rate": rate, **of} for (code, unit, rate), of in sorted(found.items())]


def next_of(ret: GstReturn) -> list[dict]:
    """After filing: the steps that follow (for the page of the steps of the return)."""
    return form_on_screen(ret.registration, registrations.find_due(ret.registration, ret.form, ret.period_end), ret, {"notes": []}).get("next_forms", [])


def issues(ret: GstReturn) -> list[dict]:
    errors, warnings = annual_checks.findings(ret)
    return [{"level": level, "text": x["text"], "schedule": x["schedule"]} for level, some in (("error", errors), ("warning", warnings)) for x in some]

