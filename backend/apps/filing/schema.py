"""
Checks an e-return against the department's JSON schema and says, field by field, what is wrong.

Only what the department's files use is covered: type, properties, required, additionalProperties, $ref, allOf, enum,
pattern, minLength / maxLength, minimum / maximum (with exclusive), multipleOf, items, minItems / maxItems. A keyword outside
that list is refused when the file is loaded, so a new year's schema can never be half checked without anyone knowing.

A path is the way down to a field, with numbers for the entries of a repeating block: ("ITR1", "TaxPayments", "TaxPayment", 0,
"BSRCode"). spoken() writes it as the portal does, ITR1>TaxPayments>TaxPayment>BSRCode, and serial() gives the entry.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).parent / "data"
KNOWN = {"$schema", "id", "title", "description", "default", "definitions", "type", "properties", "required", "additionalProperties", "$ref", "allOf", "enum", "pattern",
         "minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "items", "minItems", "maxItems"}

# Patterns that take Python's matcher exponential time on an ordinary long account number, with the same thing written so that
# it does not. Each pair accepts exactly the same texts (tests/test_stage3.py).
SAME_BUT_FAST = {
    r"[a-zA-Z0-9]([/-]?(((\d*[1-9]\d*)*[a-zA-Z/-])|(\d*[1-9]\d*[a-zA-Z]*))+)*[0-9]*": r"[a-zA-Z0-9](?:(?:0*[1-9]\d*)?[a-zA-Z/-])*\d*",
    r"([\.a-zA-Z0-9_\-])+@([a-zA-Z0-9_\-])+(([a-zA-Z0-9_\-])*\.([a-zA-Z0-9_\-])+)+": r"[.a-zA-Z0-9_-]+@[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)+",
}


@dataclass
class Problem:
    path: tuple
    error: str
    value: object = None


def spoken(path: tuple) -> str:
    return ">".join(p for p in path if isinstance(p, str))


def serial(path: tuple) -> str:
    """Which entry of a repeating block: "2", or "2.1" for a block inside a block; "" outside one."""
    return ".".join(str(p + 1) for p in path if isinstance(p, int))


class JsonSchema:
    def __init__(self, document: dict):
        self.document = document
        self._refuse_unknown(document)

    def _refuse_unknown(self, node: dict):
        unknown = set(node) - KNOWN
        if unknown:
            raise ValueError(f"The schema uses {', '.join(sorted(unknown))}, which filing/schema.py does not check.")
        for child in (*node.get("properties", {}).values(), *node.get("definitions", {}).values(), *node.get("allOf", []), *([node["items"]] if "items" in node else [])):
            self._refuse_unknown(child)

    def _all_of(self, node: dict) -> list[dict]:
        """The node and everything it refers to: a value has to satisfy each of them."""
        out = [node]
        for ref in ([node] if "$ref" in node else []) + node.get("allOf", []):
            out += self._all_of(self.document["definitions"][ref["$ref"].rsplit("/", 1)[1]] if "$ref" in ref else ref)
        return out

    def check(self, value) -> list[Problem]:
        found: list[Problem] = []
        self._check(self.document, value, (), found)
        return found

    def describe(self, path: tuple) -> str:
        """The department's own description of a field."""
        nodes = self._all_of(self.document)
        for step in path:
            inside = [n["items"] for n in nodes if "items" in n] if isinstance(step, int) else [n["properties"][step] for n in nodes if step in n.get("properties", {})]
            nodes = [m for n in inside for m in self._all_of(n)]
        return next((n["description"] for n in nodes if n.get("description")), "")

    def _check(self, node: dict, value, path: tuple, found: list[Problem]):
        parts = self._all_of(node)
        for part in parts:
            error = _error(part, value)
            if error:
                found.append(Problem(path, error, value if not isinstance(value, (dict, list)) else None))
                return
        if isinstance(value, dict):
            properties = {k: v for part in parts for k, v in part.get("properties", {}).items()}
            for name in dict.fromkeys(k for part in parts for k in part.get("required", [])):
                if name not in value:
                    found.append(Problem((*path, name), "is blank"))
            for name, inside in value.items():
                if name in properties:
                    self._check(properties[name], inside, (*path, name), found)
                elif any(part.get("additionalProperties") is False for part in parts):
                    found.append(Problem((*path, name), "is not a field of this form"))
        elif isinstance(value, list):
            items = next((part["items"] for part in parts if "items" in part), {})
            for n, inside in enumerate(value):
                self._check(items, inside, (*path, n), found)


TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float, Decimal)}
WORDS = {"object": "should be a group of fields", "array": "should be a list", "string": "should be text", "boolean": "should be yes or no",
         "integer": "should be a whole number", "number": "should be a number"}


@lru_cache(maxsize=256)
def _pattern(text: str) -> re.Pattern:
    return re.compile(SAME_BUT_FAST.get(text, text), re.ASCII)


def _error(rule: dict, value) -> str:
    """What is wrong with one value under one rule, in words; "" if nothing is."""
    kind = rule.get("type")
    if kind and (not isinstance(value, TYPES[kind]) or isinstance(value, bool) and kind != "boolean"):
        return WORDS[kind]
    if isinstance(value, str):
        if len(value) < rule.get("minLength", 0):
            return "is blank" if not value else f"is shorter than {rule['minLength']} characters"
        if len(value) > rule.get("maxLength", len(value)):
            return f"is longer than {rule['maxLength']} characters"
    if "enum" in rule and value not in rule["enum"]:
        return "is not one of the values the form allows"
    if "pattern" in rule and not isinstance(value, (dict, list)) and not _pattern(rule["pattern"]).fullmatch(str(value)):
        return "is not in the form the portal accepts"
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        low, high = rule.get("minimum"), rule.get("maximum")
        if low is not None and (value < low or value == low and rule.get("exclusiveMinimum")):
            return "cannot be negative" if low == 0 else f"is less than {low:,}"
        if high is not None and (value > high or value == high and rule.get("exclusiveMaximum")):
            return f"is more than {high:,}"
        if rule.get("multipleOf") and Decimal(str(value)) % Decimal(str(rule["multipleOf"])):
            return f"should be a multiple of {rule['multipleOf']}"
    if isinstance(value, list):
        if len(value) < rule.get("minItems", 0):
            return "needs at least one entry"
        if len(value) > rule.get("maxItems", len(value)):
            return f"has more than {rule['maxItems']} entries"
    return ""


@lru_cache(maxsize=8)
def load(file_name: str) -> JsonSchema:
    return JsonSchema(json.loads((FOLDER / file_name).read_text(encoding="utf-8-sig")))
