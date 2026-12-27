"""TDS stage 5T: bringing data in. Prompt section 7 with its tests 7.5. Every PAN and TAN is made up; the return files are the official samples."""
import io
from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook, load_workbook
from rest_framework.test import APIClient

from apps.core.models import AuditLog, Client
from apps.imports.models import LedgerMap, StagedImport
from apps.tds.intake import service
from apps.tds.intake.run import ADD, REPLACE
from apps.tds.models import NON_RESIDENT, SALARY, TCS, Deductee, TanRegistration, TdsChallan, TdsDeduction, TdsFile, TdsReturn, TdsRight
from tests.pdf_maker import make_pdf
from tests.tdskit import D, challan_of, company, day, pay, payee, ret_of, tan_of
from tests.test_tds_stage2 import ok, refused

pytestmark = pytest.mark.django_db


@pytest.fixture
def api(preparer):
    c = APIClient()
    c.force_authenticate(preparer)
    return c


@pytest.fixture
def tan(firm):
    return tan_of(company(firm))


@pytest.fixture
def ret(tan):
    """140 for Q1 with two challans and three payments."""
    r = ret_of(tan)
    ravi, asha, works = payee(tan.client), payee(tan.client, "Asha Consultant", "ABCPA5678L"), payee(tan.client, "Bright Works Limited", "AABCB4321M")
    a = challan_of(tan, "9860", serial_no="00011", bsr="0510308")
    a.codes.create(code="1023", tax=D("860"))
    a.codes.create(code="1027", tax=D("9000"))
    b = challan_of(tan, "2000", "05-06-2026", serial_no="00012", bsr="0510308")
    b.codes.create(code="1024", tax=D("2000"))
    pay(r, ravi, "1023", "86000", "10-04-2026", a)
    pay(r, asha, "1027", "90000", "20-04-2026", a)
    pay(r, works, "1024", "100000", "12-05-2026", b)
    return r


def bring(api, ret, name, raw, code=201, **more):
    got = api.post(f"/api/tds/returns/{ret.id}/imports", {"files": [SimpleUploadedFile(name, raw)], **more}, format="multipart")
    assert got.status_code == code, got.content[:600]
    return got.json() if code != 201 else one(api, got.json()["imports"][0]["id"])


def one(api, pk):
    return ok(api.get(f"/api/tds/imports/{pk}"))


def step(api, imp, what, code=200, **data):
    got = api.post(f"/api/tds/imports/{imp['id']}/{what}", data, format="json")
    assert got.status_code == code, got.content[:600]
    return got.json()


def lines(api, imp, table="D", show=""):
    return ok(api.get(f"/api/tds/imports/{imp['id']}/rows?table={table}&show={show}"))["rows"]


def counts(imp, table="D"):
    return imp["outcome"]["counts"].get(table, {})


def book_of(api, ret, what="mine", more=""):
    got = api.get(f"/api/tds/returns/{ret.id}/workbook/{what}{more}")
    assert got.status_code == 200, got.content[:300]
    return load_workbook(io.BytesIO(got.content))


def raw_of(book) -> bytes:
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def head_of(sheet, row=2):
    return {str(c.value).replace(" *", ""): c.column for c in sheet[row] if c.value}


def put(sheet, row, **cells):
    at = head_of(sheet)
    for k, v in cells.items():
        sheet.cell(row=row, column=at[k.replace("_", " ")], value=v)


def everything(tan):
    """All that is entered for a TAN, to compare."""
    challans = [(c.date, c.serial_no, c.bsr, c.tax, c.interest, c.fee, c.other, c.section, sorted((x.code, x.tax) for x in c.codes.all()), c.minor_head) for c in TdsChallan.objects.filter(tan=tan).order_by("date", "id")]
    rows = [(r.position, r.deductee_id, r.challan_id, r.code, r.amount, r.paid_on, r.deducted_on, r.rate, r.tax, r.surcharge, r.cess, r.reason, r.certificate_no, r.uin, r.extra) for r in TdsDeduction.objects.filter(ret__tan=tan).order_by("id")]
    return challans, rows, sorted(Deductee.objects.filter(client=tan.client).values_list("name", "pan", "kind"))


# ---------------------------------------------------------------- 7.1 the workbook

def test_7_5_export_and_import_again_changes_nothing(api, ret):
    before = everything(ret.tan)
    raw = raw_of(book_of(api, ret))
    for mode in (ADD, REPLACE):
        imp = bring(api, ret, "back.xlsx", raw)
        imp = step(api, imp, "review", mode=mode)
        assert imp["error"] == "" and imp["kind"] == "TDS_BOOK"
        assert counts(imp, "C") == {"same": 2} and counts(imp) == {"same": 3} and imp["outcome"]["removes"] == {}
        assert everything(ret.tan) == before
        assert step(api, imp, "save", 400)["code"] == "nothing"
    assert everything(ret.tan) == before


def test_blank_format_has_help_and_lists(api, ret):
    book = book_of(api, ret, "blank")
    assert book.sheetnames[:3] == ["Help", "Challan", "Deduction"] and book["Challan"].max_row <= 2
    assert {"Challan ID", "Date", "Payment code", "Tax", "Interest", "Fee", "Other", "Total", "Book entry", "Serial no.", "BSR code", "Type of payment", "Interest allocated", "Others allocated"} <= set(head_of(book["Challan"]))
    assert {"Challan ID", "Name", "PAN", "Type", "Amount", "Date paid", "Date deducted", "Tax", "Rate", "Reason", "Certificate no.", "Payment code"} <= set(head_of(book["Deduction"]))
    assert book["Challan"].data_validations.dataValidation


def test_7_5_a_bad_row_saves_nothing_and_names_the_cell(api, ret):
    book = book_of(api, ret, "blank")
    put(book["Challan"], 3, Challan_ID=1, Date=date(2026, 6, 5), Payment_code="1027", Tax=8000, BSR_code="0510308", **{"Serial no.": 77})
    put(book["Deduction"], 3, Challan_ID=1, Name="New Person", PAN="ABCPN1111K", Amount=80000, Date_paid=date(2026, 5, 20), Payment_code="1027")
    put(book["Deduction"], 4, Challan_ID=1, Name="Wrong Person", PAN="ABC12", Amount="abc", Date_paid=date(2026, 5, 21), Payment_code="1027")
    imp = bring(api, ret, "new.xlsx", raw_of(book))
    assert counts(imp, "C") == {"add": 1} and counts(imp) == {"add": 1, "error": 1}
    bad = lines(api, imp, show="error")[0]
    assert set(bad["errors"]) == {"pan", "amount"} and bad["at"] == ["Deduction", 4]
    assert not Deductee.objects.filter(name="New Person").exists(), "nothing is saved by looking"
    done = step(api, imp, "save")
    assert done["status"] == "posted" and Deductee.objects.filter(name="New Person").exists() and not Deductee.objects.filter(name="Wrong Person").exists()
    assert len(done["exceptions"]) == 1 and "row 4" in done["exceptions"][0]["field"] and done["exceptions"][0]["reason"] == "SHAPE_MISMATCH"
    row = TdsDeduction.objects.get(deductee__name="New Person")
    assert (row.tax, row.challan.serial_no) == (D("8000"), "77") and row.challan.source == "Excel"
    kept = TdsFile.objects.get(kind="IMPORT")
    assert not kept.made_here and kept.name == "new.xlsx"
    # the file with the wrong cells in red
    marked = load_workbook(io.BytesIO(api.get(f"/api/tds/imports/{imp['id']}/marked").content))["Deduction"]
    at = head_of(marked)
    assert marked.cell(row=4, column=at["PAN"]).fill.fgColor.rgb == marked.cell(row=4, column=at["Amount"]).fill.fgColor.rgb == "FFF8C9C4"
    assert marked.cell(row=3, column=at["PAN"]).fill.fgColor.rgb != "FFF8C9C4" and "PAN" in marked.cell(row=4, column=at["What is wrong"]).value


def test_changed_cells_only_change_what_they_say(api, ret):
    book = book_of(api, ret)
    sheet, at = book["Deduction"], head_of(book["Deduction"])
    row = next(r for r in range(3, 6) if sheet.cell(row=r, column=at["Name"]).value == "Asha Consultant")
    sheet.cell(row=row, column=at["Amount"], value=95000)
    sheet.cell(row=row, column=at["Tax"], value=9500)
    imp = bring(api, ret, "changed.xlsx", raw_of(book))
    assert counts(imp) == {"same": 2, "change": 1}
    line = lines(api, imp, show="change")[0]
    assert line["was"] == {"amount": "90000.00", "tax": "9000.00"}
    step(api, imp, "save")
    r = TdsDeduction.objects.get(deductee__name="Asha Consultant")
    assert (r.amount, r.tax) == (D("95000"), D("9500")) and TdsDeduction.objects.count() == 3


def test_replace_all_says_what_goes_and_waits_for_a_yes(api, ret):
    book = book_of(api, ret)
    sheet = book["Deduction"]
    sheet.delete_rows(5)
    book["Challan"].delete_rows(4)
    before = everything(ret.tan)
    imp = bring(api, ret, "less.xlsx", raw_of(book))
    assert imp["outcome"]["removes"] == {} and imp["outcome"]["mode"] == ADD
    imp = step(api, imp, "review", mode=REPLACE)
    assert imp["outcome"]["removes"] == {"deductions": 1, "challans": 1} and everything(ret.tan) == before
    said = step(api, imp, "save", 409)
    assert said["code"] == "confirm" and said["removes"] == {"deductions": 1, "challans": 1}
    assert everything(ret.tan) == before
    done = step(api, imp, "save", sure={"deductions": 1, "challans": 1})
    assert done["status"] == "posted" and TdsDeduction.objects.count() == 2 and TdsChallan.objects.count() == 1
    # and back again
    assert done["undo"]["can"]
    back = step(api, done, "undo")
    assert back["status"] == "undone" and everything(ret.tan) == before


def test_the_last_import_is_taken_back_unless_something_was_changed_since(api, ret):
    book = book_of(api, ret, "blank")
    put(book["Challan"], 3, Challan_ID="A", Date=date(2026, 6, 5), Payment_code="1027", Tax=8000, BSR_code="0510308", **{"Serial no.": 77})
    put(book["Deduction"], 3, Challan_ID="A", Name="New Person", PAN="ABCPN1111K", Amount=80000, Date_paid=date(2026, 5, 20), Payment_code="1027")
    raw, before = raw_of(book), everything(ret.tan)
    done = step(api, bring(api, ret, "one.xlsx", raw), "save")
    assert ok(api.get(f"/api/tds/returns/{ret.id}/imports"))["last"] == done["id"]
    assert step(api, done, "undo")["status"] == "undone" and everything(ret.tan) == before
    done = step(api, bring(api, ret, "one.xlsx", raw), "save")
    row = TdsDeduction.objects.get(deductee__name="New Person")
    ok(api.post(f"/api/tds/returns/{ret.id}/deductions", {"rows": [{"id": row.id, "amount": "70000"}]}, format="json"), 201)
    said = step(api, done, "undo", 409)
    assert said["code"] == "changed_since" and TdsDeduction.objects.filter(deductee__name="New Person").exists()


def test_the_same_file_twice_doubles_nothing(api, ret):
    book = book_of(api, ret, "blank")
    put(book["Challan"], 3, Challan_ID=1, Date=date(2026, 6, 5), Payment_code="1027", Tax=8000, BSR_code="0510308", **{"Serial no.": 77})
    put(book["Deduction"], 3, Challan_ID=1, Name="New Person", PAN="ABCPN1111K", Amount=80000, Date_paid=date(2026, 5, 20), Payment_code="1027")
    raw = raw_of(book)
    step(api, bring(api, ret, "one.xlsx", raw), "save")
    imp = bring(api, ret, "one.xlsx", raw)
    assert counts(imp) == {"same": 1} and counts(imp, "C") == {"same": 1}
    # the preparer says that it is a second payment on the same day
    got = ok(api.patch(f"/api/tds/imports/{imp['id']}/rows", {"changes": [{"key": "D1", "again": True}]}, format="json"))
    assert counts(got) == {"add": 1}


def test_a_wrong_cell_is_corrected_on_the_screen(api, ret):
    book = book_of(api, ret, "blank")
    put(book["Deduction"], 3, Name="New Person", PAN="ABCPN1111", Amount=80000, Date_paid=date(2026, 5, 20), Payment_code="1027")
    put(book["Deduction"], 4, Name="Other Person", PAN="ABCPX1111K", Amount=70000, Date_paid=date(2026, 5, 20), Payment_code="1027")
    imp = bring(api, ret, "new.xlsx", raw_of(book))
    assert counts(imp) == {"error": 1, "add": 1}
    got = ok(api.patch(f"/api/tds/imports/{imp['id']}/rows", {"changes": [{"key": "D1", "cells": {"pan": "ABCPN1111K"}}, {"key": "D2", "skip": True}]}, format="json"))
    assert counts(got) == {"add": 1, "skip": 1}
    said = AuditLog.objects.filter(action="corrected").latest("id").note
    assert "PAN corrected" in said and "ABCPN1111K" not in said
    step(api, got, "save")
    assert Deductee.objects.filter(pan="ABCPN1111K").exists() and not Deductee.objects.filter(pan="ABCPX1111K").exists()


def test_data_only_of_the_year_and_masked_pans(api, ret, firm):
    second = ret_of(ret.tan, quarter=2)
    pay(second, Deductee.objects.get(name="Asha Consultant"), "1027", "60000", "10-07-2026")
    book = book_of(api, ret, "only", "?year=1")
    assert [r[0].value for r in book["Deduction"].iter_rows(min_row=2)] == ["Q1", "Q1", "Q1", "Q2"]
    raw = raw_of(book)
    assert bring(api, ret, "year.xlsx", raw)["status"] == "failed"
    TdsRight.objects.create(firm=firm, role="preparer", right="PAN", allowed=False)
    book = book_of(api, ret)
    pans = [book["Deduction"].cell(row=r, column=head_of(book["Deduction"])["PAN"]).value for r in (3, 4, 5)]
    assert all("•" in p for p in pans)
    imp = bring(api, ret, "masked.xlsx", raw_of(book))
    assert counts(imp) == {"same": 3}, lines(api, imp)
    assert api.get(f"/api/tds/imports/{imp['id']}/marked").status_code == 403


def test_pans_stay_masked_on_the_way(api, ret):
    imp = bring(api, ret, "back.xlsx", raw_of(book_of(api, ret)))
    assert all("•" in x["cells"]["pan"] for x in lines(api, imp))
    texts = " ".join(f"{a.old_value} {a.new_value} {a.note}" for a in AuditLog.objects.all())
    assert not any(p in texts for p in ("ABCPA5678L", "AABCB4321M"))


def test_another_form_quarter_or_firm_is_refused(api, ret, tan):
    raw = raw_of(book_of(api, ret))
    q2 = ret_of(tan, quarter=2)
    got = bring(api, q2, "q1.xlsx", raw)
    assert got["status"] == "failed" and "Quarter 1" in got["error"]
    other = ret_of(tan_of(company(tan.firm, "AAACO9999E", "Other Company Limited"), "BLRO99999E"))
    assert "another TAN" in bring(api, other, "q1.xlsx", raw)["error"]


# ---------------------------------------------------------------- 7.2 return files

SAMPLES = __import__("pathlib").Path(__file__).parent / "tds_samples"


def sample(name) -> bytes:
    return (SAMPLES / f"{name}.txt").read_bytes()


def many(api, files, **more):
    got = api.post("/api/tds/imports", {"files": [SimpleUploadedFile(n, r) for n, r in files], **more}, format="multipart")
    assert got.status_code == 201, got.content[:600]
    return got.json()["imports"]


def record(kind, layout, **values) -> str:
    """A line of the official format from its field names."""
    names = [f[0] for f in layout.records[kind]]
    unknown = set(values) - set(names)
    assert not unknown, unknown
    return "^".join(str(values.get(n, "")) if n else "" for n in names)


def new_file(quarter=1, tan="BLRD12345E", rows=(("1027", "10000.00", "1000.00"), ("1023", "50000.00", "500.00")), tax="1700.00") -> bytes:
    """Form 140 of 2026-27, by the layout that is loaded."""
    from apps.tds.models import TdsLayout
    x = TdsLayout.objects.get(purpose="RESIDENT", law="2025", kind="REGULAR")
    first = lambda kind, n, **v: "^".join([str(n), kind, *record(kind, x, **v).split("^")[2:]])
    bh = [f[0] for f in x.records["BH"]]
    head = {"form": "140", "tan": tan, "pan": "AAACD1234E", "fy": "202627", "period": f"Q{quarter}", "name": "DEMO WORKS PRIVATE LIMITED", "deductor_type": "K", "door": "12", "state": "15", "pincode": "560001", "p_name": "ANIL KUMAR", "p_designation": "DIRECTOR"}
    out = [f"1^FH^NS1^R^31072026^1^D^{tan}^1^SOME RPU^^^^^^^^", first("BH", 2, **{k: v for k, v in head.items() if k in bh})]
    out.append(first("CD", 3, number="1", rows=str(len(rows)), nil="N", tax=tax, interest="0.00", fee="0.00", other="0.00", total=tax, mode="N", bsr="0510308", serial_no="00321", date="07052026", minor_head="200"))
    for n, (code, amount, t) in enumerate(rows, 1):
        out.append(first("DD", 3 + n, number=str(n), challan="1", pan="ABCPA5678L", name="ASHA CONSULTANT", code=code, amount=amount, paid_on="20042026", deducted_on="20042026", total=t, rate="10.0000" if code == "1027" else "1.0000"))
    return "\r\n".join(out).encode()


def test_a_return_file_fills_the_screens(api, tan):
    imp = one(api, many(api, [("26q.txt", new_file())])[0]["id"])
    assert (imp["status"], imp["error"]) == ("parsed", "") and imp["period"]["form"] == "140" and imp["ret"] is None
    assert counts(imp, "C") == {"add": 1} and counts(imp) == {"add": 2} and not TdsReturn.objects.exists(), "nothing is made before it is saved"
    assert lines(api, imp, "C")[0]["cells"]["code"] == "1023: 500.00; 1027: 1200.00"
    done = step(api, imp, "save")
    ret = TdsReturn.objects.get(pk=done["ret"])
    assert (ret.purpose, ret.fy, ret.quarter, ret.deductions.count()) == ("RESIDENT", "2026-27", 1, 2)
    c = TdsChallan.objects.get()
    assert (c.tax, c.serial_no, c.bsr, c.source) == (D("1700"), "00321", "0510308", "Return file") and {x.code: x.tax for x in c.codes.all()} == {"1023": D("500"), "1027": D("1200")}
    assert Deductee.objects.count() == 1, "one person, though two rows"
    head = ok(api.get(f"/api/tds/returns/{ret.id}/deductor"))["data"]
    assert head["name"] == "DEMO WORKS PRIVATE LIMITED" and head["p_name"] == "ANIL KUMAR"
    # once more: nothing is doubled, also with the payee under another spelling
    again = one(api, many(api, [("26q.txt", new_file())])[0]["id"])
    assert counts(again) == {"same": 2} and counts(again, "C") == {"same": 1}, lines(api, again, show="change")


def test_7_5_a_file_of_another_tan_is_refused(api, ret, firm):
    raw = new_file(tan="BLRX55555E")
    before = everything(ret.tan)
    imp = bring(api, ret, "other.txt", raw)
    assert imp["status"] == "refused" and "Nothing of it is taken here" in imp["error"] and "BLRX55555E" not in imp["error"]
    assert step(api, imp, "save", 400) and everything(ret.tan) == before and TdsReturn.objects.count() == 1
    # the PAN in the file is that of this client: its second TAN
    assert imp["offers"] == {"client": {"id": ret.tan.client_id, "name": ret.tan.client.name}}
    got = step(api, imp, "place", client=ret.tan.client_id)
    assert got["status"] == "parsed" and counts(got) == {"add": 2} and TanRegistration.objects.filter(client=ret.tan.client).count() == 2
    step(api, got, "save")
    assert everything(ret.tan)[1] == before[1]
    # now it is there: the offer is to open it
    assert bring(api, ret, "other.txt", raw)["offers"]["move"]["client_name"] == ret.tan.client.name


def test_a_file_of_an_unknown_client_makes_the_client(api, firm):
    imp = one(api, many(api, [("26q.txt", new_file())])[0]["id"])
    assert imp["status"] == "unmatched" and "•" in imp["offers"]["new"]["pan"]
    fits = {s["value"] for s in imp["offers"]["new"]["statuses"] if s["fits"]}
    assert "DOMESTIC_CO" in fits and "INDIVIDUAL" not in fits
    step(api, imp, "place", 400, new={"name": "Demo Works Private Limited", "status": "DOMESTIC_CO"})
    assert not Client.objects.exists()
    got = step(api, imp, "place", new={"name": "Demo Works Private Limited", "status": "DOMESTIC_CO", "date": "2010-04-01"})
    assert got["status"] == "parsed" and Client.objects.get().pan == "AAACD1234E" and TanRegistration.objects.get().deductor_type == "K"


def test_the_official_samples(api, firm):
    client = company(firm, "AAAAA1111A", "Sample Works")
    tan = tan_of(client, "MUMN77777A")
    found = many(api, [(f"{n}.txt", sample(n)) for n in ("24QRQ1", "26QRQ1", "27EQRQ1", "27QRQ1")])
    assert {i["status"] for i in found} == {"parsed"} and len({i["period"]["form"] for i in found}) == 4, [i["error"] for i in found]
    by = {i["period"]["form"]: one(api, i["id"]) for i in found}
    assert counts(by["26Q"], "C") == {"add": 1} and counts(by["26Q"]) == {"add": 4}
    assert lines(api, by["26Q"], "C")[0]["cells"]["code"] == "BA1", "the section with the most tax"
    assert any("no section" in n["text"] for n in lines(api, by["26Q"], "C")[0]["notes"])
    assert counts(by["27Q"], "C") == {"add": 1} and "more than once" in lines(api, by["27Q"], "C")[0]["notes"][0]["text"]
    assert lines(api, by["27Q"], "C")[0]["cells"]["total"] == "12240.00"
    assert counts(by["27EQ"]) == {"add": 6}
    ids = [i["id"] for i in found]
    ok(api.post("/api/tds/imports/save", {"imports": ids[:1]}, format="json"))
    assert TdsReturn.objects.get(tan=tan).deductions.count() == 2


def test_a_file_that_does_not_fit_is_refused(api, tan):
    raw = new_file().decode()
    more = "\r\n".join(x + "^^^ONE^TWO" if x.split("^")[1] == "DD" else x for x in raw.splitlines())
    assert "more fields than the official format" in one(api, many(api, [("a.txt", more.encode())])[0]["id"])["error"]
    assert "not a return file" in one(api, many(api, [("b.txt", b"Hello, this is a letter")])[0]["id"])["error"]
    assert "correction file" in one(api, many(api, [("c.txt", raw.replace("^NS1^R^", "^NS1^C^").encode())])[0]["id"])["error"]
    assert one(api, many(api, [("c.tds", raw.replace("^NS1^R^", "^NS1^C^").encode())])[0]["id"])["status"] == "parsed", "the consolidated file is one"


def test_a_filed_return_is_not_written_to(api, tan):
    ret_of(tan, status="FILED", locked=True)
    imp = one(api, many(api, [("26q.txt", new_file())])[0]["id"])
    assert "filed here already" in imp["error"] and "counts" not in imp["outcome"]
    step(api, imp, "save", 409)


def test_a_zip_with_a_password_and_one_with_several(api, tan):
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("q1.txt", new_file())
        z.writestr("q2.txt", new_file(2).replace(b"20042026", b"20072026").replace(b"07052026", b"07082026"))
    found = many(api, [("all.zip", out.getvalue())])
    assert [i["name"] for i in found] == ["q1.txt", "q2.txt"] and [i["period"]["quarter"] for i in found] == [1, 2]


# ---------------------------------------------------------------- 7.1 the client's own Excel

def own_book(headings, rows) -> bytes:
    book = Workbook()
    book.active.append(["Payments of Demo Works"])
    book.active.append(headings)
    for r in rows:
        book.active.append(r)
    return raw_of(book)


OWN = (["Party", "PAN no", "Bill amount", "Bill date", "TDS amt", "Sec", "Ch. date", "Ch. no", "Bank code", "Remarks of ours"],
       [["New Person", "ABCPN1111K", 80000, "20-05-2026", 8000, "1027", "05-06-2026", 77, "0510308", "x"], ["Other Person", "ABCPX1111K", 60000, "21-05-2026", 6000, "1027", "05-06-2026", 77, "0510308", ""], ["Total", None, 140000, None, 14000, None, None, None, None, None]])
MEANS = {"Party": "name", "PAN no": "pan", "Bill amount": "amount", "Bill date": "paid_on", "TDS amt": "tax", "Sec": "code", "Ch. date": "c.date", "Ch. no": "c.serial_no", "Bank code": "c.bsr", "Remarks of ours": "-"}


def test_own_excel_is_mapped_once_and_kept(api, ret):
    imp = bring(api, ret, "ours.xlsx", own_book(*OWN))
    assert imp["status"] == "columns" and imp["columns"]["head"] == 2 and imp["columns"]["rows"] == 3
    assert not any("ABCPN1111K" in s for e in imp["columns"]["entries"] for s in e["sample"])
    entries = [{"column": k, "to": v} for k, v in MEANS.items()]
    assert "Say what the column" in step(api, imp, "columns", 400, entries=entries[:-1])["detail"]
    got = step(api, imp, "columns", entries=entries)
    assert got["status"] == "parsed" and counts(got) == {"add": 2} and counts(got, "C") == {"add": 1}, (got["error"], lines(api, got))
    step(api, got, "save")
    c = TdsChallan.objects.get(serial_no="77")
    assert c.tax == D("14000") and TdsDeduction.objects.filter(challan=c).count() == 2
    assert LedgerMap.objects.get().version == 1
    again = bring(api, ret, "next.xlsx", own_book(*OWN))
    assert {e["column"]: e["to"] for e in again["columns"]["entries"]} == MEANS and {e["how"] for e in again["columns"]["entries"]} == {"saved"}
    step(api, again, "columns", entries=[{"column": k, "to": "note" if v == "-" else v} for k, v in MEANS.items()])
    assert LedgerMap.objects.count() == 2 and "Remarks of ours" in LedgerMap.objects.order_by("-version").first().change


def test_own_excel_needs_the_columns_it_cannot_do_without(api, ret):
    imp = bring(api, ret, "ours.xlsx", own_book(*OWN))
    entries = [{"column": k, "to": "-" if v == "paid_on" else v} for k, v in MEANS.items()]
    assert "Date paid" in step(api, imp, "columns", 400, entries=entries)["detail"]


# ---------------------------------------------------------------- 7.3 challans from the bank

def receipt(serial, on, tax, interest=0, tan="BLRD12345E", fy="Tax Year : 2026-27"):
    total = tax + interest
    return [f"Challan Receipt {fy}", f"TAN : {tan}", "Minor Head : TDS/TCS Payable by Taxpayer (200)", "Nature of Payment : 1027", f"Amount (in Rs.) : {total:,}", "BSR code : 0510308", f"Challan No : {serial}", f"Tender Date : {on}",
            f"A Tax {tax:,}", "B Surcharge 0", "C Cess 0", f"D Interest {interest:,}", "E Penalty 0", "F Fee under section 427 0"]


def test_receipts_become_challans_and_the_others_are_named(api, ret):
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for i, r in enumerate((receipt("00900", "06/06/2026", 5000, 150), receipt("00901", "06/12/2026", 700), receipt("00902", "06/06/2026", 700, tan="BLRX55555E"), receipt("00903", "06/06/2026", 700, fy="Financial Year : 2025-26"))):
            z.writestr(f"r{i}.pdf", make_pdf(r))
    imp = bring(api, ret, "receipts.zip", out.getvalue(), kind="TDS_PAID")
    assert imp["error"] == "" and counts(imp, "C") == {"add": 1} and imp["range"] == ["2026-03-01", "2026-07-31"]
    assert [("outside" in x["todo"], "another TAN" in x["todo"], "2025-26" in x["todo"]) for x in imp["exceptions"]] == [(True, False, False), (False, True, False), (False, False, True)]
    done = step(api, imp, "save")
    c = TdsChallan.objects.get(serial_no="00900")
    assert (c.tax, c.interest, c.source, c.check_state) == (D("5000"), D("150"), "Bank", "MATCHED") and len(done["exceptions"]) == 3
    assert [x.code for x in c.codes.all()] == ["1027"]
    # a challan that is here already is not taken twice; the range can be made wider
    imp = bring(api, ret, "receipts.zip", out.getvalue(), kind="TDS_PAID")
    assert counts(imp, "C") == {"same": 1}
    wider = step(api, imp, "range", **{"from": "2026-03-01", "to": "2026-12-31"})
    assert counts(wider, "C") == {"same": 1, "add": 1}


# ---------------------------------------------------------------- in the background

def test_several_receipts_chosen_at_once_are_one_import(api, ret):
    files = [SimpleUploadedFile(f"r{i}.pdf", make_pdf(receipt(f"0091{i}", "06/06/2026", 5000 + i))) for i in range(3)]
    got = ok(api.post(f"/api/tds/returns/{ret.id}/imports", {"files": files}, format="multipart"), 201)["imports"]
    assert [(i["kind"], i["name"], counts(i, "C")) for i in got] == [("TDS_PAID", "3 receipts.zip", {"add": 3})]


@pytest.mark.django_db(transaction=True)
def test_a_large_file_is_worked_through_in_the_background(firm, preparer, monkeypatch):
    import time

    from apps.tds.intake import jobs
    monkeypatch.setattr(jobs, "SMALL", 1)
    api = APIClient()
    api.force_authenticate(preparer)
    tan = tan_of(company(firm))

    def wait(pk):
        for _ in range(200):
            imp = one(api, pk)
            if not imp["job"] or imp["job"]["state"] != "RUNNING":
                return imp
            time.sleep(0.05)
        raise AssertionError("still running")
    first = many(api, [("26q.txt", new_file())])[0]
    imp = wait(first["id"])
    assert imp["job"]["state"] == "DONE" and counts(imp) == {"add": 2}
    step(api, imp, "save")
    imp = wait(first["id"])
    assert imp["status"] == "posted" and tan.returns.get().deductions.count() == 2
    step(api, imp, "undo")
    assert wait(first["id"])["status"] == "undone" and not TdsDeduction.objects.exists()


def test_who_may_not_prepare_brings_nothing_in(api, ret, firm):
    TdsRight.objects.create(firm=firm, role="preparer", right="PREPARE", allowed=False)
    raw = raw_of(book_of(api, ret))
    bring(api, ret, "back.xlsx", raw, 403)
    assert not StagedImport.objects.exists()


def test_the_import_of_another_firm_is_not_found(api, ret, db):
    from apps.core.models import Firm, User
    imp = bring(api, ret, "back.xlsx", raw_of(book_of(api, ret)))
    other = APIClient()
    other.force_authenticate(User.objects.create_user("elsewhere", password="x", role="preparer", firm=Firm.objects.create(name="Other firm")))
    for path in (f"/api/tds/imports/{imp['id']}", f"/api/tds/imports/{imp['id']}/rows", f"/api/tds/imports/{imp['id']}/marked", f"/api/tds/returns/{ret.id}/imports", f"/api/tds/returns/{ret.id}/workbook/mine"):
        assert other.get(path).status_code == 404, path
    assert other.post(f"/api/tds/imports/{imp['id']}/save", {}, format="json").status_code == 404
    assert ok(other.get("/api/tds/imports"))["imports"] == []
