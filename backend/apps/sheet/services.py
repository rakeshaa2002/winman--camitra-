"""The computation sheet: what is typed is kept here, what is shown comes from the year's rules (rules.py)."""
from __future__ import annotations

import datetime as dt

from django.db import transaction

from apps.computation import services as returns
from apps.computation.engine import Engine, to_rupee
from apps.computation.models import Computation
from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.statuses import DOMESTIC_CO, FIRM, FOREIGN_CO, HUF, INDIVIDUAL, LABELS, LLP, NON_RESIDENT, RESIDENT, RNOR
from apps.documents import services as documents
from apps.documents.models import Document

from . import rules
from .models import DocumentAnswer, ItemRow, ItemSheet

WHO = {INDIVIDUAL: "i", HUF: "h", FIRM: "f", LLP: "f", DOMESTIC_CO: "d", FOREIGN_CO: "x"}
RESIDENCE = {RESIDENT: "r", RNOR: "rnor", NON_RESIDENT: "nr"}
CHOICES = {  # what the head of the sheet asks, for whom, and the answers (None = an amount, "" = text, "date")
    "employer": ("i", ("other", "govt")), "opt": ("d", ("Normal", "115BAA", "115BAB", "115BA", "Section 11")), "turn": ("d", None),
    "country": ("x", ""), "pe": ("x", ("normal", "presumptive", "no")), "due": ("ihfdx", "date"),
}
TYPES = {  # document of the list -> how the documents page calls it
    "f16": "FORM_16", "slips": "OTHER", "rentrec": "RENT_RECEIPT", "landlord": "LANDLORD_PAN", "travel": "LTA_TRAVEL_PROOF", "loancert": "HOME_LOAN_CERTIFICATE",
    "intcert": "BANK_INTEREST_CERTIFICATE", "premium": "LIC_PREMIUM_RECEIPT", "health": "MEDICLAIM_RECEIPT", "pfstat": "PF_STATEMENT", "settle": "GRATUITY_STATEMENT",
    "10e": "FORM_10E", "be": "DONATION_RECEIPT", "dreceipt": "DONATION_RECEIPT",
}
LONGEST = 200
SAME = 10  # rupees: both sheets round, not always at the same step


def serves(comp: Computation) -> bool:
    return comp.assessee_status in WHO and comp.ay in rules.years()


def assert_serves(comp: Computation):
    if comp.assessee_status not in WHO:
        raise BusinessRuleError(f"The new computation sheet is for an individual, HUF, firm, LLP and company. For {LABELS[comp.assessee_status]} use the earlier sheet.", code="other_sheet")
    if comp.ay not in rules.years():
        raise BusinessRuleError(f"The new computation sheet has no rules for A.Y. {comp.ay} yet.", code="other_sheet")


def age_in(ay: str, born: dt.date) -> int:
    """Years completed on the last day of the previous year. Someone born on 1 April completes the year on 31 March."""
    last = int(ay[:4])
    return last - born.year - (1 if (born.month, born.day) > (4, 1) else 0)


def sheet_of(comp: Computation) -> ItemSheet:
    """Made when the return is first opened here, with the figures of the earlier sheet."""
    from .carry import carry_over
    sheet = ItemSheet.objects.filter(computation=comp).first()
    if sheet is None:
        with transaction.atomic():
            Computation.objects.select_for_update(no_key=True).filter(pk=comp.pk).values_list("pk").first()  # opened twice at one moment: made once
            sheet = ItemSheet.objects.filter(computation=comp).first()
            if sheet is None and comp.status == "filed":
                raise BusinessRuleError("This return was filed from the earlier sheet, so it stays there.", code="other_sheet")
            if sheet is None:
                sheet = ItemSheet.objects.create(computation=comp)
                carry_over(comp, sheet)
                from . import form16
                if not form16.without_tan(comp):  # else the same tax could be there already, without its TAN
                    form16.fill_tds(comp, only_missing=True)
    return sheet


def due_date(comp: Computation, sheet: ItemSheet) -> str:
    """The day entered; else the one of the year's rules. The audit date of a company is in the rules file itself."""
    if sheet.choices.get("due"):
        return sheet.choices["due"]
    if WHO[comp.assessee_status] in "dx":
        return rules.call(comp.ay, "due", WHO[comp.assessee_status])
    return returns.rules_for(comp.ay, comp.assessee_status).param_text(comp.filing_regime, "itr_due_date")


def client_of(comp: Computation, sheet: ItemSheet, rows=None) -> dict:
    """The return as the rules want it."""
    c, who = comp.client, WHO[comp.assessee_status]
    m = {"who": who, "name": c.name, "pan": c.pan, "dob": c.date_of_birth.isoformat(), "ay": comp.ay, "regime": comp.filing_regime, "res": RESIDENCE[c.residential_status],
         "age": age_in(comp.ay, c.date_of_birth), "llp": comp.assessee_status == LLP}
    m |= {k: v for k, v in sheet.choices.items() if k in CHOICES and k != "due" and who in CHOICES[k][0]}
    m["due"] = due_date(comp, sheet)
    day = comp.expected_filing_date or comp.filed_on
    m["filed"] = day.isoformat() if day else max(m["due"], clock.today().isoformat())  # no date yet: in time while that is possible, then as if filed today
    m["today"] = not day
    m["docs"] = dict(DocumentAnswer.objects.filter(computation=comp).values_list("code", "answer"))
    m["rows"] = [{**r.boxes, "k": r.code, "_id": r.id, "_src": r.source} for r in (comp.item_rows.all() if rows is None else rows)]
    return m


def payload(comp: Computation) -> dict:
    assert_serves(comp)
    sheet = sheet_of(comp)
    m = client_of(comp, sheet)
    shown = rules.call(comp.ay, "show", m)
    from . import form16
    from .carry import stamp
    from apps.accounting.finalpage import for_return
    files = {a.code: a.document for a in DocumentAnswer.objects.filter(computation=comp, document__isnull=False).select_related("document")}
    for d in shown["documents"]:
        doc = files.get(d["id"])
        d["file"] = {"id": doc.id, "name": doc.original_name} if doc else None
    c = comp.client
    late = m["filed"] > m["due"]
    if m["today"] and late:
        shown["notes"].insert(0, "No filing date is entered, so interest and late fee are worked out as if filed today.")
    return shown | {
        "return": {"id": comp.id, "ay": comp.ay, "who": m["who"], "status": LABELS[comp.assessee_status], "state": comp.status, "locked": comp.is_locked},
        "client": {"id": c.id, "name": c.name, "pan": c.pan, "born": m["dob"], "residence": m["res"], "address": c.address},
        "head": {"regime": comp.filing_regime, "filed": m["filed"] if not m["today"] else "", "due": m["due"],
                 **{k: sheet.choices.get(k) or (a[0] if isinstance(a, tuple) else "") for k, (whose, a) in CHOICES.items() if k != "due" and m["who"] in whose}},
        "form16": [{"employer": f["employer"], "report": f["report"]} for f in sheet.form16.values()], "payroll": comp.employer_regime or "",
        "tds26as": [{"name": x["name"], "tan": x["tan"], "amount": str(x["amount"]), "sheet": None if x["sheet"] is None else str(x["sheet"])} for x in form16.tds_26as(comp)],
        "tds_without_tan": form16.without_tan(comp),
        "accounts": for_return(c, comp.ay),
        "carried": {**{k: v for k, v in sheet.carried.items() if k != "stamp"}, "changed": sheet.carried["stamp"] != stamp(comp)} if sheet.carried else None,
    }


# ---------------------------------------------------------------- changing it

def _box(kind, value, label: str):
    """What is stored of a box; "" clears it."""
    if kind == "c":
        return bool(value)
    text = str("" if value is None else value).strip()
    if not text:
        return ""
    if kind in ("n", "p"):
        amount = returns.parse_amount(text.replace("(", "-").replace(")", "") if text.startswith("(") else text)
        return "" if amount is None else format(amount.normalize(), "f")
    if kind == "d":
        return returns.parse_date(text, label).isoformat()
    if isinstance(kind, list):
        if text not in kind:
            raise BusinessRuleError(f"'{text}' is not one of the choices.")
        return text
    if len(text) > LONGEST:
        raise BusinessRuleError(f"Keep the text within {LONGEST} characters.")
    return text


def _boxes(ay: str, code: str, given: dict) -> dict:
    known = rules.catalogue(ay).get(code)
    if known is None:
        raise BusinessRuleError(f"There is no row '{code}'.")
    out = {}
    for name, value in (given or {}).items():
        if name not in known:
            raise BusinessRuleError(f"The row '{code}' has no box '{name}'.")
        out[name] = _box(known[name], value, "The date")
        if name in ("tan", "pan") and out[name]:
            out[name] = out[name].upper()
    return out


def add_row(comp: Computation, code: str, boxes: dict | None = None, source: str = "") -> ItemRow:
    last = comp.item_rows.order_by("-position").values_list("position", flat=True).first()
    return ItemRow.objects.create(computation=comp, code=code, boxes=_boxes(comp.ay, code, boxes or {}), position=(last or 0) + 1, source=source)


def _row(comp: Computation, pk) -> ItemRow:
    row = comp.item_rows.filter(pk=pk).first() if str(pk).isdigit() else None
    if row is None:
        raise BusinessRuleError("That row was removed. Reload the page.", status_code=404)
    return row


def _set_head(comp: Computation, sheet: ItemSheet, field: str, value):
    if field == "regime":
        returns.set_regime(comp, value)
        comp.save()
    elif field == "filed":
        returns.set_expected_filing_date(comp, returns.parse_date(value, "Filing date"))
        comp.save()
    elif field in CHOICES and WHO[comp.assessee_status] in CHOICES[field][0]:
        allowed = CHOICES[field][1]
        kind = list(allowed) if isinstance(allowed, tuple) else {"date": "d", "": "t"}.get(allowed, "n")
        sheet.choices = {**sheet.choices, field: _box(kind, value, "Due date")}
        sheet.save()
    else:
        raise BusinessRuleError(f"This sheet has no field '{field}'.")


@transaction.atomic
def change(comp: Computation, changes: list) -> int | None:
    """[{op: add, code, boxes} | {op: set, row, box, value} | {op: remove, row} | {op: head, field, value} | {op: document, code, answer}
    | {op: carry} | {op: tds}]. Returns the row that was added last."""
    assert_serves(comp)
    returns._assert_editable(comp)
    if not isinstance(changes, list) or not changes:
        raise BusinessRuleError("Nothing to change was sent.")
    sheet, added = sheet_of(comp), None
    for c in changes:
        op = c.get("op") if isinstance(c, dict) else None
        if op == "add":
            added = add_row(comp, c.get("code") or "", c.get("boxes")).id
        elif op == "set":
            row = _row(comp, c.get("row"))
            row.boxes = {**row.boxes, **_boxes(comp.ay, row.code, {c.get("box"): c.get("value")})}
            row.source = ""  # typed over by a person: it is no longer what the document says
            row.save()
        elif op == "remove":
            _row(comp, c.get("row")).delete()
        elif op == "head":
            _set_head(comp, sheet, c.get("field") or "", c.get("value"))
        elif op == "document":
            answer_document(comp, c.get("code") or "", c.get("answer") or "")
        elif op == "carry":
            from .carry import carry_over
            for row in comp.item_rows.all():
                row.delete()
            sheet.form16 = {}
            carry_over(comp, sheet)
        elif op == "tds":
            from . import form16
            form16.fill_tds(comp)
        else:
            raise BusinessRuleError(f"Unknown change '{op}'.")
    return added


# ---------------------------------------------------------------- documents

def answer_document(comp: Computation, code: str, answer: str, document: Document | None = None):
    if code not in rules.call(comp.ay, "documents"):
        raise BusinessRuleError(f"There is no document '{code}'.")
    if answer not in ("", "yes", "no"):
        raise BusinessRuleError("The answer is received, not needed or pending.")
    there = DocumentAnswer.objects.filter(computation=comp, code=code).first()
    if not answer:
        if there:
            there.delete()
        return
    there = there or DocumentAnswer(computation=comp, code=code)
    there.answer = answer
    if document is not None:
        there.document = document
    there.save()


@transaction.atomic
def attach_document(comp: Computation, code: str, file) -> Document:
    """The file goes to the client's documents and the line of the list is marked received."""
    assert_serves(comp)
    returns._assert_editable(comp)
    doc = documents.upload_document(comp.firm, comp.client, comp.ay, TYPES.get(code, "OTHER"), file)
    answer_document(comp, code, "yes", doc)
    return doc


# ---------------------------------------------------------------- a corrected return starts as a copy

def copy(source: Computation, target: Computation):
    sheet = ItemSheet.objects.filter(computation=source).first()
    if sheet is None:
        return
    ItemSheet.objects.create(computation=target, choices=sheet.choices, carried=sheet.carried, form16=sheet.form16)
    ItemRow.add_together([ItemRow(computation=target, code=r.code, boxes=r.boxes, position=r.position, source=r.source) for r in source.item_rows.all()])
    DocumentAnswer.add_together([DocumentAnswer(computation=target, code=a.code, answer=a.answer, document_id=a.document_id) for a in source.document_answers.all()])


def before_filing(comp: Computation) -> dict | None:
    """The return file is made from the earlier sheet. What the person should know from this one before that: another result, what is
    still to be corrected and which documents are pending. None = the return was never opened here."""
    sheet = ItemSheet.objects.filter(computation=comp).first()
    if sheet is None or not serves(comp):
        return None
    shown = rules.call(comp.ay, "show", client_of(comp, sheet))
    result = Engine(comp).run()
    here, there = shown["figures"], {"ti": int(result.total("total_income")), "tax": int(to_rupee(result.total("net_tax_liability")))}
    return {"ti": str(here["ti"]), "tax": str(round(here["tax"])), "earlier_ti": str(there["ti"]), "earlier_tax": str(there["tax"]),
            "differs": abs(here["ti"] - there["ti"]) > SAME or abs(here["tax"] - there["tax"]) > SAME,
            "errors": len(shown["errors"]), "pending": [d["text"] for d in shown["documents"] if not d["answer"]]}
