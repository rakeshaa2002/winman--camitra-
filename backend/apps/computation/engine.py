"""
Recalculation: one service function turns a computation's rows into the whole computed tree.

HOW DEPENDENCY ORDERING WORKS
  Every formula is parsed (never eval'd) and the names it uses are collected. A name that is a sheet node key is a
  dependency. Calls with a literal first argument add more: out('sal_form16', 'tds') depends on sal_form16;
  capped('80TTA', entered) depends on whatever node keys the 80TTA cap formula in head_rule uses (both regimes);
  a schedule node depends on the keys its schedule declares (depends_on). Kahn's algorithm then orders the nodes so
  that every node is evaluated after the nodes it reads; ties keep sheet order. A cycle is a configuration error and
  is reported with the keys involved (validate_sheet() runs at seeding and in the tests, so it never reaches a user).

SCOPE (blocks)
  A node inside a repeatable block (Employer-N) is evaluated once per block instance. When such a node reads another
  node of the same block, it gets that instance's value; any other reference gets the sum over all instances. So
  "Total salary" inside Employer-2 adds Employer-2's rows only, while the head-level standard deduction reads
  total_salary across ALL employers -- which is how it is allowed once, not once per employer.

WHICH ROWS EXIST
  A row is on the sheet only if its status_visibility admits the assessee's status, one of its heads of income is open
  to that status (heads.py), its regime_visibility (and head_rule) admits the regime, and its visibility_predicate, if
  any, is true on the facts of the return. hidden_reason() says which of them refused it: "status", "closed", "regime"
  or "facts". The names a predicate reads are dependencies like those of a formula, so the facts are known before the
  row is reached.
  What was entered in a row that does not exist for the status, or whose head is closed, is from before the client's
  status was changed. It is kept (Engine.kept), and nothing else sees it: no total, no check, no TDS gathered from it.

WHAT IF A FORMULA REFERENCES A NODE WITH NO VALUE
  A blank input (nothing entered) reads as 0, as on a hand-written computation; the tree still shows it blank, not
  0. A hidden row also reads as 0. A name that is
  neither a node nor a known context value is a configuration error caught by validate_sheet(). If a formula still
  fails at run time (say division by zero), that row shows the error and reads as 0 for the rows after it, and the
  error is reported, never hidden.

A FIGURE TYPED OVER A COMPUTED ONE
  The formula is still worked out; the typed figure is what the rows after it read. EngineResult.computed keeps the
  figure that was replaced, so the sheet and the pending issues can show both.
"""
from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from apps.core import clock, statuses
from apps.core.reading import law
from apps.core.services import client_age_band
from apps.taxrules.evaluator import Formula, FormulaError
from apps.taxrules.models import CONCESSIONAL
from apps.practice import settings as practice_settings
from apps.taxrules.services import RuleSet, rule_set, round_119a, round_288a, round_288b

from . import advance_tax, deductions, heads, schedule_registry
from .ladder import RESIDENT, TaxLadder
from .models import CATALOGUE_TYPES, Computation, ComputationRow, ScheduleData, SheetNode

ZERO = Decimal(0)
HUNDRED = Decimal(100)
PAISE = Decimal("0.01")
GOVERNMENT = ("government", "state")  # categories of an employer (salary/schedules.py)

# Facts of the return a formula or a visibility predicate may use.
FLAGS = {
    "is_senior", "is_super_senior", "is_govt_employer", "is_resident", "is_non_resident", "regime_new", "regime_old",
}
# Names a formula may use that are not node keys.
CONTEXT_NAMES = FLAGS | {
    "entered",
    # row-local names used by head_rule cap formulas (supplied by the schedule or row being capped)
    "claimed", "received", "spent", "months", "children", "severe", "patient_senior", "basic", "gross", "rent",
    "adjusted_ti",
}
# Functions whose first literal argument names a node key (a dependency).
KEY_FUNCTIONS = {"out", "count", "any_meta"}
# Functions that look rows up by themselves, and the rows they look up.
READS = {"interest234c": advance_tax.READS, "own_house_interest": ("sop_interest", "sop_int_low")}


class SheetConfigError(Exception):
    pass


def regime_admits(visibility: str, regime: str) -> bool:
    """regime_visibility of a row or an option: "old_only" means not allowed under a concessional regime."""
    return visibility == "both" or (visibility == "new_only") == (regime in CONCESSIONAL)


def nodes_of(ay: str) -> list[SheetNode]:
    """Every row of the sheet of a year, in its order, those of the drop-downs too. Read once in a request."""
    return law(("sheet nodes", ay), lambda: list(SheetNode.objects.filter(ay=ay).order_by("sort_order", "id")))


def sheet_def(ay: str, status: str) -> SheetDef:
    """The sheet of a year and status, put together once in a request."""
    return law(("sheet", ay, status), lambda: SheetDef(ay, status, rule_set(ay, status)))


class SheetDef:
    """The sheet definition for an AY, with the dependency order for one status. Pure reference data."""

    def __init__(self, ay: str, status: str, rules: RuleSet):
        self.ay = ay
        self.status = status
        nodes = [n for n in nodes_of(ay) if n.node_type not in CATALOGUE_TYPES]
        if not nodes:
            raise SheetConfigError(f"The computation sheet is not seeded for AY {ay}. Run: manage.py seed_sheet")
        self.nodes = nodes
        self.by_key = {n.key: n for n in nodes}
        self.by_id = {n.id: n for n in nodes}
        self.children: dict[int | None, list[SheetNode]] = defaultdict(list)
        for n in nodes:
            self.children[n.parent_id].append(n)
        self.depth: dict[str, int] = {}
        self.block_of: dict[str, str | None] = {}
        for n in nodes:
            d, block, pid = 0, None, n.parent_id
            while pid is not None:
                d += 1
                p = self.by_id[pid]
                if block is None and p.node_type == "repeat_slot" and p.is_repeatable:
                    block = p.key
                pid = p.parent_id
            self.depth[n.key] = d
            self.block_of[n.key] = block
        shut = heads.closed(ay, status)
        self.closed = {n.key: why for n in nodes if (why := heads.why_closed(n, shut)) and status in n.status_visibility}  # key -> the reason
        self.absent = {n.key for n in nodes if self._absent(n)}
        self.formulas: dict[str, Formula] = {}
        self.deps: dict[str, set[str]] = {}
        problems = []
        for n in nodes:
            try:
                self.deps[n.key] = self._dependencies(n, rules)
            except (FormulaError, SheetConfigError) as exc:
                problems.append(f"{n.key}: {exc}")
        if problems:
            raise SheetConfigError("; ".join(problems))
        self.order = self._topological_order()

    def _absent(self, n: SheetNode) -> bool:
        """The row, or a heading it stands under, does not exist for this status or belongs to a head closed to it."""
        while n is not None:
            if self.status not in n.status_visibility or n.key in self.closed:
                return True
            n = self.by_id.get(n.parent_id)
        return False

    def _cap_names(self, rules: RuleSet, section: str) -> set[str]:
        names = set()
        for regime in rules.regimes():
            try:
                f = rules.cap_formula(regime, section)
            except LookupError as exc:
                raise SheetConfigError(str(exc)) from exc
            if f is not None:
                names |= f.variable_names()
        return names

    def _dependencies(self, n: SheetNode, rules: RuleSet) -> set[str]:
        deps: set[str] = set()
        if n.key in self.absent:
            return deps  # never evaluated: its rates and caps may not even exist for this status
        p = n
        while p is not None:  # a row is there only if every heading above it is
            if p.visibility_predicate.strip():
                names, more = self._names_of(Formula.compile(p.visibility_predicate), rules)
                deps |= names | more
            p = self.by_id.get(p.parent_id)
        if n.formula.strip():
            f = Formula.compile(n.formula)
            self.formulas[n.key] = f
            names, more = self._names_of(f, rules)
            deps |= names | more
        if n.rule_section:
            deps |= {x for x in self._cap_names(rules, n.rule_section) if x in self.by_key}
        if n.schedule_code and (n.node_type == "schedule" or (n.node_type == "input" and schedule_registry.has(n.schedule_code))):
            sched = schedule_registry.get(n.schedule_code)
            for k in sched.depends_on:
                if k not in self.by_key:
                    raise SheetConfigError(f"schedule {n.schedule_code} depends on unknown node '{k}'")
                deps.add(k)
        if n.key in deductions.NODES:
            deps |= {k for k in deductions.depends_on(n.key) if k in self.by_key}
        deps.discard(n.key)
        return deps

    def _names_of(self, f: Formula, rules: RuleSet) -> tuple[set[str], set[str]]:
        """The node keys a formula reads by name, and those its functions read."""
        names, more = set(), set()
        for name in f.variable_names():
            if name in self.by_key:
                names.add(name)
            elif name not in CONTEXT_NAMES:
                raise SheetConfigError(f"formula uses unknown name '{name}'")
        for fn, args in f.calls:
            if fn not in ENGINE_FUNCTION_NAMES and fn not in ("min", "max", "abs"):
                raise SheetConfigError(f"formula uses unknown function '{fn}'")
            if fn == "rows":  # how many rows are on the sheet: known before any of them is worked out, so nothing waits for it
                if not args or not isinstance(args[0], str) or args[0] not in self.by_key:
                    raise SheetConfigError("rows() must name an existing node key")
            if fn in KEY_FUNCTIONS:
                if not args or not isinstance(args[0], str) or args[0] not in self.by_key:
                    raise SheetConfigError(f"{fn}() must name an existing node key")
                more.add(args[0])
            more |= {x for x in READS.get(fn, ()) if x in self.by_key}
            if fn == "capped":
                if not args or not isinstance(args[0], str):
                    raise SheetConfigError("capped() needs a section in quotes")
                more |= {x for x in self._cap_names(rules, args[0]) if x in self.by_key}
        return names, more

    def _topological_order(self) -> list[SheetNode]:
        index = {n.key: i for i, n in enumerate(self.nodes)}
        indegree = {k: len(d) for k, d in self.deps.items()}
        users = defaultdict(list)
        for k, ds in self.deps.items():
            for d in ds:
                users[d].append(k)
        ready = sorted([k for k, deg in indegree.items() if deg == 0], key=index.get)
        order = []
        while ready:
            k = ready.pop(0)
            order.append(self.by_key[k])
            for u in users[k]:
                indegree[u] -= 1
                if indegree[u] == 0:
                    ready.append(u)
            ready.sort(key=index.get)
        if len(order) != len(self.nodes):
            stuck = sorted(k for k, deg in indegree.items() if deg > 0)
            raise SheetConfigError(f"circular formulas among: {', '.join(stuck)}")
        return order


def validate_sheet(ay: str, for_statuses=statuses.ALL_STATUSES) -> list[str]:
    """Returns configuration problems for any of these statuses (empty list = the sheet is consistent)."""
    from .labels import problems as label_problems  # labels use this module
    problems = []
    for status in for_statuses:
        try:
            rules = RuleSet(ay, status)
            problems += [f"{statuses.LABELS[status]}: {p}" for p in [*heads.missing(ay, status), *label_problems(SheetDef(ay, status, rules), rules)]]
        except (SheetConfigError, LookupError) as exc:
            problems.append(f"{statuses.LABELS[status]}: {exc}")
    return problems


@dataclass
class EngineResult:
    regime: str
    values: dict  # (key, block_row_id|None) -> Decimal
    totals: dict  # key -> Decimal (sum over instances)
    row_values: dict  # row_id -> Decimal (effective)
    entered: dict  # row_id -> Decimal|None (as typed / schedule total before caps)
    outputs: dict  # row_id -> schedule outputs
    errors: dict = field(default_factory=dict)  # "key@block" -> message
    hidden_keys: set = field(default_factory=set)
    computed: dict = field(default_factory=dict)  # (key, block_row_id|None) -> the engine's own figure, where a person typed over it

    def total(self, key: str) -> Decimal:
        return self.totals.get(key, ZERO)


def to_rupee(x) -> Decimal:
    """To the nearest rupee, a half upwards (the rule of the house property form)."""
    return Decimal(math.floor(Decimal(x) + Decimal("0.5")))


def own_house_interest(e: "Engine") -> dict:
    """{block: (interest u/s 24(b) allowed, of it under the low limit)} of the self-occupied houses, which have one limit
    together: the first house first, the next what the limit leaves."""
    p = lambda key: e.rules.param(e.regime, key)
    left, left_low, out = p("hp_sop_interest_cap"), p("hp_sop_interest_cap_pre1999"), {}
    for block in e.rows_by_node.get("sop", []):
        paid, low = (e.values.get((key, block.id), ZERO) for key in ("sop_interest", "sop_int_low"))
        low_ok = min(low, left_low)
        allowed = min(low_ok + paid - low, left)
        out[block.id] = (allowed, low_ok)
        left, left_low = left - allowed, left_low - low_ok
    return out


def indian(v) -> str:
    """12,34,567 or 12.5: a figure from the rule table as it is printed in a label."""
    v = Decimal(v)
    whole, _, frac = format(abs(v), "f").partition(".")
    frac = frac.rstrip("0")
    head, tail = whole[:-3], whole[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return ("-" if v < 0 else "") + tail + (f".{frac}" if frac else "")


def months_or_part(start_exclusive: dt.date, end_inclusive: dt.date) -> int:
    """Months or part of a month from the day after start to end (s.234A style)."""
    if end_inclusive <= start_exclusive:
        return 0
    months = (end_inclusive.year - start_exclusive.year) * 12 + end_inclusive.month - start_exclusive.month
    if end_inclusive.day > start_exclusive.day:
        months += 1
    return max(months, 0)


class Engine(TaxLadder):
    def __init__(self, computation: Computation, regime: str | None = None, rules: RuleSet | None = None,
                 sheet: SheetDef | None = None, rows: list[ComputationRow] | None = None,
                 schedules: dict | None = None):
        self.c = computation
        self.regime = regime or computation.filing_regime
        self.status = computation.assessee_status
        self.sheet = sheet or (sheet_def(computation.ay, self.status) if rules is None else SheetDef(computation.ay, self.status, rules))
        self.rules = rules or rule_set(computation.ay, self.status)
        self.client = computation.client
        self.settings = practice_settings.in_force(computation)
        self.not_charged: dict[str, Decimal] = {}  # interest a setting leaves out, as it would have been
        self.what_if = False  # a second run that asks "what if this receipt had not come": it claims no relief u/s 89 itself
        self.age_band = client_age_band(self.client, computation.ay, self.status)
        if rows is None:
            rows = list(computation.rows.select_related("sheet_node", "document").order_by("position", "instance_no", "id"))
        self.rows = rows
        if schedules is None:
            schedules = {s.row_id: s for s in ScheduleData.objects.filter(computation=computation)}
        self.schedules = schedules
        self.rows_by_node: dict[str, list[ComputationRow]] = defaultdict(list)
        self.typed_over: dict[tuple, ComputationRow] = {}  # figures typed over computed ones, under this regime
        self.kept: list[ComputationRow] = []  # entered when the client had another status, and not counted under this one
        for r in rows:
            if r.sheet_node.key in self.sheet.absent:
                self.kept.append(r)
            elif r.sheet_node.node_type != "computed":
                self.rows_by_node[r.sheet_node.key].append(r)
            elif r.meta.get("regime") == self.regime and r.value is not None:
                self.typed_over[(r.sheet_node.key, r.parent_row_id)] = r
        self.row_by_id = {r.id: r for r in rows}

    # ---------- visibility
    def hidden_reason(self, n: SheetNode) -> str | None:
        """None if the row is on the sheet; otherwise what keeps it off: "status" (it never applies to this assessee),
        "closed" (its own head of income is closed to the status), "regime" (a choice the client could change) or "facts"
        (its predicate is false on this return)."""
        if n.key in self.sheet.absent:
            return "closed" if n.key in self.sheet.closed else "status"
        if n.parent_id:
            above = self.hidden_reason(self.sheet.by_id[n.parent_id])
            if above:
                return above
        # the facts first: a row this return has no use for is not something another regime would bring back
        if n.visibility_predicate.strip() and not self._eval_formula(Formula.compile(n.visibility_predicate), n, None, {}):
            return "facts"
        if not regime_admits(n.regime_visibility, self.regime):
            return "regime"
        if n.rule_section and not self.rules.allowed(self.regime, n.rule_section):
            return "regime"
        return None

    def node_visible(self, n: SheetNode) -> bool:
        return self.hidden_reason(n) is None

    def contexts(self, n: SheetNode) -> list[int | None]:
        block = self.sheet.block_of[n.key]
        if block is None:
            return [None]
        return [r.id for r in self.rows_by_node.get(block, [])]

    def rows_in(self, key: str, ctx: int | None, scope_key: str | None = None) -> list[ComputationRow]:
        """Rows of node `key` visible from context ctx of node scope_key (same-block rule)."""
        rows = self.rows_by_node.get(key, [])
        kb = self.sheet.block_of.get(key)
        if kb is not None and ctx is not None and scope_key is not None and self.sheet.block_of.get(scope_key) == kb:
            return [r for r in rows if r.parent_row_id == ctx]
        return rows

    def block_meta(self, ctx: int | None) -> dict:
        if ctx is None:
            return {}
        r = self.row_by_id.get(ctx)
        return r.meta if r else {}

    # ---------- run
    def run(self) -> EngineResult:
        self.values: dict = {}
        self.totals: dict = defaultdict(lambda: ZERO)
        self.row_values: dict = {}
        self.entered: dict = {}
        self.outputs: dict = {}
        self.errors: dict = {}
        self.hidden: set = set()
        self.computed: dict = {}
        self._deductions = None
        self.instalments = None
        self.not_charged = {}
        for n in self.sheet.order:
            if not self.node_visible(n):
                self.hidden.add(n.key)
                self.totals[n.key] = ZERO
                continue
            for ctx in self.contexts(n):
                try:
                    value = self._evaluate(n, ctx)
                except (FormulaError, LookupError, ArithmeticError, ValueError) as exc:
                    self.errors[f"{n.key}@{ctx}"] = str(exc)
                    value = ZERO
                value = Decimal(value).quantize(PAISE, rounding=ROUND_HALF_UP)  # money is held to the paisa
                typed = self.typed_over.get((n.key, ctx)) if n.typed_over else None
                if typed is not None:
                    self.computed[(n.key, ctx)], value = value, typed.value
                self.values[(n.key, ctx)] = value
                self.totals[n.key] += value
        return EngineResult(self.regime, self.values, dict(self.totals), self.row_values, self.entered,
                            self.outputs, self.errors, self.hidden, self.computed)

    @property
    def deductions(self) -> deductions.Rounds:
        """The items of the Chapter VI-A list, worked out together (deductions.py)."""
        if self._deductions is None:
            self._deductions = deductions.Rounds(self)
        return self._deductions

    def _evaluate(self, n: SheetNode, ctx: int | None) -> Decimal:
        if n.key in deductions.NODES:
            total = ZERO
            for r in self.rows_by_node.get(n.key, []):
                self.entered[r.id], self.row_values[r.id] = r.value, self.deductions.allowed(r)
                total += self.row_values[r.id]
            return total
        if n.node_type in ("input", "schedule"):
            total = claimed = ZERO
            for r in self.rows_in(n.key, ctx, n.key) if ctx is not None else [r for r in self.rows_by_node.get(n.key, []) if r.parent_row_id is None]:
                if n.node_type == "schedule":
                    entered = self._run_schedule(n, r, ctx)
                else:
                    entered = self._typed_or_detailed(n, r, ctx)
                self.entered[r.id] = entered
                base = entered if entered is not None else ZERO
                if n.rule_section and n.node_type == "input" and n.key not in self.sheet.formulas:
                    # The same section may be picked several times; its cap is one for all the rows together. Each row
                    # is allowed what the cap still admits after the rows above it.
                    eff = self._apply_formula(n, ctx, claimed + base) - total
                    claimed += base
                else:
                    eff = self._apply_formula(n, ctx, base)
                self.row_values[r.id] = eff
                total += eff
            return total
        if n.node_type == "repeat_slot":
            return ZERO
        if n.formula.strip():
            return self._eval_formula(self.sheet.formulas[n.key], n, ctx, {})
        return ZERO

    def _apply_formula(self, n: SheetNode, ctx, entered: Decimal) -> Decimal:
        if n.key in self.sheet.formulas:
            return self._eval_formula(self.sheet.formulas[n.key], n, ctx, {"entered": entered})
        if n.rule_section and n.node_type == "input":
            return self.rules.capped(self.regime, n.rule_section, entered, self._resolver(n, ctx, {}), self._functions(n, ctx))
        return entered

    def governing_schedule(self, row: ComputationRow) -> ScheduleData | None:
        """The saved "..." details that a typed row's figure comes from, if any. A figure typed later wins."""
        sd = self.schedules.get(row.id)
        if sd is None or row.value is None or deductions.is_item(row) or not schedule_registry.has(sd.schedule_code):
            return None
        return sd if Decimal(str(sd.outputs.get("total") or 0)).quantize(PAISE, rounding=ROUND_HALF_UP) == row.value and sd.data else None

    def _typed_or_detailed(self, n: SheetNode, row: ComputationRow, ctx) -> Decimal | None:
        """A typed row, or the total of its saved details recomputed under the present regime."""
        sd = self.governing_schedule(row)
        if sd is None:
            return row.value
        sched = schedule_registry.get(sd.schedule_code)
        out = sched.compute(sched.clean(sd.data), ScheduleContext(self, n, row, ctx))
        self.outputs[row.id] = out
        return Decimal(out.get("total", ZERO))

    def _run_schedule(self, n: SheetNode, row: ComputationRow, ctx) -> Decimal | None:
        sd = self.schedules.get(row.id)
        typed = None
        if sd is None and row.value is not None and schedule_registry.has(n.schedule_code):
            typed = schedule_registry.get(n.schedule_code).from_value(row.value)
        if typed is not None:
            sched, data = schedule_registry.get(n.schedule_code), typed
        elif sd is None:
            # a schedule that gathers figures from elsewhere (TDS from the employer blocks) works without being opened
            if not (schedule_registry.has(n.schedule_code) and schedule_registry.get(n.schedule_code).gathers):
                return row.value
            sched = schedule_registry.get(n.schedule_code)
            data = {}
        else:
            sched = schedule_registry.get(sd.schedule_code)
            data = sd.data or {}
        sctx = ScheduleContext(self, n, row, ctx)
        out = sched.compute(sched.clean(data), sctx)
        self.outputs[row.id] = out
        return Decimal(out.get("total", ZERO))

    # ---------- formula support
    def context_flag(self, name: str, ctx) -> Decimal:
        if name == "is_senior":
            return Decimal(self.age_band in ("senior", "super_senior"))
        if name == "is_super_senior":
            return Decimal(self.age_band == "super_senior")
        if name == "is_resident":
            return Decimal(self.client.residential_status in RESIDENT)
        if name == "is_non_resident":
            return Decimal(self.client.residential_status not in RESIDENT)
        if name == "regime_new":
            return Decimal(self.regime == "new")
        if name == "regime_old":
            return Decimal(self.regime == "old")
        if name == "is_govt_employer":
            if ctx is not None and self.row_by_id.get(ctx) and self.row_by_id[ctx].sheet_node.key == "employer":
                return Decimal(self.block_meta(ctx).get("employer_category") in GOVERNMENT)
            return Decimal(any(r.meta.get("employer_category") in GOVERNMENT for r in self.rows_by_node.get("employer", [])))
        raise KeyError(name)

    def _resolver(self, n: SheetNode, ctx, local: dict):
        def resolve(name):
            if name in local:
                return local[name]
            if name in self.sheet.by_key:
                kb = self.sheet.block_of[name]
                if kb is not None and ctx is not None and self.sheet.block_of.get(n.key) == kb:
                    return self.values.get((name, ctx), ZERO)
                return self.totals.get(name, ZERO)
            if name in FLAGS:
                return self.context_flag(name, ctx)
            raise KeyError(name)
        return resolve

    def _eval_formula(self, f: Formula, n: SheetNode, ctx, local: dict) -> Decimal:
        return f.evaluate(self._resolver(n, ctx, local), self._functions(n, ctx))

    def _functions(self, n: SheetNode, ctx) -> dict:
        e = self

        def param(key):
            return e.rules.param(e.regime, key)

        def text_is(key, value):
            return Decimal(e.rules.param_text(e.regime, key) == value)

        def capped(section, amount):
            return e.rules.capped(e.regime, section, amount, e._resolver(n, ctx, {}), e._functions(n, ctx))

        def allowed(section):
            return Decimal(e.rules.allowed(e.regime, section))

        def out(key, fld):
            total = ZERO
            for r in e.rows_in(key, ctx, n.key):
                v = e.outputs.get(r.id, {}).get(fld)
                if v is not None and not isinstance(v, (list, dict, str)):
                    total += Decimal(v)
            return total

        def count(key):
            return Decimal(len(e.rows_in(key, ctx, n.key)))

        def meta(fld, default=ZERO):
            v = e.block_meta(ctx).get(fld)
            if v in (None, ""):
                return Decimal(default)
            if isinstance(v, bool):
                return Decimal(v)
            return Decimal(str(v))

        def any_meta(key, fld):
            return Decimal(any(bool(r.meta.get(fld)) for r in e.rows_by_node.get(key, [])))

        return {
            "param": param, "capped": capped, "allowed": allowed, "out": out, "count": count, "rows": lambda key: Decimal(len(e.rows_by_node.get(key, []))), "meta": meta,
            "any_meta": any_meta, "text_is": text_is,
            "slab_tax": lambda income: e.rules.slab_tax(e.regime, e.age_band, income),
            "tax_on_normal": e.tax_on_normal,
            "ltcg112a_tax": e.ltcg112a_tax, "royalty_tax": e.royalty_tax,
            "rebate87a": e.rebate87a, "min_tax_arises": e.min_tax_arises, "min_tax_charges": e.min_tax_charges,
            "surcharge_amount": e.surcharge_amount,
            "round288a": lambda v: e.rounded(v, round_288a), "round288b": lambda v: e.rounded(v, round_288b),
            "interest234a": lambda *a: e.charged("interest_234a", e.interest234a(*a)), "interest234b": lambda *a: e.charged("interest_234b", e.interest234b(*a)),
            "interest234c": lambda *a: e.charged("interest_234c", e.interest234c(*a)),
            "fee234f": e.fee234f, "fee234i": e.fee234i, "rupee": to_rupee, "own_house_interest": lambda: own_house_interest(e).get(ctx, (ZERO, ZERO))[0],
        }

    # ---------- settings (practice/settings.py): what the installation, the firm, the client or the return decides
    def charged(self, key: str, amount: Decimal) -> Decimal:
        """Interest, or nothing where a setting leaves it out. What it would have been is kept: the row and a question say it."""
        if self.settings[key].value == "on":
            return amount
        self.not_charged[key] = amount
        return ZERO

    def rounded(self, amount, by_law) -> Decimal:
        if self.settings["rounding"].value == "act":
            return by_law(amount)
        return Decimal(amount).quantize(Decimal(1), rounding=ROUND_HALF_UP)

    def setting_note(self, key: str) -> str:
        if key in self.not_charged:
            amount = self.not_charged[key]
            return f"not calculated: {self.settings[key].said}" + (f"; it would be {indian(amount.quantize(PAISE))}" if amount else "")
        if key in ("total_income", "balance_payable") and self.settings["rounding"].value != "act":
            return f"to the nearest rupee: {self.settings['rounding'].said}"
        return ""

    def always_shown(self, key: str) -> bool:
        """A surcharge without a threshold (s.115BAA, the maximum marginal rate) is part of the rate: its row stays even
        while the tax is nil."""
        return key == "surcharge" and (self.rules.has_param(self.regime, "surcharge_flat_rate") or
                                       self.rules.has_param(self.regime, "surcharge_threshold_1") and not self.rules.param(self.regime, "surcharge_threshold_1"))

    # ---------- minimum tax: AMT u/s 115JC or MAT u/s 115JB, whichever the rule table names for the status
    def min_tax_arises(self, base, claimed) -> Decimal:
        """1 if the minimum tax can be charged: a triggering deduction is claimed (where the table asks for one) and the
        base is above the floor (where the table has one)."""
        p = lambda k: self.rules.param(self.regime, k)
        if self.rules.param_text(self.regime, "min_tax_excluded"):
            return ZERO
        return Decimal(not (p("min_tax_needs_claim") == 1 and Decimal(claimed) <= 0) and Decimal(base) > p("min_tax_floor"))

    def min_tax_charges(self, base, tax) -> Decimal:
        """Surcharge (by the band the base falls in, with marginal relief) and cess on the minimum tax."""
        base, tax = Decimal(base), Decimal(tax)
        rate, threshold = self._surcharge_band(base)
        sur = tax * rate / HUNDRED
        if rate:
            lower_rate, _ = self._surcharge_band(threshold)
            tax_t = threshold * self.rules.param(self.regime, "min_tax_rate") / HUNDRED
            sur = max(ZERO, min(sur, tax_t + tax_t * lower_rate / HUNDRED + base - threshold - tax))
        return sur + (tax + sur) * self.rules.param(self.regime, "cess_rate") / HUNDRED

    def min_tax_note(self) -> str:
        """The line printed on the minimum tax heading: why it is not charged, or how it compares."""
        text = lambda k: self.rules.param_text(self.regime, k)
        if text("min_tax_excluded"):
            return f"Not applicable: {text('min_tax_excluded')}"
        t = lambda k: self.totals.get(k, ZERO)
        floor = self.rules.param(self.regime, "min_tax_floor")
        out = "" if floor or text("min_tax_base") != "ATI" else f"No income floor for {statuses.WITH_ARTICLE[self.status]}. "
        if not self.min_tax_arises(t("min_tax_base"), t("min_tax_claimed") + t("amt_other_claimed")):
            if self.rules.param(self.regime, "min_tax_needs_claim") == 1 and t("min_tax_claimed") + t("amt_other_claimed") <= 0:
                return out + "Not charged: no deduction u/s 10AA, 35AD or Part C of Chapter VI-A is claimed (s.115JEE)"
            return out + (f"Not charged: adjusted total income is not above Rs {indian(floor)}" if floor else "Not charged: no income")
        return out + ("Charged: it is more than the tax on total income" if t("min_tax_excess") else "Not charged: the tax on total income is higher")

    def note_for(self, key: str) -> str:
        """A line the sheet prints beside a row."""
        if key == "hp_setoff_disallowed" and self.rules.param(self.regime, "hp_loss_carry_forward") == 0:
            return "not carried forward either: s.115BAC(3)"
        return self.min_tax_note() if key == "min_tax_head" else self.setting_note(key) or self.day_note(key)

    def live(self, name: str) -> str:
        """A figure of this return for the line that explains a row ({x:...} in labels.py)."""
        date = lambda d: f"{d:%d-%m-%Y}"
        band = lambda: self._surcharge_band(self.totals.get("total_income", ZERO))
        return {"due_date": lambda: date(self.due_date()), "filing_date": lambda: date(self.filing_date()),
                "months_234a": lambda: str(months_or_part(self.due_date(), self.first_filed())),
                "fee_234i_from": lambda: f"{dt.date.fromisoformat(self.rules.param_text(self.regime, 'fee_234i_from')):%d-%m-%Y}", "months_234b": lambda: str(self.months_234b()),
                "surcharge_rate": lambda: indian(band()[0]), "surcharge_above": lambda: indian(band()[1])}[name]()

    def due_date(self) -> dt.date:
        key = "itr_due_date"
        if getattr(self, "totals", {}).get("business") and self.rules.has_param(self.regime, "itr_due_date_business"):
            key = "itr_due_date_business"
        return dt.date.fromisoformat(self.rules.param_text(self.regime, key))

    def as_of(self) -> dt.date:
        """The day this return is looked at: today, or the day it was approved."""
        c = self.c
        return timezone.localdate(c.approved_at) if c.status == "approved" and c.approved_at else clock.today()

    def filing_date(self) -> dt.date:
        """The day entered. While it is blank: the due date and, once that has passed, as if filed today. A filed return
        keeps the day its figures were worked out for."""
        c = self.c
        if c.expected_filing_date:
            return c.expected_filing_date
        if c.status == "filed":
            kept = (c.snapshot_totals or {}).get("worked_to")
            return dt.date.fromisoformat(kept) if kept else self.due_date()
        return max(self.due_date(), self.as_of())

    def day_note(self, key: str) -> str:
        """Beside interest and fee that rest on no day entered: they grow until the return is filed."""
        c = self.c
        if key not in ("interest_234a", "interest_234b", "fee_234f", "fee_234i") or not self.totals.get(key):
            return ""
        day = self.first_filed() if key in ("interest_234a", "fee_234f") else self.filing_date()
        if c.expected_filing_date or c.status == "filed" or day != self.as_of() or day <= self.due_date():
            return ""
        return f"if filed on {day:%d-%m-%Y}" if c.status == "approved" else "if filed today"

    def first_filed(self) -> dt.date:
        """When the return was first filed. Lateness (s.234A, s.234F) is that of the original return, not of its correction."""
        c = self.c
        return c.original_filing_date if c.original_filing_date and c.filing_section not in ("139(1)", "139(4)", "139(8A)") else self.filing_date()

    def _advance_tax_exempt(self) -> bool:
        """s.207(2): a resident senior citizen with no business or professional income pays no advance tax."""
        return self.age_band in ("senior", "super_senior") and self.client.residential_status in RESIDENT and not self.totals.get("business")

    def interest234a(self, unpaid_tax) -> Decimal:
        months = months_or_part(self.due_date(), self.first_filed())
        base = round_119a(unpaid_tax)
        if months == 0 or base <= 0:
            return ZERO
        return base * self.rules.param(self.regime, "interest_234_rate") / HUNDRED * months

    def interest234b(self, assessed_tax, advance_paid) -> Decimal:
        assessed_tax, advance_paid = Decimal(assessed_tax), Decimal(advance_paid)
        if self._advance_tax_exempt() or assessed_tax < self.rules.param(self.regime, "advance_tax_threshold"):
            return ZERO
        if advance_paid >= assessed_tax * self.rules.param(self.regime, "interest_234b_min_paid_pct") / HUNDRED:
            return ZERO
        return round_119a(assessed_tax - advance_paid) * self.rules.param(self.regime, "interest_234_rate") / HUNDRED * self.months_234b()

    def months_234b(self) -> int:
        """Months or part of a month from 1 April of the assessment year to the date of filing."""
        filing = self.filing_date()
        return max((filing.year - int(self.c.ay[:4])) * 12 + filing.month - 4 + 1, 0)

    def advance_tax_payments(self) -> list[tuple[dt.date, Decimal]]:
        out = []
        for r in self.rows_by_node.get("advance_tax", []):
            for p in self.outputs.get(r.id, {}).get("payments", []):
                out.append((dt.date.fromisoformat(p["date"]), Decimal(p["amount"])))
        return out

    def instalment_date(self, quarter: str) -> dt.date:
        """Due date of an advance tax instalment (jun, sep, dec, mar) in the previous year."""
        month, day = map(int, self.rules.param_text(self.regime, f"adv_tax_date_{quarter}").split("-"))
        year = int(self.c.ay[:4]) - (1 if month >= 4 else 0)
        return dt.date(year, month, day)

    def interest234c(self, advance_paid) -> Decimal:
        """Works out every instalment (advance_tax.py), keeps the working for the schedule, and returns the total."""
        self.instalments = advance_tax.instalments(self, advance_paid)
        return self.instalments.total

    def fee234f(self, total_income, exempt=ZERO) -> Decimal:
        """`exempt`: what a trust took off u/s 11, 12 or 10(23C). Its return is due if the income before that is above the exemption."""
        total_income = Decimal(total_income)
        if self.first_filed() <= self.due_date():
            return ZERO
        if total_income + Decimal(exempt) <= self.basic_exemption() and not self.rules.has_param(self.regime, "return_due_always"):
            return ZERO  # below the exemption no return is due; a firm, an LLP or a company must file whatever its income
        if total_income <= self.rules.param(self.regime, "fee_234f_small_income_limit"):
            return self.rules.param(self.regime, "fee_234f_small")
        return self.rules.param(self.regime, "fee_234f")

    def fee234i(self, total_income) -> Decimal:
        """A revised return filed after the date in the rate table."""
        if self.c.filing_section != "139(5)" or self.filing_date().isoformat() <= self.rules.param_text(self.regime, "fee_234i_from"):
            return ZERO
        small = Decimal(total_income) <= self.rules.param(self.regime, "fee_234i_small_income_limit")
        return self.rules.param(self.regime, "fee_234i_small" if small else "fee_234i")


class ScheduleContext:
    """What a schedule's compute() may see: the rules, the regime, the client's age band, its block's master
    fields, and (through value()) the node values it declared in depends_on."""

    def __init__(self, engine: Engine, node: SheetNode, row: ComputationRow, ctx):
        self.engine = engine
        self.node = node
        self.row = row
        self.ctx = ctx
        self.rules = engine.rules
        self.regime = engine.regime
        self.ay = engine.c.ay
        self.age_band = engine.age_band
        self.client = engine.client
        self.block_meta = engine.block_meta(ctx)
        self.extra: dict = {}  # figures a parent schedule hands to the calculators of its rows

    @property
    def is_senior(self) -> bool:
        return self.age_band in ("senior", "super_senior")

    def value(self, key: str) -> Decimal:
        return self.engine._resolver(self.node, self.ctx, {})(key)

    def resolver(self, local: dict | None = None):
        return self.engine._resolver(self.node, self.ctx, local or {})

    def functions(self):
        return self.engine._functions(self.node, self.ctx)

    def capped(self, section: str, amount, **local) -> Decimal:
        local = {k: Decimal(v) if not isinstance(v, Decimal) else v for k, v in local.items()}
        return self.rules.capped(self.regime, section, amount, self.resolver(local), self.functions())

    def allowed(self, section: str) -> bool:
        return self.rules.allowed(self.regime, section)

    def param(self, key: str) -> Decimal:
        return self.rules.param(self.regime, key)

    def param_text(self, key: str) -> str:
        return self.rules.param_text(self.regime, key)


LIVE_NAMES = {"fee_234i_from", "due_date", "filing_date", "months_234a", "months_234b", "surcharge_rate", "surcharge_above"}
# rows of the sheet behind which a read-only schedule stands: schedule_code -> what builds it
STATEMENTS = {"statement_234c": advance_tax.statement}
ENGINE_FUNCTION_NAMES = {
    "param", "text_is", "capped", "allowed", "out", "count", "rows", "meta", "any_meta", "slab_tax", "tax_on_normal", "ltcg112a_tax",
    "royalty_tax", "rebate87a", "min_tax_arises", "min_tax_charges", "surcharge_amount", "round288a", "round288b", "interest234a", "interest234b", "interest234c",
    "fee234f", "fee234i", "rupee", "own_house_interest",
}
