"""
Documents issued (table 13 of GSTR-1), held against the numbers that are in the return (stage 6G, D11).

A number is text and digits: INV/25-26/0017. In a series one group of digits runs and everything else stays the same. Which
group runs is seen from the numbers themselves: the one that leaves the fewest series.

  span()         how many numbers a series has, where that can be said
  suggested()    series for the numbers that no line of the table has yet
  remarks()      numbers outside the series, gaps, two series over each other, a break after the series of the last return
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import sums
from .models import DELETING, GstConsumerSale, GstDocument, GstExport, GstInvoice, GstLargeSale, GstNote, GstNoteUnregistered, GstReturn
from .periods import QUARTER, financial_year
from .reading import once

INVOICES, DEBIT_NOTES, CREDIT_NOTES = GstDocument.INVOICES, GstDocument.DEBIT_NOTES, GstDocument.CREDIT_NOTES
CALLED = dict(GstDocument.DOCUMENTS + GstDocument.CHALLANS)
SHOWN = 8  # numbers named in a sentence
DIGITS = re.compile(r"\d+|\D+")


def _parts(number: str) -> list[str]:
    return DIGITS.findall(number)


@dataclass(frozen=True)
class Series:
    """The numbers from low to high; before and after is what stays the same."""
    before: tuple[str, ...]
    after: tuple[str, ...]
    low: int
    high: int

    @property
    def count(self) -> int:
        return self.high - self.low + 1

    def at(self, number: str) -> int | None:
        """The running number, if this number has the shape of the series."""
        parts, i = _parts(number), len(self.before)
        if len(parts) != i + 1 + len(self.after) or not parts[i].isdigit() or tuple(parts[:i]) != self.before or tuple(parts[i + 1:]) != self.after:
            return None
        return int(parts[i])

    def same(self, other: Series) -> bool:
        return (self.before, self.after) == (other.before, other.after)


def between(first: str, last: str) -> Series | None:
    """None: the two do not belong to one series, or it cannot be said which digits run."""
    a, b = _parts(first), _parts(last)
    if len(a) != len(b):
        return None
    differs = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
    if not differs:
        differs = [i for i, x in enumerate(a) if x.isdigit()][-1:]
    if len(differs) != 1 or not (a[differs[0]].isdigit() and b[differs[0]].isdigit()):
        return None
    i = differs[0]
    return Series(tuple(a[:i]), tuple(a[i + 1:]), int(a[i]), int(b[i])) if int(a[i]) <= int(b[i]) else None


def span(row: GstDocument) -> int | None:
    found = between(row.from_no, row.to_no)
    return found.count if found else 1 if row.from_no == row.to_no else None


# ---------------------------------------------------------------- the numbers of the return

def _returns(ret: GstReturn) -> list[GstReturn]:
    """The return of a quarter lists the documents that went with IFF too: IFF has no such table."""
    if ret.form != "GSTR1" or ret.period_type != QUARTER:
        return [ret]
    return [*ret.registration.returns.filter(form="IFF", period_start__gte=ret.period_start, period_end__lte=ret.period_end), ret]


def numbers(ret: GstReturn) -> dict[str, list[str]]:
    """The numbers issued in the period, by the nature of the document. Not amendments, nor what was left out of an earlier
    period: those were issued then."""
    return once(("numbers issued", ret.pk), lambda: _numbers(ret))


def _numbers(ret) -> dict[str, list[str]]:
    from .entries import tables_of
    out: dict[str, set] = {}
    for one in _returns(ret):
        there = tables_of(one)
        for model in (GstInvoice, GstLargeSale, GstExport, GstNote, GstNoteUnregistered):
            if model not in there:
                continue
            note = model in (GstNote, GstNoteUnregistered)
            mine = model.objects.filter(ret=one, doc_date__gte=ret.period_start, original_no="").exclude(portal_state=DELETING)
            for number, kind in mine.values_list("doc_no", "note_type" if note else "ret__form"):
                out.setdefault({"C": CREDIT_NOTES, "D": DEBIT_NOTES}[kind] if note else INVOICES, set()).add(number)
    return {nature: sorted(found) for nature, found in sorted(out.items())}


def found_in(some: list[str]) -> list[tuple[str, str, Series | None, list[str]]]:
    """(first number, last number, the series, the numbers in it) for some numbers."""
    shapes: dict[tuple, list[list[str]]] = {}
    for number in some:
        parts = _parts(number)
        shapes.setdefault(tuple("#" if p.isdigit() else p for p in parts), []).append(parts)
    out = []
    for shape, held in shapes.items():
        groups = [i for i, p in enumerate(shape) if p == "#"]
        if not groups:
            out += [("".join(p), "".join(p), None, ["".join(p)]) for p in held]
            continue
        rest = lambda parts, i: (tuple(parts[:i]), tuple(parts[i + 1:]))  # noqa: E731
        runs = min(reversed(groups), key=lambda i: len({rest(p, i) for p in held}))  # the last group, unless another leaves fewer series
        series: dict[tuple, list[list[str]]] = {}
        for parts in held:
            series.setdefault(rest(parts, runs), []).append(parts)
        for (before, after), of in series.items():
            of.sort(key=lambda p, i=runs: int(p[i]))
            out.append(("".join(of[0]), "".join(of[-1]), Series(before, after, int(of[0][runs]), int(of[-1][runs])), ["".join(p) for p in of]))
    return sorted(out, key=lambda x: x[0])


def _missing(series: Series, there: list[str]) -> tuple[int, list[str]]:
    """(how many numbers of a series are not among these, the first of them)."""
    mine = [x for x in there if series.at(x) is not None]  # others can have another shape altogether
    held = {n for x in mine if series.low <= (n := series.at(x)) <= series.high}
    running = [_parts(x)[len(series.before)] for x in mine]
    named, width = [], max(map(len, running)) if any(p.startswith("0") for p in running) else 0
    n = series.low
    while n <= series.high and len(named) < SHOWN and len(held) < series.count:
        if n not in held:
            named.append("".join((*series.before, str(n).zfill(width), *series.after)))
        n += 1
    return series.count - len(held), named


def _named(some: list[str], n: int) -> str:
    return ", ".join(some[:SHOWN]) + (f" and {n - min(len(some), SHOWN)} more" if n > min(len(some), SHOWN) else "")


# ---------------------------------------------------------------- against the table

def _typed(ret: GstReturn) -> list[GstDocument]:
    return once(("series typed", ret.pk), lambda: list(GstDocument.objects.filter(ret=ret).exclude(portal_state=DELETING).order_by("nature", "from_no", "id")))


def _covers(row: GstDocument, number: str) -> bool:
    series = between(row.from_no, row.to_no)
    if series is None:
        return number in (row.from_no, row.to_no)
    n = series.at(number)
    return n is not None and series.low <= n <= series.high


def _outside(ret: GstReturn) -> dict[str, list[str]]:
    rows = _typed(ret)
    return {nature: left for nature, some in numbers(ret).items() if (left := [x for x in some if not any(r.nature == nature and _covers(r, x) for r in rows)])}


def suggested(ret: GstReturn) -> list[dict]:
    """A line for each series that is not in the table: it is entered with one click, and corrected like any other."""
    out = []
    for nature, left in _outside(ret).items():
        for first, last, series, there in found_in(left):
            lacks, named = _missing(series, there) if series else (0, [])
            total = series.count if series else 1
            out.append({"nature": nature, "label": CALLED[nature], "from_no": first, "to_no": last, "total": total, "found": len(there), "missing": lacks,
                        "text": f"{len(there)} in this return." + (f" Not in it: {_named(named, lacks)}." if lacks else "")})
    return out


def _sold_to_consumers(ret: GstReturn) -> bool:
    from .entries import tables_of
    return any(GstConsumerSale in tables_of(one) for one in _returns(ret))


def remarks(ret: GstReturn) -> list[tuple[str, str]]:
    """(level, sentence) about the series that are entered. Nothing is said about an empty table: that it is needed is said
    elsewhere."""
    rows, out = _typed(ret), []
    if not rows:
        return out
    issued, consumers = numbers(ret), _sold_to_consumers(ret)
    for nature, left in _outside(ret).items():
        out.append(("warning", f"{CALLED[nature]}: {_named(left, len(left))} {'is' if len(left) == 1 else 'are'} in this return but in no series here."))
    before = _before(ret, {r.nature for r in rows})
    for i, row in enumerate(rows):
        called, series = f"{CALLED[row.nature]} {row.from_no} to {row.to_no}", between(row.from_no, row.to_no)
        if series is None:
            if row.from_no != row.to_no:
                out.append(("note", f"{called}: these two are not the first and the last of one series, so nothing about it could be checked."))
            continue
        if series.count != row.total:
            out.append(("warning", f"{called}: that is {series.count} number{'s' if series.count != 1 else ''}, but the total count says {row.total}."))
        elif row.nature in (INVOICES, DEBIT_NOTES, CREDIT_NOTES):
            lacks, named = _missing(series, issued.get(row.nature, []) or [row.from_no])
            lacks = lacks if issued.get(row.nature) else series.count
            if lacks > row.cancelled:
                sales = consumers and row.nature == INVOICES
                out.append(("note" if sales else "warning", f"{called}: {lacks - row.cancelled} of its numbers {'are' if lacks - row.cancelled != 1 else 'is'} neither in this return nor counted as cancelled"
                            f"{' (' + _named(named, lacks) + ')' if issued.get(row.nature) and not row.cancelled else ''}. {'They can be sales in B2C (others), which are entered as totals.' if sales else 'Is a document missing, or was it cancelled?'}"))
        for other in rows[i + 1:]:
            second = between(other.from_no, other.to_no) if other.nature == row.nature else None
            if second and second.same(series) and second.low <= series.high and series.low <= second.high:
                out.append(("warning", f"{called} and {other.from_no} to {other.to_no} have numbers in common: they would be counted twice."))
        out += _after(called, series, [s for s in before.get(row.nature, []) if s[0].same(series)])
    return out


def _before(ret: GstReturn, natures: set[str]) -> dict[str, list[tuple[Series, GstDocument]]]:
    """The series of the return before this one, in the same financial year: most firms begin again in April."""
    last = ret.registration.returns.filter(form="GSTR1", period_end__lt=ret.period_start).order_by("-period_end").first()
    if last is None or ret.form != "GSTR1" or financial_year(last.period_end) != financial_year(ret.period_start):
        return {}
    out: dict[str, list] = {}
    for row in GstDocument.objects.filter(ret=last, nature__in=natures).select_related("ret"):
        series = between(row.from_no, row.to_no)
        if series:
            out.setdefault(row.nature, []).append((series, row))
    return out


def _after(called: str, series: Series, before: list[tuple[Series, GstDocument]]) -> list[tuple[str, str]]:
    if not before:
        return []
    last, row = max(before, key=lambda x: x[0].high)
    if series.low <= last.high:
        return [("warning", f"{called} begins before the end of the series in {row.ret}, which goes to {row.to_no}.")]
    if series.low > last.high + 1:
        n = series.low - last.high - 1
        return [("warning", f"{called}: {n} number{'s' if n != 1 else ''} after {row.to_no}, the last one in {row.ret}, {'are' if n != 1 else 'is'} in neither return.")]
    return []


def needed(ret: GstReturn, held: dict) -> bool:
    """Whether the table has to be filled: there are supplies, here or in the IFF of the quarter, and no line in it."""
    if _typed(ret):
        return False
    if any(k not in (*sums.NOT_IN_TOTAL, "ADV") for k in held) or "ECO" in held:
        return True
    return any(numbers(ret).values())
