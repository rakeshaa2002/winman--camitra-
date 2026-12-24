"""Tax rule tables, rounding, the formula evaluator, age bands."""
import datetime as dt
from decimal import Decimal

import pytest

from apps.core.services import age_band
from apps.taxrules.evaluator import Formula, FormulaError, evaluate
from apps.taxrules.services import RuleSet, round_288a, round_288b

D = Decimal


@pytest.fixture
def rules(db):
    return RuleSet("2026-27")


# ---------------------------------------------------------------- slabs at the edges (AY 2026-27)
@pytest.mark.parametrize("income, tax", [
    ("400000", "0"), ("400001", "0.05"), ("800000", "20000"), ("1200000", "60000"), ("1200001", "60000.15"),
    ("1600000", "120000"), ("2000000", "200000"), ("2400000", "300000"), ("2400001", "300000.30"),
])
def test_new_regime_slabs(rules, income, tax):
    assert rules.slab_tax("new", "general", D(income)) == D(tax)


@pytest.mark.parametrize("band, income, tax", [
    ("general", "250000", "0"), ("general", "500000", "12500"), ("general", "1000000", "112500"),
    ("senior", "300000", "0"), ("senior", "500000", "10000"), ("super_senior", "500000", "0"),
    ("super_senior", "1000000", "100000"),
])
def test_old_regime_slabs(rules, band, income, tax):
    assert rules.slab_tax("old", band, D(income)) == D(tax)


def test_new_regime_same_for_every_age(rules):
    assert rules.slab_tax("new", "senior", D(1000000)) == rules.slab_tax("new", "general", D(1000000)) == D(40000)


def test_params_are_decimal(rules):
    for key in ("std_deduction_16ia", "rebate_87a_income_limit", "cess_rate"):
        assert isinstance(rules.param("new", key), Decimal)
    assert rules.param("new", "std_deduction_16ia") == 75000
    assert rules.param("old", "std_deduction_16ia") == 50000


# ---------------------------------------------------------------- 288A / 288B
@pytest.mark.parametrize("amount, expected", [
    ("1210004", "1210000"), ("1210005", "1210010"), ("1210004.99", "1210000"), ("1210005.00", "1210010"),
    ("0", "0"), ("9", "10"), ("4.99", "0"),
])
def test_round_288a(amount, expected):
    assert round_288a(D(amount)) == D(expected)


@pytest.mark.parametrize("amount, expected", [("10155", "10160"), ("10154.90", "10150"), ("-10155", "-10160"), ("-10154", "-10150")])
def test_round_288b(amount, expected):
    assert round_288b(D(amount)) == D(expected)


# ---------------------------------------------------------------- evaluator
def test_evaluator_uses_decimal():
    assert evaluate("0.1 + 0.2", {}) == D("0.3")
    assert evaluate("min(a, 150000) * 0.5", {"a": D("200000")}) == D("75000")


@pytest.mark.parametrize("src", [
    "__import__('os')", "a.__class__", "open('x')", "[x for x in a]", "lambda: 1", "a[0]", "exec('1')",
])
def test_evaluator_refuses_code(src):
    with pytest.raises(FormulaError):
        Formula.compile(src).evaluate({"a": D(1)}, {})


def test_evaluator_reports_variables():
    f = Formula.compile("max(total_salary, 0) + param('x')")
    assert "total_salary" in f.variable_names()


# ---------------------------------------------------------------- age band: the day-before-birthday rule
@pytest.mark.parametrize("dob, band", [
    (dt.date(1966, 4, 1), "senior"),        # attains 60 on 31-3-2026: senior for AY 2026-27
    (dt.date(1966, 4, 2), "general"),       # attains 60 on 1-4-2026: next year
    (dt.date(1966, 3, 31), "senior"),
    (dt.date(1946, 4, 1), "super_senior"),  # attains 80 on 31-3-2026
    (dt.date(1946, 4, 2), "senior"),
])
def test_age_band(dob, band):
    assert age_band(dob, "2026-27") == band
