"""
Reads a bill of a vendor from a PDF that carries text (brief, I5). What it finds fills a form; a person checks and saves.
Nothing is guessed silently: each thing that is missing or does not add up is named in `unsure`. The text of the bill is data only.

A photo or a scan has no text. It stays "Unreadable" and is typed by hand with the paper beside the form.
"""
from __future__ import annotations

import io
import re
from decimal import Decimal

from . import forms
from .books import Books, live
from .models import Document, DocumentLine
from .statement import amount, read_day
from .sums import D, ZERO, r2
from .text import num

PAGES = 6
GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z][A-Z]\d\b")
MONEY = r"-?\(?(?:rs\.?|inr|₹)?\s*[\d,]+(?:\.\d{1,2})?\)?"
DAY = r"(\d{1,2}[-/. ]\d{1,2}[-/. ]\d{2,4}|\d{1,2}[-/. ]*[A-Za-z]{3,9}[-/., ]*\d{2,4}|\d{4}-\d{2}-\d{2})"
NUMBER = re.compile(r"\b(?:tax\s+)?(?:invoice|bill|inv|voucher)\s*(?:no\b|number|num\b|#)\.?\s*[:#\-]*\s*([A-Za-z0-9][A-Za-z0-9/\-_.]{0,30})", re.I)
DATED = re.compile(rf"\b(?:(?:invoice|bill|inv)\s*date|dated?|date of (?:issue|invoice))\s*[:\-]*\s*{DAY}", re.I)
# what stands on a line in front of its amount; the first that fits decides
LABEL = [("total", r"grand\s*total|(?:invoice|bill|net)\s*(?:total|value|amount)|total\s*(?:amount|payable|invoice|bill|due)|amount\s*payable|net\s*payable|balance\s*due"),
         ("net", r"taxable\s*(?:value|amount)|sub\s*-?\s*total|total\s*before\s*tax|amount\s*before\s*tax"), ("i", r"\bi\.?gst\b|integrated\s*tax"), ("c", r"\bc\.?gst\b|central\s*tax"), ("s", r"\b[su]t?\.?gst\b|state\s*tax"),
         ("x", r"\bcess\b"), ("ro", r"round(?:ed|ing)?\s*-?\s*off"), ("total", r"^\s*total\b")]
HEAD = {"text": r"descr|particular|item|product|goods|service", "hsn": r"hsn|sac", "qty": r"qty|quantity|nos\b", "rate": r"rate|price", "gst": r"gst\s*%|tax\s*%|gst\s*rate|tax\s*rate", "amt": r"taxable|amount|value|total"}


def text_of(data: bytes) -> tuple[str, list]:
    """The text and the tables of the first pages; nothing when the file has none or is broken."""
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = pdf.pages[:PAGES]
            return "\n".join(p.extract_text() or "" for p in pages), [t for p in pages for t in p.extract_tables() or []]
    except Exception:  # a PDF can be broken in any way; then it is typed by hand
        return "", []


def read(b: Books, data: bytes) -> dict | None:
    """{party, who, gstin, no, date, lines, acc, amt, gst, tax, tot, unsure} or None when there is nothing to read."""
    text, tables = text_of(data)
    if len(re.sub(r"\W", "", text)) < 40:
        return None
    return understood(b, text, tables)


def understood(b: Books, text: str, tables: list) -> dict | None:
    rows, unsure = [r.strip() for r in text.splitlines() if r.strip()], []
    own = (b.book.org.get("gstin") or "").upper()
    nos = [g for g in GSTIN.findall(text.upper()) if g != own]
    party, who = _vendor(b, text, nos[0] if nos else "", rows)
    if party is None:
        unsure.append("the vendor, who is not in the books")
    no = next((m[1].strip(".-/") for m in map(NUMBER.search, rows) if m and re.search(r"\d", m[1]) and not read_day(m[1])), "")
    if not no:
        unsure.append("the number")
    on = next((d for d in (read_day(m[1].strip(" ,.")) for m in DATED.finditer(text)) if d), None)
    if on is None:
        on = next((d for d in (read_day(x.strip(" ,.")) for x in re.findall(DAY, text)) if d), None)
        unsure.append("the date")
    elif on > b.today or on < b.book.start:
        unsure.append("the date")
    a = _amounts(rows)
    tax = sum((a.get(k, ZERO) for k in "icsx"), ZERO)
    total, net = a.get("total", ZERO), a.get("net", ZERO)
    lines = _lines(b, tables)
    added = r2(sum((D(l["qty"]) * D(l["rate"]) for l in lines), ZERO))
    if not net:
        net = total - tax - a.get("ro", ZERO) if total else added
    if not total:
        total = net + tax + a.get("ro", ZERO)
    if not total and not no:
        return None  # a letter, not a bill
    if not total or abs(net + tax + a.get("ro", ZERO) - total) > 1:
        unsure.append("the amounts")
    gst = _rate(on or b.today, net, a.get("i", ZERO) + a.get("c", ZERO) + a.get("s", ZERO))
    if gst is None:
        unsure.append("the tax rate")
    acc = _account(b, party)
    if not lines or abs(added - net) > 1:
        lines = [{"desc": "", "qty": "1", "rate": num(net)}]
    hsn = next(iter(re.findall(r"\b(?:hsn|sac)\b[^\d\n]{0,20}(\d{4,8})\b", text, re.I)), "")
    for l in lines:
        if "gst" not in l and gst is not None:
            l["gst"] = num(gst)
        if not l.get("item"):
            l.setdefault("hsn", hsn)
            l["acc"] = acc
    if not acc and any(not l.get("item") for l in lines):
        unsure.append("the account")
    got = {"party": party.key if party else "", "who": who, "gstin": nos[0] if nos else "", "no": no, "date": str(on) if on else "", "hsn": hsn, "amt": num(net), "tax": num(tax), "tot": num(total),
           "gst": None if gst is None else num(gst), "acc": acc or next((b.items[l["item"]].expense.key for l in lines if l.get("item") and b.items[l["item"]].expense_id), ""), "lines": [{k: v for k, v in l.items() if v not in ("", None)} for l in lines]}
    return {**got, "unsure": ", ".join(unsure)}


def _plain(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(pvt|private|ltd|limited|llp|m/s|messrs|and|co|company)\b", "", (t or "").lower()))


def _vendor(b: Books, text: str, gstin: str, rows: list[str]):
    vendors = [p for p in b.parties.values() if p.kind == "v" and p.active]
    p = next((p for p in vendors if gstin and p.gstin.upper() == gstin), None)
    if p is None and not gstin:  # a vendor of the same name with another GSTIN is somebody else
        whole = _plain(text)
        p = max((p for p in vendors if len(_plain(p.name)) > 5 and _plain(p.name) in whole), key=lambda p: len(p.name), default=None)
    if p:
        return p, p.name
    own = _plain(b.book.org.get("name") or b.book.client.name)
    return None, next((r[:120] for r in rows if re.search(r"[A-Za-z]{3}", r) and not re.search(r"invoice|bill|original|duplicate|copy|gstin|page|date", r, re.I) and _plain(r) != own), "")


def _amounts(rows: list[str]) -> dict[str, Decimal]:
    """Label to amount. The last amount of a line counts; of several totals the largest."""
    out: dict[str, Decimal] = {}
    for r in rows:
        k = next((k for k, pattern in LABEL if re.search(pattern, r, re.I)), None)
        got = re.findall(r"(?<![\w/.-])" + MONEY + r"(?![\w%/])", r, re.I)
        n = amount(got[-1]) if got else None
        if k is None or n is None or k == "total" and re.search(r"in words|quantity|qty", r, re.I):
            continue
        if k == "total":
            out[k] = max(out.get(k, ZERO), n)
        elif k not in out:
            out[k] = n
    return out


def _rate(on, net, tax) -> Decimal | None:
    """The rate of the day that gives this tax; None when none does."""
    if not tax:
        return ZERO
    if net <= 0:
        return None
    return next((D(r) for r in forms.gst_rates(on) if abs(net * D(r) / 100 - tax) <= max(Decimal("1"), net / 2000)), None)


def _lines(b: Books, tables: list) -> list[dict]:
    """The goods and services, when the bill has them in a table with a quantity and a rate."""
    for t in tables:
        head = next((n for n, r in enumerate(t) if sum(bool(re.search(p, str(c or ""), re.I)) for p in (HEAD["text"], HEAD["qty"], HEAD["rate"]) for c in r) >= 3), None)
        if head is None:
            continue
        at: dict[str, int] = {}
        for k, pattern in HEAD.items():
            i = next((i for i, c in enumerate(t[head]) if i not in at.values() and re.search(pattern, str(c or "").replace("\n", " "), re.I) and not (k == "rate" and re.search("gst|tax", str(c), re.I))), None)
            if i is not None:
                at[k] = i
        if not {"text", "qty", "rate"} <= at.keys():
            continue
        out = []
        for r in t[head + 1:]:
            g = lambda k: str(r[at[k]] or "").replace("\n", " ").strip() if k in at and at[k] < len(r) else ""  # noqa: B023, E731
            q, rate = amount(re.sub(r"[A-Za-z ]+$", "", g("qty"))), amount(g("rate"))
            if not q or not rate or re.match(r"total|sub", g("text"), re.I):
                continue
            item = _item(b, g("text"), g("hsn"))
            l = {"qty": num(q), "rate": num(rate), "desc": "" if item and item.name.lower() == g("text").lower() else g("text")[:300], "hsn": re.sub(r"\D", "", g("hsn"))[:8]}
            if item:
                l["item"] = item.key
            pc = amount(re.sub("%", "", g("gst"))) if "gst" in at else None
            if pc:
                l["gst"] = num(pc)
            out.append(l)
        if out:
            return out
    return []


def _item(b: Books, text: str, hsn: str):
    want = _plain(text)
    return next((i for i in b.items.values() if i.active and want and (_plain(i.name) == want or i.sku and _plain(i.sku) == want)), None)


def _account(b: Books, party) -> str:
    """The account that the last bill or expense of this vendor stands on."""
    if party is None:
        return ""
    own = (party.data or {}).get("acc") or ""
    if own in b.accounts:
        return own
    l = DocumentLine.objects.filter(document__book=b.book, document__party=party, document__kind__in=("bill", "expense")).exclude(account=None).select_related("account", "document").order_by("-document__date", "-id").first()
    return l.account.key if l else ""


def twin(b: Books, r: dict) -> Document | None:
    """A bill or an expense with this number of this vendor that is in the books already."""
    p = b.parties.get((r or {}).get("party") or "")
    no = str((r or {}).get("no") or "").strip().lower()
    if p is None or not no:
        return None
    return next((d for d in Document.objects.filter(book=b.book, party=p, kind__in=("bill", "expense")) if live(d) and no in ((d.number or "").lower(), str(d.data.get("ref") or d.data.get("inv") or "").lower())), None)
