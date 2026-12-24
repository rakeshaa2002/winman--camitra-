"""
Last year's return as the start of this year's: the same road as any document (staging.py). What will carry forward is laid
out, the preparer drops or corrects, and only the commit begins the new return.

What is taken over
  the people and places   answers of the ITR Info screen, employers, bank accounts, properties, deductors: names without amounts
  what the law carries    losses and unabsorbed depreciation by the year they arose, credit of the minimum tax by year
  the regime              the one chosen, and the option it rests on, with its form and date

Amounts of last year are never copied. A loss that can no longer be set off is shown, already left out, with the reason.
The next year must have its own rates, sheet and forms first; until then the list can be looked at but not committed.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction

from apps.computation import forms, picker_catalogue, services
from apps.computation.engine import Engine, SheetDef, indian
from apps.computation.models import Computation, ComputationRow, SheetNode
from apps.core.ay import parse_ay
from apps.core.exceptions import BusinessRuleError
from apps.core.models import audit_event
from apps.filing import info
from apps.practice import regime_option
from apps.taxrules.models import REGIMES

from .models import StagedImport, StagedItem
from .staging import CLOSED, Importer, left_out, register

ZERO = Decimal(0)
FLAGS, DETAILS, EMPLOYERS, BANKS, PROPERTIES, DEDUCTORS, LOSSES, CREDIT, REGIME = (
    "Eligibility flags", "Client details for the return", "Employers", "Bank accounts with interest", "House properties", "Deductors and collectors",
    "Losses and unabsorbed depreciation brought forward", "Credit of the minimum tax", "Regime")
PROPERTY_KINDS = {"sop": "Self-occupied", "letout": "Let-out", "deemed": "Deemed let-out"}
OF_ONE_YEAR = {"let_from", "let_to", "vacant_months"}  # facts of a property that do not hold for the next year
NOT_CARRIED = {"other_forms", "seventh_proviso", "travel_amount", "electricity_amount", "tds_25000", "savings_deposits", "misc"}  # the same of the ITR Info screen
LAPSES_IF_LATE = {"business", "speculation", "ltcl", "stcl"}  # s.80: only a return filed in time carries these


def next_ay(ay: str) -> str:
    y = parse_ay(ay) + 1
    return f"{y}-{(y + 1) % 100:02d}"


def is_set_up(ay: str) -> bool:
    return SheetNode.objects.filter(ay=ay).exists()


def _last_year(origin: str, years: int) -> str:
    y = parse_ay(origin) + years
    return f"{y}-{(y + 1) % 100:02d}"


# ---------------------------------------------------------------- what the return carries forward

def losses(comp, engine, result) -> tuple[list[dict], list[dict]]:
    """([{kind, ay_origin, amount, note, over}], exceptions): what is left of each year's loss after this return."""
    ay, p = comp.ay, lambda key: int(engine.rules.param(engine.regime, key))
    left: dict[tuple, Decimal] = {}
    missing = []
    for row in engine.rows_by_node.get("bf_losses", []):
        sd = engine.schedules.get(row.id)
        for i in (sd.data.get("items") or []) if sd else [{"kind": "business", "amount": str(row.value)}] if row.value else []:
            brought, used = Decimal(str(i.get("brought_forward") or 0)), Decimal(str(i.get("amount") or 0))
            name = picker_catalogue.label("bf_losses.items", i["kind"])
            if not brought or not i.get("ay_origin"):
                missing.append(left_out(f"{name}{' of A.Y. ' + i['ay_origin'] if i.get('ay_origin') else ''}", "BIFURCATION_MISSING",
                                        "The return shows only what was set off. Enter what is left of this loss, with its year, in 'Brought forward losses set off'.", indian(used)))
            elif brought > used:
                key = (i["kind"], i["ay_origin"])
                left[key] = left.get(key, ZERO) + brought - used
    t = result.total
    fresh = {"house_property": t("hp_loss_cf")}
    fresh["ltcl"] = -sum((min(result.entered.get(r.id) or ZERO, ZERO) for r in engine.rows_by_node.get("ltcg_112a", [])), ZERO)
    set_off = t("business") + t("biz_setoff_disallowed")  # the business result as far as it may meet the other heads (s.71(2A))
    heads = max(t("salaries"), ZERO) + t("hp_setoff") + set_off + t("capital_gains") + t("other_sources")
    unused = t("biz_setoff_disallowed") + max(min(-set_off, -heads), ZERO)  # of a business loss, what the other heads did not absorb: the depreciation is what is left last
    fresh["depreciation"] = min(unused, t("biz_depreciation"))
    fresh["business"] = unused - fresh["depreciation"]
    for kind, amount in fresh.items():
        if amount > 0:
            left[(kind, ay)] = left.get((kind, ay), ZERO) + amount
    out, to = [], next_ay(ay)
    late = comp.filing_section == "139(4)"
    for (kind, origin), amount in sorted(left.items(), key=lambda x: (x[0][1], x[0][0])):
        years = {"depreciation": None, "speculation": p("loss_carry_forward_years_speculation")}.get(kind, p("loss_carry_forward_years"))
        note = "No time limit" if years is None else f"Can be set off up to A.Y. {_last_year(origin, years)}"
        over = years is not None and to > _last_year(origin, years)
        if over:
            note = f"Lapsed: it could be set off up to A.Y. {_last_year(origin, years)}"
        elif origin == ay and late and kind in LAPSES_IF_LATE:
            note, over = "Lapsed: the return was filed after the due date (s.80)", True
        out.append({"kind": kind, "ay_origin": origin, "amount": amount, "note": note, "over": over})
    return out, missing


def credits(comp, engine, result) -> list[dict]:
    """Credit u/s 115JAA or 115JD by the year it arose. What was used this year comes off the oldest first."""
    by_year: dict[str, Decimal] = {}
    used = ZERO
    for row in engine.rows_by_node.get("min_tax_credit", []):
        used += result.row_values.get(row.id) or ZERO
        sd = engine.schedules.get(row.id)
        for i in (sd.data.get("items") or []) if sd else []:
            if i.get("ay_origin"):
                by_year[i["ay_origin"]] = by_year.get(i["ay_origin"], ZERO) + Decimal(str(i.get("available") or 0))
    out, to, years = [], next_ay(comp.ay), int(engine.rules.param(engine.regime, "min_tax_credit_years"))
    for origin in sorted(by_year):
        taken = min(used, by_year[origin])
        used -= taken
        if by_year[origin] - taken > 0:
            last = _last_year(origin, years)
            out.append({"ay_origin": origin, "amount": by_year[origin] - taken, "over": to > last, "note": f"{'Lapsed: it could be' if to > last else 'Can be'} used up to A.Y. {last}"})
    if result.total("min_tax_excess") > 0:
        out.append({"ay_origin": comp.ay, "amount": result.total("min_tax_excess"), "over": False, "note": f"Can be used up to A.Y. {_last_year(comp.ay, years)}"})
    return out


def _in_words(f, value) -> str:
    """An answer as the screen shows it: the name of a choice, not its code."""
    if isinstance(value, bool):
        return f"{f.label}: {'Yes' if value else 'No'}"
    if isinstance(value, list):
        return f"{f.label}: {len(value)}"
    return next((str(o[1]) for o in f.options if f.kind == "select" and str(o[0]) == str(value)), str(value))


def _items(comp) -> tuple[list[dict], list[dict]]:
    engine = Engine(comp)
    result = engine.run()
    now = comp.client.assessee_status  # the new return is of this status, which may have been corrected since: what it has no row for is not offered
    allowed, corrected = services.rules_for(comp.ay, now).regimes(), now != comp.assessee_status
    gone = SheetDef(comp.ay, now, services.rules_for(comp.ay, now)).absent if corrected else set()
    rows_of = lambda key: engine.rows_by_node.get(key, []) if key not in gone else []
    out: list[dict] = []

    def add(key, group, label, value="", kind="facts", data=None, note="", dropped=False):
        out.append({"key": key[:40], "group": group, "label": label[:200], "kind": kind, "value": str(value)[:300], "data": {**(data or {}), "note": note}, "accepted": True, "dropped": dropped,
                    "confidence": 1, "method": f"Return of A.Y. {comp.ay}"})

    given, form = info.answers(comp), forms.decision(comp).form
    if corrected:
        given = info.beyond_the_master(comp.client, comp.assessee_status, given)
    asked = [f for f in info.fields_of(comp.ay, form, comp.assessee_status) if f.key not in NOT_CARRIED and f.kind != "shown"]
    flags = {f.key: f for f in [*info.deciding(comp), *(f for f in asked if f.kind == "bool" and f.group not in ("Basic info", "ITR filing info"))]}
    for key, f in flags.items():
        if given.get(key) is not None:
            add(f"flag_{key}", FLAGS, f.label, "Yes" if given[key] else "No", "yesno", {"answer": key})
    sections, named = {}, {f.key: f for f in asked}
    for f in asked:
        if f.key not in flags and given.get(f.key) not in (None, "", []):
            sections.setdefault(f.section or f.group, {})[f.key] = given[f.key]
    for n, (section, values) in enumerate(sections.items()):
        said = ", ".join(_in_words(named[k], v) for k, v in values.items()) if section != "Bank Accounts" else ", ".join(f"{b.get('bank') or b.get('ifsc')} {b.get('account')}" for b in values.get("banks", []))
        add(f"info_{n}", DETAILS, section, said, data={"answers": values})

    for b in rows_of("employer"):
        m = b.meta
        if m.get("name") or m.get("tan"):
            add(f"employer_{b.id}", EMPLOYERS, m.get("name") or m["tan"], m.get("tan") or "TAN not entered", data={k: m[k] for k in ("name", "tan", "address", "employer_category") if m.get(k)})
    for node, name in PROPERTY_KINDS.items():
        for b in rows_of(node):
            facts = {k: v for k, v in b.meta.items() if k not in OF_ONE_YEAR and v not in (None, "", [])}
            add(f"property_{b.id}", PROPERTIES, f"{name} property {b.instance_no}", b.meta.get("address") or "Address not entered", data={"node": node, "meta": facts})
    for row in rows_of("os_bank_interest"):
        sd = engine.schedules.get(row.id)
        for n, i in enumerate((sd.data.get("items") or []) if sd else []):
            if i.get("bank") or i.get("account"):
                add(f"bank_{row.id}_{n}", BANKS, i.get("bank") or "Bank", f"{picker_catalogue.label('bank_interest.items', i['kind'])} {i.get('account') or ''}".strip(), data={k: i.get(k) or "" for k in ("kind", "bank", "account")})
    seen = set()
    for row in engine.rows_by_node.get("tds_tcs", []):
        sd = engine.schedules.get(row.id)
        for i in (sd.data.get("entries") or []) if sd else []:
            who = (i.get("tan"), i.get("section"))
            if i.get("tan") and who not in seen:
                seen.add(who)
                add(f"tds_{i['tan']}_{i.get('section')}", DEDUCTORS, i.get("name") or i["tan"], f"{i['tan']}, section {i.get('section')}", data={k: i.get(k) or "" for k in ("tan", "name", "section")})

    left, missing = losses(comp, engine, result)
    for x in left:
        add(f"loss_{x['kind']}_{x['ay_origin']}", LOSSES, f"{picker_catalogue.label('bf_losses.items', x['kind'])} of A.Y. {x['ay_origin']}", x["amount"], "amount", {"kind": x["kind"], "ay_origin": x["ay_origin"]}, x["note"], x["over"])
    section = engine.rules.param_text(engine.regime, "min_tax_credit_section") if engine.rules.has_param(engine.regime, "min_tax_credit_section") else ""
    for x in credits(comp, engine, result):
        add(f"credit_{x['ay_origin']}", CREDIT, f"Credit u/s {section} of A.Y. {x['ay_origin']}", x["amount"], "amount", {"ay_origin": x["ay_origin"]}, x["note"], x["over"])

    option, rules = regime_option.of(comp), engine.rules
    binding = option is not None and option.state == "in_force" and regime_option.final(rules, option.regime)
    if comp.filing_regime in allowed:
        add("regime", REGIME, "Filing regime", comp.filing_regime, "regime", {}, "Fixed by the option below" if binding else "Chosen afresh each year, unless an option binds it")
    held = None
    if option is not None:
        held = {k: v for k, v in regime_option.as_json(option, rules).items() if k in ("regime", "state", "form", "exercised_on", "ack_no", "from_ay", "withdrawn_ay")}
    else:
        for regime, need in regime_option.forms_of(rules).items():
            row = regime_option.filed_elsewhere(comp, need["form"])
            if row.get("on") and regime == comp.filing_regime:
                held = {"regime": regime, "state": "in_force", "form": need["form"], "exercised_on": row["on"], "ack_no": row.get("ack") if str(row.get("ack") or "").isdigit() else "", "from_ay": comp.ay, "withdrawn_ay": ""}
    if held and held["regime"] in allowed:
        day = held["exercised_on"]
        said = f"Form {held['form']}" + (f", filed on {day[8:10]}-{day[5:7]}-{day[:4]}" if day else ", date not entered") + f", for A.Y. {held['from_ay']}" + (f"; withdrawn for A.Y. {held['withdrawn_ay']}" if held["state"] == "withdrawn" else "; in force")
        add("option", REGIME, f"Option: {dict(REGIMES)[held['regime']]}", said, data={"option": held}, note="Cannot be withdrawn: it decides this year's rate" if binding else "")
    return out, missing


# ---------------------------------------------------------------- staging and committing

@register
class Rollover(Importer):
    kind = "ROLLOVER"

    def refusal(self, client, ay: str) -> str:
        if not is_set_up(ay):
            return (f"A.Y. {ay} is not set up yet: its rates, sheet and forms have to be entered first. "
                    "You can look at what will carry forward; it can be taken over once the year is there.")
        there = services.current_return(client, ay)
        if there is None:
            return ""
        if there.is_locked:
            return f"The A.Y. {ay} return is already {there.status}."
        if there.rows.filter(value__isnull=False).exists() or there.schedules.exists():
            return f"The A.Y. {ay} return is already begun. Last year's data goes into a return before anything else is entered."
        return ""

    def notice(self, imp: StagedImport) -> str:
        source = imp.source_return
        if source is None or imp.status in CLOSED:
            return ""
        said = f"Name, PAN, date of birth and bank account are on the client's page and hold for every year. Amounts of A.Y. {source.ay} are not copied."
        return said + ("" if source.status == "filed" else f" The A.Y. {source.ay} return is not filed yet ({source.get_status_display().lower()}): what it carries forward can still change.")

    def commit(self, imp: StagedImport, items: list[StagedItem], user, options: dict) -> list[dict]:
        kept: dict[str, list[StagedItem]] = {}
        for i in items:
            kept.setdefault(i.group, []).append(i)
        regime = next((i.value for i in kept.get(REGIME, []) if i.key == "regime"), None)
        option = next((i.data["option"] for i in kept.get(REGIME, []) if i.key == "option"), None)
        comp = services.current_return(imp.client, imp.ay)
        if comp is None:
            comp = services.create_computation(imp.firm, imp.client, imp.ay, regime if regime in services.rules_for(imp.ay, imp.client.assessee_status).regimes() else None, user)
        elif regime:
            services.set_regime(comp, regime)
            comp.save()
        if option:
            regime_option.record(comp, option)
        self._answers(comp, imp, kept)
        self._employers(comp, kept.get(EMPLOYERS, []))
        for i in kept.get(PROPERTIES, []):
            block = services.add_block(comp, i.data["node"])
            services.save_schedule(comp, block, i.data["meta"])
        if kept.get(BANKS):
            row = services.insert_row(comp, "os_bank_interest")
            services.save_schedule(comp, row, {"items": [{**self._own(i), "amount": "0"} for i in kept[BANKS]]}, "PY")
        if kept.get(DEDUCTORS):
            services.save_schedule(comp, services.get_schedule_row(comp, node_key="tds_tcs"), {"entries": [self._own(i) for i in kept[DEDUCTORS]]}, "PY")
        for group, node, field in ((LOSSES, "bf_losses", "brought_forward"), (CREDIT, "min_tax_credit", "available")):
            rows = [{**self._own(i), field: i.value, "amount": "0"} for i in kept.get(group, []) if Decimal(i.value or 0) > 0]
            if rows:
                services.save_schedule(comp, services.get_schedule_row(comp, node_key=node), {"items": rows}, "PY")
        imp.computation = comp
        audit_event(comp, "rollover", f"Begun with the data of the A.Y. {imp.source_return.ay} return")
        return _missing(imp.source_return)

    @staticmethod
    def _own(i: StagedItem) -> dict:
        return {k: v for k, v in i.data.items() if k != "note"}

    @staticmethod
    def _answers(comp, imp, kept):
        """Flags hold for one year: they come over as last year's answers and are asked about until someone confirms them."""
        flags = {i.data["answer"]: i.value == "Yes" for i in kept.get(FLAGS, []) if i.value}
        details = {k: v for i in kept.get(DETAILS, []) for k, v in i.data["answers"].items()}
        if flags or details:
            info.take_over(comp, {**details, **flags}, imp.source_return.ay, list(flags))

    @staticmethod
    def _employers(comp, items):
        blocks = list(ComputationRow.objects.filter(computation=comp, sheet_node__key="employer").order_by("instance_no"))
        for n, i in enumerate(items):
            block = blocks[n] if n < len(blocks) else services.add_block(comp, "employer")
            services.save_schedule(comp, block, Rollover._own(i))


def _missing(source) -> list[dict]:
    engine = Engine(source)
    return losses(source, engine, engine.run())[1]


@transaction.atomic
def start(comp: Computation, user=None) -> StagedImport:
    """Lays out what the client's return of that year carries into the next. A list begun earlier and never committed is replaced."""
    source = services.current_return(comp.client, comp.ay)
    if source.filing_section == "DISCARDED":
        raise BusinessRuleError(f"The A.Y. {comp.ay} return was discarded. File it afresh first; the new return is what carries forward.")
    ay = next_ay(source.ay)
    for old in StagedImport.objects.filter(kind="ROLLOVER", client=source.client, ay=ay).exclude(status__in=CLOSED):
        old.status = "discarded"
        old.save()
    items, missing = _items(source)
    imp = StagedImport.objects.create(firm=source.firm, kind="ROLLOVER", client=source.client, ay=ay, source_return=source, original_name=f"Return of A.Y. {source.ay}", exceptions=missing, status="parsed")
    for n, item in enumerate(items):
        StagedItem.objects.create(staged=imp, sort_order=n, **item)
    why = Rollover().refusal(source.client, ay)
    if why:
        imp.status, imp.error = "refused", why
        imp.save()
    return imp
