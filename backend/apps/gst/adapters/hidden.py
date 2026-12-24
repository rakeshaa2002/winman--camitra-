"""
The GST portal's own addresses, with a captcha as the only thing a person sees.

The order of things is here: ask for the captcha, sign in with the letters the person typed, then work in that session.
The calls themselves are in a client class named in CAMITRA_GST_DIRECT_CLIENT ("package.module.Class"). None is included:
those addresses are not published, change without notice, and nothing here could be tried without a real login. The e-Invoice
portal goes the same way and asks for a second code after the password (SMS, Sandes or NIC-GST-Shield).
"""
from __future__ import annotations

from django.conf import settings
from django.utils.module_loading import import_string

from ..models import EINVOICE_PORTAL, GST_PORTAL, HIDDEN
from . import Adapter, Answer, Challenge, Job, Profile, SignedIn


class Hidden(Adapter):
    code = HIDDEN
    portals = (GST_PORTAL, EINVOICE_PORTAL)

    def __init__(self):
        self.client = import_string(settings.CAMITRA_GST_DIRECT_CLIENT)() if settings.CAMITRA_GST_DIRECT_CLIENT else None
        self.reads = tuple(getattr(self.client, "reads", ()))

    def why_not(self) -> str:
        return "" if self.client else "This installation cannot reach the GST portal directly. Upload and download the files on the portal yourself, or use a GST Suvidha Provider."

    def sign_in(self, login) -> SignedIn | Challenge:
        picture, kept = self.client.captcha(login)
        return Challenge("Type the letters in the picture.", kept, picture)

    def answer(self, login, kept: dict, code: str) -> SignedIn | Challenge:
        return self.client.sign_in(login, kept, code)

    def upload(self, login, kept, job: Job, rows) -> Answer:
        return self.client.upload(login, kept, job, rows)

    def ask(self, login, kept, job: Job) -> Answer:
        return self.client.ask(login, kept, job)

    def look(self, login, kept, job: Job, reference, direction) -> Answer:
        return self.client.look(login, kept, job, reference, direction)

    def ask_error_report(self, login, kept, job: Job, reference) -> Answer:
        return self.client.ask_error_report(login, kept, job, reference)

    def error_report(self, login, kept, job: Job, reference) -> Answer:
        return self.client.error_report(login, kept, job, reference)

    def profile(self, login, kept) -> Profile:
        return self.client.profile(login, kept)
