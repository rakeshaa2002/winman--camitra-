"""
The two JSON files that a person uploads with his own login: e-invoice (schema INV-01, version 1.1) and e-way bill (bulk upload of the
NIC portal). Nothing is sent from here. What is missing for the file is said in words before it is made.
"""
from __future__ import annotations

import re

from .books import Books, day
from .forms import stop
from .models import Document
from .sums import D, ZERO, calc
from .text import date

TYPE = {"invoice": "INV", "creditnote": "CRN"}


def pin(text) -> int | None:
    m = re.search(r"\b([1-9]\d{5})\b", str(text or ""))
    return int(m[1]) if m else None


def _n(x) -> float:
    return float(D(x))  # the portal wants numbers; they have two decimals


def address(x: dict | None, name="", state="") -> tuple[str, str, int | None]:
    """Address, place and PIN of a text like "48, 2nd Main, Jayanagar, Bengaluru 560041, Karnataka"."""
    t = str(x or "")
    parts = [p.strip() for p in re.sub(r"\b[1-9]\d{5}\b", "", t).split(",") if p.strip()]
    city = parts[-2] if len(parts) > 2 else parts[-1] if parts else ""
    return (", ".join(parts[:-2] if len(parts) > 2 else parts) or t)[:100], city[:50], pin(t)


def _buyer(b: Books, x: Document):
    c = b.party_of[x.party_id]
    own = x.data.get("v") or {}
    return c, own.get("Billing Address") or c.data.get("addr") or (c.data.get("v") or {}).get("Billing Address") or ""


def _abroad(c) -> bool:
    return "Overseas" in c.treatment


def missing(b: Books, x: Document) -> list[str]:
    """What the portal would refuse."""
    o, out = b.book.org, []
    c, addr = _buyer(b, x)
    if not o.get("gstin"):
        out.append("GSTIN of the client")
    if not pin(o.get("addr")):
        out.append("PIN code in the address of the client")
    if not _abroad(c):
        if not c.gstin:
            out.append(f"GSTIN of {c.name}")
        if not pin(addr):
            out.append(f"PIN code in the address of {c.name}")
    for l in x.lines.all():
        i = b.item_of.get(l.item_id)
        if (l.item_id or l.account_id) and len(l.data.get("hsn") or (i.hsn if i else "")) < 4:
            out.append(f"HSN or SAC of {i.name if i else l.text}")
    return list(dict.fromkeys(out))


def _supply(x: Document, c) -> str:
    t, lut = x.data.get("itype") or "", bool(x.data.get("lut"))
    if _abroad(c):
        return "EXPWOP" if lut else "EXPWP"
    if re.search("SEZ|Economic", c.treatment + t):
        return "SEZWOP" if lut else "SEZWP"
    return "DEXP" if "Deemed" in c.treatment + t else "B2B"


def invoice(b: Books, x: Document) -> dict:
    gaps = missing(b, x)
    if gaps:
        stop(f"{x.number}: missing for the e-invoice: " + "; ".join(gaps))
    d, o = b.as_dict(x), b.book.org
    t, fx = calc(d), x.fx
    c, addr = _buyer(b, x)
    a1, loc, p1 = address(o.get("addr"))
    b1, bloc, p2 = address(addr)
    items, n = [], 0
    for l, y in zip(d["lines"], t.lines):
        if l.get("head"):
            continue
        n += 1
        i = b.items.get(l.get("item"))
        q = D(l["qty"])
        gross = (D(l["rate"]) * q * fx).quantize(D("0.01")) if not d.get("incl") else (y.net * fx).quantize(D("0.01"))
        net = (y.net * fx).quantize(D("0.01"))
        hsn = l.get("hsn") or (i.hsn if i else "")
        items.append({"SlNo": str(n), "PrdDesc": (i.name if i else l.get("desc") or "")[:300], "IsServc": "Y" if hsn.startswith("99") else "N", "HsnCd": hsn, "Qty": float(q), "Unit": (i.unit if i and i.unit not in ("", "NA") else "OTH")[:8], "UnitPrice": float((gross / q).quantize(D("0.001"))) if q else 0.0,
                      "TotAmt": _n(max(gross, net)), "Discount": _n(max(gross - net, ZERO)), "AssAmt": _n(net), "GstRt": _n(l.get("gst")), "IgstAmt": _n(y.i * fx), "CgstAmt": _n(y.c), "SgstAmt": _n(y.s), "CesRt": _n(l.get("cess")), "CesAmt": _n(y.x), "TotItemVal": _n(net + y.tax * fx)})
    out = {"Version": "1.1", "TranDtls": {"TaxSch": "GST", "SupTyp": _supply(x, c), "RegRev": "Y" if d.get("rcm") else "N", "IgstOnIntra": "N"},
           "DocDtls": {"Typ": "DBN" if d.get("itype") == "Debit Note" else TYPE[x.kind], "No": x.number, "Dt": f"{x.date:%d/%m/%Y}"},
           "SellerDtls": {"Gstin": o["gstin"], "LglNm": o["name"], "Addr1": a1, "Loc": loc, "Pin": p1, "Stcd": o["gstin"][:2]},
           "BuyerDtls": {"Gstin": "URP" if _abroad(c) else c.gstin, "LglNm": c.company or c.name, "Pos": "96" if _abroad(c) else x.pos or c.state, "Addr1": b1 or c.name, "Loc": bloc or "-", "Pin": 999999 if _abroad(c) else p2, "Stcd": "96" if _abroad(c) else c.gstin[:2]},
           "ItemList": items,
           "ValDtls": {"AssVal": _n(sum((D(str(i["AssAmt"])) for i in items), ZERO)), "CgstVal": _n(t.cg), "SgstVal": _n(t.sg), "IgstVal": _n(t.ig * fx), "CesVal": _n(t.cess), "Discount": 0.0, "OthChrg": _n(max(t.ship + t.adj + t.tcs, ZERO) * fx), "RndOffAmt": _n(t.round), "TotInvVal": _n((t.total * fx).quantize(D("0.01")))}}
    if x.currency != "INR":
        out["ValDtls"]["TotInvValFc"] = _n(t.total)
    if _abroad(c):
        v = d.get("v") or {}
        out["ExpDtls"] = {k: y for k, y in {"ShipBNo": v.get("Shipping Bill No."), "ShipBDt": f"{day(v['Date']):%d/%m/%Y}" if v.get("Date") and re.match(r"\d{4}-", str(v["Date"])) else None, "Port": v.get("Port Code"), "ForCur": x.currency}.items() if y}
    src = b.document(d.get("inv"))
    if src:
        out["RefDtls"] = {"PrecDocDtls": [{"InvNo": src.number, "InvDt": f"{src.date:%d/%m/%Y}"}]}
    return out


def invoices(b: Books, keys: list[str]) -> list[dict]:
    docs = [b.document(k) for k in keys]
    docs = [x for x in docs if x and x.kind in TYPE]
    if not docs:
        stop("Choose invoices or credit notes")
    for x in docs:
        if x.status in ("Draft", "Void", "Pending Approval"):
            stop(f"{x.number} is {x.status}. An e-invoice is made only for a document that is in the books.")
    return [invoice(b, x) for x in docs]


SUB = {"Supply": 1, "Export": 3, "Job Work": 4}
DOC = {"invoice": "INV", "creditnote": "CNT", "challan": "CHL"}
MODE = {"Road": "1", "Rail": "2", "Air": "3", "Ship": "4"}


def eway(b: Books, keys: list[str]) -> dict:
    """keys: e-way bills. Each stands for an invoice or a challan."""
    bills, o = [], b.book.org
    for k in keys:
        e = b.document(k)
        if e is None:
            continue
        x = b.document(e.data.get("of")) or Document.objects.filter(book=b.book, number=e.number, kind__in=DOC).first()
        if x is None:
            stop(f"{e.number}: the invoice is not there any more")
        v, c = e.data.get("v") or {}, b.party_of[x.party_id]
        addr = (x.data.get("v") or {}).get("Shipping Address") or _buyer(b, x)[1]
        a1, loc, p1 = address(o.get("addr"))
        b1, bloc, p2 = address(addr)
        gaps = [t for t, ok in ((f"PIN code of {o.get('short') or o['name']}", p1), (f"PIN code of {c.name}", p2 or _abroad(c)), ("distance in km", D(v.get("Distance (in Km)"))), ("vehicle number or transporter", v.get("Vehicle No") or v.get("Transporter"))) if not ok]
        if gaps:
            stop(f"{x.number}: missing for the e-way bill: " + "; ".join(gaps))
        d = b.as_dict(x)
        t = calc(d)
        items = []
        for l, y in zip(d["lines"], t.lines):
            i = b.items.get(l.get("item"))
            if l.get("head") or i is not None and i.kind == "Services":
                continue
            g = D(l.get("gst"))
            items.append({"itemNo": len(items) + 1, "productName": (i.name if i else l.get("desc") or "")[:100], "productDesc": (l.get("desc") or (i.name if i else ""))[:100], "hsnCode": int(l.get("hsn") or (i.hsn if i else 0) or 0), "quantity": float(D(l["qty"])), "qtyUnit": (i.unit if i else "OTH") or "OTH", "taxableAmount": _n(y.net),
                          "sgstRate": 0 if x.inter else _n(g / 2), "cgstRate": 0 if x.inter else _n(g / 2), "igstRate": _n(g) if x.inter else 0, "cessRate": _n(l.get("cess")), "cessNonAdvol": 0})
        if not items:
            stop(f"{x.number} has no goods, so it needs no e-way bill")
        doc_date = v.get("Date") if re.match(r"\d{4}-", str(v.get("Date") or "")) else ""
        bills.append({"userGstin": o.get("gstin"), "supplyType": "O", "subSupplyType": SUB.get(v.get("Transaction Sub Type"), 1), "subSupplyDesc": "", "docType": DOC[x.kind], "docNo": x.number, "docDate": f"{x.date:%d/%m/%Y}", "transType": 1, "fromGstin": o.get("gstin"), "fromTrdName": o["name"][:100], "fromAddr1": a1, "fromAddr2": "", "fromPlace": loc,
                      "fromPincode": p1, "fromStateCode": int(o["gstin"][:2]), "actualFromStateCode": int(o["gstin"][:2]), "toGstin": c.gstin or "URP", "toTrdName": (c.company or c.name)[:100], "toAddr1": b1, "toAddr2": "", "toPlace": bloc, "toPincode": p2 or 999999, "toStateCode": int(c.gstin[:2] if c.gstin else x.pos or 96), "actualToStateCode": int(x.pos or c.state or 96),
                      "totalValue": _n(t.sub), "cgstValue": _n(t.cg), "sgstValue": _n(t.sg), "igstValue": _n(t.ig), "cessValue": _n(t.cess), "TotNonAdvolVal": 0, "OthValue": _n(t.ship + t.adj + t.round), "totInvValue": _n(t.total), "transMode": MODE.get(v.get("Mode of Transportation"), "1"), "transDistance": int(D(v.get("Distance (in Km)"))), "transporterName": v.get("Transporter") or "", "transporterId": "",
                      "transDocNo": v.get("Transporter's Doc No") or "", "transDocDate": f"{day(doc_date):%d/%m/%Y}" if doc_date else "", "vehicleNo": re.sub(r"\W", "", v.get("Vehicle No") or "").upper(), "vehicleType": "O" if str(v.get("Vehicle Type") or "").startswith("Over") else "R", "mainHsnCode": items[0]["hsnCode"], "itemList": items})
    if not bills:
        stop("Choose at least one e-way bill")
    return {"version": "1.0.0621", "billLists": bills}


__all__ = ["date", "eway", "invoices", "missing"]
