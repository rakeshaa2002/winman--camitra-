"""
A restricted formula evaluator for rule and sheet formulas stored in the database.

Never Python eval(): a database row must not be able to execute code. A formula is parsed with the ast module and
every node is checked against a whitelist before anything runs:

  numbers (read from the source text, so 0.14 is exactly Decimal("0.14")), 'strings' (only as function arguments),
  names (looked up through a resolver the caller supplies), + - * /, unary -, comparisons, and/or/not,
  "a if condition else b", and calls to functions the caller allows by name (min, max, abs are always there).

No attributes, subscripts, lambdas, comprehensions, keyword arguments, ** or imports. All arithmetic is Decimal.
"""
from __future__ import annotations

import ast
import operator
from decimal import Decimal, DivisionByZero, InvalidOperation, localcontext
from functools import lru_cache
from typing import Callable, Mapping

MAX_SOURCE = 2000
MAX_DEPTH = 60


class FormulaError(Exception):
    pass


_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_CMPOPS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Compare, ast.BoolOp, ast.IfExp, ast.Call, ast.Name, ast.Load,
    ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd, ast.Not, ast.And, ast.Or,
    *_CMPOPS.keys(),
)


def _to_decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return Decimal(1) if value else Decimal(0)
    if isinstance(value, int):
        return Decimal(value)
    if value is None:
        return Decimal(0)
    if isinstance(value, str):
        raise FormulaError(f"text {value!r} used where a number is needed")
    raise FormulaError(f"unsupported value {value!r}")


def _builtin_min(*args):
    if not args:
        raise FormulaError("min() needs at least one value")
    return min(_to_decimal(a) for a in args)


def _builtin_max(*args):
    if not args:
        raise FormulaError("max() needs at least one value")
    return max(_to_decimal(a) for a in args)


def _builtin_abs(x):
    return abs(_to_decimal(x))


BUILTINS: dict[str, Callable] = {"min": _builtin_min, "max": _builtin_max, "abs": _builtin_abs}


class Formula:
    """A parsed, validated formula. Create with Formula.compile(text) (cached)."""

    def __init__(self, source: str):
        if source is None or not str(source).strip():
            raise FormulaError("empty formula")
        source = str(source).strip()
        if len(source) > MAX_SOURCE:
            raise FormulaError("formula too long")
        self.source = source
        try:
            tree = ast.parse(source, mode="eval")
        except SyntaxError as exc:
            raise FormulaError(f"syntax error in {source!r}: {exc.msg}") from exc
        self.names: set[str] = set()
        self.calls: list[tuple[str, list]] = []  # (function, [literal string args]) for dependency analysis
        self._check(tree, 0)
        self.tree = tree

    @staticmethod
    @lru_cache(maxsize=4096)
    def compile(source: str) -> "Formula":
        return Formula(source)

    def _check(self, node, depth):
        if depth > MAX_DEPTH:
            raise FormulaError("formula nested too deeply")
        if not isinstance(node, _ALLOWED_NODES):
            raise FormulaError(f"'{type(node).__name__}' is not allowed in a formula ({self.source!r})")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float, str, bool)):
            raise FormulaError(f"constant {node.value!r} not allowed")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise FormulaError("only plain function calls are allowed")
            if node.keywords:
                raise FormulaError("keyword arguments are not allowed")
            if any(isinstance(a, ast.Starred) for a in node.args):
                raise FormulaError("* arguments are not allowed")
            literal_args = [a.value if isinstance(a, ast.Constant) else None for a in node.args]
            self.calls.append((node.func.id, literal_args))
            for a in node.args:
                self._check(a, depth + 1)
            return
        if isinstance(node, ast.Name):
            if node.id.startswith("_"):
                raise FormulaError("names may not start with an underscore")
            self.names.add(node.id)
        for child in ast.iter_child_nodes(node):
            self._check(child, depth + 1)

    def function_names(self) -> set[str]:
        return {c[0] for c in self.calls}

    def variable_names(self) -> set[str]:
        """Names used as values (function names excluded)."""
        return self.names - self.function_names()

    def evaluate(self, resolve: Callable[[str], object] | Mapping, functions: Mapping[str, Callable] | None = None) -> Decimal:
        funcs = dict(BUILTINS)
        if functions:
            funcs.update(functions)
        lookup = resolve.__getitem__ if isinstance(resolve, Mapping) else resolve
        with localcontext() as ctx:
            ctx.prec = 34
            ctx.traps[DivisionByZero] = True
            ctx.traps[InvalidOperation] = True
            try:
                return _to_decimal(self._eval(self.tree.body, lookup, funcs))
            except (DivisionByZero, InvalidOperation, ZeroDivisionError) as exc:
                raise FormulaError(f"arithmetic error in {self.source!r}: division by zero or invalid value") from exc

    def _eval(self, node, lookup, funcs):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return node.value
            if isinstance(node.value, (int, float)):
                text = ast.get_source_segment(self.source, node) or repr(node.value)
                return Decimal(text.replace("_", ""))
            return node.value  # str: only meaningful as a function argument
        if isinstance(node, ast.Name):
            if node.id in ("True", "False"):
                return node.id == "True"
            try:
                return lookup(node.id)
            except KeyError as exc:
                raise FormulaError(f"unknown name '{node.id}' in {self.source!r}") from exc
        if isinstance(node, ast.BinOp):
            return _BINOPS[type(node.op)](_to_decimal(self._eval(node.left, lookup, funcs)),
                                          _to_decimal(self._eval(node.right, lookup, funcs)))
        if isinstance(node, ast.UnaryOp):
            val = self._eval(node.operand, lookup, funcs)
            if isinstance(node.op, ast.Not):
                return not _truthy(val)
            return -_to_decimal(val) if isinstance(node.op, ast.USub) else _to_decimal(val)
        if isinstance(node, ast.Compare):
            left = self._eval(node.left, lookup, funcs)
            for op, comp in zip(node.ops, node.comparators):
                right = self._eval(comp, lookup, funcs)
                lv, rv = (left, right) if isinstance(left, str) and isinstance(right, str) else (_to_decimal(left), _to_decimal(right))
                if not _CMPOPS[type(op)](lv, rv):
                    return False
                left = right
            return True
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result = True
                for v in node.values:
                    result = self._eval(v, lookup, funcs)
                    if not _truthy(result):
                        return result
                return result
            result = False
            for v in node.values:
                result = self._eval(v, lookup, funcs)
                if _truthy(result):
                    return result
            return result
        if isinstance(node, ast.IfExp):
            return self._eval(node.body if _truthy(self._eval(node.test, lookup, funcs)) else node.orelse, lookup, funcs)
        if isinstance(node, ast.Call):
            name = node.func.id
            if name not in funcs:
                raise FormulaError(f"function '{name}' is not allowed")
            args = [self._eval(a, lookup, funcs) for a in node.args]
            return funcs[name](*args)
        raise FormulaError(f"cannot evaluate {type(node).__name__}")  # pragma: no cover - blocked by _check


def _truthy(v) -> bool:
    if isinstance(v, (bool, str)):
        return bool(v)
    return _to_decimal(v) != 0


def evaluate(source: str, variables: Mapping | Callable, functions: Mapping[str, Callable] | None = None) -> Decimal:
    return Formula.compile(source).evaluate(variables, functions)
