"""
GST figures, states, forms and due dates as rows. The only file of the GST code with rates, limits and dates in it.

A row holds from its date until a later row of the same parameter. To enter a change, add a row; do not alter an old one:
returns of earlier periods are still made under it. "CA" in a reference: not read in the notification itself, to be
confirmed by the CA (README, GST).
"""
import datetime as dt

START = dt.date(2017, 7, 1)
D = dt.date

# parameter, option, valid_from, valid_to, value, unit, description, law
PARAMS = [
    # Rates of tax. 12% and 28% stay in the list after the reform of September 2025: some goods kept them, and credit
    # notes and amendments need them
    *[("gst_rate", r, START, None, r, "percent", d, law) for r, d, law in [
        ("0", "Nil", ""), ("0.1", "Supply to a merchant exporter", "CA: first day"), ("0.25", "Rough precious stones", ""), ("1", "Affordable housing", "CA: first day"),
        ("1.5", "Cut diamonds, job work on them", "CA: first day"), ("3", "Gold, silver, jewellery", ""), ("5", "", ""), ("6", "Bricks without credit", "CA: first day"),
        ("7.5", "Works on housing", "CA: first day"), ("12", "", "Most goods left it on 22-09-2025"), ("18", "", ""), ("28", "", "Most goods left it on 22-09-2025, tobacco and pan masala on 01-02-2026 (Notification 19/2025-CT(Rate))")]],
    ("gst_rate", "40", D(2025, 9, 22), None, "40", "percent", "Luxury and sin goods", "Notification 9/2025-CT(Rate)"),
    # still there to be picked, with a warning: which goods keep them is for the CA to confirm
    *[("gst_rate_limited", r, D(2025, 9, 22), None, r, "percent", "Kept for a few notified items only", "Notification 9/2025-CT(Rate). CA to confirm the list") for r in ("12", "28")],
    ("composition_rate", "EXEMPT", START, None, "0", "percent", "Exempt supplies only", "s.10"),
    ("composition_rate", "TRADER", START, None, "1", "percent", "Manufacturer or trader", "s.10(1), rule 7"),
    ("composition_rate", "FOOD", START, None, "5", "percent", "Food and drink, 6(b) of Schedule II", "s.10(1), rule 7"),
    ("composition_rate", "SERVICES", D(2019, 4, 1), None, "6", "percent", "Supplier u/s 10(2A)", "s.10(2A), rule 7"),
    ("composition_service_percent", "", D(2019, 2, 1), None, "10", "percent", "Services a composition taxpayer may supply, of last year's turnover in the state", "s.10(1), second proviso"),
    ("composition_service_floor", "", D(2019, 2, 1), None, "500000", "rupees", "The same, if that is more", "s.10(1), second proviso"),
    ("b2cl_threshold", "", START, None, "250000", "rupees", "Inter-state invoice to a consumer above this is reported by itself (B2C Large)", "Rule 59(4)"),
    ("b2cl_threshold", "", D(2024, 8, 1), None, "100000", "rupees", "Inter-state invoice to a consumer above this is reported by itself (B2C Large)", "Notification 12/2024-CT. CA: the portal changed later"),
    ("interest_late_tax", "", START, None, "18", "percent", "Interest a year on tax paid late with GSTR-3B", "s.50(1)"),
    ("qrmp_fixed_sum", "QUARTER", D(2021, 1, 1), None, "35", "percent", "Fixed sum of PMT-06: of the tax paid in cash for the last quarter", "Rule 61(3), Circular 143/13/2020"),
    ("qrmp_fixed_sum", "MONTH", D(2021, 1, 1), None, "100", "percent", "Fixed sum of PMT-06 where the last return was monthly: of the tax paid in cash for the last month", "Rule 61(3), Circular 143/13/2020. CA"),
    ("qrmp_turnover_limit", "", D(2021, 1, 1), None, "50000000", "rupees", "Aggregate turnover up to which QRMP can be chosen", "Notification 84/2020-CT"),
    ("hsn_turnover_limit", "", D(2021, 4, 1), None, "50000000", "rupees", "Aggregate turnover above which HSN codes have more digits", "Notification 78/2020-CT"),
    ("hsn_digits", "ABOVE", D(2021, 4, 1), None, "6", "number", "Digits of HSN above the turnover limit", "Notification 78/2020-CT"),
    ("hsn_digits", "UPTO", D(2021, 4, 1), None, "4", "number", "Digits of HSN up to the turnover limit", "Notification 78/2020-CT"),
    *[("gstr9_turnover_limit", "", day, None, "20000000", "rupees", "Aggregate turnover above which GSTR-9 has to be filed", "s.44 and yearly notifications (47/2019 to 15/2025). CA") for day in (D(2017, 4, 1), D(2021, 4, 1))],
    ("gstr9c_turnover_limit", "", D(2017, 4, 1), None, "20000000", "rupees", "Aggregate turnover above which GSTR-9C has to be filed", "s.35(5), rule 80(3)"),
    ("gstr9c_turnover_limit", "", D(2018, 4, 1), None, "50000000", "rupees", "Aggregate turnover above which GSTR-9C has to be filed", "Rule 80(3), Notification 16/2020-CT"),
    ("gstr9c_turnover_limit", "", D(2021, 4, 1), None, "50000000", "rupees", "Aggregate turnover above which GSTR-9C has to be filed", "Rule 80(3)"),
    ("hsn_by_customer", "", D(2025, 5, 1), None, "1", "number", "The HSN summary is split into registered customers and the others", "GSTN advisory of 1 May 2025, phase III"),
    ("documents_needed", "", D(2025, 5, 1), None, "1", "number", "The table of documents issued has to be filled", "GSTN advisory of 1 May 2025"),
    ("operator_table", "", D(2024, 1, 1), None, "1", "number", "GSTR-1 has a table for supplies through e-commerce operators (14, 14A)", "Notification 26/2022-CT; on the portal from the return for January 2024"),
    ("sales_fill_summary", "", D(2026, 4, 1), None, "1", "number", "GSTR-3B takes its sales from GSTR-1, GSTR-1A and IFF by itself, without being asked", "Brief of 27-12-2026 (Stage 6G, B5)"),
    ("negative_liability", "", D(2024, 9, 1), None, "1", "number", "Tax of GSTR-3B that comes out below zero is kept and taken off the tax of the next returns", "GST portal, Negative Liability Statement. CA"),
    ("reclaim_ledger", "", D(2023, 8, 1), None, "1", "number", "ITC reclaimed in 4(D)(1) of GSTR-3B is held against the Electronic Credit Reversal and Re-claimed Statement", "GSTN advisory of 29-12-2025: there since August 2023; the portal is to refuse it 'shortly', no day named. CA"),
    ("rcm_ledger", "", D(2024, 8, 1), None, "1", "number", "ITC with reverse charge in 4(A)(2) and 4(A)(3) of GSTR-3B is held against the RCM Liability/ITC Statement", "GSTN advisory of 29-12-2025: there since August 2024; the portal is to refuse it 'shortly', no day named. CA"),
    ("late_filing_bar_years", "", D(2023, 10, 1), None, "3", "number", "Years after its due date in which GSTR-3B can still be filed. It counts from the day of filing", "s.39(11), Finance Act 2023, Notification 28/2023-CT; on the portal since 01-12-2025 (advisory of 29-10-2025). CA"),
    ("liability_breakup", "", D(2026, 2, 1), None, "1", "number", "The tab 'Tax Liability Breakup' on the portal has to be opened and saved before GSTR-3B is filed", "GSTN advisory of 16-03-2026. CA"),
    ("ims", "", D(2024, 10, 1), None, "1", "number", "Documents of suppliers are accepted, rejected or kept pending in the Invoice Management System before GSTR-2B is made", "GSTN advisory of 14-10-2024. CA"),
    ("ims_draft_day", "", D(2024, 10, 1), None, "14", "number", "Day of the next month on which the portal makes the draft of GSTR-2B", "GST portal, FAQ on the IMS dashboard. CA"),
    ("ims_note_pending_periods", "", D(2024, 10, 1), None, "0", "number", "For how many tax periods a credit note can be left pending in IMS", "GST portal, FAQ on the IMS dashboard. CA"),
    ("ims_note_pending_periods", "", D(2025, 10, 1), None, "1", "number", "For how many tax periods a credit note can be left pending in IMS", "GSTN advisories of 15-10-2025 and January 2026. CA"),
    ("ims_reduction", "", D(2025, 10, 1), None, "1", "number", "Whoever accepts a credit note in IMS says how much input credit is given back for it", "GSTN advisory of 15-10-2025. CA"),
    ("ims_bill_of_entry", "", D(2025, 10, 1), None, "1", "number", "Bills of entry are in IMS too. They can be accepted or left pending, not rejected", "GSTN advisory on import of goods in IMS. CA"),
    ("itc04_due_day", "", D(2021, 10, 1), None, "25", "number", "Day of the month after the half-year or year on which ITC-04 is due", "Rule 45(3), Notification 35/2021-CT. CA"),
    ("itc04_half_year_above", "", D(2021, 10, 1), None, "50000000", "rupees", "ITC-04 is for each half-year above this turnover of the year before, otherwise for the year", "Rule 45(3), Notification 35/2021-CT. CA"),
    ("itc01_days", "", START, None, "30", "number", "Days for ITC-01, from the day on which somebody became eligible for the credit", "Rule 40(1)(b). CA"),
    ("gstr10_months", "", START, None, "3", "number", "Months for GSTR-10, from the cancellation or its order, whichever is later", "S.45, rule 81. CA"),
    ("notice_reply_days", "DRC01B", D(2022, 12, 26), None, "7", "number", "Days to pay or explain a difference between GSTR-1 and GSTR-3B", "Rule 88C, Notification 26/2022-CT. CA"),
    ("notice_reply_days", "DRC01C", D(2023, 8, 4), None, "7", "number", "Days to pay or explain credit in GSTR-3B above GSTR-2B", "Rule 88D, Notification 38/2023-CT. CA"),
    ("advances_not_in_3_2", "", D(2025, 10, 1), None, "1", "number", "Advances are left out of the inter-state details of GSTR-3B", "GST portal, FAQ on GSTR-3B"),
    ("no_interest_on_ledger_cash", "", D(2024, 7, 10), None, "1", "number", "No interest on tax for which the money was in the cash ledger since the due date", "Rule 88B(1), proviso, Notification 12/2024-CT"),
    ("days_in_year", "INTEREST", START, None, "365", "number", "Days by which a year's interest is divided", "Rule 88B. CA: leap years"),
    ("next_year_months", "", D(2017, 4, 1), None, "12", "number", "Months of the next year whose returns can still carry supplies of this year (April 2018 to March 2019)", "GSTR-9, Part V. CA"),
    ("next_year_months", "", D(2018, 4, 1), None, "6", "number", "Months of the next year whose returns can still carry supplies of this year (April to September)", "GSTR-9, Part V, Notification 56/2019-CT. CA: FY 2019-20 and 2020-21"),
    ("next_year_filed_months", "", D(2021, 4, 1), None, "8", "number", "Those returns count if they were filed by the end of this month after the year (November)", "s.16(4), s.34(2), s.37(3), GSTR-9, Part V"),
    ("next_year_months", "", D(2021, 4, 1), None, "7", "number", "Months of the next year whose returns can still carry supplies of this year (April to October)", "GSTR-9, tables 10, 11 and 14"),
    ("wait_minutes", "DOWNLOAD", START, None, "20", "number", "How long the portal says a file takes", "Portal message"),
    ("wait_minutes", "UPLOAD", START, None, "15", "number", "How long the portal says checking an upload takes", "Portal message"),
    ("wait_minutes", "RETRY", START, None, "5", "number", "When to ask again after the portal could not be reached", "Own choice"),
    ("recon_tolerance", "", START, None, "1", "rupees", "GSTR-2B against the books: tax difference that is ignored, where no setting says otherwise", "Own choice"),
    ("wait_minutes", "ERROR_REPORT", START, None, "20", "number", "How long the portal says an error report takes", "Portal message"),
]

# Units of quantity (UQC)
UNITS = [
    ("BAG", "Bags"), ("BAL", "Bale"), ("BDL", "Bundles"), ("BKL", "Buckles"), ("BOU", "Billion of units"), ("BOX", "Box"), ("BTL", "Bottles"), ("BUN", "Bunches"), ("CAN", "Cans"), ("CBM", "Cubic metres"),
    ("CCM", "Cubic centimetres"), ("CMS", "Centimetres"), ("CTN", "Cartons"), ("DOZ", "Dozens"), ("DRM", "Drums"), ("GGK", "Great gross"), ("GMS", "Grammes"), ("GRS", "Gross"), ("GYD", "Gross yards"),
    ("KGS", "Kilograms"), ("KLR", "Kilolitre"), ("KME", "Kilometre"), ("LTR", "Litres"), ("MLT", "Millilitre"), ("MTR", "Metres"), ("MTS", "Metric ton"), ("NOS", "Numbers"), ("OTH", "Others"), ("PAC", "Packs"),
    ("PCS", "Pieces"), ("PRS", "Pairs"), ("QTL", "Quintal"), ("ROL", "Rolls"), ("SET", "Sets"), ("SQF", "Square feet"), ("SQM", "Square metres"), ("SQY", "Square yards"), ("TBS", "Tablets"), ("TGM", "Ten gross"),
    ("THD", "Thousands"), ("TON", "Tonnes"), ("TUB", "Tubes"), ("UGS", "US gallons"), ("UNT", "Units"), ("YDS", "Yards"),
]

# code, name, group of the quarterly GSTR-3B (X: 22nd, Y: 24th)
STATES = [
    ("01", "Jammu and Kashmir", "Y"), ("02", "Himachal Pradesh", "Y"), ("03", "Punjab", "Y"), ("04", "Chandigarh", "Y"), ("05", "Uttarakhand", "Y"), ("06", "Haryana", "Y"),
    ("07", "Delhi", "Y"), ("08", "Rajasthan", "Y"), ("09", "Uttar Pradesh", "Y"), ("10", "Bihar", "Y"), ("11", "Sikkim", "Y"), ("12", "Arunachal Pradesh", "Y"), ("13", "Nagaland", "Y"),
    ("14", "Manipur", "Y"), ("15", "Mizoram", "Y"), ("16", "Tripura", "Y"), ("17", "Meghalaya", "Y"), ("18", "Assam", "Y"), ("19", "West Bengal", "Y"), ("20", "Jharkhand", "Y"),
    ("21", "Odisha", "Y"), ("22", "Chhattisgarh", "X"), ("23", "Madhya Pradesh", "X"), ("24", "Gujarat", "X"), ("27", "Maharashtra", "X"), ("29", "Karnataka", "X"), ("30", "Goa", "X"),
    ("31", "Lakshadweep", "X"), ("32", "Kerala", "X"), ("33", "Tamil Nadu", "X"), ("34", "Puducherry", "X"), ("35", "Andaman and Nicobar Islands", "X"), ("36", "Telangana", "X"),
    ("37", "Andhra Pradesh", "X"), ("97", "Other Territory", ""), ("99", "Centre Jurisdiction", ""),
]
# code, name, from, to, group, whether a GSTIN can begin with it
STATES_BY_DATE = [
    ("25", "Daman and Diu", START, D(2020, 7, 31), "X", True),
    ("26", "Dadra and Nagar Haveli", START, D(2020, 7, 31), "X", True),
    ("26", "Dadra and Nagar Haveli and Daman and Diu", D(2020, 8, 1), None, "X", True),
    ("38", "Ladakh", D(2020, 1, 1), None, "Y", True),
    ("96", "Outside India", START, None, "", False),
]

QRMP_FROM = D(2021, 1, 1)
NEW_CMP = D(2019, 4, 1)
YEARS_FROM = D(2021, 4, 1)
FORM_RULES = [dict(zip(("form", "kind", "tax_payer_type", "scheme", "period_type", "month_in_quarter", "due_group", "due_months_after", "due_day", "optional", "needed_above", "valid_from", "law_reference"), r)) for r in [
    ("GSTR1", "RETURN", "REGULAR", "MONTHLY", "MONTH", None, "", 1, 11, False, "", QRMP_FROM, "Notification 83/2020-CT"),
    ("GSTR1A", "RETURN", "REGULAR", "MONTHLY", "MONTH", None, "", 1, 20, True, "", D(2024, 7, 1), "Notification 12/2024-CT: until GSTR-3B is filed"),
    ("GSTR3B", "RETURN", "REGULAR", "MONTHLY", "MONTH", None, "", 1, 20, False, "", QRMP_FROM, "Rule 61(1)"),
    ("IFF", "RETURN", "REGULAR", "QRMP", "MONTH", 1, "", 1, 13, True, "", QRMP_FROM, "Rule 59(2)"),
    ("IFF", "RETURN", "REGULAR", "QRMP", "MONTH", 2, "", 1, 13, True, "", QRMP_FROM, "Rule 59(2)"),
    ("PMT06", "PAYMENT", "REGULAR", "QRMP", "MONTH", 1, "", 1, 25, False, "", QRMP_FROM, "Rule 61(3)"),
    ("PMT06", "PAYMENT", "REGULAR", "QRMP", "MONTH", 2, "", 1, 25, False, "", QRMP_FROM, "Rule 61(3)"),
    ("GSTR1", "RETURN", "REGULAR", "QRMP", "QUARTER", None, "", 1, 13, False, "", QRMP_FROM, "Notification 83/2020-CT"),
    ("GSTR1A", "RETURN", "REGULAR", "QRMP", "QUARTER", None, "X", 1, 22, True, "", D(2024, 7, 1), "Notification 12/2024-CT: until GSTR-3B is filed"),
    ("GSTR1A", "RETURN", "REGULAR", "QRMP", "QUARTER", None, "Y", 1, 24, True, "", D(2024, 7, 1), "Notification 12/2024-CT: until GSTR-3B is filed"),
    ("GSTR3B", "RETURN", "REGULAR", "QRMP", "QUARTER", None, "X", 1, 22, False, "", QRMP_FROM, "Rule 61(1)"),
    ("GSTR3B", "RETURN", "REGULAR", "QRMP", "QUARTER", None, "Y", 1, 24, False, "", QRMP_FROM, "Rule 61(1)"),
    ("GSTR2A", "STATEMENT", "REGULAR", "", "MONTH", None, "", None, None, False, "", START, "Rule 60(1)"),
    ("GSTR2B", "STATEMENT", "REGULAR", "MONTHLY", "MONTH", None, "", None, None, False, "", QRMP_FROM, "Rule 60(7)"),
    ("GSTR2B", "STATEMENT", "REGULAR", "QRMP", "QUARTER", None, "", None, None, False, "", QRMP_FROM, "Rule 60(7)"),
    *[("GSTR9", "RETURN", "REGULAR", "", "YEAR", None, "", 9, 31, False, "gstr9_turnover_limit", day, "s.44, rule 80(1). For years before 2021-22 the due date was moved more than once") for day in (D(2017, 4, 1), YEARS_FROM)],
    *[("GSTR9C", "RETURN", "REGULAR", "", "YEAR", None, "", 9, 31, False, "gstr9c_turnover_limit", day, "s.44, rule 80(3). For years before 2021-22 the due date was moved more than once") for day in (D(2017, 4, 1), YEARS_FROM)],
    ("CMP08", "RETURN", "COMPOSITION", "", "QUARTER", None, "", 1, 18, False, "", NEW_CMP, "Rule 62(1)"),
    ("GSTR4", "RETURN", "COMPOSITION", "", "YEAR", None, "", 1, 30, False, "", NEW_CMP, "Rule 62(1)"),
    ("GSTR4", "RETURN", "COMPOSITION", "", "YEAR", None, "", 3, 30, False, "", D(2024, 4, 1), "Rule 62(1), Notification 12/2024-CT"),
    ("GSTR4A", "STATEMENT", "COMPOSITION", "", "QUARTER", None, "", None, None, False, "", NEW_CMP, "Rule 60(4)"),
]]

# form, beginning of the cell's key, from, why
CELL_RULES = [
    ("GSTR3B", "3.1", D(2025, 7, 1), "From July 2025 the portal does not let the tax on sales be changed in GSTR-3B: it takes it from GSTR-1 and GSTR-1A. A sale that is wrong is corrected in GSTR-1A."),
    ("GSTR3B", "3.2", D(2025, 11, 1), "From November 2025 the portal does not let table 3.2 be changed: it takes it from GSTR-1 and GSTR-1A. A sale that is wrong is corrected in GSTR-1A."),
]

# code, rank, note
TRANSPORTS = [
    ("GSP", 1, "The supported way: a one-time password from the taxpayer opens a session, and no captcha is needed for each file."),
    ("HIDDEN", 2, "For clients without a GST Suvidha Provider. A person types the captcha of each sign-in."),
    ("BUNDLED_BROWSER", 3, "Not built."),
    ("USER_BROWSER", 4, "Not built."),
    ("BY_HAND", 5, "Needs no connection. The file for the portal is made here, you upload it on the portal, and enter here what the portal answered."),
]
ASK_PROVIDER = "Ask your GST Suvidha Provider whether its contract covers this form."
FORM_TRANSPORTS = [
    *[(form, "GSP", True, ASK_PROVIDER) for form in ("GSTR1", "GSTR1A", "IFF", "GSTR3B", "GSTR9", "GSTR9C", "CMP08", "GSTR4", "GSTR2A", "GSTR2B", "GSTR4A")],
    *[(form, "HIDDEN", True, "") for form in ("GSTR1", "GSTR1A", "IFF", "GSTR3B", "GSTR9", "CMP08", "GSTR4", "GSTR2A", "GSTR2B", "GSTR4A")],
    ("GSTR9C", "HIDDEN", False, "Not known to work this way."),
    *[(form, way, False, "Not built.") for way in ("BUNDLED_BROWSER", "USER_BROWSER") for form in ("GSTR1", "GSTR1A", "IFF", "GSTR3B", "GSTR9", "GSTR9C", "CMP08", "GSTR4", "GSTR2A", "GSTR2B", "GSTR4A")],
    *[(form, "BY_HAND", True, "") for form in ("GSTR1", "GSTR1A", "IFF", "GSTR3B", "GSTR9", "GSTR9C")],
    *[(form, "BY_HAND", False, "Filed on the portal and recorded here as filed.") for form in ("CMP08", "GSTR4", "GSTR2A", "GSTR2B", "GSTR4A")],
]

# After which step a form cannot be changed any more, and what the portal says there. form, from, step, the words (one
# sentence to a line), whether an upload replaces what the portal has saved, where it is from
SET_OFF_WORDS = ("Once the Set-off Liability is done, modification of the return is not allowed.\n"
                 "Relevant amounts will be deducted from Electronic Cash ledger ... Once these entries are made, these can NOT be reversed.")
FILED_WORDS = "Once it is filed, nothing in it can be changed. A mistake is corrected in GSTR-1A of the same period, or by an amendment in the return of a later period."
CORRECTED_WORDS = "GSTR-1A is filed once for a period. Once it is filed, nothing in it can be changed: what is wrong then is amended in GSTR-1 of a later period."
FILING_RULES = [
    ("GSTR1", START, "FILE", FILED_WORDS, False, "s.37(3) CGST Act; own words, the portal's message was not seen"),
    ("IFF", QRMP_FROM, "FILE", FILED_WORDS, False, "Rule 59(2) CGST Rules; own words, the portal's message was not seen"),
    ("GSTR1A", D(2024, 7, 1), "FILE", CORRECTED_WORDS, False, "Proviso to s.37(3), Notification 12/2024-CT; own words, the portal's message was not seen"),
    ("GSTR3B", START, "SET_OFF", SET_OFF_WORDS, True, "Portal message at 'Offset liability'"),
    ("GSTR9", START, "SET_OFF", SET_OFF_WORDS, True, "Portal message; GSTR-9 is not revised (s.44)"),
    ("GSTR9C", START, "ALWAYS", "GSTR-9C cannot be amended or revised once it is filed.", True, "Portal message"),
]


# ================================================================ the annual forms, year by year
#
# A row holds for the financial years from .. to (None: until further notice). When a notification changes a form, end the
# old row and add the new one: the return of an earlier year stays as its form was. The same code shows every year.

def _span(first: int, last: int | None) -> tuple:
    return D(first, 4, 1), D(last + 1, 3, 31) if last else None


ALWAYS = [(2017, None, False)]
OPTIONAL = [(2017, None, True)]
SINCE_2023, SINCE_2024 = [(2023, None, False)], [(2024, None, False)]
N12_24, N13_25 = "Notification 12/2024-CT", "Notification 13/2025-CT"

_AUDITOR = [["name", "Name of the auditor"], ["membership_no", "Membership number"], ["firm_name", "Name of the firm"], ["firm_reg_no", "Firm registration number"], ["firm_pan", "PAN of the firm"], ["pan", "PAN of the person signing (PAN in DSC)"]]
_TAXPAYER = [["name", "Name of the authorised signatory"], ["designation", "Designation / status"], ["place", "Place"]]
_PAPERS = [{"code": "BALANCE", "label": "Balance sheet", "files": 2, "mb": 5}, {"code": "PROFIT", "label": "Profit & loss statement / Income & expenditure statement", "files": 2, "mb": 5}]
# form, first year, last year, who certifies, particulars of the auditor, of the taxpayer, documents, law
FORM_YEARS = [
    ("GSTR9", 2017, None, "", [], [], [], "s.44"),
    ("GSTR9C", 2017, 2019, "Certified by a chartered accountant or cost accountant, who signs the file with their own certificate. The taxpayer then files it with another.", _AUDITOR, _TAXPAYER, _PAPERS, "s.35(5), rule 80(3), Part B of the form until FY 2019-20"),
    ("GSTR9C", 2020, None, "Self-certified: the taxpayer signs and files it. No auditor signs.", [], _TAXPAYER, _PAPERS, "s.44 as amended by the Finance Act 2021, Notifications 29/2021-CT and 30/2021-CT"),
]

V, H = "value", "igst,cgst,sgst,cess"
VH, IC = f"{V},{H}", "value,igst,cess"
CORE = [("B2C", "4A", "B2C - sales to unregistered persons", VH), ("B2B", "4B", "B2B - sales to registered persons", VH), ("EXP", "4C", "Exports with tax payment", IC), ("SEZ", "4D", "Supply to SEZ with tax payment", IC),
        ("DE", "4E", "Deemed Exports", VH), ("ADV", "4F", "Advances", VH), ("RCM", "4G", "Inward supplies with reverse charge", VH), ("ECO", "4G1", "Supplies through E-commerce operator u/s 9(5)", VH)]
_YEAR_NOTES = "* Tax liability will arise, if additional amount is declared.\nValues pertaining to the preceding financial year are not to be declared in items 4, 5, 6 & 7."

# form, key, label, number in the form, kind, [(first year, last year, optional)], notes
FORM_SCHEDULES = [
    *[("GSTR9", key, label, f"{ref}, 5C1, 10, 11, 14" if key == "ECO" else f"{ref}{', 4I-4L' if ref in ('4B', '4C', '4D', '4E') else ''}, 10, 11, 14", "FORM", SINCE_2023 if key == "ECO" else ALWAYS,
       _YEAR_NOTES + {"B2C": "\nEntered after debit notes and amendments are added and credit notes are taken off.", "ADV": "\nOnly advances on which tax was paid and for which no invoice was issued in the year.",
                      "RCM": "\nThe tax you pay yourself on purchases.", "ECO": "\n4G1 is for the operator, who pays the tax. 5C1 is for the supplier who sells through one."}.get(key, "")) for key, ref, label, _ in CORE],
    ("GSTR9", "NON", "Outward supplies - not taxable", "5, 10, 11", "FORM", ALWAYS, _YEAR_NOTES),
    ("GSTR9", "ITC", "ITC", "6, 7, 8, 12, 13", "FORM", ALWAYS, "Values pertaining to the preceding financial year are not to be declared in items 4, 5, 6 & 7."),
    ("GSTR9", "NEXT", "Transactions of the year declared in the returns of {window}", "10, 11, 14", "VIEW", ALWAYS, ""),
    ("GSTR9", "TAX", "Tax payment / set-off", "9, 14, 19", "FORM", ALWAYS, ""),
    ("GSTR9", "DEM", "Demands and Refunds", "15", "FORM", OPTIONAL, ""),
    ("GSTR9", "OTH", "Other supplies: Composition / Deemed supplies / Sent on approval", "16", "FORM", OPTIONAL, ""),
    ("GSTR9", "HSN", "HSN-wise summary of outward supplies", "17", "GRID", [(2017, 2020, True), (2021, None, False)], ""),
    ("GSTR9", "HSNI", "HSN-wise summary of inward supplies", "18", "GRID", OPTIONAL, ""),
    ("GSTR9", "R2A", "GSTR-2A Annual Reconciliation", "", "VIEW", ALWAYS, ""),
    ("GSTR9", "R2B", "GSTR-2B Annual Reconciliation", "", "VIEW", [(2020, None, False)], ""),
    ("GSTR9", "ALL", "The whole form, table by table", "4 to 19", "VIEW", ALWAYS, ""),
    ("GSTR9C", "TURN", "Reconciliation of Total Turnover", "5, 6", "FORM", ALWAYS, "Rows are grouped as additions and deductions. The column 9C Ref. has the letter the form gives each.\nA difference is declared with its reason, for example 'Round off'. It does not have to be zero."),
    ("GSTR9C", "TAXT", "Reconciliation of Taxable Turnover", "7, 8", "FORM", ALWAYS, ""),
    ("GSTR9C", "LIAB", "Reconciliation of Tax liability", "9, 10", "FORM", ALWAYS, "(RC): with reverse charge."),
    ("GSTR9C", "ITCR", "Reconciliation of ITC", "12, 13", "FORM", ALWAYS, ""),
    ("GSTR9C", "EXPN", "Expenditure-wise ITC", "14, 15", "FORM", OPTIONAL, ""),
    ("GSTR9C", "PAY1", "Tax payable due to un-reconciled turnover / tax liability", "11", "FORM", ALWAYS, "What of the differences in tables 5, 7 and 9 is really tax that was not paid."),
    ("GSTR9C", "PAY2", "Tax payable due to un-reconciled ITC", "16", "FORM", ALWAYS, "What of the differences in tables 12 and 14 is really credit that was taken too much."),
    ("GSTR9C", "ADDL", "Audit recommendation: additional Liability due to non-reconciliation", "Part V", "FORM", [(2017, 2019, False)], "What the auditor recommends to be paid."),
    ("GSTR9C", "ADDL", "Additional Liability due to non-reconciliation", "Part V", "FORM", [(2020, None, False)], "What is to be paid after this reconciliation, with DRC-03."),
    ("GSTR9C", "LATE", "Late fee payable and paid", "17", "FORM", SINCE_2024, ""),
    ("GSTR9C", "CERT", "Certification and documents", "Part A and B", "VIEW", ALWAYS, ""),
]


def _core(key: str, ref: str, columns: str) -> list:
    """The shape every taxable schedule of GSTR-9 has: the returns of the year, what is added, what is taken off, what is left."""
    heads = ",".join(c for c in columns.split(",") if c != V)
    years = SINCE_2023 if key == "ECO" else ALWAYS
    notes = [(2017, 2020, True), (2021, None, False)]
    has_notes = ref in ("4B", "4C", "4D", "4E")
    main = "Transactions declared in the returns for the FY" + (", net of notes and amendments" if key == "B2C" else "")
    said = "The operator pays the tax (operator to report)" if key == "ECO" else main
    return [
        (key, ref, ref, said, "", "", columns, years, "", {}),
        *([(key, f"4J@{ref}", "4J", "Debit Notes", "", "PLUS", columns, notes, ref, {}), (key, f"4K@{ref}", "4K", "Amendments (tax increased) - Invoice/Credit Note/Debit Notes", "", "PLUS", columns, notes, ref, {})] if has_notes else []),
        (key, f"T10@{ref}", "10", "Transactions declared in the returns of {window}", "", "PLUS", columns, years, "", {}),
        *([(key, f"4I@{ref}", "4I", "Credit Notes", "", "MINUS", columns, notes, ref, {}), (key, f"4L@{ref}", "4L", "Amendments (tax reduced) - Invoice/Credit Note/Debit Notes", "", "MINUS", columns, notes, ref, {})] if has_notes else []),
        (key, f"T11@{ref}", "11", "Transactions declared in the returns of {window}", "", "MINUS", columns, years, "", {}),
        (key, f"adj@{ref}", ref, "Adjustments required but not included above*", "", "", columns, years, "", {}),
        (key, f"net@{ref}", "", "Net Amount", "", "TOTAL", columns, years, "", {}),
        (key, f"due@{ref}", "", "Tax on Transactions declared in the returns of {window}", "", "TOTAL", heads, years, "", {}),
        (key, f"payable@{ref}", "14", "Tax payable", "", "TOTAL", heads, years, "", {}),
        (key, f"paid@{ref}", "14", "Tax paid", "", "TOTAL", heads, years, "", {}),
        *([("ECO", "5C1", "5C1", "The operator pays the tax (supplier to report)", "Sold through an operator", "", V, years, "", {"law": N12_24})] if key == "ECO" else []),
    ]


_TAKEN, _BACK, _OTHER, _LATER = "ITC taken in the year", "ITC reversed, and not eligible", "Other information on ITC", "ITC of the year in the returns of {window}"
_NOT, _CHANGES, _TURNOVER = "Supplies on which no tax is paid", "Notes, amendments and later returns", "Turnover"
_PAY = "payable,cash,by_cgst,by_sgst,by_igst,by_cess"
_PAY_24 = f"{_PAY},total_paid,difference"
_D15 = "cgst,sgst,igst,cess,interest,penalty,fee"
_FIVE = [(2017, None, True)]
_SPLIT_CG, _SPLIT_IS = [(2017, 2018, True), (2019, None, False)], [(2017, None, True)]
_IN_7H = [(2017, 2023, True), (2024, None, False)]
_NOT_TILL_23 = [(2017, 2023, True), (2024, None, False)]
GSTR9_LINES = [
    *[row for key, ref, _, columns in CORE for row in _core(key, ref, columns)],
    # table 5
    ("NON", "5A", "5A", "Zero rated supply (Export) without payment of tax", _NOT, "", V, ALWAYS, "", {}),
    ("NON", "5B", "5B", "Supply to SEZs without payment of tax", _NOT, "", V, ALWAYS, "", {}),
    ("NON", "5C", "5C", "Supplies on which tax is to be paid by the recipient on reverse charge basis", _NOT, "", V, ALWAYS, "", {}),
    ("NON", "5D", "5D", "Exempted", _NOT, "", V, ALWAYS, "", {}),
    ("NON", "5E", "5E", "Nil Rated", _NOT, "", V, OPTIONAL, "5D", {}),
    ("NON", "5F", "5F", "Non-GST supply (includes 'no supply')", _NOT, "", V, [(2017, 2020, True), (2021, None, False)], "5D", {}),
    ("NON", "adj@NT", "5A-5F", "Adjustments required but not included above*", _NOT, "", V, ALWAYS, "", {}),
    ("NON", "5G", "5G", "Sub-total (A to F above)", _NOT, "TOTAL", V, ALWAYS, "", {}),
    ("NON", "5I", "5I", "Debit Notes", _CHANGES, "PLUS", V, _FIVE, "5A", {}),
    ("NON", "5J", "5J", "Amendments (more)", _CHANGES, "PLUS", V, _FIVE, "5A", {}),
    ("NON", "T10@NT", "10", "Transactions declared in the returns of {window}", _CHANGES, "PLUS", V, ALWAYS, "", {}),
    ("NON", "5H", "5H", "Credit Notes", _CHANGES, "MINUS", V, _FIVE, "5A", {}),
    ("NON", "5K", "5K", "Amendments (less)", _CHANGES, "MINUS", V, _FIVE, "5A", {}),
    ("NON", "T11@NT", "11", "Transactions declared in the returns of {window}", _CHANGES, "MINUS", V, ALWAYS, "", {}),
    ("NON", "5M", "5M", "Turnover on which tax is not to be paid", _TURNOVER, "TOTAL", V, ALWAYS, "", {}),
    ("NON", "5N", "5N", "Total Turnover (including advances), without tables 10 and 11", _TURNOVER, "TOTAL", V, ALWAYS, "", {}),
    # tables 6, 7, 8, 12, 13
    ("ITC", "6A", "6A", "Total ITC availed through GSTR-3B (table 4A)", _TAKEN, "", H, ALWAYS, "", {}),
    ("ITC", "6A1", "6A1", "Of it, ITC of the preceding financial year (other than reclaimed under rules 37 and 37A)", _TAKEN, "MINUS", H, SINCE_2024, "", {"law": N13_25}),
    ("ITC", "6A2", "6A2", "Net ITC of the financial year (A - A1)", _TAKEN, "TOTAL", H, SINCE_2024, "", {"law": N13_25}),
    ("ITC", "6B_ip", "6B", "Inward supplies (other than imports and reverse charge): Inputs", _TAKEN, "PLUS", H, ALWAYS, "", {}),
    ("ITC", "6B_cg", "6B", "The same: Capital goods", _TAKEN, "PLUS", H, _SPLIT_CG, "6B_ip", {}),
    ("ITC", "6B_is", "6B", "The same: Input services", _TAKEN, "PLUS", H, _SPLIT_IS, "6B_ip", {}),
    ("ITC", "6C_ip", "6C", "From unregistered persons with reverse charge: Inputs", _TAKEN, "PLUS", H, OPTIONAL, "6D_ip", {}),
    ("ITC", "6C_cg", "6C", "The same: Capital goods", _TAKEN, "PLUS", H, OPTIONAL, "6D_cg", {}),
    ("ITC", "6C_is", "6C", "The same: Input services", _TAKEN, "PLUS", H, OPTIONAL, "6D_is", {}),
    ("ITC", "6D_ip", "6D", "From registered persons with reverse charge: Inputs", _TAKEN, "PLUS", H, ALWAYS, "", {}),
    ("ITC", "6D_cg", "6D", "The same: Capital goods", _TAKEN, "PLUS", H, _SPLIT_CG, "6D_ip", {}),
    ("ITC", "6D_is", "6D", "The same: Input services", _TAKEN, "PLUS", H, _SPLIT_IS, "6D_ip", {}),
    ("ITC", "6E_ip", "6E", "Import of goods (including from SEZs): Inputs", _TAKEN, "PLUS", "igst,cess", ALWAYS, "", {}),
    ("ITC", "6E_cg", "6E", "The same: Capital goods", _TAKEN, "PLUS", "igst,cess", _SPLIT_CG, "6E_ip", {}),
    ("ITC", "6F", "6F", "Import of services (excluding from SEZs)", _TAKEN, "PLUS", "igst,cess", ALWAYS, "", {}),
    ("ITC", "6G", "6G", "ITC received from ISD", _TAKEN, "PLUS", H, ALWAYS, "", {}),
    ("ITC", "6H", "6H", "ITC reclaimed under the provisions of the Act", _TAKEN, "PLUS", H, ALWAYS, "", {}),
    ("ITC", "6I", "6I", "Sub-total (B to H above)", _TAKEN, "TOTAL", H, ALWAYS, "", {}),
    ("ITC", "6J", "6J", "Difference (I - A)", _TAKEN, "TOTAL", H, [(2017, 2023, False)], "", {}),
    ("ITC", "6J", "6J", "Difference (I - A2)", _TAKEN, "TOTAL", H, SINCE_2024, "", {"law": N13_25}),
    ("ITC", "6K", "6K", "Transition credit through TRAN-I", _TAKEN, "PLUS", "cgst,sgst", ALWAYS, "", {}),
    ("ITC", "6L", "6L", "Transition credit through TRAN-II", _TAKEN, "PLUS", "cgst,sgst", ALWAYS, "", {}),
    ("ITC", "6M", "6M", "Any other ITC availed but not specified above", _TAKEN, "PLUS", H, [(2017, 2023, False)], "", {}),
    ("ITC", "6M", "6M", "ITC availed through ITC-01, ITC-02 and ITC-02A", _TAKEN, "PLUS", H, SINCE_2024, "", {"law": N13_25}),
    ("ITC", "6N", "6N", "Sub-total (K to M above)", _TAKEN, "TOTAL", H, ALWAYS, "", {}),
    ("ITC", "6O", "6O", "Total ITC availed (I + N)", _TAKEN, "TOTAL", H, ALWAYS, "", {}),
    ("ITC", "7A", "7A", "As per Rule 37", _BACK, "PLUS", H, _IN_7H, "7H", {}),
    ("ITC", "7A1", "7A1", "As per Rule 37A", _BACK, "PLUS", H, SINCE_2024, "", {"law": N13_25}),
    ("ITC", "7A2", "7A2", "As per Rule 38", _BACK, "PLUS", H, SINCE_2024, "", {"law": N13_25}),
    ("ITC", "7B", "7B", "As per Rule 39", _BACK, "PLUS", H, _IN_7H, "7H", {}),
    ("ITC", "7C", "7C", "As per Rule 42", _BACK, "PLUS", H, _IN_7H, "7H", {}),
    ("ITC", "7D", "7D", "As per Rule 43", _BACK, "PLUS", H, _IN_7H, "7H", {}),
    ("ITC", "7E", "7E", "As per section 17(5)", _BACK, "PLUS", H, _IN_7H, "7H", {}),
    ("ITC", "7F", "7F", "Reversal of TRAN-I credit", _BACK, "PLUS", "cgst,sgst", ALWAYS, "", {}),
    ("ITC", "7G", "7G", "Reversal of TRAN-II credit", _BACK, "PLUS", "cgst,sgst", ALWAYS, "", {}),
    ("ITC", "7H", "7H", "Other reversals", _BACK, "PLUS", H, ALWAYS, "", {}),
    ("ITC", "7I", "7I", "Total ITC reversed (sum of A to H above)", _BACK, "TOTAL", H, ALWAYS, "", {}),
    ("ITC", "7J", "7J", "Net ITC available for utilisation (6O - 7I)", _BACK, "TOTAL", H, ALWAYS, "", {}),
    ("ITC", "8A", "8A", "ITC as per GSTR-2A", _OTHER, "", H, [(2017, 2022, False)], "", {}),
    ("ITC", "8A", "8A", "ITC as per GSTR-2B", _OTHER, "", H, SINCE_2023, "", {"law": N12_24}),
    ("ITC", "8B", "8B", "ITC as per 6(B) and 6(H) above", _OTHER, "TOTAL", H, [(2017, 2023, False)], "", {}),
    ("ITC", "8B", "8B", "ITC as per 6(B) above", _OTHER, "TOTAL", H, SINCE_2024, "", {"law": N13_25}),
    ("ITC", "8C", "8C", "ITC on inward supplies received in the year but availed in the next financial year", _OTHER, "", H, ALWAYS, "", {}),
    ("ITC", "8D", "8D", "Difference [A - (B + C)]", _OTHER, "TOTAL", H, ALWAYS, "", {}),
    ("ITC", "8E", "8E", "ITC available but not availed", _OTHER, "", H, ALWAYS, "", {}),
    ("ITC", "8F", "8F", "ITC available but ineligible", _OTHER, "", H, ALWAYS, "", {}),
    ("ITC", "8G", "8G", "IGST paid on import of goods (including supplies from SEZ)", _OTHER, "", "igst,cess", ALWAYS, "", {}),
    ("ITC", "8H", "8H", "IGST credit availed on import of goods (as per 6(E) above)", _OTHER, "TOTAL", "igst,cess", ALWAYS, "", {}),
    ("ITC", "8H1", "8H1", "IGST credit availed on import of goods in the next financial year", _OTHER, "", "igst,cess", SINCE_2024, "", {"law": N13_25}),
    ("ITC", "8I", "8I", "Difference (G - H)", _OTHER, "TOTAL", "igst,cess", [(2017, 2023, False)], "", {}),
    ("ITC", "8I", "8I", "Difference [G - (H + H1)]", _OTHER, "TOTAL", "igst,cess", SINCE_2024, "", {"law": N13_25}),
    ("ITC", "8J", "8J", "ITC available but not availed on import of goods (equal to I)", _OTHER, "TOTAL", "igst,cess", ALWAYS, "", {}),
    ("ITC", "8K", "8K", "Total ITC to be lapsed in the year (E + F + J)", _OTHER, "TOTAL", H, ALWAYS, "", {}),
    ("ITC", "T12", "12", "Reversal of ITC availed during the previous financial year", _LATER, "", H, [(2017, 2023, True)], "", {}),
    ("ITC", "T12", "12", "ITC of the financial year reversed in the next financial year", _LATER, "", H, SINCE_2024, "", {"law": N13_25}),
    ("ITC", "T13", "13", "ITC availed for the previous financial year", _LATER, "", H, [(2017, 2023, True)], "", {}),
    ("ITC", "T13", "13", "ITC of the financial year availed in the next financial year", _LATER, "", H, SINCE_2024, "", {"law": N13_25}),
    # tables 9, 14, 19
    *[("TAX", f"9_{k}", "9", said, "Tax paid as declared in the returns of the year", "", columns, years, "", {}) for k, said in
      [("igst", "Integrated Tax"), ("cgst", "Central Tax"), ("sgst", "State/UT Tax"), ("cess", "Cess"), ("interest", "Interest"), ("fee", "Late fee"), ("penalty", "Penalty"), ("other", "Other")]
      for columns, years in ((_PAY, [(2017, 2023, False)]), (_PAY_24, SINCE_2024))],
    *[("TAX", f"14_{k}", "14", said, "Differential tax on account of declaration in tables 10 and 11", "", columns, years, "", {}) for k, said in [("igst", "Integrated Tax"), ("cgst", "Central Tax"), ("sgst", "State/UT Tax"), ("cess", "Cess"), ("interest", "Interest")]
      for columns, years in (("payable,paid", [(2017, 2023, False)]), ("payable,paid,difference", SINCE_2024))],
    *[("TAX", f"19_{k}", "19", said, "Late fee of this return", "", "payable,ledger,short", ALWAYS, "", {}) for k, said in [("cgst", "Central Tax"), ("sgst", "State/UT Tax")]],
    # tables 15, 16
    *[("DEM", f"15{x}", f"15{x}", said, "", "", _D15, ALWAYS, "", {}) for x, said in [("A", "Total refund claimed"), ("B", "Total refund sanctioned"), ("C", "Total refund rejected"), ("D", "Total refund pending"), ("E", "Total demand of taxes"),
                                                                                     ("F", "Total taxes paid in respect of E above"), ("G", "Total demands pending out of E above")]],
    ("OTH", "16A", "16A", "Supplies received from composition taxpayers", "", "", V, ALWAYS, "", {}),
    ("OTH", "16B", "16B", "Deemed supply under section 143", "", "", VH, ALWAYS, "", {}),
    ("OTH", "16C", "16C", "Goods sent on approval basis but not returned", "", "", VH, ALWAYS, "", {}),
]

_ADD, _LESS = "PLUS", "MINUS"
_SINCE_2022, _SINCE_2025, _ONLY_2017 = [(2022, None, False)], [(2025, None, False)], [(2017, 2017, True)]
_N38, _RATE40 = "Notification 38/2023-CT", "Notification 9/2025-CT(Rate). CA: number of the row in the form"
# letter in table 9, what it says, rate, reverse charge, years, law
RATE_ROWS = [("A", "5%", "5", False, ALWAYS, ""), ("B", "5% (RC)", "5", True, ALWAYS, ""), ("B1", "6%", "6", False, _SINCE_2022, _N38), ("C", "12%", "12", False, ALWAYS, ""), ("D", "12% (RC)", "12", True, ALWAYS, ""), ("E", "18%", "18", False, ALWAYS, ""),
             ("F", "18% (RC)", "18", True, ALWAYS, ""), ("G", "28%", "28", False, ALWAYS, ""), ("H", "28% (RC)", "28", True, ALWAYS, ""), ("H1", "40%", "40", False, _SINCE_2025, _RATE40), ("H2", "40% (RC)", "40", True, _SINCE_2025, _RATE40),
             ("I", "3%", "3", False, ALWAYS, ""), ("J", "0.25%", "0.25", False, ALWAYS, ""), ("K", "0.10%", "0.1", False, ALWAYS, ""), ("K1", "Others", None, False, _SINCE_2022, _N38),
             ("K2", "E-commerce operator liable u/s 9(5)", None, False, SINCE_2024, N13_25)]
_REASONS = "Reasons for Un-reconciled difference"


def _by_rate(schedule: str, start: str, ref: str) -> list:
    """Tables 11 and Part V: the rates without their reverse charge part."""
    return [(schedule, f"{start}{letter}", ref, said, "", "", VH, years, "", {"rate": rate, "law": law}) for letter, said, rate, rc, years, law in RATE_ROWS if not rc]


GSTR9C_LINES = [
    ("TURN", "5A", "5A", "Turnover as per audited Financial Statement for the GSTIN", "", "", V, ALWAYS, "", {}),
    ("TURN", "5B", "5B", "Unbilled revenue at the beginning of the year", "", _ADD, V, OPTIONAL, "5O+", {}),
    ("TURN", "5C", "5C", "Unadjusted advances at the end of the year", "", _ADD, V, OPTIONAL, "5O+", {}),
    ("TURN", "5D", "5D", "Deemed supply under Schedule I", "", _ADD, V, OPTIONAL, "5O+", {}),
    ("TURN", "5F", "5F", "Trade discounts in the financial statement that GST does not permit", "", _ADD, V, OPTIONAL, "5O+", {}),
    ("TURN", "5J", "5J", "Credit notes in the financial statement that GST does not permit", "", _ADD, V, OPTIONAL, "5O+", {}),
    ("TURN", "5M+", "5M", "Adjustments under section 15 and its rules", "", _ADD, V, OPTIONAL, "5O+", {}),
    ("TURN", "5N+", "5N", "Adjustments for foreign exchange fluctuations", "", _ADD, V, OPTIONAL, "5O+", {}),
    ("TURN", "5O+", "5O", "Other Additions", "", _ADD, V, ALWAYS, "", {}),
    ("TURN", "5E", "5E", "Credit notes issued after the end of the year but reflected in the annual return", "", _LESS, V, OPTIONAL, "5O-", {}),
    ("TURN", "5G", "5G", "Turnover from April 2017 to June 2017", "", _LESS, V, _ONLY_2017, "5O-", {"note": "Before GST. Only in FY 2017-18"}),
    ("TURN", "5H", "5H", "Unbilled revenue at the end of the year", "", _LESS, V, OPTIONAL, "5O-", {}),
    ("TURN", "5I", "5I", "Unadjusted advances at the beginning of the year", "", _LESS, V, OPTIONAL, "5O-", {}),
    ("TURN", "5K", "5K", "Supply of goods by SEZ units to DTA units", "", _LESS, V, OPTIONAL, "5O-", {}),
    ("TURN", "5L", "5L", "Turnover for the period under composition scheme", "", _LESS, V, OPTIONAL, "5O-", {}),
    ("TURN", "5M-", "5M", "Adjustments under section 15 and its rules", "", _LESS, V, OPTIONAL, "5O-", {}),
    ("TURN", "5N-", "5N", "Adjustments for foreign exchange fluctuations", "", _LESS, V, OPTIONAL, "5O-", {}),
    ("TURN", "5O-", "5O", "Other Deductions", "", _LESS, V, ALWAYS, "", {}),
    ("TURN", "5P", "5P", "Adjusted Total Turnover", "", "TOTAL", V, ALWAYS, "", {}),
    ("TURN", "5Q", "5Q", "Total Turnover as per GSTR-9", "", "", V, ALWAYS, "", {}),
    ("TURN", "5R", "5R", "Un-reconciled difference in Total Turnover", "", "TOTAL", V, ALWAYS, "", {}),
    ("TURN", "T6", "6", _REASONS, "", "", "text", ALWAYS, "5R", {}),
    ("TAXT", "7A", "7A", "Adjusted Total Turnover (from 5P above)", "", "TOTAL", V, ALWAYS, "", {}),
    ("TAXT", "7B", "7B", "Exempted, Nil Rated, Non-GST supplies, No-Supply turnover", "", _LESS, V, ALWAYS, "", {}),
    ("TAXT", "7C", "7C", "Zero rated supplies without payment of tax", "", _LESS, V, ALWAYS, "", {}),
    ("TAXT", "7D", "7D", "Supplies on which the recipient pays the tax by reverse charge", "", _LESS, V, ALWAYS, "", {}),
    ("TAXT", "7D1", "7D1", "Supplies on which e-commerce operators pay the tax u/s 9(5)", "", _LESS, V, SINCE_2024, "", {"law": N13_25}),
    ("TAXT", "7E", "7E", "Taxable turnover as per adjustments above", "", "TOTAL", V, ALWAYS, "", {}),
    ("TAXT", "7F", "7F", "Taxable turnover as per liability declared in GSTR-9", "", "", V, ALWAYS, "", {}),
    ("TAXT", "7G", "7G", "Un-reconciled difference in Taxable Turnover", "", "TOTAL", V, ALWAYS, "", {}),
    ("TAXT", "T8", "8", _REASONS, "", "", "text", ALWAYS, "7G", {}),
    *[("LIAB", f"9{letter}", f"9{letter}" if letter not in ("B1", "K1") else f"9{letter[0]}-{letter[1]}", said, "", "", VH, years, "", {"rate": rate, "rc": rc, "law": law}) for letter, said, rate, rc, years, law in RATE_ROWS],
    ("LIAB", "9L", "9L", "Interest", "", "", H, ALWAYS, "", {}), ("LIAB", "9M", "9M", "Late Fee", "", "", "cgst,sgst", ALWAYS, "", {}), ("LIAB", "9N", "9N", "Penalty", "", "", H, ALWAYS, "", {}), ("LIAB", "9O", "9O", "Others", "", "", H, ALWAYS, "", {}),
    ("LIAB", "9P", "9P", "Total amount to be paid as per tables above", "", "TOTAL", H, ALWAYS, "", {}),
    ("LIAB", "9Q", "9Q", "Total amount paid as declared in GSTR-9", "", "", H, [(2017, 2023, False)], "", {}),
    ("LIAB", "9Q", "9Q", "Total amount payable as declared in GSTR-9", "", "", H, SINCE_2024, "", {"law": N13_25}),
    ("LIAB", "9R", "9R", "Un-reconciled payment of amount", "", "TOTAL", H, ALWAYS, "", {}),
    ("LIAB", "T10", "10", _REASONS, "", "", "text", ALWAYS, "9R", {}),
    ("ITCR", "12A", "12A", "ITC availed as per audited Financial Statement for the GSTIN", "", "", "amount", ALWAYS, "", {}),
    ("ITCR", "12B", "12B", "ITC booked in earlier years, claimed in this year", "", _ADD, "amount", ALWAYS, "", {}),
    ("ITCR", "12C", "12C", "ITC booked in this year, to be claimed in later years", "", _LESS, "amount", ALWAYS, "", {}),
    ("ITCR", "12D", "12D", "ITC availed as per audited financial statements or books of account", "", "TOTAL", "amount", ALWAYS, "", {}),
    ("ITCR", "12E", "12E", "ITC claimed in GSTR-9", "", "", "amount", ALWAYS, "", {}),
    ("ITCR", "12F", "12F", "Un-reconciled ITC", "", "TOTAL", "amount", ALWAYS, "", {}),
    ("ITCR", "T13", "13", _REASONS, "", "", "text", ALWAYS, "12F", {}),
    *[("EXPN", f"14{x}", f"14{x}", said, "", "", "value,itc_total,itc_eligible", ALWAYS, "", {}) for x, said in
      [("A", "Purchases"), ("B", "Freight / Carriage"), ("C", "Power and Fuel"), ("D", "Imported goods (including received from SEZs)"), ("E", "Rent and Insurance"), ("F", "Goods lost, stolen, destroyed, written off or disposed of by way of gift or free samples"),
       ("G", "Royalties"), ("H", "Employees' Cost (salaries, wages, bonus etc.)"), ("I", "Conveyance charges"), ("J", "Bank Charges"), ("K", "Entertainment charges"), ("L", "Stationery Expenses (including postage etc.)"),
       ("M", "Repair and Maintenance"), ("N", "Other Miscellaneous expenses"), ("O", "Capital goods"), ("P", "Any other expense 1"), ("Q", "Any other expense 2")]],
    ("EXPN", "14R", "14R", "Total amount of eligible ITC availed", "", "TOTAL", "itc_eligible", ALWAYS, "", {}),
    ("EXPN", "14S", "14S", "ITC claimed in GSTR-9", "", "", "itc_eligible", ALWAYS, "", {}),
    ("EXPN", "14T", "14T", "Un-reconciled ITC", "", "TOTAL", "itc_eligible", ALWAYS, "", {}),
    ("EXPN", "T15", "15", _REASONS, "", "", "text", ALWAYS, "14T", {}),
    *_by_rate("PAY1", "P1", "11"),
    *[("PAY1", f"P1_{k}", "11", said, "", "", H, ALWAYS, "", {}) for k, said in [("interest", "Interest"), ("fee", "Late Fee"), ("penalty", "Penalty"), ("other", "Others")]],
    ("PAY1", "P1_total", "", "Total", "", "TOTAL", H, ALWAYS, "", {}),
    *[("PAY2", f"P2_{k}", "16", said, "", "", "amount", ALWAYS, "", {}) for k, said in [("cgst", "Central Tax"), ("sgst", "State/UT Tax"), ("igst", "Integrated Tax"), ("cess", "Cess"), ("interest", "Interest"), ("penalty", "Penalty")]],
    ("PAY2", "P2_total", "", "Total", "", "TOTAL", "amount", ALWAYS, "", {}),
    *_by_rate("ADDL", "V", "V"),
    *[("ADDL", f"V_{k}", "V", said, "", "", H, ALWAYS, "", {}) for k, said in [("itc", "Input Tax Credit"), ("interest", "Interest"), ("fee", "Late Fee"), ("penalty", "Penalty"), ("not9", "Any other amount paid for supplies not included in GSTR-9"),
                                                                             ("refund", "Erroneous refund to be paid back"), ("demand", "Outstanding demands to be settled"), ("other", "Other")]],
    ("ADDL", "V_total", "", "Total", "", "TOTAL", H, ALWAYS, "", {}),
    *[("LATE", f"17{x}", f"17{x}", said, "", "", "payable,paid", SINCE_2024, "", {"law": N13_25}) for x, said in [("A", "Integrated Tax"), ("B", "Central Tax"), ("C", "State/UT Tax")]],
]
FORM_LINES = [("GSTR9", *x) for x in GSTR9_LINES] + [("GSTR9C", *x) for x in GSTR9C_LINES]
