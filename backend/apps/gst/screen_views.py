"""
What the GST pages of the web app call: the masters, the return screen, schedules line by line, and the forms with fixed
rows. No login of a portal is read or shown here (that is in views.py).
"""
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.core.views import require_firm

from . import annual, entries, figures, forms, grid, masters, registrations, rules, screens, settings
from .models import COMPOSITION_CATEGORIES, SCHEMES, TAX_PAYER_TYPES, GstRegistration, GstUnit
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
        return {"units": [{"value": u.code, "label": f"{u.name} ({u.code})"} for u in GstUnit.objects.all()], "rates": [{"value": f"{r.normalize():f}", "label": f"{r.normalize():f}%"} for r in rules.options("gst_rate", today)]}
    return {"states": [{"value": s.code, "label": f"{s.code} {s.name}"} for s in rules.states(today)]}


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

@api_view(["GET"])
def screen(request, reg_id):
    """?on= a day of the period (today if not said) &type= MONTH, QUARTER or YEAR"""
    q = request.query_params
    can_undo = bool(getattr(request.user, "can_approve", False))
    return reply({"can_undo_filed": can_undo} | screens.screen(_reg(request, reg_id), _day(q["on"], "On") if q.get("on") else timezone.localdate(), q.get("type") or ""))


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


@api_view(["GET", "POST"])
def schedule(request, ret_id, key):
    """?month= for one month of a quarter. POST {grid, values}: a new line; with a number that is there, one more rate of it."""
    ret = _ret(request, ret_id)
    month = grid.month_of(ret, request.query_params.get("month"))
    done = {}
    if request.method == "POST":
        done = grid.put(ret, key, str(request.data.get("grid") or ""), request.data.get("values") or {}, month=month, anyway=bool(request.data.get("anyway")))
    return reply({**grid.payload(ret, key, month), **({"done": done} if done else {})}, status=status.HTTP_201_CREATED if done else status.HTTP_200_OK)


@api_view(["PATCH", "DELETE", "POST"])
def schedule_line(request, ret_id, key, row_id, line_no):
    """PATCH {grid, values}. DELETE ?grid=: the line, and with the last one the row. POST {grid}: a deletion on the portal is not wanted any more."""
    ret = _ret(request, ret_id)
    month = grid.month_of(ret, request.query_params.get("month"))
    of = str(request.data.get("grid") or request.query_params.get("grid") or "")
    done = {}
    if request.method == "PATCH":
        done = grid.put(ret, key, of, request.data.get("values") or {}, row_id, line_no, month)
    elif request.method == "DELETE":
        done = grid.take_away(ret, key, of, row_id, line_no)
    else:
        grid.keep(ret, key, of, row_id)
    return reply({**grid.payload(ret, key, month), "done": done or None})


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
    figure of the portal into an input (on: false gives it back to the portal)."""
    ret = _ret(request, ret_id)
    if request.method == "POST" and "convert" in request.data:
        entries.convert(ret, str(request.data["convert"])) if request.data.get("on", True) else entries.give_back(ret, str(request.data["convert"]))
        ret.refresh_from_db()
    elif request.method == "POST":
        sheet, _ = figures.form(ret, key)
        figures.put(sheet, str(request.data.get("key") or ""), request.data.get("value"))
        ret.refresh_from_db()
    with reading():
        _, blocks = figures.form(ret, key)
    held = settings.shown(ret.firm_id, ret.registration.client_id, ret)
    ref = annual.schedule(ret, key).ref if ret.form in annual.FORMS else next(r for k, _, r in forms.FIXED[ret.form] if k == key)
    out = {"key": key, "label": forms.label(ret.form, key, ret.period), "ref": ref, "return": ret.id, "form": ret.form, "period": ret.period.label, "lock": ret.lock(), "blocks": _needed_columns(blocks, held), "due_date": ret.due_date, "pay_on": ret.pay_on, "nil": ret.nil,
           "hidden": [r for r in settings.shown_json(held) if r["value"] == "no"]}
    if key == "TURN":
        held_way = settings.turnover_way(ret.firm_id, ret.registration.client_id, ret)
        out["way"] = {"value": held_way.value, "said": held_way.said, "options": [{"value": v, "label": said} for v, said in settings.WAY.options]}
    if ret.form == "GSTR3B" and key in ("OUT", "IST"):
        why = figures.why_no_autofill(ret)
        out["autofill"] = {"label": " ".join(x for x in ("Auto-fill values based on GSTR-1 data?", figures.autofill_note(ret)) if x), "on": ret.autofill, "available": not why, "why": why}
    return reply(out)


# ---------------------------------------------------------------- settings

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

