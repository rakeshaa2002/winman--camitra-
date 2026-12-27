"""What the TDS tests share. Every PAN and TAN here is made up."""
import datetime as dt
from decimal import Decimal

from apps.core.models import Client
from apps.tds import rates
from apps.tds.models import RESIDENT, Deductee, TanRegistration, TdsChallan, TdsDeduction, TdsReturn

D = Decimal


def day(text: str) -> dt.date:
    return dt.datetime.strptime(text, "%d-%m-%Y").date()


def company(firm, pan="AAACD1234E", name="Demo Works Private Limited"):
    return Client.objects.create(firm=firm, name=name, pan=pan, assessee_status="domestic_company", date_of_birth=day("01-04-2010"))


def tan_of(client, tan="BLRD12345E", **more):
    return TanRegistration.objects.create(firm=client.firm, client=client, tan=tan, deductor_type="K", **more)


def payee(client, name="Ravi Contractor", pan="ABCPR1234K", **more):
    more.setdefault("kind", rates.kind_of(pan))
    return Deductee.objects.create(firm=client.firm, client=client, name=name, pan=pan, pan_state="GIVEN" if pan else "NOT_AVAILABLE", **more)


def ret_of(tan, purpose=RESIDENT, fy="2026-27", quarter=1, **more):
    from apps.tds import law
    return TdsReturn.objects.create(firm=tan.firm, tan=tan, purpose=purpose, fy=fy, quarter=quarter, law=law.of_year(fy).code, **more)


def challan_of(tan, tax, date="07-05-2026", purpose=RESIDENT, fy="2026-27", quarter=1, **more):
    from apps.tds import law
    return TdsChallan.objects.create(firm=tan.firm, tan=tan, purpose=purpose, fy=fy, quarter=quarter, law=law.of_year(fy).code, date=day(date), tax=D(tax), minor_head="200", **more)


def pay(ret, who, code, amount, date, challan=None, **more):
    """A row as the screen saves it: the tax is worked out by the server."""
    got = rates.work_out(ret.tan, who, ret.purpose, code, D(amount), day(date))
    values = {"taxed_on": got.taxed_on, "rate": got.rate or 0, "tax": got.tax, "reason": got.reason, "why": got.why, "certificate_no": got.certificate_no, "uin": got.uin, **more}
    return TdsDeduction.objects.create(ret=ret, challan=challan, deductee=who, code=code, amount=D(amount), paid_on=day(date), deducted_on=day(date), **values)
