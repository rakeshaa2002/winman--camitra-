"""
Return files in the official format: the .txt a return is made as, the .fvu the checking utility gives back, and the .tds from TRACES.

A line is one record, its fields divided by "^". Which field is what comes from the layouts of the format (tds.TdsLayout), never from here.
The file says itself whose it is and for which form, year and quarter.

NO REAL .tds FILE FROM TRACES HAS BEEN SEEN, and its layout is published nowhere. It is read by the positions of the regular format, which is
what it is said to follow; a line that does not fit is refused and not guessed at.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from apps.gst.periods import start_of
from apps.gst.rules import rupees
from apps.imports.staging import Unreadable, left_out

from .. import deductions, law
from ..models import CORRECTION, NEW_LAW, NON_RESIDENT, OLD_LAW, PAN_IN_FILE, REGULAR, SALARY, TCS, TdsLayout
from .run import CHALLAN, HEAD, ROW, Line

ZERO = Decimal(0)
FH, BH, CD, DD, SD, S16, C6A = "FH", "BH", "CD", "DD", "SD", "S16", "C6A"
FORM_AT, YEAR_AT, PERIOD_AT, TAN_AT = "form", "fy", "period", "tan"
NO_PAN_NEEDED = "PANNOTREQD"
OF_ADDRESS = ("door", "road", "area", "state", "pincode", "email", "std", "phone", "mobile_code", "mobile", "country")
DEDUCTOR = ("name", "branch", "deductor_type", *OF_ADDRESS, "government_state", "pao", "ddo", "pao_reg", "ddo_reg", "ministry", "ministry_other", "ain", "gstin",
            "p_name", "p_designation", "p_pan", *(f"p_{k}" for k in OF_ADDRESS))
BOOK_ENTRY = ("Y", "B")  # the older formats say Y, those of the new Act B
PARTS = ("tax", "surcharge", "cess", "interest", "fee", "other")
CASH = ("cash1", "cash2", "cash3", "cash4", "cash5", "cash6")


@dataclass
class Found:
    """What a return file says."""
    tan: str = ""
    pan: str = ""
    name: str = ""
    form: str = ""
    purpose: str = ""
    fy: str = ""
    quarter: int = 0
    law: str = ""
    token: str = ""
    version: str = ""
    lines: list[Line] = field(default_factory=list)
    left: list[dict] = field(default_factory=list)


def is_return_file(text: str) -> bool:
    first = next((x for x in text.splitlines() if x.strip()), "")
    parts = first.split("^")
    return len(parts) > 5 and parts[1].strip().upper() == FH


def read(name: str, text: str) -> Found:
    if not is_return_file(text):
        raise Unreadable("This is not a return file. It begins with a line like 1^FH^NS1^... (.txt, .fvu or .tds).")
    rows = [(n, [p.strip() for p in x.split("^")]) for n, x in enumerate(text.splitlines(), 1) if x.strip()]
    kinds = [r[1].upper() for _, r in rows if len(r) > 1]
    if kinds.count(BH) != 1:
        raise Unreadable(f"This file holds {kinds.count(BH)} returns. Upload one return in one file.")
    out = Found()
    layout = _layout(name, rows, out)
    head: dict = {}
    challans_, rows_, salaries, further = [], [], [], defaultdict(list)
    for n, parts in rows:
        kind = parts[1].upper() if len(parts) > 1 else ""
        if kind == FH:
            continue
        values = _fields(layout, kind, parts, n)
        if values is None:
            out.left.append(left_out(f"Line {n}, record {kind or '?'}", "SHAPE_MISMATCH", "This record is not in the format of this form. Look at the line in the file and enter it by hand if it is needed."))
            continue
        if kind == BH:
            head = values
        elif kind == CD:
            challans_.append((n, values))
        elif kind == DD:
            rows_.append((n, values))
        elif kind == SD:
            salaries.append((n, values))
        elif kind in (S16, C6A):
            further[(kind, values["salary"])].append(values)
    out.tan, out.name, out.token = head["tan"].upper(), head["name"], head.get("token") or head.get("previous_token") or ""
    out.pan = head["pan"].upper() if head["pan"].upper() != NO_PAN_NEEDED else ""
    _Maker(out, head).make(challans_, rows_, salaries, further)
    return out


def raw(name: str, text: str) -> list[tuple[int, str, dict | None]]:
    """The records as they stand in the file: (line, kind, {our name of the field: value}). None: not one of this format."""
    rows = [(n, [p.strip() for p in x.split("^")]) for n, x in enumerate(text.splitlines(), 1) if x.strip()]
    layout = _layout(name, rows, Found())
    return [(n, parts[1].upper(), _fields(layout, parts[1].upper(), parts, n)) for n, parts in rows if len(parts) > 1]


def _layout(name: str, rows, out: Found) -> TdsLayout:
    """Form, year and quarter stand in the same place in every version of the format, so they can be read before the version is known."""
    first, batch = rows[0][1], next(r for _, r in rows if len(r) > 1 and r[1].upper() == BH)
    any_ = [x[0] for x in TdsLayout.objects.order_by("-valid_from").first().records[BH]]
    get = lambda key: batch[any_.index(key)].upper() if any_.index(key) < len(batch) else ""
    form, year, period = get(FORM_AT), get(YEAR_AT), get(PERIOD_AT)
    m = re.fullmatch(r"(20\d\d|19\d\d)(\d\d)", year)
    if not m or int(m[2]) != (int(m[1]) + 1) % 100 or not re.fullmatch(r"Q[1-4]", period):
        raise Unreadable("The year or the quarter of this file cannot be read.")
    out.fy, out.quarter, out.form = f"{m[1]}-{m[2]}", int(period[1]), form
    act = law.of_year(out.fy)
    fits = next((f for f in law.forms() if f.law == act.code and f.number.upper() == form), None)
    if fits is None or not TdsLayout.objects.filter(law=act.code, purpose=fits.purpose).exists():
        raise Unreadable(f"Form {form or '?'} of {out.fy} is not one that can be read here.")
    out.purpose, out.law = fits.purpose, act.code
    correction = len(first) > 3 and first[3].upper() == "C"
    if correction and not name.lower().endswith(".tds"):
        raise Unreadable("This is a correction file: it holds only what was changed. Upload the regular return, or the consolidated file (.tds) from TRACES.")
    parts = ("Q4", "") if out.purpose == SALARY and out.quarter == 4 else ("",)
    start = start_of(out.fy)
    for part in parts:
        found = [x for x in TdsLayout.objects.filter(law=act.code, purpose=out.purpose, part=part, kind=REGULAR)]
        if found:
            layout = next((x for x in found if x.valid_from <= start and (x.valid_to is None or start <= x.valid_to)), None) or min(found, key=lambda x: abs((x.valid_from - start).days))
            out.version = f"{layout.version}{' (correction)' if correction else ''}"
            return layout
    raise Unreadable(f"No layout is loaded for Form {form}. {CORRECTION.title()} files are made from the regular one.")


def _fields(layout: TdsLayout, kind: str, parts: list[str], n: int) -> dict | None:
    """{our name: value}. Older versions have fewer fields at the end, so a short line is filled up; a longer one with something in it is refused."""
    names = [f[0] for f in layout.records.get(kind, [])]
    if not names or not any(names):
        return None
    if any(parts[len(names):]):
        raise Unreadable(f"Line {n}: this record ({kind}) has more fields than the official format of the form. The file is of another version, or not a return file of this form.")
    parts = parts + [""] * (len(names) - len(parts))
    return {k: v for k, v in zip(names, parts) if k and k != "blank"}


def money(text: str) -> Decimal:
    try:
        return Decimal(text or 0)
    except InvalidOperation:
        return ZERO


def _amount(value: Decimal) -> str:
    return f"{value:.2f}" if value else ""


class _Maker:
    """The records as lines of an import."""

    def __init__(self, out: Found, head: dict):
        self.out, self.head = out, head
        self.parts = out.purpose in deductions.WITH_SURCHARGE[out.law]

    def make(self, challans_, rows_, salaries, further):
        self.deductor()
        of = defaultdict(list)
        for n, r in rows_:
            of[r["challan"]].append(self.row(n, r))
        lines, ref = self.challans(challans_, of)
        numbered = []
        for number, rs in of.items():
            for r in rs:
                r.cells["challan"] = ref.get(number, "")
                numbered.append(r)
                if number not in ref:
                    r.note("The file names a challan that is not in it.", "warning", "challan")
        for i, r in enumerate(sorted(numbered, key=lambda r: r.at[1]), 1):
            r.key = f"{ROW}{i}"
        self.out.lines += [*lines, *sorted(numbered, key=lambda r: r.at[1])]
        if salaries:
            from . import salary_book
            self.out.lines += [salary_book.of_file(self.out, i, n, r, further.get((S16, r["number"]), []), further.get((C6A, r["number"]), [])) for i, (n, r) in enumerate(salaries, 1)]

    def deductor(self):
        h, new = self.head, self.out.law == NEW_LAW
        cells = {k: h.get(k, "") for k in DEDUCTOR}
        for p in ("", "p_"):
            cells[f"{p}{'post' if new else 'building'}"], cells[f"{p}{'district' if new else 'city'}"] = h.get(f"{p}2", ""), h.get(f"{p}5", "")
        if self.out.pan:
            cells["pan"] = self.out.pan
        elif h.get("pan"):
            cells["pan_not_required"] = "Yes"
        self.out.lines.append(Line(f"{HEAD}1", {k: v for k, v in cells.items() if v}, ["Line", 2]))

    def challans(self, rows, of) -> tuple[list[Line], dict[str, str]]:
        out, ref, there = [], {}, {}
        for n, r in rows:
            number, mine = r["number"], of.get(r["number"], [])
            nil, book = r["nil"].upper() == "Y", r["mode"].upper() in BOOK_ENTRY
            serial = (r.get("ddo_serial") if book else "") or r.get("serial_no") or r.get("ddo_serial") or ""
            if nil or not r["date"]:
                ref[number] = ""
                for x in mine:
                    x.note("In the file this payment stands under a nil challan: nothing was deposited for it.", name="challan")
                continue
            paid = {k: money(r.get(k, "")) for k in PARTS}
            line = Line(f"{CHALLAN}{len(out) + 1}", {"id": number, "date": r["date"], "book_entry": "Yes" if book else "", "serial_no": serial, "bsr": r["bsr"], "minor_head": r["minor_head"],
                                                    "interest_here": _amount(money(r["interest_here"])), "others_here": _amount(money(r["others_here"]))}, ["Line", n])
            key = (r["bsr"], r["date"], serial.lstrip("0"))
            first = there.get(key) if all(key) else None
            if first is not None:  # one payment at the bank that older returns list once for each section
                ref[number] = first.cells["id"]
                self._join(first, paid, line, mine)
                continue
            line.more = {"paid": {k: f"{v:f}" for k, v in paid.items()}, "section": r.get("section", "")}
            line.more["rows"] = mine
            there[key], ref[number] = line, number
            out.append(line)
        for line in out:
            self._finish(line)
        return out, ref

    def _join(self, first: Line, paid: dict, line: Line, mine: list[Line]):
        first.more["paid"] = {k: f"{Decimal(v) + paid[k]:f}" for k, v in first.more["paid"].items()}
        for k in ("interest_here", "others_here"):
            first.cells[k] = _amount(money(first.cells[k]) + money(line.cells[k]))
        first.more["rows"] = [*first.more["rows"], *mine]
        if not any("more than once" in x["text"] for x in first.notes):
            first.note("The file has this challan more than once, for its sections. It is one challan here, with the sum.")

    def _finish(self, line: Line):
        paid, rows, section = {k: Decimal(v) for k, v in line.more.pop("paid").items()}, line.more.pop("rows"), line.more.pop("section")
        if not self.parts and (paid["surcharge"] or paid["cess"]):
            line.note("Surcharge and cess of the file are added to the tax: a challan of this form has no columns for them.")
            paid["tax"] += paid["surcharge"] + paid["cess"]
            paid["surcharge"] = paid["cess"] = ZERO
        line.cells |= {k: _amount(v) for k, v in paid.items()} | {"total": _amount(sum(paid.values(), ZERO))}
        by_code: dict[str, Decimal] = defaultdict(Decimal)
        for r in rows:
            by_code[r.cells["code"]] += Decimal(r.cells["tax"] or 0) + Decimal(r.cells.get("surcharge") or 0) + Decimal(r.cells.get("cess") or 0)
        by_code.pop("", None)
        if self.out.law == OLD_LAW:
            line.cells["code"] = section or (max(by_code, key=by_code.get) if by_code else "")
            if not section and len(by_code) > 1:
                line.note(f"The file names no section for a challan. Its deductions are of {', '.join(sorted(by_code))}; it gets the one with the most tax.", name="code")
            return
        if not by_code:
            return
        used, tax = sum(by_code.values(), ZERO), paid["tax"]
        if used > tax:
            line.note(f"Its deductions come to {rupees(used)}, more than the tax of {rupees(tax)}. The payment codes are left blank: split the tax yourself.", "warning", "code")
            return
        most = max(by_code, key=by_code.get)
        if len(by_code) == 1:
            line.cells["code"] = most
            return
        if used < tax:
            by_code[most] += tax - used
            line.note(f"{rupees(tax - used)} of the challan is not used. It is put under payment code {most}.", name="code")
        line.cells["code"] = "; ".join(f"{k}: {v:.2f}" for k, v in by_code.items() if v)

    def row(self, n: int, r: dict) -> Line:
        out, tcs = self.out, self.out.purpose == TCS
        pan = r["pan"].upper()
        tax, surcharge, cess = (money(r["tax"]), money(r["surcharge"]), money(r["cess"])) if "tax" in r else (money(r["total"]), ZERO, ZERO)
        amount = money(r.get("value") or r["amount"]) if tcs else money(r["amount"])
        line = Line(ROW, {"challan": "", "name": r["name"], "pan": pan, "amount": f"{amount:.2f}", "paid_on": r["paid_on"], "deducted_on": r["deducted_on"], "code": r["code"], "rate": r["rate"] if money(r.get("rate", "")) else "", "reason": r["reason"],
                          "certificate_no": r["certificate_no"]}, ["Line", n])
        c = line.cells
        if not self.parts and (surcharge or cess):
            line.note("Surcharge and cess of the file are added to the tax: a row of this form has no columns for them.", name="tax")
            tax, surcharge, cess = tax + surcharge + cess, ZERO, ZERO
        c["tax"] = f"{tax:.2f}"
        if self.parts:
            c["surcharge"], c["cess"] = _amount(surcharge), _amount(cess)
        if out.law == NEW_LAW and out.purpose != SALARY and r.get("uin"):
            c["uin"] = r["uin"]
        if pan in PAN_IN_FILE.values() and r.get("status") == "1" and out.law == OLD_LAW and out.purpose != SALARY:
            c["kind"] = "COMPANY"
        if out.purpose == NON_RESIDENT:
            c |= {k: r.get(k, "") for k in ("remittance", "rate_basis", "ack_15ca", "country", "email", "phone", "address", "tin", "grossing_up")}
        if tcs:
            c |= {"received": _amount(money(r["amount"])) if r.get("value") else "", "resident": {"Y": "N", "N": "Y"}.get(r.get("non_resident", "").upper(), ""), "pe": r.get("pe", "").upper(), "liable_to_tds": r.get("liable_to_tds", "").upper(), "paid_serial": r.get("paid_serial", ""), "paid_to_government": r.get("paid_to_government", "")}
        if out.purpose in (NON_RESIDENT, TCS):
            c["opting_out"] = r.get("opting_out", "").upper()
        extra = {}
        if cash := sum((money(r.get(k, "")) for k in CASH), ZERO):
            extra["cash_excess"] = f"{cash:.2f}"
        if extra:
            line.more["extra"] = extra
        if r.get("mode", "O").upper() == "D":
            line.note("The file marks this row as deleted.", "warning")
        return line


