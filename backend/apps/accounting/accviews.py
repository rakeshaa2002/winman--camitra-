"""The pages of the accountant over HTTP (accountant.py does the work)."""
from __future__ import annotations

from rest_framework.decorators import api_view

from apps.gst.views import reply

from . import accountant
from .access import enter
from .views import asks, once

PASTED = 1_000_000  # letters of one paste that are read


@api_view(["GET", "POST"])
@asks
def voucher(request, client):
    """GET and do=draw: the voucher with what follows from it. do=save: into the books."""
    d = request.data
    if request.method == "GET" or d.get("do") != "save":
        b, a = enter(request, client)
        return reply(accountant.voucher(b, a, d.get("s") if request.method == "POST" else {k: v for k, v in request.query_params.items()}))
    b, a = enter(request, client, lock=True)
    return reply(once(request, lambda: accountant.save_voucher(b, a, d.get("s") or {}, d.get("ok") or [], str((d.get("v") or {}).get("why") or ""))))


@api_view(["POST"])
@asks
def bulk(request, client):
    """do: draw, paste or save."""
    d = request.data
    rows = [r for r in d.get("rows") or [] if isinstance(r, dict)]
    if d.get("do") == "save":
        b, a = enter(request, client, lock=True)
        return reply(once(request, lambda: accountant.save_bulk(b, a, rows, d.get("ok") or [])))
    b, a = enter(request, client)
    a.need("expenses", "c")
    return reply(accountant.pasted(b, str(d.get("text") or "")[:PASTED]) if d.get("do") == "paste" else accountant.bulk(b, a, rows))


@api_view(["GET", "POST"])
@asks
def bulk_bank(request, client, key):
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "GET":
        return reply(accountant.bank_rows(b, a, key))
    d = request.data
    return reply(once(request, lambda: accountant.save_bank_rows(b, a, key, [r for r in d.get("rows") or [] if isinstance(r, dict)], d.get("ok") or [])))


@api_view(["GET", "POST"])
@asks
def fx(request, client):
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "GET":
        return reply(accountant.fx(b, a))
    return reply(once(request, lambda: accountant.adjust(b, a, request.data.get("v"), request.data.get("ok") or [])))


@api_view(["GET", "POST"])
@asks
def locking(request, client):
    b, a = enter(request, client, lock=request.method == "POST")
    if request.method == "GET":
        return reply(accountant.locking(b, a))
    d = request.data
    return reply(once(request, lambda: accountant.lock_do(b, a, str(d.get("do") or ""), str(d.get("part") or ""), d.get("v"), d.get("ok") or [])))
