"""Settings, Data (brief, J1): the import pages, export, and the backup of all books of a client as one ZIP with a password."""
from __future__ import annotations

import datetime as dt
import json
import secrets

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import out, store, zipped
from .access import Access
from .actions import field, win
from .books import Books
from .forms import stop
from .models import BookEvent, EntryLine, ImportBatch, Paper, Simple
from .spec import page as page_spec, spec
from .text import date

EXCEL = ["Chart of Accounts", "Opening Balances", "Customers", "Vendors", "Items", "Invoices", "Payments Received", "Credit Notes", "Expenses", "Bills", "Payments Made", "Vendor Credits", "Manual Journals", "Fixed Assets", "Trial Balance", "Payout report of Razorpay, Amazon, Flipkart"]
HOURS = 24


def _tally(b: Books, a: Access, name: str, q) -> list[dict]:
    t = spec("tally")
    return [{"b": "tally", "take": t["take"], "files": t["files"], "groups": t["groups"], "note": f"Order: {', '.join(t['order'])}. At the end the trial balance of Tally and of CA Mitra must be the same, ledger by ledger."}]


def last(b: Books) -> list[dict]:
    from .imports import line
    return [line(t) for t in ImportBatch.objects.filter(book=b.book, state__in=("done", "undone")).exclude(what="Bank statement").order_by("-id")[:30]]


def _excel(b: Books, a: Access, name: str, q) -> list[dict]:
    return [{"b": "imports", "rows": EXCEL, "open": q.get("what") if q.get("what") in EXCEL else "", "last": last(b), "clear": [[x.key, x.name] for x in b.accounts.values() if x.type == "Payment Clearing" and x.active]}, {"b": "note", "t": "Each import is checked first, shows every line with its reason, and can be undone as one batch as long as nothing was built on it."}]


def _export(b: Books, a: Access, name: str, q) -> list[dict]:
    pages = [p for p in spec("pages") if a.can(p) and a.on(p)]
    return [{"b": "exports", "rows": [[p, page_spec(p)["title"]] for p in pages]}, {"b": "links", "rows": [["Export a report", "reports"]]}, {"b": "note", "t": "Every export is written down in Activity Logs. Bank account numbers are never in an export."}]


# ------------------------------------------------ backup

def _partner(a: Access):
    if a.own != "Partner" or a.role != "Partner":
        raise BusinessRuleError("Only a Partner can take a backup.", code="no_right", status_code=403)


def _backup(b: Books, a: Access, name: str, q) -> list[dict]:
    tidy()
    rows = [{"key": x.key, "v": [x.data["at"], x.data["by"], x.data["size"], x.data["until"]], "menu": ["Download the backup"]} for x in Simple.objects.filter(book=b.book, page="backups", status="Active").order_by("-id")]
    return [{"b": "note", "t": f"All books of this client as Excel files and the attachments, in one ZIP with password. Only the Partner. The link works for {HOURS} hours, and the download is written down. The password is not kept: without it nobody can open the file. 7-Zip, WinRAR and WinZip open it."},
            {"b": "buttons", "rows": [["Make a backup", "", "Make a backup"]] if a.own == "Partner" else []}, *([{"b": "table", "cols": ["Made on", "By", "Size", "Works until"], "rows": rows}] if rows else [])]


def tidy():
    for x in Simple.objects.filter(page="backups", status="Active"):
        if dt.datetime.fromisoformat(x.data["end"]) < timezone.now():
            default_storage.delete(x.data["path"])
            x.status = "Gone"
            x.save()


def contents(b: Books, a: Access) -> list[tuple[str, bytes]]:
    """Everything of one client: each list, all entries line by line, the trial balance, the audit trail, the settings, the papers."""
    made = []
    for p in spec("pages"):
        s = out.of_list(b, a, p, None)
        if s.lines:
            made.append((f"Lists/{s.title.replace('/', '-')}.xlsx", out.file([s], "XLSX")))
    entries = out.Sheet("All entries", [b.book.org.get("name") or ""], [("Date", False), ("Number", False), ("Type", False), ("Account", False), ("Contact", False), ("Cost Centre", False), ("Debit", True), ("Credit", True), ("Text", False), ("Version", False)])
    for l in EntryLine.objects.filter(entry__book=b.book).select_related("entry").order_by("entry__date", "entry_id", "id"):
        entries.lines.append(out.Line([l.entry.date, l.entry.number, l.entry.type, b.account_of[l.account_id].name, b.party_of[l.party_id].name if l.party_id else "", l.cost_centre or "", l.debit or None, l.credit or None, l.entry.text or "", ("" if l.entry.live else "turned back, ") + str(l.entry.version)]))
    made.append(("All entries.xlsx", out.file([entries], "XLSX")))
    from .reports import sheet
    for key, title in (("tb", "Trial Balance"), ("pl", "Profit and Loss"), ("bs", "Balance Sheet")):
        made.append((f"{title}.xlsx", out.file([sheet(b, a, key, {"per": "Custom", "from": str(b.book.start), "to": str(b.today)})], "XLSX")))
    trail = out.Sheet("Activity Logs", [b.book.org.get("name") or ""], [(c, False) for c in ("Time", "Person", "What", "Number", "Text", "Reason", "Old", "New")])
    for e in BookEvent.objects.filter(book=b.book).order_by("id"):
        trail.lines.append(out.Line([f"{timezone.localtime(e.at):%d-%m-%Y %H:%M:%S}", e.who, e.action, e.number, e.text, e.why, json.dumps(e.old, ensure_ascii=False, default=str)[:30000] if e.old else "", json.dumps(e.new, ensure_ascii=False, default=str)[:30000] if e.new else ""]))
    made.append(("Activity Logs.xlsx", out.file([trail], "XLSX")))
    keep = {"org": {k: v for k, v in b.book.org.items() if k not in ("logo", "signpic")}, "settings": b.book.settings, "start": str(b.book.start)}
    made.append(("Settings.json", json.dumps(keep, ensure_ascii=False, indent=1, default=str).encode("utf-8")))
    have = set()
    for p in Paper.objects.filter(book=b.book).exclude(file=""):
        n = f"Attachments/{p.name}"
        while n in have:
            n = n.replace("Attachments/", f"Attachments/{p.key}-", 1)
        have.add(n)
        try:
            with p.file.open("rb") as f:
                made.append((n, f.read()))
        except OSError:
            made.append((n + ".missing.txt", b"This file is not on the server any more."))
    return made


def _make(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    _partner(a)
    if v is None:
        return win("Make a backup", "Make a backup", [field("p", "Password", "secret", must=True, help="At least 10 signs. Write it down: it is not kept anywhere."), field("q", "The password again", "secret", must=True)], "Make a backup")
    if v.get("p") != v.get("q"):
        stop("The two passwords are not the same", "q")
    if len(v.get("p") or "") < 10:
        stop("The password needs at least 10 signs", "p")
    data = zipped.make(contents(b, a), v["p"])
    now = timezone.localtime()
    path = default_storage.save(f"accounting/backup/{secrets.token_hex(16)}.zip", ContentFile(data))
    end = now + dt.timedelta(hours=HOURS)
    n = Simple.objects.filter(book=b.book, page="backups").count() + 1
    Simple.objects.create(book=b.book, page="backups", key=f"bk{n}", name=f"Backup {date(now.date())}", data={"path": path, "at": f"{now:%d-%m-%Y %H:%M}", "by": store.who(), "size": f"{len(data) / 1048576:.1f} MB", "until": f"{end:%d-%m-%Y %H:%M}", "end": end.isoformat()})
    store.log(b, "export", f"Backup of all books made, {len(data) / 1048576:.1f} MB", "settings", exception=False)
    return {"download": f"backup/bk{n}", "toast": "The backup is ready"}


def backup_file(b: Books, a: Access, key: str) -> tuple[bytes, str]:
    _partner(a)
    tidy()
    x = Simple.objects.filter(book=b.book, page="backups", key=key, status="Active").first()
    if x is None:
        raise BusinessRuleError("This link does not work any more. Make a new backup.", code="not_found", status_code=404)
    with default_storage.open(x.data["path"], "rb") as f:
        data = f.read()
    store.log(b, "export", f"{x.name} downloaded", "settings")
    return data, f"{b.book.org.get('short') or b.book.client.name} {x.name}.zip"


def _again(b: Books, a: Access, name: str, key: str, v, ok) -> dict:
    _partner(a)
    return {"download": f"backup/{key}", "toast": "The download was written down"}


PAGES = {"Import from Tally": _tally, "Import from Excel": _excel, "Export": _export, "Data Backup": _backup}
SAVES: dict = {}
TOP: dict = {}
DOES = {"Make a backup": _make, "Download the backup": _again}
__all__ = ["DOES", "PAGES", "SAVES", "TOP", "backup_file", "contents"]
