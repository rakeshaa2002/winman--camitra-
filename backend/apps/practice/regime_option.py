"""
The option on the tax regime a return relies on. Some regimes hold only because a form was filed for them, some options
bind every later year, and one of them can be given up only once. Which regime needs which form, and whether it is final,
is in the rate table:

  regime_form           the form without which the regime does not hold (115BAA: 10-IC)
  regime_form_business  the same, only with business or professional income (old regime: 10-IEA)
  regime_option_final   1 = the option holds for every later year and cannot be withdrawn
  regime_in_time_only   1 = without business or professional income, only a return filed by its due date can choose the regime

The option goes with the client from year to year through the rollover, where the preparer sees it before it is taken over.
"""
from __future__ import annotations

from apps.core.ay import parse_ay
from apps.core.exceptions import BusinessRuleError
from apps.taxrules.models import REGIMES

from .models import OPTION_STATES, RegimeOption

NAMES = dict(REGIMES)


def of(comp) -> RegimeOption | None:
    return RegimeOption.objects.filter(computation=comp).first()


def final(rules, regime: str) -> bool:
    return rules.has_param(regime, "regime_option_final") and rules.param(regime, "regime_option_final") == 1


def forms_of(rules) -> dict[str, dict]:
    """regime -> {"form", "business_only"}, for the regimes of this status that need a form."""
    out = {}
    for regime in rules.regimes():
        for key, business_only in (("regime_form", False), ("regime_form_business", True)):
            if rules.has_param(regime, key) and rules.param_text(regime, key):
                out[regime] = {"form": rules.param_text(regime, key), "business_only": business_only}
                break
    return out


def form_needed(rules, regime: str, business: bool) -> str:
    need = forms_of(rules).get(regime)
    return need["form"] if need and (business or not need["business_only"]) else ""


def closed(engine, regime: str) -> str:
    """Why the regime can no longer be chosen on this return; blank while it can. A correction of a return that was in time
    keeps the choice made there; one whose original has no date yet is asked for it (FRM004). What an employer keeps of an employee
    for the TDS return is no return: there the choice told to the employer counts, on any day."""
    c, rules = engine.c, engine.rules
    if c.client.employee_of_id or not rules.has_param(regime, "regime_in_time_only") or not rules.param(regime, "regime_in_time_only") or engine.totals.get("business"):
        return ""
    first = engine.filing_date() if c.filing_section in ("139(1)", "139(4)") else c.original_filing_date
    if first is None or first <= engine.due_date():
        return ""
    return f"The due date {engine.due_date():%d-%m-%Y} has passed: without business income, the {NAMES[regime].lower()} can only be chosen in a return filed by then (s.115BAC(6))."


def filed_elsewhere(comp, form: str) -> dict:
    """The form as entered under "Other Forms filed" on the ITR Info screen."""
    from apps.filing.info import answers
    return next((r for r in answers(comp).get("other_forms") or [] if r.get("form") == form), {})


def is_recorded(comp, regime: str, form: str) -> bool:
    option = of(comp)
    return bool(option and option.regime == regime and option.state == "in_force" and option.exercised_on or filed_elsewhere(comp, form).get("on"))


def said(option: RegimeOption) -> str:
    """"Company option (s.115BAA), Form 10-IC of 12-10-2025 for A.Y. 2025-26"."""
    return f"{NAMES[option.regime]}, Form {option.form}" + (f" of {option.exercised_on:%d-%m-%Y}" if option.exercised_on else "") + f" for A.Y. {option.from_ay}"


def assert_allows(comp, regime: str):
    """An option that cannot be withdrawn decides the regime of every later year."""
    from apps.computation.engine import Engine
    from apps.computation.services import rules_for
    option = of(comp)
    if option and option.state == "in_force" and option.regime != regime and final(rules_for(comp.ay, comp.assessee_status), option.regime):
        raise BusinessRuleError(f"{said(option)}: this option cannot be withdrawn, so the regime stays {NAMES[option.regime]}.", code="regime_option")
    if regime != comp.filing_regime:
        engine = Engine(comp, regime=regime)
        engine.run()
        why = closed(engine, regime)
        if why:
            raise BusinessRuleError(why, code="regime_closed")


def record(comp, data: dict | None) -> RegimeOption | None:
    """Writes down the option, or takes it off this return (None)."""
    from apps.computation import services
    services._assert_editable(comp)
    option = of(comp)
    if data is None:
        if option is not None:
            option.delete()
        return None
    rules = services.rules_for(comp.ay, comp.assessee_status)
    forms = forms_of(rules)
    regime = data.get("regime") or ""
    if regime not in forms:
        raise BusinessRuleError("No option by form exists for this regime." if forms else "This status has no option on the regime that needs a form.")
    state = data.get("state") or "in_force"
    if state not in dict(OPTION_STATES):
        raise BusinessRuleError(f"Unknown state '{state}'.")
    if state == "withdrawn" and final(rules, regime):
        raise BusinessRuleError(f"The option for {NAMES[regime]} cannot be withdrawn.")
    ack = str(data.get("ack_no") or "").strip()
    if ack and not (ack.isdigit() and len(ack) <= 20):
        raise BusinessRuleError("The acknowledgement number has digits only.")
    years = {}
    for name, label in (("from_ay", "Assessment year of the option"), ("withdrawn_ay", "Assessment year of the withdrawal")):
        value = str(data.get(name) or "").strip()
        if value:
            try:
                if parse_ay(value) > parse_ay(comp.ay):
                    raise BusinessRuleError(f"{label}: {value} is after the year of this return.")
            except ValueError as exc:
                raise BusinessRuleError(f"{label}: write it like 2026-27.") from exc
        years[name] = value
    if state == "withdrawn" and not years["withdrawn_ay"]:
        raise BusinessRuleError("For which assessment year was the option withdrawn?")
    if option is None:
        option = RegimeOption(computation=comp)
    option.regime, option.state, option.form, option.ack_no = regime, state, forms[regime]["form"], ack
    option.exercised_on = services.parse_date(data.get("exercised_on"), "Date of the form")
    option.from_ay, option.withdrawn_ay = years["from_ay"] or comp.ay, years["withdrawn_ay"] if state == "withdrawn" else ""
    option.save()
    if state == "in_force" and final(rules, regime) and comp.filing_regime != regime:
        comp.filing_regime = regime
        comp.save()
    return option


def copy(source, target):
    option = of(source)
    if option is not None:
        RegimeOption.objects.create(computation=target, **{f: getattr(option, f) for f in ("regime", "state", "form", "exercised_on", "ack_no", "from_ay", "withdrawn_ay")})


def as_json(option: RegimeOption, rules) -> dict:
    return {"regime": option.regime, "regime_label": NAMES[option.regime], "state": option.state, "state_label": option.get_state_display(), "form": option.form,
            "exercised_on": option.exercised_on.isoformat() if option.exercised_on else None, "ack_no": option.ack_no, "from_ay": option.from_ay, "withdrawn_ay": option.withdrawn_ay,
            "final": option.regime in rules.regimes() and final(rules, option.regime)}


def payload(comp, rules) -> dict | None:
    """For the head of the sheet; None where the status has no option that needs a form."""
    forms = forms_of(rules)
    if not forms:
        return None
    option = of(comp)
    return {"choices": [{"regime": r, "label": NAMES[r], "form": f["form"], "business_only": f["business_only"], "final": final(rules, r)} for r, f in forms.items()],
            "option": as_json(option, rules) if option else None}


def earlier(comp) -> tuple | None:
    """(return, option) of the latest earlier year that has one."""
    from apps.computation.models import Computation
    found = RegimeOption.objects.filter(computation__client_id=comp.client_id, computation__ay__lt=comp.ay, computation__superseded_by__isnull=True).select_related("computation").order_by("-computation__ay").first()
    return (found.computation, found) if found else None


def findings(comp, engine):
    """(rule, subject, parameters) of what the option says against this return (documents/validation.py)."""
    rules, regime, option = engine.rules, engine.regime, of(comp)
    if option is not None and option.regime not in rules.regimes():
        option = None  # recorded while the client had another status: this one has no such regime
    business = bool(engine.totals.get("business"))
    form = form_needed(rules, regime, business)
    if closed(engine, regime):
        yield "REG004", f"regime:{regime}", {"why": closed(engine, regime)}
    if form and not is_recorded(comp, regime, form):
        yield "FRM002", f"regime:{regime}", {"regime": NAMES[regime], "form": form}
    if option is None:
        before = earlier(comp)
        if before and before[1].regime in rules.regimes():
            yield "REG001", f"{before[0].pk}", {"ay": before[0].ay, "option": said(before[1]) + (f", withdrawn for A.Y. {before[1].withdrawn_ay}" if before[1].state == "withdrawn" else "")}
    elif option.state == "withdrawn" and regime == option.regime and business:
        yield "REG002", f"{option.withdrawn_ay}", {"form": option.form, "ay": option.withdrawn_ay, "regime": NAMES[regime]}
    elif option.state == "in_force" and regime != option.regime:
        yield "REG003", f"{option.regime}", {"option": said(option)}
