"""What F1, F9, the question marks and the Help entries of the menus say. The texts are in official/work_help.json."""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from .. import law
from ..models import TCS, TdsReturn
from . import table


@cache
def _texts() -> dict:
    return json.loads((Path(__file__).parent.parent / "official" / "work_help.json").read_text(encoding="utf-8"))


def of_topic(asked: str) -> dict:
    """asked: the entry of the menu it stands under. Without one of its own it is the FAQ."""
    said = asked.casefold()
    found = next((t for t in _texts()["topics"] if any(w in said for w in t["for"])), _texts()["topics"][0])
    return {"title": found["title"], "text": found["text"]}


def of_cell(ret: TdsReturn, screen: str, key: str) -> dict:
    row = next((r for r in table.rows_of(screen, ret) if r.key == key), None) if screen else None
    if row is None:
        return of_topic("")
    flags, kinds = row.flags, _texts()["kinds"]
    usual = kinds["lock" if flags.get("lock") else "window" if flags.get("o") else "list" if row.list_code else "date" if flags.get("d") else "money" if flags.get("n") else "text"]
    own = _texts()["cells"].get(key) or _texts()["cells"].get(key.removeprefix("p_"), "")
    text = [own, usual] if own and (flags.get("lock") or row.list_code) else [own or usual]
    if flags.get("r"):
        text.append("It must be filled before the return is made.")
    return {"title": law.told(TCS, table.label_of(row, ret)) if ret.purpose == TCS else table.label_of(row, ret), "text": text}
