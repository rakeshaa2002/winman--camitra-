"""Identity number checks used by the client master, employer blocks and imports."""
import re

from . import statuses

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
TAN_RE = re.compile(r"^[A-Z]{4}[0-9]{5}[A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")

# Fourth character of a PAN: the holder's status (CBDT PAN structure).
PAN_HOLDER_TYPES = {
    "P": "Individual",
    "H": "Hindu Undivided Family",
    "C": "Company",
    "F": "Firm / LLP",
    "A": "Association of Persons",
    "T": "Trust",
    "B": "Body of Individuals",
    "L": "Local Authority",
    "J": "Artificial Juridical Person",
    "G": "Government",
}


def normalise_pan(value: str) -> str:
    return (value or "").strip().upper()


def is_valid_pan(value: str) -> bool:
    return bool(PAN_RE.match(normalise_pan(value)))


def is_valid_tan(value: str) -> bool:
    return bool(TAN_RE.match((value or "").strip().upper()))


def pan_warnings(pan: str, name: str = "", assessee_status: str = statuses.INDIVIDUAL) -> list[str]:
    """Soft checks: never block, only warn."""
    pan = normalise_pan(pan)
    out = []
    if not PAN_RE.match(pan):
        return out
    holder = pan[3]
    if holder not in statuses.TABLE[assessee_status].pan:
        kind = PAN_HOLDER_TYPES.get(holder, "unknown type")
        whose = statuses.WITH_ARTICLE[assessee_status]
        out.append(f"PAN 4th character is '{holder}' ({kind}); the PAN of {whose} has {statuses.pan_letters(assessee_status)}. Check the PAN.")
    words = [w for w in re.split(r"[^A-Za-z]+", name or "") if w]
    if holder == "P" and words:
        # 5th character is the first letter of the surname; names are written either way round in India.
        initials = {words[0][0].upper(), words[-1][0].upper()}
        if pan[4] not in initials:
            out.append(f"PAN 5th character '{pan[4]}' does not match the first letter of the first or last name.")
    return out


# Verhoeff checksum (Aadhaar's last digit).
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def is_valid_aadhaar(value: str) -> bool:
    digits = re.sub(r"\s", "", value or "")
    if not re.fullmatch(r"[2-9][0-9]{11}", digits):
        return False
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def mask_aadhaar(value: str) -> str:
    digits = re.sub(r"\s", "", value or "")
    return "XXXX XXXX " + digits[-4:]
