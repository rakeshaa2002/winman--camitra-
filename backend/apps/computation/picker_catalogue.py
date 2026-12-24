"""
What the pickers INSIDE schedules offer (levels 2 and 3). Read by `manage.py seed_sheet`, which stores every line as a
sheet_node row (slot = node_type picker_slot, option = node_type option); the running application offers what the
database says. The row pickers of the sheet itself (level 1) are in sheet_seed.py.

SLOTS[slot] = (title, [(kind, label, options)]).
Options: vis (regime_visibility), sched (calculator / sub-schedule behind the row's "..."), doc (required document),
na (seeded only: why it cannot be used yet). Order here does not matter: pickers are always alphabetical.

ROWS[slot] = {kind: label}: rows a block can hold that its picker does not offer. Either the form always shows them
(Basic Salary), or an earlier version of the form offered them and saved returns still have them.
"""
OLD = {"vis": "old_only"}
ITR2 = "Needs ITR-2. This version prepares ITR-1 only."
ITR3 = "Not in this version: the sheet takes the total."


def _o(*pairs, **common):
    return [(k, label, dict(common)) for k, label in pairs]


SLOTS = {
    # ---------------------------------------------------------------- Salaries, allowances and perquisites
    "salary_detail.s17_1": ("Salary Income", [
        ("advance_salary", "Advance Salary", {}),
        ("commission_turnover", "Any other Remuneration treated as salary for HRA", {}),
        ("commission", "Commission", {}),
        ("commutation", "Commutation of Pension", {"sched": "calc_pension"}),
        ("rule_11", "Deemed income - Rule 11 of Part A of Fourth Schedule", {}),
        ("rule_6", "Deemed income - Rule 6 of Part A of Fourth Schedule", {}),
        ("nps_employer", "Employer's contribution to NPS", {}),
        ("fees", "Fees", {}),
        ("gratuity", "Gratuity", {"sched": "calc_gratuity"}),
        ("leave_retirement", "Leave encashment at the time of retirement", {"sched": "calc_leave"}),
        ("leave_salary", "Leave encashment during employment", {}),
        ("annuity_pension", "Pension", {}),
    ]),
    "salary_detail.allowances": ("Allowances", [
        ("academic", "Academic / research allowance - 10(14)(i)", {}),
        ("arrears", "Arrears of salary", {}),
        ("bonus", "Bonus", {}),
        ("children", "Children education allowance - 10(14)(ii)", OLD),
        ("conveyance", "Conveyance allowance for duties - 10(14)(i)", {}),
        ("daily", "Daily allowance - 10(14)(i)", {}),
        ("da_other", "Dearness allowance not forming part of salary", {}),
        ("entertainment", "Entertainment allowance", {}),
        ("family", "Family allowance", {}),
        ("medical", "Fixed medical allowance", {}),
        ("helper", "Helper allowance - 10(14)(i)", {}),
        ("hostel", "Hostel allowance - 10(14)(ii)", OLD),
        ("hra", "House Rent Allowance", {"sched": "calc_hra_months", "doc": "RENT_AGREEMENT"}),
        ("lta", "Leave travel concession - 10(5)", {**OLD, "sched": "calc_lta"}),
        ("special", "Other special allowance", {}),
        ("transport", "Transport allowance - 10(14)(ii)", {}),
        ("tour", "Travel on tour or transfer - 10(14)(i)", {}),
        ("uniform", "Uniform allowance - 10(14)(i)", {}),
    ]),
    "salary_detail.s17_2": ("Perquisites", [
        ("accretion", "Annual accretion on excess PF / superannuation / NPS contribution", {}),
        ("servants", "Domestic servants", {}),
        ("superannuation", "Employer contribution to approved superannuation above Rs 1,50,000", {}),
        ("retirement_excess", "Employer contribution to PF + superannuation + NPS above Rs {p:retirement_contrib_limit}", {}),
        ("esop", "ESOP / sweat equity - Rule 3(8)", {"sched": "calc_esop"}),
        ("education", "Free or concessional education", {}),
        ("utilities", "Gas, electricity, water", {}),
        ("loan", "Interest-free or concessional loan - Rule 3(7)(i)", {"sched": "calc_loan"}),
        ("medical", "Medical facilities", {}),
        ("car", "Motor car - Rule 3(2)", {"sched": "calc_car"}),
        ("other", "Other perquisite", {}),
        ("accommodation", "Rent-free or concessional accommodation - Rule 3(1)", {"sched": "calc_accommodation"}),
    ]),
    "salary_detail.s17_3": ("Profit in lieu of salary", _o(
        ("compensation", "Compensation on termination or modification of employment"),
        ("keyman", "Keyman insurance policy proceeds"),
        ("unrecognised_pf", "Payment from unrecognised provident fund"),
        ("retrenchment", "Retrenchment compensation - exemption u/s 10(10B)"),
        ("pre_post", "Sum received before joining or after cessation"),
        ("vrs", "VRS receipts - exemption u/s 10(10C)"),
    )),
    "salary_detail.exempt_perqs": ("Less: Exempt Perquisites", _o(
        ("abroad", "Government employee posted abroad - 10(7)"),
        ("other", "Other exempt perquisite"),
        ("tax_paid", "Tax on non-monetary perquisites paid by the employer - 10(10CC)"),
    )),
    # ---------------------------------------------------------------- Salary: as per Form 16 / Certificate
    "form16.salary": ("Salary details", _o(
        ("allowances", "Allowances u/s 17(1)"), ("s17_3", "Profit in lieu of salary u/s 17(3)"), ("s17_1", "Salary u/s 17(1)"),
        ("s17_2", "Value of perquisites u/s 17(2)"))),
    "form16.exemptions": ("Exemptions", _o(
        ("other", "Any other exemption u/s 10"), ("children", "Children education and hostel allowance - 10(14)(ii)"),
        ("commuted_pension", "Commuted value of pension - 10(10A)"), ("duty_other", "Helper, academic and uniform allowance - 10(14)(i)"),
        ("gratuity", "Death-cum-retirement gratuity - 10(10)"), ("hra", "House rent allowance - 10(13A)"),
        ("leave", "Leave encashment - 10(10AA)"), ("lta", "Leave travel concession - 10(5)"),
        ("retrenchment", "Retrenchment compensation - 10(10B)"), ("duty", "Tour, daily and conveyance allowance - 10(14)(i)"),
        ("transport", "Transport allowance, employee with disability - 10(14)(ii)"), ("vrs", "VRS receipts - 10(10C)"))),
    "form16.exempt_perqs": ("Exempt Perquisites", _o(
        ("abroad", "Government employee posted abroad - 10(7)"),
        ("other", "Other exempt perquisite"),
        ("tax_paid", "Tax on non-monetary perquisites paid by the employer - 10(10CC)"),
    )),
    # ---------------------------------------------------------------- House property
    "gav.items": ("Gross annual value working", _o(
        ("actual_rent", "Actual rent received or receivable"), ("fair_rent", "Fair rent"),
        ("municipal_value", "Municipal value"), ("standard_rent", "Standard rent (where rent control applies)"),
        ("unrealised_rent", "Unrealised rent not received"),
    )),
    "hp_interest.loans": ("Loans", _o(
        ("acquisition", "Loan for purchase or construction"),
        ("repair", "Loan for repairs, renewal or reconstruction"),
        doc="HOME_LOAN_CERTIFICATE",
    )),
    # ---------------------------------------------------------------- Capital gains
    "ltcg_112a.scrips": ("Shares and units sold (STT paid)", _o(
        ("equity", "Listed equity share"), ("mf", "Unit of an equity-oriented mutual fund"),
        ("trust", "Unit of a business trust"),
    )),
    "cg.assets": ("Asset type", _o(
        ("land", "Land or building"), ("unlisted", "Unlisted shares"), ("listed_non_stt", "Listed shares - non-STT"),
        ("bonds", "Bonds and debentures"), ("debt_mf", "Debt mutual funds"), ("gold", "Gold and jewellery"),
        ("other", "Other capital asset"), na=ITR2)),
    "cg.exemptions": ("Exemptions", _o(*[(f"s{s}", f"Exemption u/s {s}") for s in ("54", "54B", "54D", "54EC", "54F", "54G", "54GA")], na=ITR2)),
    # ---------------------------------------------------------------- Other sources
    "bank_interest.items": ("Interest, one row per bank", _o(
        ("fd", "Fixed deposit"), ("other", "Other deposit"), ("rd", "Recurring deposit"), ("savings", "Savings account"),
        doc="BANK_INTEREST_CERTIFICATE")),
    "dividends.items": ("Dividends received", _o(
        ("domestic", "Domestic company"), ("foreign", "Foreign company"), ("mf", "Mutual fund"))),
    "gifts.items": ("Gifts received", _o(
        ("immovable", "Immovable property (land or building)"), ("money", "Money"),
        ("movable", "Specified movable property (shares, jewellery, art ...)"))),
    "interest_income.items": ("Interest received", _o(
        ("bonds", "Bonds and debentures"), ("refund", "Interest on income-tax refund"), ("loans", "Loans given"),
        ("other", "Other interest"))),
    "os_rental.income": ("Rent received", _o(
        ("building", "Building let along with plant or furniture"), ("land", "Land"), ("plant", "Plant, machinery or furniture"))),
    "os_rental.deductions": ("Less: deductions u/s 57", _o(
        ("depreciation", "Depreciation"), ("insurance", "Insurance"), ("other", "Other expense for earning the rent"),
        ("repairs", "Repairs"))),
    # ---------------------------------------------------------------- Chapter VI-A
    "list_80c.items": ("Payments and investments", _o(
        ("fd5", "5-year bank fixed deposit"), ("tuition", "Children's tuition fees"), ("elss", "ELSS mutual fund"),
        ("epf", "Employee provident fund"), ("lic", "Life insurance premium"), ("nsc", "National Savings Certificate"),
        ("housing_principal", "Principal repayment of housing loan"), ("ppf", "Public provident fund"),
        ("scss", "Senior Citizens Savings Scheme"), ("ssy", "Sukanya Samriddhi Yojana"), ("ulip", "Unit Linked Insurance Plan"),
        ("other", "Other 80C investment"), vis="old_only")),
    "ded_80cch.items": ("Contributions", [
        ("government", "Central Government's contribution - 80CCH(2)", {}),
        ("own", "Own contribution - 80CCH(1)", OLD),
    ]),
    "ded_80d.items": ("Premium and expenditure", _o(
        ("medical", "Medical expenditure for senior citizens"), ("parents_premium", "Parents premium"),
        ("preventive", "Preventive health check-up"), ("self_premium", "Self and family premium"), vis="old_only")),
    "ded_80g.items": ("Donations", _o(
        ("100_no_limit", "100% without qualifying limit"), ("50_no_limit", "50% without qualifying limit"),
        ("100_limit", "100% with qualifying limit"), ("50_limit", "50% with qualifying limit"), vis="old_only", doc="DONATION_RECEIPT")),
    # ---------------------------------------------------------------- Losses and taxes paid
    "bf_losses.items": ("Losses brought forward", _o(
        ("business", "Business loss"), ("house_property", "House property loss"), ("ltcl", "Long-term capital loss"),
        ("stcl", "Short-term capital loss"), ("speculation", "Speculation loss"), ("depreciation", "Unabsorbed depreciation"))),
    "advance_tax.items": ("Instalments", _o(
        ("jun", "15 June instalment"), ("sep", "15 September instalment"), ("dec", "15 December instalment"),
        ("mar", "15 March instalment"))),
    # ---------------------------------------------------------------- Business or profession (seeded only)
    "business.additions": ("Add: Inadmissible expenses and income not included", _o(
        ("depreciation", "Depreciation debited to P & L a/c"), ("s36", "36 disallowance"), ("s40", "40 disallowance"),
        ("s43b", "43B disallowance"), ("icds", "Effect of deviation from ICDS and valuation method u/s 145A"),
        ("other", "Other additions"), na=ITR3)),
    "business.deductions": ("Less: Deductible expenditure and income to be excluded", _o(
        ("s35", "35 to 35E, 33AB, 33ABA deductions"), ("exempt", "Exempt income included in net profit"),
        ("refund", "Income tax refund"), ("separate", "Incomes considered separately"), ("other", "Other deductions"), na=ITR3)),
    "business.depreciation": ("Less: Depreciation as per IT Act (block of assets)", _o(
        ("b15", "Block at 15%"), ("b30", "Block at 30%"), ("b40", "Block at 40%"), na=ITR3)),
}


ROWS = {
    "salary_detail.s17_1": {
        "basic": "Basic Salary", "da": "Dearness allowance forming part of Salary",
        "gratuity_taxable": "Gratuity - taxable portion", "other": "Other salary component", "unsplit": "Salary u/s 17(1) of the Form 16, not split yet",
    },
    "salary_detail.allowances": {"unsplit": "Allowances of the Form 16, not split yet"},
    "salary_detail.s17_2": {"unsplit": "Perquisites u/s 17(2) of the Form 16, not split yet"},
    "salary_detail.s17_3": {"unsplit": "Profit in lieu of salary u/s 17(3) of the Form 16, not split yet"},
    "salary_detail.s10": {
        "commuted_pension": "Commuted pension 10(10A)", "gratuity": "Gratuity 10(10)", "hra": "House rent allowance 10(13A)",
        "leave_encashment": "Leave encashment 10(10AA)", "lta": "Leave travel allowance 10(5)",
        "retrenchment": "Retrenchment compensation 10(10B)", "special_10_14": "Special allowances 10(14)",
        "vrs": "Voluntary retirement compensation 10(10C)",
    },
}


def label(slot: str, kind: str) -> str:
    offered = SLOTS[slot][1] if slot in SLOTS else ()
    return next((lbl for k, lbl, _ in offered if k == kind), None) or ROWS.get(slot, {}).get(kind, kind)
