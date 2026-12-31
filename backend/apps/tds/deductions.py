"""
Deductions: one row for each payment. The tax is worked out here, whether one row was typed or five hundred were pasted.

A rate that a person types needs a reason; a tax that a person types (what was really deducted) is kept, and the check before filing shows
the difference.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.gst.periods import QUARTER, Period, financial_year, month_start, start_of
from apps.gst.rules import rupees

from . import challans, fields, law, people, rates
from .models import NEW_LAW, NIL_RETURN, NON_RESIDENT, OLD_LAW, PAN_GIVEN, PAN_MISSING, TCS, Deductee, TdsChallan, TdsDeduction, TdsReturn, locked_error

ZERO = Decimal(0)
OWN_REASON = "OT"  # a reason in words; it is no flag of the official format and is not written into the file
WITH_SURCHARGE = challans.WITH_SURCHARGE
EXTRA = {  # columns that only some forms have: key -> (label, length, forms)
    "remittance": ("Nature of remittance", 3, (NON_RESIDENT,)), "grossing_up": ("Grossing up", 1, (NON_RESIDENT,)), "rate_basis": ("Rate from the Act or the treaty", 1, (NON_RESIDENT,)),
    "ack_15ca": ("Acknowledgement no. of the remittance form", 15, (NON_RESIDENT,)), "country": ("Country", 4, (NON_RESIDENT,)), "opting_out": ("Opting out of the new regime", 1, (NON_RESIDENT, TCS)),
    "received": ("Amount received", 20, (TCS,)), "resident": ("Resident", 1, (TCS,)), "pe": ("Permanent establishment in India", 1, (TCS,)),
    "liable_to_tds": ("The buyer has to deduct TDS", 1, (TCS,)), "paid_serial": ("Challan no. of that TDS", 5, (TCS,)), "paid_to_government": ("Date on which that TDS was deposited", 10, (TCS,)),
    "cash_excess": ("Cash withdrawn above the limit", 20, ()), "note": ("Note", 200, ()),
    "deposited": ("Tax deposited", 20, ()), "cess_typed": ("Cess typed by hand", 1, ()),
}


def period_of(ret: TdsReturn) -> Period:
    return Period.containing(QUARTER, month_start(start_of(ret.fy), (ret.quarter - 1) * 3))


def open_for_change(ret: TdsReturn):
    if ret.locked:
        raise locked_error()
    if ret.kind == NIL_RETURN:
        raise BusinessRuleError("This quarter is declared nil. Take the declaration back first, under Return file.", code="nil", status_code=409)
    if ret.status == "READY":
        raise BusinessRuleError("This return is ready to file. Take it back to draft first.", code="ready", status_code=409)


def _read(ret: TdsReturn, given: dict, row: TdsDeduction | None, people_: dict, new_people: list, held: dict) -> TdsDeduction:
    """What was typed, on the row. The payee can be one that is there, or a new one with a name and a PAN."""
    row = row or TdsDeduction(ret=ret)
    if given.get("deductee"):
        row.deductee = people_.get(int(given["deductee"])) or _not_here("payee")
    elif row.deductee_id is None or given.get("name"):
        row.deductee = _person(ret, given, people_, new_people)
    if "amount" in given or row.pk is None:
        row.amount = fields.amount(given.get("amount"), "Amount", empty=None)
        if row.amount is None:
            raise BusinessRuleError("Amount is missing.")
    if "paid_on" in given or row.pk is None:
        row.paid_on = fields.date(given.get("paid_on"), "Date of payment or credit", needed=True)
    if "deducted_on" in given:
        row.deducted_on = fields.date(given["deducted_on"], "Date of deduction")
    elif row.pk is None:
        row.deducted_on = row.paid_on
    if "challan" in given:
        row.challan = (held.get(int(given["challan"])) or _not_here("challan")) if given["challan"] else None
    elif "challan_no" in given:
        row.challan = _by_serial(held, given["challan_no"])
    code = given.get("code")
    if code is None and row.pk is None and row.challan:
        code = _code_of(row.challan, ret, row)
    if code is not None:
        row.code = _code(ret, code, row.paid_on)
    if not row.code:
        raise BusinessRuleError(f"{law.of_year(ret.fy).words['code']} is missing.")
    for f, most, label in (("certificate_no", 15, "Certificate number"), ("uin", 26, "UIN of the declaration")):
        if f in given:
            setattr(row, f, fields.text(given[f], most, label))
    if "extra" in given or any(k in given for k in EXTRA):
        extra = dict(row.extra or {})
        for k, v in {**(given.get("extra") or {}), **{k: given[k] for k in EXTRA if k in given}}.items():
            if k not in EXTRA:
                continue
            label, most, _ = EXTRA[k]
            extra[k] = fields.text(v, most, label)
            if k == "paid_to_government" and extra[k]:
                extra[k] = fields.date(extra[k], label).isoformat()
        row.extra = {k: v for k, v in extra.items() if v}
    return row


def _not_here(what: str):
    raise BusinessRuleError(f"This {what} is not one of this client.", status_code=404)


def _by_serial(held: dict, given: str) -> TdsChallan | None:
    """A challan as people write it down: by its serial number."""
    text = str(given or "").strip().lstrip("0")
    if not text:
        return None
    found = [c for c in held.values() if c.serial_no.lstrip("0") == text]
    if len(found) != 1:
        raise BusinessRuleError(f"{'No challan' if not found else 'More than one challan'} of this return has the serial number {str(given)[:10]}.")
    return found[0]


def _person(ret, given, people_, new_people) -> Deductee:
    name, pan = given.get("name") or "", fields.pan(given.get("pan"))
    if not name and not pan:
        raise BusinessRuleError("Pick a payee, or type a name.")
    found = next((p for p in people_.values() if pan and p.pan == pan), None) or next((p for p in new_people if pan and p.pan == pan), None)
    if not found and not pan:
        wanted = " ".join(name.split()).lower()
        same = [p for p in [*people_.values(), *new_people] if p.name.lower() == wanted]
        found = same[0] if len(same) == 1 else None
    if found:
        return found
    if not name:
        raise BusinessRuleError("This PAN is new here: type the name too.")
    p = people.save(ret.tan.client, {"name": name, "pan": pan, **({"kind": given["kind"]} if given.get("kind") else {})})
    new_people.append(p)
    return p


def _code_of(c: TdsChallan, ret, row) -> str | None:
    """The section of the challan, if it has just one that fits the payee."""
    codes = [c.section] if c.section else [x.code for x in c.codes.all()]
    fitting = [x for x in codes if x and (rates.rule_for(ret.firm_id, x, row.deductee, row.paid_on, ret.purpose) or len(codes) == 1)]
    return fitting[0] if len(fitting) == 1 else None


def _code(ret: TdsReturn, given, day: dt.date) -> str:
    text = str(given or "").strip().upper().replace(" ", "")
    if not text:
        return ""
    days = [day] if law.on(day).code == ret.law else []
    for d in (*days, start_of(ret.fy)):  # a payment dated outside the year still gets a code of the form it is in
        for s in law.sections(ret.firm_id, ret.purpose, d):
            if text in (s["code"], s["label"].upper(), s["section"].upper().replace(" ", "") if s["section"][:1].isdigit() and ret.law == OLD_LAW else ""):
                return s["code"]
    raise BusinessRuleError(f"'{text[:20]}' is not a {law.of_year(ret.fy).words['code'].lower()} of Form {law.form_of_year(ret.purpose, ret.fy).number}.", code="code")


def _tax(ret: TdsReturn, row: TdsDeduction, given: dict, book: rates.Book, *, ask_why: bool = True):
    """The tax of the row, from what the law says or from what was typed."""
    who, day = row.deductee, row.paid_on if financial_year(row.paid_on) == ret.fy else start_of(ret.fy)
    got = rates.work_out(ret.tan, who, ret.purpose, row.code, row.amount, day, key=row.pk, book=book)
    rate = fields.rate(given.get("rate")) if "rate" in given else (row.rate if row.typed == "RATE" else None)
    tax = fields.amount(given.get("tax"), "Tax", empty=None) if "tax" in given else (row.tax if row.typed == "TAX" else None)
    reason = str(given["reason"] or "").strip().upper() if "reason" in given else (row.reason if row.typed or row.reason not in ("", got.reason) else "")
    if reason and reason != OWN_REASON and not law.code_name("REASON", ret.law, reason, ret.purpose):
        raise BusinessRuleError(f"Reason '{reason[:4]}' is not one of this form.")
    row.typed = ""
    if rate is not None and (not got.loaded or rate != got.rate):
        if got.loaded and not reason and ask_why:
            raise BusinessRuleError(f"The rate is {rates.percent(got.rate or 0)} ({got.why}). Give a reason for {rates.percent(rate)}.", code="reason_needed", details={"worked_out": f"{got.rate:f}"})
        if reason == OWN_REASON and not (row.extra or {}).get("note"):
            raise BusinessRuleError("Write the reason in the note.", code="note_needed")
        got = rates.work_out(ret.tan, who, ret.purpose, row.code, row.amount, day, typed_rate=rate, reason=reason)
        row.typed = "RATE"
    elif not got.loaded:
        if tax is None:
            raise BusinessRuleError(got.why + ".", code="rate_needed")
        got.rate, got.taxed_on, got.tax = (tax * 100 / row.amount).quantize(Decimal("0.0001")) if row.amount else ZERO, row.amount, tax
        row.typed = "TAX"
    elif reason and reason != got.reason and reason not in (rates.NO_PAN, OWN_REASON, rates.CERTIFICATE):
        # a flag that says why nothing was deducted: transporter, notified payee ...
        got.rate, got.tax, got.taxed_on, got.reason, got.why = ZERO, ZERO, ZERO, reason, f"no tax: {law.code_name('REASON', ret.law, reason, ret.purpose)}"[:300]
        row.typed = "RATE"
    elif reason and not got.reason:
        got.reason = reason
    if tax is not None and tax != got.tax:
        got.tax, row.typed = tax, row.typed or "TAX"
    row.rate, row.taxed_on, row.tax, row.reason, row.why = got.rate or ZERO, got.taxed_on, got.tax, got.reason, got.why[:300]
    if got.certificate_no or (row.reason != rates.CERTIFICATE and "certificate_no" not in given):
        row.certificate_no = got.certificate_no
    if got.uin or (row.reason != rates.DECLARED and "uin" not in given):
        row.uin = got.uin
    for f in ("surcharge", "cess"):
        if f in given:
            setattr(row, f, fields.amount(given[f], f.capitalize()))
    if (row.surcharge or row.cess) and ret.purpose not in WITH_SURCHARGE[ret.law]:
        raise BusinessRuleError("This form has no surcharge or cess on a deduction.")
    row.total = row.tax + row.surcharge + row.cess
    return got


@transaction.atomic
def save(ret: TdsReturn, given: list[dict], *, ask_why: bool = True) -> dict:
    """Many rows in one go. If one of them is wrong nothing is saved, and each wrong row says why. ask_why: a typed rate needs a reason;
    the workspace takes it without one and shows the shortfall instead."""
    open_for_change(ret)
    if not isinstance(given, list) or not all(isinstance(g, dict) for g in given):
        raise BusinessRuleError("Send a list of rows.")
    client = ret.tan.client
    have = {r.pk: r for r in ret.deductions.filter(pk__in=[g["id"] for g in given if g.get("id")]).select_related("deductee", "challan")}
    ids = {int(g["deductee"]) for g in given if g.get("deductee")} | {r.deductee_id for r in have.values()}
    by_name = any(not g.get("deductee") and (g.get("name") or not g.get("id")) for g in given)
    known = {p.pk: p for p in Deductee.objects.filter(client=client, **({} if by_name else {"pk__in": ids}))}
    for r in have.values():
        r.deductee = known[r.deductee_id]
    held = {c.pk: c for c in TdsChallan.objects.filter(tan=ret.tan, pk__in=[g["challan"] for g in given if g.get("challan")]).prefetch_related("codes")}
    if any(g.get("challan_no") for g in given):
        held.update({c.pk: c for c in challans.of_return(ret)})
    book = rates.Book(ret.tan, ret.fy, known.values())
    errors, rows, new_people, moved = {}, [], [], []
    for i, g in enumerate(given):
        try:
            old = have.get(g.get("id")) if g.get("id") else None
            if g.get("id") and old is None:
                _not_here("row")
            was = (old.deductee, old.code, old.paid_on) if old else None
            with transaction.atomic():
                rows.append((i, _read(ret, g, old, known, new_people, held), g))
            if was:
                moved.append(was)
        except BusinessRuleError as exc:
            errors[i] = _said(exc)
    place = (ret.deductions.order_by("-position").values_list("position", flat=True).first() or 0) + 1
    fresh = []
    for n, (i, row, g) in enumerate(sorted(rows, key=lambda x: (x[1].paid_on, x[1].pk or rates.Book.LAST, x[0]))):
        try:
            _tax(ret, row, g, book, ask_why=ask_why)
        except BusinessRuleError as exc:
            errors[i] = _said(exc)
            continue
        key = row.pk if row.pk else rates.Book.LAST  # new rows of one day count in the order in which they came
        if row.pk is None:
            row.position = place + i
            fresh.append(row)
            key = 10 ** 12 + n
        book.put(row.deductee_id, key, row.code, row.amount, row.taxed_on, row.paid_on, row.certificate_no)
    if errors:
        raise BusinessRuleError(f"{len(errors)} row{'' if len(errors) == 1 else 's'} not saved. Nothing was changed.", code="rows", details={"rows": {str(k): v for k, v in sorted(errors.items())}})
    for _, row, _ in rows:
        if row.pk:
            row.save()
    TdsDeduction.add_together(sorted(fresh, key=lambda r: r.position))
    changed = _later_ones(ret, [(r.deductee, r.code, r.paid_on) for _, r, _ in rows] + moved)
    return {"saved": [r.pk for _, r, _ in rows], "changed": sorted(changed - {r.pk for _, r, _ in rows}), "new_payees": [p.pk for p in new_people]}


def _said(exc: BusinessRuleError) -> dict:
    return {"message": exc.message, "code": exc.code, **exc.details}


def _later_ones(ret: TdsReturn, touched) -> set[int]:
    """Under a limit of the year each payment depends on the earlier ones."""
    first: dict = {}
    for who, code, day in touched:
        k = (who.pk, code)
        first[k] = (who, code, min(day, first[k][2]) if k in first else day)
    out: set[int] = set()
    for who, code, day in first.values():
        if financial_year(day) == ret.fy:
            out |= {r.pk for r in rates.refresh(ret.tan, who, code, day)}
    return out


def preview(ret: TdsReturn, given: dict) -> dict:
    """The tax a new row would have, while it is still being typed. An answer only once there is enough to say it."""
    try:
        who = Deductee.objects.filter(client=ret.tan.client_id, pk=given["deductee"]).first() if given.get("deductee") else None
        pan = fields.pan(given.get("pan"))
        if who is None:
            who = (Deductee.objects.filter(client=ret.tan.client_id, pan=pan).first() if pan else people.find(ret.tan.client, name=given.get("name") or "")) or Deductee(firm=ret.firm, client=ret.tan.client, pan=pan, pan_state=PAN_GIVEN if pan else PAN_MISSING, kind=rates.kind_of(pan))
        amount, day = fields.amount(given.get("amount"), empty=None), fields.date(given.get("paid_on"))
        if amount is None or day is None:
            return {}
        row = TdsDeduction(ret=ret, deductee=who, amount=amount, paid_on=day)
        code = _code(ret, given.get("code"), day)
        if not code and given.get("challan"):
            held = TdsChallan.objects.filter(tan=ret.tan, pk=given["challan"]).first()
            code = held and _code_of(held, ret, row) or ""
        if not code:
            return {}
        got = rates.work_out(ret.tan, who, ret.purpose, code, amount, day if financial_year(day) == ret.fy else start_of(ret.fy))
    except BusinessRuleError as exc:
        return {"why": exc.message}
    return {"rate": f"{got.rate.normalize():f}" if got.loaded else "", "tax": got.tax if got.loaded else "", "why": got.why, "loaded": got.loaded, "code": code}


@transaction.atomic
def delete(ret: TdsReturn, ids: list[int]) -> dict:
    open_for_change(ret)
    rows = list(ret.deductions.filter(pk__in=ids).select_related("deductee"))
    for r in rows:
        r.delete()
    return {"deleted": len(rows), "changed": sorted(_later_ones(ret, [(r.deductee, r.code, r.paid_on) for r in rows]))}


@transaction.atomic
def split(ret: TdsReturn, row: TdsDeduction) -> list[TdsDeduction]:
    """A payment that a certificate covers only in part: one row for each rate, as the return file wants it."""
    open_for_change(ret)
    book = rates.Book(ret.tan, ret.fy, [row.deductee])
    got = rates.work_out(ret.tan, row.deductee, ret.purpose, row.code, row.amount, row.paid_on, key=row.pk, book=book)
    if len(got.parts) < 2 or got.taxed_on != row.amount:
        raise BusinessRuleError("This row has one rate only.")
    (first, first_rate, first_tax), (rest, rest_rate, rest_tax) = got.parts
    label = law.label_of(ret.firm_id, row.code, row.paid_on, ret.purpose)
    row.amount = row.taxed_on = first
    row.rate, row.tax, row.typed, row.why = first_rate, first_tax, "RATE", f"{label}, {rates.percent(first_rate)} by certificate, up to its limit"
    row.save()
    other = TdsDeduction.objects.create(ret=ret, challan=row.challan, deductee=row.deductee, code=row.code, amount=rest, taxed_on=rest, paid_on=row.paid_on, deducted_on=row.deducted_on, rate=rest_rate, tax=rest_tax,
                                        typed="RATE", why=f"{label}, {rates.percent(rest_rate)}, over the limit of the certificate", extra=row.extra, position=row.position)
    return [row, other]


# ---------------------------------------------------------------- what is pointed out while typing

def remarks(ret: TdsReturn, row: TdsDeduction, spent: dict[int, Decimal], codes: dict[int, set]) -> list[dict]:
    """Winman lets all of these pass without a word. level: error, or warning, or note."""
    out = []
    period, words = period_of(ret), law.of_year(ret.fy).words

    def say(level, field, text):
        out.append({"level": level, "field": field, "text": law.told(ret.purpose, text)})
    if not period.holds(row.paid_on):
        if financial_year(row.paid_on) != ret.fy:
            other = law.on(row.paid_on)
            form = law.form(ret.purpose, row.paid_on).number
            say("error", "paid_on", f"{row.paid_on:%d-%m-%Y} is in {other.words['year']} {financial_year(row.paid_on)}: this payment belongs in Form {form} of that year.")
        else:
            say("warning", "paid_on", f"{row.paid_on:%d-%m-%Y} is outside {period.label}. It belongs in quarter {Period.containing(QUARTER, row.paid_on).quarter}.")
    if row.deducted_on and row.deducted_on < row.paid_on:
        say("warning", "deducted_on", "The tax was deducted before the payment. This is right only for an advance, or where the credit came first.")
    if row.deducted_on is None and row.tax:
        say("error", "deducted_on", "The date of deduction is missing.")
    if row.challan_id:
        c = row.challan
        allowed = codes.get(c.pk, set())
        if allowed and row.code not in allowed:
            labels = ", ".join(sorted(law.label_of(ret.firm_id, x, law.challan_day(c), c.purpose) for x in allowed))
            say("warning", "code", f"The challan is for {words['code'].lower()} {labels}.")
        if spent.get(c.pk, ZERO) > c.tax_paid:
            say("warning", "challan", f"The challan is used for {rupees(spent[c.pk] - c.tax_paid)} more than was deposited.")
    remittance = (row.extra or {}).get("remittance")
    if remittance:
        fitting = {x for c in law.codes("REMITTANCE", ret.law, ret.purpose) if c.code == remittance for x in c.for_codes}
        if fitting and row.code not in fitting:
            say("warning", "remittance", f"{law.code_name('REMITTANCE', ret.law, remittance, ret.purpose)} does not go with {words['code'].lower()} {row.code}.")
        elif any(c.code == row.code and c.for_codes and remittance not in c.for_codes for c in law.codes("SECTION", ret.law, ret.purpose)):
            say("warning", "remittance", f"{law.code_name('REMITTANCE', ret.law, remittance, ret.purpose).capitalize()} does not go with section {law.label_of(ret.firm_id, row.code, row.paid_on, ret.purpose)}.")
    if row.reason:
        flag = next((c for c in law.codes("REASON", ret.law, ret.purpose) if c.code == row.reason), None)
        if flag and flag.for_codes and row.code not in flag.for_codes:
            say("warning", "reason", f"Reason {row.reason} is not allowed for {row.code} in the official format.")
    if row.reason == rates.CERTIFICATE and not row.certificate_no:
        say("error", "certificate_no", "Reason A needs the number of the certificate.")
    if row.reason == rates.DECLARED and ret.law == NEW_LAW and not row.uin:
        say("error", "uin", "Reason B needs the UIN of the declaration.")
    if row.tax != row.tax.to_integral_value() and row.tax:
        say("note", "tax", "The tax has paise.")
    return out


@transaction.atomic
def again(ret: TdsReturn) -> dict:
    """Every row whose tax was not typed, worked out anew: a rate, a limit or a certificate was changed."""
    open_for_change(ret)
    rows = [r for r in of_return(ret) if not r.typed]
    changed: set[int] = set()
    first: dict = {}
    for r in sorted(rows, key=lambda r: r.paid_on):
        first.setdefault((r.deductee_id, r.code), r)
    for r in first.values():
        changed |= {x.pk for x in rates.refresh(ret.tan, r.deductee, r.code, r.paid_on, every=True)}
    return {"changed": sorted(changed)}


def as_json(row: TdsDeduction, notes: list[dict], label: str) -> dict:
    who = row.deductee
    return {"id": row.id, "deductee": who.id, "name": who.name, "pan": people.masked(who.pan) or who.get_pan_state_display(), "has_pan": who.has_pan, "kind_label": who.get_kind_display(), "amount": row.amount,
            "paid_on": row.paid_on, "deducted_on": row.deducted_on, "taxed_on": row.taxed_on, "rate": f"{row.rate.normalize():f}", "tax": row.tax, "surcharge": row.surcharge, "cess": row.cess, "total": row.total,
            "typed": row.typed, "why": row.why, "code": row.code, "code_label": label, "reason": row.reason, "certificate_no": row.certificate_no, "uin": row.uin, "challan": row.challan_id, "extra": row.extra or {},
            "remarks": notes}


def of_return(ret: TdsReturn) -> list[TdsDeduction]:
    return list(ret.deductions.select_related("deductee", "challan").order_by("position", "id"))


def listed(ret: TdsReturn, rows: list[TdsDeduction] | None = None) -> list[dict]:
    rows = of_return(ret) if rows is None else rows
    in_use = {r.challan_id for r in rows if r.challan_id}
    spent = challans.used(in_use)
    codes = {c.pk: {c.section} - {""} if ret.law == OLD_LAW else {x.code for x in c.codes.all()} for c in TdsChallan.objects.filter(pk__in=in_use).prefetch_related("codes")}
    labels = {s["code"]: s["label"] for s in law.sections(ret.firm_id, ret.purpose, start_of(ret.fy))}
    return [as_json(r, remarks(ret, r, spent, codes), labels.get(r.code, r.code)) for r in rows]
