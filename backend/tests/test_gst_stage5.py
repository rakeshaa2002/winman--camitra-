"""GST Stage 5G, by its acceptance checks (a) to (k): the annual returns, what the next year's returns still say about this
year, certification by year, and what follows on what."""
import datetime as dt
import hashlib
from decimal import Decimal as D

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.gst import annual, annual_checks, annual_screen, entries, registrations, screens, services, settings as ways, yearend
from apps.gst.adapters import Answer
from apps.gst.models import PROCESSED, QUEUED, GstCell, GstFigure, GstHsn, GstReturn, GstTurnover, GstYearAdjustment, GstYearDecision
from apps.gst.periods import YEAR, Period
from apps.gst.reading import reading

from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, key, make_reg, number_for, portal, sale, signed_in  # noqa: F401
from test_gst_stage1 import add, chief, filed, opened, type_in  # noqa: F401
from gst_files import upload as as_file
from test_gst_stage2 import post, start
from test_gst_stage3 import doc, ok  # noqa: F401
from test_gst_stage4 import step, to_processed, upload, with_amendments

pytestmark = pytest.mark.django_db
FY, YEAR_25 = "2024-25", DAY(2025, 3, 31)
OTHER = number_for("29", "AAACR5055K")


def invoice(api, ret, no, day, value=1000, rate=18, table="B2B", **more):
    party = {"counterparty_gstin": CUSTOMER} if table in ("B2B", "CDNR") else {}
    return add(api, ret, table, doc_no=no, doc_date=day.isoformat(), gst_rate=rate, taxable_value=value, **party, **more)


def note(api, ret, no, day, value, kind="C", rate=18):
    return add(api, ret, "CDNR", doc_no=no, counterparty_gstin=CUSTOMER, doc_date=day.isoformat(), note_type=kind, gst_rate=rate, taxable_value=value)


def gstr1(api, reg, year, month, *made, on=None):
    """GSTR-1 of a month with what `made` puts into it, filed."""
    ret = opened(reg, day=DAY(year, month, 1))
    for make in made:
        make(ret)
    return filed(ret, on)


def nine(reg, year=2024) -> GstReturn:
    return registrations.open_return(reg, "GSTR9", DAY(year, 4, 1))


def on_form(ret, key="") -> dict:
    """What the form says: {row: {column: value}} of one schedule, or of all with fixed rows."""
    ret = GstReturn.objects.get(pk=ret.pk)
    out = {}
    with reading():
        for s in annual.schedules(ret.form, ret.period_start):
            if s.kind == "FORM" and key in ("", s.key):
                for block in annual.form(ret, s.key)[1]:
                    out |= {r["key"]: {c: x["value"] or D(0) for c, x in r["cells"].items()} for r in block["rows"] if r.get("cells")}
    return out


def heads(value=0, igst=0, cgst=0, cess=0) -> dict:
    return {"value": D(value), "igst": D(igst), "cgst": D(cgst), "sgst": D(cgst), "cess": D(cess)}


def cell(api, ret, key, column, value=None, expect=200, convert=None):
    """Types a value, or (convert=True/False) turns a pink cell into an input and back."""
    s = next(x.schedule for x in annual.lines(ret.form, ret.period_start) if x.key == key)
    what = {"key": f"{key}.{column}", "value": value} if convert is None else {"convert": f"{key}.{column}", "on": convert}
    r = api.post(f"/api/gst/returns/{ret.id}/forms/{s}", what, format="json")
    assert r.status_code == expect, r.data
    return r.data


def confirm_all(api, ret, counts=None):
    url = f"/api/gst/returns/{ret.id}/next-year"
    rows = [r["source"] for r in ok(api.get(url))["rows"] if r["can"]]
    return ok(api.post(url, {"sources": rows, "counts": counts}, format="json")) if rows else None


@pytest.fixture
def two_years(make_reg, api):
    """FY 2024-25: two invoices, a credit note. FY 2025-26: one invoice, one note and one amendment about the year before, and
    one invoice of its own; December has an invoice of March that is too late."""
    reg = make_reg()
    gstr1(api, reg, 2024, 6, lambda r: invoice(api, r, "J-1", DAY(2024, 6, 5), 10000), lambda r: invoice(api, r, "J-2", DAY(2024, 6, 9), 5000))
    gstr1(api, reg, 2024, 7, lambda r: note(api, r, "C-1", DAY(2024, 7, 3), 1000))
    return reg


def later_returns(api, reg):
    gstr1(api, reg, 2025, 5, lambda r: invoice(api, r, "LATE-1", DAY(2025, 3, 20), 2000), lambda r: invoice(api, r, "NEW-1", DAY(2025, 5, 2), 7000), lambda r: note(api, r, "CN-MAR", DAY(2025, 3, 28), 500))
    gstr1(api, reg, 2025, 11, lambda r: invoice(api, r, "TOO-LATE", DAY(2025, 3, 30), 9000), on=DAY(2025, 12, 11))


# ---------------------------------------------------------------- (a) the window across the years

def test_a_what_was_declared_next_year_goes_into_tables_10_and_11_and_not_into_4(two_years, api):
    reg = two_years
    before = on_form(nine(reg), "B2B")
    assert before["4B"] == heads(15000, cgst=1350) and before["4I@4B"] == heads(1000, cgst=90) and before["T10@4B"] == heads()
    later_returns(api, reg)
    ret = nine(reg)
    now = on_form(ret, "B2B")
    assert {k: now[k] for k in ("4B", "4I@4B", "4J@4B", "4K@4B", "4L@4B")} == {k: before[k] for k in ("4B", "4I@4B", "4J@4B", "4K@4B", "4L@4B")}  # items 4 to 7 stay as they were
    assert now["T10@4B"] == heads(2000, cgst=180) and now["T11@4B"] == heads(500, cgst=45)
    assert now["net@4B"] == heads(15000 - 1000 + 2000 - 500, cgst=1350 - 90 + 180 - 45)
    assert now["payable@4B"] == {"igst": 0, "cgst": D(135), "sgst": D(135), "cess": 0}
    tax = on_form(ret, "TAX")
    assert (tax["14_cgst"]["payable"], tax["14_cgst"]["paid"]) == (D(135), 0)  # GSTR-3B of May is not filed here
    w = ok(api.get(f"/api/gst/returns/{ret.id}/whole"))
    tables = {t["title"]: {r["ref"]: r["cells"] for r in t["rows"]} for t in w["tables"]}
    assert [D(x["value"]) for x in (tables["Table 10"]["10"], tables["Table 11"]["11"], tables["Table 4"]["4N"])] == [2000, 500, 14000]


def test_a_only_the_returns_of_the_window_filed_in_time(two_years, api):
    reg = two_years
    later_returns(api, reg)  # November is outside April to October
    unfiled = opened(reg, day=DAY(2025, 8, 1))
    invoice(api, unfiled, "AUG-X", DAY(2025, 2, 2), 400)
    filed_late = opened(reg, day=DAY(2025, 9, 1))
    invoice(api, filed_late, "SEP-X", DAY(2025, 2, 3), 300)
    filed(filed_late, DAY(2025, 12, 5))  # after 30 November
    found = {x.name: x.standing for x in yearend.later(reg, FY)}
    names = {n.split()[-1] if " " in n else n: s for n, s in found.items()}
    assert "TOO-LATE" not in str(found) and "NEW-1" not in str(found)
    assert sorted(names.values()) == sorted([yearend.FOUND, yearend.FOUND, yearend.UNFILED, yearend.LATE])
    ret = nine(reg)
    assert on_form(ret, "B2B")["T10@4B"]["value"] == 2000
    warned = " ".join(x["text"] for x in annual_checks.findings(ret)[1])
    assert "Left out of tables 10 and 11" in warned and "after 30-11-2025" in warned


def test_a_an_amendment_counts_by_what_it_changes(two_years, api):
    reg = two_years
    ret = opened(reg, day=DAY(2025, 6, 1))
    with_amendments(api, ret)
    add(api, ret, "B2B", original_no="J-1", original_date="2024-06-05", doc_no="J-1", counterparty_gstin=CUSTOMER, doc_date="2024-06-05", gst_rate=18, taxable_value=12000)
    filed(ret)
    now = on_form(nine(reg), "B2B")
    assert now["T10@4B"] == heads(2000, cgst=180) and now["4B"]["value"] == 15000  # 12,000 less 10,000: the whole invoice is not declared twice


def test_a_the_list_is_confirmed_by_a_person_before_filing(two_years, api):
    reg = two_years
    later_returns(api, reg)
    ret = nine(reg)
    listed = ok(api.get(f"/api/gst/returns/{ret.id}/next-year"))
    assert listed["window"] == "Apr-Oct 2025, filed upto 30th Nov" and listed["unconfirmed"] == 2 and {r["table"] for r in listed["rows"]} == {"T10", "T11"}
    assert not GstYearDecision.objects.exists()  # looking changes nothing
    errors = annual_checks.findings(ret)[0]
    assert [e["code"] for e in errors] == ["unconfirmed"] and "2 transactions of FY 2024-25" in errors[0]["text"]
    with pytest.raises(BusinessRuleError, match="not confirmed"):
        filed(ret, DAY(2025, 12, 20))
    done = confirm_all(api, ret)
    assert done["unconfirmed"] == 0 and not annual_checks.findings(GstReturn.objects.get(pk=ret.pk))[0]
    assert GstYearDecision.objects.count() == 2 and AuditLog.objects.filter(model="gst.GstYearDecision").count() >= 2
    one = next(r for r in done["rows"] if r["table"] == "T11")
    left_out = ok(api.post(f"/api/gst/returns/{ret.id}/next-year", {"sources": [one["source"]], "counts": False}, format="json"))
    assert left_out["unconfirmed"] == 0 and on_form(ret, "B2B")["T11@4B"] == heads()


# ---------------------------------------------------------------- (b) the preceding year stays out of items 4 to 7

def test_b_a_transaction_of_the_year_before_cannot_reach_items_4_to_7(two_years, api):
    reg = two_years
    ret = nine(reg)
    url = f"/api/gst/returns/{ret.id}/adjustments/adj@4B"
    mine = {"line": "4B", "doc_date": "2024-03-30", "doc_no": "OLD-7", "reason": "Not declared anywhere", "taxable_value": 1000, "cgst": 90, "sgst": 90}
    r = api.post(url, mine, format="json")
    assert r.status_code == 400 and r.data["code"] == "preceding_year" and "FY 2023-24" in r.data["detail"] and "items 4, 5, 6 and 7" in r.data["detail"]
    r = api.post(url, {**mine, "doc_date": "2025-04-01"}, format="json")
    assert r.status_code == 400 and r.data["code"] == "next_year"
    ok(api.post(url, {**mine, "doc_date": "2024-04-01"}, format="json"), 201)
    now = on_form(ret, "B2B")
    assert now["adj@4B"] == heads(1000, cgst=90) and now["net@4B"]["value"] == 15000
    refused = cell(api, ret, "4B", "value", 99999, 400)  # the returns are the source: a plain figure would hide its date
    assert refused["code"] == "shut" and not GstFigure.objects.filter(ret=ret).exists()
    row = GstYearAdjustment.objects.get()
    assert api.patch(f"{url}/{row.id}", {"doc_date": "2023-12-01"}, format="json").status_code == 400
    assert api.delete(f"{url}/{row.id}").status_code == 200 and not GstYearAdjustment.objects.exists()


def test_b_what_the_returns_say_about_the_year_before_is_left_out(make_reg, api):
    reg = make_reg()
    gstr1(api, reg, 2024, 5, lambda r: invoice(api, r, "FEB-1", DAY(2024, 2, 20), 4000), lambda r: invoice(api, r, "MAY-1", DAY(2024, 5, 4), 1000))
    ret = nine(reg)
    assert on_form(ret, "B2B")["4B"]["value"] == 1000
    listed = ok(api.get(f"/api/gst/returns/{ret.id}/next-year"))
    assert [D(e["value"]) for e in listed["earlier"]] == [4000]
    assert "of the preceding financial year" in " ".join(x["text"] for x in annual_checks.findings(ret)[1])


# ---------------------------------------------------------------- (c) optional tables

def test_c_optional_tables_follow_the_year_behind_one_switch(make_reg, api):
    reg = make_reg()
    on = lambda ret: ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on={ret.period_end}&type=YEAR"))["forms"]  # noqa: E731
    ret = nine(reg)
    form = next(f for f in on(ret) if f["form"] == "GSTR9")
    keys = [s["key"] for s in form["schedules"]]
    assert form["optional_items"]["label"] == "Want to enter optional items?" and form["optional_items"]["on"] is False
    assert "DEM" not in keys and "OTH" not in keys and "HSN" in keys and "HSNI" not in keys and "ECO" in keys
    ok(api.post(f"/api/gst/returns/{ret.id}/options", {"optional_items": True}, format="json"))
    form = next(f for f in on(ret) if f["form"] == "GSTR9")
    assert {"DEM", "OTH", "HSNI"} <= {s["key"] for s in form["schedules"]} and form["optional_items"]["on"] is True
    names = {(y, s.key): s.optional for y in ("2018-19", "2020-21", "2021-22", "2024-25") for s in annual.schedules("GSTR9", Period.year(y).start)}
    assert names["2018-19", "HSN"] is True and names["2020-21", "HSN"] is True and names["2021-22", "HSN"] is False and ("2018-19", "ECO") not in names  # the same table, by the year
    assert all(s.ref for s in annual.schedules("GSTR9", ret.period_start) if s.kind != "VIEW")


def test_c_an_optional_row_that_is_not_shown_is_counted_where_the_form_puts_it(make_reg, api):
    reg = make_reg()
    lines = {x.key: x for x in annual.lines("GSTR9", DAY(2024, 4, 1)) if x.optional and x.folds_into}
    assert lines and all(x.folds_into in {y.key for y in annual.lines("GSTR9", DAY(2024, 4, 1))} for x in lines.values())
    ret = opened(reg, day=DAY(2024, 6, 1))
    invoice(api, ret, "J-1", DAY(2024, 6, 5), 10000)
    filed(ret)
    r = nine(reg)
    r.optional_items = True
    r.save()
    assert set(on_form(r, "ITC")) >= set(lines) & {x.key for x in annual.lines("GSTR9", r.period_start) if x.schedule == "ITC"}


# ---------------------------------------------------------------- (d) pink cells

def test_d_a_pink_cell_is_converted_and_never_typed_over(two_years, api):
    ret = nine(two_years)
    entries.pull_cells(ret, {"4B.value": D(15500), "4B.igst": D(0), "4B.cgst": D(1395), "4B.sgst": D(1395), "4B.cess": D(0)})
    data = ok(api.get(f"/api/gst/returns/{ret.id}/forms/B2B"))
    c = next(r for r in data["blocks"][0]["rows"] if r["key"] == "4B")["cells"]["value"]
    assert c["portal"] and c["editable"] is False and D(c["value"]) == 15500 and D(c["ours"]) == 15000 and c["can_convert"]
    refused = cell(api, ret, "4B", "value", 1, 400)
    assert "portal" in refused["detail"].lower() and GstCell.objects.get(ret=ret, key="4B.value").value == 15500
    cell(api, ret, "4B", "value", convert=True)
    assert GstCell.objects.get(ret=ret, key="4B.value").converted
    data = cell(api, ret, "4B", "value", 16000)
    c = next(r for r in data["blocks"][0]["rows"] if r["key"] == "4B")["cells"]["value"]
    assert D(c["value"]) == 16000 and c.get("converted") and c["editable"]
    log = AuditLog.objects.filter(model="gst.GstCell", record_id=str(GstCell.objects.get(ret=ret, key="4B.value").pk))
    assert log.filter(field="converted_at").exists() or "convert" in " ".join(f"{x.action} {x.note}" for x in log).lower(), list(log.values())
    assert log.filter(field="entered_value", new_value__startswith="16000").exists() and all(x.user_id for x in log if x.field == "entered_value")
    cell(api, ret, "4B", "value", convert=False)  # and back: the figure of the portal stands again
    assert on_form(ret, "B2B")["4B"]["value"] == 15500


# ---------------------------------------------------------------- (e) two requests

def test_e_the_return_and_its_hsn_are_two_requests_and_both_can_be_asked_early(make_reg, api, portal):
    ret = nine(make_reg())
    signed_in(ret.registration)
    portal.plays(ask=[Answer(QUEUED, "MAIN-1"), Answer(QUEUED, "HSN-1")])
    main, hsn = (services.start({"do": "fetch", "ret": ret.id, "dataset": d}, None)["done"] for d in ("MAIN", "HSN"))
    assert (main.reference, hsn.reference) == ("MAIN-1", "HSN-1") and main.dataset != hsn.dataset and min(main.poll_after, hsn.poll_after) > timezone.now()
    portal.plays(look=Answer(PROCESSED, "HSN-1", {"rows": [], "cells": {}}))
    r = api.post(f"/api/gst/requests/{hsn.id}/check", {}, format="json")  # long before the twenty minutes are over
    assert r.status_code == 200, r.data
    main.refresh_from_db(), hsn.refresh_from_db()
    assert (main.status, hsn.status) == (QUEUED, PROCESSED) and portal.calls == [("look", "HSN-1")]
    portal.plays(look=Answer(PROCESSED, "MAIN-1", {"cells": {"4B.value": "500", "4B.cgst": "45"}}))
    assert api.post(f"/api/gst/requests/{main.id}/check", {}, format="json").status_code == 200
    now = GstReturn.objects.get(pk=ret.pk)
    assert on_form(now, "B2B")["4B"]["value"] == 500 and now.lock() is None


# ---------------------------------------------------------------- (j), (k) what follows on what

def file_nine(api, reg, on=DAY(2025, 12, 20)):
    ret = nine(reg)
    confirm_all(api, ret)
    return filed(GstReturn.objects.get(pk=ret.pk), on, "AA290325000009Z")


def test_j_gstr9c_waits_for_gstr9(two_years, api):
    reg = two_years
    with pytest.raises(BusinessRuleError, match="GSTR-9") as e:
        registrations.open_return(reg, "GSTR9C", DAY(2024, 4, 1))
    assert "filed" in str(e.value) and not GstReturn.objects.filter(form="GSTR9C").exists()
    r = api.post(f"/api/gst/registrations/{reg.id}/returns", {"form": "GSTR9C", "on": "2025-03-31"}, format="json")
    assert r.status_code == 400, r.data
    screen = ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-03-31&type=YEAR"))
    form = next(f for f in screen["forms"] if f["form"] == "GSTR9C")
    assert form["start"]["can"] is False and "GSTR-9" in form["start"]["why"]
    file_nine(api, reg)
    c = registrations.open_return(reg, "GSTR9C", DAY(2024, 4, 1))
    assert c.pk and GstCell.objects.get(ret=c, key="5Q.value").value == 14000


def test_k_filing_gstr9_offers_the_next_two_and_the_pipeline_shows_who_waits(two_years, api):
    reg = two_years
    steps = {s["code"]: s for s in annual_screen.chain(reg, FY)}
    assert steps["GSTR9"]["state"] == "OPEN" and steps["GSTR9C"]["state"] == steps["DRC03"]["state"] == "BLOCKED" and steps["GSTR9C"]["waits"] == "GSTR9"
    later_returns(api, reg)
    ret = file_nine(api, reg)
    screen = ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-03-31&type=YEAR"))
    form = next(f for f in screen["forms"] if f["form"] == "GSTR9")
    assert [s["code"] for s in form["next_forms"]] == ["GSTR9C", "DRC03"]
    drc = form["next_forms"][1]
    assert drc["state"] == "OPEN" and D(drc["amount"]) > 0 and drc["action"] == "Make DRC-03"
    data = ok(api.get(f"/api/gst/annual-pipeline?fy={FY}"))
    row = next(r for r in data["rows"] if r["registration"] == reg.id)
    assert [s["state"] for s in row["steps"]][0] == "DONE" and data["counts"]["GSTR9"]["DONE"] == 1 and FY in data["years"]
    assert ret.frozen["for_9c"]["5Q.value"] == "15500.00"


def test_the_figures_stay_as_filed_whatever_happens_later(two_years, api, reviewer):
    reg = two_years
    ret = file_nine(api, reg)
    held = on_form(ret)
    later_returns(api, reg)
    assert on_form(ret) == held
    assert ret.lock()["code"] == "filed" and "revis" in ret.lock()["reason"]
    refused = api.post(f"/api/gst/returns/{ret.id}/forms/TAX", {"key": "19_cgst.payable", "value": 100}, format="json")
    assert refused.status_code in (400, 409)
    registrations.open_return(reg, "GSTR9C", DAY(2024, 4, 1))
    screens.not_filed(GstReturn.objects.get(pk=ret.pk), reviewer, "Entered here by mistake")
    ret.refresh_from_db()
    assert ret.filed_on is None and ret.frozen is None and on_form(ret, "B2B")["T10@4B"]["value"] == 2000


# ---------------------------------------------------------------- GSTR-9C

AUDITOR, FIRM = "ABCPK1234L", "AABFR5678Q"
BOTH = {"name": "R Kumar", "membership_no": "012345", "firm_name": "Rao & Kumar", "frn": "001234S", "firm_pan": FIRM, "pan": AUDITOR}


def certificate(pan="", name="R KUMAR", to=dt.timedelta(days=300), pem=False) -> bytes:
    """A certificate as a certifying authority would make it: the PAN is in the subject as SHA-256."""
    key_, now = ec.generate_private_key(ec.SECP256R1()), dt.datetime.now(dt.UTC)
    who = [x509.NameAttribute(NameOID.COMMON_NAME, name)] + ([x509.NameAttribute(NameOID.SERIAL_NUMBER, hashlib.sha256(pan.encode()).hexdigest())] if pan else [])
    made = (x509.CertificateBuilder().subject_name(x509.Name(who)).issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test Sub-CA 2022")])).public_key(key_.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=400)).not_valid_after(now + to).sign(key_, hashes.SHA256()))
    return made.public_bytes(serialization.Encoding.PEM if pem else serialization.Encoding.DER)


def typed(api, ret, value):
    """A GSTR-9 without any return behind it: the figures are entered."""
    for c, v in (("value", value), ("cgst", value * D("0.09")), ("sgst", value * D("0.09"))):
        cell(api, ret, "4B", c, v)


def nine_c(api, reg, year=2024, on=DAY(2025, 12, 20)) -> GstReturn:
    """The GSTR-9 of the year is filed, and its GSTR-9C opened."""
    ret = nine(reg, year)
    confirm_all(api, ret)
    filed(GstReturn.objects.get(pk=ret.pk), on, "AA290325000009Z")
    return registrations.open_return(reg, "GSTR9C", DAY(year, 4, 1))


def write(api, ret, key_, text):
    r = api.put(f"/api/gst/returns/{ret.id}/text", {"key": key_, "text": text}, format="json")
    assert r.status_code == 204, r.data


def party(api, ret, role, expect=200, **values):
    r = api.put(f"/api/gst/returns/{ret.id}/certification", {"role": role, "values": values}, format="json")
    assert r.status_code == expect, r.data
    return r.data


def attach(api, ret, role, raw, name="dsc.cer", expect=200):
    r = api.post(f"/api/gst/returns/{ret.id}/certificate", {"role": role, **upload(name, raw)}, format="multipart")
    assert r.status_code == expect, r.data
    return r.data


def paper(api, ret, code, raw=b"%PDF-1.4 balance", name="BS 2024.pdf", expect=201):
    r = api.post(f"/api/gst/returns/{ret.id}/supporting", {"code": code, **upload(name, raw)}, format="multipart")
    assert r.status_code == expect, r.data
    return r.data


def fill_party(api, ret, role):
    asked = next(p for p in ok(api.get(f"/api/gst/returns/{ret.id}/certification"))["parties"] if p["role"] == role)
    given = {f["name"]: {"pan": AUDITOR, "firm_pan": FIRM, "date": "20-12-2025"}.get(f["name"], BOTH.get(f["name"], "Something")) for f in asked["fields"]}
    return party(api, ret, role, **given)


def complete(api, ret, books=14000):
    """All that GSTR-9C needs, with nothing left over."""
    cell(api, ret, "5A", "value", books), cell(api, ret, "12A", "amount", 0)
    fill_party(api, ret, "FILED_BY")
    for d in ok(api.get(f"/api/gst/returns/{ret.id}/certification"))["documents"]:
        paper(api, ret, d["code"])


def errors_of(ret) -> list[str]:
    return [e["text"] for e in annual_checks.findings(GstReturn.objects.get(pk=ret.pk))[0]]


@pytest.fixture
def old_year(make_reg, api):
    """FY 2018-19, when an auditor certified GSTR-9C. The monthly returns of that year cannot be kept here: its GSTR-9 is typed."""
    reg = make_reg(since=DAY(2017, 7, 1))
    typed(api, nine(reg, 2018), 10000)
    return reg


def test_f_the_auditor_block_is_that_of_the_year(old_year, api):
    old = nine_c(api, old_year, 2018, DAY(2020, 1, 20))
    new = nine_c(api, old_year, 2024)
    a, b = (ok(api.get(f"/api/gst/returns/{r.id}/certification")) for r in (old, new))
    assert [p["role"] for p in a["parties"]] == ["SIGNED_BY", "FILED_BY"] and [p["role"] for p in b["parties"]] == ["FILED_BY"]
    labels = [f["label"] for f in a["parties"][0]["fields"]]
    assert "PAN of the person signing (PAN in DSC)" in labels and any("embership" in x for x in labels) and any("irm" in x and "PAN" in x for x in labels) and any("egistration" in x for x in labels)
    assert "Self-certified" in b["certification"] and party(api, new, "SIGNED_BY", 400, name="R Kumar")["code"] == "no_such_party"
    assert not any("uditor" in e for e in errors_of(new)) and any("uditor" in e or "certificate" in e for e in errors_of(old))


def test_f_the_pan_in_the_dsc_is_compared_before_the_upload(old_year, api, chief):
    ret = nine_c(api, old_year, 2018, DAY(2020, 1, 20))
    complete(api, ret, 10000)
    fill_party(api, ret, "SIGNED_BY")
    assert ["9R" in e or "certificate" in e for e in errors_of(ret)] == [True, True], errors_of(ret)  # without GSTR-1 there are no rates: table 9 is entered
    cell(api, ret, "9E", "value", 10000), cell(api, ret, "9E", "cgst", 900), cell(api, ret, "9E", "sgst", 900)
    assert ["certificate" in e for e in errors_of(ret)] == [True]  # only the certificate of the auditor is missing
    for raw, name in ((certificate("ZZZPZ9999Z"), "a.cer"), (certificate(), "b.cer"), (certificate(AUDITOR, to=-dt.timedelta(days=2)), "c.cer")):
        attach(api, ret, "SIGNED_BY", raw, name)
        assert len(errors_of(ret)) == 1, name
        refused = step(api, ret, "validate")
        assert refused["done"]["ok"] is False and "DSC" in str(refused["done"]["errors"]) or "ran out" in str(refused["done"]["errors"])
        assert step(api, ret, "upload", expect=400, understood=True)["code"] == "validation" and not ret.requests.exists()
    said = attach(api, ret, "SIGNED_BY", certificate(AUDITOR, pem=True), "d.pem")
    assert said["parties"][0]["certificate"]["matches"] is True and errors_of(ret) == [] and AUDITOR not in str(said["parties"][0]["certificate"])
    attach(api, ret, "FILED_BY", certificate("ABCPM4821K", "MEERA RAO"))
    assert errors_of(ret) == [] and step(api, ret, "validate")["done"]["ok"]


def test_f_a_private_key_is_never_taken_in(old_year, api):
    ret = nine_c(api, old_year, 2018, DAY(2020, 1, 20))
    raw = ec.generate_private_key(ec.SECP256R1()).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    assert attach(api, ret, "SIGNED_BY", raw, "key.pem", 400)["code"] == "private_key" and attach(api, ret, "SIGNED_BY", b"0", "mine.pfx", 400)["code"] == "private_key"
    assert attach(api, ret, "SIGNED_BY", b"hello", "x.cer", 400)["code"] == "not_a_certificate" and not ret.signatories.exists()


def test_the_documents_have_a_kind_a_number_and_a_size(two_years, api):
    ret = nine_c(api, two_years)
    codes = [d["code"] for d in ok(api.get(f"/api/gst/returns/{ret.id}/certification"))["documents"]]
    assert len(codes) == 2 and sum("is not attached" in e for e in errors_of(ret)) == 2
    assert paper(api, ret, codes[0], b"PK\x03\x04 a workbook", "bs.xlsx", 400)["code"] == "kind"
    assert paper(api, ret, codes[0], b"%PDF-" + b"0" * (5 * 1024 * 1024), expect=400)["code"] == "size"
    paper(api, ret, codes[0]), paper(api, ret, codes[0], b"\xff\xd8\xff\xe0 a photo", "page 2.jpg")
    assert paper(api, ret, codes[0], expect=400)["code"] == "files"
    held = ok(api.get(f"/api/gst/returns/{ret.id}/certification"))["documents"][0]["held"]
    got = api.get(f"/api/gst/returns/{ret.id}/supporting/{held[1]['id']}")
    assert got.status_code == 200 and got["Content-Type"] == "image/jpeg" and got["X-Content-Type-Options"] == "nosniff" and "attachment" in got["Content-Disposition"]
    assert api.delete(f"/api/gst/returns/{ret.id}/supporting/{held[1]['id']}").status_code == 200 and ret.supporting.count() == 1


def test_g_table_5_is_grouped_by_meaning_with_the_letters_of_the_form(two_years, api):
    ret = nine_c(api, two_years)
    ok(api.get(f"/api/gst/returns/{ret.id}/forms/TURN"))
    assert api.put(f"/api/gst/returns/{ret.id}/turnover-way", {"value": "itemised"}, format="json").status_code == 204
    data = ok(api.get(f"/api/gst/returns/{ret.id}/forms/TURN"))
    rows = data["blocks"][0]["rows"]
    said = [r.get("ref") or r["label"] for r in rows if r.get("kind") != "named"]  # a spare row under each 5O: Stage 7G, H6
    assert said == ["5A", "Additions:", "5B", "5C", "5D", "5F", "5J", "5M", "5N", "5O", "Deductions:", "5E", "5H", "5I", "5K", "5L", "5M", "5N", "5O", "5P", "5Q", "5R", "6"]
    assert data["blocks"][0]["ref_label"] == "9C Ref." and next(r for r in rows if r.get("ref") == "5Q")["cells"]["value"]["portal"]
    cell(api, ret, "5A", "value", 13000), cell(api, ret, "5O+", "value", 1500), cell(api, ret, "5E", "value", 500)
    assert on_form(ret, "TURN")["5P"]["value"] == 14000
    assert api.put(f"/api/gst/returns/{ret.id}/turnover-way", {"value": "single"}, format="json").status_code == 204
    said = [r.get("ref") or r["label"] for r in ok(api.get(f"/api/gst/returns/{ret.id}/forms/TURN"))["blocks"][0]["rows"] if r.get("kind") != "named"]
    assert "5B" not in said and said.count("5O") == 2 and "5E" in said  # what has a figure stays in sight
    assert ways.turnover_way(two_years.firm_id, two_years.client_id).value == "single"  # and the firm's next one begins like this


def test_h_a_difference_of_one_rupee_is_declared_with_its_reason(two_years, api, chief):
    ret = nine_c(api, two_years)
    complete(api, ret, 14001)
    now = on_form(ret)
    assert now["5R"]["value"] == -1 and now["7G"]["value"] == -1
    assert [e for e in errors_of(ret) if "5R" in e and "table 6 is missing" in e] and "does not have to be zero" in annual_checks.findings(ret)[0][0]["do"]
    asked = next(r for r in ok(api.get(f"/api/gst/returns/{ret.id}/forms/TURN"))["blocks"][0]["rows"] if r["key"] == "T6")
    assert asked["kind"] == "text" and asked["needed"]
    write(api, ret, "T6", "Round off"), write(api, ret, "T8", "Round off")
    left = errors_of(ret)
    if left:  # table 9: what GSTR-9 has at a rate is taken over, so nothing else can be open
        pytest.fail(str(left))
    assert step(api, ret, "validate")["done"]["ok"]
    asked = step(api, ret, "upload", expect=400)
    assert asked["code"] == "confirm" and "revis" in " ".join(asked["words"]).lower()
    step(api, ret, "upload", understood=True)
    step(api, ret, "answer", reference="9C-1", status=PROCESSED)
    step(api, ret, "summary"), step(chief, ret, "ready")
    step(api, ret, "file", filed_on="2025-12-22", arn="AA290325000010Z", understood=True)
    ret.refresh_from_db()
    assert ret.filed_on and on_form(ret)["5R"]["value"] == -1 and ret.texts.get(key="T6").text == "Round off"
    assert api.put(f"/api/gst/returns/{ret.id}/text", {"key": "T6", "text": "Other"}, format="json").status_code in (400, 409)


def test_i_5g_is_a_row_of_2017_18_only(make_reg, api):
    refs = {y: {x.ref for x in annual.lines("GSTR9C", Period.year(y).start) if x.schedule == "TURN"} for y in ("2017-18", "2018-19", "2019-20", "2024-25", "2025-26")}
    assert "5G" in refs["2017-18"] and not any("5G" in of for y, of in refs.items() if y != "2017-18")
    reg = make_reg(since=DAY(2017, 7, 1))
    typed(api, nine(reg, 2017), 1000)
    ret = nine_c(api, reg, 2017, DAY(2020, 1, 20))
    api.put(f"/api/gst/returns/{ret.id}/turnover-way", {"value": "itemised"}, format="json")
    row = next(r for r in ok(api.get(f"/api/gst/returns/{ret.id}/forms/TURN"))["blocks"][0]["rows"] if r.get("ref") == "5G")
    assert "April 2017 to June 2017" in row["label"]


# ---------------------------------------------------------------- filing GSTR-9, and what is paid after it

def test_gstr9_goes_its_way_by_hand_and_warns_before_the_set_off(two_years, api, chief):
    reg = two_years
    later_returns(api, reg)
    ret = nine(reg)
    refused = step(api, ret, "validate")["done"]
    assert refused["ok"] is False and "not confirmed" in refused["errors"][0]["text"]
    confirm_all(api, ret)
    cell(api, ret, "19_cgst", "payable", 200), cell(api, ret, "19_sgst", "payable", 200)
    assert on_form(ret, "TAX")["19_sgst"]["payable"] == 200 and on_form(ret, "TAX")["19_cgst"]["short"] == 200
    to_processed(api, ret, "R9")
    step(api, ret, "summary"), step(chief, ret, "ready")
    short = step(api, ret, "setoff", expect=400, understood=True)
    assert "late fee" in short["detail"].lower() or "cash" in short["detail"].lower()
    cell_ = api.post(f"/api/gst/returns/{ret.id}/forms/TAX", {"key": "19_cgst.ledger", "value": 200}, format="json")
    assert cell_.status_code in (200, 400, 409), cell_.data
    if cell_.status_code != 200:
        pytest.fail(f"the balance cannot be entered at the set-off: {cell_.data}")


def test_a_drc03_is_offered_with_what_the_annual_return_found(two_years, api, chief):
    reg = two_years
    later_returns(api, reg)
    ret = nine(reg)
    warned = " ".join(x["text"] for x in annual_checks.findings(ret)[1])
    file_nine(api, reg)
    assert "what was paid is not known" in warned and "no filed GSTR-3B of May 2025" in warned  # the year's own tax is not called unpaid: nobody here knows
    left = annual.still_to_pay(reg, FY)
    assert left["left"] == D(270) and left["breakup"]["cgst"] == {"tax": "135"}  # 180 less 45 for each half; no GSTR-3B of May has it
    step_ = next(s for s in annual_screen.chain(reg, FY) if s["code"] == "DRC03")
    assert step_["state"] == "OPEN" and "270" in step_["why"]


# ---------------------------------------------------------------- the yearly reconciliations, HSN, GSTR-4

def test_the_year_is_held_against_gstr2a_and_gstr2b_side_by_side(make_reg, api):
    reg = make_reg()
    year = Period.year(FY)
    both_ = Period.containing("MONTH", DAY(2024, 6, 1))
    doc(reg, "GSTR2B", both_, "A-1", day=DAY(2024, 6, 4)), doc(reg, "BOOKS", both_, "A-1", day=DAY(2024, 6, 4)), doc(reg, "GSTR2A", year, "A-1", day=DAY(2024, 6, 4))
    doc(reg, "GSTR2A", year, "LATE-9", day=DAY(2024, 8, 4)), doc(reg, "BOOKS", both_, "LATE-9", day=DAY(2024, 8, 4))  # the supplier filed late: only GSTR-2A has it
    ret = nine(reg)
    a, b = (ok(api.get(f"/api/gst/returns/{ret.id}/yearly/{k}")) for k in ("R2A", "R2B"))
    count = lambda d: {v["key"]: v["count"] for v in d["views"]}  # noqa: E731
    assert count(a) == {"PARTIALLY_MATCHED": 0, "TWOB_ONLY": 0, "BOOKS_ONLY": 0, "MATCHED": 2} and count(b)["BOOKS_ONLY"] == 1 and count(b)["MATCHED"] == 1
    assert (a["name"], b["name"]) == ("GSTR-2A", "GSTR-2B") and a["rows"][0]["sides"][0]["origin"] == "TWOB"
    shown = {s.key for s in annual.schedules("GSTR9", ret.period_start)}
    assert {"R2A", "R2B"} <= shown and "R2B" not in {s.key for s in annual.schedules("GSTR9", DAY(2018, 4, 1))}


def test_hsn_is_filled_from_the_returns_of_the_year(two_years, api):
    reg = two_years
    url = lambda ret: f"/api/gst/returns/{ret.id}/hsn-from-returns"  # noqa: E731
    nothing = api.post(url(nine(reg)), {}, format="json")
    assert nothing.status_code == 400 and "no HSN" in nothing.data["detail"]  # those invoices have no goods
    for m, value in ((8, 1000), (9, 500)):
        r = opened(reg, day=DAY(2024, m, 1))
        add(api, r, "HSN", hsn_code="9403", uqc="NOS", quantity=2, gst_rate=18, taxable_value=value, cgst=value * 9 / 100, sgst=value * 9 / 100)
        filed(r)
    add(api, nine(reg), "HSN", "HSN_OUT", hsn_code="8471", uqc="NOS", quantity=1, gst_rate=18, taxable_value=9)
    assert ok(api.post(url(nine(reg)), {}, format="json"))["rows"] == 1
    row = GstHsn.objects.get(ret=nine(reg))  # what was entered here by hand is replaced
    assert (row.hsn_code, row.quantity, row.taxable_value, row.cgst) == ("9403", 4, 1500, 135)


def test_hsn_of_the_year_has_digits_and_services_as_in_gstr1(make_reg, api):
    reg = make_reg(since=DAY(2017, 7, 1))
    ret = nine(reg)
    said = add(api, ret, "HSN", "HSN_OUT", hsn_code="94", uqc="NOS", quantity=1, gst_rate=18, taxable_value=9)["done"]["warnings"]
    assert "4 digits are needed" in said[0]
    refused = add(api, ret, "HSN", "HSN_OUT", 400, hsn_code="9403", quantity=1, gst_rate=18, taxable_value=9)
    assert "Unit of measurement" in refused["detail"]
    add(api, ret, "HSN", "HSN_OUT", hsn_code="998311", is_service="yes", quantity=5, gst_rate=18, taxable_value=9)
    held = GstHsn.objects.get(ret=ret, hsn_code="998311")
    assert held.uqc == "" and held.quantity == 0
    old = nine(reg, 2018)  # before April 2021 there was no such rule
    old.optional_items = True
    old.save()
    assert add(api, old, "HSN", "HSN_OUT", hsn_code="94", uqc="NOS", quantity=1, gst_rate=18, taxable_value=9)["done"]["warnings"] == []


def test_the_file_of_the_portal_is_read_with_the_names_it_is_written_with(two_years, api):
    """What goes out as a file comes back as the same figures, table 9 among them: then it is known what was paid."""
    from apps.gst import annual_file
    from apps.gst.adapters import Job
    reg = two_years
    ret = nine(reg)
    cell(api, ret, "9_cgst", "cash", 1260), cell(api, ret, "9_sgst", "by_sgst", 1260), cell(api, ret, "8E", "cgst", 7), cell(api, ret, "7H", "igst", 3)
    ret = GstReturn.objects.get(pk=ret.pk)
    held = on_form(ret)
    with reading():
        out = annual_file.gstr9(Job(gstin=reg.gstin, portal_code="032025", form="GSTR9"), ret)
    GstFigure.objects.filter(ret=ret).delete()
    imp = start(api, reg, "GSTR9_JSON", [as_file("9.json", out)], "GSTR9", "2025-03-31", "PORTAL")
    post(api, imp, "commit")
    now = on_form(GstReturn.objects.get(pk=ret.pk))
    for key_ in ("4B", "9_cgst", "9_sgst", "8E"):
        assert now[key_] == held[key_], key_
    assert annual.work(GstReturn.objects.get(pk=ret.pk)).paid_unknown() == []


def test_gstr4_has_its_four_schedules_and_the_turnover_of_the_year_before(make_reg, api):
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    ret = opened(reg, "GSTR4", DAY(2025, 4, 1))
    screen = ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on={ret.period_end}&type=YEAR"))
    form = next(f for f in screen["forms"] if f["form"] == "GSTR4")
    said = " | ".join(s["label"] for s in form["schedules"])
    assert "B2B" in said and "nregistered" in said or "URD" in said
    assert "mport of" in said and "utward" in said
    row = lambda: ok(api.get(f"/api/gst/returns/{ret.id}/forms/OUT4"))["blocks"][0]["rows"][0]  # noqa: E731
    assert row()["label"] == "Aggregate turnover of FY 2024-25" and row()["cells"]["value"]["value"] is None
    GstTurnover.objects.create(registration=reg, financial_year="2024-25", measure="AGGREGATE", amount=D("9000000"))
    assert D(row()["cells"]["value"]["value"]) == 9000000 and row()["cells"]["value"]["from"] == "the portal"


# ---------------------------------------------------------------- a year with everything in it

def test_a_full_year_is_added_up_with_a_bounded_number_of_questions(make_reg, api, django_assert_max_num_queries):
    reg = make_reg()
    for y, m in [(2024, m) for m in range(4, 13)] + [(2025, m) for m in range(1, 11)]:
        ret = opened(reg, day=DAY(y, m, 1))
        for n in range(3):
            entries.save_row(ret, "B2B", {"doc_no": f"I{y}{m}-{n}", "counterparty_gstin": CUSTOMER, "doc_date": f"{y}-{m:02d}-05", "place_of_supply": "29", "lines": [{"gst_rate": "18", "taxable_value": "1000"}]})
        filed(ret), filed(opened(reg, "GSTR3B", DAY(y, m, 1)))
    ret = nine(reg)
    assert on_form(ret, "B2B")["4B"]["value"] == 36000 and annual.work(ret).paid_unknown() == []
    with django_assert_max_num_queries(330):
        ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-03-31&type=YEAR"))
    with django_assert_max_num_queries(330):
        ok(api.get(f"/api/gst/returns/{ret.id}/forms/ITC"))
