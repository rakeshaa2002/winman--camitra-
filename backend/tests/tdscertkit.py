"""Certificates for the tests of stage 8T.

NO REAL CERTIFICATE HAS BEEN SEEN. These have the words and rows such a certificate is known to have, and nothing of its look. Every PAN,
TAN and number is made up. A "signed" one has a signature field over the whole file and no real signature in it.
"""
import io

from tests.pdf_maker import make_pdf

RAVI, ASHA, BUILD = "ABCPR1234K", "ABCPA5678L", "AABCB1234K"
TAN = "BLRD12345E"


def paper(pan=RAVI, tax="2,000.00", *, paid=None, tan=TAN, form="131", since="01-Apr-2026", until="30-Jun-2026", challans=None, number="QWERTYU", part="", quarters=None, more=()):
    """One certificate as PDF. challans: [(amount, status)]."""
    rows = quarters or [("Q1", tax, paid or tax)]
    title = f"FORM NO. {form}" + (f", PART {part}" if part else "")
    lines = [title, "PART A" if part == "A" else "Certificate of tax deducted at source", f"Certificate No. {number}      Last updated on 05-Aug-2026",
             "Name and address of the deductor: DEMO WORKS PRIVATE LIMITED, BENGALURU", "PAN of the deductor     TAN of the deductor     PAN of the deductee", f"AAACD1234E     {tan}     {pan}",
             "Assessment Year     Period", f"2027-28     {since}     {until}", "Quarter   Receipt number   Tax deducted   Tax deposited"]
    lines += [f"{q}   QVABCDEF   {a}   {b}" for q, a, b in rows]
    lines += ["No.   Tax deposited   BSR code   Date   Challan serial number   Status"]
    lines += [f"{n}   {amount}   0510308   07-05-2026   0012{n}   {status}" for n, (amount, status) in enumerate(challans or [(tax, "F")], 1)]
    return make_pdf([*lines, *more])


def salary_a(pan, tax, year="2025-26", number="SALARYA", challans=None):
    """Part A of Form 16, as TRACES makes it."""
    a, b = year.split("-")
    return paper(pan, tax, form="16", part="A", number=number, since=f"01-Apr-{a}", until=f"31-Mar-20{b}", quarters=[("Q4", tax, tax)], challans=challans)


def sign(raw: bytes) -> bytes:
    """A signature field that says it goes over the whole file."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject
    w = PdfWriter()
    w.append(PdfReader(io.BytesIO(raw)))
    said = w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Sig"), NameObject("/Filter"): NameObject("/Adobe.PPKLite"), NameObject("/ByteRange"): ArrayObject([NumberObject(0), NumberObject(100), NumberObject(200), NumberObject(8888888)])}))
    box = w._add_object(DictionaryObject({NameObject("/FT"): NameObject("/Sig"), NameObject("/T"): TextStringObject("Signature1"), NameObject("/V"): said}))
    w._root_object[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): ArrayObject([box]), NameObject("/SigFlags"): NumberObject(3)})
    held = io.BytesIO()
    w.write(held)
    out = held.getvalue()
    assert out.count(b"8888888") == 1
    return out.replace(b"8888888", b"%07d" % (len(out) - 200))


def zipped(files: dict, password: str = "") -> bytes:
    import zipfile
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as z:
        for name, raw in files.items():
            z.writestr(name, raw)
    raw = held.getvalue()
    return _locked(raw, files, password) if password else raw


def _locked(raw, files, password):
    """The old ZIP password, which Python can open but not make: worked out here by the published method."""
    import struct
    import zlib
    table = [0] * 256
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        table[i] = c
    crc = lambda ch, c: (c >> 8) ^ table[(c ^ ch) & 255]
    body, listing = b"", b""
    for name, content in files.items():
        key = [0x12345678, 0x23456789, 0x34567890]

        def turn(ch):
            key[0] = crc(ch, key[0])
            key[1] = ((key[1] + (key[0] & 255)) * 134775813 + 1) & 0xFFFFFFFF
            key[2] = crc(key[1] >> 24, key[2])

        for ch in password.encode():
            turn(ch)
        total = zlib.crc32(content)
        out = bytearray()
        for ch in bytes(11) + bytes([total >> 24]) + content:
            k = key[2] | 2
            out.append(ch ^ (((k * (k ^ 1)) >> 8) & 255))
            turn(ch)
        n = name.encode()
        head = struct.pack("<HHHHHIIIHH", 20, 1, 0, 0, 33, total, len(out), len(content), len(n), 0)
        listing += b"PK\x01\x02" + struct.pack("<H", 20) + head + struct.pack("<HHHII", 0, 0, 0, 0, len(body)) + n
        body += b"PK\x03\x04" + head + n + bytes(out)
    return body + listing + b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, len(files), len(files), len(listing), len(body), 0)
