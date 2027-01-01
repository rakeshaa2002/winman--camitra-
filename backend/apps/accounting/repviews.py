"""The report centre and the reports over HTTP."""
from __future__ import annotations

import json

from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser, MultiPartParser

from apps.gst.views import reply

from . import reports
from .access import enter
from .forms import stop
from .views import asks, once


def _q(d) -> dict:
    """What was chosen for a report: in the address as it is, or the whole as JSON in `o`."""
    q = {k: d[k] for k in d}
    if isinstance(q.get("o"), str):
        try:
            q |= json.loads(q.pop("o") or "{}")
        except ValueError:
            stop("The request cannot be read")
    return q


@api_view(["GET"])
def centre(request, client):
    b, a = enter(request, client)
    return reply(reports.centre(b, a))


@api_view(["GET"])
def one(request, client, key):
    b, a = enter(request, client)
    return reply(reports.show(b, a, key, _q(request.query_params)))


@api_view(["POST"])
@parser_classes([MultiPartParser, JSONParser])
def export(request, client, key):
    b, a = enter(request, client)
    d = request.data.get("o")
    try:
        d = json.loads(d) if isinstance(d, str) else dict(request.data)
    except ValueError:
        stop("The request cannot be read")
    return reports.file(b, a, key, d)


@api_view(["POST"])
@asks
def do(request, client, key):
    b, a = enter(request, client, lock=True)
    d = request.data
    return reply(once(request, lambda: reports.do(b, a, key, str(d.get("do") or ""), d.get("v"), d.get("o") or {})))
