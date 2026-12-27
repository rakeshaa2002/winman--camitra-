"""
The Invoice Management System of the portal (IMS): what suppliers declared is accepted, rejected or kept pending before the
portal makes GSTR-2B of it.

  act()         an answer for one document or for many. Nothing is ever answered by itself: suggest() only proposes
  bring()       what was left pending in the period before
  out_of_date() GSTR-2B is older than the last answer: it has to be made and fetched again before GSTR-3B
  sent()        the answers are on the portal now. Whoever uploads the file there says so here
  tell_recon()  the reconciliation shows what was answered

WHAT NO ANSWER MEANS
  A document without one counts as accepted when GSTR-2B is made. A bill of entry cannot be rejected. A credit note can wait for
  one period only and then counts as accepted; an invoice can wait until its credit is lost for good (s.16(4)).
  Whoever accepts a credit note says how much credit is given back for it: less than its tax, if less had been taken.

The client's own documents, with the answers of the customers, are in ims_issued.py. Everything here is from the advisories and
the help pages of the portal and waits for a CA: README, "Invoice Management System".
"""
from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.core.context import get_current_user
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, audit_event

from . import matching, reconcile, registrations, rules, settings
from .models import BOOKS, DETAILS, MATCHED, PARTLY, TWOB, GstImsDocument, GstInwardDocument, GstReconciliation, GstReconRow, GstRegistration, GstSupplier
from .periods import MONTHS_IN_YEAR, Period, day_of, month_start, year_start
from .sums import HEADS, ZERO

Doc = GstImsDocument
ACCEPT, REJECT, PENDING, NO_ACTION = Doc.ACCEPT, Doc.REJECT, Doc.PENDING, ""
SAID = {**dict(Doc.ACTIONS), NO_ACTION: "No action"}
DONE = {ACCEPT: "Accepted", REJECT: "Rejected", PENDING: "Kept pending", NO_ACTION: "No action"}
REVIEW = "REVIEW"
ONE_DAY = dt.timedelta(days=1)
REMARK = Doc._meta.get_field("remarks").max_length
CENT = Decimal("0.01")
SAVED = ["action", "acted_at", "acted_by", "remarks", *Doc.REDUCE, "on_portal", "updated_at", "updated_by"]


# ---------------------------------------------------------------- the period and its days

def in_use(period: Period) -> bool:
    return rules.applies("ims", period.start)


def refuse_unused(period: Period):
    if not in_use(period):
        first = rules.since("ims")
        raise BusinessRuleError(f"The Invoice Management System begins with the tax period {first:%B %Y}." if first else "There is no Invoice Management System for this period.", code="not_in_use")


def draft_day(period: Period) -> dt.date:
    """The day on which the portal drafts GSTR-2B of the period."""
    return day_of(month_start(period.end, 1), int(rules.value("ims_draft_day", period.end)))


def next_period(period: Period) -> Period:
    return Period.containing(period.type, period.end + ONE_DAY)


def credit_until(day: dt.date) -> dt.date:
    """s.16(4): the last day for taking the credit of a document of this day."""
    after = month_start(year_start(day), MONTHS_IN_YEAR)
    return month_start(after, int(rules.value("next_year_filed_months", day))) - ONE_DAY


def last_day_to_answer(reg, period: Period) -> dt.date | None:
    """When GSTR-3B of the period is due: until then what came over pending has to be answered."""
    return next((d.due_date for d in registrations.dues(reg, period.start, period.end) if d.form == "GSTR3B" and d.period == period), None)


# ---------------------------------------------------------------- what can be answered

def lowers(row: Doc) -> bool:
    """A document that makes the credit smaller: a credit note, or an amendment the portal treats like one."""
    return row.doc_kind == Doc.CN or bool(row.portal.get("can_reduce"))


def asks_reduction(row: Doc) -> bool:
    """Whether accepting it asks how much credit is given back."""
    return lowers(row) and not row.reduction_blocked and rules.applies("ims_reduction", row.period_start)


def why_not(row: Doc, action: str) -> str:
    """Why this answer is not possible for this document, or ''."""
    if action == REJECT and row.doc_kind == Doc.BOE:
        return "A bill of entry cannot be rejected: accept it, or leave it pending."
    if action != PENDING:
        return ""
    if row.pending_blocked:
        return "The portal does not let this document be left pending."
    if lowers(row):
        most = int(rules.value("ims_note_pending_periods", row.period_start))
        if row.pending_times >= most:
            what = "A credit note" if row.doc_kind == Doc.CN else "This amendment"
            if not most:
                return f"{what} cannot be left pending: accept or reject it."
            return f"{what} can be left pending for one tax period only, and it was in {since(row)}. Accept or reject it now."
    elif row.doc_kind != Doc.BOE and draft_day(row.period) > (last := credit_until(row.doc_date)):
        return f"Its credit can be taken until {last:%d-%m-%Y} only (s.16(4)). It cannot wait any longer."
    return ""


def since(row: Doc) -> str:
    """The period in which it was left pending first."""
    return Period.containing(row.pending_from_type or row.period_type, row.pending_from).label if row.pending_from else ""


def warning_of(row: Doc) -> str:
    """What is allowed and still a mistake: an invoice that waits for a GSTR-2B which comes too late for its credit."""
    if row.action != PENDING or lowers(row) or row.doc_kind == Doc.BOE:
        return ""
    last, made = credit_until(row.doc_date), draft_day(next_period(row.period))
    return f"The credit is lost if it stays pending: the next GSTR-2B is made on {made:%d-%m-%Y}, and the credit can be taken until {last:%d-%m-%Y} only (s.16(4))." if made > last else ""


# ---------------------------------------------------------------- the answer, here and on the portal

def tax_of(row: Doc) -> dict[str, Decimal]:
    return {h: getattr(row, h) for h in HEADS}


def reduction(row: Doc) -> dict[str, Decimal] | None:
    """The credit that is given back for it. None: that was not asked."""
    held = {h: getattr(row, f"reduce_{h}") for h in HEADS}
    return None if all(v is None for v in held.values()) else {h: v or ZERO for h, v in held.items()}


def answer_of(row: Doc) -> dict:
    """The answer in the form it is compared in and kept as on_portal."""
    back = reduction(row)
    return {"action": row.action, "remarks": row.remarks if row.action else "", "reduce": None if back is None else [f"{v:.2f}" for v in back.values()]}


def unsent(row: Doc) -> bool:
    """The portal has another answer than this one. A credit note that came over pending and has no answer yet has nothing to send."""
    there = row.on_portal or {"action": NO_ACTION, "remarks": "", "reduce": None}
    if not row.action and row.pending_times and there.get("action") == PENDING:
        return False
    return row.side == Doc.IN and answer_of(row) != there


def rows_of(reg: GstRegistration, period: Period, side: str = Doc.IN):
    return Doc.objects.filter(registration=reg, side=side, period_start=period.start, period_end=period.end)


def said(row: Doc) -> str:
    return f"{row.doc_no} of {row.party_name or row.party_gstin or 'an import'}"


def names(rows: Iterable[Doc]) -> str:
    found = [said(r) for r in rows]
    return ", ".join(found[:8]) + (f" and {len(found) - 8} more" if len(found) > 8 else "")


def hold(reg: GstRegistration, period: Period):
    """The answers count in GSTR-2B and so in GSTR-3B: once that is filed they stay. One that was checked is data again."""
    refuse_unused(period)
    GstRegistration.objects.select_for_update().get(pk=reg.pk)  # two at once: one after the other
    lock = reconcile.lock_of(reg, period)
    if lock:
        raise BusinessRuleError(lock["reason"], code="locked", details={"lock": lock})
    ret = reconcile.return_for(reg, period)
    if ret:
        ret.hold_open()


def save(rows: list[Doc], was: dict[int, dict], fields: Iterable[str] = SAVED, note: str = ""):
    """Many at once, with the entry in the log that save() writes for each field. was: _audit_snapshot() of each before."""
    user, now = get_current_user(), timezone.now()
    for r in rows:
        r.updated_at, r.updated_by = now, user or r.updated_by
    Doc.objects.bulk_update(rows, list(fields), batch_size=300)
    entries = [e for r in rows for e in r._audit_entries(was[r.pk], False, user) if e.field not in ("updated_by_id", "updated_at", "acted_by_id")]
    for e in entries:
        e.note = note
    AuditLog.objects.bulk_create(entries, batch_size=1000)


def _amount(value, name: str) -> Decimal:
    try:
        n = Decimal(str(value).replace(",", "").strip() or "0").quantize(CENT)
    except InvalidOperation:
        raise BusinessRuleError(f"{name}: this is not an amount.") from None
    if not n.is_finite():
        raise BusinessRuleError(f"{name}: this is not an amount.")
    return n


def _given_back(row: Doc, given: dict) -> tuple[dict[str, Decimal], str]:
    """(credit given back by kind of tax, remark), checked. A blank amount is the whole tax of the note."""
    back = {}
    for h in HEADS:
        most, value = getattr(row, h), given.get(h)
        back[h] = most if value in (None, "") else _amount(value, matching.NAMES[h])
        if back[h] < 0 or back[h] > most:
            raise BusinessRuleError(f"{said(row)}: {matching.NAMES[h]} to give back is between nothing and Rs {rules.rupees(most)}, the tax of the note.")
    note = remark(given.get("remarks", row.remarks))
    if back != tax_of(row) and not note:
        raise BusinessRuleError(f"{said(row)}: less is given back than the tax of the note. Say why in the remark, for example that the credit was never taken.", code="ask_remark", details={"row": row.pk})
    return back, note


def remark(value) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > REMARK:
        raise BusinessRuleError(f"A remark has at most {REMARK} letters: that is what the portal takes.")
    return text


def ask_of(row: Doc) -> dict:
    """What the window about the credit to give back shows of a note."""
    back = reduction(row)
    return {"row": row.pk, "name": said(row), "doc_no": row.doc_no, "party_name": row.party_name or row.party_gstin, "tax": {h: f"{v:.2f}" for h, v in tax_of(row).items()},
            "reduce": None if back is None else {h: f"{v:.2f}" for h, v in back.items()}, "remarks": row.remarks}


@transaction.atomic
def act(reg: GstRegistration, period: Period, ids: Iterable[int], action: str, reduce: dict | None = None, remarks: str | None = None) -> dict:
    """One answer for these documents. For one document everything has to be right; of many, those for which the answer is not
    possible are left and named. reduce: {id: {igst, cgst, sgst, cess, remarks}}, for the credit notes among them that are accepted.
    Returns {"done": number, "left": [{name, why}]}."""
    if action not in SAID:
        raise BusinessRuleError("The answer is Accept, Reject, Pending or No action.")
    ids = list(dict.fromkeys(ids))
    hold(reg, period)
    rows = list(rows_of(reg, period).filter(pk__in=ids))
    if not rows or len(rows) < len(ids):
        raise BusinessRuleError("A document is not in this list any more. Open the page again.", status_code=404)
    left = [(r, why) for r in rows if (why := why_not(r, action))]
    if left and len(rows) == 1:
        raise BusinessRuleError(left[0][1], code="not_possible")
    out = {id(r) for r, _ in left}
    rows = [r for r in rows if id(r) not in out]
    given = {str(k): v for k, v in (reduce or {}).items() if isinstance(v, dict)}
    if action == ACCEPT:
        open_ = [r for r in rows if asks_reduction(r) and str(r.pk) not in given and (r.action != ACCEPT or reduction(r) is None)]
        if open_:
            raise BusinessRuleError("How much input credit is given back for the credit notes?", code="ask_reduction", details={"rows": [ask_of(r) for r in open_]})
    was, now, user = {r.pk: r._audit_snapshot() for r in rows}, timezone.now(), get_current_user()
    changed = []
    for r in rows:
        before = answer_of(r)
        note = r.remarks if remarks is None else remark(remarks)
        back = None
        if action == ACCEPT and asks_reduction(r):
            back, note = _given_back(r, given[str(r.pk)]) if str(r.pk) in given else (reduction(r), note)
        r.action, r.remarks = action, note if action else ""
        for h in HEADS:
            setattr(r, f"reduce_{h}", None if back is None else back[h])
        if answer_of(r) != before:
            r.acted_at, r.acted_by = now, user
            changed.append(r)
    for r in changed:
        if before_pending(was[r.pk]) and r.action != PENDING:
            _no_longer_pending(r)
    save(changed, was)
    tell(reg, period)
    return {"done": len(rows), "left": [{"name": said(r), "why": why} for r, why in left]}


def before_pending(snapshot: dict) -> bool:
    return snapshot.get("action") == PENDING


def _no_longer_pending(row: Doc):
    """It was answered in the period it came from: its copy in a later one goes, unless it was answered there."""
    for later in row.carried_to.all():
        if later.action not in (NO_ACTION, PENDING) or later.carried_to.exclude(action__in=(NO_ACTION, PENDING)).exists():
            raise BusinessRuleError(f"{said(row)} was left pending here and answered in {later.period.label}. Take that answer back first.", code="answered_later")
        _no_longer_pending(later)
        later.delete()


@transaction.atomic
def write_remark(reg: GstRegistration, period: Period, row_id: int, value) -> Doc:
    """The remark by itself. The supplier sees it, and it is in GSTR-2B."""
    hold(reg, period)
    row = rows_of(reg, period).filter(pk=row_id).first()
    if row is None:
        raise BusinessRuleError("This document is not in the list any more. Open the page again.", status_code=404)
    text = remark(value)
    if text and not row.action:
        raise BusinessRuleError("The portal takes a remark only with an answer. Choose the action first.", code="no_action")
    back = reduction(row)
    if not text and back is not None and back != tax_of(row):
        raise BusinessRuleError("Less credit is given back than the tax of the note: the remark that says why has to stay.")
    if text != row.remarks:
        was = {row.pk: row._audit_snapshot()}
        row.remarks, row.acted_at, row.acted_by = text, timezone.now(), get_current_user()
        save([row], was)
    return row


def tell(reg: GstRegistration, period: Period):
    recon = reconcile.find(reg, period)
    if recon:
        tell_recon(recon)


# ---------------------------------------------------------------- left pending in the period before

def before(reg: GstRegistration, period: Period):
    """The documents of the last period before this one that has any."""
    last = Doc.objects.filter(registration=reg, side=Doc.IN, period_end__lt=period.start).order_by("-period_end").first()
    return rows_of(reg, last.period) if last else Doc.objects.none()


def _key(row: Doc) -> tuple:
    return tuple(getattr(row, n) for n in Doc.KEY)


def not_here(reg: GstRegistration, period: Period) -> list[Doc]:
    """Documents left pending in the period before that are not in this one yet."""
    pending = list(before(reg, period).filter(action=PENDING)) if in_use(period) else []
    there = {_key(r) for r in rows_of(reg, period)} if pending else set()
    return [r for r in pending if _key(r) not in there]


def bring(reg: GstRegistration, period: Period, only_known: bool = False) -> int:
    """Takes over what was left pending, and tells those that are here already since when they wait. An invoice goes on waiting; a
    credit note has to be answered now. Inside a transaction. only_known: nothing new, because the file of the portal does not
    have it any more. Returns how many are new."""
    pending = list(before(reg, period).filter(action=PENDING))
    there, new = {_key(r): r for r in rows_of(reg, period)} if pending else {}, []
    for source in pending:
        since_ = {"pending_from": source.pending_from or source.period_end, "pending_from_type": source.pending_from_type or source.period_type, "pending_times": source.pending_times + 1, "brought_from": source}
        row = there.get(_key(source))
        if row is None and only_known:
            continue
        if row is None:
            row = Doc(registration=reg, side=Doc.IN, period_type=period.type, period_start=period.start, period_end=period.end, **{n: getattr(source, n) for n in (*Doc.KEY, *Doc.FACTS)}, supplier_filed=source.supplier_filed,
                      reduction_blocked=source.reduction_blocked, on_portal=source.on_portal, portal=source.portal, **since_)
            if not why_not(row, PENDING):
                row.action, row.remarks, row.acted_at, row.acted_by = PENDING, source.remarks, source.acted_at, source.acted_by
            new.append(row)
        elif row.brought_from_id is None:
            was = {row.pk: row._audit_snapshot()}
            for name, value in since_.items():
                setattr(row, name, value)
            if row.action == PENDING and why_not(row, PENDING):
                row.action, row.acted_at = NO_ACTION, None
            save([row], was, [*SAVED, *since_])
    Doc.add_together(new)
    return len(new)


@transaction.atomic
def bring_again(reg: GstRegistration, period: Period) -> int:
    hold(reg, period)
    n = bring(reg, period)
    tell(reg, period)
    return n


# ---------------------------------------------------------------- what the books say about it

def suggest(reg: GstRegistration, period: Period, rows: list[Doc]) -> dict[int, dict]:
    """{id: {action, why}}: Accept where the books have the same document, otherwise to be looked at. It only proposes. A purchase
    that was matched in the reconciliation of an earlier period is taken already and is not offered a second time."""
    if not rows:
        return {}
    taken = GstReconRow.objects.filter(recon__registration=reg, recon__period_end__lt=period.start, origin=BOOKS, partner__isnull=False).exclude(availability=PENDING).values("document")
    books = (GstInwardDocument.objects.filter(registration=reg, source=GstInwardDocument.BOOKS, period_end__lte=period.end, supplier_gstin__in={r.party_gstin for r in rows}).exclude(pk__in=taken).prefetch_related("lines"))
    ours = []
    for d in books:
        row = GstReconRow(origin=BOOKS)
        reconcile._take_facts(row, d)
        ours.append(row)
    theirs = {}
    for r in rows:
        row = _as_twob(r)
        theirs[id(row)] = r
        ours.append(row)
    matching.match(ours, Decimal(settings.tolerance(reg.firm_id, reg.client_id, reconcile.return_for(reg, period)).value))
    out = {}
    for row in ours:
        if id(row) not in theirs:
            continue
        if row.status == MATCHED:
            held = {"action": ACCEPT, "why": "The books have it with the same figures."}
        elif row.status == PARTLY:
            other = ", ".join(matching.NAMES.get(n, n) for n in row.differs)
            held = {"action": REVIEW, "why": f"In the books as {row.mate.doc_no}, but different in: {other}." if row.mismatch_reason == DETAILS else f"In the books with other amounts: {other}."}
        else:
            held = {"action": REVIEW, "why": "Not in the books."}
        out[theirs[id(row)].pk] = held
    return out


def _as_twob(r: Doc) -> GstReconRow:
    """The document as a line of GSTR-2B, for the comparison with the books."""
    return GstReconRow(origin=TWOB, doc_kind=Doc.INV if r.doc_kind == Doc.ECO else r.doc_kind, supplier_gstin=r.party_gstin, supplier_name=r.party_name, amended=r.amended, original_no=r.original_no, original_date=r.original_date,
                       doc_no=r.doc_no, doc_date=r.doc_date, place_of_supply=r.place_of_supply, invoice_value=r.invoice_value, **{n: getattr(r, n) for n in Doc.AMOUNTS})


# ---------------------------------------------------------------- GSTR-2B and GSTR-3B

def out_of_date(reg: GstRegistration, period: Period) -> str:
    """Why the GSTR-2B that is here is not the one the portal would make now, or ''. An answer that came with a file has no day."""
    if not in_use(period):
        return ""
    last = rows_of(reg, period).exclude(acted_at=None).order_by("-acted_at").values_list("acted_at", flat=True).first()
    there = reconcile.fetched(reg, period) if last else None
    if there is None:
        return ""
    day = timezone.localdate(last)
    made = dt.date.fromisoformat(there["made_on"]) if there["made_on"] else timezone.localdate(there["at"])
    if day <= made and last <= there["at"]:
        return ""
    return (f"GSTR-2B {period.label} is out of date: it was made on {made:%d-%m-%Y}, and an answer in the Invoice Management System was given on {day:%d-%m-%Y}. "
            "Put the answers on the portal, let it compute GSTR-2B again (Returns > IMS Dashboard > Compute GSTR-2B) and fetch it here before GSTR-3B.")


def not_sent(reg: GstRegistration, period: Period) -> int:
    return sum(unsent(r) for r in rows_of(reg, period)) if in_use(period) else 0


def counts(reg: GstRegistration, period: Period) -> dict | None:
    """For the line of GSTR-2B on the monthly screen. None: there is no IMS for this period."""
    if not in_use(period):
        return None
    rows = list(rows_of(reg, period))
    n = Counter(r.action for r in rows)
    return {"count": len(rows), "open": n[NO_ACTION], "accept": n[ACCEPT], "reject": n[REJECT], "pending": n[PENDING], "unsent": sum(unsent(r) for r in rows), "waiting": len(not_here(reg, period)), "out_of_date": out_of_date(reg, period),
            "draft_on": draft_day(period)}


def tell_recon(recon: GstReconciliation):
    """The answers, at the lines of GSTR-2B in the reconciliation. A line without a document here keeps what it has."""
    answers = {}
    for r in rows_of(recon.registration, recon.period):
        kind = Doc.INV if r.doc_kind == Doc.ECO else r.doc_kind
        answers[kind, r.party_gstin, matching.clean(r.doc_no), r.doc_date, r.amended] = (r.action, timezone.localdate(r.acted_at) if r.acted_at else None)
    if not answers:
        return
    changed = []
    for row in recon.rows.filter(origin=TWOB):
        found = answers.get((row.doc_kind, row.supplier_gstin, matching.clean(row.doc_no), row.doc_date, row.amended))
        if found and (row.upstream_action, row.upstream_action_on) != found:
            row.upstream_action, row.upstream_action_on = found
            changed.append(row)
    GstReconRow.objects.bulk_update(changed, ["upstream_action", "upstream_action_on"], batch_size=500)


# ---------------------------------------------------------------- what the portal has

@transaction.atomic
def sent(reg: GstRegistration, period: Period, day: dt.date) -> int:
    """The answers are on the portal since this day. It counts from the start of it: a GSTR-2B of that day has them."""
    hold(reg, period)
    if day > timezone.localdate():
        raise BusinessRuleError("This day has not come yet.")
    if day < period.start:
        raise BusinessRuleError(f"{day:%d-%m-%Y} is before {period.label}.")
    rows = [r for r in rows_of(reg, period) if unsent(r)]
    if not rows:
        raise BusinessRuleError("The portal has every answer already.", code="nothing_to_send")
    was = {r.pk: r._audit_snapshot() for r in rows}
    at = timezone.make_aware(dt.datetime.combine(day, dt.time.min))
    for r in rows:
        r.on_portal, r.acted_at = answer_of(r), at
    save(rows, was, note="Put on the portal by hand")
    audit_event(reg, "gst_ims", f"{period.label}: {len(rows)} answers recorded as on the portal since {day:%d-%m-%Y}")
    tell(reg, period)
    return len(rows)


def take_state(row: Doc, came: dict, replaced: bool, new: bool) -> str:
    """What the file of the portal says about the answer to a document. came: {on_portal, supplier_filed, pending_blocked, reduction_blocked, portal}.
    An answer given here that the portal does not have yet stays, unless the supplier has changed the document since: it was about
    other figures then. Returns what the preparer should know."""
    mine, there, was = answer_of(row), came["on_portal"], row.on_portal
    waiting = not new and unsent(row)
    row.on_portal, row.portal = there, came["portal"]
    row.supplier_filed, row.pending_blocked, row.reduction_blocked = came["supplier_filed"], came["pending_blocked"], came["reduction_blocked"]
    if waiting and not replaced or mine == there or not (waiting or new) and there == was:
        return ""
    if waiting:
        told = f"The supplier changed it after it was answered here ({DONE[mine['action']]}). The answer was taken back: look at it again."
    else:
        told = "" if new or there == was else f"Answered on the portal: {DONE[there['action']]}, before {DONE[mine['action']]}."
    row.action, row.remarks = there["action"], there["remarks"]
    back = there["reduce"] or [None] * len(HEADS)
    for h, v in zip(HEADS, back, strict=True):
        setattr(row, f"reduce_{h}", None if v is None else Decimal(v))
    row.acted_at, row.acted_by = None if new else timezone.now(), None
    if row.action == PENDING and row.pending_times and why_not(row, PENDING):
        row.action = NO_ACTION
    return told


def names_known(reg: GstRegistration, gstins: set[str]) -> dict[str, str]:
    """IMS has only the GSTIN of a supplier. The name is from the client's list, or from an earlier statement or purchase."""
    seen = dict(GstInwardDocument.objects.filter(registration__client=reg.client_id, supplier_gstin__in=gstins).exclude(supplier_name="").order_by("doc_date").values_list("supplier_gstin", "supplier_name"))
    return {**seen, **dict(GstSupplier.objects.filter(client=reg.client_id, gstin__in=gstins).exclude(name="").values_list("gstin", "name"))}
