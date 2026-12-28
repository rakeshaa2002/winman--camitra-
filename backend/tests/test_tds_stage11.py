"""Stage 11T: the demo firm, "Demo" on every page and file, and no figure or form number typed into the code."""
import ast
import io
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from openpyxl import load_workbook

from apps.core.models import Client, Firm, User
from apps.tds import demo, reports
from apps.tds.management.commands.seed_tds_demo import DATA
from apps.tds.models import (CORRECTION, NON_RESIDENT, PROPERTY, RESIDENT, SALARY, TCS, Deductee, PanForm, TanRegistration, TdsReturn, TdsSalary, TdsTask)
from conftest import day_is

from tests.tdskit import D, challan_of, company, pay, payee, ret_of, tan_of
from tests.test_tds_stage9 import api_of, ok

pytestmark = pytest.mark.django_db
URL = "/api/tds"
ROOT = Path(__file__).resolve().parents[1] / "apps" / "tds"


def seeded(settings, on=(2026, 12, 28)):
    settings.DEBUG = True
    day_is(*on)
    out = io.StringIO()
    call_command("seed_tds_demo", stdout=out)
    return out.getvalue()


# ---------------------------------------------------------------- 14.1

def test_the_demo_command_is_not_for_a_live_site(settings, firm):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="never for a live site"):
        call_command("seed_tds_demo")
    settings.DEBUG = True
    day_is(2026, 6, 1)
    with pytest.raises(CommandError, match="has not come yet"):
        call_command("seed_tds_demo")
    assert not TanRegistration.objects.filter(demo=True).exists()


def test_the_demo_firm(settings, firm, client_meera):
    before = (Client.everyone.filter(firm=firm).count(), User.objects.filter(firm=firm).count())
    assert "tds-preparer and tds-reviewer" in seeded(settings)
    office = Firm.objects.get(name=json.loads(DATA.read_text(encoding="utf-8"))["firm"])
    assert (Client.everyone.filter(firm=firm).count(), User.objects.filter(firm=firm).count()) == before, "another firm was touched"
    works = Client.objects.get(firm=office, assessee_status="domestic_company")
    assert works.tans.count() == 2 and all(t.demo for t in works.tans.all())
    have = {(r.purpose, r.fy, r.quarter, r.kind) for r in TdsReturn.objects.filter(firm=office)}
    assert {(RESIDENT, "2026-27", q, "REGULAR") for q in (1, 2, 3)} | {(RESIDENT, "2025-26", 4, "REGULAR"), (NON_RESIDENT, "2026-27", 3, "REGULAR"), (TCS, "2026-27", 3, "REGULAR")} <= have
    for r in TdsReturn.objects.filter(firm=office, purpose=SALARY):
        assert r.deductions.values("deductee").distinct().count() == 5
    # both regimes, worked out by the income tax engine: 15,00,000 and 12,00,000 (nil after the rebate) in the new one, 10,00,000 in the old one
    tax = {s.deductee.name: (s.computation.filing_regime, D(s.figures["by"][s.computation.filing_regime]["tax"])) for s in TdsSalary.objects.filter(firm=office).select_related("deductee", "computation")}
    assert len(tax) == 5 and {r for r, _ in tax.values()} == {"new", "old"} and tax["Esha Nair"] == ("new", D(105000)) and tax["Hari Menon"] == ("old", D(112500))
    q1, q2 = (TdsReturn.objects.get(firm=office, purpose=RESIDENT, fy="2026-27", quarter=q, kind="REGULAR") for q in (1, 2))
    assert q1.locked and q2.locked and q2.status == "DEFAULTS" and q2.defaults.count() == 1
    assert all(r.challan_id for r in q2.deductions.all()) and all(D(c.balance if hasattr(c, "balance") else 0) >= 0 for c in q2.tan.challans.all())
    # the correction is about one PAN, and nothing else
    correction = TdsReturn.objects.get(firm=office, kind=CORRECTION)
    api = api_of(User.objects.get(username="tds-preparer"))
    items = ok(api.get(f"{URL}/returns/{correction.pk}/changes"))["items"]
    assert [(x["kind"], x["types"]) for x in items] == [("payment", ["C5"])]
    # one house for 60,00,000 with a stamp value of 65,00,000: the example of the brief
    form = PanForm.objects.get(firm=office)
    assert (form.purpose, form.demo, form.locked, form.rows.get().tax) == (PROPERTY, True, True, D(65000))
    assert TdsTask.objects.filter(firm=office).exists()
    # a second run leaves everything as it is
    n = TdsReturn.objects.count()
    assert "there already" in seeded(settings) and TdsReturn.objects.count() == n
    _every_file_says_demo(api, api_of(User.objects.get(username="tds-reviewer")), office, works, form)


def _words(content: bytes, ending: str) -> str:
    if ending == "xlsx":
        book = load_workbook(io.BytesIO(content))
        return " ".join([*(str(c.value) for s in book for row in s.iter_rows() for c in row if c.value is not None), *(s.oddHeader.center.text or "" for s in book)])
    if ending == "pdf":
        from pypdf import PdfReader
        pages = [p.extract_text() for p in PdfReader(io.BytesIO(content)).pages]
        assert all("DEMO" in p for p in pages), "a page without the word"
        return " ".join(pages)
    import zipfile
    return zipfile.ZipFile(io.BytesIO(content)).read("word/document.xml").decode()


def _every_file_says_demo(api, boss, office, works, form):
    ret, filed = TdsReturn.objects.get(firm=office, purpose=RESIDENT, fy="2026-27", quarter=3), TdsReturn.objects.get(firm=office, purpose=RESIDENT, fy="2026-27", quarter=2)
    correction = TdsReturn.objects.get(firm=office, kind=CORRECTION)
    kinds = [r["value"] for r in ok(api.get(f"{URL}/reports"))["reports"]]
    of = [*((f"{URL}/returns/{ret.pk}/paper/{k}", {}) for k in reports.PAPERS if k != "changes"), (f"{URL}/returns/{correction.pk}/paper/changes", {}), *((f"{URL}/reports/{works.pk}/{k}", {"fy": "2026-27"}) for k in kinds),
          (f"{URL}/audit/{works.pk}/2026-27", {}), (f"{URL}/by-pan/{form.pk}/worksheet", {}), (f"{URL}/dashboard", {}), (f"{URL}/status", {}), (f"{URL}/certificates", {})]
    assert len(kinds) == 9
    for url, params in of:
        for ending in ("xlsx", "pdf", "docx"):
            got = api.get(url, {**params, "as": ending})
            assert got.status_code == 200, (url, ending, got.content[:300])
            assert 'filename="DEMO_' in got["Content-Disposition"], (url, got["Content-Disposition"])
            assert re.search(r"demo", _words(got.content, ending), re.I) and "made-up data" in _words(got.content, ending), (url, ending)
    for what in ("blank", "mine", "only"):
        got = api.get(f"{URL}/returns/{ret.pk}/workbook/{what}")
        assert got.status_code == 200 and 'filename="DEMO_' in got["Content-Disposition"] and demo.SAID in _words(got.content, "xlsx")
    # and every page that has one client says it to the screen
    for url in (f"{URL}/returns/{ret.pk}", f"{URL}/returns/{filed.pk}/filing", f"{URL}/audit/{works.pk}/2026-27", f"{URL}/by-pan/{form.pk}", *(f"{URL}/tans/{t.pk}" for t in works.tans.all())):
        assert ok(api.get(url)).get("demo") is True, url
    assert all(r["demo"] for r in ok(api.get(f"{URL}/dashboard"))["rows"]) and all(r["demo"] for r in ok(api.get(f"{URL}/status"))["rows"])


def test_a_client_that_is_not_made_up_has_no_demo_on_its_papers(firm, preparer):
    tan = tan_of(company(firm))
    ret = ret_of(tan)
    pay(ret, payee(tan.client), "1023", "200000", "10-04-2026", challan_of(tan, "2000"))
    api = api_of(preparer)
    for kind in ("check", "interest", "draft"):
        got = api.get(f"{URL}/returns/{ret.pk}/paper/{kind}", {"as": "xlsx"})
        assert "DEMO" not in got["Content-Disposition"] and "made-up" not in _words(got.content, "xlsx")
    assert "DEMO" not in api.get(f"{URL}/reports/{tan.client.pk}/year", {"fy": "2026-27", "as": "pdf"})["Content-Disposition"]
    # a list with both: the lines are marked, and the list is not taken for made-up as a whole
    other = tan_of(company(firm, "AAACO1234E", "Other Limited"), "MUMD54321B", demo=True)
    pay(ret_of(other), payee(other.client, "Bela Branch", "ABCPB1234K"), "1023", "200000", "10-04-2026")
    got = api.get(f"{URL}/dashboard", {"as": "xlsx"})
    text = _words(got.content, "xlsx")
    assert "DEMO" not in got["Content-Disposition"] and "Other Limited (demo)" in text and "Demo Works Private Limited (demo)" not in text and demo.SOME in text


# ---------------------------------------------------------------- 14.4

FORMS = {"24Q", "26Q", "27Q", "27EQ", "26QB", "26QC", "26QD", "26QE", "138", "140", "141", "143", "144", "130", "131", "132", "133", "16A", "16B", "16C", "16D", "16E", "27D", "15G", "15H", "15CA", "24G", "26AS", "168", "145"}
SECTION = re.compile(r"(19[2-6][A-Z]*|206[A-Z]+|39[2-8]|427|234E)(\(.*)?")
RATES = {0.01, 0.015, 0.02, 0.05, 0.1, 0.2, 0.3, 0.75, 1.5, 5000, 20000, 30000, 50000, 100000, 240000, 250000, 600000, 1000000, 5000000}
PAISE = "0.01"  # a hundredth of a rupee, to which every amount is rounded: not a rate
KNOWN = {("filing/justify.py", 5000): "the most lines a report may have", ("pan_check.py", 100000): "the most bytes of an answer that are read",
         ("intake/columns.py", "15CA acknowledgement no."): "the heading of a column in Excel files that were made before"}


def test_no_rate_limit_section_or_form_number_is_typed_into_the_code():
    found = []
    for path in ROOT.rglob("*.py"):
        if "migrations" in path.parts or path.name == "seed_data.py":
            continue
        tree, name = ast.parse(path.read_text(encoding="utf-8")), path.relative_to(ROOT).as_posix()
        said = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr)}
        for n in ast.walk(tree):
            if not isinstance(n, ast.Constant) or isinstance(n.value, bool) or id(n) in said or n.value == PAISE or (name, n.value) in KNOWN:
                continue
            v = n.value
            number = v if isinstance(v, (int, float)) else float(v) if isinstance(v, str) and re.fullmatch(r"\d+(\.\d+)?", v) else None
            if number in RATES or isinstance(v, str) and (v in FORMS or SECTION.fullmatch(v) or len(v) < 200 and re.search(rf"\b[Ff]orm ({'|'.join(FORMS)})\b", v)):
                found.append(f"{name}:{n.lineno} {str(v)[:80]!r}")
    assert not found, "\n".join(found)


def test_no_rate_or_form_number_is_typed_into_the_screens():
    src = ROOT.parents[2] / "frontend" / "src"
    if not src.exists():
        pytest.skip("the screens are not here")
    found = []
    for path in [*src.glob("tds*.ts"), *src.glob("components/Tds*.tsx"), *src.glob("pages/Tds*.tsx")]:
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = re.sub(r"(^|\s)//.*$", "", line)
            for m in re.finditer(rf"(?<![\w.#-])({'|'.join(sorted(FORMS - {'130', '131', '132', '133', '138', '140', '141', '143', '144', '145', '168'}))}|0\.015|0\.02|20000|30000|50000)(?![\w%])|Form (1[34]\d)\b", line):
                found.append(f"{path.name}:{i} {line[max(0, m.start() - 40):m.end() + 20].strip()}")
    assert not found, "\n".join(found)
