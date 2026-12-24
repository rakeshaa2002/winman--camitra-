"""Client master rules: age band, PAN warnings, Aadhaar masking."""
from __future__ import annotations

import datetime as dt

from django.core.exceptions import ValidationError

from . import clock, statuses
from .ay import previous_year_end
from .models import Client
from .validators import (
    IFSC_RE, is_valid_aadhaar, is_valid_pan, mask_aadhaar, normalise_pan, pan_warnings,
)


def age_attained(dob: dt.date, on: dt.date) -> int:
    """Completed years on a date, by the legal rule that a person attains an age on the day BEFORE the anniversary
    of birth. So age_attained(dob, d) == ordinary age on d + 1 day."""
    day_after = on + dt.timedelta(days=1)
    years = day_after.year - dob.year
    if (day_after.month, day_after.day) < (dob.month, dob.day):
        years -= 1
    return years


def age_band(dob: dt.date, ay: str) -> str:
    """general | senior (60-79) | super_senior (80+).

    The Act asks for the age reached "at any time during the previous year". Age only grows, so the test is the
    age on the last day of the previous year (31 March). With the day-before-birthday rule, a person born on
    1 April 1966 attains 60 on 31 March 2026 and is a senior citizen for the whole of FY 2025-26 (AY 2026-27).
    Someone born on 2 April 1966 is not: they attain 60 on 1 April 2026, which is in the next previous year.
    """
    age = age_attained(dob, previous_year_end(ay))
    if age >= 80:
        return "super_senior"
    if age >= 60:
        return "senior"
    return "general"


def client_age_band(client: Client, ay: str, status: str = "") -> str:
    """Only an individual ages: for anyone else the date is that of formation, and no age relief exists. `status`: that of
    the return, where it differs from the client's (a return filed before the client's status changed)."""
    return age_band(client.date_of_birth, ay) if (status or client.assessee_status) == statuses.INDIVIDUAL else "general"


def document_passwords(client: Client) -> list[str]:
    """How the department locks its files: PAN then date of birth (ddmmyyyy), with the PAN in capitals on a TRACES Form 16
    and in small letters on an AIS or TIS; the date alone on the Form 26AS text file. For anyone but an individual the
    date is that of formation or incorporation."""
    born = f"{client.date_of_birth:%d%m%Y}"
    return [client.pan.upper() + born, client.pan.lower() + born, born]


def clean_client_input(data: dict, instance: Client | None = None) -> tuple[dict, list[str]]:
    """Validate and normalise client fields. Returns (clean data, warnings). Raises ValidationError on errors."""
    errors: dict[str, str] = {}
    clean = dict(data)
    if "pan" in clean:
        clean["pan"] = normalise_pan(clean["pan"])
        if not is_valid_pan(clean["pan"]):
            errors["pan"] = "PAN must be 5 letters, 4 digits, 1 letter (e.g. ABCPK1234L)."
    if "aadhaar" in clean:
        raw = (clean.pop("aadhaar") or "").replace(" ", "")
        if raw:
            if not is_valid_aadhaar(raw):
                errors["aadhaar"] = "Aadhaar must be 12 digits and pass the Verhoeff check digit."
            else:
                clean["aadhaar_masked"] = mask_aadhaar(raw)  # the full number is never stored
    if clean.get("bank_ifsc"):
        clean["bank_ifsc"] = clean["bank_ifsc"].strip().upper()
        if not IFSC_RE.match(clean["bank_ifsc"]):
            errors["bank_ifsc"] = "IFSC is 4 letters, a zero, then 6 letters or digits."
    if clean.get("bank_account") and not str(clean["bank_account"]).isdigit():
        errors["bank_account"] = "Bank account number should contain digits only."
    status = clean.get("assessee_status") or (instance.assessee_status if instance else statuses.INDIVIDUAL)
    about = statuses.TABLE[status]
    if instance and status != instance.assessee_status:
        held = instance.computations.filter(status__in=("review", "approved")).order_by("ay").first()
        if held:
            errors["assessee_status"] = (f"The return of A.Y. {held.ay} is {'in review' if held.status == 'review' else held.status}. Move it back to draft first: "
                                         "another status changes its rows and rates.")
    residence = clean.get("residential_status") or (instance.residential_status if instance else statuses.RESIDENT)
    if residence not in about.residences:
        errors["residential_status"] = ("Only an individual or a Hindu Undivided Family can be 'not ordinarily resident' (s.6(6))." if residence == statuses.RNOR
                                        else "A domestic company is always resident in India (s.6(3)).")
    dob = clean.get("date_of_birth") or (instance.date_of_birth if instance else None)
    if isinstance(dob, dt.date) and dob > clock.today():
        errors["date_of_birth"] = f"{about.born} cannot be in the future."
    if errors:
        raise ValidationError(errors)
    pan = clean.get("pan") or (instance.pan if instance else "")
    name = clean.get("name") or (instance.name if instance else "")
    return clean, pan_warnings(pan, name, status)
