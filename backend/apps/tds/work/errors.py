"""
The Error List of one form and quarter, and the mark at the right end of the menu bar. It is asked for after every change, so it reads each
table once. What the official file wants beyond this is checked before the e-Return is made (findings.py).
"""
from __future__ import annotations

from django.db.models import Count, Q, Sum

from apps.gst.rules import rupees

from .. import challans
from ..models import RESIDENT, SALARY, TCS, Deductee, TdsDraft, TdsReturn
from . import form, table

MANDATORY = "Mandatory Field"
NAMES = {"deductor": "Deductor", "deductee": "Deductee", "challan": "Challan", "deduction": "Deduction", "salary": "Salary"}


def of(ret: TdsReturn) -> list[dict]:
    out: list[dict] = []
    labels = {s: {r.key: table.label_of(r, ret) for r in table.rows_of(s, ret)} for s in ("deductee", "challan", "deduction")}

    def add(text, screen, no, key, *, field="", column="", challan=None, challan_no=0):
        out.append({"text": text, "screen": screen, "where": NAMES[screen], "no": no, "field": field or labels.get(screen, {}).get(key, ""), "key": key, "column": column, "challan": challan, "challan_no": challan_no})
    for key, label, whose in form.missing(ret):
        add(MANDATORY, "deductor", "", key, field=label if whose == "Deductor" else f"{whose}'s {label}")
    held = table.the_challans(ret)
    numbers = {c.pk: n for n, c in enumerate(held, 1)}
    rows = list(ret.deductions.select_related("deductee").order_by("position", "id"))
    in_use = {r.deductee_id for r in rows}
    who = table.deductees(ret)
    for n, p in enumerate(who, 1):
        if p.pk not in in_use:
            continue
        _deductee(ret, p, n, add)
    spent = challans.used(list(numbers))
    for c in held:
        n, column = numbers[c.pk], str(c.pk)
        for key, value in (("date", c.date), ("serial", c.serial_no), ("bsr", c.bsr), ("minor", c.minor_head or c.book_entry)):
            if not value:
                add(MANDATORY, "challan", n, key, column=column)
        if ret.purpose != SALARY and not table.codes_of(c):
            add(MANDATORY, "challan", n, "section", column=column)
        if spent.get(c.pk, 0) > c.tax_paid:
            add(f"The deductions are {rupees(spent[c.pk] - c.tax_paid)} more than the challan", "challan", n, "tax", column=column)
    count: dict = {}
    for r in rows:
        count[r.challan_id] = count.get(r.challan_id, 0) + 1
        at = {"column": str(r.pk), "challan": r.challan_id, "challan_no": numbers.get(r.challan_id, 0)}
        for key, bad in (("ded", not r.deducted_on and r.tax), ("section", not r.code), ("cert", r.reason == "A" and not r.certificate_no), ("uin", r.reason == "B" and ret.purpose == RESIDENT and ret.law != "1961" and not r.uin),
                         ("nature", ret.purpose == "NON_RESIDENT" and not (r.extra or {}).get("remittance"))):
            if bad:
                add(MANDATORY, "deduction", count[r.challan_id], key, **at)
        if r.challan_id is None and r.total:
            add("The deduction is in no challan", "deduction", count[r.challan_id], "tax", **at)
    _drafts(ret, held, who, numbers, count, add)
    return out


SCREENS = {"deductor": "deductor", "payees": "deductee", "challans": "challan", "deductions": "deduction", "salary": "salary"}


def warnings(ret: TdsReturn) -> list[dict]:
    """What does not keep the file from being made, but wants a look. The same list that is asked about before the e-Return is made."""
    from .. import findings
    held = [c.pk for c in table.the_challans(ret)]
    who = [p.pk for p in table.deductees(ret)]
    rows = {pk: c for pk, c in ret.deductions.order_by("position", "id").values_list("pk", "challan")}
    out = []
    for x in findings.of(ret)["findings"]:
        if x["level"] != findings.WARNING or x.get("accepted"):
            continue
        screen, row = SCREENS.get(x["screen"], ""), x["row"]
        no = challan = ""
        if screen == "challan" and row in held:
            no = held.index(row) + 1
        elif screen == "deductee" and row in who:
            no = who.index(row) + 1
        elif screen == "deduction" and row in rows:
            challan = rows[row]
            no = [pk for pk, c in rows.items() if c == challan].index(row) + 1
        out.append({"text": x["text"], "screen": screen or "deduction", "where": NAMES.get(screen, "Report"), "no": no, "field": x["column"], "key": KEYS.get(x["field"], x["field"]), "column": str(row or ""), "challan": challan or None,
                    "challan_no": held.index(challan) + 1 if challan in held else 0, "warning": True})
    return out


KEYS = {"kind": "type", "serial_no": "serial", "minor_head": "minor", "surcharge": "sc", "paid_on": "paid", "deducted_on": "ded", "code": "section", "certificate_no": "cert", "remittance": "nature", "deductee": "party"}


def _deductee(ret: TdsReturn, p: Deductee, n: int, add):
    column = str(p.pk)
    if p.more.get("pan_open"):
        add(MANDATORY, "deductee", n, "pan", column=column)
    if ret.purpose == "NON_RESIDENT":
        for key, value in (("type", p.status_code), ("country", p.country)):
            if not value:
                add(MANDATORY, "deductee", n, key, column=column)
    elif ret.purpose in (RESIDENT, TCS) and not (p.kind or p.more.get("type")):
        add(MANDATORY, "deductee", n, "type", column=column)


def _drafts(ret, held, who, numbers, count, add):
    """Columns that are only begun: each needed field that is still empty."""
    first = {"deductee": len(who), "challan": len(held)}
    for d in TdsDraft.objects.filter(ret=ret).order_by("id"):
        if d.screen == "deduction":
            count[d.challan_id] = n = count.get(d.challan_id, 0) + 1
        else:
            first[d.screen] = n = first[d.screen] + 1
        needed = {"deductee": ("name", "pan"), "challan": ("date", "serial", "bsr"), "deduction": ("party", "amount", "paid", "tax")}[d.screen]
        for key in needed:
            if not d.data.get(key) and not (key == "tax" and (d.data.get("box.rate") or not all(d.data.get(k) for k in ("party", "amount", "paid")))):
                add(MANDATORY, d.screen, n, key, column=f"d{d.pk}", challan=d.challan_id, challan_no=numbers.get(d.challan_id, 0))


def wrong_columns(found: list[dict], screen: str, challan_id=None) -> set[str]:
    return {e["column"] for e in found if e["screen"] == screen and (screen != "deduction" or e["challan"] == challan_id)}


def totals(ret: TdsReturn, challan) -> dict:
    """Of the chosen challan. Used and balance count every form and quarter that uses it."""
    if challan is None:
        n = ret.deductions.filter(challan=None).count()
        return {"count": n}
    used = challans.used([challan.pk]).get(challan.pk, 0)
    here = ret.deductions.filter(challan=challan).aggregate(n=Count("id"), s=Sum("total", filter=Q(total__gt=0)))
    return {"amount": rupees(challan.tax_paid), "used": rupees(used), "balance": rupees(challan.tax_paid - used), "count": here["n"], "shared": used != (here["s"] or 0)}


