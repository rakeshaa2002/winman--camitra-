import logging
import re

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler, set_rollback


log = logging.getLogger(__name__)
NO_NUMBER = re.compile(r"^Field '\w+' expected a number but got (.*?)\.?$", re.S)  # what Django says when it is asked for the record with the id "abc"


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
    wrong = NO_NUMBER.match(str(exc)) if isinstance(exc, (ValueError, TypeError)) else None
    if wrong:  # an id in the address or in what was sent; kept in the log, in case it is the software that asked for it
        log.warning("No number: %s", exc, exc_info=exc)
        set_rollback()
        return Response({"detail": f"{wrong.group(1)[:60]} is not the number of a record.", "code": "invalid"}, status=status.HTTP_400_BAD_REQUEST)
    return drf_handler(exc, context)
