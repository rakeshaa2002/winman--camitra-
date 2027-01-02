"""Taxes, Projects and Timesheet, Currency, Activity (brief, G7)."""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from django.db.models import Q
from django.utils import timezone

from .. import gstbooks as gst, lists, openitems, projects
from ..assets import month_end
from ..books import day
from ..models import Allocation, BookEvent, Document, Sent, Simple
from ..periods import months
from ..spec import spec
from ..sums import D, ZERO, r2
from ..text import date, month, num
from .base import C, Ctx, Qty, R, Rep, go_doc, go_party, party, state_cell
from .statements import x_cols
from .trade import INR, tax

NOTE = lambda k: spec("reportNotes")[k]  # noqa: E731


def taxs(x: Ctx) -> Rep:
    ds = gst.docs(x.b, ("invoice", "creditnote", "bill", "expense", "vendorcredit"), x.start, x.to)
    ls, g = gst.lines_of(ds), {}
    for d in ds:
        s, sale = -1 if d.kind in ("creditnote", "vendorcredit") else 1, d.kind in ("invoice", "creditnote")
        for l in ls[d.pk]:
            t = l.cgst + l.sgst + l.igst
            if not t:
                continue
            name = f"{'Output' if sale else 'Reverse charge' if d.data.get('rcm') else 'Input'} {'IGST' if d.inter else 'GST'}{num(l.gst)}"
            r = g.setdefault(name, [f"{num(l.gst)}%", ZERO, ZERO])
            r[1] += s * INR(d, l.net)
            r[2] += s * INR(d, t)
    return Rep(x_cols("taxs"), [R([k, *v]) for k, v in sorted(g.items(), key=lambda kv: (not kv[0].startswith("Output"), kv[0]))], key=0, main=3)


def tdss(x: Ctx) -> Rep:
    g: dict = {}
    for d in gst.docs(x.b, ("bill", "expense", "payment"), x.start, x.to):
        t = d.data.get("tds")
        if t and d.tds:
            r = g.setdefault((d.party_id, t.get("code") or ""), [ZERO, ZERO])
            r[0] += INR(d, d.total if d.kind == "payment" else d.sub)
            r[1] += INR(d, d.tds)
    rows = []
    for (p, code), (a, t) in sorted(g.items(), key=lambda kv: party(x.b, kv[0][0]).lower()):
        rows.append(R([party(x.b, p), x.b.party_of[p].pan if p in x.b.party_of else "", lists.tds_text(code), a, a - t, t], go=go_party(x.b, p)))
    return Rep(x_cols("tdss"), rows, (3, 4, 5))


def tdsr(x: Ctx) -> Rep:
    g: dict = {}
    for a in Allocation.objects.filter(book=x.b.book, tds__gt=0, source__kind="receipt", target__isnull=False, date__gte=x.start, date__lte=x.to).exclude(via__status__in=lists.HOLD).exclude(source__data__has_key="bounced").select_related("target"):
        r = g.setdefault(a.target.party_id, [{}, ZERO])
        r[0][a.target_id] = INR(a.target, a.target.sub or a.target.total)
        r[1] += a.tds
    return Rep(x_cols("tdsr"), [R([party(x.b, k), x.b.party_of[k].data.get("tan") or "", "As in Form 168 (old 26AS)", sum(v[0].values(), ZERO), v[1]], go=go_party(x.b, k)) for k, v in g.items()], (3, 4), note=NOTE("tdsr"))


FIVE = ("i", "c", "s", "x")


def g1(x: Ctx) -> Rep:
    t = gst.gstr1(x.b, x.start, x.to)
    rows = [R([name, (t.get(k) or gst.row())["n"], *((t.get(k) or gst.row())[c] for c in ("net", *FIVE))]) for k, name in gst.TABLES]
    used, void = gst.numbers_issued(x.b, x.start, x.to)
    codes = len({r.v[0] for r in hsn(x).rows})
    at = f"from={x.start}&to={x.to}"
    rows += [R(["12, HSN summary", codes, C("Open", go=f"reports/hsn?{at}"), "", "", "", ""], go=f"reports/hsn?{at}"), R(["13, Documents issued", used, f"cancelled {void}", "", "", "", ""], go=f"reports/gaps?{at}")]
    return Rep(x_cols("g1"), rows)


LINES = [("3.1 Outward supplies and inward supplies liable to reverse charge", None, 0), ("(a) Outward taxable supplies, other than zero rated, nil rated and exempted", "a", 1), ("(b) Outward taxable supplies, zero rated", "b", 1),
         ("(c) Other outward supplies, nil rated, exempted", "c", 1), ("(d) Inward supplies liable to reverse charge", "d", 1), ("(e) Non GST outward supplies", "e", 1), ("4. Eligible ITC", None, 0),
         ("(A)(1) Import of goods", "A1", 0), ("(A)(2) Import of services", "A2", 0), ("(A)(3) Inward supplies liable to reverse charge", "A3", 0), ("(A)(4) Inward supplies from ISD", "A4", 0), ("(A)(5) All other ITC", "A5", 0),
         ("(B)(1) ITC reversed: rules 38, 42, 43 and section 17(5)", "B1", 0), ("(B)(2) ITC reversed: others", "B2", 0), ("(C) Net ITC available", "C", 0)]


def g3b(x: Ctx) -> Rep:
    t, rows = gst.gstr3b(x.b, x.start, x.to), []
    for text, k, net in LINES:
        rows.append(R([text], "grp") if k is None else R([text, t[k]["net"] if net else "", *(t[k][c] for c in FIVE)], "sum" if k == "C" else ""))
    return Rep(x_cols("g3b"), rows)


def g2b(x: Ctx) -> Rep:
    ds = [d for d in gst.docs(x.b, ("bill", "expense"), x.start, x.to) if tax(d) and not d.data.get("rcm") and d.party_id and x.b.party_of[d.party_id].gstin]
    has, rows = gst.in_2b(x.b, ds), []
    for d in ds:
        mine, there = tax(d), has.get(d.pk)
        said = C("No GSTR-2B yet", "chip") if there is None else C("Matched", "chip", tone="g") if there == mine else C("Not in 2B", "chip", tone="r") if not there else C("Amount differs", "chip", tone="a")
        rows.append(R([d.number, party(x.b, d.party_id), x.b.party_of[d.party_id].gstin, mine, there, mine - there if there is not None else None, said], go=go_doc(x.b, d)))
    return Rep(x_cols("g2b"), rows, (3, 4, 5), note=NOTE("g2b"))


def selfi(x: Ctx) -> Rep:
    return Rep(x_cols("selfi"), [R([d.date, d.data["self"], party(x.b, d.party_id), INR(d, d.sub), INR(d, tax(d))], go=go_doc(x.b, d)) for d in gst.docs(x.b, ("bill", "expense"), x.start, x.to) if d.data.get("self")], (3, 4), note=NOTE("selfi"))


def hsn(x: Ctx) -> Rep:
    ds = gst.docs(x.b, ("invoice",), x.start, x.to)
    ls, g = gst.lines_of(ds), {}
    for d in ds:
        for l in ls[d.pk]:
            i = x.b.item_of.get(l.item_id)
            code = l.data.get("hsn") or (i.hsn if i else "")
            r = g.setdefault((code, l.gst), [code or "Missing", i.name if i else l.text, i.unit if i else "", ZERO, ZERO, ZERO, ZERO, ZERO])
            for n, v in ((3, l.qty), (4, INR(d, l.net)), (5, INR(d, l.igst)), (6, INR(d, l.cgst)), (7, INR(d, l.sgst))):
                r[n] += v
    rows = [R([*v[:3], Qty(v[3]), *v[4:]]) for _, v in sorted(g.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0))]
    return Rep(x_cols("hsn"), rows, (4, 5, 6, 7), note="Before credit notes.")


def gstrec(x: Ctx) -> Rep:
    """Month by month: the GST ledgers against what the documents give for GSTR-3B."""
    rows = []
    for m in months(max(x.start, x.b.book.start), min(x.to, x.b.today)):
        b3, l = gst.gstr3b(x.b, m, month_end(m)), gst.month(x.b, m)
        three = ("i", "c", "s")
        s = lambda d: sum((d[k] for k in three), ZERO)  # noqa: E731
        mine, there, itc, itc3 = s(l["out"]), s(b3["a"]) + s(b3["b"]), s(l["itc"]), s(b3["C"])
        gap = (mine - there) + (itc - itc3)
        rows.append(R([month(m), mine, there, itc, itc3, C(gap, "bad") if gap else gap], go=f"gst?m={m:%Y-%m}"))
    return Rep(x_cols("gstrec"), rows)


# ------------------------------------------------ projects

def tsd(x: Ctx) -> Rep:
    rows = []
    for t in Simple.objects.filter(book=x.b.book, page="timesheet").order_by("date", "id"):
        d = t.data
        on = day(d.get("Date")) or t.date
        if on and x.start <= on <= x.to:
            rows.append(R([on, d.get("Customer Name") or "", d.get("Project") or "", d.get("Task") or "", d.get("User") or "", d.get("Notes") or "", d.get("Time") or "", state_cell(t.status)], go=f"timesheet/{t.key}"))
    n = sum(lists.minutes(r.v[6]) for r in rows)
    return Rep(x_cols("tsd"), rows, note=f"{lists.hhmm(n)} hours." if rows else "")


def _projects(x: Ctx):
    hours = lists._project_hours(x.b)
    return [(p, {**p.data, **hours.get(p.name, {})}) for p in Simple.objects.filter(book=x.b.book, page="projects").order_by("id")]


def prs(x: Ctx) -> Rep:
    rows = []
    for p, d in _projects(x):
        v = {**(p.data.get("v") or {}), **p.data}
        rows.append(R([p.name, d.get("Customer Name") or "", str(v.get("budget") or v.get("Total Project Hours") or ""), *(str(d.get(c) or "0") for c in ("Logged Hours", "Billable Hours", "Unbilled Hours")), D(d.get("Unbilled Amount"))], go=f"projects/{p.key}"))
    return Rep(x_cols("prs"), rows, (6,))


def prd(x: Ctx) -> Rep:
    """The tasks of one project; the hours that came with the project and those of the time sheet."""
    all_ = _projects(x)
    now = next(((p, d) for p, d in all_ if p.key == x.o.item), all_[0] if all_ else None)
    pick = {"key": "item", "label": "Project", "v": now[0].key if now else "", "items": [[p.key, p.name] for p, _ in all_]}
    if now is None:
        return Rep(x_cols("prd"), [], pick=pick)
    p, d = now
    g: dict = {}
    for r in (d.get("table") or [])[1:]:
        g[r[0]] = [D(r[1]), D(r[2]), D(r[3]), D(r[4])]
    for t in Simple.objects.filter(book=x.b.book, page="timesheet"):
        if t.data.get("Project") == p.name and not t.data.get("counted"):
            r, h = g.setdefault(t.data.get("Task") or "No task", [ZERO] * 4), D(lists.minutes(t.data.get("Time"))) / 60
            r[0] += h
            if t.status in ("Invoiced", "Billed"):
                r[1] += h
            elif t.status != "Non-Billable":
                r[2] += h
                r[3] += h * projects.rate_of(p, t.data.get("Task"), t.data.get("User"))
    return Rep(x_cols("prd"), [R([k, *(Qty(r2(q)) for q in v[:3]), r2(v[3])], go=f"projects/{p.key}") for k, v in g.items()], (1, 2, 3, 4), pick=pick)


def hfc(x: Ctx) -> Rep:
    """Hours and fee for each client, of the period."""
    from ..ownwork import fees
    h = lambda m: Qty(r2(D(m) / 60))  # noqa: E731
    return Rep(x_cols("hfc"), [R([who, *map(h, r[:4]), r2(r[4]), r2(r[5])]) for who, r in fees(x.b, x.start, x.to)], (1, 2, 3, 4, 5, 6), note="A fixed fee counts when it is invoiced; its open hours have no amount of their own.")


# ------------------------------------------------ currency

def _gain(v) -> C:
    return C(v, "bad" if v < 0 else "good")


def fxr(x: Ctx) -> Rep:
    """The gain or loss of each settlement in foreign currency."""
    rows = []
    for a in Allocation.objects.filter(book=x.b.book, target__isnull=False, date__gte=x.start, date__lte=x.to).exclude(target__currency="INR").exclude(via__status__in=lists.HOLD).exclude(source__kind__in=("creditnote", "vendorcredit"))\
            .exclude(source__data__has_key="bounced").select_related("source", "target").order_by("date", "id"):
        s, t = a.source, a.target
        sign = 1 if t.kind in ("invoice", "opinv") else -1
        rows.append(R([a.date, s.number, party(x.b, t.party_id), t.currency, a.amount, C(f"{t.fx:.2f}"), C(f"{s.fx:.2f}"), _gain(sign * (r2(a.amount * s.fx) - r2(a.amount * t.fx)))], go=go_doc(x.b, s)))
    return Rep(x_cols("fxr"), rows, (7,))


def fxu(x: Ctx) -> Rep:
    today, rows = x.b.setting("fx_today") or {}, []
    for side, sign in (("ar", 1), ("ap", -1)):
        for o in openitems.debts(x.b, side, x.to):
            d = o.doc
            if o.journal or d.currency == "INR":
                continue
            open_, rate = r2(o.left / d.fx), D(today.get(d.currency)) or d.fx
            rows.append(R([C(f"{party(x.b, o.party)}, {d.number}"), d.currency, open_, C(f"{d.fx:.2f}"), C(f"{rate:.2f}"), _gain(sign * (r2(open_ * rate) - o.left))], go=go_doc(x.b, d)))
    return Rep(x_cols("fxu"), rows, (5,), note=NOTE("fxu"))


# ------------------------------------------------ activity

def _moment(at) -> str:
    return f"{date(timezone.localtime(at).date())} {timezone.localtime(at):%H:%M}"


def _events(x: Ctx):
    tz = timezone.get_current_timezone()
    return BookEvent.objects.filter(book=x.b.book, at__gte=dt.datetime.combine(x.start, dt.time(), tz), at__lt=dt.datetime.combine(x.to + dt.timedelta(1), dt.time(), tz))


def _go_event(e: BookEvent) -> str:
    return f"{e.page}/{e.key}" if e.page in spec("pages") and e.key and e.action not in ("delete",) else ""


def mails(x: Ctx) -> Rep:
    rows = [R([timezone.localtime(s.created_at).date(), s.to, s.subject, state_cell("Sent" if s.sent_at else s.state)], go=f"{s.page}/{s.key}" if s.page and s.key else "")
            for s in Sent.objects.filter(book=x.b.book).order_by("-id") if x.start <= timezone.localtime(s.created_at).date() <= max(x.to, dt.date.today())]
    return Rep(x_cols("mails"), rows, note="The software sends nothing by itself: Ready means that a person still has to send it.")


def log(x: Ctx) -> Rep:
    return Rep(x_cols("log"), [R([_moment(e.at), e.text, f"by {e.who or 'the software'}" + (f". Reason: {e.why}" if e.why else "")], go=_go_event(e)) for e in _events(x)], note=NOTE("log"))


def exc(x: Ctx) -> Rep:
    return Rep(x_cols("exc"), [R([timezone.localtime(e.at).date(), e.number, e.text, e.why, e.who], go=_go_event(e)) for e in _events(x).filter(Q(exception=True) | ~Q(why=""))], note=NOTE("exc"))


def portal(x: Ctx) -> Rep:
    rows = [(str(p[0]), p[1], p[2]) for p in x.b.setting("portal") or []]
    return Rep(x_cols("portal"), [R([day(d), who, what]) for d, who, what in sorted(rows, reverse=True) if x.start <= day(d) <= x.to])


SERIES = [("invoice", "Invoices"), ("creditnote", "Credit Notes"), ("receipt", "Payments Received"), ("payment", "Payments Made"), ("vendorcredit", "Vendor Credits"), ("journal", "Journals")]


def gaps(x: Ctx) -> Rep:
    """Each series of the year: every number between the first and the last has to be there, used or cancelled."""
    rows, year = [], x.start if x.o.per == "Custom" else None
    from ..books import year_of
    first = year or year_of(x.to)
    for kind, name in SERIES:
        g = defaultdict(list)
        for no, status in Document.objects.filter(book=x.b.book, kind=kind, date__gte=first, date__lte=x.to).exclude(number="").values_list("number", "status"):
            m = re.fullmatch(r"(.*?)(\d+)", no)
            if m:
                g[m[1]].append((int(m[2]), status, len(m[2])))
        if not g:
            rows.append(R([name, "", "", 0, 0, ""]))
        for head, ns in sorted(g.items()):
            have, w = {n for n, _, _ in ns}, max(w for _, _, w in ns)
            lo, hi = min(have), max(have)
            miss = [n for n in range(lo, hi + 1) if n not in have] if hi - lo < 100_000 else []
            said = ", ".join(str(n).zfill(w) for n in miss[:60]) + (f" and {len(miss) - 60} more" if len(miss) > 60 else "")
            rows.append(R([f"{name}, {head or 'no letters in front'}", str(lo).zfill(w), str(hi).zfill(w), len(ns), sum(s == "Void" for _, s, _ in ns), C(said, "bad") if miss else "None"]))
    return Rep(x_cols("gaps"), rows)


ALL = {"taxs": taxs, "tdss": tdss, "tdsr": tdsr, "g1": g1, "g3b": g3b, "g2b": g2b, "selfi": selfi, "hsn": hsn, "gstrec": gstrec, "tsd": tsd, "prs": prs, "prd": prd, "hfc": hfc, "fxr": fxr, "fxu": fxu, "mails": mails, "log": log, "exc": exc,
       "portal": portal, "gaps": gaps}
