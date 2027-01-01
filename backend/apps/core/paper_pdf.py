"""
A paper (gst/paper.py) as PDF, for what is not only printed from the browser: a certificate that has to be put together with another PDF and signed.

Written by hand, like the Word file: A4 pages with lines of text and ruled tables in Helvetica, which every reader of PDFs has in it. The
text stays text, so the file can be searched, and read again when it comes back signed. A letter the font has not got becomes a question mark.
"""
from __future__ import annotations

import zlib
from dataclasses import dataclass, field

from apps.gst.paper import AMOUNT, COUNT, DATE, NUMBER, Paper, Table

CONTENT = "application/pdf"
PORTRAIT, LANDSCAPE = (595, 842), (842, 595)
EDGE, FOOT = 40, 34
WIDE_TABLE = 7  # more columns than this lie on their side
RIGHT = (AMOUNT, NUMBER, COUNT)
FIRST = 32
# how wide each letter of Helvetica is, in thousandths of its size, from the space to the tilde: plain, then bold
PLAIN = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722,
         778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722,
         500, 500, 500, 334, 260, 334, 584]
BOLD = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722,
        778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778,
        556, 556, 500, 389, 280, 389, 584]


def width(text: str, size: float, bold: bool = False) -> float:
    table = BOLD if bold else PLAIN
    return sum(table[ord(ch) - FIRST] if 0 <= ord(ch) - FIRST < len(table) else 556 for ch in text) * size / 1000


def plain(text) -> str:
    """Only what the font can show."""
    text = str(text).replace("\u20b9", "Rs ").replace("\t", " ")
    return "".join(ch for ch in text.encode("cp1252", "replace").decode("cp1252") if ch == "\n" or ord(ch) >= FIRST)


def wrap(text: str, size: float, room: float, bold: bool = False) -> list[str]:
    out = []
    for part in plain(text).split("\n"):
        line = ""
        for word in part.split(" "):
            longer = f"{line} {word}" if line else word
            if width(longer, size, bold) <= room:
                line = longer
                continue
            if line:
                out.append(line)
            while width(word, size, bold) > room and len(word) > 1:  # a word that is wider than its column
                n = next((k for k in range(len(word), 1, -1) if width(word[:k], size, bold) <= room), 1)
                out.append(word[:n])
                word = word[n:]
            line = word
        out.append(line)
    return out


@dataclass
class _Sheet:
    size: tuple[int, int]
    mark: str
    pages: list[list[str]] = field(default_factory=list)
    y: float = 0

    def new(self):
        self.pages.append([])
        self.y = self.size[1] - EDGE
        if self.mark:  # across the page, under everything else
            big = 96
            half = width(self.mark, big, True) / 2 * 0.7071
            x, y = self.size[0] / 2 - half + 24, self.size[1] / 2 - half - 24
            self.put(f"q 0.88 g BT /F2 {big} Tf 0.7071 0.7071 -0.7071 0.7071 {x:.1f} {y:.1f} Tm ({_safe(self.mark)}) Tj ET Q")

    def put(self, op: str):
        self.pages[-1].append(op)

    def room(self, height: float) -> bool:
        return self.y - height >= FOOT + 14

    def text(self, x: float, y: float, text: str, size: float, bold: bool = False):
        if text:
            self.put(f"BT /F{2 if bold else 1} {size} Tf {x:.2f} {y:.2f} Td ({_safe(text)}) Tj ET")

    def lines(self, text: str, size: float, bold: bool = False, after: float = 2):
        for line in wrap(text, size, self.size[0] - 2 * EDGE, bold):
            if not self.room(size + 3):
                self.new()
            self.y -= size + 3
            self.text(EDGE, self.y, line, size, bold)
        self.y -= after


def _safe(text: str) -> str:
    return plain(text).replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _widths(t: Table, cells: list[list[str]], size: float, room: float) -> list[float]:
    """Figures and dates as wide as they are; what is left is shared among the texts by how long they are."""
    bold = lambda i: i in t.strong or i in t.heads
    own = [max([width(word, size, True) for word in (plain(said).split() or [""])] + [width(r[i], size, bold(n)) for n, r in enumerate(cells) if n not in t.heads]) + 7 for i, (said, _) in enumerate(t.columns)]
    fixed = [i for i, (_, kind) in enumerate(t.columns) if kind in (*RIGHT, DATE)]
    texts = [i for i in range(len(own)) if i not in fixed]
    if sum(own) > room:
        left = max(room - sum(own[i] for i in fixed), room / 3)
        least = [min(own[i], left / len(texts) * 0.6) for i in texts] if texts else []
        over, whole = left - sum(least), sum(own[i] for i in texts) or 1
        for i, low in zip(texts, least):
            own[i] = low + over * own[i] / whole
        if texts and (now := sum(own[i] for i in texts)) > left:
            for i in texts:
                own[i] *= left / now
    grow = room - sum(own)
    return [w * room / sum(own) for w in own] if grow else own  # what is left over makes every column wider, each by its own measure


def _table(sheet: _Sheet, t: Table, size: float):
    from apps.gst.paper_files import _said
    room = sheet.size[0] - 2 * EDGE
    cells = [[plain(_said(v, kind)) for v, (_, kind) in zip(r, t.columns, strict=True)] for r in t.rows]
    wide = _widths(t, cells, size, room)
    high = size + 2.5

    def row(texts, bold=False, shade=0.0, span=False):
        parts = [wrap(texts[0], size, room - 7, bold)] if span else [wrap(s, size, w - 6, bold) for s, w in zip(texts, wide)]
        height = max(map(len, parts)) * high + 4
        if not sheet.room(height) and sheet.pages[-1]:
            sheet.new()
            if texts is not heads:
                row(heads, True, 0.91)
        top = sheet.y
        sheet.y -= height
        if shade:
            sheet.put(f"q {shade} g {EDGE} {sheet.y:.2f} {room} {height:.2f} re f Q")
        sheet.put(f"q 0.6 G 0.5 w {EDGE} {sheet.y:.2f} {room} {height:.2f} re S Q")
        x = EDGE
        for i, lines in enumerate(parts):
            for n, line in enumerate(lines):
                at = x + wide[i] - 3 - width(line, size, bold) if not span and t.columns[i][1] in RIGHT else x + 3
                sheet.text(at, top - 2 - (n + 1) * high + 2.5, line, size, bold)
            x += wide[i]
            if not span and i < len(parts) - 1:
                sheet.put(f"q 0.6 G 0.5 w {x:.2f} {top:.2f} m {x:.2f} {sheet.y:.2f} l S Q")

    heads = [said for said, _ in t.columns]
    if t.title:
        if not sheet.room(4 * high + size):
            sheet.new()
        sheet.lines(t.title, size + 1, True, after=3)
    row(heads, True, 0.91)
    for n, r in enumerate(cells):
        row(r, n in t.strong or n in t.heads, span=n in t.heads and not any(r[1:]))
    if not cells:
        row(["None.", *[""] * (len(heads) - 1)], span=True)
    if t.note:
        sheet.lines(t.note, size)
    sheet.y -= 9


def pdf(paper: Paper, *more: Paper, foot: str = "", upright: bool = False) -> bytes:
    """One file for one paper or for several, each beginning on a page of its own. upright: wide tables too stay on an upright page."""
    sheets = []
    for p in (paper, *more):
        wide = not upright and any(len(t.columns) > WIDE_TABLE for t in p.tables)
        sheet = _Sheet(LANDSCAPE if wide else PORTRAIT, p.mark)
        sheet.new()
        sheet.lines(p.title, 13, True, after=4)
        for line in p.sub:
            sheet.lines(line, 9, after=0)
        sheet.y -= 8
        for t in p.tables:
            if t.columns:
                _table(sheet, t, 7 if wide or len(t.columns) > WIDE_TABLE else 8.5)
            elif t.title:
                sheet.lines(t.title, 9.5, True)
            if t.note and not t.columns:
                sheet.lines(t.note, 8.5, after=6)
        for line in (*p.notes, *([p.flag] if p.flag else [])):
            sheet.lines(line, 8.5)
        sheets.append(sheet)
    return _file(sheets, foot)


def _file(sheets: list[_Sheet], foot: str) -> bytes:
    pages = [(s, ops) for s in sheets for ops in s.pages]
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>",
                            f"<< /Type /Pages /Kids [{' '.join(f'{5 + 2 * i} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>".encode(),
                            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
    for i, (sheet, ops) in enumerate(pages):
        w, h = sheet.size
        said = f"Page {i + 1} of {len(pages)}"
        ops = [*ops, f"BT /F1 7 Tf {EDGE} {FOOT - 12} Td ({_safe(foot)}) Tj ET" if foot else "", f"BT /F1 7 Tf {w - EDGE - width(said, 7):.2f} {FOOT - 12} Td ({said}) Tj ET"]
        stream = zlib.compress("\n".join(o for o in ops if o).encode("cp1252"))
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {6 + 2 * i} 0 R >>".encode())
        objects.append(f"<< /Length {len(stream)} /Filter /FlateDecode >>\nstream\n".encode() + stream + b"\nendstream")
    out, at = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for i, o in enumerate(objects, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{a:010d} 00000 n \n".encode() for a in at)
    return bytes(out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
