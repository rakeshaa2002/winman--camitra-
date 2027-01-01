"""
Who may do what in which books (brief, Part M). Every view starts with `enter(request, client)`; it is the only place that opens
books, so a person never gets the books of another firm or of a client that is not theirs.

A right is a letter: v view, c create, e edit, d delete, a approve. A role has them for each part (Sales, Purchases ...), a copied
role also for a line of a part ("Sales/Invoices").
"""
from __future__ import annotations

import time

from django.db.models import Exists

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, User
from apps.core.views import require_firm

from .books import Books
from .models import AcMember, AcRole, AcSeat, Book, Request
from .spec import spec
from .store import open_books

PART = {"Items": "Items", "Banking": "Banking", "Sales": "Sales", "Purchases": "Purchases", "Time Tracking": "Timesheets", "Accountant": "Accountant", "GST and TDS": "Reports",
        "Documents": "Documents", "Reports": "Reports", "Settings": "Settings", "Home": "Reports"}
# pages of a module that can be switched off
MODULE = {"quotes": "Quotes", "retainers": "Retainer Invoices", "pricelists": "Price Lists", "salesorders": "Sales Orders", "challans": "Delivery Challans", "purchaseorders": "Purchase Orders",
          "adjust": "Inventory", "itemgroups": "Inventory", "composite": "Inventory", "transfers": "Inventory", "projects": "Time Tracking", "timesheet": "Time Tracking", "weekly": "Time Tracking",
          "assets": "Fixed Assets", "fx": "Foreign currency", "recinvoices": "Recurring documents", "recexpenses": "Recurring documents", "recbills": "Recurring documents"}
# the line of the rights table that a page belongs to
LINE = {"customers": "Customers", "vendors": "Vendors", "items": "Item", "composite": "Composite Items", "transfers": "Transfer Orders", "adjust": "Inventory Adjustments", "pricelists": "Price List",
        "invoices": "Invoices", "receipts": "Customer Payments", "quotes": "Quotes", "salesorders": "Sales Orders", "challans": "Delivery Challan", "retainers": "Retainer Invoices", "creditnotes": "Credit Notes",
        "eway": "e-Way Bill", "bills": "Bills", "payments": "Vendor Payments", "expenses": "Expenses", "purchaseorders": "Purchase Orders", "vendorcredits": "Vendor Credits", "boe": "Bills of Entry",
        "journals": "Journals", "coa": "Chart of Accounts", "budgets": "Budget", "assets": "Fixed Assets", "locking": "Transaction Locking", "yearend": "Year End", "projects": "Projects", "timesheet": "Log Time"}
OUTSIDE = ("Client", "Client's staff, sales only", "Timesheet staff", "Auditor, read only")  # never more than the books they were added to
BY_LOGIN = {"partner": "Partner", "reviewer": "Manager", "preparer": "Article"}


def part_of(page: str) -> str:
    if page in ("customers", "vendors"):
        return "Contacts"
    for name, sub in spec("nav"):
        if sub == page or (isinstance(sub, list) and any(x[1] == page for x in sub)):
            return PART[name]
    return "Accountant"


def roles_of(firm) -> dict[str, dict]:
    out = {name: {"note": note, "rights": rights, "more": _more(name), "ticks": spec("ticks")[1:2] if name in ("Partner", "Manager", "Senior", "Article") else [], "ready": True} for name, note, rights in spec("roles")}
    for r in AcRole.objects.filter(firm=firm):
        out[r.name] = {"note": r.note, "rights": r.rights, "more": r.more, "ticks": r.ticks, "ready": False, "id": r.pk}
    return out


def _more(name: str) -> list[str]:
    """The extra rights of the ready roles."""
    every = spec("morePerm")
    if name == "Partner":
        return every
    if name == "Manager":
        return [x for x in every if x != "Edit entries of a locked period"]
    if name == "Senior":
        return ["Void", "See cost price and profit", "Export data to a file"]
    return {"Article": ["See cost price and profit"], "Client": ["See cost price and profit", "Export data to a file"], "Auditor, read only": ["See cost price and profit", "Export data to a file"]}.get(name, [])


def own_role(user: User, book: Book | None) -> str:
    rows = {m.book_id: m.role for m in AcMember.objects.filter(user=user) if m.book_id in (None, book and book.pk)}
    if book and book.pk in rows:
        return rows[book.pk]
    if None in rows:
        return rows[None]
    if user.role == "reviewer" and not User.objects.filter(firm_id=user.firm_id, role="partner", is_active=True).exists():
        return "Partner"  # a firm without a partner login
    return BY_LOGIN.get(user.role, "Timesheet staff" if user.role == "outside" else "Article")


def books_of(user: User):
    """The books a person may open."""
    q = Book.objects.filter(firm_id=user.firm_id).select_related("client")
    role = own_role(user, None)
    if role == "Partner":
        return q
    mine = set(AcMember.objects.filter(user=user).exclude(book=None).values_list("book_id", flat=True))
    if mine or role in OUTSIDE or user.role == "outside":
        return q.filter(pk__in=mine)
    return q  # nobody gave this person single clients: the clients of the firm, as in the rest of CA Mitra


def is_outside(user: User) -> bool:
    """A login of a client or an auditor: it may see nothing of CA Mitra but these books."""
    return user.role == "outside" or AcMember.objects.filter(user=user, role__in=OUTSIDE).exists()


class Access:
    def __init__(self, user: User, book: Book | None):
        self.user, self.book = user, book
        self.own = own_role(user, book)
        self.seat = AcSeat.objects.filter(user=user).first() or AcSeat(user=user, data={})
        self.roles = roles_of(user.firm)
        seen = self.seat.data.get("as")
        self.role = seen if self.own == "Partner" and seen in self.roles else self.own
        r = self.roles.get(self.role) or self.roles["Auditor, read only"]
        self.rights, self.more, self.ticks = r["rights"], set(r["more"]), set(r["ticks"])

        # "Allow users to handle the data and transactions for assigned customers only"
        self.only_mine = spec("ticks")[0] in self.ticks

    def of(self, page: str) -> str:
        part = part_of(page)
        if self.only_mine and part in ("Reports", "Banking", "GST and TDS", "Accountant"):
            return "-"  # these show the whole business, and this person only has single customers
        got = self.rights.get(f"{part}/{LINE.get(page)}")
        return got if got is not None else self.rights.get(part, self.rights.get("all", "-"))

    def can(self, page: str, letter: str = "v") -> bool:
        return letter in self.of(page)

    def part(self, part: str, letter: str = "v") -> bool:
        if self.only_mine and part in ("Reports", "Banking", "GST and TDS", "Accountant"):
            return False
        return letter in self.rights.get(part, self.rights.get("all", "-"))

    def may(self, more: str) -> bool:
        return more in self.more

    def need(self, page: str, letter: str = "v"):
        if not self.can(page, letter):
            raise BusinessRuleError(f"The role {self.role} has no right for this: {WHAT[letter]} in {part_of(page)}.", code="no_right", status_code=403)

    def need_part(self, part: str, letter: str = "v"):
        if not self.part(part, letter):
            raise BusinessRuleError(f"The role {self.role} has no right for this: {WHAT[letter]} in {part}.", code="no_right", status_code=403)

    def need_more(self, more: str):
        if not self.may(more):
            raise BusinessRuleError(f"The role {self.role} has no right for this: {more}.", code="no_right", status_code=403)

    def on(self, page: str) -> bool:
        """Whether the module of a page is switched on for this client."""
        m = MODULE.get(page)
        return m is None or self.module(m)

    def module(self, name: str) -> bool:
        have = self.book.settings.get("modules") or {}
        return bool(have[name]) if name in have else any(m[0] == name and m[1] for m in spec("modules"))

    @property
    def waits(self) -> bool:
        """Everything this person enters waits for approval: no right to approve. The client's own people too (brief, I6)."""
        return self.role == "Article" or (not any("a" in v for v in self.rights.values()) and self.role not in ("Billing", "Senior", "Timesheet staff"))

    def approval(self, page: str) -> str:
        """The kind of approval for what a page makes: sales, purchases, or everything else as journals."""
        part = part_of(page)
        return (self.book.settings.get("approval") or {}).get(part if part in ("Sales", "Purchases") else "Accountant") or "Simple Approval"

    def waits_on(self, page: str) -> bool:
        """The same for one page: without approval, and with conditions of its own, nothing waits just because of the person."""
        return self.approval(page) not in ("No Approval", "Custom Approval") and self.waits

    @property
    def rank(self) -> int:
        """How far an approval of this person goes: 1 senior, 2 manager, 3 partner."""
        return {"Partner": 3, "Manager": 2}.get(self.role, 1)

    @property
    def stands_above_limit(self) -> bool:
        return self.role in ("Partner", "Manager")

    def remember(self, **data):
        self.seat.data = {**self.seat.data, **data}
        if self.book:
            self.seat.book = self.book
        self.seat.save()


SILENT = 180  # seconds after which work in the background counts as cut off
WHAT = {"v": "view", "c": "create", "e": "edit", "d": "delete", "a": "approve"}


def enter(request, client: int, lock: bool = False) -> tuple[Books, Access]:
    firm = require_firm(request)
    found = books_of(request.user).filter(client_id=client)
    if lock:  # while a large import runs, the books are its own: say so at once instead of letting the person wait for minutes
        found = found.annotate(busy=Exists(Request.objects.filter(token__startswith="job:", answer__state="run", answer__client=client, answer__beat__gt=time.time() - SILENT)))
    book = found.first()
    if book is None:
        c = Client.objects.filter(firm=firm, pk=client).first()
        if c and not Book.objects.filter(client=c).exists() and not is_outside(request.user):
            raise BusinessRuleError(f"{c.name} has no books yet. Set them up first.", code="no_books", status_code=404, details={"client": c.pk, "name": c.name})
        raise BusinessRuleError("These books are not there, or you have no right to open them.", code="not_found", status_code=404)
    if lock and book.busy:
        raise BusinessRuleError("An import is being worked through in these books. Nothing can be saved until it is finished. You can look at everything meanwhile.", code="busy", status_code=409)
    b = open_books(book.pk) if lock else Books(book)
    a = Access(request.user, b.book)
    sit(b, a, lock, request.data if hasattr(request.data, "get") else {})
    return b, a


def sit(b: Books, a: Access, lock: bool, data):
    """What the books have to know about the person who works in them."""
    b.only_owner = a.user.pk if a.only_mine else None
    b.may_approved = a.may("Edit and delete approved entries") or a.approval("journals") == "No Approval"
    if lock and b.setting("locked") == "Ask for the reason" and a.may("Edit entries of a locked period"):
        v = data.get("v")
        b.past_lock = {"ok": "locked" in (data.get("ok") or []), "why": str(data.get("why") or (v.get("why") if isinstance(v, dict) else "") or "").strip()}
