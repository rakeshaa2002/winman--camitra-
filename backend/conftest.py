import datetime as dt
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command

from apps.core import clock
from apps.core.context import reset_current_user, set_current_user


def pytest_configure():
    from django.conf import settings
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # tests only: the real hasher is slow by design


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    with django_db_blocker.unblock():
        call_command("seed", verbosity=0)


def day_is(year, month, day):
    """The day it is from here on, for everything that asks clock.py. The fixture below puts the clock back after the test."""
    clock.now = lambda: dt.datetime(year, month, day, 12, tzinfo=ZoneInfo("Asia/Kolkata"))


def not_yet_loaded(ay):
    """Takes out what the law tables have for an assessment year, for the tests of a year that nobody has entered yet."""
    from apps.computation.models import SheetNode, StatusHead
    from apps.filing.models import ItrField, ItrForm
    from apps.taxrules.models import HeadRule, SectionRef, TaxYear, TaxYearParam
    for model in (SheetNode, StatusHead, ItrField, ItrForm, HeadRule, SectionRef, TaxYear, TaxYearParam):
        model.objects.filter(ay=ay).delete()


@pytest.fixture(autouse=True)
def _on_the_due_date(monkeypatch):
    """Interest, fee, section and regime follow the day. Unless a test says otherwise it is the due date itself: nothing is late yet."""
    monkeypatch.setattr(clock, "now", clock.now)
    day_is(2026, 7, 31)


@pytest.fixture
def firm(db):
    from apps.core.models import Firm
    return Firm.objects.create(name="Test & Co")


@pytest.fixture
def preparer(firm):
    from apps.core.models import User
    u = User.objects.create_user("prep", password="x-test-pass", firm=firm, role="preparer")
    token = set_current_user(u)
    yield u
    reset_current_user(token)


@pytest.fixture
def reviewer(firm):
    from apps.core.models import User
    return User.objects.create_user("rev", password="x-test-pass", firm=firm, role="reviewer")


@pytest.fixture
def client_meera(firm, preparer):
    from apps.core.models import Client
    return Client.objects.create(firm=firm, name="Meera Rao", pan="ABCPM4821K", date_of_birth=dt.date(1988, 6, 15),
                                 residential_status="resident")


@pytest.fixture
def make_comp(firm, preparer, client_meera):
    from apps.computation import services as cs

    def make(regime="new", client=None):
        return cs.create_computation(firm, client or client_meera, "2026-27", regime, preparer)
    return make


def employer_block(comp, n=1):
    from apps.computation import services as cs
    from apps.computation.models import ComputationRow
    blocks = list(ComputationRow.objects.filter(computation=comp, sheet_node__key="employer").order_by("instance_no"))
    while len(blocks) < n:
        blocks.append(cs.add_block(comp, "employer"))
    return blocks[n - 1]


def add_pension(comp, amount, employer=1):
    """Salary of an employer as one figure: the shortest way to a given total income. The row is no longer offered, but
    an amount in it counts."""
    from apps.computation import services
    return services.apply_changes(comp, [{"node_key": "pension", "block_row_id": employer_block(comp, employer).id, "value": str(amount)}])[0]


def salary_route(comp, key, block):
    """The row of one way of entering an employer's salary; the blank Form 16 row of a new employer gives way to it."""
    from apps.computation import services
    from apps.computation.models import ComputationRow
    row = ComputationRow.objects.filter(computation=comp, parent_row=block, sheet_node__key=key).first()
    return row or services.insert_row(comp, key, block.id)


def on_itr1(comp):
    """Chooses ITR-1, whatever is recommended: only then what rules it out is an error."""
    comp.itr_form = "ITR-1"
    comp.save()


def run(comp, regime=None):
    from apps.computation.engine import Engine
    return Engine(comp, regime=regime).run()


def D(x) -> Decimal:
    return Decimal(str(x))
