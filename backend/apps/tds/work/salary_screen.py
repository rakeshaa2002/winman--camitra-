"""
Salary Details: one employee in each column, for the year. Every figure is one that the income tax engine worked out (salary.py);
nothing is added up here but two lines the engine has no name for. The rows with "..." are filled by their windows.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError

from .. import fields, salary
from ..models import OLD_LAW, TdsReturn, TdsSalary
from . import lists, table

ZERO = Decimal(0)
# row -> the figure of the engine
READ = {"sal": "s17_1", "perq": "s17_2", "lieu": "s17_3", "exempt": "exempt", "gross": "taxable", "otherEmp": "other_salary", "std": "std", "ent": "entertainment", "ptax": "ptax", "income": "salaries", "gti": "gti",
        "inv": "c80", "d80": "d80", "e80": "e80", "g80": "g80", "totalDed": "via_total", "ti": "total_income", "it": "tax", "rebate": "rebate", "surcharge": "surcharge", "scess": "cess", "relief": "relief", "net": "net_tax"}
TYPED = {"otherEmp": "other_salary", "ent": "entertainment", "ptax": "ptax", "e80": "e80", "tdsOther": "other_tds"}
ALWAYS = {"gross", "totalGross", "std", "ded19", "income", "gti", "totalDed", "ti", "it", "rebate", "afterRebate", "scess", "totTax", "net", "tds", "totTds", "sshort"}  # a nil is shown here
OPEN = "This amount comes from its window. Press F4 to open it."


def employees(ret: TdsReturn) -> list[TdsSalary]:
    return list(TdsSalary.objects.filter(tan=ret.tan, fy=ret.fy).select_related("computation__client", "deductee", "tan__client").order_by("created_at", "id"))


def opted(ret: TdsReturn, regime: str) -> str:
    """The question was turned round: up to 2025-26 it asks who takes the new regime, since 2026-27 who leaves it."""
    return "Y" if (regime == "new") == (ret.law == OLD_LAW) else "N"


def regime_for(ret: TdsReturn, answer: str) -> str:
    return "new" if (answer == "Y") == (ret.law == OLD_LAW) else "old"


def figures(ret: TdsReturn, s: TdsSalary, quarters: dict) -> dict[str, Decimal]:
    f = {k: Decimal(str(v)) for k, v in s.figures["by"][s.figures["regime"]].items() if not isinstance(v, (list, dict))}
    out = {row: f.get(k, ZERO) for row, k in READ.items()}
    lines = s.figures["by"][s.figures["regime"]]["deductions"]
    of = lambda section: sum((Decimal(str(x["allowed"])) for x in lines if x["section"] == section), ZERO)
    out["tta"], out["ttb"] = of("80TTA"), of("80TTB")
    out["totalGross"] = out["gross"] + out["otherEmp"]
    out["ded19"] = out["std"] + out["ent"] + out["ptax"]
    out["hp"] = f["house_property"] + f["other_sources"]
    out["via"] = f["via_rest"] - out["tta"] - out["ttb"]
    out["afterRebate"] = out["it"] - out["rebate"]
    out["totTax"] = out["afterRebate"] + out["surcharge"] + out["scess"]
    out["tds"], out["tdsOther"], out["tdsFund"] = sum(quarters.values(), ZERO), s.other_tds, s.fund_tds
    out["totTds"] = out["tds"] + s.other_tds + s.source_tds + s.fund_tds
    out["sshort"] = salary.shortfall(s, out["tds"])
    return out


def columns(ret: TdsReturn) -> list[table.Column]:
    people, taken = table.numbered(table.deductees(ret)), salary.deducted(ret.tan, ret.fy)
    out = []
    for s in employees(ret):
        found, p = figures(ret, s, taken.get(s.deductee_id, {})), s.deductee
        c = table.Column(str(p.pk), at=(s.created_at, s.pk))
        c.cells = {"name": people.get(p.pk, p.name), "pan": table.pan_text(p, ret), "opt": lists.text(lists.YES_NO, opted(ret, s.computation.filing_regime), ret),
                   **{k: table.rupees(v) if v or k in ALWAYS else "" for k, v in found.items()}}
        n = s.parties.count()
        c.cells["landlord"] = f"{n} entered" if n else ""
        c.auto = {k for k in c.cells if k not in ("name", "opt", *TYPED)}
        if found["surcharge"]:
            c.facts.add("surcharge")
        if s.source_tds:
            c.box["source_tds"] = table.rupees(s.source_tds)
        out.append(c)
    return out


def _one(ret: TdsReturn, column: str) -> TdsSalary:
    found = next((s for s in employees(ret) if str(s.deductee_id) == column), None)
    if found is None:
        raise BusinessRuleError("This column is not there any more. Refresh the page.", code="gone", status_code=404)
    return found


@transaction.atomic
def put(ret: TdsReturn, column: str, key: str, text) -> str:
    text = str(text or "").strip()
    row = next((r for r in table.rows_of("salary", ret) if r.key == key), None)
    if row is None or row.flags.get("lock"):
        raise BusinessRuleError("This field is filled by the software.", code="locked_field")
    if key == "name":
        person = table._party(ret, text) if text else None
        if column:
            if person is None or str(person.pk) != column:
                raise BusinessRuleError("The salary of an employee stays with the employee. Delete the column and pick the other name in an empty one.", code="stays")
            return column
        if person is None:
            return ""
        salary.open_for_change(ret)
        salary.open_(ret, person)
        return str(person.pk)
    if not column:
        raise BusinessRuleError("Pick the name of the employee first.", code="name")
    s = _one(ret, column)
    if key == "opt":
        answer = lists.pick(lists.YES_NO, text, ret)
        given = {"regime": regime_for(ret, answer or "N")}
    elif key in TYPED:
        given = {TYPED[key]: text or "0"}
        fields.amount(text, row.label)
    elif key in ("tta", "ttb"):
        raise BusinessRuleError("This is filled from the interest in the window Other Income (F4 at Other Income/House property loss).", code="from_details")
    else:
        raise BusinessRuleError(OPEN, code="from_details")
    salary.change(ret, given, s.deductee)
    return column


def remove(ret: TdsReturn, column: str):
    salary.open_for_change(ret)
    salary.remove(_one(ret, column))
