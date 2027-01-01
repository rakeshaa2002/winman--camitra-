"""
Files of a bank (brief, E8): CSV, TSV, TXT, XLS, XLSX, OFX, QIF, CAMT.053, PDF. Each becomes a table of texts; the heading says
which bank it is and which column is which, and a person confirms. Nothing in a file is followed, it is only read.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import struct
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

from .forms import stop
from .spec import spec
from .sums import ZERO
from .text import MON, date

MOST = 5 * 1024 * 1024
ROWS, COLS, PAGES = 20000, 60, 300
KINDS = ("csv", "tsv", "txt", "xls", "xlsx", "ofx", "qif", "xml", "pdf")
FIELDS = ["Date", "Withdrawals", "Deposits", "Payee", "Description", "Reference Number", "Dr / Cr", "Balance"]
MUST = ("Date", "Withdrawals", "Deposits")
GUESS = {"Date": r"^(tran(saction)?|txn|value|post(ing)?)?\s*\.?\s*(date|dt)\b|^date", "Withdrawals": r"withd|debit|^dr\b|paid out|money out", "Deposits": r"depos|credit|^cr\b|paid in|money in", "Payee": r"payee|beneficiary|counter ?party",
         "Description": r"narr|descr|partic|remark|details", "Reference Number": r"ref|chq|cheque|utr|tran(saction)? ?id|instrument", "Dr / Cr": r"dr\s*/\s*cr|cr\s*/\s*dr|^type$|^d/c$", "Balance": r"^(closing |running |available )?bal"}
DATES = ["Found by itself", "dd-MM-yyyy", "MM-dd-yyyy", "yyyy-MM-dd", "dd-MMM-yyyy", "dd-MM-yy"]
DECIMALS = ["1,234,567.89", "1.234.567,89"]
CODES = ["UTF-8 (Unicode)", "UTF-16 (Unicode)", "ISO-8859-1", "Windows-1252"]
SEPS = ["Comma ( , )", "Semicolon ( ; )", "Tab", "Pipe ( | )"]


def read(data: bytes, name: str, password: str = "", code: str = "", sep: str = "") -> list[list[str]]:
    """Every row of the file as texts; the first one may be anything, `table` looks for the heading."""
    end = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if end not in KINDS:
        stop("This kind of file is not taken. Possible: CSV, TSV, XLS, XLSX, OFX, QIF, CAMT.053 (XML), PDF.", "file")
    if not data:
        stop("The file is empty", "file")
    if len(data) > MOST:
        stop("The file is larger than 5 MB", "file")
    if data[:4] == b"%PDF":
        rows = _pdf(data, password)
    elif data[:4] == b"PK\x03\x04":
        rows = _xlsx(data)
    elif data[:4] == b"\xd0\xcf\x11\xe0":
        rows = _xls(data)
    else:
        text = _text(data, code)
        head = text[:3000].lower()
        if "<ofx" in head or "ofxheader" in head:
            rows = _ofx(text)
        elif "camt.05" in head or "<bktocstmrstmt" in text[:20000].lower():
            rows = _camt(text)
        elif end == "qif" or head.lstrip().startswith("!type"):
            rows = _qif(text)
        elif "<table" in text.lower():  # many banks name a web page .xls
            rows = _html(text)
        elif end in ("pdf", "xlsx", "xml"):
            stop(f"This is not a readable {end.upper()} file", "file")
        else:
            rows = _csv(text, sep)
    rows = [[" ".join(str(c).split()) for c in r[:COLS]] for r in rows[:ROWS + 1]]
    if len(rows) > ROWS:
        stop(f"The file has more than {ROWS} lines. Split it by month.", "file")
    rows = [r for r in rows if any(r)]
    if not rows:
        stop("No lines were found in this file", "file")
    return rows


def _text(data: bytes, code: str) -> str:
    want = {"UTF-16 (Unicode)": "utf-16", "ISO-8859-1": "latin-1", "Windows-1252": "cp1252"}.get(code)
    for c in ([want] if want else []) + (["utf-16"] if data[:2] in (b"\xff\xfe", b"\xfe\xff") else []) + ["utf-8-sig", "cp1252", "latin-1"]:
        try:
            return data.decode(c)
        except UnicodeError:
            continue
    return data.decode("latin-1")


def _csv(text: str, sep: str) -> list[list[str]]:
    mark = {"Comma ( , )": ",", "Semicolon ( ; )": ";", "Tab": "\t", "Pipe ( | )": "|"}.get(sep)
    lines = text.splitlines()
    if not mark:  # the sign that stands most often in the lines
        mark = max(",;\t|", key=lambda m: sum(l.count(m) for l in lines[:80]))
    return [list(r) for r in csv.reader(io.StringIO(text), delimiter=mark)]


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.cell, self.skip = [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self.cell = []

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(self.skip - 1, 0)
        elif tag in ("td", "th") and self.cell is not None:
            if not self.rows:
                self.rows.append([])
            self.rows[-1].append("".join(self.cell))
            self.cell = None

    def handle_data(self, text):
        if self.cell is not None and not self.skip:
            self.cell.append(text)


def _html(text):
    p = _Tables()
    p.feed(text)
    return p.rows


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, float):
        return f"{Decimal(repr(v)):f}"
    return str(v)


def _xlsx(data):
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        return [[_cell(v) for v in r[:COLS]] for n, r in enumerate(wb.worksheets[0].iter_rows(values_only=True)) if n <= ROWS]
    except Exception:  # noqa: BLE001  a damaged file fails in many ways
        stop("This Excel file cannot be opened. Save it again in Excel, or use CSV.", "file")


# ------------------------------------------------ the old Excel format, read by hand: first sheet, texts, numbers, dates

def _streams(data: bytes) -> bytes:
    """The stream "Workbook" of an OLE file."""
    size, mini = 1 << struct.unpack_from("<H", data, 30)[0], 1 << struct.unpack_from("<H", data, 32)[0]
    nfat, first, _, cut, mfat, _, dif, ndif = (struct.unpack_from("<I", data, o)[0] for o in (44, 48, 52, 56, 60, 64, 68, 72))
    at = lambda n: data[(n + 1) * size:(n + 2) * size]  # noqa: E731
    fats = list(struct.unpack_from("<109I", data, 76))
    while ndif and dif < 0xFFFFFFFA:
        s = struct.unpack(f"<{size // 4}I", at(dif))
        fats, dif, ndif = fats + list(s[:-1]), s[-1], ndif - 1
    fat = [x for f in fats[:nfat] for x in struct.unpack(f"<{size // 4}I", at(f))]

    def chain(n, table, get):
        out, seen = [], 0
        while n < 0xFFFFFFFA and seen <= len(table):
            out.append(get(n))
            n, seen = table[n], seen + 1
        return b"".join(out)
    dirs = chain(first, fat, at)
    found = {}
    for o in range(0, len(dirs) - 127, 128):
        n = struct.unpack_from("<H", dirs, o + 64)[0]
        name = dirs[o:o + max(n - 2, 0)].decode("utf-16-le", "replace")
        found[name.lower()] = struct.unpack_from("<I", dirs, o + 116)[0], struct.unpack_from("<I", dirs, o + 120)[0]
    start, length = found.get("workbook") or found["book"]
    if length >= cut:
        return chain(start, fat, at)[:length]
    root = chain(found["root entry"][0], fat, at)
    m = chain(mfat, fat, at)
    return chain(start, struct.unpack(f"<{len(m) // 4}I", m), lambda n: root[n * mini:(n + 1) * mini])[:length]


def _xls(data):
    try:
        return _biff(_streams(data))
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "BusinessRuleError":
            raise
        stop("This Excel file cannot be opened. Save it in Excel as XLSX or CSV and try again.", "file")


def _biff(book: bytes) -> list[list[str]]:
    recs, o = [], 0
    while o + 4 <= len(book):
        k, n = struct.unpack_from("<HH", book, o)
        recs.append((k, book[o + 4:o + 4 + n]))
        o += 4 + n
    if any(k == 0x2F for k, _ in recs[:40]):
        stop("This Excel file has a password. Open it in Excel, save it without the password and try again.", "file")
    formats, xfs, old = {}, [], False
    strings, cells, sheet, last, later = [], {}, 0, None, None
    for i, (k, d) in enumerate(recs):
        if k == 0x809:
            old = struct.unpack_from("<H", d)[0] != 0x600
            sheet += struct.unpack_from("<H", d, 2)[0] == 0x10
        elif k == 0x41E:
            n = struct.unpack_from("<H", d)[0]
            formats[n] = d[3:3 + d[2]].decode("latin-1") if old else _str(d, 2, 2)[0]
        elif k == 0xE0:
            xfs.append(struct.unpack_from("<H", d, 2)[0])
        elif k == 0xFC:
            parts = [d]
            while recs[i + 1][0] == 0x3C:
                i += 1
                parts.append(recs[i][1])
            strings = _sst(parts)
        elif sheet == 1 and k in (0xFD, 0x204, 0x203, 0x27E, 0xBD, 0x6, 0x207, 0xD6, 0x205):
            r, c = struct.unpack_from("<HH", d)[:2] if k != 0x207 else (0, 0)
            if k == 0xFD:
                cells[r, c] = strings[struct.unpack_from("<I", d, 6)[0]]
            elif k in (0x204, 0xD6):
                n = struct.unpack_from("<H", d, 6)[0]
                cells[r, c] = d[8:8 + n].decode("cp1252", "replace") if old else _str(d, 6, 2)[0]
            elif k == 0x203:
                cells[r, c] = _number(struct.unpack_from("<d", d, 6)[0], struct.unpack_from("<H", d, 4)[0], xfs, formats)
            elif k == 0x27E:
                cells[r, c] = _number(_rk(struct.unpack_from("<I", d, 6)[0]), struct.unpack_from("<H", d, 4)[0], xfs, formats)
            elif k == 0xBD:
                for n in range((len(d) - 6) // 6):
                    xf, v = struct.unpack_from("<HI", d, 4 + n * 6)
                    cells[r, c + n] = _number(_rk(v), xf, xfs, formats)
            elif k == 0x6:
                if d[12:14] == b"\xff\xff":
                    later = (r, c) if d[6] == 0 else None
                else:
                    cells[r, c] = _number(struct.unpack_from("<d", d, 6)[0], struct.unpack_from("<H", d, 4)[0], xfs, formats)
            elif k == 0x207 and later:
                cells[later] = d[2:].decode("cp1252", "replace") if old else _str(d, 0, 2)[0]
                later = None
        elif k == 0xA and sheet == 1 and cells:
            last = i
            break
    if not cells:
        return []
    top, wide = max(r for r, _ in cells), min(max(c for _, c in cells), COLS - 1)
    return [[cells.get((r, c), "") for c in range(wide + 1)] for r in range(min(top, ROWS + 1) + 1)]


def _rk(v: int) -> float:
    n = struct.unpack("<i", struct.pack("<I", v))[0] >> 2 if v & 2 else struct.unpack("<d", b"\0\0\0\0" + struct.pack("<I", v & 0xFFFFFFFC))[0]
    return n / 100 if v & 1 else float(n)


def _number(v: float, xf: int, xfs, formats) -> str:
    f = xfs[xf] if xf < len(xfs) else 0
    said = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", formats.get(f, ""))
    if f in range(14, 23) or f in (27, 30, 36, 50, 57) or re.search(r"[dy]", said, re.I) and not re.search(r"[0#]", said):
        return (dt.date(1899, 12, 30) + dt.timedelta(days=int(v))).isoformat() if 0 < v < 100000 else ""
    return f"{Decimal(repr(round(v, 6))):f}" if v != int(v) else str(int(v))


def _str(d: bytes, o: int, wide: int) -> tuple[str, int]:
    n = struct.unpack_from("<H" if wide == 2 else "<B", d, o)[0]
    o += wide
    flag = d[o]
    o += 1
    runs = ext = 0
    if flag & 8:
        runs = struct.unpack_from("<H", d, o)[0]
        o += 2
    if flag & 4:
        ext = struct.unpack_from("<I", d, o)[0]
        o += 4
    size = n * (2 if flag & 1 else 1)
    text = d[o:o + size].decode("utf-16-le" if flag & 1 else "latin-1", "replace")
    return text, o + size + runs * 4 + ext


def _sst(parts: list[bytes]) -> list[str]:
    """The shared texts. A text may go on in the next record, which then starts with a new sign for its width."""
    total, n, o, out = struct.unpack_from("<I", parts[0], 4)[0], 0, 8, []

    def need():
        nonlocal n, o
        while n < len(parts) and o >= len(parts[n]):
            n, o = n + 1, 0
    for _ in range(total):
        need()
        d = parts[n]
        count, flag = struct.unpack_from("<HB", d, o)
        o += 3
        runs = ext = 0
        if flag & 8:
            runs = struct.unpack_from("<H", d, o)[0]
            o += 2
        if flag & 4:
            ext = struct.unpack_from("<I", d, o)[0]
            o += 4
        text, left, wide = [], count, flag & 1
        while left:
            d = parts[n]
            take = min(left, (len(d) - o) // (2 if wide else 1))
            text.append(d[o:o + take * (2 if wide else 1)].decode("utf-16-le" if wide else "latin-1", "replace"))
            o, left = o + take * (2 if wide else 1), left - take
            if left:
                n, o = n + 1, 1
                wide = parts[n][0] & 1
        skip = runs * 4 + ext
        while skip:
            need()
            take = min(skip, len(parts[n]) - o)
            o, skip = o + take, skip - take
        out.append("".join(text))
    return out


# ------------------------------------------------ OFX, QIF, CAMT.053: they say themselves what is what

READY = ["Date", "Description", "Payee", "Reference Number", "Withdrawals", "Deposits", "Balance"]


def _two(n: Decimal) -> list[str]:
    return [f"{-n:.2f}" if n < 0 else "", f"{n:.2f}" if n > 0 else ""]


def _dec(t) -> Decimal:
    try:
        return Decimal(str(t or "0").replace(",", "").strip() or "0")
    except InvalidOperation:
        return ZERO


def _ofx(text):
    get = lambda s, tag: (re.search(rf"<{tag}>\s*([^<\r\n]*)", s, re.I) or ["", ""])[1].strip()  # noqa: E731
    import html
    rows = [READY]
    for s in re.split(r"<STMTTRN>", text, flags=re.I)[1:]:
        s = re.split(r"</STMTTRN>|</BANKTRANLIST>", s, flags=re.I)[0]
        d = get(s, "DTPOSTED")[:8]
        rows.append([f"{d[:4]}-{d[4:6]}-{d[6:8]}", html.unescape(get(s, "MEMO") or get(s, "NAME")), html.unescape(get(s, "NAME")), get(s, "CHECKNUM") or get(s, "REFNUM") or get(s, "FITID"), *_two(_dec(get(s, "TRNAMT"))), ""])
    return rows if len(rows) > 1 else []


def _qif(text):
    rows, r = [READY], {}
    for l in text.splitlines():
        if l.startswith("^"):
            if r.get("D"):
                rows.append([r["D"].replace("'", "/").replace(" ", ""), r.get("M") or r.get("P") or "", r.get("P", ""), r.get("N", ""), *_two(_dec(r.get("T") or r.get("U"))), ""])
            r = {}
        elif l and l[0] in "DTUPMN":
            r[l[0]] = l[1:].strip()
    return rows if len(rows) > 1 else []


def _camt(text):
    import xml.etree.ElementTree as ET
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.I):
        stop("This XML file cannot be taken", "file")
    try:
        root = ET.fromstring(re.sub(r'\sxmlns(:\w+)?="[^"]*"', "", text.lstrip("\ufeff")).encode())
    except ET.ParseError:
        stop("This XML file cannot be read", "file")
    rows = [READY]
    for e in root.iter("Ntry"):
        n = _dec(e.findtext("Amt")) * (-1 if e.findtext("CdtDbtInd") == "DBIT" else 1) * (-1 if e.findtext("RvslInd") == "true" else 1)
        said = " ".join(x.text for x in e.iter("Ustrd") if x.text) or e.findtext("AddtlNtryInf") or ""
        who = e.find(".//Dbtr/Nm" if n > 0 else ".//Cdtr/Nm")
        ref = next((x.text for tag in ("EndToEndId", "AcctSvcrRef", "NtryRef") for x in e.iter(tag) if x.text and x.text != "NOTPROVIDED"), "")
        rows.append([(e.findtext("BookgDt/Dt") or e.findtext("BookgDt/DtTm") or e.findtext("ValDt/Dt") or "")[:10], said, who.text if who is not None else "", ref, *_two(n), ""])
    return rows if len(rows) > 1 else []


# ------------------------------------------------ PDF

DAY = r"\d{1,2}[-/. ](?:\d{1,2}|[A-Za-z]{3,9})[-/. ]\d{2,4}|\d{4}-\d{2}-\d{2}"
SUM = r"(?<![\w.])\(?-?[\d,]{1,20}\.\d{2}\)?(?:\s?(?:Cr|Dr|CR|DR)\b)?-?"


def _pdf(data, password):
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    try:
        with pdfplumber.open(io.BytesIO(data), password=password or "") as pdf:
            if len(pdf.pages) > PAGES:
                stop(f"The PDF has more than {PAGES} pages", "file")
            rows, words = [], []
            for p in pdf.pages:
                for t in p.extract_tables():
                    rows += [[(c or "").replace("\n", " ") for c in r] for r in t]
                words += (p.extract_text() or "").splitlines()
                p.close()
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "BusinessRuleError":
            raise
        if isinstance(e, PDFPasswordIncorrect) or "assword" in repr(e):
            stop("The PDF is protected. Enter its password." if not password else "The password does not open this PDF.", "password")
        stop("This PDF cannot be read", "file")
    if sum(1 for r in rows if re.match(DAY, (r[0] or "").strip()) or len(r) > 1 and re.match(DAY, (r[1] or "").strip())) >= 1 and heading(rows) is not None:
        return rows
    if not any(w.strip() for w in words):
        stop("This PDF is a picture without text. Ask the bank for an Excel or CSV statement.", "file")
    return _lines(words)


def _lines(words: list[str]) -> list[list[str]]:
    """A statement without drawn lines: a date, a text, an amount and the balance. Up or down is seen from the balance."""
    got, before = [], None
    for w in words:
        m = re.match(rf"\s*(?:\d+\s+)?({DAY})\s+(.*)", w)
        if not m:
            o = re.search(rf"(?:opening balance|brought forward|b/f)\D*({SUM})", w, re.I)
            if o and before is None:
                before = amount(o[1])
            elif got and w.strip() and not re.search(SUM, w) and not re.search(r"page\s+\d|statement|total", w, re.I) and len(got[-1][1]) < 200:
                got[-1][1] += " " + w.strip()
            continue
        sums = [x for x in re.finditer(SUM, m[2])]
        if not sums:
            continue
        text = m[2][:sums[0].start()].strip()
        text = re.sub(rf"^(?:{DAY})\s+", "", text)
        got.append([m[1], text, [s[0] for s in sums]])
    rows = [["Date", "Description", "Withdrawals", "Deposits", "Balance"]]
    for d, text, sums in got:
        n, bal = abs(amount(sums[0]) or ZERO), amount(sums[-1]) if len(sums) > 1 else None
        sign = -1 if re.search(r"dr", sums[0], re.I) else 1 if re.search(r"cr", sums[0], re.I) and len(sums) > 1 else 0
        if not sign and bal is not None and before is not None:
            sign = 1 if bal - before == n else -1 if before - bal == n else 0
        rows.append([d, text, f"{n}" if sign < 0 else "" if sign > 0 else f"{n}", f"{n}" if sign > 0 else "", "" if bal is None else f"{bal}"])
        before = bal if bal is not None else before
    return rows if len(rows) > 1 else []


# ------------------------------------------------ heading, columns, values

def plain(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(t).lower()).strip()


def heading(rows: list[list[str]]) -> int | None:
    """The row with the names of the columns: a date, and two more names that a statement has."""
    for n, r in enumerate(rows[:200]):
        hit = {f for f, g in GUESS.items() for c in r if c and len(c) < 60 and re.search(g, plain(c) if f != "Dr / Cr" else c.strip().lower())}
        if "Date" in hit and len(hit) >= 3 and ("Withdrawals" in hit or "Deposits" in hit or "Dr / Cr" in hit or any(re.match(r"amount", plain(c)) for c in r if c)):
            return n
    return None


def table(rows: list[list[str]]) -> tuple[list[str], list[list[str]], list[list[str]]]:
    """Heading, lines, and what stood above (name, account, opening balance)."""
    n = heading(rows)
    if n is None:
        wide = max(len(r) for r in rows)
        return [f"Column {i + 1}" for i in range(wide)], rows, []
    head = [c.strip() or f"Column {i + 1}" for i, c in enumerate(rows[n])]
    return head, [r for r in rows[n + 1:] if [plain(c) for c in r[:len(head)]] != [plain(c) for c in rows[n]]], rows[:n]


def bank_of(head: list[str]) -> str:
    """The bank whose statement has this heading."""
    have = {plain(h) for h in head}
    best = [(sum(plain(c) in have for c in cols) / len(cols), name) for name, cols in spec("bankLayouts").items()]
    top = max(best, default=(0, ""))
    return top[1] if top[0] >= 0.85 else ""


def columns(head: list[str]) -> dict[str, int]:
    """Our field -> the column of the file, -1 when nothing fits."""
    out, used = {}, set()
    for f in ("Dr / Cr", "Balance", "Withdrawals", "Deposits", "Date", "Reference Number", "Payee", "Description"):
        at = [i for i, h in enumerate(head) if i not in used and re.search(GUESS[f], h.strip().lower() if f == "Dr / Cr" else plain(h)) and not (f in ("Withdrawals", "Deposits", "Date") and re.search("balance", h, re.I))]
        if f == "Date":
            at.sort(key=lambda i: "value" in head[i].lower())
        out[f] = at[0] if at else -1
        used |= {out[f]} - {-1}
    if out["Withdrawals"] < 0 and out["Deposits"] < 0:
        i = next((i for i, h in enumerate(head) if re.match("amount", plain(h)) or "amount" in plain(h) and i not in used), -1)
        out["Withdrawals"] = out["Deposits"] = i
    return out


def amount(text, decimals: str = DECIMALS[0]) -> Decimal | None:
    """A number with its sign; None when it is no number. (1.00), 1.00- and 1.00 Dr are minus."""
    t = str(text or "").strip()
    if not t or t in "-–":
        return ZERO
    minus = bool(re.search(r"^\(.*\)$|^-|-$|\bdr\b\.?\)?$|\(dr\)$", t, re.I))
    t = re.sub(r"[^\d.,]", "", re.sub(r"^(rs|inr)\.?", "", t, flags=re.I))
    t = t.replace(".", "").replace(",", ".") if decimals == DECIMALS[1] else t.replace(",", "")
    try:
        n = Decimal(t)
    except InvalidOperation:
        return None
    return -n if minus else n


def read_day(text: str, how: str = DATES[0]) -> dt.date | None:
    t = re.sub(r"[T ]\d{1,2}:\d{2}.*$", "", str(text or "").strip())
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[-/. ]*([A-Za-z]{3,9})[-/., ]*(\d{4}|\d{2})", t)
        if m:
            d, y = int(m[1]), int(m[3])
            mo = next((i + 1 for i, x in enumerate(MON) if x.lower() == m[2][:3].lower()), 0)
        else:
            m = re.fullmatch(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4}|\d{2})", t) or re.fullmatch(r"(\d{2})(\d{2})(\d{4})", t)
            if not m:
                return None
            d, mo, y = int(m[1]), int(m[2]), int(m[3])
            if how == "MM-dd-yyyy":
                d, mo = mo, d
        y += 2000 if y < 100 else 0
    try:
        x = dt.date(y, mo, d)
        return x if 2000 <= y <= 2100 else None
    except ValueError:
        return None


def lines(body: list[list[str]], at: dict[str, int], how: str, decimals: str) -> list[dict]:
    """The lines as {date, amount, text, payee, ref, balance, bad}. A row without a date and an amount goes on with the text above."""
    out = []
    for n, r in enumerate(body):
        g = lambda f: r[at[f]].strip() if 0 <= at.get(f, -1) < len(r) else ""  # noqa: E731
        on, w, d, side = read_day(g("Date"), how), amount(g("Withdrawals"), decimals), amount(g("Deposits"), decimals), g("Dr / Cr").lower()
        if not g("Date") and not w and not d:
            more = g("Description")
            if more and out and not out[-1]["bad"]:
                out[-1]["text"] = f"{out[-1]['text']} {more}"[:500]
            continue
        text = g("Description") or g("Payee")
        if not g("Date") or not on and re.search(r"total|balance|^\*|page|generated|computer", " ".join(r), re.I):
            continue  # the foot of the statement
        if re.search(r"^(opening|closing) balance|brought forward|^b/f$", text, re.I) and not w and not d:
            continue
        if at["Withdrawals"] == at["Deposits"]:
            n_ = None if w is None else -abs(w) if re.match(r"d", side) else abs(w) if re.match(r"c", side) else w
        else:
            n_ = None if w is None or d is None else d - abs(w) if not d or not w else d - abs(w)
        bad = "no date" if on is None else "no amount" if n_ is None or not n_ else ""
        out.append({"date": on, "amount": n_ or ZERO, "text": text[:500], "payee": g("Payee")[:200], "ref": g("Reference Number")[:120].strip("'`- "), "balance": amount(g("Balance"), decimals) if g("Balance") else None, "bad": bad, "raw": " | ".join(c for c in r if c)[:200], "row": n})
    if len(out) > 1 and all(x["date"] for x in out) and out[0]["date"] > out[-1]["date"]:
        out.reverse()  # the newest stood on top
    return out


def said_rows(ls: list[dict]) -> str:
    return f"{date(ls[0]['date'])} to {date(ls[-1]['date'])}" if ls else ""
