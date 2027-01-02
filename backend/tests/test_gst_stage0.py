"""GST Stage 0G, by its acceptance checks: (a) is the rest of the suite. (b) to (j) are here, with what they rest on."""
import ast
import datetime as dt
import json
import re
from decimal import Decimal as D
from pathlib import Path

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client
from apps.gst import entries, gstin, history, lists, registrations, rules, services, settings as ways, vault
from apps.gst.adapters import Answer, Failure, PortalError, Profile, SignInOver
from apps.gst.models import (DELETING, EDITED, IN_PROGRESS, NOT_SENT, PROCESSED, QUEUED, REPORT_ASKED, REPORT_READY, SENT, WITH_ERROR, GstCredential, GstCredentialUse, GstInvoice, GstPayment,
                             GstPortalAttempt, GstPortalRequest, GstRateParam, GstRegistration, GstReturn, GstSession, GstTurnover, GstTypeSpan)
from apps.gst.periods import MONTH, QUARTER, Period
from apps.gst.tax import Rate

from gst_stand_ins import CODE, TOKEN, Portal, Provider

pytestmark = pytest.mark.django_db
DAY = dt.date
SECRET = "Correct-Horse_77"


def number_for(state: str, pan: str = "ABCPM4821K", n: str = "1") -> str:
    first = f"{state}{pan}{n}Z"
    return first + gstin.check_character(first)


CUSTOMER = number_for("29", "AAACI1681G")


@pytest.fixture
def key(settings):
    from cryptography.fernet import Fernet
    settings.CAMITRA_CREDENTIAL_KEY = Fernet.generate_key().decode()


@pytest.fixture
def portal(settings, key):
    settings.CAMITRA_GSP_ADAPTER = "gst_stand_ins.Portal"
    Portal.plays()
    return Portal


class Api(APIClient):
    """The portal views run outside a transaction. In a test there is one around everything, and a refused call would mark that
    one as broken; it is not, so the mark is taken off again."""
    def request(self, **kwargs):
        r = super().request(**kwargs)
        connection.set_rollback(False)
        return r


def api_of(user):
    from rest_framework.authtoken.models import Token
    c = Api()
    c.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}")
    return c


@pytest.fixture
def api(preparer):
    return api_of(preparer)


@pytest.fixture
def make_reg(client_meera):
    def make(state="29", since=DAY(2024, 4, 1), type_="REGULAR", category="", scheme=None):
        reg = registrations.register(client_meera, number_for(state), since, type_, category)
        if scheme:
            registrations.set_scheme(reg, scheme, since)
        return reg
    return make


@pytest.fixture
def gstr1(make_reg):
    return registrations.open_return(make_reg(), "GSTR1", DAY(2024, 12, 5))


def sale(ret, no="INV-1", **more):
    data = {"doc_no": no, "counterparty_gstin": CUSTOMER, "doc_date": "2024-12-05", "place_of_supply": "29", "invoice_value": "1180", "lines": [{"gst_rate": "18", "taxable_value": "1000"}], **more}
    return entries.save_row(ret, "B2B", data)[0]


def signed_in(reg, portal="GST_PORTAL"):
    vault.save(reg, "GSP" if portal == "GST_PORTAL" else portal, "meera.gst", SECRET)
    return GstSession.objects.create(registration=reg, portal=portal, transport="GSP", state="OPEN", sealed_state=vault.seal({"auth_token": TOKEN}))


# ---------------------------------------------------------------- numbers, periods, rates

def test_gstin_is_checked():
    assert not gstin.problem("27AAPFU0939F1ZV") and gstin.state_of("27AAPFU0939F1ZV") == "27" and gstin.pan_of("27AAPFU0939F1ZV") == "AAPFU0939F"
    assert "last character" in gstin.problem("27AAPFU0939F1ZW") and "not a GSTIN" in gstin.problem("27AAPFU0939")


def test_a_gstin_belongs_to_the_pan_of_its_client(client_meera):
    with pytest.raises(BusinessRuleError, match="belongs to PAN AAACI1681G"):
        registrations.register(client_meera, CUSTOMER, DAY(2024, 4, 1), "REGULAR")


def test_periods_are_ranges():
    q = Period.containing(QUARTER, DAY(2025, 2, 10))
    assert (q.start, q.end, q.financial_year, q.entered_against, q.portal_code) == (DAY(2025, 1, 1), DAY(2025, 3, 31), "2024-25", "March 2025", "032025")
    assert [Period.containing(MONTH, DAY(2024, m, 1)).month_in_quarter for m in (10, 11, 12)] == [1, 2, 3]
    assert Period.containing("YEAR", DAY(2025, 3, 31)).start == DAY(2024, 4, 1) and len(list(Period.each(MONTH, DAY(2024, 4, 1), DAY(2025, 3, 31)))) == 12
    assert not [f.name for m in (GstReturn, GstPayment, GstPortalRequest) for f in m._meta.fields if "month" in f.name]


def test_a_rate_has_four_parts():
    tax = Rate(D(28), D(12), D("1.5"), D("2.076")).on(D(1000), D(50))
    assert tax == {"igst": 0, "cgst": D("140.00"), "sgst": D("140.00"), "cess": D("223.80"), "state_cess": D("15.00")}
    assert Rate(D(18)).on(D("999.99"), inter_state=True)["igst"] == D("180.00")


# ---------------------------------------------------------------- b, c, d: who files what

def test_b_two_gstins_are_two_registrations(make_reg, client_meera):
    karnataka, delhi = make_reg("29"), make_reg("07", type_="COMPOSITION", category="TRADER")
    assert client_meera.gst_registrations.count() == 2 and (karnataka.state_code, delhi.state_code) == ("29", "07")
    one, other = registrations.open_return(karnataka, "GSTR1", DAY(2024, 12, 5)), registrations.open_return(delhi, "CMP08", DAY(2024, 12, 5))
    assert list(karnataka.returns.all()) == [one] and list(delhi.returns.all()) == [other]
    with pytest.raises(BusinessRuleError, match="There is no GSTR-1 for December 2024.*composition taxpayer then.*CMP-08 for Oct-Dec 2024"):
        registrations.open_return(delhi, "GSTR1", DAY(2024, 12, 5))


def test_c_the_type_is_the_one_that_held_then(make_reg):
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    registrations.set_type(reg, "REGULAR", DAY(2025, 4, 1))
    old, new = reg.type_spans.all()
    assert (old.valid_from, old.valid_to, new.valid_from, new.valid_to) == (DAY(2024, 4, 1), DAY(2025, 3, 31), DAY(2025, 4, 1), None)
    q3, april = registrations.open_return(reg, "CMP08", DAY(2024, 12, 31)), registrations.open_return(reg, "GSTR1", DAY(2025, 4, 1))
    assert (q3.period_start, q3.period_end, q3.due_date) == (DAY(2024, 10, 1), DAY(2024, 12, 31), DAY(2025, 1, 18))
    assert (april.period_type, april.period_end, april.due_date, april.registration_id) == (MONTH, DAY(2025, 4, 30), DAY(2025, 5, 11), q3.registration_id)
    for form, day in (("GSTR1", DAY(2024, 12, 1)), ("CMP08", DAY(2025, 4, 1))):
        with pytest.raises(BusinessRuleError):
            registrations.open_return(reg, form, day)
    forms = lambda a, b: {d.form for d in registrations.dues(reg, a, b)}  # noqa: E731
    assert forms(DAY(2024, 4, 1), DAY(2025, 3, 31)) == {"CMP08", "GSTR4", "GSTR4A"}
    assert forms(DAY(2025, 4, 1), DAY(2026, 3, 31)) == {"GSTR1", "GSTR1A", "GSTR3B", "GSTR2A", "GSTR2B", "GSTR9", "GSTR9C"}


def test_two_types_cannot_hold_on_one_day(make_reg):
    reg = make_reg()
    with pytest.raises(IntegrityError), transaction.atomic():
        GstTypeSpan.objects.create(registration=reg, tax_payer_type="COMPOSITION", composition_category="TRADER", valid_from=DAY(2025, 1, 1))
    registrations.set_type(reg, "COMPOSITION", DAY(2025, 4, 1), "FOOD")
    with pytest.raises(BusinessRuleError, match="later entry, from 01-04-2025"):
        registrations.set_type(reg, "REGULAR", DAY(2024, 10, 1))
    with pytest.raises(BusinessRuleError, match="which kind of composition"):
        registrations.set_type(reg, "COMPOSITION", DAY(2026, 4, 1))


def test_nothing_is_due_after_a_registration_ends(make_reg, api):
    reg = make_reg()
    url = f"/api/gst/registrations/{reg.id}"
    assert api.post(url, {"status": "CANCELLED"}, format="json").status_code == 400
    assert api.post(url, {"status": "CANCELLED", "last_day": "2024-11-15"}, format="json").data["valid_to"] == DAY(2024, 11, 15)
    assert {d.period.label for d in registrations.dues(GstRegistration.objects.get(), DAY(2024, 10, 1), DAY(2025, 3, 31)) if d.form == "GSTR1"} == {"Oct 2024", "Nov 2024"}


def test_a_moved_due_date_comes_before_the_rule(make_reg):
    from apps.gst.models import GstDueDate
    reg = make_reg()
    GstDueDate.objects.create(form="GSTR3B", period_start=DAY(2024, 12, 1), period_end=DAY(2024, 12, 31), due_date=DAY(2025, 1, 22), notification="for the test")
    assert registrations.open_return(reg, "GSTR3B", DAY(2024, 12, 1)).due_date == DAY(2025, 1, 22)
    assert registrations.open_return(reg, "GSTR3B", DAY(2024, 11, 1)).due_date == DAY(2024, 12, 20)


def test_a_type_without_forms_has_none(make_reg):
    reg = make_reg(type_="ISD")
    assert registrations.dues(reg, DAY(2024, 4, 1), DAY(2025, 3, 31)) == []


def test_d_qrmp_quarter(make_reg):
    reg = make_reg(scheme="QRMP")
    made = registrations.prepare(reg, DAY(2024, 10, 1), DAY(2024, 12, 31))
    r1, r3b = sorted(made["returns"], key=lambda r: r.form)
    assert (r1.form, r1.period_type, r1.period_start, r1.period_end, r1.period.entered_against, r1.due_date) == ("GSTR1", QUARTER, DAY(2024, 10, 1), DAY(2024, 12, 31), "December 2024", DAY(2025, 1, 13))
    assert (r3b.form, r3b.period_type, r3b.due_date) == ("GSTR3B", QUARTER, DAY(2025, 1, 22))
    assert [(p.form, p.period.label, p.due_date) for p in made["payments"]] == [("PMT06", "Oct 2024", DAY(2024, 11, 25)), ("PMT06", "Nov 2024", DAY(2024, 12, 25))]
    everything = registrations.dues(reg, DAY(2024, 10, 1), DAY(2024, 12, 31))
    assert not [d for d in everything if d.form == "GSTR3B" and d.period.type == MONTH]
    assert [(d.period.label, d.optional) for d in everything if d.form == "IFF"] == [("Oct 2024", True), ("Nov 2024", True)]
    again = registrations.prepare(reg, DAY(2024, 10, 1), DAY(2024, 12, 31))
    assert again["returns"][0].id in {r1.id, r3b.id} and GstReturn.objects.count() == 2 and GstPayment.objects.count() == 2


def test_the_scheme_is_chosen_for_each_quarter(make_reg):
    reg = make_reg("07", scheme="QRMP")
    registrations.set_scheme(reg, "MONTHLY", DAY(2024, 7, 1))
    q1 = registrations.prepare(reg, DAY(2024, 4, 1), DAY(2024, 6, 30))["returns"]
    july = registrations.prepare(reg, DAY(2024, 7, 1), DAY(2024, 7, 31))["returns"]
    assert {(r.form, r.period_type, r.due_date.day) for r in q1} == {("GSTR1", QUARTER, 13), ("GSTR3B", QUARTER, 24)}  # Delhi is in the second group
    assert {(r.form, r.period_type, r.due_date) for r in july} == {("GSTR1", MONTH, DAY(2024, 8, 11)), ("GSTR3B", MONTH, DAY(2024, 8, 20))}
    with pytest.raises(BusinessRuleError, match="beginning of a quarter"):
        registrations.set_scheme(reg, "QRMP", DAY(2024, 11, 1))


def test_qrmp_goes_by_the_turnover_of_the_portal(make_reg, api):
    reg = make_reg()
    can, why = registrations.may_use_qrmp(reg, DAY(2025, 4, 1))
    assert can is None and "has not been read from the portal" in why
    GstTurnover.objects.create(registration=reg, financial_year="2024-25", measure="AGGREGATE", amount=D("50000001"))
    with pytest.raises(BusinessRuleError, match="up to Rs 5,00,00,000. The portal has Rs 5,00,00,001"):
        registrations.set_scheme(reg, "QRMP", DAY(2025, 4, 1))
    r = api.post(f"/api/gst/registrations/{reg.id}", {"turnover": "100", "aggregate_turnover": "100", "scheme": "MONTHLY", "valid_from": "2025-04-01"}, format="json")
    assert r.status_code == 200 and GstTurnover.objects.get().amount == D("50000001")  # no way to type it in


def test_annual_forms_depend_on_the_turnover(make_reg):
    reg = make_reg()
    annual = lambda: {d.form: d.needed for d in registrations.dues(reg, DAY(2024, 4, 1), DAY(2025, 3, 31)) if d.period.type == "YEAR"}  # noqa: E731
    assert annual() == {"GSTR9": None, "GSTR9C": None}
    GstTurnover.objects.create(registration=reg, financial_year="2024-25", measure="AGGREGATE", amount=D("30000000"))
    assert annual() == {"GSTR9": True, "GSTR9C": False}


# ---------------------------------------------------------------- e: what the portal has

def test_e_sent_locks_the_key_and_an_edit_is_seen(gstr1, api):
    row = sale(gstr1)
    assert row.shade == "white" and set(row.editable()) == {"doc_no", "counterparty_gstin", "doc_date", "original_no", "original_date", "counterparty_name", "place_of_supply", "supply_type", "reverse_charge", "igst_same_state", "ecom_gstin", "invoice_value", "lines"}
    row.portal_state, row.portal_reference = SENT, "REF1"
    row.save(by_portal=True)
    assert row.shade == "yellow" and not set(row.editable()) & {"doc_no", "counterparty_gstin", "doc_date"} and "invoice_value" in row.editable()
    url = f"/api/gst/returns/{gstr1.id}/rows/B2B/{row.id}"
    for name, value in (("doc_no", "INV-2"), ("counterparty_gstin", number_for("27", "AAACI1681G")), ("doc_date", "2024-12-06")):
        r = api.patch(url, {name: value}, format="json")
        assert r.status_code == 400 and r.data["code"] == "key_locked" and r.data["columns"] == [name], name
    assert api.get(f"/api/gst/returns/{gstr1.id}/to-send-again").data == []
    r = api.patch(url, {"invoice_value": "1190"}, format="json")
    assert r.status_code == 200 and r.data["portal_state"] == EDITED and r.data["shade"] == "yellow" and "doc_no" not in r.data["editable"]
    assert [x["id"] for x in api.get(f"/api/gst/returns/{gstr1.id}/to-send-again").data] == [row.id]
    row = GstInvoice.objects.get()
    row.portal_state, row.portal_reference, row.invoice_value = NOT_SENT, "", D(5)  # nobody but the portal changes these
    row.save()
    assert (row.portal_state, row.portal_reference) == (EDITED, "REF1")


def test_a_change_of_the_tax_lines_is_an_edit_too(gstr1):
    row = sale(gstr1)
    row.portal_state = SENT
    row.save(by_portal=True)
    entries.save_row(gstr1, "B2B", {"lines": [{"gst_rate": "18", "taxable_value": "1000"}]}, row)
    assert GstInvoice.objects.get().portal_state == SENT  # the same again is no change
    entries.save_row(gstr1, "B2B", {"lines": [{"gst_rate": "18", "taxable_value": "1100"}]}, row)
    assert GstInvoice.objects.get().portal_state == EDITED and row.lines.get().cgst == D("99.00")
    with pytest.raises(PermissionError):
        row.lines.get().save()


def test_each_table_has_its_own_key(gstr1):
    row = entries.save_row(gstr1, "B2C", {"place_of_supply": "27", "lines": [{"gst_rate": "5", "taxable_value": "2000"}, {"gst_rate": "18", "taxable_value": "100"}]})[0]
    assert (row.supply_from, row.supply_to) == (DAY(2024, 12, 1), DAY(2024, 12, 31)) and [x.igst for x in row.lines.all()] == [D(100), D(18)]
    row.portal_state = SENT
    row.save(by_portal=True)
    assert row.editable() == ["lines"]
    with pytest.raises(BusinessRuleError, match="State of supply: the portal knows"):
        entries.save_row(gstr1, "B2C", {"place_of_supply": "33"}, row)


def test_amounts_go_out_exactly(gstr1, api):
    sale(gstr1, invoice_value="90071992547409.93")
    entries.pull_cells(gstr1, {"total": "0.1"})
    texts = [api.get(f"/api/gst/{path}").content.decode() for path in (f"returns/{gstr1.id}", "tables", f"registrations/{gstr1.registration_id}/service-cap")]
    assert '"invoice_value":"90071992547409.93"' in texts[0] and '"taxable_value":"1000.00"' in texts[0] and '"portal_value":"0.10"' in texts[0]
    found = []
    for t in texts:
        json.loads(t, parse_float=found.append)
    assert not found and '"0.25"' in texts[1]


def test_deleting(gstr1, api):
    mine, theirs = sale(gstr1), sale(gstr1, "INV-2")
    theirs.portal_state = SENT
    theirs.save(by_portal=True)
    assert api.delete(f"/api/gst/returns/{gstr1.id}/rows/B2B/{mine.id}").status_code == 204
    url = f"/api/gst/returns/{gstr1.id}/rows/B2B/{theirs.id}"
    r = api.delete(url)
    assert r.data["portal_state"] == DELETING and r.data["editable"] == [] and r.data["shade"] == "yellow"
    assert api.patch(url, {"invoice_value": "1"}, format="json").data["code"] == "deleting"
    assert len(entries.to_send_again(gstr1)) == 1
    assert api.post(url).data["portal_state"] == EDITED and GstInvoice.objects.count() == 1


def test_what_cannot_be_right_is_refused(gstr1):
    for change, said in (({"counterparty_gstin": "29ABCPM4821K1Z0"}, "last character"), ({"doc_date": "2025-01-01"}, "on or before 31-12-2024"), ({"doc_no": "INV_1"}, "up to 16"),
                         ({"place_of_supply": "38x"}, "not in the list"), ({"doc_date": "5/12/24"}, "not a date"), ({"nonsense": 1}, "Not a column"), ({"invoice_value": "NaN"}, "not a number")):
        with pytest.raises(BusinessRuleError, match=said):
            sale(gstr1, **change)
    sale(gstr1)
    with pytest.raises(BusinessRuleError, match="in this return already"):
        sale(gstr1)
    assert GstInvoice.objects.count() == 1


# ---------------------------------------------------------------- figures of the portal

def test_a_figure_of_the_portal_is_turned_into_an_input_on_purpose(make_reg, api, preparer):
    ret = registrations.open_return(make_reg(), "GSTR3B", DAY(2024, 12, 5))
    entries.pull_cells(ret, {"3.1(a).igst": "500", "4(A)(5).igst": "90"})
    url = f"/api/gst/returns/{ret.id}/cells"
    cell = lambda: {c["key"]: c for c in api.get(f"/api/gst/returns/{ret.id}").data["cells"]}["4(A)(5).igst"]  # noqa: E731
    assert (cell()["shade"], cell()["editable"], cell()["can_convert"]) == ("pink", False, True)
    r = api.post(url, {"key": "4(A)(5).igst", "do": "enter", "value": "80"}, format="json")
    assert r.status_code == 400 and r.data["code"] == "portal_figure"
    api.post(url, {"key": "4(A)(5).igst", "do": "convert"}, format="json")
    r = api.post(url, {"key": "4(A)(5).igst", "do": "enter", "value": "80"}, format="json")
    assert (r.data["value"], r.data["portal_value"], r.data["converted"], r.data["converted_by"], r.data["shade"]) == ("80.00", "90.00", True, "prep", "white")
    entries.pull_cells(ret, {"4(A)(5).igst": "95"})
    assert (cell()["value"], cell()["portal_value"]) == ("80.00", "95.00")
    assert api.post(url, {"key": "4(A)(5).igst", "do": "give_back"}, format="json").data["value"] == "95.00" and cell()["shade"] == "pink"


def test_cells_the_portal_fixed_are_never_inputs(make_reg):
    reg = make_reg()
    before, after = registrations.open_return(reg, "GSTR3B", DAY(2025, 6, 1)), registrations.open_return(reg, "GSTR3B", DAY(2025, 7, 1))
    for ret in (before, after):
        entries.pull_cells(ret, {"3.1(a).igst": "500"})
    assert entries.convert(before, "3.1(a).igst").converted
    with pytest.raises(BusinessRuleError, match="GSTR-1A"):
        entries.convert(after, "3.1(a).igst")


# ---------------------------------------------------------------- f, g: waiting for the portal

def test_f_a_return_the_portal_is_checking_is_read_only(gstr1, portal, api):
    row = sale(gstr1)
    signed_in(gstr1.registration)
    entries.pull_cells(gstr1, {"total": "1"})
    portal.plays(upload=Answer(QUEUED, "REF9"), look=[Answer(IN_PROGRESS, "REF9"), Answer(PROCESSED, "REF9")])
    r = api.post(f"/api/gst/returns/{gstr1.id}/send")
    assert r.status_code == 200 and r.data["done"]["status"] == QUEUED and r.data["done"]["reference"] == "REF9"
    page = api.get(f"/api/gst/returns/{gstr1.id}").data
    assert "has not answered yet" in page["lock"]["reason"] and "Check now" in page["lock"]["reason"] and page["rows"][0]["editable"] == [] and not page["cells"][0]["can_convert"]
    waiting = page["requests"][0]
    assert waiting["can_check_now"] and waiting["poll_after"] > timezone.now()
    url = f"/api/gst/returns/{gstr1.id}/rows"
    assert api.post(url, {"table": "B2B", "data": {"doc_no": "INV-5", "counterparty_gstin": CUSTOMER, "doc_date": "2024-12-05", "place_of_supply": "29"}}, format="json").data["code"] == "locked"
    for call in (lambda: api.patch(f"{url}/B2B/{row.id}", {"invoice_value": "1"}, format="json"), lambda: api.delete(f"{url}/B2B/{row.id}"), lambda: api.post(f"/api/gst/returns/{gstr1.id}/cells", {"key": "total", "do": "convert"}, format="json"),
                 lambda: api.post(f"/api/gst/returns/{gstr1.id}/send")):
        assert call().data["code"] == "locked"
    with pytest.raises(BusinessRuleError):
        GstInvoice.objects.get().save()  # an importer cannot go round it either
    assert api.post(waiting["check"]).data["done"]["status"] == IN_PROGRESS  # before the portal's time has come: allowed
    assert api.get(f"/api/gst/returns/{gstr1.id}").data["lock"]
    assert api.post(waiting["check"]).data["done"]["status"] == PROCESSED
    row = GstInvoice.objects.get()
    assert (row.portal_state, row.portal_reference) == (SENT, "REF9") and gstr1.lock() is None
    assert [a["status"] for a in api.get(f"/api/gst/requests/{waiting['id']}").data["history"]] == [QUEUED, IN_PROGRESS, PROCESSED]


def test_the_portal_decides_row_by_row(gstr1, portal):
    good, bad, gone = sale(gstr1), sale(gstr1, "INV-2"), sale(gstr1, "INV-3")
    gone.portal_state = SENT
    gone.save(by_portal=True)
    gone.remove()
    signed_in(gstr1.registration)
    portal.plays(upload=Answer(QUEUED, "R1"), look=Answer(WITH_ERROR, "R1"), ask_error_report=Answer(REPORT_ASKED, "R1"),
                 error_report=[Answer(REPORT_READY, "R1", {"raw": 1}, [Failure("GSTIN is cancelled", "B2B", f"INV-2 / {CUSTOMER} / 2024-12-05")])])
    req = services.start({"do": "send", "ret": gstr1.id}, None)["done"]
    assert [(r["doc_no"], r["delete"]) for r in portal.calls[0][1]] == [("INV-1", False), ("INV-2", False), ("INV-3", True)]
    req = services.start({"do": "check", "request": req.id}, None)["done"]
    assert req.status == REPORT_ASKED and gstr1.lock()  # the report will be about the figures as they are
    req = services.start({"do": "check", "request": req.id}, None)["done"]
    assert req.status == REPORT_READY and req.completed_at and req.error_ref.content["failures"][0]["message"] == "GSTIN is cancelled" and gstr1.lock() is None
    good.refresh_from_db(), bad.refresh_from_db()
    assert (good.portal_state, good.shade) == (SENT, "yellow") and (bad.portal_state, bad.shade, bad.portal_error) == (NOT_SENT, "white", "GSTIN is cancelled")
    assert not GstInvoice.objects.filter(pk=gone.pk).exists()
    assert list(req.attempts.values_list("status", flat=True)) == [QUEUED, WITH_ERROR, REPORT_ASKED, REPORT_READY]


def test_an_error_without_a_row_leaves_every_row_as_it_was(gstr1, portal):
    row = sale(gstr1)
    signed_in(gstr1.registration)
    portal.plays(upload=Answer(QUEUED, "R1"), look=Answer(WITH_ERROR, "R1", {"x": 1}, [Failure("Something is wrong")]))
    req = services.start({"do": "send", "ret": gstr1.id}, None)["done"]
    req = services.start({"do": "check", "request": req.id}, None)["done"]
    row.refresh_from_db()
    assert req.status == REPORT_READY and row.portal_state == NOT_SENT and "Something is wrong" in row.portal_error


def test_g_two_datasets_are_waited_for_separately(make_reg, portal):
    ret = registrations.open_return(make_reg(), "GSTR9", DAY(2024, 12, 5))
    signed_in(ret.registration)
    portal.plays(ask=[Answer(QUEUED, "MAIN-1"), Answer(QUEUED, "HSN-1")])
    main, hsn = (services.start({"do": "fetch", "ret": ret.id, "dataset": d}, None)["done"] for d in ("MAIN", "HSN"))
    assert ret.unanswered().count() == 2 and len(ret.lock()["requests"]) == 2
    with pytest.raises(BusinessRuleError, match="asked for already"):
        services.start({"do": "fetch", "ret": ret.id, "dataset": "HSN"}, None)
    assert services.poll()["checked"] == 0  # their time has not come
    GstPortalRequest.objects.filter(pk=hsn.pk).update(poll_after=timezone.now())
    portal.plays(look=Answer(PROCESSED, "HSN-1", {"cells": {"17.total": "7"}}))
    assert services.poll() == {"checked": 1, "finished": 1, "failed": 0, "sign_in": 0, "waiting": 2} and portal.calls == [("look", "HSN-1")]
    main.refresh_from_db(), hsn.refresh_from_db()
    assert (main.status, hsn.status) == (QUEUED, PROCESSED) and hsn.result_ref and ret.lock()["requests"] == [main.id] and ret.cells.get().portal_value == 7
    GstPortalRequest.objects.filter(pk=main.pk).update(poll_after=timezone.now())
    portal.plays(look=PortalError("The portal is closed for maintenance."))
    assert services.poll()["failed"] == 1
    main.refresh_from_db()
    assert main.outstanding and main.poll_after > timezone.now() and main.attempts.last().note == "The portal is closed for maintenance."


def test_an_answer_that_never_comes_can_be_given_up(gstr1, portal, api):
    sale(gstr1)
    signed_in(gstr1.registration)
    api.post(f"/api/gst/returns/{gstr1.id}/send")
    req = GstPortalRequest.objects.get()
    assert api.post(f"/api/gst/requests/{req.id}", {}, format="json").status_code == 400
    r = api.post(f"/api/gst/requests/{req.id}", {"note": "The portal shows nothing of it"}, format="json")
    assert not r.data["outstanding"] and r.data["history"][-1]["note"] == "The portal shows nothing of it" and gstr1.lock() is None


def test_what_the_portal_did_not_take_does_not_lock(gstr1, portal):
    sale(gstr1)
    signed_in(gstr1.registration)
    portal.plays(upload=PortalError("GSTR-1 of this period is filed."))
    with pytest.raises(BusinessRuleError, match="is filed"):
        services.start({"do": "send", "ret": gstr1.id}, None)
    assert gstr1.lock() is None and GstPortalAttempt.objects.last().note.startswith("Not taken")
    portal.plays(upload=Answer(QUEUED, ""))
    with pytest.raises(BusinessRuleError, match="Look on the portal"):
        services.start({"do": "send", "ret": gstr1.id}, None)
    assert gstr1.lock() is None


def test_history_cannot_be_changed(gstr1, portal):
    sale(gstr1)
    signed_in(gstr1.registration)
    services.start({"do": "send", "ret": gstr1.id}, None)
    for sql in ("UPDATE portal_request_attempt SET note='x'", "DELETE FROM portal_request_attempt", "UPDATE gst_credential_use SET purpose='x'", "UPDATE gst_credential_use SET outcome='x'", "DELETE FROM gst_credential_use"):
        with pytest.raises(DatabaseError, match="append-only"), transaction.atomic(), connection.cursor() as c:
            c.execute(sql)
    with pytest.raises(PermissionError):
        GstPortalAttempt.objects.first().save()


# ---------------------------------------------------------------- signing in with a person's help

def test_the_second_step_waits_and_the_work_goes_on(gstr1, portal, api, preparer):
    sale(gstr1)
    vault.save(gstr1.registration, "GSP", "meera.gst", SECRET)
    r = api.post(f"/api/gst/returns/{gstr1.id}/send")
    assert r.status_code == 202 and "SMS" in r.data["waiting"]["asked_for"] and not GstPortalRequest.objects.exists() and gstr1.lock() is None  # nothing is locked meanwhile
    assert api.get("/api/gst/requests").data["sign_in"][0]["id"] == r.data["waiting"]["id"]
    api.post(f"/api/gst/returns/{gstr1.id}/send")
    assert [c[0] for c in portal.calls] == ["sign_in"]  # no second code is sent while one is waited for
    url = r.data["waiting"]["answer"]
    assert "new code" in api.post(url, {"code": "000000"}, format="json").data["waiting"]["asked_for"]
    r = api.post(url, {"code": CODE}, format="json")
    assert r.data["done"][0]["status"] == QUEUED and not r.data["failed"] and gstr1.lock()
    uses = list(reversed(api.get(f"/api/gst/registrations/{gstr1.registration_id}/credentials/GSP").data["uses"]))
    assert [(u["user"], u["outcome"]) for u in uses] == [("prep", "Waits for a person: captcha or one-time password"), ("prep", "Waits for a person: captcha or one-time password"), ("prep", "Signed in"),
                                                         ("prep", "Waiting in the portal's queue - REF")]
    assert uses[-1]["period"] == "Dec 2024" and uses[-1]["purpose"] == "Send GSTR-1"


def test_e_invoice_portal_waits_for_its_second_factor(make_reg, portal, preparer):
    """No e-invoice work is built yet; its login goes the same way: separate, and a person's code opens it."""
    reg = make_reg()
    vault.save(reg, "GST_PORTAL", "meera.gst", "another")
    with pytest.raises(BusinessRuleError, match="No login is saved for .* on the e-Invoice portal"):
        services.start({"do": "profile", "registration": reg.id, "portal": "EINVOICE_PORTAL"}, preparer)
    vault.save(reg, "EINVOICE_PORTAL", "API_meera", SECRET)
    portal.plays(profile=Profile())
    # a scheduled check never sends a code to somebody's phone
    with pytest.raises(BusinessRuleError, match="Somebody has to sign in"):
        services.start({"do": "profile", "registration": reg.id, "portal": "EINVOICE_PORTAL"}, None)


def test_e_invoice_login_resumes(make_reg, portal, preparer):
    reg = make_reg()
    vault.save(reg, "EINVOICE_PORTAL", "API_meera", SECRET)
    portal.plays(profile=Profile())
    waiting = services.start({"do": "profile", "registration": reg.id, "portal": "EINVOICE_PORTAL"}, preparer)["waiting"]
    assert waiting.state == "WAITING" and portal.calls == [("sign_in", SECRET)]
    assert services.give_code(waiting, CODE, preparer)["done"] == [{"types": 0, "schemes": 0, "turnovers": 0, "notes": []}]
    assert GstSession.objects.get().state == "OPEN" and CODE not in str(GstSession.objects.values()) and TOKEN not in str(GstSession.objects.values())


def test_a_session_that_is_over_is_opened_again(gstr1, portal, preparer):
    sale(gstr1)
    signed_in(gstr1.registration)
    portal.plays(upload=[SignInOver("Invalid session"), Answer(QUEUED, "R2")])
    waiting = services.start({"do": "send", "ret": gstr1.id}, preparer)["waiting"]
    assert gstr1.lock() is None
    assert services.give_code(waiting, CODE, preparer)["done"][0].reference == "R2"


def test_a_way_that_signs_in_by_itself_is_polled(gstr1, portal, settings):
    sale(gstr1)
    signed_in(gstr1.registration)
    services.start({"do": "send", "ret": gstr1.id}, None)
    GstSession.objects.update(state="ENDED")
    GstPortalRequest.objects.update(poll_after=timezone.now())
    assert services.poll()["sign_in"] == 1 and GstPortalRequest.objects.get().outstanding
    settings.CAMITRA_GSP_ADAPTER = "gst_stand_ins.Unattended"
    portal.plays(look=Answer(PROCESSED, "REF"))
    assert services.poll()["finished"] == 1


def test_the_profile_is_read_from_the_portal(make_reg, portal):
    reg = make_reg()
    signed_in(reg)
    portal.plays(profile=Profile([("REGULAR", "", DAY(2024, 4, 1)), ("COMPOSITION", "TRADER", DAY(2025, 4, 1))], [("QRMP", DAY(2024, 4, 1)), ("MONTHLY", DAY(2024, 7, 1))], [("2024-25", "AGGREGATE", D("1200000"))]))
    assert services.start({"do": "profile", "registration": reg.id}, None)["done"]["notes"] == []
    assert [(s.tax_payer_type, s.source) for s in reg.type_spans.all()] == [("REGULAR", "PORTAL"), ("COMPOSITION", "PORTAL")]
    assert [s.scheme for s in reg.schemes.all()] == ["QRMP", "MONTHLY"] and registrations.turnover(reg, "2024-25") == D("1200000")
    with pytest.raises(BusinessRuleError, match="The portal says"):
        registrations.set_scheme(reg, "QRMP", DAY(2024, 7, 1))


# ---------------------------------------------------------------- the ways to the portal

def test_the_narrowest_setting_that_can_do_the_form_holds(make_reg, preparer, reviewer, firm, client_meera):
    reg = make_reg()
    ret = GstReturn.objects.create(firm=reg.firm, registration=reg, form="GSTR9C", period_type="YEAR", period_start=DAY(2024, 4, 1), period_end=DAY(2025, 3, 31))  # opened by hand: it waits for GSTR-9
    assert (ways.transport_for(reg, "GSTR1").transport, ways.transport_for(reg, "GSTR1").scope) == ("GSP", "installation")
    with pytest.raises(BusinessRuleError, match="Only a reviewer"):
        ways.put(preparer, "firm", "HIDDEN", firm=firm)
    ways.put(reviewer, "firm", "HIDDEN", firm=firm)
    ways.put(preparer, "client", "GSP", form="GSTR3B", client=client_meera)
    assert [(c.transport, c.scope, c.for_form) for c in (ways.transport_for(reg, f) for f in ("GSTR1", "GSTR3B"))] == [("HIDDEN", "firm", False), ("GSP", "client", True)]
    held = ways.transport_for(reg, "GSTR9C", ret)
    assert held.transport == "GSP" and held.passed_over == ["Direct, with a captcha (firm setting) cannot do GSTR-9C"]
    with pytest.raises(BusinessRuleError, match="cannot do GSTR-9C"):
        ways.put(preparer, "return", "HIDDEN", form="GSTR9C", ret=ret)
    ways.put(reviewer, "firm", None, firm=firm)
    assert ways.transport_for(reg, "GSTR1").scope == "installation"


def test_without_a_provider_it_says_so(gstr1, api, settings, key):
    for name in ("CAMITRA_GSP_URL", "CAMITRA_GSP_CLIENT_ID", "CAMITRA_GSP_CLIENT_SECRET", "CAMITRA_GSP_PUBLIC_KEY"):
        setattr(settings, name, "")
    sale(gstr1)
    r = api.post(f"/api/gst/returns/{gstr1.id}/send")
    assert r.status_code == 400 and r.data["code"] == "not_connected" and "no contract with a GST Suvidha Provider" in r.data["detail"]
    ways.put(gstr1.created_by, "client", "HIDDEN", client=gstr1.registration.client)
    assert "cannot reach the GST portal directly" in api.post(f"/api/gst/returns/{gstr1.id}/send").data["detail"]
    ways.put(gstr1.created_by, "client", "USER_BROWSER", client=gstr1.registration.client)
    assert ways.transport_for(gstr1.registration, "GSTR1").transport == "GSP"


def test_the_provider_protocol(gstr1, key, settings, tmp_path, preparer):
    """The built-in GSP adapter against a stand-in that opens and checks what it gets."""
    provider = Provider(tmp_path)
    try:
        settings.CAMITRA_GSP_URL, settings.CAMITRA_GSP_CLIENT_ID, settings.CAMITRA_GSP_CLIENT_SECRET, settings.CAMITRA_GSP_PUBLIC_KEY = provider.url, "cid", "csecret", str(provider.key_file)
        settings.CAMITRA_GSP_TEST = True
        sale(gstr1, lines=[{"gst_rate": "18", "taxable_value": "1000"}, {"gst_rate": "5", "taxable_value": "200", "cess_rate": "1"}])
        sale(gstr1, "INV-2")
        vault.save(gstr1.registration, "GSP", "meera.gst", "")
        waiting = services.start({"do": "send", "ret": gstr1.id}, preparer)["waiting"]
        assert services.give_code(waiting, "111111", preparer)["waiting"].asked_for.startswith("That one-time password was wrong")
        req = services.give_code(waiting, CODE, preparer)["done"][0]
        assert req.reference == "LAPN24235325555"
        invoice = provider.saved["b2b"][0]["inv"][0]
        assert provider.saved["fp"] == "122024" and provider.saved["b2b"][0]["ctin"] == CUSTOMER and (invoice["inum"], invoice["idt"], invoice["pos"], invoice["rchrg"]) == ("INV-1", "05-12-2024", "29", "N")
        assert [x["itm_det"] for x in invoice["itms"]] == [{"rt": 18.0, "txval": 1000.0, "camt": 90.0, "samt": 90.0}, {"rt": 5.0, "txval": 200.0, "camt": 5.0, "samt": 5.0, "csamt": 2.0}]
        method, path, headers, _ = provider.seen[-1]
        assert method == "PUT" and path.endswith("/v2.2/returns/gstr1") and headers["auth-token"] == TOKEN and headers["state-cd"] == "29" and headers["ret_period"] == "122024"
        assert services.start({"do": "check", "request": req.id}, preparer)["done"].status == IN_PROGRESS
        provider.status = {"status_cd": "PE", "error_report": {"b2b": [{"ctin": CUSTOMER, "error_cd": "RET191", "error_msg": "Duplicate invoice", "inv": [{"inum": "INV-2", "idt": "05-12-2024"}]}]}}
        assert services.start({"do": "check", "request": req.id}, preparer)["done"].status == REPORT_READY
        assert dict(GstInvoice.objects.values_list("doc_no", "portal_state")) == {"INV-1": SENT, "INV-2": NOT_SENT} and GstInvoice.objects.get(doc_no="INV-2").portal_error == "Duplicate invoice (RET191)"
        paths = [s[1] for s in provider.seen]
        last = max(i for i, p in enumerate(paths) if "ref_id=LAPN24235325555" in p)
        assert "action=B2B&" in paths[last + 1]  # and then what it has now
        assert "every row as it is here" in GstReturn.objects.get(pk=gstr1.pk).portal_note
        assert CODE not in json.dumps([s[1:] for s in provider.seen])
    finally:
        provider.close()


# ---------------------------------------------------------------- h: logins

def _addresses(resolver, prefix=""):
    for p in resolver.url_patterns:
        here = prefix + str(p.pattern)
        yield from _addresses(p, here) if hasattr(p, "url_patterns") else [here]


def test_h_no_login_can_be_read_back(gstr1, portal, api, client_meera, reviewer):
    """Every address of the API, the change log, the admin site and a full export, for each portal: neither the password, nor
    its sealed form, nor the token of the session, nor the one-time password."""
    from django.apps import apps
    from django.contrib import admin
    from django.core import serializers
    from django.urls import get_resolver
    reg, seen = gstr1.registration, []
    sale(gstr1)
    for name in ("GST_PORTAL", "EINVOICE_PORTAL", "GSP"):
        r = api.put(f"/api/gst/registrations/{reg.id}/credentials/{name}", {"username": "u-" + name, "password": SECRET}, format="json")
        assert r.status_code == 200 and set(r.data) == {"portal", "saved", "username", "saved_at", "saved_by", "can_store", "uses"} and r.data["saved"]
        seen.append(r.content.decode())
    waiting = api.post(f"/api/gst/returns/{gstr1.id}/send")
    seen += [waiting.content.decode(), api.post(waiting.data["waiting"]["answer"], {"code": CODE}, format="json").content.decode()]
    portal.plays(look=RuntimeError(f"login failed for {SECRET}"))
    req = GstPortalRequest.objects.get()
    r = api.post(f"/api/gst/requests/{req.id}/check")
    assert r.status_code == 400 and r.data["detail"] == "The session with the portal failed (RuntimeError)."
    portal.plays(look=PortalError(f"Wrong password: {SECRET}"))
    r = api.post(f"/api/gst/requests/{req.id}/check")
    assert r.data["detail"] == "The portal refused the login."
    seen.append(r.content.decode())
    session = GstSession.objects.get()
    sealed = [*GstCredential.objects.values_list("sealed_secret", flat=True), session.sealed_state]
    assert len(set(sealed)) == 4
    called = 0
    for pattern in _addresses(get_resolver()):
        for pk in {reg.id, gstr1.id, req.id, session.id, client_meera.id}:
            for name in ("GST_PORTAL", "EINVOICE_PORTAL", "GSP"):
                path = "/" + re.sub(r"<int:(reg|ret|request|session|imp|kept|challan|remark|task|file)_id>", str(pk), pattern).replace("<str:step>", "validate").replace("<int:client_id>", str(client_meera.id)).replace("<int:client>", str(client_meera.id)).replace("<str:portal>", name).replace("<str:table>", "B2B").replace("<int:row_id>", str(GstInvoice.objects.get().id))
                path = path.replace("<str:key>", "B2B").replace("<str:kind>", "customers").replace("<int:line_no>", "1").replace("<int:entry_id>", "1")
                if path.startswith("/admin") or "/gst" not in path:
                    continue
                assert "<" not in path, path  # an address with another kind of part has to be added here
                r = api.get(path)
                called += r.status_code == 200
                seen.append(r.content.decode())
    assert called > 12
    seen += [f"{x.old_value} {x.new_value} {x.note}" for x in AuditLog.objects.all()]
    api.delete(f"/api/gst/registrations/{reg.id}/credentials/GSP")
    seen += [f"{x.old_value} {x.new_value} {x.note}" for x in AuditLog.objects.filter(model="gst.GstCredential")]
    seen.append(str(list(GstCredentialUse.objects.values())) + str(list(GstPortalAttempt.objects.values())))
    secrets = [SECRET, TOKEN, CODE, *sealed]
    assert not [s for s in secrets for text in seen if s in text]
    assert GstSession.objects.get().sealed_state == ""  # the session goes with the login
    whole = "".join(serializers.serialize("json", m.objects.all()) for m in apps.get_app_config("gst").get_models())
    assert SECRET not in whole and TOKEN not in whole and CODE not in whole
    assert not {m.__name__ for m in admin.site._registry} & {"GstCredential", "GstCredentialUse", "GstSession"}


def test_every_view_and_export_of_gst_was_looked_at():
    """The only code that opens a sealed value is vault.py and what services.py passes to an adapter. A new reader fails here."""
    root, found = Path(__file__).resolve().parents[1] / "apps", {}
    for path in root.rglob("*.py"):
        if "migrations" not in path.parts:
            hits = set(re.findall(r"\b(sealed_secret|sealed_state|unseal)\b", path.read_text(encoding="utf-8")))
            if hits:
                found[path.relative_to(root).as_posix()] = hits
    assert found == {"gst/models.py": {"sealed_secret", "sealed_state"}, "gst/vault.py": {"sealed_secret", "unseal"}, "gst/services.py": {"sealed_state", "unseal"}, "gst/views.py": {"sealed_state"}}
    views = (root / "gst/views.py").read_text(encoding="utf-8")
    assert views.count("sealed_state") == 1 and 'sealed_state=""' in views  # it only empties it


def test_a_login_of_another_firm_is_not_there(gstr1, key, db):
    from apps.core.models import Firm, User
    other = api_of(User.objects.create_user("else", password="x-test-pass", firm=Firm.objects.create(name="Other"), role="partner"))
    for path in (f"registrations/{gstr1.registration_id}", f"registrations/{gstr1.registration_id}/credentials/GSP", f"returns/{gstr1.id}", f"registrations/{gstr1.registration_id}/dues"):
        assert other.get(f"/api/gst/{path}").status_code == 404


# ---------------------------------------------------------------- i, j: figures

def test_i_no_figure_is_typed_into_the_code():
    """The figures of the prompt and the others of the table. What is left is not a rate: each is named here with its reason."""
    root = Path(__file__).resolve().parents[1] / "apps" / "gst"
    figures = {250000, 100000, 0.18, 0.35, 5, 12, 18, 28, 35, 40, 0.25, 0.28, 0.05, 0.12, 500000, 50000000, 20000000, 10000000, 1.5, 7.5, 11, 13, 20, 22, 24, 25}
    allowed = {("periods.py", "12"): "months in a year", ("views.py", "20"): "length of the name of a dataset",
               ("gsp.py", "5"): "hours after which a session is not used any more", ("gsp.py", "45"): "the same, minutes",
               **{("forms.py", n): "number of a table in the form" for n in ("5", "11", "12", "13", "18")}, ("figures.py", "5"): "number of a table in the form",
               **{("models.py", n): "number the portal gives a kind of document" for n in ("5", "11", "12")}, ("screens.py", "20"): "length of an acknowledgement number", **{("paper_files.py", n): "width of a column, or size of the letters, in a file to print" for n in ("11", "12", "18", "20", "22")},
               ("rules.py", "5"): "a lakh is ten to the fifth"}
    names = {"max_length", "max_digits", "decimal_places"}  # sizes of columns
    found = []
    for path in root.rglob("*.py"):
        if path.name in ("seed_data.py", "seed_lists.py") or "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        sizes = {id(k.value) for n in ast.walk(tree) if isinstance(n, ast.Call) for k in n.keywords if k.arg in names}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and not isinstance(node.value, bool) and id(node) not in sizes:
                try:
                    v = float(node.value) if isinstance(node.value, (int, float, str)) else None
                except ValueError:
                    continue
                if v in figures and (path.name, str(node.value)) not in allowed:
                    found.append(f"{path.name}:{node.lineno} {node.value}")
    assert not found, found
    screens = Path(__file__).resolve().parents[2] / "frontend" / "src"
    assert not [p.name for p in screens.rglob("*.ts*") if re.search(r"b2cl|250000|qrmp", p.read_text(encoding="utf-8"), re.I)] if screens.exists() else True


def test_j_the_b2c_large_limit_by_year_and_by_day():
    assert (rules.for_year("b2cl_threshold", "2024-25"), rules.for_year("b2cl_threshold", "2025-26")) == (250000, 100000)
    assert rules.changes_in("b2cl_threshold", "2024-25") == [DAY(2024, 8, 1)] and rules.changes_in("b2cl_threshold", "2025-26") == []
    assert [rules.is_b2c_large(D(150000), True, d) for d in (DAY(2024, 7, 31), DAY(2024, 8, 1))] == [False, True] and not rules.is_b2c_large(D(900000), False, DAY(2025, 1, 1))
    assert rules.b2c_large_label(DAY(2025, 5, 1)).endswith("above Rs 1,00,000")


def test_a_new_figure_is_a_new_row():
    assert rules.value("interest_late_tax", DAY(2027, 5, 1)) == 18
    GstRateParam.objects.create(parameter="interest_late_tax", valid_from=DAY(2027, 4, 1), value=15)
    assert (rules.value("interest_late_tax", DAY(2027, 3, 31)), rules.value("interest_late_tax", DAY(2027, 4, 1))) == (18, 15)
    from apps.gst.management.commands.seed_gst import seed
    lines = AuditLog.objects.count()
    seed()
    assert rules.value("interest_late_tax", DAY(2027, 4, 1)) == 15 and AuditLog.objects.count() == lines  # seeding again changes nothing
    with pytest.raises(BusinessRuleError, match="Add it to the GST rate table"):
        rules.value("qrmp_turnover_limit", DAY(2019, 1, 1))


def test_the_seeded_figures():
    then, now = DAY(2024, 6, 1), DAY(2025, 10, 1)
    assert [str(r.normalize()) for r in lists.rates(then)] == ["0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28"] and 40 in lists.rates(now)
    assert [rules.value("composition_rate", then, o) for o in ("EXEMPT", "TRADER", "FOOD", "SERVICES")] == [0, 1, 5, 6]
    assert (rules.hsn_digits(D("50000000"), now), rules.hsn_digits(D("50000001"), now)) == (4, 6)
    quarter, month = Period.containing(QUARTER, DAY(2024, 9, 1)), Period.containing(MONTH, DAY(2024, 9, 1))
    october = Period.containing(MONTH, DAY(2024, 10, 1))
    assert (rules.fixed_sum(D(100000), quarter, october), rules.fixed_sum(D(100000), month, october)) == (35000, 100000)


def test_states_by_date(make_reg):
    names = lambda on: {s.code: s.name for s in rules.states(on)}  # noqa: E731
    before, after = names(DAY(2020, 7, 1)), names(DAY(2020, 9, 1))
    assert (before["25"], before["26"]) == ("Daman and Diu", "Dadra and Nagar Haveli") and "25" not in after and after["26"] == "Dadra and Nagar Haveli and Daman and Diu"
    assert "38" not in names(DAY(2019, 6, 1)) and after["38"] == "Ladakh"
    assert [s.name for s in rules.states_of_year("2020-21") if s.code in ("25", "26")] == ["Daman and Diu", "Dadra and Nagar Haveli", "Dadra and Nagar Haveli and Daman and Diu"]


# ---------------------------------------------------------------- one client, every period

def test_an_invoice_number_used_before_is_seen(make_reg, api):
    reg = make_reg()
    april, december = (registrations.open_return(reg, "GSTR1", d) for d in (DAY(2024, 4, 1), DAY(2024, 12, 1)))
    sale(april, doc_date="2024-04-10")
    r = api.post(f"/api/gst/returns/{december.id}/rows", {"table": "B2B", "data": {"doc_no": "inv-1", "counterparty_gstin": CUSTOMER, "doc_date": "2024-12-05", "place_of_supply": "29"}}, format="json")
    assert r.status_code == 201 and r.data["warnings"] == ["Invoice No. INV-1 is used already in GSTR-1 Apr 2024, dated 10-04-2024. The portal takes a number only once in a financial year."]
    next_year = registrations.open_return(reg, "GSTR1", DAY(2025, 4, 1))
    assert entries.save_row(next_year, "B2B", {"doc_no": "INV-1", "counterparty_gstin": CUSTOMER, "doc_date": "2025-04-05", "place_of_supply": "29"})[1] == []


def test_supplies_declared_next_year(make_reg):
    reg = make_reg()
    for no, day, reported in (("A", "2025-03-20", DAY(2025, 3, 1)), ("B", "2025-03-21", DAY(2025, 10, 1)), ("C", "2025-03-22", DAY(2025, 11, 1)), ("D", "2025-04-02", DAY(2025, 4, 1))):
        sale(registrations.open_return(reg, "GSTR1", reported), no, doc_date=day)
    assert [i.doc_no for i in history.declared_next_year(reg, "2024-25")] == ["B"]


def test_the_service_cap_needs_last_year(make_reg):
    reg = make_reg(since=DAY(2023, 4, 1))
    assert history.composition_service_cap(reg, "2024-25")["cap"] is None
    registrations.set_type(reg, "COMPOSITION", DAY(2024, 4, 1), "FOOD")
    cap = history.composition_service_cap(reg, "2024-25")
    assert cap["cap"] == 500000 and "is not known" in cap["why"]
    sale(registrations.open_return(reg, "GSTR1", DAY(2023, 6, 1)), doc_date="2023-06-01", lines=[{"gst_rate": "18", "taxable_value": "8000000"}])
    cap = history.composition_service_cap(reg, "2024-25")
    assert (cap["cap"], cap["turnover_from"]) == (800000, "returns")
    GstTurnover.objects.create(registration=reg, financial_year="2023-24", measure="STATE", amount=D("9000000"))
    assert history.composition_service_cap(reg, "2024-25")["cap"] == 900000
    registrations.set_type(reg, "COMPOSITION", DAY(2025, 4, 1), "SERVICES")
    assert history.composition_service_cap(reg, "2025-26")["cap"] is None


def test_there_is_one_client_record():
    assert Client._meta.get_field("gst_registrations").related_model is GstRegistration
    assert not [f.name for f in GstRegistration._meta.fields if "year" in f.name]
