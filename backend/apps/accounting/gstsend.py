"""
Books to the GST module (brief, I1). Sales go as a GSTR-1 file in the layout of the GST network, purchases as lines of the sheets for
typing: both on the import road of the GST module, where a person looks them over and takes them in. Nothing is sent to a portal.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.core.exceptions import BusinessRuleError
from apps.gst import gstin as gst_number
from apps.gst.intake import service, typed
from apps.gst.models import GstRegistration

from . import gstbooks as gst
from .assets import month_end
from .books import Books
from .einvoice import _supply
from .models import Document
from .store import log
from .sums import D, ZERO, r2
from .text import month, num

B2B_TYPE = {"SEZWP": "SEWP", "SEZWOP": "SEWOP", "DEXP": "DE"}
DAY = "{:%d-%m-%Y}"
NATURE = {"invoice": "1", "Debit Note": "4", "creditnote": "5"}  # table 13


def _f(x) -> float:
    return float(r2(D(x)))


def _wrong(b: Books, number: str) -> bool:
    return not b.book.demo and bool(gst_number.problem(number))  # the numbers of a demo client are made up, and it is not sent


def _items(d: Document, lines) -> list[dict]:
    """One line for each rate, in rupees."""
    by = defaultdict(lambda: [ZERO] * 5)
    for l in lines:
        if l.gst is None or l.gst == 0:
            continue
        r = by[l.gst]
        for n, v in enumerate((l.net, l.igst, l.cgst, l.sgst, l.net * D(l.data.get("cess")) / 100)):
            r[n] += r2(v * d.fx)
    return [{"num": n, "itm_det": {"rt": float(rate), "txval": _f(v[0]), "iamt": _f(v[1]), "camt": _f(v[2]), "samt": _f(v[3]), "csamt": _f(v[4])}} for n, (rate, v) in enumerate(sorted(by.items()), 1)]


def _merge(into: dict, key: tuple, items: list[dict], sign=1):
    for i in items:
        r = into.setdefault((*key, i["itm_det"]["rt"]), defaultdict(float))
        for k in ("txval", "iamt", "camt", "samt", "csamt"):
            r[k] = round(r[k] + sign * i["itm_det"][k], 2)


def _unit(u: str) -> str:
    u = (u or "").split(" ")[0].upper()
    return "NA" if u == "NA" else u or "OTH"


def sales(b: Books, m: dt.date) -> tuple[dict, list[str]]:
    """The file, and what is left out of it with the reason."""
    a, z = m.replace(day=1), month_end(m)
    ds = gst.docs(b, ("invoice", "creditnote"), a, z)
    lines, left = gst.lines_of(ds), []
    b2b, cdnr, large, exports = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    small, nil, hsn, cdnur = {}, defaultdict(lambda: [ZERO] * 3), {}, []
    for d in ds:
        p, note = b.party_of[d.party_id], d.kind == "creditnote"
        debit = d.data.get("itype") == "Debit Note"
        sign, items, zero = -1 if note else 1, _items(d, lines[d.pk]), False
        kind, head = _supply(d, p), {"pos": "96" if p.treatment == "Overseas" else d.pos or p.state or b.book.org["gstin"][:2], "val": _f(d.total * d.fx)}
        if kind in ("EXPWP", "EXPWOP", "SEZWP", "SEZWOP"):
            zero = True
            if not items or kind.endswith("WOP"):
                items = [{"num": 1, "itm_det": {"rt": 0, "txval": _f(d.sub * d.fx), "iamt": 0, "camt": 0, "samt": 0, "csamt": 0}}]
        registered = bool(p.gstin) and not kind.startswith("EXP")
        if registered and _wrong(b, p.gstin):
            left.append(f"{d.number}: the GSTIN of {p.name} is not valid ({p.gstin})")
            continue
        rest = [l for l in lines[d.pk] if not zero and not l.gst and l.net]
        for l in rest:
            i = b.item_of.get(l.item_id)
            pref = (i.data or {}).get("pref") if i else ""
            n = 2 if str(pref).startswith("Non-GST") else 1 if (i and (i.data or {}).get("exempt") == "Exempt") else 0
            nil[("INTR" if d.inter else "INTRA") + ("B2B" if registered else "B2C")][n] += sign * r2(l.net * d.fx)
        for l in lines[d.pk]:
            i = b.item_of.get(l.item_id)
            code = l.data.get("hsn") or (i.hsn if i else "")
            if not (l.item_id or l.account_id) or not l.net:
                continue
            if not code:
                left.append(f"{d.number}: no HSN or SAC for {i.name if i else l.text or 'a line'}; it is missing in table 12")
                continue
            r = hsn.setdefault(("hsn_b2b" if registered else "hsn_b2c", code, _unit(i.unit if i else ""), float(l.gst or 0)), {"desc": (i.name if i else l.text)[:30], **{k: 0.0 for k in ("qty", "txval", "iamt", "camt", "samt", "csamt")}})
            for k, v in (("qty", l.qty), ("txval", l.net * d.fx), ("iamt", l.igst * d.fx), ("camt", l.cgst * d.fx), ("samt", l.sgst * d.fx), ("csamt", l.net * D(l.data.get("cess")) / 100 * d.fx)):
                r[k] = round(r[k] + sign * float(v), 2)
        if not items:
            continue
        rc = "Y" if d.data.get("rcm") else "N"
        if note or debit:
            t = {"nt_num": d.number, "nt_dt": DAY.format(d.date), "ntty": "C" if note else "D", "itms": items, **head}
            src = b.document(d.data.get("inv"))
            if registered:
                cdnr[p.gstin].append({**t, "rchrg": rc, "inv_typ": B2B_TYPE.get(kind, "R")})
            elif kind.startswith("EXP"):
                cdnur.append({**t, "typ": kind})
            elif src is not None and gst.table_of(b, src) == "5":
                cdnur.append({**t, "typ": "B2CL"})
            else:
                _merge(small, (head["pos"], d.inter), items, sign)
        else:
            t = {"inum": d.number, "idt": DAY.format(d.date), "itms": items, **head}
            table = gst.table_of(b, d)
            if kind.startswith("EXP"):
                v = d.data.get("v") or {}
                on = str(v.get("Date") or "")
                exports["WPAY" if kind == "EXPWP" else "WOPAY"].append({**t, "sbpcode": v.get("Port Code") or "", "sbnum": v.get("Shipping Bill No.") or "", "sbdt": DAY.format(dt.date.fromisoformat(on[:10])) if re.match(r"\d{4}-\d\d-\d\d", on) else ""})
            elif registered:
                b2b[p.gstin].append({**t, "rchrg": rc, "inv_typ": B2B_TYPE.get(kind, "R"), **({"irn": d.data["irn"]} if d.data.get("irn") else {})})
            elif table == "5":
                large[head["pos"]].append(t)
            else:
                _merge(small, (head["pos"], d.inter), items)
    out = {"gstin": b.book.org["gstin"], "fp": f"{m:%m%Y}"}
    out["b2b"] = [{"ctin": k, "inv": v} for k, v in b2b.items()]
    out["b2cl"] = [{"pos": k, "inv": v} for k, v in large.items()]
    out["b2cs"] = [{"sply_ty": "INTER" if inter else "INTRA", "pos": pos, "typ": "OE", "rt": rt, **r} for (pos, inter, rt), r in sorted(small.items())]
    out["exp"] = [{"exp_typ": k, "inv": v} for k, v in exports.items()]
    out["cdnr"] = [{"ctin": k, "nt": v} for k, v in cdnr.items()]
    out["cdnur"] = cdnur
    out["nil"] = {"inv": [{"sply_ty": k, "nil_amt": _f(v[0]), "expt_amt": _f(v[1]), "ngsup_amt": _f(v[2])} for k, v in nil.items()]}
    out["at"], out["txpd"] = _advances(b, a, z)
    table12 = defaultdict(list)
    for (to, code, unit, rate), r in sorted(hsn.items()):
        table12[to].append({"num": len(table12[to]) + 1, "hsn_sc": code, "uqc": unit, "rt": rate, **r})
    out["hsn"] = dict(table12)
    out["doc_issue"] = {"doc_det": _issued(b, a, z)}
    return {k: v for k, v in out.items() if v not in ([], {}, {"inv": []}, {"doc_det": []})}, left


def _advances(b: Books, a, z) -> tuple[list, list]:
    got, used = {}, {}
    adv = [d for d in gst.docs(b, ("receipt",), a, z) if d.data.get("adv") and not d.data.get("bounced")]
    own = gst.used_by(b, adv, z)

    def add(into, d, amount):
        net, i, c, s = gst.advance_tax(d, amount)
        pos = d.pos or b.party_of[d.party_id].state or b.book.org["gstin"][:2]
        r = into.setdefault((pos, d.inter), {}).setdefault(float(D(d.data["adv"])), [ZERO] * 4)
        for n, v in enumerate((net, i, c, s)):
            r[n] += v
    for d in adv:
        if d.total > own.get(d.pk, ZERO):
            add(got, d, d.total - own.get(d.pk, ZERO))
    for x in gst.Allocation.objects.filter(book=b.book, via__kind__in=("apply", "refund"), source__kind="receipt", date__gte=a, date__lte=z).exclude(via__status__in=gst.HOLD).select_related("source"):
        if x.source.data.get("adv"):
            add(used, x.source, x.amount)
    return tuple([{"pos": pos, "sply_ty": "INTER" if inter else "INTRA", "itms": [{"rt": rt, "ad_amt": _f(v[0]), "iamt": _f(v[1]), "camt": _f(v[2]), "samt": _f(v[3]), "csamt": 0} for rt, v in rates.items()]} for (pos, inter), rates in x.items()] for x in (got, used))


def _issued(b: Books, a, z) -> list[dict]:
    """Table 13: each series from its first to its last number, with the cancelled ones."""
    series = defaultdict(list)
    for d in Document.objects.filter(book=b.book, kind__in=("invoice", "creditnote"), date__gte=a, date__lte=z).exclude(number="").exclude(status__in=("Draft", "Pending Approval", "Rejected")):
        m = re.fullmatch(r"(.*?)(\d+)", d.number)
        if m:
            series[(NATURE.get(d.data.get("itype"), NATURE[d.kind]), m[1])].append((int(m[2]), d.number, d.status == "Void"))
    out = defaultdict(list)
    for (nature, _), rows in sorted(series.items()):
        rows.sort()
        gone = sum(r[2] for r in rows)
        out[nature].append({"num": len(out[nature]) + 1, "from": rows[0][1], "to": rows[-1][1], "totnum": len(rows), "cancel": gone, "net_issue": len(rows) - gone})
    return [{"doc_num": int(k), "docs": v} for k, v in out.items()]


def purchases(b: Books, m: dt.date) -> tuple[list[tuple[str, dict]], list[str]]:
    """[(sheet, cells)], one line for each rate of a bill, and what is left out."""
    ds = gst.docs(b, ("bill", "expense", "vendorcredit"), m.replace(day=1), month_end(m))
    lines, rows, left = gst.lines_of(ds), [], []
    for d in ds:
        p = b.party_of.get(d.party_id)
        if p is None or not p.gstin or not (d.cgst or d.sgst or d.igst):
            continue  # not in GSTR-2B: nothing to compare
        if _wrong(b, p.gstin):
            left.append(f"{d.number}: the GSTIN of {p.name} is not valid ({p.gstin})")
            continue
        if not d.number:
            left.append(f"A bill of {p.name} has no number")
            continue
        note, rcm = d.kind == "vendorcredit", bool(d.data.get("rcm"))
        head = {"counterparty_gstin": p.gstin, "counterparty_name": p.name, "doc_no": d.number, "doc_date": str(d.date), "place_of_supply": d.pos or b.book.org["gstin"][:2], "invoice_value": _f((d.total + d.tds) * d.fx)}
        if note:
            head |= {"doc_kind": "CN", "reverse_charge": "yes" if rcm else "no"}
        for i in _items(d, lines[d.pk]):
            v = i["itm_det"]
            rows.append((typed.NOTES if note else typed.B2B_RC if rcm else typed.B2B, {**head, "gst_rate": num(v["rt"]), "taxable_value": v["txval"], "igst": v["iamt"], "cgst": v["camt"], "sgst": v["samt"], "cess": v["csamt"]}))
    return rows, left


def registration(b: Books) -> tuple[GstRegistration | None, str]:
    """The GSTIN in the GST module, or why there is none."""
    number = b.book.org.get("gstin") or ""
    if not number:
        return None, "This client has no GSTIN in the settings of the books."
    reg = GstRegistration.objects.filter(client=b.book.client, gstin=number).first()
    if reg:
        return reg, ""
    wrong = gst_number.problem(number)
    if wrong:
        return None, ("This is a demo client. Its GSTIN is made up, so the GST module does not take it, and nothing leaves the books." if b.book.demo else wrong)
    return None, f"GSTIN {number} is not entered in the GST module yet. Open GST, this client, and add the GSTIN first."


def summary(doc: dict, rows: list, left: list[str]) -> str:
    """What goes, in words."""
    n = lambda *ks: sum(len(x.get("inv") or x.get("nt") or []) if isinstance(x, dict) and ("inv" in x or "nt" in x) else 1 for k in ks for x in (doc.get(k) or []))  # noqa: E731
    parts = [(n("b2b"), "Invoices to registered customers"), (n("b2cl"), "Large invoices to consumers"), (len(doc.get("b2cs") or []), "Other consumer sales, by state and rate"), (n("exp"), "Exports"), (n("cdnr", "cdnur"), "Credit and debit notes"),
             (n("at", "txpd"), "Advances, by state"), (sum(len(x) for x in (doc.get("hsn") or {}).values()), "HSN and SAC lines"), (len({(r["counterparty_gstin"], r["doc_no"]) for _, r in rows}), "Purchase bills")]
    text = "\n".join(f"{t}: {k}" for k, t in parts if k) or "Nothing"
    return text + (f"\n\nLeft out, {len(left)}:\n" + "\n".join(left[:12]) + ("\n..." if len(left) > 12 else "") if left else "")


def send(b: Books, m: dt.date, doc: dict, rows: list) -> dict:
    """Two imports of the GST module, each waiting for a person. The same month again does not double a purchase."""
    reg, why = registration(b)
    if reg is None:
        raise BusinessRuleError(why, code="no_gstin")
    made, on = {}, month_end(m)
    if len(doc) > 2:
        f = SimpleUploadedFile(f"Books {m:%Y-%m}.json", json.dumps(doc).encode(), "application/json")
        made["sales"] = service.start(reg, "GSTR1", on, "GSTR1_JSON", "FILE", [f]).pk
    if rows:
        imp = service.start(reg, typed.BOOKS, on, typed.KIND, "FILE", [])
        there, last, changes = {}, defaultdict(int), []
        for i in imp.items.all():
            c = i.data.get("cells", {})
            last[i.data["sheet"]] = max(last[i.data["sheet"]], i.sort_order)
            there[(i.data["sheet"], c.get("counterparty_gstin"), c.get("doc_no"), D(c.get("gst_rate")).normalize())] = i.key
        for sheet, c in rows:
            k = (sheet, c["counterparty_gstin"], c["doc_no"], D(c["gst_rate"]).normalize())
            if k not in there:
                last[sheet] += 1
                there[k] = f"{sheet}:{last[sheet]}"
            changes += [{"key": there[k], "column": x, "value": v} for x, v in c.items()]
        made["purchases"] = service.edit(imp, changes).pk
    sent = dict(b.book.settings.get("gstsent") or {})
    sent[f"{m:%Y-%m}"] = {**sent.get(f"{m:%Y-%m}", {}), **made}
    b.book.settings = {**b.book.settings, "gstsent": sent}
    b.book.save()
    log(b, "send", f"{month(m)} sent to the GST module: {', '.join(made) or 'nothing'}", "gst", f"{m:%Y-%m}")
    return made

