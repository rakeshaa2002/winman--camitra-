"""
The menu "Forms" of a GSTIN and a period: everything that can be done with its returns, in the order it is done, and the
forms that are filled in on the portal itself.

What is behind an item is elsewhere (the steps of a return, a paper, a task, a page). Here is only which items there are,
where each leads, and why one cannot be used now. The facts are those of the return screen, so the two never disagree.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter

from apps.core.exceptions import BusinessRuleError

from . import forms, lifecycle, reconcile, screens, tasks
from .intake import fetching
from .models import FORM_NAMES, QRMP, REGULAR, GstRegistration, GstTask
from .periods import YEAR, Period
from .reading import reading

STARTED = ("", lifecycle.DATA_ENTERED, lifecycle.VALIDATED)  # states before anything went to the portal
OF_QUARTER = "It is the return of the whole quarter: it is uploaded and filed in the last month."


def _of_period(s: dict) -> list[dict]:
    """The screen of a composition taxpayer shows all four quarters; the menu is for the one that is chosen."""
    return [f for f in s["forms"] if f["form"] != "CMP08" or f.get("selected")]


def item(key: str, label: str, to: str, hint: str = "", why: str = "", badge: str = "", **where) -> dict:
    """why: it cannot be used, and this is the reason."""
    return {"key": key, "label": label, "go": {"to": to, **where}, "hint": hint, "enabled": not why, "why": why, "badge": badge}


def of(reg: GstRegistration, day: dt.date, type_: str = "") -> dict:
    with reading():
        return _of(reg, day, type_)


def _of(reg, day, type_) -> dict:
    s = screens._screen(reg, day, type_)
    if "on" not in s:
        raise BusinessRuleError(s.get("message") or "There are no returns for that day.")
    period = Period.containing(s["type"], s["on"])
    year = Period.containing(YEAR, period.start)
    span = reg.type_on(min(period.end, reg.valid_to or period.end))
    regular = span is not None and span.tax_payer_type == REGULAR
    groups = []
    for f in _of_period(s):
        items = {"GSTR3B": _summary, "GSTR2B": _statement, "GSTR9": _annual, "GSTR9C": _certified}.get(f["form"], _sales if f["form"] in lifecycle.SALES else _other)(reg, f, period, year)
        if items:
            groups.append({"key": f["form"], "label": f"{f['name']}, {f['period']}", "items": items})
    if regular and period.type != YEAR:
        groups.append({"key": "YEAR", "label": f"Year {year.financial_year}", "items": [
            item("annual", "GSTR-9 and GSTR-9C", "period", "The annual returns, and the yearly checks against GSTR-2A and GSTR-2B", on=year.end, type=YEAR), *_of_the_year(year)]})
    if regular:
        open_ = Counter(reg.tasks.filter(status=GstTask.OPEN).values_list("kind", flat=True))
        said = lambda k: f"{open_[k]} open" if open_[k] else ""  # noqa: E731
        task = lambda k: item(k, tasks.KINDS[k].name, "tasks", tasks.KINDS[k].about, badge=said(k), kind=k)  # noqa: E731
        checks = [item("compare", "GSTR-1, 2B & 3B comparison", "page", "What the department compares by itself, before anything is filed", path=f"/gst/{reg.id}/comparison?on={period.end}")] if period.type != YEAR else []
        groups.append({"key": "NOTICES", "label": "Comparison, notices and payment", "items": [*checks, task(GstTask.DRC01B), task(GstTask.DRC01C), item("DRC03", "DRC-03", "challans", "Voluntary payment, or what a comparison or an audit has shown")]})
        scheme = reg.scheme_on(min(period.end, reg.valid_to or period.end))
        quarterly = scheme is not None and scheme.scheme == QRMP
        groups.append({"key": "PORTAL", "label": "Forms filled in on the portal", "note": "The form itself is filled in there. Here it is a task with its due date, the acknowledgement number and the documents.",
                       "items": [*(task(k) for k in (GstTask.TDS_TCS, GstTask.ITC01, GstTask.ITC04, GstTask.GSTR10)),
                                 item("quarterly", "Quarterly return: opted in" if quarterly else "Opt for quarterly return", "page", "Tick 'Quarterly return' on the home page. It has to be opted for on the portal too.", path=f"/gst/{reg.id}/home?fy={year.financial_year}")]})
    remarks_ = s.get("remarks") or {}
    cleared = remarks_.get("pending", 0) - remarks_.get("open", 0)
    groups.append({"key": "HELP", "label": "Notes and help", "items": [
        item("cleared", "Show deleted warnings", "remarks", "Pending issues that were cleared, with who cleared them and when", "" if cleared else "Nothing was cleared in this period.", badge=str(cleared or "")),
        item("guide", "GSTR instructions", "guide", "Due dates, what cannot be undone, and what belongs into each table")]})
    return {"period": period.label, "on": period.end, "type": period.type, "gstin": reg.gstin, "groups": groups}


# ---------------------------------------------------------------- one form each

def _steps(f, upload: str, file: str, between: list | None = None) -> list[dict]:
    """The numbered steps. All of them open the window with the steps, which knows what is next and what is barred."""
    where = {"form": f["form"], "on": f["on"]}
    on_way = f.get("filing") or {}
    shut = "" if any(a["code"] == "step" for a in f["actions"]) or on_way else OF_QUARTER
    sent = on_way.get("state", "") not in STARTED
    return [item("upload", upload, "steps", (on_way.get("next") or {}).get("hint", ""), shut, **where), *(between or []), item("file", file, "steps", "After it the return cannot be changed", shut, **where)], \
        item("status", "Check upload status", "steps", "Every upload with the portal's answer and its error report", shut or ("" if sent else "Nothing was uploaded yet."), badge=on_way.get("state_label", "") if sent else "", **where)


def _paper(f, label="Paper return", why="") -> dict:
    return item("paper", label, "paper", "To read, print or save as PDF, Word and Excel", why or ("" if f["return"] else "Nothing is entered yet."), kind=f["form"], on=f["on"])


def _sales(reg, f, period, year) -> list[dict]:
    if f["form"] == "GSTR1A" and not f["return"]:
        return []
    (steps, status), where = _steps(f, "1. e-Return Upload", "2. File"), {"form": f["form"], "on": f["on"]}
    filed = "It is filed: what is wrong is amended in a later return." if f["filed_on"] else ""
    online = any(o["origin"] == "PORTAL" for o in f["imports"])
    out = [*steps, _paper(f), status]
    if online or filed and f["form"] in lifecycle.RESETS:
        out.append(item("edit", "Edit saved return online", "import", "Fetch what the portal holds, change it here, and upload it again. Only what is different goes.", filed, **where))
    if f["form"] in lifecycle.RESETS:
        nothing = "" if status["enabled"] else "Nothing was uploaded yet."
        out.append(item("reset", "Delete all data online", "steps", "Reset on the portal. What it holds is fetched and kept first, e-invoices too.", filed or nothing, **where))
    return out


def _statement(reg, f, period, year) -> list[dict]:
    on = f["on"]
    before = Period.containing(period.type, period.start - dt.timedelta(days=1))
    waits = (f.get("reconcile") or {}).get("waiting", 0)
    fetched = reconcile.fetched(reg, period) is not None
    return [item("fetch2b", "Fetch GSTR-2B again" if fetched else "Fetch GSTR-2B", "import", "Decisions that were made stay", form="GSTR2B", on=on),
            item("reconcile", "GSTR-2B against the books", "page", "Partially matched, 2B only, books only, matched", path=f"/gst/{reg.id}/reconcile?on={on}"),
            item("pending", f"Import pending rows from {before.label}", "page", "Purchases whose credit was left pending come into this period", badge=f"{waits} pending" if waits else "", path=f"/gst/{reg.id}/reconcile?on={on}"),
            item("only2a", "Invoices only in GSTR-2A (not in 2B)", "page", "What suppliers declared so late that no GSTR-2B had it", path=f"/gst/{reg.id}/only-in-2a?on={on}")]


def _summary(reg, f, period, year) -> list[dict]:
    where = {"form": "GSTR3B", "on": f["on"]}
    pay = item("setoff", "3. e-Payment / Set-off", "steps", "Challan, then the set-off. After the set-off the return cannot be changed.", **where)
    parts = item("breakup", "4. Tax liability breakup", "paper", "The tax by the month the sales belong to, to compare with the portal", badge=tasks.CA, kind="BREAKUP", on=f["on"])
    (steps, status) = _steps(f, "2. e-Return Upload", "5. File", [pay, parts])
    filed = "It is filed." if f["filed_on"] else ""
    way = fetching.why_not(reg, "GSTR3B")
    keys = {l["key"] for l in f["schedules"]}
    return [item("data", "1. Data as per GSTR-1, 2B", "paper", "What comes from GSTR-1 and GSTR-2B, before anything is typed over. PDF, Word, Excel", kind="DATA", on=f["on"]), *steps, _paper(f),
            item("software", "Download saved data to software", "fetch", "What the portal has saved for this GSTR-3B is shown beside the figures here", filed or way, **where), status,
            item("opening", "Update ITC reversal opening balance", "line", "ITC reversed and not reclaimed yet, as the ledger of the portal shows it before this return", filed or ("" if "ITC" in keys else "This return has no table of credit."), line="ITC", **where)]


def _of_the_year(year: Period) -> list[dict]:
    end = {"on": year.end, "type": YEAR}
    return [item("yeardata", "Download GSTR-1 & 3B annual data", "year", "Which returns and statements of the year are here, and which are not", **end), item("summary3b", "GSTR-3B: annual summary", "paper", kind="SUMMARY3B", **end),
            item("year1", "GSTR-1 of the year", "paper", kind="YEAR1", **end)]


def _annual(reg, f, period, year) -> list[dict]:
    end, off = {"on": year.end, "type": YEAR}, f.get("season", "")
    (steps, status) = _steps(f, "2. Upload", "3. File")
    if off:
        steps = [{**s, "enabled": False, "why": off} for s in steps]
    first, *rest = _of_the_year(year)
    return [{**first, "label": f"1. {first['label']}"}, *steps, status, *rest,
            item("year2a", "GSTR-2A of the year", "paper", kind="YEAR2A", **end), item("year2b", "GSTR-2B of the year", "paper", kind="YEAR2B", **end), item("8a", "Table 8A: the documents behind it", "paper", kind="TABLE8A", **end), _paper(f, "GSTR-9 as PDF, Word or Excel")]


def _certified(reg, f, period, year) -> list[dict]:
    why = "" if f["return"] else (f.get("start") or {}).get("why") or "Start GSTR-9C first: button 'Start GSTR-9C'."
    (steps, status) = _steps(f, "2. Upload", "3. File")
    if why:
        steps = [{**s, "enabled": False, "why": why} for s in steps]
    return [item("from9", "1. GSTR-9 data to 9C", "form", "The figures of the filed GSTR-9 are in the rows 'as per GSTR-9' by themselves", why, form="GSTR9C", on=f["on"]), *steps, status, _paper(f, "GSTR-9C as PDF, Word or Excel", why)]


def _other(reg, f, period, year) -> list[dict]:
    """CMP-08 and GSTR-4 of a composition taxpayer."""
    return [_paper(f)] if f["form"] in ("CMP08", "GSTR4") else []


# ---------------------------------------------------------------- the instructions

GENERAL = [
    "Order of a month: GSTR-1 (by the due date), then the Invoice Management System and GSTR-2B, then GSTR-3B with the payment.",
    "Enter the amounts of a credit note without a minus sign. It is taken off by itself.",
    "White figures can be typed over. Yellow is on the portal already. Pink comes from the portal and is changed only with 'Convert'.",
    "A filed return is not changed any more. What was wrong in GSTR-1 is amended in a later one, once for each document.",
]


def guide(reg: GstRegistration, day: dt.date, type_: str = "") -> dict:
    """Put together from what the app works with anyway: due dates, the rules of filing, and the notes of each table."""
    with reading():
        s = screens._screen(reg, day, type_)
        out = []
        for f in _of_period(s):
            rule = lifecycle.GstFilingRule.on(f["form"], f["on"]) if f["form"] in lifecycle.FORMS else None
            period = Period.containing("YEAR" if f["form"] in ("GSTR9", "GSTR9C", "GSTR4", "GSTR2A") else s["type"], f["on"])
            tables = [{"label": forms.label(f["form"], x.key, period), "ref": x.ref, "notes": [n for n in x.notes if n]} for x in forms.of_period(f["form"], period) if x.key not in forms.AMEND_TICKS] if f["form"] in forms.OF_FORM else []
            out.append({"form": f["form"], "name": f["name"], "period": f["period"], "due_date": f["due_date"], "optional": f["optional"], "about": [n for n in [f["note"], *f["notes"]] if n],
                        "words": rule.sentences if rule else [], "no_return_at": rule.get_no_return_at_display() if rule else "", "replaces": bool(rule and rule.upload_replaces), "tables": [t for t in tables if t["notes"]]})
        return {"period": s.get("period", ""), "general": GENERAL, "forms": out, "names": {f["form"]: FORM_NAMES[f["form"]] for f in s["forms"]}}
