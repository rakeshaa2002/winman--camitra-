"""
GSTR-2B against the purchases in the books, and what is decided about the credit of each.

  work()      takes in both lists as they are now, brings pending rows over from the period before the first time, matches (matching.py)
  bring_again()  the pending rows that were left there since, when the preparer asks for them
  answer()    ITC Availability, or an amount for a part of the credit
  totals()    what counts, for each kind of tax, and what the difference to GSTR-2B is made of
  complete()  from then on the result is in GSTR-3B of the period (figures.py reads result_for)

WHAT COUNTS
  A row of the books counts unless it is marked No or Pending. A row that is only in GSTR-2B counts only when it is marked Yes.
  Each default errs to the safe side: the client's own records hold until somebody objects, those of others only once somebody
  agrees. Where both sides have an invoice, the row of the books carries the decision and the amounts.

WHAT LASTS
  A decision belongs to a document (its key), not to a line of a list. Fetching GSTR-2B again, or importing the books again,
  changes figures and leaves decisions and remarks. Pending rows come over once, when a period is opened for the first time,
  and always say in which period they were first left pending. What is left pending later is announced, and comes when it is
  asked for (bring_again). The other way round nothing waits: a row that is decided in the period it came from goes from the
  later ones at once, or its credit could count twice. Once GSTR-3B of a period is filed, its reconciliation stays as it is.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone

from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, audit_event
from apps.imports.models import StagedImport

from . import entries, lists, matching, registrations, settings
from .models import (BOOKS, BOOKS_ONLY, MATCHED, NO, PARTLY, PENDING, TWOB, TWOB_ONLY, YES, GstInwardDocument, GstInwardDocumentLine, GstReconciliation, GstReconRow, GstRegistration, GstReturn)
from .periods import QUARTER, Period
from .reading import once
from .sums import HEADS, ZERO

KEY, FACTS, AMOUNTS = GstReconRow.KEY, GstReconRow.FACTS, GstReconRow.AMOUNTS
CLAIMS = tuple(f"claim_{h}" for h in HEADS)
STORED = ["document_id", *KEY, *FACTS, *AMOUNTS, "status", "mismatch_reason", "differs", "partner_id", "apart", "availability", *CLAIMS, "remarks", "pending_from", "pending_from_type", "brought_from_id"]
TWIN = {"cgst": "sgst", "sgst": "cgst"}
BROUGHT = "'ITC Availability' with 'Pending' rows has been successfully imported from previous month. Please check!"
# where in GSTR-3B the credit of a document belongs
GOODS, REVERSE, ISD, OTHERS = "4(A)(1)", "4(A)(3)", "4(A)(4)", "4(A)(5)"
LINES = (GOODS, REVERSE, ISD, OTHERS)
CENT = Decimal("0.01")
REMARK = GstReconRow._meta.get_field("remarks").max_length


# ---------------------------------------------------------------- finding it

def period_for(reg: GstRegistration, day) -> Period:
    """The period of GSTR-2B: a month, or the quarter under QRMP."""
    quarter = Period.containing(QUARTER, day)
    found = next((d.period for d in registrations.dues(reg, quarter.start, quarter.end) if d.form == "GSTR2B" and d.period.holds(day)), None)
    if found is None or found.start > timezone.localdate():
        raise BusinessRuleError(f"There is no GSTR-2B of {reg.gstin} for {day:%B %Y}.", code="no_such_form")
    return found


def find(reg: GstRegistration, period: Period) -> GstReconciliation | None:
    return GstReconciliation.objects.filter(registration=reg, period_start=period.start, period_end=period.end).first()


def return_for(reg, period: Period) -> GstReturn | None:
    ret = GstReturn.objects.filter(registration=reg, form="GSTR3B", period_start=period.start, period_end=period.end).first()
    if ret:
        ret.registration = reg
    return ret


def lock_of(reg, period: Period) -> dict | None:
    """The reconciliation is as open or closed as the return it goes into."""
    ret = return_for(reg, period)
    lock = ret.lock() if ret else None
    if lock and lock["code"] == "filed":
        lock = {**lock, "reason": f"{ret} was filed on {ret.filed_on:%d-%m-%Y}, so this reconciliation stays as it was then. Credit that was left pending is in the next one."}
    return lock


def fetched(reg, period: Period) -> dict | None:
    """When GSTR-2B was fetched last, and the day the portal says it was made. None: it was not."""
    imp = StagedImport.objects.filter(registration=reg, kind="GSTR2B_JSON", status="posted", period_start=period.start, period_end=period.end).select_related("created_by").order_by("-created_at").first()
    docs = GstInwardDocument.objects.filter(registration=reg, source=GstInwardDocument.S2B, period_start=period.start, period_end=period.end)
    count = docs.count()
    if imp is None and not count:
        return None
    return {"at": imp.created_at if imp else docs.latest("created_at").created_at, "made_on": (imp.layout.get("made_on") or None) if imp else None, "by": imp.created_by.username if imp and imp.created_by_id else "", "import": imp.id if imp else None, "count": count}


def periods_fetched(reg) -> set[tuple]:
    """(first day, last day) of every period fetched() knows of, in two queries for all of them."""
    imports = StagedImport.objects.filter(registration=reg, kind="GSTR2B_JSON", status="posted")
    documents = GstInwardDocument.objects.filter(registration=reg, source=GstInwardDocument.S2B)
    return {period for found in (imports, documents) for period in found.order_by().values_list("period_start", "period_end").distinct()}


def _hold(recon: GstReconciliation) -> GstReconciliation:
    held = GstReconciliation.objects.select_for_update().get(pk=recon.pk)
    held.registration = recon.registration
    lock = lock_of(held.registration, held.period)
    if lock:
        raise BusinessRuleError(lock["reason"], code="locked", details={"lock": lock})
    return held


# ---------------------------------------------------------------- taking both lists in, and matching

def _documents(reg, period: Period) -> list[tuple[str, GstInwardDocument]]:
    """The books of all its months, and the one GSTR-2B."""
    D = GstInwardDocument
    lines = Prefetch("lines", GstInwardDocumentLine.objects.all())
    books = D.objects.filter(registration=reg, source=D.BOOKS, period_start__gte=period.start, period_end__lte=period.end)
    twob = D.objects.filter(registration=reg, source=D.S2B, period_start=period.start, period_end=period.end)
    return [*((BOOKS, d) for d in books.prefetch_related(lines)), *((TWOB, d) for d in twob.prefetch_related(lines))]


def _key(row) -> tuple:
    return tuple(getattr(row, n) for n in KEY)


def _take_facts(row: GstReconRow, doc: GstInwardDocument):
    row.document_id = doc.pk
    for name in (*KEY, *FACTS):
        setattr(row, name, getattr(doc, name))
    lines = doc.lines.all()
    for name in AMOUNTS:
        setattr(row, name, sum((getattr(x, name) for x in lines), ZERO))


def _before(recon) -> GstReconciliation | None:
    return GstReconciliation.objects.filter(registration=recon.registration_id, period_end__lt=recon.period_start, worked_at__isnull=False).order_by("-period_end").first()


def _missing(rows: dict, source: GstReconRow) -> bool:
    """A pending row of the reconciliation before that has not come over yet. rows: by origin and key."""
    row = rows.get((source.origin, _key(source.document if source.document_id else source)))
    return row is None or source.origin == BOOKS and row.pending_from is None and not row.availability


def not_here(recon: GstReconciliation, rows=None) -> int:
    """How many rows were left pending in the reconciliation before this one after this one was opened."""
    before = _before(recon)
    pending = list(before.rows.filter(availability=PENDING).select_related("document")) if before else []
    there = {(r.origin, _key(r)): r for r in (recon.rows.all() if rows is None else rows)} if pending else {}
    return sum(_missing(there, s) for s in pending)


def _bring(recon, rows: dict, own: set, all_of_them: bool) -> int:
    """Rows left pending in the reconciliation before this one, each with the row on its other side. all_of_them: also those that
    are not here yet; otherwise only what came over already is kept in line. Returns how many are new."""
    before, new, wanted = _before(recon), 0, set()
    sources = list(before.rows.filter(availability=PENDING).select_related("partner", "partner__document", "document").prefetch_related("document__lines", "partner__document__lines")) if before else []
    for source in sources:
        if not all_of_them and _missing(rows, source):
            continue
        since = next(((r.pending_from, r.pending_from_type) for r in (source, source.partner) if r and r.pending_from), (before.period_end, before.period_type))
        for s in (source, source.partner):
            if s is None:
                continue
            key = (s.origin, _key(s.document if s.document_id else s))  # corrected since: found under its right number
            wanted.add(key)
            row = rows.get(key)
            if key in own and s.origin == TWOB:
                continue
            if row is None:
                row = rows[key] = GstReconRow(recon=recon, origin=s.origin, availability=PENDING if s is source else "", apart=s.apart, remarks=s.remarks, upstream_action=s.upstream_action, upstream_action_on=s.upstream_action_on)
                new += s is source
            elif key in own and row.pending_from is None and not row.availability and s is source:
                row.availability = PENDING  # booked again in this period: not counted before somebody has looked
                new += 1
            if key not in own:
                if s.document_id:
                    _take_facts(row, s.document)
                else:
                    for name in ("document_id", *KEY, *FACTS, *AMOUNTS):
                        setattr(row, name, getattr(s, name))
            row.brought_from_id, (row.pending_from, row.pending_from_type) = s.pk, since
    for key, row in list(rows.items()):
        if row.pending_from is None or key in wanted:
            continue
        if key in own:
            row.pending_from, row.pending_from_type, row.brought_from_id = None, "", None
        elif row.availability == PENDING or row.origin == TWOB and not row.availability:
            del rows[key]  # decided in the period it came from, or not there any more
    return new


def _limit(row, head: str) -> Decimal:
    """The credit there is: of the invoice as either side has it."""
    mate = getattr(row, "mate", None)
    return max(getattr(row, head), getattr(mate, head) if mate else ZERO)


def _names(rows) -> str:
    found = [said(r) for r in rows]
    return ", ".join(found[:8]) + (f" and {len(found) - 8} more" if len(found) > 8 else "")


def said(row) -> str:
    return f"{row.doc_no} of {row.supplier_name or row.supplier_gstin or 'an import'}"


def _values(row) -> tuple:
    return tuple(repr(getattr(row, n)) for n in STORED)


@transaction.atomic
def work(recon: GstReconciliation, onwards: bool = True, bring: bool = False) -> list[str]:
    """Takes in what is there now and matches it. Decisions stay. bring: with the pending rows of the period before, as the first
    time. Returns what the preparer should know about it."""
    recon_ = GstReconciliation.objects.select_for_update().get(pk=recon.pk)
    recon_.registration = reg = recon.registration
    if recon_.worked_at and lock_of(reg, recon_.period):
        return []
    recon = recon_
    ignored = Decimal(settings.tolerance(reg.firm_id, reg.client_id, return_for(reg, recon.period)).value)
    there = {(r.origin, _key(r)): r for r in recon.rows.all()}
    was, before = {r.pk: _values(r) for r in there.values()}, set(there)
    left_pending = {k for k, r in there.items() if r.availability == PENDING}
    rows, own, told, log = dict(there), set(), [], []
    for origin, doc in _documents(reg, recon.period):
        key = (origin, _key(doc))
        if key in own:  # in the books of two months of one quarter: once is enough
            continue
        own.add(key)
        row = rows.get(key)
        if row is None:
            row = rows[key] = GstReconRow(recon=recon, origin=origin)
        _take_facts(row, doc)
        for name in ("availability", "remarks"):  # said when the purchase was typed in, before it had a row
            if getattr(doc, name) and not getattr(row, name):
                setattr(row, name, getattr(doc, name))
                log.append((row, name, "", getattr(doc, name), "Entered with the purchase"))
    GstInwardDocument.objects.filter(pk__in={r.document_id for r, *_ in log}).update(availability="", remarks="")
    lost = [rows.pop(k) for k in [k for k, r in rows.items() if k not in own and r.pending_from is None]]
    if _bring(recon, rows, own, bring or recon.worked_at is None):
        told.append(BROUGHT)
    everything = list(rows.values())
    matching.match(everything, ignored)
    # an entry that came over only as the other half of a pair, and is no half any more
    for key, r in list(rows.items()):
        if key not in own and r.origin == TWOB and not r.availability and r.mate is None:
            del rows[key]
    lowered = {}
    for r in rows.values():
        if r.origin == TWOB and r.mate is not None and r.availability:
            if not r.mate.availability:
                r.mate.availability = r.availability
                for c in CLAIMS:
                    setattr(r.mate, c, getattr(r, c))
                log.append((r.mate, "availability", "", r.availability, "Taken over from the row of GSTR-2B: the invoice is in the books now"))
            r.availability = ""
            _whole(r)
        if r.origin == TWOB and r.mate is not None and r.remarks:  # the note goes with the answer
            r.mate.remarks, r.remarks = "; ".join(x for x in (r.mate.remarks, r.remarks) if x)[:REMARK], ""
    for r in rows.values():
        for h, c in zip(HEADS, CLAIMS, strict=True):
            if getattr(r, c) is not None and getattr(r, c) > _limit(r, h):
                setattr(r, c, _limit(r, h))
                lowered[id(r)] = r
    if lost := [r for r in lost if r.availability or r.remarks]:
        told.append(f"No longer in {'GSTR-2B or the books' if len({r.origin for r in lost}) > 1 else 'GSTR-2B' if lost[0].origin == TWOB else 'the books'}, so what was decided about {'it' if len(lost) == 1 else 'them'} is gone: {_names(lost)}.")
        log += [(r, name, getattr(r, name), "", "The document is not there any more") for r in lost for name in ("availability", "remarks") if getattr(r, name)]
    if lowered:
        told.append(f"The credit was lowered to what the invoice has now: {_names(lowered.values())}.")
    GstReconRow.objects.filter(pk__in=[there[k].pk for k in before - set(rows)]).delete()
    _save(rows.values(), was)
    _log(recon, log)
    recon.tolerance, recon.worked_at = ignored, timezone.now()
    GstReconciliation.objects.filter(pk=recon.pk).update(tolerance=recon.tolerance, worked_at=recon.worked_at)
    from . import ims  # late: it is built on this file
    ims.tell_recon(recon)
    if onwards and (left_pending or any(r.availability == PENDING for r in rows.values())):
        carry_on(recon)
    return told


def _save(rows, was: dict):
    new = [r for r in rows if r.pk is None]
    for r in new:
        r.partner_id = None
    GstReconRow.objects.bulk_create(new, batch_size=500)
    for r in rows:
        r.partner_id = r.mate.pk if r.mate is not None else None
    fresh = {id(r) for r in new}
    GstReconRow.objects.bulk_update([r for r in new if r.partner_id], ["partner"], batch_size=1000)
    GstReconRow.objects.bulk_update([r for r in rows if id(r) not in fresh and _values(r) != was[r.pk]], [n.removesuffix("_id") for n in STORED], batch_size=200)


def carry_on(recon: GstReconciliation):
    """What came over from here into the periods after it is kept in line with what is decided here. New pending rows are not
    pushed into a period that was opened already: they are announced there (not_here), and come with bring_again."""
    for later in GstReconciliation.objects.filter(registration=recon.registration_id, period_start__gt=recon.period_end, worked_at__isnull=False).order_by("period_end"):
        later.registration = recon.registration
        work(later, onwards=False)


@transaction.atomic
def start(reg: GstRegistration, period: Period) -> tuple[GstReconciliation, list[str]]:
    """Reconcile: opens the reconciliation of the period if there is none, and matches what is there now."""
    recon = find(reg, period)
    if recon is None:
        if fetched(reg, period) is None:
            raise BusinessRuleError(f"GSTR-2B {period.label} has not been fetched yet. Without it there is nothing to compare the books with.", code="not_fetched")
        recon = GstReconciliation(firm=reg.firm, registration=reg, period_type=period.type, period_start=period.start, period_end=period.end)
        recon.save()
    recon.registration = reg
    told = work(recon)
    recon.refresh_from_db(fields=["tolerance", "worked_at"])
    return recon, told


@transaction.atomic
def bring_again(recon: GstReconciliation) -> list[str]:
    """Import pending rows from previous month: they come by themselves once, and after a change there when somebody asks."""
    recon = _hold(recon)
    before = _before(recon)
    if before is None:
        raise BusinessRuleError("There is no reconciliation before this one, so nothing can be pending from there.", code="nothing_before")
    n = not_here(recon)
    told = work(recon, bring=True)
    if not n:
        return [*told, f"Nothing new: every pending row of {before.period.label} is here already."]
    audit_event(recon, "gst_reconciled", f"Pending rows imported from {before.period.label}: {n}")
    return told


def documents_changed(reg: GstRegistration, source: str, period: Period) -> list[str]:
    """After an import or a correction: the reconciliations this list belongs to are matched again, if they were begun."""
    told = []
    if source not in (GstInwardDocument.BOOKS, GstInwardDocument.S2B):
        return told
    for recon in GstReconciliation.objects.filter(registration=reg, period_start__lte=period.start, period_end__gte=period.end, worked_at__isnull=False):
        recon.registration = reg
        told += work(recon)
    return told


# ---------------------------------------------------------------- deciding

def decides(row: GstReconRow) -> GstReconRow:
    """The row that carries the decision: that of the books, where both sides have the invoice."""
    return row.partner if row.origin == TWOB and row.partner_id else row


def _whole(row):
    for c in CLAIMS:
        setattr(row, c, None)


def _log(recon, changes: list[tuple]):
    """[(row, column, before, after, note)]"""
    user = get_current_user()
    AuditLog.objects.bulk_create([AuditLog(model=recon._meta.label, record_id=str(recon.pk), field=f"{r.pk or 0} {column}"[:100], old_value=str(old) if old not in (None, "") else None, new_value=str(new) if new not in (None, "") else None, action="update",
                                           note=f"{said(r)}{': ' + note if note else ''}"[:1000], user=user) for r, column, old, new, note in changes], batch_size=1000)


def _availability(value) -> str:
    text = str(value if value is not None else "").strip().upper()
    if text:
        lists.must_have(lists.ITC, text)
    return text


def _decided(row) -> dict:
    """What a person said about a row, by the names the log has for it."""
    return {"availability": row.availability, **{h: getattr(row, c) for h, c in zip(HEADS, CLAIMS, strict=True)}, "remarks": row.remarks, "supply_type": row.supply_type}


def _supply(row, value):
    """What kind of supply a note of the books is about. In GSTR-2B the supplier has said it."""
    kind = lists.stored(lists.NOTE_SUPPLY, value) if value not in (None, "") else "R"
    if kind is None:
        lists.must_have(lists.NOTE_SUPPLY, value, "Supply Type")
    if row.origin == TWOB:
        raise BusinessRuleError(f"{said(row)}: the Supply Type comes from GSTR-2B and cannot be changed here.")
    row.supply_type = kind
    if row.document_id:
        GstInwardDocument.objects.filter(pk=row.document_id).update(supply_type=kind)


def _held_later(row):
    """A pending row that was decided in a later period cannot be decided a second time here: its credit would count twice."""
    for copy in row.carried_to.select_related("recon", "partner"):
        by = decides(copy)
        what = lists.said(lists.ITC, by.availability) if by.availability else "counted"
        if by.availability != PENDING:
            raise BusinessRuleError(f"{said(row)}: this came over into {copy.recon.period.label} and was decided there ({what}). Set it to Pending there first.", code="decided_later")
        copy.recon.registration = row.recon.registration
        if lock_of(copy.recon.registration, copy.recon.period):
            raise BusinessRuleError(f"{said(row)}: this came over into {copy.recon.period.label}, and GSTR-3B of that period is filed. Decide it in the period after.", code="decided_later")
        by.recon = copy.recon
        _held_later(by)


@transaction.atomic
def answer(recon: GstReconciliation, changes: list[dict]) -> GstReconciliation:
    """changes: [{row, column, value}]. column: availability, one of the four taxes for a part of the credit, or remarks."""
    recon = _hold(recon)
    rows = {r.pk: r for r in recon.rows.select_related("partner")}
    for r in rows.values():
        r.mate = rows.get(r.partner_id)
        r.recon = recon
    log, touched, pending = [], {}, False
    given = {(ch.get("row"), ch.get("column")) for ch in changes}
    for ch in changes:
        row = rows.get(ch.get("row"))
        if row is None:
            raise BusinessRuleError("This row is not in the reconciliation any more. Open it again.", status_code=404)
        if decides(row) is not row and row.origin == TWOB:
            raise BusinessRuleError(f"{said(row)}: answer this on the row of the books below it.")
        column, value = str(ch.get("column") or ""), ch.get("value")
        was = _decided(row)
        if column == "availability":
            row.availability = _availability(value)
            _whole(row) if row.availability != YES or was["availability"] in (NO, PENDING) else None
        elif column in HEADS:
            _amount(row, column, value, (row.pk, TWIN.get(column)) not in given)
        elif column == "supply_type":
            _supply(row, value)
        elif column == "remarks":
            row.remarks = " ".join(str(value if value is not None else "").split())
            if len(row.remarks) > REMARK:
                raise BusinessRuleError(f"Remarks: at most {REMARK} characters.")
        else:
            raise BusinessRuleError(f"'{column}' cannot be changed here.")
        now = _decided(row)
        if now == was:
            continue
        if was["availability"] == PENDING and now["availability"] != PENDING:
            _held_later(row)
        pending = pending or PENDING in (was["availability"], now["availability"])
        log += [(row, name, was[name], now[name], str(ch.get("note") or "")) for name in now if now[name] != was[name]]
        touched[row.pk] = row
    GstReconRow.objects.bulk_update(touched.values(), ["availability", *CLAIMS, "remarks", "supply_type"], batch_size=500)
    _log(recon, log)
    if pending:
        carry_on(recon)
    return recon


def _amount(row, head: str, value, alone: bool = True):
    """A part of the credit. Typing one says that the credit is taken; blank means all of it again. alone: the other half of
    the tax is not typed in the same go, so it follows, unless it has an amount of its own already."""
    text = str(value if value is not None else "").strip()
    of = {"cgst": "Central Tax", "sgst": "State Tax", "igst": "IGST", "cess": "Cess"}[head]
    n = None
    if text:
        n = abs(entries._number(text, of)) if row.doc_kind == matching.CREDIT_NOTE else entries._number(text, of)
        n = n.quantize(CENT)
        if n < 0:
            raise BusinessRuleError(f"{of}: not below 0.")
        if n > _limit(row, head):
            raise BusinessRuleError(f"{of}: {said(row)} has only Rs {_limit(row, head):,.2f}.", code="too_much")
        if n == getattr(row, head):
            n = None
    twin = TWIN.get(head)
    if twin and alone and getattr(row, head) == getattr(row, twin) and (getattr(row, f"claim_{twin}") is None or n is None and getattr(row, f"claim_{head}") == getattr(row, f"claim_{twin}")):
        setattr(row, f"claim_{twin}", n)
    setattr(row, f"claim_{head}", n)
    if text and row.availability != YES:
        row.availability = YES


@transaction.atomic
def answer_blank(recon: GstReconciliation, view: str, value: str, table: str = "") -> tuple[GstReconciliation, int]:
    """The same answer for every row of a view (of one of the three tables) that has none yet."""
    changes = [{"row": r.pk, "column": "availability", "value": value, "note": "For all rows without an answer"} for r in rows_of(recon, view) if decides(r) is r and not r.availability and (not table or table_of(r) == table)]
    return answer(recon, changes), len(changes)


@transaction.atomic
def tell_apart(recon: GstReconciliation, row_id: int, apart: bool = True) -> list[str]:
    """Two rows that were put together because they look alike are different invoices, or are the same after all."""
    recon = _hold(recon)
    row = recon.rows.select_related("partner").filter(pk=row_id).first()
    if row is None:
        raise BusinessRuleError("This row is not in the reconciliation any more. Open it again.", status_code=404)
    if not apart:
        if not row.apart:
            raise BusinessRuleError(f"{said(row)} was not told apart from another one.")
        row.apart = []
        row.save(update_fields=["apart"])
        _log(recon, [(row, "apart", "Yes", "", "May be matched again")])
        return work(recon)
    if row.partner is None:
        raise BusinessRuleError(f"{said(row)} is not matched with anything.")
    books, twob = (row, row.partner) if row.origin == BOOKS else (row.partner, row)
    if row.status != PARTLY or not {"doc_no", "doc_date", "supplier_gstin", "doc_kind"} & set(row.differs):
        raise BusinessRuleError("GSTIN, number and date are the same, so this is one invoice. If the books are wrong, correct them.", code="same_key")
    books.apart = [*books.apart, matching.key_of(twob)]
    books.save(update_fields=["apart"])
    _log(recon, [(books, "apart", "", "Yes", f"Not the same as {twob.doc_no} of {twob.doc_date:%d-%m-%Y} in GSTR-2B")])
    return work(recon)


# ---------------------------------------------------------------- correcting a purchase from here

@transaction.atomic
def correct_purchase(recon: GstReconciliation, row_id: int, data: dict | None) -> list[str]:
    """Changes an invoice in the books of the client as they are kept here. None: takes it out. What was decided stays with it."""
    recon = _hold(recon)
    row = recon.rows.select_related("document").filter(pk=row_id, origin=BOOKS).first()
    if row is None or row.document is None:
        raise BusinessRuleError("This purchase is not in the books any more. Open the reconciliation again.", status_code=404)
    doc = row.document
    period = correct_document(recon.registration, doc, data, recon, row)
    told = documents_changed(recon.registration, GstInwardDocument.BOOKS, period)
    return [*told, *(work(recon) if not (recon.period_start <= period.start and period.end <= recon.period_end) else [])]


def correct_document(reg, doc: GstInwardDocument, data: dict | None, recon: GstReconciliation | None = None, row: GstReconRow | None = None) -> Period:
    """The same for a purchase that is in no reconciliation yet. The caller holds what it belongs to, and matches afterwards.
    Returns the month in whose purchases it is."""
    from apps.imports.models import StagedItem

    from .intake.targets import Documents, Unit, line_changes
    period, name = doc.period, said(row or doc)
    old = [{f: getattr(x, f) for f in ("gst_rate", *AMOUNTS)} for x in doc.lines.all()]
    if data is None:
        audit_event(doc, "gst_purchase", f"Taken out of the purchases of {period.label}: {name}"[:1000], old={"lines": [{k: str(v) for k, v in x.items()} for x in old]})
        if recon and row:
            _log(recon, [(row, "purchase", name, "", f"Taken out of the purchases of {period.label}")])
        GstReconRow.objects.filter(document=doc, recon__in=_open_ones(reg)).delete()
        doc.delete()
    else:
        head = {k: data.get(k) for k in ("doc_kind", "counterparty_gstin", "counterparty_name", "doc_no", "doc_date", "place_of_supply", "reverse_charge", "invoice_value", "supply_type")}
        head["supply_type"] = head["supply_type"] or doc.supply_type
        head["counterparty_gstin"] = "".join(str(head["counterparty_gstin"] or "").split()).upper()
        head = {**{k: "" if v is None else str(v) for k, v in head.items()}, "amended": "yes" if doc.amended else ""}
        lines = data.get("lines")
        if not isinstance(lines, list) or not lines or not all(isinstance(x, dict) for x in lines):
            raise BusinessRuleError("An invoice has at least one line with an amount.")
        unit = Unit(BOOKS, (), [StagedItem(data={"cells": {**head, **{k: x.get(k) for k in ("gst_rate", *AMOUNTS)}}}) for x in lines])
        Documents(reg, GstInwardDocument.BOOKS, doc.period).examine(unit)
        now = unit.row
        if not now.supplier_gstin and now.doc_kind != "BOE":
            raise BusinessRuleError("Supplier GSTIN is missing.")
        if now.doc_date > doc.period_end:
            raise BusinessRuleError(f"Invoice Date: later than {doc.period.label}, in whose purchases it is.")
        if GstInwardDocument.objects.filter(registration=reg, source=doc.source, period_start=doc.period_start, period_end=doc.period_end, **dict(zip(KEY, _key(now), strict=True))).exclude(pk=doc.pk).exists():
            raise BusinessRuleError(f"{now.doc_no} of {now.doc_date:%d-%m-%Y} of this supplier is in the purchases of {doc.period.label} already.", code="twice")
        labels = matching.NAMES
        changes = [(row, f"purchase {n}", getattr(doc, n), getattr(now, n), labels.get(n, n)) for n in (*KEY[:-1], "supplier_name", "place_of_supply", "reverse_charge", "invoice_value") if getattr(doc, n) != getattr(now, n)]
        changes += [(row, f"purchase {c['column']}", c["old"], c["new"], c["label"]) for c in line_changes(old, unit.lines)]
        for name in (*KEY, "supplier_name", "place_of_supply", "reverse_charge", "supply_type", "invoice_value"):
            setattr(doc, name, getattr(now, name))
        doc.save()
        doc.lines.all().delete()
        GstInwardDocumentLine.objects.bulk_create([GstInwardDocumentLine(document=doc, **x) for x in unit.lines])
        for r in GstReconRow.objects.filter(document=doc, recon__in=_open_ones(reg)):  # the decision goes with the invoice, also under its right number
            if not GstReconRow.objects.filter(recon=r.recon_id, origin=r.origin, **dict(zip(KEY, _key(doc), strict=True))).exclude(pk=r.pk).exists():
                GstReconRow.objects.filter(pk=r.pk).update(**{n: getattr(doc, n) for n in KEY})
        if recon and row:
            _log(recon, changes)
        elif changes:
            audit_event(doc, "gst_purchase", f"Corrected in the purchases of {period.label}: {'; '.join(f'{label}: {was or chr(8212)} → {new or chr(8212)}' for _, _, was, new, label in changes)}"[:1000])
    return period


def _open_ones(reg) -> list[int]:
    return [r.pk for r in GstReconciliation.objects.filter(registration=reg) if not lock_of(reg, r.period)]


# ---------------------------------------------------------------- what counts

def sign(row) -> int:
    return -1 if row.doc_kind == matching.CREDIT_NOTE else 1


def counts(row) -> bool:
    """Whether its credit is taken. The two defaults are the ones the screen states."""
    if row.origin == TWOB:
        return not row.partner_id and row.availability == YES
    return row.availability in ("", YES)


def claim(row) -> dict:
    """The credit that is taken with this row, a credit note with a minus."""
    if not counts(row):
        return dict.fromkeys(HEADS, ZERO)
    return {h: sign(row) * (getattr(row, h) if getattr(row, c) is None else getattr(row, c)) for h, c in zip(HEADS, CLAIMS, strict=True)}


def credit(row) -> dict:
    return {h: sign(row) * getattr(row, h) for h in HEADS}


def line_of(row) -> str:
    """The line of table 4(A) of GSTR-3B."""
    if row.doc_kind == "BOE":
        return GOODS
    if row.doc_kind == "ISD":
        return ISD
    return REVERSE if row.reverse_charge else OTHERS


def of_this_statement(row) -> bool:
    return row.origin == TWOB and row.pending_from is None


def available_per_2b(row) -> bool:
    return row.itc_available != "N"


PARTS = [("undecided", "Only in GSTR-2B, no answer yet"), ("pending", "Left pending"), ("no", "Marked No"), ("differ", "In both, but another amount is taken"), ("barred", "GSTR-2B says the credit is not available, taken all the same"),
         ("books", "Only in the books, taken"), ("brought", "In GSTR-2B of an earlier month, taken now")]


def totals(recon: GstReconciliation) -> dict:
    return once(("recon", recon.pk), lambda: _totals(list(recon.rows.all())))


def _add(to: dict, of: dict, times: int = 1):
    for h in HEADS:
        to[h] += times * of[h]


def _totals(rows: list) -> dict:
    nothing = lambda: dict.fromkeys(HEADS, ZERO)  # noqa: E731
    per_2b, books, only_2b, lines, parts, per_2b_lines = nothing(), nothing(), nothing(), defaultdict(nothing), defaultdict(nothing), defaultdict(nothing)
    by_pk, brought_lines = {r.pk: r for r in rows}, defaultdict(nothing)
    open_ = 0
    for r in rows:
        mate = by_pk.get(r.partner_id)
        if of_this_statement(r) and available_per_2b(r):
            _add(per_2b, credit(r)), _add(per_2b_lines[line_of(r)], credit(r))
        if r.origin == TWOB and mate is not None:
            continue
        taken = claim(r)
        open_ += not r.availability
        _add(books if r.origin == BOOKS else only_2b, taken)
        _add(lines[line_of(r)], taken)
        theirs = r if r.origin == TWOB else mate
        now = theirs is not None and of_this_statement(theirs)
        given = credit(theirs) if now and available_per_2b(theirs) else nothing()
        if theirs is None:
            part = "books"
        elif not now:
            part = "brought"
        elif r.availability == NO:
            part = "no"
        elif r.availability == PENDING:
            part = "pending"
        elif not counts(r):
            part = "undecided"
        else:
            part = "differ" if available_per_2b(theirs) else "barred"
        _add(parts[part], given), _add(parts[part], taken, -1)
        if part in ("brought", "books"):
            _add(brought_lines[line_of(r)], taken)
    total = {h: books[h] + only_2b[h] for h in HEADS}
    return {"per_2b": per_2b, "books": books, "only_2b": only_2b, "total": total, "difference": {h: per_2b[h] - total[h] for h in HEADS}, "lines": {k: lines[k] for k in LINES}, "per_2b_lines": {k: per_2b_lines[k] for k in LINES},
            "not_in_2b_lines": {k: brought_lines[k] for k in LINES}, "parts": [{"key": k, "label": s, "values": parts[k]} for k, s in PARTS if any(parts[k].values())], "open": open_,
            "unanswered_books": sum(1 for r in rows if r.origin == BOOKS and not r.availability)}


# ---------------------------------------------------------------- into GSTR-3B

def result_for(ret: GstReturn) -> dict | None:
    """For the ITC schedule of a GSTR-3B: what its reconciliation gives. None: there is none yet, or it is not completed."""
    recon = once(("recon of", ret.pk or (ret.registration_id, ret.period_start)), lambda: GstReconciliation.objects.filter(registration=ret.registration_id, period_start=ret.period_start, period_end=ret.period_end).select_related("completed_by").first())
    if recon is None or recon.completed_at is None:
        return None
    return {"recon": recon, **totals(recon)}


@transaction.atomic
def complete(recon: GstReconciliation, done: bool = True) -> GstReconciliation:
    """From now on GSTR-3B has the result, also when something is changed here later. The return is opened if it is not there."""
    recon = _hold(recon)
    reg = recon.registration
    if done:
        if fetched(reg, recon.period) is None:
            raise BusinessRuleError("GSTR-2B has not been fetched yet.", code="not_fetched")
        registrations.open_return(reg, "GSTR3B", recon.period_end).hold_open()
    recon.completed_at, recon.completed_by = (timezone.now(), get_current_user()) if done else (None, None)
    recon.save()
    n = totals(recon)["total"]
    audit_event(recon, "gst_reconciled", f"{'Completed' if done else 'Taken back'}: net ITC after reconciliation {', '.join(f'{h.upper()} {n[h]:,.2f}' for h in HEADS)}")
    return recon


# ---------------------------------------------------------------- the rows of a view

STEPS = [
    ("partial", "Partially Matched", "Step 1: these rows match only in part. Correct the books, or ask the seller for an amendment. Fill 'ITC Availability' too."),
    ("twob", "2B only (Not in Books)", "Step 2: the books have no such invoice. Check it and fill 'ITC Availability'."),
    ("books", "Books only (Not in 2B)", "Step 3: GSTR-2B has no such invoice. Check it, correct it, or fill 'ITC Availability'."),
    ("matched", "Matched", "Step 4: these rows of the books match GSTR-2B. Check them and fill 'ITC Availability'."),
]
PAIRS = ("partial", "matched", "all", "notes")  # both sides of an invoice are shown, one below the other
STATUS_OF = {"partial": PARTLY, "twob": TWOB_ONLY, "books": BOOKS_ONLY, "matched": MATCHED}
VIEWS = [
    ("available", "ITC Available", "All rows whose credit is taken this month."),
    ("not_available", "ITC not Available", "Rows marked No: the credit is not taken, now or later."),
]
# the button that has a list of its own (DD-19), and what it opens with
FIRST = "all"
# what stands above the rows for each entry of that list
OTHERS_SAY = {
    "all_2b": "Every row of GSTR-2B.", "all_books": "Every row of the books, as they are kept here.", "all": "Every row of GSTR-2B and of the books. What belongs together stands together.",
    "register": "The purchases as they stand now: every row of the books, and the rows of GSTR-2B set to Yes. Take it out with the Excel icon and bring the client's account books up to date where needed.",
    "pending": "Rows marked Pending. They come again next month, until they are answered with Yes or No.",
}
TABLES = P_B2B, P_RC, P_NOTES = "P_B2B", "P_RC", "P_NOTES"  # the three tables of purchases, each a window of its own
NOTES = ("notes", "Credit / Debit notes received", "The notes of the suppliers, from GSTR-2B and from the books. A credit note makes the credit smaller, a debit note makes it larger.")


def others_list() -> list[tuple[str, str, str]]:
    return [(key, label, OTHERS_SAY.get(key, "")) for key, label in lists.pairs(lists.OTHERS)]


def known_views() -> tuple:
    return (*STATUS_OF, *(v for v, _, _ in (*VIEWS, *others_list(), NOTES)))


def table_of(row) -> str:
    """In which of the three tables a document is: the side that carries the decision says it. An import of goods and the credit
    of an input service distributor are with the ordinary purchases."""
    by = decides(row)
    return P_NOTES if is_note(row) or row.partner is not None and is_note(row.partner) else P_RC if by.reverse_charge else P_B2B


def is_note(row) -> bool:
    return row.doc_kind in matching.NOTES


def _in_view(row, view: str) -> bool:
    if view in STATUS_OF:
        return row.status == STATUS_OF[view]
    if view == "all":
        return True
    if view == NOTES[0]:
        return table_of(row) == P_NOTES
    if view in ("all_2b", "all_books"):
        return row.origin == (TWOB if view == "all_2b" else BOOKS)
    if decides(row) is not row:
        return False
    if view == "available":
        return counts(row)
    if view == "not_available":
        return row.availability == NO
    if view == "pending":
        return row.availability == PENDING
    if view == "register":
        return not row.of_before if row.origin == BOOKS else counts(row)
    return False


def rows_of(recon: GstReconciliation, view: str, rows: list | None = None) -> list[GstReconRow]:
    """In pairs where there are two sides: the row of GSTR-2B, and that of the books right below it."""
    if view not in known_views():
        raise BusinessRuleError(f"There is no view '{view}'.")
    everything = _rows(recon) if rows is None else rows
    found = [r for r in everything if _in_view(r, view)]
    if view not in PAIRS:
        return found
    return [x for r in found if r.origin == BOOKS or r.partner is None for x in ([r.partner, r] if r.partner else [r])]


def _rows(recon) -> list[GstReconRow]:
    """All of them, each with the one on its other side. of_before: a purchase in the books of an earlier period, here because its
    credit was left pending there."""
    rows = list(recon.rows.all())
    by_pk = {r.pk: r for r in rows}
    came = [r.document_id for r in rows if r.origin == BOOKS and r.pending_from and r.document_id]
    own = set(GstInwardDocument.objects.filter(pk__in=came, period_start__gte=recon.period_start, period_end__lte=recon.period_end).values_list("pk", flat=True)) if came else set()
    for r in rows:
        r.partner = r.mate = by_pk.get(r.partner_id)
        r.recon = recon
        r.of_before = r.pending_from is not None and r.document_id not in own
    return rows


def elsewhere(reg, rows: list[GstReconRow], period: Period) -> dict[int, str]:
    """Invoices that are in the purchases of another period too: their credit must not be taken twice."""
    numbers = {r.doc_no for r in rows}
    if not numbers:
        return {}
    found = defaultdict(list)
    D = GstInwardDocument
    for d in D.objects.filter(registration=reg, source=D.BOOKS, supplier_gstin__in={r.supplier_gstin for r in rows}).filter(Q(period_end__lt=period.start) | Q(period_start__gt=period.end)):
        found[_side_key(d)].append(d)
    taken = {r.document_id: r for r in GstReconRow.objects.filter(document__in=[d.pk for of in found.values() for d in of], recon__registration=reg).exclude(recon__period_start=period.start).select_related("recon")}
    out = {}
    for r in rows:
        for d in found.get(_side_key(r), ()):
            if d.pk == r.document_id:
                continue
            there = taken.get(d.pk)
            what = "See that its credit was not taken there" if there is None else "Its credit was taken there" if counts(there) else f"Marked {lists.said(lists.ITC, there.availability)} there" if there.availability else "Not counted there"
            out[r.pk] = f"Also in the purchases of {d.period.label}. {what}."
            break
    return out


def _side_key(d) -> tuple:
    from .periods import year_start
    return (d.supplier_gstin, matching.bare(d.doc_no), year_start(d.doc_date), d.doc_kind == matching.CREDIT_NOTE)
