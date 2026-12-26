"""The computation sheet of the five statuses (the user's ca-mitra-computation-sheet.zip, 26-12-2026): its rule files run on the
server unchanged, its 25 demo clients come to its answers, every row of its list can be picked, saved and opened again, and the
figures of the earlier sheet come over."""
import csv
import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest
import quickjs
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.computation import services as cs
from apps.computation.models import Computation, ComputationRow
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client
from apps.core.statuses import AOP, DOMESTIC_CO, FIRM, FOREIGN_CO, HUF, INDIVIDUAL, LLP
from apps.practice import changes
from apps.sheet import rules, services
from apps.sheet.models import ItemRow, ItemSheet
from conftest import add_pension, day_is
from test_api import api  # noqa: F401  the browser with a login

AY = "2026-27"
PACK = Path(__file__).parent / "sheet_pack"
STATUS = {"i": INDIVIDUAL, "h": HUF, "f": FIRM, "d": DOMESTIC_CO, "x": FOREIGN_CO}
# The files as they came. A change to one of them is a new file from the CA, not an edit here.
SUPPLIED = json.loads((PACK / "sha256.json").read_text())


def demo():
    js = quickjs.Context()
    js.eval((PACK / "clients.js").read_text(encoding="utf-8").replace("const CLIENTS", "var CLIENTS").split("if (typeof module")[0])
    return json.loads(js.eval("JSON.stringify(CLIENTS)"))


DEMO = {c["id"]: c for c in demo()}


@pytest.fixture
def opened(firm, preparer):
    """opened(demo client) -> the return with everything of the demo client typed on the sheet."""
    def make(m):
        status = LLP if m.get("llp") else STATUS[m["who"]]
        client = Client.objects.create(firm=firm, name=m["name"], pan=m["pan"], date_of_birth=dt.date.fromisoformat(m.get("dob") or "2001-04-05"), assessee_status=status,
                                       residential_status={"r": "resident", "rnor": "rnor", "nr": "non_resident"}[m.get("res") or "r"])
        regime = {"i": m.get("regime"), "h": m.get("regime")}.get(m["who"])  # None: the usual one of the status
        comp = cs.create_computation(firm, client, AY, regime, preparer)
        head = [{"op": "head", "field": k, "value": m[k]} for k in ("employer", "opt", "turn", "country", "pe", "due", "filed") if m.get(k) and (k in ("due", "filed") or m["who"] in services.CHOICES[k][0])]
        rows = [{"op": "add", "code": r["k"], "boxes": {k: v for k, v in r.items() if k in rules.catalogue(AY)[r["k"]]}} for r in m["rows"]]  # client 3 has a box (arn) its row does not show
        papers = [{"op": "document", "code": k, "answer": v} for k, v in (m.get("docs") or {}).items()]
        services.change(comp, head + rows + papers)
        return Computation.objects.get(pk=comp.pk)
    return make


@pytest.fixture
def blank(make_comp):
    comp = make_comp("new")
    services.sheet_of(comp)
    return comp


def add(comp, code, **boxes):
    return services.change(comp, [{"op": "add", "code": code, "boxes": boxes}])


def lines(comp, kind=None):
    return [x for x in services.payload(comp)["lines"] if kind is None or x["t"] == kind]


# ---------------------------------------------------------------- the rules, exactly as supplied

def test_the_rule_files_are_the_supplied_ones():
    for name, digest in SUPPLIED.items():
        assert hashlib.sha256((rules.FOLDER / AY / name).read_bytes()).hexdigest() == digest, name


@pytest.mark.parametrize("n", sorted(DEMO))
def test_demo_client(opened, n):
    m = DEMO[n]
    p, want = services.payload(opened(m)), m["expect"]
    got = p["figures"]
    assert (got["ti"], got["refund"], got["pay"], got["itr"]) == (want["ti"], want["refund"], want["pay"], want["itr"])
    assert abs(got["tax"] - want["tax"]) <= 1 and p["errors"] == []


def test_asha_verma(opened):
    f = services.payload(opened(DEMO[1]))["figures"]
    assert (f["ti"], f["tax"], f["fee"], f["refund"]) == (1255000, 57200, 5000, 7800)


def test_blank_rows_and_the_rest_in_the_dropdowns(blank):
    p = services.payload(blank)
    assert len([x for x in p["lines"] if x["t"] == "blank"]) == 36
    listed = [i for menu in p["menus"].values() for i in menu]
    assert (len(listed), len([i for i in listed if i.get("open")])) == (283, 36)


def test_documents_of_clients_2_and_15(opened):
    two, fifteen = (services.payload(opened(DEMO[n]))["documents"] for n in (2, 15))
    assert len(two) == 27
    assert [d for d in ("10CCB", "3CD", "29C") if any(d in x["text"] and x["form"] and x["by"] for x in fifteen)] == ["10CCB", "3CD", "29C"]


def the_list():
    with open(PACK / "dropdown-list.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize("who,column", [("i", "Individual"), ("h", "HUF"), ("f", "Firm"), ("d", "Domestic company"), ("x", "Foreign company")])
def test_every_row_of_the_list_is_picked_saved_and_opened_again(opened, who, column):
    base = next(m for m in DEMO.values() if m["who"] == who and (m.get("res") or "r") == "r")
    comp = opened({**base, "rows": []})
    codes = [r["Code"] for r in the_list() if r[column] == "Yes"]
    known = rules.catalogue(AY)
    given = {}
    for code in codes:
        given[code] = {box: {"n": "1200", "p": "10", "t": "TEXT", "d": "2026-03-01", "c": True}.get(kind) if isinstance(kind, str) else kind[0] for box, kind in known[code].items()}
    services.change(comp, [{"op": "add", "code": c, "boxes": b} for c, b in given.items()])
    comp = Computation.objects.get(pk=comp.pk)
    assert {r.code: r.boxes for r in comp.item_rows.all()} == given
    shown = {x["code"]: x for x in lines(comp, "row")}
    assert set(shown) == set(codes)
    for code, x in shown.items():
        assert {b["k"]: b["v"] for b in x["boxes"]}.items() <= given[code].items()


def test_the_list_in_the_dropdown_is_the_supplied_list(opened):
    words = rules.call(AY, "names")
    assert {r["Code"]: r["Dropdown item"] for r in the_list()} == {k: v["label"] for k, v in words.items()}


# ---------------------------------------------------------------- how the sheet behaves

def test_form_16_total_and_the_salary_rows_close_each_other(blank):
    codes = lambda: {x["code"] for x in lines(blank, "blank")}
    assert {"sal.f16", "sal.basic"} <= codes()
    add(blank, "sal.f16", v="14,08,000")
    assert "sal.basic" not in codes()
    services.change(blank, [{"op": "remove", "row": blank.item_rows.get().pk}])
    add(blank, "sal.basic", v=500000)
    assert "sal.f16" not in codes()


def test_a_second_row_of_the_same_kind(blank):
    add(blank, "os.fd", v=10000)
    add(blank, "os.fd", v=15000)
    assert [x["v"] for x in lines(blank, "row")] == ["10,000", "15,000"] and services.payload(blank)["figures"]["ti"] == 25000


def test_an_old_regime_row_is_kept_and_counts_0_in_the_new(blank):
    add(blank, "sal.basic", v=1500000)
    add(blank, "via.ppf", v=150000)
    before = services.payload(blank)
    assert [i["tag"] for i in before["menus"]["via"] if i["k"] == "via.ppf"] == ["old regime only"]
    assert next(x for x in lines(blank, "row") if x["code"] == "via.ppf")["v"] == "0"
    services.change(blank, [{"op": "head", "field": "regime", "value": "old"}])
    after = services.payload(blank)
    assert before["figures"]["ti"] - after["figures"]["ti"] == 150000 - 25000  # the deduction, less the smaller standard deduction
    assert blank.item_rows.count() == 2


def test_rows_of_another_status_are_kept_and_not_counted(blank):
    add(blank, "sal.basic", v=900000)
    add(blank, "os.fd", v=100000)
    client = blank.client
    client.assessee_status, client.pan = HUF, "ABCHM4821K"
    client.save()
    Computation.objects.filter(pk=blank.pk).update(assessee_status=HUF)
    comp = Computation.objects.get(pk=blank.pk)
    p = services.payload(comp)
    assert p["figures"]["ti"] == 100000 and comp.item_rows.count() == 2
    assert any(x["t"] == "sub" and "not counted" in x["label"] for x in p["lines"])
    Computation.objects.filter(pk=blank.pk).update(assessee_status=INDIVIDUAL)
    client.assessee_status, client.pan = INDIVIDUAL, "ABCPM4821K"
    client.save()
    assert services.payload(Computation.objects.get(pk=blank.pk))["figures"]["ti"] == 925000


def test_without_a_filing_date_the_return_is_worked_out_as_if_filed_today(blank):
    add(blank, "os.fd", v=1500000)
    assert services.payload(blank)["figures"]["fee"] == 0  # the due date itself
    day_is(2026, 12, 26)
    p = services.payload(blank)
    assert p["figures"]["fee"] == 5000 and any("as if filed today" in n for n in p["notes"]) and p["head"]["filed"] == ""
    services.change(blank, [{"op": "head", "field": "filed", "value": "2026-07-20"}])
    assert services.payload(blank)["figures"]["fee"] == 0


def test_what_is_typed_is_checked(blank):
    for change, words in (({"op": "add", "code": "sal.nothing"}, "no row"), ({"op": "add", "code": "os.fd", "boxes": {"w": 1}}, "no box"),
                          ({"op": "add", "code": "cg.land", "boxes": {"year": "1066"}}, "not one of the choices"), ({"op": "head", "field": "turn", "value": 5}, "no field"),
                          ({"op": "remove", "row": 0}, "removed"), ({"op": "dance"}, "Unknown")):
        with pytest.raises(BusinessRuleError, match=words):
            services.change(blank, [change])
    with pytest.raises(BusinessRuleError):
        add(blank, "os.fd", v="twelve")
    assert not blank.item_rows.exists()


def test_a_figure_typed_over_a_document_is_manual(blank):
    row = services.add_row(blank, "os.fd", {"v": 100}, source="f16:BLRD00000A")
    services.change(blank, [{"op": "set", "row": row.pk, "box": "v", "value": "200"}])
    row.refresh_from_db()
    assert (row.boxes["v"], row.source) == ("200", "")


def test_a_locked_return_is_not_changed(blank):
    add(blank, "os.fd", v=100)
    Computation.objects.filter(pk=blank.pk).update(status="approved")
    comp = Computation.objects.get(pk=blank.pk)
    with pytest.raises(BusinessRuleError):
        add(comp, "os.fd", v=100)
    assert services.payload(comp)["return"]["locked"]


def test_a_filed_return_keeps_its_rows(blank):
    add(blank, "os.fd", v=100)
    Computation.objects.filter(pk=blank.pk).update(status="filed")
    with pytest.raises(BusinessRuleError):
        ItemRow.objects.get(computation=blank).delete()


def test_other_statuses_stay_on_the_earlier_sheet(firm, preparer):
    client = Client.objects.create(firm=firm, name="Some AOP", pan="AAAAT1234A", date_of_birth=dt.date(2010, 4, 1), assessee_status=AOP, residential_status="resident")
    comp = cs.create_computation(firm, client, AY, "new", preparer)
    assert not services.serves(comp)
    with pytest.raises(BusinessRuleError, match="earlier sheet"):
        services.payload(comp)


# ---------------------------------------------------------------- documents

def test_the_answers_and_the_message_to_the_client(blank):
    add(blank, "sal.f16", v=900000)
    p = services.payload(blank)
    paper = next(d for d in p["documents"] if d["id"] == "f16")
    assert paper["answer"] == "" and "Form 16" in p["ask"] and p["client"]["name"] in p["ask"]
    services.change(blank, [{"op": "document", "code": "f16", "answer": "yes"}])
    p = services.payload(blank)
    assert "Form 16, Part A" not in p["ask"] and next(d for d in p["documents"] if d["id"] == "f16")["answer"] == "yes"
    services.change(blank, [{"op": "document", "code": "f16", "answer": ""}])
    assert "Form 16" in services.payload(blank)["ask"]
    with pytest.raises(BusinessRuleError):
        services.change(blank, [{"op": "document", "code": "nothing", "answer": "yes"}])


def test_a_file_attached_to_a_document(blank, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    add(blank, "sal.f16", v=900000)
    services.attach_document(blank, "f16", SimpleUploadedFile("form16.pdf", b"%PDF-1.4\n%%EOF", content_type="application/pdf"))
    d = next(d for d in services.payload(blank)["documents"] if d["id"] == "f16")
    assert d["answer"] == "yes" and d["file"]["name"] == "form16.pdf" and blank.client.documents.count() == 1


# ---------------------------------------------------------------- the figures of the earlier sheet

def test_the_earlier_figures_come_over_once(make_comp):
    comp = make_comp("new")
    add_pension(comp, 1200000)
    p = services.payload(comp)
    row = comp.item_rows.get(code="sal.pen")
    assert (row.boxes, row.source) == ({"v": "1200000"}, "OLD")
    assert p["figures"]["ti"] == 1125000 and p["carried"]["ti"] == "1125000" and p["carried"]["left"] == [] and not p["carried"]["changed"]
    add(comp, "os.fd", v=1000)
    assert services.payload(comp)["figures"]["ti"] == 1126000 and comp.item_rows.count() == 2
    add_pension(comp, 1300000)  # changed on the earlier sheet afterwards
    assert services.payload(comp)["carried"]["changed"]
    assert comp.rows.filter(sheet_node__key="pension").first().value  # nothing there is touched
    services.change(comp, [{"op": "carry"}])
    p = services.payload(comp)
    assert not p["carried"]["changed"] and set(comp.item_rows.values_list("source", flat=True)) == {"OLD"}


def test_a_blank_return_starts_blank(blank):
    p = services.payload(blank)
    assert p["carried"] is None and p["figures"]["ti"] == 0


def test_the_next_return_starts_with_the_same_rows(blank):
    add(blank, "os.fd", v=1000)
    services.change(blank, [{"op": "document", "code": "intcert", "answer": "yes"}])
    second = Computation.objects.create(firm=blank.firm, client=blank.client, ay=AY, assessee_status=INDIVIDUAL, filing_regime="new", filing_section="139(5)", supersedes_return=blank)
    services.copy(blank, second)
    assert list(second.item_rows.values_list("code", "boxes")) == [("os.fd", {"v": "1000"})]
    assert services.payload(second)["figures"]["ti"] == 1000 and second.document_answers.count() == 1


# ---------------------------------------------------------------- through the browser's door, and the log

def test_the_api(api, blank):
    r = api.post(f"/api/computations/{blank.pk}/items", {"changes": [{"op": "add", "code": "os.sb", "boxes": {"v": "12,000"}}]}, format="json")
    assert r.status_code == 200 and r.data["added"] == blank.item_rows.get().pk and r.data["figures"]["ti"] == 12000
    assert api.get(f"/api/computations/{blank.pk}/items").data["lines"] == r.data["lines"]
    assert api.post(f"/api/computations/{blank.pk}/items", {"changes": [{"op": "add", "code": "x"}]}, format="json").status_code == 400


def test_another_firm_sees_nothing(blank):
    from rest_framework.test import APIClient
    from apps.core.models import Firm, User
    other = User.objects.create_user("other", password="x-test-pass", firm=Firm.objects.create(name="Other & Co"), role="preparer")
    c = APIClient()
    c.force_authenticate(other)
    assert c.get(f"/api/computations/{blank.pk}/items").status_code == 404


def test_the_change_log_tells_it_in_words(blank):
    Computation.objects.filter(pk=blank.pk).update(created_at=blank.created_at - dt.timedelta(minutes=5))
    comp = Computation.objects.get(pk=blank.pk)
    add(comp, "os.fd", v=1000)
    row = comp.item_rows.get()
    services.change(comp, [{"op": "set", "row": row.pk, "box": "v", "value": 2500}])
    services.change(comp, [{"op": "document", "code": "intcert", "answer": "no"}])
    services.change(comp, [{"op": "remove", "row": row.pk}])
    told = [(x["particulars"], x["old"], x["new"]) for x in changes._told(comp)]
    assert AuditLog.objects.filter(model="sheet.ItemRow", record_id=str(row.pk)).exists()
    assert told and ("Amount", "1000", "2500") in told and any(p.startswith("Deleted: Bank Interest: fixed") for p, *_ in told)


def test_the_filing_window_says_when_the_two_sheets_disagree(api, blank):  # noqa: F811
    from apps.filing import chain  # noqa: F401  the window reads it from there
    url = f"/api/computations/{blank.id}/filing"
    assert services.before_filing(blank)["differs"] is False
    add(blank, "sal.basic", v="900000")
    got = api.get(url).json()["item_sheet"]
    assert got["differs"] and (got["ti"], got["earlier_ti"]) == ("825000", "0") and "PAN card" in got["pending"]


def test_a_return_never_opened_here_has_nothing_to_say(api, make_comp):  # noqa: F811
    assert api.get(f"/api/computations/{make_comp('new').id}/filing").json()["item_sheet"] is None


def test_an_empty_house_is_not_taken_over(make_comp):
    comp = make_comp("new")
    cs.insert_row(comp, "sop")
    services.sheet_of(comp)
    assert not comp.item_rows.filter(code="hp.self").exists()


def test_a_house_of_the_window_comes_over_with_the_amounts_as_typed(make_comp):
    """The window keeps "1,80,000" as it was typed. Return 5 of the office could not be opened here because of it."""
    from test_house_form import ASHA, put
    comp = make_comp("new")
    put(comp, ASHA, interest="1,80,000")
    p = services.payload(comp)
    assert comp.item_rows.get(code="hp.self").boxes["interest"] == "180000" and p["errors"] == []


def test_a_shared_rented_house_of_the_window_gives_the_same_income(make_comp):
    from test_house_form import RENTED, put
    comp = make_comp("old")
    others = [{"name": "B Rao", "pan": "AAAPR1111C", "share": "66.67"}]
    put(comp, RENTED, rent="3,00,000", municipal="20,000", interest="2,50,000", share="33.33", owners=others, arrears="1,00,000")
    earlier = cs.Engine(comp).run().total("house_property")
    p = services.payload(comp)
    row = comp.item_rows.get(code="hp.let").boxes
    assert (row["rent"], row["municipal"], row["interest"], row["share"]) == ("300000", "20000", "250000", "33.33")
    head = next(x["o"] for x in p["lines"] if x["t"] == "head" and x["label"] == "Income from House Property")
    assert head.replace(",", "") == f"{earlier:.0f}"


# ---------------------------------------------------------------- the computation on paper (the user's ca-mitra-25-computations.pdf)

def paper(n):
    shown = rules.call(AY, "show", {**DEMO[n], "ay": AY, "docs": {}})
    return shown, [(x["t"], x["label"], x["v"], x["o"]) for x in shown["paper"]]


def rupees(text):
    n = int(text.strip("()").replace(",", "") or 0)
    return -n if text.startswith("(") else n


def test_the_paper_of_asha_verma_reads_as_the_users_pdf():
    _, lines = paper(1)
    assert lines[:17] == [
        ("head", "Salary", "", ""), ("row", "Basic and DA", "10,80,000", ""), ("row", "Other taxable allowances", "2,20,000", ""), ("row", "Employer NPS contribution", "1,08,000", ""),
        ("row", "Less: Standard deduction u/s 16(ia)", "(75,000)", ""), ("total", "Income from salary", "", "13,33,000"),
        ("head", "Other sources", "", ""), ("row", "Savings account interest", "10,000", ""), ("row", "Fixed deposit and other interest", "20,000", ""), ("total", "Income from other sources", "", "30,000"),
        ("head", "Total income", "", ""), ("total", "Gross total income", "", "13,63,000"), ("row", "Less: 80CCD(2): employer NPS", "(1,08,000)", ""), ("green", "Total income", "", "12,55,000"),
        ("head", "Tax", "", ""), ("row", "Slab rates on \u20b912,55,000", "68,250", ""), ("row", "Less: Rebate u/s 87A", "(13,250)", "")]
    assert lines[-1] == ("big", "Refund", "", "7,800")


@pytest.mark.parametrize("n", sorted(DEMO))
def test_the_paper_adds_up(n):
    """Under every head of income the amounts make its total; the last lines are the answers of the demo client."""
    shown, lines = paper(n)
    rows, checked = 0, 0
    for t, label, v, o in lines:
        if t == "head":
            rows = 0
        elif t == "row":
            rows += rupees(v)
        elif t == "total" and label in ("Income from salary", "Income from house property", "Income from business or profession", "Income from other sources", "Total taxes paid"):
            assert rows == rupees(o), (label, rows, o)
            checked += 1
    assert checked
    want = DEMO[n]["expect"]
    assert rupees(next(o for t, _, _, o in lines if t == "green")) == want["ti"]
    assert rupees(next(o for t, _, _, o in lines if t == "big")) == (want["refund"] or want["pay"])
    assert not any(v == "0" for t, _, v, _ in lines if t == "row")
