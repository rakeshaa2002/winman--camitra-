"""
The files of Tally (brief, K3), each read into the same shape, so that it does not matter from which file a figure comes:

  ledgers   name -> {g: group of Tally's own list, under: the group it stands in, open, gstin, pan, addr, state, mail, phone, bills [[number, date, amount, due]]}
  items     name -> {unit, hsn, gst, qty, value}
  vouchers  [{type, base, no, date, ref, party, text, gstin, pos, off: why it does not count, rows [{l, amt, bills, cc}], goods [{item, qty, rate, disc, amt, l, gst, cc}]}]
  centres, godowns   names
  close     {day, by: ledger -> amount}: a trial balance of a later day, only to compare with

Amounts: plus is debit, minus is credit. In Tally's XML it is the other way round.
Text in these files is data. Nothing in it is followed (brief, Q7).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from decimal import Decimal

from . import statement as st
from .forms import stop
from .spec import spec
from .sums import D, ZERO

MOST = 60 * 1024 * 1024
BASES = ["Sales", "Purchase", "Receipt", "Payment", "Contra", "Journal", "Credit Note", "Debit Note"]
NOT_BOOKED = re.compile(r"(?i)order|memo|receipt note|delivery note|rejections|reversing|physical|attendance|job work|material (in|out)")
NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def empty() -> dict:
    return {"ledgers": {}, "items": {}, "vouchers": [], "centres": [], "godowns": [], "types": {}, "groups": {}, "close": None}


def read(name: str, data: bytes, password="") -> tuple[str, dict]:
    """What the file is, and what stands in it."""
    if len(data) > MOST:
        stop(f"{name} is larger than 60 MB. Export the day book month by month.", "file")
    head = data[:400].replace(b"\x00", b"").lstrip(b"\xef\xbb\xbf\xff\xfe \r\n\t")
    if head[:1] == b"<" and b"<html" not in head.lower() and b"<table" not in head.lower():
        return _xml(name, data)
    return _sheet(name, st.read(data, name, password))


def own_group(name: str, parents: dict[str, str]) -> str:
    """The group of Tally's own list that a group of the client stands in."""
    known = {g.lower(): g for g, _ in spec("tally")["groups"]}
    seen = set()
    while name and name.lower() not in seen:
        if name.lower() in known:
            return known[name.lower()]
        seen.add(name.lower())
        name = parents.get(name.lower()) or ""
    return ""


# ------------------------------------------------ XML

def _xml(name: str, data: bytes) -> tuple[str, dict]:
    text = None
    for code in (["utf-16"] if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ["utf-16-le"] if data[1:2] == b"\x00" else []) + ["utf-8-sig", "cp1252", "latin-1"]:
        try:
            text = data.decode(code)
            break
        except UnicodeError:
            continue
    if re.search(r"<!(DOCTYPE|ENTITY)", text, re.I):
        stop(f"{name} cannot be taken: it is not an export of Tally", "file")
    text = re.sub(r"<\?xml[^>]*\?>", "", text, count=1)
    text = re.sub(r"&#(x?)([0-9a-fA-F]+);", lambda m: m[0] if (n := int(m[2], 16 if m[1] else 10)) in (9, 10, 13) or n >= 32 else "", text)  # Tally writes signs that XML does not allow
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = re.sub(r"<(/?)[A-Za-z]\w*:", r"<\1", text)
    text = re.sub(r"\s[A-Za-z]\w*:([A-Za-z]\w*=)", r" \1", text)
    out = empty()
    parser = ET.XMLPullParser(["start", "end"])
    path = []
    try:
        for i in range(0, len(text), 1 << 20):
            parser.feed(text[i:i + (1 << 20)])
            for event, e in parser.read_events():
                if event == "start":
                    path.append(e)
                    continue
                path.pop()
                if e.tag in TAKES and not any(p.tag in TAKES for p in path):
                    TAKES[e.tag](e, out)
                    e.clear()
        parser.close()
    except ET.ParseError:
        stop(f"{name} cannot be read as XML. Export it from Tally again.", "file")
    for l in out["ledgers"].values():
        l["g"] = own_group(l["under"], out["groups"])
    n = [f"{len(out[k])} {t}{'s' if len(out[k]) > 1 else ''}" for k, t in (("ledgers", "ledger"), ("items", "stock item"), ("vouchers", "voucher"), ("centres", "cost centre")) if out[k]]
    if not n:
        stop(f"{name} holds no ledgers, items or vouchers. In Tally choose Export, All Masters or Export, Day Book, as XML (Data Interchange).", "file")
    return ("XML: " + ", ".join(n)), out


def _t(e, tag: str) -> str:
    return " ".join((e.findtext(tag) or "").split())


def _name(e) -> str:
    return " ".join((e.get("NAME") or _t(e, "NAME") or e.findtext(".//NAME") or "").split())


def _amt(text: str) -> Decimal:
    """Plus is debit. "$100.00 @ 83.00/$ = 8300.00" is an amount in another currency: the rupees stand last."""
    got = NUMBER.findall(text.split("=")[-1].replace(" ", "")) if text else []
    return -D(got[-1]) if got else ZERO


def _num(text: str) -> Decimal:
    m = NUMBER.search(text or "")
    return D(m[0]) if m else ZERO


def _day(text: str) -> str:
    t = re.sub(r"\D", "", text or "") if re.fullmatch(r"\s*\d{8}\s*", text or "") else ""
    if t:
        return f"{t[:4]}-{t[4:6]}-{t[6:]}"
    d = st.read_day(text or "")
    return str(d) if d else ""


def _list(e, tag: str):
    return [x for x in e.findall(tag + ".LIST") if len(x)]


def _group(e, out):
    if n := _name(e):
        out["groups"][n.lower()] = _t(e, "PARENT")


def _ledger(e, out):
    n = _name(e)
    if not n:
        return
    reg = (e.findall("LEDGSTREGDETAILS.LIST") or [None])[-1]
    mail = (e.findall("LEDMAILINGDETAILS.LIST") or [None])[-1]
    g = lambda *tags: next((x for t in tags for src in (e, reg, mail) if src is not None and (x := _t(src, t))), "")  # noqa: E731
    addr = ", ".join(" ".join(x.text.split()) for src in (e, mail) if src is not None for x in src.findall("ADDRESS.LIST/ADDRESS") if x.text)
    gstin = re.sub(r"\W", "", g("PARTYGSTIN", "GSTIN")).upper()
    out["ledgers"][n] = {"under": _t(e, "PARENT"), "g": "", "open": str(_amt(_t(e, "OPENINGBALANCE"))), "gstin": gstin if re.fullmatch(r"\w{15}", gstin) else "", "pan": re.sub(r"\W", "", g("INCOMETAXNUMBER")).upper()[:10],
                         "addr": addr[:400], "pin": g("PINCODE"), "state": g("LEDSTATENAME", "STATE", "PRIORSTATENAME"), "mail": g("EMAIL"), "phone": g("LEDGERMOBILE", "LEDGERPHONE"), "contact": g("LEDGERCONTACT"), "tax": g("GSTDUTYHEAD"),
                         "bills": [[_t(x, "NAME"), _day(_t(x, "BILLDATE")), str(_amt(_t(x, "OPENINGBALANCE"))), _due(x)] for x in _list(e, "BILLALLOCATIONS") if _amt(_t(x, "OPENINGBALANCE"))]}


def _due(e) -> str:
    return _day(_t(e, "BILLCREDITPERIOD"))


def _item(e, out):
    n = _name(e)
    if not n:
        return
    rate = ZERO
    for x in e.iter("RATEDETAILS.LIST"):
        if re.search("integrated|igst", _t(x, "GSTRATEDUTYHEAD"), re.I) and _num(_t(x, "GSTRATE")):
            rate = _num(_t(x, "GSTRATE"))
    hsn = next((re.sub(r"\D", "", x.text or "") for t in ("HSNCODE", "GSTHSNNAME", "HSN") for x in e.iter(t) if re.sub(r"\D", "", x.text or "")), "")
    out["items"][n] = {"unit": _t(e, "BASEUNITS"), "under": _t(e, "PARENT"), "hsn": hsn if len(hsn) in (4, 6, 8) else "", "gst": str(rate) if rate else "", "qty": str(abs(_num(_t(e, "OPENINGBALANCE")))), "value": str(abs(_amt(_t(e, "OPENINGVALUE")))),
                       "service": _t(e, "GSTTYPEOFSUPPLY").lower() == "services"}


def _centre(e, out):
    if n := _name(e):
        out["centres"].append(n)


def _godown(e, out):
    if n := _name(e):
        out["godowns"].append(n)


def _type(e, out):
    if n := _name(e):
        out["types"][n.lower()] = _t(e, "PARENT")


def _cc(e) -> list:
    return [[_t(x, "NAME"), str(_amt(_t(x, "AMOUNT")))] for x in [*e.iter("COSTCENTREALLOCATIONS.LIST")] if _t(x, "NAME")]


def _row(e) -> dict:
    return {"l": _t(e, "LEDGERNAME"), "amt": str(_amt(_t(e, "AMOUNT"))), "bills": [[_t(x, "NAME"), _t(x, "BILLTYPE"), str(_amt(_t(x, "AMOUNT")))] for x in _list(e, "BILLALLOCATIONS")], "cc": _cc(e)}


def _voucher(e, out):
    type_ = _t(e, "VOUCHERTYPENAME") or e.get("VCHTYPE") or ""
    if not type_:
        return
    rows = [_row(x) for tag in ("ALLLEDGERENTRIES", "LEDGERENTRIES") for x in _list(e, tag)]
    goods = []
    for tag in ("ALLINVENTORYENTRIES", "INVENTORYENTRIES", "INVENTORYENTRIESIN", "INVENTORYENTRIESOUT"):
        for x in _list(e, tag):
            amt, parts = _amt(_t(x, "AMOUNT")), _list(x, "ACCOUNTINGALLOCATIONS")
            rate = next((_num(_t(r, "GSTRATE")) for r in x.iter("RATEDETAILS.LIST") if re.search("integrated|igst", _t(r, "GSTRATEDUTYHEAD"), re.I)), ZERO)
            if not amt and not _num(_t(x, "ACTUALQTY")):
                continue
            goods.append({"item": _t(x, "STOCKITEMNAME"), "qty": str(abs(_num(_t(x, "BILLEDQTY") or _t(x, "ACTUALQTY")))), "rate": str(abs(_num(_t(x, "RATE")))), "disc": str(_num(_t(x, "DISCOUNT"))), "amt": str(amt), "l": _t(parts[0], "LEDGERNAME") if parts else "",
                          "gst": str(rate) if rate else "", "cc": _cc(parts[0]) if parts else [], "in": tag.endswith("IN")})
            rows += [{**_row(p), "goods": 1} for p in parts]
    yes = lambda t: _t(e, t).lower() == "yes"  # noqa: E731
    off = "Cancelled in Tally" if yes("ISCANCELLED") or yes("ISDELETED") else "Optional in Tally, it is not in the books" if yes("ISOPTIONAL") else ""
    out["vouchers"].append({"type": type_, "base": "", "no": _t(e, "VOUCHERNUMBER"), "date": _day(_t(e, "DATE")), "ref": _t(e, "REFERENCE"), "on": _day(_t(e, "REFERENCEDATE")), "party": _t(e, "PARTYLEDGERNAME") or _t(e, "PARTYNAME"), "text": _t(e, "NARRATION")[:1000],
                            "gstin": re.sub(r"\W", "", _t(e, "PARTYGSTIN")).upper(), "pos": _t(e, "PLACEOFSUPPLY") or _t(e, "STATENAME"), "off": off, "rows": [r for r in rows if r["l"]], "goods": goods})


TAKES = {"GROUP": _group, "LEDGER": _ledger, "STOCKITEM": _item, "COSTCENTRE": _centre, "GODOWN": _godown, "VOUCHERTYPE": _type, "VOUCHER": _voucher}


def base(type_: str, types: dict[str, str]) -> str:
    """Which of Tally's eight types of vouchers a type of the client is."""
    t, seen = type_, set()
    while t and t.lower() not in seen:
        got = next((x for x in BASES if x.lower() == t.lower()), "")
        if got:
            return got
        seen.add(t.lower())
        t = types.get(t.lower()) or ""
    if NOT_BOOKED.search(type_):
        return ""
    if re.search(r"(?i)stock|manufactur", type_):
        return "Stock Journal"
    return next((b for b, p in (("Credit Note", r"credit note|sales return"), ("Debit Note", r"debit note|purchase return"), ("Sales", r"sale|invoice"), ("Purchase", r"purchase"), ("Receipt", r"receipt"), ("Payment", r"payment"), ("Contra", r"contra")) if re.search(p, type_, re.I)), "Journal")


# ------------------------------------------------ Excel

def _sheet(name: str, rows: list[list[str]]) -> tuple[str, dict]:
    title = " ".join(c for r in rows[:12] for c in r if c).lower()
    heads = [(i, [st.plain(c) for c in r]) for i, r in enumerate(rows[:40])]
    at = lambda *want: next((i for i, h in heads if all(any(re.search(w, c) for c in h) for w in want)), None)  # noqa: E731
    for what, n, go in (("Day Book", at(r"^date", r"vch type|voucher type"), _daybook), ("Bills Outstanding", at(r"^date", r"ref\W*no|^ref", r"party"), _bills), ("Stock Summary", at(r"^quantity|^qty", r"^value"), _stock), ("Trial Balance", at(r"^debit", r"^credit"), _balances)):
        if n is not None:
            out = empty()
            said = go(out, rows, n, title)
            return f"Excel: {what}, {said}", out
    stop(f"{name} was not recognised. Possible: trial balance, group summary, day book, stock summary and bills outstanding from Tally as Excel, or XML.", "file")


def _cell(r, i) -> str:
    return str(r[i]).strip() if i is not None and 0 <= i < len(r) else ""


def _money(text: str, side=1) -> Decimal:
    """Plus debit. side: what the column says when the number itself has no Dr or Cr behind it."""
    n = abs(st.amount(re.sub(r"(?i)[dc]r\.?", "", text)) or ZERO)
    return n * (-1 if re.search(r"(?i)cr", text) else 1 if re.search(r"(?i)dr", text) else side)


def _find(head, pattern):
    return next((i for i, h in enumerate(head) if re.search(pattern, st.plain(h))), None)


def _balances(out, rows, n, title) -> str:
    """Trial balance or group summary: groups are headings, what stands under them are ledgers."""
    head = rows[n]
    dr, cr = _find(head, "^debit"), _find(head, "^credit")
    over = next((i for i in range(n - 1, max(n - 4, -1), -1) if any(re.search("opening|closing", st.plain(c)) for c in rows[i])), None)
    if over is not None:  # opening and closing side by side: the closing balance stands last
        k = [i for i, h in enumerate(head) if re.search("^debit", st.plain(h))], [i for i, h in enumerate(head) if re.search("^credit", st.plain(h))]
        dr, cr = k[0][-1], k[1][-1]
    known, under = {g.lower(): g for g, _ in spec("tally")["groups"]}, ""
    names = [next((c for c in r[:dr] if c), "") for r in rows]
    for i in range(n + 1, len(rows)):
        t = names[i]
        if not t or re.search(r"(?i)^(grand )?total|^difference in opening", t):
            continue
        if t.lower() in known:
            after = next((x for x in names[i + 1:] if x), "")
            if after and after.lower() not in known and not re.match(r"(?i)(grand )?total", after):
                under = known[t.lower()]
                continue
        v = _money(_cell(rows[i], dr)) + _money(_cell(rows[i], cr), -1)
        if v:
            out["ledgers"][t] = {"under": under, "g": known.get(t.lower()) or under, "open": str(v), "bills": []}
    from .imports import title_day
    on = title_day(rows[:n])
    out["close"] = {"day": str(on) if on else "", "by": {k: x["open"] for k, x in out["ledgers"].items()}}
    if not out["ledgers"]:
        stop("No balances were found under Debit and Credit. In Tally open the ledgers with Alt+F1 (Detailed) before the export.", "file")
    return f"{len(out['ledgers'])} ledgers" + (f", {on:%d-%b-%Y}" if on else "")


def _bills(out, rows, n, title) -> str:
    head = rows[n]
    c = {k: _find(head, p) for k, p in (("on", "^date"), ("no", r"ref\W*no|^ref"), ("who", "party"), ("amt", "pending|opening|closing|amount|balance"), ("due", "^due"))}
    side, k = -1 if "payable" in title or "creditor" in title else 1, 0
    if c["amt"] is None:
        stop("The column with the pending amount was not found", "file")
    for r in rows[n + 1:]:
        who, v = _cell(r, c["who"]), _money(_cell(r, c["amt"]), side)
        if not who or not v or re.match(r"(?i)(grand )?total", who):
            continue
        l = out["ledgers"].setdefault(who, {"under": "", "g": "Sundry Debtors" if side > 0 else "Sundry Creditors", "open": "0", "bills": []})
        l["bills"].append([_cell(r, c["no"]), _day(_cell(r, c["on"])), str(v), _day(_cell(r, c["due"]))])
        l["open"] = str(D(l["open"]) + v)
        k += 1
    return f"{k} {'payable' if side < 0 else 'receivable'}"


def _stock(out, rows, n, title) -> str:
    head = rows[n]
    q, v = [i for i, h in enumerate(head) if re.search("^quantity|^qty", st.plain(h))], [i for i, h in enumerate(head) if re.search("^value", st.plain(h))]
    for r in rows[n + 1:]:
        name, qty, value = next((c for c in r[:q[-1]] if c), ""), _cell(r, q[-1]), abs(_money(_cell(r, v[-1])))
        if not name or re.match(r"(?i)(grand )?total", name) or not (_num(qty) or value):
            continue
        out["items"][name] = {"unit": re.sub(r"[-\d.,\s]+", "", qty), "under": "", "hsn": "", "gst": "", "qty": str(abs(_num(qty))), "value": str(value), "service": False}
    return f"{len(out['items'])} items"


def _daybook(out, rows, n, title) -> str:
    """The detailed day book: a line with the date begins a voucher, the lines under it are its other ledgers."""
    head = rows[n]
    c = {k: _find(head, p) for k, p in (("on", "^date"), ("what", "particular"), ("type", "vch type|voucher type"), ("no", "vch no|voucher no|vch number|voucher number"), ("dr", "^debit"), ("cr", "^credit"))}
    if None in (c["on"], c["what"], c["type"], c["dr"], c["cr"]):
        stop("The day book needs the columns Date, Particulars, Vch Type, Vch No., Debit and Credit", "file")
    v = None
    for r in rows[n + 1:]:
        on, name = _day(_cell(r, c["on"])), next((x for x in r[c["what"]:c["type"]] if x), "")
        if on and _cell(r, c["type"]):
            v = {"type": _cell(r, c["type"]), "base": "", "no": _cell(r, c["no"]), "date": on, "ref": "", "on": "", "party": name, "text": "", "gstin": "", "pos": "", "off": "", "rows": [], "goods": []}
            out["vouchers"].append(v)
            if re.search(r"(?i)^\(?cancelled", name):
                v["off"] = "Cancelled in Tally"
        elif v is None or not name or re.match(r"(?i)(grand )?total", name):
            continue
        amt = _money(_cell(r, c["dr"])) + _money(_cell(r, c["cr"]), -1)
        if not amt:  # the amounts of the details stand in a column between, with Dr or Cr behind them
            part = next((x for i, x in enumerate(r) if i > c["what"] and i not in (c["type"], c["no"]) and re.fullmatch(r"(?i)-?[\d,]+(\.\d+)?\s*(dr|cr)\.?", x.strip())), "")
            amt = _money(part) if part else ZERO
        if amt:
            v["rows"].append({"l": name, "amt": str(amt), "bills": [], "cc": []})
        elif not on:
            v["text"] = f"{v['text']} {name}".strip()[:1000]
    bad = sum(1 for v in out["vouchers"] if not v["off"] and sum((D(r["amt"]) for r in v["rows"]), ZERO))
    if out["vouchers"] and bad > len(out["vouchers"]) / 2:
        stop("The day book shows only one ledger for each voucher. In Tally press Alt+F1 (Detailed) before the export, or export it as XML.", "file")
    return f"{len(out['vouchers'])} vouchers"


def merged(files: list[dict]) -> dict:
    """All files together. What a later file knows more exactly fills what an earlier one left empty."""
    out = empty()
    close = []
    for f in files:
        s = f["src"]
        for k in ("types", "groups"):
            out[k].update(s[k])
        for k in ("centres", "godowns"):
            out[k] += [x for x in s[k] if x not in out[k]]
        out["vouchers"] += s["vouchers"]
        for n, x in s["items"].items():
            have = out["items"].setdefault(n, dict(x))
            have.update({k: y for k, y in x.items() if y and (not have.get(k) or have[k] == "0")})
        if s["close"]:
            close.append(s)
            continue
        for n, x in s["ledgers"].items():
            have = out["ledgers"].get(n)
            if have is None:
                out["ledgers"][n] = {**x, "bills": list(x["bills"])}
            else:
                have.update({k: y for k, y in x.items() if y and (not have.get(k) or have[k] == "0")})
    for l in out["ledgers"].values():
        l["g"] = l["g"] or own_group(l["under"], out["groups"])
    seen, left = set(), []
    for v in out["vouchers"]:  # the same voucher out of two files
        k = (v["type"], v["no"], v["date"], tuple((r["l"], r["amt"]) for r in v["rows"]))
        if v["no"] and k in seen:
            continue
        seen.add(k)
        v["base"] = base(v["type"], out["types"])
        left.append(v)
    out["vouchers"] = sorted(left, key=lambda v: v["date"])
    out["closes"] = [s["close"] for s in close]
    out["closeLedgers"] = [s["ledgers"] for s in close]
    return out


__all__ = ["base", "merged", "own_group", "read"]
