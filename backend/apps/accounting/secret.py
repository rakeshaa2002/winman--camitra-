"""Bank account numbers (brief, Q4): kept encrypted, shown in full only to who has the right, and each look is written down."""
from __future__ import annotations

from cryptography.fernet import InvalidToken

from apps.core.exceptions import BusinessRuleError
from apps.portal import vault

MARK = "enc:"


def seal(text: str) -> str:
    text = str(text or "").strip()
    if not text or text.startswith(MARK):
        return text
    if not vault.ready():
        raise BusinessRuleError("A bank account number is kept encrypted, and this server has no key for it yet (CAMITRA_CREDENTIAL_KEY). Ask the person who runs the server.", code="no_key")
    return MARK + vault._box().encrypt(text.encode()).decode()


def full(text: str) -> str:
    text = str(text or "")
    if not text.startswith(MARK):
        return text
    try:
        return vault._box().decrypt(text[len(MARK):].encode()).decode()
    except InvalidToken:
        return ""


def masked(text: str) -> str:
    t = full(text)
    return "X" * max(len(t) - 4, 0) + t[-4:] if t else ""
