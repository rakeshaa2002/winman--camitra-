"""PDFs of the workspace: an empty form to fill by hand, and PDFs that are joined into one."""
from __future__ import annotations

import io

from django.db import transaction

from apps.core.exceptions import BusinessRuleError

from .. import deductor, draft, law, reports
from . import files

MOST_FILES, MOST_BYTES = 200, 60 * 1024 * 1024


class _Thrown(Exception):
    pass


def blank(fy: str, purpose: str, user) -> tuple[str, bytes]:
    """The paper of a return that has nothing in it. The return is made for this moment only."""
    made: list[bytes] = []
    try:
        with transaction.atomic():
            ret = files.ret_of(files.start(user, fy, empty=True), purpose, 1)
            paper = reports.make(ret, "draft")
            _all_boxes(ret, paper)
            paper.mark = ""
            paper.title, paper.sub = f"Form {law.form_of_year(purpose, fy).number}, {fy}", [law.form_of_year(purpose, fy).title]
            paper.notes = ["An empty form, to write on. The return itself is filed online."]
            for t in paper.tables:
                if len(t.columns) > 3:
                    t.rows, t.note = [["" for _ in t.columns] for _ in range(6)], ""
            made.append(reports.as_file(paper, "pdf")[2])
            raise _Thrown
    except _Thrown:
        pass
    return f"Form {law.form_of_year(purpose, fy).number} {fy} blank.pdf", made[0]


def _all_boxes(ret, paper):
    """The draft leaves out what is empty. An empty form has every box, and a page for the payments of a challan."""
    words = law.of_year(ret.fy).words
    for part, boxes in zip([t for t in paper.tables if t.title[:2] in ("2.", "3.")], deductor.boxes(ret.law, ret.tan.deductor_type), strict=False):
        part.rows = [[b.label, ""] for b in boxes]
    paper.tables.append(draft._annexure(ret, 1, None, [], lambda x: x, words))
    paper.tables[-1].title = "5.1 Annexure for challan 1"


def joined(given: list) -> bytes:
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import PyPdfError
    if len(given) < 2:
        raise BusinessRuleError("Choose two or more PDF files.")
    if len(given) > MOST_FILES or sum(f.size for f in given) > MOST_BYTES:
        raise BusinessRuleError(f"At most {MOST_FILES} files, and 60 MB together.")
    out = PdfWriter()
    for f in given:
        try:
            book = PdfReader(io.BytesIO(f.read()))
            if book.is_encrypted:
                raise BusinessRuleError(f"{f.name} has a password. Save it without the password first.", code="password")
            for page in book.pages:
                out.add_page(page)
        except (PyPdfError, ValueError, KeyError) as exc:
            raise BusinessRuleError(f"{f.name} is not a PDF that can be read.") from exc
    held = io.BytesIO()
    out.write(held)
    return held.getvalue()
