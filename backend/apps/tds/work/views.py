"""
The workspace over HTTP. One address for each screen of a file, and one for a single change in it: the answer has every column that came
out different, the line of totals and the number of errors, so that the page never works anything out.

PANs are shown in full here, because this is where they are typed and compared with the paper. Everywhere else they stay masked.
"""
from __future__ import annotations

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core import clock, statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.gst.periods import financial_year
from apps.gst.reading import reading
from apps.gst.views import reply

from .. import challans, law, reports, returns, rights
from ..firm import reminders
from ..models import OLD_LAW, QUARTERLY, SALARY, TdsListItem, TdsReturn, TdsYearFile
from . import demo, errors, files, form, helps, lists, menus, moves, papers, salary_windows, table, windows

LOOSE = "0"  # in place of a challan: the deductions that are in none
TITLES = {"deductor": "Deductor Details", "deductee": "Deductees", "challan": "Challans", "deduction": "Deductions", "salary": "Salary Details"}


def _file(request, key: str, right: str = "VIEW") -> TdsYearFile:
    firm = rights.need(request, right)
    if key == "new":
        return files.start(request.user, request.query_params.get("fy") or "")
    if not str(key).isdigit():
        raise BusinessRuleError("There is no such file.", status_code=404)
    return get_object_or_404(files.query(firm), pk=key)


def purpose_of(number: str) -> str:
    """138 or 24Q: the form as people say it, whichever Act the file is under."""
    found = next((f.purpose for f in law.forms() if f.number.upper() == number.upper() and f.purpose in dict(QUARTERLY)), "")
    if not found:
        raise BusinessRuleError("There is no such form.", status_code=404)
    return found


def _ret(request, key: str, number: str, quarter: int, right: str = "VIEW") -> tuple[TdsYearFile, TdsReturn]:
    file = _file(request, key, right)
    return file, files.ret_of(file, purpose_of(number), quarter)


def _challan(ret: TdsReturn, wanted):
    """The chosen challan, or the first one."""
    held = table.the_challans(ret)
    if str(wanted or "") == LOOSE and _loose(ret):
        return None, held
    return next((c for c in held if str(c.pk) == str(wanted or "")), held[0] if held else None), held


def _loose(ret: TdsReturn) -> bool:
    return ret.deductions.filter(challan=None).exists()


def form_json(purpose: str, fy: str) -> dict:
    f = law.form_of_year(purpose, fy)
    old = law.earlier_number(f)
    tag = "TCS" if purpose == "TCS" else old
    return {"purpose": purpose, "number": f.number, "old": old, "tag": tag, "title": f"{f.number} [{tag}]" if old else f.number, "certificate": f.certificate, "what": f.title}


def frame(file: TdsYearFile, ret: TdsReturn, screen: str, user) -> dict:
    """The menu bar, the info bar and the buttons."""
    old = ret.law == OLD_LAW
    return {"file": {"id": file.pk, "name": str(file), "new": not file.name, "fy": file.fy, "demo": file.tan.demo, "client": file.tan.client_id if file.name else None, "tan_id": file.tan_id}, "ret": ret.pk,
            "form": form_json(ret.purpose, ret.fy), "forms": [form_json(p, ret.fy) for p in ("SALARY", "RESIDENT", "NON_RESIDENT", "TCS")], "quarter": ret.quarter, "screen": screen, "title": TITLES[screen],
            "year_word": "Fin.Year" if old else "Tax Year", "old": old, "locked": ret.locked, "ready": ret.status == "READY", "nil": ret.kind == "NIL", "revised": returns.called(ret).replace("Correction ", "Revised") if ret.kind == "CORRECTION" else "",
            "salary": ret.purpose == SALARY and ret.quarter == 4, "can": rights.of(user)}


def pick_line(ret: TdsReturn, held: list, chosen) -> list[dict]:
    """1   16-Sep-2026   62,101   1023 - Contractor, individual / HUF [194C]"""
    out = []
    for n, c in enumerate(held, 1):
        codes = table.codes_of(c)
        section = lists.section_text(ret, codes[0]) if ret.purpose in ("RESIDENT", "TCS") and codes else ""
        out.append({"id": c.pk, "no": n, "date": table.day_text(c.date), "total": table.money(c.total), "section": section, "chosen": chosen is not None and c.pk == chosen.pk})
    if _loose(ret):
        out.append({"id": 0, "no": "", "date": "", "total": "", "section": "In no challan yet", "chosen": chosen is None})
    return out


def _of_record(ret: TdsReturn, record) -> int | None:
    """The challan a deduction stands under: a link of the Firm view knows only the deduction."""
    row = ret.deductions.filter(pk=record).values_list("challan", flat=True).first() if str(record or "").isdigit() else None
    return row


def body(ret: TdsReturn, screen: str, wanted=None, only: set | None = None) -> dict:
    found = errors.of(ret)
    if screen == "deductor":
        return {**form.screen(ret), "errors": len(found), "wrong": [e["key"] for e in found if e["screen"] == "deductor"]}
    chosen, held = _challan(ret, wanted) if screen == "deduction" else (None, [])
    cols = table.columns(ret, screen, chosen, only)
    wrong = errors.wrong_columns(found, screen, chosen.pk if chosen else None)
    for e in found:
        if e["screen"] == screen and e["column"]:
            c = next((c for c in cols if c.id == e["column"]), None)
            if c is not None and (screen != "deduction" or e["challan"] == (chosen.pk if chosen else None)):
                c.bad.setdefault(e["key"], e["text"])
    out = {"rows": table.shown(table.rows_of(screen, ret), cols, ret), "errors": len(found), "wrong": sorted(wrong), "order": [c.id for c in cols], "columns": [c.as_json() for c in cols if only is None or c.id in only or c.id.startswith("d")],
           "count": len(cols), "least": table.LEAST}
    if screen == "deduction":
        out |= {"challans": pick_line(ret, held, chosen), "challan": chosen.pk if chosen else 0 if _loose(ret) else None, "totals": errors.totals(ret, chosen)}
    return out


def used_lists(ret: TdsReturn, screen: str) -> dict:
    """The lists of every row this screen can have: some rows come with what is typed, such as those of a government office."""
    out = {}
    for r in form.rows_of(ret) if screen == "deductor" else table.rows_of(screen, ret):
        code = r.list_code
        if code == "party":
            out[code] = [{"label": v, "code": str(k)} for k, v in table.numbered(table.deductees(ret)).items()]
        elif code and code not in out:
            out[code] = [{"label": x.label, "code": x.code} for x in lists.of(code, ret)]
    return out


# ---------------------------------------------------------------- where to go

@api_view(["GET"])
def where(request):
    """What a click on TDS opens."""
    firm = rights.need(request)
    spot = files.last(request.user)
    fy = files.query(firm).get(pk=spot["id"]).fy if spot["id"] else financial_year(clock.today())
    return reply({**spot, "form": law.form_of_year(spot["purpose"], fy).number, "recent": files.recent(firm), "has_demo": files.demo_file(firm) is not None})


@api_view(["GET"])
def menu(request):
    firm = rights.need(request)
    fy = files.check_year(request.query_params.get("fy") or files.years()[0])
    return reply(menus.of(firm, purpose_of(request.query_params["form"]) if request.query_params.get("form") else SALARY, fy))


@api_view(["GET"])
def one_screen(request, file: str, number: str, quarter: int, screen: str):
    f, ret = _ret(request, file, number, quarter)
    files.check_screen(screen, ret.purpose, quarter)
    files.remember(request.user, f, ret.purpose, quarter, screen)
    with reading():
        found = body(ret, screen, request.query_params.get("challan") or _of_record(ret, request.query_params.get("record")))
        return reply({**frame(f, ret, screen, request.user), **found, "lists": used_lists(ret, screen), "own_text": list(lists.OWN_TEXT), "free": [*lists.OWN_TEXT, lists.NO_PAN_DEDUCTOR, lists.NO_PAN], "years": files.years(), "field_keys": errors.KEYS})


# ---------------------------------------------------------------- changes

def _changed(ret: TdsReturn, screen: str, wanted, before: dict[str, dict], now: str = "") -> dict:
    found = body(ret, screen, wanted)
    if screen == "deductor":
        return found
    found["columns"] = [c for c in found["columns"] if c != before.get(c["id"])]
    return {**found, "now": now}


@api_view(["POST"])
def cell(request, file: str, number: str, quarter: int, screen: str):
    """{column, key, text, challan}: one change. The answer has the columns that are different now."""
    f, ret = _ret(request, file, number, quarter, "PREPARE")
    files.check_screen(screen, ret.purpose, quarter)
    d = request.data
    with transaction.atomic():
        if screen == "deductor":
            form.put(ret, str(d.get("key") or ""), d.get("text"))
            touch(f)
            return reply(body(files.ret_of(f, ret.purpose, quarter), screen))
        chosen = _challan(ret, d.get("challan"))[0] if screen == "deduction" else None
        if screen == "deduction" and chosen is None and not d.get("column"):
            raise BusinessRuleError("Enter a challan first (F10). The deductions stand under their challan.", code="no_challan")
        before = {c.id: c.as_json() for c in table.columns(ret, screen, chosen)}
        if screen == "salary":
            from . import salary_screen
            now = salary_screen.put(ret, str(d.get("column") or ""), str(d.get("key") or ""), d.get("text"))
        else:
            now = table.put(ret, screen, chosen, str(d.get("column") or ""), str(d.get("key") or ""), d.get("text"))
        touch(f)
    return reply(_changed(ret, screen, chosen.pk if chosen else LOOSE, _with_bad(before), now))


def _with_bad(before: dict) -> dict:
    """What the page has for a column includes what was wrong with it, so a column is left out only if nothing at all is different."""
    return {k: v for k, v in before.items() if not v["bad"]}


def touch(file: TdsYearFile):
    """The files used last stand at the end of the File menu. This is no change of the file, so it leaves no line in the change log."""
    TdsYearFile.objects.filter(pk=file.pk).update(updated_at=timezone.now())


@api_view(["POST"])
def delete_column(request, file: str, number: str, quarter: int, screen: str):
    f, ret = _ret(request, file, number, quarter, "PREPARE")
    files.check_screen(screen, ret.purpose, quarter)
    chosen = _challan(ret, request.data.get("challan"))[0] if screen == "deduction" else None
    if screen == "salary":
        from . import salary_screen
        salary_screen.remove(ret, str(request.data.get("column") or ""))
    else:
        table.remove(ret, screen, str(request.data.get("column") or ""))
    touch(f)
    return reply(body(ret, screen, chosen.pk if chosen else LOOSE))


@api_view(["POST"])
def copy_address(request, file: str, number: str, quarter: int):
    f, ret = _ret(request, file, number, quarter, "PREPARE")
    form.copy_address(ret)
    touch(f)
    return reply(body(ret, "deductor"))


@api_view(["PUT"])
def department_name(request, file: str, number: str, quarter: int):
    f, ret = _ret(request, file, number, quarter, "PREPARE")
    form.note_department(ret, request.data.get("name"))
    touch(f)
    return reply(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
def error_list(request, file: str, number: str, quarter: int):
    _, ret = _ret(request, file, number, quarter)
    with reading():
        return reply({"errors": errors.of(ret), "warnings": errors.warnings(ret), "search_in": [x.label for x in lists.items("TD-19")], "form": form_json(ret.purpose, ret.fy), "quarter": ret.quarter})


@api_view(["POST"])
def paste(request, file: str, number: str, quarter: int, screen: str):
    """{rows, at, challan, save}: rows of Excel, first only looked at, then saved. A row with an error is left out."""
    f, ret = _ret(request, file, number, quarter, "PREPARE")
    files.check_screen(screen, ret.purpose, quarter)
    if screen == "deductor":
        raise BusinessRuleError("Rows of Excel go into the other screens.")
    chosen = _challan(ret, request.data.get("challan"))[0] if screen == "deduction" else None
    if screen == "deduction" and chosen is None:
        raise BusinessRuleError("Enter a challan first (F10). The deductions stand under their challan.", code="no_challan")
    save = bool(request.data.get("save"))
    done = moves.paste(ret, screen, chosen, request.data.get("rows"), [str(x) for x in request.data.get("at") or []], save)
    if save:
        touch(f)
    return reply(done)


@api_view(["GET", "POST"])
def report(request, file: str, number: str, quarter: int, kind: str):
    """A report window; ?as=xlsx: the same as Excel. POST keeps the Excel file with the saved reports and answers with its number."""
    _, ret = _ret(request, file, number, quarter, "VIEW" if request.method == "GET" else "PREPARE")
    given = {k: v for k, v in request.query_params.items() if k != "as"}
    with reading():
        made = windows.of(ret, kind, **given)
    if request.method == "GET" and request.query_params.get("as") != "xlsx":
        return reply(made)
    name = f"{'DEMO ' if made['demo'] else ''}{made['title'].replace('/', '-')} {number} Q{quarter} {ret.fy}.xlsx"
    content = windows.as_excel(made)
    if request.method == "POST":
        kept = reports.keep_file(ret.tan, "REPORT", name, content, ret, group=made["title"])
        return reply({"id": kept.pk, "name": kept.name}, status=status.HTTP_201_CREATED)
    out = HttpResponse(content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    out["Content-Disposition"] = f'attachment; filename="{name}"'
    return out


@api_view(["GET"])
def help_(request, file: str, number: str, quarter: int, topic: str):
    """?cell=1: about one row of the screen. Otherwise about an entry of the menus."""
    _, ret = _ret(request, file, number, quarter)
    return reply(helps.of_cell(ret, request.query_params.get("screen") or "", topic) if request.query_params.get("cell") else helps.of_topic(topic))


@api_view(["GET", "PUT"])
def challan_codes(request, file: str, number: str, quarter: int, challan_id: int):
    """The window behind [...] at Section: up to twenty codes in one challan (G9)."""
    f, ret = _ret(request, file, number, quarter, "VIEW" if request.method == "GET" else "PREPARE")
    c = next((c for c in table.the_challans(ret) if c.pk == challan_id), None)
    if c is None:
        raise BusinessRuleError("This challan is not in this quarter.", status_code=404)
    if request.method == "PUT":
        rows = request.data.get("codes")
        if not isinstance(rows, list):
            raise BusinessRuleError("Send a list of codes.")
        given = [{"code": str(r.get("code") or "").split(" - ")[0], "tax": r.get("tax")} for r in rows if r.get("code") or r.get("tax")]
        challans.save(ret.tan, c.fy, c.quarter, c.purpose, {"codes": given}, c)
        touch(f)
        c = next(x for x in table.the_challans(ret) if x.pk == challan_id)
    return reply({"tax": table.money(c.tax), "most": int(law.need("codes_per_challan", law.challan_day(c), c.firm_id)), "codes": [{"code": lists.section_text(ret, x.code), "tax": table.money(x.tax)} for x in c.codes.all()],
                  "options": [x.label for p in dict.fromkeys((ret.purpose, *lists.SECTIONS)) for x in lists.sections(ret, p)]})


# ---------------------------------------------------------------- files

@api_view(["GET", "POST"])
def the_files(request):
    """GET: the window File list / Open / Search. POST: a New File, empty."""
    if request.method == "POST":
        rights.need(request, "PREPARE")
        made = files.start(request.user, request.data.get("fy") or "", empty=True)
        return reply({"id": made.pk, "file": "new"}, status=status.HTTP_201_CREATED)
    firm = rights.need(request)
    fy = request.query_params.get("fy") or ""
    return reply({"files": files.listed(firm, request.query_params.get("text") or "", fy), "years": files.years()})


@api_view(["GET", "PATCH", "DELETE"])
def one_file(request, file: str):
    f = _file(request, file, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "DELETE":
        files.delete(f)
        return reply(status=status.HTTP_204_NO_CONTENT)
    if request.method == "PATCH":
        f = files.save(f, request.data, request.user)
        return reply({"id": f.pk, "name": f.name})
    data = form.values(files.ret_of(f, SALARY, 1))
    return reply({"id": f.pk, "name": f.name, "new": not f.name, "begins": table.day_text(f.tan.client.date_of_birth), "suggest": data.get("name", ""), "pan": data.get("pan", ""), "status": "" if f.name else files.guess(f), "statuses": [{"value": k, "label": v, "born": statuses.TABLE[k].born if k in statuses.TABLE else "Date of formation", "needs": k in files.WITH_BIRTH} for k, v in files.STATUSES],
                  "clients": [{"value": c.pk, "label": c.name} for c in Client.objects.filter(firm=f.firm).order_by("name")]})


@api_view(["POST"])
def copy_file(request, file: str):
    """Save As."""
    made = moves.copy_file(_file(request, file, "PREPARE"), request.data.get("name"), request.user)
    return reply({"id": made.pk, "name": made.name}, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def of_return(request, ret_id: int):
    """Where a return of the Firm view opens."""
    ret = get_object_or_404(TdsReturn.objects.select_related("tan__client"), pk=ret_id, firm=rights.need(request))
    f = files.file_of(ret.tan, ret.fy)
    return reply({"file": f.pk if f.name else "new", "form": law.form_of_year(ret.purpose, ret.fy).number, "quarter": ret.quarter})


@api_view(["POST", "DELETE"])
def the_demo(request):
    """The demo client: made-up numbers only. DELETE takes it away with everything in it."""
    firm = rights.need(request, "PREPARE")
    if request.method == "DELETE":
        if not demo.remove(firm):
            raise BusinessRuleError("There is no demo data in this firm.", status_code=404)
        reminders.run(firm)
        return reply(status=status.HTTP_204_NO_CONTENT)
    there = files.demo_file(firm) or demo.load(firm, request.user)
    return reply({"id": there.pk})


@api_view(["POST"])
def change_year(request, file: str):
    """F6: a new file is opened for the changed year, or the one that is there."""
    f = _file(request, file)
    fy = files.check_year(request.data.get("fy"))
    if not TdsYearFile.objects.filter(tan=f.tan, fy=fy).exists():
        rights.need(request, "PREPARE")
    made = files.file_of(f.tan, fy)
    return reply({"file": made.pk if made.name else "new", "id": made.pk, "fy": fy})


@api_view(["GET"])
def of_tan(request, tan_id: int, fy: str):
    """The file behind a TAN and year of the Firm view."""
    from ..views import _tan
    return reply({"id": files.file_of(_tan(request, tan_id), fy).pk})


# ---------------------------------------------------------------- lists

@api_view(["GET", "POST"])
def own_list(request):
    """F3 adds to a list; Tools > User Generated List shows what was added."""
    firm = rights.need(request, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "POST":
        x = lists.add(firm, str(request.data.get("list") or ""), request.data.get("text"))
        return reply({"id": x.pk, "label": x.label}, status=status.HTTP_201_CREATED)
    names = {lists.DESIGNATION: "Designation", lists.CITY: "City", lists.PIN: "Pincode", lists.BSR: "Bank Branch Code"}
    return reply({"lists": [{"list": code, "name": name, "items": [{"id": x.pk, "label": x.label} for x in table.user_list(firm, code)]} for code, name in names.items()]})


@api_view(["DELETE"])
def one_of_list(request, pk: int):
    get_object_or_404(TdsListItem, pk=pk, firm=rights.need(request, "PREPARE")).delete()
    return reply(status=status.HTTP_204_NO_CONTENT)


@api_view(["PUT"])
def bank_names(request):
    """{rows: [{bsr, name}]}: what the firm calls a bank branch code."""
    firm = rights.need(request, "PREPARE")
    rows = request.data.get("rows")
    if not isinstance(rows, list):
        raise BusinessRuleError("Send a list of codes.")
    known = {x.label for x in lists.items(lists.BSR, firm.pk)}
    with transaction.atomic():
        for r in rows:
            bsr, name = str(r.get("bsr") or "").strip(), " ".join(str(r.get("name") or "").split())[:300]
            if not bsr and not name:
                continue
            if bsr not in known:
                lists.add(firm, lists.BSR, bsr)
                known.add(bsr)
            there = TdsListItem.objects.filter(firm=firm, list_code=windows.BANK_NAMES, label=bsr).first()
            if there is None and name:
                TdsListItem.objects.create(firm=firm, list_code=windows.BANK_NAMES, label=bsr, code=name)
            elif there is not None and there.code != name:
                there.code = name
                there.save()
    return reply(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- the windows of the Salary screen, and papers

@api_view(["GET", "PUT"])
def salary_window(request, file: str, number: str, quarter: int, column: str, kind: str):
    """PUT {rows, look}: look works everything out and keeps nothing."""
    f, ret = _ret(request, file, number, quarter, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "GET":
        return reply(salary_windows.get(ret, column, kind))
    look = bool(request.data.get("look"))
    done = salary_windows.put(ret, column, kind, request.data.get("rows"), look)
    if not look:
        touch(f)
    return reply(done)


@api_view(["GET"])
def blank_form(request, file: str, number: str, quarter: int):
    """An empty form of the year, as PDF."""
    _, ret = _ret(request, file, number, quarter)
    name, content = papers.blank(ret.fy, ret.purpose, request.user)
    return _pdf(name, content)


@api_view(["POST"])
def merge(request):
    """Two or more PDFs become one. Nothing of them is kept."""
    rights.need(request)
    return _pdf("Joined.pdf", papers.joined(request.FILES.getlist("file")))


def _pdf(name: str, content: bytes) -> HttpResponse:
    out = HttpResponse(content, content_type="application/pdf")
    out["Content-Disposition"] = f'attachment; filename="{name}"'
    return out
