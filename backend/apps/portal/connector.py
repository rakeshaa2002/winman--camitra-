"""
What the software asks of the portals, apart from how it is done.

A connector logs in to the e-filing portal, downloads the AIS and TIS from the compliance portal, crosses to TRACES in the
same session for Form 26AS, and logs out. None is included: the portal asks for a one-time password or a captcha on many
logins, which a person has to answer, and an untested robot on a client's tax account is not acceptable. Without one the
same button takes the files a person has downloaded. A connector is named in CAMITRA_PORTAL_CONNECTOR ("package.module.Class").
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from django.conf import settings
from django.utils.module_loading import import_string


class PortalError(Exception):
    """Something the preparer should read: wrong password, one-time password needed, portal down. Never put a password in it."""


@dataclass
class Fetched:
    files: dict[str, tuple[str, bytes]] = field(default_factory=dict)  # source -> (file name, contents)
    queued: dict[str, str] = field(default_factory=dict)  # source -> request number, to be collected later
    steps: list[str] = field(default_factory=list)  # what was done, in words
    logged_out: bool = False


class Connector:
    def fetch(self, username: str, password: str, ay: str, wanted: list[str]) -> Fetched:
        raise NotImplementedError

    def collect(self, username: str, password: str, ay: str, source: str, reference: str) -> tuple[str, bytes] | None:
        """The file of an earlier request, or None if the portal is not ready with it."""
        raise NotImplementedError

    def filing_statuses(self, username: str, password: str, ay: str, ack_no: str) -> list[tuple[str, dt.date, str]]:
        """What "View filed returns" shows for a return: (state of apps/filing/models.STATES, its date, a note), oldest first."""
        raise NotImplementedError


def connector() -> Connector | None:
    return import_string(settings.CAMITRA_PORTAL_CONNECTOR)() if settings.CAMITRA_PORTAL_CONNECTOR else None
