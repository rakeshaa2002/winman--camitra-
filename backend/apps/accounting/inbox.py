"""
The documents of a client (brief, I5): inbox, all files, statements of the bank, folders with rights.

A file stays in the inbox until it is added to an entry, attached to one, or put into a folder. Nothing is ever deleted here.
A folder "only for chosen people" is a setting of the books: {name, users: [ids]}; a Partner sees every folder.
"""
from __future__ import annotations

from django.db.models import Count, Q

from apps.core.models import User

from . import billread, forms, store
from .access import Access
from .actions import field, win
from .books import Books
from .lists import PG
from .models import Document, ImportBatch, Paper
from .spec import page as page_spec, spec
from .sums import D
from .text import date, fm, rs

TABS = ["Inbox", "All Files", "Bank Statements", "Folders"]
ADD = [("New Bill", "bills"), ("New Expense", "expenses"), ("New Vendor Credit", "vendorcredits")]
TO = ("bill", "expense", "vendorcredit", "payment", "invoice", "receipt", "creditnote", "journal", "purchaseorder", "boe")
WHO = ("All users with permission", "Only chosen users")


# ------------------------------------------------ folders

def folders(b: Books) -> list[dict]:
    return b.setting("folders") or [{"name": n} for n in spec("folders")]


def sees(b: Books, a: Access, folder: str) -> bool:
    f = next((f for f in folders(b) if f["name"] == folder), None)
    return f is None or "users" not in f or a.role == "Partner" or a.user.pk in f["users"]


def closed(b: Books, a: Access) -> list[str]:
    """Names of the folders this person may not look into."""
    return [f["name"] for f in folders(b) if not sees(b, a, f["name"])]


def paper(b: Books, a: Access, key: str) -> Paper:
    p = Paper.objects.filter(book=b.book, key=key).select_related("document").first()
    if p is None or not sees(b, a, p.folder):
        forms.stop("This file is not there any more", code="not_found")
    return p


# ------------------------------------------------ the page

def waiting(b: Books):
    return Paper.objects.filter(book=b.book, document=None, about="", folder="").exclude(status="Done").order_by("date", "id")


def page(b: Books, a: Access, q: dict) -> dict:
    a.need_part("Documents")
    tab = q.get("tab") if q.get("tab") in TABS else TABS[0]
    out = {"tab": tab, "tabs": TABS, "can": a.part("Documents", "c"), "edit": a.part("Documents", "e"), "folder": "", "add": [[t, p] for t, p in ADD if a.can(p, "c")]}
    if tab == "Bank Statements":
        return {**out, "cols": ["File Name", "Account", "Lines", "State"], "rows": _statements(b) if a.can("banking") else []}
    hid = closed(b, a)
    if tab == "Folders" and not q.get("folder"):
        n = {r["folder"]: r["n"] for r in Paper.objects.filter(book=b.book).exclude(folder="").values("folder").annotate(n=Count("id"))}
        names = {u.pk: u.get_full_name() or u.username for u in User.objects.filter(firm_id=b.book.firm_id)}
        said = lambda f: ", ".join([names[x] for x in f["users"] if x in names] or ["Partner"]) if "users" in f else WHO[0]  # noqa: E731
        return {**out, "cols": ["Folder", "Files", "Who may see it"], "rows": [{"key": f["name"], "v": [f["name"], str(n.get(f["name"], 0)), said(f)]} for f in folders(b) if f["name"] not in hid]}
    if tab == "Inbox":
        return {**out, "cols": ["File", "Came by", "Details read", "State"], "rows": [_read(b, p) for p in waiting(b)]}
    rows = Paper.objects.filter(book=b.book).exclude(folder__in=hid).select_related("document")
    if q.get("folder"):
        if q["folder"] in hid or q["folder"] not in [f["name"] for f in folders(b)]:
            forms.stop("This folder is not there, or you may not open it", code="not_found")
        rows, out["folder"] = rows.filter(folder=q["folder"]), q["folder"]
    else:
        rows = rows.exclude(Q(document=None) & Q(about="") & Q(folder="") & ~Q(status="Done"))
    if q.get("q"):
        rows = rows.filter(Q(name__icontains=q["q"]) | Q(document__number__icontains=q["q"]))
    n, pg = rows.count(), max(int(D(q.get("pg"))), 1)
    return {**out, "n": n, "pg": pg, "per": 100, "cols": ["File Name", "Details", "Uploaded By", "Associated To"], "rows": [_file(b, p) for p in rows[(pg - 1) * 100:pg * 100]]}


def _read(b: Books, p: Paper) -> dict:
    r, x = p.read or {}, None
    if r.get("tot") or r.get("no"):
        x = b.parties.get(r.get("party"))
    twin = billread.twin(b, r) if x else None
    return {"key": p.key, "file": bool(p.file), "name": p.name, "date": date(p.date), "by": p.by, "state": p.status,
            "read": [x.name if x else r.get("who") or "Vendor not read", " | ".join(t for t in (f"No. {r['no']}" if r.get("no") else "", date(r["date"]) if r.get("date") else "", rs(r.get("tot"))) if t)] if r.get("tot") or r.get("no") else None,
            "unsure": r.get("unsure") or "", "twin": f"{twin.number or 'An entry'} of {date(twin.date)} is in the books already" if twin else ""}


def _file(b: Books, p: Paper) -> dict:
    return {"key": p.key, "file": bool(p.file), "v": [p.name, " | ".join(t for t in (date(p.date), str((p.read or {}).get("about") or ""), p.folder) if t), p.by, named(b, p)], "go": _at(p)}


def _at(p: Paper) -> str:
    if p.document_id:
        return f"{PG.get(p.document.kind, 'journals')}/{p.document.key}"
    where, _, key = (p.about or "").partition(":")
    return (f"banking/{key}" if where == "reconcile" else f"{where}/{key}") if key else ""


def named(b: Books, p: Paper) -> str:
    if p.document_id:
        return f"{page_spec(PG[p.document.kind])['one']} {p.document.number or date(p.document.date)}" if p.document.kind in PG else p.document.number
    where, _, key = (p.about or "").partition(":")
    have = {"customers": b.parties, "vendors": b.parties, "items": b.items, "coa": b.accounts, "reconcile": b.accounts}.get(where, {})
    return ("Reconciliation of " if where == "reconcile" else "") + have[key].name if key in have else ""


def _statements(b: Books) -> list[dict]:
    out = []
    for i in ImportBatch.objects.filter(book=b.book).exclude(account=None).annotate(n=Count("lines"), rec=Count("lines", filter=Q(lines__state="Reconciled"))).select_related("account").order_by("-id"):
        state = "Undone" if i.state == "undone" else "Reconciled" if i.n and i.rec == i.n else "Imported" if i.n or i.state == "done" else "Not finished"
        out.append({"key": str(i.pk), "v": [i.file_name or "Typed by hand", i.account.name, str(i.n), state], "go": f"banking/{i.account.key}"})
    return out


# ------------------------------------------------ what can be done

def do(b: Books, a: Access, what: str, key: str, v: dict | None, ok: list[str]) -> dict:
    a.need_part("Documents", "c" if what == "New Folder" else "e")
    f = {"New Folder": _folder, "Edit Folder": _folder, "Delete Folder": _gone, "Move to folder": _move, "Attach to an entry": _attach, "Back to the inbox": _back, "Read again": _again}.get(what)
    if f is None:
        forms.stop("This is not possible here")
    return f(b, a, what, key, v)


def _keep(b: Books, rows: list[dict], text: str):
    b.book.settings = {**b.book.settings, "folders": rows}
    b.book.save()
    store.log(b, "folder", text, "documents")


def _folder(b: Books, a: Access, what: str, key: str, v: dict | None) -> dict:
    rows = folders(b)
    old = next((f for f in rows if f["name"] == key), None) if what == "Edit Folder" else None
    if what == "Edit Folder" and (old is None or not sees(b, a, key)):
        forms.stop("This folder is not there any more")
    people = [u for u in User.objects.filter(firm_id=b.book.firm_id, is_active=True).order_by("first_name", "username")]
    if v is None:
        have = (old or {}).get("users")
        return win(what, what, [field("n", "Folder Name", v=old["name"] if old else "", must=True), field("p", "Folder Permission", "seg", WHO[have is not None], opts=list(WHO))]
                   + [field(f"u{u.pk}", u.get_full_name() or u.username, "tick", bool(have and u.pk in have)) for u in people], note="The ticks count only for \"Only chosen users\". A Partner sees every folder.")
    name = " ".join(str(v.get("n") or "").split())[:100]
    if not name:
        forms.stop("Enter: Folder Name", "n")
    if any(f["name"].lower() == name.lower() and f is not old for f in rows):
        forms.stop(f"A folder {name} is there already", "n")
    new = {"name": name}
    if v.get("p") == WHO[1]:
        new["users"] = [u.pk for u in people if v.get(f"u{u.pk}")]
        if not new["users"]:
            forms.stop("Tick at least one person who may see the folder")
    if old and old["name"] != name:
        for p in Paper.objects.filter(book=b.book, folder=old["name"]):
            p.folder = name
            p.save()
    _keep(b, [new if f is old else f for f in rows] if old else [*rows, new], f"Folder {name}: {'changed' if old else 'made'}, for {', '.join(u.get_full_name() or u.username for u in people if u.pk in new['users']) if 'users' in new else 'all users with permission'}")
    return {"toast": f"Folder {name} {'changed' if old else 'made'}"}


def _gone(b: Books, a: Access, what: str, key: str, v) -> dict:
    if not sees(b, a, key):
        forms.stop("This folder is not there any more")
    if Paper.objects.filter(book=b.book, folder=key).exists():
        forms.stop(f"There are files in {key}. Move them to another folder first.")
    _keep(b, [f for f in folders(b) if f["name"] != key], f"Folder {key} removed, it was empty")
    return {"toast": f"Folder {key} removed"}


def _move(b: Books, a: Access, what: str, key: str, v: dict | None) -> dict:
    p = paper(b, a, key)
    names = [f["name"] for f in folders(b) if sees(b, a, f["name"])]
    if v is None:
        return win(what, f"Move {p.name}", [field("f", "Folder", "list", p.folder, text=p.folder, opts=names, must=True)], "Move")
    if v.get("f") not in names:
        forms.stop("Choose the folder", "f")
    p.folder = v["f"]
    p.save()
    store.log(b, "move", f"{p.name} was put into the folder {p.folder}", "documents", p.key)
    return {"toast": f"{p.name} is in {p.folder}"}


def _back(b: Books, a: Access, what: str, key: str, v) -> dict:
    p = paper(b, a, key)
    if p.document_id or p.about:
        forms.stop("This file belongs to an entry. It stays with it.")
    p.folder = ""
    p.status = "Processed" if (p.read or {}).get("tot") else "Unreadable"
    p.save()
    store.log(b, "move", f"{p.name} is in the inbox again", "documents", p.key)
    return {"toast": f"{p.name} is in the inbox"}


def _attach(b: Books, a: Access, what: str, key: str, v: dict | None) -> dict:
    p = paper(b, a, key)
    r = p.read or {}
    if v is None:
        kinds = [k for k in TO if k in PG and a.can(PG[k], "e")]
        rows = list(Document.objects.filter(book=b.book, kind__in=kinds).exclude(status__in=("Void", "Rejected")).order_by("-date", "-id")[:400])
        near = lambda d: (b.party_of[d.party_id].key != r.get("party") if d.party_id else True, abs(D(d.total) - D(r.get("tot"))) > 1)  # noqa: E731
        rows.sort(key=near)
        return win(what, f"Attach {p.name}", [], "Attach", table={"cols": [["Date", 0], ["Type", 0], ["Number", 0], ["Name", 0], ["Amount", 1]], "rows": [
            {"key": d.key, "tick": False, "v": [date(d.date), page_spec(PG[d.kind])["one"], d.number, b.party_of[d.party_id].name if d.party_id else "", fm(d.total)]} for d in rows]}, search=1, wide=760, note="Tick the entry this file belongs to.")
    keys = v.get("keys") or []
    if len(keys) != 1:
        forms.stop("Tick one entry")
    d = b.document(keys[0])
    if d is None or d.kind not in PG:
        forms.stop("This entry is not there any more")
    a.need(PG[d.kind], "e")
    p.document, p.status = d, "Done"
    p.save()
    store.log(b, "upload", f"File added: {p.name}", PG[d.kind], d.key, d.number)
    return {"toast": f"{p.name} is with {d.number or 'the entry'}"}


def _again(b: Books, a: Access, what: str, key: str, v) -> dict:
    p = paper(b, a, key)
    if not p.file:
        forms.stop("This file has no content to read")
    with p.file.open("rb") as f:
        take(b, p, f.read())
    p.save()
    return {"toast": "The details were read" if p.status == "Processed" else "Nothing could be read. Type it by hand."}


def take(b: Books, p: Paper, data: bytes):
    """Reads a bill. What cannot be read is typed by hand."""
    got = billread.read(b, data) if data[:4] == b"%PDF" else None
    p.read, p.status = got or {}, "Processed" if got else "Unreadable"
