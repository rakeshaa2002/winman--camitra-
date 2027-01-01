"""Banking over HTTP (banking.py and recon.py do the work)."""
from __future__ import annotations

from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser, MultiPartParser

from apps.core.exceptions import BusinessRuleError
from apps.gst.views import reply

from . import banking, jobs, recon
from .access import enter
from .views import asks, once


def _q(request) -> dict:
    return {k: v for k, v in request.query_params.items()}


@api_view(["GET", "POST"])
@asks
def overview(request, client):
    if request.method == "GET":
        b, a = enter(request, client)
        return reply(banking.overview(b, a))
    b, a = enter(request, client, lock=True)
    return reply(once(request, lambda: banking.account_window(b, a, None, request.data.get("v"))))


@api_view(["GET", "POST"])
@asks
def rules(request, client):
    if request.method == "GET":
        b, a = enter(request, client)
        return reply(banking.rules_page(b, a))
    b, a = enter(request, client, lock=True)
    d = request.data
    return reply(once(request, lambda: banking.save_rule(b, a, d.get("v") or {}) if d.get("do") == "Save" else banking.rule_do(b, a, str(d.get("at") or ""), str(d.get("do") or ""), d.get("ok") or [])))


@api_view(["GET", "POST"])
@asks
def account(request, client, key):
    b, a = enter(request, client, lock=request.method == "POST")
    x = banking.account(b, key)
    if request.method == "GET":
        return reply(banking.page(b, a, x, _q(request)))
    d = request.data
    return reply(once(request, lambda: banking.do(b, a, x, str(d.get("do") or ""), d.get("v"), d.get("ok") or [], [str(k) for k in d.get("keys") or []][:5000])))


@api_view(["GET", "POST"])
@asks
def line(request, client, key, line):
    """One line of the bank: what fits to it, and its form. POST draws the form again after a change; nothing is saved."""
    b, a = enter(request, client)
    x = banking.account(b, key)
    a.need("banking")
    if request.method == "GET":
        return reply(banking.panel(b, a, x, line, _q(request)))
    l = banking.BankLine.objects.filter(book=b.book, account=x, key=line).first()
    if l is None:
        raise BusinessRuleError("This line of the bank is not there any more.", code="not_found", status_code=404)
    return reply(banking.draw(b, a, l, request.data.get("v") or {}))


@api_view(["POST"])
@parser_classes([MultiPartParser, JSONParser])
@asks
def statement(request, client, key):
    """do: read (with the file), preview, take."""
    b, a = enter(request, client, lock=True)
    x, d = banking.account(b, key), request.data
    do = d.get("do")
    if do == "read":
        return reply(recon.upload(b, a, x, request.FILES.get("file"), d))
    if do == "preview":
        return reply(jobs.run(request, b, a, lambda: recon.size(b, d), lambda b, a: recon.preview(b, a, banking.account(b, key), d)))
    return reply(jobs.run(request, b, a, lambda: recon.size(b, d), lambda b, a: recon.take(b, a, banking.account(b, key), d), once))


@api_view(["GET", "POST"])
@asks
def reconcile(request, client, key):
    b, a = enter(request, client, lock=request.method == "POST" and request.data.get("do") != "show")
    x = banking.account(b, key)
    if request.method == "GET":
        return reply(recon.reconcile(b, a, x, {}))
    d, v = request.data, request.data.get("v") or {}
    if d.get("do") == "show":
        return reply(recon.reconcile(b, a, x, v))
    return reply(once(request, lambda: recon.finish(b, a, x, v, d.get("do") == "Reconcile")))


@api_view(["GET", "POST"])
@asks
def history(request, client, key):
    b, a = enter(request, client, lock=request.method == "POST")
    x = banking.account(b, key)
    if request.method == "GET":
        one = request.query_params.get("one")
        return reply(recon.one(b, a, x, int(one)) if one and one.isdigit() else recon.history(b, a, x))
    d = request.data
    return reply(once(request, lambda: recon.undo(b, a, x, d.get("id"), d.get("ok") or [])))


@api_view(["POST"])
@parser_classes([MultiPartParser, JSONParser])
@asks
def payout(request, client, key):
    b, a = enter(request, client, lock=True)
    x, d = banking.account(b, key), request.data
    return reply(recon.payout(b, a, x, request.FILES.get("file"), d.get("v") or {}, d.get("ok") or []))
