"""
The three ways to enter what one employer paid: from the Form 16, in the detailed schedule, or month by month. An employer
uses one. Two are right only where they cover different months, and then somebody says which: the answer is kept in the rows
(meta["months"], April = 0). The months of the monthly table are those it has figures for.

What the buttons beside the errors do is here too: keep one way, say the months, move a Form 16 into the detailed schedule.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from apps.computation import schedule_registry, services
from apps.computation.models import ComputationRow, ScheduleData
from apps.computation.picker_catalogue import label
from apps.computation.schedule_registry import MONTHS
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

ROUTES = ("sal_form16", "sal_detail", "sal_monthly")
ZERO = Decimal(0)
# exemption on a Form 16 -> (block of the detailed schedule, row, what makes that row give the same exemption)
SAME_EXEMPTION = {
    "lta": ("allowances", "lta", lambda x: {"detail": {"received": x, "cost": x}}),
    "duty": ("allowances", "conveyance", lambda x: {"received": x, "spent": x}),
    "duty_other": ("allowances", "helper", lambda x: {"received": x, "spent": x}),
    "transport": ("allowances", "transport", lambda x: {"received": x, "employee": "disabled"}),
    "retrenchment": ("s17_3", "retrenchment", lambda x: {"amount": x}),
    "vrs": ("s17_3", "vrs", lambda x: {"amount": x}),
}


def spoken_months(months) -> str:
    """[0, 1, 2, 5] -> "Apr to Jun, Sep"."""
    runs: list[list[int]] = []
    for m in sorted(months):
        if runs and runs[-1][1] == m - 1:
            runs[-1][1] = m
        else:
            runs.append([m, m])
    return ", ".join(MONTHS[a] if a == b else f"{MONTHS[a]} to {MONTHS[b]}" for a, b in runs)


def months_of(row: ComputationRow, outputs: dict) -> list[int]:
    if row.sheet_node.key == "sal_monthly":
        return [m for m, paid in enumerate(outputs.get("month_gross") or []) if Decimal(paid)]
    return row.meta.get("months") or []


def paid(engine, row: ComputationRow) -> Decimal:
    return Decimal(engine.outputs.get(row.id, {}).get("gross") or 0)


def in_use(engine, block_id: int) -> list[ComputationRow]:
    """The ways this employer's salary is entered that hold a figure."""
    return [r for key in ROUTES for r in engine.rows_by_node.get(key, []) if r.parent_row_id == block_id and paid(engine, r)]


def counted_twice(engine, block_id: int) -> list[ComputationRow]:
    """The rows, if two or more of them may hold the same salary."""
    rows = in_use(engine, block_id)
    months = [m for r in rows for m in months_of(r, engine.outputs[r.id])]
    apart = all(months_of(r, engine.outputs[r.id]) for r in rows) and len(set(months)) == len(months)
    return rows if len(rows) > 1 and not apart else []


# ---------------------------------------------------------------- the buttons

def _row(comp, row_id, *keys) -> ComputationRow:
    services._assert_editable(comp)
    row = ComputationRow.objects.select_related("sheet_node", "parent_row").filter(computation=comp, pk=row_id or 0, sheet_node__key__in=keys).first()
    if row is None:
        raise BusinessRuleError("That row no longer exists.")
    return row


@transaction.atomic
def keep(comp, row_id):
    """This way of entering the salary stays; the others of the same employer are deleted. The change log keeps their figures."""
    row = _row(comp, row_id, *ROUTES)
    for other in ComputationRow.objects.filter(computation=comp, parent_row=row.parent_row, sheet_node__key__in=ROUTES).exclude(pk=row.pk):
        other.delete()
    if row.meta.pop("months", None):
        row.save()
    audit_event(comp, "salary", f"Salary of {row.parent_row.meta.get('name') or 'the employer'}: kept '{row.sheet_node.label}', the other entries were deleted.")


@transaction.atomic
def different_months(comp, block_row_id, months: dict):
    """months: {row id: [0..11]} for every way in use. The answer is refused while a month stands in two of them."""
    from apps.computation.engine import Engine
    services._assert_editable(comp)
    engine = Engine(comp)
    engine.run()
    rows = in_use(engine, int(block_row_id or 0))
    if len(rows) < 2:
        raise BusinessRuleError("The salary of this employer is entered in one place only.")
    seen: dict[int, str] = {}
    for r in rows:
        typed = months.get(str(r.id)) if isinstance(months, dict) else None
        its = months_of(r, engine.outputs[r.id]) if r.sheet_node.key == "sal_monthly" else sorted({int(m) for m in typed or [] if str(m).isdigit() and int(m) < len(MONTHS)})
        if not its:
            raise BusinessRuleError(f"Which months does '{r.sheet_node.label}' cover?")
        for m in its:
            if m in seen:
                raise BusinessRuleError(f"{MONTHS[m]} is in both '{seen[m]}' and '{r.sheet_node.label}'. Each month belongs to one of them.")
            seen[m] = r.sheet_node.label
        if r.sheet_node.key != "sal_monthly" and r.meta.get("months") != its:
            r.meta = {**r.meta, "months": its}
            r.save()


@transaction.atomic
def move_form16(comp, row_id, perquisites=(), source_mark="MANUAL") -> ComputationRow:
    """The salary figures of a Form 16 into the detailed schedule, which ITR-2 and ITR-3 need. What the certificate gives by
    itself goes to its own row (perquisites: those of the Form 12BA, as rows of the schedule with what each comes to); the rest of each total stands in a row "not split yet", so taxable salary stays the same. The
    employer, the TDS and the other lines of the certificate stay where they are."""
    source = _row(comp, row_id, "sal_form16")
    form, detail = schedule_registry.get("form16"), schedule_registry.get("salary_detail")
    kept = ScheduleData.objects.filter(row=source).first()
    d = form.clean(kept.data if kept else {})
    part = {k: sum((i["amount"] for i in d["salary"] if i["kind"] == k), ZERO) for k in ("s17_1", "allowances", "s17_2", "s17_3")}
    if not any(part.values()):
        raise BusinessRuleError("This Form 16 holds no salary figure to move.")
    target = ComputationRow.objects.filter(computation=comp, parent_row=source.parent_row, sheet_node__key="sal_detail").first()
    if target is None:
        target = services.insert_row(comp, "sal_detail", source.parent_row_id)
    there = ScheduleData.objects.filter(row=target).first()
    new = detail.clean(there.data if there else {})
    has = lambda block, kind: any(i["kind"] == kind and any(v for k, v in i.items() if k != "kind" and isinstance(v, Decimal)) for i in new[block])

    def take(amount: Decimal, *totals: str) -> bool:
        """Out of the totals of the certificate, in this order; False if they do not hold that much."""
        if not amount or sum((part[t] for t in totals), ZERO) < amount:
            return False
        for t in totals:
            cut = min(part[t], amount)
            part[t], amount = part[t] - cut, amount - cut
        return True

    def put(block: str, kind: str, **values):
        new[block] = [i for i in new[block] if i["kind"] != kind] + [{"kind": kind, **values}]

    split = lambda *kinds: sum((r["amount"] for r in d["split_a"] if r["kind"] in kinds), ZERO)
    basic, da = split("basic") or d["basic"], split("da") or d["da"]
    if not (basic or da):
        basic = d["basic_da"]  # the short form keeps basic and DA as one figure
    hra_received, nps = split("hra") or d["hra_received"], split("nps") or d["nps_employer"]
    rents = d["rents"]
    rent_paid = sum((r["months"] * r["rent_pm"] for r in rents), ZERO) or d["rent_paid"]
    city, landlord_pan = (rents[0]["city"], rents[0]["pan"]) if rents else (d["city"], d["landlord_pan"])
    for kind, amount in (("basic", basic), ("da", da), ("nps_employer", nps)):
        if not has("s17_1", kind) and take(amount, "s17_1"):
            put("s17_1", kind, amount=amount)
    left = []  # exemptions the detailed schedule works out from facts the certificate does not have
    for i in d["exemptions"]:
        x, words = i["amount"], label("form16.exemptions", i["kind"])
        if i["kind"] == "hra" and hra_received and basic and not has("allowances", "hra") and take(hra_received, "allowances", "s17_1"):
            put("allowances", "hra", received=hra_received, rent_paid=rent_paid, city=city, landlord_pan=landlord_pan)
            continue
        block, kind, values = SAME_EXEMPTION.get(i["kind"], (None, None, None))
        if block and not has(block, kind) and take(x, *(("allowances", "s17_1") if block == "allowances" else ("s17_3", "s17_1"))):
            put(block, kind, **values(x))
        elif x:
            left.append(f"{words} Rs {x:,.0f}")
    if perquisites and sum((net for _, net in perquisites), ZERO) <= part["s17_2"]:
        new["s17_2"] += [item for item, net in perquisites if take(net, "s17_2")]
    for block, total, name in (("s17_1", "s17_1", "amount"), ("allowances", "allowances", "received"), ("s17_3", "s17_3", "amount"), ("s17_2", "s17_2", "value")):
        if part[total]:
            before = next((i[name] for i in new[block] if i["kind"] == "unsplit"), ZERO)
            put(block, "unsplit", **{name: before + part[total]})
    if left:
        note = "Exempt on the Form 16: " + "; ".join(left)
        if not any(i["kind"] == "unsplit" for i in new["s17_1"]):
            put("s17_1", "unsplit", amount=ZERO)
        next(i for i in new["s17_1"] if i["kind"] == "unsplit")["note"] = note
    new["exempt_perqs"] += [{"kind": i["kind"], "description": i["description"], "amount": i["amount"]} for i in d["exempt_perqs"]]
    new.update(allowances_on=bool(new["allowances"]), s17_3_on=bool(new["s17_3"]), s17_2_on=bool(new["s17_2"]))
    services.save_schedule(comp, target, detail.to_json(new), source=source_mark)
    target.refresh_from_db()
    if source.document_id and not target.document_id:
        target.document_id = source.document_id
    if source.meta.get("months"):
        target.meta = {**target.meta, "months": sorted({*source.meta["months"], *(target.meta.get("months") or [])})}
    target.save()
    kept.data = form.to_json({**d, "salary": [], "exemptions": [], "exempt_perqs": [], "hra_received": ZERO, "rent_paid": ZERO, "basic": ZERO, "da": ZERO, "basic_da": ZERO, "nps_employer": ZERO,
                                  "split_a": [], "split_b": [], "split_c": [], "rents": []})
    kept.outputs = {}
    kept.save()
    if source.meta.pop("months", None):
        source.save()
    audit_event(comp, "salary", f"Form 16 of {source.parent_row.meta.get('name') or 'the employer'} moved to 'Salaries, allowances and perquisites'." + (f" To be entered by hand: {'; '.join(left)}." if left else ""))
    return target
