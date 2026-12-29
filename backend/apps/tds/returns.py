"""The return of one form for one quarter of one TAN: opened, listed, and what stands above every one of its screens."""
from __future__ import annotations

from decimal import Decimal

from django.db.models import Count, Q, Sum

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.gst.periods import QUARTER, Period, financial_year, month_start, start_of

from . import challans, fields, law
from .models import CORRECTION, NEW_LAW, NIL_RETURN, QUARTERLY, REGULAR, SALARY, TanRegistration, TdsDeduction, TdsDueDate, TdsReturn, locked_error
from .rights import masked, of

ZERO = Decimal(0)
YEARS_BACK = 7  # how many earlier years the list of years offers; older ones that have a return are added


def period_of(fy: str, quarter: int) -> Period:
    return Period.containing(QUARTER, month_start(start_of(fy), (quarter - 1) * 3))


def government(tan: TanRegistration) -> bool:
    return law.code_name("DEDUCTOR", NEW_LAW, tan.deductor_type).lower().endswith("government")


def due_date(ret_or_tan, purpose: str = "", fy: str = "", quarter: int = 0):
    ret = ret_or_tan
    tan = ret.tan if isinstance(ret, TdsReturn) else ret
    purpose, fy, quarter = (ret.purpose, ret.fy, ret.quarter) if isinstance(ret, TdsReturn) else (purpose, fy, quarter)
    return law.due(tan.firm_id, TdsDueDate.STATEMENT, purpose, period_of(fy, quarter), government(tan))


# ---------------------------------------------------------------- a TAN

def add_tan(client: Client, data: dict) -> TanRegistration:
    number = fields.tan(data.get("tan"))
    if TanRegistration.objects.filter(firm=client.firm, tan=number).exists():
        raise BusinessRuleError("This TAN is entered already.", code="twice", status_code=409)
    return change_tan(TanRegistration(firm=client.firm, client=client, tan=number), data)


def change_tan(tan: TanRegistration, data: dict) -> TanRegistration:
    if "branch" in data:
        tan.branch = fields.text(data["branch"], 75, "Branch or division")
    if "deductor_type" in data:
        code = str(data["deductor_type"] or "")
        if code and not law.code_name("DEDUCTOR", NEW_LAW, code):
            raise BusinessRuleError("Deductor type: pick one from the list.")
        tan.deductor_type = code
    for f, label in (("valid_from", "TAN from"), ("valid_to", "TAN until")):
        if f in data:
            setattr(tan, f, fields.date(data[f], label))
    if tan.valid_from and tan.valid_to and tan.valid_to < tan.valid_from:
        raise BusinessRuleError("TAN until: this is before its first day.")
    if "in_charge" in data:
        tan.in_charge = tan.firm.users.filter(pk=data["in_charge"]).first() if data["in_charge"] else None
    tan.save()
    return tan


def remove_tan(tan: TanRegistration):
    if tan.challans.exists() or TdsReturn.objects.filter(Q(deductions__isnull=False) | Q(locked=True), tan=tan).exists():
        raise BusinessRuleError("This TAN has challans or deductions, so it stays. Enter its last day instead.", code="in_use", status_code=409)
    tan.returns.all().delete()
    tan.delete()


def tan_json(t: TanRegistration) -> dict:
    return {"id": t.id, "tan": masked(t.tan), "client": t.client_id, "client_name": t.client.name, "branch": t.branch, "deductor_type": t.deductor_type, "deductor_type_label": law.code_name("DEDUCTOR", NEW_LAW, t.deductor_type),
            "valid_from": t.valid_from, "valid_to": t.valid_to, "in_charge": t.in_charge_id, "in_charge_name": str(t.in_charge or ""), "demo": t.demo}


def years(tan: TanRegistration | None = None) -> list[dict]:
    """With what this Act calls a year: Financial Year 2025-26, Tax Year 2026-27."""
    this = start_of(financial_year(clock.today()))
    offered = {financial_year(month_start(this, -12 * n)) for n in range(YEARS_BACK + 1)}
    if tan:
        offered |= set(tan.returns.values_list("fy", flat=True))
    return [{"fy": fy, "label": f"{law.of_year(fy).words['year']} {fy}", "law": law.of_year(fy).code} for fy in sorted(offered, reverse=True)]


# ---------------------------------------------------------------- a return

def latest(tan: TanRegistration, purpose: str, fy: str, quarter: int) -> TdsReturn | None:
    return tan.returns.filter(purpose=purpose, fy=fy, quarter=quarter).order_by("-number").first()


def open_(tan: TanRegistration, purpose: str, fy: str, quarter) -> TdsReturn:
    """The one that counts now; the first time it is made."""
    if purpose not in dict(QUARTERLY):
        raise BusinessRuleError("Pick a form.")
    if str(quarter) not in ("1", "2", "3", "4"):
        raise BusinessRuleError("Pick a quarter.")
    try:
        act = law.of_year(fy)
    except (ValueError, IndexError):
        raise BusinessRuleError("Pick a year.") from None
    if financial_year(start_of(fy)) != fy or start_of(fy) > clock.today():
        raise BusinessRuleError("Pick a year that has begun.")
    found = latest(tan, purpose, fy, int(quarter))
    return found or TdsReturn.objects.create(firm=tan.firm, tan=tan, purpose=purpose, fy=fy, quarter=int(quarter), law=act.code)


def regular(ret: TdsReturn) -> TdsReturn | None:
    """The regular return of the quarter that the department took: its token number goes with every correction."""
    return ret.tan.returns.filter(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter, kind=REGULAR).exclude(status="REJECTED").order_by("-number").first()


def called(ret: TdsReturn, chain=None) -> str:
    """Regular, Regular 2 (filed again after it was rejected), Correction 1 ..."""
    if ret.kind == NIL_RETURN:
        return "Nil"
    if not ret.number:
        return "Regular"
    chain = chain if chain is not None else ret.tan.returns.filter(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter, number__lte=ret.number)
    n = sum(1 for r in chain if r.kind == ret.kind and r.number <= ret.number)
    return f"{'Correction' if ret.kind == CORRECTION else 'Regular'} {n}" if ret.kind == CORRECTION or n > 1 else "Regular"


def of_year(tan: TanRegistration, fy: str) -> dict:
    """Form by quarter: where each return stands."""
    rows = {}
    for r in tan.returns.filter(fy=fy).annotate(n=Count("deductions"), tax=Sum("deductions__total")).order_by("number"):
        rows[(r.purpose, r.quarter)] = r
    out = []
    for purpose, _ in QUARTERLY:
        form = law.form_of_year(purpose, fy)
        cells = []
        for q in range(1, 5):
            r = rows.get((purpose, q))
            nil = bool(r and r.kind == NIL_RETURN)
            begun = bool(r and (r.n or r.status != "DRAFT" or r.number or nil))
            cells.append({"quarter": q, "period": period_of(fy, q).label, "return": r.id if r else None, "status": r.status if begun else "", "status_label": ("Declared nil" if nil else r.get_status_display()) if begun else "", "kind": r.kind if r else "", "number": r.number if r else 0,
                          "rows": r.n if r else 0, "tax": (r.tax or ZERO) if r else ZERO, "due_date": due_date(tan, purpose, fy, q), "begun_yet": period_of(fy, q).start <= clock.today()})
        out.append({"purpose": purpose, "form": form.number, "earlier": law.earlier_number(form), "title": form.title, "quarters": cells})
    return {"fy": fy, "forms": out}


def next_of(ret: TdsReturn, kind: str, previous: TdsReturn | None = None) -> tuple[TdsReturn, dict[int, int]]:
    """A later return of the same quarter, with the rows of this one: (the return, number of a row there -> number of its copy here)."""
    last = latest(ret.tan, ret.purpose, ret.fy, ret.quarter)
    if not ret.locked:
        raise BusinessRuleError("This return is not filed. Change it as it is.", status_code=409)
    if last.pk != ret.pk:
        raise BusinessRuleError(f"There is a later return of this quarter: {called(last)}. Go on from there.", code="later", status_code=409)
    new = TdsReturn.objects.create(firm=ret.firm, tan=ret.tan, purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter, law=ret.law, number=ret.number + 1, kind=kind, previous=previous or ret, answers=ret.answers)
    ret.superseded = True  # from now on the new one counts, also for what is left of a challan
    ret.save()
    rows = list(ret.deductions.order_by("position", "id"))
    copies = []
    for r in rows:
        held = {f.attname: getattr(r, f.attname) for f in r._meta.concrete_fields if not f.primary_key and f.name not in ("ret", "origin", "created_at", "updated_at", "created_by", "updated_by")}
        copies.append(TdsDeduction(ret=new, origin_id=(r.origin_id if kind == ret.kind else r.pk), **held))
    TdsDeduction.add_together(copies)
    return new, {r.pk: c.pk for r, c in zip(rows, copies, strict=True)}


def declare_nil(ret: TdsReturn, reason: str, note: str = "") -> TdsReturn:
    """Nothing was deducted in the quarter, so no return is filed. The department wants to hear of it in a declaration on TRACES; here it is on record why."""
    if ret.locked:
        raise locked_error()
    if ret.kind == CORRECTION:
        raise BusinessRuleError("A correction cannot be declared nil.")
    if ret.deductions.exists() or (ret.purpose == SALARY and ret.quarter == 4 and ret.tan.salaries.filter(fy=ret.fy).exists()):
        raise BusinessRuleError("There are deductions or salaries in this return. A quarter can be declared nil only when there are none.", code="not_nil", status_code=409)
    name = law.code_name("NIL", ret.law, reason)
    if not name:
        raise BusinessRuleError("Pick a reason.")
    ret.kind, ret.nil_reason = NIL_RETURN, f"{name}{'. ' + note if (note := fields.text(note, 180, 'Note')) else ''}"
    ret.save()
    return ret


def not_nil(ret: TdsReturn) -> TdsReturn:
    if ret.locked:
        raise locked_error()
    if ret.kind == NIL_RETURN:
        ret.kind, ret.nil_reason = REGULAR, ""
        ret.save()
    return ret


def header(ret: TdsReturn, user) -> dict:
    tan, words, form, period = ret.tan, law.words(ret.fy, ret.purpose), law.form_of_year(ret.purpose, ret.fy), period_of(ret.fy, ret.quarter)
    due = due_date(ret)
    sums = ret.deductions.aggregate(n=Count("id"), amount=Sum("amount"), tax=Sum("total"), loose=Count("id", filter=Q(challan=None, total__gt=0)))
    held = list(challans.of_return(ret))
    spent = challans.used([c.pk for c in held])
    deposited = sum((c.tax_paid for c in held), ZERO)
    used_here = {r["challan"]: r["s"] for r in ret.deductions.exclude(challan=None).order_by().values("challan").annotate(s=Sum("total"))}
    line = list(tan.returns.filter(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter).order_by("number"))
    chain = [{"id": r.id, "number": r.number, "label": called(r, line), "status": r.status, "status_label": r.get_status_display(), "locked": r.locked} for r in line]
    return {"id": ret.id, "tan_id": tan.id, "tan": masked(tan.tan), "demo": tan.demo, "client": tan.client_id, "client_name": tan.client.name, "branch": tan.branch, "deductor_type": tan.deductor_type,
            "purpose": ret.purpose, "fy": ret.fy, "quarter": ret.quarter, "law": ret.law, "form": form.number, "earlier": law.earlier_number(form), "title": form.title, "certificate": form.certificate, "words": words, "act": law.get(ret.law).name,
            "period": {"start": period.start, "end": period.end, "label": period.label}, "number": ret.number, "kind": ret.kind, "nil": ret.kind == NIL_RETURN, "nil_reason": ret.nil_reason, "status": ret.status, "status_label": "Declared nil" if ret.kind == NIL_RETURN else ret.get_status_display(), "locked": ret.locked,
            "due_date": due, "late": bool(due and not ret.locked and due < clock.today()), "salary": ret.purpose == SALARY and ret.quarter == 4, "chain": chain,
            "totals": {"rows": sums["n"], "amount": sums["amount"] or ZERO, "tax": sums["tax"] or ZERO, "no_challan": sums["loose"], "challans": len(held), "deposited": deposited, "used": sum(spent.values(), ZERO),
                       "used_here": sum(used_here.values(), ZERO), "balance": deposited - sum(spent.values(), ZERO)},
            "tans": [{"id": t.id, "label": f"{masked(t.tan)}{', ' + t.branch if t.branch else ''}"} for t in tan.client.tans.order_by("id")], "years": years(tan),
            "forms": [{"purpose": p, "form": f.number, "earlier": law.earlier_number(f), "title": f.title} for p, f in ((p, law.form_of_year(p, ret.fy)) for p, _ in QUARTERLY)], "can": of(user)}
