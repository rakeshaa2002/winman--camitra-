"""
What the forms look like: their tables, the columns of each, and where in the form it is. The screens draw what is here.

The order of the tables follows the work; `ref` keeps the number the form gives them. A name that depends on the period (the
quarter of a QRMP return) or on the law of the day (the limit of B2C Large) is worked out in label(), never written down.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import rules
from .models import GstDocument, GstInward, PortalRow
from .periods import QUARTER, Period

AMENDING = "Make Amendments to return of earlier tax periods"


@dataclass(frozen=True)
class Column:
    name: str
    label: str
    kind: str = "text"  # text, date, amount, quantity, rate, number, state, unit, yesno, choice, gstin, customer, supplier, item, hsn, span, invoice, status
    hint: str = ""
    of_line: bool = False  # differs for each rate of an invoice; the others are filled in when its number is repeated
    needs: str = ""  # the setting that hides it
    read_only: bool = False
    was: tuple[str, ...] = ()  # what the heading was before: an Excel file with the old one is still read


@dataclass(frozen=True)
class Grid:
    """Rows of one table, as one block of a schedule."""
    key: str
    table: str
    columns: tuple[Column, ...]
    title: str = ""
    fixed: dict = field(default_factory=dict)  # what every row of this block has
    where: dict = field(default_factory=dict)  # which rows of the table belong to it, if that is not `fixed`
    ref: str = ""


@dataclass(frozen=True)
class Schedule:
    key: str
    label: str
    ref: str
    grids: tuple[Grid, ...] = ()
    notes: tuple[str, ...] = ()
    since: str = ""  # the rule that says from when on the form has it; blank: always


C = Column
GOODS = (C("item_id", "Goods / Service", "item", "From the master. HSN, unit and rate come with it, and the HSN-wise summary is made from it", True), C("quantity", "Quantity", "quantity", "In the unit of the goods. Not needed for services", True))
RATE = C("gst_rate", "Tax Rate (%)", "rate", of_line=True)
TAXABLE = C("taxable_value", "Taxable value", "amount", of_line=True)
TAXES = (C("igst", "IGST", "amount", "Worked out from the rate", True, "show_igst"), C("cgst", "Central Tax", "amount", "Worked out from the rate", True), C("sgst", "State Tax", "amount", "Worked out from the rate", True),
         C("cess", "Cess", "amount", "", True, "show_cess"))
STATE = C("place_of_supply", "State of supply", "state", "Decides between IGST and Central Tax + State Tax. Filled from the GSTIN")
REVERSE = C("reverse_charge", "Reverse Charge", "yesno", "The customer pays the tax", needs="show_reverse_charge")
IN_STATE_IGST = C("igst_same_state", "IGST applicable despite Supplier and Recipient located in same State", "yesno", "Only where the law says so. The declaration is kept with the row", needs="show_igst")
OPERATOR = C("ecom_gstin", "E-com GSTIN", "gstin", "GSTIN of the e-commerce operator it was sold through")
RESTATED = "An amendment: as the document was filed. Everything of it comes in with every rate, and all of it is filed again, not only what changed"


def _amends(what="Invoice") -> tuple[Column, ...]:
    """The two columns at the end of a table that make a row an amendment. Which two differs from table to table."""
    return (C("original_no", f"Original {what} No.", "text", RESTATED), C("original_date", f"Original {what} Date", "date", "The two together are how the portal finds what was filed. They must match it exactly"))


AMENDS = _amends()
AMENDS_B2C = (C("original_period", "Original Period", "period", "An amendment: the period it was filed for. Every rate of that state and period comes in, and all of them are filed again"),
              C("original_state", "Original State of supply", "state", "Period and state together are how the portal finds what was filed"))
AMENDS_ADVANCE = (C("original_period", "Original Period", "period", "An amendment: the period it was filed for. Every rate of that state and period comes in, and all of them are filed again"), AMENDS_B2C[1])
AMENDS_OPERATOR = (C("original_period", "Original Period", "period", "An amendment: the period it was filed for. The whole amount is filed again, not only what changed"),
                   C("original_operator", "Original GSTIN of operator", "gstin", "Period and operator together are how the portal finds what was filed"))
AMEND_COLUMNS = ("original_no", "original_date", "original_period", "original_state", "original_operator")
_OPERATOR_COLUMNS = (C("operator_gstin", "GSTIN of the operator", "gstin", "The e-commerce operator whose platform it was sold on"), C("taxable_value", "Net taxable value", "amount", "Sales less what came back. It can be negative"),
                     *(C(n, said, "amount", needs=needs) for n, said, needs in (("igst", "IGST", "show_igst"), ("cgst", "Central Tax", ""), ("sgst", "State Tax", ""), ("cess", "Cess", "show_cess"))), *AMENDS_OPERATOR)
AGAINST = (C("against_no", "Against Invoice No.", "invoice", "The invoice the note is about, where it is known. Kept here only: the portal has no place for it"),
           C("against_date", "Against Invoice Date", "date", "Filled in by itself when the invoice is among the returns kept here"))
SPAN = C("span", "Month", "span", "Under QRMP: the month of these sales, or the whole quarter")
REPEAT = "An invoice with two or more tax rates: enter it once for each rate with the same Invoice No. Everything except Tax Rate, Taxable value, tax amounts and Cess is then filled in."


def _invoice(what="Invoice", customer=True) -> tuple[Column, ...]:
    return (C("doc_no", f"{what} No."), *((C("counterparty_name", "Customer Name", "customer"), C("counterparty_gstin", "GSTIN", "gstin")) if customer else (C("counterparty_name", "Customer Name"),)),
            C("doc_date", f"{what} Date", "date"), C("invoice_value", f"{what} Value", "amount", "Left blank: worked out from the lines"))


_NOTE = C("note_type", "Credit / Debit", "choice")
_NOTES = "Enter the amounts as they are on the note, without a minus sign. Credit notes are subtracted by themselves."
_SPLIT = (STATE, SPAN)
_SERIES = (C("nature", "Particulars", "choice", was=("Nature of document",)), C("from_no", "Sl. No. From", was=("From No.",)), C("to_no", "Sl. No. To", was=("To No.",)),
           C("total", "Total count", "number", "Left blank: worked out from the two numbers", was=("Total number",)), C("cancelled", "Cancelled", "number"), C("net", "Net issued", "number", read_only=True))
HSN_STATUS = C("hsn_status", "HSN status", "status", "Whether the portal will take the line. The return cannot be uploaded while one is not valid", read_only=True)


def _to_amend(key: str, label: str, ref: str, columns: str, since: str = "") -> Schedule:
    """A tick in "Make Amendments to return of earlier tax periods": it shows the columns of the original in one table."""
    return Schedule(f"AMEND_{key}", label, ref, (), (f"Shows {columns} at the end of this table.",), since)


_NUMBER, _PERIOD = "'Original Invoice No.' and 'Original Invoice Date'", "'Original Period' and 'Original State of supply'"
SCHEDULES = [
    _to_amend("B2B", "B2B", "9A", _NUMBER),
    _to_amend("SEZ", "SEZ / Deemed Exports", "9A", _NUMBER),
    _to_amend("B2CL", "B2CL", "9A", _NUMBER),
    _to_amend("B2C", "B2C (others)", "10", _PERIOD),
    _to_amend("CDNR", "Credit/Debit notes - registered", "9C", _NUMBER.replace("Invoice", "Note")),
    _to_amend("CDNUR", "Credit/Debit notes - B2CL & Exports", "9C", _NUMBER.replace("Invoice", "Note")),
    _to_amend("EXP", "Exports", "9A", _NUMBER),
    _to_amend("ADV", "Advances received / adjusted", "11", _PERIOD),
    _to_amend("ECO", "Supplies through E-commerce operator", "14A", "'Original Period' and 'Original GSTIN of operator'", since="operator_table"),
    Schedule("B2B", "B2B - sales to registered persons", "4A, 4B, 4C",
             (Grid("B2B", "B2B", (*_invoice(), *GOODS, RATE, TAXABLE, *TAXES, STATE, REVERSE, IN_STATE_IGST, OPERATOR, *AMENDS), fixed={"supply_type": "R"}),), (REPEAT,)),
    Schedule("B2CL", "B2CL - sales to inter-state Consumers", "5A, 5B",
             (Grid("B2CL", "B2CL", (*_invoice(customer=False), *GOODS, RATE, TAXABLE, TAXES[0], TAXES[3], STATE, OPERATOR, *AMENDS)),), (REPEAT,)),
    Schedule("EXP", "Exports", "6A",
             (Grid("EXP", "EXP", (C("doc_no", "Invoice No."), C("counterparty_name", "Customer Name"), C("doc_date", "Invoice Date", "date"), C("export_type", "Tax paid", "choice"), C("invoice_value", "Invoice Value", "amount", "Left blank: worked out from the lines"),
                                  *GOODS, RATE, TAXABLE, TAXES[0], TAXES[3], C("port_code", "Port code"), C("shipping_bill_no", "Shipping bill No."), C("shipping_bill_date", "Shipping bill date", "date"), *AMENDS)),), (REPEAT,)),
    Schedule("SEZ", "SEZ / Deemed Exports", "6B, 6C",
             (Grid("SEZ", "B2B", (*_invoice(), C("supply_type", "Kind of supply", "choice"), *GOODS, RATE, TAXABLE, *TAXES, STATE, IN_STATE_IGST, *AMENDS), where={"supply_type__in": ("SEWP", "SEWOP", "DE")}),),
             (REPEAT, "A supply to an SEZ always carries IGST. Supplies u/s 7(5)(c) of the IGST Act belong here too.")),
    Schedule("B2C", "B2C (others) - sales to Consumers excluding B2CL", "7",
             (Grid("B2C", "B2C", (*_SPLIT, RATE, TAXABLE, *TAXES, *AMENDS_B2C), "Excluding through e-Com operator", fixed={"ecom_gstin": ""}, ref="7A(1), 7B(1)"),
              Grid("B2CE", "B2C", (OPERATOR, *_SPLIT, RATE, TAXABLE, *TAXES, *AMENDS_B2C), "Sale through e-Commerce operator", where={"ecom_gstin__gt": ""}, ref="7A(2), 7B(2)")),
             ("One row for each state and tax rate: the total, not each invoice. Enter it after debit notes are added and credit notes are taken off.",)),
    Schedule("ECO", "Supplies through E-commerce operator", "14",
             (Grid("ECOT", "ECO", _OPERATOR_COLUMNS, "Operator collects TCS u/s 52", fixed={"operator_kind": "TCS"}, ref="14(a)"),
              Grid("ECOP", "ECO", _OPERATOR_COLUMNS, "Operator pays the tax u/s 9(5)", fixed={"operator_kind": "PAYS"}, ref="14(b)")),
             ("One row for each operator: the total of the period.", "u/s 52: these sales stay in B2B, B2CL and B2C (others) as well. This table only says through whom they went, so they are not counted twice in the total of the return.",
              "u/s 9(5): the operator pays the tax. Enter these sales here only. They go to table 3.1.1(ii) of GSTR-3B."), since="operator_table"),
    Schedule("NIL", "Exempt / non-taxable supplies", "8",
             (Grid("NIL", "NIL", (C("supply_kind", "Supplies", "choice", read_only=True), C("nil_rated", "Nil Rated", "amount"), C("non_gst", "Non-GST", "amount"), C("exempted", "Other Exempted", "amount"))),),
             ("Nil rated: the rate is 0%. Exempted: freed by a notification. Non-GST: outside GST, such as petrol or liquor for drinking.",)),
    Schedule("CDNR", "Credit notes / Debit notes - Regd. persons", "9B",
             (Grid("CDNR", "CDNR", (*_invoice("Note"), _NOTE, C("supply_type", "Kind of supply", "choice"), *GOODS, RATE, TAXABLE, *TAXES, STATE, REVERSE, IN_STATE_IGST, *AGAINST, *_amends("Note"))),), (_NOTES, REPEAT.replace("An invoice", "A note").replace("Invoice No.", "Note No."))),
    Schedule("CDNUR", "Credit notes / Debit notes - B2CL & Exports", "9B",
             (Grid("CDNUR", "CDNUR", (*_invoice("Note", False), _NOTE, C("note_on", "About", "choice"), *GOODS, RATE, TAXABLE, TAXES[0], TAXES[3], STATE, *AGAINST, *_amends("Note"))),),
             (_NOTES, "Notes about other sales to consumers have no place here: take them off, or add them, in B2C (others).")),
    Schedule("ADV", "Advances received / adjusted", "11A, 11B",
             (Grid("ADVR", "ADV", (*_SPLIT, RATE, C("taxable_value", "Advance received", "amount", of_line=True), *TAXES, *AMENDS_ADVANCE), "Advances received, invoice not issued in the same period", fixed={"advance_kind": "RECEIVED"}, ref="11A(1), 11A(2)"),
              Grid("ADVA", "ADV", (*_SPLIT, RATE, C("taxable_value", "Advance adjusted", "amount", of_line=True), *TAXES, *AMENDS_ADVANCE), "Advances of earlier periods, adjusted against invoices of this one", fixed={"advance_kind": "ADJUSTED"}, ref="11B(1), 11B(2)")),
             ("Tax is due on advances for services only, not for goods.",)),
    Schedule("HSN", "HSN-wise summary of outward supplies", "12",
             (Grid("HSN", "HSN", (C("supplied_to", "Supplies to", "choice"), C("description", "Description", "text", "The portal fills this from the HSN code and discards what is entered here. No need to spend time on it"), C("hsn_code", "HSN", "hsn", "Choose it from the list: type digits or words"),
                                  C("uqc", "Unit of measurement", "unit", "Not needed for services"), C("quantity", "Total Quantity", "quantity", "Not needed for services"), C("gst_rate", "Tax Rate", "rate", was=("Rate of Tax",)),
                                  C("taxable_value", "Total Taxable Value", "amount", was=("Taxable Value",)), *[replace(t, of_line=False, hint="") for t in TAXES]), where={"supplied_to__in": ("", "B2B", "B2C")}),)),
    Schedule("DOC", "Documents issued", "13",
             (Grid("DOC", "DOC", _SERIES, "Documents", where={"nature__in": [c for c, _ in GstDocument.DOCUMENTS]}),
              Grid("CHALLAN", "DOC", _SERIES, "Delivery Challans", where={"nature__in": [c for c, _ in GstDocument.CHALLANS]})),
             ("One line for each series of numbers. Total count is worked out from the first and the last number; type another one if that is not right.",)),
]
# How the columns of B2B, notes and exports differ from another's is in the tables above; the rest of the forms:
_SUPPLIER = (C("counterparty_name", "Supplier", "supplier"), C("counterparty_gstin", "Supplier GSTIN", "gstin"))
GSTR4 = [
    Schedule("INW_B2B", "B2B - purchases from registered suppliers", "4A, 4B",
             (Grid("INW_B2B", "INW", (*_SUPPLIER, STATE, RATE, TAXABLE, *TAXES), "Other than reverse charge", fixed={"inward_kind": "B2B"}, ref="4A"),
              Grid("INW_B2BR", "INW", (*_SUPPLIER, STATE, RATE, TAXABLE, *TAXES), "With reverse charge", fixed={"inward_kind": "B2BR"}, ref="4B"))),
    Schedule("INW_URD", "URD - purchases from unregistered suppliers", "4C",
             (Grid("INW_URD", "INW", (C("counterparty_name", "Supplier"), C("supplier_state", "State of the supplier", "state"), STATE, RATE, TAXABLE, *TAXES), fixed={"inward_kind": "URD"}),), ("Only purchases on which you pay the tax by reverse charge.",)),
    Schedule("INW_IMPS", "Import of Services", "4D", (Grid("INW_IMPS", "INW", (STATE, RATE, TAXABLE, TAXES[0], TAXES[3]), fixed={"inward_kind": "IMPS"}),)),
]
INTER_STATE = Schedule("IST", "Outward Inter-state taxable supplies details (not taken to return)", "3.2",
                       (Grid("IST", "IST", (C("customer_kind", "Supplied to", "choice"), STATE, C("taxable_value", "Taxable value", "amount"), C("igst", "IGST", "amount", needs="show_igst"))),))
_HSN_YEAR = (C("description", "Description", "text", "From the HSN code"), C("hsn_code", "HSN", "hsn", "Choose it from the list: type digits or words"), C("is_service", "Service", "yesno"), C("uqc", "Unit of measurement", "unit", "Not needed for services"), C("quantity", "Total Quantity", "quantity", "Not needed for services"),
             C("taxable_value", "Taxable Value", "amount"), C("gst_rate", "Rate of Tax", "rate"), *[replace(t, of_line=False, hint="") for t in TAXES])
# the other schedules of the annual forms are in tables (GstFormSchedule): these two have rows that are added
GSTR9 = [Schedule("HSN", "HSN-wise summary of outward supplies", "17", (Grid("HSN_OUT", "HSN", _HSN_YEAR, fixed={"supplied_to": ""}),)),
         Schedule("HSNI", "HSN-wise summary of inward supplies", "18", (Grid("HSN_IN", "HSN", _HSN_YEAR, fixed={"supplied_to": "INW"}),))]
SETOFF = "Set off of Tax paid & ITC against Tax payable"
# schedules of GSTR-3B and the others with fixed rows: key, name, table of the form (figures.py has the rows)
# (key, name, number in the form), and a fourth where the law brought it in later: the rule that says from when on it is there
FIXED = {
    "GSTR3B": [("OUT", "Outward Supplies and Inward supplies with reverse charge", "3.1, 3.1.1"), ("IST", INTER_STATE.label, INTER_STATE.ref), ("ITC", "ITC", "4"),
               ("EXI", "Exempt / non-taxable inward supplies", "5"), ("SET", SETOFF, "6.1")],
    "CMP08": [("CMP", "Self-assessed tax payment", "3")],
    "GSTR4": [("OUT4", "Rate-wise Outward supplies", "5, 6")],
}
OF_FORM = {
    "GSTR1": SCHEDULES, "GSTR1A": SCHEDULES, "GSTR4": GSTR4, "GSTR3B": [INTER_STATE], "GSTR9": GSTR9,
    "IFF": [s for s in SCHEDULES if s.key in ("AMEND_B2B", "AMEND_SEZ", "AMEND_CDNR", "B2B", "SEZ", "CDNR")],
}
ALL_GRIDS = [g for s in [*SCHEDULES, *GSTR4, INTER_STATE] for g in s.grids]
_MORE = {"supplied_to": "Supplies to", "is_service": "Service", "supply_type": "Kind of supply", "inward_kind": "Kind of supply", "cess_rate": "Cess (%)", "state_cess_rate": "State Cess (%)", "cess_per_unit": "Cess for each unit", "state_cess": "State Cess",
         "advance_kind": "Received or adjusted", "supply_from": "Period", "supply_to": "Period", "gst_rate": "Tax Rate", "original_from": "Original Period", "original_to": "Original Period"}

CORRECTING = "Correct what GSTR-1 of this period has"


def amending(form: str) -> str:
    """The heading over the ticks that show the columns for amendments."""
    return CORRECTING if form == "GSTR1A" else AMENDING


AMEND_TICKS = tuple(s.key for s in SCHEDULES if s.key.startswith("AMEND"))


def in_force(rows: list[tuple], day) -> list[tuple]:
    """Of tables or rows written as (key, name, something), those the form has on that day. A fourth entry is the name of a
    dated rule, as in Schedule.since: with a new row in the rule table the layout changes from that day on, not before."""
    return [r[:3] for r in rows if len(r) < 4 or rules.applies(r[3], day)]


def fixed_of(form: str, period: Period) -> list[tuple]:
    """The schedules with fixed rows a form has in this period."""
    return in_force(FIXED.get(form, []), period.end)


def of_period(form: str, period: Period) -> list[Schedule]:
    """The schedules a form has in this period: one that the law brought in later is not there before."""
    return [s for s in OF_FORM.get(form, []) if not s.since or rules.applies(s.since, period.end)]


def column_label(table: str, name: str) -> str:
    return next((c.label for g in ALL_GRIDS if g.table == table for c in g.columns if c.name == name), None) or _MORE.get(name, name)


def schedule(form: str, key: str) -> Schedule | None:
    return next((s for s in OF_FORM.get(form, []) if s.key == key), None)


def in_quarter(period: Period) -> str:
    """"Oct-Dec": the quarter without its year."""
    return f"{period.start:%b}-{period.end:%b}"


def label(form: str, key: str, period: Period) -> str:
    """The name of a form (key blank) or of one of its schedules, for this period."""
    quarterly = period.type == QUARTER
    if form in ("GSTR9", "GSTR9C"):
        from . import annual  # late: what these forms consist of is in tables, by year
        return annual.label(form, key, period)
    if not key:
        return {"GSTR1": f"GSTR-1 Sales - Period: {in_quarter(period)}" if quarterly else "GSTR-1 Sales (outward supplies)", "GSTR1A": f"GSTR-1A Amendments to GSTR-1 of current {'quarter' if quarterly else 'month'}",
                "GSTR3B": f"GSTR-3B Summary return - Period: {in_quarter(period)}" if quarterly else "GSTR-3B Summary return", "IFF": f"IFF - Invoice Furnishing Facility for {period.end:%B}",
                "CMP08": f"Self-assessed tax payment for Quarter-{period.quarter}", "GSTR4": "GSTR-4 Annual return of composition taxpayers"}[form]
    if key == "SET":
        return SETOFF + (" (for Quarter)" if quarterly else "")
    if key == "B2CL":
        return f"B2CL - sales to inter-state Consumers ({rules.b2c_large_limit(period.start, period.end)})"
    fixed = next((name for k, name, *_ in FIXED.get(form, []) if k == key), None)
    return fixed or schedule(form, key).label


def rows_of(grid: Grid, ret):
    model: type[PortalRow] = PortalRow.tables()[grid.table]
    return model.objects.filter(ret=ret, **(grid.where or grid.fixed))


def kinds_of(grid: Grid, column: Column) -> list[tuple[str, str]]:
    """What can be chosen in a column of this block."""
    allowed = grid.where.get(f"{column.name}__in")
    found = PortalRow.tables()[grid.table]._meta.get_field(column.name).choices
    return [(v, said) for v, said in found if allowed is None or v in allowed]


assert {k for k, _ in GstInward.KINDS} == {g.fixed["inward_kind"] for s in GSTR4 for g in s.grids}
