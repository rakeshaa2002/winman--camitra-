"""A return on its way to the portal and back, for the tests of stage 7T. Every PAN, TAN, token and challan number is made up.

A real consolidated file and a real receipt have not been seen. The ones here are our own regular file with a control number of the department
put in, and a PDF with the words a receipt has.
"""
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.tds import reports
from apps.tds.making import writer
from apps.tds.models import TdsMake, TdsReturn
from tests.pdf_maker import make_pdf
from tests.test_tds_stage2 import ok

URL = "/api/tds"
TOKENS = ("127150200000017", "127150200000028", "127150200000039")
HASH = "1234567890"


def client_of(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def fresh(ret):
    return TdsReturn.objects.select_related("tan__client", "tan__firm", "previous").get(pk=ret.pk if hasattr(ret, "pk") else ret)


def upload(name, raw, kind="application/octet-stream"):
    return SimpleUploadedFile(name, raw if isinstance(raw, bytes) else raw.encode(), content_type=kind)


def good_file(ret, answers=("N", "")):
    """As if the checking utility had found nothing. What it really says is tested in stage 6."""
    ret = fresh(ret)
    if ret.kind != "CORRECTION":
        ret.answers = {**ret.answers, "earlier_filed": answers[0], "earlier_token": answers[1], "address_changed": "N", "p_address_changed": "N"}
        ret.save()
    made = writer.write(ret)
    make = TdsMake.objects.create(ret=ret, state=TdsMake.GOOD, fingerprint=made.fingerprint, layout_version=made.layout.version, checker=made.layout.facts["checker"], places=made.places)
    make.files.set([reports.keep_file(ret.tan, "INPUT", "return.txt", made.text.encode(), ret), reports.keep_file(ret.tan, "FVU", "return.fvu", made.text.encode(), ret)])
    return make


def let_stand(api, ret):
    """No errors, and somebody's word for each warning."""
    url = f"{URL}/returns/{ret.pk}/findings"
    got = ok(api.get(url))
    assert not [x for x in got["findings"] if x["level"] == "error"], got["findings"]
    if keys := [x["key"] for x in got["findings"] if x["level"] == "warning" and not x["accepted"]]:
        ok(api.post(url, {"keys": keys, "reason": "Seen, and right as it is"}, format="json"))


def do(api, ret, what, code=200, **more):
    return ok(api.post(f"{URL}/returns/{ret.pk}/filing", {"do": what, **more}, format="json"), code)


def receipt_pdf(token=TOKENS[0], day="20-07-2026", form="140", quarter=1, year="2026-27", tan="BLRD12345E", kind="Regular", ack="ACK2026071234"):
    return make_pdf(["Acknowledgement of a TDS statement", f"Acknowledgement Number: {ack}", f"TAN: {tan}", f"Form Number: Form {form}", f"Tax Year: {year}", f"Quarter: Q{quarter}", f"Upload Type: {kind}",
                 f"Token Number (RRR): {token}", f"Date of Filing: {day}"])


def file_it(preparer, reviewer, ret, token=TOKENS[0], day="2026-07-20"):
    """Every step a person takes, over the API."""
    good_file(ret)
    one, two = client_of(preparer), client_of(reviewer)
    let_stand(one, ret)
    do(one, ret, "ask")
    do(two, ret, "approve")
    do(two, ret, "uploaded")
    do(two, ret, "verified", how="EVC")
    d, m, y = day[8:], day[5:7], day[:4]
    r = fresh(ret)
    raw = receipt_pdf(token, f"{d}-{m}-{y}", quarter=r.quarter, year=r.fy, kind="Correction" if r.kind == "CORRECTION" else "Regular", form={"RESIDENT": "140", "SALARY": "138", "NON_RESIDENT": "144", "TCS": "143"}[r.purpose] if r.fy >= "2026" else "26Q")
    ok(two.post(f"{URL}/returns/{ret.pk}/receipt", {"file": upload("ack.pdf", raw), "save": "1", "token_no": token, "ack_no": "ACK2026071234", "filed_on": day}, format="multipart"), 201)
    return fresh(ret)


def conso(ret, change=lambda rows, names: None, hash_=HASH):
    """The consolidated file of a return: what the department has. change: what it has otherwise than we do."""
    ret = fresh(ret)
    made = writer.regular(ret)
    names = {k: [f[0] for f in v] for k, v in made.layout.records.items()}
    rows = [line.split("^") for line in made.lines]
    if "file_hash" in names["FH"]:
        rows[0][names["FH"].index("file_hash")] = hash_
    rows[1][names["BH"].index("token")] = ret.token_no
    change(rows, names)
    for n, r in enumerate(rows, 1):
        r[0] = str(n)
    return ("\r\n".join("^".join(r) for r in rows) + "\r\n").encode("ascii")


def start(api, ret, raw=None, name="BLRD12345E_1234567.tds", code=201, **more):
    r = api.post(f"{URL}/returns/{ret.pk}/correction", {"file": upload(name, conso(ret) if raw is None else raw), **more}, format="multipart")
    got = ok(r, code)
    return fresh(got["id"]) if code == 201 else got


def of_types(ret):
    """The correction file as {type: [(record, {field: value})]}, with the header lines."""
    made = writer.write(fresh(ret))
    names = {k: [f[0] for f in v] for k, v in made.layout.records.items()}
    out, kind = {}, None
    for line in made.lines:
        parts = line.split("^")
        v = {k: x for k, x in zip(names[parts[1]], parts, strict=True) if k != "blank"}
        if parts[1] == "FH":
            out["FH"] = v
            continue
        if parts[1] == "BH":
            kind = v["correction_type"]
            out[kind] = []
        out[kind].append((parts[1], v))
    return out, made
