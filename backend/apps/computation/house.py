"""House property: one form, one house (the user's sample ca-mitra-house-property-form.zip, house.js, 26-12-2026).

calc() is the sample's calc(), rule by rule, with every limit taken from the rule table. A house is a block of the sheet
(sop, letout, deemed); its figures stay in the rows of the block, where the sheet, the checks and the return file read them:
    <p>_gav        rent less unpaid rent        schedule "gav"          (by_form: the rule of this form)
    <p>_municipal  municipal tax paid
    <p>_interest   interest, loan by loan       schedule "hp_interest"  (by_form)
    <p>_arrears    old rent received
load() makes the form from them, also for a house entered before this form existed or typed on the sheet; store() puts it back.
What the form does not show for the present type of house (the rent of a house now self-occupied) is kept with the block.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Max

from apps.core.exceptions import BusinessRuleError
from apps.filing.itr_fields import STATES

from .engine import Engine, indian, own_house_interest, to_rupee
from .models import Computation, ComputationRow, ScheduleData, SheetNode
from .schedule_registry import ZERO, to_decimal
from .schedules import house_expected_rent

BLOCKS = {"self": ("sop", "sop"), "let": ("letout", "lo"), "deemed": ("deemed", "dlo")}  # type: (block, prefix of its rows)
TYPE_OF = {block: kind for kind, (block, _) in BLOCKS.items()}
TYPES = [["self", "Self-occupied"], ["let", "Let out (rented)"], ["deemed", "Deemed let out"]]
LENDERS = [["bank", "Bank or finance company"], ["other", "Other person"]]
OWNERS = [["self", "Self"], ["spouse", "Spouse"], ["minor", "Minor child"], ["other", "Other"]]
OWNER_CODE = {"self": "SE", "spouse": "SP", "minor": "MI", "other": "OT"}
LENDER_CODE = {"bank": "B", "other": "I"}
ABROAD = "99"
STATE_LIST = [*sorted((s for s in STATES if s[0] != ABROAD), key=lambda s: s[1]), *(s for s in STATES if s[0] == ABROAD)]
PAN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PIN = re.compile(r"^[1-9]\d{5}$")
LOAN = ("type", "name", "account", "date", "amount", "balance", "interest")
EMPTY = {"type": "self", "address": "", "city": "", "state": "", "pin": "", "rent": "", "expected": "", "vacant": False, "unrealised": "",
         "municipal": "", "arrears": "", "tenant": "", "tenantPan": "", "interest": "", "preInterest": "", "limit30": False, "loans": [],
         "share": "100", "owners": [], "owner": "self", "completed": ""}
IN_META = {"address": "address", "city": "city", "state": "state", "pin": "pin", "tenant": "tenant_name", "tenantPan": "tenant_pan", "completed": "acquired_on"}


def is_house(code: str) -> bool:
    return code.startswith("property_")


# ---------------------------------------------------------------- the rules
@dataclass(frozen=True)
class Limits:
    deduction_pct: Decimal     # s.24(a), s.25A
    own_cap: Decimal           # s.24(b), all self-occupied houses together; 0: not allowed in this regime
    low_cap: Decimal           # the same for an old loan, a repair loan, or a house completed late
    setoff: Decimal            # s.71(3A); 0: no set-off in this regime
    other: Decimal = ZERO      # interest already allowed on the other self-occupied house
    other_low: Decimal = ZERO  # of that, what fell under the low limit

    @classmethod
    def of(cls, engine: Engine, other=ZERO, other_low=ZERO):
        p = lambda key: engine.rules.param(engine.regime, key)
        return cls(p("hp_std_deduction_pct"), p("hp_sop_interest_cap"), p("hp_sop_interest_cap_pre1999"), p("hp_loss_setoff_limit"), other, other_low)


def rupee(x) -> int:
    """To the nearest rupee, a half upwards, as Math.round in the sample."""
    return int(to_rupee(x))


def num(v) -> int:
    try:
        return max(rupee(to_decimal(v)), 0)
    except Exception:  # not a number: nothing entered, as in the sample
        return 0


def pct(v) -> Decimal:
    try:
        return max(to_decimal(v), ZERO)
    except Exception:
        return ZERO


def text(v) -> str:
    return str(v if v is not None else "").strip()


def plain(x: Decimal) -> str:
    return f"{x.normalize():f}"


def gross_rent(f: dict) -> int:
    """s.23: the higher of actual and expected rent; the actual rent where the house stood empty for some time."""
    rent, expected = num(f["rent"]), num(f["expected"])
    if f["type"] == "self":
        return 0
    if f["type"] == "deemed":
        return expected or rent
    return rent if f["vacant"] else max(rent, expected)


def calc(f: dict, lim: Limits) -> dict:
    self_, errors, notes = f["type"] == "self", [], []
    bad, note = (lambda at, words: errors.append({"at": at, "text": words})), (lambda at, words: notes.append({"at": at, "text": words}))
    share, rent, expected = min(Decimal(100), pct(f["share"])), num(f["rent"]), num(f["expected"])
    unrealised = 0 if self_ or f["type"] == "deemed" else num(f["unrealised"])
    gross, municipal = gross_rent(f), 0 if self_ else num(f["municipal"])
    annual = gross - unrealised - municipal
    owned = rupee(annual * share / 100)
    repairs = rupee(owned * lim.deduction_pct / 100) if owned > 0 else 0

    paid = num(f["interest"]) + num(f["preInterest"])
    cap = None
    if self_:
        cap = max(ZERO, min(lim.low_cap - lim.other_low if f["limit30"] else lim.own_cap, lim.own_cap - lim.other))
    interest = (paid if cap is None else int(min(Decimal(paid), cap))) if share else 0
    arrears = num(f["arrears"])
    taxed = arrears - rupee(arrears * lim.deduction_pct / 100)
    income = owned - repairs - interest + taxed

    if not text(f["address"]):
        bad("address", "Enter the address.")
    if not text(f["city"]) or not f["state"]:
        bad("address", "Enter the city and state.")
    if f["state"] != ABROAD and not PIN.match(text(f["pin"])):
        bad("address", "Enter the 6-digit PIN code.")
    if not self_ and not gross:
        bad("rent", "Enter the rent the house could earn in a year." if f["type"] == "deemed" else "Enter the rent for the year.")
    if unrealised > gross:
        bad("unrealised", "Unpaid rent cannot be more than the rent.")
    if text(f["tenantPan"]) and not PAN.match(text(f["tenantPan"]).upper()):
        bad("rent", "Tenant PAN should look like ABCDE1234F.")
    if interest:
        loans = [x for x in f["loans"] if text(x["name"]) or num(x["interest"])]
        if not loans:
            bad("interest", "Open Loan details and add the lender. The return asks for it.")
        else:
            if any(not text(x["name"]) or not text(x["account"]) or not x["date"] or not num(x["amount"]) or text(x["balance"]) == "" for x in loans):
                bad("interest", "Loan details: fill the lender, account number, date, loan amount and balance.")
            total = sum(num(x["interest"]) for x in loans)
            if total != num(f["interest"]):
                bad("interest", f"Loan details add up to {indian(total)}, but the interest is {indian(num(f['interest']))}.")
    if not share:
        bad("share", "Share must be more than 0.")
    if share < 100:
        total = share + sum((pct(o["share"]) for o in f["owners"]), ZERO)
        if not f["owners"] or abs(total - 100) > Decimal("0.01"):
            bad("share", f"Shares add up to {plain(round(total, 2))}%. Add the other owners to make 100%.")
        if any(not text(o["name"]) or not PAN.match(text(o["pan"]).upper()) for o in f["owners"]):
            bad("share", "Enter the name and PAN of each other owner.")
    elif f["owners"]:
        bad("share", "Other owners are added, so your client's share must be below 100%.")

    if self_ and not lim.own_cap and paid:
        note("interest", "Saved, but not deducted. The new regime does not allow it for a self-occupied house.")
    elif self_ and paid > cap:
        note("interest", f"Limited to {indian(cap)}{', after your other self-occupied house' if lim.other else ''}.")
    if f["type"] == "let" and not f["vacant"] and expected > rent:
        note("rent", "Expected rent is higher, so it is used.")
    if municipal and f["type"] == "let":
        note("municipal", "Only tax paid by the owner in this year.")
    if share < 100 and paid:
        note("interest", "Enter only your client's share of the interest.")
    if income < 0:
        note("income", f"Loss: up to {indian(lim.setoff)} a year can be set off against other income." if lim.setoff
             else "Loss: cannot be set off against salary or other income in the new regime.")
    return {"gross": gross, "unrealised": unrealised, "municipal": municipal, "annual": annual, "share": plain(share), "owned": owned, "repairs": repairs,
            "paid": paid, "interest": interest, "arrears": arrears, "arrearsTaxed": taxed, "income": income, "errors": errors, "notes": notes}


def clean(raw: dict) -> dict:
    """What the browser sent, held to the boxes of the form."""
    f = {k: raw.get(k, v) for k, v in EMPTY.items()}
    if f["type"] not in BLOCKS:
        raise BusinessRuleError("Type of house: choose one from the list.")
    f = {k: bool(v) if isinstance(EMPTY[k], bool) else v if isinstance(EMPTY[k], list) else text(v)[:200] for k, v in f.items()}
    row = lambda x, keys: {k: text((x or {}).get(k))[:125] for k in keys}
    f["loans"] = [{**x, "type": x["type"] if x["type"] in LENDER_CODE else "bank"} for x in (row(x, LOAN) for x in (f["loans"] or [])[:50])]
    f["owners"] = [{**x, "pan": x["pan"].upper()} for x in (row(x, ("name", "pan", "share")) for x in (f["owners"] or [])[:50])]
    f["owner"] = f["owner"] if f["owner"] in OWNER_CODE else "self"
    f["state"] = f["state"] if any(f["state"] == code for code, _ in STATES) else ""
    f["tenantPan"] = f["tenantPan"].upper()
    return f


def limits_for(comp: Computation, row: ComputationRow, engine: Engine | None = None) -> Limits:
    if engine is None:
        engine = Engine(comp)
        engine.run()
    other = other_low = ZERO
    for block, (allowed, low) in own_house_interest(engine).items():
        if block == row.id:  # the houses above this one come first
            break
        other, other_low = other + allowed, other_low + low
    return Limits.of(engine, other, other_low)


# ---------------------------------------------------------------- the form and the rows of the block
def _shown(x) -> str:
    return "" if x in (None, "") or not to_decimal(x) else str(rupee(to_decimal(x)))


def _rows(block: ComputationRow) -> dict:
    prefix = BLOCKS[TYPE_OF[block.sheet_node.key]][1]
    return {r.sheet_node.key.removeprefix(f"{prefix}_"): r for r in block.child_rows.select_related("sheet_node")}


def _details(row: ComputationRow) -> ScheduleData | None:
    """What stands behind a figure of the sheet, unless somebody typed another figure over it."""
    sd = ScheduleData.objects.filter(row=row).first()
    return sd if sd and sd.data and to_decimal(sd.outputs.get("total")) == (row.value or ZERO) else None


def load(block: ComputationRow) -> dict:
    kept = ScheduleData.objects.filter(row=block).first()
    stored, meta = ((kept.data if kept else {}) or {}).get("house"), block.meta or {}
    f = {**clean(stored or {}), "type": TYPE_OF[block.sheet_node.key]}
    f |= {box: text(meta.get(key)) for box, key in IN_META.items()}
    f["share"] = plain(to_decimal(meta.get("share_pct") or 100))
    f["owner"] = next((k for k, code in OWNER_CODE.items() if code == meta.get("owner")), "self")
    f["owners"] = [{"name": text(o.get("name")), "pan": text(o.get("pan")), "share": plain(to_decimal(o.get("share")))} for o in meta.get("co_owners") or []]
    if f["type"] == "self":
        f["limit30"] = bool(meta.get("loan_pre_1999"))
    rows = _rows(block)

    gav = rows.get("gav")
    if gav is not None and (gav.value or ZERO) != gross_rent(f) - (num(f["unrealised"]) if f["type"] == "let" else 0):
        f |= {"rent": "", "expected": "", "unrealised": "", "vacant": False, "expected" if f["type"] == "deemed" else "rent": _shown(gav.value)}
        sd = _details(gav)
        if sd:
            items = lambda k: sum((to_decimal(i.get("amount")) for i in sd.data.get("items") or [] if i.get("kind") == k), ZERO)
            expected = house_expected_rent(items)
            if f["type"] == "let":
                f |= {"rent": _shown(items("actual_rent")), "expected": _shown(expected), "unrealised": _shown(items("unrealised_rent")), "vacant": bool(sd.data.get("vacancy"))}
    if "municipal" in rows and (rows["municipal"].value or ZERO) != num(f["municipal"]):
        f["municipal"] = _shown(rows["municipal"].value)
    if "arrears" in rows and (rows["arrears"].value or ZERO) != num(f["arrears"]):
        f["arrears"] = _shown(rows["arrears"].value)

    due = rows.get("interest")
    if due is not None and (due.value or ZERO) != num(f["interest"]) + num(f["preInterest"]):
        f |= {"interest": _shown(due.value), "preInterest": ""}
        sd = _details(due)
        if sd:
            loans = sd.data.get("loans") or []
            year = sum((to_decimal(x.get("interest")) for x in loans), ZERO)
            f |= {"interest": _shown(year), "preInterest": _shown((due.value or ZERO) - year), "completed": f["completed"] or text(sd.data.get("completed_on")),
                  "loans": [{"type": "other" if x.get("lender_kind") == "I" else "bank", "name": text(x.get("lender")), "account": text(x.get("account")), "date": text(x.get("sanctioned_on")),
                             "amount": _shown(x.get("loan")), "balance": _shown(x.get("outstanding")) or ("0" if x.get("loan") else ""), "interest": _shown(x.get("interest"))} for x in loans]}
            low = to_decimal(sd.outputs.get("low_cap"))
            if f["type"] == "self" and low and low == due.value:
                f["limit30"] = True
    return f


def opened(comp: Computation, block: ComputationRow, f: dict | None = None) -> dict:
    """The form with its working. f: as typed just now; without it, as saved."""
    from .services import why_not_for
    f = f or load(block)
    engine = Engine(comp)
    engine.run()
    lim = limits_for(comp, block, engine)
    out = calc(f, lim)
    if f["type"] == "self":
        out["errors"] = _too_many(comp, block) + out["errors"]
        if lim.own_cap and out["paid"] and not f["limit30"] and _low_by_dates(engine, f):
            out["notes"].append({"at": "interest", "text": f"By its dates this loan has the limit of {indian(lim.low_cap)}. Tick it under Loan details."})
    return {**out, "regime": comp.filing_regime or "", "cut": bool(lim.own_cap), "low_cap": indian(lim.low_cap), "deduction_pct": plain(lim.deduction_pct),
            "taxed_pct": plain(100 - lim.deduction_pct), "types": [t for t in TYPES if t[0] == f["type"] or not why_not_for(comp, BLOCKS[t[0]][0])],
            "lenders": LENDERS, "states": STATE_LIST, "owner_kinds": OWNERS}


def _low_by_dates(engine: Engine, f: dict) -> bool:
    """A loan taken before 1-4-1999, or a house completed too late after it: the tick of the form decides, this only reminds."""
    from_, within = engine.rules.param_text(engine.regime, "hp_full_cap_loans_from"), int(engine.rules.param(engine.regime, "hp_completion_years"))
    year = lambda day: int(day[:4]) - (day[5:7] < "04")
    dates = [x["date"] for x in f["loans"] if DAY.match(x["date"])]
    return any(d < from_ or DAY.match(f["completed"]) and year(f["completed"]) > year(d) + within for d in dates)


def _too_many(comp: Computation, block: ComputationRow) -> list[dict]:
    node = SheetNode.objects.get(ay=comp.ay, key="sop")
    others = ComputationRow.objects.filter(computation=comp, sheet_node=node).exclude(pk=block.pk).count()
    if node.max_instances and others >= node.max_instances:
        return [{"at": "address", "text": f"Your client already has {node.max_instances} self-occupied houses. Choose Let out or Deemed let out."}]
    return []


# ---------------------------------------------------------------- saving
def store(comp: Computation, block: ComputationRow, f: dict, source: str = "MANUAL") -> dict:
    from .services import _assert_editable, _refuse_unavailable
    _assert_editable(comp)
    out = opened(comp, block, f)
    if out["errors"]:
        n = len(out["errors"])
        raise BusinessRuleError(f"Fix {n} {'items' if n > 1 else 'item'} marked in red.")
    if TYPE_OF[block.sheet_node.key] != f["type"]:
        node = SheetNode.objects.get(ay=comp.ay, key=BLOCKS[f["type"]][0])
        _refuse_unavailable(comp, node)
        _change_type(comp, block, node)
    block.meta = {**block.meta, **{key: f[box] or None if box == "completed" else f[box] for box, key in IN_META.items()}, "share_pct": out["share"], "owner": OWNER_CODE[f["owner"]],
                  "co_owners": f["owners"], "loan_pre_1999": f["type"] == "self" and f["limit30"]}
    block.save()
    sd, _ = ScheduleData.objects.get_or_create(row=block, defaults={"computation": comp, "schedule_code": block.sheet_node.schedule_code})
    sd.schedule_code, sd.data, sd.outputs = block.sheet_node.schedule_code, {"house": f}, {}
    sd.save()

    rows, prefix = _rows(block), BLOCKS[f["type"]][1]
    if f["type"] != "self":
        _put(comp, block, rows, prefix, "gav", {"by_form": True, "deemed": f["type"] == "deemed", "vacancy": f["type"] == "let" and f["vacant"], "items": _rent_items(rows.get("gav"), f)}, out["gross"], source)
        _put(comp, block, rows, prefix, "municipal", None, num(f["municipal"]), source)
    _put(comp, block, rows, prefix, "arrears", None, num(f["arrears"]), source)
    loans = [{"kind": "acquisition", "lender": x["name"], "lender_kind": LENDER_CODE[x["type"]], "account": x["account"], "sanctioned_on": x["date"] or None, "loan": num(x["amount"]),
              "outstanding": num(x["balance"]), "interest": num(x["interest"])} for x in f["loans"]]
    _put(comp, block, rows, prefix, "interest", {"by_form": True, "loans": loans, "completed_on": f["completed"] or None, "year": num(f["interest"]), "part": num(f["preInterest"]),
                                                 "low": f["type"] == "self" and f["limit30"]}, out["paid"] or len(loans), source)
    return out


def _rent_items(row: ComputationRow | None, f: dict) -> list[dict]:
    """Municipal value, fair rent and standard rent entered earlier stay, as long as they still give the expected rent."""
    amounts = {"actual_rent": 0 if f["type"] == "deemed" and num(f["expected"]) else num(f["rent"]), "unrealised_rent": 0 if f["type"] == "deemed" else num(f["unrealised"])}
    sd, before = _details(row) if row else None, []
    if sd:
        before = [i for i in sd.data.get("items") or [] if i.get("kind") in ("municipal_value", "fair_rent", "standard_rent")]
    was = house_expected_rent(lambda k: sum((to_decimal(i["amount"]) for i in before if i["kind"] == k), ZERO))
    if not before or rupee(was) != num(f["expected"]):
        before = [{"kind": "fair_rent", "amount": num(f["expected"])}] if num(f["expected"]) else []
    return [*before, *({"kind": k, "amount": v} for k, v in amounts.items() if v)]


def _put(comp, block, rows, prefix, name, details, amount, source):
    """One row of the block. Nothing entered: the row goes, unless a document hangs on it."""
    from .services import save_schedule
    row = rows.get(name)
    if not amount:
        if row is not None and row.document_id is None:
            row.delete()
        elif row is not None:
            ScheduleData.objects.filter(row=row).delete()
            row.value = None
            row.save()
        return
    if row is None:
        node = SheetNode.objects.get(ay=comp.ay, key=f"{prefix}_{name}")
        row = ComputationRow.objects.create(computation=comp, sheet_node=node, parent_row=block, instance_no=1)
    if details is not None:
        save_schedule(comp, row, details, source)
        return
    row.value, row.source = Decimal(amount), source
    row.save()


def _change_type(comp: Computation, block: ComputationRow, node: SheetNode):
    """The same house, used in another way: the block and its rows move to the rows of the other type."""
    rows, to = _rows(block), BLOCKS[TYPE_OF[node.key]][1]
    nodes = {n.key: n for n in SheetNode.objects.filter(ay=comp.ay, key__in=[f"{to}_{name}" for name in rows], node_type="input")}
    for name, row in rows.items():
        new = nodes.get(f"{to}_{name}")
        if new is None:  # a row the other type does not have, or a computed figure typed over
            row.delete()
        else:
            row.sheet_node = new
            row.save()
    others = ComputationRow.objects.filter(computation=comp, sheet_node=node).aggregate(n=Max("instance_no"), p=Max("position"))
    block.sheet_node, block.instance_no, block.position = node, (others["n"] or 0) + 1, (others["p"] or 0) + 1
    block.save()
