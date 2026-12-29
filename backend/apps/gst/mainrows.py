"""
The lines of the main GST screen, one after the other, exactly as they stand there: headings, tables, empty lines, notes in
red. Three columns: Particulars, Value, Return filing stage.

screens.py knows what there is (forms, tables, amounts, the step a return is at). Here is only how it is written down: which
line follows which, what the value column says, and which of nine texts the filing stage shows. The browser draws the lines as
they come and does what `go` says; it decides nothing.

  value     an amount for a table with one main figure, "Entered" for one without, nothing when nothing is entered
  stage     {label, title, go}: the text is one of STAGES. The due date and the step are in the title
  help      what is behind the (?) of the line
  tick      a tick-box in the value column
  ask       a question with a list in the value column
  columns   what the six columns behind View > Show tax columns have
"""
from __future__ import annotations

from django.utils import timezone

from . import annual, forms, lists
from .models import COMPOSITION, GstRegistration
from .periods import MONTH, QUARTER, YEAR, Period
from .sums import HEADS, VALUES, ZERO

UPLOAD, UPLOAD_FILE, PAY_FILE, FILE, COMPLETED, FETCH_2B, RECONCILE, PMT06, ONLINE = STAGES = (
    "e-Return Upload", "e-Return Upload/File", "e-Pay/ Set-off/ File", "File", "Completed", "Download GSTR-2B", "Reconcile", "e-Payment (PMT-06)", "Prepare online")
FETCH_2A = "Download GSTR-2A"
ENTERED = "Entered"
NO_FIGURE = ("SET", "DOC", "P_B2B", "P_RC", "P_NOTES")  # tables with data, but without one figure that says it
QRMP = "If opted for QRMP scheme, tick the quarterly option in home page"
QRMP_HELP = "A quarterly return is opted for on the portal. Tick it on the home page as well: from then on the first two months of a quarter have a payment (PMT-06) and the Invoice Furnishing Facility, and the return is that of the quarter."
IMS_NOTE = "Go to Forms > Invoice Management System (IMS) > Inward supplies to update Action. See Help."
IMS_HELP = "Before the portal makes GSTR-2B, each document of a supplier is accepted, rejected or kept pending in the Invoice Management System. What is rejected gives no credit. After an action, let the portal compute GSTR-2B again and download it again here."
CHOOSE = "{Click here to select Items}"
CHOOSE_HELP = "Only the tables that are ticked are shown. A table with rows in it stays. The next return begins with the same ones."
OUT_HELP = "Filled from GSTR-1, GSTR-1A and IFF, and from the reverse charge purchases. Open it to see where each figure comes from."
B2B_HELP = "Purchases with reverse charge are in the next line. An invoice that is only in GSTR-2A was declared too late for GSTR-2B: see Reports > Invoices only in GSTR-2A (not in 2B)."
GSTR1A_HELP = "Corrects GSTR-1 of the same period, once, after GSTR-1 is filed and before GSTR-3B is. What was left out is entered as new; what was wrong is restated with its original number. The GSTIN of a customer cannot be changed in it."
IFF_HELP = "Optional. Invoices sent with IFF give registered customers their credit without waiting for the quarter. They are not entered again in GSTR-1 of the quarter. Sales to consumers are not sent with it."
CMP_HELP = "A statement of the tax for the quarter. Sales are entered as totals, without customers, and the tax is paid in cash: a composition taxpayer has no input credit."
RECON_HELP = "Each part is held against GSTR-9. A difference that cannot be explained is declared with its reason; it is not forced to nil."


# ---------------------------------------------------------------- pieces

def _row(id_: str, kind: str, label: str = "", **more) -> dict:
    return {"id": id_, "kind": kind, "code": "", "label": label, "level": 0, "red": False, "bold": False, "help": "", "go": None, "value": None, "entered": False, "columns": None, "stage": None, "tick": None, "ask": None, "off": "", "title": "", **more}


class _Rows(list):
    def blank(self):
        self.append(_row(f"blank{len(self)}", "blank"))

    def note(self, id_: str, label: str, **more):
        self.append(_row(id_, "note", label, red=True, **more))


def go(to: str, **where) -> dict:
    return {"to": to, **where}


def _where(f: dict) -> dict:
    return {"form": f["form"], "on": f["on"]}


def _day(day) -> str:
    return f"{day:%d-%m-%Y}"


def _due(f: dict) -> str:
    if f["filed_on"]:
        return f"Filed on {_day(f['filed_on'])}" + (f", acknowledgement {f['arn']}" if f["arn"] else "")
    if f["form"] == "GSTR1A" and f["due_date"]:
        return f"Before GSTR-3B is filed, which is due on {_day(f['due_date'])}"
    return (("Was due on " if f["due_date"] < timezone.localdate() else "Due on ") + _day(f["due_date"])) if f["due_date"] else ""


def stage_of(f: dict) -> dict:
    """What the third column says of a return. It follows the real state: nothing is called completed that is not filed."""
    way = f.get("filing") or {}
    now, where = way.get("next") or {}, _where(f)
    first = next((a for a in f["actions"] if a["code"] in ("step", "file")), None)
    title = [_due(f)]
    at = next((x for x in way.get("steps", []) if x["current"]), None)
    if at:
        title.append(f"Step {at['no']} of {len(way['steps'])}: {now.get('label') or at['label']}")
    if f["filed_on"]:
        text = COMPLETED
    elif f["form"] == "CMP08":
        text = ONLINE
    else:
        done = now.get("code", "")
        text = {"summary": UPLOAD_FILE, "ready": UPLOAD_FILE, "epay": PAY_FILE, "setoff": PAY_FILE, "file": FILE}.get(done, UPLOAD)
        if text == UPLOAD_FILE and f["form"] in ("GSTR3B",):
            text = PAY_FILE
    why = f.get("early") or (first["why"] if first and not first["enabled"] else "")
    if why:
        title.append(why)
    to = "steps" if way or first and first["code"] == "step" else "online"
    return {"label": text, "title": ". ".join(x.rstrip(".") for x in title if x), "late": bool(f["due_date"] and not f["filed_on"] and not f["optional"] and f["due_date"] < timezone.localdate()), "go": go(to, **where)}


def _section(f: dict, code: str, label: str, **more) -> dict:
    return _row(f"{f['form']}|{f['on']}", "section", label, code=code, bold=True, **{"stage": stage_of(f), "form": f["form"], "on": f["on"], **more})


def value_of(line: dict) -> dict:
    """{value, entered} of a table: its one main figure, or only that there is something."""
    if line["key"] in NO_FIGURE:
        some = line.get("entered", line["count"] > 0)
        return {"value": None, "entered": bool(some)}
    figure = line["value"]
    if line["key"] == "ITC":
        figure = sum((line[h] or ZERO for h in HEADS), ZERO)
    if figure:
        return {"value": figure, "entered": False}
    return {"value": None, "entered": bool(line["count"] or line.get("has_data"))}


def _columns(line: dict) -> dict:
    return {"ref": line.get("ref", ""), "count": line["count"] or None, **{v: line.get(v) for v in VALUES}}


def _table(f: dict, line: dict, label: str = "", level: int = 1, **more) -> dict:
    return _row(f"{f['form']}|{f['on']}|{line['key']}", "line", label or line["label"], level=level, go=go("line", **_where(f), line=line["key"]), columns=_columns(line), key=line["key"], **{**value_of(line), **more})


# ---------------------------------------------------------------- the lists of tables

def ticks(code: str, f: dict, period: Period, wanted) -> dict:
    """A list to tick in, as its dropdown has it. `wanted`: {key: (is it ticked, does it hold data)}"""
    out = [{"key": o["value"], "label": o["label"], "on": wanted[o["value"]][0] or wanted[o["value"]][1], "held": wanted[o["value"]][1]} for o in lists.options(code, period.start, period.end) if o["value"] in wanted]
    words = {o["value"]: o["label"] for o in lists.options(code, period.start, period.end)}
    return {"all": words.get(lists.ALL_OF_THEM, ""), "none": words.get(lists.NONE_OF_THEM, ""), "items": out, **_where(f)}


def _choose(f: dict, code: str, period: Period) -> dict:
    wanted = {c["key"]: (c["on"], c["has_data"]) for c in f.get("choice") or [] if not c.get("group")}
    return _row(f"{f['form']}|{f['on']}*items", "choose", CHOOSE, help=CHOOSE_HELP, go=go("choice", **_where(f), part="items"), choice=ticks(code, f, period, wanted), off=f["lock"]["reason"] if f["lock"] and f["lock"]["code"] == "filed" else "")


def amend_label(f: dict) -> str:
    return lists.NAMES[lists.AMENDMENTS]


def _amend(f: dict, period: Period) -> dict:
    held = {c["key"]: c for c in f.get("choice") or [] if c.get("group")}
    n = sum(c.get("count") or 0 for c in held.values())
    choice = ticks(lists.AMENDMENTS, f, period, {k: (c["on"], c["has_data"]) for k, c in held.items()})
    for x in choice["items"]:
        table = next((s for s in forms.OF_FORM[f["form"]] if s.key == x["key"].removeprefix("AMEND_")), None)
        if table:
            names = list(dict.fromkeys(c.label for g in table.grids for c in g.columns if c.name in forms.AMEND_COLUMNS and not c.extra))
            last = f"{' and '.join(names)} {'are the last two columns' if len(names) > 1 else 'is the last column'}"
            x["says"] = f"{last} of the table {forms.schedule(f['form'], x['key']).label}. Fill {'them' if len(names) > 1 else 'it'} in the amended rows only."
    return _row(f"{f['form']}|{f['on']}*amend", "line", amend_label(f), go=go("choice", **_where(f), part="amend"), entered=n > 0, choice=choice, title="Select the tables, in which amendments are to be made")


def _yes_no(id_: str, label: str, code: str, value, **more) -> dict:
    return _row(id_, "ask", label, ask={"code": code, "options": lists.options(code), "value": value}, **more)


# ---------------------------------------------------------------- the month

def _quarterly(f: dict) -> str:
    """The rows have the same names under QRMP; that a return is for the quarter is said when one points at it."""
    return f["label"].partition(" - Period: ")[2] and f"For the quarter {f['label'].partition(' - Period: ')[2]}"


def _summary(out: _Rows, f: dict, period: Period, stage: dict | None = None, notes: list[str] | None = None):
    out.append(_section(f, "GSTR-3B", "Summary return", title=_quarterly(f), **({"stage": stage} if stage else {})))
    for i, n in enumerate(notes or []):
        out.note(f"qrmp{i}", n)
    fill = f.get("autofill")
    if fill:
        out.append(_yes_no(f"GSTR3B|{f['on']}*fill", fill["label"], lists.AUTO_FILL, "yes" if fill["on"] else "no", go=go("options", **_where(f), option="autofill"), help=fill["why"], level=1,
                           off=f["lock"]["reason"] if f["lock"] else "" if fill["available"] or fill["on"] else fill["why"]))
    for line in f["schedules"]:
        out.append(_table(f, line, forms.SETOFF if line["key"] == "SET" else "", help=OUT_HELP if line["key"] == "OUT" else ""))


def _sales(out: _Rows, f: dict, period: Period, code: str, label: str, amend=True, items=True, help_="", **more):
    out.append(_section(f, code, label, help=help_, **more))
    if f.get("early"):
        out.note(f"early|{f['form']}", f["early"])
    if amend and f.get("choice"):
        out.append(_amend(f, period))
    if items and f.get("choice"):
        out.append(_choose(f, lists.TABLES_1, period))
    names = {o["value"]: o["label"] for o in lists.options(lists.TABLES_1, period.start, period.end)}
    held = {s["key"]: s for s in f["schedules"]}
    for key in [*(k for k in names if k in held), *(k for k in held if k not in names)]:
        if held[key]["shown"]:
            out.append(_table(f, held[key], names.get(key, "")))


def _tick(f: dict, label: str, code: str = "", help_: str = "") -> dict:
    """GSTR-1A and IFF are there when they are ticked. The box can always be ticked; taking the tick away keeps what was entered."""
    on = bool(f["return"]) and not f.get("hidden")
    full = any(s.get("has_data") for s in f["schedules"])
    return _row(f"{f['form']}*tick", "tick", label, code=code, bold=bool(code), help=help_, go=go("tick", **_where(f)),
                tick={"on": on, "ask": f"There is something entered in {f['name']}. Take the tick away? Everything in it is kept, and it is here again when you tick the box." if on and full else ""})


def _statement(out: _Rows, f: dict):
    recon, title = f.get("reconcile") or {}, []
    fetched = recon.get("action") == "RECONCILE"
    for x in (recon.get("fetched_said"), f"Completed on {timezone.localtime(recon['completed_at']):%d-%m-%Y}: the net credit is in GSTR-3B" if recon.get("completed_at") else "", f"{recon['waiting']} pending from before" if recon.get("waiting") else "", (f.get("ims") or {}).get("out_of_date")):
        if x:
            title.append(x)
    stage = {"label": RECONCILE if fetched else FETCH_2B, "title": ". ".join(x.rstrip(".") for x in title) or "Not downloaded yet", "late": False, "go": go("line", **_where(f), line="P_B2B") if fetched else go("fetch2b", **_where(f))}
    out.append(_section(f, "GSTR-2B", "Purchases", stage=stage, help=" ".join(n for n in f["notes"] if n)))
    for line in f["schedules"]:
        name = PURCHASES[line["key"]]
        out.append(_table(f, line, name, help=B2B_HELP if line["key"] == "P_B2B" else ""))


PURCHASES = {"P_B2B": "B2B -Purchases from registered persons", "P_RC": "B2B RC -Reverse Chargeable Purchases from regd. Persons", "P_NOTES": "Credit / Debit notes - Received from Registered Suppliers"}


def _remarks(s: dict) -> dict:
    n = s.get("remarks") or {}
    return _row("remarks", "line", "Footnotes / Pending issues", bold=True, go=go("remarks"), entered=bool(n.get("footnotes") or n.get("pending")), stage=None, title=f"{n['open']} open" if n.get("open") else "")


def _month(s: dict, period: Period) -> _Rows:
    out, of = _Rows(), {f["form"]: f for f in s["forms"]}
    pay = s.get("payment")
    if not pay:
        out.note("qrmp", QRMP, help=QRMP_HELP, go=go("page", path=f"/gst/{s['registration']['id']}/home?fy={s['fy']}"))
        out.blank()
    if "GSTR3B" in of:
        stage, notes = None, []
        if pay:
            last = Period.containing(QUARTER, period.start).end
            said = f"Paid on {_day(pay['paid_on'])}" if pay["paid_on"] else f"{'Was due' if pay['due_date'] and pay['due_date'] < timezone.localdate() else 'Due'} on {_day(pay['due_date'])}" if pay["due_date"] else ""
            stage = {"label": PMT06, "title": said, "late": bool(pay["due_date"] and not pay["paid_on"] and pay["due_date"] < timezone.localdate()), "go": go("payment")}
            notes = ["Return filing not required. Only payment to be made using PMT-06.", f"Following tables can be filled monthly or cumulatively in '{last:%B}' month."]
        _summary(out, of["GSTR3B"], period, stage, notes)
        out.blank()
    if pay:
        quarter = Period.containing(QUARTER, period.start)
        out.note("enter", f"To enter data of GSTR-1 for quarter '{forms.in_quarter(quarter)}', select '{quarter.end:%B}'", bold=True, go=go("period", on=str(quarter.end), type=MONTH))
        if "IFF" in of:
            f = of["IFF"]
            tick = _tick(f, "Upload invoices under 'Invoice Furnishing Facility (IFF)'", help_=IFF_HELP)
            out.append(tick)
            if tick["tick"]["on"]:
                _sales(out, f, period, "IFF -", "Invoice Furnishing Facility (for GSTR-1)", items=False)
        out.blank()
    elif "GSTR1" in of:
        f = of["GSTR1"]
        _sales(out, f, period, "GSTR-1", "Sales (outwards supplies)", title=_quarterly(f), help_=" ".join(n for n in f["notes"] if n))
        out.blank()
    if "GSTR1A" in of:
        f = of["GSTR1A"]
        tick = _tick(f, f["label"].removeprefix("GSTR-1A "), "GSTR-1A", GSTR1A_HELP)
        out.append(tick)
        if tick["tick"]["on"]:
            _sales(out, f, period, "GSTR-1A", "Details", amend=False)
        out.blank()
    if "GSTR2B" in of:
        _statement(out, of["GSTR2B"])
        out.blank()
    out.append(_remarks(s))
    if (of.get("GSTR2B") or {}).get("ims"):
        out.blank()
        out.note("ims", IMS_NOTE, help=IMS_HELP, go=go("page", path=f"/gst/{s['registration']['id']}/ims?on={period.end}"))
    return out


# ---------------------------------------------------------------- a composition taxpayer

def _quarter(s: dict, period: Period) -> _Rows:
    out, left = _Rows(), s["opt_out"]
    out.append(_row("levy", "section", "Composition levy", bold=True))
    out.append(_yes_no("optout", left["label"], lists.OPT_OUT, "yes" if left["on"] else "no", go=go("optout"), title=f"A regular taxpayer from {_day(left['from'])}" if left["on"] else f"For {left['period']}"))
    out.blank()
    out.append(_row("cmp", "section", "quarterly SA tax statement", code="GST CMP-08", bold=True, help=CMP_HELP))
    for f in s["forms"]:
        for line in f["schedules"]:
            out.append(_table(f, line, f["label"], stage=stage_of(f), now=bool(f.get("selected")), entered=line.get("note") == "Nil statement" and not line["value"] or value_of(line)["entered"]))
    out.blank()
    out.append(_remarks(s))
    return out


def _composition_year(s: dict, period: Period) -> _Rows:
    out = _Rows()
    for f in s["forms"]:
        if f["form"] != "GSTR4":
            continue
        out.append(_section(f, "GSTR-4", "Annual return"))
        if f.get("turnover"):
            t = f["turnover"]
            out.append(_row("turnover", "amount", t["label"], help=t["why"], value=t["value"], go=go("turnover", **_where(f)), off=f["lock"]["reason"] if f["lock"] else ""))
        if f.get("choice"):
            out.append(_choose(f, lists.TABLES_4, period))
        names = {o["value"]: o["label"] for o in lists.options(lists.TABLES_4, period.start, period.end)}
        held = {x["key"]: x for x in f["schedules"]}
        out += [_table(f, held[k], names.get(k, "")) for k in [*(k for k in names if k in held), *(k for k in held if k not in names)] if held[k]["shown"]]
        out.blank()
    out.append(_remarks(s))
    return out


# ---------------------------------------------------------------- the year of a regular taxpayer

RECONCILED = ("TURN", "TAXT", "LIAB", "ITCR", "EXPN")
NINE_C = {"TURN": "Total Turnover", "TAXT": "Taxable Turnover", "LIAB": "Tax liability", "ITCR": "ITC", "EXPN": "Expenditure-wise ITC", "ADDL": "Additional Liability due to non-reconciliation"}


def _year(reg, s: dict, period: Period) -> _Rows:
    out, of, end = _Rows(), {f["form"]: f for f in s["forms"]}, {"on": period.end, "type": YEAR}
    running = bool(s.get("season"))
    if running:
        out.append(_row("yeardata", "section", "Download GSTR-1 & 3B Annual data", go=go("year"), download=True))
        out.blank()
        out.note("season", f"{s['season']}.")
        out.blank()
    else:
        out.append(_row("yeardata", "section", "Download GSTR-1 Annual data", go=go("year"), download=True))
        out.append(_row("yearsummary", "section", "GSTR-1 & 3B Annual Summary", go=go("paper", kind="SUMMARY3B", **end), excel=True))
        out.append(_row("yearcompare", "section", "GSTR-1, 2B & 3B comparison", go=go("page", path=f"/gst/{reg.id}/comparison?on={period.end}"), download=True))
        out.blank()
    nine = of.get("GSTR9")
    if nine and not running:
        out.append(_section(nine, "GSTR-9", "Annual return", help=" ".join(n for n in nine["notes"] if n)))
        if nine.get("choice"):
            out.append(_choose(nine, lists.TABLES_9, period))
        optional = nine.get("optional_items")
        if optional and optional["rows"]:
            out.append(_yes_no("GSTR9*optional", lists.NAMES[lists.OPTIONAL], lists.OPTIONAL, "yes" if optional["on"] else "no", level=1, go=go("options", **_where(nine), option="optional_items"), off=nine["lock"]["reason"] if nine["lock"] else "",
                               help=f"Optional for FY {period.financial_year}: {len(optional['rows'])} row{'s' if len(optional['rows']) != 1 else ''} of the tables, such as {', '.join(optional['rows'][:6])}."))
        names = {o["value"]: o["label"] for o in lists.options(lists.TABLES_9, period.start, period.end)}
        held = {x["key"]: x for x in nine["schedules"]}
        for key in names:
            if key in held and held[key]["shown"]:
                out.append(_table(nine, held[key], names[key], value=None, entered=held[key].get("has_data", False)))
        out.blank()
    certified = of.get("GSTR9C")
    if certified and not running:
        liable = certified.get("liable", True)
        out.append(_row("GSTR9C*tick", "tick", "Liable to furnish GSTR-9C", bold=True, go=go("options", **_where(nine or certified), option="with_9c"), tick={"on": liable, "ask": ""}, help=certified.get("liable_why", ""),
                        off=certified.get("liable_fixed", "")))
        if liable:
            _certified(out, certified, period)
        out.blank()
    for y in s.get("yearly") or []:
        code, _, label = y["label"].partition(" ")
        way = go("import2a", key=y["key"]) if y["key"] == "R2A" else go("year")
        out.append(_row(y["key"], "section", label, code=code, bold=True, form=y["key"], on=period.end, stage={"label": FETCH_2A if y["key"] == "R2A" else FETCH_2B, "title": " ".join(y["missing"]) or "Every month is here", "late": False, "go": way}))
        for r in y["rows"]:
            out.append(_row(f"{y['key']}|{r['part']}", "line", r["label"], level=1, go=go("yearly", key=y["key"], part=r["part"]), entered=bool(r["count"] or r["books"]), columns={"ref": "", "count": r["count"] or None, **{v: r[v] for v in VALUES}}, title=r["note"]))
        out.blank()
    out.append(_remarks(s))
    return out


def _certified(out: _Rows, f: dict, period: Period):
    barred = (f.get("start") or {}).get("why", "")
    out.append(_section(f, "GSTR-9C", "Reconciliation statement", help=" ".join(n for n in f["notes"] if n and n != barred)))
    if barred:
        out.note("9cwaits", barred)
    for q in f.get("questions") or []:
        out.append(_yes_no(f"GSTR9C*{q['code']}", q["label"], q["code"], q["value"], level=1, go=go("question", **_where(f), option=q["code"]), off=barred or (f["lock"]["reason"] if f["lock"] else "")))
    held = {x["key"]: x for x in f["schedules"]} or {x.key: {"key": x.key, "label": annual.said(x.label, period.financial_year), "ref": x.ref, "count": 0, "shown": not x.optional, **dict.fromkeys(VALUES)} for x in annual.schedules("GSTR9C", period.start)}
    out.append(_row("GSTR9C*recon", "line", "Reconciliation:", level=1, help=RECON_HELP))
    for key in RECONCILED:
        if key in held:
            out.append(_table(f, held[key], NINE_C[key], level=2, off=barred, value=None, entered=held[key].get("has_data", False)))
    for key, line in held.items():
        if key not in RECONCILED and line["shown"]:
            out.append(_table(f, line, NINE_C.get(key, ""), off=barred, value=None, entered=held[key].get("has_data", False)))


# ---------------------------------------------------------------- all of it

def rows(reg: GstRegistration, s: dict) -> list[dict]:
    if "on" not in s or s["surface"] == "NONE":
        return []
    period = Period.containing(s["type"], s["on"])
    if s["surface"] == "COMPOSITION":
        return _quarter(s, period)
    if period.type == YEAR:
        return _composition_year(s, period) if any(f["form"] == "GSTR4" for f in s["forms"]) else _year(reg, s, period)
    return _month(s, period)


def picker(s: dict) -> dict | None:
    """The dropdown at the top right, and the link beside it to the screen of the year."""
    nav = s["nav"]
    if not nav:
        return None
    year = next((n for n in nav if n["type"] == YEAR), None)
    quarters = any(n["type"] == QUARTER for n in nav) and all(n["kind"] == COMPOSITION for n in nav)
    of_year = bool(year and year["selected"])
    names = {int(o["value"]): o["label"] for o in lists.options(lists.MONTH)}
    periods = [{"on": n["on"], "type": n["type"], "label": names.get(n["on"].month, n["label"]) if n["type"] == MONTH else n["label"], "selected": n["selected"]} for n in nav if n["type"] != YEAR]
    forms_ = {f["form"] for f in s["forms"]}
    nine_c = any(f["form"] == "GSTR9C" and f.get("liable") for f in s["forms"]) or s.get("nine_c", False)
    return {"title": "GST CMP-08 - Select quarter" if quarters else "GSTR 1/3B - Select month", "periods": periods, "year": {"on": year["on"], "type": YEAR, "selected": of_year, "label": "4" if quarters or "GSTR4" in forms_ else "9/9C" if nine_c else "9",
                                                                                                                        "title": f"Annual return of FY {s['fy']}"} if year else None, "of_year": of_year}


