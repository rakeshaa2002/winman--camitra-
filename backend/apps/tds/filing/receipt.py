"""
The acknowledgement of a filed return, as PDF from the portal.

NO REAL RECEIPT HAS BEEN SEEN. It is read by the words in front of each value, in the ways they are known to be written, and a person confirms
what was found. What is not found stays blank and is typed.
"""
from __future__ import annotations

import re

from apps.imports.staging import Unreadable

from .. import bank, law, pdf
from ..models import CORRECTION, REGULAR

GAP = r"[^\d\n]{0,60}?"
TOKEN = re.compile(rf"(?:token|\bprn\b|\brrr\b|provisional\s+receipt|return\s+receipt|receipt\s+reference)(?:[^\n]{{0,60}}?|\s*\n\s*)\b(\d{{15}})\b", re.I)
ACK = re.compile(r"(?:acknowledge?ment|\back\b\.?)\s*(?:receipt\s*)?(?:no|number|num)\b\.?\s*(?:\([^)\n]*\))?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{5,38})\b", re.I)
DATE = r"(\d{1,2}[-/. ](?:\d{1,2}|[a-z]{3,9})[-/. ]\d{4})"
FILED = [rf"(?:date\s*of\s*(?:e-?)?(?:filing|submission|receipt|acceptance)|(?:filed|submitted|verified)\s*(?:on|date)|filing\s*date|submission\s*date){GAP}{DATE}", rf"\bdate(?:d)?\s*(?:and\s*time)?\s*[:\-]?\s*{DATE}"]
TAN = re.compile(r"\b([A-Z]{4}\d{5}[A-Z])\b")
QUARTER = re.compile(r"(?:quarter|period|\bqtr\b)[^\n]{0,30}?\bQ\s?([1-4])\b|\bQ\s?([1-4])\b", re.I)


def of_text(text: str) -> dict:
    """{ack_no, token_no, filed_on, tan, form, fy, quarter, kind}: only what was found."""
    out: dict = {}
    if m := TOKEN.search(text):
        out["token_no"] = m[1]
    if (m := ACK.search(text)) and any(ch.isdigit() for ch in m[1]):
        out["ack_no"] = m[1].upper()
    for pattern in FILED:
        if (m := re.search(pattern, text, re.I)) and (day := bank._day(m[1])):
            out["filed_on"] = day
            break
    if m := TAN.search(text.upper()):
        out["tan"] = m[1]
    numbers = {f.number.upper(): f.purpose for f in law.forms()}
    if m := re.search(rf"\bform\b[^\n]{{0,20}}?\b({'|'.join(sorted(map(re.escape, numbers), key=len, reverse=True))})\b", text, re.I):
        out["form"] = m[1].upper()
    if year := bank._year(text):
        out["fy"] = year
    if m := QUARTER.search(text):
        out["quarter"] = int(m[1] or m[2])
    if m := re.search(r"(?:upload|statement|return)\s*type[^\n]{0,10}?\b(regular|original|correction)\b", text, re.I):
        out["kind"] = CORRECTION if m[1].lower() == "correction" else REGULAR
    return out


def read(name: str, raw: bytes) -> tuple[dict, str]:
    """(what was found, why there is nothing)"""
    if not raw.startswith(b"%PDF"):
        return {}, f"{name} is not a PDF. Type the numbers from it."
    try:
        found = of_text("\n".join(pdf.pages(name, raw)))
    except Unreadable as exc:
        return {}, f"{exc} Or type the numbers here."
    return found, "" if found.get("token_no") or found.get("ack_no") else f"No acknowledgement or token number was found in {name}. Type them."
