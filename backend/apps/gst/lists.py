"""
The dropdowns of GST. Every list is in one table (GstListItem): its entries, their order, what is stored for each and sent to the
portal, and from when to when it can be picked. Screens, Excel sheets, pasting and the API all ask here, so what is not in the
list is refused everywhere alike, and a list is changed in the table and nowhere else.

The numbers are those of the Stage 7G brief. Not here: lists that grow by themselves (years, periods, customers, suppliers, goods).
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

from apps.core.exceptions import BusinessRuleError
from apps.core.reading import law, once

TAX_PAYER, QUARTERLY, MONTH, AUTO_FILL = "DD-01", "DD-03", "DD-04", "DD-05"
TABLES_1, TABLES_4, TABLES_9, AMENDMENTS = "DD-06", "DD-07", "DD-08", "DD-09"
STATE, RATE, REVERSE, ACTION, ITC, OTHERS, UNIT = "DD-10", "DD-11", "DD-15", "DD-16", "DD-18", "DD-19", "DD-20"
DOCUMENT, CHALLAN, NOTE, NOTE_SUPPLY, SEZ, EXPORT, AGAINST, OPERATOR = "DD-21", "DD-21C", "DD-22", "DD-23", "DD-24", "DD-25", "DD-26", "DD-27"
BOOKS_SUPPLY, BOOKS_SALES, BOOKS_PURCHASES = "DD-28", "DD-29", "DD-29P"
OPT_OUT, NIL_STATEMENT, OPTIONAL, AUDIT = "DD-30", "DD-31", "DD-32", "DD-33"
EARLIER_AUDIT = {"DD-34A": "Liable for audit under other Acts?", "DD-34B": "Audit of Accounts by the same Auditor who is certifying GSTR-9C?", "DD-34C": "Having additional place of business within the State?",
                 "DD-34D": "Maintained books as required under the GST Acts?", "DD-34E": "Proper books of accounts are kept?", "DD-34F": "Audited statements are in agreement with books?", "DD-34G": "Statement of operations",
                 "DD-34H": "Information & explanations provided?"}
NAMES = {
    TAX_PAYER: "Tax-Payer Type", QUARTERLY: "Quarterly return period", MONTH: "Month", AUTO_FILL: "Auto-fill values based on GSTR-1 data?", TABLES_1: "Tables of GSTR-1", TABLES_4: "Tables of GSTR-4", TABLES_9: "Tables of GSTR-9",
    AMENDMENTS: "Make Amendments to return of earlier tax periods", STATE: "State of supply", RATE: "Tax Rate(%)", REVERSE: "Reverse Charge", ACTION: "Action", ITC: "ITC Availability", OTHERS: "Others, beside the match buttons",
    UNIT: "Unit of measurement", DOCUMENT: "Nature of document", CHALLAN: "Delivery Challan", NOTE: "Type of document", NOTE_SUPPLY: "Supply Type, notes", SEZ: "Type, SEZ / Deemed Exports", EXPORT: "Type, Exports",
    AGAINST: "Note against", OPERATOR: "E-commerce operator", BOOKS_SUPPLY: "Supply type, books import", BOOKS_SALES: "Column in software, sales", BOOKS_PURCHASES: "Column in software, purchases",
    OPT_OUT: "Opt out of composition scheme in the current tax period?", NIL_STATEMENT: "File Nil statement for the quarter?", OPTIONAL: "Want to enter optional items?", AUDIT: "Liable for audit under any Acts?", **EARLIER_AUDIT,
    "DD-35": "Whether IGST is applicable?", "DD-36": "Whether Cess is applicable?", "DD-37": "Whether Reverse Charge is applicable?", "DD-38": "Open GSTN website whenever valid e-return (JSON) is generated?",
    "DD-39": "Auto-save password of GST website?", "DD-40": "Auto-download filed returns (PDF)?", "DD-41": "Default method for using online features", "DD-42": "GSP facility required?",
    "DD-43": "Auto-fill data while importing >200 rows from Excel?", "DD-44": "Auto-fill Tax amounts", "DD-45": "Default browser for Online features",
}
ALL_OF_THEM, NONE_OF_THEM = "*", "-"
EVER = dt.date(2017, 7, 1)  # the first day of GST
STAY = (STATE,)  # an entry that has ended is still offered, for documents of the time before; one of a later day is pointed out


def _table() -> dict[str, list]:
    """list_code -> its entries in the order of the screen: the whole table, read once."""
    from .models import GstListItem

    def read():
        out: dict = {}
        for row in GstListItem.objects.order_by("list_code", "sort_order", "id"):
            out.setdefault(row.list_code, []).append(row)
        return out
    return once("lists", lambda: law("gst lists", read))


def items(code: str, start: dt.date | None = None, end: dt.date | None = None) -> list:
    """The entries that can be picked on some day from start to end; without days, all there ever were."""
    end = end or start
    return [r for r in _table().get(code, []) if start is None or code in STAY and r.valid_from <= end or r.valid_from <= end and (r.valid_to is None or r.valid_to >= start)]


def options(code: str, start: dt.date | None = None, end: dt.date | None = None) -> list[dict]:
    """As a dropdown takes them: [{value, label}]."""
    return [{"value": r.portal_code, "label": worded(r.label, start, end)} for r in items(code, start, end)]



def pairs(code: str, start=None, end=None) -> list[tuple[str, str]]:
    return [(x["value"], x["label"]) for x in options(code, start, end)]


def worded(label: str, start=None, end=None) -> str:
    """The limit of B2CL in a name is that of the period."""
    if "{b2cl}" not in label:
        return label
    from . import rules
    from django.utils import timezone
    day = start or timezone.localdate()
    return label.replace("{b2cl}", rules.b2c_large_limit(day, end or day))


def said(code: str, value, start=None, end=None) -> str:
    """The text of what is stored; what is in no list any more is shown as it is stored."""
    return next((worded(r.label, start, end) for r in _table().get(code, []) if r.portal_code == str(value)), str(value if value is not None else ""))


def stored(code: str, text) -> str | None:
    """What is stored for a text, however it is written in capitals or spaces, or for the stored form itself. None: not in the list."""
    from .intake.sheets import plain
    typed = str(text if text is not None else "").strip()
    rows = _table().get(code, [])
    found = next((r for r in rows if r.portal_code == typed), None) or next((r for r in rows if plain(r.label) == plain(typed)), None)
    if found is None:  # as earlier workbooks have it, and as other software writes it: "29 Karnataka", "29-Karnataka", "Numbers (NOS)", "nos"
        with_code = re.fullmatch(r"(\d{2})\s*[- ]\s*(\D.*)|(.+?)\s*\((\w+)\)", typed)
        if with_code:
            code_of, name_of = with_code[1] or with_code[4], with_code[2] or with_code[3]
            found = next((r for r in rows if r.portal_code == code_of and (code == STATE or plain(r.label) == plain(name_of))), None)
        elif code == UNIT:
            found = next((r for r in rows if r.portal_code == typed.upper()), None)
    return found.portal_code if found else None




def named(nature: str) -> str:
    """What kind of document a number in table 13 stands for."""
    return next((r.label for code in (DOCUMENT, CHALLAN) for r in _table().get(code, []) if r.portal_code == nature), nature)


def supply_kinds() -> list[tuple[str, str]]:
    """Supply type of a sale in the books: an ordinary one, or one of the list."""
    return [("R", said(NOTE_SUPPLY, "R")), *pairs(BOOKS_SUPPLY)]


def values(code: str, on: dt.date | None = None) -> set[str]:
    return {r.portal_code for r in items(code, on)}


def of_field(field) -> list[tuple[str, str]]:
    """What a column of a table can hold: from the lists, or the choices written with the field where it is no dropdown."""
    return [(r.portal_code, r.label) for code in field.of.split() for r in items(code)] if getattr(field, "of", "") else list(field.choices or ())


def has(code: str, value, on: dt.date | None = None) -> bool:
    return any(r.portal_code == str(value) for r in items(code, on))


def must_have(code: str, value, label: str = "", on: dt.date | None = None):
    if not has(code, value, on):
        raise BusinessRuleError(f"{label or NAMES[code]}: '{value}' is not in the list. Choose from the list.", code="not_in_list")


def ended(code: str, value, on: dt.date) -> dt.date | None:
    """The last day of an entry that is no longer meant for this day."""
    row = next((r for r in _table().get(code, []) if r.portal_code == str(value)), None)
    return row.valid_to if row is not None and row.valid_to and row.valid_to < on else None


# ---------------------------------------------------------------- the rates of tax

def rates(on: dt.date) -> list[Decimal]:
    return sorted(Decimal(r.portal_code) for r in items(RATE, on))


def as_json(on: dt.date | None = None) -> list[dict]:
    """Every list, for looking at them together."""
    return [{"code": code, "name": NAMES.get(code, code), "entries": [{"id": r.id, "order": r.sort_order, "label": worded(r.label, on, on), "stored": r.portal_code, "from": r.valid_from, "to": r.valid_to, "source": r.source} for r in items(code, on)]}
            for code in sorted(_table(), key=lambda c: (int("".join(filter(str.isdigit, c)) or 0), c))]
