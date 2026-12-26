"""
Schedules: the sub-forms behind "...".

A schedule class declares its form (schema), cleans what the user typed, and computes its working. The sheet engine
calls compute() during every recalculation for rows of node_type "schedule", so a schedule's total follows the
filing regime (an HRA exemption becomes 0 when the regime turns new) without anyone re-saving it.

Schema format (rendered by one generic React form):
  {"title": str, "sections": [
     {"title": str, "note": str, "fields": [field, ...]},
     {"title": str, "table": {"name": str, "columns": [field, ...], "min_rows": 0}},
     {"title": str, "grid": {"name": str, "rows": ["Apr", ...], "columns": [field, ...]}},
     {"title": str, "picker": {"name": str, "slot": str, "kinds": {kind: {"fields": [field, ...], "sub": code}},
                               "columns": [[result key, heading, "text" if it is one], ...],
                               "fixed": [kind, ...], "seed": [kind, ...]}, "foot": [row, ...]},
  ]}
  field = {"name", "label", "type": amount|number|text|date|bool|select|pan|tan, "options": [[value, label]], "help"}

  Any section may also carry
    "toggle": name   a checkbox beside the title; off = the section holds nothing. Switched on, the "seed" rows appear
    "under": name    shown only while that toggle is on
    "folded": True   closed until someone opens it
    "legacy": True   shown only while it holds rows entered in an earlier version of the form

COLUMNS
  The rows of one block share a column set; two blocks of one form may have different ones (salary: received | exempt |
  taxable; perquisites: value | recovered | net value). A field with "col" is typed in that column, any other field
  under the name of the row. A field with "in_detail" is a field of the calculator behind "...", typed on the row.
  "fixed" kinds are always there, first and in that order, and cannot be removed.
  A field with "beside" belongs to a figure the server fills (over()); the browser draws it in the cell of that figure.
  "foot" rows end the block: {"key", "label", "style"} takes its figures from outputs["foot"][key] = {column: amount};
  {"field": field, "col": column} is typed.

NESTING (level 2 and level 3 pickers)
  A "picker" section is a block of rows the user picks one by one. Its data is a list of items {"kind", field values,
  "detail": {...}}; the same kind may be picked any number of times. What the picker OFFERS (label, regime visibility,
  availability) comes from the sheet_node catalogue, slot code -> options. What a kind MEANS (its fields, and `sub`,
  the calculator or sub-schedule behind its "...") is declared here. A sub-schedule is an ordinary Schedule whose data
  is kept in the item's "detail", so it can contain pickers of its own: nesting has no fixed depth.
  compute() reports per item in outputs["items"][name][i] = {result key: amount, "note": str, "sub": sub outputs,
  "block": working lines shown under the row, "given": {field: value} for fields that follow from the "..." form}.

compute(data, ctx) returns {"total": Decimal, "lines": [{"label", "amount", "style", "note"}], ...named outputs}.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError

ZERO = Decimal(0)
_REGISTRY: dict[str, "Schedule"] = {}
MONTHS = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"]


def register(cls):
    _REGISTRY[cls.code] = cls()
    return cls


def get(code: str) -> "Schedule":
    try:
        return _REGISTRY[code]
    except KeyError as exc:
        raise LookupError(f"Unknown schedule '{code}'") from exc


def has(code: str) -> bool:
    return code in _REGISTRY


def all_codes() -> list[str]:
    return sorted(_REGISTRY)


def amount(name, label, help=""):
    return {"name": name, "label": label, "type": "amount", "help": help}


def number(name, label, help=""):
    return {"name": name, "label": label, "type": "number", "help": help}


def text(name, label, help=""):
    return {"name": name, "label": label, "type": "text", "help": help}


def date(name, label, help=""):
    return {"name": name, "label": label, "type": "date", "help": help}


def boolean(name, label, help=""):
    return {"name": name, "label": label, "type": "bool", "help": help}


def select(name, label, options, help=""):
    return {"name": name, "label": label, "type": "select", "options": options, "help": help}


def pick(name, slot, kinds, columns=None, repeats=None, fixed=(), seed=()):
    """repeats: the options that may be picked more than once; None = all of them."""
    return {"name": name, "slot": slot, "kinds": kinds, "columns": columns or [["amount", "Amount"]], "repeats": repeats,
            "fixed": list(fixed), "seed": list(seed)}


def kind(*fields, sub=None, section="", by_itself=False):
    """section: logical key of the section label (SectionRef) the "section" column shows as soon as the row is picked.
    by_itself: the row takes its figures from other rows, so one with nothing entered is complete."""
    return {"fields": list(fields), "sub": sub, "section": section, "by_itself": by_itself}


def in_col(field, col=None):
    """The field is typed in a column of the block, not under the name of the row."""
    return {**field, "col": col or field["name"]}


def in_detail(field):
    """A field of the calculator behind "...", typed on the row itself: one figure, shown in both places."""
    return {**field, "in_detail": True}


def for_return(field):
    """Changes no figure; the department's return asks for it (apps/filing/itr1.py). A table shows it on a second line."""
    return {**field, "for_return": True}


def loan_facts(*names):
    """What the return asks about a loan whose interest is claimed. `names`: which of them the form does not have yet."""
    fields = {
        "lender_kind": select("lender_kind", "Lender is", [["", ""], ["B", "Bank"], ["I", "Other institution"]]), "account": text("account", "Loan account number"),
        "taken_on": date("taken_on", "Loan sanctioned on"), "loan": amount("loan", "Loan amount"),
        "outstanding": amount("outstanding", "Outstanding on 31 March"),
    }
    return [for_return(fields[n]) for n in names]


def shown_if(field, other):
    """The field appears once `other` (a field of the same row) has a figure."""
    return {**field, "shown_if": other}


def over(name, label):
    """A figure a person may type in place of the one the server works out. None = not typed; 0 is a figure."""
    return {"name": name, "label": label, "type": "over", "help": "", "beside": True}


def with_default(field, value):
    return {**field, "default": value}


def to_decimal(value, field_label="value") -> Decimal:
    if value in (None, ""):
        return ZERO
    if isinstance(value, bool):
        raise ValidationError(f"{field_label}: expected an amount")
    try:
        d = Decimal(str(value).replace(",", "").replace("\u20b9", "").replace(" ", "").strip())  # 14,08,000 or Rs sign typed with it
    except InvalidOperation as exc:
        raise ValidationError(f"{field_label}: '{value}' is not a number") from exc
    if not d.is_finite():
        raise ValidationError(f"{field_label}: not a number")
    return d


def line(label, amount=None, style="normal", note=""):
    return {"label": label, "amount": None if amount is None else Decimal(amount), "style": style, "note": note}


class Schedule:
    code = ""
    title = ""
    depends_on: tuple[str, ...] = ()
    gathers = False  # True: collects figures from elsewhere on the sheet, so it works before anyone opens it
    block_master = False  # True: edits the master fields of a block row (Employer-N), not a value

    def schema(self, ctx=None) -> dict:
        return {"title": self.title, "sections": []}

    def defaults(self) -> dict:
        return {}

    # ---- cleaning, driven by the schema
    def _fields(self):
        out = {}
        for sec in self.schema().get("sections", []):
            for f in [*sec.get("fields", []), *(r["field"] for r in sec.get("foot", []) if "field" in r)]:
                out[f["name"]] = ("field", f)
            if "table" in sec:
                out[sec["table"]["name"]] = ("table", sec["table"])
            if "grid" in sec:
                out[sec["grid"]["name"]] = ("grid", sec["grid"])
            if "picker" in sec:
                out[sec["picker"]["name"]] = ("picker", sec["picker"])
        return out

    def upgrade(self, data: dict) -> dict:
        """Data saved by an earlier version of this form -> the present format. Must be safe to run repeatedly."""
        return data

    def from_value(self, value: Decimal) -> dict | None:
        """The form filled from a figure that was typed straight on the sheet, so opening "..." never loses it."""
        return None

    def _clean_items(self, spec, raw, name):
        if not isinstance(raw or [], list):
            raise ValidationError(f"{name}: expected a list of rows")
        rows = [r or {} for r in raw or []]
        fixed = [next((r for r in rows if r.get("kind") == k), {"kind": k}) for k in spec["fixed"]]
        items = []
        for r in [*fixed, *(r for r in rows if not any(r is f for f in fixed))]:
            k = spec["kinds"].get(r.get("kind"))
            if k is None:
                raise ValidationError(f"'{r.get('kind')}' is not an option here.")
            item = {"kind": r["kind"]}
            for f in k["fields"]:
                if not f.get("in_detail"):
                    item[f["name"]] = self._clean_value(f, r.get(f["name"], f.get("default")))
            if k["sub"]:
                item["detail"] = get(k["sub"]).clean(r.get("detail") or {})
            items.append(item)
        return items

    def picked_twice(self, data: dict):
        """(slot, option) for every once-only option that appears twice, in this form or any form inside it."""
        for sec in self.schema().get("sections", []):
            p = sec.get("picker")
            if not p:
                continue
            seen = set()
            for item in data.get(p["name"]) or []:
                k = item["kind"]
                if k in seen and p["repeats"] is not None and k not in p["repeats"]:
                    yield p["slot"], k
                seen.add(k)
                if p["kinds"][k]["sub"]:
                    yield from get(p["kinds"][k]["sub"]).picked_twice(item.get("detail") or {})

    # ---- what is still open
    def amounts(self, data: dict):
        """Every figure of type amount in clean data, in this form or any form inside it."""
        for name, (where, spec) in self._fields().items():
            got = data.get(name)
            if where == "field":
                if spec["type"] == "amount":
                    yield got or ZERO
            elif where == "picker":
                for item in got or []:
                    k = spec["kinds"][item["kind"]]
                    yield from (item.get(f["name"]) or ZERO for f in k["fields"] if f["type"] == "amount")
                    if k["sub"]:
                        yield from get(k["sub"]).amounts(item.get("detail") or {})
            else:
                yield from (r.get(c["name"]) or ZERO for r in got or [] for c in spec["columns"] if c["type"] == "amount")

    def missing(self, data: dict, facts: dict) -> str:
        """What the form still needs before its result means anything; "" = nothing. A calculator that rests on more than
        an amount says so itself. facts: what is known of the employer ("government")."""
        return "" if any(self.amounts(data)) else "no amount is entered"

    def unfilled(self, data: dict, facts: dict):
        """(where, block, option, what is missing) of every picked row that does not say enough to be counted, in this form
        or any form inside it. where: (name of the block, position, name, position, ...); block: as pick() declares it."""
        for sec in self.schema().get("sections", []):
            p = sec.get("picker")
            for n, item in enumerate(data.get(p["name"]) or [] if p else []):
                k, sub = p["kinds"][item["kind"]], None
                if item["kind"] in p["fixed"] or k["by_itself"]:
                    continue
                if k["sub"]:
                    sub = get(k["sub"])
                    typed_on_the_row = {f: v for f, v in item.items() if f not in ("kind", "detail") and v}
                    what = sub.missing({**item["detail"], **typed_on_the_row}, facts)
                else:
                    what = self.row_missing(p["slot"], item, k)
                if what:
                    yield (p["name"], n), p, item["kind"], what
                elif sub is not None:
                    yield from (((p["name"], n, *where), *rest) for where, *rest in sub.unfilled(item["detail"], facts))

    def row_missing(self, slot: str, item: dict, k: dict) -> str:
        """The same for a row of a block that has no calculator."""
        figures = [item.get(f["name"]) for f in k["fields"] if f["type"] == "amount"]
        return "no amount is entered" if figures and not any(figures) else ""

    def full_schema(self, offers) -> dict:
        """The schema for the browser: picker options from the catalogue (offers: slot -> options), and for every
        kind its name, its fields, a blank item, and the schema of its sub-schedule."""
        from .picker_catalogue import label
        out = {**self.schema(), "sections": []}
        for sec in self.schema().get("sections", []):
            if "picker" in sec:
                p = sec["picker"]
                kinds = {}
                for key, k in p["kinds"].items():
                    blank = self._clean_items({**p, "fixed": []}, [{"kind": key}], p["name"])[0]
                    kinds[key] = {"label": label(p["slot"], key), "section": f"{{s:{k['section']}}}" if k["section"] else "",
                                  "fields": k["fields"], "blank": self.to_json(blank),
                                  "sub": get(k["sub"]).full_schema(offers) if k["sub"] else None}
                sec = {**sec, "picker": {**p, "kinds": kinds, "options": sorted(offers(p["slot"]), key=lambda o: o["key"] not in p["seed"])}}
            out["sections"].append(sec)
        return out

    @staticmethod
    def _clean_value(f: dict, v):
        t = f["type"]
        if t == "amount" or t == "number":
            return to_decimal(v, f["label"])
        if t == "over":
            return None if v is None or not str(v).strip() else to_decimal(v, f["label"])
        if t == "bool":
            return bool(v) and v not in ("false", "0", 0)
        if t == "date":
            if v in (None, ""):
                return None
            if isinstance(v, dt.date):
                return v
            try:
                return dt.date.fromisoformat(str(v)[:10])
            except ValueError as exc:
                raise ValidationError(f"{f['label']}: '{v}' is not a date (YYYY-MM-DD)") from exc
        if t == "select":
            if v in (None, ""):
                return f["options"][0][0] if f.get("options") else ""
            allowed = [o[0] for o in f["options"]]
            if v not in allowed:
                raise ValidationError(f"{f['label']}: '{v}' is not one of {', '.join(map(str, allowed))}")
            return v
        return "" if v is None else str(v).strip()

    def clean(self, data: dict) -> dict:
        """Coerce types (Decimal amounts, dates, bools). Unknown keys are dropped."""
        data = {**self.defaults(), **self.upgrade(dict(data or {}))}
        out = self._clean_toggles(data)
        for name, (kind, spec) in self._fields().items():
            raw = data.get(name, spec.get("default") if kind == "field" else None)
            if kind == "field":
                out[name] = self._clean_value(spec, raw)
            elif kind == "table":
                rows = raw or []
                if not isinstance(rows, list):
                    raise ValidationError(f"{name}: expected a list of rows")
                out[name] = [{c["name"]: self._clean_value(c, (r or {}).get(c["name"])) for c in spec["columns"]} for r in rows]
            elif kind == "picker":
                out[name] = self._clean_items(spec, raw, name)
            else:
                rows = raw or []
                n = len(spec["rows"])
                rows = (list(rows) + [{}] * n)[:n]
                out[name] = [{c["name"]: self._clean_value(c, (r or {}).get(c["name"])) for c in spec["columns"]} for r in rows]
        return out

    def _clean_toggles(self, data: dict) -> dict:
        """A group is on if it was switched on, or if it holds rows and nobody said either way. Off, it holds nothing."""
        out, sections = {}, self.schema().get("sections", [])
        for sec in sections:
            if "toggle" not in sec:
                continue
            name = sec["toggle"]
            blocks = [s["picker"]["name"] for s in sections if "picker" in s and name in (s.get("toggle"), s.get("under"))]
            out[name] = bool(data[name]) if data.get(name) is not None else any(data.get(b) for b in blocks)
            if not out[name]:
                data.update({b: [] for b in blocks})
        return out

    def stamp(self, data: dict, regime: str) -> None:
        """Notes the filing regime of the moment beside what a person typed for it."""

    def before_saving(self, data: dict) -> None:
        """What a form shows as an error of its own while it is typed, but no one may store: raises ValidationError."""

    @staticmethod
    def to_json(data):
        """Clean data -> JSON-storable (Decimals as strings, dates ISO)."""
        if isinstance(data, dict):
            return {k: Schedule.to_json(v) for k, v in data.items()}
        if isinstance(data, (list, tuple)):
            return [Schedule.to_json(v) for v in data]
        if isinstance(data, Decimal):
            return format(data.normalize(), "f") if data == data.to_integral() else format(data, "f")
        if isinstance(data, dt.date):
            return data.isoformat()
        return data

    def compute(self, data: dict, ctx) -> dict:
        return {"total": ZERO, "lines": []}

    def linked(self, data: dict) -> dict:
        """{field of this form: row of the sheet it also fills}. The form opens with what those rows hold now, whichever way it came in."""
        return {}

    def apply(self, row, data: dict, outputs: dict, user_source: str = "MANUAL"):
        """Hook after saving: block masters write row.meta and linked rows."""
        return None

    def inline(self, meta: dict) -> str:
        """Short text printed on the block row itself (e.g. 'share (%) 100')."""
        return ""

    def instance_name(self, data: dict) -> str:
        """The name this instance goes by on the sheet: the employer, the address, the child. From the stored data
        (row.meta for a block master); "" if none was entered."""
        return ""

    @staticmethod
    def names_of(rows, field: str, unnamed: str) -> str:
        """"Daman, Rhea": the names in a table; "" if no row has one."""
        names = [str((r or {}).get(field) or "").strip() for r in rows or []]
        return ", ".join(n or f"{unnamed} {i}" for i, n in enumerate(names, start=1)) if any(names) else ""
