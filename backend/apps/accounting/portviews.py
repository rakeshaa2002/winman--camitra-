"""The portals over HTTP (portal.py does the work). The first view needs no login: the link is the key."""
from __future__ import annotations

from django.db import transaction
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny

from apps.gst.views import reply

from . import portal
from .access import enter
from .views import once


@api_view(["GET", "POST"])
@authentication_classes([])  # whoever is logged in here: in this page one is the customer
@permission_classes([AllowAny])
@parser_classes([MultiPartParser, JSONParser])
@transaction.atomic
def customer(request, token):
    key = str(request.query_params.get("doc") or "")
    if request.method == "POST":
        b, x, user = portal.enter(token, lock=True)
        return reply(portal.act(b, x, user, request.data, request.FILES.getlist("file")))
    b, x, _ = portal.enter(token, lock=bool(key))
    if not key:
        return reply(portal.page(b, x, request.query_params))
    d = portal.one(b, x, key)
    portal.looked(b, x, b.document(key))
    return reply(d)


@api_view(["POST"])
def answer(request, client):
    b, a = enter(request, client, lock=True)
    d = request.data
    if d.get("do") == "unshare":
        a.need_more("Export data to a file")
        portal.share(b, "", "", str(d.get("go") or ""), False)
        return reply({"toast": "The report is no longer on the home page of the client"})
    return reply(once(request, lambda: portal.answer(b, a, d.get("id"), d.get("text"))))
