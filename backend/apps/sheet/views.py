"""Views validate input, call a service, return the result. No arithmetic here."""
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.computation.views import get_computation

from . import form16, services


@api_view(["GET", "POST"])
def sheet(request, pk):
    comp = get_computation(request, pk)
    added = services.change(comp, request.data.get("changes")) if request.method == "POST" else None
    comp.refresh_from_db()
    return Response({**services.payload(comp), "added": added})


@api_view(["POST"])
def document(request, pk, code):
    comp = get_computation(request, pk)
    services.attach_document(comp, code, request.FILES.get("file"))
    return Response(services.payload(comp))


@api_view(["POST"])
def import_form16(request, pk):
    comp = get_computation(request, pk)
    pages = request.FILES.get("pages")
    read = form16.import_forms(comp, request.FILES.getlist("files"), pages.read() if pages else b"", request.data.get("mode") or "")
    comp.refresh_from_db()
    return Response({**services.payload(comp), "read": read})
