"""The pages that tie the books to the rest of CA Mitra, over HTTP (connect.py does the work)."""
from __future__ import annotations

from rest_framework.decorators import api_view

from apps.gst.views import reply

from . import connect, finalpage, yearend as ending
from .access import enter
from .views import asks, once


def _page(request, client, draw, do):
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "GET":
        return reply(draw(b, a, request.query_params))
    d = request.data
    return reply(once(request, lambda: do(b, a, str(d.get("do") or ""), connect.month_of(b, d.get("m")), d.get("v"), d.get("ok") or [])))


@api_view(["GET", "POST"])
@asks
def gst(request, client):
    return _page(request, client, connect.gst_page, connect.gst_do)


@api_view(["GET", "POST"])
@asks
def tds(request, client):
    return _page(request, client, connect.tds_page, connect.tds_do)


@api_view(["GET", "POST"])
@asks
def yearend(request, client):
    """The checklist of a year, closing it and turning it back. POST: do, key (of a line), y (the year), v, ok, why."""
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "GET":
        return reply(ending.page(b, a, request.query_params))
    d = request.data
    return reply(once(request, lambda: ending.do(b, a, str(d.get("do") or ""), str(d.get("key") or ""), d, d.get("v"), d.get("ok") or [], str(d.get("why") or (d.get("v") or {}).get("why") or "").strip()[:500])))


@api_view(["GET", "POST"])
@asks
def final(request, client):
    """Final Accounts: one tab of it. POST: do, key, y, v, ok."""
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "GET":
        return reply(finalpage.page(b, a, request.query_params))
    d = request.data
    return reply(once(request, lambda: finalpage.do(b, a, str(d.get("do") or ""), str(d.get("key") or ""), d, d.get("v"), d.get("ok") or [])))


@api_view(["GET"])
@asks
def final_file(request, client):
    b, a = enter(request, client)
    return finalpage.file(b, a, request.query_params)
