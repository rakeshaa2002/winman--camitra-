"""
The tasks of a quarter: the steps of the firm's template for every TAN and form, first for the preparer, then for the reviewer.

A step can have a fact: something CA Mitra sees by itself, such as "Filed". Such a step is done when the return says so, and nobody ticks it.
The rest is ticked by hand. A step that a client does not need is closed with a reason.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from django.db import transaction
from django.db.models import Count, Q

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import User
from apps.gst.periods import financial_year

from .. import fields, law, returns, rights
from ..certs import firm as certs
from ..models import DRAFT, NIL_RETURN, PAN_GIVEN, PROCESSED, QUARTERLY, READY, REJECTED, WITH_DEFAULTS, TanRegistration, TdsChallan, TdsDeduction, TdsDueDate, TdsReturn, TdsTask, TdsTaskStep
from ..rights import masked
from .dues import CERTIFICATE, Office

T, S = TdsTask, TdsTaskStep
SHOWN = 200
MOST_STEPS = 30
OPEN, LATE, DONE = "open", "late", "done"
SHOW = [(OPEN, "Open"), (LATE, "Late"), (DONE, "Done"), ("all", "All")]


# ---------------------------------------------------------------- the template

def steps(firm_id) -> list[S]:
    own = list(S.objects.filter(firm_id=firm_id))
    return own or list(S.objects.filter(firm=None))


def template(firm) -> dict:
    return {"steps": [{"name": s.name, "by": s.by, "what": s.what, "days": s.days, "fact": s.fact} for s in steps(firm.pk)], "own": S.objects.filter(firm=firm).exists(),
            "by": [{"value": k, "label": v} for k, v in S.BY], "what": [{"value": k, "label": v} for k, v in TdsDueDate.WHAT], "facts": [{"value": k, "label": v} for k, v in S.FACTS]}


@transaction.atomic
def save_template(firm, lines) -> None:
    """The whole list at once. None: back to the usual steps. Tasks that are there already stay as they are."""
    S.objects.filter(firm=firm).delete()
    if lines is None:
        return
    if not isinstance(lines, list) or not lines or not all(isinstance(x, dict) for x in lines):
        raise BusinessRuleError("Keep at least one step.")
    if len(lines) > MOST_STEPS:
        raise BusinessRuleError(f"At most {MOST_STEPS} steps.")
    names = set()
    for i, x in enumerate(lines, 1):
        name = fields.text(x.get("name"), 120, f"Step {i}")
        if not name:
            raise BusinessRuleError(f"Step {i}: write what is to be done.")
        if name.lower() in names:
            raise BusinessRuleError(f"Step {i}: \"{name}\" is in the list already.")
        names.add(name.lower())
        for key, allowed, label in (("by", S.BY, "by whom"), ("what", TdsDueDate.WHAT, "the last day"), ("fact", S.FACTS, "how it is ticked")):
            if (x.get(key) or "") not in dict(allowed):
                raise BusinessRuleError(f"Step {i}: pick {label}.")
        try:
            days = int(x.get("days") or 0)
        except (TypeError, ValueError):
            raise BusinessRuleError(f"Step {i}: the days are a whole number.") from None
        if abs(days) > 366:
            raise BusinessRuleError(f"Step {i}: at most a year from the last day.")
        S.objects.create(firm=firm, place=i, name=name, by=x["by"], what=x["what"], days=days, fact=x.get("fact") or "")


# ---------------------------------------------------------------- making them

def _quarter(fy, quarter) -> tuple[str, int]:
    if str(quarter) not in ("1", "2", "3", "4") or str(fy or "") not in {y["fy"] for y in returns.years()}:
        raise BusinessRuleError("Pick a year and a quarter.")
    return str(fy), int(quarter)


@transaction.atomic
def create(firm, given: dict) -> dict:
    """The tasks of a quarter for all TANs with a form begun or expected, or for one TAN and form. What is there already is left alone."""
    fy, quarter = _quarter(given.get("fy"), given.get("quarter"))
    period = returns.period_of(fy, quarter)
    if given.get("tan"):
        tans = TanRegistration.objects.filter(firm=firm, pk=given["tan"] if str(given["tan"]).isdigit() else 0)
        if not tans or given.get("purpose") not in dict(QUARTERLY):
            raise BusinessRuleError("Pick a TAN and a form.")
        office = Office(firm, tans)
        wanted = [(tans[0].pk, given["purpose"])]
    else:
        office = Office(firm)
        wanted = [(tan, purpose) for (tan, purpose, q), r in office.quarters(fy).items() if q == quarter and r["expected"]]
    if not wanted:
        raise BusinessRuleError(f"No return of Q{quarter} {fy} is begun or expected. Open the return of a TAN first, or pick a TAN and a form.", code="nothing")
    reviewer = None
    if given.get("reviewer"):
        reviewer = User.objects.filter(firm=firm, is_active=True, pk=given["reviewer"] if str(given["reviewer"]).isdigit() else 0).first()
        if reviewer is None or not rights.can(reviewer, "REVIEW"):
            raise BusinessRuleError("Pick a reviewer who has the right to review.")
    held = set(T.objects.filter(firm=firm, fy=fy, quarter=quarter).values_list("tan_id", "purpose", "name"))
    new, same = [], 0
    for tan, purpose in wanted:
        maker = office.tans[tan].in_charge_id
        if reviewer and maker == reviewer.pk:
            same += 1
        for s in steps_of(firm):
            day = office.last_day(s.what, purpose, period, tan)
            if (tan, purpose, s.name) in held or (day is None and s.what == CERTIFICATE):
                continue  # salary certificates are given once a year, so three quarters have no such step
            who = maker if s.by == S.PREPARER else reviewer.pk if reviewer and reviewer.pk != maker else None
            new.append(T(firm=firm, tan_id=tan, purpose=purpose, fy=fy, quarter=quarter, place=s.place, name=s.name, by=s.by, fact=s.fact, due=day - dt.timedelta(days=s.days) if day else None, who_id=who))
    T.objects.bulk_create(new, batch_size=2000)
    return {"made": len(new), "returns": len(wanted), "nobody": sum(1 for t in new if t.who_id is None), "same": same}


def steps_of(firm) -> list[S]:
    if not hasattr(firm, "_tds_steps"):
        firm._tds_steps = steps(firm.pk)
    return firm._tds_steps


# ---------------------------------------------------------------- what is done

def _facts(firm, fys: set[str], needs_certs: bool) -> dict[tuple, set[str]]:
    """{(TAN, purpose, year, quarter): the facts that hold}, for all TANs in a handful of queries."""
    out: dict = defaultdict(set)
    rets = {}
    for r in TdsReturn.objects.filter(firm=firm, fy__in=fys).exclude(status=REJECTED).order_by("number").values("id", "tan_id", "purpose", "fy", "quarter", "status", "kind", "locked"):
        rets[(r["tan_id"], r["purpose"], r["fy"], r["quarter"])] = r
    rows = TdsDeduction.objects.filter(ret__firm=firm, ret__fy__in=fys, ret__superseded=False)
    bad = ~Q(deductee__check_state="VALID") & Q(deductee__pan_state=PAN_GIVEN)
    count = {r["ret"]: r for r in rows.order_by().values("ret").annotate(n=Count("id"), loose=Count("id", filter=Q(challan=None, total__gt=0)), pans=Count("id", filter=bad))}
    unmatched = set(TdsChallan.objects.filter(firm=firm, deductions__ret__fy__in=fys).exclude(check_state="MATCHED").order_by().values_list("deductions__ret_id", flat=True).distinct())
    for key, r in rets.items():
        n, facts = count.get(r["id"]), out[key]
        nil = r["kind"] == NIL_RETURN
        if n or nil or r["locked"]:
            facts.add("ENTERED")
            if not (n and n["loose"]):
                facts.add("DEPOSITED")
            if not (n and n["pans"]) and r["id"] not in unmatched:
                facts.add("CHECKED")
        if r["status"] != DRAFT:
            facts.add("REVIEW")
        if r["status"] == READY or r["locked"]:
            facts.add("READY")
        if r["locked"]:
            facts.add("FILED")
        if r["status"] in (PROCESSED, WITH_DEFAULTS):
            facts.add("PROCESSED")
    if needs_certs:
        for fy in fys:
            left = {(x["tan_id"], x["purpose"], x["quarter"]) for x in certs.overview(firm, {"fy": fy}, None)["rows"] if x["needed"] > x["sent"]}
            for key, r in rets.items():
                if key[2] == fy and r["locked"] and (key[0], key[1], key[3]) not in left:
                    out[key].add("CERTIFIED")
    return out


def _is_done(t: T, facts: set[str]) -> bool:
    return t.state != T.OPEN or bool(t.fact and t.fact in facts)


def listed(firm, given: dict, user=None, most: int | None = SHOWN) -> dict:
    today, show = clock.today(), given.get("show") if given.get("show") in dict(SHOW) else OPEN
    found = T.objects.filter(firm=firm)
    years = sorted(set(found.order_by().values_list("fy", flat=True).distinct()) | {financial_year(today)}, reverse=True)
    if given.get("fy") in years:
        found = found.filter(fy=given["fy"])
    if str(given.get("quarter") or "") in ("1", "2", "3", "4"):
        found = found.filter(quarter=int(given["quarter"]))
    if given.get("tan"):
        found = found.filter(tan=given["tan"] if str(given["tan"]).isdigit() else 0)
    if who := str(given.get("who") or ""):
        found = found.filter(who=None if who == "none" else user.pk if who == "me" and user else who if who.isdigit() else 0)
    if text := " ".join(str(given.get("search") or "").split()):
        found = found.filter(Q(tan__client__name__icontains=text) | Q(tan__tan__iexact=text) | Q(name__icontains=text))
    tasks = list(found.select_related("tan__client", "who", "closed_by"))
    facts = _facts(firm, {t.fy for t in tasks}, any(t.fact == "CERTIFIED" for t in tasks)) if tasks else {}
    rows, count = [], {OPEN: 0, LATE: 0, DONE: 0}
    rets = {}
    for t in tasks:
        done = _is_done(t, facts.get((t.tan_id, t.purpose, t.fy, t.quarter), set()))
        late = not done and bool(t.due and t.due < today)
        count[DONE if done else OPEN] += 1
        count[LATE] += late
        if show == OPEN and done or show == LATE and not late or show == DONE and not done:
            continue
        rows.append((t, done, late))
    rows.sort(key=lambda x: (x[0].due or dt.date.max, x[0].tan.client.name.lower(), x[0].tan_id, x[0].purpose, x[0].place))
    start = int(given["from"]) if str(given.get("from") or "").isdigit() else 0
    page = rows[start:start + most] if most else rows
    for r in TdsReturn.objects.filter(tan__in={t.tan_id for t, _, _ in page}, superseded=False).order_by("number").values_list("id", "tan_id", "purpose", "fy", "quarter"):
        rets[r[1:]] = r[0]
    return {"rows": [_json(t, done, late, rets.get((t.tan_id, t.purpose, t.fy, t.quarter))) for t, done, late in page], "from": start, "total": len(rows), "count": count, "years": years,
            "show": [{"value": k, "label": v} for k, v in SHOW], "any": T.objects.filter(firm=firm).exists()}


def _json(t: T, done: bool, late: bool, ret: int | None) -> dict:
    by_itself = done and t.state == T.OPEN
    return {"id": t.pk, "name": t.name, "client_name": t.tan.client.name, "branch": t.tan.branch, "tan": masked(t.tan.tan), "tan_id": t.tan_id, "form": law.form_of_year(t.purpose, t.fy).number, "fy": t.fy, "quarter": t.quarter,
            "by": t.by, "by_label": t.get_by_display(), "who": t.who_id, "who_name": str(t.who or ""), "due": t.due, "late": late, "done": done, "state": t.state, "fact": t.fact, "fact_label": t.get_fact_display(),
            "said": "Seen in the return" if by_itself else f"{t.get_state_display()}, {t.closed_by}, {t.closed_on:%d-%m-%Y}" if t.state != T.OPEN and t.closed_on else "", "note": t.note, "ret": ret, "demo": t.tan.demo}


# ---------------------------------------------------------------- changing them

@transaction.atomic
def change(firm, given: dict, user) -> int:
    """{ids, and what is to be set: state, note, who, due}. For all of them, or for none."""
    ids = given.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        raise BusinessRuleError("Pick the tasks.")
    tasks = list(T.objects.select_for_update(of=("self",)).filter(firm=firm, pk__in=ids).select_related("tan__client"))
    if len(tasks) != len(set(ids)):
        raise BusinessRuleError("One of these tasks is not there any more.", code="gone", status_code=404)
    person = None
    if given.get("who"):
        person = User.objects.filter(firm=firm, is_active=True, pk=given["who"] if str(given["who"]).isdigit() else 0).first()
        if person is None:
            raise BusinessRuleError("Pick a person of the firm.")
    due = fields.date(given.get("due"), "Last day") if "due" in given else None
    note = fields.text(given.get("note"), 300, "Note")
    state = given.get("state")
    if state is not None and state not in dict(T.STATES):
        raise BusinessRuleError("Pick open, done or not needed.")
    if state == T.SKIPPED and not note:
        raise BusinessRuleError("Write why this is not needed.")
    for t in tasks:
        if t.by == S.REVIEWER and state is not None and not rights.can(user, "REVIEW"):
            raise BusinessRuleError(f"\"{t.name}\" is a step of the reviewer.", code="no_right", status_code=403)
        if state == T.DONE and t.fact:
            raise BusinessRuleError(f"\"{t.name}\" is ticked by itself when the return says so: {t.get_fact_display()}.", code="by_itself")
        if "who" in given:
            if person and t.by == S.REVIEWER and not rights.can(person, "REVIEW"):
                raise BusinessRuleError(f"{person} does not have the right to review.")
            t.who = person
        if "due" in given:
            t.due = due
        if state is not None:
            t.state, t.closed_by, t.closed_on = state, None if state == T.OPEN else user, None if state == T.OPEN else clock.today()
        if state is not None or "note" in given:
            t.note = note
        t.save()
    return len(tasks)
