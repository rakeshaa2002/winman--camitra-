"""
A sentence with the figure in it, for whoever has to act: "CPC raised a demand of Rs 540 on Devrajan Shivaram for A.Y. 2026-27."

An alert is raised once for each thing it is about, shown in the software until someone marks it as seen, and sent by e-mail
if a mail server is set up (CAMITRA_ALERT_FROM and the CAMITRA_MAIL_ settings). Without one nothing is sent, and the alert says so.
"""
from __future__ import annotations

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import Alert

log = logging.getLogger(__name__)


def mail_is_set_up() -> bool:
    return bool(settings.CAMITRA_ALERT_FROM)


def raise_alert(comp, subject: str, text: str, act_by=None) -> Alert:
    alert, new = Alert.objects.get_or_create(computation=comp, subject=subject[:80], defaults={"firm": comp.firm, "text": text[:400], "act_by": act_by})
    if new and mail_is_set_up():
        transaction.on_commit(lambda: send(alert))
    return alert


def raise_for(firm, user_id, subject: str, text: str, act_by=None, link: str = "") -> Alert:
    """An alert that is not about one return but for one person. Without a person it is for the whole firm."""
    alert, new = Alert.objects.get_or_create(firm=firm, computation=None, to_user_id=user_id, subject=subject[:80], defaults={"text": text[:400], "act_by": act_by, "link": link[:200]})
    if new and mail_is_set_up():
        transaction.on_commit(lambda: send(alert))
    return alert


def recipients(alert: Alert) -> list[str]:
    comp = alert.computation
    if comp is None:
        own = alert.to_user.email if alert.to_user_id and alert.to_user.is_active else ""
        return [a for a in (own or alert.firm.contact_email,) if a]
    people = [u.email for u in (comp.prepared_by, comp.approved_by) if u is not None and u.is_active]
    return list(dict.fromkeys(a for a in (*people, alert.firm.contact_email) if a))


def send(alert: Alert) -> bool:
    to = recipients(alert)
    if not mail_is_set_up() or not to:
        note = "No e-mail address is entered for the preparer, the reviewer or the firm." if mail_is_set_up() else "E-mail is not set up on this installation."
        if alert.email_note != note:
            alert.email_note = note
            alert.save()
        return False
    try:
        due = f"\n\nTo be done by {alert.act_by:%d-%m-%Y}." if alert.act_by else ""
        send_mail(alert.text[:120], alert.text + due, settings.CAMITRA_ALERT_FROM, to)
    except Exception as exc:  # the mail server is outside: the alert stays, and is tried again on the next run
        log.warning("alert %s not sent: %s", alert.pk, type(exc).__name__)
        alert.email_note = f"The e-mail could not be sent ({type(exc).__name__})."
        alert.save()
        return False
    alert.emailed_at, alert.email_note = timezone.now(), ""
    alert.save()
    return True


def send_waiting() -> dict:
    waiting = Alert.objects.filter(emailed_at__isnull=True, seen_at__isnull=True).select_related("computation__prepared_by", "computation__approved_by", "to_user", "firm")
    results = [send(a) for a in waiting]
    return {"waiting": len(results), "sent": sum(results)}


def seen(alert: Alert, user) -> Alert:
    if alert.seen_at is None:
        alert.seen_at, alert.seen_by = timezone.now(), user
        alert.save()
    return alert


def payload(a: Alert) -> dict:
    return {"id": a.id, "computation_id": a.computation_id, "client": a.computation.client.name, "ay": a.computation.ay, "text": a.text, "act_by": a.act_by.isoformat() if a.act_by else None,
            "overdue": bool(a.act_by and a.act_by < timezone.localdate()),
            "raised_on": a.created_at.isoformat(), "emailed_at": a.emailed_at.isoformat() if a.emailed_at else None, "email_note": a.email_note or ("" if mail_is_set_up() else "E-mail is not set up on this installation.")}
