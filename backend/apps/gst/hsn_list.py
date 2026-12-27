"""
The HSN and SAC codes of the GST network, to be chosen from instead of typed.

data/hsn_sac.txt.gz is the network's own list (tutorial.gst.gov.in/downloads/HSN_SAC.xlsx, taken on 27-12-2026): one code and
its description on each line. A newer list takes the place of that file; nothing else changes. A code that is not in it is
warned about and not refused, because the network adds codes and this copy can be older.
"""
from __future__ import annotations

import gzip
import re
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).parent / "data" / "hsn_sac.txt.gz"
SHOWN = 50  # codes offered at a time
SHORT = 14  # letters below which a description says little by itself
SERVICES = "99"  # the chapter all services are in


@lru_cache(maxsize=1)
def codes() -> dict[str, str]:
    lines = gzip.decompress(FILE.read_bytes()).decode("utf-8").splitlines()
    return dict(line.split("\t", 1) for line in lines)


def said(code: str) -> str:
    """The description; with that of its heading before it where it says nothing by itself ("Other")."""
    own, heading = codes().get(code, ""), codes().get(code[:4], "")
    return f"{heading.rstrip('. ')}: {own}" if len(code) > 4 and heading and len(own) < SHORT else own


@lru_cache(maxsize=1)
def _searched() -> list[tuple[str, str]]:
    """(code, everything it is found by): its own words and those of its heading."""
    return [(code, f"{own} {codes().get(code[:4], '') if len(code) > 4 else ''}".lower()) for code, own in codes().items()]


def known(code: str) -> bool:
    return code in codes()


def warning(code: str) -> str:
    return "" if known(code) else f"HSN {code} is not in the list of the GST network. Choose it from the list, or check it on the portal."


def find(q: str, service: bool | None = None) -> dict:
    """Codes that begin with the digits, or whose description has every word. Shorter codes first, so a heading is above
    what is under it."""
    words = " ".join(str(q or "").lower().split())[:80].split()
    digits = "".join(words) if words and all(re.fullmatch(r"\d+", w) for w in words) else ""
    out = []
    for code, text in _searched():
        if service is not None and code.startswith(SERVICES) != service:
            continue
        if code.startswith(digits) if digits else all(w in text for w in words):
            out.append(code)
    first = words[0] if words and not digits else ""
    out.sort(key=lambda c: (bool(first) and not codes()[c].lower().startswith(first), len(c), c))
    return {"rows": [{"value": c, "label": said(c), "is_service": c.startswith(SERVICES)} for c in out[:SHOWN]], "more": len(out) > SHOWN}
