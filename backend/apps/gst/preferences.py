"""
The window Tools > Settings of the GST screens, and what each person keeps for themselves.

One row for each question. It can be answered for all files of the firm, for the file that is open, and for the person: the
narrower column wins. What the rows are and which columns they have is in ROWS; the answers to choose from are lists
(DD-35 to DD-45). The scopes "installation" and "return" of settings.py hold here as well; they are set elsewhere.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Q

from apps.core.exceptions import BusinessRuleError
from apps.core.reading import once
from apps.practice.settings import can_change

from . import lists
from .models import GstSetting
from .settings import AUTO_COPY

ALL, FILE, USER = "firm", "client", "user"  # the three columns, as the scopes of the table
COLUMNS = {ALL: "All files / Users", FILE: "Current file only", USER: "Current User"}
OPEN_SITE, SAVE_PASSWORD, METHOD, GSP, MANY, AUTO_TAX, BROWSER = "open_portal", "save_password", "online_method", "gsp_facility", "fill_many_rows", "auto_tax", "online_browser"
MANY_ROWS = 200  # rows of one import; above it the setting MANY decides
NO_ACCESS = "It needs access to the portal through a GSP. There is no agreement with one yet"


@dataclass(frozen=True)
class Row:
    code: str  # the list of its answers
    key: str
    columns: tuple[str, ...]
    default: str = "yes"
    about: str = ""
    off: str = ""  # why it cannot be changed yet


ROWS: list[tuple[str, list[Row]]] = [
    ("GSTR-1, 1A & 4 options", [
        Row("DD-35", "show_igst", (ALL, FILE), about="No hides the IGST columns. A column with figures stays"),
        Row("DD-36", "show_cess", (ALL, FILE), about="No hides the Cess columns. A column with figures stays"),
        Row("DD-37", "show_reverse_charge", (ALL, FILE), about="No hides the Reverse Charge columns. A column with something in it stays")]),
    ("e-filing", [
        Row("DD-38", OPEN_SITE, (ALL,), "no", "Yes: when the file for the portal is made, the website opens in a new tab. You sign in there yourself"),
        Row("DD-39", SAVE_PASSWORD, (ALL, FILE), about="Yes: a password that is saved is kept encrypted, and never shown or exported. No: from then on only the user name is kept"),
        Row("DD-40", AUTO_COPY, (ALL, FILE), about="Yes: a filed return stays open until its PDF from the portal is attached to it. Without a GSP a person downloads it there"),
        Row("DD-41", METHOD, (ALL, USER), "visible", off=NO_ACCESS),
        Row("DD-42", GSP, (ALL, FILE), "no", off=NO_ACCESS)]),
    ("Data entry", [
        Row("DD-43", MANY, (ALL,), about="No: in a paste or an import of more than 200 rows nothing is filled in by itself. What the rows lack stays blank, and that is quicker"),
        Row("DD-44", AUTO_TAX, (ALL, FILE), about="Yes: IGST, Central Tax and State Tax are worked out from the rate. No: they are typed")]),
    ("Online Features", [
        Row("DD-45", BROWSER, (ALL, USER), "chrome", "Portal pages open in a new tab of the browser CA Mitra is open in")]),
]
OF = {r.key: r for _, rows in ROWS for r in rows}

# what a person has open or closed on the GST screens: kept for that person only
VIEW = {"view_tax_columns": "Show tax columns", "view_goods": "Show Goods / Service columns", "view_warnings": "Warnings panel"}


def _all(firm_id, client_id=None, user_id=None, ret_id=None) -> dict[tuple[str, str], str]:
    where = Q(scope="installation")
    for scope, column, pk in ((ALL, "firm_id", firm_id), (FILE, "client_id", client_id), ("return", "ret_id", ret_id), (USER, "user_id", user_id)):
        if pk:
            where |= Q(scope=scope, **{column: pk})
    return once(("window settings", firm_id, client_id, user_id, ret_id), lambda: {(s.key, s.scope): s.value for s in GstSetting.objects.filter(where, key__in=[*OF, *VIEW], form="")})


def value(key: str, firm_id, client_id=None, user_id=None, ret_id=None) -> str:
    """What holds: the narrowest one that is set, or else as it was made."""
    held = _all(firm_id, client_id, user_id, ret_id)
    return next((held[key, s] for s in (USER, "return", FILE, ALL, "installation") if (key, s) in held), OF[key].default)


def on(key: str, firm_id, client_id=None, user_id=None) -> bool:
    return value(key, firm_id, client_id, user_id) == "yes"


# ---------------------------------------------------------------- what is filled in by itself

_quiet: ContextVar[bool] = ContextVar("gst_nothing_filled", default=False)


@contextmanager
def importing(firm_id, rows: int):
    """Around a paste or an import: with many rows and the setting on No, nothing is filled in by itself."""
    token = _quiet.set(rows > MANY_ROWS and not on(MANY, firm_id))
    try:
        yield
    finally:
        _quiet.reset(token)


def fills() -> bool:
    """Whether names, states and values are taken from what is known."""
    return not _quiet.get()


def fills_tax(ret) -> bool:
    return fills() and on(AUTO_TAX, ret.firm_id, ret.registration.client_id)


# ---------------------------------------------------------------- the window

def payload(user, firm, client=None) -> dict:
    held, out = _all(firm.id, client.id if client else None, user.id), []
    for title, rows in ROWS:
        lines = []
        for r in rows:
            cells = {}
            for scope in COLUMNS:
                if scope not in r.columns:
                    continue
                own = held.get((r.key, scope))
                cells[scope] = {"value": own if own is not None else (value(r.key, firm.id) if scope == ALL else None),
                                "can": not r.off and (scope != FILE or client is not None) and (scope != ALL or can_change(user, ALL)),
                                "why": r.off or ("Open a client first" if scope == FILE and client is None else "" if scope != ALL or can_change(user, ALL) else "Only a reviewer or partner changes it for all files")}
            lines.append({"code": r.code, "key": r.key, "label": lists.NAMES[r.code], "about": r.off or r.about, "options": lists.options(r.code), "cells": cells, "holds": value(r.key, firm.id, client.id if client else None, user.id), "off": bool(r.off)})
        out.append({"title": title, "rows": lines})
    return {"title": "GST", "client": client.name if client else "", "columns": [{"key": k, "label": said} for k, said in COLUMNS.items()], "sections": out}


@transaction.atomic
def put(user, firm, client, changes: list):
    """changes: [{key, column, value}]. value None takes the answer away there, and the wider column holds again."""
    for c in changes:
        row, scope, said = OF.get(str(c.get("key") or "")), str(c.get("column") or ""), c.get("value")
        if row is None or scope not in row.columns:
            raise BusinessRuleError(f"'{c.get('key')}' is not a setting of this column.")
        label = lists.NAMES[row.code]
        if row.off:
            raise BusinessRuleError(f"{label}: {row.off}.", code="not_yet")
        if scope == FILE and client is None:
            raise BusinessRuleError(f"{label}: open a client first.")
        if not can_change(user, scope):
            raise BusinessRuleError("Only a reviewer or partner changes the settings for all files.", status_code=403)
        if said is not None:
            lists.must_have(row.code, said, label)
        _store(row.key, scope, said, {ALL: {"firm": firm}, FILE: {"client": client}, USER: {"user": user}}[scope])


def _store(key, scope, said, owner):
    mine = GstSetting.objects.filter(scope=scope, key=key, form="", **owner)
    if said is None:
        for row in mine:
            row.delete()
        return
    row = mine.first() or GstSetting(scope=scope, key=key, **owner)
    if row.value != said:
        row.value = said
        row.save()


# ---------------------------------------------------------------- what a person has open

def view(user) -> dict[str, bool]:
    held = once(("view of", user.pk), lambda: dict(GstSetting.objects.filter(scope=USER, user=user, key__in=VIEW, form="").values_list("key", "value"))) if getattr(user, "pk", None) else {}
    return {key: held.get(key) == "yes" for key in VIEW}


def look(user, key: str, on_: bool) -> dict[str, bool]:
    if key not in VIEW:
        raise BusinessRuleError(f"'{key}' is not something to show or hide.")
    _store(key, USER, "yes" if on_ else None, {"user": user})
    return view(user)
