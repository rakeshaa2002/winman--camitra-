"""Validation rules fire, resolve and gate approval."""
from decimal import Decimal

import pytest

from apps.computation import services as cs
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.imports.models import Form26ASEntry
from conftest import add_pension, employer_block, on_itr1

D = Decimal


def codes(payload):
    return {i["code"] for i in payload["issues"] if not i.get("resolved")}


def _with_tan(comp, tan="BLRD09421A", tds=None):
    block = employer_block(comp)
    block.meta = {**block.meta, "tan": tan, "name": "Deccan Analytics"}
    block.save()
    if tds is not None:
        cs.set_row_value(comp, "tds_salary", block, D(tds))
    return block


def test_sal009_form16_missing_then_sal012(make_comp):
    comp = make_comp()
    add_pension(comp, 900000)
    _with_tan(comp, tds=10000)
    c = codes(cs.recalculate(comp))
    assert "SAL009" in c and "SAL012" in c


def test_sal002_tds_not_in_26as_and_sal004(make_comp, client_meera):
    comp = make_comp()
    add_pension(comp, 900000)
    _with_tan(comp, tds=10000)
    Form26ASEntry.objects.create(client=client_meera, ay="2026-27", tan="MUMX12345A", deductor_name="Other Co",
                                 section="192", amount_paid=D(100000), tds_deducted=D(1000), tds_deposited=D(1000))
    c = codes(cs.recalculate(comp))
    assert "SAL002" in c and "SAL003" in c  # TDS not in 26AS; 26AS has an employer the return lacks
    Form26ASEntry.objects.create(client=client_meera, ay="2026-27", tan="BLRD09421A", section="192",
                                 amount_paid=D(900000), tds_deducted=D(9000), tds_deposited=D(9000))
    c = codes(cs.recalculate(comp))
    assert "SAL002" not in c and "SAL004" in c


def test_sal005_employer_regime_differs(make_comp):
    comp = make_comp("new")
    add_pension(comp, 900000)
    block = _with_tan(comp)
    block.meta = {**block.meta, "employer_regime": "old"}
    block.save()
    assert "SAL005" in codes(cs.recalculate(comp))


def test_sal007_landlord_pan_and_sal006_rent_agreement(make_comp):
    comp = make_comp("old")
    block = employer_block(comp)
    row = cs.insert_row(comp, "sal_detail", block.id)
    hra = [{"basic": "50000", "da": "0", "commission_turnover": "0", "hra_received": "20000", "rent_paid": "15000",
            "city": "Pune"} for _ in range(12)]
    cs.save_schedule(comp, row, {"basic": "600000", "hra": hra})
    c = codes(cs.recalculate(comp))
    assert {"SAL006", "SAL007"} <= c
    data = {"basic": "600000", "hra": hra, "landlord_pan": "AAAPL1234C"}
    cs.save_schedule(comp, row, data)
    payload = cs.recalculate(comp)
    assert "SAL007" not in codes(payload)


def test_sal008_professional_tax_cap(make_comp):
    comp = make_comp("old")
    add_pension(comp, 900000)
    cs.set_row_value(comp, "pt_employer", employer_block(comp), D(3000))
    assert "SAL008" in codes(cs.recalculate(comp))


def test_sal010_other_regime_cheaper(make_comp):
    comp = make_comp("old")
    add_pension(comp, 1000000)
    payload = cs.recalculate(comp)
    assert "SAL010" in codes(payload)
    assert payload["regime_comparison"]["this"] == "old"


def test_itr001_non_resident(make_comp, client_meera):
    client_meera.residential_status = "non_resident"
    client_meera.save()
    comp = make_comp()
    assert cs.recalculate(comp)["computation"]["form_choice"]["recommended"] == "ITR-2"
    on_itr1(comp)
    assert "ITR001" in codes(cs.recalculate(comp))


def test_approval_needs_reviewer_who_has_seen_the_open_warnings(make_comp, preparer, reviewer):
    from apps.documents.services import acknowledge
    comp = make_comp()
    add_pension(comp, 500000)
    cs.change_status(comp, "review", preparer)
    with pytest.raises(BusinessRuleError) as exc:
        cs.change_status(comp, "approved", reviewer)  # they do not block, but the approver has to say they were seen
    assert exc.value.code == "open_warnings" and {"ITR004", "SAL009"} <= {w["code"] for w in exc.value.details["warnings"]}
    with pytest.raises(BusinessRuleError):
        cs.change_status(comp, "approved", preparer, open_warnings_seen=True)  # maker cannot check
    first = next(i for i in cs.recalculate(comp)["issues"] if i["severity"] == "warning")
    acknowledge(comp, preparer, first["id"], "Client confirmed by phone on 21-12-2026")  # each by itself, by anyone in the firm, with a reason
    comp = cs.change_status(comp, "approved", reviewer, open_warnings_seen=True)
    assert comp.status == "approved" and comp.approved_by == reviewer
    note = AuditLog.objects.get(action="approve", record_id=str(comp.id)).note
    assert "Is there a Form 16 to attach?" in note and first["message"] not in note  # the log keeps which were still open
