"""
The two lists that stand between a finished computation and the e-return.

  Errors    the portal would refuse the file: the schema, the department's own cross-checks, and what rules out the form. Each
            has the path of the field in the e-return and, inside a repeating block, the number of the entry. While there is
            one, no e-return is made.
  Warnings  something entered in one place suggests that something is missing in another. They are questions and hold nothing
            back. Each is dismissed by itself, by a named user with a reason, and stays in the list.

Errors in the e-return are worked out from the finished file each time and not stored: they are gone once the field is right.
"""
from __future__ import annotations

import csv
import io
import logging
import re

from . import itr1, itr1_rules
from .info import answers
from .schema import load, serial, spoken

log = logging.getLogger(__name__)
COLUMNS = ("Path", "Item", "Description", "Sl. No. of repetitive items", "Error", "Existing Value")

GROUPS = {
    "PersonalInfo": "Assessee info", "FilingStatus": "ITR filing info", "ITR1_IncomeDeductions": "Income and deductions", "ITR1_TaxComputation": "Tax computation", "TaxPaid": "Taxes paid",
    "Refund": "Refund and bank accounts", "Schedule80G": "Donations u/s 80G", "Schedule80GGA": "Donations u/s 80GGA", "Schedule80GGC": "Contributions u/s 80GGC", "Schedule80D": "Health insurance u/s 80D",
    "Schedule80DD": "Disabled dependant u/s 80DD", "Schedule80U": "Disability u/s 80U", "Schedule80E": "Education loan u/s 80E", "Schedule80EE": "Housing loan u/s 80EE", "Schedule80EEA": "Housing loan u/s 80EEA",
    "Schedule80EEB": "Electric vehicle loan u/s 80EEB", "Schedule80C": "Payments u/s 80C", "ScheduleEA10_13A": "House rent allowance u/s 10(13A)", "TDSonSalaries": "TDS on salary",
    "TDSonOthThanSals": "TDS other than on salary", "ScheduleTCS": "TCS", "TaxPayments": "Challans", "LTCG112A": "Long-term gains u/s 112A", "Verification": "Verifier info", "PropertyDetails": "House property",
    "AllwncExemptUs10": "Exemptions u/s 10", "OthersInc": "Income from other sources", "UsrDeductUndChapVIA": "Deductions, as entered", "DeductUndChapVIA": "Deductions, as allowed",
    "ExemptIncAgriOthUs10": "Exempt income", "AlternateAddress": "Secondary address", "AssesseeRep": "Representative", "Section24B": "Housing loan u/s 24(b)", "CoOwners": "Other owners",
}
NAMES = {
    "FirstName": "First name", "MiddleName": "Middle name", "SurNameOrOrgName": "Last name", "PAN": "PAN", "ResidenceNo": "Flat / door / block no.", "ResidenceName": "Building / village", "RoadOrStreet": "Road / street",
    "LocalityOrArea": "Area / locality", "CityOrTownOrDistrict": "Town / city / district", "StateCode": "State", "PinCode": "PIN code", "MobileNo": "Mobile", "EmailAddress": "E-mail",
    "SecondaryAdd": "Secondary address", "DOB": "Date of birth", "EmployerCategory": "Category of employer", "AadhaarCardNo": "Aadhaar", "ReturnFileSec": "Section under which return is filed",
    "OptOutNewTaxRegime": "Opting out of the new regime", "SeventhProvisio139": "Seventh proviso to s.139(1)", "AmtSeventhProvisio139ii": "Spent on foreign travel", "AmtSeventhProvisio139iii": "Spent on electricity",
    "ReceiptNo": "Ack. No. of original return", "OrigRetFiledDate": "Date of filing original return", "AsseseeRepFlg": "Representative Assessee", "RepName": "Name of the representative", "RepEmailID": "E-mail of the representative",
    "RepMobileNo": "Mobile of the representative", "SalNatureDesc": "Section of the exemption", "ProfessionalTaxUs16iii": "Tax on employment u/s 16(iii)", "EntertainmentAlw16ii": "Entertainment allowance u/s 16(ii)",
    "AddrDetail": "Address", "PropertyOwner": "Owner", "AsseseeShareProperty": "Assessee's share", "CoOwners": "Other owners", "NameCoOwner": "Name of the other owner", "PAN_CoOwner": "PAN of the other owner",
    "NameofTenant": "Tenant name", "PANofTenant": "Tenant PAN", "AnnualLetableValue": "Gross annual value", "LoanTknFrom": "Loan taken from", "BankOrInstnName": "Lender", "LoanAccNoOfBankOrInstnRefNo": "Loan account number",
    "DateofLoan": "Date of the loan", "TotalLoanAmt": "Loan amount", "LoanOutstndngAmt": "Loan outstanding", "PropStmpDtyVal": "Stamp duty value of the house", "VehicleRegNo": "Vehicle number", "DateRange": "Dividends by quarter",
    "OthSrcOthNatOfInc": "Nature of the income", "NameofIdentifier": "Policy number", "PRANNum": "PRAN", "NameOfSpecDisease80DDB": "Disease", "Form10BAAckNum": "Form 10BA acknowledgement number",
    "Form10IAAckNum": "Form 10-IA acknowledgement number", "UDIDNum": "UDID number", "TypeOfDisability": "Nature of the disability", "DependentType": "Relation of the dependant", "DependentPan": "PAN of the dependant",
    "IdentificationNo": "Policy / account number", "InsurerName": "Insurer", "PolicyNo": "Policy number", "DoneeWithPanName": "Donee", "NameOfDonee": "Donee", "DoneePAN": "Donee PAN",
    "TransactionRefNum": "Transaction or cheque number", "IFSCCode": "IFSC", "RelevantClauseUndrDedClaimed": "Clause of s.80GGA(2)", "DonationAmtCash": "Donation in cash", "DonationDate": "Date",
    "PoliticalPartyName": "Party or electoral trust", "PoliticalPartyPAN": "PAN of the party", "TAN": "TAN", "EmployerOrDeductorOrCollecterName": "Name of the deductor", "TDSSection": "Section of the TDS",
    "BSRCode": "BSR code", "DateDep": "Date of payment", "SrlNoOfChaln": "Challan serial no.", "BankName": "Bank", "BankAccountNo": "Account number", "AccountType": "Type of account", "UseForRefund": "Refund account",
    "AddtnlBankDetails": "Bank accounts", "AssesseeVerName": "Name of the person verifying", "FatherName": "Son / daughter of", "AssesseeVerPAN": "PAN of the person verifying", "Capacity": "Capacity", "Place": "Place",
    "BasicSalary": "Basic salary", "ActlHRARecv": "House rent allowance received", "ActlRentPaid": "Rent paid", "EligbleExmpAllwncUs13A": "Exemption u/s 10(13A)", "TotalIncome": "Total income", "AdvanceTax": "Advance tax",
    "BalTaxPayable": "Balance tax payable", "Section89": "Relief u/s 89", "TotCstAcqisn": "Cost of acquisition", "LongCap112A": "Gain u/s 112A", "DtlsSalUsSec171": "Basic salary and dearness allowance",
}


def _item(name: str) -> str:
    """The field in words: its name in the list above, or its tag taken apart."""
    if name in NAMES:
        return NAMES[name]
    section = re.fullmatch(r"(?:AnyOth)?Sec(?:tion)?(80\w+)", name)
    return f"Deduction u/s {section[1]}" if section else re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", name)


def _where(path: tuple) -> str:
    """The parts of the form a field is in: "House property > Housing loan u/s 24(b)"."""
    return " > ".join(dict.fromkeys(GROUPS[p] for p in path[:-1] if p in GROUPS))


def lists(comp, engine, result, issues: list[dict], form) -> dict:
    """{"errors", "warnings", "notes"} of a return. A filed return has only what was left open when it was filed."""
    still = [i for i in issues if not i["resolved"]]
    errors = [_issue_error(i, engine) for i in still if i["severity"] == "error"]
    if form.schema_file and comp.status != "filed":
        errors += ereturn_errors(comp, engine, result, form)
    return {"errors": errors, "warnings": [i for i in still if i["severity"] == "warning"], "notes": [i for i in still if i["severity"] == "info"]}


def _issue_error(i: dict, engine) -> dict:
    place = next(iter(i["affected"]), None)
    node = engine.sheet.by_key.get((place or {}).get("node_key") or "")
    row = engine.row_by_id.get((place or {}).get("row_id"))
    block = engine.row_by_id.get(row.parent_row_id) or row.parent_row if row is not None and row.parent_row_id else row
    path = f"ITR1>{node.itr_field_map.replace('.', '>')}" if node is not None and node.itr_field_map else ""
    repeats = block is not None and block.sheet_node.is_repeatable
    return {"issue_id": i["id"], "path": path, "item": place["label"] if place else "Return", "description": "", "serial": str(block.instance_no) if repeats else "", "error": i["message"], "value": "", "place": place, "actions": i["actions"]}


def ereturn_errors(comp, engine, result, form) -> list[dict]:
    """What is wrong with the file as it would be made now. Who made it and when is filled in at that moment (chain.py)."""
    try:
        doc, places = itr1.build(comp, engine, result, answers(comp))
        schema = load(form.schema_file)
        found = [(p.path, p.error, p.value) for p in schema.check(doc) if p.path[2:3] != ("CreationInfo",)]
        known = {path for path, _, _ in found}
        found += [(path, error, _value(doc, path)) for path, error in itr1_rules.problems(doc, comp, engine, result) if path not in known]
    except Exception:  # the sheet has to open even if the file cannot be put together; the return is held back all the same
        log.exception("e-return of computation %s", comp.pk)
        return [{"issue_id": None, "path": "ITR1", "item": "E-return", "description": "", "serial": "", "error": "The e-return could not be put together from these figures. Tell whoever looks after the software.", "value": "", "place": None, "actions": []}]
    return [{"issue_id": None, "path": spoken(path[1:]), "item": _item([p for p in path if isinstance(p, str)][-1]), "description": _where(path[2:]), "serial": serial(path), "error": f"{error[0].upper()}{error[1:]}.",
             "value": "" if value is None else str(value), "place": itr1.place_of(places, path), "actions": []} for path, error, value in found]


def _value(doc, path: tuple):
    for step in path:
        try:
            doc = doc[step]
        except (KeyError, IndexError, TypeError):
            return None
    return None if isinstance(doc, (dict, list)) else doc


def as_csv(which: str, found: dict) -> str:
    """Either list as a CSV file."""
    out = io.StringIO()
    w = csv.writer(out)
    safe = lambda v: f"'{v}" if str(v)[:1] in "=+-@" and not str(v).lstrip("-").replace(".", "", 1).isdigit() else v  # a text a spreadsheet would run as a formula
    if which == "errors":
        w.writerow(COLUMNS)
        w.writerows([safe(e[k]) for k in ("path", "item", "description", "serial", "error", "value")] for e in found["errors"])
    else:
        w.writerow(("Code", "Question", "Where", "Dismissed by", "Reason"))
        w.writerows([safe(v) for v in (i["code"], i["message"], ", ".join(a["label"] for a in i["affected"]), i["acknowledged_by"] or "", i["acknowledgement_note"])] for i in found["warnings"])
    return out.getvalue()
