"""
The tables of the screens, described by the server: their columns with the words of the Act, their rows, and what can be picked. The page
only draws them. One row is one payee, one challan or one payment.
"""
from __future__ import annotations

from decimal import Decimal

from apps.core import clock
from apps.core.ay import ay_of, previous_year_end
from apps.gst.periods import start_of
from apps.gst.rules import rupees

from . import challans, deductions, interest, law, people, salary
from .models import NIL_RETURN, EMPLOYEE_TYPES, KINDS, NEW_LAW, NON_RESIDENT, OLD_LAW, PAN_STATES, SALARY, TCS, TdsReturn
from .rights import masked

ZERO = Decimal(0)
YES_NO = [("", ""), ("Y", "Yes"), ("N", "No")]


def _choices(pairs) -> list[dict]:
    return [{"value": v, "label": label} for v, label in pairs]


def _column(name: str, label: str, kind: str = "text", **more) -> dict:
    return {"name": name, "label": label, "kind": kind, **more}


def _block(key: str, title: str, columns: list[dict], rows: list[dict], *, can: bool, start: dict | None = None, total: dict | None = None) -> dict:
    return {"key": key, "title": title, "ref": "", "columns": columns, "rows": rows, "total": total, "can_add": can, "notes": [], "invoices": False, "start": {k: v for k, v in (start or {}).items() if v is not False}, "excel": False}


def _row(id_, values: dict, editable: list[str], *, remarks: list[dict] | None = None, can_delete: bool = True, shade: str = "", label: str = "") -> dict:
    return {"row_id": id_, "line_no": 1, "of": 1, "values": values, "editable": editable, "shade": shade, "state": "", "state_label": label, "error": "", "can_delete": can_delete, "can_keep": False, "minus": False,
            "remarks": remarks or []}


def _open(ret: TdsReturn) -> bool:
    return not ret.locked and ret.status != "READY" and ret.kind != NIL_RETURN


# ---------------------------------------------------------------- payees

def payees(ret: TdsReturn) -> dict:
    can, words = _open(ret), law.of_year(ret.fy).words
    days = deductions.period_of(ret)
    higher = law.param("non_filer_rate", days.start, ret.firm_id) is not None or law.param("non_filer_rate", days.end, ret.firm_id) is not None
    columns = [_column("name", "Name", wide=True), _column("pan", "PAN", "pan"), _column("pan_state", "If there is no PAN", "choice", options=_choices([("GIVEN", ""), *[(k, v) for k, v in PAN_STATES if k != "GIVEN"]]))]
    if ret.purpose == SALARY:
        columns = [_column("employee_id", "Employee ID"), columns[0], _column("designation", "Designation"), _column("employed_from", "Employed from", "date"), _column("employed_to", "Employed to", "date"), *columns[1:],
                   _column("employee_type", "Type", "choice", options=_choices([("", ""), *EMPLOYEE_TYPES]))]
    else:
        columns += [_column("company", "Company?", read_only=True, hint="From the fourth letter of the PAN"), _column("kind", "What it is", "choice", options=_choices(KINDS))]
        if ret.purpose != TCS:
            columns.append(_column("senior", "Senior citizen?", "yesno"))
    if ret.purpose == NON_RESIDENT:
        columns += [_column("country", "Country", "choice", options=_codes("COUNTRY", ret)), _column("tin", "Tax number there (TIN)"), _column("address", "Address", wide=True), _column("email", "Email", wide=True), _column("phone", "Phone")]
    if ret.purpose in (NON_RESIDENT, TCS) and law.codes("STATUS", ret.law, ret.purpose):
        columns.append(_column("status_code", "Status", "choice", options=_codes("STATUS", ret)))
    if higher:
        columns.append(_column("non_filer", "Returns not filed (206AB)?", "yesno"))
    columns += [_column("check", "PAN check", read_only=True), _column("check_name", "Name in the records", read_only=True), _column("more", "More", "link", read_only=True, hint="The full PAN, certificates for a lower rate, declarations")]
    editable = [c["name"] for c in columns if not c.get("read_only")] if can else []
    rows = []
    for p in people.of_return(ret):
        v = people.as_json(p)
        values = {c["name"]: v.get(c["name"], "") for c in columns} | {"company": "Company" if v["company"] else "Non-company" if v["kind"] else "", "check": v["check_label"], "more": "Open"}
        notes = [{"level": "warning", "text": f"The PAN belongs to {p.check_name}, not to {p.name}."}] if p.check_state == "NAME_DIFFERS" else []
        if p.check_state in ("INVALID", "INOPERATIVE"):
            notes.append({"level": "warning", "text": f"This PAN is {p.get_check_state_display().lower()}: the rate without a PAN applies ({words['no_pan']})."})
        rows.append(_row(p.id, values, editable, remarks=notes))
    said = "Employees" if ret.purpose == SALARY else law.told(ret.purpose, "Deductees")
    return {"block": _block("payees", said, columns, rows, can=can, start={"pan_state": "GIVEN", **({"kind": "", "senior": False} if ret.purpose not in (SALARY, TCS) else {})}), "lists": {}}


# ---------------------------------------------------------------- salary of the year

SHOWN = ("s17_1", "s17_2", "s17_3")


def salary_table(ret: TdsReturn) -> dict:
    """One row for each employee of the year. The figures are what the income tax engine worked out last (salary.remember)."""
    can = _open(ret)
    why = salary.refusal(ret.fy)
    regimes = [("new", "New"), ("old", "Old")]
    figure = lambda name, label, opens="", **more: _column(name, label, "amount", **({"opens": opens} if opens else {}), **more)
    auto = lambda name, label, opens="", hint="", **more: figure(name, label, opens, read_only=True, hint=hint or "Worked out", **more)
    columns = [_column("employee_id", "Employee ID"), _column("name", "Name", wide=True), _column("pan", "PAN", "pan"), _column("designation", "Designation"), _column("employed_from", "Employed from", "date"),
               _column("employed_to", "Employed to", "date"), _column("employee_type", "Type", "choice", options=_choices([("", ""), *EMPLOYEE_TYPES])), _column("regime", "Regime", "choice", options=_choices(regimes)),
               figure("s17_1", "Salary 17(1)", "salary"), figure("s17_2", "Perquisites 17(2)", "salary"), figure("s17_3", "Profits in lieu 17(3)", "salary"), auto("exempt", "Exempt allowances", "salary", "From the details of the salary"),
               figure("other_salary", "Salary, other employers", "other_salary"), auto("std", "Standard deduction"), figure("entertainment", "Entertainment allowance", hint="Government employees, old regime"),
               figure("ptax", "Professional tax", hint="Deducted in the old regime only"), figure("other_income", "Other income", "other_sources"), auto("house_property", "House property", "house_property", "From the details of each house"),
               figure("c80", "80C, 80CCC, 80CCD(1)", "chapter_via"), auto("d80", "80D", "chapter_via", "From its details"), figure("e80", "80E", "chapter_via"), auto("g80", "80G", "chapter_via", "From its details"),
               auto("via_rest", "Other Chapter VI-A", "chapter_via", "From its details"), auto("total_income", "Total income"), auto("tax", "Income tax"), auto("rebate", "Rebate 87A"), auto("surcharge", "Surcharge"), auto("cess", "Cess"),
               auto("relief", "Relief 89", "relief_head", "From its details"), auto("net_tax", "Net tax"), auto("here", "TDS here", hint="The deductions of the four quarters"), figure("other_tds", "TDS, other employers"),
               figure("source_tds", "TDS on other income"), figure("fund_tds", "TDS, superannuation fund", hint="Shown, but not taken off what is still to be deducted. CA to confirm"),
               _column("left", "Still to deduct", "balance", read_only=True, hint="Below zero: too much was deducted. Click for the tax of each month"), _column("more", "More", "link", read_only=True, hint="Both regimes, the monthly tax, landlords, lenders and the fund")]
    rows = []
    if not why:
        there, paid = salary.records(ret), salary.deducted(ret.tan, ret.fy)
        persons = {"employee_id", "name", "pan", "designation", "employed_from", "employed_to", "employee_type"}
        for p in salary.of_return(ret):
            s, here = there.get(p.id), sum(paid.get(p.id, {}).values(), ZERO)
            values = {k: v for k, v in people.as_json(p).items() if k in persons} | {"here": here, "more": "Open"}
            notes, typed = [], dict.fromkeys(salary.TYPED, 0)
            if s:
                regime, f = s.computation.filing_regime, s.figures["by"][s.computation.filing_regime]
                typed = s.figures["typed"] | {k: getattr(s, k) for k in salary.OWN}
                left = salary.shortfall(s, here)
                values |= {"regime": regime, "left": left, **{k: f[k] for k in f if k not in ("deductions", "exempt_lines", "ptax", "entertainment", "other_sources", "taxable")}, "other_income": f["other_sources"], **{k: v for k, v in typed.items()}}
                over = previous_year_end(ay_of(ret.fy)) < clock.today()
                if left > 0 and (over or (p.employed_to and p.employed_to < clock.today())):
                    notes.append({"level": "warning", "text": f"{'The year is over' if over else f'{p.name} has left'}, and {rupees(left)} of tax is not deducted."})
                if not p.has_pan and Decimal(f["net_tax"]):
                    notes.append({"level": "warning", "text": f"{p.name} has no valid PAN: the higher rate without a PAN applies to the salary too."})
            else:
                values |= {"regime": "", "left": -here if here else ZERO}
                if here:
                    notes.append({"level": "warning", "text": "Tax was deducted, but the salary of the year is not entered."})
            editable = [c["name"] for c in columns if not c.get("read_only") and (c["name"] in persons or c["name"] == "regime" or c["name"] in typed)] if can else []
            rows.append(_row(p.id, values, editable, remarks=notes, can_delete=bool(s) and can))
            rows[-1]["facts"] = {"salary": s.id if s else None, "typed": sorted(typed)}
    note = "" if ret.quarter == 4 else f"This goes into the return of Quarter 4 of {ret.fy}. Until then it shows what to deduct each month."
    return {"block": _block("salary", "Employees", columns, rows, can=can and not why, start={}), "lists": {}, "not_loaded": why, "note": note}


def _codes(kind: str, ret: TdsReturn, blank: bool = True, most: int = 90) -> list[dict]:
    rows = [{"value": c.code, "label": f"{c.code}, {c.name[:most]}"} for c in law.codes(kind, ret.law, ret.purpose)]
    return [{"value": "", "label": ""}, *rows] if blank else rows


def _sections(ret: TdsReturn) -> list[dict]:
    return [{"value": s["code"], "label": s["label"], "note": s["name"][:70] + (f" ({s['old']})" if s["old"] else "")} for s in law.sections(ret.firm_id, ret.purpose, start_of(ret.fy))]


# ---------------------------------------------------------------- challans

def the_challans(ret: TdsReturn) -> dict:
    can, words, old = _open(ret), law.of_year(ret.fy).words, ret.law == OLD_LAW
    parts = ret.purpose in deductions.WITH_SURCHARGE[ret.law]
    columns = [_column("no", "No.", "number", read_only=True), _column("date", "Date", "date"), _column("code", words["code"], "code", hint=None if old else "A challan with more than one payment code: enter them under Codes"),
               *([] if old else [_column("codes", "Codes", "link", read_only=True, hint="How the tax is split over payment codes")]), _column("tax", "Tax", "amount")]
    if parts:
        columns += [_column("surcharge", "Surcharge", "amount"), _column("cess", "Cess", "amount")]
    columns += [_column("interest", "Interest", "amount"), _column("fee", "Fee", "amount"), _column("other", "Other", "amount"), _column("total", "Total", "amount", read_only=True), _column("serial_no", "Serial no.", "digits"),
                _column("bsr", "BSR code", "known"), _column("book_entry", "Book entry?", "yesno"), _column("minor_head", "Type of payment", "choice", options=_codes("MINOR", ret, most=40)), _column("check", "Check with the bank", read_only=True),
                _column("interest_here", "Interest for this quarter", "amount"), _column("others_here", "Others for this quarter", "amount"), _column("used", "Used", "amount", read_only=True),
                _column("balance", "Balance", "balance", read_only=True, hint="Click it to see where the challan is used")]
    held = list(challans.of_return(ret))
    spent = challans.used([c.pk for c in held])
    warn = law.need("balance_warn", start_of(ret.fy), ret.firm_id)
    rows, total = [], {k: ZERO for k in ("tax", "interest", "fee", "other", "total", "used", "balance", *(("surcharge", "cess") if parts else ()))}
    labels = {s["code"]: s["label"] for s in law.sections(ret.firm_id, ret.purpose, start_of(ret.fy))}
    late = interest.of_challans(interest.report(ret)) if held else {}
    for n, c in enumerate(held, 1):
        v = challans.as_json(c, spent.get(c.pk, ZERO), ret)
        codes = [x["code"] for x in v["codes"]]
        values = {k: v[k] for k in ("date", "tax", "surcharge", "cess", "interest", "fee", "other", "total", "serial_no", "bsr", "book_entry", "minor_head", "interest_here", "others_here", "used", "balance")} | {
            "no": n, "check": v["check_label"], "code": (v["section_label"] if old else labels.get(codes[0], codes[0]) if len(codes) == 1 else f"{len(codes)} codes" if codes else ""), "codes": "Split" if len(codes) < 2 else "Open"}
        notes = []
        if v["elsewhere"]:
            notes.append({"level": "note", "text": f"Entered in {v['from']}. It is changed there; here only what is for this quarter."})
        if v["balance"] < 0:
            notes.append({"level": "warning", "text": f"Used for {rupees(-v['balance'])} more than was deposited."})
        elif v["balance"] > warn:
            notes.append({"level": "note", "text": f"{rupees(v['balance'])} of it is not used."})
        if c.check_state in ("PARTLY", "NOT_FOUND"):
            notes.append({"level": "warning", "text": "The bank has no such challan." if c.check_state == "NOT_FOUND" else "The bank has something else: " + ", ".join(f"{k} {x}" for k, x in c.check_differs.items()) + "."})
        if late.get(c.id, {}).get("left"):
            notes.append({"level": "warning", "text": f"Interest of {rupees(late[c.id]['asked'])} is due on its deductions, and {rupees(late[c.id]['left'])} of it is not paid yet. Pay it before the return is filed."})
        if c.date > clock.today() and c.tax:
            notes.append({"level": "warning", "text": "The date of the challan is in the future."})
        fixed = {"code"} if len(codes) > 1 else set()
        may = [x["name"] for x in columns if not x.get("read_only") and x["name"] not in fixed] if can else []
        if v["elsewhere"]:
            may = [x for x in may if x in ("interest_here", "others_here")]
        rows.append(_row(c.id, values, may, remarks=notes, can_delete=can and not v["elsewhere"]))
        for k in total:
            total[k] += v[k]
    usual = law.usual_head(ret.fy, ret.firm_id)
    lists = {"codes": _sections(ret), "known": [{"value": b, "label": b} for b in challans.known_bsr(ret.tan)]}
    return {"block": _block("challans", "Challans", columns, rows, can=can, total=total if rows else None, start={"minor_head": usual if any(c.code == usual for c in law.codes("MINOR", ret.law, ret.purpose)) else "", "book_entry": False}), "lists": lists}


# ---------------------------------------------------------------- deductions

FLAG_YN = _choices(YES_NO)


def the_deductions(ret: TdsReturn) -> dict:
    can, words = _open(ret), law.of_year(ret.fy).words
    tcs, parts = ret.purpose == TCS, ret.purpose in deductions.WITH_SURCHARGE[ret.law]
    reasons = [{"value": "", "label": ""}, *[{"value": c.code, "label": f"{c.code}, {c.name[:110]}"} for c in law.codes("REASON", ret.law, ret.purpose)], {"value": deductions.OWN_REASON, "label": "Other (write it in the note)"}]
    columns = [_column("challan", "Challan", "listed", list="challans"), _column("name", "Name", "payee"), _column("pan", "PAN", "pan"), _column("amount", "Amount", "amount"),
               _column("paid_on", "Date received or debited" if tcs else "Date paid or credited", "date", hint="The earlier of the two"), _column("deducted_on", "Date collected" if tcs else "Date deducted", "date"), _column("code", words["code"], "code"),
               _column("rate", "Rate %", "percent"), _column("tax", "Tax", "amount")]
    if parts:
        columns += [_column("surcharge", "Surcharge", "amount"), _column("cess", "Cess", "amount"), _column("total", "Total", "amount", read_only=True)]
    columns += [_column("reason", "Reason for lower or no tax", "choice", options=reasons), _column("certificate_no", "Certificate no."), *([_column("uin", "UIN of the declaration")] if ret.law == NEW_LAW and ret.purpose != SALARY else [])]
    if ret.purpose == NON_RESIDENT:
        columns += [_column("remittance", "Nature of remittance", "choice", options=_codes("REMITTANCE", ret)), _column("grossing_up", "Grossing up?", "choice", options=FLAG_YN),
                    _column("rate_basis", "Rate from", "choice", options=_choices([("", ""), ("A", "The Act"), ("B", "The treaty")])), _column("ack_15ca", f"Form {law.of_year(ret.fy).words['remittance_form']} acknowledgement no.", "digits"), _column("country", "Country", "choice", options=_codes("COUNTRY", ret)),
                    _column("tin", "TIN", read_only=True)]
    if tcs:
        columns += [_column("received", "Amount received", "amount"), _column("resident", "Resident?", "choice", options=FLAG_YN), _column("pe", "Permanent establishment in India?", "choice", options=FLAG_YN),
                    _column("liable_to_tds", "Buyer must deduct TDS?", "choice", options=FLAG_YN, hint="Only if no tax is collected because the buyer deducts TDS"), _column("paid_serial", "Challan no. of that TDS", "digits"),
                    _column("paid_to_government", "Date of deposit of that TDS", "date")]
    if ret.purpose in (NON_RESIDENT, TCS):
        columns.append(_column("opting_out", "Opting out of the new regime?", "choice", options=FLAG_YN, hint="Blank is written as No"))
    columns += [_column("note", "Note"), _column("why", "How it was worked out", read_only=True, wide=True)]
    held = list(challans.of_return(ret))
    spent = challans.used([c.pk for c in held])
    data = deductions.of_return(ret)
    editable = [c["name"] for c in columns if not c.get("read_only") and c["name"] != "pan"] if can else []
    rows, total = [], {k: ZERO for k in ("amount", "tax", *(("surcharge", "cess", "total") if parts else ()))}
    tins = {r.deductee_id: r.deductee.tin for r in data}
    for v in deductions.listed(ret, data):
        extra = v.pop("extra")
        values = {c["name"]: v.get(c["name"], extra.get(c["name"], "")) for c in columns} | {"code": v["code_label"], "tin": tins.get(v["deductee"], ""), "challan": v["challan"] or ""}
        row = _row(v["id"], values, editable, remarks=v["remarks"], can_delete=can, label={"RATE": "The rate was typed", "TAX": "The tax was typed"}.get(v["typed"], ""))
        rows.append(row | {"facts": {"typed": v["typed"], "deductee": v["deductee"], "code": v["code"], "challan": v["challan"], "taxed_on": v["taxed_on"]}})
        for k in total:
            total[k] += v[k]
    names = {}
    for p in people.of_return(ret):
        names[p.id] = {"value": p.id, "label": p.name, "note": masked(p.pan) or p.get_pan_state_display()}
    for r in data:
        names.setdefault(r.deductee_id, {"value": r.deductee_id, "label": r.deductee.name, "note": masked(r.deductee.pan)})
    lists = {"payees": sorted(names.values(), key=lambda x: x["label"].lower()), "codes": _sections(ret),
             "challans": [{"value": "", "label": "No challan yet"}, *[{"value": c.id, "label": f"{n}: {c.date:%d-%m-%Y}, {rupees(c.tax_paid)}", "deposited": c.tax_paid, "used": spent.get(c.pk, ZERO), "balance": c.tax_paid - spent.get(c.pk, ZERO)}
                                                                      for n, c in enumerate(held, 1)]]}
    return {"block": _block("deductions", "Collections" if tcs else "Deductions", columns, rows, can=can, total=total if rows else None), "lists": lists}
