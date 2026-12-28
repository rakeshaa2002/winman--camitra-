"""
Made-up data says so on every page and in every file, so that nobody takes it for the work of a client.
A TAN (or a form by PAN) is marked as demo when it is made; everything that comes from it carries the mark.
"""
from __future__ import annotations

from collections.abc import Iterable

from apps.gst.paper import Paper

WORD = "DEMO"
SAID = "Demo: made-up data."
SOME = "Lines marked as demo are made-up data."


def stamp(paper: Paper, demos: Iterable[bool]) -> Paper:
    """demos: for each line, TAN or form on the paper, whether it is made up. All of it: the word stands across every page."""
    marks = list(demos)
    if marks and all(marks):
        paper.mark = f"{WORD} {paper.mark}".strip()
        paper.flag = " ".join(x for x in (SAID, paper.flag) if x)
    elif any(marks):
        paper.flag = " ".join(x for x in (SOME, paper.flag) if x)
    return paper


def called(name: str, demo: bool) -> str:
    """The name of a file."""
    return f"{WORD}_{name}" if demo and not name.startswith(WORD) else name


def named(name: str, demo: bool) -> str:
    """A client in a list."""
    return f"{name} (demo)" if demo else name


def is_demo(paper: Paper) -> bool:
    return paper.mark.startswith(WORD)
