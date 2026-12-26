"""
Form 16 into the sheet. The browser only takes the words and their places out of the PDF (that needs no password on the server); the
year's own reader (rules/<A.Y.>/form16-reader.js) finds the items, checks the totals and makes the rows. The file itself is kept
with the client's documents.
"""
from __future__ import annotations

import json

from django.db import transaction

from apps.computation import services as returns
from apps.computation.models import Computation
from apps.core.exceptions import BusinessRuleError
from apps.documents import services as documents

from . import rules, services
from .models import ItemRow

MODES = ("", "replace", "add")
MOST_FILES, MOST_TEXT = 10, 5 * 1024 * 1024


def _pages(text: bytes, files: int) -> list:
    if len(text) > MOST_TEXT:
        raise BusinessRuleError("The file is too long for a Form 16.")
    try:
        given = json.loads(text)
        clean = [[{"width": float(p["width"]), "height": float(p["height"]), "items": [{"s": str(i["s"])[:500], **{k: float(i[k]) for k in "xyw"}} for i in p["items"]]} for p in doc] for doc in given]
    except (ValueError, KeyError, TypeError) as exc:
        raise BusinessRuleError("The text of the PDF did not arrive completely. Import the file again.") from exc
    if len(clean) != files:
        raise BusinessRuleError("The text of the PDF did not arrive completely. Import the file again.")
    return clean


@transaction.atomic
def import_forms(comp: Computation, files: list, pages: bytes, mode: str = "") -> dict:
    """What was read, what was filled, what is missing. Nothing is saved when the preparer first has to say what the typed salary is."""
    services.assert_serves(comp)
    returns._assert_editable(comp)
    if services.WHO[comp.assessee_status] != "i":
        raise BusinessRuleError("Form 16 is for the salary of an individual.")
    if not files or len(files) > MOST_FILES:
        raise BusinessRuleError(f"Choose the Form 16, up to {MOST_FILES} files at a time.")
    if mode not in MODES:
        raise BusinessRuleError("Say whether the typed salary is replaced or kept.")
    sheet = services.sheet_of(comp)
    client = services.client_of(comp, sheet)
    done = rules.call(comp.ay, "form16", client, _pages(pages, len(files)), {k: v["form"] for k, v in sheet.form16.items()}, mode)
    problems = [{"file": files[p["file"]].name, "text": p["text"]} for p in done["problems"]]
    if done.get("typed"):
        return {"typed": True, "problems": problems}
    if not any(not f.get("error") for f in done["forms"]):
        return {"typed": False, "problems": problems, "forms": done["forms"], "filled": 0}

    keep = {r["_id"] for r in done["rows"] if r.get("_id")}
    for row in comp.item_rows.all():
        if row.id not in keep:
            row.delete()
    known = rules.catalogue(comp.ay)
    for r in done["rows"]:
        if not r.get("_id"):
            services.add_row(comp, r["k"], {k: v for k, v in r.items() if k in known[r["k"]]}, source=r["src"])
    sheet.form16 = {**sheet.form16, **done["kept"]}
    if done.get("employer"):
        sheet.choices = {**sheet.choices, "employer": done["employer"]}
    sheet.save()
    said = _header(comp, client, done)
    for f in done["forms"]:
        if not f.get("error"):
            f["notes"] += said
            said = []
    for i, file in enumerate(files):
        if i in done["used"]:
            services.answer_document(comp, "f16", "yes", documents.upload_document(comp.firm, comp.client, comp.ay, "FORM_16", file))
    return {"typed": False, "problems": problems, "forms": done["forms"], "filled": sum(1 for f in done["forms"] if not f.get("error"))}


def _header(comp: Computation, client: dict, done: dict) -> list[str]:
    said = []
    if done.get("payroll"):
        comp.employer_regime = done["payroll"]
        if done["regime"] != comp.filing_regime:  # the sheet was empty, so it starts in the regime of the employer
            try:
                returns.set_regime(comp, done["regime"])
            except BusinessRuleError as exc:
                said.append(f"The employer used the {done['payroll']} regime, but the sheet stays in the {comp.filing_regime} regime: {exc}")
        comp.save()
    if done.get("address") and not comp.client.address:
        comp.client.address = done["address"]
        comp.client.save()
    return said


# ---------------------------------------------------------------- tax deducted as Form 26AS has it

def _codes():
    from .carry import TAX_CREDIT
    return lambda section: "paid.sal" if section.startswith("192") else f"paid.{'tcs' if section.startswith('206C') else TAX_CREDIT.get(section, 'oth')}"


def tds_26as(comp: Computation) -> list[dict]:
    """The deductors of Form 26AS whose tax is not in the sheet, or is there with another amount."""
    from apps.imports.models import Form26ASEntry
    code, by = _codes(), {}
    for e in Form26ASEntry.objects.filter(client=comp.client, ay=comp.ay).exclude(tds_deposited=0):
        x = by.setdefault(e.tan, {"tan": e.tan, "name": e.deductor_name, "rows": {}, "sheet": None})
        k = code(e.section)
        x["rows"][k] = x["rows"].get(k, 0) + e.tds_deposited
    for r in comp.item_rows.filter(code__startswith="paid."):
        x = by.get(str(r.boxes.get("tan") or "").upper())
        if x:
            x["sheet"] = (x["sheet"] or 0) + (returns.parse_amount(r.boxes.get("v")) or 0)
    out = []
    for x in by.values():
        total = sum(x["rows"].values())
        if x["sheet"] is None or x["sheet"] != total:
            out.append({**x, "amount": total})
    return out


def fill_tds(comp: Computation, only_missing: bool = False):
    for x in tds_26as(comp):
        if only_missing and x["sheet"] is not None:
            continue
        for r in list(comp.item_rows.filter(code__startswith="paid.")):
            if str(r.boxes.get("tan") or "").upper() == x["tan"]:
                r.delete()
        for code, amount in x["rows"].items():
            services.add_row(comp, code, {"v": str(amount), "party": x["name"], "tan": x["tan"]}, source=ItemRow.F26AS)


def without_tan(comp: Computation) -> bool:
    return any(not r.boxes.get("tan") and r.boxes.get("v") for r in comp.item_rows.filter(code__in=("paid.sal", "paid.oth", "paid.tcs", "paid.prop", "paid.vda")))
