"""
What the columns of a register are.

Tally writes a column for each ledger, under the client's own name for it: "Purchase GST @ 28%", "CGST 28%", "Fright Charges
Gst". The rate of tax is in the name and nowhere else, so there is nothing to parse: which column is what, and at which rate,
is said once by the preparer and then kept for the client (imports.LedgerMap), over periods and years.

A column is decided when the preparer said so, when an earlier import did, or when it is one of the few that every register
has (date, party, number, GSTIN, total). What is only guessed from a name is shown as a guess and does not count.
"""
from __future__ import annotations

import re
from decimal import Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.imports.models import LedgerMap, StagedImport

from .. import gstin as gst_number
from .. import rules
from .sheets import plain

SALES, PURCHASES = "TALLY_SALES", "TALLY_PURCHASES"
GSTIN, NAME, DATE, NO, VALUE, TAXABLE, IGST, CGST, SGST, CESS, ROUND, NONE = "gstin", "name", "date", "no", "value", "taxable", "igst", "cgst", "sgst", "cess", "round", "na"
NA = "NA"
TO = [(GSTIN, "GSTIN"), (NAME, "Customer / Supplier Name"), (DATE, "Invoice Date"), (NO, "Invoice No."), (VALUE, "Invoice value"), (TAXABLE, "Taxable value"), (IGST, "IGST"), (CGST, "Central Tax"),
      (SGST, "State Tax"), (CESS, "Cess"), (ROUND, "Round off (adjust in Taxable value)"), (NONE, "NA")]
WITH_RATE = (TAXABLE, IGST, CGST, SGST, CESS)
ONCE = (GSTIN, NAME, DATE, NO, VALUE)
SETTING = "Show party's GSTIN/UIN"

# headings every register has, the best first. What Tally calls the number of a purchase is its own; the supplier's is another column
_PARTY = ("party name", "party", "name of party", "particulars")
HEADINGS = {
    SALES: {DATE: ("invoice date", "bill date", "date", "voucher date", "vch date"), NAME: ("customer name", "buyer name", "buyer", "customer", *_PARTY),
            NO: ("invoice no", "invoice number", "bill no", "voucher no", "vch no", "voucher number"), VALUE: ("gross total", "invoice value", "invoice amount", "bill amount", "total amount")},
    PURCHASES: {DATE: ("supplier invoice date", "voucher ref date", "voucher ref.date", "invoice date", "bill date", "date", "voucher date"), NAME: ("supplier name", "supplier", *_PARTY),
                NO: ("supplier invoice no", "supplier invoice number", "voucher ref no", "voucher ref.no", "vch ref no", "ref no", "ref.no", "invoice no", "bill no"), VALUE: ("gross total", "invoice value", "invoice amount", "bill amount", "total amount")},
}
GSTIN_HEADING = re.compile(r"gst ?in|gst (no|number|reg)|\buin\b|gst registration")
NO_MEANING = {"voucher type", "vch type", "vch no", "voucher no", "voucher number", "voucher ref no", "voucher ref.no", "voucher ref date", "voucher ref.date", "supplier invoice no", "supplier invoice date", "narration", "quantity", "alt units", "alt.units", "rate", "value",
              "order no", "order no & date", "terms of payment", "other references", "terms of delivery", "consignee", "address", "state", "country", "place of supply", "date", "particulars", "sales tax no", "cst no", "pan", "pan no", "pan it no",
              "service tax no", "cost centre", "despatch doc no", "gst registration type", "registration type"}


def known(purpose: str, heading: str) -> bool:
    return heading in NO_MEANING or bool(GSTIN_HEADING.search(heading)) or any(heading in names for names in HEADINGS[purpose].values())


def gstin_column(headings: list[str], rows: list[list[str]]) -> int | None:
    """By its heading, or by what is in it: a column under another name still counts."""
    for i, h in enumerate(headings):
        if GSTIN_HEADING.search(plain(h)) and "type" not in plain(h):
            return i
    for i in range(len(headings)):
        if any(i < len(r) and r[i] and not gst_number.problem(gst_number.normalise(r[i])) for r in rows):
            return i
    return None


def without_gstin(purpose: str) -> str:
    book = "Sales Register" if purpose == SALES else "Purchase Register"
    return (f"This export has no column with the GSTIN of the parties. Without it no row can go into B2B, so half of the return could not be made. In Tally open the {book}, press F12 (Configure), set '{SETTING}' to Yes, and export it again. "
            "If the column is there, the row of the headings was not found: correct it below.")


def rates(start, end) -> list[str]:
    """Rates that hold on some day of the period, as text."""
    return [f"{r.normalize():f}" for r in sorted({*rules.options("gst_rate", start), *rules.options("gst_rate", end)})]


# ---------------------------------------------------------------- what is known of a file's columns

def latest(client_id: int, purpose: str) -> LedgerMap | None:
    return LedgerMap.objects.filter(client=client_id, purpose=purpose).order_by("-version").first()


def propose(headings: list[str], purpose: str, client_id: int, gstin_at: int | None, all_rates: list[str]) -> list[dict]:
    """[{column, to, rate, how}] in the order of the file. how: saved, structure, suggested, or blank where nothing is known."""
    held = latest(client_id, purpose)
    saved = {plain(e["column"]): e for e in held.entries} if held else {}
    out, taken = [], set()
    first = {to: next((h for name in names for h in headings if plain(h) == name), None) for to, names in HEADINGS[purpose].items()}
    for i, h in enumerate(headings):
        of = saved.get(plain(h))
        if of:
            out.append({"column": h, "to": of["to"], "rate": of["rate"], "how": "saved"})
        elif i == gstin_at:
            out.append({"column": h, "to": GSTIN, "rate": NA, "how": "structure"})
        elif to := next((t for t, name in first.items() if name == h), None):
            out.append({"column": h, "to": to, "rate": NA, "how": "structure"})
        elif plain(h) in NO_MEANING or GSTIN_HEADING.search(plain(h)):
            out.append({"column": h, "to": NONE, "rate": NA, "how": "structure"})
        else:
            out.append({"column": h, "to": "", "rate": "", "how": ""})
        if out[-1]["to"] in ONCE:  # what was said earlier comes first; a second column for the same thing is asked about
            if out[-1]["to"] in taken:
                out[-1] = {"column": h, "to": NONE, "rate": NA, "how": "suggested"}
            taken.add(out[-1]["to"])
    sold_at = {_rate_in(e["column"]) for e in out if _guess(e["column"]) == TAXABLE} | {e["rate"] for e in out if e["to"] == TAXABLE}
    for e in out:
        if not e["how"]:
            to = _guess(e["column"])
            if to:
                e.update(to=to, rate=_guess_rate(e["column"], to, sold_at, all_rates), how="suggested")
    return out


def _guess(name: str) -> str:
    n = plain(name)
    for pattern, to in ((r"round", ROUND), (r"\bcess\b", CESS), (r"igst|integrated", IGST), (r"cgst|central tax", CGST), (r"sgst|utgst|state tax", SGST), (r"exempt|nil rated|non gst|zero rated", TAXABLE), (r"%|@", TAXABLE)):
        if re.search(pattern, n):
            return to
    return ""


def _rate_in(name: str) -> str:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", name) or re.search(r"@\s*(\d+(?:\.\d+)?)", name)
    return f"{Decimal(m[1]).normalize():f}" if m else ""


def _guess_rate(name: str, to: str, sold_at: set[str], all_rates: list[str]) -> str:
    if to not in WITH_RATE:
        return NA
    found = _rate_in(name)
    if not found:
        return NA if to == TAXABLE and re.search(r"exempt|nil|non", plain(name)) else ""
    double = f"{(Decimal(found) * 2).normalize():f}"
    if to in (CGST, SGST) and found not in sold_at and (double in sold_at or double in all_rates):
        return double  # "CGST 9%" is the half of 18%
    return found


def undecided(entries: list[dict]) -> list[str]:
    return [e["column"] for e in entries if e["how"] in ("", "suggested") or not e["to"] or not e["rate"]]


# ---------------------------------------------------------------- the preparer's word

def decide(entries: list[dict], changes: list[dict], all_rates: list[str]) -> list[dict]:
    """changes: [{column, to?, rate?} or {column, agree: true}]. Nothing is saved for the client yet."""
    by_name = {e["column"]: dict(e) for e in entries}
    for ch in changes:
        e = by_name.get(ch.get("column"))
        if e is None:
            raise BusinessRuleError(f"The file has no column '{ch.get('column')}'.")
        if ch.get("agree"):
            if e["to"] and e["rate"]:
                e["how"] = "chosen"
            continue
        if "to" in ch:
            if ch["to"] not in dict(TO):
                raise BusinessRuleError(f"{e['column']}: choose where it goes from the list.")
            e["to"] = ch["to"]
            if e["to"] not in WITH_RATE:
                e["rate"] = NA
            elif "rate" not in ch and (e["rate"] in ("", NA)):
                e["rate"] = _rate_in(e["column"]) if _rate_in(e["column"]) in all_rates else ""
        if "rate" in ch:
            rate = str(ch["rate"] or "")
            if rate not in ("", NA) and rate not in all_rates and rate != e["rate"]:
                raise BusinessRuleError(f"{e['column']}: {rate}% is not a rate of GST in this period.")
            e["rate"] = rate if e["to"] in WITH_RATE or not e["to"] else NA
        e["how"] = "chosen"
    out = [by_name[e["column"]] for e in entries]
    for to in ONCE:
        same = [e["column"] for e in out if e["to"] == to]
        if len(same) > 1:
            raise BusinessRuleError(f"{dict(TO)[to]}: only one column can be it, not {' and '.join(same)}. Set the other to NA first.", code="twice")
    return out


def missing(entries: list[dict]) -> list[str]:
    """What no register can do without."""
    there = {e["to"] for e in entries}
    return [dict(TO)[to] for to in (GSTIN, DATE, NO, TAXABLE) if to not in there]


@transaction.atomic
def keep(imp: StagedImport, entries: list[dict]) -> LedgerMap:
    """The mapping of this file as the client's: the version there is, if it says all of it already, or the next one."""
    open_ = undecided(entries)
    if open_:
        raise BusinessRuleError(f"{len(open_)} column{'s' if len(open_) != 1 else ''} not decided yet: {', '.join(open_[:8])}. A column without a meaning for GST is set to NA.", code="undecided", details={"columns": open_})
    lacking = missing(entries)
    if lacking:
        raise BusinessRuleError(f"No column is {' or '.join(lacking)}. Without {'it' if len(lacking) == 1 else 'them'} no invoice can be made.", code="incomplete")
    held = latest(imp.client_id, imp.kind)
    before = {plain(e["column"]): e for e in held.entries} if held else {}
    now = {plain(e["column"]): {"column": e["column"], "to": e["to"], "rate": e["rate"]} for e in entries}
    new = [e["column"] for k, e in now.items() if k not in before]
    changed = [e["column"] for k, e in now.items() if k in before and (e["to"], e["rate"]) != (before[k]["to"], before[k]["rate"])]
    if held and not new and not changed:
        return held
    said = "; ".join(x for x in (f"new: {', '.join(new)}" if new and held else "", f"changed: {', '.join(changed)}" if changed else "") if x) or "First version"
    return LedgerMap.objects.create(firm=imp.firm, client=imp.client, purpose=imp.kind, version=held.version + 1 if held else 1, entries=[*({**before, **now}).values()], change=said[:500])
