"""
What a row is called on this return. One place, so that the sheet, the pending issues and the list of documents agree.

  {n} instance number   {sec} section label of the year   {rate} the flat rate of the status
  {p:key} a number, {l:key} the same in lakh where that is how it is spoken of, {t:key} a text from tax_year_param
  {s:key} the section label of the year for a logical key (SectionRef)
  {p:key@old} the figure of that regime, whatever the return is filed under
  {x:name} a figure of this return itself (Engine.live): only in the lines that explain a row
A label or a line of help never carries a typed figure. The wording of the "..." forms uses the same placeholders;
fill() puts the figures in when the form is sent to the browser.

A row that repeats is called by its own name: "Employer 1: Infosys Ltd", "Minor child: Daman". The name comes from the
instance's own data (Schedule.instance_name); without one the number alone is used.
"""
from __future__ import annotations

import re
from decimal import Decimal

from . import deductions, schedule_registry
from .engine import LIVE_NAMES, indian

PLACEHOLDER = re.compile(r"\{(n|sec|rate|[pltxs]:\w+(?:@\w+)?)\}")


def spoken(v) -> str:
    """"50 lakh", "1,25,000", "5,000"."""
    v = Decimal(v)
    return f"{v / 100000:.0f} lakh" if v >= 1000000 and v % 100000 == 0 else indian(v)


class Labels:
    def __init__(self, rules, regime: str, engine=None):
        self.rules, self.regime, self.status, self.engine = rules, regime, rules.status, engine

    def _fill(self, node, name: str, instance) -> str:
        if name == "n":
            return str(instance or 1)
        if name == "sec":
            return self.rules.label(node.section_ref_key, node.section_ref_key)
        if name == "rate":
            return indian(self.rules.flat_rate(self.regime) or 0)
        return self.figure(name)

    def figure(self, name: str) -> str:
        kind, key = name.split(":")
        key, _, regime = key.partition("@")
        if kind == "x":
            if key not in LIVE_NAMES:
                raise LookupError(f"unknown figure '{key}'")
            return self.engine.live(key) if self.engine else "0"
        if kind == "s":
            return self.rules.label(key, "")
        if kind == "t":
            return self.rules.param_text(regime or self.regime, key).replace(",", ", ")
        return (indian if kind == "p" else spoken)(self.rules.param(regime or self.regime, key))

    def fill(self, data):
        """A form's wording, or its computed lines, with the figures in place. Text the user typed is left as it is."""
        if isinstance(data, str):
            return PLACEHOLDER.sub(self._fill_or_leave, data) if "{" in data else data
        if isinstance(data, dict):
            return {k: self.fill(v) for k, v in data.items()}
        return [self.fill(v) for v in data] if isinstance(data, (list, tuple)) else data

    def _fill_or_leave(self, m) -> str:
        try:
            return self.figure(m[1]) if ":" in m[1] else m[0]
        except LookupError:
            return m[0]

    def template(self, node, value=None) -> str:
        """The wording before the figures are filled in."""
        if value is not None and node.label_if_negative and value < 0:
            return node.label_if_negative
        mine = node.status_labels.get(f"{self.status}/{self.regime}") or node.status_labels.get(self.status)
        return mine or (node.label_old if self.regime == "old" and node.label_old else node.label)

    def text(self, node, instance=None, value=None) -> str:
        return PLACEHOLDER.sub(lambda m: self._fill(node, m[1], instance), self.template(node, value))

    def rule(self, node) -> str:
        """The rule behind the figure of a row, in one line; "" if it has none."""
        said = node.rule_text
        line = next((said[k] for k in (f"{self.status}/{self.regime}", self.status, self.regime, "") if k in said), "")
        return self._explain(node, line)

    def more(self, node) -> str:
        return self._explain(node, node.long_help)

    def help(self, node) -> str:
        return self._explain(node, node.help_text)

    def _explain(self, node, text: str) -> str:
        return PLACEHOLDER.sub(lambda m: self._fill(node, m[1], None), text) if "{" in text else text

    def plain(self, node) -> str:
        """The name of a row that is not on this return: its rates may not exist here, so they are left out."""
        text = re.sub(r"\s*@.*$", "", self.template(node))
        try:
            return PLACEHOLDER.sub(lambda m: self._fill(node, m[1], None), text).rstrip(" :")
        except LookupError:
            return PLACEHOLDER.sub("", text).rstrip(" :")

    def own_name(self, node, row, data: dict | None = None) -> str:
        """The name in the instance's own data, or ""."""
        if row is None or not node.instance_label or not schedule_registry.has(node.schedule_code):
            return ""
        sched = schedule_registry.get(node.schedule_code)
        return sched.instance_name(row.meta if sched.block_master else data or {})

    def of_row(self, node, row, data: dict | None = None) -> str:
        """The label of an actual row. `data`: what its "..." form holds."""
        if row is None:
            return self.text(node)
        if node.key == "d_80cch" and deductions.cch_label(data):
            return deductions.cch_label(data)
        name = self.own_name(node, row, data)
        if name:
            return f"{node.instance_label.replace('{n}', str(row.instance_no))}: {name}"
        if node.is_repeatable and node.instance_label:
            return node.instance_label.replace("{n}", str(row.instance_no))
        return f"{self.text(node, row.instance_no)} {row.description}".rstrip() if row.description else self.text(node, row.instance_no)

    def of_any_row(self, node, row, data: dict | None = None) -> str:
        """The same for a list that also holds rows entered under another status, whose rates may not exist here."""
        try:
            return self.of_row(node, row, data)
        except LookupError:
            return self.plain(node)


def problems(sheet, rules) -> list[str]:
    """Labels that cannot be written for this status (seeding and tests)."""
    out = []
    for regime in rules.regimes():
        labels = Labels(rules, regime)
        for n in sheet.nodes:
            if n.key in sheet.absent:
                continue
            try:
                labels.text(n), labels.rule(n), labels.more(n), labels.help(n)
            except LookupError as exc:
                out.append(f"{n.key}: {exc}")
    return out
