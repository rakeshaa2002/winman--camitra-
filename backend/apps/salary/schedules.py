"""
Salary entry routes inside an Employer-N block, and the employer's master fields.

  employer_master  "..." on Employer-N: name, TAN, period, category (government or not), regime payroll used,
                   TDS and professional tax of this employer
  salary_detail    "Salaries, allowances and perquisites": Salary Income, then Allowances, Profit in lieu of salary and
                   Perquisites where they are switched on. Gratuity, car ... open a calculator (calculators.py)
  monthly_table    "Salary as per monthly table": twelve months, feeds a month-wise HRA working
  form16           "Salary: as per Form 16 / Certificate": mirrors Part B so staff read down the PDF and type across
  s89a             "Section 89A - Income from retirement benefit a/c"

Every route writes the same thing: the row's value (taxable salary after s.10 exemptions), so Total salary and the
head total are computed the same way whichever route was used. Exemptions follow the FILING regime at every
recalculation (head_rule), never the regime the employer used.
"""
from __future__ import annotations

from decimal import Decimal

from django.core.exceptions import ValidationError

from apps.computation.picker_catalogue import label
from apps.computation.schedule_registry import (
    MONTHS, ZERO, Schedule, amount, boolean, date, get, in_col, in_detail, kind, line, number, pick, register, select, shown_if, text,
    to_decimal, with_default,
)
from apps.core.validators import is_valid_pan, is_valid_tan

from . import calculators  # noqa: F401  registers the level 3 calculators
from . import services as calc

EMPLOYER_CATEGORIES = [["other", "Others (private sector)"], ["government", "Central Government"], ["state", "State Government"],
                       ["psu", "PSU / local authority / statutory body"], ["pensioner_cg", "Pensioner: Central Government"],
                       ["pensioner_sg", "Pensioner: State Government"], ["pensioner_psu", "Pensioner: PSU"], ["pensioner", "Pensioner: others"]]
REGIME_OPTIONS = [["", "Not known"], ["new", "New regime (115BAC)"], ["old", "Old regime (opted out)"]]

# Form 16 Part B exemption lines -> head_rule section that decides if it survives the filing regime
F16_EXEMPTIONS = {
    "lta": "10(5)", "gratuity": "10(10)", "commuted_pension": "10(10A)", "leave": "10(10AA)", "hra": "10(13A)",
    "duty": "10(14)(i)-conveyance", "duty_other": "10(14)(i)-helper", "children": "10(14)(ii)-children",
    "transport": "10(14)(ii)-transport-disabled", "retrenchment": "10(10B)", "vrs": "10(10C)", "other": "other",
}


def _set_linked(row, key: str, value: Decimal | None, source: str):
    """A box left empty clears the row only where a person saw the figure and emptied it. A document without it says nothing."""
    from apps.computation.services import set_row_value
    if value is None and source != "MANUAL":
        return
    set_row_value(row.computation, key, row.parent_row if row.sheet_node.key != "employer" else row, value, source)


def _hra(ctx, months):
    if not ctx.allowed("10(13A)"):
        return ZERO, [], "HRA exemption is not available under the new regime"
    total, working = calc.hra_exemption(months, ctx.param("hra_metro_pct"), ctx.param("hra_nonmetro_pct"),
                                        ctx.param("hra_rent_excess_pct"))
    return total, working, ""


@register
class EmployerMaster(Schedule):
    code = "employer_master"
    title = "Employer details"
    block_master = True

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "Employer", "fields": [
                text("name", "Name of the employer"), text("tan", "TAN"), text("address", "Address"),
                date("period_from", "Employed from"), date("period_to", "Employed to"),
                select("employer_category", "Category of employer", EMPLOYER_CATEGORIES,
                       "Decides gratuity, leave encashment, commuted pension and 80CCD(2) rules"),
                select("employer_regime", "Regime used by payroll (Form 16)", REGIME_OPTIONS,
                       "Recorded only. The return's regime is chosen by the CA on the sheet."),
            ]},
            {"title": "Taxes for this employer", "fields": [
                amount("tds_salary", "Tax deducted at source on salary (Form 16 Part A)"),
                amount("pt_paid", "Professional tax (tax on employment) paid"),
            ]},
        ]}

    def clean(self, data):
        out = super().clean(data)
        out["tan"] = out["tan"].upper()
        if out["tan"] and not is_valid_tan(out["tan"]):
            raise ValidationError("TAN must be 4 letters, 5 digits, 1 letter (e.g. BLRA12345B).")
        if out["period_from"] and out["period_to"] and out["period_to"] < out["period_from"]:
            raise ValidationError("Employment 'to' date is before the 'from' date.")
        return out

    def linked(self, data):
        return {"tds_salary": "tds_salary", "pt_paid": "pt_employer"}

    def apply(self, row, data, outputs, user_source="MANUAL"):
        meta = self.to_json({k: v for k, v in data.items() if k not in ("tds_salary", "pt_paid")})
        row.meta = {**row.meta, **meta}
        row.save()
        _set_linked(row, "tds_salary", data["tds_salary"] or None, user_source)
        _set_linked(row, "pt_employer", data["pt_paid"] or None, user_source)

    def inline(self, meta):
        return f"({meta['tan']})" if meta.get("tan") else ""

    def instance_name(self, data):
        return str(data.get("name") or "").strip()


# Allowances: head_rule section that exempts them (None = fully taxable)
ALLOWANCE_SECTION = {
    "academic": "10(14)(i)-academic", "children": "10(14)(ii)-children", "conveyance": "10(14)(i)-conveyance",
    "daily": "10(14)(i)-daily", "helper": "10(14)(i)-helper", "hostel": "10(14)(ii)-hostel", "tour": "10(14)(i)-tour",
    "uniform": "10(14)(i)-uniform",
}
TRANSPORT_SECTION = {"disabled": "10(14)(ii)-transport-disabled", "transport_business": "10(14)(ii)-transport-employee", "none": None}
PROFIT_SECTION = {"retrenchment": "10(10B)", "vrs": "10(10C)"}
S10_SECTION = {**PROFIT_SECTION, "special_10_14": "10(14)(i)-conveyance"}
EXEMPT_PERQ_SECTION = {"abroad": "10(7)", "tax_paid": "10(10CC)", "other": None}
CALCULATED = {"commuted_pension", "gratuity", "hra", "leave_encashment", "lta"}  # section 10 rows with a calculator
NOT_SALARY_FOR_RULE_3 = ("arrears", "da_other")  # allowances that are not "salary" for the value of accommodation

RECEIVED = [["received", "Received"], ["exempt", "Exempt"], ["taxable", "Taxable"], ["section", "Exemption Section", "text"]]
VALUE = [["value", "Value"], ["recovered", "Recovered"], ["net", "Net value"]]


@register
class SalaryDetail(Schedule):
    """Four groups on one form. Salary Income is always there; Allowances, Profit in lieu of salary and Perquisites are
    switched on when there is something to enter. The first three have the columns received | exempt | taxable |
    exemption section; perquisites have value | recovered | net value, less the exempt ones. The section is looked up
    from the row that was picked: nobody types a section code.

    "Exempt under section 10" holds rows of an earlier version of this form that cannot be moved to a group without a
    person looking at them: their receipt was entered in some other row."""
    code = "salary_detail"
    title = "Salaries, allowances and perquisites"

    def schema(self, ctx=None):
        got = lambda name="amount": in_col(amount(name, "Received"), "received")
        plain, spent = kind(got("received")), kind(got("received"), amount("spent", "Actually spent"), section="allowance_duty")
        worked = lambda code, section: kind(in_detail(got("received")), sub=code, section=section)
        perq = kind(text("description", "Details"), in_col(amount("value", "Value")), in_col(amount("recovered", "Recovered from the employee")))
        per_child = kind(got("received"), number("children", "Children"), with_default(number("months", "Months"), 12), section="allowance_personal")
        in_gross = boolean("in_gross", "Received amount is already entered above", "Tick if it is included in a group above")
        exempt_perq = kind(text("description", "Details"), in_col(amount("amount", "Amount")))
        total = lambda key, label: {"key": key, "label": label, "style": "total"}
        return {"title": self.title, "sections": [
            {"title": "Salary Income", "picker": pick("s17_1", "salary_detail.s17_1", {
                **{k: kind(got()) for k in ("basic", "da", "advance_salary", "commission_turnover", "commission", "rule_11", "nps_employer",
                                            "fees", "leave_salary", "annuity_pension", "gratuity_taxable")},
                "commutation": worked("calc_pension", "commuted_pension"),
                "gratuity": worked("calc_gratuity", "gratuity"),
                "leave_retirement": worked("calc_leave", "leave_encashment"),
                "unsplit": kind(text("note", "Still to be entered"), got()),
                "rule_6": kind(amount("contribution", "Employer's contribution to recognised PF for the year", "Above {p:pf_employer_exempt_pct}% of salary is deemed income"),
                               amount("interest", "Interest credited"), number("rate", "Rate of interest (%)", "Interest above {p:pf_interest_exempt_rate}% is deemed income")),
            }, RECEIVED, repeats=(), fixed=("basic", "da")), "foot": [total("s17_1", "Total")]},
            {"title": "Allowances", "toggle": "allowances_on", "picker": pick("allowances", "salary_detail.allowances", {
                 **{k: spent for k in ("academic", "conveyance", "daily", "helper", "tour", "uniform")},
                 **{k: plain for k in ("arrears", "bonus", "da_other", "entertainment", "family", "medical", "unsplit")},
                 **{k: per_child for k in ("children", "hostel")},
                 "hra": kind(got("received"), shown_if(amount("rent_paid", "Rent paid"), "received"),
                             shown_if(select("city", "City", [["other", "Other city ({p:hra_nonmetro_pct}%)"], ["metro", "Metro ({p:hra_metro_pct}%)"]],
                                             "Metro: {t:hra_metro_cities}"), "received"),
                             shown_if(text("landlord_name", "Landlord name"), "received"),
                             shown_if(text("landlord_pan", "Landlord PAN", "Required when the year's rent is more than Rs {p:rent_landlord_pan_limit}"), "received"),
                             sub="calc_hra_months", section="hra"),
                 "lta": worked("calc_lta", "lta"),
                 "special": kind(text("description", "Description"), got("received")),
                 "transport": kind(got("received"), with_default(number("months", "Months"), 12),
                                   select("employee", "Employee is", [["disabled", "Blind, deaf and dumb or orthopaedically handicapped"],
                                                                      ["transport_business", "Employee of a transport business"], ["none", "Neither (taxable)"]]),
                                   section="allowance_personal"),
             }, RECEIVED, repeats=("special",), seed=("hra",)), "foot": [total("allowances", "Total")]},
            {"title": "Profit in lieu of salary", "toggle": "s17_3_on", "picker": pick("s17_3", "salary_detail.s17_3", {
                **{k: kind(got()) for k in ("compensation", "keyman", "unrecognised_pf", "pre_post", "unsplit")},
                **{k: kind(got(), section=k) for k in ("retrenchment", "vrs")},
            }, RECEIVED, repeats=()), "foot": [total("s17_3", "Total")]},
            {"title": "Perquisites", "toggle": "s17_2_on", "picker": pick("s17_2", "salary_detail.s17_2", {
                **{k: perq for k in ("servants", "education", "utilities", "medical", "other", "unsplit")},
                "accretion": kind(in_col(amount("value", "Taxable accretion - Rule 3B"))),
                "superannuation": kind(amount("contribution", "Employer's contribution for the year")),
                "retirement_excess": kind(amount("pf", "Employer PF", "Blank = taken from the Rule 6 row"),
                                          amount("nps", "Employer NPS", "Blank = taken from Salary Income"),
                                          amount("superannuation", "Employer superannuation"), by_itself=True),
                "esop": kind(sub="calc_esop"), "loan": kind(sub="calc_loan"), "car": kind(sub="calc_car"),
                "accommodation": kind(sub="calc_accommodation"),
            }, VALUE, repeats=("accommodation", "car", "esop", "loan", "other")), "foot": [total("s17_2", "Total")]},
            {"title": "Less: Exempt Perquisites", "under": "s17_2_on", "picker": pick("exempt_perqs", "salary_detail.exempt_perqs", {
                k: exempt_perq for k in EXEMPT_PERQ_SECTION}, repeats=("other",)), "foot": [total("taxable_perqs", "Taxable Perquisites")]},
            {"title": "Exempt under section 10 (entered earlier)", "legacy": True,
             "note": "Entered in an earlier version of this form. The receipt is in one of the rows above; only the exemption is worked out here.",
             "picker": pick("s10", "salary_detail.s10", {
                 **{k: kind(in_gross, sub=c) for k, c in (("commuted_pension", "calc_pension"), ("gratuity", "calc_gratuity"), ("hra", "calc_hra"),
                                                          ("leave_encashment", "calc_leave"), ("lta", "calc_lta"))},
                 **{k: kind(amount("received", "Compensation received"), with_default(in_gross, True)) for k in PROFIT_SECTION},
                 "special_10_14": kind(text("description", "Allowance"), amount("received", "Received"), amount("spent", "Actually spent"),
                                       with_default(in_gross, True)),
             }, RECEIVED[:3], repeats=("special_10_14",))},
            {"title": "Total", "columns": [["amount", "Amount"]], "foot": [
                {"key": "carried_allowances", "label": "Allowances"}, total("taxable", "Total Taxable amount")]},
        ]}

    # ---- what earlier versions of this form saved
    def upgrade(self, data):
        return self._regroup(self._from_boxes(data))

    @staticmethod
    def _from_boxes(data):
        """Version 1 was one long list of boxes."""
        if not any(k in data for k in ("basic", "hra", "da_retirement", "acc_kind", "perquisites", "other_components")):
            return data
        has = lambda *keys: any(to_decimal(data.get(k)) != 0 for k in keys)
        out = {"s17_1": [], "allowances": [], "s17_2": [], "s17_3": [], "s10": []}
        for new, old in (("basic", "basic"), ("da", "da"), ("bonus", "bonus"), ("commission", "commission"), ("commission_turnover", "commission_turnover"),
                         ("advance_salary", "advance_salary"), ("arrears", "arrears"), ("leave_salary", "leave_salary"), ("fees", "fees"),
                         ("annuity_pension", "annuity_pension")):
            if has(old):
                out["s17_1"].append({"kind": new, "amount": data[old], **({"retirement": data.get("da_retirement", True)} if new == "da" else {})})
        if has("pf_employer"):
            out["s17_1"].append({"kind": "pf_employer", "contribution": data["pf_employer"]})
        if has("pf_interest"):
            out["s17_1"].append({"kind": "pf_interest", "interest": data["pf_interest"], "rate": data.get("pf_interest_rate")})
        out["s17_1"] += [{"kind": "other", "description": o.get("description", ""), "amount": o.get("amount")} for o in data.get("other_components") or []]
        grid = data.get("hra") or []
        if any(to_decimal(g.get("hra_received")) or to_decimal(g.get("rent_paid")) for g in grid):
            salary = lambda g: str(sum((to_decimal(g.get(k)) for k in ("basic", "da", "commission_turnover")), ZERO))
            out["allowances"].append({"kind": "hra", "detail": {
                "months": [{"salary": salary(g), "rent_paid": g.get("rent_paid"), "city": g.get("city"), "hra_received": g.get("hra_received")} for g in grid],
                "landlord_name": data.get("landlord_name"), "landlord_pan": data.get("landlord_pan")}})
        for a in data.get("allowances") or []:
            k, months = a.get("kind"), a.get("months") if to_decimal(a.get("months")) else 12
            if k == "lta":
                out["allowances"].append({"kind": "lta", "detail": {"received": a.get("received"), "cost": a.get("spent")}})
            elif k in ("retrenchment", "vrs"):
                out["s10"].append({"kind": k, "received": a.get("received"), "in_gross": True})
            elif k in ("transport_disabled", "transport_employee"):
                out["allowances"].append({"kind": "transport", "received": a.get("received"), "months": months,
                                          "employee": "disabled" if k == "transport_disabled" else "transport_business"})
            else:
                out["allowances"].append({**a, "months": months})
        if has("gratuity_received"):
            out["s10"].append({"kind": "gratuity", "detail": {
                "received": data["gratuity_received"], "covered": data.get("gratuity_covered", True), "last_drawn": data.get("gratuity_last_drawn"),
                "average": data.get("gratuity_avg_10m"), "years": data.get("service_years"), "months": data.get("service_months"),
                "earlier": data.get("gratuity_exempt_earlier")}})
        if has("leave_encashment_received"):
            out["s10"].append({"kind": "leave_encashment", "detail": {
                "received": data["leave_encashment_received"], "average": data.get("leave_avg_10m"), "years": data.get("service_years"),
                "credit": data.get("leave_credit_per_year") or 0, "availed": data.get("leave_availed"), "earlier": data.get("leave_exempt_earlier")}})
        if has("commuted_received"):
            out["s10"].append({"kind": "commuted_pension", "detail": {"received": data["commuted_received"], "pct": data.get("commuted_pct")}})
        if data.get("acc_kind") not in (None, "", "none"):
            out["s17_2"].append({"kind": "accommodation", "detail": {
                "kind": data["acc_kind"], "population": data.get("acc_population"), "months": data.get("acc_months"),
                **{k: data.get(f"acc_{k}") for k in ("salary", "lease_rent", "licence_fee", "recovered", "furniture_cost", "furniture_hire")}}})
        if has("esop_shares"):
            out["s17_2"].append({"kind": "esop", "detail": {"fmv": data.get("esop_fmv"), "price": data.get("esop_price"), "shares": data.get("esop_shares")}})
        if has("loan_principal"):
            out["s17_2"].append({"kind": "loan", "detail": {
                "principal": data["loan_principal"], "sbi_rate": data.get("loan_sbi_rate"), "charged_rate": data.get("loan_charged_rate"),
                "months": data.get("loan_months") if has("loan_months") else 12, "aggregate": data.get("loan_aggregate"), "medical": data.get("loan_medical")}})
        if has("nps_employer", "superannuation_employer"):
            out["s17_2"].append({"kind": "retirement_excess", "nps": data.get("nps_employer"), "superannuation": data.get("superannuation_employer")})
        if has("accretion_17_2_viia"):
            out["s17_2"].append({"kind": "accretion", "value": data["accretion_17_2_viia"]})
        for p in data.get("perquisites") or []:
            if p.get("kind") == "car":
                out["s17_2"].append({"kind": "car", "detail": {"basis": "given", "given_value": p.get("value"), "recovered": p.get("recovered")}})
            else:
                out["s17_2"].append(dict(p))
        out["s17_3"] = [{"kind": k, "amount": data[k]} for k in ("compensation", "unrecognised_pf", "keyman", "pre_post") if has(k)]
        return out

    @staticmethod
    def _regroup(data):
        """Version 2 had the blocks 17(1), allowances, 17(2), 17(3) and "exempt u/s 10". The same figures, in the four
        groups of the present form; what cannot be moved safely stays in s10."""
        if not any(data.get(k) for k in ("s17_1", "allowances", "s17_3", "s10")):
            return data
        old = {k: [dict(i or {}) for i in data.get(k) or []] for k in ("s17_1", "allowances", "s17_3", "s10")}
        salary, allowances, profits, s10 = [], old["allowances"], old["s17_3"], []
        has = lambda rows, k: any(i.get("kind") == k for i in rows)
        same = lambda a, b: to_decimal(a) == to_decimal(b)

        pf = {}
        for i in old["s17_1"]:
            k = i.get("kind")
            if k in ("pf_employer", "pf_interest"):
                pf.update({f: i.get(f) for f in ("contribution", "interest", "rate") if i.get(f) not in (None, "")})
            elif k == "da" and i.get("retirement") in (False, "false"):
                allowances.append({"kind": "da_other", "received": i.get("amount")})
            elif k in ("arrears", "bonus"):
                allowances.append({"kind": k, "received": i.get("amount")})
            elif k == "other":
                allowances.append({"kind": "special", "description": i.get("description", ""), "received": i.get("amount")})
            else:
                salary.append(i)
        if pf:
            salary.append({"kind": "rule_6", **pf})

        group_1 = {"gratuity": "gratuity", "commuted_pension": "commutation", "leave_encashment": "leave_retirement"}
        for i in old["s10"]:
            k, detail = i.get("kind"), i.get("detail") or {}
            in_gross = i.get("in_gross", k in S10_SECTION) not in (False, "false")
            if not in_gross and k in group_1 and not has(salary, group_1[k]):
                salary.append({"kind": group_1[k], "detail": detail})
            elif not in_gross and k in ("hra", "lta") and not has(allowances, k):
                allowances.append({"kind": k, "detail": detail})
            elif not in_gross and k in PROFIT_SECTION and not has(profits, k):
                profits.append({"kind": k, "amount": i.get("received")})
            elif in_gross and k in PROFIT_SECTION and not has(profits, k) and any(
                    p.get("kind") == "compensation" and same(p.get("amount"), i.get("received")) for p in profits):
                next(p for p in profits if p.get("kind") == "compensation").update(kind=k)
            elif in_gross and k == "gratuity" and not has(salary, "gratuity") and any(
                    s.get("kind") == "gratuity_taxable" and same(s.get("amount"), detail.get("received")) for s in salary):
                salary = [s for s in salary if s.get("kind") != "gratuity_taxable"] + [{"kind": "gratuity", "detail": detail}]
            else:
                s10.append(i)
        for i in allowances:
            if i.get("kind") == "hra":  # the landlord is asked for on the row itself
                for f in ("landlord_name", "landlord_pan"):
                    i[f] = i.get(f) or (i.get("detail") or {}).get(f) or ""
        return {**data, "s17_1": salary, "allowances": allowances, "s17_3": profits, "s10": s10}

    def clean(self, data):
        out = super().clean(data)
        for i in out["allowances"]:
            if i["kind"] != "hra":
                continue
            i["landlord_pan"] = i["landlord_pan"].upper()
            if i["landlord_pan"] and not is_valid_pan(i["landlord_pan"]):
                raise ValidationError("Landlord PAN is not in the PAN format (5 letters, 4 digits, 1 letter).")
            months = i["detail"]["months"]
            if calculators.filled(months):  # the month-by-month table, where there is one, is what counts
                i["received"], i["rent_paid"] = (sum((m[k] for m in months), ZERO) for k in ("hra_received", "rent_paid"))
        for k, name in (("hra", "House rent allowance"), ("lta", "Leave travel concession")):
            if any(i["kind"] == k for i in out["allowances"]) and any(i["kind"] == k and not i["in_gross"] for i in out["s10"]):
                raise ValidationError(f"{name} is entered both under Allowances and under section 10, so it would be counted twice. "
                                      "Keep one, or tick 'already entered above' on the section 10 row.")
        return out

    def compute(self, d, ctx):
        L: list[dict] = []
        names = ("s17_1", "allowances", "s17_3", "s17_2", "exempt_perqs", "s10")
        res = {name: [{} for _ in d[name]] for name in names}
        ex_lines: list[dict] = []
        hra = {"received": ZERO, "exempt": ZERO, "months": [], "rent": ZERO, "pan": "", "metro": False}
        amount_of = lambda *kinds: sum((i["amount"] for i in d["s17_1"] if i["kind"] in kinds), ZERO)
        title = lambda slot, i: label(f"salary_detail.{slot}", i["kind"]) + (f": {i['description']}" if i.get("description") else "")
        kinds = {s["picker"]["name"]: s["picker"]["kinds"] for s in self._pickers()}
        basic, da = amount_of("basic"), amount_of("da")
        ctx.extra = {
            "hra_salary": basic + da + amount_of("commission_turnover"),
            "gratuity_received": amount_of("gratuity_taxable") > 0 or any(i["kind"] == "gratuity" and i["detail"]["received"] > 0 for i in d["s17_1"] + d["s10"]),
        }

        def exempt_part(slot, i, r, section, received, **facts):
            """An exemption worked out from the row itself: (exempt, note)."""
            if not section:
                return ZERO, "fully taxable"
            exempt = ctx.capped(section, received, received=received, **facts)
            return exempt, "" if ctx.allowed(section) else "not allowed under the new regime: fully taxable"

        def calculated(slot, i, r):
            calculator = get(kinds[slot][i["kind"]]["sub"])
            sub = calculator.compute({**i["detail"], **{k: i[k] for k in ("received", "rent_paid", "city", "landlord_pan") if k in i}}, ctx)
            r["sub"] = sub
            if i["kind"] == "hra":
                if not i.get("in_gross"):
                    hra["received"] += sub["received"]
                hra["exempt"] += sub["exempt"]
                hra["months"] += sub["hra_months"]
                hra["rent"] += sub["rent_paid"]
                hra["pan"] = hra["pan"] or sub["landlord_pan"]
                hra["metro"] = sub.get("metro") or any(m["metro"] for m in sub["hra_months"])
                r.update({k: sub[k] for k in ("block", "given") if sub.get(k)})
            hint = "nothing exempt so far: '…' has the working" if sub["received"] and not sub["exempt"] else ""
            return calculator.section, sub["received"], sub["exempt"], sub["note"] or hint

        def settle(slot, i, r, section, received, exempt, note, row_section=""):
            r.update(received=received, exempt=exempt, taxable=received - exempt, note=note)
            if section and received:
                ex_lines.append({"section": section, "label": title(slot, i), "amount": exempt, "note": note})
            key = kinds[slot][i["kind"]]["section"]
            r["section"] = f"{{s:{key}}}" if key else ""
            return received, exempt

        def group(slot, heading, row):
            """Every row of a group through row(i, r) -> (section, received, exempt, note); returns the totals."""
            got = free = ZERO
            if d[slot]:
                L.append(line(heading, None, "sub"))
            for i, r in zip(d[slot], res[slot]):
                rec, ex = settle(slot, i, r, *row(i, r))
                got, free = got + rec, free + ex
                if rec or i["kind"] not in ("basic", "da"):
                    L.append(line(title(slot, i), rec, note=r["note"] if not r.get("sub") else ""))
            return got, free

        # ---- Salary Income
        pf = {"employer": ZERO}

        def salary_row(i, r):
            if "detail" in i:
                return calculated("s17_1", i, r)
            if i["kind"] == "rule_6":
                pf["employer"] = i["contribution"]
                room = (basic + da) * ctx.param("pf_employer_exempt_pct") / 100
                free = ctx.param("pf_interest_exempt_rate")
                deemed = max(ZERO, i["contribution"] - room) + calc.pf_interest_excess(i["interest"], i["rate"], free)
                note = (f"contribution {i['contribution']:,.0f}, of which {min(i['contribution'], room):,.0f} is within "
                        f"{ctx.param('pf_employer_exempt_pct').normalize():f}% of salary; interest above {free.normalize():f}%")
                return None, deemed, ZERO, note
            note = "taxable here; the deduction u/s 80CCD(2) in Chapter VI-A reads it from this row" if i["kind"] == "nps_employer" and i["amount"] else ""
            return None, i["amount"], ZERO, note

        s1_got, s1_free = group("s17_1", "Salary Income", salary_row)

        # ---- Allowances
        def allowance_row(i, r):
            if "detail" in i:
                return calculated("allowances", i, r)
            section = TRANSPORT_SECTION[i["employee"]] if i["kind"] == "transport" else ALLOWANCE_SECTION.get(i["kind"])
            exempt, note = exempt_part("allowances", i, r, section, i["received"], spent=i.get("spent", ZERO), months=i.get("months", ZERO) or 12,
                                       children=i.get("children", ZERO))
            if i["kind"] == "arrears" and i["received"]:
                note = "relief u/s 89 may be available: see 'Relief u/s 89 to 91' on the sheet"
            elif i["kind"] == "entertainment" and i["received"]:
                note = "the deduction u/s 16(ii), for government employees, is on the sheet"
            return section, i["received"], exempt, note

        al_got, al_free = group("allowances", "Allowances", allowance_row)

        # ---- Profit in lieu of salary
        def profit_row(i, r):
            section = PROFIT_SECTION.get(i["kind"])
            return (section, i["amount"], *(exempt_part("s17_3", i, r, section, i["amount"]) if section else (ZERO, "")))

        p_got, p_free = group("s17_3", "Profit in lieu of salary", profit_row)

        # ---- exempt u/s 10, entered in an earlier version
        def s10_row(i, r):
            if i["kind"] in CALCULATED:
                return calculated("s10", i, r)
            exempt, note = exempt_part("s10", i, r, S10_SECTION[i["kind"]], i["received"], spent=i.get("spent", ZERO))
            return S10_SECTION[i["kind"]], i["received"], exempt, note

        s10_got = s10_free = ZERO
        for i, r in zip(d["s10"], res["s10"]):
            rec, ex = settle("s10", i, r, *s10_row(i, r))
            if not i["in_gross"]:
                s10_got += rec
                L.append(line(title("s10", i), rec, note="received"))
            s10_free += ex
        s17_1 = s1_got + al_got + s10_got
        L.append(line("Salary u/s 17(1)", s17_1, "computed"))

        # ---- Perquisites
        rule_3 = [r for i, r in zip(d["allowances"], res["allowances"]) if i["kind"] not in NOT_SALARY_FOR_RULE_3]
        ctx.extra["accommodation_salary"] = basic + da + amount_of("commission", "commission_turnover", "fees") + sum((r["taxable"] for r in rule_3), ZERO)
        room = ctx.param("retirement_contrib_limit")
        excess_row = next((i for i in d["s17_2"] if i["kind"] == "retirement_excess"), {})
        pf_all = excess_row.get("pf") or pf["employer"]
        nps = excess_row.get("nps") or amount_of("nps_employer")
        superann = excess_row.get("superannuation", ZERO) + sum((i["contribution"] for i in d["s17_2"] if i["kind"] == "superannuation"), ZERO)
        excess_left = calc.retirement_contribution_excess(pf_all, nps, superann, room)
        value_all = back_all = s17_2 = ZERO
        if d["s17_2"] or excess_left:
            L.append(line("Perquisites", None, "sub"))
        for i, r in zip(d["s17_2"], res["s17_2"]):
            note, back = "", ZERO
            if i["kind"] in ("retirement_excess", "superannuation"):
                # one limit for PF + NPS + superannuation together, so the excess is charged once
                net = value = excess_left if i["kind"] == "retirement_excess" or not excess_row else ZERO
                excess_left -= net
                note = f"PF {pf_all:,.0f} + NPS {nps:,.0f} + superannuation {superann:,.0f}; limit {room:,.0f} for all three"
                if i["kind"] == "superannuation":
                    note += " (it replaced the separate limit for superannuation from A.Y. 2021-22)"
            elif i["kind"] == "accretion":
                net = value = i["value"]
            elif "detail" in i:
                calculator = get(kinds["s17_2"][i["kind"]]["sub"])
                r["sub"] = calculator.compute(i["detail"], ctx)
                net, value = r["sub"]["total"], calculator.compute({**i["detail"], "recovered": ZERO}, ctx)["total"]
                back = i["detail"].get("recovered", ZERO) if value else ZERO
            else:
                value, back = i["value"], i["recovered"]
                net = max(ZERO, value - back)
            r.update(value=value, recovered=back, net=net, note=note)
            value_all, back_all, s17_2 = value_all + value, back_all + back, s17_2 + net
            L.append(line(title("s17_2", i), net, note=note))
        if excess_left:
            value_all, s17_2 = value_all + excess_left, s17_2 + excess_left
            L.append(line(label("salary_detail.s17_2", "retirement_excess"), excess_left))
        if s17_2:
            L.append(line("Perquisites u/s 17(2)", s17_2, "computed"))
        perq_free, left = ZERO, s17_2
        for i, r in zip(d["exempt_perqs"], res["exempt_perqs"]):
            section = EXEMPT_PERQ_SECTION[i["kind"]]
            allowed = min(i["amount"], left) if not section or ctx.allowed(section) else ZERO
            note = f"entered {i['amount']:,.0f}; exempt only up to the value of the perquisites" if allowed < i["amount"] else ""
            r.update(amount=allowed, note=note)
            perq_free, left = perq_free + allowed, left - allowed
            ex_lines.append({"section": section or "other", "label": title("exempt_perqs", i), "amount": allowed, "note": note})

        gross = s17_1 + s17_2 + p_got
        exemptions = min(s1_free + al_free + p_free + s10_free + perq_free, max(gross, ZERO))
        L.append(line("Gross salary", gross, "total"))
        L.append(line("Less: exempt u/s 10", exemptions, "sub"))
        L += [line(e["label"], e["amount"], note=e["note"]) for e in ex_lines]
        total = gross - exemptions
        L.append(line("Taxable salary (to the sheet)", total, "total"))
        row = lambda got, free: {"received": got, "exempt": free, "taxable": got - free}
        return {
            "total": total, "lines": L, "items": res, "gross": gross, "exemptions": exemptions, "s17_1": s17_1, "s17_2": s17_2, "s17_3": p_got,
            "basic": basic, "basic_da": basic + da, "hra_received": hra["received"], "hra_exempt": hra["exempt"], "hra_months": hra["months"],
            "metro": hra["metro"], "rent_paid": hra["rent"], "landlord_pan": hra["pan"], "nps_employer": amount_of("nps_employer"), "exemption_lines": ex_lines,
            "receipts": self.receipts(d, res),
            "unsplit": sum((i.get("amount", i.get("received", i.get("value", ZERO))) for k in ("s17_1", "allowances", "s17_2", "s17_3") for i in d[k] if i["kind"] == "unsplit"), ZERO),
            "unsplit_note": next((i["note"] for i in d["s17_1"] if i["kind"] == "unsplit"), ""),
            "running": {"gross": gross, "exemptions": exemptions, "net": total},
            "foot": {
                "s17_1": row(s1_got, s1_free), "allowances": row(al_got, al_free), "s17_3": row(p_got, p_free),
                "s17_2": {"value": value_all, "recovered": back_all, "net": s17_2}, "taxable_perqs": {"amount": s17_2 - perq_free},
                "carried_allowances": {"amount": al_got - al_free}, "taxable": {"amount": total},
            },
        }

    @staticmethod
    def receipts(d, res) -> dict:
        """{row type: what is taxable and exempt of it}: relief u/s 89 (relief89.py) is on the taxable part of some of them."""
        out: dict[str, dict] = {}
        for slot in ("s17_1", "allowances", "s17_3", "s10"):
            for i, r in zip(d[slot], res[slot]):
                at = out.setdefault(i["kind"], {"taxable": ZERO, "exempt": ZERO, "years": ZERO})
                at["taxable"] += -r["exempt"] if i.get("in_gross") else r["taxable"]  # in_gross: another row has the amount itself
                at["exempt"] += r["exempt"]
                at["years"] = max(at["years"], i.get("detail", {}).get("years", ZERO))  # of service, on a gratuity
        return out

    def apply(self, row, data, outputs, user_source="MANUAL"):
        """Entertainment allowance is taxed here and deducted u/s 16(ii) on the sheet: the amount goes to that row."""
        got = next((i["received"] for i in data["allowances"] if i["kind"] == "entertainment"), None)
        if got is not None:
            _set_linked(row, "ent_allowance", got or None, user_source)

    def row_missing(self, slot, item, k):
        if item["kind"] == "unsplit":
            return ""  # has an error of its own until the row is gone
        if not item.get("received", item.get("value", item.get("amount", ZERO))) and item["kind"] not in ("rule_6", "superannuation"):
            return "no amount is entered"
        if item["kind"] in ("children", "hostel") and not item["children"]:
            return "the number of children is not entered, so nothing is exempt"
        if item["kind"] == "rule_6" and item["interest"] and not item["rate"]:
            return "the rate of interest is not entered"
        return super().row_missing(slot, item, k)

    def _pickers(self):
        return [s for s in self.schema()["sections"] if "picker" in s]


@register
class MonthlyTable(Schedule):
    code = "monthly_table"
    title = "Salary as per monthly table"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [
            {"title": "Months (April to March)", "note": "Paste 12 rows from Excel. Gross and the HRA working are computed by the server.",
             "grid": {"name": "months", "rows": MONTHS, "columns": [
                 amount("basic", "Basic"), amount("da", "DA"), amount("hra", "HRA"), amount("other_allowances", "Other allowances"),
                 amount("perquisites", "Perquisites"), amount("pf_deducted", "PF deducted"), amount("professional_tax", "Prof. tax"),
                 amount("tds", "TDS"), amount("rent_paid", "Rent paid"), text("city", "City"), amount("nps_employer", "Employer's NPS"),
             ]}},
            {"title": "Details", "fields": [
                boolean("da_retirement", "DA forms part of retirement benefits"),
                text("landlord_name", "Landlord name"), text("landlord_pan", "Landlord PAN"),
            ]},
        ]}

    def defaults(self):
        return {"da_retirement": True}

    def clean(self, data):
        out = super().clean(data)
        if out["landlord_pan"]:
            out["landlord_pan"] = out["landlord_pan"].upper()
            if not is_valid_pan(out["landlord_pan"]):
                raise ValidationError("Landlord PAN is not in the PAN format.")
        return out

    def compute(self, d, ctx):
        rows = d["months"]
        month_gross = [r["basic"] + r["da"] + r["hra"] + r["other_allowances"] + r["perquisites"] + r["nps_employer"] for r in rows]
        gross = sum(month_gross, ZERO)
        hra_grid = [{"hra_received": r["hra"], "rent_paid": r["rent_paid"], "city": r["city"]} for r in rows]
        metro_list = ctx.param_text("hra_metro_cities")
        months = [calc.HraMonth(m, r["basic"] + (r["da"] if d["da_retirement"] else ZERO), r["hra"], r["rent_paid"],
                                calc.is_metro(r["city"], metro_list)) for m, r in zip(MONTHS, rows)]
        hra_received = sum((r["hra"] for r in rows), ZERO)
        hra_exempt, working, note = _hra(ctx, months) if hra_received else (ZERO, [], "")
        tot = lambda k: sum((r[k] for r in rows), ZERO)
        total = gross - hra_exempt
        basic_da = tot("basic") + (tot("da") if d["da_retirement"] else ZERO)
        lines = [line(f"{m}", g) for m, g in zip(MONTHS, month_gross) if g] + [
            line("Gross salary (12 months)", gross, "sub"),
            line("Less: HRA exempt u/s 10(13A), month-wise", hra_exempt, note=note),
            line("Taxable salary (to the sheet)", total, "total"),
        ]
        del hra_grid
        return {"total": total, "lines": lines, "gross": gross, "exemptions": hra_exempt, "month_gross": month_gross,
                "s17_1": gross - tot("perquisites"), "s17_2": tot("perquisites"), "s17_3": ZERO,
                "basic": tot("basic"), "basic_da": basic_da, "nps_employer": tot("nps_employer"), "hra_received": hra_received, "hra_exempt": hra_exempt,
                "hra_months": working, "metro": any(w["metro"] for w in working if w["exempt"]), "rent_paid": tot("rent_paid"), "landlord_pan": d["landlord_pan"],
                "professional_tax": tot("professional_tax"), "tds": tot("tds"), "pf_employee": tot("pf_deducted"),
                "exemption_lines": [{"section": "10(13A)", "label": "House rent allowance", "amount": hra_exempt}] if hra_received else [],
                "running": {"gross": gross, "exemptions": hra_exempt, "net": total}}

    def apply(self, row, data, outputs, user_source="MANUAL"):
        if outputs.get("professional_tax"):
            _set_linked(row, "pt_employer", outputs["professional_tax"], user_source)
        if outputs.get("tds"):
            _set_linked(row, "tds_salary", outputs["tds"], user_source)


@register
class Form16(Schedule):
    """What the certificate says, line for line: Part B has four figures of salary, the exemptions, and nothing else that
    needs a breakup. The rest of the certificate is kept folded below; most of it arrives by import."""
    code = "form16"
    title = "Salary: as per Form 16 / Certificate"

    def schema(self, ctx=None):
        figure = in_col(amount("amount", "Amount"))
        described = kind(text("description", "Description"), figure)
        total = lambda key, label, style="total": {"key": key, "label": label, "style": style}
        return {"title": self.title, "sections": [
            {"title": "Salary details", "picker": pick("salary", "form16.salary", {
                k: kind(figure) for k in ("allowances", "s17_3", "s17_1", "s17_2")}, repeats=()), "foot": [total("gross", "Total")]},
            {"title": "Exemptions", "picker": pick("exemptions", "form16.exemptions", {
                **{k: kind(figure) for k in F16_EXEMPTIONS}, "other": described},
                [["amount", "Amount"], ["exempt", "Exempt in this return"]], repeats=("other",)),
             "foot": [total("exemptions", "Total", "sub"), total("net_salary", "Net salary")]},
            {"title": "Exempt Perquisites", "picker": pick("exempt_perqs", "form16.exempt_perqs", {
                k: described for k in EXEMPT_PERQ_SECTION}, repeats=("other",)), "foot": [total("taxable", "Taxable salary (to the sheet)")]},
            {"title": "House rent allowance: what the return asks", "folded": True,
             "note": "Only where the certificate shows an exemption u/s 10(13A). Form 16 gives the exemption alone; the return also wants how it was worked out.", "fields": [
                amount("hra_received", "House rent allowance received"), amount("rent_paid", "Rent paid"), amount("basic", "Basic salary"),
                amount("da", "Dearness allowance forming part of salary"),
                select("city", "City", [["other", "Other city"], ["metro", "Metro ({t:hra_metro_cities})"]]),
                text("landlord_pan", "Landlord PAN", "Required when the year's rent is more than Rs {p:rent_landlord_pan_limit}")]},
            {"title": "Employer and TDS (Part A)", "folded": True, "fields": [
                text("employer_name", "Name of the employer"), text("tan", "TAN of the employer"), text("employer_address", "Address"),
                date("period_from", "Period with the employer: from"), date("period_to", "to"),
                select("employer_regime", "Regime the employer computed under (Part B: opted out of 115BAC?)", REGIME_OPTIONS),
                amount("tds", "Total tax deducted at source"),
            ]},
            {"title": "Quarterly summary of TDS (Part A)", "folded": True, "table": {"name": "quarters", "columns": [
                select("quarter", "Quarter", [["Q1", "Q1"], ["Q2", "Q2"], ["Q3", "Q3"], ["Q4", "Q4"]]),
                text("receipt", "Receipt number"), amount("paid", "Amount paid / credited"),
                amount("deducted", "Tax deducted"), amount("deposited", "Tax deposited")]}},
            {"title": "Rest of Part B, as on the certificate", "folded": True, "fields": [
                amount("ded_16ia", "4(a) Standard deduction u/s 16(ia) - recorded only; the sheet allows it once at head level"),
                amount("ded_16ii", "4(b) Entertainment allowance u/s 16(ii) [old regime, government employees]"),
                amount("ded_16iii", "4(c) Tax on employment u/s 16(iii)"),
                amount("income_chargeable", "6. Income chargeable under the head 'Salaries'"),
                amount("other_income", "7. Any other income reported by the employee"),
                amount("gross_total_income", "9. Gross total income"),
                amount("via_reported", "11. Deductions under Chapter VI-A (deductible amount)"),
                amount("total_taxable", "12. Total taxable income"),
                amount("tax_on_income", "13. Tax on total income"), amount("rebate", "14. Rebate u/s 87A"),
                amount("surcharge", "15. Surcharge"), amount("cess", "16. Health and education cess"),
                amount("relief_89", "18. Relief u/s 89"),
                amount("nps_employer", "10(f) Employer's contribution to NPS, as included in 17(1)"),
                amount("basic_da", "Basic + DA (for the limits u/s 80CCD)"),
            ]},
        ]}

    def upgrade(self, data):
        """Earlier: three boxes for 17(1), 17(2) and 17(3), and a table of exemptions with a section in each row."""
        boxes = [k for k in ("s17_1", "s17_2", "s17_3") if k in data]
        if boxes:
            data = {**data, "salary": (data.get("salary") or []) + [{"kind": k, "amount": data[k]} for k in boxes if to_decimal(data[k])]}
            for k in boxes:
                del data[k]
        rows = data.get("exemptions") or []
        if any("section" in (r or {}) for r in rows):
            kinds, new = {v: k for k, v in F16_EXEMPTIONS.items()}, []
            for r in rows:
                k = r.get("kind") or kinds.get(r.get("section"), "other")
                words = str(r.get("description") or "").strip()
                twin = next((n for n in new if n["kind"] == k and k != "other"), None)
                if twin:  # two lines of one section are one line now
                    twin["amount"] = str(to_decimal(twin["amount"]) + to_decimal(r.get("amount")))
                else:
                    new.append({"kind": k, "amount": r.get("amount"), **({"description": words} if k == "other" else {})})
            data = {**data, "exemptions": new}
        return data

    def clean(self, data):
        out = super().clean(data)
        out["tan"] = out["tan"].upper()
        if out["tan"] and not is_valid_tan(out["tan"]):
            raise ValidationError("TAN must be 4 letters, 5 digits, 1 letter.")
        return out

    def compute(self, d, ctx):
        part = lambda *kinds: sum((i["amount"] for i in d["salary"] if i["kind"] in kinds), ZERO)
        gross, perquisites = part("allowances", "s17_1", "s17_2", "s17_3"), part("s17_2")
        res = {"salary": [{} for _ in d["salary"]], "exemptions": [], "exempt_perqs": []}
        named = lambda slot, i: label(f"form16.{slot}", i["kind"]) + (f": {i['description']}" if i.get("description") else "")
        ex_lines, exemptions = [], ZERO
        for i in d["exemptions"]:
            section = F16_EXEMPTIONS[i["kind"]]
            ok = ctx.allowed("10(14)(ii)-children" if section == "other" else section)  # an unnamed exemption: old regime only
            exempt = i["amount"] if ok else ZERO
            note = "" if ok else "not allowed under the filing regime"
            exemptions += exempt
            res["exemptions"].append({"exempt": exempt, "note": note})
            ex_lines.append({"section": section, "label": named("exemptions", i), "amount": exempt, "reported": i["amount"], "note": note})
        net, perq_free = gross - exemptions, ZERO
        for i in d["exempt_perqs"]:
            section = EXEMPT_PERQ_SECTION[i["kind"]]
            exempt = min(i["amount"], perquisites - perq_free) if not section or ctx.allowed(section) else ZERO
            note = f"only {exempt:,.0f} is exempt: perquisites u/s 17(2) are {perquisites:,.0f}" if exempt < i["amount"] else ""
            perq_free += exempt
            res["exempt_perqs"].append({"note": note})
            ex_lines.append({"section": section or "other", "label": named("exempt_perqs", i), "amount": exempt, "reported": i["amount"], "note": note})
        total = net - perq_free
        lines = [line("Salary details as per Form 16", gross, "sub"), line("Less: exemptions u/s 10 (filing regime)", exemptions, "sub")]
        lines += [line(f"  {x['label']}", x["amount"], note=x["note"]) for x in ex_lines[:len(d["exemptions"])]]
        lines.append(line("Net salary", net, "computed"))
        if d["exempt_perqs"]:
            lines.append(line("Less: exempt perquisites", perq_free))
        lines.append(line("Taxable salary (to the sheet)", total, "total"))
        if d["income_chargeable"]:
            ours = total - d["ded_16ia"] - d["ded_16ii"] - d["ded_16iii"]
            if ours != d["income_chargeable"]:
                lines.append(line("Check: Form 16 line 6 differs from gross - exemptions - s.16 deductions", d["income_chargeable"] - ours,
                                  note=f"Form 16 shows {d['income_chargeable']:,.0f}"))
        quarters_tds = sum((q["deducted"] for q in d["quarters"]), ZERO)
        return {"total": total, "lines": lines, "items": res, "gross": gross, "exemptions": exemptions + perq_free, "s17_1": part("allowances", "s17_1"),
                "s17_2": perquisites, "s17_3": part("s17_3"), "basic_da": d["basic_da"], "nps_employer": d["nps_employer"], "exemption_lines": ex_lines,
                "hra_exempt": sum((x["amount"] for x in ex_lines if x["section"] == "10(13A)"), ZERO),
                "hra_received": d["hra_received"], "rent_paid": d["rent_paid"], "basic": d["basic"], "hra_basic_da": d["basic"] + d["da"], "metro": d["city"] == "metro", "landlord_pan": d["landlord_pan"].upper(),
                "professional_tax": d["ded_16iii"], "std_deduction_reported": d["ded_16ia"],
                "tds": d["tds"] or quarters_tds, "tan": d["tan"], "employer_regime": d["employer_regime"],
                "running": {"gross": gross, "exemptions": exemptions + perq_free, "net": total},
                "foot": {"gross": {"amount": gross}, "exemptions": {"amount": sum((i["amount"] for i in d["exemptions"]), ZERO), "exempt": exemptions},
                         "net_salary": {"exempt": net}, "taxable": {"amount": total}}}

    def linked(self, data):
        return {"ded_16iii": "pt_employer", "ded_16ii": "ent_allowance", **({} if any(q["deducted"] for q in data["quarters"]) else {"tds": "tds_salary"})}

    def apply(self, row, data, outputs, user_source="F16"):
        block = row.parent_row
        if block is not None:
            meta = dict(block.meta)
            for src, dst in (("employer_name", "name"), ("tan", "tan"), ("employer_address", "address"),
                             ("period_from", "period_from"), ("period_to", "period_to"), ("employer_regime", "employer_regime")):
                if data.get(src):
                    meta[dst] = self.to_json(data[src])
            block.meta = meta
            block.save()
        _set_linked(row, "pt_employer", data["ded_16iii"] or None, user_source)
        _set_linked(row, "ent_allowance", data["ded_16ii"] or None, user_source)
        _set_linked(row, "tds_salary", outputs.get("tds") or None, user_source)
        if data.get("employer_regime"):
            comp = row.computation
            comp.employer_regime = data["employer_regime"]  # recorded; filing_regime is never touched here
            comp.save(update_fields=["employer_regime", "updated_at", "updated_by"])


@register
class Section89A(Schedule):
    code = "s89a"
    title = "Section 89A - Income from retirement benefit account"

    def schema(self, ctx=None):
        return {"title": self.title, "sections": [{"title": "Specified account in a notified country", "fields": [
            select("country", "Country (Notification 24/2022)", [["US", "United States"], ["UK", "United Kingdom"], ["CA", "Canada"]]),
            text("account", "Account details"),
            amount("taxable", "Income taxable in India this year (withdrawn / taxed in that country)"),
        ]}]}

    def compute(self, d, ctx):
        return {"total": d["taxable"], "lines": [line("Income from retirement benefit account u/s 89A", d["taxable"], "total")]}
