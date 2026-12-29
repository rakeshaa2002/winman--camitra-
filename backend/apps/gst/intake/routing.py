"""
Where a row of a register goes. It is decided for each row, from what is in that row and what the preparer filled in.

  Sales       a Supply Type of its own (export, SEZ, deemed export, nil rated, non-GST, exempted) comes first
              with a GSTIN            B2B
              without, above the limit of the day and to another state   B2C large
              otherwise               B2C (others), added up
  Purchases   with a GSTIN            B2B, or B2B with reverse charge
              without                 not imported: a purchase from an unregistered supplier has no place in B2B

The four things nobody can read out of a register (Reverse Charge, Supply Type, State of supply, Cess) are asked, not guessed.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .. import forms, lists, rules
from .. import gstin as gst_number
from ..periods import Period
from .mapping import NA

EXPORTS, NOT_TAXED = ("WPAY", "WOPAY"), ("NIL", "NON", "EXM")
WITHOUT_TAX = ("SEWOP", "WOPAY")
COLUMN_OF = {"NIL": "nil_rated", "NON": "non_gst", "EXM": "exempted"}
ASKED = {"reverse_charge": "Reverse Charge", "supply_type": "Supply Type", "place_of_supply": "State of supply", "cess": "Cess"}
AMOUNTS = ("taxable_value", "igst", "cgst", "sgst", "cess")
TAXES = ("igst", "cgst", "sgst")
BOOKS = "BOOKS"


@dataclass
class Verdict:
    dest: str = ""
    problem: str = ""
    reason: str = ""  # one of the four of imports.staging
    todo: str = ""
    final: bool = False  # nothing to correct: it does not belong here


def amount(cells: dict, name: str) -> Decimal:
    """For adding up. A text that is no number counts as nothing here; that it is wrong is said where the line is examined."""
    try:
        n = Decimal(str(cells.get(name) or 0))
    except InvalidOperation:
        return Decimal(0)
    return n if n.is_finite() else Decimal(0)


def _wrong(problem: str, reason: str, todo: str, final=False) -> Verdict:
    return Verdict("", problem, reason, todo, final)


def kind_of(cells: dict) -> tuple[str, str]:
    """(kind of supply as the tables have it, INTER or INTRA where the list itself says so). The list has exports and supplies
    to an SEZ once: whether tax was paid is seen from the IGST of the row."""
    chosen = str(cells.get("supply_type") or "")
    if chosen in ("EXPORT", "SEZ"):
        paid = bool(amount(cells, "igst"))
        return {"EXPORT": ("WPAY", "WOPAY"), "SEZ": ("SEWP", "SEWOP")}[chosen][0 if paid else 1], ""
    kind, _, side = chosen.partition(":")
    return kind, side


def open_questions(cells: dict, sales: bool) -> list[str]:
    ask = []
    if sales and not cells.get("supply_type"):
        ask.append("supply_type")
    if cells.get("counterparty_gstin") and not cells.get("reverse_charge") and cells.get("gst_rate") != NA:
        ask.append("reverse_charge")
    kind, side = kind_of(cells)
    if not cells.get("place_of_supply") and kind not in EXPORTS and not side and (sales or cells.get("counterparty_gstin")):
        ask.append("place_of_supply")
    if cells.get("cess") in (None, "") and (sales or cells.get("counterparty_gstin")):
        ask.append("cess")
    return ask


def usual(cells: dict, own_state: str, sales: bool) -> dict:
    """What an ordinary invoice has in the columns that are still blank. Taken only when the preparer asks for it, and never
    where the row leaves two answers open: an inter-state sale without a GSTIN does not say to which state it went."""
    out = {}
    for name in open_questions(cells, sales):
        if name == "supply_type" and cells.get("gst_rate") != NA:
            out[name] = "R"
        elif name == "reverse_charge":
            out[name] = "no"
        elif name == "cess":
            out[name] = "0"
        elif name == "place_of_supply":
            if not sales:
                out[name] = own_state
            elif cells.get("counterparty_gstin") and not gst_number.problem(cells["counterparty_gstin"]):
                out[name] = gst_number.state_of(cells["counterparty_gstin"])
            elif amount(cells, "cgst") or amount(cells, "sgst"):
                out[name] = own_state
    return out


def _common(cells: dict, period: Period, late: bool, what: str) -> Verdict | None:
    day, no = cells.get("doc_date"), cells.get("doc_no")
    if not no:
        return _wrong(f"{what} No. is missing.", "SHAPE_MISMATCH", "Type the number, or leave the row out.")
    if not day:
        return _wrong(f"{what} Date is missing.", "SHAPE_MISMATCH", "Type the date.")
    day = dt.date.fromisoformat(day)
    if day > period.end or day < period.start and not late:
        more = "If it was left out of its own return and is declared now, choose 'Take it in all the same'." if day < period.start else "It belongs to a later return."
        return _wrong(f"Dated {day:%d-%m-%Y}, not within {period.label}.", "SHAPE_MISMATCH", f"{more} Otherwise import the file for that period too.")
    number = cells.get("counterparty_gstin")
    if number and (wrong := gst_number.problem(number)):
        return _wrong(wrong, "SHAPE_MISMATCH", "Correct the GSTIN here and in the books. If the party has none, clear it.")
    return None


def _asked(cells: dict, sales: bool) -> Verdict | None:
    ask = open_questions(cells, sales)
    if not ask:
        return None
    return _wrong(f"To fill in: {', '.join(ASKED[a] for a in ask)}.", "SOURCE_AMBIGUOUS", "The register does not say it. Fill in the column, or use 'Fill in the usual values'.")


def sale(cells: dict, own_state: str, period: Period, form: str, late: bool = False) -> Verdict:
    wrong = _common(cells, period, late, "Invoice")
    if wrong:
        return wrong
    (kind, side), untaxed = kind_of(cells), cells.get("gst_rate") == NA
    if untaxed and kind not in NOT_TAXED:
        return _wrong("Without a rate of tax. Supply Type: is it nil rated, non-GST or exempted?", "SOURCE_AMBIGUOUS", "The three are reported in different columns. Choose one in Supply Type.")
    asked = _asked(cells, True)
    if asked:
        return asked
    taxed = any(amount(cells, t) for t in TAXES)
    if kind in NOT_TAXED:
        if taxed:
            return _wrong(f"{dict(lists.supply_kinds()).get(cells['supply_type'], 'Not taxable')}, but there is tax on it.", "SOURCE_AMBIGUOUS", "Correct Supply Type, or the rate of its column in the mapping.")
        if side and cells.get("place_of_supply") and (side == "INTER") != (cells["place_of_supply"] != own_state):
            return _wrong(f"Supply Type says {'inter-state' if side == 'INTER' else 'within the state'}, but State of supply is {lists.said(lists.STATE, cells['place_of_supply'])}.", "SOURCE_AMBIGUOUS", "Correct one of the two.")
        dest = "NIL"
    elif kind in EXPORTS:
        dest = "EXP"
    elif kind != "R":
        dest = "SEZ"
        if not cells.get("counterparty_gstin"):
            return _wrong("A supply to an SEZ or a deemed export needs the GSTIN of the customer.", "SHAPE_MISMATCH", "Type the GSTIN.")
    elif cells.get("counterparty_gstin"):
        dest = "B2B"
    elif rules.is_b2c_large(amount(cells, "invoice_value"), cells["place_of_supply"] != own_state, dt.date.fromisoformat(cells["doc_date"])):
        dest = "B2CL"
    else:
        dest = "B2CE" if cells.get("ecom_gstin") else "B2C"
    if not untaxed and amount(cells, "gst_rate") and not taxed and cells.get("reverse_charge") != "yes" and kind not in WITHOUT_TAX and cells.get("supply_type") not in ("EXPORT", "SEZ"):
        return _wrong(f"{amount(cells, 'gst_rate').normalize():f}%, but there is no tax on it in the file.", "SOURCE_AMBIGUOUS", "Say why: Reverse Charge Yes, or a Supply Type without payment of tax. Or correct the mapping of the tax columns.")
    if form not in forms.OF_FORM or not any(g.key == dest for s in forms.OF_FORM[form] for g in s.grids):
        return _wrong("IFF has only sales to registered customers.", "SHAPE_MISMATCH", "Import the same file into GSTR-1 of the quarter. What went with IFF is then left out there.", True)
    return Verdict(dest)


def purchase_day(cells: dict, period: Period) -> Verdict | None:
    """For a purchase that is typed in: it can be of an earlier month, not of a later one."""
    day = dt.date.fromisoformat(cells["doc_date"])
    return _wrong(f"Dated {day:%d-%m-%Y}, after {period.label}.", "SHAPE_MISMATCH", "Correct the date, or type it in for that month.") if day > period.end else None


def purchase(cells: dict, period: Period, form: str, late: bool = False) -> Verdict:
    if not cells.get("counterparty_gstin"):
        where = "URD in GSTR-4" if form == "GSTR4" else "GSTR-3B, 3.1(d)"
        return _wrong("From an unregistered supplier: it has no place in B2B.", "SHAPE_MISMATCH", f"Nothing to do, unless you pay the tax on it by reverse charge. Then enter it in {where}.", True)
    wrong = _common(cells, period, late, "Invoice")
    if wrong:
        return wrong
    if cells.get("gst_rate") == NA:
        where = "It is not part of GSTR-4, table 4." if form == "GSTR4" else "Add it to GSTR-3B, table 5, by whether it was inter-state."
        return _wrong("Without tax: exempt, nil-rated or non-GST purchase.", "SHAPE_MISMATCH", where, True)
    asked = _asked(cells, False)
    if asked:
        return asked
    if form == "GSTR4":
        return Verdict("INW_B2BR" if cells["reverse_charge"] == "yes" else "INW_B2B")
    return Verdict(BOOKS)
