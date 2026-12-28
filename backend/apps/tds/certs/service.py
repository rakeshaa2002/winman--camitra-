"""
The certificates of one quarter, and for a salary of one year: who has to get one, how far each is, and taking in what TRACES gave.

WHO: every payee from whom tax was deducted in the return the department has, which is the last one that was filed and not rejected. For a
salary that is once a year, for all four quarters. They hang on the first return of the quarter, so a correction does not lose them.
HOW FAR: needed, requested, ready, downloaded, signed, sent. Requested and ready are the request at TRACES (filing/asked.py) and are read
from there; the rest is about a file that is here.
"""
from __future__ import annotations

import datetime as dt
import io
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.gst.entries import writable
from apps.gst.periods import start_of
from apps.gst.rules import rupees
from apps.imports.staging import PasswordNeeded, Unreadable
from apps.portal.models import OF_TDS

from .. import demo, fields, law, reports, returns
from ..filing import asked
from ..filing.service import as_filed, yearly
from ..models import FILED, REJECTED, SALARY, Deductee, TdsCertificate, TdsDeduction, TdsDueDate, TdsReturn
from ..rights import masked
from . import joining, read
from .partb import OwnPart

C = TdsCertificate
NO_PAN = "NO_PAN"
LABELS = {**dict(C.STATES), NO_PAN: "No PAN"}
HERE = (C.HERE, C.SIGNED, C.SENT)
ZERO = Decimal(0)
MOST_FILES, MOST_BYTES = 3000, 200 * 1024 * 1024
NEW, AGAIN, SAME, DOUBT, NOBODY, BAD = "new", "again", "same", "doubt", "nobody", "bad"


# ---------------------------------------------------------------- which returns

def standing(ret: TdsReturn) -> TdsReturn | None:
    """The return of this quarter as the department has it."""
    return ret.tan.returns.filter(purpose=ret.purpose, fy=ret.fy, quarter=ret.quarter, locked=True).exclude(status=REJECTED).order_by("-number").first()


def _counted(ret: TdsReturn) -> list[int]:
    """The returns whose deductions are on these certificates."""
    if ret.purpose != SALARY:
        return [ret.pk]
    last: dict[int, int] = {}
    for pk, quarter in ret.tan.returns.filter(purpose=SALARY, fy=ret.fy, locked=True).exclude(status=REJECTED).order_by("number").values_list("id", "quarter"):
        last[quarter] = pk
    return list(last.values())


def due(ret: TdsReturn) -> dt.date | None:
    return law.due(ret.firm_id, TdsDueDate.CERTIFICATE, ret.purpose, returns.period_of(ret.fy, ret.quarter), returns.government(ret.tan))


def form_of(ret: TdsReturn) -> str:
    return law.form_of_year(ret.purpose, ret.fy).certificate


def period(ret: TdsReturn) -> tuple[dt.date, dt.date]:
    p = returns.period_of(ret.fy, ret.quarter)
    return (start_of(ret.fy) if yearly(ret) else p.start), p.end


def cannot(ret: TdsReturn) -> str:
    """Why this return has no certificates (yet)."""
    if ret.purpose == SALARY and not yearly(ret):
        return "For a salary the certificate is given once a year. It is with the return of the last quarter."
    return "" if standing(ret) else "TRACES makes certificates only for a return that was filed and accepted."


# ---------------------------------------------------------------- the lines

@dataclass
class Line:
    person: Deductee
    tax: Decimal
    amount: Decimal
    cert: TdsCertificate | None = None
    state: str = C.WANTED
    notes: list[dict] = field(default_factory=list)

    def note(self, text: str, level: str = "warning"):
        self.notes.append({"level": level, "text": text})


class Quarter:
    """All certificates of one return, read once."""

    def __init__(self, ret: TdsReturn):
        self.ret, self.why = ret, cannot(ret)
        self.now = standing(ret) if not self.why else None
        self.home = returns.regular(ret) if self.now else None
        self.form, self.due = form_of(ret), due(ret)
        self.lines: list[Line] = []
        self._then: dict | None = None  # PAN -> payee, as it was filed
        if self.now:
            self._read()

    def filed_with(self, pan: str) -> str:
        """The payee who had this PAN on the day of filing, and has another one now."""
        if self._then is None:
            was = as_filed(self.now)
            self._then = {p["pan"]: int(p["id"]) for p in [*was["payees"].values(), *(s["payee"] for s in was.get("salaries") or [])]}
        return next((x.person.name for x in self.lines if x.person.pk == self._then.get(pan)), "")

    def _read(self):
        taxed = {r["deductee"]: r for r in TdsDeduction.objects.filter(ret__in=_counted(self.now), total__gt=0).order_by().values("deductee").annotate(tax=Sum("total"), amount=Sum("amount"))}
        held = {c.deductee_id: c for c in self.home.certificates.select_related("file", "part_b").defer("file__content", "part_b__content").prefetch_related("sendings__created_by")}
        self.asked = list(asked_for(self.ret))
        how, came = {p.status for p in self.asked}, any(c.file_id for c in held.values())
        without = C.ASKED if asked.WAITING in how else C.READY_THERE if asked.READY in how or asked.DONE in how and not came else C.WANTED
        self.came = came
        self.salary = yearly(self.now)
        self.own = OwnPart(self.now) if self.salary else None
        for p in Deductee.objects.filter(pk__in=taxed).order_by("name", "id"):
            c = held.get(p.pk)
            line = Line(p, taxed[p.pk]["tax"], taxed[p.pk]["amount"], c)
            line.state = c.state if c and (c.file_id or c.state == C.SENT) else NO_PAN if not fields.is_pan(p.pan) else without
            self._notes(line)
            self.lines.append(line)

    def _notes(self, line: Line):
        c, p = line.cert, line.person
        if line.state == NO_PAN:
            line.note("TRACES makes a certificate only for a valid PAN. Correct the PAN with a correction return.")
        elif line.state == C.WANTED and self.came:
            line.note("There was no certificate for this payee among those that came.")
        if c is None or not c.file_id:
            return
        f = c.facts
        for status in read.BAD:
            if n := c.matching.get(status):
                what = "the tax is not deposited, or the challan in the return is wrong" if status == read.UNMATCHED else "more is claimed from the challan than was paid with it"
                where = "; ".join(f"Rs {rupees(x['amount'])}, {x['text']}" for x in f.get("bad", []) if x["status"] == status)
                line.note(f"{n} {'challan is' if n == 1 else 'challans are'} {read.MATCHING[status].lower()} ({status}): {what}. {where}", "error")
        if f.get("who") and f["who"] != read.who(p.pan):
            line.note("The PAN of this payee was changed since. This certificate has the old one, so it is not sent. Ask TRACES for a new one.", "error")
        if f.get("tax") is not None and Decimal(f["tax"]) != line.tax:
            line.note(f"The certificate says Rs {rupees(f['tax'])} was {law.told(self.now.purpose, 'deducted')}, the return says Rs {rupees(line.tax)}.")
        if f.get("tax") is not None and f.get("deposited") is not None and Decimal(f["deposited"]) < Decimal(f["tax"]):
            line.note(f"Only Rs {rupees(f['deposited'])} of Rs {rupees(f['tax'])} is shown as deposited.")
        if f.get("seal") == "part":
            line.note("Something was added to this file after it was signed. It has to be signed again.", "error")
        if any(s.state == s.GOING for s in c.sendings.all()):
            line.note("A sending broke off, and it is not known whether the mail left. Look in the sent folder before it is sent again.")

    @property
    def late(self) -> bool:
        return bool(self.due and clock.today() > self.due)

    def find(self, payee_id: int) -> Line:
        line = next((x for x in self.lines if x.person.pk == payee_id), None)
        if line is None:
            raise BusinessRuleError("This payee gets no certificate for this return.", status_code=404)
        return line

    def picked(self, ids) -> list[Line]:
        """The lines with these payees; without any: all of them."""
        wanted = {int(i) for i in ids if str(i).isdecimal()} if ids else None
        return [x for x in self.lines if wanted is None or x.person.pk in wanted]


def asked_for(ret: TdsReturn):
    """The requests for certificates of this quarter, whichever return of it they were made from."""
    from apps.portal.models import PendingRequest
    return PendingRequest.objects.filter(tds_return__tan=ret.tan_id, tds_return__purpose=ret.purpose, tds_return__fy=ret.fy, tds_return__quarter=ret.quarter, source=asked.CERT).exclude(status=asked.CANCELLED).select_related("created_by")


def part_b_state(q: Quarter, line: Line) -> dict | None:
    """Of a salary: where its Part B stands. MADE: CA Mitra can make it, and it is a draft until it comes back signed."""
    if not q.salary:
        return None
    c = line.cert
    if c and c.file_id and c.facts.get("parts") == "AB":
        return {"state": "SIGNED" if c.facts.get("signed") else "DRAFT", "label": "Signed, in the same file" if c.facts.get("signed") else "Draft, in the same file", "why": ""}
    if c and c.part_b_id:
        signed = (c.facts.get("b") or {}).get("signed")
        return {"state": "SIGNED" if signed else "HERE", "label": "Signed" if signed else "From TRACES, not signed", "why": ""}
    why = q.own.why_not(line.person.pk)
    return {"state": "NONE" if why else "DRAFT", "label": "Missing" if why else "Draft", "why": why}


# ---------------------------------------------------------------- taking them in

@dataclass
class Found:
    name: str
    action: str
    why: str = ""
    line: Line | None = None
    cert: read.Certificate | None = None

    def as_json(self) -> dict:
        c = self.cert
        return {"name": hidden(self.name), "action": self.action, "why": self.why, "payee": self.line.person.pk if self.line else None, "payee_name": self.line.person.name if self.line else "", "pan": masked(c.pan) if c and c.pan else "",
                "number": c.facts["number"] if c and c.facts else "", "signed": bool(c and c.signed), "parts": c.parts if c else "", "matching": c.matching if c else {}, "tax": c.facts.get("tax") if c and c.facts else None}


def hidden(name: str) -> str:
    """TRACES names its files after the PAN."""
    return re.sub(read.PAN, lambda m: masked(m[0]), name.rsplit("/", 1)[-1])


def unpack(given: list[tuple[str, bytes]], passwords: list[str]) -> list[tuple[str, bytes | None, str]]:
    """(name, content, why there is none) of every PDF in what was chosen."""
    out: list[tuple[str, bytes | None, str]] = []
    room = MOST_BYTES
    for name, raw in given:
        if raw.startswith(b"%PDF"):
            out.append((name, raw, ""))
            continue
        if not raw.startswith(b"PK"):
            out.append((name, None, "This is not a PDF, and not a ZIP with PDFs in it."))
            continue
        try:
            archive = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            out.append((name, None, "This ZIP is damaged."))
            continue
        entries = [e for e in archive.infolist() if not e.is_dir() and not e.filename.startswith("__MACOSX")]
        if len(out) + len(entries) > MOST_FILES:
            raise BusinessRuleError(f"More than {MOST_FILES} files at once. Take them in in parts.")
        papers = [e for e in entries if e.filename.lower().endswith(".pdf")]
        if not papers:
            out.append((name, None, "This is the locked file of TRACES, with the data and no PDFs in it. Make the PDFs from it with the PDF tool that TRACES gives, and bring those." if entries else "This ZIP is empty."))
            continue
        for e in papers:
            room -= e.file_size
            if room < 0:
                raise BusinessRuleError(f"Together these files are larger than {MOST_BYTES // 1024 // 1024} MB. Take them in in parts.")
            out.append((e.filename, *_inside(archive, e, passwords)))
    if len(out) > MOST_FILES:
        raise BusinessRuleError(f"More than {MOST_FILES} files at once. Take them in in parts.")
    return out


def _inside(archive, entry, passwords) -> tuple[bytes | None, str]:
    for word in ["", *passwords]:
        try:
            return archive.read(entry, pwd=word.encode() or None), ""
        except NotImplementedError:
            return None, "This ZIP uses an encryption that cannot be opened here. Unpack it, and bring the PDFs."
        except (RuntimeError, zipfile.BadZipFile, zipfile.zlib.error):
            continue
    raise PasswordNeeded()


def look(q: Quarter, given: list[tuple[str, bytes]], password: str = "") -> list[Found]:
    """What each file is and whose, and what would happen to it. Nothing is saved."""
    if q.why:
        raise BusinessRuleError(q.why, code="no_certificates", status_code=409)
    tan = q.ret.tan.tan
    codes = [w for w in (password.strip(), *(f"{tan}_{p.reference}" for p in q.asked if p.reference), tan) if w]
    by_pan = {x.person.pan: x for x in q.lines if fields.is_pan(x.person.pan)}
    out, seen = [], {}
    for name, raw, why in unpack(given, codes):
        if raw is None:
            out.append(Found(name, BAD, why))
            continue
        try:
            cert = read.read(hidden(name), raw)
        except Unreadable as exc:
            out.append(Found(name, BAD, str(exc)))
            continue
        found = _placed(q, name, cert, by_pan)
        if found.line and found.action in (NEW, AGAIN):
            key = (found.line.person.pk, "B" if cert.parts == "B" else "A")
            if key in seen:
                found.action, found.why = DOUBT, f"A second certificate of {found.line.person.name} in the same upload. The one before it is taken; choose this one if it is the right one."
            seen[key] = found
        out.append(found)
    return out


def _placed(q: Quarter, name: str, cert: read.Certificate, by_pan: dict) -> Found:
    out = lambda action, why="", line=None: Found(name, action, why, line, cert)
    if cert.why:
        return out(BAD, cert.why)
    if cert.tans != {q.ret.tan.tan}:
        return out(BAD, f"No TAN was found in it, so it is not sure who {law.told(q.ret.purpose, 'deducted')} the tax." if not cert.tans else "It is of another TAN." if q.ret.tan.tan not in cert.tans else "It names more than one TAN.")
    line = by_pan.get(cert.pan)
    if line is None:
        if was := q.filed_with(cert.pan):
            return out(NOBODY, f"{was} was filed with this PAN and has another one now. It is not taken for that payee: get the certificate again from TRACES when the correction is processed.")
        known = Deductee.objects.filter(client=q.ret.tan.client_id, pan=cert.pan).first()
        return out(NOBODY, f"No tax was {law.told(q.ret.purpose, 'deducted')} from {known.name} in this {'year' if q.salary else 'quarter'}." if known else f"No payee of this return has the PAN {masked(cert.pan)}.")
    if cert.form and cert.form != q.form.upper():
        return out(BAD, f"This is Form {cert.form}, not {q.form}.", line)
    since, until = period(q.now)
    if cert.since and cert.until and not (since <= cert.since and cert.until <= until):
        return out(BAD, f"It is for {cert.since:%d-%m-%Y} to {cert.until:%d-%m-%Y}, not for this {'year' if q.salary else 'quarter'}.", line)
    if q.salary and not cert.parts:
        return out(BAD, "It does not say whether it is Part A or Part B.", line)
    here = line.cert
    own, now = ("part_b", (here.facts.get("b") or {}) if here else {}) if cert.parts == "B" else ("file", here.facts if here else {})
    held = getattr(here, own, None) if here else None
    if held and held.size == len(cert.raw) and bytes(held.content) == cert.raw:
        return out(SAME, "This file is here already.", line)
    if not cert.form or not cert.since:
        return out(DOUBT, f"The {'form' if not cert.form else 'period'} cannot be read in it.", line)
    if cert.facts["seal"] == "part":
        return out(DOUBT, "Something was added to it after it was signed.", line)
    if held and now.get("signed") and not cert.signed:
        return out(DOUBT, "The one that is here is signed. This one is not.", line)
    if held and cert.parts != "B" and now.get("number") and cert.facts["number"] and now["number"] != cert.facts["number"]:
        return out(DOUBT if cert.signed else AGAIN, f"It has another number than the one here: {cert.facts['number']}, not {now['number']}.", line)
    return out(AGAIN if held else NEW, "", line)


@transaction.atomic
def take(q: Quarter, given: list[tuple[str, bytes]], password: str = "", doubts: bool = False) -> list[Found]:
    """Files each certificate to its payee. doubts: the user has looked at the doubtful ones and wants them too."""
    found = look(q, given, password)
    for f in found:
        if f.action in (NEW, AGAIN) or (f.action == DOUBT and doubts):
            keep(q, f.line, f.cert)
    if any(f.action in (NEW, AGAIN, SAME, DOUBT) for f in found):
        for p in q.asked:
            if p.status in (asked.WAITING, asked.READY):
                asked.change(p, {"status": asked.DONE})
    audit_event(q.ret, "certificates", f"{sum(1 for f in found if f.action in (NEW, AGAIN))} certificates taken in")
    return found


def called(q: Quarter, person: Deductee, what: str = "") -> str:
    """The name of a file. It has no PAN in it."""
    when = q.ret.fy if q.salary else f"Q{q.ret.quarter} {q.ret.fy}"
    return demo.called(writable(f"Form {q.form}{', ' + what if what else ''} {when} {person.name}").replace("/", "-").replace("\\", "-")[:140].strip() + ".pdf", q.ret.tan.demo)


def keep(q: Quarter, line: Line, cert: read.Certificate) -> TdsCertificate:
    c = line.cert or C(ret=q.home, deductee=line.person, form=q.form)
    alone = cert.parts == "B"
    kept = reports.keep_file(q.ret.tan, "CERTIFICATE", called(q, line.person, "Part B" if alone else ""), cert.raw, q.home, made_here=False, note=f"{'Signed' if cert.signed else 'Not signed'}, {cert.facts['number'] or 'no number'}")
    if alone:
        c.part_b, c.facts = kept, {**c.facts, "b": {"signed": cert.signed, "seal": cert.facts["seal"], "who": cert.facts["who"]}}
    else:
        b = {} if cert.parts == "AB" else {k: v for k, v in c.facts.items() if k == "b"}
        c.file, c.matching, c.facts = kept, cert.matching, {**cert.facts, **b}
        if cert.parts == "AB":
            c.part_b = None
    c.state = state_of(q.salary, c)
    c.sent_to, c.sent_on = "", None
    c.save()
    line.cert, line.state = c, c.state if c.file_id else line.state
    return c


def complete(salary: bool, c: TdsCertificate) -> bool:
    """Everything the payee has to get is here and signed."""
    if not c.file_id or not c.facts.get("signed"):
        return False
    return not salary or c.facts.get("parts") == "AB" or bool(c.part_b_id and (c.facts.get("b") or {}).get("signed"))


def state_of(salary: bool, c: TdsCertificate) -> str:
    return C.SIGNED if complete(salary, c) else C.HERE if c.file_id else C.WANTED


@transaction.atomic
def remove(q: Quarter, payee_id: int):
    """A certificate that was filed wrongly. The file stays among the files of the return."""
    c = q.find(payee_id).cert
    if c is None or not (c.file_id or c.part_b_id):
        raise BusinessRuleError("There is no certificate here.", status_code=404)
    if c.state == C.SENT:
        raise BusinessRuleError("This certificate was sent. What was sent stays on record.", status_code=409)
    c.file = c.part_b = None
    c.facts, c.matching, c.state = {}, {}, C.WANTED
    c.save()


# ---------------------------------------------------------------- what goes to be signed

def parts(q: Quarter, line: Line) -> tuple[list[tuple[str, bytes]], str]:
    """([(name, content)], why there is nothing to sign). A Part A that is signed already is left alone: putting pages to it would break its signature."""
    c = line.cert
    if c is None or not c.file_id:
        return [], "There is no certificate from TRACES yet."
    if complete(q.salary, c):
        return [], "It is signed already."
    raw, person = bytes(c.file.content), line.person
    if not q.salary or c.facts.get("parts") == "AB":
        return [(called(q, person), raw)], ""
    if c.part_b_id and (c.facts.get("b") or {}).get("signed"):
        return [(called(q, person, "Part A"), raw)], ""
    if c.part_b_id:
        second = bytes(c.part_b.content)
    elif why := q.own.why_not(person.pk):
        return [], why
    else:
        second = q.own.made(person.pk, line.tax, draft=False)
    if c.facts.get("seal"):
        return [(called(q, person, "Part B"), second)], ""
    return [(called(q, person), joining.join(raw, second))], ""


def to_sign(q: Quarter, ids) -> tuple[bytes, int, list[str]]:
    """(a ZIP with what is still to be signed, how many, who is left out and why)"""
    held, left, n, used = io.BytesIO(), [], 0, defaultdict(int)
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as z:
        for line in q.picked(ids):
            files, why = parts(q, line)
            if why:
                left.append(f"{line.person.name}: {why}")
                continue
            n += 1
            for name, raw in files:
                used[name.lower()] += 1
                stem = name.removesuffix(".pdf")
                z.writestr(f"{stem} ({used[name.lower()]}).pdf" if used[name.lower()] > 1 else name, raw)
        if left:
            z.writestr("Left out.txt", "\r\n".join(left))
    if not n:
        raise BusinessRuleError("There is nothing to sign. " + " ".join(left[:3]), code="nothing", status_code=409)
    return held.getvalue(), n, left


# ---------------------------------------------------------------- the page

def page(q: Quarter) -> dict:
    ret = q.ret
    out = {"id": ret.pk, "form": q.form, "why": q.why, "due": q.due, "late": q.late, "salary": yearly(ret), "links": law.links(ret.law), "states": [{"value": k, "label": v} for k, v in C.STATES]}
    if q.why:
        return {**out, "lines": [], "counts": {}, "requests": [], "can_ask_for": [], "filed_on": None, "needed": 0, "overdue": 0, "not_processed": False, "correction": ""}
    count: dict[str, int] = defaultdict(int)
    lines = []
    for x in q.lines:
        count[x.state] += 1
        c = x.cert
        lines.append({"id": x.person.pk, "name": x.person.name, "pan": masked(x.person.pan), "tax": x.tax, "amount": x.amount, "state": x.state, "label": LABELS[x.state], "notes": x.notes, "email": x.person.email,
                      "file": c.file_id if c else None, "part_b_file": c.part_b_id if c else None, "part_b": part_b_state(q, x), "number": c.facts.get("number", "") if c else "", "signed": bool(c and c.facts.get("signed")),
                      "matching": c.matching if c else {}, "came_on": c.file.created_at if c and c.file_id else None, "sent_to": c.sent_to if c else "", "sent_on": c.sent_on if c else None,
                      "sendings": [{"to": s.to, "on": s.on, "at": s.created_at, "by": str(s.created_by or ""), "state": s.state, "label": s.get_state_display(), "way": s.get_way_display(), "error": s.error} for s in c.sendings.all()] if c else []})
    needed = len(q.lines) - count[NO_PAN]
    return {**out, "lines": lines, "counts": dict(count), "needed": needed, "overdue": needed - count[C.SENT] if q.late else 0, "requests": [asked.as_json(p) for p in q.asked],
            "can_ask_for": [{"value": k, "label": v} for k, v in OF_TDS if k == asked.CERT], "filed_on": q.now.filed_on, "not_processed": q.now.status in (FILED, "ACCEPTED"), "correction": returns.called(q.now) if q.now.pk != q.home.pk else ""}
