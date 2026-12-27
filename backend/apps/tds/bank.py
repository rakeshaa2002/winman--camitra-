"""
Challans against what the bank or the portal has.

Taken from what the user downloads and uploads here: challan receipts (PDF), or a list of payments as Excel or CSV. One wrong digit makes the
whole tax count as unpaid, so each field that differs is named, and what the bank has can be taken over with one click.

NO REAL RECEIPT AND NO CSI FILE HAS BEEN SEEN. A receipt is read by the words in front of each value, a list by its headings. How a CSI file is
laid out is published nowhere, so it is not read here; it is only handed to the checking utility.
"""
from __future__ import annotations

import datetime as dt
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.gst.intake.sheets import find_headings, number, plain, read_sheets, unpack
from apps.imports.staging import Unreadable

from . import challans, fields, law
from .models import NEW_LAW, UNCHECKED, TanRegistration, TdsChallan
from .rights import masked

ZERO = Decimal(0)
MATCHED, PARTLY, NOT_FOUND = "MATCHED", "PARTLY", "NOT_FOUND"
ID = ("bsr", "date", "serial_no")
AMOUNTS = ("tax", "surcharge", "cess", "interest", "fee", "other")
MOST_PAGES = 200


@dataclass
class Paid:
    """One payment as the bank has it. What it does not say is None, and is not compared."""
    bsr: str = ""
    date: dt.date | None = None
    serial_no: str = ""
    total: Decimal | None = None
    code: str = ""
    minor_head: str = ""
    tan: str = ""
    parts: dict = field(default_factory=dict)  # tax, surcharge, cess, interest, fee, other
    source: str = ""
    fy: str = ""  # the year the receipt itself names

    def says(self) -> dict:
        out = {k: v for k, v in (("bsr", self.bsr), ("date", self.date), ("serial_no", self.serial_no), ("total", self.total), ("code", self.code), ("minor_head", self.minor_head)) if v not in ("", None)}
        return out | {k: v for k, v in self.parts.items() if v is not None}


# ---------------------------------------------------------------- a receipt

VALUE = r"\s*[:\-]?\s*"
MONEY = r"(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d{1,2})?)"
LABELS = {  # what stands in front of the value, in the ways it is written
    "bsr": rf"bsr\s*code{VALUE}(\d{{7}})\b", "serial_no": rf"challan\s*(?:serial\s*)?(?:no|number)\.?{VALUE}(\d{{1,5}})\b", "tan": rf"\btan{VALUE}([a-z]{{4}}\d{{5}}[a-z])\b",
    "date": rf"(?:date\s*of\s*(?:deposit|payment|receipt)|tender\s*date|deposit\s*date){VALUE}(\d{{1,2}}[-/. ][a-z0-9]{{2,9}}[-/. ]\d{{2,4}})", "minor": r"minor\s*head[^\n]*?\(?\b(\d{3})\b\)?",
    "code": rf"(?:nature\s*of\s*payment|section(?:\s*code)?|payment\s*code){VALUE}(?:[^\n(]*\()?\s*([0-9]{{2,4}}[a-z]{{0,3}})\b", "total": rf"(?:amount\s*\(in\s*rs\.?\)|total\s*\(a[^)]*\)|total\s*amount){VALUE}{MONEY}",
}
PARTS = {  # the breakup, each on a line of its own, often with a letter in front
    "tax": r"^\s*(?:a\s+)?(?:income\s*|basic\s*)?tax\s+", "surcharge": r"^\s*(?:b\s+)?surcharge\s+", "cess": r"^\s*(?:c\s+)?(?:health\s*(?:and|&)\s*)?(?:education\s*)?cess\s+", "interest": r"^\s*(?:d\s+)?interest\s+",
    "other": r"^\s*(?:e\s+)?(?:penalty|others?)\s+", "fee": r"^\s*(?:f\s+)?fees?(?:\s*(?:under|u/s)[^\n₹]*?)?\s+(?:234e\s+|427\s+)?",
}
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def _day(text: str) -> dt.date | None:
    parts = re.split(r"[-/. ]", text.strip())
    if len(parts) == 3 and parts[1][:3].lower() in MONTHS:
        parts[1] = str(MONTHS[parts[1][:3].lower()])
    try:
        return fields.date("-".join(parts))
    except BusinessRuleError:
        return None


def of_text(text: str, source: str = "") -> Paid | None:
    """The payment on one receipt, or None if this is not one."""
    found = {k: m.group(1) for k, pattern in LABELS.items() if (m := re.search(pattern, text, re.I))}
    if not {"bsr", "serial_no", "date"} <= set(found):
        return None
    parts = {k: number(m.group(1)) for k, pattern in PARTS.items() if (m := re.search(pattern + MONEY, text, re.I | re.M))}
    total = number(found["total"]) if "total" in found else None
    if parts and total is not None and sum(parts.values(), ZERO) != total:
        parts = {}  # not read rightly: the sum alone is compared then
    return Paid(found["bsr"], _day(found["date"]), found["serial_no"].zfill(5), total if total is not None else sum(parts.values(), ZERO) if parts else None, found.get("code", "").upper(), found.get("minor", ""),
                found.get("tan", "").upper(), parts, source, _year(text))


def _year(text: str) -> str:
    """2025-26, from "Financial Year: 2025-26", "Tax Year 2026-27" or "Assessment Year 2026-27"."""
    m = re.search(r"(financial|tax|assessment)\s*year\s*[:\-]?\s*(20\d\d)\s*[-/]\s*(\d{2,4})", text, re.I)
    if not m or int(m[3][-2:]) != (int(m[2]) + 1) % 100:
        return ""
    first = int(m[2]) - (m[1].lower() == "assessment")
    return f"{first}-{(first + 1) % 100:02d}"


def _receipts(name: str, raw: bytes) -> list[Paid]:
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            pages = [p.extract_text() or "" for p in pdf.pages[:MOST_PAGES]]
    except Exception as exc:
        raise Unreadable(f"{name}: this PDF cannot be opened ({type(exc).__name__}). If it has a password, save it without one.") from exc
    if not any(p.strip() for p in pages):
        raise Unreadable(f"{name}: this is a scan or a photo, and nothing can be read from it. Take the receipt from the portal as PDF.")
    out = [x for p in pages if (x := of_text(p, name))]
    return out or [x for x in [of_text("\n".join(pages), name)] if x]


# ---------------------------------------------------------------- a list of payments

HEADS = {"bsr": ("bsr code", "bsr", "branch code", "bank branch code"), "serial_no": ("challan no.", "challan no", "challan number", "challan serial no", "challan serial no.", "challan serial number", "serial no", "serial no.", "serial number"),
         "date": ("date of deposit", "deposit date", "payment date", "date of payment", "tender date", "challan date", "date"), "total": ("amount", "total amount", "total", "amount rs", "amount paid", "challan amount"),
         "code": ("section", "section code", "nature of payment", "payment code"), "minor_head": ("minor head", "type of payment"), "tan": ("tan",), "tax": ("tax", "basic tax", "income tax"), "surcharge": ("surcharge",), "cess": ("cess", "education cess"),
         "interest": ("interest",), "fee": ("fee", "late fee"), "other": ("penalty", "other", "others")}
KNOWN = {h: k for k, names in HEADS.items() for h in names}


def _list(name: str, raw: bytes) -> list[Paid]:
    out = []
    for rows in read_sheets(name, raw).values():
        at = find_headings(rows, lambda h: h in KNOWN, 3)
        if at is None:
            continue
        where: dict = {}
        for i, c in enumerate(rows[at]):
            where.setdefault(KNOWN.get(plain(c)), i)
        if not set(ID) <= set(where):
            continue
        for r in rows[at + 1:]:
            get = lambda k: r[where[k]].strip() if k in where and where[k] < len(r) else ""
            digits, day = re.sub(r"\D", "", get("bsr")), _day(get("date"))
            if not digits or not day or not get("serial_no").isdigit():
                continue
            try:
                parts = {k: v for k in AMOUNTS if (v := number(get(k))) is not None}
                total = number(get("total"))
            except ValueError as exc:
                raise Unreadable(f"{name}: {exc}.") from exc
            minor = re.search(r"\b(\d{3})\b", get("minor_head"))
            code = re.search(r"\b(\d{2,4}[A-Z]{0,3})\b", get("code").upper())
            out.append(Paid(digits.zfill(7), day, get("serial_no").zfill(5), total if total is not None else sum(parts.values(), ZERO) or None, code.group(1) if code else "", minor.group(1) if minor else "", get("tan").upper(), parts, name))
    return out


def read(name: str, raw: bytes) -> tuple[list[Paid], bool]:
    """(payments, whether this is a list of all of them in a time and not single receipts)"""
    out, whole = [], False
    for inside, content in unpack(name, raw):
        if inside.lower().endswith(".csi"):
            raise Unreadable(f"{inside}: a CSI file cannot be compared here, because its layout is not published. It is needed when the return file is checked. For this comparison upload the challan receipts (PDF), or the list of payments as Excel or CSV.")
        if content.startswith(b"%PDF"):
            out += _receipts(inside, content)
        else:
            got = _list(inside, content)
            whole = whole or len(got) > 1
            out += got
    if not out:
        raise Unreadable(f"{name}: no challan was found in it. A receipt needs its BSR code, date and challan number; a list needs columns with these headings.")
    return out, whole


# ---------------------------------------------------------------- compare

def _has(c: TdsChallan) -> dict:
    codes = [c.section] if c.section else [x.code for x in c.codes.all()]
    return {"bsr": c.bsr, "date": c.date, "serial_no": c.serial_no.zfill(5) if c.serial_no else "", "total": c.total, "code": codes[0] if len(codes) == 1 else "", "minor_head": c.minor_head, **{k: getattr(c, k) for k in AMOUNTS}}


def differences(c: TdsChallan, paid: Paid) -> dict:
    """field -> what the bank has, as text"""
    has, out = _has(c), {}
    bank = paid.says()
    parts_agree = all(has[k] == bank[k] for k in AMOUNTS if k in bank)
    for k, v in bank.items():
        if k == "total" and (has["total"] == v or not parts_agree):
            continue  # said with the part that is wrong
        if k == "code" and not has["code"]:
            continue  # several codes: a receipt names one
        mine = has[k]
        if k == "code":
            v, mine = _code(c, v), _code(c, mine)
        if mine != v:
            out[k] = v.isoformat() if isinstance(v, dt.date) else f"{v}"
    return out


def _code(c: TdsChallan, text: str) -> str:
    """94C and 194C are one section."""
    t = str(text).upper().replace(" ", "")
    return next((s["code"] for s in law.sections(c.firm_id, c.purpose, law.challan_day(c)) if t in (s["code"], s["label"].upper())), t)


def pair(held: list[TdsChallan], paid: list[Paid]) -> list[tuple[TdsChallan, Paid]]:
    """Each challan with its payment: by BSR code, date and serial number; and where one of the three was typed wrongly, by the rest."""
    out, left, free = [], list(held), list(paid)
    for least in (3, 2, 1):
        for c in list(left):
            has = _has(c)
            best, at = None, None
            for x in free:
                same = sum(has[k] == getattr(x, k) for k in ID)
                amount = x.total is not None and has["total"] == x.total
                if same < least or (least < 3 and not amount):
                    continue
                score = (same, amount)
                if at is None or score > at:
                    best, at = x, score
            if best is not None:
                out.append((c, best))
                left.remove(c)
                free.remove(best)
    return out


def check(tan: TanRegistration, held: list[TdsChallan], paid: list[Paid], whole: bool) -> dict:
    """What would be written on each challan. Nothing is saved."""
    other = next((x for x in paid if x.tan and x.tan != tan.tan), None)
    if other:
        raise BusinessRuleError(f"{other.source}: this is a challan of another TAN ({masked(other.tan)}).", code="other_tan")
    pairs = {c.pk: x for c, x in pair(held, paid)}
    days = [x.date for x in paid if x.date]
    rows, used = [], {id(x) for x in pairs.values()}
    for c in held:
        x = pairs.get(c.pk)
        if x is None:
            missing = whole and min(days) <= c.date <= max(days)
            rows.append({"challan": c, "state": NOT_FOUND if missing else "", "differs": {}, "source": paid[0].source})
        else:
            differs = differences(c, x)
            rows.append({"challan": c, "state": PARTLY if differs else MATCHED, "differs": differs, "source": x.source})
    known = set(TdsChallan.objects.filter(tan=tan).exclude(bsr="").values_list("bsr", "date", "serial_no"))
    known = {(b, d, s.zfill(5)) for b, d, s in known}
    return {"rows": rows, "not_here": [x for x in paid if id(x) not in used and (x.bsr, x.date, x.serial_no) not in known]}


@transaction.atomic
def put(rows: list[dict], source: str = "") -> int:
    n = 0
    for r in rows:
        if r["state"]:
            _mark(r["challan"], r["state"], r["differs"], source or r["source"])
            n += 1
    return n


def _mark(c: TdsChallan, state: str, differs: dict, source: str):
    c.check_state, c.check_differs, c.checked_at, c.check_source = state, differs, timezone.now(), source[:60]
    c.save()


@transaction.atomic
def by_hand(c: TdsChallan, state: str, note: str = "") -> TdsChallan:
    """The user looked at the portal and says what they saw."""
    if state not in (MATCHED, NOT_FOUND, UNCHECKED):
        raise BusinessRuleError("Say whether the challan matches, or was not found.")
    if state == UNCHECKED:
        c.check_state, c.check_differs, c.checked_at, c.check_source = UNCHECKED, {}, None, ""
        c.save()
    else:
        _mark(c, state, {}, f"By hand{', ' + note if note else ''}")
    return c


@transaction.atomic
def take_over(c: TdsChallan, wanted: list[str] | None = None) -> TdsChallan:
    """What the bank has, in place of what was typed. The rest of the differences stays marked."""
    differs, source = dict(c.check_differs), c.check_source
    wanted = [k for k in differs if wanted is None or k in wanted]
    if not wanted:
        raise BusinessRuleError("The bank has nothing else for this.")
    if wanted == ["total"]:
        raise BusinessRuleError("The bank gives only the total. Change the tax, the interest or the fee, whichever is wrong.", code="total_only")
    data = {("section" if k == "code" else k): differs[k] for k in wanted if k != "total"}
    if c.law == NEW_LAW and "section" in data:
        data["codes"] = [{"code": data.pop("section"), "tax": data.get("tax", c.tax)}]
    elif c.law == NEW_LAW and "tax" in data and c.codes.count() > 1:
        raise BusinessRuleError("This challan has several payment codes. Change the tax of the code that is wrong; the total follows.", code="codes")
    c = challans.save(c.tan, c.fy, c.quarter, c.purpose, data, c)
    c = TdsChallan.objects.prefetch_related("codes").get(pk=c.pk)
    rest = {k: v for k, v in differs.items() if k not in wanted and not (k == "total" and c.total == Decimal(v))}
    _mark(c, PARTLY if rest else MATCHED, rest, source)
    return c


def shown(row: dict) -> dict:
    c = row["challan"]
    return {"id": c.id, "date": c.date, "serial_no": c.serial_no, "bsr": c.bsr, "total": c.total, "state": row["state"], "label": dict(TdsChallan._meta.get_field("check_state").choices).get(row["state"], "Not in the file"), "differs": row["differs"]}


def payment(x: Paid) -> dict:
    return {"date": x.date, "serial_no": x.serial_no, "bsr": x.bsr, "total": x.total, "code": x.code}
