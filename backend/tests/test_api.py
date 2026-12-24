"""HTTP smoke: login, client, computation, typing a value, firm isolation."""
import pytest
from rest_framework.test import APIClient

from apps.core.models import Firm, User


@pytest.fixture
def api(firm):
    User.objects.create_user("api-user", password="x-test-pass", firm=firm, role="preparer")
    c = APIClient()
    r = c.post("/api/auth/login", {"username": "api-user", "password": "x-test-pass"}, format="json")
    assert r.status_code == 200
    c.credentials(HTTP_AUTHORIZATION=f"Token {r.data['token']}")
    return c


def test_unauthenticated_is_refused(db):
    assert APIClient().get("/api/clients").status_code in (401, 403)


def test_client_computation_and_typing(api):
    r = api.post("/api/clients", {"name": "Anil Kumar", "pan": "AAKPK1234L", "date_of_birth": "1980-05-10",
                                  "residential_status": "resident"}, format="json")
    assert r.status_code == 201, r.data
    client_id = r.data["id"]
    r = api.post("/api/computations", {"client": client_id, "ay": "2026-27", "filing_regime": "new"}, format="json")
    assert r.status_code == 201, r.data
    comp = r.data["computation"]
    block = next(i for i in _walk(r.data["tree"]) if i.get("type") == "block")
    form16 = next(i for i in _walk(r.data["tree"]) if i["key"] == "sal_form16")  # an ITR-1 return opens on the Form 16 route
    r = api.put(f"/api/computations/{comp['id']}/schedule/{form16['row_id']}", {"data": {"salary": [{"kind": "s17_1", "amount": "8,00,000"}]}}, format="json")
    assert r.status_code == 200, r.data
    r = api.post(f"/api/computations/{comp['id']}/rows", {"node_key": "os_dividends"}, format="json")
    assert r.status_code == 200, r.data
    r = api.post(f"/api/computations/{comp['id']}/values", {"changes": [{"row_id": r.data["inserted_row_id"], "value": "1,00,000"}]},
                 format="json")
    assert r.status_code == 200, r.data
    assert r.data["totals"]["total_income"] == "825000.00" and block["row_id"]
    r = api.post(f"/api/computations/{comp['id']}/values", {"changes": [{"node_key": "gti", "value": "1"}]}, format="json")
    assert r.status_code == 400 and "cannot be typed" in str(r.data)


def test_other_firm_cannot_see(api, firm):
    other = Firm.objects.create(name="Other")
    from apps.core.models import Client
    import datetime as dt
    c = Client.objects.create(firm=other, name="X", pan="AAAPX1111X", date_of_birth=dt.date(1990, 1, 1))
    assert api.get(f"/api/clients/{c.id}").status_code == 404


def _walk(items):
    for i in items:
        yield i
        yield from _walk(i.get("children") or [])
