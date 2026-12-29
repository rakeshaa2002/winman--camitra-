"""
GST beside income tax: one client, one or more GSTINs, returns for months, quarters and years.

  The law as data      GstRateParam, GstState, GstFormRule, GstDueDate, GstCellRule
  The annual forms     GstFormYear, GstFormSchedule, GstFormLine: what GSTR-9 and GSTR-9C consist of in each financial year
  Who files what       GstRegistration (one GSTIN) with dated GstTypeSpan and GstFilingScheme, GstTurnover as the portal has it
  What is filed        GstReturn and GstPayment, each for a period that is a range of days
  What is in it        rows (PortalRow: one class for each table of the forms), figures that are typed (GstFigure) and
                       cells the portal works out (GstCell)
  Whom and what        GstItem, GstCustomer, GstSupplier: the masters of a client, which the rows are filled from
  What was bought      GstInwardDocument: purchases as they are in the books, and as suppliers reported them (GSTR-2A, GSTR-2B)
  Which credit counts  GstReconciliation, one for each GSTR-2B, with a GstReconRow for each document of the books and of GSTR-2B
  For the year         GstYearDecision (what was found in the returns of the next year), GstYearAdjustment, GstText (reasons),
                       GstSignatory (who signs and who files), GstSupportingFile
  How it travels       GstTransport, GstFormTransport, GstSetting, GstPortalRequest with its GstPortalAttempt history
  Signing in           GstCredential and its log GstCredentialUse, GstSession

THREE THINGS INCOME TAX DOES NOT HAVE
  Period      a range with a type. There is no month number anywhere.
  Dates       what a taxpayer is, and how often they file, holds from a day to a day. A return of an earlier period is
              made under what held then, so nothing here is overwritten when it changes: a new span begins.
  Sent state  a row knows whether the portal has it. The columns that identify it there are then locked. The rules are in
              save() of the rows, so that an importer cannot go round them.

One client has one record with all periods in it. Turnover of last year, an invoice number used before and this year's
invoices declared next year are therefore plain queries (history.py).
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeBoundary, RangeOperators
from django.db import models, transaction
from django.db.models import F, Func, Q
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import BaseModel, FirmScopedModel, audit_event

from . import periods
from .reading import once
from .tax import Rate

# What a taxpayer is. Only the first two have forms so far; the others are here so that nothing assumes there are two.
REGULAR, COMPOSITION = "REGULAR", "COMPOSITION"
TAX_PAYER_TYPES = [(REGULAR, "Regular"), (COMPOSITION, "Composition"), ("ISD", "Input service distributor"), ("TDS", "Tax deductor (TDS)"),
                   ("TCS", "Tax collector (TCS)"), ("CASUAL", "Casual taxable person"), ("NON_RESIDENT", "Non-resident taxable person")]
COMPOSITION_CATEGORIES = [("TRADER", "Manufacturer or trader"), ("FOOD", "Food and drink, 6(b) of Schedule II"), ("SERVICES", "Supplier u/s 10(2A)"), ("EXEMPT", "Exempt supplies only")]

MONTHLY, QRMP = "MONTHLY", "QRMP"
SCHEMES = [(MONTHLY, "Monthly returns"), (QRMP, "Quarterly returns, monthly payment (QRMP)")]
SOURCES = [("PORTAL", "Read from the portal"), ("MANUAL", "Set by the preparer")]

FORMS = [("GSTR1", "GSTR-1"), ("GSTR1A", "GSTR-1A"), ("GSTR3B", "GSTR-3B"), ("GSTR9", "GSTR-9"), ("GSTR9C", "GSTR-9C"), ("CMP08", "CMP-08"), ("GSTR4", "GSTR-4"), ("IFF", "IFF")]
STATEMENTS = [("GSTR2A", "GSTR-2A"), ("GSTR2B", "GSTR-2B"), ("GSTR4A", "GSTR-4A")]  # made by the portal, never filed
PAYMENTS = [("PMT06", "PMT-06")]
FORM_NAMES = {**dict(FORMS + STATEMENTS + PAYMENTS), "IMS": "Invoice Management System"}  # IMS is no form: only its file is taken in
RETURN, STATEMENT, PAYMENT = "RETURN", "STATEMENT", "PAYMENT"

NOT_SENT, SENT, EDITED, DELETING = "NOT_SENT", "SENT", "SENT_THEN_EDITED", "DELETE_REQUESTED"
PORTAL_STATES = [(NOT_SENT, "Not on the portal"), (SENT, "On the portal"), (EDITED, "On the portal, changed here since"), (DELETING, "To be deleted on the portal")]
WHITE, YELLOW, PINK = "white", "yellow", "pink"

WITH_TAX, WITHOUT_TAX = ("SEWP", "EXPWP", "WPAY"), ("SEWOP", "EXPWOP", "WOPAY")  # zero-rated supplies, by whether tax was paid on them

GST_PORTAL, EINVOICE_PORTAL, GSP_PORTAL = "GST_PORTAL", "EINVOICE_PORTAL", "GSP"
PORTALS = [(GST_PORTAL, "GST portal"), (EINVOICE_PORTAL, "e-Invoice portal"), (GSP_PORTAL, "GST Suvidha Provider")]

HIDDEN, BUNDLED_BROWSER, USER_BROWSER, GSP, BY_HAND = "HIDDEN", "BUNDLED_BROWSER", "USER_BROWSER", "GSP", "BY_HAND"
TRANSPORTS = [(HIDDEN, "Direct, with a captcha"), (BUNDLED_BROWSER, "Browser of the software"), (USER_BROWSER, "Your own Chrome"), (GSP, "GST Suvidha Provider (one-time password)"),
              (BY_HAND, "By hand: the file is made here, and uploaded on the portal by you")]

QUEUED, IN_PROGRESS, PROCESSED, WITH_ERROR, REPORT_ASKED, REPORT_READY = (
    "QUEUED", "IN_PROGRESS", "PROCESSED", "PROCESSED_WITH_ERROR", "ERROR_REPORT_REQUESTED", "ERROR_REPORT_READY")
REQUEST_STATUSES = [(QUEUED, "Waiting in the portal's queue"), (IN_PROGRESS, "Being processed"), (PROCESSED, "Processed"), (WITH_ERROR, "Processed with errors"),
                    (REPORT_ASKED, "Error report asked for"), (REPORT_READY, "Error report ready")]
UNANSWERED = (QUEUED, IN_PROGRESS, WITH_ERROR, REPORT_ASKED)  # the errors themselves have still to come in the last two
UPLOAD, DOWNLOAD = "UPLOAD", "DOWNLOAD"
ROWS, REREAD, HSN_SUMMARY = "ROWS", "REREAD", "HSN"  # what can be asked for of one form, each by itself
DATASETS = {ROWS: "every row", REREAD: "as it is after the upload", HSN_SUMMARY: "HSN summary"}

# Where a return stands on its way to the portal. Three of the names are the portal's own for an upload (above).
NOTHING, DATA_ENTERED, VALIDATED, UPLOADED, SUMMARY, READY, FILED, COMPLETED = "", "DATA_ENTERED", "VALIDATED_LOCALLY", "UPLOADED", "SUMMARY_GENERATED", "READY_TO_FILE", "FILED", "COMPLETED"
RETURN_STATES = [(NOTHING, "Nothing entered"), (DATA_ENTERED, "Data entered"), (VALIDATED, "Validated here"), (UPLOADED, "Uploaded"), (IN_PROGRESS, "In progress on the portal"), (PROCESSED, "Processed"),
                 (WITH_ERROR, "Processed with error"), (SUMMARY, "Summary generated"), (READY, "Ready to file"), (FILED, "Filed"), (COMPLETED, "Completed")]
AT_FILING, AT_SET_OFF, ALWAYS = "FILE", "SET_OFF", "ALWAYS"  # the step after which a form cannot be changed any more


def money(**kwargs):
    return models.DecimalField(max_digits=17, decimal_places=2, default=0, **kwargs)


def percent(**kwargs):
    return models.DecimalField(max_digits=7, decimal_places=3, default=0, **kwargs)


class Listed(models.CharField):
    """A column with a dropdown. What can be chosen is in the table of lists (GstListItem, lists.py) under this number, so it is
    not written down here a second time; for the database it is a text like any other."""
    def __init__(self, *args, of: str = "", **kwargs):
        self.of = of
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, _, args, kwargs = super().deconstruct()
        return name, "django.db.models.CharField", args, kwargs

    def said(self, value) -> str:
        from . import lists
        return next((found for code in self.of.split() if (found := lists.said(code, value)) != str(value)), str(value or ""))

    def contribute_to_class(self, cls, name, **kwargs):
        super().contribute_to_class(cls, name, **kwargs)
        setattr(cls, f"get_{name}_display", lambda row: self.said(getattr(row, name)))


def once_at_a_time(name: str, *same: str) -> ExclusionConstraint:
    """No two rows of the same owner hold on the same day. The database refuses it, whoever writes."""
    days = Func(F("valid_from"), F("valid_to"), RangeBoundary(inclusive_lower=True, inclusive_upper=True), function="daterange", output_field=DateRangeField())
    return ExclusionConstraint(name=name, expressions=[(days, RangeOperators.OVERLAPS), *((field, RangeOperators.EQUAL) for field in same)])


def in_order(name: str) -> models.CheckConstraint:
    return models.CheckConstraint(name=name, condition=Q(valid_to=None) | Q(valid_to__gte=F("valid_from")))


# ---------------------------------------------------------------- the law as data

class GstRateParam(BaseModel):
    """A rate, limit or number of days, from a date on. The one with the latest valid_from holds, so a change is made by
    adding a row. Parameters that are a list (the rates of tax) have one row for each option, and may end."""
    parameter = models.CharField(max_length=50)
    option = models.CharField(max_length=20, blank=True, default="")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True, help_text="Only where it stops without another taking its place")
    value = models.DecimalField(max_digits=18, decimal_places=4)
    unit = models.CharField(max_length=10, choices=[("percent", "%"), ("rupees", "Rs"), ("number", "")], default="number")
    description = models.CharField(max_length=300, blank=True, default="")
    law_reference = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "gst_rate_param"
        ordering = ["parameter", "option", "valid_from"]
        constraints = [models.UniqueConstraint(fields=["parameter", "option", "valid_from"], name="gst_param_once_per_date"), in_order("gst_param_dates")]

    def __str__(self):
        return f"{self.parameter} {self.option} from {self.valid_from:%d-%m-%Y}: {self.value.normalize():f}"


class GstState(BaseModel):
    """States and union territories by date: a merged territory is there as itself and, for earlier periods, in its parts."""
    code = models.CharField(max_length=2)
    name = models.CharField(max_length=60)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    due_group = models.CharField(max_length=1, blank=True, default="", help_text="X or Y: which day a quarterly GSTR-3B is due")
    registers = models.BooleanField(default=True, help_text="A GSTIN can begin with it. Otherwise it is only a place of supply")

    class Meta:
        db_table = "gst_state"
        ordering = ["code", "valid_from"]
        constraints = [once_at_a_time("gst_state_once_at_a_time", "code"), in_order("gst_state_dates")]

    def __str__(self):
        return f"{self.code} {self.name}"


class GstListItem(BaseModel):
    """One entry of one dropdown: its place, its text, and what is stored for it and sent to the portal. See lists.py."""
    SOURCES = [("S", "Seen on a screen"), ("V", "Seen in a video"), ("L", "From the rules or the portal"), ("A", "Provisional, to be asked"), ("H", "Added by hand")]

    list_code = models.CharField(max_length=8)
    sort_order = models.PositiveSmallIntegerField()
    label = models.CharField(max_length=160, blank=True, default="")
    portal_code = models.CharField(max_length=30, blank=True, default="", help_text="What is stored, and sent to the portal where it is sent")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=1, choices=SOURCES, default="H")
    note = models.CharField(max_length=300, blank=True, default="", help_text="The law behind it, or what a CA has to confirm")

    class Meta:
        db_table = "gst_list_item"
        ordering = ["list_code", "sort_order"]
        constraints = [once_at_a_time("gst_list_item_once_at_a_time", "list_code", "portal_code"), in_order("gst_list_item_dates")]

    def __str__(self):
        return f"{self.list_code} {self.label}"


class GstFormRule(BaseModel):
    """Which form a type of taxpayer has, for which kind of period, and when it is due. For one form, type, scheme and
    month of the quarter the rule with the latest valid_from holds. This table decides that a form exists at all."""
    form = models.CharField(max_length=8, choices=FORMS + STATEMENTS + PAYMENTS)
    kind = models.CharField(max_length=10, choices=[(RETURN, "Return"), (STATEMENT, "Statement of the portal"), (PAYMENT, "Payment")], default=RETURN)
    tax_payer_type = models.CharField(max_length=14, choices=TAX_PAYER_TYPES)
    scheme = models.CharField(max_length=8, choices=SCHEMES, blank=True, default="", help_text="Blank: under any")
    period_type = models.CharField(max_length=8, choices=periods.TYPES)
    month_in_quarter = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Only in this month of a quarter; blank: in all")
    due_group = models.CharField(max_length=1, blank=True, default="", help_text="Only for states of this group; blank: for all")
    due_months_after = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Months after the last month of the period; blank: no due date")
    due_day = models.PositiveSmallIntegerField(null=True, blank=True)
    optional = models.BooleanField(default=False)
    needed_above = models.CharField(max_length=50, blank=True, default="", help_text="Parameter with the turnover above which it has to be filed")
    valid_from = models.DateField(help_text="First day of the first period")
    valid_to = models.DateField(null=True, blank=True)
    law_reference = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "gst_form_rule"
        ordering = ["tax_payer_type", "form", "valid_from"]
        constraints = [models.UniqueConstraint(fields=["form", "tax_payer_type", "scheme", "month_in_quarter", "due_group", "valid_from"], name="gst_form_rule_once", nulls_distinct=False),
                       in_order("gst_form_rule_dates")]

    def __str__(self):
        return f"{self.get_form_display()} of {self.tax_payer_type} {self.scheme} from {self.valid_from:%d-%m-%Y}"


class GstDueDate(BaseModel):
    """A due date the government moved for one period. It comes before the rule."""
    form = models.CharField(max_length=8, choices=FORMS + PAYMENTS)
    period_start = models.DateField()
    period_end = models.DateField()
    state_code = models.CharField(max_length=2, blank=True, default="", help_text="Blank: every state")
    due_date = models.DateField()
    notification = models.CharField(max_length=200)

    class Meta:
        db_table = "gst_due_date"
        ordering = ["-period_start", "form"]
        constraints = [models.UniqueConstraint(fields=["form", "period_start", "period_end", "state_code"], name="gst_due_date_once")]


class GstCellRule(BaseModel):
    """Cells of a form that the portal does not let anyone change, from a period on. Beginning of the cell's key."""
    form = models.CharField(max_length=8, choices=FORMS)
    cells = models.CharField(max_length=40, help_text='Beginning of the key, for example "3.1"')
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    reason = models.CharField(max_length=300)

    class Meta:
        db_table = "gst_cell_rule"
        ordering = ["form", "cells", "valid_from"]
        constraints = [models.UniqueConstraint(fields=["form", "cells", "valid_from"], name="gst_cell_rule_once")]


# ---------------------------------------------------------------- the annual forms, year by year

class GstFormYear(BaseModel):
    """What a form is in the years from .. to beyond its rows: who certifies it, and which documents go with it."""
    form = models.CharField(max_length=8, choices=FORMS)
    valid_from = models.DateField(help_text="First day of the first financial year")
    valid_to = models.DateField(null=True, blank=True)
    certification = models.CharField(max_length=300, blank=True, default="", help_text="Who certifies it, in words")
    signed_by = models.JSONField(default=list, blank=True, help_text="Particulars of the auditor who signs the file: [[name, label], ...]. Empty: there is no such party")
    filed_by = models.JSONField(default=list, blank=True, help_text="Particulars of the person who files it for the taxpayer")
    documents = models.JSONField(default=list, blank=True, help_text="Documents that go with it: [{code, label, files, mb}]")
    law_reference = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "gst_form_year"
        ordering = ["form", "valid_from"]
        constraints = [once_at_a_time("gst_form_year_once", "form"), in_order("gst_form_year_in_order")]


class GstFormSchedule(BaseModel):
    """One schedule of an annual form in the years from .. to. Whether it is optional changes by notification, year to year."""
    FORM, GRID, VIEW = "FORM", "GRID", "VIEW"
    form = models.CharField(max_length=8, choices=FORMS)
    key = models.CharField(max_length=10)
    label = models.CharField(max_length=200)
    ref = models.CharField(max_length=60, blank=True, default="", help_text="Number of its tables in the form")
    kind = models.CharField(max_length=4, choices=[(FORM, "Fixed rows"), (GRID, "Rows that are added"), (VIEW, "Only to look at")], default=FORM)
    position = models.PositiveSmallIntegerField()
    optional = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="", help_text="One to a line")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    law_reference = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "gst_form_schedule"
        ordering = ["form", "position"]
        constraints = [once_at_a_time("gst_form_schedule_once", "form", "key"), in_order("gst_form_schedule_in_order")]


class GstFormLine(BaseModel):
    """One row of an annual form in the years from .. to. Rows come and go: the turnover before GST exists for one year only.

    Rows are put together by what they mean (block, section). The number the form gives them is in ref, and on the screen:
    there they are out of order. An optional row that is not entered goes into another one (folds_into)."""
    SECTIONS = [("", "By itself"), ("PLUS", "Added"), ("MINUS", "Taken off"), ("TOTAL", "Worked out")]
    form = models.CharField(max_length=8, choices=FORMS)
    schedule = models.CharField(max_length=10)
    key = models.CharField(max_length=20, help_text="Beginning of the key of its figures")
    ref = models.CharField(max_length=12, blank=True, default="")
    label = models.CharField(max_length=300)
    block = models.CharField(max_length=120, blank=True, default="", help_text="Heading of the table it is in")
    section = models.CharField(max_length=5, choices=SECTIONS, blank=True, default="")
    columns = models.CharField(max_length=120, help_text="Names, with commas")
    position = models.PositiveSmallIntegerField()
    optional = models.BooleanField(default=False)
    folds_into = models.CharField(max_length=20, blank=True, default="", help_text="Where its amount goes when it is not entered by itself. Blank: it is left out")
    rate = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True, help_text="A row for one rate of tax")
    reverse_charge = models.BooleanField(default=False, help_text="With rate: the part under reverse charge")
    note = models.CharField(max_length=300, blank=True, default="")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    law_reference = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "gst_form_line"
        ordering = ["form", "position"]
        constraints = [once_at_a_time("gst_form_line_once", "form", "key"), in_order("gst_form_line_in_order")]

    @property
    def names(self) -> list[str]:
        return [n for n in self.columns.split(",") if n]


# ---------------------------------------------------------------- who files what

class GstFilingRule(BaseModel):
    """How a form is filed, from a day on: after which step nothing can be changed any more, in the portal's own words, and
    whether an upload replaces what the portal has saved or is added to it row by row."""
    form = models.CharField(max_length=8, choices=FORMS)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    no_return_at = models.CharField(max_length=8, choices=[(AT_FILING, "Filing"), (AT_SET_OFF, "Set-off of the liability, before filing"), (ALWAYS, "From the first upload: never amended or revised")])
    words = models.TextField(help_text="What the portal says at that step, one sentence to a line")
    upload_replaces = models.BooleanField(default=False, help_text="An upload replaces everything saved on the portal for the period; it is not added to it")
    law_reference = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "gst_filing_rule"
        ordering = ["form", "valid_from"]
        constraints = [once_at_a_time("gst_filing_rule_once", "form"), in_order("gst_filing_rule_in_order")]

    @classmethod
    def on(cls, form: str, day) -> GstFilingRule | None:
        return cls.objects.filter(form=form, valid_from__lte=day).filter(Q(valid_to=None) | Q(valid_to__gte=day)).first()

    @property
    def sentences(self) -> list[str]:
        return [s.strip() for s in self.words.splitlines() if s.strip()]


class GstRegistration(FirmScopedModel):
    """One GSTIN. A client has one for each state, and each files by itself."""
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="gst_registrations")
    gstin = models.CharField(max_length=15)
    state_code = models.CharField(max_length=2, editable=False)
    trade_name = models.CharField(max_length=200, blank=True, default="")
    valid_from = models.DateField(help_text="Registered from")
    valid_to = models.DateField(null=True, blank=True, help_text="Cancelled with effect after this day")
    einvoice_from = models.DateField(null=True, blank=True, help_text="Invoices are reported to the e-invoice system from this day on. Blank: they are not")
    status = models.CharField(max_length=10, choices=[("ACTIVE", "Active"), ("SUSPENDED", "Suspended"), ("CANCELLED", "Cancelled")], default="ACTIVE")

    class Meta:
        db_table = "gst_registration"
        ordering = ["gstin"]
        constraints = [models.UniqueConstraint(fields=["firm", "gstin"], name="gstin_once_per_firm"), in_order("gst_registration_dates"),
                       models.CheckConstraint(name="gst_state_is_in_the_gstin", condition=Q(gstin__startswith=F("state_code")))]

    def save(self, *args, **kwargs):
        self.state_code = self.gstin[:2]
        super().save(*args, **kwargs)

    def type_on(self, day) -> GstTypeSpan | None:
        return self._span_on(day, "type_spans")

    def scheme_on(self, day) -> GstFilingScheme | None:
        """What was chosen for that day. None: nothing was, and then the law makes it monthly."""
        return self._span_on(day, "schemes")

    def _span_on(self, day, spans: str):
        return next((s for s in once((spans, self.pk), lambda: list(getattr(self, spans).all())) if s.valid_from <= day and (s.valid_to is None or s.valid_to >= day)), None)

    def __str__(self):
        return self.gstin


class GstTypeSpan(BaseModel):
    """What the taxpayer is from a day to a day, as the portal's own registration page lists it."""
    registration = models.ForeignKey(GstRegistration, on_delete=models.CASCADE, related_name="type_spans")
    tax_payer_type = models.CharField(max_length=14, choices=TAX_PAYER_TYPES)
    composition_category = models.CharField(max_length=10, choices=COMPOSITION_CATEGORIES, blank=True, default="")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=6, choices=SOURCES, default="MANUAL")

    class Meta:
        db_table = "gst_registration_type"
        ordering = ["valid_from"]
        constraints = [once_at_a_time("gst_one_type_at_a_time", "registration"), in_order("gst_type_dates"),
                       models.CheckConstraint(name="gst_category_of_composition_only", condition=Q(tax_payer_type=COMPOSITION) | Q(composition_category=""))]


class GstFilingScheme(BaseModel):
    """How often returns are filed, from a day to a day. It may change every quarter."""
    registration = models.ForeignKey(GstRegistration, on_delete=models.CASCADE, related_name="schemes")
    scheme = models.CharField(max_length=8, choices=SCHEMES)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=6, choices=SOURCES, default="MANUAL")

    class Meta:
        db_table = "gst_filing_scheme"
        ordering = ["valid_from"]
        constraints = [once_at_a_time("gst_one_scheme_at_a_time", "registration"), in_order("gst_scheme_dates")]


class GstTurnover(BaseModel):
    """Turnover of a year as the portal has it. There is no way to type it in: it is read, or it is not known."""
    AGGREGATE, STATE = "AGGREGATE", "STATE"
    registration = models.ForeignKey(GstRegistration, on_delete=models.CASCADE, related_name="turnovers")
    financial_year = models.CharField(max_length=7)
    measure = models.CharField(max_length=10, choices=[(AGGREGATE, "Annual aggregate turnover, all states"), (STATE, "Turnover in the state")])
    amount = money()
    read_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "gst_turnover"
        constraints = [models.UniqueConstraint(fields=["registration", "financial_year", "measure"], name="gst_turnover_once")]


# ---------------------------------------------------------------- whom a client deals with, and in what

class GstItem(BaseModel):
    """Goods or a service the client supplies. HSN, unit and rate of a sale come from here, and so does the HSN summary."""
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="gst_items")
    description = models.CharField(max_length=200)
    is_service = models.BooleanField(default=False)
    hsn_code = models.CharField(max_length=8)
    uqc = models.CharField(max_length=3, blank=True, default="", help_text="Unit of measurement. Blank for a service")
    gst_rate = percent()
    cess_rate = percent()
    state_cess_rate = percent()
    cess_per_unit = models.DecimalField(max_digits=13, decimal_places=3, default=0, help_text="Rupees for each unit (Cess Non-Advol)")

    class Meta:
        db_table = "goods_service_master"
        ordering = ["description"]
        constraints = [models.UniqueConstraint(fields=["client", "description", "hsn_code", "gst_rate"], name="gst_item_once"),
                       models.CheckConstraint(name="gst_unit_of_goods_only", condition=Q(is_service=False) | Q(uqc=""))]

    def __str__(self):
        return self.description


class GstParty(BaseModel):
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="%(class)ss")
    name = models.CharField(max_length=200)
    gstin = models.CharField(max_length=15)
    city = models.CharField(max_length=80, blank=True, default="")
    state_code = models.CharField(max_length=2, editable=False)

    class Meta:
        abstract = True
        ordering = ["name"]

    def save(self, *args, **kwargs):
        self.state_code = self.gstin[:2]
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class GstCustomer(GstParty):
    """Whether a customer pays composition tax is not in the GSTIN, and GSTR-3B wants those sales apart (table 3.2)."""
    COMPOSITION, UIN = "COMP", "UIN"
    KINDS = [("", "Regular taxpayer"), (COMPOSITION, "Composition taxpayer"), (UIN, "UIN holder")]
    kind = models.CharField(max_length=4, choices=KINDS, blank=True, default="", help_text="A UIN says so itself")

    class Meta(GstParty.Meta):
        db_table = "customer_master"
        constraints = [models.UniqueConstraint(fields=["client", "gstin"], name="gst_customer_once")]


class GstSupplier(GstParty):
    class Meta(GstParty.Meta):
        db_table = "supplier_master"
        constraints = [models.UniqueConstraint(fields=["client", "gstin"], name="gst_supplier_once")]


# ---------------------------------------------------------------- what is filed

class _ForAPeriod(FirmScopedModel):
    period_type = models.CharField(max_length=8, choices=periods.TYPES)
    period_start = models.DateField()
    period_end = models.DateField()
    financial_year = models.CharField(max_length=7)
    due_date = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True

    @property
    def period(self) -> periods.Period:
        return periods.Period(self.period_start, self.period_end, self.period_type)


_open: ContextVar[frozenset] = ContextVar("gst_returns_held_open", default=frozenset())


class GstReturn(_ForAPeriod):
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="returns")
    form = models.CharField(max_length=8, choices=FORMS)
    filed_on = models.DateField(null=True, blank=True)
    arn = models.CharField(max_length=20, blank=True, default="", help_text="Acknowledgement number of the portal")
    schedules = models.JSONField(null=True, blank=True, help_text="Which tables of the form are shown. Blank: nobody chose yet")
    autofill = models.BooleanField(default=False, help_text="GSTR-3B: outward supplies come from GSTR-1")
    nil = models.BooleanField(default=False, help_text="CMP-08: a nil statement")
    pay_on = models.DateField(null=True, blank=True, help_text="Day the tax will be paid, for the interest")
    portal_read_at = models.DateTimeField(null=True, blank=True, help_text="When every row the portal has was last read from it")
    portal_note = models.TextField(blank=True, default="", help_text="What that reading showed")
    typed_first_at = models.DateTimeField(null=True, blank=True, help_text="E-invoicing: somebody chose to enter sales although the portal had not been read")
    state = models.CharField(max_length=20, choices=RETURN_STATES, blank=True, default=NOTHING, help_text="Where it stands on its way to the portal. Changed by lifecycle.py only, and set back by any change of its data")
    validated_at = models.DateTimeField(null=True, blank=True, help_text="When the checks that run here last passed, for the data as it is now")
    summary_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True, help_text="When a reviewer said it can be filed")
    ready_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    ready_note = models.CharField(max_length=300, blank=True, default="")
    set_off_at = models.DateTimeField(null=True, blank=True, help_text="When the liability was set off on the portal. From then on nothing in it can be changed")
    set_off_ref = models.CharField(max_length=40, blank=True, default="", help_text="Debit entry number of the set-off")
    completed_at = models.DateTimeField(null=True, blank=True)
    optional_items = models.BooleanField(default=False, help_text="Annual forms: the items that are optional in this year are entered too")
    hidden = models.BooleanField(default=False, help_text="GSTR-1A, IFF: the tick on the screen was taken away. What is in it stays")
    with_9c = models.BooleanField(null=True, blank=True, help_text="GSTR-9: whether GSTR-9C has to be furnished, as long as the turnover is not known. Blank: not said")
    frozen = models.JSONField(null=True, blank=True, help_text="Annual forms: every figure as it was filed. GSTR-3B: the sales it was checked with, and what it leaves to the next one. What was worked out from other returns stays what it was")

    audit_exclude = ("state", "validated_at", "summary_at", "frozen")  # every step is in the change log as an event of its own

    class Meta:
        db_table = "gst_return"
        ordering = ["period_end", "form"]
        constraints = [models.UniqueConstraint(fields=["registration", "form", "period_start", "period_end"], name="gst_return_once_per_period"),
                       models.CheckConstraint(name="gst_return_period", condition=Q(period_end__gt=F("period_start")))]

    def __str__(self):
        return f"{self.get_form_display()} {self.period.label}"

    def unanswered(self):
        return self.requests.filter(status__in=UNANSWERED, released_at=None)

    def shut(self) -> str:
        """GSTR-1A and GSTR-9C: why nothing can be entered in it. GSTR-1A closes with GSTR-3B; before GSTR-1 is filed it can be
        prepared, but not sent (early()). GSTR-9C is held against GSTR-9 as it was filed. For every other form, and while it is
        open: ''."""
        if self.form == "GSTR9C":
            first = GstReturn.objects.filter(registration=self.registration_id, form="GSTR9", period_start=self.period_start, period_end=self.period_end).first()
            if first is None or first.filed_on is None:
                return f"GSTR-9 {self.period.label} is not filed yet. The portal opens GSTR-9C only after it, and GSTR-9C is held against it as it was filed."
        if self.form != "GSTR1A":
            return ""
        summary = self._beside("GSTR3B")
        if summary is not None and summary.filed_on:
            return (f"{summary} was filed on {summary.filed_on:%d-%m-%Y}, and GSTR-1A can only be filed before it. Correct what was filed by an amendment in GSTR-1 of a later period. "
                    "If GSTR-1A was filed on the portal before that, take back here that GSTR-3B was filed, enter GSTR-1A, and record both.")
        return ""

    def early(self) -> str:
        """GSTR-1A: why it cannot be uploaded yet, although it can be prepared. It corrects what was filed, so there has to be a
        filed GSTR-1 of its period. For every other form: ''."""
        if self.form != "GSTR1A":
            return ""
        first = self._beside("GSTR1")
        return "" if first is not None and first.filed_on else f"GSTR-1 {self.period.label} is not filed yet. GSTR-1A is for what was filed: it can be prepared here, and uploaded after GSTR-1 is filed."

    def _beside(self, form: str) -> GstReturn | None:
        """The return of another form for the same period."""
        return GstReturn.objects.filter(registration=self.registration_id, form=form, period_start=self.period_start, period_end=self.period_end).first()

    def lock(self) -> dict | None:
        """Why nothing in it can be changed just now, and where to go about it. None: it can be changed."""
        return once(("lock", self.pk), self._lock) if self.pk else self._lock()

    def _lock(self) -> dict | None:
        if self.filed_on:
            if self.form in ("GSTR9", "GSTR9C"):
                more = "" if self.form == "GSTR9C" else " What is still to be paid is paid with DRC-03."
                return {"code": "filed", "reason": f"{self} was filed on {self.filed_on:%d-%m-%Y}. It is neither revised nor amended.{more}", "requests": []}
            where = {"GSTR1": "in GSTR-1A or in the return of a later period", "IFF": "in GSTR-1A of the quarter or in the return of a later period", "GSTR1A": "by an amendment in GSTR-1 of a later period"}.get(self.form, "in the return of a later period")
            return {"code": "filed", "reason": f"{self} was filed on {self.filed_on:%d-%m-%Y}. A GST return is not revised: correct it {where}.", "requests": []}
        if self.set_off_at:
            rule = GstFilingRule.on(self.form, self.period_end)
            said = f" {rule.sentences[0]}" if rule and rule.no_return_at == AT_SET_OFF and rule.sentences else ""
            return {"code": "set_off", "reason": f"The liability of {self} was set off on {timezone.localtime(self.set_off_at):%d-%m-%Y}.{said} It can only be filed now.", "requests": []}
        waiting = list(self.unanswered())
        if not waiting:
            why = self.shut()
            return {"code": "shut", "reason": why, "requests": []} if why else None
        by_hand = all(r.transport == BY_HAND for r in waiting)
        said = "; ".join(f"{r.what}, {r.standing.lower()}, since {timezone.localtime(r.submitted_at):%d-%m-%Y %H:%M}" for r in waiting)
        how = "Enter what the portal shows with 'Enter the portal's answer'." if by_hand else "Use 'Check now' to ask the portal."
        return {"code": "waiting", "requests": [r.id for r in waiting], "by_hand": by_hand,
                "reason": f"The portal has not answered yet ({said}). Its answer is about the figures as they are now, so they cannot be changed until it comes. {how}"}

    def take(self) -> GstReturn:
        """Takes the return for this transaction and refuses if it is locked. For a step on its way to the portal, which
        changes nothing in it (lifecycle.py); a change of its data calls hold_open()."""
        now = GstReturn.objects.select_for_update().get(pk=self.pk)
        lock = now.lock()
        if lock:
            raise BusinessRuleError(lock["reason"], code="locked", details={"lock": lock})
        return now

    def hold_open(self) -> GstReturn:
        """Takes the return for this transaction and refuses if it is locked. Everything that changes its data calls this.
        What was checked, summed up or reviewed was the data as it was: after a change the return has only data again."""
        if self.pk in _open.get():
            return self
        now = self.take()
        if now.state != DATA_ENTERED:
            was = dict(RETURN_STATES)[now.state]
            audit_event(now, "gst_state", "Data entered" if now.state == NOTHING else f"Its data was changed: what was done at '{was}' was for the return as it was then", field="state", old=was, new=dict(RETURN_STATES)[DATA_ENTERED])
            GstReturn.objects.filter(pk=self.pk).update(state=DATA_ENTERED, validated_at=None, summary_at=None, ready_at=None, ready_by=None, ready_note="")
            for one in (now, self):
                one.state, one.validated_at, one.summary_at, one.ready_at, one.ready_by, one.ready_note = DATA_ENTERED, None, None, None, None, ""
        if now.form == "GSTR3B" and now.frozen is not None:  # the sales it was checked with: from here on those of GSTR-1 again
            GstReturn.objects.filter(pk=self.pk).update(frozen=None)
            now.frozen = self.frozen = None
        self.sales_changed()
        return now

    def sales_changed(self):
        """GSTR-3B takes its sales from here. What was checked in it was checked with the sales as they were: it goes back to
        its data. One that is on its way or filed keeps the sales it went with (figures.keep_sales)."""
        if self.form not in ("GSTR1", "IFF", "GSTR1A"):
            return
        after = GstReturn.objects.filter(registration=self.registration_id, form="GSTR3B", period_start__lte=self.period_start, period_end__gte=self.period_end, filed_on=None, set_off_at=None).exclude(state__in=(NOTHING, DATA_ENTERED)).first()
        if after is not None and {"sales", "states"} & set(after.frozen or {}) and after.lock() is None:
            after.hold_open()

    @contextmanager
    def held(self):
        """For an import of many rows: hold_open() is asked once, and holds for the block. The row lock it took stays until the
        transaction ends, so nobody can file the return or send it meanwhile."""
        if not transaction.get_connection().in_atomic_block:
            raise RuntimeError("held() needs a transaction.")
        self.hold_open()
        token = _open.set(_open.get() | {self.pk})
        try:
            yield
        finally:
            _open.reset(token)


class GstPayment(_ForAPeriod):
    """Tax to be paid for a month that has no return (PMT-06 under QRMP)."""
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="payments")
    form = models.CharField(max_length=8, choices=PAYMENTS)
    amount = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True, help_text="Blank: not worked out yet")
    paid_on = models.DateField(null=True, blank=True)
    challan_no = models.CharField(max_length=30, blank=True, default="")
    method = models.CharField(max_length=5, blank=True, default="", choices=[("FIXED", "Fixed Sum Method"), ("SELF", "Self-assessment")])

    class Meta:
        db_table = "gst_payment"
        ordering = ["period_end"]
        constraints = [models.UniqueConstraint(fields=["registration", "form", "period_start", "period_end"], name="gst_payment_once_per_period")]


# ---------------------------------------------------------------- what is in a return

class PortalRow(BaseModel):
    """A row that also exists on the portal, or will. Each table says which columns identify it there (KEY) and which are
    only its values (VALUES): once the portal has the row, the key is locked. With another invoice number it would not be
    this invoice amended but another invoice, and the first would still be on the portal."""
    TABLE = ""
    KEY: tuple[str, ...] = ()
    VALUES: tuple[str, ...] = ()
    KEY_NAMES: dict[str, str] = {}
    LINKS: tuple[str, ...] = ()  # kept here only: the portal has no place for them, so to change one is no change of what was sent
    HAS_LINES = True  # a part for each rate of tax
    SENT = True  # False: kept here only, the portal works it out by itself
    OF_THE_PORTAL = ("portal_state", "portal_sent_at", "portal_reference", "portal_error", "portal_copy")
    audit_exclude = ("portal_copy",)

    ret = models.ForeignKey(GstReturn, on_delete=models.PROTECT, related_name="%(class)s_rows")
    portal_state = models.CharField(max_length=17, choices=PORTAL_STATES, default=NOT_SENT)
    portal_sent_at = models.DateTimeField(null=True, blank=True)
    portal_reference = models.CharField(max_length=60, blank=True, default="", help_text="What the portal returned")
    portal_error = models.TextField(blank=True, default="", help_text="Why the portal did not take it")
    portal_copy = models.JSONField(null=True, blank=True, help_text="The row as the portal has it, as far as is known")

    class Meta:
        abstract = True

    @classmethod
    def tables(cls) -> dict[str, type[PortalRow]]:
        return {m.TABLE: m for m in cls.__subclasses__() if m.TABLE}

    def all_lines(self) -> list:
        return list(self.lines.all()) if self.HAS_LINES else []

    @property
    def on_portal(self) -> bool:
        return self.portal_state != NOT_SENT

    @property
    def shade(self) -> str:
        return YELLOW if self.on_portal else WHITE

    @classmethod
    def names(cls) -> tuple[str, ...]:
        """Every column that is entered: what identifies the row, what an amendment is found by, its values, and what is only here."""
        return (*cls.KEY, *getattr(cls, "AMENDS_BY", ()), *cls.VALUES, *cls.LINKS)

    @classmethod
    def locked_names(cls) -> tuple[str, ...]:
        return (*cls.KEY, *getattr(cls, "AMENDS_BY", ()))

    def editable(self) -> list[str]:
        """The columns that can be typed in, going by the row alone (the return may be locked as a whole)."""
        if self.portal_state == DELETING:
            return []
        return [*(() if self.on_portal else self.locked_names()), *self.VALUES, *self.LINKS, *(["lines"] if self.HAS_LINES else [])]

    @property
    def key_text(self) -> str:
        return " / ".join(str(getattr(self, f)) for f in self.KEY)

    def copy(self) -> dict:
        """Its figures as plain text, to be held against another state of it."""
        return {"head": {f: _plain(getattr(self, f)) for f in self.VALUES}, "lines": [{f: _plain(getattr(x, f)) for f in x.CONTENT} for x in self.all_lines()]}

    def save(self, *args, by_portal=False, **kwargs):
        """by_portal: what the portal answered is being entered. Every other change goes through the rules here."""
        with transaction.atomic():
            self._for_undo()
            if not by_portal:
                self.ret.hold_open()
                self._keep_the_rules()
            super().save(*args, **kwargs)

    @classmethod
    def enter(cls, ret: GstReturn, rows: list[tuple[PortalRow, list[dict]]]):
        """Many new rows with their lines, for an import. Each has been through entries.examine(), which refuses what
        save_row() refuses; what is left of save() for a new row is asked here."""
        with transaction.atomic():
            ret.hold_open()
            for row, _ in rows:
                row.ret = ret
                row._keep_the_rules()
            cls.add_together([row for row, _ in rows])
            if cls.HAS_LINES:
                line = cls._meta.get_field("lines").related_model
                line.add_together([line(row=row, position=i, **x) for row, lines in rows for i, x in enumerate(lines, 1)])

    def _keep_the_rules(self):
        before = None if self._state.adding else type(self).objects.filter(pk=self.pk).values(*self.names(), *self.OF_THE_PORTAL).first()
        if before is None:
            for name in self.OF_THE_PORTAL:
                setattr(self, name, NOT_SENT if name == "portal_state" else type(self)._meta.get_field(name).get_default())
            return
        for name in self.OF_THE_PORTAL:  # only the portal changes these
            setattr(self, name, before[name])
        changed = [f for f in self.names() if getattr(self, f) != before[f]]
        if changed:
            self._changing(changed)

    def _changing(self, names):
        if self.portal_state == DELETING:
            raise BusinessRuleError("This row is to be deleted on the portal. It cannot be changed until the portal confirms it.", code="deleting")
        locked = [f for f in names if f in self.locked_names()]
        if locked and self.on_portal:
            raise BusinessRuleError(f"{', '.join(dict.fromkeys(self.KEY_NAMES.get(f, 'What it amends') for f in locked))}: the portal knows this row by it, so it cannot be changed. Delete the row and enter a new one.",
                                    code="key_locked", details={"columns": locked})
        if self.portal_state == SENT and set(names) - set(self.LINKS):
            if self.portal_copy is None:  # what it was when it was sent, before this change
                self.portal_copy = type(self).objects.get(pk=self.pk).copy()
            self.portal_state = EDITED

    def set_lines(self, lines: list[dict]):
        """Replaces the lines of the row (one for each rate). They are values, so on a row that was sent this is an edit."""
        with transaction.atomic():
            self.ret.hold_open()
            self._for_undo()
            for name, held in type(self).objects.filter(pk=self.pk).values(*self.OF_THE_PORTAL).get().items():
                setattr(self, name, held)
            model = self.lines.model
            new = [model(row=self, position=i, **line) for i, line in enumerate(lines, 1)]
            old = list(self.lines.all())
            if [x.content() for x in old] == [x.content() for x in new]:
                return
            self._changing(["lines"])
            for x in old:
                x.delete(with_row=True)
            for x in new:
                x.save(with_row=True)
            self.save(by_portal=True)  # nothing but the state, which was worked out just above

    def remove(self):
        """Takes away a row the portal does not have. One it has is only marked: it goes when the portal confirms. Whoever
        calls this has kept a record of the row first (kept.py): what is deleted here cannot be brought back."""
        with transaction.atomic():
            self.ret.hold_open()
            self.refresh_from_db()
            later = self.amended_by.select_related("ret").first() if isinstance(self, Amending) else None
            if later:
                raise BusinessRuleError(f"It is amended in {later.ret}. Delete that amendment first.", code="amended")
            if not self.on_portal:
                self._for_undo()
                self._kept_first()
                for x in self.all_lines():
                    x.delete(with_row=True)
                return super().delete()
            self.portal_state, self.portal_error = DELETING, ""
            self.save(by_portal=True)

    def _for_undo(self):
        """The row as it is, before it changes: what Undo in the table goes back to (undo.py)."""
        from . import undo
        undo.touching(self)

    def _kept_first(self):
        """Export before destroy: the row goes into a record that stays with the return (kept.py), in the same transaction."""
        from . import kept
        kept.before_destroying(self)

    def keep_after_all(self):
        """The deletion is not wanted any more. It is sent again to be safe: a change made before the deletion may not have been."""
        with transaction.atomic():
            self.ret.hold_open()
            self.refresh_from_db()
            if self.portal_state == DELETING:
                self.portal_state = EDITED
                self.save(by_portal=True)

    def delete(self, *args, by_portal=False, **kwargs):
        if not by_portal:
            return self.remove()
        self._kept_first()
        for x in self.all_lines():
            x.delete(with_row=True)
        return super().delete(*args, **kwargs)


def _plain(value):
    """A figure with as many places as it needs, so that 18 and 18.000 are the same text."""
    if isinstance(value, Decimal):
        text = f"{value:f}"
        return (text.rstrip("0").rstrip(".") if "." in text else text) or "0"
    return value if value is None or isinstance(value, (bool, int)) else str(value)


class EInvoiced(models.Model):
    """A document that can have a number of the e-invoice system. The portal enters it, and takes it off when the document is
    changed by an upload. So it is never typed here, only read from the portal."""
    irn = models.CharField(max_length=64, blank=True, default="", help_text="Invoice Reference Number, as the portal shows it")
    irn_date = models.DateField(null=True, blank=True)
    irn_was = models.CharField(max_length=64, blank=True, default="", help_text="The one it had until the portal took it off")
    OF_THE_PORTAL = (*PortalRow.OF_THE_PORTAL, "irn", "irn_date", "irn_was")

    class Meta:
        abstract = True


class RateLine(BaseModel):
    """The part of a row at one rate. Saved and deleted with its row only (PortalRow.set_lines)."""
    AMOUNTS = ("igst", "cgst", "sgst", "cess", "state_cess")
    CONTENT = ("item_id", "gst_rate", "cess_rate", "state_cess_rate", "cess_per_unit", "quantity", "taxable_value", *AMOUNTS)
    position = models.PositiveSmallIntegerField(default=1)
    item = models.ForeignKey(GstItem, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    gst_rate = percent()
    cess_rate = percent()
    state_cess_rate = percent()
    cess_per_unit = models.DecimalField(max_digits=13, decimal_places=3, default=0, help_text="Rupees for each unit (Cess Non-Advol)")
    quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    taxable_value = money()
    igst = money()
    cgst = money()
    sgst = money()
    cess = money()
    state_cess = money()

    class Meta:
        abstract = True
        ordering = ["position"]

    @property
    def rate(self) -> Rate:
        return Rate(self.gst_rate, self.cess_rate, self.state_cess_rate, self.cess_per_unit)

    def content(self) -> tuple:
        return tuple(getattr(self, f) for f in self.CONTENT)

    def save(self, *args, with_row=False, **kwargs):
        if not with_row:
            raise PermissionError("Lines are saved with their row: use set_lines().")
        super().save(*args, **kwargs)

    def delete(self, *args, with_row=False, **kwargs):
        if not with_row:
            raise PermissionError("Lines are deleted with their row: use set_lines().")
        return super().delete(*args, **kwargs)


class Amending(models.Model):
    """A row that can be an amendment of one filed in an earlier period. A filed row is never changed: the amendment is a
    record of its own in the return of today, it restates the whole of the original, and it knows which one it replaces.
    AMENDS_BY says what the portal finds the original by; it is locked like the key once the portal has the row."""
    AMENDS_BY: tuple[str, ...] = ("original_no", "original_date")
    amends = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="amended_by", help_text="The filed row it replaces, where that return is kept here")
    correction = models.CharField(max_length=24, blank=True, default="", help_text="Two rows with the same code are the two halves of one correction: taken out of one table, added to another")

    class Meta:
        abstract = True

    @property
    def is_amendment(self) -> bool:
        return any(getattr(self, name) not in ("", None) for name in self.AMENDS_BY)

    @property
    def schedule(self) -> str:
        """The schedule it is entered in. Each has its own tick in "Make Amendments to return of earlier tax periods"."""
        return self.TABLE


class Amendment(Amending):
    """Of a document: found by the number and date it was filed with."""
    original_no = models.CharField(max_length=16, blank=True, default="")
    original_date = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True


class PeriodAmendment(Amending):
    """Of a total: found by the period it was filed for and one thing more, a state or an operator."""
    ORIGINAL: tuple[str, str]  # (the column that names what was filed, the column of the filed row that has it)
    SAME: tuple[str, ...]  # what tells totals of one state apart; an amendment stays within it
    CALLED = ""  # the table in words, for a message
    original_from = models.DateField(null=True, blank=True, help_text="An amendment: the period it was filed for")
    original_to = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True


class GstInvoice(EInvoiced, Amendment, PortalRow):
    """A sale to a registered customer, invoice by invoice (B2B)."""
    TABLE = "B2B"
    KEY = ("doc_no", "counterparty_gstin", "doc_date")
    KEY_NAMES = {"doc_no": "Invoice No.", "counterparty_gstin": "Customer GSTIN", "doc_date": "Invoice Date"}
    VALUES = ("counterparty_name", "place_of_supply", "supply_type", "reverse_charge", "igst_same_state", "ecom_gstin", "invoice_value")

    doc_no = models.CharField(max_length=16)
    counterparty_gstin = models.CharField(max_length=15)
    doc_date = models.DateField()
    counterparty_name = models.CharField(max_length=200, blank=True, default="")
    place_of_supply = models.CharField(max_length=2)
    supply_type = Listed(max_length=6, default="R", of="DD-23")
    reverse_charge = models.BooleanField(default=False)
    igst_same_state = models.BooleanField(default=False, help_text="Declared: IGST applies although supplier and recipient are in the same state")
    ecom_gstin = models.CharField(max_length=15, blank=True, default="", help_text="GSTIN of the e-commerce operator it was sold through")
    invoice_value = money()

    @property
    def schedule(self) -> str:
        return "B2B" if self.supply_type == "R" else "SEZ"

    class Meta:
        db_table = "gst_invoice"
        ordering = ["doc_date", "doc_no"]
        constraints = [models.UniqueConstraint(fields=["ret", "doc_no", "counterparty_gstin", "doc_date"], name="gst_invoice_once_per_return")]
        indexes = [models.Index(fields=["doc_no"]), models.Index(fields=["doc_date"])]


class GstInvoiceLine(RateLine):
    row = models.ForeignKey(GstInvoice, on_delete=models.CASCADE, related_name="lines")

    class Meta(RateLine.Meta):
        db_table = "gst_invoice_line"


class GstConsumerSale(PeriodAmendment, PortalRow):
    """Sales to customers without a GSTIN, added up for a state and a period (B2C), after debit and credit notes. Those
    through an e-commerce operator are added up apart, for each operator. An amendment is found by the period and the state
    it was filed for, not by a number."""
    AMENDS_BY = ("original_from", "original_to", "original_state")
    ORIGINAL, SAME, CALLED = ("original_state", "place_of_supply"), ("ecom_gstin",), "B2C (others)"
    TABLE = "B2C"
    KEY = ("place_of_supply", "supply_from", "supply_to", "ecom_gstin")
    KEY_NAMES = {"place_of_supply": "State of supply", "supply_from": "Period", "supply_to": "Period", "ecom_gstin": "E-com GSTIN"}
    VALUES = ()

    place_of_supply = models.CharField(max_length=2)
    supply_from = models.DateField()
    supply_to = models.DateField()
    ecom_gstin = models.CharField(max_length=15, blank=True, default="")
    original_state = models.CharField(max_length=2, blank=True, default="", help_text="An amendment: the state of supply it was filed with")

    class Meta:
        db_table = "gst_consumer_sale"
        ordering = ["supply_from", "place_of_supply"]
        constraints = [models.UniqueConstraint(fields=["ret", "place_of_supply", "supply_from", "supply_to", "ecom_gstin", "original_from", "original_state"], name="gst_consumer_sale_once_per_return", nulls_distinct=False)]


class GstConsumerSaleLine(RateLine):
    row = models.ForeignKey(GstConsumerSale, on_delete=models.CASCADE, related_name="lines")

    class Meta(RateLine.Meta):
        db_table = "gst_consumer_sale_line"


class GstLargeSale(Amendment, PortalRow):
    """An inter-state sale to a consumer above the limit, invoice by invoice (B2CL)."""
    TABLE = "B2CL"
    KEY = ("doc_no", "doc_date")
    KEY_NAMES = {"doc_no": "Invoice No.", "doc_date": "Invoice Date"}
    VALUES = ("counterparty_name", "place_of_supply", "ecom_gstin", "invoice_value")

    doc_no = models.CharField(max_length=16)
    doc_date = models.DateField()
    counterparty_name = models.CharField(max_length=200, blank=True, default="")
    place_of_supply = models.CharField(max_length=2)
    ecom_gstin = models.CharField(max_length=15, blank=True, default="")
    invoice_value = money()

    class Meta:
        db_table = "gst_large_sale"
        ordering = ["doc_date", "doc_no"]
        constraints = [models.UniqueConstraint(fields=["ret", "doc_no", "doc_date"], name="gst_large_sale_once_per_return")]


class GstLargeSaleLine(RateLine):
    row = models.ForeignKey(GstLargeSale, on_delete=models.CASCADE, related_name="lines")

    class Meta(RateLine.Meta):
        db_table = "gst_large_sale_line"


class GstExport(EInvoiced, Amendment, PortalRow):
    """An export invoice."""
    TABLE = "EXP"
    KEY = ("doc_no", "doc_date")
    KEY_NAMES = {"doc_no": "Invoice No.", "doc_date": "Invoice Date"}
    VALUES = ("counterparty_name", "export_type", "port_code", "shipping_bill_no", "shipping_bill_date", "invoice_value")

    doc_no = models.CharField(max_length=16)
    doc_date = models.DateField()
    counterparty_name = models.CharField(max_length=200, blank=True, default="")
    export_type = Listed(max_length=5, default="WPAY", of="DD-25")
    port_code = models.CharField(max_length=6, blank=True, default="")
    shipping_bill_no = models.CharField(max_length=15, blank=True, default="")
    shipping_bill_date = models.DateField(null=True, blank=True)
    invoice_value = money()

    class Meta:
        db_table = "gst_export"
        ordering = ["doc_date", "doc_no"]
        constraints = [models.UniqueConstraint(fields=["ret", "doc_no", "doc_date"], name="gst_export_once_per_return")]


class GstExportLine(RateLine):
    row = models.ForeignKey(GstExport, on_delete=models.CASCADE, related_name="lines")

    class Meta(RateLine.Meta):
        db_table = "gst_export_line"




class AboutInvoice(models.Model):
    """A note and the invoice it is about, where that is known. The portal has not asked for it since notes were delinked from
    invoices, so it is kept here only (links.py)."""
    against_no = models.CharField(max_length=16, blank=True, default="", help_text="The invoice the note is about")
    against_date = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True


class GstNote(EInvoiced, Amendment, AboutInvoice, PortalRow):
    """A credit or debit note to a registered customer. Amounts are entered as they are on the note; the type says which way they count."""
    LINKS = ("against_no", "against_date")
    TABLE = "CDNR"
    KEY = ("doc_no", "counterparty_gstin", "doc_date")
    KEY_NAMES = {"doc_no": "Note No.", "counterparty_gstin": "Customer GSTIN", "doc_date": "Note Date"}
    VALUES = ("counterparty_name", "note_type", "place_of_supply", "supply_type", "reverse_charge", "igst_same_state", "invoice_value")

    doc_no = models.CharField(max_length=16)
    counterparty_gstin = models.CharField(max_length=15)
    doc_date = models.DateField()
    counterparty_name = models.CharField(max_length=200, blank=True, default="")
    note_type = Listed(max_length=1, default="C", of="DD-22")
    place_of_supply = models.CharField(max_length=2)
    supply_type = Listed(max_length=6, default="R", of="DD-23")
    reverse_charge = models.BooleanField(default=False)
    igst_same_state = models.BooleanField(default=False)
    invoice_value = money()

    class Meta:
        db_table = "gst_note"
        ordering = ["doc_date", "doc_no"]
        constraints = [models.UniqueConstraint(fields=["ret", "doc_no", "counterparty_gstin", "doc_date"], name="gst_note_once_per_return")]


class GstNoteLine(RateLine):
    row = models.ForeignKey(GstNote, on_delete=models.CASCADE, related_name="lines")

    class Meta(RateLine.Meta):
        db_table = "gst_note_line"


class GstNoteUnregistered(EInvoiced, Amendment, AboutInvoice, PortalRow):
    """A credit or debit note about a B2CL or an export invoice. Notes about other sales to consumers go into B2C (others)."""
    LINKS = ("against_no", "against_date")
    TABLE = "CDNUR"
    KEY = ("doc_no", "doc_date")
    KEY_NAMES = {"doc_no": "Note No.", "doc_date": "Note Date"}
    VALUES = ("counterparty_name", "note_type", "note_on", "place_of_supply", "invoice_value")

    doc_no = models.CharField(max_length=16)
    doc_date = models.DateField()
    counterparty_name = models.CharField(max_length=200, blank=True, default="")
    note_type = Listed(max_length=1, default="C", of="DD-22")
    note_on = Listed(max_length=6, default="B2CL", of="DD-26")
    place_of_supply = models.CharField(max_length=2)
    invoice_value = money()

    class Meta:
        db_table = "gst_note_unregistered"
        ordering = ["doc_date", "doc_no"]
        constraints = [models.UniqueConstraint(fields=["ret", "doc_no", "doc_date"], name="gst_note_unregistered_once_per_return")]


class GstNoteUnregisteredLine(RateLine):
    row = models.ForeignKey(GstNoteUnregistered, on_delete=models.CASCADE, related_name="lines")

    class Meta(RateLine.Meta):
        db_table = "gst_note_unregistered_line"


class GstAdvance(PeriodAmendment, PortalRow):
    """Advances received before an invoice, and advances of earlier periods adjusted against invoices of this one, for a state."""
    AMENDS_BY = ("original_from", "original_to", "original_state")
    ORIGINAL, SAME, CALLED = ("original_state", "place_of_supply"), ("advance_kind",), "Advances"
    TABLE = "ADV"
    KEY = ("advance_kind", "place_of_supply", "supply_from", "supply_to")
    KEY_NAMES = {"advance_kind": "Received or adjusted", "place_of_supply": "State of supply", "supply_from": "Period", "supply_to": "Period"}
    VALUES = ()

    advance_kind = models.CharField(max_length=8, choices=[("RECEIVED", "Advance received"), ("ADJUSTED", "Advance adjusted")])
    place_of_supply = models.CharField(max_length=2)
    supply_from = models.DateField()
    supply_to = models.DateField()
    original_state = models.CharField(max_length=2, blank=True, default="", help_text="An amendment: the state of supply it was filed with")

    class Meta:
        db_table = "gst_advance"
        ordering = ["supply_from", "place_of_supply"]
        constraints = [models.UniqueConstraint(fields=["ret", "advance_kind", "place_of_supply", "supply_from", "supply_to", "original_from", "original_state"], name="gst_advance_once_per_return", nulls_distinct=False)]


class GstAdvanceLine(RateLine):
    row = models.ForeignKey(GstAdvance, on_delete=models.CASCADE, related_name="lines")

    class Meta(RateLine.Meta):
        db_table = "gst_advance_line"


class GstOperatorSupply(PeriodAmendment, PortalRow):
    """What was sold through an e-commerce operator, added up for each operator, less what came back (table 14, which the
    supplier fills in). Where the operator collects TCS (section 52) the sales are in the other tables too, and this only
    says through whom they went. Where the operator pays the tax (section 9(5)) they are nowhere else."""
    TABLE = "ECO"
    TCS, PAYS = "TCS", "PAYS"
    AMENDS_BY = ("original_from", "original_to", "original_operator")
    ORIGINAL, SAME, CALLED = ("original_operator", "operator_gstin"), ("operator_kind",), "Supplies through E-commerce operator"
    KEY = ("operator_kind", "operator_gstin")
    KEY_NAMES = {"operator_kind": "What the operator does", "operator_gstin": "GSTIN of the operator"}
    VALUES = ("taxable_value", "igst", "cgst", "sgst", "cess")
    HAS_LINES = False

    operator_kind = Listed(max_length=4, of="DD-27")
    operator_gstin = models.CharField(max_length=15)
    taxable_value = money()
    igst = money()
    cgst = money()
    sgst = money()
    cess = money()
    original_operator = models.CharField(max_length=15, blank=True, default="", help_text="An amendment: the GSTIN of the operator it was filed with")

    class Meta:
        db_table = "gst_operator_supply"
        ordering = ["operator_kind", "operator_gstin"]
        constraints = [models.UniqueConstraint(fields=["ret", "operator_kind", "operator_gstin", "original_from", "original_operator"], name="gst_operator_supply_once_per_return", nulls_distinct=False)]


class GstExemptSupply(PortalRow):
    """One of the four rows of the table of exempt, nil-rated and non-GST supplies. The three are different things in law."""
    TABLE = "NIL"
    KEY = ("supply_kind",)
    KEY_NAMES = {"supply_kind": "Kind of supply"}
    VALUES = ("nil_rated", "non_gst", "exempted")
    HAS_LINES = False
    KINDS = [("INTRB2B", "To registered persons, Inter-State"), ("INTRAB2B", "To registered persons, Within State"),
             ("INTRB2C", "To unregistered persons, Inter-State"), ("INTRAB2C", "To unregistered persons, Within State")]

    supply_kind = models.CharField(max_length=8, choices=KINDS)
    nil_rated = money()
    non_gst = money()
    exempted = money()

    class Meta:
        db_table = "gst_exempt_supply"
        constraints = [models.UniqueConstraint(fields=["ret", "supply_kind"], name="gst_exempt_supply_once_per_return")]


class GstHsn(PortalRow):
    """A line of the HSN summary that no invoice with goods or services stands behind: sales entered added up, or without an item."""
    TABLE = "HSN"
    KEY = ("supplied_to", "hsn_code", "uqc", "gst_rate")
    KEY_NAMES = {"supplied_to": "Supplies to", "hsn_code": "HSN", "uqc": "Unit of measurement", "gst_rate": "Tax Rate"}
    VALUES = ("description", "is_service", "quantity", "taxable_value", "igst", "cgst", "sgst", "cess")
    HAS_LINES = False

    supplied_to = models.CharField(max_length=3, blank=True, default="", choices=[("B2B", "Registered (B2B)"), ("B2C", "Consumers and exports (B2C)"), ("INW", "Inward supplies")])
    hsn_code = models.CharField(max_length=8)
    uqc = models.CharField(max_length=3, blank=True, default="")
    gst_rate = percent()
    description = models.CharField(max_length=200, blank=True, default="")
    is_service = models.BooleanField(default=False)
    quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    taxable_value = money()
    igst = money()
    cgst = money()
    sgst = money()
    cess = money()

    class Meta:
        db_table = "gst_hsn"
        ordering = ["supplied_to", "hsn_code", "gst_rate"]
        constraints = [models.UniqueConstraint(fields=["ret", "supplied_to", "hsn_code", "uqc", "gst_rate"], name="gst_hsn_once_per_return")]


class GstDocument(PortalRow):
    """A series of documents issued in the period."""
    TABLE = "DOC"
    KEY = ("nature", "from_no")
    KEY_NAMES = {"nature": "Particulars", "from_no": "Sl. No. From"}
    VALUES = ("to_no", "total", "cancelled")
    HAS_LINES = False
    INVOICES, DEBIT_NOTES, CREDIT_NOTES = "1", "4", "5"

    nature = Listed(max_length=2, of="DD-21 DD-21C")
    from_no = models.CharField(max_length=16)
    to_no = models.CharField(max_length=16)
    total = models.PositiveIntegerField(default=0)
    cancelled = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "gst_document"
        ordering = ["from_no"]
        constraints = [models.UniqueConstraint(fields=["ret", "nature", "from_no"], name="gst_document_once_per_return"),
                       models.CheckConstraint(name="gst_document_cancelled", condition=Q(cancelled__lte=F("total")))]


class GstInward(PortalRow):
    """What a composition taxpayer bought in the year (GSTR-4), added up for a supplier, a state and a rate."""
    TABLE = "INW"
    KEY = ("inward_kind", "counterparty_gstin", "counterparty_name", "counterparty_pan", "supplier_state", "place_of_supply")
    KEY_NAMES = {"inward_kind": "Reverse Charge", "counterparty_gstin": "GSTIN", "counterparty_name": "Supplier Name", "counterparty_pan": "PAN", "supplier_state": "State of the supplier", "place_of_supply": "State of supply"}
    VALUES = ()
    KINDS = [("B2B", "From registered suppliers"), ("B2BR", "From registered suppliers, with reverse charge"), ("URD", "From unregistered suppliers, with reverse charge"), ("URDN", "From unregistered suppliers"),
             ("IMPS", "Import of Services")]

    inward_kind = models.CharField(max_length=4, choices=KINDS)
    counterparty_gstin = models.CharField(max_length=15, blank=True, default="")
    counterparty_name = models.CharField(max_length=200, blank=True, default="")
    counterparty_pan = models.CharField(max_length=10, blank=True, default="")  # of a supplier without a GSTIN
    supplier_state = models.CharField(max_length=2)
    place_of_supply = models.CharField(max_length=2)

    class Meta:
        db_table = "gst_inward"
        ordering = ["counterparty_name", "counterparty_gstin"]
        constraints = [models.UniqueConstraint(fields=["ret", "inward_kind", "counterparty_gstin", "counterparty_name", "counterparty_pan", "supplier_state", "place_of_supply"], name="gst_inward_once_per_return")]


class GstInwardLine(RateLine):
    row = models.ForeignKey(GstInward, on_delete=models.CASCADE, related_name="lines")

    class Meta(RateLine.Meta):
        db_table = "gst_inward_line"


class GstInterState(PortalRow):
    """Inter-state supplies of GSTR-3B by state. Kept here only: the portal takes them from GSTR-1."""
    TABLE = "IST"
    KEY = ("customer_kind", "place_of_supply")
    KEY_NAMES = {"customer_kind": "Supplied to", "place_of_supply": "State of supply"}
    VALUES = ("taxable_value", "igst")
    HAS_LINES = False
    SENT = False

    customer_kind = models.CharField(max_length=4, default="URD", choices=[("URD", "Unregistered persons"), ("COMP", "Composition taxable persons"), ("UIN", "UIN holders")])
    place_of_supply = models.CharField(max_length=2)
    taxable_value = money()
    igst = money()

    class Meta:
        db_table = "gst_inter_state"
        ordering = ["customer_kind", "place_of_supply"]
        constraints = [models.UniqueConstraint(fields=["ret", "customer_kind", "place_of_supply"], name="gst_inter_state_once_per_return")]


class GstFigure(BaseModel):
    """A figure that is typed into a form with fixed rows (GSTR-3B, CMP-08, GSTR-4, PMT-06). What is not here is blank, or
    worked out. Where the portal has sent a figure for the same place, that one is shown (GstCell)."""
    ret = models.ForeignKey(GstReturn, null=True, blank=True, on_delete=models.CASCADE, related_name="figures")
    payment = models.ForeignKey(GstPayment, null=True, blank=True, on_delete=models.CASCADE, related_name="figures")
    key = models.CharField(max_length=40, help_text='Place in the form, for example "4(A)(5).igst"')
    value = money()
    reason = models.CharField(max_length=300, blank=True, default="", help_text="Why a figure that is worked out was changed")

    class Meta:
        db_table = "gst_figure"
        ordering = ["key"]
        constraints = [models.UniqueConstraint(fields=["ret", "key"], condition=Q(payment=None), name="gst_figure_once_per_return"),
                       models.UniqueConstraint(fields=["payment", "key"], condition=Q(ret=None), name="gst_figure_once_per_payment"),
                       models.CheckConstraint(name="gst_figure_of_one_form", condition=Q(ret__isnull=False, payment=None) | Q(ret=None, payment__isnull=False))]

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.ret_id:
                self.ret.hold_open()
            super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            if self.ret_id:
                self.ret.hold_open()
            return super().delete(*args, **kwargs)


class GstCell(BaseModel):
    """A figure the portal worked out and sent down. It is read-only. A person can turn it into an input, on purpose and one
    by one; typing over it is refused. The portal's figure stays beside the one entered."""
    ret = models.ForeignKey(GstReturn, on_delete=models.CASCADE, related_name="cells")
    key = models.CharField(max_length=40, help_text='Place in the form, for example "3.1(a).igst"')
    portal_value = money()
    pulled_at = models.DateTimeField()
    converted_at = models.DateTimeField(null=True, blank=True)
    converted_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    entered_value = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    reason = models.CharField(max_length=300, blank=True, default="", help_text="Why another figure than the portal's is right here")

    class Meta:
        db_table = "gst_cell"
        ordering = ["key"]
        constraints = [models.UniqueConstraint(fields=["ret", "key"], name="gst_cell_once"),
                       models.CheckConstraint(name="gst_cell_typed_only_if_converted", condition=Q(entered_value=None) | Q(converted_at__isnull=False))]

    @property
    def value(self):
        return self.portal_value if self.entered_value is None else self.entered_value

    @property
    def converted(self) -> bool:
        return self.converted_at is not None

    @property
    def shade(self) -> str:
        return WHITE if self.converted else PINK


# ---------------------------------------------------------------- for the year

class _OfReturn(BaseModel):
    """Something that belongs to a return: it can be changed as long as the return can."""
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        with transaction.atomic():
            self.ret.hold_open()
            super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        with transaction.atomic():
            self.ret.hold_open()
            return super().delete(*args, **kwargs)


class GstText(_OfReturn):
    """Something that is said in words in a form: the reasons for a difference that is declared, not forced to zero."""
    ret = models.ForeignKey(GstReturn, on_delete=models.CASCADE, related_name="texts")
    key = models.CharField(max_length=20)
    text = models.TextField()

    class Meta:
        db_table = "gst_text"
        ordering = ["key"]
        constraints = [models.UniqueConstraint(fields=["ret", "key"], name="gst_text_once")]


class GstYearDecision(_OfReturn):
    """What was decided about one document of this financial year that was found in a return of the next one: whether it goes
    into tables 10 and 11 of GSTR-9. seen: the figures it had then. If they are others now, it has to be looked at again."""
    ret = models.ForeignKey(GstReturn, on_delete=models.CASCADE, related_name="year_decisions")
    source = models.CharField(max_length=30, help_text="Table and number of the row, for example B2B:412")
    name = models.CharField(max_length=200, blank=True, default="")
    counts = models.BooleanField()
    seen = models.JSONField(default=dict)

    class Meta:
        db_table = "gst_year_decision"
        ordering = ["source"]
        constraints = [models.UniqueConstraint(fields=["ret", "source"], name="gst_year_decision_once")]


class GstYearAdjustment(_OfReturn):
    """'Adjustments required but not included above': a transaction of the year that is in no return, or was in one with a wrong
    figure. It has a date, so that one of the preceding year cannot get in."""
    ret = models.ForeignKey(GstReturn, on_delete=models.CASCADE, related_name="year_adjustments")
    line = models.CharField(max_length=20, help_text="The row of the form it belongs to, for example 4B")
    doc_date = models.DateField()
    doc_no = models.CharField(max_length=30, blank=True, default="")
    reason = models.CharField(max_length=300)
    taxable_value = money()
    igst = money()
    cgst = money()
    sgst = money()
    cess = money()

    class Meta:
        db_table = "gst_year_adjustment"
        ordering = ["line", "doc_date", "id"]


class GstSignatory(_OfReturn):
    """Who signs the file of GSTR-9C, and who files it. Until FY 2019-20 these were two people with two certificates: the
    auditor and the taxpayer. Which of them there is, is said by GstFormYear. Of a certificate only what is public is kept."""
    SIGNED_BY, FILED_BY = "SIGNED_BY", "FILED_BY"
    ret = models.ForeignKey(GstReturn, on_delete=models.CASCADE, related_name="signatories")
    role = models.CharField(max_length=9, choices=[(SIGNED_BY, "Signed by the auditor"), (FILED_BY, "Filed by the taxpayer")])
    details = models.JSONField(default=dict, blank=True, help_text="Particulars, by the names GstFormYear has for the year")
    cert_name = models.CharField(max_length=200, blank=True, default="", help_text="Whose certificate it is")
    cert_issuer = models.CharField(max_length=200, blank=True, default="")
    cert_serial = models.CharField(max_length=80, blank=True, default="")
    cert_from = models.DateField(null=True, blank=True)
    cert_to = models.DateField(null=True, blank=True)
    cert_pan_hash = models.CharField(max_length=64, blank=True, default="", help_text="The PAN in the certificate, as the certificate has it: not readable, only comparable")

    class Meta:
        db_table = "gst_signatory"
        ordering = ["-role"]
        constraints = [models.UniqueConstraint(fields=["ret", "role"], name="gst_signatory_once")]


class GstSupportingFile(_OfReturn):
    """A document that goes with GSTR-9C: the balance sheet, the profit and loss statement."""
    audit_exclude = ("raw",)
    ret = models.ForeignKey(GstReturn, on_delete=models.CASCADE, related_name="supporting")
    code = models.CharField(max_length=10)
    name = models.CharField(max_length=120)
    content_type = models.CharField(max_length=40)
    size = models.PositiveIntegerField()
    raw = models.BinaryField()

    class Meta:
        db_table = "gst_supporting_file"
        ordering = ["code", "id"]


# ---------------------------------------------------------------- what was bought

class GstInwardDocument(BaseModel):
    """An invoice or note of a supplier, from one of the places that know of it: the client's own books, or the statements the
    portal makes from what suppliers filed. The three are kept beside each other, never merged; what was decided about them is in
    GstReconRow."""
    BOOKS, S2A, S2B = "BOOKS", "GSTR2A", "GSTR2B"
    SOURCES = [(BOOKS, "Purchases in the books"), (S2A, "GSTR-2A"), (S2B, "GSTR-2B")]
    KINDS = [("INV", "Invoice"), ("CN", "Credit note"), ("DN", "Debit note"), ("ISD", "Credit from an input service distributor"), ("BOE", "Bill of entry"), ("TDS", "Tax deducted or collected")]
    KEY = ("doc_kind", "supplier_gstin", "doc_no", "doc_date", "amended")
    VALUES = ("supplier_name", "place_of_supply", "supply_type", "reverse_charge", "invoice_value", "itc_available", "itc_reason", "supplier_filed_on", "irn", "original_no", "original_date")

    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="inward_documents")
    source = models.CharField(max_length=6, choices=SOURCES)
    period_type = models.CharField(max_length=8, choices=periods.TYPES)
    period_start = models.DateField()
    period_end = models.DateField()
    doc_kind = models.CharField(max_length=3, choices=KINDS, default="INV")
    supplier_gstin = models.CharField(max_length=15, blank=True, default="", help_text="Blank for an import of goods")
    supplier_name = models.CharField(max_length=200, blank=True, default="")
    doc_no = models.CharField(max_length=30)
    doc_date = models.DateField()
    amended = models.BooleanField(default=False, help_text="Corrects a document of an earlier period")
    original_no = models.CharField(max_length=30, blank=True, default="")
    original_date = models.DateField(null=True, blank=True)
    place_of_supply = models.CharField(max_length=2, blank=True, default="")
    reverse_charge = models.BooleanField(default=False)
    invoice_value = money()
    itc_available = models.CharField(max_length=1, blank=True, default="", choices=[("Y", "Yes"), ("N", "No"), ("T", "Temporary")], help_text="GSTR-2B says whether the credit can be taken")
    itc_reason = models.CharField(max_length=200, blank=True, default="")
    supplier_filed_on = models.DateField(null=True, blank=True)
    irn = models.CharField(max_length=64, blank=True, default="")
    supply_type = Listed(max_length=6, default="R", of="DD-23")
    availability = Listed(max_length=7, of="DD-18", blank=True, default="", help_text="Answered with the purchase, before there was a row to match. It goes over into that row")
    remarks = models.CharField(max_length=300, blank=True, default="", help_text="Written with the purchase, in the same way")

    class Meta:
        db_table = "gst_inward_document"
        ordering = ["supplier_name", "supplier_gstin", "doc_date", "doc_no", "id"]
        constraints = [models.UniqueConstraint(fields=["registration", "source", "period_start", "period_end", "doc_kind", "supplier_gstin", "doc_no", "doc_date", "amended"], name="gst_inward_document_once")]

    @property
    def period(self) -> periods.Period:
        return periods.Period(self.period_start, self.period_end, self.period_type)


class GstInwardDocumentLine(models.Model):
    """The part of it at one rate. Written with its document only."""
    AMOUNTS = ("taxable_value", "igst", "cgst", "sgst", "cess")
    document = models.ForeignKey(GstInwardDocument, on_delete=models.CASCADE, related_name="lines")
    gst_rate = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True, help_text="Blank: the statement gives only the sum of the document")
    taxable_value = money()
    igst = money()
    cgst = money()
    sgst = money()
    cess = money()

    class Meta:
        db_table = "gst_inward_document_line"
        ordering = ["id"]


# ---------------------------------------------------------------- GSTR-2B against the books

TWOB, BOOKS = "TWOB", "BOOKS"
MATCHED, PARTLY, TWOB_ONLY, BOOKS_ONLY = "MATCHED", "PARTIALLY_MATCHED", "TWOB_ONLY", "BOOKS_ONLY"
RECON_STATES = [(MATCHED, "Matched"), (PARTLY, "Partially Matched"), (TWOB_ONLY, "2B only (Not in Books)"), (BOOKS_ONLY, "Books only (Not in 2B)")]
TAX, DETAILS = "TAX", "INVOICE_DETAILS"
MISMATCHES = [(TAX, "The amounts differ"), (DETAILS, "Something that identifies the invoice differs")]
YES, NO, PENDING = "YES", "NO", "PENDING"


class GstReconciliation(FirmScopedModel):
    """GSTR-2B of one period held against the purchases in the books. What counts of it goes into GSTR-3B of the same period."""
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="reconciliations")
    period_type = models.CharField(max_length=8, choices=periods.TYPES)
    period_start = models.DateField()
    period_end = models.DateField()
    tolerance = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True, help_text="The difference that was ignored when it was last matched")
    worked_at = models.DateTimeField(null=True, blank=True, help_text="When the two lists were last matched")
    completed_at = models.DateTimeField(null=True, blank=True, help_text="Since then the result is in GSTR-3B")
    completed_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "gst_reconciliation"
        ordering = ["period_end"]
        constraints = [models.UniqueConstraint(fields=["registration", "period_start", "period_end"], name="gst_reconciliation_once_per_period")]

    @property
    def period(self) -> periods.Period:
        return periods.Period(self.period_start, self.period_end, self.period_type)


class GstReconRow(models.Model):
    """One document of GSTR-2B or of the books within a reconciliation, with what was decided about its credit. The figures are a
    copy: a return that was filed keeps what it was filed with. Written by reconcile.py only, which also keeps the log."""
    ORIGINS = [(TWOB, "GSTR-2B"), (BOOKS, "Books")]
    KEY = ("doc_kind", "supplier_gstin", "doc_no", "doc_date", "amended")
    FACTS = ("supplier_name", "place_of_supply", "supply_type", "reverse_charge", "invoice_value", "itc_available", "itc_reason", "original_no", "original_date")
    AMOUNTS = ("taxable_value", "igst", "cgst", "sgst", "cess")

    recon = models.ForeignKey(GstReconciliation, on_delete=models.CASCADE, related_name="rows")
    origin = models.CharField(max_length=5, choices=ORIGINS)
    document = models.ForeignKey(GstInwardDocument, null=True, blank=True, on_delete=models.SET_NULL, related_name="recon_rows")
    # what identifies the document. It is found by this again when GSTR-2B is fetched anew
    doc_kind = models.CharField(max_length=3, choices=GstInwardDocument.KINDS, default="INV")
    supplier_gstin = models.CharField(max_length=15, blank=True, default="")
    doc_no = models.CharField(max_length=30)
    doc_date = models.DateField()
    amended = models.BooleanField(default=False)
    # what else it says
    supplier_name = models.CharField(max_length=200, blank=True, default="")
    place_of_supply = models.CharField(max_length=2, blank=True, default="")
    supply_type = Listed(max_length=6, default="R", of="DD-23")
    reverse_charge = models.BooleanField(default=False)
    invoice_value = money()
    itc_available = models.CharField(max_length=1, blank=True, default="", help_text="What GSTR-2B says about the credit: Y, N or T")
    itc_reason = models.CharField(max_length=200, blank=True, default="")
    original_no = models.CharField(max_length=30, blank=True, default="")
    original_date = models.DateField(null=True, blank=True)
    taxable_value = money()
    igst = money()
    cgst = money()
    sgst = money()
    cess = money()
    # what matching found
    status = models.CharField(max_length=17, choices=RECON_STATES)
    mismatch_reason = models.CharField(max_length=15, choices=MISMATCHES, blank=True, default="")
    differs = models.JSONField(default=list, blank=True, help_text="Names of the columns that broke the match")
    partner = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    apart = models.JSONField(default=list, blank=True, help_text="Books row: keys of 2B rows somebody said are other invoices")
    # what was decided
    availability = Listed(max_length=7, of="DD-18", blank=True, default="", help_text="ITC Availability. Blank: a books row counts, a 2B row does not")
    claim_igst = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True, help_text="Only this much of it. Blank: all")
    claim_cgst = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    claim_sgst = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    claim_cess = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    remarks = models.CharField(max_length=300, blank=True, default="", help_text="A note of the preparer. It stays with the document, as the answer does")
    # a pending row that came over from an earlier period
    pending_from = models.DateField(null=True, blank=True, help_text="Last day of the period in which it was first left pending")
    pending_from_type = models.CharField(max_length=8, blank=True, default="", choices=periods.TYPES)
    brought_from = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="carried_to")
    # what was answered in the Invoice Management System before GSTR-2B was made (ims.tell_recon)
    upstream_action = models.CharField(max_length=8, blank=True, default="", choices=[("ACCEPT", "Accepted"), ("REJECT", "Rejected"), ("PENDING", "Kept pending")])
    upstream_action_on = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "gst_recon_row"
        ordering = ["supplier_name", "supplier_gstin", "doc_date", "doc_no", "id"]
        constraints = [models.UniqueConstraint(fields=["recon", "origin", "doc_kind", "supplier_gstin", "doc_no", "doc_date", "amended"], name="gst_recon_row_once")]


# ---------------------------------------------------------------- the Invoice Management System of the portal

class GstImsDocument(BaseModel):
    """A document as the Invoice Management System of the portal (IMS) has it, with what was answered about it. IN: declared by a
    supplier, answered by the client before GSTR-2B is made. OUT: the client's own, with the answer of the customer.
    One row for each period it waits in. Written by ims.py and its import only, which also keep the log."""
    IN, OUT = "IN", "OUT"
    SIDES = [(IN, "Received from suppliers"), (OUT, "Issued to customers")]
    INV, CN, DN, ECO, BOE = "INV", "CN", "DN", "ECO", "BOE"
    KINDS = [(INV, "Invoice"), (DN, "Debit note"), (CN, "Credit note"), (ECO, "E-commerce document"), (BOE, "Bill of entry")]
    ACCEPT, REJECT, PENDING = "ACCEPT", "REJECT", "PENDING"
    ACTIONS = [(ACCEPT, "Accept"), (REJECT, "Reject"), (PENDING, "Pending")]
    KEY = ("doc_kind", "party_gstin", "doc_no", "doc_date", "amended", "source_form", "declared_in")
    AMOUNTS = ("taxable_value", "igst", "cgst", "sgst", "cess")
    FACTS = ("party_name", "original_no", "original_date", "place_of_supply", "invoice_value", *AMOUNTS)
    REDUCE = ("reduce_igst", "reduce_cgst", "reduce_sgst", "reduce_cess")

    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="ims_documents")
    side = models.CharField(max_length=3, choices=SIDES, default=IN)
    period_type = models.CharField(max_length=8, choices=periods.TYPES)
    period_start = models.DateField(help_text="IN: the period of the GSTR-2B it waits for. OUT: the period it was declared in")
    period_end = models.DateField()
    doc_kind = models.CharField(max_length=3, choices=KINDS, default=INV)
    party_gstin = models.CharField(max_length=15, blank=True, default="", help_text="Supplier or customer. Blank for an import of goods")
    party_name = models.CharField(max_length=200, blank=True, default="", help_text="IMS has only the GSTIN: the name is from the client's own list")
    doc_no = models.CharField(max_length=30)
    doc_date = models.DateField()
    amended = models.BooleanField(default=False)
    original_no = models.CharField(max_length=30, blank=True, default="")
    original_date = models.DateField(null=True, blank=True)
    place_of_supply = models.CharField(max_length=2, blank=True, default="")
    invoice_value = money()
    taxable_value = money()
    igst = money()
    cgst = money()
    sgst = money()
    cess = money()
    source_form = models.CharField(max_length=10, blank=True, default="", help_text="The return the supplier declared it in")
    declared_in = models.CharField(max_length=6, blank=True, default="", help_text="Period of that return, as the portal writes it: 102025")
    supplier_filed = models.BooleanField(null=True, blank=True, help_text="Whether that return is filed. Blank: not known")
    # what the portal does not let the client do with it
    pending_blocked = models.BooleanField(default=False)
    reduction_blocked = models.BooleanField(default=False)
    # the answer
    action = models.CharField(max_length=7, choices=ACTIONS, blank=True, default="", help_text="Blank: no action. It counts as accepted when GSTR-2B is made")
    acted_at = models.DateTimeField(null=True, blank=True, help_text="When the action was taken last. Blank: it came with the file, which has no date")
    acted_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    remarks = models.CharField(max_length=250, blank=True, default="")
    # a credit note that is accepted: the input credit that is given back for it. Blank: it was not asked for
    reduce_igst = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    reduce_cgst = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    reduce_sgst = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    reduce_cess = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    on_portal = models.JSONField(default=dict, blank=True, help_text="The answer as the portal has it: {action, remarks, reduce}")
    portal = models.JSONField(default=dict, blank=True, help_text="What only the portal needs again: section, type of invoice, its own check sum")
    # left pending in the period before
    pending_from = models.DateField(null=True, blank=True, help_text="Last day of the period in which it was first left pending")
    pending_from_type = models.CharField(max_length=8, blank=True, default="", choices=periods.TYPES)
    pending_times = models.PositiveSmallIntegerField(default=0, help_text="In how many periods before this one it was left pending")
    brought_from = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="carried_to")
    # OUT: a credit note the customer rejected goes back into the client's tax
    zero_rated = models.BooleanField(default=False)
    reverse_charge = models.BooleanField(default=False)
    added_back_on = models.DateField(null=True, blank=True, help_text="A day of the period whose GSTR-3B has it")

    class Meta:
        db_table = "gst_ims_document"
        ordering = ["party_name", "party_gstin", "doc_date", "doc_no", "id"]
        constraints = [models.UniqueConstraint(fields=["registration", "side", "period_start", "period_end", "doc_kind", "party_gstin", "doc_no", "doc_date", "amended", "source_form", "declared_in"], name="gst_ims_document_once")]

    def __str__(self):
        return f"{self.doc_no} of {self.party_name or self.party_gstin or 'an import'}"

    @property
    def period(self) -> periods.Period:
        return periods.Period(self.period_start, self.period_end, self.period_type)


# ---------------------------------------------------------------- how it travels

class GstTransport(BaseModel):
    code = models.CharField(max_length=16, choices=TRANSPORTS, unique=True)
    rank = models.PositiveSmallIntegerField(help_text="Which is taken first where the one chosen cannot do a form")
    note = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "gst_transport"
        ordering = ["rank"]


class GstFormTransport(BaseModel):
    form = models.CharField(max_length=8, choices=FORMS + STATEMENTS)
    transport = models.CharField(max_length=16, choices=TRANSPORTS)
    supported = models.BooleanField(default=True)
    note = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "gst_form_transport"
        ordering = ["form", "transport"]
        constraints = [models.UniqueConstraint(fields=["form", "transport"], name="gst_form_transport_once")]


class GstSetting(BaseModel):
    """A GST setting at one scope, for every form or for one. Apart from the income tax settings, which approval of a
    computation copies (practice.SettingValue)."""
    scope = models.CharField(max_length=14, choices=[("installation", "Installation"), ("firm", "Firm"), ("client", "Client"), ("return", "Return"), ("user", "User")])
    user = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.CASCADE, related_name="gst_settings")
    firm = models.ForeignKey("core.Firm", null=True, blank=True, on_delete=models.CASCADE, related_name="gst_settings")
    client = models.ForeignKey("core.Client", null=True, blank=True, on_delete=models.CASCADE, related_name="gst_settings")
    ret = models.ForeignKey(GstReturn, null=True, blank=True, on_delete=models.CASCADE, related_name="gst_settings")
    key = models.CharField(max_length=40)
    form = models.CharField(max_length=8, choices=FORMS + STATEMENTS, blank=True, default="", help_text="Blank: every form")
    value = models.CharField(max_length=40)

    class Meta:
        db_table = "gst_setting"
        constraints = [
            models.UniqueConstraint(fields=["scope", "firm", "client", "ret", "user", "key", "form"], name="gst_setting_once_per_scope", nulls_distinct=False),
            models.CheckConstraint(name="gst_setting_belongs_to_its_scope", condition=(
                Q(scope="installation", firm=None, client=None, ret=None, user=None) | Q(scope="firm", firm__isnull=False, client=None, ret=None, user=None)
                | Q(scope="client", firm=None, client__isnull=False, ret=None, user=None) | Q(scope="return", firm=None, client=None, ret__isnull=False, user=None)
                | Q(scope="user", firm=None, client=None, ret=None, user__isnull=False))),
        ]


class GstPortalDocument(BaseModel):
    """What came back from the portal, as it came: a download or an error report."""
    audit_exclude = ("content",)
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="documents")
    kind = models.CharField(max_length=14, choices=[("RESULT", "Result"), ("ERROR_REPORT", "Error report")])
    content = models.JSONField()

    class Meta:
        db_table = "gst_portal_document"


class GstPortalRequest(FirmScopedModel):
    """Something asked of a portal that is answered later. One return can have several at once, each for another dataset:
    GSTR-9 itself and its HSN summary are asked for, and waited for, separately."""
    portal = models.CharField(max_length=16, choices=PORTALS, default=GST_PORTAL)
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="requests")
    ret = models.ForeignKey(GstReturn, null=True, blank=True, on_delete=models.PROTECT, related_name="requests")
    form = models.CharField(max_length=8, choices=FORMS + STATEMENTS)
    period_type = models.CharField(max_length=8, choices=periods.TYPES)
    period_start = models.DateField()
    period_end = models.DateField()
    dataset = models.CharField(max_length=20, default="MAIN")
    direction = models.CharField(max_length=8, choices=[(UPLOAD, "Upload"), (DOWNLOAD, "Download")])
    transport = models.CharField(max_length=16, choices=TRANSPORTS)
    reference = models.CharField(max_length=80, blank=True, default="", help_text="Number the portal gave it")
    submitted_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=22, choices=REQUEST_STATUSES, default=QUEUED)
    poll_after = models.DateTimeField(null=True, blank=True, help_text="When the portal says to look again. Looking earlier is allowed")
    completed_at = models.DateTimeField(null=True, blank=True)
    result_ref = models.ForeignKey(GstPortalDocument, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    error_ref = models.ForeignKey(GstPortalDocument, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    sent_rows = models.JSONField(default=list, blank=True, help_text="Which rows went with an upload")
    whole = models.JSONField(default=dict, blank=True, help_text="The tables that went as a whole, as they were sent (whole.py)")
    released_at = models.DateTimeField(null=True, blank=True, help_text="No longer waited for, though never answered")
    release_note = models.CharField(max_length=300, blank=True, default="")

    audit_exclude = ("sent_rows", "whole")

    class Meta:
        db_table = "portal_request"
        ordering = ["-submitted_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["registration", "form", "period_start", "period_end", "dataset", "direction"], name="gst_one_open_request_per_dataset",
                                               condition=Q(status__in=UNANSWERED, released_at=None))]

    @property
    def period(self) -> periods.Period:
        return periods.Period(self.period_start, self.period_end, self.period_type)

    @property
    def outstanding(self) -> bool:
        return self.status in UNANSWERED and self.released_at is None

    @property
    def standing(self) -> str:
        """Its status in words. A file that was made here and is uploaded by hand is in no queue of the portal yet."""
        if self.transport == BY_HAND and self.status == QUEUED and not self.reference:
            return "File made: the portal's answer is not entered yet"
        return self.get_status_display()

    @property
    def what(self) -> str:
        return f"{'Upload' if self.direction == UPLOAD else 'Download'} of {self.get_form_display()}" + (f" ({DATASETS.get(self.dataset, self.dataset)})" if self.dataset != "MAIN" else "")


class AppendOnly(models.Model):
    """The database refuses changes too (migration 0002)."""
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError(f"{self._meta.verbose_name} is append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError(f"{self._meta.verbose_name} is append-only.")


class GstPortalAttempt(AppendOnly):
    """Every time the portal was asked, and what it said."""
    request = models.ForeignKey(GstPortalRequest, on_delete=models.PROTECT, related_name="attempts")
    at = models.DateTimeField(default=timezone.now)
    user = models.ForeignKey("core.User", null=True, on_delete=models.PROTECT, related_name="+", help_text="Blank: the scheduled check")
    step = models.CharField(max_length=60)
    reference = models.CharField(max_length=80, blank=True, default="")
    status = models.CharField(max_length=22, choices=REQUEST_STATUSES)
    note = models.CharField(max_length=300, blank=True, default="")
    error_report = models.ForeignKey(GstPortalDocument, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "portal_request_attempt"
        ordering = ["id"]


class GstKeptFile(FirmScopedModel):
    """Something that is kept with a return because it cannot be made again: the errors a check found, the file that was
    made for the portal, an error report as the portal gave it, the rows that were deleted, what the portal and this return
    held before a reset, the return as it was filed. Never changed after it is made, and shown on a screen when it is made."""
    VALIDATION, UPLOAD_FILE, ERROR_REPORT, DELETED_ROWS, RESET_CAPTURE, RESET_CLEARED, SUMMARY_OF, CHALLAN, FILED_COPY = (
        "VALIDATION", "UPLOAD_FILE", "ERROR_REPORT", "DELETED_ROWS", "RESET_CAPTURE", "RESET_CLEARED", "SUMMARY", "CHALLAN", "FILED_COPY")
    KINDS = [(VALIDATION, "Errors found by the checks here"), (UPLOAD_FILE, "File made for the portal"), (ERROR_REPORT, "Error report of the portal"), (DELETED_ROWS, "Rows that were deleted"),
             (RESET_CAPTURE, "What the portal held before the reset"), (RESET_CLEARED, "What was here before the reset"), (SUMMARY_OF, "Summary"), (CHALLAN, "Challan"), (FILED_COPY, "The return as it was filed")]
    audit_exclude = ("content", "raw", "seen_at")
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="kept")
    ret = models.ForeignKey(GstReturn, null=True, blank=True, on_delete=models.PROTECT, related_name="kept")
    request = models.ForeignKey(GstPortalRequest, null=True, blank=True, on_delete=models.PROTECT, related_name="kept")
    kind = models.CharField(max_length=14, choices=KINDS)
    title = models.CharField(max_length=200)
    content = models.JSONField(null=True, blank=True, help_text="As a table: {message, notes, columns, rows}")
    raw = models.BinaryField(null=True, blank=True, help_text="The file itself, as it came or as it was made")
    raw_name = models.CharField(max_length=120, blank=True, default="")
    raw_type = models.CharField(max_length=80, blank=True, default="")
    seen_at = models.DateTimeField(null=True, blank=True, help_text="When it was first shown to somebody")

    class Meta:
        db_table = "gst_kept_file"
        ordering = ["-id"]

    def save(self, *args, **kwargs):
        if not self._state.adding and set(kwargs.get("update_fields") or ()) != {"seen_at"}:
            raise PermissionError("What is kept is not changed afterwards.")
        super().save(*args, **kwargs)


class GstChallan(FirmScopedModel):
    """A payment into the ledgers: made here with its whole breakup, paid on the portal, and entered again as the portal
    returned it. Money paid under the wrong head does not clear the demand, so the heads are never typed twice."""
    PMT06, DRC03 = "PMT06", "DRC03"
    KINDS = [(PMT06, "PMT-06: payment of tax"), (DRC03, "DRC-03: voluntary payment")]
    HEADS = ("igst", "cgst", "sgst", "cess")
    PARTS = [("tax", "Tax"), ("interest", "Interest"), ("fee", "Late fee"), ("penalty", "Penalty"), ("other", "Others")]
    CAUSES = [("VOLUNTARY", "Voluntary"), ("RECONCILIATION", "Reconciliation with GSTR-2B"), ("ANNUAL_RETURN", "Annual return"), ("AUDIT", "Auditor's recommendation"), ("NOTICE", "Notice of the department")]
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="challans")
    ret = models.ForeignKey(GstReturn, null=True, blank=True, on_delete=models.PROTECT, related_name="challans", help_text="The return it pays the tax of")
    payment = models.ForeignKey(GstPayment, null=True, blank=True, on_delete=models.PROTECT, related_name="challans", help_text="The month of a quarter it pays for (QRMP)")
    kind = models.CharField(max_length=6, choices=KINDS, default=PMT06)
    cause = models.CharField(max_length=14, choices=CAUSES, blank=True, default="")
    period_type = models.CharField(max_length=8, choices=periods.TYPES)
    period_start = models.DateField()
    period_end = models.DateField()
    breakup = models.JSONField(default=dict, help_text='{"igst": {"tax": "100.00", "interest": "2.00"}, ...}: rupees as text')
    total = money()
    note = models.CharField(max_length=300, blank=True, default="")
    paid_on = models.DateField(null=True, blank=True, help_text="Date of deposit. Blank: made here, not yet paid")
    cpin = models.CharField(max_length=14, blank=True, default="", help_text="Number of the challan before payment")
    bsr_code = models.CharField(max_length=11, blank=True, default="", help_text="Code of the bank or branch that took the money")
    serial_no = models.CharField(max_length=20, blank=True, default="", help_text="Number the bank gave the payment (CIN or challan serial number)")
    reference = models.CharField(max_length=20, blank=True, default="", help_text="DRC-03: acknowledgement number of the form")
    paid_amount = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = "gst_challan"
        ordering = ["-id"]
        constraints = [models.CheckConstraint(name="gst_challan_period", condition=Q(period_end__gte=F("period_start")))]

    @property
    def period(self) -> periods.Period:
        return periods.Period(self.period_start, self.period_end, self.period_type)

    def amount(self, head: str, part: str) -> Decimal:
        return Decimal(str((self.breakup.get(head) or {}).get(part) or 0))

    def of_head(self, head: str) -> Decimal:
        return sum((self.amount(head, part) for part, _ in self.PARTS), Decimal(0))


# ---------------------------------------------------------------- signing in

class GstCredential(BaseModel):
    """The login of one GSTIN on one portal. The password is stored sealed. vault.py is the only code that opens it; no view,
    export or admin page returns it, sealed or not."""
    audit_exclude = ("sealed_secret",)
    registration = models.ForeignKey(GstRegistration, on_delete=models.CASCADE, related_name="credentials")
    portal = models.CharField(max_length=16, choices=PORTALS)
    username = models.CharField(max_length=60)
    sealed_secret = models.TextField(blank=True, default="", editable=False)

    class Meta:
        db_table = "gst_credential"
        constraints = [models.UniqueConstraint(fields=["registration", "portal"], name="gst_one_login_per_portal")]


class GstCredentialUse(AppendOnly):
    """Written before a login is used; how it ended is added once, afterwards. Nothing else in it can change."""
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="credential_uses")
    portal = models.CharField(max_length=16, choices=PORTALS)
    user = models.ForeignKey("core.User", null=True, on_delete=models.PROTECT, related_name="+", help_text="Blank: the scheduled check")
    period = models.CharField(max_length=30, blank=True, default="")
    purpose = models.CharField(max_length=200)
    outcome = models.CharField(max_length=200, blank=True, default="")
    timestamp = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "gst_credential_use"
        ordering = ["-timestamp", "-id"]

    def ended(self, outcome: str):
        """One write, and only into a blank outcome."""
        if not type(self).objects.filter(pk=self.pk, outcome="").update(outcome=outcome[:200] or "Done"):
            raise PermissionError("How this use ended is on record already.")


class GstSession(BaseModel):
    """A sign-in on a portal. Many need a second step that only a person can do: a captcha, or a code sent to a phone the firm
    may not hold. The session then waits, with the work it was started for, and goes on from there when the code is given."""
    WAITING, OPEN, ENDED = "WAITING", "OPEN", "ENDED"
    audit_exclude = ("sealed_state", "picture", "work")
    registration = models.ForeignKey(GstRegistration, on_delete=models.CASCADE, related_name="sessions")
    portal = models.CharField(max_length=16, choices=PORTALS)
    transport = models.CharField(max_length=16, choices=TRANSPORTS)
    state = models.CharField(max_length=8, choices=[(WAITING, "Waiting for a person"), (OPEN, "Signed in"), (ENDED, "Ended")])
    asked_for = models.CharField(max_length=300, blank=True, default="", help_text="What the person has to do")
    picture = models.TextField(blank=True, default="", help_text="The captcha, as a data address")
    work = models.JSONField(default=list, blank=True, help_text="What goes on once the code is given, in order")
    expires_at = models.DateTimeField(null=True, blank=True)
    sealed_state = models.TextField(blank=True, default="", editable=False)

    class Meta:
        db_table = "gst_session"
        constraints = [models.UniqueConstraint(fields=["registration", "portal", "transport"], condition=Q(state__in=("WAITING", "OPEN")), name="gst_one_session_at_a_time")]


# ---------------------------------------------------------------- the working screen: what is written beside a return, and what can be undone

class GstRemark(FirmScopedModel):
    """A line under "Footnotes / Pending issues" of a period: a footnote, or something that is still open until somebody
    clears it. The number stays with the line, so that it can be spoken about; who cleared it and when is kept with it."""
    FOOTNOTE, PENDING = "FOOTNOTE", "PENDING"
    KINDS = [(FOOTNOTE, "Footnote"), (PENDING, "Pending issue")]
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="remarks")
    period_type = models.CharField(max_length=8, choices=periods.TYPES)
    period_start = models.DateField()
    period_end = models.DateField()
    kind = models.CharField(max_length=8, choices=KINDS)
    number = models.PositiveSmallIntegerField()
    text = models.CharField(max_length=1000)
    cleared_at = models.DateTimeField(null=True, blank=True)
    cleared_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        db_table = "gst_remark"
        ordering = ["kind", "number"]
        constraints = [models.UniqueConstraint(fields=["registration", "period_start", "period_end", "kind", "number"], name="gst_remark_number_once"),
                       models.CheckConstraint(name="gst_remark_cleared_by_whom", condition=Q(cleared_at=None) | Q(cleared_by__isnull=False))]


class GstTask(FirmScopedModel):
    """A form that is filled in on the portal itself and only followed here (tasks.py): for which GSTIN and period, until when,
    and whether it was filed. What began it (a notice, a cancellation) has a day of its own, and the due date is counted from it."""
    TDS_TCS, ITC01, ITC04, GSTR10, DRC01B, DRC01C = "TDS_TCS", "ITC01", "ITC04", "GSTR10", "DRC01B", "DRC01C"
    KINDS = [(TDS_TCS, "TDS & TCS credit received"), (ITC01, "ITC-01"), (ITC04, "ITC-04"), (GSTR10, "GSTR-10"), (DRC01B, "DRC-01B"), (DRC01C, "DRC-01C")]
    OPEN, FILED, NOT_NEEDED = "OPEN", "FILED", "NOT_NEEDED"
    STATES = [(OPEN, "Open"), (FILED, "Filed"), (NOT_NEEDED, "Not needed")]
    registration = models.ForeignKey(GstRegistration, on_delete=models.PROTECT, related_name="tasks")
    kind = models.CharField(max_length=8, choices=KINDS)
    period_start = models.DateField(help_text="Of a form that has no period: the day it is about, twice")
    period_end = models.DateField()
    event_on = models.DateField(null=True, blank=True, help_text="Notice received, registration cancelled, became eligible: what the due date is counted from")
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATES, default=OPEN)
    filed_on = models.DateField(null=True, blank=True)
    arn = models.CharField(max_length=20, blank=True, default="", help_text="Acknowledgement number of the portal")
    reference = models.CharField(max_length=40, blank=True, default="", help_text="Number of the notice or order")
    note = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "gst_task"
        ordering = ["due_date", "id"]
        constraints = [models.UniqueConstraint(fields=["registration", "kind", "period_start", "period_end"], name="gst_task_once"),
                       models.CheckConstraint(name="gst_task_filed_when", condition=Q(status="FILED", filed_on__isnull=False) | (~Q(status="FILED") & Q(filed_on=None)))]


class GstTaskFile(BaseModel):
    """What belongs to it: the notice, the form as it was filed."""
    audit_exclude = ("raw",)
    task = models.ForeignKey(GstTask, on_delete=models.CASCADE, related_name="files")
    name = models.CharField(max_length=120)
    content_type = models.CharField(max_length=40)
    size = models.PositiveIntegerField()
    raw = models.BinaryField()

    class Meta:
        db_table = "gst_task_file"
        ordering = ["id"]


class GstEditStep(models.Model):
    """One thing somebody did in a table of a return, as it was before and as it was after: what Undo and Redo go by
    (undo.py). It is a help for the hour and no record: what was done, and that it was undone, is in the change log."""
    ret = models.ForeignKey(GstReturn, on_delete=models.CASCADE, related_name="edit_steps")
    schedule = models.CharField(max_length=20)
    user = models.ForeignKey("core.User", on_delete=models.CASCADE, related_name="+")
    said = models.CharField(max_length=200)
    changes = models.JSONField()
    undone = models.BooleanField(default=False)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "gst_edit_step"
        ordering = ["id"]
        indexes = [models.Index(fields=["ret", "schedule", "user"], name="gst_edit_step_of")]
