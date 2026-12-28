"""
Sending a certificate to its payee by e-mail, one at a time.

THE ORDER, so that nobody ever gets the certificate of somebody else and nothing goes twice unseen:
  1  the user is shown the list: who, to which address, which file, and confirms it. Every line has a mark of exactly that
  2  for each line: the mark must still fit; the PAN and TAN are read again IN THE FILE and compared with the payee
  3  the sending is written down, then the mail leaves, then the result is written down
There is no portal for clients in CA Mitra, so mail is the only way out; a certificate given in another way is only noted.
"""
from __future__ import annotations

import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.filing.alerts import mail_is_set_up

from .. import fields
from ..models import TdsCertificate, TdsFile, TdsSending
from . import read, service
from .service import C, Line, Quarter

log = logging.getLogger(__name__)
S = TdsSending
NO_MAIL = "E-mail is not set up on this installation (CAMITRA_ALERT_FROM and the CAMITRA_MAIL_ settings). Give the certificates in another way and note it here."


def _files(q: Quarter, c: TdsCertificate) -> list[int]:
    return [pk for pk in (c.file_id, c.part_b_id if q.salary and c.facts.get("parts") != "AB" else None) if pk]


def _mark(q: Quarter, line: Line) -> str:
    c = line.cert
    return salted_hmac("tds.sending", f"{c.pk}|{_files(q, c)}|{line.person.pan}|{line.person.email}|{len(c.sendings.all())}").hexdigest()[:24]


def problem(q: Quarter, line: Line) -> str:
    """Why this one cannot be sent. What is in the file itself is looked at when it is sent."""
    c = line.cert
    if c is None or not c.file_id:
        return "There is no certificate yet."
    if not service.complete(q.salary, c):
        state = service.part_b_state(q, line)
        return "Part B is not signed." if state and c.facts.get("signed") and state["state"] != "SIGNED" else "It is not signed. Take it out to sign, and bring it back."
    if c.facts.get("who") != read.who(line.person.pan):
        return "The PAN of this payee was changed since. Ask TRACES for a new certificate."
    if not line.person.email:
        return "No e-mail address is entered."
    try:
        validate_email(line.person.email)
    except ValidationError:
        return "The e-mail address is not right."
    return ""


def listed(q: Quarter, ids) -> dict:
    """The list the user confirms."""
    lines, shared = q.picked(ids), {}
    for x in q.lines:
        if x.person.email:
            shared.setdefault(x.person.email.lower(), []).append(x.person.name)
    out = []
    for x in lines:
        why = problem(q, x)
        others = [n for n in shared.get(x.person.email.lower(), []) if n != x.person.name] if x.person.email else []
        notes = [f"The same address as {', '.join(others[:3])}." if others else "", f"Sent before, on {x.cert.sent_on:%d-%m-%Y}." if x.cert and x.cert.state == C.SENT and x.cert.sent_on else "",
                 *(n["text"] for n in x.notes if n["level"] == "error")]
        out.append({"id": x.person.pk, "name": x.person.name, "email": x.person.email, "why": why, "notes": [n for n in notes if n], "mark": "" if why else _mark(q, x),
                    "files": [f.name for f in (x.cert.file, x.cert.part_b if x.cert.facts.get("parts") != "AB" else None) if f] if x.cert else []})
    return {"lines": out, "ready": sum(1 for x in out if not x["why"]), "mail": mail_is_set_up(), "mail_why": "" if mail_is_set_up() else NO_MAIL, "from": settings.CAMITRA_ALERT_FROM}


def _message(q: Quarter, line: Line, files: list[TdsFile]) -> EmailMessage:
    ret, client = q.ret, q.ret.tan.client
    when = f"for {ret.fy}" if q.salary else f"for quarter {ret.quarter} of {ret.fy}"
    what = "salary" if q.salary else "payments"
    done = "collected" if ret.purpose == "TCS" else "deducted"
    text = (f"Dear {line.person.name},\n\nAttached is your certificate, Form {q.form}, {when}. It shows the tax {done} from your {what} by {client.name}.\n\n"
            f"Please check your name and PAN in it. If this certificate is not yours, tell us and delete it.\n\n{client.name}\nsent by {ret.firm.name}\n")
    reply = [a for a in (client.email or ret.firm.contact_email,) if a]
    mail = EmailMessage(f"Form {q.form} {when} from {client.name}"[:180], text, settings.CAMITRA_ALERT_FROM, [line.person.email], reply_to=reply or None)
    for f in files:
        mail.attach(f.name, bytes(f.content), "application/pdf")
    return mail


def send_one(ret, payee_id: int, mark: str) -> TdsSending:
    """Sends one certificate. Call it outside a transaction: what is written before the mail leaves has to stay, whatever happens next."""
    if not mail_is_set_up():
        raise BusinessRuleError(NO_MAIL, code="no_mail", status_code=409)
    with transaction.atomic():
        if first := TdsCertificate.objects.filter(ret__tan=ret.tan_id, ret__purpose=ret.purpose, ret__fy=ret.fy, ret__quarter=ret.quarter, deductee=payee_id).first():
            TdsCertificate.objects.select_for_update(of=("self",)).get(pk=first.pk)  # two clicks at the same moment: the second one waits, and then its mark is old
        q = Quarter(ret)
        line = q.find(payee_id)
        if why := problem(q, line):
            raise BusinessRuleError(why, code="cannot_send", status_code=409)
        if _mark(q, line) != mark:
            raise BusinessRuleError(f"{line.person.name}: the file or the address is not the one you confirmed any more. Look at the list again.", code="changed", status_code=409)
        c = line.cert
        files = [TdsFile.objects.get(pk=pk) for pk in _files(q, c)]
        for f in files:  # whose it is stands in the file, not in what was noted about it
            if why := read.is_of(bytes(f.content), line.person.pan, ret.tan.tan):
                raise BusinessRuleError(f"{line.person.name}: not sent. {why}", code="not_theirs", status_code=409)
        mail = _message(q, line, files)
        sending = S.objects.create(certificate=c, to=line.person.email, files=[f.pk for f in files], on=clock.today())
    try:
        gone = mail.send()
        error = "" if gone else "The mail server took nothing."
    except Exception as exc:  # the mail server is outside. What it says can have the address in it, so only the kind of fault is kept
        log.warning("certificate %s not sent: %s", c.pk, type(exc).__name__)
        error = f"The e-mail could not be sent ({type(exc).__name__})."
    with transaction.atomic():
        sending.state, sending.error = (S.FAILED, error) if error else (S.GONE, "")
        sending.save()
        if not error:
            c.state, c.sent_to, c.sent_on = C.SENT, sending.to, timezone.now()
            c.save()
            audit_event(c, "sent", f"Sent by e-mail to {line.person.name}")
    return sending


@transaction.atomic
def by_hand(q: Quarter, ids, how, on) -> int:
    """These were given in another way: on paper, or from another mailbox."""
    how, day = fields.text(how, 180, "How it was given"), fields.date(on, "Given on", needed=True)
    if not how:
        raise BusinessRuleError("Say how they were given, for example: on paper, signed.")
    if day > clock.today():
        raise BusinessRuleError("Given on: this day has not come yet.")
    if not ids:
        raise BusinessRuleError("Tick the certificates that were given.")
    lines = [x for x in q.picked(ids) if x.state != service.NO_PAN]
    for x in lines:
        c = x.cert or C(ret=q.home, deductee=x.person, form=q.form)
        c.state, c.sent_to, c.sent_on = C.SENT, how, timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time()))
        c.save()
        S.objects.create(certificate=c, way=S.HAND, to=how, state=S.GONE, on=day, files=_files(q, c))
        audit_event(c, "sent", f"Given in another way to {x.person.name}")
    return len(lines)


@transaction.atomic
def not_given(q: Quarter, payee_id: int):
    """It was noted as given by mistake. A mail that left cannot be taken back."""
    c = q.find(payee_id).cert
    last = c.sendings.first() if c else None
    if last is None or c.state != C.SENT:
        raise BusinessRuleError("This certificate is not noted as given.", status_code=409)
    if last.way != S.HAND:
        raise BusinessRuleError("This one was sent by e-mail. It stays on record.", status_code=409)
    last.delete()
    c.state, c.sent_to, c.sent_on = service.state_of(q.salary, c), "", None
    c.save()
