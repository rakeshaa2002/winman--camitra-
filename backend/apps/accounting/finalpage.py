"""
The page Final Accounts (brief, F10): the statements in the format of the client, the notes with their text, the mapping of each ledger, last
year's figures, the accounts as PDF on the letterhead of the CA firm and as Excel with formulas, and the figures for the income tax return.

Text and tables of a note are kept by year; a year without its own shows those of the year before.
"""
from __future__ import annotations

import re
from decimal import Decimal

from . import final, ledger, out, reports, store, taxaudit
from .access import Access
from .actions import field, win
from .books import Books
from .forms import Ask, stop
from .models import Account, Simple
from .reports.statements import notes_of
from .spec import spec
from .sums import D, ZERO, r2
from .text import date, drcr, fm, rs
from .yearend import ONE, closed, name_of, year

TABS = [["bs", "Balance Sheet"], ["pl", "Statement of Profit and Loss"], ["cf", "Cash Flow Statement"], ["notes", "Notes to Accounts"], ["map", "Mapping"], ["audit", "Tax audit"]]
UDIN = re.compile(r"\d{2}\d{6}[A-Z0-9]{10}")
SIDES = {"L": "Liabilities", "A": "Assets", "I": "Income", "E": "Expenses"}


def _client(b: Books) -> str:
    return b.book.org.get("name") or b.book.client.name


def page(b: Books, a: Access, q: dict) -> dict:
    a.need("final")
    start, end = year(b, q.get("y"))
    to, fmt = min(end, b.today), final.format_of(b)
    tab = "notes" if q.get("note") else q.get("tab") if q.get("tab") in dict(TABS) else "bs"
    years, y = [], ledger.year_of(b.today)
    while y >= ledger.year_of(b.book.start):
        years.append([name_of(y), name_of(y) + (", closed" if name_of(y) in closed(b) else "")])
        y = y.replace(year=y.year - 1)
    d = {"tab": tab, "tabs": TABS, "year": name_of(start), "years": years, "format": fmt, "formats": final.formats(), "client": _client(b), "title": title(tab, start, to), "can": a.can("final", "e"), "export": a.may("Export data to a file"),
         "sub": "Amounts in Rs" + (f" | CIN {b.book.org['cin']}" if b.book.org.get("cin") else ""), "open": unmapped(b, to), "typed": b.book.start >= start and a.can("final", "e"), "draft": why_draft(b, start, to)}
    if tab in ("bs", "pl", "cf"):
        key = {"cf": "cf", "bs": "bsT" if final.is_t(fmt) else "bs3", "pl": "plT" if final.is_t(fmt) else "pl3"}[tab]
        rep = reports.show(b, a, key, {"per": "Custom", "from": str(start), "to": str(to)}, inside=True)
        for r in rep["rows"]:
            r["go"] = r["go"].replace("final?note=", f"final?y={name_of(start)}&note=")
        d["rep"] = rep
    elif tab == "notes":
        d["notes"], d["heads"] = [_shown(b, n, start, to) for n in notes(b, start, to, fmt)], [date(to), date(start - ONE)]
    elif tab == "audit":
        d["blocks"] = taxaudit.shown(b, a, start, to)
    else:
        d |= mapping(b, to)
    return d


def title(tab: str, start, to) -> str:
    return {"bs": f"Balance Sheet as at {date(to)}", "pl": f"Statement of Profit and Loss for the period {date(start)} to {date(to)}", "cf": f"Cash Flow Statement for the period {date(start)} to {date(to)}",
            "notes": "Notes to Accounts", "map": "Mapping of the ledgers", "audit": f"Lists for the tax audit, {date(start)} to {date(to)}"}[tab]


def why_draft(b: Books, start, to) -> list[str]:
    """What is missing until the accounts can be signed. As long as something is, the PDF says DRAFT."""
    rest = []
    if name_of(start) not in closed(b):
        rest.append(f"The year {name_of(start)} is not closed")
    n = unmapped(b, to)
    if n:
        rest.append(f"{n} {'ledger is' if n == 1 else 'ledgers are'} not mapped")
    f = final.figures(b, to)
    if r2(f.liab) != r2(f.assets):
        rest.append(f"The two sides differ by {fm(f.liab - f.assets)}")
    return rest


# ------------------------------------------------ notes

def notes(b: Books, start, to, fmt: str) -> list[dict]:
    """Every note in its order: number, title, ledgers of this and of last year, tables, text."""
    plain = final.plain_format(b) if final.is_t(fmt) else fmt
    icai, number = final.is_icai(plain), notes_of(b, start, to, plain)
    rows = final.balance_rows(b, to, plain)[0] + final.result_rows(b, start, to, plain)[0]
    name = {r.note: re.sub(r"^(\([a-z]\)|[IVX]+\.) |^Tax expense: \(1\) ", "", r.text) for r in rows if r.note}
    now, was = final.figures(b, to), final.last_sheet(b, start)
    had = final.results(b, start.replace(year=start.year - 1), start - ONE) if b.book.start < start else None
    typed, company = final.last_year(b, start), not icai
    of_year = {"is": name_of(start)}
    have, said, own = [], b.setting("notetext") or {}, spec("finalPage")
    for key, head, place, ready in own["notes"]:
        have.append((place, {"k": key, "n": "", "title": head, "text": _of_year(said.get(key), of_year["is"]), "ready": ready, "lines": None, "tables": []}))
    out_ = [n for place, n in have if place == "first"]
    for k, n in number.items():
        keys = ("pur", "chg") if icai and k == "pur" else (k,)
        lines: dict[tuple, list] = {}
        for src, i in ((now if k in now.v else now.result, 0), (was if k in was.v else had, 1)):
            for line in keys:
                for t, v, acc in (src.of.get(line, []) if src else []):
                    lines.setdefault((t, acc), [ZERO, ZERO])[i] += v
        last = sum(((was.v.get(x, ZERO) or (had.v.get(x, ZERO) if had else typed.get(x, ZERO))) for x in keys), ZERO)
        gap = last - sum((v[1] for v in lines.values()), ZERO)
        if gap:
            lines[("As in the accounts of last year", None)] = [ZERO, gap]
        out_.append({"k": k, "n": n, "title": name[k], "text": _of_year(said.get(k), of_year["is"]), "ready": "", "lines": [[t, *v, acc] for (t, acc), v in lines.items()],
                     "tables": _tables(b, k, start, to, company)})
    return out_ + [n for place, n in have if place == "last"]


def _of_year(kept: dict | None, y: str):
    """What is kept for this year, or for the last year before it."""
    found = [k for k in sorted(kept or {}) if k <= y]
    return kept[found[-1]] if found else None


def _tables(b: Books, k: str, start, to, company: bool) -> list[dict]:
    made = []
    if company:
        kept = b.setting("notetables") or {}
        for key, head, at, cols in spec("finalPage")["tables"]:
            if at == k:
                made.append({"k": key, "title": head, "cols": [[c, n > 0] for n, c in enumerate(cols)], "rows": _of_year(kept.get(key), name_of(start)) or [], "edit": True})
        if k in ("tr", "tp"):
            rep = reports.make(b, None, "ar3" if k == "tr" else "ap3", {"per": "Custom", "from": str(start), "to": str(to)})[2]
            rows = [[reports.plain(v) for v in r.v] for r in rep.rows]
            line = final.figures(b, to).v.get(k, ZERO)
            less = r2(rep.rows[-1].v[-1] - line)
            if less:  # credit notes that are not set against an invoice or a bill have no due day
                blank = [""] * (len(rep.cols) - 2)
                rows += [["Less: credit notes and debit notes not set off yet", *blank, fm(-less)], ["As in the balance sheet", *blank, fm(line)]]
            made.append({"k": "", "title": "Ageing from the due day", "cols": [[*reports.sides_name(c)] for c in rep.cols], "rows": rows, "edit": False})
        if k == "rev":
            rep = reports.make(b, None, "ratio", {"per": "Custom", "from": str(start), "to": str(to)})[2]
            made.append({"k": "", "title": "Ratios", "cols": [[*reports.sides_name(c)] for c in rep.cols], "rows": [[reports.plain(v) for v in r.v] for r in rep.rows], "edit": False})
    if k == "ppe":
        op, rows, t = ledger.balances(b, start - ONE), [], [ZERO] * 4
        mv = {r.account.key: r for r in ledger.trial(b, start, to)}
        for acc in sorted(b.accounts.values(), key=lambda x: (x.position, x.pk)):
            r = mv.get(acc.key)
            if acc.line in ("ppe", "ita") and r and (op.get(acc.key) or r.dr or r.cr):
                v = [op.get(acc.key, ZERO), r.dr, r.cr, r.cl]
                t = [x + z for x, z in zip(t, v)]
                rows.append([acc.name, *map(fm, v)])
        made.append({"k": "", "title": "Movement of the year, cost and accumulated depreciation", "cols": [["Ledger", False], ["Opening", True], ["Added", True], ["Taken out", True], ["Closing", True]], "rows": [*rows, ["Total", *map(fm, t)]] if rows else [], "edit": False})
    return [x for x in made if x["rows"] or x["edit"]]


def _shown(b: Books, n: dict, start, to) -> dict:
    lines = n["lines"]
    if lines is not None:
        go = lambda acc: f"reports/acctx?acc={acc}&from={start}&to={to}" if acc else f"reports/pl?from={start}&to={to}" if n["k"] == "rs" else ""  # noqa: E731
        lines = [{"v": [t, fm(x), fm(y) if y else ""], "go": go(acc) if x else ""} for t, x, y, acc in lines]
    total = [fm(sum((x[i] for x in n["lines"]), ZERO)) for i in (1, 2)] if n["n"] else None
    return {**n, "lines": lines, "total": total, "text": n["text"] if n["text"] is not None else n["ready"], "check": bool(n["ready"]) and n["text"] is None}


# ------------------------------------------------ mapping

def itr_lines(b: Books) -> list[list[str]]:
    """Part A-BS and Part A-P&L of the ITR. For a company they are the lines of Schedule III."""
    return [[x[0], x[1], x[2] or x[3]] for x in final.s3()] if "Company" in (b.book.org.get("btype") or "") else spec("finalPage")["itr"]


def itr_of(b: Books, acc: Account) -> str:
    have, known = acc.data.get("itr"), {x[0] for x in itr_lines(b)}
    if have in known:
        return have
    own = spec("finalPage")
    usual = acc.line if "Company" in (b.book.org.get("btype") or "") else own["itrAccount"].get(acc.key) or own["itrLine"].get(acc.line or "", "")
    return usual if usual in known else ""


def _mapped(b: Books, to) -> list[tuple[Account, Decimal]]:
    """The ledgers that stand in the statements of the year."""
    have = ledger.balances(b, to)
    return [(x, have[x.key]) for x in sorted(b.accounts.values(), key=lambda x: (x.position, x.pk)) if have.get(x.key)]


def unmapped(b: Books, to) -> int:
    return sum(1 for x, _ in _mapped(b, to) if x.key == "suspense" or not x.line or not itr_of(b, x))


def _may_stand(acc: Account, side: str) -> bool:
    return side in (("I", "E") if ledger.is_pl(acc) else ("L", "A"))


def mapping(b: Books, to) -> dict:
    s3 = [[x[0], x[1], (x[3] if final.is_icai(final.plain_format(b)) else x[2]) or x[3]] for x in final.s3()]
    rows = [{"key": x.key, "v": [x.name, x.type, drcr(v)], "line": x.line if x.key != "suspense" else "", "itr": itr_of(b, x), "pl": ledger.is_pl(x), "stuck": x.key == "suspense", "go": f"reports/acctx?acc={x.key}"} for x, v in _mapped(b, to)]
    return {"rows": rows, "lines": s3, "itr": itr_lines(b)}


# ------------------------------------------------ what can be done

def do(b: Books, a: Access, what: str, key: str, q: dict, v: dict | None, ok: list[str]) -> dict:
    a.need("final")
    f = {"format": _format, "map": _map, "text": _text, "table": _table, "prev": _prev, "sign": _sign, "file": _file, "itr": _send, "blocks": taxaudit.opening}.get(what)
    if f is None:
        stop("This is not possible here")
    if what != "file":
        a.need("final", "e")
    start, end = year(b, q.get("y"))
    return f(b, a, key, start, min(end, b.today), v, ok)


def _keep(b: Books, name: str, value):
    b.book.settings = {**b.book.settings, name: value}
    b.book.save(update_fields=["settings"])


def _format(b, a, key, start, to, v, ok):
    if key not in final.formats():
        stop("Choose a format of the list")
    _keep(b, "final_format", key)
    store.log(b, "edit", f"Format of the final accounts: {key}", "final")
    return {"toast": key}


def _map(b, a, key, start, to, v, ok):
    acc = b.accounts.get(key)
    which, line = ("itr", (v or {}).get("itr")) if "itr" in (v or {}) else ("line", (v or {}).get("line"))
    lines = {x[0]: x for x in (itr_lines(b) if which == "itr" else final.s3())}
    if acc is None or line not in lines or acc.key == "suspense":
        stop("Choose a line of the list" if acc is None or acc.key != "suspense" else "The suspense account is no line of the accounts. Book what stands in it.")
    if not _may_stand(acc, lines[line][1]):
        stop(f"{acc.name} is a ledger of the {'profit and loss' if ledger.is_pl(acc) else 'balance sheet'}. Choose a line from there.")
    old = acc.line if which == "line" else itr_of(b, acc)
    acc = Account.objects.get(pk=acc.pk)
    if which == "line":
        acc.line = line
    else:
        acc.data = {**acc.data, "itr": line}
    acc.save()
    b.load()
    label = lambda k: (lines[k][2] or lines[k][-1]) if k in lines else "not mapped"  # noqa: E731
    store.log(b, "edit", f"{'Statement line' if which == 'line' else 'Line of the ITR'} of {acc.name}: {label(old)} to {label(line)}", "coa", acc.key)
    store.bump(b)
    return {"toast": "Mapped"}


def _text(b, a, key, start, to, v, ok):
    n = next((n for n in notes(b, start, to, final.format_of(b)) if n["k"] == key), None)
    if n is None:
        stop("This note is not there")
    if v is None:
        return win("text", f"Text of the note: {n['title']}", [field("t", "Text", "area", n["text"] if n["text"] is not None else n["ready"])], "Save", wide=760, note="It stands under the figures and is kept for next year.")
    all_ = b.setting("notetext") or {}
    _keep(b, "notetext", {**all_, key: {**(all_.get(key) or {}), name_of(start): str(v.get("t") or "").strip()[:8000]}})
    store.log(b, "edit", f"Text of the note {n['title']}, {name_of(start)}", "final", key)
    return {"toast": "Saved"}


def _table(b, a, key, start, to, v, ok):
    t = next((t for t in spec("finalPage")["tables"] if t[0] == key), None)
    if t is None:
        stop("This table is not there")
    all_, y = b.setting("notetables") or {}, name_of(start)
    if v is None:
        rows = _of_year(all_.get(key), y) or [[""] * len(t[3])]
        return win("table", t[1], [field("g", t[1], "grid", rows, cols=[[c, "text" if not n else "num"] for n, c in enumerate(t[3])], add=1)], "Save", wide=820)
    rows = [[str(c or "").strip()[:200] for c in r][:len(t[3])] for r in v.get("g") or []]
    _keep(b, "notetables", {**all_, key: {**(all_.get(key) or {}), y: [r for r in rows if any(r)][:60]}})
    store.log(b, "edit", f"Table of the notes: {t[1]}, {y}", "final", key)
    return {"toast": "Saved"}


def _prev(b, a, key, start, to, v, ok):
    """The figures of the year before the books began, typed from the signed accounts."""
    if b.book.start < start:
        stop(f"The figures of {name_of(start - ONE)} come from the books.")
    sheet = not final.has_last(b, start)
    lines = [x for x in final.s3() if sheet or x[1] in ("I", "E")]
    lines.insert(next(n for n, x in enumerate(lines) if x[0] == "pur") + 1, ["chg", "E", "Changes in inventories (minus when the stock grew)", ""])
    have = b.setting("prev") or {}
    if v is None:
        return win("prev", f"Figures of {name_of(start - ONE)}", [field(x[0], f"{SIDES[x[1]]}: {x[2] or x[3]}", "money", have.get(x[0]) or "") for x in lines], "Save", wide=640,
                   note="For the column of last year. Type them from the signed accounts." + ("" if sheet else " The balance sheet of last year comes from the opening balances."))
    got = {x[0]: str(r2(D(v.get(x[0])))) for x in lines if D(v.get(x[0]))}
    if sheet:
        left, right = (sum((D(got.get(x[0])) for x in lines if x[1] == side), ZERO) for side in "LA")
        if left != right:
            stop(f"Liabilities {fm(left)} and assets {fm(right)} of last year must be equal")
    _keep(b, "prev", {**{k: z for k, z in have.items() if k not in {x[0] for x in lines}}, **got})
    store.log(b, "edit", f"Figures of {name_of(start - ONE)} typed", "final")
    return {"toast": "Saved"}


def signs(b: Books, start) -> dict:
    """Who signs. Names stay for next year; UDIN and date belong to one year."""
    kept = b.setting("sign") or {}
    own, last = kept.get(name_of(start)), _of_year(kept, name_of(start)) or {}
    return own or {**last, "udin": "", "on": ""}


def _sign(b, a, key, start, to, v, ok):
    s, firm = signs(b, start), b.book.client.firm
    if v is None:
        f = [field("ca", "Chartered Accountant who signs", "text", s.get("ca")), field("as", "Signs as", "list", s.get("as") or "Partner"), field("mno", "Membership number", "text", s.get("mno")), field("frn", "Firm registration number", "text", s.get("frn")),
             field("udin", "UDIN", "text", s.get("udin"), help="Made on the site of ICAI by the person who signs, 18 letters and figures. CA Mitra never makes it."), field("place", "Place", "text", s.get("place")), field("on", "Date", "date", s.get("on") or ""),
             field("c1", "Signs for the client", "text", s.get("c1")), field("d1", "As, with DIN", "text", s.get("d1")), field("c2", "Second person", "text", s.get("c2")), field("d2", "As, with DIN", "text", s.get("d2"))]
        f[1]["opts"] = ["Partner", "Proprietor"]
        return win("sign", "Who signs", f, "Save", wide=640, note=f"For the last lines of the PDF. The letterhead is {firm.name}" + (f", {firm.address}" if firm.address else ""))
    new = {k: str(v.get(k) or "").strip()[:150] for k in ("ca", "as", "mno", "frn", "udin", "place", "on", "c1", "d1", "c2", "d2")}
    new["udin"] = new["udin"].upper().replace(" ", "")
    if new["udin"] and not UDIN.fullmatch(new["udin"]):
        stop("A UDIN has 18 letters and figures: the year, the membership number and ten more", "udin")
    if new["mno"] and new["udin"] and new["udin"][2:8] != new["mno"].zfill(6):
        stop("This UDIN belongs to another membership number", "udin")
    _keep(b, "sign", {**(b.setting("sign") or {}), name_of(start): new})
    store.log(b, "edit", f"Signature of the final accounts {name_of(start)}" + (f", UDIN {new['udin']}" if new["udin"] else ""), "final")
    return {"toast": "Saved"}


# ------------------------------------------------ PDF and Excel

PARTS = [["bs", "Balance Sheet"], ["pl", "Statement of Profit and Loss"], ["cf", "Cash Flow Statement"], ["notes", "Notes to Accounts"]]
LISTS = ["audit", "Lists for the tax audit"]  # working papers: only as Excel


def _file(b, a, key, start, to, v, ok):
    a.need_more("Export data to a file")
    kind = "XLSX" if key == "XLSX" else "PDF"
    if v is None:
        rest = why_draft(b, start, to) if kind == "PDF" else []
        return win("file", "Final accounts as PDF" if kind == "PDF" else "Final accounts as Excel", [field(k, t, "tick", k != "audit") for k, t in (PARTS if kind == "PDF" else [*PARTS, LISTS])], "Make the file",
                   note=f"It is marked DRAFT: {'. '.join(rest)}." if rest else "On the letterhead of the firm, with place for the signatures." if kind == "PDF" else "Totals and lines are formulas; the lines take their amounts from the notes.")
    want = [k for k, _ in (PARTS if kind == "PDF" else [*PARTS, LISTS]) if v.get(k)]
    if not want:
        stop("Choose at least one part")
    return {"download": f"final/file?y={name_of(start)}&as={kind}&parts={','.join(want)}"}


def file(b: Books, a: Access, q: dict):
    a.need("final")
    a.need_more("Export data to a file")
    start, end = year(b, q.get("y"))
    to, kind = min(end, b.today), "XLSX" if q.get("as") == "XLSX" else "PDF"
    asked = (q.get("parts") or "").split(",")
    lists = kind == "XLSX" and "audit" in asked
    want = [k for k, _ in PARTS if k in asked] or ([] if lists else [k for k, _ in PARTS])
    made = [*sheets(b, start, to, want), *(taxaudit.sheets(b, a, start, to) if lists else [])]
    data = out.file([s for _, s in made], "XLSX", out.FORMATS[2]) if kind == "XLSX" else _pdf(b, made, start, to)
    store.log(b, "export", f"Final accounts {name_of(start)} as {kind}", "final")
    return out.answer(data, kind, f"{b.book.org.get('short') or b.book.client.name} Final Accounts {name_of(start)}")


def sheets(b: Books, start, to, want: list[str]) -> list[tuple[str, out.Sheet]]:
    fmt = final.format_of(b)
    note_lines, at = [], {}
    both = [date(to), date(start - ONE)]
    for n in notes(b, start, to, fmt):
        text = n["text"] if n["text"] is not None else n["ready"]
        if not n["lines"] and not text and not any(t["rows"] for t in n["tables"]):
            continue
        note_lines.append(out.Line([f"Note {n['n']}: {n['title']}" if n["n"] else n["title"]], True))
        first = len(note_lines)
        note_lines += [out.Line([t, r2(x), r2(y)], False, 1) for t, x, y, _ in n["lines"] or []]
        if n["lines"]:
            at[n["k"]] = len(note_lines)
            rows = range(first, len(note_lines))
            note_lines.append(out.Line(["Total", *(out.made_of(r2(sum((x[i] for x in n["lines"]), ZERO)), [(1, None, r, i) for r in rows]) for i in (1, 2))], True))
        for t in n["tables"]:
            if t["rows"]:
                note_lines.append(out.Line([t["title"]], True, 1))
                note_lines += [out.Line([f"{r[0]}: " + "; ".join(f"{c[0]} {x}" for c, x in zip(t["cols"][1:], r[1:]) if str(x) not in ("", "-"))], False, 1) for r in t["rows"]]
        if text:
            note_lines += [out.Line([x], False, 1) for x in text.split("\n") if x.strip()]
    top = lambda k: [_client(b), title(k, start, to), "Amounts in Rs"]  # noqa: E731
    made: list[tuple[str, out.Sheet]] = []
    notes_at = len(want) - 1 if "notes" in want else None
    for k in want:
        name = dict(PARTS)[k]
        if k == "notes":
            made.append((k, out.Sheet("Notes to Accounts", top(k), [("Particulars", False), *((h, True) for h in both)], note_lines)))
        elif k == "cf" or final.is_t(fmt):
            s = reports.sheet(b, None, {"cf": "cf", "bs": "bsT", "pl": "plT"}[k], {"per": "Custom", "from": str(start), "to": str(to)})
            made.append((k, out.Sheet(name, top(k), s.cols, s.lines, [])))
        else:
            rows = final.balance_rows(b, to, fmt)[0] if k == "bs" else final.result_rows(b, start, to, fmt)[0]
            made.append((k, out.Sheet(name, top(k), [("Particulars", False), ("Note No.", False), *((h, True) for h in both)], _lines(rows, k, notes_of(b, start, to, fmt), at, notes_at))))
    return made


def _lines(rows: list[final.Row], k: str, number: dict, at: dict, notes_at: int | None) -> list[out.Line]:
    """Each line takes its amount from its note, each total from its lines: as formulas, where they make the amount."""
    lines, where, since = [], {}, 0
    for n, r in enumerate(rows):
        cells = [r.text, number.get(r.note, "") if r.note else "", *(None if x is None else r2(x) for x in (r.now, r.was))]
        refs: list = []
        if r.kind == "line" and r.note and r.now is not None:
            where[r.note] = n
            refs = [[(1, notes_at, at[r.note], i)] for i in (1, 2)] if notes_at is not None and r.note in at else []
        elif r.kind == "total" and k == "bs":
            mine = [m for m in range(since, n) if rows[m].kind in ("line", "part")]
            refs, since = [[(1, None, m, i) for m in mine] for i in (2, 3)], n + 1
        elif r.kind == "total":
            w, t = where, {x.text.split(" ")[0]: m for m, x in enumerate(rows[:n]) if x.kind == "total"}
            terms = {"III.": [(1, w.get("rev")), (1, w.get("oi"))], "Total": [(1, w.get(c)) for c in final.COSTS], "V.": [(1, t.get("III.")), (-1, t.get("Total"))], "IX.": [(1, t.get("V.")), (-1, w.get("rem"))],
                     "XV.": [(1, t.get("IX.")), (-1, w.get("tax"))]}.get(r.text.split(" ")[0], [])
            refs = [[(s, None, m, i) for s, m in terms if m is not None] for i in (2, 3)]
        for i, ref in enumerate(refs):
            if ref and cells[2 + i] is not None:
                cells[2 + i] = out.made_of(cells[2 + i], ref)
        lines.append(out.Line(cells, r.kind in ("head", "sub", "total"), {"line": 1, "part": 2}.get(r.kind, 0)))
    return lines


def _pdf(b: Books, made: list[tuple[str, out.Sheet]], start, to) -> bytes:
    from apps.core.paper_pdf import pdf
    from apps.gst.paper import AMOUNT, Paper, TEXT, Table
    firm, s, draft, papers = b.book.client.firm, signs(b, start), why_draft(b, start, to), []
    contact = " | ".join(x for x in (firm.contact_phone, firm.contact_email) if x)
    for k, x in made:
        t = Table("", [(c, AMOUNT if r else TEXT) for c, r in x.cols])
        for l in x.lines:
            cells = [out._said(v, out.FORMATS[2]) for v in l.cells]
            cells[0] = "\xa0\xa0" * l.indent + cells[0]
            t.add(*cells, strong=l.bold or l.total, head=len(cells) == 1)
        papers.append(Paper(firm.name, [v for v in ("Chartered Accountants", firm.address, contact) if v], [Table(x.heads[0], []), Table(f"{x.heads[1]}. {x.heads[2]}", []), *(_note_tables(b, start, to) if k == "notes" else [t]), _signed(b, s, firm)], [], mark="DRAFT" if draft else ""))
    return pdf(*papers, foot=f"{_client(b)}, {name_of(start)}", upright=True)


def _note_tables(b: Books, start, to) -> list:
    """The notes on paper: the heading, the ledgers, the tables and the text of each."""
    from apps.gst.paper import AMOUNT, TEXT, Table
    made = []
    for n in notes(b, start, to, final.format_of(b)):
        text = n["text"] if n["text"] is not None else n["ready"]
        tables = [t for t in n["tables"] if t["rows"]]
        if not (n["lines"] or text or tables):
            continue
        made.append(Table(f"Note {n['n']}: {n['title']}" if n["n"] else n["title"], [], note=text if not n["lines"] else ""))
        if n["lines"]:
            t = Table("", [("Particulars", TEXT), (date(to), AMOUNT), (date(start - ONE), AMOUNT)])
            for name, now, was, _ in n["lines"]:
                t.add(name, fm(now), fm(was))
            t.add("Total", *(fm(sum((x[i] for x in n["lines"]), ZERO)) for i in (1, 2)), strong=True)
            made.append(t)
        for x in tables:
            t = Table("", [(c, AMOUNT if r else TEXT) for c, r in x["cols"]])
            for r in x["rows"]:
                t.add(*r, strong=r[0] == "Total")
            made += [Table(x["title"], []), t]
        if text and n["lines"]:
            made.append(Table("", [], note=text))
    return made


def _signed(b: Books, s: dict, firm):
    from apps.gst.paper import TEXT, Table
    t = Table("", [(f"For {_client(b)}", TEXT), (f"As per our report of even date. For {firm.name}, Chartered Accountants" + (f", FRN {s['frn']}" if s.get("frn") else ""), TEXT)])
    line = "_" * 24
    two = [f"\n\n{line}\n{s.get(c) or 'Name'}\n{s.get(d) or ''}" for c, d in (("c1", "d1"), ("c2", "d2")) if c == "c1" or s.get(c)]
    day_ = date(s["on"]) if s.get("on") else ""
    t.add("\n".join(two), f"\n\n{line}\n{s.get('ca') or 'Name'}, {s.get('as') or 'Partner'}\nMembership No. {s.get('mno') or '_' * 10}\nUDIN {s.get('udin') or '_' * 18}\nPlace {s.get('place') or '_' * 10}   Date {day_ or '_' * 10}")
    return t


# ------------------------------------------------ the income tax return

def draft_of(b: Books, start, to) -> dict:
    """Part A of the ITR from the mapping, and the figures of the business for the computation."""
    f, names = final.figures(b, to), {x[0]: x for x in itr_lines(b)}
    sums: dict[str, Decimal] = {}
    company, own = "Company" in (b.book.org.get("btype") or ""), spec("finalPage")["itrLine"]
    for src in (f, f.result):
        for line, rows in src.of.items():
            for _, v, acc in rows:
                known = line not in ("pur", "chg") or acc != "stock"  # the stock ledger is split there
                code = itr_of(b, b.accounts[acc]) if acc in b.accounts and known and not (line == "stb" and b.accounts[acc].type == "Bank") else ("pur" if line == "chg" else line) if company else own[line]
                v = v if src is f.result or names[code][1] in "IE" or _side(line) == names[code][1] else -v
                sums[code] = sums.get(code, ZERO) + v
    p, acc = f.result, lambda k: ledger.moved(b, start, to).get(k, ZERO)  # noqa: E731
    return {"rows": [[SIDES[x[1]], x[2], str(r2(sums[x[0]]))] for x in itr_lines(b) if sums.get(x[0])], "np": r2(p.pbt), "dep": r2(p.v.get("dep", ZERO)), "rem": r2(acc("partrem")), "int": r2(acc("partint"))}


def _side(line: str) -> str:
    return next((x[1] for x in final.s3() if x[0] == line), "")


def _send(b, a, key, start, to, v, ok):
    """The figures go to the computation of the income tax module as a draft; a person checks them there."""
    from apps.computation.models import Computation
    from apps.sheet import services as sheet
    ay, c = f"{start.year + 1}-{(start.year + 2) % 100:02d}", b.book.client
    if b.today < start.replace(year=start.year + 1) - ONE:
        stop(f"The year {name_of(start)} is not over yet")
    if unmapped(b, to):
        stop(f"{unmapped(b, to)} ledgers are not mapped. Open the tab Mapping first.")
    comp = Computation.objects.filter(client=c, firm=c.firm, ay=ay).order_by("-id").first()
    if comp is None:
        stop(f"There is no computation of A.Y. {ay} for this client yet. Start it in Income Tax, then send again.")
    if comp.is_locked:
        stop(f"The computation of A.Y. {ay} is approved or filed. It cannot be changed from here.")
    sheet.assert_serves(comp)
    d = draft_of(b, start, to)
    want = {"bp.np": {"v": d["np"]}, "bp.depb": {"v": d["dep"]}}
    if d["rem"] or d["int"]:
        rate = max((D(x.get("int")) for x in b.setting("partners") or []), default=ZERO)
        want["bp.partner"] = {"rem": d["rem"], "intp": d["int"], "rate": rate or ""}
    sheet.sheet_of(comp)
    have = {r.code: r for r in comp.item_rows.filter(code__in=want)}
    if "itr" not in ok:
        named = {"bp.np": "Net profit before tax", "bp.depb": "Depreciation in the books", "bp.partner": "Remuneration and interest of the partners"}
        said = lambda x: " and ".join(rs(D(z)) for k, z in x.items() if k in ("v", "rem", "intp") and D(z)) or "nothing"  # noqa: E731
        text = [f"{named[k]}: {said(x)}" + (f". Now there: {said(have[k].boxes)}, it is replaced" if k in have else "") for k, x in want.items()]
        draft = why_draft(b, start, to)
        raise Ask(ask="sure", title=f"Send to the ITR of A.Y. {ay}", text="\n".join([*text, f"{len(d['rows'])} lines of Part A-BS and Part A-P&L.", "It is a draft. A person checks it in Income Tax, and nothing is filed."] + ([f"Note: {'. '.join(draft)}."] if draft else [])), yes="Send", code="itr")
    for code, boxes in want.items():
        boxes = {k: str(x) if x != "" else "" for k, x in boxes.items()}
        if code in have:
            r = have[code]
            r.boxes, r.source = {**r.boxes, **sheet._boxes(comp.ay, code, boxes)}, "ACCOUNTS"
            r.save()
        elif any(D(x) for x in boxes.values()):
            sheet.add_row(comp, code, boxes, "ACCOUNTS")
    kept, _ = Simple.objects.get_or_create(book=b.book, page="itrdraft", key=ay, defaults={"name": f"A.Y. {ay}"})
    kept.date, kept.data = b.today, {"rows": d["rows"], "by": store.who(), "from": str(start), "to": str(to), "draft": why_draft(b, start, to)}
    kept.save()
    store.log(b, "send", f"Final accounts {name_of(start)} sent to the ITR of A.Y. {ay} as a draft, net profit {fm(d['np'])}", "final")
    return {"say": {"title": "Sent as a draft", "text": f"The figures stand in the computation of A.Y. {ay} of this client, and the lines of Part A below it. Check them there. Nothing is filed."}}


def for_return(client, ay: str) -> dict | None:
    """What the income tax page shows: the lines of Part A that came from the books."""
    x = Simple.objects.filter(book__client=client, page="itrdraft", key=ay).first()
    return x and {"on": date(x.date), "by": x.data.get("by") or "", "rows": x.data["rows"], "note": ". ".join(x.data.get("draft") or [])}


__all__ = ["do", "draft_of", "file", "for_return", "page"]
