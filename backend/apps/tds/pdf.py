"""The words of a PDF that was downloaded from a portal, page by page."""
from __future__ import annotations

import io

from apps.imports.staging import Unreadable

MOST_PAGES = 200


def pages(name: str, raw: bytes) -> list[str]:
    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            out = [p.extract_text() or "" for p in pdf.pages[:MOST_PAGES]]
    except Exception as exc:
        raise Unreadable(f"{name}: this PDF cannot be opened ({type(exc).__name__}). If it has a password, save it without one.") from exc
    if not any(p.strip() for p in out):
        raise Unreadable(f"{name}: this is a scan or a photo, and nothing can be read from it. Take the PDF from the portal.")
    return out
