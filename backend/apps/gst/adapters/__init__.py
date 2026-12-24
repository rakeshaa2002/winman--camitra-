"""
The ways to the GST portal, behind one interface. services.py knows only what is here, never which way is used.

  Adapter     what a way can be asked to do. gsp.py and hidden.py are the two that exist
  Challenge   signing in needs a person: a captcha, or a code sent to a phone. The work waits and goes on when it is given
  Answer      what the portal said about a request, in the portal's own six states

An adapter never sees the database, and what it must keep between two calls goes into a dict that is stored sealed.
Errors: PortalError is shown to the preparer, so it never contains a password, a code or a token.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from django.conf import settings
from django.utils.module_loading import import_string

from ..models import BY_HAND, GSP, HIDDEN, TRANSPORTS


class PortalError(Exception):
    """Something the preparer should read: wrong password, portal down, form not open."""


class SignInOver(PortalError):
    """The session is not valid any more. A new one is needed; the work itself was not refused."""


class NotSure(PortalError):
    """The line broke while something was being sent: the portal may or may not have it."""


@dataclass
class Challenge:
    asked_for: str  # in words, for the person
    kept: dict = field(default_factory=dict, repr=False)
    picture: str = ""
    expires_at: dt.datetime | None = None


@dataclass
class SignedIn:
    kept: dict = field(default_factory=dict, repr=False)
    expires_at: dt.datetime | None = None


@dataclass
class Job:
    form: str
    portal_code: str  # month and year the portal files it under
    gstin: str
    dataset: str = "MAIN"


@dataclass
class Failure:
    message: str
    table: str = ""
    key: str = ""  # PortalRow.key_text of the row it is about; blank: about none in particular


@dataclass
class Answer:
    status: str
    reference: str = ""
    document: dict | None = None  # the file asked for, or the error report
    failures: list[Failure] = field(default_factory=list)
    nothing_taken: bool = False  # the portal refused the whole upload
    note: str = ""
    file: bytes | None = None  # the error report as the portal serves it (a zip), when the adapter did not unpack it
    file_name: str = ""


@dataclass
class Profile:
    """What the portal's own pages say about a taxpayer."""
    types: list[tuple] = field(default_factory=list)  # (tax payer type, composition category, from)
    schemes: list[tuple] = field(default_factory=list)  # (scheme, from)
    turnovers: list[tuple] = field(default_factory=list)  # (financial year, AGGREGATE or STATE, amount)


class Adapter:
    code = ""
    portals: tuple[str, ...] = ()
    needs_person = True  # signing in cannot be done by the scheduled check
    by_hand = False  # True: nothing is sent from here. A person carries the file to the portal and the answer back
    reads: tuple[str, ...] = ()  # forms of which it can fetch every row, in the layout of the portal's own file

    def why_not(self) -> str:
        """Why it cannot be used on this installation, or ''."""
        return ""

    def credential(self, portal: str) -> str:
        """Which saved login it signs in with."""
        return portal

    def sign_in(self, login) -> SignedIn | Challenge:
        raise NotImplementedError

    def answer(self, login, kept: dict, code: str) -> SignedIn | Challenge:
        """The person gave the code. A Challenge again means: wrong or too late, here is a new one."""
        raise NotImplementedError

    def upload(self, login, kept: dict, job: Job, rows: list[dict]) -> Answer:
        raise NotImplementedError

    def ask(self, login, kept: dict, job: Job) -> Answer:
        """Asks for a dataset. The answer has the document, or a reference to collect it by."""
        raise NotImplementedError

    def look(self, login, kept: dict, job: Job, reference: str, direction: str) -> Answer:
        """How far a request is."""
        raise NotImplementedError

    def ask_error_report(self, login, kept: dict, job: Job, reference: str) -> Answer:
        raise NotImplementedError

    def error_report(self, login, kept: dict, job: Job, reference: str) -> Answer:
        raise NotImplementedError

    def profile(self, login, kept: dict) -> Profile:
        raise NotImplementedError


class NotBuilt(Adapter):
    def __init__(self, name: str):
        self.name = name

    def why_not(self) -> str:
        return f"'{self.name}' is not built. Choose another way to the portal in the GST settings."


def adapter(transport: str) -> Adapter:
    if transport == GSP:
        return import_string(settings.CAMITRA_GSP_ADAPTER)()
    if transport == HIDDEN:
        from .hidden import Hidden
        return Hidden()
    if transport == BY_HAND:
        from .by_hand import ByHand
        return ByHand()
    return NotBuilt(dict(TRANSPORTS)[transport])
