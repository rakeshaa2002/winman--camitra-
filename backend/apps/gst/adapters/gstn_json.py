"""
A return in the JSON of the GST network, and the portal's files read back: its error report, and what it holds of GSTR-1.

Written from the published layouts of GSTR-1 (every table, with the amendment tables 9A, 9C, 10, 11 and 14A) and of GSTR-3B. NOT YET
TRIED AGAINST THE PORTAL'S OWN CHECK: until a file made here has been taken by the portal once, treat its answer as the test.

  build()      rows of GSTR-1 or IFF as one file. Only what is new, changed or to be deleted goes in: the portal keeps the
               rest as it is
  summary()    GSTR-3B, which is one file with everything in it and replaces what the portal has saved
  unpacked()   an error report as the portal serves it: a zip with one JSON file
  failures()   each complaint of a report with the row it is about
  documents()  every document in a file of the portal, for the record that is kept before a reset
"""
from __future__ import annotations

import datetime as dt
import io
import json
import zipfile

from . import Failure, Job, PortalError

AMOUNTS = ("taxable_value", "igst", "cgst", "sgst", "cess")
AMENDED = {"b2b": "b2ba", "b2cl": "b2cla", "b2cs": "b2csa", "exp": "expa", "cdnr": "cdnra", "cdnur": "cdnura"}
TABLE_OF = {"b2b": "B2B", "b2ba": "B2B", "b2cl": "B2CL", "b2cla": "B2CL", "b2cs": "B2C", "b2csa": "B2C", "exp": "EXP", "expa": "EXP", "cdnr": "CDNR", "cdnra": "CDNR", "cdnur": "CDNUR", "cdnura": "CDNUR",
            "nil": "NIL", "at": "ADV", "txpd": "ADV", "ata": "ADV", "txpda": "ADV", "supeco": "ECO", "supecoa": "ECO", "hsn": "HSN", "doc_issue": "DOC"}
OPERATORS = {"clttx": "TCS", "paytx": "PAYS"}  # table 14: the operator collects tax (section 52), or pays it (section 9(5))
WHOLE = ("hsn", "doc_issue")  # sent, and refused, as one table
MAX_REPORT = 32 * 1024 * 1024  # bytes of an unpacked error report: more than that is not one


def _figure(value) -> float:
    return float(value)


def _day(value: dt.date) -> str:
    return f"{value:%d-%m-%Y}"


def _taxes(line: dict, value="txval") -> dict:
    found = {"rt": _figure(line["gst_rate"]), value: _figure(line["taxable_value"]), "iamt": _figure(line["igst"]), "camt": _figure(line["cgst"]), "samt": _figure(line["sgst"]),
             "csamt": _figure(line["cess"]) + _figure(line.get("state_cess") or 0)}
    return {k: v for k, v in found.items() if v or k in ("rt", value)}


def _by_rate(lines: list[dict]) -> list[dict]:
    """The portal takes each rate of an invoice once; here a rate can have several lines, for different goods."""
    found: dict = {}
    for x in lines:
        same = found.setdefault(x["gst_rate"], {"gst_rate": x["gst_rate"], "state_cess": 0, **dict.fromkeys(AMOUNTS, 0)})
        for name in (*AMOUNTS, "state_cess"):
            same[name] += x.get(name) or 0
    return list(found.values())


def _items(row: dict, detail=True) -> list[dict]:
    return [{"num": i, "itm_det": _taxes(x)} if detail else _taxes(x) for i, x in enumerate(_by_rate(row["lines"]), 1)]


def _gone(row: dict) -> dict:
    return {"flag": "D"} if row["delete"] else {}


def _amends(row: dict, number="oinum", day="oidt") -> dict:
    """What the portal finds the filed document by. Only in the amendment tables."""
    return {number: row["original_no"], day: _day(row["original_date"])} if row.get("amendment") else {}


def _b2b(row):
    return row["counterparty_gstin"], {**_gone(row), **_amends(row), "inum": row["doc_no"], "idt": _day(row["doc_date"]), "val": _figure(row["invoice_value"]), "pos": row["place_of_supply"],
                                       "rchrg": "Y" if row["reverse_charge"] else "N", "inv_typ": row["supply_type"], **({"etin": row["ecom_gstin"]} if row.get("ecom_gstin") else {}), "itms": _items(row)}


def _b2cl(row):
    return row["place_of_supply"], {**_gone(row), **_amends(row), "inum": row["doc_no"], "idt": _day(row["doc_date"]), "val": _figure(row["invoice_value"]), **({"etin": row["ecom_gstin"]} if row.get("ecom_gstin") else {}), "itms": _items(row)}


def _exp(row):
    bill = {"sbnum": row["shipping_bill_no"], "sbdt": _day(row["shipping_bill_date"])} if row.get("shipping_bill_no") and row.get("shipping_bill_date") else {}
    return row["export_type"], {**_gone(row), **_amends(row), "inum": row["doc_no"], "idt": _day(row["doc_date"]), "val": _figure(row["invoice_value"]), **({"sbpcode": row["port_code"]} if row.get("port_code") else {}), **bill,
                                "itms": [{k: v for k, v in x.items() if k in ("rt", "txval", "iamt", "csamt")} for x in _items(row, detail=False)]}


def _note(row) -> dict:
    return {**_gone(row), **_amends(row, "ont_num", "ont_dt"), "ntty": row["note_type"], "nt_num": row["doc_no"], "nt_dt": _day(row["doc_date"]), "val": _figure(row["invoice_value"]), "pos": row["place_of_supply"]}


def _sply(line_or_row: dict, lines=None) -> str:
    return "INTER" if any(x["igst"] for x in (lines if lines is not None else [line_or_row])) else "INTRA"


def build(job: Job, rows: list[dict]) -> dict:
    """GSTR-1 or IFF. Raises PortalError for a table that has no place in the file, and sends nothing of it."""
    others = sorted({r["table"] for r in rows} - set(TABLE_OF.values()))
    if others:
        raise PortalError(f"These tables cannot be sent yet: {', '.join(others)}. Nothing was sent.")
    data: dict = {"gstin": job.gstin, "fp": job.portal_code}
    groups: dict[tuple[str, str], list] = {}
    for row in rows:
        table, amended = row["table"], bool(row.get("amendment"))
        section = lambda name: AMENDED[name] if amended else name  # noqa: E731
        if table == "B2B":
            of, invoice = _b2b(row)
            groups.setdefault((section("b2b"), of), []).append(invoice)
        elif table == "B2CL":
            of, invoice = _b2cl(row)
            groups.setdefault((section("b2cl"), of), []).append(invoice)
        elif table == "EXP":
            of, invoice = _exp(row)
            groups.setdefault((section("exp"), of), []).append(invoice)
        elif table == "CDNR":
            groups.setdefault((section("cdnr"), row["counterparty_gstin"]), []).append({**_note(row), "rchrg": "Y" if row["reverse_charge"] else "N", "inv_typ": row["supply_type"], "itms": _items(row)})
        elif table == "CDNUR":
            data.setdefault(section("cdnur"), []).append({"typ": row["note_on"], **_note(row), "itms": _items(row)})
        elif table == "B2C":
            kind = {"typ": "E", "etin": row["ecom_gstin"]} if row.get("ecom_gstin") else {"typ": "OE"}
            if amended:
                data.setdefault("b2csa", []).append({**_gone(row), "omon": f"{row['original_from']:%m%Y}", "sply_ty": _sply(None, row["lines"]), "pos": row["place_of_supply"], **kind, "itms": _items(row, detail=False)})
            else:
                data.setdefault("b2cs", []).extend({**_gone(row), "sply_ty": _sply(x), "pos": row["place_of_supply"], **kind, **_taxes(x)} for x in _by_rate(row["lines"]))
        elif table == "ADV":
            name = "at" if row["advance_kind"] == "RECEIVED" else "txpd"
            data.setdefault(name + ("a" if amended else ""), []).append({**_gone(row), **({"omon": f"{row['original_from']:%m%Y}"} if amended else {}), "pos": row["place_of_supply"], "sply_ty": _sply(None, row["lines"]), "itms": [_taxes(x, "ad_amt") for x in _by_rate(row["lines"])]})
        elif table == "ECO":
            name = next(k for k, kind in OPERATORS.items() if kind == row["operator_kind"])
            was = {"oetin": row["original_operator"], "omon": f"{row['original_from']:%m%Y}"} if amended else {}
            entry = {**_gone(row), **was, "etin": row["operator_gstin"], "suppval": _figure(row["taxable_value"]), **{t: _figure(row[t]) for t in ("igst", "cgst", "sgst", "cess")}}
            data.setdefault("supecoa" if amended else "supeco", {}).setdefault(name + ("a" if amended else ""), []).append(entry)
        elif table == "NIL":
            data.setdefault("nil", {"inv": []})["inv"].append({"sply_ty": row["supply_kind"], "nil_amt": _figure(row["nil_rated"]), "expt_amt": _figure(row["exempted"]), "ngsup_amt": _figure(row["non_gst"])})
        elif row.get("emptied"):  # there was something in this table, and now there is nothing
            data["hsn" if table == "HSN" else "doc_issue"] = {"flag": "D"}
        elif table == "HSN":
            part = {"B2B": "hsn_b2b", "B2C": "hsn_b2c"}.get(row.get("supplied_to") or "", "data")
            held = data.setdefault("hsn", {}).setdefault(part, [])
            held.append({"num": len(held) + 1, "hsn_sc": row["hsn_code"], "desc": row.get("description") or "", "uqc": row.get("uqc") or "NA", "qty": _figure(row["quantity"]), **_taxes(row)})
        elif table == "DOC":
            held = groups.setdefault(("doc_issue", row["nature"]), [])
            held.append({"num": len(held) + 1, "from": row["from_no"], "to": row["to_no"], "totnum": row["total"], "cancel": row["cancelled"], "net_issue": row["total"] - row["cancelled"]})
    inner = {"b2b": ("ctin", "inv"), "b2ba": ("ctin", "inv"), "b2cl": ("pos", "inv"), "b2cla": ("pos", "inv"), "exp": ("exp_typ", "inv"), "expa": ("exp_typ", "inv"), "cdnr": ("ctin", "nt"), "cdnra": ("ctin", "nt")}
    for (section, of), found in groups.items():
        if section == "doc_issue":
            data.setdefault("doc_issue", {"doc_det": []})["doc_det"].append({"doc_num": int(of), "docs": found})
        else:
            by, name = inner[section]
            data.setdefault(section, []).append({by: of, name: found})
    return data


def summary(job: Job, held: dict) -> dict:
    """GSTR-3B from its figures (lifecycle.summary_figures). One file with every table: it replaces what the portal has saved."""
    heads = lambda of: {"iamt": _figure(of.get("igst", 0)), "camt": _figure(of.get("cgst", 0)), "samt": _figure(of.get("sgst", 0)), "csamt": _figure(of.get("cess", 0))}  # noqa: E731
    supply = lambda of: {"txval": _figure(of.get("value", 0)), **heads(of)}  # noqa: E731
    out, itc = held["outward"], held["itc"]
    return {
        "gstin": job.gstin, "ret_period": job.portal_code,
        "sup_details": {"osup_det": supply(out["3.1(a)"]), "osup_zero": {k: v for k, v in supply(out["3.1(b)"]).items() if k in ("txval", "iamt", "csamt")}, "osup_nil_exmp": {"txval": _figure(out["3.1(c)"]["value"])},
                        "isup_rev": supply(out["3.1(d)"]), "osup_nongst": {"txval": _figure(out["3.1(e)"]["value"])}},
        "eco_dtls": {"eco_sup": {"txval": _figure(out["3.1.1(ii)"]["value"])}},
        "inter_sup": {name: [{"pos": s["place_of_supply"], "txval": _figure(s["taxable_value"]), "iamt": _figure(s["igst"])} for s in held["states"] if s["customer_kind"] == kind]
                      for name, kind in (("unreg_details", "URD"), ("comp_details", "COMP"), ("uin_details", "UIN"))},
        "itc_elg": {"itc_avl": [{"ty": ty, **heads(itc[key])} for ty, key in (("IMPG", "4(A)(1)"), ("IMPS", "4(A)(2)"), ("ISRC", "4(A)(3)"), ("ISD", "4(A)(4)"), ("OTH", "4(A)(5)"))],
                    "itc_rev": [{"ty": "RUL", **heads(held["reversed_by_rule"])}, {"ty": "OTH", **heads(itc["4(B)(2)"])}], "itc_net": heads(held["itc_net"]),
                    "itc_inelg": [{"ty": "RUL", **heads(itc["4(D)(1)"])}, {"ty": "OTH", **heads(itc["4(D)(2)"])}]},
        "inward_sup": {"isup_details": [{"ty": ty, "inter": _figure(held["exempt"][key]["inter"]), "intra": _figure(held["exempt"][key]["intra"])} for ty, key in (("GST", "5(1)"), ("NONGST", "5(2)"))]},
        "intr_ltfee": {"intr_details": heads(held["interest"]), "ltfee_details": heads(held["fee"])},
    }


# ---------------------------------------------------------------- what comes back

def unpacked(raw: bytes) -> dict:
    """An error report as the portal serves it: a zip with one JSON file in it. A JSON file by itself is taken too."""
    if raw[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as box:
                names = [n for n in box.infolist() if n.filename.lower().endswith(".json") and not n.is_dir()]
                if not names:
                    raise PortalError("There is no JSON file in this zip. Upload the error report as the portal gave it.")
                if sum(n.file_size for n in names) > MAX_REPORT:
                    raise PortalError("This zip unpacks to more than an error report can be.")
                raw = box.read(names[0])
        except zipfile.BadZipFile:
            raise PortalError("This zip cannot be opened. Download the error report from the portal again.") from None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise PortalError("This is not an error report of the portal: it is neither a zip nor a JSON file.") from None
    if not isinstance(data, dict):
        raise PortalError("This is not an error report of the portal.")
    return data.get("error_report") if isinstance(data.get("error_report"), dict) else data


def _date(text) -> dt.date | None:
    try:
        return dt.datetime.strptime(str(text), "%d-%m-%Y").date()
    except ValueError:
        return None


def _of_whole(entries) -> list[tuple[str, str]]:
    """(which codes or series, what is wrong) of tables 12 and 13. The network puts the message on the table or on its lines."""
    out = []

    def look(x, message=""):
        if isinstance(x, list):
            for one in x:
                look(one, message)
        elif isinstance(x, dict):
            said = " ".join(str(v) for v in (x.get("error_msg"), f"({x['error_cd']})" if x.get("error_cd") else "") if v) or message
            name = str(x.get("hsn_sc") or "") and f"HSN {x['hsn_sc']}" or (f"{x['from']} to {x.get('to')}" if x.get("from") else "")
            inner = [v for v in x.values() if isinstance(v, (list, dict))]
            if name or not inner:
                out.append((name, said or "Not taken by the portal"))
            for one in inner:
                look(one, said)
    look(entries)
    return list(dict.fromkeys(out)) or [("", "Not taken by the portal")]


def failures(report: dict, rows_of_pos=lambda pos: ()) -> list[Failure]:
    """Each complaint with the row it is about. One that names no row keeps its text only."""
    found = []
    for section, entries in (report or {}).items():
        table = TABLE_OF.get(section, "")
        if section in WHOLE:  # it went as a whole and is refused as a whole
            found += [Failure(f"{of}: {message}" if of else message, table) for of, message in _of_whole(entries)]
            continue
        if table == "ECO" and isinstance(entries, dict):  # its two blocks, one inside the other
            entries = [{**x, "kind": OPERATORS.get(name.removesuffix("a"), "")} for name, of in entries.items() for x in (of if isinstance(of, list) else [of]) if isinstance(x, dict)]
        for e in entries if isinstance(entries, list) else [entries]:
            if not isinstance(e, dict):
                continue
            message = " ".join(str(x) for x in (e.get("error_msg"), f"({e['error_cd']})" if e.get("error_cd") else "") if x) or "Not taken by the portal"
            keys = []
            if section in ("b2b", "b2ba", "cdnr", "cdnra"):
                number, day = ("nt_num", "nt_dt") if section.startswith("cdnr") else ("inum", "idt")
                for invoice in e.get("inv") or e.get("nt") or []:
                    if _date(invoice.get(day)):
                        keys.append(f"{invoice.get(number)} / {e.get('ctin')} / {_date(invoice.get(day))}")
            elif section in ("b2cl", "b2cla", "exp", "expa"):
                keys = [f"{i.get('inum')} / {_date(i.get('idt'))}" for i in e.get("inv") or [] if _date(i.get("idt"))]
            elif section in ("cdnur", "cdnura") and _date(e.get("nt_dt")):
                keys = [f"{e.get('nt_num')} / {_date(e.get('nt_dt'))}"]
            elif section in ("b2cs", "b2csa"):
                keys = list(rows_of_pos(str(e.get("pos"))))
            elif table == "ECO" and e.get("etin"):
                keys = [f"{e.get('kind')} / {e['etin']}"]
            found += [Failure(message, table, key) for key in keys] or [Failure(message)]
    return found


def documents(data: dict) -> list[list]:
    """Every document of a GSTR-1 file of the portal as one line: section, number, customer, date, value, taxable value, IRN.
    For the record that is kept before a reset; nothing is left out because it is not understood."""
    out = []

    def taxable(doc) -> float:
        return sum(float((i.get("itm_det") or i).get("txval") or 0) for i in doc.get("itms") or [])

    for section, entries in (data or {}).items():
        if TABLE_OF.get(section) == "ECO" and isinstance(entries, dict):
            out += [[f"{section} {name}", "", str(x.get("etin") or ""), "", "", float(x.get("suppval") or 0), ""] for name, of in entries.items() for x in of or [] if isinstance(x, dict)]
        if not isinstance(entries, list):
            continue
        for e in entries:
            if not isinstance(e, dict):
                continue
            inner = e.get("inv") or e.get("nt")
            if isinstance(inner, list):
                for d in inner:
                    out.append([section, str(d.get("inum") or d.get("nt_num") or ""), str(e.get("ctin") or e.get("pos") or e.get("exp_typ") or ""), str(d.get("idt") or d.get("nt_dt") or ""), d.get("val") or 0, taxable(d), str(d.get("irn") or "")])
            elif section in ("cdnur", "cdnura"):
                out.append([section, str(e.get("nt_num") or ""), str(e.get("typ") or ""), str(e.get("nt_dt") or ""), e.get("val") or 0, taxable(e), str(e.get("irn") or "")])
            else:
                out.append([section, "", str(e.get("pos") or ""), "", "", float(e.get("txval") or 0) or taxable(e), ""])
    return out
