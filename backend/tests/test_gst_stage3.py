"""GST Stage 3G, by its acceptance checks (a) to (m): GSTR-2B against the books, what counts of it, and where it goes."""
import calendar
import datetime as dt
from decimal import Decimal as D

import pytest

from apps.core.models import AuditLog
from apps.gst import figures, matching, reconcile, registrations
from apps.gst.models import (BOOKS, BOOKS_ONLY, DETAILS, MATCHED, NO, PARTLY, PENDING, TAX, TWOB, TWOB_ONLY, YES, GstInwardDocument, GstInwardDocumentLine, GstReconciliation, GstReconRow, GstReturn, GstSetting)
from apps.gst.periods import MONTH, QUARTER, YEAR, Period

from gst_files import upload
from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, key, make_reg, number_for, portal, sale, signed_in  # noqa: F401
from test_gst_stage1 import chief, type_in  # noqa: F401
from test_gst_stage2 import post, show, start

pytestmark = pytest.mark.django_db
RAJ, KUMAR = number_for("29", "AABCR1234E"), number_for("27", "AAECK9876Q")
S2B, S2A = "GSTR2B", "GSTR2A"


def month(m, y=2025) -> Period:
    return Period.containing(MONTH, DAY(y, m, 1))


def doc(reg, source, period, no="A-1", value=1000, cgst=90, sgst=None, igst=0, cess=0, day=None, gstin=CUSTOMER, name="Infosys Ltd", kind="INV", rc=False, state="29", itc="Y", **more) -> GstInwardDocument:
    sgst = cgst if sgst is None else sgst
    period = month(period) if isinstance(period, int) else period
    d = GstInwardDocument.objects.create(registration=reg, source=source, period_type=period.type, period_start=period.start, period_end=period.end, doc_kind=kind, supplier_gstin=gstin, supplier_name=name, doc_no=no, doc_date=day or period.start + dt.timedelta(days=4),
                                         place_of_supply=state, reverse_charge=rc, invoice_value=D(value) + D(str(cgst)) + D(str(sgst)) + D(str(igst)) + D(str(cess)), itc_available=itc if source == S2B else "", **more)
    GstInwardDocumentLine.objects.create(document=d, gst_rate=None if source == S2B else 18, taxable_value=value, igst=igst, cgst=cgst, sgst=sgst, cess=cess)
    return d


def both(reg, period, no="A-1", books=None, **more):
    """The same invoice on both sides; `books`: what is different there."""
    return doc(reg, S2B, period, no, **more), doc(reg, BOOKS, period, **{"no": no, **more, **(books or {})})


def worked(reg, m=4):
    return reconcile.start(reg, month(m) if isinstance(m, int) else m)


def rows(recon) -> dict:
    return {(r.origin, r.doc_no): r for r in recon.rows.all()}


def url(reg, m=4, tail="", view=""):
    end = month(m).end if isinstance(m, int) else m.end
    return f"/api/gst/registrations/{reg.id}/reconciliation{tail}?on={end}{'&view=' + view if view else ''}"


def ok(r, code=200):
    assert r.status_code == code, r.data
    return r.data


def go(api, reg, m=4, view=""):
    return ok(api.post(url(reg, m), {"view": view}, format="json"))


def say(api, reg, m, row, value, column="availability", expect=200, view=""):
    return ok(api.patch(url(reg, m), {"changes": [{"row": row, "column": column, "value": value}], "view": view}, format="json"), expect)


def step(data, key):
    return next(s for s in (*data["steps"], *data["views"]) if s["key"] == key)


# ---------------------------------------------------------------- matching

def test_a_half_a_rupee_is_nothing_at_one_and_a_tax_mismatch_at_nought(make_reg, api):
    reg = make_reg()
    both(reg, 4, books={"cgst": "90.50", "sgst": "90"})
    recon, _ = worked(reg)
    assert {r.status for r in recon.rows.all()} == {MATCHED} and recon.tolerance == 1 and all(r.mismatch_reason == "" and r.partner for r in recon.rows.all())
    data = ok(api.put(url(reg, tail="/tolerance"), {"scope": "client", "value": "0"}, format="json"))
    assert step(data, "partial")["count"] == 1 and step(data, "matched")["count"] == 0
    assert {(r.status, r.mismatch_reason) for r in recon.rows.all()} == {(PARTLY, TAX)} and rows(recon)[BOOKS, "A-1"].differs == ["cgst"]
    assert {r.origin for r in recon.rows.all()} == {TWOB, BOOKS}


@pytest.mark.parametrize("books, differs, reason", [
    ({"no": "a-1 "}, [], ""),  # capitals and spaces
    ({"no": "A1"}, ["doc_no"], DETAILS), ({"no": "A-001"}, ["doc_no"], DETAILS), ({"day": DAY(2025, 4, 9)}, ["doc_date"], DETAILS), ({"gstin": RAJ}, ["supplier_gstin"], DETAILS), ({"no": "XYZ"}, ["doc_no"], DETAILS), ({"kind": "DN"}, ["doc_kind"], DETAILS),
    ({"state": "27"}, ["place_of_supply"], DETAILS), ({"state": ""}, [], ""), ({"rc": True}, ["reverse_charge"], DETAILS), ({"cgst": 95}, ["cgst", "sgst"], TAX), ({"value": 1010}, ["taxable_value"], TAX), ({"cgst": 0, "igst": 180}, ["igst", "cgst", "sgst"], TAX),
    ({"cgst": 95, "day": DAY(2025, 4, 9)}, ["doc_date", "cgst", "sgst"], DETAILS), ({"name": "INFOSYS LIMITED"}, [], ""),
])
def test_a_partial_match_names_what_broke_it(make_reg, books, differs, reason):
    reg = make_reg()
    both(reg, 4, books=books)
    recon, _ = worked(reg)
    got = list(recon.rows.all())
    assert {r.status for r in got} == {PARTLY if reason else MATCHED} and all(r.differs == differs and r.mismatch_reason == reason for r in got)


def test_what_leaves_a_doubt_is_not_put_together(make_reg):
    reg = make_reg()
    doc(reg, S2B, 4, "P-1", day=DAY(2025, 4, 5)), doc(reg, S2B, 4, "P-2", day=DAY(2025, 4, 5)), doc(reg, BOOKS, 4, "Q-9", day=DAY(2025, 4, 5))  # which of the two is it?
    doc(reg, S2B, 4, "C-5", kind="CN", gstin=RAJ), doc(reg, BOOKS, 4, "C-5", gstin=RAJ)  # a credit note is not an invoice
    doc(reg, S2B, 4, "7", gstin=KUMAR, state="27", day=DAY(2025, 3, 30)), doc(reg, BOOKS, 4, "7", gstin=KUMAR, state="27", day=DAY(2025, 4, 2))  # the numbers begin again in April
    recon, _ = worked(reg)
    assert {r.status for r in recon.rows.all()} == {TWOB_ONLY, BOOKS_ONLY} and not recon.rows.exclude(partner=None).exists()


def test_two_with_the_same_number_go_by_the_amounts(make_reg):
    reg = make_reg()
    both(reg, 4, "7/25", gstin=RAJ, value=500, cgst=45), both(reg, 4, "7/25", gstin=CUSTOMER)
    doc(reg, S2B, 4, "N-1", kind="CN", value=100, cgst=9, day=DAY(2025, 4, 20)), doc(reg, BOOKS, 4, "MY-CN-4", kind="CN", value=100, cgst=9, day=DAY(2025, 4, 28))  # the client's own number for the note
    recon, _ = worked(reg)
    assert recon.rows.filter(status=MATCHED).count() == 4 and set(rows(recon)[BOOKS, "MY-CN-4"].differs) == {"doc_no", "doc_date"}


# ---------------------------------------------------------------- the tolerance and its scopes

def test_b_the_firm_says_it_for_every_client_and_one_client_for_itself(make_reg, client_meera, reviewer, api):
    from apps.core.models import Client
    reg = make_reg()
    boss = api_of(reviewer)
    ok(boss.put("/api/gst/settings?scope=firm", {"key": "recon_tolerance", "value": "5"}, format="json"))
    other = registrations.register(Client.objects.create(firm=client_meera.firm, name="Arun Traders", pan="AAECA1111B", date_of_birth=DAY(2010, 1, 1)), number_for("29", "AAECA1111B"), DAY(2024, 4, 1), "REGULAR", "")
    for r in (reg, other):
        both(r, 4, books={"cgst": "93"})
        data = go(api, r)
        assert (data["tolerance"]["value"], data["tolerance"]["scope"], data["tolerance"]["scope_label"]) == ("5", "firm", "firm setting") and step(data, "matched")["count"] == 1
    data = ok(api.put(url(reg, tail="/tolerance"), {"scope": "client", "value": "1"}, format="json"))
    assert (data["tolerance"]["value"], data["tolerance"]["scope"]) == ("1", "client") and step(data, "partial")["count"] == 1
    same = ok(api.get(url(other)))
    assert same["tolerance"]["scope"] == "firm" and step(same, "matched")["count"] == 1 and not same["stale"]
    of_return = ok(api.put(url(reg, tail="/tolerance"), {"scope": "return", "value": "3.50"}, format="json"))
    assert of_return["tolerance"]["scope"] == "return" and of_return["tolerance"]["value"] == "3.5" and step(of_return, "matched")["count"] == 1
    back = ok(api.put(url(reg, tail="/tolerance"), {"scope": "return", "value": None}, format="json"))
    assert back["tolerance"]["scope"] == "client" and [c["scope"] for c in back["tolerance"]["chain"]] == ["installation", "firm", "client"]
    assert api.put("/api/gst/settings?scope=firm", {"key": "recon_tolerance", "value": "9"}, format="json").status_code == 403  # a preparer does not change it for the firm
    for wrong in ("-1", "a", "0.005", "NaN"):
        assert api.put(url(reg, tail="/tolerance"), {"scope": "client", "value": wrong}, format="json").status_code == 400


def test_a_changed_setting_makes_the_page_match_again(make_reg, reviewer, api):
    reg = make_reg()
    both(reg, 4, books={"cgst": "93"})
    assert step(go(api, reg), "partial")["count"] == 1
    ok(api_of(reviewer).put("/api/gst/settings?scope=firm", {"key": "recon_tolerance", "value": "5"}, format="json"))
    data = ok(api.get(url(reg)))
    assert data["stale"] and step(data, "partial")["count"] == 1  # looking at it changes nothing
    assert step(go(api, reg), "matched")["count"] == 1
    held = next(r for r in ok(api.get(f"/api/gst/settings?scope=client&client={reg.client_id}"))["rows"] if r["key"] == "recon_tolerance")
    assert held["label"] == "Ignore Tax difference up to Rs." and held["value"] == "5" and held["own"] is None and held["kind"] == "amount" and held["inherited"]["scope_label"] == "firm setting"


# ---------------------------------------------------------------- the four steps

def four(reg, m=4):
    both(reg, m, "M-1"), both(reg, m, "P-1", books={"cgst": 100}), doc(reg, S2B, m, "T-1", gstin=RAJ, name="Raj Traders"), doc(reg, BOOKS, m, "B-1", gstin=KUMAR, name="Kumar", state="27")


def test_c_and_d_each_step_has_its_own_rows_and_words(make_reg, api):
    reg = make_reg()
    four(reg)
    data = go(api, reg)
    assert [(s["number"], s["key"], s["label"], s["count"]) for s in data["steps"]] == [(1, "partial", "Partially Matched", 1), (2, "twob", "2B only (Not in Books)", 1), (3, "books", "Books only (Not in 2B)", 1), (4, "matched", "Matched", 1)]
    assert [s["says"] for s in data["steps"]] == [
        "Step 1: these rows match only in part. Correct the books, or ask the seller for an amendment. Fill 'ITC Availability' too.",
        "Step 2: the books have no such invoice. Check it and fill 'ITC Availability'.",
        "Step 3: GSTR-2B has no such invoice. Check it, correct it, or fill 'ITC Availability'.",
        "Step 4: these rows of the books match GSTR-2B. Check them and fill 'ITC Availability'."]
    assert data["view"] == "partial"
    expected = {"partial": [(TWOB, "P-1", PARTLY), (BOOKS, "P-1", PARTLY)], "twob": [(TWOB, "T-1", TWOB_ONLY)], "books": [(BOOKS, "B-1", BOOKS_ONLY)], "matched": [(TWOB, "M-1", MATCHED), (BOOKS, "M-1", MATCHED)]}
    for view, there in expected.items():
        got = ok(api.get(url(reg, view=view)))
        assert [(r["origin"], r["cells"]["doc_no"], r["status"]) for r in got["rows"]] == there and got["says"] == step(data, view)["says"]
        assert [r["open"] for r in got["rows"]] == ([False, True] if len(there) == 2 else [True])  # one answer for a pair, on the row of the books
    pair = ok(api.get(url(reg, view="partial")))["rows"]
    assert pair[1]["reason"] == TAX and pair[1]["differs"] == ["cgst", "sgst"] and "amendment" in pair[1]["remedy"]
    assert ok(api.get(url(reg, view="available")))["view"] == "available"


def test_the_button_goes_by_what_is_there(make_reg, api):
    reg = make_reg()
    form = lambda: next(f for f in ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-04-30"))["forms"] if f["form"] == S2B)["reconcile"]  # noqa: E731
    assert (form()["action"], form()["label"], form()["fetched"]) == ("FETCH", "Download GSTR-2B", None)
    assert api.post(url(reg), {}, format="json").data["code"] == "not_fetched"
    assert ok(api.get(url(reg)))["action"] == "FETCH" and not GstReconciliation.objects.exists()
    doc(reg, S2B, 4)
    assert (form()["action"], form()["label"], form()["begun"]) == ("RECONCILE", "Reconcile", False)
    go(api, reg)
    assert form()["begun"] and [c["count"] for c in form()["counts"]] == [0, 1, 0, 0]


# ---------------------------------------------------------------- ITC Availability

def heads(summary, key) -> dict:
    """One row of the summary under the purchases, per kind of tax."""
    return {k: D(v) for k, v in next(r for r in summary["rows"] if r["key"] == key)["values"].items()}


def test_g_h_and_i_what_counts_and_what_does_not(make_reg, api):
    reg = make_reg()
    four(reg)
    data = go(api, reg, view="available")
    s = data["summary"]
    # books without an answer count: M-1 90, P-1 100, B-1 90. T-1 is only in GSTR-2B and does not
    assert heads(s, "per_2b")["cgst"] == 270 and heads(s, "books")["cgst"] == 280 and heads(s, "only_2b")["cgst"] == 0 and heads(s, "difference")["cgst"] == -10
    assert [r["label"] for r in s["rows"]] == ["As per 2B", "As per Books (Revised purchase register)", "ITC in Books rows^", "ITC in '2B only' rows", "Difference"] and s["footnote"] == "^ Includes rows where 'ITC Availability' is not updated" and s["unanswered"] == 3
    assert s["defaults"] == ["A Books row with 'ITC Availability' blank is included in ITC Available.", "A GSTR-2B row with 'ITC Availability' blank is not included."]
    assert {r["cells"]["doc_no"] for r in data["rows"]} == {"M-1", "P-1", "B-1"}
    of = rows(reconcile.find(reg, month(4)))
    say(api, reg, 4, of[TWOB, "T-1"].pk, "Yes")
    s = say(api, reg, 4, of[BOOKS, "M-1"].pk, "40", "cgst", view="available")["summary"]  # only a part of it; the other half goes with it
    for h in ("cgst", "sgst"):
        assert heads(s, "books")[h] == 40 + 100 + 90 and heads(s, "only_2b")[h] == 90
    for h in ("igst", "cgst", "sgst", "cess"):
        assert heads(s, "per_2b")[h] - heads(s, "books")[h] - heads(s, "only_2b")[h] == heads(s, "difference")[h] == sum(D(p["values"][h]) for p in s["parts"])
        assert D(s["total"]["values"][h]) == heads(s, "books")[h] + heads(s, "only_2b")[h]
    row = rows(reconcile.find(reg, month(4)))[BOOKS, "M-1"]
    assert (row.availability, row.claim_cgst, row.claim_sgst, row.claim_igst) == (YES, 40, 40, None)
    assert "only Rs 90.00" in say(api, reg, 4, row.pk, "91", "cgst", 400)["detail"]
    say(api, reg, 4, row.pk, "No")
    data = ok(api.get(url(reg, view="not_available")))
    assert [r["cells"]["doc_no"] for r in data["rows"]] == ["M-1"] and "itc_cgst" not in data["rows"][0]["cells"] and heads(data["summary"], "books")["cgst"] == 190
    say(api, reg, 4, row.pk, "Yes")
    assert rows(reconcile.find(reg, month(4)))[BOOKS, "M-1"].claim_cgst is None  # a new Yes is the whole credit
    say(api, reg, 4, of[BOOKS, "B-1"].pk, "Pending"), say(api, reg, 4, of[TWOB, "T-1"].pk, "")
    assert {r["cells"]["doc_no"] for r in ok(api.get(url(reg, view="pending")))["rows"]} == {"B-1"}
    assert say(api, reg, 4, of[TWOB, "M-1"].pk, "Yes", expect=400)["detail"].endswith("answer this on the row of the books below it.")
    assert say(api, reg, 4, row.pk, "Maybe", expect=400) and say(api, reg, 4, row.pk, "5", "taxable_value", 400) and say(api, reg, 4, 0, "Yes", expect=404)
    log = ok(api.get(url(reg, tail="/log")))
    assert any(x["column"] == "ITC Availability" and (x["old"], x["new"]) == ("Yes", "No") and x["what"].startswith("M-1") and x["user"] for x in log)


def test_credit_notes_are_taken_off_and_the_rest_has_its_own_line(make_reg, api):
    reg = make_reg()
    both(reg, 4, "A-1", value=10000, cgst=900), both(reg, 4, "CN-1", kind="CN", value=1000, cgst=90), both(reg, 4, "R-1", rc=True, value=2000, cgst=180)
    doc(reg, S2B, 4, "9911", kind="BOE", gstin="", name="Import of goods", cgst=0, igst=700, state=""), doc(reg, S2B, 4, "ISD-1", kind="ISD", value=0, cgst=33, state="")
    doc(reg, S2B, 4, "CN-2", kind="CN", value=100, cgst=9), doc(reg, S2B, 4, "BAD", cgst=50, itc="N", itc_reason="The supplier filed after the last day for taking the credit")
    recon, _ = worked(reg)
    data = go(api, reg, view="twob")
    notes = {r["cells"]["doc_no"]: " ".join(r["notes"]) for r in data["rows"]}
    assert "too much credit is taken" in notes["CN-2"] and "not available: The supplier filed after" in notes["BAD"] and next(r for r in data["rows"] if r["cells"]["doc_no"] == "CN-2")["cells"]["cgst"] == "-9.00"
    data = ok(api.patch(url(reg), {"blank": "Yes", "view": "twob"}, format="json"))
    assert data["filled"] == 4
    n = reconcile.totals(recon)
    assert n["lines"]["4(A)(1)"]["igst"] == 700 and n["lines"]["4(A)(3)"]["cgst"] == 180 and n["lines"]["4(A)(4)"]["cgst"] == 33 and n["lines"]["4(A)(5)"]["cgst"] == 900 - 90 - 9 + 50
    assert n["per_2b"]["cgst"] == 900 - 90 + 180 + 33 - 9 and n["difference"]["cgst"] == -50 and [p["key"] for p in n["parts"]] == ["barred"]


def test_blank_rows_are_answered_together(make_reg, api):
    reg = make_reg()
    for i in range(3):
        both(reg, 4, f"M-{i}")
    go(api, reg)
    row = rows(reconcile.find(reg, month(4)))[BOOKS, "M-1"]
    say(api, reg, 4, row.pk, "No")
    data = ok(api.patch(url(reg), {"blank": "YES", "view": "matched"}, format="json"))
    assert data["filled"] == 2 and step(data, "matched")["open"] == 0
    assert sorted(r.availability for r in GstReconRow.objects.filter(origin=BOOKS)) == [NO, YES, YES] and not GstReconRow.objects.filter(origin=TWOB).exclude(availability="").exists()


# ---------------------------------------------------------------- pending

def test_e_and_f_a_pending_row_comes_again_and_says_since_when(make_reg, api):
    reg = make_reg()
    doc(reg, BOOKS, 4, "LATE", gstin=RAJ, name="Raj Traders"), doc(reg, S2B, 4, "OTHER")
    go(api, reg)
    say(api, reg, 4, rows(reconcile.find(reg, month(4)))[BOOKS, "LATE"].pk, "Pending")
    doc(reg, S2B, 5, "MAY-1")
    form = next(f for f in ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-05-31"))["forms"] if f["form"] == S2B)["reconcile"]
    assert form["waiting"] == 1
    data = go(api, reg, 5, "books")
    assert data["told"] == ["'ITC Availability' with 'Pending' rows has been successfully imported from previous month. Please check!"] == [data["brought"]["text"]]
    row = data["rows"][0]
    assert (row["cells"]["doc_no"], row["cells"]["availability"], row["cells"]["pending_from"]) == ("LATE", PENDING, "April 2025") and heads(data["summary"], "books")["cgst"] == 0
    assert next(c["label"] for c in data["columns"] if c["name"] == "pending_from") == "Pending row B/F from"
    for m in (6, 7, 8):
        doc(reg, S2B, m, f"M{m}")
        data = go(api, reg, m, "books")
        assert data["rows"][0]["cells"]["pending_from"] == "April 2025" and data["rows"][0]["cells"]["availability"] == PENDING
    assert go(api, reg, 8)["told"] == []  # told once, when they come
    # the supplier declares it in August: the pair is found, and its credit is taken then
    doc(reg, S2B, 8, "LATE", gstin=RAJ, name="Raj Traders", day=DAY(2025, 4, 5))
    data = go(api, reg, 8, "matched")
    assert [(r["origin"], r["cells"]["pending_from"]) for r in data["rows"]] == [(TWOB, "April 2025"), (BOOKS, "April 2025")]
    s = say(api, reg, 8, data["rows"][1]["id"], "Yes")["summary"]
    assert heads(s, "books")["cgst"] == 90
    # decided in August: it cannot be decided a second time in April
    april = rows(reconcile.find(reg, month(4)))[BOOKS, "LATE"]
    assert say(api, reg, 4, april.pk, "Yes", expect=400)["code"] == "decided_later"


def test_a_pending_pair_comes_over_as_a_pair(make_reg, api):
    reg = make_reg()
    both(reg, 4, "GOODS", books={"cgst": 95})
    go(api, reg)
    say(api, reg, 4, rows(reconcile.find(reg, month(4)))[BOOKS, "GOODS"].pk, "Pending")
    doc(reg, S2B, 5, "X")
    data = go(api, reg, 5, "partial")
    assert [(r["origin"], r["cells"]["availability"], r["cells"]["pending_from"]) for r in data["rows"]] == [(TWOB, "", "April 2025"), (BOOKS, PENDING, "April 2025")]
    assert D(data["summary"]["rows"][0]["values"]["cgst"]) == 90  # as per 2B of May: X only
    data = say(api, reg, 5, data["rows"][1]["id"], "Yes")
    assert {p["key"]: D(p["values"]["cgst"]) for p in data["summary"]["parts"]} == {"undecided": 90, "brought": -95}


def test_the_supplier_corrects_and_the_correction_is_taken(make_reg, api):
    reg = make_reg()
    both(reg, 4, "Z-1", cgst=80, books={"cgst": 90})
    go(api, reg)
    say(api, reg, 4, rows(reconcile.find(reg, month(4)))[BOOKS, "Z-1"].pk, "Pending")
    doc(reg, S2B, 5, "Z-1", day=DAY(2025, 4, 5), amended=True, original_no="Z-1", original_date=DAY(2025, 4, 5))
    data = go(api, reg, 5, "matched")
    assert [r["cells"]["doc_kind"] for r in data["rows"]] == ["Invoice (amended)", "Invoice"] and sum(s["count"] for s in data["steps"]) == 1  # the first version is gone from here


def test_a_change_of_mind_goes_through_to_the_later_months(make_reg, api):
    reg = make_reg()
    doc(reg, S2B, 4, "N-1"), doc(reg, S2B, 5, "N-2"), doc(reg, S2B, 6, "N-3")
    for m in (4, 5, 6):
        go(api, reg, m)
    april = rows(reconcile.find(reg, month(4)))[TWOB, "N-1"]
    say(api, reg, 4, april.pk, "Pending")
    for m in (5, 6):  # opened already, so it comes when it is asked for (Stage 6G, E4)
        assert (TWOB, "N-1") not in rows(reconcile.find(reg, month(m))) and ok(api.get(url(reg, m)))["waiting"] == 1
        ok(api.post(url(reg, m, "/pending"), {}, format="json"))
    assert rows(reconcile.find(reg, month(6)))[TWOB, "N-1"].pending_from == DAY(2025, 4, 30)
    june = rows(reconcile.find(reg, month(6)))[TWOB, "N-1"]
    say(api, reg, 6, june.pk, "Yes")
    for m, row in ((4, april), (5, rows(reconcile.find(reg, month(5)))[TWOB, "N-1"])):
        assert say(api, reg, m, row.pk, "No", expect=400)["code"] == "decided_later"
    say(api, reg, 6, june.pk, "Pending"), say(api, reg, 4, april.pk, "Yes")
    assert (TWOB, "N-1") not in rows(reconcile.find(reg, month(5))) and (TWOB, "N-1") not in rows(reconcile.find(reg, month(6)))


def test_what_was_only_in_2b_is_booked_later(make_reg, api):
    reg = make_reg()
    doc(reg, S2B, 4, "NB-1")
    go(api, reg)
    say(api, reg, 4, rows(reconcile.find(reg, month(4)))[TWOB, "NB-1"].pk, "Pending")
    doc(reg, S2B, 5, "Q"), doc(reg, BOOKS, 5, "NB-1", day=DAY(2025, 4, 5))
    data = go(api, reg, 5, "matched")
    assert [(r["origin"], r["cells"]["availability"], r["cells"]["pending_from"]) for r in data["rows"]] == [(TWOB, "", "April 2025"), (BOOKS, PENDING, "April 2025")]
    say(api, reg, 5, data["rows"][1]["id"], "Yes")
    assert rows(reconcile.start(reg, month(5))[0])[BOOKS, "NB-1"].availability == YES  # matching again does not bring Pending back
    doc(reg, S2B, 6, "R")
    assert not go(api, reg, 6)["told"]


def test_booked_in_one_month_and_declared_in_the_next(make_reg, api):
    """Left without an answer, the books of April took the credit. In May the row of GSTR-2B says so."""
    reg = make_reg()
    doc(reg, BOOKS, 4, "TWICE"), doc(reg, S2B, 4, "X", cgst=7), doc(reg, S2B, 5, "TWICE", day=DAY(2025, 4, 5))
    assert "not allowed yet (rule 36(4))" in " ".join(go(api, reg, 4, "books")["rows"][0]["notes"])
    assert "Also in the purchases of Apr 2025. Its credit was taken there." in go(api, reg, 5, "twob")["rows"][0]["notes"]


# ---------------------------------------------------------------- into GSTR-3B

def reconciled_row(ret):
    ret.refresh_from_db()
    return next(r for r in figures.form(ret, "ITC")[1][0]["rows"] if r["key"] == "reconciled")


def test_j_the_result_is_a_row_of_the_return(make_reg, api):
    reg = make_reg()
    four(reg)
    doc(reg, S2B, 4, "9911", kind="BOE", gstin="", name="Import of goods", cgst=0, igst=700, state="")
    go(api, reg)
    ret = registrations.open_return(reg, "GSTR3B", DAY(2025, 4, 1))
    before = reconciled_row(ret)
    assert before["cells"]["cgst"]["value"] is None and before["label"] == "Net ITC Available (after reconciliation)" and "is not completed yet" in before["note"]
    data = ok(api.post(url(reg, tail="/complete"), {}, format="json"))
    assert data["completed_at"] and data["return"]["id"] == ret.id
    row = reconciled_row(ret)
    assert row["cells"]["cgst"]["value"] == 280 and row["label"] == "Net ITC Available (after reconciliation)" and row["note"].startswith("GSTR-2B vs Books, Apr 2025, GSTR-2B fetched on ") and "3 rows of the books where 'ITC Availability' is not updated" in row["note"]
    say(api, reg, 4, rows(reconcile.find(reg, month(4)))[TWOB, "T-1"].pk, "Yes"), say(api, reg, 4, rows(reconcile.find(reg, month(4)))[TWOB, "9911"].pk, "Yes")
    assert reconciled_row(ret)["cells"]["cgst"]["value"] == 370 and reconciled_row(ret)["cells"]["igst"]["value"] == 700  # it changes with it
    form = {r["key"]: r["cells"] for r in ok(api.get(f"/api/gst/returns/{ret.id}/forms/ITC"))["blocks"][0]["rows"]}
    assert form["4(A)(5)"]["cgst"]["value"] == "370.00" and form["4(A)(5)"]["cgst"]["from"] == "the reconciliation with GSTR-2B" and form["4(A)(1)"]["igst"]["value"] == "700.00" and form["4(C)"]["cgst"]["value"] == "370.00"
    assert figures.set_off(figures.Sheet(ret))["current"]["cgst"] == 370  # and it is what the tax is set off with
    type_in(api, ret, "ITC", **{"4(A)(5).cgst": "300"})
    said = [i["text"] for i in ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-04-30"))["issues"]]
    assert any("typed over" in t and "Rs 70" in t for t in said)
    ok(api.delete(url(reg, tail="/complete")))
    assert reconciled_row(ret)["cells"]["cgst"]["value"] is None and figures.itc_net(figures.Sheet(ret))["igst"] == 0


def test_a_filed_return_keeps_its_reconciliation(make_reg, api):
    reg = make_reg()
    four(reg)
    go(api, reg), ok(api.post(url(reg, tail="/complete"), {}, format="json"))
    pend = rows(reconcile.find(reg, month(4)))[BOOKS, "B-1"]
    say(api, reg, 4, pend.pk, "Pending")
    GstReturn.objects.filter(registration=reg, form="GSTR3B").update(filed_on=DAY(2025, 5, 20))
    doc(reg, BOOKS, 4, "NEW")
    data = go(api, reg)
    assert data["lock"]["code"] == "filed" and sum(s["count"] for s in data["steps"]) == 4
    for bad in (lambda: say(api, reg, 4, pend.pk, "Yes", expect=400), lambda: ok(api.delete(url(reg, tail="/complete")), 400), lambda: ok(api.put(url(reg, tail="/tolerance"), {"scope": "return", "value": "3"}, format="json"), 400)):
        assert bad()["code"] == "locked"
    doc(reg, S2B, 5, "X")
    data = go(api, reg, 5, "books")
    assert data["rows"][0]["cells"]["pending_from"] == "April 2025"
    # the books are corrected from May on: April stays as it was filed, and the row is not lost
    body = ok(api.get(url(reg, 5, f"/rows/{data['rows'][0]['id']}/purchase")))["purchase"]
    data = ok(api.patch(url(reg, 5, f"/rows/{data['rows'][0]['id']}/purchase"), {**body, "doc_no": "B-1A", "view": "books"}, format="json"))
    assert [r["cells"]["doc_no"] for r in data["rows"]] == ["B-1A"] and data["rows"][0]["cells"]["availability"] == PENDING and (BOOKS, "B-1") in rows(reconcile.find(reg, month(4)))
    say(api, reg, 5, data["rows"][0]["id"], "Yes")
    assert [(r.doc_no, r.availability) for r in reconcile.start(reg, month(5))[0].rows.filter(origin=BOOKS)] == [("B-1A", YES)]


def file_2b(reg, *invoices, made="14-05-2025", period="042025"):
    return upload("2b.json", {"data": {"gstin": reg.gstin, "rtnprd": period, "gendt": made, "docdata": {"b2b": [{"ctin": CUSTOMER, "trdnm": "Infosys Ltd", "inv": [
        {"inum": no, "typ": "R", "dt": "05-04-2025", "val": 1180, "pos": "29", "rev": "N", "itcavl": "Y", "txval": 1000, "cgst": tax, "sgst": tax} for no, tax in invoices]}]}}})


def fetch(api, reg, *invoices, expect=200, **more):
    imp = start(api, reg, "GSTR2B_JSON", [file_2b(reg, *invoices, **more)], S2B, origin="PORTAL")
    going = show(api, imp)["going"]
    return post(api, imp, "commit", overwrite=True, clear=True, confirm=going["confirm"])


def test_k_fetching_again_keeps_the_decisions(make_reg, api):
    reg = make_reg()
    doc(reg, BOOKS, 4, "A-1")
    fetch(api, reg, ("A-1", 90), ("A-2", 50), ("A-3", 20))
    data = go(api, reg)
    today = dt.date.today()
    assert f"GSTR-2B fetched on {today:%d-%m-%Y}" in data["fetched_said"] and data["fetched_said"].endswith("made by the portal on 14-05-2025") and data["fetched"]["count"] == 3
    of = rows(reconcile.find(reg, month(4)))
    say(api, reg, 4, of[BOOKS, "A-1"].pk, "70", "cgst"), say(api, reg, 4, of[TWOB, "A-2"].pk, "Yes"), say(api, reg, 4, of[TWOB, "A-3"].pk, "Pending")
    assert show(api, start(api, reg, "GSTR2B_JSON", [file_2b(reg, ("A-1", 90))], S2B, origin="PORTAL"))["defaults"] == {"overwrite": True, "clear": True}
    done = fetch(api, reg, ("A-1", 95), ("A-2", 60), ("A-4", 10), made="20-05-2025")
    assert "No longer in GSTR-2B" in done["outcome"]["reconciled"][0] and "A-3" in done["outcome"]["reconciled"][0]
    data = ok(api.get(url(reg)))
    assert data["fetched_said"].endswith("made by the portal on 20-05-2025") and data["fetched"]["count"] == 3
    now = rows(reconcile.find(reg, month(4)))
    assert (now[BOOKS, "A-1"].availability, now[BOOKS, "A-1"].claim_cgst, now[BOOKS, "A-1"].status, now[BOOKS, "A-1"].pk) == (YES, 70, PARTLY, of[BOOKS, "A-1"].pk)
    assert now[TWOB, "A-2"].availability == YES and now[TWOB, "A-2"].cgst == 60 and now[TWOB, "A-4"].availability == "" and (TWOB, "A-3") not in now
    assert GstInwardDocument.objects.get(source=S2B, doc_no="A-2").pk == of[TWOB, "A-2"].document_id  # the same record with other figures


def test_the_books_are_corrected_from_here(make_reg, api):
    reg = make_reg()
    both(reg, 4, "INV-77", books={"no": "INV-7", "cgst": 80})
    doc(reg, BOOKS, 4, "OTHER", cgst=7)
    data = go(api, reg, view="books")
    assert {r["cells"]["doc_no"] for r in data["rows"]} == {"INV-7", "OTHER"}
    row = next(r for r in data["rows"] if r["cells"]["doc_no"] == "INV-7")
    say(api, reg, 4, row["id"], "Yes")
    got = ok(api.get(url(reg, 4, f"/rows/{row['id']}/purchase")))
    body = got["purchase"]
    assert body["lines"] == [{"gst_rate": "18", "taxable_value": "1000.00", "igst": "0.00", "cgst": "80.00", "sgst": "80.00", "cess": "0.00"}]
    body["lines"][0].update(cgst="90", sgst="90")
    data = ok(api.patch(url(reg, 4, f"/rows/{row['id']}/purchase"), {**body, "doc_no": "inv-77", "view": "matched"}, format="json"))
    assert [r["cells"]["doc_no"] for r in data["rows"]] == ["INV-77", "INV-77"] and data["rows"][1]["id"] == row["id"] and data["rows"][1]["cells"]["availability"] == YES
    log = ok(api.get(url(reg, tail="/log")))
    assert {(x["column"], x["old"], x["new"]) for x in log} >= {("Purchase: Invoice No.", "INV-7", "INV-77"), ("Purchase: Central Tax", "80", "90")} or {x["column"] for x in log} >= {"Purchase: Invoice No."}
    for wrong in ({"doc_no": "OTHER"}, {"doc_date": "2025-05-02"}, {"counterparty_gstin": "29ABC"}, {"counterparty_gstin": ""}, {"lines": []}, {"doc_no": ""}):
        assert api.patch(url(reg, 4, f"/rows/{row['id']}/purchase"), {**body, "doc_no": "INV-77", **wrong}, format="json").status_code == 400, wrong
    ok(api.delete(url(reg, 4, f"/rows/{row['id']}/purchase")))
    assert not GstInwardDocument.objects.filter(source=BOOKS, doc_no="INV-77").exists() and rows(reconcile.find(reg, month(4)))[TWOB, "INV-77"].status == TWOB_ONLY


def test_two_that_look_alike_are_told_apart(make_reg, api):
    reg = make_reg()
    both(reg, 4, "K-1", books={"no": "K-2"})
    data = go(api, reg, view="partial")
    pair = data["rows"][1]
    assert pair["can_part"]
    data = ok(api.post(url(reg, 4, f"/rows/{pair['id']}/apart"), {}, format="json"))
    assert step(data, "twob")["count"] == step(data, "books")["count"] == 1 and step(go(api, reg), "partial")["count"] == 0
    data = ok(api.delete(url(reg, 4, f"/rows/{pair['id']}/apart")))
    assert step(data, "partial")["count"] == 1
    both(reg, 4, "S-1", books={"cgst": 10})
    row = next(r for r in go(api, reg, view="partial")["rows"] if r["cells"]["doc_no"] == "S-1")
    assert not row["can_part"] and api.post(url(reg, 4, f"/rows/{row['id']}/apart"), {}, format="json").data["code"] == "same_key"


def test_a_quarter_has_the_books_of_its_three_months(make_reg, api):
    reg = make_reg(scheme="QRMP")
    q = Period.containing(QUARTER, DAY(2025, 4, 1))
    for m in (4, 5, 6):
        doc(reg, BOOKS, m, f"Q-{m}"), doc(reg, S2B, q, f"Q-{m}", day=month(m).start + dt.timedelta(days=4))
    data = ok(api.post(url(reg, 6), {}, format="json"))
    assert step(data, "matched")["count"] == 3 and data["type"] == QUARTER and [b["period"] for b in data["books"]] == ["Apr 2025", "May 2025", "Jun 2025"]
    say(api, reg, 6, next(r.pk for r in reconcile.find(reg, q).rows.filter(origin=BOOKS, doc_no="Q-4")), "Pending")
    nxt = Period.containing(QUARTER, DAY(2025, 7, 1))
    doc(reg, S2B, nxt, "Z", day=DAY(2025, 7, 7))
    assert ok(api.post(url(reg, 9), {"view": "matched"}, format="json"))["rows"][0]["cells"]["pending_from"] == "Apr-Jun 2025"


# ---------------------------------------------------------------- what the monthly picture misses, and the notices

def test_l_what_is_only_in_2a(make_reg, api):
    reg, year = make_reg(), Period.year("2025-26")
    for no, when in (("SEEN", 5), ("LATE", 5), ("LATER", 6), ("a-009", 7)):
        doc(reg, S2A, year, no, day=DAY(2025, 4, when), supplier_filed_on=DAY(2025, 8, 11))
    doc(reg, S2A, year, "TDS-1", kind="TDS"), doc(reg, S2B, 4, "SEEN"), doc(reg, S2B, 6, "LATER", day=DAY(2025, 4, 6)), doc(reg, S2B, 5, "A9", day=DAY(2025, 4, 7)), doc(reg, BOOKS, 4, "LATE")
    data = ok(api.get(f"/api/gst/registrations/{reg.id}/only-in-2a?on=2025-08-31"))
    assert [(r["no"], r["books"]) for r in data["rows"]] == [("LATE", "Apr 2025")] and D(data["total"]["cgst"]) == 90 and data["seen"] == 4
    assert "Jul 2025" in data["missing"] and "Apr 2025" not in data["missing"]
    assert "GSTR-2A" in ok(api.get(url(reg)))["blind_spot"]


def test_m_a_difference_is_flagged_before_filing(make_reg, api):
    reg = make_reg()
    sales, ret = registrations.open_return(reg, "GSTR1", DAY(2025, 4, 1)), registrations.open_return(reg, "GSTR3B", DAY(2025, 4, 1))
    sale(sales, doc_date="2025-04-05")
    get = lambda: {t["notice"]: t for t in ok(api.get(f"/api/gst/registrations/{reg.id}/comparison?on=2025-04-30"))["tables"]}  # noqa: E731
    first = get()["DRC-01B"]
    assert first["level"] == "error" and "GSTR-1 declares more tax than GSTR-3B: Central Tax Rs 90, State Tax Rs 90" in first["text"] and first["differs"] == ["3.1(a)"]
    screen = ok(api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-04-30"))
    assert any(i.get("compare") == "DRC-01B" for i in screen["issues"]) and next(f for f in screen["forms"] if f["form"] == "GSTR3B")["compared"][0]["notice"] == "DRC-01B"
    type_in(api, ret, "OUT", **{"3.1(a).value": "1000", "3.1(a).cgst": "90"})
    assert get()["DRC-01B"]["level"] == "ok"
    type_in(api, ret, "ITC", **{"4(A)(5).cgst": "200", "4(A)(5).sgst": "90"})
    assert get()["DRC-01C"]["level"] == "warning"  # nothing fetched to compare with
    doc(reg, S2B, 4, cgst=90), doc(reg, S2B, 4, "NOT", cgst=500, itc="N")
    second = get()["DRC-01C"]
    assert second["level"] == "error" and "more credit than GSTR-2B has: Central Tax Rs 110" in second["text"] and "DRC-01C" in second["text"]
    type_in(api, ret, "ITC", **{"4(A)(5).cgst": "90.80"})
    assert get()["DRC-01C"]["level"] == "ok"  # within what is ignored
    type_in(api, ret, "ITC", **{"4(A)(5).cgst": "0"})
    assert "credit left behind" in get()["DRC-01C"]["text"]


# ---------------------------------------------------------------- the rest

def test_what_is_compared_is_published_and_ims_has_its_place(make_reg, api):
    reg = make_reg()
    both(reg, 4)
    data = go(api, reg)
    assert len(data["compared"]) == len(matching.COMPARED) and all(c["books"] and c["twob"] and c["rule"] for c in data["compared"])
    row = GstReconRow.objects.first()
    row.upstream_action, row.upstream_action_on = "ACCEPT", DAY(2025, 5, 10)
    row.save()
    go(api, reg)
    row.refresh_from_db()
    assert (row.upstream_action, row.upstream_action_on) == ("ACCEPT", DAY(2025, 5, 10))


def test_looking_changes_nothing_and_strangers_see_nothing(make_reg, api, other_firm_user=None):
    from apps.core.models import Firm, User
    reg = make_reg()
    four(reg)
    go(api, reg)
    n = AuditLog.objects.count()
    for path in (url(reg), url(reg, view="available"), url(reg, tail="/log"), f"/api/gst/registrations/{reg.id}/comparison?on=2025-04-30", f"/api/gst/registrations/{reg.id}/only-in-2a?on=2025-04-30"):
        ok(api.get(path))
    assert AuditLog.objects.count() == n
    stranger = api_of(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Other")))
    for path in (url(reg), url(reg, tail="/log"), f"/api/gst/registrations/{reg.id}/comparison?on=2025-04-30", f"/api/gst/registrations/{reg.id}/only-in-2a?on=2025-04-30"):
        assert stranger.get(path).status_code == 404
    assert stranger.post(url(reg), {}, format="json").status_code == 404 and stranger.patch(url(reg), {"changes": []}, format="json").status_code == 404


def test_a_large_month_is_matched_in_reasonable_time(make_reg, api, django_assert_max_num_queries):
    reg, p = make_reg(), month(4)
    docs = [GstInwardDocument(registration=reg, source=s, period_type=p.type, period_start=p.start, period_end=p.end, supplier_gstin=CUSTOMER, supplier_name="Infosys Ltd", doc_no=f"L-{i}", doc_date=DAY(2025, 4, 1 + i % calendar.monthrange(2025, 4)[1])) for s in (S2B, BOOKS) for i in range(1000)]
    GstInwardDocument.objects.bulk_create(docs)
    GstInwardDocumentLine.objects.bulk_create([GstInwardDocumentLine(document=d, taxable_value=1000 + i % 1000, cgst=90, sgst=90) for i, d in enumerate(docs)])
    with django_assert_max_num_queries(90):
        data = go(api, reg, view="matched")
    assert step(data, "matched")["count"] == 1000 and len(data["rows"]) == 2000
    with django_assert_max_num_queries(90):
        ok(api.patch(url(reg), {"blank": "YES", "view": "matched"}, format="json"))


# ---------------------------------------------------------------- purchases typed in

def sheets(api, reg, m=4):
    r = api.post(f"/api/gst/registrations/{reg.id}/imports", {"form": "BOOKS", "on": str(month(m).end), "kind": "BOOKS_TYPED", "origin": "FILE"}, format="json")
    return ok(r, 201)["id"]


def type_cells(api, imp, *cells, tab="B2B", expect=200):
    """cells: (line, column, value)"""
    return ok(api.patch(f"/api/gst/imports/{imp}", {"changes": [{"key": k, "column": c, "value": v} for k, c, v in cells], "tab": tab}, format="json"), expect)


def a_line(key, no="T-1", gstin=CUSTOMER, day="05-04-2025", value="1000", tax="90", **more):
    return [(key, c, v) for c, v in {"counterparty_gstin": gstin, "doc_no": no, "doc_date": day, "gst_rate": "18", "taxable_value": value, "cgst": tax, **more}.items()]


def test_purchases_are_typed_into_three_sheets_and_matched(make_reg, api, client_meera):
    from apps.gst.models import GstSupplier
    reg = make_reg()
    GstSupplier.objects.create(client=client_meera, name="Infosys Ltd", gstin=CUSTOMER)
    doc(reg, S2B, 4, "T-1")
    doc(reg, S2B, 4, "N-1", 100, 9, kind="CN")
    recon, _ = worked(reg)
    imp = sheets(api, reg)
    data = show(api, imp)
    assert data["typed"] and [t["label"] for t in data["tabs"]] == ["B2B", "B2B-RC (reverse charge)", "Dr / Cr notes-B2B"] and data["blocks"][0]["rows"] == [] and data["blocks"][0]["editable"]
    data = type_cells(api, imp, *a_line("B2B:3"))
    row = data["blocks"][0]["rows"][0]
    assert (row["key"], row["cells"]["counterparty_name"], row["cells"]["sgst"], row["cells"]["doc_date"], row["problem"], row["state"]) == ("B2B:3", "Infosys Ltd", "90", "2025-04-05", "", "NEW")
    type_cells(api, imp, *a_line("B2BRC:1", "R-1", RAJ), tab="B2BRC")
    data = type_cells(api, imp, *a_line("NOTES:1", "N-1", value="100", tax="9"), tab="NOTES")
    assert data["blocks"][0]["rows"][0]["problem"] == "To fill in: Debit or credit note, Reverse Charge." and data["going"]["fix"] == 1
    assert "not finished" in post(api, imp, "commit", expect=400)["detail"] and not GstInwardDocument.objects.filter(source=BOOKS).exists()
    type_cells(api, imp, ("NOTES:1", "doc_kind", "credit note"), ("NOTES:1", "reverse_charge", "No"), tab="NOTES")
    done = post(api, imp, "commit")
    assert done["status"] == "posted" and done["outcome"]["left"] == 0 and done["exceptions"] == []
    held = {d.doc_no: d for d in GstInwardDocument.objects.filter(source=BOOKS)}
    assert set(held) == {"T-1", "R-1", "N-1"} and held["R-1"].reverse_charge and not held["T-1"].reverse_charge and held["N-1"].doc_kind == "CN" and held["T-1"].invoice_value == 1180
    got = {k: r.status for k, r in rows(recon).items()}  # matched again by itself
    assert got[BOOKS, "T-1"] == MATCHED and got[BOOKS, "N-1"] == MATCHED and got[BOOKS, "R-1"] == BOOKS_ONLY
    log = ok(api.get(f"/api/gst/imports/{imp}/log"))
    assert {("B2B:3", "Taxable value", "1000"), ("B2B:3", "State Tax", "90"), ("B2B:3", "Name", "Infosys Ltd")} <= {(x["line"], x["column"], x["new"]) for x in log}


def test_sheets_that_are_not_finished_wait_and_an_emptied_line_is_gone(make_reg, api):
    reg = make_reg()
    imp = sheets(api, reg)
    assert "Nothing is typed" in post(api, imp, "commit", expect=400)["detail"]
    type_cells(api, imp, ("B2B:1", "doc_no", "T-1"), ("B2B:7", "cgst", "5"))
    assert sheets(api, reg) == imp and sheets(api, reg, 5) != imp
    rows_ = show(api, imp)["blocks"][0]["rows"]
    assert [r["key"] for r in rows_] == ["B2B:1", "B2B:7"] and rows_[1]["cells"]["sgst"] == "5" and "GSTIN" in rows_[0]["problem"] and set(rows_[0]["asked"]) == {"counterparty_gstin", "doc_date", "taxable_value"}
    data = type_cells(api, imp, ("B2B:7", "cgst", ""))
    assert [r["key"] for r in data["blocks"][0]["rows"]] == ["B2B:1"]  # both halves went, and with them the line
    for key in ("B2B:0", "B2B:5001", "XYZ:1", "B2B:x"):
        assert "not a line of these sheets" in type_cells(api, imp, (key, "doc_no", "1"), expect=400)["detail"]
    assert "Taxable value" in type_cells(api, imp, ("B2B:1", "taxable_value", "abc"), expect=400)["detail"]
    assert "cannot be changed" in type_cells(api, imp, ("B2B:1", "reverse_charge", "yes"), expect=400)["detail"]
    type_cells(api, imp, *a_line("B2B:1", day="05-05-2025"))
    assert "after Apr 2025" in show(api, imp)["blocks"][0]["rows"][0]["problem"]
    type_cells(api, imp, *a_line("B2B:1", day="28-03-2025"))
    row = show(api, imp)["blocks"][0]["rows"][0]
    assert row["problem"] == "" and "came late" in row["notes"][0]


def test_half_of_the_tax_follows_but_never_replaces_what_was_typed(make_reg, api):
    reg = make_reg()
    imp = sheets(api, reg)
    halves = lambda data: tuple(data["blocks"][0]["rows"][0]["cells"].get(h) for h in ("cgst", "sgst"))  # noqa: E731
    assert halves(type_cells(api, imp, ("B2B:1", "cgst", "90.50"), ("B2B:1", "sgst", "90"))) == ("90.50", "90")
    assert halves(type_cells(api, imp, ("B2B:1", "cgst", "91"))) == ("91", "90")
    type_cells(api, imp, ("B2B:1", "cgst", ""), ("B2B:1", "sgst", ""), ("B2B:1", "doc_no", "T-1"))
    assert halves(type_cells(api, imp, ("B2B:1", "cgst", "50"))) == ("50", "50") and halves(type_cells(api, imp, ("B2B:1", "cgst", "60"))) == ("60", "60")
    assert halves(type_cells(api, imp, ("B2B:1", "sgst", "55"))) == ("60", "55")
    both(reg, 4)
    recon, _ = worked(reg)
    row = rows(recon)[BOOKS, "A-1"].pk
    claims = lambda: tuple(GstReconRow.objects.values_list("claim_cgst", "claim_sgst").get(pk=row))  # noqa: E731
    ok(api.patch(url(reg), {"changes": [{"row": row, "column": "cgst", "value": "50"}, {"row": row, "column": "sgst", "value": "40"}]}, format="json"))
    assert claims() == (50, 40)
    say(api, reg, 4, row, "45", "cgst")
    assert claims() == (45, 40)
    say(api, reg, 4, row, "", "sgst")
    say(api, reg, 4, row, "30", "cgst")
    assert claims() == (30, 30)
    say(api, reg, 4, row, "", "cgst")
    assert claims() == (None, None)


def test_typed_lines_of_one_invoice_and_what_is_there_already(make_reg, api):
    reg = make_reg()
    doc(reg, BOOKS, 4, "T-1")
    doc(reg, BOOKS, 4, "T-9")
    imp = sheets(api, reg)
    data = type_cells(api, imp, *a_line("B2B:1", value="900", tax="81"), *a_line("B2B:2", value="100", tax="6", gst_rate="12%"))
    assert data["going"]["replaces"][0]["name"] == "T-1" and data["going"]["removes"] == [] and data["blocks"][0]["rows"][0]["state"] == "DIFFERS"
    assert data["blocks"][0]["total"]["taxable_value"] in (1000, "1000")
    done = post(api, imp, "commit", overwrite=True, confirm=data["going"]["confirm"], clear=True)
    assert done["outcome"]["tables"][0]["replaced"] == 1 and GstInwardDocument.objects.filter(source=BOOKS).count() == 2  # what is not typed in stays
    assert sorted(x.taxable_value for x in GstInwardDocument.objects.get(doc_no="T-1").lines.all()) == [100, 900]
    imp = sheets(api, reg)
    data = type_cells(api, imp, *a_line("B2B:1", "T-2"), *a_line("B2BRC:1", "T-2"))
    assert "both with and without reverse charge" in data["blocks"][0]["rows"][0]["problem"]
    data = type_cells(api, imp, *a_line("B2BRC:1", "T-3"), *a_line("B2B:2", "T-2"))
    assert "twice at 18%" in data["blocks"][0]["rows"][0]["problem"]


def test_many_lines_are_pasted_at_once(make_reg, api, django_assert_max_num_queries):
    imp = sheets(api, make_reg())
    cells = [c for n in range(1, 301) for c in a_line(f"B2B:{n}", f"P-{n}")]
    with django_assert_max_num_queries(60):
        assert len(type_cells(api, imp, *cells)["blocks"][0]["rows"]) == 300
    with django_assert_max_num_queries(60):
        assert post(api, imp, "commit")["outcome"]["tables"][0]["new"] == 300


def test_only_a_regular_taxpayer_types_purchases_here(make_reg, api, other_firm_user=None):
    reg = make_reg(type_="COMPOSITION", category="TRADER")
    r = api.post(f"/api/gst/registrations/{reg.id}/imports", {"form": "BOOKS", "on": "2025-04-30", "kind": "BOOKS_TYPED", "origin": "FILE"}, format="json")
    assert r.status_code == 400 and "GSTR-4" in str(r.data)
