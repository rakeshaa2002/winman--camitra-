"""
Form 16 parsing by anchor labels.

THE ANCHOR-MATCHING APPROACH
  Form 16 Part B wording is fixed by Rule 31 (the notified form), but where the words sit on the page is not: TRACES
  versions, employer-generated Part B and wrapped lines all move things. So no fixed coordinates. The PDF's words are
  read with their positions (pdfplumber), grouped into visual lines, and each field is found by its label: a regular
  expression over the line text ("Salary as per provisions contained in section 17(1)", "Tax on employment under
  section 16(iii)"). The figure is the right-most amount on that line to the right of the label; if the label wraps,
  the next line is tried. Section numbers inside labels (17(1), 10(13A), 80CCD(1B)) are not amounts: an amount token
  is digits with optional Indian / western commas and up to two decimals, standing alone as a word. The page and the
  word's box are kept so the review screen can highlight exactly what was read.

HOW CONFIDENCE IS SCORED (per field, never per document)
  start  0.97  label found and the amount on the same line
         0.85  amount found on the line below a wrapped label
         0.75  only a looser fallback label matched
  then   -0.15 when the certificate is not a TRACES one (employer-generated Part B varies more)
         capped at 0.60 when the text came from OCR
         cross-checks: 1(d) must equal 1(a)+1(b)+1(c); 3 must equal 1(d)-2(h); 6 must equal 3+1(e)-5. A failed check
         drops every figure in it to 0.55, so they demand attention; a passed check lifts them to at least 0.95.
  Fields at or above 0.90 are pre-ticked on the review screen; everything below must be looked at. Nothing posts
  without every field ticked by a person.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

PAN_RE = re.compile(r"\b([A-Z]{5}[0-9]{4}[A-Z])\b")
TAN_RE = re.compile(r"\b([A-Z]{4}[0-9]{5}[A-Z])\b")
AMOUNT_TOKEN = re.compile(r"^\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d{1,2})?\)?$")
DATE_RE = re.compile(r"\b(\d{1,2})[-/ ]([A-Za-z]{3}|\d{1,2})[-/ ](\d{4})\b")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
PRE_TICK = Decimal("0.90")


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    page: int


@dataclass
class Line:
    page: int
    words: list[Word] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def top(self) -> float:
        return min(w.top for w in self.words)


@dataclass
class Found:
    key: str
    label: str
    kind: str
    value: str = ""
    text: str = ""
    page: int | None = None
    bbox: list | None = None
    confidence: Decimal = Decimal("0")
    method: str = "not found"


# (key, label on the review screen, kind, [patterns, best first], part)  -- order = Part B order on the form
FIELDS = [
    ("s17_1", "1(a) Salary as per section 17(1)", "amount", [r"section\s*17\s*\(\s*1\s*\)", r"salary as per provisions"], "B"),
    ("s17_2", "1(b) Value of perquisites u/s 17(2)", "amount", [r"section\s*17\s*\(\s*2\s*\)", r"value of perquisites"], "B"),
    ("s17_3", "1(c) Profits in lieu of salary u/s 17(3)", "amount", [r"section\s*17\s*\(\s*3\s*\)", r"profits in lieu of salary"], "B"),
    ("gross_total", "1(d) Total", "amount", [r"^\(?d\)?\s*total\b"], "B"),
    ("other_employer", "1(e) Salary from other employer(s)", "amount", [r"salary received from other employer"], "B"),
    ("ex_10_5", "2(a) Travel concession u/s 10(5)", "amount", [r"section\s*10\s*\(\s*5\s*\)", r"travel concession"], "B"),
    ("ex_10_10", "2(b) Gratuity u/s 10(10)", "amount", [r"section\s*10\s*\(\s*10\s*\)(?!\s*\(?A)", r"retirement gratuity"], "B"),
    ("ex_10_10a", "2(c) Commuted pension u/s 10(10A)", "amount", [r"section\s*10\s*\(\s*10A\s*\)", r"commuted value of pension"], "B"),
    ("ex_10_10aa", "2(d) Leave encashment u/s 10(10AA)", "amount", [r"section\s*10\s*\(\s*10AA\s*\)", r"leave salary encashment"], "B"),
    ("ex_10_13a", "2(e) House rent allowance u/s 10(13A)", "amount", [r"section\s*10\s*\(\s*13A\s*\)", r"house rent allowance"], "B"),
    ("ex_other", "2(f) Any other exemption u/s 10", "amount", [r"amount of any other exemption under section\s*10", r"other exemption"], "B"),
    ("ex_total", "2(h) Total exemption u/s 10", "amount", [r"total amount of exemption claimed under section\s*10"], "B"),
    ("salary_current", "3. Salary from current employer", "amount", [r"total amount of salary received from current employer"], "B"),
    ("ded_16ia", "4(a) Standard deduction u/s 16(ia)", "amount", [r"standard deduction under section\s*16\s*\(\s*ia\s*\)", r"standard deduction"], "B"),
    ("ded_16ii", "4(b) Entertainment allowance u/s 16(ii)", "amount", [r"entertainment allowance under section\s*16"], "B"),
    ("ded_16iii", "4(c) Tax on employment u/s 16(iii)", "amount", [r"tax on employment under section\s*16", r"professional tax"], "B"),
    ("ded_16_total", "5. Total deductions u/s 16", "amount", [r"total amount of deductions under section\s*16"], "B"),
    ("income_chargeable", "6. Income chargeable under 'Salaries'", "amount", [r"income chargeable under the head\s*\W?salaries"], "B"),
    ("house_property", "7(a) Income (or loss) from house property reported by the employee", "amount", [r"income \(or admissible loss\) from house property", r"from house property reported by"], "B"),
    ("other_sources", "7(b) Income under the head Other Sources offered for TDS", "amount", [r"income under the head other sources"], "B"),
    ("other_income", "8. Total of other income reported by the employee", "amount", [r"total amount of other income reported"], "B"),
    ("gross_total_income", "9. Gross total income", "amount", [r"^\s*9\.?\s*gross total income", r"gross total income"], "B"),
    ("ded_80c", "10(a) Life insurance, provident fund etc. u/s 80C", "amount", [r"under section\s*80C\b(?!\s*,)"], "B"),
    ("ded_80ccc", "10(b) Pension fund u/s 80CCC", "amount", [r"under section\s*80CCC\b"], "B"),
    ("ded_80ccd1", "10(c) Taxpayer's contribution to pension scheme u/s 80CCD(1)", "amount", [r"under section\s*80CCD\s*\(\s*1\s*\)"], "B"),
    ("ded_80cce", "10(d) Total u/s 80C, 80CCC and 80CCD(1)", "amount", [r"total deduction under section\s*80C\s*,"], "B"),
    ("ded_80ccd1b", "10(e) Pension scheme u/s 80CCD(1B)", "amount", [r"under section\s*80CCD\s*\(\s*1B\s*\)"], "B"),
    ("ded_80ccd2", "10(f) Employer's contribution to pension scheme u/s 80CCD(2)", "amount", [r"under section\s*80CCD\s*\(\s*2\s*\)"], "B"),
    ("ded_80d", "10(g) Health insurance premia u/s 80D", "amount", [r"under section\s*80D\b"], "B"),
    ("ded_80e", "10(h) Interest on loan for higher education u/s 80E", "amount", [r"under section\s*80E\b"], "B"),
    ("ded_80g", "10(i) Donations u/s 80G", "amount", [r"under section\s*80G\b"], "B"),
    ("ded_80tta", "10(j) Interest on savings account u/s 80TTA", "amount", [r"under section\s*80TTA\b"], "B"),
    ("via_total", "11. Deductions under Chapter VI-A", "amount", [r"aggregate of deductible amount under chapter\s*VI"], "B"),
    ("total_taxable", "12. Total taxable income", "amount", [r"total taxable income"], "B"),
    ("tax_on_income", "13. Tax on total income", "amount", [r"^\s*13\.?\s*tax on total income", r"tax on total income"], "B"),
    ("rebate", "14. Rebate u/s 87A", "amount", [r"rebate under section\s*87A"], "B"),
    ("surcharge", "15. Surcharge", "amount", [r"^\s*15\.?\s*surcharge", r"surcharge,? wherever applicable"], "B"),
    ("cess", "16. Health and education cess", "amount", [r"health and education cess"], "B"),
    ("relief_89", "18. Relief u/s 89", "amount", [r"relief under section\s*89"], "B"),
    ("net_tax_payable", "19. Net tax payable", "amount", [r"net tax payable"], "B"),
]
VIA_LINES = ("ded_80c", "ded_80ccc", "ded_80ccd1", "ded_80cce", "ded_80ccd1b", "ded_80ccd2", "ded_80d", "ded_80e", "ded_80g", "ded_80tta")
PART_A_FIELDS = [
    ("employer_name", "Employer name", "text"), ("employer_address", "Employer address", "text"),
    ("tan", "TAN of the deductor", "tan"), ("employee_pan", "PAN of the employee", "pan"),
    ("assessment_year", "Assessment year", "text"), ("period_from", "Period with employer: from", "date"),
    ("period_to", "Period with employer: to", "date"), ("tds_total", "Part A: total tax deducted", "amount"),
    ("employer_regime", "Regime used by the employer", "regime"),
]


# Form 12BA, the statement of perquisites: (key, name, what its line begins with), in the order of the form
PERQUISITES = [
    ("accommodation", "Accommodation", r"accommodation"), ("cars", "Cars / other automotive", r"cars?\b"),
    ("servants", "Sweeper, gardener, watchman or personal attendant", r"sweeper"), ("utilities", "Gas, electricity, water", r"gas\b"),
    ("loans", "Interest free or concessional loans", r"interest[\s-]*free"), ("holiday", "Holiday expenses", r"holiday"),
    ("travel", "Free or concessional travel", r"free or concessional travel"), ("meals", "Free meals", r"free meals?"),
    ("education", "Free education", r"free (or concessional )?education"), ("gifts", "Gifts, vouchers, etc.", r"gifts?\b"),
    ("credit_card", "Credit card expenses", r"credit card"), ("club", "Club expenses", r"club"),
    ("asset_use", "Use of movable assets by employees", r"use of mov"), ("asset_transfer", "Transfer of assets to employees", r"transfer of"),
    ("any_other", "Value of any other benefit, amenity, service or privilege", r"value of any other"),
    ("startup_options", "Stock options of an eligible start-up", r"stock options allotted"), ("options", "Stock options", r"stock options"),
    ("fund_excess", "Employer's contribution to funds taxable u/s 17(2)(vii)", r"contribution by employer"),
    ("fund_growth", "Annual accretion to those funds, taxable u/s 17(2)(viia)", r"annual accretion"),
    ("others", "Other benefits or amenities", r"other benefits?"),
]


def to_amount(token: str) -> Decimal | None:
    t = token.strip()
    neg = t.startswith("(") and t.endswith(")") or t.startswith("-")
    t = t.strip("()-").replace(",", "")
    try:
        d = Decimal(t)
    except InvalidOperation:
        return None
    return -d if neg else d


def is_amount(token: str) -> bool:
    return bool(AMOUNT_TOKEN.match(token.strip()))


def lines_from_pages(pages) -> list[Line]:
    lines: list[Line] = []
    for pno, page in enumerate(pages, start=1):
        words = page.extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
        rows: list[Line] = []
        for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
            word = Word(w["text"], float(w["x0"]), float(w["x1"]), float(w["top"]), float(w["bottom"]), pno)
            target = next((ln for ln in rows if abs(ln.words[0].top - word.top) < 3), None)
            if target is None:
                rows.append(Line(pno, [word]))
            else:
                target.words.append(word)
        for ln in rows:
            ln.words.sort(key=lambda w: w.x0)
        rows.sort(key=lambda ln: ln.top)
        lines.extend(rows)
    return lines


def lines_from_text(text: str) -> list[Line]:
    """For OCR text (no positions): one Line per text line, words with dummy positions."""
    out = []
    for ln in text.splitlines():
        ws = [Word(t, i * 10.0, i * 10.0 + 9, 0, 0, 1) for i, t in enumerate(ln.split())]
        if ws:
            out.append(Line(1, ws))
    return out


def _label_end_x(line: Line, match: re.Match) -> float:
    """x position where the matched label ends (to read only amounts to its right)."""
    pos, end_char = 0, match.end()
    for w in line.words:
        start = line.text.find(w.text, pos)
        pos = start + len(w.text)
        if pos >= end_char:
            return w.x1
    return line.words[-1].x1


def _amount_words(words: list[Word], after_x: float) -> list[Word]:
    return [w for w in words if w.x0 >= after_x - 0.5 and is_amount(w.text)]


def find_amount(lines: list[Line], patterns: list[str], start: int = 0) -> tuple[Found | None, int]:
    for rank, pat in enumerate(patterns):
        rx = re.compile(pat, re.I)
        for i in range(start, len(lines)):
            ln = lines[i]
            m = rx.search(ln.text)
            if not m:
                continue
            ws = _amount_words(ln.words, _label_end_x(ln, m))
            # bracketed line references such as "(3)" are not figures; the figure is the right-most amount
            if len(ws) > 1:
                ws = [w for w in ws if not re.fullmatch(r"\(\d{1,2}\)?|\d{1,2}\)", w.text)] or ws
            conf = Decimal("0.97") if rank == 0 else Decimal("0.75")
            method = "same line" if rank == 0 else "fallback label"
            if not ws and i + 1 < len(lines) and lines[i + 1].page == ln.page:
                nxt = lines[i + 1]
                if not re.match(r"^\s*(\(?[a-z]{1,2}\)|\d{1,2}\.)\s", nxt.text, re.I):
                    ws = _amount_words(nxt.words, 0)
                    conf, method = (conf - Decimal("0.12")), "next line"
            if ws:
                w = ws[-1]
                f = Found("", "", "amount", value=format(to_amount(w.text), "f"), text=w.text, page=w.page,
                          bbox=[round(w.x0, 1), round(w.top, 1), round(w.x1, 1), round(w.bottom, 1)], confidence=conf, method=method)
                return f, i
            return Found("", "", "amount", confidence=Decimal("0.50"), method="label without amount",
                         page=ln.page, bbox=[round(ln.words[0].x0, 1), round(ln.words[0].top, 1), round(ln.words[-1].x1, 1), round(ln.words[0].bottom, 1)]), i
    return None, -1


def _parse_date(text: str) -> str:
    m = DATE_RE.search(text)
    if not m:
        return ""
    d, mo, y = m.groups()
    month = MONTHS.get(mo.lower()[:3]) if not mo.isdigit() else int(mo)
    if not month:
        return ""
    return f"{int(y):04d}-{month:02d}-{int(d):02d}"


def _box(words: list[Word]):
    return [round(min(w.x0 for w in words), 1), round(min(w.top for w in words), 1),
            round(max(w.x1 for w in words), 1), round(max(w.bottom for w in words), 1)]


# the title stands on a line of its own; line 1(b) of the certificate only mentions it ("as per Form No. 12BA, wherever applicable")
TITLE_12BA = re.compile(r"[\s\W]*form\s*(no\.?)?\s*:?\s*12\s*BA\b(?!.*(wherever|applicable))[\s\W]*(\[?\(?see\b.*)?$", re.I)


def _form_12ba(lines: list[Line]) -> tuple[int, int]:
    """Where the Form 12BA stands among the lines, (first, end); (0, 0) if there is none."""
    first = next((i for i, ln in enumerate(lines) if TITLE_12BA.match(ln.text) and any(
        re.search(r"perquisite", x.text, re.I) for x in lines[i:i + 12])), None)
    if first is None:
        return 0, 0
    end = next((i for i in range(first + 1, len(lines)) if re.match(r"\s*(PART\s*-?\s*[AB]\b|form\s*(no\.?)?\s*16\b)", lines[i].text, re.I)), len(lines))
    return first, end


def read_perquisites(lines: list[Line]) -> list[dict]:
    """The numbered lines of a Form 12BA that hold a figure: value by the rules, recovered from the employee, taxable."""
    starts = [(i, m.group(2)) for i, ln in enumerate(lines) if (m := re.match(r"\s*(\d{1,2})[.)]?\s+([A-Za-z].*)", ln.text))]
    out = []
    for n, (i, words) in enumerate(starts):
        found = next(((k, name) for k, name, begins in PERQUISITES if re.match(begins, words, re.I)), None)
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        figures = next((ws for ln in lines[i:end] if len(ws := [w for w in ln.words[1:] if is_amount(w.text)]) >= 3), None)
        if found is None or figures is None or any(found[0] == x["key"] for x in out):
            continue
        value, recovered, taxable = figures[-3:]
        a, b, c = (to_amount(w.text) for w in (value, recovered, taxable))
        if a or b or c:
            out.append({"key": found[0], "label": found[1], "value": a, "recovered": b, "taxable": c, "page": value.page, "boxes": [_box([value]), _box([recovered])],
                        "adds_up": a - b == c})
    return out


def parse_lines(lines: list[Line], employer_block: dict | None = None, ocr: bool = False) -> dict:
    text = "\n".join(ln.text for ln in lines)
    is_traces = bool(re.search(r"Certificate No\.|TRACES|Last updated on", text, re.I))
    found: dict[str, Found] = {}
    first, end = _form_12ba(lines)
    perquisites = read_perquisites(lines[first:end])
    lines = lines[:first] + lines[end:]  # it speaks of sections 17(2) and 17(3) too, and must not be taken for Part B

    # ---- Part B
    part_b = next((i for i, ln in enumerate(lines) if re.search(r"PART\s*B", ln.text, re.I)), 0)
    cursor = part_b
    for key, label, kind, patterns, _ in FIELDS:
        f, idx = find_amount(lines, patterns, part_b)
        if f is None:
            found[key] = Found(key, label, kind)
            continue
        f.key, f.label = key, label
        found[key] = f
        cursor = max(cursor, idx)

    # ---- Part A
    def put(key, value, conf, words=None, method="anchor"):
        label, kind = next((lbl, k) for kk, lbl, k in PART_A_FIELDS if kk == key)
        found[key] = Found(key, label, kind, value=value or "", text=value or "", page=words[0].page if words else None,
                           bbox=_box(words) if words else None, confidence=Decimal(str(conf)) if value else Decimal("0"), method=method)

    tan_words = [w for ln in lines[:part_b or len(lines)] for w in ln.words if TAN_RE.fullmatch(w.text)]
    put("tan", tan_words[0].text if tan_words else "", 0.96, tan_words[:1])
    pan_words = [w for ln in lines[:part_b or len(lines)] for w in ln.words if PAN_RE.fullmatch(w.text)]
    individual = [w for w in pan_words if w.text[3] == "P"]
    put("employee_pan", individual[0].text if individual else "", 0.95, individual[:1])
    ay_line = next((ln for ln in lines if re.search(r"\b20\d\d\s*[-\u2013/]\s*\d{2}\b", ln.text) and re.search(r"assessment year", "\n".join(x.text for x in lines[max(0, lines.index(ln) - 2):lines.index(ln) + 1]), re.I)), None)
    if ay_line:
        m = re.search(r"\b(20\d\d)\s*[-\u2013/]\s*(\d{2})\b", ay_line.text)
        ws = [w for w in ay_line.words if m and m.group(1) in w.text]
        put("assessment_year", f"{m.group(1)}-{m.group(2)}", 0.93, ws or ay_line.words[:1])
    else:
        put("assessment_year", "", 0)
    period = next((ln for ln in lines if re.search(r"\bFrom\b.*\bTo\b", ln.text) and DATE_RE.search(ln.text)), None)
    if period:
        dates = DATE_RE.findall(period.text)
        tw = [w for w in period.words if DATE_RE.search(w.text)]
        put("period_from", _parse_date("-".join(dates[0])) if dates else "", 0.92, tw[:1])
        put("period_to", _parse_date("-".join(dates[1])) if len(dates) > 1 else "", 0.92, tw[1:2])
    else:
        put("period_from", "", 0)
        put("period_to", "", 0)
    total_line = next((ln for ln in lines[:part_b or len(lines)] if re.match(r"^total\b", ln.text, re.I) and len([w for w in ln.words if is_amount(w.text)]) >= 2), None)
    if total_line:
        nums = [w for w in total_line.words if is_amount(w.text)]
        w = nums[1] if len(nums) >= 3 else nums[-1]
        put("tds_total", format(to_amount(w.text), "f"), 0.95, [w])
    else:
        put("tds_total", "", 0)
    opt = next((ln for ln in lines if re.search(r"115BAC", ln.text) and re.search(r"\b(yes|no)\b", ln.text, re.I)), None)
    if opt:
        yes = re.search(r"\b(yes|no)\b", opt.text, re.I).group(1).lower() == "yes"
        opting_out = bool(re.search(r"opting\s+out", opt.text, re.I))
        regime = ("old" if yes else "new") if opting_out else ("new" if yes else "old")
        put("employer_regime", regime, 0.93, [w for w in opt.words if w.text.lower().strip("?") in ("yes", "no")][:1] or opt.words[-1:])
    else:
        put("employer_regime", "", 0)
    eb = employer_block or {}
    put("employer_name", eb.get("name", ""), 0.85 if eb.get("name") else 0, eb.get("name_words"))
    put("employer_address", eb.get("address", ""), 0.75 if eb.get("address") else 0, eb.get("address_words"))

    # ---- quarterly summary
    quarters = []
    for ln in lines[:part_b or len(lines)]:
        m = re.match(r"^(Q[1-4])\b", ln.text)
        if m:
            nums = [to_amount(w.text) for w in ln.words if is_amount(w.text)]
            receipt = next((w.text for w in ln.words[1:] if not is_amount(w.text)), "")
            if len(nums) >= 3:
                quarters.append({"quarter": m.group(1), "receipt": receipt, "paid": str(nums[-3]), "deducted": str(nums[-2]), "deposited": str(nums[-1])})

    # ---- confidence adjustments
    for f in found.values():
        if not is_traces and f.confidence:
            f.confidence -= Decimal("0.15")
        if ocr:
            f.confidence = min(f.confidence, Decimal("0.60"))
    val = lambda k: to_amount(found[k].value) if found.get(k) and found[k].value else None

    def check(keys_total, keys_parts, compute):
        vals = [val(k) for k in keys_total + keys_parts]
        if any(v is None for v in vals):
            return
        ok = compute(*vals)
        for k in keys_total + keys_parts:
            if ok and not ocr:
                found[k].confidence = max(found[k].confidence, Decimal("0.95"))
            elif not ok:
                found[k].confidence = min(found[k].confidence, Decimal("0.55"))
                found[k].method += "; cross-check failed"

    check(["gross_total"], ["s17_1", "s17_2", "s17_3"], lambda t, a, b, c: t == a + b + c)
    check(["salary_current"], ["gross_total", "ex_total"], lambda s, g, e: s == g - e)
    if all(found.get(k) and found[k].value for k in ("income_chargeable", "salary_current", "ded_16_total")):
        oe = val("other_employer") or Decimal(0)
        check(["income_chargeable"], ["salary_current", "ded_16_total"], lambda ic, s, d: ic == s + oe - d)
    # blank exemption lines that the form simply omits are zero, and safe
    for k in ("ex_10_5", "ex_10_10", "ex_10_10a", "ex_10_10aa", "ex_10_13a", "ex_other", "other_employer", "ded_16ii",
              "rebate", "surcharge", "relief_89", "house_property", "other_sources", "other_income"):
        f = found.get(k)
        if f and not f.value and val("ex_total") is not None:
            f.value, f.confidence, f.method = "0", Decimal("0.90") if not ocr else Decimal("0.60"), "line not on the form: nil"

    for k in VIA_LINES:
        f = found[k]
        if not f.value and val("via_total") is not None:
            f.value, f.confidence, f.method = "0", Decimal("0.90") if not ocr else Decimal("0.60"), "line not on the form: nil"

    order = [k for k, *_ in FIELDS] + [k for k, *_ in PART_A_FIELDS]
    return {"is_traces": is_traces, "fields": [found[k] for k in order if k in found], "quarters": quarters, "perquisites": perquisites,
            "employee_pan": found["employee_pan"].value, "tan": found["tan"].value,
            "assessment_year": found["assessment_year"].value}


def employer_from_columns(page) -> dict:
    """Part A prints employer and employee side by side: take the words under the employer heading only."""
    try:
        er = page.search(r"Name and address of the Employer", regex=True, case=False)
        ee = page.search(r"Name and address of the Employee", regex=True, case=False)
    except Exception:
        return {}
    if not er or not ee or ee[0]["x0"] <= er[0]["x1"] - 5:
        return {}
    # headings are often centred over their columns, so the boundary is midway between them, and a wide gap inside
    # a line also ends the employer's part of it
    col_x = (er[0]["x1"] + ee[0]["x0"]) / 2
    top = max(er[0]["bottom"], ee[0]["bottom"])
    stop = page.search(r"PAN of the Deductor|TAN of the Deductor", regex=True, case=False)
    bottom = stop[0]["top"] if stop else top + 80
    words = [w for w in page.extract_words() if top - 1 < w["top"] < bottom and w["x0"] < col_x]
    rows: dict[int, list] = {}
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        k = next((t for t in rows if abs(t - w["top"]) < 3), round(w["top"]))
        rows.setdefault(k, []).append(w)
    lines = []
    for k in sorted(rows):
        ws = sorted(rows[k], key=lambda w: w["x0"])
        kept = [ws[0]]
        for w in ws[1:]:
            if w["x0"] - kept[-1]["x1"] > 25:
                break
            kept.append(w)
        lines.append(kept)
    if not lines:
        return {}
    to_words = lambda ws: [Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"], page.page_number) for w in ws]
    name = " ".join(w["text"] for w in lines[0])
    address = ", ".join(" ".join(w["text"] for w in ln) for ln in lines[1:])
    return {"name": name.strip(" ,"), "address": address.strip(" ,"), "name_words": to_words(lines[0]),
            "address_words": to_words([w for ln in lines[1:] for w in ln])}


class PasswordNeeded(Exception):
    pass


def open_pdf(raw: bytes, passwords: list[str]):
    """Try no password, then each candidate. Returns (pdf, which) or raises PasswordNeeded."""
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    tried = [("none", "")] + [("auto", p) for p in passwords if p]
    for which, pw in tried:
        try:
            pdf = pdfplumber.open(io.BytesIO(raw), password=pw)
            _ = pdf.pages  # forces decryption
            return pdf, which, pw
        except PDFPasswordIncorrect:
            continue
        except Exception as exc:  # pdfminer raises other errors for some encrypted files
            if "password" in str(exc).lower() or "encrypt" in str(exc).lower():
                continue
            raise
    raise PasswordNeeded()


def ocr_text(raw: bytes, password: str = "") -> str | None:
    """Tesseract fallback for scanned PDFs. Returns None when pytesseract / Tesseract are not installed."""
    try:
        import pypdfium2
        import pytesseract
    except ImportError:
        return None
    try:
        doc = pypdfium2.PdfDocument(raw, password=password or None)
        out = []
        for i in range(min(len(doc), 6)):
            img = doc[i].render(scale=300 / 72).to_pil()
            out.append(pytesseract.image_to_string(img))
        return "\n".join(out)
    except Exception:
        return None


def parse_pdf(raw: bytes, passwords: list[str]) -> dict:
    """Returns {is_traces, fields, quarters, employee_pan, tan, ocr, pages, password_used, page_sizes, password}."""
    pdf, which, pw = open_pdf(raw, passwords)
    with pdf:
        pages = pdf.pages[:10]
        text = "\n".join((p.extract_text() or "") for p in pages)
        sizes = [(float(p.width), float(p.height)) for p in pages]
        if len(text.strip()) >= 40:
            employer = employer_from_columns(pages[0]) if pages else {}
            result = parse_lines(lines_from_pages(pages), employer)
            result["ocr"] = False
        else:
            ocr = ocr_text(raw, pw)
            if not ocr:
                return {"scanned": True, "pages": len(pdf.pages), "password_used": which, "page_sizes": sizes, "password": pw}
            result = parse_lines(lines_from_text(ocr), None, ocr=True)
            result["ocr"] = True
        result.update(pages=len(pdf.pages), password_used=which, page_sizes=sizes, password=pw, scanned=False)
        return result
