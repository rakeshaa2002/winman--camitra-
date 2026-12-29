"""
Logins of the GST portals: sealed on the way in, opened only here, and never without a line in the log.

The key is that of the income tax portal passwords (CAMITRA_CREDENTIAL_KEY, apps/portal/vault.py). A login belongs to one
GSTIN on one portal: the e-Invoice portal has another password than the GST portal.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import dataclass, field

from cryptography.fernet import InvalidToken
from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.portal.vault import _box, ready  # noqa: F401  (ready: whether there is a key)

from . import preferences
from .models import GSP_PORTAL, PORTALS, GstCredential, GstCredentialUse, GstRegistration


@dataclass
class Login:
    username: str
    gstin: str
    state_code: str
    password: str = field(default="", repr=False)  # not in a traceback or a log


def seal(data) -> str:
    return _box().encrypt(json.dumps(data).encode()).decode()


def unseal(text: str):
    try:
        return json.loads(_box().decrypt(text.encode()))
    except InvalidToken:
        raise BusinessRuleError("What is saved cannot be opened with this installation's key. Type the password again.", code="no_key") from None


def save(reg: GstRegistration, portal: str, username: str, password: str) -> GstCredential:
    if portal not in dict(PORTALS):
        raise BusinessRuleError(f"'{portal}' is not a portal.")
    keeps = preferences.on(preferences.SAVE_PASSWORD, reg.firm_id, reg.client_id)
    if not username.strip() or not (password or portal == GSP_PORTAL or not keeps):  # a provider asks for the user name and a one-time password
        raise BusinessRuleError("Enter both the user name and the password.")
    cred = GstCredential.objects.filter(registration=reg, portal=portal).first() or GstCredential(registration=reg, portal=portal)
    cred.username, cred.sealed_secret = username.strip()[:60], seal(password) if password and keeps else ""
    cred.save()
    return cred


@contextmanager
def login(reg: GstRegistration, portal: str, user, purpose: str, period: str = ""):
    """The login for one use. The log line is committed before anything is opened, so that a session which fails half-way is
    on record too; for that reason this cannot run inside a larger transaction. How it ended is added when it is over."""
    cred = GstCredential.objects.filter(registration=reg, portal=portal).first()
    if cred is None:
        where = " Add the GST portal user name under GSTIN details." if portal == GSP_PORTAL else ""
        raise BusinessRuleError(f"No login is saved for {reg.gstin} on the {dict(PORTALS)[portal]}.{where}", code="no_credentials")
    if not cred.sealed_secret and portal != GSP_PORTAL:
        raise BusinessRuleError(f"The password for the {dict(PORTALS)[portal]} is not kept: the setting 'Auto-save password of GST website?' says No. Sign in on the portal yourself.", code="no_password")
    with transaction.atomic(durable=True):
        use = GstCredentialUse.objects.create(registration=reg, portal=portal, user=user, purpose=purpose[:200], period=period[:30])
    outcome = "Failed"
    try:
        given = Login(cred.username, reg.gstin, reg.state_code, unseal(cred.sealed_secret) if cred.sealed_secret else "")
        said = {"outcome": "Done"}
        yield given, said
        outcome = said["outcome"]
    except BusinessRuleError as exc:
        outcome = f"Failed: {exc.message}"
        raise
    finally:
        with transaction.atomic():
            use.ended(outcome)
