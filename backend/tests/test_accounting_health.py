"""The checks that must always be true (brief, H6), and the daily run."""
import datetime as dt

import pytest
from django.core.management import call_command

from apps.accounting import demo, health, store
from apps.accounting.books import Books
from apps.accounting.models import Book, DayTotal, Document, Sent
from apps.core.models import Firm

pytestmark = pytest.mark.django_db


@pytest.fixture
def both():
    f = Firm.objects.create(name="Health and Co")
    return [Books(demo.load(f, n)) for n in ("kaveri", "nandi")]


def test_both_demo_clients_are_sound(both):
    for b in both:
        assert health.faults(b) == [], b.book.client.name


def test_a_fault_is_told_to_the_partner_and_goes_when_it_is_right(both):
    b = both[0]
    d = DayTotal.objects.filter(book=b.book).first()
    DayTotal.objects.filter(pk=d.pk).update(debit=d.debit + 5)
    assert health.nightly(Books(b.book))
    s = Sent.objects.get(book=b.book, kind=health.KIND, state="Open")
    assert "do not agree" in s.subject and s.to == "Partner" and "5.00" in s.body
    health.nightly(Books(b.book))
    assert Sent.objects.filter(book=b.book, kind=health.KIND).count() == 1
    DayTotal.objects.filter(pk=d.pk).update(debit=d.debit)
    assert health.nightly(Books(b.book)) == []
    s.refresh_from_db()
    assert s.state == "Done"


def test_the_daily_run(both, capsys):
    b = both[0]
    call_command("accounting_daily")
    first = Sent.objects.filter(book=b.book).count()
    assert "0 clients with a check that failed, 0 not finished" in capsys.readouterr().out
    call_command("accounting_daily")
    assert Sent.objects.filter(book=b.book).count() == first  # each thing is made once


def test_each_check_sees_its_own_fault(both):
    """A paper changed behind the back of the ledger is found."""
    b = both[0]
    d = Document.objects.filter(book=b.book, kind="invoice", status="Sent").first()
    Document.objects.filter(pk=d.pk).update(total=d.total + 7)
    assert any("Accounts Receivable of" in t for t in health.parties(Books(b.book)))
    r = Document.objects.filter(book=b.book, kind="receipt").first()
    Document.objects.filter(pk=r.pk).update(total=r.total + 3)
    assert any("Advance from Customers" in t for t in health.advances(Books(b.book)))
    t = next(d for d in Document.objects.filter(book=b.book, kind="bill", date__gte=dt.date(2026, 4, 1)) if d.tds)
    Document.objects.filter(pk=t.pk).update(tds=t.tds + 1)
    assert any("TDS of" in x for x in health.taxes(Books(b.book)))
    assert store.open_books(b.book.pk) and Book.objects.filter(pk=b.book.pk).exists()
