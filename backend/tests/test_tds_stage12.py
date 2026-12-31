"""Stage 12T: the workspace. The demo client typed in through the screens' own functions, with the figures of the brief (J6 to J8)."""
import pytest

from apps.core.models import AuditLog, Client, Firm, User
from apps.tds.models import (NON_RESIDENT, RESIDENT, SALARY, TCS, Deductee, TanRegistration, TdsReturn, TdsTask, TdsYearFile)
from apps.tds.work import demo, errors, files, form, salary_screen, table
from conftest import day_is

from tests.tdskit import D
from tests.test_tds_stage9 import api_of, ok, refused

pytestmark = pytest.mark.django_db
URL = "/api/tds/work"
FORMS = {"138": SALARY, "140": RESIDENT, "144": NON_RESIDENT, "143": TCS}


@pytest.fixture
def file(firm, preparer):
    day_is(2026, 12, 31)
    return demo.load(firm, preparer)


@pytest.fixture
def api(preparer):
    return api_of(preparer)


def at(file, number, quarter, screen="deduction"):
    return f"{URL}/{getattr(file, 'pk', file)}/{number}/{quarter}/{screen}"


def opened(api, file, number, quarter, screen="deduction", n=1):
    """The screen, with the n-th challan chosen."""
    d = ok(api.get(at(file, number, quarter, screen)))
    if screen == "deduction" and n > 1:
        d = ok(api.get(at(file, number, quarter, screen), {"challan": d["challans"][n - 1]["id"]}))
    return d


def typed(api, file, number, quarter, screen, key, text, column="", challan=None):
    return ok(api.post(at(file, number, quarter, screen) + "/cell", {"column": column, "key": key, "text": text, "challan": challan}, format="json"))


def cells(d, n):
    return d["columns"][n - 1]["cells"]


def said(d):
    t = d["totals"]
    return t["amount"], t["used"], t["balance"]


def in_list(api, file, number, quarter):
    return [(e["where"], str(e["no"]), e["field"], e["text"]) for e in ok(api.get(f"{URL}/{file.pk}/{number}/{quarter}/errors"))["errors"]]


# ---------------------------------------------------------------- J6

def test_j6_form_138(api, file):
    assert said(opened(api, file, "138", 1)) == ("20,692", "20,692", "0")
    assert said(opened(api, file, "138", 2)) == ("2,66,798", "30,696", "2,36,102")
    assert in_list(api, file, "138", 1) == []


def test_j6_form_140_quarter_1(api, file):
    for n, amount in ((1, "11,525"), (2, "6,000"), (3, "2,400")):
        assert said(opened(api, file, "140", 1, n=n)) == (amount, amount, "0")
    assert in_list(api, file, "140", 1) == []


def test_j6_form_140_quarter_2(api, file):
    d = opened(api, file, "140", 2)
    assert d["challans"][0]["total"] == "62,101" and d["challans"][0]["date"] == "16-Sep-2026"
    assert said(d) == ("58,597", "15,575", "43,022")
    assert [(c["cells"]["tax"], c["cells"]["rate"]) for c in d["columns"]] == [("5,860", "1.0001"), ("9,715", "2.0000")]
    assert said(opened(api, file, "140", 2, n=2)) == ("2,66,798", "30,696", "2,36,102")


def test_j6_form_140_quarter_3(api, file):
    assert in_list(api, file, "140", 3) == [("Challan", "1", "Bank Branch Code", "Mandatory Field"), ("Deduction", "2", "Deduction Date", "Mandatory Field")]
    d = opened(api, file, "140", 3, n=2)
    assert said(d) == ("3,000", "1,560", "1,440") and cells(d, 2)["short"] == "5,400"


def test_j6_forms_144_and_143(api, file):
    d = opened(api, file, "144", 1)
    c = cells(d, 1)
    assert (c["amount"], c["tax"], c["cess"], c["totalTax"]) == ("10,00,000", "2,00,000", "8,000", "2,08,000") and d["totals"]["balance"] == "0"
    d = opened(api, file, "143", 1)
    assert (cells(d, 1)["amount"], cells(d, 1)["tax"], d["totals"]["balance"]) == ("5,00,000", "10,000", "0")


SALARY_OF = {"gross": ("18,00,000", "15,00,000"), "ti": ("17,25,000", "14,25,000"), "it": ("1,45,000", "93,750"), "scess": ("5,800", "3,750"), "net": ("1,50,800", "97,500"), "tds": ("25,132", "16,252"), "sshort": ("1,25,668", "81,248")}


def test_j6_the_salary_of_quarter_4(api, file):
    d = opened(api, file, "138", 4, "salary")
    assert [c["cells"]["name"] for c in d["columns"]] == ["Anand Shetty(1)", "Divya Menon(2)"]
    for key, want in SALARY_OF.items():
        assert tuple(c["cells"][key] for c in d["columns"]) == want, key


def test_j7_leaving_the_new_regime_and_coming_back(api, file):
    d = opened(api, file, "138", 4, "salary")
    anand = d["columns"][0]["id"]
    ret = files.ret_of(file, SALARY, 4)
    s = salary_screen.employees(ret)[0]
    demo.put_details(s, {"s17_1": [{"kind": "basic", "amount": "1200000"}], "allowances": [{"kind": "hra", "received": "480000", "rent_paid": "540000", "city": "other", "landlord_name": "Owner", "landlord_pan": "AAAPL1111A"}, {"kind": "da_other", "received": "120000"}]})
    typed(api, file, "138", 4, "salary", "opt", "Yes", anand)
    c = cells(opened(api, file, "138", 4, "salary"), 1)
    assert (c["exempt"], c["gross"], c["std"], c["ti"], c["it"]) == ("4,20,000", "13,80,000", "50,000", "13,30,000", "2,11,500")
    typed(api, file, "138", 4, "salary", "opt", "No", anand)
    c = cells(opened(api, file, "138", 4, "salary"), 1)
    assert {k: c[k] for k in SALARY_OF} == {k: v[0] for k, v in SALARY_OF.items()}


def test_j8_a_deduction_typed_in_the_next_empty_column(api, file):
    d = opened(api, file, "140", 1)
    challan = d["challan"]
    now = typed(api, file, "140", 1, "deduction", "party", "Nandi Engineering Pvt Ltd(3)", challan=challan)["now"]
    assert now.startswith("d")
    typed(api, file, "140", 1, "deduction", "amount", "100000", now, challan)
    d = typed(api, file, "140", 1, "deduction", "paid", "1/5/26", now, challan)
    c = next(x["cells"] for x in d["columns"] if x["id"] == d["now"])
    assert (c["paid"], c["ded"], c["tax"], c["rate"]) == ("01-May-2026", "01-May-2026", "10,000", "10.0000") and c["section"].startswith("1027")
    assert d["totals"]["balance"] == "-10,000" and d["errors"] == 1
    assert "more than the challan" in in_list(api, file, "140", 1)[0][3]
    d = ok(api.post(at(file, "140", 1) + "/delete", {"column": d["now"], "challan": challan}, format="json"))
    assert d["totals"]["balance"] == "0" and d["errors"] == 0


# ---------------------------------------------------------------- the demo client itself

def test_the_demo_has_an_older_file_and_goes_away_with_one_button(firm, preparer, file, client_meera):
    older = TdsYearFile.objects.get(tan=file.tan, fy="2025-26")
    ret = files.ret_of(older, RESIDENT, 4)
    assert ret.locked and ret.token_no == "DEMO-PRN-0001" and ret.ack_no == "DEMO-ACK-0001" and [d.amount for d in ret.defaults.all()] == [180]
    assert TdsTask.objects.filter(tan=file.tan).exists() and files.last(preparer)["id"] == file.pk
    assert demo.load(firm, preparer).pk == file.pk, "a second time it is only opened"
    assert demo.remove(firm) and not TanRegistration.objects.filter(firm=firm).exists() and not Deductee.objects.filter(firm=firm).exists()
    assert list(Client.everyone.filter(firm=firm)) == [client_meera] and AuditLog.objects.filter(action="demo_removed").exists()
    assert not demo.remove(firm)
    assert demo.load(firm, preparer).name == file.name
