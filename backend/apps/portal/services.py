from __future__ import annotations

from django.core.files.base import ContentFile
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client
from apps.imports import staging
from apps.imports.models import StagedImport

from . import vault
from .connector import PortalError, connector
from .models import SOURCES, PendingRequest

ALL = [s for s, _ in SOURCES]
NAMES = dict(SOURCES)


def _session(step, client, user, purpose):
    """Runs one session with the portal. Whatever fails in it is told without the details of the call, which hold the password."""
    username, password = vault.open_for(client, user, purpose)
    try:
        return step(username, password)
    except PortalError as exc:
        message = str(exc)
        if password and password in message:
            message = "The portal refused the login."
    except Exception as exc:
        message = f"The session with the portal failed ({type(exc).__name__})."
    raise BusinessRuleError(message, code="portal") from None


def download(client: Client, ay: str, user, wanted: list[str]) -> dict:
    """One session: AIS and TIS from the compliance portal, Form 26AS from TRACES. What comes is staged for review; what
    the portal queues becomes a pending request."""
    wanted = [s for s in ALL if s in wanted] or ALL
    link = connector()
    if link is None:
        raise BusinessRuleError("This installation is not connected to the portal. Log in there yourself, download the files, and drop them here together: "
                                "each is recognised and opened with the client's PAN and date of birth.", code="not_connected")
    got = _session(lambda u, p: link.fetch(u, p, ay, wanted), client, user, f"Download {', '.join(NAMES[s] for s in wanted)} for AY {ay}")
    imports = [i for s, (name, raw) in got.files.items() for i in staging.upload(client.firm, [ContentFile(raw, name=name)], client, ay, kind=s)]
    for source, reference in got.queued.items():
        ask(client, ay, source, reference=reference)
    return {"imports": imports, "queued": list(got.queued), "steps": got.steps, "logged_out": got.logged_out}


def ask(client: Client, ay: str, source: str, reference: str = "", by_hand: bool = False) -> PendingRequest:
    if source not in ALL:
        raise BusinessRuleError(f"Unknown document '{source}'.")
    waiting = PendingRequest.objects.filter(client=client, ay=ay, source=source, status="waiting", tds_return=None).first()
    if waiting:
        raise BusinessRuleError(f"{NAMES[source]} for AY {ay} is already waited for, since {timezone.localtime(waiting.submitted_at):%d-%m-%Y}.")
    return PendingRequest.objects.create(firm=client.firm, client=client, ay=ay, source=source, reference=reference[:60], by_hand=by_hand)


def arrived(imp: StagedImport):
    """A document has come in, by whatever way: the request that waited for it is over, and the preparer is told."""
    if not imp.client_id or not imp.kind or imp.status not in ("parsed", "refused"):
        return
    for req in PendingRequest.objects.filter(client_id=imp.client_id, ay=imp.ay, source=imp.kind, status="waiting", tds_return=None):
        req.status, req.staged, req.checked_at = "ready", imp, timezone.now()
        req.save()


def poll() -> dict:
    """Asks the portal about every waiting request that the software itself placed. Run on a schedule (manage.py poll_requests)."""
    link, done = connector(), {"checked": 0, "arrived": 0, "failed": 0, "by_hand": PendingRequest.objects.filter(status="waiting", by_hand=True, tds_return=None).count()}
    if link is None:
        return done
    for req in PendingRequest.objects.filter(status="waiting", by_hand=False, tds_return=None).select_related("client__firm"):
        done["checked"] += 1
        try:
            found = _session(lambda u, p: link.collect(u, p, req.ay, req.source, req.reference), req.client, None, f"Check for {NAMES[req.source]}, AY {req.ay}")
        except BusinessRuleError as exc:
            req.note, req.checked_at = exc.message[:300], timezone.now()
            req.save()
            done["failed"] += 1
            continue
        req.checked_at, req.note = timezone.now(), ""
        req.save()
        if found:
            staging.upload(req.client.firm, [ContentFile(found[1], name=found[0])], req.client, req.ay, kind=req.source)
            done["arrived"] += 1
    return done


def filing_statuses(client: Client, ay: str, ack_no: str) -> list:
    """What the portal shows about a filed return. Used by the post-filing queue."""
    link = connector()
    return _session(lambda u, p: link.filing_statuses(u, p, ay, ack_no), client, None, f"Status of the return for AY {ay}")
