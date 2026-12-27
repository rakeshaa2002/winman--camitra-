"""TDS stage 5T: the salaries of Quarter 4 in the workbook and in an old return file (TDS_8). Every PAN and TAN is made up."""
from pathlib import Path

import pytest

from apps.computation.models import ComputationRow
from apps.core.models import AuditLog, Client
from apps.tds import salary
from apps.tds.intake import salary_book
from apps.tds.intake.columns import KEEP
from apps.tds.intake.run import ADD, REPLACE
from apps.tds.models import SALARY, Deductee, TdsLayout, TdsReturn, TdsSalary
from tests.tdskit import D, challan_of, day, payee, ret_of
from tests.test_tds_stage2 import ok
from tests.test_tds_stage5 import api, book_of, bring, counts, head_of, lines, many, one, put, raw_of, record, step, tan  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db
FY = "2025-26"


@pytest.fixture
def ret(tan):  # noqa: F811
    return ret_of(tan, SALARY, FY, 4)


@pytest.fixture
def meera(tan, ret):  # noqa: F811
    """An employee with totals only, in the new regime."""
    p = payee(tan.client, "Meera Employee", "ABCPM1234K")
    p.employee_id, p.designation, p.employed_from = "E-01", "Accountant", day("01-04-2020")
    p.save()
    salary.change(ret, {"s17_1": "1200000", "s17_2": "20000", "other_income": "15000", "c80": "150000", "source_tds": "500"}, p)
    return p


@pytest.fixture
def arun(tan, ret):  # noqa: F811
    """An employee with every kind of detail the workbook knows, in the old regime."""
    p = payee(tan.client, "Arun Employee", "ABCPA5678L")
    s = salary.open_(ret, p)
    salary.change(ret, {"regime": "old", "ptax": "2400", "other_tds": "1000"}, p)
    R = lambda **c: {"at": ["x", 1], **c}
    salary_book._write_form16(s, {}, {"parts": [R(item="split_a.basic", amount="600000"), R(item="split_a.hra", amount="240000"), R(item="split_a.nps", amount="60000"), R(item="split_b.car", amount="39600")],
                                      "exempt": [R(item="hra", amount="", description=""), R(item="duty", amount="12000", description="")],
                                      "rent": [R(hra_received="", months="12", rent_pm="20000", city="metro", landlord="Gopal Owner", landlord_pan="ABCPG1234H")]})
    salary_book._write_income(s, [R(item="bank.savings", amount="8000"), R(item="bank.fd", amount="22000"), R(item="dividends", amount="5000"), R(item="house.interest", amount="180000")])
    salary_book._write_via(s, [R(item="v_li", amount="40000", flag=""), R(item="v_ppf", amount="60000", flag=""), R(item="v_d1", amount="20000", flag=""), R(item="v_d2", amount="45000", flag="Yes")])
    salary_book._write_parties(s, [R(kind="LANDLORD", party="Gopal Owner", party_pan="ABCPG1234H"), R(kind="LENDER", party="City Bank", party_pan="AABCC1234D")])
    salary_book._write_fund(s, [R(fund_name="Demo Fund", fund_from="2010-04-01", fund_to="2025-06-30", fund_amount="100000", fund_rate="10", fund_tds="10000")])
    salary.refresh(s)
    return p


def of(ret, p) -> TdsSalary:
    return TdsSalary.objects.select_related("computation__client", "tan__client", "deductee").get(tan=ret.tan, fy=ret.fy, deductee=p)


def income(ret, p) -> str:
    s = of(ret, p)
    return s.figures["by"][s.computation.filing_regime]["total_income"]


def state(ret):
    """All that is entered about the salaries, and what comes of it."""
    out = []
    for s in TdsSalary.objects.filter(tan=ret.tan, fy=ret.fy).select_related("computation__client", "tan", "deductee").order_by("deductee__name"):
        now = salary_book.load([s])[s.id]
        out.append((s.deductee.name, s.deductee.pan, s.deductee.employee_id, now.cells, now.details, {k: v["net_tax"] for k, v in s.figures["by"].items()}, ComputationRow.objects.filter(computation=s.computation).count()))
    return out


def test_the_fixture_says_what_was_entered(ret, arun):
    now = salary_book.load([of(ret, arun)])[of(ret, arun).id]
    assert [len(now.details[k]) for k in ("parts", "exempt", "rent", "income", "via", "parties", "fund")] == [4, 2, 1, 4, 4, 2, 1]
    assert now.cells["s17_1"] == KEEP and now.cells["ptax"] == "2400.00" and now.cells["basic_da"] == KEEP
    f = of(ret, arun).figures["by"]["old"]
    # 9,39,600 less HRA 1,80,000 (rent less a tenth of basic) and 12,000; standard deduction and tax on employment
    assert D(f["exempt"]) == 192000 and D(f["salaries"]) == 939600 - 192000 - 50000 - 2400
    assert D(f["house_property"]) == -180000 and D(f["other_sources"]) == 35000
    assert {d["section"]: D(d["allowed"]) for d in f["deductions"] if D(d["gross"])} == {"80C": 60000, "80D": 45000, "80CCD(2)": 60000, "80TTA": 8000}


def test_export_and_import_again_changes_nothing(api, ret, meera, arun):  # noqa: F811
    before = state(ret)
    raw = raw_of(book_of(api, ret))
    for mode in (ADD, REPLACE):
        imp = step(api, bring(api, ret, "back.xlsx", raw), "review", mode=mode)
        assert counts(imp, "S") == {"same": 2} and imp["outcome"]["removes"] == {}, lines(api, imp, "S")
        assert state(ret) == before
        assert step(api, imp, "save", 400)["code"] == "nothing"


def test_the_blank_format_has_every_sheet(api, ret):  # noqa: F811
    book = book_of(api, ret, "blank")
    assert [s for s in book.sheetnames if book[s].sheet_state == "visible"] == ["Help", "Challan", "Deduction", "Salary", "Salary parts", "Exemptions", "Rent paid", "Other income", "Deductions from income", "Landlords and lenders", "Superannuation fund"]
    assert not {"Standard deduction", "Income tax", "Rebate 87A"} & set(head_of(book["Salary"])), "what is worked out is not asked for"
    assert "Q3" not in book.sheetnames and "Salary" not in book_of(api, ret_of(ret.tan, SALARY, FY, 3), "blank").sheetnames


def test_a_new_employee_comes_in_with_details(api, ret, meera):  # noqa: F811
    book = book_of(api, ret, "blank")
    put(book["Salary"], 3, Name="Nila New", PAN="ABCPN1234M", Employee_ID="E-02", Employed_from="01-04-2025", Regime="Old regime")
    for n, (item, amount) in enumerate((("17(1): Basic salary", 500000), ("17(1): House rent allowance (HRA)", 200000)), 3):
        put(book["Salary parts"], n, Employee_ID="E-02", Item=item, Amount=amount)
    put(book["Rent paid"], 3, PAN="ABCPN1234M", Months=12, Rent_per_month=15000, City="Other city", Landlord="Hari Owner", PAN_of_the_landlord="ABCPH1234J")
    put(book["Deductions from income"], 3, Name="Nila New", Item="80C: Public Provident Fund (PPF)", Amount=70000)
    imp = bring(api, ret, "new.xlsx", raw_of(book))
    assert counts(imp, "S") == {"add": 1}, lines(api, imp, "S")
    row = lines(api, imp, "S")[0]
    assert not Deductee.objects.filter(name="Nila New").exists() and row["cells"]["pan"] != "ABCPN1234M"
    # 7,00,000 less HRA: the lowest of 2,00,000, rent 1,80,000 less 50,000, and 40% of basic; then 50,000 and 70,000
    assert D(row["worked"]["total_income"]) == 700000 - 130000 - 50000 - 70000
    assert [d["title"] for d in row["details"]] == ["Salary parts", "Rent paid", "Deductions from income"] and any("Basic salary" in x for x in row["worked"]["changes"])
    assert imp["outcome"]["sums"]["salaries"]["income"] == row["worked"]["total_income"]
    step(api, imp, "save")
    p = Deductee.objects.get(name="Nila New")
    assert D(income(ret, p)) == 450000 and p.employee_id == "E-02"
    assert not AuditLog.objects.filter(new_value__icontains="ABCPN1234M").exists()


def test_tds_rows_and_deductions_from_income_are_kept_apart(api, ret, meera):  # noqa: F811
    """Two sheets with nearly the same name: one is the TDS of the quarter, the other is 80C and the like."""
    book = book_of(api, ret, "blank")
    put(book["Challan"], 3, Challan_ID=1, Date="05-01-2026", Section="192", Tax=5000, **{"Serial_no.": 21, "BSR_code": "0510308"})
    put(book["Deduction"], 3, Challan_ID=1, Name="Meera Employee", PAN="ABCPM1234K", Amount=100000, Date_paid="31-01-2026", Tax=5000, Section="192")
    put(book["Salary"], 3, Name="Meera Employee", PAN="ABCPM1234K", Regime="Old", **{"Salary_17(1)": 1200000})
    put(book["Deductions from income"], 3, Name="Meera Employee", Item="80C: Life insurance premium", Amount=20000)
    imp = bring(api, ret, "both.xlsx", raw_of(book))
    assert [len(lines(api, imp, k)) for k in ("C", "D", "S")] == [1, 1, 1] and imp["unknown"] == []
    assert [counts(imp, k) for k in ("C", "D", "S")] == [{"add": 1}, {"add": 1}, {"change": 1}]
    assert [d["key"] for d in lines(api, imp, "S")[0]["details"]] == ["via"]
    # a sheet more with TDS rows: one is read, and the other is named
    book.copy_worksheet(book["Deduction"]).title = "Deductions"
    imp = bring(api, ret, "three.xlsx", raw_of(book))
    assert len(lines(api, imp, "D")) == 1 and imp["unknown"] == ["Sheet Deductions"]


def test_a_bad_row_on_any_sheet_saves_nothing_of_that_employee(api, ret, meera, arun):  # noqa: F811
    before = state(ret)
    book = book_of(api, ret)
    names = {book["Salary"].cell(row=r, column=2).value: r for r in (3, 4)}
    put(book["Salary"], names["Meera Employee"], **{"Professional_tax": 1800})
    put(book["Salary"], names["Arun Employee"], **{"Designation": "Manager"})
    at = head_of(book["Deductions from income"])
    book["Deductions from income"].cell(row=4, column=at["Amount"], value="sixty")
    imp = bring(api, ret, "bad.xlsx", raw_of(book))
    assert counts(imp, "S") == {"change": 1, "error": 1}
    bad = lines(api, imp, "S", "error")[0]
    assert bad["cells"]["name"] == "Arun Employee" and list(bad["errors"]) == ["Deductions from income|4|amount"] and "Deductions from income, row 4" in bad["errors"]["Deductions from income|4|amount"]
    part = next(d for d in bad["details"] if d["key"] == "via")
    assert [list(r["errors"]) for r in part["rows"]] == [[], ["amount"], [], []]
    # the marked file has the cell in red on that sheet
    from openpyxl import load_workbook
    import io
    marked = load_workbook(io.BytesIO(api.get(f"/api/tds/imports/{imp['id']}/marked").content))
    cell = marked["Deductions from income"].cell(row=4, column=at["Amount"])
    assert cell.fill.fgColor.rgb == "FFF8C9C4" and marked["Deductions from income"].cell(row=4, column=marked["Deductions from income"].max_column).value
    # corrected on the screen, it goes in
    got = api.patch(f"/api/tds/imports/{imp['id']}/rows", {"changes": [{"key": bad["key"], "detail": ["via", 1], "cells": {"amount": "65000"}}]}, format="json")
    assert got.status_code == 200, got.content[:300]
    imp = one(api, imp["id"])
    assert counts(imp, "S") == {"change": 2} and state(ret) == before
    step(api, imp, "save")
    now = {x[0]: x for x in state(ret)}
    assert now["Meera Employee"][3]["ptax"] == "1800.00" and [r["amount"] for r in now["Arun Employee"][4]["via"]] == ["40000.00", "65000.00", "20000.00", "45000.00"]


def test_an_employee_only_on_a_detail_sheet_is_named(api, ret, meera):  # noqa: F811
    book = book_of(api, ret)
    put(book["Rent paid"], 3, Name="Nobody Known", Months=12, Rent_per_month=10000)
    imp = bring(api, ret, "x.xlsx", raw_of(book))
    bad = lines(api, imp, "S", "error")
    assert len(bad) == 1 and "Nobody Known is not on the sheet Salary" in bad[0]["errors"][""] and bad[0]["at"] == ["Rent paid", 3]


def test_a_total_and_its_parts_must_agree(api, ret, meera):  # noqa: F811
    book = book_of(api, ret)
    put(book["Salary parts"], 3, PAN="ABCPM1234K", Item="17(1): Basic salary", Amount=1000000)
    imp = bring(api, ret, "x.xlsx", raw_of(book))
    assert "come to" in lines(api, imp, "S", "error")[0]["errors"]["s17_1"]
    put(book["Salary parts"], 4, PAN="ABCPM1234K", Item="17(1): Other salary", Amount=200000)
    imp = bring(api, ret, "y.xlsx", raw_of(book))
    assert counts(imp, "S") == {"change": 1}, lines(api, imp, "S")
    step(api, imp, "save")
    assert state(ret)[0][3]["s17_1"] == KEEP and D(of(ret, meera).figures["by"]["new"]["s17_1"]) == 1200000
    # the break-up of 80C takes the place of the total that was typed: it is not counted twice
    book = book_of(api, ret, "blank")
    put(book["Salary"], 3, Name="Meera Employee", PAN="ABCPM1234K")
    put(book["Deductions from income"], 3, PAN="ABCPM1234K", Item="80C: Life insurance premium", Amount=30000)
    imp = bring(api, ret, "z.xlsx", raw_of(book))
    assert any("gives way" in n["text"] for n in lines(api, imp, "S")[0]["notes"])
    step(api, imp, "save")
    now = state(ret)[0]
    assert now[3]["c80"] == KEEP and [(r["item"], r["amount"]) for r in now[4]["via"]] == [("v_li", "30000.00")]


def test_replace_all_takes_out_who_is_not_in_the_file_and_undo_brings_them_back(api, ret, meera, arun):  # noqa: F811
    before = state(ret)
    book = book_of(api, ret)
    for title in book.sheetnames:
        s = book[title]
        if title in ("Help", "Lists", "About this file"):
            continue
        for r in range(s.max_row, 2, -1):
            if "Arun Employee" in [c.value for c in s[r]]:
                s.delete_rows(r)
    imp = step(api, bring(api, ret, "one.xlsx", raw_of(book)), "review", mode=ADD)
    assert imp["outcome"]["removes"] == {} and counts(imp, "S") == {"same": 1}
    imp = step(api, imp, "review", mode=REPLACE)
    assert imp["outcome"]["removes"] == {"salaries": 1}
    asked = step(api, imp, "save", 409)
    assert asked["code"] == "confirm" and asked["removes"] == {"salaries": 1}
    step(api, imp, "save", sure={"salaries": 1})
    assert [x[0] for x in state(ret)] == ["Meera Employee"] and Client.everyone.filter(employee_of=ret.tan.client).count() == 1
    step(api, imp, "undo")
    assert state(ret) == before


def test_what_is_entered_part_by_part_stays(api, ret, meera):  # noqa: F811
    s = of(ret, meera)
    row = salary.by_parts(s)
    before = state(ret)
    assert row and before[0][3]["s17_1"] == KEEP
    raw = raw_of(book_of(api, ret))
    for mode in (ADD, REPLACE):
        assert counts(step(api, bring(api, ret, "a.xlsx", raw), "review", mode=mode), "S") == {"same": 1}
    book = book_of(api, ret)
    put(book["Salary parts"], 3, PAN="ABCPM1234K", Item="17(1): Basic salary", Amount=5)
    imp = bring(api, ret, "b.xlsx", raw_of(book))
    assert counts(imp, "S") == {"error": 1}, (lines(api, imp, "S"), [(r.sheet_node.key, r.meta) for r in ComputationRow.objects.filter(computation=s.computation)])
    bad = lines(api, imp, "S", "error")[0]
    assert "in its own window" in " ".join(bad["errors"].values())


def test_the_same_person_is_not_made_twice(api, ret, meera):  # noqa: F811
    book = book_of(api, ret, "blank")
    put(book["Salary"], 3, Name="Somebody Else", Employee_ID="E-01", **{"Salary_17(1)": 100000})
    put(book["Salary"], 4, Name="Meera Employee", PAN="ABCPX1234K", **{"Salary_17(1)": 100000})
    put(book["Salary"], 5, Name="Meera Employee", Employee_ID="E-01", **{"Salary_17(1)": 1300000})
    imp = bring(api, ret, "x.xlsx", raw_of(book))
    a, b, c = lines(api, imp, "S")
    assert "Meera Employee has this employee ID" in a["errors"]["employee_id"]
    assert b["action"] == "add" and any("with another PAN" in n["text"] for n in b["notes"])
    assert "twice" in c["errors"]["name"] or c["action"] == "change"


def test_data_only_has_the_results(api, ret, arun):  # noqa: F811
    s = book_of(api, ret, "only")["Salary"]
    at = head_of(s, 1)
    assert D(s.cell(row=2, column=at["Total income"]).value) == D(income(ret, arun)) and D(s.cell(row=2, column=at["Salary 17(1)"]).value) == 900000


def q4_file(tan="BLRD12345E", regime="Y", **sd) -> bytes:  # noqa: F811
    """24Q of Quarter 4, by the layout that is loaded: one challan, one deduction, one salary with its S16 and C6A records."""
    x = TdsLayout.objects.get(purpose=SALARY, law="1961", kind="REGULAR", part="Q4")
    lines_ = [f"1^FH^SL1^R^31052026^1^D^{tan}^1^SOME RPU^^^^^^^^"]
    add = lambda kind, **v: lines_.append("^".join([str(len(lines_) + 1), kind, *record(kind, x, **v).split("^")[2:]]))
    bh = {f[0] for f in x.records["BH"]}
    head = {"form": "24Q", "tan": tan, "pan": "AAACD1234E", "fy": "202526", "ay": "202627", "period": "Q4", "name": "DEMO WORKS PRIVATE LIMITED", "deductor_type": "K", "state": "15", "p_name": "RAVI", "p_state": "15"}
    add("BH", **{k: v for k, v in head.items() if k in bh})
    keep = lambda kind, values: {k: v for k, v in values.items() if k in {f[0] for f in x.records[kind]}}
    add("CD", **keep("CD", {"number": "1", "rows": "1", "nil": "N", "tax": "5000.00", "interest": "0.00", "fee": "0.00", "other": "0.00", "total": "5000.00", "mode": "N", "bsr": "0510308", "serial_no": "00321", "date": "07042026", "minor_head": "200",
                                 "interest_here": "0.00", "others_here": "0.00"}))
    add("DD", **keep("DD", {"number": "1", "challan": "1", "mode": "O", "pan": "ABCPA5678L", "name": "ARUN EMPLOYEE", "code": "92B", "amount": "80000.00", "paid_on": "31032026", "deducted_on": "31032026", "tax": "5000.00", "surcharge": "0.00", "cess": "0.00", "total": "5000.00"}))
    add("SD", **{"number": "1", "mode": "A", "pan": "ABCPA5678L", "name": "ARUN EMPLOYEE", "category": "G", "from": "01042025", "to": "31032026", "s17_1": "1000000.00", "s17_2": "0.00", "s17_3": "0.00", "ex_10_13a": "100000.00", "ex_10_14": "10000.00",
                 "house": "-150000.00", "other_income": "20000.00", "regime": regime, "other_tds": "2500.00", "l1_pan": "ABCPG1234H", "l1_name": "GOPAL OWNER", "taxable": "507500.00", "net": "14560.00", **sd})
    for n, (section, amount) in enumerate((("16(ia)", "50000.00"), ("16(iii)", "2500.00")), 1):
        add("S16", salary="1", number=str(n), section=section, amount=amount)
    for n, (section, allowed, gross) in enumerate((("80C", "150000.00", "180000.00"), ("80D", "25000.00", "25000.00"), ("80G", "5000.00", "10000.00"), ("OTHERS", "20000.00", "20000.00")), 1):
        add("C6A", salary="1", number=str(n), section=section, deductible=allowed, gross=gross, qualifying=gross)
    return "\r\n".join(lines_).encode()


def test_an_old_return_file_fills_the_salaries(api, tan):  # noqa: F811
    imp = one(api, many(api, [("24q4.txt", q4_file())])[0]["id"])
    assert (imp["status"], imp["error"]) == ("parsed", ""), imp["error"]
    assert counts(imp, "S") == {"add": 1} and counts(imp, "C") == {"add": 1} and counts(imp) == {"add": 1}, [x["errors"] for t in "CD" for x in lines(api, imp, t)]
    row = lines(api, imp, "S")[0]
    notes = " ".join(n["text"] for n in row["notes"])
    assert "OTHERS" in notes and "80G" in notes and "a loss of" in notes
    step(api, imp, "save")
    ret = TdsReturn.objects.get(tan=tan, purpose=SALARY, fy=FY, quarter=4)
    p = Deductee.objects.get(client=tan.client)
    s = of(ret, p)
    assert s.computation.filing_regime == "old", "Y answers from 2023-24 whether the new regime was left"
    f = s.figures["by"]["old"]
    # 10,00,000 less 1,10,000, 50,000 and 2,500; a loss of 1,50,000 from the house; 20,000; then 1,50,000, 25,000 and 5,000
    assert D(f["exempt"]) == 110000 and D(f["gti"]) == 1000000 - 110000 - 52500 - 150000 + 20000 and D(f["via_total"]) == 180000
    assert s.other_tds == 2500 and [(x.kind, x.name) for x in s.parties.all()] == [("LANDLORD", "GOPAL OWNER")]
    assert ("and CA Mitra makes it" in notes) == (D(f["total_income"]) != 507500)
    # the same file once more changes nothing
    again = one(api, many(api, [("24q4.txt", q4_file())])[0]["id"])
    assert counts(again, "S") == {"same": 1}


def test_a_salary_that_differs_from_the_file_is_kept_unless_all_is_replaced(api, tan, ret):  # noqa: F811
    p = payee(tan.client, "Arun Employee", "ABCPA5678L")
    salary.change(ret, {"s17_1": "700000"}, p)
    imp = one(api, many(api, [("24q4.txt", q4_file(regime="N"))])[0]["id"])
    row = lines(api, imp, "S")[0]
    assert row["action"] == "same" and "stays as it is here" in row["notes"][-1]["text"]
    imp = step(api, imp, "review", mode=REPLACE)
    assert counts(imp, "S") == {"change": 1}
    step(api, imp, "save", sure=imp["outcome"]["removes"])
    assert of(ret, p).computation.filing_regime == "new" and D(of(ret, p).figures["by"]["new"]["s17_1"]) == 1000000


def test_a_year_that_is_not_loaded_brings_the_rest(api, tan):  # noqa: F811
    raw = q4_file().replace(b"202526", b"202324").replace(b"202627", b"202425")
    for a, b in ((b"07042026", b"05042024"), (b"31032026", b"31032024"), (b"01042025", b"01042023"), (b"31052026", b"31052024")):
        raw = raw.replace(a, b)
    imp = one(api, many(api, [("old.txt", raw)])[0]["id"])
    assert counts(imp, "S") == {"error": 1} and counts(imp) == {"add": 1}, imp
    assert "Not loaded" in lines(api, imp, "S")[0]["errors"][""]


def test_the_official_sample_of_quarter_4_layout_fields_are_known():
    """Every field that of_file reads is one of the official layout."""
    x = TdsLayout.objects.get(purpose=SALARY, law="1961", kind="REGULAR", part="Q4")
    names = {f[0] for f in x.records["SD"]}
    assert set(salary_book.EXEMPT_IN_FILE) | {"here_salary", "other_salary", "other_tds", "other_income", "source_tds", "house", "taxable", "net", "regime", "category", "fund_name", "fund_from", "fund_to", "fund_amount", "fund_rate", "fund_tds"} <= names
    assert {f"{a}{n}_{b}" for a in "lb" for n in range(1, 5) for b in ("pan", "name")} <= names and Path(salary_book.__file__).exists()
