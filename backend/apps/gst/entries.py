"""
Entering figures in a return: rows, their lines, and cells the portal worked out.

What may be changed is decided in the models (PortalRow.save, GstReturn.hold_open). Here the input is read and checked.
"""
from __future__ import annotations

import datetime as dt
import re
from copy import copy
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import CharField, Value, fields
from django.utils import timezone

from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError
from apps.core.validators import is_valid_pan, normalise_pan

from . import amend, history, hsn_list, links, lists, preferences, rules, series
from . import gstin as gst_number
from .models import (DELETING, EDITED, WITH_TAX, WITHOUT_TAX, Amending, GstCell, GstCellRule, GstCustomer, GstItem, GstReturn, GstState, GstSupplier, PortalRow, RateLine)
from .reading import once
from .tax import Rate

OUTSIDE_INDIA = "96"

DOC_NO = re.compile(r"^[A-Z0-9/-]{1,16}$")
PORT = re.compile(r"^[A-Z0-9]{6}$")
HSN = re.compile(r"^[0-9]{2}([0-9]{2}){0,3}$")
RATES = ("gst_rate", "cess_rate", "state_cess_rate", "cess_per_unit", "quantity", "taxable_value")
LINE = ("item_id", *RATES, *RateLine.AMOUNTS)
AS_TYPED = ("counterparty_name", "description")  # every other text is kept in capitals
IGST, HALVES, NO_TAX = "IGST", "HALVES", "NO_TAX"
TO_REGISTERED = ("B2B", "CDNR")  # sales to registered customers need the full HSN code
TOO_LARGE = Decimal(10) ** 14  # rupees: more is a slip of the keyboard, and with tax and other lines it would not fit
UNWRITABLE = re.compile("[\x00-\x08\x0e-\x1f\x7f\ud800-\udfff]")  # what no keyboard types and the database refuses
WHAT = {"B2B": "Invoice", "B2CL": "Invoice", "EXP": "Invoice", "CDNR": "Note", "CDNUR": "Note"}  # tables with one row for a document


def _number(value, name: str) -> Decimal:
    try:
        n = Decimal(str(value if value not in (None, "") else 0))
    except InvalidOperation:
        n = Decimal("NaN")
    if not n.is_finite():
        raise BusinessRuleError(f"{name}: '{value}' is not a number.")
    if abs(n) >= TOO_LARGE:
        raise BusinessRuleError(f"{name}: this number is too large.")
    return n


def _fits(n: Decimal, column, said: str) -> Decimal:
    if abs(n) >= Decimal(10) ** (column.max_digits - column.decimal_places):
        raise BusinessRuleError(f"{said}: {n:f} is too large.")
    return n.quantize(Decimal(1).scaleb(-column.decimal_places))


def writable(value) -> str:
    return UNWRITABLE.sub(" ", str(value if value is not None else ""))


def _day(value, name: str) -> dt.date:
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value or ""))
    except ValueError:
        raise BusinessRuleError(f"{name}: '{value}' is not a date." if value else f"{name} is missing.") from None


def _yes(value) -> bool:
    return value is True or str(value).lower() in ("true", "yes", "1")


def label(model, name: str) -> str:
    """The name of a column as the screens write it."""
    from .forms import column_label
    return model.KEY_NAMES.get(name) or column_label(model.TABLE, name)


def table(code: str) -> type[PortalRow]:
    found = PortalRow.tables().get(code)
    if found is None:
        raise BusinessRuleError(f"'{code}' is not a table of this return.")
    return found


def _set(row: PortalRow, data: dict):
    """Reads what was entered into the row, each column by its kind."""
    model = type(row)
    stray = set(data) - set(model.names())
    if stray:
        raise BusinessRuleError(f"Not a column of this table: {', '.join(sorted(stray))}.")
    for name, value in data.items():
        column, said = model._meta.get_field(name), label(model, name)
        if isinstance(column, fields.DateField):
            value = None if column.null and value in (None, "") else _day(value, said)
        elif isinstance(column, fields.BooleanField):
            value = _yes(value)
        elif isinstance(column, fields.DecimalField):
            value = _fits(_number(value, said), column, said)
        elif isinstance(column, fields.IntegerField):
            value = _number(value, said)
            if value != int(value) or value < 0:
                raise BusinessRuleError(f"{said}: a whole number.")
            if value >= Decimal(10) ** 9:
                raise BusinessRuleError(f"{said}: this number is too large.")
            value = int(value)
        else:
            value = writable(value).strip()
            value = value if name in AS_TYPED else value.upper()
            if (known := lists.of_field(column)) and value not in dict(known) and not (column.blank and not value):
                raise BusinessRuleError(f"{said}: '{value}' is not in the list. Choose from the list." if value else f"{said}: choose from the list.", code="not_in_list")
            if len(value) > column.max_length and name not in ("place_of_supply", "supplier_state"):  # a wrong state is said as such
                raise BusinessRuleError(f"{said}: up to {column.max_length} characters.")
        setattr(row, name, value)


def _complete(ret: GstReturn, row: PortalRow):
    """What follows from the rest: name and state from the GSTIN, the period from the return."""
    seller, model = ret.registration, type(row)
    has = {*model.KEY, *model.VALUES}
    number = getattr(row, "counterparty_gstin", "") if "counterparty_gstin" in has else ""
    if number and not gst_number.problem(number, customer=row.TABLE != "INW"):
        if not row.counterparty_name and preferences.fills():
            kind = GstSupplier if row.TABLE == "INW" else GstCustomer
            row.counterparty_name = once(("party", kind, seller.client_id), lambda: dict(kind.objects.filter(client=seller.client_id).values_list("gstin", "name"))).get(number, "")
        if row.TABLE == "INW":
            row.supplier_state = gst_number.state_of(number)
        elif not row.place_of_supply and preferences.fills():
            row.place_of_supply = gst_number.state_of(number)
    if row.TABLE == "INW":
        row.place_of_supply = row.place_of_supply or seller.state_code
        row.supplier_state = OUTSIDE_INDIA if row.inward_kind == "IMPS" else row.supplier_state or seller.state_code
    if row.TABLE == "CDNUR" and row.note_on != "B2CL":
        row.place_of_supply = OUTSIDE_INDIA
    if "supply_from" in has and row.supply_from is None:
        row.supply_from, row.supply_to = ret.period_start, ret.period_end


def taxed_as(ret: GstReturn, row: PortalRow) -> str:
    """Which taxes a row carries. The state of supply decides; a declared exception on the row comes before it."""
    kinds = {getattr(row, name, "") for name in ("supply_type", "export_type", "note_on")}
    if kinds & set(WITHOUT_TAX) or getattr(row, "inward_kind", "") == "URDN":  # bought from somebody who charges no tax, and the client pays none
        return NO_TAX
    if row.TABLE in ("B2CL", "CDNUR", "EXP") or kinds & set(WITH_TAX) or getattr(row, "igst_same_state", False):
        return IGST
    own = row.supplier_state if row.TABLE == "INW" else ret.registration.state_code
    return HALVES if row.place_of_supply == own else IGST


def save_row(ret: GstReturn, code: str, data: dict, row: PortalRow | None = None) -> tuple[PortalRow, list[str]]:
    """Enters or changes one row with its lines. Returns it with what should be looked at; only what cannot be right is refused."""
    model = table(code)
    row = row or model(ret=ret)
    _set(row, {k: v for k, v in data.items() if k != "lines" or not model.HAS_LINES})
    _complete(ret, row)
    warnings = _check(ret, row)
    if isinstance(row, Amending):
        warnings += amend.link(ret, row)
    try:
        with transaction.atomic():
            row.save()
            if model.HAS_LINES and "lines" in data:
                lines, about = _lines(ret, row, data["lines"] or [])
                warnings += about
                row.set_lines(lines)
    except IntegrityError as exc:
        if "once_per_return" not in str(exc):
            raise
        raise BusinessRuleError(f"{said_key(row)} is in this return already.", code="twice") from None
    return row, warnings


def examine(ret: GstReturn, code: str, data: dict) -> tuple[PortalRow, list[dict], list[str]]:
    """What save_row() would make of it, without saving: for data that is still on its way in. Refuses what save_row() refuses."""
    model = table(code)
    row = model(ret=ret)
    _set(row, {k: v for k, v in data.items() if k != "lines"})
    _complete(ret, row)
    warnings = _check(ret, row)
    lines = []
    if model.HAS_LINES:
        lines, about = _lines(ret, row, data.get("lines") or [])
        warnings += about
        if "invoice_value" in model.VALUES and data.get("invoice_value") in (None, ""):
            row.invoice_value = _total(row, lines)
    return row, lines, warnings


def said_key(row: PortalRow) -> str:
    """The key of a row in words, for a message."""
    if row.TABLE in WHAT:
        return row.key_text
    shown = []
    for name in row.KEY:
        value = getattr(row, name)
        if name in ("supply_from", "supply_to") or value in ("", None):
            continue
        if name in ("place_of_supply", "supplier_state"):
            value = GstState.objects.filter(code=value).values_list("name", flat=True).last() or value
        elif name == "gst_rate":
            value = f"{value.normalize():f}%"
        elif lists.of_field(type(row)._meta.get_field(name)):
            value = getattr(row, f"get_{name}_display")()
        shown.append(str(value))
    return " / ".join(shown)


# ---------------------------------------------------------------- what cannot be right, and what should be looked at

def _state(row, name: str, on: dt.date) -> list[str]:
    """In the list of states, or outside India. A territory that was merged is taken with a warning: the supply may be older."""
    code, said = getattr(row, name), label(type(row), name)
    if not code:
        raise BusinessRuleError(f"{said} is missing.")
    return state_there(code, on, said)


def state_there(code: str, on: dt.date, said: str = "State of supply") -> list[str]:
    if not lists.has(lists.STATE, code):
        if code not in {s.code for s in rules.states(on)}:  # outside India, or the Centre: the portal has a code for them, the dropdown does not
            lists.must_have(lists.STATE, code, said)
        return []
    last = lists.ended(lists.STATE, code, on)
    return [f"{said}: {lists.said(lists.STATE, code)} is there for supplies up to {last:%d-%m-%Y} only."] if last else []


def _check(ret, row) -> list[str]:
    period, warnings = ret.period, []
    has = {*row.KEY, *row.VALUES}
    if row.TABLE in WHAT:
        warnings += _check_document(ret, row)
    if "counterparty_gstin" in has and (row.TABLE != "INW" or row.inward_kind in ("B2B", "B2BR")):
        wrong = gst_number.problem(row.counterparty_gstin, customer=row.TABLE != "INW") if row.counterparty_gstin else f"{label(type(row), 'counterparty_gstin')} is missing."
        if wrong:
            raise BusinessRuleError(wrong)
        if row.counterparty_gstin == ret.registration.gstin:
            raise BusinessRuleError(f"{label(type(row), 'counterparty_gstin')}: this is the client's own.")
    if getattr(row, "ecom_gstin", ""):
        wrong = gst_number.problem(row.ecom_gstin, operator=True)
        if wrong:
            raise BusinessRuleError(f"E-com GSTIN: {wrong}")
    if row.TABLE == "ECO":
        _check_operator(ret, row)
    if "place_of_supply" in has:
        warnings += _state(row, "place_of_supply", getattr(row, "original_to", None) or getattr(row, "original_date", None) or getattr(row, "doc_date", None) or period.start)
    if row.TABLE == "INW":
        warnings += _state(row, "supplier_state", period.start)
    if getattr(row, "igst_same_state", False) and row.place_of_supply != ret.registration.state_code:
        row.igst_same_state = False
        warnings.append("The supply is inter-state, so IGST applies without the declaration. It was set back to No.")
    if "supply_from" in has and not (period.start <= row.supply_from <= row.supply_to <= period.end):
        raise BusinessRuleError(f"Period: within {period.label}.")
    special = {"B2CL": _check_large, "EXP": _check_export, "HSN": _check_hsn, "DOC": _check_series, "IST": _check_inter_state, "INW": _check_inward, "CDNR": links.check, "CDNUR": links.check}.get(row.TABLE)
    return warnings + (special(ret, row) if special else [])


def _check_operator(ret, row):
    if not rules.applies("operator_table", ret.period_end):
        raise BusinessRuleError(f"Supplies through E-commerce operator: the form for {ret.period.label} has no such table.")
    wrong = gst_number.problem(row.operator_gstin, operator=True) if row.operator_gstin else "it is missing."
    if wrong:
        raise BusinessRuleError(f"{label(type(row), 'operator_gstin')}: {wrong}")
    if row.operator_gstin == ret.registration.gstin:
        raise BusinessRuleError(f"{label(type(row), 'operator_gstin')}: this is the client's own. This table is for sales through somebody else's platform.")
    if row.cgst != row.sgst:
        raise BusinessRuleError("Central Tax and State Tax are equal halves.")


def _check_document(ret, row) -> list[str]:
    what, period, warnings = WHAT[row.TABLE], ret.period, []
    if not DOC_NO.match(row.doc_no):
        raise BusinessRuleError(f"{what} No.: up to 16 letters, digits, / and -.")
    if row.doc_date is None or row.doc_date > period.end:
        raise BusinessRuleError(f"{what} Date: on or before {period.end:%d-%m-%Y}, the end of this return's period." if row.doc_date else f"{what} Date is missing.")
    if row.doc_date < period.start and not row.is_amendment:
        warnings.append(f"{what} {row.doc_no} is dated {row.doc_date:%d-%m-%Y}, before {period.label}. That is right only if it was left out of its own return.")
    for other in history.used_before(ret.registration, row.doc_no, row.doc_date, but_not=row.pk, table=row.TABLE):
        if history.same_document(row, other):
            continue
        if other.ret_id != ret.id or type(other) is not type(row) or getattr(other, "counterparty_gstin", "") != getattr(row, "counterparty_gstin", ""):
            warnings.append(f"{what} No. {row.doc_no} is used already in {other.ret}, dated {other.doc_date:%d-%m-%Y}. The portal takes a number only once in a financial year.")
    return warnings


def _check_large(ret, row) -> list[str]:
    inter_state = row.place_of_supply != ret.registration.state_code
    if row.is_amendment and inter_state:  # it was filed here, so it is amended here: also down to a smaller value, or to nothing
        return []
    if not rules.is_b2c_large(row.invoice_value, inter_state, row.doc_date):
        why = f"its value is not above Rs {rules.rupees(rules.value('b2cl_threshold', row.doc_date))}, the limit on {row.doc_date:%d-%m-%Y}" if inter_state else "it is within the state"
        raise BusinessRuleError(f"Invoice {row.doc_no} does not belong here: {why}. Add it to B2C (others).", code="not_large")
    return []


def _check_export(ret, row) -> list[str]:
    if row.port_code and not PORT.match(row.port_code):
        raise BusinessRuleError("Port code: 6 letters and digits.")
    if bool(row.shipping_bill_no) != bool(row.shipping_bill_date):
        raise BusinessRuleError("Shipping bill: enter its number and its date, or neither.")
    return []


def _check_hsn(ret, row) -> list[str]:
    from .hsn import digits_needed
    if not HSN.match(row.hsn_code):
        raise BusinessRuleError("HSN: 2, 4, 6 or 8 digits.")
    if ret.form == "GSTR9":
        return _check_hsn_of_year(ret, row)
    apart = rules.applies("hsn_by_customer", ret.period_end)
    if apart and not row.supplied_to:
        raise BusinessRuleError("Supplies to: from this period on the summary is split. Choose registered customers or consumers.")
    if not apart:
        row.supplied_to = ""
    row.is_service = row.hsn_code.startswith(hsn_list.SERVICES)  # the code says it: it is not asked for
    need = digits_needed(ret)
    if len(row.hsn_code) < need.digits:
        raise BusinessRuleError(f"HSN {row.hsn_code}: at least {need.digits} digits. {need.why}", code="hsn_digits")
    _unit_of(row)
    return _not_listed(row)


def _check_hsn_of_year(ret, row) -> list[str]:
    """The annual return has inward supplies too, and no split of the others. So a short code is not refused: it can be a sale
    to a consumer, for whom fewer digits will do."""
    from .hsn import digits_needed
    _unit_of(row)
    need = digits_needed(ret)
    if row.supplied_to:
        return _not_listed(row)
    return [*([f"HSN {row.hsn_code}: {need.digits} digits are needed, except for sales to consumers. {need.why}"] if len(row.hsn_code) < need.digits else []), *_not_listed(row)]


def _not_listed(row) -> list[str]:
    said = hsn_list.warning(row.hsn_code)
    return [said] if said else []


def _unit_of(row):
    """Goods have a unit, services have neither unit nor quantity."""
    if row.is_service:
        row.uqc, row.quantity = "", Decimal(0)
    elif row.uqc not in lists.values(lists.UNIT):
        raise BusinessRuleError("Unit of measurement is needed for goods. Choose it from the list.")
    if row.cgst != row.sgst:
        raise BusinessRuleError("Central Tax and State Tax are equal halves.")


def _check_series(ret, row) -> list[str]:
    for name in ("from_no", "to_no"):
        if not DOC_NO.match(getattr(row, name)):
            raise BusinessRuleError(f"{label(type(row), name)}: up to 16 letters, digits, / and -.")
    count = series.span(row)
    if count and row.total != count:
        old = type(row).objects.filter(pk=row.pk).first() if row.pk else None
        if not row.total or old and old.total == row.total == series.span(old) and (old.from_no, old.to_no) != (row.from_no, row.to_no):
            row.total = count  # not typed, or worked out from the numbers before they were changed
    if row.total < 1:
        raise BusinessRuleError("Total count: at least one document. It is worked out by itself when Sl. No. From and To are of one series.")
    if row.cancelled > row.total:
        raise BusinessRuleError("Cancelled: not more than the total count.")
    return []


def _check_inter_state(ret, row) -> list[str]:
    if row.place_of_supply == ret.registration.state_code:
        return [f"{lists.said(lists.STATE, row.place_of_supply)} is the client's own state: a supply there is not inter-state."]
    return []


def _check_inward(ret, row) -> list[str]:
    if row.inward_kind in ("URD", "URDN"):
        if not row.counterparty_name:
            raise BusinessRuleError("Supplier Name: enter the name.")
        row.counterparty_pan = normalise_pan(row.counterparty_pan)
        if row.counterparty_pan and not is_valid_pan(row.counterparty_pan):
            raise BusinessRuleError(f"PAN: '{row.counterparty_pan}' is not a PAN. It has five letters, four digits and a letter.", code="pan")
    return []


# ---------------------------------------------------------------- the lines: one for each rate of tax

def _item(ret, value) -> GstItem | None:
    if value in (None, ""):
        return None
    found = GstItem.objects.filter(client=ret.registration.client_id, pk=value if str(value).isdigit() else 0).first()
    if found is None:
        raise BusinessRuleError("Goods / service: choose from the master.")
    return found


def _lines(ret, row, lines) -> tuple[list[dict], list[str]]:
    """Reads the lines and works out the tax of each. An amount that is given is kept: an invoice may round differently."""
    # the rate goes by the day of the document; an amendment keeps the rates of the day of its original
    on = next((d for d in (getattr(row, name, None) for name in ("original_date", "original_to", "doc_date", "supply_to")) if d), ret.period_end)
    known, out, warnings = lists.rates(on), [], []
    columns = {f.name: f for f in RateLine._meta.local_fields if hasattr(f, "decimal_places")}
    taxes, need, fills = taxed_as(ret, row), None, preferences.fills_tax(ret)
    for given in lines:
        stray = set(given) - {*LINE, "id"}
        if stray:
            raise BusinessRuleError(f"Not a column of a line: {', '.join(sorted(stray))}.")
        item = _item(ret, given.get("item_id"))
        if item:  # the rate comes from the goods, unless the invoice says otherwise
            given = {**{r: getattr(item, r) for r in ("gst_rate", "cess_rate", "state_cess_rate", "cess_per_unit")}, **{k: v for k, v in given.items() if v not in (None, "")}}
            if row.TABLE in TO_REGISTERED:
                from .hsn import digits_needed
                need = need or digits_needed(ret)
                if len(item.hsn_code) < need.digits:
                    raise BusinessRuleError(f"{item.description}: its HSN {item.hsn_code} has {len(item.hsn_code)} digits; a sale to a registered customer needs {need.digits}. {need.why} Correct it in the master.", code="hsn_digits")
        line = {name: _number(given.get(name), label(type(row), name)) for name in RATES}
        if line["gst_rate"] not in known:
            raise BusinessRuleError(f"{label(type(row), 'gst_rate')}: {line['gst_rate'].normalize():f}% is not a rate of GST on {on:%d-%m-%Y}. Choose from the list.", code="not_in_list")
        elif few := rules.limited_warning(line["gst_rate"], on):
            warnings.append(few)
        rate = Rate(line["gst_rate"], line["cess_rate"], line["state_cess_rate"], line["cess_per_unit"]) if taxes != NO_TAX else Rate()
        tax = rate.on(line["taxable_value"], line["quantity"], taxes == IGST)
        amounts = {name: _number(given[name], label(type(row), name)) if given.get(name) not in (None, "") else tax[name] if fills else Decimal(0) for name in RateLine.AMOUNTS}
        _right_tax(taxes, amounts)
        for name in ("igst", "cgst"):
            if abs(amounts[name] - tax[name]) > 1:
                warnings.append(f"{label(type(row), name)} is Rs {rules.rupees(amounts[name])}; the rate gives Rs {rules.rupees(tax[name])}.")
        line.update(amounts)
        out.append({"item_id": item.pk if item else None, **{name: _fits(v, columns[name], label(type(row), name)) for name, v in line.items()}})
    return out, warnings


def _right_tax(taxes: str, amounts: dict):
    if taxes == NO_TAX and any(amounts.values()):
        raise BusinessRuleError("This supply is without payment of tax. If tax was paid on it, choose 'with payment of tax'.")
    if taxes == IGST and (amounts["cgst"] or amounts["sgst"]):
        raise BusinessRuleError("This supply carries IGST only, not Central Tax or State Tax.")
    if taxes == HALVES and amounts["igst"]:
        raise BusinessRuleError("This supply is within the state: Central Tax and State Tax, no IGST. If IGST applies all the same, declare it in the row.")
    if amounts["cgst"] != amounts["sgst"]:
        raise BusinessRuleError("Central Tax and State Tax are equal halves.")


# ---------------------------------------------------------------- one line of a grid, as it is typed

def there(ret: GstReturn, code: str, data: dict) -> PortalRow | None:
    """The row in this return that a new line belongs to: the invoice with the same number, or the same state and period."""
    model = table(code)
    mine = model.objects.filter(ret=ret)
    if code in WHAT:
        mine = mine.filter(doc_no=str(data.get("doc_no") or "").strip().upper())
        number = gst_number.normalise(str(data.get("counterparty_gstin") or "")) if "counterparty_gstin" in model.KEY else ""
        return mine.filter(counterparty_gstin=number).first() or mine.first() if number else mine.first()
    probe = model(ret=ret)
    _set(probe, data)
    _complete(ret, probe)
    return mine.filter(**{name: getattr(probe, name) for name in model.locked_names()}).first()


def _total(row, lines) -> Decimal:
    """Value of the document as its lines give it. With reverse charge the tax is not in it."""
    taxes = () if getattr(row, "reverse_charge", False) else RateLine.AMOUNTS
    return sum((x["taxable_value"] + sum(x[t] for t in taxes) for x in lines), Decimal(0))


def _kept(row) -> list[dict]:
    return [{f: getattr(x, f) for f in x.CONTENT} for x in row.lines.all()] if row.pk else []


@transaction.atomic
def put(ret: GstReturn, code: str, values: dict, row: PortalRow | None = None, line_no: int = 0) -> tuple[PortalRow, int, list[str]]:
    """Saves one line of a grid. Without a row it is a new one: if its invoice number is in the return already, it is one
    more rate of that invoice, and only what differs by rate has to be given. Returns (row, number of the line, warnings)."""
    model = table(code)
    ret.hold_open()
    if not model.HAS_LINES:
        if row is None and model.TABLE == "NIL":
            row = model.objects.filter(ret=ret, supply_kind=values.get("supply_kind")).first()
        if row is None and amend.wanted(model, values):  # a new amendment: what was filed comes in, with what was typed on top
            values, _ = amend.restated(ret, model, values)
        row, warnings = save_row(ret, code, values, row)
        return row, 0, warnings
    head, given = {k: v for k, v in values.items() if k not in LINE}, {k: v for k, v in values.items() if k in LINE}
    if row is None:
        row = there(ret, code, head)
        if row is not None:
            _same(row, head)
            head = {}
    base, typed_value = [], head.get("invoice_value") not in (None, "")
    if row is None and amend.wanted(model, head):  # a new amendment: the whole of what was filed comes in, every rate
        head, base = amend.restated(ret, model, head)
        line_no = amend.line_of(base, given)
    if given.get("cgst") not in (None, "") and given.get("sgst") in (None, ""):
        given["sgst"] = given["cgst"]
    elif given.get("sgst") not in (None, "") and given.get("cgst") in (None, ""):
        given["cgst"] = given["sgst"]
    before = _kept(row) if row else base
    was = (taxed_as(ret, row), _total(row, before)) if row else (None, Decimal(0))
    after = copy(row) if row else model(ret=ret)
    _set(after, head)
    _complete(ret, after)
    if base and "invoice_value" in model.VALUES and not typed_value and after.invoice_value == _total(after, base):
        head["invoice_value"] = ""  # it was the sum of the lines when it was filed, so it follows them now
    lines = [dict(x) for x in before]
    if given or not lines:
        at = line_no - 1 if 0 < line_no <= len(lines) else len(lines)
        old = lines[at] if at < len(lines) else {}
        lines[at:at + 1] = [_changed(ret, old, given)]
        line_no = at + 1
        _once(after, lines, at)
    if row and taxed_as(ret, after) != was[0]:  # another state of supply: other taxes, for every rate of the invoice
        lines = [{**x, "igst": "", "cgst": "", "sgst": "", **({"cess": "", "state_cess": ""} if taxed_as(ret, after) == NO_TAX else {})} for x in lines]
    lines, about = _lines(ret, after, lines)
    if "invoice_value" in model.VALUES and head.get("invoice_value") in (None, "") and (row is None or row.invoice_value in (Decimal(0), was[1])):
        head["invoice_value"] = _total(after, lines)  # nobody typed another one
    row, warnings = save_row(ret, code, {**head, "lines": lines}, row)
    return row, line_no or 1, list(dict.fromkeys(warnings + about))


def _same(row, head: dict):
    """A repeated number means the same invoice. What was given beside it must not say something else."""
    probe = copy(row)
    _set(probe, {k: v for k, v in head.items() if v not in (None, "")})
    differs = [name for name in head if getattr(probe, name) != getattr(row, name)]
    if differs and row.TABLE in WHAT:
        what = WHAT[row.TABLE]
        raise BusinessRuleError(f"{what} No. {row.doc_no} is in this return already, dated {row.doc_date:%d-%m-%Y}"
                                f"{', ' + row.counterparty_name if row.counterparty_name else ''}. {', '.join(label(type(row), n) for n in differs)}: the same for every rate of one {what.lower()}. "
                                "Correct it in the first row, or use another number.", code="another_invoice", details={"columns": differs})


def _changed(ret, old: dict, given: dict) -> dict:
    """One line after a change: what the tax depends on was changed, so it is worked out again, unless it was given too."""
    line = {**old, **given}
    if "item_id" in given:
        item = _item(ret, given["item_id"])
        if item:
            for name in ("gst_rate", "cess_rate", "state_cess_rate", "cess_per_unit"):
                if given.get(name) in (None, ""):
                    line[name] = getattr(item, name)
    if set(given) & {"item_id", *RATES}:
        again = ["igst", "cgst", "sgst"] if preferences.fills_tax(ret) else []
        if again and any(_number(line.get(name), name) for name in ("cess_rate", "cess_per_unit", "state_cess_rate")):
            again += ["cess", "state_cess"]  # a cess that was typed as an amount has no rate and stays
        line.update({name: given.get(name, "") for name in again})
    return line


def _once(row, lines: list[dict], at: int):
    """No line twice: a state or an invoice has each rate once, and an invoice again only for other goods."""
    def of(x):
        return _number(x.get("gst_rate"), "Tax Rate"), str(x.get("item_id") or "") if row.TABLE in WHAT else ""
    if any(of(x) == of(lines[at]) for i, x in enumerate(lines) if i != at):
        rate = f"{of(lines[at])[0].normalize():f}%"
        if row.TABLE in WHAT:
            raise BusinessRuleError(f"{WHAT[row.TABLE]} {row.doc_no} has a line at {rate} already. Change that line, or choose other goods for this one.", code="twice")
        raise BusinessRuleError(f"{said_key(row)} at {rate} is in this table already. Change that row.", code="twice")


@transaction.atomic
def take_away(row: PortalRow, line_no: int = 0):
    """Deletes one line of a grid; the last one takes the row with it. Returns the row if it is still there."""
    lines = _kept(row) if row.HAS_LINES else []
    if len(lines) < 2 or not 0 < line_no <= len(lines):
        row.remove()
        return row if row.pk else None
    automatic = "invoice_value" in row.VALUES and row.invoice_value == _total(row, lines)
    del lines[line_no - 1]
    data = {"lines": lines, **({"invoice_value": _total(row, lines)} if automatic else {})}
    return save_row(row.ret, row.TABLE, data, row)[0]


def tables_of(ret: GstReturn) -> dict[type[PortalRow], set[str]]:
    """The tables this return has rows in, each with the states they are in: one query, instead of asking each of them."""
    def ask():
        parts = [m.objects.filter(ret=ret).order_by().values_list(Value(code, CharField()), "portal_state").distinct() for code, m in PortalRow.tables().items()]
        found: dict = {}
        for code, state in parts[0].union(*parts[1:], all=True).order_by():
            found.setdefault(code, set()).add(state)
        return {m: found[code] for code, m in PortalRow.tables().items() if code in found}
    return once(("tables with rows", ret.pk), ask)


def rows(ret: GstReturn, *states: str) -> list[PortalRow]:
    found = []
    for model, there in tables_of(ret).items():
        if states and not there & set(states):
            continue
        mine = model.objects.filter(ret=ret)
        mine = mine.prefetch_related("lines") if model.HAS_LINES else mine
        found += mine.filter(portal_state__in=states) if states else mine
    return found


def to_send_again(ret: GstReturn) -> list[PortalRow]:
    """What the portal has in an older form than is kept here: changed since it was sent, or to be deleted there."""
    return rows(ret, EDITED, DELETING)


# ---------------------------------------------------------------- cells worked out by the portal

@transaction.atomic
def pull_cells(ret: GstReturn, values: dict):
    """Figures as the portal has them now. One that was turned into an input keeps what was entered beside the new figure."""
    now = timezone.now()
    for key, value in values.items():
        cell = GstCell.objects.filter(ret=ret, key=key).first() or GstCell(ret=ret, key=key)
        cell.portal_value, cell.pulled_at = _number(value, key).quantize(Decimal("0.01")), now
        cell.save()


def fixed_by_portal(ret: GstReturn, key: str) -> str:
    """Why this cell can never be an input in this period, or ''."""
    for r in once(("cell rules", ret.form, ret.period_end), lambda: list(GstCellRule.objects.filter(form=ret.form, valid_from__lte=ret.period_end))):
        if key.startswith(r.cells) and (r.valid_to is None or r.valid_to >= ret.period_end):
            return r.reason
    return ""


@transaction.atomic
def convert(ret: GstReturn, key: str, reason: str = "") -> GstCell:
    """Turns a figure of the portal into an input. This is the only way to one, and it is on record who took it."""
    ret.hold_open()
    cell = _cell(ret, key)
    why = fixed_by_portal(ret, key)
    if why:
        raise BusinessRuleError(why, code="fixed")
    if not cell.converted:
        cell.converted_at, cell.converted_by, cell.reason = timezone.now(), get_current_user(), reason[:300]
        cell.save()
    return cell


@transaction.atomic
def change_portal(ret: GstReturn, key: str, value, reason: str) -> GstCell:
    """Another figure than the portal's, on purpose and with the reason: how a pink cell is changed on the screen."""
    if not reason.strip():
        raise BusinessRuleError("Say why another figure than the portal's is right here.", code="no_reason")
    convert(ret, key, reason.strip())
    return enter(ret, key, value)


@transaction.atomic
def enter(ret: GstReturn, key: str, value) -> GstCell:
    ret.hold_open()
    cell = _cell(ret, key)
    if not cell.converted:
        raise BusinessRuleError("The portal worked this figure out. Choose 'Change…' on the cell and say why another one is right.", code="portal_figure")
    cell.entered_value = _number(value, key).quantize(Decimal("0.01"))
    cell.save()
    return cell


@transaction.atomic
def give_back(ret: GstReturn, key: str) -> GstCell:
    """The portal's figure holds again."""
    ret.hold_open()
    cell = _cell(ret, key)
    cell.entered_value = cell.converted_at = cell.converted_by = None
    cell.reason = ""
    cell.save()
    return cell


def _cell(ret, key) -> GstCell:
    cell = GstCell.objects.filter(ret=ret, key=key).first()
    if cell is None:
        raise BusinessRuleError(f"The portal has sent no figure for {key}.", status_code=404)
    return cell


# ---------------------------------------------------------------- as the screens will get them

def row_for_portal(row: PortalRow) -> dict:
    """One row as an adapter gets it: plain values, and the text it is recognised by in the portal's answer."""
    return {"table": row.TABLE, "key": row.key_text, "delete": row.portal_state == DELETING, "amendment": getattr(row, "is_amendment", False), **{name: getattr(row, name) for name in row.names()},
            "lines": [{f: getattr(x, f) for f in x.CONTENT} for x in row.all_lines()]}


def row_json(row: PortalRow, locked: bool = False) -> dict:
    data = {name: getattr(row, name) for name in row.names()}
    return {"id": row.pk, "table": row.TABLE, **data, "amendment": getattr(row, "is_amendment", False), "amends": getattr(row, "amends_id", None), "correction": getattr(row, "correction", ""), "lines": [{"id": x.pk, **{f: getattr(x, f) for f in x.CONTENT}} for x in row.all_lines()],
            "portal_state": row.portal_state, "portal_state_label": row.get_portal_state_display(), "portal_sent_at": row.portal_sent_at, "portal_reference": row.portal_reference,
            "portal_error": row.portal_error, "shade": row.shade, "editable": [] if locked else row.editable()}


def cell_json(ret: GstReturn, cell: GstCell, locked: bool = False) -> dict:
    fixed = fixed_by_portal(ret, cell.key)
    return {"key": cell.key, "value": cell.value, "portal_value": cell.portal_value, "converted": cell.converted, "why": cell.reason, "converted_by": cell.converted_by.username if cell.converted_by_id else "",
            "shade": cell.shade, "editable": cell.converted and not locked, "can_convert": not (cell.converted or fixed or locked), "fixed": fixed, "pulled_at": cell.pulled_at}


