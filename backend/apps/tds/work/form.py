"""The Deductor screen: two blocks of fields side by side, and a third one for government deductors."""
from __future__ import annotations

from django.db import transaction

from apps.core.exceptions import BusinessRuleError

from .. import deductor, fields, law, returns
from ..models import NEW_LAW, OLD_LAW, TanRegistration, TdsReturn, TdsScreenRow
from . import lists

INDIA = "91"
COPIED = ("door", "building", "road", "area", "post", "city", "district", "state", "pincode", "mobile", "email")
ANSWERS = ("address_changed", "p_address_changed")


def rows_of(ret: TdsReturn) -> list[TdsScreenRow]:
    from .table import rows_of as all_rows
    return all_rows("deductor", ret)


def values(ret: TdsReturn) -> dict[str, str]:
    tan, data = ret.tan, deductor.profile(ret.tan, ret.fy).data
    out = {k: str(v) for k, v in data.items() if not isinstance(v, bool)}
    out.update({"tan": tan.tan, "deductor_type": lists.text("TD-03", tan.deductor_type, ret), "fy": ret.fy})
    if data.get("pan_not_required"):
        out["pan"] = lists.items(lists.NO_PAN_DEDUCTOR)[0].label
    for k in ("state", "p_state", "government_state"):
        if out.get(k):
            out[k] = lists.text(lists.STATE, out[k], ret)
    if out.get("ministry"):
        out["ministry"] = lists.text("TD-37", out["ministry"], ret)
    if out.get("p_gender"):
        out["p_gender"] = lists.text("TD-36", out["p_gender"], ret)
    if ret.law == OLD_LAW:
        for k in ANSWERS:
            out[k] = lists.text(lists.YES_NO, ret.answers.get(k) or "N", ret)
    if out.get("mobile") and out.get("mobile_code", INDIA) != INDIA:
        out["mobile"] = f"+{out['mobile_code']} {out['mobile']}"
    return out


def government(tan: TanRegistration) -> bool:
    name = law.code_name("DEDUCTOR", NEW_LAW, tan.deductor_type)
    return "Govt." in name or "Government" in name


def screen(ret: TdsReturn) -> dict:
    now = values(ret)
    foreign = now.get("mobile_code", INDIA) not in ("", INDIA)

    def row(r: TdsScreenRow) -> dict:
        return {"key": r.key, "label": r.label, "list": r.list_code, "flags": {k: v for k, v in r.flags.items() if k not in ("hide", "y")}, "value": now.get(r.key, "")}
    rows = [r for r in rows_of(ret) if not r.shown_when or foreign]
    part = lambda name: [row(r) for r in rows if r.part == name]
    return {"left": part("left"), "right": part("right"), "govt": part("govt") if government(ret.tan) else []}


@transaction.atomic
def put(ret: TdsReturn, key: str, text) -> None:
    text = " ".join(str(text if text is not None else "").split())
    row = next((r for r in rows_of(ret) if r.key == key), None)
    if row is None or row.flags.get("lock"):
        raise BusinessRuleError("This field is filled by the software.", code="locked_field")
    tan = ret.tan
    if key == "tan":
        return _tan(tan, text)
    if key == "deductor_type":
        returns.change_tan(tan, {"deductor_type": lists.pick("TD-03", text, ret)})
        return None
    if key in ANSWERS:
        from ..deductions import open_for_change
        open_for_change(ret)
        ret.answers = {**ret.answers, key: lists.pick(lists.YES_NO, text, ret)}
        ret.save()
        return None
    given: dict = {key: lists.pick(row.list_code, text, ret) if row.list_code and key != "pan" else text}
    if key == "pan":
        no_pan = text.lower() == lists.items(lists.NO_PAN_DEDUCTOR)[0].label.lower()
        given = {"pan": "", "pan_not_required": True} if no_pan else {"pan": "".join(text.split()), "pan_not_required": False}
    elif key == "mobile":
        given = _mobile(text)
    if text and key not in {b.key for part in deductor.boxes(ret.law, tan.deductor_type) for b in part}:
        raise BusinessRuleError(f"{row.label} is not asked for with this type of deductor.", code="not_asked")
    if ret.law == NEW_LAW:  # the file of the new Act asks for them, the screen does not
        now = deductor.profile(tan, ret.fy).data
        for k, v in (("country", "INDIA"), ("p_country", "INDIA"), ("mobile_code", INDIA), ("p_mobile_code", INDIA)):
            if not now.get(k):
                given.setdefault(k, v)
    deductor.save(tan, ret.fy, given)
    return None


def _mobile(text: str) -> dict:
    """+65 81234567 is not Indian: what stands before the first space is the code of the country."""
    if not text.startswith("+"):
        return {"mobile": text.replace(" ", ""), "mobile_code": INDIA}
    code, _, number = text[1:].partition(" ")
    if not (code.isdigit() and number):
        raise BusinessRuleError("Write a number from abroad with its country code and a space, like +65 81234567.", code="mobile")
    return {"mobile": number.replace(" ", ""), "mobile_code": code}


def _tan(tan: TanRegistration, text: str):
    number = fields.tan("".join(text.split())) if text else ""
    if number == tan.tan:
        return
    if tan.returns.filter(locked=True).exists():
        raise BusinessRuleError("A return was filed under this TAN, so it cannot be changed.", code="locked", status_code=409)
    other = TanRegistration.objects.filter(firm=tan.firm, tan=number).exclude(pk=tan.pk).select_related("client").first() if number else None
    if other:
        raise BusinessRuleError(f"This TAN is in the file of {other.client.name} already. Open that file instead.", code="twice", status_code=409)
    tan.tan = number
    tan.save()


@transaction.atomic
def note_department(ret: TdsReturn, name) -> None:
    """The name the portal shows for this TAN. Somebody looked it up and noted it; no page of the department is read by the software."""
    deductor.save(ret.tan, ret.fy, {"dept_name": " ".join(str(name or "").split())})


@transaction.atomic
def copy_address(ret: TdsReturn):
    """The button >>: from door no. to e-mail, to the responsible person."""
    data = deductor.profile(ret.tan, ret.fy).data
    deductor.save(ret.tan, ret.fy, {f"p_{k}": data.get(k, "") for k in (*COPIED, *(("std", "phone") if ret.law == OLD_LAW else ()))})


def missing(ret: TdsReturn) -> list[tuple[str, str, str]]:
    """(key, field name, whose) of every field with a star that is empty."""
    now, out = values(ret), []
    part_of = {"left": "", "right": "", "govt": ""}
    show_govt = government(ret.tan)
    for r in rows_of(ret):
        if r.flags.get("r") and r.part in part_of and not now.get(r.key) and not (r.part == "govt" and not show_govt):
            out.append((r.key, r.label, "Responsible Person" if r.key.startswith("p_") else "Deductor"))
    return out


