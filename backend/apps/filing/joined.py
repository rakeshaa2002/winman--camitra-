"""
Chapter VI-A in the ITR-1 file: the rows of the list (computation/deductions.py) and the rows of before the list, joined by
section. The form has one figure and one schedule for a section, however many rows the sheet has.

A Claim stands where itr1.py expects a row of before: it answers the same questions (details, lines, counted, out, at) in the
same words, so the schedules of the form are filled in one place only. at() leads each field back to the box of its own row.
"""
from __future__ import annotations

import re
from decimal import Decimal

from apps.computation import deductions as via
from apps.computation.schedules import DISEASES, GGA_CLAUSES

from .itr_fields import STATES

ZERO = Decimal(0)
SECTION = {"80C": "d_80c", "80CCC": "d_80ccc", "80CCD(1)": "d_80ccd1", "80CCD(1B)": "d_80ccd1b", "80CCH(1)": "d_80cch", "80CCH(2)": "d_80cch"}  # else d_<section>
AS_PAID = {"d_80c", "d_80ccc", "d_80ccd1", "d_80ccd1b", "d_80cch", "d_80e", "d_80ee", "d_80eea", "d_80eeb", "d_80gga", "d_80ggc"}  # the form asks for what was paid as well
CLASS = {"g1": "100_no_limit", "g2": "50_no_limit", "g3": "100_limit", "g4": "50_limit"}
SIDE = {"d1": ("self", "premium"), "d2": ("parents", "premium"), "dc1": ("self", "preventive"), "dc2": ("parents", "preventive"), "dm1": ("self", "medical"), "dm2": ("parents", "medical")}
# the name a field has in the forms of before -> the box of the list
LOAN = {"lender": "lender", "lender_kind": "lender", "account": "account", "taken_on": "date", "sanctioned_on": "date", "loan": "loan", "outstanding": "balance", "stamp_value": "stamp", "vehicle": "vehicle"}
DONEE = {"donee": "donee", "address": "address", "city": "address", "state": "address", "pin": "address", "donee_pan": "pan", "pan": "pan", "reference": "ref", "ifsc": "ifsc", "clause": "clause"}
BOXES = {"d_80c": {"description": "policy"}, "d_80ccc": {"policy": "policy"}, "d_80ccd1": {"pran": "pran"}, "d_80ccd1b": {"pran": "pran"},
         "d_80d": {"insurer": "insurer", "policy": "policy"}, "d_80ddb": {"patient_senior": "senior", "disease": "disease"}, "d_80gg": {"form_10ba_ack": "ba"},
         "d_80ggc": {"party": "party", "pan": "ppan", "paid_on": "paid", "reference": "ref", "ifsc": "ifsc"},
         **{f"d_80{k}": {"relation": "relation", "dependant_pan": "dpan", "aadhaar": "aadhaar", "form_10ia": "ia", "udid": "udid"} for k in ("dd", "u")},
         **{f"d_80{k}": LOAN for k in ("e", "ee", "eea", "eeb")}, "d_80g": DONEE, "d_80gga": DONEE}


def section_of(item: via.Item) -> str:
    return SECTION.get(item.section, f"d_{item.section.lower()}")


def items_of(engine, key: str) -> list:
    """The rows of the list that belong to the section of this row of before."""
    return [r for r in via.rows_of(engine) if section_of(via.NODES[r.sheet_node.key]) == key]


def _code(options, words: str) -> str:
    """The department's code for words typed or picked; what is not in its list goes on as it is, for the schema to refuse."""
    words = str(words or "").strip()
    known = {str(name).lower(): code for code, name in options if code}
    bare = {re.sub(r"^\([a-z]+\)\s*", "", name): code for name, code in known.items()}
    return known.get(words.lower()) or bare.get(words.lower()) or words


def address_parts(text: str) -> dict:
    """One line of address as the form wants it: address, city, state, PIN code. What cannot be read stays blank."""
    text = " ".join(str(text or "").split())
    pin = re.search(r"(?<!\d)([1-9]\d{5})(?!\d)", text)
    rest = [p.strip(" -.") for p in (text.replace(pin[1], " ") if pin else text).split(",")]
    rest, state = [p for p in rest if p], ""
    for code, name in STATES:
        found = next((p for p in rest if p.lower() == name.lower()), None) or next((p for p in rest if p.lower().endswith(" " + name.lower())), None)
        if found:
            at = rest.index(found)
            rest[at:at + 1] = [left] if (left := found[:-len(name)].strip(" -")) else []
            state = code
            break
    return {"address": ", ".join(rest[:-1]), "city": rest[-1], "state": state, "pin": pin[1] if pin else ""} if len(rest) > 1 else \
        {"address": rest[0] if rest else "", "city": "", "state": state, "pin": pin[1] if pin else ""}


class Claim:
    """One section: its rows of before and its rows of the list."""

    def __init__(self, reader, key: str, before: list, rows: list):
        self.reader, self.key, self.before, self.rows = reader, key, before, rows
        self.table = "donations" if key == "d_80g" else "items"
        self.entries = []  # (entry, amount, place)
        for row in before:
            for n, x, a in reader.lines(row, self.table) if key not in ("d_80ddb", "d_80gg", "d_80dd", "d_80u") else ():
                self.entries.append((x, a, reader.at(row, self.table, n)))
        for row in rows:
            for x, a in self.of_item(row):
                self.entries.append((x, a, self.place(row)))

    def place(self, row):
        """place(field) for a row of the list: the box in its window; the amount is on the row itself."""
        base, names = {"row_id": row.id, "node_key": row.sheet_node.key}, BOXES.get(self.key, {})
        return lambda field=None: {**base, "form": {"table": None, "index": None, "field": names[field]}} if field in names else base

    def of_item(self, row):
        """The entries of one row, in the words of the forms of before. Money partly in cash makes two."""
        k, b, paid = via.NODES[row.sheet_node.key].k, via.boxes_of(self.reader.e, row), row.value or ZERO
        x = {field: b.get(box) for field, box in BOXES.get(self.key, {}).items()}
        x["amount"], allowed = paid, self.reader.counted(row)
        if self.key == "d_80d":
            who, what = SIDE[k]
            x["kind"] = f"{who}_{what}"
        if "lender" in x:
            x["lender_kind"] = "" if not x["lender"] else "B" if "bank" in x["lender"].lower() else "I"
            for field in ("taken_on", "sanctioned_on"):
                x[field] = via.dt.date.fromisoformat(b["date"]) if b.get("date") else None
            x["loan"], x["outstanding"] = via.num(b.get("loan")), None if b.get("balance") in (None, "") else via.num(b["balance"])
            x["stamp_value"] = via.num(b.get("stamp"))
        if self.key == "d_80ggc":
            x["paid_on"] = via.dt.date.fromisoformat(b["paid"]) if b.get("paid") else None
        if self.key in ("d_80g", "d_80gga"):
            x |= {**address_parts(b.get("address")), "kind": CLASS.get(k), "clause": _code(GGA_CLAUSES, b.get("clause"))}
        for field in ("donee", "donee_pan", "pan", "party", "reference", "ifsc", "insurer", "policy", "account"):
            if field in x:
                x[field] = x[field] or ""
        if self.key not in ("d_80g", "d_80gga", "d_80ggc"):
            return [(x, paid)]
        cash = min(via.num(b.get("cash")), paid)
        counts = cash if self.key != "d_80ggc" and cash <= self.reader.e.rules.param(self.reader.e.regime, "ded_80g_cash_limit") else ZERO
        if self.key != "d_80g" and not allowed:
            return [({**x, "mode": mode, "amount": a}, ZERO) for mode, a in (("bank", paid - cash), ("cash", cash)) if a]
        return [({**x, "mode": mode, "amount": a}, c) for mode, a, c in (("bank", paid - cash, paid - cash), ("cash", cash, counts)) if a]

    # ---------------- what itr1.py asks of a row
    def at(self, table=None, index=None):
        if index is not None:
            return self.entries[index][2]
        return self.place(self.rows[0])

    def lines(self):
        return ((n, x, a) for n, (x, a, _) in enumerate(self.entries))

    @property
    def counted(self) -> Decimal:
        return sum((self.reader.counted(r) for r in [*self.before, *self.rows]), ZERO)

    @property
    def details(self) -> dict:
        row = self.rows[0]
        b = via.boxes_of(self.reader.e, row)
        x = {field: b.get(box) or "" for field, box in BOXES.get(self.key, {}).items()}
        if self.key == "d_80ddb":
            x |= {"patient_senior": bool(b.get("senior")), "disease": _code(DISEASES, b.get("disease"))}
        if self.key in ("d_80dd", "d_80u"):  # Form 10-IA is the certificate for autism, cerebral palsy and multiple disabilities
            x |= {"severity": "severe" if b.get("severe") else "normal", "nature": "1" if b.get("ia") else "2",
                  "relation": next((code for name, code in via.RELATIONS.items() if name.lower() == str(b.get("relation") or "").strip().lower()), b.get("relation") or "")}
        return {**x, "items": [e[0] for e in self.entries]}

    @property
    def out(self) -> dict:
        reader = self.reader
        if self.key == "d_80g":
            allowed: dict = {}
            for row in self.before:
                for kind, a in (reader.out(row).get("allowed") or {}).items():
                    allowed[kind] = allowed.get(kind, ZERO) + Decimal(a)
            for row in self.rows:
                kind = CLASS[via.NODES[row.sheet_node.key].k]
                allowed[kind] = allowed.get(kind, ZERO) + reader.counted(row)
            return {"allowed": allowed}
        if self.key != "d_80d":
            return {}
        sides = {who: {"senior": False, "premium": ZERO, "preventive": ZERO, "medical": ZERO, "allowed": ZERO} for who in ("self", "parents")}
        sides["self"]["senior"] = reader.e.status == via.INDIVIDUAL and bool(reader.e.context_flag("is_senior", None))
        for row in self.before:
            for who, side in (reader.out(row).get("sides") or {}).items():
                for what, v in side.items():
                    sides[who][what] = sides[who][what] or v if what == "senior" else sides[who][what] + Decimal(v)
        for row in self.rows:
            who, what = SIDE[via.NODES[row.sheet_node.key].k]
            sides[who][what] += reader.counted(row) if what == "preventive" else row.value or ZERO
            sides[who]["allowed"] += reader.counted(row)
            sides[who]["senior"] = sides[who]["senior"] or what == "medical" or bool(via.boxes_of(reader.e, row).get("senior"))
        return {"sides": sides}
