"""The settings over HTTP (settings.py and its sisters do the work), and the page on which an invited person chooses a password."""
from __future__ import annotations

from django.http import HttpResponse
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny

from apps.gst.views import reply

from . import setdata, setpeople, settings
from .access import enter
from .views import _named, asks, once


@api_view(["GET", "POST"])
@asks
def page(request, client):
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "GET":
        return reply(settings.show(b, a, str(request.query_params.get("page") or "Organisation Profile"), request.query_params))
    d = request.data
    return reply(once(request, lambda: settings.do(b, a, str(d.get("page") or ""), str(d.get("do") or ""), str(d.get("key") or ""), d.get("v"), d.get("ok") or [])))


@api_view(["POST"])
def backup(request, client, key):
    b, a = enter(request, client, lock=True)
    data, name = setdata.backup_file(b, a, key)
    return _named(HttpResponse(data, content_type="application/zip"), name)


@api_view(["GET", "POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def invite(request, token):
    if request.method == "GET":
        u = setpeople.of_link(token)
        return reply({"name": u.get_full_name() or u.username, "username": u.username, "firm": u.firm.name})
    return reply(setpeople.choose_password(token, str(request.data.get("password") or ""), str(request.data.get("again") or "")))
