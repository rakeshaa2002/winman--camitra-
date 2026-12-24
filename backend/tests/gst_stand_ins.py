"""Stand-ins for the GST portal: one behind the adapter interface, one that speaks the provider's protocol over HTTP."""
import base64
import datetime as dt
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from apps.gst.adapters import Adapter, Answer, Challenge, PortalError, Profile, SignedIn, SignInOver
from apps.gst.adapters.gsp import lock, seal_of, unlock
from apps.gst.models import EINVOICE_PORTAL, GST_PORTAL, GSP_PORTAL, QUEUED

CODE = "482913"
TOKEN = "token-of-the-session-7731"


class Portal(Adapter):
    """Answers what a test put in the script, call by call. Remembers what it was asked."""
    portals = (GST_PORTAL, EINVOICE_PORTAL)
    script: dict = {}
    calls: list = []

    @classmethod
    def plays(cls, **script):
        cls.script, cls.calls = {k: list(v) if isinstance(v, (list, tuple)) else [v] for k, v in script.items()}, []

    def _next(self, step, *what):
        Portal.calls.append((step, *what))
        answers = Portal.script.get(step) or [Answer(QUEUED, "REF")]
        got = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(got, Exception):
            raise got
        return got

    def credential(self, portal):
        return GSP_PORTAL if portal == GST_PORTAL else portal

    def sign_in(self, login):
        Portal.calls.append(("sign_in", login.password))
        return Challenge("Type the code sent by SMS, the Sandes app or NIC-GST-Shield.", {"app_key": "k"})

    def answer(self, login, kept, code):
        Portal.calls.append(("answer", login.password))
        assert kept == {"app_key": "k"}
        return SignedIn({"auth_token": TOKEN}) if code == CODE else Challenge("Wrong or too old. A new code was sent.", {"app_key": "k"})

    def upload(self, login, kept, job, rows):
        return self._next("upload", rows)

    def ask(self, login, kept, job):
        return self._next("ask", job.dataset)

    def look(self, login, kept, job, reference, direction):
        return self._next("look", reference)

    def ask_error_report(self, login, kept, job, reference):
        return self._next("ask_error_report", reference)

    def error_report(self, login, kept, job, reference):
        return self._next("error_report", reference)

    def profile(self, login, kept):
        return self._next("profile")


class Unattended(Portal):
    """A way that signs in by itself."""
    needs_person = False

    def sign_in(self, login):
        return SignedIn({"auth_token": TOKEN})


class Provider:
    """A GST Suvidha Provider on this computer. Checks what it gets as the network would, and locks what it sends."""
    def __init__(self, folder):
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.key_file = folder / "network.pem"
        self.key_file.write_bytes(self.private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        self.session_key, self.app_key, self.seen, self.saved, self.status = bytes(range(32)), None, [], None, {"status_cd": "IP"}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, body, code=200):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _take(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if n else {}
                outer.seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                return body

            def _locked(self, data):
                one_time = bytes(range(32, 64))
                inner = base64.b64encode(json.dumps(data).encode())
                self._reply({"status_cd": "1", "data": lock(one_time, inner), "rek": lock(outer.session_key, one_time), "hmac": seal_of(one_time, inner)})

            def do_POST(self):
                body = self._take()
                key = outer.private.decrypt(base64.b64decode(body["app_key"]), padding.PKCS1v15())
                if body["action"] == "OTPREQUEST":
                    outer.app_key = key
                    return self._reply({"status_cd": "1"})
                if key != outer.app_key or unlock(key, body["otp"]).decode() != CODE:
                    return self._reply({"status_cd": "0", "error": {"error_cd": "AUTH4037", "message": "Invalid OTP"}})
                self._reply({"status_cd": "1", "auth_token": TOKEN, "expiry": 360, "sek": lock(key, outer.session_key)})

            def do_PUT(self):
                body = self._take()
                inner = unlock(outer.session_key, body["data"])
                if self.headers["auth-token"] != TOKEN or seal_of(outer.session_key, inner) != body["hmac"]:
                    return self._reply({"status_cd": "0", "error": {"error_cd": "AUTH4033", "message": "Invalid session"}}, 401)
                outer.saved = json.loads(base64.b64decode(inner))
                self._locked({"reference_id": "LAPN24235325555"})

            def do_GET(self):
                self._take()
                action = re.search(r"action=(\w+)", self.path)[1]
                if action == "RETSTATUS":
                    return self._locked(outer.status)
                section = {"HSNSUM": "hsn", "DOCISS": "doc_issue", "TXP": "txpd"}.get(action, action.lower())
                refused = {i["inum"] for of in outer.status.get("error_report", {}).get(section, []) for i in of["inv"]}
                there = [{**of, "inv": [i for i in of["inv"] if i["inum"] not in refused]} for of in (outer.saved or {}).get(section, [])] if section == "b2b" else None
                if not there:
                    return self._reply({"status_cd": "0", "error": {"error_cd": "RET13510", "message": "No document found"}})
                self._locked({section: there})

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/gus/taxpayerapi"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


__all__ = ["CODE", "TOKEN", "Portal", "Unattended", "Provider", "PortalError", "Profile", "SignInOver", "dt"]
