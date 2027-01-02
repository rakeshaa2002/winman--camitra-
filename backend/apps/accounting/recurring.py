"""
Recurring invoices, expenses, bills and journals (brief, D14, D19, D24, D25): on their day the next one is made out of the profile. The
profile itself has no entry. `manage.py accounting_daily` calls due() for each client.

It is saved like a person saves it, in the name of whoever made the profile: with the same checks, and it waits for approval where
theirs would. An invoice is a draft or goes to the mails that are ready, as the profile says; a bill is a draft, because the number on
the vendor's paper is not known yet; an expense and a journal are booked. What cannot be booked becomes a draft, with a message:
an expense of a vendor, for example, as long as nobody typed the number of the vendor's invoice.
"""
from __future__ import annotations

import calendar
import datetime as dt
import re

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.core.models import User

from . import forms, rules, store
from .access import Access
from .books import Books, day, live
from .lists import PG
from .models import Document
from .text import date

ONE = dt.timedelta(1)
MADE = {"recinvoice": "invoices", "recbill": "bills", "recexpense": "expenses", "journal": "journals"}
AT_MOST = 12  # of one profile in one run
UNITS = ("Days", "Weeks", "Months", "Years")


def custom(n, unit: str) -> str:
    n = str(n or "").strip()
    if not re.fullmatch(r"[1-9]\d{0,2}", n) or unit not in UNITS:
        forms.stop("Say after how many days, weeks, months or years it is repeated", "Custom: every")
    return f"Every {n} {unit}"


def step(on: dt.date, freq: str, first: int = 0) -> dt.date:
    """The next day. `first` is the day of the month it began on, so that the 31st comes back after a short month."""
    m = re.fullmatch(r"(?:Every )?(\d+)? ?(Day|Week|Month|Year)s?", freq or "")
    n, unit = (int(m[1] or 1), m[2]) if m else (1, "Month")
    if unit in ("Day", "Week"):
        return on + dt.timedelta(n * (7 if unit == "Week" else 1))
    k = on.year * 12 + on.month - 1 + n * (12 if unit == "Year" else 1)
    return dt.date(k // 12, k % 12 + 1, min(first or on.day, calendar.monthrange(k // 12, k % 12 + 1)[1]))


def profiles(b: Books) -> list[Document]:
    return [x for x in Document.objects.filter(book=b.book, kind__in=MADE, data__has_key="nextd").select_related("created_by").order_by("id")
            if (x.status == "Active" if x.kind != "journal" else live(x) and x.data.get("freq"))]


def _person(b: Books, x: Document) -> User | None:
    """Who made the profile; when they have left, a partner or a manager of the firm."""
    if x.created_by_id and x.created_by.is_active:
        return x.created_by
    return User.objects.filter(firm=b.book.client.firm, is_active=True, role__in=("partner", "reviewer")).order_by("role", "id").first()


def due(b: Books) -> int:
    """Everything whose day has come. Answers how many documents were made."""
    n = 0
    for x in profiles(b):
        user = _person(b, x)
        if user is None:
            continue
        a = Access(user, b.book)
        if x.kind != "journal" and not a.on(PG[x.kind]):
            continue
        for _ in range(AT_MOST):
            on, end = day(x.data.get("nextd")), day(x.data.get("exp") or None)
            if on is None or on > b.today or (end and on > end):
                break
            if not _one(b, a, x, on):
                break
            n += 1
            x = Document.objects.select_related("created_by").get(pk=x.pk)
        on, end = day(x.data.get("nextd")), day(x.data.get("exp") or None)
        if end and on and on > end:
            if x.kind == "journal":
                store.change(b, x, nextd=None, freq=None)
            else:
                store.change(b, x, status="Expired")
            store.log(b, "action", f"{x.data.get('profile') or x.number}: the last one was made, it ended on {date(end)}", PG[x.kind], x.key, x.number)
    return n


def _one(b: Books, a: Access, x: Document, on: dt.date) -> bool:
    page, name = MADE[x.kind], x.data.get("profile") or x.number
    wanted = {"invoices": "Save as Draft" if "Draft" in str((x.data.get("v") or {}).get("What to do with each new invoice") or "Draft") else "Save and Send", "bills": "Save as Draft", "expenses": "Save", "journals": "Save and Publish"}[page]
    why = ""
    for button in dict.fromkeys((wanted, "Save as Draft")):
        try:
            with transaction.atomic():
                doc = _make(b, a, x, on, page, button)
                break
        except forms.Ask as e:
            why = why or str(e.answer.get("text") or e.answer.get("title") or "a question has to be answered")
        except BusinessRuleError as e:
            why = why or str(e)
        b.load()
    else:
        rules.notice(b, f"Recurring {date(on)}", f"{name}: the entry of {date(on)} could not be made. {why}", PG[x.kind], x.key)
        return False
    if why:
        rules.notice(b, f"Recurring {date(on)}", f"{name}: the entry of {date(on)} is a draft. {why}", page, doc.key)
    store.change(b, x, last=str(on), nextd=str(step(on, x.data.get("freq") or "Month", x.data.get("dom") or x.date.day)))
    store.log(b, "create", f"{doc.number or 'A draft'} was made from {name}", page, doc.key, doc.number)
    return True


def _make(b: Books, a: Access, x: Document, on: dt.date, page: str, button: str) -> Document:
    from . import save as saving
    s = forms.start(b, a, page, {"from": x.key, "date": str(on)})
    got = saving.save(b, a, s, button, [], "")
    doc = b.document(got["key"])
    if page == "journals":
        store.change(b, doc, src=x.key)
    if button == "Save and Send" and live(doc):
        subject, text = rules.template(b, "Recurring Invoice", "Invoice %InvoiceNumber% from %CompanyName%", "Dear %CustomerName%,\n\nPlease find our invoice %InvoiceNumber% of %InvoiceDate% for %Total%.\n\n%CompanyName%")
        rules.ready(b, "Recurring Invoice", b.party_of[doc.party_id].data.get("email") or "", rules.put_in(b, subject, doc), rules.put_in(b, text, doc), "invoices", doc.key)
    return doc


__all__ = ["custom", "due", "profiles", "step"]
