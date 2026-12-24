"""
Annual Information Statement -> what the department already knows, kept beside the computation (comparison.py).

The AIS is evidence, not a source of truth: it counts some amounts twice, reports a joint account against one holder and
includes receipts that are not income. So a commit stores its lines for the comparison, and writes one into the
computation only where the preparer ticked "enter". A later download takes the place of the earlier one.

Reading goes by the information code of each line and the words of the column headings, not by position on the page. It
takes the PDF, a CSV, a table pasted from the screen, or JSON that is not encrypted.
"""
from __future__ import annotations

import csv
import io
import json
import re
from decimal import Decimal

from apps.computation import services as comp_services
from apps.computation.models import ComputationRow
from apps.core import clock

from . import authority, parser
from .ais_map import CATEGORIES, channel, classify
from .form26as import assessment_year, first_date
from .models import AisEntry, StagedImport
from .staging import Importer, Opened, Reading, Unreadable, amount_of, current_data, file_document, left_out, open_return, register

CODE = re.compile(r"(TDS|TCS|SFT|EXC|OTH|GST|REF)\s*-\s*[A-Z0-9.]+(-[A-Z]+)?(\s*\([A-Z0-9]+\))?", re.I)
MAX_PAGES = 80
# heading -> what the column holds; the first pattern that fits
COLUMNS = [("code", r"information code|^code"), ("description", r"description|category|^information$"), ("status", r"status"), ("quarter", r"quarter"),
           ("account", r"account (no|number)"), ("tds", r"\btds\b|\btcs\b|tax (deducted|collected|deposited)"), ("date", r"\bdate\b|reported on"),
           ("count", r"^count|no\. of"), ("source", r"source|deductor|reported by|name of"), ("unit", r"per unit|quantity|cost|fmv|fair market"),
           ("amount", r"amount|consideration|value|interest|dividend|rent")]


def name_of(source: str) -> str:
    """'STATE BANK OF INDIA (AAACS8577K.AZ904)' -> 'STATE BANK OF INDIA'."""
    return re.sub(r"\s+", " ", re.sub(r"\([^)]*(\)|$)", " ", source)).strip(" -,") or source.strip()


def same_name(source: str) -> str:
    return re.sub(r"\b(LTD|LIMITED|PVT|PRIVATE|THE|CO|COMPANY)\b|[^A-Z0-9]", "", name_of(source).upper())


def is_figure(cell: str) -> bool:
    return bool(cell) and parser.is_amount(cell.replace("Rs.", "").replace("\u20b9", "").strip())


def figure(cell: str) -> Decimal:
    return parser.to_amount(cell.replace("Rs.", "").replace("\u20b9", "").strip()) or Decimal(0)


# ---------------------------------------------------------------- the lines of the document

def headings(cells: list[str]) -> dict[str, int] | None:
    """Column -> position if this row is a row of headings."""
    if any(is_figure(c) for c in cells) or sum(bool(c) for c in cells) < 2:
        return None
    at: dict[str, int] = {}
    for i, c in enumerate(cells):
        what = next((k for k, pattern in COLUMNS if c and re.search(pattern, c, re.I)), None)
        if what and what not in at:
            at[what] = i
    return at if len(at) >= 2 and "amount" in at else None


def entries_from_rows(rows: list[list[str]]) -> list[dict]:
    """One entry per information code, with the dated lines printed under it."""
    out: list[dict] = []
    head: dict[str, int] = {}
    for row in rows:
        cells = [re.sub(r"\s+", " ", str(c or "")).strip() for c in row]
        at = headings(cells)
        if at is not None:
            head = at
            continue
        cell = lambda k: cells[head[k]] if k in head and head[k] < len(cells) else ""
        i = next((i for i, c in enumerate(cells) if CODE.fullmatch(c)), None)
        if i is not None or (cell("description") and is_figure(cell("amount")) and "code" in head):
            words = [c for j, c in enumerate(cells) if j != i and c and not is_figure(c) and not re.fullmatch(r"\d+", c)]
            figures = [c for j, c in enumerate(cells) if i is None or j > i for c in [c] if is_figure(c)]
            amount = cell("amount") if is_figure(cell("amount")) else (figures[-1] if figures else "")
            out.append({"code": cells[i] if i is not None else "", "description": cell("description") if "description" in head else (words[0] if words else ""),
                        "source": cell("source") if "source" in head else (words[1] if len(words) > 1 else ""), "amount": figure(amount) if amount else None, "details": []})
        elif out and is_figure(cell("amount")) and (cell("date") or cell("quarter")):
            out[-1]["details"].append({"quarter": (re.search(r"Q[1-4]", cell("quarter").upper()) or [""])[0], "date": iso_date(cell("date")), "account": cell("account"),
                                       "amount": figure(cell("amount")), "status": cell("status")})
    for e in out:
        if e["amount"] is None:
            e["amount"] = sum((d["amount"] for d in e["details"]), Decimal(0))
        gone = sum((d["amount"] for d in e["details"] if d["status"].lower().startswith("inactive")), Decimal(0))
        if gone and sum((d["amount"] for d in e["details"]), Decimal(0)) == e["amount"]:
            e["amount"] -= gone  # the source withdrew it
        e["details"] = [d for d in e["details"] if not d["status"].lower().startswith("inactive")]
        if sum((d["amount"] for d in e["details"]), Decimal(0)) != e["amount"]:
            e["details"] = [{**d, "amount": None} for d in e["details"]]  # its own amounts mean something else (price, cost)
    return [e for e in out if e["amount"]]


def iso_date(text: str) -> str:
    d = first_date(text)
    return d.isoformat() if d else ""


def rows_of_pdf(opened: Opened) -> tuple[list[list[str]], str, int]:
    import pdfplumber
    rows, words = [], []
    with pdfplumber.open(io.BytesIO(opened.raw), password=opened.password) as pdf:
        pages = pdf.pages
        for page in pages[:MAX_PAGES]:
            found = page.extract_tables()
            rows += [r for table in found for r in table]
            words.append(page.extract_text() or "")
            page.close()
        count = len(pages)
    text = "\n".join(words)
    if not any(CODE.fullmatch(re.sub(r"\s+", " ", str(c or "")).strip()) for r in rows for c in r):
        rows = [cells for line in text.splitlines() if (cells := cells_of_line(line))]
    return rows, text, count


def cells_of_line(line: str) -> list[str]:
    """A printed line without ruled columns: code, words, count, amount."""
    m = re.match(rf"\s*(?:\d+\s+)?({CODE.pattern})\s+(.*?)\s+(?:\d+\s+)?([\d,]+(?:\.\d\d?)?)\s*$", line, re.I)
    if not m:
        return []
    words = m.group(5)
    source = re.search(r"([A-Z][A-Z0-9 .&'-]+\s*\([A-Z0-9.]+\))\s*$", words)
    return [m.group(1), words[:source.start()] if source else words, source.group(1) if source else "", m.group(6)]


def rows_of_text(text: str) -> list[list[str]]:
    start = text.lstrip()[:1]
    if start in ("{", "["):
        try:
            return rows_of_json(json.loads(text))
        except ValueError as exc:
            raise Unreadable("The JSON file is damaged.") from exc
    if not CODE.search(text) and re.fullmatch(r"[A-Za-z0-9+/=\s]{200,}", text.strip()):
        raise Unreadable("This is the encrypted JSON made for the department's own AIS utility. Download the AIS as PDF instead, or export a CSV from the utility.")
    first = next((ln for ln in text.splitlines() if CODE.search(ln)), "")
    sep = next((s for s in "\t|^;," if any(CODE.fullmatch(c.strip(' "')) for c in first.split(s))), None)
    if sep is None or not first.count(sep):  # the comma in 12,500 does not make it a table
        return [cells for ln in text.splitlines() if (cells := cells_of_line(ln))]
    return list(csv.reader(io.StringIO(text), delimiter=sep))


def rows_of_json(node) -> list[list[str]]:
    """Every list of like records in the file, as a table with its keys for headings."""
    spaced = lambda k: re.sub(r"[_\s]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k))
    out: list[list[str]] = []
    if isinstance(node, dict):
        for v in node.values():
            out += rows_of_json(v)
    elif isinstance(node, list):
        for rec in node:
            if not isinstance(rec, dict):
                continue
            flat = {k: v for k, v in rec.items() if not isinstance(v, (dict, list))}
            out += [[spaced(k) for k in flat], ["" if v is None else str(v) for v in flat.values()]]
            out += rows_of_json({k: v for k, v in rec.items() if isinstance(v, (dict, list))})
    return out


# ---------------------------------------------------------------- the importer

@register
class AisImporter(Importer):
    kind = "AIS"
    document_type = "AIS"

    def read(self, imp: StagedImport, opened: Opened) -> Reading:
        if opened.format == "pdf":
            rows, text, pages = rows_of_pdf(opened)
        else:
            rows, text, pages = rows_of_text(opened.text), opened.text, 0
        entries = entries_from_rows(rows)
        if not entries:
            raise Unreadable("No information lines were found (codes such as SFT-016(SB) or TDS-194A). If this is an AIS, copy its tables from the screen and paste them here.")
        items = []
        for i, e in enumerate(entries):
            cat = classify(e["code"], e["description"])
            items.append({"key": f"a{i}", "kind": "row", "group": cat.label, "label": (name_of(e["source"]) or e["description"] or e["code"])[:200], "value": format(e["amount"], "f"),
                          "extracted_text": " | ".join(x for x in (e["code"], e["description"], e["source"]) if x)[:300], "accepted": True, "confidence": Decimal("0.90"),
                          "method": "information code" if e["code"] else "description",
                          "data": {"code": e["code"], "category": cat.key, "channel": channel(e["code"]), "description": e["description"], "source": e["source"], "amount": str(e["amount"]),
                                   "details": [{**d, "amount": None if d["amount"] is None else str(d["amount"])} for d in e["details"]], "can_enter": bool(cat.enter)}})
        head = text[:4000]
        drawn = re.search(r"(?:generated|download(?:ed)?|as)\s*(?:on|date)\W{0,5}(.{6,20})", head, re.I)
        pan = re.search(r"\bPAN\b.{0,60}?\b([A-Z]{5}\d{4}[A-Z])\b", head, re.S)
        return Reading(items, pan=pan.group(1) if pan else "", ay=assessment_year(head) if re.search(r"(assessment|financial)\s*year", head, re.I) else "",
                       as_of=(first_date(drawn.group(1)) if drawn else None) or clock.today(), facts={"pages": pages})

    def commit(self, imp, items, user, options):
        imp.as_of = imp.as_of or clock.today()
        for old in AisEntry.objects.filter(client=imp.client, ay=imp.ay):
            old.delete()
        for i in items:
            d = i.data
            AisEntry.objects.create(client=imp.client, ay=imp.ay, staged=imp, code=d["code"], category=d["category"], channel=d["channel"], description=d["description"][:300],
                                    source=d["source"][:300], amount=Decimal(i.value or 0), details=d["details"])
        doc = file_document(imp)
        report = []
        chosen = [i for i in items if i.enter and CATEGORIES[i.data["category"]].enter and amount_of(i.value)]
        if chosen:
            comp = open_return(imp, user, options.get("filing_regime"))
            imp.computation = comp
            report += self.enter(comp, chosen, doc)
        return report + self.not_enterable(items)

    def enter(self, comp, chosen, doc) -> list[dict]:
        """The lines the preparer asked for, written where they belong. One source is entered once, however often it is reported."""
        report, by_source = [], {}
        for i in chosen:
            by_source.setdefault((i.data["category"], same_name(i.data["source"])), {}).setdefault(i.data["channel"], []).append(i)
        for (category, _), channels in by_source.items():
            node, option, text_column = CATEGORIES[category].enter
            best = max(channels.values(), key=lambda lines: sum(amount_of(x.value) for x in lines))
            no_row = comp_services.why_not_for(comp, node)
            if no_row:
                report.append(left_out(f"{CATEGORIES[category].label}: {best[0].label}", "SHAPE_MISMATCH", f"{no_row} If it is income of this client all the same, check the status of the client.",
                                       sum(amount_of(x.value) for x in best)))
                continue
            for lines in channels.values():
                if lines is not best:
                    report.append(left_out(f"{CATEGORIES[category].label}: {lines[0].label} ({lines[0].data['code']})", "SOURCE_AMBIGUOUS",
                                           f"The same source also reports it under {best[0].data['code']}. It was entered once; add the difference by hand if these are two amounts.",
                                           sum(amount_of(x.value) for x in lines)))
            if set(authority.decide(comp.ay, {"amount": node}, {"amount": 1}).write) != {"amount"}:
                report.append(left_out(CATEGORIES[category].label, "ENGINE_OWNED", "Nothing to do: the sheet works this row out."))
                continue
            row = ComputationRow.objects.filter(computation=comp, sheet_node__key=node).first() or comp_services.insert_row(comp, node)
            data = current_data(comp, row)
            for line in best:
                kind = {"RD": "rd"}.get((re.search(r"\((\w+)\)", line.data["code"]) or ["", ""])[1], option) if option == "fd" else option
                if category == "dividend" and re.search(r"194K|mutual|fund", f"{line.data['code']} {line.data['source']}", re.I):
                    kind = "mf"
                for new in self.sheet_lines(line, kind, text_column):
                    if any(x["kind"] == kind and same_name(str(x.get(text_column) or "")) == same_name(new[text_column]) and amount_of(x["amount"]) == amount_of(new["amount"])
                           and (x.get("received_on") or "") == new.get("received_on", "") for x in data["items"]):
                        continue  # entered before
                    data["items"].append(new)
            comp_services.save_schedule(comp, row, data, source="AIS")
            row.refresh_from_db()
            row.document = doc
            row.save()
        return report

    def sheet_lines(self, line, kind, text_column) -> list[dict]:
        base, details = {"kind": kind, text_column: name_of(line.data["source"]) or line.label}, line.data["details"]
        if text_column == "company" and details and all(d["date"] and d["amount"] for d in details):
            return [{**base, "received_on": d["date"], "amount": d["amount"]} for d in details]  # interest u/s 234C goes by the date
        if text_column == "bank" and len({d["account"] for d in details}) == 1:
            base["account"] = details[0]["account"]
        return [{**base, "amount": line.value}]

    def not_enterable(self, items) -> list[dict]:
        todo = {
            "salary": ("BIFURCATION_MISSING", "AIS has only the total. Import the Form 16, or enter the salary details."),
            "rent": ("BIFURCATION_MISSING", "AIS has only the rent. Add the let-out property with its annual value, municipal taxes and interest."),
            "securities_sale": ("BIFURCATION_MISSING", "AIS has the sale value. The return needs cost, dates and, for old holdings, the value on 31-01-2018. Take them from the broker's statement."),
            "property_sale": ("SHAPE_MISMATCH", "A capital gain on property goes on ITR-2, which this version does not prepare."),
            "winnings": ("SHAPE_MISMATCH", "Winnings go on ITR-2, which this version does not prepare."),
            "business": ("BIFURCATION_MISSING", "AIS has the receipts, not the profit. Enter the profit under 'Profits and gains of Business or Profession'."),
            "other_receipts": ("SOURCE_AMBIGUOUS", "AIS does not say whether this is taxable or exempt. Enter it under 'Other', or in the list of exempt income."),
            "unmapped": ("SOURCE_AMBIGUOUS", "The code is not one this software knows. Judge by hand whether it is income."),
        }
        totals: dict[str, Decimal] = {}
        for i in items:
            totals[i.data["category"]] = totals.get(i.data["category"], Decimal(0)) + amount_of(i.value)
        return [left_out(CATEGORIES[k].label, *todo[k], figure=v) for k, v in totals.items() if k in todo and v]


@register
class TisImporter(Importer):
    """The TIS is the AIS added up by category. It is kept as a document of the client; its totals would only repeat the AIS."""
    kind = "TIS"
    document_type = "TIS"

    def read(self, imp, opened):
        head = opened.text[:4000]
        pan = re.search(r"\bPAN\b.{0,60}?\b([A-Z]{5}\d{4}[A-Z])\b", head, re.S)
        return Reading(pan=pan.group(1) if pan else "", ay=assessment_year(head), as_of=clock.today())

    def commit(self, imp, items, user, options):
        file_document(imp)
        return [left_out("Category totals of the TIS", "SHAPE_MISMATCH", "They are the AIS added up. Import the AIS: it has the lines behind each total. The TIS is kept with the client's documents.")]
