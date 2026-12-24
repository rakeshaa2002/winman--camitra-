"""
AIS against the computation: the check that stops a return from going out with income the department already knows of.

Income is compared category by category (ais_map.py). Only a computation that has LESS than the AIS is a shortfall;
declaring more is not a problem. A shortfall holds back the e-return until someone records why it is right (AIS001).
Purchases and payments are not income: they are listed for context, so that the preparer can judge whether the income
declared is plausible.
"""
from __future__ import annotations

from decimal import Decimal

from .ais import same_name
from .ais_map import CATEGORIES
from .models import AisEntry, StagedImport

ZERO = Decimal(0)
RUPEE = Decimal(1)


def _computed(engine, result) -> dict[str, Decimal]:
    """category -> what the computation has for it, before deductions and exemptions, as the AIS would show it."""
    def rows(key):
        return engine.rows_by_node.get(key, [])

    def kinds(key, *wanted):
        total = ZERO
        for r in rows(key):
            out = result.outputs.get(r.id) or {}
            if "by_kind" in out:
                total += sum((v for k, v in out["by_kind"].items() if k in wanted), ZERO)
            elif r.value and ("other" in wanted or "savings" in wanted):  # typed on the sheet without saying what it is
                total += r.value
        return total

    def sum_of(key, field):
        return sum(((result.outputs.get(r.id) or {}).get(field) or ZERO for r in rows(key)), ZERO)

    def rent_received():
        return sum((amount for r in rows("os_rental") for amount in [
            sum((i["amount"] for i in ((result.outputs.get(r.id) or {}).get("items") or {}).get("income", [])), ZERO) or r.value or ZERO]), ZERO)

    def sales():
        total = ZERO
        for r in rows("ltcg_112a"):
            sd = engine.governing_schedule(r)
            total += sum((Decimal(str(s.get("sale") or 0)) for s in sd.data.get("scrips", [])), ZERO) if sd else (r.value or ZERO)
        return total

    gross_rent = sum((v for (key, _), v in result.values.items() if key == "lo_gav"), ZERO)
    return {
        "salary": sum((sum_of(k, "gross") for k in ("sal_detail", "sal_monthly", "sal_form16")), ZERO) + sum((r.value or ZERO for r in rows("pension")), ZERO),
        "savings_interest": kinds("os_bank_interest", "savings"),
        "deposit_interest": kinds("os_bank_interest", "fd", "rd", "other") + kinds("os_interest", "loans", "other"),
        "refund_interest": kinds("os_interest", "refund"),
        "securities_interest": kinds("os_interest", "bonds"),
        "dividend": result.total("os_dividends"),
        "rent": gross_rent + rent_received(),
        "securities_sale": sales(),
        "business": result.total("business"),
        "other_receipts": result.total("os_other") + result.total("exempt_income"),
        "property_sale": ZERO, "winnings": ZERO,
    }


def _reported(entries: list[AisEntry]) -> tuple[Decimal, list[str], list[dict]]:
    """What the AIS says for one category. A source that reports the same income in two places is counted once, at the
    larger figure, and the remark says so."""
    by_source: dict[str, dict[str, list[AisEntry]]] = {}
    for e in entries:
        by_source.setdefault(same_name(e.source) or f"#{e.id}", {}).setdefault(e.channel, []).append(e)
    total, remarks, lines = ZERO, [], []
    for channels in by_source.values():
        sums = {ch: sum((e.amount for e in es), ZERO) for ch, es in channels.items()}
        best = max(sums, key=sums.get)
        total += sums[best]
        for ch, es in channels.items():
            lines += [{"code": e.code, "description": e.description, "source": e.source, "amount": e.amount, "counted": ch == best, "details": e.details} for e in es]
        if len(sums) > 1:
            first = channels[best][0]
            remarks.append(f"{first.source.split('(')[0].strip().title()} reports it {len(sums)} times ({', '.join(es[0].code for es in channels.values())}): counted once, at the larger figure.")
    return total, remarks, lines


def compare(comp, engine, result) -> dict | None:
    """None if no AIS has been imported for the client and year."""
    entries = list(AisEntry.objects.filter(client_id=comp.client_id, ay=comp.ay))
    staged = StagedImport.objects.filter(client_id=comp.client_id, ay=comp.ay, kind="AIS", status="posted").order_by("-updated_at").first()
    if staged is None:
        return None
    ours = _computed(engine, result)
    income, other = [], []
    for cat in CATEGORIES.values():
        mine = [e for e in entries if e.category == cat.key]
        if not mine:
            continue
        total, remarks, lines = _reported(mine)
        if not cat.income:
            other.append({"category": cat.key, "label": cat.label, "ais": sum((e.amount for e in mine), ZERO), "remarks": [cat.remark] if cat.remark else [], "lines": lines})
            continue
        gap = ours[cat.key].quantize(RUPEE) - total.quantize(RUPEE)
        short = gap if gap < 0 else None
        income.append({"category": cat.key, "label": cat.label, "ais": total, "computation": ours[cat.key], "shortfall": short, "compared_with": cat.row, "node_key": cat.node,
                       "remarks": remarks + ([cat.remark] if cat.remark and short is not None else []), "lines": lines})
    return {"as_of": staged.as_of, "import_id": staged.id, "imported_at": staged.updated_at, "imported_by": staged.updated_by.username if staged.updated_by_id else "",
            "document_id": staged.document_id, "income": income, "other": other}


def mapping() -> list[dict]:
    """The table behind the comparison, for the preparer to read."""
    return [{"category": c.label, "codes": c.codes, "compared_with": c.row or "Not income: shown for context", "section": "income" if c.income else "other"} for c in CATEGORIES.values()]
