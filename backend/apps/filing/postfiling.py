"""
After filing: what the department says about a return, how its figure compares with the return's, and when it is closed.

  status      every state with its date, added one after the other (FilingStatus); the screen shows the whole history
  intimation  the order u/s 143(1) or 154, or a defect notice u/s 139(9): its date, its figure and the PDF
  difference  tax or refund as the department assessed it, less tax or refund as filed. Tax is positive, a refund negative
  closing     by itself when nothing is left to do; otherwise by a person, with the route taken and the reason

The queue knows which kind of difference it found, so it offers only the routes that fit it (routes()).
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core import clock
from apps.core.ay import previous_year_end
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.practice import pipeline
from apps.taxrules.services import RuleSet, rule_set

from . import alerts, challans
from .models import ORDER_KINDS, STATES, FilingStatus, Intimation, PostFiling

ZERO = Decimal(0)
LABELS = dict(STATES)
PROCESSED = {"processed_nil", "processed_refund", "processed_demand", "refund_issued", "refund_failed", "demand_paid"}
BEFORE_PROCESSING = {"filed", "pending_verification", "verified", "under_processing"}
BY_HAND = [s for s in STATES if s[0] not in ("filed", "discarded")]

ROUTES = {
    "paid": "The demand is right and is paid", "154_CPC": "The department's error: rectification u/s 154 by CPC", "154_AO": "The department's error: rectification u/s 154 by the Assessing Officer",
    "139(5)": "Our omission: revised return u/s 139(5)", "139(8A)": "Income was under-reported: updated return u/s 139(8A)", "DISCARDED": "Discard the unverified return and file afresh",
    "139(9)": "The defect is answered on the portal", "accepted": "The department's figure is accepted", "none": "Nothing is left to do",
}
CORRECTING = {"154_CPC", "154_AO", "139(5)", "139(8A)", "DISCARDED"}  # routes that go on with a new return


def _rules(comp) -> tuple[RuleSet, str]:
    return rule_set(comp.ay, comp.assessee_status), comp.filing_regime


def _post(comp) -> PostFiling:
    try:
        return comp.post_filing
    except PostFiling.DoesNotExist:
        return PostFiling.objects.create(computation=comp)


def _years_on(day: dt.date, years: int) -> dt.date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def begin(comp):
    """Called when a return becomes filed. The return it corrects, if any, needs nothing more from then on."""
    _post(comp)
    earlier = comp.supersedes_return
    if earlier is not None and not _post(earlier).closed:
        _close(earlier, comp.filing_section if comp.filing_section in ROUTES else "none", f"Followed by the return {comp.get_filing_section_display()}.")
        earlier.alerts.filter(seen_at__isnull=True).update(seen_at=timezone.now())
    if comp.filing_section == "DISCARDED":
        _add(comp, "discarded", comp.filed_on, "system")
        _close(comp, "none", "The return was discarded.")
        return
    _add(comp, "filed", comp.filed_on, "system")


def _add(comp, state: str, on: dt.date, source: str, note: str = "") -> FilingStatus | None:
    if FilingStatus.objects.filter(computation=comp, state=state, on=on).exists():
        return None
    row = FilingStatus.objects.create(computation=comp, state=state, on=on, source=source, note=note[:300])
    pipeline.sync(comp)
    return row


def latest(comp) -> FilingStatus | None:
    return comp.filing_statuses.order_by("on", "id").last()


@transaction.atomic
def add_status(comp, state: str, on: dt.date | None, note: str = "", source: str = "manual") -> FilingStatus | None:
    _assert_filed(comp)
    if state not in dict(BY_HAND):
        raise BusinessRuleError(f"Unknown status '{state}'.")
    if on is None or on > clock.today():
        raise BusinessRuleError("Enter the date of the status. It cannot be in the future.")
    if on < comp.filed_on:
        raise BusinessRuleError(f"The return was filed on {comp.filed_on:%d-%m-%Y}; the status cannot be earlier.")
    if source == "manual" and (state in ("processed_refund", "processed_demand", "defective") or state == "processed_nil" and as_filed(comp)):
        raise BusinessRuleError("Record the intimation or notice instead: it holds the figure and the date, and the status follows from it.")
    row = _add(comp, state, on, source, note)
    if row is not None:
        _follow(comp, state, on)
    return row


def _follow(comp, state: str, on: dt.date):
    """What a new state sets off: a date to watch, or the end of the matter."""
    rules, regime = _rules(comp)
    who = f"{comp.client.name} for A.Y. {comp.ay}"
    days = lambda key: on + dt.timedelta(days=int(rules.param(regime, key)))
    if state == "pending_verification":
        by = comp.filed_on + dt.timedelta(days=int(rules.param(regime, "verify_within_days")))
        alerts.raise_alert(comp, "verify", f"The return of {who} is filed but not verified. The last day to verify it is {by:%d-%m-%Y}; after that it counts as filed late or not at all.", by)
    elif state == "verified":
        comp.alerts.filter(subject="verify", seen_at__isnull=True).update(seen_at=timezone.now())
        if hasattr(comp, "filing") and comp.filing.verified_on is None:
            comp.filing.verified_on = on
            comp.filing.save()
    elif state == "processed_demand" and figure_of(comp) is None:  # the portal says so before the order is here
        alerts.raise_alert(comp, f"demand {on}", f"CPC raised a demand on {who}. Record the intimation to see the figure and the difference.")
    elif state == "defective":
        order = comp.intimations.filter(kind="139(9)").last()
        by = order.respond_by if order is not None and order.respond_by else days("defect_reply_days")
        alerts.raise_alert(comp, f"defect {on}", f"The return of {who} is defective u/s 139(9). The last day to correct it is {by:%d-%m-%Y}; after that it is treated as never filed.", by)
    elif state == "refund_failed":
        alerts.raise_alert(comp, f"refund failed {on}", f"The refund of {who} could not be paid into the bank account. Check the account on the portal and ask for the refund again.")
    elif state == "invalid":
        alerts.raise_alert(comp, f"invalid {on}", f"The return of {who} is treated as invalid: it counts as not filed.")
    settle(comp)


def _assert_filed(comp):
    if comp.status != "filed" or comp.filing_section == "DISCARDED":
        raise BusinessRuleError("This is for a filed return.")


# ---------------------------------------------------------------- the department's figure against ours
def as_filed(comp) -> Decimal | None:
    """Tax payable (positive) or refund (negative) of the return, as it was frozen at filing."""
    value = (comp.snapshot_totals or {}).get("totals", {}).get("balance_payable")
    return None if value is None else Decimal(value)


def figure_of(comp) -> Intimation | None:
    """The order that counts now: the last one with a figure."""
    return comp.intimations.exclude(kind="139(9)").order_by("dated", "id").last()


def difference(comp) -> dict:
    """kind: "" no order yet, "same", "demand", "refund_reduced", "refund_increased"."""
    ours, order = as_filed(comp), figure_of(comp)
    if order is None:
        return {"filed": ours, "assessed": None, "difference": None, "kind": ""}
    gap = order.amount - (ours or ZERO)
    kind = "demand" if order.amount > 0 else "same" if gap == 0 else "refund_reduced" if gap > 0 else "refund_increased"
    return {"filed": ours, "assessed": order.amount, "difference": gap, "kind": kind}


@transaction.atomic
def record_intimation(comp, data: dict, file=None) -> Intimation:
    from apps.computation import services
    from apps.documents.services import upload_document
    _assert_filed(comp)
    kind = data.get("kind") or "143(1)"
    if kind not in dict(ORDER_KINDS):
        raise BusinessRuleError(f"Unknown order '{kind}'.")
    dated = services.parse_date(data.get("dated"), "Date of the order")
    if dated is None or dated > clock.today() or dated < comp.filed_on:
        raise BusinessRuleError(f"Enter the date of the order: between the filing on {comp.filed_on:%d-%m-%Y} and today.")
    result, amount = data.get("result") or "nil", services.parse_amount(data.get("amount")) or ZERO
    if kind != "139(9)":
        if result not in ("nil", "refund", "demand"):
            raise BusinessRuleError("Say whether the order shows a demand, a refund or neither.")
        if (result == "nil") != (amount == 0) or amount < 0:
            raise BusinessRuleError("Enter the amount of the demand or refund, without a sign; nothing if there is neither.")
    keys = dict(challans.COMPONENTS)
    parts = {k: str(a) for k, v in (data.get("parts") or {}).items() if k in keys and (a := services.parse_amount(v))}
    if parts and result == "demand" and sum(map(Decimal, parts.values())) != amount:
        raise BusinessRuleError("The breakup of the demand does not add up to its amount.")
    rules, regime = _rules(comp)
    respond_by = services.parse_date(data.get("respond_by"), "Date to answer by")
    if kind == "139(9)" and respond_by is None:
        respond_by = dated + dt.timedelta(days=int(rules.param(regime, "defect_reply_days")))
    document = upload_document(comp.firm, comp.client, comp.ay, "INTIMATION", file) if file is not None else None
    order = Intimation.objects.create(
        computation=comp, kind=kind, dated=dated, reference=str(data.get("reference") or "").strip()[:60], demand_reference=str(data.get("demand_reference") or "").strip()[:40],
        amount={"demand": amount, "refund": -amount}.get(result, ZERO) if kind != "139(9)" else ZERO, parts=parts if result == "demand" else {}, document=document, respond_by=respond_by,
        note=str(data.get("note") or "").strip()[:300])
    post = _post(comp)
    if post.closed:  # an order that comes later opens the matter again
        _reopen(post)
    state = "defective" if kind == "139(9)" else {"demand": "processed_demand", "refund": "processed_refund"}.get(result, "processed_nil")
    _add(comp, state, dated, "manual", f"{order.get_kind_display()} {order.reference}".strip())
    if kind != "139(9)":
        _tell(comp, order)
    _follow(comp, state, dated)
    return order


def _tell(comp, order: Intimation):
    """The alert with the figure, where the order is not what the return said."""
    d, rupees = difference(comp), lambda v: _indian(abs(v))
    who = f"{comp.client.name} for A.Y. {comp.ay}"
    by = "The Assessing Officer" if order.kind == "154" else "CPC"
    if d["kind"] == "demand":
        alerts.raise_alert(comp, f"demand {order.pk}", f"{by} raised a demand of Rs {rupees(order.amount)} on {who}.")
    elif d["kind"] == "refund_reduced":
        alerts.raise_alert(comp, f"refund {order.pk}", f"{by} allowed a refund of Rs {rupees(order.amount)} to {who}; the return claimed Rs {rupees(d['filed'])}, which is Rs {rupees(d['difference'])} more.")


def _indian(v) -> str:
    from apps.computation.engine import indian
    return indian(v)


# ---------------------------------------------------------------- closing
def routes(comp, today: dt.date | None = None) -> list[dict]:
    """The ways to go on that fit what was found, the likeliest first, each with its time limit."""
    today = today or clock.today()
    last, d, order = latest(comp), difference(comp), figure_of(comp)
    rules, regime = _rules(comp)
    ends = {}
    if order is not None:
        end_of_year = previous_year_end(comp.ay)
        while end_of_year < order.dated:
            end_of_year = _years_on(end_of_year, 1)
        ends |= dict.fromkeys(("154_CPC", "154_AO"), _years_on(end_of_year, int(rules.param(regime, "rectification_years"))))  # s.154(7)
    ay_end = _years_on(previous_year_end(comp.ay), 1)
    ends["139(8A)"] = _years_on(ay_end, int(rules.param(regime, "updated_return_months")) // 12)
    state = last.state if last else "filed"
    if state == "defective":
        found = ["139(9)", "139(5)"]
    elif state == "invalid":
        found = ["DISCARDED"]
    elif state == "demand_paid":
        found = ["paid", "154_CPC", "154_AO"]
    elif d["kind"] == "demand" or state == "processed_demand":
        found = ["154_CPC", "154_AO", "paid", "139(8A)"]
    elif d["kind"] == "refund_reduced":
        found = ["154_CPC", "154_AO", "accepted"]
    elif d["kind"] == "refund_increased":
        found = ["accepted"]
    elif state in ("filed", "pending_verification"):
        found = ["DISCARDED", "139(5)"] if comp.filing_section in ("139(1)", "139(4)", "139(5)") else ["139(5)"]
    elif state in BEFORE_PROCESSING:
        found = ["139(5)"]
    else:
        found = ["none"]
    return [{"code": r, "label": ROUTES[r], "until": ends[r].isoformat() if r in ends else None, "over": r in ends and ends[r] < today, "starts_return": r in CORRECTING} for r in found]


def settle(comp):
    """A return processed with no demand and no refund, as it was filed, closes itself. Everything else is closed by a person."""
    post, last, d = _post(comp), latest(comp), difference(comp)
    if not post.closed and last is not None and last.state == "processed_nil" and (d["kind"] == "same" or d["kind"] == "" and not d["filed"]):
        _close(comp, "none", "Processed as filed, with no demand and no refund.")


def _close(comp, route: str, reason: str, user=None):
    post = _post(comp)
    post.closed, post.by_itself, post.route, post.reason, post.closed_by, post.closed_at = True, user is None, route, reason, user, timezone.now()
    post.save()
    pipeline.sync(comp)


def _reopen(post: PostFiling):
    post.closed, post.by_itself, post.route, post.reason, post.closed_by, post.closed_at = False, False, "", "", None, None
    post.save()
    pipeline.sync(post.computation)


@transaction.atomic
def close(comp, route: str, reason: str, user, start_return: bool = False):
    """Closed by a person: the route and the reason stay with the return. Returns the correction, if one was started."""
    from apps.computation import services
    _assert_filed(comp)
    reason = str(reason or "").strip()
    if not reason:
        raise BusinessRuleError("Give the reason. It is what explains this return later.")
    if route not in [r["code"] for r in routes(comp)]:
        raise BusinessRuleError(f"'{ROUTES.get(route, route)}' does not fit what was found on this return.")
    new = services.create_next_return(comp, route, user) if start_return and route in CORRECTING else None
    _close(comp, route, reason, user)
    comp.alerts.filter(seen_at__isnull=True).update(seen_at=timezone.now(), seen_by=user)
    audit_event(comp, "close", f"{ROUTES[route]}. {reason}")
    return new


def reopen(comp, user):
    post = _post(comp)
    if not post.closed:
        raise BusinessRuleError("This return is not closed.")
    audit_event(comp, "reopen", f"Opened again. It was closed with: {post.reason}")
    _reopen(post)


def demand_paid(challan, user=None):
    order, comp = challan.demand, challan.computation
    left = challans.demand_left(order)
    audit_event(comp, "challan", f"Paid {challan.paid_amount:,.0f} on {challan.deposited_on:%d-%m-%Y} against the demand of {order.amount:,.0f}; left {max(left, ZERO):,.0f}")
    if left <= 0:
        _add(comp, "demand_paid", challan.deposited_on, "system", f"BSR {challan.bsr_code}, serial {challan.serial_no}")
        comp.alerts.filter(subject=f"demand {order.pk}", seen_at__isnull=True).update(seen_at=timezone.now(), seen_by=user)


def set_remarks(comp, text: str):
    _assert_filed(comp)
    post = _post(comp)
    post.remarks = str(text or "").strip()[:300]
    post.save()


# ---------------------------------------------------------------- asking the portal
def poll() -> dict:
    """Asks the portal for the status of every filed return that is still open. Run on a schedule (manage.py poll_filings)."""
    from apps.portal import services as portal
    from apps.portal.connector import connector
    done = {"checked": 0, "new": 0, "failed": 0, "connected": connector() is not None}
    if not done["connected"]:
        return done
    for post in PostFiling.objects.filter(closed=False).select_related("computation__client__firm"):
        comp = post.computation
        done["checked"] += 1
        try:
            for state, on, note in portal.filing_statuses(comp.client, comp.ay, comp.ack_no):
                done["new"] += add_status(comp, state, on, note, source="portal") is not None
        except BusinessRuleError:
            done["failed"] += 1
    return done


# ---------------------------------------------------------------- what the screens show
def row(comp) -> dict:
    """One line of the queue."""
    last, d, order, post = latest(comp), difference(comp), figure_of(comp), _post(comp)
    text = lambda v: None if v is None else str(v)
    document = next((o.document for o in comp.intimations.order_by("-dated", "-id") if o.document_id), None)
    return {
        "computation_id": comp.id, "name": comp.client.name, "pan": comp.client.pan, "ay": comp.ay, "filing_section": comp.filing_section, "filed_on": comp.filed_on.isoformat() if comp.filed_on else None, "ack_no": comp.ack_no,
        "state": last.state if last else "", "state_label": LABELS[last.state] if last else "Filed", "state_on": last.on.isoformat() if last else None, "days": (clock.today() - last.on).days if last else None,
        "filed": text(d["filed"]), "assessed": text(d["assessed"]), "difference": text(d["difference"]), "kind": d["kind"], "is_difference": is_difference(d, last),
        "intimation": {"document_id": document.id, "name": document.original_name} if document else None, "intimation_on": order.dated.isoformat() if order else None,
        "closed": post.closed, "by_itself": post.by_itself, "route": post.route, "route_label": ROUTES.get(post.route, ""), "reason": post.reason,
        "closed_by": post.closed_by.username if post.closed_by_id else None, "remarks": post.remarks,
    }


def is_difference(d: dict, last) -> bool:
    return d["kind"] in ("demand", "refund_reduced", "refund_increased") or last is not None and last.state in ("defective", "refund_failed", "invalid", "processed_demand")


def queue(firm, show: str = "all", ay: str = "", state: str = "") -> dict:
    """show: all | open | difference | demand | refund_increased | refund_reduced."""
    from apps.computation.models import Computation
    qs = (Computation.objects.filter(firm=firm, status="filed").exclude(filing_section="DISCARDED").select_related("client", "post_filing__closed_by")
          .prefetch_related("filing_statuses", "intimations__document").order_by("client__name", "ay", "id"))
    rows = [row(c) for c in qs]
    years = sorted({r["ay"] for r in rows}, reverse=True)
    if ay:
        rows = [r for r in rows if r["ay"] == ay]
    tests = {"all": lambda r: True, "open": lambda r: not r["closed"], "difference": lambda r: r["is_difference"], "demand": lambda r: r["kind"] == "demand",
             "refund_increased": lambda r: r["kind"] == "refund_increased", "refund_reduced": lambda r: r["kind"] == "refund_reduced"}
    if show not in tests:
        raise BusinessRuleError(f"Unknown filter '{show}'.")
    return {"rows": [r for r in rows if tests[show](r)], "counts": {k: sum(map(t, rows)) for k, t in tests.items()}, "years": years, "states": STATES}


def detail(comp) -> dict:
    """Everything after filing of one return: the history, the orders, the routes and the challans of its demands."""
    orders = [{"id": o.id, "kind": o.kind, "kind_label": o.get_kind_display(), "dated": o.dated.isoformat(), "reference": o.reference, "demand_reference": o.demand_reference, "amount": str(o.amount), "parts": o.parts,
               "respond_by": o.respond_by.isoformat() if o.respond_by else None, "note": o.note, "document": {"id": o.document_id, "name": o.document.original_name} if o.document_id else None,
               "left": str(max(challans.demand_left(o), ZERO)) if o.amount > 0 else None} for o in comp.intimations.select_related("document")]
    return {**row(comp), "history": [{"state": s.state, "label": LABELS[s.state], "on": s.on.isoformat(), "source": s.get_source_display(), "note": s.note} for s in comp.filing_statuses.order_by("on", "id")],
            "orders": orders, "routes": routes(comp), "states": [{"code": c, "label": label} for c, label in BY_HAND], "order_kinds": [{"code": c, "label": label} for c, label in ORDER_KINDS],
            "components": [{"key": k, "label": label} for k, label in challans.COMPONENTS]}
