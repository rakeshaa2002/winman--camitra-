"""
The section each row and each option of a drop-down belongs to: node key -> logical key of SectionRef (taxrules/seed_data.py
has the printed label and the words people use). Read by `manage.py seed_sheet`; a `sec` in sheet_seed.py comes first, then
the section an option has in its form ("Exemption section" column), then this map, then the head_rule section of the row.
An option without an entry takes the one of its list.
"""
from .picker_catalogue import SLOTS

SECTIONS = {
    # ---- salaries
    "salaries": "salaries", "employer": "employer", "sal_detail": "salary_17", "sal_monthly": "salary_monthly", "sal_form16": "form_16", "sal_89a": "retirement_benefit_account", "os_89a": "retirement_benefit_account",
    "salary_detail.s17_1": "salary_17_1", "salary_detail.allowances": "salary_17_1", "salary_detail.s17_2": "salary_17_2", "salary_detail.s17_3": "salary_17_3",
    "salary_detail.exempt_perqs.abroad": "perq_abroad", "salary_detail.exempt_perqs.tax_paid": "perq_tax_paid", "salary_detail.exempt_perqs.ltc": "lta", "salary_detail.exempt_perqs": "perq_exempt",
    "salary_detail.s17_1.annuity_pension": "pension", "salary_detail.s17_1.nps_employer": "nps_employer",
    "form16.salary.s17_1": "salary_17_1", "form16.salary.allowances": "salary_17_1", "form16.salary.s17_2": "salary_17_2", "form16.salary.s17_3": "salary_17_3",
    "form16.exemptions.children": "allowance_personal", "form16.exemptions.transport": "allowance_personal", "form16.exemptions.duty": "allowance_duty", "form16.exemptions.duty_other": "allowance_duty",
    "form16.exemptions.commuted_pension": "commuted_pension", "form16.exemptions.gratuity": "gratuity", "form16.exemptions.hra": "hra", "form16.exemptions.leave": "leave_encashment",
    "form16.exemptions.lta": "lta", "form16.exemptions.retrenchment": "retrenchment", "form16.exemptions.vrs": "vrs", "form16.exemptions": "exempt_10",
    "form16.exempt_perqs.abroad": "perq_abroad", "form16.exempt_perqs.tax_paid": "perq_tax_paid", "form16.exempt_perqs": "perq_exempt",
    # ---- house property
    "house_property": "house_property", "sop": "self_occupied", "letout": "let_out", "deemed": "deemed_let_out", "lo_gav": "annual_value", "dlo_gav": "annual_value", "gav.items": "annual_value",
    "lo_municipal": "municipal_tax", "dlo_municipal": "municipal_tax", "hp_interest.loans": "hp_interest", "hp_pass_through": "pass_through",
    # ---- business
    "business": "business", "biz_44ad": "s44ad", "biz_44ada": "s44ada", "biz_44b": "s44b", "biz_44bb": "s44bb", "biz_44bba": "s44bba", "biz_44bbb": "s44bbb", "biz_44da": "s44da", "biz_44ae": "s44ae",
    "biz_35ad": "s35ad", "biz_speculation": "speculation", "biz_firm": "firm_partner", "biz_fno": "futures_options", "biz_depreciation": "depreciation", "biz_profit": "business_books", "biz_add": "business_books", "biz_less": "business_books",
    "biz_commission": "business_books", "biz_commission_adhoc": "business_books", "biz_profession": "business_books",
    "business.additions": "business_books", "business.additions.s36": "s36", "business.additions.s40": "s40", "business.additions.s43b": "s43b", "business.additions.icds": "icds", "business.additions.depreciation": "depreciation",
    "business.deductions": "business_books", "business.deductions.s35": "s35", "business.depreciation": "depreciation",
    # ---- capital gains
    "capital_gains": "capital_gains", "cg_ltcg_1": "ltcg", "cg_ltcg_auto": "ltcg", "cg_stcg_1": "stcg", "ltcg_112a.scrips": "ltcg_112a", "cg.assets": "capital_gains",
    **{f"cg.exemptions.s{s}": f"s{s.lower()}" for s in ("54", "54B", "54D", "54EC", "54F", "54G", "54GA")},
    # ---- other sources
    "other_sources": "other_sources", "os_bank_interest": "bank_interest", "bank_interest.items": "bank_interest", "os_dividends": "dividends", "dividends.items": "dividends", "os_dtaa": "relief_90_91",
    "os_family_pension": "family_pension_deduction", "os_gifts": "gift", "gifts.items": "gift", "os_interest": "interest_income", "interest_income.items": "interest_income", "interest_income.items.bonds": "interest_securities",
    "os_kvp": "kvp", "os_nsc": "nsc", "os_minor_child": "minor_child", "os_other_person": "clubbing", "os_other": "other_sources", "os_special_rates": "special_rates", "os_winnings": "winnings", "os_taxable_58": "other_sources_57_59",
    "os_rental": "rent_other", "os_rental.income.plant": "rent_plant", "os_rental.income": "other_sources", "os_rental.income.building": "rent_other", "os_rental.deductions": "rent_expenses", "os_rental.deductions.other": "other_expenses",
    # ---- losses, deductions, tax
    "bf_losses": "losses", "bf_losses.items.business": "loss_business", "bf_losses.items.house_property": "hp_loss_cf", "bf_losses.items.ltcl": "loss_capital", "bf_losses.items.stcl": "loss_capital",
    "bf_losses.items.speculation": "loss_speculation", "bf_losses.items.depreciation": "loss_depreciation",
    "chapter_via": "chapter_via", "via_80c": "80c", "d_80c": "80c", "list_80c.items": "80c", "d_80ccc": "80ccc", "d_80ccd1": "80ccd1", "ded_80d.items": "80d", "ded_80cch.items": "80cch", "ded_80g.items": "80g", "d_80p": "80p", "d_80pa": "80pa",
    "agri_income": "agriculture", "surcharge": "surcharge", "cess": "cess", "relief_head": "relief_89", "relief_89_arrears": "relief_89", "relief_89_commutation": "relief_89", "relief_89_compensation": "relief_89", "relief_89_gratuity": "relief_89",
    "relief_90_91": "relief_90_91", "tds_tcs": "tds", "advance_tax": "advance_tax", "advance_tax.items": "advance_tax", "sa_tax": "self_assessment", "exempt_income": "exempt_income", "min_tax_head": "minimum_tax", "min_tax_credit": "minimum_tax_credit",
    "mat_book_profit": "minimum_tax",
}


def of_form() -> dict[str, str]:
    """"slot.option" -> the section the option has in its form."""
    from . import schedule_registry
    out = {}
    for code in schedule_registry.all_codes():
        for sec in schedule_registry.get(code).schema().get("sections", []):
            p = sec.get("picker")
            if p and p["slot"] in SLOTS:
                out.update({f"{p['slot']}.{key}": kind["section"] for key, kind in p["kinds"].items() if kind["section"]})
    return out


def section_of(key: str, opts: dict, from_form: dict, slot: str = "") -> str:
    rule = opts.get("rule", "")
    return opts.get("sec") or from_form.get(key) or SECTIONS.get(key) or SECTIONS.get(slot) or (rule.lower().replace("(", "").replace(")", "") if rule.startswith("80") else "")
