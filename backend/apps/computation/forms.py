"""
Which ITR form a return goes on. The rules run forwards: from what has been entered they recommend a form, and say why. The
preparer may choose another form of the status (Computation.itr_form); if that is ITR-1 while something rules it out, the
reasons become errors.

One place, because the salary routes, the Form 16 import, the checks and the header of the sheet all depend on it. The
forms of a status come from the table itr_form, the yes/no facts that rule a form out from itr_field.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from apps.core.reading import law
from apps.core.statuses import HUF, INDIVIDUAL

PRESUMPTIVE = ("biz_44ad", "biz_44ada")


@dataclass
class Decision:
    form: str  # the form in force
    recommended: str
    chosen: bool  # someone chose the form in force
    reasons: list[str] = field(default_factory=list)  # why it is not ITR-1 (or ITR-4); empty when it is
    options: list[dict] = field(default_factory=list)
    scope_line: str = ""  # whom the form is for, as printed on it
    schema_file: str = ""  # the department's schema, where this version makes the e-return

    @property
    def why(self) -> str:
        return " ".join(self.reasons) if self.form != "ITR-1" else ""


def forms_for(ay: str, status: str) -> list:
    from apps.filing.models import ItrForm
    return [f for f in law(("forms", ay), lambda: list(ItrForm.objects.filter(ay=ay))) if status in f.statuses]


def itr1_possible(ay: str, status: str) -> bool:
    return any(f.code == "ITR-1" for f in forms_for(ay, status))


def loss_brought_forward(result) -> bool:
    """A loss of an earlier year waits, even if none of it is set off this year."""
    return any(out.get("brought_forward") for out in result.outputs.values())


def recommend(comp, engine, result, against_itr1: list[str]) -> tuple[str, list[str]]:
    """(form, reasons). against_itr1: what the ITR-1 checks found (documents/validation.py), for an individual."""
    from apps.filing.info import ruled_out
    status, rules, regime = comp.assessee_status, engine.rules, engine.regime
    possible = [f.code for f in forms_for(comp.ay, status)]
    if len(possible) == 1:  # a company, a trust, an association: nothing to choose
        return possible[0], []
    otherwise = "ITR-5" if "ITR-5" in possible else "ITR-3"  # a firm's return with books, or an individual's or HUF's
    business = [r for key, rows in engine.rows_by_node.items() if key.startswith("biz_") for r in rows if r.value]
    partner = [f"{q} Yes." for q in ruled_out(comp, "ITR-2")]
    needs = engine.deductions.form if status in (INDIVIDUAL, HUF) else 1  # 80-IA and the like go on ITR-3, royalties u/s 80QQB on ITR-2
    if business and all(r.sheet_node.key in PRESUMPTIVE for r in business) and not partner:
        against = [f"{q} Yes." for q in ruled_out(comp, "ITR-4")]
        if comp.client.residential_status != "resident":
            against.append("Not an ordinarily resident.")
        if result.total("total_income") - result.total("ltcg_112a") > rules.param(regime, "itr4_total_income_limit"):
            against.append("Total income is above the ITR-4 limit.")
        if result.total("bf_losses") or loss_brought_forward(result) or result.total("hp_loss_cf"):
            against.append("A loss is brought or carried forward.")
        if needs > 1:
            against.append("A deduction is claimed that ITR-4 has no place for.")
        if not against:
            return "ITR-4", ["Only presumptive business income is entered."]
        return otherwise, against
    if otherwise == "ITR-5":
        return otherwise, []
    if business or partner or needs == 3:
        return "ITR-3", (["Business or professional income is entered."] if business else []) + (["A deduction is claimed that only ITR-3 has a place for."] if needs == 3 else []) + partner
    if itr1_possible(comp.ay, status) and not against_itr1:
        return "ITR-1", []
    return "ITR-2", against_itr1


def decide(comp, engine, result, against_itr1: list[str]) -> Decision:
    recommended, reasons = recommend(comp, engine, result, against_itr1)
    form = comp.itr_form or recommended
    rows = forms_for(comp.ay, comp.assessee_status)
    options = [{"code": f.code, "title": f.title, "recommended": f.code == recommended, "makes_ereturn": bool(f.schema_file)} for f in rows]
    row = next((f for f in rows if f.code == form), None)
    return Decision(form, recommended, bool(comp.itr_form), reasons, options, row.scope_line if row else "", row.schema_file if row else "")


def decision(comp) -> Decision:
    """The same, worked out afresh; nothing is stored."""
    from apps.documents.validation import Checker

    from .engine import Engine
    engine = Engine(comp)
    result = engine.run()
    return Checker(comp, engine, result).form


def form_of(comp) -> tuple[str, str]:
    """(form in force, why it is not ITR-1)."""
    d = decision(comp)
    return d.form, d.why


def why_not_on(node, form: str, reason: str) -> str:
    """Why a row that belongs to certain forms cannot be used on this return, or ""."""
    if not node.itr_forms or form in node.itr_forms:
        return ""
    return f"Only for {' and '.join(node.itr_forms)}. This return goes on {form}{': ' + reason if reason else '.'}"
