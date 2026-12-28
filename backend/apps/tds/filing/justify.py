"""
The Justification Report: what the department finds wrong in a filed return, and what to do about each amount.

NO REAL REPORT HAS BEEN SEEN. TRACES gives a text file that its own Excel tool turns into a workbook, and that workbook is read here by the
words in it: the summary by the names of the defaults, the sheets behind it by their headings. A person looks at what was read, puts right what
was read wrongly, and saves. Without a file the amounts can be typed.

The amounts are those of the department. Nothing is worked out here but their sum.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction

from apps.core.exceptions import BusinessRuleError
from apps.gst.intake.sheets import find_headings, number, plain, read_sheets, unpack
from apps.gst.rules import rupees
from apps.imports.staging import Unreadable

from .. import bank, challans, deductions, fields, law, reports, returns
from ..models import CORRECTED, REJECTED, WITH_DEFAULTS, TdsDefault, TdsReturn
from ..rights import masked
from . import asked, service

ZERO = Decimal(0)
SHORT_PAY, SHORT_DED, FEE, DEMAND = "SHORT_PAYMENT", "SHORT_DEDUCTION", "LATE_FEE", "DEMAND"
PAY_SHORT, PAY_LATE, PAY_MORE, DED_SHORT, DED_LATE, DED_MORE = "PAY_SHORT", "PAY_LATE", "PAY_MORE", "DED_SHORT", "DED_LATE", "DED_MORE"
KINDS = {  # -> (what it is called, which word of the law names its section)
    SHORT_PAY: ("Short payment", ""), SHORT_DED: ("Short deduction", ""),
    PAY_SHORT: ("Interest on short payment", "late_interest"), PAY_LATE: ("Interest on late payment", "late_interest"), PAY_MORE: ("Additional interest on late payment", "late_interest"),
    DED_SHORT: ("Interest on short deduction", "late_interest"), DED_LATE: ("Interest on late deduction", "late_interest"), DED_MORE: ("Additional interest on late deduction", "late_interest"),
    FEE: ("Late filing fee", "late_fee"), DEMAND: ("Interest on an unpaid demand", "demand_interest")}
OF_CHALLAN = (SHORT_PAY, PAY_SHORT, PAY_LATE, PAY_MORE)
CHALLAN, PAN, LINK, PAY = "CHALLAN", "PAN", "LINK", "PAY"
ACTIONS = {CHALLAN: "Correct the challan", PAN: "Correct the PAN", LINK: "Put it under another challan", PAY: "Pay it"}
MISMATCH, BALANCE, DIFFERENCE = "MISMATCH", "BALANCE", "DIFFERENCE"
MOST_LINES = 5000

HEADS = {
    "bsr": ("bsr code", "bsr", "branch code", "bsr code receipt no", "receipt no", "bsr code 24g receipt no"),
    "serial_no": ("challan serial no", "challan serial number", "challan no", "challan number", "serial no", "ddo serial no", "challan serial no ddo serial no", "transfer voucher no"),
    "date": ("date of deposit", "deposit date", "challan date", "tender date", "date on which deposited", "date of deposit transfer"),
    "deposited": ("challan amount", "total deposited", "tax deposited", "amount deposited", "total challan amount", "amount of challan"),
    "pan": ("pan", "pan of deductee", "deductee pan", "pan of the deductee", "pan of collectee"),
    "name": ("name", "name of deductee", "deductee name", "name of the deductee"),
    "reason": ("reason", "reasons", "remarks", "reason for short payment", "reason for default", "reason for short deduction"),
}
KNOWN = {plain(h): k for k, names in HEADS.items() for h in names}
OWED = ("payable", "short payment", "short deduction", "short collection", "default", "interest", "difference")


@dataclass
class Said:
    """What was read: the amounts by kind, and the lines that explain them."""
    amounts: dict = field(default_factory=dict)
    net: Decimal | None = None
    lines: list = field(default_factory=list)  # {kind, amount, bsr, serial_no, date, deposited, pan, name, reason}


# ---------------------------------------------------------------- reading

def _amounts(cells: list[str]) -> list[tuple[int, Decimal]]:
    out = []
    for i, c in enumerate(cells):
        try:
            n = number(c)
        except ValueError:
            continue
        if n is not None:
            out.append((i, n))
    return out


def _kind(text: str, group: str) -> tuple[str, str]:
    """(kind, group) that a line of the summary speaks of. group: the heading it stands under."""
    t = " ".join(text.lower().split())
    if "net payable" in t or t.startswith("total"):
        return "", ""
    if "filing" in t and "fee" in t:
        return FEE, ""
    if "interest" in t and (re.search(r"payment\s+default|default\s+in\s+payment", t) or ("deduction" not in t and "collection" not in t and "short payment" not in t and "late payment" not in t and "201" in t)):
        return PAY_LATE, "PAY"
    if "interest" in t and re.search(r"(deduction|collection)\s+default", t):
        return DED_LATE, "DED"
    if "interest" in t and ("demand" in t or re.search(r"220\s*\(2\)", t)):
        return DEMAND, ""
    part = "MORE" if "additional" in t else "SHORT" if "short" in t else "LATE" if "late" in t else ""
    about = "DED" if "deduction" in t or "collection" in t else "PAY" if "payment" in t else ""
    if group and part:
        return f"{about or group}_{part}", group
    if "interest" in t and part and about:
        return f"{about}_{part}", group
    if part == "SHORT" and about:
        return (SHORT_PAY if about == "PAY" else SHORT_DED), ""
    return "", group


def _summary(rows: list[list[str]]) -> tuple[dict, Decimal | None]:
    amounts, heads, net, group, column = {}, {}, None, "", None
    for cells in rows:
        words = [c for c in cells if c and re.search(r"[A-Za-z]{3}", c)]
        text, found = " ".join(words), _amounts(cells)
        if column is None or len(words) > 2:
            payable = [i for i, c in enumerate(cells) if "payable" in c.lower() and "net payable" not in c.lower()]
            if payable and not (len(words) == 1 and found):
                column = payable[-1]
        if not words:
            continue
        value = next((n for i, n in found if i == column), None) if column is not None else None
        value = value if value is not None else found[-1][1] if found and len(found) > (1 if re.fullmatch(r"\(?\d{1,2}\)?\.?", next((c for c in cells if c), "")) else 0) else None
        if "net payable" in text.lower():
            net = value if value is not None else net
            continue
        kind, group = _kind(text, group)
        if not kind:
            continue
        if kind in (PAY_LATE, DED_LATE) and group and re.search(r"(payment|deduction|collection)\s+default|default\s+in|201", text.lower()):
            heads[group] = (kind, value)  # the sum of the lines below it, if there are any
            continue
        if value is not None:
            amounts[kind] = amounts.get(kind, ZERO) + value
    for group, (kind, value) in heads.items():
        if value and not any(k.startswith(f"{group}_") for k in amounts):
            amounts[kind] = value
    return amounts, net


def _details(title: str, rows: list[list[str]]) -> list[dict]:
    """The challans or the deductees behind an amount."""
    at = find_headings(rows, KNOWN.__contains__, 2)
    if at is None:
        return []
    where: dict = {}
    for i, c in enumerate(rows[at]):
        key = KNOWN.get(plain(c))
        if key and key not in where:
            where[key] = i
    if not ({"serial_no", "date"} <= set(where) or {"bsr", "serial_no"} <= set(where) or "pan" in where):
        return []
    above = " ".join([title, *(" ".join(c for c in r if c) for r in rows[:at])]).lower()
    kind, _ = _kind(above, "")
    if "interest" in above and "short payment" in above:
        kind = PAY_SHORT
    kind = kind or (SHORT_DED if "pan" in where and "serial_no" not in where else "")
    owed = [i for i, c in enumerate(rows[at]) if i not in where.values() and any(w in c.lower() for w in OWED)]
    if not kind or not owed:
        return []
    out = []
    for r in rows[at + 1:]:
        cells = {k: r[i].strip() for k, i in where.items() if i < len(r)}
        values = [n for i, n in _amounts(r) if i == owed[-1]]
        if not values or values[0] <= 0 or not (cells.get("serial_no") or cells.get("pan")) or cells.get("serial_no", "").lower().startswith("total"):
            continue
        day = bank._day(cells.get("date", "")) if cells.get("date") else None
        try:
            deposited = number(cells.get("deposited"))
        except ValueError:
            deposited = None
        out.append({"kind": kind, "amount": values[0], "bsr": cells.get("bsr", ""), "serial_no": cells.get("serial_no", ""), "date": day, "deposited": deposited, "pan": cells.get("pan", "").upper(), "name": cells.get("name", ""),
                    "reason": cells.get("reason", "")})
    return out


def read(name: str, raw: bytes) -> Said:
    out, best = Said(), 0
    for inside, content in unpack(name, raw):
        if inside.lower().endswith(".txt"):
            raise Unreadable(f"{inside}: this is the text file from TRACES. Open it with the Excel tool of TRACES (Generate Report), save the workbook it makes, and choose that one here.")
        for title, rows in read_sheets(inside, content).items():
            lines = _details(title, rows)
            if lines:
                out.lines += lines
                continue
            amounts, net = _summary(rows)
            if len(amounts) > best:
                best, out.amounts, out.net = len(amounts), amounts, net if net is not None else out.net
    if not out.amounts and not out.lines:
        raise Unreadable(f"{name}: no summary of defaults was found in it. Type the amounts instead.")
    if len(out.lines) > MOST_LINES:
        raise Unreadable(f"{name}: there are more than {MOST_LINES} lines in it.")
    return out


# ---------------------------------------------------------------- whose amount it is

def _challan_of(held: list, x: dict):
    """The challan a line means. The one thing that is wrong may be the BSR code, so not everything has to agree."""
    best, most, twice = None, 0, False
    for c in held:
        same = 2 * bool(x["serial_no"] and c.serial_no and c.serial_no.lstrip("0") == x["serial_no"].lstrip("0")) + 2 * bool(x["date"] and c.date == x["date"])
        same += 2 * bool(x["deposited"] and x["deposited"] in (c.total, c.tax_paid)) + bool(x["bsr"] and c.bsr and c.bsr.lstrip("0") == x["bsr"].lstrip("0"))
        if same > most:
            best, most, twice = c, same, False
        elif same == most and most:
            twice = True
    return best if most >= 4 and not twice else None


def differs(c, x: dict) -> dict:
    """What the department has otherwise than the challan here: {our field: what the report says}."""
    out = {}
    if x.get("bsr") and x["bsr"].lstrip("0") != c.bsr.lstrip("0"):
        out["bsr"] = x["bsr"]
    if x.get("serial_no") and x["serial_no"].lstrip("0") != c.serial_no.lstrip("0"):
        out["serial_no"] = x["serial_no"]
    if x.get("date") and x["date"] != c.date:
        out["date"] = f"{x['date']:%d-%m-%Y}"
    return out


def _reason(text: str) -> str:
    t = text.lower()
    if "balance" in t or "insufficient" in t:
        return BALANCE
    if "mismatch" in t or "unmatched" in t or "not match" in t:
        return MISMATCH
    return DIFFERENCE if "differ" in t else ""


def proposed(ret: TdsReturn, said: Said) -> list[dict]:
    """The report as lines to look at: each kind by its challans or deductees, and what they leave of its amount as a line of its own."""
    held, rows = list(challans.of_return(ret)), deductions.of_return(ret)
    out, by_kind = [], {}
    for x in said.lines:
        line = {"kind": x["kind"], "amount": x["amount"], "challan": None, "deduction": None, "details": {k: (f"{v:%d-%m-%Y}" if isinstance(v, dt.date) else f"{v:f}" if isinstance(v, Decimal) else v) for k, v in x.items()
                                                                                                          if k in ("bsr", "serial_no", "date", "deposited", "reason") and v}}
        c = _challan_of(held, x)
        if c is not None:
            line["challan"] = c.pk
            line["details"]["differs"] = differs(c, x)
        if fields.is_pan(x["pan"]):
            mine = [r for r in rows if r.deductee.pan == x["pan"] and (c is None or r.challan_id == c.pk)]
            line["deduction"] = mine[0].pk if mine else None
            if not mine:
                line["details"]["pan"] = masked(x["pan"])
        elif x["name"]:
            line["details"]["name"] = x["name"][:75]
        out.append(line)
        by_kind[x["kind"]] = by_kind.get(x["kind"], ZERO) + x["amount"]
    for kind in KINDS:
        left = said.amounts.get(kind, ZERO) - by_kind.get(kind, ZERO)
        if left <= 0:
            continue
        line = {"kind": kind, "amount": left, "challan": None, "deduction": None, "details": {}}
        if kind == SHORT_PAY:
            fits = [c for c in held if left in (c.total, c.tax_paid)]
            line["challan"] = fits[0].pk if len(fits) == 1 else None
        out.append(line)
    return out


# ---------------------------------------------------------------- kept

def _shape(ret: TdsReturn, x: dict) -> dict:
    if not isinstance(x, dict) or x.get("kind") not in KINDS:
        raise BusinessRuleError("Pick the type of each default.")
    details = {k: str(v)[:200] for k, v in (x.get("details") or {}).items() if k in ("bsr", "serial_no", "date", "deposited", "reason", "pan", "name") and v} if isinstance(x.get("details"), dict) else {}
    if isinstance((x.get("details") or {}).get("differs"), dict):
        details["differs"] = {k: str(v)[:40] for k, v in x["details"]["differs"].items() if k in ("bsr", "serial_no", "date")}
    if "pan" in details:
        details["pan"] = masked(details["pan"])
    return {"kind": x["kind"], "amount": fields.amount(x.get("amount"), KINDS[x["kind"]][0]), "challan": x.get("challan") or None, "deduction": x.get("deduction") or None, "details": details}


@transaction.atomic
def save(ret: TdsReturn, lines: list, file: tuple[str, bytes] | None = None, net=None) -> list[TdsDefault]:
    """A later report takes the place of an earlier one. What was settled stays, with how it was settled."""
    if not ret.locked or ret.status == REJECTED:
        raise BusinessRuleError("There can be a Justification Report only of a return that was filed and not rejected.", status_code=409)
    if not isinstance(lines, list) or len(lines) > MOST_LINES:
        raise BusinessRuleError("The lines of the report are missing.")
    lines = [x for x in (_shape(ret, x) for x in lines) if x["amount"]]
    if not lines:
        raise BusinessRuleError("There is no amount in this report. If the return has no defaults, set its status to processed without defaults.")
    held, rows = set(challans.of_return(ret).values_list("pk", flat=True)), set(ret.deductions.values_list("pk", flat=True))
    if any(x["challan"] and x["challan"] not in held or x["deduction"] and x["deduction"] not in rows for x in lines):
        raise BusinessRuleError("A challan or a deduction of this list is not in this return.")
    kept = reports.keep_file(ret.tan, "JUSTIFICATION", file[0], file[1], ret, made_here=False) if file else None
    for old in ret.defaults.filter(settled=""):
        old.delete()
    if net is not None and lines:
        lines[0]["details"]["net"] = f"{fields.amount(net, 'Net payable'):f}"
    out = [TdsDefault.objects.create(ret=ret, file=kept, kind=x["kind"], amount=x["amount"], challan_id=x["challan"], deduction_id=x["deduction"], details=x["details"]) for x in lines]
    asked.closed(ret, asked.JUST)
    if ret.status not in (WITH_DEFAULTS, CORRECTED):
        service.said_by_department(ret, WITH_DEFAULTS, None, "There is a Justification Report")
    return out


def settle(x: TdsDefault, note: str) -> TdsDefault:
    """It is dealt with: paid, corrected, or agreed with the department. Without a note: it is open again."""
    x.settled = fields.text(note, 300, "What was done")
    x.save()
    return x


# ---------------------------------------------------------------- in plain words

def _money(x) -> str:
    return rupees(Decimal(x))


def explain(ret: TdsReturn, x: TdsDefault, bad: set) -> tuple[str, list[str]]:
    """(one plain line, what can be done, the best first). bad: the challans of this report that the department could not use."""
    c, r, d = x.challan, x.deduction, x.details
    which = f"the challan of {c.date:%d-%m-%Y}" + (f", no. {c.serial_no}" if c.serial_no else "") if c else ""
    other = d.get("differs") or {}
    names = {"bsr": "BSR code", "serial_no": "serial number", "date": "date"}
    here = {"bsr": c.bsr, "serial_no": c.serial_no, "date": f"{c.date:%d-%m-%Y}"} if c else {}
    if x.kind == SHORT_PAY:
        if other:
            said = " and ".join(f"{names[k]} {v}, and here it is {here[k] or 'blank'}" for k, v in other.items())
            return f"The department could not use {which}. The return had {said}. So the whole amount became a demand.", [CHALLAN, LINK, PAY]
        reason = _reason(d.get("reason", ""))
        if reason == BALANCE:
            return f"There is not enough left in {which or 'the challan'} for its deductions.", [LINK, PAY]
        if reason == MISMATCH or (c and c.check_state in ("PARTLY", "NOT_FOUND")):
            return f"The bank has {which or 'the challan'} otherwise than the return. Compare BSR code, date, serial number and amount with the receipt.", [CHALLAN, LINK, PAY]
        return f"Less tax was deposited than was deducted{f' under {which}' if c else ''}.", [LINK, CHALLAN, PAY] if c else [PAY, LINK]
    if x.kind == SHORT_DED:
        who = r.deductee if r else None
        if who and not who.has_pan:
            return f"{who.name}: the PAN is missing or not valid, so the department takes the higher rate.", [PAN, PAY]
        return f"{f'{who.name}: less' if who else 'Less'} tax was deducted than the department works out. Look at the rate, the section and the reason for a lower rate.", [PAY, PAN]
    if x.kind == PAY_SHORT or (x.kind in OF_CHALLAN and c and c.pk in bad):
        return f"Interest on the tax the department does not find{f' under {which}' if c else ''}. It falls away when the challan is put right.", [CHALLAN, PAY]
    if x.kind == PAY_LATE:
        return f"The tax{f' of {which}' if c else ''} was deposited after its last day.", [PAY]
    if x.kind == DED_SHORT:
        return "Interest on the tax that was deducted too little. It goes with the short deduction.", [PAY, PAN]
    if x.kind == DED_LATE:
        return f"{r.deductee.name}: the tax was deducted later than the payment or credit." if r else "Tax was deducted later than the payment or credit.", [PAY]
    if x.kind in (PAY_MORE, DED_MORE):
        return "More interest, worked out again when a later correction was processed.", [PAY]
    if x.kind == FEE:
        return "The return was filed after its last day.", [PAY]
    return "An earlier demand of the department was not paid in time.", [PAY]


def rounded(ret: TdsReturn, total: Decimal) -> Decimal:
    unit = Decimal(law.need("demand_unit", returns.period_of(ret.fy, ret.quarter).start, ret.firm_id))
    return (total / unit).quantize(Decimal(1), rounding=ROUND_HALF_UP) * unit


def page(ret: TdsReturn) -> dict:
    words = law.of_year(ret.fy).words
    held = list(ret.defaults.select_related("challan", "deduction__deductee", "file"))
    bad = {x.challan_id for x in held if x.kind == SHORT_PAY and x.challan_id and not x.settled}
    rows, order = [], list(KINDS)
    for x in sorted(held, key=lambda x: (order.index(x.kind) if x.kind in KINDS else len(order), x.pk)):
        text, what = explain(ret, x, bad)
        rows.append({"id": x.pk, "kind": x.kind, "label": label(x.kind, words), "amount": x.amount, "text": text, "actions": [{"value": a, "label": ACTIONS[a]} for a in what], "settled": x.settled,
                     "challan": {"id": x.challan_id, "date": x.challan.date, "serial_no": x.challan.serial_no, "bsr": x.challan.bsr, "total": x.challan.total} if x.challan_id else None,
                     "payee": {"id": x.deduction.deductee_id, "name": x.deduction.deductee.name, "pan": masked(x.deduction.deductee.pan)} if x.deduction_id else None, "details": {k: v for k, v in x.details.items() if k != "net"}})
    left = sum((x.amount for x in held if not x.settled), ZERO)
    said = next((Decimal(x.details["net"]) for x in held if "net" in x.details), None)
    net = rounded(ret, left)
    kinds = [{"value": k, "label": label(k, words)} for k in KINDS]
    latest = next((x.file for x in reversed(held) if x.file_id), None)
    by_kind = [{"kind": k, "label": label(k, words), "amount": s} for k in KINDS if (s := sum((x.amount for x in held if x.kind == k and not x.settled), ZERO))]
    note = "" if words["demand_interest"] or not any(x.kind == DEMAND for x in held) else "CA to confirm: the section of the new Act for interest on an unpaid demand is not entered yet."
    return {"rows": rows, "by_kind": by_kind, "total": left, "net": net, "said_net": said, "differs": said is not None and said != net and not any(x.settled for x in held), "kinds": kinds, "note": note,
            "file": reports.file_json(latest) if latest else None, "challans": [{"value": c.pk, "label": f"{c.date:%d-%m-%Y}, {c.serial_no or 'no number'}, {_money(c.total)}"} for c in challans.of_return(ret)]}


def label(kind: str, words: dict) -> str:
    name, section = KINDS[kind]
    return f"{name}, section {words[section]}" if section and words.get(section) else name
