"""
What the GST pages of the web app call: the masters, the return screen, schedules line by line, and the forms with fixed
rows. No login of a portal is read or shown here (that is in views.py).
"""
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.core.views import require_firm

from . import annual, entries, figures, form_excel, forms, grid, home as home_page, hsn, links, lists, masters, menu, pasting, preferences, registrations, remarks, rules, screens, settings, undo
from .intake import service
from .intake_views import WORKBOOK
from .models import COMPOSITION_CATEGORIES, SCHEMES, TAX_PAYER_TYPES, GstRegistration, GstRemark
from .periods import TYPES, Period
from .reading import reading
from .views import _day, _reg, _ret, reply


def _client(request, client_id) -> Client:
    return get_object_or_404(Client, pk=client_id, firm=require_firm(request))


@api_view(["GET"])
def registrations_list(request):
    """Every GSTIN of the firm, for the first page."""
    today = timezone.localdate()
    out = []
    for reg in GstRegistration.objects.filter(firm=require_firm(request)).select_related("client").prefetch_related("type_spans", "schemes").order_by("client__name", "gstin"):
        holding = lambda spans: next((s for s in spans.all() if s.valid_from <= today and (s.valid_to is None or s.valid_to >= today)), None)  # noqa: E731
        kind, scheme = holding(reg.type_spans), holding(reg.schemes)
        regular = kind is not None and kind.tax_payer_type == "REGULAR"
        out.append({"id": reg.id, "gstin": reg.gstin, "trade_name": reg.trade_name, "client": reg.client_id, "client_name": reg.client.name, "state_code": reg.state_code, "status": reg.get_status_display(), "kind": kind.get_tax_payer_type_display() if kind else "",
                    "scheme": (scheme.get_scheme_display() if scheme else "Monthly") if regular else ""})
    names = {s.code: s.name for s in rules.states(today)}
    return reply({"registrations": [{**r, "state": names.get(r["state_code"], "")} for r in out], "types": [{"value": v, "label": s} for v, s in TAX_PAYER_TYPES if v in ("REGULAR", "COMPOSITION")],
                  "categories": [{"value": v, "label": s} for v, s in COMPOSITION_CATEGORIES], "schemes": [{"value": v, "label": s} for v, s in SCHEMES]})


# ---------------------------------------------------------------- masters

def _lists(kind: str) -> dict:
    today = timezone.localdate()
    if kind == "items":
        return {"units": lists.options(lists.UNIT, today), "rates": rules.rate_choices(today)}
    return {"states": lists.options(lists.STATE)}


@api_view(["GET", "POST"])
def master(request, client_id, kind):
    client = _client(request, client_id)
    model = masters.kind(kind)
    if request.method == "POST":
        entry, warnings = masters.save(client, kind, request.data)
        return reply({**masters.as_json(entry), "warnings": warnings}, status=status.HTTP_201_CREATED)
    return reply({"client": client.id, "client_name": client.name, "kind": kind, "entries": [masters.as_json(e) for e in model.objects.filter(client=client)], "lists": _lists(kind)})


@api_view(["PATCH", "DELETE"])
def master_entry(request, client_id, kind, entry_id):
    entry = get_object_or_404(masters.kind(kind), pk=entry_id, client=_client(request, client_id))
    if request.method == "DELETE":
        masters.remove(entry)
        return reply(status=status.HTTP_204_NO_CONTENT)
    entry, warnings = masters.save(entry.client, kind, request.data, entry)
    return reply({**masters.as_json(entry), "warnings": warnings})


# ---------------------------------------------------------------- the return screen

def _with_menus(user, reg, day, type_) -> dict:
    with reading():
        s = screens.screen(reg, day, type_)
        return {**s, "menus": menu.made(reg, s, user) if s.get("forms") else None}


@api_view(["GET"])
def screen(request, reg_id):
    """?on= a day of the period (today if not said) &type= MONTH, QUARTER or YEAR"""
    q = request.query_params
    can_undo = bool(getattr(request.user, "can_approve", False))
    return reply({"can_undo_filed": can_undo, "view": preferences.view(request.user)} | _with_menus(request.user, _reg(request, reg_id), _day(q["on"], "On") if q.get("on") else timezone.localdate(), q.get("type") or ""))


@api_view(["GET"])
def home(request, reg_id):
    """?fy=2025-26: the home page of the GSTIN, for that year (the present one if not said)."""
    return reply(home_page.home(_reg(request, reg_id), request.query_params.get("fy") or ""))


@api_view(["GET", "POST"])
def remarks_of(request, reg_id):
    """?on= a day of the period &type= MONTH, QUARTER or YEAR; &as=xlsx: as an Excel file. POST {kind: FOOTNOTE or PENDING, text}: a new line."""
    reg, q = _reg(request, reg_id), request.query_params
    type_ = q.get("type") or "MONTH"
    if type_ not in dict(TYPES):
        raise BusinessRuleError(f"type: {', '.join(dict(TYPES))}.")
    period = Period.containing(type_, _day(q.get("on"), "On"))
    if request.method == "POST":
        remarks.add(reg, period, str(request.data.get("kind") or ""), request.data.get("text"))
    elif q.get("as") == "xlsx":
        name = f"Footnotes {reg.gstin} {period.label}.xlsx"
        return HttpResponse(remarks.workbook(reg, period), content_type=WORKBOOK, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})
    return reply(remarks.shown(reg, period), status=status.HTTP_201_CREATED if request.method == "POST" else status.HTTP_200_OK)


@api_view(["PATCH", "DELETE"])
def remark(request, remark_id):
    """PATCH {text} or {cleared: true or false}. DELETE: a line that was written by mistake. Returns all lines of the period."""
    one = get_object_or_404(GstRemark.objects.select_related("registration"), pk=remark_id, firm=require_firm(request))
    reg, period = one.registration, Period(one.period_start, one.period_end, one.period_type)
    if request.method == "DELETE":
        remarks.remove(one)
    else:
        remarks.change(one, request.data, request.user)
    return reply(remarks.shown(reg, period))


@api_view(["POST", "DELETE"])
def opt_out(request, reg_id):
    """POST {from}: a regular taxpayer from that day. DELETE ?since=: back in the scheme, if nothing was done since."""
    reg = _reg(request, reg_id)
    if request.method == "DELETE":
        screens.back_in(reg, _day(request.query_params.get("since"), "Since"))
    else:
        screens.opt_out(reg, _day(request.data.get("from"), "From"))
    return reply(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET", "POST"])
def pmt06(request, reg_id):
    """?on= a day of the month. POST {key, value} for a figure, {use} for a method's sum, {method, paid_on, challan_no}."""
    reg = _reg(request, reg_id)
    day = _day(request.query_params.get("on"), "On")
    month, payment = screens.payment_for(reg, day, make=request.method == "POST")
    if request.method == "POST":
        if "key" in request.data:
            figures.put(figures.pmt06(reg, month, payment)[0], str(request.data["key"]), request.data.get("value"))
            payment.refresh_from_db()
            figures.record_payment(reg, month, payment, {})
        else:
            figures.record_payment(reg, month, payment, request.data)
    held = settings.shown(reg.firm_id, reg.client_id)
    out = figures.pmt06(reg, month, payment)[1]
    return reply({**out, "sections": _needed_columns(out["sections"], held), "hidden": [r for r in settings.shown_json(held) if r["value"] == "no"]})


# ---------------------------------------------------------------- one return

@api_view(["POST", "DELETE"])
def options(request, ret_id):
    """POST {schedules, autofill, nil, pay_on}. DELETE: takes away a return that is empty."""
    ret = _ret(request, ret_id)
    if request.method == "DELETE":
        screens.close(ret)
        return reply(status=status.HTTP_204_NO_CONTENT)
    return reply({"notes": screens.set_options(ret, request.data)})


@api_view(["POST", "DELETE"])
def filed(request, ret_id):
    """POST {filed_on, arn}. DELETE {reason}: it was not filed after all."""
    ret = _ret(request, ret_id)
    if request.method == "DELETE":
        screens.not_filed(ret, request.user, str(request.data.get("reason") or request.query_params.get("reason") or ""))
    else:
        screens.record_filed(ret, _day(request.data.get("filed_on"), "Filed on"), str(request.data.get("arn") or ""))
    return reply(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
def move(request, ret_id):
    """{month}: sales to registered customers, between IFF and the GSTR-1 of the quarter."""
    ret = _ret(request, ret_id)
    return reply(screens.move(ret, grid.month_of(ret, request.data.get("month"))))


def _table(request, ret, key: str, month) -> dict:
    """A table as it is now, with what Undo and Redo would do in it."""
    return {**grid.payload(ret, key, month), "steps": undo.standing(ret, key, request.user)}


@api_view(["POST"])
def put_back(request, ret_id, key):
    """{redo: false}: takes the last thing this person did in the table (or form) back. {redo: true}: does it again."""
    ret = _ret(request, ret_id)
    said = undo.back(ret, key, request.user, bool(request.data.get("redo")))
    return reply({"said": said})


@api_view(["GET"])
def validate_hsn(request, ret_id):
    """Every code of the HSN summary, and what is wrong with it."""
    ret = _ret(request, ret_id)
    with reading():
        return reply(hsn.check(ret))


@api_view(["POST"])
def hsn_rest(request, ret_id):
    """{side, gst_rate, item_id, quantity}: what the tables have at this rate and the summary has not, as one of the goods or
    services of the master."""
    ret = _ret(request, ret_id)
    with undo.step(ret, "HSN", "What was missing in the HSN-wise summary"):
        row, warnings = hsn.add_rest(ret, str(request.data.get("side") or ""), request.data.get("gst_rate"), request.data.get("item_id"), request.data.get("quantity"))
    return reply({**_table(request, ret, "HSN", None), "done": {"row_id": row.pk, "line_no": 0, "warnings": warnings}}, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def invoices_of(request, ret_id):
    """?table= CDNR or CDNUR &gstin= &note_on= &q=: the invoices a credit or debit note can be about."""
    q = request.query_params
    return reply(links.candidates(_ret(request, ret_id), q.get("table") or "", q.get("gstin") or "", q.get("note_on") or "", q.get("q") or ""))


@api_view(["GET", "POST"])
def schedule(request, ret_id, key):
    """?month= for one month of a quarter. POST {grid, values}: a new line; with a number that is there, one more rate of it."""
    ret = _ret(request, ret_id)
    month = grid.month_of(ret, request.query_params.get("month"))
    done = {}
    if request.method == "POST":
        with undo.step(ret, key, "Row entered"):
            done = grid.put(ret, key, str(request.data.get("grid") or ""), request.data.get("values") or {}, month=month, anyway=bool(request.data.get("anyway")))
    return reply({**_table(request, ret, key, month), **({"done": done} if done else {})}, status=status.HTTP_201_CREATED if done else status.HTTP_200_OK)


@api_view(["PATCH", "DELETE", "POST"])
def schedule_line(request, ret_id, key, row_id, line_no):
    """PATCH {grid, values}. DELETE ?grid=: the line, and with the last one the row. POST {grid}: a deletion on the portal is not wanted any more."""
    ret = _ret(request, ret_id)
    month = grid.month_of(ret, request.query_params.get("month"))
    of = str(request.data.get("grid") or request.query_params.get("grid") or "")
    done = {}
    with undo.step(ret, key, {"PATCH": "Row changed", "DELETE": "Row deleted"}.get(request.method, "Deletion taken back")):
        if request.method == "PATCH":
            done = grid.put(ret, key, of, request.data.get("values") or {}, row_id, line_no, month)
        elif request.method == "DELETE":
            done = grid.take_away(ret, key, of, row_id, line_no)
        else:
            grid.keep(ret, key, of, row_id)
    return reply({**_table(request, ret, key, month), "done": done or None})


@api_view(["POST"])
def paste(request, ret_id, key):
    """{grid, columns, lines, overwrite, anyway}: many rows at once, as texts. What was not taken comes back with the reason."""
    ret, d = _ret(request, ret_id), request.data
    month = grid.month_of(ret, request.query_params.get("month"))
    lines = d.get("lines")
    if not isinstance(lines, list) or not all(isinstance(x, list) for x in lines) or not isinstance(d.get("columns"), list):
        raise BusinessRuleError("Say which columns there are, and give the rows as lists of texts.")
    with undo.step(ret, key, f"{len(lines)} row{'s' if len(lines) != 1 else ''} pasted"):
        done = pasting.paste(ret, key, str(d.get("grid") or ""), [str(c or "") for c in d["columns"]], lines, bool(d.get("overwrite")), month, bool(d.get("anyway")))
    return reply({"now": _table(request, ret, key, month), **done})


@api_view(["POST"])
def try_row(request, ret_id, key):
    """{grid, values}: what would be filled in by itself in a row that is still being typed. Nothing is saved."""
    ret = _ret(request, ret_id)
    with reading():
        return reply({"values": pasting.trial(ret, key, str(request.data.get("grid") or ""), request.data.get("values") or {})})


@api_view(["GET"])
def known(request, ret_id, key):
    """?grid=&doc_no=&counterparty_gstin=: what an invoice number that is there already brings with it."""
    q = request.query_params
    return reply(grid.known(_ret(request, ret_id), key, q.get("grid") or key, {k: q[k] for k in ("doc_no", "counterparty_gstin") if q.get(k)}))


def _needed_columns(blocks: list, held: dict) -> list:
    """Without the columns the settings say are not needed, unless there is a figure in one."""
    out = []
    for b in blocks:
        columns, notes = [], list(b["notes"])
        for c in b["columns"]:
            off = c.get("needs") and held[c["needs"]].value == "no"
            if off and not any(r["cells"].get(c["name"], {}).get("value") for r in b["rows"]):
                continue
            if off:
                notes.append(f"{c['label']}: shown because there are amounts in it. The {held[c['needs']].said} says it is not applicable.")
            columns.append({k: v for k, v in c.items() if k != "needs"})
        out.append({**b, "columns": columns, "notes": notes})
    return out


@api_view(["GET", "POST"])
def fixed_form(request, ret_id, key):
    """A form with fixed rows. POST {key, value}: types a figure into it; blank takes it away. POST {convert: key, on}: turns a
    figure of the portal into an input (on: false gives it back to the portal). POST {portal: key, value, reason}: another figure
    than the portal's, with the reason. POST {change: {key: value}, reason}: another figure
    where one is worked out; all blank gives them back."""
    ret = _ret(request, ret_id)
    if request.method == "POST" and "portal" in request.data:
        entries.change_portal(ret, str(request.data["portal"]), request.data.get("value"), str(request.data.get("reason") or ""))
        undo.forget(ret, key)
        ret.refresh_from_db()
    elif request.method == "POST" and "convert" in request.data:
        entries.convert(ret, str(request.data["convert"])) if request.data.get("on", True) else entries.give_back(ret, str(request.data["convert"]))
        undo.forget(ret, key)
        ret.refresh_from_db()
    elif request.method == "POST" and "change" in request.data:
        sheet, _ = figures.form(ret, key)
        with undo.step(ret, key, "What is worked out was changed", figures=True):
            figures.change(sheet, request.data["change"], str(request.data.get("reason") or ""))
        ret.refresh_from_db()
    elif request.method == "POST":
        sheet, _ = figures.form(ret, key)
        cell = str(request.data.get("key") or "")
        with undo.step(ret, key, sheet.inputs.get(cell, {}).get("said") or "Figure", figures=True):
            figures.put(sheet, cell, request.data.get("value"))
        ret.refresh_from_db()
    with reading():
        _, blocks = figures.form(ret, key)
    held = settings.shown(ret.firm_id, ret.registration.client_id, ret)
    ref = annual.schedule(ret, key).ref if ret.form in annual.FORMS else next(r for k, _, r in forms.fixed_of(ret.form, ret.period) if k == key)
    out = {"key": key, "label": forms.label(ret.form, key, ret.period), "ref": ref, "return": ret.id, "form": ret.form, "period": ret.period.label, "lock": ret.lock(), "blocks": _needed_columns(blocks, held), "due_date": ret.due_date, "pay_on": ret.pay_on, "nil": ret.nil,
           "hidden": [r for r in settings.shown_json(held) if r["value"] == "no"]}
    if key == "TURN":
        held_way = settings.turnover_way(ret.firm_id, ret.registration.client_id, ret)
        out["way"] = {"value": held_way.value, "said": held_way.said, "options": [{"value": v, "label": said} for v, said in settings.WAY.options]}
    if ret.form == "GSTR3B" and key in ("OUT", "IST"):
        out["autofill"] = figures.autofill_row(ret)
        out["filled"] = figures.filled_note(ret) if out["autofill"] is None and not ret.filed_on else ""
    if key == "CMP":
        out["ask_nil"] = figures.nil_question(ret)
    out["steps"] = undo.standing(ret, key, request.user)
    return reply(out)


@api_view(["GET", "POST"])
def form_excel_file(request, ret_id, key):
    """A form with fixed rows as an Excel workbook: ?data=0 for the format only. POST file: what it would change; with go=yes it is typed in."""
    return _form_excel(request, _ret(request, ret_id), key)


def _form_excel(request, ret, key: str):
    if request.method == "GET":
        name, raw = form_excel.export(ret, key, request.query_params.get("data") != "0")
        return HttpResponse(raw, content_type=WORKBOOK, headers={"Content-Disposition": f'attachment; filename="{name}"', "Access-Control-Expose-Headers": "Content-Disposition"})
    given = request.FILES.get("file")
    if given is None:
        raise BusinessRuleError("Choose a file.")
    service.check_size(given)
    if request.data.get("go") == "yes":
        return reply({**form_excel.take_in(ret, key, given.name, given.read()), "done": True})
    lock = ret.lock()
    if lock:
        raise BusinessRuleError(lock["reason"], code="locked", details={"lock": lock})
    return reply({**form_excel.read(ret, key, given.name, given.read()), "done": False})


@api_view(["GET", "POST"])
def whole_workbook(request, ret_id):
    """The same for every table of a return that has fixed rows, each on a sheet of its own."""
    return _form_excel(request, _ret(request, ret_id), "")


# ---------------------------------------------------------------- settings

@api_view(["GET", "PUT"])
def window_settings(request):
    """Tools > Settings. ?client= the file that is open. PUT {changes: [{key, column, value}]}: value null takes it away there."""
    firm, of = require_firm(request), request.query_params.get("client")
    client = _client(request, of) if of else None
    if request.method == "PUT":
        changes = request.data.get("changes")
        if not isinstance(changes, list) or not all(isinstance(c, dict) for c in changes):
            raise BusinessRuleError("'changes' is a list of {key, column, value}.")
        preferences.put(request.user, firm, client, changes)
    return reply(preferences.payload(request.user, firm, client))


@api_view(["GET"])
def every_list(request):
    """?on= every dropdown of GST with its entries, to look at. They are changed by the administrator (GstListItem)."""
    require_firm(request)
    on = _day(request.query_params["on"], "On") if request.query_params.get("on") else timezone.localdate()
    return reply({"on": on, "can_change": request.user.is_superuser, "lists": lists.as_json(on)})


@api_view(["POST"])
def look(request):
    """{key, on}: what this person has open on the GST screens."""
    require_firm(request)
    return reply({"view": preferences.look(request.user, str(request.data.get("key") or ""), bool(request.data.get("on")))})


@api_view(["GET", "PUT"])
def shown_settings(request):
    """?scope=installation, firm, client (&client=) or return (&return=). PUT {key, value}: null takes it away there."""
    firm, q = require_firm(request), request.query_params
    scope = q.get("scope") or "firm"
    ret = _ret(request, q.get("return") or 0) if scope == "return" else None
    client = ret.registration.client if ret else _client(request, q.get("client") or 0) if scope == "client" else None
    if scope not in settings.ORDER:
        raise BusinessRuleError(f"scope: {', '.join(settings.ORDER)}.")
    if request.method == "PUT":
        settings.put_shown(request.user, scope, str(request.data.get("key") or ""), request.data.get("value"), firm=firm, client=client if scope == "client" else None, ret=ret)
    return reply(settings.payload(request.user, scope, firm, client, ret))

