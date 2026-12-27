"""
The checks that can run here, before anything leaves this computer.

The portal checks an upload later: its answer takes up to a quarter of an hour, and the report of what was wrong longer
still. Each mistake found here saves that round trip. So everything that can be known without the portal is asked first:

  each row again, as it stands now (a rate, a state or a limit may have been changed since it was typed)
  a document number that an earlier period has too. Only software that keeps every period of a client can say that before
    the portal does, and it names the return the number was reported in
  amendments: every rate of the original restated, an original amended once only, both halves of a correction
  for GSTR-3B: no more credit used than there is, no more than the tax, and no GSTR-1A of the period left unfiled

findings() only looks. What is done with the result (the state of the return, the record that is kept and opened) is in
lifecycle.validate().
"""
from __future__ import annotations

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import amend, entries, figures, forms, history, hsn
from .models import DELETING, FORM_NAMES, GstReturn, PortalRow
from .reading import reading

FAILED = "Validation failed! The errors are exported and kept open. Please correct the errors and then re-generate the return."
COLUMNS = ["Schedule", "Row", "Error", "What to do"]
ONCE_A_YEAR = "The portal takes a number only once in a financial year."


def _schedule(ret: GstReturn, row) -> str:
    from .drift import _belongs
    sched = next((s for s in forms.OF_FORM.get(ret.form, []) if any(g.table == row.TABLE and _belongs(row, g) for g in s.grids)), None)
    return forms.label(ret.form, sched.key, ret.period) if sched else row.TABLE


def _said(schedule: str, row: str, text: str, do: str, code: str = "") -> dict:
    return {"schedule": schedule, "row": row, "text": text, "do": do, "code": code}


def _used_before(ret: GstReturn, row) -> list[dict]:
    """A number of this return that another document of the GSTIN has too, with the return it was reported in."""
    what, out = entries.WHAT[row.TABLE], []
    for other in history.used_before(ret.registration, row.doc_no, row.doc_date, but_not=row.pk, table=row.TABLE):
        if history.same_document(row, other):
            continue
        if other.ret_id == ret.id and type(other) is type(row) and getattr(other, "counterparty_gstin", "") == getattr(row, "counterparty_gstin", ""):
            continue  # one more rate of the same document is not another document
        where = "this return" if other.ret_id == ret.id else f"{other.ret}, {'filed on ' + format(other.ret.filed_on, '%d-%m-%Y') if other.ret.filed_on else 'which is not filed yet'}"
        out.append(_said(_schedule(ret, row), entries.said_key(row), f"{what} No. {row.doc_no} is used already in {where}: {entries.said_key(other)}, dated {other.doc_date:%d-%m-%Y}. {ONCE_A_YEAR}",
                         f"Give this {what.lower()} another number, or delete it if it is the same {what.lower()} entered twice." + (f" If it corrects what was filed, enter it as an amendment with Original {what} No. and Date." if other.ret.filed_on else ""), "used_before"))
    return out


def _of_rows(ret: GstReturn) -> tuple[list[dict], list[dict]]:
    errors, warnings = [], []
    for model in entries.tables_of(ret):
        mine = model.objects.filter(ret=ret).exclude(portal_state=DELETING)
        for row in (mine.prefetch_related("lines") if model.HAS_LINES else mine):
            where, name = _schedule(ret, row), entries.said_key(row)
            try:
                entries._check(ret, row)
                if model.HAS_LINES:
                    lines = [{f: getattr(x, f) for f in x.CONTENT} for x in row.lines.all()]
                    if not lines:
                        raise BusinessRuleError("It has no line: no rate and no taxable value.")
                    entries._lines(ret, row, lines)
            except BusinessRuleError as exc:
                errors.append(_said(where, name, exc.message, "Correct the row in its schedule.", exc.code or "row"))
                continue
            if row.TABLE in entries.WHAT:
                errors += _used_before(ret, row)
            if getattr(row, "is_amendment", False) and not amend.originals_of(row):
                warnings.append(_said(where, name, f"Amendment of {amend.said(row)}: the return it was filed in is not kept here. It cannot be checked that every rate is restated, and the totals count the whole document, not the difference.",
                                      "Check it against the filed return, and correct table 3.1 of GSTR-3B by hand if it is filled from this return."))
    return errors, warnings


def findings(ret: GstReturn) -> tuple[list[dict], list[dict]]:
    """(errors, warnings). An error stops the return from going to the portal; a warning is shown and left to the preparer."""
    from . import screens  # late: the screens show what is found here
    with reading():
        errors, warnings = _of_rows(ret) if ret.form in ("GSTR1", "IFF", "GSTR1A", "GSTR9") else ([], [])
        if ret.form in ("GSTR9", "GSTR9C"):
            from . import annual_checks
            found = annual_checks.findings(ret)
            named = [[{**x, "schedule": forms.label(ret.form, x["schedule"], ret.period) if x["schedule"] else ""} for x in some] for some in found]
            return [*errors, *named[0]], [*warnings, *named[1]]
        if ret.form == "GSTR1A" and not entries.rows(ret):
            errors.append(_said("", "", "Nothing is entered. There is no nil GSTR-1A: it is filed only when there is something to correct.", f"Enter the correction, or take {FORM_NAMES[ret.form]} away.", "nil"))
        opens = screens.correction_opens(ret) if ret.form == "GSTR1A" else None
        if opens and timezone.localdate() < opens:
            warnings.append(_said("", "", f"The portal opens GSTR-1A when GSTR-1 is filed and its due date has come: on {opens:%d-%m-%Y}. Upload it then.", ""))
        for r in figures.not_filed_yet(ret) if ret.form == "GSTR3B" else []:
            errors.append(_said("", "", f"{r} has sales in it and is not recorded as filed. The portal takes GSTR-3B only after it.", {"IFF": "Record it as filed, or move its sales into GSTR-1.", "GSTR1A": "File it first, or delete what is in it: after GSTR-3B it cannot be filed any more."}.get(r.form, "File it first, or record that it was filed."), "sales_open"))
        waits = amend.open_correction(ret)
        if waits:
            errors.append(_said("", "", waits, "Open GSTR-1A of the same period.", "open_correction"))
        for e in amend.check(ret):
            key = _table_schedule(ret, e["table"])
            errors.append(_said(forms.label(ret.form, key, ret.period) if key else e["table"], e["row"], e["text"], e["do"], e["code"]))
        of_form = {"GSTR1": screens._of_sales, "IFF": screens._of_sales, "GSTR1A": screens._of_sales, "GSTR3B": screens._of_summary}.get(ret.form, lambda r: [])(ret)
        known = {e["row"] for e in errors if e["code"] == "hsn_digits"}  # said already, with the row
        for x in hsn.invalid(ret) if ret.form in ("GSTR1", "GSTR1A") else []:
            name = entries.said_key(x["row"]) if x["row"] is not None else f"HSN {x['code']}, {x['gst_rate'].normalize():f}%"
            if name not in known:
                errors.append(_said(forms.label(ret.form, "HSN", ret.period), name, " ".join(x["wrong"]), "Correct the row in this schedule." if x["row"] is not None else "The line comes from the invoices: correct the goods or service in the master.", "hsn"))
        for i in of_form:
            if i.get("hsn"):  # each line of it is above
                continue
            where = forms.label(ret.form, i["schedule"], ret.period) if i.get("schedule") else ""
            if i["level"] == "error":
                errors.append(_said(where, "", i["text"], "Correct the figures in this schedule.", "form"))
            elif i["level"] == "warning" and "Used twice in the financial year" not in i["text"]:
                warnings.append(_said(where, "", i["text"], ""))
    return errors, warnings


def _table_schedule(ret: GstReturn, table: str) -> str:
    return next((s.key for s in forms.OF_FORM.get(ret.form, []) if any(g.table == table for g in s.grids)), "")
