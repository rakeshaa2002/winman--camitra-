"""
The books of a client.

  Book            one for a client: start date, currency, settings, modules, locks
  Account, Party, Item, Simple   the masters. Simple holds the small pages that are only a form and a list (price lists, projects ...)
  Document        every paper and every entry made by hand, one table; `kind` says which (kinds.py). Its lines are DocumentLine
  Allocation      what settles what: a receipt an invoice, a credit note an invoice, a refund a credit note
  Entry, EntryLine   the double entry. Never changed and never deleted, a trigger of PostgreSQL sees to it (migration 0002). An edit
                  turns the lines of the old version back and writes new ones (posting.py). Reports read the entries that are live
  DayTotal        debit and credit for each account and day, written in the same transaction, so that a trial balance is quick
  StockMove, ItemLot   worked out from the documents (stock.py), written again when one of them changes
  BookEvent       the audit trail of the books: who, when, what, why, old and new. Only added to, like the audit log

AcSpec has the pages, lists, menus, reports, rights and rules, filled by seed_accounting from official/spec.json. No list of
them is typed into the code or into React.
"""
from __future__ import annotations

from django.db import models
from django.utils import timezone

from apps.core.models import BaseModel, Client, Firm, User

MONEY = {"max_digits": 18, "decimal_places": 2, "default": 0}
QTY = {"max_digits": 18, "decimal_places": 4, "default": 0}
RATE = {"max_digits": 20, "decimal_places": 6, "default": 0}


class AcSpec(models.Model):
    """One part of the description of the module, for example section 'pages', key 'invoices'."""
    section = models.CharField(max_length=30)
    key = models.CharField(max_length=80)
    position = models.PositiveIntegerField(default=0)
    data = models.JSONField()

    class Meta:
        ordering = ["section", "position"]
        constraints = [models.UniqueConstraint(fields=["section", "key"], name="ac_spec_once")]


class AcRole(BaseModel):
    """A role of the firm. The ready ones come from the spec; a copy can be changed (access.py)."""
    firm = models.ForeignKey(Firm, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=80)
    note = models.CharField(max_length=300, blank=True, default="")
    rights = models.JSONField(default=dict, help_text='{"all": "vc", "Sales": "vcea", "Sales/Invoices": "v"}')
    more = models.JSONField(default=list)
    ticks = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["firm", "name"], name="ac_role_once")]


class AcFirm(BaseModel):
    """What holds for the books of all clients of a firm: bank rules, points the CA has confirmed."""
    firm = models.OneToOneField(Firm, on_delete=models.PROTECT, related_name="+")
    data = models.JSONField(default=dict)


class Book(BaseModel):
    firm = models.ForeignKey(Firm, on_delete=models.PROTECT, related_name="+")
    client = models.OneToOneField(Client, on_delete=models.PROTECT, related_name="book")
    start = models.DateField()
    today = models.DateField(null=True, blank=True, help_text="Only for a demo client: the day it is in its books")
    demo = models.CharField(max_length=20, blank=True, default="", help_text="Which demo client this is; empty for a real one")
    org = models.JSONField(default=dict)
    settings = models.JSONField(default=dict)
    stamp = models.PositiveIntegerField(default=0, help_text="Goes up with every change, so that a page can see that it is old")
    checked = models.JSONField(default=dict, help_text="What the nightly checks found")

    audit_exclude = ("stamp", "checked")

    def __str__(self):
        return f"Books of {self.client.name}"


class AcMember(BaseModel):
    """What a person may do. Without a book: in all books of the firm; with one: only in that one."""
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="ac_members")
    book = models.ForeignKey(Book, null=True, blank=True, on_delete=models.CASCADE, related_name="members")
    role = models.CharField(max_length=80)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "book"], nulls_distinct=False, name="ac_member_once")]


class AcSeat(models.Model):
    """What is kept for one person: the client opened last, own columns, own views, pages opened last, drafts of forms."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="ac_seat")
    book = models.ForeignKey(Book, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    data = models.JSONField(default=dict)


class OfBook(BaseModel):
    book = models.ForeignKey(Book, on_delete=models.CASCADE)

    class Meta:
        abstract = True


class Account(OfBook):
    key = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=50, blank=True, default="")
    type = models.CharField(max_length=60)
    line = models.CharField(max_length=10, blank=True, default="", help_text="Statement line (spec section s3)")
    system = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    watch = models.BooleanField(default=False)
    data = models.JSONField(default=dict)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        constraints = [models.UniqueConstraint(fields=["book", "key"], name="ac_account_key"),
                       models.UniqueConstraint(fields=["book", "name"], name="ac_account_name")]


class Party(OfBook):
    key = models.CharField(max_length=40)
    kind = models.CharField(max_length=1, choices=[("c", "Customer"), ("v", "Vendor")])
    name = models.CharField(max_length=200)
    company = models.CharField(max_length=200, blank=True, default="")
    treatment = models.CharField(max_length=80, blank=True, default="")
    gstin = models.CharField(max_length=15, blank=True, default="")
    pan = models.CharField(max_length=10, blank=True, default="")
    state = models.CharField(max_length=4, blank=True, default="")
    terms = models.CharField(max_length=60, blank=True, default="")
    currency = models.CharField(max_length=3, default="INR")
    active = models.BooleanField(default=True)
    data = models.JSONField(default=dict, help_text="Contact, addresses, persons, bank (encrypted), msme, tds, credit limit ...")

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["book", "key"], name="ac_party_key")]
        indexes = [models.Index(fields=["book", "kind", "name"])]


class Item(OfBook):
    key = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    sku = models.CharField(max_length=60, blank=True, default="")
    hsn = models.CharField(max_length=10, blank=True, default="")
    kind = models.CharField(max_length=10, default="Goods")
    unit = models.CharField(max_length=20, blank=True, default="")
    rate = models.DecimalField(**RATE)
    cost = models.DecimalField(**RATE)
    gst = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    income = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    expense = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    track = models.BooleanField(default=False)
    method = models.CharField(max_length=4, blank=True, default="", help_text="FIFO or WAC; empty: as in the settings of the books")
    open_qty = models.DecimalField(**QTY)
    open_rate = models.DecimalField(**RATE)
    reorder = models.DecimalField(**{**QTY, "default": None}, null=True, blank=True)
    vendor = models.ForeignKey(Party, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    active = models.BooleanField(default=True)
    data = models.JSONField(default=dict)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["book", "key"], name="ac_item_key")]


class Simple(OfBook):
    """A record that is a form and a line in a list and makes no entry: price list, item group, project, budget, asset type ..."""
    page = models.CharField(max_length=30)
    key = models.CharField(max_length=40)
    name = models.CharField(max_length=200, blank=True, default="")
    status = models.CharField(max_length=40, blank=True, default="Active")
    date = models.DateField(null=True, blank=True)
    data = models.JSONField(default=dict)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["book", "page", "key"], name="ac_simple_key")]


class Document(OfBook):
    kind = models.CharField(max_length=20)
    key = models.CharField(max_length=60)
    number = models.CharField(max_length=60, blank=True, default="")
    date = models.DateField()
    due = models.DateField(null=True, blank=True)
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.PROTECT, related_name="documents")
    status = models.CharField(max_length=30, default="Draft", help_text="Paid, Partially Paid and Overdue are worked out and never stand here")
    pos = models.CharField(max_length=4, blank=True, default="", help_text="Place of supply, a state code")
    inter = models.BooleanField(default=False, help_text="IGST, not CGST and SGST")
    currency = models.CharField(max_length=3, default="INR")
    fx = models.DecimalField(**{**RATE, "default": 1})
    cost_centre = models.CharField(max_length=100, blank=True, default="")
    sub = models.DecimalField(**MONEY)
    cgst = models.DecimalField(**MONEY)
    sgst = models.DecimalField(**MONEY)
    igst = models.DecimalField(**MONEY)
    cess = models.DecimalField(**MONEY)
    tds = models.DecimalField(**MONEY)
    total = models.DecimalField(**MONEY, help_text="What the party pays or is paid, in the currency of the document")
    used = models.DecimalField(**MONEY, help_text="How much of it is settled")
    version = models.PositiveIntegerField(default=1)
    void_reason = models.TextField(blank=True, default="")
    data = models.JSONField(default=dict, help_text="The other fields of the form, by the names of fields.py")

    audit_exclude = ("used",)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["book", "key"], name="ac_document_key")]
        indexes = [models.Index(fields=["book", "kind", "date"]), models.Index(fields=["book", "party"]),
                   models.Index(fields=["book", "kind", "number"])]


class DocumentLine(models.Model):
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="lines")
    n = models.PositiveIntegerField()
    item = models.ForeignKey(Item, null=True, blank=True, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    text = models.TextField(blank=True, default="")
    qty = models.DecimalField(**QTY)
    rate = models.DecimalField(**RATE)
    disc = models.DecimalField(max_digits=9, decimal_places=4, default=0)
    gst = models.DecimalField(max_digits=6, decimal_places=3, null=True, blank=True)
    itc = models.CharField(max_length=40, blank=True, default="")
    cost_centre = models.CharField(max_length=100, blank=True, default="")
    debit = models.DecimalField(**MONEY)
    credit = models.DecimalField(**MONEY)
    net = models.DecimalField(**MONEY)
    cgst = models.DecimalField(**MONEY)
    sgst = models.DecimalField(**MONEY)
    igst = models.DecimalField(**MONEY)
    data = models.JSONField(default=dict)

    class Meta:
        ordering = ["n"]
        constraints = [models.UniqueConstraint(fields=["document", "n"], name="ac_line_once")]


class Allocation(models.Model):
    """source settles target. Without a target it was paid back (refund). `via` is the document that says so; for a receipt
    that settles an invoice it is the receipt itself."""
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="+")
    source = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="gives")
    target = models.ForeignKey(Document, null=True, blank=True, on_delete=models.CASCADE, related_name="takes")
    via = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="makes")
    amount = models.DecimalField(**MONEY)
    tds = models.DecimalField(**MONEY)
    date = models.DateField()


class Entry(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="entries")
    document = models.ForeignKey(Document, null=True, blank=True, on_delete=models.PROTECT, related_name="entries")
    part = models.CharField(max_length=12, default="main", help_text="main, bounce, writeoff, opening or cost (stock.py)")
    version = models.PositiveIntegerField(default=1)
    date = models.DateField()
    kind = models.CharField(max_length=20, blank=True, default="")
    type = models.CharField(max_length=40)
    voucher = models.CharField(max_length=20)
    number = models.CharField(max_length=60, blank=True, default="")
    ref = models.CharField(max_length=120, blank=True, default="")
    text = models.TextField(blank=True, default="")
    live = models.BooleanField(default=True, help_text="False for an entry that was turned back and for the one that turns it back")
    turns = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="turned_by")
    made_at = models.DateTimeField(default=timezone.now)
    made_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["book", "live", "date"]), models.Index(fields=["document", "live"])]


class EntryLine(models.Model):
    entry = models.ForeignKey(Entry, on_delete=models.CASCADE, related_name="lines")
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="+")
    n = models.PositiveIntegerField()
    date = models.DateField()
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="entry_lines")
    party = models.ForeignKey(Party, null=True, blank=True, on_delete=models.PROTECT, related_name="entry_lines")
    cost_centre = models.CharField(max_length=100, blank=True, default="")
    debit = models.DecimalField(**MONEY)
    credit = models.DecimalField(**MONEY)
    note = models.CharField(max_length=500, blank=True, default="")
    ref = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["book", "account", "date"]), models.Index(fields=["book", "party"])]


class DayTotal(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="+")
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="+")
    date = models.DateField()
    cost_centre = models.CharField(max_length=100, blank=True, default="")
    debit = models.DecimalField(**MONEY)
    credit = models.DecimalField(**MONEY)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["book", "account", "date", "cost_centre"], name="ac_day_once")]


class StockMove(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="+")
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="moves")
    document = models.ForeignKey(Document, null=True, blank=True, on_delete=models.CASCADE, related_name="moves")
    line = models.IntegerField(default=-1)
    n = models.PositiveIntegerField(help_text="Order of the moves of an item")
    date = models.DateField()
    qty = models.DecimalField(**QTY)
    rate = models.DecimalField(**RATE)
    value = models.DecimalField(**MONEY)
    short = models.DecimalField(**QTY, help_text="Sold although it was not there")

    class Meta:
        ordering = ["item_id", "n"]


class ItemLot(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="+")
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="lots")
    document = models.ForeignKey(Document, null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    date = models.DateField()
    qty = models.DecimalField(**QTY)
    left = models.DecimalField(**QTY)
    rate = models.DecimalField(**RATE)

    class Meta:
        ordering = ["id"]


class NumberSeries(OfBook):
    kind = models.CharField(max_length=20)
    gstin = models.CharField(max_length=15, blank=True, default="")
    year = models.CharField(max_length=7, blank=True, default="", help_text="2026-27, or 2026-12 where it starts again every month")
    prefix = models.CharField(max_length=15, blank=True, default="")
    next = models.PositiveIntegerField(default=1)
    width = models.PositiveSmallIntegerField(default=3)
    restart = models.CharField(max_length=30, default="Every financial year")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["book", "kind", "gstin", "year"], name="ac_series_once")]


class PeriodLock(OfBook):
    part = models.CharField(max_length=20)
    date = models.DateField()
    reason = models.TextField(blank=True, default="")
    open_from = models.DateField(null=True, blank=True, help_text="Opened again for a part of the locked time")
    open_to = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["book", "part"], name="ac_lock_once")]


class ImportBatch(OfBook):
    what = models.CharField(max_length=60)
    account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+", help_text="The bank of a statement")
    file_name = models.CharField(max_length=300, blank=True, default="")
    sha256 = models.CharField(max_length=64, blank=True, default="")
    state = models.CharField(max_length=20, default="open", help_text="open, done or undone")
    data = models.JSONField(default=dict, help_text="Columns, mapping, lines read, what was made")

    audit_exclude = ("data",)


class BankLine(OfBook):
    STATES = [(x, x) for x in ("un", "Matched", "Categorized", "Reconciled", "Excluded")]
    key = models.CharField(max_length=40)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="bank_lines")
    date = models.DateField()
    text = models.CharField(max_length=500, blank=True, default="")
    ref = models.CharField(max_length=120, blank=True, default="")
    amount = models.DecimalField(**MONEY, help_text="Plus: money came in")
    balance = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    state = models.CharField(max_length=20, choices=STATES, default="un")
    batch = models.ForeignKey(ImportBatch, null=True, blank=True, on_delete=models.PROTECT, related_name="lines")
    finger = models.CharField(max_length=64, blank=True, default="", help_text="The same line in a second file is known by it")
    data = models.JSONField(default=dict)

    class Meta:
        ordering = ["date", "id"]
        constraints = [models.UniqueConstraint(fields=["book", "key"], name="ac_bank_line_key")]
        indexes = [models.Index(fields=["book", "account", "date"])]


class BankMatch(models.Model):
    line = models.ForeignKey(BankLine, on_delete=models.CASCADE, related_name="matches")
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="bank_matches")
    made = models.BooleanField(default=False, help_text="The document was made from the bank line")
    part = models.CharField(max_length=12, default="main", help_text="Which entry of the document: a returned cheque stands twice on the statement (main, bounce)")


class Reconciliation(OfBook):
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="reconciliations")
    start = models.DateField()
    end = models.DateField()
    closing = models.DecimalField(**MONEY)
    done_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, default="Reconciled")
    data = models.JSONField(default=dict)

    class Meta:
        ordering = ["end"]


class Asset(OfBook):
    key = models.CharField(max_length=40)
    number = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    type = models.ForeignKey(Simple, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    date = models.DateField()
    cost = models.DecimalField(**MONEY)
    residual = models.DecimalField(**MONEY)
    life = models.PositiveIntegerField(default=0, help_text="Months")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    accumulated = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    expense = models.ForeignKey(Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=20, default="Draft")
    data = models.JSONField(default=dict)

    class Meta:
        ordering = ["id"]
        constraints = [models.UniqueConstraint(fields=["book", "key"], name="ac_asset_key")]


class AssetRun(models.Model):
    """Depreciation of one asset in one journal."""
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name="runs")
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="asset_runs")
    date = models.DateField()
    amount = models.DecimalField(**MONEY)


class Paper(OfBook):
    """A file: in the inbox until it is added to an entry, then with that entry. Its content is kept by core's storage."""
    key = models.CharField(max_length=40)
    name = models.CharField(max_length=300)
    file = models.FileField(upload_to="accounting/%Y/%m/", null=True, blank=True)
    sha256 = models.CharField(max_length=64, blank=True, default="")
    folder = models.CharField(max_length=100, blank=True, default="")
    by = models.CharField(max_length=60, blank=True, default="Upload")
    date = models.DateField()
    status = models.CharField(max_length=30, default="Unreadable")
    read = models.JSONField(default=dict, help_text="What the reader took from it, and how sure it is")
    document = models.ForeignKey(Document, null=True, blank=True, on_delete=models.PROTECT, related_name="papers")
    about = models.CharField(max_length=60, blank=True, default="", help_text="page:key of a master it belongs to")

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [models.UniqueConstraint(fields=["book", "key"], name="ac_paper_key")]


class Comment(OfBook):
    page = models.CharField(max_length=30)
    key = models.CharField(max_length=60)
    text = models.TextField()

    class Meta:
        ordering = ["id"]


class BookEvent(models.Model):
    """The audit trail. Nobody can switch it off, change it or delete it."""
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="events")
    at = models.DateTimeField(default=timezone.now)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    who = models.CharField(max_length=150, blank=True, default="")
    action = models.CharField(max_length=30)
    page = models.CharField(max_length=30, blank=True, default="")
    key = models.CharField(max_length=60, blank=True, default="")
    number = models.CharField(max_length=60, blank=True, default="")
    text = models.TextField()
    why = models.TextField(blank=True, default="")
    old = models.JSONField(null=True, blank=True)
    new = models.JSONField(null=True, blank=True)
    exception = models.BooleanField(default=False, help_text="A posted, filed or unlocked entry was changed: stands in the Exception Report")

    class Meta:
        ordering = ["-id"]
        indexes = [models.Index(fields=["book", "page", "key"])]


class Sent(OfBook):
    """A mail or message that is ready. The software sends none by itself: `sent_at` is set when a person says that it went out."""
    kind = models.CharField(max_length=60)
    page = models.CharField(max_length=30, blank=True, default="")
    key = models.CharField(max_length=60, blank=True, default="")
    to = models.CharField(max_length=300, blank=True, default="")
    subject = models.CharField(max_length=300, blank=True, default="")
    body = models.TextField(blank=True, default="")
    due = models.DateField(null=True, blank=True)
    state = models.CharField(max_length=20, default="Ready")
    sent_at = models.DateTimeField(null=True, blank=True)


class Request(models.Model):
    """The same request twice (double click, bad network) makes one document."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="+")
    token = models.CharField(max_length=64)
    answer = models.JSONField(null=True)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "token"], name="ac_request_once")]
