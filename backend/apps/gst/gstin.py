"""GSTIN: two digits of the state, the PAN, the number of the registration, Z, and a check character."""
from __future__ import annotations

import re

GSTIN_RE = re.compile(r"^([0-9]{2})([A-Z]{5}[0-9]{4}[A-Z])([1-9A-Z])Z([0-9A-Z])$")
OPERATOR_RE = re.compile(r"^([0-9]{2})([A-Z]{5}[0-9]{4}[A-Z])([1-9A-Z])[CZ]([0-9A-Z])$")  # collects tax (TCS): C instead of Z
UIN_RE = re.compile(r"^([0-9]{2})[0-9]{2}[A-Z]{3}[0-9]{5}[UO]N[0-9A-Z]$")  # embassies and bodies of the United Nations: state, year, country, number
SYMBOLS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def normalise(value: str) -> str:
    return re.sub(r"\s", "", value or "").upper()


def check_character(first: str) -> str:
    """Of the characters before it: every second one doubled, each product folded in base 36, the sum completed to a multiple."""
    total = 0
    for i, ch in enumerate(first):
        product = SYMBOLS.index(ch) * (1 + i % 2)
        total += product // len(SYMBOLS) + product % len(SYMBOLS)
    return SYMBOLS[-total % len(SYMBOLS)]


def is_uin(value: str) -> bool:
    """The number of an embassy or a body of the United Nations, which buys with it as others do with a GSTIN."""
    return bool(UIN_RE.match(value or ""))


def problem(value: str, operator: bool = False, customer: bool = False) -> str:
    """Why it cannot be a GSTIN, or ''. operator: of an e-commerce operator, which has one of another kind. customer: a UIN
    will do as well; its last character is not checked, because its rule is not published."""
    if customer and is_uin(value):
        return ""
    if not (OPERATOR_RE if operator else GSTIN_RE).match(value):
        return f"'{value}' is not a GSTIN: 2 digits of the state, the PAN, one character, Z and a check character."
    if check_character(value[:-1]) != value[-1]:
        return f"GSTIN {value}: the last character does not fit the others. Check it for a typing error."
    return ""


def state_of(value: str) -> str:
    return value[:2]


def pan_of(value: str) -> str:
    return GSTIN_RE.match(value).group(2)
