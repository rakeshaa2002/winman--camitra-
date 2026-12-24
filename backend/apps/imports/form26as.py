"""
Form 26AS -> the TDS / TCS of the return, and the entries the checks SAL002 to SAL004 compare it with.

Since AY 2023-24 the statement carries only tax deducted and collected; income is in the AIS (ais.py). It comes as text
from TRACES (fields separated by '^', in a zip locked with the date of birth) or as a table pasted from the screen.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

from apps.computation import services as comp_services
from apps.computation.models import ComputationRow
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.core.validators import is_valid_tan

from . import authority, parser
from .models import Form26ASEntry, StagedImport
from .staging import Importer, Opened, Reading, Unreadable, amount_of, current_data, file_document, left_out, open_return, register

SECTION_RE = re.compile(r"19[0-9][A-Z]{0,3}|206C[A-Z]{0,2}")
SALARY = "192"
# sections of the statement -> the shorter list of the TDS table; a longer name falls back to its first letters
TABLE_SECTIONS = ("192A", "193", "194", "194A", "194D", "194DA", "194I", "194IA", "194P", "194Q")


def table_section(section: str) -> str:
    if section.startswith("206C"):
        return "206C"
    if section in TABLE_SECTIONS:
        return section
    return "194I" if section in ("194IB",) else "other"


def parse_26as_text(text: str) -> list[dict]:
    """One line per deductor and section from the TRACES text export ('^'-separated) or a pasted table (tabs / commas). A
    deductor's summary line has a TAN and three amounts (paid, deducted, deposited); the transactions under it name the
    section. Where they name several, each gets its own total. Section 192 if nothing names one."""
    deductors: list[dict] = []
    for raw in text.splitlines():
        parts = [p.strip() for p in re.split(r"\^|\t|,(?=\S)|;", raw) if p.strip()]
        upper = [p.upper() for p in parts]
        tan = next((p for p in upper if parser.TAN_RE.fullmatch(p)), None)
        named = next((p for p in upper if SECTION_RE.fullmatch(p)), None)
        money = lambda cells: [a for a in (parser.to_amount(p) for p in cells if parser.is_amount(p)) if a is not None]
        if tan:
            i = upper.index(tan)
            amounts = money(parts[i + 1:])
            if len(amounts) < 2:
                continue
            names = [p for p in parts[:i] if not parser.is_amount(p) and len(p) > 3]
            deductors.append({"tan": tan, "name": (names[-1] if names else "")[:200], "section": named, "amounts": amounts[:3], "parts": {}, "line": raw.strip()})
        elif named and deductors:
            amounts = money(parts[upper.index(named) + 1:])[-3:]
            if len(amounts) == 3:
                sums = deductors[-1]["parts"].setdefault(named, [Decimal(0)] * 3)
                deductors[-1]["parts"][named] = [a + b for a, b in zip(sums, amounts)]
    out: dict[tuple, dict] = {}
    for d in deductors:
        paid, deducted = d["amounts"][:2]
        whole = [paid, deducted, d["amounts"][2] if len(d["amounts"]) > 2 else deducted]
        split = d["parts"] if len(d["parts"]) > 1 else {d["section"] or next(iter(d["parts"]), SALARY): whole}
        for section, (paid, deducted, deposited) in split.items():
            key = (d["tan"], section)
            if key not in out:
                out[key] = {"tan": d["tan"], "deductor_name": d["name"], "section": section, "amount_paid": paid, "tds_deducted": deducted,
                            "tds_deposited": deposited, "line": d["line"]}
    return list(out.values())


@register
class Form26ASImporter(Importer):
    kind = "26AS"
    document_type = "FORM_26AS"

    def read(self, imp: StagedImport, opened: Opened) -> Reading:
        if opened.format == "pdf":
            raise Unreadable("Form 26AS is read from its text file. On TRACES choose 'Export as text' (a zip), or copy the table from the screen and paste it here.")
        rows = parse_26as_text(opened.text)
        if not rows:
            raise Unreadable("No deductor lines found: each needs a TAN and at least two amounts (paid, TDS).")
        head = opened.text[:3000]
        items = []
        for i, r in enumerate(rows):
            items.append({"key": f"r{i}", "kind": "tds", "group": "Salary" if r["section"] == SALARY else "Tax collected at source" if r["section"].startswith("206C") else "Other than salary",
                          "label": (r["deductor_name"] or r["tan"])[:200], "value": format(r["tds_deposited"], "f"), "extracted_text": r["line"][:300], "accepted": True,
                          "confidence": Decimal("0.95"), "method": "deductor line",
                          "data": {k: str(v) for k, v in r.items() if k != "line"}})
        return Reading(items, pan=next(iter(parser.PAN_RE.findall(head.upper())), ""), ay=assessment_year(head), as_of=first_date(head))

    def commit(self, imp, items, user, options):
        if not items:
            raise BusinessRuleError("Every deductor was dropped, so there is nothing to commit.")
        decision = authority.decide(imp.ay, authority.FORM26AS_TARGETS, {name: True for name in authority.FORM26AS_TARGETS})
        if set(decision.write) != set(authority.FORM26AS_TARGETS):
            raise BusinessRuleError("The TDS / TCS row of this year's sheet does not accept imported figures.")
        comp = open_return(imp, user, options.get("filing_regime"))
        for old in Form26ASEntry.objects.filter(client=imp.client, ay=imp.ay, source="26AS"):
            old.delete()
        entries = [Form26ASEntry.objects.create(client=imp.client, ay=imp.ay, source="26AS", **{k: i.data[k] for k in (
            "tan", "deductor_name", "section", "amount_paid", "tds_deducted", "tds_deposited")}) for i in items]
        for e in entries:
            e.refresh_from_db()
        doc = file_document(imp)
        report = self.salary(comp, [e for e in entries if e.section == SALARY])
        self.table(comp, [e for e in entries if e.section != SALARY], doc)
        imp.computation = comp
        return report

    def salary(self, comp, entries) -> list[dict]:
        """TDS on salary belongs to the employer. A figure already there is never replaced: check SAL004 compares the two."""
        no_row = comp_services.why_not_for(comp, "employer") if entries else ""
        if no_row:
            return [left_out(f"Salary from {e.deductor_name or e.tan} ({e.tan})", "SHAPE_MISMATCH", f"{no_row} Ask the deductor to correct the section of this TDS.", e.amount_paid) for e in entries]
        report = []
        blocks = {b.meta.get("tan"): b for b in ComputationRow.objects.filter(computation=comp, sheet_node__key="employer") if b.meta.get("tan")}
        for e in entries:
            who, block = e.deductor_name or e.tan, blocks.get(e.tan)
            if block is None:
                report.append(left_out(f"Salary from {who} ({e.tan})", "BIFURCATION_MISSING", "26AS has only the total paid. Import this employer's Form 16, or add the employer with its salary details.", e.amount_paid))
                continue
            row = ComputationRow.objects.filter(computation=comp, sheet_node__key="tds_salary", parent_row=block).first()
            if row is None or row.value is None:
                comp_services.set_row_value(comp, "tds_salary", block, e.tds_deposited, "26AS")
        return report

    def table(self, comp, entries, doc):
        """TDS other than on salary: a line for the same TAN and section is brought up to date, a new one is added."""
        if not entries:
            return
        row = comp_services.get_schedule_row(comp, node_key="tds_tcs")
        lines = current_data(comp, row)["entries"]
        for e in entries:
            section = table_section(e.section)
            line = next((x for x in lines if x["tan"] == e.tan and x["section"] == section and not x.get("claim_ay")), None)
            new = {"income": str(e.amount_paid), "tds": str(e.tds_deposited), "claimed": str(e.tds_deposited), "name": e.deductor_name}
            if line is None:
                lines.append({"tan": e.tan, "section": section, "claim_ay": "", **new})
            elif section == "other" or section == "206C":  # several sections share the line
                twins = [t for t in entries if t.tan == e.tan and table_section(t.section) == section]
                total = lambda f: str(sum((getattr(t, f) for t in twins), Decimal(0)))
                line.update(new, income=total("amount_paid"), tds=total("tds_deposited"), claimed=total("tds_deposited"))
            else:
                partly = amount_of(line["claimed"]) != amount_of(line["tds"])  # the preparer claims only a part this year
                line.update({k: v for k, v in new.items() if v and not (partly and k == "claimed")})
        comp_services.save_schedule(comp, row, {"entries": lines}, source="26AS")
        row.refresh_from_db()
        row.document = doc
        row.save()


def assessment_year(text: str) -> str:
    """The assessment year a document names, whichever of the two years it prints first."""
    m = re.search(r"assessment\s*year\W{0,5}(20\d\d)\s*-\s*(?:20)?(\d\d)\b", text, re.I)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"financial\s*year\W{0,5}(20\d\d)\s*-\s*(?:20)?(\d\d)\b", text, re.I)
    if m:
        return f"{int(m.group(1)) + 1}-{(int(m.group(2)) + 1) % 100:02d}"
    years = [y for y in re.findall(r"\b(20\d\d)\s*-\s*(?:20)?(\d\d)\b(?!-)", text) if (int(y[0]) + 1) % 100 == int(y[1])]
    return "-".join(max(years)) if years else ""


def first_date(text: str) -> dt.date | None:
    """The day the statement was drawn up: the first full date it prints."""
    m = re.search(r"\b(\d{1,2})[-/. ](\d{1,2}|[A-Za-z]{3})[a-z]*[-/. ](20\d\d)\b", text)
    if not m:
        return None
    month = int(m.group(2)) if m.group(2).isdigit() else parser.MONTHS.get(m.group(2).lower(), 0)
    try:
        return dt.date(int(m.group(3)), month, int(m.group(1)))
    except ValueError:
        return None


def save_entry(client: Client, ay: str, data: dict, entry: Form26ASEntry | None = None) -> Form26ASEntry:
    """One line typed by hand."""
    tan = str(data.get("tan", entry.tan if entry else "")).upper().strip()
    if not is_valid_tan(tan):
        raise BusinessRuleError("TAN must be 4 letters, 5 digits, 1 letter.")
    e = entry or Form26ASEntry(client=client, ay=ay)
    e.tan = tan
    e.deductor_name = str(data.get("deductor_name", e.deductor_name))[:200]
    e.section = str(data.get("section", e.section) or SALARY).upper()[:10]
    for k in ("amount_paid", "tds_deducted", "tds_deposited"):
        if k in data:
            setattr(e, k, comp_services.parse_amount(data[k]) or Decimal(0))
    if "tds_deposited" not in data and entry is None:
        e.tds_deposited = e.tds_deducted
    if data.get("source") in ("26AS", "AIS", "MANUAL"):
        e.source = data["source"]
    e.save()
    return e
