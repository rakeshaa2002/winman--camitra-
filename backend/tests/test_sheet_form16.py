"""Form 16 and Form 26AS into the computation sheet. The samples are the ones supplied with it (tests/sheet_pack/samples): what the
PDF reader takes out of each PDF, and the amounts that must come out. The cases follow form16.test.js of the pack."""
import json
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.computation import services as cs
from apps.core.exceptions import BusinessRuleError
from apps.documents.models import Document
from apps.imports.models import Form26ASEntry
from apps.sheet import form16, rules, services
from apps.sheet.models import ItemRow
from conftest import day_is
from test_api import api  # noqa: F401  the browser with a login

AY = "2026-27"
SAMPLES = Path(__file__).parent / "sheet_pack" / "samples"
EXPECTED = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))


def pages(*names, change=lambda p: p):
    return json.dumps([change(json.loads((SAMPLES / f"{n}.json").read_text(encoding="utf-8"))) for n in names]).encode()


def files(*names):
    return [SimpleUploadedFile(f"{n}.pdf", b"%PDF-1.4 " + n.encode()) for n in names]


@pytest.fixture
def client_of(make_comp, settings, tmp_path):
    """client_of(PAN of the sample, born) -> an empty return of that person."""
    settings.MEDIA_ROOT = tmp_path

    def make(pan, born="1991-06-14"):
        comp = make_comp("new")
        c = comp.client
        c.pan, c.date_of_birth = pan, born
        c.save()
        c.refresh_from_db()
        comp.refresh_from_db()
        return comp
    return make


def read(comp, *names, mode="", **kw):
    done = form16.import_forms(comp, files(*names), pages(*names, **kw), mode)
    comp.refresh_from_db()
    return done


def figures(comp):
    return services.payload(comp)["figures"]


KAVYA = "AAZPR0000K"
PANS = {n: next(i["s"] for p in json.loads((SAMPLES / f"{n}.json").read_text(encoding="utf-8")) for i in p["items"] if len(i["s"]) == 10 and i["s"][3] == "P" and i["s"][:5].isalpha() and i["s"][5:9].isdigit())
        for n in ("asha-verma", "rohan-nair", "savitri-iyer")}


def said(done, label):
    return next(v for _, name, v in done["forms"][0]["report"] if label in name)


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["all-items", "other-layout", "older-form", "part-b-only", "password-AAZPR0000K"])
def test_every_amount_of_part_b_is_read(name):
    got = rules.call(AY, "form16", {"who": "i", "rows": [], "res": "r", "age": 30}, json.loads(pages(name)), {}, "")
    items = next(iter(got["kept"].values()))["form"]["b"]["items"]
    for k, want in EXPECTED[name].items():
        want = want if isinstance(want, list) else [want]
        if k not in items:
            assert want[-1] == 0, k
            continue
        assert (items[k]["v"], items[k]["gross"]) == (want[-1], want[0]), k


def test_every_item_reaches_the_sheet_and_the_file_is_kept(client_of):
    comp = client_of(KAVYA)
    done = read(comp, "all-items")
    form = done["forms"][0]
    assert (done["filled"], len(form["added"]), form["warnings"], form["missing"]) == (1, 28, [], [])
    assert all(c["same"] for c in form["compare"]) and len(form["compare"]) == 2
    assert comp.item_rows.count() == 28 and set(comp.item_rows.values_list("source", flat=True)) == {"f16:PNED00000B"}
    p = services.payload(comp)
    head = next(x for x in p["lines"] if x["t"] == "head" and x["s"] == "sal")
    assert head["o"] == "35,19,050"
    assert not [e for e in p["errors"] if e["row"].startswith("Salary")]
    assert (p["head"]["employer"], p["payroll"]) == ("govt", "old")
    f16 = next(d for d in p["documents"] if d["id"] == "f16")
    assert f16["answer"] == "yes" and f16["file"]["name"] == "all-items.pdf"
    assert Document.objects.get(pk=f16["file"]["id"]).document_type == "FORM_16"
    assert p["form16"][0]["employer"] == "DEMO WORKS PRIVATE LIMITED" and len(p["form16"][0]["report"]) > 60
    assert comp.client.address


def test_an_empty_sheet_starts_in_the_regime_of_the_employer(client_of):
    comp = client_of(KAVYA)
    read(comp, "all-items")  # the clock stands before the due date, so the old regime is open
    assert comp.filing_regime == "old"


def test_the_regime_stays_new_when_the_old_one_is_no_longer_open(client_of):
    comp = client_of(KAVYA)
    day_is(2026, 12, 26)
    done = read(comp, "all-items")
    assert comp.filing_regime == "new" and any("stays in the new regime" in n for n in done["forms"][0]["notes"])


@pytest.mark.parametrize("name, born, income, ti, tds", [("asha-verma", "1991-06-14", "13,33,000", 1225000, 70000), ("rohan-nair", "1988-01-01", "15,07,500", 1285500, 304500),
                                                         ("savitri-iyer", "1954-01-01", "5,50,000", 405000, 54000)])
def test_the_demo_clients(client_of, name, born, income, ti, tds):
    comp = client_of(PANS[name], born)
    read(comp, name)
    p = services.payload(comp)
    assert next(x for x in p["lines"] if x["t"] == "head" and x["s"] == "sal")["o"] == income
    assert p["figures"]["ti"] == ti and p["errors"] == []
    assert sum(Decimal(r.boxes["v"]) for r in comp.item_rows.filter(code="paid.sal")) == tds


def test_the_employers_nps_reaches_80ccd2_once(client_of):
    comp = client_of(PANS["asha-verma"])
    read(comp, "asha-verma")
    line = next(x for x in services.payload(comp)["lines"] if x["t"] == "auto" and x["label"].startswith("80CCD(2)"))
    assert line["v"] == "1,08,000"
    assert not comp.item_rows.filter(code="sal.nps").exists()


def test_part_a_and_part_b_in_two_files(client_of):
    comp = client_of(KAVYA)
    done = read(comp, "part-b-only", "part-a-only")
    assert len(done["forms"]) == 1 and done["forms"][0]["warnings"] == []
    assert comp.item_rows.filter(code="paid.sal").exists() and comp.item_rows.filter(code="sal.f16").exists()


def test_part_b_may_come_later_than_part_a(client_of):
    comp = client_of(KAVYA)
    first = read(comp, "part-a-only")
    assert any("Part B" in w for w in first["forms"][0]["warnings"])
    second = read(comp, "part-b-only")
    assert second["forms"][0]["warnings"] == []
    assert comp.item_rows.filter(code="paid.sal").count() == 1 and comp.item_rows.filter(code="sal.f16").exists()


def test_the_same_form_again_replaces_its_rows(client_of):
    comp = client_of(PANS["asha-verma"])
    read(comp, "asha-verma")
    n, was = comp.item_rows.count(), figures(comp)
    read(comp, "asha-verma")
    assert (comp.item_rows.count(), figures(comp)) == (n, was)


def test_another_person_is_refused(client_of):
    comp = client_of(PANS["asha-verma"])
    done = read(comp, "rohan-nair")
    assert done["filled"] == 0 and PANS["rohan-nair"] in done["forms"][0]["error"]
    assert not comp.item_rows.exists() and not Document.objects.filter(client=comp.client).exists()


def test_a_scan_is_refused_with_the_reason(client_of):
    comp = client_of(KAVYA)
    done = read(comp, "scan")
    assert "scan or photo" in done["problems"][0]["text"] and done["problems"][0]["file"] == "scan.pdf"
    assert not comp.item_rows.exists()


def test_typed_salary_is_replaced_or_kept(client_of):
    comp = client_of(PANS["asha-verma"])
    services.change(comp, [{"op": "add", "code": "sal.basic", "boxes": {"v": "500000"}}, {"op": "add", "code": "os.sb", "boxes": {"v": "10000"}}])
    assert read(comp, "asha-verma")["typed"] and comp.item_rows.count() == 2  # asked first, nothing changed
    read(comp, "asha-verma", mode="add")
    assert comp.item_rows.filter(code="sal.basic").exists()
    read(comp, "asha-verma", mode="replace")
    assert not comp.item_rows.filter(code="sal.basic").exists() and comp.item_rows.filter(code="os.sb").exists() and comp.item_rows.filter(code="sal.f16").count() == 1


def test_a_wrong_total_is_reported(client_of):
    comp = client_of(PANS["asha-verma"])

    def spoil(doc):
        for i in doc[1]["items"]:
            if i["s"] == "75,000.00":
                i["s"] = "57,000.00"
        return doc
    assert read(comp, "asha-verma", change=spoil)["forms"][0]["warnings"]


@pytest.mark.parametrize("bad", [b"", b"[]", b"[[{}]]", b'[[{"width": 1, "height": 1, "items": [{"s": "x"}]}]]'])
def test_broken_text_is_refused(client_of, bad):
    comp = client_of(KAVYA)
    with pytest.raises(BusinessRuleError):
        form16.import_forms(comp, files("all-items"), bad)


def test_a_locked_return_and_another_status_are_refused(client_of):
    comp = client_of(KAVYA)
    comp.status = "approved"
    comp.save()
    with pytest.raises(BusinessRuleError):
        read(comp, "all-items")


def test_the_api(api, client_of):  # noqa: F811
    comp = client_of(PANS["asha-verma"])
    r = api.post(f"/api/computations/{comp.id}/items/form16", {"files": files("asha-verma"), "pages": SimpleUploadedFile("pages.json", pages("asha-verma"))}, format="multipart")
    assert r.status_code == 200, r.content
    assert r.json()["read"]["filled"] == 1 and r.json()["figures"]["ti"] == 1225000


# ---------------------------------------------------------------- Form 26AS

def entry(comp, tan, amount, section="194A", name="City Bank"):
    return Form26ASEntry.objects.create(client=comp.client, ay=AY, tan=tan, deductor_name=name, section=section, tds_deducted=amount, tds_deposited=amount, source="26AS")


def test_the_tax_of_26as_is_there_when_the_sheet_is_first_opened(make_comp):
    comp = make_comp("new")
    entry(comp, "BLRC00001A", 5000)
    entry(comp, "BLRC00002B", 700, "206C")
    p = services.payload(comp)
    assert {(r.code, r.boxes["v"], r.source) for r in comp.item_rows.all()} == {("paid.oth", "5000", ItemRow.F26AS), ("paid.tcs", "700", ItemRow.F26AS)}
    assert p["tds26as"] == []


def test_a_difference_to_26as_is_shown_and_filled_on_request(make_comp):
    comp = make_comp("new")
    services.payload(comp)
    services.change(comp, [{"op": "add", "code": "paid.oth", "boxes": {"v": "4000", "tan": "BLRC00001A"}}])
    entry(comp, "BLRC00001A", 5000)
    entry(comp, "BLRC00003C", 900, "192", "Second Employer")
    got = {x["tan"]: (x["amount"], x["sheet"]) for x in services.payload(comp)["tds26as"]}
    assert set(got) == {"BLRC00001A", "BLRC00003C"} and got["BLRC00003C"][1] is None and Decimal(got["BLRC00001A"][1]) == 4000
    services.change(comp, [{"op": "tds"}])
    assert services.payload(comp)["tds26as"] == []
    assert {(r.code, Decimal(r.boxes["v"])) for r in comp.item_rows.all()} == {("paid.oth", 5000), ("paid.sal", 900)}


def test_tax_without_a_tan_is_not_doubled(make_comp):
    comp = make_comp("new")
    services.sheet_of(comp)
    services.change(comp, [{"op": "add", "code": "paid.oth", "boxes": {"v": "5000"}}])
    entry(comp, "BLRC00001A", 5000)
    p = services.payload(comp)
    assert p["tds_without_tan"] and len(p["tds26as"]) == 1 and comp.item_rows.count() == 1
