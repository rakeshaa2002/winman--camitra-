"""Which day it is. Everything in the income-tax part that depends on today asks here, so a test can say which day it means."""
from __future__ import annotations

import datetime as dt

from django.utils import timezone


def now() -> dt.datetime:
    return timezone.now()


def today() -> dt.date:
    return timezone.localdate(now())
