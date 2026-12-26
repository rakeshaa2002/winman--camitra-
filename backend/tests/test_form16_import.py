"""Form 16 import: parse the specimen, passwords, review gate, posting into the sheet."""
import io
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.computation.engine import Engine
from apps.computation.models import ComputationRow
from apps.core.exceptions import BusinessRuleError
from apps.imports import parser
from apps.imports import staging as imp
from apps.imports import form16, form26as  # noqa: F401  (register the importers)
from apps.imports.models import Form26ASEntry

SPECIMEN = Path(__file__).resolve().parent.parent / "apps" / "imports" / "tests_fixtures" / "form16_specimen.pdf"
D = Decimal


@pytest.fixture(autouse=True)
def media_tmp(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def _pdf(raw=None, name="form16.pdf"):
    return SimpleUploadedFile(name, raw or SPECIMEN.read_bytes(), content_type="application/pdf")


def _encrypted(password: str) -> bytes:
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    for p in PdfReader(str(SPECIMEN)).pages:
        w.add_page(p)
    w.encrypt(password)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_parser_reads_specimen():
    r = parser.parse_pdf(SPECIMEN.read_bytes(), [])
    f = {x.key: x for x in r["fields"]}
    assert r["is_traces"]
    assert r["employee_pan"] == "ABCPM4821K" and r["tan"] == "BLRD09421A" and r["assessment_year"] == "2026-27"
    assert f["s17_1"].value == "1500000.00" and f["s17_2"].value == "15000.00"
    assert f["gross_total"].value == "1515000.00" and f["income_chargeable"].value == "1437500.00"
    assert f["ded_16ia"].value == "75000.00" and f["ded_16iii"].value == "2500.00"
    assert f["tds_total"].value == "110000.00"
    assert f["employer_regime"].value == "new"  # "opting out of 115BAC(1A)? No"
    assert f["employer_name"].value == "DECCAN ANALYTICS PRIVATE LIMITED"
    assert f["s17_1"].page == 1 and len(f["s17_1"].bbox) == 4
    assert f["s17_1"].confidence >= parser.PRE_TICK
    assert [q["deducted"] for q in r["quarters"]] == ["27500.00"] * 4


def test_cross_check_failure_lowers_confidence():
    lines = parser.lines_from_text("PART B\n(a) Salary as per provisions contained in section 17(1) 1000.00\n"
                                   "(b) Value of perquisites under section 17(2) 0.00\n(c) Profits in lieu of salary under section 17(3) 0.00\n"
                                   "(d) Total 9999.00\n")
    r = parser.parse_lines(lines)
    f = {x.key: x for x in r["fields"]}
    assert f["gross_total"].confidence < parser.PRE_TICK and "cross-check failed" in f["gross_total"].method


def test_upload_matches_client_and_post(firm, preparer, client_meera):
    [i] = imp.upload(firm, [_pdf()])
    assert i.status == "parsed" and i.client == client_meera and i.ay == "2026-27"
    assert i.page_images and i.page_images[0]["page"] == 1
    assert all(f.accepted for f in i.items.all())
    # Explicitly unticking without dropping still blocks commit until reviewed or left out
    imp.update_items(i, [{"key": "s17_1", "accepted": False}])
    with pytest.raises(BusinessRuleError) as exc:
        imp.commit(i, preparer)
    assert exc.value.code == "unreviewed"
    imp.update_items(i, [{"key": "s17_1", "accepted": True}])
    i = imp.commit(i, preparer)
    assert i.status == "posted"
    comp = i.computation
    assert comp.filing_regime == "new" and comp.employer_regime == "new"
    row = ComputationRow.objects.get(computation=comp, sheet_node__key="sal_form16")
    assert row.source == "F16" and row.document.document_type == "FORM_16"
    assert i.block_row.meta["tan"] == "BLRD09421A"
    r = Engine(comp).run()
    assert r.total("salaries") == D(1440000)
    assert r.total("tds_tcs") == D(110000)
    assert r.total("balance_payable") == D(-10160)


def test_import_never_changes_filing_regime(firm, preparer, make_comp):
    comp = make_comp("old")
    [i] = imp.upload(firm, [_pdf()])
    imp.update_items(i, [{"key": f.key, "accepted": True} for f in i.items.all()])
    imp.commit(i, preparer)
    comp.refresh_from_db()
    assert comp.filing_regime == "old" and comp.employer_regime == "new"


def test_correction_is_marked_and_second_import_reuses_block(firm, preparer, client_meera):
    [a] = imp.upload(firm, [_pdf()])
    imp.update_items(a, [{"key": "s17_2", "value": "16,000"}])
    f = a.items.get(key="s17_2")
    assert f.value == "16000.00" and f.corrected and f.accepted
    imp.update_items(a, [{"key": x.key, "accepted": True} for x in a.items.all()])
    a = imp.commit(a, preparer)
    [b] = imp.upload(firm, [_pdf()])
    imp.update_items(b, [{"key": x.key, "accepted": True} for x in b.items.all()])
    b = imp.commit(b, preparer)
    assert b.block_row_id == a.block_row_id  # same TAN: same employer block, Form 16 replaced, not duplicated
    assert ComputationRow.objects.filter(computation=b.computation, sheet_node__key="sal_form16").count() == 1


def test_password_pan_plus_dob(firm, preparer, client_meera):
    raw = _encrypted("ABCPM4821K15061988")
    [i] = imp.upload(firm, [_pdf(raw, "f16.pdf")])
    assert i.status == "needs_password"
    i = imp.set_client(i, client_meera)
    assert i.status == "parsed" and i.password_used == "auto"
    [j] = imp.upload(firm, [_pdf(raw, "ABCPM4821K_2026.pdf")])  # PAN in the file name finds the client
    assert j.status == "parsed"


def test_manual_password(firm, preparer, client_meera):
    raw = _encrypted("secret-123")
    [i] = imp.upload(firm, [_pdf(raw)])
    assert i.status == "needs_password"
    with pytest.raises(BusinessRuleError):
        imp.update_items(i, [{"key": "nope", "value": "1"}])
    i = imp.retry_password(i, "wrong")
    assert i.status == "needs_password"
    i = imp.retry_password(i, "secret-123")
    assert i.status == "parsed" and i.password_used == "manual"


def test_unmatched_pan(firm, preparer):
    [i] = imp.upload(firm, [_pdf()])
    assert i.status == "unmatched" and "ABCPM4821K" in i.error


def test_26as_text_import(client_meera, preparer):
    text = ("1^DECCAN ANALYTICS PRIVATE LIMITED^BLRD09421A^1515000.00^110000.00^110000.00\n"
            "^1^192^31-Mar-2026^F^03-Apr-2026^-^378750.00^27500.00^27500.00\n"
            "2^STATE BANK OF INDIA^MUMS12345B^40000.00^4000.00^4000.00\n"
            "^1^194A^31-Mar-2026^F^07-Apr-2026^-^40000.00^4000.00^4000.00\n")
    [i] = imp.upload(client_meera.firm, [], client_meera, "2026-27", text=text)
    assert i.kind == "26AS" and i.status == "parsed", i.error
    i = imp.commit(i, preparer)
    rows = list(Form26ASEntry.objects.filter(client=client_meera))
    assert [(r.tan, r.tds_deposited) for r in rows] == [("BLRD09421A", D(110000)), ("MUMS12345B", D(4000))]
    assert [r.section for r in rows] == ["192", "194A"]
    assert Form26ASEntry.objects.filter(client=client_meera).count() == 2
