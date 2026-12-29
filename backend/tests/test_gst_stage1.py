"""GST Stage 1G, by its acceptance checks (a) to (m), with the rules they rest on."""
import datetime as dt
import re
from decimal import Decimal as D

import pytest
from django.contrib.contenttypes.models import ContentType  # noqa: F401  (loads the apps before the models below)

from apps.core.exceptions import BusinessRuleError
from apps.gst import entries, figures, forms, grid, history, hsn, masters, registrations, rules, screens, setoff, settings as ways, sums
from apps.gst.models import GstCell, GstCustomer, GstFigure, GstInvoice, GstPayment, GstReturn, GstTurnover, SENT
from apps.gst.periods import MONTH, QUARTER, Period, financial_year, year_start

from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, make_reg, number_for  # noqa: F401

pytestmark = pytest.mark.django_db
MAHARASHTRA = number_for("27", "AAACI1681G")
HEADS = ("igst", "cgst", "sgst", "cess")


@pytest.fixture
def chief(reviewer):
    return api_of(reviewer)


@pytest.fixture
def book(client_meera):
    """The three masters."""
    goods = masters.save(client_meera, "items", {"description": "Steel rack", "hsn_code": "940320", "uqc": "NOS", "gst_rate": "18"})[0]
    advice = masters.save(client_meera, "items", {"description": "Design advice", "is_service": True, "hsn_code": "998391", "gst_rate": "18"})[0]
    masters.save(client_meera, "customers", {"name": "Infosys Ltd", "gstin": CUSTOMER, "city": "Bengaluru"})
    masters.save(client_meera, "customers", {"name": "Raj Traders", "gstin": MAHARASHTRA, "city": "Pune"})
    return {"goods": goods, "advice": advice}


def opened(reg, form="GSTR1", day=DAY(2025, 10, 1)):
    return registrations.open_return(reg, form, day)


def add(api, ret, key, grid_key=None, expect=201, month="", **values):
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/{key}{'?month=' + month if month else ''}", {"grid": grid_key or key, "values": values}, format="json")
    assert r.status_code == expect, r.data
    return r.data


def lines(data, block=0):
    return [r["values"] for r in data["blocks"][block]["rows"]]


def type_in(api, ret, key, expect=200, **figures_):
    """OUT: type_in(api, ret, "OUT", **{"3.1(a).value": 100})"""
    for name, value in figures_.items():
        r = api.post(f"/api/gst/returns/{ret.id}/forms/{key}", {"key": name, "value": value}, format="json")
        assert r.status_code == expect, r.data
    return r.data


def filed(ret, day=None, arn="AA2910250000011"):
    return screens.record_filed(ret, day or ret.period_end + dt.timedelta(days=5), arn)


def cells(form_json, key):
    """{column: cell}, amounts with two places."""
    found = next(r for b in form_json["blocks"] for r in b["rows"] if r["key"] == key)["cells"]
    return {c: {**x, "value": x["value"] if x["value"] is None else f"{D(x['value']):.2f}"} for c, x in found.items()}


# ---------------------------------------------------------------- the masters

def test_masters_check_the_gstin_and_derive_the_state(client_meera, api, book):
    url = f"/api/clients/{client_meera.id}/gst/masters/"
    r = api.post(url + "customers", {"name": "Wrong", "gstin": CUSTOMER[:-1] + ("A" if CUSTOMER[-1] != "A" else "B")}, format="json")
    assert r.status_code == 400 and "last character" in r.data["detail"]
    r = api.post(url + "suppliers", {"name": "Raj Traders", "gstin": MAHARASHTRA.lower()}, format="json")
    assert r.status_code == 201 and (r.data["gstin"], r.data["state_code"]) == (MAHARASHTRA, "27")
    assert "is in the master already" in api.post(url + "customers", {"name": "Again", "gstin": CUSTOMER}, format="json").data["detail"]
    r = api.post(url + "items", {"description": "Nails", "hsn_code": "7317", "gst_rate": "18"}, format="json")
    assert r.status_code == 400 and "Unit of measurement is needed for goods" in r.data["detail"]
    r = api.post(url + "items", {"description": "Audit", "is_service": True, "hsn_code": "998221", "uqc": "NOS", "gst_rate": "18"}, format="json")
    assert r.status_code == 201 and r.data["uqc"] == ""  # a service has none
    assert [e["name"] for e in api.get(url + "customers").data["entries"]] == ["Infosys Ltd", "Raj Traders"] and api.get(url + "items").data["lists"]["units"]


def test_goods_in_use_stay_in_the_master(make_reg, api, book, client_meera):
    ret = opened(make_reg())
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=2, taxable_value=1000)
    url = f"/api/clients/{client_meera.id}/gst/masters/items/"
    assert "used in 1 line" in api.delete(f"{url}{book['goods'].id}").data["detail"] and api.delete(f"{url}{book['advice'].id}").status_code == 204


# ---------------------------------------------------------------- a, b, c: an invoice row

def test_a_the_customer_brings_gstin_state_and_the_split(make_reg, api, book):
    ret = opened(make_reg("29"))
    held = add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=2, taxable_value=1000)
    here = lines(held)[0]
    assert (here["counterparty_name"], here["place_of_supply"], here["gst_rate"]) == ("Infosys Ltd", "29", "18.000")
    assert [here[h] for h in HEADS] == ["0.00", "90.00", "90.00", "0.00"] and here["invoice_value"] == "1180.00"
    away = lines(add(api, ret, "B2B", doc_no="A2", counterparty_gstin=MAHARASHTRA, doc_date="2025-10-03", gst_rate=18, taxable_value=1000))[1]
    assert away["place_of_supply"] == "27" and [away[h] for h in HEADS] == ["180.00", "0.00", "0.00", "0.00"]
    assert [c["value"] for c in held["lists"]["customers"]] == [CUSTOMER, MAHARASHTRA] and held["lists"]["customers"][1]["state"] == "27"
    assert "igst" not in held["blocks"][0]["rows"][0]["editable"] and "cgst" in held["blocks"][0]["rows"][0]["editable"]


def test_b_igst_within_the_state_is_declared_not_guessed(make_reg, api, book):
    ret = opened(make_reg("29"))
    row = add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)["blocks"][0]["rows"][0]
    r = api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row['row_id']}/1", {"grid": "B2B", "values": {"igst_same_state": True}}, format="json")
    now = lines(r.data)[0]
    assert [now[h] for h in HEADS] == ["180.00", "0.00", "0.00", "0.00"] and now["igst_same_state"] is True and GstInvoice.objects.get().igst_same_state
    r = api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row['row_id']}/1", {"grid": "B2B", "values": {"igst_same_state": False}}, format="json")
    assert [lines(r.data)[0][h] for h in HEADS] == ["0.00", "90.00", "90.00", "0.00"]
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/B2B", {"grid": "B2B", "values": {"doc_no": "A9", "counterparty_gstin": CUSTOMER, "doc_date": "2025-10-03", "gst_rate": 18, "taxable_value": 1000, "igst": 180}}, format="json")
    assert r.status_code == 400 and "declare it in the row" in r.data["detail"]  # typing IGST is no declaration


def test_c_a_repeated_invoice_number_fills_the_rest(make_reg, api, book):
    ret = opened(make_reg("29"))
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", ecom_gstin="", gst_rate=18, taxable_value=1000)
    known = api.get(f"/api/gst/returns/{ret.id}/schedules/B2B/known?doc_no=a1").data
    of_line = {c.name for c in forms.schedule("GSTR1", "B2B").grids[0].columns if c.of_line}
    assert of_line == {"item_id", "quantity", "gst_rate", "taxable_value", *HEADS}
    assert known["found"] and not of_line & set(known["values"]) and known["values"]["counterparty_name"] == "Infosys Ltd" and str(known["values"]["doc_date"]) == "2025-10-03"
    held = add(api, ret, "B2B", doc_no="A1", gst_rate=5, taxable_value=200)
    one, other = lines(held)
    assert GstInvoice.objects.count() == 1 and {k: v for k, v in one.items() if k not in of_line} == {k: v for k, v in other.items() if k not in of_line}
    assert (other["gst_rate"], other["cgst"], other["invoice_value"]) == ("5.000", "5.00", "1390.00")  # 1180 + 210
    assert "doc_date" in held["blocks"][0]["rows"][0]["editable"] and "doc_date" not in held["blocks"][0]["rows"][1]["editable"]
    assert held["blocks"][0]["total"]["taxable_value"] == "1200.00" and held["blocks"][0]["total"]["invoice_value"] == "1390.00"
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/B2B", {"grid": "B2B", "values": {"doc_no": "A1", "doc_date": "2025-10-09", "gst_rate": 12, "taxable_value": 1}}, format="json")
    assert r.status_code == 400 and "is in this return already" in r.data["detail"]
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/B2B", {"grid": "B2B", "values": {"doc_no": "A1", "gst_rate": 5, "taxable_value": 1}}, format="json")
    assert "has a line at 5% already" in r.data["detail"]
    assert "with the same Invoice No." in held["notes"][0]


def test_a_line_and_its_invoice_can_be_deleted(make_reg, api):
    ret = opened(make_reg("29"))
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    held = add(api, ret, "B2B", doc_no="A1", gst_rate=5, taxable_value=200)
    url = f"/api/gst/returns/{ret.id}/schedules/B2B/{held['blocks'][0]['rows'][0]['row_id']}/"
    left = api.delete(url + "1?grid=B2B").data
    assert [x["gst_rate"] for x in lines(left)] == ["5.000"] and lines(left)[0]["invoice_value"] == "210.00"
    assert lines(api.delete(url + "1?grid=B2B").data) == [] and not GstInvoice.objects.exists()


def test_a_sent_row_keeps_its_key_in_the_grid(make_reg, api):
    ret = opened(make_reg("29"))
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    row = GstInvoice.objects.get()
    row.portal_state = SENT
    row.save(by_portal=True)
    line = api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data["blocks"][0]["rows"][0]
    assert line["shade"] == "yellow" and not {"doc_no", "counterparty_gstin", "doc_date"} & set(line["editable"]) and "taxable_value" in line["editable"]
    url = f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1"
    assert api.patch(url, {"grid": "B2B", "values": {"doc_no": "A2"}}, format="json").status_code == 400
    r = api.patch(url, {"grid": "B2B", "values": {"taxable_value": 900}}, format="json")
    assert r.data["blocks"][0]["rows"][0]["state"] == "SENT_THEN_EDITED"
    r = api.delete(url + "?grid=B2B")  # what the portal has is only marked
    assert r.data["blocks"][0]["rows"][0]["can_keep"] and api.post(url, {"grid": "B2B"}, format="json").data["blocks"][0]["rows"][0]["can_delete"]


# ---------------------------------------------------------------- d: the limit of B2C Large

def test_d_label_and_limit_come_from_the_table(make_reg, api):
    reg = make_reg("29")
    for day, label, below in ((DAY(2024, 5, 1), "B2CL - sales to inter-state Consumers (> Rs. 2.5 lakhs)", 250000), (DAY(2025, 5, 1), "B2CL - sales to inter-state Consumers (> Rs. 1 lakh)", 100000)):
        ret = opened(reg, day=day)
        assert forms.label("GSTR1", "B2CL", ret.period) == label == next(s for f in screens.screen(reg, day)["forms"] if f["form"] == "GSTR1" for s in f["schedules"] if s["key"] == "B2CL")["label"]
        date = day.replace(day=5).isoformat()
        r = add(api, ret, "B2CL", expect=400, doc_no="C1", doc_date=date, place_of_supply="27", gst_rate=0, taxable_value=below)
        assert "Add it to B2C (others)" in r["detail"] and rules.rupees(below) in r["detail"]
        assert lines(add(api, ret, "B2CL", doc_no="C1", doc_date=date, place_of_supply="27", gst_rate=0, taxable_value=below + 1))[0]["invoice_value"] == f"{below + 1}.00"
    assert forms.label("GSTR1", "B2CL", Period.containing(QUARTER, DAY(2024, 8, 1))).endswith("(> Rs. 2.5 lakhs; from 01-08-2024 > Rs. 1 lakh)")
    assert "within the state" in add(api, ret, "B2CL", expect=400, doc_no="C2", doc_date=date, place_of_supply="29", gst_rate=18, taxable_value=900000)["detail"]


# ---------------------------------------------------------------- the other tables of GSTR-1

def test_consumers_are_added_up_by_state_and_rate(make_reg, api):
    ret = opened(make_reg("29"))
    add(api, ret, "B2C", place_of_supply="29", gst_rate=18, taxable_value=5000)
    held = add(api, ret, "B2C", place_of_supply="27", gst_rate=18, taxable_value=1000)
    assert [x["cgst"] for x in lines(held)] == ["0.00", "450.00"] and [x["igst"] for x in lines(held)] == ["180.00", "0.00"]
    assert "at 18% is in this table already" in add(api, ret, "B2C", expect=400, place_of_supply="27", gst_rate=18, taxable_value=1)["detail"]
    operator = number_for("29", "AAACF1234C")
    assert "whose platform" in add(api, ret, "B2C", "B2CE", expect=400, place_of_supply="27", gst_rate=18, taxable_value=1)["detail"]
    held = add(api, ret, "B2C", "B2CE", place_of_supply="27", gst_rate=18, taxable_value=700, ecom_gstin=operator)
    assert len(lines(held)) == 2 and lines(held, 1)[0]["ecom_gstin"] == operator and [b["title"] for b in held["blocks"]] == ["Excluding through e-Com operator", "Sale through e-Commerce operator"]


def test_exempt_supplies_are_a_matrix(make_reg, api):
    ret = opened(make_reg("29"))
    held = api.get(f"/api/gst/returns/{ret.id}/schedules/NIL").data
    assert [x["supply_kind"] for x in lines(held)] == ["INTRB2B", "INTRAB2B", "INTRB2C", "INTRAB2C"] and [c["label"] for c in held["blocks"][0]["columns"]] == ["Supplies", "Nil Rated", "Non-GST", "Other Exempted"]
    held = add(api, ret, "NIL", supply_kind="INTRAB2C", nil_rated=100, non_gst=20, exempted=3)
    held = add(api, ret, "NIL", supply_kind="INTRAB2C", exempted=4)
    assert (lines(held)[3]["nil_rated"], lines(held)[3]["exempted"], len(lines(held))) == ("100.00", "4.00", 4)
    outward = sums.outward([ret])
    assert outward["3.1(c)"]["value"] == 104 and outward["3.1(e)"]["value"] == 20


def test_notes_and_exports(make_reg, api):
    ret = opened(make_reg("29"))
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    held = add(api, ret, "CDNR", doc_no="CN1", counterparty_gstin=CUSTOMER, doc_date="2025-10-08", note_type="C", gst_rate=18, taxable_value=300)
    held = add(api, ret, "CDNR", doc_no="DN1", counterparty_gstin=CUSTOMER, doc_date="2025-10-08", note_type="D", gst_rate=18, taxable_value=100)
    assert held["blocks"][0]["total"]["taxable_value"] == "-200.00"  # credit notes count with a minus
    add(api, ret, "EXP", doc_no="E1", doc_date="2025-10-09", export_type="WPAY", gst_rate=18, taxable_value=2000)
    free = add(api, ret, "EXP", doc_no="E2", doc_date="2025-10-09", export_type="WOPAY", gst_rate=18, taxable_value=500)
    assert lines(free)[1]["igst"] == "0.00" and "igst" not in free["blocks"][0]["rows"][1]["editable"]
    add(api, ret, "SEZ", doc_no="S1", counterparty_gstin=MAHARASHTRA, doc_date="2025-10-09", supply_type="SEWOP", gst_rate=18, taxable_value=400)
    add(api, ret, "CDNUR", doc_no="CN2", doc_date="2025-10-10", note_type="C", note_on="EXPWP", gst_rate=18, taxable_value=1000)
    out = sums.outward([ret])
    assert (out["3.1(a)"]["value"], out["3.1(a)"]["cgst"]) == (800, 72) and (out["3.1(b)"]["value"], out["3.1(b)"]["igst"]) == (1900, 180)  # 2000 + 500 + 400 - 1000
    assert lines(api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data)[0]["doc_no"] == "A1" and len(lines(api.get(f"/api/gst/returns/{ret.id}/schedules/SEZ").data)) == 1


def test_advances_and_documents(make_reg, api):
    ret = opened(make_reg("29"))
    add(api, ret, "ADV", "ADVR", place_of_supply="29", gst_rate=18, taxable_value=1000)
    held = add(api, ret, "ADV", "ADVA", place_of_supply="29", gst_rate=18, taxable_value=400)
    assert [len(lines(held, i)) for i in (0, 1)] == [1, 1] and sums.outward([ret])["3.1(a)"]["value"] == 600 and sums.turnover([ret]) is None
    held = add(api, ret, "DOC", nature="1", from_no="A1", to_no="A40", total=40, cancelled=2)
    assert lines(held)[0]["net"] == 38 and "not more than the total" in add(api, ret, "DOC", expect=400, nature="5", from_no="C1", to_no="C2", total=2, cancelled=3)["detail"]
    held = add(api, ret, "DOC", "CHALLAN", nature="9", from_no="D1", to_no="D5", total=5)
    assert len(lines(held, 1)) == 1 and "Choose from the list" in add(api, ret, "DOC", "CHALLAN", expect=400, nature="1", from_no="X", to_no="X", total=1)["detail"]


def test_amendment_columns_are_hidden_until_needed(make_reg, api):
    ret = opened(make_reg("29"))
    names = lambda: [c["name"] for c in api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data["blocks"][0]["columns"]]  # noqa: E731
    assert "original_no" not in names()
    assert api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": grid.all_keys("GSTR1")}, format="json").data == {"notes": []}
    assert names()[-2:] == ["original_no", "original_date"]
    assert "enter both" in add(api, ret, "B2B", expect=400, doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", original_no="X")["detail"]  # the amendments themselves: test_gst_stage4.py


def test_select_none_keeps_what_has_rows_and_the_next_return_starts_the_same(make_reg, api):
    reg = make_reg("29")
    ret = opened(reg)
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    r = api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": []}, format="json")
    assert "Kept, because there are rows in it: B2B" in r.data["notes"][0]
    ret.refresh_from_db()
    assert grid.chosen(ret) == ["B2B"] and opened(reg, day=DAY(2025, 11, 1)).schedules == ["B2B"]
    form = next(f for f in screens.screen(reg, DAY(2025, 12, 1))["forms"] if f["form"] == "GSTR1")
    assert form["return"] is None and [s["key"] for s in form["schedules"] if s["shown"]] == ["B2B"] and not GstReturn.objects.filter(period_start=DAY(2025, 12, 1)).exists()  # looking makes nothing


# ---------------------------------------------------------------- e: HSN

def test_e_digits_by_turnover(make_reg, api, client_meera, book):
    reg = make_reg("29")
    ret = opened(reg)
    row = dict(uqc="NOS", quantity=1, taxable_value=100, gst_rate=18, cgst=9, sgst=9)
    GstTurnover.objects.create(registration=reg, financial_year="2024-25", measure="AGGREGATE", amount=D("50000001"))
    r = add(api, ret, "HSN", expect=400, hsn_code="9403", **row)
    assert "at least 6 digits" in r["detail"] and "Rs 5,00,00,000" in r["detail"]
    add(api, ret, "HSN", hsn_code="940320", **row)
    today = dt.date.today()
    GstTurnover.objects.get_or_create(registration=reg, financial_year=financial_year(year_start(today) - dt.timedelta(days=1)), measure="AGGREGATE", defaults={"amount": D("50000001")})
    short = masters.save(client_meera, "items", {"description": "Chair", "hsn_code": "9401", "uqc": "NOS", "gst_rate": "18"})
    assert "it needs 6 digits" in short[1][0]
    r = add(api, ret, "B2B", expect=400, doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=short[0].id, quantity=1, taxable_value=1000)
    assert "a sale to a registered customer needs 6" in r["detail"]
    GstTurnover.objects.update(amount=D("50000000"))
    add(api, ret, "HSN", hsn_code="9403", **row)
    assert "at least 4 digits" in add(api, ret, "HSN", expect=400, hsn_code="94", **row)["detail"]
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=short[0].id, quantity=1, taxable_value=1000)


def test_hsn_adds_up_from_the_invoices(make_reg, api, book):
    ret = opened(make_reg("29"))
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=5, taxable_value=1000)
    add(api, ret, "B2B", doc_no="A2", counterparty_gstin=MAHARASHTRA, doc_date="2025-10-03", item_id=book["goods"].id, quantity=3, taxable_value=600)
    add(api, ret, "CDNR", doc_no="C1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=1, taxable_value=200)
    add(api, ret, "B2B", doc_no="A3", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["advice"].id, taxable_value=50)
    add(api, ret, "B2C", place_of_supply="29", gst_rate=5, taxable_value=400)
    page = api.get(f"/api/gst/returns/{ret.id}/schedules/HSN").data
    held = page["summary"]
    assert [(x["hsn_code"], x["uqc"], x["quantity"], x["taxable_value"], x["igst"], x["cgst"]) for x in lines(page)] == [("940320", "NOS", "7.000", "1400.00", "108.00", "72.00"), ("998391", "", "0.000", "50.00", "0.00", "4.50")]
    assert held["difference"] == "400.00" and "discards what is entered" in held["portal_text"]
    text = [i["text"] for i in screens.screen(ret.registration, DAY(2025, 10, 1))["issues"]]
    assert any("Rs 400 of the taxable value is missing" in t for t in text) and any("Documents issued" in t for t in text)
    done = add(api, ret, "HSN", "HSN_B2C", hsn_code="1006", uqc="KGS", quantity=9, taxable_value=400, gst_rate=5, cgst=10, sgst=10)
    assert done["summary"]["difference"] == "0.00"
    hint = next(c["hint"] for c in done["blocks"][0]["columns"] if c["name"] == "description")
    assert "discards what is entered" in hint
    service = lines(add(api, ret, "HSN", "HSN_B2C", hsn_code="9983", uqc="KGS", quantity=4, taxable_value=1, gst_rate=18), 1)[-1]
    assert (service["uqc"], service["quantity"]) == ("", "0.000")


# ---------------------------------------------------------------- f: GSTR-3B from GSTR-1

def test_f_only_a_filed_gstr1_fills_gstr3b(make_reg, api, chief):
    reg = make_reg("29")
    sales, summary = opened(reg), opened(reg, "GSTR3B")
    add(api, sales, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    add(api, sales, "B2B", doc_no="A2", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", reverse_charge=True, gst_rate=18, taxable_value=500)
    add(api, sales, "B2C", place_of_supply="27", gst_rate=18, taxable_value=300)
    url = f"/api/gst/returns/{summary.id}/"
    auto = api.get(url + "forms/OUT").data["autofill"]
    assert not auto["available"] and not auto["on"] and "Only a filed GSTR-1" in auto["why"]
    r = api.post(url + "options", {"autofill": True}, format="json")
    assert r.status_code == 400 and r.data["code"] == "not_filed"
    type_in(api, summary, "OUT", **{"3.1(a).value": 5})
    filed(sales)
    held = api.get(url + "forms/OUT").data
    assert held["autofill"]["available"] and not held["autofill"]["on"] and cells(held, "3.1(a)")["value"]["value"] == "5.00"  # nothing flows until it is chosen
    api.post(url + "options", {"autofill": True}, format="json")
    held = api.get(url + "forms/OUT").data
    assert [cells(held, "3.1(a)")[c]["value"] for c in ("value", "igst", "cgst", "sgst")] == ["1800.00", "54.00", "90.00", "90.00"]  # with reverse charge the value only
    states = api.get(url + "schedules/IST").data
    assert [(x["place_of_supply"], x["taxable_value"], x["igst"]) for x in lines(states)] == [("27", "300.00", "54.00")] and states["blocks"][0]["can_add"]  # to be typed in for every period: Stage 7G, E2
    held = type_in(api, summary, "OUT", **{"3.1(a).value": 1900})
    assert cells(held, "3.1(a)")["value"]["typed_over"] and cells(held, "3.1(a)")["value"]["suggested"] == "1800.00"
    assert cells(type_in(api, summary, "OUT", **{"3.1(a).value": ""}), "3.1(a)")["value"]["value"] == "1800.00"
    r = chief.delete(f"/api/gst/returns/{sales.id}/filed", {"reason": "wrong month"}, format="json")
    assert r.status_code == 400 and "takes its figures from this return" in r.data["detail"]
    api.post(url + "options", {"autofill": False}, format="json")
    assert api.delete(f"/api/gst/returns/{sales.id}/filed", {"reason": "x"}, format="json").status_code == 403
    assert chief.delete(f"/api/gst/returns/{sales.id}/filed", {"reason": "wrong month"}, format="json").status_code == 204


def test_gstr1a_is_said_beside_the_auto_fill(make_reg, api):
    """What can be entered in it, and when, is in test_gst_stage4.py."""
    reg = make_reg("29")
    order = [f["form"] for f in screens.screen(reg, DAY(2025, 10, 1))["forms"]]
    assert order == ["GSTR3B", "GSTR1", "GSTR1A", "GSTR2B"]  # GSTR-3B first: brief of 27-12-2026, 6G B3
    summary = opened(reg, "GSTR3B")
    assert "adjust" not in api.get(f"/api/gst/returns/{summary.id}/forms/OUT").data["autofill"]["label"]
    r = api.post(f"/api/gst/registrations/{reg.id}/returns", {"form": "GSTR1A", "day": "2025-10-01"}, format="json")
    assert api.get(f"/api/gst/returns/{summary.id}/forms/OUT").data["autofill"]["label"].endswith("(adjust GSTR-1A details manually)")
    form = next(f for f in screens.screen(reg, DAY(2025, 10, 1))["forms"] if f["form"] == "GSTR1A")
    assert form["label"] == "GSTR-1A Amendments to GSTR-1 of current month" and {s["kind"] for s in form["schedules"]} == {"grid"}
    assert api.delete(f"/api/gst/returns/{r.data['id']}/options").status_code == 204


def test_table_3_1_adds_up_and_the_netting_rule_is_said(make_reg, api):
    ret = opened(make_reg("29"), "GSTR3B")
    held = type_in(api, ret, "OUT", **{"3.1(a).value": 1000, "3.1(a).cgst": 90, "3.1(b).value": 50, "3.1(c).value": 7, "3.1(d).value": 100, "3.1(d).sgst": 9})
    assert [r["label"] for r in held["blocks"][0]["rows"]] == ["Outward taxable supplies - other than below", "Exports/SEZ supply (zero rated)", "Nil Rated / Exempted Supplies", "Non-GST outward supplies", "Supplies through E-commerce operator u/s 9(5)^", "Total",
                                                              "Inward supplies with reverse charge"]
    assert (cells(held, "total")["value"]["value"], cells(held, "total")["sgst"]["value"]) == ("1057.00", "90.00") and cells(held, "3.1(d)")["cgst"]["value"] == "9.00"  # equal halves follow each other
    assert "Advances adjusted earlier against invoices" in held["blocks"][0]["notes"][0] and held["blocks"][0]["notes"][1].startswith("^ Only where the E-commerce operator pays the tax")
    held = type_in(api, ret, "ITC", **{"4(A)(5).igst": 500, "4(B)(1).igst": 120, "4(D)(1).igst": 30})
    assert cells(held, "4(C)")["igst"]["value"] == "380.00" and cells(held, "reconciled")["igst"]["value"] is None
    assert next(s for f in screens.screen(ret.registration, DAY(2025, 10, 1))["forms"] if f["form"] == "GSTR3B" for s in f["schedules"] if s["key"] == "IST")["label"].endswith("(not taken to return)")


# ---------------------------------------------------------------- g, h: set-off and interest

def test_g_whole_rupees_except_interest(make_reg, api):
    ret = opened(make_reg("29"), "GSTR3B")
    r = type_in(api, ret, "SET", expect=400, **{"6.open.igst": "100.50"})
    assert "Whole rupees only" in r["detail"] and not GstFigure.objects.exists()
    held = type_in(api, ret, "SET", **{"6.interest.igst": "100.50", "6.open.igst": "100"})
    assert cells(held, "6.interest")["igst"]["value"] == "100.50" and "not sent to the portal" in held["blocks"][0]["notes"][0]


def test_h_interest_on_the_cash_part_only(make_reg, api):
    ret = opened(make_reg("29"), "GSTR3B", DAY(2025, 8, 1))
    type_in(api, ret, "OUT", **{"3.1(a).value": 277778, "3.1(a).igst": 50000})
    type_in(api, ret, "ITC", **{"4(A)(5).igst": 40000})
    held = api.get(f"/api/gst/returns/{ret.id}/forms/SET").data
    due = ret.due_date
    assert due == DAY(2025, 9, 20)
    api.post(f"/api/gst/returns/{ret.id}/options", {"pay_on": (due + dt.timedelta(days=73)).isoformat()}, format="json")
    held = api.get(f"/api/gst/returns/{ret.id}/forms/SET").data
    assert (cells(held, "tax")["igst"]["value"], cells(held, "6.use.igst")["igst"]["value"], cells(held, "cash_tax")["igst"]["value"]) == ("50000.00", "40000.00", "10000.00")
    assert cells(held, "6.interest")["igst"]["value"] == "360.00"  # 10,000 x 18% x 73/365, not 1,800 on the whole 50,000
    held = type_in(api, ret, "SET", **{"6.ontime.igst": 4000})
    assert cells(held, "6.interest")["igst"]["value"] == "216.00"  # rule 88B(1): the cash lay in the ledger in time
    api.post(f"/api/gst/returns/{ret.id}/options", {"pay_on": due.isoformat()}, format="json")
    assert cells(api.get(f"/api/gst/returns/{ret.id}/forms/SET").data, "6.interest")["igst"]["value"] == "0.00"


def test_the_order_of_credit():
    d = lambda i=0, c=0, s=0, x=0: {"igst": D(i), "cgst": D(c), "sgst": D(s), "cess": D(x)}  # noqa: E731
    used = setoff.use_credit(d(100, 50, 50), d(300, 80, 10))
    assert used["igst", "igst"] == 100 and used["igst", "sgst"] == 50 and used["igst", "cgst"] == 50 and used["cgst", "cgst"] == 0  # IGST credit goes first, all of it
    used = setoff.use_credit(d(0, 100, 100), d(60, 100, 40))
    assert (used["igst", "sgst"], used["igst", "cgst"], used["sgst", "sgst"], used["cgst", "cgst"]) == (60, 0, 40, 100)  # where the other credit falls short: no cash
    used = setoff.use_credit(d(0, 0, 100), d(0, 500, 0, 900))
    assert sum(used.values()) == 0  # central credit never pays state tax, cess credit nothing else
    used = setoff.use_credit(d(100, 0, 0), d(0, 70, 70))
    assert (used["cgst", "igst"], used["sgst", "igst"]) == (70, 30)


def test_credit_cannot_be_used_twice(make_reg, api):
    ret = opened(make_reg("29"), "GSTR3B")
    type_in(api, ret, "OUT", **{"3.1(a).igst": 100})
    type_in(api, ret, "ITC", **{"4(A)(5).cgst": 60})
    assert cells(api.get(f"/api/gst/returns/{ret.id}/forms/SET").data, "6.use.cgst")["igst"]["value"] == "60.00"
    change = lambda value: api.post(f"/api/gst/returns/{ret.id}/forms/SET", {"change": {"6.use.cgst.igst": value}, "reason": "As on the portal"}, format="json")  # noqa: E731  (since 6G Part C a split is changed with its reason)
    assert "only Rs 60 is there" in change(61).data["detail"]
    held = change(10).data
    assert (cells(held, "after")["igst"]["value"], cells(held, "left")["cgst"]["value"]) == ("90.00", "50.00")


def test_reverse_charge_is_always_cash(make_reg, api):
    ret = opened(make_reg("29"), "GSTR3B")
    type_in(api, ret, "OUT", **{"3.1(d).cgst": 45})
    type_in(api, ret, "ITC", **{"4(A)(3).cgst": 45, "4(A)(3).sgst": 45})
    held = api.get(f"/api/gst/returns/{ret.id}/forms/SET").data
    assert (cells(held, "reverse")["cgst"]["value"], cells(held, "cash_tax")["cgst"]["value"], cells(held, "left")["cgst"]["value"]) == ("45.00", "45.00", "45.00")


def test_a_figure_of_the_portal_is_pink_and_not_typed_over(make_reg, api):
    ret = opened(make_reg("29"), "GSTR3B", DAY(2025, 6, 1))
    entries.pull_cells(ret, {"4(A)(5).igst": D(900)})
    held = cells(api.get(f"/api/gst/returns/{ret.id}/forms/ITC").data, "4(A)(5)")["igst"]
    assert (held["value"], held["shade"], held["editable"], held["can_convert"]) == ("900.00", "pink", False, True)
    assert "Choose 'Change…'" in type_in(api, ret, "ITC", expect=400, **{"4(A)(5).igst": 5})["detail"]
    api.post(f"/api/gst/returns/{ret.id}/cells", {"key": "4(A)(5).igst", "do": "convert"}, format="json")
    held = cells(type_in(api, ret, "ITC", **{"4(A)(5).igst": 850}), "4(A)(5)")["igst"]
    assert (held["value"], held["converted"], held["portal_value"]) == ("850.00", True, "900.00") and GstCell.objects.get().converted_by.username == "prep"


# ---------------------------------------------------------------- i, j: composition

@pytest.fixture
def two(make_reg):
    return make_reg("29"), make_reg("07", type_="COMPOSITION", category="TRADER")


def test_i_two_registrations_two_screens(two, api):
    regular, small = (api.get(f"/api/gst/registrations/{r.id}/screen?on=2025-10-31").data for r in two)
    assert regular["surface"] == "REGULAR" and [f["form"] for f in regular["forms"]] == ["GSTR3B", "GSTR1", "GSTR1A", "GSTR2B"]
    sales = regular["forms"][1]
    assert [s["key"] for s in sales["schedules"]] == ["B2B", "B2CL", "EXP", "SEZ", "B2C", "ECO", "NIL", "CDNR", "CDNUR", "ADV", "HSN", "DOC"]  # ECO: corrected brief of 27-12-2026
    assert {s["key"]: s["ref"] for s in sales["schedules"]}["B2B"] == "4A, 4B, 4C" and [c["key"] for c in sales["choice"]][:3] == ["AMEND_B2B", "AMEND_SEZ", "AMEND_B2CL"]
    assert small["surface"] == "COMPOSITION" and [f["label"] for f in small["forms"]] == [f"Self-assessed tax payment for Quarter-{n}" for n in (1, 2, 3, 4)] and small["opt_out"]["label"].startswith("Opt out of composition scheme")
    ret = opened(two[1], "CMP08")
    held = type_in(api, ret, "CMP", **{"out.TRADER.value": 100000, "out.FOOD.value": 20000, "out.SERVICES.value": 1000, "out.EXEMPT.value": 5, "in.B2B.igst": 18})
    outward = held["blocks"][0]["rows"]  # one table since Stage 7G, H2: the inward rows stand under the outward ones
    assert [(r["label"], r.get("rate")) for r in outward[:4]] == [("Supplier - other than taxable supplies", "0"), ("Manufacturer / Supplier (other than below)", "1"), ("Supplier of food/drink for human use [6(b) of Schedule II]", "5"), ("Suppliers covered u/s 10(2A)", "6")]
    assert [r["label"] for r in outward[5:8]] == ["B2B RC", "URD RC", "Import of Services"]
    due = cells(held, "due")
    assert (due["cgst"]["value"], due["sgst"]["value"], due["igst"]["value"]) == ("1030.00", "1030.00", "18.00")  # half of 1,000 + 1,000 + 60


def test_a_nil_statement_is_its_own_path(two, api):
    ret = opened(two[1], "CMP08", DAY(2025, 7, 1))
    assert api.post(f"/api/gst/returns/{ret.id}/options", {"nil": True}, format="json").status_code == 200
    held = api.get(f"/api/gst/returns/{ret.id}/forms/CMP").data
    assert held["nil"] and len(held["blocks"]) == 1 and "Nothing is typed" in type_in(api, ret, "CMP", expect=400, **{"out.TRADER.value": 5})["detail"]
    assert api.post(f"/api/gst/returns/{ret.id}/filed", {"filed_on": "2025-10-10", "arn": ""}, format="json").status_code == 204
    other = opened(two[1], "CMP08", DAY(2025, 10, 1))
    type_in(api, other, "CMP", **{"out.TRADER.value": 5})
    assert "Clear them first" in api.post(f"/api/gst/returns/{other.id}/options", {"nil": True}, format="json").data["detail"]


def test_interest_on_a_late_statement(two, api):
    ret = opened(two[1], "CMP08", DAY(2025, 7, 1))
    type_in(api, ret, "CMP", **{"out.TRADER.value": 2000000})
    api.post(f"/api/gst/returns/{ret.id}/options", {"pay_on": (ret.due_date + dt.timedelta(days=73)).isoformat()}, format="json")
    held = api.get(f"/api/gst/returns/{ret.id}/forms/CMP").data
    assert (cells(held, "interest")["cgst"]["value"], cells(held, "total")["cgst"]["value"]) == ("360.00", "10360.00")


def test_j_the_cap_on_services_comes_from_last_year(make_reg, api):
    reg = make_reg("29", since=DAY(2024, 4, 1), type_="COMPOSITION", category="TRADER")
    type_in(api, opened(reg, "CMP08", DAY(2024, 5, 1)), "CMP", **{"out.TRADER.value": 6000000})  # last year: 10% is 6,00,000
    ret = opened(reg, "CMP08", DAY(2025, 5, 1))
    type_in(api, ret, "CMP", **{"out.TRADER.value": 900000, "services.value": 600000})
    said = lambda: [i["text"] for i in api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-05-01").data["issues"] if "Services supplied" in i["text"]]  # noqa: E731
    assert said() == []
    type_in(api, opened(reg, "CMP08", DAY(2025, 8, 1)), "CMP", **{"services.value": 1})
    assert len(said()) == 1 and "Rs 6,00,001" in said()[0] and "up to Rs 6,00,000" in said()[0] and "10% of Rs 60,00,000" in said()[0]
    GstFigure.objects.filter(ret__period_start=DAY(2024, 4, 1)).update(value=1000)
    assert "up to Rs 5,00,000" in said()[0]


def test_opting_out_begins_a_regular_span(two, api):
    reg = two[1]
    url = f"/api/gst/registrations/{reg.id}/opt-out"
    assert api.post(url, {"from": "2025-11-10"}, format="json").status_code == 204
    held = api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-10-31&type=QUARTER").data
    assert held["opt_out"]["on"] and str(held["opt_out"]["from"]) == "2025-11-10"
    assert api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-12-01").data["surface"] == "REGULAR"
    ret = opened(reg, "GSTR1", DAY(2025, 12, 1))
    add(api, ret, "B2C", place_of_supply="07", gst_rate=18, taxable_value=5)
    assert "is not empty" in api.delete(url + "?since=2025-10-01").data["detail"]
    entries.take_away(entries.rows(ret)[0])
    assert api.delete(url + "?since=2025-10-01").status_code == 204 and [s.valid_to for s in reg.type_spans.all()] == [None]


def test_an_opting_out_inside_the_quarter_can_be_taken_back(two, api):
    reg = two[1]
    screen = lambda on: api.get(f"/api/gst/registrations/{reg.id}/screen?on={on}&type=QUARTER").data["opt_out"]  # noqa: E731
    url, first = f"/api/gst/registrations/{reg.id}/opt-out", reg.type_spans.get().valid_from
    assert api.post(url, {"from": f"{first}"}, format="json").status_code == 400  # it was never one, then
    assert screen(first)["earliest"] == first + dt.timedelta(days=1) and screen("2026-03-31")["earliest"] == DAY(2026, 1, 1)
    assert api.post(url, {"from": "2026-02-10"}, format="json").status_code == 204
    held = screen("2026-03-31")
    assert held["on"] and held["earliest"] == DAY(2026, 1, 1) and not screen("2025-12-31")["on"]
    assert api.delete(f"{url}?since=2026-02-11").status_code == 400
    assert api.delete(f"{url}?since={held['from']}").status_code == 204 and [s.valid_to for s in reg.type_spans.all()] == [None]


def test_gstr4_starts_from_the_statements(two, api):
    reg = two[1]
    for day, n in ((DAY(2024, 5, 1), 100000), (DAY(2024, 8, 1), 50000)):
        type_in(api, opened(reg, "CMP08", day), "CMP", **{"out.TRADER.value": n})
    screen = api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-03-31&type=YEAR").data
    form = next(f for f in screen["forms"] if f["form"] == "GSTR4")
    assert [s["key"] for s in form["schedules"]] == ["OUT4", "INW_B2B", "INW_URD", "INW_IMPS"]
    ret = opened(reg, "GSTR4", DAY(2024, 5, 1))
    add(api, ret, "INW_B2B", "INW_B2BR", counterparty_gstin=MAHARASHTRA, gst_rate=18, taxable_value=1000)
    add(api, ret, "INW_IMPS", gst_rate=18, taxable_value=100)
    held = api.get(f"/api/gst/returns/{ret.id}/forms/OUT4").data
    assert cells(held, "6.TRADER")["value"]["value"] == "150000.00" and cells(held, "inward")["igst"]["value"] == "198.00"
    assert (cells(held, "due")["cgst"]["value"], cells(held, "stated")["cgst"]["value"], cells(held, "rest")["cgst"]["value"]) == ("750.00", "750.00", "0.00")
    assert not {c["name"] for c in held["blocks"][1]["columns"]} & {"counterparty_gstin"}


# ---------------------------------------------------------------- k, l: QRMP

@pytest.fixture
def quarterly(make_reg):
    return make_reg("29", scheme="QRMP")


def test_k_the_first_months_have_a_payment_and_no_return(quarterly, api):
    held = api.get(f"/api/gst/registrations/{quarterly.id}/screen?on=2025-10-01").data
    assert [f["form"] for f in held["forms"]] == ["GSTR3B", "IFF", "GSTR1", "GSTR2B"] and held["payment"]["label"] == "e-Payment (PMT-06)"  # Stage 7G, A9: with the tables of the quarter
    sales = held["forms"][2]
    assert not [a for f in held["forms"] for a in f["actions"] if a["code"] in ("upload", "file") and f["form"] == "GSTR1"] and len(sales["schedules"]) == 12
    assert "entered against December 2025" in held["message"] and "can be filled now or in December" in held["message"]
    december = api.get(f"/api/gst/registrations/{quarterly.id}/screen?on=2025-12-01").data
    names = {f["form"]: f for f in december["forms"]}
    assert names["GSTR1"]["label"] == "GSTR-1 Sales - Period: Oct-Dec" and "payment" not in december and "IFF" not in names and [(a["code"], a["step"], a["label"]) for a in names["GSTR1"]["actions"]] == [("step", "validate", "Validate")]
    assert next(s for s in names["GSTR3B"]["schedules"] if s["key"] == "SET")["label"] == "Set off of Tax paid & ITC against Tax payable (for Quarter)"
    monthly = forms.label("GSTR1", "", Period.containing(MONTH, DAY(2025, 10, 1))), forms.label("GSTR3B", "SET", Period.containing(MONTH, DAY(2025, 10, 1)))
    assert monthly == ("GSTR-1 Sales (outward supplies)", "Set off of Tax paid & ITC against Tax payable")


def test_rows_of_one_month_of_the_quarter(quarterly, api):
    ret = opened(quarterly)
    url = f"/api/gst/returns/{ret.id}/schedules/"
    add(api, ret, "B2B", month="2025-10-01", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    held = add(api, ret, "B2B", month="2025-10-01", doc_no="A2", counterparty_gstin=CUSTOMER, doc_date="2025-11-03", gst_rate=18, taxable_value=1000)
    assert [x["doc_no"] for x in lines(held)] == ["A1"] and "not among the rows of October" in held["done"]["warnings"][-1]
    assert len(lines(api.get(url + "B2B").data)) == 2
    october = "2025-10-01|2025-10-31"
    held = api.get(url + "B2C?month=2025-10-01").data
    assert [o["label"] for o in held["lists"]["spans"]] == ["Oct 2025", "Nov 2025", "Dec 2025", "Oct-Dec 2025"] and held["blocks"][0]["start"]["span"] == october
    add(api, ret, "B2C", month="2025-10-01", span=october, place_of_supply="29", gst_rate=18, taxable_value=10)
    add(api, ret, "B2C", span="2025-10-01|2025-12-31", place_of_supply="29", gst_rate=18, taxable_value=20)
    assert [x["taxable_value"] for x in lines(api.get(url + "B2C?month=2025-10-01").data)] == ["10.00"] and len(lines(api.get(url + "B2C").data)) == 2


def test_iff_has_only_sales_to_registered_customers(quarterly, api):
    held = next(f for f in screens.screen(quarterly, DAY(2025, 11, 1))["forms"] if f["form"] == "IFF")
    assert [s["key"] for s in held["schedules"]] == ["B2B", "SEZ", "CDNR"] and [c["key"] for c in held["choice"]] == ["AMEND_B2B", "AMEND_SEZ", "AMEND_CDNR", "B2B", "SEZ", "CDNR"] and held["optional"] and held["notes"][0].startswith("Optional")
    ret = opened(quarterly)
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    add(api, ret, "B2B", doc_no="A2", counterparty_gstin=CUSTOMER, doc_date="2025-11-03", gst_rate=18, taxable_value=1000)
    r = api.post(f"/api/gst/returns/{ret.id}/move", {"month": "2025-10-01"}, format="json")
    assert (r.data["moved"], r.data["to"]) == (1, "IFF Oct 2025")
    iff = GstReturn.objects.get(form="IFF")
    assert "has 1 document but is not recorded as filed" in " ".join(i["text"] for i in screens.screen(quarterly, DAY(2025, 12, 1))["issues"])
    summary = opened(quarterly, "GSTR3B")
    filed(iff, DAY(2025, 11, 10)), filed(ret, DAY(2026, 1, 10))
    figures.set_autofill(summary, True)
    assert cells(api.get(f"/api/gst/returns/{summary.id}/forms/OUT").data, "3.1(a)")["value"]["value"] == "2000.00"  # both, each once
    with pytest.raises(BusinessRuleError, match="GSTR-1A of the quarter or in the return of a later period"):
        screens.move(iff)


def test_l_both_ways_to_pay_side_by_side(quarterly, api):
    before = opened(quarterly, "GSTR3B", DAY(2025, 9, 1))
    type_in(api, before, "OUT", **{"3.1(a).cgst": 100000, "3.1(a).sgst": 100000})
    ret = opened(quarterly)
    add(api, ret, "B2C", span="2025-10-01|2025-10-31", place_of_supply="29", gst_rate=18, taxable_value=1000000)
    url = f"/api/gst/registrations/{quarterly.id}/pmt06?on=2025-10-01"
    held = api.get(url).data
    fixed, own = held["methods"]
    assert not GstPayment.objects.exists() and (fixed["label"], fixed["total"], fixed["heads"]["cgst"]) == ("Fixed Sum Method", "70000", "35000") and fixed["said"].startswith("35% of the tax paid in cash in the last quarter")
    assert (own["label"], own["total"]) == ("Self-assessment", "180000") and fixed["interest"].startswith("No interest, even if the tax of October is higher") and "18% a year on any shortfall, from 25-11-2025" in own["interest"]
    assert "Rs 1,10,000 would be short: Rs 54.25 for each day" in own["interest"]
    held = api.post(url, {"use": "FIXED"}, format="json").data
    assert held["method"] == "FIXED" and next(r for r in held["sections"][2]["rows"])["cells"]["cgst"]["value"] == "35000.00"
    held = api.post(url, {"method": "FIXED", "paid_on": "2025-11-24", "challan_no": "cpin1"}, format="json").data
    assert (held["interest"], held["amount"], held["challan_no"]) == ("0.00", "70000.00", "CPIN1")  # the whole sum in time: safe, though the tax is higher
    held = api.post(url, {"method": "SELF"}, format="json").data
    assert D(held["interest"]) > 0 and "no PMT-06 for Dec" in api.get(url.replace("2025-10", "2025-12")).data["detail"]


def test_the_quarter_counts_what_the_months_paid(quarterly, api):
    """The illustration of Circular 143/13/2020: tax of the quarter 125 after credit, 35 paid for each of two months; late, the interest is on 55."""
    before = opened(quarterly, "GSTR3B", DAY(2025, 9, 1))
    type_in(api, before, "OUT", **{"3.1(a).igst": 100})
    for month, day in (("2025-10-01", "2025-11-24"), ("2025-11-01", "2025-12-23")):
        url = f"/api/gst/registrations/{quarterly.id}/pmt06?on={month}"
        api.post(url, {"use": "FIXED"}, format="json")
        assert api.post(url, {"method": "FIXED", "paid_on": day}, format="json").status_code in (200, 400)
    GstPayment.objects.update(paid_on=DAY(2025, 11, 24))
    ret = opened(quarterly, "GSTR3B")
    type_in(api, ret, "OUT", **{"3.1(a).igst": 125})
    held = figures.set_off(figures.Sheet(GstReturn.objects.get(pk=ret.pk)))
    assert (held["cash_tax"]["igst"], held["before"]["igst"], held["base"]["igst"]) == (125, 70, 55)


# ---------------------------------------------------------------- m: columns a client does not need

def test_m_a_column_is_hidden_for_one_client_only(make_reg, api, client_meera, client_suresh=None):
    ret = opened(make_reg("29"))
    names = lambda r: [c["name"] for c in api.get(f"/api/gst/returns/{r.id}/schedules/B2B").data["blocks"][0]["columns"]]  # noqa: E731
    r = api.put(f"/api/gst/settings?scope=client&client={client_meera.id}", {"key": "show_igst", "value": "no"}, format="json")
    assert r.status_code == 200 and [x["label"] for x in r.data["rows"]] == ["Whether IGST is applicable?", "Whether Cess is applicable?", "Whether Reverse Charge is applicable?", "Ignore Tax difference up to Rs.", "Keep a PDF of every filed return?", "GSTR-9C, table 5: additions and deductions"]
    held = api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data
    assert "igst" not in names(ret) and held["hidden"][0]["scope_label"] == "client setting"
    screen = api.get(f"/api/gst/registrations/{ret.registration_id}/screen?on=2025-10-01").data
    assert next(s for s in screen["settings"] if s["key"] == "show_igst")["scope_label"] == "client setting"
    from apps.core.models import Client
    other = Client.objects.create(firm=client_meera.firm, name="Other Ltd", pan="ABCPM4822K", date_of_birth=client_meera.date_of_birth)
    theirs = opened(registrations.register(other, number_for("29", "ABCPM4822K"), DAY(2024, 4, 1), "REGULAR"))
    assert "igst" in names(theirs)
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=MAHARASHTRA, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    held = api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data
    assert "igst" in names(ret) and "The client setting says it is not applicable" in held["blocks"][0]["notes"][0]  # a figure is never hidden
    three = opened(ret.registration, "GSTR3B")
    assert "igst" not in [c["name"] for c in api.get(f"/api/gst/returns/{three.id}/forms/ITC").data["blocks"][0]["columns"]]
    assert ways.shown(client_meera.firm_id)["show_igst"].value == "yes" and api.put("/api/gst/settings?scope=firm", {"key": "show_igst", "value": "no"}, format="json").status_code == 403


# ---------------------------------------------------------------- filing, by hand

def test_a_filed_return_is_locked_everywhere(make_reg, api):
    ret = opened(make_reg("29"))
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    assert "after 31-10-2025" in api.post(f"/api/gst/returns/{ret.id}/filed", {"filed_on": "2025-10-20"}, format="json").data["detail"]
    filed(ret)
    held = api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data
    assert held["lock"]["code"] == "filed" and not held["blocks"][0]["can_add"] and held["blocks"][0]["rows"][0]["editable"] == []
    assert add(api, ret, "B2B", expect=400, doc_no="A2", counterparty_gstin=CUSTOMER, doc_date="2025-10-03")["code"] == "locked"
    for call in (lambda: screens.set_options(ret, {"schedules": None}), lambda: screens.close(ret)):
        with pytest.raises(BusinessRuleError):
            call()


def test_an_invoice_number_twice_is_an_open_point(make_reg, api):
    reg = make_reg("29")
    add(api, opened(reg, day=DAY(2025, 9, 1)), "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-09-03", gst_rate=18, taxable_value=1000)
    ret = opened(reg)
    done = add(api, ret, "B2B", doc_no="A1", counterparty_gstin=MAHARASHTRA, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)["done"]
    assert "is used already in GSTR-1 Sep 2025" in done["warnings"][0]
    assert any("Used twice in the financial year: A1" in i["text"] for i in screens.screen(reg, DAY(2025, 10, 1))["issues"])


def test_the_navigator_follows_what_the_taxpayer_was(make_reg):
    reg = make_reg("29", type_="COMPOSITION", category="TRADER")
    registrations.set_type(reg, "REGULAR", DAY(2024, 10, 1))
    registrations.set_scheme(reg, "QRMP", DAY(2025, 1, 1))
    assert [(n["label"], n["return_here"]) for n in screens.navigator(reg, "2024-25")] == [("Apr-Jun", True), ("Jul-Sep", True), ("Oct", True), ("Nov", True), ("Dec", True), ("Jan", False), ("Feb", False), ("Mar", True), ("Annual", True)]


def test_a_stranger_sees_nothing(make_reg, api, client_meera):
    from apps.core.models import Firm, User
    other = api_of(User.objects.create_user("else", password="x-test-pass", firm=Firm.objects.create(name="Other"), role="partner"))
    ret = opened(make_reg("29"))
    entry = GstCustomer.objects.create(client=client_meera, name="X", gstin=CUSTOMER)
    for path in (f"gst/registrations/{ret.registration_id}/screen", f"gst/registrations/{ret.registration_id}/pmt06?on=2025-10-01", f"gst/returns/{ret.id}/schedules/B2B", f"gst/returns/{ret.id}/schedules/B2B/known?doc_no=1",
                 f"clients/{client_meera.id}/gst/masters/customers", f"gst/settings?scope=client&client={client_meera.id}", f"gst/settings?scope=return&return={ret.id}"):
        assert other.get("/api/" + path).status_code == 404, path
    assert other.delete(f"/api/clients/{client_meera.id}/gst/masters/customers/{entry.id}").status_code == 404 and other.get("/api/gst/registrations").data["registrations"] == []
    assert other.post(f"/api/gst/returns/{ret.id}/options", {"autofill": False}, format="json").status_code == 404


def test_turnover_counts_every_table_once(make_reg, api):
    reg = make_reg("29")
    ret = opened(reg)
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)
    add(api, ret, "NIL", supply_kind="INTRAB2C", nil_rated=100)
    add(api, ret, "ADV", "ADVR", place_of_supply="29", gst_rate=18, taxable_value=9999)
    assert history.turnover_in_state(reg, "2025-26") == (1100, "returns") and hsn.digits_needed(ret).known is False


def test_a_half_typed_row_is_refused_in_words(make_reg, two, api):
    """Whatever is missing in a new row, the answer says so. It never breaks off."""
    regular, composition = make_reg("27"), two[1]
    for ret in (opened(regular), opened(regular, "GSTR3B"), opened(composition, "GSTR4", DAY(2025, 10, 1))):
        for sched in forms.OF_FORM[ret.form]:
            for g in sched.grids:
                if g.table == "NIL":
                    continue
                for values in ({}, {"taxable_value": 100, "gst_rate": 18}, {"doc_no": "A1"}, {"place_of_supply": "29"}, {"counterparty_gstin": CUSTOMER}):
                    values = {k: v for k, v in values.items() if k in {c.name for c in g.columns}}
                    r = api.post(f"/api/gst/returns/{ret.id}/schedules/{sched.key}", {"grid": g.key, "values": values}, format="json")
                    assert r.status_code in (201, 400), (sched.key, values)
                    assert r.status_code == 201 or r.data["detail"], (sched.key, values)


def test_the_four_scopes_of_a_column(make_reg, api, chief, reviewer, client_meera):
    """Installation, firm, client, return: the narrower one holds, and the screen says which one it is."""
    ret = opened(make_reg("29"))
    put = lambda who, scope, value: who.put(f"/api/gst/settings?scope={scope}", {"key": "show_cess", "value": value}, format="json")  # noqa: E731
    held = lambda: next((h["scope_label"] for h in api.get(f"/api/gst/returns/{ret.id}/schedules/B2B").data["hidden"] if h["key"] == "show_cess"), None)  # noqa: E731
    assert put(chief, "installation", "no").status_code == 403
    reviewer.is_superuser = True
    reviewer.save()
    assert put(api_of(reviewer), "installation", "no").status_code == 200 and held() == "installation setting"
    assert put(chief, "firm", "yes").status_code == 200 and held() is None
    assert put(api, f"client&client={client_meera.id}", "no").status_code == 200 and held() == "client setting"
    assert put(api, f"return&return={ret.id}", "yes").status_code == 200 and held() is None
    assert put(api, f"return&return={ret.id}", None).status_code == 200 and held() == "client setting"
    row = lambda scope: api.get(f"/api/gst/settings?scope={scope}").data["rows"][1]  # noqa: E731
    assert (row("installation")["own"], row("firm")["own"], row("installation")["inherited"], row("firm")["inherited"]["value"]) == ("no", "yes", None, "no")
    assert api.get("/api/gst/settings?scope=world").status_code == 400


def test_a_year_of_returns_is_added_up_with_few_questions(make_reg, api, django_assert_max_num_queries):
    reg = make_reg("29")
    for month in range(4, 10):
        ret = opened(reg, day=DAY(2025, month, 1))
        add(api, ret, "B2B", doc_no=f"A{month}", counterparty_gstin=CUSTOMER, doc_date=f"2025-{month:02}-03", gst_rate=18, taxable_value=1000)
        add(api, ret, "CDNR", doc_no=f"C{month}", counterparty_gstin=CUSTOMER, doc_date=f"2025-{month:02}-04", gst_rate=18, taxable_value=100, note_type="C")
    with django_assert_max_num_queries(12):
        assert history.turnover_in_state(reg, "2025-26") == (D(5400), "returns")
    with django_assert_max_num_queries(115):
        screens.screen(reg, DAY(2025, 9, 1))
