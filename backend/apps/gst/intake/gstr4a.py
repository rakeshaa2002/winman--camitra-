"""
GSTR-4A: what the suppliers of a composition taxpayer filed, as the Excel file of the portal, one for each quarter.

GSTR-4 is for a year and wants one figure for each supplier, state and rate. GSTR-4A has every invoice, and beside them credit
notes, debit notes and amendments. The invoices of the four quarters are added up here, as formulas over the records, so that
the preparer sees what each figure is made of. The notes and amendments are not taken off: which note is about which invoice,
and at which rate, is a judgement about the books. They are listed, and each stays in the report until a formula names it.
"""
from __future__ import annotations

import re
from collections import defaultdict

from apps.imports.models import StagedImport
from apps.imports.staging import Reading, Unreadable, left_out, register

from .. import gstin as gst_number
from .. import rules
from . import formulas, sheets
from .base import GstImporter, item
from .board import SUM
from .portal_json import rows_of, text
from .routing import AMOUNTS

SHEETS = {"b2b": ("INVOICE", "Invoices"), "b2ba": ("AMENDED", "Amended invoices"), "cdnr": ("NOTE", "Credit and debit notes"), "cdn": ("NOTE", "Credit and debit notes"), "cdnra": ("AMENDED", "Amended notes"), "cdna": ("AMENDED", "Amended notes")}
# what a heading says, the first that fits; the upper of the two rows is put before the lower one
COLUMNS = (("original_no", r"original.*(invoice|note|document) (number|no\b)"), ("original_date", r"original.*(invoice|note|document) date"), ("counterparty_gstin", r"gstin"), ("counterparty_name", r"(trade|legal|supplier).*name|name of"), ("note_type", r"(note|document) type"),
           ("doc_no", r"(invoice|note|document) (number|no\b)"), ("doc_date", r"(invoice|note|document) date"), ("invoice_value", r"(invoice|note|document) value"), ("place_of_supply", r"place of supply"), ("reverse_charge", r"reverse charge"), ("taxable_value", r"taxable value"),
           ("igst", r"integrated tax|igst"), ("cgst", r"central tax|cgst"), ("sgst", r"state.*tax|sgst|utgst"), ("cess", r"\bcess\b"), ("gst_rate", r"\brate\b"))
NEEDED = ("counterparty_gstin", "doc_no", "gst_rate", "taxable_value")
FEWEST = 4
INVOICE_TOTAL = re.compile(r"-\s*total$", re.I)  # the portal writes a line with the sum below each invoice


def known(heading: str) -> bool:
    return any(re.search(pattern, heading) for _, pattern in COLUMNS)


@register
class Gstr4a(GstImporter):
    kind = "GSTR4A_EXCEL"
    several = True

    def read(self, imp: StagedImport, opened) -> Reading:
        records, sections, left, there, wrong = [], {}, [], [], []
        states = {s.name.lower(): s.code for s in rules.states(imp.period_end)}
        for part in imp.parts.all():
            if part.request_id and part.request.result_ref_id:
                self._answer(part, part.request.result_ref.content, records, sections, states)
                there.append(part.label)
                continue
            if not part.file:
                continue
            with part.file.open("rb") as fh:
                inside = sheets.unpack(part.original_name, fh.read())
            found = False
            for name, raw in inside:
                for title, rows in sheets.read_sheets(name, raw).items():
                    kind = SHEETS.get(sheets.plain(title).replace(" ", ""))
                    if kind:
                        found = True
                        self._sheet(part, kind, rows, records, sections, states)
                    elif rows and not re.search(r"read|summary|help|index", sheets.plain(title)):
                        left.append(left_out(f"{part.label}: sheet '{title}'", "SHAPE_MISMATCH", "GSTR-4 takes nothing from it. Look at it in the file.", f"{len(rows)} rows"))
            if not found:
                raise Unreadable(f"{part.original_name}: there is no sheet B2B in it, so it is not a GSTR-4A.")
            there.append(part.label)
        missing = [p.label for p in imp.parts.all() if p.label not in there]
        if missing:
            left.append(left_out(f"No GSTR-4A for {', '.join(missing)}", "SHAPE_MISMATCH", "Add the file of the quarter and import again. Until then the year is not complete."))
        groups = defaultdict(list)
        for n, r in enumerate(records, 1):
            r["number"] = n
            c = r["cells"]
            if r.pop("bad", None):
                wrong.append(n)
            elif c["what"] == "INVOICE":
                groups["INW_B2BR" if c["reverse_charge"] == "yes" else "INW_B2B", c["counterparty_gstin"], c["place_of_supply"], c["gst_rate"]].append(r)
        made = []
        for (dest, number, state, rate), rows in sorted(groups.items()):
            name = next((r["cells"]["counterparty_name"] for r in rows if r["cells"].get("counterparty_name")), "")
            made.append(item(f"sum:{dest}:{number}:{state}:{rate}", dest, {"counterparty_gstin": number, "counterparty_name": name, "place_of_supply": state, "gst_rate": rate}, [r["number"] for r in rows], name or number, SUM,
                             formulas=dict.fromkeys(AMOUNTS, formulas.adding([r["number"] for r in rows]))))
        self.keep_records(imp, records)
        return Reading(made, facts={"layout": {**imp.layout, "sections": sections, "left": left, "missing": missing, "quarters": there, "wrong": wrong}})

    def _sheet(self, part, kind, rows, records: list, sections: dict, states: dict):
        what, title = kind
        at = sheets.find_headings(rows, known, FEWEST)
        if at is None:
            if any(any(r) for r in rows):
                raise Unreadable(f"{part.original_name}: the headings of the sheet with {title.lower()} were not found.")
            return
        above, last = [], ""
        upper = rows[at - 1] if at and sum(1 for c in rows[at - 1] if c) > 1 else []  # with one cell it is a title, not a heading
        for i in range(max(len(rows[at]), len(upper))):  # a heading over several columns is in the first of them only
            last = upper[i] if i < len(upper) and upper[i] else last
            above.append(last)
        width = max(len(r) for r in rows[at:])
        said = [sheets.plain(f"{above[i] if i < len(above) else ''} {rows[at][i] if i < len(rows[at]) else ''}") for i in range(width)]
        below = rows[at + 1] if at + 1 < len(rows) else []
        body = at + 1
        if below and not any(gst_number.GSTIN_RE.match(c) for c in below) and sum(known(sheets.plain(c)) for c in below if c) >= 2:  # the lower row of the headings
            said = [f"{s} {sheets.plain(below[i]) if i < len(below) else ''}".strip() for i, s in enumerate(said)]
            body += 1
        place = {}
        for i, s in enumerate(said):
            name = next((n for n, pattern in COLUMNS if re.search(pattern, s)), None)
            if name and name not in place:
                place[name] = i
        lacking = [n for n in NEEDED if n not in place]
        if lacking:
            raise Unreadable(f"{part.original_name}: the sheet with {title.lower()} has no column for {', '.join(lacking).replace('_', ' ')}.")
        heads = [" ".join(dict.fromkeys(s.split())).capitalize() or f"Column {sheets.letters(i)}" for i, s in enumerate(said)]
        section = title
        sections[section] = heads if len(heads) >= len(sections.get(section, [])) else sections[section]
        for row in rows[body:]:
            if not any(row):
                continue
            get = lambda n: row[place[n]].strip() if n in place and place[n] < len(row) else ""  # noqa: B023, E731
            if INVOICE_TOTAL.search(get("doc_no")) or not get("doc_no") and not get("counterparty_gstin"):
                continue
            records.append({"section": section, "part": part, "row": row, **self._cells(what, get, states)})

    def _answer(self, part, doc: dict, records: list, sections: dict, states: dict):
        """The same, as the portal answers it to a program."""
        heads = ["ctin", "number", "date", "value", "pos", "rchrg", "type", "rt", "txval", "iamt", "camt", "samt", "csamt"]
        for name, of, number, date in (("b2b", "inv", "inum", "idt"), ("b2ba", "inv", "inum", "idt"), ("cdnr", "nt", "nt_num", "nt_dt"), ("cdn", "nt", "nt_num", "nt_dt"), ("cdnra", "nt", "nt_num", "nt_dt")):
            what, title = SHEETS[name]
            for c in rows_of(doc.get(name)):
                for x in rows_of(c.get(of)):
                    for i in rows_of(x.get("itms")) or [{}]:
                        d = i.get("itm_det") if isinstance(i.get("itm_det"), dict) else i
                        row = [text(v) for v in (c.get("ctin"), x.get(number), x.get(date), x.get("val"), x.get("pos"), x.get("rchrg"), x.get("ntty") or x.get("inv_typ"), d.get("rt"), d.get("txval"), d.get("iamt"), d.get("camt"), d.get("samt"), d.get("csamt"))]
                        names = ("counterparty_gstin", "doc_no", "doc_date", "invoice_value", "place_of_supply", "reverse_charge", "note_type", "gst_rate", "taxable_value", "igst", "cgst", "sgst", "cess")
                        found = {**dict(zip(names, row, strict=True)), "counterparty_name": text(c.get("trdnm"))}
                        sections[title] = heads
                        records.append({"section": title, "part": part, "row": row, **self._cells(what, lambda n, held=found: held.get(n, ""), states)})

    def _cells(self, what: str, get, states: dict) -> dict:
        number, state, bad = gst_number.normalise(get("counterparty_gstin")), get("place_of_supply"), []
        code = m[1] if (m := re.match(r"(\d{2})\b", state)) else states.get(state.lower(), "")
        if gst_number.problem(number):
            bad.append("GSTIN")
        out = {"what": what, "counterparty_gstin": number, "counterparty_name": get("counterparty_name"), "doc_no": get("doc_no").upper(), "place_of_supply": code or (gst_number.state_of(number) if not bad else ""), "reverse_charge": "yes" if get("reverse_charge").upper() in ("Y", "YES") else "no",
               "note_type": get("note_type")}
        for name in ("gst_rate", *AMOUNTS, "invoice_value"):
            try:
                n = sheets.number(get(name).rstrip("%"))
            except ValueError:
                n = None
                bad.append(name)
            if name == "gst_rate" and n is None and what == "INVOICE":
                bad.append(name)
            out[name] = "" if n is None else f"{n.normalize():f}" if name == "gst_rate" else f"{n:f}"
        try:
            out["doc_date"] = f"{sheets.day(get('doc_date')) or ''}"
        except ValueError:
            out["doc_date"] = ""
        return {"cells": out, **({"bad": True} if bad else {})}

    def notice(self, imp: StagedImport) -> str:
        gone = imp.layout.get("missing") or []
        said = f"There is no file for {', '.join(gone)}: the year is not complete. " if gone else ""
        n = imp.records.exclude(data__cells__what="INVOICE").count()
        return said + (f"{n} line{'s' if n != 1 else ''} of credit notes, debit notes or amendments {'are' if n != 1 else 'is'} not in the figures below. Take each off, or add it, where it belongs: name its record in the formula, for example =R1+R4-R9." if n else "")

    def more_exceptions(self, imp: StagedImport, board) -> list[dict]:
        used = set().union(*(getattr(i, "used", set()) for i in board.items if not i.dropped)) if board.items else set()
        out = [*(imp.layout.get("left") or [])]
        for r in imp.records.select_related("part"):
            c = r.data["cells"]
            who = c.get("counterparty_name") or c.get("counterparty_gstin")
            name = f"{c.get('doc_no')} of {who}, {r.part.label if r.part_id else ''}"
            if r.number in (imp.layout.get("wrong") or []):
                if r.number not in used:
                    out.append({**left_out(f"Record R{r.number}: {name}", "SHAPE_MISMATCH", "Its GSTIN, rate or amounts cannot be read. Look at the record and add it to the right row.", c.get("taxable_value")), "why": "The line is not complete.", "rows": [r.number]})
            elif c["what"] != "INVOICE" and r.number not in used:
                kind = "Amendment" if c["what"] == "AMENDED" else "Debit note" if c.get("note_type", "").upper().startswith("D") else "Credit note"
                out.append({**left_out(f"{kind} {name}", "BIFURCATION_MISSING", "GSTR-4 wants one net figure for each supplier and rate. Decide which invoice it is about and at which rate, and change that row of the return.", c.get("taxable_value")),
                            "why": "GSTR-4A has it as a record of its own and does not say what it is to be taken off from.", "rows": [r.number]})
        return out
