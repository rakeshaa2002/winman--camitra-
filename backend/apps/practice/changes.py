"""
What changed on a return: every edit with its place, the old and the new value, who made it and when.

The audit log keeps one entry per stored field. That is what is needed as proof, not what a reviewer can read, so it is
told again here in the words of the sheet: a row by its path (Income from Salaries > Employer 1: Infosys Ltd > ...), a form
behind "..." field by field, a deleted row by the figure it had. What the software writes by itself (totals, positions,
checks that come and go) is left out.

A record belongs to the return if its first entry says so (computation_id), which holds for rows that have since been
deleted too. Changes to the client master and to settings count as well: they change the figures of a return in work.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
from decimal import Decimal, InvalidOperation

from django.apps import apps as registry
from django.db.models import Q
from django.utils import timezone

from apps.computation import picker_catalogue, schedule_registry
from apps.computation.labels import Labels
from apps.computation.models import FILING_SECTIONS, SOURCES, ComputationRow, SheetNode
from apps.core.exceptions import BusinessRuleError
from apps.core.models import AuditLog
from apps.core.reading import ids_of
from apps.taxrules.models import REGIMES

from . import settings as practice_settings
from .models import OPTION_STATES

ROW, FORM, INFO = "computation.ComputationRow", "computation.ScheduleData", "filing.ItrInfo"
ITEM, SHEET, ANSWER = "sheet.ItemRow", "sheet.ItemSheet", "sheet.DocumentAnswer"  # the computation sheet of the five statuses
OF_THE_RETURN = (ROW, FORM, INFO, "documents.ValidationResult", "filing.Filing", "filing.Challan", "filing.Intimation", "filing.PostFiling", "practice.SettingValue", "practice.RegimeOption", ITEM, SHEET, ANSWER)
HEADER = {"filing_regime": ("Filing regime", dict(REGIMES)), "employer_regime": ("Regime used by payroll", dict(REGIMES)), "itr_form": ("Return form chosen", {}), "filing_section": ("Return filed u/s", dict(FILING_SECTIONS)),
          "expected_filing_date": ("Expected filing date", {}), "original_ack_no": ("Original ack. no.", {}), "original_filing_date": ("Original filed on", {}), "ack_no": ("Acknowledgement no.", {}),
          "filed_on": ("Filed on", {})}
STATUS = {"draft": "Draft", "review": "In review", "approved": "Approved", "filed": "Filed"}
CLIENT = {"name": "Name", "pan": "PAN", "date_of_birth": "Date of birth", "residential_status": "Residential status", "assessee_status": "Status", "address": "Address", "email": "E-mail", "mobile": "Mobile",
          "bank_ifsc": "Bank IFSC", "bank_account": "Bank account", "aadhaar_masked": "Aadhaar"}
OTHER = {  # records whose fields speak for themselves: (name, {field: label})
    "filing.Filing": ("Filing", {"verification": "Verification", "verified_on": "Verified on"}),
    "filing.Challan": ("Challan", {"kind": "Kind", "amount": "Amount", "status": "Status", "crn": "CRN", "bsr_code": "BSR code", "deposited_on": "Date of deposit", "serial_no": "Challan serial no.", "paid_amount": "Amount paid"}),
    "filing.Intimation": ("Intimation or order", {"kind": "Kind", "dated": "Dated", "amount": "Demand (refund with a minus)", "respond_by": "Answer by"}),
    "filing.PostFiling": ("After filing", {"remarks": "Remarks"}),
    "practice.RegimeOption": ("Option on the regime", {"regime": "Regime", "state": "State", "form": "Form", "exercised_on": "Filed on", "ack_no": "Acknowledgement no.", "from_ay": "For A.Y.", "withdrawn_ay": "Withdrawn for A.Y."}),
}
CHOICES = {"regime": dict(REGIMES), "state": dict(OPTION_STATES)}
BLANK = (None, "", "0", "0.00", False, [], {})
TOGETHER = dt.timedelta(seconds=2)  # entries of one save
PAGE = 200
SHEET_HEAD = {"employer": "Employer", "opt": "Tax option", "turn": "Turnover", "country": "Country", "pe": "Office in India", "due": "Due date"}
NOT_FIGURES = ("TAN", "TAN of employer", "Policy or account number")


# ---------------------------------------------------------------- finding the entries

def _records(comp) -> dict[str, set[str]]:
    """model -> ids of every record of the return, deleted ones included."""
    ids: dict[str, set[str]] = {m: set() for m in OF_THE_RETURN}
    for model, record in AuditLog.objects.filter(model__in=OF_THE_RETURN, field="computation_id", new_value=str(comp.pk)).values_list("model", "record_id"):
        ids[model].add(record)
    for model, there in ids_of(OF_THE_RETURN, computation=comp).items():  # made without an entry of their own, by an upgrade of the database
        ids[model].update(there)
    return ids


def _entries(comp, ids: dict) -> list[AuditLog]:
    where = Q(model="computation.Computation", record_id=str(comp.pk))
    for model, records in ids.items():
        if records:
            where |= Q(model=model, record_id__in=records)
    until = comp.approved_at if comp.is_locked and comp.approved_at else timezone.now()
    around = Q(timestamp__gte=comp.created_at, timestamp__lte=until)
    where |= Q(model="core.Client", record_id=str(comp.client_id)) & around
    settings = [r for r in AuditLog.objects.filter(model="practice.SettingValue").filter(Q(field="client_id", new_value=str(comp.client_id)) | Q(field="firm_id", new_value=str(comp.firm_id)) | Q(field="scope", new_value="installation")).values_list("record_id", flat=True)]
    if settings:
        where |= Q(model="practice.SettingValue", record_id__in=settings) & around
    imports = registry.get_model("imports.StagedImport").objects.filter(computation=comp).values_list("pk", flat=True)
    if imports:
        where |= Q(model="imports.StagedImport", record_id__in=[str(i) for i in imports], action="post")
    return list(AuditLog.objects.filter(where).select_related("user").order_by("timestamp", "id"))


# ---------------------------------------------------------------- telling them

def _load(text):
    try:
        return json.loads(text) if text else {}
    except ValueError:
        return {}


class Teller:
    def __init__(self, comp):
        from apps.computation.services import rules_for
        self.c = comp
        self.rules = rules_for(comp.ay, comp.assessee_status)
        self.labels = Labels(self.rules, comp.filing_regime)
        self.nodes = {n.pk: n for n in SheetNode.objects.filter(ay=comp.ay).exclude(node_type__in=("option", "picker_slot"))}
        self.rows: dict[str, ComputationRow] = {str(r.pk): r for r in comp.rows.all()}
        self.present = set(self.rows)
        self.forms: dict[str, tuple] = {str(s.pk): (str(s.row_id), s.schedule_code) for s in comp.schedules.all()}
        self.form_of_row = {row: s.data for s in comp.schedules.all() for row in [str(s.row_id)]}
        self.firsts: dict = {}
        self.lines: list[dict] = []
        self._item_words = None

    # ---- rows and their paths, gone ones put together from the log
    def learn(self, log: AuditLog):
        """What an entry says about a record that is no longer there."""
        key = (log.model, log.record_id)
        facts = self.firsts.setdefault(key, {})
        if log.action == "create":
            facts[log.field] = log.new_value
        elif log.field == "*" and log.action == "delete":
            facts.update(_load(log.old_value))
        elif log.field == "meta":
            facts["meta"] = log.new_value

    def settle(self):
        for (model, record), facts in self.firsts.items():
            if model == ROW and record not in self.rows and facts.get("sheet_node_id"):
                row = ComputationRow(pk=int(record), computation_id=self.c.pk, sheet_node_id=int(facts["sheet_node_id"]), parent_row_id=int(facts["parent_row_id"]) if facts.get("parent_row_id") else None,
                                     instance_no=int(facts.get("instance_no") or 1), description=facts.get("description") or "")
                row.meta = _load(facts.get("meta"))
                self.rows[record] = row
            elif model == FORM and record not in self.forms and facts.get("row_id"):
                self.forms[record] = (str(facts["row_id"]), facts.get("schedule_code") or "")

    def name(self, row: ComputationRow) -> str:
        node = self.nodes.get(row.sheet_node_id)
        return self.labels.of_any_row(node, row, self.form_of_row.get(str(row.pk))).rstrip(" :") if node else "A row of an earlier version"

    def path(self, row: ComputationRow | None) -> list[str]:
        """Heads and blocks from the top down to the row."""
        if row is None:
            return ["The sheet"]
        node = self.nodes.get(row.sheet_node_id)
        out, block = [self.name(row)], self.rows.get(str(row.parent_row_id))
        above = self.nodes.get(node.parent_id) if node else None
        while above is not None:
            if above.node_type == "repeat_slot" and above.is_repeatable:
                out.append(self.name(block) if block is not None else self.labels.plain(above))
            elif above.label:
                out.append(self.labels.plain(above))
            above = self.nodes.get(above.parent_id)
        return out[::-1]

    def place(self, row: ComputationRow | None) -> dict | None:
        return {"row_id": row.pk, "node_key": self.nodes[row.sheet_node_id].key} if row is not None and str(row.pk) in self.present else None

    # ---- lines
    def say(self, log, path: list[str], what: str, old="", new="", kind="text", place=None):
        self.lines.append({"path": path, "particulars": what, "old": "" if old is None else str(old), "new": "" if new is None else str(new), "kind": kind, "place": place,
                           "by": log.user.username if log.user_id else "", "at": log.timestamp})

    def tell(self, log: AuditLog, saved: list[AuditLog]):
        """`saved`: the entries of the same save."""
        teller = {ROW: self.row, FORM: self.form, INFO: self.info, "computation.Computation": self.head, "core.Client": self.client, "practice.SettingValue": self.setting,
                  "documents.ValidationResult": self.check, "imports.StagedImport": self.imported, ITEM: self.item, SHEET: self.item_sheet, ANSWER: self.document}.get(log.model, self.other)
        teller(log, saved)

    def row(self, log, saved):
        row = self.rows.get(log.record_id)
        node = self.nodes.get(row.sheet_node_id) if row is not None else None
        if node is None:
            return
        path, place, f = self.path(row), self.place(row), log.field
        has = lambda name: any(x.field == name for x in saved)
        if log.action == "delete":
            facts = _load(log.old_value)
            self.say(log, path[:-1] or path, f"Deleted: {path[-1]}", facts.get("value") or "", "", "amount")
        elif log.action == "create":
            if f == "value":
                self.say(log, path, "Typed over" if node.node_type == "computed" else "Amount", "", log.new_value, "amount", place)
            elif f == "sheet_node_id" and not has("value") and (node.is_insertable or node.is_repeatable) and log.timestamp - self.c.created_at > TOGETHER:
                self.say(log, path[:-1] or path, f"Added: {path[-1]}", place=place)
            elif f == "meta" and node.node_type != "computed":
                self.form_lines(log, path, node.schedule_code, {}, _load(log.new_value), place)
        elif f == "value":
            self.say(log, path, "Typed over" if node.node_type == "computed" else "Amount", log.old_value, log.new_value, "amount", place)
        elif f == "source" and not has("value"):
            words = dict(SOURCES)
            self.say(log, path, "Source", words.get(log.old_value, log.old_value), words.get(log.new_value, log.new_value), place=place)
        elif f == "description":
            self.say(log, path, "Description", log.old_value, log.new_value, place=place)
        elif f == "reviewed":
            self.say(log, path, "Reviewed", _yes(log.old_value), _yes(log.new_value), place=place)
        elif f == "document_id":
            self.say(log, path, "Document", _document(log.old_value), _document(log.new_value), place=place)
        elif f == "meta":
            self.form_lines(log, path, node.schedule_code, _load(log.old_value), _load(log.new_value), place)

    def form(self, log, saved):
        row_id, code = self.forms.get(log.record_id, ("", ""))
        row = self.rows.get(row_id)
        if row is None or not schedule_registry.has(code) or schedule_registry.get(code).block_master:
            return  # the details of an employer or a property are told from the row itself
        if log.action == "delete":
            if row_id in self.present:  # the details were cleared, the row stays
                self.form_lines(log, self.path(row), code, _load(_load(log.old_value).get("data")), {}, self.place(row))
        elif log.field == "data":
            self.form_lines(log, self.path(row), code, _load(log.old_value), _load(log.new_value), self.place(row))

    def form_lines(self, log, path, code, old, new, place):
        if not schedule_registry.has(code):
            return
        for where, what, before, after, kind in differences(schedule_registry.get(code), old, new):
            self.say(log, [*path, *map(self.labels.fill, where)], self.labels.fill(what), self.labels.fill(before), self.labels.fill(after), kind, place)

    def info(self, log, saved):
        if log.field != "answers" or any(abs(log.timestamp - at) < TOGETHER for at in self.filed_at):
            return  # at filing the answers are only written down once more
        from apps.filing.models import ItrField
        old, new = _load(log.old_value), _load(log.new_value)
        fields = {}
        for f in ItrField.objects.filter(ay=self.c.ay).order_by("form", "position"):
            fields.setdefault(f.key, f)
        for key in [k for k in fields if k in old or k in new] + [k for k in new if k not in fields and not k.startswith("_")]:
            before, after = old.get(key), new.get(key)
            if before == after or before in BLANK and after in BLANK and not (before is False or after is False):
                continue
            f = fields.get(key)
            place = {"info": key}
            if f is not None and f.kind == "rows":
                columns = [{"name": c[0], "label": c[1], "type": c[2], "options": c[3] if len(c) > 3 else []} for c in f.options]
                for where, what, was, now, kind in _rows(columns, before or [], after or [], f.label):
                    self.say(log, ["ITR Info", *where], what, was, now, kind, place)
                continue
            field = {"type": f.kind if f else "text", "options": f.options if f else []}
            self.say(log, ["ITR Info"], f.label if f else key, *_shown(field, before, after), place)

    def head(self, log, saved):
        if log.action == "status":
            self.say(log, ["The return"], "Status", STATUS.get(log.old_value, log.old_value), STATUS.get(log.new_value, log.new_value))
        elif log.field == "*":
            self.say(log, ["The return"], log.note or log.action)
        elif log.action == "update" and log.field in HEADER:
            label, words = HEADER[log.field]
            self.say(log, ["The return"], label, _plain(log.old_value, words), _plain(log.new_value, words), place={"header": log.field})

    def client(self, log, saved):
        if log.action == "update" and log.field in CLIENT:
            field = registry.get_model("core.Client")._meta.get_field(log.field)
            words = dict(field.choices or {})
            self.say(log, ["Client master"], CLIENT[log.field], _plain(log.old_value, words), _plain(log.new_value, words), place={"client": log.field})

    def setting(self, log, saved):
        facts = self.firsts.get((log.model, log.record_id), {})
        d = practice_settings.definitions().get(facts.get("key", ""))
        if d is None or not (log.field == "value" or log.action == "delete"):
            return
        path = ["Settings", {"return": "This return", "client": "Client", "firm": "Firm", "installation": "Installation"}[facts["scope"]]]
        old = _load(log.old_value).get("value") if log.action == "delete" else log.old_value
        says = lambda v: "As the broader setting" if v is None else d.says(v)
        self.say(log, path, d.label, says(old), says(None if log.action == "delete" else log.new_value))

    def check(self, log, saved):
        if log.action == "acknowledge":
            result = registry.get_model("documents.ValidationResult").objects.filter(pk=log.record_id).first()
            self.say(log, ["Warnings"], f"Dismissed: {result.message if result else 'a warning'}", "", log.note)

    def imported(self, log, saved):
        self.say(log, ["Imports"], log.note)

    # ---- the computation sheet of the five statuses
    @property
    def item_words(self) -> dict:
        if self._item_words is None:
            from apps.sheet import rules
            self._item_words = rules.call(self.c.ay, "names")
        return self._item_words

    def item(self, log, saved):
        code = self.firsts.get((log.model, log.record_id), {}).get("code") or next(iter(self.c.item_rows.filter(pk=log.record_id).values_list("code", flat=True)), "")
        words = self.item_words.get(code)
        if words is None or log.action == "create" and (log.field != "boxes" and not (log.field == "code" and not any(x.field == "boxes" for x in saved)) or log.timestamp - self.c.created_at < TOGETHER
                                                        or any(x.field == "source" and x.new_value == "OLD" for x in saved)):
            return
        path = [words["section"], words["label"]]
        if log.action == "delete":
            return self.say(log, path[:1], f"Deleted: {path[1]}", ", ".join(str(v) for v in _load(_load(log.old_value).get("boxes")).values() if v not in BLANK))
        if log.field not in ("boxes", "code"):
            return
        old, new = ({}, {}) if log.field == "code" else (_load(log.old_value) if log.action != "create" else {}, _load(log.new_value))
        if log.action == "create" and not any(v not in BLANK for v in new.values()):
            return self.say(log, path[:1], f"Added: {path[1]}")
        for box, label in words["boxes"].items():
            if not _same(old.get(box), new.get(box)):
                figure = all(str(v or 0).lstrip("-").replace(".", "", 1).isdigit() for v in (old.get(box), new.get(box)) if not isinstance(v, bool))
                was, now = ((_yes(v) if isinstance(v, bool) else "" if v in BLANK else _plain(str(v), {})) for v in (old.get(box), new.get(box)))
                self.say(log, path, label, was, now, "amount" if figure and label not in NOT_FIGURES else "text")

    def item_sheet(self, log, saved):
        if log.field == "computation_id" and log.action == "create" and log.timestamp - self.c.created_at > TOGETHER:
            return self.say(log, ["Computation sheet"], "Figures taken over from the earlier sheet")
        if log.field == "choices" and log.action == "update":
            old, new = _load(log.old_value), _load(log.new_value)
            for k, label in SHEET_HEAD.items():
                if old.get(k) != new.get(k):
                    self.say(log, ["Computation sheet"], label, _plain(old.get(k), {}), _plain(new.get(k), {}))

    def document(self, log, saved):
        from apps.sheet import rules
        facts = self.firsts.get((log.model, log.record_id), {})
        name = rules.call(self.c.ay, "documents").get(facts.get("code", ""), "A document")
        words = {"yes": "Received or filed", "no": "Not needed"}
        if log.action == "delete":
            self.say(log, ["Documents"], name, words.get(_load(log.old_value).get("answer"), ""), "Pending")
        elif log.field == "answer":
            self.say(log, ["Documents"], name, words.get(log.old_value, "Pending"), words.get(log.new_value, "Pending"))
        elif log.field == "document_id" and log.new_value:
            self.say(log, ["Documents"], f"{name}: file", _document(log.old_value), _document(log.new_value))

    def other(self, log, saved):
        name, fields = OTHER[log.model]
        facts = self.firsts.get((log.model, log.record_id), {})
        if log.action == "delete":
            self.say(log, [name], "Deleted")
        elif log.field in fields:
            model = registry.get_model(log.model)._meta.get_field(log.field)
            words = CHOICES.get(log.field) or dict(model.choices or {})
            title = dict(registry.get_model(log.model)._meta.get_field("kind").choices).get(facts.get("kind"), "") if log.model in ("filing.Challan", "filing.Intimation") else ""
            kind = "amount" if log.field in ("amount", "paid_amount") else "text"
            self.say(log, [name, title] if title else [name], fields[log.field], *((log.old_value, log.new_value) if kind == "amount" else (_plain(log.old_value, words), _plain(log.new_value, words))), kind)


# ---------------------------------------------------------------- comparing two states of a form

def _yes(v) -> str:
    return {"True": "Yes", "False": "No"}.get(str(v), "" if v is None else str(v))


def _day(v) -> str:
    try:
        return f"{dt.date.fromisoformat(str(v)[:10]):%d-%m-%Y}"
    except ValueError:
        return str(v)


def _plain(v, words: dict) -> str:
    if v in (None, ""):
        return ""
    return words.get(v) or (_day(v) if len(v) >= 10 and v[4:5] == "-" and v[7:8] == "-" else v)


def _document(pk) -> str:
    if not pk:
        return ""
    found = registry.get_model("documents.Document").objects.filter(pk=pk).first()
    return found.original_name or found.get_document_type_display() if found else "a document since removed"


def _shown(field: dict, old, new) -> tuple:
    """(old, new, kind) of a field as it is printed."""
    t = field["type"]
    if t == "over":  # 0 is a figure here
        return "" if old in (None, "") else old, "" if new in (None, "") else new, "amount"
    if t in ("amount", "number"):
        return "" if old in BLANK else old, "" if new in BLANK else new, "amount" if t == "amount" else "text"
    if t == "bool":
        return ("" if old is None else "Yes" if old else "No"), ("" if new is None else "Yes" if new else "No"), "text"
    if t == "select":
        words = {str(o[0]): o[1] for o in field.get("options") or []}
        return words.get(str(old), old or ""), words.get(str(new), new or ""), "text"
    if t == "date":
        return _day(old) if old else "", _day(new) if new else "", "text"
    return old or "", new or "", "text"


def _same(a, b) -> bool:
    if a == b or a in BLANK and b in BLANK:
        return True
    try:
        return Decimal(str(a)) == Decimal(str(b)) and not isinstance(a, bool)
    except InvalidOperation:
        return False


def differences(sched, old: dict, new: dict):
    """(path inside the form, field, old, new, kind) for every field that is not the same."""
    old, new = _cleaned(sched, old), _cleaned(sched, new)
    for sec in sched.schema().get("sections", []):
        title = [sec["title"]] if sec.get("title") else []
        for f in [*sec.get("fields", []), *(r["field"] for r in sec.get("foot", []) if "field" in r)]:
            if not _same(old.get(f["name"]), new.get(f["name"])):
                yield title, f["label"], *_shown(f, old.get(f["name"]), new.get(f["name"]))
        if "table" in sec:
            name = sec["table"]["name"]
            for where, *rest in _rows(sec["table"]["columns"], old.get(name) or [], new.get(name) or [], sec.get("title") or "Row"):
                yield where, *rest
        if "grid" in sec:
            g = sec["grid"]
            for i, month in enumerate(g["rows"]):
                a, b = (((x.get(g["name"]) or [])[i:i + 1] or [{}])[0] for x in (old, new))
                for f in g["columns"]:
                    if not _same(a.get(f["name"]), b.get(f["name"])):
                        yield [*title, month], f["label"], *_shown(f, a.get(f["name"]), b.get(f["name"]))
        if "picker" in sec:
            yield from _items(sec["picker"], old.get(sec["picker"]["name"]) or [], new.get(sec["picker"]["name"]) or [], title)


def _cleaned(sched, data: dict) -> dict:
    """Both states in the present format of the form; an old one that no longer fits is compared as it was stored."""
    try:
        return sched.to_json(sched.clean(data))
    except Exception:  # noqa: BLE001  (a form that has since become stricter must not hide the change)
        return data


def _own_name(fields: list, row: dict) -> str:
    return next((str(row[f["name"]]) for f in fields if f["type"] in ("text", "tan", "pan") and not f.get("beside") and row.get(f["name"])), "")


def _pairs(old: list, new: list, identity):
    """Rows of two lists put side by side: the same ones first, then by what they are, then in order. None = not there."""
    left, right = list(old), list(new)
    for row in list(left):
        if row in right:
            left.remove(row), right.remove(row)
    pairs = []
    for test in (identity, lambda r: r.get("kind")):
        for a in list(left):
            b = next((b for b in right if test(b) == test(a)), None)
            if b is not None and (test is identity and identity(a)[1:] != ("",) or test is not identity):
                pairs.append((a, b)), left.remove(a), right.remove(b)
    return pairs + [(a, None) for a in left] + [(None, b) for b in right]


def _rows(columns: list, old: list, new: list, title: str):
    for a, b in _pairs(old, new, lambda r: ("", _own_name(columns, r))):
        name = _own_name(columns, b or a)
        where = [title, name] if name else [title, f"Row {(new if b else old).index(b or a) + 1}"]
        yield from _fields(columns, where, a, b)


def _fields(fields: list, where: list, a: dict | None, b: dict | None):
    said = False
    for f in fields:
        was, now = (a or {}).get(f["name"]), (b or {}).get(f["name"])
        if not (was == now if f["type"] == "over" else _same(was, now)):
            said = True
            yield where, f["label"], *_shown(f, was, now)
    if not said and (a is None or b is None):
        yield where, "Added" if a is None else "Deleted", "", "", "text"


def _items(p: dict, old: list, new: list, title: list):
    known = lambda r: p["kinds"].get(r.get("kind")) or {"fields": [], "sub": None}
    for a, b in _pairs(old, new, lambda r: (r.get("kind"), _own_name(known(r)["fields"], r))):
        one, kind = b or a, known(b or a)
        name = _own_name(kind["fields"], one)
        where = [*title, picker_catalogue.label(p["slot"], one.get("kind")) + (f" ({name})" if name else "")]
        found = list(_fields(kind["fields"], where, a, b))
        inner = list(differences(schedule_registry.get(kind["sub"]), (a or {}).get("detail") or {}, (b or {}).get("detail") or {})) if kind["sub"] else []
        yield from [x for x in found if not (inner and x[1] in ("Added", "Deleted"))]
        for w, *rest in inner:
            yield [*where, *w], *rest


# ---------------------------------------------------------------- the list

def _told(comp) -> list[dict]:
    entries = _entries(comp, _records(comp))
    teller = Teller(comp)
    teller.filed_at = [x.timestamp for x in entries if x.model == "computation.Computation" and x.action == "status" and x.new_value == "filed"]
    for x in entries:
        teller.learn(x)
    teller.settle()
    by_record: dict = {}
    for x in entries:
        by_record.setdefault((x.model, x.record_id), []).append(x)
    for x in entries:
        teller.tell(x, [y for y in by_record[(x.model, x.record_id)] if y.action == x.action and abs(y.timestamp - x.timestamp) < TOGETHER])
    return teller.lines[::-1]


def last_review(comp, user=None) -> dict | None:
    """When a reviewer last decided on it: this user, or else anyone."""
    logs = AuditLog.objects.filter(model="computation.Computation", record_id=str(comp.pk), action="status", old_value="review").select_related("user").order_by("-timestamp")
    log = (logs.filter(user=user).first() if user else None) or logs.first()
    return {"at": log.timestamp, "by": log.user.username if log.user_id else "", "to": STATUS.get(log.new_value, log.new_value)} if log else None


def _bound(value: str, end: bool):
    if not value:
        return None
    try:
        day = dt.date.fromisoformat(value)
    except ValueError as exc:
        raise BusinessRuleError("Dates are YYYY-MM-DD.") from exc
    return timezone.make_aware(dt.datetime.combine(day + dt.timedelta(days=int(end)), dt.time()))


def summary(comp, user=None, by: str = "", since: str = "", until: str = "", after_review: bool = False, page: int = 1) -> dict:
    """The lines that match, newest first, numbered; with the people who changed anything, for the filter."""
    lines = _told(comp)
    people = sorted({x["by"] for x in lines if x["by"]})
    start, end, review = _bound(since, False), _bound(until, True), last_review(comp, user)
    if by:
        lines = [x for x in lines if x["by"] == ("" if by == "software" else by)]
    if start:
        lines = [x for x in lines if x["at"] >= start]
    if end:
        lines = [x for x in lines if x["at"] < end]
    if after_review and review:
        lines = [x for x in lines if x["at"] > review["at"]]
    for i, x in enumerate(lines, start=1):
        x["no"] = i
    pages = max(1, -(-len(lines) // PAGE))
    page = min(max(page, 1), pages)
    return {"lines": lines[(page - 1) * PAGE:page * PAGE], "total": len(lines), "page": page, "pages": pages, "people": people, "last_review": review, "all": lines}


def as_csv(lines: list[dict]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    safe = lambda v: f"'{v}" if str(v)[:1] in "=+-@" and not str(v).lstrip("-").replace(".", "", 1).isdigit() else v  # a text a spreadsheet would run as a formula
    w.writerow(("Sl. No.", "Particulars", "Old value", "New value", "Modified by", "Modified on"))
    for x in lines:
        w.writerow([safe(v) for v in (x["no"], " > ".join([*x["path"], x["particulars"]]), x["old"], x["new"], x["by"] or "Software", f"{timezone.localtime(x['at']):%d-%m-%Y %H:%M}")])
    return out.getvalue()
