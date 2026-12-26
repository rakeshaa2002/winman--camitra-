"""
The GST settings: installation -> firm -> client -> return, as with those of income tax (practice/settings.py).

Which way to the portal a return takes: within each scope a setting for one form comes before the one for every form.

A way that cannot do the form is passed over, and what is chosen says so.
Which columns a client needs at all: see SHOWN. Which difference between GSTR-2B and the books is ignored: see tolerance().
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from apps.core.exceptions import BusinessRuleError
from apps.practice.settings import ORDER, SAID, Definition, Resolved, as_json, can_change

from . import rules
from .models import FORM_NAMES, FORMS, GSP, STATEMENTS, TRANSPORTS, GstFormTransport, GstReturn, GstSetting, GstTransport
from .reading import once

YES_NO = [("yes", "Yes"), ("no", "No")]
SHOWN = {d.key: d for d in (
    Definition("show_igst", "Whether IGST is applicable?", YES_NO, "yes", "No hides the IGST columns, for a client who sells and buys within one state only"),
    Definition("show_cess", "Whether Cess is applicable?", YES_NO, "yes", "No hides the Cess columns"),
    Definition("show_reverse_charge", "Whether Reverse Charge is applicable?", YES_NO, "yes", "No hides the Reverse Charge column of sales"),
)}
TOLERANCE = "recon_tolerance"
IGNORED = Definition(TOLERANCE, "Ignore Tax difference up to Rs.", [], "", "GSTR-2B against the books: a smaller difference in an amount does not break a match. Two programs round differently")
AUTO_COPY = "auto_filed_pdf"
COPY = Definition(AUTO_COPY, "Keep a PDF of every filed return?", YES_NO, "yes", "Yes: after filing, the return stays open until its PDF from the portal is attached, so nobody has to remember to keep a copy. A person downloads it there. "
                  "No: a return is complete with its acknowledgement number")
TURNOVER_WAY, ITEMISED, IN_ONE = "gstr9c_turnover", "itemised", "single"
WAY = Definition(TURNOVER_WAY, "GSTR-9C, table 5: additions and deductions", [(ITEMISED, "Itemise 5B to 5N"), (IN_ONE, "Everything under 5O")], ITEMISED, "The form allows both. What was chosen in the last GSTR-9C of the firm holds for the next one, unless it is set here")
TRANSPORT = "transport"
DEFAULTS = {TRANSPORT: GSP}
CHOICES = {TRANSPORT: dict(TRANSPORTS)}


@dataclass(frozen=True)
class Chosen:
    transport: str
    scope: str
    for_form: bool
    passed_over: list = field(default_factory=list)

    def as_json(self) -> dict:
        return {"transport": self.transport, "label": CHOICES[TRANSPORT][self.transport], "scope": self.scope, "scope_label": SAID[self.scope], "for_form": self.for_form, "passed_over": self.passed_over}


def _set_ones(firm_id, client_id=None, ret_id=None) -> dict[tuple[str, str], str]:
    where = Q(scope="installation")
    for scope, column, pk in (("firm", "firm_id", firm_id), ("client", "client_id", client_id), ("return", "ret_id", ret_id)):
        if pk:
            where |= Q(scope=scope, **{column: pk})
    return {(s.scope, s.form): s.value for s in GstSetting.objects.filter(where, key=TRANSPORT)}


def transport_for(reg, form: str, ret: GstReturn | None = None) -> Chosen:
    can = once(("transports", form), lambda: set(GstFormTransport.objects.filter(form=form, supported=True).values_list("transport", flat=True)))
    of = (reg.firm_id, reg.client_id, ret.id if ret else None)
    held, passed = once(("transport settings", *of), lambda: _set_ones(*of)), []
    tries = [(scope, of) for scope in reversed(ORDER) for of in (form, "")]
    for scope, of in [*tries, (ORDER[0], None)]:
        value = held.get((scope, of)) if of is not None else DEFAULTS[TRANSPORT]
        if value in can:
            return Chosen(value, scope, bool(of), passed)
        if value:
            passed.append(f"{CHOICES[TRANSPORT][value]} ({SAID[scope]}) cannot do {FORM_NAMES[form]}")
    rest = GstTransport.objects.filter(code__in=can).first()
    if rest is None:
        raise BusinessRuleError(f"No way to the portal is entered for {FORM_NAMES[form]}.", code="no_transport")
    return Chosen(rest.code, ORDER[0], False, passed)


# ---------------------------------------------------------------- which columns a client needs

def _held(d: Definition, chain: dict) -> Resolved:
    chain = {ORDER[0]: d.default, **chain}
    scope = next(s for s in reversed(ORDER) if s in chain)
    return Resolved(d.key, chain[scope], scope, chain)


def shown(firm_id: int | None, client_id: int | None = None, ret: GstReturn | None = None) -> dict[str, Resolved]:
    """The columns that are applicable, and which scope says so."""
    where = Q(scope=ORDER[0])
    for scope, column, pk in (("firm", "firm_id", firm_id), ("client", "client_id", client_id), ("return", "ret_id", ret.id if ret else None)):
        if pk:
            where |= Q(scope=scope, **{column: pk})
    chains: dict[str, dict] = {}
    for s in GstSetting.objects.filter(where, key__in=SHOWN, form=""):
        chains.setdefault(s.key, {})[s.scope] = s.value
    return {key: _held(d, chains.get(key, {})) for key, d in SHOWN.items()}


def tolerance(firm_id: int | None, client_id: int | None = None, ret: GstReturn | None = None) -> Resolved:
    """The difference that is ignored between GSTR-2B and the books, and which scope says so. ret: the GSTR-3B of the period."""
    where = Q(scope=ORDER[0])
    for scope, column, pk in (("firm", "firm_id", firm_id), ("client", "client_id", client_id), ("return", "ret_id", ret.id if ret else None)):
        if pk:
            where |= Q(scope=scope, **{column: pk})
    return _held(_ignored(), {s.scope: s.value for s in GstSetting.objects.filter(where, key=TOLERANCE, form="")})


def auto_copy(firm_id: int | None, client_id: int | None = None, ret: GstReturn | None = None) -> Resolved:
    """Whether a copy of the filed return is kept, and which scope says so."""
    where = Q(scope=ORDER[0])
    for scope, column, pk in (("firm", "firm_id", firm_id), ("client", "client_id", client_id), ("return", "ret_id", ret.id if ret else None)):
        if pk:
            where |= Q(scope=scope, **{column: pk})
    return _held(COPY, {s.scope: s.value for s in GstSetting.objects.filter(where, key=AUTO_COPY, form="")})


def turnover_way(firm_id: int | None, client_id: int | None = None, ret: GstReturn | None = None) -> Resolved:
    """GSTR-9C, table 5: row by row, or all of it under 5O. Where nobody set it, it is as the firm did it last."""
    where = Q(scope=ORDER[0])
    for scope, column, pk in (("firm", "firm_id", firm_id), ("client", "client_id", client_id), ("return", "ret_id", ret.id if ret else None)):
        if pk:
            where |= Q(scope=scope, **{column: pk})
    chain = {s.scope: s.value for s in GstSetting.objects.filter(where, key=TURNOVER_WAY, form="")}
    if firm_id and "firm" not in chain:
        last = GstSetting.objects.filter(key=TURNOVER_WAY, scope="return", ret__firm_id=firm_id).order_by("-updated_at", "-id").first()
        if last:
            chain["firm"] = last.value
    return _held(WAY, chain)


def _ignored() -> Definition:
    return replace(IGNORED, default=f"{rules.value(TOLERANCE, timezone.localdate()).normalize():f}")


def tolerance_json(held: Resolved) -> dict:
    return {**as_json(held, _ignored()), "chain": [{"scope": s, "label": SAID[s], "value": held.chain[s]} for s in ORDER if s in held.chain]}


def shown_json(held: dict[str, Resolved]) -> list[dict]:
    return [as_json(r, SHOWN[key]) for key, r in held.items()]


def payload(user, scope: str, firm, client=None, ret=None) -> dict:
    """For the table of settings, as practice.settings.payload gives it for income tax."""
    of = (None if scope == ORDER[0] else firm.id, client.id if client else None, ret)
    held = {**shown(*of), TOLERANCE: tolerance(*of), AUTO_COPY: auto_copy(*of), TURNOVER_WAY: turnover_way(*of)}
    broader, rows = ORDER[:ORDER.index(scope)], []
    for key, d in {**SHOWN, TOLERANCE: _ignored(), AUTO_COPY: COPY, TURNOVER_WAY: WAY}.items():
        r = held[key]
        above = _held(d, {s: v for s, v in r.chain.items() if s in broader}) if broader else None
        rows.append({**as_json(r, d), "help": d.help, "options": [{"value": v, "label": label} for v, label in d.options], "own": r.chain.get(scope), "kind": "amount" if key == TOLERANCE else "choice",
                     "inherited": {"value": above.value, "value_label": d.says(above.value), "scope_label": SAID[above.scope]} if above else None})
    return {"scope": scope, "can_change": can_change(user, scope), "rows": rows}


def _owner(user, scope: str, firm, client, ret) -> dict:
    owner = {"installation": {}, "firm": {"firm": firm}, "client": {"client": client}, "return": {"ret": ret}}.get(scope)
    if owner is None or None in owner.values():
        raise BusinessRuleError("Say what this setting is for: installation, firm, client or return.")
    if not can_change(user, scope):
        raise BusinessRuleError("Only an administrator changes the settings of the installation." if scope == "installation" else "Only a reviewer or partner changes the settings of the firm.", status_code=403)
    return owner


def put_shown(user, scope: str, key: str, value, firm=None, client=None, ret=None):
    """None takes the setting away there, and the broader scope holds again."""
    if key not in SHOWN and key not in (TOLERANCE, AUTO_COPY, TURNOVER_WAY):
        raise BusinessRuleError(f"'{key}' is not a setting of GST.")
    owner = _owner(user, scope, firm, client, ret)
    if key == TOLERANCE:
        return _store(scope, key, "", None if value is None or str(value).strip() == "" else _rupees(value), owner)
    if key == TURNOVER_WAY and value is not None and value not in dict(WAY.options):
        raise BusinessRuleError(f"{WAY.label}: choose from the list.")
    if key != TURNOVER_WAY and value is not None and value not in dict(YES_NO):
        raise BusinessRuleError(f"{({**SHOWN, AUTO_COPY: COPY})[key].label} Yes or No.")
    _store(scope, key, "", value, owner)


def _rupees(value) -> str:
    try:
        n = Decimal(str(value).replace(",", "").strip())
    except ArithmeticError:
        raise BusinessRuleError(f"{IGNORED.label} '{value}' is not an amount.") from None
    if not n.is_finite() or n < 0 or n != n.quantize(Decimal("0.01")):
        raise BusinessRuleError(f"{IGNORED.label} Not below 0, and at most two decimals.")
    return f"{n.normalize():f}"


def _store(scope, key, form, value, owner):
    row = GstSetting.objects.filter(scope=scope, key=key, form=form, **owner).first()
    if value is None:
        if row:
            row.delete()
        return
    row = row or GstSetting(scope=scope, key=key, form=form, **owner)
    row.value = value
    row.save()


def put(user, scope: str, value, form: str = "", firm=None, client=None, ret=None):
    """Sets the way at one scope, for every form or for one. None takes the setting away, and the broader scope holds again."""
    owner = _owner(user, scope, firm, client, ret)
    if form and form not in dict(FORMS + STATEMENTS):
        raise BusinessRuleError(f"'{form}' is not a form.")
    if value is not None and value not in CHOICES[TRANSPORT]:
        raise BusinessRuleError(f"'{value}' is not a way to the portal.")
    if value is not None and form and not GstFormTransport.objects.filter(form=form, transport=value, supported=True).exists():
        raise BusinessRuleError(f"{CHOICES[TRANSPORT][value]} cannot do {FORM_NAMES[form]}.")
    _store(scope, TRANSPORT, form, value, owner)
