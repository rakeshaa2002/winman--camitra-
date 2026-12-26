"""
The computation sheet for AY 2026-27. Read by `manage.py seed_sheet` only. One list of rows for every assessee status:
`st` names the statuses a row exists for (default: every status), `heads` the heads of income it belongs to, `when` a
condition on the facts of the return. CLOSED_HEADS says which head is closed to which status.

Each tuple: (key, parent key, label, node_type, options). Order in this list is the printed order.
Options: col (value_col), mirror, style, formula, vis (regime_visibility), rule (head_rule section), sched,
sec (section_ref_key), doc / docreq, rep (is_repeatable), max, default (default_instances), ins (insertable),
hidden, nonzero (show_if_nonzero), tint (warning tint), old_label, neg_label, itr, help,
na (seeded only: the reason it cannot be used in this version; the node never takes a row),
avail (statuses for which an `na` row works all the same), fold (statuses for which the heading starts folded while empty), imp (import_authority; default by type, see seed_sheet),
names ({status or "status/regime": label}), inst (what one instance is called; its own name follows after a colon),
why (the rule behind the figure in ONE line, for every computed row; a dict {"": ..., "status/regime", status or regime: ...}
where it differs), more (a longer explanation: puts a "?" on the row, so only where one line is not enough),
over (whether a person may type over the figure: "" no, "plus" yes, "minus" yes and the row prints a minus figure;
by default every computed row that applies a rule, and no total),
one (rows of a block with the same name here exclude each other), forms (ITR forms the row can be used on; default: any).
default on a row that is not repeatable: a new block starts with it.
Labels, why and more may contain {n} instance number, {sec} section label, {rate} the flat rate of the status, {p:key} /
{t:key} a number / text from tax_year_param; why and more also {x:name}, a figure of this return (Engine.live). Figures are
never typed into them.
A repeatable slot marked ins is a block offered by the picker of its head (House Property).
"""
from apps.core.statuses import (
    AJP, ALL_STATUSES, AOP, AOP_MMR, BOI, BOI_MMR, COOP, DOMESTIC_CO, FIRM, FOREIGN_CO, HUF, INDIVIDUAL, LLP, LOCAL_AUTHORITY, PDT, PDT_MMR, TRUST, WITH_ARTICLE,
)

from . import deductions
from .picker_catalogue import ITR2

IND = [INDIVIDUAL]
IND_HUF = [INDIVIDUAL, HUF]
COMPANIES = [DOMESTIC_CO, FOREIGN_CO]
FOREIGN = [FOREIGN_CO]
NOT_INDIVIDUAL = [s for s in ALL_STATUSES if s != INDIVIDUAL]
NOT_A_COMPANY = [s for s in ALL_STATUSES if s not in COMPANIES]
PRESUMPTIVE = [INDIVIDUAL, HUF, FIRM]  # s.44AD names these three; an LLP is left out
SLAB_RATED = [INDIVIDUAL, HUF, AOP, BOI, PDT, TRUST, AJP]  # agricultural income counts for their rate (Finance Act, Part IV)
AT_MMR = [AOP_MMR, BOI_MMR, PDT_MMR]
ONE_RATE = [FIRM, LLP, LOCAL_AUTHORITY, DOMESTIC_CO, FOREIGN_CO]
NEW_AND_OLD = [*SLAB_RATED, *AT_MMR]  # those s.115BAC is for

# head: (statuses it is closed to, why). Every other head is open to every status. From the practice's own list of statuses and
# heads (an Excel sheet, 24-12-2026), which says what the screen offers and is no legal opinion: it leaves "Self occupied"
# open to firms and associations, although s.23(2) speaks of the owner's own residence.
CLOSED_HEADS = {
    "salary": (NOT_INDIVIDUAL, "Only an individual can have a salary."),
    "self_occupied": (COMPANIES, "A company does not live in a house (s.23(2)). Let-out and deemed let-out property stay open."),
    "profession": ([TRUST, LOCAL_AUTHORITY], ""),
    "other_sources": ([LOCAL_AUTHORITY], "Income of a panchayat, municipality or cantonment board from other sources is exempt (s.10(20))."),
}
ANY_BUSINESS = ["special_business", "business", "profession"]

ROYALTY = "Royalty income cannot be reported in ITR-1. This version prepares ITR-1 only."

AY = "2026-27"

H, I, C, S, R = "header", "input", "computed", "schedule", "repeat_slot"

VI_A_ROWS = [
    # key, label, rule section, type, schedule
    ("d_80ccd1b", "80CCD(1B): Additional contribution to NPS", "80CCD(1B)", I, "ded_80ccd1b"),
    ("d_80ccd2", "80CCD(2): Employer's contribution to NPS", "80CCD(2)", S, "ded_80ccd2"),
    ("d_80cch", "80CCH: Contribution to Agniveer Corpus Fund", "80CCH", I, "ded_80cch"),
    ("d_80d", "80D: Health Insurance Premium", "80D", S, "ded_80d"),
    ("d_80dd", "80DD: Medical treatment of Handicapped", "80DD", S, "ded_disability"),
    ("d_80ddb", "80DDB: Medical treatment of specified diseases", "80DDB", S, "ded_80ddb"),
    ("d_80e", "80E: Interest on education loan repaid", "80E", I, "ded_80e"),
    ("d_80ee", "80EE: Interest on Housing Loan (sanctioned in FY 16-17)", "80EE", I, "ded_80ee"),
    ("d_80eea", "80EEA: Interest on Housing loan (sanctioned during FY 19-20 to 21-22)", "80EEA", I, "ded_80eea"),
    ("d_80eeb", "80EEB: Interest on Electric Vehicle Loan", "80EEB", I, "ded_80eeb"),
    ("d_80g", "80G - Donations", "80G", S, "ded_80g"),
    ("d_80gg", "80GG - House Rent paid", "80GG", S, "ded_80gg"),
    ("d_80gga", "80GGA: Donation for scientific research / Rural development", "80GGA", I, "ded_80gga"),
    ("d_80ggb", "80GGB: Contribution to political party by a company", "80GGB", I, ""),
    ("d_80ggc", "80GGC: Contribution to political party", "80GGC", I, "ded_80ggc"),
    ("d_80ia", "80IA: Infrastructure development etc.", "80IA", I, ""),
    ("d_80iab", "80IAB: Income from development of SEZ", "80IAB", I, ""),
    ("d_80iac", "80IAC: Eligible start-up", "80IAC", I, ""),
    ("d_80ib", "80IB: Other industrial undertakings", "80IB", I, ""),
    ("d_80iba", "80IBA: Housing projects", "80IBA", I, ""),
    ("d_80ic", "80IC: Special category states", "80IC", I, ""),
    ("d_80ie", "80IE: North-eastern states", "80IE", I, ""),
    ("d_80jja", "80JJA: Income from business of collecting, processing bio-degradable waste", "80JJA", I, ""),
    ("d_80jjaa", "80JJAA: Deduction for Additional employee cost", "80JJAA", S, "ded_80jjaa"),
    ("d_80la", "80LA: Offshore banking unit / IFSC", "80LA", I, ""),
    ("d_80m", "80M: Inter-corporate dividends passed on", "80M", I, "ded_80m"),
    ("d_80p", "80P: Co-operative societies", "80P", I, ""),
    ("d_80pa", "80PA: Producer companies", "80PA", I, ""),
    ("d_80qqb", "80QQB: Royalty income of authors", "80QQB", I, ""),
    ("d_80rrb", "80RRB: Royalty on patents", "80RRB", I, ""),
    ("d_80tta", "80TTA: Interest on savings bank accounts", "80TTA", C, ""),
    ("d_80ttb", "80TTB: Interest on deposits (senior citizens)", "80TTB", C, ""),
    ("d_80u", "80U: Income of person with disability", "80U", S, "ded_disability"),
]
# seeded only; a row entered earlier still counts, but none can be added
VI_A_NOT_AVAILABLE = {
    "d_80iac": "Only for companies and LLPs.", "d_80gga": "Section 80GGA is not covered in this version.",
    "d_80p": "Only for co-operative societies.", "d_80pa": "Only for producer companies.", "d_80qqb": ROYALTY, "d_80rrb": ROYALTY,
}
# Statuses a deduction exists for, where it is not every status. The Act gives these to individuals (and some to HUFs) only.
VI_A_STATUSES = {
    **{f"d_{k}": IND for k in ("80ccd1b", "80ccd2", "80cch", "80e", "80ee", "80eea", "80eeb", "80gg", "80qqb", "80rrb", "80ttb", "80u")},
    **{f"d_{k}": IND_HUF for k in ("80d", "80dd", "80ddb", "80tta")},
    "d_80ggb": [DOMESTIC_CO], "d_80ggc": [s for s in ALL_STATUSES if s not in (DOMESTIC_CO, LOCAL_AUTHORITY)], "d_80m": [DOMESTIC_CO], "d_80la": COMPANIES,
    "d_80iac": [INDIVIDUAL, HUF, FIRM, LLP, *COMPANIES], "d_80p": [INDIVIDUAL, COOP], "d_80pa": [INDIVIDUAL, DOMESTIC_CO],
}
VI_A_OPEN_TO = {"d_80p": [COOP], "d_80pa": []}  # of those above, where a row marked not available works; the rest: everyone but an individual
# Part C of Chapter VI-A except 80P: claiming one of these is what makes alternate minimum tax arise (s.115JC, 115JEE)
PART_C = [f"d_{k}" for k in ("80ia", "80iab", "80iac", "80ib", "80iba", "80ic", "80ie", "80jja", "80jjaa", "80la", "80pa", "80qqb", "80rrb")]
VI_A_WHY = {
    "d_80ccd1b": "Up to Rs {p:ded_80ccd1b_cap}, over and above the s.80CCE limit",
    "d_80ccd2": {"": "What each employer's salary shows, up to {p:ded_80ccd2_pct}% of its Basic + DA",
                 "old": "What each employer's salary shows, up to {p:ded_80ccd2_pct}% of its Basic + DA; {p:ded_80ccd2_pct_govt}% for a government employer"},
    "d_80cch": "The contribution in full, without a limit",
    "d_80d": "Up to Rs {p:ded_80d_self} for the family and Rs {p:ded_80d_parents} for parents; Rs {p:ded_80d_self_senior} where a senior citizen is insured",
    "d_80dd": "A fixed amount, whatever was spent: Rs {p:ded_80dd}, or Rs {p:ded_80dd_severe} for severe disability",
    "d_80ddb": "Up to Rs {p:ded_80ddb_cap}, or Rs {p:ded_80ddb_cap_senior} if the patient is a senior citizen, less insurance received",
    "d_80e": "Interest paid in full, for {p:ded_80e_years} years from the first payment",
    "d_80ee": "Up to Rs {p:ded_80ee_cap}, over and above s.24(b)",
    "d_80eea": "Up to Rs {p:ded_80eea_cap}, over and above s.24(b)",
    "d_80eeb": "Up to Rs {p:ded_80eeb_cap}",
    "d_80g": "The whole or {p:ded_80g_half_pct}% of the donation by its category; some only within {p:ded_80g_qualifying_pct}% of adjusted total income",
    "d_80gg": "The least of Rs {p:ded_80gg_monthly} a month, {p:ded_80gg_income_pct}% of adjusted total income, and rent above {p:ded_80gg_rent_excess_pct}% of it",
    "d_80gga": "The donation in full; not where there is business income (s.80GGA(3))",
    "d_80ggb": "The contribution in full, if not paid in cash",
    "d_80ggc": "The contribution in full, if not paid in cash",
    "d_80jjaa": "{p:ded_80jjaa_pct}% of the additional employee cost, against business income only",
    "d_80m": "The dividend passed on to shareholders, up to the dividends received",
    "d_80tta": "Savings bank interest offered as income, up to Rs {p:ded_80tta_cap}; not for senior citizens",
    "d_80ttb": "Interest on deposits offered as income, up to Rs {p:ded_80ttb_cap}; senior citizens only",
    "d_80u": "A fixed amount: Rs {p:ded_80u}, or Rs {p:ded_80u_severe} for severe disability",
    "d_80p": "The amount claimed for the kind of society and of income (s.80P(2)); its conditions are not checked here",
    **{f"d_{k}": "The amount claimed, as certified by the accountant; its conditions are not checked here"
       for k in ("80ia", "80iab", "80iac", "80ib", "80iba", "80ic", "80ie", "80jja", "80la")},
}
# worked out from the bank interest entered under Income from Other Sources; nobody types these
VI_A_COMPUTED = {"d_80tta": "capped('80TTA', savings_interest)", "d_80ttb": "capped('80TTB', deposit_interest)"}
VI_A_ONCE = {"d_80d", "d_80dd", "d_80ddb", "d_80g", "d_80gg", "d_80u"}  # one schedule holds the whole claim and its limit


# The list of the drop-down (deductions.py): one row type for each item. No rule section: a row the regime does not allow
# stays on the sheet with 0, for the comparison of the regimes.
VI_A_ITEMS = [(d.node, "via_slot", d.label, I, dict(col=1, ins=True, st=d.statuses, sched=f"via_{d.k}", sec=d.ref)) for d in deductions.NODES.values()]
_OLD_80C = "rows('d_80c') + rows('d_80ccc') + rows('d_80ccd1') > 0"


def _via_options(key, section, sched):
    o = dict(col=1, ins=True, rule=section, sched=sched)
    if key in VI_A_COMPUTED:
        o.update(ins=False, nonzero=True, formula=VI_A_COMPUTED[key], help="From the bank interest under Income from Other Sources.",
                 col=2, when="savings_interest > 0 and not is_senior and rows('v_tta') == 0" if key == "d_80tta" else "deposit_interest > 0 and is_senior and rows('v_ttb') == 0")
    if key in ("d_80p", "d_80pa"):
        o.update(rule="", vis="old_only")
    if key in VI_A_NOT_AVAILABLE:
        o.update(na=VI_A_NOT_AVAILABLE[key], sched="", avail=VI_A_OPEN_TO.get(key, NOT_INDIVIDUAL))
    if key in VI_A_STATUSES:
        o["st"] = VI_A_STATUSES[key]
    if key == "d_80gga":
        o["when"] = "business == 0"  # s.80GGA(3)
    if key in VI_A_ONCE:
        o["max"] = 1
    if key in VI_A_WHY:
        o["why"] = VI_A_WHY[key]
    if key == "d_80cch":
        o["help"] = "Typed directly = the Central Government's contribution u/s 80CCH(2), allowed in both regimes."
    return o


VI_A_OTHER_KEYS = [k for k, *_ in VI_A_ROWS if k not in ("d_80g", "d_80gg")]

OS_ROWS = [
    ("os_bank_interest", "Bank Interest", S, "bank_interest", {"doc": "BANK_INTEREST_CERTIFICATE", "docreq": "recommended"}),
    ("os_dividends", "Dividends", I, "dividends", {}),
    ("os_dtaa", "DTAA income (only for Non-residents)", I, "", {"na": "Only for non-residents, who cannot use ITR-1. " + ITR2, "when": "is_non_resident"}),
    ("os_family_pension", "Family pension", S, "family_pension", {"max": 1, "st": IND}),
    ("os_gifts", "Gifts taxable u/s {sec}", I, "gifts", {"sec": "gift"}),
    ("os_special_rates", "Income taxable at special rates", I, "", {"na": ITR2}),
    ("os_interest", "Interest income", I, "interest_income", {"help": "Interest on bonds, income-tax refund, loans given etc."}),
    ("os_kvp", "KVP Interest", I, "kvp_interest", {"st": NOT_A_COMPANY}),
    ("os_minor_child", "Minor child's income:", S, "minor_child",
     {"help": "One row per child; Rs 1,500 per child exempt u/s 10(32) (old regime)", "st": IND, "inst": "Minor child"}),
    ("os_nsc", "NSC Interest", I, "nsc_interest", {"st": NOT_A_COMPANY}),
    ("os_other_person", "Other person's income", I, "other_person_income", {"help": "Income of spouse / others clubbed u/s 64", "st": NOT_A_COMPANY}),
    ("os_other", "Other:", I, "other_income", {}),
    ("os_rental", "Rental income: from land, building, plant & machinery, etc.", I, "os_rental", {}),
    ("os_revocable", "Income from revocable transfer u/s {sec}", I, "", {"sec": "revocable", "st": COMPANIES}),
    ("os_89a", "Section 89A - Income from retirement benefit a/c", I, "s89a", {"st": IND}),
    ("os_taxable_58", "Taxable income u/s 58, 59 & 56(2)(ix), (xii), (xiii)", I, "", {"na": ITR2}),
    ("os_winnings", "Winnings: Lotteries, Games, Betting", I, "", {"na": "Winnings are taxed at a special rate and cannot be reported in ITR-1. " + ITR2}),
]
OS_KEYS = [r[0] for r in OS_ROWS]


def _arrears(p, block, nonzero):
    return (f"{p}_arrears", block, "Add: Arrears / Unrealised rent received (Assessee's share)", I, dict(col=1, sec="hp_arrears", nonzero=nonzero,
        formula="entered - rupee(entered * param('hp_std_deduction_pct') / 100)", why="Taxed u/s 25A after a deduction of {p:hp_std_deduction_pct}%"))


def _letout(p, block, head, title, total, one):
    """Rows of a let-out property. A deemed let-out property has the same working."""
    rows = [
        (head, "house_property", title, H, dict(style="sub", heads=["let_out"])),
        (block, head, "Property-{n}:", R, dict(rep=True, ins=True, sched=f"property_{block}", inst=f"{one} {{n}}")),
        (f"{p}_gav", block, "Gross annual value (including co-owners' shares)", I, dict(col=1, sched="gav")),
        (f"{p}_municipal", block, "Less: Municipal taxes (including co-owners' shares)", I, dict(col=1,
            help="Only taxes actually paid by the owner during the year, as per the receipt")),
        (f"{p}_nav", block, "Net annual value (assessee's share)", C, dict(col=1, style="computed",
            formula=f"rupee(({p}_gav - {p}_municipal) * meta('share_pct', 100) / 100)",
            why="Gross annual value less municipal taxes paid, times the assessee's share")),
        (f"{p}_std", block, "Less: Standard deduction u/s {sec}", C, dict(col=1, sec="hp_std_deduction",
            formula=f"rupee(max({p}_nav, 0) * param('hp_std_deduction_pct') / 100)", why="{p:hp_std_deduction_pct}% of the net annual value")),
        (f"{p}_interest", block, "Interest on borrowings u/s {sec}: Assessee's share", I, dict(col=1, sec="hp_interest", sched="hp_interest",
            doc="HOME_LOAN_CERTIFICATE", docreq="recommended", why="Interest payable for the year in full: s.24(b) sets no limit for a let-out property")),
    ]
    rows.append(_arrears(p, block, nonzero=p != "lo"))  # entered in the house property form; a row of its own to type in only where it was one
    return rows + [
        (f"{p}_income", block, f"Income from {title.lower().replace('properties', 'property')}", C, dict(col=2, style="computed",
            formula=f"{p}_nav - {p}_std - {p}_interest + {p}_arrears",
            why="Net annual value less the standard deduction and interest, plus taxable arrears")),
        (total, head, f"Total of {title.lower()}", C, dict(hidden=True, formula=f"{p}_income")),
    ]


PRESUMPTIVE_FOREIGN = {
    "44b": "Shipping business: u/s 44B - Presumptive profits", "44bb": "Mineral oil services: u/s 44BB - Presumptive profits",
    "44bba": "Operation of aircraft: u/s 44BBA - Presumptive profits", "44bbb": "Turnkey power projects: u/s 44BBB - Presumptive profits",
    "44da": "Royalty / FTS through a permanent establishment: u/s 44DA",
}
SPECIAL_BUSINESS = [
    ("35ad", "35AD - Specified business profits", {}), ("commission", "Commission / Agency Business without books", {}),
    ("commission_adhoc", "Commission with adhoc deduction", {}), ("fno", "Futures & Options - without books of a/c", {}),
    ("firm", "Income from partnership firm", {"sched": "firm_income", "inst": "Income from partnership firm"}),
    ("profession", "Non-specified Profession without books of a/c", {"heads": ["profession"]}), ("speculation", "Speculation business profits", {}),
    ("44ae", "Transport business - u/s 44AE", {"st": NOT_A_COMPANY}),
]


def _others(label):
    return {status: label for status in NOT_INDIVIDUAL}


NODES = [
    # ---------------- Income from Salaries
    ("salaries", None, "Income from Salaries", H, dict(col=3, style="head", sched="", heads=["salary"],
        formula="max(total_salary - std_deduction - tax_on_employment - ent_allowance_total, 0) + pf_10_11_1 + pf_10_11_2 + pf_10_12_1 + pf_10_12_2",
        why="Total salary less the deductions u/s 16, plus taxable interest on provident fund contributions",
        itr="ITR1_IncomeDeductions.IncomeFromSal", help="Import a Form 16 with the arrow on this row.")),
    ("employer", "salaries", "Employer {n}", R, dict(rep=True, default=1, sched="employer_master", inst="Employer {n}",
        help="'...' opens the employer's details: name, TAN, period, category, regime used, TDS.")),
    # three ways to enter one employer's salary; a new employer starts on Form 16, where the return can use it
    ("sal_detail", "employer", "Salaries, allowances and perquisites", S, dict(col=1, ins=True, sched="salary_detail", one="salary route",
        doc="FORM_16", docreq="recommended")),
    ("sal_monthly", "employer", "Salary as per monthly table", S, dict(col=1, ins=True, sched="monthly_table", one="salary route",
        doc="FORM_16", docreq="recommended")),
    ("sal_form16", "employer", "Salary: as per Form 16 / Certificate (only for ITR-1 & 4)", S, dict(col=1, ins=True, sched="form16", one="salary route",
        default=1, forms=["ITR-1", "ITR-4"], doc="FORM_16", docreq="mandatory")),
    ("sal_89a", "employer", "Section 89A - Income from retirement benefit a/c", S, dict(col=1, ins=True, sched="s89a")),
    # was a row of its own; pension is now entered in "Salaries, allowances and perquisites". An amount typed earlier still counts
    ("pension", "employer", "Pension:", I, dict(col=1, nonzero=True, help="Entered in an earlier version. Clear it and enter the pension in "
        "'Salaries, allowances and perquisites'.")),
    ("total_salary", "employer", "Total salary", C, dict(col=2, style="computed",
        formula="pension + sal_detail + sal_monthly + sal_form16 + sal_89a", why="The rows above added up, exempt allowances already taken off", itr="ITR1_IncomeDeductions.GrossSalary")),
    ("pt_employer", "employer", "Tax on employment paid to this employer's state", I, dict(col=1, vis="old_only", sec="tax_on_employment",
        help="Auto-filled from Form 16 Part B (16(iii)) or the employer details.")),
    ("ent_allowance", "employer", "Entertainment allowance u/s {sec}", I, dict(col=1, vis="old_only", sec="entertainment_allowance", nonzero=True,
        formula="capped('16(ii)', entered) if is_govt_employer else 0",
        why="Government employees only: the least of the amount received, Rs {p:ent_allowance_cap} and {p:ent_allowance_pct}% of salary")),
    ("tds_salary", "employer", "TDS on salary", I, dict(col=1, hidden=True)),
    ("basic_da_block", "employer", "Basic + DA of this employer", C, dict(hidden=True,
        formula="out('sal_detail', 'basic_da') + out('sal_monthly', 'basic_da') + out('sal_form16', 'basic_da')")),
    ("exempt_allowances", "employer", "Allowances exempt u/s 10", C, dict(hidden=True, imp="SOURCE_CHECK",
        formula="out('sal_detail', 'exemptions') + out('sal_monthly', 'exemptions') + out('sal_form16', 'exemptions')")),
    ("std_deduction", "salaries", "Less: Standard deduction u/s {sec}", C, dict(col=1, mirror=2, sec="standard_deduction",
        formula="min(param('std_deduction_16ia'), max(total_salary, 0))", itr="ITR1_IncomeDeductions.DeductionUs16ia",
        why="Rs {p:std_deduction_16ia} or the salary, whichever is less; once for all employers together",
        help="Two Form 16s both showing it does not double it.")),
    ("tax_on_employment", "salaries", "Less: Tax on employment u/s {sec}", C, dict(col=1, mirror=2, vis="old_only", sec="tax_on_employment",
        formula="pt_employer", over="", why="Professional tax actually paid, of every employer", itr="ITR1_IncomeDeductions.ProfessionalTaxUs16iii")),
    ("ent_allowance_total", "salaries", "Less: Entertainment allowance u/s {sec}", C, dict(col=1, mirror=2, vis="old_only", nonzero=True,
        sec="entertainment_allowance", formula="ent_allowance", over="", why="What is allowed above, of every employer")),
    ("pf_interest", "salaries", "Interest on provident fund contributions", R, dict(style="sub",
        why="Taxable as far as it is earned on the employee's own contributions above the yearly limit",
        more="From 1 April 2021 the employee's own contributions above Rs {p:pf_own_contribution_limit} a year (Rs {p:pf_own_contribution_limit_no_employer} where the "
             "employer does not contribute) go to a separate taxable account, and its interest is taxed every year (Rule 9D). s.10(11) is the statutory fund (GPF), "
             "s.10(12) a recognised fund (EPF). First proviso: the ordinary limit. Second proviso: the employer does not contribute. "
             "ITR-1 and ITR-2 report this interest under Income from other sources, with the same four names; total income is the same.")),
    *[(f"pf_{key}_{n}", "pf_interest", f"Interest on PF contribution - {proviso} proviso to s.{{sec}}", I, dict(col=2, ins=True, sched="pf_interest", sec=ref,
        why=f"Interest on own contributions above Rs {{p:{limit}}} a year", itr=f"ITR1_IncomeDeductions.OthersInc:{act}({'i' * n}P)"))
      for key, act, ref in (("10_11", "10(11)", "pf_statutory"), ("10_12", "10(12)", "pf_recognised"))
      for n, proviso, limit in ((1, "first", "pf_own_contribution_limit"), (2, "second", "pf_own_contribution_limit_no_employer"))],

    # ---------------- Income from House Property: one picker for the three kinds of property
    ("house_property", None, "Income from House Property", H, dict(col=3, style="head", heads=["self_occupied", "let_out"],
        formula="sop_interest_allowed + sop_arrears + letout_income + deemed_income",
        why="The income of every property added up; a loss is shown here in full, before the set-off limit", itr="ITR1_IncomeDeductions.TotalIncomeOfHP")),
    ("sop_head", "house_property", "Self occupied properties", H, dict(style="sub", heads=["self_occupied"])),
    ("sop", "sop_head", "Property-{n}:", R, dict(rep=True, ins=True, max=2, sched="property_sop", inst="Self-occupied property {n}")),
    ("sop_nav", "sop", "Net annual value: NIL", H, dict()),
    ("sop_interest", "sop", "Interest on borrowed capital", I, dict(col=1, vis="old_only", sec="hp_interest", sched="hp_interest",
        doc="HOME_LOAN_CERTIFICATE", docreq="recommended")),
    ("sop_int_low", "sop", "Interest subject to the Rs {p:hp_sop_interest_cap_pre1999} limit", C, dict(hidden=True, vis="old_only",
        formula="sop_interest if meta('loan_pre_1999') else out('sop_interest', 'low_cap')")),
    _arrears("sop", "sop", nonzero=True),
    ("sop_income", "sop", "Income from this house", C, dict(col=1, style="computed", over="", formula="sop_arrears - own_house_interest()",
        why="The annual value is nil, so the interest allowed is a loss. The limit of s.24(b) is one for all self-occupied houses, the first house first")),
    ("sop_interest_allowed", "sop_head", "Less: Interest u/s {sec} (self-occupied, aggregate limit)", C, dict(col=2, vis="old_only",
        sec="hp_interest", over="minus", why="Interest paid, up to Rs {p:hp_sop_interest_cap} for all self-occupied properties together (second proviso to s.24(b))",
        more="The annual value of a self-occupied house is nil, so its interest is the whole loss. s.24(b) allows at most Rs {p:hp_sop_interest_cap}, and Rs "
             "{p:hp_sop_interest_cap_pre1999} for a loan before 1-4-1999, for repairs, or where the house took more than {p:hp_completion_years} years to build. "
             "What is above the limit is not a loss at all: it is neither set off nor carried forward.",
        formula="0 - min(min(sop_int_low, param('hp_sop_interest_cap_pre1999')) + sop_interest - sop_int_low, param('hp_sop_interest_cap'))")),
    *_letout("lo", "letout", "letout_head", "Let-out properties", "letout_income", "Let-out property"),
    *_letout("dlo", "deemed", "deemed_head", "Deemed let-out properties", "deemed_income", "Deemed let-out property"),
    ("hp_pass_through", "house_property", "Pass through income (ss. 115UA / 115UB: REIT, InvIT, AIF)", I, dict(col=1, ins=True,
        na="Pass through income is reported in Schedule PTI, which ITR-1 does not have. " + ITR2)),

    # Loss from house property against the other heads: the loss (above), the limit, and what is carried forward
    ("hp_setoff_disallowed", "house_property", "House property loss - current year set off not allowed - s.{sec}", C, dict(col=3, nonzero=True, sec="hp_loss_setoff",
        names={f"{s}/new": "House property loss - current year set off not allowed - s.115BAC(2)" for s in NEW_AND_OLD},
        formula="max(0 - house_property - param('hp_loss_setoff_limit'), 0)",
        why={"": "The loss above Rs {p:hp_loss_setoff_limit}, which is all that may be set off against other heads in a year",
             "new": "Under s.115BAC no loss from house property is set off against another head"})),
    ("hp_loss_cf", "house_property", "House property loss carried forward - s.{sec}", C, dict(col=1, nonzero=True, style="computed", sec="hp_loss_cf",
        formula="max(0 - house_property, 0) - min(max(0 - hp_setoff, 0), max(max(salaries, 0) + business + biz_setoff_disallowed + capital_gains + other_sources, 0)) "
                "if param('hp_loss_carry_forward') == 1 else 0",
        why="The loss that other income of this year did not absorb; set off only against house property income of the next {p:loss_carry_forward_years} years")),

    # ---------------- Business or Profession: net figures
    ("business", None, "Profits and gains of Business or Profession", H, dict(col=3, style="head", heads=ANY_BUSINESS, fold=IND, why="Every business added up, less depreciation",
        formula=" + ".join(["biz_44ad", "biz_44ada", *(f"biz_{k}" for k in PRESUMPTIVE_FOREIGN), *(f"biz_{k}" for k, *_ in SPECIAL_BUSINESS),
                            "biz_adjusted"]) + " - biz_depreciation")),
    ("biz_44ad", "business", "Business: Presumptive profits u/s 44AD", I, dict(col=2, st=PRESUMPTIVE, heads=["business"])),
    ("biz_44ada", "business", "Profession: u/s 44ADA - Presumptive profits", I, dict(col=2, st=PRESUMPTIVE, heads=["profession"],
        help="Individuals and firms (s.44ADA, from A.Y. 2022-23). Whether an HUF may use it is disputed: have a CA confirm")),
    # on the sheet only where the head is closed: its rows are spread among those of a business, so this line says it for them
    ("biz_profession_closed", "business", "Profession", H, dict(style="sub", heads=["profession"], when="0 == 1")),
    *[(f"biz_{k}", "business", label, I, dict(col=2, st=FOREIGN, heads=["business"], help="Enter the deemed profit, not the receipts")) for k, label in PRESUMPTIVE_FOREIGN.items()],
    ("biz_special", "business", "Special Business", R, dict(heads=["special_business"])),
    *[(f"biz_{k}", "biz_special", label, I, dict(col=2, ins=True, **o)) for k, label, o in SPECIAL_BUSINESS],
    ("biz_n", "business", "Other business or profession: net figures", H, dict(style="sub", heads=["business", "profession"],
        names={s: "Other business: net figures" for s in CLOSED_HEADS["profession"][0]})),
    ("biz_profit", "biz_n", "Net Profit Before Tax as per P & L a/c", I, dict(col=1)),
    ("biz_add", "biz_n", "Add: Inadmissible expenses & Income not included", I, dict(col=1)),
    ("biz_less", "biz_n", "Less: Deductible expenditure & income to be excluded", I, dict(col=1)),
    ("biz_adjusted", "biz_n", "Adjusted profit", C, dict(col=2,
        formula="biz_profit + biz_add - biz_less", over="", why="Net profit plus additions, less deductions")),
    ("biz_depreciation", "business", "Less: Depreciation as per IT Act", I, dict(col=2, heads=ANY_BUSINESS)),
    # A loss of the year is set off against every other head but salary. A house property loss goes against salary first, which
    # leaves the most room for this one.
    ("biz_setoff_disallowed", "business", "Business loss not set off against salary - s.71(2A)", C, dict(col=3, nonzero=True, st=IND,
        formula="max(0 - business - max(capital_gains + other_sources + max(hp_setoff, 0) - max(0 - hp_setoff - max(salaries, 0), 0), 0), 0)",
        why="A business loss is never set off against salary. What the other income did not absorb is carried forward for {p:loss_carry_forward_years} years (s.72)",
        more="Unabsorbed depreciation is part of this loss. It is carried forward without a limit of years (s.32(2)).")),

    # ---------------- Capital Gains: fixed rows, no picker
    ("capital_gains", None, "Capital Gains", H, dict(col=3, style="head", heads=["ltcg", "stcg"], formula="ltcg_112a", why="Long-term gains u/s 112A")),
    ("cg_ltcg_1", "capital_gains", "LTCG-1", I, dict(col=1, na=ITR2, heads=["ltcg"])),
    ("ltcg_112a", "capital_gains", "Long Term Capital Gain u/s {sec}", I, dict(col=1, heads=["ltcg"], sec="ltcg_112a", sched="ltcg_112a",
        formula="max(entered, 0)", why="Sale consideration less cost and expenses, all scrips together; a loss counts as nil here", help="ITR-1 only if up to Rs 1,25,000 and no other capital gains or losses")),
    ("cg_ltcg_auto", "capital_gains", "Long-term Capital gain from Auto-classification table", I, dict(col=1, na=ITR2, heads=["ltcg"])),
    ("cg_stcg_1", "capital_gains", "STCG-1", I, dict(col=1, na=ITR2, heads=["stcg"])),
    ("cg_auto", "capital_gains", "Auto-classification of STCG / LTCG", I, dict(col=1, na=ITR2, heads=["ltcg", "stcg"])),

    # ---------------- Other Sources
    ("other_sources", None, "Income from other sources", H, dict(col=3, style="head", heads=["other_sources"],
        formula=" + ".join([*OS_KEYS, "os_115a"]), why="The rows below added up", itr="ITR1_IncomeDeductions.IncomeOthSrc")),
    ("os_slot", "other_sources", "", R, dict()),
    *[(k, "os_slot", lbl, t, dict(col=1, ins=True, sched=sc, **o)) for k, lbl, t, sc, o in OS_ROWS],
    ("os_115a", "other_sources", "Royalty / Fees for technical services u/s {sec}: gross amount", I, dict(col=1, sec="royalty_fts", st=FOREIGN,
        help="Taxed on the gross amount, without deductions. Where the treaty rate is lower, that rate is not applied here")),
    ("savings_interest", None, "Savings interest", C, dict(hidden=True, formula="out('os_bank_interest', 'savings')")),
    ("deposit_interest", None, "Deposit interest", C, dict(hidden=True, formula="out('os_bank_interest', 'deposits')")),

    ("trust_exempt", None, "Less: Income exempt u/s 11, 12 or 10(23C)", I, dict(col=2, st=[TRUST],
        why="Taken off the income entered above; what is left is taxed as the income of an association of persons (s.164(2))",
        help="Worked out outside the software: income applied or accumulated u/s 11, gifts to the corpus, income of an approved institution u/s 10(23C). Its conditions are not checked here")),
    ("bf_losses", None, "Brought forward losses set off", I, dict(col=2, sched="bf_losses", help="Not allowed in ITR-1")),
    ("hp_setoff", None, "House property after set-off limit", C, dict(hidden=True,
        formula="house_property + hp_setoff_disallowed")),
    ("gti", None, "Gross Total Income", C, dict(col=3, style="total",
        formula="max(max(salaries, 0) + hp_setoff + business + biz_setoff_disallowed + capital_gains + other_sources - trust_exempt - bf_losses, 0)",
        why="The heads of income added up, less brought forward losses",
        itr="ITR1_IncomeDeductions.GrossTotIncome")),

    # ---------------- Chapter VI-A
    ("chapter_via", None, "Deductions under Chapter VI-A", H, dict(col=3, style="head", formula="via_total", why="The deductions below, limited to gross total income other than income taxed at special rates",
        itr="ITR1_IncomeDeductions.DeductUndChapVIA.TotalChapVIADeductions")),
    ("via_slot", "chapter_via", "", R, dict()),
    *[(k, "via_slot", lbl, t, _via_options(k, sec, sc)) for k, lbl, sec, t, sc in VI_A_ROWS],
    *VI_A_ITEMS,
    ("via_80c", "chapter_via", "Investment u/s 80C, CCC, CCD", R, dict(style="sub", vis="old_only", st=IND_HUF, when=_OLD_80C)),  # rows of before the list
    ("d_80c", "via_80c", "Deductions u/s 80C", I, dict(col=1, ins=True, sched="list_80c", imp="SOURCE_CHECK", doc="LIC_PREMIUM_RECEIPT", docreq="recommended")),
    ("d_80ccc", "via_80c", "Pension fund contribution u/s 80CCC", I, dict(col=1, ins=True, sched="ded_80ccc", st=IND)),
    ("d_80ccd1", "via_80c", "NPS contribution u/s 80CCD", I, dict(col=1, ins=True, rule="80CCD(1)", sched="ded_80ccd1", st=IND,
        why="Capped at {p:ded_80ccd1_salary_pct}% of Basic + DA, or {p:ded_80ccd1_income_pct}% of gross total income if not an employee")),
    ("group_80cce", "via_80c", "Allowed u/s {sec} (aggregate limit)", C, dict(col=2, sec="group_80cce",
        formula="min(d_80c + d_80ccc + d_80ccd1, param('cap_80cce'))",
        why="80C + 80CCC + 80CCD(1) together, up to Rs {p:cap_80cce}")),
    ("salary_basic_da", None, "Salary (basic + DA) for 80CCD", C, dict(hidden=True, formula="basic_da_block")),
    # the list in three parts: one sum of all its rows would be nested deeper than the formula reader allows
    *[(f"via_list_{n + 1}", None, "Chapter VI-A list, part " + str(n + 1), C, dict(hidden=True, formula=" + ".join(deductions.FIRST[n::3]))) for n in range(3)],
    ("via_others_total", None, "Chapter VI-A other than 80G / 80GG", C, dict(hidden=True, formula=" + ".join([*VI_A_OTHER_KEYS, "via_list_1", "via_list_2", "via_list_3"]))),
    ("adjusted_ti_80gg", None, "Adjusted total income for 80GG", C, dict(hidden=True,
        formula="gti - ltcg_112a - os_115a - group_80cce - via_others_total")),
    ("adjusted_gti_80g", None, "Adjusted gross total income for 80G", C, dict(hidden=True,
        formula="gti - ltcg_112a - os_115a - group_80cce - via_others_total - d_80gg - v_gg")),
    ("via_total", None, "Total Chapter VI-A", C, dict(hidden=True,
        formula=f"min(group_80cce + via_others_total + d_80gg + d_80g + {' + '.join(deductions.RENT_NODES + deductions.DONATION_NODES)}, max(gti - ltcg_112a - os_115a, 0))")),

    # ---------------- Total income and the tax ladder
    ("total_income_exact", None, "Total Income", C, dict(col=3, style="total", formula="max(gti - via_total, 0)", why="Gross total income less the deductions under Chapter VI-A")),
    ("total_income", None, "Total income (rounded u/s {sec})", C, dict(col=3, style="total", sec="round_total_income",
        formula="round288a(total_income_exact)", itr="ITR1_IncomeDeductions.TotalIncome",
        why="Rounded to the nearest ten rupees; tax is worked out on this figure")),
    ("agri_income", None, "Agricultural Income:", I, dict(col=1, st=SLAB_RATED, help="For rate purposes only. ITR-1: up to Rs 5,000.")),
    ("tax_rate", None, "Tax rate - computed u/s {sec} by default", H, dict(style="total", sec="new_regime",
        old_label="Tax rate - normal rates (opted out of section 115BAC)",
        names={**{s: f"Tax rate - {{rate}}% on all income of {WITH_ARTICLE[s]}" for s in ONE_RATE}, COOP: "Tax rate - slab rates of a co-operative society",
               f"{DOMESTIC_CO}/115BAA": "Tax rate - {rate}% u/s 115BAA (needs Form {t:regime_form})",
               **{f"{s}/new": "Tax rate - maximum marginal rate: {rate}% on all income, section {sec}" for s in AT_MMR},
               **{f"{s}/old": "Tax rate - maximum marginal rate: {rate}% on all income (opted out of section 115BAC)" for s in AT_MMR}},
        help="Filing regime is chosen at the top of the sheet. Changing it recomputes everything.")),
    ("normal_income", None, "Income at normal rates", C, dict(hidden=True, formula="max(total_income - ltcg_112a - os_115a, 0)")),
    ("tax_normal", None, "Tax at normal rates", C, dict(col=1, formula="tax_on_normal(normal_income, agri_income)",
        why={"": "Slab rates of this regime on total income other than gains u/s 112A",
             COOP: "Slab rates of a co-operative society on total income other than gains u/s 112A",
             **{s: "{rate}% of total income other than income taxed at special rates" for s in (*ONE_RATE, *AT_MMR)}},
        names={s: "Tax @ {rate}%" for s in (*ONE_RATE, *AT_MMR)})),
    ("tax_115a", None, "Tax on royalty / FTS u/s {sec} @ {p:royalty_fts_115a_rate}%", C, dict(col=1, sec="royalty_fts", st=FOREIGN,
        formula="royalty_tax(os_115a)", why="{p:royalty_fts_115a_rate}% of the gross amount, without deductions")),
    ("tax_112a", None, "Tax on LTCG u/s {sec} @ {p:ltcg_112a_rate}% above Rs {p:ltcg_112a_exemption}", C, dict(col=1, sec="ltcg_112a", nonzero=True,
        formula="ltcg112a_tax(min(ltcg_112a, total_income_exact), normal_income)", why="{p:ltcg_112a_rate}% of the excess of 112A gains over Rs {p:ltcg_112a_exemption}",
        help="A resident individual or HUF first uses up any basic exemption left over from other income")),
    ("rebate_87a", None, "Less: Rebate u/s {sec}", C, dict(col=1, sec="rebate", st=IND, formula="rebate87a(total_income, tax_normal)",
        why={"": "The tax at normal rates, up to Rs {p:rebate_87a_max}, if total income is not above Rs {p:rebate_87a_income_limit}; residents only"},
        more="The rebate is never set against tax on gains u/s 112A. In the new regime there is marginal relief just above the limit: the tax at normal rates is "
             "not more than the income above Rs {p:rebate_87a_income_limit@new}. The old regime has none.",
        itr="ITR1_TaxComputation.Rebate87A")),
    ("tax_after_rebate", None, "Tax after rebate", C, dict(col=2, style="computed", formula="tax_normal + tax_115a + tax_112a - rebate_87a", why={"": "Tax at normal and special rates, less the rebate", **_others("Tax at normal and special rates")},
        names=_others("Tax before surcharge and cess"))),
    ("surcharge", None, "Add: Surcharge", C, dict(col=1, nonzero=True, formula="surcharge_amount(total_income, min(ltcg_112a, total_income_exact), agri_income, os_115a)",
        why={"": "{x:surcharge_rate}% of the tax, because total income is above Rs {x:surcharge_above}",
             f"{DOMESTIC_CO}/115BAA": "{p:surcharge_rate_1}% of the tax, whatever the income",
             **{s: "{p:surcharge_flat_rate}% of the tax, whatever the income: part of the maximum marginal rate (s.2(29C)). To go by the amount of income "
                   "(ITAT Special Bench, April 2025), type that figure here" for s in AT_MMR}},
        more="Marginal relief: just above a threshold, tax and surcharge together do not exceed the tax at the threshold by more than the income above it. The maximum "
             "marginal rate has no thresholds and so no relief. For individuals, "
             "HUFs, associations, bodies and trusts the surcharge on tax on gains u/s 112A has a ceiling of its own.",
        names={f"{DOMESTIC_CO}/115BAA": "Add: Surcharge @ {p:surcharge_rate_1}%", **{s: "Add: Surcharge @ {p:surcharge_flat_rate}%" for s in AT_MMR}})),
    ("cess", None, "Add: Health and Education Cess", C, dict(col=1, formula="(tax_after_rebate + surcharge) * param('cess_rate') / 100", why="{p:cess_rate}% of tax plus surcharge",
        itr="ITR1_TaxComputation.EducationCess")),
    ("tax_on_total_income", None, "Tax on total income", C, dict(col=3, style="total", formula="tax_after_rebate + surcharge + cess", why="Tax plus surcharge plus cess",
        itr="ITR1_TaxComputation.GrossTaxLiability")),
    # One block for both minimum taxes: section, rate, floor and credit section come from the rule table for the status
    ("min_tax_claimed", None, "Deductions that bring in the minimum tax", C, dict(hidden=True, formula=" + ".join([*PART_C, *deductions.PART_C]))),
    ("min_tax_head", None, "{t:min_tax_name} u/s {t:min_tax_section}", H, dict(style="sub",
        when="param('min_tax_show_always') == 1 or min_tax_claimed > 0",
        why="Charged only if it is more than the tax above",
        more="The minimum tax is compared with the tax on total income. If it is higher, the excess is added to the tax and becomes a credit u/s {t:min_tax_credit_section}, "
             "used in a later year in which the ordinary tax is higher. Where the law excludes the assessee, the block stays on the sheet with the reason.")),
    ("amt_other_claimed", "min_tax_head", "Deductions u/s 10AA and 35AD already taken in the business figures", I, dict(col=1,
        when="text_is('min_tax_excluded', '') and text_is('min_tax_base', 'ATI')", help="35AD: net of the depreciation otherwise allowable")),
    ("mat_book_profit", "min_tax_head", "Book profit u/s {t:min_tax_section}", I, dict(col=1,
        when="text_is('min_tax_excluded', '') and text_is('min_tax_base', 'BOOK')")),
    ("min_tax_base", "min_tax_head", "Adjusted total income", C, dict(col=1, when="text_is('min_tax_excluded', '')", style="computed",
        why={"": "Total income plus the deductions that bring in the minimum tax", DOMESTIC_CO: "The book profit entered above", FOREIGN_CO: "The book profit entered above"},
        names={DOMESTIC_CO: "Book profit", FOREIGN_CO: "Book profit"},
        formula="mat_book_profit if text_is('min_tax_base', 'BOOK') else total_income + min_tax_claimed + amt_other_claimed")),
    ("min_tax", "min_tax_head", "{t:min_tax_name} @ {p:min_tax_rate}%", C, dict(col=1, when="text_is('min_tax_excluded', '')",
        formula="max(min_tax_base, 0) * param('min_tax_rate') / 100",
        why={"": "{p:min_tax_rate}% of the adjusted total income", DOMESTIC_CO: "{p:min_tax_rate}% of the book profit", FOREIGN_CO: "{p:min_tax_rate}% of the book profit"})),
    ("min_tax_charges", "min_tax_head", "Add: Surcharge and cess", C, dict(col=1, when="text_is('min_tax_excluded', '')",
        formula="min_tax_charges(min_tax_base, min_tax)", why="Surcharge by the band that income falls in, and cess at {p:cess_rate}%")),
    ("min_tax_excess", "min_tax_head", "Excess over the tax on total income (credit u/s {t:min_tax_credit_section} carried forward)", C, dict(col=2,
        when="text_is('min_tax_excluded', '')", formula="max(min_tax + min_tax_charges - tax_on_total_income, 0) "
        "if min_tax_arises(min_tax_base, min_tax_claimed + amt_other_claimed) else 0",
        why="Minimum tax with surcharge and cess, less the tax on total income; nil if that tax is higher")),
    ("min_tax_credit", "min_tax_head", "Less: Credit u/s {t:min_tax_credit_section} brought forward and used", I, dict(col=2, sched="tax_credit",
        when="text_is('min_tax_excluded', '')", formula="min(entered, max(tax_on_total_income - min_tax - min_tax_charges, 0))",
        why="Up to the amount by which the tax on total income exceeds the minimum tax")),
    ("relief_head", None, "Relief u/s 89 to 91", H, dict(style="sub", names=_others("Relief u/s 90 to 91"))),
    ("relief_89_arrears", "relief_head", "Relief u/s 89 - Arrears of Salary / Family pension", S, dict(col=1, st=IND, sched="relief89", doc="FORM_10E", docreq="mandatory",
        help="The arrears come from the salary. Enter the years they belong to, with the total income and the regime of each.")),
    ("relief_89_commutation", "relief_head", "Relief u/s 89 - Commutation of Pension", S, dict(col=1, st=IND, sched="relief89_pension", doc="FORM_10E", docreq="mandatory",
        help="The commuted pension comes from the salary. Enter the total income and the regime of the years before.")),
    ("relief_89_compensation", "relief_head", "Relief u/s 89 - Compensation on Termination", S, dict(col=1, st=IND, sched="relief89_compensation", doc="FORM_10E", docreq="mandatory",
        help="Not worked out yet: the rule waits for the CA.")),
    ("relief_89_gratuity", "relief_head", "Relief u/s 89 - Gratuity", S, dict(col=1, st=IND, sched="relief89_gratuity", doc="FORM_10E", docreq="mandatory",
        help="The taxable gratuity comes from the salary. Enter the total income and the regime of the years before.")),
    ("relief_90_91", "relief_head", "Relief u/s 90 to 91", S, dict(col=1, sched="relief_90_91",
        help="Foreign tax credit. Form 67 is mandatory. Not allowed in ITR-1.")),
    ("relief_total", None, "Total relief (not more than the tax)", C, dict(col=2, style="computed",
        formula="min(relief_89_arrears + relief_89_commutation + relief_89_compensation + relief_89_gratuity + relief_90_91, tax_on_total_income)",
        why="The reliefs above added up, not more than the tax on total income",
        itr="ITR1_TaxComputation.Section89")),
    ("net_tax_liability", None, "Net tax liability", C, dict(col=3, style="total", formula="tax_on_total_income + min_tax_excess - min_tax_credit - relief_total",
        why="Tax on total income plus any excess of the minimum tax, less credit and relief",
        imp="SOURCE_CHECK",
        itr="ITR1_TaxComputation.NetTaxLiability")),
    ("tds_tcs", None, "TDS / TCS:", S, dict(col=1, sched="tds_tcs", itr="TaxPaid.TaxesPaid.TDS")),
    ("advance_tax", None, "Advance Tax", S, dict(col=1, sched="advance_tax", itr="TaxPaid.TaxesPaid.AdvanceTax")),
    ("total_prepaid", None, "Total prepaid taxes", C, dict(col=2, style="computed", formula="tds_tcs + advance_tax", why="TDS / TCS plus advance tax")),
    ("balance_tax", None, "Balance Tax", C, dict(col=3, style="total", formula="net_tax_liability - total_prepaid", why="Net tax liability less total prepaid taxes")),
    ("interest_234a", None, "Interest u/s {sec}", C, dict(col=2, tint=True, sec="interest_234a",
        formula="interest234a(balance_tax)",
        why="{p:interest_234_rate}% a month or part of a month on the balance tax, after the due date {x:due_date} until filing on {x:filing_date}: {x:months_234a} month(s)", itr="ITR1_TaxComputation.IntrstPay.IntrstPayUs234A")),
    ("interest_234b", None, "Interest u/s {sec}", C, dict(col=2, tint=True, sec="interest_234b",
        formula="interest234b(net_tax_liability - tds_tcs, advance_tax)",
        why="{p:interest_234_rate}% a month from 1 April until filing ({x:months_234b} month(s)), if advance tax is below {p:interest_234b_min_paid_pct}% of the tax after TDS / TCS",
        help="None if that tax is below Rs {p:advance_tax_threshold}, or for a resident senior citizen without business income", itr="ITR1_TaxComputation.IntrstPay.IntrstPayUs234B")),
    ("interest_234c", None, "Interest u/s {sec}", C, dict(col=2, tint=True, sec="interest_234c",
        formula="interest234c(advance_tax)", sched="statement_234c",
        why="{p:interest_234_rate}% a month on what each advance tax instalment fell short; '...' shows the four instalments", itr="ITR1_TaxComputation.IntrstPay.IntrstPayUs234C")),
    ("fee_234f", None, "Fee u/s {sec}", C, dict(col=2, tint=True, sec="fee_234f", formula="fee234f(total_income, trust_exempt)",
        why="Rs {p:fee_234f} if filed after {x:due_date}; Rs {p:fee_234f_small} where total income is not above Rs {p:fee_234f_small_income_limit}",
        itr="ITR1_TaxComputation.IntrstPay.LateFilingFee234F")),
    ("fee_234i", None, "Fee u/s {sec}", C, dict(col=2, tint=True, nonzero=True, sec="fee_234i", formula="fee234i(total_income)",
        why="Revised return filed after {x:fee_234i_from}: Rs {p:fee_234i}, or Rs {p:fee_234i_small} where total income is not above Rs {p:fee_234i_small_income_limit}",
        itr="ITR1_TaxComputation.IntrstPay.FeeFurnish234I")),
    ("net_tax_payable", None, "Net tax payable", C, dict(col=3, style="total", formula="balance_tax + interest_234a + interest_234b + interest_234c + fee_234f + fee_234i",
        why="Balance tax plus interest u/s 234A, 234B and 234C plus fees u/s 234F and 234-I")),
    ("sa_tax", None, "Self-assessment tax paid", S, dict(col=1, sched="sa_tax", itr="TaxPaid.TaxesPaid.SelfAssessmentTax")),
    ("balance_payable", None, "Balance tax payable", C, dict(col=3, style="total", neg_label="Refund due",
        formula="round288b(net_tax_payable - sa_tax)", why="Net tax payable less self-assessment tax, rounded to the nearest ten rupees u/s {sec}",
        sec="round_tax", itr="TaxPaid.BalTaxPayable")),
    ("exempt_income", None, "Incomes fully exempt", S, dict(col=1, sched="exempt_income", help="Reported in Schedule EI; not taxed")),
    ("footnotes", None, "Footnotes / Pending issues", H, dict(sched="issues")),
    ("documents_list", None, "List of documents", H, dict(sched="documents")),
]
