"""
Section 10 exemption calculators and section 17 valuations for the salary head. Pure functions: every limit comes
in as an argument (read from the rule tables by the caller), so each is unit-tested on its own.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal(0)
HUNDRED = Decimal(100)
CITY_ALIASES = {"new delhi": "delhi", "bombay": "mumbai", "calcutta": "kolkata", "madras": "chennai"}


def is_metro(city: str, metro_cities: str) -> bool:
    """metro_cities is the param text 'Delhi,Mumbai,Kolkata,Chennai' for the AY."""
    c = (city or "").strip().lower()
    c = CITY_ALIASES.get(c, c)
    return c in {m.strip().lower() for m in metro_cities.split(",") if m.strip()}


@dataclass
class HraMonth:
    label: str
    salary: Decimal  # basic + DA forming part of retirement benefits + commission as fixed % of turnover
    hra_received: Decimal
    rent_paid: Decimal
    metro: bool


def hra_exemption(months: list[HraMonth], metro_pct: Decimal, nonmetro_pct: Decimal, rent_excess_pct: Decimal):
    """s.10(13A) with Rule 2A, month by month: least of (a) HRA received, (b) rent paid minus 10% of salary,
    (c) 50% of salary (metro) or 40% (elsewhere). Months without HRA or without rent give nil."""
    total = ZERO
    working = []
    for m in months:
        a = m.hra_received
        b = max(ZERO, m.rent_paid - m.salary * rent_excess_pct / HUNDRED)
        c = m.salary * (metro_pct if m.metro else nonmetro_pct) / HUNDRED
        exempt = ZERO if (a <= 0 or m.rent_paid <= 0) else max(ZERO, min(a, b, c))
        total += exempt
        working.append({"month": m.label, "salary": m.salary, "hra_received": a, "rent_less_10pct": b,
                        "pct_of_salary": c, "metro": m.metro, "exempt": exempt})
    return total, working


@dataclass(frozen=True)
class GratuityTerms:
    """The figures of s.10(10), from the rule table."""
    limit: Decimal  # ceiling on the exemption
    days: Decimal  # covered by the Act: days' wages for a year of service ...
    month_days: Decimal  # ... out of this many working days in a month
    round_up_months: Decimal  # covered: a part year above this many months counts as a year
    uncovered_den: Decimal  # not covered: 1/this of a month's average salary for a year


def completed_years_for_gratuity(years: int, months: int, covered: bool, round_up_months: Decimal) -> int:
    """Covered by the Payment of Gratuity Act: a part year above six months counts as a full year.
    Not covered: only completed years count; any fraction is ignored."""
    years, months = int(years or 0), int(months or 0)
    if covered and months > round_up_months:
        return years + 1
    return years


def gratuity_exemption(received: Decimal, category: str, covered: bool, last_drawn_salary: Decimal,
                       average_salary_10m: Decimal, years: int, months: int, terms: GratuityTerms,
                       already_exempt: Decimal = ZERO):
    """s.10(10). Government employees: fully exempt. Covered by the Payment of Gratuity Act: least of the
    ceiling, 15/26 x last drawn salary x completed years, amount received. Not covered: least of the ceiling,
    1/2 x average salary of the last 10 months x completed years, amount received. The ceiling is reduced by
    gratuity exempted earlier (from a previous employer)."""
    received = Decimal(received or 0)
    if received <= 0:
        return ZERO, []
    if category == "government":
        return received, [("Government employee: fully exempt u/s 10(10)(i)", received)]
    ceiling = max(ZERO, terms.limit - Decimal(already_exempt or 0))
    yrs = completed_years_for_gratuity(years, months, covered, terms.round_up_months)
    if covered:
        formula_amt = Decimal(last_drawn_salary or 0) * terms.days / terms.month_days * yrs
        label = f"{terms.days:.0f}/{terms.month_days:.0f} x last drawn salary x {yrs} years"
    else:
        formula_amt = Decimal(average_salary_10m or 0) / terms.uncovered_den * yrs
        label = f"1/{terms.uncovered_den:.0f} x average salary of 10 months x {yrs} completed years"
    exempt = max(ZERO, min(ceiling, formula_amt, received))
    return exempt, [("Ceiling (less earlier exemption)", ceiling), (label, formula_amt), ("Amount received", received),
                    ("Exempt: least of the three", exempt)]


def leave_encashment_exemption(received: Decimal, category: str, average_salary_10m: Decimal, completed_years: int,
                               credit_days_per_year: Decimal, availed_days: Decimal, limit: Decimal,
                               days_cap: Decimal, avg_months: Decimal, already_exempt: Decimal = ZERO,
                               on_retirement: bool = True):
    """s.10(10AA), on retirement or resignation only (encashment during service is fully taxable). Central/State
    Government: fully exempt. Others: least of the ceiling (less earlier exemption), amount received, 10 months'
    average salary, and cash equivalent of unavailed leave (credit at most 30 days per completed year)."""
    received = Decimal(received or 0)
    if received <= 0:
        return ZERO, []
    if not on_retirement:
        return ZERO, [("Encashed during service: fully taxable", received)]
    if category == "government":
        return received, [("Central / State Government employee: fully exempt u/s 10(10AA)(i)", received)]
    avg = Decimal(average_salary_10m or 0)
    ceiling = max(ZERO, Decimal(limit) - Decimal(already_exempt or 0))
    per_year = min(Decimal(credit_days_per_year or 0), Decimal(days_cap))
    leave_days = max(ZERO, per_year * int(completed_years or 0) - Decimal(availed_days or 0))
    cash_equiv = leave_days * avg / 30
    ten_months = avg * Decimal(avg_months)
    exempt = max(ZERO, min(ceiling, received, ten_months, cash_equiv))
    return exempt, [("Ceiling (less earlier exemption)", ceiling), ("Amount received", received),
                    (f"{avg_months} months' average salary", ten_months),
                    (f"Cash equivalent of {leave_days} days unavailed leave", cash_equiv), ("Exempt: least of the four", exempt)]


def commuted_pension_exemption(received: Decimal, pct_commuted: Decimal, category: str, gratuity_received: bool,
                               den_with: Decimal, den_without: Decimal):
    """s.10(10A). Government: fully exempt. Others: 1/3 of the full commuted value if gratuity is also received,
    1/2 if not. Full commuted value = amount received x 100 / percentage commuted."""
    received = Decimal(received or 0)
    if received <= 0:
        return ZERO, []
    if category == "government":
        return received, [("Government employee: fully exempt u/s 10(10A)(i)", received)]
    pct = Decimal(pct_commuted or 0)
    if pct <= 0 or pct > 100:
        return ZERO, [("Percentage of pension commuted is needed", ZERO)]
    full = received * HUNDRED / pct
    den = Decimal(den_with if gratuity_received else den_without)
    allowed = full / den
    exempt = min(received, allowed)
    return exempt, [("Full value of commuted pension", full),
                    (f"1/{den:.0f} of full value ({'gratuity received' if gratuity_received else 'no gratuity'})", allowed),
                    ("Exempt", exempt)]


def pf_employer_excess(contribution: Decimal, salary: Decimal, exempt_pct: Decimal) -> Decimal:
    """Employer's contribution to a recognised PF above 12% of salary is taxable (Part A of Schedule IV)."""
    return max(ZERO, Decimal(contribution or 0) - Decimal(salary or 0) * Decimal(exempt_pct) / HUNDRED)


def pf_interest_excess(interest: Decimal, rate: Decimal, exempt_rate: Decimal) -> Decimal:
    """Interest credited to a recognised PF above 9.5% is taxable: interest x (rate - 9.5) / rate."""
    interest, rate = Decimal(interest or 0), Decimal(rate or 0)
    if interest <= 0 or rate <= Decimal(exempt_rate):
        return ZERO
    return interest * (rate - Decimal(exempt_rate)) / rate


def retirement_contribution_excess(pf: Decimal, nps: Decimal, superannuation: Decimal, limit: Decimal) -> Decimal:
    """s.17(2)(vii): employer contributions to recognised PF + NPS + approved superannuation above Rs 7,50,000."""
    return max(ZERO, Decimal(pf or 0) + Decimal(nps or 0) + Decimal(superannuation or 0) - Decimal(limit))


def accommodation_perquisite(kind: str, population: str, salary: Decimal, lease_rent: Decimal, months: Decimal,
                             recovered: Decimal, furniture_cost: Decimal, furniture_hire: Decimal,
                             pct_above_40l: Decimal, pct_15_40l: Decimal, pct_other: Decimal, furniture_pct: Decimal,
                             licence_fee: Decimal = ZERO):
    """Rule 3(1) as amended w.e.f. 1-9-2023. Owned by employer: 10% / 7.5% / 5% of salary by city population (2011
    census); leased: lower of lease rent and 10% of salary; government: licence fee. Plus furniture at 10% a year of
    cost (or hire charges). Less rent recovered. 'salary' is for the period the accommodation was provided."""
    months = Decimal(months or 12)
    salary = Decimal(salary or 0)
    if kind == "government":
        base = Decimal(licence_fee or 0)
    elif kind == "leased":
        base = min(Decimal(lease_rent or 0), salary * Decimal(pct_above_40l) / HUNDRED)
    else:
        pct = {"above_40l": pct_above_40l, "15_to_40l": pct_15_40l}.get(population, pct_other)
        base = salary * Decimal(pct) / HUNDRED
    furniture = Decimal(furniture_hire or 0) + Decimal(furniture_cost or 0) * Decimal(furniture_pct) / HUNDRED * months / 12
    return max(ZERO, base + furniture - Decimal(recovered or 0))


def esop_perquisite(fmv: Decimal, exercise_price: Decimal, shares: Decimal) -> Decimal:
    """Rule 3(8): (fair market value on the date of exercise - amount paid) x number of shares."""
    return max(ZERO, (Decimal(fmv or 0) - Decimal(exercise_price or 0)) * Decimal(shares or 0))


def loan_perquisite(principal: Decimal, sbi_rate: Decimal, charged_rate: Decimal, months: Decimal,
                    aggregate_loans: Decimal, medical: bool, exempt_limit: Decimal) -> Decimal:
    """Rule 3(7)(i): interest at SBI's rate on 1 April less interest charged, on the outstanding balance. Nil if the
    aggregate of loans does not exceed the limit of the year or the loan is for specified diseases (Rule 3A)."""
    if medical or Decimal(aggregate_loans or 0) <= Decimal(exempt_limit):
        return ZERO
    diff = max(ZERO, Decimal(sbi_rate or 0) - Decimal(charged_rate or 0))
    return Decimal(principal or 0) * diff / HUNDRED * Decimal(months or 12) / 12


def car_perquisite(owner: str, use: str, expenses_by: str, big_engine: bool, driver: bool, months: Decimal,
                   running_cost: Decimal, driver_salary: Decimal, car_cost: Decimal, hire: Decimal, recovered: Decimal,
                   rates: dict):
    """Rule 3(2), Table II. `rates` = small_incl, big_incl (employer meets running costs), small_excl, big_excl
    (employee meets them), driver (all Rs a month) and wear_pct (% of cost a year). Returns (value, working)."""
    months = Decimal(months or 12)
    running, chauffeur = Decimal(running_cost or 0), Decimal(driver_salary or 0)
    recovered = Decimal(recovered or 0)
    if use == "official":
        return ZERO, [("Wholly for official duties, log book kept: no perquisite", ZERO)]
    per_month = Decimal(rates["driver"]) if driver else ZERO
    if owner == "employee":
        if expenses_by != "employer":
            return ZERO, [("Employee's own car, own expenses: no perquisite", ZERO)]
        spent = running + chauffeur
        work = [("Expenditure met by the employer", spent)]
        official = ZERO
        if use == "mixed":
            official = (Decimal(rates["big_incl"] if big_engine else rates["small_incl"]) + per_month) * months
            work.append((f"Less: official use, {months:.0f} months", official))
        value = max(ZERO, spent - official - recovered)
    elif use == "personal":
        wear = Decimal(hire or 0) or Decimal(car_cost or 0) * Decimal(rates["wear_pct"]) / HUNDRED * months / 12
        work = [("Running, maintenance and chauffeur", running + chauffeur),
                ("Hire charges" if hire else f"Wear and tear at {Decimal(rates['wear_pct']):.0f}% a year of cost", wear)]
        value = max(ZERO, running + chauffeur + wear - recovered)
    else:
        size = "big" if big_engine else "small"
        base = Decimal(rates[f"{size}_{'incl' if expenses_by == 'employer' else 'excl'}"])
        value = (base + per_month) * months  # the table value is not reduced by anything recovered from the employee
        return value, [(f"Fixed value a month ({'above' if big_engine else 'up to'} 1.6 litres)", base),
                       ("Chauffeur a month", per_month), (f"For {months:.0f} months", value)]
    if recovered:
        work.append(("Less: recovered from the employee", recovered))
    return value, work + [("Value of the perquisite", value)]
