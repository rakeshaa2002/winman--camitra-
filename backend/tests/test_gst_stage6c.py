"""Stage 6G, Part C of the brief of 27 December 2026: the tables of GSTR-3B, which cells can be typed, and the set-off."""
import datetime as dt
import importlib
import io
from decimal import Decimal as D
from itertools import product

import pytest
from django.apps import apps as installed
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.gst import annual_checks, carried, figures, gstin, lifecycle, masters, pay, setoff
from apps.gst.models import DATA_ENTERED, READY, GstCustomer, GstEditStep, GstFigure, GstInterState, GstReturn
from apps.gst.sums import HEADS
from test_gst_stage0 import CUSTOMER, DAY, Api, api, api_of, make_reg, number_for  # noqa: F401
from test_gst_stage1 import MAHARASHTRA, add, book, cells, filed, lines, opened, type_in  # noqa: F401
from test_gst_stage3 import both, go, ok, url
from test_gst_stage4 import chief, sale, step, to_processed, where  # noqa: F401
from test_gst_stage5 import nine, on_form
from test_gst_stage6b import line, on_screen, table, undo

pytestmark = pytest.mark.django_db
OCT, NOV, MAY = DAY(2025, 10, 1), DAY(2025, 11, 1), DAY(2026, 5, 1)
EMBASSY = "2717UNO00004UNZ"


def form(api, ret, key):
    return api.get(f"/api/gst/returns/{ret.id}/forms/{key}").data


def money(row, *heads):
    return tuple(D(row[h]["value"]) for h in heads or HEADS)


def change(api, ret, reason="As it was done on the portal", expect=200, **values):
    r = api.post(f"/api/gst/returns/{ret.id}/forms/SET", {"change": values, "reason": reason}, format="json")
    assert r.status_code == expect, r.data
    return r.data


def fill(api, ret, tax=(), credit=(), reverse=()):
    """Tax and credit by head: igst, cgst, sgst, cess."""
    for key, of in (("3.1(a)", tax), ("3.1(d)", reverse)):
        for h, v in zip(HEADS, of):
            type_in(api, ret, "OUT", **{f"{key}.{h}": v})
    for h, v in zip(HEADS, credit):
        type_in(api, ret, "ITC", **{f"4(A)(5).{h}": v})


def work(ret):
    return figures.set_off(figures.Sheet(GstReturn.objects.get(pk=ret.pk)))


def heads(*values):
    return dict(zip(HEADS, (D(str(v)) for v in (*values, *[0] * (4 - len(values))))))


# ---------------------------------------------------------------- C1, C3, C4, C5: which cells can be typed

OPEN = {  # as the brief has it: everything that is not named here is locked
    "OUT": {"3.1(a)": "value igst cgst sgst cess", "3.1(b)": "value igst cess", "3.1(c)": "value", "3.1(e)": "value", "3.1.1(ii)": "value", "3.1(d)": "value igst cgst sgst cess"},
    "ITC": {"4(A)(1)": "igst cess", "4(A)(2)": "igst cess", **{k: "igst cgst sgst cess" for k in ("4(A)(3)", "4(A)(4)", "4(A)(5)", "4(B)(1)", "4(B)(2)", "4(D)(1)", "4(D)(2)")}},
    "EXI": {"5(1)": "inter intra", "5(2)": "inter intra"},
    "SET": {**{k: "igst cgst sgst cess" for k in ("6.open", "6.cash", "6.cashint", "6.interest")}, "6.cashfee": "cgst sgst", "6.fee": "cgst sgst"},
}


@pytest.mark.parametrize("key", list(OPEN))
def test_h6_a_locked_cell_refuses_input_on_the_screen_and_in_the_api(make_reg, api, key):
    ret = opened(make_reg(), "GSTR3B", OCT)
    block = form(api, ret, key)["blocks"][0]
    columns = [c["name"] for c in block["columns"]]
    typed = {r["key"]: {c for c, x in r["cells"].items() if x["editable"]} for r in block["rows"]}
    assert {k: v for k, v in typed.items() if v} == {k: set(v.split()) for k, v in OPEN[key].items()}
    for r in block["rows"]:
        for c in columns:
            if c in typed[r["key"]]:
                continue
            name = (r["cells"].get(c) or {}).get("key") or f"{r['key']}.{c}"
            answer = api.post(f"/api/gst/returns/{ret.id}/forms/{key}", {"key": name, "value": "5"}, format="json")
            assert answer.status_code == 400, name
    assert not GstFigure.objects.filter(ret=ret).exists()


def test_c1_a_column_for_the_whole_tax_and_what_the_value_is_made_of(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    data = type_in(api, ret, "OUT", **{"3.1(a).value": 1000, "3.1(a).igst": 100, "3.1(a).cgst": 40, "3.1(b).igst": 30, "3.1(d).igst": 7})
    assert [c["label"] for c in data["blocks"][0]["columns"]] == ["Taxable value", "IGST", "Central Tax", "State Tax", "Cess", "Total Tax"]
    assert [D(cells(data, k)["tax"]["value"]) for k in ("3.1(a)", "3.1(b)", "total", "3.1(d)")] == [180, 30, 210, 7] and "tax" not in cells(data, "3.1(c)")
    assert any("Invoices + Debit notes - Credit notes + Advances received" in n for n in data["blocks"][0]["notes"])


def test_c3_the_reversal_by_rule_is_one_row(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    data = type_in(api, ret, "ITC", **{"4(A)(5).igst": 500, "4(B)(1).igst": 120, "4(B)(2).igst": 30})
    assert [r["label"] for r in data["blocks"][0]["rows"]][6:12] == ["Total", "ITC Reversed", "As per rules 38, 42, 43 and s.17(5)", "Others", "Total", "Net ITC Available"]
    assert money(cells(data, "4(B)"), "igst") == (150,) and money(cells(data, "4(C)"), "igst") == (350,)
    assert lifecycle.summary_figures(ret)["reversed_by_rule"]["igst"] == 120  # the file for the portal has it under RUL


def test_c3_it_warns_when_the_reconciliation_has_something_else(make_reg, api):
    reg = make_reg()
    both(reg, 4)
    go(api, reg), ok(api.post(url(reg, tail="/complete"), {}, format="json"))
    ret = GstReturn.objects.get(registration=reg, form="GSTR3B")
    row = next(r for r in form(api, ret, "ITC")["blocks"][0]["rows"] if r["key"] == "reconciled")
    assert money(row["cells"], "cgst", "sgst") == (90, 90) and "is different" not in row["note"]
    data = type_in(api, ret, "ITC", **{"4(B)(2).cgst": 20})
    row = next(r for r in data["blocks"][0]["rows"] if r["key"] == "reconciled")
    assert "Net ITC Available above is different: Central Tax Rs 20 less" in row["note"]
    assert any(i["level"] == "warning" and "Net ITC Available is not the net ITC after reconciliation: Central Tax Rs 20 less" in i["text"] for i in on_screen(api, reg, DAY(2025, 4, 1))["issues"])


def test_c4_the_rows_and_totals(make_reg, api):
    data = type_in(api, opened(make_reg(), "GSTR3B", OCT), "EXI", **{"5(1).inter": 100, "5(1).intra": 40, "5(2).intra": 5})
    block = data["blocks"][0]
    assert [r["label"] for r in block["rows"]] == ["Composition, Exempt and Nil rated supplies", "Non-GST supplies", "Total"] and [c["label"] for c in block["columns"]] == ["Inter-State supplies", "Within State supplies", "Total"]
    assert money(cells(data, "total"), "inter", "intra", "total") == (100, 45, 145) and D(cells(data, "5(1)")["total"]["value"]) == 140


# ---------------------------------------------------------------- C2: inter-state supplies, in three blocks

def sales_in_three_kinds(api, reg, client, day):
    masters.save(client, "customers", {"name": "Small Shop", "gstin": number_for("33", "AAACI1681G"), "kind": "COMP"})
    masters.save(client, "customers", {"name": "Embassy", "gstin": EMBASSY})
    ret = opened(reg, "GSTR1", day)
    sale(api, ret, "C1", value=1000, gstin=number_for("33", "AAACI1681G")), sale(api, ret, "U1", value=500, gstin=EMBASSY), sale(api, ret, "R1", value=700, gstin=MAHARASHTRA)
    add(api, ret, "B2C", place_of_supply="27", gst_rate=18, taxable_value=300)
    return ret


def test_c2_a_uin_and_a_composition_taxpayer_are_told_apart(client_meera, api, book):
    assert gstin.is_uin(EMBASSY) and not gstin.is_uin(CUSTOMER) and gstin.problem(EMBASSY) and not gstin.problem(EMBASSY, customer=True)
    url = f"/api/clients/{client_meera.id}/gst/masters/customers"
    r = api.post(url, {"name": "Embassy", "gstin": EMBASSY}, format="json")
    assert r.status_code == 201 and (r.data["kind"], r.data["state_code"]) == ("UIN", "27")
    r = api.post(url, {"name": "Small Shop", "gstin": number_for("33", "AAACI1681G"), "kind": "COMP"}, format="json")
    assert r.status_code == 201 and r.data["kind"] == "COMP"
    assert api.post(url, {"name": "Odd", "gstin": number_for("32"), "kind": "ODD"}, format="json").status_code == 400
    assert api.post(url.replace("customers", "suppliers"), {"name": "Embassy", "gstin": EMBASSY}, format="json").status_code == 400  # nobody buys from a UIN holder
    assert GstCustomer.objects.get(gstin=MAHARASHTRA).kind == ""


def test_c2_three_blocks_filled_from_the_sales_from_november_2025(make_reg, api, book, client_meera):
    reg = make_reg()
    first = sales_in_three_kinds(api, reg, client_meera, NOV)
    ret = opened(reg, "GSTR3B", NOV)
    assert not ret.autofill  # table 3.2 comes from the sales whatever is chosen for table 3.1
    data = table(api, ret, "IST")
    assert [b["title"] for b in data["blocks"]] == ["To Unregistered Persons", "To Composition Taxable Persons", "To UIN holders"]
    assert [c["label"] for c in data["blocks"][0]["columns"]] == ["State of supply", "Total Taxable Value", "IGST"]
    assert [[(v["place_of_supply"], D(v["taxable_value"]), D(v["igst"])) for v in lines(data, i)] for i in range(3)] == [[("27", 300, 54)], [("33", 1000, 180)], [("27", 500, 90)]]
    assert "Read only" in data["read_only"] and "to change, file GSTR-1A" in data["read_only"] and not any(b["can_add"] for b in data["blocks"])
    shown = line(on_screen(api, reg, NOV, "GSTR3B"), "IST")
    assert (shown["count"], D(shown["value"]), D(shown["igst"])) == (3, 1800, 324)
    summary = lifecycle.summary_figures(ret)
    assert {(s["customer_kind"], s["place_of_supply"]) for s in summary["states"]} == {("URD", "27"), ("COMP", "33"), ("UIN", "27")}
    sale(api, first, "C2", value=200, gstin=number_for("33", "AAACI1681G"))
    assert D(lines(table(api, ret, "IST"), 1)[0]["taxable_value"]) == 1200  # it follows the sales


def test_h10_read_only_for_november_2025_and_editable_for_october(make_reg, api):
    reg = make_reg()
    old, new = opened(reg, "GSTR3B", OCT), opened(reg, "GSTR3B", NOV)
    for block, state in (("IST", "27"), ("IST_COMP", "33"), ("IST_UIN", "07")):
        add(api, old, "IST", block, place_of_supply=state, taxable_value=1000, igst=180)
        said = add(api, new, "IST", block, expect=400, place_of_supply=state, taxable_value=1000, igst=180)
        assert "come from GSTR-1" in said["detail"] and "to change, file GSTR-1A" in said["detail"]
    data = table(api, old, "IST")
    assert data["read_only"] == "" and [len(b["rows"]) for b in data["blocks"]] == [1, 1, 1] and all(b["can_add"] and b["rows"][0]["editable"] for b in data["blocks"])
    assert sorted(GstInterState.objects.filter(ret=old).values_list("customer_kind", "place_of_supply")) == [("COMP", "33"), ("UIN", "07"), ("URD", "27")] and not GstInterState.objects.filter(ret=new).exists()
    row = data["blocks"][1]["rows"][0]
    r = api.patch(f"/api/gst/returns/{old.id}/schedules/IST/{row['row_id']}/0", {"grid": "IST_COMP", "values": {"taxable_value": 2000}}, format="json")
    assert r.status_code == 200 and D(lines(r.data, 1)[0]["taxable_value"]) == 2000
    assert data["blocks"][0]["excel"] and not data["blocks"][1]["excel"]  # in Excel it stays one sheet


def test_c2_what_was_checked_keeps_its_table(make_reg, api, chief, book, client_meera):
    """GSTR-1 of the period can change after the check only by GSTR-1A. That sets GSTR-3B back to its data."""
    reg = make_reg()
    filed(sales_in_three_kinds(api, reg, client_meera, NOV), arn="AA2911250000011")
    ret = opened(reg, "GSTR3B", NOV)
    type_in(api, ret, "OUT", **{"3.1(a).value": 5000})
    to_processed(api, ret)
    ret.refresh_from_db()
    assert set(ret.frozen) == {"states"} and sum(D(of["value"]) for of in ret.frozen["states"].values()) == 1800
    fix = opened(reg, "GSTR1A", NOV)
    sale(api, fix, "N9", value=100, gstin=EMBASSY)
    ret.refresh_from_db()
    assert (ret.state, ret.frozen) == (DATA_ENTERED, None) and D(lines(table(api, ret, "IST"), 2)[0]["taxable_value"]) == 600


# ---------------------------------------------------------------- C5: the set-off, H1 to H5

def test_h1_the_least_cash_whatever_the_split(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    fill(api, ret, (50000, 30000), (70000, 10000, 10000))
    n = work(ret)
    assert sum(n["cash_tax"].values()) == 20000 and n["used"]["igst", "igst"] == 50000
    for part in (0, 5000, 12500, 20000):
        data = change(api, ret, **{"6.use.igst.cgst": part, "6.use.igst.sgst": 20000 - part})
        assert sum(money(cells(data, "cash_tax"))) == 20000
    assert "of it goes there before any goes to Central or State Tax" in change(api, ret, expect=400, **{"6.use.igst.igst": 40000, "6.use.igst.cgst": 20000, "6.use.igst.sgst": 10000})["detail"]


def test_h2_spare_central_and_state_credit_pays_igst(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    fill(api, ret, (50000, 10000), (20000, 30000, 30000))
    n = work(ret)
    assert sum(n["cash_tax"].values()) == 0 and sum(n["left"].values()) == 10000


def test_h3_state_credit_never_pays_central_tax(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    GstFigure.objects.create(ret=ret, key="3.1(a).cgst", value=10000)  # on the screen State Tax follows Central Tax
    type_in(api, ret, "ITC", **{"4(A)(5).sgst": 10000})
    n = work(ret)
    assert money({h: {"value": v} for h, v in n["cash_tax"].items()}) == (0, 10000, 0, 0) and n["left"]["sgst"] == 10000
    assert change(api, ret, expect=400, **{"6.use.sgst.cgst": 10000})  # there is no such place
    assert "sgst" not in cells(form(api, ret, "SET"), "6.use.cgst")


def test_h4_reverse_charge_is_paid_in_cash(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    fill(api, ret, credit=(50000,), reverse=(5000,))
    n = work(ret)
    assert (n["reverse"]["igst"], n["cash_tax"]["igst"], n["left"]["igst"]) == (5000, 5000, 50000)


def test_h5_interest_is_on_what_the_ledger_did_not_have(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    fill(api, ret, (10000,))
    api.post(f"/api/gst/returns/{ret.id}/options", {"pay_on": (ret.due_date + dt.timedelta(days=20)).isoformat()}, format="json")
    data = type_in(api, ret, "SET", **{"6.ontime.igst": 4000})
    assert money(cells(data, "counted"), "igst") == (D("59.18"),) == money(cells(data, "6.interest"), "igst")
    data = type_in(api, ret, "SET", **{"6.portalint.igst": "60.00"})  # the portal's own figure is final; both are shown, and the difference
    assert money(cells(data, "6.interest"), "igst") == (60,) and money(cells(data, "counted"), "igst") == (D("59.18"),) and money(cells(data, "off"), "igst") == (D("0.82"),)
    assert "CA to confirm" in next(r for b in data["blocks"] for r in b["rows"] if r["key"] == "counted")["note"]


def best_by_trying(tax, credit, step):
    """The least cash of all splits there are, found by trying them."""
    def ways(h):
        return range(0, int(min(tax[h[1]], credit[h[0]])) + 1, step)
    places, least = [("igst", "igst"), ("igst", "cgst"), ("igst", "sgst"), ("cgst", "cgst"), ("cgst", "igst"), ("sgst", "sgst"), ("sgst", "igst")], None
    for amounts in product(*(ways(p) for p in places)):
        used = {**{(c, t): D(0) for c, of in setoff.USES.items() for t in of}, **{p: D(v) for p, v in zip(places, amounts)}}
        if setoff.wrong_split(tax, credit, used) is None:
            cash = sum(tax.values()) - sum(used.values())
            least = cash if least is None else min(least, cash)
    return least


@pytest.mark.parametrize("tax, credit", [((3, 2, 2), (4, 1, 1)), ((3, 1, 1), (1, 2, 3)), ((0, 3, 1), (2, 0, 3)), ((2, 2, 0), (0, 3, 2)), ((1, 3, 3), (5, 0, 1)), ((3, 0, 2), (2, 2, 0))])
def test_the_proposed_split_needs_the_least_cash(tax, credit):
    tax, credit = heads(*tax), heads(*credit)
    used = setoff.use_credit(tax, credit)
    assert setoff.wrong_split(tax, credit, used) is None and sum(tax.values()) - sum(used.values()) == best_by_trying(tax, credit, 1)


def test_c5_what_is_worked_out_is_changed_with_a_reason(make_reg, api):
    reg = make_reg()
    ret = opened(reg, "GSTR3B", OCT)
    fill(api, ret, (100, 60), (150, 40, 40))
    said = type_in(api, ret, "SET", expect=400, **{"6.use.igst.cgst": 10})
    assert said["code"] == "worked_out" and "say why" in said["detail"]
    assert change(api, ret, reason="  ", expect=400, **{"6.use.igst.cgst": 10, "6.use.igst.sgst": 40})["code"] == "reason"
    data = change(api, ret, reason="Split as on the portal", **{"6.use.igst.cgst": 10, "6.use.igst.sgst": 40, "6.use.sgst.sgst": 20})
    row = next(r for r in data["blocks"][0]["rows"] if r["label"] == "ITC set off")
    assert row["change"] == "use" and f"Changed by {AuditLog.objects.latest('id').user.username} on {timezone.localdate():%d-%m-%Y}: Split as on the portal" in row["note"]
    now = cells(data, "6.use.igst")
    assert money(now, "igst", "cgst", "sgst") == (100, 10, 40) and now["cgst"]["typed_over"] and D(now["cgst"]["suggested"]) == 30 and not now["igst"]["typed_over"]
    log = AuditLog.objects.filter(action="gst_changed", record_id=str(ret.pk)).latest("id")
    assert log.note.startswith("Split as on the portal. ") and "IGST credit against Central Tax: worked out -> Rs 10" in log.note and log.field == "6.use"
    undo(api, ret, "SET")
    assert not GstFigure.objects.filter(ret=ret, key__startswith="6.use").exists()
    undo(api, ret, "SET", redo=True)
    assert GstFigure.objects.get(ret=ret, key="6.use.igst.cgst").value == 10
    data = change(api, ret, reason="", **{k: None for k in ("6.use.igst.cgst", "6.use.igst.sgst")})  # blank: all of the split goes back
    assert not GstFigure.objects.filter(ret=ret, key__startswith="6.use").exists() and not cells(data, "6.use.igst")["cgst"]["typed_over"]


def test_c5_other_worked_out_rows_and_what_cannot_be_changed(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    fill(api, ret, (100, 60), (150,))
    data = change(api, ret, reason="Rounded on the portal", **{"6.tax.igst": 101})
    assert money(cells(data, "tax"), "igst", "cgst") == (101, 60) and "Rounded on the portal" in next(r for r in data["blocks"][0]["rows"] if r["key"] == "tax")["note"] and money(cells(data, "net"), "igst") == (101,)
    assert {r["change"] for r in data["blocks"][0]["rows"] if r.get("change")} == {"current", "tax", "negative", "use"}
    assert "one row or one split at a time" in change(api, ret, expect=400, **{"6.tax.igst": 5, "6.current.igst": 5})["detail"]
    assert change(api, ret, expect=400, **{"6.cash.igst": 5}) and change(api, ret, expect=400, **{"6.tax.igst": "1.5"})["code"] == "whole" and change(api, ret, expect=400, **{"6.tax.igst": -5})
    assert money(cells(change(api, ret, **{"6.tax.igst": 100}), "tax"), "igst") == (100,) and not GstFigure.objects.filter(ret=ret, key="6.tax.igst").exists()  # the same as worked out: nothing is kept
    filed(ret)
    assert not any(r.get("change") for r in form(api, ret, "SET")["blocks"][0]["rows"]) and change(api, ret, expect=400, **{"6.tax.igst": 7})["code"] == "locked"


def test_c5_a_split_that_no_longer_fits_stops_the_return(make_reg, api):
    reg = make_reg()
    ret = opened(reg, "GSTR3B", OCT)
    fill(api, ret, (100,), (0, 60, 0))
    change(api, ret, **{"6.use.cgst.igst": 50})
    type_in(api, ret, "ITC", **{"4(A)(5).cgst": 40})
    found = step(api, ret, "validate")["done"]
    assert not found["ok"] and any("split of the credit is not allowed any more: Central credit: only Rs 40 is there" in e["text"] for e in found["errors"])


def test_c5_money_under_tax_does_not_pay_interest_or_fee(make_reg, api):
    ret = opened(make_reg(), "GSTR3B", OCT)
    fill(api, ret, (0, 100))
    api.post(f"/api/gst/returns/{ret.id}/options", {"pay_on": ret.due_date.isoformat()}, format="json")
    data = type_in(api, ret, "SET", **{"6.cash.cgst": 500, "6.cash.sgst": 100, "6.interest.cgst": "12.40", "6.fee.sgst": 25})
    assert money(cells(data, "short"), "cgst", "sgst") == (D("12.40"), 25)
    assert next(r for r in data["blocks"][0]["rows"] if r["key"] == "short")["note"] == "Interest Rs 12.40, Late fee Rs 25"
    assert (pay.for_return(ret)["cgst"]["interest"], pay.for_return(ret)["cgst"]["tax"], pay.for_return(ret)["sgst"]["fee"]) == (13, 0, 25)
    data = type_in(api, ret, "SET", **{"6.cashint.cgst": "12.40", "6.cashfee.sgst": 25})
    assert not any(money(cells(data, "short")))


def test_c5_tax_below_zero_is_taken_off_the_next_return(make_reg, api):
    reg = make_reg()
    first = opened(reg, "GSTR3B", OCT)
    type_in(api, first, "OUT", **{"3.1(a).igst": -1000, "3.1(d).cgst": -30})
    data = form(api, first, "SET")
    assert money(cells(data, "tax"), "igst") == (0,) and money(cells(data, "carried"), "igst") == (1000,)
    second, third = opened(reg, "GSTR3B", NOV), opened(reg, "GSTR3B", DAY(2025, 12, 1))
    fill(api, second, (400,), reverse=(0, 50))
    data = form(api, second, "SET")
    assert money(cells(data, "negative"), "igst") == (1000,) and money(cells(data, "negative_rc"), "cgst") == (30,)
    assert money(cells(data, "net"), "igst") == (0,) and money(cells(data, "carried"), "igst") == (600,) and money(cells(data, "reverse"), "cgst") == (20,)
    fill(api, third, (1000,), credit=(100,))
    data = form(api, third, "SET")
    assert money(cells(data, "negative"), "igst") == (600,) and money(cells(data, "net"), "igst") == (400,) and money(cells(data, "after"), "igst") == (300,)
    old = opened(reg, "GSTR3B", DAY(2024, 6, 1))  # the portal keeps it from September 2024 on
    type_in(api, old, "OUT", **{"3.1(a).igst": -900})
    assert not any(carried.negative(opened(reg, "GSTR3B", DAY(2024, 7, 1)))["out"].values())


# ---------------------------------------------------------------- C6: what stops the filing

def test_c6_more_credit_with_reverse_charge_than_tax(make_reg, api):
    reg = make_reg()
    ret = opened(reg, "GSTR3B", OCT)
    type_in(api, ret, "OUT", **{"3.1(d).igst": 100})
    type_in(api, ret, "ITC", **{"4(A)(2).igst": 80, "4(A)(3).igst": 50})
    found = step(api, ret, "validate")["done"]
    said = next(e["text"] for e in found["errors"])
    assert not found["ok"] and "than tax was paid in 3.1(d): IGST Rs 30 too much" in said and "RCM Liability/ITC Statement" in said
    data = type_in(api, ret, "ITC", **{"4.rcm.igst": 40})  # the balance before, as the portal shows it
    assert money(cells(data, "rcm.after"), "igst") == (10,) and step(api, ret, "validate")["done"]["ok"]
    ret.refresh_from_db()
    assert ret.frozen["ledgers"]["rcm"]["igst"] == "10.00"
    data = form(api, opened(reg, "GSTR3B", NOV), "ITC")
    assert money(cells(data, "4.rcm"), "igst") == (10,) and cells(data, "4.rcm")["igst"]["from"] == "the return before"


def test_c6_more_is_reclaimed_than_was_reversed(make_reg, api, chief):
    reg = make_reg()
    ret = opened(reg, "GSTR3B", OCT)
    type_in(api, ret, "ITC", **{"4(A)(5).cgst": 500, "4(D)(1).cgst": 90, "4(B)(2).cgst": 60, "4.reclaim.cgst": 30})
    to_processed(api, ret)
    step(api, ret, "summary")
    GstFigure.objects.filter(ret=ret, key="4.reclaim.cgst").update(value=20)  # changed behind its back: the later steps look again
    said = step(chief, ret, "ready", expect=400)
    assert said["code"] == "blocked" and "More ITC is reclaimed in 4(D)(1) than was reversed before and in 4(B)(2): Central Tax Rs 10 too much" in said["detail"]
    GstReturn.objects.filter(pk=ret.pk).update(state=READY)
    assert step(api, ret, "setoff", expect=400, understood=True)["code"] == "blocked"


def test_c6_the_statements_are_not_asked_for_before_the_portal_had_them(make_reg, api):
    reg = make_reg(since=DAY(2023, 4, 1))
    assert len(form(api, opened(reg, "GSTR3B", DAY(2023, 7, 1)), "ITC")["blocks"]) == 1
    rows = lambda day: [r["key"] for r in form(api, opened(reg, "GSTR3B", day), "ITC")["blocks"][1]["rows"] if r["key"].startswith("4.")]  # noqa: E731
    assert rows(DAY(2023, 8, 1)) == ["4.reclaim"] and rows(DAY(2024, 8, 1)) == ["4.reclaim", "4.rcm"]


def test_c6_a_return_is_not_filed_three_years_late(make_reg, api):
    reg = make_reg(since=DAY(2023, 4, 1))
    ret = opened(reg, "GSTR3B", DAY(2023, 6, 1))
    last = ret.due_date.replace(year=ret.due_date.year + 3)
    assert carried.barred(ret, last) == "" and "more than 3 years after its due date (s.39(11))" in carried.barred(ret, last + dt.timedelta(days=1))
    found = step(api, ret, "validate")["done"]  # due on 20-07-2023
    assert not found["ok"] and any("The portal does not take it any more" in e["text"] for e in found["errors"])
    with pytest.raises(BusinessRuleError):
        carried.refuse_barred(ret, last + dt.timedelta(days=1))
    assert carried.barred(opened(reg, "GSTR3B", OCT)) == ""


def test_c6_the_breakup_on_the_portal_is_remembered(make_reg, api, chief):
    reg = make_reg()
    ret = opened(reg, "GSTR3B", MAY)
    assert not carried.reminder(opened(reg, "GSTR3B", DAY(2026, 1, 1))) and "Tax Liability Breakup" in carried.reminder(ret)
    assert any(i["level"] == "note" and "click SAVE" in i["text"] for i in on_screen(api, reg, MAY)["issues"])
    to_processed(api, ret), step(api, ret, "summary"), step(chief, ret, "ready")
    assert "Tax Liability Breakup" in where(api, ret)["next"]["hint"]


# ---------------------------------------------------------------- around it

def test_the_excel_of_the_forms_keeps_what_is_worked_out_out(make_reg, api):
    from openpyxl import load_workbook
    ret = opened(make_reg(), "GSTR3B", OCT)
    fill(api, ret, (100, 60), (150,))
    for key in ("OUT", "ITC", "EXI", "SET"):
        raw = api.get(f"/api/gst/returns/{ret.id}/forms/{key}/excel?data=1").content
        assert load_workbook(io.BytesIO(raw)).active.max_row > 5
        r = api.post(f"/api/gst/returns/{ret.id}/forms/{key}/excel", {"file": SimpleUploadedFile("t.xlsx", raw)}, format="multipart")
        assert r.status_code == 200 and r.data["changes"] == [], (key, r.data)


def test_the_annual_return_takes_the_one_row_and_asks_to_split_it(make_reg, api):
    reg = make_reg()
    ret = opened(reg, "GSTR3B", DAY(2024, 6, 1))
    type_in(api, ret, "ITC", **{"4(A)(5).cgst": 500, "4(B)(1).cgst": 120})
    filed(ret)
    year = nine(reg)
    asks = lambda: [w["text"] for w in annual_checks.findings(GstReturn.objects.get(pk=year.pk))[1] if "7C has the whole of row 4(B)(1) of GSTR-3B (Central Tax Rs 120" in w["text"]]  # noqa: E731
    held = on_form(year, "ITC")
    assert (held["7C"]["cgst"], held["7E"]["cgst"]) == (120, 0) and asks()
    type_in(api, year, "ITC", **{"7C.cgst": 20, "7E.cgst": 100})
    assert not asks()


def test_the_two_old_rows_become_one(make_reg, api):
    """The migration, on figures as they were typed before."""
    ret, other = opened(make_reg(), "GSTR3B", OCT), None
    for key, value in (("4(B)(1)a.igst", 40), ("4(B)(1)b.igst", 2), ("4(B)(1)b.cess", 7), ("4(B)(2).igst", 5)):
        GstFigure.objects.create(ret=ret, key=key, value=value)
    from apps.core.models import User
    GstEditStep.objects.create(ret=ret, schedule="ITC", user=User.objects.first(), said="x", changes=[])
    move = importlib.import_module("apps.gst.migrations.0012_summary_tables").one_row
    for _ in range(2):  # the second time there is nothing to do
        move(installed, other)
        assert dict(GstFigure.objects.filter(ret=ret).values_list("key", "value")) == {"4(B)(1).igst": 42, "4(B)(1).cess": 7, "4(B)(2).igst": 5}
    assert not GstEditStep.objects.filter(ret=ret).exists()
