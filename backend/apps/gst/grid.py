"""
One schedule as a table on the screen: its blocks, the columns that are needed, every line with what can be typed in it,
and the totals. And back: a line as it was typed, into the row it belongs to (entries.put).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal

from django.db import transaction
from django.db.models import BooleanField, F

from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError

from . import amend, einvoice, entries, figures, forms, hsn, kept, lists, preferences, rules, series, settings
from .models import Amending, GstCustomer, GstExemptSupply, GstHsn, GstInterState, GstItem, GstReturn, GstSupplier, PortalRow, RateLine
from .periods import MONTH, QUARTER, Period
from .reading import reading
from .sums import FORM_OF_SALES, MINUS, ZERO

SUMMED = ("amount", "quantity", "number")
TAXES = {"igst": entries.IGST, "cgst": entries.HALVES, "sgst": entries.HALVES}
LISTS = {"state": "states", "unit": "units", "rate": "rates", "item": "items", "customer": "customers", "supplier": "suppliers", "span": "spans", "period": "periods"}


def find(ret: GstReturn, key: str) -> forms.Schedule:
    found = forms.schedule(ret.form, key)
    if found is None:
        raise BusinessRuleError(f"{ret} has no schedule '{key}'.", status_code=404)
    return found


def blocks_of(sched: forms.Schedule, ret: GstReturn) -> list[forms.Grid]:
    """The blocks of a schedule on the screen. Table 3.2 is one table with a column for whom it was supplied to; the form has
    it as three blocks, so it is entered in three. So is the HSN-wise summary, in two. In Excel each stays one sheet."""
    if sched.key == "HSN" and ret.form in FORM_OF_SALES:
        one = sched.grids[0]
        columns = (*(c for c in one.columns if c.name != "supplied_to"), forms.HSN_STATUS)
        return [replace(one, key=HSN_BLOCKS[side], title=hsn.NAMES[side] if side else "", columns=columns, fixed={"supplied_to": side}, where={}) for side in hsn.sides(ret)]
    if sched.key == "HSN" and ret.form == "GSTR9":  # tables 17 and 18 are one window
        return [*sched.grids, *forms.schedule("GSTR9", "HSNI").grids]
    if sched.key == "INW_B2B":  # with and without reverse charge in one table, as it is asked for in a column
        one = sched.grids[0]
        amounts = [c for c in one.columns if not c.extra]
        return [replace(one, columns=(*amounts, forms.BY_REVERSE, *(c for c in one.columns if c.extra)), title="", ref=sched.ref, fixed={}, where={"inward_kind__in": forms.BY_REVERSE.pairs})]
    if sched.key != "IST":
        return list(sched.grids)
    one = sched.grids[0]
    columns = tuple(replace(c, label="Total Taxable Value") if c.name == "taxable_value" else c for c in one.columns if c.name != "customer_kind")
    return [replace(one, key=one.key if kind == figures.KINDS[0] else f"{one.key}_{kind}", title=INTER_STATE_BLOCKS[kind], columns=columns, fixed={"customer_kind": kind}) for kind in figures.KINDS]


INTER_STATE_BLOCKS = {"URD": "To Unregistered Persons", "COMP": "To Composition Taxable Persons", "UIN": "To UIN holders"}


HSN_BLOCKS = {"": "HSN", hsn.REGISTERED: "HSN", hsn.OTHERS: "HSN_B2C"}


def _grid(sched: forms.Schedule, key: str, ret: GstReturn) -> forms.Grid:
    found = next((g for g in (*blocks_of(sched, ret), *sched.grids) if g.key == key), None)  # the second: where the form has two tables and the screen one
    if found is None:
        raise BusinessRuleError(f"'{key}' is not a table of this schedule.")
    return found


def spans(ret: GstReturn) -> list[Period]:
    """For totals under QRMP: a month of the quarter, or the whole of it."""
    return [*Period.each(MONTH, ret.period_start, ret.period_end), ret.period] if ret.period_type == QUARTER else [ret.period]


def in_month(model, month: Period | None) -> dict:
    """Which rows a month of a quarter shows. What has no date belongs to the quarter as a whole and is always there."""
    names = {*model.KEY, *model.VALUES}
    if month is None:
        return {}
    if "doc_date" in names:
        return {"doc_date__range": (month.start, month.end)}
    return {"supply_from__gte": month.start, "supply_to__lte": month.end} if "supply_from" in names else {}


def _lines_of(grid, ret, row, columns, locked, amended: dict | None = None) -> list[dict]:
    """A row of the table for each rate. What is the same for the whole invoice is typed in the first one only."""
    can = set() if locked else set(row.editable())
    is_amendment, later = getattr(row, "is_amendment", False), (amended or {}).get(row.pk, "")
    taxes = entries.taxed_as(ret, row) if row.HAS_LINES else ""
    lines = row.all_lines() or [None]
    out = []
    for no, line in enumerate(lines, 1):
        values, editable = {}, []
        for c in columns:
            if c.name == "span":
                values[c.name] = f"{row.supply_from}|{row.supply_to}"
                allowed = "supply_from" in can and no == 1
            elif c.name == "original_period":
                values[c.name] = f"{row.original_from}|{row.original_to}" if row.original_from else ""
                allowed = "original_from" in can and no == 1
            elif c.name == "net":
                values[c.name], allowed = row.total - row.cancelled, False
            elif line is not None and c.name in entries.LINE:
                values[c.name] = getattr(line, c.name)
                allowed = "lines" in can and (c.name not in TAXES or TAXES[c.name] == taxes) and not (c.name == "cess" and taxes == entries.NO_TAX)
            else:
                values[c.name] = getattr(row, c.name, "")
                allowed = c.name in can and no == 1
            if allowed and not c.read_only:
                editable.append(c.name)
        out.append({"irn": getattr(row, "irn", ""), "irn_was": getattr(row, "irn_was", ""), "row_id": row.pk, "line_no": no if row.HAS_LINES else 0, "of": len(lines), "values": values, "editable": editable, "shade": row.shade, "state": row.portal_state, "state_label": row.get_portal_state_display(),
                    "error": row.portal_error, "can_delete": not locked and row.portal_state != "DELETE_REQUESTED", "can_keep": not locked and row.portal_state == "DELETE_REQUESTED", "minus": _minus(row),
                    "on_portal": row.on_portal, "action": "Delete" if row.portal_state == "DELETE_REQUESTED" else "", "amendment": is_amendment, "amended_in": later, "correction": getattr(row, "correction", "")})
    return out


def _minus(row) -> bool:
    return getattr(row, "note_type", None) in MINUS or getattr(row, "advance_kind", None) in MINUS


def _exempt_rows(ret, columns, locked) -> list[dict]:
    """The four rows of the matrix are always there."""
    held = {r.supply_kind: r for r in GstExemptSupply.objects.filter(ret=ret)} if ret.pk else {}
    out = []
    for kind, _ in GstExemptSupply.KINDS:
        row = held.get(kind) or GstExemptSupply(ret=ret, supply_kind=kind)
        line = _lines_of(None, ret, row, columns, locked)[0]
        line["can_delete"] = line["can_delete"] and row.pk is not None
        out.append(line)
    return out


def _state_rows(ret, kind: str, columns, locked: bool, held: list[dict]) -> list[dict]:
    """A block of table 3.2: what the sales give, to be typed over, and what was typed. Taking away a row that was typed over
    brings back the figures of the sales."""
    out = []
    for r in (x for x in held if x["customer_kind"] == kind):
        state, of = r["place_of_supply"], r["given"]
        line = _lines_of(None, ret, r["row"] or GstInterState(ret=ret, customer_kind=kind, place_of_supply=state, taxable_value=r["taxable_value"], igst=r["igst"]), columns, locked)[0]
        said = []
        if of:
            line["name"], line["editable"] = f"{kind}-{state}", [n for n in line["editable"] if n != "place_of_supply"]
            if r["row"] is None:
                line.update(can_delete=False, state_label="From GSTR-1, GSTR-1A and IFF. Type over it to have another figure here")
            elif any(of[v] != r[v] for v in ("taxable_value", "igst")):
                said.append(f"GSTR-1, GSTR-1A and IFF give Rs {rules.rupees(of['taxable_value'])} with IGST of Rs {rules.rupees(of['igst'])} for this state. Delete the row to have them again.")
        if state == ret.registration.state_code:
            said.append("This is the client's own state: a supply there is not inter-state.")
        out.append({**line, "remarks": [{"level": "warning", "text": text} for text in said]})
    return out


def _filled(ret, grid, name: str) -> bool:
    """Whether a column that is usually not shown has something in it."""
    model, mine = PortalRow.tables()[grid.table], forms.rows_of(grid, ret)
    if name == "original_state":  # filled in by itself with the State of supply of the row
        return mine.exclude(original_state="").exclude(original_state=F("place_of_supply")).exists()
    if name == "is_service":
        return False  # the HSN code says it
    if grid.table == "INW" and name in ("supplier_state", "place_of_supply"):
        return mine.exclude(**{name: ret.registration.state_code}).exists()
    if name in entries.LINE:
        return model._meta.get_field("lines").related_model.objects.filter(row__in=mine).exclude(**{name: None if name == "item_id" else 0}).exists()
    return mine.exclude(**{name: False if isinstance(model._meta.get_field(name), BooleanField) else ""}).exists()


def _columns(ret, sched, grid, held, ticks, every: bool = False) -> list[tuple[forms.Column, bool]]:
    """(column, whether it is there although the setting says it is not needed). The columns that make a row an amendment
    are at the end of the table and show when its tick is on, or when there is an amendment in it. every: also those that
    are usually out of sight."""
    out = []
    every = every or preferences.view(get_current_user())["view_goods"]
    model = PortalRow.tables()[grid.table]
    amending = f"AMEND_{sched.key}" in ticks or bool(issubclass(model, Amending) and ret.pk) and _has_amendments(ret, grid)
    for c in grid.columns:
        if c.name in forms.AMEND_COLUMNS and not amending or c.name == "span" and ret.period_type != QUARTER:
            continue
        if c.name == "supplied_to" and not rules.applies("hsn_by_customer", ret.period_end):
            continue
        if c.extra and not every and not (ret.pk and _filled(ret, grid, c.name)):
            continue
        forced = False
        if c.needs and held[c.needs].value == "no":
            forced = _has_amounts(ret, grid, c.name)
            if not forced:
                continue
        out.append((c, forced))
    return out


def _has_amendments(ret, grid) -> bool:
    model, mine = PortalRow.tables()[grid.table], forms.rows_of(grid, ret)
    return (mine.exclude(original_no="") if "original_no" in model.AMENDS_BY else mine.exclude(original_from=None)).exists()


def _has_amounts(ret, grid, name) -> bool:
    """A figure is never hidden: a column with one in it stays, whatever the setting says."""
    model, mine = PortalRow.tables()[grid.table], forms.rows_of(grid, ret)
    if grid.table == "HSN" and ret.form in FORM_OF_SALES and any(x.get(name) for x in hsn.from_invoices(ret)[0]):
        return True
    if name in RateLine.AMOUNTS and model.HAS_LINES:
        return model._meta.get_field("lines").related_model.objects.filter(row__in=mine).exclude(**{name: 0}).exists()
    return mine.exclude(**{name: False if name in ("reverse_charge", "igst_same_state") else 0}).exists()


def _choices(grid, column) -> list[dict]:
    return [{"value": v, "label": said} for v, said in forms.kinds_of(grid, column)]


def _column(grid, c) -> dict:
    """A column as the screen gets it."""
    out = {"name": c.name, "label": c.label, "kind": c.kind, "hint": c.hint, "of_line": c.of_line, "read_only": c.read_only}
    if c.ask:
        out["ask"] = True
    if c.kind in ("choice", "action"):
        out["options"] = lists.options(lists.ACTION) if c.kind == "action" else _choices(grid, c)
    return {**out, **({"extra": True} if c.extra else {}), **({"over": c.over} if c.over else {})}


def _list(name: str, ret: GstReturn):
    client = ret.registration.client_id
    if name == "states":
        return lists.options(lists.STATE)
    if name == "rates":
        return rules.rate_choices(ret.period_end)
    if name == "units":
        return lists.options(lists.UNIT, ret.period_start, ret.period_end)
    if name == "items":
        return [{"value": i.id, "label": i.description, "hsn": i.hsn_code, "unit": i.uqc, "rate": i.gst_rate.normalize(), "is_service": i.is_service} for i in GstItem.objects.filter(client=client)]
    if name == "spans":
        return [{"value": f"{p.start}|{p.end}", "label": p.label} for p in spans(ret)]
    if name == "periods":  # what an amendment of B2C (others), of advances or of an operator can be for
        return [{"value": f"{p.start}|{p.end}", "label": amend.short(p.start, p.end), "long": p.label} for p in amend.periods(ret)]
    model = {"customers": GstCustomer, "suppliers": GstSupplier}[name]
    return [{"value": p.gstin, "label": p.name, "city": p.city, "state": p.state_code} for p in model.objects.filter(client=client)]


def payload(ret: GstReturn, key: str, month: Period | None = None) -> dict:
    """The whole schedule. month: only what belongs to that month of a quarter."""
    with reading():
        return _payload(ret, key, month)


def _payload(ret, key, month) -> dict:
    from .intake.workbook import FORMS as EXCEL_FORMS, SHEET  # late: the workbook is made with this module
    sched, lock = find(ret, key), ret.lock()
    held = settings.shown(ret.firm_id, ret.registration.client_id, ret)
    ticks = set(chosen(ret))
    blocks, lists, notes = [], {}, [*sched.notes]
    states = figures.states_of(ret) if key == "IST" else []
    for g in blocks_of(sched, ret):
        columns = _columns(ret, sched, g, held, ticks)
        cols = [c for c, _ in columns]
        if key == "IST":
            rows = _state_rows(ret, g.fixed["customer_kind"], cols, bool(lock), states)
        elif g.table == "NIL":
            rows = _exempt_rows(ret, cols, bool(lock))
        else:
            mine = forms.rows_of(g, ret).filter(**in_month(PortalRow.tables()[g.table], month))
            mine = list(mine.prefetch_related("lines") if PortalRow.tables()[g.table].HAS_LINES else mine)
            later = amend.amended_in(mine) if ret.filed_on else {}
            rows = [line for row in mine for line in _lines_of(g, ret, row, cols, bool(lock), later)]
            if key == "HSN" and ret.form in FORM_OF_SALES:
                rows = _with_status(ret, g.fixed["supplied_to"], cols, rows)
        total = {c.name: sum(((-1 if r["minus"] else 1) * Decimal(r["values"][c.name] or 0) for r in rows if c.of_line or r["line_no"] < 2), ZERO) for c in cols if c.kind in SUMMED and c.name != "quantity"}
        for c in cols:
            if c.kind in LISTS and LISTS[c.kind] not in lists:
                lists[LISTS[c.kind]] = _list(LISTS[c.kind], ret)
        if "periods" in lists:  # a row of before whose period is not offered any more still says which one it is
            known = {o["value"] for o in lists["periods"]}
            lists["periods"] += [{"value": v, "label": amend.short(*map(dt.date.fromisoformat, v.split("|")))} for v in dict.fromkeys(r["values"].get("original_period") for r in rows) if v and v not in known]
        more = {"compare": _against(ret, g.fixed["supplied_to"])} if key == "HSN" and ret.form in FORM_OF_SALES else {}
        said = [f"{c.label}: shown because there are amounts in it. The {held[c.needs].said} says it is not applicable." for c, forced in columns if forced]
        blocks.append({**more, "key": g.key, "table": g.table, "title": g.heading, "ref": g.ref or sched.ref, "rows": rows, "total": total if rows and (len(rows) > 1 or key != "IST" or g.fixed["customer_kind"] == figures.KINDS[0]) else None, "excel": ret.form in EXCEL_FORMS and g.key in SHEET, "can_add": not lock and g.table != "NIL", "notes": said, "invoices": g.table in entries.WHAT, "amends": f"AMEND_{sched.key}" in ticks and g.table,
                       "can_amend": not lock and f"AMEND_{sched.key}" in ticks,
                       "columns": [_column(g, c) for c in cols],
                       "start": {**{c.name: _choices(g, c)[0]["value"] for c in cols if c.kind == "choice" and not c.read_only and not c.ask}, **({"span": f"{(month or ret.period).start}|{(month or ret.period).end}"} if any(c.name == "span" for c in cols) else {})}})
    if not lock and any(b.get("compare", {}).get("rest") for b in blocks):  # what is missing is entered as one of these
        lists["items"] = _list("items", ret)
    hidden = [r for r in settings.shown_json(held) if r["value"] == "no"]
    first = key not in ("HSN", "DOC", "ECO", "IST") and einvoice.to_fetch(ret)
    if first:
        notes.insert(0, "This GSTIN is under e-invoicing: the portal enters the invoices with an IRN by itself. Fetch what the portal holds first, then enter only what is missing.")
    out = {"to_fetch": first, "key": key, "label": forms.label(ret.form, key, ret.period), "ref": sched.ref, "return": ret.id, "client": ret.registration.client_id, "form": ret.form, "period": ret.period.label, "month": month.label if month else "", "lock": lock, "last": ret.period_end, "blocks": blocks, "lists": lists, "notes": notes, "hidden": hidden}
    if month:
        out["notes"].insert(0, f"Rows of {month.end:%B}. They belong to {ret}, which is entered against {ret.period.entered_against}.")
    if key == "HSN":
        out["summary"] = _summary(ret)
    if key == "DOC" and not lock:
        out["series"] = {"suggested": series.suggested(ret), "remarks": [{"level": level, "text": text} for level, text in series.remarks(ret)]}
    if key == "IST":
        fixed = figures.states_fixed(ret)
        out["read_only"] = "This table cannot be edited on the website. Import GSTR-3B for the figures the website has worked out. To modify them, file GSTR-1A."
        out["notes"].insert(0, f"{figures._fixed_note(ret, '3.2')} What is typed here is for checking only: it is never put in the file for the portal." if fixed else "Filled in from GSTR-1, GSTR-1A and IFF where they are here. A figure that is typed holds." if states else
                            "Kept here for checking. The portal takes these figures from GSTR-1 by itself.")
    return out


def _with_status(ret, side: str, cols, typed: list[dict]) -> list[dict]:
    """The lines from the invoices above those typed here, each with whether it is valid."""
    given = [{"row_id": None, "line_no": 0, "of": 1, "values": {c.name: x.get(c.name) for c in cols if c.name != "hsn_status"}, "editable": [], "shade": "white", "state": "", "state_label": "", "error": "", "can_delete": False, "can_keep": False,
              "minus": False, "given": True} | {"_": x} for x in hsn.from_invoices(ret)[0] if x["supplied_to"] == side]
    rows = [*given, *typed]
    held = {r.pk: r for r in GstHsn.objects.filter(ret=ret, supplied_to=side)} if typed else {}
    lines = [x.pop("_", None) or {n: getattr(held[x["row_id"]], n) for n in ("supplied_to", "hsn_code", "uqc", "gst_rate", "is_service")} for x in rows]
    for row, wrong in zip(rows, hsn.status(ret, lines), strict=True):
        row["values"]["hsn_status"], row["invalid"] = " ".join(wrong) or "Valid", bool(wrong)
    return rows


def _against(ret, side: str) -> dict:
    """The foot of a block: what the tables of the return have, and what of it the summary lacks. At each rate the goods or
    services of the master that have it: what was sold at a total is named with one of them."""
    found = hsn.compare(ret)[side]
    items = list(GstItem.objects.filter(client=ret.registration.client_id)) if found["rest"] else []
    return {**found, "side": side, "rest": [{**x, "items": [i.id for i in items if i.gst_rate == x["gst_rate"]]} for x in found["rest"]]}


def _summary(ret) -> dict:
    if ret.form == "GSTR9":
        return _summary_of_year(ret)
    lines, without = hsn.from_invoices(ret)  # the lines themselves are rows of the blocks
    need, rest = hsn.digits_needed(ret), hsn.difference(ret)
    short = sorted({x["hsn_code"] for x in lines if len(x["hsn_code"]) < need.digits})
    return {"without": without, "difference": rest, "digits": need.digits, "digits_known": need.known, "digits_why": need.why, "short": short,
            "portal_text": "The portal fills the description from the HSN code and discards what is entered. There is no need to spend time on it."}


def _summary_of_year(ret) -> dict:
    """The annual return has no invoices of its own: its summary is held against the turnover of table 5N."""
    from . import annual
    need, codes = hsn.digits_needed(ret), list(GstHsn.objects.filter(ret=ret, supplied_to="").values_list("hsn_code", "taxable_value"))
    return {"without": 0, "difference": annual.work(ret).table["5N"]["value"] - sum(v for _, v in codes), "digits": need.digits, "digits_known": need.known, "digits_why": need.why,
            "short": sorted({c for c, _ in codes if len(c) < need.digits}), "portal_text": ""}


# ---------------------------------------------------------------- which schedules are shown

FIRST_SHOWN = ("B2B", "HSN", "DOC")


CHOSEN = ("GSTR1", "IFF", "GSTR1A", "GSTR4")  # with a list of tables to tick on the screen. GSTR-9 has one too: annual_screen.overview


def all_keys(form: str, start=None) -> list[str]:
    """start: the first day of the period, for the annual forms, whose tables differ from year to year."""
    if form in ("GSTR9", "GSTR9C"):
        from . import annual  # late: it is made with this module
        return [s.key for s in annual.schedules(form, start)]
    return [*(s.key for s in forms.OF_FORM.get(form, [])), *(k for k, *_ in forms.FIXED.get(form, []) if form == "GSTR4")]


def picked(form: str, stored: list | None) -> list[str]:
    """Nothing chosen yet: GSTR-1 begins with the three tables nearly everybody has, and the others are picked; a table with
    rows is always there (screens._schedules). GSTR-1A begins with the same three, and has the columns for amendments from the
    start, because it is there for those. IFF has few enough tables to show them all. "AMEND" is the one tick there was at
    first."""
    if form in ("GSTR9", "GSTR9C"):
        return stored or []  # which of these are shown is with the annual forms: annual_screen.overview
    keys = all_keys(form)
    if form == "GSTR1A" and stored is None:
        return [k for k in keys if k in FIRST_SHOWN or k in forms.AMEND_TICKS]
    if form == "GSTR1" and stored is None:
        return [k for k in keys if k in FIRST_SHOWN]
    return [k for k in keys if k not in forms.AMEND_TICKS] if stored is None else [k for k in keys if k in stored or k in forms.AMEND_TICKS and "AMEND" in stored]


def chosen(ret: GstReturn) -> list[str]:
    return picked(ret.form, ret.schedules)


# ---------------------------------------------------------------- a line as it was typed

def _read(ret, grid, values: dict, row: PortalRow | None = None) -> dict:
    new = row is None
    names = {c.name: c for c in grid.columns}
    stray = set(values) - set(names)
    if stray:
        raise BusinessRuleError(f"Not a column of this table: {', '.join(sorted(stray))}.")
    out = {k: v for k, v in values.items() if k not in ("span", "net", "original_period")}
    typed = [names[k].label for k in out if names[k].read_only and k != "supply_kind"]
    if typed:
        raise BusinessRuleError(f"{', '.join(typed)}: nothing is entered here.")
    if "original_period" in values:
        out["original_from"], _, out["original_to"] = str(values["original_period"] or "").partition("|")
        out["original_from"], out["original_to"] = out["original_from"] or None, out["original_to"] or None
        if "original_state" in names and "original_state" not in values:  # the state it was filed for, unless another one is given
            state = values.get("place_of_supply") or getattr(row, "place_of_supply", "")
            out["original_state"] = state if out["original_from"] else ""
    if values.get("span"):
        out["supply_from"], _, out["supply_to"] = str(values["span"]).partition("|")
        if (out["supply_from"], out["supply_to"]) not in {(str(p.start), str(p.end)) for p in spans(ret)}:
            raise BusinessRuleError("Month: choose from the list.")
    for name, column in names.items():
        if column.kind == "choice" and name in out and out[name] not in dict(forms.kinds_of(grid, column)):
            raise BusinessRuleError(f"{column.label}: '{out[name]}' is not in the list. Choose from the list." if out[name] else f"{column.label}: choose from the list.", code="not_in_list")
        if column.ask and new and out.get(name) in (None, ""):
            raise BusinessRuleError(f"{column.label}: choose from the list.", code="not_answered")
        if column.kind == "choice" and new and not column.read_only and out.get(name) in (None, "") and grid.table != "HSN":
            out[name] = forms.kinds_of(grid, column)[0][0]
    if "ecom_gstin__gt" in grid.where and (new or "ecom_gstin" in out) and not out.get("ecom_gstin"):
        raise BusinessRuleError("E-com GSTIN is missing: whose platform was it sold through?")
    return {**out, **grid.fixed} if new else out


def put(ret: GstReturn, key: str, grid_key: str, values: dict, row_id: int | None = None, line_no: int = 0, month: Period | None = None, anyway: bool = False) -> dict:
    grid = _grid(find(ret, key), grid_key, ret)
    row = _row(ret, grid, row_id)
    if row is None and key == "IST":  # typed over what the sales give: it may have been typed over before
        row = forms.rows_of(grid, ret).filter(place_of_supply=values.get("place_of_supply") or "").first() if values.get("over") else None
        values = {k: v for k, v in values.items() if k != "over"}
    if row is None:
        einvoice.fetched_first(ret, [grid.table], anyway)
    about = einvoice.warning(row) if row is not None else []
    row, line_no, warnings = entries.put(ret, grid.table, _read(ret, grid, values, row), row, line_no)
    day = getattr(row, "doc_date", None)
    if month and day and not month.holds(day):
        warnings.append(f"It is dated {day:%d-%m-%Y}, so it is not among the rows of {month.end:%B}. It is in {ret} all the same.")
    return {"row_id": row.pk, "line_no": line_no, "warnings": [*about, *warnings]}


def _row(ret, grid, row_id):
    if row_id is None:
        return None
    row = forms.rows_of(grid, ret).filter(pk=row_id).first()
    if row is None:
        raise BusinessRuleError("This row is not in the table any more. Open the schedule again.", status_code=404)
    return row


@transaction.atomic
def take_away(ret: GstReturn, key: str, grid_key: str, row_id: int, line_no: int) -> dict:
    """One line, and with the last one the row. A row that is only here is gone, and a record of it is kept: the screen
    says so in a line (a set of rows, and anything the portal had, is opened: take_away_many, services._enter_result)."""
    row = _row(ret, _grid(find(ret, key), grid_key, ret), row_id)
    with kept.one_record(ret, "Deleted by hand.", seen=True) as box:
        left = entries.take_away(row, line_no)
    return {"deleted": int(left is None), "marked": int(left is not None and left.portal_state == "DELETE_REQUESTED"), "kept": box["kept"].id if box["kept"] else None}


@transaction.atomic
def take_away_many(ret: GstReturn, key: str, grid_key: str, row_ids: list) -> dict:
    """Several rows with one confirmation. What is only here is deleted, and one record of all of it is kept; what the
    portal has is marked Action = Delete and stays until the portal confirms."""
    grid = _grid(find(ret, key), grid_key, ret)
    rows = [_row(ret, grid, int(pk)) for pk in dict.fromkeys(row_ids)]
    if not rows:
        raise BusinessRuleError("Select the rows first.")
    ret.hold_open()
    done = {"deleted": 0, "marked": 0, "kept": None}
    with kept.one_record(ret, "Deleted by hand, several rows at once.") as box:
        for row in rows:
            if row.portal_state == "DELETE_REQUESTED":
                continue
            row.remove()
            done["deleted" if row.pk is None else "marked"] += 1
    done["kept"] = box["kept"].id if box["kept"] else None
    return done


def keep(ret: GstReturn, key: str, grid_key: str, row_id: int):
    _row(ret, _grid(find(ret, key), grid_key, ret), row_id).keep_after_all()


def known(ret: GstReturn, key: str, grid_key: str, data: dict) -> dict:
    """What a repeated number brings with it: everything of the invoice except what differs by rate."""
    grid = _grid(find(ret, key), grid_key, ret)
    if grid.table not in entries.WHAT or not str(data.get("doc_no") or "").strip():
        return {"found": False}
    row = entries.there(ret, grid.table, {k: v for k, v in data.items() if k in ("doc_no", "counterparty_gstin")})
    if row is None or not forms.rows_of(grid, ret).filter(pk=row.pk).exists():
        return {"found": False}
    values = {c.name: getattr(row, c.name) for c in grid.columns if not c.of_line and not c.read_only and hasattr(row, c.name)}
    return {"found": True, "row_id": row.pk, "values": values, "rates": [x.gst_rate.normalize() for x in row.lines.all()]}


def month_of(ret: GstReturn, value) -> Period | None:
    """?month=2026-10-01, for a quarterly return only."""
    if not value or ret.period_type != QUARTER:
        return None
    try:
        month = Period.containing(MONTH, dt.date.fromisoformat(str(value)))
    except ValueError:
        raise BusinessRuleError("month: write the date as YYYY-MM-DD.") from None
    return month if ret.period.holds(month.start) else None
