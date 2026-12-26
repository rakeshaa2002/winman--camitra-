"""
Turns an engine result into the tree the React sheet draws. The frontend performs no calculation: every value,
label, column, marker and hidden-row note comes from here.

WHY A ROW IS NOT THERE
  hidden_notes says it reason by reason, because the reasons mean different things to a preparer: "regime" is a choice
  the client could change, "status" is a row that never applies to this kind of assessee, "facts" is a row already
  entered that this return's own facts rule out, "kept" is one entered while the client had another status.
  A head of income closed to the status (heads.py) is not hidden: closed_line draws it in grey, with the reason.
"""
from __future__ import annotations

from decimal import Decimal

from apps.core import statuses
from apps.core.services import client_age_band
from apps.practice import regime_option
from apps.practice import settings as practice_settings
from apps.salary.routes import spoken_months
from apps.taxrules.models import CONCESSIONAL, REGIMES

from . import deductions, forms, schedule_registry, working
from .engine import STATEMENTS, ZERO, Engine, EngineResult, indian
from .labels import Labels
from .models import Computation, ComputationRow, SheetNode

NOT_ALLOWED_UNDER = {"new": "the new regime (s.115BAC)", "115BAA": "s.115BAA"}


def _fmt(v) -> str | None:
    if v is None:
        return None
    return format(Decimal(v).quantize(Decimal("0.01")), "f")


def kept_entries(engine: Engine) -> list[ComputationRow]:
    """What was entered while the client had another status and has no row under this one: figures and forms, not the empty
    rows and headings that came with them."""
    from .services import is_blank_row
    return [r for r in engine.kept if r.sheet_node.node_type != "repeat_slot" and not r.sheet_node.hidden and not is_blank_row(r, engine.schedules.get(r.id))]


class TreeBuilder:
    def source_of(self, row) -> str | None:
        """Where the figure of a row came from. A row that gathers figures entered elsewhere (TDS) has theirs."""
        out = self.r.outputs.get(row.id) if row else None
        if row is None or (row.value is None and out is None):
            return None
        if "gathered_from" not in (out or {}):
            return row.source
        found = {*out["gathered_from"], *([row.source] if out["own_entries"] else [])}
        return found.pop() if len(found) == 1 else "SEVERAL" if found else None

    def __init__(self, comp: Computation, engine: Engine, result: EngineResult, issue_count: int, doc_count: int, form: tuple[str, str] = ("", "")):
        self.c = comp
        self.form = form  # (the ITR form of this return, why it is not ITR-1)
        self.e = engine
        self.r = result
        self.sheet = engine.sheet
        self.labels = Labels(engine.rules, engine.regime, engine)
        self.hidden: dict[str, list] = {"regime": [0, []], "status": [0, []], "facts": [0, []], "kept": [0, []]}  # reason -> [count, names]
        self.kept = kept_entries(engine)
        self.issue_count = issue_count
        self.doc_count = doc_count

    def is_blank(self, row: ComputationRow) -> bool:
        from .services import is_blank_row
        return is_blank_row(row, self.e.schedules.get(row.id))

    def label(self, n: SheetNode, value=None) -> str:
        return self.labels.text(n, value=value)

    def row_label(self, n: SheetNode, row: ComputationRow | None) -> str:
        sd = self.e.schedules.get(row.id) if row else None
        return self.labels.of_row(n, row, sd.data if sd else None)

    def base(self, n: SheetNode, ident: str, depth: int, **kw) -> dict:
        item = {
            "id": ident, "key": n.key, "label": self.label(n), "style": n.label_style, "type": n.node_type,
            "depth": depth, "col": n.value_col, "mirror_col": n.mirror_col, "value": None, "entered": None,
            "source": None, "row_id": None, "block_row_id": None, "editable": False, "schedule_code": n.schedule_code or None,
            "rule": self.labels.rule(n) or None, "more": self.labels.more(n) or None, "help": self.labels.help(n) or None,
            "statement": n.schedule_code in STATEMENTS, "tint": n.warning_tint, "document_required": n.document_required,
            "document_type": n.required_document_type or None, "has_document": False, "reviewed": False,
            "note": None, "error": None, "children": [], "collapsible": False, "itr": n.itr_field_map or None,
            "unavailable": n.why_unavailable(self.e.status) or None,
        }
        item.update(kw)
        return item

    def visible_or_count(self, n: SheetNode) -> bool:
        if n.hidden:
            return False
        reason = self.e.hidden_reason(n)
        if reason is None:
            return True
        if reason == "closed":
            return False  # a head has its grey line; what was entered in a row a picker would offer is counted in hidden_notes
        # only called under a heading that is itself on the sheet: a hidden heading counts once, not row by row
        count = len(self.e.rows_by_node.get(n.key, []))
        if not n.is_insertable and reason != "facts":
            count = max(1, count)
        if count:
            self.hidden[reason][0] += count
            self.hidden[reason][1].append(self.labels.plain(n))
        return False

    def hidden_notes(self) -> list[dict]:
        regime, who = self.e.regime, statuses.WITH_ARTICLE[self.e.status]
        self.hidden["kept"] = [len(self.kept), [self.labels.plain(r.sheet_node) for r in self.kept]]
        why = {
            "regime": f"hidden: not allowed under {NOT_ALLOWED_UNDER.get(regime, regime)}." if regime in CONCESSIONAL
                      else "hidden: applicable only under the new regime.",
            "status": f"left out: never applicable to {who}, under any regime.",
            "facts": "not counted: the other entries of this return rule them out.",
            "kept": f"kept, but not counted: entered under another status, and not a row of {who}.",
        }
        return [{"reason": reason, "count": n, "text": f"{n} row{'s' if n != 1 else ''} {why[reason]}", "rows": names}
                for reason, (n, names) in self.hidden.items() if n]

    def error_for(self, key, ctx):
        return self.r.errors.get(f"{key}@{ctx}")

    def build(self) -> list[dict]:
        return self.children_of(None, None, 0)

    def children_of(self, parent_id, ctx, depth) -> list[dict]:
        items = []
        for n in self.sheet.children.get(parent_id, []):
            if n.is_insertable and not n.is_repeatable:
                continue  # rendered by its slot
            items.extend(self.render(n, ctx, depth))
        return items

    def render(self, n: SheetNode, ctx, depth) -> list[dict]:
        if n.key in self.sheet.closed and not n.hidden:
            return [self.closed_line(n, depth)]
        if not self.visible_or_count(n):
            return []
        t = n.node_type
        if n.why_unavailable(self.e.status) and t != "repeat_slot":
            return self.render_unavailable(n, ctx, depth)
        if self.is_empty_block_group(n):
            return []  # "Let-out properties" appears once a property is picked
        if t == "repeat_slot":
            return self.render_slot(n, ctx, depth)
        if t in ("input", "schedule"):
            return self.render_value_rows(n, ctx, depth)
        value = self.r.values.get((n.key, ctx)) if t != "header" or n.formula else None
        if n.show_if_nonzero and not value and not self.e.always_shown(n.key):
            return []
        item = self.base(n, f"n:{n.key}:{ctx or ''}", depth, value=_fmt(value), block_row_id=ctx,
                         error=self.error_for(n.key, ctx))
        item["label"] = self.label(n, value)
        if value is not None and n.label_if_negative and Decimal(value) < 0:
            item["show_abs"] = True  # "Refund due 10,160" rather than "Balance payable -10,160"
        item["note"] = self.e.note_for(n.key) or None
        if n.typed_over:
            item.update(self.typing(n, ctx, value))
        if n.key == "chapter_via":
            item["said"] = {"errors": [], "notes": self.about_deductions()}
        if n.key == "footnotes":
            item["issue_count"] = self.issue_count
        if n.key == "documents_list":
            item["document_count"] = self.doc_count
        kids = self.working_items(item["id"], working.for_total(self.e, n.key), depth + 1) + self.children_of(n.id, ctx, depth + 1)
        if n.parent_id is None:
            picker = self.block_picker(n, depth + 1)
            if picker:
                kids.append(picker)
        if kids:
            item["children"] = kids
            item["collapsible"] = True
            if self.e.status in n.fold_empty and not self.entered_under(n):
                item["start_collapsed"] = True
        return [item]

    def entered_under(self, n: SheetNode) -> bool:
        return any(not self.is_blank(r) for r in self.e.rows_by_node.get(n.key, [])) or any(self.entered_under(c) for c in self.sheet.children.get(n.id, []))

    def closed_line(self, n: SheetNode, depth) -> dict:
        """A head of income the status cannot use: its name in grey and the reason, no figure and nothing under it. Entries
        made in it while the client had another status are counted on the line, so nobody thinks they are lost."""
        under = [r for r in self.kept if self.stands_under(r.sheet_node, n)]
        self.kept = [r for r in self.kept if r not in under]
        return {"id": f"u:{n.key}", "key": n.key, "label": self.labels.plain(n), "style": n.label_style, "type": "header", "depth": depth, "col": n.value_col,
                "mirror_col": None, "value": None, "entered": None, "source": None, "row_id": None, "block_row_id": None, "editable": False, "children": [],
                "closed": True, "unavailable": self.sheet.closed[n.key],
                "note": f"{len(under)} {'entry' if len(under) == 1 else 'entries'} kept, not counted" if under else None}

    def stands_under(self, n: SheetNode, head: SheetNode) -> bool:
        while n is not None and n.key != head.key:
            n = self.sheet.by_id.get(n.parent_id)
        return n is not None

    def typing(self, n: SheetNode, ctx, value) -> dict:
        """A computed row a person may type over, and what it looks like once someone has: the typed figure in its place,
        marked, with the engine's own figure beside it."""
        row = self.e.typed_over.get((n.key, ctx))
        out = {"can_type_over": True, "entered": _fmt(value)}
        if row is not None:
            computed = self.r.computed[(n.key, ctx)]
            out.update(row_id=row.id, source=row.source, overridden=True, computed=_fmt(computed), deletable=True, reviewed=row.reviewed,
                       note=f"computed {indian(abs(computed))}")
        return out

    def render_unavailable(self, n: SheetNode, ctx, depth) -> list[dict]:
        """A seeded-only head or fixed row: shown, takes no figure, and says why when it is opened. Rows of the type
        entered before are kept."""
        rows = [r for r in self.e.rows_by_node.get(n.key, []) if r.value]
        if rows:
            return [self.row_item(n, r, ctx, depth) for r in rows]
        value = self.r.values.get((n.key, ctx)) if n.formula and n.node_type == "header" else None
        item = self.base(n, f"u:{n.key}", depth, value=_fmt(value), schedule_code=None, document_required="none")
        kids = self.children_of(n.id, ctx, depth + 1)
        if kids:
            item.update(children=kids, collapsible=True, start_collapsed=True)
        return [item]

    def is_empty_block_group(self, n: SheetNode) -> bool:
        blocks = [c for c in self.sheet.children.get(n.id, []) if c.is_repeatable and c.is_insertable]
        return n.node_type == "header" and bool(blocks) and not any(self.e.rows_by_node.get(b.key) for b in blocks)

    def block_picker(self, head: SheetNode, depth) -> dict | None:
        """The blank row of a head whose picker adds whole blocks: Self occupied / Let-out / Deemed let-out."""
        opts = []
        for c in self.sheet.children.get(head.id, []):
            if not self.e.node_visible(c):
                continue
            if c.is_insertable and not c.is_repeatable:
                opts.append(self.option(c, self.label(c)))
            opts += [self.option(b, f"{self.label(c)} - {b.label.replace('{n}', 'N').rstrip(':')}")
                     for b in self.sheet.children.get(c.id, []) if b.is_repeatable and b.is_insertable and self.has_room(b, None)]
        if not opts:
            return None
        return self.picker_row(head, None, depth, opts)

    def has_room(self, n: SheetNode, ctx) -> bool:
        if n.node_type != "repeat_slot":  # a row type is picked once, most items of the Chapter VI-A list any number of times
            return deductions.room_for(n.key, {k for k, rows in self.e.rows_by_node.items() if any(r.parent_row_id == ctx for r in rows)})
        limit = n.max_instances
        return not limit or len([r for r in self.e.rows_by_node.get(n.key, []) if r.parent_row_id == ctx]) < limit

    def working_items(self, ident: str, lines, depth) -> list[dict]:
        return [{"id": f"w:{ident}:{i}", "key": "working", "type": "working", "label": label, "style": "working", "depth": depth, "col": 1,
                 "value": _fmt(amount), "editable": False, "children": []} for i, (label, amount) in enumerate(lines)]

    def row_item(self, n: SheetNode, row: ComputationRow | None, ctx, depth) -> dict:
        ident = f"r:{row.id}" if row else f"v:{n.key}:{ctx or ''}"
        detailed = row is not None and n.node_type == "input" and self.e.governing_schedule(row) is not None
        value = self.r.row_values.get(row.id) if row else None
        entered = self.r.entered.get(row.id) if row else None
        if row is not None and n.node_type == "input" and row.value is None:
            value = None
        item = self.base(n, ident, depth, value=_fmt(value), entered=_fmt(entered), row_id=row.id if row else None,
                         block_row_id=ctx, editable=(n.node_type == "input" and not detailed), from_schedule=detailed, deletable=row is not None and n.is_insertable, source=self.source_of(row),
                         has_document=bool(row and row.document_id), reviewed=bool(row and row.reviewed),
                         error=self.error_for(n.key, ctx))
        item["label"] = self.row_label(n, row)
        if self.sheet.by_id.get(n.parent_id) is not None and self.sheet.by_id[n.parent_id].key == deductions.SLOT and row is not None:
            item.update(col=2, edit_col=1, inner=_fmt(entered))  # what was paid in the inner column, what is allowed beside it
            if row.sheet_node.key == "d_80ccd2":
                item["source"] = "AUTO"  # comes from the salary
        if row is not None and deductions.is_item(row):
            return self.deduction(item, row)
        lines = working.for_row(self.e, n, row, ctx, entered, value) if row is not None and value is not None else []
        if lines:
            item["children"] = self.working_items(ident, lines, depth + 1)
        elif row is not None and entered is not None and value is not None and Decimal(entered) != Decimal(value):
            item["note"] = f"entered {Decimal(entered):,.0f}; counted {Decimal(value):,.0f}"
        if n.key == "d_80cch" and row is not None and row.value and not deductions.cch_label(getattr(self.e.schedules.get(row.id), "data", None)):
            item["note"] = "80CCH(1) or 80CCH(2)? Choose in \"...\"; counted as the Government's contribution until then"
        if row is not None and row.meta.get("months"):
            item["note"] = f"for {spoken_months(row.meta['months'])}"
        if row is not None and row.id in self.r.outputs:
            running = self.r.outputs[row.id].get("running")
            if running:
                item["running"] = {k: _fmt(v) for k, v in running.items()}
        return item

    def deduction(self, item: dict, row: ComputationRow) -> dict:
        """An item of the Chapter VI-A list: what is wrong in red and what is worth knowing in brown, under its name."""
        auto, said = deductions.NODES[row.sheet_node.key].auto, self.e.deductions.said(row)
        if auto:
            item.update(value=_fmt(self.r.row_values.get(row.id)), inner=None, editable=False, source="AUTO")
        elif row.value is None:
            said = {"errors": [], "notes": said["notes"]}  # picked a moment ago: nothing is wrong yet
        item["said"] = said
        return item

    def render_value_rows(self, n: SheetNode, ctx, depth) -> list[dict]:
        rows = [r for r in self.e.rows_by_node.get(n.key, []) if r.parent_row_id == ctx]
        if n.is_insertable:
            return [self.row_item(n, r, ctx, depth) for r in rows]
        if n.show_if_nonzero and not any(r.value for r in rows):
            return []
        return [self.row_item(n, rows[0] if rows else None, ctx, depth)]

    def option(self, c: SheetNode, label: str, note: str = "") -> dict:
        return {"note": note, "key": c.key, "label": label, "section": self.labels.figure(f"s:{c.section_ref_key}") if c.section_ref_key else "", "has_schedule": bool(c.schedule_code), "opens": c.node_type != "input" and bool(c.schedule_code),
                "node_type": c.node_type, "value_col": c.value_col, "schedule_code": c.schedule_code or None,
                "regime_visibility": c.regime_visibility, "required_document_type": c.required_document_type or None,
                "unavailable": c.why_unavailable(self.e.status) or forms.why_not_on(c, *self.form) or None}

    def picker_options(self, slot: SheetNode, ctx=None) -> list[dict]:
        opts = []
        if slot.key == deductions.SLOT:
            return self.deduction_options(slot)
        for c in self.sheet.children.get(slot.id, []):
            if c.is_insertable and c.key not in deductions.SUPERSEDED and self.e.node_visible(c) and self.has_room(c, ctx):
                opts.append(self.option(c, self.label(c), self.already_entered(slot, c, ctx)))
        return sorted(opts, key=lambda o: o["label"].lower())

    def about_deductions(self) -> list[str]:
        t, out = self.r.total, []
        claimed = sum((t(k) for k in ("group_80cce", "via_others_total", "d_80gg", "d_80g", *deductions.RENT_NODES, *deductions.DONATION_NODES)), ZERO)
        if claimed > t("via_total"):
            out.append("Total is limited to the gross total income.")
        if self.e.status in (statuses.INDIVIDUAL, statuses.HUF) and self.e.deductions.form > 1:
            out.append(f"These rows need {'ITR-3' if self.e.deductions.form == 3 else 'ITR-2 or ITR-3'}, not ITR-1.")
        return out

    def deduction_options(self, slot: SheetNode) -> list[dict]:
        """The whole Chapter VI-A list of this kind of client, in its own order. What the regime does not allow is offered too:
        it is kept for the comparison."""
        nodes, resident, opts = {c.key: c for c in self.sheet.children.get(slot.id, [])}, bool(self.e.context_flag("is_resident", None)), []
        for d in deductions.offered(self.e.status, resident):
            c = nodes.get(d.node)
            if c is not None and self.has_room(c, None):
                opts.append(self.option(c, self.label(c), "" if self.e.rules.allowed(self.e.regime, d.section) else deductions.refusal(self.e.regime)))
        return opts

    def already_entered(self, slot: SheetNode, c: SheetNode, ctx) -> str:
        """What the picker says beside a second way to enter the same salary."""
        other = next((o for o in self.sheet.children.get(slot.id, []) if c.one_of and o.one_of == c.one_of and o.key != c.key
                      and any(r.parent_row_id == ctx and not self.is_blank(r) for r in self.e.rows_by_node.get(o.key, []))), None)
        return f"Only for other months: the salary is already entered as '{self.labels.plain(other)}'." if other else ""

    def render_inserted(self, slot: SheetNode, ctx, depth) -> list[dict]:
        rows = []
        insertable = {c.key: c for c in self.sheet.children.get(slot.id, []) if c.is_insertable}
        for key, node in insertable.items():
            if not self.visible_or_count(node):
                continue
            elsewhere = forms.why_not_on(node, *self.form)  # an empty Form 16 row on ITR-2: nothing to see, nothing to enter
            for r in self.e.rows_by_node.get(key, []):
                if r.parent_row_id == ctx and not (elsewhere and self.is_blank(r)):
                    rows.append((r.position, r.id, node, r))
        rows.sort(key=lambda x: (x[0], x[1]))
        return [self.row_item(node, r, ctx, depth) for _, _, node, r in rows]

    def picker_item(self, slot: SheetNode, ctx, depth) -> dict | None:
        opts = self.picker_options(slot, ctx)
        if opts and slot.key == deductions.SLOT:
            count = len(deductions.offered(self.e.status, bool(self.e.context_flag("is_resident", None))))
            return {**self.picker_row(slot, ctx, depth, opts), "options": opts, "list_size": count}
        return self.picker_row(slot, ctx, depth, opts) if opts else None

    @staticmethod
    def picker_row(slot: SheetNode, ctx, depth, opts) -> dict:
        """The blank row at the end of a block. It exists only in this payload: it is never a ComputationRow."""
        opts = sorted(opts, key=lambda o: o["label"].lower())
        return {"id": f"p:{slot.key}:{ctx or ''}", "key": slot.key, "type": "picker", "label": "", "depth": depth,
                "block_row_id": ctx, "options": opts, "children": [], "editable": False, "style": "normal",
                "col": None, "value": None}

    def render_slot(self, slot: SheetNode, ctx, depth) -> list[dict]:
        if slot.is_repeatable:
            out = []
            blocks = self.e.rows_by_node.get(slot.key, [])
            sched = schedule_registry.get(slot.schedule_code) if slot.schedule_code else None
            for b in blocks:
                item = self.base(slot, f"b:{b.id}", depth, row_id=b.id, block_row_id=b.id, type="block", collapsible=True,
                                 deletable=len(blocks) > slot.default_instances)  # Employer-1 alone would only come back
                item["label"] = self.row_label(slot, b)
                item["inline"] = sched.inline(b.meta) if sched else ""
                kids = self.render_inserted(slot, b.id, depth + 1)
                picker = self.picker_item(slot, b.id, depth + 1)
                if picker:
                    kids.append(picker)
                kids += self.children_of_fixed(slot, b.id, depth + 1)
                item["children"] = kids
                out.append(item)
            if not slot.is_insertable and self.has_room(slot, None):
                out.append({"id": f"a:{slot.key}", "key": slot.key, "type": "add_block", "depth": depth,
                            "label": f"Add {self.labels.text(slot, len(blocks) + 1).rstrip(':')}", "children": [],
                            "editable": False, "style": "normal", "col": None, "value": None})
            return out
        kids = self.render_inserted(slot, ctx, depth if not slot.label else depth + 1)
        picker = self.picker_item(slot, ctx, depth if not slot.label else depth + 1)
        if picker:
            kids.append(picker)
        kids += self.children_of_fixed(slot, ctx, depth if not slot.label else depth + 1)
        if not slot.label:
            return kids
        item = self.base(slot, f"s:{slot.key}:{ctx or ''}", depth, type="header", collapsible=True)
        item["children"] = kids
        if item["unavailable"]:
            item["start_collapsed"] = True
        return [item]

    def children_of_fixed(self, slot: SheetNode, ctx, depth) -> list[dict]:
        items = []
        for n in self.sheet.children.get(slot.id, []):
            if not n.is_insertable:
                items.extend(self.render(n, ctx, depth))
        return items


def computation_header(comp: Computation) -> dict:
    c = comp.client
    return {
        "id": comp.id, "ay": comp.ay, "status": comp.status, "filing_regime": comp.filing_regime,
        "filing_regime_label": comp.get_filing_regime_display(), "employer_regime": comp.employer_regime,
        "expected_filing_date": comp.expected_filing_date.isoformat() if comp.expected_filing_date else None,
        "prepared_by": comp.prepared_by.username if comp.prepared_by else None,
        "approved_by": comp.approved_by.username if comp.approved_by else None,
        "approved_at": comp.approved_at.isoformat() if comp.approved_at else None,
        "filed_on": comp.filed_on.isoformat() if comp.filed_on else None,
        "assessee_status": comp.assessee_status, "status_label": comp.get_assessee_status_display(),
        "filing_section": comp.filing_section, "filing_section_label": comp.get_filing_section_display(),
        "supersedes_id": comp.supersedes_return_id, "superseded_by_id": getattr(getattr(comp, "superseded_by", None), "id", None),
        "ack_no": comp.ack_no, "original_ack_no": comp.original_ack_no,
        "original_filing_date": comp.original_filing_date.isoformat() if comp.original_filing_date else None,
        "locked": comp.is_locked, "snapshot_totals": comp.snapshot_totals,
        "client": {"id": c.id, "name": c.name, "pan": c.pan, "date_of_birth": c.date_of_birth.isoformat(),
                   "residential_status": c.residential_status, "age_band": client_age_band(c, comp.ay, comp.assessee_status)},
    }


def settings_line(comp: Computation, engine: Engine) -> dict:
    """The settings behind the figures, each with the scope it came from, and what the regime would be by default."""
    names = practice_settings.definitions()
    by_default = practice_settings.resolve(comp.firm_id, comp.client, comp)["default_regime"]
    regime = by_default.value or engine.rules.regimes()[0]
    return {"rows": [practice_settings.as_json(r, names[r.key]) for r in engine.settings.values() if "return" in names[r.key].scopes],
            "default_regime": {"value": regime, "label": dict(REGIMES)[regime], "scope_label": by_default.said if by_default.value else "default of the law", "differs": regime != comp.filing_regime}}


def build_payload(comp: Computation, engine: Engine, result: EngineResult, issues: list[dict]) -> dict:
    from apps.documents.services import documents_for_computation
    from apps.filing import challans, checks

    from .services import next_sections, own_sections

    docs = documents_for_computation(comp, engine)
    open_issues = [i for i in issues if not i["resolved"]]
    form = getattr(comp, "_form", None) or forms.decision(comp)
    tb = TreeBuilder(comp, engine, result, len(open_issues), len(docs), (form.form, form.why))
    tree = tb.build()
    key_totals = ["salaries", "gti", "via_total", "total_income", "tax_on_total_income", "net_tax_liability", "balance_payable"]
    from apps.sheet import services as item_sheet
    return {
        "computation": {**computation_header(comp), "item_sheet": item_sheet.serves(comp), "regimes": [{"code": r, "label": dict(REGIMES)[r]} for r in engine.rules.regimes()],
                        "sections": own_sections(comp), "next_sections": next_sections(comp), "itr_form": form.form, "itr_form_reason": form.why,
                        "form_choice": {"recommended": form.recommended, "chosen": form.chosen, "reasons": form.reasons, "options": form.options},
                        "settings": settings_line(comp, engine), "regime_option": regime_option.payload(comp, engine.rules),
                        "scope_line": tb.labels.fill(form.scope_line), "pay": challans.offers(comp, engine, result)},
        "tree": tree,
        "hidden_notes": tb.hidden_notes(),
        "totals": {k: _fmt(result.total(k)) for k in key_totals},
        "errors": [{"where": k, "message": v} for k, v in result.errors.items()]
                  + [i for i in open_issues if i["severity"] == "error"],
        "issues": issues,
        "checks": checks.lists(comp, engine, result, issues, form),
        "documents": docs,
        "regime_comparison": getattr(comp, "_regime_comparison", None),
    }
