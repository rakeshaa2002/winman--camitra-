"""The certificates of the whole firm: one line for each filed return, how many are needed and how far they are."""
from __future__ import annotations

from collections import defaultdict

from django.db.models import Count, Q

from apps.core import clock
from apps.core.models import Firm
from apps.gst.paper import COUNT, DATE, TEXT, Paper, Table
from apps.portal.models import PendingRequest

from .. import law
from ..demo import named, stamp
from ..filing import asked
from ..models import REJECTED, SALARY, TdsCertificate, TdsDeduction, TdsReturn
from ..rights import masked
from . import read, service

C = TdsCertificate
OPEN, LATE, WRONG = "open", "late", "wrong"
SHOWN_AS = [(OPEN, "Not all sent"), (LATE, "Overdue"), (WRONG, "With unmatched or overbooked challans")]
STAGES = ("needed_now", "requested", "ready", "downloaded", "signed", "sent")
SHOWN = 500
VALID_PAN = rf"^{read.PAN}$".replace(r"\d", "[0-9]")


def _standing(firm: Firm, given: dict) -> list[TdsReturn]:
    """The return the department has of each quarter, of those that lead to certificates."""
    found = TdsReturn.objects.filter(firm=firm, locked=True).exclude(status=REJECTED)
    for key in ("fy", "purpose"):
        if given.get(key):
            found = found.filter(**{key: given[key]})
    if str(given.get("quarter") or "") in ("1", "2", "3", "4"):
        found = found.filter(quarter=int(given["quarter"]))
    if text := " ".join(str(given.get("search") or "").split()):
        found = found.filter(Q(tan__client__name__icontains=text) | Q(tan__tan__iexact=text))
    last = {}
    for r in found.exclude(Q(purpose=SALARY) & ~Q(quarter=4)).select_related("tan__client", "tan__firm").defer("as_filed").order_by("number"):
        last[(r.tan_id, r.purpose, r.fy, r.quarter)] = r
    return list(last.values())


def _needed(firm: Firm, found: list[TdsReturn]) -> dict[int, tuple[int, int]]:
    """{return: (payees with a valid PAN, payees without one)} from whom tax was deducted."""
    if not found:
        return {}
    good = Q(deductee__pan__regex=VALID_PAN)
    count = {"with_pan": Count("deductee", distinct=True, filter=good), "without": Count("deductee", distinct=True, filter=~good)}
    out = {r["ret"]: (r["with_pan"], r["without"]) for r in TdsDeduction.objects.filter(ret__in=[r.pk for r in found if r.purpose != SALARY], total__gt=0).order_by().values("ret").annotate(**count)}
    yearly = {(r.tan_id, r.fy): r.pk for r in found if r.purpose == SALARY}
    if yearly:
        last = {}
        for pk, tan, fy, quarter in TdsReturn.objects.filter(firm=firm, purpose=SALARY, locked=True, tan__in={t for t, _ in yearly}).exclude(status=REJECTED).order_by("number").values_list("id", "tan_id", "fy", "quarter"):
            last[(tan, fy, quarter)] = pk
        for r in TdsDeduction.objects.filter(ret__in=last.values(), total__gt=0).order_by().values("ret__tan", "ret__fy").annotate(**count):
            if (key := (r["ret__tan"], r["ret__fy"])) in yearly:
                out[yearly[key]] = (r["with_pan"], r["without"])
    return out


def overview(firm: Firm, given: dict, most: int | None = SHOWN) -> dict:
    found, today = _standing(firm, given), clock.today()
    need = _needed(firm, found)
    of = ("ret__tan", "ret__purpose", "ret__fy", "ret__quarter")
    how: dict = defaultdict(lambda: defaultdict(int))
    tans = {r.tan_id for r in found}
    for r in C.objects.filter(ret__tan__in=tans).filter(Q(file__isnull=False) | Q(state=C.SENT)).order_by().values(*of, "state").annotate(n=Count("id")):
        how[tuple(r[k] for k in of)][r["state"]] += r["n"]
    wrong = {tuple(r[k] for k in of): r["n"] for r in C.objects.filter(ret__tan__in=tans, matching__has_any_keys=list(read.BAD)).order_by().values(*of).annotate(n=Count("id"))}
    requests: dict = defaultdict(set)
    look: set = set()
    for p in PendingRequest.objects.filter(source=asked.CERT, tds_return__tan__in=tans).exclude(status=asked.CANCELLED).select_related("tds_return"):
        key = (p.tds_return.tan_id, p.tds_return.purpose, p.tds_return.fy, p.tds_return.quarter)
        requests[key].add(p.status)
        if (day := asked.look_on(p)) and day <= today:
            look.add(key)
    rows = []
    for r in found:
        key, (needed, without) = (r.tan_id, r.purpose, r.fy, r.quarter), need.get(r.pk, (0, 0))
        if not needed and not without:
            continue
        done, asks, last = how[key], requests[key], service.due(r)
        came = sum(done.values())
        rest = max(needed - came, 0)
        stage = "requested" if asked.WAITING in asks else "ready" if asked.READY in asks or (asked.DONE in asks and not came) else "needed_now"
        sent = min(done[C.SENT], needed)
        late = bool(last and today > last and sent < needed)
        row = {"id": r.pk, "tan_id": r.tan_id, "purpose": r.purpose, "client_name": r.tan.client.name, "branch": r.tan.branch, "tan": masked(r.tan.tan), "form": service.form_of(r), "of_form": law.form_of_year(r.purpose, r.fy).number, "fy": r.fy, "quarter": r.quarter,
               "yearly": r.purpose == SALARY, "status": r.status, "status_label": r.get_status_display(), "needed": needed, "without_pan": without, **dict.fromkeys(STAGES, 0), "downloaded": done[C.HERE], "signed": done[C.SIGNED], "sent": sent,
               "due": last, "late": late, "overdue": needed - sent if late else 0, "wrong": wrong.get(key, 0), "look_now": key in look and rest > 0, "demo": r.tan.demo}
        row[stage] = rest
        if given.get("show") == OPEN and sent >= needed or given.get("show") == LATE and not late or given.get("show") == WRONG and not row["wrong"]:
            continue
        rows.append(row)
    rows.sort(key=lambda x: (x["sent"] >= x["needed"], x["due"] or today, x["client_name"], x["id"]))
    total = {k: sum(x[k] for x in rows) for k in ("needed", *STAGES, "overdue", "wrong")}
    return {"rows": rows[:most] if most else rows, "total": len(rows), "sum": total, "look_now": sum(x["look_now"] for x in rows)}


def paper(firm: Firm, given: dict) -> Paper:
    got = overview(firm, given, None)
    t = Table("Certificates", [("Client", TEXT), ("TAN", TEXT), ("Certificate", TEXT), ("Year", TEXT), ("Quarter", TEXT), ("To give", COUNT), ("Not asked for", COUNT), ("Requested", COUNT), ("Ready", COUNT), ("Downloaded", COUNT),
                               ("Signed", COUNT), ("Sent", COUNT), ("Last day", DATE), ("Overdue", COUNT), ("Challans unmatched or overbooked", COUNT), ("Without PAN", COUNT)])
    for x in got["rows"]:
        t.add(named(x["client_name"] + (f", {x['branch']}" if x["branch"] else ""), x["demo"]), x["tan"], f"Form {x['form']}", x["fy"], "Year" if x["yearly"] else f"Q{x['quarter']}", x["needed"], *(x[k] for k in STAGES), x["due"], x["overdue"], x["wrong"],
              x["without_pan"])
    picked = [str(given[k]) for k in ("fy", "search") if given.get(k)] + ([f"Q{given['quarter']}"] if given.get("quarter") else []) + [label for k, label in SHOWN_AS if k == given.get("show")]
    return stamp(Paper("TDS and TCS certificates", [str(firm), *([f"Only: {', '.join(picked)}"] if picked else [])], [t.total()], [f"As on {clock.today():%d-%m-%Y}."]), (x["demo"] for x in got["rows"]))


def years(firm: Firm) -> list[str]:
    return sorted(set(TdsReturn.objects.filter(firm=firm, locked=True).order_by().values_list("fy", flat=True)), reverse=True)

