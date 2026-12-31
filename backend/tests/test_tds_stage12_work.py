"""Stage 12T: working in the file. J2, J9 to J12, J14, J15, and what the browser showed while the workspace was built."""
import time

import pytest

from apps.core.models import Client
from apps.tds.firm import dues
from apps.tds.making import writer
from apps.tds.models import RESIDENT, TCS, Deductee, PanForm, TanRegistration, TdsChallan, TdsYearFile
from apps.tds.work import demo, files
from conftest import day_is

from tests.test_tds_stage9 import api_of, ok, refused
from tests.test_tds_stage12 import FORMS, URL, at, cells, in_list, opened, typed

pytestmark = pytest.mark.django_db


@pytest.fixture
def file(firm, preparer):
    day_is(2026, 12, 31)
    return demo.load(firm, preparer)


@pytest.fixture
def api(preparer):
    day_is(2026, 12, 31)
    return api_of(preparer)


# ---------------------------------------------------------------- J2: a New File without a TAN

def test_j2_all_sixteen_screens_open_without_a_tan(api):
    where = ok(api.get(URL))
    assert (where["file"], where["form"], where["quarter"], where["screen"]) == ("new", "138", 1, "deductor")
    first = ok(api.get(f"{URL}/new/138/1/deductor"))
    typed_there = [r["key"] for r in first["left"] + first["right"] if r.get("value")]
    assert typed_there == [] and first["errors"] > 0
    for form in FORMS:
        for quarter in (1, 2, 3, 4):
            d = ok(api.get(f"{URL}/new/{form}/{quarter}/deduction"))
            assert d["rows"] and d["count"] == 0 and d["least"] >= 8 and d["salary"] == (form == "138" and quarter == 4), (form, quarter)
    refused(api.get(f"{URL}/new/140/4/salary"), code=404)
    assert TanRegistration.objects.filter(client__unsaved=True).count() == 1, "one New File, however many screens are opened"


def test_j2_typed_saved_and_there_again(api, firm, preparer):
    who = typed(api, "new", "140", 4, "deductee", "name", "Asha Traders")["now"]
    d = typed(api, "new", "140", 4, "deductee", "pan", "AAAFA1111A", who)
    assert cells(d, 1)["type"] == "Non Company"
    c = typed(api, "new", "140", 4, "challan", "date", "7/2/27")["now"]
    for key, text in (("section", "1006"), ("tax", "2000"), ("serial", "77"), ("bsr", "1234567")):
        typed(api, "new", "140", 4, "challan", key, text, c)
    challan = int(c)
    row = typed(api, "new", "140", 4, "deduction", "party", "Asha Traders(1)", challan=challan)["now"]
    row = typed(api, "new", "140", 4, "deduction", "amount", "100000", row, challan)["now"]
    typed(api, "new", "140", 4, "deduction", "paid", "15/1/27", row, challan)
    assert Client.objects.filter(firm=firm).count() == 0, "an unsaved file is no client yet"
    dues.Office(firm).statements(), dues.Office(firm).deposits()  # and is nobody's work: the reminders stopped here once
    refused(api.patch(f"{URL}/files/new", {"name": "Asha"}, format="json"), "status of the new client")
    refused(api.patch(f"{URL}/files/new", {"name": "Asha", "status": "INDIVIDUAL"}, format="json"), "birth")
    made = ok(api.patch(f"{URL}/files/new", {"name": "Asha", "status": "FIRM"}, format="json"))
    d = opened(api, made["id"], "140", 4)
    assert d["file"]["name"] == "Asha" and (cells(d, 1)["party"], cells(d, 1)["tax"], cells(d, 1)["section"][:4]) == ("Asha Traders(1)", "2,000", "1006")
    assert ok(api.get(URL))["file"] == made["id"] and Client.objects.get(firm=firm).name == "Asha"


def test_the_status_of_a_new_client_comes_from_the_pan_or_the_type(api, preparer):
    look = lambda: ok(api.get(f"{URL}/files/new"))["status"]
    assert look() == ""
    typed(api, "new", "138", 1, "deductor", "deductor_type", "Company")
    assert look() == "DOMESTIC_CO"
    typed(api, "new", "138", 1, "deductor", "pan", "AAAAA1111A")
    assert look() == "AOP"
    typed(api, "new", "138", 1, "deductor", "pan", "PAN Not Required")
    typed(api, "new", "138", 1, "deductor", "deductor_type", "State Government")
    assert look() == files.GOVERNMENT


def test_the_lists_of_rows_that_come_later_are_there_from_the_start(api, preparer):
    """The rows of a government office come with the type of the deductor, the type of payment with the date of a challan. Their lists came with the next reload only."""
    first = ok(api.get(f"{URL}/new/140/1/deductor"))
    assert not first["govt"] and "Agriculture" in [x["label"] for x in first["lists"]["TD-37"]]
    typed(api, "new", "140", 1, "deductor", "deductor_type", "Central Government")
    assert "Agriculture" in str(typed(api, "new", "140", 1, "deductor", "ministry", "Agriculture")["govt"])
    assert ok(api.get(f"{URL}/new/140/1/challan"))["lists"]["TD-16"]


@pytest.mark.parametrize("number,fy", [("140", "2026-27"), ("26Q", "2025-26")])
def test_what_is_typed_for_the_deductor_is_kept_or_refused(api, preparer, number, fy):
    """A PAO code typed in 2026-27 vanished without a word."""
    file = files.start(preparer, fy)
    where = at(file, number, 1, "deductor") + "/cell"
    ok(api.post(where, {"key": "deductor_type", "text": "Central Government"}, format="json"))
    given = {"deductor_type": "Central Government", "pan": "AAAGD1111A", "p_pan": "ABCPA5678L", "pincode": "560001", "p_pincode": "560001", "mobile": "9800000001", "p_mobile": "9800000002", "email": "a@example.com", "p_email": "b@example.com",
             "ain": "1000005", "pao_reg": "1234567", "std": "080", "p_std": "080", "phone": "20000001", "p_phone": "20000002", "tan": "BLRD12345E"}
    first = ok(api.get(at(file, number, 1, "deductor")))
    lost = []
    for r in [*first["left"], *first["right"], *first["govt"]]:
        if r["key"].startswith("_") or r["flags"].get("lock") or r["flags"].get("head"):
            continue
        text = given.get(r["key"]) or (first["lists"][r["list"]][0]["label"] if r["list"] in first["lists"] and first["lists"][r["list"]] else "ABC 1")
        got = api.post(where, {"key": r["key"], "text": text}, format="json")
        if got.status_code == 200:
            now = {x["key"]: x["value"] for part in ("left", "right", "govt") for x in got.json()[part]}
            if (now.get(r["key"]) or "").lower() != text.lower():
                lost.append((r["key"], text, now.get(r["key"])))
        elif r["key"] not in ("government_state", "gstin"):  # refused, with the reason
            lost.append((r["key"], text, got.json()["detail"]))
    assert not lost, lost


def test_a_government_office_pays_by_book_entry(api, preparer):
    typed(api, "new", "140", 1, "deductor", "deductor_type", "Central Government")
    c = typed(api, "new", "140", 1, "challan", "date", "30/4/26")["now"]
    said = lambda: [e["key"] for e in ok(api.get(f"{URL}/new/140/1/errors"))["errors"] if e["screen"] == "challan"]
    assert cells(opened(api, "new", "140", 1, "challan"), 1)["minor"].startswith("Self") and "minor" not in said()
    typed(api, "new", "140", 1, "challan", "minor", "", c)
    held = TdsChallan.objects.get(pk=int(c))
    assert held.book_entry and not held.minor_head and "minor" not in said() and cells(opened(api, "new", "140", 1, "challan"), 1)["minor"] == "Book entry"
    typed(api, "new", "140", 1, "challan", "minor", "Advance Tax - 100", c)
    held.refresh_from_db()
    assert not held.book_entry and held.minor_head
    typed(api, "new", "140", 1, "deductor", "deductor_type", "Company")
    typed(api, "new", "140", 1, "challan", "minor", "", c)
    assert "minor" in said(), "a company pays with a challan"


def test_a_tan_belongs_to_one_file(api, file):
    refused(api.post(f"{URL}/new/138/1/deductor/cell", {"key": "tan", "text": "AAAA11111A"}, format="json"), "already", code=409)


# ---------------------------------------------------------------- J9 to J12

def test_j9_the_errors_of_quarter_3_are_corrected(api, file):
    d = ok(api.get(f"{URL}/{file.pk}/140/3/errors"))
    bank, day = d["errors"]
    typed(api, file, "140", 3, "challan", bank["key"], "1234567", bank["column"])
    d = typed(api, file, "140", 3, "deduction", day["key"], "31-Oct-2026", day["column"], day["challan"])
    assert d["errors"] == 0 and in_list(api, file, "140", 3) == []


def test_j10_without_a_pan(api, file):
    who = typed(api, file, "143", 2, "deductee", "name", "Scrap buyer")["now"]
    typed(api, file, "143", 2, "deductee", "pan", "PAN Not Available", who)
    typed(api, file, "143", 2, "deductee", "type", "Non Company", who)
    c = int(typed(api, file, "143", 2, "challan", "date", "7/9/26")["now"])
    typed(api, file, "143", 2, "challan", "section", "1073", str(c))
    n = next(x["id"] for x in opened(api, file, "143", 2, "deductee")["columns"] if x["cells"]["name"] == "Scrap buyer")
    name = next(x for x in opened(api, file, "143", 2)["lists"].values() for x in x if x["label"].startswith("Scrap buyer("))["label"]
    row = typed(api, file, "143", 2, "deduction", "party", name, challan=c)["now"]
    row = typed(api, file, "143", 2, "deduction", "amount", "100000", row, c)["now"]
    d = typed(api, file, "143", 2, "deduction", "paid", "1/8/26", row, c)
    assert n and d["columns"][-1]["cells"]["tax"] == "5,000" and d["columns"][-1]["cells"]["reason"].startswith("C")
    # the commission of quarter 3 was deducted at 2% and is due at 20%
    tab = ok(api.get(f"{URL}/{file.pk}/140/3/report/short"))["tabs"][0]
    assert [x["cells"][2:3] + x["cells"][8:9] + x["cells"][10:] for x in tab["rows"]] == [["Modern Stationers", "600", "6,000", "5,400"]]
    c = int(typed(api, file, "140", 4, "challan", "date", "7/2/27")["now"])
    typed(api, file, "140", 4, "challan", "section", "1031", str(c))
    row = typed(api, file, "140", 4, "deduction", "party", "Modern Stationers(6)", challan=c)["now"]
    row = typed(api, file, "140", 4, "deduction", "amount", "6000000", row, c)["now"]
    d = typed(api, file, "140", 4, "deduction", "paid", "15/1/27", row, c)
    assert d["columns"][-1]["cells"]["tax"] == "50,000", "purchase of goods: 5% and not 20%, of what is above 50 lakh"


def test_j11_a_value_outside_the_list_is_refused_three_times(api, file):
    before = opened(api, file, "140", 1, "deductee")
    column = before["columns"][0]["id"]
    refused(api.post(at(file, "140", 1, "deductee") + "/cell", {"column": column, "key": "type", "text": "Compny"}, format="json"), "list")
    rows = {"rows": [["Name", "PAN", "Type of Deductee"], ["New Payee", "AAACZ1111A", "Compny"]], "at": [], "save": True}
    got = ok(api.post(at(file, "140", 1, "deductee") + "/paste", rows, format="json"))
    assert "Choose a value from the list" in str(got)
    assert opened(api, file, "140", 1, "deductee")["columns"] == before["columns"] and not Deductee.objects.filter(name="New Payee").exists()


def test_j12_the_older_year(api, file):
    year = ok(api.post(f"{URL}/files/{file.pk}/year", {"fy": "2025-26"}, format="json"))
    d = opened(api, year["id"], "26Q", 4)
    assert (d["year_word"], d["form"]["number"], d["locked"], d["errors"]) == ("Fin.Year", "26Q", True, 0)
    assert [f["number"] for f in d["forms"]] == ["24Q", "26Q", "27Q", "27EQ"] and "194J(b)" in cells(d, 1)["section"]
    line = next(x for x in ok(api.get(f"{URL}/{year['id']}/26Q/4/report/interest"))["tabs"][0]["rows"] if x["cells"][1].startswith("Greenfield"))["cells"]
    assert (line[6:8], line[14:16]) == (["2", "120"], ["3", "180"])


# ---------------------------------------------------------------- J14: no page of the Firm view is empty with the demo client

PAGES = {"Work": "/api/tds/dashboard", "TANs": "/api/tds/tans", "Tasks": "/api/tds/tasks", "Filed returns": "/api/tds/status", "Certificates": "/api/tds/certificates", "Forms by PAN": "/api/tds/by-pan", "Reports": "/api/tds/reports", "Tax audit": "/api/tds/audit", "Rates and dates": "/api/tds/rates"}


def test_j14_every_page_of_the_firm_view_has_a_row(api, file):
    for name, url in PAGES.items():
        r = api.get(url)
        assert r.status_code == 200, (name, url, r.status_code)
        assert ("Sahyadri" in str(r.json())) or (name == "Rates and dates" and r.json()), name
    assert PanForm.objects.get(firm=file.firm).demo


def test_the_demo_with_a_filed_form_by_pan_goes_away_too(firm, file):
    form = PanForm.objects.get(firm=firm)
    form.locked = True
    form.save()
    assert demo.remove(firm) and not PanForm.objects.filter(firm=firm).exists() and not Client.everyone.filter(firm=firm).exists()


# ---------------------------------------------------------------- J15

def test_j15_five_hundred_deductions_stay_fast(api, file, firm):
    ret, challan = files.ret_of(file, RESIDENT, 4), None
    who = Deductee.objects.get(firm=firm, name="Greenfield Works Pvt Ltd")
    challan = TdsChallan.objects.get(pk=int(typed(api, file, "140", 4, "challan", "date", "7/2/27")["now"]))
    typed(api, file, "140", 4, "challan", "section", "1024", str(challan.pk))
    from apps.tds import deductions
    deductions.save(ret, [{"deductee": who.pk, "code": "1024", "amount": 10000 + n, "paid_on": "2027-01-15", "challan": challan.pk} for n in range(500)])
    began = time.perf_counter()
    d = ok(api.get(at(file, "140", 4), {"challan": challan.pk}))
    shown = time.perf_counter() - began
    assert d["count"] == 500
    began = time.perf_counter()
    d = typed(api, file, "140", 4, "deduction", "amount", "55555", d["columns"][250]["id"], challan.pk)
    changed = time.perf_counter() - began
    assert len(d["columns"]) == 1 and d["columns"][0]["cells"]["tax"] == "1,111", "only the column that changed is sent"
    assert shown < 4 and changed < 4, (shown, changed)


def test_pasted_rows_are_saved_together_and_come_out_as_if_typed(api, file, monkeypatch):
    """500 rows took minutes one by one. Together they give the same figures, and a wrong or unfinished row is told as before."""
    from apps.tds.work import table
    c = int(typed(api, file, "140", 4, "challan", "date", "7/2/27")["now"])
    typed(api, file, "140", 4, "challan", "section", "1024", str(c))
    head = ["Name", "Amount Paid / Credited", "Paid / Credited Date", "Deducted and deposited - Tax"]
    few = [["Greenfield Works Pvt Ltd(2)", "20000", "15/1/27", ""], ["Greenfield Works Pvt Ltd(2)", "90000", "10/1/27", ""], ["Modern Stationers(6)", "40000", "12/1/27", ""], ["Nobody", "100", "12/1/27", ""],
           ["Karthik Rao(1)", "50000", "12/1/27", "777"], ["Karthik Rao(1)", "50000", "", ""], ["Karthik Rao(1)", "9000", "14/1/27", ""], ["Karthik Rao(1)", "5000", "32/1/27", ""]]

    def pasted(rows, save=True):
        got = ok(api.post(at(file, "140", 4) + "/paste", {"rows": [head, *rows], "at": [], "save": save, "challan": c}, format="json"))
        there = [x["cells"] for x in opened_at(api, file, c)["columns"]]
        for x in opened_at(api, file, c)["columns"]:
            ok(api.post(at(file, "140", 4) + "/delete", {"column": x["id"], "challan": c}, format="json"))
        return [(x["error"], x["unfinished"]) for x in got["rows"]], sorted(there, key=str)
    together = pasted(few)
    assert [bool(e) for e, _ in together[0]] == [False, False, False, True, False, False, False, True] and [n for n, (_, u) in enumerate(together[0]) if u] == [5, 6]  # no date; no rate for an individual under this section
    assert pasted(few, save=False) == (together[0], []), "looking at them first leaves nothing"
    with monkeypatch.context() as m:
        m.setattr(table, "put_together", lambda *a: {})
        assert pasted(few) == together
    began = time.perf_counter()
    said, there = pasted([["Greenfield Works Pvt Ltd(2)", str(10000 + n), "15/1/27", ""] for n in range(60)])
    assert not any(e for e, _ in said) and len(there) == 60 and time.perf_counter() - began < 60


def opened_at(api, file, challan):
    return ok(api.get(at(file, "140", 4), {"challan": challan}))


# ---------------------------------------------------------------- what else came up

def test_the_answers_of_a_deductee_go_into_the_file(api, file):
    ret = files.ret_of(file, TCS, 1)
    row = ret.deductions.select_related("deductee").first()
    row.deductee.more = {**row.deductee.more, "opt_out": "Y", "non_res": "Y", "pe": "N"}
    assert writer.answers(row) == {**{k: v for k, v in row.extra.items() if v}, "opting_out": "Y", "resident": "N", "pe": "N"}
    row.extra = {"opting_out": "N"}
    assert writer.answers(row)["opting_out"] == "N", "what the row itself says comes first"


def test_the_window_before_a_government_page_has_no_password(api, file):
    d = ok(api.get(f"{URL}/{file.pk}/140/2/report/login"))
    rows = {x["cells"][0]: x["cells"][1] for x in d["tabs"][0]["rows"]}
    assert rows["Saved login"] == "no" and rows["TAN"] == "AAAA11111A" and not any("password" in k.lower() for k in rows)


def test_the_name_in_the_department_is_noted_and_not_typed(api, file):
    refused(api.post(at(file, "138", 1, "deductor") + "/cell", {"key": "dept_name", "text": "X"}, format="json"), "filled by the software")
    assert api.put(f"{URL}/{file.pk}/138/1/department-name", {"name": "SAHYADRI  TRADERS"}, format="json").status_code == 204
    row = next(r for r in ok(api.get(at(file, "138", 1, "deductor")))["left"] if r["key"] == "dept_name")
    assert row["value"] == "SAHYADRI TRADERS"


def test_the_first_visit_opens_the_demo_and_later_the_last_file(api, firm, preparer, file):
    assert ok(api.get(URL))["file"] == file.pk
    older = TdsYearFile.objects.get(tan=file.tan, fy="2025-26")
    ok(api.get(at(older, "26Q", 4)))
    assert ok(api.get(URL))["file"] == older.pk
