"""
Stage 7G, parts C and D: every dropdown of GST is one table, and it says what the brief says. The brief itself is read
(reference/gst-pack), so a text that was typed wrongly into the lists is found here, not on the screen.
"""
import datetime as dt
import re
from pathlib import Path

import pytest

from apps.gst import lists, seed_lists
from apps.gst.models import GstListItem
from apps.gst.sums import HEADS

DAY = dt.date
FILE = Path(__file__).resolve().parents[2] / "reference/gst-pack/STAGE-7G-PROMPT.txt"
BRIEF = FILE.read_text(encoding="utf-8") if FILE.exists() else ""
with_brief = pytest.mark.skipif(not BRIEF, reason="the brief is kept on the office PC only, it is not in the public repository")
COUNTS = {"DD-06": 14, "DD-08": 15, "DD-09": 9, "DD-10": 38, "DD-18": 3, "DD-19": 5, "DD-20": 45, "DD-21": 8, "DD-21C": 4, "DD-28": 9, "DD-29": 12, "DD-29P": 12}
COMPUTED = {"DD-02", "DD-12", "DD-13", "DD-14", "DD-17"}  # years, periods and the masters: lists that grow by themselves


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\n\s+", " ", text)).lower()


def part(no: str) -> str:
    """The text of one list in the brief."""
    whole = BRIEF[BRIEF.index("PART J - SETTINGS"):] if int(no[3:5]) >= 35 else BRIEF  # the lists of the settings are in part J
    found = re.search(rf"^DD-{no[3:5]}\b(.*?)(?=^DD-\d\d\b|^[A-Z][A-Z ,\-0-9]{{12,}}$|^=====)", whole, re.S | re.M)
    assert found, no
    return found[1]


def labels(code, on=None):
    return [x["label"] for x in lists.options(code, on)]


@with_brief
def test_l1_every_list_of_the_brief_is_there_and_each_entry_says_what_it_says(db):
    asked = {f"DD-{n}" for n in re.findall(r"^DD-(\d\d)\b", BRIEF, re.M)}
    assert len(asked) == 44 and asked - {c[:5] for c in seed_lists.LISTS} == COMPUTED
    for code, count in COUNTS.items():
        assert len(labels(code)) == count, code
    for code in sorted({c for c in seed_lists.LISTS if c not in ("DD-10", "DD-45")}):
        text, at = flat(part(code)), 0
        for r in GstListItem.objects.filter(list_code=code).order_by("sort_order"):
            if code == "DD-29P" and r.label == "Supplier Name" or not r.label:
                continue
            said = flat(re.sub(r" ?\(?> ?rs\. ?\{b2cl\}\)?|\(\{b2cl\}\)", "", r.label)).strip()
            if code == "DD-04" or code == "DD-01" and r.valid_to:
                assert said in text, (code, r.label)
                continue
            found = text.find(said, at)
            assert found >= 0, (code, r.label, "is not in the brief, or in another place")
            at = found + len(said)


@with_brief
def test_l1_states_in_the_order_of_the_brief_with_their_own_code_behind_them(db):
    text = part("DD-10").replace("Dadra and Nagar Haveli &           27 Odisha\n           Daman and Diu ", "Dadra and Nagar Haveli & Daman and Diu     27 Odisha\n")
    given = {int(n): " ".join(name.split()) for n, name in re.findall(r"(\d\d) ([A-Z][A-Za-z& ]+?)(?=\s{2,}|\n)", text)}
    assert labels("DD-10") == [given[n] for n in range(1, 39)]
    codes = {x["label"]: x["value"] for x in lists.options("DD-10")}
    assert codes["Karnataka"] == "29" and codes["Andaman & Nicobar Islands"] == "35" and codes["Daman and Diu"] == "25" and codes["West Bengal"] == "19" and len(set(codes.values())) == 38
    assert labels("DD-10", DAY(2026, 11, 30)) == labels("DD-10"), "all 38 are offered in every period"
    assert lists.ended(lists.STATE, "25", DAY(2020, 1, 26)) is None and lists.ended(lists.STATE, "25", DAY(2020, 1, 27)) == DAY(2020, 1, 26)


def test_l1_rates_by_the_day_of_the_document(db):
    assert labels("DD-11", DAY(2025, 9, 21)) == ["0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28"]
    assert labels("DD-11", DAY(2025, 9, 22)) == ["0", "0.1", "0.25", "1", "1.5", "3", "5", "6", "7.5", "12", "18", "28", "40"]


def test_l10_the_limit_in_the_name_of_b2cl_is_that_of_the_period(db):
    of = lambda y, m: next(x for x in labels("DD-06", DAY(y, m, 1)) if x.startswith("B2CL"))  # noqa: E731
    assert of(2024, 7) == "B2CL - sales to Inter-state Consumers (> Rs. 2.5 lakhs)" and of(2024, 8) == "B2CL - sales to Inter-state Consumers (> Rs. 1 lakh)"


def test_an_old_workbook_and_other_software_are_still_understood(db):
    assert [lists.stored(lists.STATE, x) for x in ("29", "Karnataka", "karnataka", "29 Karnataka", "29-Karnataka", "26 Dadra and Nagar Haveli and Daman and Diu", "Karnatka", "")] == ["29"] * 5 + ["26", None, None]
    assert [lists.stored(lists.UNIT, x) for x in ("NOS", "nos", "Numbers", "Numbers (NOS)", "Number")] == ["NOS"] * 4 + [None]


def test_a_changed_list_shows_at_once_and_stays_when_the_tables_are_loaded_again(db):
    from apps.gst.management.commands.seed_gst import seed
    row = GstListItem.objects.get(list_code="DD-23", portal_code="DE")
    row.label = "Deemed Export supplies"
    row.save()
    seed()
    assert labels("DD-23")[-1] == "Deemed Export supplies" and lists.said("DD-23", "DE") == "Deemed Export supplies"


@pytest.mark.parametrize("given,kind,side", [("EXPORT", "WPAY", ""), ("SEZ", "SEWP", ""), ("NIL:INTER", "NIL", "INTER"), ("EXM:INTRA", "EXM", "INTRA"), ("DE", "DE", ""), ("R", "R", "")])
def test_a_supply_type_of_the_books_becomes_what_the_return_has(given, kind, side):
    from apps.gst.intake.routing import kind_of
    assert kind_of({"supply_type": given, HEADS[0]: "18"}) == (kind, side)
    if given in ("EXPORT", "SEZ"):
        assert kind_of({"supply_type": given, HEADS[0]: "0"})[0] == {"EXPORT": "WOPAY", "SEZ": "SEWOP"}[given]
