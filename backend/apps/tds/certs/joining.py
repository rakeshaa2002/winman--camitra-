"""Putting PDFs together, and seeing whether one is signed."""
from __future__ import annotations

import io

from apps.imports.staging import Unreadable

DEEP = 4  # how far the boxes of a form are nested, at most


def _open(raw: bytes):
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Unreadable("This PDF has a password. Save it without one.")
        len(reader.pages)
    except Unreadable:
        raise
    except Exception as exc:
        raise Unreadable(f"This PDF cannot be opened ({type(exc).__name__}).") from exc
    return reader


def _signatures(reader) -> list:
    form = reader.trailer["/Root"].get("/AcroForm")
    if form is None:
        return []
    out = []

    def look(boxes, deep, kind=None):
        for box in boxes:
            box = box.get_object()
            own = box.get("/FT", kind)
            if own == "/Sig" and "/V" in box:
                out.append(box["/V"].get_object())
            elif "/Kids" in box and deep:
                look(box["/Kids"], deep - 1, own)

    look(form.get_object().get("/Fields") or [], DEEP)
    return out


def signature(raw: bytes) -> str:
    """"": none. "whole": the last one goes over the whole file. "part": something was added after it was signed.
    Whose signature it is, and whether the certificate behind it is good, is not checked here: a PDF reader shows that."""
    found = _signatures(_open(raw))
    if not found:
        return ""
    end = 0
    for s in found:
        reach = [int(n) for n in s.get("/ByteRange") or []]
        end = max(end, sum(reach[-2:]) if len(reach) == 4 else 0)
    return "whole" if end >= len(raw.rstrip()) else "part"


def join(*files: bytes) -> bytes:
    """One PDF with all pages, in this order. The pages themselves are not touched."""
    from pypdf import PdfWriter
    out = PdfWriter()
    for raw in files:
        out.append(_open(raw), import_outline=False)
    held = io.BytesIO()
    out.write(held)
    return held.getvalue()
