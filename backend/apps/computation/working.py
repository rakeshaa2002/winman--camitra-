"""
The working shown under a row whose entered amount a statutory limit reduced: what was entered, the limit and its
basis, what is allowed. Read-only lines for the sheet; nothing here feeds the computation.
"""
from __future__ import annotations

from decimal import Decimal

ZERO = Decimal(0)
BIG = Decimal("1e12")
ENTERED = {"80CCD(1B)": "Additional NPS contribution", "80CCD(1)": "NPS contribution"}


def _pct(part: Decimal, whole: Decimal) -> str:
    return f"{(part * 100 / whole).normalize():f}%" if whole else "0%"


def _money(v) -> str:
    from apps.documents.validation import _rupees
    return _rupees(v)[3:]


def _basis(e, section: str, cap: Decimal) -> str:
    t = lambda key: e.totals.get(key, ZERO)
    if section == "80CCD(1)":
        base = t("salary_basic_da") or t("gti")
        return f"Cap {_pct(cap, base)} of {'Basic + DA' if t('salary_basic_da') else 'gross total income'} ({_money(base)})"
    if section == "80TTA":
        return "80TTA is not for senior citizens (use 80TTB)" if e.age_band != "general" else "Cap: savings bank interest offered, up to the limit"
    if section == "80TTB":
        return "80TTB is only for senior citizens (use 80TTA)" if e.age_band == "general" else "Cap: deposit interest offered, up to the limit"
    return f"Cap u/s {section}"


def for_row(e, node, row, ctx, entered, allowed) -> list[tuple[str, Decimal]]:
    """Lines under an entry row, or [] if no limit reduced it."""
    saved = e.outputs.get(row.id, {}).get("cap_working")
    if saved:
        return saved
    entered, allowed = Decimal(entered or 0), Decimal(allowed or 0)
    if node.key == "ltcg_112a" and allowed > 0:
        exempt = min(allowed, e.rules.param(e.regime, "ltcg_112a_exemption"))
        rate = e.rules.param(e.regime, "ltcg_112a_rate")
        return [("Total long-term capital gain", allowed), (f"Exempt u/s 112A up to {_money(e.rules.param(e.regime, 'ltcg_112a_exemption'))}", exempt),
                (f"Balance taxable at {rate.normalize():f}%", allowed - exempt)]
    if entered == allowed:
        return []
    if node.key == "lo_arrears":
        return [("Gross arrears / unrealised rent received", entered),
                (f"Less: {e.rules.param(e.regime, 'hp_std_deduction_pct').normalize():f}% u/s 25A", entered - allowed), ("Taxable", allowed)]
    if node.key == "ltcg_112a":
        return [("Long-term capital loss", entered), ("Not set off against other income; carry it forward (not ITR-1)", allowed)]
    if node.rule_section:
        section = node.rule_section
        cap = e.rules.capped(e.regime, section, BIG, e._resolver(node, ctx, {}), e._functions(node, ctx))
        lines = [(ENTERED.get(section, "Amount entered"), entered), (_basis(e, section, cap), cap)]
        if allowed != min(entered, cap):
            lines.append(("Of which used by the rows above", cap - allowed))
        return lines + [("Allowed", allowed)]
    if node.section_ref_key == "entertainment_allowance":
        p = lambda k: e.rules.param(e.regime, k)
        return [("Amount entered", entered), (f"Least of Rs {_money(p('ent_allowance_cap'))} and {p('ent_allowance_pct').normalize():f}% of salary, government employees", allowed),
                ("Allowed", allowed)]
    return []


def for_total(e, key: str) -> list[tuple[str, Decimal]]:
    """Lines under a computed row that applies one limit to a group of rows."""
    t = lambda k: e.totals.get(k, ZERO)
    if key == "group_80cce":
        claimed, cap = t("d_80c") + t("d_80ccc") + t("d_80ccd1"), e.rules.param(e.regime, "cap_80cce")
        if claimed > cap:
            return [("80C + 80CCC + 80CCD(1) together", claimed), ("Cap u/s 80CCE for the group", cap), ("Allowed", min(claimed, cap))]
    if key == "sop_interest_allowed":
        claimed, allowed = t("sop_interest"), -t("sop_interest_allowed")
        if claimed > allowed:
            low = t("sop_int_low")
            lines = [("Interest on self-occupied property", claimed)]
            if low:
                lines.append((f"Of which limited to Rs {_money(e.rules.param(e.regime, 'hp_sop_interest_cap_pre1999'))} (loan before 1-4-1999, repairs, "
                              f"or built after {e.rules.param(e.regime, 'hp_completion_years'):.0f} years)", low))
            return lines + [("Cap u/s 24(b), all self-occupied properties", e.rules.param(e.regime, "hp_sop_interest_cap")), ("Allowed", allowed),
                            ("Not allowed. It is not a loss, so it is not carried forward", claimed - allowed)]
    if key == "hp_setoff_disallowed" and t(key):
        section = "71(3A)" if e.rules.param(e.regime, "hp_loss_carry_forward") else "115BAC(2)"
        return [("Loss from house property", -t("house_property")), (f"Cap on set-off against other heads u/s {section}", e.rules.param(e.regime, "hp_loss_setoff_limit")),
                ("Set off this year", -t("hp_setoff"))]
    if key == "balance_payable":
        exact = t("net_tax_payable") - t("sa_tax")
        if exact != t(key):
            return [("Before rounding u/s 288B", abs(exact))]
    if key == "relief_total":
        claimed = sum((t(k) for k in ("relief_89_arrears", "relief_89_commutation", "relief_89_compensation", "relief_89_gratuity", "relief_90_91")), ZERO)
        if claimed > t("relief_total"):
            return [("Relief claimed", claimed), ("Cap: tax on total income", t("tax_on_total_income")), ("Allowed", t("relief_total"))]
    return []
