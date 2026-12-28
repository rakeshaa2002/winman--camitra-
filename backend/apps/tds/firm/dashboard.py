"""The TDS work of the firm on one page: one line for each TAN, for one year, with what is due next and what is wrong."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Q, Sum

from apps.core import clock
from apps.gst.paper import AMOUNT, COUNT, DATE, TEXT, Paper, Table
from apps.gst.periods import financial_year

from .. import law
from ..demo import named, stamp
from ..models import FILED, PAN_GIVEN, PAN_INVALID, STATUSES, UNCHECKED, WITH_DEFAULTS, TdsChallan, TdsDeduction, TdsDefault, TdsReturn
from ..rights import masked
from .dues import NOT_BEGUN, Due, Office

ZERO = Decimal(0)
MATCHED, BAD_PAN = "MATCHED", ("INVALID", "INOPERATIVE", "NAME_DIFFERS")
SHOWN = 200
LABELS = {**dict(STATUSES), NOT_BEGUN: "Not begun"}
SHOW = [("deposit", "With tax to deposit"), ("return", "With a return to file"), ("late", "Something is late"), ("challans", "With challans not matched"), ("pans", "With PANs to correct"), ("defaults", "With defaults"),
        ("certificates", "With certificates to give")]


def years(firm) -> list[str]:
    """The years with work in them, and the present one."""
    return sorted({financial_year(clock.today()), *TdsReturn.objects.filter(firm=firm).order_by().values_list("fy", flat=True).distinct()}, reverse=True)


def _next(dues: list[Due], today) -> dict | None:
    """The first of them by its last day. Those without a day come last."""
    if not dues:
        return None
    first = min(dues, key=lambda d: (d.day is None, d.day or today, d.fy, d.quarter))
    return {"day": first.day, "late": any(d.late(today) for d in dues), "form": first.form, "period": first.period, "amount": sum((d.amount for d in dues), ZERO), "count": sum(d.count for d in dues), "number": len(dues),
            "link": first.link, "begun": first.begun}


def _by_tan(dues: list[Due]) -> dict[int, list[Due]]:
    out: dict = defaultdict(list)
    for d in dues:
        out[d.tan].append(d)
    return out


def overview(firm, given: dict, most: int | None = SHOWN) -> dict:
    office, today = Office(firm), clock.today()
    fy = given.get("fy") if given.get("fy") in years(firm) else financial_year(today)
    deposits, statements, certs = (_by_tan(x) for x in (office.deposits(), office.statements(), office.certificates()))
    of = {"tan__firm": firm, "fy": fy}
    checks: dict = defaultdict(dict)
    for r in TdsChallan.objects.filter(**of).exclude(check_state=MATCHED).order_by().values("tan", "check_state").annotate(n=Count("id")):
        checks[r["tan"]][r["check_state"]] = r["n"]
    bad = Q(deductee__pan_state=PAN_INVALID) | Q(deductee__pan_state=PAN_GIVEN, deductee__check_state__in=BAD_PAN)
    pans = {r["ret__tan"]: r["n"] for r in TdsDeduction.objects.filter(bad, ret__tan__firm=firm, ret__fy=fy, ret__superseded=False).order_by().values("ret__tan").annotate(n=Count("deductee", distinct=True))}
    defaults = {r["ret__tan"]: r for r in TdsDefault.objects.filter(ret__tan__firm=firm, ret__fy=fy, settled="").order_by().values("ret__tan").annotate(n=Count("id"), amount=Sum("amount"))}
    told = {r["tan"]: r["n"] for r in TdsReturn.objects.filter(**of, status=WITH_DEFAULTS, superseded=False).order_by().values("tan").annotate(n=Count("id"))}
    quarters: dict = defaultdict(lambda: {1: [], 2: [], 3: [], 4: []})
    for (tan, purpose, quarter), r in sorted(office.quarters(fy).items(), key=lambda x: (x[0][0], x[0][1])):
        if r["expected"]:
            quarters[tan][quarter].append({"id": r["id"], "form": law.form_of_year(purpose, fy).number, "purpose": purpose, "status": r["status"], "label": LABELS[r["status"]], "late": r["late"], "due": r["due"], "filed": bool(r["locked"])})
    text, who, show, rows = " ".join(str(given.get("search") or "").lower().split()), str(given.get("who") or ""), given.get("show") or "", []
    for t in office.tans.values():
        if text and text not in f"{t.client.name} {t.branch}".lower() and text.upper() != t.tan:
            continue
        if who and str(t.in_charge_id or "none") != who:
            continue
        state = checks[t.pk]
        wrong = sum(n for k, n in state.items() if k != UNCHECKED)
        d = defaults.get(t.pk)
        row = {"id": t.pk, "client_name": t.client.name, "branch": t.branch, "tan": masked(t.tan), "in_charge": t.in_charge_id, "in_charge_name": str(t.in_charge or ""), "demo": t.demo,
               "deposit": _next(deposits.get(t.pk, []), today), "statement": _next(statements.get(t.pk, []), today), "quarters": [quarters[t.pk][q] for q in (1, 2, 3, 4)],
               "challans": {"wrong": wrong, "unchecked": state.get(UNCHECKED, 0)}, "pans": pans.get(t.pk, 0), "defaults": {"count": d["n"] if d else 0, "amount": d["amount"] if d else ZERO, "returns": told.get(t.pk, 0)},
               "certificates": _next(certs.get(t.pk, []), today)}
        row["late"] = any(row[k] and row[k]["late"] for k in ("deposit", "statement", "certificates"))
        has = {"deposit": row["deposit"], "return": row["statement"], "late": row["late"], "challans": wrong or row["challans"]["unchecked"], "pans": row["pans"], "defaults": row["defaults"]["count"] or row["defaults"]["returns"],
               "certificates": row["certificates"]}
        if show in has and not has[show]:
            continue
        rows.append(row)
    far = clock.today().max
    rows.sort(key=lambda r: (min([x["day"] or far for x in (r["deposit"], r["statement"], r["certificates"]) if x], default=far), r["client_name"].lower(), r["id"]))
    start = int(given["from"]) if str(given.get("from") or "").isdigit() else 0
    total = {"deposit": sum((r["deposit"]["amount"] for r in rows if r["deposit"]), ZERO), "statement": sum(r["statement"]["number"] for r in rows if r["statement"]), "late": sum(1 for r in rows if r["late"]),
             "challans": sum(r["challans"]["wrong"] + r["challans"]["unchecked"] for r in rows), "pans": sum(r["pans"] for r in rows), "defaults": sum((r["defaults"]["amount"] for r in rows), ZERO),
             "certificates": sum(r["certificates"]["count"] for r in rows if r["certificates"])}
    return {"rows": rows[start:start + most] if most else rows, "from": start, "total": len(rows), "all": len(office.tans), "sum": total, "fy": fy, "years": years(firm), "show": [{"value": k, "label": v} for k, v in SHOW]}


def _cell(forms: list[dict]) -> str:
    return "; ".join(f"{x['form']}: {x['label']}{', late' if x['late'] else ''}" for x in forms)


def paper(firm, given: dict) -> Paper:
    got = overview(firm, given, None)
    t = Table("TDS and TCS work", [("Client", TEXT), ("TAN", TEXT), ("In charge", TEXT), ("Tax to deposit", AMOUNT), ("Last day", DATE), ("Return to file", TEXT), ("Last day ", DATE), ("Q1", TEXT), ("Q2", TEXT), ("Q3", TEXT), ("Q4", TEXT),
                                   ("Challans not matched", COUNT), ("Not checked", COUNT), ("PANs to correct", COUNT), ("Defaults", AMOUNT), ("Certificates to give", COUNT)])
    for r in got["rows"]:
        dep, ret, cert = r["deposit"], r["statement"], r["certificates"]
        t.add(named(r["client_name"] + (f", {r['branch']}" if r["branch"] else ""), r["demo"]), r["tan"], r["in_charge_name"], dep["amount"] if dep else ZERO, dep["day"] if dep else None,
              f"Form {ret['form']}, {ret['period']}" + (f" and {ret['number'] - 1} more" if ret["number"] > 1 else "") if ret else "", ret["day"] if ret else None, *(_cell(q) for q in r["quarters"]),
              r["challans"]["wrong"], r["challans"]["unchecked"], r["pans"], r["defaults"]["amount"], cert["count"] if cert else 0)
    picked = [str(given["search"])] if given.get("search") else []
    picked += [label for k, label in SHOW if k == given.get("show")]
    if given.get("who"):
        picked.append("without a person in charge" if given["who"] == "none" else next((r["in_charge_name"] for r in got["rows"]), "one person in charge"))
    return stamp(Paper(f"TDS and TCS work {got['fy']}", [str(firm), *([f"Only: {', '.join(picked)}"] if picked else [])], [t.total()], [f"As on {clock.today():%d-%m-%Y}. Tax, returns and certificates that are due are of all years; the rest is of {got['fy']}."]), (r["demo"] for r in got["rows"]))
