"""
Where is it? Three answers over one index of the sheet, its forms and their drop-downs.

  search(comp, q)     one return: rows with their figures, folded or not, what is entered inside the forms, what the drop-downs
                      still offer, and rows that are not on this return, with the reason
  where(q)            the reverse: from what the preparer has ("gratuity", "80D parents", "Form 16 TDS", "44AD") to the row,
                      the form and the way to it. No return is needed
  reference(ay, ...)  every drop-down as a list to read

The index comes from the sheet definition and the forms. The words people use that no row carries ("mediclaim", "home
loan", "form 16 part b") stand beside the sections in SectionRef: the table that fills the "Exemption section" column,
read backwards.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from apps.computation import deductions, forms, heads, schedule_registry, services
from apps.computation.engine import Engine, regime_admits
from apps.computation.labels import Labels
from apps.computation.models import ScheduleData, SheetNode
from apps.core import statuses
from apps.taxrules.models import REGIMES, SectionRef

from .changes import _own_name, _shown

NOISE = {"a", "an", "and", "at", "by", "do", "for", "from", "enter", "i", "in", "is", "my", "of", "on", "or", "rs", "s", "sec", "section", "the", "this", "to", "u", "under", "us", "where"}
TOO_GENERAL = {"account", "amount", "country", "date", "description", "details", "month", "name", "note", "received", "remarks", "section", "value"}  # labels that say nothing without their form
FOUND = 60
ANSWERS = 12
REGIME_NAMES = {**dict(REGIMES), "new": "the new regime", "old": "the old regime", "115BAA": "s.115BAA", "normal": "the normal provisions"}


def words_of(text: str) -> list[str]:
    """"Less: Exemption u/s 10(13A)" -> ["less", "exemption", "1013a"]. A section code is one word, brackets or not."""
    text = re.sub(r"['\u2019]s\b", "", str(text or "").lower().replace("u/s", " "))
    out = []
    for w in re.findall(r"[a-z0-9]+(?:\([a-z0-9]+\))*", text):
        w = w.replace("(", "").replace(")", "")
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") and w.isalpha() and not w.endswith("ss") else w)
    return out


def asked_for(q: str) -> list[str]:
    said = words_of(q)
    return [w for w in said if w not in NOISE] or said


@dataclass
class Entry:
    label: str
    path: list[str]
    kind: str  # row | option | field | info | client
    place: dict
    section: str = ""
    words: str = ""
    why_not: str = ""  # why it is not there, or takes no figure
    pick: list[str] = field(default_factory=list)  # what to choose from a drop-down on the way
    node: str = ""  # the row of the sheet it belongs to
    inside: tuple = ()  # (block, option) inside the form of that row

    def as_json(self) -> dict:
        return {"label": self.label, "path": self.path, "kind": self.kind, "section": self.section, "why_not": self.why_not, "pick": self.pick, "place": self.place}


# ---------------------------------------------------------------- the index

class Index:
    """Every row, option and box of the year's sheet as one status sees it. `engine`: of a return; without one the regime is
    only said ("only under the old regime"), it hides nothing."""

    def __init__(self, ay: str, status: str, regime: str, rules, engine: Engine | None = None, form: tuple = ("", "")):
        self.ay, self.status, self.regime, self.rules, self.engine, self.form = ay, status, regime, rules, engine, form
        self.labels = Labels(rules, regime, engine)
        self.refs = {r.logical_key: r for r in SectionRef.objects.filter(ay=ay)}
        self.shut = heads.closed(ay, status)
        self.nodes = list(SheetNode.objects.filter(ay=ay).order_by("sort_order", "id"))
        self.by_id = {n.id: n for n in self.nodes}
        self.by_key = {n.key: n for n in self.nodes}
        self.children: dict = defaultdict(list)
        for n in self.nodes:
            self.children[n.parent_id].append(n)

    # ---- what a node says
    def name(self, n: SheetNode) -> str:
        """"Employer {n}" -> "Employer": here it is about every one of them."""
        name = self.labels.plain(n) if n.label else ""
        return re.sub(r"[\s-]*1$", "", name) if "{n}" in n.label else name

    def section(self, n: SheetNode) -> str:
        ref = self.refs.get(n.section_ref_key)
        return ref.display_label if ref else ""

    def words(self, n: SheetNode) -> str:
        ref = self.refs.get(n.section_ref_key)
        return ref.words if ref else ""

    def regimes(self, n: SheetNode) -> list[str]:
        """The regimes of this status under which the row counts."""
        above = self.by_id.get(n.parent_id)
        return [r for r in self.rules.regimes() if regime_admits(n.regime_visibility, r) and (not n.rule_section or self.rules.allowed(r, n.rule_section)) and (above is None or r in self.regimes(above))]

    def closed(self, n: SheetNode) -> str:
        """Why the head of income the row stands under is closed to the status, or ""."""
        while n is not None:
            why = heads.why_closed(n, self.shut)
            if why:
                return why
            n = self.by_id.get(n.parent_id)
        return ""

    def why_not(self, n: SheetNode) -> str:
        above = n
        while above is not None:
            if self.status not in above.status_visibility:
                return f"Never applies to {statuses.WITH_ARTICLE[self.status]}."
            above = self.by_id.get(above.parent_id)
        if self.closed(n):
            return self.closed(n)
        regimes = self.regimes(n)
        names = " or ".join(REGIME_NAMES[r] for r in regimes)
        if self.engine is not None:
            sheet_node = self.engine.sheet.by_key.get(n.key)
            hidden = self.engine.hidden_reason(sheet_node) if sheet_node is not None else None if self.regime in regimes else "regime"
            if hidden == "regime":
                return f"Not on this return: not allowed under {REGIME_NAMES[self.regime]}." + (f" It is there under {names}." if names else "")
            if hidden:
                return "Not on this return: its other entries rule it out."
        elif len(regimes) < len(self.rules.regimes()):
            return f"Only under {names}." if names else f"Not allowed for {statuses.WITH_ARTICLE[self.status]}."
        unavailable = n.why_unavailable(self.status) or (forms.why_not_on(n, *self.form) if self.engine is not None else "")
        return unavailable or ""

    # ---- walking
    def entries(self) -> list[Entry]:
        return [*self._rows(None, []), *self._info()]

    def _rows(self, parent, path):
        for n in self.children.get(parent, []):
            if n.node_type in ("option", "picker_slot"):
                continue
            if n.key in deductions.SUPERSEDED and not (self.engine and self.engine.rows_by_node.get(n.key)):
                continue  # not offered any more: the list of deductions.py has taken its place
            name = self.name(n)
            here = [*path, name] if name else path
            if not n.hidden and name:
                pick = [name] if n.is_insertable else []
                place = {"node_key": n.key}
                why = self.why_not(n)
                yield Entry(name, path, "row", place, self.section(n), self.words(n), why, pick, n.key)
                if n.schedule_code and schedule_registry.has(n.schedule_code):
                    yield from self._form(n, schedule_registry.get(n.schedule_code), here, pick, why)
            yield from self._rows(n.id, here)

    def note(self, key: str) -> str:
        """What to know of a row that can be entered under every regime but is deducted only under some (Chapter VI-A)."""
        item = deductions.BY_NODE.get(key)
        if item is None:
            return ""
        fits = [r for r in self.rules.regimes() if self.rules.allowed(r, item.section)]
        if self.regime in fits if self.engine is not None else len(fits) == len(self.rules.regimes()):
            return ""
        names = " or ".join(REGIME_NAMES[r] for r in fits)
        no = f"Not allowed under {REGIME_NAMES[self.regime]}: it can be entered, but nothing is deducted." if self.engine is not None else ""
        return " ".join(x for x in (no, f"Allowed only under {names}." if names else "") if x)

    def _form(self, n, sched, path, pick, why, inside=None):
        """The boxes and drop-downs of the form behind a row. `inside`: (block, option) when it is the form of an option."""
        for sec in sched.schema().get("sections", []):
            title = [sec["title"]] if sec.get("title") else []
            if sec.get("legacy"):
                continue
            for f in (f for f in sec.get("fields", []) if not f.get("legacy")):
                yield from self._box(n, f, [*path, *title], pick, why, inside or (None, None))
            for part in ("table", "grid"):
                for f in sec.get(part, {}).get("columns", []):
                    yield from self._box(n, f, [*path, *title], pick, why, inside or (sec[part]["name"], None))
            if "picker" in sec:
                yield from self._options(n, sec["picker"], [*path, *title], pick, why, inside)

    def _box(self, n, f, path, pick, why, inside):
        label = self.labels.fill(f["label"])
        if label.lower() not in TOO_GENERAL:
            yield Entry(label, path, "field", {"node_key": n.key, "form": {"table": inside[0], "index": None, "field": f["name"]}}, "", "", why, pick, n.key, inside)

    def _options(self, n, p, path, pick, why, inside):
        for o in self.children.get(self.by_key[p["slot"]].id if p["slot"] in self.by_key else -1, []):
            key = o.key.rsplit(".", 1)[1]
            label, mine = self.labels.plain(o), inside or (p["name"], key)
            place = {"node_key": n.key, "form": {"table": mine[0], "index": None, "field": ""}}
            words = self.words(o) if o.section_ref_key != n.section_ref_key else ""  # the words for the whole list lead to its row
            yield Entry(label, path, "option", place, self.section(o), words, why or self.why_not(o), [*pick, label], n.key, mine)
            kind = p["kinds"].get(key)
            if kind:
                for f in kind["fields"]:
                    yield from self._box(n, f, [*path, label], [*pick, label], why or self.why_not(o), mine)
                if kind["sub"]:
                    yield from self._form(n, schedule_registry.get(kind["sub"]), [*path, label], [*pick, label], why or self.why_not(o), mine)
        for key in p["fixed"]:  # always on the form, so on no list
            from apps.computation.picker_catalogue import label as name_of
            yield Entry(name_of(p["slot"], key), path, "option", {"node_key": n.key, "form": {"table": p["name"], "index": p["fixed"].index(key), "field": ""}}, "", "", why, pick, n.key, inside or (p["name"], key))

    def _info(self):
        from apps.filing.models import ItrField
        form = self.form[0] or "ITR-1"
        for f in ItrField.objects.filter(ay=self.ay, form=form):
            if f.kind != "shown" and (not f.statuses or self.status in f.statuses):
                path = ["ITR Info", f.group, *([f.section] if f.section and f.section != f.group else [])]
                yield Entry(f.label, path, "info", {"info": f.key}, words=" ".join(str(c.get("label", "")) for c in f.options if isinstance(c, dict)) if f.kind == "rows" else "")


# ---------------------------------------------------------------- matching

def _initials(own: list[str]) -> str:
    """"Public provident fund" -> "ppf"."""
    return "".join(w[0] for w in own if w not in NOISE)


def _best(word: str, own: list, section: set, words: set, path: set) -> tuple[float, bool]:
    """(how well the word fits, whether it fits the entry itself and not only the way to it)."""
    begins = lambda pool: len(word) > 2 and any(w.startswith(word) for w in pool)
    short = _initials(own)
    for points, itself, hit in ((12, True, len(word) > 1 and word == short), (10, True, word in own or word in section), (9.5, True, word in words or len(word) > 2 and word in short), (6, True, begins(own)), (4, True, begins(section) or begins(words)), (3, False, word in path), (1.5, False, begins(path))):
        if hit:
            return points, itself
    return 0, False


def rank(entries: list[Entry], q: str, all_words: bool = False) -> list[Entry]:
    """The entries that answer q, the best first. If none has every word, those with most of them."""
    asked = asked_for(q)
    if not asked:
        return []
    scored = []
    for e in entries:
        own = words_of(e.label)
        fits = [_best(w, own, set(words_of(e.section)), set(words_of(e.words)), set(words_of(" ".join(e.path)))) for w in asked]
        if not any(itself for _, itself in fits):
            continue
        hit = sum(1 for points, _ in fits if points)
        spare = len([w for w in own if w not in asked and w not in NOISE])
        score = sum(points for points, _ in fits) + {"row": 2, "option": 1.5, "info": 0.5}.get(e.kind, 0) + (3 if not spare and hit == len(asked) else 0) - 0.25 * spare - len(e.path) / 10 - (2.5 if e.why_not and not e.why_not.startswith("Only under") else 0)
        if not set(words_of(e.section)) & set(asked) and (limit := set(words_of(e.label.partition(",")[2]))) and not limit & set(asked):
            score -= 3  # "80EE: Interest on home loan, sanctioned in FY 2016-17" is a special case: the row for every home loan comes first
        scored.append((hit, score, e))
    if not scored:
        return []
    most = max(hit for hit, _, _ in scored)
    if all_words and most < len(asked):
        return []
    return [e for _, _, e in sorted((x for x in scored if x[0] == most), key=lambda x: -x[1])]


# ---------------------------------------------------------------- where do I enter this

def _index(comp=None, ay: str = "", status: str = "", engine=None, decided=None) -> Index:
    if comp is not None:
        if engine is None:
            engine = Engine(comp)
            engine.run()  # some rows are there or not because of the figures
        decided = decided or forms.decision(comp)
        return Index(comp.ay, comp.assessee_status, comp.filing_regime, engine.rules, engine, (decided.form, decided.why))
    status = status if status in statuses.LABELS else statuses.INDIVIDUAL
    ay = ay or SheetNode.objects.order_by("-ay").values_list("ay", flat=True).first() or ""
    rules = services.rules_for(ay, status)
    return Index(ay, status, "old" if "old" in rules.regimes() else rules.regimes()[0], rules)  # the regime with the most rows


def _reachable(comp, index: Index, e: Entry) -> dict:
    """The place as the sheet can go to it: into the form if the row is there, else to the drop-down it is picked from."""
    place = dict(e.place)
    if not e.node:
        return place
    rows = index.engine.rows_by_node.get(e.node, [])
    node = index.by_key[e.node]
    if rows:
        place["row_id"] = rows[0].id
        if "form" in place and e.inside and e.inside[1] and place["form"]["index"] is None:
            place["form"] = {**place["form"], "index": _entered_at(index.engine, rows[0], *e.inside)}
        e.pick = [] if e.kind == "row" or place.get("form", {}).get("index") is not None else [p for p in e.pick if p != index.labels.plain(node)]
    elif node.is_insertable:
        place.pop("form", None)
    return place


def _entered_at(engine, row, block: str, option: str) -> int | None:
    sd = engine.schedules.get(row.id)
    items = (sd.data.get(block) if sd else row.meta.get(block)) or []
    return next((i for i, item in enumerate(items) if isinstance(item, dict) and item.get("kind") == option), None)


def where(q: str, comp=None, ay: str = "", status: str = "") -> dict:
    index = _index(comp, ay, status)
    found = rank(index.entries(), q)[:ANSWERS]
    return {"q": q, "ay": index.ay, "status": index.status, "status_label": statuses.LABELS[index.status],
            "answers": [{**e.as_json(), "note": index.note(e.node), **({"place": _reachable(comp, index, e), "pick": e.pick} if comp is not None else {})} for e in found]}


# ---------------------------------------------------------------- search in one return

def _digits(q: str) -> str:
    text = re.sub(r"[,\s\u20b9]", "", q)
    return text if re.fullmatch(r"\d+(\.\d+)?", text) else ""


def _amount_fits(digits: str, value) -> bool:
    if not digits or value in (None, ""):
        return False
    text = str(value).lstrip("-")
    return text == digits or text.split(".")[0] == digits or len(digits) > 2 and text.startswith(digits)


def _fits(q_words: list[str], digits: str, texts: list, value=None) -> bool:
    if _amount_fits(digits, value):
        return True
    pool = [w for t in texts for w in words_of(t)]
    return bool(q_words) and all(any(p == w or len(w) > 2 and p.startswith(w) or len(w) > 4 and w in p for p in pool) for w in q_words)


def _on_the_sheet(items: list[dict], path: list[str], q_words, digits):
    for it in items:
        label = str(it.get("label") or "").rstrip(" :")
        if it["type"] not in ("picker", "add_block") and label:
            if _fits(q_words, digits, [label, it.get("inline") or ""], it.get("value")):
                yield {"label": label, "path": path, "value": it.get("value"), "text": it.get("inline") or "", "section": "", "why_not": it.get("unavailable") or "", "pick": [],
                       "place": {"item": it["id"], "row_id": it.get("row_id"), "node_key": it["key"]}}
        yield from _on_the_sheet(it.get("children") or [], [*path, label] if label else path, q_words, digits)


def _standing(items: list[dict], path: list[str]) -> dict[str, dict]:
    """node key -> the first row of it on the sheet."""
    out: dict = {}
    for it in items:
        label = str(it.get("label") or "").rstrip(" :")
        if it["type"] not in ("picker", "add_block", "working") and label:
            out.setdefault(it["key"], {"label": label, "path": path, "value": it.get("value"), "text": it.get("inline") or "", "section": "", "why_not": it.get("unavailable") or "", "pick": [],
                                       "place": {"item": it["id"], "row_id": it.get("row_id"), "node_key": it["key"]}})
        for key, hit in _standing(it.get("children") or [], [*path, label] if label else path).items():
            out.setdefault(key, hit)
    return out


def _in_the_forms(comp, engine, labels, q_words, digits):
    """What is typed inside the forms: text, dates and amounts, and the names of the lines that hold them."""
    stored = {s.row_id: s.data for s in ScheduleData.objects.filter(computation=comp)}
    for row in engine.rows:
        node = row.sheet_node
        if not node.schedule_code or not schedule_registry.has(node.schedule_code) or not engine.node_visible(engine.sheet.by_key[node.key]):
            continue
        sched = schedule_registry.get(node.schedule_code)
        data = row.meta if sched.block_master else stored.get(row.id)
        if data:
            way = [labels.of_row(node, row, data)]
            above = engine.row_by_id.get(row.parent_row_id)
            if above is not None:
                way.insert(0, labels.of_row(above.sheet_node, above))
            yield from _lines(row, sched, data, way, q_words, digits, labels)


def _lines(row, sched, data, path, q_words, digits, labels, at=None):
    from apps.computation.picker_catalogue import label as name_of

    def told(f, value, where, form):
        shown = _shown(f, None, value)[1]
        label = labels.fill(f["label"])
        if shown not in ("", None) and _fits(q_words, digits, [label, shown if f["type"] not in ("amount", "number") else ""], value if f["type"] in ("amount", "number") else None):
            is_amount = f["type"] == "amount"
            yield {"label": label, "path": where, "value": str(value) if is_amount else None, "text": "" if is_amount else str(shown), "section": "", "why_not": "", "pick": [],
                   "place": {"row_id": row.id, "node_key": row.sheet_node.key, "form": at or form}}

    for sec in sched.schema().get("sections", []):
        title = [labels.fill(sec["title"])] if sec.get("title") else []
        for f in [*sec.get("fields", []), *(r["field"] for r in sec.get("foot", []) if "field" in r)]:
            yield from told(f, data.get(f["name"]), [*path, *title], {"table": None, "index": None, "field": f["name"]})
        for part in ("table", "grid"):
            if part in sec:
                for i, line in enumerate(data.get(sec[part]["name"]) or []):
                    name = sec[part]["rows"][i] if part == "grid" else _own_name(sec[part]["columns"], line or {}) or f"Row {i + 1}"
                    for f in sec[part]["columns"]:
                        yield from told(f, (line or {}).get(f["name"]), [*path, *title, name], {"table": sec[part]["name"], "index": i, "field": f["name"]})
        if "picker" in sec:
            p = sec["picker"]
            for i, item in enumerate(data.get(p["name"]) or []):
                kind = p["kinds"].get(item.get("kind"))
                if kind is None:
                    continue
                name = labels.fill(name_of(p["slot"], item["kind"]))
                here = {"table": p["name"], "index": i, "field": kind["fields"][0]["name"] if kind["fields"] else ""}
                if _fits(q_words, "", [name]):
                    amount = next((item.get(f["name"]) for f in kind["fields"] if f["type"] == "amount" and item.get(f["name"]) not in (None, "", "0")), None)
                    yield {"label": name, "path": [*path, *title], "value": amount, "text": "", "section": "", "why_not": "", "pick": [], "place": {"row_id": row.id, "node_key": row.sheet_node.key, "form": at or here}}
                for f in kind["fields"]:
                    yield from told(f, item.get(f["name"]), [*path, *title, name], {"table": p["name"], "index": i, "field": f["name"]})
                if kind["sub"]:
                    yield from _lines(row, schedule_registry.get(kind["sub"]), item.get("detail") or {}, [*path, *title, name], q_words, digits, labels, at or here)


def _in_the_info(comp, q_words, digits, form):
    from apps.filing import info
    given = info.answers(comp)
    for f in info.fields_of(comp.ay, form, comp.assessee_status):
        value = given.get(f.key)
        text = "" if value in (None, "", []) or isinstance(value, (dict, list)) else {True: "Yes", False: "No"}.get(value, str(value)) if isinstance(value, bool) else str(value)
        inner = " ".join(str(v) for r in value for v in r.values() if isinstance(v, (str, int))) if isinstance(value, list) and all(isinstance(r, dict) for r in value) else ""
        if _fits(q_words, "", [f.label, text, inner]) or digits and digits in (text, *inner.split()):
            yield {"label": f.label, "path": ["ITR Info", f.group], "value": None, "text": text, "section": "", "why_not": "", "pick": [], "place": {"info": f.key}}


def search(comp, q: str) -> dict:
    """The sheet is worked out afresh, so the figures are the ones on the screen."""
    q = q.strip()[:80]
    q_words, digits = asked_for(q), _digits(q)
    if not q_words:
        return {"q": q, "groups": [], "total": 0}
    sheet, engine = services.worked_out(comp)
    index = _index(comp, engine=engine, decided=comp._form)
    rows = list(_on_the_sheet(sheet["tree"], [], q_words, digits))
    inside = list(_in_the_forms(comp, engine, index.labels, q_words, digits))
    info = list(_in_the_info(comp, q_words, digits, index.form[0]))
    there = {x["place"]["node_key"] for x in rows}
    standing = _standing(sheet["tree"], [])
    entered = {(x["place"]["node_key"], x["label"]) for x in inside}
    offered, absent = [], []
    if not digits or len(digits) < 4:  # an amount is not the name of anything
        for e in rank([e for e in index.entries() if e.kind in ("row", "option")], q, all_words=True):
            if e.kind == "row" and e.node in there or (e.node, e.label) in entered:
                continue
            if e.kind == "row" and e.node in standing:  # it is there under a name of its own, or answers to another word
                rows.append(standing[e.node])
                continue
            hit = {"label": e.label, "path": e.path, "value": None, "text": "", "section": e.section, "why_not": e.why_not, "note": index.note(e.node), "place": _reachable(comp, index, e), "pick": e.pick}
            (absent if e.why_not else offered).append(hit)
    groups = [("sheet", "On the sheet", rows), ("forms", "Inside the forms", inside), ("info", "ITR Info", info), ("offered", "Can be entered", offered), ("absent", "Not on this return", absent)]
    return {"q": q, "total": sum(len(found) for _, _, found in groups), "groups": [{"code": code, "title": title, "total": len(found), "hits": found[:FOUND]} for code, title, found in groups if found]}


# ---------------------------------------------------------------- the drop-downs to read

def reference(ay: str = "", status: str = "") -> dict:
    index = _index(None, ay, status)
    lists = []

    def item(n):
        regimes = index.regimes(n)
        label = index.labels.plain(index.by_id[n.parent_id]) if n.is_repeatable else index.labels.plain(n)  # "Let-out properties", not "Property-1"
        return {"key": n.key, "label": label, "section": index.section(n), "only": "" if len(regimes) == len(index.rules.regimes()) else f"Only under {' or '.join(REGIME_NAMES[r] for r in regimes)}" if regimes else "Not allowed",
                "why_not": index.closed(n) or n.why_unavailable(index.status), "has_form": bool(n.schedule_code), "document": n.required_document_type}

    def add(key, title, path, nodes):
        nodes = [n for n in nodes if index.status in n.status_visibility and n.key not in deductions.SUPERSEDED]
        items = [item(n) for n in nodes]
        if key == deductions.SLOT:  # in its own order
            items.sort(key=lambda x: deductions.OFFERED.index(x["key"]))
            for x in items:  # offered under every regime, allowed only under some
                fits = [REGIME_NAMES[r] for r in index.rules.regimes() if index.rules.allowed(r, deductions.BY_NODE[x["key"]].section)]
                x["only"] = "" if len(fits) == len(index.rules.regimes()) else f"Only under {' or '.join(fits)}"
        else:
            items.sort(key=lambda x: x["label"].lower())
        if items and not any(x["key"] == key for x in lists):
            lists.append({"key": key, "title": title, "path": path, "items": items})

    def inner(sched, path):
        for sec in sched.schema().get("sections", []):
            if "picker" in sec and not sec.get("legacy") and sec["picker"]["slot"] in index.by_key:
                p, slot = sec["picker"], index.by_key[sec["picker"]["slot"]]
                add(p["slot"], sec.get("title") or index.labels.plain(slot), path, index.children[slot.id])
                for key, kind in p["kinds"].items():
                    option = index.by_key.get(f"{p['slot']}.{key}")
                    if kind["sub"] and option is not None:
                        inner(schedule_registry.get(kind["sub"]), [*path, sec.get("title") or "", index.labels.plain(option)])

    def slots(sched) -> set:
        """Every drop-down inside a form, at any depth."""
        pickers = [sec["picker"] for sec in sched.schema().get("sections", []) if "picker" in sec]
        return {p["slot"] for p in pickers}.union(*(slots(schedule_registry.get(k["sub"])) for p in pickers for k in p["kinds"].values() if k["sub"]))

    def walk(parent, path):
        for n in index.children.get(parent, []):
            if n.node_type in ("option", "picker_slot") or index.status not in n.status_visibility or index.closed(n):
                continue
            name = index.name(n)
            here = [*path, name] if name else path
            picked = [c for c in index.children.get(n.id, []) if c.is_insertable and not c.is_repeatable]
            picked += [b for c in index.children.get(n.id, []) for b in index.children.get(c.id, []) if b.is_repeatable and b.is_insertable]
            if picked:
                add(n.key, name or (path[-1] if path else ""), path if name else path[:-1], picked)
            if n.schedule_code and schedule_registry.has(n.schedule_code):
                inner(schedule_registry.get(n.schedule_code), here)
            walk(n.id, here)

    walk(None, [])
    from apps.computation.picker_catalogue import SLOTS
    opened = set().union(*(slots(schedule_registry.get(n.schedule_code)) for n in index.nodes if n.schedule_code and schedule_registry.has(n.schedule_code)))
    for slot in SLOTS:  # lists of forms that no row opens yet, for any status
        if slot in index.by_key and slot not in opened and not any(x["key"] == slot for x in lists):
            add(slot, index.labels.plain(index.by_key[slot]), ["Prepared for a later version"], index.children[index.by_key[slot].id])
    return {"ay": index.ay, "status": index.status, "statuses": [{"code": c, "label": label} for c, label in statuses.CHOICES], "regimes": [{"code": r, "label": dict(REGIMES)[r]} for r in index.rules.regimes()], "lists": lists,
            "closed": frozen(index.ay, index.status)}


def frozen(ay: str, status: str) -> dict:
    """The heads this status cannot use (table status_head), so that the page can say why their drop-downs are missing."""
    shut = heads.closed(ay, status)
    names = [name for code, name in heads.HEADS if code in shut]
    return {"heads": [{"head": code, "name": name, "why": shut[code]} for code, name in heads.HEADS if code in shut],
            "note": f"Not available for {statuses.WITH_ARTICLE[status]}: {', '.join(names)}. Their drop-downs are left out below." if names else ""}
