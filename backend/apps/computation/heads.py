"""
Which heads of income a status can use. The table status_head has a line for every status and head of a year: open, or
closed with the reason. A row of the sheet names the heads it belongs to (sheet_node.heads) and is closed for a status that
can use none of them: it stays on the sheet as a grey line that says why, takes no figure and is not offered by a picker.
What was entered in it before (the client had another status then) is kept in the database, but not counted.

Each year has its own lines, so another year may open or close a head without touching this one: insert that year's rows
(sheet_seed.CLOSED_HEADS for the seeded year) or change a line in the admin.
"""
from __future__ import annotations

from apps.core import statuses
from apps.core.reading import law

# code, name, in the order of the sheet
HEADS = [
    ("salary", "Salary"), ("self_occupied", "Self-occupied house property"), ("let_out", "Let-out house property"),
    ("special_business", "Special business"), ("business", "Business"), ("profession", "Profession"),
    ("ltcg", "Long-term capital gains"), ("stcg", "Short-term capital gains"), ("other_sources", "Other sources"),
]
NAMES = dict(HEADS)


def closed(ay: str, status: str) -> dict[str, str]:
    """{head: the reason} of the heads this status cannot use in this year."""
    from .models import StatusHead
    return dict(law(("closed heads", ay, status), lambda: {h.head: said(status, h.reason) for h in StatusHead.objects.filter(ay=ay, status=status, available=False)}))


def closed_to_each(ay: str) -> dict[str, dict[str, str]]:
    """{status: closed(ay, status)} for every status, in one query: for the client form."""
    from .models import StatusHead
    out: dict = {status: {} for status in statuses.ALL_STATUSES}
    for h in StatusHead.objects.filter(ay=ay, available=False):
        out[h.status][h.head] = said(h.status, h.reason)
    return out


def said(status: str, reason: str = "") -> str:
    """"Not available for a partnership firm. Only an individual can have a salary."""
    return f"Not available for {statuses.WITH_ARTICLE[status]}." + (f" {reason}" if reason else "")


def why_closed(node, shut: dict[str, str]) -> str:
    """The reason a row takes no figure because every head it belongs to is closed (`shut`: from closed()), or ""."""
    return shut[node.heads[0]] if node.heads and all(h in shut for h in node.heads) else ""


def missing(ay: str, status: str) -> list[str]:
    """Heads the table says nothing about: a year that was only half set up."""
    from .models import StatusHead
    known = set(StatusHead.objects.filter(ay=ay, status=status).values_list("head", flat=True))
    return [f"no line in status_head for {name}" for code, name in HEADS if code not in known]
