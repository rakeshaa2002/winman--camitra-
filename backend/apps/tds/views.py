"""
TDS and TCS over HTTP. Every address asks for a right first (rights.py), and finds only what belongs to the user's firm. PANs and TANs go
out masked; the full number comes from reveal() alone, which writes down who asked for it.
"""
from __future__ import annotations

from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view

from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, User
from apps.gst.reading import reading
from apps.gst.views import reply

from . import challans, deductions, deductor, fields, grids, law, people, ratebook, rates, returns, rights, salary
from .models import NEW_LAW, SALARY, Declaration, Deductee, LowerCertificate, PanForm, PanFormBuyer, TanRegistration, TdsChallan, TdsConsent, TdsDeduction, TdsReturn, TdsRight, TdsSalaryParty


def _tan(request, pk, right="VIEW") -> TanRegistration:
    return get_object_or_404(TanRegistration.objects.select_related("client", "firm", "in_charge"), pk=pk, firm=rights.need(request, right))


def _ret(request, pk, right="VIEW") -> TdsReturn:
    return get_object_or_404(TdsReturn.objects.select_related("tan__client", "tan__firm", "firm"), pk=pk, firm=rights.need(request, right))


def _many(rows, one) -> list:
    """Several rows from Excel in one go: all of them, or none and what is wrong with each."""
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise BusinessRuleError("Send a list of rows.")
    done, errors = [], {}
    with transaction.atomic():
        for i, r in enumerate(rows):
            try:
                with transaction.atomic():
                    done.append(one(r))
            except BusinessRuleError as exc:
                errors[str(i)] = {"message": exc.message, "code": exc.code, **exc.details}
        if errors:
            raise BusinessRuleError(f"{len(errors)} row{'' if len(errors) == 1 else 's'} not saved. Nothing was changed.", code="rows", details={"rows": errors})
    return done


# ---------------------------------------------------------------- TANs

@api_view(["GET", "POST"])
def tans(request):
    if request.method == "POST":
        firm = rights.need(request, "PREPARE")
        client = get_object_or_404(Client, pk=request.data.get("client") or 0, firm=firm)
        with transaction.atomic():
            tan = returns.add_tan(client, request.data)
        return reply(returns.tan_json(tan), status=status.HTTP_201_CREATED)
    firm = rights.need(request)
    rows = TanRegistration.objects.filter(firm=firm, client__unsaved=False).select_related("client", "in_charge")
    return reply({"tans": [returns.tan_json(t) for t in rows], "types": [{"value": c.code, "label": c.name} for c in law.codes("DEDUCTOR", NEW_LAW)], "can": rights.of(request.user),
                  "users": [{"value": u.id, "label": str(u)} for u in User.objects.filter(firm=firm, is_active=True).order_by("username")]})


@api_view(["GET", "PATCH", "DELETE"])
def one_tan(request, tan_id: int):
    tan = _tan(request, tan_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "DELETE":
        with transaction.atomic():
            returns.remove_tan(tan)
        return reply(status=status.HTTP_204_NO_CONTENT)
    if request.method == "PATCH":
        returns.change_tan(tan, request.data)
    years = returns.years(tan)
    fy = request.query_params.get("fy") or years[0]["fy"]
    if fy not in [y["fy"] for y in years]:
        raise BusinessRuleError("Pick a year.")
    with reading():
        return reply({**returns.tan_json(tan), "years": years, "can": rights.of(request.user), **returns.of_year(tan, fy)})


@api_view(["POST"])
def open_return(request, tan_id: int):
    tan = _tan(request, tan_id)
    d = request.data
    found = returns.latest(tan, d.get("purpose") or "", str(d.get("fy") or ""), int(d["quarter"])) if str(d.get("quarter")) in ("1", "2", "3", "4") else None
    if found is None:
        rights.need(request, "PREPARE")
        found = returns.open_(tan, d.get("purpose") or "", str(d.get("fy") or ""), d.get("quarter"))
    return reply({"id": found.id})


@api_view(["GET"])
def one_return(request, ret_id: int):
    ret = _ret(request, ret_id)
    with reading():
        return reply(returns.header(ret, request.user))


# ---------------------------------------------------------------- the deductor

def _shown(data: dict) -> dict:
    return {**data, **{k: rights.masked(data[k]) for k in ("pan", "p_pan") if data.get(k)}}


@api_view(["GET", "PUT"])
def the_deductor(request, ret_id: int):
    ret = _ret(request, ret_id, "VIEW" if request.method == "GET" else "PREPARE")
    tan = ret.tan
    if request.method == "PUT":
        with transaction.atomic():
            if "deductor_type" in request.data:
                returns.change_tan(tan, {"deductor_type": request.data["deductor_type"]})
            deductor.save(tan, ret.fy, request.data.get("data") or {})
            if "answers" in request.data:
                deductions.open_for_change(ret)
                asked = {b.key: b for b in deductor.since_last(ret.law)}
                ret.answers = {**ret.answers, **{k: v for k, v in (request.data["answers"] or {}).items() if k in asked and v in ("", *dict(asked[k].options))}}
                ret.save()
    held, own = deductor.profile(tan, ret.fy), tan.profiles.filter(fy=ret.fy).exists()
    first, second = deductor.boxes(ret.law, tan.deductor_type)

    def box(b):
        options = [{"value": c.code, "label": c.name} for c in law.codes(b.list, ret.law)] if b.list else [{"value": k, "label": v} for k, v in b.options]
        return {"key": b.key, "label": b.label, "size": b.size, "kind": b.kind, "needed": b.needed, "hint": b.hint, "options": options}
    known = deductor.from_the_client(tan, ret.fy)
    return reply({"deductor": [box(b) for b in first], "person": [box(b) for b in second], "since_last": [box(b) for b in deductor.since_last(ret.law)], "answers": ret.answers, "data": _shown(held.data), "deductor_type": tan.deductor_type,
                  "types": [{"value": c.code, "label": c.name} for c in law.codes("DEDUCTOR", ret.law)], "missing": [{"key": k, "label": v} for k, v in deductor.missing(tan, ret.fy, held.data)],
                  "copied": bool(held.data) and not own, "client_has": _shown({k: v for k, v in known.items() if held.data.get(k) != v}), "differs": [k for k, v in known.items() if held.data.get(k) and held.data[k] != v], "locked": ret.locked})


@api_view(["POST"])
def from_client(request, ret_id: int):
    """Takes over what the client record has. Only the boxes that the user agreed to are written over."""
    ret = _ret(request, ret_id, "PREPARE")
    held, known = deductor.profile(ret.tan, ret.fy).data, deductor.from_the_client(ret.tan, ret.fy)
    agreed = set(request.data.get("over") or [])
    take = {k: v for k, v in known.items() if not held.get(k) or k in agreed}
    with transaction.atomic():
        deductor.save(ret.tan, ret.fy, take)
    return reply({"taken": sorted(take)})


# ---------------------------------------------------------------- payees

@api_view(["GET", "POST"])
def payees(request, ret_id: int):
    ret = _ret(request, ret_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "POST":
        client = ret.tan.client
        if "rows" in request.data:
            saved = _many(request.data["rows"], lambda r: people.save(client, r))
        else:
            with transaction.atomic():
                saved = [people.save(client, request.data)]
        return reply({"saved": [p.id for p in saved]}, status=status.HTTP_201_CREATED)
    with reading():
        return reply(grids.payees(ret))


def _payee(request, pk, right="VIEW") -> Deductee:
    return get_object_or_404(Deductee.objects.select_related("client", "firm"), pk=pk, firm=rights.need(request, right))


@api_view(["GET", "PATCH", "DELETE"])
def one_payee(request, payee_id: int):
    p = _payee(request, payee_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "DELETE":
        people.remove(p)
        return reply(status=status.HTTP_204_NO_CONTENT)
    if request.method == "PATCH":
        with transaction.atomic():
            was = (p.kind, p.senior, p.non_filer, p.has_pan)
            people.save(p.client, request.data, p)
            if (p.kind, p.senior, p.non_filer, p.has_pan) != was:
                _work_out_again(p)
    return reply({**people.as_json(p), "more": _more(request, p)})


def _work_out_again(p: Deductee):
    """What a payee is decides the rate: what is not filed yet follows."""
    for r in p.deductions.filter(ret__locked=False, ret__superseded=False).order_by("paid_on", "id").select_related("ret__tan"):
        rates.refresh(r.ret.tan, p, r.code, r.paid_on, every=True)


def _more(request, p: Deductee) -> dict:
    rows = p.deductions.filter(ret__superseded=False).values("ret__purpose", "ret__fy", "ret__quarter").annotate(n=Count("id")).order_by("-ret__fy", "-ret__quarter")
    same = Deductee.objects.filter(client=p.client, **({"pan": ""} if p.pan else {})).exclude(pk=p.pk).order_by("name")  # with two PANs they are two persons
    return {"in": [f"{law.form_of_year(r['ret__purpose'], r['ret__fy']).number}, Q{r['ret__quarter']} {r['ret__fy']}: {r['n']}" for r in rows], "others": [{"value": x.id, "label": x.name, "note": rights.masked(x.pan) or x.get_pan_state_display()} for x in same[:500]],
            "certificates": [{"id": c.id, "tan": c.tan_id, "number": c.number, "code": c.code, "rate": c.rate.normalize(), "limit": c.limit, "used_before": c.used_before, "used": _used(c), "valid_from": c.valid_from, "valid_to": c.valid_to} for c in p.lower_certificates.select_related("tan")],
            "declarations": [{"id": d.id, "tan": d.tan_id, "form": d.form, "fy": d.fy, "uin": d.uin, "amount": d.amount, "date": d.date} for d in p.declarations.all()]}


def _used(c: LowerCertificate):
    return c.used_before + sum(TdsDeduction.objects.filter(deductee=c.deductee_id, certificate_no=c.number, code=c.code, ret__superseded=False).values_list("taxed_on", flat=True))


@api_view(["POST"])
def join_payees(request):
    keep, other = _payee(request, request.data.get("keep") or 0, "PREPARE"), _payee(request, request.data.get("other") or 0, "PREPARE")
    with transaction.atomic():
        kept = people.join(keep, other)
        _work_out_again(kept)
    return reply(people.as_json(kept))


@api_view(["POST"])
def certificates(request, ret_id: int, payee_id: int):
    """A certificate for a lower rate, or a declaration that no tax is due. What is not filed yet is worked out again."""
    ret, p = _ret(request, ret_id, "PREPARE"), _payee(request, payee_id, "PREPARE")
    if p.client_id != ret.tan.client_id:
        raise BusinessRuleError("This payee is not one of this client.", status_code=404)
    d, words = request.data, law.of_year(ret.fy).words
    with transaction.atomic():
        if d.get("what") == "declaration":
            row = Declaration(firm=ret.firm, tan=ret.tan, deductee=p, fy=ret.fy, form=fields.text(d.get("form"), 4, "Form"), uin=fields.text(d.get("uin"), 26, "UIN").upper(), amount=fields.amount(d.get("amount")), date=fields.date(d.get("date"), "Date", needed=True))
            if not row.form or not row.uin:
                raise BusinessRuleError("Enter the form and the UIN of the declaration.")
            if Declaration.objects.filter(tan=ret.tan, uin=row.uin).exists():
                raise BusinessRuleError("This UIN is entered already.", code="twice", status_code=409)
        else:
            code = next((s["code"] for s in law.sections(ret.firm_id, ret.purpose, returns.period_of(ret.fy, ret.quarter).start) if s["code"] == d.get("code")), "")
            row = LowerCertificate(firm=ret.firm, tan=ret.tan, deductee=p, number=fields.text(d.get("number"), 15, "Certificate number").upper(), code=code, rate=fields.rate(d.get("rate")), limit=fields.amount(d.get("limit"), "Limit"),
                                   used_before=fields.amount(d.get("used_before"), "Used before"), valid_from=fields.date(d.get("valid_from"), "Valid from", needed=True), valid_to=fields.date(d.get("valid_to"), "Valid until", needed=True))
            if not row.number or not row.code or row.rate is None or not row.limit:
                raise BusinessRuleError(f"Enter the number, the {words['code'].lower()}, the rate and the limit of the certificate.")
            if row.valid_to < row.valid_from:
                raise BusinessRuleError("Valid until: this is before the first day.")
            if LowerCertificate.objects.filter(tan=ret.tan, number=row.number, code=row.code).exists():
                raise BusinessRuleError("This certificate is entered already.", code="twice", status_code=409)
        if not p.has_pan:
            raise BusinessRuleError(f"Without a valid PAN neither a certificate nor a declaration is accepted ({words['no_pan']}).", code="no_pan")
        row.save()
        _work_out_again(p)
    return reply({"id": row.id}, status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
def one_certificate(request, what: str, pk: int):
    firm, model = rights.need(request, "PREPARE"), {"certificate": LowerCertificate, "declaration": Declaration}.get(what)
    row = get_object_or_404(model, pk=pk, firm=firm) if model else None
    if row is None:
        raise BusinessRuleError("There is no such thing.", status_code=404)
    mark = {"certificate_no": row.number} if what == "certificate" else {"uin": row.uin}
    if TdsDeduction.objects.filter(deductee=row.deductee_id, ret__locked=True, **mark).exists():
        raise BusinessRuleError("A filed return names it, so it stays.", code="locked", status_code=409)
    with transaction.atomic():
        p = row.deductee
        row.delete()
        _work_out_again(p)
    return reply(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- challans

@api_view(["GET", "POST"])
def the_challans(request, ret_id: int):
    ret = _ret(request, ret_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "POST":
        deductions.open_for_change(ret)

        def one(r):
            return challans.save(ret.tan, ret.fy, ret.quarter, ret.purpose, _as_challan(ret, r))
        saved = _many(request.data["rows"], one) if "rows" in request.data else [one(request.data)]
        return reply({"saved": [c.id for c in saved]}, status=status.HTTP_201_CREATED)
    with reading():
        return reply(grids.the_challans(ret))


def _as_challan(ret: TdsReturn, given) -> dict:
    """In the table there is one box for the section or payment code, whichever Act it is."""
    d = dict(given)
    if "code" in d:
        d["section"] = d.pop("code")
        if ret.law == NEW_LAW and "codes" not in d:
            d["codes"] = [{"code": d["section"], "tax": d.get("tax")}] if d["section"] and "tax" in d else []
            if d["section"] and "tax" not in d:
                d["codes_of_one"] = d["section"]
                del d["codes"]
    return d


def _challan(request, pk, right="VIEW") -> TdsChallan:
    return get_object_or_404(TdsChallan.objects.select_related("tan__client", "tan__firm", "firm"), pk=pk, firm=rights.need(request, right))


@api_view(["PATCH", "DELETE"])
def one_challan(request, ret_id: int, challan_id: int):
    ret, c = _ret(request, ret_id, "PREPARE"), _challan(request, challan_id, "PREPARE")
    if c.tan_id != ret.tan_id:
        raise BusinessRuleError("This challan is not one of this TAN.", status_code=404)
    deductions.open_for_change(ret)
    if request.method == "DELETE":
        challans.remove(c)
        return reply(status=status.HTTP_204_NO_CONTENT)
    d = _as_challan(ret, request.data)
    if d.get("codes_of_one"):
        d["codes"] = [{"code": d.pop("codes_of_one"), "tax": c.tax}]
    d["for"] = (ret.purpose, ret.fy, ret.quarter)
    challans.save(ret.tan, c.fy, c.quarter, c.purpose, d, c)
    return reply({"saved": [c.id]})


@api_view(["GET"])
def challan_use(request, challan_id: int):
    c = _challan(request, challan_id)
    with reading():
        return reply({"id": c.id, "date": c.date, "serial_no": c.serial_no, "bsr": c.bsr, "tax": c.tax, "codes": [{"code": x.code, "tax": x.tax, "label": law.label_of(c.firm_id, x.code, law.challan_day(c), c.purpose)} for x in c.codes.all()],
                      "most": int(law.need("codes_per_challan", law.challan_day(c), c.firm_id)), **challans.where_used(c)})


# ---------------------------------------------------------------- deductions

@api_view(["GET", "POST"])
def the_deductions(request, ret_id: int):
    ret = _ret(request, ret_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "POST":
        with reading():
            return reply(deductions.save(ret, request.data.get("rows")), status=status.HTTP_201_CREATED)
    with reading():
        return reply(grids.the_deductions(ret))


@api_view(["POST"])
def delete_deductions(request, ret_id: int):
    ret, ids = _ret(request, ret_id, "PREPARE"), request.data.get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise BusinessRuleError("Say which rows.")
    return reply(deductions.delete(ret, ids))


@api_view(["POST"])
def split_deduction(request, ret_id: int, row_id: int):
    ret = _ret(request, ret_id, "PREPARE")
    row = get_object_or_404(ret.deductions.select_related("deductee", "challan"), pk=row_id)
    return reply({"saved": [r.id for r in deductions.split(ret, row)]})


@api_view(["POST"])
def work_out_again(request, ret_id: int):
    return reply(deductions.again(_ret(request, ret_id, "PREPARE")))


@api_view(["POST"])
def try_out(request, ret_id: int):
    """What the tax of a row would be, before it is saved. Nothing is written."""
    ret = _ret(request, ret_id)
    return reply(deductions.preview(ret, request.data))


# ---------------------------------------------------------------- the salary of the year

@api_view(["GET", "POST"])
def the_salaries(request, ret_id: int):
    """The employees of the year. New rows make the employee and, once there is a figure or a regime, the salary."""
    ret = _salary_ret(request, ret_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "POST":
        saved = []

        def one(r):
            given = {k: v for k, v in r.items() if k in salary.IN_TABLE}
            person = get_object_or_404(Deductee, pk=r["id"], client=ret.tan.client) if r.get("id") else salary.whose(ret, given)
            s = salary.change(ret, given, person)
            saved.append(s.id if s else None)
        if "rows" in request.data:
            _many(request.data["rows"], one)
        else:
            with transaction.atomic():
                one(request.data)
        return reply({"saved": saved}, status=status.HTTP_201_CREATED)
    with reading():
        return reply(grids.salary_table(ret))


def _salary_ret(request, pk, right="VIEW") -> TdsReturn:
    ret = _ret(request, pk, right)
    if ret.purpose != SALARY:
        raise BusinessRuleError("Only the return for salaries has a salary table.", status_code=404)
    return ret


def _salary(request, ret_id, payee_id, right="VIEW"):
    """(the return, the salary of this employee for its year)"""
    ret = _salary_ret(request, ret_id, right)
    s = salary.find(ret, get_object_or_404(Deductee, pk=payee_id, client=ret.tan.client))
    if s is None:
        raise BusinessRuleError("No salary is entered for this employee yet.", code="none", status_code=404)
    return ret, s


@api_view(["GET", "POST", "PATCH", "DELETE"])
def one_salary(request, ret_id: int, payee_id: int):
    """POST opens it, and makes it the first time. PATCH takes what the table has and what only the return asks for."""
    if request.method == "POST":
        ret = _salary_ret(request, ret_id, "PREPARE")
        person = get_object_or_404(Deductee, pk=payee_id, client=ret.tan.client)
        if salary.find(ret, person) is None:
            salary.open_for_change(ret)
        return reply(salary.detail(ret, salary.open_(ret, person)))
    ret, s = _salary(request, ret_id, payee_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "DELETE":
        salary.open_for_change(ret)
        salary.remove(s)
        return reply(status=status.HTTP_204_NO_CONTENT)
    if request.method == "PATCH":
        with transaction.atomic():
            salary.open_for_change(ret)
            rest = {k: v for k, v in request.data.items() if k not in salary.IN_TABLE}
            table = {k: v for k, v in request.data.items() if k in salary.IN_TABLE}
            if table:
                salary.change(ret, table, s.deductee)
            if rest:
                salary.change_more(salary.find(ret, s.deductee), rest)
        s = salary.find(ret, s.deductee)
    with reading():
        return reply(salary.detail(ret, s))


@api_view(["POST"])
def salary_by_parts(request, ret_id: int, payee_id: int):
    ret, s = _salary(request, ret_id, payee_id, "PREPARE")
    salary.open_for_change(ret)
    with transaction.atomic():
        return reply({"row": salary.by_parts(s)})


@api_view(["POST"])
def salary_parties(request, ret_id: int, payee_id: int):
    """Takes over the landlords and lenders typed in the windows of rent and home loans."""
    ret, s = _salary(request, ret_id, payee_id, "PREPARE")
    salary.open_for_change(ret)
    with transaction.atomic():
        taken = salary.take_parties(s)
    return reply({"taken": taken, **salary.detail(ret, s)})


@api_view(["GET", "POST"])
def salary_own(request, ret_id: int, payee_id: int):
    """The employee's own computation beside this salary; POST fills one from the other."""
    ret, s = _salary(request, ret_id, payee_id, "VIEW" if request.method == "GET" else "PREPARE")
    if request.method == "GET":
        with reading():
            return reply(salary.side_by_side(s))
    way, consent, replace = request.data.get("way"), request.data.get("consent"), fields.yes(request.data.get("replace"))
    if way == TdsConsent.IN:
        salary.open_for_change(ret)
        return reply(salary.detail(ret, salary.fill_from_client(s, consent, replace)))
    if way == TdsConsent.OUT:
        return reply(salary.fill_client(s, consent, replace, request.user))
    raise BusinessRuleError("Say which of the two is to be filled.")


@api_view(["POST"])
def salaries_again(request, ret_id: int):
    return reply({"worked": salary.again(_salary_ret(request, ret_id, "PREPARE"))})


# ---------------------------------------------------------------- the full number

@api_view(["POST"])
def reveal(request):
    """The number is on the screen from then on; that somebody asked for it is in the change log."""
    rights.need(request, "PAN")
    what, pk = request.data.get("what"), request.data.get("id") or 0
    if what == "tan":
        t = _tan(request, pk, "PAN")
        return reply({"number": rights.reveal(t, t.tan, "TAN")})
    if what == "payee":
        p = _payee(request, pk, "PAN")
        return reply({"number": rights.reveal(p, p.pan, "PAN")})
    if what == "party":
        party = get_object_or_404(TdsSalaryParty, pk=pk, salary__firm=rights.need(request, "PAN"))
        return reply({"number": rights.reveal(party, party.pan, f"PAN of the {party.get_kind_display().lower()}")})
    if what == "payer":
        form = get_object_or_404(PanForm.objects.select_related("client"), pk=pk, firm=rights.need(request, "PAN"))
        return reply({"number": rights.reveal(form, form.client.pan, "PAN of the payer")})
    if what == "buyer":
        buyer = get_object_or_404(PanFormBuyer, pk=pk, form__firm=rights.need(request, "PAN"))
        return reply({"number": rights.reveal(buyer, buyer.pan, "PAN of a joint payer")})
    if what in ("deductor", "person"):
        ret = _ret(request, pk, "PAN")
        held = deductor.profile(ret.tan, ret.fy)
        return reply({"number": rights.reveal(ret.tan, held.data.get("pan" if what == "deductor" else "p_pan", ""), "PAN of the deductor" if what == "deductor" else "PAN of the responsible person")})
    raise BusinessRuleError("Say which number.")


# ---------------------------------------------------------------- rates, limits, dates and rights

@api_view(["GET"])
def rate_book(request):
    firm = rights.need(request)
    years = returns.years()
    fy = request.query_params.get("fy") or years[0]["fy"]
    if fy not in [y["fy"] for y in years]:
        raise BusinessRuleError("Pick a year.")
    with reading():
        return reply({**ratebook.listed(firm.pk, fy), "years": years, "can": rights.of(request.user)})


@api_view(["POST"])
def add_rate(request, kind: str):
    firm = rights.need(request, "RATES")
    return reply(ratebook.as_json(kind, ratebook.add(kind, firm, request.data, request.user)), status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
def one_rate(request, kind: str, pk: int):
    firm = rights.need(request, "RATES")
    if request.method == "DELETE":
        ratebook.give_back(kind, firm, pk)
        return reply(status=status.HTTP_204_NO_CONTENT)
    return reply(ratebook.as_json(kind, ratebook.change(kind, firm, pk, request.data, request.user)))


@api_view(["POST"])
def confirm_rates(request, kind: str):
    firm = rights.need(request, "RATES")
    ids = request.data.get("ids")
    if not isinstance(ids, list) or not ids:
        raise BusinessRuleError("Say which rows were checked.")
    return reply({"confirmed": ratebook.confirm(kind, firm, ids, request.user)})


@api_view(["GET", "PUT"])
def the_rights(request):
    firm = rights.need(request, "VIEW" if request.method == "GET" else "RATES")
    if request.method == "PUT":
        role, right = request.data.get("role"), request.data.get("right")
        if not rights.can(request.user, "RATES") or request.user.role != "partner" and not request.user.is_superuser:
            raise BusinessRuleError("Only a partner can give rights.", code="no_right", status_code=403)
        if role not in dict(User._meta.get_field("role").choices) or right not in dict(TdsRight.RIGHTS):
            raise BusinessRuleError("Pick a role and a right.")
        row = TdsRight.objects.filter(firm=firm, role=role, right=right).first() or TdsRight(firm=firm, role=role, right=right)
        row.allowed = fields.yes(request.data.get("allowed"))
        row.save()
    held = rights.table(firm.pk)
    return reply({"roles": [{"value": r, "label": label} for r, label in User._meta.get_field("role").choices], "rights": [{"value": r, "label": label} for r, label in TdsRight.RIGHTS],
                  "given": [{"role": role, "right": right} for (role, right), yes in held.items() if yes], "partner": request.user.role == "partner" or request.user.is_superuser})
