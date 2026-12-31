"""
TDS and TCS as data: the two Acts, form numbers, rates with limits, interest and fee, due dates, rights.

NOT YET CONFIRMED BY A CHARTERED ACCOUNTANT: every rate, limit and date is loaded with ca_confirmed = False. The screen
"Rates and dates" shows that, and a firm confirms or changes its own copy there.

Sources
  2026-27   the build instructions of 27-12-2026, with the payment codes of the official file formats of Forms 138, 140, 143 and 144
            (Protean, versions of July 2026). Where the two differ the official code was taken: 1011 is the development agreement
            (s.393(1) Table 3(ii)); the purchase of property (3(i)) has no code in Form 140, because it is reported in Form 141 only.
  2025-26   rate charts published for that year (taxguru.in, tdsman.com), read on 27-12-2026. The official chart could not be opened.
"""
import datetime as dt

from .models import (ANY, COMPANY, CONTRACT, EXCESS_ONLY, FULL_ON_CROSS, INDIVIDUAL, NEW_LAW, NIL, NON_RESIDENT, OLD_LAW, PER_MONTH, PER_TXN, PROPERTY, PROPERTY_NR, RENT, RESIDENT,
                     SALARY, SINGLE_OR_TOTAL, TCS, VDA)

d = dt.date
NEW, FY26, OLD_END, OLD_FY25, LONG_AGO = d(2026, 4, 1), d(2025, 4, 1), d(2026, 3, 31), d(2025, 3, 31), d(2000, 4, 1)
NEW_SRC = "Income-tax Act, 2025; code from the official file format (July 2026)"
OLD_SRC = "Rate charts of FY 2025-26 (taxguru.in, tdsman.com), read on 27-12-2026"

LAWS = [  # code, name, from, to, words
    (OLD_LAW, "Income-tax Act, 1961", LONG_AGO, OLD_END, {
        "year": "Financial Year", "code": "Section", "challan": "ITNS 281", "late_interest": "201(1A)", "late_fee": "234E", "no_pan": "206AA", "lower": "197", "declaration": "15G / 15H",
        "deductor": "Deductor", "deductee": "Deductee", "statement": "26AS", "portal_act": "Income Tax Act 1961", "demand_interest": "220(2)",
        "remittance_form": "15CA", "book_form": "24G", "audit": "3CD", "audit_deducted": "34(a)", "audit_returns": "34(b)", "audit_interest": "34(c)", "audit_not_deducted": "21(b)"}),
    (NEW_LAW, "Income-tax Act, 2025", NEW, None, {
        "year": "Tax Year", "code": "Payment code", "challan": "ITNS 281N", "late_interest": "398(3)", "late_fee": "427", "no_pan": "397(2)", "lower": "395", "declaration": "121",
        "deductor": "Deductor", "deductee": "Deductee", "statement": "168", "portal_act": "Income Tax Act 2025", "demand_interest": "",  # CA: the section is still to be named
        "remittance_form": "145", "book_form": "24G", "audit": "26", "audit_deducted": "", "audit_returns": "", "audit_interest": "", "audit_not_deducted": ""}),  # CA: the clause numbers of Form 26 are still to be entered
]

FORMS = [  # law, purpose, number, title, certificate, schedule, identified by, control sheet
    (OLD_LAW, SALARY, "24Q", "Tax deducted from salary", "16", "", "TAN", "Form 27A"),
    (OLD_LAW, RESIDENT, "26Q", "Tax deducted from payments to residents, other than salary", "16A", "", "TAN", "Form 27A"),
    (OLD_LAW, NON_RESIDENT, "27Q", "Tax deducted from payments to non-residents, other than salary", "16A", "", "TAN", "Form 27A"),
    (OLD_LAW, TCS, "27EQ", "Tax collected at source", "27D", "", "TAN", "Form 27A"),
    (OLD_LAW, PROPERTY, "26QB", "Purchase of immovable property", "16B", "", "PAN", ""),
    (OLD_LAW, RENT, "26QC", "Rent paid by an individual or HUF", "16C", "", "PAN", ""),
    (OLD_LAW, CONTRACT, "26QD", "Contractor or professional paid by an individual or HUF", "16D", "", "PAN", ""),
    (OLD_LAW, VDA, "26QE", "Transfer of a virtual digital asset", "16E", "", "PAN", ""),
    (NEW_LAW, SALARY, "138", "Tax deducted from salary", "130", "", "TAN", "Control totals"),
    (NEW_LAW, RESIDENT, "140", "Tax deducted from payments to residents, other than salary", "131", "", "TAN", "Control totals"),
    (NEW_LAW, NON_RESIDENT, "144", "Tax deducted from payments to non-residents, other than salary", "131", "", "TAN", "Control totals"),
    (NEW_LAW, TCS, "143", "Tax collected at source", "133", "", "TAN", "Control totals"),
    (NEW_LAW, RENT, "141", "Rent paid by an individual or HUF", "132", "A", "PAN", ""),
    (NEW_LAW, PROPERTY, "141", "Purchase of immovable property", "132", "B", "PAN", ""),
    (NEW_LAW, CONTRACT, "141", "Contractor, professional or agent paid by an individual or HUF", "132", "C", "PAN", ""),
    (NEW_LAW, VDA, "141", "Transfer of a virtual digital asset", "132", "D", "PAN", ""),
    (NEW_LAW, PROPERTY_NR, "141", "Property bought from a non-resident by a resident individual or HUF", "132", "E", "PAN", ""),
]
FORM_BEGINS = {(NEW_LAW, PROPERTY_NR): d(2026, 10, 1)}

# The part of the salary certificate that the employer makes. A line: number, words, what stands in it (figures of tds/salary.py added up and taken
# off; @exempt and @deductions: one line for each), and how: head, part (first column), sum (second column), total (second column, bold).
# Form 130 of the 2025 Act has none here yet: its lines have to be entered first. CA
OWN_PART = {(OLD_LAW, SALARY): {
    "regime": "Taxed under the new regime, section 115BAC(1A)",
    "lines": [
        ["1.", "Gross salary", "", "head"], ["(a)", "Salary, section 17(1)", "s17_1", "part"], ["(b)", "Value of perquisites, section 17(2)", "s17_2", "part"], ["(c)", "Profits in lieu of salary, section 17(3)", "s17_3", "part"],
        ["(d)", "Total", "s17_1+s17_2+s17_3", "total"], ["(e)", "Salary from other employers, as reported", "other_salary", "sum"],
        ["2.", "Less: allowances exempt under section 10", "@exempt", "head"], ["", "Total exempt", "exempt", "total"], ["3.", "Salary from this employer: 1(d) less 2", "taxable", "total"],
        ["4.", "Less: deductions under section 16", "", "head"], ["(a)", "Standard deduction, section 16(ia)", "std", "part"], ["(b)", "Entertainment allowance, section 16(ii)", "entertainment", "part"],
        ["(c)", "Tax on employment, section 16(iii)", "ptax", "part"], ["5.", "Total of 4", "std+entertainment+ptax", "total"], ["6.", 'Income under the head "Salaries": 3 and 1(e), less 5', "salaries", "total"],
        ["7.", "Other income reported by the employee", "", "head"], ["(a)", "Income or loss from house property", "house_property", "part"], ["(b)", "Income from other sources", "other_sources", "part"],
        ["8.", "Total of 7", "house_property+other_sources", "total"], ["9.", "Gross total income: 6 and 8", "gti", "total"],
        ["10.", "Deductions under Chapter VI-A", "@deductions", "head"], ["11.", "Total deductible under Chapter VI-A", "via_total", "total"], ["12.", "Total taxable income: 9 less 11", "total_income", "total"],
        ["13.", "Tax on total income", "tax", "sum"], ["14.", "Rebate, section 87A", "rebate", "sum"], ["15.", "Surcharge", "surcharge", "sum"], ["16.", "Health and education cess", "cess", "sum"],
        ["17.", "Tax payable: 13, 15 and 16, less 14", "tax+surcharge+cess-rebate", "total"], ["18.", "Less: relief under section 89", "relief", "sum"], ["19.", "Net tax payable: 17 less 18", "net_tax", "total"]],
    "statement": {"title": "Form 12BA: statement of perquisites and profits in lieu of salary", "profits": "Total value of profits in lieu of salary, section 17(3)", "tax_by_employer": "10(10CC)"}}}

R, NR, C = [RESIDENT], [NON_RESIDENT], [TCS]


def _new(code, table, short, nature, rate, limit_type=NIL, limit=None, old="", payee=ANY, section="393(1)", forms=R, **more):
    return {"law": NEW_LAW, "code": code, "section": section, "table_ref": table, "short": short, "nature": nature, "rate": rate, "limit_type": limit_type, "limit": limit, "old_section": old,
            "payee": payee, "forms": forms, "valid_from": NEW, "source": NEW_SRC, **more}


def _old(code, section, short, rate, limit_type=NIL, limit=None, payee=ANY, forms=R, **more):
    return {"law": OLD_LAW, "code": code, "section": section, "short": short, "nature": more.pop("nature", short), "rate": rate, "limit_type": limit_type, "limit": limit, "old_section": section,
            "payee": payee, "forms": forms, "valid_from": FY26, "valid_to": OLD_END, "source": OLD_SRC, **more}


DECLARED = {"declaration_allowed": True}
NO_RATE = "Rate and limit are still to be loaded: type the rate"
RULES = [
    # ---- residents, section 393(1)
    _new("1004", "", "PF balance paid to an employee", "Payment of the accumulated balance due to an employee", None, old="192A", section="392(7)", forms=R + NR, **DECLARED),
    _new("1005", "1(i)", "Insurance commission", "Commission or brokerage, insurance", "2", FULL_ON_CROSS, "20000", "194D", "NOT_COMPANY", **DECLARED),
    _new("1005", "1(i)", "Insurance commission", "Commission or brokerage, insurance", "10", FULL_ON_CROSS, "20000", "194D", COMPANY, **DECLARED),
    _new("1006", "1(ii)", "Commission or brokerage", "Commission or brokerage, others", "2", FULL_ON_CROSS, "20000", "194H"),
    _new("1008", "2(ii).D(a)", "Rent, plant or machinery", "Rent of machinery, plant or equipment, by a specified person", "2", PER_MONTH, "50000", "194I(a)", limit_group="RENT", **DECLARED),
    _new("1009", "2(ii).D(b)", "Rent, land, building or furniture", "Rent of land, building, furniture or fittings, by a specified person", "10", PER_MONTH, "50000", "194I(b)", limit_group="RENT", **DECLARED),
    _new("", "2(i)", "Rent paid by an individual or HUF", "Rent paid by an individual or HUF that is not a specified person", "2", PER_MONTH, "50000", "194-IB", forms=[RENT]),
    _new("", "3(i)", "Purchase of immovable property", "Transfer of immovable property other than agricultural land", "1", PER_TXN, "5000000", "194-IA", forms=[PROPERTY], limit_included=True),
    _new("1011", "3(ii)", "Joint development agreement", "Consideration, not in kind, under an agreement referred to in section 67(14)", None, NIL, None, "194-IC", payer_condition=NO_RATE),
    _new("1012", "3(iii)", "Compensation for land acquired", "Compensation on acquisition of certain immovable property", None, NIL, None, "194LA", payer_condition=NO_RATE),
    _new("1013", "4(i)", "Income from mutual fund units", "Income in respect of units of a specified mutual fund", "10", FULL_ON_CROSS, "10000", "194K", **DECLARED),
    _new("1014", "4(ii)", "Business trust: interest", "Interest from units of a business trust, to a resident", None, NIL, None, "194LBA(a)", payer_condition=NO_RATE),
    _new("1015", "4(ii)", "Business trust: dividend", "Dividend from units of a business trust, to a resident", None, NIL, None, "194LBA(b)", payer_condition=NO_RATE),
    _new("1016", "4(ii)", "Business trust: rent", "Rent from units of a real estate investment trust, to a resident", None, NIL, None, "194LBA", payer_condition=NO_RATE),
    _new("1017", "4(iii)", "Investment fund units", "Income in respect of units of an investment fund", None, NIL, None, "194LBB", payer_condition=NO_RATE),
    _new("1018", "4(iv)", "Securitisation trust", "Income from an investment in a securitisation trust", None, NIL, None, "194LBC", payer_condition=NO_RATE),
    _new("1019", "5(i)", "Interest on securities", "Interest on securities", "10", FULL_ON_CROSS, "10000", "193", **DECLARED),
    _new("1020", "5(ii).D(a)", "Bank interest, senior citizen", "Interest paid by a bank, co-operative society or post office to a senior citizen", "10", FULL_ON_CROSS, "100000", "194A", "SENIOR", limit_group="BANK", **DECLARED),
    _new("1021", "5(ii).D(b)", "Bank interest, others", "Interest paid by a bank, co-operative society or post office to anyone else", "10", FULL_ON_CROSS, "50000", "194A", "NOT_SENIOR", limit_group="BANK", **DECLARED),
    _new("1022", "5(iii)", "Other interest", "Interest other than interest on securities, by any other payer", "10", FULL_ON_CROSS, "10000", "194A", **DECLARED),
    _new("1023", "6(i).D(a)", "Contractor, individual or HUF", "Payment for work under a contract, to an individual or HUF", "1", SINGLE_OR_TOTAL, "100000", "194C", "IND_HUF", single_limit="30000", limit_group="CONTRACT"),
    _new("1024", "6(i).D(b)", "Contractor, others", "Payment for work under a contract, to anyone but an individual or HUF", "2", SINGLE_OR_TOTAL, "100000", "194C", "NOT_IND_HUF", single_limit="30000", limit_group="CONTRACT"),
    _new("", "6(ii)", "Contract, commission or fees paid by an individual or HUF", "Contract, commission, brokerage or professional fees paid by an individual or HUF", "2", FULL_ON_CROSS, "5000000", "194M", forms=[CONTRACT]),
    _new("1026", "6(iii).D(a)", "Technical fees, film royalty, call centre", "Fees for technical services, royalty for films, or a payee that runs a call centre", "2", FULL_ON_CROSS, "50000", "194J(a)", limit_group="TECHNICAL"),
    _new("1027", "6(iii).D(b)", "Professional fees, other royalty, non-compete", "Fees for professional services, royalty, non-compete fees", "10", FULL_ON_CROSS, "50000", "194J(b)", limit_group="PROFESSIONAL"),
    _new("1028", "6(iii).D(b)", "Director's fees, not salary", "Remuneration, fees or commission to a director, other than salary", "10", NIL, None, "194J"),
    _new("1029", "7", "Dividend", "Dividend, also on preference shares", "10", FULL_ON_CROSS, "10000", "194", INDIVIDUAL, **DECLARED),
    _new("1029", "7", "Dividend", "Dividend, also on preference shares", "10", NIL, None, "194", "NOT_INDIVIDUAL", **DECLARED),
    _new("1030", "8(i)", "Life insurance, income part", "Sum under a life insurance policy, on the income in it", "2", FULL_ON_CROSS, "100000", "194DA", **DECLARED),
    _new("1031", "8(ii)", "Purchase of goods", "Purchase of goods", "0.1", EXCESS_ONLY, "5000000", "194Q", no_pan_rate="5", payer_condition="Only if the buyer's turnover of last year was above 10 crore"),
    _new("1033", "8(iv)", "Business benefit or perquisite", "Benefit or perquisite from business or profession", "10", FULL_ON_CROSS, "20000", "194R", limit_group="BENEFIT"),
    _new("1034", "8(iv) Note 6", "Business benefit in kind", "Benefit or perquisite in kind: the tax was paid before it was released", "10", FULL_ON_CROSS, "20000", "194R", limit_group="BENEFIT", in_kind=True),
    _new("1035", "8(v)", "E-commerce sales", "Sale through an e-commerce operator, by an individual or HUF who gave a PAN", "0.1", FULL_ON_CROSS, "500000", "194-O", "IND_HUF", no_pan_rate="5", limit_needs_pan=True),
    _new("1035", "8(v)", "E-commerce sales", "Sale through an e-commerce operator", "0.1", NIL, None, "194-O", "NOT_IND_HUF", no_pan_rate="5"),
    _new("1037", "8(vi)", "Virtual digital asset", "Transfer of a virtual digital asset", "1", FULL_ON_CROSS, "10000", "194S", limit_group="VDA", payer_condition="Payer other than a specified individual or HUF"),
    _new("1038", "8(vi) Note 6", "Virtual digital asset, in kind", "Transfer of a virtual digital asset, in kind: the tax was paid before it was released", "1", FULL_ON_CROSS, "10000", "194S", limit_group="VDA", in_kind=True),
    _new("", "8(vi)", "Virtual digital asset, by an individual or HUF", "Transfer of a virtual digital asset, paid by a specified individual or HUF", "1", FULL_ON_CROSS, "50000", "194S", forms=[VDA]),
    _new("1032", "8(iii)", "Senior citizen, pension and interest", "Tax deducted by the bank of a specified senior citizen, at the rates in force", None, NIL, None, "194P", "SENIOR", forms=[SALARY]),
    # ---- anyone, section 393(3)
    _new("1058", "1", "Lottery, card games, betting", "Winnings from a lottery, crossword puzzle, card game, gambling or betting", "30", PER_TXN, "10000", "194B", section="393(3)", forms=R + NR),
    _new("1059", "1 Note 2", "Lottery, in kind", "Winnings in kind: the tax was paid before they were released", "30", PER_TXN, "10000", "194B", section="393(3)", forms=R + NR, in_kind=True),
    _new("1060", "2", "Online games", "Net winnings from online games", "30", NIL, None, "194BA", section="393(3)", forms=R + NR),
    _new("1061", "2 Note 2", "Online games, in kind", "Net winnings from online games in kind: the tax was paid before they were released", "30", NIL, None, "194BA", section="393(3)", forms=R + NR, in_kind=True),
    _new("1062", "3", "Horse race", "Winnings from a horse race", "30", PER_TXN, "10000", "194BB", section="393(3)", forms=R + NR),
    _new("1063", "4", "Lottery ticket commission", "Commission, remuneration or prize on lottery tickets", "2", FULL_ON_CROSS, "20000", "194G", section="393(3)", forms=R + NR),
    _new("1064", "5.D(a)", "Cash withdrawal, co-operative society", "Cash paid by a bank to a co-operative society", "2", EXCESS_ONLY, "30000000", "194N", "COOP", section="393(3)", forms=R + NR),
    _new("1065", "5.D(b)", "Cash withdrawal, others", "Cash paid by a bank to anyone but a co-operative society", "2", EXCESS_ONLY, "10000000", "194N", "NOT_COOP", section="393(3)", forms=R + NR),
    _new("1066", "6", "National savings scheme", "Amount referred to in section 80CCA(2)(a) of the Income-tax Act, 1961", None, NIL, None, "194EE", payer_condition=NO_RATE, section="393(3)", forms=R + NR, **DECLARED),
    _new("1067", "7", "Firm to partner", "Remuneration, commission, bonus or interest to a partner of the firm", "10", FULL_ON_CROSS, "20000", "194T", section="393(3)", forms=R + NR),
    # ---- salary, section 392: at the average rate of the year, which the salary engine works out
    _new("1001", "", "Salary, Government employee", "Salary to Government employees other than of the Union", None, old="192", section="392", forms=[SALARY]),
    _new("1002", "", "Salary, other employee", "Salary to employees other than of the Government", None, old="192", section="392", forms=[SALARY]),
    _new("1003", "", "Salary, Union Government employee", "Salary to employees of the Union Government", None, old="192", section="392", forms=[SALARY]),
    # ---- TCS, section 394(1)
    _new("1068", "1", "Alcoholic liquor", "Sale of alcoholic liquor for human consumption", "2", old="206C(1)", section="394(1)", forms=C, **DECLARED),
    _new("1069", "2", "Tendu leaves", "Sale of tendu leaves", "2", old="206C(1)", section="394(1)", forms=C, **DECLARED),
    _new("1070", "3", "Timber, forest lease", "Sale of timber obtained under a forest lease", "2", old="206C(1)", section="394(1)", forms=C, **DECLARED),
    _new("1071", "3", "Timber, other than forest lease", "Sale of timber obtained by any mode other than a forest lease", None, old="206C(1)", section="394(1)", forms=C, **DECLARED),
    _new("1072", "3", "Other forest produce", "Sale of any other forest produce obtained under a forest lease", None, old="206C(1)", section="394(1)", forms=C, **DECLARED),
    _new("1073", "4", "Scrap", "Sale of scrap", "2", old="206C(1)", section="394(1)", forms=C, **DECLARED),
    _new("1074", "5", "Coal, lignite or iron ore", "Sale of coal, lignite or iron ore", "2", old="206C(1)", section="394(1)", forms=C, **DECLARED),
    _new("1075", "6.D(a)", "Motor vehicle", "Sale of a motor vehicle above the limit, on the full price", "1", PER_TXN, "1000000", "206C(1F)", section="394(1)", forms=C),
    *[_new(code, "6.D(b)", short, f"Sale of {short[0].lower()}{short[1:]} above the limit, on the full price", "1", PER_TXN, "1000000", "206C(1F)", section="394(1)", forms=C) for code, short in (
        ("1076", "Wrist watch"), ("1077", "Art piece: antique, painting, sculpture"), ("1078", "Collectibles: coin, stamp"), ("1079", "Yacht, rowing boat, canoe, helicopter"), ("1080", "Pair of sunglasses"),
        ("1081", "Bag: handbag, purse"), ("1082", "Pair of shoes"), ("1083", "Sportswear and equipment: golf kit, ski-wear"), ("1084", "Home theatre system"), ("1085", "Horse for racing or polo"))],
    _new("1086", "7.D(a)", "Remittance abroad, education or medical", "Remittance under the Liberalised Remittance Scheme for education or medical treatment", "2", EXCESS_ONLY, "1000000", "206C(1G)", section="394(1)", forms=C, limit_group="LRS",
         payer_condition="No tax if it is paid from an education loan"),
    _new("1087", "7.D(b)", "Remittance abroad, other purpose", "Remittance under the Liberalised Remittance Scheme for any other purpose", "20", EXCESS_ONLY, "1000000", "206C(1G)", section="394(1)", forms=C, limit_group="LRS"),
    _new("1088", "8.D(a)", "Overseas tour package", "Overseas tour programme package, up to the limit", "2", old="206C(1G)", section="394(1)", forms=C),
    _new("1089", "8.D(b)", "Overseas tour package, above the limit", "Overseas tour programme package, above the limit", "2", old="206C(1G)", section="394(1)", forms=C),
    *[_new(code, "9", short, nature, None, old="206C(1C)", section="394(1)", forms=C) for code, short, nature in (
        ("1090", "Parking lot", "Use of a parking lot for business"), ("1091", "Toll plaza", "Use of a toll plaza for business"), ("1092", "Mine or quarry", "Use of a mine or quarry for business"))],

    # ==== FY 2025-26, Income-tax Act, 1961
    _old("2AA", "192A", "PF balance paid to an employee", None, forms=R + NR, **DECLARED),
    _old("193", "193", "Interest on securities", "10", FULL_ON_CROSS, "10000", **DECLARED),
    _old("194", "194", "Dividend", "10", FULL_ON_CROSS, "10000", INDIVIDUAL, **DECLARED),
    _old("194", "194", "Dividend", "10", NIL, None, "NOT_INDIVIDUAL", **DECLARED),
    _old("94A", "194A", "Interest, senior citizen, by a bank", "10", FULL_ON_CROSS, "100000", "SENIOR", **DECLARED),
    _old("94A", "194A", "Interest other than on securities", "10", FULL_ON_CROSS, "10000", "NOT_SENIOR", payer_condition="A bank, co-operative society or post office has a limit of 50,000", **DECLARED),
    _old("94B", "194B", "Lottery, card games, betting", "30", PER_TXN, "10000", forms=R + NR),
    _old("4BP", "194B-P", "Lottery, in kind", "30", PER_TXN, "10000", forms=R + NR, in_kind=True),
    _old("4BB", "194BB", "Horse race", "30", PER_TXN, "10000", forms=R + NR),
    _old("9BA", "194BA", "Online games", "30", forms=R + NR),
    _old("4AP", "194BA-P", "Online games, in kind", "30", forms=R + NR, in_kind=True),
    _old("94C", "194C", "Contractor, individual or HUF", "1", SINGLE_OR_TOTAL, "100000", "IND_HUF", single_limit="30000"),
    _old("94C", "194C", "Contractor, others", "2", SINGLE_OR_TOTAL, "100000", "NOT_IND_HUF", single_limit="30000"),
    _old("94D", "194D", "Insurance commission", "2", FULL_ON_CROSS, "20000", "NOT_COMPANY", **DECLARED),
    _old("94D", "194D", "Insurance commission", "10", FULL_ON_CROSS, "20000", COMPANY, **DECLARED),
    _old("4DA", "194DA", "Life insurance, income part", "2", FULL_ON_CROSS, "100000", **DECLARED),
    _old("4EE", "194EE", "National savings scheme", "10", FULL_ON_CROSS, "2500", **DECLARED),
    _old("94G", "194G", "Lottery ticket commission", "2", FULL_ON_CROSS, "20000"),
    _old("94H", "194H", "Commission or brokerage", "2", FULL_ON_CROSS, "20000"),
    _old("4IA", "194I(a)", "Rent, plant or machinery", "2", PER_MONTH, "50000", limit_group="RENT", **DECLARED),
    _old("4IB", "194I(b)", "Rent, land, building or furniture", "10", PER_MONTH, "50000", limit_group="RENT", **DECLARED),
    _old("9IA", "194-IA", "Purchase of immovable property", "1", PER_TXN, "5000000", forms=[PROPERTY], limit_included=True),
    _old("9IB", "194-IB", "Rent paid by an individual or HUF", "2", PER_MONTH, "50000", forms=[RENT]),
    _old("4IC", "194-IC", "Joint development agreement", "10"),
    _old("4JA", "194J(a)", "Technical fees, film royalty, call centre", "2", FULL_ON_CROSS, "50000"),
    _old("4JB", "194J(b)", "Professional fees, other royalty, non-compete, director's fees", "10", FULL_ON_CROSS, "50000", payer_condition="No limit for the fees of a director"),
    _old("94K", "194K", "Income from mutual fund units", "10", FULL_ON_CROSS, "10000", **DECLARED),
    _old("94L", "194LA", "Compensation for land acquired", "10", FULL_ON_CROSS, "500000"),
    _old("BA1", "194LBA(a)", "Business trust: interest", "10"),
    _old("BA2", "194LBA(b)", "Business trust: dividend", "10"),
    _old("LBB", "194LBB", "Investment fund units", "10"),
    _old("LBC", "194LBC", "Securitisation trust", "10"),
    _old("94M", "194M", "Contract, commission or fees paid by an individual or HUF", "2", FULL_ON_CROSS, "5000000", forms=[CONTRACT]),
    _old("94N", "194N", "Cash withdrawal", "2", EXCESS_ONLY, "10000000", "NOT_COOP", forms=R + NR),
    _old("4NC", "194NC", "Cash withdrawal, co-operative society", "2", EXCESS_ONLY, "30000000", "COOP", forms=R + NR),
    _old("94O", "194-O", "E-commerce sales", "0.1", FULL_ON_CROSS, "500000", "IND_HUF", no_pan_rate="5", limit_needs_pan=True),
    _old("94O", "194-O", "E-commerce sales", "0.1", NIL, None, "NOT_IND_HUF", no_pan_rate="5"),
    _old("94Q", "194Q", "Purchase of goods", "0.1", EXCESS_ONLY, "5000000", no_pan_rate="5", payer_condition="Only if the buyer's turnover of last year was above 10 crore"),
    _old("94R", "194R", "Business benefit or perquisite", "10", FULL_ON_CROSS, "20000", limit_group="BENEFIT"),
    _old("4RP", "194R-P", "Business benefit in kind", "10", FULL_ON_CROSS, "20000", limit_group="BENEFIT", in_kind=True),
    _old("94S", "194S", "Virtual digital asset", "1", FULL_ON_CROSS, "10000", limit_group="VDA"),
    _old("4SP", "194S-P", "Virtual digital asset, in kind", "1", FULL_ON_CROSS, "10000", limit_group="VDA", in_kind=True),
    _old("", "194S", "Virtual digital asset, by an individual or HUF", "1", FULL_ON_CROSS, "50000", forms=[VDA]),
    _old("94T", "194T", "Firm to partner", "10", FULL_ON_CROSS, "20000", forms=R + NR),
    _old("92A", "192", "Salary, Government employee", None, forms=[SALARY]),
    _old("92B", "192", "Salary, other employee", None, forms=[SALARY]),
    _old("92C", "192", "Salary, Union Government employee", None, forms=[SALARY]),
    _old("94P", "194P", "Senior citizen, pension and interest", None, NIL, None, "SENIOR", forms=[SALARY]),
    _old("A", "206C(1)", "Alcoholic liquor", "1", forms=C, **DECLARED),
    _old("B", "206C(1)", "Timber, forest lease", "2", forms=C, **DECLARED),
    _old("C", "206C(1)", "Timber, other than forest lease", "2", forms=C, **DECLARED),
    _old("E", "206C(1)", "Scrap", "1", forms=C, **DECLARED),
    _old("F", "206C(1C)", "Parking lot", "2", forms=C),
    _old("G", "206C(1C)", "Toll plaza", "2", forms=C),
    _old("H", "206C(1C)", "Mine or quarry", "2", forms=C),
    _old("I", "206C(1)", "Tendu leaves", "5", forms=C, **DECLARED),
    _old("J", "206C(1)", "Coal, lignite or iron ore", "1", forms=C, **DECLARED),
    _old("L", "206C(1F)", "Motor vehicle", "1", PER_TXN, "1000000", forms=C),
    *[_old(code, "206C(1F)", short, "1", PER_TXN, "1000000", forms=C) for code, short in (
        ("MA", "Wrist watch"), ("MB", "Art piece: antique, painting, sculpture"), ("MC", "Collectibles: coin, stamp"), ("MD", "Yacht, rowing boat, canoe, helicopter"), ("ME", "Pair of sunglasses"),
        ("MF", "Bag: handbag, purse"), ("MG", "Pair of shoes"), ("MH", "Sportswear and equipment: golf kit, ski-wear"), ("MI", "Home theatre system"), ("MJ", "Horse for racing or polo"))],
    _old("O", "206C(1G)", "Overseas tour package", None, forms=C, payer_condition="5% up to 10 lakh in the year, 20% above it"),
    _old("P", "206C(1G)", "Remittance abroad, from an education loan", None, forms=C, payer_condition="No tax is collected in FY 2025-26"),
    _old("Q", "206C(1G)", "Remittance abroad, other purpose", "20", EXCESS_ONLY, "1000000", forms=C, limit_group="LRS"),
    _old("T", "206C(1G)", "Remittance abroad, education or medical", "5", EXCESS_ONLY, "1000000", forms=C, limit_group="LRS"),
]

PARAMS = [  # parameter, option, from, to, value, unit, description, source
    ("interest_late_deduction", "", LONG_AGO, None, "1", "% a month", "Interest when the tax was deducted late: from the day it was deductible to the day it was deducted", "s.201(1A) / 398(3)"),
    ("interest_late_payment", "", LONG_AGO, None, "1.5", "% a month", "Interest when the tax was paid late: from the day it was deducted to the day it was paid", "s.201(1A) / 398(3)"),
    ("interest_late_deduction", "TCS", LONG_AGO, None, "1", "% a month", "TCS: interest when the tax was collected late", "s.206C(7)"),
    ("interest_late_payment", "TCS", LONG_AGO, OLD_FY25, "1", "% a month", "TCS: interest when the tax was paid late", "s.206C(7)"),
    ("interest_late_payment", "TCS", FY26, None, "1.5", "% a month", "TCS: interest when the tax was paid late", "s.206C(7), as amended from 01-04-2025"),
    ("interest_round_tax_to", "", LONG_AGO, None, "100", "rupees", "The tax is rounded down to this before interest is worked out", "Rule 119A"),
    ("interest_by_calendar_month", "", LONG_AGO, None, "1", "1 yes, 0 no", "Which interest is asked for: 1 counts every calendar month that is touched, as the department does; 0 counts from date to date", "Practice of the department"),
    ("late_fee_per_day", "", d(2012, 7, 1), None, "200", "rupees a day", "Fee for each day a statement is late, never more than the tax in it", "s.234E / 427"),
    ("no_pan_rate", "", LONG_AGO, None, "20", "%", "Without a valid PAN the tax is at least this, if the rule has no rate of its own for it", "s.206AA / 397(2)"),
    ("no_pan_rate_tcs", "", LONG_AGO, None, "5", "%", "TCS without a valid PAN: at least this, and at least twice the rate", "s.206CC / 397(2)"),
    ("no_pan_times_tcs", "", LONG_AGO, None, "2", "times", "TCS without a valid PAN: so many times the rate", "s.206CC / 397(2)"),
    ("no_pan_most_tcs", "", LONG_AGO, None, "20", "%", "TCS without a valid PAN: never more than this", "s.206CC / 397(2)"),
    ("non_filer_rate", "", d(2021, 7, 1), d(2025, 3, 31), "5", "%", "Payee who has not filed returns: at least this", "s.206AB, omitted from 01-04-2025"),
    ("non_filer_times", "", d(2021, 7, 1), d(2025, 3, 31), "2", "times", "Payee who has not filed returns: so many times the rate", "s.206AB, omitted from 01-04-2025"),
    ("codes_per_challan", "", LONG_AGO, OLD_END, "1", "codes", "How many sections one challan can have", "ITNS 281"),
    ("codes_per_challan", "", NEW, None, "20", "codes", "How many payment codes one challan can have", "ITNS 281N"),
    ("correction_years", "", LONG_AGO, None, "2", "years", "How long a statement can be corrected: from the end of the year in which it was due", "s.200(3) / 397"),
    ("salary_no_pan_rate", "", LONG_AGO, None, "20", "%", "Salary without a PAN: the tax is at least this", "s.206AA / 397(2)"),
    ("tax_unit", "", LONG_AGO, None, "1", "rupee", "The tax of one deduction is rounded to this", "s.288B"),
    ("shortfall_ignored", "", LONG_AGO, None, "1", "rupee", "A shortfall up to this is not reported", "Setting of the check before filing"),
    ("bsr_digits", "", LONG_AGO, None, "7", "digits", "Length of a BSR code", "Official file format"),
    ("serial_digits", "", LONG_AGO, None, "5", "digits", "Longest serial number of a challan", "Official file format"),
    ("challan_valid_days", "", LONG_AGO, None, "15", "days", "How long a challan that was made at the portal can be paid", "Printed on the challan of the portal"),
    ("balance_warn", "", LONG_AGO, None, "1000", "rupees", "A balance of a challan above this is pointed out", "Setting of the check before filing"),
    ("remind_status_after", "", LONG_AGO, None, "2", "days", "After filing: when to look whether the return was accepted", "Setting"),
    *[("pan_form_payees", p, LONG_AGO, OLD_END, "1", "payees", "By PAN: how many payees one form can have", "Forms 26QB, 26QC and 26QD") for p in (PROPERTY, RENT, CONTRACT)],
    ("pan_form_one_kind", "", NEW, None, "1", "yes or no", "By PAN: companies and others cannot stand in one form", "User manual of Form 141"),
    ("remind_request_after", "", LONG_AGO, None, "1", "day", "After a request at TRACES: when to look whether the file is ready", "Setting"),
    *[(f"remind_before_{what}", str(i), LONG_AGO, None, days, "days", f"Reminder {i}, before the last day for {name}. 0: none", "Setting")
      for what, name, all_days in (("deposit", "the deposit of the tax", ("5", "1")), ("statement", "the return", ("15", "7", "1")), ("certificate", "the certificates", ("7", "1"))) for i, days in enumerate(all_days, 1)],
    ("cess_rate", "", LONG_AGO, None, "4", "%", "Health and education cess, on the tax with the surcharge", "Finance Act"),
    ("usual_minor_head", "", LONG_AGO, None, "200", "code", "Type of payment when the deductor pays the tax of a month", "Challan ITNS 281"),
    ("demand_minor_head", "", LONG_AGO, None, "400", "code", "Type of payment when the department has raised a demand", "Challan ITNS 281"),
    ("proof_pairs", "", LONG_AGO, None, "3", "pairs", "How many PANs with their amounts TRACES asks for as a proof", "TRACES"),
    ("demand_unit", "", LONG_AGO, None, "10", "rupees", "What is payable on a demand is rounded to the nearest of this", "s.288B"),
]

DUES = [  # what, purpose, quarter, month, months later, day, days later, after, from, to, group, description, source
    ("DEPOSIT", "", 0, 0, 1, 7, 0, "", LONG_AGO, None, "", "7th of the next month", "Rule 30"),
    ("DEPOSIT", "", 0, 3, 1, 30, 0, "", LONG_AGO, None, "", "For March: 30 April", "Rule 30"),
    ("DEPOSIT", TCS, 0, 0, 1, 7, 0, "", LONG_AGO, None, "", "TCS: 7th of the next month, for March too", "Rule 37CA"),
    ("DEPOSIT", TCS, 0, 3, 1, 7, 0, "", LONG_AGO, None, "", "TCS of March: 7 April", "Rule 37CA"),
    *[("STATEMENT", p, q, 0, later, 31, 0, "", LONG_AGO, None, "", f"Q{q}: {text}", "Rule 31A") for p in (SALARY, RESIDENT, NON_RESIDENT)
      for q, later, text in ((1, 1, "31 July"), (2, 1, "31 October"), (3, 1, "31 January"), (4, 2, "31 May"))],
    *[("STATEMENT", TCS, q, 0, later, 15, 0, "", LONG_AGO, OLD_END, "", f"Q{q}: {text}", "Rule 31AA") for q, later, text in ((1, 1, "15 July"), (2, 1, "15 October"), (3, 1, "15 January"), (4, 2, "15 May"))],
    *[("STATEMENT", TCS, q, 0, later, 31, 0, "", NEW, None, "", f"Q{q}: {text}", "Income-tax Rules for the 2025 Act") for q, later, text in ((1, 1, "31 July"), (2, 1, "31 October"), (3, 1, "31 January"), (4, 2, "31 May"))],
    *[("DEPOSIT", p, 0, 0, 0, 0, 30, "", LONG_AGO, None, "", "Paid with the form: 30 days from the end of the month of deduction", "Rule 30(2A)") for p in (RENT, PROPERTY, CONTRACT, VDA, PROPERTY_NR)],
    *[("STATEMENT", p, 0, 0, 0, 0, 30, "", LONG_AGO, None, "", "30 days from the end of the month of deduction", "Rule 31A(4A)") for p in (RENT, PROPERTY, CONTRACT, VDA, PROPERTY_NR)],
    ("CERTIFICATE", SALARY, 4, 0, 3, 15, 0, "", LONG_AGO, None, "", "15 June", "Rule 31"),
    *[("CERTIFICATE", p, 0, 0, 0, 0, 15, "STATEMENT", LONG_AGO, None, "", "15 days after the statement is due", "Rule 31") for p in (RESIDENT, NON_RESIDENT, TCS, RENT, PROPERTY, CONTRACT, VDA, PROPERTY_NR)],
]

# The old official lists do not say which nature of remittance goes with which section. For winnings there is only one that can: other income.
# (Winman let a dividend pass with 194B.)
REMITTANCE_OF = {(OLD_LAW, NON_RESIDENT): {code: ["99"] for code in ("94B", "4BP", "9BA", "4AP", "4BB")}}

# The usual steps of a quarter, from the preparer to the reviewer. A firm can change them. Place, name, by whom, counted from which last day,
# days before it (below zero: after it), and what CA Mitra sees by itself.
STEPS = [
    (1, "Get the payments of the quarter from the client and enter them", "PREPARER", "STATEMENT", 21, "ENTERED"),
    (2, "See that every tax is deposited and linked to its challan", "PREPARER", "STATEMENT", 14, "DEPOSITED"),
    (3, "Check the challans and the PANs", "PREPARER", "STATEMENT", 12, "CHECKED"),
    (4, "Correct what the check before filing shows, and hand over for review", "PREPARER", "STATEMENT", 10, "REVIEW"),
    (5, "Review and approve the return", "REVIEWER", "STATEMENT", 7, "READY"),
    (6, "File the return and save the receipt", "REVIEWER", "STATEMENT", 3, "FILED"),
    (7, "See whether it was processed, and look at the defaults", "PREPARER", "STATEMENT", -10, "PROCESSED"),
    (8, "Get the certificates and give them out", "PREPARER", "CERTIFICATE", 2, "CERTIFIED"),
]

RIGHTS = {
    "preparer": ("VIEW", "PREPARE", "PAN"),
    "reviewer": ("VIEW", "PREPARE", "REVIEW", "FILE", "RATES", "PAN", "PASSWORDS", "SEND"),
    "partner": ("VIEW", "PREPARE", "REVIEW", "FILE", "RATES", "PAN", "PASSWORDS", "SEND"),
}
