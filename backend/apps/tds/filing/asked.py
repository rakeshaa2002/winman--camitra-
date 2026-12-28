"""
What was asked for at TRACES: the consolidated file, the Justification Report, the certificates. A person asks for it there and collects it a
day later; here is kept what was asked, when, with which request number, and whether it is there. The table is the one for documents of the
income tax portal (portal.PendingRequest).

THE PROOF. Before TRACES takes a request it wants to see that the deductor is asking: one challan of that return with up to three PANs and
their amounts, as they were filed. Here they are looked out and put ready to be copied. The code from the picture is typed by the person there.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core import clock
from apps.core.ay import ay_of
from apps.core.exceptions import BusinessRuleError
from apps.portal.models import OF_TDS, PendingRequest

from .. import fields, law, returns
from ..models import REJECTED, TdsReturn
from ..rights import masked
from . import service

CONSO, JUST, CERT = (k for k, _ in OF_TDS)
WAITING, READY, DONE, CANCELLED = "waiting", "ready", "done", "cancelled"
SAID = {WAITING: "Requested", READY: "Ready to download", DONE: "Downloaded", CANCELLED: "Cancelled", "failed": "Refused"}
ZERO = Decimal(0)


def ask(ret: TdsReturn, source: str, reference: str = "", on=None) -> PendingRequest:
    """The user has placed the request on TRACES."""
    if source not in dict(OF_TDS):
        raise BusinessRuleError("Pick what was asked for.")
    if not ret.locked or ret.status == REJECTED:
        raise BusinessRuleError("TRACES has something to give only for a return that was filed and not rejected.", status_code=409)
    day = fields.date(on, "Asked on") or clock.today()
    if day > clock.today() or (ret.filed_on and day < ret.filed_on):
        raise BusinessRuleError("Asked on: a day between the filing and today.")
    at = timezone.now() if day == timezone.localdate() else timezone.make_aware(dt.datetime.combine(day, dt.time(12)))
    try:
        with transaction.atomic():
            return PendingRequest.objects.create(firm=ret.firm, client=ret.tan.client, ay=ay_of(ret.fy), source=source, by_hand=True, tds_return=ret, submitted_at=at, reference=fields.text(reference, 60, "Request number"))
    except IntegrityError:
        raise BusinessRuleError(f"{dict(OF_TDS)[source]}: this was asked for already and is not collected yet.", code="twice", status_code=409) from None


def change(p: PendingRequest, data: dict) -> PendingRequest:
    """{reference} the number TRACES gave; {status}: ready, done or cancelled."""
    if "reference" in data:
        p.reference = fields.text(data["reference"], 60, "Request number")
    if to := data.get("status"):
        allowed = {WAITING: (READY, DONE, CANCELLED), READY: (WAITING, DONE, CANCELLED)}.get(p.status, ())
        if to not in allowed:
            raise BusinessRuleError(f"This request is {SAID.get(p.status, p.status).lower()}.", status_code=409)
        p.status, p.checked_at = to, timezone.now()
    p.save()
    return p


def closed(ret: TdsReturn, source: str):
    """The file is here, so what was asked for has been collected."""
    for p in ret.requests.filter(source=source, status__in=(WAITING, READY)):
        change(p, {"status": DONE})


def look_on(p: PendingRequest) -> dt.date | None:
    if p.status != WAITING:
        return None
    day = timezone.localtime(p.submitted_at).date()
    return day + dt.timedelta(days=int(law.param("remind_request_after", day, p.firm_id) or 0))


def as_json(p: PendingRequest) -> dict:
    look = look_on(p)
    return {"id": p.pk, "source": p.source, "source_label": p.get_source_display(), "status": p.status, "status_label": SAID.get(p.status, p.status), "reference": p.reference, "asked_on": timezone.localtime(p.submitted_at).date(),
            "by": str(p.created_by or ""), "look_on": look, "look_now": bool(look and look <= clock.today()), "open": p.status in (WAITING, READY)}


def of_return(ret: TdsReturn) -> list[dict]:
    return [as_json(p) for p in ret.requests.select_related("created_by")]


# ---------------------------------------------------------------- the proof

def proof(ret: TdsReturn, challan=None, full: bool = False) -> dict:
    """One challan with its PANs and amounts. challan: the user would rather have this one."""
    if not ret.locked:
        raise BusinessRuleError("TRACES asks for this only about a return that was filed.", status_code=409)
    was, most = service.as_filed(ret), int(law.need("proof_pairs", returns.period_of(ret.fy, ret.quarter).start, ret.firm_id))
    pairs: dict = {}
    for r in was["rows"]:
        who = was["payees"].get(str(r["deductee_id"])) or {}
        if r["challan_id"] and fields.is_pan(who.get("pan")) and Decimal(r["tax"]) + Decimal(r["surcharge"]) + Decimal(r["cess"]) > 0:
            pairs.setdefault(r["challan_id"], {}).setdefault(who["pan"], []).append((who["name"], Decimal(r["tax"]) + Decimal(r["surcharge"]) + Decimal(r["cess"])))
    out = []
    for n, c in enumerate(was["challans"], 1):
        mine = pairs.get(c["id"], {})
        if not mine:
            continue
        chosen = sorted(mine.items(), key=lambda x: len(x[1]))[:most]  # one who is there once leaves no doubt which amount is meant
        total = sum((Decimal(c[k]) for k in ("tax", "surcharge", "cess", "interest", "fee", "other")), ZERO)
        out.append({"id": c["id"], "no": n, "bsr": c["bsr"], "date": fields.date(c["date"]), "serial_no": c["serial_no"], "total": total, "book_entry": c["book_entry"], "pans": len(mine),
                    "pairs": [{"name": rows[0][0], "pan": pan if full else masked(pan), "amount": rows[0][1], "rows": len(rows)} for pan, rows in chosen]})
    best = next((x for x in out if x["id"] == challan), None) or max(out, key=lambda x: (min(x["pans"], most), not x["book_entry"], -x["pans"]), default=None)
    first = returns.regular(ret)
    return {"token_no": first.token_no if first else "", "form": law.form_of_year(ret.purpose, ret.fy).number, "fy": ret.fy, "quarter": ret.quarter, "most": most, "full": full, "challan": best,
            "others": [{"value": x["id"], "label": f"{x['no']}: {x['date']:%d-%m-%Y}, {x['serial_no'] or 'no number'}, {x['pans']} PAN{'' if x['pans'] == 1 else 's'}"} for x in out],
            "note": "" if best is None or best["pans"] >= most else f"This challan has {'one PAN' if best['pans'] == 1 else str(best['pans']) + ' PANs'} only. TRACES asks to confirm that there are no more; say yes there.",
            "none": "" if best else "No challan of this return has a deduction with a valid PAN, so there is no proof to give."}
