"""Views validate input, call a service, return the result. No arithmetic here."""
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog, Client
from apps.core.reading import ids_of
from apps.core.serializers import AuditLogSerializer
from apps.core.views import MOST, require_firm

from . import fixes, services
from .models import Computation, ComputationRow
from .tree import computation_header


OF_A_RETURN = ("computation.ComputationRow", "computation.ScheduleData", "documents.ValidationResult", "filing.ItrInfo", "filing.Filing", "filing.EReturn", "filing.Challan",
               "filing.FilingStatus", "filing.Intimation", "filing.PostFiling", "filing.Alert", "sheet.ItemRow", "sheet.ItemSheet", "sheet.DocumentAnswer")  # what the change log of a return is made of


def get_computation(request, pk, employee: str = "") -> Computation:
    """employee: the right in TDS work that lets a person do this with the salary of an employee. Without one the address is for
    returns only: an employee's salary goes into a TDS return and is never reviewed or filed by itself."""
    comp = get_object_or_404(Computation.objects.select_related("client", "prepared_by", "approved_by", "superseded_by"), pk=pk,
                             firm=require_firm(request))
    if comp.client.employee_of_id:
        from apps.tds import rights
        if not employee:
            raise BusinessRuleError("This is the salary of an employee in a TDS return. Open it there.", code="employee", status_code=404)
        rights.need(request, employee)
    return comp


class ComputationList(APIView):
    def get(self, request):
        firm = require_firm(request)
        qs = Computation.objects.filter(firm=firm, client__employee_of=None).select_related("client", "prepared_by", "approved_by", "superseded_by")
        if request.query_params.get("client"):
            qs = qs.filter(client_id=request.query_params["client"])
        return Response([computation_header(c) for c in qs[:MOST]])

    def post(self, request):
        firm = require_firm(request)
        client = get_object_or_404(Client, pk=request.data.get("client"), firm=firm)
        comp = services.create_computation(firm, client, request.data.get("ay") or "2026-27",
                                           request.data.get("filing_regime"), request.user)
        return Response(services.recalculate(comp), status=status.HTTP_201_CREATED)


class ComputationDetail(APIView):
    def get(self, request, pk):
        return Response(services.recalculate(get_computation(request, pk, "VIEW")))

    def patch(self, request, pk):
        comp = get_computation(request, pk)
        if comp.status == "filed" and set(request.data) == {"ack_no"}:  # the one thing that arrives after filing
            services.record_acknowledgement(comp, request.data["ack_no"])
            return Response(services.recalculate(comp))
        services._assert_editable(comp)
        if "filing_regime" in request.data:
            services.set_regime(comp, request.data["filing_regime"])
        if "expected_filing_date" in request.data:
            services.set_expected_filing_date(comp, services.parse_date(request.data["expected_filing_date"], "Expected filing date"))
        services.set_filing_details(comp, request.data)
        comp.save()
        return Response(services.recalculate(comp))


@api_view(["POST"])
def set_values(request, pk):
    comp = get_computation(request, pk, "PREPARE")
    changes = request.data.get("changes")
    if not isinstance(changes, list) or not changes:
        raise BusinessRuleError("Send changes: [{row_id or node_key, value}].")
    services.apply_changes(comp, changes)
    return Response(services.recalculate(comp))


@api_view(["POST"])
def insert_row(request, pk):
    comp = get_computation(request, pk, "PREPARE")
    row = services.insert_row(comp, request.data.get("node_key", ""), request.data.get("block_row_id"),
                              request.data.get("description", ""))
    return Response({**services.recalculate(comp), "inserted_row_id": row.id})


@api_view(["POST"])
def add_block(request, pk):
    comp = get_computation(request, pk, "PREPARE")
    row = services.add_block(comp, request.data.get("node_key", ""))
    return Response({**services.recalculate(comp), "inserted_row_id": row.id})


@api_view(["DELETE"])
def delete_row(request, pk, row_id):
    comp = get_computation(request, pk, "PREPARE")
    services.delete_row(comp, row_id)
    return Response(services.recalculate(comp))


@api_view(["POST"])
def fix(request, pk):
    """A button beside an error: {"fix": name, "args": {...}} as the check made it."""
    comp = get_computation(request, pk, "PREPARE")
    fixes.apply(comp, request.data.get("fix", ""), request.data.get("args") or {})
    return Response(services.recalculate(comp))


@api_view(["POST"])
def add_salary_name(request, pk):
    """"Add to list" in the salary form: the name is offered in every return of the firm from now on."""
    from apps.salary import names
    comp = get_computation(request, pk, "PREPARE")
    services._assert_editable(comp)
    own = names.add(comp.firm, request.data.get("name"), request.data.get("group"))
    return Response({"slot": names.SLOT[own.group], "option": names.option(own)}, status=201)


@api_view(["POST"])
def review_row(request, pk, row_id):
    comp = get_computation(request, pk, "PREPARE")
    row = get_object_or_404(ComputationRow, pk=row_id, computation=comp)
    row.reviewed = bool(request.data.get("reviewed", True))
    row.save()
    return Response(services.recalculate(comp))


@api_view(["GET"])
def statement(request, pk, node_key):
    return Response(services.statement(get_computation(request, pk, "VIEW"), node_key))


@api_view(["GET"])
def schedule_get(request, pk):
    comp = get_computation(request, pk, "VIEW")
    q = request.query_params
    row = services.get_schedule_row(comp, q.get("row_id"), q.get("node_key"), q.get("block_row_id"))
    return Response(services.schedule_payload(comp, row))


@api_view(["PUT"])
def schedule_put(request, pk, row_id):
    comp = get_computation(request, pk, "PREPARE")
    row = services.get_schedule_row(comp, row_id=row_id)
    services.save_schedule(comp, row, request.data.get("data") or {}, request.data.get("source") or "MANUAL", checked=bool(request.data.get("checked")))
    payload = services.recalculate(comp)
    row.refresh_from_db()
    return Response({"schedule": services.schedule_payload(comp, row), "sheet": payload})


@api_view(["POST"])
def schedule_preview(request, pk, row_id):
    comp = get_computation(request, pk, "VIEW")
    row = services.get_schedule_row(comp, row_id=row_id)
    return Response({"outputs": services.preview_schedule(comp, row, request.data.get("data") or {})})


@api_view(["POST"])
def change_status(request, pk):
    """Review, approval and back to draft. Filing goes through computations/<id>/filing, which also asks how it is verified."""
    comp = get_computation(request, pk)
    if request.data.get("status") == "filed":
        raise BusinessRuleError("Record the filing with the way it is verified: computations/<id>/filing.")
    services.change_status(comp, request.data.get("status", ""), request.user, open_warnings_seen=request.data.get("open_warnings_seen") is True)
    return Response(services.recalculate(comp))


@api_view(["POST"])
def next_return(request, pk):
    """Revised, updated, rectified or discarded return of a filed one; the fresh return after a discarded one."""
    comp = services.create_next_return(get_computation(request, pk), request.data.get("filing_section", ""), request.user)
    return Response(services.recalculate(comp), status=status.HTTP_201_CREATED)


@api_view(["GET"])
def audit(request, pk):
    comp = get_computation(request, pk, "VIEW")
    where = Q(model="computation.Computation", record_id=str(comp.id))
    for name, ids in ids_of(OF_A_RETURN, computation=comp).items():
        if ids:
            where |= Q(model=name, record_id__in=ids)
    logs = AuditLog.objects.filter(where).select_related("user")
    if request.query_params.get("row_id"):
        logs = logs.filter(model="computation.ComputationRow", record_id=request.query_params["row_id"])
    return Response(AuditLogSerializer(logs.order_by("-timestamp", "-id")[:1000], many=True).data)
