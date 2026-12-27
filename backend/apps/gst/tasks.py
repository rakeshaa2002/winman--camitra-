"""
Forms that are filled in on the portal itself. Here they are tasks: client, period, due date, status, the acknowledgement
number and the documents. The forms are not built.

  TDS & TCS credit   every period in which somebody deducted or collected tax: accepted before the tax is paid
  ITC-01             within so many days after a taxpayer became eligible for the credit of its stock
  ITC-04             goods sent for job work, for a half-year or a year, by the turnover of the year before
  GSTR-10            the final return after a cancellation
  DRC-01B, DRC-01C   the answer to a notice about a difference between the returns

When each is due is worked out from the rule table and can be changed: the portal, or an extension, may say something else.
Every one of these dates waits for the approval of a CA.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import compare, entries, registrations, rules
from .certify import KINDS as PDF_AND_JPEG
from .models import COMPOSITION, REGULAR, GstInwardDocument, GstRegistration, GstReturn, GstTask, GstTaskFile
from .periods import MONTH, YEAR, Period, day_of, financial_year, month_start
from .reading import reading

T = GstTask
ONE_DAY = dt.timedelta(days=1)
FILES = {**PDF_AND_JPEG, b"\x89PNG": ("image/png", ".png")}
MOST_FILES = 10
CA = "CA to confirm"


@dataclass(frozen=True)
class Kind:
    name: str
    about: str
    where: str  # on the portal
    event: str = ""  # what the day is called that the due date is counted from
    notice: bool = False
    law: str = ""


KINDS = {
    T.TDS_TCS: Kind("TDS & TCS credit received", "Tax that customers deducted (TDS) or an e-commerce operator collected (TCS). It reaches the electronic cash ledger only after it was accepted and this statement was filed.",
                    "Services > Returns > Returns Dashboard > TDS and TCS credit received", law="S.51 and 52. No due date of its own: before the tax of the period is paid"),
    T.ITC01: Kind("ITC-01", "Credit of the stock on the day before a taxpayer became eligible: newly registered, left the composition scheme, or an exempt supply became taxable.",
                  "Services > Returns > ITC Forms > ITC-01", "Eligible for the credit from", law="S.18(1), rule 40"),
    T.ITC04: Kind("ITC-04", "Goods sent to a job worker and received back. Only for a client who sends goods for job work.", "Services > Returns > ITC Forms > ITC-04", law="Rule 45(3)"),
    T.GSTR10: Kind("GSTR-10", "Final return of a regular taxpayer whose registration was cancelled or surrendered: the stock on that day and the tax on it.",
                   "Services > Returns > Final Return", "Cancelled on, or date of the order if that is later", law="S.45, rule 81"),
    T.DRC01B: Kind("DRC-01B: respond to liability mismatch", "The department asks why GSTR-1 declares more tax than GSTR-3B. Pay the difference with DRC-03, or give the reason. Without an answer the next GSTR-1 or IFF is blocked.",
                   "Services > Returns > Return Compliance > Liability Mismatch (DRC-01B)", "Notice received on", True, "Rule 88C, rule 59(6)"),
    T.DRC01C: Kind("DRC-01C: respond to ITC mismatch", "The department asks why GSTR-3B takes more credit than GSTR-2B has. Pay the difference with DRC-03, or give the reason. Without an answer the next GSTR-1 or IFF is blocked.",
                   "Services > Returns > Return Compliance > ITC Mismatch (DRC-01C)", "Notice received on", True, "Rule 88D, rule 59(6)"),
}
ON_A_DAY = (T.ITC01, T.GSTR10)  # they have no period, only the day it is about


def span_label(start: dt.date, end: dt.date) -> str:
    if start == end:
        return f"{start:%d-%m-%Y}"
    for type_ in (MONTH, YEAR):
        whole = Period.containing(type_, start)
        if (whole.start, whole.end) == (start, end):
            return whole.label
    return f"{start:%b}-{end:%b %Y}" if start.year == end.year else f"{start:%b %Y}-{end:%b %Y}"


# ---------------------------------------------------------------- for which periods, and until when

def _of_summaries(reg, year: Period) -> list[tuple[dt.date, dt.date]]:
    return [(d.period.start, d.period.end) for d in registrations.dues(reg, year.start, year.end) if d.form == "GSTR3B" and d.period.start <= timezone.localdate()]


def _of_job_work(reg, year: Period) -> tuple[list, str]:
    """The half-years or the year, by the turnover of the year before. Both, while it is not known."""
    since = rules.since("itc04_due_day")
    if since is None or year.end < since:
        return [], f"ITC-04 is followed here for periods from {since:%d-%m-%Y} on." if since else ""
    first, half = max(year.start, since), month_start(year.start, 6)
    halves, limit = [*([(first, half - ONE_DAY)] if first < half else []), (max(first, half), year.end)], rules.value("itc04_half_year_above", first)
    before = financial_year(year.start - ONE_DAY)
    amount = registrations.turnover(reg, before)
    if amount is None:
        return list(dict.fromkeys([*halves, (first, year.end)])), f"For each half-year if the turnover of FY {before} was above Rs {rules.rupees(limit)}, otherwise for the year. That turnover has not been read from the portal: choose."
    return (halves if amount > limit else [(first, year.end)]), f"Turnover of FY {before}: Rs {rules.rupees(amount)}. For each half-year above Rs {rules.rupees(limit)}, otherwise for the year."


def due_of(reg, kind: str, end: dt.date, event: dt.date | None) -> dt.date | None:
    """What the rules say. None: it cannot be said yet."""
    if kind == T.TDS_TCS:
        year = Period.containing(YEAR, end)
        return next((d.due_date for d in registrations.dues(reg, year.start, year.end) if d.form == "GSTR3B" and d.period.end == end), None)
    if kind == T.ITC04:
        return day_of(month_start(end, 1), int(rules.value("itc04_due_day", end)))
    if event is None:
        return None
    if kind == T.ITC01:
        return event + dt.timedelta(days=int(rules.value("itc01_days", event)))
    if kind == T.GSTR10:
        return day_of(month_start(event, int(rules.value("gstr10_months", event))), event.day)
    return event + dt.timedelta(days=int(rules.value("notice_reply_days", event, kind)))


def kinds(reg: GstRegistration, day: dt.date) -> list[dict]:
    """What can be followed for this GSTIN in the year of that day, each with its periods."""
    with reading():
        year, out = Period.containing(YEAR, day), []
        for kind, k in KINDS.items():
            spans, note = _of_job_work(reg, year) if kind == T.ITC04 else ([] if kind in ON_A_DAY else _of_summaries(reg, year), "")
            out.append({"kind": kind, "name": k.name, "about": k.about, "where": k.where, "law": k.law, "event": k.event, "notice": k.notice, "on_a_day": kind in ON_A_DAY, "note": note, "fy": year.financial_year,
                        "periods": [{"start": a, "end": b, "label": span_label(a, b), "due_date": None if k.event else due_of(reg, kind, b, None)} for a, b in spans]})
        return out


# ---------------------------------------------------------------- what is probably needed

def hints(reg: GstRegistration, period: Period) -> list[dict]:
    """Tasks nobody has entered although something here says they are due."""
    there = {(t.kind, t.period_start, t.period_end) for t in reg.tasks.all()}
    out = []

    def say(kind, start, end, text, event=None):
        if (kind, start, end) not in there:
            out.append({"kind": kind, "name": KINDS[kind].name, "start": start, "end": end, "label": span_label(start, end), "event_on": event, "text": text})
    if reg.status == "CANCELLED" and reg.valid_to:
        span = reg.type_on(reg.valid_to)
        if span and span.tax_payer_type == REGULAR:
            say(T.GSTR10, reg.valid_to, reg.valid_to, f"{reg.gstin} is cancelled with its last day on {reg.valid_to:%d-%m-%Y}. The final return is GSTR-10. If the order of the cancellation is of a later day, enter that one.", reg.valid_to)
    spans = sorted(reg.type_spans.all(), key=lambda s: s.valid_from)
    year = Period.containing(YEAR, period.start)
    for before, after in zip(spans, spans[1:]):
        if before.tax_payer_type == COMPOSITION and after.tax_payer_type == REGULAR and year.holds(after.valid_from):
            say(T.ITC01, after.valid_from, after.valid_from, f"It left the composition scheme: from {after.valid_from:%d-%m-%Y} it is a regular taxpayer and can take the credit of its stock (s.18(1)(c)).", after.valid_from)
    summary = next((p for p in _of_summaries(reg, year) if period.type != YEAR and p[0] <= period.start and period.end <= p[1]), None)
    if summary:
        D = GstInwardDocument
        if D.objects.filter(registration=reg, doc_kind="TDS", period_start__lte=summary[1], period_end__gte=summary[0], source__in=(D.S2A, D.S2B)).exists():
            say(T.TDS_TCS, *summary, "GSTR-2A or GSTR-2B of this period has tax deducted or collected (TDS / TCS). Accept it on the portal to have it in the cash ledger.")
        ret = GstReturn.objects.filter(registration=reg, form="GSTR3B", period_start=summary[0], period_end=summary[1], filed_on__isnull=False).select_related("registration").first()
        for t in compare.comparison(reg, ret.period)["tables"] if ret else []:
            if t["level"] == "error":
                say(t["notice"].replace("-", ""), *summary, f"{ret} is filed, and the returns still differ ({t['about']}). If a notice in {t['notice']} comes, enter it here: the answer has a time limit.")
    return out


# ---------------------------------------------------------------- entering and changing one

def _arn(value) -> str:
    arn = str(value or "").strip().upper()
    if not arn:
        raise BusinessRuleError("Acknowledgement No. (ARN): the number the portal gave when it was filed.")
    if len(arn) > T._meta.get_field("arn").max_length or not arn.isalnum():
        raise BusinessRuleError(f"Acknowledgement No.: up to {T._meta.get_field('arn').max_length} letters and digits.")
    return arn


def _short(data, name: str, now: str) -> str:
    text = entries.writable(str(data.get(name, now) or "")).strip()
    most = T._meta.get_field(name).max_length
    if len(text) > most:
        raise BusinessRuleError(f"Up to {most} letters.")
    return text


@transaction.atomic
def save(reg: GstRegistration, data: dict, task: GstTask | None = None) -> GstTask:
    """A new one: {kind, start, end or event_on}. What is not in data stays."""
    new = task is None
    task = T(firm=reg.firm, registration=reg, kind=str(data.get("kind") or "")) if new else T.objects.select_for_update().get(pk=task.pk)
    if task.kind not in KINDS:
        raise BusinessRuleError(f"kind: {', '.join(KINDS)}.")
    k = KINDS[task.kind]
    proposed = None if new else due_of(reg, task.kind, task.period_end, task.event_on)
    if "event_on" in data:
        task.event_on = entries._day(data["event_on"], k.event) if data["event_on"] else None
    if k.event and task.event_on is None:
        raise BusinessRuleError(f"{k.event}: enter the day.")
    if task.event_on and task.event_on > timezone.localdate() and k.notice:
        raise BusinessRuleError(f"{k.event}: not a day in the future.")
    if task.kind in ON_A_DAY:
        if not reg.valid_from <= task.event_on:
            raise BusinessRuleError(f"{k.event}: {reg.gstin} is registered from {reg.valid_from:%d-%m-%Y} on.")
        task.period_start = task.period_end = task.event_on
    elif new or "start" in data:
        start, end = entries._day(data.get("start"), "Period"), entries._day(data.get("end"), "Period")
        year = Period.containing(YEAR, start)
        if (start, end) not in (_of_job_work(reg, year)[0] if task.kind == T.ITC04 else _of_summaries(reg, year)):
            raise BusinessRuleError(f"{k.name}: {span_label(start, end)} is not a period of it.", code="period")
        task.period_start, task.period_end = start, end
    if k.notice and task.event_on <= task.period_end:
        raise BusinessRuleError(f"{k.event}: after the end of the period, {task.period_end:%d-%m-%Y}.")
    now = due_of(reg, task.kind, task.period_end, task.event_on)
    if data.get("due_date"):
        task.due_date = entries._day(data["due_date"], "Due date")
    elif new or "due_date" in data or task.due_date == proposed:  # nobody had typed another one: it moves with what it is counted from
        task.due_date = now
    task.reference, task.note = _short(data, "reference", task.reference), _short(data, "note", task.note)
    _state(task, data)
    if T.objects.filter(registration=reg, kind=task.kind, period_start=task.period_start, period_end=task.period_end).exclude(pk=task.pk).exists():
        raise BusinessRuleError(f"{k.name} for {span_label(task.period_start, task.period_end)} is in the list already.", code="there")
    task.save()
    return task


def _state(task: GstTask, data: dict):
    status = str(data.get("status") or task.status)
    if status not in dict(T.STATES):
        raise BusinessRuleError(f"status: {', '.join(s for s, _ in T.STATES)}.")
    if status == T.FILED:
        day = entries._day(data.get("filed_on") or task.filed_on, "Filed on")
        first = task.event_on or task.period_end
        if not first <= day <= timezone.localdate():
            raise BusinessRuleError(f"Filed on: from {first:%d-%m-%Y} on, and not in the future.")
        task.filed_on, task.arn = day, _arn(data.get("arn", task.arn))
    else:
        if status == T.NOT_NEEDED and not task.note:
            raise BusinessRuleError("Say in the note why it is not needed.")
        task.filed_on, task.arn = None, ""
    task.status = status


@transaction.atomic
def remove(task: GstTask):
    if task.status == T.FILED:
        raise BusinessRuleError("It is recorded as filed. Set it to Open first if that was a mistake.")
    if task.files.exists():
        raise BusinessRuleError("There are documents with it. Take them away first, or say 'Not needed' and why.")
    task.delete()


def attach(task: GstTask, raw: bytes, name: str) -> GstTaskFile:
    kind = next((k for start, k in FILES.items() if raw.startswith(start)), None)
    if kind is None:
        raise BusinessRuleError("A PDF, JPEG or PNG file.", code="kind")
    if task.files.count() >= MOST_FILES:
        raise BusinessRuleError(f"At most {MOST_FILES} documents. Take one away first.")
    clean = re.sub(r"[^\w .()-]", "_", entries.writable(name)).strip()[-GstTaskFile._meta.get_field("name").max_length:]
    return GstTaskFile.objects.create(task=task, name=clean or task.kind + kind[1], content_type=kind[0], size=len(raw), raw=raw)


# ---------------------------------------------------------------- for the screens

def as_json(t: GstTask) -> dict:
    today, k = timezone.localdate(), KINDS[t.kind]
    waiting = t.status == T.OPEN and t.due_date is not None
    return {"id": t.id, "kind": t.kind, "name": k.name, "where": k.where, "registration": t.registration_id, "gstin": t.registration.gstin, "client": t.registration.client_id, "client_name": t.registration.client.name,
            "start": t.period_start, "end": t.period_end, "label": span_label(t.period_start, t.period_end), "event": k.event, "event_on": t.event_on, "due_date": t.due_date, "status": t.status, "status_label": t.get_status_display(),
            "late": waiting and t.due_date < today, "days": (t.due_date - today).days if waiting else None, "filed_on": t.filed_on, "arn": t.arn, "reference": t.reference, "note": t.note,
            "files": [{"id": f.id, "name": f.name, "size": f.size, "at": f.created_at} for f in t.files.all()]}


def _with_all(tasks):
    return tasks.select_related("registration__client").prefetch_related(Prefetch("files", GstTaskFile.objects.defer("raw")))


def of_reg(reg: GstRegistration, period: Period) -> dict:
    with reading():
        return {"tasks": [as_json(t) for t in _with_all(reg.tasks)], "kinds": kinds(reg, period.start), "hints": hints(reg, period), "on": period.end, "period": period.label, "flag": CA}


def of_firm(firm, status: str = "", kind: str = "") -> dict:
    """Every client of the firm: what is open first, the oldest due date first."""
    mine = T.objects.filter(firm=firm)
    counts = {s: 0 for s, _ in T.STATES}
    for s in mine.values_list("status", flat=True):
        counts[s] += 1
    some = mine.filter(**({"status": status} if status in counts else {}), **({"kind": kind} if kind in KINDS else {}))
    rows = [as_json(t) for t in _with_all(some)[:MOST]]
    return {"rows": rows, "counts": counts, "late": mine.filter(status=T.OPEN, due_date__lt=timezone.localdate()).count(), "more": max(0, some.count() - MOST), "kinds": [{"kind": k, "name": v.name} for k, v in KINDS.items()], "flag": CA}


MOST = 500


def counts(reg: GstRegistration) -> dict:
    """For the button on the return screen."""
    due = list(reg.tasks.filter(status=T.OPEN).values_list("due_date", flat=True))
    return {"open": len(due), "late": sum(d is not None and d < timezone.localdate() for d in due)}
