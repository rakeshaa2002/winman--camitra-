"""
E-invoicing. Invoices reported to the e-invoice system are entered into GSTR-1 by the portal itself. They were never typed
here, so whoever enters them has them twice. The order is therefore: first fetch what the portal holds, then enter the rest.

And a change of such an invoice, once uploaded, takes its number (IRN) off on the portal without a word. So after an upload
the portal is read again and its answer is what is shown here (services.py, reread).
"""
from __future__ import annotations

from collections.abc import Iterable

from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event

from .models import GstReturn

FORMS = ("GSTR1", "IFF")
NOT_SALES = ("HSN", "DOC", "ECO", "IST", "INW", "")


def applies(ret: GstReturn) -> bool:
    since = ret.registration.einvoice_from
    return bool(since and ret.form in FORMS and ret.period_end >= since)


def to_fetch(ret: GstReturn) -> bool:
    """Whether the portal should be read before sales are entered: it was not yet, and nobody decided to go on without."""
    return applies(ret) and ret.portal_read_at is None and ret.typed_first_at is None


def fetched_first(ret: GstReturn, tables: Iterable[str], anyway: bool = False):
    """Called before sales are entered or imported. A warning, not a ban: with anyway=True it goes on, and that is on record."""
    if not to_fetch(ret) or all(t in NOT_SALES for t in tables):
        return
    if not anyway:
        raise BusinessRuleError(f"{ret.registration.gstin} is under e-invoicing, and what the portal holds for {ret.period.label} has not been fetched yet. Invoices with an IRN are in GSTR-1 already: the portal enters them by itself. "
                                "Fetch them first, then enter only what is missing. Entered again, they are there twice.", code="fetch_first", details={"return": ret.pk, "form": ret.form, "on": ret.period_end})
    if ret.pk:
        now = timezone.now()
        GstReturn.objects.filter(pk=ret.pk).update(typed_first_at=now)
        ret.typed_first_at = now
        audit_event(ret, "gst_typed_first", "Sales entered without fetching what the portal holds, although the GSTIN is under e-invoicing.", field="typed_first_at", new=now)


def warning(row) -> list[str]:
    """For a change of a row that has an IRN on the portal."""
    if getattr(row, "irn", "") and row.on_portal:
        return [f"{row.key_text.split(' / ')[0]} is an e-invoice (IRN {row.irn[:8]}...). When this change is uploaded, the portal takes the IRN off it. An e-invoice is corrected by a credit or debit note, or cancelled within the time allowed."]
    return []
