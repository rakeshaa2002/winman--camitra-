"""Section 10 calculators: pure functions, limits passed in."""
from decimal import Decimal

from apps.salary import services as calc

D = Decimal


def _months(basic, hra, rent, city_metro=False):
    labels = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"]
    return [calc.HraMonth(lbl, D(basic[i]), D(hra[i]), D(rent[i]), city_metro) for i, lbl in enumerate(labels)]


def test_hra_month_wise_salary_rise_and_rent_change():
    """Basic 50,000 -> 60,000 from October; HRA 20,000 -> 24,000; rent 20,000 -> 35,000 from January; Bengaluru (40%).
    Apr-Sep: least of 20,000 / 20,000-5,000 / 20,000 = 15,000 x 6 = 90,000
    Oct-Dec: least of 24,000 / 20,000-6,000 / 24,000 = 14,000 x 3 = 42,000
    Jan-Mar: least of 24,000 / 35,000-6,000 / 24,000 = 24,000 x 3 = 72,000      total 2,04,000
    An annual working would give least of 2,64,000 / 2,85,000-66,000 / 2,64,000 = 2,19,000 - too much."""
    months = _months([50000] * 6 + [60000] * 6, [20000] * 6 + [24000] * 6, [20000] * 9 + [35000] * 3)
    total, working = calc.hra_exemption(months, D(50), D(40), D(10))
    assert total == D(204000)
    assert [w["exempt"] for w in working][:1] == [D(15000)]
    assert working[-1]["exempt"] == D(24000)


def test_hra_metro_and_no_rent_months():
    months = _months([40000] * 12, [20000] * 12, [0] * 6 + [25000] * 6, city_metro=True)
    total, _ = calc.hra_exemption(months, D(50), D(40), D(10))
    # first six months no rent -> nil; then least of 20,000 / 21,000 / 20,000 = 20,000 x 6
    assert total == D(120000)


TERMS = calc.GratuityTerms(limit=D(2000000), days=D(15), month_days=D(26), round_up_months=D(6), uncovered_den=D(2))  # s.10(10)


def test_gratuity_covered_by_act():
    # last drawn 52,000; 20 years 7 months -> 21 years (part year over 6 months counts)
    ex, _ = calc.gratuity_exemption(D(800000), "other", True, D(52000), D(0), 20, 7, TERMS)
    assert ex == D(52000) * 15 / 26 * 21  # 6,30,000
    assert ex == D(630000)


def test_gratuity_not_covered_and_government():
    ex, _ = calc.gratuity_exemption(D(500000), "other", False, D(0), D(40000), 20, 11, TERMS)
    assert ex == D(400000)  # 1/2 x 40,000 x 20 completed years
    ex, _ = calc.gratuity_exemption(D(3000000), "government", True, D(0), D(0), 30, 0, TERMS)
    assert ex == D(3000000)


def test_gratuity_ceiling_less_earlier_exemption():
    ex, _ = calc.gratuity_exemption(D(2500000), "other", True, D(200000), D(0), 30, 0, TERMS, D(500000))
    assert ex == D(1500000)


def test_leave_encashment():
    # avg 50,000; 20 years x 30 days - 300 availed = 300 days -> 5,00,000; 10 months 5,00,000; received 6,00,000
    ex, _ = calc.leave_encashment_exemption(D(600000), "other", D(50000), 20, D(30), D(300), D(2500000), D(30), D(10))
    assert ex == D(500000)
    ex, _ = calc.leave_encashment_exemption(D(600000), "other", D(50000), 20, D(45), D(0), D(2500000), D(30), D(10))
    assert ex == D(500000)  # credit above 30 days a year is capped
    ex, _ = calc.leave_encashment_exemption(D(100000), "other", D(50000), 20, D(30), D(0), D(2500000), D(30), D(10),
                                            on_retirement=False)
    assert ex == 0


def test_commuted_pension():
    # 1,20,000 received for 40% commuted -> full value 3,00,000; with gratuity 1/3 = 1,00,000
    ex, _ = calc.commuted_pension_exemption(D(120000), D(40), "other", True, D(3), D(2))
    assert ex == D(100000)
    ex, _ = calc.commuted_pension_exemption(D(120000), D(40), "other", False, D(3), D(2))
    assert ex == D(120000)  # 1/2 = 1,50,000, limited to the amount received


def test_pf_and_retirement_contributions():
    assert calc.pf_employer_excess(D(80000), D(600000), D(12)) == D(8000)
    assert calc.pf_interest_excess(D(19000), D(12), D("9.5")) == D(19000) * D("2.5") / 12
    assert calc.retirement_contribution_excess(D(400000), D(300000), D(100000), D(750000)) == D(50000)


def test_accommodation_rule_3_1():
    # owned, city above 40 lakh: 10% of 12,00,000 = 1,20,000; furniture 2,00,000 x 10% = 20,000; recovered 30,000
    v = calc.accommodation_perquisite("owned", "above_40l", D(1200000), D(0), D(12), D(30000), D(200000), D(0),
                                      D(10), D("7.5"), D(5), D(10))
    assert v == D(110000)
    # leased: lower of lease rent 1,50,000 and 10% of salary
    v = calc.accommodation_perquisite("leased", "other", D(1200000), D(150000), D(12), D(0), D(0), D(0),
                                      D(10), D("7.5"), D(5), D(10))
    assert v == D(120000)


def test_loan_perquisite_threshold():
    assert calc.loan_perquisite(D(150000), D(9), D(0), D(12), D(150000), False, D(200000)) == 0
    assert calc.loan_perquisite(D(500000), D(9), D(4), D(12), D(500000), False, D(200000)) == D(25000)
    assert calc.loan_perquisite(D(500000), D(9), D(4), D(12), D(500000), True, D(200000)) == 0


def test_metro_aliases():
    assert calc.is_metro("New Delhi", "Delhi,Mumbai,Kolkata,Chennai")
    assert calc.is_metro("bombay", "Delhi,Mumbai,Kolkata,Chennai")
    assert not calc.is_metro("Bengaluru", "Delhi,Mumbai,Kolkata,Chennai")
