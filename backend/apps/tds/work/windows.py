"""
The reports and small windows of the workspace that are tables: made here in one shape, drawn by one component, and written to Excel with the
same sheets, headings and lines. Nothing is worked out here that the checks, the interest or the tax audit do not work out already.
"""
from __future__ import annotations

import io
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.gst.periods import start_of
from apps.gst.rules import rupees

from .. import challans, checks, deductions, deductor, interest, law, pay, rates, returns
from ..certs import service as certs
from ..firm import audit
from ..models import (COMPANY, CORRECTION, NIL_RETURN, OLD_LAW, PAN_GIVEN, QUARTERLY, SALARY, TCS, TdsChallan, TdsChallanAllocation, TdsDeduction, TdsDueDate, TdsFile, TdsReturn)
from . import lists, table

ZERO = Decimal(0)
N, W = "n", "w"  # a figure; a text that is not broken into lines
BANK_NAMES = f"{lists.BSR}/names"  # what the firm calls a bank branch code
OLD_YEAR = "2025-26"
NOT_CHECKED = "Not checked"
day, money, some = table.day_text, table.money, table.some


@dataclass
class Tab:
    name: str
    columns: list[tuple]              # (heading, kind[, the heading over a group of columns])
    rows: list[dict] = field(default_factory=list)
    note: str = ""

    def add(self, *cells, tone="", **more):
        self.rows.append({"cells": ["" if c is None else str(c) for c in cells], "tone": tone, **more})

    def as_json(self) -> dict:
        return {"name": self.name, "note": self.note, "columns": [{"label": c[0], "kind": c[1] if len(c) > 1 else "", "group": c[2] if len(c) > 2 else ""} for c in self.columns], "rows": self.rows}


@dataclass
class Window:
    title: str
    tabs: list[Tab]
    notes: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)  # codes of the pages of the government
    width: int = 0
    of_return: bool = True  # with the line that says whose report it is
    excel: bool = True


def words(ret: TdsReturn) -> dict:
    return law.of_year(ret.fy).words


def called(form) -> str:
    old = law.earlier_number(form)
    return f"{form.number} [{'TCS' if form.purpose == TCS else old}]" if old else form.number


def _late(ret: TdsReturn) -> str:
    """398(3) [201(1A)] under the new Act, 201(1A) before it."""
    now, before = words(ret)["late_interest"], law.get(OLD_LAW).words["late_interest"]
    return now if ret.law == OLD_LAW else f"{now} [{before}]"


def _per_month(ret: TdsReturn, what: str) -> str:
    return rates.percent(law.need(what, returns.period_of(ret.fy, ret.quarter).end, ret.firm_id))


# ---------------------------------------------------------------- interest

def interest_report(ret: TdsReturn, **_) -> Window:
    got, held = interest.report(ret), {c.pk: (n, c) for n, c in enumerate(table.the_challans(ret), 1)}
    pay, ded, dept = f"For late payment u/s {_late(ret)} @ {_per_month(ret, 'interest_late_payment')}", f"For late deduction u/s {_late(ret)} @ {_per_month(ret, 'interest_late_deduction')}", "As per IT Department"
    t = Tab("Interest", [("Section", ""), ("Deductee", ""), ("Amount paid", N), ("TDS", N), ("Due date for deposit", W, pay), ("Date of deposit", W, pay), ("Delay in months", N, pay), ("Interest", N, pay),
                         ("Date of Expenditure", W, ded), ("Date of deduction", W, ded), ("Delay in months", N, ded), ("Interest", N, ded), ("Total interest", N), ("Challan details", W),
                         ("Delay in months", N, dept), ("Interest", N, dept), ("Delay in months", N, dept), ("Interest", N, dept), ("Total interest", N, dept)])
    for x in got["lines"]:
        a, g = x["actual"], x["department"]
        n, c = held.get(x["challan"], (0, None))
        t.add(x["code"], x["name"], money(x["amount"]), money(x["tax"]), day(x["due"]), day(x["deposited_on"]), a["payment_months"], money(a["payment"]), day(x["paid_on"]), day(x["deducted_on"]), a["deduction_months"], money(a["deduction"]),
              money(a["total"]), f"Sl.no.{n} {day(c.date)} Rs.{money(c.total)}" if c else "In no challan yet", g["payment_months"], money(g["payment"]), g["deduction_months"], money(g["deduction"]), money(g["total"]))
    s = got["total"]
    t.add("Total", "", "", money(s["tax"]), "", "", "", money(s["actual"]["payment"]), "", "", "", money(s["actual"]["deduction"]), money(s["actual"]["total"]), "", "", money(s["department"]["payment"]), "", money(s["department"]["deduction"]),
          money(s["department"]["total"]), tone="tot")
    fee = interest.late_fee(ret)
    notes = [got["note"], f"As on {got['as_on']:%d-%b-%Y}. A part of a month counts as a month."]
    if fee["days"] and fee["fee"]:
        notes.append(f"Late fee u/s {words(ret)['late_fee']}: {fee['days']} days, {money(fee['fee'])}.")
    return Window(f"{'TCS' if ret.purpose == TCS else 'TDS'} Interest calculation report", [t], [n for n in notes if n], width=1340)


# ---------------------------------------------------------------- short tax

def _full_pan(p) -> str:
    return p.pan if p.pan_state == PAN_GIVEN else p.get_pan_state_display()


def short_report(ret: TdsReturn, **_) -> Window:
    rows = deductions.of_return(ret)
    held = table.the_challans(ret)
    number, place, seen = {c.pk: n for n, c in enumerate(held, 1)}, {}, {}
    for r in ret.deductions.order_by("position", "id").values_list("pk", "challan"):
        seen[r[1]] = place[r[0]] = seen.get(r[1], 0) + 1
    by_id = {r.pk: r for r in rows}
    a = Tab("Short Deductions", [("Challan ID No.", N), ("Deduction ID No.", N), ("Deductee Name", ""), ("PAN", ""), ("Section", ""), ("Amount liable for TDS", N), ("Date", W), ("TDS Rate", N), ("TDS amount", N), ("Rate as per IT Act", N), ("Tax payable", N),
                                 ("Shortfall/ Excess (-)", N)])
    for x in table.due_of(ret, rows).values():
        if x["short"]:
            r = by_id[x["id"]]
            a.add(number.get(r.challan_id, ""), place.get(r.pk, ""), x["name"], _full_pan(r.deductee), x["code"], money(x["amount"]), day(r.paid_on), _rate(x["rate_used"]), money(x["tax"]), _rate(x["rate_due"]), money(x["tax_due"]), money(x["short"]), id=r.pk)
    if ret.purpose == SALARY:
        a.note = "The tax of a salary goes by the year: the last quarter shows it under Salary, in the row Shortfall."
        for x in checks.employees(ret):
            if x["short"]:
                a.add("", "", x["name"], _pan_of(ret, x["deductee"]), "", money(x["income"]), "", "", money(x["tax"] + x["elsewhere"]), "", money(x["tax_due"]), money(x["short"]))
    b = Tab("Short Challan amounts", [("ID No.", N), ("Section", ""), ("Amount", N), ("Serial No.", ""), ("Date", W), ("BSR Code", ""), ("Total TDS of linked Deductions", N), ("Shortfall/ Excess (-)", N), ("Challan verification result", "")])
    for x in checks.deposited_and_used(ret):
        if x["short"]:
            b.add(x["no"], x["code"], money(x["deposited"]), x["serial_no"], day(x["date"]), x["bsr"], money(x["used"]), money(x["short"]), x["check_label"] if x["checked_at"] else NOT_CHECKED)
    c = Tab("PAN Status", [("ID No.", N), ("Name of Deductee", ""), ("PAN of Deductee", ""), ("PAN Status (blank means not checked)", "")])
    order = {p.pk: n for n, p in enumerate(table.deductees(ret), 1)}
    for x in checks.pans(ret, rows):
        c.add(order.get(x["deductee"], ""), x["name"], _pan_of(ret, x["deductee"]) or x["said"], "" if x["state"] == "UNCHECKED" else x["said"])
    for t, said in ((a, "No tax is short."), (b, "Every challan is used in full."), (c, "All PANs are valid.")):
        if not t.rows:
            t.add(said)
    return Window("Short TDS Report", [a, b, c], ["Only lines with a difference, and PANs that are not checked, wrong or missing."], width=1320)


def _pan_of(ret: TdsReturn, pk: int) -> str:
    p = next((p for p in table.deductees(ret) if p.pk == pk), None)
    return p.pan if p is not None and p.pan_state == PAN_GIVEN else ""


def _rate(v) -> str:
    return "" if v is None else rates.percent(v)


# ---------------------------------------------------------------- the tax audit

def for_audit(ret: TdsReturn, **_) -> Window:
    """Of the whole year of this TAN, by section, from what is in the four forms now."""
    tan, name = ret.tan, ret.tan.client.name
    rets = [r for r in (returns.latest(tan, p, ret.fy, q) for p, _ in QUARTERLY for q in (1, 2, 3, 4)) if r is not None]
    form = {p: called(law.form_of_year(p, ret.fy)) for p, _ in QUARTERLY}
    names = {p: {s["code"]: s for s in law.sections(ret.firm_id, p, start_of(ret.fy))} for p, _ in QUARTERLY}
    typed = {(x.tan_id, x.purpose, x.code): x for x in (lambda a: a.lines.all() if a.pk else [])(audit.of(ret.firm, tan.client, ret.fy))}
    sums: dict = defaultdict(lambda: defaultdict(Decimal))
    for r in rets:
        for (_, purpose, code), x in audit._by_nature([r]).items():
            for k, v in x.items():
                sums[(purpose, code)][k] += v
        for d in r.deductions.filter(total=0):
            sums[(r.purpose, d.code)]["without"] += d.amount
    t = Tab("TDS", [("Deductor / Branch / Division (1)", W), ("TAN (2)", ""), ("TDS Section (3)", ""), ("Nature of payment (4)", ""), ("Total payments of specified nature (5)", N), ("Sum liable to TDS (6)", N), ("Sum where TDS made at specified rate (7)", N),
                    ("TDS done on column 7 (8)", N), ("Sum where TDS made at Lower Rate (9)", N), ("TDS done on column 9 (10)", N), ("TDS out of (8) & (10) not deposited (11)", N), ("Sum without TDS (12)", N), ("Form (13)", W), ("Salary excluded in Col 7 (14)", N)])
    for (purpose, code), x in sums.items():
        s, own = names[purpose].get(code, {}), typed.get((tan.pk, purpose, code))
        t.add(name, tan.tan, s.get("label", code), _nature(ret, code), money(own.total if own and own.total is not None else x["amount"]), money(own.liable if own and own.liable is not None else x["taxed"] + x["low_taxed"]), money(x["taxed"]), money(x["tax"]),
              money(x["low_taxed"]), money(x["low_tax"]), money(x["not_deposited"]), money(x["without"]), form[purpose], money(x["without"]) if purpose == SALARY else "")
    details = Tab("Return details", [("Deductor / Branch / Division", W), ("TAN", ""), ("Form No.", W), ("Quarter", ""), ("Due date", W), ("Date of filing", W), ("If return is inaccurate, details", ""), ("Return accurate?", "")])
    total = Tab("Interest on TDS", [("TAN", ""), ("Interest payable", N), ("Interest paid", N), ("Date of payment", W)])
    payable = Tab("Int Payable-TDS", [("TAN", ""), ("Form", W), ("Quarter", ""), ("Deductee", ""), ("Interest payable", N)])
    paid = Tab("Int Paid-TDS", [("Deductor", W), ("TAN", ""), ("Form", W), ("Quarter", ""), ("Challan Date", W), ("Challan Sl. No.", ""), ("Interest Paid", N), ("Interest Allocated", N), ("Challan Status", "")])
    due_all = ZERO
    for r in rets:
        filled = r.deductions.exists()
        if filled or r.locked:
            bad = r.defaults.filter(settled="").exists()
            details.add(name, tan.tan, form[r.purpose], f"Q{r.quarter}", day(returns.due_date(r)), day(r.filed_on), "There are defaults" if bad else "", "" if not r.locked else "No" if bad else "Yes")
        for x in interest.report(r)["lines"] if filled else ():
            if x["asked"]:
                due_all += x["asked"]
                payable.add(tan.tan, form[r.purpose], f"Q{r.quarter}", x["name"], money(x["asked"]))
    done = list(TdsChallanAllocation.objects.filter(challan__tan=tan, fy=ret.fy, interest__gt=0).select_related("challan").order_by("challan__date"))
    for a in done:
        paid.add(name, tan.tan, form[a.purpose], f"Q{a.quarter}", day(a.challan.date), a.challan.serial_no, money(a.challan.interest), money(a.interest), a.challan.get_check_state_display() if a.challan.checked_at else NOT_CHECKED)
    for part, said in ((t, "Nothing is entered in this year."), (details, "No return of this year has anything in it."), (payable, "No interest is payable."), (paid, "No interest was paid."), (total, "")):
        if not part.rows and said:
            part.add(said)
    if not due_all and not done:
        total.add("No interest is payable or paid.")
    else:
        total.add(tan.tan, money(due_all), money(sum((a.interest for a in done), ZERO)), ", ".join(dict.fromkeys(day(a.challan.date) for a in done)))
    told = Tab("Help", [("", "")])
    told.add("The table shows what is in the four forms now, returns that are not filed yet included.")
    told.add("Columns 5 and 6 come from the books. Until somebody enters them for the tax audit, they show the amounts of the returns.")
    told.add("Column 9 holds payments under a certificate, and payments with less tax than the rate asks for.")
    told.add("Send to the tax audit opens the report of this client. It takes the figures of the filed returns, and a named person confirms it.")
    return Window(f"TDS report for {words(ret)['audit'] if ret.law == OLD_LAW else _old_audit()}", [t, details, total, payable, paid, told], width=1340)


def _nature(ret: TdsReturn, code: str) -> str:
    return lists.section_text(ret, code).partition(" - ")[2]


def _old_audit() -> str:
    return law.get(OLD_LAW).words["audit"]


# ---------------------------------------------------------------- challans

def _chosen(ret: TdsReturn, given: dict):
    held = table.the_challans(ret)
    return next((c for c in held if str(c.pk) == str(given.get("column") or given.get("challan") or "")), None)


def utilisation(ret: TdsReturn, **given) -> Window:
    c = _chosen(ret, given)
    if c is None:
        raise BusinessRuleError("Select a challan first.")
    use, by = challans.where_used(c), {}
    form = {law.form_of_year(p, ret.fy).number: called(law.form_of_year(p, ret.fy)) for p, _ in QUARTERLY}
    for x in use["lines"]:
        by.setdefault((form.get(x["form"], x["form"]) + ("" if x["fy"] == ret.fy else f", {x['fy']}")), {})[x["quarter"]] = x["used"]
    t = Tab("", [("Form", W), ("Q1", N), ("Q2", N), ("Q3", N), ("Q4", N), ("Total Amount utilised", N)])
    for name, q in by.items():
        t.add(name, *(money(q.get(i, ZERO)) for i in (1, 2, 3, 4)), money(sum(q.values(), ZERO)))
    t.add("Total", "", "", "", "", money(use["used"]), tone="tot")
    return Window("Challan Utilisation details", [t], [f"Challan Amount: {money(use['deposited'])}. Balance: {money(use['balance'])}."], width=560, of_return=False, excel=False)


SHOWN = (("bsr", "Bank Branch Code"), ("date", "Date of Challan"), ("serial_no", "Challan No"), ("total", "Total Amount Deposited"), ("code", "Section Code"), ("minor_head", "Type of Payment"))


def validation(ret: TdsReturn, **given) -> Window:
    c = _chosen(ret, given)
    if c is None or not c.checked_at:
        raise BusinessRuleError("This challan is not checked yet. Right-click the column to check it.")
    own = {"bsr": c.bsr, "date": day(c.date), "serial_no": c.serial_no, "total": money(c.total), "code": ", ".join(table.codes_of(c)), "minor_head": lists.text(lists.MINOR, c.minor_head, ret)}
    t, differs = Tab("", [("Description", ""), ("Bank values", ""), ("Result", W)]), c.check_differs or {}
    nothing = c.check_state == "NOT_FOUND"
    for key, label in SHOWN:
        bad = key in differs
        t.add(label, "" if nothing else _bank(ret, key, differs[key]) if bad else own[key], "Not found" if nothing else "Not matched" if bad else "Matched", tone="err" if bad or nothing else "")
    for key, v in differs.items():
        if key not in dict(SHOWN):
            t.add(key.replace("_", " ").capitalize(), money(v), "Not matched", tone="err")
    return Window("Challan validation details", [t], [f"Checked on {c.checked_at:%d-%b-%Y}{', ' + c.check_source if c.check_source else ''}."], width=560, of_return=False, excel=False)


def _bank(ret: TdsReturn, key: str, v: str) -> str:
    if key == "date":
        y, m, d = v.split("-")
        return day(clock.today().replace(year=int(y), month=int(m), day=int(d)))
    return money(v) if key == "total" else lists.text(lists.MINOR, v, ret) if key == "minor_head" else v


def bank_codes(ret: TdsReturn, **_) -> Window:
    known = {x.label: x.code for x in table.user_list(ret.firm, BANK_NAMES)}
    t = Tab("", [("Bank Branch Code", W), ("Bank and branch", "")])
    for x in lists.of(lists.BSR, ret):
        t.add(x.label, known.get(x.label, ""))
    return Window("Bank Branch Codes", [t], ["Type the name of the bank and branch beside its code. A new code joins the list when a challan with it is saved, or with F3."], width=520, of_return=False, excel=False)


def to_pay(ret: TdsReturn, **_) -> Window:
    """Tax of this form and quarter that is in no challan yet: by section, companies apart from everybody else."""
    by: dict = defaultdict(lambda: [ZERO, ZERO, ZERO])
    for r in deductions.of_return(ret):
        if r.challan_id is None and r.total:
            for i, v in enumerate((r.tax, r.surcharge, r.cess)):
                by[(r.code, r.deductee.kind == COMPANY)][i] += v
    t = Tab("", [("Section", ""), ("Payee", W), ("Tax", N), ("Surcharge", N), ("Cess", N), ("Total", N)])
    for (code, company), (tax, sc, cess) in sorted(by.items()):
        t.add(lists.section_text(ret, code), "Company" if company else "Other than company", money(tax), some(sc), some(cess), money(tax + sc + cess), copy=[2, 3, 4, 5])
    if by:
        t.add("Total", "", *(money(sum((x[i] for x in by.values()), ZERO)) for i in (0, 1, 2)), money(sum((sum(x) for x in by.values()), ZERO)), tone="tot")
        note = "Copy the figures to e-Pay Tax. The payment is made there, by you."
    else:
        t.add("All tax of this form and quarter is in a challan.")
        note = "Deductions that are in no challan yet stand here by section."
    return Window("e-Challan", [t], [note, f"Challan {words(ret)['challan']}."], ["EPAY"], width=760)


def paper_challan(ret: TdsReturn, **_) -> Window:
    """For the counter of a bank: what the challan asks for, from the tax that is in no challan yet. Companies have a challan of their own."""
    code, form = law.of_year(ret.fy).code, law.form_of_year(ret.purpose, ret.fy)
    by: dict = {}
    for r in deductions.of_return(ret):
        if r.challan_id is None and r.total:
            x = by.setdefault(pay.head_of(r.deductee, ret.purpose), {}).setdefault(r.code, [ZERO, ZERO, ZERO])
            for i, v in enumerate((r.tax, r.surcharge, r.cess)):
                x[i] += v
    data, usual, tabs = deductor.profile(ret.tan, ret.fy).data, law.usual_head(ret.fy, ret.firm_id), []
    for head, codes in sorted(by.items()):
        t = Tab(law.code_name("MAJOR", code, head) or head, [("", ""), ("", N)])
        for a, b in (("TAN", ret.tan.tan), ("Name", data.get("name") or ret.tan.client.name), ("City and pincode", " ".join(x for x in (data.get("city"), data.get("pincode")) if x)), (words(ret)["year"], ret.fy), ("Form", called(form)),
                     ("Major head", f"{head} - {law.code_name('MAJOR', code, head)}"), ("Type of payment", f"{usual} - {law.code_name('MINOR', code, usual)}")):
            t.add(a, b)
        for c, v in sorted(codes.items()):
            t.add(f"Section {lists.section_text(ret, c)}", money(sum(v)))
        for i, label in enumerate(("Tax", "Surcharge", "Cess")):
            t.add(label, money(sum((v[i] for v in codes.values()), ZERO)))
        t.add("Total", money(sum((sum(v) for v in codes.values()), ZERO)), tone="tot")
        tabs.append(t)
    if not tabs:
        tabs = [Tab("", [("", ""), ("", N)])]
        tabs[0].add("All tax of this form and quarter is in a challan. There is nothing to pay.", "")
    return Window("Paper Challan", tabs, [f"Challan {words(ret)['challan']}. Filled from the deductions that are in no challan yet.", "A company and an office that needs a tax audit pay at the e-Pay Tax page and not at the counter."], ["EPAY"], width=640)


# ---------------------------------------------------------------- the return

def control_totals(ret: TdsReturn, **_) -> Window:
    rows, held = deductions.of_return(ret), table.the_challans(ret)
    t = Tab("", [("Return Type", ""), ("No. of deductee records", N), ("Amount paid", N), ("Tax deducted", N), ("Tax deposited (total challan amount)", N)])
    t.add("NIL" if ret.kind == NIL_RETURN else "CORRECTION" if ret.kind == CORRECTION else "REGULAR", len(rows), money(sum((r.amount for r in rows), ZERO)), money(sum((r.total for r in rows), ZERO)), money(sum((c.total for c in held), ZERO)))
    name = law.form(ret.purpose, start_of(OLD_YEAR)).paper_name  # people go on calling it by its old number
    return Window(f"{name + ', ' if name else ''}control totals", [t], ["The signed paper is made by the official checker together with the return file: see e-Return."], width=700)


def due_dates(ret: TdsReturn, **_) -> Window:
    """For the four quarters of the year: statement and certificate."""
    t = Tab("", [("What", ""), *((f"Q{q}", W) for q in (1, 2, 3, 4))])
    office = returns.government(ret.tan)
    for what in (TdsDueDate.STATEMENT, TdsDueDate.CERTIFICATE):
        by: dict = {}
        for purpose, _ in QUARTERLY:
            form = law.form_of_year(purpose, ret.fy)
            if what == TdsDueDate.CERTIFICATE and purpose == SALARY:
                days = ("", "", "", day(law.due(ret.firm_id, what, purpose, returns.period_of(ret.fy, 4), office)))
            else:
                days = tuple(day(law.due(ret.firm_id, what, purpose, returns.period_of(ret.fy, q), office)) for q in (1, 2, 3, 4))
            by.setdefault(days, []).append(form.number if what == TdsDueDate.STATEMENT else form.certificate)
        for days, forms in by.items():
            t.add(f"{'Statement' if what == TdsDueDate.STATEMENT else 'Certificate'} {', '.join(dict.fromkeys(forms))}", *days)
    notes = [d.description for d in law.rows(TdsDueDate, ret.firm_id) if d.what == TdsDueDate.DEPOSIT and not d.only_for and d.description and d.holds(returns.period_of(ret.fy, ret.quarter).end)]
    return Window("Due dates", [t], list(dict.fromkeys(notes)), width=700, of_return=False, excel=False)


def hints(ret: TdsReturn, **given) -> Window:
    """What the software thinks of the selected deduction."""
    r = ret.deductions.select_related("deductee", "challan").filter(pk=given.get("column") or 0).first() if str(given.get("column") or "").isdigit() else None
    if r is None:
        raise BusinessRuleError("Fill the name, the amount and the date first. Then there is something to say about this column.")
    t = Tab("", [("", W), ("", "")])
    t.add("Section", lists.section_text(ret, r.code) or "Not chosen yet")
    if ret.purpose != SALARY:
        x = table.due_of(ret, [r]).get(r.pk)
        if x and x["tax_due"] is not None:
            t.add("Rate", f"{_rate(x['rate_due'])}. {x['why']}".strip())
            t.add("Tax typed", money(x["tax"]))
            t.add("Tax due", money(x["tax_due"]))
            if x["short"]:
                t.add("Short" if x["short"] > 0 else "Excess", money(abs(x["short"])), tone="err")
            if x["note"]:
                t.add("Note", x["note"])
        else:
            t.add("Rate", "Type the tax: this code has no fixed rate." + (f" {x['why']}" if x and x["why"] else ""))
    else:
        t.add("Tax", "The tax of a salary goes by the year. The Salary screen of the last quarter shows what is still to be deducted.")
    last = interest.Clerk(ret.tan, ret.purpose, clock.today()).due(r.deducted_on) if r.deducted_on else None
    t.add("Deposit by", day(last) or ("Type the deduction date first." if not r.deducted_on else "No day is loaded."))
    if r.challan_id and last and r.challan.date > last:
        t.add("Deposited", f"{day(r.challan.date)}, late. The interest stands under Tools, Interest calculation.", tone="err")
    return Window(f"Hints for {r.deductee.name}", [t], width=560, of_return=False, excel=False)


def rate_list(ret: TdsReturn, **_) -> Window:
    """Section by section: the rate for a company and for others."""
    by: dict = {}
    on = start_of(ret.fy)
    for r in law.rules(ret.firm_id, on, ret.purpose):
        if not r.code:
            continue
        x = by.setdefault(r.code, {"name": r.short, "label": r.label, "old": r.old_section, "company": "", "others": ""})
        said = "" if r.rate is None else rates.percent(r.rate)
        if r.payee in (COMPANY, "ANY", "NOT_INDIVIDUAL", "NOT_IND_HUF"):
            x["company"] = x["company"] or said
        if r.payee not in (COMPANY, "NOT_IND_HUF", "NOT_INDIVIDUAL") or (r.payee != COMPANY and not x["others"]):
            x["others"] = x["others"] or said
    t = Tab("", [("Section", W), ("Nature of payment", ""), ("Old section", W), ("Company", N), ("Others", N)])
    for x in by.values():
        t.add(x["label"], x["name"], x["old"], x["company"], x["others"])
    if not by:
        t.add("No rates are loaded for this form and year. The tax is typed.")
    return Window("TDS Default Rates", [t], [f"{words(ret)['year']} {ret.fy}, rates of {on:%d-%b-%Y}. A rate that is changed under Rates and dates holds for your firm only.", "An empty rate: the tax is typed, because this section has no fixed rate."], width=760)


# ---------------------------------------------------------------- what was there before

def processing(ret: TdsReturn, **_) -> Window:
    t = Tab("", [("TAN", ""), ("Name", ""), ("Form No.", W), ("Quarter", ""), ("Status", ""), ("Statement Type", ""), ("Date of filing", W), ("Status as on date", W), ("Remarks", "")])
    for r in ret.tan.returns.filter(fy=ret.fy, locked=True).prefetch_related("events").order_by("purpose", "quarter", "number"):
        last = next((e for e in r.events.all() if e.status == r.status), None)
        t.add(ret.tan.tan, ret.tan.client.name, called(law.form_of_year(r.purpose, r.fy)), f"Q{r.quarter}", r.get_status_display(), "Correction" if r.kind == CORRECTION else "Regular", day(r.filed_on), day(last.on or last.at.date()) if last else "", last.note if last else "", id=r.pk)
    if not t.rows:
        t.add("Nothing of this file is filed yet.")
    return Window("e-Return Processing Status", [t], ["This is what is entered in CA Mitra. Look at the status on TRACES and enter it, or bring in the list you download there under Firm view, Filed returns."], ["TRACES"], width=1100)


def login(ret: TdsReturn, **_) -> Window:
    """What the page of the government asks for before a request, each with a Copy button. The password is never shown: only whether a login is saved."""
    from apps.portal.models import PortalCredential
    saved = PortalCredential.objects.filter(client_id=ret.tan.client_id).first()
    ours = bool(saved and ret.tan.tan and saved.username.strip().upper() == ret.tan.tan)  # the login of the PAN is not the one of the TAN
    first = ret.tan.returns.filter(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter).exclude(token_no="").order_by("number").first()
    t = Tab("", [("", ""), ("", W)])
    t.add("User name", ret.tan.tan, copy=[1])
    t.add("Saved login", "yes" if ours else "no")
    t.add("PRN of the original return", first.token_no if first else "Not filed yet, or its number is not entered", copy=[1] if first else [])
    for a, b in (("TAN", ret.tan.tan), (words(ret)["year"], ret.fy), ("Form", law.form_of_year(ret.purpose, ret.fy).number), ("Quarter", f"Q{ret.quarter}")):
        t.add(a, b, copy=[1])
    return Window("Login", [t], ["To request for another quarter or form, open that quarter first.", "You type the password, the captcha and the OTP yourself. CA Mitra sends nothing."], ["TRACES", "PORTAL"], width=560, of_return=False, excel=False)


def pending(ret: TdsReturn, **_) -> Window:
    """Every form and quarter of the file that still needs something."""
    t = Tab("", [("Form", W), ("Quarter", ""), ("Last date", W), ("State", ""), ("What is left", "")])
    from . import errors
    today = clock.today()
    for purpose, _ in QUARTERLY:
        for q in (1, 2, 3, 4):
            r = returns.latest(ret.tan, purpose, ret.fy, q)
            if r is None or not (r.deductions.exists() or r.locked or r.kind == NIL_RETURN):
                continue
            left = []
            if not r.locked:
                n = len(errors.of(r))
                left.append(f"{n} {'error' if n == 1 else 'errors'}" if n else "The return file is to be made and filed")
            left += [f"Asked for at {p['source_label']} on {p['asked_on']:%d-%b-%Y}" for p in _asked(r) if p["open"]]
            open_ = [f"{d.kind.replace('_', ' ').lower()}: {money(d.amount)}" for d in r.defaults.filter(settled="")]
            if open_:
                left.append("Defaults to settle, " + ", ".join(open_))
            if left:
                last = returns.due_date(r)
                t.add(called(law.form_of_year(purpose, ret.fy)), f"Q{q}", day(last), r.get_status_display(), ". ".join(left), tone="err" if last and last < today and not r.locked else "")
    if not t.rows:
        t.add("Nothing is pending in this file.")
    return Window("Pending Items Report", [t], width=860)


def _asked(r: TdsReturn) -> list[dict]:
    from ..filing import asked
    return asked.of_return(r)


def previous(ret: TdsReturn, **given) -> Window:
    """The data of the quarter before this one, or of the same quarter a year ago, only to look at."""
    year = given.get("of") == "year"
    fy, q = (_before(ret.fy), ret.quarter) if year or ret.quarter == 1 else (ret.fy, ret.quarter - 1)
    if not year and ret.quarter == 1:
        q = 4
    old = returns.latest(ret.tan, ret.purpose, fy, q)
    form = law.form_of_year(ret.purpose, fy)
    a = Tab("Deductions", [("ID No.", N), ("Name", ""), ("PAN", ""), ("Amount Paid / Credited", N), ("Paid / Credited Date", W), ("Deduction Date", W), ("Tax", N), ("Section", ""), ("Challan", W)])
    b = Tab("Challans", [("ID No.", N), ("Date of Challan", W), ("Section", ""), ("Tax", N), ("Interest", N), ("Total Amount Deposited", N), ("Serial No.", ""), ("Bank Branch Code", "")])
    held = table.the_challans(old) if old else []
    for n, r in enumerate(deductions.of_return(old) if old else [], 1):
        a.add(n, r.deductee.name, _full_pan(r.deductee), money(r.amount), day(r.paid_on), day(r.deducted_on), money(r.total), law.label_of(ret.firm_id, r.code, r.paid_on, ret.purpose), day(r.challan.date) if r.challan_id else "")
    for n, c in enumerate(held, 1):
        b.add(n, day(c.date), ", ".join(law.label_of(ret.firm_id, x, law.challan_day(c), c.purpose) for x in table.codes_of(c)), money(c.tax_paid), some(c.interest), money(c.total), c.serial_no, c.bsr)
    for t in (a, b):
        if not t.rows:
            t.add("Nothing is entered there.")
    return Window(f"Form {called(form)}, Q{q} {fy}", [a, b], width=1080)


def _before(fy: str) -> str:
    y = int(fy[:4]) - 1
    return f"{y}-{str(y + 1)[2:]}"


def kept_files(ret: TdsReturn, **given) -> Window:
    """Files that were made or brought in for this TAN and year; a click saves one."""
    kinds = {"returns": ("INPUT", "FVU", "CONTROL", "STATS", "RECEIPT", "CONSO"), "reports": ("REPORT", "DRAFT", "STATUS", "PAN", "CSI", "JUSTIFICATION")}[given.get("of") if given.get("of") in ("returns", "reports") else "returns"]
    t = Tab("", [("File", ""), ("What it is", ""), ("Form", W), ("Quarter", ""), ("Made on", W), ("By", "")])
    for f in TdsFile.objects.filter(tan=ret.tan, kind__in=kinds).select_related("ret", "created_by").defer("content").order_by("-created_at", "-id")[:200]:
        if f.ret_id and f.ret.fy != ret.fy:
            continue
        t.add(f.name, f.get_kind_display(), called(law.form_of_year(f.ret.purpose, f.ret.fy)) if f.ret_id else "", f"Q{f.ret.quarter}" if f.ret_id else "", day(f.created_at), str(f.created_by or ""), file=f.pk)
    if not t.rows:
        t.add("No file is kept here yet.")
    return Window("Saved e-Returns" if given.get("of") != "reports" else "Saved reports", [t], ["Click a line to save the file on your computer."], width=900, excel=False)


def history(ret: TdsReturn, **_) -> Window:
    """Who changed what in this form and quarter, newest first. PANs are masked in the log."""
    names = {str(r.pk): r.deductee.name for r in ret.deductions.select_related("deductee")}
    numbers = {str(c.pk): n for n, c in enumerate(table.the_challans(ret), 1)}
    ours = Q(model=TdsDeduction._meta.label, record_id__in=list(names)) | Q(model=TdsChallan._meta.label, record_id__in=list(numbers)) | Q(model=TdsReturn._meta.label, record_id=str(ret.pk))
    t = Tab("", [("When", W), ("Who", W), ("What", ""), ("Field", ""), ("Before", ""), ("After", "")])
    for x in AuditLog.objects.filter(ours).exclude(field__in=("firm_id", "ret_id", "tan_id", "position", "extra", "created_by_id", "updated_by_id", "origin_id", "why", "taxed_on", "law", "purpose", "fy", "quarter", "tan_id")).select_related("user").order_by("-id")[:300]:
        what = f"Deduction, {names[x.record_id]}" if x.model == TdsDeduction._meta.label else f"Challan {numbers[x.record_id]}" if x.model == TdsChallan._meta.label else "Return"
        t.add(f"{timezone.localtime(x.timestamp):%d-%b-%Y %H:%M}", str(x.user or "CA Mitra"), what, x.field.removesuffix("_id").replace("_", " ").capitalize(), (x.old_value or "")[:80], (x.new_value or "")[:80])
    if not t.rows:
        t.add("Nothing was changed yet.")
    return Window("Change history", [t], ["The last 300 changes of this form and quarter."], width=1080)


WINDOWS = {"interest": interest_report, "short": short_report, "cd3": for_audit, "util": utilisation, "validation": validation, "bank": bank_codes, "echallan": to_pay, "f27a": control_totals, "due": due_dates, "hint": hints, "rates": rate_list,
           "paperchallan": paper_challan, "login": login, "status": processing, "pending": pending, "previous": previous, "saved": kept_files, "history": history}


def of(ret: TdsReturn, kind: str, **given) -> dict:
    if kind not in WINDOWS:
        raise BusinessRuleError("There is no such window.", status_code=404)
    w = WINDOWS[kind](ret, **given)
    urls, form = law.links(ret.law), law.form_of_year(ret.purpose, ret.fy)
    meta = [("Deductor", ret.tan.client.name if not ret.tan.client.unsaved else ""), ("TAN", ret.tan.tan), (words(ret)["year"], ret.fy), ("Form", called(form)), ("Quarter", f"Q{ret.quarter}")] if w.of_return else []
    say = (lambda t: law.told(TCS, t)) if ret.purpose == TCS else (lambda t: t)
    tabs = [t.as_json() for t in w.tabs]
    for t in tabs:
        for c in t["columns"]:
            c["label"], c["group"] = say(c["label"]), say(c["group"])
    return {"title": w.title, "meta": [[say(a), b] for a, b in meta], "tabs": tabs, "notes": [say(n) for n in w.notes], "excel": w.excel, "links": [urls[k] for k in w.links if k in urls], "width": w.width, "demo": ret.tan.demo}


def as_excel(window: dict) -> bytes:
    """The same sheets and columns as on the screen. Figures are figures there, so that they can be added up."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    book = Workbook()
    book.remove(book.active)
    grey, bold = PatternFill("solid", fgColor="E3E7F2"), Font(bold=True)
    for t in window["tabs"]:
        sheet = book.create_sheet((t["name"] or window["title"]).replace("/", "-")[:31])
        sheet.append([window["title"]])
        sheet["A1"].font = Font(bold=True, size=13)
        if window["meta"]:
            sheet.append(["   ".join(f"{a}: {b}" for a, b in window["meta"])])
        if window["demo"]:
            sheet.append(["Demo: made-up data"])
        sheet.append([])
        if any(c["group"] for c in t["columns"]):
            sheet.append([c["group"] if i == 0 or t["columns"][i - 1]["group"] != c["group"] else None for i, c in enumerate(t["columns"])])
            at, start = sheet.max_row, 0
            for i, c in enumerate([*t["columns"], {"group": None}]):
                if i and c["group"] != t["columns"][start]["group"]:
                    if t["columns"][start]["group"] and i - start > 1:
                        sheet.merge_cells(start_row=at, end_row=at, start_column=start + 1, end_column=i)
                    start = i
            for c in sheet[at]:
                c.font, c.fill, c.alignment = bold, grey, Alignment(horizontal="center", wrap_text=True)
        sheet.append([c["label"] for c in t["columns"]])
        for c in sheet[sheet.max_row]:
            c.font, c.fill, c.alignment = bold, grey, Alignment(wrap_text=True, vertical="center")
        for r in t["rows"]:
            sheet.append([_figure(v) if i < len(t["columns"]) and t["columns"][i]["kind"] == N else _safe(v) for i, v in enumerate(r["cells"])])
            for c in sheet[sheet.max_row]:
                if isinstance(c.value, int | float | Decimal):
                    c.number_format = "#,##0.####" if c.value != int(c.value) else "#,##0"
                if r["tone"] == "tot":
                    c.font = bold
        for i, c in enumerate(t["columns"], 1):
            longest = max([len(c["label"]) // 2, *(len(r["cells"][i - 1]) for r in t["rows"] if len(r["cells"]) >= i and len(r["cells"]) > 1)], default=10)
            sheet.column_dimensions[get_column_letter(i)].width = min(max(longest + 2, 10), 46)
        for n in (t["note"], *window["notes"]):
            if n:
                sheet.append([n])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _figure(text: str):
    t = text.replace(",", "").rstrip("%")
    try:
        return Decimal(t) if t else None
    except ArithmeticError:
        return _safe(text)


def _safe(text: str) -> str:
    """A text that begins like a formula stays a text in Excel."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text
