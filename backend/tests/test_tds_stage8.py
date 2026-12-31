"""TDS stage 8T: the certificates (10.1 to 10.6). Every person, PAN, TAN and certificate is made up; no real certificate has been seen."""
import io
import zipfile

import pdfplumber
import pytest
from django.core import mail
from django.db import transaction
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.core.models import AuditLog
from apps.tds.certs import read, sending
from apps.tds.certs.joining import join, signature
from apps.tds.filing import asked
from apps.tds.models import Deductee, TdsCertificate, TdsDueDate, TdsFile, TdsReturn, TdsSending
from conftest import day_is, not_yet_loaded
from tests.tdscertkit import ASHA, BUILD, RAVI, paper, salary_a, sign, zipped
from tests.tdsfilekit import URL, client_of, fresh, start, upload
from tests.tdskit import D, pay, payee, ret_of
from tests.test_tds_stage2 import ok, refused
from tests.test_tds_stage6 import api, by_book, office  # noqa: F401 (fixtures)
from tests.test_tds_stage7 import _paid, boss, filed, quarter1  # noqa: F401 (fixtures)
from tests.test_tds_stage7_more import as_filed, salaries  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db
C = TdsCertificate
MEERA, DEV = "ABCPM4821K", "ABCPN4821K"


def page(api, ret):  # noqa: F811
    return ok(api.get(f"{URL}/returns/{ret.pk}/certificates"))


def bring(api, ret, *files, code=None, **more):  # noqa: F811
    """files: (name, raw). Without save=1 it is only looked at."""
    r = api.post(f"{URL}/returns/{ret.pk}/certificates", {"files": [upload(n, raw) for n, raw in files], **more}, format="multipart")
    return ok(r, code or (201 if more.get("save") else 200))


def states(api, ret):  # noqa: F811
    return {x["name"]: x["state"] for x in page(api, ret)["lines"]}


def of(name):
    return C.objects.get(deductee__name=name)


def words(raw):
    with pdfplumber.open(io.BytesIO(raw)) as p:
        return [x.extract_text() for x in p.pages]


def three(signed=True):
    s = sign if signed else (lambda raw: raw)
    return [("one.pdf", s(paper(RAVI, "2,000.00", number="AAAAAAA"))), ("two.pdf", s(paper(ASHA, "20,000.00", number="BBBBBBB"))), ("three.pdf", s(paper(BUILD, "10,000.00", number="CCCCCCC")))]


@pytest.fixture
def post(settings):
    settings.CAMITRA_ALERT_FROM = "office@example.com"
    Deductee.objects.filter(pan=RAVI).update(email="ravi@example.com")
    Deductee.objects.filter(pan=ASHA).update(email="asha@example.com")
    Deductee.objects.filter(pan=BUILD).update(email="build@example.com")


def the_list(boss, ret, *ids):  # noqa: F811
    return ok(boss.post(f"{URL}/returns/{ret.pk}/certificates/list", {"ids": list(ids)}, format="json"))


def send(boss, ret, line):  # noqa: F811
    with transaction.atomic():  # the address has no transaction of its own, and what it refuses must not end the one of the test
        return boss.post(f"{URL}/returns/{ret.pk}/certificates/send", {"payee": line["id"], "mark": line["mark"]}, format="json")


# ---------------------------------------------------------------- 10.1, 10.2: who needs one, and filing them by PAN

def test_10_1_who_needs_a_certificate_and_how_far_it_is(api, filed):  # noqa: F811
    got = page(api, filed)
    assert (got["form"], got["needed"], got["due"], got["why"]) == ("131", 3, "2026-08-15", "")
    assert [(x["name"], D(x["tax"]), x["state"]) for x in got["lines"]] == [("Asha Consultant", D(20000), "NEEDED"), ("Demo Builders Limited", D(10000), "NEEDED"), ("Ravi Contractor", D(2000), "NEEDED")]
    assert ASHA not in str(got) and got["overdue"] == 0
    request = ok(api.post(f"{URL}/returns/{filed.pk}/requests", {"source": asked.CERT, "reference": "55512345"}, format="json"), 201)
    assert set(states(api, filed).values()) == {"REQUESTED"}
    ok(api.patch(f"{URL}/requests/{request['id']}", {"status": "ready"}, format="json"))
    assert set(states(api, filed).values()) == {"READY"}
    assert bring(api, filed, three(False)[0], three(True)[1], save=1)["missing"] == ["Demo Builders Limited"]
    assert states(api, filed) == {"Ravi Contractor": "DOWNLOADED", "Asha Consultant": "SIGNED", "Demo Builders Limited": "NEEDED"}
    lines = {x["name"]: x for x in page(api, filed)["lines"]}
    assert "no certificate for this payee" in lines["Demo Builders Limited"]["notes"][0]["text"] and page(api, filed)["requests"][0]["status"] == "done"
    day_is(2026, 8, 16)
    assert page(api, filed)["overdue"] == 3 and page(api, filed)["late"] is True


def test_10_2_the_pan_in_the_file_decides_and_never_its_name(api, filed):  # noqa: F811
    """The two files have each other's PAN as their name."""
    a, b = (f"{ASHA}_Q1_2027-28.pdf", paper(RAVI, "2,000.00")), (f"{RAVI}_Q1_2027-28.pdf", paper(ASHA, "20,000.00"))
    got = bring(api, filed, a, b)
    assert [(x["payee_name"], x["action"]) for x in got["files"]] == [("Ravi Contractor", "new"), ("Asha Consultant", "new")] and not C.objects.exists()
    assert ASHA not in str(got) and RAVI not in str(got)
    bring(api, filed, a, b, save=1)
    assert RAVI in " ".join(words(bytes(of("Ravi Contractor").file.content))) and ASHA in " ".join(words(bytes(of("Asha Consultant").file.content)))
    assert not TdsFile.objects.filter(name__regex="[A-Z]{5}[0-9]{4}[A-Z]").exists() and "PAN" not in of("Ravi Contractor").file.name


def test_10_2_what_does_not_belong_here_is_listed_and_not_filed(api, filed):  # noqa: F811
    other = payee(filed.tan.client, "Kiran Untaxed", "ABCPK7777K")
    got = bring(api, filed, ("a.pdf", paper("ABCPZ9999Z")), ("b.pdf", paper(other.pan)), ("c.pdf", paper(RAVI, tan="MUMD12345E")), ("d.pdf", paper(RAVI, form="133")), ("e.pdf", paper(RAVI, since="01-Jul-2026", until="30-Sep-2026")),
                ("f.pdf", paper(RAVI, more=[f"AAACD1234E     BLRD12345E     {ASHA}"])), ("g.pdf", paper("PANNOTAVBL")), ("h.txt", b"hello"), ("i.pdf", b"%PDF-1.4 broken"), save=1)
    said = {x["name"]: (x["action"], x["why"]) for x in got["files"]}
    assert said["a.pdf"][0] == said["b.pdf"][0] == "nobody" and "No payee of this return has the PAN" in said["a.pdf"][1] and "ABCPZ" not in str(got) and "No tax was deducted from Kiran" in said["b.pdf"][1]
    assert {said[f"{k}.pdf"][0] for k in "cdefgi"} | {said["h.txt"][0]} == {"bad"}
    for key, text in {"c.pdf": "another TAN", "d.pdf": "Form 133, not 131", "e.pdf": "01-07-2026 to 30-09-2026", "f.pdf": "names 2 payees", "g.pdf": "whose certificate", "h.txt": "not a PDF", "i.pdf": "cannot be opened"}.items():
        assert text in said[key][1], (key, said[key])
    assert not C.objects.exists() and len(got["missing"]) == 3


def test_10_2_a_zip_and_its_password(api, filed):  # noqa: F811
    files = {f"folder/{n}": raw for n, raw in three()}
    assert [x["action"] for x in bring(api, filed, ("all.zip", zipped(files)))["files"]] == ["new"] * 3
    r = api.post(f"{URL}/returns/{filed.pk}/certificates", {"files": [upload("all.zip", zipped(files, "BLRD12345E_777"))]}, format="multipart")
    assert refused(r, "has a password", code=409)["code"] == "password"
    assert [x["action"] for x in bring(api, filed, ("all.zip", zipped(files, "BLRD12345E_777")), password="BLRD12345E_777")["files"]] == ["new"] * 3
    ok(api.post(f"{URL}/returns/{filed.pk}/requests", {"source": asked.CERT, "reference": "777"}, format="json"), 201)
    assert [x["action"] for x in bring(api, filed, ("all.zip", zipped(files, "BLRD12345E_777")))["files"]] == ["new"] * 3  # TAN and number of the request
    assert "locked file of TRACES" in bring(api, filed, ("form16a.zip", zipped({"data.txt": b"x"})))["files"][0]["why"]


def test_10_2_the_same_again_a_new_one_and_a_doubtful_one(api, filed):  # noqa: F811
    old, new, signed = paper(number="AAAAAAA"), paper(number="ZZZZZZZ"), sign(paper(number="AAAAAAA"))
    bring(api, filed, ("a.pdf", old), save=1)
    assert bring(api, filed, ("a.pdf", old))["files"][0]["action"] == "same"
    got = bring(api, filed, ("b.pdf", new), save=1)["files"][0]
    assert got["action"] == "again" and "another number" in got["why"] and of("Ravi Contractor").facts["number"] == "ZZZZZZZ"
    got = bring(api, filed, ("c.pdf", signed), save=1)["files"][0]
    assert got["action"] == "doubt" and of("Ravi Contractor").facts["number"] == "ZZZZZZZ"  # signed is the old one: not taken without a word
    bring(api, filed, ("c.pdf", signed), save=1, doubts=1)
    assert of("Ravi Contractor").facts["number"] == "AAAAAAA" and of("Ravi Contractor").state == C.SIGNED
    assert bring(api, filed, ("a.pdf", old))["files"][0]["action"] == "doubt"  # signed is here, this one is not
    two = bring(api, filed, ("x.pdf", paper(ASHA, "20,000.00", number="AAAAAAA")), ("y.pdf", paper(ASHA, "20,000.00", number="BBBBBBB")))["files"]
    assert [x["action"] for x in two] == ["new", "doubt"] and "second certificate" in two[1]["why"]


def test_a_payee_without_a_valid_pan_gets_none_and_is_said_so(api, office, preparer, reviewer):  # noqa: F811
    ret = ret_of(office)
    nobody, ravi = payee(office.client, "No Pan Traders", ""), payee(office.client)
    c = _paid(office, "30-04-2026", 0, {"1023": 42000})
    pay(ret, nobody, "1023", "200000", "10-04-2026", c, rate=D(20), tax=D(40000))
    pay(ret, ravi, "1023", "200000", "10-04-2026", c)
    day_is(2026, 7, 20)
    got = page(api, as_filed(ret, preparer, reviewer, on="2026-07-20"))
    assert got["needed"] == 1 and [(x["name"], x["state"]) for x in got["lines"]] == [("No Pan Traders", "NO_PAN"), ("Ravi Contractor", "NEEDED")]
    assert "correction return" in got["lines"][0]["notes"][0]["text"]
    refused(client_of(reviewer).post(f"{URL}/returns/{ret.pk}/certificates/given", {"ids": [ravi.pk], "how": "", "on": "2026-07-20"}, format="json"), "Say how")


def test_not_before_the_return_is_filed(api, quarter1):  # noqa: F811
    got = page(api, quarter1)
    assert "filed and accepted" in got["why"] and got["lines"] == []
    refused(api.post(f"{URL}/returns/{quarter1.pk}/certificates", {"files": [upload("a.pdf", paper())]}, format="multipart"), "filed and accepted", code=409)


# ---------------------------------------------------------------- 10.4: the challans

def test_10_4_unmatched_and_overbooked_challans_are_said(api, filed):  # noqa: F811
    bring(api, filed, ("a.pdf", paper(challans=[("1,200.00", "F"), ("500.00", "U"), ("300.00", "O")])), ("b.pdf", paper(ASHA, "20,000.00", paid="15,000.00", challans=[("20,000.00", "P")])), save=1)
    lines = {x["name"]: x for x in page(api, filed)["lines"]}
    assert lines["Ravi Contractor"]["matching"] == {"F": 1, "U": 1, "O": 1}
    bad = [x["text"] for x in lines["Ravi Contractor"]["notes"] if x["level"] == "error"]
    assert len(bad) == 2 and "unmatched (U)" in bad[0] and "Rs 500" in bad[0] and "0510308" in bad[0] and "overbooked (O)" in bad[1] and "more is claimed" in bad[1]
    assert not [x for x in lines["Asha Consultant"]["notes"] if x["level"] == "error"] and "Only Rs 15,000 of Rs 20,000" in lines["Asha Consultant"]["notes"][0]["text"]
    firm = ok(api.get(f"{URL}/certificates"))
    assert firm["sum"]["wrong"] == 1 and firm["rows"][0]["wrong"] == 1
    assert [x["id"] for x in ok(api.get(f"{URL}/certificates?show=wrong"))["rows"]] == [filed.pk]


def test_another_tax_than_filed_is_said(api, filed):  # noqa: F811
    bring(api, filed, ("a.pdf", paper(tax="1,500.00")), save=1)
    assert any("says Rs 1,500 was deducted, the return says Rs 2,000" in n["text"] for n in {x["name"]: x for x in page(api, filed)["lines"]}["Ravi Contractor"]["notes"])


# ---------------------------------------------------------------- 10.3: salary

def test_10_3_part_a_from_traces_and_part_b_from_here_become_one(api, salaries):  # noqa: F811
    ret, meera, dev = salaries
    got = page(api, ret)
    assert (got["form"], got["due"], got["salary"]) == ("16", "2026-06-15", True) and {x["part_b"]["state"] for x in got["lines"]} == {"DRAFT"}
    r = api.get(f"{URL}/returns/{ret.pk}/certificates/{meera.pk}")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and "ABCP" not in r["Content-Disposition"]
    raw = b"".join(r.streaming_content) if r.streaming else r.content
    text = "\n".join(words(raw))
    assert "Part B" in text and "It is not a certificate until it is signed" in text and "Part A is issued by TRACES" in text and b"DRAFT" in _plain(raw) and MEERA in text
    for figure in ("15,75,000", "75,000", "15,00,000"):  # salary, standard deduction, income: as filed
        assert figure in text, figure
    assert "FORM NO. 16, PART A" not in text.upper()
    bring(api, ret, ("a.pdf", salary_a(MEERA, "50,000.00")), save=1)
    r = api.get(f"{URL}/returns/{ret.pk}/certificates/to-sign?ids={meera.pk},{dev.pk}")
    z = zipfile.ZipFile(io.BytesIO(b"".join(r.streaming_content) if r.streaming else r.content))
    assert z.namelist() == ["Form 16 2025-26 Meera Rao.pdf", "Left out.txt"] and "Dev Naik: There is no certificate from TRACES yet." in z.read("Left out.txt").decode()
    whole = z.read(z.namelist()[0])
    pages = words(whole)
    assert "PART A" in pages[0] and "Part B" in pages[1] and "Not valid without a signature" in "".join(pages) and b"DRAFT" not in _plain(whole)
    got = bring(api, ret, ("signed.pdf", sign(whole)), save=1)
    assert [(x["action"], x["parts"]) for x in got["files"]] == [("again", "AB")] and of("Meera Rao").state == C.SIGNED
    line = {x["name"]: x for x in page(api, ret)["lines"]}["Meera Rao"]
    assert line["part_b"]["state"] == "SIGNED" and D(line["tax"]) == 50000


def _plain(raw: bytes) -> bytes:
    """What is written on the pages, with the watermark."""
    from pypdf import PdfReader
    return b"".join(p.get_contents().get_data() for p in PdfReader(io.BytesIO(raw)).pages)


def test_10_3_a_part_a_that_is_signed_already_is_not_touched(api, salaries, boss, post):  # noqa: F811
    ret, meera, _ = salaries
    Deductee.objects.filter(pk=meera.pk).update(email="meera@example.com")
    bring(api, ret, ("a.pdf", sign(salary_a(MEERA, "50,000.00"))), save=1)
    assert of("Meera Rao").state == C.HERE and "Part B is not signed" in the_list(boss, ret, meera.pk)["lines"][0]["why"]
    z = zipfile.ZipFile(io.BytesIO(api.get(f"{URL}/returns/{ret.pk}/certificates/to-sign").content))
    assert z.namelist()[0] == "Form 16, Part B 2025-26 Meera Rao.pdf"
    bring(api, ret, ("b.pdf", sign(z.read(z.namelist()[0]))), save=1)
    c = of("Meera Rao")
    assert c.state == C.SIGNED and c.part_b_id and c.file_id != c.part_b_id
    assert ok(send(boss, ret, the_list(boss, ret, meera.pk)["lines"][0]))["state"] == "SENT"
    assert [n for n, _, _ in mail.outbox[0].attachments] == ["Form 16 2025-26 Meera Rao.pdf", "Form 16, Part B 2025-26 Meera Rao.pdf"]


def test_10_3_part_b_is_what_was_filed_and_not_what_was_changed_since(api, salaries):  # noqa: F811
    from apps.tds.certs.partb import OwnPart
    ret, meera, dev = salaries
    before = "\n".join(words(OwnPart(fresh(ret)).made(dev.pk, D(30000), draft=True)))
    assert "Tax on employment" in before and "2,400" in before and "1,00,000" in before and "Taxed under the new regime, section 115BAC(1A): No" in before
    ok(api.patch(f"{URL}/payees/{dev.pk}", {"name": "Dev Other"}, format="json"))
    assert "Dev Naik" in "\n".join(words(OwnPart(fresh(ret)).made(dev.pk, D(30000), draft=True)))


def test_10_3_the_lines_of_form_130_are_not_guessed(api, office, preparer, reviewer):  # noqa: F811
    from apps.tds.certs.partb import OwnPart
    from apps.tds.models import SALARY
    not_yet_loaded("2027-28")
    ret = ret_of(office, SALARY, "2026-27", 4)
    assert "not loaded for Tax Year 2026-27" in OwnPart(ret).why_not(1)
    r = ret_of(office, SALARY, "2026-27", 1)
    assert "once a year" in page(api, r)["why"]


def test_10_3_the_other_certificates_have_no_part_made_here(api, filed):  # noqa: F811
    ravi = Deductee.objects.get(pan=RAVI)
    refused(api.get(f"{URL}/returns/{filed.pk}/certificates/{ravi.pk}"), "comes from TRACES only", code=404)
    bring(api, filed, *three(False), save=1)
    z = zipfile.ZipFile(io.BytesIO(api.get(f"{URL}/returns/{filed.pk}/certificates/to-sign").content))
    assert len(z.namelist()) == 3 and z.read("Form 131 Q1 2026-27 Ravi Contractor.pdf") == three(False)[0][1]  # to the letter as TRACES gave it


def test_10_3_the_statement_of_perquisites_adds_up(api, office, preparer, reviewer):  # noqa: F811
    from apps.tds.certs.partb import perquisites
    from apps.tds.law import form_of_year
    from apps.tds.models import SALARY
    figures = {"s17_1": 1000000, "s17_2": 90000, "s17_3": 5000, "salaries": 1020000, "perquisites": [{"kind": "car", "label": "Motor car", "value": 40000, "recovered": 10000, "net": 30000}, {"kind": "other", "label": "Holiday home", "value": 60000, "recovered": 0, "net": 60000}],
               "exempt_lines": [{"section": "10(10CC)", "label": "Tax on perquisites", "amount": 7000}]}
    p = perquisites(form_of_year(SALARY, "2025-26"), {"regime": "old", "figures": {"by": {"old": figures}}}, D(50000), ["head"], ["end"])
    rows = {r[1]: r for r in p.tables[0].rows}
    total = rows["Total value of perquisites"]
    assert [D(str(x)) for x in total[2:5]] == [D(100000), D(10000), D(90000)]
    assert any("Holiday home" in str(k) for k in rows)


# ---------------------------------------------------------------- 10.5: signing

def test_10_5_a_file_that_was_changed_after_signing_is_not_signed(api, filed, boss, post):  # noqa: F811
    good = sign(paper())
    assert (signature(paper()), signature(good), signature(good + b"\n% added\n"), signature(join(good, paper()))) == ("", "whole", "part", "")
    got = bring(api, filed, ("a.pdf", good + b"\n% added\n"), save=1)["files"][0]
    assert got["action"] == "doubt" and "after it was signed" in got["why"] and not C.objects.exists()
    bring(api, filed, ("a.pdf", good + b"\n% added\n"), save=1, doubts=1)
    assert of("Ravi Contractor").state == C.HERE and "not signed" in the_list(boss, filed, of("Ravi Contractor").deductee_id)["lines"][0]["why"]


# ---------------------------------------------------------------- 10.6: sending

def test_10_6_one_at_a_time_after_the_list_was_confirmed(api, boss, filed, post, reviewer):  # noqa: F811
    bring(api, filed, *three(), save=1)
    got = the_list(boss, filed)
    assert got["ready"] == 3 and [(x["name"], x["email"]) for x in got["lines"]] == [("Asha Consultant", "asha@example.com"), ("Demo Builders Limited", "build@example.com"), ("Ravi Contractor", "ravi@example.com")]
    assert mail.outbox == []
    boss = APIClient()  # with a real login: the token says who sent it
    boss.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=reviewer).key}")
    for line in got["lines"]:
        assert ok(send(boss, filed, line))["state"] == "SENT"
    assert [m.to for m in mail.outbox] == [["asha@example.com"], ["build@example.com"], ["ravi@example.com"]] and not any(m.cc or m.bcc for m in mail.outbox)
    for m, pan in zip(mail.outbox, (ASHA, BUILD, RAVI), strict=True):
        (name, content, _), = m.attachments
        text = " ".join(words(content))
        assert pan in text and not [p for p in (ASHA, BUILD, RAVI) if p != pan and p in text]  # the mail has the PAN of nobody else in it
        assert pan not in m.subject + m.body + name
    s = TdsSending.objects.get(certificate__deductee__pan=RAVI)
    assert (s.to, s.state, str(s.on), s.created_by.username) == ("ravi@example.com", "SENT", "2026-07-20", reviewer.username)
    assert states(api, filed) == dict.fromkeys(("Asha Consultant", "Demo Builders Limited", "Ravi Contractor"), "SENT") and page(api, filed)["lines"][2]["sendings"][0]["by"]
    refused(send(boss, filed, got["lines"][0]), "not the one you confirmed", code=409)  # a second click
    assert len(mail.outbox) == 3


def test_10_6_nobody_ever_gets_the_certificate_of_somebody_else(api, boss, filed, post):  # noqa: F811
    """The file of one payee is put to another behind the back of the program, with everything that was noted about it. The PAN is read again in the file itself."""
    bring(api, filed, *three(), save=1)
    ravi, asha = of("Ravi Contractor"), of("Asha Consultant")
    C.objects.filter(pk=ravi.pk).update(file=asha.file)
    line = the_list(boss, filed, ravi.deductee_id)["lines"][0]
    assert line["why"] == ""  # from what was noted, nothing looks wrong
    refused(send(boss, filed, line), "Ravi Contractor: not sent. The PAN in this file is not the PAN of the payee.", code=409)
    assert mail.outbox == [] and not TdsSending.objects.exists() and of("Ravi Contractor").state == C.SIGNED


def test_10_6_a_pan_or_address_that_changed_after_the_list(api, boss, filed, post):  # noqa: F811
    bring(api, filed, *three(), save=1)
    line = the_list(boss, filed)["lines"][2]
    Deductee.objects.filter(pan=RAVI).update(email="other@example.com")
    assert refused(send(boss, filed, line), "Look at the list again", code=409)["code"] == "changed"
    Deductee.objects.filter(pan=RAVI).update(pan="ABCPR9999K")
    got = the_list(boss, filed)["lines"][2]
    assert "PAN of this payee was changed" in got["why"] and got["mark"] == ""
    refused(send(boss, filed, {**line}), "PAN of this payee was changed", code=409)
    assert mail.outbox == [] and any("not sent" in n["text"] for n in {x["name"]: x for x in page(api, filed)["lines"]}["Ravi Contractor"]["notes"])


def test_10_6_who_cannot_be_sent_to_and_why(api, boss, filed, post):  # noqa: F811
    bring(api, filed, *three(False)[:1], *three()[1:], save=1)
    Deductee.objects.filter(pan=ASHA).update(email="")
    Deductee.objects.filter(pan=BUILD).update(email="not an address")
    got = {x["name"]: x["why"] for x in the_list(boss, filed)["lines"]}
    assert "No e-mail address" in got["Asha Consultant"] and "not right" in got["Demo Builders Limited"] and "not signed" in got["Ravi Contractor"]
    Deductee.objects.filter(pan__in=[ASHA, BUILD]).update(email="shared@example.com")
    assert ["The same address as Demo Builders Limited."] == the_list(boss, filed)["lines"][0]["notes"]


def test_10_6_a_mail_that_fails_is_written_down_and_can_be_sent_again(api, boss, filed, post, monkeypatch):  # noqa: F811
    bring(api, filed, *three(), save=1)
    line = the_list(boss, filed)["lines"][2]

    def broken(self, *a, **k):
        raise ConnectionRefusedError("ravi@example.com refused")

    monkeypatch.setattr(sending.EmailMessage, "send", broken)
    got = ok(send(boss, filed, line))
    assert got["state"] == "FAILED" and "ConnectionRefusedError" in got["error"] and "ravi" not in got["error"]
    assert of("Ravi Contractor").state == C.SIGNED and TdsSending.objects.get().state == "FAILED"
    monkeypatch.undo()
    assert ok(send(boss, filed, the_list(boss, filed)["lines"][2]))["state"] == "SENT" and TdsSending.objects.count() == 2


def test_10_6_without_a_mail_server_nothing_is_sent(api, boss, filed, settings):  # noqa: F811
    settings.CAMITRA_ALERT_FROM = ""
    bring(api, filed, *three(), save=1)
    got = the_list(boss, filed)
    assert got["mail"] is False and "not set up" in got["mail_why"]
    refused(send(boss, filed, {"id": of("Ravi Contractor").deductee_id, "mark": "x"}), "not set up", code=409)


def test_10_6_given_in_another_way_and_taken_back(api, boss, filed):  # noqa: F811
    bring(api, filed, *three(), save=1)
    ravi = Deductee.objects.get(pan=RAVI)
    at = f"{URL}/returns/{filed.pk}/certificates/given"
    refused(boss.post(at, {"ids": [], "how": "On paper", "on": "2026-07-20"}, format="json"), "Tick")
    refused(boss.post(at, {"ids": [ravi.pk], "how": "On paper", "on": "2026-07-21"}, format="json"), "has not come")
    assert ok(boss.post(at, {"ids": [ravi.pk], "how": "On paper, signed", "on": "2026-07-19"}, format="json"))["given"] == 1
    line = page(api, filed)["lines"][2]
    assert (line["state"], line["sent_to"], line["sendings"][0]["way"]) == ("SENT", "On paper, signed", "Given in another way")
    refused(api.delete(f"{URL}/returns/{filed.pk}/certificates/{ravi.pk}"), "was sent", code=409)
    ok(boss.post(at, {"undo": ravi.pk}, format="json"))
    assert states(api, filed)["Ravi Contractor"] == "SIGNED"
    ok(api.delete(f"{URL}/returns/{filed.pk}/certificates/{ravi.pk}"))
    assert states(api, filed)["Ravi Contractor"] == "NEEDED" and TdsFile.objects.filter(kind="CERTIFICATE").count() == 3


# ---------------------------------------------------------------- what stays, who may, how fast

def test_a_correction_does_not_lose_the_certificates(api, boss, filed):  # noqa: F811
    bring(api, filed, *three(), save=1)
    new = start(api, filed)
    row = new.deductions.get(deductee__pan=RAVI)
    ok(api.patch(f"{URL}/payees/{row.deductee_id}", {"pan": "ABCPR9999K"}, format="json"))
    assert "filed and accepted" not in page(api, new)["why"]
    got = page(api, new)
    assert [x["state"] for x in got["lines"]] == ["SIGNED"] * 3 and any("PAN of this payee was changed" in n["text"] for n in got["lines"][2]["notes"])
    # one that is still made out to the PAN that was filed is not taken for the payee, and it is said why; one with the new PAN is
    seen = bring(api, filed, ("old.pdf", sign(paper(RAVI))), ("new.pdf", sign(paper("ABCPR9999K"))))["files"]
    assert (seen[0]["action"], "Ravi Contractor was filed with this PAN and has another one now" in seen[0]["why"]) == ("nobody", True) and seen[1]["payee_name"] == "Ravi Contractor" and RAVI not in str(seen)


def test_no_pan_in_the_log_and_in_no_list(api, boss, filed, post):  # noqa: F811
    bring(api, filed, *three(), save=1)
    send(boss, filed, the_list(boss, filed)["lines"][2])
    logged = [f"{a.model} {a.action} {a.note} {a.old_value} {a.new_value}" for a in AuditLog.objects.filter(model__iregex="certificate|sending|tdsfile|tdsreturn")]
    assert any("Sent by e-mail to Ravi Contractor" in x for x in logged) and any("3 certificates taken in" in x for x in logged)
    seen = str(page(api, filed)) + str(ok(api.get(f"{URL}/certificates"))) + str(the_list(boss, filed)) + " ".join(logged)
    for pan in (RAVI, ASHA, BUILD):
        assert pan not in seen
    assert "BLRD12345E" not in str(ok(api.get(f"{URL}/certificates")))


def test_who_may_do_what(api, boss, filed, post):  # noqa: F811
    bring(api, filed, *three(), save=1)
    at = f"{URL}/returns/{filed.pk}/certificates"
    for what, body in (("list", {"ids": []}), ("send", {"payee": 1, "mark": "x"}), ("given", {"ids": [1], "how": "x", "on": "2026-07-20"})):
        with transaction.atomic():
            assert api.post(f"{at}/{what}", body, format="json").status_code == 403, what
    refused(send(boss, filed, {"id": "abc", "mark": "x"}), "Choose the payee")


def test_another_firm_finds_no_certificates(api, filed, db):  # noqa: F811
    from apps.core.models import Firm, User
    bring(api, filed, *three(), save=1)
    them = client_of(User.objects.create_user("stranger", password="x", firm=Firm.objects.create(name="Another firm"), role="partner"))
    at, one = f"{URL}/returns/{filed.pk}/certificates", of("Ravi Contractor").deductee_id
    assert them.get(at).status_code == 404 and them.post(at, {}, format="multipart").status_code == 404 and them.get(f"{at}/to-sign").status_code == 404 and them.get(f"{at}/{one}").status_code == 404
    for what in ("list", "send", "given"):
        with transaction.atomic():
            assert them.post(f"{at}/{what}", {"payee": one, "ids": [one]}, format="json").status_code == 404
    assert ok(them.get(f"{URL}/certificates"))["rows"] == []
    assert them.get(f"{URL}/files/{of('Ravi Contractor').file_id}").status_code == 404


def test_the_firm_sees_every_return_that_leads_to_certificates(api, boss, filed, post):  # noqa: F811
    ok(api.post(f"{URL}/returns/{filed.pk}/requests", {"source": asked.CERT, "reference": "5551"}, format="json"), 201)
    got = ok(api.get(f"{URL}/certificates"))
    row, = got["rows"]
    assert (row["id"], row["form"], row["needed"], row["requested"], row["needed_now"], row["downloaded"], row["overdue"], row["due"]) == (filed.pk, "131", 3, 3, 0, 0, 0, "2026-08-15")
    bring(api, filed, *three(False)[:1], *three()[1:2], save=1)
    send(boss, filed, the_list(boss, filed)["lines"][0])
    day_is(2026, 8, 20)
    row, = ok(api.get(f"{URL}/certificates?show=late"))["rows"]
    assert (row["needed"], row["needed_now"], row["downloaded"], row["signed"], row["sent"], row["overdue"]) == (3, 1, 1, 0, 1, 2)
    assert ok(api.get(f"{URL}/certificates?purpose=SALARY"))["rows"] == [] and ok(api.get(f"{URL}/certificates?search=demo controller"))["total"] == 1
    r = api.get(f"{URL}/certificates?as=xlsx")
    assert r.status_code == 200 and "xlsx" in r["Content-Disposition"]
    assert api.get(f"{URL}/certificates?as=pdf")["Content-Type"] == "application/pdf"


def test_the_last_days_come_from_the_rules(api, filed):  # noqa: F811
    from apps.tds.certs import service
    assert TdsDueDate.objects.filter(what=TdsDueDate.CERTIFICATE).exists()
    assert {(r["form"], r["due"]) for r in ok(api.get(f"{URL}/certificates"))["rows"]} == {("131", str(service.due(filed)))}


def test_many_payees_take_few_questions_to_the_database(api, office, preparer, reviewer, django_assert_max_num_queries):  # noqa: F811
    ret = ret_of(office)
    c = _paid(office, "30-04-2026", 0, {"1023": 80000})
    for n in range(40):
        pay(ret, payee(office.client, f"Payee {n:02d}", f"ABCP{chr(65 + n % 26)}{1000 + n}K"), "1023", "200000", "10-04-2026", c)
    day_is(2026, 7, 20)
    as_filed(ret, preparer, reviewer, on="2026-07-20")
    files = [(f"{n}.pdf", sign(paper(f"ABCP{chr(65 + n % 26)}{1000 + n}K", number=f"NUM{n:04d}"))) for n in range(40)]
    assert bring(api, ret, ("all.zip", zipped(dict(files))), save=1)["count"]["new"] == 40
    with django_assert_max_num_queries(30):
        assert len(page(api, ret)["lines"]) == 40
    with django_assert_max_num_queries(20):
        assert ok(api.get(f"{URL}/certificates"))["rows"][0]["signed"] == 40


def test_the_reader_wants_the_pan_in_its_place():
    assert read.payee(f"AAACD1234E BLRD12345E {RAVI}") == (RAVI, "")
    assert read.payee(f"PAN of the Employee: {RAVI}") == (RAVI, "")
    assert read.payee(f"PAN of the Deductor: AAACD1234E\nReceived from {RAVI}")[0] == ""
    assert read.payee(f"PAN of the Employee:\nAAACD1234E")[0] == ""
    assert "names 2 payees" in read.payee(f"AAACD1234E BLRD12345E {RAVI}\nAAACD1234E BLRD12345E {ASHA}")[1]
