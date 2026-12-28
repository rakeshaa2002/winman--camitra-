"""
The workbook of a return: plain .xlsx, without macros.

  Blank format       headings, help and the lists to choose from
  With my data       the same, filled with what is there: change it in Excel and bring it back
  Data only          to look through or to send on; of the quarter, or of the whole year

And a file that was brought in, once more, with each wrong cell in red and the reason beside it.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

from apps.core.exceptions import BusinessRuleError
from apps.gst.intake import sheets
from apps.imports.models import StagedImport
from apps.imports.staging import Reading, Unreadable

from .. import challans, deductions, demo, law, people
from ..models import SALARY, TdsReturn
from ..rights import masked
from . import columns
from .columns import KEEP, NO, Col, Words
from .run import CHALLAN, HEAD, ROW, SALARY_ROW, Line, item_of

HELP, LISTS, MARK = "Help", "Lists", "About this file"
READY = 300  # rows below the data that have the lists to choose from
LEAST = 3    # headings that must be known before a row counts as the row of the headings
HEAD_FILL, WRONG = "FFE8EEF4", "FFF8C9C4"
REASON = "What is wrong"


@dataclass
class Sheet:
    kind: str
    title: str
    columns: list[Col]
    rows: list[dict] = field(default_factory=list)
    note: str = ""


def names(ret: TdsReturn) -> dict[str, str]:
    return {CHALLAN: "Challan", ROW: "Deduction"}


def columns_for(ret: TdsReturn, kind: str) -> list[Col]:
    if kind == SALARY_ROW:
        from . import salary_book
        return salary_book.columns_of()
    return {CHALLAN: columns.for_challans, ROW: columns.for_deductions}[kind](ret) if kind in (CHALLAN, ROW) else []


def takes_salary(ret: TdsReturn) -> bool:
    return ret.purpose == SALARY and ret.quarter == 4


def refs_of(ret: TdsReturn) -> dict[int, str]:
    """Our numbers of the challans in a file: 1, 2, 3 in the order of the screen."""
    return {c.pk: str(n) for n, c in enumerate(challans.of_return(ret), 1)}


def sheets_of(ret: TdsReturn, filled: bool, full: bool, reading: bool = False) -> list[Sheet]:
    """reading: only to look at. Then a figure is a figure, and what is worked out is shown too."""
    title = names(ret)
    out = [Sheet(CHALLAN, title[CHALLAN], columns.for_challans(ret), note="One row for each challan. Give each a Challan ID of your own: the deductions name their challan by it."),
           Sheet(ROW, title[ROW], columns.for_deductions(ret), note="One row for each payment. Tax can be left blank: it is then worked out.")]
    if filled:
        refs = refs_of(ret)
        out[0].rows = [columns.of_challan(c, ret, refs[c.pk]) for c in challans.of_return(ret)]
        out[1].rows = [columns.of_deduction(r, refs.get(r.challan_id, "")) for r in deductions.of_return(ret)]
        if not full:
            for r in out[1].rows:
                r["pan"] = hide(r["pan"])
    if takes_salary(ret):
        from . import salary_book
        out += salary_book.sheets_of(ret, filled, full, reading)
    return out


def hide(pan: str) -> str:
    return masked(pan) if len(pan) == 10 and pan[5:9].isdigit() else pan


# ---------------------------------------------------------------- out

def make(ret: TdsReturn, what: str, *, full: bool = False, year: bool = False) -> tuple[str, bytes]:
    """what: blank, mine or only. full: with whole PANs, for who may see them."""
    from openpyxl import Workbook
    if what not in ("blank", "mine", "only"):
        raise BusinessRuleError("Pick one of the downloads.")
    book = Workbook()
    book.remove(book.active)
    form = law.form_of_year(ret.purpose, ret.fy).number
    if what == "only":
        returns_ = [r for r in ret.tan.returns.filter(purpose=ret.purpose, fy=ret.fy, superseded=False).select_related("tan__client").order_by("quarter")] if year else [ret]
        parts: dict[str, Sheet] = {}
        for r in returns_:
            for s in sheets_of(r, True, full, True):
                kept = parts.setdefault(s.title, Sheet(s.kind, s.title, [*([Col("quarter", "Quarter", "text", 9)] if year else []), *[c for c in s.columns if c.key != NO]]))
                kept.rows += [{**x, "quarter": f"Q{r.quarter}"} for x in s.rows]
        words = Words(ret)
        for s in parts.values():
            _write(book.create_sheet(s.title), s, words, None)
        name = f"{form} {ret.fy}{'' if year else f' Q{ret.quarter}'} - data"
    else:
        found, words, lists = sheets_of(ret, what == "mine", full), Words(ret), _Lists()
        _help(book.create_sheet(HELP), ret, found, form)
        for s in found:
            _write(book.create_sheet(s.title), s, words, lists)
        lists.write(book.create_sheet(LISTS))
        name = f"{form} {ret.fy} Q{ret.quarter} - {'format' if what == 'blank' else 'with data'}"
    if ret.tan.demo:
        for s in book:
            s.oddHeader.center.text = demo.SAID
    mark = book.create_sheet(MARK)
    for k, v in (("Form", form), ("TAN", ret.tan.tan if full else masked(ret.tan.tan)), ("Year", ret.fy), ("Quarter", "Year" if year else str(ret.quarter)), ("Return", str(ret.pk)), ("Made", "CA Mitra")):
        mark.append([k, v])
    mark.sheet_state = "hidden"
    if LISTS in book.sheetnames:
        book[LISTS].sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    return demo.called(f"{name}.xlsx", ret.tan.demo), out.getvalue()


def _put(sheet, row: int, column: int, value, bold=False, fill=""):
    """Text goes in as text, whatever it begins with: '=' in a name is not a formula."""
    from openpyxl.styles import Font, PatternFill
    cell = sheet.cell(row=row, column=column, value=value)
    if isinstance(value, str):
        cell.data_type = "s"
    if bold:
        cell.font = Font(bold=True)
    if fill:
        cell.fill = PatternFill("solid", fgColor=fill)
    return cell


FORMATS = {"date": "DD-MM-YYYY", "amount": "#,##0.00", "money": "#,##0.00", "rate": "0.####"}


def _write(sheet, s: Sheet, words: Words, lists: "_Lists | None", errors: dict | None = None):
    """errors: row number (from 0) -> {column: what is wrong}."""
    from openpyxl.styles import Alignment
    top = 1
    if s.note and lists is not None:
        _put(sheet, 1, 1, s.note)
        top = 2
    for i, c in enumerate(s.columns, 1):
        cell = _put(sheet, top, i, c.label + (" *" if c.needed and lists is not None else ""), True, HEAD_FILL)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.column_dimensions[sheets.letters(i - 1)].width = c.width
    if errors is not None:
        _put(sheet, top, len(s.columns) + 1, REASON, True, HEAD_FILL)
        sheet.column_dimensions[sheets.letters(len(s.columns))].width = 70
    sheet.freeze_panes = f"A{top + 1}"
    for n, r in enumerate(s.rows):
        wrong = (errors or {}).get(n, {})
        for i, c in enumerate(s.columns, 1):
            value = r.get(c.key)
            try:
                value = words.shown(c, value)
            except (ArithmeticError, ValueError):
                pass  # as it was typed: this is one of the wrong ones
            if value in ("", None) and c.key not in wrong:
                continue
            cell = _put(sheet, top + 1 + n, i, value, fill=WRONG if c.key in wrong else "")
            if c.kind in FORMATS and not isinstance(value, str):
                cell.number_format = FORMATS[c.kind]
        if wrong:
            _put(sheet, top + 1 + n, len(s.columns) + 1, "  ".join(wrong.values()))
    if lists is not None:
        last = top + len(s.rows) + READY
        for i, c in enumerate(s.columns):
            offered = words.options(c)
            if offered:
                lists.on(sheet, f"{sheets.letters(i)}{top + 1}:{sheets.letters(i)}{last}", c, offered)


class _Lists:
    """The lists behind the drop-downs, on a sheet of their own: Excel takes no long list in the rule itself."""

    def __init__(self):
        self.held: dict[tuple, int] = {}

    def on(self, sheet, cells: str, c: Col, offered: list[str]):
        from openpyxl.worksheet.datavalidation import DataValidation
        key = tuple(offered)
        n = self.held.setdefault(key, len(self.held))
        rule = DataValidation(type="list", formula1=f"'{LISTS}'!${sheets.letters(n)}$1:${sheets.letters(n)}${len(offered)}", allow_blank=True, showErrorMessage=False)
        rule.add(cells)
        sheet.add_data_validation(rule)

    def write(self, sheet):
        for key, n in self.held.items():
            for i, text in enumerate(key, 1):
                _put(sheet, i, n + 1, text)


def _help(sheet, ret: TdsReturn, found: list[Sheet], form: str):
    from openpyxl.styles import Alignment
    words = law.of_year(ret.fy).words
    sheet.column_dimensions["A"].width, sheet.column_dimensions["B"].width, sheet.column_dimensions["C"].width = 22, 30, 90
    _put(sheet, 1, 1, f"Form {form}, {words['year']} {ret.fy}, Quarter {ret.quarter}: {ret.tan.client.name}", True)
    row = 2
    for text in ("Fill the sheets and bring the file back under Import. Nothing is saved before you have looked through it there and pressed Save.",
                 "A blank cell leaves what is in CA Mitra as it is. In \"Replace all\" the file counts as a whole, and what is not in it is deleted.",
                 "Dates: day first, like 10-05-2026. Amounts: in rupees, with or without commas.",
                 "Challan ID joins the two sheets: give each challan an ID of your own (1, 2, 3 ...) and write that ID in each of its deductions.",
                 "The last column, CA Mitra no., tells which row of CA Mitra a line stands for. Leave it as it is, and leave it blank in new lines.",
                 "Columns with * are needed in a new line. Do not change the headings; their order does not matter."):
        _put(sheet, row, 1, text)
        row += 1
    row += 1
    for i, text in enumerate(("Sheet", "Column", "What goes in"), 1):
        _put(sheet, row, i, text, True, HEAD_FILL)
    kinds = {"date": "A date", "amount": "An amount", "money": f"An amount. \"{KEEP}\": it stays as it is", "rate": "A percentage", "yes": "Yes or No", "listed": "Pick from the list", "choice": "Pick from the list", "payee_kind": "Pick from the list", "digits": "Digits only"}
    for s in found:
        for c in s.columns:
            row += 1
            _put(sheet, row, 1, s.title)
            _put(sheet, row, 2, c.label + (" *" if c.needed else ""))
            _put(sheet, row, 3, ". ".join(x for x in (kinds.get(c.kind, ""), c.hint) if x)).alignment = Alignment(wrap_text=True)


# ---------------------------------------------------------------- in

def is_ours(found: dict[str, list[list[str]]]) -> bool:
    """Our own workbook, or one with the same sheets."""
    return MARK in found or {"challan", "deduction"} <= {sheets.plain(k) for k in found}


def about(found: dict) -> dict[str, str]:
    return {r[0]: r[1] for r in found.get(MARK, []) if len(r) > 1}


def read(imp: StagedImport, ret: TdsReturn, found: dict[str, list[list[str]]]) -> Reading:
    said = about(found)
    form = law.form_of_year(ret.purpose, ret.fy).number
    if said:
        if said.get("Quarter") == "Year":
            raise Unreadable("This file has the data of the whole year, to look at. Download \"Format with my data\" of one quarter, change that and bring it back.")
        if (said.get("Form"), said.get("Year"), said.get("Quarter")) != (form, ret.fy, str(ret.quarter)):
            raise Unreadable(f"This file was made for Form {said.get('Form')}, {said.get('Year')}, Quarter {said.get('Quarter')}. Open that return and import it there.")
        if said.get("TAN", "")[-4:] != ret.tan.tan[-4:] or (people.HIDDEN not in said.get("TAN", "") and said.get("TAN") != ret.tan.tan) or (said.get("Return", "").isdigit() and _of_other(said, ret)):
            raise Unreadable("This file was made for another TAN. Open the return of that TAN and import it there.")
    lines, tables, where, unknown = [], [], {}, []
    wanted = {sheets.plain(v): k for k, v in names(ret).items()}
    for kind, title in _sheets_of(found, wanted, unknown).items():
        rows = found[title]
        cols = columns.for_challans(ret) if kind == CHALLAN else columns.for_deductions(ret)
        got = table(title, rows, cols, kind, where, unknown)
        tables.append(kind)
        lines += got
    if takes_salary(ret):
        from . import salary_book
        more = salary_book.read(ret, found, where, unknown)
        if more is not None:
            tables.append(SALARY_ROW)
            lines += more
    if not lines:
        raise Unreadable("There are no rows in this file. The sheets are called Challan and Deduction, with the headings of the format in one row.")
    return Reading(items=[item_of(x) for x in lines], facts={"layout": {"tables": tables, "columns": where, "unknown": unknown, "file": "book"}})


def _sheets_of(found: dict, wanted: dict[str, str], unknown: list) -> dict[str, str]:
    """{kind: name of its sheet}. "Challans" is taken for "Challan", but only where no sheet has the very name: one sheet for each kind, never two."""
    out = {wanted[sheets.plain(t)]: t for t in reversed(found) if sheets.plain(t) in wanted}
    for t in found:
        kind = wanted.get(sheets.plain(t).removesuffix("s"))
        if kind and t != out.setdefault(kind, t):
            unknown.append(f"Sheet {t[:60]}")
    return {k: out[k] for k in wanted.values() if k in out}


def _of_other(said: dict, ret: TdsReturn) -> bool:
    other = TdsReturn.objects.filter(pk=int(said["Return"])).values_list("tan_id", flat=True).first()
    return other is not None and other != ret.tan_id


def table(title: str, rows: list[list[str]], cols: list[Col], kind: str, where: dict, unknown: list, start: int = 0) -> list[Line]:
    """The lines of one sheet, by its headings."""
    known = columns.by_heading(cols)
    clear = lambda h: sheets.plain(str(h).replace("*", ""))
    at = sheets.find_headings(rows, lambda h: clear(h) in known, min(LEAST, len(cols)))
    if at is None:
        if any(any(r) for r in rows):
            raise Unreadable(f"Sheet {title}: no row with the headings was found. Take the headings of the blank format.")
        return []
    place: dict[str, int] = {}
    for i, h in enumerate(rows[at]):
        c = known.get(clear(h))
        if c and c.key not in place:
            place[c.key] = i
        elif h.strip() and clear(h) != clear(REASON):
            unknown.append(f"{title}: {h.strip()[:60]}")
    where[title] = {"head": at + 1, "columns": place}
    out: list[Line] = []
    for n, r in enumerate(rows[at + 1:], at + 2):
        cells = {k: r[i].strip() if i < len(r) else "" for k, i in place.items()}
        if not any(v for k, v in cells.items() if k != NO):
            continue
        last = out[-1] if out else None
        if kind == CHALLAN and last and cells.get("id") and cells["id"] == last.cells.get("id") and not cells.get("date") and cells.get("code"):
            _further_code(last, cells)
            continue
        out.append(Line(f"{kind}{start + len(out) + 1}", cells, [title, n]))
    return out


def _further_code(first: Line, cells: dict):
    """A challan with several payment codes, one below the other: the first line has the first of them and its tax."""
    c = first.cells
    if ":" not in c.get("code", "") and c.get("code"):
        c["code"] = f"{c['code']}: {c.get('tax') or 0}"
    c["code"] = "; ".join(x for x in (c.get("code"), f"{cells['code']}: {cells.get('tax') or 0}") if x)
    try:
        c["tax"] = str(sum((sheets.number(p.partition(":")[2]) or 0 for p in c["code"].split(";")), 0))
    except ValueError:
        pass  # said with the cell


# ---------------------------------------------------------------- back, with its wrong cells in red

def marked(imp: StagedImport, raw: bytes) -> tuple[str, bytes]:
    """The user's own file with the wrong cells in red and a last column that says why; a file that is no workbook as one of ours."""
    layout = imp.layout or {}
    wrong = [(i.data["at"], i.data["errors"]) for i in imp.items.all() if i.data.get("errors") and not i.dropped]
    name = imp.original_name.rpartition(".")[0] or imp.original_name
    if sheets.is_workbook(raw) and layout.get("columns"):
        return f"{name} - to correct.xlsx", _in_place(raw, layout["columns"], wrong)
    from openpyxl import Workbook
    ret, book = imp.tds_ret, Workbook()
    book.remove(book.active)
    if ret is None:
        raise BusinessRuleError("There is nothing to mark in this file.")
    words = Words(ret)
    for kind, title in {**names(ret), SALARY_ROW: "Salary"}.items():
        items = [i for i in imp.items.all() if i.group == kind]
        if not items:
            continue
        s = Sheet(kind, title, columns_for(ret, kind), [i.data["cells"] for i in items])
        _write(book.create_sheet(title), s, words, None, {n: i.data["errors"] for n, i in enumerate(items) if i.data.get("errors")})
    for i in imp.items.all():
        if i.group == HEAD and not book.sheetnames:
            raise BusinessRuleError("There is nothing to mark in this file.")
    out = io.BytesIO()
    book.save(out)
    return f"{name} - to correct.xlsx", out.getvalue()


def _in_place(raw: bytes, where: dict, wrong: list) -> bytes:
    from openpyxl import load_workbook
    from openpyxl.styles import PatternFill
    book = load_workbook(io.BytesIO(raw))
    ends = {title: book[title].max_column + 1 for title in where if title in book.sheetnames}
    for title, at in ends.items():
        head = where[title]["head"]
        if str(book[title].cell(row=head, column=at - 1).value or "") == REASON:  # a file that was marked before
            ends[title] = at = at - 1
            for r in range(head + 1, book[title].max_row + 1):
                book[title].cell(row=r, column=at).value = None
        _put(book[title], head, at, REASON, True, HEAD_FILL)
        book[title].column_dimensions[sheets.letters(at - 1)].width = 70
    said: dict[tuple, dict] = {}
    for at, errors in wrong:
        for key, message in errors.items():
            title, row, column = key.split("|") if key.count("|") == 2 else (*(at if len(at) > 1 else ("", 0)), key)  # the row of an employee can be wrong on another sheet
            said.setdefault((title, int(row)), {})[column] = message
    for at, errors in said.items():
        if at[0] not in ends:
            continue
        sheet, row, place = book[at[0]], at[1], where[at[0]]["columns"]
        for key in errors:
            if key in place:
                sheet.cell(row=row, column=place[key] + 1).fill = PatternFill("solid", fgColor=WRONG)  # the value stays, a formula too
        _put(sheet, row, ends[at[0]], "  ".join(errors.values()))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
