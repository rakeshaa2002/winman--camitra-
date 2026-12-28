"""Forms by PAN over HTTP. Every answer is the whole form, worked out again, so that a screen never adds anything up itself."""
from __future__ import annotations

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, audit_event
from apps.gst.reading import reading
from apps.gst.views import reply

from .. import fields, law, rights
from ..check_views import _sent, _upload
from ..models import PanForm, PanFormBuyer, PanFormRow
from . import service, worksheet


def _form(request, pk, right="VIEW") -> PanForm:
    return get_object_or_404(PanForm.objects.select_related("client", "firm"), pk=pk, firm=rights.need(request, right))


def _answer(form: PanForm, request, code=status.HTTP_200_OK, **more):
    with reading():
        return reply({**service.as_json(form, request.user), **more}, status=code)


@api_view(["GET", "POST"])
def forms(request):
    if request.method == "POST":
        firm = rights.need(request, "PREPARE")
        client = get_object_or_404(Client, pk=request.data.get("client") or 0, firm=firm)
        with transaction.atomic():
            form = service.open_(client, request.data)
        return reply({"id": form.pk}, status=status.HTTP_201_CREATED)
    firm = rights.need(request)
    with reading():
        return reply({**service.listed(firm, request.query_params), "can": rights.of(request.user)})


@api_view(["GET", "PATCH", "DELETE"])
def one(request, form_id: int):
    form = _form(request, form_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "DELETE":
        with transaction.atomic():
            service.delete(form)
        return reply(status=status.HTTP_204_NO_CONTENT)
    if request.method == "PATCH":
        with transaction.atomic():
            service.change(form, request.data)
    return _answer(form, request)


@api_view(["PUT"])
def buyers(request, form_id: int):
    form = _form(request, form_id, "PREPARE")
    with transaction.atomic():
        service.set_buyers(form, request.data.get("share"), request.data.get("buyers") or [])
    return _answer(form, request)


class _Undo(Exception):
    """Takes back what was tried."""


@api_view(["POST"])
def rows(request, form_id: int):
    """try=1: works it out and shows it, and saves nothing."""
    form = _form(request, form_id, "PREPARE")
    row = get_object_or_404(PanFormRow.objects.select_related("deductee"), pk=request.data["id"], form=form) if request.data.get("id") else None
    if not fields.yes(request.data.get("try")):
        with transaction.atomic():
            row = service.save_row(form, request.data, row)
        return _answer(form, request, status.HTTP_201_CREATED, saved=row.pk)
    shown = {}
    try:
        with transaction.atomic():
            shown = service.row_json(form, service.save_row(form, request.data, row))
            raise _Undo
    except _Undo:
        return reply(shown)


@api_view(["DELETE"])
def one_row(request, form_id: int, row_id: int):
    form = _form(request, form_id, "PREPARE")
    with transaction.atomic():
        service.delete_row(get_object_or_404(PanFormRow.objects.select_related("form__client"), pk=row_id, form=form))
    return _answer(form, request)


@api_view(["POST"])
def step(request, form_id: int, what: str):
    """What makes another form of this one, or says what became of it."""
    form = _form(request, form_id, "FILE" if what in ("filed", "receipt", "not-filed") else "PREPARE")
    d = request.data
    if what == "next":
        return reply({"id": service.next_instalment(form, d).pk}, status=status.HTTP_201_CREATED)
    if what == "other-buyer":
        buyer = get_object_or_404(PanFormBuyer, pk=d.get("buyer") or 0, form=form)
        client = Client.objects.filter(firm=form.firm_id, pan=buyer.pan).first() if buyer.pan else None
        if client is None:
            raise BusinessRuleError(f"{buyer.name} is not a client of the firm. Add them as a client first, with the same PAN.")
        return reply({"id": service.for_other(form, buyer, client).pk}, status=status.HTTP_201_CREATED)
    if what == "filed":
        service.mark_filed(form, d, _upload(request) if request.FILES.get("file") else None, request.user)
        return _answer(form, request)
    if what == "receipt":
        with transaction.atomic():
            service.change_receipt(form, d)
        return _answer(form, request)
    if what == "not-filed":
        return reply({"id": service.not_filed(form, d.get("reason")).pk}, status=status.HTTP_201_CREATED)
    raise BusinessRuleError("There is no such step.", status_code=404)


@api_view(["GET"])
def the_worksheet(request, form_id: int):
    """To read, or ?as=pdf, xlsx or docx as a file. full=1: with the whole PANs, for those who may see them."""
    form, full = _form(request, form_id), fields.yes(request.query_params.get("full"))
    ending = request.query_params.get("as")
    if full:
        rights.need(request, "PAN")
        audit_event(form, "revealed", "PANs shown in full, on the worksheet")
    with reading():
        if ending:
            return _sent(*worksheet.as_file(form, ending, full))
        return reply({"sections": worksheet.sections(form), "steps": worksheet.steps(form), "portal": law.links(form.law).get("EPAY")})


@api_view(["POST"])
def certificate(request, form_id: int, payee_id: int):
    """A state, the PDF from TRACES, or how it was given to the payee."""
    given = "given" in request.data
    form = _form(request, form_id, "SEND" if given else "PREPARE")
    if given:
        service.certificate_given(form, payee_id, request.data.get("given"), request.data.get("on"))
    elif request.FILES.get("file"):
        service.certificate_file(form, payee_id, *_upload(request))
    else:
        service.certificate_state(form, payee_id, request.data.get("state") or "")
    return _answer(form, request)
