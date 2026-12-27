"""
The Invoice Management System as the screen shows it: what was received and waits for an answer, and what was issued with the
answers of the customers. Only reads.
"""
from __future__ import annotations

import datetime as dt
import io
from decimal import Decimal

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog

from . import ims, ims_file, ims_issued, matching, reconcile, rules, settings
from .models import GstImsDocument
from .periods import Period
from .reading import reading
from .recon_screen import of_reg
from .sums import HEADS, ZERO

Doc = GstImsDocument
NONE = "NONE"  # "No action" is an answer too, and a cell that says nothing would look forgotten
FIXED = 2  # columns that stay in sight: whom it is from
FILED = {True: "Filed", False: "Not filed", None: ""}
OF_NOTES = "A credit note makes the credit smaller. Its amounts are shown as they are on the note."
HEAD_IN = ("Whatever has no action counts as accepted when the portal makes GSTR-2B. Nothing is answered here by itself: 'The books say' only proposes.",)
HEAD_OUT = ("These are the client's own invoices and notes. What a customer did is on the portal under IMS Dashboard > Outward Supplies: enter it here. "
            "A credit note that is rejected raises the client's tax again in GSTR-3B.",)


def action_of(value) -> str:
    """The answer as it is sent by the screen. Blank is 'No action', like the word for it."""
    text = str(value or "").strip().upper()
    if text in ("", NONE):
        return ims.NO_ACTION
    if text not in ims.SAID:
        raise BusinessRuleError("The answer is Accept, Reject, Pending or No action.")
    return text


def _column(name, label, kind="text", options=(), read_only=True, hint="") -> dict:
    return {"name": name, "label": label, "kind": kind, "options": [{"value": v, "label": s} for v, s in options], "read_only": read_only, "asked": False, "hint": hint}


def _heads(reg, rows) -> list[str]:
    shown = settings.shown(reg.firm_id, reg.client_id)
    use = {"igst": shown["show_igst"].value == "yes", "cess": shown["show_cess"].value == "yes"}
    return [h for h in HEADS if use.get(h, True) or any(getattr(r, h) for r in rows)]


ACTIONS = [*Doc.ACTIONS, (NONE, ims.SAID[ims.NO_ACTION])]


def _columns(heads, out: bool, periods=()) -> list[dict]:
    who = "Customer" if out else "Supplier"
    first = [_column("supplier_name", who), _column("supplier_gstin", "GSTIN", "gstin"), _column("doc_kind", "Document type"), _column("doc_no", "Number"), _column("doc_date", "Date", "date"), _column("invoice_value", "Value", "amount"),
             _column("total_tax", "Tax", "amount", hint="All kinds of tax added up. They stand one by one at the end of the row"), _column("source_form", "Source form", hint="The return it was declared in, and for which period"),
             _column("filed", "Filing status" if out else "Supplier filing status", hint="Whether that return is filed")]
    action = _column("action", "Action", "yesno", ACTIONS, False, hint="A, R, P or N is enough")
    remarks = _column("remarks", "Remarks", "text", (), False, hint=f"At most {ims.REMARK} letters. The {'client' if out else 'supplier'} sees it on the portal")
    taxes = [_column("taxable_value", "Taxable value", "amount"), *(_column(h, matching.NAMES[h], "amount") for h in heads)]
    if out:
        return [*first, action, remarks, _column("acted_on", "Action date", "date", (), False), _column("added_back_on", "Added back in", "choice", [(p.end.isoformat(), f"GSTR-3B {p.label}") for p in periods], False, hint="A credit note that was rejected: the GSTR-3B that has its tax again. CA to confirm"), *taxes]
    return [*first, _column("suggested", "The books say", hint="A comparison with the purchases in the books. It answers nothing by itself"), action, remarks, _column("acted_on", "Action date", "date"),
            _column("given_back", "ITC given back", "amount", hint="For a credit note that is accepted: by how much the input credit is made smaller"), _column("pending_from", "Pending since"), *taxes]


def _tax(row: Doc) -> Decimal:
    return sum((getattr(row, h) for h in HEADS), ZERO)


def _source(row: Doc) -> str:
    code = row.declared_in
    return f"{row.source_form}{f' {code[:2]}-{code[2:]}' if code else ''}".strip()


def _cells(row: Doc) -> dict:
    return {"supplier_name": row.party_name or ("Import of goods" if row.doc_kind == Doc.BOE else ""), "supplier_gstin": row.party_gstin, "doc_kind": f"{row.get_doc_kind_display()}{', amended' if row.amended else ''}", "doc_no": row.doc_no, "doc_date": row.doc_date.isoformat(), "invoice_value": f"{row.invoice_value:f}", "total_tax": f"{_tax(row):f}",
            "source_form": _source(row), "filed": FILED[row.supplier_filed], "action": row.action or NONE, "remarks": row.remarks, "acted_on": timezone.localdate(row.acted_at).isoformat() if row.acted_at else "", "taxable_value": f"{row.taxable_value:f}", **{h: f"{getattr(row, h):f}" for h in HEADS}}


def _received(row: Doc, said: dict | None, open_: bool) -> dict:
    back, notes = ims.reduction(row), []
    if row.amended and row.original_no:
        notes.append(f"Corrects {row.original_no}{f' of {row.original_date:%d-%m-%Y}' if row.original_date else ''}.")
    if row.pending_times and not row.action and (why := ims.why_not(row, ims.PENDING)):
        notes.append(why)
    if warn := ims.warning_of(row):
        notes.append(warn)
    if ims.asks_reduction(row) and row.action == ims.ACCEPT and back is None:
        notes.append("It is accepted, but not said how much credit is given back: the portal then takes the whole tax. Choose Accept again to say it.")
    if ims.unsent(row) and ims_file.row_section(row) not in ims_file.NAMES:
        notes.append("The file for the portal cannot have this document: its layout is not known. Answer it on the portal itself.")
    here = ims.unsent(row)
    suggested = "" if said is None else "Accept" if said["action"] == ims.ACCEPT else "Review"
    return {"key": str(row.pk), "id": row.pk, "side": "To send" if here else "Same" if row.action else "", "kind": row.doc_kind, "action": row.action, "unsent": here, "open": open_, "party": row.party_gstin or row.party_name, "notes": notes, "suggested": said,
            "lowers": ims.asks_reduction(row), "cells": {**_cells(row), "suggested": suggested, "given_back": "" if back is None else f"{sum(back.values()):f}", "pending_from": ims.since(row)}, "blocked": {a: why for a in (ims.REJECT, ims.PENDING) if (why := ims.why_not(row, a))}}


def _issued(key: str, row: Doc, wrong: str, open_: bool) -> dict:
    notes = [wrong] if wrong else []
    if ims_issued.comes_back(row):
        notes.append("Rejected: its tax is owed after all." + (f" It is added to {'exports and SEZ, 3.1(b)' if row.zero_rated else 'outward taxable supplies, 3.1(a)'}." if row.added_back_on else ""))
    elif row.action == ims.REJECT and row.doc_kind == Doc.CN:
        notes.append("An amended credit note: only the difference to the first one is owed again. It is not worked out here. Add it to GSTR-3B by hand.")
    return {"key": key, "id": key, "side": "", "kind": row.doc_kind, "action": row.action, "unsent": False, "open": open_, "party": row.party_gstin, "notes": notes, "suggested": None, "lowers": False, "blocked": {},
            "cells": {**_cells(row), "added_back_on": row.added_back_on.isoformat() if row.added_back_on else ""}}


def payload(reg, period: Period, side: str = Doc.IN, told: list[str] = ()) -> dict:
    with reading():
        return _payload(reg, period, side, list(told))


def _payload(reg, period, side, told) -> dict:
    from .intake import fetching, service
    lock, used = reconcile.lock_of(reg, period), ims.in_use(period)
    since = rules.since("ims")
    out = {"registration": of_reg(reg), "period": period.label, "on": period.end, "type": period.type, "side": side, "used": used, "why": "" if used else f"The Invoice Management System begins with the tax period {since:%B %Y}." if since else "There is no Invoice Management System for this period.",
           "lock": lock, "told": told, "rows": [], "columns": [], "total": {}, "fixed": FIXED, "says": [], "counts": None, "fetch": None, "waiting": 0, "draft_on": None, "answer_until": None, "out_of_date": "", "reset": 0, "by_hand": 0}
    if not used:
        return out
    n = ims.counts(reg, period)
    out.update(counts=n, waiting=0 if lock else n["waiting"], draft_on=n["draft_on"], answer_until=ims.last_day_to_answer(reg, period), out_of_date=n["out_of_date"], fetch={"offers": service.offers(reg, "IMS", period), "not_connected": fetching.why_not(reg, "IMS")})
    if side == Doc.OUT:
        found = ims_issued.rows(reg, period)
        rows, periods = [d for _, d, _ in found], ims_issued.periods_of_3b(reg, period)
        out.update(rows=[_issued(key, d, wrong, True) for key, d, wrong in found], columns=_columns(_heads(reg, rows), True, periods), says=[*HEAD_OUT])
    else:
        rows = list(ims.rows_of(reg, period))
        said = ims.suggest(reg, period, rows)
        out.update(rows=[_received(r, said.get(r.pk), lock is None) for r in rows], columns=_columns(_heads(reg, rows), False), says=[*HEAD_IN, *([OF_NOTES] if any(ims.lowers(r) for r in rows) else [])],
                   reset=sum(1 for r in rows if ims_file.goes(r, ims_file.RESET)), by_hand=len(ims_file.by_hand(rows)))
    return out


# ---------------------------------------------------------------- Excel and the log

def workbook(reg, period: Period, side: str) -> tuple[str, bytes]:
    from openpyxl import Workbook

    from .intake.workbook import _put
    p = payload(reg, period, side)
    book = Workbook()
    sheet = book.active
    sheet.title = "Issued" if side == Doc.OUT else "Received"
    _put(sheet, 1, 1, f"Invoice Management System, {reg.gstin}, {period.label}: {dict(Doc.SIDES)[side]}", bold=True)
    for i, c in enumerate(p["columns"], 1):
        _put(sheet, 3, i, c["label"], bold=True)
    for at, row in enumerate(p["rows"], 4):
        for i, c in enumerate(p["columns"], 1):
            value = row["cells"].get(c["name"]) or ""
            if value and c["kind"] == "amount":
                _put(sheet, at, i, Decimal(value)).number_format = "#,##0.00"
            elif value and c["kind"] == "date":
                _put(sheet, at, i, dt.date.fromisoformat(value)).number_format = "dd-mm-yyyy"
            else:
                _put(sheet, at, i, {o["value"]: o["label"] for o in c["options"]}.get(value, value))
    out = io.BytesIO()
    book.save(out)
    return f"IMS-{'issued' if side == Doc.OUT else 'received'}-{reg.gstin}-{period.end:%Y-%m}.xlsx", out.getvalue()


LOGGED = {"action": "Action", "remarks": "Remarks", "reduce_igst": "ITC given back, IGST", "reduce_cgst": "ITC given back, Central Tax", "reduce_sgst": "ITC given back, State Tax", "reduce_cess": "ITC given back, Cess", "added_back_on": "Added back in GSTR-3B of"}


def change_log(reg, period: Period, side: str) -> list[dict]:
    """Every answer that was given or changed, and by whom. Also those that came with a file of the portal."""
    names = {str(r.pk): ims.said(r) for r in ims.rows_of(reg, period, side)}
    said = lambda field, v: (ims.SAID.get(v or "", v) if field == "action" else v) or ""  # noqa: E731
    return [{"at": a.timestamp, "user": a.user.username if a.user_id else "", "what": names[a.record_id], "column": LOGGED[a.field], "old": said(a.field, a.old_value) if a.action != "create" else "", "new": said(a.field, a.new_value), "note": a.note or "", "line": ""}
            for a in AuditLog.objects.filter(model=Doc._meta.label, record_id__in=names, field__in=LOGGED).select_related("user").order_by("timestamp", "id")]
