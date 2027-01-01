"""Who may call the server at all."""
from rest_framework.permissions import IsAuthenticated

OUTSIDE = "outside"
OPEN = ("/api/accounting", "/api/auth/")


class OfTheFirm(IsAuthenticated):
    """Everybody of the firm. A login from outside it (a client, an auditor, timesheet staff) reaches the accounting part and nothing
    else; which books he sees there, apps/accounting/access.py decides."""

    def has_permission(self, request, view):
        return super().has_permission(request, view) and (getattr(request.user, "role", "") != OUTSIDE or request.path.startswith(OPEN))
