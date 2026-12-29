"""Stage 6G, Part B of the brief of 27 December 2026: the client home page and the monthly return screen."""
import datetime as dt
import io
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.core.models import AuditLog, Firm, User
from apps.gst import figures, registrations, rules, screens, sums
from apps.gst.models import (BOOKS, DATA_ENTERED, EDITED, NOT_SENT, QRMP, SENT, VALIDATED, GstEditStep, GstFigure, GstInterState, GstInvoice, GstRateParam, GstRemark, GstReturn)
from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, make_reg, number_for  # noqa: F401
from test_gst_stage1 import MAHARASHTRA, add, book, cells, filed, lines, opened, type_in  # noqa: F401
from test_gst_stage3 import S2B, doc
from test_gst_stage4 import button, chief, file_it, sale, step, to_processed  # noqa: F401

pytestmark = pytest.mark.django_db
OCT, MAY = DAY(2025, 10, 1), DAY(2026, 5, 1)


A1, A2 = (f"{no} / {CUSTOMER} / 2025-10-03" for no in ("A1", "A2"))  # how a row is named


def on_screen(api, reg, day=OCT, form=None):
    held = api.get(f"/api/gst/registrations/{reg.id}/screen?on={day.isoformat()}").data
    return next(f for f in held["forms"] if f["form"] == form) if form else held


def line(form, key):
    return next(s for s in form["schedules"] if s["key"] == key)


def shown(form):
    return [s["key"] for s in form["schedules"] if s["shown"]]


def undo(api, ret, key, redo=False, expect=200):
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/{key}/undo", {"redo": redo}, format="json")
    assert r.status_code == expect, r.data
    return r.data


def table(api, ret, key):
    return api.get(f"/api/gst/returns/{ret.id}/schedules/{key}").data


# ---------------------------------------------------------------- B1: the home page

def test_b1_the_home_page_of_a_regular_taxpayer(make_reg, api, book, client_meera):
    reg = make_reg()
    other = registrations.register(client_meera, number_for("27"), DAY(2025, 4, 1), "REGULAR")
    client_meera.mobile = "9876543210"
    client_meera.save()
    filed(opened(reg))
    held = api.get(f"/api/gst/registrations/{reg.id}/home?fy=2025-26").data
    assert (held["fy"], held["kind"], held["client"]["name"], held["client"]["mobile"], held["registration"]["gstin"]) == ("2025-26", "Regular", client_meera.name, "9876543210", reg.gstin)
    assert [o["id"] for o in held["registration"]["others"]] == [other.id] and "2024-25" in held["years"]
    assert [f["name"] for f in held["forms"]] == ["GSTR-1", "GSTR-1A", "GSTR-3B", "GSTR-2B", "GSTR-2A", "GSTR-9", "GSTR-9C"]
    of = {f["form"]: f for f in held["forms"]}
    assert (of["GSTR1"]["filed"], of["GSTR1"]["due"]) == (1, 12) and of["GSTR2B"]["note"] == of["GSTR2A"]["note"] == "Made by the portal, not filed"
    assert [(x["label"], x["count"]) for x in held["lists"]] == [("Goods/Services List", 2), ("Customer List", 2), ("Supplier List", 0)]


def test_b1_the_quarterly_tick_changes_the_scheme_from_a_quarter_on(make_reg, api):
    reg = make_reg()
    url = f"/api/gst/registrations/{reg.id}/home?fy=2025-26"
    held = api.get(url).data["quarterly"]
    assert held["label"] == "GSTR-1, 3B - Quarterly Return & Monthly Payment" and held["on"] is False
    assert [str(f["value"]) for f in held["from"]] == ["2025-04-01", "2025-07-01", "2025-10-01", "2026-01-01"] and str(held["current"]) == "2026-01-01"
    assert api.post(f"/api/gst/registrations/{reg.id}", {"scheme": QRMP, "valid_from": "2025-10-01"}, format="json").status_code == 200
    held = api.get(url).data
    assert held["quarterly"]["on"] is True and held["quarterly"]["values"] == {"yes": "QRMP", "no": "MONTHLY"} and [str(f["value"]) for f in held["quarterly"]["from"]] == ["2025-10-01", "2026-01-01"] and "IFF" in [f["form"] for f in held["forms"]]


def test_b1_a_composition_taxpayer_has_no_quarterly_tick(make_reg, api):
    held = api.get(f"/api/gst/registrations/{make_reg(type_='COMPOSITION', category='TRADER').id}/home?fy=2025-26").data
    assert held["quarterly"] is None and [f["form"] for f in held["forms"]] == ["CMP08", "GSTR4", "GSTR4A"]


def test_b1_is_of_the_firm_only(make_reg):
    reg = make_reg()
    stranger = api_of(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Other")))
    assert [stranger.get(f"/api/gst/registrations/{reg.id}/{x}").status_code for x in ("home", "remarks?on=2025-10-01")] == [404, 404]


# ---------------------------------------------------------------- B3: the order, the stages, the purchases

def test_b3_the_order_of_the_screen_and_the_name_of_the_step(make_reg, api):
    reg = make_reg()
    held = on_screen(api, reg)
    assert [f["form"] for f in held["forms"]] == ["GSTR3B", "GSTR1", "GSTR1A", "GSTR2B"]
    assert [s["label"].split(" (")[0] for s in held["forms"][0]["schedules"]] == ["Outward Supplies and Inward supplies with reverse charge", "Outward Inter-state taxable supplies details", "ITC", "Exempt / non-taxable inward supplies", "Set off of Tax paid & ITC against Tax payable"]
    ret = opened(reg)
    sale(api, ret)
    step(api, ret, "validate")
    assert button(api, ret) == (VALIDATED, "upload", "e-Return Upload")


def test_b3_the_filing_stage_of_each_table(make_reg, api, chief):
    reg = make_reg()
    ret = opened(reg)
    sale(api, ret), add(api, ret, "SEZ", doc_no="S1", counterparty_gstin=MAHARASHTRA, doc_date="2025-10-09", supply_type="SEWP", gst_rate=18, taxable_value=400)
    stage = lambda key: (line(on_screen(api, reg, form="GSTR1"), key)["stage"] or {}).get("label")  # noqa: E731
    assert (stage("B2B"), stage("SEZ"), stage("B2CL")) == ("Not sent", "Not sent", None)
    to_processed(api, ret)
    assert (stage("B2B"), stage("SEZ")) == ("On the portal", "On the portal")
    row = GstInvoice.objects.get(doc_no="A1")
    api.patch(f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1", {"grid": "B2B", "values": {"taxable_value": 1500}}, format="json")
    assert (stage("B2B"), stage("SEZ")) == ("Changed since", "On the portal")  # both are invoices, each has its own stage
    sale(api, ret, "A2")
    assert stage("B2B") == "Changed since"
    api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1?grid=B2B")
    assert stage("B2B") == "Row to be deleted"


def test_b3_three_lines_of_purchases_from_the_portal_or_the_books(make_reg, api):
    from apps.gst.periods import MONTH, Period
    reg, month = make_reg(), Period.containing(MONTH, OCT)
    doc(reg, BOOKS, month, "P1"), doc(reg, BOOKS, month, "P2", rc=True), doc(reg, BOOKS, month, "N1", value=100, cgst=9, kind="CN")
    form = on_screen(api, reg, form="GSTR2B")
    assert [s["label"] for s in form["schedules"]] == ["B2B - Purchases from registered persons", "B2B RC - Reverse Chargeable Purchases from registered persons", "Credit / Debit notes - Received from Registered Suppliers"]
    assert [(s["count"], D(s["value"]), s["stage"]["label"]) for s in form["schedules"]] == [(1, 1000, "Books only"), (1, 1000, "Books only"), (1, -100, "Books only")] and "From the books" in form["schedules"][0]["note"]
    doc(reg, S2B, month, "P1"), doc(reg, S2B, month, "P9", value=500, cgst=45)
    held = line(on_screen(api, reg, form="GSTR2B"), "P_B2B")
    assert (held["count"], D(held["value"]), D(held["cgst"]), held["stage"]["label"], held["note"]) == (2, 1500, 135, "From the portal", "In the books: 1")
    assert any("Invoice Management System" in n for n in form["notes"])


# ---------------------------------------------------------------- B4: which tables show at first

def test_b4_three_tables_at_first_and_every_table_with_rows(make_reg, api):
    reg = make_reg()
    assert shown(on_screen(api, reg, form="GSTR1")) == ["B2B", "HSN", "DOC"]
    ret = opened(reg)
    assert shown(on_screen(api, reg, form="GSTR1")) == ["B2B", "HSN", "DOC"]
    add(api, ret, "B2C", place_of_supply="29", gst_rate=18, taxable_value=5000)  # as an import does it: nobody picked the table
    form = on_screen(api, reg, form="GSTR1")
    assert shown(form) == ["B2B", "B2C", "HSN", "DOC"]
    choice = {c["key"]: c for c in form["choice"]}
    assert choice["B2C"]["on"] and choice["B2C"]["has_data"] and not choice["EXP"]["on"] and [k for k in choice if k not in ("B2B", "HSN", "DOC") and not k.startswith("AMEND")] == ["B2CL", "EXP", "SEZ", "B2C", "ECO", "NIL", "CDNR", "CDNUR", "ADV"]
    r = api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": ["B2B"]}, format="json")
    assert "Kept, because there are rows in it: B2C" in r.data["notes"][0] and shown(on_screen(api, reg, form="GSTR1")) == ["B2B", "B2C"]
    api.post(f"/api/gst/returns/{ret.id}/options", {"schedules": list(choice)}, format="json")
    assert set(shown(on_screen(api, reg, form="GSTR1"))) == {k for k in choice if not k.startswith("AMEND")}


def test_b4_in_a_quarter_a_table_with_rows_of_another_month_stays(make_reg, api):
    reg = make_reg(scheme=QRMP)
    ret = opened(reg)
    add(api, ret, "B2C", month="2025-10-01", place_of_supply="29", gst_rate=18, taxable_value=5000, span="2025-10-01|2025-10-31")
    form = on_screen(api, reg, DAY(2025, 11, 1), "GSTR1")
    assert "B2C" in shown(form) and line(form, "B2C")["count"] == 0 and next(c for c in form["choice"] if c["key"] == "B2C")["has_data"]


# ---------------------------------------------------------------- B5: GSTR-3B fills itself from April 2026

def test_b5_the_question_is_there_before_april_2026_only(make_reg, api):
    reg = make_reg()
    assert on_screen(api, reg, DAY(2026, 3, 1), "GSTR3B")["autofill"]["label"].startswith("Auto-fill values based on GSTR-1 data?")
    form = on_screen(api, reg, DAY(2026, 4, 1), "GSTR3B")
    assert form["autofill"] is None and "by themselves" in form["notes"][0]
    assert not opened(reg, "GSTR3B", DAY(2026, 3, 1)).autofill and opened(reg, "GSTR3B", DAY(2026, 4, 1)).autofill


def test_b5_the_sales_come_by_themselves_with_what_is_not_filed_yet(make_reg, api):
    reg = make_reg()
    first = opened(reg, day=MAY)
    sale(api, first, value=10000)
    before = on_screen(api, reg, MAY, "GSTR3B")
    assert before["return"] is None and D(line(before, "OUT")["value"]) == 10000 and "Not filed yet: GSTR-1" in before["notes"][0]  # looking makes no return
    summary = opened(reg, "GSTR3B", MAY)
    held = api.get(f"/api/gst/returns/{summary.id}/forms/OUT").data
    assert cells(held, "3.1(a)")["value"]["value"] == "10000.00" and held["autofill"] is None and "Not filed yet" in held["filled"]
    sale(api, first, "A2", value=500)
    assert cells(api.get(f"/api/gst/returns/{summary.id}/forms/OUT").data, "3.1(a)")["cgst"]["value"] == "945.00"
    r = api.post(f"/api/gst/returns/{summary.id}/options", {"autofill": False}, format="json")
    assert r.status_code == 400 and r.data["code"] == "by_itself"
    held = type_in(api, summary, "OUT", **{"3.1(a).value": 9000})  # one figure can still be typed over
    assert cells(held, "3.1(a)")["value"]["value"] == "9000.00" and cells(held, "3.1(a)")["value"]["suggested"] is not None


def test_b5_iff_and_gstr1a_are_in_it(make_reg, api, chief):
    reg = make_reg(scheme=QRMP)
    iff = opened(reg, "IFF", DAY(2026, 4, 1))
    sale(api, iff, value=1000)
    quarter = opened(reg, day=DAY(2026, 6, 1))
    sale(api, quarter, "Q1", value=2000, day=DAY(2026, 6, 5))
    summary = opened(reg, "GSTR3B", DAY(2026, 6, 1))
    value = lambda ret: cells(api.get(f"/api/gst/returns/{ret.id}/forms/OUT").data, "3.1(a)")["value"]["value"]  # noqa: E731
    assert value(summary) == "3000.00"
    monthly = registrations.register(reg.client, number_for("27"), DAY(2025, 4, 1), "REGULAR")
    first = opened(monthly, day=MAY)
    sale(api, first, value=1000)
    file_it(api, chief, first, DAY(2026, 6, 11))
    after = opened(monthly, "GSTR1A", MAY)
    sale(api, after, "NEW", value=300)
    summary = opened(monthly, "GSTR3B", MAY)
    assert value(summary) == "1300.00" and "adjust GSTR-1A" not in str(api.get(f"/api/gst/returns/{summary.id}/forms/OUT").data)
    held = api.get(f"/api/gst/registrations/{monthly.id}/comparison?on=2026-05-31").data["tables"][0]
    assert D(next(r for r in held["rows"] if r["key"] == "total")["first"]["value"]) == 1300  # GSTR-1A is counted once, not twice


def test_b5_drafts_never_leave_for_the_portal(make_reg, api, chief):
    reg = make_reg()
    first, summary = opened(reg, day=MAY), opened(reg, "GSTR3B", MAY)
    sale(api, first)
    r = step(api, summary, "validate")["done"]
    assert not r["ok"] and "is not recorded as filed. The portal takes GSTR-3B only after it" in str(r["errors"])
    file_it(api, chief, first, DAY(2026, 6, 11))
    assert step(api, summary, "validate")["done"]["ok"]


def test_b5_what_was_checked_or_filed_keeps_its_sales(make_reg, api, chief):
    reg = make_reg()
    first, summary = opened(reg, day=MAY), opened(reg, "GSTR3B", MAY)
    sale(api, first, value=1000)
    file_it(api, chief, first, DAY(2026, 6, 11))
    step(api, summary, "validate")
    after = opened(reg, "GSTR1A", MAY)
    sale(api, after, "NEW", value=300)  # the sales changed after the check: GSTR-3B is only data again
    summary.refresh_from_db()
    assert (summary.state, summary.frozen) == (DATA_ENTERED, None) and figures._from_sales(summary)["3.1(a)"]["value"] == 1300
    filed(after, DAY(2026, 6, 15)), filed(summary, DAY(2026, 6, 20))
    summary.refresh_from_db()
    assert summary.frozen["sales"]["3.1(a)"]["value"] == "1300.00"
    GstInvoice.objects.filter(doc_no="NEW").delete()  # whatever happens behind it
    assert figures._from_sales(GstReturn.objects.get(pk=summary.pk))["3.1(a)"]["value"] == 1300
    assert chief.delete(f"/api/gst/returns/{first.id}/filed", {"reason": "x"}, format="json").status_code == 400  # GSTR-3B is filed with it


def test_b5_sales_of_gstr1_are_no_nil_return(make_reg, api, chief):
    reg = make_reg()
    first, summary = opened(reg, day=MAY), opened(reg, "GSTR3B", MAY)
    sale(api, first)
    file_it(api, chief, first, DAY(2026, 6, 11))
    assert not [w for w in step(api, summary, "validate")["done"]["warnings"] if "nil return" in w["text"]]


def test_b5_an_open_return_in_which_sales_were_typed_keeps_the_question(make_reg, api):
    """What the change of the database leaves as it is: nothing that was typed goes away."""
    summary = opened(make_reg(), "GSTR3B", MAY)
    GstReturn.objects.filter(pk=summary.pk).update(autofill=False)
    form = on_screen(api, summary.registration, MAY, "GSTR3B")
    assert form["autofill"]["on"] is False and form["autofill"]["available"]
    assert api.post(f"/api/gst/returns/{summary.id}/options", {"autofill": True}, format="json").status_code == 200
    assert on_screen(api, summary.registration, MAY, "GSTR3B")["autofill"] is None


def test_b5_the_day_is_a_row_of_the_table():
    assert GstRateParam.objects.get(parameter="sales_fill_summary").valid_from == DAY(2026, 4, 1)
    assert rules.applies("sales_fill_summary", DAY(2026, 4, 1)) and not rules.applies("sales_fill_summary", DAY(2026, 3, 31))


# ---------------------------------------------------------------- B6: undo, redo, HSN

def test_b6_undo_and_redo_of_a_new_row(make_reg, api):
    ret = opened(make_reg())
    held = sale(api, ret)
    assert held["steps"] == {"undo": f"Row entered: {A1}", "redo": ""}
    assert undo(api, ret, "B2B")["said"] == f"Row entered: {A1}" and not GstInvoice.objects.exists()
    held = table(api, ret, "B2B")
    assert held["steps"] == {"undo": "", "redo": f"Row entered: {A1}"} and not lines(held)
    undo(api, ret, "B2B", redo=True)
    back = lines(table(api, ret, "B2B"))[0]
    assert (back["doc_no"], back["taxable_value"], back["cgst"], back["invoice_value"]) == ("A1", "1000.00", "90.00", "1180.00")
    assert "nothing to do again" in undo(api, ret, "B2B", redo=True, expect=400)["detail"]


def test_b6_undo_goes_back_step_by_step_through_a_deletion(make_reg, api):
    ret = opened(make_reg())
    sale(api, ret)
    row = GstInvoice.objects.get()
    url = f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1"
    api.patch(url, {"grid": "B2B", "values": {"taxable_value": 2000}}, format="json")
    assert api.delete(url + "?grid=B2B").data["steps"]["undo"] == f"Row deleted: {A1}" and not GstInvoice.objects.exists()
    undo(api, ret, "B2B")
    again = GstInvoice.objects.get()
    assert again.pk != row.pk and again.lines.get().taxable_value == 2000
    undo(api, ret, "B2B")  # the change before the deletion: the row has another number inside now, and is found
    assert GstInvoice.objects.get().lines.get().taxable_value == 1000
    undo(api, ret, "B2B")
    assert not GstInvoice.objects.exists() and "nothing to undo" in undo(api, ret, "B2B", expect=400)["detail"]
    for _ in range(3):
        undo(api, ret, "B2B", redo=True)
    assert not GstInvoice.objects.exists() and AuditLog.objects.filter(model="gst.GstInvoice", action="delete").count() == 3  # every one is in the change log


def test_b6_something_new_ends_what_can_be_done_again(make_reg, api):
    ret = opened(make_reg())
    sale(api, ret), undo(api, ret, "B2B")
    assert sale(api, ret, "A2")["steps"] == {"undo": f"Row entered: {A2}", "redo": ""} and GstEditStep.objects.count() == 1


def test_b6_several_rows_at_once_are_one_step(make_reg, api):
    ret = opened(make_reg())
    for no in ("A1", "A2", "A3"):
        sale(api, ret, no)
    r = api.post(f"/api/gst/returns/{ret.id}/schedules/B2B/delete", {"grid": "B2B", "rows": [i.id for i in GstInvoice.objects.exclude(doc_no="A2")]}, format="json")
    assert r.data["steps"]["undo"] == "2 rows deleted" and GstInvoice.objects.count() == 1
    undo(api, ret, "B2B")
    assert sorted(GstInvoice.objects.values_list("doc_no", flat=True)) == ["A1", "A2", "A3"]


def test_b6_a_row_that_was_sent_is_as_it_was_sent_again(make_reg, api):
    ret = opened(make_reg())
    sale(api, ret)
    to_processed(api, ret)
    row = GstInvoice.objects.get()
    url = f"/api/gst/returns/{ret.id}/schedules/B2B/{row.id}/1"
    api.patch(url, {"grid": "B2B", "values": {"taxable_value": 1500}}, format="json")
    assert GstInvoice.objects.get().portal_state == EDITED
    undo(api, ret, "B2B")
    row.refresh_from_db()
    assert (row.portal_state, row.lines.get().taxable_value) == (SENT, 1000)
    api.delete(url + "?grid=B2B")
    assert GstInvoice.objects.get().portal_state == "DELETE_REQUESTED"
    undo(api, ret, "B2B")
    assert GstInvoice.objects.get().portal_state == SENT


def test_b6_nothing_is_undone_over_somebody_elses_change_or_after_sending(make_reg, api, chief):
    ret = opened(make_reg())
    sale(api, ret)
    url = f"/api/gst/returns/{ret.id}/schedules/B2B/{GstInvoice.objects.get().id}/1"
    assert chief.patch(url, {"grid": "B2B", "values": {"taxable_value": 7}}, format="json").status_code == 200
    r = undo(api, ret, "B2B", expect=400)
    assert "somebody changed it since" in r["detail"] and GstInvoice.objects.get().lines.get().taxable_value == 7
    assert "nothing to undo" in undo(chief, opened(ret.registration, day=DAY(2025, 11, 1)), "B2B", expect=400)["detail"]
    sale(api, ret, "A2")
    step(api, ret, "validate"), step(api, ret, "upload")
    assert table(api, ret, "B2B")["steps"] == {"undo": "", "redo": ""} and "has not answered yet" in undo(api, ret, "B2B", expect=400)["detail"]
    step(api, ret, "answer", reference="R1", status="PROCESSED")
    assert "it went to the portal" in undo(api, ret, "B2B", expect=400)["detail"] and GstInvoice.objects.count() == 2


def test_b6_a_number_taken_meanwhile_and_an_old_step(make_reg, api, chief):
    ret = opened(make_reg())
    sale(api, ret)
    api.delete(f"/api/gst/returns/{ret.id}/schedules/B2B/{GstInvoice.objects.get().id}/1?grid=B2B")
    sale(chief, ret)  # the same number again, by somebody else
    assert "same number was entered meanwhile" in undo(api, ret, "B2B", expect=400)["detail"] and GstInvoice.objects.count() == 1
    GstEditStep.objects.update(at=timezone.now() - dt.timedelta(days=2))
    assert table(api, ret, "B2B")["steps"]["undo"] == "" and "nothing to undo" in undo(api, ret, "B2B", expect=400)["detail"]


def test_b6_undo_of_typed_figures(make_reg, api):
    ret = opened(make_reg(), "GSTR3B")
    type_in(api, ret, "OUT", **{"3.1(a).value": 1000, "3.1(a).cgst": 90})
    held = api.get(f"/api/gst/returns/{ret.id}/forms/OUT").data
    assert held["steps"]["undo"] and cells(held, "3.1(a)")["sgst"]["value"] == "90.00"
    undo(api, ret, "OUT")  # both halves, they were one step
    held = api.get(f"/api/gst/returns/{ret.id}/forms/OUT").data
    assert (cells(held, "3.1(a)")["cgst"]["value"], cells(held, "3.1(a)")["sgst"]["value"], cells(held, "3.1(a)")["value"]["value"]) == (None, None, "1000.00")
    undo(api, ret, "OUT", redo=True)
    assert set(GstFigure.objects.values_list("key", "value")) == {("3.1(a).value", D(1000)), ("3.1(a).cgst", D(90)), ("3.1(a).sgst", D(90))}
    assert api.get(f"/api/gst/returns/{ret.id}/forms/ITC").data["steps"] == {"undo": "", "redo": ""}  # each table has its own


def test_b6_validate_hsn(make_reg, api, book):
    ret = opened(make_reg())
    url = f"/api/gst/returns/{ret.id}/hsn-check"
    assert api.get(url).data["said"] == "There is no HSN code in the summary yet."
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", item_id=book["goods"].id, quantity=2, taxable_value=1000)
    held = api.get(url).data
    assert held["ok"] and held["said"] == "Every HSN code is right." and [(r["code"], r["origin"], r["wrong"]) for r in held["rows"]] == [("940320", "From the invoices", [])] and held["rows"][0]["said"]
    sale(api, ret, "A2", value=700)  # no goods behind it
    held = api.get(url).data
    assert not held["ok"] and "Rs 700 of the taxable value is missing in it" in held["also"][0] and "1 line of invoices has no goods or service" in held["also"][1]
    add(api, ret, "HSN", hsn_code="123456", uqc="NOS", quantity=1, gst_rate=18, taxable_value=700, cgst=63, sgst=63)
    held = api.get(url).data
    bad = [r for r in held["rows"] if r["wrong"]]
    assert held["wrong"] == 1 and bad[0]["code"] == "123456" and "is not in the list of the GST network" in bad[0]["wrong"][0] and held["said"] == "1 of 2 codes needs a look."
    add(api, ret, "HSN", "HSN_B2C", hsn_code="9983", uqc="NOS", quantity=1, gst_rate=18, taxable_value=10)
    assert next(r for r in api.get(url).data["rows"] if r["code"] == "9983")["wrong"] == []  # the code says that it is a service, and then it has no unit (6G, D10)
    book["goods"].hsn_code = "998391"
    book["goods"].save()
    assert any("code of a service, but the line is for goods" in w for r in api.get(url).data["rows"] for w in r["wrong"])


def workbook(api, url, **cells):
    """The workbook of a table as it is given out, with some cells typed over: {"C7": 5}."""
    from openpyxl import load_workbook
    r = api.get(url)
    assert r.status_code == 200, r.data
    book = load_workbook(io.BytesIO(r.content))
    sheet = book.worksheets[0]
    for row in sheet.iter_rows(min_row=1, max_col=1):
        for at, value in cells.items():
            key, column = at.rsplit("__", 1)
            if row[0].value == key.replace("_", "."):
                sheet.cell(row=row[0].row, column=int(column), value=value)
    out = io.BytesIO()
    book.save(out)
    return book, lambda **more: {"file": SimpleUploadedFile("t.xlsx", out.getvalue()), **more}


def test_b6_excel_of_a_form_with_fixed_rows(make_reg, api):
    ret = opened(make_reg(), "GSTR3B")
    type_in(api, ret, "OUT", **{"3.1(a).value": 1000, "3.1(a).cgst": 90})
    url = f"/api/gst/returns/{ret.id}/forms/OUT/excel"
    book, made = workbook(api, url)
    rows = {r[0]: r for r in book.worksheets[0].iter_rows(values_only=True) if r[0]}
    assert rows["3.1(a)"][2] == "Outward taxable supplies - other than below" and rows["3.1(a)"][3] == 1000 and book.worksheets[1].sheet_state == "hidden" and book.worksheets[0].column_dimensions["A"].hidden
    assert api.post(url, made(), format="multipart").data == {"changes": [], "left": 0, "done": False}  # as it went out: nothing to do
    columns = [r for r in book.worksheets[0].iter_rows(values_only=True) if r[0] == "#0"][0]
    value, central = columns.index("Taxable value") if "Taxable value" in columns else 3, next(i for i, c in enumerate(columns) if c and "entral" in str(c))
    _, made = workbook(api, url, **{f"3.1(a)__{value + 1}": 2500.5, f"3.1(a)__{central + 1}": 225})
    seen = api.post(url, made(), format="multipart").data
    assert [(c["key"], c["old"], c["new"]) for c in seen["changes"]] == [("3.1(a).value", "1000.00", "2500.5"), ("3.1(a).cgst", "90.00", "225")] and not seen["done"] and GstFigure.objects.get(key="3.1(a).cgst").value == 90
    assert api.post(url, made(go="yes"), format="multipart").data["done"]
    assert dict(GstFigure.objects.values_list("key", "value"))["3.1(a).value"] == D("2500.50") and GstFigure.objects.get(key="3.1(a).cgst").value == 225
    assert api.get(f"/api/gst/returns/{ret.id}/forms/OUT").data["steps"]["undo"] == "Excel: 2 figures"
    undo(api, ret, "OUT")
    assert GstFigure.objects.get(key="3.1(a).value").value == 1000
    empty, _ = workbook(api, url + "?data=0")
    assert {r[0]: r for r in empty.worksheets[0].iter_rows(values_only=True) if r[0]}["3.1(a)"][3] is None


def test_b6_excel_of_a_form_refuses_what_is_not_its_own(make_reg, api):
    reg = make_reg()
    ret, later = opened(reg, "GSTR3B"), opened(reg, "GSTR3B", DAY(2025, 11, 1))
    url = "/api/gst/returns/{}/forms/{}/excel"
    _, made = workbook(api, url.format(ret.id, "OUT"), **{"3.1(a)__4": "abc"})
    say = lambda to, key="OUT": api.post(url.format(to.id, key), made(), format="multipart").data["detail"]  # noqa: E731
    assert "'abc' is not a number" in say(ret) and "not for November 2025" in say(later).replace("Nov 2025", "November 2025") and "of another table" in say(ret, "EXM")
    assert "not a workbook of this table" in api.post(url.format(ret.id, "OUT"), {"file": SimpleUploadedFile("t.csv", b"a,b,c")}, format="multipart").data["detail"]
    assert "Choose a file" in api.post(url.format(ret.id, "OUT"), {}, format="multipart").data["detail"]
    filed(ret)
    assert api.post(url.format(ret.id, "OUT"), made(go="yes"), format="multipart").status_code == 400 and api.get(url.format(ret.id, "OUT")).status_code == 200


def test_b6_excel_of_the_inter_state_table_and_of_gstr1a(make_reg, api, chief):
    reg = make_reg()
    old, new = opened(reg, "GSTR3B"), opened(reg, "GSTR3B", MAY)
    assert table(api, old, "IST")["blocks"][0]["excel"] and table(api, new, "IST")["blocks"][0]["excel"]
    assert on_screen(api, reg, OCT, "GSTR3B")["imports"] == []
    url = f"/api/gst/registrations/{reg.id}/excel?form=GSTR3B&on={{}}&table=IST"
    sheet = api.get(url.format("2025-10-31") + "&data=0")
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(sheet.content))
    page = book["3.2 Inter-state"]
    assert [c.value for c in page[3]] == ["Supplied to", "State of supply", "Total Taxable Value", "IGST"]
    page["A4"], page["B4"], page["C4"], page["D4"] = "Unregistered persons", "27 Maharashtra", 1000, 180
    out = io.BytesIO()
    book.save(out)
    send = lambda on: api.post(f"/api/gst/registrations/{reg.id}/imports", {"form": "GSTR3B", "on": on, "kind": "GST_EXCEL", "origin": "FILE", "table": "IST", "files": SimpleUploadedFile("t.xlsx", out.getvalue())}, format="multipart")  # noqa: E731
    r = send("2025-10-31")
    assert r.status_code == 201, r.data
    done = api.post(f"/api/gst/imports/{r.data['id']}/commit", {}, format="json")
    assert done.status_code == 200, done.data
    row = GstInterState.objects.get()
    assert (row.ret_id, row.place_of_supply, row.taxable_value, row.igst) == (old.id, "27", 1000, 180)
    r = send("2026-05-31")  # Stage 7G, E2: the table can be typed in every period. What is sent is another matter: test_gst_stage7g_tables.py
    assert r.status_code == 201 and api.post(f"/api/gst/imports/{r.data['id']}/commit", {}, format="json").status_code == 200
    assert GstInterState.objects.filter(ret=new).count() == 1
    sale(api, opened(reg, day=MAY))
    file_it(api, chief, opened(reg, day=MAY), DAY(2026, 6, 11))
    assert not on_screen(api, reg, MAY, "GSTR1A")["excel"]
    after = opened(reg, "GSTR1A", MAY)
    assert table(api, after, "B2B")["blocks"][0]["excel"] and on_screen(api, reg, MAY, "GSTR1A")["excel"]
    sheet = api.get(f"/api/gst/registrations/{reg.id}/excel?form=GSTR1A&on=2026-05-31&table=B2B&data=0")
    book = load_workbook(io.BytesIO(sheet.content))
    page, heads = book["B2B"], [c.value for c in book["B2B"][3]]
    for name, value in {"Invoice No.": "NEW1", "Invoice Date": dt.date(2026, 5, 20), "Tax Rate": 18, "Taxable value": 300}.items():
        page.cell(row=4, column=next(i for i, h in enumerate(heads) if h.startswith(name)) + 1, value=value)
    page.cell(row=4, column=next(i for i, h in enumerate(heads) if "GSTIN" in h) + 1, value=CUSTOMER)
    out = io.BytesIO()
    book.save(out)
    r = api.post(f"/api/gst/registrations/{reg.id}/imports", {"form": "GSTR1A", "on": "2026-05-31", "kind": "GST_EXCEL", "origin": "FILE", "table": "B2B", "files": SimpleUploadedFile("t.xlsx", out.getvalue())}, format="multipart")
    done = api.post(f"/api/gst/imports/{r.data['id']}/commit", {}, format="json")
    assert done.status_code == 200, done.data
    assert GstInvoice.objects.get(doc_no="NEW1").ret_id == after.id


def test_b6_the_purchases_against_gstr2b_go_out_to_excel(make_reg, api):
    from openpyxl import load_workbook

    from apps.gst.periods import MONTH, Period
    reg, month = make_reg(), Period.containing(MONTH, OCT)
    doc(reg, S2B, month, "P1", name="=1+1 Traders"), doc(reg, BOOKS, month, "P1", name="=1+1 Traders"), doc(reg, S2B, month, "C1", value=100, cgst=9, kind="CN")
    url = f"/api/gst/registrations/{reg.id}/reconciliation"
    assert api.get(f"{url}/excel?on={OCT}").status_code == 404  # nothing matched yet
    assert api.post(f"{url}?on={OCT}", {}, format="json").status_code == 200
    for view, origins, result in (("matched", ["GSTR-2B", "Books"], "Matched"), ("twob", ["GSTR-2B"], None)):
        r = api.get(f"{url}/excel?on={OCT}&view={view}")
        assert r.status_code == 200 and reg.gstin in r["Content-Disposition"]
        page = load_workbook(io.BytesIO(r.content)).active
        heads = [c.value for c in page[3]]
        held = [dict(zip(heads, (c.value for c in row), strict=True)) for row in page.iter_rows(min_row=4)]
        assert [x["From"] for x in held] == origins and (result is None or {x["Result"] for x in held} == {result})
        first = held[0]
        assert isinstance(first["Invoice Date"], dt.datetime)
        if view == "matched":
            assert (first["Supplier Name"], first["Taxable value"], first["Central Tax"]) == ("=1+1 Traders", 1000, 90) and page.cell(4, heads.index("Supplier Name") + 1).data_type == "s"  # a name, not a formula
        else:
            assert first["Taxable value"] == -100  # a credit note takes away
    other = Firm.objects.create(name="Another firm")
    assert api_of(User.objects.create_user("stranger6b", password="x", firm=other)).get(f"{url}/excel?on={OCT}").status_code == 404


def test_b6_no_code_at_all_is_not_every_code_right(make_reg, api):
    ret = opened(make_reg())
    add(api, ret, "B2B", doc_no="A1", counterparty_gstin=CUSTOMER, doc_date="2025-10-03", gst_rate=18, taxable_value=1000)  # no goods behind it
    held = api.get(f"/api/gst/returns/{ret.id}/hsn-check").data
    assert not held["ok"] and held["said"] == "There is no HSN code in the summary yet." and "1,000" in held["also"][0]


# ---------------------------------------------------------------- B7: footnotes and pending issues

def test_b7_numbers_and_who_cleared_it(make_reg, api, chief, reviewer, preparer):
    reg = make_reg()
    url = f"/api/gst/registrations/{reg.id}/remarks?on=2025-10-31&type=MONTH"
    say = lambda kind, text, who=api: who.post(url, {"kind": kind, "text": text}, format="json")  # noqa: E731
    assert say("FOOTNOTE", "Freight is billed separately").status_code == 201
    say("PENDING", "Invoice A7 is missing"), say("PENDING", "Ask for the export bill"), say("FOOTNOTE", "Second")
    held = api.get(url).data
    assert [(r["number"], r["text"]) for r in held["footnotes"]] == [(1, "Freight is billed separately"), (2, "Second")] and [r["number"] for r in held["pending"]] == [1, 2]
    one = held["pending"][0]
    assert (one["by"], one["cleared_at"], one["cleared_by"]) == (preparer.username, None, "")
    held = chief.patch(f"/api/gst/remarks/{one['id']}", {"cleared": True}, format="json").data
    done = held["pending"][0]
    assert done["cleared_by"] == reviewer.username and timezone.now() - done["cleared_at"] < dt.timedelta(minutes=5)
    api.patch(f"/api/gst/remarks/{one['id']}", {"cleared": True}, format="json")  # the first one stays on it
    assert GstRemark.objects.get(pk=one["id"]).cleared_by == reviewer
    assert on_screen(api, reg)["remarks"] == {"footnotes": 2, "pending": 2, "open": 1}
    assert "stays on record" in api.delete(f"/api/gst/remarks/{one['id']}").data["detail"] and "Open it again" in api.patch(f"/api/gst/remarks/{one['id']}", {"text": "x"}, format="json").data["detail"]
    api.patch(f"/api/gst/remarks/{one['id']}", {"cleared": False}, format="json")
    assert GstRemark.objects.get(pk=one["id"]).cleared_at is None and AuditLog.objects.filter(model="gst.GstRemark", field="cleared_by_id").exists() | AuditLog.objects.filter(model="gst.GstRemark", field="cleared_by").exists()
    assert "Only a pending issue" in api.patch(f"/api/gst/remarks/{held['footnotes'][0]['id']}", {"cleared": True}, format="json").data["detail"]


def test_b7_a_number_is_not_used_again_and_each_period_has_its_own(make_reg, api):
    reg = make_reg()
    url = f"/api/gst/registrations/{reg.id}/remarks"
    for text in ("one", "two"):
        held = api.post(url + "?on=2025-10-31", {"kind": "PENDING", "text": text}, format="json").data
    api.delete(f"/api/gst/remarks/{held['pending'][0]['id']}")
    held = api.post(url + "?on=2025-10-31", {"kind": "PENDING", "text": "three"}, format="json").data
    assert [r["number"] for r in held["pending"]] == [2, 3]
    assert api.get(url + "?on=2025-11-30").data["pending"] == [] and api.get(url + "?on=2026-03-31&type=YEAR").data["pending"] == []
    assert api.post(url + "?on=2025-10-31", {"kind": "PENDING", "text": "  "}, format="json").status_code == 400 and api.post(url + "?on=2025-10-31", {"kind": "X", "text": "y"}, format="json").status_code == 400
