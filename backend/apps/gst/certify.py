"""
Who signs GSTR-9C, who files it, and what goes with it. Which parties and documents there are comes from GstFormYear.

Until FY 2019-20 there were two: the auditor signed the file with their own certificate, the taxpayer filed it with another.
From FY 2020-21 on there is one: the taxpayer certifies it. The code is the same for both, the table of the year differs.

THE PAN IN THE CERTIFICATE. The portal refuses a file whose certificate has another PAN than the auditor declared, but says
so a quarter of an hour later. A certificate of an Indian certifying authority has the PAN of its owner in the subject, as
SHA-256 (attribute 'serial number', CCA interoperability guidelines). So it can be compared here, before the upload.

Only the public certificate (.cer, .crt, .pem) is taken. A .pfx or .p12 has the private key in it: it is refused unread, and
nobody signs anything here.
"""
from __future__ import annotations

import base64
import hashlib
import re

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID
from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError

from . import annual, entries, lists
from .models import GstReturn, GstSignatory, GstSupportingFile

SIGNED_BY, FILED_BY = GstSignatory.SIGNED_BY, GstSignatory.FILED_BY
ROLES = {SIGNED_BY: "Details of Auditor", FILED_BY: "Filed by the taxpayer"}
PAN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
PANS = ("pan", "firm_pan")
MB = 1024 * 1024
KINDS = {b"%PDF-": ("application/pdf", ".pdf"), b"\xff\xd8\xff": ("image/jpeg", ".jpg")}
NOT_KEYS = ("This file has a private key in it. Never give that to anybody, and not to this software either. Export the certificate alone, without the private key (.cer), and attach that.")


def parties(ret: GstReturn) -> dict[str, list]:
    """The roles the form has in this year, with their particulars."""
    y = annual.year_of(ret.form, ret.period_start)
    return {role: fields for role, fields in ((SIGNED_BY, y.signed_by), (FILED_BY, y.filed_by)) if fields}


def questions(start, ret: GstReturn | None) -> list[dict]:
    """What GSTR-9C asks before its tables: whether there is an audit, and for the years an auditor certified, what that auditor
    says about the books. The auditor's part goes with the year of the form, like the auditor."""
    held = {t.key: t.text for t in ret.texts.all()} if ret else {}
    codes = [lists.AUDIT, *(lists.EARLIER_AUDIT if annual.year_of("GSTR9C", start).signed_by else ())]
    return [{"code": code, "label": lists.NAMES[code], "value": held.get(code, "")} for code in codes]


@transaction.atomic
def answer(ret: GstReturn, code: str, value: str):
    """One answer, from its list. Blank: not answered."""
    asked = next((q for q in questions(ret.period_start, ret) if q["code"] == code), None) if ret.form == "GSTR9C" else None
    if asked is None:
        raise BusinessRuleError(f"{ret} does not ask that.")
    ret.hold_open()
    row = ret.texts.filter(key=code).first()
    if not value:
        if row:
            row.delete()
        return
    lists.must_have(code, value, asked["label"], ret.period_end)
    row = row or ret.texts.model(ret=ret, key=code)
    row.text = value
    row.save()


def _of(ret, role: str) -> GstSignatory:
    if role not in parties(ret):
        raise BusinessRuleError(f"{ret} has no {ROLES.get(role, 'such party')}." + (" From FY 2020-21 on GSTR-9C is self-certified: no auditor signs it." if role == SIGNED_BY else ""), code="no_such_party")
    return ret.signatories.filter(role=role).first() or GstSignatory(ret=ret, role=role)


@transaction.atomic
def put(ret: GstReturn, role: str, given: dict) -> GstSignatory:
    """Particulars of one party, by the names the form has for them in this year."""
    ret.hold_open()
    row, fields = _of(ret, role), dict(parties(ret).get(role) or [])
    stray = set(given) - set(fields)
    if stray:
        raise BusinessRuleError(f"Not asked for in this form: {', '.join(sorted(stray))}.")
    held = dict(row.details)
    for name, value in given.items():
        text = entries.writable(value or "").strip()[:200]
        if name in PANS:
            text = text.upper()
            if text and not PAN.match(text):
                raise BusinessRuleError(f"{fields[name]}: 5 letters, 4 digits, 1 letter.")
        held[name] = text
    row.details = {k: v for k, v in held.items() if v}
    row.save()
    return row


def hash_of(pan: str) -> str:
    return hashlib.sha256(pan.strip().upper().encode()).hexdigest()


def _read(raw: bytes, name: str) -> x509.Certificate:
    if name.lower().endswith((".pfx", ".p12", ".key")) or b"PRIVATE KEY" in raw:
        raise BusinessRuleError(NOT_KEYS, code="private_key")
    for text in (raw, base64_of(raw)):
        for load in (x509.load_pem_x509_certificate, x509.load_der_x509_certificate):
            try:
                return load(text)
            except (ValueError, TypeError):
                continue
    raise BusinessRuleError("This is not a certificate. Export it from the DSC token or from Windows ('Manage user certificates') as a .cer file, without the private key.", code="not_a_certificate")


def base64_of(raw: bytes) -> bytes:
    """A certificate as base64 without its header lines."""
    try:
        return base64.b64decode(b"".join(raw.split()), validate=True)
    except ValueError:
        return b""


def _name(name: x509.Name, oid) -> str:
    found = name.get_attributes_for_oid(oid)
    return str(found[0].value) if found else ""


@transaction.atomic
def attach(ret: GstReturn, role: str, raw: bytes, name: str) -> GstSignatory:
    """The certificate the file will be signed with. What is public in it is kept; the PAN only as the certificate has it."""
    ret.hold_open()
    row, cert = _of(ret, role), _read(raw, name)
    number = _name(cert.subject, NameOID.SERIAL_NUMBER).strip().lower()
    row.cert_name, row.cert_issuer = _name(cert.subject, NameOID.COMMON_NAME)[:200], (_name(cert.issuer, NameOID.COMMON_NAME) or _name(cert.issuer, NameOID.ORGANIZATION_NAME))[:200]
    row.cert_serial, row.cert_from, row.cert_to = f"{cert.serial_number:x}"[:80], cert.not_valid_before_utc.date(), cert.not_valid_after_utc.date()
    row.cert_pan_hash = number if re.fullmatch(r"[0-9a-f]{64}", number) else ""
    cert.public_bytes(Encoding.DER)
    row.save()
    return row


@transaction.atomic
def detach(ret: GstReturn, role: str):
    ret.hold_open()
    row = _of(ret, role)
    if row.pk:
        row.cert_name = row.cert_issuer = row.cert_serial = row.cert_pan_hash = ""
        row.cert_from = row.cert_to = None
        row.save()


def of_certificate(row: GstSignatory) -> list[tuple[str, str]]:
    """What is wrong with the certificate of a party: [(what, what to do)]."""
    if not row.cert_serial:
        return []
    today, out = timezone.localdate(), []
    if row.cert_to and row.cert_to < today:
        out.append((f"The certificate of {row.cert_name} ran out on {row.cert_to:%d-%m-%Y}.", "Attach the certificate that is valid now."))
    if row.cert_from and row.cert_from > today:
        out.append((f"The certificate of {row.cert_name} is valid only from {row.cert_from:%d-%m-%Y}.", "Attach the certificate that is valid now."))
    pan = row.details.get("pan", "")
    if row.role == SIGNED_BY and pan:
        if not row.cert_pan_hash:
            out.append((f"There is no PAN in the certificate of {row.cert_name}, so the portal cannot tell that it is the auditor's.", "Attach the DSC of the auditor that was issued with the PAN."))
        elif row.cert_pan_hash != hash_of(pan):
            out.append((f"The PAN in the DSC of {row.cert_name} is not {pan}, the PAN declared for the person signing. The portal refuses the file, but says so only after it has checked it.", "Correct the PAN, or attach the DSC of the auditor who is named here."))
    return out


def problems(ret: GstReturn) -> list[tuple[str, str, str]]:
    """(who, what is missing or wrong, what to do). Each of them stops GSTR-9C: there is no second chance."""
    out, rows = [], {r.role: r for r in ret.signatories.all()}
    for role, fields in parties(ret).items():
        row, who = rows.get(role) or GstSignatory(ret=ret, role=role), ROLES[role]
        out += [(who, f"{said} is not entered.", "Enter it under Certification and documents.") for name, said in fields if not row.details.get(name)]
        if role == SIGNED_BY and not row.cert_serial:
            out.append((who, "The certificate the auditor signs with is not attached, so it cannot be checked that its PAN is the one declared.", "Attach the public certificate (.cer) of the auditor's DSC."))
        out += [(who, what, do) for what, do in of_certificate(row)]
    signed, filed = rows.get(SIGNED_BY), rows.get(FILED_BY)
    if signed and filed and signed.cert_serial and (signed.cert_serial, signed.cert_issuer) == (filed.cert_serial, filed.cert_issuer):
        out.append((ROLES[FILED_BY], "The taxpayer's certificate is the auditor's. The auditor signs the file, the taxpayer files it: two people, two certificates.", "Attach the certificate of the taxpayer, or take it off if the return is filed with a one-time password."))
    papers = {}
    for f in ret.supporting.only("code"):
        papers[f.code] = papers.get(f.code, 0) + 1
    out += [("Documents", f"{d['label']} is not attached.", "Attach it as PDF or JPEG.") for d in annual.year_of(ret.form, ret.period_start).documents if not papers.get(d["code"])]
    return out


# ---------------------------------------------------------------- documents

@transaction.atomic
def add_file(ret: GstReturn, code: str, raw: bytes, name: str) -> GstSupportingFile:
    ret.hold_open()
    spec = next((d for d in annual.year_of(ret.form, ret.period_start).documents if d["code"] == code), None)
    if spec is None:
        raise BusinessRuleError(f"{ret} has no such document.")
    kind = next((k for start, k in KINDS.items() if raw.startswith(start)), None)
    if kind is None:
        raise BusinessRuleError(f"{spec['label']}: a PDF or JPEG file.", code="kind")
    if len(raw) > spec["mb"] * MB:
        raise BusinessRuleError(f"{spec['label']}: at most {spec['mb']} MB for a file. This one has {len(raw) / MB:.1f} MB.", code="size")
    if ret.supporting.filter(code=code).count() >= spec["files"]:
        raise BusinessRuleError(f"{spec['label']}: at most {spec['files']} files. Take one away first.", code="files")
    return GstSupportingFile.objects.create(ret=ret, code=code, name=(re.sub(r'[^\w .()-]', "_", entries.writable(name))[-120:] or code + kind[1]), content_type=kind[0], size=len(raw), raw=raw)


# ---------------------------------------------------------------- for the screen

def as_json(ret: GstReturn) -> dict:
    y, rows = annual.year_of(ret.form, ret.period_start), {r.role: r for r in ret.signatories.all()}
    out = []
    for role, fields in parties(ret).items():
        row = rows.get(role) or GstSignatory(ret=ret, role=role)
        out.append({"role": role, "title": ROLES[role], "fields": [{"name": n, "label": said, "value": row.details.get(n, "")} for n, said in fields], "certificate_needed": role == SIGNED_BY,
                    "certificate": {"name": row.cert_name, "issuer": row.cert_issuer, "serial": row.cert_serial, "from": row.cert_from, "to": row.cert_to, "has_pan": bool(row.cert_pan_hash),
                                    "matches": row.cert_pan_hash == hash_of(row.details["pan"]) if row.cert_pan_hash and row.details.get("pan") else None} if row.cert_serial else None,
                    "problems": [what for what, _ in of_certificate(row)]})
    files = list(ret.supporting.defer("raw"))
    return {"return": ret.id, "form": ret.form, "certification": y.certification, "law": y.law_reference, "parties": out, "lock": ret.lock(),
            "documents": [{**d, "held": [{"id": f.id, "name": f.name, "size": f.size, "at": f.created_at} for f in files if f.code == d["code"]]} for d in y.documents]}
