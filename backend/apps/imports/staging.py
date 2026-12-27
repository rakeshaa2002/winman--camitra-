"""
The one road from a document to a return, for every importer:

    read -> stage -> the preparer reviews -> commit -> exception report

An importer (form16.py, form26as.py, ais.py, and those of apps/gst/intake) knows how to read its document and where its figures belong. Everything
else is here and the same for all: opening the file and its password, finding the client, the review, the checks before
a commit, and the report of what did not go in. A file that cannot be read stops at the first step; nothing it holds
can reach the working return. Which figures an import may write at all is decided in authority.py.
"""
from __future__ import annotations

import datetime as dt
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal

from django.core.files.base import ContentFile
from django.db import transaction

from apps.computation import services as comp_services
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, audit_event
from apps.core.services import document_passwords
from apps.core.validators import is_valid_pan, is_valid_tan

from .models import StagedImport, StagedItem
from .parser import PasswordNeeded, open_pdf

MAX_BYTES = 10 * 1024 * 1024
CLOSED = ("posted", "discarded", "undone")

# Why a figure of the document did not go into the return
REASONS = {
    "BIFURCATION_MISSING": "The total is on the document, its parts are not",
    "SOURCE_AMBIGUOUS": "The document does not say which of two places it belongs to",
    "ENGINE_OWNED": "The software works this out itself",
    "SHAPE_MISMATCH": "The document's table does not fit the table in the return",
}


class Unreadable(Exception):
    """The file is not what it should be. The message is shown to the preparer."""


def left_out(name: str, reason: str, todo: str, figure="") -> dict:
    if reason not in REASONS:
        raise ValueError(reason)
    return {"field": name, "figure": "" if figure in (None, "") else str(figure), "reason": reason, "todo": todo}


@dataclass
class Reading:
    """What an importer found in a file."""
    items: list[dict] = field(default_factory=list)  # the fields of StagedItem
    status: str = "parsed"
    error: str = ""
    pan: str = ""
    ay: str = ""
    as_of: dt.date | None = None
    facts: dict = field(default_factory=dict)  # further fields of StagedImport


class Importer:
    kind = ""
    document_type = ""
    ticked = False  # every item has to be ticked (or dropped) before the commit
    bulk = False  # thousands of items: they are entered together
    undo = "Delete the imported row on the sheet instead."

    def open(self, imp: StagedImport, raw: bytes, candidates: list[str], password: str) -> "Opened":
        return open_file(raw, candidates, password)

    def read(self, imp: StagedImport, opened: "Opened") -> Reading:
        raise NotImplementedError

    def match(self, imp: StagedImport):
        """Whose document this is, once it could be read."""
        match_client(imp)

    def before_commit(self, imp: StagedImport):
        if imp.client is None:
            raise BusinessRuleError("Match the document to a client first.")
        if not imp.ay:
            raise BusinessRuleError("Assessment year not known: fill it in first.")
        if why := self.refusal(imp.client, imp.ay):
            raise BusinessRuleError(why, code="wrong_form")

    def for_what(self, imp: StagedImport) -> str:
        return f"AY {imp.ay}"

    def refusal(self, client: Client, ay: str) -> str:
        """Why this document cannot be used for the client's return of that year, or ""."""
        return ""

    def notice(self, imp: StagedImport) -> str:
        """What to know before going through the items."""
        return ""

    def corrected(self, imp: StagedImport, item: StagedItem):
        """A person changed the value of an item."""

    def commit(self, imp: StagedImport, items: list[StagedItem], user, options: dict) -> list[dict]:
        """Writes the items the preparer kept and returns the exception report. Runs inside a transaction."""
        raise NotImplementedError


IMPORTERS: dict[str, Importer] = {}


def register(cls):
    IMPORTERS[cls.kind] = cls()
    return cls


# ---------------------------------------------------------------- opening a file

@dataclass
class Opened:
    raw: bytes
    format: str  # pdf | text
    text: str = ""
    password: str = ""
    how: str = "none"  # none | auto | manual


def passwords_for(firm, name: str, client: Client | None) -> list[str]:
    """Every pattern the department and TRACES use, from the chosen client or a client whose PAN is in the file name."""
    clients = [client] if client else []
    for pan in set(re.findall(r"(?<![A-Z0-9])([A-Z]{5}[0-9]{4}[A-Z])(?![A-Z0-9])", name.upper())):
        clients += list(Client.objects.filter(firm=firm, pan=pan))
    return list(dict.fromkeys(p for c in clients if c.date_of_birth for p in document_passwords(c)))


def open_file(raw: bytes, candidates: list[str], manual: str = "") -> Opened:
    passwords = ([manual] if manual else []) + candidates
    how = lambda pw: "none" if not pw else "manual" if pw == manual else "auto"
    if not raw.strip():
        raise Unreadable("The file is empty.")
    if raw.startswith(b"%PDF"):
        pdf, _, pw = open_pdf(raw, passwords)
        with pdf:
            text = "\n".join((p.extract_text() or "") for p in pdf.pages[:2])
        return Opened(raw, "pdf", text, pw, how(pw))
    if raw.startswith(b"PK"):
        return _open_zip(raw, passwords, how)
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(encoding)
        except UnicodeError:
            continue
        if "\x00" not in text:
            return Opened(raw, "text", text)
    raise Unreadable("This is not a PDF, a text file or a zip.")


def _open_zip(raw: bytes, passwords: list[str], how) -> Opened:
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        entries = [i for i in archive.infolist() if not i.is_dir()]
    except zipfile.BadZipFile as exc:
        raise Unreadable("The zip file is damaged.") from exc
    if len(entries) != 1:
        raise Unreadable(f"The zip holds {len(entries)} files. Unzip it and upload the one you need.")
    if entries[0].file_size > MAX_BYTES * 4:
        raise Unreadable("The file inside the zip is too large.")
    for pw in ["", *passwords]:
        try:
            inner = archive.read(entries[0], pwd=pw.encode() or None)
        except NotImplementedError as exc:  # AES: outside what the standard library opens
            raise Unreadable("This zip uses an encryption that cannot be opened here. Unzip it and upload the text file.") from exc
        except (RuntimeError, zipfile.BadZipFile, zipfile.zlib.error):  # wrong password
            continue
        if inner.startswith(b"PK"):
            raise Unreadable("There is another zip inside this zip. Unzip it and upload the file itself.")
        opened = open_file(inner, passwords)
        return Opened(opened.raw, opened.format, opened.text, pw or opened.password, how(pw) if pw else opened.how)
    raise PasswordNeeded()


def kind_of(opened: Opened) -> str:
    """Which document this is, from its own words."""
    head = opened.text[:6000]
    at = {k: m.start() for k, pattern in (("AIS", r"annual information statement"), ("TIS", r"taxpayer information summary"),
                                          ("26AS", r"form\s*(no\.?\s*)?26\s*AS|annual tax statement"), ("FORM16", r"form\s*no\.?\s*16\b"))
          if (m := re.search(pattern, head, re.I))}
    if at:
        return min(at, key=at.get)
    if opened.format == "pdf":
        return "FORM16"
    return "26AS" if "^" in head and "{" not in head[:5] else "AIS"


# ---------------------------------------------------------------- stage

def upload(firm, files, client: Client | None = None, ay: str = "", password: str = "", kind: str = "", text: str = "") -> list[StagedImport]:
    if text.strip():
        files = [*files, ContentFile(text.encode(), name=f"pasted-{kind or 'text'}.txt")]
    if not files:
        raise BusinessRuleError("Choose a file.")
    if client is not None and client.firm_id != firm.id:
        raise BusinessRuleError("Client not found.", status_code=404)
    if kind and kind not in IMPORTERS:
        raise BusinessRuleError(f"Unknown document '{kind}'.")
    if kind and client and ay and (why := IMPORTERS[kind].refusal(client, ay)):
        raise BusinessRuleError(why, code="wrong_form")
    batch = uuid.uuid4().hex[:12] if len(files) > 1 else ""
    out = []
    for f in files:
        if f.size > MAX_BYTES:
            raise BusinessRuleError(f"{f.name}: larger than 10 MB.")
        raw = f.read()
        if kind == "FORM16" and not raw.startswith(b"%PDF"):
            raise BusinessRuleError(f"{f.name}: not a PDF file.")
        with transaction.atomic():
            imp = StagedImport(firm=firm, kind=kind, original_name=f.name[:255], batch=batch, client=client, ay=ay or "")
            imp.file.save(re.sub(r"[^A-Za-z0-9._-]", "_", f.name)[-120:], ContentFile(raw), save=False)
            imp.save()
            process(imp, raw, password)
            _tell_waiting(imp)
        out.append(imp)
    return out


def _tell_waiting(imp: StagedImport):
    from apps.portal.services import arrived  # late import: the portal uses this layer
    arrived(imp)


def _stored(imp: StagedImport) -> bytes:
    with imp.file.open("rb") as fh:
        return fh.read()


def _refuse_closed(imp: StagedImport):
    if imp.status in CLOSED:
        raise BusinessRuleError({"posted": "Already committed.", "undone": "This import was taken back. Upload the file again."}.get(imp.status, "This import was discarded."))


def _only_documents(imp: StagedImport):
    if imp.kind == "ROLLOVER":
        raise BusinessRuleError("This list belongs to one client and year. Start it again from the return it should come from.")


@transaction.atomic
def process(imp: StagedImport, raw: bytes | None = None, manual_password: str = "") -> StagedImport:
    """Opens and reads the file. Whatever goes wrong ends in a status with a sentence, never in a half-read return."""
    _refuse_closed(imp)
    raw = raw if raw is not None else _stored(imp) if imp.file else b""
    candidates = passwords_for(imp.firm, imp.original_name, imp.client)
    imp.items.all().delete()
    try:
        opened = IMPORTERS[imp.kind].open(imp, raw, candidates, manual_password) if imp.kind in IMPORTERS else open_file(raw, candidates, manual_password)
        kind = imp.kind or kind_of(opened)
        found = kind_of(opened)
        if found != kind and opened.format == "pdf" and found != "FORM16":
            raise Unreadable(f"This is {'an' if found == 'AIS' else 'a'} {dict(StagedImport._meta.get_field('kind').choices)[found]}, not the document asked for. Upload it on its own.")
        imp.kind = kind
        reading = IMPORTERS[kind].read(imp, opened)
    except PasswordNeeded:
        imp.status = "needs_password"
        imp.error = ("The file is password-protected, and the passwords made from the client's PAN and date of birth did not open it." if candidates or manual_password
                     else "The file is password-protected. Choose the client (for PAN and date of birth) or type the password.")
        imp.save()
        return imp
    except Unreadable as exc:
        imp.status, imp.error = "failed", str(exc)[:500]
        imp.save()
        return imp
    except Exception as exc:  # damaged / unsupported file
        imp.status, imp.error = "failed", f"Could not read the file: {exc}"[:500]
        imp.save()
        return imp
    imp.password_used, imp.status, imp.error, imp.as_of = opened.how, reading.status, reading.error, reading.as_of
    imp.employee_pan = reading.pan or ""
    if re.fullmatch(r"20\d\d-\d\d", reading.ay or ""):
        imp.ay = reading.ay
    for name, value in reading.facts.items():
        setattr(imp, name, value)
    if IMPORTERS[kind].bulk:
        StagedItem.objects.bulk_create([StagedItem(staged=imp, sort_order=i, **item) for i, item in enumerate(reading.items)], batch_size=500)
    else:
        for i, item in enumerate(reading.items):
            StagedItem.objects.create(staged=imp, sort_order=i, **item)
    if imp.status == "parsed":
        IMPORTERS[kind].match(imp)
    imp.save()
    return imp


def match_client(imp: StagedImport):
    """Whose document this is. A document about somebody else never goes into the chosen client's return."""
    pan = imp.employee_pan
    if imp.client_id is None and pan:
        imp.client = Client.objects.filter(firm=imp.firm, pan=pan).first()
        if imp.client is None:
            imp.status, imp.error = "unmatched", f"No client with PAN {pan}. Add the client, or correct the PAN field."
            return
    if imp.client_id is None:
        imp.status, imp.error = "unmatched", "The document does not show a PAN. Choose the client."
        return
    if pan and imp.client.pan != pan:
        imp.status, imp.error = "unmatched", f"The document is for PAN {pan}, but the chosen client's PAN is {imp.client.pan}."
        return
    why = IMPORTERS[imp.kind].refusal(imp.client, imp.ay) if imp.ay else ""
    imp.status, imp.error = ("refused", why) if why else ("parsed", "")


@transaction.atomic
def retry_password(imp: StagedImport, password: str) -> StagedImport:
    if imp.status != "needs_password":
        raise BusinessRuleError("This import is not waiting for a password.")
    if not password:
        raise BusinessRuleError("Type the password.")
    imp = process(imp, None, password)
    if imp.status == "needs_password":
        imp.error = "That password did not open the file."
        imp.save()
    return imp


# ---------------------------------------------------------------- review

def clean_value(item: StagedItem, value) -> str:
    v = "" if value is None else str(value).strip()
    if v == "":
        return ""
    if item.kind in ("amount", "row"):
        return format(comp_services.parse_amount(v), "f")
    if item.kind == "pan":
        v = v.upper()
        if not is_valid_pan(v):
            raise BusinessRuleError("PAN must be 5 letters, 4 digits, 1 letter.")
    elif item.kind == "tan":
        v = v.upper()
        if not is_valid_tan(v):
            raise BusinessRuleError("TAN must be 4 letters, 5 digits, 1 letter.")
    elif item.kind == "date":
        try:
            dt.date.fromisoformat(v)
        except ValueError as exc:
            raise BusinessRuleError("Dates are YYYY-MM-DD.") from exc
    elif item.kind == "regime" and item.staged.kind == "ROLLOVER":
        comp_services.check_regime(item.staged.source_return.ay, item.staged.client.assessee_status, v)
    elif item.kind == "regime" and v not in ("old", "new"):
        raise BusinessRuleError("Regime is 'old' or 'new'.")
    elif item.kind == "yesno" and v not in ("Yes", "No"):
        raise BusinessRuleError("Answer Yes or No.")
    elif item.kind == "facts":
        raise BusinessRuleError("This line is taken over as it is, or left out. Change it in the new return.")
    return v[:300]


@transaction.atomic
def update_items(imp: StagedImport, changes: list[dict]) -> StagedImport:
    """changes: [{key, value?, accepted?, dropped?, enter?}]. Typing a value counts as having checked it."""
    _refuse_closed(imp)
    by_key = {f.key: f for f in imp.items.all()}
    for ch in changes:
        f = by_key.get(ch.get("key"))
        if f is None:
            raise BusinessRuleError(f"Unknown field '{ch.get('key')}'.")
        if "value" in ch and f.kind != "json":
            new = clean_value(f, ch["value"])
            if new != f.value:
                f.value, f.corrected, f.accepted = new, True, True
                if f.kind == "row":
                    f.data = {**f.data, "amount": new or "0", "details": []}  # the parts no longer add up to it
        for flag in ("accepted", "dropped", "enter"):
            if flag in ch:
                setattr(f, flag, bool(ch[flag]))
        f.save()
        IMPORTERS[imp.kind].corrected(imp, f)
        imp.save()
    return imp


@transaction.atomic
def set_client(imp: StagedImport, client: Client) -> StagedImport:
    _refuse_closed(imp)
    _only_documents(imp)
    if client.firm_id != imp.firm_id:
        raise BusinessRuleError("Client not found.", status_code=404)
    if imp.employee_pan and imp.employee_pan != client.pan:
        raise BusinessRuleError(f"The document is for PAN {imp.employee_pan}; {client.name} is {client.pan}. Correct the PAN field if it was misread.")
    imp.client = client
    if imp.status in ("needs_password", "failed"):
        return process(imp)
    if imp.status in ("unmatched", "refused"):
        match_client(imp)
    imp.save()
    _tell_waiting(imp)
    return imp


@transaction.atomic
def set_details(imp: StagedImport, ay: str = "", as_of: str = "") -> StagedImport:
    """What the document did not say clearly: its assessment year, or the day it was downloaded."""
    _refuse_closed(imp)
    _only_documents(imp)
    if ay:
        imp.ay = ay
        if imp.status in ("parsed", "refused"):
            match_client(imp)
    if as_of:
        imp.as_of = comp_services.parse_date(as_of, "The date")
    imp.save()
    return imp


@transaction.atomic
def discard(imp: StagedImport) -> StagedImport:
    if imp.status == "posted":
        raise BusinessRuleError(f"Already committed. {IMPORTERS[imp.kind].undo}")
    imp.status = "discarded"
    imp.save()
    return imp


# ---------------------------------------------------------------- commit

def open_return(imp: StagedImport, user, filing_regime: str | None = None):
    """The client's working return of the year, started if there is none. A closed one is never written to."""
    comp = comp_services.current_return(imp.client, imp.ay) or comp_services.create_computation(imp.firm, imp.client, imp.ay, filing_regime, user)
    if comp.status == "filed":
        raise BusinessRuleError(f"The AY {comp.ay} return is filed. Create a revised return first; the figures then go into it.", code="locked")
    if comp.is_locked:
        raise BusinessRuleError(f"The AY {comp.ay} computation is {comp.status}; move it back to draft first.", code="locked")
    return comp


def file_document(imp: StagedImport):
    """The uploaded file as a document of the client, so that a figure on the sheet can point at it."""
    from apps.documents.services import upload_document
    doc = upload_document(imp.firm, imp.client, imp.ay, IMPORTERS[imp.kind].document_type, ContentFile(_stored(imp), name=imp.original_name), source="import")
    imp.document = doc
    return doc


@transaction.atomic
def commit(imp: StagedImport, user, options: dict | None = None) -> StagedImport:
    importer = IMPORTERS.get(imp.kind)
    if imp.status not in ("parsed", "refused"):
        raise BusinessRuleError({"posted": "Already committed.", "discarded": "This import was discarded."}.get(
            imp.status, f"Cannot commit: {imp.get_status_display().lower()}."))
    importer.before_commit(imp)
    items = list(imp.items.all())
    if importer.ticked:
        pending = [f.label for f in items if not f.accepted and not f.dropped]
        if pending:
            raise BusinessRuleError(f"{len(pending)} field(s) not yet checked: " + "; ".join(pending[:5]) + ("..." if len(pending) > 5 else ""),
                                    code="unreviewed", details={"fields": pending})
    imp.exceptions = importer.commit(imp, [i for i in items if not i.dropped], user, options or {})
    imp.status, imp.error = "posted", ""
    imp.save()
    dropped = sum(i.dropped for i in items)
    audit_event(imp, "post", note=f"{imp.get_kind_display()} committed for {importer.for_what(imp)}: {len(items) - dropped} kept, {dropped} dropped, "
                                  f"{len(imp.exceptions)} not imported")
    return imp


def amount_of(v) -> Decimal:
    return Decimal(str(v)) if v not in (None, "") else Decimal(0)


def current_data(comp, row) -> dict:
    """The form behind a row as a person would see it on opening it: the saved details, or the typed figure as one line."""
    return comp_services.schedule_payload(comp, row)["data"]
