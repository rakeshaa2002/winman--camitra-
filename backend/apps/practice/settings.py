"""
Settings at four scopes: installation -> firm -> client -> return. The narrowest one that is set holds, and every place
that uses a setting can say which scope it came from.

  resolve()   what holds for a client or a return, and what each broader scope says
  in_force()  the same for a return, as the engine reads it. An approved or filed return keeps the settings it was approved
              with (Computation.settings_used), so a later change for the client never alters a figure someone signed

A return has a regime and a way of verification of its own, so for those two the return is not a scope: the settings are
only what a new return starts with.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from django.db.models import Q

from apps.core import statuses
from apps.core.exceptions import BusinessRuleError
from apps.core.reading import once
from apps.taxrules.models import REGIMES

from .models import SettingValue

ORDER = ("installation", "firm", "client", "return")
SAID = {"installation": "installation setting", "firm": "firm setting", "client": "client setting", "return": "setting of this return"}
ON_OFF = [("on", "Calculated"), ("off", "Not calculated")]
AUTOMATIC = ""


@dataclass(frozen=True)
class Definition:
    key: str
    label: str
    options: list  # [(value, label)]
    default: str
    help: str = ""
    scopes: tuple = ORDER

    def says(self, value: str) -> str:
        return dict(self.options).get(value, value)


def _regimes():
    return [(AUTOMATIC, "What the law applies by default"), *REGIMES]


def _verification():
    from apps.filing.models import VERIFICATION
    return [(AUTOMATIC, "Ask each time"), *VERIFICATION]


def definitions() -> dict[str, Definition]:
    upto_client = ORDER[:3]
    found = [
        *[Definition(f"interest_{s.lower()}", f"Interest u/s {s}", ON_OFF, "on", help_) for s, help_ in (
            ("234A", "For filing after the due date"), ("234B", "For advance tax below the required part of the tax"), ("234C", "For advance tax paid late within the year"))],
        Definition("rounding", "Rounding of total income and tax", [("act", "Nearest ten rupees, ss. 288A and 288B"), ("rupee", "Nearest rupee")], "act"),
        Definition("default_regime", "Regime of a new return", _regimes(), AUTOMATIC, "Where a client's status does not have the regime chosen here, the broader setting holds", upto_client),
        Definition("default_verification", "How a return is verified", _verification(), AUTOMATIC, "Offered first when a return is filed. A company verifies by digital signature only", upto_client),
    ]
    return {d.key: d for d in found}


@dataclass(frozen=True)
class Resolved:
    key: str
    value: str
    scope: str
    chain: dict = field(default_factory=dict)  # scope -> value, only where one is set

    @property
    def said(self) -> str:
        """"client setting": for the note beside a figure."""
        return SAID[self.scope]

    @property
    def firm_value(self) -> str:
        """What would hold without a setting for the client or the return."""
        return self.chain.get("firm", self.chain["installation"])

    @property
    def differs(self) -> bool:
        return self.value != self.firm_value


def _pick(d: Definition, chain: dict, fits=lambda v: True) -> Resolved:
    chain = {"installation": d.default, **chain}
    for scope in reversed(ORDER):
        if scope in chain and (scope == "installation" or fits(chain[scope])):
            return Resolved(d.key, chain[scope], scope, chain)
    raise LookupError(d.key)


def stored(firm_id=None, client_id=None, computation_id=None) -> dict[str, dict]:
    """key -> {scope: value}, as set."""
    where = Q(scope="installation")
    for scope, column, pk in (("firm", "firm_id", firm_id), ("client", "client_id", client_id), ("return", "computation_id", computation_id)):
        if pk:
            where |= Q(scope=scope, **{column: pk})
    out: dict = {}
    for s in once(("settings", firm_id, client_id, computation_id), lambda: list(SettingValue.objects.filter(where))):
        out.setdefault(s.key, {})[s.scope] = s.value
    return out


def resolve(firm_id=None, client=None, comp=None, ay: str = "") -> dict[str, Resolved]:
    """Every setting as it holds there. A regime or a way of verification the client's status does not have is passed over."""
    found = stored(firm_id, client.id if client else None, comp.id if comp else None)
    status = comp.assessee_status if comp else client.assessee_status if client else None
    fits = {"default_regime": _fits_regime(status, ay or (comp.ay if comp else "")), "default_verification": _fits_verification(status)}
    return {key: _pick(d, found.get(key, {}), fits.get(key, lambda v: True)) for key, d in definitions().items()}


def _fits_regime(status, ay):
    if not status or not ay:
        return lambda v: True
    def fits(value):
        from apps.taxrules.services import MissingRule, rule_set
        try:
            return value == AUTOMATIC or value in rule_set(ay, status).regimes()
        except MissingRule:
            return False
    return fits


def _fits_verification(status):
    company = status in (statuses.DOMESTIC_CO, statuses.FOREIGN_CO)
    return lambda value: not company or value in (AUTOMATIC, "DSC")


def in_force(comp) -> dict[str, Resolved]:
    """The settings the figures of this return are worked out with. One query."""
    if comp.is_locked:
        used = comp.settings_used or {}  # none kept: approved before there were settings, so with the software's own
        return {key: _pick(d, {}) if key not in used else Resolved(key, used[key]["value"], used[key]["scope"], used[key]["chain"]) for key, d in definitions().items()}
    found = stored(comp.firm_id, comp.client_id, comp.id)
    return {key: _pick(d, found.get(key, {})) for key, d in definitions().items()}


def snapshot(comp) -> dict:
    """What approval keeps with the return."""
    return {r.key: {"value": r.value, "scope": r.scope, "chain": r.chain} for r in in_force(comp).values()}


def default_regime(firm_id: int, client, ay: str) -> str | None:
    return resolve(firm_id, client, ay=ay)["default_regime"].value or None


# ---------------------------------------------------------------- changing one

def can_change(user, scope: str) -> bool:
    if scope == "installation":
        return bool(user.is_superuser)
    return scope != "firm" or bool(getattr(user, "can_approve", False))


def put(user, scope: str, key: str, value, firm=None, client=None, comp=None):
    """Sets one setting at one scope. None takes it away there, and the broader scope holds again."""
    d = definitions().get(key)
    if d is None or scope not in d.scopes:
        raise BusinessRuleError(f"'{key}' is not a setting of this scope.")
    if not can_change(user, scope):
        raise BusinessRuleError("Only an administrator changes the settings of the installation." if scope == "installation" else "Only a reviewer or partner changes the settings of the firm.", status_code=403)
    owner = {"installation": {}, "firm": {"firm": firm}, "client": {"client": client}, "return": {"computation": comp}}[scope]
    if None in owner.values():
        raise BusinessRuleError(f"Say which {scope} this is for.")
    if scope == "return" and comp.is_locked:
        raise BusinessRuleError(f"This computation is {comp.status}. Move it back to draft to change its settings.", code="locked")
    row = SettingValue.objects.filter(scope=scope, key=key, **owner).first()
    if value is None:
        if row is not None:
            row.delete()
        return
    if value not in dict(d.options):
        raise BusinessRuleError(f"{d.label}: '{value}' is not in the list.")
    status = client.assessee_status if client else None
    if key == "default_regime" and value and status:
        from apps.computation.models import SheetNode
        years = sorted(set(SheetNode.objects.values_list("ay", flat=True)))
        if years and not _fits_regime(status, years[-1])(value):
            raise BusinessRuleError(f"{statuses.LABELS[status]}: this regime does not exist for this status.")
    if key == "default_verification" and not _fits_verification(status)(value):
        raise BusinessRuleError("A company verifies its return by digital signature (DSC) only.")
    if row is None:
        row = SettingValue(scope=scope, key=key, **owner)
    row.value = value
    row.save()


# ---------------------------------------------------------------- for the screens

def as_json(r: Resolved, d: Definition | None = None) -> dict:
    d = d or definitions()[r.key]
    return {"key": r.key, "label": d.label, "value": r.value, "value_label": d.says(r.value), "scope": r.scope, "scope_label": SAID[r.scope], "differs": r.differs,
            "firm_value_label": d.says(r.firm_value)}


def payload(user, scope: str, firm=None, client=None, comp=None) -> dict:
    """The settings as one scope sees them: what is set there, and what holds if nothing is."""
    if comp is not None:
        held = in_force(comp) if comp.is_locked else resolve(firm.id, client, comp)
    else:
        held = resolve(firm.id if firm else None, client)
    rows, broader = [], ORDER[:ORDER.index(scope)]
    for d in definitions().values():
        if scope not in d.scopes:
            continue
        r = held[d.key]
        above = _pick(d, {s: v for s, v in r.chain.items() if s in broader}) if broader else None
        rows.append({**as_json(r, d), "help": d.help, "options": [{"value": v, "label": label} for v, label in d.options],
                     "own": r.chain.get(scope),
                     "inherited": {"value": above.value, "value_label": d.says(above.value), "scope_label": SAID[above.scope]} if above else None})
    return {"scope": scope, "can_change": can_change(user, scope) and not (comp is not None and comp.is_locked), "rows": rows}
