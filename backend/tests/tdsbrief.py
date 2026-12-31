"""Reads the lists, the rows and the menus out of the owner's brief of Stage 12T, so that the tests compare with the text itself.

The brief is not in the public repository. Without it the tests that need it are skipped."""
import re
from pathlib import Path

BRIEF = Path(__file__).resolve().parents[2] / "reference" / "tds-pack" / "STAGE-12T-PROMPT.txt"


def _part(letter: str) -> list[str]:
    lines = BRIEF.read_text(encoding="utf-8").splitlines()
    start = next(i for i, x in enumerate(lines) if x.startswith(f"PART {letter} - "))
    end = next((i for i, x in enumerate(lines) if i > start and re.match(r"PART [A-Z] - ", x)), len(lines))
    return [x.rstrip() for x in lines[start + 2:end] if not x.startswith("====")]


def lists() -> dict[str, list[str]]:
    """{TD-nn: the entries}. An entry of a table of sections is "code|name|old section". A remark of the brief may hang on the last entry of a list: see same()."""
    out, code, held = {}, "", []

    def close():
        if not code:
            return
        head, body = held[0], held[1:]
        n = int(re.search(r"(\d+) entries", head)[1])
        rows = [m for x in body if (m := re.match(r"\s+(\d{4})  (.+)$", x))]
        if rows and len(rows) == n:
            found = []
            for m in rows:
                text = re.sub(r"(\s+([\d.]+%|type))+$", "", m[2].strip())
                name, old = re.match(r"(.+?)\s+(\d{3}[A-Z-]*\S*(?: proviso)?)$", text).groups()
                found.append(f"{m[1]}|{name}|{old}")
        else:
            text = " ".join(x.strip() for x in body)
            found = [x.strip() for x in text.split(" | ")][:n]
        assert len(found) == n, (code, n, found)
        out[code] = found
    for x in _part("E"):
        if m := re.match(r"(TD-\d\d) ", x):
            close()
            code, held = m[1], [x]
        elif code and x.strip():
            held.append(x)
    close()
    return out


def same(ours: list[str], brief: list[str]) -> bool:
    return len(ours) == len(brief) and ours[:-1] == brief[:-1] and (ours[-1] == brief[-1] or brief[-1].startswith(f"{ours[-1]} "))


FORMS = {"138": "SALARY", "140": "RESIDENT", "144": "NON_RESIDENT", "143": "TCS"}


def rows() -> dict[tuple[str, str], list[str]]:
    """{(screen, purpose): the names of the rows, in order}; a row of 143 whose name the brief gives by a rule is worked out here."""
    out, screen, forms = {}, "", []
    for x in _part("D"):
        if m := re.match(r"D(\d)\. ", x):
            screen, forms = {"2": "deductee", "3": "challan", "4": "deduction", "6": "salary"}.get(m[1], ""), ["SALARY"] if m[1] == "6" else []
            if screen == "salary":
                out[("salary", "SALARY")] = []
            continue
        if re.match(r"    FORM ", x):
            forms = [FORMS[f] for f in re.findall(r"\b(1\d\d)\b", x.split(' with "')[0])]
            for f in forms:
                out[(screen, f)] = []
            continue
        m = re.match(r" {6,12}(\S.*)$", x)
        if not screen or not forms or not m or m[1].startswith(("ASK", "SHOWN")):
            continue
        name = re.split(r"\s{2,}", m[1])[0]
        if screen != "salary" and (len(x) < 40 and not re.search(r"\s{3,}\S", x[14:]) and not _alone(name)):
            continue
        if re.match(r"(or substantial|recording|extra rows|Section: |the code|D\d|Up to 20|16\(ii\)|Amounts stand|from the|less TDS|column:|\[L, CA\]|the window)", name) or name.endswith((".", ",")) and not name.endswith("No."):
            continue
        for f in forms:
            out[(screen, f)].append(name.removeprefix("- ") if name.startswith("- ") else name)
    out[("challan", "TCS")] = ["Nature of Goods/Collection" if n == "Section" else n for n in out[("challan", "TCS")]]
    return out


def _alone(name: str) -> bool:
    return name in ("Employee ID",) or name.startswith("Form 145")


def menus() -> dict[str, list]:
    """{menu: [entry or "--" or (entry, [entries below])]}, without keys, marks and remarks."""
    out, name, base = {}, "", 6
    for x in _part("F"):
        if m := re.match(r"F([1-6])\. ([A-Z-]+)", x):
            name = {"1": "File", "2": "Tools", "3": "Forms", "4": "Online", "5": "Help"}.get(m[1], "")
            if name:
                out[name] = []
            continue
        if not name or not x.strip():
            continue
        deep, text = len(x) - len(x.lstrip()), x.strip()
        text = re.sub(r"\s+\((grey unless|names of)[^)]*\)", "", text)
        if deep == base:
            if text.startswith(('"Import', "Not needed", "backup file", "portal", "Under TDS", "others are", "For years", "Form 27D, 24Q", "property,", "Virtual Digital", "Rules", "downloads.", "and OTP", "result.", "return, TAN", "that quarter", "/ no", "(names")):
                continue
            text = re.sub(r"\s+ASK( >)?$", r"\1", re.sub(r"\s+ASK >", " >", text))
            if " >" in text:
                head, _, below = text.partition(" >")
                out[name].append((head.strip(), [y.strip() for y in below.split(" | ") if y.strip()]))
            else:
                out[name].append(re.split(r"\s{3,}", text)[0])
        elif deep > base and out[name] and isinstance(out[name][-1], tuple):
            out[name][-1][1].extend(y.strip() for y in text.split("|") if y.strip())
    return out
