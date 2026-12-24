"""Assessment year helpers. An AY is written "2026-27"; its previous year (FY) is 1 Apr 2025 - 31 Mar 2026."""
import datetime as dt
import re

AY_RE = re.compile(r"^(\d{4})-(\d{2})$")


def parse_ay(ay: str) -> int:
    """Returns the first calendar year of the AY ("2026-27" -> 2026). Raises ValueError if malformed."""
    m = AY_RE.match(ay or "")
    if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)):
        raise ValueError(f"Assessment year must look like 2026-27, got {ay!r}")
    return int(m.group(1))


def previous_year_start(ay: str) -> dt.date:
    return dt.date(parse_ay(ay) - 1, 4, 1)


def previous_year_end(ay: str) -> dt.date:
    return dt.date(parse_ay(ay), 3, 31)


def ay_start(ay: str) -> dt.date:
    return dt.date(parse_ay(ay), 4, 1)


def fy_label(ay: str) -> str:
    y = parse_ay(ay)
    return f"{y - 1}-{str(y)[-2:]}"
