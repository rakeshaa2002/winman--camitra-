"""
The validation layer: checks that stop a wrong return going out. Runs on every recalculation.

HOW A RESULT LINKS BACK TO A ROW
  Each check that fires produces a ValidationResult with a stable fingerprint (rule code + subject, e.g.
  "SAL009:block:41" for Employer-2) and an `affected` list of {row_id, node_key, label}: the computation_row ids
  the finding is about. The sheet uses those ids to jump to the row; the "request document" action uses the
  rule's document_type and the first affected row to create a DocumentRequest linked to that row and result.

ERRORS, WARNINGS, NOTES
  An error means the return is wrong or the portal would refuse it: it holds back approval and the e-return. A warning is
  a question, because the software does not know the answer: it holds nothing back. A note needs no answer.

RESOLVE / DISMISS, FOR AUDIT
  On each run, results whose check no longer fires are marked resolved (resolved_at set); if the same finding comes
  back it is reopened and any earlier acknowledgement is cleared. Errors block approval until resolved. A
  warning is dismissed one at a time, by a named user, with a reason (acknowledged_by, acknowledged_at, note), and stays in
  the list, struck through, for the reviewer. ValidationResult
  is a BaseModel, so every one of these changes -- opened, resolved, reopened, acknowledged -- is written to the
  append-only audit log with the user and time.
"""
from __future__ import annotations

from decimal import Decimal
from functools import cached_property

from django.utils import timezone

from apps.computation import deductions, forms, house
from apps.computation.engine import indian
from apps.computation.labels import Labels, spoken
from apps.computation.models import ImportedFigure
from apps.core import clock
from apps.core.reading import law
from apps.filing.joined import items_of
from apps.practice import regime_option

from .entries import EntryChecks
from .models import Document, ValidationResult, ValidationRule

ZERO = Decimal(0)

RULES = {
    # code: (severity, message template, document type that resolves it, description)
    "SAL001": ("error", "Standard deduction claimed more than once across employers: {claimed} claimed, {allowed} allowed.", "",
               "s.16(ia) is allowed once for the assessee, however many employers."),
    "SAL002": ("error", "TDS of {tds} claimed for TAN {tan} ({name}) is not in 26AS.", "FORM_26AS",
               "The employer has not deposited / reported it; the credit cannot be claimed until it appears in 26AS."),
    "SAL003": ("warning", "26AS shows salary TDS from {name} (TAN {tan}), but the return has no such employer. Was there another job during the year?", "FORM_16",
               "A forgotten job: the most common cause of notices."),
    "SAL004": ("warning", "TDS for TAN {tan} is {ours} in the return and {theirs} in 26AS. Which figure is right?", "FORM_26AS", ""),
    "SAL005": ("info", "Payroll used the {employer} regime; the return is filed under the {filing} regime.", "",
               "Allowed (the employee may switch at filing) but should be deliberate."),
    "SAL006": ("warning", "HRA exemption of {hra} is claimed. Is there a rent agreement to attach?", "RENT_AGREEMENT", ""),
    "SAL007": ("error", "Annual rent {rent} exceeds {limit} but the landlord's PAN is missing.", "LANDLORD_PAN",
               "CBDT Circular 8/2013: landlord PAN is required when annual rent exceeds the limit."),
    "SAL017": ("error", "Annual rent {rent} exceeds {limit} but the landlord's name is missing.", "LANDLORD_PAN", "The landlord's name and PAN are required when annual rent exceeds the limit."),
    "SAL008": ("warning", "Professional tax of {pt} is above the Rs {cap} a State may charge in a year. Was all of it paid for this year?", "", "Article 276(2)."),
    "SAL009": ("warning", "Salary from {employer} is entered. Is there a Form 16 to attach?", "FORM_16", ""),
    "SAL010": ("info", "{other} regime gives lower tax: {other_tax} against {this_tax} under the {this} regime.", "",
               "Shown both ways so the choice is deliberate."),
    "SAL011": ("info", "{count} employers each allowed standard deduction in their Form 16 (total {reported}); claimed once here. Expect tax payable.", "", ""),
    "SAL012": ("info", "26AS / AIS not loaded for this AY: TDS has not been matched.", "FORM_26AS", ""),
    "SAL014": ("error", "Salary is entered in two places for this employer, {employer}: {entries}.", "FORM_16", "An employer's salary is entered one way: as on the Form 16, in the detailed schedule or month by month. Two are right only for different months."),
    "SAL015": ("error", "ITR-2 and ITR-3 need the salary break-up. Move these figures to Salaries, allowances and perquisites.", "", "Schedule S of these forms asks for each part of the salary; the totals of a Form 16 are enough only for ITR-1 and ITR-4."),
    "SAL016": ("error", "{employer}: {amount} moved from the Form 16 is not split into its parts yet. Enter the parts and take them off this row, or delete it.{note}", "FORM_16", "The row keeps the taxable salary right until the break-up is entered."),
    "NPS001": ("error", "80CCD(2) is on the sheet, but no employer's salary has the 'Employer's contribution to NPS', so the deduction is 0.{typed}", "FORM_16", "The contribution is salary first (s.17(1)) and is deducted after that. The deduction takes its amount from the salary."),
    "NPS002": ("error", "{employer} paid {paid} to NPS, but no Basic salary is entered, so the limit and the deduction are 0.", "", "The limit u/s 80CCD(2) is a percentage of Basic + DA, for each employer by itself."),
    "DUP001": ("error", "'{row}' is on the sheet {count} times. The first row counts for every employer; the others do nothing.", "", ""),
    "JJA001": ("error", "80JJAA is allowed only against business income, and this return has none: the deduction on a cost of {cost} is 0.", "", "s.80JJAA: a business whose accounts are audited u/s 44AB."),
    "JJA002": ("error", "80JJAA, row {n}: the year of employment (1, 2 or 3) and the acknowledgement number of Form 10DA are needed.", "", "The deduction runs for three years, on the accountant's report in Form 10DA."),
    "REL001": ("error", "{row}: the salary has no {receipt}, so the relief is 0. Enter it in the salary, or remove the claim.", "", "The relief is on a receipt taxed this year; the return has none of this kind."),
    "REL002": ("error", "{row}: Enter {what}. The relief is 0 until then.", "", "Rule 21A compares this year's tax with that of the years the receipt belongs to."),
    "REL003": ("error", "{row}: the arrears of the years add up to {entered}, those in the salary to {in_salary}. The two must agree; the relief is 0 until then.", "", ""),
    "REL004": ("error", "{row}: Form 10E is needed before the return, and {why}.", "FORM_10E", "The department disallows the relief if Form 10E was not filed."),
    "REL005": ("error", "{row}, {year}: {why}. The relief is 0 until then.", "", "The tax of an earlier year is worked out by the rates of that year."),
    "REL006": ("error", "{row}: exemption u/s 10(10C) of {exempt} is claimed on the voluntary retirement payment. The exemption and this relief cannot both be claimed for the same payment.", "", "Proviso to s.89(1)."),
    "REL007": ("error", "{row}: the relief is 0. The rule for compensation on termination is still to be confirmed by the CA.", "", ""),
    "REL008": ("error", "{row}: the service was under {years} years, so there is no relief on this gratuity.", "", "Rule 21A(1)(b)."),
    "SAT001": ("error", "Self-assessment tax of {amount} paid on {on} has {missing}.", "", "The portal gives no credit for a challan it cannot find."),
    "ROW001": ("error", "'{row}' is added, but nothing is entered in it. Enter the amount or delete the row.", "", "A row somebody picked and left empty counts as 0 without a word. A typed 0 is an answer."),
    "ROW002": ("error", "'{row}' in {form}: {what}. Complete it or remove the row.", "", "A row picked inside a form that says too little to be counted."),
    "ITR001": ("error", "Residential status is {status}: ITR-1 is only for a resident (ordinarily resident).", "", ""),
    "ITR002": ("error", "Total income {ti} exceeds {limit}: ITR-1 cannot be used.", "", ""),
    "ITR003": ("error", "ITR-1 cannot be used: {flag} Yes.", "", ""),
    "ITR004": ("warning", "'{flag}' is not answered on the ITR Info screen. Has the client been asked?", "", ""),
    "ITR005": ("error", "Agricultural income {agri} exceeds {limit}: ITR-1 cannot be used.", "", ""),
    "ITR006": ("error", "LTCG u/s 112A {ltcg} exceeds {limit}: ITR-1 cannot be used.", "", ""),
    "VIA001": ("error", "{row}: {what}", "", ""),
    "VIA002": ("error", "{row}: the return also asks for {what}.", "", "Open \"...\" beside the row. The return file is held back until these are filled."),
    "HP001": ("error", "{house}: {what}{more}", "", "The form of this house, opened again under the present regime, still asks for this."),
    "ITR007": ("error", "{count} house properties: ITR-1 allows {limit}.", "", ""),
    "ITR008": ("error", "Brought-forward losses cannot be set off in ITR-1.", "", ""),
    "ITR009": ("error", "House property loss of {loss} is to be carried forward: ITR-1 cannot be used.", "", ""),
    "OVR001": ("warning", "{row}: computed {computed}; entered {entered}. Is the entered figure right?", "",
               "A person typed over a figure the software computes. It stays here until a reviewer clears it, and comes back if either figure changes."),
    "ITR011": ("error", "Relief u/s 90 to 91 of {relief} claimed: ITR-1 cannot be used.", "", "Foreign income and foreign tax credit need ITR-2."),
    "ITR021": ("error", "Salary of {amount} earned abroad: ITR-1 cannot be used.", "", "Income from outside India needs ITR-2."),
    "ITR012": ("warning", "Relief u/s 90 to 91 is claimed. Has Form 67 been filed? Its acknowledgement number is not entered.", "", "Form 67 is mandatory for foreign tax credit."),
    "ITR013": ("error", "Capital loss of {loss} u/s 112A must be carried forward: ITR-1 cannot be used.", "", ""),
    "ITR014": ("error", "Expenses of {expenses} deducted from bank interest: ITR-1 cannot be used.", "", "ITR-1 allows no deduction u/s 57 except on family pension."),
    "AIS001": ("warning", "AIS shows {what} of {theirs}; the computation has {ours}. Shortfall {short}. Is there a reason?", "",
               "Income the department already knows of. The e-return is held back until the shortfall is gone or someone records why it is right."),
    "ITR015": ("error", "Business or professional income of {income}: ITR-1 cannot be used.", "", ""),
    "ITR016": ("error", "Surcharge of {surcharge} arises: ITR-1 has no place for it.", "", ""),
    "ITR017": ("error", "Income u/s 89A of {income}: ITR-1 has no place for it.", "", ""),
    "ITR018": ("error", "Dividend from a foreign company of {income}: ITR-1 cannot be used.", "", "Foreign income needs ITR-2, with the schedules of foreign income and assets."),
    "TDS001": ("warning", "TDS u/s {section} was deducted by {name}. Is the income taxed at a special rate, or business income? ITR-1 cannot carry either.", "",
               "ITR-1 validation rules, Category B: the department questions these sections on ITR-1."),
    "ITR020": ("error", "{deduction}: ITR-1 has no place for this deduction. Use {form}.", "", ""),
    "ITR019": ("warning", "These answers are last year's, from A.Y. {ay}: {flags} Has the client confirmed them for this year?", "", "They are facts of one year. Confirm them on the ITR Info screen."),
    "HRA001": ("warning", "HRA exemption worked month by month is {ours}; the return's own schedule gives {theirs} for the whole year. Will you claim {ours}?", "",
               "ITR-1 validation rule 263 compares the claim with the least of the three yearly figures."),
    "SAL018": ("warning", "Tax of {paid} was paid abroad on the salary, but relief u/s 90 to 91 is claimed for {claimed}. Enter it in 'Relief u/s 90 to 91'.", "", "The relief needs Form 67."),
    "SAL019": ("warning", "'{row}': {what}. Has the CA confirmed this working? Tick 'Confirmed by the CA' on the row.", "", "The rule behind it depends on facts only the CA can check."),
    "SAL013": ("info", "Arrears of salary {arrears} received: check whether relief u/s 89 is available.", "", "Form 10E must be filed before the return."),
    "IMP001": ("warning", "{source} shows {what} of {theirs}; the computation has {ours}. Is the difference explained?", "",
               "The engine computes this row itself. The document's figure is compared, never copied."),
    "FRM001": ("info", "This return goes on {form}. This version computes the tax; it does not make the e-return for that form.", "", ""),
    "FRM002": ("warning", "{regime} is chosen. Has Form {form} been filed within the time allowed?", "", "Without the form the option is not valid."),
    "FRM003": ("warning", "This is an updated return u/s 139(8A). Has the additional tax u/s 140B been worked out? This version does not compute it.", "", ""),
    "FRM004": ("warning", "{section}: what are the acknowledgement number and the date of the original return? They are not entered.", "", ""),
    "FRM006": ("warning", "Interest and fee are worked out for filing by {date}, and that day has passed. On which day will the return be filed?", "", "Enter it as the expected filing date."),
    "REG001": ("warning", "The return of A.Y. {ay} has an option on the regime: {option}. Does it still hold? It is not entered on this return.", "", "Last year's data brings it over; or enter it beside the filing regime."),
    "REG002": ("error", "The option by Form {form} was withdrawn for A.Y. {ay}: with business income, {regime} cannot be chosen again.", "", "s.115BAC(6): the option can be withdrawn once, and not taken again while there is business or professional income."),
    "REG003": ("warning", "An option is in force: {option}. This return is under another regime. Has the option been withdrawn?", "", "With business or professional income it can be withdrawn only once."),
    "REG004": ("error", "{why} Change to the new regime, or enter the business income if there is any.", "", "A belated return without business or professional income is taxed under the new regime."),
    "SET001": ("warning", "{row} is not calculated ({where}); it would be {amount}. Is that intended?", "", "A setting leaves the interest out of the tax payable."),
    "SET002": ("warning", "Total income and tax are rounded to the nearest rupee ({where}). Is that intended? Sections 288A and 288B round to ten rupees, and the portal checks it.", "", ""),
    "FRM005": ("error", "{form} was chosen, but it cannot be used: {why}", "", ""),
    "CMP001": ("error", "Calculation problem at {where}: {message}", "", "A formula failed; the figure was counted as 0."),
}


# Earlier wordings. Only a text still exactly as seeded is replaced, never one the firm edited.
REPLACED = {
    "ITR002": ["Total income {ti} exceeds Rs 50 lakh: ITR-1 cannot be used."],
    "ITR005": ["Agricultural income {agri} exceeds Rs 5,000: ITR-1 cannot be used."],
    "ITR006": ["LTCG u/s 112A {ltcg} exceeds Rs 1,25,000: ITR-1 cannot be used."],
    "ITR009": ["Loss from house property {loss} exceeds the set-off limit: it must be carried forward (not ITR-1)."],
    "SAL003": ["26AS shows salary TDS from {name} (TAN {tan}) but the return has no such employer."],
    "SAL004": ["TDS for TAN {tan}: {ours} in the return, {theirs} in 26AS."],
    "SAL006": ["HRA exemption of {hra} claimed with no rent agreement attached."],
    "SAL008": ["Professional tax {pt} exceeds the Rs {cap} a year constitutional cap."],
    "SAL009": ["Salary from {employer} but no Form 16 attached."],
    "ITR003": ["ITR-1 not available: {flag}."],
    "ITR004": ["Re-confirm with the client: {flag} ({reason})."],
    "ITR012": ["Relief u/s 90 to 91 claimed but the Form 67 acknowledgement is not entered."],
    "IMP001": ["{source} shows {what} of {theirs}; the computation has {ours}."],
    "OVR001": ["{row}: computed {computed}; entered {entered}."],
    "FRM001": ["A return of {who} goes on {form}. This version computes the tax; it does not prepare that form."],
    "FRM003": ["Updated return u/s 139(8A): the additional tax u/s 140B is not computed in this version."],
    "FRM004": ["{section}: the acknowledgement number or the date of the original return is not entered."],
}


def ensure_rules() -> dict[str, ValidationRule]:
    existing = dict(law("validation rules", lambda: {r.code: r for r in ValidationRule.objects.all()}))
    for code, (sev, tmpl, doc, desc) in RULES.items():
        if code in existing and existing[code].message_template in REPLACED.get(code, ()):
            existing[code].message_template = tmpl
            existing[code].save()
        if code not in existing:
            existing[code] = ValidationRule.objects.create(code=code, severity=sev, message_template=tmpl,
                                                           document_type=doc, description=desc)
    return existing


def _rupees(v) -> str:
    v = Decimal(v).quantize(Decimal(1))
    s = str(abs(int(v)))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-" if v < 0 else "") + "Rs " + s


class Checker(EntryChecks):
    def __init__(self, comp, engine, result):
        self.c = comp
        self.e = engine
        self.r = result
        self.labels = Labels(engine.rules, engine.regime, engine)
        self.findings: list[dict] = []
        self.rows = engine.rows_by_node

    def fire(self, code, subject, affected=(), actions=(), **params):
        """actions: the buttons that put it right (entries.py)."""
        self.findings.append({"code": code, "subject": str(subject), "params": params,
                              "affected": [a for a in affected if a], "actions": list(actions)})

    @staticmethod
    def header(field, label):
        """A field at the top of the sheet."""
        return {"row_id": None, "node_key": None, "header": field, "label": label}

    def ref(self, row, label=None):
        if row is None:
            return None
        sd = self.e.schedules.get(row.id)
        return {"row_id": row.id, "node_key": row.sheet_node.key, "label": label or self.labels.of_row(row.sheet_node, row, sd.data if sd else None)}

    def employer_name(self, block):
        return block.meta.get("name") or self.labels.of_row(block.sheet_node, block)

    def salary_rows(self, block):
        return [r for key in ("pension", "sal_detail", "sal_monthly", "sal_form16", "sal_89a")
                for r in self.rows.get(key, []) if r.parent_row_id == block.id]

    def outputs(self, key, block=None):
        for r in self.rows.get(key, []):
            if block is None or r.parent_row_id == block.id:
                yield r, self.r.outputs.get(r.id, {})

    def run(self):
        self.tds_checks()
        if "salaries" not in self.e.sheet.absent:
            self.salary_checks()
        self.entry_checks()
        self.house_checks()
        self.deduction_checks()
        self.regime_check()
        if self.form.form == "ITR-1":
            self.findings += self.against_itr1
            self.on_itr1_checks()
        self.info_checks()
        self.return_checks()
        self.ais_checks()
        self.typed_over_checks()
        for where, message in self.r.errors.items():
            self.fire("CMP001", where, [], where=where, message=message)
        return self.findings

    @cached_property
    def against_itr1(self) -> list[dict]:
        """What rules ITR-1 out. Errors if the return is on ITR-1 all the same, otherwise the reasons for another form."""
        if not forms.itr1_possible(self.c.ay, self.c.assessee_status):
            return []
        kept, self.findings = self.findings, []
        self.itr1_checks()
        found, self.findings = self.findings, kept
        return found

    @cached_property
    def form(self) -> forms.Decision:
        """The form this return goes on, and why."""
        rules = ensure_rules() if self.against_itr1 else {}
        return forms.decide(self.c, self.e, self.r, [rules[f["code"]].message_template.format(**f["params"]) for f in self.against_itr1])

    def info_checks(self):
        """The facts of the ITR Info screen nobody has answered, and a form chosen against them."""
        from apps.filing.info import answers, carried, deciding, ruled_out
        from apps.filing.models import ItrField
        given = answers(self.c)
        last_year = carried(self.c)
        if last_year:
            names = [f.label for f in ItrField.objects.filter(ay=self.c.ay, form=self.form.form, key__in=last_year["keys"])]
            self.fire("ITR019", last_year["ay"], [{"row_id": None, "node_key": None, "info": last_year["keys"][0], "label": "ITR Info"}], ay=last_year["ay"], flags="; ".join(names) or "the eligibility flags")
        for f in deciding(self.c):
            if given.get(f.key) is None:
                self.fire("ITR004", f.key, [{"row_id": None, "node_key": None, "info": f.key, "label": f.label}], flag=f.label)
        if self.form.chosen and self.form.form != "ITR-1":
            keys = {f.label: f.key for f in deciding(self.c)}
            for label in ruled_out(self.c, self.form.form, given):
                self.fire("FRM005", f"{self.form.form}:{label}", [{"row_id": None, "node_key": None, "info": keys[label], "label": label}], form=self.form.form, why=f"{label} Yes.")

    def on_itr1_checks(self):
        for row, out in self.outputs("tds_tcs"):
            for en in out.get("entries", []):
                if en.get("section") in ("194IA", "194Q", "other") and Decimal(en.get("tds") or 0):
                    self.fire("TDS001", f"{en['section']}:{en.get('tan')}", [self.ref(row)], section={"other": "another section"}.get(en["section"], en["section"]), name=en.get("name") or en.get("tan") or "a deductor")

    def tds_checks(self):
        e, r = self.e, self.r
        blocks = self.rows.get("employer", [])
        # 26AS matching
        from apps.imports.models import Form26ASEntry
        entries = list(Form26ASEntry.objects.filter(client=self.c.client, ay=self.c.ay))
        salary_tds: dict[str, tuple] = {}
        for b in blocks:
            tan = (b.meta.get("tan") or "").upper()
            tds_rows = [x for x in self.rows.get("tds_salary", []) if x.parent_row_id == b.id]
            tds = sum((x.value or ZERO for x in tds_rows), ZERO)
            if tan:
                salary_tds[tan] = (b, tds, tds_rows[0] if tds_rows else None)
        if not entries:
            if any(v[1] for v in salary_tds.values()) or r.total("tds_tcs"):
                self.fire("SAL012", "26as", [])
        else:
            by_tan: dict[str, Decimal] = {}
            names: dict[str, str] = {}
            sal_tans = set()
            for en in entries:
                by_tan[en.tan] = by_tan.get(en.tan, ZERO) + en.tds_deposited
                names[en.tan] = en.deductor_name
                if en.section.startswith("192") and en.section != "192A":
                    sal_tans.add(en.tan)
            for tan, (b, tds, tds_row) in salary_tds.items():
                if tds and tan not in by_tan:
                    self.fire("SAL002", f"tan:{tan}", [self.ref(tds_row, f"TDS - {self.employer_name(b)}"), self.ref(b)],
                              tds=_rupees(tds), tan=tan, name=self.employer_name(b))
                elif tan in by_tan and tds != by_tan[tan]:
                    self.fire("SAL004", f"tan:{tan}", [self.ref(tds_row), self.ref(b)], tan=tan, ours=_rupees(tds), theirs=_rupees(by_tan[tan]))
            for sched_row, out in self.outputs("tds_tcs"):
                for en in out.get("entries", []):
                    if en.get("section") == "192":
                        continue
                    tan, tds = (en.get("tan") or "").upper(), Decimal(en.get("tds") or 0)
                    if tds and tan and tan not in by_tan and en.get("section") != "206C":
                        self.fire("SAL002", f"tan:{tan}", [self.ref(sched_row)], tds=_rupees(tds), tan=tan, name=en.get("name") or "")
            for tan in sal_tans - set(salary_tds):
                self.fire("SAL003", f"tan:{tan}", [], tan=tan, name=names.get(tan) or "an employer")

    def salary_checks(self):
        e, r, regime = self.e, self.r, self.e.regime
        blocks = self.rows.get("employer", [])
        # SAL001: one standard deduction, ever
        allowed = e.rules.param(regime, "std_deduction_16ia")
        claimed = r.total("std_deduction")
        if claimed > allowed:
            self.fire("SAL001", "head", [], claimed=_rupees(claimed), allowed=_rupees(allowed))
        reported = [(b, o.get("std_deduction_reported")) for b in blocks for _, o in self.outputs("sal_form16", b)]
        reported = [(b, Decimal(v)) for b, v in reported if v]
        if len({b.id for b, _ in reported}) >= 2:
            self.fire("SAL011", "form16", [], count=len({b.id for b, _ in reported}), reported=_rupees(sum(v for _, v in reported)))

        # SAL005: payroll regime vs filing regime
        for b in blocks:
            er = b.meta.get("employer_regime")
            if er in ("new", "old") and er != self.c.filing_regime:
                self.fire("SAL005", f"block:{b.id}", [self.ref(b)], employer=er, filing=self.c.filing_regime)
        if not any(b.meta.get("employer_regime") for b in blocks) and self.c.employer_regime and self.c.employer_regime != self.c.filing_regime:
            self.fire("SAL005", "computation", [], employer=self.c.employer_regime, filing=self.c.filing_regime)

        # HRA: rent agreement, landlord PAN
        docs = set(Document.objects.filter(client=self.c.client, ay=self.c.ay).values_list("document_type", flat=True))
        attached = {row.document.document_type for rows in self.rows.values() for row in rows if row.document_id}
        have_docs = docs | attached
        limit = e.rules.param(regime, "rent_landlord_pan_limit")
        for key in ("sal_detail", "sal_monthly", "sal_form16"):
            for row, out in self.outputs(key):
                hra = Decimal(out.get("hra_exempt") or 0)
                if hra > 0 and "RENT_AGREEMENT" not in have_docs:
                    self.fire("SAL006", f"row:{row.id}", [self.ref(row)], hra=_rupees(hra))
                rent = Decimal(out.get("rent_paid") or 0)
                if hra > 0 and rent > limit and not out.get("landlord_pan") and "LANDLORD_PAN" not in have_docs:
                    self.fire("SAL007", f"row:{row.id}", [self.ref(row)], rent=_rupees(rent), limit=_rupees(limit))
                if key == "sal_detail" and hra > 0 and rent > limit and not out.get("landlord_name"):
                    self.fire("SAL017", f"row:{row.id}", [self.ref(row)], rent=_rupees(rent), limit=_rupees(limit))

        # SAL008: professional tax cap
        pt = sum((x.value or ZERO for x in self.rows.get("pt_employer", [])), ZERO)
        cap = e.rules.param(regime, "pt_state_cap")
        if pt > cap:
            self.fire("SAL008", "pt", [self.ref(x) for x in self.rows.get("pt_employer", [])], pt=_rupees(pt), cap=f"{cap:,.0f}")

        # SAL009: Form 16 attached per employer with salary
        for b in blocks:
            sal_rows = self.salary_rows(b)
            if r.values.get(("total_salary", b.id), ZERO) > 0:
                if not any(x.document_id and x.document.document_type == "FORM_16" for x in sal_rows):
                    self.fire("SAL009", f"block:{b.id}", [self.ref(x) for x in sal_rows] + [self.ref(b)], employer=self.employer_name(b))

        if not any(out.get("claimed") for _, out in self.outputs("relief_89_arrears")):
            for row, out in self.outputs("sal_detail"):
                arrears = out.get("receipts", {}).get("arrears", {}).get("taxable") or ZERO
                if arrears > 0:
                    self.fire("SAL013", f"row:{row.id}", [self.ref(row)], arrears=_rupees(arrears))
        for row, out in self.outputs("sal_detail"):
            for n, c in enumerate(out.get("to_confirm") or []):
                self.fire("SAL019", f"row:{row.id}:{n}", [self.ref(row)], row=c["row"], what=c["what"])
        paid = sum((Decimal(out.get("tax_abroad") or 0) for _, out in self.outputs("sal_detail")), ZERO)
        claimed = sum((Decimal(out.get("claimed") or 0) for _, out in self.outputs("relief_90_91")), ZERO)
        if paid > claimed:
            self.fire("SAL018", "abroad", [self.ref(r) for r, out in self.outputs("sal_detail") if Decimal(out.get("tax_abroad") or 0) > 0], paid=_rupees(paid), claimed=_rupees(claimed))

    def regime_check(self):
        """SAL010: the other regime, where the status has a choice of two and may still make it."""
        from apps.computation.engine import Engine
        e, r, regime = self.e, self.r, self.e.regime
        others = [x for x in e.rules.regimes() if x != regime]
        if len(others) != 1:
            return
        other = others[0]
        alt = Engine(self.c, regime=other, rules=e.rules, sheet=e.sheet, rows=e.rows, schedules=e.schedules).run()
        this_tax, other_tax = r.total("net_tax_liability"), alt.total("net_tax_liability")
        closed = {x: regime_option.closed(e, x) for x in (regime, other)}
        if other_tax < this_tax and not closed[other]:
            self.fire("SAL010", "regime", [], other=other.capitalize(), other_tax=_rupees(other_tax), this_tax=_rupees(this_tax), this=regime)
        self.regime_comparison = {"this": regime, "this_tax": str(this_tax), "this_closed": closed[regime], "other": other, "other_tax": str(other_tax), "other_closed": closed[other]}

    def itr1_checks(self):
        e, r, regime = self.e, self.r, self.e.regime
        from apps.filing.info import answers, deciding
        client = self.c.client
        if client.residential_status != "resident":
            self.fire("ITR001", "status", [], status=client.get_residential_status_display())
        limit, income = e.rules.param(regime, "itr1_total_income_limit"), r.total("total_income") - r.total("ltcg_112a")  # validation rule 117
        if income > limit:
            self.fire("ITR002", "ti", [], ti=_rupees(income), limit=f"Rs {spoken(limit)}")
        elif r.total("surcharge") > 0:
            self.fire("ITR016", "surcharge", [{"row_id": None, "node_key": "surcharge", "label": "Surcharge"}], surcharge=_rupees(r.total("surcharge")))
        given = answers(self.c)
        for f in deciding(self.c):
            if "ITR-1" in f.rules_out and given.get(f.key) is True:
                self.fire("ITR003", f.key, [{"row_id": None, "node_key": None, "info": f.key, "label": f.label}], flag=f.label)
        if r.total("business"):
            self.fire("ITR015", "business", [{"row_id": None, "node_key": "business", "label": "Business or profession"}], income=_rupees(r.total("business")))
        if r.total("sal_89a") + r.total("os_89a") > 0:
            self.fire("ITR017", "89a", [self.ref(x) for k in ("sal_89a", "os_89a") for x in self.rows.get(k, [])], income=_rupees(r.total("sal_89a") + r.total("os_89a")))
        limit = e.rules.param(regime, "itr1_agri_income_limit")
        if r.total("agri_income") > limit:
            self.fire("ITR005", "agri", [self.ref(x) for x in self.rows.get("agri_income", [])], agri=_rupees(r.total("agri_income")), limit=f"Rs {spoken(limit)}")
        limit = e.rules.param(regime, "itr1_ltcg_112a_limit")
        if r.total("ltcg_112a") > limit:
            self.fire("ITR006", "ltcg", [self.ref(x) for x in self.rows.get("ltcg_112a", [])], ltcg=_rupees(r.total("ltcg_112a")), limit=f"Rs {spoken(limit)}")
        used = [b for k in ("sop", "letout", "deemed") for b in self.rows.get(k, [])]
        max_hp = e.rules.param(regime, "itr1_max_house_properties")
        if len(used) > max_hp:
            self.fire("ITR007", "hp", [self.ref(b) for b in used], count=len(used), limit=int(max_hp))
        if r.total("bf_losses") > 0 or forms.loss_brought_forward(r):
            self.fire("ITR008", "bfl", [self.ref(x) for x in self.rows.get("bf_losses", [])])
        if r.total("hp_loss_cf") > 0:  # none in the new regime, where the loss lapses: ITR-1 validation rule 160 expects it left out
            self.fire("ITR009", "hploss", [], loss=_rupees(r.total("hp_loss_cf")))
        for row in deductions.rows_of(e):
            item = deductions.NODES[row.sheet_node.key]
            if item.itr > 1:
                self.fire("ITR020", f"row:{row.id}", [self.ref(row)], deduction=self.ref(row)["label"], form="ITR-3" if item.itr == 3 else "ITR-2 or ITR-3")
        for row, out in self.outputs("relief_90_91"):
            if Decimal(out.get("total") or 0) > 0:
                self.fire("ITR011", f"row:{row.id}", [self.ref(row)], relief=_rupees(out["total"]))
        for row, out in self.outputs("sal_detail"):
            if Decimal(out.get("salary_abroad") or 0) > 0:
                self.fire("ITR021", f"row:{row.id}", [self.ref(row)], amount=_rupees(out["salary_abroad"]))
        for row, out in self.outputs("os_bank_interest"):
            if (out.get("expenses") or ZERO) > 0:
                self.fire("ITR014", f"row:{row.id}", [self.ref(row)], expenses=_rupees(out["expenses"]))
        for row in self.rows.get("os_dividends", []):
            sd = e.schedules.get(row.id)
            foreign = sum((Decimal(str(i.get("amount") or 0)) for i in (sd.data.get("items") or []) if i.get("kind") == "foreign"), ZERO) if sd else ZERO
            if foreign > 0:
                self.fire("ITR018", f"row:{row.id}", [self.ref(row)], income=_rupees(foreign))
        for row in self.rows.get("ltcg_112a", []):
            if (r.entered.get(row.id) or ZERO) < 0:
                self.fire("ITR013", f"row:{row.id}", [self.ref(row)], loss=_rupees(-r.entered[row.id]))

    def ais_checks(self):
        """AIS001: income on the AIS that the computation has less of. The subject holds both figures, so a recorded reason
        is for that pair only: if either changes, the question is asked again."""
        from apps.imports.comparison import compare
        found = compare(self.c, self.e, self.r)
        for x in (found or {}).get("income", []):
            if x["shortfall"] is None:
                continue
            rows = self.rows.get(x["node_key"], [])
            place = self.ref(rows[0]) if rows else {"row_id": None, "node_key": x["node_key"], "label": x["label"]}
            self.fire("AIS001", f"{x['category']}:{x['ais']}:{x['computation']}", [place], what=x["label"][0].lower() + x["label"][1:],
                      theirs=_rupees(x["ais"]), ours=_rupees(x["computation"]), short=_rupees(-x["shortfall"]), category=x["category"])

    def typed_over_checks(self):
        """OVR001: every computed figure someone typed over. The subject holds both figures, so a clearance is for that
        pair only: if either changes, the reviewer is asked again."""
        for (key, block), computed in self.r.computed.items():
            row = self.e.typed_over[(key, block)]
            name = self.labels.text(row.sheet_node).rstrip(" :")
            if block is not None:
                name += f" ({self.ref(self.e.row_by_id[block])['label']})"
            self.fire("OVR001", f"{key}:{block or ''}:{self.e.regime}:{computed}:{row.value}", [self.ref(row, name)], row=name,
                      computed=indian(abs(computed)), entered=indian(abs(row.value)))

        for row, out in self.outputs("sal_detail"):  # an exemption typed over in the salary form
            for slot in ("s17_1", "allowances", "s17_3"):
                for x in out.get("items", {}).get(slot, []):
                    if "computed" in x:
                        name = f"{x['title']}, exempt ({self.employer_name(self.e.row_by_id[row.parent_row_id])})"
                        self.fire("OVR001", f"{row.id}:{slot}:{x['title']}:{self.e.regime}:{x['computed']}:{x['exempt']}", [self.ref(row, name)], row=name,
                                  computed=indian(x["computed"]), entered=indian(x["exempt"]))

    def return_checks(self):
        """What the return itself needs, whatever the status, and the figures documents reported for computed rows."""
        c, rules, regime = self.c, self.e.rules, self.e.regime
        if self.form.form != "ITR-1":
            self.fire("FRM001", "form", [], form=self.form.form)
        else:
            self.rent_check()
        for row, out in self.outputs("relief_90_91"):
            if Decimal(out.get("total") or 0) > 0 and not out.get("form_67"):
                self.fire("ITR012", f"row:{row.id}", [self.ref(row)])
        for code, subject, params in regime_option.findings(c, self.e):
            self.fire(code, subject, [self.header("filing_regime", "Filing regime")], [{"label": "Change to the new regime", "fix": "regime", "args": {"regime": "new"}}] if code == "REG004" else (), **params)
        self.setting_checks()
        if c.filing_section == "139(8A)":
            self.fire("FRM003", "140B", [])
        if c.filing_section not in ("139(1)", "139(4)", "DISCARDED") and not (c.original_ack_no and c.original_filing_date):
            self.fire("FRM004", "original", [self.header("original_filing_date" if c.original_ack_no else "original_ack_no", "Original return")], section=c.get_filing_section_display())
        if c.status != "filed" and self.e.filing_date() < clock.today():
            self.fire("FRM006", "filing_date", [self.header("expected_filing_date", "Expected filing date")], date=f"{self.e.filing_date():%d-%m-%Y}")
        groups: dict = {}
        for f in ImportedFigure.objects.filter(computation=c).select_related("sheet_node").order_by("id"):
            block = self.row_block(f)
            groups.setdefault((f.sheet_node.key, block), []).append(f)
        for (key, block), figures in groups.items():
            node = self.e.sheet.by_key[key]
            if key in self.e.sheet.absent or key == "d_80c" and self.e.hidden_reason(node):
                continue  # the row does not exist for this status, or the deduction under this regime: there is nothing to compare
            theirs = sum((f.value for f in figures), ZERO)
            ours = self.r.values.get((key, block), ZERO) + sum((self.r.entered.get(r.id) or ZERO for r in items_of(self.e, key)), ZERO)
            if abs(ours - theirs) >= 1:  # certificates are in whole rupees
                source = " and ".join(sorted({f.get_source_display() for f in figures}))
                self.fire("IMP001", f"{key}:{block or ''}", [self.ref(self.e.row_by_id.get(f.row_id)) for f in figures], source=source,
                          what=self.labels.text(node).lower(), theirs=_rupees(theirs), ours=_rupees(ours))

    def setting_checks(self):
        """A setting that changes a figure of this return is asked about, so that the reviewer sees it."""
        for key, amount in self.e.not_charged.items():
            if amount:
                node = self.e.sheet.by_key[key]
                self.fire("SET001", f"{key}:{amount.quantize(Decimal('0.01'))}", [{"row_id": None, "node_key": key, "label": self.labels.text(node)}],
                          row=self.labels.text(node), amount=_rupees(amount), where=self.e.settings[key].said)
        if self.e.settings["rounding"].value != "act":
            self.fire("SET002", "rounding", [{"row_id": None, "node_key": "total_income", "label": "Total income"}], where=self.e.settings["rounding"].said)

    def house_checks(self):
        """A house saved in its own window, where something is missing since: the loan, once the regime allows the interest."""
        for block in [b for key in house.TYPE_OF for b in self.rows.get(key, [])]:
            sd = self.e.schedules.get(block.id)
            if sd is None or not (sd.data or {}).get("house"):
                continue
            wrong = house.calc(house.load(block), house.limits_for(self.c, block, self.e))["errors"]
            if wrong:
                self.fire("HP001", f"block:{block.id}", [self.ref(block)], house=self.ref(block)["label"], what=wrong[0]["text"], more=f" ({len(wrong) - 1} more)" if len(wrong) > 1 else "")

    def deduction_checks(self):
        """The Chapter VI-A list: what the row says in red, and the details the return asks for where something is allowed."""
        rounds = self.e.deductions
        for row in rounds.rows:
            name = self.ref(row)["label"]
            for n, words in enumerate(rounds.said(row)["errors"]):
                self.fire("VIA001", f"row:{row.id}:{n}", [self.ref(row)], [self.delete_button(row)] if words.startswith(("Enter the amount", "Add this only")) else (), row=name, what=words)
            item = deductions.NODES[row.sheet_node.key]
            blank = deductions.needed(item, deductions.boxes_of(self.e, row)) if self.r.row_values.get(row.id) else []
            if blank:
                self.fire("VIA002", f"row:{row.id}", [{**self.ref(row), "form": {"table": None, "index": None, "field": blank[0]}}], row=name, what=", ".join(deductions.BOX[b][0] for b in blank))

    def rent_check(self):
        """HRA001: the form works the HRA exemption out for the whole year. A month-by-month exemption can come out lower."""
        from apps.filing.itr1 import yearly_rent
        found = yearly_rent(self.e, self.r)
        if found and found["yearly"] - found["claimed"] > 1:
            self.fire("HRA001", "year", [self.ref(row) for row in found["rows"]], ours=_rupees(found["claimed"]), theirs=_rupees(found["yearly"]))

    def row_block(self, figure):
        """The block a compared figure belongs to, or None for a row that stands once on the sheet."""
        row = self.e.row_by_id.get(figure.row_id)
        return row.parent_row_id if row is not None and self.e.sheet.block_of[figure.sheet_node.key] else None


def run_validations(comp, engine, result) -> list[dict]:
    rules = ensure_rules()
    checker = Checker(comp, engine, result)
    findings = checker.run()
    now = timezone.now()
    existing = {v.fingerprint: v for v in ValidationResult.objects.filter(computation=comp).select_related("rule", "acknowledged_by")}
    seen = set()
    actions = {}
    for f in findings:
        rule = rules[f["code"]]
        if not rule.active:
            continue
        fp = f"{f['code']}:{f['subject']}"[:200]
        seen.add(fp)
        actions[fp] = [] if comp.is_locked else f["actions"]
        try:
            message = rule.message_template.format(**f["params"])
        except (KeyError, IndexError):
            message = rule.message_template
        v = existing.get(fp)
        if v is None:
            existing[fp] = ValidationResult.objects.create(computation=comp, rule=rule, fingerprint=fp, message=message,
                                                           affected=f["affected"], details=f["params"])
            continue
        changed = False
        if v.resolved:
            v.resolved, v.resolved_at = False, None
            v.acknowledged_by, v.acknowledged_at, v.acknowledgement_note = None, None, ""
            changed = True
        if v.message != message or v.affected != f["affected"]:
            v.message, v.affected, v.details = message, f["affected"], f["params"]
            changed = True
        if changed:
            v.save()
    for fp, v in existing.items():
        if fp not in seen and not v.resolved:
            v.resolved, v.resolved_at = True, now
            v.save()
    out = []
    pending = {}
    from .models import DocumentRequest
    for req in DocumentRequest.objects.filter(computation=comp, status="pending"):
        pending.setdefault(req.validation_result_id, []).append(req.id)
    for v in sorted(existing.values(), key=lambda x: (x.resolved, {"error": 0, "warning": 1, "info": 2}[x.rule.severity], x.rule.code)):
        out.append({
            "id": v.id, "code": v.rule.code, "severity": v.rule.severity, "message": v.message, "affected": v.affected,
            "resolved": v.resolved, "acknowledged": v.acknowledged_at is not None,
            "acknowledged_by": v.acknowledged_by.username if v.acknowledged_by else None,
            "acknowledgement_note": v.acknowledgement_note, "document_type": v.rule.document_type or None,
            "pending_requests": pending.get(v.id, []), "details": v.details, "actions": actions.get(v.fingerprint, []),
        })
    if hasattr(checker, "regime_comparison"):
        out_meta = checker.regime_comparison
        for o in out:
            if o["code"] == "SAL010":
                o["comparison"] = out_meta
    comp._regime_comparison = getattr(checker, "regime_comparison", None)
    comp._form = checker.form
    return out
