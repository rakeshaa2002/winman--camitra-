"""
A GST Suvidha Provider: the supported way to the GST network.

The taxpayer allows it on the portal, gets a one-time password, and that opens a session of some hours without a captcha.
Settings: CAMITRA_GSP_URL (up to and with "taxpayerapi"), CAMITRA_GSP_CLIENT_ID, CAMITRA_GSP_CLIENT_SECRET, and
CAMITRA_GSP_PUBLIC_KEY (file with the public key of the GST network).

NOT TRIED WITH A REAL PROVIDER. Signing in, the headers and the saving address follow a provider's public pages
(docs.gsp.vayana.com). How bodies are locked (AES-256-ECB with the session key, HMAC-SHA256), the status call and its codes
follow the usual pattern of the GST network, which those pages do not show. A provider that differs, or signs its calls,
gets a subclass of its own, named in CAMITRA_GSP_ADAPTER; own_headers() is there for that.
"""
from __future__ import annotations

import base64
import datetime as dt
import hmac
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, padding, serialization
from cryptography.hazmat.primitives import hmac as key_hmac
from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from django.conf import settings
from django.utils import timezone

from ..models import GSP, GSP_PORTAL, GST_PORTAL, IN_PROGRESS, PROCESSED, QUEUED, REREAD, ROWS, UPLOAD, WITH_ERROR
from . import Adapter, Answer, Challenge, Job, NotSure, PortalError, Profile, SignedIn, SignInOver, gstn_json

KEY_BYTES = 32
SIGN_IN_ADDRESS = "v1.0/authenticate"
STATUS_ADDRESS = "v1.0/returns"
RETURN_ADDRESS = "v2.2/returns"
SAVED_AT = {"GSTR1": "gstr1", "IFF": "gstr1", "GSTR1A": "gstr1a"}
ASKED_AT = {("GSTR1", "MAIN"): ("gstr1", "RETSUM"), ("GSTR3B", "MAIN"): ("gstr3b", "RETSUM"), ("GSTR2B", "MAIN"): ("gstr2b", "GET2B"), ("GSTR2B", "ROWS"): ("gstr2b", "GET2B")}
# every row of a return is asked for table by table (action), and comes under the name the portal's own file has for it
SECTIONS = {"B2B": "b2b", "B2CL": "b2cl", "B2CS": "b2cs", "CDNR": "cdnr", "CDNUR": "cdnur", "EXP": "exp", "AT": "at", "TXP": "txpd", "NIL": "nil", "HSNSUM": "hsn", "DOCISS": "doc_issue"}
IFF_SECTIONS = ("B2B", "CDNR")
NOTHING_THERE = ("RET13509", "RET13510", "RET11416")  # no document for what was asked
STATES = {"REC": QUEUED, "IP": IN_PROGRESS, "P": PROCESSED, "PE": WITH_ERROR, "ER": WITH_ERROR}
SESSION_OVER = ("AUTH4033", "RET11402")  # token not valid any more, user not authorised
SAFE_HOURS = dt.timedelta(hours=5, minutes=45)  # sessions last six hours; the provider says to stop a little before


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def lock(key: bytes, raw: bytes) -> str:
    pad = padding.PKCS7(algorithms.AES.block_size).padder()
    c = Cipher(algorithms.AES(key), modes.ECB()).encryptor()  # the network's own choice of mode
    return _b64(c.update(pad.update(raw) + pad.finalize()) + c.finalize())


def unlock(key: bytes, text: str) -> bytes:
    c = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    pad = padding.PKCS7(algorithms.AES.block_size).unpadder()
    return pad.update(c.update(base64.b64decode(text)) + c.finalize()) + pad.finalize()


def seal_of(key: bytes, raw: bytes) -> str:
    h = key_hmac.HMAC(key, hashes.SHA256())
    h.update(raw)
    return _b64(h.finalize())


class Gsp(Adapter):
    code = GSP
    portals = (GST_PORTAL,)
    reads = ("GSTR1", "IFF")

    def why_not(self) -> str:
        missing = [n for n in ("CAMITRA_GSP_URL", "CAMITRA_GSP_CLIENT_ID", "CAMITRA_GSP_CLIENT_SECRET", "CAMITRA_GSP_PUBLIC_KEY") if not getattr(settings, n)]
        return f"This installation has no contract with a GST Suvidha Provider yet ({', '.join(missing)} in backend/.env). Upload and download the files on the portal yourself until then." if missing else ""

    def credential(self, portal: str) -> str:
        return GSP_PORTAL

    def own_headers(self) -> dict:
        """What this provider wants on every call besides the usual."""
        return {}

    # ------------------------------------------------------------ calls
    def _call(self, method: str, address: str, login, headers: dict | None = None, body: dict | None = None, query: dict | None = None, sending=False) -> dict:
        url = f"{settings.CAMITRA_GSP_URL.rstrip('/')}/{address}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        if not url.startswith("https://") and not settings.CAMITRA_GSP_TEST:
            raise PortalError("The address of the GST Suvidha Provider must begin with https://.")
        request = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None, headers={
            "Content-Type": "application/json", "Accept": "application/json", "clientid": settings.CAMITRA_GSP_CLIENT_ID, "client-secret": settings.CAMITRA_GSP_CLIENT_SECRET,
            "state-cd": login.state_code, "ip-usr": _own_address(), "txn": uuid.uuid4().hex, **self.own_headers(), **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=60) as r:
                raw = r.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
        except (OSError, TimeoutError):
            raise (NotSure("The connection broke while sending. The portal may have it all the same: look there before sending again.") if sending
                   else PortalError("The GST Suvidha Provider cannot be reached.")) from None
        try:
            got = json.loads(raw)
        except ValueError:
            raise PortalError("The GST Suvidha Provider sent something that cannot be read.") from None
        error = got.get("error") or {}
        if str(got.get("status_cd")) == "0" or error:
            code, message = str(error.get("error_cd") or got.get("error_cd") or ""), str(error.get("message") or got.get("message") or "The portal refused the call.")
            raise (SignInOver if code in SESSION_OVER else PortalError)(f"{message} ({code})" if code else message)
        return got

    def _work_call(self, method, address, login, kept, job: Job, data=None, action="", query=None, sending=False) -> dict:
        key = base64.b64decode(kept["session_key"])
        body = None
        if data is not None:
            inner = _b64(json.dumps(data).encode()).encode()
            body = {"action": action, "data": lock(key, inner), "hmac": seal_of(key, inner)}
        headers = {"auth-token": kept["auth_token"], "username": login.username, "gstin": job.gstin, "ret_period": job.portal_code}
        got = self._call(method, address, login, headers, body, query, sending)
        if "data" not in got:
            return got
        one_time = unlock(key, got["rek"]) if got.get("rek") else key
        inner = unlock(one_time, got["data"])
        if got.get("hmac") and not hmac.compare_digest(seal_of(one_time, inner), got["hmac"]):
            raise PortalError("The answer of the portal was changed on the way. Nothing was taken from it.")
        return {**json.loads(base64.b64decode(inner)), "answer": str(got.get("status_cd", ""))}

    # ------------------------------------------------------------ signing in
    def _locked_key(self, key: bytes) -> str:
        pem = Path(settings.CAMITRA_GSP_PUBLIC_KEY).read_bytes()
        public = x509.load_pem_x509_certificate(pem).public_key() if b"CERTIFICATE" in pem else serialization.load_pem_public_key(pem)
        return _b64(public.encrypt(key, rsa_padding.PKCS1v15()))

    def _ask_code(self, login, said: str) -> Challenge:
        key = os.urandom(KEY_BYTES)
        self._call("POST", SIGN_IN_ADDRESS, login, body={"action": "OTPREQUEST", "username": login.username, "app_key": self._locked_key(key)})
        return Challenge(said, {"app_key": _b64(key)}, expires_at=timezone.now() + dt.timedelta(minutes=10))

    def sign_in(self, login) -> Challenge:
        return self._ask_code(login, "The GST network has sent a one-time password to the taxpayer's registered mobile and e-mail. Ask for it and type it here.")

    def answer(self, login, kept: dict, code: str) -> SignedIn | Challenge:
        key = base64.b64decode(kept["app_key"])
        try:
            got = self._call("POST", SIGN_IN_ADDRESS, login, body={"action": "AUTHTOKEN", "username": login.username, "app_key": self._locked_key(key), "otp": lock(key, code.strip().encode())})
        except SignInOver:
            return self._ask_code(login, "That one-time password was not taken. A new one has been sent: type it here.")
        except PortalError as exc:
            if "otp" not in str(exc).lower():
                raise
            return self._ask_code(login, "That one-time password was wrong or too old. A new one has been sent: type it here.")
        return SignedIn({"auth_token": got["auth_token"], "session_key": _b64(unlock(key, got["sek"]))}, timezone.now() + SAFE_HOURS)

    # ------------------------------------------------------------ work
    def upload(self, login, kept, job: Job, rows) -> Answer:
        if job.form not in SAVED_AT:
            raise PortalError(f"Sending this form through the provider is not built yet ({job.form}).")
        got = self._work_call("PUT", f"{RETURN_ADDRESS}/{SAVED_AT[job.form]}", login, kept, job, gstn_json.build(job, rows), "RETSAVE", sending=True)
        return Answer(QUEUED, str(got.get("reference_id") or got.get("ref_id") or ""))

    def ask(self, login, kept, job: Job) -> Answer:
        if job.dataset in (ROWS, REREAD) and job.form in self.reads:
            return self._every_row(login, kept, job)
        if (job.form, job.dataset) not in ASKED_AT:
            raise PortalError(f"Fetching this through the provider is not built yet ({job.form}, {job.dataset}).")
        where, action = ASKED_AT[job.form, job.dataset]
        got = self._work_call("GET", f"{RETURN_ADDRESS}/{where}", login, kept, job, query={"action": action, "gstin": job.gstin, "ret_period": job.portal_code})
        if got.get("token"):
            return Answer(QUEUED, str(got["token"]))
        return Answer(PROCESSED, document={k: v for k, v in got.items() if k != "answer"})

    def _every_row(self, login, kept, job: Job) -> Answer:
        found = {"gstin": job.gstin, "fp": job.portal_code}
        for action, section in SECTIONS.items():
            if job.form == "IFF" and action not in IFF_SECTIONS:
                continue
            try:
                got = self._work_call("GET", f"{RETURN_ADDRESS}/{SAVED_AT[job.form]}", login, kept, job, query={"action": action, "gstin": job.gstin, "ret_period": job.portal_code})
            except SignInOver:
                raise
            except PortalError as exc:
                if any(code in str(exc) for code in NOTHING_THERE):
                    continue
                raise
            if got.get("token"):
                raise PortalError("The portal has this return ready in parts. Collecting them through the provider is not built yet: download it on the portal and take the file in.")
            if section not in got:  # not the same as an empty table: that has a code of its own
                raise PortalError(f"The portal's answer for the table {action} was not understood.")
            found[section] = got[section]
        return Answer(PROCESSED, document=found)

    def look(self, login, kept, job: Job, reference, direction) -> Answer:
        if direction != UPLOAD:
            raise PortalError("The portal has this file ready in parts. Collecting them through the provider is not built yet: download it on the portal.")
        got = self._work_call("GET", STATUS_ADDRESS, login, kept, job, query={"action": "RETSTATUS", "gstin": job.gstin, "ret_period": job.portal_code, "ref_id": reference})
        said = str(got.get("status_cd") or "")
        if said not in STATES:
            raise PortalError(f"The portal answered '{said}', which this software does not know.")
        report = got.get("error_report") or {}
        return Answer(STATES[said], reference, report or None, gstn_json.failures(report), nothing_taken=said == "ER")

    def ask_error_report(self, login, kept, job: Job, reference) -> Answer:
        """The report comes with the status, so there is nothing to ask for: look again."""
        return self.look(login, kept, job, reference, UPLOAD)

    error_report = ask_error_report

    def profile(self, login, kept) -> Profile:
        raise PortalError("This provider has no address entered for the taxpayer's profile, so type, scheme and turnover cannot be read through it yet.")


def _own_address() -> str:
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"
