"""
A paper (paper.py) as a file: Excel, and Word.

Word is written by hand: a .docx is a zip with a few XML parts, and a heading, some lines and tables are all that is needed.
Whatever comes from a user is text in both, never a formula and never markup.
"""
from __future__ import annotations

import datetime as dt
import io
import re
import zipfile
from decimal import Decimal
from xml.sax.saxutils import escape

from . import rules
from .paper import AMOUNT, COUNT, DATE, NUMBER, Paper, Table, plain

WORKBOOK = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCUMENT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
WIDE = {AMOUNT: 15, NUMBER: 10, COUNT: 9, DATE: 12}
TO_THE_RIGHT = (AMOUNT, NUMBER, COUNT)
MOST_WIDE = 46


def name_of(paper: Paper, gstin: str, ending: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "-", f"{gstin} {paper.title}")[:150].strip() + f".{ending}"


# ---------------------------------------------------------------- Excel

def excel(paper: Paper) -> bytes:
    from openpyxl import Workbook
    book = Workbook()
    book.remove(book.active)
    first = book.create_sheet("Summary" if paper.apart and paper.tables else "Sheet")
    at = _top(first, paper)
    if paper.apart and paper.tables:
        from .intake.workbook import _put
        for i, said in enumerate(("Table", "Sheet", "Rows"), 1):
            _put(first, at, i, said, bold=True)
        for t in paper.tables:
            at += 1
            sheet = book.create_sheet(_sheet_name(book, t.title))
            _table(sheet, t, 1)
            sheet.freeze_panes = "A3"
            _put(first, at, 1, t.title)
            cell = _put(first, at, 2, sheet.title)
            cell.hyperlink, cell.style = f"#'{sheet.title}'!A1", "Hyperlink"
            _put(first, at, 3, len(t.rows) - len(t.strong) - len(t.heads))
        first.column_dimensions["A"].width, first.column_dimensions["B"].width = 60, 32
    else:
        for t in paper.tables:
            at = _table(first, t, at) + 2
    for sheet in book.worksheets:
        sheet.page_setup.orientation, sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight, sheet.sheet_properties.pageSetUpPr.fitToPage = "landscape", 1, 0, True
        if paper.mark:
            sheet.oddHeader.center.text = paper.mark
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _top(sheet, paper: Paper) -> int:
    from .intake.workbook import _put
    _put(sheet, 1, 1, paper.title, bold=True)
    lines = [*paper.sub, *paper.notes, *([paper.flag] if paper.flag else [])]
    for i, line in enumerate(lines, 2):
        _put(sheet, i, 1, line)
    return len(lines) + 3


def _sheet_name(book, title: str) -> str:
    short = re.sub(r"\s+", " ", re.sub(r"[\[\]:*?/\\']", " ", title)).strip()[:31].strip() or "Table"
    name, n = short, 1
    while name.lower() in {s.lower() for s in book.sheetnames}:
        n += 1
        name = f"{short[:31 - len(str(n)) - 1]} {n}"
    return name


def _table(sheet, t: Table, at: int) -> int:
    """Writes it from this row on. The last row that was used."""
    from openpyxl.styles import Alignment, PatternFill
    from openpyxl.utils import get_column_letter

    from .intake.workbook import _put
    _put(sheet, at, 1, t.title, bold=True)
    at += 1
    for i, (said, kind) in enumerate(t.columns, 1):
        cell = _put(sheet, at, i, said, bold=True)
        cell.fill, cell.alignment = PatternFill("solid", fgColor="FFE8EEF4"), Alignment(wrap_text=True, vertical="top", horizontal="right" if kind in TO_THE_RIGHT else None)
        longest = max((len(_said(r[i - 1], kind)) for r in t.rows[:200]), default=0) + 2
        size = sheet.column_dimensions[get_column_letter(i)]
        size.width = max(size.width if size.width and size.customWidth else 0, WIDE.get(kind, 0), min(MOST_WIDE, longest), 9)
    for n, r in enumerate(t.rows):
        at += 1
        for i, (value, (_, kind)) in enumerate(zip(r, t.columns, strict=True), 1):
            if value in ("", None):
                continue
            cell = _put(sheet, at, i, value, bold=n in t.strong or n in t.heads)
            if isinstance(value, Decimal):
                cell.number_format = "#,##0.00" if kind == AMOUNT else "General"
            elif isinstance(value, dt.date):
                cell.number_format = "DD-MM-YYYY"
            elif kind not in TO_THE_RIGHT and len(str(value)) > MOST_WIDE:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    if t.note:
        at += 1
        _put(sheet, at, 1, t.note)
    return at


# ---------------------------------------------------------------- Word

def _said(value, kind: str) -> str:
    if value in ("", None):
        return ""
    if isinstance(value, dt.date):
        return f"{value:%d-%m-%Y}"
    return rules.rupees(value) if isinstance(value, Decimal) and kind == AMOUNT else plain(value)


def _clean(text) -> str:
    """Without the signs XML does not allow at all."""
    return escape(re.sub(r"[^\t\n\r\u0020-\uD7FF\uE000-\uFFFD]", "", str(text)))


HEADER = "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"
RIGHT, SHADE = '<w:jc w:val="right"/>', '<w:shd w:val="clear" w:color="auto" w:fill="E8EEF4"/>'


def _p(text: str, size: int, bold=False, right=False, after=60, keep=False) -> str:
    return (f'<w:p><w:pPr>{"<w:keepNext/>" if keep else ""}<w:spacing w:before="0" w:after="{after}"/>{RIGHT if right else ""}</w:pPr>'
            f'<w:r><w:rPr>{"<w:b/>" if bold else ""}<w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr><w:t xml:space="preserve">{_clean(text)}</w:t></w:r></w:p>')


PAGE, SIDE = 16838, 720  # A4 across, in twentieths of a point
BORDERS = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="A0A8B0"/>' for side in ("top", "left", "bottom", "right", "insideH", "insideV"))


def _word_table(t: Table) -> str:
    size = 14 if len(t.columns) > 11 else 16 if len(t.columns) > 8 else 18  # half points
    # text gets the room the amounts leave, by how long it is
    need = [max(len(said) // 2, 6 if kind == COUNT else 9, *(min(34, len(_said(r[i], kind))) for r in t.rows[:200]), 0) for i, (said, kind) in enumerate(t.columns)]
    whole = PAGE - 2 * SIDE
    widths = [max(500, whole * n // sum(need)) for n in need]

    def row(cells: list, head=False, strong=False) -> str:
        inside = "".join(f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>{SHADE if head else ""}</w:tcPr>'
                         f'{_p(said, size, bold=head or strong, right=kind in TO_THE_RIGHT, after=0)}</w:tc>' for w, said, (_, kind) in zip(widths, cells, t.columns, strict=True))
        return f'<w:tr><w:trPr><w:cantSplit/>{"<w:tblHeader/>" if head else ""}</w:trPr>{inside}</w:tr>'
    lines = [row([said for said, _ in t.columns], head=True)]
    lines += [row([_said(v, kind) for v, (_, kind) in zip(r, t.columns, strict=True)], strong=i in t.strong or i in t.heads) for i, r in enumerate(t.rows)]
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    return (f'{_p(t.title, 22, bold=True, keep=True)}<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{BORDERS}</w:tblBorders><w:tblLayout w:type="fixed"/>'
            f'<w:tblCellMar><w:left w:w="60" w:type="dxa"/><w:right w:w="60" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>{grid}</w:tblGrid>{"".join(lines)}</w:tbl>'
            f'{_p(t.note, 16) if t.note else ""}{_p("", 16)}')


OF_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def word(paper: Paper) -> bytes:
    main = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = _p(paper.title, 30, bold=True) + "".join(_p(s, 20) for s in paper.sub) + "".join(_word_table(t) for t in paper.tables)
    body += "".join(_p(n, 17) for n in [*paper.notes, *([paper.flag] if paper.flag else [])])
    page = f'<w:sectPr><w:pgSz w:w="{PAGE}" w:h="11906" w:orient="landscape"/><w:pgMar w:top="{SIDE}" w:right="{SIDE}" w:bottom="{SIDE}" w:left="{SIDE}" w:header="360" w:footer="360" w:gutter="0"/></w:sectPr>'
    if paper.mark:  # in the header, so that it is on every page
        page = page.replace("<w:sectPr>", f'<w:sectPr><w:headerReference xmlns:r="{OF_OFFICE}" w:type="default" r:id="rId2"/>')
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    kinds, links = "http://schemas.openxmlformats.org/package/2006/content-types", "http://schemas.openxmlformats.org/package/2006/relationships"
    styles = f'{head}<w:styles xmlns:w="{main}"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="20"/></w:rPr></w:rPrDefault></w:docDefaults></w:styles>'
    parts = {
        "[Content_Types].xml": f'{head}<Types xmlns="{kinds}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                               f'<Override PartName="/word/document.xml" ContentType="{DOCUMENT}.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>',
        "_rels/.rels": f'{head}<Relationships xmlns="{links}"><Relationship Id="rId1" Type="{OF_OFFICE}/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": f'{head}<Relationships xmlns="{links}"><Relationship Id="rId1" Type="{OF_OFFICE}/styles" Target="styles.xml"/></Relationships>',
        "word/styles.xml": styles,
        "word/document.xml": f'{head}<w:document xmlns:w="{main}"><w:body>{body}{page}</w:body></w:document>',
    }
    if paper.mark:
        parts["word/header1.xml"] = f'{head}<w:hdr xmlns:w="{main}"><w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:b/><w:color w:val="9AA3AF"/><w:spacing w:val="120"/><w:sz w:val="36"/></w:rPr><w:t>{_clean(paper.mark)}</w:t></w:r></w:p></w:hdr>'
        parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace("</Types>", f'<Override PartName="/word/header1.xml" ContentType="{HEADER}"/></Types>')
        parts["word/_rels/document.xml.rels"] = parts["word/_rels/document.xml.rels"].replace("</Relationships>", f'<Relationship Id="rId2" Type="{OF_OFFICE}/header" Target="header1.xml"/></Relationships>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


FILES = {"xlsx": (WORKBOOK, excel), "docx": (DOCUMENT, word)}
