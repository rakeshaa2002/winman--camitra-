"""
The rows of the law by date. Rates, limits, dates, form numbers and words come from here; there is none of them in the code.

A row belongs to everyone or to one firm. Where a firm has its own row with the same key, only that one counts for it.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from apps.core.exceptions import BusinessRuleError
from apps.core.reading import law as held
from apps.gst.periods import Period, day_of, financial_year, month_start, start_of

from .models import SALARY, TCS, TdsCode, TdsDueDate, TdsForm, TdsLaw, TdsParam, TdsRule


def laws() -> list[TdsLaw]:
    return held("tds laws", lambda: list(TdsLaw.objects.all()))


def on(day: dt.date) -> TdsLaw:
    """The Act for what was paid or credited on the day. The day of deposit or of filing plays no part."""
    found = next((row for row in laws() if row.valid_from <= day and (row.valid_to is None or day <= row.valid_to)), None)
    if found is None:
        raise BusinessRuleError(f"No Act is entered for {day:%d-%m-%Y}.")
    return found


def earlier_of(paid: dt.date | None, credited: dt.date | None) -> dt.date:
    days = [x for x in (paid, credited) if x]
    if not days:
        raise BusinessRuleError("Enter the day of payment or of credit.")
    return min(days)


def of_year(fy: str) -> TdsLaw:
    return on(start_of(fy))


def told(purpose: str, text: str) -> str:
    """
    A text about tax deducted, for a return of tax collected: collector, collectee, collection, collected. Every one of these words has the
    same stem. What the buyer deducts by himself stays TDS, so a text about the buyer is left alone.
    """
    if purpose != TCS or "buyer" in text.lower():
        return text
    return text.replace("Deduct", "Collect").replace("deduct", "collect")


def words(fy: str, purpose: str) -> dict:
    """The words of the Act for one kind of return."""
    return {k: told(purpose, v) for k, v in of_year(fy).words.items()}


def usual_head(fy: str, firm_id=None) -> str:
    """The type of payment (minor head) of tax that is paid month by month."""
    return str(int(need("usual_minor_head", start_of(fy), firm_id)))


def challan_day(c) -> dt.date:
    """
    The day whose sections, codes and limits hold for a challan: one inside its own year.
    The tax of March is deposited in April, and the day of deposit does not decide the Act.
    """
    year = Period.year(c.fy)
    return min(max(c.date, year.start), year.end)


def get(code: str) -> TdsLaw:
    return next(row for row in laws() if row.code == code)


def forms() -> list[TdsForm]:
    return held("tds forms", lambda: list(TdsForm.objects.all()))


def form(purpose: str, day: dt.date) -> TdsForm:
    code = on(day).code
    found = next((f for f in forms() if f.law == code and f.purpose == purpose and f.valid_from <= day and (f.valid_to is None or day <= f.valid_to)), None)
    if found is None:
        raise BusinessRuleError(f"There is no form for this on {day:%d-%m-%Y}.")
    return found


def form_of_year(purpose: str, fy: str) -> TdsForm:
    return form(purpose, start_of(fy))


def earlier_number(f: TdsForm) -> str:
    """What the form for the same purpose was called under the Act before. People go on saying the old number for years, so it is shown beside the new one."""
    before = [x for x in forms() if x.purpose == f.purpose and x.law != f.law and x.valid_from < f.valid_from]
    return max(before, key=lambda x: x.valid_from).number if before else ""


# ---------------------------------------------------------------- rows that a firm can have a copy of

def rows(model, firm_id: int | None) -> list:
    """The common rows, each replaced by the firm's own one where there is one, and the rows only the firm has."""
    def read():
        found = {}
        for row in model.objects.filter(firm=None):
            found[row.key] = row
        if firm_id:
            for row in model.objects.filter(firm_id=firm_id):
                found[row.key] = row
        return list(found.values())
    return held(("tds rows", model.__name__, firm_id), read)


def rules(firm_id, day: dt.date, purpose: str = "") -> list[TdsRule]:
    code = on(day).code
    return [r for r in rows(TdsRule, firm_id) if r.law == code and r.holds(day) and (not purpose or purpose in r.forms)]


def loaded(firm_id, day: dt.date) -> bool:
    """Whether there are rates for the day at all. A year without them is typed by hand, never guessed."""
    return any(r.rate is not None for r in rules(firm_id, day))


def param(parameter: str, day: dt.date, firm_id=None, option: str = "") -> Decimal | None:
    """The figure on the day, or None if the rule is not in force then. An option without a figure of its own has the general one."""
    for wanted in dict.fromkeys((option, "")):
        found = [r for r in rows(TdsParam, firm_id) if r.parameter == parameter and r.option == wanted and r.holds(day)]
        if found:
            return max(found, key=lambda r: r.valid_from).value
    return None


def need(parameter: str, day: dt.date, firm_id=None, option: str = "") -> Decimal:
    value = param(parameter, day, firm_id, option)
    if value is None:
        raise BusinessRuleError(f"No '{parameter}' is entered for {day:%d-%m-%Y}. Add it under Rates and dates.", code="no_rule")
    return value


# ---------------------------------------------------------------- the official code lists

def codes(kind: str, law: str, purpose: str = "") -> list[TdsCode]:
    def read():
        found: dict = {}
        for row in TdsCode.objects.all():
            found.setdefault((row.kind, row.law), []).append(row)
        return found
    return [c for c in held("tds codes", read).get((kind, law), []) if c.purpose in ("", purpose)]


def links(law: str) -> dict:
    """The pages of the portals: code -> {label, url}."""
    return {c.code: {"label": c.group, "url": c.name} for c in codes("LINK", law)}


def same_number(kind: str, law_code: str, code: str, purpose: str = "") -> str:
    """A code as the list of this Act writes it: 1 there is 01 in the other one. One the list does not have stays as it is."""
    if not code or not code.isdigit():
        return code
    return next((c.code for c in codes(kind, law_code, purpose) if c.code.isdigit() and int(c.code) == int(code)), code)


def code_name(kind: str, law: str, code: str, purpose: str = "") -> str:
    return next((c.name for c in codes(kind, law, purpose) if c.code == code), "")


def sections(firm_id, purpose: str, day: dt.date) -> list[dict]:
    """What can be picked as section or payment code: the rules of the day, and for a year without rates the official list."""
    law = on(day)
    out, seen = [], set()
    for r in rules(firm_id, day, purpose):
        if not r.code or r.code in seen:
            continue
        seen.add(r.code)
        out.append({"code": r.code, "label": r.label, "section": r.section, "table": r.table_ref, "name": r.short, "old": r.old_section})
    for c in codes("SECTION", law.code, purpose):
        if c.code not in seen:
            seen.add(c.code)
            out.append({"code": c.code, "label": c.code, "section": c.group, "table": "", "name": c.name[:160], "old": ""})
    return out


def label_of(firm_id, code: str, day: dt.date, purpose: str = "") -> str:
    """94C -> 194C; 1023 stays 1023."""
    return next((s["label"] for s in sections(firm_id, purpose or SALARY, day) if s["code"] == code), code)


# ---------------------------------------------------------------- by when

def due(firm_id, what: str, purpose: str, period: Period, government: bool = False) -> dt.date | None:
    """The day by which something has to be done for a month or a quarter. None: no date is loaded for this case."""
    month, quarter = period.end.month, period.quarter
    fitting = [r for r in rows(TdsDueDate, firm_id) if r.what == what and r.holds(period.end) and r.purpose in ("", purpose) and r.quarter in (0, quarter) and r.month in (0, month)
               and r.group in (("GOVT", "") if government else ("",)) and r.only_for in (None, period.end)]
    if government and what == TdsDueDate.DEPOSIT and not any(r.group == "GOVT" for r in fitting):
        return None  # government deductors have other dates; none is loaded yet
    if not fitting:
        return None
    best = max(fitting, key=lambda r: (r.only_for is not None, r.group == "GOVT", bool(r.purpose), r.month > 0, r.quarter > 0, r.valid_from))
    if best.date:
        return best.date
    start = due(firm_id, best.after, purpose, period, government) if best.after else period.end
    if start is None:
        return None
    if best.months_later:
        return day_of(month_start(start, best.months_later), best.day)
    return start + dt.timedelta(days=best.days_later)
