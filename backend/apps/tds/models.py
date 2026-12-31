"""
TDS and TCS beside income tax and GST: one client, one or more TANs, a return for each form and quarter.

  The law as data      TdsLaw (which Act holds on a day), TdsForm (form numbers), TdsRule (rates and limits), TdsParam (interest, fee
                       and the like), TdsDueDate, TdsCode (the official code lists), TdsLayout (the official file formats)
  Who deducts          TanRegistration (the unit of filing is the TAN, not the client), DeductorProfile for each year
  From whom            Deductee, LowerCertificate, Declaration
  What was paid        TdsChallan with its TdsChallanCode (new law) and TdsChallanAllocation (interest and others by quarter)
  What is reported     TdsReturn, TdsDeduction
  By PAN, without TAN  PanForm with its PanFormBuyer and PanFormRow: Form 141, and 26QB to 26QE before it (bypan/)
  What came of it      TdsFile, TdsStep, TdsStatusEvent, TdsBase (what a correction starts from), TdsDefault, TdsCertificate
  Who may do what      TdsRight
  The workspace        TdsYearFile (one TAN in one year), TdsOpened, TdsDraft; its rows, lists and menus: TdsScreenRow, TdsListItem, TdsMenuEntry

THREE RULES THE DATABASE KEEPS
  A deduction has one challan, or none yet.
  A challan's balance is worked out over every form and quarter of its TAN (challans.py), never stored.
  A filed return is locked: save() refuses, and so does a trigger (migration 0002). It is changed by a correction return only.

ROWS OF THE LAW belong to nobody (firm empty) or to one firm. A firm that changes or confirms a row gets its own copy, which then wins
over the common one with the same key (law.py).
"""
from __future__ import annotations

from decimal import Decimal

from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, BaseModel, FirmScopedModel, _as_text

OLD_LAW, NEW_LAW = "1961", "2025"

SALARY, RESIDENT, NON_RESIDENT, TCS = "SALARY", "RESIDENT", "NON_RESIDENT", "TCS"
QUARTERLY = [(SALARY, "Salary"), (RESIDENT, "Residents, other than salary"), (NON_RESIDENT, "Non-residents"), (TCS, "Tax collected (TCS)")]
RENT, PROPERTY, CONTRACT, VDA, PROPERTY_NR = "RENT", "PROPERTY", "CONTRACT", "VDA", "PROPERTY_NR"
BY_PAN = [(RENT, "Rent paid by an individual or HUF"), (PROPERTY, "Purchase of property"), (CONTRACT, "Contractor, professional or agent paid by an individual or HUF"),
          (VDA, "Virtual digital asset"), (PROPERTY_NR, "Property bought from a non-resident")]
PURPOSES = QUARTERLY + BY_PAN

FULL_ON_CROSS, SINGLE_OR_TOTAL, EXCESS_ONLY, PER_MONTH, PER_TXN, NIL = "FULL_ON_CROSS", "SINGLE_OR_TOTAL", "EXCESS_ONLY", "PER_MONTH", "PER_TXN", "NIL"
LIMITS = [(FULL_ON_CROSS, "Once the year's total is over the limit, on the whole total"), (SINGLE_OR_TOTAL, "A single payment over the first limit, or the year's total over the second"),
          (EXCESS_ONLY, "Only on the part over the limit"), (PER_MONTH, "Limit for each month or part of a month"), (PER_TXN, "Limit for each transaction"), (NIL, "From the first rupee")]

ANY = "ANY"
INDIVIDUAL, HUF, COMPANY = "INDIVIDUAL", "HUF", "COMPANY"
KINDS = [(INDIVIDUAL, "Individual"), (HUF, "HUF"), (COMPANY, "Company"), ("FIRM", "Firm or LLP"), ("AOP", "Association of persons"), ("TRUST", "Trust"), ("BOI", "Body of individuals"),
         ("LOCAL", "Local authority"), ("AJP", "Artificial juridical person"), ("GOVT", "Government"), ("COOP", "Co-operative society"), ("", "Not known")]
PAYEES = [(ANY, "Anyone"), ("IND_HUF", "Individual or HUF"), ("NOT_IND_HUF", "Other than an individual or HUF"), (INDIVIDUAL, "Individual"), ("NOT_INDIVIDUAL", "Other than an individual"),
          (COMPANY, "Company"), ("NOT_COMPANY", "Other than a company"), ("SENIOR", "Senior citizen"), ("NOT_SENIOR", "Other than a senior citizen"), ("COOP", "Co-operative society"),
          ("NOT_COOP", "Other than a co-operative society")]

REGULAR, CORRECTION, NIL_RETURN = "REGULAR", "CORRECTION", "NIL"
RETURN_KINDS = [(REGULAR, "Regular"), (CORRECTION, "Correction"), (NIL_RETURN, "Nil: nothing was deducted")]
DRAFT, REVIEW, READY, FILED, ACCEPTED, REJECTED, PROCESSED, WITH_DEFAULTS, CORRECTED = (
    "DRAFT", "REVIEW", "READY", "FILED", "ACCEPTED", "REJECTED", "PROCESSED", "DEFAULTS", "CORRECTED")
STATUSES = [(DRAFT, "Draft"), (REVIEW, "Under review"), (READY, "Ready to file"), (FILED, "Filed"), (ACCEPTED, "Accepted"), (REJECTED, "Rejected"),
            (PROCESSED, "Processed, no defaults"), (WITH_DEFAULTS, "Processed, with defaults"), (CORRECTED, "Corrected by a later return")]
WITH_DEPARTMENT = (FILED, ACCEPTED, PROCESSED, WITH_DEFAULTS, CORRECTED)

PAN_GIVEN, PAN_MISSING, PAN_APPLIED, PAN_INVALID = "GIVEN", "NOT_AVAILABLE", "APPLIED", "INVALID"
PAN_STATES = [(PAN_GIVEN, "PAN given"), (PAN_MISSING, "PAN not available"), (PAN_APPLIED, "PAN applied for"), (PAN_INVALID, "PAN invalid")]
PAN_IN_FILE = {PAN_MISSING: "PANNOTAVBL", PAN_APPLIED: "PANAPPLIED", PAN_INVALID: "PANINVALID"}

UNCHECKED = "UNCHECKED"
PAN_CHECKS = [(UNCHECKED, "Not checked"), ("VALID", "Valid"), ("INVALID", "Invalid"), ("INOPERATIVE", "Inoperative"), ("NAME_DIFFERS", "Valid, but the name differs")]
CHALLAN_CHECKS = [(UNCHECKED, "Not checked"), ("MATCHED", "Matched"), ("PARTLY", "Partially matched"), ("NOT_FOUND", "Not found")]
EMPLOYEE_TYPES = [("O", "Others"), ("S", "Senior citizen"), ("V", "Very senior citizen"), ("W", "Woman")]


SHOWN = 4  # the last characters of a PAN or TAN that stay readable


def masked(number: str) -> str:
    return "•" * max(0, len(number) - SHOWN) + number[-SHOWN:] if number else ""


class NumbersMasked:
    """The change log says that a PAN or TAN was changed, and shows no more of it than its last characters."""
    masked_fields: tuple[str, ...] = ()

    def _audit_entries(self, before, is_new, user):
        entries = super()._audit_entries(before, is_new, user)
        for e in entries:
            if e.field in self.masked_fields:
                e.old_value, e.new_value = masked(e.old_value or "") or None, masked(e.new_value or "") or None
        return entries

    def _audit_snapshot(self):
        found = super()._audit_snapshot()
        if getattr(self, "_going", False):  # delete() writes the whole record down
            found.update({f: masked(found[f]) for f in self.masked_fields if found.get(f)})
        return found

    def delete(self, *args, **kwargs):
        self._going = True
        return super().delete(*args, **kwargs)


def money(**kwargs):
    return models.DecimalField(max_digits=17, decimal_places=2, **kwargs)


# ---------------------------------------------------------------- the law as data

class LawRow(BaseModel):
    """A row that a firm can have its own copy of."""
    firm = models.ForeignKey("core.Firm", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=300, blank=True, default="")
    ca_confirmed = models.BooleanField(default=False)
    confirmed_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    key_fields: tuple[str, ...] = ()

    class Meta:
        abstract = True

    @property
    def key(self) -> tuple:
        return tuple(getattr(self, f) for f in (*self.key_fields, "valid_from"))

    def holds(self, day) -> bool:
        return self.valid_from <= day and (self.valid_to is None or day <= self.valid_to)


class TdsLaw(BaseModel):
    """The Act that holds for what was paid or credited, whichever is earlier, on a day."""
    code = models.CharField(max_length=4, unique=True)
    name = models.CharField(max_length=100)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    words = models.JSONField(default=dict)  # year, code, challan, sections of interest and fee ... as this Act calls them

    class Meta:
        ordering = ["valid_from"]

    def __str__(self):
        return self.name


class TdsForm(BaseModel):
    """What the form for a purpose is called under each Act."""
    law = models.CharField(max_length=4)
    purpose = models.CharField(max_length=12, choices=PURPOSES)
    number = models.CharField(max_length=8)
    title = models.CharField(max_length=160)
    certificate = models.CharField(max_length=8, blank=True, default="")
    schedule = models.CharField(max_length=2, blank=True, default="")
    identified_by = models.CharField(max_length=3, default="TAN")
    paper_name = models.CharField(max_length=30, blank=True, default="")  # of the control sheet that goes with the file
    own_part = models.JSONField(default=dict, blank=True)  # the part of the certificate the employer makes: its lines, and the statement of perquisites
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["law", "id"]
        constraints = [models.UniqueConstraint(fields=["law", "purpose", "valid_from"], name="tds_form_once")]


class TdsRule(LawRow):
    """One rate with its limit, for one section or payment code and one kind of payee."""
    key_fields = ("law", "code", "payee")
    law = models.CharField(max_length=4)
    code = models.CharField(max_length=6, blank=True, default="")  # as in the return file: 94C, 1023; empty: to be loaded
    section = models.CharField(max_length=20)                       # as people say it: 194C, 393(1)
    table_ref = models.CharField(max_length=60, blank=True, default="")
    old_section = models.CharField(max_length=20, blank=True, default="")
    nature = models.CharField(max_length=300)
    short = models.CharField(max_length=80)
    payee = models.CharField(max_length=16, choices=PAYEES, default=ANY)
    payer_condition = models.CharField(max_length=200, blank=True, default="")
    rate = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)  # empty: the user enters rate and basis
    limit_type = models.CharField(max_length=16, choices=LIMITS, default=NIL)
    single_limit = money(null=True, blank=True)
    limit = money(null=True, blank=True)
    limit_included = models.BooleanField(default=False)  # tax from the limit itself on ("50 lakh or more"), not only above it
    limit_group = models.CharField(max_length=20, blank=True, default="")  # payments that share one limit
    limit_needs_pan = models.BooleanField(default=False)
    no_pan_rate = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)  # empty: the general one
    declaration_allowed = models.BooleanField(default=False)
    in_kind = models.BooleanField(default=False)  # the tax was paid before the benefit was released
    forms = models.JSONField(default=list)

    class Meta:
        ordering = ["law", "code", "id"]
        constraints = [models.UniqueConstraint(fields=["firm", "law", "code", "section", "table_ref", "payee", "valid_from"], name="tds_rule_once", nulls_distinct=False)]

    @property
    def key(self) -> tuple:
        return (self.law, self.code or self.table_ref or self.section, self.payee, self.valid_from)

    @property
    def label(self) -> str:
        return self.section if self.law == OLD_LAW else self.code or self.section


class TdsParam(LawRow):
    """Interest, fee, rounding, the rate without a PAN: every figure that is not a rate of one section."""
    key_fields = ("parameter", "option")
    parameter = models.CharField(max_length=40)
    option = models.CharField(max_length=30, blank=True, default="")
    value = models.DecimalField(max_digits=17, decimal_places=4)
    unit = models.CharField(max_length=20, blank=True, default="")
    description = models.CharField(max_length=300)

    class Meta:
        ordering = ["parameter", "option", "valid_from"]
        constraints = [models.UniqueConstraint(fields=["firm", "parameter", "option", "valid_from"], name="tds_param_once", nulls_distinct=False)]


class TdsDueDate(LawRow):
    """By when. Counted from the end of the period, or from another due date (after)."""
    key_fields = ("what", "purpose", "group", "quarter", "month", "only_for")
    DEPOSIT, STATEMENT, CERTIFICATE = "DEPOSIT", "STATEMENT", "CERTIFICATE"
    WHAT = [(DEPOSIT, "Deposit of the tax"), (STATEMENT, "Statement"), (CERTIFICATE, "Certificate")]
    what = models.CharField(max_length=12, choices=WHAT)
    purpose = models.CharField(max_length=12, choices=PURPOSES, blank=True, default="")
    group = models.CharField(max_length=6, blank=True, default="", help_text="GOVT: government deductors only")
    quarter = models.PositiveSmallIntegerField(default=0)  # 0: whichever
    month = models.PositiveSmallIntegerField(default=0)    # of the deduction; 0: whichever
    months_later = models.PositiveSmallIntegerField(default=0)
    day = models.PositiveSmallIntegerField(default=0)
    days_later = models.PositiveSmallIntegerField(default=0)
    after = models.CharField(max_length=12, choices=WHAT, blank=True, default="")
    only_for = models.DateField(null=True, blank=True, help_text="Last day of the one period that got an extension")
    date = models.DateField(null=True, blank=True, help_text="The extended date")
    description = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ["what", "purpose", "quarter", "month", "valid_from"]
        constraints = [models.UniqueConstraint(fields=["firm", "what", "purpose", "group", "quarter", "month", "only_for", "valid_from"], name="tds_due_once", nulls_distinct=False)]


class TdsCode(BaseModel):
    """The code lists of the official file formats, word for word."""
    law = models.CharField(max_length=4)
    kind = models.CharField(max_length=16)      # STATE, MINISTRY, DEDUCTOR, REASON, MINOR, MAJOR, STATUS, REMITTANCE, COUNTRY, SECTION; NIL and LINK are our own
    purpose = models.CharField(max_length=12, blank=True, default="")
    code = models.CharField(max_length=10)
    name = models.TextField()
    for_codes = models.JSONField(default=list)  # the sections or payment codes it goes with; empty: all
    group = models.CharField(max_length=60, blank=True, default="")
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["law", "kind", "purpose", "position"]
        constraints = [models.UniqueConstraint(fields=["law", "kind", "purpose", "code"], name="tds_code_once")]


class TdsLayout(BaseModel):
    """One official file format: every record with its fields in order. A return remembers the version it was made with."""
    law = models.CharField(max_length=4)
    purpose = models.CharField(max_length=12, choices=QUARTERLY)
    part = models.CharField(max_length=2, blank=True, default="")      # Q4: the salary return of the fourth quarter has its own
    kind = models.CharField(max_length=10, choices=RETURN_KINDS, default=REGULAR)
    version = models.CharField(max_length=10)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    records = models.JSONField()  # record -> [[our name of the field, what the format calls it, type, length, M or O], ...]
    facts = models.JSONField(default=dict)  # what the format says beyond that: letters it uses, and under which conditions a field is needed, stays empty or has a size (making/writer.py)
    source = models.CharField(max_length=200, blank=True, default="")
    audit_exclude = ("records", "facts")

    class Meta:
        ordering = ["law", "purpose", "part", "kind", "-valid_from"]
        constraints = [models.UniqueConstraint(fields=["law", "purpose", "part", "kind", "version"], name="tds_layout_once")]


# ---------------------------------------------------------------- who deducts

class TanRegistration(NumbersMasked, FirmScopedModel):
    masked_fields = ("tan",)
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="tans")
    tan = models.CharField(max_length=10, blank=True, default="")  # empty in a draft: only the return file needs it
    branch = models.CharField(max_length=75, blank=True, default="")
    deductor_type = models.CharField(max_length=2, blank=True, default="")
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    in_charge = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    demo = models.BooleanField(default=False)

    class Meta:
        ordering = ["client__name", "tan"]
        constraints = [models.UniqueConstraint(fields=["firm", "tan"], condition=~Q(tan=""), name="tan_once_per_firm")]

    def __str__(self):
        return f"TAN of {self.client.name}"  # the number itself is kept out of logs


class DeductorProfile(BaseModel):
    """The deductor and the responsible person as the return shows them, for one year. deductor.py says what the fields are."""
    tan = models.ForeignKey(TanRegistration, on_delete=models.CASCADE, related_name="profiles")
    fy = models.CharField(max_length=7)
    data = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["tan", "fy"], name="tds_profile_once")]

    def _audit_entries(self, before, is_new, user):
        """One line for each box, not one for the whole form."""
        entries = [e for e in super()._audit_entries(before, is_new, user) if e.field != "data"]
        old, new = before.get("data") or {}, self.data or {}
        for name in sorted({*old, *new}):
            if (old.get(name) or "") != (new.get(name) or ""):
                hide = masked if name in ("pan", "p_pan") else (lambda v: v)
                entries.append(AuditLog(model=self._meta.label, record_id=str(self.pk), field=name, old_value=hide(_as_text(old.get(name))), new_value=hide(_as_text(new.get(name))),
                                        action="create" if is_new else "update", user=user))
        return entries


# ---------------------------------------------------------------- salary for the year

class TdsSalary(FirmScopedModel):
    """The salary of one employee for a year at one TAN: a line of Annexure II of 24Q, 138.

    The figures themselves are a computation of the income tax module, on a record of the employee (core.Client.employee_of). So the
    salary, the tax and every detail window are the same ones as in a return, and cannot come to something else here. This record
    has only what a return does not know: the tax others deducted, the superannuation fund, landlords and lenders.
    `figures` is what the engine worked out last, for both regimes: a table of many employees is read from it (salary.remember)."""
    audit_exclude = ("figures", "worked_at")
    tan = models.ForeignKey(TanRegistration, on_delete=models.PROTECT, related_name="salaries")
    fy = models.CharField(max_length=7)
    deductee = models.ForeignKey("tds.Deductee", on_delete=models.PROTECT, related_name="salaries")
    computation = models.OneToOneField("computation.Computation", on_delete=models.PROTECT, related_name="tds_salary")
    other_tds = money(default=0)     # deducted by other employers
    source_tds = money(default=0)    # TDS and TCS on other income, as the employee told: s.192(2B)
    fund_name = models.CharField(max_length=75, blank=True, default="")
    fund_from = models.DateField(null=True, blank=True)
    fund_to = models.DateField(null=True, blank=True)
    fund_amount = money(default=0)   # contributions and interest the fund paid back
    fund_rate = models.DecimalField(max_digits=7, decimal_places=4, default=0)  # average rate of the last three years
    fund_tds = money(default=0)
    figures = models.JSONField(default=dict)
    worked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["deductee__name", "id"]
        constraints = [models.UniqueConstraint(fields=["tan", "fy", "deductee"], name="tds_salary_once")]


class TdsSalaryParty(NumbersMasked, BaseModel):
    """Whom the employee paid rent or home loan interest: the return names up to four of each."""
    masked_fields = ("pan",)
    LANDLORD, LENDER = "LANDLORD", "LENDER"
    KINDS = [(LANDLORD, "Landlord"), (LENDER, "Lender")]
    salary = models.ForeignKey(TdsSalary, on_delete=models.CASCADE, related_name="parties")
    kind = models.CharField(max_length=8, choices=KINDS)
    name = models.CharField(max_length=75)
    pan = models.CharField(max_length=10, blank=True, default="")

    class Meta:
        ordering = ["kind", "id"]


class TdsConsent(FirmScopedModel):
    """The employee agreed that figures go between their own return and the salary record of their employer."""
    IN, OUT = "IN", "OUT"
    WAYS = [(IN, "From the employee's own computation into the salary return"), (OUT, "From the salary return into the employee's own computation")]
    salary = models.ForeignKey(TdsSalary, on_delete=models.CASCADE, related_name="consents")
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="+")
    way = models.CharField(max_length=3, choices=WAYS)
    given_on = models.DateField()
    how = models.CharField(max_length=200)

    class Meta:
        ordering = ["-created_at", "-id"]


# ---------------------------------------------------------------- from whom

class Deductee(NumbersMasked, FirmScopedModel):
    """A payee, employee or buyer of one client, in every year and form."""
    masked_fields = ("pan",)
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="deductees")
    name = models.CharField(max_length=75)
    pan = models.CharField(max_length=10, blank=True, default="")
    pan_state = models.CharField(max_length=14, choices=PAN_STATES, default=PAN_GIVEN)
    kind = models.CharField(max_length=10, choices=KINDS, blank=True, default="")
    senior = models.BooleanField(default=False)
    non_filer = models.BooleanField(default=False)  # section 206AB, for the years it was in force
    check_state = models.CharField(max_length=14, choices=PAN_CHECKS, default=UNCHECKED)
    check_name = models.CharField(max_length=125, blank=True, default="")
    checked_at = models.DateTimeField(null=True, blank=True)
    check_source = models.CharField(max_length=60, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=20, blank=True, default="")
    address = models.TextField(blank=True, default="")
    # non-residents and collectees
    country = models.CharField(max_length=4, blank=True, default="")
    tin = models.CharField(max_length=25, blank=True, default="")
    status_code = models.CharField(max_length=2, blank=True, default="")
    # employees
    employee_id = models.CharField(max_length=30, blank=True, default="")
    designation = models.CharField(max_length=40, blank=True, default="")
    employed_from = models.DateField(null=True, blank=True)
    employed_to = models.DateField(null=True, blank=True)
    employee_type = models.CharField(max_length=1, choices=EMPLOYEE_TYPES, blank=True, default="")
    forms = models.JSONField(default=list, blank=True)  # the forms they were entered in: a payee without a deduction is still shown there
    more = models.JSONField(default=dict, blank=True)   # what only some forms ask: permanent establishment, director, opting out

    class Meta:
        ordering = ["name", "id"]
        constraints = [models.UniqueConstraint(fields=["client", "pan"], condition=~Q(pan=""), name="deductee_pan_once_per_client")]

    @property
    def pan_in_file(self) -> str:
        """What stands in the return file. An inoperative PAN is still a PAN: the official words are for one that is missing, applied for or wrong."""
        if self.pan and self.pan_state == PAN_GIVEN:
            return PAN_IN_FILE[PAN_INVALID] if self.check_state == "INVALID" else self.pan
        return PAN_IN_FILE.get(self.pan_state, PAN_IN_FILE[PAN_MISSING])

    @property
    def has_pan(self) -> bool:
        return bool(self.pan) and self.pan_state == PAN_GIVEN and self.check_state not in ("INVALID", "INOPERATIVE")

    def __str__(self):
        return self.name


class LowerCertificate(FirmScopedModel):
    tan = models.ForeignKey(TanRegistration, on_delete=models.PROTECT, related_name="lower_certificates")
    deductee = models.ForeignKey(Deductee, on_delete=models.PROTECT, related_name="lower_certificates")
    number = models.CharField(max_length=15)
    code = models.CharField(max_length=6)
    rate = models.DecimalField(max_digits=8, decimal_places=4)
    limit = money()
    used_before = money(default=0)  # what was used of it before the data in this software begins
    valid_from = models.DateField()
    valid_to = models.DateField()

    class Meta:
        ordering = ["-valid_from", "id"]
        constraints = [models.UniqueConstraint(fields=["tan", "number", "code"], name="tds_certificate_no_once")]


class Declaration(FirmScopedModel):
    """Form 15G, 15H or 121: the payee says that no tax will be due."""
    tan = models.ForeignKey(TanRegistration, on_delete=models.PROTECT, related_name="declarations")
    deductee = models.ForeignKey(Deductee, on_delete=models.PROTECT, related_name="declarations")
    form = models.CharField(max_length=4)
    fy = models.CharField(max_length=7)
    uin = models.CharField(max_length=26)
    amount = money()
    date = models.DateField()

    class Meta:
        ordering = ["-date", "id"]
        constraints = [models.UniqueConstraint(fields=["tan", "uin"], name="tds_uin_once")]


# ---------------------------------------------------------------- the return

class Returns(models.Manager):
    """Without the copy of the day of filing: it is as large as the return, and read only where it is asked for."""
    def get_queryset(self):
        return super().get_queryset().defer("as_filed")


class TdsReturn(FirmScopedModel):
    objects = Returns()

    tan = models.ForeignKey(TanRegistration, on_delete=models.PROTECT, related_name="returns")
    purpose = models.CharField(max_length=12, choices=QUARTERLY)
    fy = models.CharField(max_length=7)
    quarter = models.PositiveSmallIntegerField()
    law = models.CharField(max_length=4)
    number = models.PositiveSmallIntegerField(default=0)  # 0: the regular return, then every later one of the quarter; `kind` says what it is
    kind = models.CharField(max_length=10, choices=RETURN_KINDS, default=REGULAR)
    previous = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="corrections")
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    token_no = models.CharField(max_length=15, blank=True, default="")
    ack_no = models.CharField(max_length=40, blank=True, default="")
    filed_on = models.DateField(null=True, blank=True)
    fvu_version = models.CharField(max_length=10, blank=True, default="")
    layout_version = models.CharField(max_length=20, blank=True, default="")
    answers = models.JSONField(default=dict)   # what is asked for one return only: was the address changed, earlier token ...
    nil_reason = models.CharField(max_length=300, blank=True, default="")
    prepared_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reviewed_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    locked = models.BooleanField(default=False)
    superseded = models.BooleanField(default=False)  # a later return of the same quarter counts instead
    as_filed = models.JSONField(default=dict)        # deductor, challans and rows on the day of filing

    # What may still change on a filed return: where it stands, never what is in it.
    AFTER_FILING = ("status", "superseded", "token_no", "ack_no", "filed_on", "locked", "updated_at", "updated_by_id")
    audit_exclude = ("as_filed",)

    class Meta:
        ordering = ["tan_id", "fy", "quarter", "purpose", "number"]
        constraints = [models.UniqueConstraint(fields=["tan", "purpose", "fy", "quarter", "number"], name="tds_return_once"),
                       models.CheckConstraint(condition=Q(quarter__gte=1, quarter__lte=4), name="tds_quarter_1_to_4")]
        indexes = [models.Index(fields=["firm", "fy", "quarter"])]

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            old = type(self).objects.filter(pk=self.pk).values().first()
            if old and old["locked"]:
                changed = [f.attname for f in self._meta.concrete_fields if f.attname not in self.AFTER_FILING and old[f.attname] != getattr(self, f.attname)]
                if changed or not self.locked:
                    raise locked_error()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if type(self).objects.filter(pk=self.pk, locked=True).exists():
            raise locked_error()
        return super().delete(*args, **kwargs)


def locked_error() -> BusinessRuleError:
    return BusinessRuleError("This return is filed, so it cannot be changed. Make a correction return instead.", code="locked", status_code=409)


# ---------------------------------------------------------------- what was paid

class TdsChallan(FirmScopedModel):
    tan = models.ForeignKey(TanRegistration, on_delete=models.PROTECT, related_name="challans")
    fy = models.CharField(max_length=7)
    quarter = models.PositiveSmallIntegerField()                     # where it was entered; it can be used elsewhere too
    purpose = models.CharField(max_length=12, choices=QUARTERLY)
    law = models.CharField(max_length=4)
    date = models.DateField()
    section = models.CharField(max_length=6, blank=True, default="")  # old law only: one section for one challan
    tax = money(default=0)
    surcharge = money(default=0)
    cess = money(default=0)
    interest = money(default=0)
    fee = money(default=0)
    other = money(default=0)
    total = money(default=0)
    serial_no = models.CharField(max_length=5, blank=True, default="")
    bsr = models.CharField(max_length=7, blank=True, default="")     # or the receipt number of Form 24G, for a book entry
    minor_head = models.CharField(max_length=3, blank=True, default="")
    major_head = models.CharField(max_length=4, blank=True, default="")
    book_entry = models.BooleanField(default=False)
    check_state = models.CharField(max_length=10, choices=CHALLAN_CHECKS, default=UNCHECKED)
    checked_at = models.DateTimeField(null=True, blank=True)
    check_source = models.CharField(max_length=60, blank=True, default="")
    check_differs = models.JSONField(default=dict)                   # field -> what the bank has
    source = models.CharField(max_length=40, blank=True, default="")

    CHECKED = ("date", "section", "tax", "surcharge", "cess", "interest", "fee", "other", "serial_no", "bsr", "minor_head")

    class Meta:
        ordering = ["date", "id"]
        constraints = [models.UniqueConstraint(fields=["tan", "date", "bsr", "serial_no"], condition=~Q(serial_no="") & ~Q(bsr=""), name="tds_challan_once"),
                       models.CheckConstraint(condition=Q(tax__gte=0, surcharge__gte=0, cess__gte=0, interest__gte=0, fee__gte=0, other__gte=0), name="tds_challan_not_negative")]
        indexes = [models.Index(fields=["tan", "fy", "quarter"])]

    @property
    def tax_paid(self) -> Decimal:
        """What there is for deductions: tax with surcharge and cess, without interest and fee."""
        return self.tax + self.surcharge + self.cess

    def save(self, *args, **kwargs):
        self.total = self.tax_paid + self.interest + self.fee + self.other
        old = type(self).objects.filter(pk=self.pk).values(*self.CHECKED, "check_state", "checked_at").first() if self.pk else None
        # checked against the bank as it was: once it is changed it is not checked any more
        if old and old["check_state"] == self.check_state != UNCHECKED and old["checked_at"] == self.checked_at and any(old[f] != getattr(self, f) for f in self.CHECKED):
            self.check_state, self.checked_at, self.check_source, self.check_differs = UNCHECKED, None, "", {}
        super().save(*args, **kwargs)


class TdsChallanCode(BaseModel):
    """New law: how the tax of one challan is split over payment codes."""
    challan = models.ForeignKey(TdsChallan, on_delete=models.CASCADE, related_name="codes")
    code = models.CharField(max_length=6)
    tax = money()

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["challan", "code"], name="tds_code_once_in_challan")]


class TdsChallanAllocation(BaseModel):
    """How much of a challan's interest and other amounts is meant for one quarter of one form."""
    challan = models.ForeignKey(TdsChallan, on_delete=models.CASCADE, related_name="allocations")
    purpose = models.CharField(max_length=12, choices=QUARTERLY)
    fy = models.CharField(max_length=7)
    quarter = models.PositiveSmallIntegerField()
    interest = money(default=0)
    others = money(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["challan", "purpose", "fy", "quarter"], name="tds_allocation_once")]


class TdsDeduction(BaseModel):
    """One payment to one payee in one return."""
    ret = models.ForeignKey(TdsReturn, on_delete=models.CASCADE, related_name="deductions")
    challan = models.ForeignKey(TdsChallan, null=True, blank=True, on_delete=models.PROTECT, related_name="deductions")
    deductee = models.ForeignKey(Deductee, on_delete=models.PROTECT, related_name="deductions")
    code = models.CharField(max_length=6, blank=True, default="")
    amount = money()
    paid_on = models.DateField()
    deducted_on = models.DateField(null=True, blank=True)
    taxed_on = money(default=0)     # what the tax was worked on: with earlier payments, once the year's limit was crossed
    rate = models.DecimalField(max_digits=8, decimal_places=4, default=0)
    tax = money(default=0)
    surcharge = money(default=0)
    cess = money(default=0)
    total = money(default=0)
    typed = models.CharField(max_length=4, blank=True, default="", choices=[("", "Worked out"), ("RATE", "Rate typed"), ("TAX", "Tax typed")])
    why = models.CharField(max_length=300, blank=True, default="")
    reason = models.CharField(max_length=2, blank=True, default="")
    certificate_no = models.CharField(max_length=15, blank=True, default="")
    uin = models.CharField(max_length=26, blank=True, default="")
    extra = models.JSONField(default=dict)   # non-residents, TCS and cash withdrawals: the columns only those forms have
    origin = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="+")  # the row of the return this one corrects
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        constraints = [models.CheckConstraint(condition=Q(amount__gte=0, tax__gte=0, surcharge__gte=0, cess__gte=0), name="tds_deduction_not_negative")]
        indexes = [models.Index(fields=["challan"]), models.Index(fields=["deductee", "paid_on"])]

    def save(self, *args, **kwargs):
        if TdsReturn.objects.filter(pk=self.ret_id, locked=True).exists():
            raise locked_error()
        self.total = self.tax + self.surcharge + self.cess
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if TdsReturn.objects.filter(pk=self.ret_id, locked=True).exists():
            raise locked_error()
        return super().delete(*args, **kwargs)


# ---------------------------------------------------------------- by PAN, without a TAN

class PanForm(FirmScopedModel):
    """One Form 141 (26QB, 26QC, 26QD or 26QE before it): one payer, one schedule, one month of deduction. It is challan and statement in one."""
    DRAFT, FILED, NOT_FILED = "DRAFT", "FILED", "NOT_FILED"
    STATUSES = [(DRAFT, "Draft"), (FILED, "Filed"), (NOT_FILED, "Not filed after all")]
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="pan_forms")
    purpose = models.CharField(max_length=12, choices=BY_PAN)
    law = models.CharField(max_length=4)
    fy = models.CharField(max_length=7)
    day = models.DateField()                 # of payment or credit, the earlier: it decides the Act and the year
    month = models.DateField()               # the first day of the month in which the tax is deducted
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    share = models.DecimalField(max_digits=7, decimal_places=4, default=100)  # of the client among the joint payers, in %
    data = models.JSONField(default=dict)    # the boxes of the schedule: bypan/boxes.py. No PAN stands in here
    previous = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="next_forms")  # the instalment before this one
    pay_on = models.DateField(null=True, blank=True)
    ack_no = models.CharField(max_length=40, blank=True, default="")
    filed_on = models.DateField(null=True, blank=True)
    paid = models.JSONField(default=dict)    # as the receipt has it: BSR code, serial number, tax, interest, fee
    remarks = models.CharField(max_length=300, blank=True, default="")
    locked = models.BooleanField(default=False)
    demo = models.BooleanField(default=False)

    AFTER_FILING = ("status", "ack_no", "filed_on", "paid", "remarks", "updated_at", "updated_by_id")

    class Meta:
        ordering = ["-month", "-id"]
        indexes = [models.Index(fields=["firm", "month"]), models.Index(fields=["client", "purpose", "fy"])]
        constraints = [models.CheckConstraint(condition=Q(share__gt=0, share__lte=100), name="tds_pan_form_share")]

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            old = type(self).objects.filter(pk=self.pk).values().first()
            if old and old["locked"] and any(old[f.attname] != getattr(self, f.attname) for f in self._meta.concrete_fields if f.attname not in self.AFTER_FILING):
                raise pan_form_locked()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if type(self).objects.filter(pk=self.pk, locked=True).exists():
            raise pan_form_locked()
        return super().delete(*args, **kwargs)


def pan_form_locked() -> BusinessRuleError:
    return BusinessRuleError("This form is filed, so it cannot be changed here. A filed form is corrected at TRACES.", code="locked", status_code=409)


class PartOfPanForm(BaseModel):
    class Meta:
        abstract = True

    def _open(self):
        if PanForm.objects.filter(pk=self.form_id, locked=True).exists():
            raise pan_form_locked()

    def save(self, *args, **kwargs):
        self._open()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self._open()
        return super().delete(*args, **kwargs)


class PanFormBuyer(NumbersMasked, PartOfPanForm):
    """Another tenant or buyer beside the client. Each of them files a form of their own."""
    masked_fields = ("pan",)
    form = models.ForeignKey(PanForm, on_delete=models.CASCADE, related_name="buyers")
    name = models.CharField(max_length=75)
    pan = models.CharField(max_length=10, blank=True, default="")
    share = models.DecimalField(max_digits=7, decimal_places=4)

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(share__gt=0, share__lt=100), name="tds_pan_buyer_share")]


class PanFormRow(PartOfPanForm):
    """One payee of the form: a landlord, a seller, a contractor."""
    form = models.ForeignKey(PanForm, on_delete=models.CASCADE, related_name="rows")
    deductee = models.ForeignKey(Deductee, on_delete=models.PROTECT, related_name="pan_rows")
    share = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    paid_on = models.DateField()
    deducted_on = models.DateField(null=True, blank=True)
    amount = money(default=0)
    before = money(default=0)                   # paid in earlier instalments
    in_year = money(null=True, blank=True)      # paid since 1 April with this payment, where it was typed
    typed_base = money(null=True, blank=True)
    typed_rate = models.DecimalField(max_digits=8, decimal_places=4, null=True, blank=True)
    taxed_on = money(default=0)
    rate = models.DecimalField(max_digits=8, decimal_places=4, default=0)
    tax = money(default=0)
    surcharge = money(default=0)
    cess = money(default=0)
    total = money(default=0)
    why = models.CharField(max_length=300, blank=True, default="")
    reason = models.CharField(max_length=5, blank=True, default="")
    certificate_no = models.CharField(max_length=15, blank=True, default="")
    extra = models.JSONField(default=dict)      # what only one schedule asks for

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(amount__gte=0, before__gte=0, tax__gte=0, surcharge__gte=0, cess__gte=0), name="tds_pan_row_not_negative")]

    def save(self, *args, **kwargs):
        self.total = self.tax + self.surcharge + self.cess
        super().save(*args, **kwargs)


# ---------------------------------------------------------------- what came of it

class TdsFile(FirmScopedModel):
    """Every file that was made or taken in. It is never changed: a new one is a new version."""
    KINDS = [("INPUT", "Return file"), ("FVU", "Checked file (.fvu)"), ("CSI", "Challan file (.csi)"), ("CONTROL", "Control totals"), ("STATS", "Statistics"), ("ERRORS", "Errors of the checking utility"),
             ("RECEIPT", "Acknowledgement"), ("DRAFT", "Draft"), ("REPORT", "Report"), ("CONSO", "Consolidated file"), ("JUSTIFICATION", "Justification report"), ("CERTIFICATE", "Certificate"),
             ("IMPORT", "Imported file"), ("PAN", "PAN check result"), ("STATUS", "Status list"), ("OTHER", "Other")]
    tan = models.ForeignKey(TanRegistration, null=True, blank=True, on_delete=models.PROTECT, related_name="files")
    ret = models.ForeignKey(TdsReturn, null=True, blank=True, on_delete=models.PROTECT, related_name="files")
    pan_form = models.ForeignKey(PanForm, null=True, blank=True, on_delete=models.PROTECT, related_name="files")  # of a form without a TAN
    kind = models.CharField(max_length=14, choices=KINDS)
    name = models.CharField(max_length=160)
    content = models.BinaryField()
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    version = models.PositiveSmallIntegerField(default=1)
    made_here = models.BooleanField(default=True)
    note = models.CharField(max_length=300, blank=True, default="")
    audit_exclude = ("content",)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [models.CheckConstraint(condition=Q(tan__isnull=False) | Q(pan_form__isnull=False), name="tds_file_of_something")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("A kept file is never changed.")
        super().save(*args, **kwargs)


class TdsPayment(FirmScopedModel):
    """A challan that is made at the portal for a month: what goes into it, until it is paid. CA Mitra moves no money: this is a sheet to copy from."""
    GENERATED, PAID = "GENERATED", "PAID"
    STATES = [(GENERATED, "Generated"), (PAID, "Paid")]  # Due is worked out, Expired is a generated one past its last day
    tan = models.ForeignKey(TanRegistration, on_delete=models.PROTECT, related_name="payments")
    fy = models.CharField(max_length=7)
    month = models.DateField()  # its first day
    purpose = models.CharField(max_length=12, choices=QUARTERLY)
    major_head = models.CharField(max_length=4, blank=True, default="")
    minor_head = models.CharField(max_length=3, blank=True, default="")
    lines = models.JSONField(default=list)      # [{"code", "tax", "surcharge", "cess", "interest"}]
    fee = money(default=0)
    other = money(default=0)
    total = money(default=0)
    rows = models.JSONField(default=list)       # the deductions it is for
    interest_for = models.JSONField(default=list)  # and those whose interest is in it
    state = models.CharField(max_length=10, choices=STATES, default=GENERATED)
    crn = models.CharField(max_length=20, blank=True, default="")
    made_on = models.DateField()
    valid_until = models.DateField()
    challan = models.ForeignKey(TdsChallan, null=True, blank=True, on_delete=models.SET_NULL, related_name="payments")

    class Meta:
        ordering = ["-made_on", "-id"]


class TdsMake(BaseModel):
    """One go at making the return file: what was asked, what the checking utility said, and the files that came of it. A new go is a new record."""
    RUNNING, BY_HAND, WRONG, GOOD, FAILED = "RUNNING", "BY_HAND", "WRONG", "GOOD", "FAILED"
    STATES = [(RUNNING, "Being checked"), (BY_HAND, "Made, not checked yet"), (WRONG, "The utility found errors"), (GOOD, "Checked, no errors"), (FAILED, "The utility did not run")]
    ret = models.ForeignKey(TdsReturn, on_delete=models.CASCADE, related_name="makes")
    state = models.CharField(max_length=8, choices=STATES, default=RUNNING)
    fingerprint = models.CharField(max_length=64)  # of what is in the file, without the day it was made: a return that changed has another one
    layout_version = models.CharField(max_length=20)
    checker = models.CharField(max_length=10)
    answers = models.JSONField(default=dict)
    totals = models.JSONField(default=dict)
    places = models.JSONField(default=list)      # line of the file -> [screen, row, how a person finds it]
    errors = models.JSONField(default=list)
    said = models.CharField(max_length=500, blank=True, default="")
    files = models.ManyToManyField(TdsFile, related_name="makes")
    beat_at = models.DateTimeField(default=timezone.now)
    audit_exclude = ("places", "errors", "beat_at")

    class Meta:
        ordering = ["-id"]


class TdsApproval(BaseModel):
    """The client's yes to a draft. It holds for that draft only: when the return changes, it has to be asked for again."""
    WAYS = [("EMAIL", "Email"), ("MESSAGE", "Message"), ("PAPER", "On paper"), ("MEETING", "In a meeting"), ("PHONE", "By phone")]
    YES, CHANGES = "APPROVED", "CHANGES"
    ANSWERS = [("", "Waiting"), (YES, "Approved"), (CHANGES, "Wants changes")]
    ret = models.ForeignKey(TdsReturn, on_delete=models.CASCADE, related_name="approvals")
    draft = models.ForeignKey(TdsFile, on_delete=models.PROTECT, related_name="+")
    fingerprint = models.CharField(max_length=64)
    sent_on = models.DateField()
    sent_to = models.CharField(max_length=200)
    way = models.CharField(max_length=8, choices=WAYS)
    answer = models.CharField(max_length=8, choices=ANSWERS, blank=True, default="")
    answered_on = models.DateField(null=True, blank=True)
    answered_by = models.CharField(max_length=120, blank=True, default="")
    note = models.CharField(max_length=500, blank=True, default="")
    evidence = models.ForeignKey(TdsFile, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-id"]


class TdsAccepted(BaseModel):
    """A warning that someone looked at and let stand, with the reason. created_by is who. It holds for these words only: once the warning
    says something else it is open again."""
    ret = models.ForeignKey(TdsReturn, on_delete=models.CASCADE, related_name="accepted")
    key = models.CharField(max_length=120)
    message = models.CharField(max_length=500)
    reason = models.CharField(max_length=300)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["ret", "key"], name="tds_accepted_once")]


class TdsStatusEvent(BaseModel):
    """Every status a return ever had. created_by is who wrote it down."""
    ret = models.ForeignKey(TdsReturn, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=10, choices=STATUSES)
    note = models.CharField(max_length=500, blank=True, default="")
    on = models.DateField(null=True, blank=True)  # the day the department gives for it
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-at", "-id"]


class TdsStep(BaseModel):
    """What a named person did on the way to the department. created_by and created_at are who and when."""
    REVIEWED, UPLOADED, VERIFIED = "REVIEWED", "UPLOADED", "VERIFIED"
    STEPS = [(REVIEWED, "Reviewed"), (UPLOADED, "Uploaded"), (VERIFIED, "Verified")]
    WAYS = [("DSC", "Digital signature (DSC)"), ("OTP", "Aadhaar OTP"), ("EVC", "EVC, by bank or demat account")]
    ret = models.ForeignKey(TdsReturn, on_delete=models.CASCADE, related_name="steps")
    step = models.CharField(max_length=8, choices=STEPS)
    how = models.CharField(max_length=3, choices=WAYS, blank=True, default="")
    make = models.ForeignKey(TdsMake, null=True, blank=True, on_delete=models.PROTECT, related_name="+")  # the file that was looked at
    note = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["ret", "step"], name="tds_step_once")]


class TdsBase(BaseModel):
    """What the department has: the consolidated file a correction starts from, and which record here is which line of it."""
    ret = models.OneToOneField(TdsReturn, on_delete=models.CASCADE, related_name="base")
    file = models.ForeignKey(TdsFile, on_delete=models.PROTECT, related_name="+")
    records = models.JSONField(default=dict)  # BH: its fields; CD, DD, SD ...: number in the file -> its fields
    links = models.JSONField(default=dict)    # deductions, challans, salaries: number of our record -> number in the file
    echo = models.JSONField(default=dict)     # how our own records read in the format before anything was changed
    was = models.JSONField(default=dict)      # our records as they stood at the start
    audit_exclude = ("records", "links", "echo", "was")


class TdsDefault(BaseModel):
    """A line of a Justification Report."""
    ret = models.ForeignKey(TdsReturn, on_delete=models.CASCADE, related_name="defaults")
    file = models.ForeignKey(TdsFile, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20)
    amount = money()
    challan = models.ForeignKey(TdsChallan, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    deduction = models.ForeignKey(TdsDeduction, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    details = models.JSONField(default=dict)
    settled = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["id"]


class TdsCertificate(BaseModel):
    """The certificate one payee has to get for one quarter (for a salary: for the year; without a TAN: for one form)."""
    WANTED, ASKED, READY_THERE, HERE, SIGNED, SENT = "NEEDED", "REQUESTED", "READY", "DOWNLOADED", "SIGNED", "SENT"
    STATES = [(WANTED, "Needed"), (ASKED, "Requested"), (READY_THERE, "Ready to download"), (HERE, "Downloaded"), (SIGNED, "Signed"), (SENT, "Sent")]
    ret = models.ForeignKey(TdsReturn, null=True, blank=True, on_delete=models.PROTECT, related_name="certificates")
    pan_form = models.ForeignKey(PanForm, null=True, blank=True, on_delete=models.PROTECT, related_name="certificates")
    deductee = models.ForeignKey(Deductee, on_delete=models.PROTECT, related_name="certificates")
    form = models.CharField(max_length=8)
    state = models.CharField(max_length=10, choices=STATES, default=WANTED)
    file = models.ForeignKey(TdsFile, null=True, blank=True, on_delete=models.PROTECT, related_name="+")  # as it stands now: from TRACES, or signed
    part_b = models.ForeignKey(TdsFile, null=True, blank=True, on_delete=models.PROTECT, related_name="+")  # of a salary, where it is a file of its own
    facts = models.JSONField(default=dict)     # what was read in the file: number, tax, parts, whether it is signed
    matching = models.JSONField(default=dict)  # F, U, P, O -> how many of its challans
    sent_to = models.CharField(max_length=200, blank=True, default="")
    sent_on = models.DateTimeField(null=True, blank=True)
    audit_exclude = ("facts",)

    class Meta:
        ordering = ["deductee__name", "id"]
        constraints = [models.UniqueConstraint(fields=["ret", "deductee", "form"], name="tds_certificate_once"), models.UniqueConstraint(fields=["pan_form", "deductee"], name="tds_pan_certificate_once"),
                       models.CheckConstraint(condition=Q(ret__isnull=False, pan_form__isnull=True) | Q(ret__isnull=True, pan_form__isnull=False), name="tds_certificate_of_one")]


class TdsSending(BaseModel):
    """One certificate that went to one payee: who sent it, when, where to and which file. It is written before the mail leaves, so that
    a sending that broke off in the middle is seen, and is not simply done again."""
    GOING, GONE, FAILED = "SENDING", "SENT", "FAILED"
    STATES = [(GOING, "Not known"), (GONE, "Sent"), (FAILED, "Not sent")]
    MAIL, HAND = "MAIL", "HAND"
    WAYS = [(MAIL, "By e-mail"), (HAND, "Given in another way")]
    certificate = models.ForeignKey(TdsCertificate, on_delete=models.PROTECT, related_name="sendings")
    way = models.CharField(max_length=4, choices=WAYS, default=MAIL)
    to = models.CharField(max_length=200)
    files = models.JSONField(default=list)  # the TdsFile records that went
    state = models.CharField(max_length=8, choices=STATES, default=GOING)
    on = models.DateField()
    error = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["-id"]


class TdsJob(models.Model):
    """A large file that is being gone through beside the web request. Its lines are written on a connection of their own, so that the
    screen sees how far it is while nothing of the work itself is saved yet."""
    RUNNING, DONE, FAILED = "RUNNING", "DONE", "FAILED"
    staged = models.ForeignKey("imports.StagedImport", on_delete=models.CASCADE, related_name="tds_jobs")
    what = models.CharField(max_length=10)          # REVIEW or SAVE
    state = models.CharField(max_length=8, default=RUNNING)
    doing = models.CharField(max_length=80, blank=True, default="")
    done = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=500, blank=True, default="")
    details = models.JSONField(default=dict)
    by = models.ForeignKey("core.User", null=True, on_delete=models.SET_NULL, related_name="+")
    started_at = models.DateTimeField(default=timezone.now)
    beat_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-id"]


class TdsUndo(models.Model):
    """What an import changed, so that the last one can be taken back: the records it made, and those it changed or deleted as they were."""
    staged = models.OneToOneField("imports.StagedImport", on_delete=models.CASCADE, related_name="tds_undo")
    data = models.JSONField(default=dict)
    undone_at = models.DateTimeField(null=True, blank=True)
    undone_by = models.ForeignKey("core.User", null=True, on_delete=models.SET_NULL, related_name="+")


# ---------------------------------------------------------------- who may do what

class TdsTaskStep(BaseModel):
    """One step of the work on a quarter. The rows without a firm are the usual ones; a firm that changes them has a whole list of its own."""
    PREPARER, REVIEWER = "PREPARER", "REVIEWER"
    BY = [(PREPARER, "Preparer"), (REVIEWER, "Reviewer")]
    FACTS = [("", "Ticked by hand"), ("ENTERED", "Deductions are entered"), ("DEPOSITED", "Every tax has a challan"), ("CHECKED", "Challans matched and PANs checked"), ("REVIEW", "Handed over for review"),
             ("READY", "Approved"), ("FILED", "Filed"), ("PROCESSED", "Processed by the department"), ("CERTIFIED", "All certificates sent")]
    firm = models.ForeignKey("core.Firm", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    place = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=120)
    by = models.CharField(max_length=8, choices=BY)
    what = models.CharField(max_length=12, choices=TdsDueDate.WHAT)   # the last day it is counted from
    days = models.SmallIntegerField(default=0, help_text="Days before that day. Below zero: days after it")
    fact = models.CharField(max_length=10, choices=FACTS, blank=True, default="", help_text="What CA Mitra sees by itself")

    class Meta:
        ordering = ["place", "id"]
        constraints = [models.UniqueConstraint(fields=["firm", "name"], name="tds_task_step_once", nulls_distinct=False)]


class TdsTask(FirmScopedModel):
    """A step for one TAN, form and quarter, with the person who does it. Whether a step with a fact is done is seen in the return, not kept here."""
    OPEN, DONE, SKIPPED = "OPEN", "DONE", "SKIPPED"
    STATES = [(OPEN, "Open"), (DONE, "Done"), (SKIPPED, "Not needed")]
    tan = models.ForeignKey(TanRegistration, on_delete=models.CASCADE, related_name="tasks")
    purpose = models.CharField(max_length=12, choices=QUARTERLY)
    fy = models.CharField(max_length=7)
    quarter = models.PositiveSmallIntegerField()
    place = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=120)
    by = models.CharField(max_length=8, choices=TdsTaskStep.BY)
    fact = models.CharField(max_length=10, choices=TdsTaskStep.FACTS, blank=True, default="")
    due = models.DateField(null=True, blank=True)
    who = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=8, choices=STATES, default=OPEN)
    closed_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    closed_on = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["due", "tan_id", "place", "id"]
        constraints = [models.UniqueConstraint(fields=["tan", "purpose", "fy", "quarter", "name"], name="tds_task_once")]
        indexes = [models.Index(fields=["firm", "fy", "quarter"])]


class TdsAudit(FirmScopedModel):
    """The TDS part of the tax audit report of a client for a year. Once confirmed, its figures stay as they were."""
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="tds_audits")
    fy = models.CharField(max_length=7)
    clauses = models.JSONField(default=dict)   # numbers the Act's own list does not have yet: typed by the firm
    note = models.CharField(max_length=1000, blank=True, default="")
    confirmed_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    figures = models.JSONField(default=dict)   # the whole report on the day it was confirmed

    audit_exclude = ("figures",)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["client", "fy"], name="tds_audit_once")]


class TdsAuditLine(BaseModel):
    """What only the books can say: all payments of a nature, and how much of it was liable. Nothing here is worked out by CA Mitra."""
    audit = models.ForeignKey(TdsAudit, on_delete=models.CASCADE, related_name="lines")
    tan = models.ForeignKey(TanRegistration, on_delete=models.CASCADE, related_name="+")
    purpose = models.CharField(max_length=12, choices=QUARTERLY)
    code = models.CharField(max_length=6, blank=True, default="")
    total = money(null=True, blank=True)
    liable = money(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["audit", "tan", "purpose", "code"], name="tds_audit_line_once"),
                       models.CheckConstraint(condition=(Q(total__isnull=True) | Q(total__gte=0)) & (Q(liable__isnull=True) | Q(liable__gte=0)), name="tds_audit_line_not_negative")]


class TdsRight(BaseModel):
    RIGHTS = [("VIEW", "See TDS work"), ("PREPARE", "Prepare returns"), ("REVIEW", "Review and approve"), ("FILE", "Record a filing"), ("RATES", "Change and confirm rates, limits and dates"),
              ("PAN", "See full PAN and TAN"), ("PASSWORDS", "Manage portal logins"), ("SEND", "Send certificates")]
    firm = models.ForeignKey("core.Firm", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    role = models.CharField(max_length=20)
    right = models.CharField(max_length=10, choices=RIGHTS)
    allowed = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["firm", "role", "right"], name="tds_right_once", nulls_distinct=False)]


# ---------------------------------------------------------------- the workspace

SCREENS = [("deductor", "Deductor"), ("deductee", "Deductee"), ("challan", "Challan"), ("deduction", "Deduction"), ("salary", "Salary")]


class TdsYearFile(FirmScopedModel):
    """What a person opens and saves: one TAN in one year, with all four forms and four quarters. It holds no figures of its own."""
    tan = models.ForeignKey(TanRegistration, on_delete=models.CASCADE, related_name="year_files")
    fy = models.CharField(max_length=7)
    name = models.CharField(max_length=100, blank=True, default="")  # empty: a New File that was never saved

    class Meta:
        ordering = ["name", "id"]
        constraints = [models.UniqueConstraint(fields=["tan", "fy"], name="tds_file_once")]

    def __str__(self):
        return self.name or "New File"


class TdsOpened(models.Model):
    """Where a user was last. It is no business record, so it leaves no line in the change log."""
    user = models.OneToOneField("core.User", on_delete=models.CASCADE, related_name="tds_opened")
    file = models.ForeignKey(TdsYearFile, on_delete=models.CASCADE, related_name="+")
    purpose = models.CharField(max_length=12, choices=QUARTERLY)
    quarter = models.PositiveSmallIntegerField(default=1)
    screen = models.CharField(max_length=10, choices=SCREENS, default="deductor")
    at = models.DateTimeField(auto_now=True)


class TdsDraft(NumbersMasked, BaseModel):
    """A column of the table that is not complete enough to be a record yet: a challan without a date, a deduction without an amount.
    It is kept as it was typed, counts in no sum, and stands in the error list. Once the rest is there it becomes the record."""
    ret = models.ForeignKey(TdsReturn, on_delete=models.CASCADE, related_name="drafts")
    screen = models.CharField(max_length=10, choices=SCREENS)
    challan = models.ForeignKey(TdsChallan, null=True, blank=True, on_delete=models.CASCADE, related_name="drafts")
    data = models.JSONField(default=dict)
    audit_exclude = ("data",)  # it can hold a PAN

    class Meta:
        ordering = ["id"]


class TdsScreenRow(BaseModel):
    """One field name at the left of a screen. What it does is in `flags`, with the letters of the owner's sample (official/work.json)."""
    screen = models.CharField(max_length=10, choices=SCREENS)
    purpose = models.CharField(max_length=12, choices=QUARTERLY, blank=True, default="")  # empty: the same in every form
    part = models.CharField(max_length=8, blank=True, default="")  # of the Deductor screen: left, right, govt
    position = models.PositiveSmallIntegerField()
    key = models.CharField(max_length=20)
    label = models.CharField(max_length=80, blank=True, default="")
    old_label = models.CharField(max_length=80, blank=True, default="")
    list_code = models.CharField(max_length=20, blank=True, default="")
    shown_when = models.CharField(max_length=60, blank=True, default="")
    flags = models.JSONField(default=dict, blank=True)
    help = models.TextField(blank=True, default="")
    source = models.CharField(max_length=4, blank=True, default="")

    class Meta:
        ordering = ["screen", "purpose", "part", "position"]
        constraints = [models.UniqueConstraint(fields=["screen", "purpose", "part", "key"], name="tds_screen_row_once")]


class TdsListItem(BaseModel):
    """One line of a dropdown of the workspace. A line with a firm is one the firm added with F3."""
    firm = models.ForeignKey("core.Firm", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    list_code = models.CharField(max_length=20)
    position = models.PositiveSmallIntegerField(default=0)
    label = models.CharField(max_length=300)
    code = models.CharField(max_length=40, blank=True, default="")   # what is kept and goes into the file
    law = models.CharField(max_length=4, blank=True, default="")     # empty: under both Acts
    source = models.CharField(max_length=4, blank=True, default="")

    class Meta:
        ordering = ["list_code", "position", "id"]
        constraints = [models.UniqueConstraint(fields=["firm", "list_code", "law", "label"], name="tds_list_item_once", nulls_distinct=False)]


class TdsMenuEntry(BaseModel):
    """One entry of the menus and of the right-click menus."""
    menu = models.CharField(max_length=24)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="below")
    position = models.PositiveSmallIntegerField()
    label = models.CharField(max_length=160, blank=True, default="")  # empty: a line between two groups
    key = models.CharField(max_length=20, blank=True, default="")
    act = models.CharField(max_length=60, blank=True, default="")
    only = models.JSONField(default=list, blank=True)     # the forms that have it; empty: all
    flags = models.JSONField(default=dict, blank=True)
    off = models.CharField(max_length=300, blank=True, default="")  # why it is grey
    source = models.CharField(max_length=4, blank=True, default="")

    class Meta:
        ordering = ["menu", "position"]
