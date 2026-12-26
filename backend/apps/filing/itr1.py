"""
The ITR-1 e-return of A.Y. 2026-27, built from the computation and the answers of the ITR Info screen.

build() returns the return as the department's schema wants it, and where on the screen each field of it comes from. What is
not known is left out, so that the schema check (schema.py) can say it is blank and lead to the place where it is entered.

WHOLE RUPEES
  The sheet is held to the paisa, the form takes whole rupees. Every field is rounded by itself and every total of the form is
  added up from the rounded fields, because the portal adds them up too. If that ever moves total income away from the
  sheet's, the return is refused (rules.py) instead of being sent with a figure nobody has seen.

WHERE A FIELD IS
  {"row_id", "node_key"}               a row of the sheet; with "form": {"table", "index", "field"} a box in the form behind it
  {"info", "index", "field"}           a question of the ITR Info screen
  {"client"}                           a field of the client master
  {"header"}                           a field at the top of the sheet: section, dates and number of the original return
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apps.computation import schedule_registry
from apps.computation.advance_tax import QUARTERS
from apps.core import clock
from apps.core.ay import previous_year_end

from .joined import AS_PAID, Claim, items_of

ZERO = Decimal(0)
INDIA = "91"
SECTION_CODES = {"139(1)": 11, "139(4)": 12, "139(5)": 17}
EMPLOYER = {"other": "OTH", "government": "CGOV", "state": "SGOV", "psu": "PSU", "pensioner_cg": "PE", "pensioner_sg": "PESG", "pensioner_psu": "PEPS", "pensioner": "PEO"}
SALARY_ROUTES = ("sal_detail", "sal_monthly", "sal_form16")
TDS_SECTIONS = {"192A": "192A", "193": "193", "194": "194", "194A": "94A", "194D": "94D", "194DA": "4DA", "194I": "4-IB", "194IA": "4IA", "194P": "94P", "194Q": "94Q"}
EXEMPT = {  # nature on the sheet -> category, sub-category
    "ppf": ("SRPC", "10(11)"), "agri": ("AGRI", "10(1)"), "dividend_exempt": ("ISI", "10(35)"), "gift_relative": ("OTH", "Receiptnotincme"),
    "life_insurance": ("SRPC", "10(10D)"), "other": ("OTH", None),
}
PF_INTEREST = {"pf_10_11_1": "10(11)(iP)", "pf_10_11_2": "10(11)(iiP)", "pf_10_12_1": "10(12)(iP)", "pf_10_12_2": "10(12)(iiP)"}
OTHER_INCOME = {"os_gifts": "Gifts u/s 56(2)(x)", "os_kvp": "Interest on Kisan Vikas Patra", "os_minor_child": "Income of minor child u/s 64(1A)", "os_nsc": "Interest on National Savings Certificates",
                "os_other": "Other income", "os_other_person": "Income of another person u/s 60 to 64", "os_rental": "Rent of building, land, plant or machinery"}
DEDUCTIONS = {  # row of the sheet -> field of the form
    "d_80ccd1b": "Section80CCD1B", "d_80ccd2": "Section80CCDEmployer", "d_80d": "Section80D", "d_80dd": "Section80DD", "d_80ddb": "Section80DDB", "d_80e": "Section80E",
    "d_80ee": "Section80EE", "d_80eea": "Section80EEA", "d_80eeb": "Section80EEB", "d_80g": "Section80G", "d_80gg": "Section80GG", "d_80gga": "Section80GGA",
    "d_80ggc": "Section80GGC", "d_80u": "Section80U", "d_80tta": "Section80TTA", "d_80ttb": "Section80TTB", "d_80cch": "AnyOthSec80CCH",
}
GROUP_80CCE = {"d_80c": "Section80C", "d_80ccc": "Section80CCC", "d_80ccd1": "Section80CCDEmployeeOrSE"}
DONATIONS = {"100_no_limit": ("Don100Percent", "Don100Percent", "Don100Percent"), "50_no_limit": ("Don50PercentNoApprReqd", "Don50PercentNoApprReqd", "Don50Percent"),
             "100_limit": ("Don100PercentApprReqd", "Don100PercentApprReqd", "Don100PercentApprReqd"), "50_limit": ("Don50PercentApprReqd", "Don50PercentApprReqd", "Don50PercentApprReqd")}


@dataclass
class Leaf:
    value: object
    place: dict | None = None


def yearly_rent(engine, result) -> dict | None:
    """The three limits of the exemption u/s 10(13A) for the whole year and all employers together, as the form asks for
    them, beside what is claimed. None where nothing is claimed, or the regime has no such exemption."""
    outputs = lambda row: result.outputs.get(row.id) or {}
    found = [(row, out) for block in engine.rows_by_node.get("employer", []) for key in SALARY_ROUTES for row in engine.rows_by_node.get(key, []) if row.parent_row_id == block.id
             for out in [outputs(row)] if Decimal(out.get("hra_exempt") or 0) > 0]
    if not found:
        return None
    add = lambda *keys: sum((Decimal(next((out[k] for k in keys if out.get(k)), 0)) for _, out in found), ZERO)
    metro = any(out.get("metro") for _, out in found)  # lived in a metro for part of the year: the form knows one place only, and the lower share would refuse a right claim
    param = lambda key: engine.rules.param(engine.regime, key)
    y = {"rows": [row for row, _ in found], "metro": metro, "received": add("hra_received"), "rent": add("rent_paid"), "basic": add("basic"), "salary": add("hra_basic_da", "basic_da"), "claimed": add("hra_exempt")}
    y["over_10pct"] = max(y["rent"] - y["salary"] * param("hra_rent_excess_pct") / 100, ZERO)
    y["share"] = y["salary"] * param("hra_metro_pct" if metro else "hra_nonmetro_pct") / 100
    return {**y, "yearly": min(y["received"], y["over_10pct"], y["share"]) if y["salary"] else y["claimed"]}


def rupees(v) -> int:
    return int(Decimal(v or 0).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _number(text):
    """A text of digits as the whole number the schema wants; anything else stays text, for the schema check to refuse."""
    text = str(text or "").strip()
    return int(text) if text.isdigit() else text


def _settle(node, path: tuple, place, places: dict):
    """Takes the places out of the tree. "" and None are left out: the schema then says what is blank."""
    if isinstance(node, Leaf):
        places[path] = node.place or place
        return node.value
    if isinstance(node, dict):
        place = node.get("", place)
        places[path] = place
        settled = ((k, _settle(v, (*path, k), place, places)) for k, v in node.items() if k)
        return {k: v for k, v in settled if v is not None and v != ""}
    if isinstance(node, list):
        places[path] = place
        return [_settle(v, (*path, n), place, places) for n, v in enumerate(node)]
    return node


def place_of(places: dict, path: tuple) -> dict | None:
    """Where to go for a field: its own place, or that of the nearest group around it."""
    while path:
        if places.get(path):
            return places[path]
        path = path[:-1]
    return None


def build(comp, engine, result, given: dict, aadhaar: str = "", software_id: str = "", made_on: dt.date | None = None) -> tuple[dict, dict]:
    """(the return, {path: place}). given: the answers of the ITR Info screen."""
    tree = {"ITR": {"ITR1": _Itr1(comp, engine, result, given).tree(aadhaar, software_id, made_on or clock.today())}}
    places: dict = {}
    return _settle(tree, (), None, places), places


class _Itr1:
    def __init__(self, comp, engine, result, given):
        self.c, self.e, self.r, self.given = comp, engine, result, given
        self.old = engine.regime == "old"
        self.year_end = previous_year_end(comp.ay)

    # ---------------- reading the sheet
    def total(self, key) -> Decimal:
        return self.r.total(key)

    def rows(self, key, block=None) -> list:
        """The rows of a node that count in this return, in their order."""
        if key in self.r.hidden_keys:
            return []
        return [r for r in self.e.rows_by_node.get(key, []) if block is None or r.parent_row_id == block.id]

    def out(self, row) -> dict:
        if isinstance(row, Claim):
            return row.out
        return self.r.outputs.get(row.id, {})

    def counted(self, row) -> Decimal:
        if isinstance(row, Claim):
            return row.counted
        return self.r.row_values.get(row.id) or ZERO

    def details(self, row) -> dict:
        """What was entered in the form behind a row, as the engine read it. A figure typed straight on the sheet is one entry."""
        if isinstance(row, Claim):
            return row.details
        node = row.sheet_node
        sd = self.e.governing_schedule(row) if node.node_type == "input" else self.e.schedules.get(row.id)
        if sd is not None:
            sched, data = schedule_registry.get(sd.schedule_code), sd.data
        else:
            sched = schedule_registry.get(node.schedule_code)
            data = sched.from_value(row.value) if row.value is not None else None
        return sched.clean(data or {})

    def lines(self, row, table="items"):
        """(number, entry, amount that counts) of a form that is one table or one block of picked rows."""
        if isinstance(row, Claim):
            yield from row.lines()
            return
        entries, out = self.details(row).get(table, []), self.out(row)
        amounts = [i.get("amount") for i in out["items"][table]] if isinstance(out.get("items"), dict) else [x["amount"] for x in out.get("lines", [])]
        for n, entry in enumerate(entries):
            yield n, entry, (amounts[n] if n < len(amounts) and amounts[n] is not None else entry.get("amount", ZERO))

    @staticmethod
    def at(row, table=None, index=None):
        """place(field) for the boxes behind a row; place() for the row itself."""
        if isinstance(row, Claim):
            return row.at(table, index)
        base = {"row_id": row.id, "node_key": row.sheet_node.key}
        return lambda field=None: {**base, "form": {"table": table, "index": index, "field": field}} if field else base

    @staticmethod
    def on(key):
        return {"row_id": None, "node_key": key}

    def asked(self, key, value=..., **more) -> Leaf:
        value = self.given.get(key) if value is ... else value
        return Leaf(value, {"info": key, **more})

    def money(self, value, place=None) -> Leaf:
        return Leaf(rupees(value), place)

    # ---------------- the return
    def tree(self, aadhaar, software_id, made_on):
        salary = self.salary()
        houses, house_income = self.properties()
        other, other_income = self.other_sources()
        gains = self.gains()
        house_in_gti = rupees(self.total("hp_setoff")) if self.total("hp_setoff_disallowed") else house_income
        gti = max(salary["IncomeFromSal"].value + house_in_gti + other_income, 0)
        gti_all = gti + (gains["LongCap112A"].value if gains else 0)
        entered, allowed, schedules = self.deductions()
        income = {
            **salary, "PropertyDetails": houses or None, "TotalIncomeChargeableUnHP": Leaf(house_income, self.on("house_property")) if houses else None,
            **other, "GrossTotIncome": Leaf(gti, self.on("gti")), "GrossTotIncomeIncLTCG112A": Leaf(gti_all, self.on("gti")),
            "UsrDeductUndChapVIA": entered, "DeductUndChapVIA": allowed, "TotalIncome": self.money(self.total("total_income"), self.on("total_income")),
            "ExemptIncAgriOthUs10": self.exempt_income()}
        tax, paid, refund, taxes = self.tax(), *self.paid()
        return {
            "CreationInfo": {"SWVersionNo": "1.0", "SWCreatedBy": software_id, "JSONCreatedBy": software_id, "JSONCreationDate": made_on.isoformat(),
                             "IntermediaryCity": self.asked("place", str(self.given.get("place") or "")[:25]), "Digest": "-"},
            "Form_ITR1": {"FormName": "ITR-1", "Description": "For Indls having Income from Salary, Pension, family pension and Interest", "AssessmentYear": self.c.ay[:4],
                          "SchemaVer": "Ver1.0", "FormVer": "Ver1.0"},
            "PersonalInfo": self.person(aadhaar), "FilingStatus": self.filing(), "ITR1_IncomeDeductions": income, "ITR1_TaxComputation": tax, "TaxPaid": paid, "Refund": refund,
            **schedules, **taxes, "LTCG112A": gains, "Verification": self.verification()}

    # ---------------- who
    def address(self, prefix="") -> dict:
        ask = lambda key: self.asked(prefix + key)
        return {"": {"info": prefix + "flat"}, "ResidenceNo": ask("flat"), "ResidenceName": ask("building"), "RoadOrStreet": ask("road"), "LocalityOrArea": ask("area"), "CityOrTownOrDistrict": ask("city"),
                "StateCode": ask("state"), "CountryCode": INDIA, "PinCode": self.asked(prefix + "pin", _number(self.given.get(prefix + "pin")))}

    def person(self, aadhaar):
        g, client = self.given, self.c.client
        different = g.get("second_address")
        return {"": {"info": "last_name"},
                "AssesseeName": {"FirstName": self.asked("first_name"), "MiddleName": self.asked("middle_name"), "SurNameOrOrgName": self.asked("last_name")},
                "PAN": Leaf(client.pan, {"client": "pan"}),
                "Address": {**self.address(), "CountryCodeMobile": int(INDIA), "MobileNo": self.asked("mobile", _number(g.get("mobile"))), "EmailAddress": self.asked("email")},
                "SecondaryAdd": self.asked("second_address", {True: "N", False: "Y"}.get(different)),
                "AlternateAddress": self.address("alt_") if different else None,
                "DOB": Leaf(client.date_of_birth.isoformat(), {"client": "date_of_birth"}), "EmployerCategory": self.employment(), "AadhaarCardNo": Leaf(aadhaar, {"client": "aadhaar"})}

    def employment(self):
        paid = [b for b in self.rows("employer") if self.r.values.get(("total_salary", b.id), ZERO)]
        if not paid:
            return "NA"
        first = max(paid, key=lambda b: self.r.values[("total_salary", b.id)])
        return Leaf(EMPLOYER.get(first.meta.get("employer_category") or "other"), self.at(first)("employer_category"))

    def filing(self):
        c, g = self.c, self.given
        yes = lambda key: "Y" if g.get(key) else "N"
        seventh = bool(g.get("seventh_proviso"))
        amounts = [(n, g.get(key), key) for n, key in (("1", "tds_25000"), ("2", "savings_deposits")) if g.get(key)] if seventh else []
        correction = c.filing_section == "139(5)"
        rep = {"": {"info": "rep_name"}, "RepName": self.asked("rep_name"), "RepEmailID": self.asked("rep_email"), "CountryCodeRepMobileNo": int(INDIA),
               "RepMobileNo": self.asked("rep_mobile", _number(g.get("rep_mobile")))}
        out = {"": {"header": "filing_section"}, "ReturnFileSec": Leaf(SECTION_CODES.get(c.filing_section), {"header": "filing_section"}), "OptOutNewTaxRegime": "Y" if self.old else "N",
               "SeventhProvisio139": self.asked("seventh_proviso", "Y" if seventh else "N")}
        if seventh:
            out |= {"IncrExpAggAmt2LkTrvFrgnCntryFlg": yes("travel_amount"), "AmtSeventhProvisio139ii": self.asked("travel_amount", _number(g.get("travel_amount"))),
                    "IncrExpAggAmt1LkElctrctyPrYrFlg": yes("electricity_amount"), "AmtSeventhProvisio139iii": self.asked("electricity_amount", _number(g.get("electricity_amount"))),
                    "clauseiv7provisio139i": "Y" if amounts else "N",
                    "clauseiv7provisio139iDtls": [{"clauseiv7provisio139iNature": n, "clauseiv7provisio139iAmount": self.asked(key, _number(amount))} for n, amount, key in amounts] or None}
        if correction:
            out |= {"ReceiptNo": Leaf(c.original_ack_no, {"header": "original_ack_no"}),
                    "OrigRetFiledDate": Leaf(c.original_filing_date and c.original_filing_date.isoformat(), {"header": "original_filing_date"})}
        return {**out, "AsseseeRepFlg": self.asked("representative", yes("representative")), "AssesseeRep": rep if g.get("representative") else None,
                "ItrFilingDueDate": self.e.due_date().isoformat()}

    def verification(self):
        return {"": {"info": "verifier_name"}, "Declaration": {"AssesseeVerName": self.asked("verifier_name"), "FatherName": self.asked("father_name"), "AssesseeVerPAN": self.asked("verifier_pan")},
                "Capacity": self.asked("capacity"), "Place": self.asked("place")}

    # ---------------- income
    def nature(self, section: str) -> str:
        """The form's code of an exemption u/s 10. "" where the document did not say the section: the form cannot take it."""
        if section.startswith("10(14)"):
            return section.split("-")[0] + ("" if self.old else "(115BAC)")
        return {"10(10B)": "10(10B)(i)", "other": ""}.get(section, section)

    def salary(self) -> dict:
        parts, exempt = [ZERO, ZERO, ZERO], {}
        for block in self.rows("employer"):
            for row in (r for key in SALARY_ROUTES for r in self.rows(key, block)):
                out = self.out(row)
                parts = [a + Decimal(out.get(k) or 0) for a, k in zip(parts, ("s17_1", "s17_2", "s17_3"))]
                for x in out.get("exemption_lines", []):
                    if x["amount"]:
                        nature = self.nature(x["section"])
                        amount, place = exempt.get(nature, (ZERO, self.at(row)()))
                        exempt[nature] = (amount + x["amount"], place)
            parts[0] += sum((self.counted(r) for r in self.rows("pension", block)), ZERO)
        s1, s2, s3 = map(rupees, parts)
        gross, free = s1 + s2 + s3, sum(rupees(a) for a, _ in exempt.values())
        std, ent, pt = (rupees(self.total(k)) for k in ("std_deduction", "ent_allowance_total", "tax_on_employment"))
        here = self.on("salaries")
        return {
            "GrossSalary": Leaf(gross, here), "Salary": Leaf(s1, here), "PerquisitesValue": Leaf(s2, here), "ProfitsInSalary": Leaf(s3, here),
            "AllwncExemptUs10": {"AllwncExemptUs10Dtls": [{"": p, "SalNatureDesc": nature, "SalOthAmount": rupees(a)} for nature, (a, p) in exempt.items()], "TotalAllwncExemptUs10": free} if exempt else None,
            "NetSalary": Leaf(gross - free, here), "DeductionUs16": Leaf(std + ent + pt, self.on("std_deduction")), "DeductionUs16ia": Leaf(std, self.on("std_deduction")),
            "EntertainmentAlw16ii": Leaf(ent, self.on("ent_allowance_total")) if ent else None, "ProfessionalTaxUs16iii": Leaf(pt, self.on("tax_on_employment")) if pt else None,
            "IncomeFromSal": Leaf(max(gross - free - std - ent - pt, 0), here)}

    def properties(self) -> tuple[list, int]:
        """The houses one by one. Interest on self-occupied houses is what the limit for all of them together leaves."""
        left = -self.total("sop_interest_allowed")
        houses = []
        for letter, key, p in (("S", "sop", "sop"), ("L", "letout", "lo"), ("D", "deemed", "dlo")):
            for block in self.rows(key):
                v = lambda name: self.r.values.get((f"{p}_{name}", block.id), ZERO)
                here, meta = self.at(block), block.meta
                interest = v("interest")
                if letter == "S":
                    interest = min(interest, left)
                    left -= interest
                unpaid = next((rupees(self.r.outputs.get(row.id, {}).get("unrealised") or 0) for row in self.rows(f"{p}_gav", block)), 0)  # typed in the house property form
                gav, municipal, nav, std, arrears = (rupees(v(k)) for k in ("gav", "municipal", "nav", "std", "arrears"))
                loans, paid = self.loans_24b(block, p, interest)
                share = Decimal(str(meta.get("share_pct") or 100))
                income = nav - std - paid + arrears
                shared = share < 100
                houses.append({
                    "": here(), "HPSNo": len(houses) + 1,
                    "AddressDetailWithZipCode": {"AddrDetail": Leaf(str(meta.get("address") or "")[:50], here("address")), "CityOrTownOrDistrict": Leaf(meta.get("city"), here("city")),
                                                 "StateCode": Leaf(meta.get("state"), here("state")), "CountryCode": INDIA, "PinCode": Leaf(_number(meta.get("pin")), here("pin"))},
                    "PropertyOwner": Leaf(meta.get("owner") or "SE", here("owner")), "PropCoOwnedFlg": Leaf("YES" if shared else "NO", here("share_pct")),
                    "AsseseeShareProperty": Leaf(float(share) if share % 1 else int(share), here("share_pct")),
                    "CoOwners": [{"": {**here(), "form": {"table": "co_owners", "index": n, "field": "name"}}, "CoOwnersSNo": n + 1, "NameCoOwner": x.get("name"), "PAN_CoOwner": str(x.get("pan") or "").upper(),
                                  "PercentShareProperty": float(x.get("share") or 0)} for n, x in enumerate(meta.get("co_owners") or [])] or None if shared else None,
                    "ifLetOut": letter,
                    "TenantDetails": [{"TenantSNo": 1, "NameofTenant": Leaf(meta["tenant_name"], here("tenant_name")), "PANofTenant": Leaf(meta.get("tenant_pan"), here("tenant_pan"))}]
                    if letter == "L" and meta.get("tenant_name") else None,
                    "Rentdetails": {"AnnualLetableValue": gav + unpaid, "RentNotRealized": unpaid or None, "LocalTaxes": municipal, "TotalUnrealizedAndTax": unpaid + municipal, "BalanceALV": Leaf(gav - municipal), "AnnualOfPropOwned": nav,
                                    "ThirtyPercentOfBalance": std, "IntOnBorwCap": paid, "Section24B": loans, "TotalDeduct": std + paid, "ArrearsUnrealizedRentRcvd": arrears or None, "IncomeOfHP": income}})
        return houses, sum(h["Rentdetails"]["IncomeOfHP"] for h in houses)

    def loans_24b(self, block, p, limit) -> tuple[dict | None, int]:
        rows, left = [], limit
        for row in self.rows(f"{p}_interest", block):
            for n, loan, amount in self.lines(row, "loans"):
                amount = min(amount, left)
                left -= amount
                if amount > 0:
                    rows.append({**self.loan(row, "loans", n, loan, "sanctioned_on"), "InterestUs24B": rupees(amount)})
        total = sum(r["InterestUs24B"] for r in rows)
        return ({"Section24BDtls": rows, "TotalInterestUs24B": total} if rows else None), total

    def loan(self, row, table, n, x, taken="taken_on") -> dict:
        f = self.at(row, table, n)
        day = x.get(taken)
        return {"": f("lender"), "LoanTknFrom": Leaf(x.get("lender_kind"), f("lender_kind")), "BankOrInstnName": Leaf(x.get("lender"), f("lender")), "LoanAccNoOfBankOrInstnRefNo": Leaf(x.get("account"), f("account")),
                "DateofLoan": Leaf(day.isoformat() if day else None, f(taken)), "TotalLoanAmt": Leaf(rupees(x["loan"]) if x.get("loan") else None, f("loan")),
                "LoanOutstndngAmt": Leaf(rupees(x["outstanding"]) if x.get("outstanding") is not None else None, f("outstanding"))}

    def other_sources(self) -> tuple[dict, int]:
        named: dict = {}  # the form takes each of its own natures once
        others = []

        def add(nature, amount, place, **more):
            if not amount:
                return
            if nature == "OTH":
                others.append({"": place, "OthSrcNatureDesc": nature, "OthSrcOthNatOfInc": more["description"][:125], "OthSrcOthAmount": rupees(amount)})
            elif nature in named:
                named[nature]["OthSrcOthAmount"] += rupees(amount)
            else:
                named[nature] = {"": place, "OthSrcNatureDesc": nature, "OthSrcOthAmount": rupees(amount), **more}

        for row in self.rows("os_bank_interest"):
            kinds = self.out(row).get("by_kind", {})
            savings = kinds.get("savings", ZERO)
            add("SAV", savings, self.at(row)())
            add("IFD", sum(kinds.values(), ZERO) - savings, self.at(row)())
        for row in self.rows("os_interest"):
            kinds = self.out(row).get("by_kind") or {"other": self.counted(row)}
            add("TAX", kinds.get("refund", ZERO), self.at(row)())
            add("OTH", sum(kinds.values(), ZERO) - kinds.get("refund", ZERO), self.at(row)(), description="Other interest")
        pension = sum((Decimal(self.out(r).get("gross") or 0) for r in self.rows("os_family_pension")), ZERO)
        less = rupees(sum((Decimal(self.out(r).get("deduction") or 0) for r in self.rows("os_family_pension")), ZERO))
        for row in self.rows("os_family_pension")[:1]:
            add("FAP", pension, self.at(row)())
        for row in self.rows("os_dividends"):
            add("DIV", self.counted(row), self.at(row)(), DividendInc={"DateRange": self.by_quarter(row)})
        for key, nature in PF_INTEREST.items():
            for row in self.rows(key):
                add(nature, self.counted(row), self.at(row)())
        for key, words in OTHER_INCOME.items():
            for row in self.rows(key):
                add("OTH", self.counted(row), self.at(row)(), description=(row.description or words))
        entries = [*named.values(), *others]
        total = sum(x["OthSrcOthAmount"] for x in entries)
        return {"IncomeOthSrc": Leaf(total - less, self.on("other_sources")), "OthersInc": {"OthersIncDtlsOthSrc": entries} if entries else None,
                "DeductionUs57iia": less or None}, total - less

    def by_quarter(self, row) -> dict:
        """Dividends by the instalment they arose before. One without a date is in none, so the breakup falls short of the total."""
        ends = [self.e.instalment_date(q) for q in QUARTERS] + [self.year_end]
        sums = [ZERO] * len(ends)
        for d in self.out(row).get("dated", []):
            day = dt.date.fromisoformat(d["date"])
            n = next((n for n, end in enumerate(ends) if day <= end), None)
            if n is not None:
                sums[n] += Decimal(d["amount"])
        return dict(zip(("Upto15Of6", "Upto15Of9", "Up16Of9To15Of12", "Up16Of12To15Of3", "Up16Of3To31Of3"), map(rupees, sums)))

    def gains(self) -> dict | None:
        rows = [r for r in self.rows("ltcg_112a") if self.out(r).get("items")]
        if not self.total("ltcg_112a") and not rows:
            return None
        sale = gain = 0
        for row in rows:
            for n, x, amount in self.lines(row, "scrips"):
                sale, gain = sale + rupees(x["sale"]), gain + rupees(amount)
        gain = gain if rows else rupees(self.total("ltcg_112a"))
        return {"": self.on("ltcg_112a"), "TotSaleCnsdrn": sale or gain, "TotCstAcqisn": (sale or gain) - gain, "LongCap112A": Leaf(gain, self.on("ltcg_112a"))}

    def exempt_income(self) -> dict | None:
        entries: dict = {}
        others = []
        for row in self.rows("exempt_income"):
            for n, x, amount in self.lines(row):
                category, sub = EXEMPT[x["nature"]]
                f = self.at(row, "items", n)
                if not amount or x["nature"] == "agri" and self.total("agri_income"):
                    continue
                if sub is None:
                    others.append({"": f("description"), "Category": category, "Description": x["description"] or "Other exempt income", "OthAmount": rupees(amount)})
                elif sub in entries:
                    entries[sub]["OthAmount"] += rupees(amount)
                else:
                    entries[sub] = {"": f("amount"), "Category": category, "SubCategory": sub, "OthAmount": rupees(amount)}
        if self.total("agri_income"):
            entries["10(1)"] = {"": self.on("agri_income"), "Category": "AGRI", "SubCategory": "10(1)", "OthAmount": rupees(self.total("agri_income"))}
        found = [*entries.values(), *others]
        return {"ExemptIncAgriOthUs10Dtls": found, "ExemptIncAgriOthUs10Total": sum(x["OthAmount"] for x in found)} if found else None

    # ---------------- deductions under Chapter VI-A
    def deductions(self) -> tuple[dict, dict, dict]:
        """(as entered, as allowed, the schedules behind them). The rows of one section are joined, see joined.py."""
        listed = {key: [r for r in items_of(self.e, key) if self.counted(r) or r.value] for key in {**GROUP_80CCE, **DEDUCTIONS}}
        tags = [*GROUP_80CCE.values(), *DEDUCTIONS.values()]
        entered, allowed = {t: 0 for t in tags}, {t: 0 for t in tags}
        places: dict = {}
        left = rupees(self.total("group_80cce"))
        for key, tag in {**GROUP_80CCE, **DEDUCTIONS}.items():
            rows, counted = self.rows(key), rupees(self.total(key))
            raw = rupees(sum((self.r.entered.get(r.id) or ZERO for r in rows), ZERO))
            if key in GROUP_80CCE:
                counted = min(counted, left)
                left -= counted
            new = [(rupees(self.counted(r)), rupees(r.value) if key in AS_PAID else 0) for r in listed[key]]
            allowed[tag] = counted + sum(a for a, _ in new)
            entered[tag] = max(raw, counted) + sum(max(a, paid) for a, paid in new)
            places[tag] = self.at((rows or listed[key])[0])() if rows or listed[key] else self.on(key)
        total = min(sum(allowed.values()), rupees(self.total("via_total")))
        put = lambda values, whole: {**{t: Leaf(v, places[t]) for t, v in values.items()}, "TotalChapVIADeductions": Leaf(whole, self.on("chapter_via"))}
        user, more, schedules = put(entered, sum(entered.values())), {}, {}
        for key in ("d_80ccc", "d_80ccd1", "d_80ccd1b", "d_80ddb", "d_80gg", "d_80c", "d_80d", "d_80dd", "d_80u", "d_80e", "d_80ee", "d_80eea", "d_80eeb", "d_80g", "d_80gga", "d_80ggc"):
            rows = [r for r in self.rows(key) if self.counted(r) or self.r.entered.get(r.id)]
            for row in [Claim(self, key, rows, listed[key])] if listed[key] else rows:
                getattr(self, "of" + key[1:])(row, more, schedules)
        return {**user, **more}, put(allowed, total), schedules

    def of_80ccc(self, row, more, schedules):
        more["PensionContribution80CCC"] = [{"TypeofIdentifier": "OTHPRAN", "NameofIdentifier": Leaf(x.get("policy"), self.at(row, "items", n)("policy")), "Amount": rupees(a)}
                                            for n, x, a in self.lines(row)]

    def of_80ccd1(self, row, more, schedules):
        numbers = more.setdefault("PRANDtls", [])
        known = {x["PRANNum"].value for x in numbers}
        for n, x, _ in self.lines(row):
            number = str(x.get("pran") or "").replace(" ", "")
            if number not in known:
                known.add(number)
                numbers.append({"PRANNum": Leaf(number, self.at(row, "items", n)("pran"))})

    of_80ccd1b = of_80ccd1

    def of_80ddb(self, row, more, schedules):
        d, f = self.details(row), self.at(row)
        more |= {"Section80DDBUsrType": Leaf("2" if d["patient_senior"] else "1", f("patient_senior")), "NameOfSpecDisease80DDB": Leaf(d["disease"], f("disease"))}

    def of_80gg(self, row, more, schedules):
        more["Form10BAAckNum"] = Leaf(self.details(row)["form_10ba_ack"], self.at(row)("form_10ba_ack"))

    def of_80c(self, row, more, schedules):
        rows = [{"Amount": rupees(a), "IdentificationNo": Leaf(str(x.get("description") or "")[:50], self.at(row, "items", n)("description"))} for n, x, a in self.lines(row) if a]
        schedules["Schedule80C"] = {"Schedule80CDtls": rows, "TotalAmt": sum(x["Amount"] for x in rows)}

    def of_80d(self, row, more, schedules):
        d, sides = self.details(row), self.out(row).get("sides", {})
        names = {  # side, senior -> allowed, premium, policies, check-up, medical
            ("self", False): ("SelfAndFamily", "HealthInsPremSlfFam", "Sec80DSelfFamHIDtls", "PrevHlthChckUpSlfFam", None),
            ("self", True): ("SelfAndFamilySeniorCitizen", "HlthInsPremSlfFamSrCtzn", "Sec80DSelfFamSrCtznHIDtls", "PrevHlthChckUpSlfFamSrCtzn", "MedicalExpSlfFamSrCtzn"),
            ("parents", False): ("Parents", "HlthInsPremParents", "Sec80DParentsHIDtls", "PrevHlthChckUpParents", None),
            ("parents", True): ("ParentsSeniorCitizen", "HlthInsPremParentsSrCtzn", "Sec80DParentsSrCtznHIDtls", "PrevHlthChckUpParentsSrCtzn", "MedicalExpParentsSrCtzn")}
        out = {"": self.at(row)()}
        for who, flag, none in (("self", "SeniorCitizenFlag", "S"), ("parents", "ParentsSeniorCitizenFlag", "P")):
            side = sides.get(who) or {}
            if not any(side.get(k) for k in ("premium", "preventive", "medical")):
                out[flag] = none
                continue
            out[flag] = "Y" if side["senior"] else "N"
            allowed, premium, policies, checkup, medical = names[who, side["senior"]]
            out[allowed], out[premium], out[checkup] = rupees(side["allowed"]), rupees(side["premium"]), rupees(side["preventive"])
            if medical:
                out[medical] = rupees(side["medical"])
            paid = [(n, i) for n, i in enumerate(d["items"]) if i["kind"] == f"{who}_premium" and i["amount"]]
            if paid:
                box = lambda n: self.at(row, "items", n)
                out[policies] = {"Sch80DInsDtls": [{"InsurerName": Leaf(i["insurer"], box(n)("insurer")), "PolicyNo": Leaf(i["policy"], box(n)("policy")), "HealthInsAmt": rupees(i["amount"])} for n, i in paid],
                                 "TotalPayments": sum(rupees(i["amount"]) for _, i in paid)}
        out["EligibleAmountOfDedn"] = rupees(self.counted(row)) if isinstance(row, Claim) else rupees(self.total("d_80d"))
        schedules["Schedule80D"] = {"Sec80DSelfFamSrCtznHealth": out}

    def disability(self, row) -> dict:
        d, f = self.details(row), self.at(row)
        return {"": f(), "NatureOfDisability": "2" if d["severity"] == "severe" else "1", "TypeOfDisability": Leaf(d["nature"], f("nature")), "DeductionAmount": rupees(self.counted(row)),
                "Form10IAAckNum": Leaf(d["form_10ia"], f("form_10ia")), "UDIDNum": Leaf(d["udid"], f("udid"))}

    def of_80dd(self, row, more, schedules):
        d, f = self.details(row), self.at(row)
        schedules["Schedule80DD"] = {**self.disability(row), "DependentType": Leaf(d["relation"], f("relation")), "DependentPan": Leaf(d["dependant_pan"].upper(), f("dependant_pan")),
                                     "DependentAadhaar": Leaf(d.get("aadhaar"), f("aadhaar"))}

    def of_80u(self, row, more, schedules):
        schedules["Schedule80U"] = self.disability(row)

    def loan_schedule(self, row, section, taken, **extra) -> dict:
        rows = [{**self.loan(row, "items", n, x, taken), **{tag: Leaf(x.get(field), self.at(row, "items", n)(field)) for tag, field in extra.items()}, f"Interest{section}": rupees(a)}
                for n, x, a in self.lines(row) if a]
        return {f"Schedule{section}Dtls": rows, f"TotalInterest{section}": sum(x[f"Interest{section}"] for x in rows)}

    def of_80e(self, row, more, schedules):
        schedules["Schedule80E"] = self.loan_schedule(row, "80E", "taken_on")

    def of_80ee(self, row, more, schedules):
        schedules["Schedule80EE"] = self.loan_schedule(row, "80EE", "sanctioned_on")

    def of_80eea(self, row, more, schedules):
        values = [(n, x["stamp_value"]) for n, x, a in self.lines(row) if a]
        n, value = max(values, key=lambda v: v[1], default=(0, ZERO))
        schedules["Schedule80EEA"] = {"PropStmpDtyVal": Leaf(rupees(value) or None, self.at(row, "items", n)("stamp_value")), **self.loan_schedule(row, "80EEA", "sanctioned_on")}

    def of_80eeb(self, row, more, schedules):
        schedules["Schedule80EEB"] = self.loan_schedule(row, "80EEB", "sanctioned_on", VehicleRegNo="vehicle")

    def donee_address(self, row, table, n, x) -> dict:
        f = self.at(row, table, n)
        return {"AddrDetail": Leaf(x["address"], f("address")), "CityOrTownOrDistrict": Leaf(x["city"], f("city")), "StateCode": Leaf(x["state"], f("state")), "PinCode": Leaf(_number(x["pin"]), f("pin"))}

    def of_80g(self, row, more, schedules):
        """One entry for each donee in each class, whichever way the money went. The deduction of a class is shared out over its
        donees, the last of them taking the rounding."""
        out, allowed = {"": self.at(row)()}, self.out(row).get("allowed", {})
        whole = [0, 0, 0]
        for kind, (block, total, eligible_total) in DONATIONS.items():
            donees: dict = {}
            for n, x, eligible in self.lines(row, "donations"):
                if x["kind"] == kind and x["amount"]:
                    who = donees.setdefault(x["donee_pan"].upper() or x["donee"], {"n": n, "x": x, "cash": 0, "other": 0, "eligible": ZERO})
                    who["cash" if x["mode"] == "cash" else "other"] += rupees(x["amount"])
                    who["eligible"] += eligible
                    if x["mode"] != "cash":
                        who["bank"] = (n, x)
            if not donees:
                continue
            target, base = rupees(allowed.get(kind, ZERO)), sum((w["eligible"] for w in donees.values()), ZERO)
            rows, given = [], 0
            for last, w in ((w is list(donees.values())[-1], w) for w in donees.values()):
                share = target - given if last else rupees(target * w["eligible"] / base) if base else 0
                given += share
                x, f = w["x"], self.at(row, "donations", w["n"])
                bank_n, bank = w.get("bank", (w["n"], {}))
                g = self.at(row, "donations", bank_n)
                rows.append({"": f("donee"), "DoneeWithPanName": Leaf(x["donee"], f("donee")), "DoneePAN": Leaf(x["donee_pan"].upper(), f("donee_pan")), "AddressDetail": self.donee_address(row, "donations", w["n"], x),
                             "DonationAmtCash": w["cash"], "DonationAmtOtherMode": w["other"], "TransactionRefNum": Leaf(bank.get("reference"), g("reference")),
                             "IFSCCode": Leaf(str(bank.get("ifsc") or "").upper(), g("ifsc")), "DonationAmt": w["cash"] + w["other"], "EligibleDonationAmt": share})
            sums = [sum(r[k] for r in rows) for k in ("DonationAmtCash", "DonationAmtOtherMode", "EligibleDonationAmt")]
            whole = [a + b for a, b in zip(whole, sums)]
            out[block] = {"DoneeWithPan": rows, f"Tot{total}Cash": sums[0], f"Tot{total}OtherMode": sums[1], f"Tot{total}": sums[0] + sums[1], f"TotEligible{eligible_total}": sums[2]}
        schedules["Schedule80G"] = {**out, "TotalDonationsUs80GCash": whole[0], "TotalDonationsUs80GOtherMode": whole[1], "TotalDonationsUs80G": whole[0] + whole[1], "TotalEligibleDonationsUs80G": whole[2]}

    def of_80gga(self, row, more, schedules):
        rows = []
        for n, x, amount in self.lines(row):
            f, cash = self.at(row, "items", n), x["mode"] == "cash"
            rows.append({"": f("donee"), "RelevantClauseUndrDedClaimed": Leaf(x["clause"], f("clause")), "NameOfDonee": Leaf(x["donee"], f("donee")), "AddressDetail": self.donee_address(row, "items", n, x),
                         "DoneePAN": Leaf(x["pan"].upper(), f("pan")), "DonationAmtCash": rupees(x["amount"]) if cash else 0, "DonationAmtOtherMode": 0 if cash else rupees(x["amount"]),
                         "DonationAmt": rupees(x["amount"]), "EligibleDonationAmt": rupees(amount)})
        schedules["Schedule80GGA"] = {"DonationDtlsSciRsrchRuralDev": rows, **self.sums(rows, "80GGA")}

    def of_80ggc(self, row, more, schedules):
        rows = []
        for n, x, amount in self.lines(row):
            f, cash = self.at(row, "items", n), x["mode"] == "cash"
            rows.append({"": f("party"), "DonationDate": Leaf(x["paid_on"] and x["paid_on"].isoformat(), f("paid_on")), "DonationAmtCash": rupees(x["amount"]) if cash else 0,
                         "DonationAmtOtherMode": 0 if cash else rupees(x["amount"]), "TransactionRefNum": Leaf(x["reference"], f("reference")), "IFSCCode": Leaf(x["ifsc"].upper(), f("ifsc")),
                         "DonationAmt": rupees(x["amount"]), "EligibleDonationAmt": rupees(amount), "PoliticalPartyName": Leaf(x["party"], f("party")), "PoliticalPartyPAN": Leaf(x["pan"].upper(), f("pan"))})
        schedules["Schedule80GGC"] = {"Schedule80GGCDetails": rows, **self.sums(rows, "80GGC")}

    @staticmethod
    def sums(rows, section) -> dict:
        add = lambda k: sum(r[k] for r in rows)
        return {f"TotalDonationAmtCash{section}": add("DonationAmtCash"), f"TotalDonationAmtOtherMode{section}": add("DonationAmtOtherMode"), f"TotalDonationsUs{section}": add("DonationAmt"),
                f"TotalEligibleDonationAmt{section}": add("EligibleDonationAmt")}

    # ---------------- tax and taxes paid
    def tax(self) -> dict:
        at = self.on
        tax, rebate, cess, relief = (rupees(v) for v in (self.total("tax_normal") + self.total("tax_112a"), self.total("rebate_87a"), self.total("cess"), self.total("relief_total")))
        a, b, c, f, i = (rupees(self.total(k)) for k in ("interest_234a", "interest_234b", "interest_234c", "fee_234f", "fee_234i"))
        gross = tax - rebate + cess
        extra = a + b + c + f + i
        self.whole = gross - relief + extra
        return {"TotalTaxPayable": Leaf(tax, at("tax_normal")), "Rebate87A": Leaf(rebate, at("rebate_87a")), "TaxPayableOnRebate": Leaf(tax - rebate, at("tax_after_rebate")), "EducationCess": Leaf(cess, at("cess")),
                "GrossTaxLiability": Leaf(gross, at("tax_on_total_income")), "Section89": Leaf(relief, at("relief_total")), "NetTaxLiability": Leaf(gross - relief, at("net_tax_liability")),
                "TotalIntrstPay": Leaf(extra, at("net_tax_payable")),
                "IntrstPay": {"IntrstPayUs234A": Leaf(a, at("interest_234a")), "IntrstPayUs234B": Leaf(b, at("interest_234b")), "IntrstPayUs234C": Leaf(c, at("interest_234c")),
                              "LateFilingFee234F": Leaf(f, at("fee_234f")), "FeeFurnish234I": Leaf(i, at("fee_234i")) if i else None},
                "TotTaxPlusIntrstPay": Leaf(self.whole, at("net_tax_payable"))}

    def paid(self) -> tuple[dict, dict, dict]:
        """(taxes paid, refund with the bank accounts, the schedules of TDS, TCS and challans)."""
        year = str(self.year_end.year - 1)
        who = lambda tan, name: {"TAN": tan, "EmployerOrDeductorOrCollecterName": name}
        salary, other, tcs, challans = [], [], [], []
        for block in self.rows("employer"):
            cut, f = rupees(sum((self.counted(r) for r in self.rows("tds_salary", block)), ZERO)), self.at(block)
            if cut:
                salary.append({"": f("name"), "EmployerOrDeductorOrCollectDetl": who(Leaf(block.meta.get("tan"), f("tan")), Leaf(block.meta.get("name"), f("name"))),
                               "IncChrgSal": max(rupees(self.r.values.get(("total_salary", block.id), ZERO)), 0), "TotalTDSSal": cut})
        for row in self.rows("tds_tcs"):
            for n, x in enumerate(self.details(row)["entries"]):
                if not x["claimed"] or x["claim_ay"] and x["claim_ay"] != self.c.ay:
                    continue
                f = self.at(row, "entries", n)
                whom = who(Leaf(x["tan"], f("tan")), Leaf(x["name"], f("name")))
                if x["section"] == "206C":
                    tcs.append({"": f("tan"), "EmployerOrDeductorOrCollectDetl": whom, "AmtTaxCollected": rupees(x["income"]), "CollectedYr": year, "TotalTCS": rupees(x["tds"]), "AmtTCSClaimedThisYear": rupees(x["claimed"])})
                else:
                    other.append({"": f("tan"), "EmployerOrDeductorOrCollectDetl": whom, "TDSSection": Leaf(TDS_SECTIONS.get(x["section"]), f("section")), "AmtForTaxDeduct": rupees(x["income"]), "DeductedYr": year,
                                  "TotTDSOnAmtPaid": rupees(x["tds"]), "ClaimOutOfTotTDSOnAmtPaid": rupees(x["claimed"])})
        advance = self_paid = 0
        for key, table in (("advance_tax", "items"), ("sa_tax", "challans")):
            for row in self.rows(key):
                entries = self.details(row)[table] if self.e.schedules.get(row.id) else [{"amount": row.value or ZERO}]
                for n, x in enumerate(e for e in entries if e["amount"]):
                    f = self.at(row, table, n)
                    challans.append({"": f("bsr"), "BSRCode": Leaf(x.get("bsr"), f("bsr")), "DateDep": Leaf(x["date"].isoformat() if x.get("date") else None, f("date")),
                                     "SrlNoOfChaln": Leaf(_number(x.get("serial")), f("serial")), "Amt": rupees(x["amount"])})
                    advance, self_paid = (advance + rupees(x["amount"]), self_paid) if key == "advance_tax" else (advance, self_paid + rupees(x["amount"]))
        t1, t2, t3 = sum(x["TotalTDSSal"] for x in salary), sum(x["ClaimOutOfTotTDSOnAmtPaid"] for x in other), sum(x["AmtTCSClaimedThisYear"] for x in tcs)
        payable = rupees(self.total("balance_payable"))
        taxes = {
            "TDSonSalaries": {"TDSonSalary": salary, "TotalTDSonSalaries": t1} if salary else None, "TDSonOthThanSals": {"TDSonOthThanSal": other, "TotalTDSonOthThanSals": t2} if other else None,
            "ScheduleTCS": {"TCS": tcs, "TotalSchTCS": t3} if tcs else None, "TaxPayments": {"TaxPayment": challans, "TotalTaxPayments": advance + self_paid} if challans else None,
            "ScheduleEA10_13A": self.house_rent()}
        paid = {"TaxesPaid": {"AdvanceTax": Leaf(advance, self.on("advance_tax")), "TDS": Leaf(t1 + t2, self.on("tds_tcs")), "TCS": Leaf(t3, self.on("tds_tcs")), "SelfAssessmentTax": Leaf(self_paid, self.on("sa_tax")),
                              "TotalTaxesPaid": Leaf(advance + self_paid + t1 + t2 + t3, self.on("total_prepaid"))}, "BalTaxPayable": Leaf(max(payable, 0), self.on("balance_payable"))}
        bank = lambda n, x: {"": {"info": "banks", "index": n, "field": "ifsc"}, **{tag: self.asked("banks", x.get(field), index=n, field=field) for tag, field in (
            ("IFSCCode", "ifsc"), ("BankName", "bank"), ("BankAccountNo", "account"), ("AccountType", "type"))}, "UseForRefund": self.asked("banks", "true" if x.get("refund") else "false", index=n, field="refund")}
        refund = {"RefundDue": Leaf(max(-payable, 0), self.on("balance_payable")),
                  "BankAccountDtls": {"": {"info": "banks"}, "AddtnlBankDetails": [bank(n, x) for n, x in enumerate(self.given.get("banks") or [])]}}
        return paid, refund, taxes

    def house_rent(self) -> dict | None:
        """How the exemption u/s 10(13A) was worked out, for all employers together. Old regime only."""
        y = yearly_rent(self.e, self.r)
        if y is None:
            return None
        row = y["rows"][0]
        f = self.at(row)
        need = lambda key, field: Leaf(rupees(y[key]) or None, f(field) if row.sheet_node.key == "sal_form16" else f())
        return {"": f(), "Placeofwork": "1" if y["metro"] else "2", "ActlHRARecv": need("received", "hra_received"), "ActlRentPaid": need("rent", "rent_paid"), "DtlsSalUsSec171": rupees(y["salary"]),
                "BasicSalary": need("basic", "basic"), "DearnessAllwnc": rupees(y["salary"] - y["basic"]), "ActlRentPaid10Per": rupees(y["over_10pct"]), "Sal40Or50Per": rupees(y["share"]),
                "EligbleExmpAllwncUs13A": rupees(y["claimed"])}
