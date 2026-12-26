from . import reading
from .context import reset_current_user, set_current_user


class CurrentUserMiddleware:
    """Session users (admin site) are known here; token users are set by AuditedTokenAuthentication."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        token = set_current_user(user if user is not None and user.is_authenticated else None)
        try:
            with reading.one_request():
                return self.get_response(request)
        finally:
            reset_current_user(token)
