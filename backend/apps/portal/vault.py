"""
Passwords of the portal: sealed on the way in, opened only here, and never without a line in the log.

The key (CAMITRA_CREDENTIAL_KEY) lives in backend/.env, apart from the database, so a copy or a backup of the database
does not give the passwords away. `manage.py credential_key` makes one. If the key is lost, the passwords have to be typed again.
"""
from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client

from .models import CredentialUse, PortalCredential


def ready() -> bool:
    return bool(settings.CAMITRA_CREDENTIAL_KEY)


def _box() -> Fernet:
    if not ready():
        raise BusinessRuleError("Passwords cannot be stored yet: this installation has no credential key. Run 'python manage.py credential_key' on the server once.", code="no_key")
    return Fernet(settings.CAMITRA_CREDENTIAL_KEY.translate(str.maketrans("+/", "-_")).encode())  # a key made by a hosting company may use the other base64 alphabet


def save(client: Client, username: str, password: str) -> PortalCredential:
    if not username.strip() or not password:
        raise BusinessRuleError("Enter both the user ID and the password.")
    sealed = _box().encrypt(password.encode()).decode()
    cred = PortalCredential.objects.filter(client=client).first() or PortalCredential(client=client)
    cred.username, cred.sealed_password = username.strip()[:60], sealed
    cred.save()
    return cred


def open_for(client: Client, user, purpose: str) -> tuple[str, str]:
    """(user ID, password) for one use. The log line is committed before the password is opened, so that a session which
    fails half-way is on record too; for that reason this cannot run inside a larger transaction."""
    cred = PortalCredential.objects.filter(client=client).first()
    if cred is None:
        raise BusinessRuleError(f"No portal login is saved for {client.name}.", code="no_credentials")
    with transaction.atomic(durable=True):
        CredentialUse.objects.create(client=client, user=user, purpose=purpose[:200])
    try:
        return cred.username, _box().decrypt(cred.sealed_password.encode()).decode()
    except InvalidToken:
        raise BusinessRuleError("The saved password cannot be opened with this installation's key. Type it again.", code="no_key") from None
