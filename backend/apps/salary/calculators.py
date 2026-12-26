"""
Level 3 of the salary schedule: the calculator behind the "..." of one picked row. Each is an ordinary Schedule whose
data lives in that row's "detail". compute() returns what the parent block needs:

  exemption calculators   received, exempt, total (= exempt), lines
  perquisite calculators  total (= taxable value), lines

ctx.extra carries what the parent already knows (salary for the period, whether gratuity was received ...). Every
rate and limit comes from the rule tables; the arithmetic is in services.py.
"""
from __future__ import annotations

from decimal import Decimal

from django.core.exceptions import ValidationError

from apps.computation.schedule_registry import (
    MONTHS, ZERO, Schedule, amount, boolean, line, number, register, select, text, with_default,
)
from apps.core.validators import is_valid_pan

from . import services as calc


GOVERNMENT = ("government", "state")  # in service; a pensioner of the Government had a Government employer, which decides the exemptions on retirement


def category_of(meta: dict | None) -> str:
    category = (meta or {}).get("employer_category") or "other"
    return "government" if category in (*GOVERNMENT, "pensioner_cg", "pensioner_sg") else category


def employer_category(ctx) -> str:
    return category_of(ctx.block_meta)


def gratuity_terms(ctx) -> calc.GratuityTerms:
    p = lambda k: ctx.param(f"gratuity_{k}")
    return calc.GratuityTerms(p("exempt_limit"), p("days"), p("month_days"), p("round_up_months"), p("uncovered_den"))


CA_BOX = boolean("ca_confirmed", "Confirmed by the CA", "The figure counts either way. Until this is ticked, Pending issues asks the CA to confirm the working")


def to_confirm(d, what: str, needed=True) -> dict:
    """The "CA to confirm" flag of a working: SAL019 asks until the box is ticked."""
    return {"confirm": what} if needed and not d.get("ca_confirmed") else {}


def mark_used(lines: list, result: Decimal) -> list:
    """Says beside the first of several figures compared that it is the one taken."""
    compared = [x for x in lines if x["style"] == "normal" and x["amount"] is not None and not x["label"].startswith("Exempt")]
    if result > 0 and len(compared) > 1:
        hit = next((x for x in compared if x["amount"] == result and not x["note"]), None)
        if hit:
            hit["note"] = "used: the least"
    return lines


def _lines(working):
    return [line(label, amt) for label, amt in working]


def _not_entered(needed, so: str = "") -> str:
    """"the years of service and the last drawn salary are not entered, so nothing is exempt"; needed: (value, words)."""
    need = [words for value, words in needed if not value]
    return f"{' and '.join(need)} {'are' if len(need) > 1 else 'is'} not entered{so}" if need else ""


class ExemptionCalculator(Schedule):
    section = ""

    def missing(self, d, facts):
        received = d.get("received") or any(m.get("hra_received") for m in d.get("months", []) if isinstance(m, dict))
        return "" if received else super().missing(d, facts) or "the amount received is not entered"

    def finish(self, ctx, received: Decimal, exempt: Decimal, lines: list, **more) -> dict:
        note = ""
        mark_used(lines, exempt)
        if not ctx.allowed(self.section):
            exempt, note = ZERO, "Not exempt in the new regime: fully taxable"
        lines = lines + [line(f"Exempt u/s {self.section}", exempt, "total", note), line("Taxable", received - exempt)]
        return {"total": exempt, "received": received, "exempt": exempt, "note": note, "lines": lines, **more}


@register
class HraCalculator(ExemptionCalculator):
    code = "calc_hra"
    title = "House rent allowance u/s 10(13A), Rule 2A"
    section = "10(13A)"

    MONTHLY = {
        "title": "Month by month", "note": "Salary = basic + DA forming part of retirement benefits + commission as a fixed "
            "percentage of turnover. Leave the salary column blank to spread the year's salary evenly. "
            "{t:hra_metro_cities} get {p:hra_metro_pct}%, other cities {p:hra_nonmetro_pct}%.",
        "grid": {"name": "months", "rows": MONTHS, "columns": [
            amount("salary", "Salary"), amount("rent_paid", "Rent paid"), text("city", "City"), amount("hra_received", "HRA received")]}}

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            self.MONTHLY,
            {"title": "Landlord", "fields": [
                text("landlord_name", "Landlord name"),
                text("landlord_pan", "Landlord PAN", "Required when the year's rent is more than Rs {p:rent_landlord_pan_limit}"),
            ]},
        ]}

    def clean(self, data):
        out = super().clean(data)
        out["landlord_pan"] = out["landlord_pan"].upper()
        if out["landlord_pan"] and not is_valid_pan(out["landlord_pan"]):
            raise ValidationError("Landlord PAN is not in the PAN format (5 letters, 4 digits, 1 letter).")
        return out

    def compute(self, d, ctx):
        metro = ctx.param_text("hra_metro_cities")
        spread = all(m["salary"] == 0 for m in d["months"])
        annual = ctx.extra.get("hra_salary", ZERO)
        months = [calc.HraMonth(label, annual / 12 if spread else m["salary"], m["hra_received"], m["rent_paid"], calc.is_metro(m["city"], metro))
                  for label, m in zip(MONTHS, d["months"])]
        pct = {k: ctx.param(f"hra_{k}_pct") for k in ("metro", "nonmetro", "rent_excess")}
        total, working = calc.hra_exemption(months, pct["metro"], pct["nonmetro"], pct["rent_excess"])
        metro_pct, other_pct, excess_pct = (f"{pct[k].normalize():f}%" for k in ("metro", "nonmetro", "rent_excess"))
        for w in working:
            w["taken"] = "-" if w["exempt"] == 0 else "HRA received" if w["exempt"] == w["hra_received"] else \
                f"Rent less {excess_pct}" if w["exempt"] == w["rent_less_10pct"] else (metro_pct if w["metro"] else other_pct) + " of salary"
        tot = lambda k: sum((w[k] for w in working), ZERO)
        received, rent = tot("hra_received"), sum((m["rent_paid"] for m in d["months"]), ZERO)
        lines = [
            line("(a) HRA received, 12 months", received),
            line(f"(b) Rent paid less {excess_pct} of salary, 12 months", tot("rent_less_10pct")),
            line(f"(c) {metro_pct} / {other_pct} of salary, 12 months", tot("pct_of_salary")),
            line("Least of the three, taken month by month", total, "computed",
                 "salary spread evenly over 12 months" if spread else ""),
        ]
        if rent > ctx.param("rent_landlord_pan_limit") and not d["landlord_pan"]:
            lines.append(line("Landlord PAN is required: the year's rent is above the limit", rent, note="see Pending issues"))
        return self.finish(ctx, received, total, lines, hra_months=working, rent_paid=rent, landlord_pan=d["landlord_pan"])


def filled(months) -> bool:
    return any(m["hra_received"] or m["rent_paid"] for m in months)


@register
class HraMonths(HraCalculator):
    """House rent allowance as a row of the Allowances group: received, rent paid and the city for the whole year are
    typed on the row. Where the rent, the city or the salary changed during the year the month-by-month table behind
    "..." is filled instead, and then it alone counts."""
    code = "calc_hra_months"

    def schema(self, ctx=None):
        months = {**self.MONTHLY, "note": "Only where the rent, the city or the salary changed during the year. What is filled here "
                                          "takes the place of the figures on the row. " + self.MONTHLY["note"]}
        return {"title": self.title, "sections": [months]}

    def clean(self, data):
        return ExemptionCalculator.clean(self, data)

    def compute(self, d, ctx):
        pct = {k: ctx.param(f"hra_{k}_pct") for k in ("metro", "nonmetro", "rent_excess")}
        named = {k: f"{v.normalize():f}%" for k, v in pct.items()}
        if filled(d["months"]):
            out = super().compute(d, ctx)
            work, received, rent = out["hra_months"], out["received"], out["rent_paid"]
            city = named["metro"] if all(w["metro"] for w in work) else named["nonmetro"] if not any(w["metro"] for w in work) else f"{named['nonmetro']} / {named['metro']}"
            out["given"] = {"received": received, "rent_paid": rent}
            used = "the least of the three in each month, added up"
        else:
            received, rent, metro = d.get("received", ZERO), d.get("rent_paid", ZERO), d.get("city") == "metro"
            total, work = calc.hra_exemption([calc.HraMonth("Year", ctx.extra.get("hra_salary", ZERO), received, rent, metro)],
                                             pct["metro"], pct["nonmetro"], pct["rent_excess"])
            city = named["metro"] if metro else named["nonmetro"]
            used = "HRA received" if total == received else f"rent paid in excess of {named['rent_excess']} of salary" if total == work[0]["rent_less_10pct"] else f"{city} of the salary"
            lines = [line("(a) HRA received", received), line(f"(b) Rent paid less {named['rent_excess']} of salary", work[0]["rent_less_10pct"]),
                     line(f"(c) {city} of salary", work[0]["pct_of_salary"]), line("Least of the three", total, "computed")]
            if rent > ctx.param("rent_landlord_pan_limit") and not d.get("landlord_pan"):
                lines.append(line("Landlord PAN is required: the year's rent is above the limit", rent, note="see Pending issues"))
            out = self.finish(ctx, received, total, lines, hra_months=[], rent_paid=rent, landlord_pan=d.get("landlord_pan", ""))
        out["metro"] = any(w["metro"] for w in work)
        if received:
            total_of = lambda k: sum((w[k] for w in work), ZERO)
            out["block"] = [line("HRA received", received), line("Rent paid", rent), line(f"{city} of the salary", total_of("pct_of_salary")),
                            line(f"Rent paid in excess of {named['rent_excess']} of salary", total_of("rent_less_10pct")),
                            line("Exempt: the least of HRA received, the percentage and the excess rent", out["exempt"], "computed", out["note"] or f"used: {used}")]
        return out


@register
class LtaCalculator(ExemptionCalculator):
    code = "calc_lta"
    title = "Leave travel allowance u/s 10(5), Rule 2B"
    section = "10(5)"
    BLOCKS = [["2022-2025", "Calendar years 2022 to 2025"], ["2026-2029", "Calendar years 2026 to 2029"]]
    JOURNEYS = [["1", "None: this is the first of the block"], ["2", "One: this is the second of the block"],
                ["carry", "Carried over from the last block (in the first calendar year only)"], ["more", "Two or more: nothing is exempt"]]

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Journey", "note": "Travel within India only; fare by the shortest route. "
            "Two journeys in a block of four calendar years.", "fields": [
                amount("received", "LTA received"), amount("cost", "Spent on fares"),
                amount("fare_limit", "Fare limit of Rule 2B", "Economy air fare, or first class AC rail fare, by the shortest route"),
                select("block", "Block of four years", self.BLOCKS), select("journey", "Journeys already used", self.JOURNEYS),
                text("places", "Travel from / to and dates"), CA_BOX,
            ]}]}

    def compute(self, d, ctx):
        third = d["journey"] == "more"
        limit = d.get("fare_limit", ZERO)
        exempt = ZERO if third else min(d["received"], d["cost"], *([limit] if limit else []))
        lines = [line("LTA received", d["received"]), line("Spent on fares", d["cost"]),
                 line("Fare limit of Rule 2B", limit or None, note="" if limit else "not entered, so not compared")]
        if third:
            lines.append(line("Two journeys of this block are already used: nil", ZERO))
        return self.finish(ctx, d["received"], exempt, lines, **to_confirm(d, "the journeys of the block and the fare limit", exempt and ctx.allowed(self.section)))


@register
class GratuityCalculator(ExemptionCalculator):
    code = "calc_gratuity"
    title = "Gratuity u/s 10(10)"
    section = "10(10)"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Gratuity received", "note": "Government employees are fully exempt: "
            "set the category in the employer's details.", "fields": [
                amount("received", "Gratuity received"),
                with_default(boolean("covered", "Covered by the Payment of Gratuity Act, 1972"), True),
                amount("last_drawn", "Last drawn monthly salary (basic + DA)", "If covered by the Act: x {p:gratuity_days}/{p:gratuity_month_days} x years"),
                amount("average", "Average monthly salary of the last 10 months", "If not covered: x 1/{p:gratuity_uncovered_den} x completed years"),
                number("years", "Service: completed years"), number("months", "Service: extra months", "Covered: over {p:gratuity_round_up_months} months counts as a year"),
                amount("earlier", "Gratuity exempted earlier (other employers)"),
            ]}]}

    def missing(self, d, facts):
        pay = (d["last_drawn"], "the last drawn salary") if d["covered"] else (d["average"], "the average salary of the last 10 months")
        return super().missing(d, facts) or ("" if facts.get("government") else _not_entered((pay, (d["years"] or d["months"], "the years of service")), ", so nothing is exempt"))

    def compute(self, d, ctx):
        exempt, work = calc.gratuity_exemption(d["received"], employer_category(ctx), d["covered"], d["last_drawn"], d["average"],
                                               int(d["years"]), int(d["months"]), gratuity_terms(ctx), d["earlier"])
        return self.finish(ctx, d["received"], exempt, _lines(work))


@register
class LeaveCalculator(ExemptionCalculator):
    code = "calc_leave"
    title = "Leave encashment u/s 10(10AA)"
    section = "10(10AA)"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "On retirement or resignation", "note": "Leave encashed while in service is "
            "fully taxable: enter it as 'Leave salary' in section 17(1).", "fields": [
                amount("received", "Leave encashment received"),
                amount("average", "Average monthly salary of the 10 months before retirement"),
                number("years", "Completed years of service"),
                with_default(number("credit", "Leave credit per year (days)", "Counted at most {p:leave_encash_days_per_year} days a year"), 30),
                number("availed", "Leave availed / encashed during service (days)"),
                amount("earlier", "Leave encashment exempted earlier"),
            ]}]}

    def missing(self, d, facts):
        return super().missing(d, facts) or ("" if facts.get("government") else _not_entered(
            ((d["average"], "the average salary of the 10 months"), (d["years"], "the years of service")), ", so nothing is exempt"))

    def compute(self, d, ctx):
        exempt, work = calc.leave_encashment_exemption(
            d["received"], employer_category(ctx), d["average"], int(d["years"]), d["credit"], d["availed"],
            ctx.param("leave_encash_exempt_limit"), ctx.param("leave_encash_days_per_year"), ctx.param("leave_encash_avg_months"), d["earlier"])
        return self.finish(ctx, d["received"], exempt, _lines(work))


@register
class PensionCalculator(ExemptionCalculator):
    code = "calc_pension"
    title = "Commuted pension u/s 10(10A)"
    section = "10(10A)"
    GRATUITY = [["auto", "As entered in this schedule"], ["yes", "Yes, gratuity also received"], ["no", "No gratuity"]]

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Commutation", "fields": [
            amount("received", "Commuted pension received"), number("pct", "Percentage of pension commuted"),
            select("gratuity", "Gratuity received?", self.GRATUITY, "With gratuity 1/{p:commuted_pension_den_with_gratuity}, without 1/{p:commuted_pension_den_without_gratuity} of the full value is exempt"),
        ]}]}

    def missing(self, d, facts):
        return super().missing(d, facts) or ("" if facts.get("government") else _not_entered(((d["pct"], "the percentage of pension commuted"),), ", so nothing is exempt"))

    def compute(self, d, ctx):
        gratuity = d["gratuity"] == "yes" or (d["gratuity"] == "auto" and ctx.extra.get("gratuity_received", False))
        exempt, work = calc.commuted_pension_exemption(d["received"], d["pct"], employer_category(ctx), gratuity,
                                                       ctx.param("commuted_pension_den_with_gratuity"), ctx.param("commuted_pension_den_without_gratuity"))
        return self.finish(ctx, d["received"], exempt, _lines(work))


# ---------------------------------------------------------------- perquisites

@register
class AccommodationCalculator(Schedule):
    code = "calc_accommodation"
    title = "Rent-free or concessional accommodation - Rule 3(1)"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Accommodation", "fields": [
            select("kind", "Provided how", [["owned", "Owned by the employer"], ["leased", "Leased by the employer"], ["government", "Government accommodation"]]),
            select("population", "City population (2011 census)", [["above_40l", "Above 40 lakh"], ["15_to_40l", "15 to 40 lakh"], ["other", "Other"]]),
            amount("salary", "Salary for the period", "Blank = worked out from this schedule"),
            amount("lease_rent", "Lease rent paid by the employer"), amount("licence_fee", "Licence fee (government)"),
            with_default(number("months", "Months provided"), 12), amount("recovered", "Rent recovered from the employee"),
            amount("furniture_cost", "Cost of furniture provided"), amount("furniture_hire", "Furniture hire charges"),
        ]}]}

    def missing(self, d, facts):
        need = {"leased": (d["lease_rent"], "the lease rent paid by the employer"), "government": (d["licence_fee"], "the licence fee")}.get(d["kind"])
        return _not_entered((need,)) if need else ""  # a house the employer owns is valued on the salary alone

    def compute(self, d, ctx):
        months = d["months"] or Decimal(12)
        salary = d["salary"] or ctx.extra.get("accommodation_salary", ZERO) * months / 12
        value = calc.accommodation_perquisite(
            d["kind"], d["population"], salary, d["lease_rent"], months, d["recovered"], d["furniture_cost"], d["furniture_hire"],
            ctx.param("accommodation_pct_above_40l"), ctx.param("accommodation_pct_15_40l"), ctx.param("accommodation_pct_other"),
            ctx.param("furniture_pct"), d["licence_fee"])
        return {"total": value, "lines": [line("Salary for the period", salary), line("Less: recovered from the employee", d["recovered"]),
                                          line("Value of the perquisite", value, "total")]}


@register
class EsopCalculator(Schedule):
    code = "calc_esop"
    title = "ESOP / sweat equity - Rule 3(8)"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Shares allotted", "fields": [
            text("company", "Company"), amount("fmv", "Fair market value per share on the date of exercise"),
            amount("price", "Exercise price paid per share"), number("shares", "Number of shares"),
        ]}]}

    def missing(self, d, facts):
        return _not_entered(((d["fmv"], "the fair market value"), (d["shares"], "the number of shares")))

    def compute(self, d, ctx):
        value = calc.esop_perquisite(d["fmv"], d["price"], d["shares"])
        return {"total": value, "lines": [line("Benefit per share", max(ZERO, d["fmv"] - d["price"])), line("Value of the perquisite", value, "total")]}


@register
class LoanCalculator(Schedule):
    code = "calc_loan"
    title = "Interest-free or concessional loan - Rule 3(7)(i)"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Loan from the employer", "fields": [
            amount("principal", "Maximum outstanding balance"), number("sbi_rate", "SBI rate on 1 April (%)"),
            number("charged_rate", "Rate charged by the employer (%)"), with_default(number("months", "Months outstanding"), 12),
            amount("aggregate", "Aggregate of all loans", "Blank = this loan only. Up to Rs {p:perq_loan_exempt_limit} in all: no perquisite"),
            boolean("medical", "For treatment of specified diseases (Rule 3A)"),
            text("disease", "Disease and patient", "For a medical loan"),
            amount("reimbursed", "Part of the medical loan repaid by insurance", "Only this part is charged"), CA_BOX,
        ]}]}

    def missing(self, d, facts):
        return _not_entered(((d["principal"], "the outstanding balance"), (d["sbi_rate"] or d["medical"] and not d.get("reimbursed"), "SBI's rate of interest")))

    def compute(self, d, ctx):
        limit = ctx.param("perq_loan_exempt_limit")
        aggregate = d["aggregate"] or d["principal"]
        charged = min(d.get("reimbursed", ZERO), d["principal"]) if d["medical"] else d["principal"]
        value = calc.loan_perquisite(charged, d["sbi_rate"], d["charged_rate"], d["months"] or 12, aggregate, False, limit)
        small = aggregate <= limit
        note = "loans in all do not exceed the limit" if small else "specified disease: only the part repaid by insurance is charged" if d["medical"] else ""
        lines = [line("Aggregate of loans", aggregate), line("Exempt up to, for all loans", limit)]
        if not small:
            lines += [line("Loan that is charged", charged), line(f"Interest at SBI's rate less the rate charged: {max(ZERO, d['sbi_rate'] - d['charged_rate']).normalize():f}% for {(d['months'] or 12):.0f} months", value)]
        return {"total": value, "lines": [*lines, line("Value of the perquisite", value, "total", note)],
                **to_confirm(d, "a loan for the treatment of a specified disease", d["medical"] and not small)}


@register
class CarCalculator(Schedule):
    code = "calc_car"
    title = "Motor car - Rule 3(2)"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Car", "note": "For a second car used partly privately, choose 'Wholly personal'.", "fields": [
            select("basis", "Value", [["rule", "Work out under Rule 3(2)"], ["given", "Take the value from Form 12BA"]]),
            amount("given_value", "Value as per Form 12BA"),
            select("owner", "Owned or hired by", [["employer", "Employer"], ["employee", "Employee"]]),
            select("use", "Used for", [["mixed", "Partly official, partly personal"], ["personal", "Wholly personal"], ["official", "Wholly official (log book kept)"]]),
            select("expenses_by", "Running costs met by", [["employer", "Employer"], ["employee", "Employee"]]),
            boolean("big_engine", "Engine above 1.6 litres"), boolean("driver", "Chauffeur provided"),
            with_default(number("months", "Months provided"), 12),
            amount("running_cost", "Actual running and maintenance cost"), amount("driver_salary", "Chauffeur's salary"),
            amount("car_cost", "Cost of the car (owned)"), amount("hire", "Hire charges (hired)"), amount("recovered", "Recovered from the employee"), CA_BOX,
        ]}]}

    def missing(self, d, facts):
        if d["basis"] == "given":
            return _not_entered(((d["given_value"], "the value as per Form 12BA"),))
        spent = (d["running_cost"] or d["driver_salary"], "the running cost met by the employer")
        if d["use"] == "official" or d["owner"] == "employee" and d["expenses_by"] != "employer":
            return ""  # no perquisite, whatever was spent
        if d["owner"] == "employee":
            return _not_entered((spent,))
        return _not_entered(((d["car_cost"] or d["hire"], "the cost or the hire of the car"),)) if d["use"] == "personal" else ""  # else a fixed value a month

    def compute(self, d, ctx):
        if d["basis"] == "given":
            value, work = max(ZERO, d["given_value"] - d["recovered"]), [("Value as per Form 12BA", d["given_value"]), ("Less: recovered from the employee", d["recovered"])]
            work.append(("Value of the perquisite", value))
        else:
            rates = {k: ctx.param(f"perq_car_{k}") for k in ("small_incl", "big_incl", "small_excl", "big_excl", "driver", "wear_pct")}
            value, work = calc.car_perquisite(d["owner"], d["use"], d["expenses_by"], d["big_engine"], d["driver"], d["months"], d["running_cost"],
                                              d["driver_salary"], d["car_cost"], d["hire"], d["recovered"], rates)
        own = d["owner"] == "employee" and d["expenses_by"] == "employer"
        return {"total": value, "lines": _lines(work), **to_confirm(d, "the employee's own car, run by the employer" if own else "a car used only privately",
                                                                    d["basis"] != "given" and d["use"] != "official" and (own or d["owner"] == "employer" and d["use"] == "personal"))}


@register
class TransportCalculator(Schedule):
    code = "calc_transport"
    title = "Employer's transport - Rule 3(6)"
    KINDS = [["private", "Private journeys: the employer carries passengers or goods as a business"],
             ["office", "Between home and office, or on duty"], ["carrier", "Employee of an airline or the railways"]]

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Journeys", "note": "Charged only to a specified employee: see 'Specified employee' in the employer's details.", "fields": [
            select("kind", "What is provided", self.KINDS), amount("value", "Price the public pays for the same journeys"),
            amount("recovered", "Recovered from the employee"), text("description", "Details"), CA_BOX,
        ]}]}

    def missing(self, d, facts):
        return _not_entered(((d["value"], "the price the public pays"),)) if d["kind"] == "private" else ""

    def compute(self, d, ctx):
        specified, why = ctx.extra.get("specified", (True, ""))
        value = max(ZERO, d["value"] - d["recovered"]) if d["kind"] == "private" and specified else ZERO
        note = {"office": "journeys to the office and on duty are not a perquisite", "carrier": "Rule 3(6) leaves out airlines and the railways"}.get(
            d["kind"], why if specified else f"nothing is charged: {why}")
        return {"total": value, "lines": [line("Price the public pays", d["value"]), line("Less: recovered from the employee", d["recovered"]),
                                          line("Value of the perquisite", value, "total", note)],
                "note": note, **to_confirm(d, "the value of the employer's transport", d["value"])}


@register
class MedicalCalculator(Schedule):
    """s.17(2), proviso: what the employer pays for treatment is no perquisite in the cases listed there."""
    code = "calc_medical"
    title = "Medical treatment - proviso to s.17(2)"
    KINDS = [["other", "Any other treatment, or bills repaid"], ["own", "Hospital or clinic of the employer"],
             ["government", "Hospital of the Government or a local authority, or one approved for its staff"],
             ["prescribed", "Prescribed disease, in a hospital approved by the Chief Commissioner (Rule 3A)"],
             ["insurance", "Health insurance premium, approved scheme"], ["abroad", "Treatment abroad"]]
    FREE = {"own": "the employer's own hospital", "government": "a Government or approved hospital", "prescribed": "a prescribed disease in an approved hospital",
            "insurance": "health insurance premium"}

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "Treatment", "fields": [select("kind", "What the employer paid for", self.KINDS), amount("value", "Paid by the employer", "Abroad: treatment and stay, without the travel"),
                                              amount("recovered", "Recovered from the employee"), text("description", "Patient and details"), CA_BOX]},
            {"title": "Treatment abroad", "note": "Fill only for treatment abroad: the patient and one attendant.", "fields": [
                amount("rbi_limit", "Treatment and stay: allowed by the Reserve Bank"), amount("travel", "Travel paid by the employer"),
                amount("gti", "Gross total income without this travel", "Up to Rs {p:perq_medical_travel_gti} the travel is not a perquisite")]}]}

    def missing(self, d, facts):
        if d["kind"] == "abroad":
            return _not_entered(((d["value"] or d["travel"], "the amount paid by the employer"), (d["rbi_limit"] or not d["value"], "the amount allowed by the Reserve Bank"),
                                 (d["gti"] or not d["travel"], "the gross total income")), ", so nothing is left out")
        return _not_entered(((d["value"], "the amount paid by the employer"),))

    def compute(self, d, ctx):
        from .schedules import indian
        abroad, paid = d["kind"] == "abroad", d["value"] + (d["travel"] if d["kind"] == "abroad" else ZERO)
        lines = [line("Paid by the employer", paid)]
        if abroad:
            limit = ctx.param("perq_medical_travel_gti")
            stay, travel = min(d["value"], d["rbi_limit"]), d["travel"] if ZERO < d["gti"] <= limit else ZERO
            free, note = stay + travel, "treatment abroad"
            lines += [line("Not a perquisite: treatment and stay, up to what the Reserve Bank allows", stay),
                      line(f"Not a perquisite: travel, where the gross total income is not above {indian(limit)}", travel, note="" if d["gti"] or not d["travel"] else "the gross total income is not entered")]
        else:
            free = paid if d["kind"] in self.FREE else ZERO
            note = f"not a perquisite: {self.FREE[d['kind']]}" if free else "taxed in full"
            lines.append(line("Not a perquisite", free, note=self.FREE.get(d["kind"], "")))
        value = max(ZERO, paid - free - d["recovered"])
        return {"total": value, "note": note, "lines": [*lines, line("Less: recovered from the employee", d["recovered"]), line("Value of the perquisite", value, "total")],
                **to_confirm(d, "the conditions of medical treatment paid by the employer", paid)}
