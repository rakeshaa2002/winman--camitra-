"""
What must always be true in the books of a client (brief, H6). `faults(b)` answers what is wrong, in words; an empty list is good.
The tests call it after each step, and `manage.py accounting_daily` every night, with a message to the Partner when something fails.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

from django.db.models import F, Q, Sum

from . import connect, final, gstbooks, ledger, recon, rules, stock
from .assets import month_end
from .books import HOLD, Books, balance
from .lists import journal_items
from .models import Account, Asset, DayTotal, Document, EntryLine, Reconciliation, Sent
from .periods import months
from .sums import ZERO, r2
from .text import date, fm, month

KIND = "Nightly check"
FAR = dt.timedelta(400)  # entries of a later day count too


def faults(b: Books) -> list[str]:
    out: list[str] = []
    for check in (entries_balance, parties, advances, stock_value, statements, taxes, banks, depreciation):
        out += check(b)
    return out


def _off(text: str, a, z) -> list[str]:
    return [] if r2(a) == r2(z) else [f"{text}: {fm(a)} and {fm(z)}, difference {fm(a - z)}"]


def entries_balance(b: Books) -> list[str]:
    """1. Every entry balances to the paisa, and the day totals are the sum of the entries."""
    out = []
    bad = EntryLine.objects.filter(book=b.book).values("entry_id", "entry__number", "date").annotate(v=Sum(F("debit") - F("credit"))).exclude(v=0)
    out += [f"The entry {r['entry__number'] or r['entry_id']} of {date(r['date'])} does not balance: {fm(r['v'])}" for r in bad[:10]]
    live = EntryLine.objects.filter(book=b.book, entry__live=True).aggregate(d=Sum("debit"), c=Sum("credit"))
    days = DayTotal.objects.filter(book=b.book).aggregate(d=Sum("debit"), c=Sum("credit"))
    return out + _off("Entries and day totals", live["d"] or ZERO, days["d"] or ZERO) + _off("Entries and day totals, credit", live["c"] or ZERO, days["c"] or ZERO)


def parties(b: Books) -> list[str]:
    """2. Receivable and payable are the open papers of each party."""
    out, net = [], defaultdict(lambda: ZERO)
    docs = Document.objects.filter(book=b.book, party__isnull=False, kind__in=("invoice", "opinv", "creditnote", "bill", "opbill", "vendorcredit")).exclude(status__in=HOLD).exclude(data__has_any_keys=["wo", "bounced"])
    for d in docs:
        side, s = ("ar", 1) if d.kind in ("invoice", "opinv", "creditnote") else ("ap", -1)
        net[side, d.party_id] += s * balance(d) * d.fx * (-1 if d.kind in ("creditnote", "vendorcredit") else 1)
    for x in journal_items(b):
        net[x["k"], x["party"]] += x["amt"] * (1 if x["k"] == "ar" else -1)
    own = EntryLine.objects.filter(book=b.book, entry__live=True, account__key__in=("ar", "ap")).values_list("account__key", "party_id").annotate(v=Sum(F("debit") - F("credit")))
    have = {(k, p): v for k, p, v in own}
    for k in sorted({*net, *have}, key=lambda k: (k[0], k[1] or 0)):
        a, z = have.get(k, ZERO), net.get(k, ZERO)
        if r2(a) != r2(z):
            who = b.party_of[k[1]].name if k[1] in b.party_of else "a line without a party"
            out += _off(f"{'Accounts Receivable' if k[0] == 'ar' else 'Accounts Payable'} of {who}, ledger and open papers", a, z)
    return out[:10]


def advances(b: Books) -> list[str]:
    """3. Advances are what is left of receipts and payments."""
    now, rest = ledger.balances(b, b.today + FAR), defaultdict(lambda: ZERO)
    for d in Document.objects.filter(book=b.book, kind__in=("receipt", "payment")).exclude(status__in=HOLD).exclude(data__has_any_keys=["wo", "bounced"]):
        rest[d.kind] += balance(d) * d.fx
    return _off("Advance from Customers, ledger and unused receipts", -now.get("custadv", ZERO), rest["receipt"]) + _off("Advance to Vendors, ledger and unused payments", now.get("vendadv", ZERO), rest["payment"])


def stock_value(b: Books) -> list[str]:
    """4. The stock ledger is the valuation of the items."""
    # Left out: an imported trial balance, and the closing stock entry of a client that keeps no items. Nothing of it can be valued.
    whole = EntryLine.objects.filter(book=b.book, entry__live=True, account__key="stock").filter(Q(entry__document__data__tb=1) | Q(entry__document__data__clstock=1)).aggregate(v=Sum(F("debit") - F("credit")))["v"] or ZERO
    return _off("Inventory Asset, ledger and valuation of the items", ledger.balances(b, b.today + FAR).get("stock", ZERO) - whole, sum((v for _, v in stock.on_hand(b).values()), ZERO))


def statements(b: Books) -> list[str]:
    """5. Both sides agree in the trial balance and in the balance sheet of every format; the cash flow ends with the cash of the balance sheet."""
    t, out = ledger.trial(b, b.today, b.today), []
    out += _off("Trial balance, debit and credit", sum((max(r.cl, ZERO) for r in t), ZERO), sum((max(-r.cl, ZERO) for r in t), ZERO))
    f = final.figures(b, b.today)
    out += _off("Balance sheet, Schedule III and ICAI: liabilities and assets", f.liab, f.assets)
    left, right = final.two_sided_sheet(b, b.today)[0]["sides"]
    out += _off("Balance sheet, T form: liabilities and assets", left.total, right.total)
    start, cash = ledger.year_of(b.today), lambda on: sum((v for k, v in ledger.balances(b, on).items() if b.accounts[k].type in final.CASH), ZERO)
    moved = ledger.moved(b, start, b.today)
    flow = ledger.profit_and_loss(b, start, b.today)["net"] - sum((v for k, v in moved.items() if not ledger.is_pl(b.accounts[k]) and b.accounts[k].type not in final.CASH), ZERO)
    return out + _off("Cash flow statement and cash in the balance sheet", cash(start - dt.timedelta(1)) + flow, cash(b.today))


def taxes(b: Books) -> list[str]:
    """6. The GST ledgers are the GST summary of each month; TDS Payable is the TDS list. Filed months are not worked out again every night: this year only."""
    out, first = [], max(b.book.start, ledger.year_of(b.today))
    skip = ledger.brought(b)
    for m in months(first, b.today):
        if m in skip:
            continue
        z = month_end(m)
        if b.book.org.get("gstin") and not b.book.org.get("composition"):
            x, t = gstbooks.month(b, m), gstbooks.gstr3b(b, m, z)
            for k, name in gstbooks.IN.items():
                out += _off(f"Output {name} of {month(m)}, ledger and GST summary", x["out"][k], t["a"][k] + t["b"][k])
                out += _off(f"Input {name} of {month(m)}, ledger and GST summary", x["itc"][k], t["C"][k])
                out += _off(f"Reverse charge {name} of {month(m)}, ledger and GST summary", x["rcm"][k], t["d"][k])
        out += _off(f"TDS of {month(m)}, ledger and TDS list", connect._deducted(b, m), sum((r2(d.tds * d.fx) for d in connect._tds_docs(b, m)), ZERO))
    return out[:15]


def banks(b: Books) -> list[str]:
    """7. A bank reconciliation ends with the balance that stands on the statement."""
    out = []
    for x in Account.objects.filter(book=b.book, pk__in=Reconciliation.objects.filter(book=b.book, status="Reconciled").values("account")):
        last = recon.last_of(b, x)
        s = recon.brs(b, b.accounts[x.key], last.end)
        out += _off(f"{x.name} on {date(last.end)}, reconciliation and statement", s["bank"], last.closing)
    return out


def depreciation(b: Books) -> list[str]:
    """8. Accumulated depreciation is the total of the asset register."""
    from .actions import booked
    want: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for x in Asset.objects.filter(book=b.book).exclude(status__in=("Draft", "Canceled")):
        if not x.data.get("gone"):
            want[x.accumulated_id] += booked(b, x, b.today + FAR)
    now = ledger.balances(b, b.today + FAR)
    return [t for pk, v in want.items() for t in _off(f"{b.account_of[pk].name}, ledger and asset register", -now.get(b.account_of[pk].key, ZERO), v)]


def nightly(b: Books) -> list[str]:
    """The message to the Partner: one that stands until the books are right again. It goes by itself when they are."""
    got = faults(b)
    open_ = Sent.objects.filter(book=b.book, kind=KIND, state="Open").first()
    if got:
        text = f"The nightly check of the books found {len(got)} {'thing' if len(got) == 1 else 'things'} that {'does' if len(got) == 1 else 'do'} not agree"
        if open_ is None:
            rules.Sent.objects.create(book=b.book, kind=KIND, page="reports", to="Partner", subject=text, body="\n".join(got), state="Open")
        elif open_.body != "\n".join(got):
            open_.subject, open_.body = text, "\n".join(got)
            open_.save()
    elif open_ is not None:
        open_.state = "Done"
        open_.save()
    return got


__all__ = ["faults", "nightly"]
