"""
Seed values for AY 2026-27 (previous year 2025-26), Income-tax Act 1961 as amended by the Finance Act 2025.

This file is only read by `manage.py seed_taxrules`. The engine reads the database tables, never this file.
Every line here is meant to be printed (`manage.py print_taxrules`) and ticked by a Chartered Accountant before
the software is used on live returns. Lines marked VERIFY are ones where the law changed recently or where this
seed departs from the build guide.

STATUS AND REGIME: the database row is keyed (AY, status, regime, parameter). rule_rows() at the end of this file turns
the tables below into those rows: a figure that is the same for everyone becomes one ALL / ALL row; one that belongs to
some statuses only (OWNERS) gets rows for those; STATUS_PARAMS holds what is particular to a status.
"""
import re
from decimal import Decimal as D

from apps.core.ay import parse_ay
from apps.core.statuses import AJP, AOP, AOP_MMR, BOI, BOI_MMR, COOP, DOMESTIC_CO, FIRM, FOREIGN_CO, HUF, INDIVIDUAL, LLP, LOCAL_AUTHORITY, PDT, PDT_MMR, TRUST

from .models import ALL

AY = "2026-27"
NEW, OLD, BAA, NORMAL = "new", "old", "115BAA", "normal"

# Taxed by the slabs of an individual below 60, without the rebate (Part I, Paragraph A; s.115BAC(1A)). A trust is taxed as an
# association of persons: s.164(2) for one filing ITR-7, the provisos to s.164(1) for a private discretionary trust. VERIFY
AS_INDIVIDUAL = (HUF, AOP, BOI, PDT, TRUST, AJP)
# All income at the maximum marginal rate: the highest slab's rate with its surcharge (s.2(29C); ss.164(1), 167B)
AT_MMR = (AOP_MMR, BOI_MMR, PDT_MMR)

# (regime, age_band, slab_from, slab_to, rate %): individuals. AS_INDIVIDUAL have the same slabs without the age bands.
SLABS = [
    # s.115BAC(1A) as amended by Finance Act 2025
    (NEW, "general", 0, 400000, 0),
    (NEW, "general", 400000, 800000, 5),
    (NEW, "general", 800000, 1200000, 10),
    (NEW, "general", 1200000, 1600000, 15),
    (NEW, "general", 1600000, 2000000, 20),
    (NEW, "general", 2000000, 2400000, 25),
    (NEW, "general", 2400000, None, 30),
    # Old regime, Part I of the First Schedule
    (OLD, "general", 0, 250000, 0),
    (OLD, "general", 250000, 500000, 5),
    (OLD, "general", 500000, 1000000, 20),
    (OLD, "general", 1000000, None, 30),
    (OLD, "senior", 0, 300000, 0),
    (OLD, "senior", 300000, 500000, 5),
    (OLD, "senior", 500000, 1000000, 20),
    (OLD, "senior", 1000000, None, 30),
    (OLD, "super_senior", 0, 500000, 0),
    (OLD, "super_senior", 500000, 1000000, 20),
    (OLD, "super_senior", 1000000, None, 30),
]
# (slab_from, slab_to, rate %): a co-operative society, Finance Act 2025, Part I, Paragraph B
COOP_SLABS = [(0, 10000, 10), (10000, 20000, 20), (20000, None, 30)]
# (status, regime, rate %): one rate on all income
FLAT_RATES = [
    (FIRM, NORMAL, 30),             # Finance Act 2025, Part I, Paragraph C
    (LLP, NORMAL, 30),              # the same paragraph: "firm" includes an LLP (s.2(23))
    (LOCAL_AUTHORITY, NORMAL, 30),  # Part I, Paragraph D
    (DOMESTIC_CO, BAA, 22),         # s.115BAA(1)
    (FOREIGN_CO, NORMAL, 35),       # Part I, Paragraph E, as reduced by the Finance (No. 2) Act 2024
    *[(status, regime, 30) for status in AT_MMR for regime in (NEW, OLD)],  # the highest slab; surcharge: surcharge_flat_rate
]

# key: (new value, old value, description, law reference). A value may be text (dates, lists): goes to value_text.
PARAMS = {
    "std_deduction_16ia": (75000, 50000, "Standard deduction, salary / pension; once per assessee, limited to salary", "s.16(ia)"),
    "rebate_87a_income_limit": (1200000, 500000, "Rebate u/s 87A available if total income does not exceed", "s.87A"),
    "rebate_87a_max": (60000, 12500, "Maximum rebate u/s 87A", "s.87A"),
    "rebate_87a_marginal_relief": (1, 0, "1 = marginal relief: tax on normal income limited to income above the limit", "s.87A proviso"),
    "cess_rate": (4, 4, "Health and Education Cess, % of tax plus surcharge", "Finance Act 2025, s.2(11)"),
    "surcharge_threshold_1": (5000000, 5000000, "Surcharge band 1 starts above (Rs 50 lakh)", "Finance Act 2025 Part I"),
    "surcharge_rate_1": (10, 10, "Surcharge band 1 rate %", ""),
    "surcharge_threshold_2": (10000000, 10000000, "Surcharge band 2 starts above (Rs 1 crore)", ""),
    "surcharge_rate_2": (15, 15, "Surcharge band 2 rate %", ""),
    "surcharge_threshold_3": (20000000, 20000000, "Surcharge band 3 starts above (Rs 2 crore)", ""),
    "surcharge_rate_3": (25, 25, "Surcharge band 3 rate %", ""),
    "surcharge_threshold_4": (50000000, 50000000, "Surcharge band 4 starts above (Rs 5 crore)", ""),
    "surcharge_rate_4": (25, 37, "Surcharge band 4 rate % (new regime capped at 25%)", "s.115BAC(1A) proviso"),
    "surcharge_cap_special": (15, 15, "Maximum surcharge % on tax on 111A/112/112A income and dividends", ""),
    "gains_use_basic_exemption": (1, 1, "1 = a resident's basic exemption that other income has not used comes off gains u/s 112A", "s.112A(2) proviso"),
    "ltcg_112a_exemption": (125000, 125000, "LTCG u/s 112A not taxed up to", "s.112A(1)"),
    "ltcg_112a_grandfather_before": ("2018-02-01", "2018-02-01", "Shares acquired before this date: value on 31-01-2018 counts towards cost", "s.55(2)(ac)"),
    "ltcg_112_rate": (D("12.5"), D("12.5"), "Tax rate on LTCG u/s 112, without indexation. No sheet row uses it yet: gains other than 112A come with the capital gains module", "s.112(1)"),
    "ltcg_112a_rate": (D("12.5"), D("12.5"), "Tax rate on LTCG u/s 112A above the exemption (transfers on/after 23-07-2024)", "s.112A"),
    "itr1_total_income_limit": (5000000, 5000000, "ITR-1: total income not above", "ITR-1 instructions"),
    "itr1_agri_income_limit": (5000, 5000, "ITR-1: agricultural income not above", "ITR-1 instructions"),
    "itr1_ltcg_112a_limit": (125000, 125000, "ITR-1: LTCG u/s 112A not above", "ITR-1 instructions AY 2026-27"),
    "itr1_max_house_properties": (2, 2, "ITR-1: number of house properties allowed, all kinds together. VERIFY against the notified ITR-1 for AY 2026-27", "ITR-1 instructions"),
    "itr4_total_income_limit": (5000000, 5000000, "ITR-4: total income not above", "ITR-4 instructions"),
    "fee_234i_from": ("2026-12-31", "2026-12-31", "Fee u/s 234-I: a revised return filed after this date", "ITR-1 validation rules A.Y. 2026-27, no. 324 and 328"),
    "fee_234i": (5000, 5000, "Fee u/s 234-I for a late revised return", "ITR-1 validation rules A.Y. 2026-27, no. 328"),
    "fee_234i_small": (1000, 1000, "Fee u/s 234-I where total income is small", "ITR-1 validation rules A.Y. 2026-27, no. 324"),
    "fee_234i_small_income_limit": (500000, 500000, "Fee u/s 234-I: total income not above", "ITR-1 validation rules A.Y. 2026-27, no. 324"),
    "verify_within_days": (30, 30, "Days after filing within which a return must be verified. VERIFY", "CBDT Notification 2/2024 of the DGIT (Systems)"),
    "defect_reply_days": (15, 15, "Days to answer a defect notice, unless the notice gives another date", "s.139(9)"),
    "rectification_years": (4, 4, "Years from the end of the year of the order within which it can be rectified", "s.154(7)"),
    "updated_return_months": (48, 48, "Months from the end of the assessment year for an updated return", "s.139(8A)"),
    "itr_due_date": ("2026-07-31", "2026-07-31", "Due date u/s 139(1), accounts not liable to audit. VERIFY: update if CBDT extends it", "s.139(1)"),
    "itr_due_date_business": ("2026-08-31", "2026-08-31", "Due date u/s 139(1) with business income not liable to audit. VERIFY (Finance Act 2026)", "s.139(1)"),
    "fee_234f": (5000, 5000, "Fee for late return", "s.234F"),
    "fee_234f_small": (1000, 1000, "Fee for late return if total income does not exceed the limit below", "s.234F proviso"),
    "fee_234f_small_income_limit": (500000, 500000, "Total income limit for the reduced fee", "s.234F proviso"),
    "interest_234_rate": (1, 1, "Interest u/s 234A/234B/234C, % per month or part of a month", "s.234A-C"),
    "interest_234b_min_paid_pct": (90, 90, "No 234B interest if advance tax paid is at least this % of assessed tax", "s.234B(1)"),
    "advance_tax_threshold": (10000, 10000, "No advance tax (so no 234B/234C) if tax payable after TDS is below", "s.208"),
    "adv_tax_due_jun": (15, 15, "Advance tax cumulative % due by 15 June", "s.211"),
    "adv_tax_due_sep": (45, 45, "Advance tax cumulative % due by 15 September", "s.211"),
    "adv_tax_due_dec": (75, 75, "Advance tax cumulative % due by 15 December", "s.211"),
    "adv_tax_due_mar": (100, 100, "Advance tax cumulative % due by 15 March", "s.211"),
    "adv_tax_safe_jun": (12, 12, "No 234C interest for June if paid at least this %", "s.234C proviso"),
    "adv_tax_safe_sep": (36, 36, "No 234C interest for September if paid at least this %", "s.234C proviso"),
    "adv_tax_safe_dec": (75, 75, "Minimum % paid by December: s.234C gives no margin for this instalment", "s.234C(1)(a)(i)"),
    "adv_tax_safe_mar": (100, 100, "Minimum % paid by March: s.234C gives no margin for this instalment", "s.234C(1)(a)(ii)"),
    "adv_tax_presumptive_instalments": ("mar", "mar", "Income declared u/s 44AD / 44ADA: the only instalments of advance tax", "s.211(1)(b); s.234C(1)(b)"),
    "adv_tax_date_jun": ("06-15", "06-15", "First instalment: month-day", "s.211"),
    "adv_tax_date_sep": ("09-15", "09-15", "Second instalment: month-day", "s.211"),
    "adv_tax_date_dec": ("12-15", "12-15", "Third instalment: month-day", "s.211"),
    "adv_tax_date_mar": ("03-15", "03-15", "Fourth instalment: month-day", "s.211"),
    "adv_tax_months_jun": (3, 3, "Months of 234C interest on a June shortfall", "s.234C(1)"),
    "adv_tax_months_sep": (3, 3, "Months of 234C interest on a September shortfall", "s.234C(1)"),
    "adv_tax_months_dec": (3, 3, "Months of 234C interest on a December shortfall", "s.234C(1)"),
    "adv_tax_months_mar": (1, 1, "Months of 234C interest on a March shortfall", "s.234C(1)"),
    "hp_std_deduction_pct": (30, 30, "Standard deduction on let-out property, % of net annual value", "s.24(a)"),
    "hp_sop_interest_cap": (0, 200000, "Interest on self-occupied property, aggregate cap", "s.24(b) second proviso; s.115BAC(2)"),
    "hp_sop_interest_cap_pre1999": (0, 30000, "Cap if the loan was before 1-4-1999 or not for acquisition/construction", "s.24(b)"),
    "hp_full_cap_loans_from": ("1999-04-01", "1999-04-01", "Loans taken before this date get only the lower cap", "s.24(b)"),
    "hp_completion_years": (5, 5, "The house must be complete within this many years from the end of the loan year, or the lower cap applies", "s.24(b) second proviso"),
    "hp_preconstruction_instalments": (5, 5, "Pre-construction interest is allowed in this many equal instalments", "s.24(b) Explanation"),
    "hp_loss_setoff_limit": (0, 200000, "Loss from house property set off against other heads, cap", "s.71(3A); s.115BAC(2)(ii)(b)"),
    "hp_loss_carry_forward": (0, 1, "1 = a house property loss not set off is carried forward; 0 = it lapses. VERIFY: some published guidance says a let-out loss is carried forward in the new regime too", "s.71B; s.115BAC(3)"),
    "pt_state_cap": (2500, 2500, "Professional tax: constitutional cap per year", "Article 276(2)"),
    "rent_landlord_pan_limit": (100000, 100000, "Landlord PAN needed when annual rent exceeds", "CBDT Circular 8/2013"),
    "hra_metro_pct": (50, 50, "HRA limit, % of salary, metro city", "Rule 2A"),
    "hra_nonmetro_pct": (40, 40, "HRA limit, % of salary, other cities", "Rule 2A"),
    "hra_rent_excess_pct": (10, 10, "HRA: rent paid in excess of this % of salary", "Rule 2A"),
    "hra_metro_cities": ("Delhi,Mumbai,Kolkata,Chennai", "Delhi,Mumbai,Kolkata,Chennai", "Cities that get the 50% HRA limit", "Rule 2A"),
    "gratuity_days": (15, 15, "Covered by the Gratuity Act: days' wages for each year", "s.10(10)(ii)"),
    "gratuity_month_days": (26, 26, "Covered: a month's wages are divided by", "s.10(10)(ii)"),
    "gratuity_round_up_months": (6, 6, "Covered: a part year above this many months counts as a year", "s.10(10)(ii)"),
    "gratuity_uncovered_den": (2, 2, "Not covered: 1/this of a month's average salary for each completed year", "s.10(10)(iii)"),
    "gratuity_exempt_limit": (2000000, 2000000, "Gratuity exemption ceiling (non-government)", "s.10(10)(ii)/(iii); Notification S.O. 1213(E), 8-3-2019"),
    "gratuity_exempt_limit_govt": (2500000, 2500000, "Gratuity exemption ceiling of the Form 16 window, government employer. VERIFY: s.10(10)(i) exempts government gratuity in full", "s.10(10)(i); the user's form16.js"),
    "leave_encash_exempt_limit": (2500000, 2500000, "Leave encashment exemption ceiling (non-government)", "s.10(10AA)(ii); Notification 31/2023"),
    "leave_encash_days_per_year": (30, 30, "Leave credit counted at most this many days per completed year", "s.10(10AA)"),
    "leave_encash_avg_months": (10, 10, "Average salary of this many months before retirement", "s.10(10AA)"),
    "commuted_pension_den_with_gratuity": (3, 3, "Non-govt, gratuity received: 1/this of full commuted value exempt", "s.10(10A)(ii)(a)"),
    "commuted_pension_den_without_gratuity": (2, 2, "Non-govt, no gratuity: 1/this of full commuted value exempt", "s.10(10A)(ii)(b)"),
    "pf_employer_exempt_pct": (12, 12, "Employer PF contribution above this % of salary is taxable", "Sch IV Part A Rule 6"),
    "pf_interest_exempt_rate": (D("9.5"), D("9.5"), "PF interest credited above this rate is taxable", "Sch IV Part A Rule 6"),
    "pf_own_contribution_limit": (250000, 250000, "Employee's own PF contributions in a year: interest on the excess is taxable", "s.10(11) and (12), first proviso; Rule 9D"),
    "pf_own_contribution_limit_no_employer": (500000, 500000, "Same, where the employer does not contribute to the fund", "s.10(11) and (12), second proviso; Rule 9D"),
    "retirement_contrib_limit": (750000, 750000, "Employer contribution to PF + NPS + superannuation taxable above", "s.17(2)(vii)"),
    "ent_allowance_pct": (20, 20, "Entertainment allowance: not more than this % of salary", "s.16(ii)"),
    "ent_allowance_cap": (5000, 5000, "Entertainment allowance deduction cap (government employees)", "s.16(ii)"),
    "perq_loan_exempt_limit": (20000, 20000, "Interest-free loan perquisite not charged if aggregate loans do not exceed. 2,00,000 only from 1-4-2026, under the Rules of 2026", "Rule 3(7)(i)"),
    "perq_specified_salary_limit": (400000, 400000, "Specified employee: salary paid in money above", "s.17(2)(iii)(c), Rule 3C"),
    "perq_medical_travel_gti": (800000, 800000, "Travel for medical treatment abroad is not a perquisite up to this gross total income", "s.17(2), proviso (vi); Rule 3D"),
    "perq_car_small_incl": (1800, 1800, "Motor car up to 1.6 litres, mixed use, running costs met by employer: Rs a month", "Rule 3(2) Table II"),
    "perq_car_big_incl": (2400, 2400, "Same, above 1.6 litres", "Rule 3(2) Table II"),
    "perq_car_small_excl": (600, 600, "Motor car up to 1.6 litres, mixed use, running costs met by employee: Rs a month", "Rule 3(2) Table II"),
    "perq_car_big_excl": (900, 900, "Same, above 1.6 litres", "Rule 3(2) Table II"),
    "perq_car_driver": (900, 900, "Chauffeur provided with the car: Rs a month", "Rule 3(2) Table II"),
    "perq_car_wear_pct": (10, 10, "Wear and tear of a car used personally: % of cost a year", "Rule 3(2) Table II"),
    "family_pension_ded_cap": (25000, 15000, "Family pension deduction: 1/3 of pension, capped at", "s.57(iia)"),
    "cap_80cce": (0, 150000, "Aggregate cap on 80C + 80CCC + 80CCD(1)", "s.80CCE"),
    "ded_80ccd1_salary_pct": (10, 10, "Own NPS contribution: % of basic + DA", "s.80CCD(1)(a)"),
    "ded_80ccd1_income_pct": (20, 20, "Own NPS contribution, not an employee: % of gross total income", "s.80CCD(1)(b)"),
    "ded_80ccd1b_cap": (50000, 50000, "Additional NPS contribution, cap", "s.80CCD(1B)"),
    "ded_80cch_pct": (D("46.2"), D("46.2"), "80CCH: own and Government contribution together, % of salary u/s 17(1). VERIFY", "s.80CCH"),
    "ded_80qqb_cap": (300000, 300000, "80QQB: royalty of an author, cap", "s.80QQB"),
    "ded_80rrb_cap": (300000, 300000, "80RRB: royalty on a patent, cap", "s.80RRB"),
    "ded_80iac_from": ("2016-04-01", "2016-04-01", "80-IAC: start-up incorporated after", "s.80-IAC"),
    "ded_80ccd2_pct": (14, 10, "Employer's NPS contribution: % of basic + DA", "s.80CCD(2)"),
    "ded_80ccd2_pct_govt": (14, 14, "Same, government employer", "s.80CCD(2)"),
    "ded_80dd": (75000, 75000, "80DD: disabled dependant, fixed amount", "s.80DD"),
    "ded_80dd_severe": (125000, 125000, "80DD: severe disability, fixed amount", "s.80DD"),
    "ded_80ddb_cap": (40000, 40000, "80DDB: specified diseases, cap", "s.80DDB"),
    "ded_80ddb_cap_senior": (100000, 100000, "80DDB: patient a senior citizen, cap", "s.80DDB"),
    "ded_80ee_cap": (50000, 50000, "80EE: housing loan interest, cap", "s.80EE"),
    "ded_80eea_cap": (150000, 150000, "80EEA: housing loan interest, cap", "s.80EEA"),
    "ded_80eeb_cap": (150000, 150000, "80EEB: electric vehicle loan interest, cap", "s.80EEB"),
    "ded_80u": (75000, 75000, "80U: person with disability, fixed amount", "s.80U"),
    "ded_80u_severe": (125000, 125000, "80U: severe disability, fixed amount", "s.80U"),
    "ded_80tta_cap": (0, 10000, "Savings interest deduction cap (not for senior citizens)", "s.80TTA"),
    "ded_80ttb_cap": (0, 50000, "Deposit interest deduction cap (senior citizens)", "s.80TTB"),
    "ded_80d_self": (0, 25000, "80D self / spouse / children, below 60", "s.80D"),
    "ded_80d_self_senior": (0, 50000, "80D self / spouse / children, senior citizen", "s.80D"),
    "ded_80d_parents": (0, 25000, "80D parents, below 60", "s.80D"),
    "ded_80d_parents_senior": (0, 50000, "80D parents, senior citizen", "s.80D"),
    "ded_80d_preventive": (0, 5000, "80D preventive health check-up, within the above", "s.80D(5)"),
    "accommodation_pct_above_40l": (10, 10, "Rent-free accommodation owned by employer, city population above 40 lakh: % of salary", "Rule 3(1) w.e.f. 1-9-2023"),
    "accommodation_pct_15_40l": (D("7.5"), D("7.5"), "Same, population above 15 lakh up to 40 lakh", "Rule 3(1)"),
    "accommodation_pct_other": (5, 5, "Same, other places", "Rule 3(1)"),
    "furniture_pct": (10, 10, "Furniture provided with accommodation: % of cost a year", "Rule 3(1)"),
    "agri_integration_min": (5000, 5000, "Agricultural income above this is integrated for rate purposes", "Finance Act Part I"),
    "gift_exempt_limit": (50000, 50000, "Gifts not taxed if they do not exceed", "s.56(2)(x)"),
    "gift_immovable_pct": (10, 10, "Immovable property: a shortfall up to this % of the price is not taxed", "s.56(2)(x)(b)"),
    "loss_carry_forward_years": (8, 8, "A loss can be set off within this many assessment years", "ss.71B, 72, 74"),
    "loss_carry_forward_years_speculation": (4, 4, "Speculation loss: this many assessment years", "s.73(4)"),
    "min_tax_credit_years": (15, 15, "Credit of AMT or MAT can be used within this many assessment years", "ss.115JAA(3A), 115JD(4)"),
    "ded_80e_years": (8, 8, "80E: years from the first interest payment", "s.80E(2)"),
    "ded_80ee_from": ("2016-04-01", "2016-04-01", "80EE: loan sanctioned from", "s.80EE(3)"),
    "ded_80ee_to": ("2017-03-31", "2017-03-31", "80EE: loan sanctioned up to", "s.80EE(3)"),
    "ded_80ee_loan_max": (3500000, 3500000, "80EE: loan not above", "s.80EE(3)"),
    "ded_80ee_house_max": (5000000, 5000000, "80EE: value of the house not above (told to the user, not tested)", "s.80EE(3)"),
    "ded_80eea_stamp_value_max": (4500000, 4500000, "80EEA: stamp duty value not above (told to the user, not tested)", "s.80EEA(3)"),
    "ded_80eea_from": ("2019-04-01", "2019-04-01", "80EEA: loan sanctioned from", "s.80EEA(3)"),
    "ded_80eea_to": ("2022-03-31", "2022-03-31", "80EEA: loan sanctioned up to", "s.80EEA(3)"),
    "ded_80eeb_from": ("2019-04-01", "2019-04-01", "80EEB: loan sanctioned from", "s.80EEB(3)"),
    "ded_80eeb_to": ("2023-03-31", "2023-03-31", "80EEB: loan sanctioned up to", "s.80EEB(3)"),
    "ded_80g_cash_limit": (2000, 2000, "80G: a cash donation above this is not deductible", "s.80G(5D)"),
    "ded_80g_qualifying_pct": (10, 10, "80G: qualifying limit, % of adjusted gross total income", "s.80G(4)"),
    "ded_80g_half_pct": (50, 50, "80G: deduction on donations in the 50% categories", "s.80G(1)"),
    "ded_80gg_monthly": (5000, 5000, "80GG: Rs a month", "s.80GG"),
    "ded_80gg_income_pct": (25, 25, "80GG: % of adjusted total income", "s.80GG"),
    "ded_80gg_rent_excess_pct": (10, 10, "80GG: rent above this % of adjusted total income", "s.80GG"),
    "ded_80jjaa_pct": (30, 30, "80JJAA: % of additional employee cost", "s.80JJAA(1)"),
    "relief89_min_service": (5, 5, "Relief u/s 89 on gratuity: years of service at least. VERIFY", "Rule 21A(1)(b)"),
    "relief89_long_service": (15, 15, "Relief u/s 89 on gratuity: from this many years of service the longer spread applies. VERIFY", "Rule 21A(3)"),
    "relief89_years_short": (2, 2, "Relief u/s 89 on gratuity, shorter service: spread over this many earlier years. VERIFY", "Rule 21A(3)(b)"),
    # Rule 2BB(2): what is exempt of these allowances, in rupees a month. Old regime only (HEAD_RULES)
    "allow_hilly_1": (800, 800, "Hilly area, high altitude, snow bound or avalanche area: the listed places of Manipur, Arunachal Pradesh, Sikkim, Uttarakhand / U.P., Himachal Pradesh and J&K", "Rule 2BB(2), S. No. 1(I)"),
    "allow_hilly_2": (7000, 7000, "Same, Siachen area", "Rule 2BB(2), S. No. 1(II)"),
    "allow_hilly_3": (300, 300, "Same, any other place at 1,000 metres or more above sea level", "Rule 2BB(2), S. No. 1(III)"),
    "allow_border_1": (1300, 1300, "Border, remote, difficult or disturbed area: places of group I", "Rule 2BB(2), S. No. 2(I)"),
    "allow_border_2": (1100, 1100, "Same, installations in the Continental Shelf and the Exclusive Economic Zone", "Rule 2BB(2), S. No. 2(II)"),
    "allow_border_3": (1050, 1050, "Same, places of group III", "Rule 2BB(2), S. No. 2(III)"),
    "allow_border_4": (750, 750, "Same, places of group IV", "Rule 2BB(2), S. No. 2(IV)"),
    "allow_border_5": (300, 300, "Same, Jog Falls, Shimoga district", "Rule 2BB(2), S. No. 2(V)"),
    "allow_border_6": (200, 200, "Same, the rest of Himachal Pradesh, Assam and Meghalaya", "Rule 2BB(2), S. No. 2(VI)"),
    "allow_tribal": (200, 200, "Tribal, scheduled or agency area allowance", "Rule 2BB(2), S. No. 3"),
    "allow_field": (2600, 2600, "Compensatory field area allowance", "Rule 2BB(2), S. No. 7"),
    "allow_field_modified": (1000, 1000, "Compensatory modified field area allowance", "Rule 2BB(2), S. No. 8"),
    "allow_counter_insurgency": (3900, 3900, "Counter-insurgency allowance, armed forces", "Rule 2BB(2), S. No. 9"),
    "allow_underground": (800, 800, "Underground allowance, underground mines", "Rule 2BB(2), S. No. 12"),
    "allow_altitude_low": (1060, 1060, "High altitude allowance, armed forces, 9,000 to 15,000 feet", "Rule 2BB(2), S. No. 13(a)"),
    "allow_altitude_high": (1600, 1600, "Same, above 15,000 feet", "Rule 2BB(2), S. No. 13(b)"),
    "allow_active_field": (4200, 4200, "Highly active field area allowance, armed forces", "Rule 2BB(2), S. No. 14"),
    "allow_island": (3250, 3250, "Island duty allowance, armed forces, Andaman & Nicobar and Lakshadweep", "Rule 2BB(2), S. No. 15"),
    "relief89_years_long": (3, 3, "Relief u/s 89 on gratuity after longer service, and on commuted pension: spread over this many earlier years. VERIFY", "Rule 21A(3)(a), (5)"),
}

# Figures that exist for an individual only (salary, rebate, ITR-1 limits)
INDIVIDUAL_ONLY = {
    "std_deduction_16ia", "rebate_87a_income_limit", "rebate_87a_max", "rebate_87a_marginal_relief", "itr1_total_income_limit",
    "itr1_agri_income_limit", "itr1_ltcg_112a_limit", "itr1_max_house_properties", "pt_state_cap", "rent_landlord_pan_limit",
    "family_pension_ded_cap", "retirement_contrib_limit",
    *(k for k in PARAMS if k.startswith(("ded_80ccd", "ded_80ee", "ded_80u"))),
    *(k for k in PARAMS if k.startswith(("hra_", "gratuity_", "leave_", "commuted_", "pf_", "ent_", "perq_", "accommodation_", "furniture_", "relief89_", "allow_"))),
}
# (figures, the statuses they are for). Everything else in PARAMS is for every status. The due dates here are those of accounts
# that no law requires to be audited; the others are in STATUS_PARAMS.
OWNERS = [
    (INDIVIDUAL_ONLY, (INDIVIDUAL,)),
    ({"gains_use_basic_exemption"}, (INDIVIDUAL, HUF)),
    ({k for k in PARAMS if k.startswith("surcharge_")}, (INDIVIDUAL, *AS_INDIVIDUAL, *AT_MMR)),
    ({"itr_due_date", "itr_due_date_business"}, (INDIVIDUAL, HUF, LLP, AOP, BOI, PDT, AJP, *AT_MMR)),
]

AMT = {"min_tax_name": "Alternate Minimum Tax", "min_tax_section": "115JC", "min_tax_credit_section": "115JD", "min_tax_base": "ATI",
       "min_tax_rate": D("18.5"), "min_tax_needs_claim": 1}
MAT = {"min_tax_name": "Minimum Alternate Tax", "min_tax_section": "115JB", "min_tax_credit_section": "115JAA", "min_tax_base": "BOOK",
       "min_tax_rate": 15, "min_tax_floor": 0, "min_tax_needs_claim": 0, "min_tax_show_always": 1}
DESCRIBE = {
    "itr_form": ("Return form for this status", "Rule 12"),
    "itr_due_date": ("Due date u/s 139(1): 31 October for a company and where a law requires the accounts to be audited. VERIFY (Finance Act 2026)", "s.139(1)"),
    "return_due_always": ("1 = a return is due whatever the income, so a late one bears the fee u/s 234F even with nil income", "s.139(1)(a)"),
    "surcharge_flat_rate": ("Surcharge % where all income is taxed at the maximum marginal rate, whatever the income. VERIFY: the Special Bench of the ITAT, Mumbai "
                            "(April 2025) allows the graded rates instead", "s.2(29C)"),
    "surcharge_threshold_1": ("Surcharge band 1 starts above", "Finance Act 2025 Part I"),
    "surcharge_rate_1": ("Surcharge band 1 rate %", ""),
    "surcharge_threshold_2": ("Surcharge band 2 starts above", "Finance Act 2025 Part I"),
    "surcharge_rate_2": ("Surcharge band 2 rate %", ""),
    "royalty_fts_115a_rate": ("Royalty / fees for technical services of a foreign company, % of the gross amount", "s.115A(1)(b)"),
    "regime_form": ("Form that must have been filed to use this regime", "s.115BAA(5); Rule 21AE"),
    "regime_form_business": ("Form that must have been filed to use this regime with business or professional income", "s.115BAC(6); Rule 21AGA"),
    "regime_in_time_only": ("1 = without business or professional income, only a return filed by its due date can choose this regime", "s.115BAC(6)"),
    "regime_option_final": ("1 = once exercised, the option holds for every later year and cannot be withdrawn", "s.115BAA(5)"),
    "min_tax_name": ("Minimum tax: name printed on the sheet", ""),
    "min_tax_section": ("Minimum tax: charging section", ""),
    "min_tax_credit_section": ("Minimum tax: section giving the credit", ""),
    "min_tax_base": ("Minimum tax is charged on: ATI = adjusted total income, BOOK = book profit", ""),
    "min_tax_rate": ("Minimum tax rate %. VERIFY: not in the brief", "s.115JC(4) / s.115JB(1)"),
    "min_tax_floor": ("Adjusted total income not above this: no minimum tax. 0 = no floor", "s.115JEE(2)"),
    "min_tax_needs_claim": ("1 = arises only if a deduction u/s 10AA, 35AD or Part C of Chapter VI-A is claimed", "s.115JEE(1)"),
    "min_tax_show_always": ("1 = the block is always on the sheet; 0 = only when such a deduction is claimed", ""),
    "min_tax_excluded": ("Why the minimum tax does not apply under this status and regime; blank = it applies", ""),
}
NOT_115BAC = "income is taxed u/s 115BAC (s.115JC(5))"
# s.115JEE(2): the floor on adjusted total income is for individuals, HUFs, associations, bodies and artificial juridical persons
AMT_WITH_FLOOR = {**AMT, "min_tax_floor": 2000000, "min_tax_show_always": 1, "min_tax_excluded": ""}
AMT_WITHOUT_FLOOR = {**AMT_WITH_FLOOR, "min_tax_floor": 0}
# (status, regime): {parameter: value}
STATUS_PARAMS = {
    (INDIVIDUAL, ALL): {"itr_form": "ITR-1", **AMT_WITH_FLOOR, "min_tax_show_always": 0},
    (HUF, ALL): {"itr_form": "ITR-2 or ITR-3", **AMT_WITH_FLOOR},
    **{(s, ALL): {"itr_form": "ITR-5", **AMT_WITH_FLOOR} for s in (AOP, BOI, PDT, AJP, *AT_MMR)},
    # a trust that must file u/s 139(4A) must also have its accounts audited (s.12A(1)(b)). VERIFY
    (TRUST, ALL): {"itr_form": "ITR-7", "itr_due_date": "2026-10-31", **AMT_WITH_FLOOR},
    **{(s, NEW): {"min_tax_excluded": NOT_115BAC} for s in (INDIVIDUAL, *AS_INDIVIDUAL)},
    **{(s, OLD): {"regime_form_business": "10-IEA", "regime_in_time_only": 1} for s in (INDIVIDUAL, *AS_INDIVIDUAL)},
    **{(s, NEW): {"min_tax_excluded": NOT_115BAC, "surcharge_flat_rate": 25} for s in AT_MMR},
    **{(s, OLD): {"regime_form_business": "10-IEA", "regime_in_time_only": 1, "surcharge_flat_rate": 37} for s in AT_MMR},
    (FIRM, ALL): {"itr_form": "ITR-5", "itr_due_date": "2026-08-31", "surcharge_threshold_1": 10000000, "surcharge_rate_1": 12, "return_due_always": 1, **AMT_WITHOUT_FLOOR},
    (LLP, ALL): {"itr_form": "ITR-5", "surcharge_threshold_1": 10000000, "surcharge_rate_1": 12, "return_due_always": 1, **AMT_WITHOUT_FLOOR},
    # audited under the Act that governs it, whatever its size. VERIFY
    (COOP, ALL): {"itr_form": "ITR-5", "itr_due_date": "2026-10-31", "surcharge_threshold_1": 10000000, "surcharge_rate_1": 7,
                  "surcharge_threshold_2": 100000000, "surcharge_rate_2": 12, **AMT_WITHOUT_FLOOR, "min_tax_rate": 15},
    (LOCAL_AUTHORITY, ALL): {"itr_form": "ITR-5", "itr_due_date": "2026-10-31", "surcharge_threshold_1": 10000000, "surcharge_rate_1": 12, **AMT_WITHOUT_FLOOR},
    (DOMESTIC_CO, ALL): {"itr_form": "ITR-6", "itr_due_date": "2026-10-31", "return_due_always": 1, **MAT, "min_tax_excluded": ""},
    (DOMESTIC_CO, BAA): {"surcharge_threshold_1": 0, "surcharge_rate_1": 10, "regime_form": "10-IC", "regime_option_final": 1,
                         "min_tax_excluded": "the company has opted for s.115BAA (s.115JB(5A)). Credit u/s 115JAA brought forward lapses"},
    (FOREIGN_CO, ALL): {"itr_form": "ITR-6", "itr_due_date": "2026-10-31", "return_due_always": 1, "surcharge_threshold_1": 10000000, "surcharge_rate_1": 2,
                        "surcharge_threshold_2": 100000000, "surcharge_rate_2": 5, "royalty_fts_115a_rate": 20, **MAT,
                        "min_tax_excluded": "excluded for a foreign company by s.115JB Explanation 4. Check its conditions: no permanent "
                                            "establishment under the treaty, or income only u/s 44B, 44BB, 44BBA or 44BBB"},
}

# Allowance / exemption sections used by the salary schedules, plus deductions. (section, new_allowed, new_cap,
# old_allowed, old_cap, description). Caps are formulas over named values; blank = no cap beyond the amount.
# 'received', 'spent', 'months', 'children', 'claimed' / 'entered' come from the row being capped.
NEVER = None
NPS_EMPLOYER = "min(claimed, salary_basic_da * (param('ded_80ccd2_pct_govt') if is_govt_employer else param('ded_80ccd2_pct')) / 100)"
HEAD_RULES = [
    # --- s.10 exemptions in the salary detail schedule
    ("10(13A)", False, "", True, "", "House rent allowance (calculator: least of three, month by month). Old regime only"),
    ("10(5)", False, "", True, "min(received, spent)", "Leave travel concession: actual travel cost, two journeys in a block of 4 years. Old regime only"),
    ("10(14)(i)-tour", True, "min(received, spent)", True, "min(received, spent)", "Rule 2BB(1)(a): travel on tour or transfer"),
    ("10(14)(i)-daily", True, "min(received, spent)", True, "min(received, spent)", "Rule 2BB(1)(b): daily allowance on tour"),
    ("10(14)(i)-conveyance", True, "min(received, spent)", True, "min(received, spent)", "Rule 2BB(1)(c): conveyance for official duties"),
    ("10(14)(i)-helper", False, "", True, "min(received, spent)", "Rule 2BB(1)(d): helper. VERIFY: guide said both; 115BAC proviso to Rule 2BB covers only (a)-(c)"),
    ("10(14)(i)-academic", False, "", True, "min(received, spent)", "Rule 2BB(1)(e): academic / research / training. VERIFY as above"),
    ("10(14)(i)-uniform", False, "", True, "min(received, spent)", "Rule 2BB(1)(f): uniform. VERIFY as above"),
    ("10(14)(ii)-children", False, "", True, "min(received, 100 * months * min(children, 2))", "Rule 2BB(2): children education Rs 100 pm per child, 2 children"),
    ("10(14)(ii)-hostel", False, "", True, "min(received, 300 * months * min(children, 2))", "Rule 2BB(2): hostel Rs 300 pm per child, 2 children"),
    ("10(14)(ii)-transport-disabled", True, "min(received, 3200 * months)", True, "min(received, 3200 * months)", "Rule 2BB(2): transport allowance, blind / deaf and dumb / orthopaedically handicapped, Rs 3,200 pm"),
    ("10(14)(ii)-transport-employee", False, "", True, "min(received * 0.7, 10000 * months)", "Rule 2BB(2): transport business employees, 70% up to Rs 10,000 pm"),
    *((f"10(14)(ii)-{name}", False, "", True, f"min(received, param('allow_{key}') * months)", f"Rule 2BB(2): {words}") for name, key, words in (
        *((f"hilly-{n}", f"hilly_{n}", "hilly area, high altitude, snow bound or avalanche area") for n in (1, 2, 3)),
        *((f"border-{n}", f"border_{n}", "border, remote, difficult or disturbed area. Not together with a field area allowance") for n in (1, 2, 3, 4, 5, 6)),
        ("tribal", "tribal", "tribal, scheduled or agency area"), ("field", "field", "compensatory field area"), ("field-modified", "field_modified", "compensatory modified field area"),
        ("counter-insurgency", "counter_insurgency", "counter-insurgency, armed forces"), ("underground", "underground", "underground mines"),
        ("altitude-low", "altitude_low", "high altitude, armed forces, 9,000 to 15,000 feet"), ("altitude-high", "altitude_high", "high altitude, armed forces, above 15,000 feet"),
        ("active-field", "active_field", "highly active field area, armed forces"), ("island", "island", "island duty, armed forces"))),
    ("10(10)", True, "", True, "", "Gratuity (calculator)"),
    ("10(10A)", True, "", True, "", "Commuted pension (calculator)"),
    ("10(10AA)", True, "", True, "", "Leave encashment on retirement (calculator)"),
    ("10(10B)", True, "min(received, 500000)", True, "min(received, 500000)", "Retrenchment compensation"),
    ("10(10C)", True, "min(received, 500000)", True, "min(received, 500000)", "Voluntary retirement compensation"),
    ("10(7)", True, "", True, "", "Allowances and perquisites of a government employee posted outside India. Not among the exemptions s.115BAC(2) withdraws"),
    ("10(10CC)", True, "", True, "", "Tax on non-monetary perquisites paid by the employer. Not among the exemptions s.115BAC(2) withdraws"),
    ("10(17)", False, "", True, "received", "Allowances to MPs / MLAs"),
    ("10(32)", False, "", True, "min(entered, 1500)", "Minor child's income clubbed: Rs 1,500 per child exempt. Old regime only"),
    # --- s.16
    ("16(ia)", True, "", True, "", "Standard deduction (value from param std_deduction_16ia)"),
    ("16(ii)", False, "", True, "min(entered, param('ent_allowance_cap'), basic_da_block * param('ent_allowance_pct') / 100) if basic_da_block > 0 else min(entered, param('ent_allowance_cap'))", "Entertainment allowance, government employees. Old regime only"),
    ("16(iii)", False, "", True, "", "Tax on employment (professional tax). Old regime only"),
    # --- house property and other sources
    ("24(b)-sop", False, "", True, "", "Interest on self-occupied property (aggregate cap via param). Old regime only"),
    ("24(b)-letout", True, "", True, "", "Interest on let-out property, no cap"),
    ("57(iia)", True, "min(gross / 3, 25000)", True, "min(gross / 3, 15000)", "Family pension deduction"),
    # --- Chapter VI-A (the picker list: alphabetical)
    ("80C", False, "", True, "", "Life insurance, PF, PPF, ELSS, tuition, housing principal... (80CCE group cap)"),
    ("80CCC", False, "", True, "", "Pension fund contribution (80CCE group cap)"),
    ("80CCD(1)", False, "", True, "min(claimed, salary_basic_da * param('ded_80ccd1_salary_pct') / 100) if salary_basic_da > 0 else min(claimed, gti * param('ded_80ccd1_income_pct') / 100)", "Employee's own NPS contribution (80CCE group cap)"),
    ("80CCD(1B)", False, "", True, "min(claimed, param('ded_80ccd1b_cap'))", "Additional NPS contribution"),
    ("80CCD(2)", True, NPS_EMPLOYER, True, NPS_EMPLOYER, "Employer's NPS contribution"),
    ("80CCH", True, "", True, "", "Agniveer Corpus Fund"),
    ("80CCH(1)", False, "", True, "", "Agniveer Corpus Fund: own contribution"),
    ("80CCH(2)", True, "", True, "", "Agniveer Corpus Fund: contribution of the Central Government"),
    ("80D", False, "", True, "", "Health insurance (schedule)"),
    ("80DD", False, "", True, "param('ded_80dd_severe') if severe else param('ded_80dd')", "Maintenance of disabled dependant (fixed amount)"),
    ("80DDB", False, "", True, "min(claimed, param('ded_80ddb_cap_senior') if patient_senior else param('ded_80ddb_cap'))", "Medical treatment of specified diseases"),
    ("80E", False, "", True, "", "Interest on education loan, no cap"),
    ("80EE", False, "", True, "min(claimed, param('ded_80ee_cap'))", "Interest on housing loan sanctioned in FY 2016-17"),
    ("80EEA", False, "", True, "min(claimed, param('ded_80eea_cap'))", "Interest on housing loan sanctioned FY 2019-20 to 2021-22"),
    ("80EEB", False, "", True, "min(claimed, param('ded_80eeb_cap'))", "Interest on electric vehicle loan"),
    ("80G", False, "", True, "", "Donations (schedule: 100% / 50%, with or without qualifying limit)"),
    ("80GG", False, "", True, "max(0, min(param('ded_80gg_monthly') * months, adjusted_ti * param('ded_80gg_income_pct') / 100, rent - adjusted_ti * param('ded_80gg_rent_excess_pct') / 100))", "Rent paid, no HRA received"),
    ("80GGA", False, "", True, "", "Donation for scientific research / rural development (not in cash above Rs 2,000)"),
    ("80GGB", False, "", True, "", "Contribution to political party by an Indian company"),
    ("80GGC", False, "", True, "", "Contribution to political party (not in cash)"),
    ("80IA", False, "", True, "", "Infrastructure development etc. Not in ITR-1"),
    ("80IAB", False, "", True, "", "Development of SEZ. Not in ITR-1"),
    ("80IAC", False, "", True, "", "Eligible start-up. Not in ITR-1"),
    ("80IB", False, "", True, "", "Other industrial undertakings. Not in ITR-1"),
    ("80IBA", False, "", True, "", "Housing projects. Not in ITR-1"),
    ("80IC", False, "", True, "", "Special category states. Not in ITR-1"),
    ("80IE", False, "", True, "", "North-eastern states. Not in ITR-1"),
    ("80JJA", False, "", True, "", "Bio-degradable waste business. Not in ITR-1"),
    ("80JJAA", True, "", True, "", "Additional employee cost. Not in ITR-1"),
    ("80LA", False, "", True, "", "Offshore banking units / IFSC. Not in ITR-1"),
    ("80LA(1)", False, "", True, "", "Offshore banking units. Not in ITR-1"),
    ("80LA(1A)", True, "", True, "", "Unit in an International Financial Services Centre. Not in ITR-1"),
    ("80M", False, "", True, "min(claimed, os_dividends)", "Inter-corporate dividends passed on to shareholders: domestic companies, also u/s 115BAA"),
    ("80P", False, "", True, "", "Income of co-operative societies"),
    ("80PA", False, "", False, "", "Producer companies: not available to individuals"),
    ("80QQB", False, "", True, "min(claimed, param('ded_80qqb_cap'))", "Royalty income of authors"),
    ("80RRB", False, "", True, "min(claimed, param('ded_80rrb_cap'))", "Royalty on patents"),
    ("80TTA", False, "", True, "0 if is_senior else min(claimed, param('ded_80tta_cap'), savings_interest)", "Interest on savings accounts (not senior citizens)"),
    ("80TTB", False, "", True, "min(claimed, param('ded_80ttb_cap'), deposit_interest) if is_senior else 0", "Interest on deposits (senior citizens)"),
    ("80U", False, "", True, "param('ded_80u_severe') if severe else param('ded_80u')", "Person with disability (fixed amount)"),
]

SECTION_REFS = {
    "salary_17_1": "17(1)", "salary_17_2": "17(2)", "salary_17_3": "17(3)",
    "standard_deduction": "16(ia)", "entertainment_allowance": "16(ii)", "tax_on_employment": "16(iii)",
    "hra": "10(13A)", "lta": "10(5)", "gratuity": "10(10)", "commuted_pension": "10(10A)", "leave_encashment": "10(10AA)",
    "retrenchment": "10(10B)", "vrs": "10(10C)",
    "allowance_duty": "10(14)(i)", "allowance_personal": "10(14)(ii)", "retirement_benefit_account": "89A",
    "hp_std_deduction": "24(a)", "hp_interest": "24(b)", "hp_arrears": "25A",
    "family_pension_deduction": "57(iia)", "gift": "56(2)(x)", "ltcg_112a": "112A",
    "new_regime": "115BAC", "rebate": "87A", "relief_89": "89", "relief_90_91": "90 to 91",
    "interest_234a": "234A", "interest_234b": "234B", "interest_234c": "234C", "fee_234f": "234F", "fee_234i": "234-I",
    "royalty_fts": "115A", "revocable": "60 to 63",
    "pf_statutory": "10(11)", "pf_recognised": "10(12)", "hp_loss_setoff": "71(3A)", "hp_loss_cf": "71B",
    "round_total_income": "288A", "round_tax": "288B", "group_80cce": "80CCE",
    # the rest of the sheet, for the drop-downs and for "Where do I enter this?"
    "salaries": "15 to 17", "employer": "", "salary_17": "17", "salary_monthly": "17", "form_16": "203", "pension": "17(1)", "nps_employer": "17(1)", "exempt_10": "10",
    "perq_exempt": "17(2)", "perq_abroad": "10(7)", "perq_tax_paid": "10(10CC)",
    "house_property": "22 to 27", "self_occupied": "23(2)", "let_out": "23(1)", "deemed_let_out": "23(4)", "annual_value": "23(1)", "municipal_tax": "23(1)", "pass_through": "115UA, 115UB",
    "business": "28 to 44DB", "business_books": "28", "s44ad": "44AD", "s44ada": "44ADA", "s44ae": "44AE", "s44b": "44B", "s44bb": "44BB", "s44bba": "44BBA", "s44bbb": "44BBB", "s44da": "44DA",
    "s35": "35", "s35ad": "35AD", "s36": "36", "s40": "40", "s43b": "43B", "icds": "145A", "depreciation": "32", "speculation": "43(5)", "firm_partner": "28(v)", "futures_options": "43(5)",
    "capital_gains": "45 to 55A", "ltcg": "112", "stcg": "111A", "s54": "54", "s54b": "54B", "s54d": "54D", "s54ec": "54EC", "s54f": "54F", "s54g": "54G", "s54ga": "54GA",
    "other_sources": "56", "bank_interest": "56", "interest_income": "56", "interest_securities": "56(2)(id)", "kvp": "56", "nsc": "56", "dividends": "56(2)(i)", "winnings": "115BB", "special_rates": "115BB to 115BBJ",
    "rent_other": "56(2)(iii)", "rent_plant": "56(2)(ii)", "rent_expenses": "57(ii)", "other_expenses": "57(iii)", "other_sources_57_59": "56 to 59", "minor_child": "64(1A)", "clubbing": "60 to 64",
    "losses": "70 to 79", "loss_business": "72", "loss_speculation": "73", "loss_capital": "74", "loss_depreciation": "32(2)",
    "chapter_via": "80A to 80U", **{s.lower().replace("(", "").replace(")", ""): s for s in (
        "80C", "80CCC", "80CCD(1)", "80CCD(1B)", "80CCD(2)", "80CCH", "80D", "80DD", "80DDB", "80E", "80EE", "80EEA", "80EEB", "80G", "80GG", "80GGA", "80GGB", "80GGC", "80IA", "80IAB", "80IAC", "80IB", "80IBA", "80IC", "80IE",
        "80JJA", "80JJAA", "80LA", "80M", "80P", "80PA", "80QQB", "80RRB", "80TTA", "80TTB", "80U")},
    "agriculture": "10(1)", "surcharge": "", "cess": "", "tds": "199", "advance_tax": "208 to 211", "self_assessment": "140A", "exempt_income": "10", "minimum_tax": "115JB, 115JC", "minimum_tax_credit": "115JAA, 115JD",
}

# What a preparer has in hand, where no row says it in these words. Read backwards by "Where do I enter this?"
SECTION_WORDS = {
    "form_16": "form 16 part b annexure salary certificate gross salary", "salary_17": "payslip salary slip breakup basic da", "salary_monthly": "payslip month wise", "employer": "company name tan",
    "standard_deduction": "flat deduction", "tax_on_employment": "professional tax pt", "hra": "hra rent receipts landlord pan rent paid metro", "lta": "lta leave travel allowance tickets", "gratuity": "retirement benefit",
    "leave_encashment": "el encashment earned leave retirement", "commuted_pension": "lump sum pension", "pension": "retired monthly uncommuted annuity", "vrs": "voluntary retirement", "salary_17_2": "form 12ba perks",
    "nps_employer": "80ccd2 corporate nps", "pf_statutory": "epf gpf vpf provident fund interest", "pf_recognised": "epf vpf provident fund interest",
    "house_property": "rent flat building home", "self_occupied": "own house residence", "let_out": "rented house tenant rent received", "deemed_let_out": "second third house vacant", "annual_value": "rent received tenant", "municipal_tax": "corporation property tax",
    "hp_interest": "home loan housing emi pre construction interest certificate", "hp_arrears": "old rent",
    "s44ad": "small business turnover presumptive shop trader", "s44ada": "professional doctor lawyer consultant freelancer presumptive", "s44ae": "truck lorry goods carriage", "firm_partner": "partner remuneration share profit", "futures_options": "derivatives trading f&o fno", "speculation": "intraday trading",
    "business_books": "balance sheet profit loss account pl", "capital_gains": "sale property flat land gold", "ltcg": "sale property land long term", "stcg": "sale short term shares", "ltcg_112a": "shares mutual fund equity sale broker statement zerodha demat stt",
    "bank_interest": "fd fixed deposit term deposit savings account recurring rd interest certificate post office", "interest_income": "bonds debentures loan given refund", "dividends": "shares mutual fund payout", "winnings": "lottery game show online gaming betting horse race",
    "gift": "gift received cash relative", "family_pension_deduction": "widow spouse pension", "minor_child": "son daughter child interest clubbing", "clubbing": "spouse wife husband income transferred", "kvp": "kisan vikas patra", "nsc": "national savings certificate accrued",
    "losses": "carry forward carried set off earlier year last year", "80c": "lic ppf elss epf nsc tuition fees school principal insurance investment sukanya", "80ccd1": "nps own tier", "80ccd1b": "nps additional 50000 tier", "80ccd2": "nps employer corporate", "80cch": "agnipath",
    "80d": "mediclaim medical insurance health parents mother father senior preventive checkup", "80dd": "disabled dependant handicap", "80ddb": "cancer kidney specified disease treatment", "80e": "student higher education loan", "80ee": "first home loan", "80eea": "affordable house loan",
    "80eeb": "ev car scooter", "80g": "donation pm cares relief fund temple trust ngo", "80gg": "rent paid without hra form 10ba", "80ggc": "election electoral donation", "80tta": "savings interest", "80ttb": "senior citizen deposit interest fd", "80u": "self disability handicap",
    "agriculture": "farm farming crop land", "rebate": "tax rebate", "relief_89": "form 10e arrears", "relief_90_91": "form 67 foreign tax credit dtaa", "tds": "form 16 part a form 16a 26as tds tcs tax deducted collected source deductor form 16b 16c",
    "advance_tax": "challan 280 bsr instalment advance", "self_assessment": "challan 280 bsr self assessment paid", "exempt_income": "ppf interest lic maturity tax free bonds exempt", "minimum_tax": "amt mat book profit", "minimum_tax_credit": "amt mat credit",
}

# ---- Years before AY: only the tax of an individual on a given income, which relief u/s 89 needs (apps/salary/relief89.py).
# A year becomes available for a claim by a line in EARLIER_YEARS. A.Y. 2020-21 has no new regime.
OLD_SLABS = [row for row in SLABS if row[0] == OLD]  # the same in every one of these years
_new = lambda *ends: [(NEW, "general", lo, hi, rate) for (lo, rate), (hi, _) in zip(ends, [*ends[1:], (None, None)])]
NEW_2020 = _new((0, 0), (250000, 5), (500000, 10), (750000, 15), (1000000, 20), (1250000, 25), (1500000, 30))  # s.115BAC(1), Finance Act 2020
NEW_2023 = _new((0, 0), (300000, 5), (600000, 10), (900000, 15), (1200000, 20), (1500000, 30))  # s.115BAC(1A), Finance Act 2023
NEW_2024 = _new((0, 0), (300000, 5), (700000, 10), (1000000, 15), (1200000, 20), (1500000, 30))  # Finance (No. 2) Act 2024
# rebate u/s 87A (income limit, maximum, marginal relief above the limit) and the surcharge rate above Rs 5 crore
REBATE_OLD, REBATE_2023 = (500000, 12500, 0), (700000, 25000, 1)
EARLIER_YEARS = {
    "2020-21": {OLD: (OLD_SLABS, REBATE_OLD, 37)},  # VERIFY: the surcharge of 25% and 37%
    "2021-22": {OLD: (OLD_SLABS, REBATE_OLD, 37), NEW: (NEW_2020, REBATE_OLD, 37)},  # VERIFY: the rebate under the new regime, here and in the next two years
    "2022-23": {OLD: (OLD_SLABS, REBATE_OLD, 37), NEW: (NEW_2020, REBATE_OLD, 37)},
    "2023-24": {OLD: (OLD_SLABS, REBATE_OLD, 37), NEW: (NEW_2020, REBATE_OLD, 37)},
    "2024-25": {OLD: (OLD_SLABS, REBATE_OLD, 37), NEW: (NEW_2023, REBATE_2023, 25)},  # VERIFY: marginal relief above Rs 7 lakh, here and in the next year
    "2025-26": {OLD: (OLD_SLABS, REBATE_OLD, 37), NEW: (NEW_2024, REBATE_2023, 25)},
}
SAME_IN_ALL = ("cess_rate", "agri_integration_min", *(f"surcharge_{what}_{n}" for n in (1, 2, 3, 4) for what in ("threshold", "rate")))


def earlier_rows(ay: str):
    """The database rows of an earlier year: (slabs, params)."""
    slabs, params = [], []
    for regime, (rows, (limit, most, marginal), top_surcharge) in EARLIER_YEARS[ay].items():
        slabs += [(INDIVIDUAL, *row) for row in rows]
        values = {k: PARAMS[k][1] for k in SAME_IN_ALL} | {"surcharge_rate_4": top_surcharge, "rebate_87a_income_limit": limit, "rebate_87a_max": most, "rebate_87a_marginal_relief": marginal}
        params += [(INDIVIDUAL, regime, k, v, f"{PARAMS[k][2]}. For relief u/s 89", "") for k, v in values.items()]
    return slabs, params


# Years for which only the salary of a TDS return can be worked out; a return of income cannot be begun in them (year_is_open).
# A.Y. 2027-28, Tax Year 2026-27: the slabs, rebate, standard deduction, surcharge and cess are those of the year before. CA to confirm.
TDS_SALARY_YEARS = ("2027-28",)
TDS_ONLY = "tds_salary_only"


def salary_rows(ay: str):
    """The rows of such a year: those of an individual and of every status. A date of the year itself moves with it."""
    later = parse_ay(ay) - parse_ay(AY)
    mine = (INDIVIDUAL, ALL)

    def moved(v):
        return f"{int(v[:4]) + later}{v[4:]}" if isinstance(v, str) and re.fullmatch(rf"{parse_ay(AY)}-\d\d-\d\d", v) else v
    slabs, params, heads = rule_rows()
    return ([r for r in slabs if r[0] in mine], [(s, r, k, moved(v), d, ref) for s, r, k, v, d, ref in params if s in mine]
            + [(ALL, ALL, TDS_ONLY, 1, "1 = loaded for the salary in TDS returns only. CA to confirm the rates of this year", "")], [r for r in heads if r[0] in mine])


# s.115BAA(2)(i): no Chapter VI-A deduction except these. 80LA is for a unit in an International Financial Services Centre.
VIA_UNDER_115BAA = {"80JJAA", "80M", "80LA", "80LA(1A)"}


def rule_rows():
    """The database rows: (slabs, params, head rules). See STATUS AND REGIME above."""
    slabs = [(INDIVIDUAL, *row) for row in SLABS] + [(status, *row) for status in AS_INDIVIDUAL for row in SLABS if row[1] == "general"]
    slabs += [(COOP, NORMAL, "general", *row) for row in COOP_SLABS]
    slabs += [(status, regime, "general", 0, None, rate) for status, regime, rate in FLAT_RATES]
    params = []
    for key, (new, old, desc, ref) in PARAMS.items():
        owners = next((who for keys, who in OWNERS if key in keys), (ALL,))
        for status in owners:
            if new == old:
                params.append((status, ALL, key, new, desc, ref))
            elif status == ALL:  # the new regime's figure, and the one for every other regime
                params += [(ALL, NEW, key, new, desc, ref), (ALL, ALL, key, old, desc, ref)]
            else:
                params += [(status, NEW, key, new, desc, ref), (status, OLD, key, old, desc, ref)]
    params += [(status, regime, key, v, *DESCRIBE[key]) for (status, regime), values in STATUS_PARAMS.items() for key, v in values.items()]
    heads = []
    for section, new_ok, new_cap, old_ok, old_cap, desc in HEAD_RULES:
        baa = section in VIA_UNDER_115BAA if section.startswith("80") else new_ok
        heads += [(ALL, NEW, section, new_ok, new_cap, desc), (ALL, ALL, section, old_ok, old_cap, desc),
                  (ALL, BAA, section, baa, old_cap, desc)]
    return slabs, params, heads
