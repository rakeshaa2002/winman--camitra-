"""TDS stage 0T: two Acts, one record for each client with every year in it, and what the database refuses."""
import pytest
from django.db import DatabaseError, connection, transaction
from django.db.models import Sum

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.tds import law, rates
from apps.tds.models import NEW_LAW, OLD_LAW, PROPERTY, RESIDENT, SALARY, TCS, TanRegistration, TdsChallanCode, TdsDeduction, TdsReturn

from tdskit import D, challan_of, company, day, pay, payee, ret_of, tan_of

pytestmark = pytest.mark.django_db


def test_the_date_decides_the_act(firm):
    """2.5: the same payment on 31-03-2026 and on 01-04-2026."""
    client = company(firm)
    man, works = payee(client), payee(client, "Bright Works Pvt Ltd", "AAACB1234F")
    before, after = day("31-03-2026"), day("01-04-2026")
    assert law.form(RESIDENT, before).number == "26Q" and law.form(RESIDENT, after).number == "140"
    old = rates.section_on(firm.id, "194C", man, before, RESIDENT)
    assert (old.label, old.code) == ("194C", "94C")
    assert rates.section_on(firm.id, "194C", man, after, RESIDENT).label == "1023"
    assert rates.section_on(firm.id, "194C", works, after, RESIDENT).label == "1024"


def test_the_earlier_of_payment_and_credit_counts():
    assert law.on(law.earlier_of(day("02-04-2026"), day("31-03-2026"))).code == OLD_LAW
    assert law.on(law.earlier_of(day("02-04-2026"), None)).code == NEW_LAW


@pytest.mark.parametrize("purpose, old, new", [(SALARY, "24Q", "138"), (RESIDENT, "26Q", "140"), ("NON_RESIDENT", "27Q", "144"), (TCS, "27EQ", "143"), (PROPERTY, "26QB", "141"),
                                              ("RENT", "26QC", "141"), ("CONTRACT", "26QD", "141"), ("VDA", "26QE", "141")])
def test_form_numbers_go_by_the_year(purpose, old, new):
    assert (law.form_of_year(purpose, "2025-26").number, law.form_of_year(purpose, "2026-27").number) == (old, new)


def test_words_go_by_the_year():
    assert law.of_year("2025-26").words["year"] == "Financial Year" and law.of_year("2026-27").words["year"] == "Tax Year"
    assert law.of_year("2025-26").words["challan"] == "ITNS 281" and law.of_year("2026-27").words["challan"] == "ITNS 281N"


def test_a_client_has_several_tans_and_a_tan_is_there_once(firm):
    client = company(firm)
    tan_of(client), tan_of(client, "MUMD54321A", branch="Mumbai")
    assert client.tans.count() == 2
    with pytest.raises(DatabaseError), transaction.atomic():
        tan_of(client)


def test_a_challan_serves_two_forms(firm):
    """2.4 a and b: one challan or none for each deduction, and used by whichever form."""
    client = company(firm)
    tan, man = tan_of(client), payee(client)
    c = challan_of(tan, "50000")
    pay(ret_of(tan), man, "1023", "200000", "10-04-2026", c)
    pay(ret_of(tan, quarter=2), man, "1023", "300000", "10-07-2026", c)
    free = pay(ret_of(tan, quarter=3), man, "1023", "10000", "10-10-2026")
    assert c.deductions.aggregate(s=Sum("total"))["s"] == D(5000) and free.challan is None


def test_the_total_of_a_challan_is_never_typed(firm):
    c = challan_of(tan_of(company(firm)), "1000", interest=D(15), fee=D(200), other=D(5), total=D(99))
    assert c.total == D(1220)


def test_an_amount_below_zero_is_refused(firm):
    with pytest.raises(DatabaseError), transaction.atomic():
        challan_of(tan_of(company(firm)), "-1")


def test_a_filed_return_is_locked_by_every_route(firm):
    """2.4 e, and 9.5 b for the database."""
    client = company(firm)
    tan = tan_of(client)
    ret = ret_of(tan)
    row = pay(ret, payee(client), "1023", "200000", "10-04-2026")
    ret.locked, ret.status = True, "FILED"
    ret.save()
    row.refresh_from_db()
    for change in (lambda: setattr(row, "amount", D(1)) or row.save(), row.delete, lambda: pay(ret, row.deductee, "1023", "1", "11-04-2026"), ret.delete, lambda: setattr(ret, "nil_reason", "x") or ret.save()):
        with pytest.raises(BusinessRuleError, match="correction return"):
            change()
    ret.refresh_from_db()
    for around in (lambda: TdsDeduction.objects.filter(ret=ret).update(amount=1), lambda: TdsDeduction.objects.filter(ret=ret)._raw_delete("default"), lambda: TdsReturn.objects.filter(pk=ret.pk).update(locked=False),
                   lambda: TdsReturn.objects.filter(pk=ret.pk).update(fy="2025-26")):
        with pytest.raises(DatabaseError, match="filed"), transaction.atomic():
            around()
    ret.status = "ACCEPTED"  # where it stands may change
    ret.save()


def test_one_payee_for_one_pan(firm):
    client = company(firm)
    payee(client)
    with pytest.raises(DatabaseError), transaction.atomic():
        payee(client, "Somebody else")
    payee(client, "No PAN 1", ""), payee(client, "No PAN 2", "")  # without a PAN nothing says they are the same


def test_a_code_is_once_in_a_challan(firm):
    c = challan_of(tan_of(company(firm)), "1000")
    TdsChallanCode.objects.create(challan=c, code="1023", tax=D(400))
    with pytest.raises(DatabaseError), transaction.atomic():
        TdsChallanCode.objects.create(challan=c, code="1023", tax=D(600))


def test_the_number_of_a_tan_is_not_in_its_name(firm):
    tan = tan_of(company(firm))
    assert tan.tan not in str(tan)


def test_the_profile_is_logged_box_by_box(firm):
    from apps.tds.models import DeductorProfile
    p = DeductorProfile.objects.create(tan=tan_of(company(firm)), fy="2026-27", data={"name": "Demo Works", "pincode": "560001"})
    p.data = {"name": "Demo Works", "pincode": "560002"}
    p.save()
    lines = AuditLog.objects.filter(model="tds.DeductorProfile", record_id=str(p.pk), action="update")
    assert [(x.field, x.old_value, x.new_value) for x in lines] == [("pincode", "560001", "560002")]


def test_the_tables_are_seeded_twice_without_a_trace():
    from django.core.management import call_command
    before = AuditLog.objects.count()
    call_command("seed_tds", verbosity=0)
    assert AuditLog.objects.count() == before and TanRegistration.objects.count() == 0


def test_the_triggers_are_there():
    with connection.cursor() as cur:
        cur.execute("select tgname from pg_trigger where tgname like 'tds_%'")
        assert {r[0] for r in cur.fetchall()} == {"tds_deduction_locked", "tds_return_locked", "tds_pan_form_locked", "tds_pan_row_locked", "tds_pan_buyer_locked"}
