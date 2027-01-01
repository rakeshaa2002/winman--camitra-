"""
GST and TDS from the books (brief, I1 to I3): the month, the entries that close it, and what goes to the GST and the TDS module.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal

from django.db.models import F, Sum

from apps.core.exceptions import BusinessRuleError

from . import forms, gstbooks as gst, gstsend, ledger, lists, store
from .access import Access
from .actions import chosen, field, win
from .assets import month_end
from .books import Books, HOLD, day
from .forms import Ask, stop
from .lists import PG
from .models import Document, EntryLine
from .periods import months
from .spec import spec
from .sums import D, ZERO, r2
from .text import date, fm, month, num, rs

ONE = dt.timedelta(1)
THREE = ("i", "c", "s")
NAMES = {"i": "IGST", "c": "CGST", "s": "SGST"}


def month_of(b: Books, text) -> dt.date:
    """The month asked for, inside the books; the month of today when none is."""
    m = re.fullmatch(r"(\d{4})-(\d{2})", str(text or ""))
    first, last = b.book.start.replace(day=1), b.today.replace(day=1)
    try:
        on = dt.date(int(m[1]), int(m[2]), 1) if m else last
    except ValueError:
        on = last
    return min(max(on, first), last)


def _months(b: Books) -> list[list[str]]:
    return [[f"{m:%Y-%m}", month(m)] for m in reversed(list(months(b.book.start, b.today)))]


def _taxpaid(b: Books, name: str, m: dt.date) -> list[Document]:
    return list(Document.objects.filter(book=b.book, kind="journal", **{f"data__{name}": f"{m:%Y-%m}"}).exclude(status__in=("Void", "Rejected")).order_by("date", "id"))


def _booked(docs: list[Document], account: str) -> Decimal:
    return sum((l.debit for d in docs for l in d.lines.select_related("account") if l.account.key == account), ZERO)


def _make(b: Books, a: Access, on: dt.date, text: str, lines: list[dict], **more) -> Document:
    a.need("journals", "c")
    store.must_be_open(b, "journal", on)
    return store.put(b, {"t": "journal", "no": store.next_number(b, "journal", on), "date": on, "notes": text[:500], "vt": "Journal", "status": "Pending Approval" if a.waits else "Published",
                         "by": a.user.get_full_name() or a.user.username, "auto": 1, "lines": lines, **more})


def _said(doc: Document) -> str:
    return f"{doc.number} waits for approval" if doc.status == "Pending Approval" else f"Saved: {doc.number}"


# ------------------------------------------------ GST

def gst_page(b: Books, a: Access, q: dict) -> dict:
    a.need("gst")
    m = month_of(b, q.get("m"))
    z, x, t = month_end(m), gst.month(b, m), gst.gstr1(b, m, month_end(m))
    done, paid = x["done"], _taxpaid(b, "gstfor", m)
    three = lambda d: [fm(d[k]) for k in THREE]  # noqa: E731
    used = lambda f, to: sum((v for g, h, v in x["use"] if (g, h) == (f, to)), ZERO)  # noqa: E731
    late = _booked(paid, "gstint")
    ret1, ret3 = _returns(b, m)
    arn = [[n, f"{r.arn or 'no ARN'}, {date(r.filed_on)}" if r and r.filed_on else "Not filed" if r else "From the GST module"] for n, r in (("ARN of GSTR-1", ret1), ("ARN of GSTR-3B", ret3))]
    rest = x["total"] - _booked(paid, "gstpay")
    return {"m": f"{m:%Y-%m}", "month": month(m), "months": _months(b), "on": bool(b.book.org.get("gstin")), "can": a.can("journals", "c"), "set": bool(done), "draft": done.status if done and done.status in HOLD else "",
            "g1": _tables(b, t, m, z),
            "rows": [["", "Output tax of the month", *three(x["out"])], ["", "Credit brought forward", *three(x["open"])], ["", "Credit of the month", *three(x["itc"])], ["grp", "Credit used", "", "", ""],
                     *(["i1", f"for {NAMES[to]}", *(f"{NAMES[f]} {fm(used(f, to))}" if used(f, to) else "" for f in THREE)] for to in THREE),
                     ["sum", "Tax to pay in cash", *three(x["cash"])], ["", "Reverse charge, always in cash", *three(x["rcm"])], ["sum", "Credit carried forward", *three(x["left"])]],
            "total": rs(x["total"]), "entry": {"no": done.number, "go": f"journals/{done.key}"} if done else None,
            "after": [["Set-off entry", "Done" if done else "Open", f"journals/{done.key}" if done else ""],
                      ["Challan: bank to GST Payable", "Done" if paid and rest <= 0 else "Nothing to pay" if done and not x["total"] else "Open", f"journals/{paid[0].key}" if paid else ""],
                      ["Interest and late fee", rs(late) if late else "None", ""], *([n, v, ""] for n, v in arn),
                      ["Lock the month", "Done" if store.lock_on(b, "invoice", z) else "Open", "locking"]],
            "pay": bool(done and done.status not in HOLD and rest > 0), "gaps": _gaps(b, m, ret1, ret3), "sent": _sent(b, m)}


def _tables(b: Books, t: dict, m: dt.date, z: dt.date) -> list[dict]:
    """The tables of GSTR-1, with 12 and 13 as in the report."""
    codes = {l.data.get("hsn") or (b.item_of[l.item_id].hsn if l.item_id in b.item_of else "") for ls in gst.lines_of(gst.docs(b, ("invoice",), m, z)).values() for l in ls}
    n, void = gst.numbers_issued(b, m, z)
    none = gst.row()
    return [*({"v": [text, str(t.get(k, none)["n"]), *(fm(t.get(k, none)[c]) for c in ("net", "i", "c", "s", "x"))], "k": k} for k, text in gst.TABLES),
            {"v": ["12, HSN summary", str(len(codes)), "Open", "", "", "", ""], "k": "12"}, {"v": ["13, Documents issued", str(n), f"cancelled {void}", "", "", "", ""], "k": "13"}]


def _returns(b: Books, m: dt.date):
    """GSTR-1 and GSTR-3B of the month in the GST module."""
    from apps.gst.models import GstReturn
    reg, _ = gstsend.registration(b)
    if reg is None:
        return None, None
    rows = {r.form: r for r in GstReturn.objects.filter(registration=reg, form__in=("GSTR1", "GSTR3B"), period_start__lte=m, period_end__gte=month_end(m))}
    return rows.get("GSTR1"), rows.get("GSTR3B")


# line of GSTR-3B, its key in the GST module, its key here
LINES_3B = [("3.1(a) Outward taxable supplies", "3.1(a)", "a", 1), ("3.1(b) Zero rated", "3.1(b)", "b", 1), ("3.1(c) Nil rated, exempted", "3.1(c)", "c", 1), ("3.1(d) Reverse charge", "3.1(d)", "d", 1),
            ("4(A)(1) Import of goods", "4(A)(1)", "A1", 0), ("4(A)(2) Import of services", "4(A)(2)", "A2", 0), ("4(A)(3) Reverse charge", "4(A)(3)", "A3", 0), ("4(A)(5) All other ITC", "4(A)(5)", "A5", 0),
            ("4(B)(1) Reversed, rules and section 17(5)", "4(B)(1)", "B1", 0)]


def _gaps(b: Books, m: dt.date, ret1, ret3) -> dict | None:
    """GSTR-3B of the GST module against the books, line by line (I2)."""
    if ret3 is None:
        return None
    from apps.gst.lifecycle import summary_figures
    there, mine, rows, off = summary_figures(ret3), gst.gstr3b(b, ret3.period_start, ret3.period_end), [], 0
    for text, key, k, net in LINES_3B:
        side = (there["outward"] if net else there["itc"]).get(key)
        if side is None:
            continue
        for name, h, own in (*((("Taxable value", "value", "net"),) if net else ()), ("IGST", "igst", "i"), ("CGST", "cgst", "c"), ("SGST", "sgst", "s"), ("Cess", "cess", "x")):
            x, y = r2(mine[k][own]), D(side.get(h))
            if x or y:
                off += x != y
                rows.append([text, name, fm(x), fm(y), fm(x - y) if x != y else ""])
    return {"rows": rows, "off": off}


def _sent(b: Books, m: dt.date) -> list[dict]:
    ids = (b.book.settings.get("gstsent") or {}).get(f"{m:%Y-%m}") or {}
    from apps.imports.models import StagedImport
    got = {i.pk: i for i in StagedImport.objects.filter(pk__in=ids.values())}
    return [{"text": {"sales": "Sales, for GSTR-1", "purchases": "Purchases, for the match with GSTR-2B"}[k], "state": got[n].get_status_display(), "to": f"/gst/imports/{n}"} for k, n in ids.items() if n in got]


def entry(x: dict) -> list[dict]:
    """The set-off of a month as lines of a journal. A minus, as after a month with more credit notes than sales, stands on the other side."""
    lines = []

    def put(acc, v):
        if v:
            lines.append({"acc": acc, "dr": v if v > 0 else ZERO, "cr": -v if v < 0 else ZERO})
    for side, keys in (("out", gst.OUT), ("rcm", gst.RCM)):
        for k in ("c", "s", "i"):
            put(keys[k], x[side][k])
    for k in ("c", "s", "i"):
        put(gst.INN[k], -sum((v for f, _, v in x["use"] if f == k), ZERO))
    put("gstpay", -x["total"])
    return lines


def _open_papers(b: Books, a: dt.date, z: dt.date) -> int:
    return Document.objects.filter(book=b.book, kind__in=("invoice", "creditnote", "bill", "expense", "vendorcredit"), date__gte=a, date__lte=z, status__in=("Draft", "Pending Approval")).count()


def gst_do(b: Books, a: Access, do: str, m: dt.date, v: dict | None, ok: list[str]) -> dict:
    a.need("gst")
    z, x = month_end(m), gst.month(b, m)
    if do == "setoff":
        if x["done"]:
            stop(f"{month(m)} is set off already, journal {x['done'].number}. Void it first, then make the entry again.")
        if z > b.today:
            stop(f"{month(m)} is not over yet")
        lines = entry(x)
        if not lines:
            stop(f"There is no GST in {month(m)}")
        wait = _open_papers(b, m, z)
        early = [p for p in months(b.book.start, m - ONE) if m > b.book.start.replace(day=1) and (y := gst.month(b, p)) and not y["done"] and entry(y)]
        if "setoff" not in ok:
            raise Ask(ask="sure", title="Make the set-off entry", yes="Make the entry", code="setoff",
                      text=f"Date {date(z)}. Output GST is set against input GST, {rs(x['total'])} goes to GST Payable."
                      + (f"\n\n{wait} {'document' if wait == 1 else 'documents'} of this month {'is' if wait == 1 else 'are'} still a draft or waiting for approval and not in these figures." if wait else "")
                      + (f"\n\nNot set off yet: {', '.join(month(p) for p in early)}. The credit brought forward still holds what these months use." if early else ""))
        doc = _make(b, a, z, f"GST set-off of {m:%Y-%m}, as in GSTR-3B", lines, gstset=f"{m:%Y-%m}")
        store.log(b, "create", f"GST set-off of {month(m)}", "journals", doc.key, doc.number)
        return {"toast": _said(doc)}
    if do == "challan":
        if not x["done"] or x["done"].status in HOLD:
            stop("Make the set-off entry first" if not x["done"] else f"{x['done'].number} is not approved yet")
        rest = x["total"] - _booked(_taxpaid(b, "gstfor", m), "gstpay")
        if rest <= 0:
            stop("The challan of this month is booked already")
        return _challan(b, a, v, m, rest, "gstpay", "GST", "Challan number (CPIN or CIN)")
    if do == "send":
        return _send_gst(b, m, ok)
    raise BusinessRuleError("This is not possible here.")


def _challan(b: Books, a: Access, v: dict | None, m: dt.date, rest: Decimal, acc: str, what: str, number: str) -> dict:
    """The payment of a tax: a window first, then a payment voucher to the bank. The person pays on the portal or at the bank."""
    a.need("journals", "c")
    if v is None:
        from .home import first_bank
        return win("challan", "Book the challan", [field("a", "Amount", "show", rs(rest)), field("i", "Interest and late fee", "num", ""), field("d", "Date", "date", str(b.today), must=True),
                                                    field("b", "Paid Through", "account", a="bank", must=True, **chosen(b, "account", first_bank(b))), field("c", number, "text", "")], "Save")
    on, bank, extra, no = day(v.get("d")), b.accounts.get(str(v.get("b") or "")), r2(D(v.get("i"))), " ".join(str(v.get("c") or "").split())[:60]
    if on is None or on > b.today:
        stop("The date of a payment cannot be after today", "d")
    if on < m:
        stop(f"This day is before {month(m)}", "d")
    if bank is None or bank.type not in ("Bank", "Cash", "Credit Card"):
        stop("Choose the bank", "b")
    if extra < 0:
        stop("Interest and late fee cannot be less than zero", "i")
    lines = [{"acc": acc, "dr": rest, "cr": ZERO}, *([{"acc": "gstint", "dr": extra, "cr": ZERO}] if extra else []), {"acc": bank.key, "dr": ZERO, "cr": rest + extra}]
    doc = _make(b, a, on, f"{what}{' challan' if what == 'GST' else ''} of {m:%Y-%m}" + (f", challan {no}" if no else ""), lines, vt="Payment", tax=what, challanno=no, **{"gstfor" if what == "GST" else "tdsfor": f"{m:%Y-%m}"})
    store.log(b, "create", f"{what} challan of {month(m)}, {rs(rest + extra)}", "journals", doc.key, doc.number)
    return {"toast": "Booked: " + doc.number if doc.status not in HOLD else _said(doc)}


def _send_gst(b: Books, m: dt.date, ok: list[str]) -> dict:
    if not b.book.org.get("gstin"):
        stop("This client has no GSTIN in the settings of the books")
    (doc, left), (rows, gaps) = gstsend.sales(b, m), gstsend.purchases(b, m)
    text = gstsend.summary(doc, rows, left + gaps)
    reg, why = gstsend.registration(b)
    if reg is None:
        return {"say": {"title": "Send to the GST module", "text": f"{why}\n\nWhat {month(m)} holds:\n{text}"}}
    if len(doc) <= 2 and not rows:
        stop(f"There is nothing to send for {month(m)}")
    if "send" not in ok:
        raise Ask(ask="sure", title="Send to the GST module", yes="Send", code="send",
                  text=f"{text}\n\nThey go to the GST module as imports of {month(m)}. You look them over there and take them in. CA Mitra prepares, a person files with his own OTP or DSC.")
    gstsend.send(b, m, doc, rows)
    return {"toast": "Sent. Look it over under 'In the GST module'."}


# ------------------------------------------------ TDS

KINDS = ("bill", "expense", "payment")


def _deducted(b: Books, m: dt.date) -> Decimal:
    q = EntryLine.objects.filter(book=b.book, entry__live=True, entry__kind__in=KINDS, account__key="tdspay", date__gte=m, date__lte=month_end(m))
    return q.aggregate(v=Sum(F("credit") - F("debit")))["v"] or ZERO


def _tds_docs(b: Books, m: dt.date) -> list[Document]:
    return [d for d in gst.docs(b, KINDS, m, month_end(m)) if d.data.get("tds") and d.tds]


def pay_by(m: dt.date) -> dt.date:
    days, nxt = spec("due_days"), month_end(m) + ONE
    return nxt.replace(day=days["tds_march"] if m.month == 3 else days["tds"])


def _amount(d: Document) -> Decimal:
    """What the tax was worked on, in rupees."""
    return r2((d.sub or d.total + d.tds) * d.fx)


def tds_page(b: Books, a: Access, q: dict) -> dict:
    a.need("tds")
    m = month_of(b, q.get("m"))
    ds, paid, t = _tds_docs(b, m), _taxpaid(b, "tdsfor", m), _deducted(b, m)
    rest = t - _booked(paid, "tdspay")
    last = min(month_end(m), b.today)
    rows = []
    for d in ds:
        p = b.party_of.get(d.party_id)
        rows.append({"go": f"{PG[d.kind]}/{d.key}", "v": [date(d.date), d.number, p.name if p else "", (p.pan if p else "") or {"t": "Missing", "red": 1}, lists.tds_text(d.data["tds"].get("code")), fm(_amount(d)),
                                                          f"{num(d.data['tds'].get('rate'))}%", fm(d.tds * d.fx), ", ".join(j.number for j in paid) or "-"]})
    chip = None if not t and not paid else ["g", "Challan booked"] if rest <= 0 else ["a", f"{'Rest to pay' if paid else 'Pay'} by {date(pay_by(m))}"]
    return {"m": f"{m:%Y-%m}", "month": month(m), "months": _months(b), "can": a.can("journals", "c"), "chip": chip, "rows": rows, "sum": [fm(sum((_amount(d) for d in ds), ZERO)), fm(sum((r2(d.tds * d.fx) for d in ds), ZERO))],
            "note": ["Ledger TDS Payable on " + date(last), fm(-ledger.balances(b, last).get("tdspay", ZERO))], "pay": rest > 0, "tan": bool(b.book.org.get("tan")), "sent": _tds_sent(ds + paid)}


def _tds_sent(docs: list[Document]) -> list[dict]:
    """The returns of the TDS module that hold rows of this month."""
    from apps.tds.models import QUARTERLY, TdsReturn
    ids = {x["ret"] for d in docs if (x := d.data.get("tds_sent")) and x.get("ret")}
    return [{"text": f"{dict(QUARTERLY)[r.purpose]}, {r.fy} quarter {r.quarter}", "state": r.get_status_display(), "to": f"/tds/returns/{r.pk}"} for r in TdsReturn.objects.filter(pk__in=ids)]


def tds_do(b: Books, a: Access, do: str, m: dt.date, v: dict | None, ok: list[str]) -> dict:
    a.need("tds")
    if do == "challan":
        rest = _deducted(b, m) - _booked(_taxpaid(b, "tdsfor", m), "tdspay")
        if rest <= 0:
            stop(f"No TDS of {month(m)} is open")
        return _challan(b, a, v, m, rest, "tdspay", "TDS", "BSR code and challan number")
    if do == "send":
        a.need("journals", "c")
        return _send_tds(b, m, ok)
    raise BusinessRuleError("This is not possible here.")


def _tan(b: Books):
    """The TAN in the TDS module; it is entered there when it is not."""
    from apps.tds.models import TanRegistration
    from apps.tds.returns import add_tan
    number = b.book.org.get("tan") or ""
    if not number:
        stop("This client has no TAN in the settings of the books")
    found = TanRegistration.objects.filter(client=b.book.client, tan=number).first()
    if found:
        return found
    tan = add_tan(b.book.client, {"tan": number})
    if b.book.demo:
        tan.demo = True
        tan.save()
    return tan


def _send_tds(b: Books, m: dt.date, ok: list[str]) -> dict:
    from apps.gst.periods import financial_year
    from apps.tds import deductions, law, returns
    from apps.tds.models import NON_RESIDENT, RESIDENT, TdsDeduction
    ds, left, groups = _tds_docs(b, m), [], defaultdict(list)
    if not ds:
        stop(f"No TDS in {month(m)}")
    for d in ds:
        p = b.party_of.get(d.party_id)
        code = str(d.data["tds"].get("code") or "")
        purpose = NON_RESIDENT if p and p.treatment == "Overseas" else RESIDENT
        if p is None:
            left.append(f"{d.number}: no vendor")
        elif not any(s["code"] == code for s in law.sections(b.book.firm_id, purpose, d.date)):
            left.append(f"{d.number}: {code} is not a code of this form in the TDS module")
        else:
            groups[purpose].append((d, p, code))
    whole = sum((r2(d.tds * d.fx) for g in groups.values() for d, _, _ in g), ZERO)
    n = sum(map(len, groups.values()))
    if "send" not in ok:
        raise Ask(ask="sure", title="Send to the TDS module", yes="Send", code="send",
                  text=f"{n} {'deduction' if n == 1 else 'deductions'} of {month(m)}, tax {fm(whole)}: deductee, PAN, section, date, amount and tax. What was sent before is brought up to date and not entered twice. The challan goes with them when it is booked with BSR code and number."
                  + (f"\n\nLeft out, {len(left)}:\n" + "\n".join(left[:12]) if left else ""))
    if not n:
        stop("Nothing can be sent:\n" + "\n".join(left))
    tan, fy, quarter = _tan(b), financial_year(m), (m.month - 4) % 12 // 3 + 1
    held = _send_challan(b, tan, fy, quarter, m, groups) if len(groups) == 1 else {}
    counted = {d.pk for d in ds}
    for d in Document.objects.filter(book=b.book, kind__in=KINDS, date__gte=m, date__lte=month_end(m), data__has_key="tds_sent").exclude(pk__in=counted):
        _take_back(d)  # voided, or the tax was taken out of it
    for purpose, g in groups.items():
        ret = returns.open_(tan, purpose, fy, quarter)
        there = set(TdsDeduction.objects.filter(ret=ret).values_list("pk", flat=True))
        rows = []
        for d, p, code in g:
            old = (d.data.get("tds_sent") or {}).get("row")
            if old and old not in there:
                _take_back(d)  # it was in another quarter
            row = {"name": p.name, "pan": p.pan, "code": code, "amount": str(_amount(d)), "paid_on": str(d.date), "deducted_on": str(d.date), "rate": num(d.data["tds"].get("rate")), "tax": str(r2(d.tds * d.fx))}
            rows.append({**row, **({"id": old} if old in there else {}), **held})
        try:
            made = deductions.save(ret, rows, ask_why=False)
        except BusinessRuleError as e:
            bad = (e.details or {}).get("rows") or {}
            stop("The TDS module does not take it: " + ("\n".join(f"{g[int(i)][0].number}: {x['message']}" for i, x in bad.items()) or e.message))
        for (d, _, _), pk in zip(g, made["saved"]):
            _mark(d, ret=ret.pk, row=pk)
    store.log(b, "send", f"TDS of {month(m)} sent to the TDS module: {n} rows, {fm(whole)}", "tds", f"{m:%Y-%m}")
    return {"toast": f"Sent: {n} {'row' if n == 1 else 'rows'}" + (f", {len(left)} left out" if left else "")}


def _mark(d: Document, **x):
    """Where a document stands in the TDS module. It changes nothing in the books, so no new entry is written."""
    d.data = {**{k: v for k, v in d.data.items() if k != "tds_sent"}, **({"tds_sent": x} if x else {})}
    d.save()


def _take_back(d: Document):
    from apps.tds import deductions
    from apps.tds.models import TdsDeduction
    row = TdsDeduction.objects.filter(pk=(d.data.get("tds_sent") or {}).get("row")).select_related("ret").first()
    if row is not None:
        deductions.delete(row.ret, [row.pk])
    _mark(d)


def _send_challan(b: Books, tan, fy: str, quarter: int, m: dt.date, groups: dict) -> dict:
    """One challan with a BSR code and a number goes along, and the rows are put on it."""
    from apps.tds import challans
    from apps.tds.models import TdsChallan
    paid = [d for d in _taxpaid(b, "tdsfor", m) if d.status not in HOLD]
    if len(paid) != 1:
        return {}
    j, digits = paid[0], re.findall(r"\d+", paid[0].data.get("challanno") or "")
    if len(digits) != 2 or len(digits[0]) != 7 or len(digits[1]) > 5:
        return {}
    purpose, g = next(iter(groups.items()))
    by = defaultdict(lambda: ZERO)
    for d, _, code in g:
        by[code] += r2(d.tds * d.fx)
    tax = _booked([j], "tdspay")
    if sum(by.values(), ZERO) != tax:
        return {}
    old = TdsChallan.objects.filter(tan=tan, pk=(j.data.get("tds_sent") or {}).get("challan")).first()
    c = old or challans.save(tan, fy, quarter, purpose, {"date": str(j.date), "bsr": digits[0], "serial_no": digits[1], "tax": str(tax), "interest": str(_booked([j], "gstint")), "codes": [{"code": k, "tax": str(x)} for k, x in by.items()]})
    _mark(j, challan=c.pk)
    return {"challan": c.pk}
