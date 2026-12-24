"""
Seed data for the ITR Info screen, A.Y. 2026-27: the forms, and what each asks beyond the computation. manage.py seed_itr
turns it into rows of itr_form and itr_field; the screen, the form recommendation and the e-return read the rows only. For
another year insert that year's rows: no code changes.

SCOPE LINES are the forms' own. ITR-1 for A.Y. 2026-27 allows up to two house properties, where earlier years allowed one.
"""
from __future__ import annotations

from apps.core.statuses import (
    AJP, AOP, AOP_MMR, BOI, BOI_MMR, COOP, DOMESTIC_CO, FIRM, FOREIGN_CO, HUF, INDIVIDUAL, LLP, LOCAL_AUTHORITY, PDT, PDT_MMR, TRUST,
)

AY = "2026-27"

# code: (title, scope line, statuses, schema file, schema version)
FORMS = {
    "ITR-1": ("SAHAJ", "For Resident Individual having Income only from Salary / up to two House Properties / Other Sources / LTCG u/s 112A up to Rs {p:itr1_ltcg_112a_limit}",
              [INDIVIDUAL], "ITR-1_2026-27.schema.json", "Ver1.0"),
    "ITR-2": ("", "For Individuals and HUFs not having income from profits and gains of business or profession", [INDIVIDUAL, HUF], "", ""),
    "ITR-3": ("", "For Individuals and HUFs having income from profits and gains of business or profession", [INDIVIDUAL, HUF], "", ""),
    "ITR-4": ("SUGAM", "For Resident Individuals, HUFs and Firms (other than LLP) with total income up to Rs {p:itr4_total_income_limit} and presumptive income u/s 44AD, 44ADA or 44AE",
              [INDIVIDUAL, HUF, FIRM], "", ""),
    "ITR-5": ("", "For persons other than Individual, HUF, company and person filing Form ITR-7",
              [FIRM, LLP, AOP, BOI, PDT, AOP_MMR, BOI_MMR, PDT_MMR, COOP, LOCAL_AUTHORITY, AJP], "", ""),
    "ITR-6": ("", "For Companies other than companies claiming exemption u/s 11", [DOMESTIC_CO, FOREIGN_CO], "", ""),
    "ITR-7": ("", "For persons including companies required to furnish return under sections 139(4A) or 139(4B) or 139(4C) or 139(4D) only", [TRUST], "", ""),
}

PEOPLE = [INDIVIDUAL]
STATES = [["01", "Andaman and Nicobar Islands"], ["02", "Andhra Pradesh"], ["03", "Arunachal Pradesh"], ["04", "Assam"], ["05", "Bihar"], ["06", "Chandigarh"],
          ["07", "Dadra and Nagar Haveli"], ["08", "Daman and Diu"], ["09", "Delhi"], ["10", "Goa"], ["11", "Gujarat"], ["12", "Haryana"], ["13", "Himachal Pradesh"],
          ["14", "Jammu and Kashmir"], ["15", "Karnataka"], ["16", "Kerala"], ["17", "Lakshadweep"], ["18", "Madhya Pradesh"], ["19", "Maharashtra"], ["20", "Manipur"],
          ["21", "Meghalaya"], ["22", "Mizoram"], ["23", "Nagaland"], ["24", "Odisha"], ["25", "Puducherry"], ["26", "Punjab"], ["27", "Rajasthan"], ["28", "Sikkim"],
          ["29", "Tamil Nadu"], ["30", "Tripura"], ["31", "Uttar Pradesh"], ["32", "West Bengal"], ["33", "Chhattisgarh"], ["34", "Uttarakhand"], ["35", "Jharkhand"],
          ["36", "Telangana"], ["37", "Ladakh"], ["99", "Outside India"]]
ACCOUNT_TYPES = [["SB", "Savings"], ["CA", "Current"], ["CC", "Cash credit"], ["OD", "Overdraft"], ["NRO", "Non-resident (NRO)"], ["OTH", "Other"]]
OTHER_FORMS = [["10E", "10E - relief u/s 89"], ["10BA", "10BA - rent paid, s.80GG"], ["10-IA", "10-IA - disability"], ["10-IEA", "10-IEA - choice of regime"],
               ["10-IC", "10-IC - s.115BAA"], ["67", "67 - foreign tax credit"], ["3CB-3CD", "3CB-3CD - tax audit"], ["OTHER", "Another form"]]

BASIC, FILING, INCOME, OTHER, FOREIGN = "Basic info", "ITR filing info", "Income related info", "Other info", "Foreign assets"
ASSESSEE, VERIFIER, BANKS, RESIDENCE = "Assessee info", "Verifier info", "Bank Accounts", "Residential status"
P, F = "ITR1>PersonalInfo>", "ITR1>FilingStatus>"


def _address(prefix: str, section: str, path: str, required: bool, shown_if: str = "") -> list[tuple]:
    more = {"shown_if": shown_if}
    return [
        (f"{prefix}flat", BASIC, section, "Flat / door / block no.", "text", {"required": required, "path": path + "ResidenceNo", **more}),
        (f"{prefix}building", BASIC, section, "Building / village", "text", {"path": path + "ResidenceName", **more}),
        (f"{prefix}road", BASIC, section, "Road / street / post office", "text", {"path": path + "RoadOrStreet", **more}),
        (f"{prefix}area", BASIC, section, "Area / locality", "text", {"required": required, "path": path + "LocalityOrArea", **more}),
        (f"{prefix}city", BASIC, section, "Town / city / district", "text", {"required": required, "path": path + "CityOrTownOrDistrict", **more}),
        (f"{prefix}state", BASIC, section, "State", "select", {"options": STATES, "required": required, "path": path + "StateCode", **more}),
        (f"{prefix}pin", BASIC, section, "PIN code", "text", {"required": required, "path": path + "PinCode", **more}),
    ]


# (key, group, section, label, kind, {options, options_on: {form: more options}, required, help, statuses, shown_if, rules_out, path})
FIELDS = [
    # ---- basic info
    ("pan", BASIC, ASSESSEE, "PAN", "shown", {"path": P + "PAN", "help": "From the client master"}),
    ("name", BASIC, ASSESSEE, "Name", "shown", {"help": "From the client master"}),
    ("dob", BASIC, ASSESSEE, "Date of birth / formation", "shown", {"path": P + "DOB", "help": "From the client master"}),
    ("aadhaar", BASIC, ASSESSEE, "Aadhaar", "shown", {"path": P + "AadhaarCardNo", "statuses": PEOPLE,
        "help": "Only the last four digits are kept. The full number is asked for when the e-return is made, and is not stored"}),
    ("first_name", BASIC, ASSESSEE, "First name", "text", {"statuses": PEOPLE, "path": P + "AssesseeName>FirstName", "help": "As on the PAN card"}),
    ("middle_name", BASIC, ASSESSEE, "Middle name", "text", {"statuses": PEOPLE, "path": P + "AssesseeName>MiddleName"}),
    ("last_name", BASIC, ASSESSEE, "Last name", "text", {"statuses": PEOPLE, "required": True, "path": P + "AssesseeName>SurNameOrOrgName"}),
    ("mobile", BASIC, ASSESSEE, "Mobile", "text", {"required": True, "path": P + "Address>MobileNo"}),
    ("email", BASIC, ASSESSEE, "E-mail", "text", {"required": True, "path": P + "Address>EmailAddress"}),
    *_address("", "Address", P + "Address>", True),
    ("second_address", BASIC, "Address", "Secondary address different from this one?", "bool", {"path": P + "SecondaryAdd", "help": "The department requires a secondary address. No = it is the same"}),
    *_address("alt_", "Secondary address", P + "AlternateAddress>", False, "second_address"),
    ("verifier_name", BASIC, VERIFIER, "Name of the person verifying", "text", {"required": True, "path": "ITR1>Verification>Declaration>AssesseeVerName"}),
    ("father_name", BASIC, VERIFIER, "Son / daughter of", "text", {"required": True, "path": "ITR1>Verification>Declaration>FatherName"}),
    ("verifier_pan", BASIC, VERIFIER, "PAN of that person", "text", {"required": True, "path": "ITR1>Verification>Declaration>AssesseeVerPAN"}),
    ("capacity", BASIC, VERIFIER, "Capacity", "select", {"path": "ITR1>Verification>Capacity",
        "options": [["S", "Self"], ["R", "Representative"], ["K", "Karta"], ["P", "Managing or designated partner"], ["D", "Managing director or director"]],
        "options_on": {form: [["M", "Member"], ["T", "Trustee"], ["O", "Principal officer"]] for form in ("ITR-5", "ITR-7")}}),
    ("place", BASIC, VERIFIER, "Place", "text", {"required": True, "path": "ITR1>Verification>Place"}),
    ("banks", BASIC, BANKS, "Accounts held in India during the year, except dormant ones", "rows", {"required": True, "path": "ITR1>Refund>BankAccountDtls>AddtnlBankDetails",
        "options": [["ifsc", "IFSC", "text"], ["bank", "Bank", "text"], ["account", "Account number", "text"], ["type", "Type", "select", ACCOUNT_TYPES], ["refund", "Refund here", "bool"]]}),
    ("residence", BASIC, RESIDENCE, "Residential status", "shown", {"help": "From the client master"}),
    # ---- filing info
    ("filing_section", FILING, "", "Section under which return is filed", "shown", {"path": F + "ReturnFileSec", "help": "Set by what you do: file, correct a filed return, or discard it"}),
    ("return_type", FILING, "", "Return Type", "shown", {}),
    ("original_date", FILING, "", "Date of filing original return", "shown", {"path": F + "OrigRetFiledDate"}),
    ("original_ack", FILING, "", "Ack. No. of original return", "shown", {"path": F + "ReceiptNo"}),
    ("representative", FILING, "", "Representative Assessee, if any", "bool", {"path": F + "AsseseeRepFlg", "help": "The return is filed by someone on the assessee's behalf: guardian, legal heir, agent"}),
    ("rep_name", FILING, "", "Name of the representative", "text", {"shown_if": "representative", "required": True, "path": F + "AssesseeRep>RepName"}),
    ("rep_email", FILING, "", "E-mail of the representative", "text", {"shown_if": "representative", "required": True, "path": F + "AssesseeRep>RepEmailID"}),
    ("rep_mobile", FILING, "", "Mobile of the representative", "text", {"shown_if": "representative", "required": True, "path": F + "AssesseeRep>RepMobileNo"}),
    ("seventh_proviso", FILING, "", "Filing only because of the seventh proviso to s.139(1)?", "bool", {"statuses": [INDIVIDUAL, HUF], "path": F + "SeventhProvisio139",
        "help": "Income is below the exemption, but the return is due because of large spending, deposits or TDS"}),
    ("travel_amount", FILING, "", "Spent on foreign travel (above Rs 2 lakh)", "amount", {"shown_if": "seventh_proviso", "path": F + "AmtSeventhProvisio139ii"}),
    ("electricity_amount", FILING, "", "Spent on electricity (above Rs 1 lakh)", "amount", {"shown_if": "seventh_proviso", "path": F + "AmtSeventhProvisio139iii"}),
    ("tds_25000", FILING, "", "TDS and TCS of the year, if at or above the limit", "amount", {"shown_if": "seventh_proviso", "path": F + "clauseiv7provisio139iDtls"}),
    ("savings_deposits", FILING, "", "Deposits in savings accounts, if Rs 50 lakh or more", "amount", {"shown_if": "seventh_proviso", "path": F + "clauseiv7provisio139iDtls"}),
    # ---- income related
    ("pass_through", INCOME, "", "Pass Through Income u/s 115UA / 115UB", "bool", {"rules_out": ["ITR-1", "ITR-4"], "help": "Income from a business trust or an investment fund"}),
    ("clubbed", INCOME, "", "Income of other persons included in computation", "bool", {"help": "Spouse, minor child or another person, s.60 to 64"}),
    # ---- other info
    ("partner_in_firm", OTHER, "", "Partner in a Firm during the PY?", "bool", {"statuses": [INDIVIDUAL, HUF], "rules_out": ["ITR-1", "ITR-2", "ITR-4"]}),
    ("unlisted_shares", OTHER, "", "Held Unlisted Shares in the PY?", "bool", {"rules_out": ["ITR-1", "ITR-4"]}),
    ("director", OTHER, "", "Director in a company during the PY?", "bool", {"statuses": PEOPLE, "rules_out": ["ITR-1", "ITR-4"]}),
    ("esop_deferred", OTHER, "", "Tax deferred on Sweat Equity Shares / Securities - B/F from PY", "bool", {"statuses": PEOPLE, "rules_out": ["ITR-1", "ITR-4"], "help": "Shares of an eligible start-up, s.191(2)"}),
    ("other_forms", OTHER, "", "Other Forms filed", "rows", {"options": [["form", "Form", "select", OTHER_FORMS], ["ack", "Acknowledgement no.", "text"], ["on", "Filed on", "date"]]}),
    ("misc", OTHER, "", "Miscellaneous info", "text", {"help": "A note for the file. It does not go into the return"}),
    # ---- foreign assets
    ("foreign_assets", FOREIGN, "", "Having Foreign assets and Income or Signing authority in Foreign a/c?", "bool", {"rules_out": ["ITR-1", "ITR-4"]}),
]


def rows(ay: str = AY):
    """(forms, fields) as dicts of the database rows."""
    forms = [{"ay": ay, "code": code, "title": title, "scope_line": scope, "statuses": who, "position": n, "schema_file": schema, "form_code": version}
             for n, (code, (title, scope, who, schema, version)) in enumerate(FORMS.items(), start=1)]
    fields = []
    for form in FORMS:
        who = set(FORMS[form][2])
        for n, (key, group, section, label, kind, more) in enumerate(FIELDS, start=1):
            limited = more.get("statuses", [])
            if limited and not who & set(limited):
                continue
            fields.append({"ay": ay, "form": form, "key": key, "position": n, "group": group, "section": section, "label": label, "kind": kind,
                           "options": [*more.get("options", []), *more.get("options_on", {}).get(form, [])], "required": more.get("required", False), "help": more.get("help", ""), "statuses": limited,
                           "shown_if": more.get("shown_if", ""), "rules_out": more.get("rules_out", []),
                           "path": more.get("path", "") if form == "ITR-1" else ""})
    return forms, fields
