"""
What is different from what the department has, and which kind of correction each difference is. Nobody is asked for the kind.

  C1  the deductor or the responsible person
  C2  challans, without their payments
  C3  payments: changed, set to nil or added; and the challan with them, if both changed
  C4  yearly salaries: a changed one is taken out and put in again
  C5  a PAN, and nothing else of the payment
  C9  a new challan with its payments

Three readings of one record are held side by side: BASE is the line of the consolidated file, ECHO is how our record read in the format when
the correction began, NOW is how it reads today. A field counts as changed when NOW is neither the one nor the other, so a different way of
writing a name is no correction. An unchanged field goes back to the department exactly as it came. The one exception is the PAN: it is always
held against the file, because it may have been put right with the payee before the correction began.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from apps.gst.rules import rupees

from .. import challans, deductions, fields, law
from ..models import CORRECTION, NEW_LAW, TdsReturn
from ..making import writer

ZERO = Decimal(0)
FH, BH, CD, DD, SD, S16, C6A = "FH", "BH", "CD", "DD", "SD", "S16", "C6A"
C1, C2, C3, C4, C5, C9 = "C1", "C2", "C3", "C4", "C5", "C9"
ORDER = (C1, C2, C3, C4, C5, C9)
CALLED = {C1: "Deductor", C2: "Challan", C3: "Payments", C4: "Salaries", C5: "PAN", C9: "New challan"}
OWN = {"line", "record", "batch", "number", "challan", "salary", "blank", "mode", "nil", "rows", "pan", "pan_ref", "last_pan", "deposited_on", "rows_deposited", "rows_deducted", "rows_tax", "rows_surcharge", "rows_cess", "cheque"}
# of the batch header: what says which statement it is, and what is counted
NOT_THE_DEDUCTOR = {"line", "record", "batch", "challans", "form", "correction_type", "updation", "original_token", "previous_token", "token", "token_date", "last_tan", "tan", "receipt", "ay", "fy", "period", "unmatched", "deposit_total", "salaries",
                    "salary_total", "seniors", "seniors_total", "earlier_filed", "last_deductor_type", "ao_approval", "address_changed", "p_address_changed", "blank"}
MONEY = ("tax", "surcharge", "cess", "total", "deposited", "amount", "value", "rate", "deducted_on", *(f"cash{i}" for i in range(1, 7)))
SUMS = {"rows_deposited": "deposited", "rows_deducted": "total", "rows_tax": "tax", "rows_surcharge": "surcharge", "rows_cess": "cess"}
KEYS = ("bsr", "serial_no", "ddo_serial", "date", "total")  # by these a challan is found at the bank


@dataclass
class Batch:
    type: str
    records: list[tuple[str, dict, tuple]] = field(default_factory=list)  # record, its fields, (screen, row, where)
    head: dict = field(default_factory=dict)


@dataclass
class Compared:
    items: list[dict] = field(default_factory=list)      # what the screen and the paper show
    batches: list[Batch] = field(default_factory=list)
    problems: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    touched: dict[str, set] = field(default_factory=lambda: {k: set() for k in ("deductions", "challans", "payees", "pans", "salary", "deductor")})
    before: list[dict] = field(default_factory=list)      # what was different already when the correction began

    @property
    def types(self) -> list[str]:
        return [b.type for b in self.batches]


# ---------------------------------------------------------------- a return file as fields

def read(made: writer.Made) -> dict:
    """The lines of a regular return, by the number of our own record (JSON has only text for that)."""
    out: dict = {BH: {}, CD: {}, DD: {}, SD: {}}
    names = {k: [f[0] for f in v] for k, v in made.layout.records.items()}
    for line, (_, row, _w) in zip(made.lines, made.places, strict=True):
        parts = line.split("^")
        kind = parts[1]
        if kind == FH:
            continue
        v = {k: x for k, x in zip(names[kind], parts, strict=True) if k and k != "blank"}
        if kind == BH:
            out[BH] = v
        elif kind == SD:
            out[SD][str(row)] = {SD: v, S16: [], C6A: []}
        elif kind in (S16, C6A):
            out[SD][str(row)][kind].append(v)
        else:
            out[kind][str(row or 0)] = v
    return out


def _same(a: str, b: str) -> bool:
    a, b = " ".join((a or "").upper().split()), " ".join((b or "").upper().split())
    if a == b:
        return True
    number = lambda t: t.replace(".", "", 1).replace("-", "", 1).isdigit() or not t
    if not (number(a) and number(b)):
        return False
    try:
        return Decimal(a or 0) == Decimal(b or 0)
    except InvalidOperation:
        return False


def differences(kind: str, now: dict, base: dict, echo: dict | None = None) -> dict[str, tuple[str, str]]:
    """field -> (what the department has, what it is now). Without echo: every difference."""
    leave = NOT_THE_DEDUCTOR if kind == BH else OWN
    return {k: (base.get(k, ""), v) for k, v in now.items() if k not in leave and not _same(v, base.get(k, "")) and (echo is None or not _same(v, echo.get(k, "")))}


# ---------------------------------------------------------------- the comparison

def of(ret: TdsReturn, rows=None, held=None, made: writer.Made | None = None) -> Compared:
    """made: the return as it would read if it were filed anew."""
    rows = deductions.of_return(ret) if rows is None else rows
    held = list(challans.of_return(ret)) if held is None else held
    return _Work(ret, rows, held, made or writer.regular(ret, rows, held)).run()


class _Work:
    def __init__(self, ret: TdsReturn, rows, held, made: writer.Made):
        self.ret, self.rows, self.held, self.made = ret, rows, held, made
        self.layout = writer.layout_of(ret, CORRECTION)
        self.facts, self.words = self.layout.facts, law.of_year(ret.fy).words
        b = ret.base
        self.base, self.links, self.echo, self.was = b.records, b.links, b.echo, b.was
        self.now = read(made)
        self.out = Compared()
        self.of_type: dict[str, Batch] = {}
        self.labels = {(kind, f[0]): f[1] for kind, fs in made.layout.records.items() for f in fs}

    def run(self) -> Compared:
        self.deductor()
        self.challans_and_payments()
        if self.base[SD] or self.now[SD]:
            self.salaries()
        self.out.batches = [self.of_type[t] for t in ORDER if t in self.of_type]
        self.filter_problems()
        return self.out

    def batch(self, kind: str) -> Batch:
        return self.of_type.setdefault(kind, Batch(kind))

    def say(self, screen: str, row, name: str, where: str, text: str, column: str = ""):
        self.out.problems.append({"screen": screen, "row": row, "field": name, "where": where, "text": text, "column": column})

    # ------------------------------------------------ what a person sees

    def label(self, kind: str, name: str) -> str:
        if kind == DD and name in writer.PAYEE:
            return writer.PAYEE[name][1]
        if name == "code":
            return self.words["code"]
        found = {CD: writer.OF_CHALLAN, DD: writer.OF_ROW, SD: writer.OF_SALARY}.get(kind, {}).get(name)
        if kind == CD and name in dict(challans.AMOUNTS):
            return dict(challans.AMOUNTS)[name]
        return (found and found[1]) or {"tax": "Tax", "surcharge": "Surcharge", "cess": "Cess", "deposited": "Tax deposited", "interest_here": "Interest allocated", "others_here": "Others allocated", "gross": "Gross total income"}.get(name) or self.labels.get((kind, name), name)

    def item(self, kind: str, did: str, types: list[str], where: str, changed: dict, *, row=None, key: str = "", of: str = "", old: bool = False, back: bool = True) -> dict:
        return {"kind": kind, "did": did, "types": types, "where": where, "row": row, "key": key, "back": back, "old": old,
                "fields": [{"name": k, "label": self.label(of, k), "was": self.shown(of, k, a), "now": self.shown(of, k, b), "pan": k == "pan" or k.endswith("_pan")} for k, (a, b) in changed.items()]}

    def shown(self, of: str, name: str, text: str) -> str:
        text = str(text or "")
        size = next((f for f in self.made.layout.records.get(of, []) if f[0] == name), None)
        if size and size[2] == "DATE" and len(text) == 8 and text.isdigit():
            return f"{text[:2]}-{text[2:4]}-{text[4:]}"
        if name == "rate" and text:
            return f"{Decimal(text).normalize():f}%"
        if size and (size[2] == "DECIMAL" or (of == CD and name in dict(challans.AMOUNTS))) and text.replace(".", "", 1).replace("-", "", 1).isdigit():
            return rupees(Decimal(text))
        listed = {"state": "STATE", "p_state": "STATE", "government_state": "STATE", "deductor_type": "DEDUCTOR", "ministry": "MINISTRY", "minor_head": "MINOR", "reason": "REASON", "remittance": "REMITTANCE", "country": "COUNTRY" if of == DD else ""}.get(name)
        if listed and text:
            return law.code_name(listed, self.ret.law, text, self.ret.purpose) or text
        return {"Y": "Yes", "N": "No"}.get(text, text) if size and size[3] == "1" and name not in ("deductor_type", "reason", "status", "mode") else text

    # ------------------------------------------------ C1

    def deductor(self):
        base, now, echo = self.base[BH], self.now[BH], self.echo[BH]
        changed, every = differences(BH, now, base, echo), differences(BH, now, base)
        self.label_of_head()
        old = {k: v for k, v in every.items() if k not in changed}
        if old:
            self.out.before.append(self.item("deductor", "changed", [C1], "Deductor and responsible person", old, of=BH, old=True, back=False))
        if old and self.ret.answers.get("differs_too"):
            changed = every
        if not changed:
            return
        address = lambda p: any(k in changed for k in (f"{p}{x}" for x in ("door", "2", "road", "area", "5", "state", "pincode", "country")))
        head = {**base, **{k: v for k, v in now.items() if k not in NOT_THE_DEDUCTOR}, "address_changed": "Y" if address("") else "N", "p_address_changed": "Y" if address("p_") else "N", "last_deductor_type": base.get("deductor_type", "")}
        self.of_type[C1] = Batch(C1, [], head)
        self.out.touched["deductor"].add(0)
        self.out.items.append(self.item("deductor", "changed", [C1], "Deductor and responsible person", changed, of=BH, key="0"))

    def label_of_head(self):
        from .. import deductor
        said = {b.key: ("Responsible person: " if b.key.startswith("p_") else "") + b.label for part in deductor.boxes(self.ret.law, self.ret.tan.deductor_type) for b in part}
        fifth, second = ("district", "post") if self.ret.law == NEW_LAW else ("city", "building")
        for p in ("", "p_"):
            for short, name in (("2", second), ("5", fifth)):
                said[f"{p}{short}"] = said.get(f"{p}{name}", name)
        self.labels.update({(BH, k): v for k, v in said.items()} | {(BH, "deductor_type"): "Deductor type"})

    # ------------------------------------------------ C2, C3, C5, C9

    def challans_and_payments(self):
        """First what each payment needs, then the challans around them."""
        mine: dict = {}
        for r in self.rows:
            mine.setdefault(r.challan_id, []).append(r)
        self.edits: dict[str, list] = {}   # number of a challan in the file -> its changed payments
        self.pans: dict[str, list] = {}
        self.fresh: dict = {}              # our challan (0: none) -> payments that go under it as new
        self.place = {str(r.pk): ("deductions", r.pk, f"{r.deductee.name}, {r.paid_on:%d-%m-%Y}") for r in self.rows}
        here = {str(r.pk): r for r in self.rows}
        for r in self.rows:
            self.payment(r)
        for pk, number in self.links["rows"].items():
            if pk not in here:
                base = self.base[DD][number]
                where = f"{base['name']}, {self.shown(DD, 'paid_on', base['paid_on'])}"
                if self.stays(base, where, None):
                    continue
                self.nil(number, ("deductions", None, where))
                self.out.items.append(self.item("payment", "removed", [C3], where, {k: (base.get(k, ""), "") for k in ("amount", "total") if base.get(k)}, of=DD, key=pk))
        changed = {}
        for c in self.held:
            got = self.challan(c)
            if got:
                changed[got[0]] = got[1]
        known = {str(c.pk) for c in self.held}
        gone = [k for k in self.links["challans"] if k not in known]
        if gone:
            self.out.notes.append(f"{len(gone)} challan{' of the filed return is' if len(gone) == 1 else 's of the filed return are'} not here any more. A correction cannot take a challan out; {'it stays' if len(gone) == 1 else 'they stay'} at the department, without use.")
        self.put_together(changed)

    def stays(self, base: dict, where: str, r) -> bool:
        """With the reason for a missing PAN the format allows a new PAN, and nothing about the tax."""
        if base.get("reason") != self.facts["no_pan_reason"]:
            return False
        self.say("deductions", r.pk if r else None, "tax" if r else "", where, "This payment was filed with the higher rate for a missing PAN. The official format lets its PAN be corrected, but not its tax, its reason or its challan, and it cannot be taken out.")
        return True

    def payment(self, r):
        pk, now, place = str(r.pk), self.now[DD][str(r.pk)], self.place[str(r.pk)]
        number = self.links["rows"].get(pk)
        if number is None:
            self.fresh.setdefault(r.challan_id or 0, []).append((now, place))
            self.touch(r)
            self.out.items.append(self.item("payment", "added", [], place[2], {k: ("", now.get(k, "")) for k in ("pan", "code", "amount", "total", "paid_on") if now.get(k)}, row=r.pk, key=pk, of=DD, back=False))
            return
        base = self.base[DD][number]
        changed = differences(DD, now, base, self.echo[DD].get(pk, {}))
        old_pan, new_pan = base["pan"].upper(), now["pan"].upper()
        no_pan = self.facts["no_pan_reason"]
        if "reason" in changed and base.get("reason") == no_pan and not now.get("reason") and fields.is_pan(new_pan):
            del changed["reason"]  # the letter goes by itself once there is a PAN; the format wants it left as it was filed
        moved = str(base["challan"]) not in self.numbers_of(r.challan_id)
        if old_pan != new_pan:
            if not fields.is_pan(new_pan):
                self.say("payees", r.deductee_id, "pan", r.deductee.name, "A PAN that was filed can only be replaced by another valid PAN.", "PAN")
                self.touch(r)
                return
            self.pans.setdefault(base["challan"], []).append((base, new_pan, place))
            self.out.touched["pans"].add(r.deductee_id)
        if not changed and not moved:
            if old_pan != new_pan:
                self.out.items.append(self.item("payment", "changed", [C5], place[2], {"pan": (base["pan"], now["pan"])}, row=r.pk, key=pk, of=DD, back=False))
            return
        self.touch(r)
        shown = {**({"pan": (base["pan"], now["pan"])} if old_pan != new_pan else {}), **changed}
        if (moved or "reason" in changed or any(k in changed for k in ("tax", "surcharge", "cess", "total", "deposited", "rate"))) and self.stays(base, place[2], r):
            return
        if moved or "reason" in changed:
            # the format has no way to change either: the old line is set to nil and the payment put in anew
            self.nil(number, place)
            self.fresh.setdefault(r.challan_id or 0, []).append((now, place))
            if old_pan != new_pan:  # the old line has no payment left, so its PAN is of no matter
                self.pans[base["challan"]] = [x for x in self.pans[base["challan"]] if x[0] is not base]
            if moved:
                shown["challan"] = (self.challan_said(base["challan"]), f"{r.challan.date:%d-%m-%Y}, no. {r.challan.serial_no}" if r.challan else "none")
        else:
            pair = {k: now.get(k, "") for k in MONEY if k in now} if any(k in changed for k in MONEY) else {}
            v = {**base, **{k: b for k, (_, b) in changed.items()}, **pair, "pan": new_pan if old_pan != new_pan else base["pan"], "mode": _kept(base)}
            self.edits.setdefault(base["challan"], []).append((self.last(v, base), base, place))
        types = [C3] + ([C5] if old_pan != new_pan and not (moved or "reason" in changed) else [])
        item = self.item("payment", "changed", types, place[2], shown, row=r.pk, key=pk, of=DD)
        for f in item["fields"]:
            if f["name"] == "challan":
                f["label"], f["was"], f["now"] = "Challan", *shown["challan"]
        self.out.items.append(item)

    def touch(self, r):
        self.out.touched["deductions"].add(r.pk)
        self.out.touched["payees"].add(r.deductee_id)

    def numbers_of(self, challan) -> list[str]:
        return self.links["nil"] if challan is None else self.links["challans"].get(str(challan), [])

    def challan_said(self, number: str) -> str:
        v = self.base[CD].get(number) or {}
        return "none" if v.get("nil", "").upper() == "Y" else f"{self.shown(CD, 'date', v.get('date', ''))}, no. {v.get('serial_no') or v.get('ddo_serial') or ''}"

    def last(self, v: dict, base: dict) -> dict:
        """What the file said last goes along, so that the department finds the line."""
        return {**v, "last_pan": base["pan"], "last_pan_ref": base.get("pan_ref", ""), "pan_ref": base.get("pan_ref", ""), "last_deducted": base.get("total", ""), "last_deposited": base.get("deposited", "")}

    def nil(self, number: str, place: tuple):
        """A line is not deleted. Its amounts are set to nil."""
        base = self.base[DD][number]
        v = {**base, **{k: "0.00" for k in (*(x for x in MONEY if x not in ("rate", "deducted_on")),) if base.get(k)}, "rate": "0.0000" if "rate" in base else "", "deducted_on": "", "mode": _kept(base)}
        self.edits.setdefault(base["challan"], []).append((self.last(v, base), base, place))

    def challan(self, c) -> tuple[str, dict] | None:
        """(its number in the file, what changed)"""
        now, numbers = self.now[CD].get(str(c.pk)), self.links["challans"].get(str(c.pk))
        if now is None:
            return None
        where = f"Challan of {c.date:%d-%m-%Y}" + (f", no. {c.serial_no}" if c.serial_no else "")
        if not numbers:
            if (c.purpose, c.fy, c.quarter) == (self.ret.purpose, self.ret.fy, self.ret.quarter) or c.pk in self.fresh:
                self.fresh.setdefault(c.pk, [])
                self.out.touched["challans"].add(c.pk)
                self.out.items.append(self.item("challan", "added", [C9], where, {k: ("", now.get(k, "")) for k in ("date", "bsr", "serial_no", "ddo_serial", "total") if now.get(k)}, row=c.pk, key=str(c.pk), of=CD, back=False))
            return None
        base = self.base[CD][numbers[0]]
        changed = differences(CD, now, base, self.echo[CD].get(str(c.pk), {}))
        if now.get("mode") and base.get("mode") and not _same(now["mode"], base["mode"]) and not _same(now["mode"], self.echo[CD].get(str(c.pk), {}).get("mode", "")):
            changed["mode"] = (base["mode"], now["mode"])
        if not changed:
            return None
        self.out.touched["challans"].add(c.pk)
        self.out.items.append(self.item("challan", "changed", [], where, changed, row=c.pk, key=str(c.pk), of=CD))
        if len(numbers) > 1:
            self.say("challans", c.pk, "", where, f"The filed return has this challan {len(numbers)} times, once for each section. Which line is to be changed cannot be said here: correct it on TRACES.")
            return None
        was = self.was["challans"].get(str(c.pk)) or {}
        if was.get("check_state") == "MATCHED" and (keys := [k for k in KEYS if k in changed]):
            self.say("challans", c.pk, keys[0], where, "The bank confirmed this challan as it was filed. Its BSR code, date, serial number and total cannot be changed any more; how the total is divided can.")
        return numbers[0], changed

    def put_together(self, changed: dict[str, dict]):
        place = {n: ("challans", int(pk), f"Challan of {self.challan_said(n)}") for pk, ns in self.links["challans"].items() for n in ns}
        in_c2 = {n for n, letter in zip((f[0] for f in self.layout.records[CD]), self.facts["types"][C2][CD], strict=True) if letter != "-"}
        added: dict[str, list] = {}
        for ours, lines in self.fresh.items():
            numbers = self.numbers_of(ours or None)
            if numbers:
                added[numbers[0]] = lines
        for number, what in sorted(changed.items(), key=lambda x: int(x[0])):
            if number in self.edits or number in added or not set(what) - in_c2:
                continue
            # the allocation of interest is not in a correction of the challan alone: the first payment goes along as it is
            first = next((v for k, v in self.base[DD].items() if v["challan"] == number), None)
            if first is None:
                self.say("challans", place[number][1], next(iter(set(what) - in_c2)), place[number][2], "This can be corrected only together with a payment under the challan, and there is none.")
            else:
                self.edits[number] = [(self.last({**first, "mode": _kept(first)}, first), first, ("deductions", None, first["name"]))]
        for number in sorted(self.base[CD], key=int):
            base, what, at = self.base[CD][number], changed.get(number), place.get(number, ("deductions", None, "Payments without a challan"))
            nil = base.get("nil", "").upper() == "Y"  # there is nothing to find it by
            last = {k: "" if nil else base.get(name, "") for k, name in (("last_bsr", "bsr"), ("last_serial", "serial_no"), ("last_ddo_serial", "ddo_serial"), ("last_date", "date"), ("last_total", "total"))}
            cd = {**base, **{k: b for k, (_, b) in (what or {}).items()}, **last, "updation": "1" if what else "0"}
            edits, new = self.edits.get(number, []), added.get(number, [])
            if edits or new:
                self.c3(number, cd, edits, new, at)
            elif what:
                self.batch(C2).records.append((CD, cd, at))
            if pans := self.pans.get(number):
                b = self.batch(C5)
                b.records.append((CD, {**base, **last, "rows": str(len(pans))}, at))
                b.records += [(DD, {**v, "pan": pan, "last_deducted": v.get("total", ""), "last_deposited": v.get("deposited", "")}, where) for v, pan, where in sorted(pans, key=lambda x: int(x[0]["number"]))]
        self.c9(added)
        for x in self.out.items:  # which kinds they became is known only now
            if x["kind"] == "challan" and x["did"] == "changed":
                number = (self.links["challans"].get(x["key"]) or [""])[0]
                x["types"] = [C3 if number in self.edits or number in added else C2]
            elif x["kind"] == "payment" and x["did"] == "added":
                r = next(r for r in self.rows if r.pk == x["row"])
                x["types"] = [C3 if self.numbers_of(r.challan_id) else C9]

    def c3(self, number: str, cd: dict, edits: list, new: list, at: tuple):
        """Changed payments in the order of the file; new ones go on after the last number of the challan."""
        after = max((int(v["number"]) for v in self.base[DD].values() if v["challan"] == number), default=0)
        rows = [(v, base, place) for v, base, place in sorted(edits, key=lambda x: int(x[0]["number"]))]
        fresh = [({**v, "number": str(after + n), "challan": number, "mode": "A"}, None, place) for n, (v, place) in enumerate(new, 1)]
        for v, _, place in fresh:
            if not Decimal(v.get("amount") or 0):
                self.say(*place[:2], "amount", place[2], "A payment that is added needs an amount.", "Amount")
        sums = {k: sum((_number(v.get(f)) - (_number(base.get(f)) if base else ZERO) for v, base, _ in rows + fresh), ZERO) for k, f in SUMS.items()}
        b = self.batch(C3)
        b.records.append((CD, {**cd, "rows": str(len(rows) + len(fresh)), **{k: f"{x:.2f}" for k, x in sums.items()}}, at))
        b.records += [(DD, v, place) for v, _, place in rows + fresh]

    def c9(self, added: dict):
        after = max((int(n) for n in self.base[CD]), default=0)
        by_pk = {c.pk: c for c in self.held}
        for ours, lines in self.fresh.items():
            if self.numbers_of(ours or None):
                continue
            after += 1
            now = self.now[CD][str(ours)]
            at = ("challans", ours, f"Challan of {by_pk[ours].date:%d-%m-%Y}") if ours else ("deductions", None, "Payments without a challan")
            b = self.batch(C9)
            b.records.append((CD, {**now, "number": str(after), "rows": str(len(lines)), **{k: f"{sum((_number(v.get(f)) for v, _ in lines), ZERO):.2f}" for k, f in SUMS.items()}}, at))
            b.records += [(DD, {**v, "number": str(n), "challan": str(after), "mode": "O"}, place) for n, (v, place) in enumerate(lines, 1)]

    # ------------------------------------------------ C4, and C5 of a salary

    def salaries(self):
        after, fresh, c5 = max((int(n) for n in self.base[SD]), default=0), [], []
        for who, now in self.now[SD].items():
            place, number, echo = ("salary", int(who), now[SD]["name"]), self.links["salaries"].get(who), self.echo[SD].get(who)
            item = lambda did, kind, changed: self.item("salary", did, [kind], now[SD]["name"], changed, row=int(who), key=who, of=SD, back=False)
            if number is None:
                if echo is not None and echo == now and not self.ret.answers.get("differs_too"):
                    self.out.before.append({**item("added", C4, {"gross": ("", now[SD]["gross"])}), "old": True})
                    continue
                fresh.append((now, place))
                self.out.items.append(item("added", C4, {"gross": ("", now[SD]["gross"])}))
                continue
            base = {SD: self.base[SD][number], S16: self.base[S16].get(number, []), C6A: self.base[C6A].get(number, [])}
            every = self._salary_changes(now, base)
            changed = every if echo is None else {k: v for k, v in every.items() if k in self._salary_changes(now, echo)}
            pan = base[SD]["pan"].upper() != now[SD]["pan"].upper()
            if every and not changed:
                self.out.before.append({**item("changed", C4, every), "old": True})
                if self.ret.answers.get("differs_too"):
                    changed = every
            if not changed and not pan:
                continue
            self.out.touched["salary"].add(int(who))
            if changed:
                self.batch(C4).records.append((SD, self.taken_out(base[SD]), place))
                fresh.append((now, place))
                self.out.items.append(item("changed", C4, {**({"pan": (base[SD]["pan"], now[SD]["pan"])} if pan else {}), **changed}))
            else:
                if not fields.is_pan(now[SD]["pan"]):
                    self.say("payees", int(who), "pan", now[SD]["name"], "A PAN that was filed can only be replaced by another valid PAN.", "PAN")
                c5.append((SD, {**base[SD], "pan": now[SD]["pan"], "last_gross": base[SD]["gross"]}, place))
                self.out.items.append(item("changed", C5, {"pan": (base[SD]["pan"], now[SD]["pan"])}))
        for who, number in self.links["salaries"].items():
            if who not in self.now[SD]:
                base = self.base[SD][number]
                self.batch(C4).records.append((SD, self.taken_out(base), ("salary", None, base["name"])))
                self.out.items.append(self.item("salary", "removed", [C4], base["name"], {"gross": (base["gross"], "")}, key=who, of=SD, back=False))
        if C4 in self.of_type or fresh:
            b = self.batch(C4)
            b.records.sort(key=lambda x: int(x[1]["number"]))
            for n, (now, place) in enumerate(fresh, 1):
                self.out.touched["salary"].add(place[1])
                number = str(after + n)
                b.records.append((SD, {**now[SD], "number": number, "mode": "A"}, place))
                b.records += [(kind, {**x, "salary": number}, place) for kind in (S16, C6A) for x in now[kind]]
        if c5:
            self.batch(C5).records += sorted(c5, key=lambda x: int(x[1]["number"]))

    def taken_out(self, base: dict) -> dict:
        return {"number": base["number"], "mode": "F" if base.get("mode") == "F" else "D", "last_gross": base["gross"]}

    def _salary_changes(self, now: dict, base: dict) -> dict:
        out = differences(SD, now[SD], base[SD])
        for kind, name in ((S16, "s16_total"), (C6A, "c6a_total")):
            lines = lambda b: sorted(tuple(x.get(k, "").upper() if k == "section" else f"{_number(x.get(k)).normalize():f}" for k in ("section", "amount", "deductible", "gross", "qualifying")) for x in b[kind])
            if lines(now) != lines(base) and name not in out:
                out[name] = (base[SD].get(name, ""), now[SD].get(name, ""))
        return out

    # ------------------------------------------------ what the format would refuse, of what is sent

    def filter_problems(self):
        """The return as a whole was taken once. Only what is sent now has to be right."""
        t = self.out.touched
        for p in self.made.problems:
            screen, row = p["screen"], p["row"]
            if screen == "deductor":
                keep = bool(t["deductor"])
            elif screen == "payees":
                keep = row in t["payees"] or (row in t["pans"] and p["field"] == "pan")
            elif screen in ("deductions", "challans", "salary"):
                keep = row in t[screen] if row else screen == "deductions" and 0 in self.fresh
            else:
                keep = False
            if keep:
                self.out.problems.append(p)
        if not self.out.items and not self.out.problems:
            self.say("deductions", None, "", "", "Nothing is different from what the department has, so there is nothing to correct.")


def _kept(base: dict) -> str:
    """The letter for a line that is there and changes. F stands for one the department matched in full; it stays what it is."""
    return "F" if base.get("mode") == "F" else "U"


def _number(text) -> Decimal:
    try:
        return Decimal(text or 0)
    except InvalidOperation:
        return ZERO

