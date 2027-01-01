"""
The law tables (rates, limits, the rows of the sheet, forms, due dates) are the same for the whole of a request, so each is
read once in it:

  law(key, make)     # make() the first time in a request, the same answer after that

Nothing is kept from one request to the next, and what is kept is dropped the moment a law table is saved: a rate that was
changed is never worked with in its old form. Outside a request law() always reads afresh.

What law() returns is shared by everyone who asks: read it, do not change it.
"""
from contextlib import contextmanager
from contextvars import ContextVar

LAW = {"taxrules": ("TaxYear", "TaxYearParam", "HeadRule", "SectionRef"), "computation": ("SheetNode", "StatusHead"), "filing": ("ItrForm", "ItrField"), "documents": ("ValidationRule",),
       "gst": ("GstRateParam", "GstState", "GstFormRule", "GstDueDate", "GstListItem"),
       "accounting": ("AcSpec",),
       "tds": ("TdsLaw", "TdsForm", "TdsRule", "TdsParam", "TdsDueDate", "TdsCode", "TdsRight", "TdsLayout", "TdsScreenRow", "TdsListItem", "TdsMenuEntry")}

_held: ContextVar[dict | None] = ContextVar("law_of_the_request", default=None)


@contextmanager
def one_request():
    token = _held.set({})
    try:
        yield
    finally:
        _held.reset(token)


@contextmanager
def one_job():
    """The same for a job that no page asked for (the daily run): the law tables are read once in it. Inside a request it shares what is there."""
    if _held.get() is not None:
        yield
        return
    with one_request():
        yield


def law(key, make):
    held = _held.get()
    if held is None:
        return make()
    if key not in held:
        held[key] = make()
    return held[key]


# ---------------------------------------------------------------- what is only read for the moment

_seen: ContextVar[dict | None] = ContextVar("reading", default=None)


@contextmanager
def reading():
    """Around code that only reads: what once() is asked in it is read one time, entries of the return included. Never around
    code that changes something and then reads it again. One inside another shares what was read."""
    if _seen.get() is not None:
        yield
        return
    token = _seen.set({})
    try:
        yield
    finally:
        _seen.reset(token)


def is_reading() -> bool:
    return _seen.get() is not None


def once(key, make):
    """make() the first time within reading(), the same answer after that. Outside of it, always afresh."""
    held = _seen.get()
    if held is None:
        return make()
    if key not in held:
        held[key] = make()
    return held[key]


def forget(sender=None, **_):
    """A law table was saved (signal), or is about to be read by someone who needs it as it is this moment."""
    held = _held.get()
    if held is not None and (sender is None or sender.__name__ in LAW.get(sender._meta.app_label, ())):
        held.clear()


def ids_of(models, **where) -> dict[str, list[str]]:
    """{"app.Model": the ids of its records, as the change log writes them}, for many models in one query."""
    from django.apps import apps
    from django.db.models import CharField, Value
    from django.db.models.functions import Cast
    out: dict = {name: [] for name in models}
    parts = [apps.get_model(name).objects.filter(**where).order_by().annotate(of_model=Value(name, CharField()), of_id=Cast("pk", CharField())).values_list("of_model", "of_id") for name in out]
    for name, pk in parts[0].union(*parts[1:], all=True).order_by():
        out[name].append(pk)
    return out
