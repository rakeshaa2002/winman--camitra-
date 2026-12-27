"""Who may do what in TDS work, and what is shown of a PAN or TAN. Checked here on the server for every address of the API."""
from __future__ import annotations

from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.core.reading import law as held
from apps.core.views import require_firm

from .models import TdsRight, masked

__all__ = ["can", "masked", "need", "of", "reveal", "table"]


def table(firm_id) -> dict:
    def read():
        rows = {(r.role, r.right): r.allowed for r in TdsRight.objects.filter(firm=None)}
        rows.update({(r.role, r.right): r.allowed for r in TdsRight.objects.filter(firm_id=firm_id)})
        return rows
    return held(("tds rights", firm_id), read)


def can(user, right: str) -> bool:
    return bool(user.firm_id) and (user.is_superuser or table(user.firm_id).get((user.role, right), False))


def need(request, right: str = "VIEW"):
    """The user's firm, if they have the right."""
    firm = require_firm(request)
    if not can(request.user, right):
        raise BusinessRuleError(f"Your role does not have the right \"{dict(TdsRight.RIGHTS)[right]}\". A partner can give it under TDS, Rights.", code="no_right", status_code=403)
    return firm


def of(user) -> dict:
    return {right: can(user, right) for right, _ in TdsRight.RIGHTS}


def reveal(record, number: str, what: str) -> str:
    """The full number, with a line in the change log that says who looked at it. The number itself is not in the log."""
    audit_event(record, "revealed", f"{what} shown in full")
    return number
