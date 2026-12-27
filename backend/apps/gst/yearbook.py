"""
The returns and statements of one year in one list: which of them are here, which are filed, and what the portal has still
to be asked for. The annual return is made of them.

One is asked for at a time. The browser goes down the list; it stops where somebody has to sign in, or where the portal
refuses. Where this installation has no way to the portal, each period can be opened and its file imported.
"""
from __future__ import annotations

from django.db.models import Max
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.imports.models import StagedImport

from . import entries, reconcile, registrations, services, yearend
from .intake import fetching
from .models import DOWNLOAD, FORM_NAMES, PROCESSED, GstPortalRequest, GstRegistration
from .periods import YEAR, Period
from .reading import reading

SALES, SUMMARY = ("GSTR1", "IFF"), "GSTR3B"
STATEMENTS = ("GSTR2B", "GSTR2A")
FORMS = (*SALES, SUMMARY, *STATEMENTS)
KIND = {"GSTR1": "GSTR1_JSON", "IFF": "GSTR1_JSON", "GSTR2B": "GSTR2B_JSON", "GSTR2A": "GSTR2A_JSON"}


def of_year(reg: GstRegistration, year: Period) -> dict:
    with reading():
        return _of_year(reg, year)


def _of_year(reg, year) -> dict:
    today = timezone.localdate()
    returns = {(r.form, r.period_start, r.period_end): r for r in yearend._in(reg, year.start, year.end, *SALES, SUMMARY)}
    asked = {(r["form"], r["period_start"], r["period_end"]): r["at"] for r in GstPortalRequest.objects.filter(registration=reg, direction=DOWNLOAD, status=PROCESSED, period_start__gte=year.start, period_end__lte=year.end)
             .order_by().values("form", "period_start", "period_end").annotate(at=Max("completed_at"))}
    open_ = {(i.form, i.period_start, i.period_end): i for i in reg.imports.filter(kind__in=set(KIND.values()), status__in=("waiting", "parsed", "refused"), period_start__gte=year.start, period_end__lte=year.end).order_by("created_at")}
    posted = {(r["kind"], r["period_start"], r["period_end"]): r["at"] for r in StagedImport.objects.filter(registration=reg, kind__in=("GSTR2B_JSON", "GSTR2A_JSON"), status="posted").order_by()
              .values("kind", "period_start", "period_end").annotate(at=Max("created_at"))}
    in_2b, why, rows = reconcile.periods_fetched(reg), {f: fetching.why_not(reg, f) for f in FORMS}, []
    for d in registrations.dues(reg, year.start, year.end):
        if d.form not in FORMS or d.period.start > today:
            continue
        key = (d.form, d.period.start, d.period.end)
        ret, waits = returns.get(key), open_.get(key)
        if d.form in STATEMENTS:
            at = posted.get((KIND[d.form], *key[1:]))
            here = at is not None or d.form == "GSTR2B" and key[1:] in in_2b
        else:
            at, here = asked.get(key), ret is not None and bool(entries.tables_of(ret) or ret.filed_on)
            if d.form in SALES and ret is not None and ret.portal_read_at:
                at = ret.portal_read_at
        rows.append({"form": d.form, "name": FORM_NAMES[d.form], "period": d.period.label, "on": d.period.end, "type": d.period.type, "return": ret.id if ret else None, "filed_on": ret.filed_on if ret else None, "arn": ret.arn if ret else "",
                     "here": here, "read_at": at, "import": waits.id if waits else None, "import_status": waits.get_status_display() if waits else "", "over": d.period.end < today,
                     "can": not why[d.form] and d.period.end < today, "why": why[d.form] or ("" if d.period.end < today else f"The period runs until {d.period.end:%d-%m-%Y}.")})
    rows.sort(key=lambda r: (FORMS.index("GSTR1" if r["form"] == "IFF" else r["form"]), r["on"], r["form"]))
    missing = [r for r in rows if r["over"] and not r["here"]]
    return {"fy": year.financial_year, "rows": rows, "missing": len(missing), "unfiled": sum(r["form"] in (*SALES, SUMMARY) and r["over"] and not r["filed_on"] and r["form"] != "IFF" for r in rows),
            "not_connected": next((w for w in why.values() if w), ""), "groups": [{"key": "SALES", "label": "GSTR-1", "forms": SALES}, {"key": "3B", "label": "GSTR-3B", "forms": (SUMMARY,)}, {"key": "2B", "label": "GSTR-2B", "forms": ("GSTR2B",)}, {"key": "2A", "label": "GSTR-2A", "forms": ("GSTR2A",)}]}


def fetch(reg: GstRegistration, form: str, day, user) -> dict:
    """Asks the portal for one of them, outside of a transaction. {"import"} for what is looked through before it goes in,
    {"done"} for GSTR-3B, whose figures are shown beside the ones here; or {"waiting"}: somebody has to sign in."""
    if form not in FORMS:
        raise BusinessRuleError(f"form: {', '.join(FORMS)}.")
    if registrations.find_due(reg, form, day).period.end >= timezone.localdate():
        raise BusinessRuleError(f"{FORM_NAMES[form]}: that period is not over yet.")
    if form in KIND:
        return fetching.ask(reg, form, day, KIND[form], user)
    why = fetching.why_not(reg, form)
    if why:
        raise BusinessRuleError(why, code="not_connected")
    ret = registrations.open_return(reg, form, day)
    return services.start({"do": services.FETCH, "ret": ret.id, "dataset": "MAIN"}, user)
