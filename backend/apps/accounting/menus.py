"""The entries of the list menus that are work of their own (brief, Part D "List menu"): depreciation, asset types, journal templates."""
from __future__ import annotations

import datetime as dt

from apps.core.exceptions import BusinessRuleError

from . import ownwork, store
from .access import Access
from .actions import booked, field, win
from .assets import depreciated, method, month_end
from .books import Books, day
from .forms import Ask, stop
from .models import Account, Asset, AssetRun, Simple
from .save import key_for, status_for
from .spec import options
from .sums import D, ZERO
from .text import date, fm, month, num



def tool(b: Books, a: Access, page: str, do: str, v: dict | None, ok: list[str]) -> dict:
    a.need(page)
    f = {"Run depreciation": _depreciation, "Asset Types": _types, "New Asset Type": _type, "Journal Templates": lambda *x: {"go": "journals?view=Templates"}, "Recurring Journals": lambda *x: {"go": "journals?view=Recurring"}, ownwork.ADD: ownwork.add}.get(do)
    if f is None:
        raise BusinessRuleError(f"{do}: this is not possible here.")
    return f(b, a, v, ok)


def _depreciation(b: Books, a: Access, v, ok) -> dict:
    """One journal for all assets, up to the end of a month."""
    a.need("assets", "e")
    a.need("journals", "c")
    last = b.today if b.today == month_end(b.today) else b.today.replace(day=1) - dt.timedelta(1)
    if v is None:
        return win("Run depreciation", "Run depreciation", [field("d", "Up to the end of", "date", str(last), must=True, help="The last day of a month. What is booked already is not booked again.")], "Show the amounts", note="One journal for all active assets: Dr Depreciation Expense, Cr Accumulated Depreciation.")
    on = day(v.get("d"))
    if on is None or on != month_end(on):
        stop("Choose the last day of a month", "d")
    if on > b.today and on != month_end(b.today):
        stop("Depreciation is not booked ahead of the month", "d")
    store.must_be_open(b, "journal", on)
    rows = []
    for x in Asset.objects.filter(book=b.book, status="Active").select_related("type", "accumulated", "expense").order_by("id"):
        if method(x)[0].startswith("Non"):
            continue
        amount = depreciated(x, on) - booked(b, x, on)
        if amount > 0:
            rows.append((x, amount))
    if not rows:
        stop(f"Nothing to book: the depreciation up to {date(on)} is in the books already")
    if "book" not in ok:
        raise Ask(ask="sure", title="Book the depreciation", yes="Book", code="book", text="\n".join([f"{x.name} ({x.number}): {fm(n)}" for x, n in rows] + ["", f"Total {fm(sum((n for _, n in rows), ZERO))}, journal of {date(on)}"]))
    sums: dict = {}
    for x, n in rows:
        sums[(x.expense_id, x.accumulated_id, x.data.get("cc") or "")] = sums.get((x.expense_id, x.accumulated_id, x.data.get("cc") or ""), ZERO) + n
    lines = []
    for (e, acc, cc), n in sums.items():
        lines += [{"acc": b.account_of[e].key, "dr": num(n), "cc": cc}, {"acc": b.account_of[acc].key, "cr": num(n), "cc": cc}]
    d = {"t": "journal", "no": store.next_number(b, "journal", on), "date": on, "notes": f"Depreciation up to {month(on)}", "ref": "", "lines": lines, "by": a.user.get_full_name() or a.user.username, "deprun": 1}
    d["status"] = status_for(b, a, "journals", d, False)
    j = store.put(b, d)
    AssetRun.objects.bulk_create([AssetRun(asset=x, document=j, date=on, amount=n) for x, n in rows])
    store.log(b, "action", f"Depreciation up to {date(on)}: {fm(sum((n for _, n in rows), ZERO))} for {len(rows)} assets", "journals", j.key, j.number)
    return {"toast": f"{j.number}: depreciation of {len(rows)} assets is booked", "go": f"journals/{j.key}"}


def _types(b: Books, a: Access, v, ok) -> dict:
    rows = [[t.name, t.data.get("method") or "", num(t.data["percent"]) if D(t.data.get("percent")) else "", t.data.get("freq") or "Monthly", str(t.data.get("life") or "")] for t in Simple.objects.filter(book=b.book, page="assettypes")]
    return {"win": {"do": "New Asset Type", "title": "Asset Types", "fields": [], "yes": "New Asset Type", "wide": 760, "table": {"cols": [["Fixed Asset Type", 0], ["Depreciation Method", 0], ["Percentage", 1], ["Frequency", 0], ["Asset Life (in months)", 1]], "rows": [{"key": r[0], "v": r} for r in rows]}}}


def _type(b: Books, a: Access, v, ok) -> dict:
    METHODS = options("depMethod")
    a.need("assets", "c")
    acc = lambda key, label, of, std: field(key, label, "account", std, a=of, text=b.accounts[std].name if std in b.accounts else "", must=True)  # noqa: E731
    if not v or "name" not in v:
        return win("New Asset Type", "New Asset Type", [field("name", "Fixed Asset Type Name", must=True), field("method", "Depreciation Method", "list", METHODS[0], opts=METHODS, text=METHODS[0], must=True), field("percent", "Depreciation Percentage", "num", help="Only for the declining balance method"),
                   field("freq", "Depreciation Frequency", "seg", "Monthly", opts=["Monthly", "Yearly"]), field("comp", "Computation Type", "seg", "Pro Rata", opts=["Pro Rata", "Non Pro Rata"]), field("life", "Asset Life (in months)", "num", "120", must=True), field("res", "Residual value in percent", "num", "5"), acc("acc", "Fixed Asset Account", "asset", "furn"),
                   acc("dacc", "Depreciation Account", "asset", "dfurn"), acc("exp", "Expense Account", "expense", "dep")], wide=560)
    name = str(v.get("name") or "").strip()
    if not name:
        stop("Enter the name", "name")
    if Simple.objects.filter(book=b.book, page="assettypes", name__iexact=name).exists():
        stop("An asset type has this name already", "name")
    how = v.get("method") if v.get("method") in METHODS else METHODS[0]
    percent, life = D(v.get("percent")), D(v.get("life"))
    if how.startswith("Declining") and not 0 < percent <= 100:
        stop("Enter the percentage, up to 100", "percent")
    if how.startswith("Straight") and not 1 <= life <= 1200:
        stop("Enter the life in months", "life")
    for k in ("acc", "dacc", "exp"):
        if not Account.objects.filter(book=b.book, key=v.get(k) or "").exists():
            stop("Choose the accounts", k)
    Simple.objects.create(book=b.book, page="assettypes", key=key_for(Simple, b, "at"), name=name,
                          data={"name": name, "method": how, "percent": num(percent), "freq": v.get("freq") or "Monthly", "comp": v.get("comp") or "Pro Rata", "life": int(life), "res": num(v.get("res") or 0), "acc": v["acc"], "dacc": v["dacc"], "exp": v["exp"]})
    store.log(b, "settings", f"New Asset Type: {name}", "assets")
    return {"toast": f"{name} is saved", "text": name}
