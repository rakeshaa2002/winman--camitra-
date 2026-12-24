"""
The computation sheet as data.

  SheetNode       the definition of the sheet for an AY (reference data, seeded). ONE definition serves every assessee
                  status: a row says which statuses, regimes and facts it exists for
  StatusHead      which heads of income a status can use in that year (heads.py)
  Computation     one client's return for one assessment year
  ComputationRow  the values: one row per (node, block instance, instance number)
  ScheduleData    what a "..." sub-form holds for a row (salary breakup, Form 16, monthly table, 80D ...)

THE RETURN CHAIN
  A filed return never changes. A revised, updated, rectified or discarded return is a new Computation whose
  supersedes_return points at the one it corrects. Each return is superseded at most once, so the returns of a client
  for a year form one chain; the current return is the last one that is not a DISCARDED record.

A FIGURE TYPED OVER A COMPUTED ONE
  is a ComputationRow of the computed node, source MANUAL, made for one regime (meta["regime"]). The engine still works
  out its own figure, uses the typed one, and reports both; validation rule OVR001 keeps the pair in the pending issues
  until a reviewer clears it. Deleting the row, or typing nothing, brings the computed figure back.

PICKER ROW vs ROW INSTANCE
  The blank row at the end of a block is the picker itself. It exists only in the tree sent to the browser (tree.py,
  type "picker", id "p:...") and is never stored. A ComputationRow is a real row: it is created only by
  services.insert_row() / add_block(), when the user picks an option, and is removed with Ctrl+Del.

The sheet is a tree. Heads contain blocks, blocks contain rows, and blocks repeat (Employer-1, Employer-2). A block
instance is itself a ComputationRow (node = the repeatable slot); rows inside it point at it through parent_row.
Rows inserted from a picker are instances of an insertable node. Each type is inserted once per block (its "..." form
holds the several banks, loans or policies); only blocks themselves (Employer-N, Property-N) repeat.
"""
from django.contrib.postgres.fields import ArrayField
from django.db import models

from apps.core import statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.models import BaseModel, FirmScopedModel
from apps.taxrules.models import REGIMES

from .heads import HEADS

LABEL_STYLES = [("head", "Head"), ("sub", "Sub-heading"), ("normal", "Normal"), ("computed", "Computed"), ("total", "Total")]
NODE_TYPES = [
    ("header", "Header"), ("input", "Input"), ("computed", "Computed"),
    ("schedule", "Schedule"), ("repeat_slot", "Repeat slot"),
    # catalogue of the pickers INSIDE schedules: offered to the user, never evaluated, never instantiated as rows
    ("picker_slot", "Picker inside a schedule"), ("option", "Option of a schedule picker"),
]
CATALOGUE_TYPES = ("picker_slot", "option")
REGIME_VISIBILITY = [("both", "Both regimes"), ("old_only", "Old regime only"), ("new_only", "New regime only")]
DOC_REQUIRED = [("mandatory", "Mandatory"), ("recommended", "Recommended"), ("none", "None")]
SOURCES = [("F16", "Form 16"), ("AIS", "AIS"), ("26AS", "26AS"), ("BOOKS", "Books"), ("CHLN", "Challan"), ("PY", "Last year's return"), ("MANUAL", "Manual")]
STATUSES = [("draft", "Draft"), ("review", "Review"), ("approved", "Approved"), ("filed", "Filed")]
IMPORT_AUTHORITY = [
    ("SOURCE", "An import may write it; the engine never computes it"),
    ("ENGINE", "An import may never write it; the engine always computes it"),
    ("SOURCE_CHECK", "An import reports it, the engine computes its own figure, a difference is a warning"),
]
FILING_SECTIONS = [
    ("139(1)", "Original return, in time - s.139(1)"), ("139(4)", "Belated return - s.139(4)"),
    ("139(5)", "Revised return - s.139(5)"), ("139(8A)", "Updated return - s.139(8A)"),
    ("154_CPC", "Rectification by CPC - s.154"), ("154_AO", "Rectification by the Assessing Officer - s.154"),
    ("DISCARDED", "Discarded: not verified, to be filed afresh"),
]


class SheetNode(BaseModel):
    ay = models.CharField(max_length=7, db_index=True)
    key = models.CharField(max_length=60, help_text="Stable identifier used by formulas")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    sort_order = models.IntegerField(default=0)
    label = models.CharField(max_length=200, help_text="{sec} = section label for section_ref_key; {n} = instance number")
    label_old = models.CharField(max_length=200, blank=True, default="", help_text="Label when filing under the old regime")
    label_if_negative = models.CharField(max_length=200, blank=True, default="")
    status_labels = models.JSONField(default=dict, blank=True, help_text="{status: label} where a status words the row differently")
    instance_label = models.CharField(max_length=100, blank=True, default="",
                                      help_text="Name of one instance, e.g. 'Employer {n}'. The instance's own name is added after a colon")
    label_style = models.CharField(max_length=10, choices=LABEL_STYLES, default="normal")
    node_type = models.CharField(max_length=12, choices=NODE_TYPES)
    value_col = models.PositiveSmallIntegerField(null=True, blank=True, help_text="1 component | 2 block sub-total | 3 head total")
    mirror_col = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Also print the value in this column")
    formula = models.TextField(blank=True, default="", help_text="Evaluated by the taxrules evaluator; inputs see 'entered'")
    # A row is on the sheet only when all three admit it: the status, the regime, and the facts of the return.
    status_visibility = ArrayField(models.CharField(max_length=20, choices=statuses.CHOICES), default=statuses.every_status)
    heads = ArrayField(models.CharField(max_length=20, choices=HEADS), default=list, blank=True,
                       help_text="Heads of income the row belongs to (heads.py). For a status that can use none of them the row is closed: a grey line with the reason")
    fold_empty = ArrayField(models.CharField(max_length=20, choices=statuses.CHOICES), default=list, blank=True,
                            help_text="Statuses for which the heading starts folded while nothing is entered under it")
    regime_visibility = models.CharField(max_length=10, choices=REGIME_VISIBILITY, default="both")
    visibility_predicate = models.CharField(max_length=300, blank=True, default="",
                                            help_text="Formula over the facts of the return, e.g. 'is_non_resident' or 'business == 0'. Blank = always")
    import_authority = models.CharField(max_length=12, choices=IMPORT_AUTHORITY, default="ENGINE",
                                        help_text="What an importer may do with this row. Every importer consults it (imports/authority.py)")
    rule_section = models.CharField(max_length=60, blank=True, default="", help_text="head_rule section: visibility and cap come from it")
    schedule_code = models.CharField(max_length=40, blank=True, default="", help_text="Which sub-form the '...' opens")
    section_ref_key = models.CharField(max_length=60, blank=True, default="")
    required_document_type = models.CharField(max_length=40, blank=True, default="")
    document_required = models.CharField(max_length=12, choices=DOC_REQUIRED, default="none")
    is_repeatable = models.BooleanField(default=False)
    max_instances = models.PositiveIntegerField(null=True, blank=True, help_text="Null = unlimited")
    default_instances = models.PositiveSmallIntegerField(default=0)
    is_insertable = models.BooleanField(default=False, help_text="Offered by the parent slot's picker")
    one_of = models.CharField(max_length=30, blank=True, default="",
                              help_text="Ways to enter the same thing carry the same name here: a block uses one, or a second for other months")
    itr_forms = models.JSONField(default=list, blank=True, help_text='Forms the row can be used on, e.g. ["ITR-1", "ITR-4"]. Empty = any')
    hidden = models.BooleanField(default=False, help_text="Helper value used by formulas, not printed")
    show_if_nonzero = models.BooleanField(default=False)
    warning_tint = models.BooleanField(default=False)
    itr_field_map = models.CharField(max_length=200, blank=True, default="")
    help_text = models.TextField(blank=True, default="", help_text="How to fill the row; shown with its rule")
    rule_text = models.JSONField(default=dict, blank=True,
                                 help_text='The rule behind the figure in one line: {"": text}, with a line of its own for a "status/regime", "status" or "regime" that differs. '
                                           "Same placeholders as a label")
    long_help = models.TextField(blank=True, default="", help_text='Only where one line is not enough: puts a "?" on the row')
    typed_over = models.CharField(max_length=5, blank=True, default="", choices=[("plus", "Yes"), ("minus", "Yes; the row prints a minus figure")],
                                  help_text="Whether a person may type over the computed figure. Blank = no (totals: change the row they come from)")
    unavailable = models.CharField(max_length=240, blank=True, default="",
                                   help_text="Seeded only: why it cannot be used yet. Such a node never takes a row or a value")
    available_to = ArrayField(models.CharField(max_length=20, choices=statuses.CHOICES), default=list, blank=True,
                              help_text="Statuses for which the row works although it is marked unavailable for the rest")

    class Meta:
        ordering = ["ay", "sort_order"]
        constraints = [models.UniqueConstraint(fields=["ay", "key"], name="sheet_node_ay_key_unique")]

    def __str__(self):
        return f"{self.ay} {self.key}"

    def why_unavailable(self, status: str) -> str:
        """Why the row takes no figure for this status, or ""."""
        if not self.unavailable or status in self.available_to:
            return ""
        return self.unavailable if status == statuses.INDIVIDUAL else "Not covered in this version."


class StatusHead(BaseModel):
    """Whether a status can use a head of income in one year: a line for every status and head."""
    ay = models.CharField(max_length=7, db_index=True)
    status = models.CharField(max_length=20, choices=statuses.CHOICES)
    head = models.CharField(max_length=20, choices=HEADS)
    available = models.BooleanField(default=True)
    reason = models.CharField(max_length=200, blank=True, default="", help_text="Why the head is closed; said after 'Not available for a ...'")

    class Meta:
        ordering = ["ay", "status", "id"]
        constraints = [models.UniqueConstraint(fields=["ay", "status", "head"], name="status_head_unique")]

    def __str__(self):
        return f"{self.ay} {self.status} {self.head}: {'open' if self.available else 'closed'}"


# What may still be recorded on a filed return: the acknowledgement, which arrives after filing.
AFTER_FILING = {"ack_no"}


def refuse_if_filed(computation_id: int):
    if Computation.objects.filter(pk=computation_id, status="filed").exists():
        raise BusinessRuleError("A filed return cannot be changed. Create a revised, updated or rectified return instead.", code="filed")


class Computation(FirmScopedModel):
    client = models.ForeignKey("core.Client", on_delete=models.PROTECT, related_name="computations")
    ay = models.CharField(max_length=7)
    assessee_status = models.CharField(max_length=20, choices=statuses.CHOICES, default=statuses.INDIVIDUAL)
    status = models.CharField(max_length=10, choices=STATUSES, default="draft")
    filing_regime = models.CharField(max_length=10, choices=REGIMES, default="new")
    itr_form = models.CharField(max_length=10, blank=True, default="", help_text="The return form someone chose. Blank = the recommended one (computation/forms.py)")
    filing_section = models.CharField(max_length=10, choices=FILING_SECTIONS, default="139(1)")
    supersedes_return = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="superseded_by",
                                             help_text="The return this one corrects")
    ack_no = models.CharField(max_length=20, blank=True, default="", help_text="Acknowledgement number of THIS return, once filed")
    original_ack_no = models.CharField(max_length=20, blank=True, default="", help_text="Of the original return, on a correction")
    original_filing_date = models.DateField(null=True, blank=True)
    employer_regime = models.CharField(max_length=10, choices=REGIMES, null=True, blank=True,
                                       help_text="What payroll used (from Form 16). Never changes filing_regime.")
    expected_filing_date = models.DateField(null=True, blank=True, help_text="Interest u/s 234A/B and fee 234F run to this date")
    prepared_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey("core.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    filed_on = models.DateField(null=True, blank=True)
    snapshot_totals = models.JSONField(null=True, blank=True, help_text="Frozen at filing")
    settings_used = models.JSONField(null=True, blank=True, help_text="Frozen at approval: the settings the figures were worked out with (practice/settings.py)")

    audit_exclude = ("settings_used",)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["client", "ay"], condition=models.Q(supersedes_return__isnull=True),
                                               name="one_return_chain_per_client_ay")]
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.client} AY {self.ay}"

    @property
    def is_locked(self) -> bool:
        return self.status in ("approved", "filed")

    def save(self, *args, **kwargs):
        if self.pk:
            filed = type(self).objects.filter(pk=self.pk, status="filed").values().first()
            if filed:
                changed = {f.name for f in self._audit_fields() if filed[f.attname] != getattr(self, f.attname)} | ({"settings_used"} if filed["settings_used"] != self.settings_used else set())
                if changed - AFTER_FILING or any(filed[k] for k in changed):  # recorded once, never overwritten
                    refuse_if_filed(self.pk)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        refuse_if_filed(self.pk)
        return super().delete(*args, **kwargs)


class ComputationRow(BaseModel):
    computation = models.ForeignKey(Computation, on_delete=models.CASCADE, related_name="rows")
    sheet_node = models.ForeignKey(SheetNode, on_delete=models.PROTECT, related_name="+")
    parent_row = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="child_rows",
                                   help_text="The block instance (Employer-2) this row belongs to")
    instance_no = models.PositiveIntegerField(default=1)
    position = models.PositiveIntegerField(default=0, help_text="Order of inserted rows within their slot")
    value = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    source = models.CharField(max_length=6, choices=SOURCES, default="MANUAL")
    document = models.ForeignKey("documents.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="rows")
    reviewed = models.BooleanField(default=False)
    description = models.CharField(max_length=200, blank=True, default="", help_text="Free text for 'Other' rows")
    meta = models.JSONField(default=dict, blank=True, help_text="Block master fields: employer name, TAN, period ...")

    class Meta:
        ordering = ["position", "instance_no", "id"]
        constraints = [
            models.UniqueConstraint(fields=["computation", "sheet_node", "parent_row", "instance_no"],
                                    name="computation_row_instance_unique", nulls_distinct=False),
        ]

    def __str__(self):
        return f"{self.computation_id}:{self.sheet_node.key}#{self.instance_no}={self.value}"

    def save(self, *args, **kwargs):
        refuse_if_filed(self.computation_id)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        refuse_if_filed(self.computation_id)
        return super().delete(*args, **kwargs)


class ImportedFigure(BaseModel):
    """What a document says about a row the engine computes itself (import_authority SOURCE_CHECK). It is kept for the
    comparison only and never enters the computation; a difference is raised as a warning (validation rule IMP001)."""
    computation = models.ForeignKey(Computation, on_delete=models.CASCADE, related_name="imported_figures")
    sheet_node = models.ForeignKey(SheetNode, on_delete=models.CASCADE, related_name="+")
    row = models.ForeignKey(ComputationRow, on_delete=models.CASCADE, related_name="imported_figures",
                            help_text="The row the document was posted to; the figure goes when that row goes")
    value = models.DecimalField(max_digits=15, decimal_places=2)
    source = models.CharField(max_length=6, choices=SOURCES)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["sheet_node", "row"], name="imported_figure_unique")]

    def __str__(self):
        return f"{self.source} {self.sheet_node.key}={self.value}"


class ScheduleData(BaseModel):
    computation = models.ForeignKey(Computation, on_delete=models.CASCADE, related_name="schedules")
    row = models.OneToOneField(ComputationRow, on_delete=models.CASCADE, related_name="schedule")
    schedule_code = models.CharField(max_length=40)
    data = models.JSONField(default=dict, blank=True)
    outputs = models.JSONField(default=dict, blank=True, help_text="Last computed working (cache)")

    audit_exclude = ("outputs",)

    def __str__(self):
        return f"{self.schedule_code} for row {self.row_id}"

    def save(self, *args, **kwargs):
        refuse_if_filed(self.computation_id)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        refuse_if_filed(self.computation_id)
        return super().delete(*args, **kwargs)
