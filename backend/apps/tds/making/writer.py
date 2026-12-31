"""
The return file: one line for each record, its fields divided by "^".

Which fields a record has, their length, and under which conditions one is needed or stays empty is in the layout (TdsLayout.records and
.facts.rules). Here is only which value of the return goes into which field. What the format would refuse is not written wrongly and not
guessed: it becomes a problem with the place where it is put right.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field
from decimal import Decimal

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.reading import law as held
from apps.gst.periods import Period, month_start, start_of
from apps.gst.rules import rupees

from .. import challans, deductions, deductor, law
from ..models import COMPANY, CORRECTION, NEW_LAW, NON_RESIDENT, PAN_IN_FILE, REGULAR, RESIDENT, SALARY, TCS, TdsBase, TdsLayout, TdsReturn

ZERO = Decimal(0)
END = "\r\n"
MADE_WITH = "CA MITRA"
FH, BH, CD, DD, SD, S16, C6A = "FH", "BH", "CD", "DD", "SD", "S16", "C6A"
WORDS = tuple(PAN_IN_FILE.values())
PLAIN = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", "\u00a0": " ", "\n": " ", "\r": " ", "\t": " "})
NEEDED, BLANK, FREE, SIZE, ONE_OF = "need", "blank", "free", "size", "one of"

# Field of the file -> (screen, field on it, what it is called there). Without an entry the field has the same name.
PAYEE = {"pan": ("pan", "PAN"), "name": ("name", "Name"), "status": ("status_code", "Status"), "address": ("address", "Address"), "email": ("email", "Email"), "phone": ("phone", "Phone"), "tin": ("tin", "TIN"),
         "employee_id": ("employee_id", "Employee ID")}
OF_CHALLAN = {"date": ("date", "Date"), "bsr": ("bsr", "BSR code"), "serial_no": ("serial_no", "Serial no."), "ddo_serial": ("serial_no", "DDO serial no."), "minor_head": ("minor_head", "Type of payment"), "mode": ("book_entry", "Book entry"),
              "total": ("total", "Total")}
OF_ROW = {"code": ("code", ""), "amount": ("amount", "Amount"), "value": ("amount", "Amount"), "paid_on": ("paid_on", "Date paid"), "deducted_on": ("deducted_on", "Date deducted"), "rate": ("rate", "Rate %"), "total": ("tax", "Tax"),
          "reason": ("reason", "Reason"), "certificate_no": ("certificate_no", "Certificate no."), "uin": ("uin", "UIN"), "remittance": ("remittance", "Nature of remittance"), "country": ("country", "Country"),
          "ack_15ca": ("ack_15ca", "Acknowledgement no. of the remittance form"), "rate_basis": ("rate_basis", "Rate from the Act or the treaty"), "grossing_up": ("grossing_up", "Grossing up"), "opting_out": ("opting_out", "Opting out of the new regime"),
          "pe": ("pe", "Permanent establishment in India"), "non_resident": ("resident", "Resident"), "liable_to_tds": ("liable_to_tds", "TDS was deducted from the payment"), "paid_serial": ("paid_serial", "Challan no. of that TDS"),
          "paid_to_government": ("paid_to_government", "Date of deposit of that TDS"), **{f"cash{i}": ("cash_excess", "Cash withdrawn above the limit") for i in range(1, 7)}}
OF_SALARY = {"pan": ("pan", "PAN"), "name": ("name", "Name"), "from": ("employed_from", "Employed from"), "to": ("employed_to", "Employed to"), "category": ("employee_type", "Type"), "fund_from": ("fund", "Superannuation fund: from"),
             "fund_to": ("fund", "Superannuation fund: to"), "fund_name": ("fund", "Name of the superannuation fund"), "house": ("house", "House property"),
             **{f"{p}{i}_{k}": ("parties", f"{who} {i}: {k if k == 'name' else 'PAN'}") for p, who in (("l", "Landlord"), ("b", "Lender")) for i in range(1, 5) for k in ("name", "pan")}}
IN_WINDOW = {"earlier_filed": "Was this form filed for an earlier quarter?", "previous_token": "Token number of that return"}


@dataclass
class Made:
    """What came of it. `places` has one entry for each line: (screen, row, how a person finds it)."""
    layout: TdsLayout
    lines: list[str] = field(default_factory=list)
    places: list[list] = field(default_factory=list)
    problems: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    totals: dict = field(default_factory=dict)
    changes: object = None  # of a correction: what is different (correct/compare.py)

    @property
    def text(self) -> str:
        return END.join(self.lines) + END

    @property
    def fingerprint(self) -> str:
        """Of the return itself: the first line has the day on which the file was made."""
        return hashlib.sha256(END.join(self.lines[1:]).encode()).hexdigest()


def layout_of(ret: TdsReturn, kind: str = "") -> TdsLayout | None:
    """The official format of this form and quarter. None: it is not published yet. kind: another one than the return's own."""
    start, part = start_of(ret.fy), "Q4" if ret.purpose == SALARY and ret.quarter == 4 else ""
    kind = kind or (CORRECTION if ret.kind == CORRECTION else REGULAR)
    known = held(("tds layouts", ret.law, ret.purpose, part, kind), lambda: list(TdsLayout.objects.filter(law=ret.law, purpose=ret.purpose, part=part, kind=kind)))
    return next((x for x in known if x.valid_from <= start and (x.valid_to is None or start <= x.valid_to)), None)


NOT_RELEASED = "Official layout not released yet"


def why_not(ret: TdsReturn, kind: str = "") -> str:
    """Why no file can be made of this return, whatever is in it. Empty: one can."""
    layout, form = layout_of(ret, kind), f"Form {law.form_of_year(ret.purpose, ret.fy).number}"
    if layout is None:
        return f"{NOT_RELEASED}: {form}, quarter {ret.quarter}. Everything can be entered and checked; the file can be made once the format is out."
    if f"{start_of(ret.fy)}" < layout.facts["written_from"]:
        return f"{form} of {ret.fy} has an older format, from before {dt.date.fromisoformat(layout.facts['written_from']):%d-%m-%Y}. CA Mitra reads such files, and does not make them."
    if not kind and ret.kind == CORRECTION and not TdsBase.objects.filter(ret=ret).exists():
        return "This correction has no consolidated file behind it. Start it from the file of TRACES."
    return ""


def write(ret: TdsReturn, answers: dict | None = None, rows: list | None = None, held: list | None = None) -> Made:
    """rows and held: the deductions and the challans of the return, if they were read already."""
    if said := why_not(ret):
        raise BusinessRuleError(said, code="no_layout")
    if ret.kind == CORRECTION:
        from ..correct import file
        return file.write(ret, rows, held)
    return regular(ret, rows, held, answers)


def regular(ret: TdsReturn, rows: list | None = None, held: list | None = None, answers: dict | None = None) -> Made:
    """The whole return as it would be filed for the first time. For a correction this is what it is compared by."""
    return Writer(ret, layout_of(ret, REGULAR), ret.answers if answers is None else answers).write(rows, held)


class Writer:
    def __init__(self, ret: TdsReturn, layout: TdsLayout, answers: dict):
        self.ret, self.facts, self.answers = ret, layout.facts, answers
        self.made = Made(layout)
        self.records = layout.records
        self.rules: dict = {}
        for record, name, do, when, more in layout.facts["rules"]:
            self.rules.setdefault((record, name), []).append((do, when, more))
        self.period: Period = deductions.period_of(ret)
        self.today = clock.today()
        self.words = law.of_year(ret.fy).words
        self.new = ret.law == NEW_LAW

    # ------------------------------------------------ the file

    def write(self, rows: list | None = None, held: list | None = None) -> Made:
        ret = self.ret
        rows, held = deductions.of_return(ret) if rows is None else rows, list(challans.of_return(ret)) if held is None else held
        self.book = any(c.book_entry for c in held)
        self.add(FH, {"file_type": self.facts["file_type"], "upload_type": "R", "made_on": self.today, "sequence": 1, "uploader": "D", "tan": ret.tan.tan, "batches": 1, "utility": MADE_WITH}, ("file", None, ""))
        of: dict = {}
        for r in rows:
            of.setdefault(r.challan_id, []).append(r)
        blocks = [(c, of.get(c.pk, [])) for c in held] + ([(None, of[None])] if of.get(None) else [])
        people = []
        if "SD" in self.records:
            from . import salaries
            people = salaries.of(self)
        self.head(sum((c.total for c in held), ZERO), len(blocks), people)
        for number, (c, mine) in enumerate(blocks, 1):
            self.challan(number, c, mine)
        for p in people:
            p.write(self)
        self.with_pan(rows)
        self.sum_up(rows, held, people)
        return self.made

    def head(self, deposited: Decimal, blocks: int, people: list):
        ret, tan, data = self.ret, self.ret.tan, deductor.profile(self.ret.tan, self.ret.fy).data
        self.labels = {b.key: b.label for part in deductor.boxes(ret.law, tan.deductor_type) for b in part} | {"deductor_type": "Deductor type"} | {b.key: b.label for b in deductor.since_last(ret.law)}
        fifth, second = ("district", "post") if self.new else ("city", "building")
        values = {**data, **{f"{p}{k}": data.get(f"{p}{name}", "") for p in ("", "p_") for k, name in (("2", second), ("5", fifth))}}
        filed = self.answers.get("earlier_filed", "")
        form, year = law.form_of_year(ret.purpose, ret.fy).number, start_of(ret.fy).year
        two = lambda y: f"{y}{(y + 1) % 100:02d}"
        values |= {"batch": 1, "challans": blocks, "form": form, "previous_token": self.answers.get("earlier_token", ""), "tan": tan.tan, "pan": data.get("pan") or (deductor.NO_PAN if data.get("pan_not_required") else ""),
                   "ay": two(year + 1), "fy": two(year), "period": f"Q{ret.quarter}", "deductor_type": tan.deductor_type, "deposit_total": deposited, "ao_approval": "N", "earlier_filed": filed,
                   "address_changed": ret.answers.get("address_changed", ""), "p_address_changed": ret.answers.get("p_address_changed", "")}
        if ret.purpose == SALARY:
            values |= {"salaries": len(people)}
            if "SD" in self.records:
                values |= {"salary_total": sum((p.values["gross"] for p in people), ZERO), "seniors": 0, "seniors_total": ZERO}
        self.add(BH, values, ("deductor", None, ""), _book="Y" if self.book else "N")

    def challan(self, number: int, c, mine: list):
        """The challan, and the payments it is for. None: payments without tax, which stand under a nil challan."""
        rows = [self.row(number, n, c, r) for n, r in enumerate(mine, 1)]
        total = lambda k: sum((v.get(k) or ZERO for v, _, _ in rows), ZERO)
        values = {"batch": 1, "number": number, "rows": len(rows), "nil": "N" if c else "Y", "rows_deposited": total("deposited"), "rows_deducted": total("total"), **{f"rows_{k}": total(k) for k in ("tax", "surcharge", "cess")}}
        amounts = [f for f, _ in challans.AMOUNTS]
        if c is None:
            values |= {**dict.fromkeys([*amounts, "total", "interest_here", "others_here"], ZERO), "date": self.period.end}
            self.add(CD, values, ("deductions", None, "Payments without a challan"))
        else:
            where = f"Challan of {c.date:%d-%m-%Y}" + (f", no. {c.serial_no}" if c.serial_no else "")
            here = next((a for a in c.allocations.all() if (a.purpose, a.fy, a.quarter) == (self.ret.purpose, self.ret.fy, self.ret.quarter)), None)
            interest, others = (here.interest, min(here.others, c.other)) if here else (ZERO, ZERO)
            values |= {**{f: getattr(c, f) for f in amounts}, "total": c.total, "mode": self.facts["modes"]["book" if c.book_entry else "bank"], "bsr": c.bsr, self.facts["book_serial"] if c.book_entry else "serial_no": c.serial_no,
                       "date": c.date, "minor_head": c.minor_head, "interest_here": interest, "others_here": others}
            if "surcharge" not in {f[0] for f in self.records[CD]}:  # one figure for the tax in this format: surcharge and cess are part of it
                values["tax"] = c.tax_paid
            self.add(CD, values, ("challans", c.pk, where))
            asked = values["rows_deposited"] + interest + others + c.fee
            if asked > c.total:
                self.say("challans", c.pk, "balance", where, f"The deductions under this challan with its interest, fee and other amounts for this quarter come to {rupees(asked)}, and {rupees(c.total)} was paid. The official format does not take that.")
            if c.date < month_start(start_of(self.ret.fy), -12):
                self.say("challans", c.pk, "date", where, "The challan is from before the previous year. The official format does not take that.")
        for v, r, more in rows:
            self.add(DD, v, ("deductions", r.pk, f"{r.deductee.name}, {r.paid_on:%d-%m-%Y}"), payee=r.deductee, **more)

    def row(self, challan: int, number: int, c, r) -> tuple[dict, object, dict]:
        ret, who, extra, facts = self.ret, r.deductee, answers(r), self.facts
        pan, in_kind = who.pan_in_file, r.code in facts["in_kind"]
        known = pan not in WORDS
        tax, surcharge, cess, total = (ZERO, ZERO, ZERO, ZERO) if in_kind else (r.tax, r.surcharge, r.cess, r.total)
        rate = r.rate if r.typed != "TAX" or not r.amount else tax * 100 / (r.taxed_on or r.amount)  # that of the tax: surcharge and cess have their own fields
        rate = f"{rate if total else ZERO:.4f}"
        v = {"batch": 1, "challan": challan, "number": number, "mode": "O", "pan": pan, "pan_ref": f"D{who.pk:09d}", "name": who.name, "code": r.code, "paid_on": r.paid_on, "amount": r.amount, "tax": tax, "surcharge": surcharge, "cess": cess,
             "total": total, "deposited": r.total if in_kind and facts["in_kind_deposited"] else total, "deducted_on": r.deducted_on if total else None, "rate": rate, "reason": self.reason(r, known), "certificate_no": r.certificate_no,
             "book_entry": "Y" if self.new and (c or not total) else "N", "uin": r.uin}
        if ret.purpose == SALARY:
            v |= {"employee_id": number_of(who), "deposited_on": c.date if c and total else None}
        elif ret.purpose == RESIDENT:
            v["status"] = facts["status"].get("company" if who.kind == COMPANY else "other", "")
        elif ret.purpose in (NON_RESIDENT, TCS):
            v |= {"status": law.same_number("STATUS", ret.law, who.status_code, ret.purpose), "opting_out": extra.get("opting_out") or "N"}
        if ret.purpose == NON_RESIDENT:
            v |= {"remittance": extra.get("remittance", ""), "country": extra.get("country") or who.country, "grossing_up": extra.get("grossing_up") or "N", "rate_basis": extra.get("rate_basis", ""), "ack_15ca": extra.get("ack_15ca", ""),
                  "address": who.address, "email": who.email, "phone": "".join(x for x in who.phone if x.isdigit()), "tin": who.tin}
        if ret.purpose == TCS:
            abroad = extra.get("resident") == "N"
            received = Decimal(extra.get("received") or 0) or r.amount
            v |= {"non_resident": "Y" if abroad else "N", "pe": extra.get("pe", ""), "liable_to_tds": extra.get("liable_to_tds", ""), "paid_serial": extra.get("paid_serial", ""), "paid_to_government": on(extra.get("paid_to_government"))}
            if "value" in {f[0] for f in self.records[DD]}:  # the old format has the value of the sale and what was received apart
                v |= {"value": r.amount, "amount": received}
        if r.code in facts["cash"]:
            into = facts["cash"][r.code]
            name = into.get("") or into.get(rate)
            if name:
                v[name] = Decimal(extra.get("cash_excess") or 0) or None
            else:
                self.say("deductions", r.pk, "rate", f"{who.name}, {r.paid_on:%d-%m-%Y}", f"The official format has columns for this section at {' and '.join(f'{Decimal(x).normalize():f}%' for x in into)} only.")
        where = f"{who.name}, {r.paid_on:%d-%m-%Y}"
        if not self.period.holds(r.paid_on):
            self.say("deductions", r.pk, "paid_on", where, f"The payment is not in {self.period.label}. The official format takes payments of the quarter only.")
        if v["deducted_on"] and v["deducted_on"] < self.period.start:
            self.say("deductions", r.pk, "deducted_on", where, f"The tax was deducted before {self.period.label}. The official format does not take that.")
        if in_kind and not known:
            self.say("payees", who.pk, "pan", who.name, f"{self.words['code']} {r.code} is allowed only with a PAN.")
        remits = any(r.code in x.for_codes for x in law.codes("REMITTANCE", ret.law, ret.purpose)) if ret.purpose == NON_RESIDENT else False
        return v, r, {"_nil": "Y" if c is None and not r.total else "N", "_no_pan": "N" if known else "Y", "_remits": "Y" if remits else "N"}

    def reason(self, r, known: bool) -> str:
        if r.reason == deductions.OWN_REASON or (known and r.reason == self.facts["no_pan_reason"]):
            return ""  # a reason in words has no letter; and the letter for a missing PAN goes only with one that is missing
        return r.reason

    # ------------------------------------------------ one line

    def add(self, record: str, values: dict, place: tuple, payee=None, **facts):
        """Writes a record. Each field is brought into the form the layout wants, then held against its rules."""
        fields = self.records[record]
        n = len(self.made.lines) + 1
        text = {name: self.plain(values.get(name)) for name, *_ in fields if name != "blank"} | {"line": str(n), "record": record}
        seen = {**text, **facts}
        out = []
        for name, label, kind, size, must in fields:
            if name == "blank":
                out.append("")
                continue
            value = text[name]
            rules = self.rules.get((record, name), ())
            hold = [(do, more) for do, when, more in rules if all(_holds(seen, *w) for w in when)]
            if any(do == BLANK for do, _ in hold):
                value = ""
            elif not value:
                wanted = next((more for do, more in hold if do == NEEDED), None)
                if wanted is not None or (must == "M" and not any(do == FREE for do, _ in hold)):
                    self.wrong(record, name, label, place, payee, (wanted or {}).get("say") or "{} is missing")
            else:
                self.check(record, name, label, place, payee, value, kind, size, hold)
                if kind == "DATE" and isinstance(values.get(name), dt.date) and values[name] > self.today and name != "to":
                    self.wrong(record, name, label, place, payee, "{} is in the future, and the official format does not take that")
            out.append(value)
        self.made.lines.append("^".join(out))
        self.made.places.append(list(place))

    def check(self, record, name, label, place, payee, value, kind, size, hold):
        if not value.isascii() or "^" in value:
            odd = "".join(dict.fromkeys(ch for ch in value if not ch.isascii() or ch == "^"))
            self.wrong(record, name, label, place, payee, f"{{}} has characters that a return file cannot hold: {odd[:10]}")
        elif kind == "INTEGER" and not re.fullmatch(r"-?\d+(\.00)?", value):
            if re.fullmatch(r"-?\d+\.\d\d", value):
                self.wrong(record, name, label, place, payee, "{} has paise, and the official format takes whole rupees here")
            else:
                self.wrong(record, name, label, place, payee, "{} may have digits only")
        elif kind == "CHAR" and size.isdigit() and int(size) and len(value) > int(size):
            self.wrong(record, name, label, place, payee, f"{{}} has {len(value)} characters, and the return file has room for {size}")
        for do, more in hold:
            if do == SIZE and len(value) not in more["sizes"]:
                self.wrong(record, name, label, place, payee, f"{{}} has {' or '.join(str(x) for x in more['sizes'])} characters, and here are {len(value)}")
            elif do == ONE_OF and value not in more["values"]:
                self.wrong(record, name, label, place, payee, f"No tax is deposited for this row, and then the official format takes the reasons {', '.join(more['values'])} only")

    def plain(self, v) -> str:
        if v is None or v == "":
            return ""
        if isinstance(v, Decimal):
            return f"{v:.2f}"
        if isinstance(v, dt.date):
            return f"{v:%d%m%Y}"
        return " ".join(str(v).translate(PLAIN).split())

    # ------------------------------------------------ what is wrong, and where

    def wrong(self, record: str, name: str, label: str, place: tuple, payee, text: str):
        screen, row, where = place
        if record == BH:
            if name in IN_WINDOW:
                return self.say("file", None, name, "", text.format(IN_WINDOW[name]) + ".")
            ours = {f"{p}{k}": f"{p}{v}" for p in ("", "p_") for k, v in (("2", "post" if self.new else "building"), ("5", "district" if self.new else "city"))}.get(name, name)
            whose = "Responsible person: " if name.startswith("p_") else ""
            return self.say(screen, row, ours, where, text.format(whose + self.labels.get(ours, label)) + ".", self.labels.get(ours, label))
        if record == DD and name in PAYEE:
            screen, row, where, (ours, said) = "payees", payee.pk, payee.name, PAYEE[name]
        else:
            ours, said = {CD: OF_CHALLAN, DD: OF_ROW, SD: OF_SALARY}.get(record, {}).get(name, (name, ""))
        said = said or (self.words["code"] if name == "code" else label[:60])
        self.say(screen, row, ours, where, text.format(said) + ".", said)

    def say(self, screen: str, row, name: str, where: str, text: str, column: str = ""):
        found = {"screen": screen, "row": row, "field": name, "where": where, "text": text, "column": column}
        if not any((x["screen"], x["row"], x["field"], x["text"]) == (screen, row, name, text) for x in self.made.problems):
            self.made.problems.append(found)

    def with_pan(self, rows):
        """For some forms the checking utility takes a return only when so many of a hundred rows have a PAN; it rounds to the nearest whole row."""
        share, known = self.facts["valid_pans"], sum(1 for r in rows if r.deductee.pan_in_file not in WORDS)
        if known < (share * len(rows) + 50) // 100:
            self.say("payees", None, "pan", "", f"{known} of the {len(rows)} rows of this return have a valid PAN. The official checking utility refuses a return with fewer than {share} of 100.", "PAN")

    # ------------------------------------------------ totals

    def sum_up(self, rows, held, people):
        spent = challans.used([c.pk for c in held])
        left = [(c, c.tax_paid - spent.get(c.pk, ZERO)) for c in held]
        self.made.totals = {
            "challans": len(held), "rows": len(rows), "salaries": len(people), "amount": sum((r.amount for r in rows), ZERO), "deducted": sum((r.total for r in rows), ZERO), "deposited": sum((c.tax_paid for c in held), ZERO),
            "interest": sum((c.interest for c in held), ZERO), "fee": sum((c.fee for c in held), ZERO), "other": sum((c.other for c in held), ZERO), "paid": sum((c.total for c in held), ZERO),
            "elsewhere": sum((s for s in spent.values()), ZERO) - sum((r.total for r in rows if r.challan_id), ZERO), "unused": sum((b for _, b in left if b > 0), ZERO),
            "open": [{"id": c.pk, "date": c.date, "bsr": c.bsr, "serial_no": c.serial_no, "deposited": c.tax_paid, "used": spent.get(c.pk, ZERO), "balance": b} for c, b in left if b > 0]}
        quiet = sum(1 for r in rows if self.ret.purpose in (NON_RESIDENT, TCS) and not answers(r).get("opting_out"))
        if quiet:
            self.made.notes.append(f"Opting out of the new regime: {quiet} row{' says' if quiet == 1 else 's say'} nothing about it. The file says No there.")


def answers(r) -> dict:
    """The answers of a row. Where the row says nothing, those of its deductee hold."""
    m = r.deductee.more or {}
    known = {"opting_out": m.get("opt_out"), "resident": {"Y": "N", "N": "Y"}.get(m.get("non_res")), "pe": m.get("pe")}
    return {**{k: v for k, v in known.items() if v}, **{k: v for k, v in (r.extra or {}).items() if v not in ("", None)}}


def number_of(who) -> str:
    """The file takes digits only for the number of an employee. For one with letters in it, the number of the person here."""
    own = who.employee_id.strip()
    return own if own.isdecimal() and own.isascii() and len(own) <= 9 and int(own) else str(who.pk)


def on(text) -> dt.date | None:
    try:
        return dt.date.fromisoformat(text) if text else None
    except ValueError:
        return None


def _holds(seen: dict, name: str, op: str, value=None) -> bool:
    have = seen.get(name) or ""
    if op == "=":
        return have == value
    if op == "!=":
        return have != value
    if op == "in":
        return have in value
    if op == "not in":
        return have not in value
    if op == "filled":
        return bool(have)
    if op == "empty":
        return not have
    number = Decimal(have or 0)
    return {"zero": number == 0, "positive": number > 0, "<": value is not None and number < Decimal(value or 0)}[op]
