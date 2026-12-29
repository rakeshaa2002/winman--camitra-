"""
Rows from Excel into a table of a return, and a row that is still being typed.

  paste()  texts, one list for each row, as they come out of Excel. Each row goes through the same door as one that is typed
           (grid.put). A row that is not right is not saved: it comes back with the column and the reason, and the others stay.
  trial()  what would be filled in by itself: tax from the rate, the state from the GSTIN, the value of the invoice.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError

from . import einvoice, entries, forms, grid, kept, lists, preferences
from .intake.workbook import _Back
from .models import GstItem, GstReturn, PortalRow
from .reading import reading

MOST = 2000  # rows at once: more is a file, and is imported


class _Nothing(Exception):
    """Nothing could be taken, so nothing is replaced either."""


class _Texts(_Back):
    """The text of a cell -> what is kept."""
    def __init__(self, ret: GstReturn):
        super().__init__(ret)
        self.ret = ret
        self.goods = {i.description.lower(): i for i in GstItem.objects.filter(client=ret.registration.client_id)}
        self.parties: dict[str, dict] = {}

    def value(self, g, c, text: str):
        said = " ".join(text.split())
        if c.kind == "item":
            if said.lower() not in self.goods:
                raise ValueError(f"'{said}' is not in the Goods/Services List")
            return self.goods[said.lower()].id
        if c.kind == "period":
            found = next((x["value"] for x in grid._list("periods", self.ret) if said.lower() in (x["label"].lower(), x["long"].lower(), x["value"])), None)
            if found is None:
                raise ValueError(f"'{said}' is not in the list of periods that can be amended")
            return found
        return self.read(g, c, text)

    def complete(self, g, values: dict):
        """What the lists of the client know of a name that was given alone."""
        if not preferences.fills():
            return
        kinds = {c.kind: c for c in g.columns}
        if "goods" in kinds and values.get("description") and not values.get("hsn_code"):
            of = self.goods.get(str(values["description"]).lower())
            if of:
                values.update({k: v for k, v in (("hsn_code", of.hsn_code), ("uqc", of.uqc), ("gst_rate", f"{of.gst_rate:f}")) if not values.get(k)})
        for kind, name in (("customer", "customers"), ("supplier", "suppliers")):
            if kind not in kinds or not values.get("counterparty_name") or values.get("counterparty_gstin"):
                continue
            if name not in self.parties:
                self.parties[name] = {}
                for p in grid._list(name, self.ret):
                    self.parties[name].setdefault(p["label"].lower(), set()).add(p["value"])
            numbers = self.parties[name].get(str(values["counterparty_name"]).lower(), set())
            if len(numbers) == 1:
                values["counterparty_gstin"] = next(iter(numbers))


def said(value) -> str:
    """A value as value() above gives it, to compare the two."""
    if value in (None, ""):
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, Decimal):
        return f"{value.normalize():f}"
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def paste(ret: GstReturn, key: str, grid_key: str, columns: list[str], lines: list[list], overwrite: bool, month=None, anyway: bool = False) -> dict:
    g = grid._grid(grid.find(ret, key), grid_key, ret)
    if g.table == "NIL":
        raise BusinessRuleError("The rows of this table are always there. Type in them.")
    lines = [[str(t if t is not None else "") for t in x] for x in lines if any(str(t if t is not None else "").strip() for t in x)]
    if len(lines) > MOST:
        raise BusinessRuleError(f"{len(lines)} rows: up to {MOST} are pasted at once. Import more of them as an Excel file.")
    if not lines:
        raise BusinessRuleError("There is no row to paste.")
    ret.hold_open()
    einvoice.fetched_first(ret, [g.table], anyway)
    by = {c.name: c for c in g.columns if not c.read_only and c.kind != "action"}
    names = [n if n in by else "" for n in columns]
    refused, box = [], {"kept": None}
    try:
        with transaction.atomic(), reading(), ret.held(), preferences.importing(ret.firm_id, len(lines)), kept.one_record(ret, "Replaced by rows pasted from Excel.") as box:
            if overwrite:
                for row in forms.rows_of(g, ret).filter(portal_state="NOT_SENT"):
                    row.remove()
            texts = _Texts(ret)
            for cells in lines:
                wrong = _one(ret, key, g, by, names, cells, texts, overwrite, month)
                if wrong:
                    refused.append(wrong)
            if len(refused) == len(lines):
                raise _Nothing
    except _Nothing:
        box = {"kept": None}
    return {"taken": len(lines) - len(refused), "refused": refused, "kept": box["kept"].id if box["kept"] else None}


def _one(ret, key, g, by, names, cells, texts, overwrite, month) -> dict | None:
    said = {n: t.strip() for n, t in zip(names, cells, strict=False) if n and t.strip()}
    values = {}
    for name, text in said.items():
        try:
            values[name] = texts.value(g, by[name], text)
        except ValueError as exc:
            return {"values": said, "field": name, "text": f"{by[name].label}: {exc}. Choose from the list." if "is not in the list" in str(exc) else f"{by[name].label}: {exc}."}
    texts.complete(g, values)
    try:
        with transaction.atomic():
            row, line = _there(ret, g, values) if overwrite else (None, 0)
            grid.put(ret, key, g.key, values, row, line, month, anyway=True)
    except BusinessRuleError as exc:
        text = str(exc)
        return {"values": said, "field": next((c.name for c in by.values() if text.startswith(c.label)), next(iter(said), "")), "text": text}
    return None


def _there(ret, g, values) -> tuple[int | None, int]:
    """With Overwrite, a row the portal has is not taken away: the one with the same number and rate is changed."""
    model = PortalRow.tables()[g.table]
    if not model.HAS_LINES:
        return None, 0
    row = entries.there(ret, g.table, {k: v for k, v in grid._read(ret, g, values).items() if k not in entries.LINE})
    if row is None or not row.on_portal:
        return None, 0
    rate = entries._number(values.get("gst_rate"), "Tax Rate")
    return next(((row.pk, no) for no, x in enumerate(row.lines.all(), 1) if x.gst_rate == rate), (None, 0))


def trial(ret: GstReturn, key: str, grid_key: str, values: dict) -> dict[str, str]:
    g = grid._grid(grid.find(ret, key), grid_key, ret)
    model = PortalRow.tables()[g.table]
    names = {c.name for c in g.columns}
    try:
        data = grid._read(ret, g, {k: v for k, v in values.items() if k in names and v not in (None, "")})
        row, out = model(ret=ret), {}
        entries._set(row, {k: v for k, v in data.items() if k in model.names()})
        entries._complete(ret, row)
        out = {n: getattr(row, n) for n in ("counterparty_name", "place_of_supply") if n in names and n not in values and getattr(row, n, "")}
        if model.HAS_LINES and (getattr(row, "place_of_supply", "") or "place_of_supply" not in model.names()) and "gst_rate" in values:
            got, _ = entries._lines(ret, row, [{k: v for k, v in data.items() if k in entries.LINE}])
            out |= {n: v for n, v in got[0].items() if n in names and n not in values and n != "item_id"}
            if "invoice_value" in names and "invoice_value" not in values:
                out["invoice_value"] = entries._total(row, got)
        return {k: str(v) for k, v in out.items()}
    except BusinessRuleError:
        return {}
