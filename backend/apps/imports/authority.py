"""
The one door between a document and a return. Every importer asks here what it may do with each figure it has read;
none decides for itself. The answer is sheet_node.import_authority of the row the figure belongs to:

  SOURCE        the import writes it: nobody else knows it (gross salary, TDS deducted, TAN, employer's name)
  ENGINE        the import never writes it: the engine computes it (standard deduction, rebate, surcharge, cess, interest)
  SOURCE_CHECK  the engine computes it and the document's figure is kept beside it; a difference is a warning
                (exempt allowances, total of 80C, tax payable)

An importer declares where each of its fields belongs (field -> sheet_node key). A field it does not declare belongs to
no row: it can be repeated for the reader but never written.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from apps.computation.models import Computation, ComputationRow, ImportedFigure, SheetNode
from apps.core.exceptions import BusinessRuleError

FORM16_TARGETS = {
    "employer_name": "employer", "tan": "employer", "employer_address": "employer", "period_from": "employer", "period_to": "employer",
    "s17_1": "sal_form16", "s17_2": "sal_form16", "s17_3": "sal_form16",
    **{f"ex_{k}": "sal_form16" for k in ("10_5", "10_10", "10_10a", "10_10aa", "10_13a", "other")},
    "ded_80c": "list_80c.items.other", "ded_80c_total": "d_80c", "ded_80ccc": "d_80ccc", "ded_80ccd1": "d_80ccd1", "ded_80ccd1b": "d_80ccd1b", "ded_80ccd2": "sal_form16",
    "ded_80e": "d_80e", "ded_80cce": "group_80cce", "ded_80tta": "d_80tta",
    "ded_16ii": "ent_allowance", "ded_16iii": "pt_employer", "tds_total": "tds_salary", "quarters": "tds_salary",
    "ex_total": "exempt_allowances", "net_tax_payable": "net_tax_liability",
    "ded_16ia": "std_deduction", "income_chargeable": "salaries", "gross_total_income": "gti", "via_total": "via_total",
    "total_taxable": "total_income", "tax_on_income": "tax_normal", "rebate": "rebate_87a", "surcharge": "surcharge", "cess": "cess",
}
FORM26AS_TARGETS = {"tan": "tds_tcs", "tds_deducted": "tds_tcs", "tds_deposited": "tds_tcs", "amount_paid": "tds_tcs"}


@dataclass
class Decision:
    write: dict = field(default_factory=dict)  # field -> value: goes into the return
    compare: dict = field(default_factory=dict)  # field -> value: kept beside the engine's own figure
    refused: dict = field(default_factory=dict)  # field -> value: the engine owns it
    unmapped: dict = field(default_factory=dict)  # field -> value: belongs to no row


def decide(ay: str, targets: dict[str, str], values: dict) -> Decision:
    authority = dict(SheetNode.objects.filter(ay=ay, key__in=set(targets.values())).values_list("key", "import_authority"))
    out = Decision()
    for name, value in values.items():
        key = targets.get(name)
        if key is None:
            out.unmapped[name] = value
            continue
        if key not in authority:
            raise BusinessRuleError(f"The sheet for AY {ay} has no row '{key}' for the imported field '{name}'.")
        {"SOURCE": out.write, "SOURCE_CHECK": out.compare, "ENGINE": out.refused}[authority[key]][name] = value
    return out


def keep_for_comparison(comp: Computation, row: ComputationRow, targets: dict[str, str], decision: Decision, source: str):
    """Stores the SOURCE_CHECK figures of a document posted to `row`, in place of those of an earlier import to it."""
    for old in ImportedFigure.objects.filter(row=row):
        old.delete()
    for name, value in decision.compare.items():
        if value in (None, ""):
            continue
        node = SheetNode.objects.get(ay=comp.ay, key=targets[name])
        ImportedFigure.objects.create(computation=comp, sheet_node=node, row=row, value=Decimal(value), source=source)
