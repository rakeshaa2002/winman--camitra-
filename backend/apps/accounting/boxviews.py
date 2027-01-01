"""The inbox and the weekly time log over HTTP (inbox.py and weekly.py do the work)."""
from __future__ import annotations

from rest_framework.decorators import api_view

from apps.gst.views import reply

from . import inbox, weekly
from .access import enter
from .views import asks, once


@api_view(["GET", "POST"])
@asks
def documents(request, client):
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "GET":
        return reply(inbox.page(b, a, request.query_params))
    d = request.data
    return reply(once(request, lambda: inbox.do(b, a, str(d.get("do") or ""), str(d.get("key") or ""), d.get("v"), d.get("ok") or [])))


@api_view(["GET", "POST"])
@asks
def week(request, client):
    """do=draw adds up what is typed, do=save writes it."""
    d = request.data
    saves = request.method == "POST" and d.get("do") == "save"
    b, a = enter(request, client, lock=saves)
    if request.method == "GET":
        return reply(weekly.draw(b, a, request.query_params))
    rows = [r for r in d.get("rows") or [] if isinstance(r, dict)]
    return reply(once(request, lambda: weekly.save(b, a, d, rows)) if saves else weekly.draw(b, a, d, rows))
