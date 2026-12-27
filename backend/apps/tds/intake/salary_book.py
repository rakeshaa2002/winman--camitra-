"""
The salary of the employees in the workbook of Quarter 4, and in an old return file.

One row for each employee on the sheet Salary, and the parts of a figure on sheets of their own, one row for each part. All of it goes
through the same functions as the screens (salary.change, the windows of the income tax module), so nothing is worked out here.

A figure that has details behind it goes out as "from the details" and means the same on the way back: leave it as it is. What the workbook
has no column for (a second house, a car worked out by its calculator) stays in CA Mitra in every mode.

An employee is one piece: if one row about them is wrong, on whichever sheet, nothing of them is saved.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.computation import deductions as via
from apps.computation import schedule_registry
from apps.computation import services as comp_services
from apps.computation.models import Computation, ComputationRow, ScheduleData
from apps.core.ay import ay_of
from apps.core.exceptions import BusinessRuleError
from apps.gst.intake.sheets import plain
from apps.gst.rules import rupees
from apps.salary.schedules import EXEMPT_PERQ_SECTION, F16_EXEMPTION_WORDS, F16_SPLIT, F16_SPLIT_OF
from apps.taxrules.models import REGIMES

from .. import fields, people, salary
from ..models import EMPLOYEE_TYPES, PAN_IN_FILE, Deductee, TdsReturn, TdsSalary, TdsSalaryParty
from ..rights import masked
from .columns import KEEP, NO, YES_NO, Col, plain_rate
from .run import REPLACE, SALARY_ROW, Line, Run, same

ZERO = Decimal(0)
SHEET = "Salary"
ABOUT = ("employee_id", "name", "pan", "designation", "employed_from", "employed_to", "employee_type")
FORM16 = {"basic_da": "basic_da", "nps": "nps_employer"}  # our column -> the field of the Form 16 window
MONEY = (*salary.PARTS, *FORM16, "other_salary", "other_tds", "ptax", "entertainment", "other_income", "c80", "e80", "source_tds")
FLAGS = ("senior", "severe")
FUND = ("fund_name", "fund_from", "fund_to", "fund_amount", "fund_rate", "fund_tds")
STATE_OF = {v: k for k, v in PAN_IN_FILE.items()}
LUMPS = {"c80": "v_c80o", "e80": "v_e"}
HOUSE = {"house.interest": ("sop", "sop_interest"), "let.gav": ("letout", "lo_gav"), "let.municipal": ("letout", "lo_municipal"), "let.interest": ("letout", "lo_interest")}
BANK = {"bank.savings": "savings", "bank.fd": "fd", "bank.rd": "rd", "bank.other": "other"}
INCOME = [("bank.savings", "Interest on savings accounts"), ("bank.fd", "Interest on fixed deposits"), ("bank.rd", "Interest on recurring deposits"), ("bank.other", "Other interest of a bank"),
          ("dividends", "Dividends"), ("pension", "Family pension"), ("other", "Other income"), ("house.interest", "House, self-occupied: interest on the loan"), ("let.gav", "House, let out: rent"),
          ("let.municipal", "House, let out: municipal tax"), ("let.interest", "House, let out: interest on the loan")]
OF_OTHERS = ("bank.", "dividends", "pension", "other")


def _items_of_via() -> list[tuple[str, str]]:
    return [(d.node, d.label.replace("{p:ded_80ccd1b_cap}", "over the common limit").replace("Client", "Employee")) for d in via.LIST if "ind" in d.who and d.k != via.NPS and (not d.auto or d.box)]


SPLITS = [(f"{name}.{k}", f"{salary.LABELS[F16_SPLIT_OF[name]].rsplit(' ', 1)[1]}: {label}") for name, kinds in F16_SPLIT.items() for k, label in kinds]
EXEMPT = [*F16_EXEMPTION_WORDS.items(), *((f"p.{k}", f"Perquisite: {words}") for k, words in (("abroad", "Government posting abroad, 10(7)"), ("ltc", "leave travel concession, 10(5)"),
                                                                                         ("tax_paid", "tax paid by the employer, 10(10CC)"), ("other", "any other exemption")))]


@dataclass(frozen=True)
class Part:
    key: str
    title: str
    note: str
    columns: tuple
    needed: tuple = ()


def _item(options, label="Item") -> Col:
    return Col("item", label, "choice", 48, options=tuple(options), needed=True)


AMOUNT = Col("amount", "Amount", "amount", needed=True)
PARTS = [
    Part("parts", "Salary parts", "The parts of 17(1), 17(2) and 17(3). Where parts are given, their total is the figure of the sheet Salary.", (_item(SPLITS), AMOUNT)),
    Part("exempt", "Exemptions", "Exempt allowances u/s 10. HRA: leave the amount blank and fill the sheet Rent paid; it is then worked out.",
         (_item(EXEMPT), Col("description", "Description", "text", 28, 200), Col("amount", "Amount", "amount"))),
    Part("rent", "Rent paid", "For the HRA exemption: one row for each rent. HRA received is needed once for each employee.",
         (Col("hra_received", "HRA received in the year", "amount", 16), Col("months", "Months", "digits", 9, 2), Col("rent_pm", "Rent per month", "amount"),
          Col("city", "City", "choice", 30, options=(("other", "Other city"), ("metro", "Delhi, Mumbai, Kolkata, Chennai"))), Col("landlord", "Landlord", "text", 28, 75), Col("landlord_pan", "PAN of the landlord", "pan", 16))),
    Part("income", "Other income", "What the employee told of other income and of a house.", (_item(INCOME), AMOUNT)),
    Part("via", "Deductions from income", "Chapter VI-A, one row for each payment. The limits are applied by CA Mitra: enter what was paid.",
         (_item(_items_of_via()), AMOUNT, Col("flag", "Senior citizen, or severe disability", "yes", 18, hint="For 80D and 80DDB: a senior citizen. For 80DD and 80U: a severe disability"))),
    Part("parties", "Landlords and lenders", "The return names up to four landlords and four lenders of an employee.",
         (Col("kind", "Landlord or lender", "choice", 18, options=tuple(TdsSalaryParty.KINDS), needed=True), Col("party", "Name of landlord or lender", "text", 32, 75, needed=True), Col("party_pan", "PAN of landlord or lender", "pan", 16))),
    Part("fund", "Superannuation fund", "Only for an employee whom an approved fund paid back contributions.",
         (Col("fund_name", "Name of the fund", "text", 32, 75), Col("fund_from", "Contributed from", "date", 13), Col("fund_to", "Contributed to", "date", 13), Col("fund_amount", "Amount paid back", "amount"),
          Col("fund_rate", "Average rate of tax", "rate", 12), Col("fund_tds", "TDS of the fund", "amount"))),
]
PART = {p.key: p for p in PARTS}
PANS = ("landlord_pan", "party_pan")
LABEL = {**dict(SPLITS), **dict(EXEMPT), **dict(INCOME), **dict(_items_of_via())}


def columns_of(reading: bool = False) -> list[Col]:
    money = lambda key, label, hint="", **more: Col(key, label, "amount" if reading else "money", 15, hint=hint, **more)
    out = [Col("employee_id", "Employee ID", "text", 12, 30), Col("name", "Name", "text", 30, 75, needed=True, also=("Employee name", "Name of employee")), Col("pan", "PAN", "pan", 14, hint="Or PANNOTAVBL, PANAPPLIED, PANINVALID"),
           Col("designation", "Designation", "text", 18, 40), Col("employed_from", "Employed from", "date", 13), Col("employed_to", "Employed to", "date", 13),
           Col("employee_type", "Type", "choice", 18, options=tuple(EMPLOYEE_TYPES)), Col("regime", "Regime", "choice", 20, options=tuple(r for r in REGIMES if r[0] in ("new", "old")), hint="What the employee chose. Blank for a new employee: the regime of the law"),
           money("s17_1", salary.LABELS["s17_1"], "The total, or its parts on the sheet Salary parts"), money("s17_2", salary.LABELS["s17_2"]), money("s17_3", salary.LABELS["s17_3"]),
           money("basic_da", "Basic and DA", "Of 17(1). For HRA and for the limit of the employer's NPS"), money("nps", "Employer's NPS", "It is inside 17(1), and allowed u/s 80CCD(2)"), money("other_salary", salary.LABELS["other_salary"], "After exemptions"),
           money("other_tds", salary.LABELS["other_tds"]), money("ptax", salary.LABELS["ptax"]), money("entertainment", salary.LABELS["entertainment"], "Only for government employees"),
           money("other_income", salary.LABELS["other_income"], "The total, or its parts on the sheet Other income"), money("c80", salary.LABELS["c80"], "The total, or its parts on the sheet Deductions from income"), money("e80", salary.LABELS["e80"]),
           money("source_tds", salary.LABELS["source_tds"])]
    if reading:
        out += [Col(k, label, "amount", 15) for k, label in RESULTS]
    return [*out, Col(NO, "CA Mitra no.", "id", 13, 20, hint="Leave it as it is. Blank for a new employee.")]


RESULTS = (("exempt", "Exempt allowances"), ("std", "Standard deduction"), ("house_property", "House property"), ("via_total", "Deductions, Chapter VI-A"), ("total_income", "Total income"), ("tax", "Income tax"),
           ("rebate", "Rebate 87A"), ("surcharge", "Surcharge"), ("cess", "Cess"), ("relief", "Relief 89"), ("net_tax", "Net tax"), ("here", "TDS here"), ("left", "Still to deduct"))


def part_columns(p: Part) -> list[Col]:
    return [Col("employee_id", "Employee ID", "text", 12, 30), Col("name", "Name", "text", 28, 75), Col("pan", "PAN", "pan", 14), *p.columns, Col(NO, "CA Mitra no.", "id", 13, 20, hint="Leave it as it is. The employee is found by it, by the PAN, the ID or the name.")]


# ---------------------------------------------------------------- what is there, in the plain form of a cell

@dataclass
class Now:
    cells: dict = field(default_factory=dict)
    details: dict = field(default_factory=lambda: {p.key: [] for p in PARTS})
    by_parts: bool = False                       # the salary was entered part by part in its own window: the workbook cannot say it
    figures: dict = field(default_factory=dict)  # the figures of the regime in force


def _money(v) -> str:
    v = Decimal(str(v or 0))
    return f"{v:.2f}" if v else ""


def load(salaries: list[TdsSalary]) -> dict[int, Now]:
    """{salary: what the workbook would say of it}."""
    comps = [s.computation_id for s in salaries]
    rows, saved, parties = defaultdict(list), {}, defaultdict(list)
    for r in ComputationRow.objects.filter(computation__in=comps).select_related("sheet_node").order_by("position", "instance_no", "id"):
        rows[r.computation_id].append(r)
    for sd in ScheduleData.objects.filter(computation__in=comps):
        saved[sd.row_id] = sd
    for p in TdsSalaryParty.objects.filter(salary__in=salaries).order_by("id"):
        parties[p.salary_id].append(p)
    return {s.id: _now(s, rows[s.computation_id], saved, parties[s.id]) for s in salaries}


def _clean_data(sd: ScheduleData) -> dict:
    sched = schedule_registry.get(sd.schedule_code)
    return sched.to_json(sched.clean(sd.data))


def _now(s: TdsSalary, rows: list[ComputationRow], saved: dict, parties: list[TdsSalaryParty]) -> Now:
    by, out = defaultdict(list), Now()
    for r in rows:
        by[r.sheet_node.key].append(r)
    figures = s.figures or {}
    typed = figures.get("typed", {}) | {k: getattr(s, k) for k in salary.OWN}
    out.figures = figures.get("by", {}).get(figures.get("regime"), {})
    c = out.cells
    c["regime"] = s.computation.filing_regime
    c |= {k: _money(typed[k]) if k in typed else KEEP for k in MONEY if k not in FORM16}
    blocks = salary._blocks(s.computation, s, by["employer"])
    mine = lambda key: [r for r in by[key] if blocks and r.parent_row_id == blocks[0].id]
    form = next((_clean_data(saved[r.id]) for r in mine("sal_form16") if r.id in saved), {})
    out.by_parts = any(k not in typed and not form.get(name) for name, k in F16_SPLIT_OF.items())
    d = out.details
    d["parts"] = [{"item": f"{name}.{r['kind']}", "amount": _money(r["amount"])} for name in F16_SPLIT for r in form.get(name) or []]
    split = {r["kind"] for r in form.get("split_a") or [] if Decimal(str(r["amount"] or 0))}
    c["basic_da"] = KEEP if out.by_parts or split & {"basic", "da"} else _money(form.get("basic_da"))
    c["nps"] = KEEP if out.by_parts or "nps" in split else _money(form.get("nps_employer"))
    d["exempt"] = [{"item": pre + r["kind"], "description": r.get("description") or "", "amount": _money(r["amount"])} for pre, name in (("", "exemptions"), ("p.", "exempt_perqs")) for r in form.get(name) or []]
    hra = "" if "hra" in split else _money(form.get("hra_received"))
    d["rent"] = [{"hra_received": "", "months": f"{Decimal(str(r['months'] or 0)).normalize():f}", "rent_pm": _money(r["rent_pm"]), "city": r["city"], "landlord": r["landlord"], "landlord_pan": r["pan"]} for r in form.get("rents") or []]
    if hra:
        d["rent"] = d["rent"] or [dict.fromkeys(("months", "rent_pm", "city", "landlord", "landlord_pan"), "")]
        d["rent"][0]["hra_received"] = hra
    d["income"] = _income_now(by, saved, "other_income" in typed)
    for r in rows:
        key = r.sheet_node.key
        item = via.NODES.get(key)
        if item is None or key not in LABEL or any(key == node and cell in typed for cell, node in LUMPS.items()):
            continue
        boxes = saved[r.id].data if r.id in saved else {}
        if r.value or item.auto:
            d["via"].append({"item": key, "amount": "" if item.auto else _money(r.value), "flag": "Yes" if any(boxes.get(k) for k in FLAGS) else ""})
    d["parties"] = [{"kind": p.kind, "party": p.name, "party_pan": p.pan} for p in parties]
    if s.fund_name or s.fund_amount or s.fund_tds:
        d["fund"] = [{"fund_name": s.fund_name, "fund_from": s.fund_from.isoformat() if s.fund_from else "", "fund_to": s.fund_to.isoformat() if s.fund_to else "", "fund_amount": _money(s.fund_amount),
                      "fund_rate": plain_rate(s.fund_rate) if s.fund_rate else "", "fund_tds": _money(s.fund_tds)}]
    return out


def _income_now(by: dict, saved: dict, lump: bool) -> list[dict]:
    out = []
    bank = [i for r in by["os_bank_interest"] if r.id in saved for i in _clean_data(saved[r.id]).get("items") or []]
    out += [{"item": f"bank.{i['kind']}", "amount": _money(i["amount"])} for i in bank]
    for item, node in (("dividends", "os_dividends"), ("other", "os_other")):
        if len(by[node]) == 1 and by[node][0].value and not (item == "other" and lump):
            out.append({"item": item, "amount": _money(by[node][0].value)})
    pension = next((_clean_data(saved[r.id]) for r in by["os_family_pension"] if r.id in saved), {})
    if Decimal(str(pension.get("gross") or 0)):
        out.append({"item": "pension", "amount": _money(pension["gross"])})
    for item, (top, node) in HOUSE.items():
        house = _one_house(by[top], saved)
        value = next((r.value for r in by[node] if house and r.parent_row_id == house.id), None)
        if value:
            out.append({"item": item, "amount": _money(value)})
    return out


def _one_house(blocks: list[ComputationRow], saved: dict) -> ComputationRow | None:
    """The house the workbook can speak of: the only one of its kind, and with no form of its own behind it."""
    return blocks[0] if len(blocks) == 1 and not (blocks[0].id in saved and (saved[blocks[0].id].data or {}).get("house")) else None


def _about(p: Deductee) -> dict:
    return {"employee_id": p.employee_id, "name": p.name, "pan": p.pan or PAN_IN_FILE.get(p.pan_state, ""), "designation": p.designation, "employed_from": p.employed_from.isoformat() if p.employed_from else "",
            "employed_to": p.employed_to.isoformat() if p.employed_to else "", "employee_type": p.employee_type, NO: str(p.pk)}


# ---------------------------------------------------------------- out

def sheets_of(ret: TdsReturn, filled: bool, full: bool, reading: bool = False) -> list:
    from .book import Sheet, hide
    top = Sheet(SALARY_ROW, SHEET, columns_of(reading), note="One row for each employee, with the figures of the whole year. The standard deduction, the tax and the TDS here are worked out by CA Mitra.")
    out = {p.key: Sheet(SALARY_ROW, p.title, part_columns(p), note=p.note) for p in PARTS}
    if filled:
        there = salary.records(ret)
        known, paid = load(list(there.values())), salary.deducted(ret.tan, ret.fy) if reading else {}
        for p in salary.of_return(ret):
            who, s = _about(p), there.get(p.pk)
            if not full:
                who["pan"] = hide(who["pan"])
            now = known[s.id] if s else Now()
            cells = dict(now.cells)
            if reading and s:
                here = sum(paid.get(p.pk, {}).values(), ZERO)
                cells |= {k: _money(_figure(now, k)) for k, v in cells.items() if v == KEEP}
                cells |= {k: _money(now.figures.get(k)) for k, _ in RESULTS} | {"here": _money(here), "left": _money(salary.shortfall(s, here))}
            top.rows.append({**who, **cells})
            for key, rows in now.details.items():
                for r in rows:
                    r = {k: hide(v) if k in PANS and not full else v for k, v in r.items()}
                    out[key].rows.append({**{k: who[k] for k in ("employee_id", "name", "pan", NO)}, **r})
    return [top, *(s for s in out.values() if s.rows or not reading)]


def _figure(now: Now, key: str) -> Decimal:
    """What a figure with details behind it comes to."""
    if key == "basic_da" or key == "nps":
        kinds = ("split_a.basic", "split_a.da") if key == "basic_da" else ("split_a.nps",)
        return sum((Decimal(r["amount"] or 0) for r in now.details["parts"] if r["item"] in kinds), ZERO)
    return Decimal(now.figures.get({"other_income": "other_sources"}.get(key, key)) or 0)


# ---------------------------------------------------------------- in: a workbook

def read(ret: TdsReturn, found: dict, where: dict, unknown: list) -> list[Line] | None:
    from .book import table
    titles = {plain(t): t for t in found}
    if plain(SHEET) not in titles and not any(plain(p.title) in titles for p in PARTS):
        return None
    title = titles.get(plain(SHEET))
    lines = table(title, found[title], columns_of(), SALARY_ROW, where, unknown) if title else []
    by_no, by_pan, by_id, by_name = {}, {}, {}, defaultdict(list)
    for x in lines:
        c = x.cells
        for held, value in ((by_no, c.get(NO)), (by_pan, (c.get("pan") or "").upper() if people.HIDDEN not in (c.get("pan") or "") else ""), (by_id, c.get("employee_id"))):
            if value:
                held.setdefault(value, x)
        by_name[plain(c.get("name") or "")].append(x)
    strangers: dict[tuple, Line] = {}
    for p in PARTS:
        title = titles.get(plain(p.title))
        if not title:
            continue
        for d in table(title, found[title], part_columns(p), SALARY_ROW, where, unknown):
            c = d.cells
            who = {k: c.pop(k, "") for k in ("employee_id", "name", "pan", NO)}
            if not any(c.values()):
                continue
            same_name = by_name.get(plain(who["name"]), []) if who["name"] else []
            x = by_no.get(who[NO]) or by_pan.get(who["pan"].upper()) or by_id.get(who["employee_id"]) or (same_name[0] if len(same_name) == 1 else None)
            if x is None:
                key = tuple(who.values())
                x = strangers.get(key)
                if x is None:
                    x = strangers[key] = Line(f"{SALARY_ROW}{len(lines) + 1}", {k: v for k, v in who.items() if v}, d.at)
                    x.more["stranger"] = "This row names no employee." if not any(who.values()) else f"{who['name'] or who['pan'] or who['employee_id'] or 'This employee'} is not on the sheet {SHEET}, or is there more than once. Give the PAN or the employee ID."
                    lines.append(x)
            x.more.setdefault("details", {}).setdefault(p.key, []).append({"at": d.at, "cells": c})
    return lines


# ---------------------------------------------------------------- in: a return file

CATEGORY = {"W": "W", "S": "S", "O": "V", "G": "O"}  # the letters of the file -> ours
EXEMPT_IN_FILE = {"ex_10_5": "lta", "ex_10_10": "gratuity", "ex_10_10a": "commuted_pension", "ex_10_10aa": "leave", "ex_10_13a": "hra", "ex_10_14": "duty", "ex_other": "other"}
SECTION16 = {"16(ii)": "entertainment", "16(iii)": "ptax"}
FIRST_OF = {"80C": "v_c80o"}  # the row for a section the file gives in one figure, where it is not simply the first one
PARTIES = [(TdsSalaryParty.LANDLORD, "l"), (TdsSalaryParty.LENDER, "b")]


def of_file(found, i: int, n: int, r: dict, s16: list[dict], c6a: list[dict]) -> Line:
    """An SD record with its S16 and C6A records."""
    from .textfile import _amount, money
    at = ["Line", n]
    val = lambda k: _amount(money(r.get(k) or ""))
    pan = r.get("pan", "").upper()
    cells = {"employee_id": "", "name": r.get("name", ""), "pan": pan, "employed_from": r.get("from", ""), "employed_to": r.get("to", ""), "employee_type": CATEGORY.get(r.get("category", ""), "")}
    cells |= {k: val(k) for k in (*salary.PARTS, "other_salary", "other_tds", "other_income", "source_tds")}
    line = Line(f"{SALARY_ROW}{i}", cells, at)
    if r.get("regime") in ("Y", "N"):
        cells["regime"] = _regime(ay_of(found.fy), r["regime"] == "Y")
    if not any(money(cells[k]) for k in salary.PARTS) and money(r.get("here_salary") or ""):
        cells["s17_1"] = val("here_salary")
        line.note("The file has only the taxable salary, not what it is made of. It is entered as Salary 17(1).", "warning", "s17_1")
    details: dict[str, list] = defaultdict(list)
    add = lambda key, **c: details[key].append({"at": at, "cells": c})
    for k, kind in EXEMPT_IN_FILE.items():
        if money(r.get(k) or ""):
            add("exempt", item=kind, description="Other exemption of the return file" if kind == "other" else "", amount=val(k))
    for x in s16:
        if x["section"].replace(" ", "") in SECTION16:
            cells[SECTION16[x["section"].replace(" ", "")]] = _amount(money(x["amount"]))
    house = money(r.get("house") or "")
    if house < 0:
        add("income", item="house.interest", amount=_amount(-house))
        line.note(f"House property: a loss of {rupees(-house)}. It is entered as the interest of a self-occupied house.", "note", "other_income")
    elif house:
        line.note(f"House property: an income of {rupees(house)} is in the file, but not the rent, the tax and the interest it comes from. Enter the house in the window House property.", "warning", "other_income")
    _deductions_of(line, c6a, add)
    for kind, letter in PARTIES:
        for k in range(1, salary.MOST_PARTIES + 1):
            if r.get(f"{letter}{k}_name"):
                given = r.get(f"{letter}{k}_pan", "").upper()
                add("parties", kind=kind, party=r[f"{letter}{k}_name"], party_pan=given if fields.is_pan(given) else "")
    if r.get("fund_name") or money(r.get("fund_amount") or ""):
        add("fund", fund_name=r.get("fund_name", ""), fund_from=r.get("fund_from", ""), fund_to=r.get("fund_to", ""), fund_amount=val("fund_amount"), fund_rate=plain_rate(money(r.get("fund_rate") or "")), fund_tds=val("fund_tds"))
    line.more |= {"details": dict(details), "file": {"income": val("taxable"), "tax": val("net")}}
    line.cells = {k: v for k, v in cells.items() if v}
    return line


def _regime(ay: str, yes: bool) -> str:
    """The file answers another question from year to year: whether the new regime was chosen, or since it is the ordinary one, whether it was left."""
    ordinary = comp_services.check_regime(ay, "INDIVIDUAL", None)
    other = "old" if ordinary == "new" else "new"
    return other if yes else ordinary


def _deductions_of(line: Line, records: list[dict], add):
    from .textfile import _amount, money
    for x in records:
        section, allowed, gross = x["section"].replace(" ", "").upper(), money(x["deductible"]), money(x.get("gross") or "")
        value = gross or allowed
        if not value:
            continue
        items = [d for d in via.LIST if d.section == section and "ind" in d.who]
        if section == "80CCD(2)":
            line.cells["nps"] = _amount(value)
            line.note("80CCD(2): its limit goes by basic pay and DA, which the file does not have. Enter Basic and DA, or nothing is allowed.", "warning", "nps")
        elif section == "80G":
            whole = allowed == value
            half = not whole and allowed * 2 == value
            add("via", item="v_g1" if whole else "v_g2" if half else "v_g1", amount=_amount(value if whole or half else allowed), flag="")
            line.note(f"80G: the file has {rupees(value)} given and {rupees(allowed)} allowed, not the kind of donation. It is entered so that the same is allowed.", "warning")
        elif not items or items[0].auto:
            line.note(f"{section}: {rupees(allowed)} is in the file. {'It is worked out from the interest: enter that under Other income.' if items else 'The file does not say which deduction it is. Enter it under Deductions.'}", "warning")
        else:
            node = FIRST_OF.get(section, items[0].node)
            add("via", item=node, amount=_amount(value), flag="")


# ---------------------------------------------------------------- what an import does to the salaries

class _Wrong(Exception):
    def __init__(self, key: str, message: str):
        super().__init__(message)
        self.key, self.message = key, message


def apply(run: Run):
    ret, lines = run.ret, run.of(SALARY_ROW)
    why = salary.refusal(ret.fy)
    if why:
        for line in lines:
            line.fail("", why)
        return
    run.load_people()
    layout = run.imp.layout or {}
    sheets = {plain(t) for t in layout.get("columns") or {}}
    has = {p.key for p in PARTS if plain(p.title) in sheets}
    by_number: dict[str, list[Deductee]] = defaultdict(list)
    for p in run.people.values():
        if p.employee_id:
            by_number[p.employee_id].append(p)
    cols, seen, waiting = columns_of(), {}, []
    for line in lines:
        if line.more.get("stranger"):
            line.fail("", line.more["stranger"])
            continue
        run._clean(line, cols, False)
        details = _clean_details(run, line)
        who = _who(run, line, by_number)
        if who is None and not run._number(line):
            run._clean(line, [c for c in cols if c.needed], True)
        if who is not None:
            if who.pk in seen:
                line.fail("name", f"{who.name} is in the file twice.")
            seen[who.pk] = line
        waiting.append((line, who, details))
    there = {s.deductee_id: s for s in TdsSalary.objects.filter(tan=run.tan, fy=ret.fy).select_related("computation__client", "tan__client", "deductee")}
    if run.mode == REPLACE:
        for pk, s in list(there.items()):
            if pk not in seen:
                salary.remove(there.pop(pk))
                run.removed["salaries"] += 1
    known, paid = load(list(there.values())), salary.deducted(run.tan, ret.fy)
    for n, (line, who, details) in enumerate(waiting, 1):
        run.tell("Salaries", n, len(waiting))
        if line.errors:
            continue
        s = there.get(who.pk) if who else None
        try:
            with transaction.atomic():
                made = _write(run, line, who, s, known[s.id] if s else Now(), details, has)
        except _Wrong as exc:
            line.fail(exc.key, exc.message)
            continue
        except BusinessRuleError as exc:
            line.fail(run._where(exc, cols), exc.message)
            continue
        if made is not None:
            _say(line, made, sum(paid.get(made.deductee_id, {}).values(), ZERO))


def _key(at: list, column: str) -> str:
    return f"{at[0]}|{at[1]}|{column}"


def _clean_details(run: Run, line: Line) -> dict[str, list[dict]]:
    """The rows of the other sheets about this employee, each cell in its plain form. The cells of the line itself are written too, so the screen shows them so."""
    out: dict[str, list[dict]] = {}
    for key, rows in (line.more.get("details") or {}).items():
        p = PART[key]
        for r in rows:
            c, at = r["cells"], r["at"]
            for col in p.columns:
                try:
                    c[col.key] = run.words.clean(col, c.get(col.key, ""))
                except BusinessRuleError as exc:
                    line.fail(_key(at, col.key), f"{p.title}, row {at[1]}: {exc.message}")
            missing = [col for col in p.columns if col.needed and not c.get(col.key)]
            if key == "rent" and (c.get("months") or c.get("rent_pm")):
                missing += [col for col in p.columns if col.key in ("months", "rent_pm") and not c.get(col.key)]
            for col in missing:
                if col.key == "amount" and (via.NODES.get(c.get("item")) is not None and via.NODES[c["item"]].auto):
                    continue
                if _key(at, col.key) not in line.errors:
                    line.fail(_key(at, col.key), f"{p.title}, row {at[1]}: {col.label} is missing.")
            out.setdefault(key, []).append({**{col.key: c.get(col.key, "") for col in p.columns}, "at": at})
        if key == "fund" and len(rows) > 1:
            line.fail(_key(rows[1]["at"], "fund_name"), f"{p.title}: only one row for each employee.")
    return out


def _who(run: Run, line: Line, by_number: dict) -> Deductee | None:
    c = line.cells
    pan, name, number = c.get("pan") or "", c.get("name") or "", c.get("employee_id") or ""
    given = pan if fields.is_pan(pan) else ""
    found = run.people.get(run._number(line)) or (run.by_pan.get(given) if given else None)
    same_id = by_number.get(number, []) if number else []
    if found is not None:
        if other := next((p for p in same_id if p.pk != found.pk), None):
            line.fail("employee_id", f"{other.name} has the employee ID {number}.")
        return found
    if len(same_id) == 1:
        p = same_id[0]
        if given and p.pan and p.pan != given:
            line.fail("employee_id", f"{p.name} has this employee ID with another PAN. Correct the ID or the PAN.")
        elif name and not people.same_name(name, p.name):
            line.fail("employee_id", f"{p.name} has this employee ID. Correct the ID or the name.")
        return p
    alike = run.of_name(name)
    if not given and len(alike) > 1:
        line.fail("pan", f"There are {len(alike)} people called {name}. Give the PAN or the employee ID, so that the right one is taken.")
        return None
    found = run._known(line)
    if found is None and people.HIDDEN in pan:
        line.fail("pan", "The PAN is masked in this file, and nobody has this name here. Type the PAN.")
    elif found is None and given and any(p.pan for p in alike):
        line.note(f"There is already somebody called {name}, with another PAN. A second record is made. If it is the same person, correct the PAN.", "warning", "pan")
    return found


# ---------------------------------------------------------------- one employee

def _write(run: Run, line: Line, who: Deductee | None, s: TdsSalary | None, now: Now, details: dict, has: set) -> TdsSalary | None:
    ret, c, replace = run.ret, line.cells, run.mode == REPLACE
    from_file = "file" in line.more
    if from_file and s is not None and now.figures:
        ours, theirs = _tens(now.figures.get("total_income")), _tens(line.more["file"]["income"])
        if ours == theirs or not replace:
            line.action = "same"
            if ours != theirs:
                line.note(f"The salary here comes to a total income of {rupees(ours)}, and the file says {rupees(theirs)}. It stays as it is here. \"Replace all\" takes the figures of the file.", "warning")
            return s
        salary.remove(s)
        s, now, line.action = None, Now(), "change"
        line.was["total_income"] = f"{ours}"
    about = _about_changes(run, line, who, replace)
    money = _money_changes(line, now, replace)
    wanted = {}
    for p in PARTS:
        given = _unmasked(line, p, details.get(p.key, []), now.details[p.key])
        if given or (replace and p.key in has):
            target = _merged(p, now.details[p.key], given, replace)
            if not _alike(p, now.details[p.key], target):
                wanted[p.key] = target
    if now.by_parts and wanted.keys() & {"parts", "exempt", "rent"}:
        if not replace or any(details.get(k) for k in ("parts", "exempt", "rent")):
            at = next(r["at"] for k in ("parts", "exempt", "rent") for r in details.get(k, []))
            raise _Wrong(_key(at, "amount"), "The salary of this employee was entered part by part in its own window. Change it there.")
        for k in ("parts", "exempt", "rent"):
            wanted.pop(k, None)
    _agree(line, now, money, details, wanted)
    regime = c.get("regime") if c.get("regime") and c["regime"] != now.cells.get("regime") else ""
    line.was |= {k: now.cells.get(k) or "" for k in money} | ({"regime": now.cells.get("regime") or ""} if regime else {})
    line.worked["changes"] = _told(wanted, now)
    if who is not None and not (about or money or regime or wanted):
        line.action = line.action or "same"
        return s
    line.action = line.action or ("change" if s is not None or (who is not None and not (money or regime or wanted)) else "add")
    simple = {k: v or "0" for k, v in money.items() if k not in (*salary.PARTS, *FORM16)}
    new_person = who is None
    if new_person:
        who = people.save(run.tan.client, about, None)
        about = {}
    made = salary.change(ret, {**about, **simple, **({"regime": regime} if regime else {})}, who)
    if new_person:
        run._remember(who)
        run.new_payees.append(who)
        line.worked["new_payee"] = True
    form16 = {k: v for k, v in money.items() if k in (*salary.PARTS, *FORM16)}
    if made is None and not (form16 or wanted):
        return None
    made = made or salary.open_(ret, who)
    if form16 or wanted.keys() & {"parts", "exempt", "rent"}:
        for at, text in _write_form16(made, form16, wanted):
            line.note(text, "warning", at)
    for key, write in (("income", _write_income), ("via", _write_via), ("parties", _write_parties), ("fund", _write_fund)):
        if key in wanted:
            try:
                write(made, wanted[key])
            except (BusinessRuleError, ValidationError) as exc:
                at = next((r["at"] for r in details.get(key, [])), line.at)
                raise _Wrong(_key(at, PART[key].columns[0].key), f"{PART[key].title}: {exc.message if isinstance(exc, BusinessRuleError) else ' '.join(exc.messages)}") from exc
    return salary.refresh(made)


def _tens(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("1E1")).quantize(Decimal(1))


def _about_changes(run: Run, line: Line, who: Deductee | None, replace: bool) -> dict:
    c, out = line.cells, {}
    now = _about(who) if who is not None else {}
    for col in columns_of():
        k = col.key
        if k not in ABOUT or k not in c:
            continue
        new, old = c[k], now.get(k) or ""
        if not new and (not replace or k in ("name", "pan", "employee_type")):
            continue
        if k == "pan":
            if people.HIDDEN in new or new == old or (who is not None and who.pan and not fields.is_pan(new)):
                continue
            out |= {"pan": new} if fields.is_pan(new) else {"pan": "", "pan_state": STATE_OF.get(new, "")}
            line.was["pan"] = masked(old) if fields.is_pan(old) else old
        elif k == "name" and who is not None and not run._number(line) and not people.same_name(new, old):
            line.note(f"Here this PAN belongs to {old}. The name stays as it is here.", "warning", "name")
        elif not same(col, old, new) and not (k == "name" and people.same_name(new, old) and not run._number(line)):
            out[k], line.was[k] = new, old
    return out


def _money_changes(line: Line, now: Now, replace: bool) -> dict[str, str]:
    """column -> new figure ("" for none). What has details behind it only stays the same or is refused."""
    out = {}
    for k in MONEY:
        if k not in line.cells:
            continue
        new, old = line.cells[k], now.cells.get(k) or ""
        if new == KEEP or (not new and (not replace or old == KEEP)):
            continue
        if old == KEEP:
            if Decimal(new or 0) != _figure(now, k):
                out[k] = new
        elif Decimal(new or 0) != Decimal(old or 0):
            out[k] = new
    return out


def _unmasked(line: Line, p: Part, given: list[dict], now: list[dict]) -> list[dict]:
    """A masked PAN stands for the one that is here."""
    out = []
    for r in given:
        r = dict(r)
        for k in PANS:
            if people.HIDDEN in (r.get(k) or ""):
                name = "landlord" if k == "landlord_pan" else "party"
                found = next((x[k] for x in now if x.get(k) and masked(x[k]) == r[k] and people.same_name(x[name], r[name])), None)
                if found is None:
                    raise _Wrong(_key(r["at"], k), f"{p.title}, row {r['at'][1]}: the PAN is masked in this file, and it is not here either. Type the PAN.")
                r[k] = found
        out.append(r)
    return out


def _bare(p: Part, r: dict) -> dict:
    return {col.key: r.get(col.key) or "" for col in p.columns}


def _merged(p: Part, now: list[dict], given: list[dict], replace: bool) -> list[dict]:
    """What there will be. Adding: a part that is named takes the new figure, and what is not named stays."""
    given = [_bare(p, r) for r in given]
    if replace or not now:
        return given
    if p.key == "fund":
        return [{**now[0], **{k: v for k, v in given[0].items() if v}}]
    if p.key == "rent":  # one table: the rents of the year. The HRA received may be there without it
        hra = next((r["hra_received"] for r in given if r["hra_received"]), "") or next((r["hra_received"] for r in now if r["hra_received"]), "")
        rents = [r for r in given if r["rent_pm"]] or [r for r in now if r["rent_pm"]] or [dict.fromkeys(_bare(p, {}), "")]
        return [{**r, "hra_received": hra if i == 0 else ""} for i, r in enumerate(rents)]
    name = (lambda r: (r["kind"], plain(r["party"]))) if p.key == "parties" else (lambda r: r["item"])
    out, waiting = [], defaultdict(list)
    for r in given:
        waiting[name(r)].append(r)
    for r in now:
        new = waiting[name(r)].pop(0) if waiting[name(r)] else None
        out.append({**r, **{k: v for k, v in new.items() if v or k not in ("party_pan", "description")}} if new else r)
    return out + [r for r in given if any(r is x for x in waiting[name(r)])]


def _alike(p: Part, a: list[dict], b: list[dict]) -> bool:
    if len(a) != len(b):
        return False
    order = (lambda rows: rows) if p.key in ("rent", "fund") else (lambda rows: sorted(rows, key=lambda r: (r.get("item") or r.get("kind"), r.get("party") or "", Decimal(r.get("amount") or 0))))
    return all(same(col, x.get(col.key) or "", y.get(col.key) or "") for x, y in zip(order(a), order(b)) for col in p.columns)


def _total(rows: list[dict], start) -> Decimal:
    return sum((Decimal(r["amount"] or 0) for r in rows if r["item"].startswith(start)), ZERO)


def _agree(line: Line, now: Now, money: dict, details: dict, wanted: dict):
    """A total and its parts: where both are given they must be the same, and a total that was typed before gives way to its parts."""
    of_80c = tuple(d.node for d in via.LIST if d.group_c)
    groups = [(k, "parts", f"{name}.") for name, k in F16_SPLIT_OF.items()] + [("other_income", "income", OF_OTHERS), ("c80", "via", of_80c), ("e80", "via", ("v_e",))]
    for cell, key, start in groups:
        hit = (lambda r: r["item"] in start) if key == "via" else (lambda r: r["item"].startswith(start))
        given = [r for r in details.get(key, []) if hit(r)]
        after = [r for r in wanted.get(key, now.details[key]) if hit(r)]
        new = line.cells.get(cell) or ""
        if given:
            total = sum((Decimal(r["amount"] or 0) for r in after), ZERO)
            if new not in ("", KEEP) and Decimal(new) != total:
                raise _Wrong(cell, f"{salary.LABELS[cell]}: the rows of the sheet {PART[key].title} come to {rupees(total)}, and here it says {rupees(Decimal(new))}.")
            money.pop(cell, None)
            old = now.cells.get(cell) or ""
            if cell not in salary.PARTS and old not in ("", KEEP):
                money[cell] = ""
                line.note(f"The total of {rupees(Decimal(old))} that was here gives way to the rows of the sheet {PART[key].title}.", name=cell)
        elif cell in money and after:
            raise _Wrong(cell, f"{salary.LABELS[cell]}: this is {rupees(_figure(now, cell))} from the details behind it. Change it on the sheet {PART[key].title}.")
        elif cell in money and now.cells.get(cell) == KEEP and key not in wanted:
            raise _Wrong(cell, f"{salary.LABELS[cell]}: this is {rupees(_figure(now, cell))} from the details behind it. Open them in CA Mitra to change it.")
    for cell in ("basic_da", "nps", "other_salary"):
        if cell in money and now.cells.get(cell) == KEEP and not ("parts" in wanted and cell != "other_salary"):
            raise _Wrong(cell, f"{dict((c.key, c.label) for c in columns_of())[cell]}: this comes from the details behind it. Change them.")


def _told(wanted: dict, now: Now) -> list[str]:
    """What changes on the other sheets, in words."""
    out = []
    for key, target in wanted.items():
        p, have = PART[key], now.details[key]
        if "item" not in {c.key for c in p.columns}:
            out.append(f"{p.title}: {len(target) or 'no'} {'row' if len(target) == 1 else 'rows'}" + (f" (was {len(have)})" if len(have) != len(target) else ", changed"))
            continue
        old, new = defaultdict(list), defaultdict(list)
        for held, rows in ((old, have), (new, target)):
            for r in rows:
                held[r["item"]].append(rupees(Decimal(r["amount"])) if r["amount"] else "worked out")
        for item in dict.fromkeys([*new, *old]):
            if sorted(old[item]) != sorted(new[item]):
                out.append(f"{p.title}: {LABEL.get(item, item)} {' + '.join(new[item]) or 'taken out'}" + (f" (was {' + '.join(old[item])})" if old[item] else ""))
        if not out or not any(x.startswith(p.title) for x in out):
            out.append(f"{p.title}: changed")
    return out


def _say(line: Line, s: TdsSalary, here: Decimal):
    """What the engine makes of it."""
    by = s.figures.get("by", {}).get(s.computation.filing_regime) or {}
    income, net = Decimal(by.get("total_income") or 0), Decimal(by.get("net_tax") or 0)
    line.worked |= {"total_income": f"{income:.2f}", "net_tax": f"{net:.2f}", "here": f"{here:.2f}", "left": f"{salary.shortfall(s, here):.2f}", "regime": s.computation.filing_regime}
    if line.action in ("same", ""):
        return
    for d in by.get("deductions", []):
        if Decimal(d["gross"] or 0) and not Decimal(d["allowed"] or 0) and s.computation.filing_regime == "old":
            line.note(f"{d['section']}: nothing is allowed of {rupees(Decimal(d['gross']))}. Open the deductions of this employee to see what is missing.", "warning")
    said = line.more.get("file")
    if said and said["income"] and _tens(said["income"]) != _tens(income):
        line.note(f"The file says a total income of {rupees(Decimal(said['income']))}, and CA Mitra makes it {rupees(income)}. Compare the parts of the salary.", "warning")


# ---------------------------------------------------------------- the windows behind it

def _write_form16(s: TdsSalary, given: dict, wanted: dict) -> list[tuple[str, str]]:
    comp: Computation = s.computation
    block = salary._blocks(comp, s)[0]
    row = ComputationRow.objects.filter(computation=comp, parent_row=block, sheet_node__key="sal_form16").select_related("sheet_node").first() or comp_services.insert_row(comp, "sal_form16", block.id)
    data = salary._data(comp, row)
    totals = {i["kind"]: i.get("amount") for i in data.get("salary") or []}
    if "parts" in wanted:
        for name, k in F16_SPLIT_OF.items():
            was = bool(data.get(name))
            data[name] = [{"kind": r["item"].partition(".")[2], "amount": r["amount"]} for r in wanted["parts"] if r["item"].startswith(f"{name}.")]
            if data[name] or was:
                totals.pop(k, None)
    for k in salary.PARTS:
        if k in given:
            totals[k] = given[k]
    data["salary"] = [{"kind": k, "amount": v} for k, v in totals.items() if v and Decimal(str(v))]
    for ours, theirs in FORM16.items():
        if ours in given:
            data[theirs] = given[ours]
    if "exempt" in wanted:
        kept = {(r["kind"]): r for r in data.get("exemptions") or []}
        data["exemptions"] = [{**kept.get(r["item"], {}), "kind": r["item"], "amount": r["amount"], "description": r["description"]} for r in wanted["exempt"] if not r["item"].startswith("p.")]
        data["exempt_perqs"] = [{"kind": r["item"][2:], "amount": r["amount"], "description": r["description"]} for r in wanted["exempt"] if r["item"][2:] in EXEMPT_PERQ_SECTION and r["item"].startswith("p.")]
    if "rent" in wanted:
        data["hra_received"] = next((r["hra_received"] for r in wanted["rent"] if r["hra_received"]), "")
        data["rents"] = [{"months": r["months"], "rent_pm": r["rent_pm"], "city": r["city"] or "other", "landlord": r["landlord"], "pan": r["landlord_pan"]} for r in wanted["rent"] if r["rent_pm"]]
        data["rent_paid"] = ""
        if data["rents"] and not any(e["kind"] == "hra" for e in data.get("exemptions") or []):
            data["exemptions"] = [*(data.get("exemptions") or []), {"kind": "hra", "amount": ""}]
    out = comp_services.save_schedule(comp, row, data)
    nps, claim = Decimal(str(out.get("nps_employer") or 0)), _row(comp, "d_80ccd2")
    if nps and claim is None:  # the deduction reads its amount from the salary, but it has to be claimed
        comp_services.insert_row(comp, "d_80ccd2")
    elif not nps and claim is not None and (given.keys() & {"nps"} or "parts" in wanted):
        comp_services.delete_row(comp, claim.id)
    at = {"a": "s17_1", "exempt": "s17_1", "nps": "nps"}
    return [(at[e["at"]], e["text"]) for e in (out.get("form") or {}).get("errors", []) if e["at"] in at]


def _row(comp: Computation, node: str) -> ComputationRow | None:
    return ComputationRow.objects.filter(computation=comp, sheet_node__key=node).select_related("sheet_node").order_by("id").first()


def _write_income(s: TdsSalary, target: list[dict]):
    comp = s.computation
    amounts: dict[str, list[str]] = defaultdict(list)
    for r in target:
        amounts[r["item"]].append(r["amount"])
    total = lambda item: sum((Decimal(v or 0) for v in amounts[item]), ZERO)
    bank, row = [(BANK[k], v) for k in BANK for v in amounts[k]], _row(comp, "os_bank_interest")
    if bank:
        row = row or comp_services.insert_row(comp, "os_bank_interest")
        data, left = salary._data(comp, row), defaultdict(list)
        for i in data.get("items") or []:
            left[i["kind"]].append(i)
        comp_services.save_schedule(comp, row, {**data, "items": [{**(left[k].pop(0) if left[k] else {}), "kind": k, "amount": v} for k, v in bank]})
    elif row is not None:
        comp_services.delete_row(comp, row.id)
    pension, row = total("pension"), _row(comp, "os_family_pension")
    if pension:
        row = row or comp_services.insert_row(comp, "os_family_pension")
        comp_services.save_schedule(comp, row, {**salary._data(comp, row), "gross": str(pension)})
    elif row is not None:
        comp_services.delete_row(comp, row.id)
    for item, node in (("dividends", "os_dividends"), ("other", "os_other")):
        there = list(ComputationRow.objects.filter(computation=comp, sheet_node__key=node))
        if item == "other" and not amounts[item] and there:  # a total that was typed: it has been dealt with as a figure of the sheet Salary
            continue
        if len(there) > 1:
            if amounts[item]:
                raise BusinessRuleError(f"{LABEL[item]}: this employee has more than one row of it. Change them in CA Mitra.")
            continue
        if Decimal((there[0].value if there else 0) or 0) != total(item):
            salary._put_row(comp, node, total(item))
    _write_houses(comp, {k: total(k) for k in HOUSE})


def _write_houses(comp: Computation, amounts: dict[str, Decimal]):
    saved = {sd.row_id: sd for sd in ScheduleData.objects.filter(computation=comp)}
    for top in ("sop", "letout"):
        items = {k: node for k, (t, node) in HOUSE.items() if t == top}
        blocks = list(ComputationRow.objects.filter(computation=comp, sheet_node__key=top).order_by("position", "id"))
        house = _one_house(blocks, saved)
        if blocks and house is None:
            if any(amounts[k] for k in items):
                raise BusinessRuleError("The houses of this employee were entered in their own window. Change them there.")
            continue
        if house is None:
            if not any(amounts[k] for k in items):
                continue
            house = comp_services.insert_row(comp, top)
        comp_services.apply_changes(comp, [{"node_key": node, "block_row_id": house.id, "value": amounts[k] or None} for k, node in items.items()])


def _write_via(s: TdsSalary, target: list[dict]):
    comp, there = s.computation, defaultdict(list)
    lumps = {node for cell, node in LUMPS.items() if cell in (s.figures.get("typed") or {})}
    for r in ComputationRow.objects.filter(computation=comp, sheet_node__key__in=[k for k in via.NODES if k in LABEL]).select_related("sheet_node").order_by("position", "instance_no", "id"):
        there[r.sheet_node.key].append(r)
    given = {r["item"] for r in target}
    for r in target:
        item = via.NODES[r["item"]]
        row = there[r["item"]].pop(0) if there[r["item"]] else comp_services.insert_row(comp, r["item"])
        sd = ScheduleData.objects.filter(row=row).first()
        data = dict(sd.data) if sd else {}
        flag = next((k for k in FLAGS if k in item.box), "")
        if flag:
            data[flag] = r["flag"] == "Yes"
        elif r["flag"] == "Yes":
            raise BusinessRuleError(f"{LABEL[r['item']]}: here it makes no difference whether it is for a senior citizen or a severe disability. Leave that cell blank.")
        via.store(comp, row, {**data, **({} if item.auto else {"amount": r["amount"]})})
    for node, rows in there.items():
        for row in rows:
            if (row.value or via.NODES[node].auto) and not (node in lumps and node not in given):
                comp_services.delete_row(comp, row.id)


def _write_parties(s: TdsSalary, target: list[dict]):
    there = {(p.kind, plain(p.name)): p for p in s.parties.all()}
    out = []
    for r in target:
        p = there.get((r["kind"], plain(r["party"])))
        out.append({"kind": r["kind"], "name": r["party"], **({"id": p.id} if p else {}), **({"pan": r["party_pan"]} if r["party_pan"] else {})})
    salary.change_more(s, {"parties": out})


def _write_fund(s: TdsSalary, target: list[dict]):
    row = target[0] if target else dict.fromkeys(FUND, "")
    salary.change_more(s, {k: row[k] or ("0" if k in ("fund_amount", "fund_rate", "fund_tds") else "") for k in FUND})


# ---------------------------------------------------------------- for the screen

def shown(more: dict, errors: dict, hide) -> list[dict]:
    """The rows of the other sheets about one employee: [{key, title, columns, rows}]."""
    out = []
    for p in PARTS:
        rows = (more.get("details") or {}).get(p.key)
        if not rows:
            continue
        out.append({"key": p.key, "title": p.title, "columns": [column_json(c) for c in p.columns],
                    "rows": [{"at": r["at"], "cells": {k: hide(v) if k in PANS else v for k, v in r["cells"].items()}, "errors": {c.key: errors[_key(r["at"], c.key)] for c in p.columns if _key(r["at"], c.key) in errors}} for r in rows]})
    return out


def column_json(c: Col) -> dict:
    return {"key": c.key, "label": c.label, "kind": c.kind, "width": c.width, "options": [{"value": v, "label": label} for v, label in (YES_NO if c.kind == "yes" else c.options)]}
