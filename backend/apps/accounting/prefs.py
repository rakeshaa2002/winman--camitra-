"""The preferences of a client and the ready rules of the firm: one place that knows where a value is kept and what holds when nobody
chose anything (the defaults are data, section prefFields of official/more.json)."""
from __future__ import annotations

from .models import AcFirm
from .spec import spec


def fields() -> dict[str, dict]:
    return {f["k"]: f for rows in spec("prefFields").values() for f in rows if f["k"]}


def pref(b, key: str):
    """What holds for this client."""
    got = b.book.settings.get(key)
    return got if got is not None else fields().get(key, {}).get("d")


# ------------------------------------------------ the twelve ready rules

def rules_of(firm_id: int) -> dict:
    row = AcFirm.objects.filter(firm_id=firm_id).first()
    return (row.data.get("rules") or {}) if row else {}


def rule(b, name: str) -> tuple[bool, object]:
    """(is it on, its number): the client's own setting, else the one of the firm, else the one it came with."""
    if not hasattr(b, "_rules"):
        b._rules = rules_of(b.book.firm_id)
    base = next(r for r in spec("rules") if r[0] == name)
    got = {"on": bool(base[3]), "n": base[4], **b._rules.get(name, {}), **(b.setting("rules") or {}).get(name, {})}
    return bool(got["on"]), got["n"]


def on(b, name: str) -> bool:
    return rule(b, name)[0]


__all__ = ["fields", "on", "pref", "rule", "rules_of"]
