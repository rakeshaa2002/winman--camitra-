"""
What is checked in GSTR-9 and GSTR-9C before they go to the portal.

Neither of them can be corrected once it is filed, and GSTR-9C not even by another return. So what is missing is an error
here and stops the return; it is not a remark to be read over:

  GSTR-9    a transaction found in the next year's returns that nobody has looked at (it could be in the wrong year), and a
            return of the year that is here and not filed (its figures are in no row)
  GSTR-9C   a difference without its reason, a figure of the audited accounts that is not entered, the particulars, the
            certificate and the documents the form asks for in that year

A DIFFERENCE IS NOT AN ERROR. Two sets of books never agree to the rupee. What is an error is one that is not explained.
"""
from __future__ import annotations

from django.utils import timezone

from . import annual, certify, hsn, registrations, rules, yearend
from .models import GstHsn, GstReturn
from .periods import Period
from .sums import HEADS, ZERO

NEEDED = {"5A": "Turnover as per the audited financial statement", "12A": "ITC as per the audited financial statement"}


def _said(schedule: str, row: str, text: str, do: str, code: str = "") -> dict:
    return {"schedule": schedule, "row": row, "text": text, "do": do, "code": code}


def findings(ret: GstReturn) -> tuple[list[dict], list[dict]]:
    """(errors, warnings), each about one schedule."""
    n = annual.work(ret)
    return (_of_9 if ret.form == "GSTR9" else _of_9c)(ret, n)


def _names(labels: list[str], most: int = 4) -> str:
    return ", ".join(labels[:most]) + (f" and {len(labels) - most} more" if len(labels) > most else "")


def _of_9(ret, n: annual.Gstr9) -> tuple[list, list]:
    errors, warnings, reg, fy = [], [], ret.registration, ret.financial_year
    year, w, today = Period.year(fy), yearend.window(fy), timezone.localdate()
    if year.end >= today:
        errors.append(_said("", "", f"FY {fy} runs until {year.end:%d-%m-%Y}. Its annual return is made after that.", "Wait for the end of the year.", "early"))
    unfiled = [*n.year.unfiled, *yearend.summaries(reg, fy)["unfiled"]]
    if unfiled:
        errors.append(_said("", "", f"Not filed yet: {_names([str(r) for r in unfiled])}. Only what was filed is in this return, and the portal opens GSTR-9 when every GSTR-1 and GSTR-3B of the year is filed.", "File them, or record here that they were filed.", "unfiled"))
    open_ones = [x for x in n.found if x.standing in (yearend.FOUND, yearend.POSSIBLE) and not n.confirmed(x)]
    if open_ones:
        changed = sum(x.source in n.decisions for x in open_ones)
        errors.append(_said("NEXT", "", f"{len(open_ones)} transaction{'s' if len(open_ones) != 1 else ''} of FY {fy} found in the returns of {w.label} {'are' if len(open_ones) != 1 else 'is'} not confirmed"
                            + (f" ({changed} changed since)" if changed else "") + f": {_names([x.name for x in open_ones])}.", "Open the list, look at each, and confirm what goes into tables 10 and 11.", "unconfirmed"))
    for form, what in (("GSTR1", "GSTR-1"), ("GSTR3B", "GSTR-3B")):
        missing = yearend.missing_months(reg, fy, form)
        known = {str(r.period.label) for r in unfiled if r.form == form}
        missing = [m for m in missing if m not in known]
        if missing:
            warnings.append(_said("", "", f"{what} of {', '.join(missing)}: no filed return is kept here, so it is not in the figures. Take them from the portal, or type them.", ""))
    late = [x for x in n.found if x.standing in (yearend.LATE, yearend.UNFILED)]
    if late:
        warnings.append(_said("NEXT", "", f"Left out of tables 10 and 11: {_names([f'{x.name} ({x.why})' for x in late], 3)}.", ""))
    if n.year.earlier:
        warnings.append(_said("NEXT", "", f"Left out of items 4 to 7, because {'they are' if len(n.year.earlier) != 1 else 'it is'} of the preceding financial year: {_names([x['name'] for x in n.year.earlier])}. {'They belong' if len(n.year.earlier) != 1 else 'It belongs'} to tables 10 to 14 of the GSTR-9 before.", ""))
    if w.filed_until and today <= w.filed_until:
        warnings.append(_said("NEXT", "", f"Returns filed up to {w.filed_until:%d-%m-%Y} can still have transactions of this year. Look again after that.", ""))
    off = {h: v for h, v in n.of("6J").items() if v}
    if off:
        warnings.append(_said("ITC", "", f"6J is not zero ({_heads(off)}): the credit split up in 6B to 6H is not the credit taken in GSTR-3B. Credit of the preceding year does not belong in items 6 and 7.", ""))
    one_row = {h: v for h, v in n.of("7C").items() if v}
    if one_row and not any(k.startswith(("7A2.", "7C.", "7D.", "7E.")) for k in n.sheet.typed):
        warnings.append(_said("ITC", "", f"7C has the whole of row 4(B)(1) of GSTR-3B ({_heads(one_row)}), which is for rules 38, 42 and 43 and s.17(5) together. Here each of them has its own row: split it.", ""))
    over = {h: v for h, v in n.of("8D").items() if v < 0}
    if over:
        warnings.append(_said("ITC", "", f"8D is below zero ({_heads(over)}): more credit was taken than the suppliers declared. The department asks about it.", ""))
    typed = [x.ref + " " + annual.said(x.label, fy) for k, x in n.lines.items() if k.startswith(("T10@", "T11@")) and k in n.given and any(n.sheet.typed.get(f"{k}.{c}", n.given[k].get(c)) != n.given[k].get(c) for c in x.names)]
    if typed:
        warnings.append(_said("NEXT", "", f"Typed over, so different from what was found in the returns: {_names(typed)}.", ""))
    differ = sorted({n.lines[k].ref for k, of in n.given.items() if k in n.lines for c, v in of.items() if (cell := n.sheet.portal.get(f"{n.actual(k)}.{c}")) and not cell.converted and abs(cell.value - v) > 1})
    if differ:
        warnings.append(_said("", "", f"The portal has other figures than the returns kept here in {', '.join(differ)}. The portal's are used. Ours are shown beside them.", ""))
    unknown = n.paid_unknown()
    if unknown and any(n.of(f"9_{h}").get("payable") for h in HEADS):
        warnings.append(_said("TAX", "", f"Table 9: what was paid is not known, because the GSTR-3B of {', '.join(unknown)} {'are' if len(unknown) != 1 else 'is'} not kept here. So it is not said here whether tax of the year is still to be paid. Take table 9 from the portal, or enter what was paid.", ""))
    unpaid = sorted({x.ret.period_end: x.ret.period.label for x in n.found if n.counts(x) and x.line.startswith("4") and not x.paid}.items())
    if unpaid and not any(f"14_{h}.paid" in n.sheet.portal or n.sheet.typed.get(f"14_{h}.paid") is not None for h in HEADS):
        warnings.append(_said("TAX", "", f"Table 14: no filed GSTR-3B of {', '.join([label for _, label in unpaid])} is kept here, so the tax of what was declared then counts as not paid. If it was paid, enter it under Tax paid in table 14.", ""))
    more = {h: of["tax"] for h, of in n.additional().items() if of["tax"]}
    if more:
        warnings.append(_said("TAX", "", f"Additional liability of Rs {rules.rupees(sum(more.values()))} ({_heads(more)}): no GSTR-3B has paid it. It is paid with DRC-03, not with this return.", ""))
    if ret.due_date and today > ret.due_date and not any(n.of(f"19_{h}")["payable"] for h in ("cgst", "sgst")):
        warnings.append(_said("TAX", "", f"{(today - ret.due_date).days} days after the due date {ret.due_date:%d-%m-%Y}, and no late fee is entered in table 19.", ""))
    warnings += _of_hsn(ret, n)
    due = next((d for d in registrations.dues(reg, year.start, year.end) if d.form == "GSTR9C"), None)
    if due and due.needed is None and ret.with_9c is None:
        warnings.append(_said("", "", f"GSTR-9C: {due.note} Say whether it is needed, so that it is not forgotten.", ""))
    return errors, warnings


def _heads(of: dict) -> str:
    return ", ".join(f"{annual.NAMES[h]} Rs {rules.rupees(v)}" for h, v in of.items() if v)


def _of_hsn(ret, n) -> list[dict]:
    if annual.schedule(ret, "HSN").optional:
        return []
    rows, need = list(GstHsn.objects.filter(ret=ret, supplied_to="")), hsn.digits_needed(ret)
    sold = n.table["5N"]["value"]
    if not rows:
        return [_said("HSN", "", "Nothing is entered in the HSN-wise summary of outward supplies, and there were sales.", "")] if sold else []
    out, short = [], sorted({r.hsn_code for r in rows if len(r.hsn_code) < need.digits})
    if short:
        out.append(_said("HSN", "", f"HSN {_names(short)}: {need.digits} digits are needed. {need.why}", ""))
    rest = sold - sum((r.taxable_value for r in rows), ZERO)
    if abs(rest) > 1:
        out.append(_said("HSN", "", f"Rs {rules.rupees(abs(rest))} of the turnover in 5N is {'missing in' if rest > 0 else 'too much in'} the HSN-wise summary.", ""))
    return out


def _of_9c(ret, n: annual.Gstr9c) -> tuple[list, list]:
    errors, warnings = [], []
    if n.first is None and not ret.filed_on:
        return [_said("", "", ret.shut() or "GSTR-9 of this year is not filed.", "File GSTR-9 first.", "shut")], []
    for key, what in NEEDED.items():
        if not any(k.startswith(f"{key}.") for k in n.sheet.typed):
            errors.append(_said(n.lines[key].schedule, n.lines[key].ref, f"{n.lines[key].ref}, {what}, is not entered.", "Enter it. If there was none, enter 0.", "missing"))
    for key, line in n.lines.items():
        if line.names != ["text"] or line.schedule == "EXPN" and not n.entered_table_14():
            continue
        off = {c: v for c, v in n.of(line.folds_into).items() if v}
        said, total = n.texts.get(key, ""), n.lines[line.folds_into]
        amounts = ", ".join(f"{annual.NAMES[c]} Rs {rules.rupees(v)}" for c, v in off.items())
        if off and not said:
            errors.append(_said(line.schedule, total.ref, f"{total.ref} {total.label}: {amounts}. Its reason in table {line.ref} is missing.", "Say what the difference comes from, for example 'Round off'. It does not have to be zero.", "reason"))
        elif said and not off:
            warnings.append(_said(line.schedule, total.ref, f"Table {line.ref} has a reason, but there is no difference in {total.ref}.", ""))
    for key in annual.NAMED:
        line = n.lines[key]
        bare = [v for i in n.others(key) if (v := n.sheet.number(f"{key}~{i}.value")) and not n.texts.get(f"{key}~{i}")]
        if bare:
            errors.append(_said(line.schedule, line.ref, f"{line.ref} {line.label}: Rs {rules.rupees(sum(bare))} without a name.", "Say in the row what it is.", "unnamed"))
    errors += [_said("CERT", who, what, do, "certification") for who, what, do in certify.problems(ret)]
    taken = {k: v for k, v in (n.first.frozen["for_9c"] if n.first else {}).items()}
    changed = sorted({n.lines[k.rpartition(".")[0]].ref for k in taken if (c := n.sheet.portal.get(k)) and c.converted})
    if changed:
        warnings.append(_said("", "", f"{_names(changed)}: turned into an input, so no longer the figure of GSTR-9 as it was filed.", ""))
    owed = {h: sum(of.values(), ZERO) for h, of in n.additional().items()}
    if any(owed.values()):
        warnings.append(_said("PAY1", "", f"Rs {rules.rupees(sum(owed.values()))} is to be paid after this reconciliation ({_heads(owed)}). It is paid with DRC-03.", ""))
    gaps = [n.lines[k].ref for k in ("5R", "7G") if n.of(k)["value"] < 0] + (["9R"] if any(v < 0 for v in n.of("9R").values()) else [])
    if gaps and not any(owed.values()):
        warnings.append(_said("PAY1", "", f"{_names(gaps)}: the accounts have more than GSTR-9, and nothing is entered as payable in table {n.lines['P1A'].ref}.", ""))
    return errors, warnings


