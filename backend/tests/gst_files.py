"""Files as the programs and the portal make them, for the tests of the GST imports."""
import datetime as dt
import io
import json

from openpyxl import Workbook


def book(sheets: dict[str, list[list]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        s = wb.create_sheet(name)
        for r in rows:
            s.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def upload(name: str, raw) -> io.BytesIO:
    f = io.BytesIO(raw if isinstance(raw, bytes) else json.dumps(raw).encode())
    f.name = name
    return f


SALES = ["Date", "Particulars", "Voucher Type", "Voucher No.", "GSTIN/UIN", "Gross Total", "Sales GST @ 18%", "Exempted sales", "CGST 9%", "SGST 9%", "IGST 18%", "Fright Charges Gst", "Round Off"]


def sales_register(rows, heads=SALES, title="Sales Register") -> bytes:
    """rows: lists in the order of SALES. With the lines Tally puts above and below."""
    width = len(heads)
    number = lambda i: sum((r[i] or 0) for r in rows if isinstance(r[i], int | float))  # noqa: E731
    total = ["", "Grand Total", *[""] * (width - 2)]
    for i, h in enumerate(heads):
        if h not in ("Date", "Particulars", "Voucher Type", "Voucher No.", "GSTIN/UIN"):
            total[i] = number(i)
    return book({title: [["Meera Traders"], ["12, MG Road, Bengaluru"], [title], ["1-Apr-25 to 30-Apr-25"], heads, *rows, total]})


def day(d: int, m: int = 4, y: int = 2025) -> dt.datetime:
    return dt.datetime(y, m, d)


def gstr1(gstin: str, fp: str, **tables) -> dict:
    return {"gstin": gstin, "fp": fp, "version": "GST3.2.1", "hash": "hash", **tables}


def det(rt, txval, inter=False, **more) -> dict:
    tax = round(txval * rt / 100, 2)
    return {"num": 1, "itm_det": {"rt": rt, "txval": txval, **({"iamt": tax} if inter else {"camt": tax / 2, "samt": tax / 2}), "csamt": 0, **more}}


GSTR4A_TOP = ["GSTIN of supplier", "Trade/Legal name of the Supplier", "Invoice details", None, None, None, "Place of supply", "Supply Attract Reverse Charge", "Rate (%)", "Taxable Value (\u20b9)", "Tax Amount", None, None, None]
GSTR4A_LOW = [None, None, "Invoice number", "Invoice type", "Invoice Date", "Invoice Value (\u20b9)", None, None, None, None, "Integrated Tax (\u20b9)", "Central Tax (\u20b9)", "State/UT tax (\u20b9)", "Cess (\u20b9)"]


def gstr4a(invoices, notes=(), amended=()) -> bytes:
    """invoices: (gstin, name, no, day, value, state, rc, rate, taxable, igst, cgst, sgst). A line with the sum follows each, as on the portal."""
    def lines(rows, kind):
        for g, name, no, when, value, state, rc, rate, taxable, i, c, s in rows:
            yield [g, name, no, "Debit Note" if str(no).startswith("DN") else kind, when, value, state, rc, rate, taxable, i, c, s, 0]
            yield [g, name, f"{no}-Total", None, when, value, state, rc, None, taxable, i, c, s, 0]
    note_low = [None if x is None else x.replace("Invoice", "Note") for x in GSTR4A_LOW]
    note_top = [None if x is None else x.replace("Invoice", "Note") for x in GSTR4A_TOP]
    top = lambda t: [["Goods and Services Tax - GSTR-4A"], [t]]  # noqa: E731
    return book({"Read me": [["Financial Year", "2024-25"]], "B2B": [*top("Taxable inward supplies received from registered persons"), GSTR4A_TOP, GSTR4A_LOW, *lines(invoices, "Regular")], "CDNR": [*top("Debit/Credit notes (Original)"), note_top, note_low, *lines(notes, "Credit Note")],
                 "B2BA": [*top("Amendments to invoices"), GSTR4A_TOP, GSTR4A_LOW, *lines(amended, "Regular")]})
