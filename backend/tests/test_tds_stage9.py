"""Stage 9T: Form 141 and the forms before it, by PAN; and TCS. Every PAN here is made up."""
import datetime as dt
from decimal import Decimal

import pytest
from django.db import DatabaseError, transaction
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import AuditLog, Client
from apps.tds.models import PanForm, PanFormRow, TdsCertificate, TdsFile, TdsParam
from conftest import day_is

from tests.tdskit import D, company, day, payee, tan_of

pytestmark = pytest.mark.django_db
URL = "/api/tds/by-pan"
HOUSE = {"kind_of": "BUILDING", "door": "12", "city": "Bengaluru", "state": "29", "pincode": "560001", "agreed_on": "01-09-2026"}
SELLER = {"name": "Kiran Seller", "pan": "ABCPS1234K", "address": "4 Lake Road, Bengaluru"}


def person(firm, name="Anil Buyer", pan="ABCPB1234L", **more):
    return Client.objects.create(firm=firm, name=name, pan=pan, assessee_status="individual", date_of_birth=day("01-04-1980"), address="7 Hill Street, Bengaluru", **more)


def api_of(user) -> APIClient:
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}")
    return api


@pytest.fixture
def api(preparer):
    day_is(2026, 10, 15)
    return api_of(preparer)


@pytest.fixture
def boss(reviewer):
    return api_of(reviewer)


def ok(response, code=200):
    assert response.status_code == code, response.content[:600]
    return response.json() if response.content else {}


def refused(response, *words, code=400):
    assert response.status_code == code, response.content[:600]
    for w in words:
        assert w in response.json()["detail"], response.json()
    return response.json()


def start(api, client, purpose="PROPERTY", when="10-10-2026", data=None, **more):
    pk = ok(api.post(URL, {"client": client.pk, "purpose": purpose, "day": when, **more}, format="json"), 201)["id"]
    return ok(api.patch(f"{URL}/{pk}", {"data": data or {}}, format="json"))


def add(api, form, **given):
    return ok(api.post(f"{URL}/{form['id']}/rows", given, format="json"), 201)


def errors(form):
    return [p["text"] for p in form["problems"] if p["level"] == "error"]


def sale(api, client, price="6000000", stamp="6500000", when="10-10-2026", **more):
    return start(api, client, when=when, data={**HOUSE, "value": price, "stamp": stamp, **more})


def filed(boss, form, **more):
    given = {"ack_no": "123456789012345", "filed_on": "15-10-2026", "bsr": "0510308", "serial_no": "123", "tax": form["totals"]["tax"], "interest": form["totals"]["interest"], "fee": form["totals"]["fee"], **more}
    return ok(boss.post(f"{URL}/{form['id']}/filed", given, format="json"))


# ---------------------------------------------------------------- the test of the brief

def test_property_is_taxed_on_the_higher_of_price_and_stamp_value(api, firm):
    form = add(api, sale(api, person(firm)), **SELLER)
    assert (form["form"], form["schedule"], form["certificate"]) == ("141", "B", "132")
    row = form["rows"][0]
    assert (D(row["taxed_on"]), D(row["rate"]), D(row["tax"])) == (D(6500000), D(1), D(65000))
    assert "stamp duty value" in row["why"] and form["due"] == "2026-11-30"
    assert errors(form) == [] and D(form["totals"]["total"]) == 65000


@pytest.mark.parametrize("price, stamp, tax", [("4900000", "4999999", 0), ("4000000", "5000000", 50000), ("5000000", "4000000", 50000), ("7000000", "6500000", 70000)])
def test_the_limit_is_that_of_the_whole_property(api, firm, price, stamp, tax):
    assert D(add(api, sale(api, person(firm), price, stamp), **SELLER)["rows"][0]["tax"]) == tax


def test_joint_buyers_each_file_for_their_own_share(api, firm):
    first, second = person(firm), person(firm, "Bina Buyer", "ABCPC1234M")
    form = sale(api, first)
    form = ok(api.put(f"{URL}/{form['id']}/buyers", {"share": "60", "buyers": [{"name": "Bina Buyer", "pan": second.pan, "share": "40"}]}, format="json"))
    form = add(api, form, **SELLER)
    assert D(form["rows"][0]["tax"]) == 39000 and errors(form) == []
    assert form["buyers"][0]["pan"].endswith("234M") and "ABCPC" not in str(form)
    new = ok(api.post(f"{URL}/{form['id']}/other-buyer", {"buyer": form["buyers"][0]["id"]}, format="json"), 201)["id"]
    other = ok(api.get(f"{URL}/{new}"))
    assert (other["client_name"], D(other["share"]), other["buyers"][0]["name"], D(other["rows"][0]["tax"])) == ("Bina Buyer", 40, "Anil Buyer", 26000)
    assert errors(other) == [] and other["rows"][0]["deductee"] != form["rows"][0]["deductee"]


def test_a_joint_buyer_who_is_no_client(api, firm):
    form = sale(api, person(firm))
    form = ok(api.put(f"{URL}/{form['id']}/buyers", {"share": "50", "buyers": [{"name": "Somebody", "pan": "ABCPC1234M", "share": "50"}]}, format="json"))
    refused(api.post(f"{URL}/{form['id']}/other-buyer", {"buyer": form["buyers"][0]["id"]}, format="json"), "not a client")
    refused(api.put(f"{URL}/{form['id']}/buyers", {"share": "50", "buyers": [{"name": "Same", "pan": "ABCPB1234L", "share": "50"}]}, format="json"), "PAN of Anil Buyer")


def test_one_buyer_and_many_sellers(api, firm):
    form = add(api, sale(api, person(firm)), **SELLER, share="75")
    assert any("75% together" in e for e in errors(form))
    form = add(api, form, name="Lata Seller", pan="ABCPT1234Q", address="Same house")
    assert [D(r["tax"]) for r in form["rows"]] == [48750, 16250] and D(form["totals"]["tax"]) == 65000 and errors(form) == []


def test_a_company_and_a_person_cannot_stand_in_one_form(api, firm):
    form = add(api, sale(api, person(firm)), **SELLER, share="50")
    form = add(api, form, name="Seller Limited", pan="AAACS1234E", share="50")
    assert any("Companies and other payees" in e for e in errors(form))


def test_no_pan_means_twenty_percent_and_no_certificate(api, firm):
    form = add(api, sale(api, person(firm)), name="No Pan", reason="CERT", certificate_no="C1", typed_rate="0")
    assert (D(form["rows"][0]["rate"]), D(form["rows"][0]["tax"])) == (20, 1300000) and "no valid PAN" in form["rows"][0]["why"]


def test_a_typed_rate_needs_its_reason(api, firm):
    form = sale(api, person(firm))
    refused(api.post(f"{URL}/{form['id']}/rows", {**SELLER, "reason": "CERT", "typed_rate": "0.5"}, format="json"), "number of the certificate")
    refused(api.post(f"{URL}/{form['id']}/rows", {**SELLER, "reason": "OTHER", "typed_rate": "0.5"}, format="json"), "needs a reason")
    refused(api.post(f"{URL}/{form['id']}/rows", {**SELLER, "reason": "CERT", "certificate_no": "ABC1"}, format="json"), "Enter the rate")
    form = add(api, form, **SELLER, reason="CERT", certificate_no="ABC1", typed_rate="0.5")
    assert D(form["rows"][0]["tax"]) == 32500 and "by certificate" in form["rows"][0]["why"]


# ---------------------------------------------------------------- instalments

def test_instalments_catch_up_with_the_stamp_value_in_the_last_one(api, boss, firm):
    form = add(api, sale(api, person(firm), mode="PARTS", part="FIRST"), **SELLER, amount="1000000")
    assert D(form["rows"][0]["tax"]) == 10000 and form["can_go_on"]
    form = filed(boss, form)
    day_is(2026, 12, 20)
    second = ok(api.get(f"{URL}/{ok(api.post(f'{URL}/{form["id"]}/next', {'day': '05-12-2026'}, format='json'), 201)['id']}"))
    assert second["data"]["prev_ack"] == "123456789012345" and D(second["rows"][0]["before"]) == 1000000 and second["previous"]["id"] == form["id"]
    refused(api.post(f"{URL}/{form['id']}/next", {"day": "06-12-2026"}, format="json"), "there already", code=409)
    second = add(api, second, id=second["rows"][0]["id"], amount="2000000")
    assert D(second["rows"][0]["tax"]) == 20000
    second = filed(boss, second, filed_on="20-12-2026", ack_no="22")
    last = ok(api.get(f"{URL}/{ok(api.post(f'{URL}/{second["id"]}/next', {'day': '18-12-2026', 'part': 'LAST'}, format='json'), 201)['id']}"))
    last = add(api, last, id=last["rows"][0]["id"], amount="3000000")
    # price 60,00,000 in all, stamp duty value 65,00,000: the last one makes up the difference
    assert (D(last["rows"][0]["taxed_on"]), D(last["rows"][0]["tax"])) == (3500000, 35000) and not last["can_go_on"]
    paid = {s["title"]: s for s in ok(api.get(f"{URL}/{last['id']}/worksheet"))["sections"]}
    assert ("Paid in all, with this instalment", "60,00,000") in [(x["label"], x["value"].replace(".00", "")) for x in paid["The property"]["lines"]]


def test_a_last_instalment_that_does_not_reach_the_price_is_asked_about(api, firm):
    form = add(api, sale(api, person(firm), mode="PARTS", part="LAST", prev_ack="1"), **SELLER, before="1000000", amount="2000000")
    assert any("Is this the last one?" in p["text"] for p in form["problems"]) and errors(form) == []
    form = add(api, sale(api, person(firm, "Other", "ABCPD1234M"), mode="PARTS", part="NEXT"), **SELLER, amount="2000000")
    assert errors(form) == ["Enter: Acknowledgement number of the instalment before."]


# ---------------------------------------------------------------- which form, which month

def test_the_day_of_payment_picks_the_act(api, firm):
    buyer = person(firm)
    old = sale(api, buyer, when="31-03-2026")
    assert (old["form"], old["schedule"], old["fy"], old["certificate"], old["due"]) == ("26QB", "", "2025-26", "16B", "2026-04-30")
    new = sale(api, buyer, when="01-04-2026")
    assert (new["form"], new["fy"], new["due"]) == ("141", "2026-27", "2026-05-30")
    refused(api.post(f"{URL}/{new['id']}/rows", {**SELLER, "paid_on": "31-03-2026"}, format="json"), "Financial Year 2025-26", "another form")
    refused(api.post(f"{URL}/{new['id']}/rows", {**SELLER, "deducted_on": "02-05-2026"}, format="json"), "April 2026", "form of its own")
    old = add(api, old, **SELLER, share="50")
    old = add(api, old, name="Lata Seller", pan="ABCPT1234Q", share="50")
    assert any("room for 1 payee" in e for e in errors(old))


def test_each_purpose_has_its_form(api, firm):
    buyer = person(firm)
    for purpose, new, letter, before in (("RENT", "141", "A", "26QC"), ("CONTRACT", "141", "C", "26QD"), ("VDA", "141", "D", "26QE")):
        assert (start(api, buyer, purpose)["form"], start(api, buyer, purpose)["schedule"]) == (new, letter)
        assert start(api, buyer, purpose, "10-03-2026")["form"] == before


def test_who_may_use_it(api, firm):
    maker = company(firm)
    for purpose in ("RENT", "CONTRACT", "VDA", "PROPERTY_NR"):
        refused(api.post(URL, {"client": maker.pk, "purpose": purpose, "day": "10-10-2026"}, format="json"), "only an individual or HUF")
    assert start(api, maker)["schedule"] == "B"
    buyer = person(firm)
    refused(api.post(URL, {"client": buyer.pk, "purpose": "PROPERTY_NR", "day": "30-09-2026"}, format="json"), "01-10-2026", "144")
    assert start(api, buyer, "PROPERTY_NR", "01-10-2026")["schedule"] == "E"
    refused(api.post(URL, {"client": buyer.pk, "purpose": "RESIDENT", "day": "01-10-2026"}, format="json"), "Pick what was paid")


# ---------------------------------------------------------------- rent, contractors, virtual assets, non-residents

RENTED = {"kind_of": "BUILDING", "door": "3", "city": "Mysuru", "state": "29", "pincode": "570001"}


def test_rent_is_taxed_once_for_the_year(api, firm):
    day_is(2027, 4, 5)
    form = start(api, person(firm), "RENT", "31-03-2027", {**RENTED, "months": "12", "ends": "YEAR", "value": "720000", "last_month": "60000"})
    form = add(api, form, name="Uma Landlord", pan="ABCPU1234K", address="Mysuru")
    assert (D(form["rows"][0]["taxed_on"]), D(form["rows"][0]["tax"])) == (720000, 14400) and errors(form) == [] and form["due"] == "2027-04-30"
    form = ok(api.patch(f"{URL}/{form['id']}", {"data": {"value": "600000", "last_month": "50000"}}, format="json"))
    assert D(form["rows"][0]["tax"]) == 0 and "50,000" in form["rows"][0]["why"]


def test_rent_without_pan_is_never_more_than_the_last_month(api, firm):
    day_is(2027, 4, 5)
    form = start(api, person(firm), "RENT", "31-03-2027", {**RENTED, "months": "12", "ends": "YEAR", "value": "720000", "last_month": "60000"})
    form = add(api, form, name="Uma Landlord")
    assert D(form["rows"][0]["tax"]) == 60000 and "last month" in form["rows"][0]["why"]


def test_rent_in_the_middle_of_the_year_is_the_end_of_a_tenancy(api, firm):
    form = start(api, person(firm), "RENT", "10-10-2026", {**RENTED, "months": "7", "ends": "YEAR", "value": "420000", "last_month": "60000"})
    assert any("March 2027" in e for e in errors(add(api, form, name="Uma Landlord", pan="ABCPU1234K")))
    assert errors(ok(api.patch(f"{URL}/{form['id']}", {"data": {"ends": "TENANCY"}}, format="json"))) == []


def test_a_contractor_is_taxed_once_the_year_is_over_fifty_lakh(api, boss, firm):
    owner, works = person(firm), {"name": "Mohan Works", "pan": "ABCPM1234K", "nature": "CONTRACT"}
    first = add(api, start(api, owner, "CONTRACT", "10-08-2026"), **works, amount="3000000")
    assert D(first["rows"][0]["tax"]) == 0
    second = add(api, start(api, owner, "CONTRACT", "10-10-2026"), **works, amount="2500000")
    assert (D(second["rows"][0]["taxed_on"]), D(second["rows"][0]["tax"])) == (5500000, 110000)
    third = add(api, start(api, owner, "CONTRACT", "12-10-2026"), **works, amount="100000")
    assert D(third["rows"][0]["tax"]) == 2000
    first = add(api, first, id=first["rows"][0]["id"], amount="6000000")   # the later drafts are worked out again
    assert D(first["rows"][0]["tax"]) == 120000 and D(ok(api.get(f"{URL}/{second['id']}"))["rows"][0]["tax"]) == 50000
    # what was paid outside this program is typed
    typed = add(api, start(api, person(firm, "Other", "ABCPD1234M"), "CONTRACT", "10-10-2026"), **works, amount="100000", in_year="5100000")
    assert D(typed["rows"][0]["tax"]) == 102000


def test_virtual_assets(api, firm):
    form = add(api, start(api, person(firm), "VDA"), name="Coin Seller", pan="ABCPV1234K", amount="50000", moved_on="10-10-2026")
    assert D(form["rows"][0]["tax"]) == 0
    form = add(api, form, id=form["rows"][0]["id"], amount="80000")
    assert D(form["rows"][0]["tax"]) == 800
    form = ok(api.patch(f"{URL}/{form['id']}", {"data": {"how": "KIND"}}, format="json"))
    form = add(api, form, id=form["rows"][0]["id"], in_cash="20000", in_exchange="80000", paid_tax="500", paid_bsr="0510308", paid_date="09-10-2026", paid_serial="00012")
    assert D(form["rows"][0]["amount"]) == 100000 and any("500" in e and "1,000" in e for e in errors(form))
    assert errors(add(api, form, id=form["rows"][0]["id"], paid_tax="1000")) == []


def test_a_seller_abroad_has_a_typed_rate(api, firm):
    seller = {"name": "Neel Abroad", "pan": "ABCPN1234K", "phone": "0044123", "email": "neel@example.com", "address": "London", "country": "44"}
    form = start(api, person(firm), "PROPERTY_NR", data={**HOUSE, "value": "8000000", "stamp": "8000000"})
    form = add(api, form, **seller, amount="8000000", gain="LONG")
    assert any("Type the rate" in e for e in errors(form)) and D(form["rows"][0]["tax"]) == 0
    form = add(api, form, id=form["rows"][0]["id"], basis="A", typed_rate="12.5", surcharge="100000", cess="44000")
    assert D(form["rows"][0]["tax"]) == 1000000 and D(form["totals"]["tax"]) == 1144000 and errors(form) == []
    form = add(api, form, id=form["rows"][0]["id"], phone="")
    assert any("phone" in e for e in errors(form))


def test_nothing_is_guessed_for_a_year_without_rates(api, firm):
    form = add(api, sale(api, person(firm), when="10-10-2023"), **SELLER)
    assert any("Rates for this year are not loaded" in e for e in errors(form))


# ---------------------------------------------------------------- late

def test_interest_and_fee_of_a_late_form(api, firm):
    form = add(api, sale(api, person(firm), when="10-07-2026"), **SELLER)   # last day 30-08-2026
    t = form["totals"]
    assert form["due"] == "2026-08-30" and t["days_late"] == 46 and D(t["fee"]) == 9200 and D(t["late_deduction"]) == 0
    assert D(t["late_payment"]) == D(65000) * D("1.5") * 4 / 100 and D(t["total"]) == D(65000) + D(t["interest"]) + 9200
    form = ok(api.patch(f"{URL}/{form['id']}", {"pay_on": "30-08-2026"}, format="json"))
    assert D(form["totals"]["interest"]) == 0 and D(form["totals"]["fee"]) == 0


# ---------------------------------------------------------------- filing

def test_filing_locks_the_form_everywhere(api, boss, firm):
    form = add(api, sale(api, person(firm)), **SELLER)
    refused(api.post(f"{URL}/{form['id']}/filed", {"ack_no": "1"}, format="json"), "right", code=403)
    refused(boss.post(f"{URL}/{form['id']}/filed", {"filed_on": "15-10-2026"}, format="json"), "acknowledgement number")
    refused(boss.post(f"{URL}/{form['id']}/filed", {"filed_on": "16-10-2026", "ack_no": "1"}, format="json"), "not come yet")
    doubts = refused(boss.post(f"{URL}/{form['id']}/filed", {"filed_on": "15-10-2026", "ack_no": "1", "tax": "60000"}, format="json"), "does not fit", code=409)["doubts"]
    assert len(doubts) == 1 and "60,000" in doubts[0]
    done = filed(boss, form)
    assert done["status"] == "FILED" and done["paid"]["serial_no"] == "00123" and not done["can"]["CHANGE"] and [f["kind"] for f in done["files"]] == ["REPORT"]
    for r in (api.patch(f"{URL}/{form['id']}", {"data": {"value": "1"}}, format="json"), api.delete(f"{URL}/{form['id']}"), api.post(f"{URL}/{form['id']}/rows", SELLER, format="json"),
              api.delete(f"{URL}/{form['id']}/rows/{form['rows'][0]['id']}"), api.put(f"{URL}/{form['id']}/buyers", {"share": "50"}, format="json")):
        refused(r, "cannot be changed", code=409)
    for around in (lambda: PanFormRow.objects.filter(form=form["id"]).update(tax=1), lambda: PanForm.objects.filter(pk=form["id"]).update(share=50), lambda: PanForm.objects.filter(pk=form["id"]).update(locked=False)):
        with pytest.raises(DatabaseError), transaction.atomic():
            around()


def test_a_wrong_number_is_corrected_and_the_form_is_not(api, boss, firm):
    form = filed(boss, add(api, sale(api, person(firm)), **SELLER))
    got = ok(boss.post(f"{URL}/{form['id']}/receipt", {"ack_no": "999", "bsr": "0510309"}, format="json"))
    assert got["ack_no"] == "999" and got["paid"]["bsr"] == "0510309" and got["paid"]["tax"] == form["paid"]["tax"]
    refused(boss.post(f"{URL}/{form['id']}/receipt", {"ack_no": "999", "bsr": "12"}, format="json"), "7 digits")


def test_marked_by_mistake(api, boss, firm):
    form = filed(boss, add(api, sale(api, person(firm)), **SELLER))
    refused(boss.post(f"{URL}/{form['id']}/not-filed", {}, format="json"), "Write down why")
    new = ok(api.get(f"{URL}/{ok(boss.post(f'{URL}/{form["id"]}/not-filed', {'reason': 'The bank refused the payment'}, format='json'), 201)['id']}"))
    old = ok(api.get(f"{URL}/{form['id']}"))
    assert (old["status"], old["remarks"], new["status"], D(new["totals"]["tax"])) == ("NOT_FILED", "The bank refused the payment", "DRAFT", 65000)
    assert AuditLog.objects.filter(action="not_filed", record_id=str(form["id"])).exists()


# ---------------------------------------------------------------- the worksheet

def test_the_worksheet_copies_plain_figures_and_hides_pans(api, firm):
    form = add(api, sale(api, person(firm)), **SELLER)
    got = ok(api.get(f"{URL}/{form['id']}/worksheet"))
    lines = {(s["title"], x["label"]): x for s in got["sections"] for x in s["lines"]}
    assert lines["To begin with", "Deductee type"]["value"] == "Non-Corporate Deductee" and lines["To begin with", "Month of deduction"]["value"] == "October 2026"
    assert lines["Tax to be paid", "Total"]["copy"] == "65000" and lines["The property", "Date of agreement"]["copy"] == "01-09-2026"
    pan = lines["Seller", "PAN"]
    assert pan["copy"] == "" and pan["value"].endswith("234K") and "ABCPS" not in str(got) and got["portal"]["url"].startswith("https://")
    assert ok(api.post("/api/tds/reveal", pan["secret"], format="json"))["number"] == "ABCPS1234K"
    assert ok(api.post("/api/tds/reveal", lines["Who pays", "PAN"]["secret"], format="json"))["number"] == "ABCPB1234L"
    assert AuditLog.objects.filter(action="revealed").count() == 2


@pytest.mark.parametrize("ending, begins", [("pdf", b"%PDF"), ("xlsx", b"PK"), ("docx", b"PK")])
def test_the_worksheet_as_a_file(api, firm, ending, begins):
    form = add(api, sale(api, person(firm)), **SELLER)
    got = api.get(f"{URL}/{form['id']}/worksheet?as={ending}")
    assert got.status_code == 200 and got.content.startswith(begins)


# ---------------------------------------------------------------- Form 132

def _pdf(*lines) -> bytes:
    from apps.core import paper_pdf
    from apps.gst.paper import TEXT, Paper, Table
    t = Table("Certificate", [("What", TEXT)])
    for x in lines:
        t.add(x)
    return paper_pdf.pdf(Paper("Form 132", [], [t]))


def _up(api, form, who, raw):
    from django.core.files.uploadedfile import SimpleUploadedFile
    return api.post(f"{URL}/{form['id']}/certificates/{who}", {"file": SimpleUploadedFile("132.pdf", raw, "application/pdf")}, format="multipart")


def test_the_certificate_is_tracked_to_the_payee(api, boss, firm):
    form = add(api, sale(api, person(firm)), **SELLER)
    who = form["rows"][0]["deductee"]
    refused(api.post(f"{URL}/{form['id']}/certificates/{who}", {"state": "REQUESTED"}, format="json"), "filed first", code=409)
    form = filed(boss, form)
    assert (form["certificates"][0]["state"], form["certificate_due"]) == ("NEEDED", "2026-12-15")
    assert ok(api.post(f"{URL}/{form['id']}/certificates/{who}", {"state": "REQUESTED"}, format="json"))["certificates"][0]["state"] == "REQUESTED"
    refused(_up(api, form, who, _pdf("PAN of deductor ABCPB1234L", "PAN of deductee ABCPX1234K")), "Kiran Seller", code=409)
    refused(_up(api, form, who, _pdf("PAN of deductee ABCPS1234K")), "Anil Buyer", code=409)
    assert ok(_up(api, form, who, _pdf("PAN of deductor ABCPB1234L", "PAN of deductee ABCPS1234K")))["certificates"][0]["state"] == "DOWNLOADED"
    refused(api.post(f"{URL}/{form['id']}/certificates/{who}", {"given": "by e-mail", "on": "15-10-2026"}, format="json"), "right", code=403)
    done = ok(boss.post(f"{URL}/{form['id']}/certificates/{who}", {"given": "by e-mail", "on": "15-10-2026"}, format="json"))["certificates"][0]
    assert (done["state"], done["given"]) == ("SENT", "by e-mail") and TdsCertificate.objects.get(pan_form=form["id"]).sendings.count() == 1
    assert ok(boss.get(f"{URL}?show=certificates"))["total"] == 0


# ---------------------------------------------------------------- the list, and who sees what

def test_the_list_of_the_firm(api, boss, firm):
    one, two = person(firm), person(firm, "Bina Buyer", "ABCPC1234M")
    late = add(api, sale(api, one, when="10-07-2026"), **SELLER)
    done = filed(boss, add(api, sale(api, two), **SELLER))
    got = ok(api.get(URL))
    assert got["total"] == 2 and {(x["client_name"], x["late"], x["to_give"]) for x in got["forms"]} == {("Anil Buyer", True, 0), ("Bina Buyer", False, 1)}
    assert [x["id"] for x in ok(api.get(f"{URL}?show=overdue"))["forms"]] == [late["id"]] and [x["id"] for x in ok(api.get(f"{URL}?show=certificates"))["forms"]] == [done["id"]]
    assert ok(api.get(f"{URL}?search=bina"))["total"] == 1 and ok(api.get(f"{URL}?search=kiran"))["total"] == 2 and ok(api.get(f"{URL}?purpose=RENT"))["total"] == 0


def test_another_firm_sees_nothing(api, firm, django_user_model):
    from apps.core.models import Firm
    form = add(api, sale(api, person(firm)), **SELLER)
    other = Firm.objects.create(name="Another firm")
    theirs = api_of(django_user_model.objects.create_user("elsewhere", password="x", firm=other, role="partner"))
    assert ok(theirs.get(URL))["total"] == 0
    for r in (theirs.get(f"{URL}/{form['id']}"), theirs.get(f"{URL}/{form['id']}/worksheet"), theirs.patch(f"{URL}/{form['id']}", {}, format="json"), theirs.post(f"{URL}/{form['id']}/rows", SELLER, format="json"),
              theirs.post("/api/tds/reveal", {"what": "payer", "id": form["id"]}, format="json")):
        assert r.status_code == 404


def test_trying_saves_nothing(api, firm):
    form = sale(api, person(firm))
    got = ok(api.post(f"{URL}/{form['id']}/rows", {**SELLER, "try": 1}, format="json"))
    assert D(got["tax"]) == 65000 and not PanFormRow.objects.exists() and not AuditLog.objects.filter(new_value__contains="Kiran").exists()


def test_a_payee_of_a_filed_form_stays(api, boss, firm):
    form = filed(boss, add(api, sale(api, person(firm)), **SELLER))
    refused(api.delete(f"/api/tds/payees/{form['rows'][0]['deductee']}"), "filed", code=409)
    draft = add(api, sale(api, person(firm, "Other", "ABCPD1234M")), **SELLER)
    refused(api.delete(f"/api/tds/payees/{draft['rows'][0]['deductee']}"), "form by PAN", code=409)
    assert api.delete(f"{URL}/{draft['id']}").status_code == 204 and api.delete(f"/api/tds/payees/{draft['rows'][0]['deductee']}").status_code == 204


# ---------------------------------------------------------------- TCS

def test_tcs_of_the_brief(api, firm):
    tan = tan_of(company(firm))
    ret = ok(api.post(f"/api/tds/tans/{tan.pk}/open", {"purpose": "TCS", "fy": "2026-27", "quarter": 2}, format="json"))["id"]
    row = lambda name, pan, code, amount, **more: {"name": name, "pan": pan, "code": code, "amount": amount, "paid_on": "10-08-2026", **more}
    ok(api.post(f"/api/tds/returns/{ret}/deductions", {"rows": [row("Car Buyer", "ABCPA1234K", "1075", "1200000", received="1200000", resident="Y", pe="N"), row("Trip Taker", "ABCPT1234Q", "1087", "1500000", received="1500000")]}, format="json"), 201)
    head, table = ok(api.get(f"/api/tds/returns/{ret}")), ok(api.get(f"/api/tds/returns/{ret}/deductions"))
    values = [r["values"] for r in table["block"]["rows"]]
    assert [D(v["tax"]) for v in values] == [12000, 100000] and (head["form"], head["certificate"]) == ("143", "133")
    assert {"received", "resident", "pe", "reason", "code"} <= {c["name"] for c in table["block"]["columns"]} and values[0]["resident"] == "Y"
    assert (head["words"]["deductor"], head["words"]["deductee"], table["block"]["title"]) == ("Collector", "Collectee", "Collections")


def test_money_sent_abroad_from_an_education_loan(api, firm):
    """No TCS: the rate 0 is typed with its reason. Without a reason it is refused, and an official reason letter does the same."""
    tan = tan_of(company(firm))
    ret = ok(api.post(f"/api/tds/tans/{tan.pk}/open", {"purpose": "TCS", "fy": "2026-27", "quarter": 2}, format="json"))["id"]
    row = lambda **more: {"rows": [{"name": "Student Parent", "pan": "ABCPS1234K", "code": "1086", "amount": "1500000", "paid_on": "10-08-2026", **more}]}
    assert api.post(f"/api/tds/returns/{ret}/deductions", row(rate="0"), format="json").status_code == 400
    ok(api.post(f"/api/tds/returns/{ret}/deductions", row(rate="0", reason="OT", note="Paid from an education loan of a bank"), format="json"), 201)
    ok(api.post(f"/api/tds/returns/{ret}/deductions", row(reason="K"), format="json"), 201)
    values = [r["values"] for r in ok(api.get(f"/api/tds/returns/{ret}/deductions"))["block"]["rows"]]
    assert [D(v["tax"]) for v in values] == [0, 0] and [v["reason"] for v in values] == ["OT", "K"]


def test_a_new_payee_starts_with_the_day_and_the_share_that_is_left(api, firm):
    form = sale(api, person(firm))
    assert form["fresh"] == {"paid_on": "2026-10-10", "deducted_on": "2026-10-10", "share": "100"}
    form = add(api, form, **SELLER, share="60")
    assert form["fresh"]["share"] == "40" and form["rows"][0]["values"]["share"] == "60"


@pytest.mark.parametrize("fy, form, certificate", [("2025-26", "27EQ", "27D"), ("2026-27", "143", "133")])
def test_the_forms_of_tcs(api, firm, fy, form, certificate):
    tan = tan_of(company(firm))
    head = ok(api.get(f"/api/tds/returns/{ok(api.post(f'/api/tds/tans/{tan.pk}/open', {'purpose': 'TCS', 'fy': fy, 'quarter': 1}, format='json'))['id']}"))
    assert (head["form"], head["certificate"]) == (form, certificate)
