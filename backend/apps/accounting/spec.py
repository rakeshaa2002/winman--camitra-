"""The description of the module, out of the database: pages, lists, menus, reports, rights. seed_accounting fills it."""
from __future__ import annotations

from apps.core.reading import law

from .models import AcSpec


def spec(section: str):
    """One section, as it stands in official/spec.json: a dict by key, or the list itself."""
    def make():
        rows = list(AcSpec.objects.filter(section=section))
        if len(rows) == 1 and rows[0].key == "*":
            return rows[0].data
        return {r.key: r.data for r in rows}
    return law(("accounting", section), make)


def options(name: str) -> list[str]:
    """A dropdown list of Part L."""
    return spec("lists")[name]["v"]


def page(name: str) -> dict:
    return spec("pages")[name]
