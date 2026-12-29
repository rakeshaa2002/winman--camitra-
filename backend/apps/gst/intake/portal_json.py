"""
Files of the GST network's own kind: nothing has to be assigned, so an import is one dialog.

  GSTR-1        a file the firm holds, made by another program or by Tally; or what the portal has
  GSTR-2B       the statement of input credit of a month or a quarter
  GSTR-2A       what suppliers filed, for a year: it goes on changing when somebody files late, which 2B does not show
  GSTR-9        the annual return as the portal worked it out; and its HSN summary, which is asked for by itself

Written from the published layouts of these files. What a file has that is not taken over is named in the report.
"""
from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

from apps.imports.models import StagedImport, StagedPart
from apps.imports.staging import Reading, Unreadable, left_out, register

from .. import annual, annual_file, lists
from ..entries import writable
from ..periods import MONTH, Period, financial_year
from ..sums import HEADS
from . import sheets
from .base import GstImporter, item

TAX = {"iamt": "igst", "camt": "cgst", "samt": "sgst", "csamt": "cess"}
STATEMENT_TAX = {"igst": "igst", "cgst": "cgst", "sgst": "sgst", "cess": "cess"}
NO_AMENDMENTS = "An amendment is not taken from a file. Enter it in its own table, where the whole original comes in with it."
PLATFORM = "Table 15 is filled in by the e-commerce operator itself. It is not in this software yet: enter it on the portal."
NOT_TAKEN = {"b2ba": "Amended B2B invoices", "b2cla": "Amended B2C (Large) invoices", "b2csa": "Amended B2C (others)", "expa": "Amended exports", "cdnra": "Amended notes, registered", "cdnura": "Amended notes, unregistered",
             "ata": "Amended advances", "txpda": "Amended adjustment of advances", "ecom": "Table 15", "supecoa": "Amended table 14", "ecoma": "Amended table 15"}
KNOWN = {"b2b", "b2cl", "b2cs", "exp", "cdnr", "cdnur", "nil", "at", "txpd", "hsn", "doc_issue", "supeco", *NOT_TAKEN}


def text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, Decimal | int | float):
        return sheets.as_text(value)
    return " ".join(writable(value).split())


def day(value) -> str:
    """As YYYY-MM-DD. What is not a date stays as it is and is refused where it would be used."""
    try:
        found = sheets.day(value)
    except ValueError:
        return text(value)
    return found.isoformat() if found else ""


def rows_of(value) -> list[dict]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else [value] if isinstance(value, dict) else []


class Taking:
    """Collects records and lines while a file is gone through."""
    def __init__(self):
        self.records, self.items, self.left, self.sections, self.n = [], [], [], {}, 0

    def record(self, section: str, part, facts: dict, cells: dict) -> int:
        """facts: the line as it came, under the names of the file."""
        heads = self.sections.setdefault(section, [])
        heads += [k for k in facts if k not in heads]
        self.records.append({"number": len(self.records) + 1, "section": section, "part": part, "facts": {k: text(v) for k, v in facts.items()}, "cells": {k: v for k, v in cells.items() if v not in ("", None)}})
        return len(self.records)

    def document(self, section: str, dest: str, part, facts: dict, head: dict, lines: list[tuple[dict, dict]], **more):
        """lines: [(as it came, its cells)]. Two lines at one rate become one: that is how the portal counts."""
        self.n += 1
        doc, by_rate = f"{section}:{self.n}", {}
        for came, cells in lines or [({}, {})]:
            n = self.record(section, part, {**facts, **came}, {**head, **cells})
            rate = cells.get("gst_rate", "")
            if rate not in by_rate:
                by_rate[rate] = ({**head, **cells}, [n])
                continue
            held, raw = by_rate[rate]
            raw.append(n)
            for name in ("taxable_value", "igst", "cgst", "sgst", "cess", "quantity"):
                if cells.get(name) or held.get(name):
                    held[name] = f"{Decimal(held.get(name) or 0) + Decimal(cells.get(name) or 0):f}"
        if not lines:
            more = {"problem": "There are no amounts by rate of tax in the file.", "reason": "BIFURCATION_MISSING", "todo": "Enter it in the return from the invoice.", **more}
        for i, (cells, raw) in enumerate(by_rate.values(), 1):
            self.items.append(item(f"{doc}:{i}", dest, cells, raw, doc=doc, **more))

    def keep(self, importer: GstImporter, imp: StagedImport):
        for r in self.records:
            facts = r.pop("facts")
            r["row"] = [facts.get(h, "") for h in self.sections[r["section"]]]
        importer.keep_records(imp, self.records)


class JsonImporter(GstImporter):
    def documents(self, imp: StagedImport) -> Iterator[tuple[StagedPart, str, dict]]:
        for part in imp.parts.all():
            if part.request_id and part.request.result_ref_id:
                yield part, "The answer of the portal", part.request.result_ref.content
            elif part.file:
                with part.file.open("rb") as fh:
                    inside = sheets.unpack(part.original_name, fh.read())
                for name, raw in inside:
                    if name.lower().endswith((".json", ".txt")) or len(inside) == 1:
                        yield part, name, sheets.read_json(name, raw)

    def about(self, imp: StagedImport, name: str, number: str, code: str) -> str:
        """Why this file is not the one that was asked for, or ''."""
        if number and number.upper() != imp.registration.gstin:
            return f"{name} is of GSTIN {number}, not of {imp.registration.gstin}."
        if code and code != Period(imp.period_start, imp.period_end, imp.period_type).portal_code:
            return f"{name} is for {code[:2]}-{code[2:]}, not for {Period(imp.period_start, imp.period_end, imp.period_type).label}. Choose that period, or another file."
        return ""

    def more_exceptions(self, imp, board):
        return imp.layout.get("left") or []

    def finish(self, imp, t: Taking, **facts) -> Reading:
        t.keep(self, imp)
        return Reading(t.items, facts={"layout": {**imp.layout, "sections": t.sections, "left": t.left, **facts}})


def taxes(x: dict, names: dict) -> dict:
    return {to: text(x.get(of)) or "0" for of, to in names.items()}


def line(x: dict) -> tuple[dict, dict]:
    d = x.get("itm_det") if isinstance(x.get("itm_det"), dict) else x
    return d, {"gst_rate": text(d.get("rt")), "taxable_value": text(d.get("txval")) or "0", **taxes(d, TAX)}


def facts_of(*parts: dict) -> dict:
    """The plain values of a document, without the lists in it."""
    return {k: v for p in parts for k, v in p.items() if not isinstance(v, list | dict)}


# ---------------------------------------------------------------- GSTR-1

class Sales(JsonImporter):
    def read(self, imp, opened) -> Reading:
        t, seen = Taking(), 0
        for part, name, doc in self.documents(imp):
            doc = doc.get("data") if isinstance(doc.get("data"), dict) and not KNOWN & set(doc) else doc
            wrong = self.about(imp, name, text(doc.get("gstin")), text(doc.get("fp") or doc.get("ret_period")))
            if wrong:
                return Reading(status="refused", error=wrong)
            if not (KNOWN & set(doc)) and not doc.get("gstin") and imp.origin != "PORTAL":
                raise Unreadable(f"{name}: this is not the JSON of a GSTR-1.")
            seen += 1
            sales(t, part, doc, imp.registration.state_code)
        if not seen:
            raise Unreadable("There is no JSON file in it.")
        return self.finish(imp, t)


def sales(t: Taking, part, doc: dict, own: str):
    """Every table of a GSTR-1 file."""
    for c in rows_of(doc.get("b2b")):
        for x in rows_of(c.get("inv")):
            kind = text(x.get("inv_typ")) or "R"
            dest = "B2B" if kind == "R" else "SEZ"
            more = {} if kind in lists.values(lists.NOTE_SUPPLY) else {"problem": f"Invoice type '{kind}' is not in this software.", "reason": "SHAPE_MISMATCH", "todo": "Enter it on the portal."}
            t.document("b2b", dest, part, facts_of({"ctin": c.get("ctin")}, x), {**_head(x, "inum", "idt"), "counterparty_gstin": text(c.get("ctin")).upper(), "supply_type": kind, "reverse_charge": _yes(x.get("rchrg")), "ecom_gstin": text(x.get("etin")), **_in_state(x, own, kind)}, [line(i) for i in rows_of(x.get("itms"))], **more)
    for c in rows_of(doc.get("b2cl")):
        for x in rows_of(c.get("inv")):
            t.document("b2cl", "B2CL", part, facts_of({"pos": c.get("pos")}, x), {**_head({"pos": c.get("pos"), **x}, "inum", "idt"), "ecom_gstin": text(x.get("etin"))}, [line(i) for i in rows_of(x.get("itms"))])
    consumers: dict[tuple, list] = {}
    for x in rows_of(doc.get("b2cs")):
        consumers.setdefault((text(x.get("etin")), text(x.get("pos")) or own), []).append((facts_of(x), line(x)[1]))
    for (operator, pos), lines in consumers.items():
        t.document("b2cs", "B2CE" if operator else "B2C", part, {}, {"place_of_supply": pos, "ecom_gstin": operator}, lines)
    for c in rows_of(doc.get("exp")):
        for x in rows_of(c.get("inv")):
            t.document("exp", "EXP", part, facts_of({"exp_typ": c.get("exp_typ")}, x), {**_head(x, "inum", "idt"), "export_type": text(c.get("exp_typ")) or "WPAY", "port_code": text(x.get("sbpcode")), "shipping_bill_no": text(x.get("sbnum")), "shipping_bill_date": day(x.get("sbdt"))}, [line(i) for i in rows_of(x.get("itms"))])
    for c in rows_of(doc.get("cdnr")):
        for x in rows_of(c.get("nt")):
            kind = text(x.get("inv_typ")) or "R"
            t.document("cdnr", "CDNR", part, facts_of({"ctin": c.get("ctin")}, x), {**_head(x, "nt_num", "nt_dt"), "counterparty_gstin": text(c.get("ctin")).upper(), "note_type": text(x.get("ntty")), "supply_type": kind, "reverse_charge": _yes(x.get("rchrg")), **_in_state(x, own, kind)}, [line(i) for i in rows_of(x.get("itms"))])
    for x in rows_of(doc.get("cdnur")):
        t.document("cdnur", "CDNUR", part, facts_of(x), {**_head(x, "nt_num", "nt_dt"), "note_type": text(x.get("ntty")), "note_on": text(x.get("typ"))}, [line(i) for i in rows_of(x.get("itms"))])
    for x in rows_of((doc.get("nil") or {}).get("inv")):
        cells = {"supply_kind": text(x.get("sply_ty")), "nil_rated": text(x.get("nil_amt")) or "0", "exempted": text(x.get("expt_amt")) or "0", "non_gst": text(x.get("ngsup_amt")) or "0"}
        if any(Decimal(cells[n]) for n in ("nil_rated", "exempted", "non_gst")):
            t.document("nil", "NIL", part, facts_of(x), {}, [({}, cells)])
    for section, dest in (("at", "ADVR"), ("txpd", "ADVA")):
        for x in rows_of(doc.get(section)):
            t.document(section, dest, part, facts_of(x), {"place_of_supply": text(x.get("pos")) or own}, [(i, {"gst_rate": text(i.get("rt")), "taxable_value": text(i.get("ad_amt")) or "0", **taxes(i, TAX)}) for i in rows_of(x.get("itms"))])
    platforms = doc.get("supeco") if isinstance(doc.get("supeco"), dict) else {}
    for name, dest in (("clttx", "ECOT"), ("paytx", "ECOP")):
        for x in rows_of(platforms.get(name)):
            t.document(f"supeco {name}", dest, part, facts_of(x), {"operator_gstin": text(x.get("etin")).upper(), "taxable_value": text(x.get("suppval")) or "0", **{n: text(x.get(n)) or "0" for n in ("igst", "cgst", "sgst", "cess")}}, [({}, {})])
    _hsn(t, part, doc.get("hsn"))
    for kind in rows_of((doc.get("doc_issue") or {}).get("doc_det")):
        number = text(kind.get("doc_num"))
        for x in rows_of(kind.get("docs")):
            t.document("doc_issue", "DOC" if number in lists.values(lists.DOCUMENT) else "CHALLAN", part, facts_of({"doc_num": number, "doc_typ": kind.get("doc_typ")}, x),
                       {"nature": number, "from_no": text(x.get("from")), "to_no": text(x.get("to")), "total": text(x.get("totnum")), "cancelled": text(x.get("cancel")) or "0"}, [({}, {})])
    for section, value in doc.items():
        if isinstance(value, list | dict) and value and (section in NOT_TAKEN or section not in KNOWN):
            t.left.append(left_out(f"{NOT_TAKEN.get(section, 'Not known')} ({section})", "SHAPE_MISMATCH", PLATFORM if section.startswith("ecom") else NO_AMENDMENTS if section in NOT_TAKEN else "This software does not know this part of the file. Look at it on the portal.", f"{len(value)} entries" if isinstance(value, list) else ""))


def _head(x: dict, number: str, date: str) -> dict:
    return {"doc_no": text(x.get(number)).upper(), "doc_date": day(x.get(date)), "invoice_value": text(x.get("val")), "place_of_supply": text(x.get("pos")), "irn": text(x.get("irn")), "irn_date": day(x.get("irngendate"))}


def _yes(value) -> str:
    return "yes" if text(value).upper() in ("Y", "YES") else "no"


def _in_state(x: dict, own: str, kind: str) -> dict:
    """IGST on a supply within the state is there because it was declared. SEZ supplies carry it anyway."""
    has = any(line(i)[1]["igst"] not in ("0", "") for i in rows_of(x.get("itms")))
    return {"igst_same_state": "yes"} if has and text(x.get("pos")) == own and kind in ("R", "DE") else {}


def _hsn(t: Taking, part, found):
    if not isinstance(found, dict):
        return
    for name, to in (("data", ""), ("hsn_b2b", "B2B"), ("hsn_b2c", "B2C")):
        for x in rows_of(found.get(name)):
            hsn_line(t, part, x, to, f"hsn {to}".strip())


def hsn_line(t: Taking, part, x: dict, to: str, section: str):
    code = text(x.get("hsn_sc"))
    service = code.startswith("99")
    unit = text(x.get("uqc")).upper().split("-")[0].strip()
    more = {} if x.get("rt") is not None else {"problem": f"HSN {code}: the file gives no rate of tax for it.", "reason": "BIFURCATION_MISSING", "todo": "Type the rate.", "of": ["gst_rate"]}
    t.document(section, "HSN", part, facts_of(x), {"supplied_to": to, "hsn_code": code, "description": text(x.get("desc")), "is_service": "yes" if service else "no", "uqc": "" if service else unit, "quantity": "0" if service else text(x.get("qty")) or "0"}, [({}, {**line(x)[1]})], **more)


@register
class SalesFile(Sales):
    kind = "GSTR1_JSON"


@register
class SalesOfTally(Sales):
    kind = "GSTR1_TALLY"


# ---------------------------------------------------------------- what suppliers filed

class Statement(JsonImporter):
    credit = {"isd": "Credits of input service distributors", "isda": "Amended credits of input service distributors", "impga": "Amended imports of goods", "impgseza": "Amended imports from an SEZ"}

    def supplier(self, c: dict) -> dict:
        return {"counterparty_gstin": text(c.get("ctin")).upper(), "counterparty_name": text(c.get("trdnm") or c.get("trdnme")), "supplier_filed_on": day(c.get("supfildt") or c.get("fldtr1"))}


@register
class Gstr2b(Statement):
    kind = "GSTR2B_JSON"
    REASONS = {"P": "Place of supply is the supplier's state, not the client's", "C": "The supplier filed after the last day for taking the credit"}

    def read(self, imp, opened) -> Reading:
        t, made_on = Taking(), ""
        for part, name, doc in self.documents(imp):
            data = doc.get("data") if isinstance(doc.get("data"), dict) else doc
            found = data.get("docdata")
            if not isinstance(found, dict) and "rtnprd" not in data:
                raise Unreadable(f"{name}: this is not a GSTR-2B.")
            wrong = self.about(imp, name, text(data.get("gstin")), text(data.get("rtnprd")))
            if wrong:
                return Reading(status="refused", error=wrong)
            made_on = day(data.get("gendt")) or made_on
            self._documents(t, part, found or {}, imp.form)
            if data.get("itcsumm"):
                t.left.append(left_out("Summary of the input credit", "ENGINE_OWNED", "Nothing to do. It is what the documents add up to."))
        return self.finish(imp, t, made_on=made_on)

    def _documents(self, t, part, found: dict, dest: str):
        for section, amended in (("b2b", ""), ("b2ba", "yes")):
            for c in rows_of(found.get(section)):
                for x in rows_of(c.get("inv")):
                    t.document(section, dest, part, facts_of(self._of(c), x), {**self.supplier(c), **self._head(x, "inum", "INV"), "amended": amended, "original_no": text(x.get("oinum")), "original_date": day(x.get("oidt"))}, self._lines(x))
        for section, amended in (("cdnr", ""), ("cdnra", "yes")):
            for c in rows_of(found.get(section)):
                for x in rows_of(c.get("nt")):
                    t.document(section, dest, part, facts_of(self._of(c), x), {**self.supplier(c), **self._head(x, "ntnum", "DN" if text(x.get("typ") or x.get("ntty")).upper().startswith("D") else "CN"), "amended": amended, "original_no": text(x.get("ontnum")), "original_date": day(x.get("ontdt"))}, self._lines(x))
        for section, amended in (("isd", ""), ("isda", "yes")):
            for c in rows_of(found.get(section)):
                for x in rows_of(c.get("doclist")):
                    t.document(section, dest, part, facts_of(self._of(c), x), {**self.supplier(c), "doc_kind": "ISD", "doc_no": text(x.get("docnum")).upper(), "doc_date": day(x.get("docdt")), "itc_available": text(x.get("itcelg")), "amended": amended, "original_no": text(x.get("odocnum")), "original_date": day(x.get("odocdt"))}, [({}, taxes(x, STATEMENT_TAX))])
        for x in rows_of(found.get("impg")):
            self._bill(t, part, x, {}, dest)
        for c in rows_of(found.get("impgsez")):
            for x in rows_of(c.get("boe")):
                self._bill(t, part, x, c, dest)
        taken = {"b2b", "b2ba", "cdnr", "cdnra", "isd", "isda", "impg", "impgsez"}
        t.left += [left_out(f"Part '{s}' of the statement", "SHAPE_MISMATCH", "This software does not know this part. Look at it on the portal.", f"{len(v)} entries") for s, v in found.items() if s not in taken and isinstance(v, list) and v]

    def _of(self, c: dict) -> dict:
        return {k: c.get(k) for k in ("ctin", "trdnm", "supfildt", "supprd")}

    def _head(self, x: dict, number: str, kind: str) -> dict:
        why = text(x.get("rsn"))
        return {"doc_kind": kind, "doc_no": text(x.get(number)).upper(), "doc_date": day(x.get("dt")), "invoice_value": text(x.get("val")), "place_of_supply": text(x.get("pos")), "reverse_charge": _yes(x.get("rev")), "itc_available": text(x.get("itcavl")),
                **({"supply_type": of} if (of := text(x.get("suptyp") or x.get("inv_typ") or (x.get("typ") if number == "inum" else ""))) in lists.values(lists.NOTE_SUPPLY) else {}), "itc_reason": self.REASONS.get(why, why), "irn": text(x.get("irn"))}

    def _lines(self, x: dict) -> list:
        """By rate if the statement has it. Since it no longer gives the rates, only the sum: the rate then stays blank."""
        items = rows_of(x.get("items"))
        of = lambda d: {"gst_rate": text(d.get("rt")), "taxable_value": text(d.get("txval")) or "0", **taxes(d, STATEMENT_TAX)}  # noqa: E731
        return [(d, of(d)) for d in items] or [({}, of(x))]

    def _bill(self, t, part, x: dict, c: dict, dest: str):
        port = text(x.get("portcode"))
        t.document("impgsez" if c else "impg", dest, part, facts_of({k: c.get(k) for k in ("ctin", "trdnm") if c}, x), {"doc_kind": "BOE", "counterparty_gstin": text(c.get("ctin")).upper(), "counterparty_name": text(c.get("trdnm")) or f"Import of goods{', port ' + port if port else ''}", "doc_no": text(x.get("boenum")).upper(),
                   "doc_date": day(x.get("boedt")), "itc_available": "Y", "amended": "yes" if text(x.get("isamd")).upper() == "Y" else ""}, [({}, {"taxable_value": text(x.get("txval")) or "0", **taxes(x, STATEMENT_TAX)})])


@register
class Gstr2a(Statement):
    """For a year, out of the files of its months. A month without a file is named."""
    kind = "GSTR2A_JSON"
    several = True

    def read(self, imp, opened) -> Reading:
        t, months = Taking(), set()
        for part, name, doc in self.documents(imp):
            doc = doc.get("data") if isinstance(doc.get("data"), dict) else doc
            code = text(doc.get("fp") or doc.get("ret_period"))
            wrong = self.about(imp, name, text(doc.get("gstin")), "")
            year = {p.portal_code: p for p in Period.each(MONTH, imp.period_start, imp.period_end)}
            if not wrong and code and code not in year:
                wrong = f"{name} is for {code[:2]}-{code[2:]}, which is not in FY {Period(imp.period_start, imp.period_end, imp.period_type).financial_year}."
            if wrong:
                return Reading(status="refused", error=wrong)
            if not code and not {"b2b", "cdn", "cdnr"} & set(doc):
                raise Unreadable(f"{name}: this is not a GSTR-2A.")
            months.add(code)
            self._documents(t, part, doc, imp.form)
        missing = [p.label for code, p in year.items() if code not in months] if months else []
        if missing:
            t.left.append(left_out(f"No file for {', '.join(missing)}", "SHAPE_MISMATCH", "Download GSTR-2A of these months and import the year again with all its files."))
        return self.finish(imp, t, missing=missing)

    def notice(self, imp):
        gone = imp.layout.get("missing") or []
        return f"There is no file for {', '.join(gone)}: the year is not complete." if gone else ""

    def _documents(self, t, part, doc: dict, dest: str):
        for section, amended in (("b2b", ""), ("b2ba", "yes")):
            for c in rows_of(doc.get(section)):
                for x in rows_of(c.get("inv")):
                    t.document(section, dest, part, facts_of({k: c.get(k) for k in ("ctin", "cfs", "fldtr1", "flprdr1")}, x), {**self.supplier(c), "doc_kind": "INV", "doc_no": text(x.get("inum")).upper(), "doc_date": day(x.get("idt")), "invoice_value": text(x.get("val")), "place_of_supply": text(x.get("pos")),
                               "reverse_charge": _yes(x.get("rchrg")), "irn": text(x.get("irn")), "amended": amended, "original_no": text(x.get("oinum")), "original_date": day(x.get("oidt"))}, [line(i) for i in rows_of(x.get("itms"))])
        for section, amended in (("cdn", ""), ("cdnr", ""), ("cdna", "yes"), ("cdnra", "yes")):
            for c in rows_of(doc.get(section)):
                for x in rows_of(c.get("nt")):
                    t.document(section, dest, part, facts_of({k: c.get(k) for k in ("ctin", "cfs", "fldtr1", "flprdr1")}, x), {**self.supplier(c), "doc_kind": "DN" if text(x.get("ntty")).upper() == "D" else "CN", "doc_no": text(x.get("nt_num")).upper(), "doc_date": day(x.get("nt_dt")), "invoice_value": text(x.get("val")),
                               "place_of_supply": text(x.get("pos")), "reverse_charge": _yes(x.get("rchrg")), "amended": amended, "original_no": text(x.get("ont_num") or x.get("inum")), "original_date": day(x.get("ont_dt") or x.get("idt"))}, [line(i) for i in rows_of(x.get("itms"))])
        taken = {"b2b", "b2ba", "cdn", "cdnr", "cdna", "cdnra"}
        t.left += [left_out(f"{self.credit.get(s, 'Part')} ({s})", "SHAPE_MISMATCH", "Not taken from GSTR-2A. GSTR-2B has the credits of distributors and of imports; for the rest look on the portal.", f"{len(v)} entries") for s, v in doc.items() if s not in taken and isinstance(v, list) and v]


# ---------------------------------------------------------------- the annual return

PLACES = {"table4": annual_file.TABLE4, "table5": annual_file.TABLE5, "table6": annual_file.TABLE6_ONE, "table7": annual_file.TABLE7, "table8": annual_file.TABLE8}  # name in the file -> row of the form
PAID = {name: k for k, name in annual_file.PAID.items()}
PAID_BY = {"txpyble": "payable", "txpaid_cash": "cash", **{f"tax_paid_itc_{annual_file.NAMES[h]}": f"by_{h}" for h in HEADS}}
HSN_TABLES = {"table17": ("", "HSN of outward supplies"), "table18": ("INW", "HSN of inward supplies")}


class Annual(JsonImporter):
    def each(self, imp):
        for part, name, doc in self.documents(imp):
            doc = doc.get("data") if isinstance(doc.get("data"), dict) else doc
            if not any(k.startswith("table") for k in doc):
                raise Unreadable(f"{name}: this is not a GSTR-9.")
            wrong = self.about(imp, name, text(doc.get("gstin")), text(doc.get("fp") or doc.get("ret_period")))
            yield part, doc, wrong


@register
class Gstr9(Annual):
    kind = "GSTR9_JSON"

    def read(self, imp, opened) -> Reading:
        t = Taking()
        self.fy, self.lines = financial_year(imp.period_start), annual.lines("GSTR9", imp.period_start)
        for part, doc, wrong in self.each(imp):
            if wrong:
                return Reading(status="refused", error=wrong)
            for table, value in doc.items():
                if table in HSN_TABLES:
                    t.left.append(left_out(HSN_TABLES[table][1], "SHAPE_MISMATCH", "It is fetched by itself: use 'HSN summary of GSTR-9'."))
                elif table.startswith("table") and isinstance(value, dict):
                    self._table(t, part, table, value)
        return self.finish(imp, t)

    def _table(self, t, part, table: str, value: dict):
        places, unknown = PLACES.get(table, {}), []
        number = table.removeprefix("table")
        for name, x in value.items():
            if not isinstance(x, dict | list):
                continue
            if table == "table9" and name in PAID and isinstance(x, dict):
                self._paid(t, part, name, x)
            elif table == "table6" and name in annual_file.TABLE6 and isinstance(x, list):  # split into inputs, capital goods and input services
                for one in x:
                    if text(one.get("itc_typ")) in annual_file.KINDS:
                        self._figures(t, part, table, name, f"{annual_file.TABLE6[name]}_{text(one.get('itc_typ'))}", one)
            elif name in places and isinstance(x, dict):
                self._figures(t, part, table, name, places[name], x)
            else:
                unknown.append(name)
        if unknown:
            t.left.append(left_out(f"GSTR-9, table {number}: {', '.join(unknown)}", "SHAPE_MISMATCH", "It is not taken from this file. If it is needed, enter it in the return. It stays readable under 'The file as it came'.", ""))
            for name in unknown:
                for x in rows_of(value[name]):
                    t.record(table, part, facts_of({"line": name}, x), {})

    def _figures(self, t, part, table, name, place, x):
        amounts = {n: text(x[of]) for of, n in {"txval": "taxable_value", **TAX}.items() if x.get(of) is not None}
        if amounts:
            t.document(table, f"9.{place}", part, facts_of({"line": name}, x), {"place": place, "description": self.said(place)}, [({}, amounts)])

    def _paid(self, t, part, name, x):
        """Table 9: a tax has several amounts, each with a place of its own."""
        for of, column in PAID_BY.items():
            if x.get(of) is not None:
                place = f"9_{PAID[name]}.{column}"
                t.document("table9", f"9.{place}", part, facts_of({"line": name}, x), {"place": place, "description": f"{self.said(place.partition('.')[0])}: {annual.NAMES[column]}"}, [({}, {"taxable_value": text(x[of])})])

    def said(self, place: str) -> str:
        found = next((x for x in self.lines if x.key in (place, f"{place}@4B")), None)
        return f"{found.ref}. {annual.said(found.label, self.fy)}" if found else place


@register
class Gstr9Hsn(Annual):
    kind = "GSTR9_HSN"

    def read(self, imp, opened) -> Reading:
        t, seen = Taking(), False
        for part, doc, wrong in self.each(imp):
            if wrong:
                return Reading(status="refused", error=wrong)
            for table, (to, _) in HSN_TABLES.items():
                found = doc.get(table)
                seen = seen or found is not None
                for x in rows_of(found.get("items") if isinstance(found, dict) else found):
                    hsn_line(t, part, x, to, table)
        if not seen:
            raise Unreadable("There is no HSN summary in this file. It is a request of its own on the portal.")
        return self.finish(imp, t)
