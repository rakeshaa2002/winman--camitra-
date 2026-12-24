"""Who is making the current change. Set by authentication, read by BaseModel.save() for created_by/updated_by
and the audit log. A context variable, so it is per request thread and per test."""
from contextvars import ContextVar

_current_user: ContextVar = ContextVar("camitra_current_user", default=None)


def get_current_user():
    return _current_user.get()


def set_current_user(user):
    return _current_user.set(user if (user is not None and user.is_authenticated) else None)


def reset_current_user(token):
    _current_user.reset(token)


class acting_as:
    """with acting_as(user): ... -- for management commands and tests."""

    def __init__(self, user):
        self.user = user
        self.token = None

    def __enter__(self):
        self.token = _current_user.set(self.user)
        return self.user

    def __exit__(self, *exc):
        _current_user.reset(self.token)
