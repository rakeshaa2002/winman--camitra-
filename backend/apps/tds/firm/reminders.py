"""
Reminders of TDS work, as alerts of the software (filing/alerts.py): on the screen, and by e-mail where a mail server is set up.

Each person gets one message for one last day, about all their TANs, not one for each TAN. How many days before it comes is data
(remind_before_... under Rates and dates). When a later message comes, or when the work is done, the earlier one goes away by itself. What is
late comes in one message for each kind of work, and again only when another last day has passed.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core import clock
from apps.core.reading import one_job
from apps.filing import alerts
from apps.filing.models import Alert
from apps.gst.rules import rupees

from .. import law
from ..models import TdsParam
from .dues import CERTIFICATE, DEPOSIT, REQUEST, STATEMENT, Due, Office

OURS = "tds:"
LATE = "late"
PARAM = {DEPOSIT: "remind_before_deposit", STATEMENT: "remind_before_statement", CERTIFICATE: "remind_before_certificate"}
LINK = {DEPOSIT: "/tds?show=deposit", STATEMENT: "/tds?show=return", CERTIFICATE: "/tds?show=certificates", REQUEST: "/tds/status"}
NAMES = 3  # how many clients a message names


def leads(firm_id, what: str, day: dt.date) -> list[int]:
    """How many days before the last day a reminder comes."""
    return sorted({int(r.value) for r in law.rows(TdsParam, firm_id) if r.parameter == PARAM[what] and r.holds(day) and r.value and r.value > 0})


def _who(dues: list[Due]) -> str:
    names = list(dict.fromkeys(d.client for d in dues))
    return ", ".join(names[:NAMES]) + (f" and {len(names) - NAMES} more" if len(names) > NAMES else "")


def _forms(dues: list[Due]) -> str:
    return ", ".join(sorted({f"Form {d.form}" for d in dues if d.form}))


def _what(what: str, dues: list[Due]) -> str:
    n = len(dues)
    if what == DEPOSIT:
        periods = sorted({d.period for d in dues}, key=lambda p: next(d.fy + str(d.quarter) for d in dues if d.period == p))
        return f"TDS of {' and '.join(periods[:2])}{' and others' if len(periods) > 2 else ''}: {rupees(sum(d.amount for d in dues))} to deposit"
    if what == STATEMENT:
        return f"{_forms(dues)}: {n} return{'' if n == 1 else 's'} to file"
    if what == CERTIFICATE:
        count = sum(d.count for d in dues)
        return f"{_forms(dues)}: {count} certificate{'' if count == 1 else 's'} to give"
    return f"TRACES: {n} request{'' if n == 1 else 's'} or return{'' if n == 1 else 's'} to look at"


def _messages(firm, today: dt.date) -> dict[tuple[int | None, str], dict]:
    """{(person, subject): the message}, as it should be on the day."""
    groups: dict = defaultdict(list)
    for d in Office(firm).everything():
        if d.day is None:
            continue
        if d.what == REQUEST:
            if d.day <= today:
                groups[(d.who, d.what, LATE)].append(d)
        elif d.late(today):
            groups[(d.who, d.what, LATE)].append(d)
        else:
            groups[(d.who, d.what, d.day)].append(d)
    out = {}
    for (who, what, day), dues in groups.items():
        last = max(d.day for d in dues)
        link = dues[0].link if len(dues) == 1 else "/tds/by-pan" if all(d.more.get("by_pan") for d in dues) else LINK[what]
        if what == REQUEST:
            about = ", ".join(sorted({d.more["about"] for d in dues}))
            out[(who, f"{OURS}{what}:{last}")] = {"text": f"{_what(what, dues)} ({about}). {_who(dues)}.", "act_by": None, "link": link}
        elif day == LATE:
            first = min(d.day for d in dues)
            since = f"the last day was {first:%d-%m-%Y}" if first == last else f"the last days were between {first:%d-%m-%Y} and {last:%d-%m-%Y}"
            out[(who, f"{OURS}{what}:{LATE}:{last}")] = {"text": f"Late. {_what(what, dues)}; {since}. {_who(dues)}.", "act_by": last, "link": link}
        else:
            fitting = [n for n in leads(firm.pk, what, today) if (day - today).days <= n]
            if fitting:
                out[(who, f"{OURS}{what}:{day}:{min(fitting)}")] = {"text": f"{_what(what, dues)} by {day:%d-%m-%Y}. {_who(dues)}.", "act_by": day, "link": link}
    return out


@transaction.atomic
def run(firm, today: dt.date | None = None) -> dict:
    """Brings the reminders of a firm up to the day. Running it twice changes nothing."""
    with one_job():
        wanted, new = _messages(firm, today or clock.today()), 0
    held = {(a.to_user_id, a.subject): a for a in Alert.objects.filter(firm=firm, computation=None, subject__startswith=OURS)}
    for (who, subject), m in wanted.items():
        a = held.get((who, subject))
        if a is None:
            alerts.raise_for(firm, who, subject, **m)
            new += 1
        elif a.seen_at is None and (a.text, a.link) != (m["text"][:400], m["link"]):
            a.text, a.link = m["text"][:400], m["link"]
            a.save()
    gone = [a for key, a in held.items() if a.seen_at is None and key not in wanted]
    for a in gone:  # done, or a later message has taken its place
        a.seen_at = timezone.now()
        a.save()
    return {"new": new, "gone": len(gone), "open": sum(1 for key in wanted if key not in held or held[key].seen_at is None)}


def waiting(firm, user=None):
    """What a person has not marked as seen: their own messages, and those for TANs without a person in charge. No user: of everybody."""
    found = Alert.objects.filter(firm=firm, computation=None, subject__startswith=OURS, seen_at=None).select_related("to_user", "firm")
    return found.filter(Q(to_user=user) | Q(to_user=None)) if user else found


def as_json(a: Alert, today: dt.date) -> dict:
    return {"id": a.pk, "text": a.text, "act_by": a.act_by, "late": bool(a.act_by and a.act_by < today), "link": a.link, "to": a.to_user_id, "to_name": str(a.to_user or ""), "emailed_at": a.emailed_at, "email_note": a.email_note}
