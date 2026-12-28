"""
The salary of the employees for a year: Annexure II of 24Q, 138, and what is still to be deducted from each of them.

There is one tax engine. The figures of an employee are a computation of the income tax module, on a record of the employee that is no
client of the firm (core.Client.employee_of). It is opened with the same sheet and the same windows, and worked out by the same engine;
nothing here adds up an income or works out a tax. What a return does not know stands in TdsSalary beside it.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.computation import deductions as via
from apps.computation import services as comp_services
from apps.computation.engine import Engine
from apps.computation.models import Computation, ComputationRow, ScheduleData, SheetNode
from apps.computation.picker_catalogue import label as picker_label
from apps.core import clock
from apps.core.ay import ay_of, previous_year_end
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, audit_event
from apps.core.services import age_band
from apps.gst.periods import MONTH, Period, month_start, start_of
from apps.salary.schedules import F16_SPLIT
from apps.taxrules.models import REGIMES, TaxYear, TaxYearParam

from . import fields, law, people
from .deductions import open_for_change as still_open
from .models import OLD_LAW, SALARY, Deductee, TdsConsent, TdsDeduction, TdsLayout, TdsReturn, TdsSalary, TdsSalaryParty, locked_error

ZERO = Decimal(0)
# what an employer looks at: no business, no capital gains, no prepaid taxes and no interest
ON_SHEET = ("salaries", "house_property", "other_sources", "hp_setoff", "gti", "chapter_via", "via_total", "total_income", "tax_normal", "rebate_87a", "surcharge", "cess", "tax_on_total_income",
            "relief_head", "relief_total", "net_tax_liability")
COPIED = ("salaries", "house_property", "other_sources", "chapter_via", "relief_head")  # the heads that go between an employee's own computation and this one
ROUTES = ("sal_form16", "sal_detail", "sal_monthly")
PARTS = ("s17_1", "s17_2", "s17_3")
# a figure typed in the table -> the row of the sheet that holds it
ONE_ROW = {"other_income": "os_other", "c80": "v_c80o", "e80": "v_e"}
IN_BLOCK = {"ptax": "pt_employer", "entertainment": "ent_allowance"}
OWN = {"other_tds": "TDS by other employers", "source_tds": "TDS and TCS on other income", "fund_tds": "TDS from the superannuation fund"}
TYPED = (*PARTS, "other_salary", *IN_BLOCK, *ONE_ROW, *OWN)
ABOUT = ("name", "pan", "pan_state", "employee_id", "designation", "employed_from", "employed_to", "employee_type")
IN_TABLE = {*TYPED, *ABOUT, "regime"}
OF_80C = ("80C", "80CCC", "80CCD(1)")
BANDS = {"S": "senior", "V": "super_senior"}
CATEGORY = {"A": "government", "S": "state"}  # deductor type -> nature of employment; the bodies named below come next
BODIES = ("statutory body", "autonomous body", "local authority")
MOST_PARTIES = 4


# ---------------------------------------------------------------- the year

def not_loaded(fy: str) -> list[str]:
    """What the income tax module has not got for the year. Nothing is taken over from the year before."""
    ay, lacks = ay_of(fy), []
    if not SheetNode.objects.filter(ay=ay).exists():
        lacks.append("the lines of the computation")
    if not TaxYear.objects.filter(ay=ay).exists():
        lacks.append("the slabs")
    there = set(TaxYearParam.objects.filter(ay=ay, key__in=("rebate_87a_max", "std_deduction_16ia")).values_list("key", flat=True))
    lacks += [words for key, words in (("rebate_87a_max", "the rebate"), ("std_deduction_16ia", "the standard deduction")) if key not in there]
    return lacks


def refusal(fy: str) -> str:
    lacks = not_loaded(fy)
    said = ", ".join(lacks[:-1]) + (" and " if len(lacks) > 1 else "") + lacks[-1] if lacks else ""
    return f"Not loaded for {law.of_year(fy).words['year']} {fy}: {said}. The salary of this year cannot be worked out until they are entered. The rules of an earlier year are not used." if said else ""


def born(employee_type: str, ay: str):
    """A return of TDS asks for no date of birth, only whether somebody is a senior citizen. The engine goes by the age, so the
    record gets a day of birth that makes them what the employer says they are."""
    wanted, end = BANDS.get(employee_type, "general"), previous_year_end(ay)
    return next(day for day in (end.replace(year=end.year - n) for n in range(30, 110)) if age_band(day, ay) == wanted)


# ---------------------------------------------------------------- the record

def find(ret: TdsReturn, person: Deductee) -> TdsSalary | None:
    return TdsSalary.objects.select_related("computation__client", "tan__client", "deductee").filter(tan=ret.tan, fy=ret.fy, deductee=person).first()


def open_for_change(ret: TdsReturn):
    if ret.status == "READY" and not ret.locked:
        raise BusinessRuleError("This return is ready to file. Take it back to draft to change it.", code="ready")
    still_open(ret)


@transaction.atomic
def open_(ret: TdsReturn, person: Deductee) -> TdsSalary:
    """The salary of this employee for the year; the first time it is made."""
    found = find(ret, person)
    if found:
        return found
    why = refusal(ret.fy)
    if why:
        raise BusinessRuleError(why, code="not_loaded")
    if person.client_id != ret.tan.client_id:
        raise BusinessRuleError("This employee belongs to another client.", status_code=404)
    ay = ay_of(ret.fy)
    record = Client.everyone.create(firm=ret.firm, employee_of=ret.tan.client, name=person.name, pan="", date_of_birth=born(person.employee_type, ay))
    comp = comp_services.create_computation(ret.firm, record, ay)
    comp.itr_form = "ITR-1"  # the short way to enter a Form 16 is one of this form; an employee's salary goes on no form
    comp.save()
    made = TdsSalary.objects.create(firm=ret.firm, tan=ret.tan, fy=ret.fy, deductee=person, computation=comp)
    block = comp.rows.filter(sheet_node__key="employer").order_by("instance_no").first()
    _name_employer(comp, block, ret, person)
    refresh(made)
    return made


def _name_employer(comp: Computation, block: ComputationRow, ret: TdsReturn, person: Deductee):
    tan, start = ret.tan, start_of(ret.fy)
    end = previous_year_end(comp.ay)
    name = law.code_name("DEDUCTOR", ret.law, tan.deductor_type).lower()
    category = CATEGORY.get(tan.deductor_type) or ("psu" if name.startswith(BODIES) else "other")
    since, until = person.employed_from, person.employed_to
    _save(comp, block, {"name": tan.client.name, "tan": tan.tan, "employer_category": category, "period_from": max(since, start) if since else start, "period_to": min(until, end) if until else end})


def _data(comp: Computation, row: ComputationRow) -> dict:
    return comp_services.schedule_payload(comp, row)["data"]


def _save(comp: Computation, row: ComputationRow, changes: dict):
    row.refresh_from_db()
    comp_services.save_schedule(comp, row, {**_data(comp, row), **changes})


def person_changed(person: Deductee):
    """Name, age or the days of employment were changed: the records of this employee follow."""
    for s in TdsSalary.objects.filter(deductee=person).select_related("computation__client", "tan__client", "deductee"):
        comp, record = s.computation, s.computation.client
        if comp.is_locked:
            continue
        day = born(person.employee_type, comp.ay)
        if (record.name, record.date_of_birth) != (person.name, day):
            record.name, record.date_of_birth = person.name, day
            record.save()
        block = _blocks(comp, s)[0]
        start, end = start_of(s.fy), previous_year_end(comp.ay)
        now = {"period_from": max(person.employed_from, start) if person.employed_from else start, "period_to": min(person.employed_to, end) if person.employed_to else end}
        if any(str(block.meta.get(k) or "") != v.isoformat() for k, v in now.items()):
            _save(comp, block, now)
        refresh(s)


@transaction.atomic
def remove(s: TdsSalary):
    """Takes the salary of the year out again. The deductions of the quarters stay."""
    comp = s.computation
    if comp.is_locked:
        raise locked_error()
    record = comp.client
    s.delete()
    comp.delete()
    record.delete()


# ---------------------------------------------------------------- reading what the engine worked out

def _blocks(comp: Computation, s: TdsSalary, rows=None) -> list[ComputationRow]:
    """The employers on the sheet, the one of this TAN first."""
    if rows is None:
        rows = comp.rows.filter(sheet_node__key="employer").select_related("sheet_node").order_by("position", "instance_no")
    rows = list(rows)
    return sorted(rows, key=lambda b: b.meta.get("tan") != s.tan.tan)


def _of_block(engine: Engine, result, blocks) -> dict:
    """What these employers paid, as Form 16 divides it, whichever way it was entered."""
    parts, exempt, taxable = dict.fromkeys(PARTS, ZERO), defaultdict(Decimal), ZERO
    for b in blocks:
        for key in ROUTES:
            for row in engine.rows_by_node.get(key, []):
                out = result.outputs.get(row.id) or {}
                if row.parent_row_id == b.id:
                    parts = {k: v + Decimal(out.get(k) or 0) for k, v in parts.items()}
                    for x in out.get("exemption_lines", []):
                        exempt[(x["section"], x["label"])] += x["amount"]
        parts["s17_1"] += sum((Decimal(r.value or 0) for r in engine.rows_by_node.get("pension", []) if r.parent_row_id == b.id), ZERO)
        taxable += result.values.get(("total_salary", b.id), ZERO)
    return {**parts, "exempt": sum(exempt.values(), ZERO), "exempt_lines": [{"section": k[0], "label": k[1], "amount": v} for k, v in exempt.items() if v], "taxable": taxable}


def _perquisites(engine: Engine, result, block, total: Decimal) -> list[dict]:
    """Section 17(2), item by item, as entered at this employer. What is not split stands in a line of its own, so that it adds up."""
    out = []
    for key in ROUTES:
        for row in engine.rows_by_node.get(key, []):
            saved = engine.schedules.get(row.id)
            if row.parent_row_id != block.id or saved is None:
                continue
            data, worked = saved.data or {}, result.outputs.get(row.id) or {}
            for i, r in zip(data.get("s17_2") or [], (worked.get("items") or {}).get("s17_2") or []):
                if r.get("value"):
                    out.append({"kind": i["kind"], "label": i.get("own_name") or i.get("description") or picker_label("salary_detail.s17_2", i["kind"]), "value": r["value"], "recovered": r.get("recovered") or ZERO, "net": r.get("net") or ZERO})
            for i in data.get("split_b") or []:
                if amount := Decimal(str(i.get("amount") or 0)):
                    out.append({"kind": i["kind"], "label": dict(F16_SPLIT["split_b"]).get(i["kind"], i["kind"]), "value": amount, "recovered": ZERO, "net": amount})
    if rest := total - sum((x["net"] for x in out), ZERO):
        out.append({"kind": "", "label": "Not split", "value": rest, "recovered": ZERO, "net": rest})
    return out


def _deductions(engine: Engine, result) -> list[dict]:
    """The rows of Chapter VI-A, each with the amount typed and the amount allowed."""
    out = []
    for node in SheetNode.objects.filter(ay=engine.c.ay, key__in=[k for k in engine.rows_by_node if k.startswith(("v_", "d_"))]):
        for row in engine.rows_by_node[node.key]:
            section = via.NODES[node.key].section if node.key in via.NODES else engine_label(node.label)
            typed = result.entered.get(row.id)
            out.append({"key": node.key, "row": row.id, "section": section, "gross": typed or ZERO, "allowed": ZERO if node.key in result.hidden_keys else result.row_values.get(row.id, ZERO)})
    for key, section in (("d_80tta", "80TTA"), ("d_80ttb", "80TTB")):  # they fill by themselves
        if result.total(key) and not any(x["key"] == key for x in out):
            out.append({"key": key, "row": None, "section": section, "gross": result.total(key), "allowed": result.total(key)})
    return sorted(out, key=lambda x: x["section"])


def engine_label(label: str) -> str:
    """"80CCD(2): Employer's contribution to NPS" -> "80CCD(2)"."""
    head = label.split(":")[0].split(" - ")[0].strip()
    return head if head[:2].isdigit() else {"Deductions u/s 80C": "80C"}.get(head, "80CCC" if "80CCC" in head else "80CCD(1)" if "80CCD" in head else head)


def _figures(engine: Engine, result, blocks) -> dict:
    t, lines = result.total, _deductions(engine, result)
    here, others = _of_block(engine, result, blocks[:1]), _of_block(engine, result, blocks[1:])
    total = t("via_total")
    part = {"c80": sum((x["allowed"] for x in lines if x["section"] in OF_80C), ZERO), **{k: sum((x["allowed"] for x in lines if x["section"] == s), ZERO) for k, s in (("d80", "80D"), ("e80", "80E"), ("g80", "80G"))}}
    part["c80"] = t("group_80cce") if t("group_80cce") else part["c80"]
    return {**here, "other_salary": others["taxable"], "perquisites": _perquisites(engine, result, blocks[0], here["s17_2"]), "std": t("std_deduction"), "entertainment": t("ent_allowance_total"), "ptax": t("tax_on_employment"), "salaries": t("salaries"), "house_property": t("hp_setoff"),
            "other_sources": t("other_sources"), "gti": t("gti"), "deductions": lines, **part, "via_rest": total - sum(part.values(), ZERO), "via_total": total, "total_income": t("total_income"),
            "tax": t("tax_on_total_income") - t("cess") - t("surcharge") + t("rebate_87a"), "rebate": t("rebate_87a"), "surcharge": t("surcharge"), "cess": t("cess"), "relief": t("relief_total"), "net_tax": t("net_tax_liability")}


def _typed(comp: Computation, engine: Engine, blocks) -> dict:
    """{column: the figure as typed}; a column that is missing holds more than one figure, and only its windows change it."""
    under = lambda key, b: [r for r in engine.rows_by_node.get(key, []) if r.parent_row_id == b.id]
    out = {}

    def of_form16(b) -> tuple[dict | None, bool]:
        """(the Form 16 row's data, or None for an unused employer; whether the totals can be typed)"""
        if any(under(key, b) and any(Decimal((engine.outputs.get(r.id) or {}).get("gross") or 0) for r in under(key, b)) for key in ROUTES[1:]):
            return None, False
        rows = under("sal_form16", b)
        saved = engine.schedules.get(rows[0].id) if rows else None
        return (saved.data if saved else {}), True

    data, simple = of_form16(blocks[0])
    if simple:
        amounts = {i["kind"]: i.get("amount") for i in data.get("salary") or []}
        for k, split in zip(PARTS, ("split_a", "split_b", "split_c")):
            if not data.get(split):
                out[k] = amounts.get(k) or 0
    if len(blocks) == 1:
        out["other_salary"] = 0
    elif len(blocks) == 2:
        data, simple = of_form16(blocks[1])
        items = (data or {}).get("salary") or []
        if simple and not any(data.get(k) for k in ("split_a", "split_b", "split_c", "exemptions", "exempt_perqs")) and all(i["kind"] == "s17_1" for i in items):
            out["other_salary"] = sum((Decimal(i.get("amount") or 0) for i in items), ZERO)
    for k, node in IN_BLOCK.items():
        out[k] = next((r.value for r in under(node, blocks[0]) if r.value is not None), 0)
    rows = {k: r for k, r in engine.rows_by_node.items() if r}
    of_others = [k for k in rows if k.startswith("os_") and k != "os_slot" and any(r.value or r.id in engine.schedules for r in rows[k])]
    of_80c = [k for k in rows if (k in via.NODES and via.NODES[k].section in OF_80C) or k in ("d_80c", "d_80ccc", "d_80ccd1")]
    of_80e = [k for k in rows if k in ("v_e", "d_80e")]
    for k, found in (("other_income", of_others), ("c80", of_80c), ("e80", of_80e)):
        one = rows.get(ONE_ROW[k], [])
        if not found:
            out[k] = 0
        elif found == [ONE_ROW[k]] and len(one) == 1 and not any((engine.schedules[r.id].data or {}).get("items") for r in one if r.id in engine.schedules):
            out[k] = one[0].value or 0
    return out


def _plain(v):
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return [_plain(x) for x in v] if isinstance(v, list) else v


def remember(comp: Computation, engine: Engine, result):
    """Writes down what the engine has just worked out, for the regime in force and for the other one. It is called every time the
    computation is worked out (computation.services.worked_out), so the table never shows an older figure than the windows."""
    s = TdsSalary.objects.select_related("tan").filter(computation=comp).first()
    if s is None:
        return
    blocks = _blocks(comp, s, engine.rows_by_node.get("employer", []))
    found = {"regime": engine.regime, "typed": _typed(comp, engine, blocks), "by": {engine.regime: _figures(engine, result, blocks)}}
    for regime in engine.rules.regimes():
        if regime != engine.regime:
            other = Engine(comp, regime=regime, rules=engine.rules, sheet=engine.sheet, rows=engine.rows, schedules=engine.schedules)
            found["by"][regime] = _figures(other, other.run(), blocks)
    TdsSalary.objects.filter(pk=s.pk).update(figures=_plain(found), worked_at=timezone.now())


def refresh(s: TdsSalary) -> TdsSalary:
    """Works the salary out afresh."""
    comp = s.computation
    comp.refresh_from_db()
    if comp.is_locked:
        return s
    engine = Engine(comp)
    remember(comp, engine, engine.run())
    s.refresh_from_db(fields=["figures", "worked_at"])
    return s


# ---------------------------------------------------------------- typing in the table

@transaction.atomic
def change(ret: TdsReturn, given: dict, person: Deductee | None = None) -> TdsSalary | None:
    """A row of the table: the employee, the regime, and the figures that are one figure. Returns the salary, or None if there is none yet."""
    open_for_change(ret)
    about = {k: v for k, v in given.items() if k in ABOUT}
    if about or person is None:
        person = people.save(ret.tan.client, about, person)
    money = {k: fields.amount(given[k], LABELS[k]) for k in TYPED if k in given}
    s = find(ret, person)
    if s is None and not any(money.values()) and "regime" not in given:
        return None
    s = s or open_(ret, person)
    comp = s.computation
    if given.get("regime") and given["regime"] != comp.filing_regime:
        comp_services.set_regime(comp, given["regime"])
        comp.save()
    typed = s.figures.get("typed", {})
    now = lambda k: Decimal(str(getattr(s, k) if k in OWN else typed.get(k, 0)))
    for k, v in money.items():
        if k not in OWN and k not in typed:
            raise BusinessRuleError(f"{LABELS[k]}: this comes from the details behind it. Open it to change it.", code="from_details")
        money[k] = v or ZERO
    changed = {k: v for k, v in money.items() if v != now(k)}
    blocks = _blocks(comp, s)
    parts = {k: v for k, v in changed.items() if k in PARTS}
    if parts:
        _put_parts(comp, blocks[0], parts)
    if "other_salary" in changed:
        other = blocks[1] if len(blocks) > 1 else None
        if other is None:
            other = comp_services.add_block(comp, "employer")
            _save(comp, other, {"name": "Other employer", "employer_category": "other"})
        _put_parts(comp, other, {"s17_1": changed["other_salary"]})
    for k, node in IN_BLOCK.items():
        if k in changed:
            comp_services.apply_changes(comp, [{"node_key": node, "block_row_id": blocks[0].id, "value": changed[k] or None}])
    for k, node in ONE_ROW.items():
        if k in changed:
            _put_row(comp, node, changed[k])
    own = {k: v for k, v in changed.items() if k in OWN}
    if own:
        for k, v in own.items():
            setattr(s, k, v)
        s.save()
    return refresh(s)


def whose(ret: TdsReturn, given: dict) -> Deductee | None:
    """The employee a new row is about, if the client has them already: by PAN, or else by employee ID. Nobody's salary is written over
    by a row that was only pasted."""
    client, name = ret.tan.client, fields.text(given.get("name"), 75, "Name")
    pan, number = fields.pan(given["pan"]) if given.get("pan") else "", fields.text(given.get("employee_id"), 30, "Employee ID")
    person = people.find(client, pan=pan) if pan else Deductee.objects.filter(client=client, employee_id=number).first() if number else None
    if person is None:
        return None
    if name and not people.same_name(name, person.name):
        what = "PAN" if pan else "employee ID"
        raise BusinessRuleError(f"{person.name} has this {what} already. Correct the name or the {what}.", code="same_pan" if pan else "same_id", status_code=409, details={"same": person.id, "same_name": person.name})
    if find(ret, person):
        raise BusinessRuleError(f"{person.name} has a salary for {ret.fy} already. Change it in that row.", code="there", status_code=409)
    given.pop("pan", None)
    given.pop("name", None)
    return person


def _put_parts(comp: Computation, block: ComputationRow, parts: dict):
    row = ComputationRow.objects.filter(computation=comp, parent_row=block, sheet_node__key="sal_form16").select_related("sheet_node").first() or comp_services.insert_row(comp, "sal_form16", block.id)
    data = _data(comp, row)
    items = [i for i in data.get("salary") or [] if i.get("kind") not in parts]
    comp_services.save_schedule(comp, row, {**data, "salary": items + [{"kind": k, "amount": str(v)} for k, v in parts.items() if v]})


def _put_row(comp: Computation, node: str, value: Decimal):
    row = ComputationRow.objects.filter(computation=comp, sheet_node__key=node).first()
    if not value:
        if row:
            comp_services.delete_row(comp, row.id)
        return
    row = row or comp_services.insert_row(comp, node)
    comp_services.apply_changes(comp, [{"row_id": row.id, "value": value}])


def by_parts(s: TdsSalary) -> int:
    """From the totals of a Form 16 to every part of the salary: allowances, perquisites and their calculators. Returns the row to open."""
    from apps.salary import routes
    comp = s.computation
    block = _blocks(comp, s)[0]
    there = {r.sheet_node.key: r for r in ComputationRow.objects.filter(computation=comp, parent_row=block, sheet_node__key__in=ROUTES).select_related("sheet_node")}
    if "sal_detail" in there:
        return there["sal_detail"].id
    row = there.get("sal_form16")
    if row and any(Decimal(str(i.get("amount") or 0)) for i in _data(comp, row).get("salary") or []):
        row = routes.move_form16(comp, row.id)
    else:
        row = comp_services.insert_row(comp, "sal_detail", block.id)
    refresh(s)
    return row.id


def windows(s: TdsSalary) -> dict:
    """{what: the row whose window holds it}: the salary of this employer, and that of the others."""
    comp, out = s.computation, {}
    blocks = _blocks(comp, s)
    for name, b in (("salary", blocks[0]), *((("other_salary", blocks[1]),) if len(blocks) > 1 else ())):
        rows = {r.sheet_node.key: r for r in ComputationRow.objects.filter(computation=comp, parent_row=b, sheet_node__key__in=ROUTES).select_related("sheet_node")}
        saved = set(ScheduleData.objects.filter(row__in=rows.values()).values_list("row_id", flat=True))
        used = next((rows[k] for k in ("sal_detail", "sal_monthly", "sal_form16") if k in rows and rows[k].id in saved), None) or rows.get("sal_form16") or next(iter(rows.values()), None)
        out[name] = used.id if used else None
    return out


# ---------------------------------------------------------------- the tax that was deducted

def deducted(tan, fy: str) -> dict[int, dict[int, Decimal]]:
    """{employee: {quarter: tax deducted}} in the returns that count now."""
    out: dict = defaultdict(dict)
    rows = (TdsDeduction.objects.filter(ret__tan=tan, ret__purpose=SALARY, ret__fy=fy, ret__superseded=False).order_by()
            .values("deductee", "ret__quarter").annotate(s=Sum("total")))
    for r in rows:
        out[r["deductee"]][r["ret__quarter"]] = r["s"] or ZERO
    return out


def last_months(tan, fy: str) -> dict:
    """{employee: the last month tax was deducted in}."""
    out: dict = {}
    for who, day in TdsDeduction.objects.filter(ret__tan=tan, ret__purpose=SALARY, ret__fy=fy, ret__superseded=False, total__gt=0).values_list("deductee", "deducted_on"):
        out[who] = max(out.get(who, day), day)
    return out


def shortfall(s: TdsSalary, here: Decimal, regime: str = "") -> Decimal:
    """More than 0: still to be deducted. Less: deducted too much. What a superannuation fund deducted is shown apart and not taken off."""
    f = s.figures["by"].get(regime or s.figures["regime"], {})
    return Decimal(f.get("net_tax") or 0) - here - s.other_tds - s.source_tds


def monthly(s: TdsSalary, person: Deductee, left: Decimal, last=None) -> dict:
    """The tax still open, spread over the months that are left of the year or of the employment."""
    this, first = month_start(clock.today()), start_of(s.fy)
    end = min(person.employed_to, previous_year_end(s.computation.ay)) if person.employed_to else previous_year_end(s.computation.ay)
    since = max(d for d in (this, first, month_start(person.employed_from) if person.employed_from else None, month_start(last, 1) if last else None) if d)
    months = max((end.year - since.year) * 12 + end.month - since.month + 1, 0)
    amount = max(left, ZERO)
    return {"months": months, "from": Period.containing(MONTH, since).label if months else "", "amount": fields.rupees_up(amount / months) if months else amount, "open": amount}


# ---------------------------------------------------------------- what the screens show

LABELS = {"s17_1": "Salary 17(1)", "s17_2": "Perquisites 17(2)", "s17_3": "Profits in lieu 17(3)", "other_salary": "Salary from other employers", "ptax": "Professional tax", "entertainment": "Entertainment allowance",
          "other_income": "Other income", "c80": "80C, 80CCC, 80CCD(1)", "e80": "80E", **OWN}


def of_return(ret: TdsReturn) -> list[Deductee]:
    """The employees of the year: those with a salary or a deduction in it, and those employed on a day of it."""
    start, end = start_of(ret.fy), previous_year_end(ay_of(ret.fy))
    there = Q(employed_from=None) | Q(employed_from__lte=end)
    there &= Q(employed_to=None) | Q(employed_to__gte=start)
    in_year = Q(salaries__tan=ret.tan, salaries__fy=ret.fy) | Q(deductions__ret__tan=ret.tan, deductions__ret__fy=ret.fy, deductions__ret__purpose=SALARY)
    listed = set(people.of_return(ret).filter(there).values_list("id", flat=True)) | set(Deductee.objects.filter(in_year, client=ret.tan.client).values_list("id", flat=True))
    return list(Deductee.objects.filter(id__in=listed))


def records(ret: TdsReturn) -> dict[int, TdsSalary]:
    return {s.deductee_id: s for s in TdsSalary.objects.filter(tan=ret.tan, fy=ret.fy).select_related("computation")}


COMPARED = (("salaries", "Income from salary"), ("house_property", "House property"), ("other_sources", "Other income"), ("gti", "Gross total income"), ("via_total", "Deductions, Chapter VI-A"), ("total_income", "Total income"),
            ("tax", "Income tax"), ("rebate", "Rebate 87A"), ("surcharge", "Surcharge"), ("cess", "Cess"), ("relief", "Relief 89"), ("net_tax", "Net tax"))


def detail(ret: TdsReturn, s: TdsSalary) -> dict:
    person, comp = s.deductee, s.computation
    quarters = deducted(ret.tan, ret.fy).get(person.id, {})
    here = sum(quarters.values(), ZERO)
    by, regime = s.figures["by"], comp.filing_regime
    left = shortfall(s, here)
    own = own_client(s)
    notes = []
    if own is None and person.pan:
        notes.append("This employee is no client of the firm, so there is no computation of their own to fill from.")
    return {"id": s.id, "return": ret.id, "deductee": person.id, "name": person.name, "employee_id": person.employee_id, "computation": comp.id, "locked": comp.is_locked or ret.locked or ret.status == "READY", "regime": regime,
            "regimes": [{"value": r, "label": dict(REGIMES)[r]} for r in by], "windows": windows(s),
            "compare": [{"key": k, "label": label, **{r: by[r][k] for r in by}} for k, label in COMPARED] + [{"key": "left", "label": "Still to be deducted", **{r: shortfall(s, here, r) for r in by}}],
            "tds": {"here": here, "quarters": [{"quarter": q, "tax": quarters.get(q, ZERO)} for q in range(1, 5)], "other_tds": s.other_tds, "source_tds": s.source_tds, "fund_tds": s.fund_tds, "left": left},
            "monthly": monthly(s, person, left, last_months(ret.tan, ret.fy).get(person.id)),
            "fund": {k: getattr(s, k) for k in ("fund_name", "fund_from", "fund_to", "fund_amount", "fund_rate", "fund_tds")},
            "parties": [{"id": p.id, "kind": p.kind, "name": p.name, "pan": people.masked(p.pan)} for p in s.parties.all()], "found_parties": [p for p in found_parties(s) if p["name"]],
            "own": None if own is None else {"client": own.id, "name": own.name, "computation": getattr(comp_services.current_return(own, comp.ay), "id", None)}, "notes": notes,
            "consents": [{"way": c.get_way_display(), "given_on": c.given_on, "how": c.how, "by": str(c.created_by or ""), "at": c.created_at} for c in s.consents.select_related("created_by")]}


# ---------------------------------------------------------------- fund, landlords, lenders

@transaction.atomic
def change_more(s: TdsSalary, data: dict) -> TdsSalary:
    """What only a TDS return asks for: the fund, landlords and lenders, and the tax deducted by others."""
    if s.computation.is_locked:
        raise locked_error()
    for k, label in OWN.items():
        if k in data:
            setattr(s, k, fields.amount(data[k], label))
    if "fund_name" in data:
        s.fund_name = fields.text(data["fund_name"], 75, "Name of the fund")
    for k, label in (("fund_from", "Contributed from"), ("fund_to", "Contributed to")):
        if k in data:
            setattr(s, k, fields.date(data[k], label))
    if "fund_amount" in data:
        s.fund_amount = fields.amount(data["fund_amount"], "Amount paid back")
    if "fund_rate" in data:
        s.fund_rate = fields.rate(data["fund_rate"], "Average rate") or ZERO
    if s.fund_from and s.fund_to and s.fund_to < s.fund_from:
        raise BusinessRuleError("The fund: the last day is before the first.")
    s.save()
    if "parties" in data:
        _put_parties(s, data["parties"])
    if data.get("regime") and data["regime"] != s.computation.filing_regime:
        comp_services.set_regime(s.computation, data["regime"])
        s.computation.save()
        refresh(s)
    return s


def _put_parties(s: TdsSalary, rows):
    if not isinstance(rows, list):
        raise BusinessRuleError("Send a list of landlords and lenders.")
    there, kept = {p.id: p for p in s.parties.all()}, []
    for r in rows:
        kind = r.get("kind")
        if kind not in dict(TdsSalaryParty.KINDS):
            raise BusinessRuleError("Say whether it is a landlord or a lender.")
        p = there.get(r.get("id")) or TdsSalaryParty(salary=s)
        name = fields.text(r.get("name"), 75, "Name")
        if not name:
            continue
        p.kind, p.name = kind, name
        if "pan" in r and people.HIDDEN not in str(r["pan"]):
            p.pan = _party_pan(r["pan"])
        p.save()
        kept.append(p)
    for p in there.values():
        if p not in kept:
            p.delete()
    for kind, words in TdsSalaryParty.KINDS:
        if sum(p.kind == kind for p in kept) > MOST_PARTIES:
            raise BusinessRuleError(f"The return has room for {MOST_PARTIES} {words.lower()}s of one employee.")


def _party_pan(given) -> str:
    """A PAN, or one of the words the official format has for a landlord or lender without one."""
    text = str(given or "").strip().upper()
    words = [w for x in TdsLayout.objects.filter(law=OLD_LAW, purpose=SALARY, part="Q4") for w in x.facts.get("no_pan_words", ())]
    return text if text in words else fields.pan(given)


def found_parties(s: TdsSalary) -> list[dict]:
    """The landlords and lenders that were typed in the windows of rent and of home loans. The PANs stay there; they are taken over by take_parties()."""
    return [{"kind": k, "name": name, "pan": people.masked(pan)} for k, name, pan in _in_windows(s)]


def _in_windows(s: TdsSalary) -> list[tuple[str, str, str]]:
    out, seen = [], {(p.kind, p.name.lower()) for p in s.parties.all()}

    def add(kind, name, pan):
        name = " ".join(str(name or "").split())
        if name and (kind, name.lower()) not in seen:
            seen.add((kind, name.lower()))
            out.append((kind, name[:75], str(pan or "").upper()))

    def walk(node):
        if isinstance(node, dict):
            if "landlord" in node or "landlord_name" in node:
                add(TdsSalaryParty.LANDLORD, node.get("landlord") or node.get("landlord_name"), node.get("pan") or node.get("landlord_pan"))
            if "lender" in node or "lender_name" in node:
                add(TdsSalaryParty.LENDER, node.get("lender") or node.get("lender_name"), "")
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    for sd in ScheduleData.objects.filter(computation=s.computation):
        walk(sd.data)
    return out


def take_parties(s: TdsSalary) -> int:
    if s.computation.is_locked:
        raise locked_error()
    rows = _in_windows(s)
    for kind, name, pan in rows:
        if s.parties.filter(kind=kind).count() < MOST_PARTIES:
            TdsSalaryParty.objects.create(salary=s, kind=kind, name=name, pan=pan if fields.is_pan(pan) else "")
    return len(rows)


# ---------------------------------------------------------------- an employee who is also a client

def own_client(s: TdsSalary) -> Client | None:
    """The client of the firm with this PAN."""
    return Client.objects.filter(firm=s.firm, pan=s.deductee.pan).first() if s.deductee.pan else None


def _own_figures(s: TdsSalary, comp: Computation) -> dict:
    engine = Engine(comp)
    return _plain(_figures(engine, engine.run(), _blocks(comp, s, engine.rows_by_node.get("employer", []))))


def side_by_side(s: TdsSalary) -> dict:
    """The two records of one person beside each other, before anything goes from one to the other."""
    client = own_client(s)
    if client is None:
        raise BusinessRuleError("No client of the firm has the PAN of this employee.", code="no_client", status_code=404)
    comp = comp_services.current_return(client, s.computation.ay)
    here = s.figures["by"][s.computation.filing_regime]
    there = _own_figures(s, comp) if comp else None
    keys = [("s17_1", LABELS["s17_1"]), ("s17_2", LABELS["s17_2"]), ("s17_3", LABELS["s17_3"]), ("exempt", "Exempt allowances"), ("other_salary", LABELS["other_salary"]), *COMPARED]
    lines = [{"key": k, "label": label, "here": here[k], "there": there[k] if there else None, "differs": bool(there) and Decimal(here[k]) != Decimal(there[k])} for k, label in keys]
    has = lambda f: any(Decimal(f[k]) for k in (*PARTS, "house_property", "other_sources", "via_total"))
    said = []
    if comp:
        has_tan = comp.rows.filter(sheet_node__key="employer", meta__tan=s.tan.tan).exists()
        if not has_tan:
            said.append("The computation of the client has no employer with this TAN. Its first employer is taken for this one.")
        if comp.filing_regime != s.computation.filing_regime:
            said.append(f"The return of the client is under the {dict(REGIMES)[comp.filing_regime].lower()}, the salary record under the {dict(REGIMES)[s.computation.filing_regime].lower()}.")
        worked = Engine(comp).run()
        left_out = worked.total("capital_gains") + worked.total("business")
        if left_out:
            said.append("Business income and capital gains stay in the return: a salary return has no place for them. The total income of the two then differs by them.")
    return {"client": client.id, "name": client.name, "computation": comp.id if comp else None, "status": comp.status if comp else "", "lines": lines, "same": bool(there) and not any(x["differs"] for x in lines),
            "here_filled": has(here), "there_filled": bool(there) and has(there), "notes": said}


def _consent(s: TdsSalary, client: Client, way: str, given: dict) -> TdsConsent:
    given = given or {}
    day, how = fields.date(given.get("given_on"), "Consent given on"), fields.text(given.get("how"), 200, "How the consent was given")
    if not day or not how:
        raise BusinessRuleError("Figures go from one client's record to another's. Write down when and how the employee agreed.", code="consent")
    if day > clock.today():
        raise BusinessRuleError("Consent given on: this day is still to come.", code="consent")
    return TdsConsent.objects.create(firm=s.firm, salary=s, client=client, way=way, given_on=day, how=how)


def _under(comp: Computation, tops) -> list[ComputationRow]:
    """The rows of a computation under these heads."""
    nodes = {n.id: n for n in SheetNode.objects.filter(ay=comp.ay)}

    def top(n):
        while n.parent_id:
            n = nodes[n.parent_id]
        return n.key
    return [r for r in comp.rows.select_related("sheet_node").order_by("id") if top(r.sheet_node) in tops]


@transaction.atomic
def fill_from_client(s: TdsSalary, consent: dict, replace: bool = False) -> TdsSalary:
    """The figures of the employee's own computation become those of the salary record."""
    client, comp = own_client(s), s.computation
    source = comp_services.current_return(client, comp.ay) if client else None
    if source is None:
        raise BusinessRuleError(f"The employee has no computation for A.Y. {comp.ay} in this firm.", code="no_client", status_code=404)
    if comp.is_locked:
        raise locked_error()
    seen = side_by_side(s)
    if seen["here_filled"] and not replace:
        raise BusinessRuleError("The salary record has figures already. Compare the two and say which to keep.", code="filled", status_code=409, details=seen)
    _consent(s, client, TdsConsent.IN, consent)
    for r in [r for r in _under(comp, COPIED) if r.parent_row_id is None]:
        for child in ComputationRow.objects.filter(parent_row=r):
            child.delete()
        r.delete()
    comp_services.copy_rows(_under(source, COPIED), comp, documents=False)
    if comp.filing_regime != source.filing_regime:
        comp_services.set_regime(comp, source.filing_regime)
        comp.save()
    blocks = _blocks(comp, s)
    if blocks and blocks[0].meta.get("tan") != s.tan.tan:
        _save(comp, blocks[0], {"name": blocks[0].meta.get("name") or s.tan.client.name, "tan": s.tan.tan})
    comp_services.ensure_default_blocks(comp)
    audit_event(comp, "filled", f"Taken from the computation of A.Y. {comp.ay} of the employee's own return ({source.pk})")
    return refresh(s)


@transaction.atomic
def fill_client(s: TdsSalary, consent: dict, replace: bool = False, user=None) -> dict:
    """The salary of this employer goes into the employee's own computation, as an imported Form 16 would. What the return has under
    other heads stays; a deduction the return has a row for already is left alone and named."""
    client, comp = own_client(s), s.computation
    if client is None:
        raise BusinessRuleError("No client of the firm has the PAN of this employee.", code="no_client", status_code=404)
    target = comp_services.current_return(client, comp.ay) or comp_services.create_computation(s.firm, client, comp.ay, comp.filing_regime, user)
    comp_services._assert_editable(target)
    from apps.imports.form16 import choose_block
    block = choose_block(target, s.tan.tan)
    there = [r for r in ComputationRow.objects.filter(computation=target, parent_row=block).select_related("sheet_node")]
    filled = [r for r in there if not comp_services.is_blank_row(r, ScheduleData.objects.filter(row=r).first())]
    if filled and not replace:
        raise BusinessRuleError("The return has figures for this employer already. Compare the two and say which to keep.", code="filled", status_code=409, details=side_by_side(s))
    _consent(s, client, TdsConsent.OUT, consent)
    for r in there:
        r.delete()
    mine = _blocks(comp, s)[0]
    comp_services.copy_rows(list(ComputationRow.objects.filter(computation=comp, parent_row=mine).order_by("id")), target, into={mine.id: block})
    block.meta = {**block.meta, **mine.meta}
    block.save()
    here = sum(deducted(s.tan, s.fy).get(s.deductee_id, {}).values(), ZERO)
    comp_services.set_row_value(target, "tds_salary", block, here or None)
    said = [f"The salary of {s.tan.client.name} and tax deducted of {here:,.0f}."]
    kept = []
    for tops, words in ((("chapter_via",), "deduction"), (("house_property",), "house property"), (("other_sources",), "other income")):
        held = {r.sheet_node.key for r in _under(target, tops)}
        rows = _under(comp, tops)
        if words != "deduction" and held and rows:
            kept.append(words)
            continue
        new = [r for r in rows if r.sheet_node.key not in held or r.parent_row_id]
        kept += [r.sheet_node.label.split(":")[0] for r in rows if r not in new]
        comp_services.copy_rows(new, target)
        if new:
            said.append(f"{len(new)} {'row' if len(new) == 1 else 'rows'} of {'deductions' if words == 'deduction' else words}.")
    audit_event(target, "filled", f"Salary taken from the TDS return of {s.tan.client.name} for {s.fy}")
    comp_services.recalculate(target)
    return {"computation": target.id, "done": said, "left_alone": sorted(set(kept))}


# ---------------------------------------------------------------- all of them

def again(ret: TdsReturn) -> int:
    """After a rule was changed: every salary of the year is worked out afresh."""
    open_for_change(ret)
    rows = list(TdsSalary.objects.filter(tan=ret.tan, fy=ret.fy).select_related("computation__client", "tan", "deductee"))
    for s in rows:
        refresh(s)
    return len(rows)


