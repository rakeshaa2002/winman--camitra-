"""TDS stage 1T: rates, limits, the order in which a rate is chosen, due dates. The cases a to h are those of the instructions, 3.9."""
import pytest

from apps.gst.periods import Period
from apps.tds import law, rates
from apps.tds.models import NON_RESIDENT, PROPERTY, RESIDENT, SALARY, TCS, Declaration, LowerCertificate, TdsDueDate, TdsParam, TdsRule

from tdskit import D, company, day, pay, payee, ret_of, tan_of

pytestmark = pytest.mark.django_db


@pytest.fixture
def client(firm):
    return company(firm)


@pytest.fixture
def tan(client):
    return tan_of(client)


@pytest.fixture
def man(client):
    return payee(client)


@pytest.fixture
def works(client):
    return payee(client, "Bright Works Pvt Ltd", "AAACB1234F")


def tax(tan, who, code, amount, date="10-05-2026", purpose=RESIDENT):
    return rates.work_out(tan, who, purpose, code, D(amount), day(date))


def test_a_contractor_individual_and_company(tan, man, works):
    assert tax(tan, man, "1023", "585970").tax == D(5860)
    got = tax(tan, works, "1024", "485750")
    assert got.tax == D(9715) and got.why == "1024, company, 2%"


def test_b_three_payments_cross_the_limit_of_the_year(tan, man):
    ret = ret_of(tan)
    first, second = pay(ret, man, "1023", "28000", "10-04-2026"), pay(ret, man, "1023", "28000", "10-05-2026")
    assert first.tax == second.tax == 0 and first.reason == second.reason == "Y"
    third = pay(ret, man, "1023", "50000", "10-06-2026")
    assert third.taxed_on == D(106000) and third.tax == D(1060) and "56,000 of this year" in third.why


def test_c_one_payment_over_the_single_limit(tan, man):
    got = tax(tan, man, "1023", "35000")
    assert got.tax == D(350) and "over 30,000" in got.why


def test_c_after_a_single_payment_only_the_rest_is_caught_up(tan, man):
    ret = ret_of(tan)
    for amount, date, wanted in (("35000", "10-04-2026", 350), ("20000", "10-05-2026", 0), ("50000", "10-06-2026", 700), ("10000", "11-06-2026", 100)):
        assert pay(ret, man, "1023", amount, date).tax == D(wanted)


def test_d_professional_fees_cross_the_limit(tan, man):
    ret = ret_of(tan)
    assert pay(ret, man, "1027", "30000", "10-04-2026").tax == 0
    assert pay(ret, man, "1027", "25000", "10-05-2026").tax == D(5500)


def test_e_no_pan(tan, client):
    got = tax(tan, payee(client, "No PAN", "", kind="INDIVIDUAL"), "1027", "60000")
    assert (got.rate, got.tax, got.reason) == (D(20), D(12000), "C")


def test_f_purchase_of_goods_only_above_the_limit(tan, works):
    got = tax(tan, works, "1031", "6000000")
    assert (got.taxed_on, got.tax) == (D(1000000), D(1000))


def test_f_goods_without_a_pan_have_their_own_rate(tan, client):
    assert tax(tan, payee(client, "No PAN", "", kind="COMPANY"), "1031", "6000000").rate == D(5)


def test_g_certificate_up_to_its_limit(tan, man):
    LowerCertificate.objects.create(firm=tan.firm, tan=tan, deductee=man, number="1234567890", code="1027", rate=D(2), limit=D(100000), valid_from=day("01-04-2026"), valid_to=day("31-03-2027"))
    got = tax(tan, man, "1027", "150000")
    assert got.tax == D(7000) and [p[2] for p in got.parts] == [D(2000), D(5000)] and (got.reason, got.certificate_no) == ("A", "1234567890")
    pay(ret_of(tan), man, "1027", "80000", "10-04-2026")
    assert tax(tan, man, "1027", "50000").tax == D(400) + D(3000)  # 20,000 are left of it


def test_g_a_certificate_counts_only_within_its_dates(tan, man):
    LowerCertificate.objects.create(firm=tan.firm, tan=tan, deductee=man, number="1234567890", code="1027", rate=D(2), limit=D(100000), valid_from=day("01-06-2026"), valid_to=day("31-03-2027"))
    assert tax(tan, man, "1027", "60000", "31-05-2026").rate == D(10) and tax(tan, man, "1027", "60000", "01-06-2026").rate == D(2)


def test_h_scrap_before_and_after_the_first_of_april(tan, works):
    assert tax(tan, works, "E", "100000", "31-03-2026", TCS).tax == D(1000)
    assert tax(tan, works, "1073", "100000", "01-04-2026", TCS).tax == D(2000)


def test_a_declaration_needs_a_pan(tan, client, man):
    for who in (man, payee(client, "No PAN", "", kind="INDIVIDUAL")):
        Declaration.objects.create(firm=tan.firm, tan=tan, deductee=who, form="121", fy="2026-27", uin=f"UIN{who.pk}", amount=D(90000), date=day("01-04-2026"))
    got = tax(tan, man, "1022", "60000")
    assert (got.tax, got.reason, got.uin) == (0, "B", f"UIN{man.pk}")
    assert tax(tan, client.deductees.get(pan=""), "1022", "60000").tax == D(12000)
    assert tax(tan, man, "1027", "60000").tax == D(6000)  # no declaration for professional fees


def test_an_inoperative_pan_is_no_valid_pan(tan, man):
    man.check_state = "INOPERATIVE"
    assert tax(tan, man, "1027", "60000").rate == D(20)


def test_returns_not_filed_only_while_the_rule_was_in_force(tan, man, firm):
    man.non_filer = True
    TdsRule.objects.create(firm=None, law="1961", code="4JB", section="194J(b)", short="Professional fees", nature="Professional fees", rate=D(10), limit_type="FULL_ON_CROSS", limit=D(30000), forms=[RESIDENT],
                           valid_from=day("01-04-2024"), valid_to=day("31-03-2025"))
    assert (tax(tan, man, "4JB", "60000", "31-03-2025").rate, tax(tan, man, "4JB", "60000", "01-04-2025").rate) == (D(20), D(10))


def test_a_year_without_rates_is_typed_not_guessed(tan, man):
    got = tax(tan, man, "4JB", "60000", "10-05-2023")
    assert not got.loaded and got.rate is None and got.why == "Rates for this year are not loaded. Type the rate"
    typed = rates.work_out(tan, man, RESIDENT, "4JB", D(60000), day("10-05-2023"), typed_rate=D(10))
    assert typed.tax == D(6000)
    assert any(s["code"] == "4JB" for s in law.sections(tan.firm_id, RESIDENT, day("10-05-2023")))


def test_rent_of_a_month_has_one_limit_for_both_kinds(tan, man):
    ret = ret_of(tan)
    assert pay(ret, man, "1009", "40000", "05-04-2026").tax == 0
    assert pay(ret, man, "1008", "20000", "20-04-2026").tax == D(1200)
    assert pay(ret, man, "1009", "40000", "05-05-2026").tax == 0


def test_dividend_has_a_limit_for_an_individual_only(tan, man, works):
    assert tax(tan, man, "1029", "9000").tax == 0 and tax(tan, works, "1029", "9000").tax == D(900)


def test_property_from_the_limit_itself(tan, man):
    rule = next(r for r in law.rules(tan.firm_id, day("10-05-2026"), PROPERTY) if r.old_section == "194-IA")
    assert rates.under_the_limit(rule, D(5000000), rates.Before())[0] == D(5000000) and rates.under_the_limit(rule, D(4999999), rates.Before())[0] == 0


def test_tcs_on_the_full_price_and_on_the_part_above(tan, man):
    assert tax(tan, man, "1075", "1200000", purpose=TCS).tax == D(12000)
    assert tax(tan, man, "1087", "1500000", purpose=TCS).tax == D(100000)
    assert tax(tan, man, "1075", "1000000", purpose=TCS).tax == 0


def test_a_contractor_code_that_is_not_for_this_payee(tan, works):
    got = tax(tan, works, "1023", "50000")
    assert not got.loaded and got.why == "1023 is not for company. Pick another one"


def test_non_residents_have_no_rate_until_one_is_loaded(tan, man):
    got = tax(tan, man, "1057", "50000", purpose=NON_RESIDENT)
    assert not got.loaded and "Type the rate" in got.why


def test_an_earlier_payment_moves_the_later_ones(tan, man):
    ret = ret_of(tan)
    late = pay(ret, man, "1027", "30000", "10-06-2026")
    assert late.tax == 0
    pay(ret, man, "1027", "25000", "10-04-2026")
    assert [r.pk for r in rates.refresh(tan, man, "1027", day("10-04-2026"))] == [late.pk]
    late.refresh_from_db()
    assert late.tax == D(5500)


def test_a_firm_has_its_own_copy_of_a_rate(firm, tan, man):
    common = TdsRule.objects.get(firm=None, code="1027", valid_from=day("01-04-2026"))
    assert not common.ca_confirmed
    common.pk, common.id, common._state.adding, common.firm, common.rate, common.ca_confirmed = None, None, True, firm, D(12), True
    common.save()
    assert tax(tan, man, "1027", "60000").tax == D(7200)
    assert next(r for r in law.rules(None, day("10-05-2026")) if r.code == "1027").rate == D(10)


@pytest.mark.parametrize("purpose, fy, quarter, wanted", [(RESIDENT, "2026-27", 1, "31-07-2026"), (RESIDENT, "2026-27", 2, "31-10-2026"), (NON_RESIDENT, "2026-27", 3, "31-01-2027"), (SALARY, "2026-27", 4, "31-05-2027"),
                                                          (TCS, "2025-26", 1, "15-07-2025"), (TCS, "2025-26", 2, "15-10-2025"), (TCS, "2025-26", 3, "15-01-2026"), (TCS, "2025-26", 4, "15-05-2026"),
                                                          (TCS, "2026-27", 1, "31-07-2026")])
def test_statements_are_due(purpose, fy, quarter, wanted):
    period = list(Period.each("QUARTER", Period.year(fy).start, Period.year(fy).end))[quarter - 1]
    assert law.due(None, TdsDueDate.STATEMENT, purpose, period) == day(wanted)


def test_deposits_and_certificates_are_due():
    month = lambda text: Period.containing("MONTH", day(text))
    assert law.due(None, "DEPOSIT", RESIDENT, month("10-04-2026")) == day("07-05-2026")
    assert law.due(None, "DEPOSIT", RESIDENT, month("10-12-2026")) == day("07-01-2027")
    assert law.due(None, "DEPOSIT", RESIDENT, month("10-03-2027")) == day("30-04-2027")
    assert law.due(None, "DEPOSIT", RESIDENT, month("10-03-2027"), government=True) is None  # left for the CA
    assert law.due(None, "STATEMENT", PROPERTY, month("10-05-2026")) == day("30-06-2026")
    q1, q4 = Period.containing("QUARTER", day("10-05-2026")), Period.containing("QUARTER", day("10-02-2027"))
    assert law.due(None, "CERTIFICATE", RESIDENT, q1) == day("15-08-2026")
    assert law.due(None, "CERTIFICATE", SALARY, q4) == day("15-06-2027") and law.due(None, "CERTIFICATE", SALARY, q1) is None
    assert law.due(None, "CERTIFICATE", PROPERTY, month("10-05-2026")) == day("15-07-2026")


def test_an_extension_is_for_one_period_only(firm):
    q1 = Period.containing("QUARTER", day("10-05-2026"))
    TdsDueDate.objects.create(firm=firm, what="STATEMENT", purpose=RESIDENT, only_for=q1.end, date=day("15-08-2026"), valid_from=day("01-04-2026"), source="Circular")
    assert law.due(firm.id, "STATEMENT", RESIDENT, q1) == day("15-08-2026") and law.due(None, "STATEMENT", RESIDENT, q1) == day("31-07-2026")


def test_nothing_is_confirmed_before_a_ca_did_it():
    assert not TdsRule.objects.filter(ca_confirmed=True).exists() and not TdsParam.objects.filter(ca_confirmed=True).exists() and not TdsDueDate.objects.filter(ca_confirmed=True).exists()
    assert not TdsRule.objects.filter(source="").exists()


def test_every_code_of_the_rules_is_in_the_official_list():
    for r in TdsRule.objects.exclude(code=""):
        for purpose in r.forms:
            if purpose in (RESIDENT, NON_RESIDENT, SALARY, TCS):
                assert any(c.code == r.code for c in law.codes("SECTION", r.law, purpose)), (r.law, r.code, purpose)


def test_what_the_law_does_not_give_stays_empty():
    """3.2: rows without a rate in the instructions carry their official code, and wait for a rate."""
    waiting = TdsRule.objects.filter(law="2025", code__in=("1011", "1012", "1014", "1015", "1016", "1017", "1018"))
    assert waiting.count() == 7 and all(r.rate is None and "to be loaded" in r.payer_condition for r in waiting)
    assert TdsRule.objects.get(law="2025", old_section="194-IA").code == ""
