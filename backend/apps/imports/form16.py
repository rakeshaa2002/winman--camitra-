"""
Form 16 (Part A, Part B, Form 12BA) -> the salary of an employer, and the deductions of Chapter VI-A the certificate states.

On ITR-1 and ITR-4 the salary goes into "Salary: as per Form 16"; ITR-2 and ITR-3 need the break-up, so there it goes on
into "Salaries, allowances and perquisites": what the certificate names by itself to its own row, the rest to a row "not
split yet" that holds the return back until someone splits it. The certificate has one figure where the return often needs
its parts, so every import ends with a list naming what did not go in (house property and s.80D always do). The return's filing regime is never changed by an import; the
employer's regime is recorded for comparison only.
"""
from __future__ import annotations

import io
import json
import re
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from apps.computation import forms
from apps.computation import services as comp_services
from apps.computation.models import Computation, ComputationRow, ScheduleData, SheetNode
from apps.core import statuses
from apps.core.exceptions import BusinessRuleError
from apps.salary import routes

from . import authority, parser
from .models import StagedImport, StagedItem
from .staging import Importer, Opened, Reading, amount_of, current_data, file_document, left_out, match_client, open_return, register

PAGE_SCALE = 1.5
ON_FORMS = ("ITR-1", "ITR-4")
# line of the Form 12BA -> row of the salary form. The others go to "Other perquisite" under their own name: the forms behind
# the rows for a house, a loan or shares ask for facts the statement does not have
PERQUISITE_ROWS = {"servants": "servants", "utilities": "utilities", "education": "education", "cars": "car", "fund_growth": "accretion"}
EX_SECTIONS = [("ex_10_5", "10(5)"), ("ex_10_10", "10(10)"), ("ex_10_10a", "10(10A)"), ("ex_10_10aa", "10(10AA)"),
               ("ex_10_13a", "10(13A)"), ("ex_other", "other")]
# Lines the Form 16 form repeats as the employer reported them. The form never turns one into a figure of the return.
REPORTED_LINES = {"ded_16ia", "income_chargeable", "other_income", "gross_total_income", "via_total", "total_taxable", "tax_on_income",
                  "rebate", "surcharge", "cess", "relief_89", "ex_total", "employer_regime"}
# deduction on the certificate -> (row on the sheet, the text column of its form that says where the line came from)
DEDUCTIONS = {"ded_80c": ("d_80c", "description"), "ded_80ccc": ("d_80ccc", "insurer"), "ded_80ccd1": ("d_80ccd1", "pran"),
              "ded_80ccd1b": ("d_80ccd1b", "pran"), "ded_80e": ("d_80e", "lender")}


@register
class Form16Importer(Importer):
    kind = "FORM16"
    document_type = "FORM_16"
    ticked = True

    def refusal(self, client, ay):
        if client.assessee_status != statuses.INDIVIDUAL:
            return f"A Form 16 certifies salary. {client.name} is {statuses.WITH_ARTICLE[client.assessee_status]}, which has no salary income."
        return ""

    # ------------------------------------------------ read

    def read(self, imp: StagedImport, opened: Opened) -> Reading:
        result = parser.parse_pdf(opened.raw, [opened.password])
        facts = {"pages": result["pages"], "page_images": render_pages(imp, opened.raw, opened.password), "ocr_used": bool(result.get("ocr"))}
        if result.get("scanned"):
            return Reading(self.items(None), "scanned", "Scanned PDF without a text layer, and OCR (Tesseract) is not installed. "
                           "Type the figures from the page images.", facts=facts)
        facts.update(is_traces=result["is_traces"], tan=result["tan"])
        return Reading(self.items(result), pan=result["employee_pan"], ay=result.get("assessment_year") or "", facts=facts)

    def items(self, result: dict | None) -> list[dict]:
        found = {f.key: f for f in (result or {}).get("fields", [])}
        out = []
        for key, label, kind in [(k, lbl, kind) for k, lbl, kind, _, _ in parser.FIELDS] + parser.PART_A_FIELDS:
            f = found.get(key)
            out.append({"key": key, "label": label, "kind": kind, "extracted_text": (f.text if f else "")[:300], "value": (f.value if f else "")[:300],
                        "page": f.page if f else None, "bbox": f.bbox if f else None,
                        "confidence": (f.confidence if f else Decimal(0)).quantize(Decimal("0.01")), "method": (f.method if f else "not found")[:60],
                        "accepted": True})
        for p in (result or {}).get("perquisites", []):
            sure = Decimal("0.90") if p["adds_up"] else Decimal("0.50")
            for part, what, box in zip(("value", "recovered"), ("", ", recovered from the employee"), p["boxes"]):
                figure = p[part]
                if figure or part == "value":
                    out.append({"key": f"p12_{p['key']}_{part}", "label": f"12BA: {p['label']}{what}", "kind": "amount", "extracted_text": format(figure, "f"), "value": format(figure, "f"),
                                "page": p["page"], "bbox": box, "confidence": sure, "method": "Form 12BA" if p["adds_up"] else "Form 12BA; value less recovered is not the taxable figure",
                                "accepted": True})
        if result is not None:
            rows = result.get("quarters", [])
            out.append({"key": "quarters", "label": "Part A: quarterly TDS summary", "kind": "json", "data": {"rows": rows}, "value": f"{len(rows)} quarter(s)",
                        "confidence": Decimal("0.90") if rows else Decimal(0), "method": "table rows Q1-Q4", "accepted": True})
        return out

    def corrected(self, imp, item):
        if item.key == "employee_pan":
            if imp.status in ("parsed", "unmatched", "refused") and imp.employee_pan != item.value:
                imp.employee_pan = item.value
                if imp.client_id and item.value and imp.client.pan != item.value:
                    imp.client = None
                match_client(imp)
        elif item.key == "tan":
            imp.tan = item.value
        elif item.key == "assessment_year" and re.fullmatch(r"20\d\d-\d\d", item.value or ""):
            imp.ay = item.value

    # ------------------------------------------------ commit

    def commit(self, imp, items, user, options):
        vals = {i.key: i.value for i in items if i.kind != "json" and not i.key.startswith("p12_")}
        perquisites = {i.key: amount_of(i.value) for i in items if i.key.startswith("p12_")}
        vals["quarters"] = quarters_of(items)
        labels = {i.key: re.sub(r"^\d+(\([a-z]\))?\.?\s*", "", i.label) for i in imp.items.all()}
        comp = open_return(imp, user, options.get("filing_regime"))
        block = choose_block(comp, vals.get("tan", ""), options.get("block_row_id"))
        row = self.row_for(comp, block)
        doc = file_document(imp)
        decision, data = form16_schedule_data(comp.ay, vals)
        comp_services.save_schedule(comp, row, data, source="F16")
        report = self.deductions(comp, vals, decision, labels, doc)
        authority.keep_for_comparison(comp, row, authority.FORM16_TARGETS, decision, "F16")
        for obj in (row, comp, block):  # the schedule saved its own copies (block meta, employer regime)
            obj.refresh_from_db()
        row.document = doc
        row.save()
        report += self.perquisites(comp, row, vals, perquisites, doc)
        imp.computation, imp.block_row = comp, block
        return self.always_named(vals) + report + self.not_written(vals, decision, labels)

    @staticmethod
    def perquisites(comp, row, vals, found, doc) -> list[dict]:
        """On ITR-2 and ITR-3 (the salary itself may have led there): the figures on to the break-up, with the lines of the 12BA."""
        names = {key: name for key, name, _ in parser.PERQUISITES}
        items = []
        for key in names:
            value, back = found.get(f"p12_{key}_value", Decimal(0)), found.get(f"p12_{key}_recovered", Decimal(0))
            kind, net = PERQUISITE_ROWS.get(key, "other"), max(value - back, Decimal(0))
            if value:
                items.append(({"kind": "car", "detail": {"basis": "given", "given_value": value, "recovered": back}} if kind == "car" else {"kind": kind, "value": net} if kind == "accretion"
                              else {"kind": kind, "description": "" if kind != "other" else names[key], "value": value, "recovered": back}, net))
        listed, total = sum((net for _, net in items), Decimal(0)), amount_of(vals.get("s17_2"))
        report = []
        if items and listed != total:
            report.append(left_out("Form 12BA", "SOURCE_AMBIGUOUS", f"Its perquisites add up to Rs {listed:,.0f}, but line 1(b) of the certificate has Rs {total:,.0f}. "
                                   + ("The lines were not used. " if listed > total else "The rest stands in a row of its own. ") + "Ask the employer which is right.", listed))
        if forms.form_of(comp)[0] in ON_FORMS or not any(amount_of(vals.get(k)) for k in ("s17_1", "s17_2", "s17_3")):
            return report
        target = routes.move_form16(comp, row.id, items, source_mark="F16")
        target.document = doc
        target.save()
        d = current_data(comp, target)
        left = sum((amount_of(i.get("amount") or i.get("received") or i.get("value")) for k in ("s17_1", "allowances", "s17_2", "s17_3") for i in d[k] if i["kind"] == "unsplit"), Decimal(0))
        if left:
            report.append(left_out("Break-up of the salary", "BIFURCATION_MISSING", "ITR-2 and ITR-3 ask for each part of the salary, and the certificate has only totals. Open 'Salaries, allowances and "
                                   "perquisites', enter the parts from the salary slips and take them off the row 'not split yet'.", left))
        return report

    @staticmethod
    def row_for(comp, block) -> ComputationRow:
        """The Form 16 row of the employer. Salary somebody already entered another way is not counted a second time."""
        row = ComputationRow.objects.filter(computation=comp, sheet_node__key="sal_form16", parent_row=block).select_related("sheet_node").first()
        blank = lambda r: comp_services.is_blank_row(r, ScheduleData.objects.filter(row=r).first())
        if row is None or blank(row):
            node = SheetNode.objects.get(ay=comp.ay, key="sal_form16")
            other = next((r for r in comp_services.rows_instead_of(comp, node, block) if not blank(r)), None)
            if other is not None and other.sheet_node.key == "sal_detail" and forms.form_of(comp)[0] not in ON_FORMS:
                raise BusinessRuleError(f"The salary of this employer is entered already under '{other.sheet_node.label}'. Correct it there, or delete that row and import again.", code="one_of")
            if other is not None:
                raise BusinessRuleError(f"This employer already uses '{other.sheet_node.label}'. Delete that row to enter it as '{node.label}' instead.", code="one_of")
        return row or comp_services.insert_row(comp, "sal_form16", block.id)

    def deductions(self, comp, vals, decision, labels, doc) -> list[dict]:
        """Chapter VI-A as the employer allowed it. A row a person has already filled is left alone."""
        report, mark = [], f"As per Form 16 {vals.get('tan', '')}".strip()
        for name, (key, text_column) in DEDUCTIONS.items():
            figure = amount_of(decision.write.get(name))
            if not figure:
                continue
            row = ComputationRow.objects.filter(computation=comp, sheet_node__key=key).first()
            others = [] if row is None else [i for i in current_data(comp, row)["items"] if amount_of(i["amount"]) and i.get(text_column) != mark]
            if others:
                report.append(left_out(labels[name], "SOURCE_AMBIGUOUS", "The sheet already has a figure in this row. Check whether the certificate's amount is part of it, "
                                       "and add it by hand if it is not.", figure))
                if name == "ded_80c":
                    decision.compare["ded_80c_total"] = figure
                continue
            row = row or comp_services.insert_row(comp, key)
            comp_services.save_schedule(comp, row, {"items": others + [{"kind": "other", text_column: mark, "amount": str(figure)}]}, source="F16")
            row.refresh_from_db()
            row.document = doc
            row.save()
        if amount_of(decision.write.get("ded_80ccd2")):  # the amount is in the form; the deduction reads it there
            if not ComputationRow.objects.filter(computation=comp, sheet_node__key="d_80ccd2").exists():
                comp_services.insert_row(comp, "d_80ccd2")
            report.append(left_out("Basic salary and dearness allowance", "BIFURCATION_MISSING", "The certificate gives only the total u/s 17(1), and the limit on the employer's "
                                   "NPS contribution is a percentage of Basic + DA. Type it in the Form 16 form, under 'Rest of Part B'."))
        return report

    def always_named(self, vals) -> list[dict]:
        figure = lambda k: vals.get(k) if amount_of(vals.get(k)) else ""
        return [
            left_out("Income / Loss from house property", "BIFURCATION_MISSING", "Form 16 has one net figure. Add the property and enter its annual value, municipal taxes and "
                     "the interest u/s 24(b); the 30% deduction is worked out.", figure("house_property")),
            left_out("Deduction u/s 80D", "BIFURCATION_MISSING", "Form 16 has one total. Enter the premium for self and family and for parents separately, and say who is a "
                     "senior citizen: the limits differ.", figure("ded_80d")),
        ]

    def not_written(self, vals, decision, labels) -> list[dict]:
        out = []
        if amount_of(vals.get("other_sources")) or (amount_of(vals.get("other_income")) and not amount_of(vals.get("house_property"))):
            out.append(left_out("Income from other sources", "SOURCE_AMBIGUOUS", "The certificate does not say whether this is bank interest, dividend or something else. "
                                "Enter it under Other Sources, in the row it belongs to.", vals.get("other_sources") or vals.get("other_income")))
        if amount_of(vals.get("other_employer")):
            out.append(left_out("Salary from other employer(s)", "BIFURCATION_MISSING", "Import that employer's own Form 16, or add the employer by hand.", vals["other_employer"]))
        if amount_of(vals.get("ded_80g")):
            out.append(left_out("Donations u/s 80G", "SHAPE_MISMATCH", "The return lists each donee with PAN, category and mode of payment. Enter them in the 80G form from the receipts.", vals["ded_80g"]))
        if amount_of(vals.get("relief_89")):
            out.append(left_out("Relief u/s 89", "BIFURCATION_MISSING", "The return needs the year-by-year table of Form 10E. Enter it in the relief form.", vals["relief_89"]))
        for name, value in decision.refused.items():
            if amount_of(value):
                out.append(left_out(labels.get(name, name), "ENGINE_OWNED", "Nothing to do. The sheet works it out from the figures above it.", value))
        for name, value in decision.compare.items():
            if name in labels and amount_of(value):
                out.append(left_out(labels[name], "ENGINE_OWNED", "Nothing to do. The sheet works it out and compares it with this figure; a difference shows as a warning.", value))
        return out


def quarters_of(items: list[StagedItem]) -> list[dict]:
    item = next((i for i in items if i.key == "quarters"), None)
    if item is None:
        return []
    if "rows" in item.data:
        return item.data["rows"]
    try:  # staged before the rows had a column of their own
        rows = json.loads(item.value or "[]")
    except ValueError:
        return []
    return rows if isinstance(rows, list) else []


def form16_schedule_data(ay: str, vals: dict) -> tuple[authority.Decision, dict]:
    """The decision taken on every reviewed field, and the fields in the shape of the 'form16' schedule (the same form a
    person fills by hand) as far as the import may write them."""
    decision = authority.decide(ay, authority.FORM16_TARGETS, vals)
    got = {**decision.write, **{k: v for k, v in vals.items() if k in REPORTED_LINES}}
    exemptions, itemised = [], Decimal(0)
    for key, section in EX_SECTIONS:
        a = amount_of(got.get(key))
        if a:
            exemptions.append({"section": section, "description": "", "amount": format(a, "f")})
            itemised += a
    total_ex = amount_of(got.get("ex_total"))
    if total_ex > itemised:
        exemptions.append({"section": "other", "description": "Line 2 total not itemised on the Form 16", "amount": format(total_ex - itemised, "f")})
    same = ("employer_name", "tan", "employer_address", "period_from", "period_to", "employer_regime", "s17_1", "s17_2", "s17_3", "ded_16ia", "ded_16ii", "ded_16iii",
            "income_chargeable", "other_income", "gross_total_income", "total_taxable", "tax_on_income", "rebate", "surcharge", "cess", "relief_89")
    return decision, {**{k: got.get(k, "") for k in same}, "quarters": got.get("quarters") or [], "exemptions": exemptions,
                      "via_reported": got.get("via_total", ""), "tds": got.get("tds_total", ""), "nps_employer": got.get("ded_80ccd2", "")}


def _block_is_empty(block: ComputationRow) -> bool:
    if block.meta.get("name") or block.meta.get("tan"):
        return False
    saved = {sd.row_id: sd for sd in ScheduleData.objects.filter(row__parent_row=block)}
    return all(comp_services.is_blank_row(child, saved.get(child.id)) for child in block.child_rows.all())


def choose_block(comp: Computation, tan: str, block_row_id=None) -> ComputationRow:
    """The employer the certificate belongs to: the one asked for, the one with its TAN, an unused one, or a new one."""
    blocks = list(ComputationRow.objects.filter(computation=comp, sheet_node__key="employer").order_by("position", "instance_no"))
    if block_row_id:
        chosen = next((b for b in blocks if b.id == int(block_row_id)), None)
        if chosen is None:
            raise BusinessRuleError("That employer block is not in this computation.")
        if tan and chosen.meta.get("tan") and chosen.meta["tan"] != tan:
            raise BusinessRuleError(f"This Form 16 is from TAN {tan}; that employer's TAN is {chosen.meta['tan']}.")
        return chosen
    return (next((b for b in blocks if tan and b.meta.get("tan") == tan), None) or next((b for b in blocks if _block_is_empty(b)), None)
            or comp_services.add_block(comp, "employer"))


# ---------------------------------------------------------------- page images for the side-by-side review

def _picture(imp: StagedImport, page: int) -> str:
    return f"imports/{imp.firm_id}/form16-{imp.pk}/page-{page}.png"


def render_pages(imp: StagedImport, raw: bytes, password: str) -> list[dict]:
    """PNG of each page (max 6) for the side-by-side review; boxes are in PDF points, scale converts them."""
    try:
        import pypdfium2
        doc = pypdfium2.PdfDocument(raw, password=password or None)
    except Exception:
        return []
    out = []
    for i in range(min(len(doc), 6)):
        page = doc[i]
        w, h = page.get_size()
        buf = io.BytesIO()
        page.render(scale=PAGE_SCALE).to_pil().save(buf, format="PNG", compress_level=4)
        default_storage.delete(_picture(imp, i + 1))  # read a second time: the new picture takes the place of the old one
        default_storage.save(_picture(imp, i + 1), ContentFile(buf.getvalue()))
        out.append({"page": i + 1, "width": round(w, 1), "height": round(h, 1), "scale": PAGE_SCALE})
    return out


def page_image(imp: StagedImport, page: int):
    if not any(p["page"] == page for p in imp.page_images):
        raise BusinessRuleError("No such page.", status_code=404)
    if not default_storage.exists(_picture(imp, page)):
        raise BusinessRuleError("Page image missing.", status_code=404)
    return default_storage.open(_picture(imp, page))
