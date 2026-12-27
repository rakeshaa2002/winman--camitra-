"""
The answers of the Invoice Management System as the file the portal takes: IMS Dashboard > Offline > Upload Json.

Only what the portal does not have yet is in it. Taking an answer back is a file of its own ("reset"). There is no way to send
either from here before there is an agreement with a GST Suvidha Provider: the preparer uploads the file and then says so.
The names of the fields are from what other software exchanges with the portal. No upload has been tried with it yet.
"""
from __future__ import annotations

import json
from decimal import Decimal

from apps.core.exceptions import BusinessRuleError

from . import ims
from .models import GstImsDocument
from .periods import Period
from .sums import HEADS

Doc = GstImsDocument
CODES = {ims.ACCEPT: "A", ims.REJECT: "R", ims.PENDING: "P", ims.NO_ACTION: "N"}
SAVE, RESET = "SAVE", "RESET"
NAMES = {  # part of the file: number, date, number and date of what it amends
    "b2b": ("inum", "idt", "", ""), "b2ba": ("inum", "idt", "oinum", "oidt"), "b2bdn": ("nt_num", "nt_dt", "", ""), "b2bdna": ("nt_num", "nt_dt", "ont_num", "ont_dt"), "b2bcn": ("nt_num", "nt_dt", "", ""), "b2bcna": ("nt_num", "nt_dt", "ont_num", "ont_dt")}
TAX = {"igst": "iamt", "cgst": "camt", "sgst": "samt", "cess": "cess"}
DECLARED = {"igst": "declIgst", "cgst": "declCgst", "sgst": "declSgst", "cess": "declCess"}


def _day(day) -> str:
    return f"{day:%d-%m-%Y}" if day else ""


def _number(n: Decimal) -> float:
    return float(n)


def goes(row: Doc, what: str) -> bool:
    return ims.unsent(row) and bool(row.action) == (what == SAVE) and row.portal.get("section") in NAMES


def by_hand(rows: list[Doc]) -> list[Doc]:
    """Documents whose part of the file is not known: they are answered on the portal itself."""
    return [r for r in rows if ims.unsent(r) and row_section(r) not in NAMES]


def row_section(row: Doc) -> str:
    return row.portal.get("section", "")


def _row(row: Doc, what: str) -> dict:
    number, date, first, first_day = NAMES[row_section(row)]
    out = {"stin": row.party_gstin, "inv_typ": row.portal.get("inv_typ", ""), "srcform": row.portal.get("srcform", ""), "rtnprd": row.declared_in, number: row.doc_no, date: _day(row.doc_date), "val": _number(row.invoice_value), "pos": row.place_of_supply,
           "prev_status": CODES[(row.on_portal or {}).get("action", ims.NO_ACTION)], "txval": _number(row.taxable_value), **{to: _number(getattr(row, h)) for h, to in TAX.items()}}
    if first:
        out |= {first: row.original_no, first_day: _day(row.original_date)}
    if row.portal.get("hash"):
        out["hash"] = row.portal["hash"]
    if what == RESET:
        return out
    out["action"] = CODES[row.action]
    if row.remarks and not row.portal.get("remarks_blocked"):
        out["remarks"] = row.remarks
    back = ims.reduction(row)
    if row.action == ims.ACCEPT and back is not None:
        out["itcRedReq"] = "Y" if any(back.values()) else "N"
        if any(back.values()) and back != ims.tax_of(row):
            out |= {to: _number(back[h]) for h, to in DECLARED.items()}
    return out


def build(reg, period: Period, what: str) -> tuple[str, bytes]:
    if what not in (SAVE, RESET):
        raise BusinessRuleError("what: SAVE or RESET.")
    ims.refuse_unused(period)
    parts: dict[str, list] = {}
    for row in ims.rows_of(reg, period):
        if goes(row, what):
            parts.setdefault(row_section(row), []).append(_row(row, what))
    if not parts:
        raise BusinessRuleError("There is nothing to put on the portal." if what == SAVE else "No answer has to be taken back on the portal.", code="nothing_to_send")
    data = {"rtin": reg.gstin, "reqtyp": what, "invdata": parts}
    return f"IMS-{reg.gstin}-{period.portal_code}{'-reset' if what == RESET else ''}.json", json.dumps(data, ensure_ascii=False, indent=1).encode()


assert set(TAX) == set(HEADS)
