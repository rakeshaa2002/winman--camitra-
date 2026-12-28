"""
The window "Make return": what it asks, what has to be settled first, and what came of each go.

A go is a record of its own (TdsMake) with the files that belong together: the return file, what the official checking utility (FVU) made of
it, and the reports that were ticked. The utility runs beside the request, because it takes some seconds. Where it cannot run, the user takes
the return file to their own computer and brings the results back. Nothing here is sent anywhere.
"""
from __future__ import annotations

import logging
import threading
from decimal import Decimal

from django.conf import settings
from django.db import connections, transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.context import acting_as
from apps.core.exceptions import BusinessRuleError
from apps.core.models import User
from apps.core.reading import one_request

from .. import challans, deductions, fields, findings, law, reports
from ..models import CORRECTION, NIL_RETURN, TdsFile, TdsMake, TdsReturn
from . import fvu, writer

log = logging.getLogger(__name__)
ZERO = Decimal(0)
EARLIER, TOKEN = "earlier_filed", "earlier_token"
TOKEN_DIGITS = 15
SHOWN = 10  # goes in the list
TICKS = {"with_interest": "interest", "with_check": "check"}
CALLED = {"INPUT": ".txt", "FVU": ".fvu", "CSI": ".csi", "CONTROL": "_control_totals.pdf", "STATS": "_statistics.html"}


def base_name(ret: TdsReturn) -> str:
    """Of the files. Without the TAN: the names stand in lists."""
    return f"{'DEMO_' if ret.tan.demo else ''}{law.form_of_year(ret.purpose, ret.fy).number}_Q{ret.quarter}_{ret.fy}{f"_{'C' if ret.kind == CORRECTION else 'R'}{ret.number}" if ret.number else ''}"


# ---------------------------------------------------------------- what the window shows

def history(ret: TdsReturn) -> TdsReturn | None:
    """The last regular return of this form before this one that has a token number."""
    before = Q(fy__lt=ret.fy) | Q(fy=ret.fy, quarter__lt=ret.quarter)
    return ret.tan.returns.filter(before, purpose=ret.purpose, law=ret.law, number=0).exclude(token_no="").order_by("-fy", "-quarter").first()


def answers(ret: TdsReturn) -> dict:
    """What was answered, or what the history says."""
    before = history(ret)
    said = {EARLIER: ret.answers.get(EARLIER) or ("Y" if before else ""), TOKEN: ret.answers.get(TOKEN) or (before.token_no if before else "")}
    return {**said, "from": f"Q{before.quarter} {before.fy}" if before and said[TOKEN] == before.token_no else ""}


def needs_csi(ret: TdsReturn, made: writer.Made | None = None) -> bool:
    """The utility compares the bank challans of a file with the bank's own list. A correction has only those it changes or adds."""
    sent = made.changes.touched["challans"] if made and made.changes else None
    return any(not c.book_entry and c.total and (sent is None or c.pk in sent) for c in challans.of_return(ret))


def window(ret: TdsReturn) -> dict:
    layout, cannot = writer.layout_of(ret), writer.why_not(ret)
    out = {"form": law.form_of_year(ret.purpose, ret.fy).number, "cannot": cannot, "released": layout is not None, "not_released": writer.NOT_RELEASED, "answers": answers(ret), "needs_csi": False, "correction": None,
           "nil": ret.kind == NIL_RETURN, "layout": layout.version if layout else "", "checker": "", "checker_missing": "", "totals": None, "notes": [],
           "csi": [reports.file_json(f) for f in ret.files.filter(kind="CSI").defer("content").select_related("created_by")[:SHOWN]], "makes": []}
    mark = ""
    if not cannot and ret.kind != NIL_RETURN:
        made = writer.write(ret)
        mark = made.fingerprint
        if ret.kind == CORRECTION:
            out["correction"] = {"types": made.totals["types"], "conso": reports.file_json(ret.base.file)}
        out |= {"needs_csi": needs_csi(ret, made), "checker": layout.facts["checker"], "checker_missing": fvu.missing(layout.facts["checker"]), "totals": made.totals, "notes": made.notes}
    out["makes"] = [as_json(m, mark) for m in ret.makes.select_related("created_by").prefetch_related("files__created_by")[:SHOWN]]
    return out


def as_json(make: TdsMake, mark: str | None = None) -> dict:
    make = _fresh(make)
    return {"id": make.pk, "state": make.state, "state_label": make.get_state_display(), "said": make.said, "at": make.created_at, "by": str(make.created_by or ""), "layout": make.layout_version, "checker": make.checker,
            "totals": make.totals, "errors": make.errors, "current": None if mark is None else make.fingerprint == mark, "files": [reports.file_json(f) for f in sorted(make.files.all(), key=lambda f: f.pk)]}


def _fresh(make: TdsMake) -> TdsMake:
    """One that was cut off (the server was started again) does not stay "being checked" for ever."""
    if make.state == TdsMake.RUNNING and (timezone.now() - make.beat_at).total_seconds() > 2 * settings.CAMITRA_FVU_SECONDS + 60:
        TdsMake.objects.filter(pk=make.pk, state=TdsMake.RUNNING).update(state=TdsMake.FAILED, said="The check was interrupted. Make the return file again.")
        make.refresh_from_db()
    return make


# ---------------------------------------------------------------- one go

def _answers(ret: TdsReturn, data: dict) -> dict:
    said, token = str(data.get(EARLIER) or ""), "".join(str(data.get(TOKEN) or "").split())
    if said not in ("Y", "N"):
        raise BusinessRuleError(f"Answer this: was a regular return in Form {law.form_of_year(ret.purpose, ret.fy).number} filed for an earlier quarter?", code="questions")
    if said == "Y" and not (len(token) == TOKEN_DIGITS and token.isdecimal()):
        raise BusinessRuleError(f"Enter the token number of that return: {TOKEN_DIGITS} digits, from its acknowledgement.", code="questions")
    return {EARLIER: said, TOKEN: token if said == "Y" else ""}


@transaction.atomic
def make(ret: TdsReturn, data: dict, csi: tuple[str, bytes] | None, user) -> TdsMake:
    """data: earlier_filed, earlier_token, csi_file (one that is kept already), with_interest, with_check, go_on (deposited more than deducted is all right)."""
    deductions.open_for_change(ret)
    if said := writer.why_not(ret):
        raise BusinessRuleError(said, code="no_layout")
    if ret.kind != CORRECTION:  # a correction names the statement it corrects, and nothing is asked
        ret.answers = {**ret.answers, **_answers(ret, data)}
    made = writer.write(ret)
    _settled(ret, made, fields.yes(data.get("go_on")))
    ret.layout_version = made.layout.version
    ret.save()
    name = base_name(ret)
    files = [reports.keep_file(ret.tan, "INPUT", f"{name}.txt", made.text.encode("ascii", "replace"), ret)]
    challan_file = _csi(ret, data, csi)
    if challan_file:
        files.append(challan_file)
    files += [reports.keep(ret, kind) for tick, kind in TICKS.items() if fields.yes(data.get(tick))]
    checker = made.layout.facts["checker"]
    why = fvu.missing(checker)
    if why:
        why += f" Take the return file{' and the challan file' if challan_file else ''}{' and the consolidated file' if ret.kind == CORRECTION else ''} to your computer, check it with FVU {checker} there, and bring the results back here."
    elif needs_csi(ret, made) and not challan_file:
        why = "The return has bank challans. The checking utility compares them with the challan file (CSI) of the bank, so it cannot run without one. Add the CSI file and make the return again."
    out = TdsMake.objects.create(ret=ret, state=TdsMake.BY_HAND if why else TdsMake.RUNNING, fingerprint=made.fingerprint, layout_version=made.layout.version, checker=checker,
                                 answers={k: ret.answers.get(k, "") for k in (EARLIER, TOKEN)}, totals=_plain(made.totals), places=made.places, said=why[:500], created_by=user)
    out.files.set(files)
    if not why:
        transaction.on_commit(lambda: threading.Thread(target=work, args=(out.pk, user.pk), daemon=True, name=f"tds-fvu-{out.pk}").start())
    return out


def _settled(ret: TdsReturn, made: writer.Made, go_on: bool):
    """An error keeps the file from being made; a warning needs somebody's word first. What the utility said last time does not: this is how it is asked again."""
    asked = [p["text"] for p in made.problems if p["screen"] == "file"]
    if asked:
        raise BusinessRuleError(" ".join(asked), code="questions")
    found = findings.of(ret, made)["findings"]
    errors = [x for x in found if x["level"] == findings.ERROR and x["code"] != "fvu"]
    if errors:
        raise BusinessRuleError(f"{len(errors)} error{' keeps' if len(errors) == 1 else 's keep'} the return file from being made. Put {'it' if len(errors) == 1 else 'them'} right first: the list of errors leads to the place.", code="errors", status_code=409)
    warnings = [x for x in found if x["level"] == findings.WARNING and not x["accepted"]]
    if warnings:
        raise BusinessRuleError(f"{len(warnings)} warning{' is' if len(warnings) == 1 else 's are'} open. Put {'it' if len(warnings) == 1 else 'them'} right, or write why it may stay.", code="warnings", status_code=409)
    if made.totals["unused"] > 0 and not go_on:
        raise BusinessRuleError(f"More was deposited than was {law.told(ret.purpose, 'deducted')}. Look at the challans that are not used up, and say that the return is right as it is.", code="unused", status_code=409, details={"open": _plain(made.totals)["open"]})


def _csi(ret: TdsReturn, data: dict, given: tuple[str, bytes] | None) -> TdsFile | None:
    if given:
        name, raw = given
        if not raw.strip():
            raise BusinessRuleError("The challan file is empty.")
        if raw[:4] in (b"%PDF", b"PK\x03\x04"):
            raise BusinessRuleError("This is not a challan file (CSI). It is downloaded from the Income Tax portal under e-Pay Tax, and ends in .csi.")
        return reports.keep_file(ret.tan, "CSI", name, raw, ret, made_here=False)
    if not data.get("csi_file"):
        return None
    found = ret.files.filter(kind="CSI", pk=int(data["csi_file"])).first() if str(data["csi_file"]).isdecimal() else None
    if found is None:
        raise BusinessRuleError("This challan file is not one of this return.", status_code=404)
    return found


def _plain(totals: dict) -> dict:
    """For a JSON column."""
    one = lambda v: str(v) if v is not None and not isinstance(v, (int, str, list, dict)) else v
    return {k: [{a: one(b) for a, b in x.items()} for x in v] if isinstance(v, list) else one(v) for k, v in totals.items()}


# ---------------------------------------------------------------- the checking utility

def work(make_id: int, user_id: int):
    """In a thread of its own, after the request is over."""
    try:
        with one_request():
            check(TdsMake.objects.get(pk=make_id), User.objects.get(pk=user_id))
    except Exception:
        log.exception("Checking of return file %s failed", make_id)
        TdsMake.objects.filter(pk=make_id).update(state=TdsMake.FAILED, said="The check did not work. Make the return file again, or check it with the utility on your own computer.")
    finally:
        connections.close_all()


def check(make: TdsMake, user) -> TdsMake:
    kept = {f.kind: bytes(f.content) for f in make.files.filter(kind__in=("INPUT", "CSI"))}
    conso = bytes(make.ret.base.file.content) if make.ret.kind == CORRECTION else None
    got = fvu.run(kept["INPUT"].decode("ascii"), make.checker, kept.get("CSI"), conso)
    with acting_as(user):
        return finish(make, got)


@transaction.atomic
def finish(make: TdsMake, got: fvu.Outcome) -> TdsMake:
    ret, name = make.ret, base_name(make.ret)
    for kind, own, raw in got.files:
        ending = CALLED.get(kind) or ("_errors" + ("." + own.rpartition(".")[2] if "." in own else ""))
        make.files.add(reports.keep_file(ret.tan, kind, f"{name}{ending}", raw, ret, note=f"FVU {make.checker}"))
    places = make.places
    make.errors = [{**e, **dict(zip(("screen", "row", "where"), places[e["line"] - 1] if e["line"] and e["line"] <= len(places) else ("check", None, ""), strict=True))} for e in got.errors]
    make.state, make.said, make.beat_at = {fvu.GOOD: TdsMake.GOOD, fvu.WRONG: TdsMake.WRONG}.get(got.state, TdsMake.FAILED), got.said[:500], timezone.now()
    make.save()
    if make.state == TdsMake.GOOD and not ret.locked:
        ret.fvu_version = make.checker
        ret.save()
    return make


def by_hand(make: TdsMake, files: list[tuple[str, bytes]]) -> TdsMake:
    """The results of the utility on the user's own computer. A checked file of another return is not taken."""
    if _fresh(make).state == TdsMake.RUNNING:
        raise BusinessRuleError("The utility is checking this file right now.", code="busy", status_code=409)
    if make.ret.locked:
        raise deductions.locked_error()
    got = fvu.read(dict(files))
    if not got.files:
        raise BusinessRuleError("None of these is a result of the checking utility. It leaves a file that ends in .fvu, or in .err when it found errors, and beside it the control totals (PDF) and the statistics (HTML).")
    own = bytes(make.files.get(kind="INPUT").content).decode("ascii")
    for kind, name, raw in got.files:
        if kind == "FVU" and raw and not fvu.belongs(raw, own):
            raise BusinessRuleError(f"{name} is of another return: its first lines do not agree with this return file.", code="other_return")
    return finish(make, got)
