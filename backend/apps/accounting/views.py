"""
The accounting side over HTTP. Every view starts with `enter`, the only door to the books of a client; what a role may not do is
refused here and not only hidden in the menu. Amounts go out as text.
"""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json

from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny

from apps.core.exceptions import BusinessRuleError
from apps.core.views import require_firm
from apps.gst.views import reply

from . import actions, einvoice, forms, home as pages, inbox, jobs, lists, menus, out, picks, portal, records, reports, store
from .access import enter, is_outside
from .books import day as books_day
from .forms import Ask
from .models import Comment, Document, Paper, Request
from .recon import due_cheques
from .save import save
from .spec import page as page_spec, spec
from .text import date

DRAFTS = 20  # forms kept for one person


def said_moment(iso: str) -> str:
    return f"{timezone.localtime(dt.datetime.fromisoformat(iso)):%d-%m-%Y, %H:%M}"


def asks(f):
    """A question that has to be answered first is an answer like any other: nothing was saved."""
    @functools.wraps(f)
    def g(request, *a, **k):
        try:
            with transaction.atomic():
                return f(request, *a, **k)
        except Ask as e:
            return reply({"ask": e.answer})
    return g


def once(request, make):
    """The same press twice makes one document: the second gets the answer of the first."""
    token = str(request.data.get("token") or "")[:64]
    if not token:
        return make()
    try:
        with transaction.atomic():
            r = Request.objects.create(user=request.user, token=token)
    except IntegrityError:
        r = Request.objects.select_for_update().get(user=request.user, token=token)
        if r.answer is not None:
            return r.answer
    out = make()
    if isinstance(out, dict) and ("win" in out or "menu" in out):  # a window to fill first: nothing is done yet, the same press goes on
        r.delete()
        return out
    r.answer = json.loads(json.dumps(out, default=str))
    r.save(update_fields=["answer"])
    return out


def _page(name: str) -> str:
    if name not in spec("pages"):
        raise BusinessRuleError("This page is not there.", code="not_found", status_code=404)
    return name


def _q(request) -> dict:
    return {k: v for k, v in request.query_params.items()}


# ------------------------------------------------ firm, frame, home

@api_view(["GET"])
def firm(request):
    require_firm(request)
    return reply({**pages.firm(request.user, request.query_params.get("filter") or "All clients"), "outside": is_outside(request.user)})


@api_view(["GET", "POST"])
@asks
def new(request):
    """Sets up the books of a client (setup.py)."""
    from . import setup
    require_firm(request)
    if request.method == "GET":
        return reply(setup.show(request.user, request.query_params))
    d = request.data
    return reply(once(request, lambda: setup.make(request.user, d.get("client"), d.get("v") or {}, d.get("modules") or [], d.get("ok") or [])))


@api_view(["POST"])
@asks
def demo_clients(request):
    """Loads the demo clients that are missing in this firm. A client that is there stays as it is."""
    from . import demo, setup
    setup.may(request.user)
    firm = require_firm(request)
    want = demo.missing(firm)
    return reply({"made": [b.client.name for b in demo.load_all(firm) if b.demo in want]})


@api_view(["GET"])
def frame(request, client):
    b, a = enter(request, client)
    if a.seat.book_id != b.book.pk:
        a.remember()
    if Document.objects.filter(book=b.book, status="Post-dated").exists():
        b, a = enter(request, client, lock=True)
        due_cheques(b)
    return reply(pages.frame(b, a))


@api_view(["GET"])
def home(request, client):
    b, a = enter(request, client)
    return reply(pages.home(b, a, _q(request)))


@api_view(["POST"])
def seat(request, client):
    """What is kept for one person: role to look with, columns, own views, a form that is not finished."""
    b, a = enter(request, client)
    d = request.data
    if "as" in d:
        if a.own != "Partner":
            raise BusinessRuleError("Only a Partner can see the books as another person.", code="no_right", status_code=403)
        a.remember(**{"as": d["as"] if d["as"] in a.roles and d["as"] != "Partner" else None})
    if "cols" in d:
        a.remember(cols={**(a.seat.data.get("cols") or {}), _page(d["page"]): d["cols"]})
    if "view" in d:
        _view(b, a, _page(d["page"]), d["view"])
    if "draft" in d:
        kept = {k: v for k, v in (a.seat.data.get("drafts") or {}).items() if k != f"{b.book.client_id}:{d['at']}"}
        if d["draft"]:
            kept[f"{b.book.client_id}:{d['at']}"] = {"s": d["draft"], "on": timezone.now().isoformat()}
        a.remember(drafts=dict(sorted(kept.items(), key=lambda x: x[1]["on"])[-DRAFTS:]))
        return reply({"ok": True})
    return reply({"ok": True})


def _view(b, a, page: str, v: dict):
    """An own view of a list. One that others see too stands in the books."""
    at, name = f"{b.book.pk}:{page}", str(v.get("name") or "").strip()
    if not name:
        forms.stop("Enter the name of the view", "name")
    if name in page_spec(page)["views"]:
        forms.stop("A ready view has this name already", "name")
    mine = {**(a.seat.data.get("views") or {})}
    rest = [x for x in mine.get(at, []) if x["name"] != name]
    every = {**(b.setting("views") or {})}
    others = [x for x in every.get(page, []) if x["name"] != name or x.get("by") != a.user.pk]
    if not v.get("delete"):
        lines = [{"f": str(c.get("f") or ""), "c": str(c.get("c") or ""), "v": str(c.get("v") or "")} for c in v.get("lines") or [] if c.get("f")]
        if not lines:
            forms.stop("Choose at least one condition", "lines")
        lists.pattern(v.get("pattern") or "", len(lines))
        row = {"name": name, "lines": lines, "pattern": v.get("pattern") or "", "fav": bool(v.get("fav")), "who": v.get("who") or "Only Me", "cols": [str(c) for c in v.get("cols") or []]}
        if row["who"] == "Only Me":
            rest.append(row)
        else:
            others.append({**row, "by": a.user.pk, "users": v.get("users") or []})
    a.remember(views={**mine, at: rest})
    if others != every.get(page, []):
        b.book.settings = {**b.book.settings, "views": {**every, page: others}}
        b.book.save()


# ------------------------------------------------ lists and records

@api_view(["GET"])
def rows(request, client, page):
    b, a = enter(request, client)
    if not a.on(_page(page)):
        raise BusinessRuleError(f"{page_spec(page)['title']} is switched off for this client. Settings, Modules switches it on.", code="off")
    return reply(lists.show(b, page, a, _q(request)))


@api_view(["GET"])
def strip(request, client, page, key):
    b, a = enter(request, client)
    a.need(_page(page))
    return reply(lists.strip(b, page, a, _q(request), key))


@api_view(["GET"])
def record(request, client, page, key):
    b, a = enter(request, client)
    return reply(records.view(b, a, _page(page), key, request.query_params.get("tab") or ""))


@api_view(["POST"])
@asks
def comment(request, client, page, key):
    b, a = enter(request, client, lock=True)
    a.need(_page(page))
    x, text = forms.record(b, page, key), str(request.data.get("text") or "").strip()
    if not text:
        forms.stop("Write the comment first")
    if request.data.get("out"):
        who = b.party_of.get(getattr(x, "party_id", None))
        if who is None or not who.data.get("portal"):
            forms.stop("The portal is not switched on for this customer")
        text = f"{portal.TO}{who.name}\n{text}"
    Comment.objects.create(book=b.book, page=page, key=key, text=text[:4000])
    store.log(b, "comment", f"Comment: {text[:200]}", page, key, records.title_of(x))
    return reply({"ok": True})


@api_view(["POST"])
@asks
def act(request, client, page, key):
    b, a = enter(request, client, lock=True)
    d = request.data
    return reply(once(request, lambda: actions.act(b, a, _page(page), key, str(d.get("do") or ""), d.get("v"), d.get("ok") or [])))


@api_view(["POST"])
@asks
def bulk(request, client, page):
    b, a = enter(request, client, lock=True)
    a.need(_page(page))
    d = request.data
    keys = [str(k) for k in d.get("keys") or []][:5000]
    return reply(once(request, lambda: actions.many(b, a, page, str(d.get("do") or ""), keys, d.get("v"), d.get("ok") or [])))


# ------------------------------------------------ forms

def _state(request, page) -> dict:
    """The form as the browser has it. Only the known parts are taken over."""
    got = request.data.get("s") or {}
    s = forms.blank(page)
    s.update({k: v for k, v in got.items() if k in ("key", "v", "lines", "al", "x", "g", "tab", "sub", "touched", "own_no", "retainer", "files", "from", "inv", "bulk", "retail", "scan", "vt", "project", "line", "debit") and v is not None})
    return s


def _answer(b, a, s) -> dict:
    drawn = forms.draw(b, a, s)
    return {"s": {k: v for k, v in s.items() if not k.startswith("_")}, "form": drawn}


@api_view(["GET"])
def form(request, client, page):
    b, a = enter(request, client)
    if not a.on(_page(page)):
        raise BusinessRuleError(f"{page_spec(page)['title']} is switched off for this client. Settings, Modules switches it on.", code="off")
    q = _q(request)
    at = f"{b.book.client_id}:{page}:{q.get('key') or 'new'}"
    kept = (a.seat.data.get("drafts") or {}).get(at)
    if kept and q.get("draft"):
        s = {**forms.blank(page), **kept["s"]}
        kept = None
    else:
        s = forms.start(b, a, page, q)
    return reply({**_answer(b, a, s), "kept": said_moment(kept["on"]) if kept else ""})


@api_view(["POST"])
@asks
def form_try(request, client, page):
    b, a = enter(request, client)
    a.need(_page(page), "e" if (request.data.get("s") or {}).get("key") else "c")
    s = _state(request, page)
    for what in request.data.get("what") or []:
        forms.change(b, a, s, str(what))
    return reply(_answer(b, a, s))


@api_view(["POST"])
@asks
def form_tool(request, client, page):
    from .tools import tool
    b, a = enter(request, client)
    a.need(_page(page), "e" if (request.data.get("s") or {}).get("key") else "c")
    s = _state(request, page)
    out = tool(b, a, s, str(request.data.get("do") or ""), request.data.get("v"))
    return reply(out or _answer(b, a, s))


@api_view(["POST"])
@asks
def form_save(request, client, page):
    b, a = enter(request, client, lock=True)
    d = request.data
    s = _state(request, _page(page))
    buttons = {x["do"] for x in forms.buttons(a, s)}
    do = str(d.get("do") or "")
    if do not in buttons:
        forms.stop("This button is not possible here")


    def make():
        got = save(b, a, s, do, d.get("ok") or [], str(d.get("why") or "").strip())
        at = f"{b.book.client_id}:{page}:{s['key'] or 'new'}"
        if at in (a.seat.data.get("drafts") or {}):
            a.remember(drafts={k: v for k, v in a.seat.data["drafts"].items() if k != at})
        return got
    return reply(once(request, make))


@api_view(["GET", "POST"])
@asks
def pick(request, client, kind):
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "POST":
        return reply(picks.quick(b, a, kind, request.data.get("name")))
    return reply(picks.pick(b, a, kind, request.query_params.get("of") or "", _q(request)))


@api_view(["POST"])
@asks
def tool(request, client):
    """An entry of a list menu that is work of its own."""
    b, a = enter(request, client, lock=True)
    d = request.data
    return reply(once(request, lambda: menus.tool(b, a, _page(d.get("page") or ""), str(d.get("do") or ""), d.get("v"), d.get("ok") or [])))


@api_view(["POST"])
@parser_classes([MultiPartParser, JSONParser])
def export(request, client):
    """A list as a file. It is written down who took out what."""
    b, a = enter(request, client)
    o = request.data.get("o") or request.data
    try:
        o = json.loads(o) if isinstance(o, str) else dict(o)
    except ValueError:
        forms.stop("The request cannot be read")
    page = _page(o.get("page") or "")
    a.need(page)
    if not a.may("Export data to a file"):
        raise BusinessRuleError("The role has no right to export.", code="no_right", status_code=403)
    sheet = out.of_list(b, a, page, o["view"], ) if isinstance(o.get("view"), dict) else out.of_list(b, a, page, None, books_day(o.get("from")), books_day(o.get("to")))
    kind = str(o.get("as") or "XLSX").upper()
    data = out.file([sheet], kind, o.get("decimals") or "", str(o.get("password") or ""), lists.said_name(a))
    store.log(b, "export", f"Export of {sheet.title}, {len(sheet.lines)} lines, as {kind}", page)
    return out.answer(data, kind, f"{b.book.org.get('short') or b.book.client.name} {sheet.title}")


# ------------------------------------------------ papers and files

KIND = {"pdf": b"%PDF", "png": b"\x89PNG", "jpg": b"\xff\xd8\xff", "jpeg": b"\xff\xd8\xff", "xlsx": b"PK\x03\x04", "docx": b"PK\x03\x04", "xls": b"\xd0\xcf\x11\xe0", "csv": b"", "txt": b""}
MOST = 7 * 1024 * 1024


def keep_paper(b, file, folder="", page="", key="") -> Paper:
    """Stores one file. What it is, is read from its first bytes and not from its name."""
    from .save import key_for
    end = file.name.rsplit(".", 1)[-1].lower() if "." in file.name else ""
    if end not in KIND:
        forms.stop(f"{file.name}: this kind of file is not taken. Possible: {', '.join(KIND)}.")
    if file.size > MOST:
        forms.stop(f"{file.name} is larger than 7 MB")
    head = file.read(8)
    file.seek(0)
    if not head.startswith(KIND[end]) or not head:
        forms.stop(f"{file.name} is empty or is not a real {end} file")
    p = Paper(book=b.book, key=key_for(Paper, b, "p"), name=file.name[:300], folder=folder, by="Upload", date=b.today, status="Done" if page else "Unreadable", about=f"{page}:{key}" if page and key else "")
    if page in lists.TY and key:
        p.document = b.document(key)
    p.sha256 = sha(file)
    if not page:
        inbox.take(b, p, file.read())
        file.seek(0)
    p.file.save(f"{p.key}.{end}", file, save=False)
    p.save()
    return p


def sha(file) -> str:
    h = hashlib.sha256()
    for part in file.chunks():
        h.update(part)
    file.seek(0)
    return h.hexdigest()


@api_view(["POST"])
@parser_classes([MultiPartParser, JSONParser])
@asks
def upload(request, client):
    b, a = enter(request, client, lock=True)
    page, key = request.data.get("page") or "", request.data.get("key") or ""
    if page == "reconcile":  # the statement of the bank, kept with its reconciliation
        a.need("banking", "e")
        if key not in b.accounts:
            forms.stop("This account is not there any more")
    elif page:
        a.need(_page(page), "e" if key else "c")
        if key:
            forms.record(b, page, key)
    else:
        a.need_part("Documents", "c")
    files = request.FILES.getlist("file")
    if not files:
        forms.stop("Choose a file")
    folder, out, twice = str(request.data.get("folder") or "")[:100], [], []
    if folder and (folder not in [f["name"] for f in inbox.folders(b)] or not inbox.sees(b, a, folder)):
        forms.stop("This folder is not there, or you may not open it")
    for f in files[:20]:
        same = Paper.objects.filter(book=b.book, sha256=sha(f)).select_related("document")  # the same file twice is known by its content
        same = same.filter(about=f"{page}:{key}") if page else same
        if p := same.first():
            twice.append(f"{f.name} is here already" + (f": {p.name} of {date(p.date)}" + (f", with {inbox.named(b, p)}" if inbox.named(b, p) else "") if inbox.sees(b, a, p.folder) else ""))
            continue
        p = keep_paper(b, f, folder, page, key)
        out.append(p)
        store.log(b, "upload", f"File added: {p.name}", page or "documents", key or p.key)
    return reply({"files": [{"key": p.key, "name": p.name, "read": p.status == "Processed"} for p in out], "twice": twice})


@api_view(["GET"])
def paper_file(request, client, key):
    b, a = enter(request, client)
    p = Paper.objects.filter(book=b.book, key=key).first()
    if p is None or not p.file:
        raise BusinessRuleError("This file is not there.", code="not_found", status_code=404)
    if not inbox.sees(b, a, p.folder):
        raise BusinessRuleError("This file is not there.", code="not_found", status_code=404)
    page = (p.about or "").split(":")[0] or (lists.PG.get(p.document.kind, "") if p.document_id else "")
    if page:
        a.need("banking" if page == "reconcile" else page)
    else:
        a.need_part("Documents")
    end = p.file.name.rsplit(".", 1)[-1].lower()
    kind = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}.get(end, "application/octet-stream")
    with p.file.open("rb") as f:
        r = HttpResponse(f.read(), content_type=kind)
    return _named(r, p.name, kind != "application/octet-stream")


def _named(r: HttpResponse, name: str, inline=False) -> HttpResponse:
    from django.utils.http import content_disposition_header
    r["Content-Disposition"] = content_disposition_header(not inline, name)
    r["X-Content-Type-Options"] = "nosniff"
    r["Cache-Control"] = "private, no-store"
    return r


@api_view(["GET"])
def portal_json(request, client, what):
    """The e-invoice or the e-way bill file. A person uploads it with the own login of the client."""
    b, a = enter(request, client)
    a.need("invoices" if what == "einvoice" else "eway")
    keys = [k for k in (request.query_params.get("keys") or "").split(",") if k]
    data = einvoice.invoices(b, keys) if what == "einvoice" else einvoice.eway(b, keys)
    name = f"{'DEMO-' if b.book.demo else ''}{what}-{b.today:%d%m%Y}.json"
    r = HttpResponse(json.dumps(data, indent=1, ensure_ascii=False), content_type="application/json")
    return _named(r, name)


# ------------------------------------------------ papers to print, a shared link

@api_view(["GET"])
def prints(request, client):
    """The papers of one or more documents, to print or to save as PDF from the browser."""
    b, a = enter(request, client)
    out = []
    for at in (request.query_params.get("of") or "").split(",")[:200]:
        page, _, key = at.partition("/")
        a.need(_page(page))
        x = forms.record(b, page, key)
        out.append({"page": page, "key": key, "title": records.title_of(x), "blocks": records.body(b, a, page, x, "Document" if "Document" in page_spec(page)["tabs"] else page_spec(page)["tabs"][0])})
    copies = [c for c in (request.query_params.get("copies") or "").split("|") if c]
    if copies:
        out = [{**p, "blocks": [{**x, "copy": c} for x in p["blocks"]]} for p in out for c in copies]
    return reply({"papers": out, "how": request.query_params.get("how") or "", "demo": bool(b.book.demo)})


@api_view(["GET"])
@permission_classes([AllowAny])
def shared(request, token):
    """One document for the person who has its link. Nothing else of the books is visible."""
    if token.startswith("r."):
        return reply(reports.shared(token[2:]))
    b, x = actions.shared(token)
    return reply({"title": records.title_of(x), "client": b.book.org.get("name") or b.book.client.name, "blocks": [records.paper(b, None, x)]})


# ------------------------------------------------ import from a file (imports.py)

@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, JSONParser])
@asks
def imports(request, client):
    """do: read (with the file), preview, take, undo."""
    from . import imports as im
    b, a = enter(request, client, lock=request.method == "POST")
    d = request.query_params if request.method == "GET" else request.data
    what, do = str(d.get("what") or ""), d.get("do")
    if request.method == "GET":
        if d.get("sample"):
            kind = "CSV" if d["sample"] == "CSV" else "XLSX"
            if what == "Payout report":
                a.need("banking", "c")
                return out.answer(im.PAYOUTS, "CSV", "Sample payout report")
            im.may(a, im.kind(what))
            return out.answer(im.sample(what, kind), kind, f"Sample {what}")
        if d.get("errors"):
            return out.answer(im.errors(b, a, what, d["errors"]), "XLSX", f"{what}, lines with errors")
        return reply(im.start(b, a, what))
    if do == "read":
        return reply(im.read(b, a, what, request.FILES.get("file"), d))
    if do == "preview":
        return reply(jobs.run(request, b, a, lambda: im.size(b, what, d), lambda b, a: im.preview(b, a, what, d)))
    if do == "undo":
        return reply(jobs.run(request, b, a, lambda: im.size_of_undo(b, d.get("id")), lambda b, a: im.undo(b, a, d.get("id"), d.get("ok") or []), once))
    return reply(jobs.run(request, b, a, lambda: im.size(b, what, d), lambda b, a: im.take(b, a, what, d, d.get("ok") or []), once))


@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, JSONParser])
@asks
def tally(request, client):
    """Import from Tally. do: add (files), drop, ledgers, check, take. Undo is that of every import."""
    from . import tally as ty
    b, a = enter(request, client, lock=request.method == "POST")
    d = request.query_params if request.method == "GET" else request.data
    do = d.get("do")
    if request.method == "GET":
        return reply(ty.compared(b, a, d["batch"]) if d.get("batch") else ty.show(b, a))
    if do == "add":
        return reply(ty.add(b, a, request.FILES.getlist("file"), str(d.get("password") or "")))
    if do == "drop":
        return reply(ty.drop(b, a, int(d.get("n") or 0)))
    if do == "ledgers":
        return reply(ty.ledgers(b, a))
    if do == "check":
        return reply(jobs.run(request, b, a, lambda: ty.size(b, a), lambda b, a: ty.check(b, a, d.get("maps") or {})))
    return reply(jobs.run(request, b, a, lambda: ty.size(b, a), lambda b, a: ty.take(b, a, d.get("ok") or []), once))


@api_view(["GET"])
def job(request, client, pk):
    """How far the work in the background is, and its answer. Only for the person who started it."""
    enter(request, client)
    return reply(jobs.state(request.user, client, pk))
