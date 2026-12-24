"""Stage 2: the salary routes, the one staging layer and its importers, AIS against the computation, portal logins."""
import io
import json
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from rest_framework.test import APIClient

from apps.computation import services as cs
from apps.computation.models import ComputationRow
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, User
from apps.filing.models import ItrInfo
from apps.imports import ais_map, form16, staging
from apps.imports.models import AisEntry, Form26ASEntry, StagedImport
from apps.portal import services as portal
from apps.portal import vault
from apps.portal.connector import Connector, Fetched, PortalError
from apps.portal.models import CredentialUse, PendingRequest, PortalCredential
from conftest import add_pension, employer_block, on_itr1, run, salary_route
from tests.pdf_maker import lock, make_pdf

D = Decimal
AY = "2026-27"
SPECIMEN = (Path(form16.__file__).parent / "tests_fixtures" / "form16_specimen.pdf").read_bytes()
SECRET = "Portal#Pass-9731"
BANK = "STATE BANK OF INDIA (AAACS8577K.AZ904)"
HEAD = ["SR. NO.", "INFORMATION CODE", "INFORMATION DESCRIPTION", "INFORMATION SOURCE", "COUNT", "AMOUNT"]
AIS_PAGES = [
    "Annual Information Statement (AIS)", "Financial Year 2025-26   Assessment Year 2026-27   Generated on 10/09/2026",
    "Permanent Account Number (PAN) ABCPM4821K", "Name of Assessee MEERA RAO",
    [HEAD, ["1", "SFT-016(TD)", "Interest income - term deposit", BANK, "1", "4,15,290"]],
    [["SR. NO.", "REPORTED ON", "ACCOUNT NUMBER", "ACCOUNT TYPE", "INTEREST AMOUNT", "STATUS"], ["1", "31/05/2026", "XX1122", "Term deposit", "4,15,290", "Active"]],
    [HEAD, ["2", "TDS-194A", "Interest other than on securities", "STATE BANK OF INDIA (MUMS12345B)", "2", "4,00,000"]],
    [["SR. NO.", "QUARTER", "DATE OF PAYMENT/CREDIT", "AMOUNT PAID/CREDITED", "TDS DEDUCTED", "STATUS"],
     ["1", "Q1(Apr-Jun)", "30/06/2025", "2,00,000", "20,000", "Active"], ["2", "Q4(Jan-Mar)", "31/03/2026", "2,00,000", "20,000", "Active"]],
    [HEAD, ["3", "SFT-015", "Dividend income", "INFOSYS LIMITED (AAACI4798L.AZ001)", "2", "9,000"]],
    [["SR. NO.", "QUARTER", "DATE OF PAYMENT/CREDIT", "AMOUNT", "TDS", "STATUS"],
     ["1", "Q1(Apr-Jun)", "12/06/2025", "4,000", "0", "Active"], ["2", "Q3(Oct-Dec)", "05/11/2025", "5,000", "0", "Active"]],
    [HEAD, ["4", "SFT-005", "Purchase of time deposits", BANK, "1", "20,00,000"]],
    [HEAD, ["5", "OTH-991", "Something new", "SOMEBODY", "1", "1,234"]],
]


@pytest.fixture(autouse=True)
def surroundings(settings, tmp_path):
    from cryptography.fernet import Fernet
    settings.MEDIA_ROOT = tmp_path
    settings.CAMITRA_CREDENTIAL_KEY = Fernet.generate_key().decode()
    settings.CAMITRA_PORTAL_CONNECTOR = ""


@pytest.fixture
def api(firm, preparer):
    return api_of(preparer)


def api_of(user):
    from rest_framework.authtoken.models import Token
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.get_or_create(user=user)[0].key}")
    return c


def stage(firm, raw, name="file.pdf", client=None, **kw):
    [i] = staging.upload(firm, [ContentFile(raw, name=name)], client, **kw)
    return i


def tick(imp):
    return staging.update_items(imp, [{"key": x.key, "accepted": True} for x in imp.items.all()])


def reasons(imp):
    return {(x["field"], x["reason"]) for x in imp.exceptions}


def walk(nodes):
    for n in nodes:
        yield n
        yield from walk(n.get("children", []))


# ---------------------------------------------------------------- salary routes (a, b, c)

def test_a_new_itr1_return_opens_on_the_form16_route(make_comp):
    comp = make_comp()
    payload = cs.recalculate(comp)
    row = next(n for n in walk(payload["tree"]) if n["key"] == "sal_form16")
    assert row["label"] == "Salary: as per Form 16 / Certificate (only for ITR-1 & 4)"
    schema = cs.schedule_payload(comp, ComputationRow.objects.get(pk=row["row_id"]))["schema"]
    assert [s["title"] for s in schema["sections"]][:3] == ["Salary details", "Exemptions", "Exempt Perquisites"]
    assert [o["label"] for o in schema["sections"][0]["picker"]["options"]] == [
        "Allowances u/s 17(1)", "Profit in lieu of salary u/s 17(3)", "Salary u/s 17(1)", "Value of perquisites u/s 17(2)"]
    assert not ComputationRow.objects.filter(computation=comp, sheet_node__key="sal_detail").exists()


def test_b_and_c_two_column_sets_and_the_section_fills_itself(make_comp):
    comp = make_comp("old")
    row = salary_route(comp, "sal_detail", employer_block(comp))
    pickers = {s["picker"]["name"]: s["picker"] for s in cs.schedule_payload(comp, row)["schema"]["sections"] if s.get("picker")}
    heads = {name: [c[1] for c in p["columns"]] for name, p in pickers.items()}
    assert heads["s17_1"] == ["Received", "Exempt", "Taxable", "Exemption Section"]
    assert heads["s17_2"] == ["Value", "Recovered", "Net value"]
    kinds = {**pickers["s17_1"]["kinds"], **pickers["allowances"]["kinds"], **pickers["s17_3"]["kinds"]}
    assert [kinds[k]["section"] for k in ("gratuity", "hra", "vrs", "lta", "leave_retirement", "commutation")] == [
        "10(10)", "10(13A)", "10(10C)", "10(5)", "10(10AA)", "10(10A)"]


# ---------------------------------------------------------------- Form 16 (d, e)

def test_d_traces_form16_fills_the_route_and_names_what_it_cannot(firm, preparer, make_comp):
    comp = make_comp()
    i = staging.commit(tick(stage(firm, SPECIMEN)), preparer)
    assert i.is_traces and i.computation == comp
    r = run(comp)
    assert r.total("salaries") == D(1440000) and r.total("tds_tcs") == D(110000)
    assert ("Income / Loss from house property", "BIFURCATION_MISSING") in reasons(i)
    assert ("Deduction u/s 80D", "BIFURCATION_MISSING") in reasons(i)
    assert ("Standard deduction u/s 16(ia)", "ENGINE_OWNED") in reasons(i)
    assert next(x for x in i.exceptions if x["field"] == "Deduction u/s 80D")["figure"] == "25000.00"
    assert all(x["todo"] and x["reason"] in staging.REASONS for x in i.exceptions)
    got = {x.sheet_node.key: (x.value, x.source) for x in ComputationRow.objects.filter(computation=comp, sheet_node__key__in=("d_80c", "d_80ccd1b"))}
    assert got == {"d_80c": (D(150000), "F16"), "d_80ccd1b": (D(50000), "F16")}
    assert run(comp, "old").total("group_80cce") == D(150000)  # the ceiling is worked out, not copied


def test_the_tds_row_says_where_its_figures_came_from(firm, preparer, make_comp):
    comp = make_comp(regime="new")
    source = lambda: next(n for n in walk(cs.recalculate(comp)["tree"]) if n["key"] == "tds_tcs")["source"]
    assert source() is None
    imp = stage(firm, SPECIMEN, kind="FORM16")
    tick(imp)
    staging.commit(imp, preparer)
    comp.refresh_from_db()
    assert source() == "F16"
    row = cs.get_schedule_row(comp, node_key="tds_tcs")
    cs.save_schedule(comp, row, {"entries": [{"tan": "MUMS12345B", "name": "A Bank", "section": "194A", "income": "0", "tds": "100"}]})
    assert source() == "SEVERAL"


def test_form16_again_replaces_itself_and_never_a_typed_deduction(firm, preparer, make_comp):
    comp = make_comp("old")
    row = cs.insert_row(comp, "d_80c")
    cs.save_schedule(comp, row, {"items": [{"kind": "ppf", "amount": "90000"}]})
    for _ in range(2):
        i = staging.commit(tick(stage(firm, SPECIMEN)), preparer)
    row.refresh_from_db()
    assert row.value == D(90000) and row.source == "MANUAL"
    assert ("Life insurance, provident fund etc. u/s 80C", "SOURCE_AMBIGUOUS") in reasons(i)
    assert "IMP001" in {x["code"] for x in cs.recalculate(comp)["issues"] if not x["resolved"]}
    assert run(comp).total("d_80ccd1b") == D(50000)  # imported twice, counted once
    assert ComputationRow.objects.filter(computation=comp, sheet_node__key="employer").count() == 1


def test_dropped_field_stays_out(firm, preparer, make_comp):
    comp = make_comp("old")
    i = tick(stage(firm, SPECIMEN))
    staging.commit(staging.update_items(i, [{"key": "ded_16iii", "dropped": True}, {"key": "ded_80c", "dropped": True}]), preparer)
    r = run(comp)
    assert r.total("tax_on_employment") == 0 and r.total("d_80c") == 0 and r.total("salaries") == D(1515000 - 50000)


def test_e_form16_refuses_an_itr2_return(firm, preparer, make_comp, client_meera):
    comp = make_comp()
    waiting = tick(stage(firm, SPECIMEN))
    ItrInfo.objects.create(computation=comp, answers={"director": True})
    with pytest.raises(BusinessRuleError, match="does not hold enough to fill ITR-2 or ITR-3") as exc:
        stage(firm, SPECIMEN, client=client_meera, ay=AY, kind="FORM16")
    assert exc.value.code == "wrong_form" and "director" in str(exc.value).lower()
    with pytest.raises(BusinessRuleError, match="goes on ITR-2"):
        staging.commit(waiting, preparer)
    assert stage(firm, SPECIMEN).status == "refused"
    assert run(comp).total("salaries") == 0


def test_form16_that_pushes_the_return_off_itr1_leaves_nothing_behind(firm, preparer, make_comp):
    comp = make_comp()
    i = staging.update_items(tick(stage(firm, SPECIMEN)), [{"key": "s17_1", "value": "60,00,000"}])
    with pytest.raises(BusinessRuleError, match="exceeds Rs 50 lakh"):
        staging.commit(i, preparer)
    assert run(comp).total("salaries") == 0 and StagedImport.objects.get(pk=i.pk).status == "parsed"


def test_form16_does_not_overwrite_another_route(firm, preparer, make_comp):
    comp = make_comp()
    block = employer_block(comp)
    cs.save_schedule(comp, salary_route(comp, "sal_detail", block), {"s17_1": [{"kind": "basic", "amount": "500000"}]})
    i = tick(stage(firm, SPECIMEN))
    with pytest.raises(BusinessRuleError, match="already uses"):
        staging.commit(i, preparer, {"block_row_id": block.id})
    assert run(comp).total("salaries") == D(425000)


def test_a_form16_of_the_employers_own_making_says_so(api, firm, client_meera):
    raw = make_pdf(["FORM NO. 16", "PAN of the Employee ABCPM4821K", "Assessment Year 2026-27", "PART B", "(a) Salary as per provisions contained in section 17(1) 800000.00"])
    i = stage(firm, raw)
    got = api.get(f"/api/imports/{i.id}").data
    assert got["status"] == "parsed" and "not by TRACES" in got["notice"] and not any(x["accepted"] for x in got["items"])


def test_malformed_files_never_reach_the_return(firm, preparer, client_meera, make_comp):
    comp = make_comp()
    before = cs.recalculate(comp)["totals"]
    for raw, name in ((b"%PDF-1.4 broken", "a.pdf"), (b"PK\x03\x04 broken", "b.zip"), (b"\x00\x01\x02\xff", "c.txt"), (b"nothing here", "d.txt"), (b'{"a": [', "e.json"), (b"QUJD" * 100, "f.json")):
        i = stage(firm, raw, name, client_meera, ay=AY)
        assert i.status == "failed" and i.error, name
        with pytest.raises(BusinessRuleError):
            staging.commit(i, preparer)
    assert cs.recalculate(comp)["totals"] == before


# ---------------------------------------------------------------- 26AS

STATEMENT = ("File Creation Date^Permanent Account Number (PAN)^Current Status of PAN^Financial Year^Assessment Year\n10-07-2026^ABCPM4821K^Active^2025-2026^2026-2027\n"
             "1^DECCAN ANALYTICS PRIVATE LIMITED^BLRD09421A^1515000.00^110000.00^110000.00\n^1^192^31-Mar-2026^F^03-Apr-2026^-^1515000.00^110000.00^110000.00\n"
             "2^STATE BANK OF INDIA^MUMS12345B^48000.00^4800.00^4800.00\n^1^194A^31-Mar-2026^F^07-Apr-2026^-^40000.00^4000.00^4000.00\n^2^193^31-Mar-2026^F^07-Apr-2026^-^8000.00^800.00^800.00\n")


def test_26as_fills_the_tds_table_and_reports_unknown_employers(firm, preparer, make_comp):
    comp = make_comp()
    i = stage(firm, STATEMENT.encode(), "26as.txt")
    assert (i.kind, i.status, i.ay, i.as_of.isoformat()) == ("26AS", "parsed", AY, "2026-07-10")
    i = staging.commit(i, preparer)
    assert {(e.section, e.tds_deposited) for e in Form26ASEntry.objects.all()} == {("192", D(110000)), ("194A", D(4000)), ("193", D(800))}
    assert run(comp).total("tds_tcs") == D(4800)
    [only] = i.exceptions
    assert "DECCAN" in only["field"] and only["reason"] == "BIFURCATION_MISSING"
    staging.commit(stage(firm, STATEMENT.replace("40000.00^4000.00^4000.00", "40000.00^4100.00^4100.00").encode(), "26as.txt"), preparer)
    assert run(comp).total("tds_tcs") == D(4900)  # brought up to date, not added


def test_26as_in_a_locked_zip_and_dropping_a_line(firm, preparer, client_meera, make_comp):
    comp = make_comp()
    i = stage(firm, zip_locked(STATEMENT.encode(), b"15061988"), "ABCPM4821K-2026.zip")
    assert i.status == "parsed" and i.password_used == "auto", i.error
    staging.update_items(i, [{"key": next(x.key for x in i.items.all() if x.data["section"] == "193"), "dropped": True}])
    staging.commit(i, preparer)
    assert run(comp).total("tds_tcs") == D(4000)
    assert stage(firm, zip_locked(STATEMENT.encode(), b"other"), "x.zip", client_meera).status == "needs_password"


def zip_locked(raw: bytes, password: bytes) -> bytes:
    """The old zip cipher, which the TRACES zip uses and the standard library can only read."""
    import binascii
    import struct
    table = [0] * 256
    for n in range(256):
        c = n
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        table[n] = c
    keys = [0x12345678, 0x23456789, 0x34567890]

    def feed(byte):
        keys[0] = (keys[0] >> 8) ^ table[(keys[0] ^ byte) & 255]
        keys[1] = ((keys[1] + (keys[0] & 255)) * 134775813 + 1) & 0xFFFFFFFF
        keys[2] = (keys[2] >> 8) ^ table[(keys[2] ^ (keys[1] >> 24)) & 255]
    for b in password:
        feed(b)
    crc, out = binascii.crc32(raw), bytearray()
    for b in bytes(11) + bytes([crc >> 24]) + raw:
        t = (keys[2] | 2) & 0xFFFF
        out.append(b ^ ((t * (t ^ 1)) >> 8) & 255)
        feed(b)
    name = b"26as.txt"
    local = struct.pack("<4s5H3I2H", b"PK\x03\x04", 20, 1, 0, 0, 33, crc, len(out), len(raw), len(name), 0) + name
    central = struct.pack("<4s6H3I5H2I", b"PK\x01\x02", 20, 20, 1, 0, 0, 33, crc, len(out), len(raw), len(name), 0, 0, 0, 0, 0, 0) + name
    end = struct.pack("<4s4H2IH", b"PK\x05\x06", 0, 0, 1, 1, len(central), len(local) + len(out), 0)
    data = local + bytes(out) + central + end
    assert zipfile.ZipFile(io.BytesIO(data)).read("26as.txt", pwd=password) == raw
    return data


# ---------------------------------------------------------------- AIS (f)

def load_ais(firm, preparer, pages=None, **changes):
    i = stage(firm, lock(make_pdf(pages or AIS_PAGES), "abcpm4821k15061988"), "ABCPM4821K_AIS.pdf")
    assert (i.kind, i.status, i.password_used) == ("AIS", "parsed", "auto"), i.error
    if changes:
        staging.update_items(i, [{"key": x.key, **changes} for x in i.items.all()])
    return staging.commit(i, preparer)


def test_ais_is_read_and_sorted(firm, preparer, client_meera):
    i = load_ais(firm, preparer)
    assert i.ay == AY and i.as_of.isoformat() == "2026-09-10" and i.client == client_meera
    assert {(e.category, e.amount) for e in AisEntry.objects.all()} == {
        ("deposit_interest", D(415290)), ("deposit_interest", D(400000)), ("dividend", D(9000)), ("time_deposits", D(2000000)), ("unmapped", D(1234))}
    assert ("Not recognised", "SOURCE_AMBIGUOUS") in reasons(i)
    load_ais(firm, preparer)
    assert AisEntry.objects.count() == 5  # a new download takes the place of the old one


def test_f_a_shortfall_holds_back_the_ereturn_until_a_reason_is_recorded(api, firm, preparer, reviewer, make_comp):
    comp = make_comp()
    load_ais(firm, preparer, pages=[*AIS_PAGES[:6]])
    url = f"/api/computations/{comp.id}"
    got = api.get(f"{url}/ais").data
    [row] = got["comparison"]["income"]
    assert (row["ais"], row["computation"], row["shortfall"]) == (D(415290), D(0), D(-415290)) and got["held_back"] == 1
    assert str(got["comparison"]["as_of"]) == "2026-09-10" and any(m["codes"].startswith("SFT-016(TD)") for m in got["mapping"])
    r = api.post(f"{url}/ereturn")
    assert r.status_code == 400 and r.data["code"] == "held_back" and "4,15,290" in r.data["detail"]
    assert api.post(f"{url}/issues/{row['issue_id']}/acknowledge", {"note": "  "}, format="json").status_code == 400
    r = api.post(f"{url}/issues/{row['issue_id']}/acknowledge", {"note": "Joint account; the interest is offered by the first holder"}, format="json")
    assert r.status_code == 200, r.data
    assert cs.ereturn_blockers(comp) == []
    r = api.post(f"{url}/ereturn")
    assert r.data["code"] == "held_back" and "4,15,290" not in str(r.data)  # what is left are blanks of the form itself
    assert api.get(f"{url}/ais").data["comparison"]["income"][0]["reason"] == {"text": "Joint account; the interest is offered by the first holder", "by": "prep"}
    assert AuditLog.objects.filter(action="acknowledge", user=preparer, note__startswith="Joint account").exists()
    # the reason was given for these two figures; when one changes the question is asked again
    cs.save_schedule(comp, cs.insert_row(comp, "os_bank_interest"), {"items": [{"kind": "fd", "bank": "SBI", "amount": "15290"}]})
    assert api.post(f"{url}/ereturn").status_code == 400
    for status in ("review", "approved"):
        comp.status = status
        comp.save()
    with pytest.raises(BusinessRuleError, match="held back"):
        cs.change_status(comp, "filed", reviewer)


def test_same_income_reported_twice_counts_once_and_more_than_ais_is_no_problem(firm, preparer, make_comp):
    comp = make_comp()
    load_ais(firm, preparer)
    found = {x["category"]: x for x in api_of(preparer).get(f"/api/computations/{comp.id}/ais").data["comparison"]["income"]}
    assert found["deposit_interest"]["ais"] == D(415290) and "counted once" in found["deposit_interest"]["remarks"][0]
    cs.save_schedule(comp, cs.insert_row(comp, "os_bank_interest"), {"items": [{"kind": "fd", "bank": "SBI", "amount": "500000"}]})
    assert {i["details"]["category"] for i in cs.recalculate(comp)["issues"] if i["code"] == "AIS001" and not i["resolved"]} == {"dividend"}


def test_ais_figures_entered_on_request(firm, preparer, make_comp):
    comp = make_comp()
    i = load_ais(firm, preparer, enter=True)
    r = run(comp)
    assert r.total("os_bank_interest") == D(415290) and r.total("os_dividends") == D(9000)
    row = ComputationRow.objects.get(computation=comp, sheet_node__key="os_dividends")
    assert row.source == "AIS" and row.document.document_type == "AIS"
    items = cs.schedule_payload(comp, row)["data"]["items"]
    assert [(x["received_on"], x["amount"]) for x in items] == [("2025-06-12", "4000"), ("2025-11-05", "5000")]  # for interest u/s 234C
    assert any(x["reason"] == "SOURCE_AMBIGUOUS" and "STATE BANK" in x["field"] for x in i.exceptions)
    load_ais(firm, preparer, enter=True)
    assert run(comp).total("os_bank_interest") == D(415290)  # entered before: not again
    assert cs.ereturn_blockers(comp) == []


def test_ais_of_another_person_is_not_taken(firm, preparer, client_meera):
    pages = [p.replace("ABCPM4821K", "ZZZPK1111K") if isinstance(p, str) else p for p in AIS_PAGES]
    i = stage(firm, make_pdf(pages), "ais.pdf", client_meera, ay=AY)
    assert i.status == "unmatched" and "ZZZPK1111K" in i.error
    with pytest.raises(BusinessRuleError):
        staging.commit(i, preparer)


@pytest.mark.parametrize("text", [
    "SFT-016(SB)\tInterest income - savings\tHDFC BANK (AAACH2702H)\t1\t12,500\nTDS-194\tDividend\tITC LIMITED (CALI00001A)\t1\t3,000",
    "Information code,Information description,Information source,Count,Amount\nSFT-016(SB),Savings interest,HDFC BANK,1,12500\nTDS-194,Dividend,ITC LIMITED,1,3000\n",
    json.dumps({"sft": [{"informationCode": "SFT-016(SB)", "informationDescription": "Savings", "informationSource": "HDFC BANK", "amount": 12500}],
                "tds": [{"informationCode": "TDS-194", "informationDescription": "Dividend", "informationSource": "ITC", "amount": 3000}]}),
    "1 SFT-016(SB) Interest income savings HDFC BANK (AAACH2702H) 1 12,500\n2 TDS-194 Dividend ITC LIMITED (CALI00001A) 1 3,000",
])
def test_ais_as_table_csv_json_or_plain_lines(firm, preparer, client_meera, text):
    [i] = staging.upload(firm, [], client_meera, AY, text=text)
    assert i.kind == "AIS" and [(x.data["category"], x.value) for x in i.items.all()] == [("savings_interest", "12500"), ("dividend", "3000")], i.error


def test_every_kind_of_line_has_a_place():
    for code, words, key in (("SFT-012", "Sale of immovable property", "property_sale"), ("SFT-012", "Purchase of immovable property", "property_purchase"), ("SFT-17(LES)", "Sale of listed equity share", "securities_sale"),
                             ("TDS-192A", "PF withdrawal", "other_receipts"), ("TDS-Ann.II-SAL", "Salary (TDS Annexure II)", "salary"), ("", "Interest from income tax refund", "refund_interest"), ("XYZ-1", "?", "unmapped")):
        assert ais_map.classify(code, words).key == key, code


def test_tis_is_kept_and_nothing_else(firm, preparer, client_meera):
    i = staging.commit(stage(firm, make_pdf(["Taxpayer Information Summary (TIS)", "PAN ABCPM4821K", "Assessment Year 2026-27"]), "tis.pdf"), preparer)
    assert i.kind == "TIS" and i.document.document_type == "TIS" and not AisEntry.objects.exists()


# ---------------------------------------------------------------- bank interest

def test_bank_interest_feeds_80tta_and_expenses_need_itr2(make_comp):
    comp = make_comp("old")
    row = cs.insert_row(comp, "os_bank_interest")
    cs.save_schedule(comp, row, {"items": [{"kind": "savings", "bank": "HDFC", "account": "1", "amount": "7000"}, {"kind": "fd", "bank": "SBI", "account": "2", "amount": "20000"}]})
    assert run(comp).total("d_80tta") == D(7000)
    cs.save_schedule(comp, row, {"items": [{"kind": "fd", "bank": "SBI", "account": "2", "amount": "20000"}], "expenses": "1000"})
    assert run(comp).total("os_bank_interest") == D(19000)
    on_itr1(comp)
    assert "ITR014" in {i["code"] for i in cs.recalculate(comp)["issues"] if not i["resolved"]}
    with pytest.raises(BusinessRuleError):
        cs.apply_changes(comp, [{"node_key": "d_80tta", "value": "9999", "source": "AIS"}])


# ---------------------------------------------------------------- portal: logins, queue, one download (g)

class FakePortal(Connector):
    fail = ""
    queue = ("26AS",)

    def fetch(self, username, password, ay, wanted):
        assert (username, password) == ("ABCPM4821K", SECRET)
        if self.fail:
            raise PortalError(self.fail)
        files = {"AIS": ("ais.pdf", lock(make_pdf(AIS_PAGES), "abcpm4821k15061988"))} if "AIS" in wanted else {}
        return Fetched(files, {s: "RQ-1" for s in self.queue if s in wanted}, ["Logged in", "Logged out"], True)

    def collect(self, username, password, ay, source, reference):
        assert password == SECRET and reference == "RQ-1"
        return "26as.txt", STATEMENT.encode()


@pytest.fixture
def connected(settings):
    settings.CAMITRA_PORTAL_CONNECTOR = f"{__name__}.FakePortal"
    FakePortal.fail = ""


def test_one_download_then_the_queued_statement_arrives(api, connected, client_meera, preparer):
    api.put(f"/api/clients/{client_meera.id}/credential", {"username": "ABCPM4821K", "password": SECRET}, format="json")
    r = api.post(f"/api/clients/{client_meera.id}/portal/download?ay={AY}", {}, format="json")
    assert r.status_code == 201 and r.data["logged_out"] and r.data["queued"] == ["26AS"] and r.data["imports"][0]["kind"] == "AIS"
    assert not AisEntry.objects.exists()  # staged only: the preparer has not reviewed it
    assert PendingRequest.objects.get().status == "waiting"
    assert portal.poll() == {"checked": 1, "arrived": 1, "failed": 0, "by_hand": 0}
    got = api.get("/api/portal/requests").data
    assert got["arrived"] == 1 and got["requests"][0]["status"] == "ready" and got["requests"][0]["import_id"]
    api.patch(f"/api/portal/requests/{got['requests'][0]['id']}", {"seen": True}, format="json")
    assert api.get("/api/portal/requests").data["arrived"] == 0
    assert list(CredentialUse.objects.order_by("id").values_list("user__username", flat=True)) == ["prep", None]


def test_a_request_placed_by_hand_closes_when_its_file_is_uploaded(api, firm, client_meera):
    assert api.post(f"/api/portal/requests?ay={AY}", {"client_id": client_meera.id, "source": "26AS"}, format="json").status_code == 200
    assert api.post(f"/api/portal/requests?ay={AY}", {"client_id": client_meera.id, "source": "26AS"}, format="json").status_code == 400
    i = stage(firm, STATEMENT.encode(), "26as.txt")
    req = PendingRequest.objects.get()
    assert req.status == "ready" and req.staged == i and not req.seen


def test_without_a_connection_the_button_explains_what_to_do(client_meera, preparer):
    vault.save(client_meera, "ABCPM4821K", SECRET)
    with pytest.raises(BusinessRuleError, match="drop them here together") as exc:
        portal.download(client_meera, AY, preparer, [])
    assert exc.value.code == "not_connected" and not CredentialUse.objects.exists()


def test_failed_session_is_on_record_and_tells_no_secret(connected, client_meera, preparer):
    vault.save(client_meera, "ABCPM4821K", SECRET)
    for FakePortal.fail in ("Wrong password " + SECRET, "A one-time password is needed"):
        with pytest.raises(BusinessRuleError) as exc:
            portal.download(client_meera, AY, preparer, [])
        assert SECRET not in exc.value.message and exc.value.__cause__ is None
    assert CredentialUse.objects.count() == 2
    with pytest.raises(PermissionError):
        CredentialUse.objects.first().delete()


def test_g_the_password_cannot_be_had_back(api, connected, firm, client_meera, preparer, make_comp):
    """Every address of the API, the change log, the admin site and a full export are searched for the password, and for its sealed form."""
    from django.contrib import admin
    from django.core import serializers
    from django.urls import get_resolver
    comp = make_comp()
    url = f"/api/clients/{client_meera.id}/credential"
    r = api.put(url, {"username": "ABCPM4821K", "password": SECRET}, format="json")
    sealed = PortalCredential.objects.get().sealed_password
    assert SECRET not in sealed and r.data["saved"] and set(r.data) == {"saved", "username", "saved_at", "saved_by", "can_store", "connected", "uses"}
    api.post(f"/api/clients/{client_meera.id}/portal/download?ay={AY}", {}, format="json")
    imp = StagedImport.objects.first()
    row = employer_block(comp)
    seen = [r.content.decode()]
    ids = {"client_id": client_meera.id, "pk": None, "entry_id": 1, "row_id": row.id, "result_id": 1, "req_id": 1, "page": 1, "node_key": "interest_234c"}
    called = 0
    for pattern in _addresses(get_resolver()):
        for pk in {comp.id, client_meera.id, imp.id}:
            path = "/" + pattern
            for name, value in ids.items():
                path = path.replace(f"<int:{name}>", str(value if value is not None else pk)).replace(f"<str:{name}>", str(value))
            if "<" in path or path.startswith("/admin") or path.endswith("/portal/download"):  # the last takes no GET
                continue
            r = api.get(path)
            called += r.status_code == 200
            seen.append(r.content.decode("latin-1") if not getattr(r, "streaming", False) else b"".join(r.streaming_content).decode("latin-1"))
    assert called > 12
    seen += [f"{x.old_value} {x.new_value} {x.note}" for x in AuditLog.objects.all()]
    assert AuditLog.objects.filter(model="portal.PortalCredential").exists()
    PortalCredential.objects.get().delete()
    seen += [f"{x.old_value} {x.new_value} {x.note}" for x in AuditLog.objects.filter(model="portal.PortalCredential")]
    assert not any(SECRET in s or sealed in s for s in seen)
    assert PortalCredential not in admin.site._registry and CredentialUse not in admin.site._registry
    vault.save(client_meera, "ABCPM4821K", SECRET)
    assert SECRET not in serializers.serialize("json", PortalCredential.objects.all())


def _addresses(resolver, prefix=""):
    for p in resolver.url_patterns:
        here = prefix + str(p.pattern)
        if hasattr(p, "url_patterns"):
            yield from _addresses(p, here)
        else:
            yield here


def test_no_key_no_password(api, settings, client_meera):
    settings.CAMITRA_CREDENTIAL_KEY = ""
    r = api.put(f"/api/clients/{client_meera.id}/credential", {"username": "x", "password": SECRET}, format="json")
    assert r.status_code == 400 and r.data["code"] == "no_key" and not PortalCredential.objects.exists()
