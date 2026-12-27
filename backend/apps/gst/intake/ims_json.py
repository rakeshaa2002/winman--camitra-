"""
The file of the Invoice Management System: Services > Returns > IMS Dashboard > Offline > Download Json.

Each document stands by itself, with the answer the portal has for it. The names of its fields are from what other software
exchanges with the portal; no real file has been tried yet. What is not understood is named in the report, never guessed.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from apps.imports.staging import Reading, Unreadable, left_out, register

from .. import ims, rules
from ..models import GstImsDocument
from ..periods import Period
from ..sums import HEADS
from .board import period_of
from .portal_json import JsonImporter, Taking, day, facts_of, rows_of, text

Doc = GstImsDocument
# part of the file: (kind of document, it is an amendment)
SECTIONS = {"b2b": (Doc.INV, False), "b2ba": (Doc.INV, True), "b2bdn": (Doc.DN, False), "b2bdna": (Doc.DN, True), "b2bcn": (Doc.CN, False), "b2bcna": (Doc.CN, True),
            "ecom": (Doc.ECO, False), "ecoma": (Doc.ECO, True), "impg": (Doc.BOE, False), "impga": (Doc.BOE, True), "impgsez": (Doc.BOE, False), "impgseza": (Doc.BOE, True)}
NUMBER, DATE = ("inum", "nt_num", "docnum", "boenum", "benum"), ("idt", "nt_dt", "docdt", "boedt", "bedt")
ORIGINAL_NUMBER, ORIGINAL_DATE = ("oinum", "ont_num", "odocnum", "oboenum"), ("oidt", "ont_dt", "odocdt", "oboedt")
AMOUNTS = {"taxable_value": "txval", "igst": "iamt", "cgst": "camt", "sgst": "samt", "cess": "cess"}
DECLARED = {"igst": "declIgst", "cgst": "declCgst", "sgst": "declSgst", "cess": "declCess"}
ACTIONS = {"A": ims.ACCEPT, "R": ims.REJECT, "P": ims.PENDING}
FORMS = {"R1": "GSTR-1", "R1A": "GSTR-1A", "IFF": "IFF"}


def _first(x: dict, names: tuple) -> str:
    return next((text(x[n]) for n in names if x.get(n) not in (None, "")), "")


def _yes(value) -> bool:
    return text(value).upper() in ("Y", "YES")


def _filed(value) -> bool | None:
    said = "".join(text(value).lower().split())
    return True if said == "filed" else False if said == "notfiled" else None


def _money(value) -> Decimal:
    try:
        return abs(Decimal(text(value) or "0"))
    except InvalidOperation:
        return Decimal(0)


def _back(x: dict, action: str) -> list[str] | None:
    """The credit given back that the portal has for an accepted note. Without amounts it is the whole tax."""
    wanted = text(x.get("itcRedReq")).upper()
    if action != ims.ACCEPT or wanted not in ("Y", "N"):
        return None
    if wanted == "N":
        return [f"{Decimal(0):.2f}"] * len(HEADS)
    of = DECLARED if any(x.get(n) is not None for n in DECLARED.values()) else AMOUNTS
    return [f"{_money(x.get(of[h])):.2f}" for h in HEADS]


@register
class Ims(JsonImporter):
    kind = "IMS_JSON"
    undo = "Change the answer on the page of the Invoice Management System, or import a newer file."

    def read(self, imp, opened) -> Reading:
        t = Taking()
        for part, name, doc in self.documents(imp):
            data = next((d for d in (doc.get("data"), doc) if isinstance(d, dict)), doc)
            found = next((d for d in (data.get("invdata"), data) if isinstance(d, dict)), data)
            if not any(isinstance(found.get(s), list) for s in SECTIONS):
                raise Unreadable(f"{name}: this is not a file of the Invoice Management System.")
            wrong = self.about(imp, name, text(data.get("rtin") or data.get("gstin") or doc.get("rtin") or doc.get("gstin")), "")
            if wrong:
                return Reading(status="refused", error=wrong)
            for section, of in SECTIONS.items():
                for x in rows_of(found.get(section)):
                    self._document(t, part, period_of(imp), section, *of, x)
            t.left += [left_out(f"Part '{s}' of the file", "SHAPE_MISMATCH", "This software does not know this part. Look at it on the portal.", f"{len(v)} entries") for s, v in found.items() if s not in SECTIONS and isinstance(v, list) and v]
        return self.finish(imp, t)

    def _document(self, t: Taking, part, period: Period, section: str, kind: str, amended: bool, x: dict):
        number, date, code, action = _first(x, NUMBER), _first(x, DATE), text(x.get("rtnprd")), ACTIONS.get(text(x.get("action")).upper(), ims.NO_ACTION)
        form = text(x.get("srcform")).upper()
        head = {"doc_kind": kind, "counterparty_gstin": text(x.get("stin")).upper(), "doc_no": number.upper(), "doc_date": day(date), "invoice_value": text(x.get("val")), "place_of_supply": text(x.get("pos")), "amended": "yes" if amended else "",
                "original_no": _first(x, ORIGINAL_NUMBER), "original_date": day(_first(x, ORIGINAL_DATE)), "source_form": FORMS.get(form, form[:10]), "declared_in": code, "there": action,
                "filed": {True: "yes", False: "no", None: ""}[_filed(x.get("srcfilstatus"))]}
        came = {"on_portal": {"action": action, "remarks": text(x.get("remarks"))[:ims.REMARK] if action else "", "reduce": _back(x, action)}, "supplier_filed": _filed(x.get("srcfilstatus")), "pending_blocked": _yes(x.get("ispendactblocked")), "reduction_blocked": _yes(x.get("isItcRedReqBlocked")),
                "portal": {"section": section, "inv_typ": text(x.get("inv_typ")), "srcform": text(x.get("srcform")), "hash": text(x.get("hash")), "remarks_blocked": _yes(x.get("isRemarksBlocked")), "can_reduce": kind == Doc.CN or x.get("itcRedReq") not in (None, "")}}
        t.document(section, "IMS", part, facts_of(x), head, [({}, {n: text(x.get(of)) or "0" for n, of in AMOUNTS.items()})], came=came, **self._why_out(period, kind, number, date, code, x))

    def _why_out(self, period: Period, kind: str, number: str, date: str, code: str, x: dict) -> dict:
        """A document that is not for this period, or not understood: it is named and left out."""
        out = lambda problem, reason, todo: {"problem": problem, "reason": reason, "todo": todo, "final": True}  # noqa: E731
        if not number or not date:
            return out("Its number or its date was not found: the layout of this part of the file is not known.", "SHAPE_MISMATCH", "Answer it on the portal.")
        if any(_yes(x.get(n)) for n in ("rev", "rchrg", "rchg")):
            return out("With reverse charge: such invoices are not in the Invoice Management System.", "ENGINE_OWNED", "Nothing to do here. It is in GSTR-2B.")
        if kind == Doc.BOE and not rules.applies("ims_bill_of_entry", period.start):
            return out(f"Bills of entry are in the Invoice Management System since {rules.since('ims_bill_of_entry') or period.end:%B %Y} only.", "ENGINE_OWNED", "Nothing to do here. It is in GSTR-2B.")
        if len(code) == len("MMYYYY") and code.isdigit() and (code[2:], code[:2]) > (period.portal_code[2:], period.portal_code[:2]):
            return out(f"Declared for {code[:2]}-{code[2:]}, after {period.label}: it comes in the GSTR-2B of a later period.", "ENGINE_OWNED", "Import the file again for that period.")
        return {}

    def _purchases(self, board, ready, replace, clear) -> dict:
        """In place of what a statement does: the answers here and those on the portal are brought together."""
        ims.hold(board.reg, board.period)
        first = not ims.rows_of(board.reg, board.period).exists()
        done = super()._purchases(board, ready, replace, clear)
        board.told = board.target.answers(ready, replace)
        brought = ims.bring(board.reg, board.period, only_known=not first)
        if brought:
            board.told.append((f"{brought} document{'s' if brought != 1 else ''} left pending before", "Not in this file, and brought over from the period before. Look on the portal whether the supplier took it back."))
        ims.tell(board.reg, board.period)
        return done

    def more_exceptions(self, imp, board):
        return [*super().more_exceptions(imp, board), *({**left_out(name, "SOURCE_AMBIGUOUS", "Look at the answer on the page of the Invoice Management System."), "why": said} for name, said in getattr(board, "told", []))]

