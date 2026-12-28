"""
Reports of TDS work on paper: to read, to print, as Excel, as Word and as PDF. The format is the one the GST papers have.
Each figure comes from the function that fills the screen. A report that is saved is a version of its own and never changes again.
PANs are masked: a report goes to people outside the firm.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from decimal import Decimal

from apps.core import clock, paper_pdf
from apps.core.exceptions import BusinessRuleError
from apps.gst import paper_files
from apps.gst.entries import writable
from apps.gst.paper import AMOUNT, COUNT, DATE, NUMBER, TEXT, Paper, Table

from . import checks, demo, draft, interest, law, returns
from .correct.paper import changes
from .models import SALARY, TCS, TdsFile, TdsReturn
from .rights import masked

ZERO = Decimal(0)
KEPT_AS = "xlsx"
RESULT = {checks.SHORT: "Short", checks.EXCESS: "Excess", checks.RIGHT: "Right", checks.BY_HAND: "Check by hand"}


def head(ret: TdsReturn, title: str) -> tuple[str, list[str]]:
    form, words, tan = law.form_of_year(ret.purpose, ret.fy), law.of_year(ret.fy).words, ret.tan
    return f"{title}: Form {form.number}, Q{ret.quarter} {ret.fy}", [f"{tan.client.name}{', ' + tan.branch if tan.branch else ''}. TAN {masked(tan.tan)}", f"{form.title}. {words['year']} {ret.fy}, {returns.period_of(ret.fy, ret.quarter).label}"]


def before_filing(ret: TdsReturn) -> Paper:
    got, code = checks.report(ret), law.of_year(ret.fy).words["code"]
    title, sub = head(ret, "Check before filing")
    tables = []
    if ret.purpose != SALARY:
        t = Table("Tax deducted against tax due", [("Name", TEXT), ("PAN", TEXT), (code, TEXT), ("Amount", AMOUNT), ("Rate used %", NUMBER), ("Deducted", AMOUNT), ("Rate due %", NUMBER), ("Tax due", AMOUNT), ("Short", AMOUNT), ("Excess", AMOUNT),
                                                   ("Result", TEXT), ("How", TEXT)])
        for x in got["deductions"]:
            t.add(x["name"], x["pan"], x["code"], x["amount"], x["rate_used"], x["tax"], x["rate_due"], x["tax_due"], max(x["short"], ZERO), max(-x["short"], ZERO), RESULT[x["result"]], ". ".join(s for s in (x["why"], x["note"]) if s))
        tables.append(t.total())
    elif got["employees"]:
        t = Table("Tax of the year against tax deducted", [("Employee", TEXT), ("PAN", TEXT), ("Total income", AMOUNT), ("Tax of the year", AMOUNT), ("Deducted here", AMOUNT), ("Other TDS", AMOUNT), ("Short", AMOUNT), ("Excess", AMOUNT), ("Result", TEXT), ("Note", TEXT)])
        for x in got["employees"]:
            t.add(x["name"], x["pan"], x["income"], x["tax_due"], x["tax"], x["elsewhere"], max(x["short"], ZERO), max(-x["short"], ZERO), RESULT[x["result"]], x["note"])
        tables.append(t.total())
    t = Table("Challans against their deductions", [("No.", COUNT), ("Date", DATE), ("BSR code", TEXT), ("Serial no.", TEXT), (code, TEXT), ("Deposited", AMOUNT), ("Deductions", AMOUNT), ("Short", AMOUNT), ("Not used", AMOUNT), ("Check with the bank", TEXT)])
    for x in got["challans"]:
        t.add(x["no"], x["date"], x["bsr"], x["serial_no"], x["code"], x["deposited"], x["used"], max(x["short"], ZERO), max(-x["short"], ZERO), x["check_label"])
    if len(t.rows) > 1:
        t.add("", "", "", "", "Total", *(sum((r[i] for r in t.rows), ZERO) for i in range(5, 9)), strong=True)
    tables.append(t)
    t = Table("PANs that need a look", [("Name", TEXT), ("PAN", TEXT), ("State", TEXT), ("Name in the records", TEXT), ("Checked on", DATE), ("Rows", COUNT), ("Note", TEXT)])
    for x in got["pans"]:
        t.add(x["name"], x["pan"], x["said"], x["check_name"], x["checked_at"].date() if x["checked_at"] else None, x["rows"], x["note"])
    tables.append(t)
    return Paper(title, sub, tables, [n for n in (got["note"], f"As on {clock.today():%d-%m-%Y}.") if n], apart=True)


def interest_report(ret: TdsReturn) -> Paper:
    got, words = interest.report(ret), law.of_year(ret.fy).words
    title, sub = head(ret, "Interest and late fee")
    t = Table(f"Interest, section {words['late_interest']}", [("Name", TEXT), (words["code"], TEXT), ("Amount", AMOUNT), ("Paid or credited", DATE), ("Deducted", DATE), ("Deposited", DATE), ("Tax", AMOUNT), ("Months late: payment", COUNT), ("Late payment", AMOUNT),
                                                            ("Months late: deduction", COUNT), ("Late deduction", AMOUNT), ("Total, date to date", AMOUNT), ("Total, by the department", AMOUNT), ("Paid with challans", AMOUNT), ("Still to pay", AMOUNT)])
    for x in got["lines"]:
        a = x["actual"]
        t.add(x["name"], x["code"], x["amount"], x["paid_on"], x["deducted_on"], x["deposited_on"], x["tax"], a["payment_months"], a["payment"], a["deduction_months"], a["deduction"], a["total"], x["department"]["total"], x["paid"], x["left"])
    if len(t.rows) > 1:
        t.total()
        for i in (7, 9):
            t.rows[-1][i] = ""  # months of different people are not added up
    fee = interest.late_fee(ret)
    f = Table(f"Late fee, section {words['late_fee']}", [("Last day", DATE), ("Filed on" if fee["filed"] else "If filed on", DATE), ("Days late", COUNT), ("A day", AMOUNT), ("Tax in the statement", AMOUNT), ("Fee", AMOUNT), ("Paid", AMOUNT), ("Still to pay", AMOUNT)], note=fee["note"])
    f.add(fee["due"], fee["on"], fee["days"], fee["per_day"], fee["tax"], fee["fee"], fee["paid"], fee["left"])
    by = "each calendar month that is touched, as the department counts" if got["by"] == "department" else "from date to date"
    notes = [got["note"], f"What is still to pay goes by {by}. A part of a month counts as a month.", f"As on {got['as_on']:%d-%m-%Y}." + (f" {got['open']} deductions have no challan yet: their interest runs on until they are paid." if got["open"] else "")]
    return Paper(title, sub, [t, f], [n for n in notes if n])


PAPERS: dict[str, Callable[..., Paper]] = {"check": before_filing, "interest": interest_report, "draft": draft.paper, "changes": changes}
WITH_NUMBERS = ("draft", "changes")  # these can be asked for with the whole PANs


def make(ret: TdsReturn, kind: str, full: bool = False) -> Paper:
    if kind not in PAPERS:
        raise BusinessRuleError("There is no such report.", status_code=404)
    return demo.stamp(_told(ret.purpose, PAPERS[kind](ret, full=True) if full and kind in WITH_NUMBERS else PAPERS[kind](ret)), [ret.tan.demo])


def _told(purpose: str, paper: Paper) -> Paper:
    """The headings and notes in the words of a TCS return. Names and other figures of the rows stay as they are."""
    if purpose == TCS:
        said = lambda text: law.told(TCS, text)
        paper.title, paper.sub, paper.notes = said(paper.title), [paper.sub[0], *map(said, paper.sub[1:])], [said(n) for n in paper.notes]
        for t in paper.tables:
            t.title, t.note, t.columns = said(t.title), said(t.note), [(said(c[0]), *c[1:]) for c in t.columns]
    return paper


FILES = {**paper_files.FILES, "pdf": (paper_pdf.CONTENT, paper_pdf.pdf)}  # the papers of GST come as Excel and Word only


def as_file(paper: Paper, ending: str) -> tuple[str, str, bytes]:
    """(name, content type, content)"""
    if ending not in FILES:
        raise BusinessRuleError(f"as: {', '.join(FILES)}.")
    content_type, write = FILES[ending]
    return demo.called(writable(paper_files.name_of(paper, "TDS", ending)), demo.is_demo(paper)), content_type, write(paper)


# ---------------------------------------------------------------- files that are kept

def keep_file(tan, kind: str, name: str, content: bytes, ret: TdsReturn | None = None, *, made_here: bool = True, note: str = "", group: str = "") -> TdsFile:
    """group: files of one sort count their versions together."""
    earlier = TdsFile.objects.filter(tan=tan, ret=ret, kind=kind, **({"note": group} if group else {})).count()
    return TdsFile.objects.create(firm=tan.firm, tan=tan, ret=ret, kind=kind, name=name[:160], content=content, size=len(content), sha256=hashlib.sha256(content).hexdigest(), version=earlier + 1, made_here=made_here, note=note or group)


def keep(ret: TdsReturn, kind: str, full: bool = False) -> TdsFile:
    paper = make(ret, kind, full)
    name, _, content = as_file(paper, draft.KEPT_AS if kind == "draft" else KEPT_AS)
    return keep_file(ret.tan, "DRAFT" if kind == "draft" else "REPORT", name, content, ret, group="" if kind == "draft" else paper.title.split(":")[0])


def file_json(f: TdsFile) -> dict:
    return {"id": f.pk, "kind": f.kind, "kind_label": f.get_kind_display(), "name": f.name, "size": f.size, "version": f.version, "note": f.note, "at": f.created_at, "by": str(f.created_by or "")}
