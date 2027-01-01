"""
The sums of one document, in its own currency. Nothing here reads the database: a form that is being typed is summed the same
way as a document that is saved.

A document is a dict here, `d`, with short names:
  t kind · id key · no number · date · due · party · pos place of supply · inter IGST · lut · nogst · rcm reverse charge · incl rates
  with tax · dd discount of the document in % · dd_rs the same in rupees · ship · adj · round False: no rounding · cur currency when
  it is not the rupee · fx its rate · tds {code, rate, amt} · tcs {rate} · lines
  taxes {c, s, i, x}: the tax as an imported paper has it, when that differs by paise from the sum of our lines
  a line: item · acc · qty · rate · disc % · disc_rs · gst rate, None when there is none · cess % · itc · cc · landed

Money is rounded half up to two places, CGST and SGST each from half the rate (brief, H2).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

CENT, ONE, ZERO, HUNDRED = Decimal("0.01"), Decimal(1), Decimal(0), Decimal(100)


def D(x) -> Decimal:
    if isinstance(x, Decimal):
        return x
    if x is None or x == "" or x is False:
        return ZERO
    return Decimal(str(x).replace(",", ""))


def r2(x: Decimal) -> Decimal:
    return x.quantize(CENT, ROUND_HALF_UP)


def r0(x: Decimal) -> Decimal:
    return x.quantize(ONE, ROUND_HALF_UP)


def allowed(itc) -> bool:
    """Whether the input tax of a purchase line may be taken."""
    return not str(itc or "").startswith(("no", "Ineligible"))


@dataclass
class Line:
    net: Decimal = ZERO
    c: Decimal = ZERO
    s: Decimal = ZERO
    i: Decimal = ZERO
    x: Decimal = ZERO  # cess
    ok: bool = True
    extra: Decimal = ZERO  # its part of the landed cost
    landed: bool = False

    @property
    def tax(self):
        return self.c + self.s + self.i + self.x

    @property
    def cost(self):
        """What stands in the account of the line: tax that cannot be taken joins it."""
        return self.net + (ZERO if self.ok else self.tax)


@dataclass
class Sums:
    lines: list[Line]
    gross: Decimal
    sub: Decimal
    ship: Decimal
    adj: Decimal
    cg: Decimal
    sg: Decimal
    ig: Decimal
    cess: Decimal
    by: list = field(default_factory=list)  # one for each rate: {name, rate, net, c, s, i}
    round: Decimal = ZERO
    total: Decimal = ZERO
    tds: Decimal = ZERO
    tcs: Decimal = ZERO

    @property
    def dis(self):
        return self.gross - self.sub

    @property
    def tax(self):
        return self.cg + self.sg + self.ig + self.cess

    @property
    def due(self):
        return self.total - self.tds


def calc(d: dict) -> Sums:
    inter, free = bool(d.get("inter")), bool(d.get("lut") or d.get("nogst"))
    rows = d.get("lines") or []
    first = [r2(D(l.get("qty")) * D(l.get("rate")) * (1 - D(l.get("disc")) / HUNDRED) - D(l.get("disc_rs"))) for l in rows]
    cut = 1 - D(d.get("dd")) / HUNDRED
    if D(d.get("dd_rs")) and sum(first):
        cut -= D(d["dd_rs"]) / sum(first)
    gross = sub = cg = sg = ig = xs = ZERO
    by: dict = {}
    lines = []
    for l, g0 in zip(rows, first):
        net, g = r2(g0 * cut), ZERO if free else D(l.get("gst"))
        cess = ZERO if free or not g else D(l.get("cess"))
        part = HUNDRED + g + cess
        if d.get("incl") and g:
            gross, net = gross + r2(g0 * HUNDRED / part), r2(net * HUNDRED / part)
        else:
            gross += g0
        c = s = i = ZERO
        if g and inter:
            i = r2(net * g / HUNDRED)
        elif g:
            c = s = r2(net * g / 200)
        x = r2(net * cess / HUNDRED)
        sub, cg, sg, ig, xs = sub + net, cg + c, sg + s, ig + i, xs + x
        if g or (l.get("gst") is not None and D(l.get("gst")) == 0):
            k = by.setdefault(("IGST" if inter else "GST", g), {"name": f"{'IGST' if inter else 'GST'}{g.normalize():f}", "rate": g, "net": ZERO, "c": ZERO, "s": ZERO, "i": ZERO})
            k["net"] += net; k["c"] += c; k["s"] += s; k["i"] += i
        lines.append(Line(net, c, s, i, x, allowed(l.get("itc")), landed=bool(l.get("landed"))))
    if d.get("taxes"):
        cg, sg, ig, xs = _taxes(d["taxes"], lines, by, [cg, sg, ig, xs])
    _land(rows, lines)
    ship, adj = D(d.get("ship")), D(d.get("adj"))
    out = Sums(lines, gross, sub, ship, adj, cg, sg, ig, xs, list(by.values()))
    raw = sub + ship + adj + (ZERO if d.get("rcm") else out.tax)
    if d.get("tcs"):
        out.tcs = D(d["tcs"].get("amt")) if d["tcs"].get("amt") not in (None, "") else r0(raw * D(d["tcs"].get("rate")) / HUNDRED)
        raw += out.tcs
    out.total = raw if d.get("round") is False or d.get("cur") else r0(raw)
    out.round = out.total - raw
    if d.get("tds"):
        t = d["tds"]
        out.tds = D(t["amt"]) if t.get("amt") not in (None, "") else r0(sub * D(t.get("rate")) / HUNDRED)
    return out


def _taxes(said: dict, lines: list[Line], by: dict, have: list[Decimal]) -> list[Decimal]:
    """Other software rounds the tax of the whole paper, here it is rounded line by line: the paise go to the largest line."""
    big = max((l for l in lines if l.tax), key=lambda l: abs(l.net), default=None)
    row = max(by.values(), key=lambda k: abs(k["net"]), default=None)
    for n, k in enumerate("csix"):
        gap = D(said.get(k)) - have[n]
        if big is None or not gap or abs(gap) > ONE:
            continue
        setattr(big, k, getattr(big, k) + gap)
        have[n] += gap
        if row is not None and k != "x":
            row[k] += gap
    return have


def _land(rows: list, lines: list[Line]):
    """Freight, loading and the like, ticked as landed cost, join the goods of the same bill in the ratio of their value."""
    more = sum((a.cost for a in lines if a.landed), ZERO)
    goods = [a for l, a in zip(rows, lines) if l.get("item") and not a.landed]
    whole = sum((a.net for a in goods), ZERO)
    if not more or not whole:
        for a in lines:
            a.landed = False
        return
    left = more
    for a in goods[:-1]:
        a.extra = r2(more * a.net / whole)
        left -= a.extra
    goods[-1].extra = left
