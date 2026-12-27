"""
The annual forms over HTTP: what was found in the next year's returns, adjustments with their date, the reasons for a
difference, certification and documents, the yearly reconciliations, and the pipeline of the firm.
The rows with figures are typed like those of every other form (screen_views.fixed_form).
"""
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.views import require_firm

from . import annual, annual_recon, annual_screen, certify, entries, settings
from .filing_views import _file, _yes
from .models import GstHsn, GstReturn, GstSupportingFile, GstYearAdjustment
from .periods import Period
from .reading import reading
from .recon_screen import of_reg
from .views import _ret, reply


def _annual(request, ret_id, *forms) -> GstReturn:
    ret = _ret(request, ret_id)
    if ret.form not in (forms or annual.FORMS):
        raise BusinessRuleError(f"{ret} has no such page.", status_code=404)
    return ret


@api_view(["GET", "POST"])
def next_year(request, ret_id):
    """Transactions of the year found in the returns of the window after it. POST {sources, counts: true, false or null}:
    they were looked at, and whether they go into tables 10 and 11 (null: as proposed)."""
    ret = _annual(request, ret_id, "GSTR9")
    if request.method == "POST":
        counts = request.data.get("counts")
        annual.decide(ret, [str(s) for s in request.data.get("sources") or []], None if counts is None else _yes(counts))
        ret.refresh_from_db()
    with reading():
        return reply({"registration": of_reg(ret.registration), "return": ret.id, "period": ret.period.label, "label": annual.label(ret.form, "NEXT", ret.period), **annual.next_year(ret)})


@api_view(["GET", "POST"])
def adjustments(request, ret_id, key):
    """Those of one row. POST {line, doc_date, doc_no, reason, taxable_value, igst, cgst, sgst, cess}"""
    ret = _annual(request, ret_id, "GSTR9")
    if request.method == "POST":
        annual.adjust(ret, request.data)
        ret.refresh_from_db()
    return reply(annual.adjustments(ret, key), status=status.HTTP_201_CREATED if request.method == "POST" else status.HTTP_200_OK)


@api_view(["PATCH", "DELETE"])
def adjustment(request, ret_id, key, entry_id):
    ret = _annual(request, ret_id, "GSTR9")
    row = get_object_or_404(GstYearAdjustment, pk=entry_id, ret=ret)
    if request.method == "DELETE":
        row.delete()
    else:
        annual.adjust(ret, request.data, row)
    ret.refresh_from_db()
    return reply(annual.adjustments(ret, key))


@api_view(["PUT"])
def text(request, ret_id):
    """{key, text}: the reasons for a difference. Blank takes them away."""
    ret = _annual(request, ret_id)
    annual.set_text(ret, str(request.data.get("key") or ""), str(request.data.get("text") or ""))
    return reply(status=status.HTTP_204_NO_CONTENT)


@api_view(["PUT"])
def way(request, ret_id):
    """{value: itemised | single}: table 5 of GSTR-9C row by row, or all of it under 5O. It holds for the next one of the firm."""
    ret = _annual(request, ret_id, "GSTR9C")
    with transaction.atomic():
        ret.hold_open()
        settings.put_shown(request.user, "return", settings.TURNOVER_WAY, request.data.get("value"), ret=ret)
    return reply(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
def whole(request, ret_id):
    """The form table by table, by its own numbers."""
    with reading():
        return reply(annual_screen.whole(_annual(request, ret_id)))


@api_view(["POST"])
def hsn_from_returns(request, ret_id):
    """Fills the HSN summary of GSTR-9 from the GSTR-1 of the year. What was entered here by hand is replaced; what the portal sent stays."""
    ret = _annual(request, ret_id, "GSTR9")
    rows = annual_screen.hsn_from_returns(ret)
    if not rows:
        raise BusinessRuleError("There is no HSN in the filed GSTR-1 of the year kept here. Fetch the summary from the portal, or enter it.")
    if GstHsn.objects.filter(ret=ret, supplied_to="").exclude(portal_state="NOT_SENT").exists():
        raise BusinessRuleError("The HSN summary of the portal is here already. It is what the portal worked out from the same returns.", code="portal")
    from . import kept
    with transaction.atomic(), ret.held(), kept.one_record(ret, "Replaced by the HSN of the returns of the year."):
        for old in GstHsn.objects.filter(ret=ret, supplied_to=""):
            old.remove()
        for x in rows:
            entries.save_row(ret, "HSN", {"supplied_to": "", "taxable_value": x.pop("value"), **x})
    return reply({"rows": len(rows)})


@api_view(["GET", "PUT"])
def certification(request, ret_id):
    """Who signs and who files, with which certificate, and the documents. PUT {role, values}"""
    ret = _annual(request, ret_id, "GSTR9C")
    if request.method == "PUT":
        certify.put(ret, str(request.data.get("role") or ""), request.data.get("values") or {})
    return reply(certify.as_json(ret))


@api_view(["POST", "DELETE"])
def certificate(request, ret_id):
    """POST {role, file}: the public certificate of a DSC. DELETE ?role="""
    ret = _annual(request, ret_id, "GSTR9C")
    role = str(request.data.get("role") or request.query_params.get("role") or "")
    if request.method == "POST":
        raw, name = _file(request, needed=True)
        certify.attach(ret, role, raw, name)
    else:
        certify.detach(ret, role)
    return reply(certify.as_json(ret))


@api_view(["POST"])
def supporting(request, ret_id):
    """{code, file}: balance sheet, or profit and loss statement"""
    ret = _annual(request, ret_id, "GSTR9C")
    raw, name = _file(request, needed=True)
    certify.add_file(ret, str(request.data.get("code") or ""), raw, name)
    return reply(certify.as_json(ret), status=status.HTTP_201_CREATED)


@api_view(["GET", "DELETE"])
def supporting_file(request, ret_id, entry_id):
    ret = _annual(request, ret_id, "GSTR9C")
    row = get_object_or_404(GstSupportingFile, pk=entry_id, ret=ret)
    if request.method == "DELETE":
        row.delete()
        return reply(certify.as_json(ret))
    return HttpResponse(bytes(row.raw), content_type=row.content_type, headers={"Content-Disposition": f'attachment; filename="{row.name}"', "Access-Control-Expose-Headers": "Content-Disposition", "X-Content-Type-Options": "nosniff"})


@api_view(["GET"])
def yearly_reconciliation(request, ret_id, key):
    """R2A: the books of the year against GSTR-2A; R2B: against GSTR-2B. ?view="""
    ret = _annual(request, ret_id, "GSTR9")
    if key not in annual_recon.SOURCES:
        raise BusinessRuleError("R2A or R2B.", status_code=404)
    annual.schedule(ret, key)  # GSTR-2B did not exist in every year
    return reply({"registration": of_reg(ret.registration), "return": ret.id, "on": ret.period_end, "label": annual.label(ret.form, key, ret.period), **annual_recon.payload(ret.registration, ret.financial_year, key, str(request.query_params.get("view") or ""), str(request.query_params.get("part") or ""))})


@api_view(["GET"])
def pipeline(request):
    """?fy=: GSTR-9, GSTR-9C and DRC-03 of every client, and what holds each up"""
    firm, fy = require_firm(request), request.query_params.get("fy") or ""
    if not fy:  # the last year that is over: its annual returns are the ones being made
        there = annual_screen.years()
        fy = there[1] if len(there) > 1 else there[0]
    return reply(annual_screen.pipeline(firm, Period.year(fy).financial_year))


