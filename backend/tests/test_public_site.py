"""The app on a public address (Dockerfile, render.yaml): uploads in the database, the first login, guessing, the built page."""
import base64
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient

from apps.core.models import Firm, StoredFile, User

BACKEND = Path(__file__).resolve().parents[1]
SPECIMEN = BACKEND / "apps" / "imports" / "tests_fixtures" / "form16_specimen.pdf"


@pytest.fixture
def api(preparer):
    c = APIClient()
    c.force_authenticate(preparer)
    return c


@pytest.fixture
def no_disk(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.STORAGES = {**settings.STORAGES, "default": {"BACKEND": "apps.core.storage.DatabaseStorage"}}
    yield tmp_path
    assert not list(tmp_path.rglob("*")), "something was written to the disk"


def whole(response) -> bytes:
    return b"".join(response.streaming_content)


def test_uploads_are_kept_in_the_database(no_disk, api, client_meera):
    sent = []
    for body in (b"%PDF-1.4 one", b"%PDF-1.4 two"):
        r = api.post("/api/documents", {"client": client_meera.id, "ay": "2026-27", "document_type": "OTHER",
                                        "file": SimpleUploadedFile("proof.pdf", body, "application/pdf")}, format="multipart")
        assert r.status_code == 201, r.data
        sent.append((r.data["id"], body))
    for pk, body in sent:  # the same name twice: two files
        assert whole(api.get(f"/api/documents/{pk}/file")) == body
    assert StoredFile.objects.count() == 2


def test_the_pages_of_a_form_16_are_kept_too(no_disk, api, client_meera):
    r = api.post("/api/imports", {"files": SimpleUploadedFile("form16.pdf", SPECIMEN.read_bytes(), "application/pdf")}, format="multipart")
    assert r.status_code == 201, r.data
    imp = (r.data if isinstance(r.data, list) else r.data.get("imports", [r.data]))[0]
    picture = api.get(imp["page_images"][0]["url"])
    assert whole(picture).startswith(b"\x89PNG") and picture["Content-Type"] == "image/png"
    assert whole(api.get(f"/api/imports/{imp['id']}/file")) == SPECIMEN.read_bytes()


def test_a_stored_file_can_be_replaced_and_removed(no_disk, db):
    name = default_storage.save("a/b.txt", ContentFile(b"one"))
    assert (default_storage.size(name), default_storage.exists(name)) == (3, True)
    default_storage.delete(name)
    assert not default_storage.exists(name)
    with pytest.raises(FileNotFoundError):
        default_storage.open(name)


def test_a_return_opened_twice_at_one_moment(api, client_meera):
    """The second opening waits for the first before it looks for findings; without that both write them, and one ends with an error."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    made = api.post("/api/computations", {"client": client_meera.id, "ay": "2026-27"}, format="json")
    assert made.status_code == 201, made.data
    with CaptureQueriesContext(connection) as seen:
        assert api.get(f"/api/computations/{made.data['computation']['id']}").status_code == 200
    asked = [q["sql"] for q in seen.captured_queries]
    lock = next(i for i, q in enumerate(asked) if "FOR NO KEY UPDATE" in q and "computation_computation" in q)
    shared = [i for i, q in enumerate(asked) if "documents_validationresult" in q or "practice_returnphase" in q or q.startswith("INSERT")]
    assert shared and lock < min(shared), asked[:lock + 1]


def test_first_login(db, monkeypatch):
    monkeypatch.setenv("CAMITRA_ADMIN_PASSWORD", "short")
    with pytest.raises(CommandError):
        call_command("first_login")
    assert not User.objects.exists() and not Firm.objects.exists()
    monkeypatch.setenv("CAMITRA_ADMIN_PASSWORD", "long-enough-to-start")
    call_command("first_login")
    u = User.objects.get()
    assert (u.username, u.role, u.is_superuser, u.firm.name) == ("admin", "partner", True, "My firm") and u.check_password("long-enough-to-start")
    monkeypatch.setenv("CAMITRA_ADMIN_PASSWORD", "another-password-now")
    call_command("first_login")
    assert User.objects.get().check_password("long-enough-to-start")


def test_a_password_cannot_be_found_by_trying(settings, preparer, reviewer):
    settings.AUTHENTICATION_BACKENDS = ["apps.core.auth.GuessLimit", *settings.AUTHENTICATION_BACKENDS]
    cache.clear()
    enter = lambda name, pw: APIClient().post("/api/auth/login", {"username": name, "password": pw}, format="json")
    try:
        assert all(enter("prep", "wrong").data["detail"] == "Wrong username or password." for _ in range(10))
        shut = enter("Prep", "x-test-pass")  # the right password no longer helps, nor does another spelling
        assert shut.status_code == 400 and "Wait 15 minutes" in shut.data["detail"]
        assert enter("prep", "x-test-pass").status_code == 400
        assert not APIClient().login(username="prep", password="x-test-pass")  # the way /admin/ signs in
        assert enter("rev", "x-test-pass").status_code == 200
    finally:
        cache.clear()


def test_a_key_made_by_the_hosting_company(settings, client_meera, preparer):
    """Render writes 32 random bytes in ordinary base64, with + and /; the lock wants the other alphabet."""
    from apps.portal import vault
    settings.CAMITRA_CREDENTIAL_KEY = base64.b64encode(b"\xfb\xff\xbf" + bytes(range(29))).decode()
    assert "+" in settings.CAMITRA_CREDENTIAL_KEY and "/" in settings.CAMITRA_CREDENTIAL_KEY
    vault.save(client_meera, "ABCPM4821K", "Portal#Pass-1")
    assert vault.open_for(client_meera, preparer, "test")[1] == "Portal#Pass-1"


@pytest.mark.parametrize("given, said", [
    ({}, ("DATABASE_URL and DJANGO_SECRET_KEY not set", "render.com/deploy")),
    ({"DJANGO_SECRET_KEY": "x"}, ("DATABASE_URL not set", "Environment page")),
    ({"DJANGO_SECRET_KEY": "x", "DATABASE_URL": "my-secret-word"}, ("begins with postgresql://", "Environment page")),
])
def test_a_service_without_settings_says_what_is_missing(given, said):
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "DJANGO_SECRET_KEY")} | given
    r = subprocess.run([sys.executable, "-X", "utf8", "start.py"], cwd=BACKEND, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 1 and all(s in r.stdout for s in said) and "my-secret-word" not in r.stdout + r.stderr, r.stdout + r.stderr[-800:]


@pytest.mark.parametrize("pasted, used", [
    ("postgresql://u:p@dpg-1-a/camitra", "postgresql://u:p@dpg-1-a/camitra"),
    ("psql 'postgresql://u:p-pooler.x@ep-cool-1a-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require'",
     "postgresql://u:p-pooler.x@ep-cool-1a.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"),
    (' DATABASE_URL="postgres://u:p@ep-cool-1a.ap-southeast-1.aws.neon.tech:5432/neondb"\n', "postgres://u:p@ep-cool-1a.ap-southeast-1.aws.neon.tech:5432/neondb"),
    ("postgresql://u:p@db-pooler.example/shop", "postgresql://u:p@db-pooler.example/shop"),
    ("neondb", ""), ("", ""),
])
def test_the_address_of_the_database_as_it_is_pasted(pasted, used):
    from config.dburl import database_url
    assert database_url(pasted) == used


ASK = """
import django; django.setup()
from django.conf import settings
from django.test import Client
d = settings.DATABASES["default"]
assert (d["NAME"], d["USER"], d["PASSWORD"], d["HOST"], d["PORT"]) == ("shop", "u", "p@ss/word", "db.example", "5432"), "database"
c = Client(headers={"host": "try.onrender.com", "x-forwarded-proto": "https"})
for address in ("/", "/gst/5", "/computations/3/info"):
    r = c.get(address)
    assert r.status_code == 200 and b"the built page" in b"".join(r.streaming_content) and r["Cache-Control"] == "no-cache", address
r = c.get("/assets/index-abc.js")
assert r.status_code == 200 and "immutable" in r["Cache-Control"], dict(r.headers)
assert "Strict-Transport-Security" in r
assert [c.get(a).status_code for a in ("/healthz", "/assets/gone.js", "/api/nothing", "/admin")] == [200, 404, 404, 301]
assert Client(headers={"host": "elsewhere.example"}).get("/").status_code == 400
"""


def test_the_page_and_the_api_on_one_address(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("the built page")
    (tmp_path / "assets" / "index-abc.js").write_text("1")
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings", "DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "x" * 50, "CAMITRA_PUBLIC": "1", "CAMITRA_PAGE": str(tmp_path),
           "RENDER_EXTERNAL_HOSTNAME": "try.onrender.com", "DATABASE_URL": "postgresql://u:p%40ss%2Fword@db.example/shop"}
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", ASK], cwd=BACKEND, env=env, capture_output=True, text=True, encoding="utf-8", timeout=90)
    assert r.returncode == 0, r.stderr[-1500:]
