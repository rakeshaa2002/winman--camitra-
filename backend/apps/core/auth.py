import hashlib

from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from rest_framework.authentication import TokenAuthentication

from .context import set_current_user

TRIES, WAIT = 10, 15 * 60  # logins with one name, in so many seconds


def _count_of(username) -> str:
    return "login-tries-" + hashlib.sha256(str(username or "").lower().encode()).hexdigest()


def tried_too_often(username) -> bool:
    return cache.get(_count_of(username), 0) > TRIES


class GuessLimit:
    """First in line at every login of a public site, the page's and that of /admin/: a password cannot be found by trying.
    Counted in the memory of the server, so a restart begins again."""

    def authenticate(self, request, username=None, **credentials):
        cache.add(_count_of(username), 0, WAIT)
        cache.incr(_count_of(username))
        if tried_too_often(username):
            raise PermissionDenied


class AuditedTokenAuthentication(TokenAuthentication):
    """Token authentication that also records the user for created_by/updated_by and the audit log."""

    keyword = "Token"

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is not None:
            set_current_user(result[0])
        return result
