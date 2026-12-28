"""What a page asks of the database does not grow with what is in it, a law table is never worked with in its old form, and
wrong input is answered, not a crash."""
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.core.models import AuditLog, Client, Firm, User
from apps.core.reading import law, once, one_request, reading
from apps.gst.models import GstRateParam
from apps.gst import registrations, rules
from apps.taxrules.models import TaxYearParam
from apps.taxrules.services import rule_set

from test_gst_stage0 import DAY, api, make_reg, number_for  # noqa: F401

pytestmark = pytest.mark.django_db
AY = "2026-27"


def asked(api, url) -> int:
    with CaptureQueriesContext(connection) as seen:
        r = api.get(url)
    assert r.status_code == 200, getattr(r, "data", r)
    return len(seen)


def test_the_change_log_does_not_ask_for_every_entry(api, make_comp, preparer):
    comp = make_comp()
    url = f"/api/computations/{comp.id}/audit"
    before, many = asked(api, url), 60
    AuditLog.objects.bulk_create([AuditLog(model="computation.Computation", record_id=str(comp.id), field="itr_form", old_value="", new_value=str(i), action="update", user=preparer) for i in range(many)])
    assert asked(api, url) == before < 12
    entries = api.get(url).data
    assert len(entries) >= many and entries[0]["user"] == preparer.username


def test_the_change_log_has_the_records_of_every_kind(api, make_comp):
    comp = make_comp()
    api.get(f"/api/computations/{comp.id}")
    kinds = {e["model"] for e in api.get(f"/api/computations/{comp.id}/audit").data}
    assert {"computation.Computation", "computation.ComputationRow"} <= kinds
    row = comp.rows.first()
    only = api.get(f"/api/computations/{comp.id}/audit?row_id={row.id}").data
    assert only and {(e["model"], e["record_id"]) for e in only} == {("computation.ComputationRow", str(row.id))}


def test_the_yearly_list_does_not_ask_for_every_gstin(api, firm):
    def more(letter):
        client = Client.objects.create(firm=firm, name=f"Trader {letter}", pan=f"AAAP{letter}1234C", date_of_birth="1980-01-01")
        registrations.register(client, number_for("29", client.pan), DAY(2020, 4, 1), "REGULAR", "")
    more("A")
    url = "/api/gst/annual-pipeline?fy=2024-25"
    one = asked(api, url)
    for letter in "BCDEF":
        more(letter)
    assert asked(api, url) == one
    assert len(api.get(url).data["rows"]) == 6


def test_law_is_read_once_in_a_request_and_again_when_it_is_saved():
    before = rule_set(AY)
    with one_request():
        first = rule_set(AY)
        assert rule_set(AY) is first and first is not before
        row = TaxYearParam.objects.filter(ay=AY).first()
        row.value = (row.value or 0) + 1
        row.save()
        assert rule_set(AY) is not first
        assert rule_set(AY, row.status if row.status != "ALL" else "INDIVIDUAL")._params[row.status, row.regime, row.key].value == row.value
    assert rule_set(AY) is not rule_set(AY)  # nothing is kept outside a request


def test_a_changed_gst_figure_holds_at_once():
    row = GstRateParam.objects.filter(parameter="b2cl_threshold").order_by("-valid_from").first()
    with one_request():
        assert rules.value("b2cl_threshold", row.valid_from) == row.value
        row.value += 5
        row.save()
        assert rules.value("b2cl_threshold", row.valid_from) == row.value


def test_reading_ends_with_its_block():
    made = []
    with reading():
        with reading():
            once("x", lambda: made.append(1))
        once("x", lambda: made.append(1))
    once("x", lambda: made.append(1))
    law("x", lambda: made.append(1))
    assert len(made) == 3


@pytest.mark.parametrize("url", ["/api/computations?client=abc", "/api/documents?client=abc", "/api/imports?client=abc", "/api/pipeline?ay=abc"])
def test_an_address_with_nonsense_is_answered(api, url):
    r = api.get(url)
    assert r.status_code == 400 and r.data["detail"]


def test_every_year_at_once_is_no_nonsense(api):
    assert api.get("/api/pipeline?ay=all").status_code == 200


def test_a_body_with_nonsense_is_answered(api):
    for wrong in ("abc", {"a": 1}):
        r = api.post("/api/computations", {"client": wrong, "ay": AY}, format="json")
        assert r.status_code == 400 and "is not the number of a record" in r.data["detail"]


def test_another_firm_gets_nothing(api, make_comp):
    from rest_framework.test import APIClient
    comp = make_comp()
    other = APIClient()
    other.force_authenticate(User.objects.create(username="elsewhere", firm=Firm.objects.create(name="Another firm"), role="partner"))
    for path in ("", "/audit", "/changes", "/search?q=salary", "/ereturn", "/items"):
        assert other.get(f"/api/computations/{comp.id}{path}").status_code == 404, path
    assert other.get(f"/api/clients/{comp.client_id}").status_code == 404


def test_the_gst_screen_looks_up_the_same_return_once(api, make_reg):
    """GSTR-3B takes its sales from the returns beside it: a dozen places of the screen want them, and one look-up is enough."""
    reg = make_reg()
    for form in ("GSTR1", "GSTR3B"):
        registrations.open_return(reg, form, DAY(2025, 10, 1))
    with CaptureQueriesContext(connection) as seen:
        assert api.get(f"/api/gst/registrations/{reg.id}/screen?on=2025-10-31").status_code == 200
    for form in ("GSTR1", "GSTR1A", "IFF"):
        same = [q["sql"] for q in seen if 'FROM "gst_return"' in q["sql"] and f"\"form\" = '{form}'" in q["sql"]]
        assert len(same) - len(set(same)) == 0, (form, len(same))
