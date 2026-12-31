"""
The dropdowns of the workspace. Every one is a list of TdsListItem; a cell holds the text of an entry, the record holds its code.

A text that is not in the list is refused, wherever it comes from. Only the lists of OWN_TEXT take what a person types, and F3 adds to them.
"""
from __future__ import annotations

from dataclasses import dataclass

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.core.reading import law as held
from apps.gst.periods import start_of

from .. import law
from ..models import NEW_LAW, OLD_LAW, RESIDENT, TdsListItem, TdsReturn

YEARS, STATE, NO_PAN_DEDUCTOR, NO_PAN, DESIGNATION, CITY, PIN, BSR = "TD-02", "TD-04", "TD-05", "TD-06", "TD-07", "TD-08", "TD-09", "TD-10"
COUNTRY, YES_NO, MINOR = "TD-14", "TD-15", "TD-16"
OWN_TEXT = (DESIGNATION, CITY, PIN, BSR)
SECTIONS = {"SALARY": "TD-20", "RESIDENT": "TD-21", "NON_RESIDENT": "TD-22", "TCS": "TD-23"}
REASONS = {"SALARY": "TD-24", "RESIDENT": "TD-25", "NON_RESIDENT": "TD-26", "TCS": "TD-27"}
OLD_SECTIONS, OLD_REASONS = "TD-28", "TD-29"  # Form 26Q; the other forms of those years have the official list
NOT_THERE = "Choose a value from the list."


@dataclass(frozen=True)
class Item:
    label: str
    code: str


def _all() -> dict:
    def read():
        out: dict = {}
        for x in TdsListItem.objects.order_by("position", "id"):
            out.setdefault(x.list_code, []).append(x)
        return out
    return held("tds list items", read)


def items(code: str, firm_id=None, law_code: str = "") -> list[Item]:
    """In the order of the list; what the firm added itself comes after it."""
    rows = [x for x in _all().get(code, []) if x.firm_id in (None, firm_id) and x.law in ("", law_code or x.law)]
    return [Item(x.label, x.code) for x in sorted(rows, key=lambda x: (x.firm_id is not None, x.position, x.id))]


def of(code: str, ret: TdsReturn) -> list[Item]:
    """A list as a screen of this return offers it."""
    if code in SECTIONS.values():
        return sections(ret, next(p for p, c in SECTIONS.items() if c == code))
    if code in REASONS.values():
        return reasons(ret)
    if code == COUNTRY:
        return [Item(_title(c.name), c.code) for c in law.codes("COUNTRY", ret.law, "NON_RESIDENT")]
    if code == STATE:
        return [Item(x.label, law.same_number("STATE", ret.law, x.code)) for x in items(code)]
    if code == "TD-13":
        return [Item(x.label, law.same_number("STATUS", ret.law, x.code, ret.purpose)) for x in items(code)]
    if code == "TD-18":
        return items(code) if ret.law == NEW_LAW else [Item(f"{c.code} - {_title(c.name)}"[:160], c.code) for c in law.codes("REMITTANCE", ret.law, ret.purpose)]
    if code == BSR:
        return _bsr(ret)
    return items(code, ret.firm_id, ret.law)


def _bsr(ret: TdsReturn) -> list[Item]:
    """The code typed last is offered first."""
    from .. import challans
    used = challans.known_bsr(ret.tan)
    return [Item(x, x) for x in dict.fromkeys([*used, *(x.label for x in items(BSR, ret.firm_id))])]


def _title(text: str) -> str:
    return " ".join(w.lower() if n and w in ("OF", "AND", "THE") else w if any(c.isdigit() for c in w) or "/" in w or not w.isupper() else w.capitalize() for n, w in enumerate(text.split()))


def sections(ret: TdsReturn, purpose: str = "") -> list[Item]:
    purpose = purpose or ret.purpose
    if ret.law == NEW_LAW:
        return items(SECTIONS[purpose], None, NEW_LAW)
    there = law.sections(ret.firm_id, purpose, start_of(ret.fy))
    if purpose == RESIDENT:
        in_force = {s["code"] for s in there}
        return [x for x in items(OLD_SECTIONS, None, OLD_LAW) if x.code in in_force]
    return [Item(f"{s['label']} - {s['name']}"[:160], s["code"]) for s in there]


def section_text(ret: TdsReturn, code: str) -> str:
    """As the list has it. A challan can have a code of another form."""
    if not code:
        return ""
    for purpose in dict.fromkeys((ret.purpose, *SECTIONS)):
        for x in sections(ret, purpose):
            if x.code == code:
                return x.label
    return law.label_of(ret.firm_id, code, start_of(ret.fy), ret.purpose)


def reasons(ret: TdsReturn) -> list[Item]:
    if ret.law == NEW_LAW:
        return items(REASONS[ret.purpose], None, NEW_LAW)
    if ret.purpose == RESIDENT:
        return items(OLD_REASONS, None, OLD_LAW)
    return [Item(f"{c.code} - {c.name}"[:160], c.code) for c in law.codes("REASON", ret.law, ret.purpose)]


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()).lower() == " ".join(b.split()).lower()


def pick(code: str, text, ret: TdsReturn, label: str = "") -> str:
    """The code of the entry with this text. "" for an empty cell; anything else that is not in the list is refused."""
    text = str(text or "").strip()
    if not text:
        return ""
    found = next((x for x in of(code, ret) if _same(x.label, text)), None)
    if found is None and code not in ("TD-11", "TD-12", "TD-15", "TD-17"):  # a code alone is enough where the code is a number people know
        found = next((x for x in of(code, ret) if x.code and x.code.lower() == text.lower()), None)
    if found is None:  # the number of a section, 194J(b), without the words behind it
        begins = [x for x in of(code, ret) if " - " in x.label and _same(x.label.split(" - ")[0], text)]
        found = begins[0] if len(begins) == 1 else None
    if found:
        return found.code or found.label
    if code in OWN_TEXT:
        return " ".join(text.split())
    raise BusinessRuleError(f"{label + ': ' if label else ''}{NOT_THERE}", code="list")


def text(code: str, value, ret: TdsReturn) -> str:
    if value in (None, ""):
        return ""
    return next((x.label for x in of(code, ret) if (x.code or x.label) == value), str(value))


def add(firm, code: str, label: str) -> TdsListItem:
    """F3: a text of one's own joins the list."""
    if code not in OWN_TEXT:
        raise BusinessRuleError("Nothing can be added to this list.", code="fixed_list")
    label = " ".join(str(label or "").split())[:100]
    if not label:
        raise BusinessRuleError("Type the text first, then press F3.")
    if code == BSR and not (label.isdigit() and len(label) == int(law.need("bsr_digits", clock.today(), firm.pk))):
        raise BusinessRuleError("A bank branch code has 7 digits.")
    if code == PIN and not (label.isdigit() and len(label) == 6):
        raise BusinessRuleError("A pincode has 6 digits.")
    there = next((x for x in items(code, firm.pk) if _same(x.label, label)), None)
    if there:
        raise BusinessRuleError(f"{there.label} is in the list already.", code="twice", status_code=409)
    last = TdsListItem.objects.filter(list_code=code).order_by("-position").values_list("position", flat=True).first() or 0
    return TdsListItem.objects.create(firm=firm, list_code=code, label=label, position=last + 1)

