"""
The columns of the workbook, and what a cell means.

A cell has one plain form (a day as 2026-05-10, an amount as 1250.00, a code as in the return file). What is in the database is written in
that form too, so a workbook that comes back as it went out differs in nothing.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal

from apps.core.exceptions import BusinessRuleError
from apps.gst.intake.sheets import plain
from apps.gst.periods import start_of

from .. import deductions, fields, law, people
from ..models import EMPLOYEE_TYPES, KINDS, NEW_LAW, NON_RESIDENT, OLD_LAW, PAN_GIVEN, PAN_IN_FILE, PAN_STATES, SALARY, TCS, TdsChallan, TdsDeduction, TdsReturn

NO = "no"  # our own number of a record, in the last column
KEEP = "from the details"  # a figure that is made of parts: it is not typed, and stays as it is
YES_NO = (("Y", "Yes"), ("N", "No"))
COMPANY_OR_NOT = {"company": "COMPANY", "non company": "", "non-company": "", "noncompany": ""}


@dataclass(frozen=True)
class Col:
    key: str
    label: str
    kind: str = "text"      # text, date, amount, money (an amount, or KEEP), rate, pan, yes, code, codes, listed, choice, payee_kind, digits, id
    width: int = 14
    size: int = 25          # of a text
    list: str = ""          # one of the official code lists
    options: tuple = ()
    needed: bool = False
    hint: str = ""
    also: tuple = ()        # other headings for the same thing


def for_challans(ret: TdsReturn) -> list[Col]:
    words = law.of_year(ret.fy).words
    parts = [Col("surcharge", "Surcharge", "amount"), Col("cess", "Cess", "amount")] if ret.purpose in deductions.WITH_SURCHARGE[ret.law] else []
    return [
        Col("id", "Challan ID", "id", 11, 20, hint="Any number or name of your own. A deduction names its challan by it."), Col("date", "Date", "date", 13, needed=True, also=("Challan date", "Date of deposit", "Deposit date")),
        Col("code", words["code"], "code" if ret.law == OLD_LAW else "codes", 16, also=("Section code", "Section", "Payment code"), hint="" if ret.law == OLD_LAW else "One code, or several with their tax: 1023: 5000; 1027: 3000"),
        Col("tax", "Tax", "amount", also=("TDS", "TDS amount", "Income tax")), *parts, Col("interest", "Interest", "amount"), Col("fee", "Fee", "amount", also=("Late fee",)), Col("other", "Other", "amount", also=("Others", "Penalty")),
        Col("total", "Total", "amount", hint="Checked against its parts. Can be left blank.", also=("Total amount", "Challan amount")), Col("book_entry", "Book entry", "yes", 11), Col("serial_no", "Serial no.", "digits", 11, 20, also=("Challan serial no.", "Challan no.")),
        Col("bsr", "BSR code", "digits", 11, 20, also=("BSR",)), Col("minor_head", "Type of payment", "listed", 24, list="MINOR", also=("Minor head",)),
        Col("interest_here", "Interest allocated", "amount", 16, hint="The part of the interest that is for this quarter", also=("Interest for this quarter",)),
        Col("others_here", "Others allocated", "amount", 16, hint="The part of fee and other amounts that is for this quarter", also=("Others for this quarter",)),
        Col(NO, "CA Mitra no.", "id", 13, 20, hint="Leave it as it is. Blank for a new row."),
    ]


def for_deductions(ret: TdsReturn) -> list[Col]:
    words, tcs = law.of_year(ret.fy).words, ret.purpose == TCS
    out = [
        Col("challan", "Challan ID", "id", 11, 20, hint="As in the sheet Challan, or the serial number of a challan that is in CA Mitra already. Blank: no challan yet", also=("Challan", "Challan serial no.", "Challan no.")),
        Col("name", "Name", "text", 32, 75, needed=True, also=("Name of deductee", "Deductee name", "Party name", "Employee name")), Col("pan", "PAN", "pan", 14, hint="Or PANNOTAVBL, PANAPPLIED, PANINVALID", also=("PAN of deductee", "PAN no.")),
        *([] if ret.purpose == SALARY else [Col("kind", "Type", "payee_kind", 22, also=("Deductee type",))]),
        Col("amount", "Amount", "amount", needed=True, also=("Amount paid", "Amount paid or credited", "Payment amount")), Col("paid_on", "Date received or debited" if tcs else "Date paid", "date", 13, needed=True, also=("Date of payment", "Date paid or credited", "Payment date")),
        Col("deducted_on", "Date collected" if tcs else "Date deducted", "date", 13, also=("Date of deduction",)), Col("tax", "Tax", "amount", also=("TDS", "TDS amount", "Tax deducted"), hint="Blank: worked out"),
        *([Col("surcharge", "Surcharge", "amount"), Col("cess", "Cess", "amount")] if ret.purpose in deductions.WITH_SURCHARGE[ret.law] else []),
        Col("rate", "Rate", "rate", 9, hint="Another rate than the law's needs a reason", also=("Rate %", "TDS rate")), Col("reason", "Reason", "listed", 26, list="REASON", also=("Reason for lower or no deduction", "Remarks")),
        Col("certificate_no", "Certificate no.", "text", 16, 15), Col("code", words["code"], "code", 12, also=("Section code", "Section", "Payment code"), hint="Blank: that of the challan"),
    ]
    if ret.law == NEW_LAW and ret.purpose != SALARY:
        out.append(Col("uin", "UIN of the declaration", "text", 22, 26))
    if ret.purpose == NON_RESIDENT:
        out += [Col("remittance", "Nature of remittance", "listed", 26, list="REMITTANCE"), Col("grossing_up", "Grossing up", "choice", 12, options=YES_NO), Col("rate_basis", "Rate from Act or treaty", "choice", 14, options=(("A", "Act"), ("B", "Treaty"))),
                Col("ack_15ca", f"Form {words['remittance_form']} acknowledgement no.", "digits", 18, 15, also=("15CA acknowledgement no.", "15CA acknowledgement")), Col("country", "Country", "listed", 20, list="COUNTRY"), Col("tin", "TIN", "text", 18, 25), Col("address", "Address", "text", 34, 150), Col("email", "Email", "text", 24, 75),
                Col("phone", "Phone", "text", 15, 20)]
    if tcs:
        out += [Col("received", "Amount received", "amount"), Col("resident", "Resident", "choice", 11, options=YES_NO), Col("pe", "Permanent establishment in India", "choice", 14, options=YES_NO),
                Col("liable_to_tds", "Buyer must deduct TDS", "choice", 13, options=YES_NO, hint="Only if no tax is collected because the buyer deducts TDS"), Col("paid_serial", "Challan no. of that TDS", "digits", 12, 5),
                Col("paid_to_government", "Date of deposit of that TDS", "date", 13)]
    if ret.purpose in (NON_RESIDENT, TCS):
        out.append(Col("opting_out", "Opting out of the new regime", "choice", 13, options=YES_NO))
    return [*out, Col("note", "Note", "text", 28, 200), Col(NO, "CA Mitra no.", "id", 13, 20, hint="Leave it as it is. Blank for a new row.")]


def by_heading(columns: list[Col]) -> dict[str, Col]:
    """The names a heading can have. The names of the columns themselves come before the other names."""
    out = {plain(c.label): c for c in columns}
    for c in columns:
        for a in c.also:
            out.setdefault(plain(a), c)
    return out


# ---------------------------------------------------------------- a cell

class Words:
    """What the cells of one return can say. Made once for a file."""

    def __init__(self, ret: TdsReturn):
        self.ret = ret
        period = deductions.period_of(ret)
        self.codes, self.labels = {}, {}
        for day in dict.fromkeys((period.start, period.end, start_of(ret.fy))):
            for s in law.sections(ret.firm_id, ret.purpose, day):
                self.labels.setdefault(s["code"], s["label"])
                for name in (s["code"], s["label"], *([s["section"]] if ret.law == OLD_LAW and s["section"][:1].isdigit() else [])):
                    self.codes.setdefault(name.upper().replace(" ", ""), s["code"])
        self.lists: dict = {}

    def of_list(self, name: str) -> dict:
        if name not in self.lists:
            rows = {c.code: c.name for c in law.codes(name, self.ret.law, self.ret.purpose)}
            self.lists[name] = rows | ({deductions.OWN_REASON: "Other, written in the note"} if name == "REASON" else {})
        return self.lists[name]

    def options(self, c: Col) -> list[str]:
        """What the drop-down of a column offers."""
        if c.kind == "listed":
            return [self.shown(c, code) for code in self.of_list(c.list)]
        return {"choice": [label for _, label in c.options], "yes": ["Yes", "No"], "payee_kind": [label for k, label in KINDS if k]}.get(c.kind, [])

    def clean(self, c: Col, text: str) -> str:
        """The plain form, or an error that says what is wrong."""
        text = str(text if text is not None else "").strip()
        if not text or text == "-":
            return ""
        return getattr(self, f"_{c.kind}")(c, text)

    def _text(self, c, text):
        return fields.text(text, c.size, c.label)

    _id = _text

    def _date(self, c, text):
        return fields.date(text, c.label).isoformat()

    def _amount(self, c, text):
        return f"{fields.amount(text, c.label):f}"

    def _money(self, c, text):
        return KEEP if text.lower() == KEEP else self._amount(c, text)

    def _rate(self, c, text):
        return plain_rate(fields.rate(text, c.label))

    def _yes(self, c, text):
        if text.lower() not in ("y", "yes", "true", "1", "n", "no", "false", "0"):
            raise BusinessRuleError(f"{c.label}: Yes or No.")
        return "Yes" if fields.yes(text) else "No"

    def _pan(self, c, text):
        text = text.upper()
        if text in PAN_IN_FILE.values() or people.HIDDEN in text:
            return text
        said = {v.upper(): PAN_IN_FILE[k] for k, v in PAN_STATES if k != PAN_GIVEN}
        return said.get(text) or fields.pan(text, c.label)

    def _digits(self, c, text):
        text = text.removesuffix(".0").replace(" ", "")
        if not text.isdigit():
            raise BusinessRuleError(f"{c.label}: digits only.")
        return text

    def _code(self, c, text):
        found = self.codes.get(re.split(r"[,(]", text)[0].upper().replace(" ", "")) or self.codes.get(text.upper().replace(" ", ""))
        if not found:
            raise BusinessRuleError(f"'{text[:20]}' is not a {law.of_year(self.ret.fy).words['code'].lower()} of Form {law.form_of_year(self.ret.purpose, self.ret.fy).number}.")
        return found

    def _codes(self, c, text):
        """1023, or 1023: 5000; 1027: 3000"""
        parts = [p.strip() for p in re.split(r"[;\n]", text) if p.strip()]
        if len(parts) == 1 and not re.search(r"[:=]", parts[0]):
            return self._code(c, parts[0])
        out = []
        for p in parts:
            code, _, tax = re.sub("=", ":", p, count=1).partition(":")
            if not tax.strip():
                raise BusinessRuleError(f"{c.label}: write each code with its tax, like 1023: 5000; 1027: 3000.")
            out.append(f"{self._code(c, code.strip())}: {fields.amount(tax, 'Tax of ' + code.strip()):f}")
        return "; ".join(sorted(out)) if len(out) > 1 else out[0].split(":")[0]

    def _listed(self, c, text):
        rows = self.of_list(c.list)
        for name in (text, re.split(r"[,\s-]", text)[0]):
            if name.upper() in rows:
                return name.upper()
        found = [code for code, name in rows.items() if name.lower() == text.lower()]
        if len(found) != 1:
            raise BusinessRuleError(f"{c.label}: '{text[:30]}' is not on the list.")
        return found[0]

    def _choice(self, c, text):
        low = text.lower()
        found = [k for k, label in c.options if low in (k.lower(), label.lower(), f"{k}, {label}".lower())]
        if not found and len(low) > 2:  # the beginning is enough where only one begins so: "New regime"
            found = [k for k, label in c.options if label.lower().startswith(low)]
            found = found if len(found) == 1 else []
        if not found:
            raise BusinessRuleError(f"{c.label}: {' or '.join(label for _, label in c.options)}.")
        return found[0]

    def _payee_kind(self, c, text):
        low = text.lower()
        if low in COMPANY_OR_NOT:
            return COMPANY_OR_NOT[low]
        found = next((k for k, label in KINDS if k and low in (k.lower(), label.lower())), None)
        if found is None:
            raise BusinessRuleError(f"{c.label}: '{text[:30]}' is not on the list.")
        return found

    def shown(self, c: Col, value: str):
        """The plain form as a cell of a workbook."""
        if value in ("", None):
            return None
        if c.kind == "date":
            return dt.date.fromisoformat(value)
        if c.kind in ("amount", "rate", "money"):
            return value if value == KEEP else Decimal(value)
        if c.kind == "code":
            return self.labels.get(value, value)
        if c.kind == "listed":
            return f"{value}, {self.of_list(c.list).get(value, '')[:70]}"
        if c.kind == "choice":
            return dict(c.options).get(value, value)
        if c.kind == "payee_kind":
            return dict(KINDS).get(value, value)
        return value


def plain_rate(rate) -> str:
    return f"{rate.normalize():f}" if rate is not None else ""


def codes_of(text: str) -> list[tuple[str, Decimal | None]]:
    """The plain form of the payment codes of a challan, taken apart. A single code has no tax of its own."""
    return [(code, Decimal(tax) if tax else None) for code, _, tax in (p.partition(": ") for p in text.split("; "))] if text else []


# ---------------------------------------------------------------- what is there, in the same plain form

def of_challan(c: TdsChallan, ret: TdsReturn, ref: str = "") -> dict:
    mine = next((a for a in c.allocations.all() if (a.purpose, a.fy, a.quarter) == (ret.purpose, ret.fy, ret.quarter)), None)
    codes = sorted((x.code, x.tax) for x in c.codes.all())
    money = lambda v: f"{v:.2f}" if v else ""
    return {"id": ref, "date": c.date.isoformat(), "code": c.section or ("; ".join(f"{k}: {v:.2f}" for k, v in codes) if len(codes) > 1 else codes[0][0] if codes else ""), "total": money(c.total),
            **{k: money(getattr(c, k)) for k in ("tax", "surcharge", "cess", "interest", "fee", "other")}, "book_entry": "Yes" if c.book_entry else "", "serial_no": c.serial_no, "bsr": c.bsr, "minor_head": c.minor_head,
            "interest_here": money(mine.interest if mine else 0), "others_here": money(mine.others if mine else 0), NO: str(c.pk)}


def of_deduction(r: TdsDeduction, ref: str = "") -> dict:
    who, extra = r.deductee, r.extra or {}
    out = {"challan": ref, "name": who.name, "pan": pan_cell(who), "kind": who.kind, "amount": f"{r.amount:.2f}", "paid_on": r.paid_on.isoformat(), "deducted_on": r.deducted_on.isoformat() if r.deducted_on else "", "tax": f"{r.tax:.2f}",
           "surcharge": f"{r.surcharge:.2f}" if r.surcharge else "", "cess": f"{r.cess:.2f}" if r.cess else "", "rate": plain_rate(r.rate), "reason": r.reason, "certificate_no": r.certificate_no, "uin": r.uin, "code": r.code, NO: str(r.pk),
           "tin": who.tin, "address": who.address, "email": who.email, "phone": who.phone}
    for k in deductions.EXTRA:
        v = extra.get(k, "")
        out[k] = f"{fields.amount(v):.2f}" if v and k in ("received", "cash_excess") else v
    return out


def pan_cell(who) -> str:
    return who.pan or PAN_IN_FILE.get(who.pan_state, "")


def employee_type(text: str) -> str:
    low = str(text or "").strip().lower()
    if not low:
        return ""
    found = next((k for k, label in EMPLOYEE_TYPES if low in (k.lower(), label.lower())), None)
    if found is None:
        raise BusinessRuleError(f"Type: {', '.join(label for _, label in EMPLOYEE_TYPES)}.")
    return found
