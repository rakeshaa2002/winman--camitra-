"""
The demo client of the workspace: a company with one TAN, a file for this year with all four forms, and one for the year before with a filed
return. It is typed in through the same functions as the screens use, so it is as if somebody had entered it. What it holds stands in
official/work_demo.json. All of it carries the mark "Demo", and one button takes all of it away again.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from django.db import transaction

from apps.computation.models import Computation
from apps.core import clock, statuses
from apps.core.context import acting_as
from apps.core.exceptions import BusinessRuleError
from apps.core.models import Client, audit_event
from apps.core.reading import one_job
from apps.filing.models import Alert
from apps.gst.paper import Paper, Table
from apps.portal.models import PendingRequest

from .. import bank, challans, deductions, reports, salary
from ..bypan import service as by_pan
from ..certs import service as certs
from ..demo import SAID, WORD
from ..filing import asked, justify, service
from ..firm import tasks
from ..models import (Declaration, Deductee, LowerCertificate, PanForm, TanRegistration, TdsBase, TdsCertificate, TdsChallan, TdsChallanAllocation, TdsDeduction, TdsDefault, TdsFile, TdsMake, TdsPayment,
                      TdsReturn, TdsSalary, TdsTask, TdsYearFile)
from . import files, form, table

DATA = Path(__file__).resolve().parents[1] / "official" / "work_demo.json"
LAST_DAY = dt.date(2026, 12, 15)  # the last day something happens on in it
CHECKS = {"Matched": bank.MATCHED, "Partially matched": "PARTLY"}
RESULTS = {"VALID PAN": "VALID"}
NOT_A_FIELD = ("panResult", "panName", "optOut")


def load(firm, user) -> TdsYearFile:
    """Makes the demo client in this firm, or finds it."""
    there = files.demo_file(firm)
    if there:
        return there
    if clock.today() < LAST_DAY:
        raise BusinessRuleError(f"The demo data goes up to {LAST_DAY:%d-%m-%Y}, and that day has not come yet.")
    given = json.loads(DATA.read_text(encoding="utf-8"))
    taken = TanRegistration.objects.filter(firm=firm, tan=given["deductor"]["tan"]).select_related("client").first() or Client.objects.filter(firm=firm, pan=given["client"]["pan"]).first()
    if taken:
        raise BusinessRuleError(f"The TAN or the PAN of the demo client is in use here: {getattr(taken, 'client', taken).name}. The demo client cannot be opened beside it.", status_code=409)
    with transaction.atomic(), acting_as(user), one_job():
        return _Demo(firm, user, given).make()


class _Demo:
    def __init__(self, firm, user, given: dict):
        self.firm, self.user, self.given = firm, user, given
        self.shared: dict[str, tuple] = {}  # a challan that stands in two forms

    def make(self) -> TdsYearFile:
        g = self.given
        client = Client.objects.create(firm=self.firm, name=g["client"]["name"], pan=g["client"]["pan"], assessee_status=statuses.DOMESTIC_CO, date_of_birth=dt.date.fromisoformat(g["client"]["born"]),
                                       residential_status=statuses.TABLE[statuses.DOMESTIC_CO].residences[0])
        tan = TanRegistration.objects.create(firm=self.firm, client=client, tan=g["deductor"]["tan"], in_charge=self.user, demo=True)
        self.tan = tan
        older = TdsYearFile.objects.create(firm=self.firm, tan=tan, fy=g["older"]["fy"], name=g["file"])
        file = TdsYearFile.objects.create(firm=self.firm, tan=tan, fy=g["fy"], name=g["file"])
        for f in (file, older):
            self._deductor(files.ret_of(f, "SALARY", 1), {**g["deductor"], **(g["older"]["deductor"] if f == older else {})})
        for purpose, people in g["people"].items():
            ret = files.ret_of(file, purpose, 1)
            for p in people:
                self._person(ret, p)
        for x in g["returns"]:
            self._return(files.ret_of(file, x["form"], x["quarter"]), x)
        self._salaries(files.ret_of(file, "SALARY", 4))
        self._older(files.ret_of(older, g["older"]["form"], g["older"]["quarter"]))
        self._to_pay(file)
        self._by_pan(client)
        tasks.create(self.firm, {"tan": str(tan.pk), "purpose": g["tasks"]["form"], "fy": g["tasks"]["fy"], "quarter": g["tasks"]["quarter"]})
        return files.query(self.firm).get(pk=file.pk)

    def _deductor(self, ret: TdsReturn, given: dict):
        known = {r.key: r for r in table.rows_of("deductor", ret)}
        for k, v in given.items():
            if k == "dept_name":
                form.note_department(ret, v)
            elif k in known and not known[k].flags.get("lock") and k != "tan":
                form.put(ret, k, v)

    @staticmethod
    def _type(ret: TdsReturn, screen: str, challan, cells: dict) -> str:
        """Cell after cell, as somebody would."""
        column = ""
        for k, v in cells.items():
            column = table.put(ret, screen, challan, column, k, v)
        return column

    def _person(self, ret: TdsReturn, p: dict):
        known = {r.key for r in table.rows_of("deductee", ret)}
        column = self._type(ret, "deductee", None, {k: v for k, v in p.items() if k in known and k not in NOT_A_FIELD})
        if p.get("panResult"):
            who = Deductee.objects.get(pk=column)
            who.check_state, who.check_name = RESULTS[p["panResult"]], p["panName"]
            who.checked_at = clock.now()
            who.save()

    def _challan(self, ret: TdsReturn, c: dict):
        link = {"date": c["date"], "bsr": c["bsr"], "serial": c["serial"]}
        if c.get("ref") in self.shared:  # the same three numbers: the software finds the challan by itself
            return table._one(ret, "challan", self._type(ret, "challan", None, {"serial": link["serial"], "bsr": link["bsr"], "date": link["date"]}))
        column = self._type(ret, "challan", None, {k: c[k] for k in ("date", "tax", "sc", "cess", "interest", "fee", "other", "serial", "bsr", "minor") if c.get(k)})
        column = table.put(ret, "challan", None, column, "section", c["section"])
        made = table._one(ret, "challan", column)
        if c.get("codes"):
            made = challans.save(ret.tan, made.fy, made.quarter, made.purpose, {"codes": [{"code": code, "tax": tax} for code, tax in c["codes"]]}, made)
        if c.get("verify"):
            bank._mark(made, CHECKS[c["verify"]], {"interest": "0"} if CHECKS[c["verify"]] == "PARTLY" else {}, "Demo")
        self.shared[c.get("ref", "")] = made.pk
        return made

    def _return(self, ret: TdsReturn, x: dict):
        held = [self._challan(ret, c) for c in x["challans"]]
        people = table.numbered(table.deductees(ret))
        names = list(people.values())
        for d in x["deductions"]:
            challan = held[d["ch"] - 1]
            column = self._type(ret, "deduction", challan, {"party": names[d["p"] - 1], "amount": d["amount"], "paid": d["paid"]})
            for k, key in (("section", "section"), ("nature", "nature"), ("gross", "gross"), ("basis", "basis"), ("rateBox", "box.rate"), ("tax", "tax")):
                if d.get(k):
                    column = table.put(ret, "deduction", challan, column, key, d[k])
            if d.get("noDed"):  # one of the two planned errors
                table.put(ret, "deduction", challan, column, "ded", "")

    def _salaries(self, ret: TdsReturn):
        who = table.deductees(ret)
        for x in self.given["salary"]:
            s = salary.open_(ret, who[x["who"] - 1])
            put_details(s, {"s17_1": [{"kind": k, "amount": str(x[have])} for k, have in (("basic", "basic"), ("advance_salary", "arr")) if x.get(have)],
                            "allowances": [{"kind": k, "received": str(x[have])} for k, have in (("hra", "hra"), ("da_other", "da2")) if x.get(have)]})

    def _older(self, ret: TdsReturn):
        o = self.given["older"]
        self._return(ret, {"challans": o["challans"], "deductions": o["deductions"]})
        ret = TdsReturn.objects.select_related("tan__client", "tan__firm").get(pk=ret.pk)
        f = o["filed"]
        service.filed(ret, {"token_no": "0" * 14 + "1", "ack_no": f["ack"], "filed_on": f["on"], "elsewhere": True}, None, {})
        ret.token_no = f["prn"]
        ret.save()
        late = list(table.the_challans(ret))[f["default"]["challan"] - 1]
        justify.save(ret, [{"kind": f["default"]["kind"], "amount": f["default"]["amount"], "challan": late.pk}])
        for e in ret.events.filter(status=ret.status):
            e.on = dt.date.fromisoformat(f["processed"])
            e.save()
        asked.ask(ret, asked.CERT, "", f["processed"])
        q = certs.Quarter(ret)
        line = next(x for x in q.lines if x.person.name == self.given["people"][o["form"]][o["here"] - 1]["name"])
        paper = Paper(f"Demo: this is no certificate. Form {q.form}", [f"Q{ret.quarter} {ret.fy}. It does not come from TRACES."], [Table("Made-up data", [("Name", "text"), ("Amount", "money"), ("Tax", "money")], [[line.person.name, line.amount, line.tax]])], flag=SAID, mark=WORD)
        name, _, raw = reports.as_file(paper, "pdf")
        kept = reports.keep_file(ret.tan, "CERTIFICATE", name, raw, ret, note="Demo")
        TdsCertificate.objects.create(ret=q.home, deductee=line.person, form=q.form, state=TdsCertificate.HERE, file=kept, facts={"tax": str(line.tax), "deposited": str(line.tax), "signed": False})

    def _to_pay(self, file: TdsYearFile):
        """Tax of December that is due in January: it is in no challan yet."""
        x = self.given["to_pay"]
        ret = files.ret_of(file, x["form"], x["quarter"])
        who = table.deductees(ret)[x["who"] - 1]
        deductions.save(ret, [{"deductee": who.pk, "code": x["section"], "amount": x["amount"], "paid_on": x["paid"]}])


    def _by_pan(self, client: Client):
        """The company buys a building from one of its payees: the form that needs no TAN."""
        x = self.given["by_pan"]
        made = by_pan.open_(client, {"purpose": x["purpose"], "day": x["day"]}, self.user)
        by_pan.change(made, {"data": x["data"]})
        by_pan.save_row(made, x["payee"])


def put_details(s, data: dict):
    """Writes the parts of the salary into the window of the income tax module."""
    from apps.computation.models import ComputationRow
    row = ComputationRow.objects.select_related("sheet_node").get(pk=salary.by_parts(s))
    salary._save(s.computation, row, {**data, "allowances_on": bool(data.get("allowances"))})
    salary.refresh(s)


# ---------------------------------------------------------------- taking it away

@transaction.atomic
def remove(firm) -> bool:
    """Everything of the demo client goes, also its filed return: the lock of the database lets go of a TAN that is marked as demo, and of no
    other. A line in the change log says that it was done."""
    tans = list(TanRegistration.objects.filter(firm=firm, demo=True).select_related("client"))
    if not tans:
        return False
    for client in {t.client for t in tans}:
        _take_out_forms(client)
        mine = [t for t in tans if t.client_id == client.pk]
        others = client.tans.exclude(pk__in=[t.pk for t in mine]).exists() or Computation.objects.filter(client=client).exists() or PanForm.objects.filter(client=client).exists()
        for tan in mine:
            _take_out(tan)
        audit_event(client, "demo_removed", f"The demo data of {client.name} was removed")
        if not others:
            Deductee.objects.filter(client=client).delete()
            client.delete()
    return True


def _take_out_forms(client: Client):
    mine = PanForm.objects.filter(client=client, demo=True)
    TdsCertificate.objects.filter(pan_form__in=mine).delete()
    TdsFile.objects.filter(pan_form__in=mine).delete()
    for x in mine.order_by("-id"):  # a later instalment before the earlier one
        PanForm.objects.filter(pk=x.pk).delete()


def _take_out(tan: TanRegistration):
    for s in TdsSalary.objects.filter(tan=tan).select_related("computation__client"):
        person = s.computation.client
        TdsSalary.objects.filter(pk=s.pk).delete()
        Computation.objects.filter(pk=s.computation_id).delete()
        Client.everyone.filter(pk=person.pk).delete()
    TdsTask.objects.filter(tan=tan).delete()
    Alert.objects.filter(computation__tds_salary__tan=tan).delete()
    PendingRequest.objects.filter(tds_return__tan=tan).delete()
    TdsCertificate.objects.filter(ret__tan=tan).delete()
    rets = TdsReturn.objects.filter(tan=tan)
    for model in (TdsDefault, TdsMake, TdsBase):
        model.objects.filter(ret__tan=tan).delete()
    TdsDeduction.objects.filter(ret__tan=tan).delete()
    TdsPayment.objects.filter(tan=tan).delete()
    TdsFile.objects.filter(tan=tan).delete()
    TdsChallanAllocation.objects.filter(challan__tan=tan).delete()
    TdsChallan.objects.filter(tan=tan).delete()
    LowerCertificate.objects.filter(tan=tan).delete()
    Declaration.objects.filter(tan=tan).delete()
    for number in sorted({r.number for r in rets}, reverse=True):
        rets.filter(number=number).delete()
    tan.delete()
