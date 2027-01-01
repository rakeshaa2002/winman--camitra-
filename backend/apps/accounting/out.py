"""
A table as a file (brief, C11): XLSX with real numbers, real dates and a formula in each total, XLS for old programs, CSV, and PDF. An XLSX or
a PDF can be closed with a password; the password is used for this one file and is kept nowhere.

Without a package for it two formats are written here: the container of the old Office files (an OLE file), which holds the XLS and an XLSX
with a password, and the cells of an XLS (BIFF8). Encryption is the "agile" one of ECMA-376: AES-256 in CBC mode and SHA-512.
"""
from __future__ import annotations

import base64
import csv
import datetime as dt
import hashlib
import hmac
import io
import os
import re
import struct
from dataclasses import dataclass, field
from decimal import Decimal

from django.http import HttpResponse

from .forms import stop
from .sums import D
from .text import date as said_date, fm

KINDS = ("XLSX", "XLS", "CSV", "PDF")
TYPE = {"XLSX": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "XLS": "application/vnd.ms-excel", "CSV": "text/csv; charset=utf-8", "PDF": "application/pdf"}
FORMATS = ("1234567.89", "1,234,567.89", "12,34,567.89")
INDIAN = '[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;##,##0.00'


@dataclass
class Line:
    cells: list  # str, Decimal, int or date; None and "" stay empty
    bold: bool = False
    indent: int = 0
    total: bool = False  # the amounts are the sum of the lines since the last total of the same kind


class F(Decimal):
    """An amount that an XLSX works out itself: the sum of other cells, each (1 or -1, number of the sheet or None for this one, line, column).
    When the cells do not make the amount to the paisa, the amount is written."""
    refs: tuple = ()


def made_of(value, refs) -> F:
    f = F(value)
    f.refs = tuple(refs)
    return f


@dataclass
class Sheet:
    title: str
    heads: list[str]
    cols: list[tuple[str, bool]]  # heading, and whether it stands at the right
    lines: list[Line] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def safe(v):
    """A text that a spreadsheet would run as a formula stays a text."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") and not re.fullmatch(r"[-+][\d,.]+", v) else v


def file(sheets: list[Sheet], kind: str, decimals: str = FORMATS[0], password: str = "", who: str = "") -> bytes:
    if kind not in KINDS:
        stop("Choose XLSX, XLS, CSV or PDF", "as")
    if password and kind not in ("XLSX", "PDF"):
        stop("A password is possible for XLSX and PDF. CSV and XLS have none that is safe.", "password")
    if password and len(password) < 6:
        stop("The password needs at least 6 signs", "password")
    data = {"XLSX": _xlsx, "XLS": _xls, "CSV": _csv, "PDF": _pdf}[kind](sheets, decimals if decimals in FORMATS else FORMATS[0], who)
    if password:
        data = _closed_xlsx(data, password) if kind == "XLSX" else _closed_pdf(data, password)
    return data


def answer(data: bytes, kind: str, name: str) -> HttpResponse:
    from django.utils.http import content_disposition_header
    r = HttpResponse(data, content_type=TYPE[kind])
    r["Content-Disposition"] = content_disposition_header(True, re.sub(r'[\\/:*?"<>|]+', "-", name)[:120] + "." + kind.lower())
    r["Cache-Control"] = "private, no-store"
    r["X-Content-Type-Options"] = "nosniff"
    return r


# ------------------------------------------------ xlsx

def _sheet_name(title: str, have: set) -> str:
    base = re.sub(r"[\[\]:*?/\\']", " ", title)[:28].strip() or "Sheet"
    name, n = base, 2
    while name.lower() in have:
        name, n = f"{base[:26]} {n}", n + 1
    have.add(name.lower())
    return name


def _xlsx(sheets, decimals, who) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter as letter
    wb, have = Workbook(), set()
    wb.remove(wb.active)
    look = {FORMATS[0]: "0.00", FORMATS[1]: "#,##0.00", FORMATS[2]: INDIAN}[decimals]
    names = [_sheet_name(s.title, have) for s in sheets]
    for s, name in zip(sheets, names):
        ws = wb.create_sheet(name)
        for n, t in enumerate([s.title, *s.heads]):
            ws.append([safe(t)])
            ws.cell(n + 1, 1).font = Font(bold=True, size=13 if not n else 10)
        ws.append([])
        ws.append([c for c, _ in s.cols])
        head = ws.max_row
        for i, (_, right) in enumerate(s.cols):
            c = ws.cell(head, i + 1)
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E8EDF7")
            c.alignment = Alignment(horizontal="right" if right else "left", wrap_text=True, vertical="top")
        ws.freeze_panes = f"A{head + 1}"  # by its name: asking for the cell would make an empty row
        since, wide = head + 1, [len(c) for c, _ in s.cols]
        for l in s.lines:
            row = ws.max_row + 1
            for i, v in enumerate(l.cells):
                if v is None or v == "":
                    continue
                c = ws.cell(row, i + 1)
                if isinstance(v, F) and v.refs and _makes(sheets, s, v):
                    c.value, c.number_format = "=" + "".join(_ref(s, sheets, names, *r) for r in v.refs).removeprefix("+"), look
                    wide[i] = max(wide[i], len(f"{v:,.2f}"))
                elif isinstance(v, (Decimal, int)) and not isinstance(v, bool):
                    money = isinstance(v, Decimal)
                    c.value = f"=SUBTOTAL(9,{letter(i + 1)}{since}:{letter(i + 1)}{row - 1})" if l.total and money and row > since and _adds_up(s, l, i) else v
                    if money:
                        c.number_format = look
                    wide[i] = max(wide[i], len(f"{v:,.2f}") if money else len(str(v)))
                elif isinstance(v, dt.date):
                    c.value, c.number_format = v, "dd-mmm-yyyy"
                    wide[i] = max(wide[i], 11)
                else:
                    c.value = safe(str(v))
                    c.alignment = Alignment(indent=l.indent if not i else 0, wrap_text=len(str(v)) > 60, vertical="top")
                    wide[i] = max(wide[i], min(60, len(str(v)) + 2 * (l.indent if not i else 0)))
                if l.bold or l.total:
                    c.font = Font(bold=True)
            if not l.cells:
                ws.append([""])
            if l.total:
                since = row + 1
        for i, w in enumerate(wide):
            ws.column_dimensions[letter(i + 1)].width = min(62, w + 2.5)
        ws.append([])
        for t in s.notes:
            ws.append([safe(t)])
        ws.page_setup.orientation = "landscape" if len(s.cols) > 6 else "portrait"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = f"{head}:{head}"
    wb.properties.creator = "CA Mitra"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _ref(s: Sheet, sheets, names, sign: int, at: int | None, line: int, col: int) -> str:
    """Title, headings, an empty row and the column names stand above the first line of a sheet."""
    from openpyxl.utils import get_column_letter as letter
    of = s if at is None else sheets[at]
    name = "" if at is None else "'" + names[at].replace("'", "''") + "'!"
    return f"{'+' if sign > 0 else '-'}{name}{letter(col + 1)}{len(of.heads) + 4 + line}"


def _makes(sheets, s: Sheet, v: F) -> bool:
    return sum((sign * D((s if at is None else sheets[at]).lines[line].cells[col]) for sign, at, line, col in v.refs), Decimal(0)) == v


def _adds_up(s: Sheet, l: Line, i: int) -> bool:
    """A formula only where the lines above really make this total; a balance or a total of totals stays a number."""
    total = Decimal(0)
    for x in reversed(s.lines[:s.lines.index(l)]):
        if x.total:
            break
        v = x.cells[i] if i < len(x.cells) else None
        total += v if isinstance(v, Decimal) else 0
    return total == l.cells[i]


# ------------------------------------------------ csv and pdf

def _said(v, decimals: str) -> str:
    if v is None:
        return ""
    if isinstance(v, Decimal):
        return fm(v) if decimals == FORMATS[2] else f"{v:,.2f}" if decimals == FORMATS[1] else f"{v:.2f}"
    return said_date(v) if isinstance(v, dt.date) else str(v)


def _csv(sheets, decimals, who) -> bytes:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    for n, s in enumerate(sheets):
        if n:
            w.writerow([])
        if len(sheets) > 1:
            w.writerow([safe(s.title)])
        w.writerow([c for c, _ in s.cols])
        for l in s.lines:
            w.writerow([safe(_said(v, decimals)) for v in l.cells])
    return b"\xef\xbb\xbf" + out.getvalue().encode()


def _pdf(sheets, decimals, who) -> bytes:
    from apps.core.paper_pdf import pdf
    from apps.gst.paper import AMOUNT, Paper, TEXT, Table
    from django.utils import timezone
    papers = []
    shown = decimals if decimals != FORMATS[0] else FORMATS[2]
    for s in sheets:
        t = Table("", [(c, AMOUNT if r else TEXT) for c, r in s.cols])
        for l in s.lines:
            cells = [_said(v, shown) for v in l.cells]
            if cells and l.indent:
                cells[0] = "\xa0\xa0" * l.indent + cells[0]
            t.add(*cells, strong=l.bold or l.total)
        papers.append(Paper(s.title, s.heads, [t], s.notes))
    return pdf(*papers, foot=f"CA Mitra, {timezone.localtime():%d-%m-%Y %H:%M}" + (f", {who}" if who else ""))


def _closed_pdf(data: bytes, password: str) -> bytes:
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    w.encrypt(password, algorithm="AES-256")
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


# ------------------------------------------------ xls (BIFF8)

def _rec(kind: int, data: bytes = b"") -> bytes:
    return struct.pack("<HH", kind, len(data)) + data


def _text(t: str, short=False) -> bytes:
    """A string with its length in front; letters of two bytes."""
    t = t[:250]
    return struct.pack("<BB" if short else "<HB", len(t), 1) + t.encode("utf-16-le")


def _xls(sheets, decimals, who) -> bytes:
    look = {FORMATS[0]: "0.00", FORMATS[1]: "#,##0.00", FORMATS[2]: INDIAN}[decimals]
    font = lambda bold, size=10: _rec(0x31, struct.pack("<HHHHHBBBB", size * 20, 0, 0x7FFF, 700 if bold else 400, 0, 0, 0, 0, 0) + _text("Arial", True))  # noqa: E731
    xf = lambda f, n, style, right=False: _rec(0xE0, struct.pack("<HHHBBBBIIH", f, n, 0xFFF5 if style else 0x0001, 0x23 if right else 0x20, 0, 0, 0xF4 if style else 0x0C, 0, 0, 0x20C0))  # noqa: E731
    # the formats of the cells stand after 15 of the styles: text, bold, amount, bold amount, date, bold at the right, title
    book = [_rec(0x42, struct.pack("<H", 0x04B0)), _rec(0x3D, struct.pack("<9H", 0, 0, 0x4000, 0x2000, 0x38, 0, 0, 1, 600)), *[font(False)] * 4, font(True), font(True, 13),
            _rec(0x041E, struct.pack("<H", 164) + _text(look)), _rec(0x041E, struct.pack("<H", 165) + _text("dd-mmm-yyyy")), *[xf(0, 0, True)] * 15,
            xf(0, 0, False), xf(5, 0, False), xf(0, 164, False, True), xf(5, 164, False, True), xf(0, 165, False), xf(5, 0, False, True), xf(6, 0, False), _rec(0x0293, struct.pack("<HBB", 0x8000, 0, 0xFF))]
    TEXT, BOLD, MONEY, MONEYB, DATE, RIGHTB, TITLE = range(15, 22)
    have, names, bodies = set(), [], []
    for s in sheets:
        names.append(_sheet_name(s.title, have))
        wide = [max(10, min(60, max([len(c), *(len(_said(l.cells[i], decimals)) for l in s.lines if i < len(l.cells))]) + 2)) for i, (c, _) in enumerate(s.cols)]
        out, r = [], 0

        def put(r, c, v, f):
            if v is None or v == "":
                return b""
            if isinstance(v, dt.date):
                return _rec(0x203, struct.pack("<HHHd", r, c, DATE, (v - dt.date(1899, 12, 30)).days))
            if isinstance(v, (Decimal, int)):
                return _rec(0x203, struct.pack("<HHHd", r, c, f, float(v)))
            return _rec(0x204, struct.pack("<HHH", r, c, f) + _text(str(v)))
        for n, t in enumerate([s.title, *s.heads]):
            out.append(put(r, 0, t, BOLD if n else TITLE))
            r += 1
        r += 1
        out += [put(r, i, c, RIGHTB if right else BOLD) for i, (c, right) in enumerate(s.cols)]
        for l in s.lines:
            r += 1
            if r > 65500:
                stop("An XLS file has room for 65,000 lines. Choose XLSX or CSV.", "as")
            strong = l.bold or l.total
            out += [put(r, i, ("  " * l.indent + v) if not i and isinstance(v, str) else v, (MONEYB if strong else MONEY) if isinstance(v, Decimal) else BOLD if strong else TEXT) for i, v in enumerate(l.cells)]
        for t in s.notes:
            r += 1
            out.append(put(r + 1, 0, t, TEXT))
        cells = b"".join(out)
        bodies.append(_bof(0x10) + b"".join(_rec(0x7D, struct.pack("<HHHHHH", i, i, w * 256, TEXT, 0, 0)) for i, w in enumerate(wide)) + _rec(0x200, struct.pack("<IIHHH", 0, r + 2, 0, max(1, len(s.cols)), 0))
                      + cells + _rec(0x23E, struct.pack("<HHHHHHHHH", 0x06B6 if not bodies else 0x00B6, 0, 0, 0x40, 0, 0, 0, 0, 0)) + _rec(0x0A))
    head = _bof(0x05) + b"".join(book)
    at = len(head) + sum(4 + 6 + len(_text(n, True)) for n in names) + 4
    sheets_ = b""
    for n, body in zip(names, bodies):
        sheets_ += _rec(0x85, struct.pack("<IBB", at, 0, 0) + _text(n, True))
        at += len(body)
    return ole({"Workbook": head + sheets_ + _rec(0x0A) + b"".join(bodies)})


def _bof(kind: int) -> bytes:
    return _rec(0x809, struct.pack("<HHHHII", 0x0600, kind, 0x0DBB, 0x07CC, 0x41, 6))


# ------------------------------------------------ the container of old Office files

FREE, END, FATSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD


def ole(streams: dict[str, bytes]) -> bytes:
    """A compound file of version 3 with streams in its root. A stream under 4096 bytes goes into the small one, as the format asks for."""
    size, small, fat, body = 512, 64, [], []

    def add(data: bytes) -> int:
        if not data:
            return END
        start, n = len(fat), (len(data) + size - 1) // size
        fat.extend([*range(start + 1, start + n), END])
        body.append(data.ljust(n * size, b"\0"))
        return start
    mini, minifat, entries = b"", [], []
    for name, data in sorted(streams.items(), key=lambda x: (len(x[0]), x[0].upper())):
        if len(data) < 4096:
            start, n = len(minifat), (len(data) + small - 1) // small
            minifat += [*range(start + 1, start + n), END]
            mini += data.ljust(n * small, b"\0")
        else:
            start = add(data)
        entries.append((name, start, len(data)))
    root = add(mini)
    n = len(minifat)
    minis = add(struct.pack(f"<{n}I", *minifat).ljust((n * 4 + 511) // 512 * 512, b"\xff")) if n else END
    count_mini = (n * 4 + 511) // 512

    def entry(name, kind, left, right, child, start, length):
        raw = (name + "\0").encode("utf-16-le")
        return raw.ljust(64, b"\0") + struct.pack("<HBBIII", len(raw), kind, 1, left, right, child) + b"\0" * 36 + struct.pack("<IQ", start, length)
    # the tree of names: a plain list to the right is a valid search tree
    table = entry("Root Entry", 5, FREE, FREE, 1 if entries else FREE, root if mini else END, len(mini))
    for i, (name, start, length) in enumerate(entries):
        table += entry(name, 2, FREE, i + 2 if i + 1 < len(entries) else FREE, FREE, start, length)
    while len(table) % 512:
        table += b"\0" * 64 + struct.pack("<HBBIII", 0, 0, 0, FREE, FREE, FREE) + b"\0" * 48
    first = add(table)
    n = 1
    while n * 128 < len(fat) + n:
        n += 1
    if n > 109:
        stop("This file is too large for a password or for XLS. Choose a shorter period.")
    at = len(fat)
    fat.extend([FATSECT] * n)
    fat.extend([FREE] * (n * 128 - len(fat)))
    head = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 6 + struct.pack("<IIIIIIIII", 0, n, first, 0, 4096, minis, count_mini, END, 0)
    head += struct.pack("<109I", *range(at, at + n), *[FREE] * (109 - n))
    return head + b"".join(body) + struct.pack(f"<{len(fat)}I", *fat)


# ------------------------------------------------ xlsx with a password

def _closed_xlsx(data: bytes, password: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    SPIN, B64 = 100_000, lambda b: base64.b64encode(b).decode()
    sha = lambda *p: hashlib.sha512(b"".join(p)).digest()  # noqa: E731

    def aes(key, iv, text):
        e = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return e.update(text.ljust((len(text) + 15) // 16 * 16, b"\0")) + e.finalize()
    key_salt, salt, secret = os.urandom(16), os.urandom(16), os.urandom(32)
    h = sha(salt, password.encode("utf-16-le"))
    for i in range(SPIN):
        h = hashlib.sha512(struct.pack("<I", i) + h).digest()
    own = lambda block: sha(h, bytes.fromhex(block))[:32]  # noqa: E731
    check = os.urandom(16)
    body = struct.pack("<Q", len(data)) + b"".join(aes(secret, sha(key_salt, struct.pack("<I", n))[:16], data[at:at + 4096]) for n, at in enumerate(range(0, len(data), 4096)))
    mac_key = os.urandom(64)
    iv = lambda block: sha(key_salt, bytes.fromhex(block))[:16]  # noqa: E731
    mac = hmac.new(mac_key, body, hashlib.sha512).digest()
    same = 'saltSize="16" blockSize="16" keyBits="256" hashSize="64" cipherAlgorithm="AES" cipherChaining="ChainingModeCBC" hashAlgorithm="SHA512"'
    info = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n<encryption xmlns="http://schemas.microsoft.com/office/2006/encryption" xmlns:p="http://schemas.microsoft.com/office/2006/keyEncryptor/password">'
            f'<keyData {same} saltValue="{B64(key_salt)}"/><dataIntegrity encryptedHmacKey="{B64(aes(secret, iv("5fb2ad010cb9e1f6"), mac_key))}" encryptedHmacValue="{B64(aes(secret, iv("a0677f02b22c8433"), mac))}"/>'
            f'<keyEncryptors><keyEncryptor uri="http://schemas.microsoft.com/office/2006/keyEncryptor/password"><p:encryptedKey spinCount="{SPIN}" {same} saltValue="{B64(salt)}" '
            f'encryptedVerifierHashInput="{B64(aes(own("fea7d2763b4b9e79"), salt, check))}" encryptedVerifierHashValue="{B64(aes(own("d7aa0f6d3061344e"), salt, sha(check)))}" '
            f'encryptedKeyValue="{B64(aes(own("146e0be7abacd0d6"), salt, secret))}"/></keyEncryptor></keyEncryptors></encryption>')
    return ole({"EncryptionInfo": struct.pack("<HHI", 4, 4, 0x40) + info.encode(), "EncryptedPackage": body})


# ------------------------------------------------ a list

def value(text):
    """The sort value of a list as a cell: a date, an amount or a text."""
    if isinstance(text, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        return dt.date.fromisoformat(text)
    return text


def of_list(b, a, page: str, q: dict | None, start=None, to=None) -> Sheet:
    """A list as it is shown (`q`), or all its records of a period."""
    from . import lists
    z = lists.page_spec(page)
    rows = lists.rows_of(b, page, a)
    if q is not None:
        rows, view, _ = lists._filtered(b, page, a, rows, {k: str(v) for k, v in q.items() if v is not None})
        cols = [c for c in lists.columns(page, a) if not c.get("off")]
        said = [view] + ([f"Search: {q['q']}"] if q.get("q") else [])
    else:
        on = next((c for c in z["cols"] if c == "Date" or c.endswith(" Date")), None)
        if start or to:
            if not on:
                stop("This list has no date. Leave From and To empty.", "from")
            rows = [r for r in rows if (not start or str(r.keys.get(on) or "") >= str(start)) and (not to or str(r.keys.get(on) or "9") <= str(to))]
        cols, said = [{"c": c, "r": c in lists.RIGHT} for c in z["cols"]], [f"{said_date(start) or 'Start'} to {said_date(to) or said_date(b.today)}"] if start or to else ["All records"]
    lines = []
    for r in rows:
        cells = []
        for c in cols:
            k, shown = r.keys.get(c["c"], ""), r.cells.get(c["c"], "")
            shown = shown["t"] if isinstance(shown, dict) else shown
            k = value(k)
            cells.append(k if isinstance(k, dt.date) else (D(k) if shown != "" else "") if c["r"] and isinstance(k, (Decimal, int)) else str(shown))
        lines.append(Line(cells))
    return Sheet(z["title"], [b.book.org.get("name") or b.book.client.name, *said], [(c["c"], bool(c["r"])) for c in cols], lines)
