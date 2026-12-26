"""
Salary entry routes inside an Employer-N block, and the employer's master fields.

  employer_master  "..." on Employer-N: name, TAN, period, category (government or not), regime payroll used,
                   TDS and professional tax of this employer
  salary_detail    "Salaries, allowances and perquisites": Salary Income, then Allowances, Profit in lieu of salary and
                   Perquisites where they are switched on. Gratuity, car ... open a calculator (calculators.py)
  monthly_table    "Salary as per monthly table": twelve months, feeds a month-wise HRA working
  form16           "Salary: as per Form 16 / Certificate": mirrors Part B so staff read down the PDF and type across
  s89a             "Section 89A - Income from retirement benefit a/c"

Every route writes the same thing: the row's value (taxable salary after s.10 exemptions), so Total salary and the
head total are computed the same way whichever route was used. Exemptions follow the FILING regime at every
recalculation (head_rule), never the regime the employer used.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError

from apps.computation.picker_catalogue import label
from apps.computation.schedule_registry import (
    MONTHS, ZERO, Schedule, amount, boolean, date, get, in_col, in_detail, kind, line, number, over, pick, register, select, shown_if, text,
    to_decimal, with_default,
)
from apps.core.validators import is_valid_pan, is_valid_tan
from apps.filing.itr_fields import STATES

from . import calculators  # registers the level 3 calculators
from . import services as calc

EMPLOYER_CATEGORIES = [["other", "Others (private sector)"], ["government", "Central Government"], ["state", "State Government"],
                       ["psu", "PSU / local authority / statutory body"], ["pensioner_cg", "Pensioner: Central Government"],
                       ["pensioner_sg", "Pensioner: State Government"], ["pensioner_psu", "Pensioner: PSU"], ["pensioner", "Pensioner: others"]]
REGIME_OPTIONS = [["", "Not known"], ["new", "New regime (115BAC)"], ["old", "Old regime (opted out)"]]

# Form 16 Part B exemption lines -> head_rule section that decides if it survives the filing regime
F16_EXEMPTIONS = {
    "lta": "10(5)", "gratuity": "10(10)", "commuted_pension": "10(10A)", "leave": "10(10AA)", "hra": "10(13A)",
    "duty": "10(14)(i)-conveyance", "duty_other": "10(14)(i)-helper", "children": "10(14)(ii)-children",
    "transport": "10(14)(ii)-transport-disabled", "retrenchment": "10(10B)", "vrs": "10(10C)", "ptx": "10(10CC)", "abroad": "10(7)",
    "other": "other",
}
# The short form (the user's form16.js): what 1(a), 1(b) and 1(c) may be broken up into, and item 2 as it is offered
F16_SPLIT = {
    "split_a": [("basic", "Basic salary"), ("da", "Dearness allowance, counts for retirement"), ("da2", "Dearness allowance, does not count for retirement"),
                ("hra", "House rent allowance (HRA)"), ("lta", "Leave travel allowance"), ("edu", "Children education and hostel allowance"),
                ("duty", "Travel or conveyance allowance for duty"), ("trans", "Transport allowance"), ("ent", "Entertainment allowance"),
                ("allow", "Bonus and other taxable allowances"), ("nps", "Employer's contribution to NPS"), ("pen", "Pension"), ("cpen", "Commuted pension"),
                ("grat", "Gratuity"), ("leave", "Leave encashment"), ("arr", "Arrears or advance salary"), ("oth", "Other salary")],
    "split_b": [("house", "House given by employer"), ("car", "Car given by employer"), ("loan", "Interest-free or cheap loan"),
                ("esop", "ESOP or sweat equity shares"), ("epf", "Employer PF, NPS and superannuation above 7.5 lakh"), ("gift", "Gifts"),
                ("meal", "Free meals"), ("school", "School fees paid by employer"), ("help", "Domestic help, gas, electricity, water"),
                ("club", "Club, credit card and holiday expenses"), ("asset", "Use or purchase of employer assets"),
                ("ptx", "Tax on perquisites paid by employer"), ("perq", "Other perquisites")],
    "split_c": [("vrs", "Voluntary retirement compensation"), ("retr", "Retrenchment compensation"), ("pfw", "PF withdrawn before 5 years"),
                ("pils", "Other profits in lieu of salary")],
}
F16_SPLIT_OF = {"split_a": "s17_1", "split_b": "s17_2", "split_c": "s17_3"}
F16_EXEMPTION_OFFER = [
    ("hra", "House rent allowance, 10(13A)"), ("lta", "Leave travel allowance, 10(5)"), ("children", "Children education and hostel, 10(14)(ii)"),
    ("duty", "Travel or conveyance for duty, 10(14)(i)"), ("transport", "Transport, disabled employee, 10(14)(ii)"), ("gratuity", "Gratuity, 10(10)"),
    ("leave", "Leave encashment on retirement, 10(10AA)"), ("commuted_pension", "Commuted pension, 10(10A)"), ("vrs", "Voluntary retirement, 10(10C)"),
    ("retrenchment", "Retrenchment compensation, 10(10B)"), ("ptx", "Tax on perquisites paid by employer, 10(10CC)"),
    ("abroad", "Government posting abroad, 10(7)")]
# kept by earlier forms, no longer offered
F16_EXEMPTION_WORDS = {**dict(F16_EXEMPTION_OFFER), "duty_other": "Helper, academic and uniform allowance, 10(14)(i)", "other": "Any other exemption u/s 10"}
# the employer types of the employer block, in the order and words of the short form
F16_CATEGORIES = [["other", "Private or other"], ["government", "Central Government"], ["state", "State Government"],
                  ["psu", "Public sector company"], ["pensioner", "Pensioner, other"], ["pensioner_cg", "Pensioner, Central Government"],
                  ["pensioner_sg", "Pensioner, State Government"], ["pensioner_psu", "Pensioner, public sector"]]
# box of the form -> what the employer block keeps of it; a form not filled yet opens with what is there
F16_FROM_BLOCK = (("employer_name", "name"), ("tan", "tan"), ("employer_address", "address"), ("employer_category", "employer_category"),
                  ("period_from", "period_from"), ("period_to", "period_to"), ("employer_regime", "employer_regime"))
GOVT = {"government", "state"}
GOVT_ANY = GOVT | {"pensioner_cg", "pensioner_sg"}
YEAR_MONTHS = 12
PIN = re.compile(r"[1-9][0-9]{5}")


def _fy(ay: str):
    """The previous year of an assessment year: AY 2026-27 is 1 April 2025 to 31 March 2026."""
    year = int(ay[:4])
    return dt.date(year - 1, 4, 1), dt.date(year, 3, 31)


def _day(v):
    if isinstance(v, dt.date) or not v:
        return v or None
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _months(start, end) -> int:
    """Calendar months from the month of start to the month of end, both counted."""
    if not start or not end or end < start:
        return 0
    return (end.year - start.year) * 12 + end.month - start.month + 1


def _long(day) -> str:
    return f"{day.day} {day:%B %Y}"


def _round(v) -> Decimal:
    return Decimal(v).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def indian(v) -> str:
    from apps.computation.engine import indian as words
    return words(_round(v))



def _set_linked(row, key: str, value: Decimal | None, source: str):
    """A box left empty clears the row only where a person saw the figure and emptied it. A document without it says nothing."""
    from apps.computation.services import set_row_value
    if value is None and source != "MANUAL":
        return
    set_row_value(row.computation, key, row.parent_row if row.sheet_node.key != "employer" else row, value, source)


def _hra(ctx, months):
    if not ctx.allowed("10(13A)"):
        return ZERO, [], "HRA exemption is not available under the new regime"
    total, working = calc.hra_exemption(months, ctx.param("hra_metro_pct"), ctx.param("hra_nonmetro_pct"),
                                        ctx.param("hra_rent_excess_pct"))
    return total, working, ""


@register
class EmployerMaster(Schedule):
    code = "employer_master"
    title = "Employer details"
    block_master = True

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "Employer", "fields": [
                text("name", "Name of the employer"), text("tan", "TAN"), text("address", "Address"),
                text("city", "City"), select("state", "State", [["", ""], *STATES]), text("pin", "PIN code"),
                date("period_from", "Employed from"), date("period_to", "Employed to"),
                select("employer_category", "Nature of employment", EMPLOYER_CATEGORIES,
                       "Decides gratuity, leave encashment, commuted pension, entertainment allowance and the limit u/s 80CCD(2)"),
                select("employer_regime", "Regime used by payroll (Form 16)", REGIME_OPTIONS,
                       "Recorded only. The return's regime is chosen by the CA on the sheet."),
            ]},
            {"title": "Taxes for this employer", "fields": [
                amount("tds_salary", "Tax deducted at source on salary (Form 16 Part A)"),
                amount("pt_paid", "Professional tax (tax on employment) paid"),
            ]},
            {"title": "Specified employee", "note": "Some facilities are taxed only for a specified employee: a director, a person with 20% of the voting power, "
                "or one whose salary paid in money is above Rs {p:perq_specified_salary_limit}.", "fields": [
                boolean("is_director", "Director of the company"), boolean("has_voting_power", "20% or more of the voting power"),
                select("specified_employee", "Specified employee", SPECIFIED, "'Work it out' uses the two boxes and the salary entered for this employer"),
            ]},
        ]}

    def clean(self, data):
        out = super().clean(data)
        out["tan"] = out["tan"].upper()
        if out["tan"] and not is_valid_tan(out["tan"]):
            raise ValidationError("TAN must be 4 letters, 5 digits, 1 letter (e.g. BLRA12345B).")
        out["pin"] = re.sub(r"\s", "", out["pin"])
        if out["pin"] and not PIN.fullmatch(out["pin"]):
            raise ValidationError("PIN code is 6 digits and does not begin with 0.")
        if out["period_from"] and out["period_to"] and out["period_to"] < out["period_from"]:
            raise ValidationError("Employment 'to' date is before the 'from' date.")
        return out

    def linked(self, data):
        return {"tds_salary": "tds_salary", "pt_paid": "pt_employer"}

    def apply(self, row, data, outputs, user_source="MANUAL"):
        meta = self.to_json({k: v for k, v in data.items() if k not in ("tds_salary", "pt_paid")})
        row.meta = {**row.meta, **meta}
        row.save()
        _set_linked(row, "tds_salary", data["tds_salary"] or None, user_source)
        _set_linked(row, "pt_employer", data["pt_paid"] or None, user_source)

    def inline(self, meta):
        return f"({meta['tan']})" if meta.get("tan") else ""

    def instance_name(self, data):
        return str(data.get("name") or "").strip()


# Allowances: head_rule section that exempts them (None = fully taxable)
ALLOWANCE_SECTION = {
    "academic": "10(14)(i)-academic", "children": "10(14)(ii)-children", "conveyance": "10(14)(i)-conveyance",
    "daily": "10(14)(i)-daily", "helper": "10(14)(i)-helper", "hostel": "10(14)(ii)-hostel", "tour": "10(14)(i)-tour",
    "uniform": "10(14)(i)-uniform",
    "children_1": "10(14)(ii)-children", "children_2": "10(14)(ii)-children", "hostel_1": "10(14)(ii)-hostel", "hostel_2": "10(14)(ii)-hostel",
    "transport_duty": "10(14)(ii)-transport-employee", "foreign": "10(7)",
    **{k: f"10(14)(ii)-{k.replace('_', '-')}" for k in ("counter_insurgency", "active_field", "island", "tribal", "underground")},
}
CHILDREN = {"children_1": 1, "children_2": 2, "hostel_1": 1, "hostel_2": 2}
TRANSPORT_SECTION = {"disabled": "10(14)(ii)-transport-disabled", "none": None}
# Rule 2BB(2): allowances whose monthly limit depends on the place. {row: {choice: (what it says, head_rule section)}}
_limit = lambda key: f"Rs {{p:allow_{key}}} a month"
BY_PLACE = {
    "hilly": {
        "1": (f"Listed places in the North-East, Himachal Pradesh, Uttarakhand / U.P. and J&K ({_limit('hilly_1')})", "10(14)(ii)-hilly-1"),
        "2": (f"Siachen area ({_limit('hilly_2')})", "10(14)(ii)-hilly-2"),
        "3": (f"Any other place at 1,000 metres or more ({_limit('hilly_3')})", "10(14)(ii)-hilly-3")},
    "border": {
        "1": (f"Group I: e.g. Nicobar, North and Middle Andaman, Lakshadweep, Sikkim, Leh, Kinnaur ({_limit('border_1')})", "10(14)(ii)-border-1"),
        "2": (f"Group II: offshore installations, Continental Shelf and EEZ ({_limit('border_2')})", "10(14)(ii)-border-2"),
        "3": (f"Group III: e.g. Arunachal Pradesh, Nagaland, South Andaman, Lunglei ({_limit('border_3')})", "10(14)(ii)-border-3"),
        "4": (f"Group IV: e.g. Aizawl, Manipur, the rest of Tripura, Poonch, Rajouri ({_limit('border_4')})", "10(14)(ii)-border-4"),
        "5": (f"Group V: Jog Falls, Shimoga district ({_limit('border_5')})", "10(14)(ii)-border-5"),
        "6": (f"Group VI: the rest of Himachal Pradesh, Assam and Meghalaya ({_limit('border_6')})", "10(14)(ii)-border-6")},
    "field": {
        "field": (f"Field area ({_limit('field')})", "10(14)(ii)-field"),
        "modified": (f"Modified field area ({_limit('field_modified')})", "10(14)(ii)-field-modified")},
    "altitude": {
        "low": (f"9,000 to 15,000 feet ({_limit('altitude_low')})", "10(14)(ii)-altitude-low"),
        "high": (f"Above 15,000 feet ({_limit('altitude_high')})", "10(14)(ii)-altitude-high")},
}
TO_CONFIRM = "taxed in full until the CA confirms the conditions of the exemption"
NOTES = {  # what a row says beside its figures, besides what its working says
    ("allowances", "judges"): TO_CONFIRM,
    ("allowances", "tribal"): "only for the listed areas of Madhya Pradesh, Tamil Nadu, Uttar Pradesh, Karnataka, Tripura, Assam, West Bengal, Bihar and Odisha",
    ("allowances", "island"): "only for the armed forces in Andaman & Nicobar and Lakshadweep",
    ("s17_3", "early_pf"): "enter the taxable part: its working is still to come",
}
NOT_EXEMPT_NEW = "Not exempt in the new regime"
PROFIT_SECTION = {"retrenchment": "10(10B)", "vrs": "10(10C)"}
S10_SECTION = {**PROFIT_SECTION, "special_10_14": "10(14)(i)-conveyance"}
EXEMPT_PERQ_SECTION = {"abroad": "10(7)", "ltc": "10(5)", "tax_paid": "10(10CC)", "other": None}
# {(list, option): the section that decides whether it is exempt}: what the lists say beside an option (services.picker_offers)
EXEMPTION_OF = {
    **{("salary_detail.allowances", k): s for k, s in ALLOWANCE_SECTION.items()}, ("salary_detail.allowances", "hra"): "10(13A)", ("salary_detail.allowances", "lta"): "10(5)",
    **{("salary_detail.allowances", k): next(iter(places.values()))[1] for k, places in BY_PLACE.items()},
    **{("salary_detail.exempt_perqs", k): s for k, s in EXEMPT_PERQ_SECTION.items() if s},
}
AREA_AND_DUTY = {"transport_duty", "tribal", "underground", "counter_insurgency", "active_field", "island", *BY_PLACE}  # Rule 2BB(2): the CA confirms the place and the post
SPECIFIED = [["", "Work it out"], ["yes", "Yes"], ["no", "No"]]
FULLY_TAXED = {"basic", "da", "unsplit", "own"}  # rows of the salary form whose exemption nobody types over
CALCULATED = {"commuted_pension", "gratuity", "hra", "leave_encashment", "lta"}  # section 10 rows with a calculator
NOT_SALARY_FOR_RULE_3 = ("da_other",)  # allowances that are not "salary" for the value of accommodation

RECEIVED = [["received", "Received"], ["exempt", "Exempt"], ["taxable", "Taxable"], ["section", "Exemption Section", "text"]]
VALUE = [["value", "Value"], ["recovered", "Recovered"], ["net", "Net value"]]


@register
class SalaryDetail(Schedule):
    """Four groups on one form. Salary Income is always there; Allowances, Profit in lieu of salary and Perquisites are
    switched on when there is something to enter. The first three have the columns received | exempt | taxable |
    exemption section; perquisites have value | recovered | net value, less the exempt ones. The section is looked up
    from the row that was picked: nobody types a section code.

    "Exempt under section 10" holds rows of an earlier version of this form that cannot be moved to a group without a
    person looking at them: their receipt was entered in some other row."""
    code = "salary_detail"
    title = "Salaries, allowances and perquisites"

    def schema(self, ctx=None):
        got = lambda name="amount": in_col(amount(name, "Received"), "received")
        plain, spent = kind(got("received")), kind(got("received"), amount("spent", "Actually spent"), section="allowance_duty")
        worked = lambda code, section: kind(in_detail(got("received")), sub=code, section=section)
        perq = kind(text("description", "Details"), in_col(amount("value", "Value")), in_col(amount("recovered", "Recovered from the employee")))
        per_child = kind(got("received"), number("children", "Children"), with_default(number("months", "Months"), 12), section="allowance_personal")
        own = kind(text("own_name", "Name"), got())  # a name the firm added to the list (names.py): fully taxable
        in_gross = boolean("in_gross", "Received amount is already entered above", "Tick if it is included in a group above")
        monthly = lambda *more: kind(got("received"), with_default(number("months", "Months"), 12), *more, section="allowance_personal")
        area = lambda *more: monthly(*more, calculators.CA_BOX)
        by_place = lambda k: area(select("place", "Place", [["", "Choose the place"], *([key, said] for key, (said, _) in BY_PLACE[k].items())]))
        exempt_perq = kind(text("description", "Details"), in_col(amount("amount", "Amount")))
        leave_travel = kind(in_col(amount("amount", "Amount")), select("journey", "Journeys already used", calculators.LtaCalculator.JOURNEYS),
                            select("block", "Block of four years", calculators.LtaCalculator.BLOCKS), amount("cost", "Spent on fares"),
                            amount("fare_limit", "Fare limit of Rule 2B", "Economy air fare, or first class AC rail fare, by the shortest route"), calculators.CA_BOX)
        other_exempt = kind(text("under_section", "Section", "Required"), text("description", "Reason", "Required"), in_col(amount("amount", "Amount")))
        total = lambda key, label: {"key": key, "label": label, "style": "total"}
        # the server fills Exempt; a CA may type another figure over it, with the reason. It holds for the regime it was typed under
        typed = lambda kinds: {k: v if k in FULLY_TAXED else {**v, "fields": [
            *v["fields"], over("exempt_over", "Exempt, as typed"), {**text("exempt_reason", "Reason for the typed exemption"), "beside": True},
            {**text("exempt_regime", "Exemption typed under the regime"), "beside": True}]} for k, v in kinds.items()}
        return {"title": self.title, "sections": [
            {"title": "Salary Income", "picker": pick("s17_1", "salary_detail.s17_1", typed({
                **{k: kind(got()) for k in ("basic", "da", "advance_salary", "arrears", "bonus", "commission_turnover", "rule_11", "nps_employer",
                                            "fees", "leave_salary", "annuity_pension", "gratuity_taxable")},
                "commission": kind(got(), select("turnover", "A fixed % of turnover?", [["", "Not answered"], ["yes", "Yes: counts as salary for HRA"], ["no", "No"]])),
                "abroad": kind(got(), text("country", "Country"), amount("tax_abroad", "Tax paid abroad", "Claimed in 'Relief u/s 90 to 91' on the sheet; Form 67 is needed")),
                "commutation": worked("calc_pension", "commuted_pension"),
                "gratuity": worked("calc_gratuity", "gratuity"),
                "leave_retirement": worked("calc_leave", "leave_encashment"),
                "unsplit": kind(text("note", "Still to be entered"), got()), "own": own,
                "rule_6": kind(amount("contribution", "Employer's contribution to recognised PF for the year", "Above {p:pf_employer_exempt_pct}% of salary is deemed income"),
                               amount("interest", "Interest credited"), number("rate", "Rate of interest (%)", "Interest above {p:pf_interest_exempt_rate}% is deemed income")),
            }), RECEIVED, repeats=("own",), fixed=("basic", "da")), "foot": [total("s17_1", "Total")]},
            {"title": "Allowances", "toggle": "allowances_on", "picker": pick("allowances", "salary_detail.allowances", typed({
                 **{k: spent for k in ("academic", "conveyance", "daily", "helper", "tour", "uniform")},
                 **{k: plain for k in ("da_other", "entertainment", "family", "judges", "medical", "unsplit")},
                 **{k: per_child for k in ("children", "hostel")},
                 **{k: monthly() for k in CHILDREN}, **{k: area() for k in AREA_AND_DUTY if k not in BY_PLACE},
                 **{k: by_place(k) for k in BY_PLACE},
                 "foreign": kind(got("received"), section="perq_abroad"),
                 "hra": kind(got("received"), shown_if(amount("rent_paid", "Rent paid"), "received"),
                             shown_if(select("city", "City", [["other", "Other city ({p:hra_nonmetro_pct}%)"], ["metro", "{t:hra_metro_cities} ({p:hra_metro_pct}%)"]],
                                             "Only these get {p:hra_metro_pct}%: {t:hra_metro_cities}"), "received"),
                             shown_if(text("landlord_name", "Landlord name", "Required when the year's rent is more than Rs {p:rent_landlord_pan_limit}"), "received"),
                             shown_if(text("landlord_pan", "Landlord PAN", "Required when the year's rent is more than Rs {p:rent_landlord_pan_limit}"), "received"),
                             {**boolean("month_wise", "Month-wise", "Where the rent, the salary or the city changed during the year: opens a table of the twelve months, and "
                                        "that table is what counts"), "opens": True},
                             sub="calc_hra_months", section="hra"),
                 "lta": worked("calc_lta", "lta"),
                 "special": kind(text("description", "Description"), got("received")),
                 "transport": kind(got("received"), with_default(number("months", "Months"), 12),
                                   select("employee", "Employee is", [["none", "Not disabled (taxable)"],
                                                                      ["disabled", "Blind, deaf and dumb or orthopaedically handicapped"]]),
                                   section="allowance_personal"),
             }), RECEIVED, repeats=("special",), seed=("hra",)), "foot": [total("allowances", "Total")]},
            {"title": "Profit in lieu of salary", "toggle": "s17_3_on", "picker": pick("s17_3", "salary_detail.s17_3", typed({
                **{k: kind(got()) for k in ("compensation", "keyman", "unrecognised_pf", "pre_post", "early_pf", "unsplit")},
                "other": kind(text("description", "Description"), got()),
                **{k: kind(got(), section=k) for k in ("retrenchment", "vrs")}, "own": own,
            }), RECEIVED, repeats=("other", "own")), "foot": [total("s17_3", "Total")]},
            {"title": "Perquisites", "toggle": "s17_2_on", "picker": pick("s17_2", "salary_detail.s17_2", {
                **{k: perq for k in ("servants", "education", "utilities", "other", "unsplit", "asset_bought", "asset_used", "club",
                                           "esop_deferred", "food", "gifts", "ltc", "insurance", "obligation")},
                "accretion": kind(in_col(amount("value", "Taxable accretion - Rule 3B"))),
                "superannuation": kind(amount("contribution", "Employer's contribution for the year")),
                "retirement_excess": kind(amount("pf", "Employer PF", "Blank = taken from the Rule 6 row"),
                                          amount("nps", "Employer NPS", "Blank = taken from Salary Income"),
                                          amount("superannuation", "Employer superannuation"), by_itself=True),
                "medical": kind(sub="calc_medical"), "transport": kind(sub="calc_transport"),
                "esop": kind(sub="calc_esop"), "loan": kind(sub="calc_loan"), "car": kind(sub="calc_car"),
                "accommodation": kind(sub="calc_accommodation"),
                "own": kind(text("own_name", "Name"), in_col(amount("value", "Value")), in_col(amount("recovered", "Recovered from the employee"))),
            }, VALUE, repeats=("accommodation", "car", "esop", "loan", "medical", "other", "own")), "foot": [total("s17_2", "Total")]},
            {"title": "Less: Exempt Perquisites", "under": "s17_2_on", "picker": pick("exempt_perqs", "salary_detail.exempt_perqs", {
                k: {"other": other_exempt, "ltc": leave_travel}.get(k, exempt_perq) for k in EXEMPT_PERQ_SECTION}, repeats=("other",)), "foot": [total("taxable_perqs", "Taxable Perquisites")]},
            {"title": "Exempt under section 10 (entered earlier)", "legacy": True,
             "note": "Entered in an earlier version of this form. The receipt is in one of the rows above; only the exemption is worked out here.",
             "picker": pick("s10", "salary_detail.s10", {
                 **{k: kind(in_gross, sub=c) for k, c in (("commuted_pension", "calc_pension"), ("gratuity", "calc_gratuity"), ("hra", "calc_hra"),
                                                          ("leave_encashment", "calc_leave"), ("lta", "calc_lta"))},
                 **{k: kind(amount("received", "Compensation received"), with_default(in_gross, True)) for k in PROFIT_SECTION},
                 "special_10_14": kind(text("description", "Allowance"), amount("received", "Received"), amount("spent", "Actually spent"),
                                       with_default(in_gross, True)),
             }, RECEIVED[:3], repeats=("special_10_14",))},
            {"title": "Total", "columns": [["amount", "Amount"]], "foot": [
                {"key": "carried_salary", "label": "Salary income"}, {"key": "carried_allowances", "label": "Allowances"},
                {"key": "carried_profit", "label": "Profit in lieu of salary"}, {"key": "carried_perqs", "label": "Taxable perquisites"},
                {"key": "carried_s10", "label": "Exempt under section 10 (entered earlier)", "if_any": True}, total("taxable", "Total Taxable amount")]},
        ]}

    # ---- what earlier versions of this form saved
    def upgrade(self, data):
        data = self._to_salary_income(self._regroup(self._from_boxes(data)))
        for i in data.get("s17_2") or []:  # a plain value before they had a working of their own
            if isinstance(i, dict) and i.get("kind") in ("medical", "transport") and "detail" not in i:
                i["detail"] = {k: i[k] for k in ("value", "recovered", "description") if i.get(k)}
        for i in data.get("allowances") or []:  # before the switch, the table counted as soon as anything stood in it
            if isinstance(i, dict) and i.get("kind") == "hra" and "month_wise" not in i:
                i["month_wise"] = calculators.filled([{k: to_decimal(v) if k != "city" else v for k, v in (m or {}).items()} for m in (i.get("detail") or {}).get("months") or []])
        return data

    @staticmethod
    def _to_salary_income(data):
        """Arrears and bonus were rows of Allowances; the duty allowance of a transport business was a choice of Transport allowance."""
        rows = [i for i in data.get("allowances") or [] if isinstance(i, dict)]
        if not any(i.get("kind") in ("arrears", "bonus") or i.get("employee") == "transport_business" for i in rows):
            return data
        salary, stay = [dict(i) for i in data.get("s17_1") or []], []
        for i in rows:
            if i.get("kind") in ("arrears", "bonus"):
                there = next((s for s in salary if s.get("kind") == i["kind"]), None)
                if there is None:
                    salary.append({**{k: v for k, v in i.items() if k != "received"}, "amount": i.get("received")})
                else:
                    there["amount"] = str(to_decimal(there.get("amount")) + to_decimal(i.get("received")))
            elif i.get("kind") == "transport" and i.get("employee") == "transport_business":
                stay.append({**{k: v for k, v in i.items() if k != "employee"}, "kind": "transport_duty"})
            else:
                stay.append(i)
        return {**data, "s17_1": salary, "allowances": stay}

    def stamp(self, data, regime):
        for i in (i for slot in ("s17_1", "allowances", "s17_3") for i in data[slot] if "exempt_over" in i):
            i["exempt_regime"] = "" if i["exempt_over"] is None else i["exempt_regime"] or regime

    def before_saving(self, data):
        for slot in ("s17_1", "allowances", "s17_3"):
            for i in data[slot]:
                typed, name = i.get("exempt_over"), label(f"salary_detail.{slot}", i["kind"])
                if typed is not None and typed < 0:
                    raise ValidationError(f"{name}: the exemption cannot be a minus figure.")
                if typed is not None and not i["exempt_reason"]:
                    raise ValidationError(f"{name}: say why the exemption is typed by hand.")
        if any(i["kind"] == "own" and not i["own_name"] for slot in ("s17_1", "s17_3", "s17_2") for i in data[slot]):
            raise ValidationError("A row has no name. Pick it from the list again.")
        if any(i["kind"] == "lta" and i["detail"]["received"] for i in data["allowances"]) and any(i["kind"] == "ltc" and i["value"] for i in data["s17_2"]):
            raise ValidationError("Leave travel is entered both as an allowance and as a perquisite (Leave Travel Concession). Keep the one the employer gave.")
        if any(i["kind"] == "other" and i["amount"] and not (i["under_section"] and i["description"]) for i in data["exempt_perqs"]):
            raise ValidationError(f"{label('salary_detail.exempt_perqs', 'other')}: enter the section and the reason of the exemption.")

    @staticmethod
    def _from_boxes(data):
        """Version 1 was one long list of boxes."""
        if not any(k in data for k in ("basic", "hra", "da_retirement", "acc_kind", "perquisites", "other_components")):
            return data
        has = lambda *keys: any(to_decimal(data.get(k)) != 0 for k in keys)
        out = {"s17_1": [], "allowances": [], "s17_2": [], "s17_3": [], "s10": []}
        for new, old in (("basic", "basic"), ("da", "da"), ("bonus", "bonus"), ("commission", "commission"), ("commission_turnover", "commission_turnover"),
                         ("advance_salary", "advance_salary"), ("arrears", "arrears"), ("leave_salary", "leave_salary"), ("fees", "fees"),
                         ("annuity_pension", "annuity_pension")):
            if has(old):
                out["s17_1"].append({"kind": new, "amount": data[old], **({"retirement": data.get("da_retirement", True)} if new == "da" else {})})
        if has("pf_employer"):
            out["s17_1"].append({"kind": "pf_employer", "contribution": data["pf_employer"]})
        if has("pf_interest"):
            out["s17_1"].append({"kind": "pf_interest", "interest": data["pf_interest"], "rate": data.get("pf_interest_rate")})
        out["s17_1"] += [{"kind": "other", "description": o.get("description", ""), "amount": o.get("amount")} for o in data.get("other_components") or []]
        grid = data.get("hra") or []
        if any(to_decimal(g.get("hra_received")) or to_decimal(g.get("rent_paid")) for g in grid):
            salary = lambda g: str(sum((to_decimal(g.get(k)) for k in ("basic", "da", "commission_turnover")), ZERO))
            out["allowances"].append({"kind": "hra", "detail": {
                "months": [{"salary": salary(g), "rent_paid": g.get("rent_paid"), "city": g.get("city"), "hra_received": g.get("hra_received")} for g in grid],
                "landlord_name": data.get("landlord_name"), "landlord_pan": data.get("landlord_pan")}})
        for a in data.get("allowances") or []:
            k, months = a.get("kind"), a.get("months") if to_decimal(a.get("months")) else 12
            if k == "lta":
                out["allowances"].append({"kind": "lta", "detail": {"received": a.get("received"), "cost": a.get("spent")}})
            elif k in ("retrenchment", "vrs"):
                out["s10"].append({"kind": k, "received": a.get("received"), "in_gross": True})
            elif k in ("transport_disabled", "transport_employee"):
                out["allowances"].append({"kind": "transport", "received": a.get("received"), "months": months,
                                          "employee": "disabled" if k == "transport_disabled" else "transport_business"})
            else:
                out["allowances"].append({**a, "months": months})
        if has("gratuity_received"):
            out["s10"].append({"kind": "gratuity", "detail": {
                "received": data["gratuity_received"], "covered": data.get("gratuity_covered", True), "last_drawn": data.get("gratuity_last_drawn"),
                "average": data.get("gratuity_avg_10m"), "years": data.get("service_years"), "months": data.get("service_months"),
                "earlier": data.get("gratuity_exempt_earlier")}})
        if has("leave_encashment_received"):
            out["s10"].append({"kind": "leave_encashment", "detail": {
                "received": data["leave_encashment_received"], "average": data.get("leave_avg_10m"), "years": data.get("service_years"),
                "credit": data.get("leave_credit_per_year") or 0, "availed": data.get("leave_availed"), "earlier": data.get("leave_exempt_earlier")}})
        if has("commuted_received"):
            out["s10"].append({"kind": "commuted_pension", "detail": {"received": data["commuted_received"], "pct": data.get("commuted_pct")}})
        if data.get("acc_kind") not in (None, "", "none"):
            out["s17_2"].append({"kind": "accommodation", "detail": {
                "kind": data["acc_kind"], "population": data.get("acc_population"), "months": data.get("acc_months"),
                **{k: data.get(f"acc_{k}") for k in ("salary", "lease_rent", "licence_fee", "recovered", "furniture_cost", "furniture_hire")}}})
        if has("esop_shares"):
            out["s17_2"].append({"kind": "esop", "detail": {"fmv": data.get("esop_fmv"), "price": data.get("esop_price"), "shares": data.get("esop_shares")}})
        if has("loan_principal"):
            out["s17_2"].append({"kind": "loan", "detail": {
                "principal": data["loan_principal"], "sbi_rate": data.get("loan_sbi_rate"), "charged_rate": data.get("loan_charged_rate"),
                "months": data.get("loan_months") if has("loan_months") else 12, "aggregate": data.get("loan_aggregate"), "medical": data.get("loan_medical")}})
        if has("nps_employer", "superannuation_employer"):
            out["s17_2"].append({"kind": "retirement_excess", "nps": data.get("nps_employer"), "superannuation": data.get("superannuation_employer")})
        if has("accretion_17_2_viia"):
            out["s17_2"].append({"kind": "accretion", "value": data["accretion_17_2_viia"]})
        for p in data.get("perquisites") or []:
            if p.get("kind") == "car":
                out["s17_2"].append({"kind": "car", "detail": {"basis": "given", "given_value": p.get("value"), "recovered": p.get("recovered")}})
            else:
                out["s17_2"].append(dict(p))
        out["s17_3"] = [{"kind": k, "amount": data[k]} for k in ("compensation", "unrecognised_pf", "keyman", "pre_post") if has(k)]
        return out

    @staticmethod
    def _regroup(data):
        """Version 2 had the blocks 17(1), allowances, 17(2), 17(3) and "exempt u/s 10". The same figures, in the four
        groups of the present form; what cannot be moved safely stays in s10."""
        if not any(data.get(k) for k in ("s17_1", "allowances", "s17_3", "s10")):
            return data
        old = {k: [dict(i or {}) for i in data.get(k) or []] for k in ("s17_1", "allowances", "s17_3", "s10")}
        salary, allowances, profits, s10 = [], old["allowances"], old["s17_3"], []
        has = lambda rows, k: any(i.get("kind") == k for i in rows)
        same = lambda a, b: to_decimal(a) == to_decimal(b)

        pf = {}
        for i in old["s17_1"]:
            k = i.get("kind")
            if k in ("pf_employer", "pf_interest"):
                pf.update({f: i.get(f) for f in ("contribution", "interest", "rate") if i.get(f) not in (None, "")})
            elif k == "da" and i.get("retirement") in (False, "false"):
                allowances.append({"kind": "da_other", "received": i.get("amount")})
            elif k == "other":
                allowances.append({"kind": "special", "description": i.get("description", ""), "received": i.get("amount")})
            else:
                salary.append(i)
        if pf:
            salary.append({"kind": "rule_6", **pf})

        group_1 = {"gratuity": "gratuity", "commuted_pension": "commutation", "leave_encashment": "leave_retirement"}
        for i in old["s10"]:
            k, detail = i.get("kind"), i.get("detail") or {}
            in_gross = i.get("in_gross", k in S10_SECTION) not in (False, "false")
            if not in_gross and k in group_1 and not has(salary, group_1[k]):
                salary.append({"kind": group_1[k], "detail": detail})
            elif not in_gross and k in ("hra", "lta") and not has(allowances, k):
                allowances.append({"kind": k, "detail": detail})
            elif not in_gross and k in PROFIT_SECTION and not has(profits, k):
                profits.append({"kind": k, "amount": i.get("received")})
            elif in_gross and k in PROFIT_SECTION and not has(profits, k) and any(
                    p.get("kind") == "compensation" and same(p.get("amount"), i.get("received")) for p in profits):
                next(p for p in profits if p.get("kind") == "compensation").update(kind=k)
            elif in_gross and k == "gratuity" and not has(salary, "gratuity") and any(
                    s.get("kind") == "gratuity_taxable" and same(s.get("amount"), detail.get("received")) for s in salary):
                salary = [s for s in salary if s.get("kind") != "gratuity_taxable"] + [{"kind": "gratuity", "detail": detail}]
            else:
                s10.append(i)
        for i in allowances:
            if i.get("kind") == "hra":  # the landlord is asked for on the row itself
                for f in ("landlord_name", "landlord_pan"):
                    i[f] = i.get(f) or (i.get("detail") or {}).get(f) or ""
        return {**data, "s17_1": salary, "allowances": allowances, "s17_3": profits, "s10": s10}

    def clean(self, data):
        out = super().clean(data)
        for i in out["allowances"]:
            if i["kind"] != "hra":
                continue
            i["landlord_pan"] = i["landlord_pan"].upper()
            if i["landlord_pan"] and not is_valid_pan(i["landlord_pan"]):
                raise ValidationError("Landlord PAN is not in the PAN format (5 letters, 4 digits, 1 letter).")
            months = i["detail"]["months"]
            if i["month_wise"] and calculators.filled(months):  # the month-by-month table is what counts then
                i["received"], i["rent_paid"] = (sum((m[k] for m in months), ZERO) for k in ("hra_received", "rent_paid"))
        for k, name in (("hra", "House rent allowance"), ("lta", "Leave travel concession")):
            if any(i["kind"] == k for i in out["allowances"]) and any(i["kind"] == k and not i["in_gross"] for i in out["s10"]):
                raise ValidationError(f"{name} is entered both under Allowances and under section 10, so it would be counted twice. "
                                      "Keep one, or tick 'already entered above' on the section 10 row.")
        return out

    def compute(self, d, ctx):
        L: list[dict] = []
        names = ("s17_1", "allowances", "s17_3", "s17_2", "exempt_perqs", "s10")
        res = {name: [{} for _ in d[name]] for name in names}
        ex_lines: list[dict] = []
        hra = {"received": ZERO, "exempt": ZERO, "months": [], "rent": ZERO, "pan": "", "name": "", "metro": False}
        amount_of = lambda *kinds: sum((i["amount"] for i in d["s17_1"] if i["kind"] in kinds), ZERO)
        title = lambda slot, i: i.get("own_name") or label(f"salary_detail.{slot}", i["kind"]) + (f": {i['description']}" if i.get("description") else "")
        kinds = {s["picker"]["name"]: s["picker"]["kinds"] for s in self._pickers()}
        basic, da = amount_of("basic"), amount_of("da")
        ctx.extra = {
            "hra_salary": basic + da + amount_of("commission_turnover") + sum((i["amount"] for i in d["s17_1"] if i["kind"] == "commission" and i["turnover"] == "yes"), ZERO),
            "gratuity_received": amount_of("gratuity_taxable") > 0 or any(i["kind"] == "gratuity" and i["detail"]["received"] > 0 for i in d["s17_1"] + d["s10"]),
        }

        def exempt_part(slot, i, r, section, received, **facts):
            """An exemption worked out from the row itself: (exempt, note)."""
            if not section:
                return ZERO, NOTES.get((slot, i["kind"]), "fully taxable")
            exempt = ctx.capped(section, received, received=received, **facts)
            return exempt, NOTES.get((slot, i["kind"]), "") if ctx.allowed(section) else f"{NOT_EXEMPT_NEW}: fully taxable"

        def calculated(slot, i, r):
            calculator = get(kinds[slot][i["kind"]]["sub"])
            detail = i["detail"] if i.get("month_wise", True) else {**i["detail"], "months": []}  # switched off: the table is kept, but does not count
            sub = calculator.compute({**detail, **{k: i[k] for k in ("received", "rent_paid", "city", "landlord_pan") if k in i}}, ctx)
            r["sub"] = sub
            ask_ca(slot, i, sub)
            if i["kind"] == "hra":
                if not i.get("in_gross"):
                    hra["received"] += sub["received"]
                hra["exempt"] += sub["exempt"]
                hra["months"] += sub["hra_months"]
                hra["rent"] += sub["rent_paid"]
                hra["pan"] = hra["pan"] or sub["landlord_pan"]
                hra["name"] = hra["name"] or i.get("landlord_name") or i["detail"].get("landlord_name") or ""
                hra["metro"] = sub.get("metro") or any(m["metro"] for m in sub["hra_months"])
                r.update({k: sub[k] for k in ("block", "given") if sub.get(k)})
                if i.get("month_wise") and not calculators.filled(i["detail"]["months"]):
                    r["block"] = [*r.get("block", []), line("Month-wise is on, but the table is empty: the figures of the year are used. '…' opens the table.")]
            hint = "nothing exempt so far: '…' has the working" if sub["received"] and not sub["exempt"] else ""
            return calculator.section, sub["received"], sub["exempt"], sub["note"] or hint

        filing = ctx.engine.c.filing_regime

        def settle(slot, i, r, section, received, exempt, note, row_section=""):
            typed = i.get("exempt_over")
            if typed is not None and (i["exempt_regime"] or filing) != ctx.regime:
                note = "; ".join(x for x in (note, "the exemption typed under the other regime is not used under this one") if x)
            elif typed is not None and typed != exempt:
                mine = min(max(typed, ZERO), received)
                r.update(computed=exempt, title=title(slot, i))
                if i["kind"] == "hra":
                    hra["exempt"] += mine - exempt
                note = f"typed by hand; computed {indian(exempt)}. " + (f"Reason: {i['exempt_reason']}" if i["exempt_reason"] else "Say why, or it is not saved")
                if typed > received:
                    note += f". Not more than the {indian(received)} received can be exempt"
                exempt, section = mine, section or "other"
            r.update(received=received, exempt=exempt, taxable=received - exempt, note=note)
            if section and received:
                ex_lines.append({"section": section, "label": title(slot, i), "amount": exempt, "note": note})
            key = kinds[slot][i["kind"]]["section"]
            r["section"] = f"{{s:{key}}}" if key else ""
            return received, exempt

        def group(slot, heading, row):
            """Every row of a group through row(i, r) -> (section, received, exempt, note); returns the totals."""
            got = free = ZERO
            if d[slot]:
                L.append(line(heading, None, "sub"))
            for i, r in zip(d[slot], res[slot]):
                rec, ex = settle(slot, i, r, *row(i, r))
                got, free = got + rec, free + ex
                if rec or i["kind"] not in ("basic", "da"):
                    L.append(line(title(slot, i), rec, note=r["note"] if not r.get("sub") else ""))
            return got, free

        # ---- Salary Income
        pf = {"employer": ZERO}

        def salary_row(i, r):
            if "detail" in i:
                return calculated("s17_1", i, r)
            if i["kind"] == "rule_6":
                pf["employer"] = i["contribution"]
                room = (basic + da) * ctx.param("pf_employer_exempt_pct") / 100
                free = ctx.param("pf_interest_exempt_rate")
                deemed = max(ZERO, i["contribution"] - room) + calc.pf_interest_excess(i["interest"], i["rate"], free)
                note = (f"contribution {i['contribution']:,.0f}, of which {min(i['contribution'], room):,.0f} is within "
                        f"{ctx.param('pf_employer_exempt_pct').normalize():f}% of salary; interest above {free.normalize():f}%")
                return None, deemed, ZERO, note
            note = {
                "nps_employer": "taxable here; the deduction u/s 80CCD(2) in Chapter VI-A reads it from this row",
                "arrears": "relief u/s 89 may be available: see 'Relief u/s 89 to 91' on the sheet",
                "advance_salary": "relief u/s 89 may be available: see 'Relief u/s 89 to 91' on the sheet",
                "commission": "" if i.get("turnover") else "say whether it is a fixed % of turnover: only then it counts as salary for HRA",
                "abroad": "for the tax paid abroad see 'Relief u/s 90 to 91' on the sheet; Form 67 is needed",
            }.get(i["kind"], "") if i["amount"] else ""
            return None, i["amount"], ZERO, note

        confirm = []  # (row, what the CA has to confirm)

        def ask_ca(slot, i, sub, needed=True):
            if needed and sub.get("confirm"):
                confirm.append({"row": title(slot, i), "what": sub["confirm"]})

        s1_got, s1_free = group("s17_1", "Salary Income", salary_row)

        # ---- Allowances
        def allowance_row(i, r):
            if "detail" in i:
                return calculated("allowances", i, r)
            section = TRANSPORT_SECTION[i["employee"]] if i["kind"] == "transport" else ALLOWANCE_SECTION.get(i["kind"])
            if i["kind"] in BY_PLACE:
                allowed_somewhere = ctx.allowed(EXEMPTION_OF["salary_detail.allowances", i["kind"]])
                if allowed_somewhere and not i["place"]:
                    return None, i["received"], ZERO, "choose the place: nothing is exempt until then"
                section = BY_PLACE[i["kind"]][i["place"] or next(iter(BY_PLACE[i["kind"]]))][1]
            exempt, note = exempt_part("allowances", i, r, section, i["received"], spent=i.get("spent", ZERO), months=i.get("months", ZERO) or 12,
                                       children=CHILDREN.get(i["kind"], i.get("children", ZERO)))
            others = {x["kind"] for x in d["allowances"] if x.get("received")}
            if i["kind"] == "border" and exempt and "field" in others:  # first proviso to Rule 2BB(2)
                exempt, note = ZERO, "not exempt together with a field area allowance"
            elif i["kind"] == "border" and exempt and "counter_insurgency" in others:  # second proviso
                note = "not exempt for a disturbed area, because a counter-insurgency allowance is claimed: check the area"
            elif i["kind"] == "foreign" and exempt and calculators.employer_category(ctx) != "government":
                exempt, note = ZERO, "exempt only for a Government employee: the type of employer says otherwise"
            elif i["kind"] == "entertainment" and i["received"]:
                note = "the deduction u/s 16(ii), for government employees, is on the sheet"
            if i["kind"] in AREA_AND_DUTY:
                ask_ca("allowances", i, calculators.to_confirm(i, "the place and the conditions of the allowance"), exempt)
            return section, i["received"], exempt, note

        al_got, al_free = group("allowances", "Allowances", allowance_row)

        # ---- Profit in lieu of salary
        def profit_row(i, r):
            section = PROFIT_SECTION.get(i["kind"])
            return (section, i["amount"], *(exempt_part("s17_3", i, r, section, i["amount"]) if section else (ZERO, NOTES.get(("s17_3", i["kind"]), ""))))

        p_got, p_free = group("s17_3", "Profit in lieu of salary", profit_row)

        # ---- exempt u/s 10, entered in an earlier version
        def s10_row(i, r):
            if i["kind"] in CALCULATED:
                return calculated("s10", i, r)
            exempt, note = exempt_part("s10", i, r, S10_SECTION[i["kind"]], i["received"], spent=i.get("spent", ZERO))
            return S10_SECTION[i["kind"]], i["received"], exempt, note

        s10_got = s10_free = ZERO
        for i, r in zip(d["s10"], res["s10"]):
            rec, ex = settle("s10", i, r, *s10_row(i, r))
            if not i["in_gross"]:
                s10_got += rec
                L.append(line(title("s10", i), rec, note="received"))
            s10_free += ex
        s17_1 = s1_got + al_got + s10_got
        L.append(line("Salary u/s 17(1)", s17_1, "computed"))

        # ---- Perquisites
        ctx.extra["specified"] = self.specified(ctx, max(ZERO, s17_1 + p_got - s1_free - al_free - p_free - s10_free - ctx.param("std_deduction_16ia")))
        rule_3 = [r for i, r in zip(d["allowances"], res["allowances"]) if i["kind"] not in NOT_SALARY_FOR_RULE_3]
        ctx.extra["accommodation_salary"] = basic + da + amount_of("commission", "commission_turnover", "fees", "bonus") + sum((r["taxable"] for r in rule_3), ZERO)
        room = ctx.param("retirement_contrib_limit")
        excess_row = next((i for i in d["s17_2"] if i["kind"] == "retirement_excess"), {})
        pf_all = excess_row.get("pf") or pf["employer"]
        nps = excess_row.get("nps") or amount_of("nps_employer")
        superann = excess_row.get("superannuation", ZERO) + sum((i["contribution"] for i in d["s17_2"] if i["kind"] == "superannuation"), ZERO)
        excess_left = calc.retirement_contribution_excess(pf_all, nps, superann, room)
        value_all = back_all = s17_2 = ZERO
        if d["s17_2"] or excess_left:
            L.append(line("Perquisites", None, "sub"))
        for i, r in zip(d["s17_2"], res["s17_2"]):
            note, back = NOTES.get(("s17_2", i["kind"]), ""), ZERO
            if i["kind"] in ("retirement_excess", "superannuation"):
                # one limit for PF + NPS + superannuation together, so the excess is charged once
                net = value = excess_left if i["kind"] == "retirement_excess" or not excess_row else ZERO
                excess_left -= net
                note = f"PF {pf_all:,.0f} + NPS {nps:,.0f} + superannuation {superann:,.0f}; limit {room:,.0f} for all three"
                if i["kind"] == "superannuation":
                    note += " (it replaced the separate limit for superannuation from A.Y. 2021-22)"
            elif i["kind"] == "accretion":
                net = value = i["value"]
            elif "detail" in i:
                calculator = get(kinds["s17_2"][i["kind"]]["sub"])
                r["sub"] = calculator.compute(i["detail"], ctx)
                net, value = r["sub"]["total"], calculator.compute({**i["detail"], "recovered": ZERO}, ctx)["total"]
                back = i["detail"].get("recovered", ZERO) if value else ZERO
                note = r["sub"].get("note", "") or note
                ask_ca("s17_2", i, r["sub"])
            else:
                value, back = i["value"], i["recovered"]
                net = max(ZERO, value - back)
            r.update(value=value, recovered=back, net=net, note=note)
            value_all, back_all, s17_2 = value_all + value, back_all + back, s17_2 + net
            L.append(line(title("s17_2", i), net, note=note))
        if excess_left:
            value_all, s17_2 = value_all + excess_left, s17_2 + excess_left
            L.append(line(label("salary_detail.s17_2", "retirement_excess"), excess_left))
        if s17_2:
            L.append(line("Perquisites u/s 17(2)", s17_2, "computed"))
        perq_free, left = ZERO, s17_2
        ltc = sum((r["net"] for i, r in zip(d["s17_2"], res["s17_2"]) if i["kind"] == "ltc"), ZERO)
        for i, r in zip(d["exempt_perqs"], res["exempt_perqs"]):
            section = EXEMPT_PERQ_SECTION[i["kind"]]
            allowed = min(i["amount"], left) if not section or ctx.allowed(section) else ZERO
            note = f"entered {i['amount']:,.0f}; exempt only up to the value of the perquisites" if allowed < i["amount"] else ""
            if section and not ctx.allowed(section):
                note = NOT_EXEMPT_NEW
            elif i["kind"] == "ltc":
                caps = [(ltc, "the net value of the Leave Travel Concession above"), *((i[k], words) for k, words in (("cost", "what was spent on fares"), ("fare_limit", "the fare limit of Rule 2B")) if i[k])]
                least, words = (ZERO, "") if i["journey"] == "more" else min(caps, key=lambda c: c[0])
                if allowed > least:
                    allowed, note = least, f"entered {indian(i['amount'])}; " + (f"exempt only up to {words}" if words else "two journeys of this block are already used: nothing is exempt")
                ask_ca("exempt_perqs", i, calculators.to_confirm(i, "the journeys of the block and the fare limit"), allowed)
            r.update(amount=allowed, note=note)
            perq_free, left = perq_free + allowed, left - allowed
            ex_lines.append({"section": section or "other", "label": title("exempt_perqs", i), "amount": allowed, "note": note})

        gross = s17_1 + s17_2 + p_got
        exemptions = min(s1_free + al_free + p_free + s10_free + perq_free, max(gross, ZERO))
        L.append(line("Gross salary", gross, "total"))
        L.append(line("Less: exempt u/s 10", exemptions, "sub"))
        L += [line(e["label"], e["amount"], note=e["note"]) for e in ex_lines]
        total = gross - exemptions
        L.append(line("Taxable salary (to the sheet)", total, "total"))
        row = lambda got, free: {"received": got, "exempt": free, "taxable": got - free}
        return {
            "total": total, "lines": L, "items": res, "gross": gross, "exemptions": exemptions, "s17_1": s17_1, "s17_2": s17_2, "s17_3": p_got,
            "basic": basic, "basic_da": basic + da, "hra_received": hra["received"], "hra_exempt": hra["exempt"], "hra_months": hra["months"],
            "metro": hra["metro"], "rent_paid": hra["rent"], "landlord_pan": hra["pan"], "nps_employer": amount_of("nps_employer"),
            "salary_abroad": amount_of("abroad"), "tax_abroad": sum((i["tax_abroad"] for i in d["s17_1"] if i["kind"] == "abroad"), ZERO), "exemption_lines": ex_lines,
            "to_confirm": confirm, "specified": ctx.extra["specified"][0], "landlord_name": hra["name"], "receipts": self.receipts(d, res),
            "unsplit": sum((i.get("amount", i.get("received", i.get("value", ZERO))) for k in ("s17_1", "allowances", "s17_2", "s17_3") for i in d[k] if i["kind"] == "unsplit"), ZERO),
            "unsplit_note": next((i["note"] for i in d["s17_1"] if i["kind"] == "unsplit"), ""),
            "running": {"gross": gross, "exemptions": exemptions, "net": total},
            "foot": {
                "s17_1": row(s1_got, s1_free), "allowances": row(al_got, al_free), "s17_3": row(p_got, p_free),
                "s17_2": {"value": value_all, "recovered": back_all, "net": s17_2}, "taxable_perqs": {"amount": s17_2 - perq_free},
                "carried_salary": {"amount": s1_got - s1_free}, "carried_allowances": {"amount": al_got - al_free}, "carried_profit": {"amount": p_got - p_free},
                "carried_perqs": {"amount": s17_2 - perq_free}, **({"carried_s10": {"amount": s10_got - s10_free}} if s10_got or s10_free else {}), "taxable": {"amount": total},
            },
        }

    @staticmethod
    def specified(ctx, salary) -> tuple[bool, str]:
        """s.17(2)(iii): (is this a specified employee, why). The CA's answer in the employer's details comes first."""
        meta, limit = ctx.block_meta, ctx.param("perq_specified_salary_limit")
        said = meta.get("specified_employee")
        if said:
            return said == "yes", f"{'a' if said == 'yes' else 'not a'} specified employee, as said in the employer's details"
        for key, words in (("is_director", "a director"), ("has_voting_power", "20% or more of the voting power")):
            if meta.get(key):
                return True, f"specified employee: {words}"
        above = salary > limit
        return above, f"{'' if above else 'not a '}specified employee: salary in money of {indian(salary)} is {'above' if above else 'not above'} {indian(limit)}"

    @staticmethod
    def receipts(d, res) -> dict:
        """{row type: what is taxable and exempt of it}: relief u/s 89 (relief89.py) is on the taxable part of some of them."""
        out: dict[str, dict] = {}
        for slot in ("s17_1", "allowances", "s17_3", "s10"):
            for i, r in zip(d[slot], res[slot]):
                at = out.setdefault(i["kind"], {"taxable": ZERO, "exempt": ZERO, "years": ZERO})
                at["taxable"] += -r["exempt"] if i.get("in_gross") else r["taxable"]  # in_gross: another row has the amount itself
                at["exempt"] += r["exempt"]
                at["years"] = max(at["years"], i.get("detail", {}).get("years", ZERO))  # of service, on a gratuity
        return out

    def apply(self, row, data, outputs, user_source="MANUAL"):
        """Entertainment allowance is taxed here and deducted u/s 16(ii) on the sheet: the amount goes to that row."""
        got = next((i["received"] for i in data["allowances"] if i["kind"] == "entertainment"), None)
        if got is not None:
            _set_linked(row, "ent_allowance", got or None, user_source)

    def row_missing(self, slot, item, k):
        if item["kind"] == "unsplit":
            return ""  # has an error of its own until the row is gone
        if not item.get("received", item.get("value", item.get("amount", ZERO))) and item["kind"] not in ("rule_6", "superannuation"):
            return "no amount is entered"
        if item["kind"] in ("children", "hostel") and not item["children"]:
            return "the number of children is not entered, so nothing is exempt"
        if item["kind"] == "rule_6" and item["interest"] and not item["rate"]:
            return "the rate of interest is not entered"
        return super().row_missing(slot, item, k)

    def _pickers(self):
        return [s for s in self.schema()["sections"] if "picker" in s]


@register
class MonthlyTable(Schedule):
    code = "monthly_table"
    title = "Salary as per monthly table"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "Months (April to March)", "note": "Paste 12 rows from Excel. Gross and the HRA working are computed by the server.",
             "grid": {"name": "months", "rows": MONTHS, "columns": [
                 amount("basic", "Basic"), amount("da", "DA"), amount("hra", "HRA"), amount("other_allowances", "Other allowances"),
                 amount("perquisites", "Perquisites"), amount("pf_deducted", "PF deducted"), amount("professional_tax", "Prof. tax"),
                 amount("tds", "TDS"), amount("rent_paid", "Rent paid"), text("city", "City"), amount("nps_employer", "Employer's NPS"),
             ]}},
            {"title": "Details", "fields": [
                boolean("da_retirement", "DA forms part of retirement benefits"),
                text("landlord_name", "Landlord name"), text("landlord_pan", "Landlord PAN"),
            ]},
        ]}

    def defaults(self):
        return {"da_retirement": True}

    def clean(self, data):
        out = super().clean(data)
        if out["landlord_pan"]:
            out["landlord_pan"] = out["landlord_pan"].upper()
            if not is_valid_pan(out["landlord_pan"]):
                raise ValidationError("Landlord PAN is not in the PAN format.")
        return out

    def compute(self, d, ctx):
        rows = d["months"]
        month_gross = [r["basic"] + r["da"] + r["hra"] + r["other_allowances"] + r["perquisites"] + r["nps_employer"] for r in rows]
        gross = sum(month_gross, ZERO)
        hra_grid = [{"hra_received": r["hra"], "rent_paid": r["rent_paid"], "city": r["city"]} for r in rows]
        metro_list = ctx.param_text("hra_metro_cities")
        months = [calc.HraMonth(m, r["basic"] + (r["da"] if d["da_retirement"] else ZERO), r["hra"], r["rent_paid"],
                                calc.is_metro(r["city"], metro_list)) for m, r in zip(MONTHS, rows)]
        hra_received = sum((r["hra"] for r in rows), ZERO)
        hra_exempt, working, note = _hra(ctx, months) if hra_received else (ZERO, [], "")
        tot = lambda k: sum((r[k] for r in rows), ZERO)
        total = gross - hra_exempt
        basic_da = tot("basic") + (tot("da") if d["da_retirement"] else ZERO)
        lines = [line(f"{m}", g) for m, g in zip(MONTHS, month_gross) if g] + [
            line("Gross salary (12 months)", gross, "sub"),
            line("Less: HRA exempt u/s 10(13A), month-wise", hra_exempt, note=note),
            line("Taxable salary (to the sheet)", total, "total"),
        ]
        del hra_grid
        return {"total": total, "lines": lines, "gross": gross, "exemptions": hra_exempt, "month_gross": month_gross,
                "s17_1": gross - tot("perquisites"), "s17_2": tot("perquisites"), "s17_3": ZERO,
                "basic": tot("basic"), "basic_da": basic_da, "nps_employer": tot("nps_employer"), "hra_received": hra_received, "hra_exempt": hra_exempt,
                "hra_months": working, "metro": any(w["metro"] for w in working if w["exempt"]), "rent_paid": tot("rent_paid"), "landlord_pan": d["landlord_pan"],
                "professional_tax": tot("professional_tax"), "tds": tot("tds"), "pf_employee": tot("pf_deducted"),
                "exemption_lines": [{"section": "10(13A)", "label": "House rent allowance", "amount": hra_exempt}] if hra_received else [],
                "running": {"gross": gross, "exemptions": hra_exempt, "net": total}}

    def apply(self, row, data, outputs, user_source="MANUAL"):
        if outputs.get("professional_tax"):
            _set_linked(row, "pt_employer", outputs["professional_tax"], user_source)
        if outputs.get("tds"):
            _set_linked(row, "tds_salary", outputs["tds"], user_source)


@register
class Form16(Schedule):
    """What the certificate says, line for line, in the order of Part B: 1(a), 1(b), 1(c), the exemptions u/s 10, the
    deductions u/s 16 and the employer's NPS. Each of the three salary figures may be typed as a total or as a break-up.
    The rules of the short form (form16.js of the user's sample) run here; every limit comes from the rule table of the year.
    The figure that goes to the sheet is the taxable salary, item 3: the sheet takes off the standard deduction, the
    entertainment allowance and the professional tax once, for all employers together."""
    code = "form16"
    title = "Salary as per Form 16"

    def schema(self, ctx=None):
        figure = in_col(amount("amount", "Amount"))
        described = kind(text("description", "Description"), figure)
        total = lambda key, label, style="total": {"key": key, "label": label, "style": style}
        split = lambda name, title, kinds: {"title": title, "table": {"name": name, "columns": [
            select("kind", "Item", [[k, words] for k, words in kinds]), amount("amount", "Amount")]}}
        return {"title": self.title, "sections": [
            {"title": "Salary details", "picker": pick("salary", "form16.salary", {
                k: kind(figure) for k in ("allowances", "s17_3", "s17_1", "s17_2")}, repeats=()), "foot": [total("gross", "Total")]},
            {"title": "Exemptions", "picker": pick("exemptions", "form16.exemptions", {
                **{k: kind(figure, by_itself=k == "hra") for k in F16_EXEMPTIONS}, "other": described},  # HRA: worked out from the rent
                [["amount", "Amount"], ["exempt", "Exempt in this return"]], repeats=("other",)),
             "foot": [total("exemptions", "Total", "sub"), total("net_salary", "Net salary")]},
            {"title": "Exempt Perquisites", "picker": pick("exempt_perqs", "form16.exempt_perqs", {
                k: described for k in EXEMPT_PERQ_SECTION}, repeats=("other",)), "foot": [total("taxable", "Taxable salary (to the sheet)")]},
            {"title": "Employer (Part A)", "fields": [
                text("employer_name", "Employer name"), text("tan", "TAN"),
                select("employer_category", "Type of employer", [["", "Choose"], *F16_CATEGORIES]),
                date("period_from", "Worked from"), date("period_to", "Worked to"),
                text("employer_address", "Employer address"),
                select("employer_regime", "Regime in Form 16", REGIME_OPTIONS),
            ]},
            split("split_a", "1(a) Salary u/s 17(1): break-up", F16_SPLIT["split_a"]),
            split("split_b", "1(b) Perquisites u/s 17(2): break-up", F16_SPLIT["split_b"]),
            split("split_c", "1(c) Profits in lieu of salary u/s 17(3): break-up", F16_SPLIT["split_c"]),
            {"title": "House rent allowance", "fields": [
                amount("hra_received", "HRA received"), amount("basic_da", "Basic and DA"),
                # what the earlier form kept; read into the rent table when such a form opens
                amount("rent_paid", "Rent paid"), amount("basic", "Basic salary"), amount("da", "Dearness allowance forming part of salary"),
                select("city", "City", [["other", "Other city"], ["metro", "Metro ({t:hra_metro_cities})"]]),
                text("landlord_pan", "Landlord PAN")]},
            {"title": "Rent paid", "table": {"name": "rents", "columns": [
                number("months", "Months"), amount("rent_pm", "Rent per month"),
                select("city", "City", [["other", "Other city"], ["metro", "Delhi, Mumbai, Kolkata, Chennai"]]),
                text("landlord", "Landlord name"), text("pan", "Landlord PAN")]}},
            {"title": "Deductions u/s 16, NPS and TDS", "fields": [
                amount("ded_16ii", "4(b) Entertainment allowance"), amount("ded_16iii", "4(c) Professional tax"),
                amount("nps_employer", "10(f) Employer NPS, included in 1(a)"), amount("tds", "Tax deducted (TDS)")]},
            {"title": "Quarterly summary of TDS (Part A)", "table": {"name": "quarters", "columns": [
                select("quarter", "Quarter", [["Q1", "Q1"], ["Q2", "Q2"], ["Q3", "Q3"], ["Q4", "Q4"]]),
                text("receipt", "Receipt number"), amount("paid", "Amount paid / credited"),
                amount("deducted", "Tax deducted"), amount("deposited", "Tax deposited")]}},
            {"title": "Rest of Part B, as on the certificate", "folded": True, "fields": [
                amount("ded_16ia", "4(a) Standard deduction u/s 16(ia) - recorded only; the sheet allows it once at head level"),
                amount("income_chargeable", "6. Income chargeable under the head 'Salaries'"),
                amount("other_income", "7. Any other income reported by the employee"),
                amount("gross_total_income", "9. Gross total income"),
                amount("via_reported", "11. Deductions under Chapter VI-A (deductible amount)"),
                amount("total_taxable", "12. Total taxable income"),
                amount("tax_on_income", "13. Tax on total income"), amount("rebate", "14. Rebate u/s 87A"),
                amount("surcharge", "15. Surcharge"), amount("cess", "16. Health and education cess"),
                amount("relief_89", "18. Relief u/s 89"),
            ]},
        ]}

    def upgrade(self, data):
        """Earlier forms kept three boxes for 17(1), 17(2) and 17(3); then a table of exemptions with a section in each row;
        then allowances apart from 17(1), basic and DA apart, and the rent of the year as one figure. Each is read into what this
        form keeps, with the same taxable salary."""
        boxes = [k for k in ("s17_1", "s17_2", "s17_3") if k in data]
        if boxes:
            data = {**data, "salary": (data.get("salary") or []) + [{"kind": k, "amount": data[k]} for k in boxes if to_decimal(data[k])]}
            for k in boxes:
                del data[k]
        rows = data.get("exemptions") or []
        if any("section" in (r or {}) for r in rows):
            kinds, new = {v: k for k, v in F16_EXEMPTIONS.items()}, []
            for r in rows:
                k = r.get("kind") or kinds.get(r.get("section"), "other")
                words = str(r.get("description") or "").strip()
                twin = next((n for n in new if n["kind"] == k and k != "other"), None)
                if twin:  # two lines of one section are one line now
                    twin["amount"] = str(to_decimal(twin["amount"]) + to_decimal(r.get("amount")))
                else:
                    new.append({"kind": k, "amount": r.get("amount"), **({"description": words} if k == "other" else {})})
            data = {**data, "exemptions": new}
        salary = [dict(i) for i in data.get("salary") or [] if i]
        if any(i.get("kind") == "allowances" for i in salary):  # 1(a) is one figure: allowances u/s 17(1) are part of it
            joined = sum((to_decimal(i.get("amount")) for i in salary if i.get("kind") in ("allowances", "s17_1")), ZERO)
            salary = [i for i in salary if i.get("kind") not in ("allowances", "s17_1")] + ([{"kind": "s17_1", "amount": str(joined)}] if joined else [])
            data = {**data, "salary": salary}
        if not to_decimal(data.get("basic_da")) and (to_decimal(data.get("basic")) or to_decimal(data.get("da"))):
            data = {**data, "basic_da": str(to_decimal(data.get("basic")) + to_decimal(data.get("da")))}
        if not data.get("rents") and to_decimal(data.get("rent_paid")):
            months = _months(_day(data.get("period_from")), _day(data.get("period_to"))) or YEAR_MONTHS
            data = {**data, "rents": [{"months": months, "rent_pm": str((to_decimal(data["rent_paid"]) / months).quantize(Decimal("0.01"))),
                                       "city": data.get("city") or "other", "landlord": "", "pan": data.get("landlord_pan") or ""}]}
        return data

    def clean(self, data):
        out = super().clean(data)
        out["tan"] = out["tan"].upper()  # a TAN not yet right is one of the errors of the form, so the working goes on while it is typed
        for r in out["rents"]:
            r["pan"] = r["pan"].upper()
        for p, k in F16_SPLIT_OF.items():  # a break-up decides its item: what was typed as the total gives way to it
            if out[p]:
                out["salary"] = [i for i in out["salary"] if i["kind"] != k] + [{"kind": k, "amount": sum((r["amount"] for r in out[p]), ZERO)}]
        return out

    def before_saving(self, d):
        if d["tan"] and not is_valid_tan(d["tan"]):  # an import, or another way in than the window
            raise ValidationError("TAN must be 4 letters, 5 digits, 1 letter.")

    def compute(self, d, ctx):
        regime = ctx.regime
        notes, errors = [], []
        note = lambda at, words: notes.append({"at": at, "text": words})
        bad = lambda at, words: errors.append({"at": at, "text": words})
        start, end = _fy(ctx.ay)
        block = ctx.block_meta or {}
        period_from = d["period_from"] or _day(block.get("period_from")) or start
        period_to = d["period_to"] or _day(block.get("period_to")) or end
        months = _months(period_from, period_to)
        category = d["employer_category"] or block.get("employer_category", "")
        govt, govt_any, pensioner = category in GOVT, category in GOVT_ANY, category.startswith("pensioner")

        # Items 1(a) to 1(c): the typed total, or the total of the break-up when there is one
        part = lambda *kinds: sum((i["amount"] for i in d["salary"] if i["kind"] in kinds), ZERO)
        a, b, c = part("allowances", "s17_1"), part("s17_2"), part("s17_3")
        gross = a + b + c
        of_split = lambda *kinds: sum((r["amount"] for r in d["split_a"] if r["kind"] in kinds), ZERO)
        from_split = {"basic_da": of_split("basic", "da"), "hra_received": of_split("hra"), "nps": of_split("nps")}
        pay = from_split["basic_da"] or d["basic_da"]
        hra = from_split["hra_received"] or d["hra_received"]
        nps = from_split["nps"] or d["nps_employer"]

        # HRA, s.10(13A): the lowest of HRA received, rent less a share of basic and DA, and a share of basic and DA
        rents = [r for r in d["rents"]]
        rent_months = sum((r["months"] for r in rents), ZERO)
        rent_year = sum((r["months"] * r["rent_pm"] for r in rents), ZERO)
        claims_hra = ctx.allowed("10(13A)") and any(e["kind"] == "hra" for e in d["exemptions"])
        hra_exempt = ZERO
        if claims_hra and months:
            pct = {k: ctx.param(f"hra_{k}_pct") / 100 for k in ("metro", "nonmetro", "rent_excess")}
            hra_exempt = _round(sum((r["months"] * max(ZERO, min(hra / months, r["rent_pm"] - pct["rent_excess"] * pay / months,
                                                                    pct["metro" if r["city"] == "metro" else "nonmetro"] * pay / months)) for r in rents), ZERO))

        # Item 2
        words = lambda k: F16_EXEMPTION_WORDS.get(k, k)
        exempts, lines_ex = [], []
        # exempt perquisites, kept by the earlier form in a block of their own: as they were worked out there
        perq_exempts, perq_free = [], ZERO
        for e in d["exempt_perqs"]:
            section = EXEMPT_PERQ_SECTION[e["kind"]]
            x = min(e["amount"], b - perq_free) if not section or ctx.allowed(section) else ZERO
            perq_exempts.append(x)
            perq_free += x
        for e in d["exemptions"]:
            section, v = F16_EXEMPTIONS.get(e["kind"], "other"), e["amount"]
            rule = "10(14)(ii)-children" if section == "other" else section  # an unnamed exemption: old regime only
            if not ctx.allowed(rule):
                if v or e["kind"] == "hra":
                    note("exempt", f"{words(e['kind'])} is not allowed in the new regime.")
                exempts.append(ZERO)
                continue
            if e["kind"] == "hra":
                if v:  # printed on the certificate, or typed in the earlier form: it stands until the rent is entered here
                    hra_exempt = v
                    note("exempt", "HRA exemption is as on the certificate. Fill the rent details to work it out.")
                exempts.append(hra_exempt)
                continue
            cap = self._cap(e["kind"], ctx, months, govt_any, b - perq_free)
            if cap is not None and v > cap:
                note("exempt", f"{words(e['kind'])}: limited to {indian(cap)}.")
            exempts.append(v if cap is None else min(v, cap))
        exempt = sum(exempts, ZERO) + perq_free
        net = max(ZERO, gross - exempt)

        # Items 4 and 6, as this certificate alone would have them; the sheet takes them once for all employers
        old = regime == "old"
        standard = min(net, ctx.param("std_deduction_16ia"))
        entertainment = ZERO
        if old and govt:
            cap = ctx.param("ent_allowance_cap")
            entertainment = min(d["ded_16ii"], cap, _round(pay * ctx.param("ent_allowance_pct") / 100) if pay else cap)
        ptax = d["ded_16iii"] if old else ZERO
        income = max(ZERO, net - standard - entertainment - ptax)

        # Item 10(f), s.80CCD(2)
        nps_limit = ZERO if pensioner else _round(pay * ctx.param("ded_80ccd2_pct_govt" if govt else "ded_80ccd2_pct") / 100)
        nps_80ccd2 = min(nps, nps_limit)
        quarters = {k: sum((q[k] for q in d["quarters"]), ZERO) for k in ("paid", "deducted", "deposited")}
        tds = quarters["deducted"] or d["tds"]

        # Errors stop saving
        if not d["employer_name"]:
            bad("name", "Enter the employer name.")
        if not is_valid_tan(d["tan"]):
            bad("tan", "Enter the TAN, like ABCD12345E.")
        if not category:
            bad("category", "Choose the type of employer.")
        if not months or period_from < start or period_to > end:
            bad("from", f"Period must be between {_long(start)} and {_long(end)}.")
        if not gross:
            bad("a", "Enter the salary.")
        if exempt > gross:
            bad("exempt", "Exempt amount cannot be more than the salary.")
        if claims_hra and not (hra and pay and rent_year):
            bad("exempt", "For HRA, fill HRA received, basic and DA, months and rent.")
        if claims_hra and hra + pay > a:
            bad("exempt", "HRA with basic and DA cannot be more than item 1(a).")
        if claims_hra and rent_months > months:
            bad("exempt", f"Rent is for {rent_months.normalize():f} months, but the job was for {months}.")
        if hra_exempt and any(r["pan"] and not is_valid_pan(r["pan"]) for r in rents):
            bad("exempt", "Landlord PAN should look like ABCDE1234F.")
        if hra_exempt and rent_year > ctx.param("rent_landlord_pan_limit") and any(r["months"] and r["rent_pm"] and not r["pan"] for r in rents):
            bad("exempt", f"Rent is above {indian(ctx.param('rent_landlord_pan_limit'))} a year. Enter the landlord PAN.")
        if sum(1 for e, x in zip(d["exemptions"], exempts) if e["kind"] in ("vrs", "retrenchment") and x) > 1:
            bad("exempt", "Claim only one: voluntary retirement or retrenchment.")
        if nps > a:
            bad("nps", "Employer NPS must be included in item 1(a).")
        if nps and not pay and not pensioner:
            bad("nps", "Enter basic and DA to work out the NPS limit.")
        if tds > gross:
            bad("tds", "Tax deducted cannot be more than the salary.")

        # Notes do not stop saving
        if months and months < YEAR_MONTHS:
            note("from", "Less than 12 months. If there was another employer, add it too.")
        if d["employer_regime"] and d["employer_regime"] != regime:
            note("exempt", "The employer used the other regime. Check the exempt amounts.")
        if d["ded_16iii"] and not old:
            note("ptax", "Not deducted in the new regime.")
        if nps > nps_limit and (pay or pensioner):
            note("nps", f"Limited to {indian(nps_limit)}.")
        if any(r["kind"] == "arr" and r["amount"] for r in d["split_a"]):
            note("a", "Arrears: file Form 10E first to claim relief u/s 89.")
        if quarters["deposited"] < quarters["deducted"]:
            note("tds", "Tax deposited is less than tax deducted. Check Form 26AS.")

        for e, x in zip(d["exemptions"], exempts):
            lines_ex.append({"section": F16_EXEMPTIONS.get(e["kind"], "other"), "label": words(e["kind"]) + (f": {e['description']}" if e.get("description") else ""),
                             "amount": x, "reported": e["amount"], "note": "" if x or not e["amount"] else "not allowed under the filing regime"})
        for e, x in zip(d["exempt_perqs"], perq_exempts):
            lines_ex.append({"section": EXEMPT_PERQ_SECTION[e["kind"]] or "other", "label": label("form16.exempt_perqs", e["kind"]) + (f": {e['description']}" if e.get("description") else ""),
                             "amount": x, "reported": e["amount"], "note": f"only {indian(x)} is exempt: perquisites u/s 17(2) are {indian(b)}" if x < e["amount"] else ""})
        lines = [line("1(d) Gross salary", gross, "sub"), line("2. Less: exempt allowances u/s 10", exempt, "sub")]
        lines += [line(f"  {x['label']}", x["amount"], note=x["note"]) for x in lines_ex]
        lines.append(line("3. Taxable salary (to the sheet)", net, "total"))
        if d["income_chargeable"]:
            ours = net - d["ded_16ia"] - d["ded_16ii"] - d["ded_16iii"]
            if ours != d["income_chargeable"]:
                lines.append(line("Check: Form 16 line 6 differs from gross - exemptions - s.16 deductions", d["income_chargeable"] - ours,
                                  note=f"Form 16 shows {indian(d['income_chargeable'])}"))
                note("income", f"Line 6 of the imported Form 16 shows {indian(d['income_chargeable'])}.")
        # basic by itself, for the HRA schedule of the return, where it is known apart from DA
        basic = of_split("basic") or (d["basic"] if d["basic"] and d["basic"] + d["da"] == pay else pay)
        first = rents[0] if rents else {"city": d["city"], "pan": d["landlord_pan"]}
        offer = [[k, words(k), ctx.allowed(F16_EXEMPTIONS[k])] for k, _ in F16_EXEMPTION_OFFER]
        form = {"regime": regime, "from": period_from, "to": period_to, "months": months, "category": category, "a": a, "b": b, "c": c, "gross": gross,
                "exempts": exempts, "exempt": exempt, "hra_exempt": hra_exempt, "net": net, "standard": standard, "entertainment": entertainment,
                "ptax": ptax, "income": income, "pay": pay, "hra": hra, "nps": nps, "nps_limit": nps_limit, "nps_80ccd2": nps_80ccd2, "tds": tds,
                "quarters": quarters, "from_split": from_split, "errors": errors, "notes": notes, "offer": offer,
                "words": {k: words(k) for k in F16_EXEMPTIONS}, "govt": govt, "perq_exempts": perq_exempts,
                "perq_words": {k: label("form16.exempt_perqs", k) for k in EXEMPT_PERQ_SECTION},
                "block": {f: block.get(m) or "" for f, m in F16_FROM_BLOCK}}
        return {"total": net, "lines": lines, "gross": gross, "exemptions": exempt, "s17_1": a, "s17_2": b, "s17_3": c,
                "basic_da": pay, "nps_employer": nps, "exemption_lines": lines_ex, "hra_exempt": hra_exempt,
                "hra_received": hra, "rent_paid": rent_year, "basic": basic, "hra_basic_da": pay, "metro": first["city"] == "metro",
                "landlord_pan": first["pan"].upper(), "professional_tax": d["ded_16iii"], "std_deduction_reported": d["ded_16ia"],
                "tds": tds, "tan": d["tan"], "employer_regime": d["employer_regime"], "form": form,
                "blocking_errors": [e["text"] for e in errors],
                "running": {"gross": gross, "exemptions": exempt, "net": net},
                "foot": {"gross": {"amount": gross}, "exemptions": {"amount": sum((e["amount"] for e in d["exemptions"]), ZERO), "exempt": exempt},
                         "net_salary": {"exempt": net}, "taxable": {"amount": net}}}

    @staticmethod
    def _cap(k, ctx, months, govt_any, perquisites):
        """The highest exemption an item 2 line may take, from the rule table; None: no rupee limit here (the CA types the
        exempt figure, worked out with the calculators of the detailed schedule)."""
        big = Decimal("1e15")
        if k == "children":  # the children education and the hostel allowance together, two children, the full year
            facts = {"received": big, "months": YEAR_MONTHS, "children": 2}
            return ctx.capped("10(14)(ii)-children", big, **facts) + ctx.capped("10(14)(ii)-hostel", big, **facts)
        if k == "transport":
            return ctx.capped("10(14)(ii)-transport-disabled", big, received=big, months=months)
        if k == "gratuity":
            return ctx.param("gratuity_exempt_limit_govt" if govt_any else "gratuity_exempt_limit")
        if k == "leave":
            return None if govt_any else ctx.param("leave_encash_exempt_limit")
        if k in ("vrs", "retrenchment"):
            return ctx.capped(F16_EXEMPTIONS[k], big, received=big)
        if k == "ptx":
            return perquisites
        return None

    def linked(self, data):
        return {"ded_16iii": "pt_employer", "ded_16ii": "ent_allowance", **({} if any(q["deducted"] for q in data["quarters"]) else {"tds": "tds_salary"})}

    def apply(self, row, data, outputs, user_source="F16"):
        block = row.parent_row
        if block is not None:
            meta = dict(block.meta)
            for src, dst in F16_FROM_BLOCK:
                if data.get(src):
                    meta[dst] = self.to_json(data[src])
            block.meta = meta
            block.save()
        _set_linked(row, "pt_employer", data["ded_16iii"] or None, user_source)
        _set_linked(row, "ent_allowance", data["ded_16ii"] or None, user_source)
        _set_linked(row, "tds_salary", outputs.get("tds") or None, user_source)
        if data.get("employer_regime"):
            comp = row.computation
            comp.employer_regime = data["employer_regime"]  # recorded; filing_regime is never touched here
            comp.save(update_fields=["employer_regime", "updated_at", "updated_by"])


@register
class Section89A(Schedule):
    code = "s89a"
    title = "Section 89A - Income from retirement benefit account"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Specified account in a notified country", "fields": [
            select("country", "Country (Notification 24/2022)", [["US", "United States"], ["UK", "United Kingdom"], ["CA", "Canada"]]),
            text("account", "Account details"),
            amount("taxable", "Income taxable in India this year (withdrawn / taxed in that country)"),
        ]}]}

    def compute(self, d, ctx):
        return {"total": d["taxable"], "lines": [line("Income from retirement benefit account u/s 89A", d["taxable"], "total")]}
