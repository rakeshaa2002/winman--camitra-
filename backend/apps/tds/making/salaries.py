"""
The yearly salary in the return file: one record for each employee (SD), with one for each deduction of section 16 (S16) and of Chapter
VI-A (C6A). Every figure is the engine's (TdsSalary.figures); here they are only put into the boxes of the format, which has to add up.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from apps.computation import services as comp_services
from apps.core.ay import ay_of, previous_year_end
from apps.gst.periods import start_of
from apps.gst.rules import rupees

from .. import salary
from ..models import PAN_IN_FILE, TdsSalaryParty
from ..salary import OF_80C

ZERO = Decimal(0)
EXEMPT = (("10(5)", "ex_10_5"), ("10(10AA)", "ex_10_10aa"), ("10(10A)", "ex_10_10a"), ("10(10)", "ex_10_10"), ("10(13A)", "ex_10_13a"), ("10(14)", "ex_10_14"))
SECTION16 = (("16(ia)", "std"), ("16(ii)", "entertainment"), ("16(iii)", "ptax"))
OTHERS = "OTHERS"
PARTIES = ((TdsSalaryParty.LANDLORD, "l"), (TdsSalaryParty.LENDER, "b"))


@dataclass
class Person:
    who: object
    values: dict
    under16: list[tuple[str, Decimal]]
    via: list[dict]
    problems: list[tuple[str, str]] = field(default_factory=list)
    new_regime: bool = True

    def write(self, w):
        place = ("salary", self.who.pk, self.who.name)
        for name, text in self.problems:
            w.say("salary", self.who.pk, name, self.who.name, text)
        w.add("SD", self.values, place, _no_pan="Y" if self.values["high_rate"] == "Y" else "N", _new_regime="Y" if self.new_regime else "N")
        for n, (section, amount) in enumerate(self.under16, 1):
            w.add("S16", {"batch": 1, "salary": self.values["number"], "number": n, "section": section, "amount": amount}, place)
        for n, x in enumerate(self.via, 1):
            w.add("C6A", {"batch": 1, "salary": self.values["number"], "number": n, **x}, place)


def of(w) -> list[Person]:
    """The employees that have a salary of the year. One who has a deduction and no salary is on the list of errors already."""
    held = salary.records(w.ret)
    here = salary.deducted(w.ret.tan, w.ret.fy)
    out = []
    for who in salary.of_return(w.ret):
        s = held.get(who.pk)
        if s is not None and s.figures.get("by"):
            out.append(_person(w, len(out) + 1, who, s, sum(here.get(who.pk, {}).values(), ZERO)))
    return out


def _person(w, number: int, who, s, here_tds: Decimal) -> Person:
    regime = s.computation.filing_regime
    f = s.figures["by"].get(regime) or {}
    m = lambda k: Decimal(str(f.get(k) or 0))
    facts, pan = w.facts, who.pan_in_file
    known = pan not in PAN_IN_FILE.values()
    out = Person(who, {}, [], [], new_regime=regime == "new")
    v = {"batch": 1, "number": number, "mode": "A", "pan": pan, "pan_ref": f"D{who.pk:09d}", "name": who.name, "category": facts["categories"].get(who.employee_type, "")}
    start, end = start_of(s.fy), previous_year_end(s.computation.ay)
    v |= {"from": max(who.employed_from or start, start), "to": min(who.employed_to or end, end)}
    # salary and what is taken off
    v |= {k: m(k) for k in ("s17_1", "s17_2", "s17_3")}
    v["here_salary"] = sum((v[k] for k in ("s17_1", "s17_2", "s17_3")), ZERO)
    v["other_salary"] = m("other_salary")
    v["salary"] = v["here_salary"] + v["other_salary"]
    v |= dict.fromkeys([k for _, k in EXEMPT] + ["ex_other"], ZERO)
    for x in f.get("exempt_lines") or []:
        v[next((k for start_, k in EXEMPT if x["section"].startswith(start_)), "ex_other")] += Decimal(str(x["amount"]))
    v["ex_total"] = sum((v[k] for k in [*(k for _, k in EXEMPT), "ex_other"]), ZERO)
    out.under16 = [(section, m(k)) for section, k in SECTION16 if m(k)]
    v["s16_count"], v["s16_total"] = len(out.under16), sum((a for _, a in out.under16), ZERO)
    v["head_salary"] = v["salary"] - v["s16_total"] - v["ex_total"]
    v["house"], v["other_income"], v["gross"] = m("house_property"), m("other_sources"), m("gti")
    if v["head_salary"] != m("salaries") or v["head_salary"] + v["house"] + v["other_income"] != v["gross"]:
        out.problems.append(("s17_1", f"The parts of the income do not add up as the official format wants: salary {rupees(v['head_salary'])}, house property {rupees(v['house'])} and other income {rupees(v['other_income'])} "
                                      f"are not the gross total income of {rupees(v['gross'])}. This return has room for salary, house property and other sources only."))
    # Chapter VI-A
    out.via = _via(f, facts, out.new_regime)
    v["c6a_count"], v["c6a_total"] = str(len(out.via)), sum((x["deductible"] for x in out.via), ZERO)
    v["c80"] = sum((x["deductible"] for x in out.via if x["section"] in OF_80C), ZERO)
    v["taxable"] = v["gross"] - v["c6a_total"]
    # tax
    v |= {k: m(k) for k in ("tax", "rebate", "surcharge", "cess", "relief")}
    v["net"] = v["tax"] + v["surcharge"] + v["cess"] - v["rebate"] - v["relief"]
    v |= {"here_tds": here_tds, "other_tds": s.other_tds, "source_tds": s.source_tds, "high_rate": "N" if known else "Y", "regime": _regime(s.fy, regime)}
    fund = bool(s.fund_name or s.fund_amount or s.fund_tds)
    v["tds"] = here_tds + s.other_tds + s.source_tds + (s.fund_tds if fund else ZERO)
    v["short"] = v["net"] - v["tds"]
    wanted = s.fund_amount * s.fund_rate / 100
    if fund and abs(s.fund_tds - wanted) > facts["fund_off"]:
        out.problems.append(("fund", f"Superannuation fund: {s.fund_rate.normalize():f}% of {rupees(s.fund_amount)} is {rupees(wanted)}, and the tax given is {rupees(s.fund_tds)}. The checking utility wants the two to agree."))
    v |= {"fund_paid": "Y" if fund else "N", "fund_name": s.fund_name, "fund_from": s.fund_from, "fund_to": s.fund_to, "fund_amount": s.fund_amount, "fund_rate": f"{s.fund_rate:.4f}", "fund_tds": s.fund_tds, "fund_gross": v["gross"] + s.fund_amount}
    # landlords and lenders
    found = list(s.parties.all())
    for (kind, letter), yes, count in zip(PARTIES, ("rent_over", "interest_paid"), ("landlords", "lenders")):
        mine = [p for p in found if p.kind == kind]
        v |= {yes: "Y" if mine else "N", count: str(len(mine))}
        for i, p in enumerate(mine, 1):
            v |= {f"{letter}{i}_name": p.name, f"{letter}{i}_pan": p.pan}
            if not p.pan:
                out.problems.append(("parties", f"{p.get_kind_display()} {p.name}: the PAN is missing. For one without a PAN the official format has the words {', '.join(facts['no_pan_words'])}: write one of them instead."))
    out.values = v
    return out


def _regime(fy: str, regime: str) -> str:
    """From FY 2023-24 the file asks whether the new regime was left, before that whether it was chosen: Y is always what is not the ordinary one."""
    return "N" if regime == comp_services.check_regime(ay_of(fy), "INDIVIDUAL", None) else "Y"


def _via(f: dict, facts: dict, new_regime: bool) -> list[dict]:
    """One line for each section the file knows; the rest together as OTHERS. The lines add up to what the engine allowed."""
    known, total = facts["sections"], Decimal(str(f.get("via_total") or 0))
    sums: dict[str, list[Decimal]] = {}
    for x in f.get("deductions") or []:
        name = x["section"] if x["section"] in known else OTHERS
        gross, allowed = Decimal(str(x["gross"] or 0)), Decimal(str(x["allowed"] or 0))
        if not allowed and not (gross and name != OTHERS and not new_regime):
            continue
        held = sums.setdefault(name, [ZERO, ZERO])
        held[0], held[1] = held[0] + max(gross, allowed), held[1] + allowed
    room = Decimal(str(f.get("c80") or 0))
    for name in [n for n in known if n in OF_80C and n in sums]:  # the ceiling of these three together
        sums[name][1] = min(sums[name][1], room)
        room -= sums[name][1]
    left = total
    for name in known:  # and the income itself is a ceiling for all
        if name in sums:
            sums[name][1] = min(sums[name][1], left)
            left -= sums[name][1]
    if left:
        held = sums.setdefault(OTHERS, [ZERO, ZERO])
        held[0], held[1] = max(held[0], held[1] + left), held[1] + left
    return [{"section": name, "deductible": sums[name][1], "gross": sums[name][0], "qualifying": sums[name][0] if known[name] else None}
            for name in known if name in sums and (not new_regime or name in facts["new_regime_only"] or sums[name][1])]
