"""
Is the PAN valid, and whose is it? Two questions: a PAN can be good and belong to somebody else.

The answers come from a person: marked by hand after a look at the portal, or read from the result file that the person downloaded there.
Nothing here opens the portal. A licensed verification service can answer instead; it is off until its address and key are set.

NO REAL RESULT FILE HAS BEEN SEEN. The reader goes by what is in the cells, not by a fixed layout: the column that holds PANs, the one with
words like valid or inoperative, and one whose heading says name. What it cannot make out it leaves alone and says so.
"""
from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from itertools import permutations

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.gst.intake.sheets import plain, read_sheets, unpack
from apps.imports.staging import Unreadable

from . import fields
from .models import PAN_GIVEN, UNCHECKED, Deductee
from .rights import masked

VALID, INVALID, INOPERATIVE, NAME_DIFFERS = "VALID", "INVALID", "INOPERATIVE", "NAME_DIFFERS"
ANSWERS = (VALID, INVALID, INOPERATIVE)
BY_HAND = "By hand"
MOST_AT_ONCE = 25  # asked of a service in one request, so that the page can show how far it is
WAIT = 20  # seconds for one answer
ENOUGH = 15  # seconds after which a request stops and the page asks for the rest
HIDDEN = re.compile(r"[*•]+|(?<=\w)[xX]{2,}|[xX]{3,}")
MOST_WORDS = 6  # of a name with hidden letters, whose words are tried in every order
# the longer word first: inoperative has operative in it, and invalid has valid
WORDS = [(INOPERATIVE, ("inoperative", "in-operative", "not operative", "not linked")), (INVALID, ("invalid", "not valid", "not found", "not available", "does not exist", "no record", "deleted", "deactivated", "fake", "incorrect")),
         (VALID, ("valid", "operative", "active", "exists", "existing", "found"))]


# ---------------------------------------------------------------- names

def agree(typed: str, held: str) -> bool:
    """Whether two ways of writing a name are one. Capitals, dots, spaces and the order of the words do not count; letters that the records
    hide (DEE*** KU***) are not held against anybody."""
    from .people import same_name
    if not HIDDEN.search(held):
        return same_name(typed, held)
    said = re.sub(r"[^a-z0-9 ]+", " ", typed.lower()).split()
    parts = [re.escape(w).replace("\0", r"\w*") for w in re.sub(r"[^a-z0-9\0 ]+", " ", HIDDEN.sub("\0", held).lower()).split()]
    if len(said) != len(parts) or len(parts) > MOST_WORDS:
        return False
    return any(all(re.fullmatch(p, w) for p, w in zip(order, said, strict=True)) for order in permutations(parts))


def judge(p: Deductee, state: str, held_name: str) -> str:
    return NAME_DIFFERS if state == VALID and held_name and not agree(p.name, held_name) else state


def name_changed(p: Deductee):
    """The name was put right; the PAN is the one that was checked. So only the second question is asked again."""
    if p.check_state in (VALID, NAME_DIFFERS) and p.check_name:
        p.check_state = judge(p, VALID, p.check_name)


# ---------------------------------------------------------------- an answer

def put(p: Deductee, state: str, held_name: str, source: str) -> int:
    """Returns how many rows keep their tax as it was deducted. A PAN that turns out bad makes the higher rate due; what was deducted stays a
    fact, so nothing is worked out again behind the user's back. The check before filing shows the shortfall."""
    if p.pan_state != PAN_GIVEN or not p.pan:
        raise BusinessRuleError(f"{p.name} has no PAN to check.")
    if state not in ANSWERS:
        raise BusinessRuleError("Say whether the PAN is valid, invalid or inoperative.")
    had = p.has_pan
    p.check_name = fields.text(held_name, 75, "Name in the records")
    p.check_state, p.checked_at, p.check_source = judge(p, state, p.check_name), timezone.now(), source[:60]
    p.save()
    kept = 0
    if had and not p.has_pan:
        for r in p.deductions.filter(typed="", ret__locked=False, ret__superseded=False):
            r.typed = "TAX"
            r.save()
            kept += 1
    return kept


def clear(p: Deductee) -> Deductee:
    p.check_state, p.check_name, p.checked_at, p.check_source = UNCHECKED, "", None, ""
    p.save()
    return p


def summary(rows) -> dict:
    """How many of each, for the line under the list."""
    count = {k: 0 for k in (VALID, NAME_DIFFERS, INVALID, INOPERATIVE, UNCHECKED)}
    for p in rows:
        count[p.check_state] += 1
    return {"all": len(rows), **count}


# ---------------------------------------------------------------- the result file

@dataclass
class Line:
    pan: str
    state: str
    name: str
    said: str


def _state(text: str) -> str:
    low = " ".join(str(text or "").lower().split())
    return next((state for state, words in WORDS if any(w in low for w in words)), "")


def _columns(rows: list[list[str]]) -> tuple[int, int, int] | None:
    """(PAN, status, name), -1 for one that is not there."""
    width = max((len(r) for r in rows), default=0)
    cells = lambda i: [r[i] if i < len(r) else "" for r in rows]
    pans = [sum(fields.is_pan(c.strip().upper()) for c in cells(i)) for i in range(width)]
    if not width or not max(pans):
        return None
    pan = pans.index(max(pans))
    data = [r for r in rows if pan < len(r) and fields.is_pan(r[pan].strip().upper())]
    above = rows[:rows.index(data[0])]
    top = next((r for r in reversed(above) if sum(bool(c) for c in r) > 1), [])  # the headings stand right above the first line
    says = [sum(bool(_state(r[i])) for r in data if i < len(r)) if i != pan else 0 for i in range(width)]
    status = says.index(max(says)) if max(says) else -1
    named = [i for i in range(width) if i not in (pan, status) and i < len(top) and "name" in plain(top[i])]
    return pan, status, named[-1] if named else -1  # where the file has two names, the typed one comes first and that of the records after it


def read(name: str, raw: bytes) -> list[Line]:
    out: dict[str, Line] = {}
    for inside, content in unpack(name, raw):
        for rows in read_sheets(inside, content).values():
            at = _columns(rows)
            if at is None or at[1] < 0:
                continue
            pan, status, called = at
            for r in rows:
                number = r[pan].strip().upper() if pan < len(r) else ""
                if fields.is_pan(number):
                    said = r[status] if status < len(r) else ""
                    out[number] = Line(number, _state(said), " ".join(r[called].split())[:75] if 0 <= called < len(r) else "", said[:60])
    if not out:
        raise Unreadable(f"{name}: no list of PANs with a result beside each was found. The file needs a column with the PANs and one that says valid, invalid or inoperative.")
    return list(out.values())


def compare(people: list[Deductee], lines: list[Line]) -> dict:
    """What the file says about the people here, before anything is saved."""
    found, by_pan = [], {p.pan: p for p in people if p.pan}
    unknown = 0
    for x in lines:
        p = by_pan.get(x.pan)
        if p is None:
            unknown += 1
            continue
        state = judge(p, x.state, x.name) if x.state else ""
        found.append({"id": p.id, "name": p.name, "pan": masked(p.pan), "said": x.said, "check_name": x.name, "state": state, "label": dict(Deductee._meta.get_field("check_state").choices).get(state, "Not understood"),
                      "changes": bool(state) and (state, x.name) != (p.check_state, p.check_name)})
    there = {x.pan for x in lines}
    return {"rows": sorted(found, key=lambda r: r["name"].lower()), "unknown": unknown, "missing": [p.name for p in people if p.pan and p.pan not in there]}


@transaction.atomic
def take(people: list[Deductee], lines: list[Line], source: str) -> dict:
    by_pan, n, kept = {p.pan: p for p in people if p.pan}, 0, 0
    for x in lines:
        if x.state and x.pan in by_pan:
            kept += put(by_pan[x.pan], x.state, x.name, source)
            n += 1
    return {"done": n, "kept": kept}


# ---------------------------------------------------------------- a licensed service

class Service:
    """A PAN verification service, asked over HTTPS with a key.

    Settings: CAMITRA_PAN_CHECK_URL, CAMITRA_PAN_CHECK_KEY and CAMITRA_PAN_CHECK_NAME (how it is called on the screen). Until the first two are
    set nothing is ever sent. It sends {"pan": ..., "name": ...} and expects {"status": ..., "name": ...}. Every provider has its own names for these,
    so once one is chosen, ask() and answer() are fitted to its papers. NOT TRIED WITH A REAL SERVICE.
    """

    def __init__(self):
        self.url, self.key = settings.CAMITRA_PAN_CHECK_URL, settings.CAMITRA_PAN_CHECK_KEY
        self.name = settings.CAMITRA_PAN_CHECK_NAME or "PAN verification service"

    @property
    def ready(self) -> bool:
        return self.url.startswith("https://") and bool(self.key)

    def ask(self, p: Deductee) -> urllib.request.Request:
        return urllib.request.Request(self.url, json.dumps({"pan": p.pan, "name": p.name}).encode(), {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})

    def answer(self, body: dict) -> tuple[str, str]:
        return _state(body.get("status")), " ".join(str(body.get("name") or "").split())[:75]

    def check(self, p: Deductee) -> tuple[str, str]:
        try:
            with urllib.request.urlopen(self.ask(p), timeout=WAIT) as got:  # noqa: S310 - https only, see ready
                state, name = self.answer(json.loads(got.read(100_000)))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ValueError, AttributeError) as exc:
            raise BusinessRuleError(f"{self.name} did not answer ({type(exc).__name__}). Nothing was changed for {p.name}.", code="service", status_code=502) from exc
        if not state:
            raise BusinessRuleError(f"{self.name} gave an answer that is not understood. Nothing was changed for {p.name}.", code="service", status_code=502)
        return state, name


def ask_service(people: list[Deductee]) -> dict:
    """The next few of those that are not checked. Where one fails it stops and says so; what was answered before stays."""
    service = Service()
    if not service.ready:
        raise BusinessRuleError("No PAN verification service is set up. Mark the PANs by hand, or upload the result file of the portal.", code="off", status_code=409)
    waiting = [p for p in people if p.pan_state == PAN_GIVEN and p.pan and p.check_state == UNCHECKED]
    done, error, since = 0, "", time.monotonic()
    for p in waiting[:MOST_AT_ONCE]:
        if time.monotonic() - since > ENOUGH:
            break
        try:
            state, name = service.check(p)
            with transaction.atomic():
                put(p, state, name, service.name)
        except BusinessRuleError as exc:
            error = exc.message
            break
        done += 1
    return {"done": done, "left": len(waiting) - done, "error": error}
