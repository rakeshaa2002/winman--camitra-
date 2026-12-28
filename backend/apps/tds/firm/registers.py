"""
The reports of a client for a year, over all its TANs, forms and quarters: on the screen, in Excel, as PDF and as Word.

Each figure comes from the function that fills the screen of the return. The returns that count are the latest of each quarter.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce, TruncMonth

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.gst.paper import AMOUNT, COUNT, DATE, NUMBER, TEXT, Paper, Table
from apps.gst.periods import MONTH, Period, start_of

from .. import challans, checks, interest, law, returns
from ..certs import service as certs
from ..demo import stamp
from ..models import QUARTERLY, REJECTED, SALARY, Deductee, TanRegistration, TdsCertificate, TdsChallan, TdsChallanAllocation, TdsDeduction, TdsDefault, TdsReturn
from ..rights import masked
from .dues import DEPOSIT, Office

ZERO = Decimal(0)


class Asked:
    """The client, the year and what else was picked, with the returns that count."""

    def __init__(self, firm, client, given: dict):
        self.firm, self.client, self.fy = firm, client, str(given.get("fy") or "")
        tans = TanRegistration.objects.filter(firm=firm, client=client)
        if self.fy not in {y["fy"] for t in (*tans, None) for y in returns.years(t)}:
            raise BusinessRuleError("Pick a year.")
        self.picked = []
        if given.get("tan"):
            tans = tans.filter(pk=given["tan"] if str(given["tan"]).isdigit() else 0)
            if not tans:
                raise BusinessRuleError("Pick a TAN of this client.")
            self.picked.append(f"TAN {masked(tans[0].tan)}")
        self.office = Office(firm, tans)
        self.tans = self.office.tans
        rets = TdsReturn.objects.filter(tan__in=self.tans, fy=self.fy, superseded=False)
        self.purpose = given.get("purpose") if given.get("purpose") in dict(QUARTERLY) else ""
        if self.purpose:
            rets = rets.filter(purpose=self.purpose)
            self.picked.append(f"Form {self.number(self.purpose)}")
        self.quarter = int(given["quarter"]) if str(given.get("quarter") or "") in ("1", "2", "3", "4") else 0
        if self.quarter:
            rets = rets.filter(quarter=self.quarter)
            self.picked.append(f"Q{self.quarter}")
        self.rets = list(rets.select_related("tan__client", "tan__firm", "firm").defer("as_filed").order_by("tan_id", "purpose", "quarter"))
        self.rows = TdsDeduction.objects.filter(ret__in=[r.pk for r in self.rets])
        self.words = law.of_year(self.fy).words
        self.full = False
        self._names: dict = {}

    def number(self, purpose: str) -> str:
        return law.form_of_year(purpose, self.fy).number

    def nature(self, purpose: str, code: str) -> tuple[str, str]:
        """Label and name of a section or payment code."""
        if purpose not in self._names:
            self._names[purpose] = {s["code"]: (s["label"], s["name"]) for s in law.sections(self.firm.pk, purpose, start_of(self.fy))}
        return self._names[purpose].get(code, (code, ""))

    def pan(self, p: Deductee) -> str:
        return (p.pan if self.full else masked(p.pan)) or p.get_pan_state_display()

    def tan(self, pk: int) -> str:
        t = self.tans[pk]
        return masked(t.tan) + (f", {t.branch}" if t.branch else "")

    def paper(self, title: str, tables: list[Table], *notes: str, apart: bool = False) -> Paper:
        return stamp(Paper(f"{title} {self.fy}", [f"{self.client.name}. {self.words['year']} {self.fy}", *([f"Only: {', '.join(self.picked)}"] if self.picked else [])], tables,
                     [*(n for n in notes if n), f"As on {clock.today():%d-%m-%Y}."], apart=apart), (t.demo for t in self.tans.values()))


# ---------------------------------------------------------------- the deductions, three ways

def by_deductee(a: Asked) -> Paper:
    t = Table("By deductee", [("Name", TEXT), ("PAN", TEXT), ("Form", TEXT), (a.words["code"], TEXT), ("Nature", TEXT), ("Payments", COUNT), ("Amount", AMOUNT), ("Tax", AMOUNT)])
    people = Deductee.objects.in_bulk(set(a.rows.order_by().values_list("deductee", flat=True)))
    rows = a.rows.order_by().values("deductee", "ret__purpose", "code").annotate(n=Count("id"), amount=Sum("amount"), tax=Sum("total"))
    for r in sorted(rows, key=lambda r: (people[r["deductee"]].name.lower(), r["deductee"], r["ret__purpose"], r["code"])):
        label, name = a.nature(r["ret__purpose"], r["code"])
        t.add(people[r["deductee"]].name, a.pan(people[r["deductee"]]), a.number(r["ret__purpose"]), label, name, r["n"], r["amount"], r["tax"])
    return a.paper("Deductions by deductee", [t.total()])


def by_section(a: Asked) -> Paper:
    t = Table(f"By {a.words['code'].lower()}", [("Form", TEXT), (a.words["code"], TEXT), ("Nature", TEXT), ("Payees", COUNT), ("Payments", COUNT), ("Amount", AMOUNT), ("Tax", AMOUNT), ("With a challan", AMOUNT), ("Without a challan", AMOUNT)])
    rows = a.rows.order_by("ret__purpose", "code").values("ret__purpose", "code").annotate(who=Count("deductee", distinct=True), n=Count("id"), amount=Sum("amount"), tax=Sum("total"), loose=Sum("total", filter=Q(challan=None)))
    for r in rows:
        label, name = a.nature(r["ret__purpose"], r["code"])
        loose = r["loose"] or ZERO
        t.add(a.number(r["ret__purpose"]), label, name, r["who"], r["n"], r["amount"], r["tax"], r["tax"] - loose, loose)
    return a.paper(f"Deductions by {a.words['code'].lower()}", [t.total()], "A payee with two kinds of payment is counted in both lines.")


def by_month(a: Asked) -> Paper:
    t = Table("By month", [("Month", TEXT), ("Form", TEXT), ("Payments", COUNT), ("Amount", AMOUNT), ("Tax", AMOUNT), ("With a challan", AMOUNT), ("Without a challan", AMOUNT), ("Last day for the deposit", DATE)])
    rows = a.rows.annotate(m=TruncMonth(Coalesce("deducted_on", "paid_on"))).order_by("m", "ret__purpose").values("m", "ret__purpose", "ret__tan").annotate(n=Count("id"), amount=Sum("amount"), tax=Sum("total"), loose=Sum("total", filter=Q(challan=None)))
    lines: dict = {}
    for r in rows:
        line = lines.setdefault((r["m"], r["ret__purpose"]), [0, ZERO, ZERO, ZERO, r["ret__tan"]])
        for i, v in enumerate((r["n"], r["amount"], r["tax"], r["loose"] or ZERO)):
            line[i] += v
    for (m, purpose), (n, amount, tax, loose, tan) in lines.items():
        month = Period.containing(MONTH, m)
        t.add(month.label, a.number(purpose), n, amount, tax, tax - loose, loose, a.office.last_day(DEPOSIT, purpose, month, tan) if tax else None)
    return a.paper("Deductions by month", [t.total()], "By the month in which the tax was deducted; a payment without tax stands in the month in which it was paid.")


# ---------------------------------------------------------------- challans and checks

def challan_register(a: Asked) -> Paper:
    t = Table("Challans", [("TAN", TEXT), ("Date", DATE), ("BSR code", TEXT), ("Serial no.", TEXT), ("Form", TEXT), ("Quarter", TEXT), (a.words["code"], TEXT), ("Tax", AMOUNT), ("Interest", AMOUNT), ("Fee", AMOUNT), ("Other", AMOUNT), ("Total", AMOUNT),
                           ("Used", AMOUNT), ("Not used", AMOUNT), ("Checked", TEXT)])
    found = TdsChallan.objects.filter(tan__in=a.tans, fy=a.fy)
    if a.purpose:
        found = found.filter(purpose=a.purpose)
    if a.quarter:
        found = found.filter(quarter=a.quarter)
    found = list(found.prefetch_related("codes").order_by("tan_id", "date", "id"))
    spent = challans.used([c.pk for c in found])
    for c in found:
        codes = [a.nature(c.purpose, c.section)[0]] if c.section else [a.nature(c.purpose, x.code)[0] for x in c.codes.all()]
        used = spent.get(c.pk, ZERO)
        t.add(a.tan(c.tan_id), c.date, c.bsr, c.serial_no, a.number(c.purpose), f"Q{c.quarter}", ", ".join(codes), c.tax_paid, c.interest, c.fee, c.other, c.total, used, c.tax_paid - used, "Book entry" if c.book_entry else c.get_check_state_display())
    return a.paper("Challan register", [t.total()], "Used: by the deductions of all forms and quarters. A minus under Not used means that more was linked than was paid.")


def interest_lines(a: Asked) -> Paper:
    t = Table(f"Interest, section {a.words['late_interest']}", [("Form", TEXT), ("Quarter", TEXT), ("Name", TEXT), (a.words["code"], TEXT), ("Tax", AMOUNT), ("Paid or credited", DATE), ("Deducted", DATE), ("Last day", DATE), ("Deposited", DATE), ("Interest", AMOUNT),
                                                               ("Paid", AMOUNT), ("Open", AMOUNT)])
    f = Table(f"Late fee, section {a.words['late_fee']}", [("Form", TEXT), ("Quarter", TEXT), ("Last day", DATE), ("Filed", DATE), ("Days late", COUNT), ("Fee", AMOUNT), ("Paid", AMOUNT), ("Open", AMOUNT)])
    notes = []
    for ret in a.rets:
        number, got = a.number(ret.purpose), interest.report(ret)
        for x in got["lines"]:
            if x["asked"]:
                t.add(number, f"Q{ret.quarter}", x["name"], x["code"], x["tax"], x["paid_on"], x["deducted_on"], x["due"], x["deposited_on"], x["asked"], x["paid"], x["left"])
        notes.append(got["note"])
        fee = interest.late_fee(ret)
        if fee["fee"] or fee["paid"]:
            f.add(number, f"Q{ret.quarter}", fee["due"], ret.filed_on, fee["days"], fee["fee"], fee["paid"], fee["left"])
    f.total()
    if len(f.rows) > 1 and f.strong:
        f.rows[-1][4] = ""  # days of different returns are not added up
    return a.paper("Interest and late fee", [t.total(), f], *dict.fromkeys(notes), "Only what bears interest or a fee. Tax that is not deposited, and a return that is not filed, are counted up to today.")


def short_deduction(a: Asked) -> Paper:
    t = Table("Short and excess deduction", [("Form", TEXT), ("Quarter", TEXT), ("Name", TEXT), ("PAN", TEXT), (a.words["code"], TEXT), ("Amount", AMOUNT), ("Rate used %", NUMBER), ("Deducted", AMOUNT), ("Rate due %", NUMBER), ("Tax due", AMOUNT), ("Short", AMOUNT), ("Excess", AMOUNT), ("How", TEXT)])
    e = Table("Salary: tax of the year", [("Employee", TEXT), ("PAN", TEXT), ("Total income", AMOUNT), ("Tax of the year", AMOUNT), ("Deducted here", AMOUNT), ("Other TDS", AMOUNT), ("Short", AMOUNT), ("Excess", AMOUNT), ("Note", TEXT)])
    by_hand = 0
    for ret in a.rets:
        for x in checks.deducted_and_due(ret):
            by_hand += x["result"] == checks.BY_HAND
            if x["short"]:
                t.add(a.number(ret.purpose), f"Q{ret.quarter}", x["name"], x["pan"], x["code"], x["amount"], x["rate_used"], x["tax"], x["rate_due"], x["tax_due"], max(x["short"], ZERO), max(-x["short"], ZERO), ". ".join(s for s in (x["why"], x["note"]) if s))
        for x in checks.employees(ret):
            if x["short"]:
                e.add(x["name"], x["pan"], x["income"], x["tax_due"], x["tax"], x["elsewhere"], max(x["short"], ZERO), max(-x["short"], ZERO), x["note"])
    tables = [t.total()] + ([e.total()] if any(r.purpose == SALARY and r.quarter == 4 for r in a.rets) else [])
    return a.paper("Short deduction", tables, f"{by_hand} deductions have to be checked by hand: no rate is loaded for them." if by_hand else "")


def pan_list(a: Asked) -> Paper:
    t = Table("PANs", [("Name", TEXT), ("PAN", TEXT), ("State", TEXT), ("Name in the records", TEXT), ("Checked on", DATE), ("Forms", TEXT), ("Payments", COUNT), ("Tax", AMOUNT)])
    forms, count, tax = defaultdict(set), defaultdict(int), defaultdict(lambda: ZERO)
    for r in a.rows.order_by().values("deductee", "ret__purpose").annotate(n=Count("id"), tax=Sum("total")):
        forms[r["deductee"]].add(a.number(r["ret__purpose"]))
        count[r["deductee"]] += r["n"]
        tax[r["deductee"]] += r["tax"]
    for p in Deductee.objects.filter(pk__in=count).order_by("name", "id"):
        t.add(p.name, a.pan(p), p.get_check_state_display() if p.pan_state == "GIVEN" else p.get_pan_state_display(), p.check_name, p.checked_at.date() if p.checked_at else None, ", ".join(sorted(forms[p.pk])), count[p.pk], tax[p.pk])
    return a.paper("PAN list", [t.total()])


# ---------------------------------------------------------------- certificates, and the year in one table

def certificate_list(a: Asked) -> Paper:
    t = Table("Certificates", [("Name", TEXT), ("PAN", TEXT), ("Certificate", TEXT), ("Quarter", TEXT), ("Amount", AMOUNT), ("Tax", AMOUNT), ("State", TEXT), ("Last day", DATE), ("Given to", TEXT), ("Given on", DATE)])
    for ret in _filed(a):
        q = certs.Quarter(ret)
        for x in q.lines:
            c = x.cert
            t.add(x.person.name, a.pan(x.person), f"Form {q.form}", "Year" if ret.purpose == SALARY else f"Q{ret.quarter}", x.amount, x.tax, STATES.get(x.state, "No valid PAN: none is given"), q.due, c.sent_to if c else "", c.sent_on.date() if c and c.sent_on else None)
    return a.paper("Certificate list", [t.total()], "Certificates come from filed returns only.")


STATES = dict(TdsCertificate.STATES)


def _filed(a: Asked) -> list[TdsReturn]:
    """The last filed return of each quarter that leads to certificates."""
    last = {}
    found = TdsReturn.objects.filter(tan__in=a.tans, fy=a.fy, locked=True).exclude(status=REJECTED).exclude(Q(purpose=SALARY) & ~Q(quarter=4))
    if a.purpose:
        found = found.filter(purpose=a.purpose)
    if a.quarter:
        found = found.filter(quarter=a.quarter)
    for r in found.select_related("tan__client", "tan__firm", "firm").order_by("number"):
        last[(r.tan_id, r.purpose, r.quarter)] = r
    return [last[k] for k in sorted(last)]


def year_summary(a: Asked) -> Paper:
    t = Table("The year by quarter", [("TAN", TEXT), ("Form", TEXT), ("Quarter", TEXT), ("Payees", COUNT), ("Amount", AMOUNT), ("Tax", AMOUNT), ("Without a challan", AMOUNT), ("Interest paid", AMOUNT), ("Fee paid", AMOUNT), ("State", TEXT), ("Last day", DATE), ("Filed", DATE),
                                      ("Receipt no.", TEXT), ("Defaults", AMOUNT)])
    sums = {r["ret"]: r for r in a.rows.order_by().values("ret").annotate(who=Count("deductee", distinct=True), amount=Sum("amount"), tax=Sum("total"), loose=Sum("total", filter=Q(challan=None)))}
    paid = {(r["challan__tan"], r["purpose"], r["quarter"]): r for r in TdsChallanAllocation.objects.filter(challan__tan__in=a.tans, fy=a.fy).order_by().values("challan__tan", "purpose", "quarter").annotate(interest=Sum("interest"), others=Sum("others"))}
    open_ = {(r["ret__tan"], r["ret__purpose"], r["ret__quarter"]): r["n"] for r in TdsDefault.objects.filter(ret__tan__in=a.tans, ret__fy=a.fy, settled="").order_by().values("ret__tan", "ret__purpose", "ret__quarter").annotate(n=Sum("amount"))}
    held = {(r.tan_id, r.purpose, r.quarter): r for r in a.rets}
    for (tan, purpose, quarter), q in sorted(a.office.quarters(a.fy).items()):
        if not q["expected"] or (a.purpose and purpose != a.purpose) or (a.quarter and quarter != a.quarter):
            continue
        r, p = held.get((tan, purpose, quarter)), paid.get((tan, purpose, quarter), {})
        s = sums.get(r.pk, {}) if r else {}
        t.add(a.tan(tan), a.number(purpose), f"Q{quarter}", s.get("who", 0), s.get("amount") or ZERO, s.get("tax") or ZERO, s.get("loose") or ZERO, p.get("interest") or ZERO, p.get("others") or ZERO,
              (returns.called(r) + ": " if r.number else "") + r.get_status_display() if r else "Not begun", q["due"], q["regular_on"], r.token_no if r else "", open_.get((tan, purpose, quarter), ZERO))
    return a.paper("TDS and TCS by quarter", [t.total()], "Filed: the day of the regular return. The rest is of the latest return of the quarter.")


REPORTS: dict[str, tuple[str, Callable[[Asked], Paper]]] = {
    "year": ("Year by quarter", year_summary), "deductee": ("Deductions by deductee", by_deductee), "section": ("Deductions by section", by_section), "month": ("Deductions by month", by_month),
    "challans": ("Challan register", challan_register), "interest": ("Interest and late fee", interest_lines), "short": ("Short deduction", short_deduction), "pans": ("PAN list", pan_list), "certificates": ("Certificate list", certificate_list)}
WITH_PANS = ("deductee", "pans", "certificates")


def make(firm, client, kind: str, given: dict, full: bool = False) -> Paper:
    if kind not in REPORTS:
        raise BusinessRuleError("There is no such report.", status_code=404)
    a = Asked(firm, client, given)
    a.full = full and kind in WITH_PANS
    return REPORTS[kind][1](a)
