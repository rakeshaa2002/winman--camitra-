"""The menus of the workspace, as the table TdsMenuEntry has them: the names of the year, what is grey, and the files opened last."""
from __future__ import annotations

from apps.core.reading import law as held

from .. import law
from ..models import OLD_LAW, TdsMenuEntry
from . import files

ORDER = ("File", "Tools", "Forms", "Online", "Help")


def _all() -> list[TdsMenuEntry]:
    return held("tds menus", lambda: list(TdsMenuEntry.objects.order_by("menu", "position", "id")))


def of(firm, purpose: str, fy: str) -> dict:
    old = law.of_year(fy).code == OLD_LAW
    below: dict = {}
    for e in _all():
        below.setdefault((e.menu, e.parent_id), []).append(e)
    before = f"{int(fy[2:4]) - 1:02d}-{int(fy[2:4]):02d}"

    def entry(e: TdsMenuEntry) -> list[dict]:
        if e.act == "recent":  # the place in the menu where the last files stand
            return [{"label": f"{x['name']} ({x['fy']})", "act": "openFile", "file": x["id"]} for x in files.recent(firm)]
        if not e.label:
            return [{"line": True}]
        label = e.flags.get("old") if old and e.flags.get("old") else e.label
        if e.act == "importYear":
            label = f"Import {before} files"
        off = e.off or ("" if not e.only or purpose in e.only else "Not for the form that is open")
        more = [x for child in below.get((e.menu, e.pk), []) for x in entry(child)]
        return [{"label": label, "key": e.key, "act": e.act, "off": off, "indent": e.flags.get("ind", 0), "revised": bool(e.flags.get("rev")), **({"below": more} if more else {})}]
    names = list(dict.fromkeys(e.menu for e in _all()))
    return {"menus": {m: [x for e in below.get((m, None), []) for x in entry(e)] for m in names if not m.startswith("right:")}, "order": list(ORDER),
            "right": {m.partition(":")[2]: [x for e in below.get((m, None), []) for x in entry(e)] for m in names if m.startswith("right:")}}
