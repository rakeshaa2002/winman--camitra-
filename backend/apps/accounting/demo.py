"""
The two demo clients (brief, Part N), from official/spec.json. Everything in them is made up; no GSTIN has a right check digit.
They are marked as demo, can be taken away with one button, and nothing of them goes to a government site.
"""
from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path

from django.db import connection, transaction
from django.utils import timezone

from apps.core import statuses
from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, Firm

from . import stock, store
from .books import Books, HOLD, day
from .models import (Account, Allocation, Asset, BankLine, BankMatch, Book, BookEvent, Document, DocumentLine, Item, NumberSeries, Paper, Party, PeriodLock, Reconciliation,
                     Simple)
from .posting import Writer, drafts_of
from .sums import D, calc

STATUS = {"Proprietor": statuses.INDIVIDUAL, "Partnership Firm": statuses.FIRM, "LLP": statuses.LLP, "Private Limited Company": statuses.DOMESTIC_CO}
MASTERS = ("pricelists", "itemgroups", "composite", "transfers", "projects", "timesheet", "budgets")


@lru_cache(maxsize=1)
def source() -> dict:
    return json.loads((Path(__file__).parent / "official" / "spec.json").read_text(encoding="utf-8"))["demo"]


def missing(firm: Firm) -> list[str]:
    """The demo clients this firm does not have, or took away."""
    have = set(Book.objects.filter(firm=firm).exclude(demo="").values_list("demo", flat=True))
    return [key for key in source()["books"] if key not in have]


@transaction.atomic
def load_all(firm: Firm) -> list[Book]:
    Firm.objects.select_for_update().get(pk=firm.pk)  # two people who press together load them once
    return [load(firm, key) for key in source()["books"]]


def _lines_data(x: dict, leave: set) -> dict:
    return {k: v for k, v in x.items() if k not in leave and v not in (None, "")}


@transaction.atomic
def load(firm: Firm, key: str) -> Book:
    """Loads one demo client. Is it there already, nothing happens."""
    have = Book.objects.filter(firm=firm, demo=key).select_related("client").first()
    if have:
        return have
    src = source()["books"][key]
    org = src["org"]
    if Client.everyone.filter(firm=firm, pan=org["pan"]).exists():
        raise BusinessRuleError(f"A client with the PAN {org['pan']} is there already, so the demo client {org['name']} cannot be opened.")
    client = Client.objects.create(firm=firm, name=org["name"], pan=org["pan"], assessee_status=STATUS[org["btype"]], date_of_birth=dt.date(2023, 1, 2), address=org["addr"], email=org["email"])
    settings = {"costing": org["costing"], "round": bool(org.get("round")), "approval_limit": org.get("limit") or 100000, "fx_today": org.get("fxToday") or {}, "upi": org.get("upi") or "",
                "cost_centres": src["cc"], "godowns": src["godowns"], "tasks": src["tasks"], "bankrules": src["bankrules"], "workflow": src["wf"], "portal": src["portal"], "g2b": src.get("g2b") or {},
                "people": src["users"], "prev": org.get("prev"), "opened": org.get("series") or {},
                "folders": [{**f, "users": [u.pk for u in firm.users.all() if u.role in f["users"]]} if "users" in f else dict(f) for f in _more("demoPapers")["folders"]], "modules": {m[0]: True for m in _spec("modules")}}  # in the demo every page shows something (A3)
    book = Book.objects.create(firm=firm, client=client, start=day(org["start"]), today=day(org["today"]), demo=key, org={k: v for k, v in org.items() if k not in ("series", "prev", "fxToday")}, settings=settings)
    Account.objects.bulk_create([Account(book=book, key=a["id"], name=a["name"], code=a.get("code", ""), type=a["type"], line=a.get("line") or "", system=bool(a.get("sys")), watch=a["id"] in ("bank", "ar", "gstpay", "tdspay"),
                                         position=n, data=_lines_data(a, {"id", "name", "code", "type", "line", "sys"})) for n, a in enumerate(src["accounts"])])
    Party.objects.bulk_create([Party(book=book, key=p["id"], kind=p["k"], name=p["name"], company=p.get("company", ""), treatment=p["treat"], gstin=p.get("gstin") or "", pan=p.get("pan") or "",
                                     state=p["state"], terms=p["terms"], currency=p["cur"], data=_lines_data(p, {"id", "k", "name", "company", "treat", "gstin", "pan", "state", "terms", "cur"})) for p in src["parties"]])
    b = Books(book)
    Item.objects.bulk_create([Item(book=book, key=i["id"], name=i["name"], sku=i.get("sku", ""), hsn=i["hsn"], kind=i["kind"], unit=i["unit"], rate=D(i["rate"]), cost=D(i["cost"]), gst=None if i["gst"] is None else D(i["gst"]),
                                   income=b.acc(i["income"]), expense=b.acc(i["expense"]), track=bool(i.get("track")), method=i.get("method") or "", open_qty=D((i.get("open") or {}).get("qty")),
                                   open_rate=D((i.get("open") or {}).get("rate")), reorder=i.get("reorder"), vendor=b.parties.get(i.get("vendor")),
                                   data=_lines_data(i, {"id", "name", "sku", "hsn", "kind", "unit", "rate", "cost", "gst", "income", "expense", "track", "method", "open", "reorder", "vendor"})) for i in src["items"]])
    b.load()
    _documents(b, src)
    store.set_opening(b, {k: (max(D(v), D(0)), max(-D(v), D(0))) for k, v in src["open"]["lines"].items()})
    _rest(b, src)
    now = timezone.now()
    BookEvent.objects.bulk_create([BookEvent(book=book, at=timezone.make_aware(dt.datetime.fromisoformat(e["at"])), who=e["by"], action="history", key=e.get("id") or "", number=e.get("no") or "", text=e["text"], why=e.get("why") or "")
                                   for e in reversed(src["log"])] + [BookEvent(book=book, at=now, user=get_current_user(), who=store.who(), action="demo", text="The demo client was loaded")])
    return book


def _spec(name):
    return json.loads((Path(__file__).parent / "official" / "spec.json").read_text(encoding="utf-8"))[name]


def _more(name):
    return json.loads((Path(__file__).parent / "official" / "more.json").read_text(encoding="utf-8"))[name]


def _documents(b: Books, src: dict):
    """All documents at once: written, costed and posted together."""
    ds, docs = [], []
    for raw in src["docs"]:
        d = {"status": "Open" if raw["t"] in ("opinv", "opbill") else "Draft", **raw}
        if d["t"] == "journal":
            d = {k: v for k, v in d.items() if k not in ("from", "to", "amt")}
            if str(d.get("no") or "").startswith("TB-"):
                d["tb"] = 1  # a trial balance that was imported, see ledger.brought
        cols, rows = b.rows_of(d, calc(d))
        doc = Document(book=b.book, **cols)
        ds.append((d, rows)); docs.append(doc)
    Document.objects.bulk_create(docs, batch_size=500)
    b._docs = {doc.key: doc for doc in docs}
    DocumentLine.objects.bulk_create([DocumentLine(document=doc, **r) for doc, (_, rows) in zip(docs, ds) for r in rows], batch_size=1000)
    Allocation.objects.bulk_create([a for doc, (d, _) in zip(docs, ds) for a in store._allocations(b, doc, d)], batch_size=1000)
    store.settle(b)
    costs, _ = stock.run(b, list(b.items.values()))
    w = Writer(b)
    for doc, (d, _) in zip(docs, ds):
        if doc.status not in HOLD:
            for dr in drafts_of(b, doc, d, costs.get(doc.pk, {})):
                w.add(dr)
    w.write()
    for kind, (prefix, _) in (src["org"].get("series") or {}).items():
        used = [int(d.number.rsplit("/", 1)[-1]) for d in docs if d.kind == kind and d.number.rsplit("/", 1)[-1].isdigit()]
        NumberSeries.objects.create(book=b.book, kind=kind, gstin=b.book.org.get("gstin") or "", year=store.year_name(b.book.start), prefix=prefix, next=max(used, default=0) + 1)
    names = {"si": "selfinvoice"}
    own = [d["self"] for d, _ in ds if d.get("self")]
    if own:
        NumberSeries.objects.create(book=b.book, kind=names["si"], gstin=b.book.org["gstin"], year=store.year_name(b.book.start), prefix=own[0].rsplit("/", 1)[0] + "/", next=len(own) + 1)


def _about(b: Books, text: str) -> str:
    """"vendors:Karthik Rao" with the key instead of the name."""
    where, _, name = text.partition(":")
    have = {"vendors": b.parties, "coa": b.accounts}.get(where) or {}
    return next((f"{where}:{x.key}" for x in have.values() if x.name == name), "")


def _rest(b: Books, src: dict):
    more = _more("demoPapers")
    book = b.book
    for page in MASTERS:
        for x in src[page]:
            first = next((v for k, v in x.items() if k in ("Name", "Project Name", "Transfer Order#", "Task")), "")
            Simple.objects.create(book=book, page=page, key=x["id"], name=str(first), status=x.get("Status") or "Active", date=day(x.get("Date")), data={**{k: v for k, v in x.items() if k != "id"}, **({"counted": 1} if page == "timesheet" else {})})
    types = {t["name"]: Simple.objects.create(book=book, page="assettypes", key=f"at{n + 1}", name=t["name"], data=t) for n, t in enumerate(src["assettypes"])}
    for a in src["assets"]:
        Asset.objects.create(book=book, key=a["id"], number=a["no"], name=a["name"], type=types.get(a["type"]), date=day(a["date"]), cost=D(a["cost"]), residual=D(a["residual"]), life=a["life"],
                             account=b.acc(a["acc"]), accumulated=b.acc(a["dacc"]), expense=b.acc("dep"), status=a.get("status") or "Active", data={"block": a.get("block") or ""})
    for part, l in src["locks"].items():
        PeriodLock.objects.create(book=book, part=part, date=day(l["date"]), reason=l["reason"])
    for r in src["recs"]:
        Reconciliation.objects.create(book=book, account=b.acc(r["acc"]), start=day(r["from"]), end=day(r["to"]), closing=D(r["close"]), done_on=day(r["on"]))
    lines = [BankLine(book=book, key=f["id"], account=b.acc(f["acc"]), date=day(f["date"]), text=f["text"], ref=f["ref"], amount=D(f["amt"]), state=f["st"]) for f in src["feed"]]
    BankLine.objects.bulk_create(lines)
    BankMatch.objects.bulk_create([BankMatch(line=l, document=x, part="bounce" if x.data.get("bounced") and (l.amount > 0) != (x.kind == "receipt") else "main") for l, x in ((l, b.document(f.get("doc"))) for l, f in zip(lines, src["feed"])) if x])
    for f in src["inbox"]:
        Paper.objects.create(book=book, key=f["id"], name=f["name"], date=day(f["date"]), by=f.get("by") or "Upload", status=f["st"], read={**(f.get("read") or {}), **({"unsure": f["unsure"]} if f.get("unsure") else {})}, folder=f.get("folder") or "")
    for n, f in enumerate(more["files"].get(book.demo) or []):
        Paper.objects.create(book=book, key=f"p{n + 1}", name=f["name"], date=day(f["date"]), by=f["by"], status="Done", folder=f["folder"], about=_about(b, f["about"]), read={"about": f["text"]})


@transaction.atomic
def remove(book: Book):
    """Takes a demo client away, with everything in its books. Only a demo client can go like this."""
    if not book.demo:
        raise BusinessRuleError("Only a demo client can be removed. The books of a real client stay.")
    client = book.client
    for tan in client.tans.filter(demo=True):  # what "Send to the TDS module" made
        for ret in tan.returns.order_by("-number"):
            for row in ret.deductions.all():
                row.delete()
            ret.delete()
        for c in tan.challans.all():
            c.delete()
        tan.delete()
    for p in client.deductees.all():
        p.delete()
    with connection.cursor() as c:
        c.execute("SELECT set_config('camitra.demo_gone', %s, true)", [str(book.pk)])
        tables = ["bankmatch", "assetrun", "paper", "allocation", "stockmove", "itemlot", "entryline", "entry", "documentline", "document", "bankline", "importbatch", "reconciliation", "asset", "simple", "item",
                  "daytotal", "party", "account", "numberseries", "periodlock", "comment", "sent", "bookevent", "acmember"]
        for t in tables:
            where = {"bankmatch": "line_id IN (SELECT id FROM accounting_bankline WHERE book_id = %s)", "assetrun": "asset_id IN (SELECT id FROM accounting_asset WHERE book_id = %s)",
                     "documentline": "document_id IN (SELECT id FROM accounting_document WHERE book_id = %s)"}.get(t, "book_id = %s")
            if t == "account":
                c.execute("UPDATE accounting_account SET parent_id = NULL WHERE book_id = %s", [book.pk])
            if t == "entry":
                c.execute("DELETE FROM accounting_entry WHERE book_id = %s AND turns_id IS NOT NULL", [book.pk])
            c.execute(f"DELETE FROM accounting_{t} WHERE {where}", [book.pk])
        c.execute("UPDATE accounting_acseat SET book_id = NULL WHERE book_id = %s", [book.pk])
    book.delete()
    client.delete()
