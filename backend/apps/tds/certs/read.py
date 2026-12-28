"""
A certificate as PDF: whose it is, which form and period, what it says about the tax, and how its challans were matched.

NO REAL CERTIFICATE HAS BEEN SEEN. It is read by the words and rows such a certificate is known to have. WHOSE it is comes only from the place
where the certificate names its payee: the row with PAN and TAN of the deductor and the PAN of the payee, or the words "PAN of the
Employee". Any other PAN in the file proves nothing, and a file that names two payees is nobody's. The name of the file is never used.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from django.utils.crypto import salted_hmac

from apps.imports.staging import Unreadable

from .. import bank, law, pdf
from .joining import signature

PAN, TAN = r"[A-Z]{5}\d{4}[A-Z]", r"[A-Z]{4}\d{5}[A-Z]"
PAYEES = r"(?:deductee|employee|collectee|payee|specified\s+senior\s+citizen)"
ROW = re.compile(rf"\b(?:{PAN}|PAN\s?NOT\s?\w+)[^\S\n]+({TAN})[^\S\n]+({PAN})\b")
NAMED = re.compile(rf"\bPAN\s*(?:no\.?|number)?\s*of\s*(?:the\s*)?{PAYEES}(?:\s*/\s*(?:the\s*)?{PAYEES})*[^\S\n]*[:\-]?[^\S\n]*(?-i:({PAN}))\b", re.I)
ANY_TAN = re.compile(rf"\b({TAN})\b")
NUMBER = re.compile(r"\bcertificate\s*(?:no\.?|number)\s*[:\-]?\s*([A-Z0-9]{5,12})\b", re.I)
DAY = r"(\d{1,2}[-/. ](?:\d{1,2}|[A-Za-z]{3,9})[-/. ]\d{4})"
PERIOD = re.compile(rf"\b{DAY}\s+(?:to\s+)?{DAY}\b")
MONEY = r"([\d,]+\.\d{2})"
GAP = r"[^\S\n]"  # a row ends with its line
OF_QUARTER = re.compile(rf"^{GAP}*Q{GAP}?[1-4]{GAP}+\S+{GAP}+(?:{MONEY}{GAP}+)?{MONEY}{GAP}+{MONEY}{GAP}*$", re.M)
OF_CHALLAN = re.compile(rf"^{GAP}*\d{{1,4}}{GAP}+{MONEY}{GAP}+(\S.*?){GAP}+([FUPO]){GAP}*\*?{GAP}*$", re.M)
PART = re.compile(r"^\W*part\s*[-:]?\s*([AB])\s*(?:\(annexure\))?\W*$|^\s*form\s*(?:no\.?\s*)?\S+\s*,\s*part\s*([AB])\b", re.I | re.M)
FINAL, UNMATCHED, PROVISIONAL, OVERBOOKED = "F", "U", "P", "O"
MATCHING = {FINAL: "Final", UNMATCHED: "Unmatched", PROVISIONAL: "Provisional", OVERBOOKED: "Overbooked"}
BAD = (UNMATCHED, OVERBOOKED)


@dataclass
class Certificate:
    name: str
    raw: bytes
    pan: str = ""                 # of the payee
    tans: set[str] = field(default_factory=set)
    form: str = ""
    since: object = None
    until: object = None
    parts: str = ""               # A, B, AB: of a salary
    matching: dict = field(default_factory=dict)
    facts: dict = field(default_factory=dict)
    why: str = ""                 # it cannot be told whose it is

    @property
    def signed(self) -> bool:
        return bool(self.facts.get("signed"))


def who(pan: str) -> str:
    """A PAN as a mark that can be compared but not read."""
    return salted_hmac("tds.certificate", pan).hexdigest()[:20] if pan else ""


def _money(text) -> Decimal:
    return Decimal(text.replace(",", ""))


def payee(text: str) -> tuple[str, str]:
    """(the PAN of the payee, why there is none)"""
    found = {m[2] for m in ROW.finditer(text)} | {m[1] for m in NAMED.finditer(text)}
    if len(found) == 1:
        return found.pop(), ""
    if found:
        return "", f"This file names {len(found)} payees. Each certificate has to be a PDF of its own."
    return "", "It does not say whose certificate this is: no PAN stands where a certificate names its payee."


def read(name: str, raw: bytes) -> Certificate:
    text = "\n".join(pdf.pages(name, raw))
    out = Certificate(name, raw, tans=set(ANY_TAN.findall(text)))
    out.pan, out.why = payee(text)
    numbers = sorted({f.certificate for f in law.forms() if f.certificate}, key=len, reverse=True)
    if m := re.search(rf"\bform\s*(?:no\.?|number)?\s*[:\-]?\s*({'|'.join(map(re.escape, numbers))})\b", text, re.I):
        out.form = m[1].upper()
    if m := PERIOD.search(text):
        out.since, out.until = bank._day(m[1]), bank._day(m[2])
    out.parts = "".join(sorted({(m[1] or m[2]).upper() for m in PART.finditer(text)}))
    sums = [(_money(m[2]), _money(m[3])) for m in OF_QUARTER.finditer(text)]
    lines = [(m[3], _money(m[1]), m[2]) for m in OF_CHALLAN.finditer(text)]
    for status, amount, _ in lines:
        if amount or status in BAD:
            out.matching[status] = out.matching.get(status, 0) + 1
    seal, number = signature(raw), NUMBER.search(text)
    out.facts = {"number": number[1].upper() if number and any(ch.isupper() or ch.isdigit() for ch in number[1]) else "", "who": who(out.pan), "parts": out.parts, "signed": seal == "whole", "seal": seal,
                 "tax": str(sum((a for a, _ in sums), Decimal(0))) if sums else None, "deposited": str(sum((b for _, b in sums), Decimal(0))) if sums else None,
                 "bad": [{"status": s, "amount": str(a), "text": " ".join(rest.split())} for s, a, rest in lines if s in BAD][:50], "since": out.since.isoformat() if out.since else None, "until": out.until.isoformat() if out.until else None}
    return out


def is_of(raw: bytes, pan: str, tan: str) -> str:
    """Asked again right before a file leaves: "" if this certificate is of this payee and this deductor, or else what is wrong."""
    try:
        got = read("the certificate", raw)
    except Unreadable as exc:
        return str(exc)
    if got.why:
        return got.why
    if not pan or got.pan != pan:
        return "The PAN in this file is not the PAN of the payee."
    return "" if got.tans == {tan} else "The TAN in this file is not the TAN of the deductor."
