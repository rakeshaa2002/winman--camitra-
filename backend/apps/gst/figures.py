"""
The forms with fixed rows: GSTR-3B, CMP-08, the outward side of GSTR-4, and PMT-06.

Each form is built from one Sheet. It knows what was typed (GstFigure), what the portal sent (GstCell), and what is worked
out here; and it notes every place where something can be typed, so that the form itself is the only list of them. A figure
that is worked out can often be typed over (`suggested`); blank brings it back.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

from . import carried, entries, forms, history, ims_issued, lists, reconcile, rules, setoff, sums
from .models import FORM_NAMES, WHITE, GstCellRule, GstChallan, GstFigure, GstInterState, GstInward, GstPayment, GstRegistration, GstReturn
from .periods import MONTH, QUARTER, Period
from .reading import once
from .setoff import USES, rupee
from .sums import HEADS, ZERO

NAMES = {"value": "Taxable value", "igst": "IGST", "cgst": "Central Tax", "sgst": "State Tax", "cess": "Cess", "tax": "Total Tax"}
TWIN = {"cgst": "sgst", "sgst": "cgst"}
WHOLE = "Whole rupees only. Decimals are allowed for interest only."
CHANGE = "This is worked out. To have another figure here use 'Change' and say why: the reason goes into the change log."


class Sheet:
    def __init__(self, ret: GstReturn | None = None, payment: GstPayment | None = None):
        self.ret, self.payment = ret, payment
        owner = {"ret": ret} if ret else {"payment": payment}
        there = (ret or payment) is not None and (ret or payment).pk
        held = list(GstFigure.objects.filter(**owner).select_related("updated_by")) if there else []
        self.typed = {f.key: f.value for f in held}
        self.changed = {f.key: f for f in held if f.reason}
        self.portal = {c.key: c for c in ret.cells.select_related("converted_by")} if ret else {}
        self.locked = bool(ret and ret.lock())
        self.inputs: dict[str, dict] = {}

    def number(self, key: str, suggested: Decimal | None = None) -> Decimal:
        if key in self.portal:
            return self.portal[key].value
        return self.typed[key] if key in self.typed else suggested or ZERO

    def cell(self, key: str, said: str, suggested: Decimal | None = None, whole=False, low: int | None = None, twin="", from_="") -> dict:
        """A place to type in. suggested: what is worked out for it; whole: no paise; low: nothing below; twin: the equal half."""
        self.inputs[key] = {"said": said, "whole": whole, "low": low, "twin": twin}
        if key in self.portal:
            c = self.portal[key]
            return {**entries.cell_json(self.ret, c, self.locked), "portal": True}
        over = suggested is not None and key in self.typed and self.typed[key] != suggested
        return {"key": key, "value": self.number(key, suggested) if key in self.typed or suggested is not None else None, "editable": not self.locked, "shade": WHITE, "worked_out": suggested is not None and not over, "typed_over": over,
                "suggested": suggested, "from": from_ if suggested is not None else ""}

    def worked(self, key: str, said: str, value: Decimal, group: str) -> dict:
        """A figure that is worked out and is changed only on purpose, with a reason (change()). group: what is changed with it."""
        self.inputs[key] = {"said": said, "whole": True, "low": 0, "twin": "", "change": group, "worked": value}
        over = key in self.typed and self.typed[key] != value
        return {"key": key, "value": self.number(key, value), "editable": False, "shade": WHITE, "worked_out": not over, "typed_over": over, "suggested": value, "from": "", "group": group}

    def why(self, keys) -> str:
        """Who changed one of these figures, when, and why."""
        f = next((self.changed[k] for k in keys if k in self.changed), None)
        return f"Changed{f' by {f.updated_by.username}' if f.updated_by_id else ''} on {timezone.localtime(f.updated_at):%d-%m-%Y}: {f.reason}" if f else ""

    def row(self, key: str, said: str, columns, suggested: dict | None = None, **more) -> dict:
        twins = more.pop("twins", False)
        return {"key": key, "label": said, "cells": {c: self.cell(f"{key}.{c}", f"{said}, {NAMES[c]}", None if suggested is None else suggested.get(c, ZERO), twin=f"{key}.{TWIN[c]}" if twins and c in TWIN else "", **more) for c in columns}}

    def heads(self, key: str, suggested: dict | None = None) -> dict:
        return {h: self.number(f"{key}.{h}", None if suggested is None else suggested.get(h, ZERO)) for h in HEADS}


def shown(key: str, said: str, values: dict, kind="computed", note="") -> dict:
    return {"key": key, "label": said, "kind": kind, "note": note, "cells": {c: {"value": v, "editable": False} for c, v in values.items()}}


def heading(said: str) -> dict:
    return {"key": said, "label": said, "kind": "heading", "cells": {}}


def blank(key: str) -> dict:
    """An empty row, as the form has it between two parts."""
    return {"key": key, "label": "", "kind": "blank", "cells": {}}


def within(level: int, *rows: dict) -> list[dict]:
    """The same rows, further to the right."""
    return [{**r, "level": level} for r in rows]


def totalled(rows: list[dict]) -> list[dict]:
    """Each row with its total over the heads of tax."""
    for r in rows:
        there = [r["cells"][h]["value"] for h in HEADS if h in r["cells"]]
        if there:
            r["cells"]["tax"] = {"value": None if all(v is None for v in there) else sum((v or ZERO for v in there), ZERO), "editable": False}
    return rows


def _columns(names, said: dict | None = None) -> list[dict]:
    needs = {"igst": "show_igst", "cess": "show_cess"}
    return [{"name": n, "label": (said or {}).get(n, NAMES[n]), "needs": needs.get(n, "")} for n in names]


def _block(rows, columns=sums.VALUES, title="", ref="", notes=(), first="", said: dict | None = None, quiet=False) -> dict:
    """first: the heading over the names of the rows; said: other headings of columns; quiet: what is noted on a row stands
    behind its (?), so that the table looks as the form does."""
    return {"title": title, "ref": ref, "first": first, "quiet": quiet, "columns": _columns(columns, said), "rows": rows, "notes": [n for n in notes if n]}


def _add(*of: dict) -> dict:
    return {h: sum((x.get(h, ZERO) for x in of), ZERO) for h in of[0]}


# ---------------------------------------------------------------- GSTR-3B

NETTING = "Total Taxable Value = Invoices + Debit notes - Credit notes + Advances received (invoices not issued in the same month) - Advances adjusted earlier against invoices."
ECO = "Supplies through E-commerce operator u/s 9(5)^"
# The rows of the form: (number, name, columns), and a fourth where a later law brings one: see forms.in_force()
OUT_ROWS = [("3.1(a)", "Outward taxable supplies - other than below", sums.VALUES), ("3.1(b)", "Exports/SEZ supply (zero rated)", ("value", "igst", "cess")), ("3.1(c)", "Nil Rated / Exempted Supplies", ("value",)),
            ("3.1(e)", "Non-GST outward supplies", ("value",)), ("3.1.1(ii)", ECO, ("value",))]
FROM_SALES = ("3.1(a)", "3.1(b)", "3.1(c)", "3.1(e)", sums.BY_OPERATOR)  # the last only if GSTR-1 has such sales
INWARD_RC = "3.1(d)"


def rows_of(rows: list[tuple], ret: GstReturn) -> list[tuple]:
    """Those of these rows the form has in the period of the return."""
    return forms.in_force(rows, ret.period_end)


def at(reg: GstRegistration, form: str, start: dt.date, end: dt.date) -> GstReturn | None:
    """The return of this form for this period. A page asks for it a dozen times while it is made: it is looked up once."""
    return once(("return at", reg.pk, form, start, end), lambda: reg.returns.filter(form=form, period_start=start, period_end=end).first())


def sales_of(ret: GstReturn) -> GstReturn | None:
    """The GSTR-1 for the same period."""
    return at(ret.registration, "GSTR1", ret.period_start, ret.period_end)


def by_itself(ret: GstReturn) -> bool:
    """Whether GSTR-3B of this period takes its sales from GSTR-1, GSTR-1A and IFF without being asked, as they are entered
    here. Before that it was a question on the screen, and only a filed GSTR-1 could be taken."""
    return rules.applies("sales_fill_summary", ret.period_start)


def sales_sources(ret: GstReturn, everything: bool = False) -> list[GstReturn]:
    """The GSTR-1 and, for a quarter, the invoices furnished in its first months that are not in it again. Where GSTR-3B takes
    them by itself (or everything is asked for): GSTR-1A too, and what is entered and not filed yet."""
    first, alone = sales_of(ret), everything or by_itself(ret)
    held = once(("iff within", ret.registration_id, ret.period_start, ret.period_end), lambda: list(ret.registration.returns.filter(form="IFF", period_start__gte=ret.period_start, period_end__lte=ret.period_end)))
    before = [r for r in held if alone or r.filed_on is not None]
    corrected = correction_of(ret) if alone else None
    return [*([first] if first else []), *before, *([corrected] if corrected else [])]


def not_filed_yet(ret: GstReturn) -> list[GstReturn]:
    """Sales that are in this GSTR-3B although the return they are in is not recorded as filed. Empty ones do not count."""
    all_of_them = ret.autofill and by_itself(ret)
    return [r for r in sales_sources(ret, True) if r.filed_on is None and entries.tables_of(r)] if all_of_them or states_fixed(ret) else []


def filled_note(ret: GstReturn) -> str:
    """What stands on the screen in place of the question."""
    open_ = not_filed_yet(ret)
    return ("The outward supplies come from GSTR-1, GSTR-1A and IFF by themselves. A figure can be typed over." +
            (f" Not filed yet: {', '.join(str(r) for r in open_)}. What is entered there is counted here, and changes with it." if open_ else ""))


def why_no_autofill(ret: GstReturn) -> str:
    """Where it is a question: drafts never go from one return into another, so only a GSTR-1 that was filed can fill GSTR-3B."""
    if by_itself(ret):
        return ""
    first = sales_of(ret)
    if first is None or first.filed_on is None:
        return f"GSTR-1 {ret.period.label} is not filed yet. Only a filed GSTR-1 fills this return."
    return ""


def correction_of(ret: GstReturn) -> GstReturn | None:
    """The GSTR-1A for the same period."""
    return at(ret.registration, "GSTR1A", ret.period_start, ret.period_end)


def autofill_note(ret: GstReturn) -> str:
    return "(adjust GSTR-1A details manually)" if correction_of(ret) and not by_itself(ret) else ""


def autofill_row(ret: GstReturn) -> dict | None:
    """The question on the screen. None: it is not asked, the sales come by themselves."""
    if by_itself(ret) and (ret.autofill or ret.pk is None):
        return None
    why = why_no_autofill(ret)
    return {"label": " ".join(x for x in ("Auto-fill values based on GSTR-1 data?", autofill_note(ret)) if x), "on": ret.autofill, "available": not why, "why": why}


def correction_note(ret: GstReturn) -> str:
    """By how much GSTR-1A changes the sales of the period, row by row: what has to be adjusted by hand."""
    one = None if by_itself(ret) and ret.autofill else correction_of(ret)
    changes = sums.outward([one], clamp=False) if one else {}
    said = [f"{key}: {', '.join(f'{NAMES[c]} {chr(43) if v > 0 else chr(8722)} Rs {rules.rupees(abs(v))}' for c, v in changes[key].items() if v)}" for key in FROM_SALES if key in changes and any(changes[key].values())]
    if not said:
        return ""
    return f"{one}{'' if one.filed_on else ' (not filed yet)'} changes the sales of this period by {'; '.join(said)}. The auto-fill here takes GSTR-1 only: adjust the rows above by it, so that they agree with the portal."


def _with_rejected(ret) -> dict:
    """The sales of the period, and the credit notes of earlier ones that customers rejected in IMS."""
    return sums.outward(sales_sources(ret), extra=ims_issued.added_back(ret.registration, ret.period))


def _from_sales(ret) -> dict | None:
    if not ret.autofill:
        return None
    kept_with_it = (ret.frozen or {}).get("sales")
    return _numbers(kept_with_it) if kept_with_it is not None else _with_rejected(ret)


def has_sales(ret: GstReturn) -> bool:
    """Whether something comes over from GSTR-1. Then it is no nil return, although nothing is typed in it."""
    held = _from_sales(ret) if ret.form == "GSTR3B" else None
    return any(v for key, of in (held or {}).items() if key != "states" for v in of.values())


def _numbers(held):
    return {k: _numbers(v) for k, v in held.items()} if isinstance(held, dict) else Decimal(held)


def _texts(held):
    return {k: _texts(v) for k, v in held.items()} if isinstance(held, dict) else str(held)


def _states(ret: GstReturn) -> dict:
    """Table 3.2 where the portal lets nobody type it: from GSTR-1, GSTR-1A and IFF, whatever is chosen for table 3.1."""
    held = ret.frozen or {}
    kept_with_it = held["states"] if "states" in held else (held.get("sales") or {}).get("states")
    return _numbers(kept_with_it) if kept_with_it is not None else sums.outward(sales_sources(ret, True))["states"]


def keep_sales(ret: GstReturn, anew: bool = False):
    """Keeps the sales with the GSTR-3B that is checked or filed with them. GSTR-1 may be open still: what is entered there
    later does not change what went to the portal. A change in this return, or in the sales while this one is open, takes
    it away again (GstReturn.hold_open)."""
    if ret.form != "GSTR3B" or ret.frozen and not anew:
        return
    held = {}
    if ret.autofill and by_itself(ret):
        held["sales"] = _texts(_with_rejected(ret))
    elif states_fixed(ret):
        held["states"] = _texts(sums.outward(sales_sources(ret, True))["states"])
    left = carried.left_after(ret)
    if left:
        held["ledgers"] = left
    if held or ret.frozen:
        ret.frozen = held or None
        GstReturn.objects.filter(pk=ret.pk).update(frozen=ret.frozen)


def _fixed_note(ret, cells: str) -> str:
    """From when on the portal lets nobody change these rows."""
    rule = GstCellRule.objects.filter(form=ret.form, cells=cells, valid_from__lte=ret.period_end).order_by("-valid_from").first()
    return rule.reason if rule and (rule.valid_to is None or rule.valid_to >= ret.period_end) else ""


def states_fixed(ret: GstReturn) -> bool:
    """Whether the portal lets nobody type table 3.2 for this period: it has it from GSTR-1, GSTR-1A and IFF."""
    return ret.form == "GSTR3B" and bool(once(("states_fixed", ret.period_end), lambda: _fixed_note(ret, "3.2")))


def outward_values(sheet: Sheet, filled: dict | None) -> dict[str, dict]:
    out = {}
    for key, _, columns in rows_of(OUT_ROWS, sheet.ret):
        given = filled.get(key) if filled else None
        out[key] = {c: sheet.number(f"{key}.{c}", None if given is None else given.get(c, ZERO)) if c in columns else ZERO for c in sums.VALUES}
    out[INWARD_RC] = {c: sheet.number(f"{INWARD_RC}.{c}") for c in sums.VALUES}
    return out


def outward(sheet: Sheet) -> list[dict]:
    ret = sheet.ret
    filled = _from_sales(ret)
    from_ = (" and ".join(dict.fromkeys(FORM_NAMES[r.form] for r in sales_sources(ret))) if by_itself(ret) else "") or "GSTR-1"
    rows = [{**sheet.row(key, said, columns, filled.get(key) if filled else None, from_=from_, twins=True), "ref": key} for key, said, columns in rows_of(OUT_ROWS, ret)]
    held = outward_values(sheet, filled)
    rows.append(shown("total", "Total", {c: sum((held[k][c] for k, _, _ in rows_of(OUT_ROWS, ret)), ZERO) for c in sums.VALUES}, "total"))
    rows.append({**sheet.row(INWARD_RC, "Inward supplies with reverse charge", sums.VALUES, twins=True), "ref": INWARD_RC})
    for r in rows:
        if set(r["cells"]) & set(HEADS):  # the others are entered with their value only
            r["cells"]["tax"] = {"value": sum((r["cells"][h]["value"] or ZERO for h in HEADS if h in r["cells"]), ZERO), "editable": False}
    return [_block(rows, (*sums.VALUES, "tax"), first="Nature of Supplies", said={"value": "Total Taxable Value"}, quiet=True, notes=(NETTING, "^ Only where the E-commerce operator pays the tax.", correction_note(ret), ims_issued.note(ret), _fixed_note(ret, "3.1"),
                                filled and "Sales with reverse charge come over with their value only: the customer pays that tax. " + ("" if sums.BY_OPERATOR in filled else "GSTR-1 has nothing under 'Operator pays the tax u/s 9(5)', so that row is typed.")))]


ITC_AVAILABLE = [("4(A)(1)", "Import of Goods", ("igst", "cess")), ("4(A)(2)", "Import of Services", ("igst", "cess")), ("4(A)(3)", "Other Inward supplies liable to reverse charge", HEADS), ("4(A)(4)", "ISD credits", HEADS), ("4(A)(5)", "Others", HEADS)]
ITC_REVERSED = [("4(B)(1)", "As per rules 38, 42 & 43 of CGST Rules and section 17(5)", HEADS), ("4(B)(2)", "Others", HEADS)]
ITC_OTHER = [("4(D)(1)", "ITC reversed earlier - reclaimed now", HEADS), ("4(D)(2)", "Ineligible ITC u/s 16(4) & ITC restricted due to State mismatch", HEADS)]


RECONCILED = "Net ITC Available (after reconciliation)"
ONLY_2B = "Rule 36(4): credit can be taken only for what is in GSTR-2B. What the reconciliation leaves is entered under 'ITC available'."


def suggested_itc(ret: GstReturn) -> dict[str, dict]:
    """The lines of 4(A) as the completed reconciliation gives them; the others are typed."""
    result = reconcile.result_for(ret)
    return result["lines"] if result else {}


def itc_values(sheet: Sheet) -> tuple[dict, dict]:
    given = suggested_itc(sheet.ret)
    available, reversed_ = (_add(*(sheet.heads(k, given.get(k)) for k, _, _ in rows_of(of, sheet.ret))) for of in (ITC_AVAILABLE, ITC_REVERSED))
    return available, reversed_


def itc_net(sheet: Sheet) -> dict:
    available, reversed_ = itc_values(sheet)
    return {h: available[h] - reversed_[h] for h in HEADS}


def itc(sheet: Sheet) -> list[dict]:
    available, reversed_ = itc_values(sheet)
    given = suggested_itc(sheet.ret)
    line = lambda of: [{**sheet.row(key, said, columns, given.get(key), from_="the reconciliation with GSTR-2B"), "ref": key} for key, said, columns in rows_of(of, sheet.ret)]  # noqa: E731
    return [_block(totalled([heading("ITC available"), *line(ITC_AVAILABLE), shown("4(A)", "Total", available, "sub"), heading("ITC Reversed"), *line(ITC_REVERSED), shown("4(B)", "Total", reversed_, "sub"),
                    {**shown("4(C)", "Net ITC Available", itc_net(sheet), "total"), "ref": "4(C)"}, blank("-1"), heading("Other Details"), *line(ITC_OTHER),
                    blank("-2"), _reconciled(sheet)]), (*HEADS, "tax"), said={"tax": "Total"}, quiet=True,
                   notes=(ONLY_2B, "ITC reclaimed now is also part of 'Others' under ITC available. The row under Other Details only tells the portal how much of it is.",)), *_ledgers(sheet)]


def _ledgers(sheet: Sheet) -> list[dict]:
    """The two statements of the portal that the credit is held against (carried.py). Only for periods that have them."""
    held = carried.balances(sheet)
    if not held:
        return []
    rows = []
    for name, of in held.items():
        _, plus, minus, said, where = carried.STATEMENTS[name]
        rows += [heading(said),
                 {**sheet.row(f"4.{name}", "Balance before this return", HEADS, of["proposed"], from_="the return before"), "note": f"As the portal shows it: {where}" if of["proposed"] is None else "What the return before left. Hold it against the portal"},
                 shown(f"{name}.plus", f"Added now: {' + '.join(plus)}", of["plus"]), shown(f"{name}.minus", f"Used now: {' + '.join(minus)}", of["minus"]), shown(f"{name}.after", "Balance after this return", of["after"], "sub", carried.short(name, of))]
    return [_block(rows, HEADS, title="Statements of the portal: they must not go below zero", notes=("Kept here for checking. These balances are not part of the return.",))]


def off_reconciled(sheet: Sheet) -> dict:
    """By how much Net ITC Available is not what the reconciliation gave, by head. Empty: it is the same, or there is none."""
    result = reconcile.result_for(sheet.ret)
    net = itc_net(sheet) if result else {}
    return {h: v for h in net if (v := net[h] - result["total"][h])}


def said_off(off: dict) -> str:
    return ", ".join(f"{NAMES[h]} Rs {rules.rupees(abs(v))} {'more' if v > 0 else 'less'}" for h, v in off.items())


def _reconciled(sheet: Sheet) -> dict:
    """The result of the reconciliation. It says itself where it comes from, and whether the return has something else."""
    ret = sheet.ret
    result, period = reconcile.result_for(ret), ret.period
    if result is None:
        begun = reconcile.find(ret.registration, period)
        why = "is not completed yet" if begun else "has not been done yet"
        return {**shown("reconciled", RECONCILED, dict.fromkeys(HEADS), note=f"Comes from GSTR-2B vs Books of {period.label}, which {why}. Until then the net ITC above is what was typed."), "go": "reconcile"}
    recon, there = result["recon"], reconcile.fetched(ret.registration, period)
    made = f"GSTR-2B fetched on {timezone.localtime(there['at']):%d-%m-%Y}" if there else "GSTR-2B"
    note = f"ITC in Books rows and in 2B only rows. Completed on {timezone.localtime(recon.completed_at):%d-%m-%Y}{f' by {recon.completed_by.username}' if recon.completed_by_id else ''}; it changes when the reconciliation changes."
    if result["unanswered_books"]:
        note += f" Includes {result['unanswered_books']} row{'s' if result['unanswered_books'] != 1 else ''} of the books where 'ITC Availability' is not updated."
    off = off_reconciled(sheet)
    if off:
        note += f" Net ITC Available above is different: {said_off(off)}."
    return {**shown("reconciled", RECONCILED, result["total"], "sub", f"GSTR-2B vs Books, {period.label}, {made}. {note}"), "go": "reconcile", "off": bool(off)}


EXEMPT_INWARD = [("5(1)", "Composition, Exempt and Nil rated supplies"), ("5(2)", "Non-GST supplies")]
WHERE_FROM = {"inter": "Inter-State", "intra": "Within State"}


def exempt_inward(sheet: Sheet) -> list[dict]:
    rows = [{"key": key, "label": said, "cells": {c: sheet.cell(f"{key}.{c}", f"{said}, {name}", low=0) for c, name in WHERE_FROM.items()}} for key, said in EXEMPT_INWARD]
    held = {key: {c: sheet.number(f"{key}.{c}") for c in WHERE_FROM} for key, _ in EXEMPT_INWARD}
    rows.append(shown("total", "Total", {c: sum((of[c] for of in held.values()), ZERO) for c in WHERE_FROM}, "total"))
    for r in rows:
        r["cells"]["total"] = {"value": sum((r["cells"][c]["value"] or ZERO for c in WHERE_FROM), ZERO), "editable": False}
    return [{"title": "", "ref": "5", "first": "Nature of Supply", "columns": [*({"name": c, "label": said} for c, said in WHERE_FROM.items()), {"name": "total", "label": "Total"}], "rows": rows, "notes": []}]


KINDS = [v for v, _ in GstInterState._meta.get_field("customer_kind").choices]


def states_of(ret: GstReturn) -> list[dict]:
    """Table 3.2 as it stands: what the sales give, each row as it was typed over, and what was only typed. "row" is what was
    typed, "given" what the sales have; the figures beside them are those that hold."""
    given = {(r["customer_kind"], r["place_of_supply"]): r for r in inter_state(ret) or []}
    typed = {(r.customer_kind, r.place_of_supply): r for r in GstInterState.objects.filter(ret=ret)} if ret.pk else {}
    order = {code: i for i, (code, _) in enumerate(lists.pairs(lists.STATE))}
    out = []
    for key in sorted({*given, *typed}, key=lambda k: (KINDS.index(k[0]), order.get(k[1], len(order)), k[1])):
        row, of = typed.get(key), given.get(key)
        held = {"taxable_value": row.taxable_value, "igst": row.igst} if row else {v: of[v] for v in ("taxable_value", "igst")}
        out.append({"customer_kind": key[0], "place_of_supply": key[1], **held, "row": row, "given": of})
    return out


def states_to_send(ret: GstReturn) -> list[dict]:
    """Table 3.2 of the file for the portal. Where the portal takes it from GSTR-1, what is typed here is for checking only and
    never goes into the file."""
    if states_fixed(ret):
        return inter_state(ret) or []
    return [{k: r[k] for k in ("customer_kind", "place_of_supply", "taxable_value", "igst")} for r in states_of(ret)]


def inter_state(ret: GstReturn) -> list[dict] | None:
    """Rows of table 3.2 as the sales give them; None: they are typed."""
    held = _states(ret) if states_fixed(ret) else (_from_sales(ret) or {}).get("states")
    if held is None:
        return None
    rows = [(kind or "URD", state, of) for key, of in held.items() for kind, _, state in [key.rpartition("|")]]
    return [{"customer_kind": kind, "place_of_supply": state, "taxable_value": of["value"], "igst": of["igst"]} for kind, state, of in sorted(rows, key=lambda r: (KINDS.index(r[0]), r[1]))]


def paid_before(ret: GstReturn) -> list[GstPayment]:
    """The payments (PMT-06) for the first months of a quarter: they lie in the cash ledger."""
    return list(ret.registration.payments.filter(period_start__gte=ret.period_start, period_end__lte=ret.period_end, paid_on__isnull=False)) if ret.period_type == QUARTER else []


def deposits(payments) -> dict:
    out = dict.fromkeys(HEADS, ZERO)
    for f in GstFigure.objects.filter(payment__in=payments, key__startswith="paid."):
        out[f.key.partition(".")[2]] += f.value
    return out


def pay_day(ret: GstReturn) -> dt.date | None:
    """The day the interest runs to: the one entered, the day it was filed, or today if the due date is over."""
    if ret.filed_on:
        return ret.filed_on
    if ret.pay_on:
        return ret.pay_on
    today = timezone.localdate()
    return today if ret.due_date and today > ret.due_date else None


def _late(ret: GstReturn) -> int:
    day = pay_day(ret)
    return max(0, (day - ret.due_date).days) if day and ret.due_date else 0


def _interest(cash: Decimal, days: int, on: dt.date) -> Decimal:
    return setoff.interest(cash, rules.value("interest_late_tax", on), days, rules.value("days_in_year", on, "INTEREST"))


def gross_tax(sheet: Sheet) -> dict[str, dict]:
    """{"out", "reverse"}: the tax of the sales and that of the purchases with reverse charge, in whole rupees. Below zero where
    it comes out so."""
    held = outward_values(sheet, _from_sales(sheet.ret))
    return {"out": {h: rupee(sum((held[k][h] for k, _, _ in rows_of(OUT_ROWS, sheet.ret)), ZERO)) for h in HEADS}, "reverse": {h: rupee(held[INWARD_RC][h]) for h in HEADS}}


def set_off(sheet: Sheet, with_months=True) -> dict:
    """The whole calculation of the set-off, as numbers. with_months: with the interest of the monthly payments of a quarter.
    First what earlier returns left below zero is taken off the tax, then credit is used, and cash pays the rest. The cash
    ledger holds tax, interest and late fee apart, and money under one of them does not pay another."""
    ret = sheet.ret
    gross, brought = gross_tax(sheet), carried.negative(ret)
    outward_tax = {h: max(ZERO, v) for h, v in gross["out"].items()}
    payable, negative, negative_rc = sheet.heads("6.tax", outward_tax), sheet.heads(carried.NEGATIVE["out"], brought["out"]), sheet.heads(carried.NEGATIVE["reverse"], brought["reverse"])
    reverse = {h: max(ZERO, max(ZERO, gross["reverse"][h]) - negative_rc[h]) for h in HEADS}
    of_period = {h: rupee(v) for h, v in itc_net(sheet).items()}
    opening, current = sheet.heads("6.open"), sheet.heads("6.current", of_period)
    beyond = {h: max(ZERO, -opening[h] - current[h]) for h in HEADS}  # more reversed than there is credit: it is owed like tax
    credit = {h: max(ZERO, opening[h] + current[h]) for h in HEADS}
    tax = {h: max(ZERO, payable[h] - negative[h]) + beyond[h] for h in HEADS}
    best = setoff.use_credit(tax, credit)
    used = {(c, t): sheet.number(f"6.use.{c}.{t}", best[c, t]) for c, t in best}
    after = {t: tax[t] - sum((n for (_, to), n in used.items() if to == t), ZERO) for t in HEADS}
    cash_tax = _add(after, reverse)
    payments = paid_before(ret)
    before = deposits(payments)
    in_ledger = sheet.heads("6.ontime") if ret.due_date and rules.applies("no_interest_on_ledger_cash", ret.due_date) else dict.fromkeys(HEADS, ZERO)
    late = _late(ret)
    base = {h: max(ZERO, cash_tax[h] - before[h] - in_ledger[h]) for h in HEADS}
    of_months = _add(dict.fromkeys(HEADS, ZERO), *(month_values(ret.registration, p.period, p)["interest"] for p in payments if with_months))
    counted = {h: _interest(base[h], late, ret.period_end) + of_months[h] for h in HEADS}
    of_portal = {h: sheet.typed.get(f"6.portalint.{h}") for h in HEADS}
    charged, fee = sheet.heads("6.interest", {h: counted[h] if of_portal[h] is None else of_portal[h] for h in HEADS}), sheet.heads("6.fee")
    challans = challans_paid(ret)
    cash = {"tax": _add(sheet.heads("6.tds"), sheet.heads("6.tcs"), sheet.heads("6.cash"), before, challans["tax"]), "interest": _add(sheet.heads("6.cashint"), challans["interest"]), "fee": _add(sheet.heads("6.cashfee"), challans["fee"])}
    due = {"tax": cash_tax, "interest": charged, "fee": fee}
    lacking = {p: {h: max(ZERO, due[p][h] - max(ZERO, cash[p][h])) for h in HEADS} for p in due}
    return {"payable": payable, "outward_tax": outward_tax, "negative": negative, "negative_rc": negative_rc, "brought": brought, "carried": {h: max(ZERO, negative[h] - gross["out"][h]) for h in HEADS}, "beyond": beyond,
            "tax": tax, "reverse": reverse, "opening": opening, "current": current, "of_period": of_period, "credit": credit, "best": best, "used": used, "after": after, "cash_tax": cash_tax, "before": before, "base": base, "late": late,
            "counted": counted, "of_portal": of_portal, "of_months": sum(of_months.values()), "interest": charged, "fee": fee, "cash": cash, "lacking": lacking, "ledger": _add(*cash.values()), "by_challan": _add(*challans.values()),
            "needed": _add(*due.values()), "from_ledger": {h: sum((due[p][h] - lacking[p][h] for p in due), ZERO) for h in HEADS}, "short": _add(*lacking.values()),
            "left": {h: credit[h] - sum((n for (c, _), n in used.items() if c == h), ZERO) for h in HEADS}}


def challans_paid(ret: GstReturn) -> dict[str, dict]:
    """Cash deposited by challan for this return and entered here as paid (pay.py): it lies in the cash ledger, under tax,
    interest or late fee as the challan has it."""
    out = {p: dict.fromkeys(HEADS, ZERO) for p in ("tax", "interest", "fee")}
    if ret.pk:
        for c in GstChallan.objects.filter(ret=ret, paid_on__isnull=False):
            for p, of in out.items():
                for h in HEADS:
                    of[h] += c.amount(h, p)
    return out


CREDIT_OF = {"igst": "IGST", "cgst": "Central Tax", "sgst": "State Tax", "cess": "Cess"}
SET_OFF_HOW = "Tax that came out below zero in an earlier period is taken off first. Then credit is used, IGST credit before the others. Cash pays what is left, and all of the reverse charge tax."
PLANNING = "For planning only: how much cash will be needed. It is not sent to the portal, which works out its own set-off."


def _uses(sheet: Sheet, best: dict) -> list[dict]:
    return [{"key": f"6.use.{c}", "label": f"{CREDIT_OF[c]} ITC", "level": 2, "pink": True, "cells": {t: sheet.worked(f"6.use.{c}.{t}", f"{CREDIT_OF[c]} credit against {NAMES[t]}", best[c, t], "use") for t in taxes}} for c, taxes in USES.items()]


def _worked_row(sheet: Sheet, key: str, field: str, said: str, values: dict, group: str, note: str = "", kind: str = "") -> dict:
    """A row that is worked out and can be changed with a reason."""
    row = {"key": key, "label": said, "kind": kind, "cells": {h: sheet.worked(f"{field}.{h}", f"{said}, {NAMES[h]}", values[h], group) for h in HEADS}, "change": "" if sheet.locked else group}
    return {**row, "note": ". ".join(x for x in (note, sheet.why(c["key"] for c in row["cells"].values())) if x)}


def setoff_form(sheet: Sheet) -> list[dict]:
    """In four parts: the set-off as the form has it, what it comes to, what the cash balance is made of, and how the interest is
    worked out."""
    ret, n = sheet.ret, set_off(sheet)
    whole = {"whole": True, "low": 0}
    ontime = ret.due_date and rules.applies("no_interest_on_ledger_cash", ret.due_date)
    day, rate = pay_day(ret), rules.value("interest_late_tax", ret.period_end).normalize()
    said = f"{n['late']} day{'' if n['late'] == 1 else 's'} after the due date {ret.due_date:%d-%m-%Y}, if paid on {day:%d-%m-%Y}" if n["late"] else "Not late" if day or not ret.due_date else f"Due on {ret.due_date:%d-%m-%Y}"
    uses = _uses(sheet, n["best"])
    split = sheet.why(c["key"] for r in uses for c in r["cells"].values())
    wrong = wrong_split(n)
    from_portal = any(v is not None for v in n["of_portal"].values())
    rows = totalled([
        sheet.row("6.open", "ITC Opening balance", HEADS, **whole), _worked_row(sheet, "current", "6.current", "Current period ITC", n["of_period"], "current", "Net ITC Available, in whole rupees"),
        heading("Cash - available Balance"), *within(1, sheet.row("6.cash", "Tax", HEADS, **whole), sheet.row("6.cashint", "Interest", HEADS, low=0), sheet.row("6.cashfee", "Late Fee", ("cgst", "sgst"), **whole)),
        {**heading("Tax payable & Set off"), "note": SET_OFF_HOW},
        *within(1, {**_worked_row(sheet, "tax", "6.tax", "Outward Tax Payable", n["outward_tax"], "tax"), "pink": True},
                {**_worked_row(sheet, "negative", carried.NEGATIVE["out"], "Negative Liability of previous tax period", n["brought"]["out"], "negative", "Tax that came out below zero earlier. It is taken off before any credit is used"), "pink": True},
                *([shown("beyond", "ITC reversed beyond the credit", n["beyond"], note="More is reversed than there is credit, so the rest is owed like tax")] if any(n["beyond"].values()) else []),
                shown("net", "Net Tax Payable", n["tax"], "sub"),
                {**heading("ITC set off:"), "change": "" if sheet.locked else "use", "off": bool(wrong),
                 "note": ". ".join(x for x in ("IGST credit goes first and fully: against IGST, then Central and State Tax in any split. The split that needs the least cash is proposed", split, wrong and f"This split is not allowed any more: {wrong}") if x)}),
        *uses,
        *within(1, {**shown("after", "Outward tax Paid in cash", n["after"], "sub", "What the credit leaves"), "pink": True},
                *([_worked_row(sheet, "negative_rc", carried.NEGATIVE["reverse"], "Negative reverse charge liability of previous period", n["brought"]["reverse"], "negative_rc")] if any(n["negative_rc"].values()) or any(n["brought"]["reverse"].values()) else []),
                shown("reverse", "Reverse charge tax", n["reverse"], note="Always in cash, never from credit")),
        heading("Others set off"),
        *within(2, {**sheet.row("6.interest", "Interest payable", HEADS, {h: n["counted"][h] if n["of_portal"][h] is None else n["of_portal"][h] for h in HEADS}, low=0, from_="the portal" if from_portal else f"{rate:f}% a year on the tax paid in cash. {said}"),
                    "note": "As the portal shows it: see below" if from_portal else f"{said}. How it is worked out is below"},
                sheet.row("6.fee", "Late Fee payable", ("cgst", "sgst"), **whole)),
    ])
    result = totalled([  # what follows from it: the form of the portal has no such rows
        shown("cash_tax", "Tax Paid in cash", n["cash_tax"], "total"),
        shown("from_ledger", "Cash set off", n["from_ledger"], note="Tax, interest and late fee each from its own balance"), shown("short", "Shortfall (make payment)", n["short"], "total", _short_of(n)), shown("left", "ITC Closing balance carried forward", n["left"], "sub"),
        *([shown("carried", "Negative Liability carried forward", n["carried"], "sub")] if any(n["carried"].values()) else []),
    ])
    balance = [
        shown("typed", "Cash available: Tax, as entered above", sheet.heads("6.cash")), sheet.row("6.tds", "TDS Credit", ("igst", "cgst", "sgst"), **whole), sheet.row("6.tcs", "TCS Credit", ("igst", "cgst", "sgst"), **whole),
        *([shown("before", "Paid with PMT-06 for this quarter", n["before"], note=", ".join(f"{p.period.end:%B}" for p in paid_before(ret)))] if ret.period_type == QUARTER else []),
        *([shown("by_challan", "Paid by challan for this return", n["by_challan"], note="From the challans entered as paid (e-Pay), each part under tax, interest or late fee. Do not add it to the cash above as well")] if any(n["by_challan"].values()) else []),
        *(shown(f"all_{p}", f"Cash for {said_}", n["cash"][p], "sub") for p, said_ in (("tax", "tax"), ("interest", "interest"), ("fee", "late fee"))),
    ]
    difference = {h: None if v is None else v - n["counted"][h] for h, v in n["of_portal"].items()}
    interest = [
        shown("base", "Net tax paid in cash", {h: n["cash_tax"][h] - n["before"][h] for h in HEADS}, note="Without what was paid with PMT-06" if ret.period_type == QUARTER else ""),
        *([{**sheet.row("6.ontime", "Lowest cash-ledger balance from the due date to the payment", HEADS, **whole), "note": "Bears no interest: rule 88B(1), proviso. The portal works it out this way from the January 2026 return on"}] if ontime and n["late"] else []),
        shown("counted", "Interest worked out here", n["counted"], "sub", f"{rate:f}% a year, {said}. What credit pays bears no interest" + (f". With Rs {rules.rupees(n['of_months'])} for the monthly payments" if n["of_months"] else "") + ". CA to confirm"),
        {**sheet.row("6.portalint", "Interest as the portal shows it", HEADS, low=0), "note": "The portal's figure is final. Entered here, it is taken above"},
        shown("off", "Difference (portal less worked out here)", difference),
    ]
    whole_tax = (*HEADS, "tax")
    return [_block(rows, whole_tax, said={"tax": "Total"}, quiet=True, notes=(PLANNING, "Whole rupees only, except interest.")), _block(result, whole_tax, title="What this comes to", said={"tax": "Total"}), _block(balance, HEADS, title="Cash balance: how it is made up"), _block(interest, HEADS, title="Interest: how it is worked out")]


PARTS = {"tax": "Tax", "interest": "Interest", "fee": "Late fee"}


def _short_of(n: dict) -> str:
    """Under what the money is missing: it does not pay under another name."""
    return ", ".join(f"{PARTS[p]} Rs {rules.rupees(sum(of.values()))}" for p, of in n["lacking"].items() if any(of.values()))


def wrong_split(n: dict) -> str:
    """Why the credit cannot be used as somebody chose, or blank."""
    found = setoff.wrong_split(n["tax"], n["credit"], n["used"])
    if found is None:
        return ""
    what, head, amount = found
    return {"credit": f"{CREDIT_OF.get(head)} credit: only Rs {rules.rupees(amount)} is there.", "tax": f"{NAMES[head]}: only Rs {rules.rupees(amount)} is payable.", "never": f"{CREDIT_OF.get(head)} credit cannot pay this tax.",
            "igst_tax_first": f"IGST credit pays IGST first: Rs {rules.rupees(amount)} of it goes there before any goes to Central or State Tax (rule 88A).",
            "igst_credit_first": f"Rs {rules.rupees(amount)} of IGST credit is left over. All of it is used before Central or State credit (s.49A)."}[what]


# ---------------------------------------------------------------- CMP-08 and GSTR-4

RATE_OF_TAX = "Rate of Tax(%)"
COMPOSITION_ROWS = [("EXEMPT", "Supplier - other than taxable supplies"), ("TRADER", "Manufacturer / Supplier (other than below)"), ("FOOD", "Supplier of food/drink for human use [6(b) of Schedule II]"), ("SERVICES", "Suppliers covered u/s 10(2A)")]
INWARD_ROWS = [("in.B2B", "B2B RC"), ("in.URD", "URD RC"), ("in.IMPS", "Import of Services")]


def composition_tax(value: Decimal, category: str, on: dt.date) -> dict:
    """The composition rate is one figure: half of it is central tax, half state tax."""
    try:
        half = setoff.paise(value * rules.value("composition_rate", on, category) / 200)
    except BusinessRuleError:
        if value:
            raise
        half = ZERO  # the rate did not exist yet, and nothing was supplied under it
    return {"cgst": half, "sgst": half}


def cmp08_values(sheet: Sheet) -> dict:
    ret = sheet.ret
    out = {k: sheet.number(f"out.{k}.value") for k, _ in COMPOSITION_ROWS}
    taxes = {k: composition_tax(v, k, ret.period_end) for k, v in out.items()}
    inward = {k: {c: sheet.number(f"{k}.{c}") for c in sums.VALUES} for k, _ in INWARD_ROWS}
    due = {h: sum((t.get(h, ZERO) for t in taxes.values()), ZERO) + sum((x[h] for x in inward.values()), ZERO) for h in HEADS}
    late = _late(ret)
    counted = {h: _interest(due[h], late, ret.period_end) for h in HEADS}
    interest = sheet.heads("interest", counted)
    return {"out": out, "taxes": taxes, "due": due, "counted": counted, "interest": interest, "total": _add(due, interest), "late": late, "services": sheet.number("services.value"), "paid": sheet.heads("paid")}


def percent_of(category: str, on: dt.date) -> str:
    try:
        return f"{rules.value('composition_rate', on, category).normalize():f}"
    except BusinessRuleError:
        return "-"


def cmp08(sheet: Sheet) -> list[dict]:
    ret, n = sheet.ret, cmp08_values(sheet)
    if ret.nil:
        return [_nil_statement(ret)]
    outs = []
    for k, said in COMPOSITION_ROWS:
        row = sheet.row(f"out.{k}", said, ("value",), low=0)
        row["rate"] = percent_of(k, ret.period_end)
        row["cells"].update({h: {"value": v, "editable": False} for h, v in n["taxes"][k].items()})
        outs.append(row)
    services = {**sheet.row("services", "Of these, services (not taken to return)", ("value",), low=0), "note": "For the limit on services of a composition taxpayer"}
    late = f"{n['late']} days late, on {pay_day(ret):%d-%m-%Y}" if n["late"] else f"Due on {ret.due_date:%d-%m-%Y}"
    rows = [*outs, heading("Inward Supplies"), *within(1, *(sheet.row(k, said, ("value", "igst", "cess") if k == "in.IMPS" else sums.VALUES, twins=True, low=0) for k, said in INWARD_ROWS)),
            shown("due", "Total Tax payable", n["due"], "sub"), {**sheet.row("interest", "Interest payable", HEADS, n["counted"], low=0, from_="the days after the due date"), "note": late}, shown("total", "Tax & Interest payable", n["total"], "total"),
            sheet.row("paid", "Tax & Interest paid", HEADS, low=0)]
    return [{**_statement(rows), "notes": ["Inward supplies: only those on which the client pays the tax by reverse charge. Composition tax is paid in cash. There is no credit to set off."]},
            _block([services], ("value",), title="Not taken to the return", first="For the limit on services", quiet=True)]


def _statement(rows: list[dict]) -> dict:
    """The quarterly statement as one table."""
    return {**_block(totalled(rows), (*sums.VALUES, "tax"), ref="3", first="Outward Supplies", quiet=True), "rate_label": RATE_OF_TAX}


def _nil_statement(ret: GstReturn) -> dict:
    """The same rows, and nothing can be typed in them."""
    none, no_tax = dict.fromkeys(sums.VALUES, ZERO), dict.fromkeys(HEADS, ZERO)
    rows = [{**shown(f"out.{k}", said, none), "rate": percent_of(k, ret.period_end)} for k, said in COMPOSITION_ROWS]
    rows += [heading("Inward Supplies"), *within(1, *(shown(k, said, none) for k, said in INWARD_ROWS)), shown("due", "Total Tax payable", no_tax, "sub"), shown("interest", "Interest payable", no_tax), shown("total", "Tax & Interest payable", no_tax, "total"), shown("paid", "Tax & Interest paid", no_tax)]
    return {**_statement(rows), "notes": ["A nil statement: no supplies, no inward supplies with reverse charge and no tax in the quarter."]}


def nil_question(ret: GstReturn) -> dict:
    """What stands over the statement, with the list it is answered from."""
    return {"label": lists.NAMES[lists.NIL_STATEMENT], "value": "yes" if ret.nil else "no", "options": lists.options(lists.NIL_STATEMENT)}


def gstr4_outward(sheet: Sheet) -> list[dict]:
    """Rate by rate, without customers: composition tax is a part of the turnover. So nothing of it can come from a GSTR-1."""
    ret = sheet.ret
    quarters = [cmp08_values(Sheet(q)) for q in ret.registration.returns.filter(form="CMP08", period_start__gte=ret.period_start, period_end__lte=ret.period_end)]
    rows, taxes = [], []
    for k, said in COMPOSITION_ROWS:
        start = sum((q["out"][k] for q in quarters), ZERO)
        row = sheet.row(f"6.{k}", said, ("value",), {"value": start}, low=0, from_="CMP-08 of the year")
        tax = composition_tax(sheet.number(f"6.{k}.value", start), k, ret.period_end)
        row["rate"] = percent_of(k, ret.period_end)
        row["cells"].update({h: {"value": v, "editable": False} for h, v in tax.items()})
        rows.append(row), taxes.append(tax)
    inward = dict.fromkeys(HEADS, ZERO)
    for g in GstInward.objects.filter(ret=ret).exclude(inward_kind__in=("B2B", "URDN")).prefetch_related("lines"):
        for x in g.lines.all():
            for h in HEADS:
                inward[h] += getattr(x, h) + (x.state_cess if h == "cess" else ZERO)
    due = {h: sum((t.get(h, ZERO) for t in taxes), ZERO) + inward[h] for h in HEADS}
    stated = _add(dict.fromkeys(HEADS, ZERO), *(q["due"] for q in quarters))
    before = ret.period.start - dt.timedelta(days=1)
    fy = Period.containing("YEAR", before).financial_year
    from .registrations import turnover as aggregate
    turnover, from_, note = aggregate(ret.registration, fy), "the portal", ""
    if turnover is None:  # the portal has not said it: what this GSTIN had is a beginning, but the figure is that of the PAN
        turnover, where = history.turnover_in_state(ret.registration, fy)
        from_ = "the portal" if where == "portal" else "the returns kept here"
        note = "Only this GSTIN. Aggregate turnover is that of all GSTINs of the PAN: add the others." if turnover is not None else "Of all GSTINs of the PAN."
    last = sheet.row("turnover", f"Aggregate turnover of FY {fy}", ("value",), None if turnover is None else {"value": turnover}, low=0, from_=from_)
    last["note"] = note
    return [_block([last], ("value",), title="Last year", ref="3"), {**_block(rows, ("value", "cgst", "sgst"), title="Rate-wise Outward supplies", ref="6", notes=("A total for each rate, without customers. It starts from the four quarterly statements.",)), "rate_label": RATE_OF_TAX},
            _block([shown("inward", "Tax on inward supplies with reverse charge", inward), shown("due", "Tax of the year", due, "sub"), shown("stated", "Declared with CMP-08", stated), shown("rest", "Still payable (negative: declared too much)", {h: due[h] - stated[h] for h in HEADS}, "total")],
                   HEADS, title="Against the quarterly statements", ref="5")]


# ---------------------------------------------------------------- PMT-06

FIXED, SELF = "FIXED", "SELF"
FIXED_SUM, SELF_ASSESSED = "Fixed Sum Method", "Self-assessment"


def quarter_of(reg: GstRegistration, month: Period) -> GstReturn | None:
    quarter = Period.containing(QUARTER, month.start)
    return reg.returns.filter(form="GSTR1", period_start=quarter.start, period_end=quarter.end).first()


def last_return(reg: GstRegistration, month: Period) -> tuple[GstReturn | None, Period]:
    """The GSTR-3B before this quarter, and what its period was: a quarter or a month."""
    day = Period.containing(QUARTER, month.start).start - dt.timedelta(days=1)
    found = reg.returns.filter(form="GSTR3B", period_end=day).first()
    if found:
        return found, found.period
    scheme = reg.scheme_on(day)
    return None, Period.containing(QUARTER if scheme and scheme.scheme == "QRMP" else MONTH, day)


def month_values(reg: GstRegistration, month: Period, payment: GstPayment | None) -> dict:
    """Both ways of working out the payment, as numbers, and the interest on what was paid late or too little."""
    sheet = Sheet(payment=payment)
    before, period = last_return(reg, month)
    cash = set_off(Sheet(before), with_months=False)["cash_tax"] if before else None
    paid_in_cash = sheet.heads("last", cash)
    fixed = {h: rules.fixed_sum(paid_in_cash[h], period, month) for h in HEADS}
    sales, iff = quarter_of(reg, month), reg.returns.filter(form="IFF", period_start=month.start, period_end=month.end).first()
    own = sums.outward([r for r in (sales, iff) if r], month)
    tax = {h: rupee(own["3.1(a)"].get(h, ZERO) + own["3.1(b)"].get(h, ZERO)) for h in HEADS}
    reverse, credit = sheet.heads("reverse"), sheet.heads("credit")
    used = setoff.use_credit(tax, credit)
    assessed = {h: tax[h] - sum((v for (_, t), v in used.items() if t == h), ZERO) + reverse[h] for h in HEADS}
    due_date = _due(reg, month, "PMT06")
    until = _due(reg, Period.containing(QUARTER, month.start), "GSTR3B")
    paid, interest = sheet.heads("paid"), dict.fromkeys(HEADS, ZERO)
    should = {FIXED: fixed, SELF: assessed}.get(payment.method if payment else "")
    late = max(0, (payment.paid_on - due_date).days) if should and payment.paid_on and due_date else 0
    if should and payment.paid_on and due_date and until:
        for h in HEADS:  # paid late: until that day; too little: until the return of the quarter, whose own interest begins there
            interest[h] = _interest(min(paid[h], should[h]), late, month.end) + _interest(should[h] - paid[h], (until - due_date).days, month.end)
    return {"sheet": sheet, "before": before, "period": period, "cash": cash, "known": before is not None or any(k.startswith("last.") for k in sheet.typed), "fixed": fixed, "tax": tax, "assessed": assessed,
            "due_date": due_date, "until": until, "paid": paid, "interest": interest, "late": late, "should": should}


def pmt06(reg: GstRegistration, month: Period, payment: GstPayment | None) -> tuple[Sheet, dict]:
    """Both ways side by side, with what each means for the interest."""
    n = month_values(reg, month, payment)
    sheet, before, period, due_date, until, known = n["sheet"], n["before"], n["period"], n["due_date"], n["until"], n["known"]
    f_total, s_total = sum(n["fixed"].values()), sum(n["assessed"].values())
    rate = rules.value("interest_late_tax", month.end).normalize()
    part = rules.value("qrmp_fixed_sum", month.start, period.type).normalize()
    short = max(ZERO, s_total - f_total)
    example = f" If only the fixed sum of Rs {rules.rupees(f_total)} were paid under this method, Rs {rules.rupees(short)} would be short: Rs {rules.rupees(_interest(short, 1, month.end))} for each day." if known and short else ""
    methods = [
        {"code": FIXED, "label": FIXED_SUM, "said": f"{part:f}% of the tax paid in cash {'in the last quarter' if period.type == QUARTER else 'for the last month'}", "heads": n["fixed"], "total": f_total, "known": known, "safe": True,
         "interest": f"No interest, even if the tax of {month.end:%B} is higher, if the whole sum is paid by {due_date:%d-%m-%Y} and the rest with GSTR-3B by {until:%d-%m-%Y}."},
        {"code": SELF, "label": SELF_ASSESSED, "said": f"The tax of {month.end:%B} itself, after credit", "heads": n["assessed"], "total": s_total, "known": True, "safe": False,
         "interest": f"{rate:f}% a year on any shortfall, from {due_date:%d-%m-%Y}.{example}"},
    ]
    last = sheet.row("last", f"Tax paid in cash with GSTR-3B {period.label}", HEADS, n["cash"], whole=True, low=0, from_=f"{before} kept here" if before else "")
    out = {
        "period": month.label, "due_date": due_date, "methods": methods, "method": payment.method if payment else "", "paid_on": payment.paid_on if payment else None, "challan_no": payment.challan_no if payment else "",
        "amount": payment.amount if payment else None, "interest": sum(n["interest"].values()), "late": n["late"], "sections": [
            _block([last], HEADS, title=FIXED_SUM, notes=("" if known else f"GSTR-3B {period.label} is not kept here. Enter the tax it paid in cash.", f"{before} is not marked as filed yet, so this may still change." if before and before.filed_on is None else "",
                                                         f"Not for someone who has not filed GSTR-3B {period.label}.")),
            _block([shown("tax", f"Tax on the sales of {month.end:%B} entered so far", n["tax"]), sheet.row("reverse", "Tax on purchases with reverse charge", HEADS, whole=True, low=0),
                    sheet.row("credit", "Credit that can be used: balance and ITC of the month", HEADS, whole=True, low=0), shown("assessed", "To be paid", n["assessed"], "total")], HEADS, title=SELF_ASSESSED),
            _block([sheet.row("paid", "Paid", HEADS, whole=True, low=0)], HEADS, title="Payment", notes=("If the ledgers hold enough for the tax, or there is no tax, nothing has to be paid for the month.",))]}
    return sheet, out


@transaction.atomic
def record_payment(reg: GstRegistration, month: Period, payment: GstPayment, data: dict):
    """{use}: takes the sum of that method as what is paid. {method, paid_on, challan_no}: what was paid, and when."""
    if data.get("use"):
        payment.method = data["use"]
        payment.save()
        should = month_values(reg, month, payment)["should"]
        if should is None:
            raise BusinessRuleError("Choose the Fixed Sum Method or Self-assessment.")
        for h in HEADS:
            _put({"payment": payment}, f"paid.{h}", {"said": NAMES[h], "whole": True, "low": 0}, should[h])
    if "method" in data:
        if data["method"] not in ("", FIXED, SELF):
            raise BusinessRuleError("Choose the Fixed Sum Method or Self-assessment.")
        payment.method = data["method"]
    if "challan_no" in data:
        payment.challan_no = str(data["challan_no"] or "").strip().upper()[:30]
    if "paid_on" in data:
        day = entries._day(data["paid_on"], "Paid on") if data["paid_on"] else None
        if day and not month.end < day <= timezone.localdate():
            raise BusinessRuleError(f"Paid on: after {month.end:%d-%m-%Y} and not in the future.")
        if day and not payment.method:
            raise BusinessRuleError("Say first which method the payment follows: the interest depends on it.")
        payment.paid_on = day
    payment.amount = sum(deposits([payment]).values()) if payment.paid_on else None
    payment.save()


def _due(reg, period: Period, form: str) -> dt.date | None:
    from .registrations import dues
    return next((d.due_date for d in dues(reg, period.start, period.end) if d.form == form and d.period == period), None)


# ---------------------------------------------------------------- as one form, and typing into it

FORMS = {"OUT": outward, "ITC": itc, "EXI": exempt_inward, "SET": setoff_form, "CMP": cmp08, "OUT4": gstr4_outward}


def form(ret: GstReturn, key: str) -> tuple[Sheet, list[dict]]:
    if ret.form in ("GSTR9", "GSTR9C"):
        from . import annual  # late: the annual forms are made with this module
        return annual.form(ret, key)
    if key not in FORMS or key not in [k for k, _, _ in forms.fixed_of(ret.form, ret.period)]:
        raise BusinessRuleError(f"{ret} has no schedule '{key}'.", status_code=404)
    sheet = Sheet(ret)
    return sheet, FORMS[key](sheet)


@transaction.atomic
def put(sheet: Sheet, key: str, value):
    """Types a figure into a form, or takes it away (blank). The form says what can be typed and how."""
    owner = {"ret": sheet.ret} if sheet.ret else {"payment": sheet.payment}
    if sheet.ret:
        sheet.ret.hold_open()
    spec = sheet.inputs.get(key)
    if spec is None:
        raise BusinessRuleError(f"Nothing is typed at '{key}'.")
    if key in sheet.portal:
        return entries.enter(sheet.ret, key, value)
    if spec.get("change"):
        raise BusinessRuleError(f"{spec['said']}: {CHANGE}", code="worked_out")
    if spec.get("shut") and value not in (None, ""):
        raise BusinessRuleError(spec["shut"], code="shut")
    _put(owner, key, spec, value)
    twin = spec["twin"]
    if twin and twin in sheet.inputs and sheet.typed.get(twin) == sheet.typed.get(key):  # equal halves: the other follows
        _put(owner, twin, sheet.inputs[twin], value)


def _put(owner: dict, key: str, spec: dict, value, reason: str = ""):
    row = GstFigure.objects.filter(**owner, key=key).first()
    if value in (None, ""):
        if row:
            row.delete()
        return
    n = entries._number(value, spec["said"])
    if spec["whole"] and n != n.to_integral_value():
        raise BusinessRuleError(f"{spec['said']}: {WHOLE}", code="whole")
    if spec["low"] is not None and n < spec["low"]:
        raise BusinessRuleError(f"{spec['said']}: not below {spec['low']}.")
    row = row or GstFigure(**owner, key=key)
    row.value, row.reason = n.quantize(Decimal("0.01")), reason
    row.save()


@transaction.atomic
def change(sheet: Sheet, values: dict, reason: str):
    """Has another figure where one is worked out: {key: value}, all of one group, with the reason. All blank: back to what is
    worked out. The split of the credit is changed as a whole, so that it can be looked at as a whole."""
    ret = sheet.ret
    if ret is None or not isinstance(values, dict) or not values:
        raise BusinessRuleError("Nothing is changed here.")
    ret.hold_open()
    groups = {sheet.inputs.get(k, {}).get("change") for k in values}
    if None in groups or len(groups) != 1:
        raise BusinessRuleError("Only what is worked out is changed this way, one row or one split at a time.")
    group = groups.pop()
    of_group = {k: spec for k, spec in sheet.inputs.items() if spec.get("change") == group}
    before = {k: sheet.typed.get(k) for k in of_group}
    back = all(v in (None, "") for v in values.values())
    reason = " ".join(entries.writable(reason).split())[:GstFigure._meta.get_field("reason").max_length]
    if not back and not reason:
        raise BusinessRuleError("Say why another figure is right here. The reason goes into the change log.", code="reason")
    worked = {k: spec["worked"] for k, spec in of_group.items()}
    wanted = dict.fromkeys(of_group) if back else {k: values[k] if k in values else before[k] for k in of_group}
    if group == "use" and not back:  # every place of the split is kept: a proposal that moves later does not mix with it
        wanted = {k: worked[k] if v in (None, "") else v for k, v in wanted.items()}
        wanted = dict.fromkeys(of_group) if all(entries._number(v, of_group[k]["said"]) == worked[k] for k, v in wanted.items()) else wanted
    for k, v in wanted.items():
        if k in values or group == "use":
            same = group != "use" and v not in (None, "") and entries._number(v, of_group[k]["said"]) == worked[k]
            _put({"ret": ret}, k, of_group[k], None if same else v, reason)
    now = Sheet(ret)
    if group == "use":
        said = wrong_split(set_off(now))
        if said:
            raise BusinessRuleError(said, code="split")
    told = [f"{of_group[k]['said']}: {'worked out' if before[k] is None else f'Rs {rules.rupees(before[k])}'} -> {'worked out' if now.typed.get(k) is None else f'Rs {rules.rupees(now.typed[k])}'}" for k in of_group if before[k] != now.typed.get(k)]
    if told:
        audit_event(ret, "gst_changed", f"{reason or 'Back to what is worked out'}. {'; '.join(told)}", field=f"6.{group}")


@transaction.atomic
def set_autofill(ret: GstReturn, on: bool):
    ret.hold_open()
    if not on and ret.autofill and by_itself(ret):
        raise BusinessRuleError(f"{ret} takes its sales from GSTR-1, GSTR-1A and IFF by itself. Type over a figure to have another one.", code="by_itself")
    if on:
        why = why_no_autofill(ret)
        if why:
            raise BusinessRuleError(why, code="not_filed")
        from . import kept
        for f in ret.figures.filter(key__regex=r"^3\.1\([abce]\)"):  # what was typed there is replaced
            f.delete()
        with kept.one_record(ret, "Replaced by the figures of GSTR-1 when auto-fill was turned on."):
            for row in GstInterState.objects.filter(ret=ret):
                row.remove()
    ret.autofill = on
    ret.save()


@transaction.atomic
def set_nil(ret: GstReturn, on: bool):
    ret.hold_open()
    if ret.form != "CMP08":
        raise BusinessRuleError(f"{ret} has no nil statement here.")
    if on and ret.figures.exclude(value=0).exists():
        raise BusinessRuleError("There are figures in this statement. Clear them first if the quarter was nil.", code="not_nil")
    ret.nil = on
    ret.save()
