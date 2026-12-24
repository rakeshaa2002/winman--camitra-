"""
While a screen is put together nothing is changed, so what was read once need not be read again.

  with reading():            # around code that only reads
      once(key, make)        # make() the first time, the same answer after that

Outside of such a block once() always reads afresh.
"""
from contextlib import contextmanager
from contextvars import ContextVar

_held: ContextVar[dict | None] = ContextVar("gst_reading", default=None)


@contextmanager
def reading():
    token = _held.set({})
    try:
        yield
    finally:
        _held.reset(token)


def is_reading() -> bool:
    return _held.get() is not None


def once(key, make):
    held = _held.get()
    if held is None:
        return make()
    if key not in held:
        held[key] = make()
    return held[key]
