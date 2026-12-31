"""
The deductor and the responsible person: what is asked, for which years, and how it is filled.

The boxes follow the batch header of the official file formats: up to FY 2025-26 an address of five lines with a branch and an STD number;
from Tax Year 2026-27 post office, district, country and a contact number with its country code.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from apps.core import clock
from apps.core.exceptions import BusinessRuleError
from apps.gst import gstin
from apps.gst.models import GstRegistration
from apps.gst.rules import states

from . import fields, law
from .models import NEW_LAW, OLD_LAW, DeductorProfile, TanRegistration, TdsReturn

NO_PAN = "PANNOTREQD"
HIDDEN = "•"
CENTRAL, STATE_GOVT = "A", "S"
OF_CENTRE, OF_STATE = ("A", "D", "G", "L"), ("S", "E", "H", "N")  # deductor types that name a ministry, or a state
BOTH, OLD, NEW = (OLD_LAW, NEW_LAW), (OLD_LAW,), (NEW_LAW,)
GENDERS = [("M", "Male"), ("F", "Female"), ("T", "Transgender")]


@dataclass(frozen=True)
class Box:
    key: str
    label: str
    size: int = 25
    kind: str = "text"      # text, pan, state, digits, email, choice, list
    needed: bool = False
    laws: tuple = BOTH
    hint: str = ""
    options: tuple = ()
    list: str = ""          # one of the official code lists
    types: tuple = ()       # asked of these deductor types only
    must: tuple = BOTH      # under which Act a needed box is really needed: the other one's file has no place for it


def _address(p: str) -> list[Box]:
    return [
        Box(f"{p}door", "Door no.", needed=True), Box(f"{p}building", "Building"), Box(f"{p}post", "Post office"), Box(f"{p}road", "Road"), Box(f"{p}area", "Area"),
        Box(f"{p}city", "City", needed=True, must=OLD), Box(f"{p}district", "District"), Box(f"{p}state", "State", 2, "list", True, list="STATE"),
        Box(f"{p}pincode", "Pincode", 6, "digits", True), Box(f"{p}country", "Country", needed=True, laws=NEW)]


DEDUCTOR = [
    Box("pan", "PAN", 10, "pan", True), Box("pan_not_required", "PAN not required", kind="yes"), Box("gstin", "GSTIN", 15),
    Box("name", "Name", 75, needed=True), Box("dept_name", "Name as per department records", 75), Box("branch", "Branch or division", 75, laws=OLD, needed=True, hint="NA if there is none"),
    *_address(""),
    Box("std", "STD code", 5, "digits", laws=OLD), Box("phone", "Telephone", 10, "digits", laws=OLD), Box("mobile_code", "Country code", 5, "digits", True, NEW), Box("mobile", "Contact number", 10, "digits", True, must=NEW),
    Box("email", "Email", 75, "email", True),
    Box("ministry", "Ministry", 3, "list", True, list="MINISTRY", types=("A", "D", "G")), Box("ministry_other", "Name of the other ministry", 150, types=("A", "D", "G")),
    Box("government_state", "State of the Government", 2, "list", True, list="STATE", types=OF_STATE),
    # the files of 2026-27 have no place for the next four; they are kept here for the office itself
    Box("pao", "PAO code", 20, types=OF_CENTRE + OF_STATE), Box("ddo", "DDO code", 20, types=OF_CENTRE + OF_STATE),
    Box("pao_reg", "PAO registration no.", 7, "digits", types=OF_CENTRE + OF_STATE), Box("ddo_reg", "DDO registration no.", 10, types=OF_CENTRE + OF_STATE),
    Box("ain", "Accounts office number (AIN)", 7, "digits", types=(CENTRAL, STATE_GOVT)),
]
PERSON = [
    Box("p_name", "Name", 75, needed=True), Box("p_designation", "Designation", 20, needed=True), Box("p_pan", "PAN", 10, "pan", True), Box("p_father", "Father's name", 75),
    Box("p_gender", "Gender", 1, "choice", options=tuple(GENDERS)), *_address("p_"),
    Box("p_mobile_code", "Country code", 5, "digits", True, NEW), Box("p_mobile", "Mobile", 10, "digits", True), Box("p_std", "STD code", 5, "digits", laws=OLD), Box("p_phone", "Telephone", 10, "digits", laws=OLD),
    Box("p_email", "Email", 75, "email", True),
]
# Asked for each return, not for the year: the old formats want to know it since the last return.
SINCE_LAST = [Box("address_changed", "Address changed since the last return?", 1, "choice", True, OLD, options=(("N", "No"), ("Y", "Yes"))),
              Box("p_address_changed", "Address of the responsible person changed since the last return?", 1, "choice", True, OLD, options=(("N", "No"), ("Y", "Yes")))]


def since_last(law_code: str) -> list[Box]:
    return [b for b in SINCE_LAST if law_code in b.laws]


def boxes(law_code: str, deductor_type: str) -> tuple[list[Box], list[Box]]:
    def fit(b: Box) -> bool:
        return law_code in b.laws and (not b.types or deductor_type in b.types)
    def as_now(part) -> list[Box]:
        return [replace(b, needed=b.needed and law_code in b.must) for b in part if fit(b)]
    return as_now(DEDUCTOR), as_now(PERSON)


def profile(tan: TanRegistration, fy: str) -> DeductorProfile:
    """That of the year. A year that has none yet starts with that of the nearest year before it (not saved)."""
    found = tan.profiles.filter(fy=fy).first()
    if found:
        return found
    earlier = tan.profiles.filter(fy__lt=fy).order_by("-fy").first() or tan.profiles.order_by("fy").first()
    return DeductorProfile(tan=tan, fy=fy, data=_carried(earlier.data, law.of_year(fy).code) if earlier else {})


def _carried(data: dict, law_code: str) -> dict:
    """From one year to another; between the two formats the city and the district are the same box in all but name."""
    out = dict(data)
    for p in ("", "p_"):
        old, new = f"{p}city", f"{p}district"
        if law_code == NEW_LAW:
            out.setdefault(new, out.get(old, ""))
            out.setdefault(f"{p}country", "INDIA")
        else:
            out.setdefault(old, out.get(new, ""))
        if out.get(f"{p}state"):
            out[f"{p}state"] = law.same_number("STATE", law_code, out[f"{p}state"])
    if out.get("government_state"):
        out["government_state"] = law.same_number("STATE", law_code, out["government_state"])
    return {k: v for k, v in out.items() if v not in ("", None)}


def from_the_client(tan: TanRegistration, fy: str) -> dict:
    """What the client record knows. The screen shows it beside what is there, and asks before it writes over anything."""
    c, law_code = tan.client, law.of_year(fy).code
    out = {"name": c.name[:75], "pan": c.pan, "email": c.email, "mobile" if law_code == NEW_LAW else "phone": "".join(x for x in c.mobile if x.isdigit())[-10:]}
    gst = GstRegistration.objects.filter(client=c).order_by("id").first()
    if gst:
        out["gstin"] = gst.gstin
        name = next((s.name for s in states(clock.today()) if s.code == gst.state_code), "")
        out["state"] = next((s.code for s in law.codes("STATE", law_code) if s.name.lower() == name.lower()), "")
    if law_code == NEW_LAW:
        out.update({"country": "INDIA", "mobile_code": "91" if out.get("mobile") else ""})
    return {k: v for k, v in out.items() if v}


def _checked(b: Box, value, law_code: str) -> str | bool:
    if b.kind == "yes":
        return fields.yes(value)
    value = "" if value is None else value
    out = fields.text(value, b.size, b.label)
    if not out:
        return ""
    if b.kind == "pan":
        return fields.pan(out, b.label)
    if b.kind == "digits":
        if not out.isdigit():
            raise BusinessRuleError(f"{b.label}: digits only.")
        if b.key.endswith("pincode") and len(out) != b.size:
            raise BusinessRuleError(f"{b.label} has {b.size} digits.")
    if b.kind == "email" and ("@" not in out or "." not in out.rpartition("@")[2]):
        raise BusinessRuleError(f"{b.label}: this is not an email address.")
    if b.kind == "list" and not law.code_name(b.list, law_code, out):
        raise BusinessRuleError(f"{b.label}: pick one from the list.")
    if b.kind == "choice" and out not in dict(b.options):
        raise BusinessRuleError(f"{b.label}: pick one from the list.")
    if b.key == "gstin":
        out = gstin.normalise(out)
        if wrong := gstin.problem(out):
            raise BusinessRuleError(wrong)
    return out


def save(tan: TanRegistration, fy: str, data: dict) -> DeductorProfile:
    if TdsReturn.objects.filter(tan=tan, fy=fy, status="READY").exists():
        raise BusinessRuleError("A return of this year is ready to file. Take it back to draft before you change the deductor.", code="ready")
    row, law_code = profile(tan, fy), law.of_year(fy).code
    deductor, person = boxes(law_code, tan.deductor_type)
    known, new = {b.key: b for b in deductor + person}, dict(row.data)
    for key, value in data.items():
        if key in known and HIDDEN not in str(value):  # the screen has PANs masked: such a one is as it was
            new[key] = _checked(known[key], value, law_code)
    row.data = {k: v for k, v in new.items() if v not in ("", None, False)}
    row.save()
    return row


def missing(tan: TanRegistration, fy: str, data: dict | None = None) -> list[tuple[str, str]]:
    """The required boxes that are empty: (key, label)."""
    law_code = law.of_year(fy).code
    if data is None:
        data = profile(tan, fy).data
    out = [("deductor_type", "Deductor type")] if not tan.deductor_type else []
    deductor, person = boxes(law_code, tan.deductor_type)
    for whose, part in (("", deductor), ("Responsible person: ", person)):
        for b in part:
            if b.needed and not data.get(b.key) and not (b.key == "pan" and data.get("pan_not_required")):
                out.append((b.key, whose + b.label))
    if law.code_name("MINISTRY", law_code, data.get("ministry", "")).lower().startswith("other") and not data.get("ministry_other"):
        out.append(("ministry_other", "Name of the other ministry"))
    return out
