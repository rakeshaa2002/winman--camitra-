"""
"Footnotes / Pending issues" of a period: what somebody wrote beside the return. Footnotes first, then what is still open,
each with its number. A pending issue is cleared, not deleted, and who cleared it and when stays with it.

What the software itself finds (screens.issues) is not in here: that goes away by itself when it is put right.
"""
from __future__ import annotations

import io

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import entries
from .models import GstRegistration, GstRemark
from .periods import Period

LONG = GstRemark._meta.get_field("text").max_length


def _of(reg: GstRegistration, period: Period):
    return GstRemark.objects.filter(registration=reg, period_start=period.start, period_end=period.end)


def as_json(r: GstRemark) -> dict:
    return {"id": r.id, "kind": r.kind, "number": r.number, "text": r.text, "at": r.created_at, "by": r.created_by.username if r.created_by_id else "",
            "cleared_at": r.cleared_at, "cleared_by": r.cleared_by.username if r.cleared_by_id else ""}


def shown(reg: GstRegistration, period: Period) -> dict:
    held = [as_json(r) for r in _of(reg, period).select_related("created_by", "cleared_by")]
    return {"period": period.label, "on": period.end, "type": period.type, "footnotes": [r for r in held if r["kind"] == GstRemark.FOOTNOTE], "pending": [r for r in held if r["kind"] == GstRemark.PENDING]}


def workbook(reg: GstRegistration, period: Period) -> bytes:
    """The two blocks of the window, a sheet for each."""
    from openpyxl import Workbook

    from .intake.workbook import _put
    held, book = shown(reg, period), Workbook()
    book.remove(book.active)
    for title, of, heads in (("Footnotes", "footnotes", ("Sl.No.", "Footnotes")), ("Pending issues", "pending", ("Sl.No.", "Pending issues", "Cleared by", "Cleared on"))):
        sheet = book.create_sheet(title)
        _put(sheet, 1, 1, f"{title} of {reg.gstin}, {period.label}", bold=True)
        for i, head in enumerate(heads, 1):
            _put(sheet, 3, i, head, bold=True)
        for at, r in enumerate(held[of], 4):
            day = timezone.localtime(r["cleared_at"]).date() if r["cleared_at"] else ""
            for i, value in enumerate((r["number"], r["text"], r["cleared_by"], day)[:len(heads)], 1):
                _put(sheet, at, i, value)
            if day:
                sheet.cell(row=at, column=4).number_format = "dd-mm-yyyy"
        sheet.column_dimensions["B"].width = 90
        sheet.column_dimensions["C"].width = sheet.column_dimensions["D"].width = 16
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def counts(reg: GstRegistration, period: Period) -> dict:
    """For the line of the screen."""
    held = list(_of(reg, period).values_list("kind", "cleared_at"))
    return {"footnotes": sum(k == GstRemark.FOOTNOTE for k, _ in held), "pending": sum(k == GstRemark.PENDING for k, _ in held), "open": sum(k == GstRemark.PENDING and at is None for k, at in held)}


def _text(value) -> str:
    text = entries.writable(str(value or "")).strip()
    if not text:
        raise BusinessRuleError("Write something first.")
    if len(text) > LONG:
        raise BusinessRuleError(f"Up to {LONG} letters. Write the rest as another line.")
    return text


@transaction.atomic
def add(reg: GstRegistration, period: Period, kind: str, text) -> GstRemark:
    if kind not in dict(GstRemark.KINDS):
        raise BusinessRuleError(f"kind: {', '.join(k for k, _ in GstRemark.KINDS)}.")
    text = _text(text)
    GstRegistration.objects.select_for_update().get(pk=reg.pk)  # two at once would take the same number
    last = _of(reg, period).filter(kind=kind).aggregate(n=Max("number"))["n"] or 0
    return GstRemark.objects.create(firm=reg.firm, registration=reg, period_type=period.type, period_start=period.start, period_end=period.end, kind=kind, number=last + 1, text=text)


@transaction.atomic
def change(remark: GstRemark, data: dict, user) -> GstRemark:
    """{text} or {cleared: true or false}"""
    remark = GstRemark.objects.select_for_update().get(pk=remark.pk)
    if "text" in data:
        if remark.cleared_at:
            raise BusinessRuleError("It is cleared. Open it again before changing it.")
        remark.text = _text(data["text"])
    if "cleared" in data:
        if remark.kind != GstRemark.PENDING:
            raise BusinessRuleError("Only a pending issue is cleared.")
        if bool(data["cleared"]) != (remark.cleared_at is not None):  # cleared twice: the first one stays on it
            remark.cleared_at, remark.cleared_by = (timezone.now(), user) if data["cleared"] else (None, None)
    remark.save()
    return remark


def remove(remark: GstRemark):
    if remark.cleared_at:
        raise BusinessRuleError("It was cleared, so it stays on record. Open it again first if it was a mistake.")
    remark.delete()
