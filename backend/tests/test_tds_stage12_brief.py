"""Stage 12T, J3, J4 and J13: every list, every row and every menu entry against the text of the owner's brief, entry by entry and in its order."""
import pytest

from apps.tds.models import NON_RESIDENT, RESIDENT, SALARY, TCS
from apps.tds.work import files, lists, table
from conftest import day_is

from tests import tdsbrief
from tests.test_tds_stage9 import api_of, ok

pytestmark = [pytest.mark.django_db, pytest.mark.skipif(not tdsbrief.BRIEF.exists(), reason="The brief is not in the public repository.")]
NAMES = {"SALARY": SALARY, "RESIDENT": RESIDENT, "NON_RESIDENT": NON_RESIDENT, "TCS": TCS}
OF_FORM = {"TD-20": SALARY, "TD-21": RESIDENT, "TD-22": NON_RESIDENT, "TD-23": TCS, "TD-24": SALARY, "TD-25": RESIDENT, "TD-26": NON_RESIDENT, "TD-27": TCS, "TD-13": NON_RESIDENT, "TD-14": NON_RESIDENT, "TD-18": NON_RESIDENT}
LONGER = {f"TD-{n}" for n in range(30, 36)} | {"TD-14"}  # "use that one list in both places", and the full list of countries


@pytest.fixture
def new(preparer):
    day_is(2026, 12, 31)
    return files.start(preparer)


def test_j3_every_list(new):
    brief, wrong = tdsbrief.lists(), []
    assert list(brief) == [f"TD-{n:02}" for n in range(1, 36)]
    for code, want in brief.items():
        if code == "TD-01":
            continue  # the quarters: test_j13
        if code == "TD-02":
            ours = files.years()
        else:
            ours = [x.label for x in (lists.items(code) if code in ("TD-28", "TD-29") else lists.of(code, files.ret_of(new, OF_FORM.get(code, RESIDENT), 1)))]
        if "|" in want[0]:
            want = [f"{c} - {name} [{old}]" for c, name, old in (x.split("|") for x in want)]
        if code in LONGER:
            missing = [x for x in want if not any(tdsbrief.same([y], [x]) for y in ours)]
            if missing:
                wrong.append((code, "missing", missing))
        elif not tdsbrief.same(ours, want):
            wrong.append((code, len(ours), len(want), [(a, b) for a, b in zip(ours, want) if a != b][:3]))
    assert not wrong, wrong


def test_j4_every_row_of_2026_27(new):
    wrong = []
    for (screen, form), want in tdsbrief.rows().items():
        ret = files.ret_of(new, NAMES[form], 4)
        ours = [table.label_of(r, ret).removeprefix("- ") for r in table.rows_of(screen, ret) if r.key != "ent"]
        want = [x for x in want if not x.startswith("Entertainment")]  # shown up to 2025-26 only: the next test
        if ours != want:
            wrong.append((screen, form, [x for x in ours if x not in want], [x for x in want if x not in ours], ours))
    assert not wrong, wrong


OLD_SALARY = {"Opting Taxation u/s 115BAC?": 2, "Salary u/s 17(1)": 3, "Entertainment allowance u/s 16(ii)": 11, "80D - Medical insurance premia": 19, "Income Tax after rebate u/s 87A": 29, "Shortfall/Excess (-)": 39}


def test_j4_the_rows_of_2025_26(preparer):
    day_is(2026, 12, 31)
    old = files.start(preparer, "2025-26")
    for form in NAMES.values():
        for screen in ("deductee", "challan", "deduction"):
            ret = files.ret_of(old, form, 4)
            names = [table.label_of(r, ret) for r in table.rows_of(screen, ret)]
            assert names and not any(x in n for n in names for x in ("202(1)", "393(", "395(", "Form 121", "Form 123", "Form 145")), (form, screen, names)
    ret = files.ret_of(old, SALARY, 4)
    names = [table.label_of(r, ret) for r in table.rows_of("salary", ret)]
    assert len(names) == 40 and {k: names.index(k) for k in OLD_SALARY} == OLD_SALARY
    ret = files.ret_of(old, RESIDENT, 1)
    ours = [table.label_of(r, ret) for r in table.rows_of("deductor", ret)]
    for x in ("Address Change", "STD Code", "Telephone", "Branch/Division", "Financial Year", "Father's Name", "Gender"):
        assert any(x in n for n in ours), (x, ours)


def shape(entries):
    out = []
    for e in entries:
        if e.get("line"):
            out.append("--")
        elif e.get("below"):
            out.append((e["label"], ["--" if b.get("line") else b["label"] for b in e["below"]]))
        elif not e.get("file"):
            out.append(e["label"])
    return out


def test_j13_every_menu_entry_once_and_in_order(preparer, new):
    api = api_of(preparer)
    got = ok(api.get("/api/tds/work/menus", {"form": "140", "fy": "2026-27"}))["menus"]
    want = tdsbrief.menus()
    want["File"].insert(want["File"].index("Save As") + 1, "Open demo client")  # A4
    for name, entries in want.items():
        assert shape(got[name]) == entries, name
    dead = [(name, e["label"]) for name in want for top in got[name] for e in (top.get("below") or [top]) if not (e.get("line") or e.get("file") or e.get("act") or e.get("off"))]
    assert not dead, "an entry does its work, or is grey and says why"
    assert "Entertainment" not in str(ok(api.get("/api/tds/work/new/138/4/salary"))["rows"])
    assert [x.label for x in lists.items("TD-01")] == tdsbrief.lists()["TD-01"]
