"""
Runs the year's rules, which are JavaScript files used exactly as they were supplied (rules/<A.Y.>/). They have no access to
anything: text goes in, text comes out. view.js is ours: it turns a client and the worked figures into the lines of the sheet.
A new year is a new folder.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import quickjs

from apps.core.exceptions import BusinessRuleError

FOLDER = Path(__file__).parent / "rules"
ORDER = ("other", "deductions", "house", "items", "compute", "docs", "form16-reader")
SECONDS, MEMORY = 10, 128 * 1024 * 1024
# The engine has no Intl: the one use the rules make of it is the Indian grouping of a whole number.
GROUPING = """Number.prototype.toLocaleString = function () {
  const [w, f] = Math.abs(this).toString().split("."), head = w.slice(0, -3).replace(/\\B(?=(\\d{2})+(?!\\d))/g, ",");
  return (this < 0 ? "-" : "") + (head ? head + "," : "") + w.slice(-3) + (f ? "." + f.slice(0, 3) : "");
};"""
_mine = threading.local()  # an engine belongs to the thread that made it


def years() -> list[str]:
    return sorted(p.name for p in FOLDER.iterdir() if p.is_dir())


def _engine(ay: str):
    made = _mine.__dict__.setdefault("engines", {})
    if ay not in made:
        if ay not in years():
            raise BusinessRuleError(f"The computation sheet has no rules for A.Y. {ay} yet.")
        js = quickjs.Context()
        js.set_memory_limit(MEMORY)
        js.eval(GROUPING)
        for name in ORDER:
            js.eval((FOLDER / ay / f"{name}.js").read_text(encoding="utf-8"))
        js.eval((Path(__file__).parent / "view.js").read_text(encoding="utf-8"))
        made[ay] = js, js.eval("(name, args) => JSON.stringify(SheetView[name](...JSON.parse(args)))")
    return made[ay]


def call(ay: str, name: str, *args):
    """One function of view.js. Whatever goes in and comes out is plain data."""
    js, run = _engine(ay)
    js.set_time_limit(SECONDS)
    return json.loads(run(name, json.dumps(args)))


def catalogue(ay: str) -> dict:
    """{code: {box: type}} of every row of the year. A type is n (amount), p (per cent), t (text), c (tick), d (date) or the list of choices."""
    kept = _mine.__dict__.setdefault("catalogues", {})
    if ay not in kept:
        kept[ay] = call(ay, "catalogue")
    return kept[ay]
