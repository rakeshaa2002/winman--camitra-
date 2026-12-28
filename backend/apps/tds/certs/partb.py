"""
Part B of the certificate for a salary, and the statement of perquisites. Part A is made by TRACES and only by TRACES.

Every figure is the one that was filed: it stands in the return as it was on the day of filing (filing.service.snapshot), and it came there
from the salary engine. Nothing is worked out here. Until it is signed, Part B is a draft and says so across every page.
"""
from __future__ import annotations

import re
from decimal import Decimal

from apps.core import clock, paper_pdf
from apps.core.ay import ay_of, previous_year_end
from apps.core.exceptions import BusinessRuleError
from apps.gst.paper import AMOUNT, TEXT, Paper, Table
from apps.gst.periods import start_of
from apps.gst.rules import rupees
from apps.imports.parser import PERQUISITES

from .. import demo, fields, law
from ..filing.service import as_filed
from ..models import TdsForm, TdsReturn

ZERO = Decimal(0)
DRAFT = "DRAFT"
FOOT = "Part B is prepared by the employer with CA Mitra. Part A is issued by TRACES."
# a line of the salary form -> its line in the statement of perquisites; every other one is a benefit without a line of its own
LINE_OF = {"accommodation": "accommodation", "house": "accommodation", "car": "cars", "servants": "servants", "help": "servants", "utilities": "utilities", "loan": "loans", "transport": "travel", "ltc": "travel",
           "food": "meals", "meal": "meals", "education": "education", "school": "education", "gifts": "gifts", "gift": "gifts", "club": "club", "asset_used": "asset_use", "asset": "asset_use",
           "asset_bought": "asset_transfer", "esop": "options", "esop_deferred": "options", "retirement_excess": "fund_excess", "superannuation": "fund_excess", "epf": "fund_excess", "accretion": "fund_growth"}
OTHERS = "others"


class OwnPart:
    """What the employer adds to the certificates of one filed return: the return of the last quarter, which has the salaries of the year."""

    def __init__(self, ret: TdsReturn):
        was = as_filed(ret)
        self.ret, self.form, self.own = ret, law.form_of_year(ret.purpose, ret.fy), was["deductor"]["data"]
        self.salaries = {s["deductee_id"]: s for s in was.get("salaries") or [] if (s.get("figures") or {}).get("by")}
        self.words = law.of_year(ret.fy).words

    def why_not(self, payee_id: int) -> str:
        """"" if Part B can be made for this employee."""
        if not self.form.own_part:
            return f"The lines of Part B of Form {self.form.certificate} are not loaded for {self.words['year']} {self.ret.fy}. Take it from TRACES."
        s = self.salaries.get(payee_id)
        if s is None:
            return "This employee has no salary of the year in the filed return."
        return "" if s["figures"]["by"].get(s["regime"]) else "The salary of this employee is not worked out for the regime that was filed."

    def papers(self, payee_id: int, tax: Decimal, draft: bool) -> list[Paper]:
        if why := self.why_not(payee_id):
            raise BusinessRuleError(why, code="no_part_b", status_code=409)
        s = self.salaries[payee_id]
        head, end = self._head(s), self._signing(draft)
        return [p for p in (part_b(self.form, s, head, end), perquisites(self.form, s, tax, head, end)) if p]

    def made(self, payee_id: int, tax: Decimal, draft: bool) -> bytes:
        """Part B with the statement of perquisites, as one PDF."""
        out = self.papers(payee_id, tax, draft)
        for p in out:
            p.mark = DRAFT if draft else ""
            demo.stamp(p, [self.ret.tan.demo])
        return paper_pdf.pdf(*out, foot=FOOT)

    def _head(self, s: dict) -> list[str]:
        ret, own, p, ay = self.ret, self.own, s["payee"], ay_of(self.ret.fy)
        address = ", ".join(x for x in (*(own.get(k, "") for k in ("door", "building", "post", "road", "area", "city", "district")), law.code_name("STATE", ret.law, own.get("state") or ""), own.get("pincode", "")) if x)
        first, last = start_of(ret.fy), previous_year_end(ay)
        since, until = fields.date(p.get("employed_from")), fields.date(p.get("employed_to"))
        return [f"Name and address of the Employer: {own.get('name') or ret.tan.client.name}{', ' + address if address else ''}", f"PAN of the Deductor: {own.get('pan') or 'not entered'}", f"TAN of the Deductor: {ret.tan.tan}",
                f"Name of the Employee: {p['name']}{', ' + p['designation'] if p.get('designation') else ''}", f"PAN of the Employee: {p['pan'] or 'not entered'}",
                f"{self.words['year']}: {ret.fy}. Assessment Year: {ay}.", f"Period with the Employer: {max(since, first) if since else first:%d-%m-%Y} to {min(until, last) if until else last:%d-%m-%Y}"]

    def _signing(self, draft: bool) -> list[str]:
        name, father, post = (self.own.get(k) or "" for k in ("p_name", "p_father", "p_designation"))
        said = f"I, {name or '____________'}{', son / daughter of ' + father if father else ''}, working as {post or '____________'}, certify that the information given above is true, complete and correct and is based on the books of account, documents, TDS statements and other available records."
        return [said, "Place: ____________     Date: ____________     Signature: ________________________", f"Draft of {clock.today():%d-%m-%Y}. It is not a certificate until it is signed." if draft else "Not valid without a signature."]


def _figure(f: dict, what: str) -> Decimal:
    """"tax+cess-rebate": the figures of the salary, added up and taken off."""
    return sum((Decimal(str(f.get(name) or 0)) * (-1 if sign == "-" else 1) for sign, name in re.findall(r"([+-]?)(\w+)", what)), ZERO)


def _exempt(f: dict) -> list[tuple[str, Decimal]]:
    said = lambda x: x["label"] if x["section"] in ("", "other") or x["section"] in x["label"] else f"{x['label']}, {x['section']}"
    return [(said(x), Decimal(str(x["amount"]))) for x in f.get("exempt_lines") or []]


def _deducted(f: dict) -> list[tuple[str, Decimal]]:
    out = []
    for x in f.get("deductions") or []:
        gross, allowed = Decimal(str(x["gross"] or 0)), Decimal(str(x["allowed"] or 0))
        if allowed or gross:
            out.append((f"Section {x['section']}" + (f" (paid or deposited: {rupees(gross)})" if gross != allowed else ""), allowed))
    return out


_LISTS = {"@exempt": _exempt, "@deductions": _deducted}


def part_b(of: TdsForm, s: dict, head: list[str], end: list[str]) -> Paper:
    f, form = s["figures"]["by"][s["regime"]], of.own_part
    t = Table("Salary paid, other income, and tax", [("No.", TEXT), ("Particulars", TEXT), ("Rs", AMOUNT), ("Rs", AMOUNT)])
    t.add("", f"{form['regime']}: {'Yes' if s['regime'] == 'new' else 'No'}")
    for no, words, what, how in form["lines"]:
        if how == "head":
            t.add(no, words, head=True)
            for said, amount in _LISTS.get(what, lambda f: [])(f):
                t.add("", said, amount)
        elif how == "part":
            t.add(no, words, _figure(f, what))
        else:
            t.add(no, words, "", _figure(f, what), strong=how == "total")
    if other := Decimal(str(s.get("other_tds") or 0)):
        t.add("", "Tax deducted by other employers, as reported", "", other)
    if other := Decimal(str(s.get("source_tds") or 0)):
        t.add("", "Tax deducted or collected on other income, as reported", "", other)
    return Paper(f"Form {of.certificate}, Part B: salary paid and tax", head, [t], end)


def perquisites(of: TdsForm, s: dict, tax: Decimal, head: list[str], end: list[str]) -> Paper | None:
    """None: there are neither perquisites nor profits in lieu of salary to state."""
    f = s["figures"]["by"][s["regime"]]
    m = lambda k: Decimal(str(f.get(k) or 0))
    if not m("s17_2") and not m("s17_3"):
        return None
    form = of.own_part["statement"]
    items = f.get("perquisites") or ([{"kind": "", "label": "Not split", "value": m("s17_2"), "recovered": ZERO, "net": m("s17_2")}] if m("s17_2") else [])
    lines, named = {key: [ZERO, ZERO, ZERO] for key, _, _ in PERQUISITES}, []
    for x in items:
        key = LINE_OF.get(x["kind"], OTHERS)
        for i, k in enumerate(("value", "recovered", "net")):
            lines[key][i] += Decimal(str(x[k]))
        if key == OTHERS:
            named.append(x["label"])
    t = Table("Valuation of the perquisites", [("No.", TEXT), ("Nature of the perquisite", TEXT), ("Value by the rules", AMOUNT), ("Recovered from the employee", AMOUNT), ("Taxable", AMOUNT)])
    for n, (key, label, _) in enumerate(PERQUISITES, 1):
        t.add(f"{n}.", f"{label}: {', '.join(dict.fromkeys(named))}" if key == OTHERS and named else label, *lines[key])
    t.add("", "Total value of perquisites", *(sum((v[i] for v in lines.values()), ZERO) for i in range(3)), strong=True)
    t.add("", form["profits"], "", "", m("s17_3"), strong=True)
    by_employer = sum((Decimal(str(x["amount"])) for x in f.get("exempt_lines") or [] if x["section"] == form["tax_by_employer"]), ZERO)
    d = Table("Tax", [("Particulars", TEXT), ("Rs", AMOUNT)])
    d.add("Tax deducted from the salary", tax)
    d.add("Tax paid by the employer on perquisites that are not in money", by_employer)
    d.add("Total tax", tax + by_employer, strong=True)
    return Paper(form["title"], [*head, f"Income under the head Salaries, without perquisites: {rupees(m('salaries') - m('s17_2'))}"], [t, d], end)
