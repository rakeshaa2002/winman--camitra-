"""
What the department checks on an ITR-1 of A.Y. 2026-27 beyond the schema: "ITR 1 - Validation Rules", Category A, whose
failure means the return is not accepted. Only the rules that the way itr1.py adds the form up does not already guarantee.

Each rule reads the finished return and yields (path, sentence). The rule's number in the department's list is in the comment.
"""
from __future__ import annotations

from decimal import Decimal

from apps.computation import deductions
from apps.taxrules.services import round_288a

R = ("ITR", "ITR1")
INC, DED, FIL = (*R, "ITR1_IncomeDeductions"), (*R, "ITR1_IncomeDeductions", "DeductUndChapVIA"), (*R, "FilingStatus")
PENSIONERS = {"PE", "PESG", "PEPS", "PEO"}


def problems(doc: dict, comp, engine, result) -> list[tuple[tuple, str]]:
    one = doc["ITR"]["ITR1"]
    out: list = []
    for rule in (_who, _filing, _salary, _property, _other_income, _deductions, _donations, _loans, _taxes, _totals):
        out += rule(one, comp, engine, result)
    return out


def _who(d, comp, e, r):
    status, declared, mine = d["FilingStatus"], d["Verification"].get("Declaration", {}), d["PersonalInfo"].get("PAN")
    capacity, rep = d["Verification"].get("Capacity"), status.get("AsseseeRepFlg") == "Y"
    if capacity == "S" and declared.get("AssesseeVerPAN") and declared["AssesseeVerPAN"] != mine:
        yield (*R, "Verification", "Declaration", "AssesseeVerPAN"), "is not the assessee's own PAN, though the capacity is Self"
    if capacity == "R" and not rep:  # 293
        yield (*FIL, "AsseseeRepFlg"), "should be Yes: the return is verified by a representative"
    if rep and capacity == "S":
        yield (*R, "Verification", "Capacity"), "should be Representative: the return is filed by one"
    if rep:  # 331
        address, agent = d["PersonalInfo"].get("Address", {}), status.get("AssesseeRep", {})
        for theirs, ours, words in (("RepEmailID", "EmailAddress", "e-mail"), ("RepMobileNo", "MobileNo", "mobile number")):
            if agent.get(theirs) and agent[theirs] == address.get(ours):
                yield (*FIL, "AssesseeRep", theirs), f"is the assessee's own {words}; the representative needs another"


def _filing(d, comp, e, r):
    status = d["FilingStatus"]
    section, old = status.get("ReturnFileSec"), status["OptOutNewTaxRegime"] == "Y"
    if section is None:
        yield (*FIL, "ReturnFileSec"), f"has no code for a return u/s {comp.filing_section}: that is not filed as an ITR-1 file"
    late = e.filing_date() > e.due_date()
    if section == 11 and late:
        yield (*FIL, "ReturnFileSec"), f"is an original return in time, but it is to be filed on {e.filing_date():%d-%m-%Y}, after the due date {e.due_date():%d-%m-%Y}: that is a belated return u/s 139(4)"
    if section == 12 and not late:
        yield (*FIL, "ReturnFileSec"), f"is a belated return, but the expected filing date is not after the due date {e.due_date():%d-%m-%Y}: the late fee and interest are missing"
    if section == 17:
        for tag, words in (("ReceiptNo", "is blank: the acknowledgement number of the original return"), ("OrigRetFiledDate", "is blank: the date of the original return")):
            if not status.get(tag):
                yield (*FIL, tag), words
    belated = section == 12 or section == 17 and comp.original_filing_date and comp.original_filing_date > e.due_date()
    if old and belated:  # 151, 189, 190
        yield (*FIL, "OptOutNewTaxRegime"), "cannot be Yes: the old regime is not available when the return is first filed after the due date"
    if status.get("SeventhProvisio139") == "Y" and not any(status.get(k) == "Y" for k in ("IncrExpAggAmt2LkTrvFrgnCntryFlg", "IncrExpAggAmt1LkElctrctyPrYrFlg", "clauseiv7provisio139i")):
        yield (*FIL, "SeventhProvisio139"), "is Yes, but no spending, deposit or TDS is given for it"


def _salary(d, comp, e, r):
    inc, category = d["ITR1_IncomeDeductions"], d["PersonalInfo"].get("EmployerCategory")
    lines = inc.get("AllwncExemptUs10", {}).get("AllwncExemptUs10Dtls", [])
    natures = {x.get("SalNatureDesc") for x in lines}
    at = lambda nature: (*INC, "AllwncExemptUs10", "AllwncExemptUs10Dtls", next(n for n, x in enumerate(lines) if x.get("SalNatureDesc") == nature), "SalNatureDesc")
    one_of = [n for n in ("10(10B)(i)", "10(10B)(ii)", "10(10C)") if n in natures]
    if len(one_of) > 1:  # 72
        yield at(one_of[1]), f"cannot be claimed together with {one_of[0]}"
    if one_of and one_of[0].startswith("10(10B)") and category in PENSIONERS | {"CGOV", "SGOV"}:  # 185
        yield at(one_of[0]), "is not allowed to government employees and pensioners"
    if inc.get("EntertainmentAlw16ii") and category not in ("CGOV", "SGOV", "PSU"):  # 58
        yield (*INC, "EntertainmentAlw16ii"), "is only for government and PSU employees"
    rent = d.get("ScheduleEA10_13A")
    if rent:
        at_rent, claimed = (*R, "ScheduleEA10_13A"), rent["EligbleExmpAllwncUs13A"]
        if rent["BasicSalary" if "BasicSalary" in rent else "DtlsSalUsSec171"] and rent["DtlsSalUsSec171"] + rent.get("ActlHRARecv", 0) > inc["Salary"]:  # 266
            yield (*at_rent, "DtlsSalUsSec171"), "with the house rent allowance is more than the salary u/s 17(1)"
        for tag, words in (("ActlRentPaid10Per", "rent paid less 10% of salary"), ("Sal40Or50Per", "the share of salary for the city"), ("ActlHRARecv", "the allowance received")):  # 261 to 263
            if "BasicSalary" in rent and claimed > rent.get(tag, 0) + 1:
                yield (*at_rent, "EligbleExmpAllwncUs13A"), f"is more than {words}, taken for the whole year as the department does"
    if inc.get("AllwncExemptUs10", {}).get("TotalAllwncExemptUs10", 0) > inc["GrossSalary"]:  # 63
        yield (*INC, "AllwncExemptUs10", "TotalAllwncExemptUs10"), "is more than the gross salary"
    if d["ITR1_TaxComputation"]["Section89"] and not inc["GrossSalary"] and not any(x["OthSrcNatureDesc"] == "FAP" for x in _others(inc)):  # 125
        yield (*R, "ITR1_TaxComputation", "Section89"), "needs salary or family pension in the return"


def _others(inc) -> list:
    return inc.get("OthersInc", {}).get("OthersIncDtlsOthSrc", [])


def _property(d, comp, e, r):
    for n, h in enumerate(d["ITR1_IncomeDeductions"].get("PropertyDetails", [])):
        at, rent = (*INC, "PropertyDetails", n), h["Rentdetails"]
        if h["ifLetOut"] in "LD" and not rent["AnnualLetableValue"]:  # 44, 45
            yield (*at, "Rentdetails", "AnnualLetableValue"), "is blank: a let-out house needs its rent or value"
        share, owners = h.get("AsseseeShareProperty", 100), h.get("CoOwners", [])
        if h["PropCoOwnedFlg"] == "YES":  # 295 to 300, 332 to 334
            if not owners:
                yield (*at, "CoOwners"), "is blank: the assessee's share is below 100%, so the other owners are needed"
            elif abs(share + sum(x.get("PercentShareProperty", 0) for x in owners) - 100) > 0.01:
                yield (*at, "CoOwners"), "and the assessee do not add up to 100%"
            for k, x in enumerate(owners):
                if x.get("PAN_CoOwner") == d["PersonalInfo"].get("PAN"):
                    yield (*at, "CoOwners", k, "PAN_CoOwner"), "is the assessee's own PAN"


def _other_income(d, comp, e, r):
    for n, x in enumerate(_others(d["ITR1_IncomeDeductions"])):
        if x["OthSrcNatureDesc"] == "DIV" and abs(sum(x["DividendInc"]["DateRange"].values()) - x["OthSrcOthAmount"]) > 2:  # 145; each quarter is rounded by itself
            yield (*INC, "OthersInc", "OthersIncDtlsOthSrc", n, "DividendInc", "DateRange"), "does not add up to the dividends: some have no date, or a date outside the year"


def _deductions(d, comp, e, r):
    inc, category = d["ITR1_IncomeDeductions"], d["PersonalInfo"].get("EmployerCategory")
    allowed, entered = inc["DeductUndChapVIA"], inc["UsrDeductUndChapVIA"]
    if allowed["Section80CCDEmployer"] and category in PENSIONERS | {"NA"}:  # 116
        yield (*DED, "Section80CCDEmployer"), "needs an employer: the category is a pensioner, or there is no salary"
    if allowed["AnyOthSec80CCH"] and category != "CGOV":  # 187
        yield (*DED, "AnyOthSec80CCH"), "is only for the Central Government as employer"
    if allowed["Section80EE"] and allowed["Section80EEA"]:  # 123
        yield (*DED, "Section80EEA"), "cannot be claimed together with s.80EE"
    if (allowed["Section80CCDEmployeeOrSE"] or allowed["Section80CCD1B"]) and not any(x.get("PRANNum") for x in entered.get("PRANDtls", [])):
        yield (*INC, "UsrDeductUndChapVIA", "PRANDtls", 0, "PRANNum"), "is blank: the NPS account number"
    if allowed["Section80DDB"] and not entered.get("NameOfSpecDisease80DDB"):  # 239
        yield (*INC, "UsrDeductUndChapVIA", "NameOfSpecDisease80DDB"), "is blank"
    if allowed["Section80GG"] and not entered.get("Form10BAAckNum"):
        yield (*INC, "UsrDeductUndChapVIA", "Form10BAAckNum"), "is blank: the acknowledgement of Form 10BA"
    for name in ("Schedule80DD", "Schedule80U"):  # 238
        if name in d and not d[name].get("Form10IAAckNum") and not d[name].get("UDIDNum"):
            yield (*R, name, "Form10IAAckNum"), "is blank: give it, or the UDID number"
    others = [k[2:].upper() for k in ("d_80jjaa", "d_80qqb", "d_80rrb", "d_80ia", "d_80jja") if r.total(k)] + [x.section for k, x in deductions.NODES.items() if x.itr > 1 and r.total(k)]
    if others:
        yield (*DED,), f"has no place for s.{others[0]}: that deduction needs another form"


def _donations(d, comp, e, r):
    mine, seen = d["PersonalInfo"].get("PAN"), {}
    limit = e.rules.param(e.regime, "ded_80g_cash_limit")
    for block in ("Don100Percent", "Don50PercentNoApprReqd", "Don100PercentApprReqd", "Don50PercentApprReqd"):
        for n, x in enumerate(d.get("Schedule80G", {}).get(block, {}).get("DoneeWithPan", [])):
            at, pan = (*R, "Schedule80G", block, "DoneeWithPan", n), x.get("DoneePAN")
            if pan and pan == mine:  # 78
                yield (*at, "DoneePAN"), "is the assessee's own PAN"
            if pan and seen.setdefault(pan, block) != block:  # 147
                yield (*at, "DoneePAN"), "is also in another class of donation: one donee belongs to one class"
            yield from _by_bank(at, x)
    donees = set()
    for n, x in enumerate(d.get("Schedule80GGA", {}).get("DonationDtlsSciRsrchRuralDev", [])):
        at, pan = (*R, "Schedule80GGA", "DonationDtlsSciRsrchRuralDev", n), x.get("DoneePAN")
        if x["DonationAmtCash"] > limit:  # 143
            yield (*at, "DonationAmtCash"), f"is more than Rs {limit:,.0f}: a larger donation in cash is not deductible"
        if pan and (pan == mine or pan in donees):  # 94, 144
            yield (*at, "DoneePAN"), "is the assessee's own PAN" if pan == mine else "is entered twice"
        donees.add(pan)
    for n, x in enumerate(d.get("Schedule80GGC", {}).get("Schedule80GGCDetails", [])):
        at = (*R, "Schedule80GGC", "Schedule80GGCDetails", n)
        for tag in ("PoliticalPartyName", "PoliticalPartyPAN"):  # 329
            if not x.get(tag):
                yield (*at, tag), "is blank"
        if x.get("DonationDate") and not _in_year(e, x["DonationDate"]):  # 211
            yield (*at, "DonationDate"), "is outside the year"
        yield from _by_bank(at, x)


def _by_bank(at, x):
    if x["DonationAmtOtherMode"]:  # 198, 199, 325, 326
        for tag, words in (("TransactionRefNum", "is blank: the transaction or cheque number"), ("IFSCCode", "is blank: the IFSC of the bank paid from")):
            if not x.get(tag):
                yield (*at, tag), words


def _in_year(e, day: str) -> bool:
    end = e.instalment_date("mar").replace(day=31)
    return end.replace(year=end.year - 1).isoformat() < day <= end.isoformat()


def _loans(d, comp, e, r):
    health = d.get("Schedule80D", {}).get("Sec80DSelfFamSrCtznHealth", {})
    for name, inside in health.items():
        for n, x in enumerate(inside.get("Sch80DInsDtls", []) if isinstance(inside, dict) else []):  # 256 to 259
            for tag in ("InsurerName", "PolicyNo"):
                if not str(x.get(tag, "blank")).strip():
                    yield (*R, "Schedule80D", "Sec80DSelfFamSrCtznHealth", name, "Sch80DInsDtls", n, tag), "is blank"


def _taxes(d, comp, e, r):
    end = e.instalment_date("mar").replace(day=31).isoformat()
    paid = d["TaxPaid"]["TaxesPaid"]
    rows = d.get("TaxPayments", {}).get("TaxPayment", [])
    advance = sum(x["Amt"] for x in rows if x.get("DateDep", end) <= end)
    if rows and advance != paid["AdvanceTax"]:  # 110, 111: the portal sorts challans by their date
        yield (*R, "TaxPaid", "TaxesPaid", "AdvanceTax"), f"is {paid['AdvanceTax']:,}, but the challans dated up to 31 March come to {advance:,}. Tax paid later is self-assessment tax"
    banks = d["Refund"].get("BankAccountDtls", {}).get("AddtnlBankDetails", [])
    if banks and not any(x.get("UseForRefund") == "true" for x in banks):
        yield (*R, "Refund", "BankAccountDtls", "AddtnlBankDetails", 0, "UseForRefund"), "should be ticked for one account"


def _totals(d, comp, e, r):
    """The form added up from whole rupees has to end at the sheet's own total income and balance."""
    inc = d["ITR1_IncomeDeductions"]
    whole = max(inc["GrossTotIncomeIncLTCG112A"] - inc["DeductUndChapVIA"]["TotalChapVIADeductions"], 0)
    if round_288a(Decimal(whole)) != Decimal(inc["TotalIncome"]):
        yield (*INC, "TotalIncome"), f"is {inc['TotalIncome']:,} on the sheet, but the form's own whole-rupee figures come to {whole:,}. Look for a figure typed over a computed one, or for paise"
    tax, paid, balance = d["ITR1_TaxComputation"]["TotTaxPlusIntrstPay"], d["TaxPaid"]["TaxesPaid"]["TotalTaxesPaid"], d["TaxPaid"]["BalTaxPayable"] - d["Refund"]["RefundDue"]
    if abs(tax - paid - balance) > 10:
        yield (*R, "TaxPaid", "BalTaxPayable"), f"is {balance:,} on the sheet, but tax and interest of {tax:,} less taxes paid of {paid:,} is {tax - paid:,}"
