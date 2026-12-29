"""
The menus of a GSTIN and a period: the menu bar (File, View, Tools, Forms, Reports, Online, Help), the lists under the Excel and
the download icon of each return, and the list under the icon for the books.

What is behind an entry is elsewhere (the steps of a return, a paper, a task, a page). Here is only which entries there are, in
which order, where each leads, and why one cannot be used now. The facts are those of the return screen, so the two never disagree.

  entry(...)    {key, label, lead, go, enabled, why, hint, badge, sub, checked}. lead: the words a label that begins with "- "
                carries on with ("Download data" for "- MS Word"); they are read out, not shown
  LINE          a thin line between groups
  portal(...)   something that is done on the portal. It opens a window that says how, with a link that opens the page in a new
                tab. No password, captcha or code goes through here, and nothing is said to be done that was not
"""
from __future__ import annotations

import datetime as dt
from collections import Counter

from apps.core.exceptions import BusinessRuleError

from . import forms, home, lifecycle, lists, preferences, reconcile, screens, tasks
from .intake import fetching
from .models import COMPOSITION, FORM_NAMES, QRMP, REGULAR, GstRegistration, GstTask
from .periods import MONTH, QUARTER, YEAR, Period
from .reading import reading

STARTED = ("", lifecycle.DATA_ENTERED, lifecycle.VALIDATED)  # states before anything went to the portal
OF_QUARTER = "It is the return of the whole quarter: it is uploaded and filed in the last month."
NOT_TICKED = "Tick it on the screen first."
NOT_YET = "Not available yet"
LINE = {"line": True}
NO_GSP = "CA Mitra is not connected to the portal: that needs an agreement with a GST Suvidha Provider (GSP). Until then you do it on the portal yourself, and CA Mitra works with the file you download there."
# pages of the portals that open without being signed in; the others are reached from the first one
LOGIN, SITE = "https://services.gst.gov.in/services/login", "https://www.gst.gov.in/"
PAGES = {
    "login": LOGIN, "register": "https://reg.gst.gov.in/registration/", "taxpayer": "https://services.gst.gov.in/services/searchtp", "by_pan": "https://services.gst.gov.in/services/searchtpbypan",
    "hsn": "https://services.gst.gov.in/services/searchhsnsac", "arn": "https://services.gst.gov.in/services/arnstatus", "password": "https://services.gst.gov.in/services/forgotpassword",
    "username": "https://services.gst.gov.in/services/forgotusername", "refunds": "https://services.gst.gov.in/services/quicklinks/refunds", "ledgers": "https://services.gst.gov.in/services/quicklinks/ledgers",
    "registrations": "https://services.gst.gov.in/services/quicklinks/registration", "services": "https://services.gst.gov.in/services/quicklinks/userservices", "challan": "https://payment.gst.gov.in/payment/",
    "paid": "https://payment.gst.gov.in/payment/trackpayment", "irp": "https://einvoice1.gst.gov.in/", "invoices": "https://einvoice.gst.gov.in/einvoice/dashboard", "eway": "https://ewaybillgst.gov.in/",
    "help": "https://www.gst.gov.in/help/helpmodules/",
}


def _of_period(s: dict) -> list[dict]:
    """The screen of a composition taxpayer shows all four quarters; the instructions are for the one that is chosen."""
    return [f for f in s["forms"] if f["form"] != "CMP08" or f.get("selected")]


def entry(key: str, label: str, to: str = "", hint: str = "", why: str = "", badge: str = "", lead: str = "", sub: list | None = None, checked: bool | None = None, **where) -> dict:
    """why: it cannot be used, and this is the reason."""
    return {"key": key, "label": label, "lead": lead, "go": {"to": to, **where} if to else None, "hint": hint, "enabled": not why, "why": why, "badge": badge, "sub": sub, "checked": checked}


def group(key: str, label: str, sub: list, **more) -> dict:
    return entry(key, label, sub=sub, **more)


def window(key: str, label: str, title: str, text: list[str], url: str = "", also: tuple[str, dict] | None = None, why: str = "", lead: str = "", **more) -> dict:
    """An entry that explains something first. also: (what the second button says, where it leads)."""
    out = entry(key, label, "window", why=why, lead=lead, **more)
    out["go"]["window"] = {"title": title, "text": [t for t in text if t], "url": url, "also": {"label": also[0], "go": also[1]} if also else None}
    return out


def portal(key: str, label: str, path: str, text: str = "", page: str = "login", also=None, gsp=True, **more) -> dict:
    """path: how one gets there after signing in."""
    return window(key, label, label.lstrip("- "), [text, f"On the portal: {path}." if path else "", NO_GSP if gsp else ""], PAGES[page], also, **more)


def site(key: str, label: str, page: str) -> dict:
    """A page anybody can open. It says nothing about the client, and nothing is sent along."""
    return entry(key, label, "site", url=PAGES[page])


def go(to: str, **where) -> dict:
    return {"to": to, **where}


def of(reg: GstRegistration, day: dt.date, type_: str = "", user=None) -> dict:
    with reading():
        return _of(reg, day, type_, user)


def _of(reg, day, type_, user) -> dict:
    s = screens._screen(reg, day, type_)
    if "on" not in s:
        raise BusinessRuleError(s.get("message") or "There are no returns for that day.")
    return made(reg, s, user)


def made(reg: GstRegistration, s: dict, user=None) -> dict:
    """The menus of a screen that is worked out already."""
    x = _Facts(reg, s, user)
    trees = {f"{f['form']}|{f['on']}": (_tree(x, f), _excel(x, f), _download(x, f)) for f in s["forms"]}
    for y in s.get("yearly") or []:
        trees[f"{y['key']}|{x.period.end}"] = [], *_year_icons(y["key"])
    bar = [group("file", "File", _file(x)), group("view", "View", _view(user)), group("tools", "Tools", _tools(x)),
           group("forms", "Forms", _composition(x, trees) if x.composition else _annual(x, trees) if x.period.type == YEAR else _monthly(x, trees), badge=f"{s['tasks']['open']}" if s["tasks"]["open"] else ""),
           group("reports", "Reports", _reports(x)), group("online", "Online", _online(x)), group("help", "Help", _help(x))]
    return {"period": x.period.label, "on": x.period.end, "type": x.period.type, "gstin": reg.gstin, "bar": bar, "excel": {k: t[1] for k, t in trees.items() if t[1]}, "download": {k: t[2] for k, t in trees.items() if t[2]}, "books": _books(x)}


class _Facts:
    def __init__(self, reg, s, user=None):
        self.can_undo = bool(getattr(user, "can_approve", False))
        self.reg, self.s = reg, s
        self.period = Period.containing(s["type"], s["on"])
        self.year = Period.containing(YEAR, self.period.start)
        last = min(self.period.end, reg.valid_to or self.period.end)
        span, scheme = reg.type_on(last), reg.scheme_on(last)
        self.kind = span.tax_payer_type if span else ""
        self.regular, self.composition = self.kind == REGULAR, self.kind == COMPOSITION
        self.quarterly = scheme is not None and scheme.scheme == QRMP
        self.forms = {f["form"]: f for f in s["forms"]}
        self.open = Counter(reg.tasks.filter(status=GstTask.OPEN).values_list("kind", flat=True))
        self.end = {"on": self.year.end, "type": YEAR}

    def task(self, kind: str, label: str) -> dict:
        n = self.open[kind]
        return entry(kind, label, "tasks", tasks.KINDS[kind].about, badge=f"{n} open" if n else "", kind=kind)

    def page(self, path: str) -> dict:
        return {"path": f"/gst/{self.reg.id}/{path}"}


# ---------------------------------------------------------------- one return

def _where(f: dict) -> dict:
    return {"form": f["form"], "on": f["on"]}


def _steps(f: dict) -> tuple:
    """(may the numbered steps be used, may the uploads be looked at, was it filed). All of them open the window with the steps,
    which knows what is next and what is barred."""
    way = f.get("filing") or {}
    shut = f.get("season") or ("" if any(a["code"] == "step" for a in f["actions"]) or way else (f.get("start") or {}).get("why") or (NOT_TICKED if f["form"] in ("GSTR1A", "IFF") else OF_QUARTER))
    sent = way.get("state", "") not in STARTED
    return shut, shut or ("" if sent else "Nothing was uploaded yet."), "It is filed: what is wrong is amended in a later return." if f["filed_on"] else ""


def _paper(f, key: str, label: str, kind: str = "", lead: str = "", why: str = "", **more) -> dict:
    return entry(key, label, "paper", "To read, print or save as PDF, Word and Excel", why or ("" if f["return"] else "Nothing is entered yet."), lead=lead, kind=kind or f["form"], on=f["on"], **more)


def _file_of(f, key: str, label: str, as_: str, lead: str = "", why: str = "") -> dict:
    return entry(key, label, "file", why=why or ("" if f["return"] else "Nothing is entered yet."), lead=lead, kind=f["form"], on=f["on"], **{"as": as_})


def _offer(f, kind: str, origin: str) -> bool:
    return any((o["kind"], o["origin"]) == (kind, origin) for o in f["imports"])


def _software(f, key="software", label="- Import to software", lead="Download data", kind="", why="") -> dict:
    offer = next((o for o in f["imports"] if o["origin"] == "PORTAL" and (not kind or o["kind"] == kind)), None)
    return entry(key, label, "import", "What the portal holds is shown first, line by line", why or ("" if offer else "It is filed." if f["filed_on"] else (f.get("start") or {}).get("why") or NOT_YET), lead=lead, kind=offer["kind"] if offer else kind, origin="PORTAL", **_where(f))


def _sales(x, f) -> list[dict]:
    shut, nothing, filed = _steps(f)
    where = _where(f)
    return [entry("upload", "1. e-Return Upload", "steps", ((f.get("filing") or {}).get("next") or {}).get("hint", ""), shut, **where), entry("file", "2. File", "steps", "After it the return cannot be changed", shut, **where), LINE,
            _paper(f, "paper", "Paper Return - All data"), _paper(f, "unsent", "Paper Return - data to be uploaded", f"{f['form']}_UNSENT"),
            _paper(f, "summary", "Summary - as per software", f"{f['form']}_SUMMARY"),
            portal("summary_site", "- as per GST site (PDF)", f"Services > Returns > Returns Dashboard > {f['name']} > Generate summary > Download (PDF)", "The summary as the portal has it, to compare with the one here.", lead="Summary", also=("Summary as per software", go("paper", kind=f"{f['form']}_SUMMARY", on=f["on"])) if f["return"] else None),
            entry("annual_summary", "Annual Summary", "paper", kind="YEAR1", **x.end), LINE,
            _file_of(f, "word", "Download data - MS Word", "docx"), _software(f, why=filed),
            entry("status", "Check e-return upload Status", "steps", "Every upload with the portal's answer and its error report", nothing, **where),
            entry("reset", "Delete all data - online", "reset", "Reset on the portal. What it holds is fetched and kept first, e-invoices too, and you are asked twice.", filed or nothing, **where) if f["form"] in lifecycle.RESETS
            else entry("reset", "Delete all data - online", why=NOT_YET),
            portal("edit", "Edit Saved return - Online", f"Services > Returns > Returns Dashboard > {f['name']} > Prepare online", "What is changed there is not here. Fetch it afterwards, so that both are the same.", why=filed,
                   also=("Fetch what the portal holds", go("import", origin="PORTAL", **where)) if any(o["origin"] == "PORTAL" for o in f["imports"]) else None)]


def _summary(x, f) -> list[dict]:
    if x.s.get("payment"):
        return [entry("pmt06", "PMT-06 (Monthly payment)", "payment")]
    shut, nothing, filed = _steps(f)
    where, way = _where(f), fetching.why_not(x.reg, "GSTR3B")
    return [entry("data", "1. Download data as per GSTR-1,2B (PDF)", "paper", "What comes from GSTR-1 and GSTR-2B, before anything is typed over", kind="DATA", on=f["on"]),
            entry("upload", "2. e-Return Upload", "steps", ((f.get("filing") or {}).get("next") or {}).get("hint", ""), shut, **where),
            entry("setoff", "3. e-Payment / Set-off Liability", "steps", "Challan, then the set-off. After the set-off the return cannot be changed.", shut, **where),
            entry("breakup", "4. Tax Liability breakup (optional)", "paper", "The tax by the month the sales belong to, to compare with the portal", badge=tasks.CA, kind="BREAKUP", on=f["on"]),
            entry("file", "5. File", "steps", "After it the return cannot be changed", shut, **where), LINE,
            _paper(f, "paper", "Paper return"), _file_of(f, "word", "Download data - MS word", "docx"),
            entry("software", "- Import to software", "fetch", "What the portal has saved for this GSTR-3B is shown beside the figures here", filed, lead="Download data", **where) if not way or filed
            else portal("software", "- Import to software", "Services > Returns > Returns Dashboard > GSTR-3B", "The figures the portal has saved can be read only through a connection: it offers no file of them. Type what is different.", lead="Download data"),
            entry("status", "Check e-return upload Status", "steps", "Every upload with the portal's answer and its error report", nothing, **where),
            portal("edit", "Edit Saved return - Online", "Services > Returns > Returns Dashboard > GSTR-3B > Prepare online", "What is changed there has to be typed here as well.", why=filed),
            portal("pdf", "Download data - PDF", "Services > Returns > Returns Dashboard > GSTR-3B > Download filed GSTR-3B (or System Generated GSTR-3B)", "The return as the portal has it. A filed one is kept with the steps of the return: attach the file there.", also=("The steps of the return", go("steps", **where)) if not shut else None),
            entry("annual_summary", "Annual Summary", "paper", kind="SUMMARY3B", **x.end)]


def _statement(x, f) -> list[dict]:
    on = f["on"]
    before = Period.containing(x.period.type, x.period.start - dt.timedelta(days=1))
    waits = (f.get("reconcile") or {}).get("waiting", 0)
    return [portal("excel2a", "Download GSTR-2A data - Excel", "Services > Returns > Returns Dashboard > GSTR-2A > Download > Generate Excel file", "GSTR-2A as an Excel file to look at. For comparing, take the JSON file of the same page.", also=("Import GSTR-2A (JSON)", go("import2a"))),
            portal("excel2b", "GSTR-2B data download - Excel", "Services > Returns > Returns Dashboard > Auto-drafted ITC statement GSTR-2B > Download > Generate Excel file", "GSTR-2B as an Excel file to look at. For comparing, take the JSON file of the same page.",
                   also=("Import GSTR-2B (JSON)", go("import", form="GSTR2B", on=on, origin="PORTAL"))),
            _software(f, "fetch2b", lead="GSTR-2B data download"),
            entry("pending", "Import pending rows from prev. month", "page", f"Purchases whose credit was left pending in {before.label} or earlier come into this period", badge=f"{waits} pending" if waits else "", **x.page(f"reconcile?on={on}&only=P_B2B&pending=1")),
            entry("only2a", "Invoices only in GSTR-2A (not in 2B)", "page", "What suppliers declared so late that no GSTR-2B had it", **x.page(f"only-in-2a?on={on}")),
            _how(x)]


def _how(x) -> dict:
    return window("how", "How to Reconcile?", "How to Reconcile?", ["1. Bring in the purchases: from the accounts, or typed into the table.", "2. Download GSTR-2B.",
                  *(f"{i}. {name}: {said.partition(': ')[2]}" for i, (_, name, said) in enumerate(reconcile.STEPS, 3)), "7. Look at 'ITC Available': the credit there goes into GSTR-3B.", "A row marked Pending comes again next month by itself."],
                  also=("Open the purchases", go("page", **x.page(f"reconcile?on={x.period.end}&only=P_B2B"))))


def _nine(x, f) -> list[dict]:
    shut, nothing, filed = _steps(f)
    where = _where(f)
    return [_software(f, "software", "1. Download data - Import to software", "", "GSTR9_JSON", why=f.get("season", "") or filed), entry("upload", "2. e-Return Upload", "steps", why=shut, **where), entry("file", "3. File", "steps", "After it the return cannot be changed", shut, **where), LINE,
            _paper(f, "paper", "Paper return"), entry("status", "Check e-return upload Status", "steps", "Every upload with the portal's answer and its error report", nothing, **where), LINE,
            entry("year1", "Download Annual data - GSTR-1", "paper", kind="YEAR1", **x.end), entry("year2a", "- GSTR-2A", "paper", lead="Download Annual data", kind="YEAR2A", **x.end), entry("year2b", "- GSTR-2B", "paper", lead="Download Annual data", kind="YEAR2B", **x.end),
            entry("year3b", "- GSTR-3B", "paper", lead="Download Annual data", kind="SUMMARY3B", **x.end), entry("8a", "- Available ITC as per GSTN (8A data) - Excel", "paper", lead="Download Annual data", kind="TABLE8A", **x.end),
            group("reports13", "GSTR-1/3B Annual reports", [entry("report1", "GSTR-1", "paper", kind="YEAR1", **x.end), entry("report3b", "GSTR-3B", "paper", kind="SUMMARY3B", **x.end), entry("yeardata", "Which months are here", "year", **x.end)]),
            group("site13", "Download GSTR-1/3B Summary (website)", [portal("site1", "GSTR-1", "Services > Returns > Annual Return > GSTR-9 > Download GSTR-1/IFF summary (PDF)", also=("The same from the returns here", go("paper", kind="YEAR1", **x.end))),
                                                                   portal("site3b", "GSTR-3B", "Services > Returns > Annual Return > GSTR-9 > Download GSTR-3B summary (PDF)", also=("The same from the returns here", go("paper", kind="SUMMARY3B", **x.end)))]),
            _paper(f, "pdf", "Download GSTR-9 - PDF"), _file_of(f, "xlsx", "- Excel", "xlsx", "Download GSTR-9"), LINE,
            portal("edit", "Edit Data - Online", "Services > Returns > Annual Return > GSTR-9 > Prepare online", "What is changed there is not here. Fetch it afterwards, so that both are the same.", why=filed or f.get("season", ""))]


def _certified(x, f) -> list[dict]:
    why = "" if f["return"] else (f.get("start") or {}).get("why") or "Tick 'Liable to furnish GSTR-9C' and open one of its tables first."
    shut, nothing, _ = _steps(f)
    where = _where(f)
    return [entry("from9", "1. Download GSTR-9 data to 9C - Import to software", "line", "The figures of the filed GSTR-9 are in the rows 'as per GSTR-9' by themselves", why, line="TURN", **where),
            entry("from9pdf", "- PDF", "paper", lead="Download GSTR-9 data to 9C", kind="GSTR9", **x.end), entry("upload", "2. e-Return upload", "steps", why=why or shut, **where), entry("file", "3. File", "steps", "After it the return cannot be changed", why or shut, **where), LINE,
            portal("software", "Download GSTR-9C data - Import to software", "Services > Returns > Annual Return > GSTR-9C", "The portal gives GSTR-9C only as a PDF. There is no file of it that can be read in: compare it with the paper return.", why=why, also=("Paper return", go("paper", kind="GSTR9C", on=f["on"]))),
            _paper(f, "pdf", "- PDF", lead="Download GSTR-9C data", why=why), LINE,
            _paper(f, "paper", "Paper return", why=why), entry("status", "Check e-return upload Status", "steps", "Every upload with the portal's answer and its error report", why or nothing, **where)]


def _quarter(x, f) -> list[dict]:
    off = next((a["why"] for a in f["actions"] if a["code"] == "file" and not a["enabled"]), "") or ("It is filed already." if f["filed_on"] else "")
    return [portal("prepare", "1. Prepare online", "Services > Returns > Returns Dashboard > GST CMP-08 > Prepare online", "CMP-08 is typed in on the portal. The figures are in the paper return.", also=("Figures for the portal", go("paper", kind="CMP08", on=f["on"])) if f["return"] else ("Enter the quarter", go("line", line="CMP", **_where(f)))),
            portal("pay", "2. e-Payment", "Services > Payments > Create challan", "The tax of a composition taxpayer is paid in cash. Enter the challan here afterwards.", "challan", also=("Challans", go("challans"))),
            window("file", "3. File", "File CMP-08", ["File it on the portal with DSC or EVC. Then enter the date and the acknowledgement number here.", NO_GSP], LOGIN, ("Enter that it is filed", go("filed", **_where(f))), why=off), LINE,
            _paper(f, "paper", "Paper return"), portal("pdf", "Download data - PDF", "Services > Returns > Returns Dashboard > GST CMP-08 > Download filed CMP-08"),
            portal("excel4a", "Download GSTR-4A data - Excel", "Services > Returns > Returns Dashboard > GSTR-4A > Download", "What suppliers declared for the quarter. It is read in with GSTR-4, for the four quarters together.", also=("To GSTR-4", go("period", **x.end))),
            portal("edit", "Edit Saved return - Online", "Services > Returns > Returns Dashboard > GST CMP-08 > Prepare online", "What is changed there has to be typed here as well.", why="It is filed." if f["filed_on"] else "")]


def _four(x, f) -> list[dict]:
    off = next((a["why"] for a in f["actions"] if a["code"] == "file" and not a["enabled"]), "") or ("It is filed already." if f["filed_on"] else "")
    return [_software(f, "software", "1. Download GSTR-4A data", "", "GSTR4A_EXCEL"),
            portal("upload", "2. e-Return Upload", "Services > Returns > Annual Return > GSTR-4 > Prepare offline > Upload", "The JSON file for GSTR-4 is made by the offline utility of the portal. The figures for it are in the paper return.", also=("Paper return", go("paper", kind="GSTR4", on=f["on"])) if f["return"] else None),
            portal("pay", "3. e-Payment", "Services > Payments > Create challan", "Enter the challan here afterwards.", "challan", also=("Challans", go("challans"))),
            window("file", "4. File", "File GSTR-4", ["File it on the portal with DSC or EVC. Then enter the date and the acknowledgement number here.", NO_GSP], LOGIN, ("Enter that it is filed", go("filed", **_where(f))), why=off), LINE,
            _paper(f, "paper", "Paper return"), portal("pdf", "Download GSTR-4 data - PDF", "Services > Returns > Annual Return > GSTR-4 > Download filed GSTR-4"), _file_of(f, "xlsx", "- Excel", "xlsx", "Download GSTR-4 data"), LINE,
            portal("status", "Check e-Return upload Status", "Services > Returns > Annual Return > GSTR-4 > Prepare offline > Upload history"), portal("edit", "Edit data online", "Services > Returns > Annual Return > GSTR-4 > Prepare online", "What is changed there has to be typed here as well.", why="It is filed." if f["filed_on"] else "")]


TREES = {"GSTR3B": _summary, "GSTR2B": _statement, "GSTR9": _nine, "GSTR9C": _certified, "CMP08": _quarter, "GSTR4": _four}


def _tree(x, f) -> list[dict]:
    return TREES.get(f["form"], _sales)(x, f)


# ---------------------------------------------------------------- the menu Forms

COMPARE = "GSTR-1, 2B & 3B comparison"


def _end(x) -> list[dict]:
    remarks_ = x.s.get("remarks") or {}
    cleared = remarks_.get("pending", 0) - remarks_.get("open", 0)
    return [LINE, entry("cleared", "Show Deleted Warnings", "remarks", "Pending issues that were cleared, with who cleared them and when", "" if cleared else "Nothing was cleared in this period.", badge=str(cleared or "")),
            entry("guide", "GSTR Instructions", "guide", "Due dates, what cannot be undone, and what belongs into each table")]


def _months(x) -> dict:
    names = {int(o["value"]): o["label"] for o in lists.options(lists.MONTH)}
    return group("month", "Select Month", [entry(f"month{n['on'].month}", names.get(n["on"].month, n["label"]) if n["type"] == MONTH else n["label"], "period", checked=n["selected"], on=n["on"], type=n["type"]) for n in x.s["nav"] if n["type"] != YEAR])


def _monthly(x, trees) -> list[dict]:
    first, own = [], "IFF" if x.s.get("payment") else "GSTR1"
    for form, label in ((own, "IFF (for GSTR-1)" if own == "IFF" else "GSTR-1"), ("GSTR1A", "GSTR-1A")):
        f = x.forms.get(form)
        if f:
            first.append(group(form, label, trees[f"{form}|{f['on']}"][0]))
    if "GSTR2B" in x.forms:
        first.append(group("GSTR2B", "GSTR 2A/2B", trees[f"GSTR2B|{x.forms['GSTR2B']['on']}"][0]))
    three = x.forms.get("GSTR3B")
    if three:
        first.append(group("GSTR3B", "GSTR-3B", trees[f"GSTR3B|{three['on']}"][0]))
    if (x.forms.get("GSTR2B") or {}).get("ims"):
        first.append(group("ims", "Invoice Management System (IMS) - Online", [entry("ims_in", "Inward supplies", "page", **x.page(f"ims?on={x.period.end}")), entry("ims_out", "Outward supplies", "page", **x.page(f"ims?on={x.period.end}&side=OUT"))]))
    opening = "It is filed." if three and three["filed_on"] else "" if three and any(l["key"] == "ITC" for l in three["schedules"]) else "This period has no table of credit."
    return [*first, entry("compare", COMPARE, "page", "What the department compares by itself, before anything is filed", **x.page(f"comparison?on={x.period.end}")),
            x.task(GstTask.TDS_TCS, "TDS & TCS credit (file online)"), x.task(GstTask.ITC04, "ITC-04 (file online)"), x.task(GstTask.GSTR10, "GSTR-10 (file online)"),
            entry("opening", "Update 'ITC reversal opening balance'", "line", "ITC reversed and not reclaimed yet, as the ledger of the portal shows it before this return", opening, line="ITC", form="GSTR3B", on=three["on"] if three else x.period.end), LINE,
            _months(x), portal("quarterly", "Opt Quarterly return in GST website (QRMP)", "Services > Returns > Opt-in for Quarterly Return", "It is opted for on the portal, for whole quarters. Tick 'Quarterly Return & Monthly Payment' on the home page as well.", gsp=False, also=("Home page", go("page", **x.page(f"home?fy={x.year.financial_year}")))),
            x.task(GstTask.DRC01B, "DRC-01B: Respond to Liability mismatch"), x.task(GstTask.DRC01C, "DRC-01C: Respond to ITC mismatch"), entry("DRC03", "DRC -03", "challans", "Voluntary payment, or what a comparison or an audit has shown"), *_end(x)]


def _annual(x, trees) -> list[dict]:
    out = [group(form, FORM_NAMES[form], trees[f"{form}|{x.forms[form]['on']}"][0]) for form in ("GSTR9", "GSTR9C") if form in x.forms]
    return [*out, entry("compare", COMPARE, "page", "What the department compares by itself", **x.page(f"comparison?on={x.period.end}")), x.task(GstTask.ITC01, "ITC-01 (file online)"), x.task(GstTask.ITC04, "ITC-04 (file online)"),
            entry("only2a", "Invoices only in GSTR-2A (not in 2B)", "page", "What suppliers declared so late that no GSTR-2B had it", **x.page(f"only-in-2a?on={x.period.end}")), _months(x),
            entry("DRC03", "DRC -03", "challans", "Voluntary payment, or what a comparison or an audit has shown"), *_end(x)]


def _composition(x, trees) -> list[dict]:
    out = []
    for f in x.s["forms"]:
        tree = trees[f"{f['form']}|{f['on']}"][0]
        out.append(group(f"CMP08|{f['on']}", f"GST CMP-08 - Quarter {Period.containing(QUARTER, f['on']).quarter}", tree) if f["form"] == "CMP08" else group(f["form"], FORM_NAMES[f["form"]], tree))
    return [*out, x.task(GstTask.ITC04, "ITC-04 (file online)"), LINE, entry("DRC03", "DRC -03", "challans", "Voluntary payment, or what an audit has shown"), *_end(x)]


# ---------------------------------------------------------------- under the icons

def _excel(x, f) -> list[dict]:
    """Export format with or without the data, and back."""
    form, where, locked = f["form"], _where(f), f["lock"]["reason"] if f["lock"] else ""
    if form == "GSTR2B":
        books = go("import", form="BOOKS", on=f["on"], kind="GST_EXCEL", origin="FILE", overwrite=True)
        return _both(go("excel", form="BOOKS", on=f["on"], data=True), go("excel", form="BOOKS", on=f["on"], data=False), books, "")
    barred = f.get("season") or (f.get("start") or {}).get("why", "") if form in ("GSTR9", "GSTR9C") else ""
    if form in ("GSTR3B", "GSTR9", "GSTR9C", "CMP08"):
        return _both(go("workbook", data=True, **where), go("workbook", data=False, **where), go("pasteback", **where), locked, barred)
    if f.get("excel"):
        return _both(go("excel", data=True, **where), go("excel", data=False, **where), go("import", kind="GST_EXCEL", origin="FILE", overwrite=True, **where), locked)
    return []


def _both(full, empty, back, locked: str, barred: str = "") -> list[dict]:
    def one(key, label, target, why, **more):
        out = entry(key, label, why=why, **more)
        out["go"] = target
        return out
    return [group("format", "Export format", [one("with", "with data", full, barred), one("without", "Without data", empty, barred)]), one("paste", "Paste from Excel - Overwrite", back, barred or locked, hint="You see every line before it goes in")]


def _download(x, f) -> list[dict]:
    """One entry of its own: the icon starts it, without a list."""
    form = f["form"]
    if form in lifecycle.SALES:
        filed = _steps(f)[2]
        return [_file_of(f, "word", "Download data - MS Word", "docx"), _software(f, why=filed),
                entry("json", "Import JSON file", "import", "A file prepared in another program or kept by the firm", filed or ("" if _offer(f, "GSTR1_JSON", "FILE") else NOT_YET), kind="GSTR1_JSON", origin="FILE", **_where(f))]
    if form == "GSTR2B":
        return [entry("fetch2b", "Download GSTR-2B", "import", form="GSTR2B", on=f["on"], origin="PORTAL")]
    if form == "GSTR3B":
        return [] if x.s.get("payment") else [e for e in _summary(x, f) if e.get("key") in ("word", "software")]
    if form == "GSTR9C":
        return [{**e, "label": label, "lead": lead} for e, label, lead in zip((e for e in _certified(x, f) if e.get("key") in ("from9", "software")), ("Download & import - GSTR-9 data to 9C", "- GSTR-9C"), ("", "Download & import"), strict=True)]
    if form == "GSTR9":
        return [e for e in _nine(x, f) if e.get("key") == "software"]
    if form == "GSTR4":
        return [e for e in _four(x, f) if e.get("key") == "software"]
    return []


IN_MONTHS = "Purchases are entered in the return of their month, not in that of the year."


def _year_icons(key: str) -> tuple[list[dict], list[dict]]:
    """Beside the check of the year against GSTR-2A or GSTR-2B: its rows as a workbook, and the statement from the portal."""
    full, load = entry("with", "with data"), entry("fetch", f"Download {'GSTR-2A' if key == 'R2A' else 'GSTR-2B'}")
    full["go"], load["go"] = go("yearexcel", key=key), go("import2a", key=key) if key == "R2A" else go("year")
    return [group("format", "Export format", [full, entry("without", "Without data", why=IN_MONTHS)]), entry("paste", "Paste from Excel - Overwrite", why=IN_MONTHS)], [load]


TALLY = {"sales": ("TALLY_SALES", "Sales Register", "Display More Reports > Account Books > Sales Register"), "purchases": ("TALLY_PURCHASES", "Purchase Register", "Display More Reports > Account Books > Purchase Register")}


def _books(x) -> list[dict]:
    sale = next((x.forms[k] for k in ("GSTR1", "IFF") if k in x.forms), None)
    if sale is None or x.period.type == YEAR:
        return []
    filed = _steps(sale)[2]
    buy = {"form": "BOOKS", "on": x.forms["GSTR2B"]["on"]} if "GSTR2B" in x.forms else None
    shown = {"sales": _where(sale), "purchases": buy or {}}

    def two(which: str, off: str) -> list[dict]:
        kind, name, way = TALLY[which]
        steps = [f"In Tally: {way}.", f"Press F2 and set the period: {x.period.start:%d-%m-%Y} to {x.period.end:%d-%m-%Y}.", "Press F8 (Columnar) and set 'Show Party's GSTIN/UIN' to Yes. Without it nobody can tell which sale is to a registered customer.",
                 "Press Alt+E (Export), choose Excel, and save the file.", "Then take step 2. Which ledger is what, you say once; it is kept for the client."]
        return [window(f"{which}1", "Step 1 - Get data from Tally", f"{name} from Tally", steps, also=("Step 2 - Import to software", go("import", kind=kind, origin="FILE", overwrite=True, **shown[which])) if not off else None),
                entry(f"{which}2", "Step 2 - Import to software - Overwrite", "import", "You see every line first. What is there already is replaced.", off, kind=kind, origin="FILE", overwrite=True, **shown[which])]
    return [group("sales", "Sales", [entry("sales_json", "Import JSON", "import", "GSTR-1 from Tally's own GST module", filed or ("" if _offer(sale, "GSTR1_TALLY", "FILE") else NOT_YET), kind="GSTR1_TALLY", origin="FILE", **_where(sale)), group("sales_excel", "Import Excel", two("sales", filed))]),
            group("purchases", "Purchases", two("purchases", "" if buy else "There is no GSTR-2B for this period.")),
            window("books_help", "Help", "Bringing in the books", ["Sales and purchases come from the registers of the accounting program, so nothing is typed twice.", "Every line is shown before it goes into a return, with the table it goes to.",
                                                                 "The import is for the period on the screen. A bill of another period is reported, not taken in.", "Importing again replaces what the first import brought. What is not in the new file is named, and you decide."])]


# ---------------------------------------------------------------- the other menus. Nobody has seen theirs: they hold what there is here

def _file(x) -> list[dict]:
    returns = [f for f in x.s["forms"] if f["return"]]
    return [entry("new", "New GSTIN", "page", path="/gst?add=1"), entry("open", "Open another client", "page", path="/gst"), entry("client", "Record of this client", "page", path=f"/clients/{x.s['registration']['client']}"), LINE,
            entry("save", "Save", "save", "Everything is saved as it is typed"), group("papers", "Paper return", [_paper(f, f"paper{f['form']}{f['on']}", f"{f['name']}, {f['period']}") for f in returns if f["form"] != "GSTR2B"]) if returns else entry("papers", "Paper return", why="Nothing is entered yet."), LINE,
            entry("home", "Home page", "page", **x.page(f"home?fy={x.year.financial_year}")), entry("close", "Close", "page", path="/gst")]


def _view(user) -> list[dict]:
    shown = preferences.view(user)
    return [entry(key, label, "view", checked=shown[key], show=key) for key, label in (("view_tax_columns", "Show tax columns"), ("view_goods", "Show Goods / Service columns"), ("view_warnings", "Warnings panel"))]


def _tools(x) -> list[dict]:
    client = x.s["registration"]["client"]
    returns = [f for f in x.s["forms"] if f["return"]]
    moves = next(((f, a) for f in x.s["forms"] for a in f["actions"] if a["code"] == "move"), None)
    out = [entry("settings", "Settings", "settings"), LINE, *(entry(kind, label, "page", path=f"/gst/masters/{client}?kind={kind}") for kind, label, _ in home.LISTS), entry("details", "Other info", "details", "GSTIN, type of taxpayer, e-invoicing, user name on the portal"), LINE,
           entry("challans", "Challans", "challans"), entry("imports", "Imports", "imports", badge=str(len(x.s["waiting_imports"])) if x.s["waiting_imports"] else ""), entry("tasks", "Forms filled in on the portal", "page", path="/gst/tasks")]
    if moves:
        out.append(entry("move", moves[1]["label"], "move", why="" if moves[1]["enabled"] else moves[1]["why"], **_where(moves[0])))
    nine = x.forms.get("GSTR9")
    if nine and nine["return"]:
        out += [entry("eco", s["label"], "line", line=s["key"], **_where(nine)) for s in nine["schedules"] if s["key"] == "ECO" and not s["shown"]]
    out += [entry(f"columns{f['form']}", f"Columns of {f['name']}, {f['period']}", "columns", "Whether IGST, Cess and Reverse Charge are shown in this return", **_where(f)) for f in returns if f["form"] != "GSTR2B"]
    out += [entry(f"unfile{f['form']}", f"{f['name']}, {f['period']}: not filed after all", "unfile", why="" if x.can_undo else "Only a reviewer or partner does this", **_where(f)) for f in returns if f["filed_on"]]
    out += [entry(f"away{f['form']}", f"Take {f['name']}, {f['period']} away", "away", "There is nothing in it", **_where(f)) for f in returns if f.get("removable") and f["form"] not in ("GSTR1A", "IFF")]
    return out


def _reports(x) -> list[dict]:
    if x.composition:
        return [entry("papers", "GST CMP-08 of the quarter", "paper", why="" if any(f["return"] for f in _of_period(x.s)) else "Nothing is entered yet.", kind="CMP08" if x.period.type != YEAR else "GSTR4", on=x.period.end), entry("pipeline", "Annual returns of all clients", "page", path="/gst/annual")]
    out = [entry("compare", COMPARE, "page", **x.page(f"comparison?on={x.period.end}")), group("annual_summary", "Annual Summary", [entry("year1", "GSTR-1", "paper", kind="YEAR1", **x.end), entry("year3b", "GSTR-3B", "paper", kind="SUMMARY3B", **x.end)]),
           entry("only2a", "Invoices only in GSTR-2A (not in 2B)", "page", **x.page(f"only-in-2a?on={x.period.end}"))]
    drifted = [f for f in x.s["forms"] if f["return"] and f["form"] in lifecycle.SALES]
    out += [entry(f"drift{f['form']}", f"{f['name']}: changed after it was uploaded", "drift", **_where(f)) for f in drifted]
    out += [entry(f"inward{w['source']}", w["label"], "inward", why="" if w["count"] else "Nothing taken in yet.", source=w["source"], on=w["on"]) for w in x.s["inward"]]
    nine = x.forms.get("GSTR9")
    if nine and nine["return"]:
        out += [entry(s["key"].lower(), s["label"], "line", line=s["key"], **_where(nine)) for s in nine["schedules"] if s["kind"] == "view"]
    out += [LINE, entry("yeardata", "Months of the year: what is here", "year"), entry("pipeline", "Annual returns of all clients", "page", path="/gst/annual")]
    return out


def _online(x) -> list[dict]:
    return [site("login", "Login to GST site", "login"), site("register", "New user Registration", "register"),
            portal("profile", "View GST Profile", "your name at the top right > My Profile", "The registration as the department has it. Without signing in, anybody can look up a GSTIN on the page for taxpayers.", also=("GSTIN details kept here", go("details"))), LINE,
            group("payments", "e-Payments", [site("challan", "Create challan", "challan"), site("paid", "Track payment status", "paid"), entry("challans", "Challans kept here", "challans")]),
            portal("refund", "Application for Refund", "Services > Refunds > Application for Refund", gsp=False),
            group("einvoice", "e-Invoice", [site("irp", "Login", "irp"), portal("irn_upload", "Upload Invoice", "e-Invoice > Bulk Upload", "The accounting program or the free offline tool of the e-invoice portal makes the file.", "irp", gsp=False),
                                          group("irn_cancel", "Cancel IRN", [portal("irn_one", "One invoice", "e-Invoice > Cancel", "Within 24 hours of the IRN, and only while there is no e-way bill for it. After that a credit note is issued.", "irp", gsp=False)]),
                                          site("irn_view", "View e-Invoices", "invoices"), portal("irn_pdf", "Download e-Invoice (PDF)", "e-Invoice > Print e-Invoice", page="irp", gsp=False), group("irn_password", "Password", [portal("irn_forgot", "Forgot password", "Login > Forgot Password", page="irp", gsp=False)]),
                                          window("irn_help", "Help", "e-Invoices", ["An invoice that has an IRN comes into GSTR-1 on the portal by itself.", "Download GSTR-1 before you type sales, or they are there twice.", "When such an invoice is changed in GSTR-1, the portal takes its IRN away."])]),
            group("eway", "e-Way Bill", [site("eway_login", "Login", "eway")]), portal("dsc", "Register DSC (WEB)", "your name at the top right > My Profile > Register/Update DSC", "The certificate stays with its owner. CA Mitra does not ask for it.", gsp=False),
            group("other_registrations", "Other Registrations", [site("registrations", "Registration services", "registrations")]), group("services", "Services", [site("user_services", "User services", "services"), site("hsn", "Search HSN code", "hsn"), site("by_pan", "Search GSTIN by PAN", "by_pan")]),
            group("ledgers", "e-Ledgers", [portal("cash", "Electronic Cash Ledger", "Services > Ledgers > Electronic Cash Ledger", gsp=False), portal("credit", "Electronic Credit Ledger", "Services > Ledgers > Electronic Credit Ledger", gsp=False), portal("liability", "Electronic Liability Register", "Services > Ledgers > Electronic Liability Register", gsp=False)]),
            site("validate", "GSTIN validation", "taxpayer"), site("password", "e-Filing Password", "password"), site("arn", "Get e-filings Ack. No.", "arn"), entry("others", "Others", "site", url=SITE)]


def _help(x) -> list[dict]:
    return [entry("guide", "GSTR Instructions", "guide"), *([_how(x)] if x.regular and "GSTR2B" in x.forms else []), entry("keys", "Keys", "keys"), entry("lists", "Lists in the dropdowns", "lists"), LINE, site("site_help", "Help of the GST site", "help")]


# ---------------------------------------------------------------- the instructions

GENERAL = [
    "Order of a month: GSTR-1 (by the due date), then the Invoice Management System and GSTR-2B, then GSTR-3B with the payment.",
    "Enter the amounts of a credit note without a minus sign. It is taken off by itself.",
    "White figures can be typed over. Yellow is on the portal already. Pink comes from the portal and is changed only with 'Convert'.",
    "A filed return is not changed any more. What was wrong in GSTR-1 is amended in a later one, once for each document.",
]


def guide(reg: GstRegistration, day: dt.date, type_: str = "") -> dict:
    """Put together from what the app works with anyway: due dates, the rules of filing, and the notes of each table."""
    with reading():
        s = screens._screen(reg, day, type_)
        out = []
        for f in _of_period(s):
            rule = lifecycle.GstFilingRule.on(f["form"], f["on"]) if f["form"] in lifecycle.FORMS else None
            period = Period.containing("YEAR" if f["form"] in ("GSTR9", "GSTR9C", "GSTR4", "GSTR2A") else s["type"], f["on"])
            tables = [{"label": forms.label(f["form"], x.key, period), "ref": x.ref, "notes": [n for n in x.notes if n]} for x in forms.of_period(f["form"], period) if x.key not in forms.AMEND_TICKS] if f["form"] in forms.OF_FORM else []
            out.append({"form": f["form"], "name": f["name"], "period": f["period"], "due_date": f["due_date"], "optional": f["optional"], "about": [n for n in [f["note"], *f["notes"]] if n],
                        "words": rule.sentences if rule else [], "no_return_at": rule.get_no_return_at_display() if rule else "", "replaces": bool(rule and rule.upload_replaces), "tables": [t for t in tables if t["notes"]]})
        return {"period": s.get("period", ""), "general": GENERAL, "forms": out, "names": {f["form"]: FORM_NAMES[f["form"]] for f in s["forms"]}}
