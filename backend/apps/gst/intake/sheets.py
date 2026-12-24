"""
Opening what an importer is given: an Excel workbook, JSON, or text with a mark between the columns; and finding the row
with the headings. Everything a sheet holds is turned into text here, once, and that text is what is kept as the record.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import zipfile
from collections.abc import Callable
from decimal import Decimal, InvalidOperation

from apps.imports.staging import Unreadable

from ..entries import TOO_LARGE, writable

MOST_FILES = 50  # in one zip
MOST_BYTES = 120 * 1024 * 1024  # of a workbook or zip when unpacked
LOOK_AT = 60  # rows in which the headings are looked for
OLD_EXCEL = b"\xd0\xcf\x11\xe0"
MONTH_NAMES = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
CENTURY = 2000


def is_workbook(raw: bytes) -> bool:
    if not raw.startswith(b"PK"):
        return False
    try:
        return "[Content_Types].xml" in zipfile.ZipFile(io.BytesIO(raw)).namelist()
    except zipfile.BadZipFile:
        return False


def unpack(name: str, raw: bytes) -> list[tuple[str, bytes]]:
    """The files in it. The portal packs a big return, or a year, as a zip of several."""
    if not raw.startswith(b"PK") or is_workbook(raw):
        return [(name, raw)]
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        inside = [i for i in archive.infolist() if not i.is_dir()]
        if len(inside) > MOST_FILES or sum(i.file_size for i in inside) > MOST_BYTES:
            raise Unreadable(f"{name}: there is too much in this zip. Unzip it and choose the files needed.")
        return [(i.filename.rsplit("/", 1)[-1], archive.read(i)) for i in inside]
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zipfile.zlib.error) as exc:
        raise Unreadable(f"{name}: the zip is damaged or has a password. Unzip it and choose the files in it.") from exc


def _no_number(word: str):
    raise ValueError(f"{word} is not a number")


def read_json(name: str, raw: bytes) -> dict:
    try:
        found = json.loads(raw.decode("utf-8-sig"), parse_float=Decimal, parse_constant=_no_number)
    except (UnicodeError, ValueError) as exc:
        raise Unreadable(f"{name}: this is not a JSON file.") from exc
    if not isinstance(found, dict):
        raise Unreadable(f"{name}: this JSON is not a return or a statement of the GST portal.")
    return found


def read_sheets(name: str, raw: bytes) -> dict[str, list[list[str]]]:
    """Name of the sheet -> its rows, every cell as text."""
    if raw.startswith(OLD_EXCEL) or raw.lstrip()[:1] == b"<":
        raise Unreadable(f"{name}: this is the old Excel format. Open it in Excel and save it as an Excel Workbook (.xlsx), or export it as Excel (.xlsx).")
    if is_workbook(raw):
        return _workbook(name, raw)
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(encoding)
        except UnicodeError:
            continue
        if "\x00" not in text and text.strip():
            first = text[:4000]
            mark = max("\t,;|", key=first.count)
            return {"Sheet": [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=mark)]}
    raise Unreadable(f"{name}: this is not an Excel workbook.")


def _workbook(name, raw) -> dict:
    from openpyxl import load_workbook
    if sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(raw)).infolist()) > MOST_BYTES:
        raise Unreadable(f"{name}: the workbook is too large.")
    try:
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        out = {}
        for sheet in book.worksheets:
            sheet.reset_dimensions()  # some programs write a wrong size
            rows = [[as_text(v) for v in row] for row in sheet.iter_rows(values_only=True)]
            while rows and not any(rows[-1]):
                rows.pop()
            out[sheet.title] = rows
        book.close()
        return out
    except Unreadable:
        raise
    except Exception as exc:
        raise Unreadable(f"{name}: the workbook cannot be read ({type(exc).__name__}). Open it in Excel and save it again.") from exc


def as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dt.datetime | dt.date):
        return f"{value:%d-%m-%Y}"
    if isinstance(value, float):
        value = Decimal(repr(round(value, 6)))
    if isinstance(value, Decimal | int):
        text = f"{value:f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return writable(value).strip()


# ---------------------------------------------------------------- the headings

def plain(heading: str) -> str:
    """'Voucher No.' and 'voucher  no' are the same heading; what a client writes in other letters is not another ledger."""
    return " ".join(re.sub(r"[^a-z0-9@%.]+", " ", str(heading).lower()).replace(".", " . ").replace(" . ", ".").strip(" .").split())


def find_headings(rows: list[list[str]], known: Callable[[str], bool], least: int = 2) -> int | None:
    """Number (from 0) of the row in which most of the headings are ones that are known."""
    best, at = 0, None
    for i, row in enumerate(rows[:LOOK_AT]):
        score = len({plain(c) for c in row if c and known(plain(c))})
        if score > best:
            best, at = score, i
    return at if best >= least else None


def headings(row: list[str], above: list[str] | None = None, width: int = 0) -> list[str]:
    """One name for each column. above: where the headings take two rows, the upper one names what the lower leaves blank."""
    names, seen = [], {}
    for i in range(max(len(row), width)):
        text = (row[i] if i < len(row) else "") or (above[i] if above and i < len(above) else "") or f"Column {letters(i)}"
        text = " ".join(text.split())
        seen[text] = seen.get(text, 0) + 1
        names.append(text if seen[text] == 1 else f"{text} ({seen[text]})")
    return names


def letters(i: int) -> str:
    out, i, size = "", i + 1, 26
    while i:
        i, rest = divmod(i - 1, size)
        out = chr(ord("A") + rest) + out
    return out


# ---------------------------------------------------------------- what is in a cell

def number(text) -> Decimal | None:
    """1,180.00 / (500) / 1180.00 Dr / Rs 10. None for a blank. ValueError for anything else."""
    t = str(text if text is not None else "").replace(",", "").replace("\u20b9", "").replace("\u00a0", " ").strip()
    if t in ("", "-", "--"):
        return None
    sign = 1
    if t.startswith("(") and t.endswith(")"):
        sign, t = -1, t[1:-1]
    t = re.sub(r"^(rs\.?|inr)\s*", "", t, flags=re.I)
    t = re.sub(r"\s*(dr|cr)\.?$", "", t, flags=re.I)
    try:
        n = Decimal(t.strip())
    except InvalidOperation:
        raise ValueError(f"'{text}' is not a number") from None
    if not n.is_finite():
        raise ValueError(f"'{text}' is not a number")
    if abs(n) >= TOO_LARGE:
        raise ValueError("this number is too large")
    return sign * n


def day(text) -> dt.date | None:
    """03-04-2025, 3/4/2025, 3-Apr-25, 2025-04-03. None for a blank. ValueError for anything else."""
    if isinstance(text, dt.datetime):
        return text.date()
    if isinstance(text, dt.date):
        return text
    t = str(text or "").strip()
    if not t:
        return None
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?", t):
        y, mo, d = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4}|\d{2})", t):
        d, mo, y = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{1,2})[-/. ]([A-Za-z]{3,9})[-/., ]+(\d{4}|\d{2})", t):
        d, mo, y = int(m[1]), MONTH_NAMES.get(m[2][:3].lower(), 0), int(m[3])
    else:
        raise ValueError(f"'{text}' is not a date")
    try:
        return dt.date(y + CENTURY if y < 100 else y, mo, d)
    except ValueError:
        raise ValueError(f"'{text}' is not a date") from None
