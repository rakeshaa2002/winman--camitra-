"""
Amendments to returns of earlier tax periods (tables 9A, 9C, 10, 11 and 14A of GSTR-1), and GSTR-1A: the same tables, for what the
GSTR-1 of the SAME period has, as long as GSTR-3B of that period is not filed (reaches() says which returns a form amends).

A filed row is never changed. The amendment is a row of its own in the return of today: it restates the WHOLE of what was
filed, and knows which filed row it replaces (`amends`). The portal works out the difference by itself.

  wanted(), restated()   a new row names an original: everything of the original comes in with it, every rate
  link()                 called for every save of such a row: finds the original, refuses what cannot be amended
  check()                before filing: every rate of the original is restated, both halves of a correction are there.
                         What it returns BLOCKS filing (validate.py, lifecycle.file, screens.record_filed)
  originals_of()         what an amendment replaces, for the difference in the totals (sums.py)
  candidates()           what was filed and can be amended, for the screen
  correct()              a document filed in the wrong table: out of one table and into another, as one operation

What the portal finds the original by differs from table to table, and each table says it itself (AMENDS_BY in models.py):
documents by Original No. + Original Date; totals (B2C (others), advances, supplies through an operator) by Original Period
+ State of supply, or + GSTIN of the operator (PeriodAmendment: ORIGINAL and SAME).
"""
from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from django.db import transaction
from django.db.models import Exists, OuterRef, Q

from apps.core.exceptions import BusinessRuleError

from . import rules
from .models import FORM_NAMES, Amending, GstConsumerSale, GstInvoice, GstReturn, GstState, PeriodAmendment, PortalRow, RateLine
from .periods import MONTH, Period, year_start
from .reading import once

SALES = ("GSTR1", "IFF", "GSTR1A")
OWN = "GSTR1A"  # amends what was filed for its own period; the others what was filed for an earlier one
ONCE = "If a return is filed making amendments to the invoice of an earlier tax period, further modification on such invoice is not allowed."
RESTATE = "An amendment restates the whole document. What is left out is treated as withdrawn, and a document can be amended only once."
ZERO = Decimal(0)
SHOWN = 60  # originals offered at a time
ONE_DAY = dt.timedelta(days=1)


def models() -> dict[str, type[PortalRow]]:
    return {code: m for code, m in PortalRow.tables().items() if issubclass(m, Amending)}


def tick_of(row: PortalRow) -> str:
    """The tick that shows the columns of this amendment: each schedule has its own."""
    return f"AMEND_{row.schedule}"


def wanted(model, values: dict) -> bool:
    """Whether what was typed names an original."""
    return issubclass(model, Amending) and any(values.get(n) not in (None, "") for n in model.AMENDS_BY)


def _what(model) -> str:
    return "Note" if model.TABLE in ("CDNR", "CDNUR") else "Invoice"


def _state(code: str) -> str:
    return GstState.objects.filter(code=code).values_list("name", flat=True).last() or code


def _others(ret: GstReturn, model):
    """Rows of this table in every other return of the GSTIN that is a return of sales."""
    return model.objects.filter(ret__registration=ret.registration_id, ret__form__in=SALES).exclude(ret=ret.pk).select_related("ret")


def reaches(ret: GstReturn, start, end) -> bool:
    """Whether a return can amend what was filed for this period: GSTR-1A only its own (with the invoices furnished in the
    first months of its quarter), the others every other."""
    return ret.form != OWN or ret.period_start <= start and end <= ret.period_end


def _lined(rows, model):
    return rows.prefetch_related("lines") if model.HAS_LINES else rows


def _filed_totals(ret: GstReturn, model):
    """A total as it was filed, before any amendment in a later period. A GSTR-1A belongs to the period of its GSTR-1:
    what it adds counts with it, and what it restates stands in the place of what GSTR-1 had (_standing)."""
    return _others(ret, model).filter(Q(ret__form=OWN) | Q(original_from=None), ret__filed_on__isnull=False)


def _of(row, names) -> tuple:
    return tuple(getattr(row, n) for n in names)


def _standing(rows: list) -> list:
    """The rows of one period that count: without those of GSTR-1 for a state (or an operator) that its GSTR-1A restated."""
    again = {_of(r, (r.ORIGINAL[0], *r.SAME)) for r in rows if r.ret.form == OWN and r.is_amendment}
    return [r for r in rows if r.ret.form == OWN or _of(r, (r.ORIGINAL[1], *r.SAME)) not in again]


def _beside(row) -> str:
    """What tells it from another total of the same state."""
    if isinstance(row, GstConsumerSale):
        return f", through {row.ecom_gstin}" if row.ecom_gstin else ""
    return "".join(f", {getattr(row, f'get_{n}_display')()}" for n in row.SAME)


def _whose(model, value: str) -> str:
    """The state or the operator a total was filed for, in words."""
    return _state(value) if model.ORIGINAL[0] == "original_state" else value


def said(row) -> str:
    """The original in words."""
    if isinstance(row, PeriodAmendment):
        return f"{row.CALLED} of {_whose(type(row), getattr(row, row.ORIGINAL[0]))}, {row.original_from:%b %Y}" + (f" to {row.original_to:%b %Y}" if (row.original_to - row.original_from).days > 31 else "")
    return f"{_what(type(row))} {row.original_no} dated {row.original_date:%d-%m-%Y}"


def short(start: dt.date, end: dt.date) -> str:
    """A period as the list "Original Period" writes it: Oct-26, or Jul-Sep-26 for a quarter."""
    return f"{end:%b-%y}" if (start.year, start.month) == (end.year, end.month) else f"{start:%b}-{end:%b-%y}"


def periods(ret: GstReturn) -> list[Period]:
    """The periods whose totals can be amended in this return, the newest first (DD-17). s.37(3): until the end of November after
    their year; a return can be filed from the day after its own period."""
    if ret.form == OWN:
        return [ret.period]
    from . import ims, registrations
    since, last = year_start(year_start(ret.period_start) - ONE_DAY), ret.period_start - ONE_DAY
    found = {d.period for d in registrations.dues(ret.registration, since, last) if d.form == "GSTR1"}
    found |= {r.period for r in ret.registration.returns.filter(form="GSTR1", filed_on__isnull=False, period_start__gte=since, period_end__lte=last)}
    return sorted((p for p in found if not rules.applies("next_year_filed_months", p.end) or ret.period_end < ims.credit_until(p.end)), reverse=True)


# ---------------------------------------------------------------- finding the original

def originals_of(row) -> list:
    """The filed rows an amendment replaces. A document replaces one; a total every row of that state in that return."""
    if not row.is_amendment:
        return []
    if isinstance(row, PeriodAmendment):
        model, (named, held) = type(row), row.ORIGINAL
        whose = getattr(row, named)
        if not (row.original_from and row.original_to and whose):
            return []
        found = _filed_totals(row.ret, model).filter(Q(**{held: whose}) | Q(**{named: whose}), ret__period_start=row.original_from, ret__period_end=row.original_to, **{n: getattr(row, n) for n in row.SAME})
        return [r for r in _standing(list(_lined(found, model).order_by("id"))) if getattr(r, held) == whose]
    return [row.amends] if row.amends_id else []


def _find_document(ret: GstReturn, row) -> tuple[PortalRow | None, list[str]]:
    model, what = type(row), _what(type(row))
    same = [r for r in _others(ret, model).filter(doc_no=row.original_no, doc_date=row.original_date)]
    here = model.objects.filter(ret=ret.pk, doc_no=row.original_no, doc_date=row.original_date, original_no="").exclude(pk=row.pk).first()
    if here:
        raise BusinessRuleError(f"{what} {row.original_no} is in this return, which is not filed. Change it there: an amendment is for what was filed in an earlier period.", code="not_filed_yet")
    again = [r for r in model.objects.filter(ret__registration=ret.registration_id, original_no=row.original_no, original_date=row.original_date).exclude(pk=row.pk).select_related("ret")]
    if again:
        other = again[0]
        where = "this return" if other.ret_id == ret.pk else f"{other.ret}{', filed on ' + format(other.ret.filed_on, '%d-%m-%Y') if other.ret.filed_on else ', which is not filed yet'}"
        raise BusinessRuleError(f"{said(row)} was amended already, in {where}. {ONCE}" if other.ret_id != ret.pk else f"{said(row)} is amended in this return already. Change that row: every rate of the invoice is in it.",
                                code="amended_once", details={"return": other.ret_id})
    was_amendment = next((r for r in same if r.is_amendment), None)
    if was_amendment:
        raise BusinessRuleError(f"{what} {row.original_no} dated {row.original_date:%d-%m-%Y} is itself an amendment, made in {was_amendment.ret}. {ONCE}", code="amended_once", details={"return": was_amendment.ret_id})
    filed = next((r for r in same if r.ret.filed_on and reaches(ret, r.ret.period_start, r.ret.period_end)), None)
    if filed:
        return filed, []
    if ret.form == OWN:
        first = f"GSTR-1 {ret.period.label}"
        if same:
            raise BusinessRuleError(f"{what} {row.original_no} was entered in {same[0].ret}. GSTR-1A corrects only what was filed for {ret.period.label}: amend it in GSTR-1 of a later period.", code="other_period", details={"return": same[0].ret_id})
        raise BusinessRuleError(f"No {what.lower()} {row.original_no} dated {row.original_date:%d-%m-%Y} is in {first} as it was filed. Original {what} No. and Original {what} Date must match the filed record exactly. "
                                f"If it was left out of {first}, enter it here without an original.", code="no_original")
    if same:
        raise BusinessRuleError(f"{what} {row.original_no} is in {same[0].ret}, which is not filed yet. Change it there: an amendment is for what was filed.", code="not_filed_yet", details={"return": same[0].ret_id})
    held = GstReturn.objects.filter(registration=ret.registration_id, form__in=SALES, filed_on__isnull=False, period_start__lte=row.original_date, period_end__gte=row.original_date).order_by("period_end").first()
    if held:
        raise BusinessRuleError(f"No {what.lower()} {row.original_no} dated {row.original_date:%d-%m-%Y} is in {held} as it was filed, nor in any later return kept here. "
                                f"Original {what} No. and Original {what} Date must match the filed record exactly: with a typing mistake the portal amends nothing.", code="no_original", details={"return": held.pk})
    return None, [f"{said(row)}: the return it was filed in is not kept here, so it cannot be checked that number and date are those that were filed, nor that every rate is restated. Check both against the filed return."]


def link(ret: GstReturn, row) -> list[str]:
    """Called before every save of a row that can amend. Sets what it replaces; refuses what cannot be an amendment."""
    if not row.is_amendment:
        row.amends = None
        return []
    if ret.form not in SALES:
        raise BusinessRuleError(f"Amendments are made in GSTR-1, IFF or GSTR-1A, not in {FORM_NAMES[ret.form]}.")
    if row.on_portal:  # what it amends is locked with the key; only its values are still typed
        return []
    if isinstance(row, PeriodAmendment):
        return _link_total(ret, row)
    what = _what(type(row))
    if not row.original_no or row.original_date is None:
        raise BusinessRuleError(f"Original {what} No. and Original {what} Date: enter both. The portal finds the filed {what.lower()} by the two together.")
    if row.original_date > ret.period_end:
        raise BusinessRuleError(f"Original {what} Date: not after {ret.period_end:%d-%m-%Y}, the end of this return's period.")
    row.original_no = row.original_no.strip().upper()
    original, warnings = _find_document(ret, row)
    row.amends = original
    if ret.form == OWN and original is not None and getattr(row, "counterparty_gstin", "") != getattr(original, "counterparty_gstin", ""):
        raise BusinessRuleError(f"{what} {row.original_no} was filed for {original.counterparty_gstin}. The GSTIN of the customer cannot be changed in GSTR-1A: amend it in GSTR-1 of a later period.", code="same_customer")
    last = Period.containing(MONTH, row.original_date).end
    if row.doc_date and row.doc_date > last:
        raise BusinessRuleError(f"{what} Date {row.doc_date:%d-%m-%Y}: the revised date cannot be later than {last:%d-%m-%Y}, the end of the month of the original {what.lower()}.", code="revised_date")
    if row.doc_date and row.doc_date > row.original_date:
        warnings.append(f"The revised date {row.doc_date:%d-%m-%Y} is later than the original date {row.original_date:%d-%m-%Y}. Check that the portal takes it.")
    return warnings


def _link_total(ret: GstReturn, row) -> list[str]:
    from . import entries
    from . import gstin as gst_number
    model, named = type(row), row.ORIGINAL[0]
    whose, of_state = getattr(row, named), named == "original_state"
    if not (row.original_from and row.original_to and whose):
        raise BusinessRuleError(f"Original Period and {entries.label(model, named)}: enter both. The portal finds what was filed for {row.CALLED} by the two together.")
    if ret.form == OWN:
        if (row.original_from, row.original_to) != (ret.period_start, ret.period_end):
            raise BusinessRuleError(f"Original Period: {ret.period.label}. GSTR-1A corrects only what was filed for its own period; an earlier one is amended in GSTR-1.", code="other_period")
    elif row.original_to >= ret.period_start:
        raise BusinessRuleError(f"Original Period: an earlier tax period than {ret.period.label}.")
    elif (row.original_from, row.original_to) not in {(p.start, p.end) for p in periods(ret)}:
        raise BusinessRuleError(f"Original Period: {short(row.original_from, row.original_to)} is not in the list. It has every earlier period that can still be amended in {ret} by the time limit of s.37(3).", code="not_in_list")
    if of_state:
        entries.state_there(whose, row.original_to, entries.label(model, named))
    elif wrong := gst_number.problem(whose, operator=True):
        raise BusinessRuleError(f"{entries.label(model, named)}: {wrong}")
    found = originals_of(row)
    row.amends = found[0] if found else None
    warnings = []
    held = GstReturn.objects.filter(registration=ret.registration_id, form__in=SALES, filed_on__isnull=False, period_start=row.original_from, period_end=row.original_to).first()
    if held and not found:
        raise BusinessRuleError(f"Nothing was filed under {row.CALLED} for {_whose(model, whose)} in {held}{' through this operator' if getattr(row, 'ecom_gstin', '') else ''}. Period and {'state' if of_state else 'operator'} must match what was filed exactly. "
                                f"{'Sales' if model is GstConsumerSale else 'Amounts'} that were left out go into {row.CALLED} of this {'return' if ret.form == OWN else 'period'}, without an original.", code="no_original", details={"return": held.pk})
    if not held:
        warnings.append(f"{said(row)}: the return it was filed in is not kept here, so it cannot be checked that {'every rate is' if model.HAS_LINES else 'the whole of it is'} restated.")
    again = model.objects.filter(ret__registration=ret.registration_id, **{n: getattr(row, n) for n in (*row.AMENDS_BY, *row.SAME)}).exclude(pk=row.pk).exclude(ret=ret.pk).select_related("ret").first()
    if again:
        warnings.append(f"{said(row)} was amended already, in {again.ret}. The portal may not take a second amendment of the same {'state' if of_state else 'operator'} and period.")
    return warnings


# ---------------------------------------------------------------- the whole original, restated

def _lines(rows) -> list[dict]:
    """Every rate of the originals, one line each (several filed rows of one state are added up)."""
    out: dict[tuple, dict] = {}
    for row in rows:
        total = isinstance(row, PeriodAmendment)
        for x in row.all_lines():
            key = (x.gst_rate, None if total else x.item_id)
            if key not in out:
                out[key] = {f: getattr(x, f) for f in x.CONTENT} | ({"item_id": None} if total else {})
            else:
                for name in ("quantity", "taxable_value", *RateLine.AMOUNTS):
                    out[key][name] += getattr(x, name)
    return list(out.values())


def restated(ret: GstReturn, model, typed: dict) -> tuple[dict, list[dict]]:
    """(head, lines) of a new amendment: the filed original, with what was typed on top. Nothing is saved here."""
    from . import entries
    probe = model(ret=ret)
    entries._set(probe, {k: v for k, v in typed.items() if k in model.AMENDS_BY})
    if issubclass(model, PeriodAmendment):
        for name in model.SAME:
            setattr(probe, name, str(typed.get(name) or "").strip().upper())
        _link_total(ret, probe)
        found = originals_of(probe)
        head = {model.ORIGINAL[1]: getattr(probe, model.ORIGINAL[0]), **{n: getattr(probe, n) for n in model.SAME}} if found else {}
        if found and not model.HAS_LINES:
            head |= {n: sum((getattr(r, n) for r in found), ZERO) for n in model.VALUES}
    else:
        probe.original_no = probe.original_no.strip().upper()
        if not probe.original_no or probe.original_date is None:
            link(ret, probe)
        original, _ = _find_document(ret, probe)
        found = [original] if original else []
        head = {name: getattr(original, name) for name in (*model.KEY, *model.VALUES, *model.LINKS)} if original else {}
    given = {k: v for k, v in typed.items() if v not in (None, "")}
    return {**head, **given}, _lines(found)


def line_of(lines: list[dict], given: dict) -> int:
    """Which line of the original a typed rate replaces (1, 2, ...), or 0: a new one."""
    from . import entries
    if given.get("gst_rate") in (None, ""):
        return 0
    rate, item = entries._number(given["gst_rate"], "Tax Rate"), str(given.get("item_id") or "")
    return next((i for i, x in enumerate(lines, 1) if x["gst_rate"] == rate and (not item or str(x.get("item_id") or "") == item)), 0)


@transaction.atomic
def begin(ret: GstReturn, code: str, original: dict) -> tuple[PortalRow, list[str]]:
    """A new amendment of one filed original, with every rate of it. original: what the table finds it by."""
    from . import entries
    model = models().get(code)
    if model is None:
        raise BusinessRuleError(f"'{code}' has no amendment table.")
    if not isinstance(original, dict) or any(original.get(n) in (None, "") for n in model.AMENDS_BY):
        raise BusinessRuleError("What is amended is not said. Choose it from the list of what was filed.")
    head, lines = restated(ret, model, {k: v for k, v in original.items() if k in (*model.AMENDS_BY, *getattr(model, "SAME", ()))})
    if not lines and (model.HAS_LINES or not any(head.get(n) for n in model.VALUES)):
        raise BusinessRuleError("The return this was filed in is not kept here. Enter the amendment in the table itself: the whole document, every rate, with the original number and date.", code="not_kept")
    return entries.save_row(ret, code, {**head, **({"lines": lines} if model.HAS_LINES else {})})


# ---------------------------------------------------------------- before filing

def _rate(value) -> str:
    return f"{Decimal(value).normalize():f}%"


def amending(registration_id: int) -> set[int]:
    """The returns of a GSTIN that have an amendment in them. Most have none, so a screen asks this once, in one question,
    and leaves every return without one alone."""
    def ask():
        has = Q()
        for m in models().values():
            mine = m.objects.filter(ret=OuterRef("pk"))
            has |= Exists(mine.exclude(original_no="") if "original_no" in m.AMENDS_BY else mine.exclude(original_from=None))
        return set(GstReturn.objects.filter(has, registration=registration_id).values_list("id", flat=True))
    return once(("amending", registration_id), ask)


def amendments(ret: GstReturn) -> list:
    out = []
    if ret.pk not in amending(ret.registration_id):
        return out
    for model in models().values():
        mine = _lined(model.objects.filter(ret=ret), model).select_related("amends")
        out += [r for r in (mine.exclude(original_no="") if "original_no" in model.AMENDS_BY else mine.exclude(original_from=None))]
    return out


def count(ret: GstReturn) -> dict[str, int]:
    """Amendments in the return, by the tick that shows their columns."""
    from . import forms
    found = dict.fromkeys(forms.AMEND_TICKS, 0)
    for row in amendments(ret):
        found[tick_of(row)] += 1
    return found


def check(ret: GstReturn) -> list[dict]:
    """What stands in the way of filing: {table, row, text, do}. Empty: nothing."""
    from . import entries
    out = []
    for row in amendments(ret):
        if row.portal_state == "DELETE_REQUESTED":
            continue
        originals = originals_of(row)
        before = {}
        for o in originals:
            for x in o.all_lines():
                before[x.gst_rate] = before.get(x.gst_rate, ZERO) + x.taxable_value
        now = {x.gst_rate for x in row.all_lines()}
        for rate in sorted(set(before) - now):
            out.append({"table": row.TABLE, "row": entries.said_key(row), "code": "amendment_incomplete",
                        "text": f"Amendment of {said(row)}: the line at {_rate(rate)}, taxable value Rs {rules.rupees(before[rate])}, is not restated.",
                        "do": f"Enter the line at {_rate(rate)} again in the amendment. If it is withdrawn, enter it with a taxable value of 0. {RESTATE}"})
    codes: dict[str, list] = {}
    for model in models().values():
        for row in model.objects.filter(ret=ret).exclude(correction=""):
            codes.setdefault(row.correction, []).append(row)
    for code, rows in codes.items():
        if len(rows) < 2:
            row = rows[0]
            from_, _, rest = code.partition(">")
            to = rest.partition(":")[0]
            missing = f"the new entry in {to}" if row.is_amendment else f"the amendment that takes it out of {from_}"
            out.append({"table": row.TABLE, "row": entries.said_key(row), "code": "correction_half",
                        "text": f"{entries.said_key(row)} is one half of a correction of a document filed in the wrong table ({from_} instead of {to}); the other half, {missing}, is not in this return.",
                        "do": "Make the correction again with 'Filed in the wrong table', or delete this half too. With one half only, the document would be filed twice or not at all."})
    return out


def refuse_incomplete(ret: GstReturn):
    """Filing is blocked, not warned about: an amendment that leaves a rate out withdraws it for good."""
    found = check(ret)
    if found:
        raise BusinessRuleError(f"{ret} cannot be filed: {found[0]['text']} {found[0]['do']}" + (f" ({len(found) - 1} more of the kind.)" if len(found) > 1 else ""), code=found[0]["code"], details={"errors": found})


def open_correction(ret: GstReturn) -> str:
    """Why a GSTR-3B can neither be set off nor filed: a GSTR-1A of its period has something in it and is not filed. The
    portal refuses GSTR-3B then, and after GSTR-3B is filed that GSTR-1A could never be filed. '' if nothing is in the way."""
    from . import entries
    if ret.form != "GSTR3B":
        return ""
    one = GstReturn.objects.filter(registration=ret.registration_id, form=OWN, period_start=ret.period_start, period_end=ret.period_end, filed_on=None).first()
    n = len(entries.rows(one)) if one else 0
    return f"{one} has {n} row{'s' if n != 1 else ''} in it and is not filed. File GSTR-1A first, or delete what is in it: after GSTR-3B is filed it can never be filed any more." if n else ""


def refuse_open_correction(ret: GstReturn):
    why = open_correction(ret)
    if why:
        raise BusinessRuleError(why, code="open_correction")


def amended_in(rows) -> dict[int, str]:
    """For rows of one table: where each was amended, if it was."""
    rows = list(rows)
    if not rows or not isinstance(rows[0], Amending):
        return {}
    out = {a.amends_id: f"Amended in {a.ret}" for a in type(rows[0]).objects.filter(amends__in=[r.pk for r in rows]).select_related("ret")}
    return out


def has_amendments_of(ret: GstReturn) -> str:
    """Why a filed return cannot be opened again: rows of it are amended in a later one. '' if none are."""
    for model in models().values():
        later = model.objects.filter(amends__ret=ret).select_related("ret").first()
        if later:
            return f"Rows of {ret} are amended in {later.ret}. Delete those amendments first."
    return ""


# ---------------------------------------------------------------- what can be amended, for the screen

def candidates(ret: GstReturn, code: str, q: str = "", schedule: str = "") -> dict:
    """Filed rows of a table, newest first, each with whether it can still be amended and why not. Invoices to registered
    customers are in two schedules, B2B and SEZ, each with its own tick."""
    from . import entries
    model = models().get(code)
    if model is None:
        raise BusinessRuleError(f"'{code}' has no amendment table.")
    filed = _others(ret, model).filter(ret__filed_on__isnull=False)
    q = q.strip()
    out = []
    if issubclass(model, PeriodAmendment):
        groups: dict[tuple, dict] = {}
        named, held = model.ORIGINAL
        within = {"ret__period_start": ret.period_start, "ret__period_end": ret.period_end} if ret.form == OWN else {"ret__period_end__lt": ret.period_start}
        by_period: dict[tuple, list] = {}
        for r in _lined(_filed_totals(ret, model).filter(**within), model).order_by("-ret__period_end", held, "id"):
            by_period.setdefault((r.ret.period_start, r.ret.period_end), []).append(r)
        for r in (x for of in by_period.values() for x in _standing(of)):
            key = (r.ret.period_start, r.ret.period_end, *_of(r, (held, *model.SAME)))
            g = groups.setdefault(key, {"original": {"original_from": r.ret.period_start, "original_to": r.ret.period_end, named: getattr(r, held), **{n: getattr(r, n) for n in model.SAME}}, "name": _whose(model, getattr(r, held)) + _beside(r),
                                         "in": str(r.ret), "date": r.ret.period_end, "value": ZERO, "rates": set(), "can": True, "why": ""})
            for x in r.all_lines():
                g["value"] += x.taxable_value
                g["rates"].add(x.gst_rate)
            if not model.HAS_LINES:
                g["value"] += r.taxable_value
        done = {_of(a, (*model.AMENDS_BY, *model.SAME)): a for a in model.objects.filter(ret__registration=ret.registration_id).exclude(original_from=None).select_related("ret")}
        for key, g in groups.items():
            a = done.get(key)
            if a:
                g["why"] = f"Amended in {'this return' if a.ret_id == ret.pk else a.ret} already." + ("" if a.ret_id == ret.pk else " The portal may not take a second amendment.")
                g["can"] = a.ret_id != ret.pk
            if not q or q.lower() in g["name"].lower() or q.lower() in g["in"].lower():
                out.append({**g, "rates": [_rate(r) for r in sorted(g["rates"])]})
    else:
        if ret.form == OWN:
            filed = filed.filter(ret__period_start__gte=ret.period_start, ret__period_end__lte=ret.period_end)
        if model is GstInvoice and schedule:
            filed = filed.filter(supply_type="R") if schedule == GstInvoice.TABLE else filed.exclude(supply_type="R")
        if q:
            filed = filed.filter(Q(doc_no__icontains=q) | Q(counterparty_name__icontains=q) | (Q(counterparty_gstin__icontains=q) if "counterparty_gstin" in model.KEY else Q(pk=None)))
        rows = list(filed.prefetch_related("lines").order_by("-doc_date", "-id")[:SHOWN + 1])
        done = {(a.original_no, a.original_date): a for a in model.objects.filter(ret__registration=ret.registration_id).exclude(original_no="").select_related("ret")}
        for r in rows[:SHOWN]:
            a, why = done.get((r.doc_no, r.doc_date)), ""
            if r.is_amendment:
                why = f"It is itself an amendment. {ONCE}"
            elif a:
                why = f"Amended in {'this return' if a.ret_id == ret.pk else a.ret} already. {'' if a.ret_id == ret.pk else ONCE}".strip()
            lines = list(r.lines.all())
            out.append({"id": r.pk, "original": {"original_no": r.doc_no, "original_date": r.doc_date}, "name": entries.said_key(r), "party": getattr(r, "counterparty_name", ""), "in": str(r.ret), "date": r.doc_date,
                        "value": sum((x.taxable_value for x in lines), ZERO), "rates": [_rate(x.gst_rate) for x in lines], "can": not why, "why": why})
        return {"table": code, "rows": out, "more": len(rows) > SHOWN, "to": _elsewhere(ret, code)}
    return {"table": code, "rows": out[:SHOWN], "more": len(out) > SHOWN, "to": _elsewhere(ret, code)}


FAMILIES = (("B2B", "B2CL", "B2C", "EXP"), ("CDNR", "CDNUR"))


def _elsewhere(ret: GstReturn, code: str) -> list[dict]:
    """The other tables a document of this one may belong in, if it was filed in the wrong one: those this form has."""
    from . import forms
    out = []
    for other in next((f for f in FAMILIES if code in f), ()):
        sched = next((s for s in forms.OF_FORM.get(ret.form, []) if any(g.table == other for g in s.grids)), None)
        if other != code and sched is not None:
            out.append({"value": other, "label": forms.label(ret.form, sched.key, ret.period), "needs_gstin": "counterparty_gstin" in models()[other].KEY})
    return out


# ---------------------------------------------------------------- filed in the wrong table

def _code(from_: str, to: str) -> str:
    return f"{from_}>{to}:{uuid.uuid4().hex[:8]}"


def _mark(row, code: str):
    row.correction = code
    row.save()
    return row


def _less(lines: list[dict], taken: list[dict], add=False) -> list[dict]:
    """The lines with those of one document taken out of them (or added to them), rate by rate. The tax is worked out again."""
    from . import entries
    out = [{**x, **dict.fromkeys(RateLine.AMOUNTS, "")} for x in lines]
    for t in taken:
        rate, value = entries._number(t.get("gst_rate"), "Tax Rate"), entries._number(t.get("taxable_value"), "Taxable value")
        at = next((x for x in out if x["gst_rate"] == rate), None)
        if at is None and not add:
            raise BusinessRuleError(f"What was filed has no line at {_rate(rate)}, so this document cannot have been in it.", code="not_in_it")
        if at is None:
            out.append({"gst_rate": rate, "taxable_value": value})
            continue
        at["taxable_value"] = at["taxable_value"] + value if add else at["taxable_value"] - value
        if at["taxable_value"] < 0:
            raise BusinessRuleError(f"At {_rate(rate)} only Rs {rules.rupees(at['taxable_value'] + value)} was filed: less than this document.", code="not_in_it")
    return out


@transaction.atomic
def correct(ret: GstReturn, data: dict) -> dict:
    """{from_table, to_table, row | original_from, original_to, original_state, ecom_gstin, document}: one operation, two rows.
    The half that takes it out is an amendment of what was filed; the half that puts it in is a new entry (or, for B2C
    (others), an amendment of that state and period if one was filed). Both carry the same code, and check() misses a half."""
    from . import entries
    from_, to = str(data.get("from_table") or ""), str(data.get("to_table") or "")
    known = {code: m for code, m in models().items() if any(code in f for f in FAMILIES)}
    if from_ not in known or to not in known or from_ == to:
        raise BusinessRuleError("Say in which table it was filed and in which it belongs: two different tables of sales or notes.")
    ret.hold_open()
    code, document, warnings = _code(from_, to), dict(data.get("document") or {}), []
    if from_ == "B2C":
        original = {k: data.get(k) for k in ("original_from", "original_to", "original_state")} | {"ecom_gstin": data.get("ecom_gstin") or ""}
        head, lines = restated(ret, known["B2C"], original)
        if not lines:
            raise BusinessRuleError("The return this was filed in is not kept here, so what is left of that state cannot be worked out. Enter both rows by hand.", code="not_kept")
        taken = document.get("lines") or []
        if not taken:
            raise BusinessRuleError("Enter the document that was filed under B2C (others): at least its rate and taxable value.")
        out_row, w = entries.save_row(ret, "B2C", {**head, "lines": _less(lines, taken)})
        warnings += w
    else:
        filed = _others(ret, known[from_]).filter(pk=data.get("row") or 0, ret__filed_on__isnull=False).prefetch_related("lines").first()
        if filed is None:
            raise BusinessRuleError("Choose the document as it was filed.")
        head, lines = restated(ret, known[from_], {"original_no": filed.doc_no, "original_date": filed.doc_date})
        zero = [{**x, "quantity": ZERO, "taxable_value": ZERO, **dict.fromkeys(RateLine.AMOUNTS, ZERO)} for x in lines]
        out_row, w = entries.save_row(ret, from_, {**head, "invoice_value": ZERO, "lines": zero})
        warnings += w
        taken = [{"gst_rate": x["gst_rate"], "taxable_value": x["taxable_value"], "item_id": x.get("item_id"), "quantity": x.get("quantity")} for x in lines]
        document = {"doc_no": filed.doc_no, "doc_date": filed.doc_date, "counterparty_name": getattr(filed, "counterparty_name", ""), "place_of_supply": getattr(filed, "place_of_supply", ""), **document}
    _mark(out_row, code)
    if to == "B2C":
        state = str(document.get("place_of_supply") or "")
        filed_ret = out_row.amends.ret if out_row.amends_id else None
        when = ret if ret.form == OWN else filed_ret
        original = {"original_from": when.period_start, "original_to": when.period_end, "original_state": state, "ecom_gstin": ""} if filed_ret else {}
        there = originals_of(GstConsumerSale(ret=ret, **{k: v for k, v in original.items()})) if original and (ret.form == OWN or filed_ret.period_end < ret.period_start) else []
        plain = [{"gst_rate": t["gst_rate"], "taxable_value": t["taxable_value"]} for t in taken]
        if there:
            head, lines = restated(ret, GstConsumerSale, original)
            in_row, w = entries.save_row(ret, "B2C", {**head, "lines": _less(lines, plain, add=True)})
        else:
            now = GstConsumerSale.objects.filter(ret=ret, place_of_supply=state, ecom_gstin="", original_from=None).first()
            lines = _less([{f: getattr(x, f) for f in x.CONTENT} for x in now.lines.all()] if now else [], plain, add=True)
            in_row, w = entries.save_row(ret, "B2C", {"place_of_supply": state, "ecom_gstin": "", "lines": lines}, now)
            warnings.append(f"Nothing was filed under B2C (others) for {_state(state)} in that period, so there is nothing to amend there: the sale is added to B2C (others) of this period.")
    else:
        wanted_lines = document.pop("lines", None) or taken
        in_row, w = entries.save_row(ret, to, {**{k: v for k, v in document.items() if k in known[to].names()}, "lines": wanted_lines})
        if from_ != "B2C":
            w = [x for x in w if "is used already" not in x]  # it is: that is the document this is about
            warnings.append(f"{_what(known[to])} No. {in_row.doc_no} is now in two tables of the portal, once with a value of 0. If the portal refuses the number, enter it with a new one.")
    warnings += w
    _mark(in_row, code)
    return {"out": {"table": out_row.TABLE, "id": out_row.pk, "name": entries.said_key(out_row)}, "in": {"table": in_row.TABLE, "id": in_row.pk, "name": entries.said_key(in_row)}, "warnings": list(dict.fromkeys(warnings))}
