"""
A cell of an added-up row: a number, or a formula like a spreadsheet's.

    =R1+R4-R9          this column of records 1, 4 and 9 of the document
    =SUM(R1:R5,R9)     the same for a range
    =ROWS()-1500       this column of the rows above that go into it
    =125000*2/3        plain arithmetic

Only this can be written. It is read here step by step; nothing is ever run as a program.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from decimal import Decimal, DivisionByZero, InvalidOperation

from apps.core.exceptions import BusinessRuleError

from ..entries import TOO_LARGE

TOKEN = re.compile(r"\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<rec>R\d+)|(?P<fn>SUM|ROWS)\b|(?P<op>[-+*/(),:]))", re.I)
LONGEST = 2000
DEEPEST = 30
SHOWN = 10  # characters of what is not understood
ROWS = "=ROWS()"


class _Reader:
    def __init__(self, text: str, record: Callable[[int], Decimal], rows: Callable[[], Decimal]):
        self.text, self.record, self.rows, self.used, self.deep = text, record, rows, set(), 0
        self.tokens, at = [], 0
        body = text.rstrip()
        while at < len(body):
            m = TOKEN.match(body, at)
            if not m:
                raise self.wrong(body[at:at + SHOWN].strip())
            self.tokens.append((m.lastgroup, m[m.lastgroup].upper()))
            at = m.end()
        self.at = 0

    def wrong(self, what: str) -> BusinessRuleError:
        return BusinessRuleError(f"Formula ={self.text}: '{what}' is not understood. Write for example =R1+R4-R9, =SUM(R1:R5) or =ROWS()-1500.", code="formula")

    def peek(self) -> str:
        return self.tokens[self.at][1] if self.at < len(self.tokens) else ""

    def take(self, want: str = "") -> tuple[str, str]:
        if self.at >= len(self.tokens):
            raise self.wrong("the end")
        kind, text = self.tokens[self.at]
        if want and text != want:
            raise self.wrong(text)
        self.at += 1
        return kind, text

    def of_record(self, text: str) -> Decimal:
        n = int(text[1:])
        self.used.add(n)
        return self.record(n)

    def sum(self) -> Decimal:
        n = self.product()
        while self.peek() in ("+", "-"):
            _, op = self.take()
            m = self.product()
            n = n + m if op == "+" else n - m
        return n

    def product(self) -> Decimal:
        n = self.one()
        while self.peek() in ("*", "/"):
            _, op = self.take()
            m = self.one()
            n = n * m if op == "*" else n / m
        return n

    def one(self) -> Decimal:
        self.deep += 1
        if self.deep > DEEPEST:
            raise self.wrong("so many brackets")
        try:
            kind, text = self.take()
            if text in ("-", "+"):
                return -self.one() if text == "-" else self.one()
            if kind == "num":
                return Decimal(text)
            if kind == "rec":
                return self.of_record(text)
            if text == "(":
                n = self.sum()
                self.take(")")
                return n
            if text == "ROWS":
                self.take("("), self.take(")")
                return self.rows()
            if text == "SUM":
                return self.listed()
            raise self.wrong(text)
        finally:
            self.deep -= 1

    def listed(self) -> Decimal:
        self.take("(")
        n = Decimal(0)
        while True:
            kind, text = self.take()
            if kind == "rec" and self.peek() == ":":
                self.take(":")
                kind, last = self.take()
                if kind != "rec" or int(last[1:]) < int(text[1:]) or int(last[1:]) - int(text[1:]) > LONGEST:
                    raise self.wrong(f"{text}:{last}")
                n += sum((self.of_record(f"R{i}") for i in range(int(text[1:]), int(last[1:]) + 1)), Decimal(0))
            else:
                self.at -= 1
                n += self.sum()
            if self.peek() != ",":
                self.take(")")
                return n
            self.take(",")


def work_out(text: str, record: Callable[[int], Decimal], rows: Callable[[], Decimal]) -> tuple[Decimal, set[int]]:
    """The value of a cell, and the records it is made from."""
    t = str(text or "").strip()
    if not t.startswith("="):
        try:
            n = Decimal(t.replace(",", "") or 0)
        except InvalidOperation:
            n = Decimal("NaN")
        if not n.is_finite():
            raise BusinessRuleError(f"'{text}' is not a number. A formula begins with =.", code="formula")
        return _within(n), set()
    if len(t) > LONGEST:
        raise BusinessRuleError("This formula is too long.", code="formula")
    reader = _Reader(t[1:], record, rows)
    try:
        n = reader.sum()
    except (DivisionByZero, InvalidOperation):
        raise BusinessRuleError(f"Formula {t}: it divides by nothing.", code="formula") from None
    if reader.at < len(reader.tokens):
        raise reader.wrong(reader.peek())
    return _within(n).quantize(Decimal("0.01")), reader.used


def _within(n: Decimal) -> Decimal:
    if abs(n) >= TOO_LARGE:
        raise BusinessRuleError("This number is too large.", code="formula")
    return n


def adding(numbers: list[int]) -> str:
    """The formula that adds these records: R1+R4, or with ranges if there are many."""
    numbers = sorted(numbers)
    if len(numbers) < 4:
        return "=" + "+".join(f"R{n}" for n in numbers)
    runs = [[numbers[0], numbers[0]]]
    for n in numbers[1:]:
        if n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return f"=SUM({','.join(f'R{a}:R{b}' if a != b else f'R{a}' for a, b in runs)})"
