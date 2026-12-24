from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler, set_rollback


class BusinessRuleError(Exception):
    """A request that the tax rules or the workflow do not allow. Shown to the user as is."""

    def __init__(self, message, code="invalid", status_code=400, details=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


def exception_handler(exc, context):
    if isinstance(exc, BusinessRuleError):
        set_rollback()
        return Response({"detail": exc.message, "code": exc.code, **exc.details}, status=exc.status_code)
    if isinstance(exc, DjangoValidationError):
        set_rollback()
        detail = exc.message_dict if hasattr(exc, "error_dict") else {"detail": exc.messages}
        return Response(detail, status=status.HTTP_400_BAD_REQUEST)
    return drf_handler(exc, context)
